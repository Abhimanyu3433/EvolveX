"""JD quality check, AI review (Gemini faked) and JD writer."""
import shutil

import pytest

from app import config
from app.db import connect, one
from app.migrations import ensure_schema
from app.services import jd_quality, jd_writer, matching
from app.services.chat import llm


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    d = tmp_path_factory.mktemp("jdq")
    shutil.copy(config.DB_PATH, d / "evolvex.db")
    c = connect(str(d / "evolvex.db"))
    ensure_schema(c)
    # Check against the generated history only: demands raised in the app (chatbot, form, email…) on a demo
    # database would otherwise change what counts as "usual" for a role.
    c.execute("DELETE FROM demand_skills WHERE demand_id IN (SELECT demand_id FROM demands WHERE source IS NOT NULL)")
    c.commit()
    yield c
    c.close()


def codes(r):
    return {i["code"] for i in r["issues"]}


def names(items):
    return {x["name"] for x in items}


def test_expected_skills_for_a_role(conn):
    exp = jd_quality.expected_skills(conn, "DATA_ENG")
    usual = {e["name"] for e in exp if e["usually_mandatory"]}
    assert {"Python", "SQL", "PySpark"} <= usual and all(e["why"] for e in exp)
    assert jd_quality.expected_skills(conn, None) == []


def test_missing_core_and_suggestions(conn):
    r = jd_quality.analyse(conn, {"role_title": "Senior Data Engineer", "grade_min": "A3", "grade_max": "B1",
                                  "mandatory_skills": [{"skill": "PySpark", "min_proficiency": 4}, {"skill": "Databricks"}]})
    assert r["role_family"] == "DATA_ENG" and "missing_core" in codes(r) and "no_nice" in codes(r)
    fix = next(i["fix"] for i in r["issues"] if i["code"] == "missing_core")
    assert fix["action"] == "add_mandatory" and {"Python", "SQL"} <= names(fix["skills"])
    assert "PySpark" not in names(r["suggested_mandatory"]) and r["suggested_nice"]
    assert 0 < r["score"] < 100 and r["verdict"] in ("good", "needs attention")


def test_overloaded_draft(conn):
    skills = ["Python", "SQL", "PySpark", "Apache Spark", "Databricks", "Snowflake", "Azure Data Factory", "Manual Testing", "Power BI"]
    r = jd_quality.analyse(conn, {"role_title": "Data Engineer", "grade_min": "A2", "grade_max": "A3", "exp_min": 9, "exp_max": 12,
                                  "mandatory_skills": [{"skill": s} for s in skills]})
    c = codes(r)
    assert {"too_many_mandatory", "unusual_mandatory", "alternatives_mandatory", "exp_vs_grade"} <= c
    odd = next(i for i in r["issues"] if i["code"] == "unusual_mandatory")
    assert names(odd["fix"]["skills"]) == {"Manual Testing", "Power BI"} and "them" in odd["message"]
    many = next(i for i in r["issues"] if i["code"] == "too_many_mandatory")
    assert many["fix"]["action"] == "move_to_nice" and many["fix"]["skills"]
    assert r["typical_mandatory"]["yours"] == 9 and r["verdict"] == "weak"
    assert r["issues"][0]["severity"] == "high"                            # most severe first


def test_levels_core_as_nice_and_incomplete(conn):
    r = jd_quality.analyse(conn, {"role_title": "QA Engineer", "grade_min": "A2", "grade_max": "A3",
                                  "mandatory_skills": [{"skill": "Selenium", "min_proficiency": 5}, {"skill": "Java", "min_proficiency": 5}],
                                  "nice_skills": ["JIRA"]})
    assert {"levels_high", "core_as_nice"} <= codes(r)
    lv = next(i for i in r["issues"] if i["code"] == "levels_high")
    assert lv["fix"]["action"] == "set_level" and lv["fix"]["level"] == 3
    empty = jd_quality.analyse(conn, {"role_title": "", "mandatory_skills": []})
    assert empty["verdict"] == "incomplete" and empty["score"] is None and "unknown_role" in codes(empty)


def test_supply_aware_checks(conn):
    did = one(conn, "SELECT demand_id FROM demands WHERE status='Open' ORDER BY demand_id LIMIT 1")["demand_id"]
    matching.run_and_store(conn, did)
    r = jd_quality.for_demand(conn, did)
    assert r["demand_id"] == did and r["supply"] and r["supply"]["verdict"] in ("healthy", "trainable", "scarce")
    soon = jd_quality.analyse(conn, {"role_title": "Data Engineer", "ibu_id": "BFS", "locations": ["Pune"], "positions": 40,
                                     "needed_by": config.as_of().isoformat(), "mandatory_skills": [{"skill": "PySpark", "min_proficiency": 5},
                                                                                                  {"skill": "Apache Flink", "min_proficiency": 5}]},
                              with_supply=True)
    assert soon["supply"]["verdict"] != "healthy" and "tight_timing" in codes(soon)


def test_ai_review_filters_to_catalogue(conn, monkeypatch):
    payload = {"role_title": "Senior Data Engineer", "grade_min": "A3", "grade_max": "B1",
               "mandatory_skills": [{"skill": "PySpark"}, {"skill": "Manual Testing"}]}
    assert jd_quality.ai_review(conn, payload)["available"] is False           # no Gemini in tests
    monkeypatch.setattr(llm, "generate_json", lambda *a: ({
        "must_have": [{"skill": "Python", "note": "core language"}, {"skill": "Quantum Basket Weaving", "note": "made up"}],
        "nice_to_have": [{"skill": "Snowflake", "note": "common warehouse"}],
        "questionable": [{"skill": "Manual Testing", "note": "not a data engineering skill"}],
        "notes": ["Keep mandatory skills to the essentials.", "Needs 17 certifications."]}, "gemini"))
    jd_quality._REVIEW_CACHE.clear()
    r = jd_quality.ai_review(conn, payload)
    assert r["available"] and names(r["must_have"]) == {"Python"} and names(r["missing_must_have"]) == {"Python"}
    assert names(r["questionable"]) == {"Manual Testing"} and names(r["add_nice"]) == {"Snowflake"}
    assert r["notes"] == ["Keep mandatory skills to the essentials."]          # the note with an invented number is dropped


def test_jd_writer_template_and_ai_check(conn, monkeypatch):
    proj = one(conn, "SELECT project_id FROM projects WHERE end_date > '2026-12-01' ORDER BY project_id LIMIT 1")["project_id"]
    p = {"role_title": "Senior Data Engineer", "positions": 3, "project_id": proj, "grade_min": "A3", "grade_max": "B1",
         "exp_min": 4, "exp_max": 8, "locations": ["Pune"], "work_mode": "Hybrid", "remote_allowed": True, "shift": "UK Overlap",
         "needed_by": "2027-01-15", "duration_months": 12, "client_interview": True,
         "mandatory_skills": [{"skill": "PySpark", "min_proficiency": 4}, {"skill": "SQL"}], "nice_skills": ["Snowflake"]}
    t = jd_writer.draft(conn, p)
    assert t["source"] == "template"
    for part in ("Senior Data Engineer — 3 positions", "PySpark (advanced level)", "SQL (working level)", "Snowflake",
                 "4–8 years", "15 Jan 2027", "UK Overlap", "Client interview: yes", "What you'll do"):
        assert part in t["text"], part
    good = "Senior Data Engineer\nMust have\n- PySpark (advanced)\n- SQL (working)\nDetails: 4-8 years, start by 15 Jan 2027."
    monkeypatch.setattr(llm, "generate_json", lambda *a: ({"text": good}, "gemini"))
    assert jd_writer.draft(conn, p) == {**jd_writer.draft(conn, p), "source": "gemini", "text": good}
    monkeypatch.setattr(llm, "generate_json", lambda *a: ({"text": "Senior Data Engineer. Must have PySpark. 10 years."}, "gemini"))
    r = jd_writer.draft(conn, p)
    assert r["source"].startswith("template (AI draft failed") and "SQL (working level)" in r["text"]   # dropped SQL / invented 10


def test_good_to_have_phrasing(conn):
    from app.services.chat import rules
    from app.services.chat.context import ChatContext
    from app.services.skills import get_index
    u = one(conn, """SELECT u.user_id, u.email, u.app_role, e.first_name, e.ibu_id FROM users u JOIN employees e ON e.emp_id=u.user_id
                     WHERE u.app_role='lead' LIMIT 1""")
    ctx, idx = ChatContext(conn, u), get_index(conn)
    empty = {"mandatory": [], "nice": [], "locations": []}

    def split(t):
        p = rules.extract(t, None, ctx, dict(empty))
        n = lambda k: sorted(idx.get(i["skill"])["name"] for i in p.get(k, []))  # noqa: E731
        return n("mandatory_skills"), n("nice_skills")
    assert split("Good to have: Apache Airflow") == ([], ["Apache Airflow"])
    assert split("Add Apache Airflow as good-to-have") == ([], ["Apache Airflow"])
    assert split("We need PySpark; Airflow is good to have") == (["PySpark"], ["Apache Airflow"])
    assert split("Mandatory: PySpark, SQL. Good to have: Airflow, Snowflake") == (["PySpark", "SQL"], ["Apache Airflow", "Snowflake"])
    assert split("Need 3 data engineers with PySpark and Databricks, Kafka optional") == (["Databricks", "PySpark"], ["Apache Kafka"])
