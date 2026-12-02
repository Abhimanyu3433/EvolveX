"""Weekly digests: a short list of what needs each person's attention, pushed to them instead of waiting for a login.

    lead / manager  open demands they raised and how matching looks, release approvals waiting for them, their people
                    (direct reports and people on projects they manage) past or near the 24-month rule or rolling off soon
    hr              certificate reviews and training plans waiting, demands with ready internal candidates nobody has
                    acted on, long bench in their IBU
    everyone        where they've been shortlisted/nominated, training starting soon, certificates needing action,
                    and (on bench) their top skill to learn

Everyone with something to report gets a digest in the app (Weekly digest page). It is also emailed to people who have
linked an email address (Email intake page → linked addresses) — synthetic @evolvex.com addresses are never mailed.
Generated weekly with the nightly job (EVOLVEX_DIGEST_DAY, default Monday) or on demand.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel

from .. import config
from ..db import one, rows
from .chat import llm
from .errors import NotFound

LIMIT = 8
ACTIVE = ("shortlisted", "nominated", "release_requested", "release_approved", "selected")
STATUS_WORD = {"shortlisted": "shortlisted", "nominated": "nominated", "release_requested": "nominated (release requested)",
               "release_approved": "nominated (release approved)", "selected": "selected"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def period_for(d: date) -> str:
    return (d - timedelta(days=d.weekday())).isoformat()            # Monday of that week


def _fmt(d: str | None) -> str:
    return date.fromisoformat(d[:10]).strftime("%d %b %Y") if d else "—"


class _Sections:
    def __init__(self):
        self.s: dict[str, dict] = {}

    def add(self, key: str, title: str, text: str, link: str | None = None, action: bool = True):
        sec = self.s.setdefault(key, {"key": key, "title": title, "items": [], "more": 0, "actions": 0})
        if len(sec["items"]) < LIMIT:
            sec["items"].append({"text": text, "link": link})
        else:
            sec["more"] += 1
        sec["actions"] += int(action)

    def list(self) -> list[dict]:
        return list(self.s.values())


def build(conn) -> dict[str, list[dict]]:
    today = config.as_of()
    t = today.isoformat()
    soon14 = (today + timedelta(days=14)).isoformat()
    since14 = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat(timespec="seconds")
    out: dict[str, _Sections] = defaultdict(_Sections)

    # ---------- leads / managers: their open demands
    counts = defaultdict(lambda: defaultdict(int))
    for r in rows(conn, "SELECT demand_id, status, count(*) n FROM matches GROUP BY 1, 2"):
        counts[r["demand_id"]][r["status"]] = r["n"]
    for d in rows(conn, """SELECT d.demand_id, d.role_title, d.positions, d.needed_by, d.match_stats, d.raised_by, a.name account
                           FROM demands d LEFT JOIN accounts a ON a.account_id=d.account_id WHERE d.status='Open'"""):
        st = json.loads(d["match_stats"]) if d["match_stats"] else {}
        c = counts[d["demand_id"]]
        moved = sum(c.get(s, 0) for s in ACTIVE)
        bits = [f"{st.get('fully_matching_in_time', 0)} full matches available in time"]
        if moved:
            bits.append(f"{moved} in your pipeline" + (f", {c['selected']} selected" if c.get("selected") else ""))
        else:
            bits.append("nobody shortlisted yet")
        urgent = d["needed_by"] and d["needed_by"] <= soon14
        text = (f"{d['demand_id']} · {d['positions']} × {d['role_title']}" + (f" ({d['account']})" if d["account"] else "")
                + f" — needed by {_fmt(d['needed_by'])}{' (within 2 weeks)' if urgent else ''}: " + "; ".join(bits))
        out[d["raised_by"]].add("demands", "Your open demands", text, f"/demands/{d['demand_id']}", action=not moved or urgent)

    # ---------- release approvals waiting
    for m in rows(conn, """SELECT m.demand_id, m.approver_id, e.first_name || ' ' || e.last_name AS name, d.role_title
                           FROM matches m JOIN employees e ON e.emp_id=m.emp_id JOIN demands d ON d.demand_id=m.demand_id
                           WHERE m.status='release_requested' AND m.approver_id IS NOT NULL"""):
        out[m["approver_id"]].add("approvals", "Release approvals waiting for you",
                                  f"Release {m['name']} for {m['demand_id']} · {m['role_title']}", "/approvals")

    # ---------- their people: 24-month rule and roll-offs
    for p in rows(conn, """SELECT e.emp_id, e.first_name || ' ' || e.last_name AS name, e.reporting_manager_id, pr.project_manager_id,
                                  r.status, r.account_residency_months m, r.rotation_threshold_months thr, r.rotation_due,
                                  r.days_to_rolloff, r.planned_rolloff, a.name account
                           FROM residency_snapshot r JOIN employees e USING(emp_id)
                           LEFT JOIN projects pr ON pr.project_id = r.current_project_id
                           LEFT JOIN accounts a ON a.account_id = r.current_account_id
                           WHERE r.status IN ('allocated','notice')"""):
        managers = {x for x in (p["reporting_manager_id"], p["project_manager_id"]) if x}
        if not managers:
            continue
        thr = int(p["thr"] or 24)
        msg = None
        if p["rotation_due"]:
            msg = ("residency", "Your people past the residency limit",
                   f"{p['name']} — {p['m']:.0f} months on {p['account']} (limit {thr}); plan a rotation", f"/employees/{p['emp_id']}")
        elif p["m"] is not None and p["m"] >= thr - 2:
            msg = ("residency_soon", f"Your people reaching {thr} months soon",
                   f"{p['name']} — {p['m']:.1f} months on {p['account']}", f"/employees/{p['emp_id']}")
        if msg:
            for mg in managers:
                out[mg].add(*msg)
        if p["days_to_rolloff"] is not None and 0 <= p["days_to_rolloff"] <= 30:
            for mg in managers:
                out[mg].add("rolloff", "Your people rolling off in the next 30 days",
                            f"{p['name']} rolls off {p['account']} on {_fmt(p['planned_rolloff'])}", f"/employees/{p['emp_id']}", action=False)

    # ---------- HR (per IBU)
    hr = rows(conn, "SELECT u.user_id, e.ibu_id FROM users u JOIN employees e ON e.emp_id=u.user_id WHERE u.app_role='hr'")
    certs = {r["ibu_id"]: r for r in rows(conn, """SELECT e.ibu_id, count(*) n, sum(c.proof_file IS NOT NULL) with_proof
                                                   FROM certifications c JOIN employees e USING(emp_id)
                                                   WHERE c.verification_status='pending' GROUP BY 1""")}
    plans = rows(conn, "SELECT plan_id, created_by, demand_id FROM training_plans WHERE status='pending'")
    idle = defaultdict(list)
    week_ago = (today - timedelta(days=7)).isoformat()
    for d in rows(conn, """SELECT demand_id, role_title, positions, ibu_id, match_stats FROM demands
                           WHERE status='Open' AND created_on <= ?""", (week_ago,)):
        st = json.loads(d["match_stats"]) if d["match_stats"] else {}
        if st.get("fully_matching_in_time", 0) >= d["positions"] and not sum(counts[d["demand_id"]].get(s, 0) for s in ACTIVE):
            idle[d["ibu_id"]].append(d)
    bench = {r["ibu_id"]: r for r in rows(conn, """SELECT e.ibu_id, count(*) n, sum(r.bench_aging_days > 60) long
                                                   FROM residency_snapshot r JOIN employees e USING(emp_id)
                                                   WHERE r.status IN ('bench','training') GROUP BY 1""")}
    for h in hr:
        uid, ibu = h["user_id"], h["ibu_id"]
        c = certs.get(ibu)
        if c and c["n"]:
            out[uid].add("hr", f"HR — {ibu}", f"{c['n']} certificates waiting for review ({c['with_proof'] or 0} with proof attached)",
                         "/certifications")
        mine = [p for p in plans if p["created_by"] != uid]
        if mine:
            out[uid].add("hr", f"HR — {ibu}", f"{len(mine)} training plans waiting for HR approval", "/training?tab=plans")
        for d in idle.get(ibu, [])[:3]:
            out[uid].add("hr", f"HR — {ibu}", f"{d['demand_id']} · {d['role_title']} has enough ready internal candidates "
                                              f"but nobody has been shortlisted in a week", f"/demands/{d['demand_id']}")
        b = bench.get(ibu)
        if b and b["long"]:
            out[uid].add("hr", f"HR — {ibu}", f"{b['long']} of {b['n']} available people in {ibu} have been unallocated for more than 60 days",
                         "/upskilling", action=False)

    # ---------- everyone as an employee
    for m in rows(conn, """SELECT m.emp_id, m.status, m.demand_id, d.role_title, a.name account FROM matches m
                           JOIN demands d ON d.demand_id=m.demand_id LEFT JOIN accounts a ON a.account_id=d.account_id
                           WHERE m.status IN ({}) AND m.updated_on >= ?""".format(",".join("?" * len(ACTIVE))), (*ACTIVE, since14)):
        out[m["emp_id"]].add("me", "About you", f"You were {STATUS_WORD[m['status']]} for {m['role_title']}"
                                                + (f" ({m['account']})" if m["account"] else ""), "/me", action=False)
    for e in rows(conn, """SELECT t.emp_id, c.title, t.start_date, t.mode FROM training_enrollments t JOIN courses c USING(course_id)
                           WHERE t.status='scheduled' AND t.start_date BETWEEN ? AND ?""", (t, soon14)):
        out[e["emp_id"]].add("me", "About you", f"Training starts {_fmt(e['start_date'])}: {e['title']} ({e['mode']})", "/me")
    for c in rows(conn, """SELECT emp_id, name, verification_status, review_note FROM certifications
                           WHERE verification_status='rejected' OR (verification_status='pending' AND created_on IS NOT NULL
                           AND proof_file IS NULL)"""):
        if c["verification_status"] == "rejected":
            out[c["emp_id"]].add("me", "About you", f"Your {c['name']} certificate was rejected"
                                                    + (f": {c['review_note']}" if c["review_note"] else "") + " — re-submit with new proof", "/me")
        else:
            out[c["emp_id"]].add("me", "About you", f"Attach proof to your {c['name']} certificate so HR can verify it", "/me")
    for r in rows(conn, """SELECT u.emp_id, s.name, u.relevant_demands, u.training_days FROM upskill_recs u JOIN skills s USING(skill_id)
                           WHERE u.rank=1"""):
        out[r["emp_id"]].add("me", "About you", f"Top skill to learn while you're available: {r['name']} (~{r['training_days']} days of "
                                                f"training) — see why on your profile", "/me", action=False)
    return {uid: s.list() for uid, s in out.items()}


# ---------------------------------------------------------------- summaries
PHRASES = {                     # section key → how to say "n" of them
    "demands": lambda n, a: f"{n} open demand{'s' if n != 1 else ''}" + (f" ({a} need{'s' if a == 1 else ''} action)" if a else ""),
    "approvals": lambda n, a: f"{n} release approval{'s' if n != 1 else ''} waiting for you",
    "residency": lambda n, a: f"{n} of your people past the residency limit",
    "residency_soon": lambda n, a: f"{n} more reaching it soon",
    "rolloff": lambda n, a: f"{n} rolling off in the next 30 days",
    "hr": lambda n, a: f"{n} HR item{'s' if n != 1 else ''} for your IBU",
    "me": lambda n, a: f"{n} update{'s' if n != 1 else ''} about you",
}
ORDER = ["approvals", "demands", "residency", "residency_soon", "rolloff", "hr", "me"]


def template_summary(sections: list[dict]) -> str:
    by = {s["key"]: s for s in sections}
    bits = [PHRASES[k](len(by[k]["items"]) + by[k]["more"], by[k]["actions"]) for k in ORDER if k in by]
    if not bits:
        return "Nothing needs your attention this week."
    first = next((by[k]["items"][0]["text"] for k in ORDER if k in by and by[k]["actions"]), None)
    text = "This week: " + "; ".join(bits) + "."
    if first:
        text += f" Start with: {first}."
    return text


class _Summary(BaseModel):
    summary: str


SUMMARY_SYSTEM = """You write the opening paragraph of a weekly work digest for one person at an IT services company.
Write 2-3 plain sentences (max 70 words): what needs their attention first and why, then what else is there.
Use ONLY the items given — never invent names, numbers, dates or advice. No greeting, no sign-off, no bullet points.
Return JSON {"summary": "..."}."""


def ai_summary(sections: list[dict]) -> tuple[str | None, str]:
    from .explain import numbers_ok                   # same number check as shortlist explanations
    brief = [{"section": s["title"], "items": [i["text"] for i in s["items"]], "more": s["more"], "needing_action": s["actions"]}
             for s in sections]
    data, source = llm.generate_json(SUMMARY_SYSTEM, json.dumps(brief, ensure_ascii=False), _Summary)
    text = (data or {}).get("summary", "").strip() if isinstance(data, dict) else ""
    if not text:
        return None, source
    facts = {"items": brief}
    if not numbers_ok(text, facts) and len(text) <= 600:
        return None, "template (AI text failed the fact check)"
    return (text, "gemini") if len(text) <= 600 else (None, "template (AI text too long)")


def ensure_ai_summary(conn, d: dict) -> dict:
    """Upgrade a digest's template summary to a Gemini one (cached) when Gemini is available."""
    if d.get("summary_source") == "gemini" or llm.mode()["mode"] != "gemini":
        return d
    items = d["items"] if isinstance(d["items"], list) else json.loads(d["items"])
    text, source = ai_summary(items)
    if text:
        conn.execute("UPDATE digests SET summary=?, summary_source='gemini' WHERE id=?", (text, d["id"]))
        conn.commit()
        d = {**d, "summary": text, "summary_source": "gemini"}
    return d


def _headline(sections: list[dict]) -> str:
    acts = sum(s["actions"] for s in sections)
    total = sum(len(s["items"]) + s["more"] for s in sections)
    return (f"{acts} things need your attention" if acts != 1 else "1 thing needs your attention") if acts else f"{total} update{'s' if total != 1 else ''}"


def generate(conn, send_email: bool = True) -> dict:
    """Build this week's digests for everyone (replacing any already made for the week) and email linked addresses."""
    from .mail import compose, intake                    # local import: mail depends on services
    t0 = time.time()
    period = period_for(config.as_of())
    built = build(conn)
    conn.execute("DELETE FROM digests WHERE period=?", (period,))
    names = {r["user_id"]: r["first_name"] for r in rows(conn, """SELECT u.user_id, e.first_name FROM users u
                                                                  JOIN employees e ON e.emp_id=u.user_id""")}
    linked = {r["user_id"]: r["address"] for r in rows(conn, "SELECT user_id, address FROM mail_aliases ORDER BY created_on")}
    made = emailed = failed = 0
    for uid, sections in built.items():
        if uid not in names or not sections:
            continue
        head = _headline(sections)
        n = sum(len(s["items"]) + s["more"] for s in sections)
        conn.execute("""INSERT INTO digests (user_id, period, created_on, headline, items, item_count, summary, summary_source)
                        VALUES (?,?,?,?,?,?,?, 'template')""",
                     (uid, period, _now(), head, json.dumps(sections), n, template_summary(sections)))
        made += 1
    conn.commit()
    if send_email:
        for uid, addr in linked.items():
            d = one(conn, "SELECT * FROM digests WHERE user_id=? AND period=?", (uid, period))
            if not d:
                continue
            d = ensure_ai_summary(conn, d)
            text, h = compose.digest(names.get(uid, ""), _fmt(period), d["headline"], json.loads(d["items"]), d.get("summary"))
            res = intake.send(conn, addr, f"Your EvolveX digest — week of {_fmt(period)}: {d['headline']}", text, h,
                              "digest", user_id=uid)
            ok = res.get("status") not in ("failed", "off")
            emailed += ok
            failed += not ok
            conn.execute("UPDATE digests SET emailed=?, email_status=? WHERE id=?", (int(ok), res.get("status"), d["id"]))
        conn.commit()
    return {"period": period, "digests": made, "emailed": emailed, "email_failed": failed, "seconds": round(time.time() - t0, 1)}


def for_user(conn, user_id: str, period: str | None = None) -> dict:
    hist = rows(conn, "SELECT id, period, headline, item_count, read_on, emailed FROM digests WHERE user_id=? ORDER BY period DESC LIMIT 12",
                (user_id,))
    q = "SELECT * FROM digests WHERE user_id=? AND period=?" if period else "SELECT * FROM digests WHERE user_id=? ORDER BY period DESC LIMIT 1"
    d = one(conn, q, (user_id, period) if period else (user_id,))
    if period and not d:
        raise NotFound("No digest for that week")
    if d:
        d["items"] = json.loads(d["items"])
        d["emailed"] = bool(d["emailed"])
        d = ensure_ai_summary(conn, d)
    last = one(conn, "SELECT max(created_on) at FROM digests")
    return {"digest": d, "history": hist, "last_generated": last["at"] if last else None,
            "linked_address": (one(conn, "SELECT address FROM mail_aliases WHERE user_id=? LIMIT 1", (user_id,)) or {}).get("address")}


def mark_read(conn, user_id: str, digest_id: int) -> dict:
    d = one(conn, "SELECT id FROM digests WHERE id=? AND user_id=?", (digest_id, user_id))
    if not d:
        raise NotFound("Digest not found")
    conn.execute("UPDATE digests SET read_on=coalesce(read_on, ?) WHERE id=?", (_now(), digest_id))
    conn.commit()
    return {"ok": True}


def weekly_due(now: datetime | None = None) -> bool:
    now = now or datetime.now()
    return now.strftime("%a").lower()[:3] == config.DIGEST_DAY
