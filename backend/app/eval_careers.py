"""Offline test of the career-path model: does it predict the skills people actually picked up?

    python -m app.eval_careers            (from coforce/backend)

Set-up (nothing after the cut-off is seen in training):
  cut-off       12 months before the data date
  training      the GNN is trained on profiles at earlier dates and what those people gained in the following year,
                with every training year ending on or before the cut-off
  test          every delivery employee's profile at the cut-off → the skills they really gained in the 12 months
                after it (from projects, training or certification), ranked among all skills they didn't have

Methods compared
  popular        skills most often gained by anyone
  role popular   skills most often gained by people in the same role family
  role + industry popular   the same, for the person's role family and industry (IBU) combined
  co-occurrence  "people who know X went on to learn Y", averaged over the skills the person holds
  similar people the 50 people whose profile looked most like theirs, and what those people gained next
  rules          the current upskilling rules' static parts (adjacency to held skills + role-family tier)
  GNN graph only the graph neural network on its own
  GNN            the career-path model: graph score blended 50/50 with role + industry popularity
  rules + GNN    the rules plus the GNN's bounded "fit by similar careers" component (what upskilling now uses)

Metrics: recall@5 / recall@10 (share of the skills they gained that are in the top 5 / 10), hit@5 (at least one
gained skill in the top 5) and NDCG@10 (rewards putting them near the top). Results go to data/models/careers-eval.json
and appear on the System page.
"""
from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from datetime import timedelta

import numpy as np

from . import config
from .db import connect, rows
from .services import careers


def _metrics(scores: np.ndarray, snap: careers.Snapshot, people: np.ndarray) -> dict:
    r5, r10, h5, nd = [], [], [], []
    disc = 1 / np.log2(np.arange(2, 12))
    for row in people:
        sc = scores[row].astype(np.float64).copy()
        sc[snap.B[row] > 0] = -np.inf                    # never recommend what they already hold
        top = np.argsort(-sc, kind="stable")[:10]
        g = set(snap.gains[row].tolist())
        hit = np.array([t in g for t in top], dtype=float)
        r5.append(hit[:5].sum() / len(g))
        r10.append(hit.sum() / len(g))
        h5.append(float(hit[:5].any()))
        ideal = disc[:min(len(g), 10)].sum()
        nd.append(float((hit * disc).sum() / ideal))
    return {"recall@5": round(float(np.mean(r5)), 3), "recall@10": round(float(np.mean(r10)), 3),
            "hit@5": round(float(np.mean(h5)), 3), "ndcg@10": round(float(np.mean(nd)), 3)}


def _rules(conn, hist: careers.History, snap: careers.Snapshot) -> np.ndarray:
    """20 × adjacency to a held skill (level unknown in the past → full) + 15 × role-family tier."""
    S = len(hist.skills)
    adj = np.zeros((S, S), dtype=np.float32)
    for r in rows(conn, "SELECT skill_a, skill_b, strength FROM skill_relations"):
        a, b = hist.s_ix.get(r["skill_a"]), hist.s_ix.get(r["skill_b"])
        if a is not None and b is not None:
            adj[a, b] = adj[b, a] = max(adj[a, b], float(r["strength"] or 0))
    tier = {"core": 1.0, "common": 0.7, "optional": 0.4}
    roles = {r: i for i, r in enumerate(hist.roles)}
    fam = np.zeros((len(hist.roles), S), dtype=np.float32)
    for r in rows(conn, "SELECT role_family, skill_id, tier FROM role_family_skills"):
        if r["role_family"] in roles and r["skill_id"] in hist.s_ix:
            fam[roles[r["role_family"]], hist.s_ix[r["skill_id"]]] = tier.get(r["tier"], 0)
    best_adj = np.zeros_like(snap.B)
    for s in range(S):
        best_adj[:, s] = (snap.B * adj[s]).max(1)
    role_part = snap.Q[:, :len(hist.roles)] @ fam
    return 20 * best_adj + 15 * role_part


def _gnn_component(gnn: np.ndarray, base_mask: np.ndarray) -> np.ndarray:
    """Same bounded percentile component upskilling uses (per person, among skills they don't hold)."""
    out = np.zeros_like(gnn)
    for i in range(len(gnn)):
        cand = np.flatnonzero(~base_mask[i])
        v = gnn[i, cand]
        pct = v.argsort().argsort() / max(len(cand) - 1, 1)
        conf = min(1.0, float(v.std()))
        out[i, cand] = careers.POINTS * pct * conf
    return out


def evaluate(conn, epochs: int = careers.EPOCHS) -> dict:
    t0 = time.time()
    today = config.as_of()
    cut = today - timedelta(days=careers.HORIZON_DAYS)
    hist = careers.History(conn)
    test = careers.Snapshot(hist, cut)
    people = np.array([i for i, g in enumerate(test.gains) if len(g)])
    train_snaps = [careers.Snapshot(hist, d) for d in careers.snapshot_dates(cut)]
    S = len(hist.skills)

    # baselines from the training years only
    pop = np.zeros(S)
    role_pop = np.zeros((len(hist.roles), S))
    held_n = np.zeros(S)
    co = np.zeros((S, S))
    for s in train_snaps:
        G = np.zeros_like(s.B)
        for r, g in enumerate(s.gains):
            G[r, g] = 1
        pop += G.sum(0)
        role_pop += s.Q[:, :len(hist.roles)].T @ G
        held_n += s.B.sum(0)
        co += s.B.T @ G
    trans = co / np.maximum(held_n[:, None], 1)                    # P(gain y | held x)
    rp = role_pop / np.maximum(role_pop.sum(1, keepdims=True), 1)
    scores = {
        "popular": np.tile(pop / pop.max(), (len(test.B), 1)),
        "role popular": test.Q[:, :len(hist.roles)] @ rp + 1e-3 * pop / pop.max(),
        "role + industry popular": test.Q @ careers.role_prior(hist, train_snaps),
        "co-occurrence": test.Bn @ trans + 1e-3 * pop / pop.max(),
    }
    # similar people: profiles a year before the cut-off and what they gained by the cut-off (cosine on skill sets)
    past = train_snaps[0]
    Pg = np.zeros_like(past.B)
    for r, g in enumerate(past.gains):
        Pg[r, g] = 1
    pn = past.B / np.maximum(np.linalg.norm(past.B, axis=1, keepdims=True), 1e-9)
    tn = test.B / np.maximum(np.linalg.norm(test.B, axis=1, keepdims=True), 1e-9)
    knn = np.zeros_like(test.B)
    past_row = {e: i for i, e in enumerate(past.emp_ids)}
    for lo in range(0, len(tn), 2000):
        sims = tn[lo:lo + 2000] @ pn.T
        for j, eid in enumerate(test.emp_ids[lo:lo + 2000]):
            if eid in past_row:
                sims[j, past_row[eid]] = -1
        idx = np.argpartition(-sims, careers.NEIGHBOURS, axis=1)[:, :careers.NEIGHBOURS]
        knn[lo:lo + 2000] = Pg[idx].sum(1)
    scores["similar people"] = knn + 1e-3 * pop / pop.max()
    rules = _rules(conn, hist, test)
    scores["rules"] = rules + 1e-3 * pop / pop.max()

    t1 = time.time()
    model, losses = careers.train(hist, train_snaps, epochs=epochs)
    train_s = time.time() - t1
    H = model.people(test)
    scores["GNN graph only"] = H @ model.skills(hist.K, test, H).T + model.b
    gnn = model.scores(hist.K, test)
    scores["GNN"] = gnn
    scores["rules + GNN"] = rules + _gnn_component(gnn, test.B > 0)

    results = {name: _metrics(sc, test, people) for name, sc in scores.items()}
    out = {"cut_off": cut.isoformat(), "test_people": int(len(people)),
           "avg_gained": round(float(np.mean([len(test.gains[i]) for i in people])), 2),
           "train_examples": int(sum(len(g) for s in train_snaps for g in s.gains)),
           "train_seconds": round(train_s, 1), "epochs": len(losses), "results": results,
           "seconds": round(time.time() - t0, 1)}
    return out


def main(argv: list[str]) -> int:
    conn = connect()
    print(f"Evaluating the career-path model on {config.DB_PATH}")
    out = evaluate(conn)
    print(f"cut-off {out['cut_off']} · {out['test_people']} people gained {out['avg_gained']} skills each on average · "
          f"GNN trained on {out['train_examples']} examples in {out['train_seconds']}s")
    print(f"\n{'method':24} {'recall@5':>9} {'recall@10':>10} {'hit@5':>7} {'ndcg@10':>8}")
    for name, m in out["results"].items():
        print(f"{name:24} {m['recall@5']:>9} {m['recall@10']:>10} {m['hit@5']:>7} {m['ndcg@10']:>8}")
    path = careers._model_file(conn).parent / "careers-eval.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2))
    print(f"\nSaved to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
