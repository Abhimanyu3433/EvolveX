"""End-to-end API tests (need fastapi + httpx). Run: cd backend && pytest -q"""
import base64
import shutil

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db = tmp_path_factory.mktemp("api") / "evolvex.db"
    shutil.copy(config.DB_PATH, db)
    config.DB_PATH = str(db)
    import os
    os.environ["EVOLVEX_NIGHTLY_AT"] = "off"           # no background scheduler during tests
    from app.main import app
    with TestClient(app) as c:
        yield c


def login(client, role):
    demo = client.get("/api/auth/demo-users").json()
    email = next((u["email"] for u in demo["users"] if u["app_role"] == role), None)
    if email is None:                                  # the login page lists manager, HR and employee only
        from app import config
        from app.db import connect, scalar
        conn = connect(config.DB_PATH)
        email = scalar(conn, """SELECT u.email FROM users u JOIN employees e ON e.emp_id=u.user_id
                                WHERE u.app_role=? AND e.status != 'notice' ORDER BY u.user_id LIMIT 1""", (role,))
        conn.close()
    r = client.post("/api/auth/login", json={"email": email, "password": demo["password"]})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()["user"]


def test_health(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["employees"] == 10000


def test_admin_jobs(client):
    h, _ = login(client, "manager")
    assert client.get("/api/admin/jobs", headers=h).status_code == 200
    e, _ = login(client, "employee")
    assert client.post("/api/admin/jobs/nightly", headers=e).status_code == 403


def test_auth_required(client):
    assert client.get("/api/employees").status_code == 401


def test_bad_login(client):
    assert client.post("/api/auth/login", json={"email": "nobody@evolvex.com", "password": "x"}).status_code == 401


def test_manager_dashboard_and_search(client):
    h, _ = login(client, "manager")
    s = client.get("/api/residency/summary", headers=h).json()
    assert s["headcount"] == 10000
    assert client.get("/api/residency/heatmap?ibu_id=BFS", headers=h).status_code == 200
    r = client.get("/api/employees", params={"skills": "pyspark,databricks", "min_proficiency": 3, "status": "bench"}, headers=h)
    assert r.status_code == 200 and r.json()["resolved_skills"] == ["PySpark", "Databricks"]
    emp = r.json()["items"][0]["emp_id"]
    assert client.get(f"/api/employees/{emp}", headers=h).json()["emp_id"] == emp


DEMAND = {"role_title": "Data Engineer", "ibu_id": "BFS", "positions": 2, "grade_min": "A2", "grade_max": "B1",
          "exp_min": 2, "exp_max": 8, "locations": ["Bengaluru", "Pune", "Hyderabad"], "work_mode": "Hybrid",
          "needed_by": "2027-01-15", "mandatory_skills": [{"skill": "pyspark", "min_proficiency": 3}, {"skill": "sql"}],
          "nice_skills": [{"skill": "databricks"}], "overprovision_factor": 1.5}


def test_demand_matching_flow(client):
    h, _ = login(client, "lead")
    s = client.post("/api/demands/supply-check", json=DEMAND, headers=h)
    assert s.status_code == 200, s.text
    assert s.json()["needed"] == 3 and s.json()["role_family"] == "DATA_ENG"
    bad = client.post("/api/demands/supply-check", json={**DEMAND, "mandatory_skills": [{"skill": "zzqqxx"}]}, headers=h)
    assert bad.status_code == 400
    r = client.post("/api/demands", json=DEMAND, headers=h)
    assert r.status_code == 200, r.text
    did = r.json()["demand_id"]
    assert client.get("/api/demands", params={"mine": True}, headers=h).json()["total"] >= 1
    m = client.get(f"/api/demands/{did}/matches", headers=h).json()
    first = m["candidates"][0]
    a = client.post(f"/api/demands/{did}/matches/{first['emp_id']}/action", json={"action": "shortlist"}, headers=h)
    assert a.status_code == 200 and a.json()["status"] == "shortlisted"
    bad = client.post(f"/api/demands/{did}/matches/{first['emp_id']}/action", json={"action": "select"}, headers=h)
    assert bad.status_code == 400
    assert client.post(f"/api/demands/{did}/match", headers=h).status_code == 200
    assert client.get("/api/approvals", headers=h).status_code == 200
    e, _ = login(client, "employee")
    assert client.get("/api/demands", headers=e).status_code == 403


def test_chat_flow(client):
    h, _ = login(client, "lead")
    assert client.get("/api/chat/demand/status", headers=h).json()["mode"] in ("rules", "gemini")
    s = client.post("/api/chat/demand/sessions", headers=h).json()
    sid = s["session_id"]
    for msg in ["I need 2 data engineers", "pyspark, sql", "3", "none", "3-6 years", "none", "Pune", "in 30 days"]:
        r = client.post(f"/api/chat/demand/sessions/{sid}/messages", json={"text": msg}, headers=h)
        assert r.status_code == 200, r.text
    r = client.post(f"/api/chat/demand/sessions/{sid}/messages", json={"text": "create demand"}, headers=h).json()
    assert r["phase"] == "created" and r["demand_id"]
    assert any(x["session_id"] == sid for x in client.get("/api/chat/demand/sessions", headers=h).json())
    e, _ = login(client, "employee")
    assert client.post("/api/chat/demand/sessions", headers=e).status_code == 403


def test_training_flow(client):
    h, _ = login(client, "lead")
    d = client.post("/api/demands", json={**DEMAND, "positions": 3, "needed_by": "2027-01-29"}, headers=h).json()
    pv = client.post("/api/training/plans/preview", json={"demand_id": d["demand_id"]}, headers=h)
    assert pv.status_code == 200, pv.text
    r = client.post("/api/training/plans", json={"demand_id": d["demand_id"]}, headers=h)
    if r.status_code == 400:        # nothing to train for this demand: everyone already fits
        return
    pid = r.json()["plan_id"]
    assert client.post(f"/api/training/plans/{pid}/decision", json={"approve": True}, headers=h).status_code == 403
    hh, _ = login(client, "hr")
    assert client.post(f"/api/training/plans/{pid}/decision", json={"approve": True}, headers=hh).json()["status"] == "approved"
    assert client.get("/api/training/calendar", headers=h).status_code == 200
    assert client.get("/api/training/forecast", headers=h).status_code == 200
    assert client.get("/api/training/onboarding", headers=h).status_code == 200


def test_upskilling_flow(client):
    e, me = login(client, "employee")
    recs = client.get("/api/me/upskilling", headers=e).json()
    assert recs["emp_id"] == me["user_id"]
    if recs["recommendations"]:
        sid = recs["recommendations"][0]["skill_id"]
        r = client.post(f"/api/me/upskilling/{sid}/start", json={"mode": "self-paced"}, headers=e)
        assert r.status_code in (200, 400), r.text
    assert client.get("/api/upskilling/bench", headers=e).status_code == 403
    h, _ = login(client, "manager")
    ov = client.get("/api/upskilling/bench", params={"page_size": 5}, headers=h).json()
    assert "top_skills" in ov and len(ov["people"]) <= 5
    assert client.get(f"/api/employees/{me['user_id']}/upskilling", headers=h).status_code == 200


def test_jd_pdf_upload(client):
    pytest.importorskip("pypdf")
    import base64
    from tests.test_jd_pdf import JD, make_pdf
    h, _ = login(client, "lead")
    sid = client.post("/api/chat/demand/sessions", headers=h).json()["session_id"]
    r = client.post(f"/api/chat/demand/sessions/{sid}/jd-pdf", headers=h,
                    json={"filename": "jd.pdf", "data_base64": base64.b64encode(make_pdf(JD)).decode()})
    assert r.status_code == 200, r.text
    assert r.json()["draft"]["role_title"] == "Senior Data Engineer"
    bad = client.post(f"/api/chat/demand/sessions/{sid}/jd-pdf", headers=h,
                      json={"filename": "x.pdf", "data_base64": base64.b64encode(b"not a pdf at all").decode()})
    assert bad.status_code == 400


def test_employee_permissions_and_self_service(client):
    h, user = login(client, "employee")
    assert client.get("/api/employees", headers=h).status_code == 403
    assert client.get("/api/residency/summary", headers=h).status_code == 403
    assert client.get("/api/me/profile", headers=h).json()["emp_id"] == user["user_id"]
    other = "EX100001" if user["user_id"] != "EX100001" else "EX100002"
    assert client.get(f"/api/employees/{other}", headers=h).status_code == 403
    r = client.post("/api/me/skills", json={"skill": "langgraph", "proficiency": 2}, headers=h)
    assert r.status_code in (200, 409), r.text
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64).decode()
    r = client.post("/api/me/certifications", headers=h, json={"name": "SnowPro Core Certification", "issuer": "Snowflake",
                                                                "skills": ["snowflake"], "issued_on": "2026-09-01",
                                                                "proof_filename": "snowpro.png", "proof_base64": png})
    assert r.status_code == 200 and r.json()["verification_status"] == "pending"
    cert = r.json()["cert_id"]
    hh, _ = login(client, "hr")
    assert client.post(f"/api/certifications/{cert}/review", json={"approve": True}, headers=hh).json()["verification_status"] == "verified"
    assert client.post(f"/api/certifications/{cert}/review", json={"approve": True}, headers=h).status_code == 403
    proof = client.get(f"/api/certifications/{cert}/proof", headers=h)
    assert proof.status_code == 200 and proof.headers["content-type"] == "image/png"
    assert client.get(f"/api/certifications/{cert}/proof", headers=hh).status_code == 200
    hl, _ = login(client, "lead")
    assert client.get(f"/api/certifications/{cert}/proof", headers=hl).status_code == 403


def test_resume_upload(client):
    pytest.importorskip("pypdf")
    from tests.test_jd_pdf import make_pdf
    h, user = login(client, "employee")
    pdf = make_pdf(["Skills: Python (5 years, advanced), dbt, Apache Kafka (basic)"])
    r = client.post("/api/me/resume/parse", headers=h, json={"filename": "cv.pdf", "data_base64": base64.b64encode(pdf).decode()})
    assert r.status_code == 200, r.text
    picks = [s for s in r.json()["skills"] if not s["locked"]]
    assert picks
    a = client.post("/api/me/resume/apply", headers=h, json={"items": [
        {"skill_id": s["skill_id"], "proficiency": s["suggested_level"], "years_used": s["years_used"]} for s in picks]})
    assert a.status_code == 200 and len(a.json()["added"]) + len(a.json()["updated"]) == len(picks)
    bad = client.post("/api/me/resume/parse", headers=h, json={"filename": "cv.txt", "data_base64": base64.b64encode(b"plain text here").decode()})
    assert bad.status_code == 400


def test_email_share_and_digest_endpoints(client):
    h, lead = login(client, "lead")
    st = client.get("/api/mail/status", headers=h).json()
    assert st["mode"] == "test" and st["address"]
    r = client.post("/api/mail/test/send", headers=h, json={
        "subject": "Need 2 data engineers",
        "body": "need 2 data engineers with PySpark and Databricks in Pune, needed by 15 Jan 2027. Client: none"})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["status"] == "shortlist_sent" and res["reply"]["to_addr"] == lead["email"]
    did = res["demand_id"]
    msgs = client.get("/api/mail/messages", headers=h).json()
    assert {m["direction"] for m in msgs} >= {"in", "out"}
    assert client.get(f"/api/mail/messages/{res['reply_id']}", headers=h).json()["body_html"]
    # shareable shortlist: public read without a token, revocable
    links = client.get(f"/api/demands/{did}/shares", headers=h).json()
    assert links and links[0]["source"] == "email"
    s = client.post(f"/api/demands/{did}/share", headers=h, json={"note": "For the client call", "days": 7}).json()
    pub = client.get(f"/api/share/{s['token']}")
    assert pub.status_code == 200 and pub.json()["note"] == "For the client call" and pub.json()["candidates"]
    assert client.delete(f"/api/share/{s['token']}", headers=h).status_code == 200
    assert client.get(f"/api/share/{s['token']}").status_code == 404
    eh, _ = login(client, "employee")
    assert client.post(f"/api/demands/{did}/share", headers=eh, json={}).status_code == 403
    assert client.post("/api/mail/test/send", headers=eh, json={"subject": "x", "body": "y"}).status_code == 403
    # linked address + digests
    assert client.post("/api/mail/aliases", headers=h, json={"address": "lead.demo@example.com"}).status_code == 200
    assert any(a["address"] == "lead.demo@example.com" for a in client.get("/api/mail/aliases", headers=h).json())
    mh, _ = login(client, "manager")
    run = client.post("/api/admin/digests/run", headers=mh)
    assert run.status_code == 200 and run.json()["digests"] > 0
    assert client.post("/api/admin/digests/run", headers=h).status_code == 403
    me = client.get("/api/digests/me", headers=h).json()
    assert "history" in me and me["linked_address"] == "lead.demo@example.com"
    assert client.delete("/api/mail/aliases/lead.demo@example.com", headers=h).status_code == 200


def test_semantic_endpoints(client):
    h, _ = login(client, "lead")
    st = client.get("/api/semantic/status", headers=h).json()
    assert st["backend"] in ("tfidf", "transformer", "off")
    r = client.get("/api/semantic/search", headers=h, params={"q": "analyst who builds management dashboards", "limit": 5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "results" in body and (not body["ready"] or len(body["results"]) <= 5)
    eh, _ = login(client, "employee")
    assert client.get("/api/semantic/search", headers=eh, params={"q": "anything here"}).status_code == 403
    mh, _ = login(client, "manager")
    assert client.post("/api/admin/semantic/build", headers=mh).status_code == 200
    assert client.post("/api/admin/semantic/build", headers=h).status_code == 403


def test_careers_endpoints(client):
    h, _ = login(client, "lead")
    st = client.get("/api/careers/status", headers=h)
    assert st.status_code == 200 and st.json()["enabled"] is True
    eh, _ = login(client, "employee")
    assert client.get("/api/careers/status", headers=eh).status_code == 403
    assert client.post("/api/admin/careers/build", headers=h).status_code == 403
    mh, _ = login(client, "manager")
    built = client.post("/api/admin/careers/build", headers=mh)
    assert built.status_code == 200, built.text
    assert built.json()["state"] == "ready" and built.json()["examples"] > 0
    bench = client.get("/api/upskilling/bench", headers=h, params={"page_size": 5}).json()
    recs = [r for p in bench["people"] for r in p["recommendations"]]
    assert recs
    emp = bench["people"][0]["emp_id"]
    full = client.get(f"/api/employees/{emp}/upskilling", headers=h).json()["recommendations"]
    assert all("careers" in r["components"] for r in full)


def test_jd_quality_endpoints(client):
    h, _ = login(client, "lead")
    draft = {"role_title": "Senior Data Engineer", "mandatory_skills": [{"skill": "PySpark"}, {"skill": "Manual Testing"}]}
    q = client.post("/api/demands/quality", headers=h, json=draft)
    assert q.status_code == 200, q.text
    assert q.json()["role_family"] == "DATA_ENG" and q.json()["issues"]
    assert client.post("/api/demands/quality/ai-review", headers=h, json=draft).json()["available"] is False
    jd = client.post("/api/demands/jd-draft", headers=h, json=draft).json()
    assert jd["source"] == "template" and "PySpark" in jd["text"]
    did = client.get("/api/demands", headers=h).json()["items"][0]["demand_id"]
    assert "issues" in client.get(f"/api/demands/{did}/quality", headers=h).json()
    saved = client.post(f"/api/demands/{did}/jd", headers=h, json={"jd_text": jd["text"]})
    assert saved.status_code == 200 and saved.json()["jd_text"] == jd["text"]
    eh, _ = login(client, "employee")
    assert client.post("/api/demands/quality", headers=eh, json=draft).status_code == 403


def test_demo_users_are_manager_hr_employee(client):
    demo = client.get("/api/auth/demo-users").json()
    assert [u["app_role"] for u in demo["users"]] == ["manager", "hr", "employee"]


def test_resume_on_file_and_open_demands(client):
    import base64
    from pathlib import Path
    h, me = login(client, "employee")
    pdf = next(Path(__file__).resolve().parents[2].glob("samples/*resume*.pdf"), None)
    if pdf:
        r = client.post("/api/me/resume/parse", headers=h,
                        json={"filename": pdf.name, "data_base64": base64.b64encode(pdf.read_bytes()).decode()})
        assert r.status_code == 200, r.text
        assert client.get("/api/me/profile", headers=h).json()["resume"]["kind"] == "pdf"
        assert client.get(f"/api/employees/{me['user_id']}/resume", headers=h).content[:4] == b"%PDF"
        m, _ = login(client, "manager")
        assert client.get(f"/api/employees/{me['user_id']}/resume", headers=m).status_code == 200
    od = client.get("/api/me/open-demands", headers=h).json()
    assert od["applicable"] and od["counts"]["total"] == len(od["items"]) > 0
    for d in od["items"]:
        assert d["verdict"] in ("ready", "trainable", "not_eligible")
        assert (d["reason"] is None) == d["eligible"]
        assert len(d["gaps"]) == d["mandatory_total"] - d["mandatory_met"]
