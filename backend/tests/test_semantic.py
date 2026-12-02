"""Stage B: profile texts, TF-IDF index, transformer path (fake encoder), hybrid search, bounded matching adjustment."""
import shutil

import numpy as np
import pytest

from app import config
from app.db import connect, one, rows
from app.migrations import ensure_schema
from app.services import employees, matching, semantic


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    d = tmp_path_factory.mktemp("sem")
    shutil.copy(config.DB_PATH, d / "evolvex.db")
    c = connect(str(d / "evolvex.db"))
    ensure_schema(c)
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _tfidf(monkeypatch):
    monkeypatch.setattr(semantic, "MODE", "tfidf")
    yield
    semantic._override_encoder = None


def test_profile_texts(conn):
    t = semantic.profile_texts(conn)
    assert len(t) == one(conn, "SELECT count(*) n FROM employees WHERE function='Delivery'")["n"]
    sample = next(iter(t.values()))
    assert " in " in sample and "Skills:" in sample and "Work:" in sample and ("(advanced)" in sample or "(working)" in sample)
    one_id = next(iter(t))
    assert semantic.profile_texts(conn, [one_id]) == {one_id: t[one_id]}


def test_tfidf_search_and_hybrid(conn):
    semantic.reset()
    st = semantic.build(conn, "tfidf")
    assert st["ready"] and st["backend"] == "tfidf" and st["profiles"] > 9000
    r = semantic.search(conn, "analyst who builds interactive management dashboards and reports", limit=10)
    assert r["ready"] and r["skills_named"] == [] and len(r["results"]) == 10 and r["mode"] == "tfidf"
    fams = {x["role_family_name"] for x in r["results"]}
    assert any("BI" in f or "Analytics" in f or "Business Intelligence" in f for f in fams), fams
    assert all(x["evidence"] for x in r["results"])
    h = semantic.search(conn, "Power BI developer with DAX", limit=10, statuses=["bench"])
    assert set(h["skills_named"]) == {"Power BI", "DAX"} and all(x["status"] == "bench" for x in h["results"])
    assert h["mode"] == "tfidf + keywords"
    assert semantic.search(conn, "zzzz qqqq", limit=5)["results"] == []


def test_matching_adjustment_is_bounded_and_keeps_labels(conn):
    semantic.reset()
    did = one(conn, "SELECT demand_id FROM demands WHERE status='Open' ORDER BY demand_id LIMIT 1")["demand_id"]
    spec = matching.load_spec(conn, did)
    assert spec["role_title"] and spec["jd_text"]
    plain = matching.run(conn, dict(spec, semantic=False), limit=10_000)
    sem = matching.run(conn, dict(spec, semantic=True), limit=10_000)
    assert plain["semantic"] is None and sem["semantic"] == "tfidf"
    assert plain["eligible"] == sem["eligible"] and plain["fully_matching"] == sem["fully_matching"]
    base = {c["emp_id"]: c for c in plain["candidates"]}
    for c in sem["candidates"]:
        b = c["breakdown"]["semantic"]
        assert -semantic.POINTS <= b["points"] <= semantic.POINTS and b["backend"] == "tfidf"
        assert abs(c["score"] - min(100, base[c["emp_id"]]["score"] + b["points"])) < 0.2 or c["score"] in (0, 100)
        assert c["fit_label"] == base[c["emp_id"]]["fit_label"]            # labels describe skill fit only
    assert [c["rank"] for c in sem["candidates"]] == list(range(1, len(sem["candidates"]) + 1))
    assert "semantic" not in plain["candidates"][0]["breakdown"]


def test_off_mode_is_the_skill_engine(conn, monkeypatch):
    monkeypatch.setattr(semantic, "MODE", "off")
    semantic.reset()
    did = one(conn, "SELECT demand_id FROM demands WHERE status='Open' ORDER BY demand_id LIMIT 1")["demand_id"]
    r = matching.run(conn, matching.load_spec(conn, did), limit=5)
    assert r["semantic"] is None and "semantic" not in r["candidates"][0]["breakdown"]
    assert semantic.search(conn, "anything at all")["ready"] is False


def test_transformer_path_with_fake_encoder(conn, monkeypatch, tmp_path):
    calls = []

    def fake(texts):
        calls.append(len(texts))
        out = np.zeros((len(texts), 16), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in t.lower().split():
                out[i, hash(w) % 16] += 1
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)

    monkeypatch.setattr(semantic, "MODE", "transformer")
    monkeypatch.setattr(semantic, "MODEL", "fake/test-model")
    semantic._override_encoder = fake
    semantic.reset()
    st = semantic.build(conn)
    n = st["profiles"]
    assert st["backend"] == "transformer" and st["recomputed"] == n and calls == [n]
    assert semantic._cache_file(conn, "fake/test-model").exists()
    semantic.reset()
    assert semantic.build(conn)["recomputed"] == 0                         # cache: nothing changed
    eid = one(conn, """SELECT emp_id FROM employees e WHERE function='Delivery' AND NOT EXISTS (
                         SELECT 1 FROM employee_skills es JOIN skills s USING(skill_id) WHERE es.emp_id=e.emp_id AND s.name='dbt')
                       AND (SELECT count(*) FROM employee_skills es WHERE es.emp_id=e.emp_id) < 15
                       ORDER BY emp_id LIMIT 1""")["emp_id"]           # no dbt yet and under the 15-skill profile cap, so the text changes
    employees.add_or_update_skill(conn, eid, "dbt", 3)
    assert semantic.build(conn)["recomputed"] == 1                         # only the changed profile is re-embedded
    r = semantic.search(conn, "someone who builds large data processing jobs", limit=5)
    assert r["ready"] and r["backend"] == "transformer" and len(r["results"]) == 5 and r["mode"] == "transformer"
    k = semantic.search(conn, "data engineer with PySpark and Databricks", limit=5)
    assert k["mode"] == "transformer + keywords" and {"PySpark", "Databricks"} <= set(k["skills_named"])
    assert semantic.status(conn)["search"] == "transformer + keywords"
    did = one(conn, "SELECT demand_id FROM demands WHERE status='Open' ORDER BY demand_id LIMIT 1")["demand_id"]
    assert matching.run(conn, matching.load_spec(conn, did), limit=3)["semantic"] == "transformer"
    semantic.reset()


def test_adjust_edge_cases():
    r = [{"emp_id": "a", "score": 50.0, "breakdown": {}}, {"emp_id": "b", "score": 99.0, "breakdown": {}}]
    semantic.adjust(r, None, "tfidf")
    assert "semantic" not in r[0]["breakdown"]
    semantic.adjust(r, {"a": 0.1, "b": 0.9}, "tfidf")
    assert r[0]["breakdown"]["semantic"]["points"] < 0 < r[1]["breakdown"]["semantic"]["points"] and r[1]["score"] <= 100


def test_hybrid_weight():
    sim = np.array([1.0, 0.5, 0.0], dtype=np.float32)
    ids = ["a", "b", "c"]
    kw = {"c": 4.0}
    assert np.allclose(semantic.hybrid(sim, ids, kw, 0.5), [0.5, 0.25, 0.5])
    assert np.allclose(semantic.hybrid(sim, ids, kw, 0.0), sim)            # meaning only
    assert np.allclose(semantic.hybrid(sim, ids, {}, 0.5), sim)            # no skill named → similarity only
    assert np.allclose(semantic.hybrid(sim, ids, kw, 1.0), [0, 0, 1])
