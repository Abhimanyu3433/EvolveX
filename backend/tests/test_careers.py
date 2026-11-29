"""Career-path GNN: honest history snapshots, training beats the baselines, caching, and its place in upskilling."""
import shutil
from datetime import date, timedelta

import numpy as np
import pytest

from app import config, eval_careers
from app.db import connect, rows
from app.migrations import ensure_schema
from app.services import careers, upskilling


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("careers") / "coforce.db"
    shutil.copy(config.DB_PATH, db)
    c = connect(str(db))
    ensure_schema(c, refresh_residency=True)
    careers.reset()
    yield c
    careers.reset()
    c.close()


@pytest.fixture(scope="module")
def hist(conn):
    return careers.History(conn)


@pytest.fixture(scope="module")
def trained(conn):
    careers.build(conn)
    return careers.get(conn)


def test_snapshot_never_sees_the_future(conn, hist):
    at = config.as_of() - timedelta(days=400)
    snap = careers.Snapshot(hist, at)
    t, end = at.isoformat(), (at + timedelta(days=careers.HORIZON_DAYS)).isoformat()
    first = {(r["emp_id"], r["skill_id"]): (r["first_used"], r["source"]) for r in rows(conn, "SELECT emp_id, skill_id, first_used, source FROM employee_skills")}
    joined = {e["emp_id"]: e["date_of_joining"] for e in hist.emps}
    for row in range(0, len(snap.emp_ids), 97):
        eid = snap.emp_ids[row]
        assert joined[eid] <= t
        for si in np.flatnonzero(snap.B[row]):
            assert first[(eid, hist.skills[si])][0] <= t
        for si in snap.gains[row]:
            f, src = first[(eid, hist.skills[si])]
            assert t < f <= end and src in careers.GAIN_SOURCES
            assert snap.B[row, si] == 0
    for d in careers.snapshot_dates(at):                   # every training year ends by the cut-off
        assert d + timedelta(days=careers.HORIZON_DAYS) <= at


def test_gnn_predicts_real_skill_gains_better_than_baselines(conn):
    out = eval_careers.evaluate(conn, epochs=20)
    r = out["results"]
    assert out["test_people"] > 1000
    assert r["GNN"]["recall@10"] > r["role popular"]["recall@10"] > r["popular"]["recall@10"]
    for other in ("co-occurrence", "similar people", "role + industry popular", "GNN graph only"):
        for k in ("recall@5", "recall@10", "ndcg@10"):
            assert r["GNN"][k] > r[other][k], (other, k)          # the blend beats each of its parts and the baselines
    assert r["rules + GNN"]["ndcg@10"] > r["rules"]["ndcg@10"]          # the hybrid adds direction to the rules


def test_build_is_cached_and_reloads_from_disk(conn, trained):
    first = careers.status(conn)
    assert first["state"] == "ready" and first["examples"] > 1000 and len(first["snapshots"]) == careers.N_SNAPSHOTS
    assert careers.build(conn)["trained_on"] == first["trained_on"]      # same data → no retraining
    careers.reset()
    assert careers.get(conn).meta["trained_on"] == first["trained_on"]   # loaded from the saved file
    assert careers.status(conn)["trained_on"] == first["trained_on"]


def test_inductive_vectors_follow_the_live_profile(conn, trained):
    eid = trained.now.emp_ids[5]
    held = {r["skill_id"]: 1 for r in rows(conn, "SELECT skill_id FROM employee_skills WHERE emp_id=?", (eid,))}
    base = trained.fit(eid, held)
    extra = next(s for s in trained.hist.skills if s not in held)
    moved = trained.fit(eid, {**held, extra: 1})
    assert base and moved and any(abs(base[s] - moved[s]) > 1e-6 for s in base)
    k, counts = trained.evidence(eid, held)
    assert k == careers.NEIGHBOURS and all(0 <= v <= k for v in counts.values())


def test_upskilling_uses_the_model_but_stays_on_path(conn, trained):
    ctx = upskilling.Context(conn)
    assert ctx.careers is not None and ctx.careers.meta["trained_on"] == trained.meta["trained_on"]
    ids = [r["emp_id"] for r in rows(conn, "SELECT emp_id FROM employees WHERE status='bench' AND function='Delivery' ORDER BY emp_id LIMIT 25")]
    with_reason = 0
    for eid in ids:
        person = upskilling.load_person(conn, eid)
        fam = ctx.family_tier.get(person["role_family"], {})
        hired = ctx.family_tier.get(person["hired_role_family"], {})
        for r in upskilling.recommend(ctx, person)["recommendations"]:
            assert "careers" in r["components"] and 0 <= r["components"]["careers"] <= careers.POINTS
            assert abs(sum(r["components"].values()) - r["score"]) < 0.3
            assert r["category"] != "HR"
            ev = r["career"]
            if not upskilling._on_path(ctx, person, r["skill_id"], fam, hired):
                assert ev and ev["similar_gained"] >= upskilling.CAREER_EVIDENCE   # only real evidence widens the path
            if any("careers like yours" in x for x in r["reasons"]):
                with_reason += 1
                assert ev["similar_gained"] >= upskilling.CAREER_EVIDENCE
    assert with_reason > 0


def test_off_switch_gives_the_rule_based_score(conn, trained, monkeypatch):
    monkeypatch.setattr(careers, "MODE", "off")
    ctx = upskilling.Context(conn)
    assert ctx.careers is None
    eid = rows(conn, "SELECT emp_id FROM employees WHERE status='bench' AND function='Delivery' ORDER BY emp_id LIMIT 1")[0]["emp_id"]
    for r in upskilling.recommend(ctx, upskilling.load_person(conn, eid))["recommendations"]:
        assert "careers" not in r["components"] and r["career"] is None
