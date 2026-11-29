"""Email intake, shareable shortlists and weekly digests (service level, offline: test mailbox + a fake IMAP/SMTP transport)."""
import json
import shutil
from datetime import datetime, timedelta, timezone

import pytest

from app import config
from app.db import connect, one, rows
from app.migrations import ensure_schema
from app.services import digests, matching, sharing
from app.services.chat import rules
from app.services.chat.context import ChatContext
from app.services.errors import BadRequest, Forbidden, NotFound
from app.services.mail import intake, message, transport


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    d = tmp_path_factory.mktemp("mail")
    shutil.copy(config.DB_PATH, d / "coforce.db")
    return str(d / "coforce.db")


@pytest.fixture(scope="module")
def conn(db):
    c = connect(db)
    ensure_schema(c)
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _test_mode(monkeypatch):
    monkeypatch.setattr(config, "MAIL_MODE", "test")
    monkeypatch.setattr(config, "MAIL_REQUIRE_AUTH", False)
    monkeypatch.setattr(config, "MAIL_ALLOWED_DOMAINS", ["coforce.com"])
    transport.use(None)
    yield
    transport.use(None)


def user(conn, role, n=0):
    return one(conn, """SELECT u.user_id, u.email, u.app_role, e.first_name, e.last_name, e.ibu_id FROM users u
                        JOIN employees e ON e.emp_id=u.user_id WHERE u.app_role=? AND e.status!='notice'
                        ORDER BY u.user_id LIMIT 1 OFFSET ?""", (role, n))


def raw(sender, subject, body, **kw):
    return message.build_incoming(sender, "Someone", config.MAIL_ADDRESS, subject, body, **kw)


# ---------------------------------------------------------------- reading email
def test_strip_quoted_and_subjects():
    gmail = "Location: Pune\n\nThanks,\nRavi\n\nOn Sun, 29 Nov 2026 at 14:41, Coforce Talent <demands@coforce.com>\nwrote:\n> Positions:"
    assert message.strip_quoted(gmail) == "Location: Pune\n\nThanks,\nRavi"
    outlook = "Go ahead\n\nFrom: Coforce Talent <demands@coforce.com>\nSent: Sunday\nTo: Ravi\nPositions: 9"
    assert message.strip_quoted(outlook) == "Go ahead"
    assert message.strip_quoted(f"Pune\n{message.REPLY_MARKER}\nPositions: 9") == "Pune"
    assert message.strip_quoted("Need 2 Java devs\n-- \nRavi K, Lead") == "Need 2 Java devs"
    assert message.strip_quoted("ok\n> quoted\nmore") == "ok\nmore"
    assert message.clean_subject("RE: Fwd: Re: Need data engineers [Coforce CH0123456789ab]") == "Need data engineers"
    assert message.TAG_RE.search("Re: x [Coforce CH0123456789ab]").group(1) == "CH0123456789ab"


def test_parse_html_attachments_and_auto():
    from email.message import EmailMessage
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = "Ravi <ravi@coforce.com>", config.MAIL_ADDRESS, "Re: x", "<a@b>"
    m["Auto-Submitted"] = "auto-replied"
    m.set_content("plain")
    m.add_alternative("<p>Need <b>2</b> testers</p><blockquote>old <b>Positions: 9</b></blockquote>", subtype="html")
    m.add_attachment(b"%PDF-1.4 x", maintype="application", subtype="pdf", filename="jd.pdf")
    inc = message.parse(bytes(m))
    assert inc.sender == "ravi@coforce.com" and inc.auto and inc.attachments[0].filename == "jd.pdf"
    assert message.html_to_text("<p>Need <b>2</b> testers</p><blockquote>old</blockquote>").startswith("Need 2 testers")
    assert "old" not in message.strip_quoted(message.html_to_text("<p>Need 2</p><blockquote>old</blockquote>"))
    out = message.build("demands@coforce.com", "x@y.com", "Re: hi", "text", "<p>h</p>", in_reply_to="<a@b>", references=["<r@s>"])
    assert out["In-Reply-To"] == "<a@b>" and "<r@s>" in out["References"] and out["Auto-Submitted"] == "auto-replied"


def test_labelled_reply_lines(conn):
    ctx = ChatContext(conn, user(conn, "lead"))
    empty = {"mandatory": [], "nice": [], "locations": []}
    ex = lambda t: rules.extract(t, None, ctx, dict(empty))  # noqa: E731
    assert ex("Client: none")["engagement_none"] and ex("Project: n/a")["project_none"]
    assert ex("Client interview: no")["client_interview"] is False and ex("Client interview: yes")["client_interview"] is True
    assert ex("Over-provisioning: 1.5x")["overprovision_factor"] == 1.5
    assert {s["skill"] for s in ex("need 3 data engineers with PySpark and Databricks")["mandatory_skills"]} == {"SK0023", "SK0040"}


# ---------------------------------------------------------------- intake flow
def test_two_step_thread_to_shortlist(conn):
    lead = user(conn, "lead")
    r1 = intake.send_test(conn, lead, "Need 3 data engineers",
                          "Hi, we need 3 data engineers with PySpark and Databricks for Halion Financial. Thanks")
    assert r1["status"] == "needs_details"
    rep = r1["reply"]
    sid = message.TAG_RE.search(rep["subject"]).group(1)
    assert rep["to_addr"] == lead["email"] and rep["kind"] == "reply" and rep["in_reply_to"]
    assert "the location, the start date" in rep["body_text"] and "Location: \n" in rep["body_text"]
    assert "PySpark (3+)" in rep["body_text"] and "<table" in rep["body_html"]
    # reply on the thread (In-Reply-To only, no tag in the subject) — quoted history must not be re-read
    quoted = "\n".join("> " + l for l in rep["body_text"].splitlines())
    r2 = intake.send_test(conn, lead, "Re: Need 3 data engineers",
                          f"Location: Pune, Hyderabad\nNeeded by: 15 Jan 2027\nClient interview: no\n\nOn Sun, Coforce wrote:\n{quoted}",
                          reply_to=r1["reply_id"])
    assert r2["status"] == "shortlist_sent" and r2["demand_id"]
    d = one(conn, "SELECT * FROM demands WHERE demand_id=?", (r2["demand_id"],))
    assert d["positions"] == 3 and d["needed_by"] == "2027-01-15" and d["client_interview"] == 0 and d["source"] == "chatbot"
    body = r2["reply"]["body_text"]
    assert f"I've raised {r2['demand_id']}" in body and "/share/" in body and " 1. " in body and sid in r2["reply"]["subject"]
    assert one(conn, "SELECT count(*) n FROM share_links WHERE demand_id=? AND source='email'", (r2["demand_id"],))["n"] == 1
    # a third reply on a finished thread re-sends the shortlist instead of starting over
    r3 = intake.send_test(conn, lead, "", "thanks!", reply_to=r2["reply_id"])
    assert r3["status"] == "shortlist_sent" and r3["demand_id"] == r2["demand_id"] and "already raised" in r3["reply"]["body_text"]


def test_one_email_with_jd_attachment(conn):
    pytest.importorskip("pypdf")
    from tests.test_jd_pdf import JD, make_pdf
    import base64
    mgr = user(conn, "manager")
    r = intake.send_test(conn, mgr, "Fwd: JD", "Please staff this. Client interview: yes",
                         attachment_name="jd.pdf", attachment_base64=base64.b64encode(make_pdf(JD)).decode())
    assert r["status"] == "shortlist_sent", r
    d = one(conn, "SELECT role_title, positions, needed_by FROM demands WHERE demand_id=?", (r["demand_id"],))
    assert d == {"role_title": "Senior Data Engineer", "positions": 3, "needed_by": "2027-01-15"}
    assert "Read the attached jd.pdf" in r["reply"]["body_text"]


def test_who_gets_served(conn):
    out = lambda: one(conn, "SELECT count(*) n FROM mail_messages WHERE direction='out'")["n"]  # noqa: E731
    n0 = out()
    assert intake.handle(conn, raw("stranger@gmail.com", "Need devs", "need 2 java devs"))["status"] == "ignored"
    assert out() == n0                                                           # no backscatter outside the company
    r = intake.handle(conn, raw("nobody@coforce.com", "Need devs", "need 2 java devs"))
    assert r["status"] == "rejected" and out() == n0 + 1
    emp = user(conn, "employee")
    r = intake.handle(conn, raw(emp["email"], "Need devs", "need 2 java devs"))
    assert r["status"] == "rejected" and "Only leads, managers and HR" in intake.get_message(conn, {"app_role": "hr"}, r["reply_id"])["body_text"]
    from email.message import EmailMessage
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Auto-Submitted"] = user(conn, "lead")["email"], config.MAIL_ADDRESS, "Out of office", "auto-replied"
    m.set_content("I am away")
    assert intake.handle(conn, bytes(m))["status"] == "ignored"
    assert intake.handle(conn, raw(config.MAIL_ADDRESS, "loop", "x"))["status"] == "ignored"


def test_spf_dkim_and_rate_limit(conn, monkeypatch):
    lead = user(conn, "lead", 1)
    monkeypatch.setattr(config, "MAIL_REQUIRE_AUTH", True)
    assert "verified" in intake.handle(conn, raw(lead["email"], "x", "need 2 testers"))["error"]
    monkeypatch.setattr(config, "MAIL_REQUIRE_AUTH", False)
    monkeypatch.setattr(config, "MAIL_MAX_REPLIES_PER_HOUR", 1)
    assert intake.handle(conn, raw(lead["email"], "Need testers", "need 2 testers"))["status"] == "needs_details"
    assert "too many" in intake.handle(conn, raw(lead["email"], "Need more", "need 2 testers"))["error"]


def test_linked_address_and_cancel(conn):
    lead = user(conn, "lead", 2)
    other = user(conn, "lead", 3)
    with pytest.raises(Forbidden):
        intake.add_alias(conn, lead, "me@gmail.com", other["user_id"])
    with pytest.raises(BadRequest):
        intake.add_alias(conn, lead, other["email"])
    a = intake.add_alias(conn, lead, "Me.Lead@Gmail.com")
    assert a["address"] == "me.lead@gmail.com" and a["user_id"] == lead["user_id"]
    r = intake.handle(conn, raw("me.lead@gmail.com", "Need 2 QA engineers", "need 2 QA engineers with Selenium in Pune"))
    assert r["status"] == "needs_details"
    assert intake.get_message(conn, {"app_role": "hr"}, r["reply_id"])["to_addr"] == "me.lead@gmail.com"
    sid = one(conn, "SELECT session_id FROM mail_messages WHERE id=?", (r["incoming_id"],))["session_id"]
    tagged = raw("me.lead@gmail.com", f"Re: Need 2 QA engineers [Coforce {sid}]", "cancel")
    intake.handle(conn, tagged)
    st = json.loads(one(conn, "SELECT state FROM chat_sessions WHERE session_id=?", (sid,))["state"])
    assert st["draft"]["mandatory"] == [] and st["phase"] == "collect"
    intake.remove_alias(conn, lead, "me.lead@gmail.com")
    assert intake.resolve_user(conn, "me.lead@gmail.com") is None


def test_real_mailbox_polling_with_fake_server(conn, db, monkeypatch):
    lead = user(conn, "lead", 4)

    class Fake:
        name = "imap"
        sent = []

        def __init__(self):
            self.inbox = [raw(lead["email"], "Need 2 Java developers", "need 2 java developers with Spring Boot in Pune by 20 Jan 2027"),
                          b"not an email at all"]

        def fetch(self, limit=25):
            out, self.inbox = self.inbox, []
            return out

        def send(self, msg):
            Fake.sent.append(msg)
            return "sent"

    monkeypatch.setattr(config, "MAIL_MODE", "imap")
    monkeypatch.setattr(config, "DB_PATH", db)
    transport.use(Fake())
    res = intake.poll_once()
    assert res["status"] == "ok" and res["processed"] == 2
    assert any(r["status"] in ("shortlist_sent", "needs_details") for r in res["results"])
    assert Fake.sent and Fake.sent[0]["To"] == lead["email"] and Fake.sent[0]["In-Reply-To"]
    with pytest.raises(BadRequest):
        intake.send_test(conn, lead, "x", "y")                                 # test mailbox is off in imap mode


def test_imap_needs_configuration(monkeypatch):
    monkeypatch.setattr(config, "MAIL_MODE", "imap")
    monkeypatch.setattr(config, "MAIL_IMAP_HOST", "")
    st = intake.status()
    assert not st["ready"] and "COFORCE_MAIL_IMAP_HOST" in st["config_error"]


# ---------------------------------------------------------------- shareable shortlists
def _demand_with_matches(conn):
    did = one(conn, "SELECT demand_id FROM demands WHERE status='Open' ORDER BY demand_id LIMIT 1")["demand_id"]
    matching.run_and_store(conn, did)
    return did


def test_share_link_lifecycle(conn):
    did = _demand_with_matches(conn)
    lead, hr = user(conn, "lead"), user(conn, "hr")
    s = sharing.create(conn, lead, did)
    assert s["candidates"] == 10 and not s["hr_reviewed"] and s["url"].endswith("/share/" + s["token"])
    pub = sharing.get_public(conn, s["token"])
    assert pub["demand"]["demand_id"] == did and len(pub["candidates"]) == 10
    assert "email" not in json.dumps(pub).lower()                               # no contact details on the public page
    cands = matching.list_matches(conn, did)["candidates"]
    pick = [cands[2]["emp_id"], cands[0]["emp_id"]]
    h = sharing.create(conn, hr, did, pick, note="Reviewed with RMG", notes={pick[0]: "Strong on client calls"}, days=3)
    hp = sharing.get_public(conn, h["token"])
    assert h["hr_reviewed"] and [c["emp_id"] for c in hp["candidates"]] == pick and hp["candidates"][0]["note"] == "Strong on client calls"
    assert sharing.list_for_demand(conn, did)[0]["views"] >= 1
    with pytest.raises(Forbidden):
        sharing.revoke(conn, user(conn, "lead", 5), s["token"])
    sharing.revoke(conn, hr, s["token"])                                        # HR may revoke anyone's link
    with pytest.raises(NotFound, match="isn't valid"):
        sharing.get_public(conn, s["token"])
    conn.execute("UPDATE share_links SET expires_on=? WHERE token=?",
                 ((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds"), h["token"]))
    with pytest.raises(NotFound, match="expired"):
        sharing.get_public(conn, h["token"])
    with pytest.raises(BadRequest):
        sharing.create(conn, lead, did, ["CF999999"])
    with pytest.raises(NotFound):
        sharing.get_public(conn, "nope")


# ---------------------------------------------------------------- weekly digests
def test_weekly_digests(conn):
    for d in rows(conn, "SELECT demand_id FROM demands WHERE status='Open'"):
        matching.run_and_store(conn, d["demand_id"])
    mgr = one(conn, """SELECT e.reporting_manager_id AS uid FROM residency_snapshot r JOIN employees e USING(emp_id)
                       WHERE r.rotation_due=1 AND e.reporting_manager_id IS NOT NULL LIMIT 1""")["uid"]
    intake.add_alias(conn, {"user_id": mgr, "app_role": "manager", "email": ""}, "boss@example.com")
    res = digests.generate(conn)
    assert res["digests"] > 100 and res["emailed"] == 1 and res["period"] == digests.period_for(config.as_of())
    mine = digests.for_user(conn, mgr)
    d = mine["digest"]
    assert d["emailed"] and mine["linked_address"] == "boss@example.com"
    assert any(s["key"] == "residency" for s in d["items"]) and "attention" in d["headline"]
    mail = one(conn, "SELECT * FROM mail_messages WHERE kind='digest' AND to_addr='boss@example.com'")
    assert "digest" in mail["subject"].lower() and "past the residency limit" in mail["body_text"]
    digests.mark_read(conn, mgr, d["id"])
    assert digests.for_user(conn, mgr)["digest"]["read_on"]
    again = digests.generate(conn, send_email=False)                            # re-running the week replaces, not duplicates
    assert again["digests"] == res["digests"]
    assert one(conn, "SELECT count(*) n FROM digests WHERE user_id=?", (mgr,))["n"] == 1
    hr = one(conn, "SELECT user_id FROM users WHERE app_role='hr' ORDER BY user_id LIMIT 1")["user_id"]
    assert any(s["key"] == "hr" for s in digests.for_user(conn, hr)["digest"]["items"])
    with pytest.raises(NotFound):
        digests.mark_read(conn, hr, d["id"])


def test_digest_schedule(monkeypatch):
    monkeypatch.setattr(config, "DIGEST_DAY", "mon")
    assert digests.weekly_due(datetime(2026, 11, 30)) and not digests.weekly_due(datetime(2026, 11, 29))
    assert digests.period_for(datetime(2026, 11, 25).date()) == "2026-11-23"
