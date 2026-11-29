"""Stage A: shortlist explanations and digest summaries (Gemini faked offline; template fallback; fact check; cache)."""
import json
import re
import shutil

import pytest

from app import config
from app.db import connect, one, rows
from app.migrations import ensure_schema
from app.services import digests, explain, matching, sharing
from app.services.chat import llm
from app.services.mail import intake


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    d = tmp_path_factory.mktemp("ai")
    shutil.copy(config.DB_PATH, d / "coforce.db")
    c = connect(str(d / "coforce.db"))
    ensure_schema(c)
    yield c
    c.close()


@pytest.fixture(scope="module")
def demand(conn):
    did = one(conn, "SELECT demand_id FROM demands WHERE status='Open' AND role_family='QA' ORDER BY demand_id LIMIT 1")["demand_id"]
    matching.run_and_store(conn, did)
    return did


class FakeGemini:
    """Stands in for llm.generate_json: writes a grounded sentence, except one candidate gets an invented number."""
    def __init__(self, bad_emp=None, fail=False):
        self.calls, self.bad_emp, self.fail = 0, bad_emp, fail

    def __call__(self, system, prompt, schema):
        self.calls += 1
        if self.fail:
            return None, "template (Gemini error)"
        data = json.loads(prompt)
        if "candidates" in data:
            return {"items": [{"emp_id": c["emp_id"],
                               "text": (f"Meets {c['mandatory_met']} of {c['mandatory_total']} mandatory skills and is "
                                        f"{c['pool']}." if c["emp_id"] != self.bad_emp else "Has 17 years on Kafka.")}
                              for c in data["candidates"]]}, "gemini"
        first = data[0]
        return {"summary": f"Start with {first['section'].lower()}: {first['items'][0]}"}, "gemini"


@pytest.fixture
def gemini_on(monkeypatch):
    monkeypatch.setattr(llm, "mode", lambda: {"mode": "gemini", "model": "fake", "reason": None})
    def use(fake):
        monkeypatch.setattr(llm, "generate_json", fake)
        return fake
    return use


def test_template_explanations_without_gemini(conn, demand):
    assert llm.generate_json("x", "{}", None) == (None, "template")
    res = explain.for_demand(conn, demand, top=5)
    assert res["source"] == "template" and len(res["explanations"]) == 5
    for e in res["explanations"].values():
        assert e["source"] == "template" and "mandatory skills" in e["text"] and len(e["text"]) < 400
        assert not re.search(r"\d{4}-\d{2}-\d{2}", e["text"])            # dates read "9 Dec", not ISO


def test_fact_check():
    f = {"mandatory_met": 3, "mandatory_total": 4, "ready_by": "4 Dec", "skills_met": ["SAP S/4HANA level 3, verified"],
         "bench_days": 27}
    assert explain.grounded("Meets 3 of 4 mandatory skills; ready by 4 Dec after 27 days on bench.", f)
    assert explain.grounded("Strong on SAP S/4HANA at level 3.", f)
    assert not explain.grounded("Has 12 years of experience.", f)
    assert not explain.grounded("x" * 500, f)


def test_gemini_explanations_checked_and_cached(conn, demand, gemini_on):
    conn.execute("DELETE FROM match_explanations WHERE demand_id=?", (demand,))
    top = [c for c in matching.list_matches(conn, demand)["candidates"]][:4]
    fake = gemini_on(FakeGemini(bad_emp=top[1]["emp_id"]))
    ex = explain.for_candidates(conn, demand, top)
    assert fake.calls == 1                                           # one call for the whole shortlist
    assert ex[top[0]["emp_id"]]["source"] == "gemini" and "mandatory skills" in ex[top[0]["emp_id"]]["text"]
    bad = ex[top[1]["emp_id"]]
    assert bad["source"].startswith("template (AI text failed") and "17 years" not in bad["text"]
    again = explain.for_candidates(conn, demand, top[:1])
    assert fake.calls == 1 and again[top[0]["emp_id"]]["source"] == "gemini"      # cached
    changed = dict(top[0], score=top[0]["score"] - 7, fit_label="Trainable")         # facts changed → regenerated
    explain.for_candidates(conn, demand, [changed])
    assert fake.calls == 2


def test_gemini_outage_falls_back(conn, demand, gemini_on):
    conn.execute("DELETE FROM match_explanations WHERE demand_id=?", (demand,))
    gemini_on(FakeGemini(fail=True))
    ex = explain.for_demand(conn, demand, top=3)["explanations"]
    assert all(e["source"] == "template (Gemini error)" and e["text"] for e in ex.values())


def test_share_snapshot_and_email_carry_explanations(conn, demand, monkeypatch):
    lead = one(conn, """SELECT u.user_id, u.email, u.app_role, e.first_name, e.last_name, e.ibu_id FROM users u
                        JOIN employees e ON e.emp_id=u.user_id WHERE u.app_role='lead' ORDER BY u.user_id LIMIT 1""")
    s = sharing.create(conn, lead, demand)
    pub = sharing.get_public(conn, s["token"])
    assert all(c["why"] and c["why_source"] for c in pub["candidates"])
    monkeypatch.setattr(config, "MAIL_MODE", "test")
    r = intake.send_test(conn, lead, "Need 2 QA engineers",
                         "need 2 QA engineers with Manual Testing and Selenium in Pune by 20 Jan 2027. Client: none")
    assert r["status"] == "shortlist_sent"
    assert "Why: " in r["reply"]["body_text"] and "mandatory skills" in r["reply"]["body_html"]


def test_digest_summaries(conn, gemini_on, monkeypatch):
    res = digests.generate(conn, send_email=False)
    assert res["digests"] > 0
    d = one(conn, "SELECT * FROM digests WHERE summary IS NOT NULL ORDER BY item_count DESC LIMIT 1")
    assert d["summary_source"] == "template" and d["summary"].startswith("This week:")
    sections = json.loads(d["items"])
    assert "Start with:" in digests.template_summary(sections) or not any(s["actions"] for s in sections)
    assert digests.template_summary([]) == "Nothing needs your attention this week."
    fake = gemini_on(FakeGemini())
    out = digests.for_user(conn, d["user_id"])["digest"]
    assert out["summary_source"] == "gemini" and out["summary"].startswith("Start with") and fake.calls == 1
    digests.for_user(conn, d["user_id"])
    assert fake.calls == 1                                            # cached in the digest row
    # an AI summary with an invented number is refused
    conn.execute("UPDATE digests SET summary_source='template' WHERE id=?", (d["id"],))
    monkeypatch.setattr(llm, "generate_json", lambda *a: ({"summary": "You have 4321 urgent tasks."}, "gemini"))
    assert digests.for_user(conn, d["user_id"])["digest"]["summary_source"] == "template"
