"""Email intake: anyone allowed to raise demands emails the demand inbox and gets back either the shortlist or
everything that's still missing.

One email thread = one demand-assistant chat session (same parser, Gemini + rules, same demand creation):
  1. the email body, subject and any JD attachment (PDF / Word) go through the chat as one message
  2. if the required details are all known → create the demand (optional fields default), run matching, reply with the
     top candidates and a shareable shortlist link
  3. otherwise → reply listing every missing detail at once, with a fill-in block; the reply on the same thread continues
Safety: only registered users (or addresses linked to them) are served, only leads/managers/HR can raise demands,
auto-replies/bounces are never answered, replies per sender are rate-limited, and optionally SPF/DKIM must pass.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone

from ... import config
from ...db import connect, one, rows
from ...migrations import ensure_schema
from .. import demands, documents, explain, jd_quality, matching, sharing
from ..chat import graph, jd_file, service as chat
from ..errors import BadRequest, Forbidden, NotFound, ServiceError
from . import compose, message, transport

log = logging.getLogger("coforce.mail")
_LOCK = threading.Lock()
STATE = {"last_poll": None, "last_error": None, "last_count": 0}
MAX_INPUT = jd_file.MAX_CHARS


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def tag(session_id: str) -> str:
    return f"[Coforce {session_id}]"


# ---------------------------------------------------------------- people & aliases
def resolve_user(conn, address: str) -> dict | None:
    a = (address or "").strip().lower()
    if not a:
        return None
    alias = one(conn, "SELECT user_id FROM mail_aliases WHERE address=?", (a,))
    uid = alias["user_id"] if alias else None
    q = """SELECT u.user_id, u.email, u.app_role, e.first_name, e.last_name, e.ibu_id, e.designation
           FROM users u JOIN employees e ON e.emp_id=u.user_id WHERE """
    return one(conn, q + "u.user_id=?", (uid,)) if uid else one(conn, q + "lower(u.email)=?", (a,))


def address_for(conn, user_id: str) -> str | None:
    """Where to deliver mail for a user: their linked address (real mailbox) — None if they haven't linked one."""
    r = one(conn, "SELECT address FROM mail_aliases WHERE user_id=? ORDER BY created_on DESC LIMIT 1", (user_id,))
    return r["address"] if r else None


def list_aliases(conn, user: dict) -> list[dict]:
    where = "" if user["app_role"] in ("manager", "hr") else "WHERE a.user_id=?"
    return rows(conn, f"""SELECT a.address, a.user_id, e.first_name || ' ' || e.last_name AS name, u.app_role, a.created_on
                          FROM mail_aliases a JOIN employees e ON e.emp_id=a.user_id JOIN users u ON u.user_id=a.user_id
                          {where} ORDER BY a.created_on DESC""", () if not where else (user["user_id"],))


def add_alias(conn, user: dict, address: str, target: str | None = None) -> dict:
    address = (address or "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", address):
        raise BadRequest("Enter a valid email address")
    if address == config.MAIL_ADDRESS.lower():
        raise BadRequest("That's the demand inbox itself")
    target_id = user["user_id"]
    if target and target.strip() not in (user["user_id"], user.get("email")):
        if user["app_role"] not in ("manager", "hr"):
            raise Forbidden("You can only link an address to your own profile")
        t = one(conn, "SELECT user_id FROM users WHERE user_id=? OR lower(email)=?", (target.strip(), target.strip().lower()))
        if not t:
            raise NotFound(f"No user {target}")
        target_id = t["user_id"]
    if one(conn, "SELECT 1 FROM users WHERE lower(email)=? AND user_id<>?", (address, target_id)):
        raise BadRequest("That address belongs to another user")
    conn.execute("INSERT OR REPLACE INTO mail_aliases (address, user_id, created_by, created_on) VALUES (?,?,?,?)",
                 (address, target_id, user["user_id"], _now()))
    conn.commit()
    return next(a for a in list_aliases(conn, {"app_role": "hr"}) if a["address"] == address)


def remove_alias(conn, user: dict, address: str):
    r = one(conn, "SELECT * FROM mail_aliases WHERE address=?", ((address or "").lower(),))
    if not r:
        raise NotFound("Address not linked")
    if r["user_id"] != user["user_id"] and user["app_role"] not in ("manager", "hr"):
        raise Forbidden("You can only unlink your own addresses")
    conn.execute("DELETE FROM mail_aliases WHERE address=?", (r["address"],))
    conn.commit()


# ---------------------------------------------------------------- log
def _log(conn, direction: str, kind: str, **f) -> int:
    cols = ["direction", "kind", "at"] + list(f)
    cur = conn.execute(f"INSERT INTO mail_messages ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                       [direction, kind, _now()] + [json.dumps(v) if isinstance(v, (list, dict)) else v for v in f.values()])
    conn.commit()
    return cur.lastrowid


def _update(conn, mid: int, **f):
    conn.execute(f"UPDATE mail_messages SET {', '.join(k + '=?' for k in f)} WHERE id=?", [*f.values(), mid])
    conn.commit()


def send(conn, to: str, subject: str, text: str, html_body: str, kind: str, *, user_id=None, session_id=None, demand_id=None,
         in_reply_to=None, references=None) -> dict:
    t = transport.get()
    if t is None:
        return {"status": "off"}
    text = message.REPLY_MARKER + "\n\n" + text if in_reply_to or kind == "reply" else text
    msg = message.build(config.MAIL_ADDRESS, to, subject, text, html_body, in_reply_to=in_reply_to, references=references)
    mid = _log(conn, "out", kind, message_id=msg["Message-ID"], in_reply_to=in_reply_to, refs=" ".join(references or []),
               session_id=session_id, demand_id=demand_id, user_id=user_id, from_addr=config.MAIL_ADDRESS, to_addr=to,
               subject=subject, body_text=text, body_html=html_body, status="sending")
    try:
        status = t.send(msg)
        _update(conn, mid, status="sent" if t.name != "test" else "delivered")
        return {"id": mid, "status": status, "message_id": msg["Message-ID"]}
    except Exception as e:
        log.warning("sending mail to %s failed: %s", to, e)
        _update(conn, mid, status="failed", error=f"{e.__class__.__name__}: {e}"[:500])
        return {"id": mid, "status": "failed", "error": str(e)}


# ---------------------------------------------------------------- the main handler
def _find_session(conn, inc: message.Incoming, user: dict) -> str | None:
    m = message.TAG_RE.search(inc.subject or "")
    sid = m.group(1) if m else None
    if not sid:
        ids = [x for x in [inc.in_reply_to, *reversed(inc.references)] if x]
        for mid in ids:
            r = one(conn, "SELECT session_id FROM mail_messages WHERE message_id=? AND session_id IS NOT NULL", (mid,))
            if r:
                sid = r["session_id"]
                break
    if sid:
        s = one(conn, "SELECT user_id FROM chat_sessions WHERE session_id=?", (sid,))
        if s and s["user_id"] == user["user_id"]:
            return sid
    return None                         # unknown, or someone else's thread (e.g. forwarded) → a new request


def _attachment_text(inc: message.Incoming) -> tuple[list[str], list[dict], list[str]]:
    texts, meta, notes = [], [], []
    for a in inc.attachments:
        info = {"name": a.filename, "type": a.content_type, "bytes": len(a.data)}
        kind = documents.detect(a.data) if a.data else None
        if kind in ("pdf", "docx"):
            if len(a.data) > documents.MAX_BYTES:
                notes.append(f"{a.filename} is larger than {documents.MAX_BYTES // 1_048_576} MB, so I skipped it.")
            else:
                try:
                    t = documents.extract_text(a.data, kind)
                    texts.append(t["text"])
                    info |= {"read": True, "chars": t["chars"]}
                    notes.append(f"Read the attached {a.filename}.")
                except BadRequest as e:
                    notes.append(f"Couldn't read {a.filename}: {e.detail}")
        elif not (a.content_type.startswith("image/") and len(a.data) < 60_000):     # ignore signature logos
            notes.append(f"Skipped {a.filename} — attach the JD as a PDF or Word (.docx) file.")
        meta.append(info)
    return texts, meta, notes


def _rate_limited(conn, address: str) -> bool:
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
    n = one(conn, "SELECT count(*) n FROM mail_messages WHERE direction='out' AND to_addr=? AND at>=?", (address, since))["n"]
    return n >= config.MAIL_MAX_REPLIES_PER_HOUR


def handle(conn, raw: bytes) -> dict:
    """Process one incoming email. Returns what happened (and the reply that was sent, if any)."""
    inc = message.parse(raw)
    subj = message.clean_subject(inc.subject) or "Staffing request"
    in_id = _log(conn, "in", "intake", message_id=inc.message_id, in_reply_to=inc.in_reply_to, refs=" ".join(inc.references),
                 from_addr=inc.sender, to_addr=", ".join(inc.to), subject=inc.subject, body_text=inc.text[:20000],
                 attachments=[{"name": a.filename, "type": a.content_type, "bytes": len(a.data)} for a in inc.attachments],
                 status="received")

    def done(status, **f):
        _update(conn, in_id, status=status, **{k: v for k, v in f.items() if k != "reply_id"})
        return {"incoming_id": in_id, "status": status, **f}

    def reply(text_html, kind="reply", **f):
        text, h = text_html
        return send(conn, inc.sender, f"Re: {subj}" + (f" {tag(f['session_id'])}" if f.get("session_id") else ""), text, h,
                    kind, in_reply_to=inc.message_id or None, references=inc.references, **f)

    if not inc.sender or inc.sender == config.MAIL_ADDRESS.lower():
        return done("ignored", error="no sender / our own message")
    if inc.auto:
        return done("ignored", error="automatic message (auto-reply, bounce or list)")
    if config.MAIL_REQUIRE_AUTH and not message.auth_passed(inc):
        return done("ignored", error="sender could not be verified (SPF/DKIM)")
    if _rate_limited(conn, inc.sender):
        return done("ignored", error="too many emails from this sender in the last hour")
    user = resolve_user(conn, inc.sender)
    if not user:
        domain = inc.sender.split("@")[-1]
        if domain in config.MAIL_ALLOWED_DOMAINS:
            out = reply(compose.notice(None, "I couldn't find a Coforce Talent user with this email address. Sign in to the app "
                                             "and link this address on the Email intake page, or write from your company address."),
                        kind="notice")
            return done("rejected", error="unknown sender", reply_id=out.get("id"))
        return done("ignored", error="unknown sender outside the company domains")
    _update(conn, in_id, user_id=user["user_id"])
    if user["app_role"] not in config.PRIVILEGED_ROLES:
        out = reply(compose.notice(user["first_name"], "Only leads, managers and HR can raise demands by email. Please send "
                                                       "the requirement to your lead or HR partner."), kind="notice",
                    user_id=user["user_id"])
        return done("rejected", error="not allowed to raise demands", reply_id=out.get("id"))

    sid = _find_session(conn, inc, user)
    started = sid is None
    if started:
        sid = chat.start(conn, user)["session_id"]
    _update(conn, in_id, session_id=sid)
    state = chat.view(conn, sid, user)
    att_texts, att_meta, att_notes = _attachment_text(inc)

    if state["phase"] == "created":                      # reply on a thread whose demand already exists
        return _send_shortlist(conn, user, sid, state["demand_id"], reply, done,
                               [f"This thread already raised {state['demand_id']} — here is the current shortlist. "
                                f"To raise another demand, send a new email (not a reply)."])
    body = inc.new_text if not inc.forwarded else inc.text   # a forwarded JD *is* the quoted part
    parts = []
    if started and subj and subj.lower() not in ("staffing request", "demand", "requirement", "new demand"):
        parts.append(subj)
    if body:
        parts.append(body)
    parts += att_texts
    text = "\n\n".join(p for p in parts if p.strip())[:MAX_INPUT]
    if not text.strip():
        v = chat.view(conn, sid, user)
        out = reply(compose.need_more(user["first_name"], v, [], None, att_notes, started), session_id=sid, user_id=user["user_id"])
        return done("needs_details", reply_id=out.get("id"))
    try:
        v = chat.post(conn, user, sid, text, meta={"via": "email", "mail_id": in_id,
                                                    **({"attachment": {"name": att_meta[0]["name"]}} if att_texts else {})},
                      max_chars=MAX_INPUT, free_form=True)
    except ServiceError as e:
        msg = e.detail if isinstance(e.detail, str) else e.detail.get("message", str(e.detail))
        out = reply(compose.notice(user["first_name"], f"I couldn't process this email: {msg}"), session_id=sid, user_id=user["user_id"])
        return done("error", error=msg, reply_id=out.get("id"))
    if v.get("phase") == "created":                      # e.g. the email said "create"
        return _send_shortlist(conn, user, sid, v["demand_id"], reply, done, att_notes)
    if v["can_create"]:
        v = chat.post(conn, user, sid, "create", meta={"via": "email", "auto": True})
        if v.get("phase") == "created":
            return _send_shortlist(conn, user, sid, v["demand_id"], reply, done, att_notes + _defaults_used(v))
    last = next((m for m in reversed(v["messages"]) if m["role"] == "assistant"), {"content": ""})
    paras = [p for p in last["content"].split("\n\n") if p.strip()]
    notes = [re.sub(r"^Got it\.?\s*(?:—\s*)?", "", p).strip() for p in paras[:-1]
             if not p.startswith("**Internal supply") and not p.startswith("Here's the demand")]
    notes = [n[0].upper() + n[1:] for n in notes if n]
    supply = graph._supply_line(v["supply"]) if v.get("supply") else None
    notes += _jd_notes(conn, v["payload"], suggest=True)
    out = reply(compose.need_more(user["first_name"], v, notes, supply, att_notes, started), session_id=sid, user_id=user["user_id"])
    return done("needs_details", reply_id=out.get("id"))


def _jd_notes(conn, payload: dict, suggest: bool = False) -> list[str]:
    """JD quality hints for email replies: serious issues, and (before creation) the role's usual skills."""
    try:
        q = jd_quality.analyse(conn, payload)
    except Exception:
        return []
    out = [f"JD check: {i['message']}" for i in q["issues"] if i["severity"] in ("high", "medium") and i["code"] != "missing_core"][:2]
    if suggest and q["suggested_mandatory"] and payload.get("mandatory_skills"):
        out.insert(0, f"Usually required for a {q['role_family_name']} role: "
                      f"{', '.join(e['name'] for e in q['suggested_mandatory'][:4])} — add them if they apply.")
    return out


def _defaults_used(v: dict) -> list[str]:
    last = next((m for m in reversed(v["messages"]) if m["role"] == "assistant"), {"content": ""})
    m = re.search(r"Defaults used: (.+)$", last["content"])
    return [f"Defaults used: {m.group(1)}"] if m else []


def _send_shortlist(conn, user, sid, demand_id, reply, done, extra):
    d = demands.get(conn, demand_id)
    m = matching.list_matches(conn, demand_id)
    share = None
    try:
        share = sharing.create(conn, user, demand_id, source="email")
    except ServiceError:
        pass                                            # no candidates → no link
    try:
        extra = list(extra) + [f"JD check: {i['message']}" for i in jd_quality.for_demand(conn, demand_id)["issues"]
                               if i["severity"] in ("high", "medium")][:2]
    except Exception:
        pass
    top = [c for c in m["candidates"] if c.get("status") not in ("rejected", "release_rejected", "client_rejected")][:10]
    whys = explain.for_candidates(conn, demand_id, top)
    out = reply(compose.shortlist(user["first_name"], d, m, share, extra, whys=whys), session_id=sid, user_id=user["user_id"],
                demand_id=demand_id)
    return done("shortlist_sent", demand_id=demand_id, reply_id=out.get("id"))


# ---------------------------------------------------------------- polling (real mailbox) & test mailbox
def poll_once() -> dict:
    """Fetch unread mail from the configured mailbox and process it."""
    if not _LOCK.acquire(blocking=False):
        return {"status": "busy"}
    conn = connect()
    try:
        ensure_schema(conn)
        t = transport.get()
        if t is None:
            return {"status": "off"}
        try:
            raws = t.fetch()
        except Exception as e:
            STATE.update(last_poll=_now(), last_error=f"{e.__class__.__name__}: {e}"[:300])
            log.warning("mailbox check failed: %s", e)
            return {"status": "error", "error": STATE["last_error"]}
        results = []
        for raw in raws:
            try:
                results.append(handle(conn, raw))
            except Exception as e:                      # one bad email must not block the rest
                log.exception("processing an email failed")
                results.append({"status": "error", "error": str(e)})
        STATE.update(last_poll=_now(), last_error=None, last_count=len(raws))
        return {"status": "ok", "processed": len(raws), "results": results}
    finally:
        conn.close()
        _LOCK.release()


def send_test(conn, user: dict, subject: str, body: str, reply_to: int | None = None,
              attachment_name: str | None = None, attachment_base64: str | None = None) -> dict:
    """Test mailbox: build a real email from the signed-in user to the demand inbox and process it right away."""
    if config.MAIL_MODE != "test":
        raise BadRequest("The test mailbox is only available when COFORCE_MAIL_MODE=test — send a real email instead")
    in_reply_to, refs = None, []
    if reply_to:
        prev = one(conn, "SELECT * FROM mail_messages WHERE id=? AND direction='out'", (reply_to,))
        if not prev or prev["user_id"] != user["user_id"]:
            raise NotFound("Reply not found")
        in_reply_to, refs = prev["message_id"], (prev["refs"] or "").split()
        subject = subject or prev["subject"]
    att = (attachment_name or "attachment.pdf", documents.decode(attachment_base64)) if attachment_base64 else None
    sender = address_for(conn, user["user_id"]) or user["email"]
    raw = message.build_incoming(sender, f"{user['first_name']} {user.get('last_name') or ''}".strip(), config.MAIL_ADDRESS,
                                 subject or "Staffing request", body or "", in_reply_to=in_reply_to, references=refs, attachment=att)
    res = handle(conn, raw)
    if res.get("reply_id"):
        res["reply"] = get_message(conn, {"app_role": "hr"}, res["reply_id"])
    return res


def list_messages(conn, user: dict, limit: int = 100, session_id: str | None = None) -> list[dict]:
    where, p = ["1=1"], []
    if user["app_role"] not in ("manager", "hr"):
        where.append("user_id=?"); p.append(user["user_id"])
    if session_id:
        where.append("session_id=?"); p.append(session_id)
    return rows(conn, f"""SELECT id, direction, kind, session_id, demand_id, user_id, from_addr, to_addr, subject, status, error, at,
                                 attachments, substr(body_text, 1, 240) AS preview FROM mail_messages WHERE {' AND '.join(where)}
                          ORDER BY id DESC LIMIT ?""", p + [min(int(limit), 500)])


def get_message(conn, user: dict, mid: int) -> dict:
    m = one(conn, "SELECT * FROM mail_messages WHERE id=?", (mid,))
    if not m or (user["app_role"] not in ("manager", "hr") and m["user_id"] != user.get("user_id")):
        raise NotFound("Message not found")
    m["attachments"] = json.loads(m["attachments"]) if m.get("attachments") else []
    return m


def status() -> dict:
    t = None
    err = None
    try:
        t = transport.get()
    except transport.MailConfigError as e:
        err = str(e)
    return {"mode": config.MAIL_MODE, "address": config.MAIL_ADDRESS, "ready": t is not None and err is None, "config_error": err,
            "poll_seconds": config.MAIL_POLL_SECONDS if config.MAIL_MODE == "imap" else None,
            "allowed_domains": config.MAIL_ALLOWED_DOMAINS, "require_auth": config.MAIL_REQUIRE_AUTH,
            "public_url": config.PUBLIC_URL} | STATE
