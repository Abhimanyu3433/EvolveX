"""Career-path model (Stage C): a graph neural network that learns which skills people go on to gain next.

The graph
    nodes   employees · skills · role families · industries (IBUs) · project types
    edges   employee–skill (held), employee–role family, employee–IBU, employee–project type (worked on),
            skill–skill (prerequisite / adjacent / same family, weighted by strength)

The model (inductive, LightGCN-style, two rounds of message passing, pure numpy — no extra packages)
    Only skills, role families, IBUs and project types have learned vectors. An employee is never a learned vector:
    their vector is built from their neighbours, so it changes the moment their profile changes and works for new
    joiners too.
        h(person) = mean(vectors of their skills) + role vector + IBU vector + mean(vectors of project types worked on)
        z(skill)  = x(skill) + mean(x of related skills) + mean(h of the people who hold it)
        graph(person, skill) = h(person) · z(skill) + b(skill)
        fit = ½ × standardised graph score + ½ × standardised role/IBU popularity of the skill
              (EVOLVEX_CAREERS_GRAPH_WEIGHT, default 0.5; the blend beat either part alone in the offline test)
    The second hop (people who hold a skill) is what carries "people like you": a skill's vector is pulled towards
    the people who have it, so it lands near people who are one step away from it.

Training data comes from history: skill first-used dates give the profile everyone had at a past date T and the
skills they actually picked up in the 12 months after T (from projects, training or certification). Several past
dates are stacked; the loss is BPR (a skill they gained must score above one they didn't). Nothing after the
cut-off date is ever seen in training, so `python -m app.eval_careers` can test it honestly on the last 12 months.

In upskilling the model adds a bounded "fit by similar careers" component (EVOLVEX_CAREERS_POINTS, default 15) and
a reason grounded in real outcomes: of the 50 people whose profile a year ago was most like yours today, how many
actually picked the skill up within a year. EVOLVEX_CAREERS=off switches it off (upskilling is then exactly the
rule-based score).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from .. import config
from ..db import rows

log = logging.getLogger("evolvex.careers")

MODE = os.getenv("EVOLVEX_CAREERS", "on").lower()
POINTS = float(os.getenv("EVOLVEX_CAREERS_POINTS", "15"))
HORIZON_DAYS = 365
SNAPSHOT_STEP_DAYS = 182
N_SNAPSHOTS = 6
GAIN_SOURCES = ("project", "training", "certification")
DIM = 32
EPOCHS = 40
BATCH = 1024
LR = 0.01
L2 = 1e-5
NEIGHBOURS = 50
GRAPH_WEIGHT = min(1.0, max(0.0, float(os.getenv("EVOLVEX_CAREERS_GRAPH_WEIGHT", "0.5"))))  # vs role/IBU popularity
VERSION = 2


def enabled() -> bool:
    return MODE not in ("off", "0", "false", "no")


# ---------------------------------------------------------------- history → snapshots
class History:
    """Everything needed to rebuild anyone's profile at any past date (loaded once)."""

    def __init__(self, conn):
        self.skills = [r["skill_id"] for r in rows(conn, "SELECT skill_id FROM skills WHERE category != 'HR' ORDER BY skill_id")]
        self.s_ix = {s: i for i, s in enumerate(self.skills)}
        self.roles = sorted({r["role_family"] for r in rows(conn, "SELECT DISTINCT role_family FROM employees WHERE function='Delivery'")})
        self.ibus = sorted(r["ibu_id"] for r in rows(conn, "SELECT ibu_id FROM ibus"))
        self.ptypes = sorted({r["project_type"] for r in rows(conn, "SELECT DISTINCT project_type FROM projects")})
        self.emps = rows(conn, """SELECT emp_id, role_family, ibu_id, date_of_joining, last_working_day FROM employees
                                  WHERE function='Delivery' ORDER BY emp_id""")
        self.e_ix = {e["emp_id"]: i for i, e in enumerate(self.emps)}
        self.held = defaultdict(list)            # emp → [(first_used, skill_ix, source)]
        for r in rows(conn, "SELECT emp_id, skill_id, first_used, source FROM employee_skills ORDER BY emp_id, first_used, skill_id"):
            if r["emp_id"] in self.e_ix and r["skill_id"] in self.s_ix and r["first_used"]:
                self.held[r["emp_id"]].append((r["first_used"], self.s_ix[r["skill_id"]], r["source"]))
        self.worked = defaultdict(list)          # emp → [(start, project_type)]
        for r in rows(conn, """SELECT a.emp_id, a.start_date, p.project_type FROM allocations a JOIN projects p USING(project_id)
                               ORDER BY a.emp_id, a.start_date"""):
            if r["emp_id"] in self.e_ix:
                self.worked[r["emp_id"]].append((r["start_date"], r["project_type"]))
        rel = rows(conn, "SELECT skill_a, skill_b, strength FROM skill_relations")
        k = np.zeros((len(self.skills), len(self.skills)), dtype=np.float32)
        for r in rel:
            a, b = self.s_ix.get(r["skill_a"]), self.s_ix.get(r["skill_b"])
            if a is not None and b is not None:
                k[a, b] = k[b, a] = max(k[a, b], float(r["strength"] or 0.5))
        self.K = k / np.maximum(k.sum(1, keepdims=True), 1e-9)


class Snapshot:
    """The graph as it stood on date `at` (people employed then, skills first used by then) and, if asked, what each
    person gained in the following year."""

    def __init__(self, hist: History, at: date, with_gains: bool = True, emp_ids: list[str] | None = None):
        self.at = at
        t = at.isoformat()
        end = (at + timedelta(days=HORIZON_DAYS)).isoformat()
        emps = [e for e in hist.emps if e["date_of_joining"] <= t and (not e["last_working_day"] or e["last_working_day"] > t)]
        if emp_ids is not None:
            want = set(emp_ids)
            emps = [e for e in emps if e["emp_id"] in want]
        self.emp_ids = [e["emp_id"] for e in emps]
        n, s = len(emps), len(hist.skills)
        self.B = np.zeros((n, s), dtype=np.float32)
        self.Q = np.zeros((n, len(hist.roles) + len(hist.ibus)), dtype=np.float32)
        self.P = np.zeros((n, len(hist.ptypes)), dtype=np.float32)
        r_ix = {r: i for i, r in enumerate(hist.roles)}
        i_ix = {r: len(hist.roles) + i for i, r in enumerate(hist.ibus)}
        p_ix = {p: i for i, p in enumerate(hist.ptypes)}
        self.gains: list[np.ndarray] = []
        for row, e in enumerate(emps):
            eid = e["emp_id"]
            g = []
            for first, si, src in hist.held[eid]:
                if first <= t:
                    self.B[row, si] = 1.0
                elif with_gains and first <= end and src in GAIN_SOURCES:
                    g.append(si)
            if e["role_family"] in r_ix:
                self.Q[row, r_ix[e["role_family"]]] = 1.0
            if e["ibu_id"] in i_ix:
                self.Q[row, i_ix[e["ibu_id"]]] = 1.0
            for start, pt in hist.worked[eid]:
                if start <= t and pt in p_ix:
                    self.P[row, p_ix[pt]] = 1.0
            self.gains.append(np.array(sorted(set(g) - set(np.flatnonzero(self.B[row]))), dtype=np.int64))
        self.Bn = self.B / np.maximum(self.B.sum(1, keepdims=True), 1)          # row mean over held skills
        self.Pn = self.P / np.maximum(self.P.sum(1, keepdims=True), 1)
        self.C = (self.B / np.maximum(self.B.sum(0, keepdims=True), 1)).T       # skill × people: mean over holders


# ---------------------------------------------------------------- the model
class Model:
    def __init__(self, n_skills: int, n_attr: int, n_ptypes: int, dim: int = DIM, seed: int = 7):
        rng = np.random.default_rng(seed)
        self.X = (rng.standard_normal((n_skills, dim)) * 0.1).astype(np.float32)
        self.A = (rng.standard_normal((n_attr, dim)) * 0.1).astype(np.float32)
        self.T = (rng.standard_normal((n_ptypes, dim)) * 0.1).astype(np.float32)
        self.b = np.zeros(n_skills, dtype=np.float32)
        self.E = np.zeros((n_attr, n_skills), dtype=np.float32)   # role / IBU → skill popularity (fixed, see role_prior)
        self.w = 0.0                                               # graph share of the blend (0 → graph score only)

    def params(self):
        return [self.X, self.A, self.T, self.b]

    def blend(self, graph: np.ndarray, q: np.ndarray) -> np.ndarray:
        """Per person: (1 - w) × standardised role/IBU popularity + w × standardised graph score.
        With no popularity table (w = 0) the graph score is returned unchanged."""
        if not self.w:
            return graph
        pop = q @ self.E
        z = lambda a: (a - a.mean(-1, keepdims=True)) / (a.std(-1, keepdims=True) + 1e-9)
        return (1 - self.w) * z(pop) + self.w * z(graph)

    # forward
    def people(self, snap: Snapshot) -> np.ndarray:
        return snap.Bn @ self.X + snap.Q @ self.A + snap.Pn @ self.T

    def skills(self, K: np.ndarray, snap: Snapshot, H: np.ndarray) -> np.ndarray:
        return self.X + K @ self.X + snap.C @ H

    def scores(self, K, snap, H=None, Z=None):
        H = self.people(snap) if H is None else H
        Z = self.skills(K, snap, H) if Z is None else Z
        return self.blend(H @ Z.T + self.b, snap.Q)

    def save(self, path: Path, meta: dict):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.stem + ".tmp.npz")         # np.savez appends .npz unless present
        np.savez_compressed(tmp, X=self.X, A=self.A, T=self.T, b=self.b, E=self.E, w=np.array(self.w), meta=np.array(json.dumps(meta)))
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: Path):
        with np.load(path, allow_pickle=False) as z:
            m = cls.__new__(cls)
            m.X, m.A, m.T, m.b = z["X"], z["A"], z["T"], z["b"]
            m.E = z["E"] if "E" in z.files else np.zeros((m.A.shape[0], m.X.shape[0]), dtype=np.float32)
            m.w = float(z["w"]) if "w" in z.files else 0.0
            return m, json.loads(str(z["meta"]))


def role_prior(hist: History, snaps: list[Snapshot], smoothing: float = 1.0) -> np.ndarray:
    """Starting point for the role / IBU → skill table: log of how often people in that role (or industry) gained each
    skill in the training years, centred per row and halved (a person has one role and one IBU, and both add up)."""
    S = len(hist.skills)
    counts = np.zeros((len(hist.roles) + len(hist.ibus), S))
    for snap in snaps:
        for row, g in enumerate(snap.gains):
            if len(g):
                attrs = np.flatnonzero(snap.Q[row])
                counts[np.ix_(attrs, g)] += 1
    p = (counts + smoothing) / (counts.sum(1, keepdims=True) + smoothing * S)
    lp = np.log(p)
    return (0.5 * (lp - lp.mean(1, keepdims=True))).astype(np.float32)


def train(hist: History, snaps: list[Snapshot], epochs: int = EPOCHS, seed: int = 7, log_every: int = 0,
          graph_weight: float | None = None) -> tuple[Model, list[float]]:
    """BPR over (person, skill they gained, skill they didn't) triples from every snapshot; Adam; full-graph forward.
    The trained graph score is then blended with role / IBU popularity (graph_weight, default GRAPH_WEIGHT; 1 = graph only)."""
    rng = np.random.default_rng(seed)
    m = Model(len(hist.skills), len(hist.roles) + len(hist.ibus), len(hist.ptypes))
    K = hist.K
    S = len(hist.skills)
    adam = [(np.zeros_like(p), np.zeros_like(p)) for p in m.params()]
    step, losses = 0, []
    triples = []
    for si, snap in enumerate(snaps):
        for row, g in enumerate(snap.gains):
            for pos in g:
                triples.append((si, row, pos))
    triples = np.array(triples, dtype=np.int64)
    if not len(triples):
        return m, losses
    for ep in range(epochs):
        batches = []                                         # one snapshot per batch → one graph forward per step
        for si in range(len(snaps)):
            part = triples[triples[:, 0] == si]
            rng.shuffle(part)
            batches += [part[lo:lo + BATCH] for lo in range(0, len(part), BATCH)]
        rng.shuffle(batches)
        tot = 0.0
        for batch in batches:
            grads = [np.zeros_like(p) for p in m.params()]
            loss = 0.0
            for si in np.unique(batch[:, 0]):
                snap = snaps[si]
                part = batch[batch[:, 0] == si]
                users, pos = part[:, 1], part[:, 2]
                neg = rng.integers(0, S, len(part))
                bad = snap.B[users, neg] > 0                 # a negative must be something they didn't already hold
                neg[bad] = rng.integers(0, S, int(bad.sum()))
                H = m.people(snap)
                Z = m.skills(K, snap, H)
                hu = H[users]
                x = np.einsum("ij,ij->i", hu, Z[pos] - Z[neg]) + m.b[pos] - m.b[neg]
                sig = 1 / (1 + np.exp(-np.clip(x, -30, 30)))
                loss += float(-np.log(sig + 1e-9).sum())
                c = (sig - 1).astype(np.float32)[:, None]   # d(-log σ(x))/dx
                dH = np.zeros_like(H)
                np.add.at(dH, users, c * (Z[pos] - Z[neg]))
                dZ = np.zeros_like(Z)
                np.add.at(dZ, pos, c * hu)
                np.add.at(dZ, neg, -c * hu)
                db = np.zeros_like(m.b)
                np.add.at(db, pos, c[:, 0])
                np.add.at(db, neg, -c[:, 0])
                GH = dH + snap.C.T @ dZ                      # H feeds both the person side and the skill side
                grads[0] += dZ + K.T @ dZ + snap.Bn.T @ GH
                grads[1] += snap.Q.T @ GH
                grads[2] += snap.Pn.T @ GH
                grads[3] += db
            n = len(batch)
            step += 1
            for p, g, (mm, vv) in zip(m.params(), grads, adam):
                g = g / n + L2 * p
                mm *= 0.9; mm += 0.1 * g
                vv *= 0.999; vv += 0.001 * g * g
                p -= LR * (mm / (1 - 0.9 ** step)) / (np.sqrt(vv / (1 - 0.999 ** step)) + 1e-8)
            tot += loss
        losses.append(tot / len(triples))
        if log_every and (ep + 1) % log_every == 0:
            log.info("careers epoch %d loss %.4f", ep + 1, losses[-1])
    w = GRAPH_WEIGHT if graph_weight is None else graph_weight
    if w < 1:
        m.E, m.w = role_prior(hist, snaps), float(w)
    return m, losses


def snapshot_dates(last_complete: date, n: int = N_SNAPSHOTS) -> list[date]:
    """Past dates whose following year is fully observed by `last_complete` (newest first)."""
    first = last_complete - timedelta(days=HORIZON_DAYS)
    return [first - timedelta(days=SNAPSHOT_STEP_DAYS * k) for k in range(n)]


# ---------------------------------------------------------------- build / load (cached on disk, keyed by the data)
_LOCK = threading.Lock()
_CACHE: dict[str, "Trained"] = {}
_STATE: dict[str, dict] = {}


def _db_path(conn) -> str:
    return conn.execute("PRAGMA database_list").fetchone()[2] or ":memory:"


def _model_file(conn) -> Path:
    p = Path(_db_path(conn))
    tag = hashlib.sha1(str(p.resolve()).encode()).hexdigest()[:8] if p.name != ":memory:" else "memory"
    return (p.parent if p.name != ":memory:" else Path(config.DB_PATH).parent) / "models" / f"careers-{tag}.npz"


def _data_signature(conn) -> str:
    """Changes when skill history, allocations or the skill graph change, so the model is retrained only then."""
    parts = [str(VERSION), config.as_of().isoformat(), str(GRAPH_WEIGHT)]
    for q in ("SELECT count(*), max(first_used), sum(length(skill_id)) FROM employee_skills",
              "SELECT count(*), max(start_date) FROM allocations", "SELECT count(*), sum(strength) FROM skill_relations",
              "SELECT count(*) FROM employees WHERE function='Delivery'"):
        parts.append(json.dumps(list(conn.execute(q).fetchone())))
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


class Trained:
    """A trained model plus what's needed to use it today: the current graph and last year's outcomes for evidence."""

    def __init__(self, hist: History, model: Model, meta: dict):
        self.hist, self.model, self.meta = hist, model, meta
        self.today = date.fromisoformat(meta["as_of"])
        self.now = Snapshot(hist, self.today, with_gains=False)
        self.H = model.people(self.now)
        self.Z = model.skills(hist.K, self.now, self.H)
        self.row = {e: i for i, e in enumerate(self.now.emp_ids)}
        # evidence: profiles a year ago and what those people actually gained in the year since
        self.past = Snapshot(hist, self.today - timedelta(days=HORIZON_DAYS))
        Hp = model.people(self.past)
        self.Hp = Hp / np.maximum(np.linalg.norm(Hp, axis=1, keepdims=True), 1e-9)
        self.past_gained = [set(g.tolist()) for g in self.past.gains]

    def fit(self, emp_id: str, held: dict | None = None) -> dict[str, float] | None:
        """Model score for every skill (higher = people like this person are more likely to learn it next)."""
        h = self._vector(emp_id, held)
        if h is None:
            return None
        sc = self.model.blend(self.Z @ h + self.model.b, self.now.Q[self.row[emp_id]])
        return {s: float(sc[i]) for i, s in enumerate(self.hist.skills)}

    def _vector(self, emp_id: str, held: dict | None):
        r = self.row.get(emp_id)
        if r is None:
            return None
        if held is None:
            return self.H[r]
        b = np.zeros(len(self.hist.skills), dtype=np.float32)       # current profile from the live database
        for s in held:
            if s in self.hist.s_ix:
                b[self.hist.s_ix[s]] = 1.0
        b /= max(b.sum(), 1.0)
        return b @ self.model.X + self.now.Q[r] @ self.model.A + self.now.Pn[r] @ self.model.T

    def evidence(self, emp_id: str, held: dict | None = None, k: int = NEIGHBOURS) -> tuple[int, dict[str, int]]:
        """(k, skill → how many of the k people most like this person a year ago gained it within the year)."""
        h = self._vector(emp_id, held)
        if h is None:
            return 0, {}
        h = h / max(float(np.linalg.norm(h)), 1e-9)
        sims = self.Hp @ h
        past_row = {e: i for i, e in enumerate(self.past.emp_ids)}
        if emp_id in past_row:
            sims[past_row[emp_id]] = -np.inf                         # not themselves
        idx = np.argpartition(-sims, min(k, len(sims) - 1))[:k]
        counts: dict[str, int] = defaultdict(int)
        for i in idx:
            for si in self.past_gained[i]:
                counts[self.hist.skills[si]] += 1
        return len(idx), dict(counts)


def build(conn, force: bool = False) -> dict:
    """Train (or load the cached model if the data hasn't changed). ~20-60 s on a laptop for 10,000 people."""
    key = _db_path(conn)
    with _LOCK:
        sig = _data_signature(conn)
        path = _model_file(conn)
        if not force and key in _CACHE and _CACHE[key].meta.get("signature") == sig:
            return status(conn)
        _STATE[key] = {"state": "building", "started": time.time()}
        try:
            hist = History(conn)
            meta = None
            if not force and path.exists():
                try:
                    model, meta = Model.load(path)
                    if meta.get("signature") != sig or model.X.shape[0] != len(hist.skills):
                        meta = None
                except Exception:                                    # corrupt or old file: retrain
                    meta = None
            if meta is None:
                t0 = time.time()
                today = config.as_of()
                snaps = [Snapshot(hist, d) for d in snapshot_dates(today)]
                model, losses = train(hist, snaps)
                meta = {"signature": sig, "as_of": today.isoformat(), "trained_on": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "snapshots": [s.at.isoformat() for s in snaps],
                        "examples": int(sum(len(g) for s in snaps for g in s.gains)), "epochs": len(losses),
                        "final_loss": round(losses[-1], 4) if losses else None, "seconds": round(time.time() - t0, 1),
                        "dim": DIM, "version": VERSION, "graph_weight": model.w or 1.0}
                model.save(path, meta)
                log.info("careers model trained in %.1fs on %d examples", meta["seconds"], meta["examples"])
            _CACHE[key] = Trained(hist, model, meta)
            _STATE[key] = {"state": "ready"}
        except Exception as e:
            _STATE[key] = {"state": "error", "error": f"{e.__class__.__name__}: {e}"}
            raise
    return status(conn)


def get(conn, build_if_missing: bool = False) -> Trained | None:
    if not enabled():
        return None
    key = _db_path(conn)
    t = _CACHE.get(key)
    if t is not None:
        return t
    if _model_file(conn).exists() or build_if_missing:
        try:
            build(conn)
        except Exception:
            log.exception("careers model unavailable")
            return None
        return _CACHE.get(key)
    return None


def start_background_build(db_path: str | None = None):
    from ..db import connect

    def run():
        c = connect(db_path) if db_path else connect()
        try:
            build(c)
        except Exception:
            log.exception("background careers build failed")
        finally:
            c.close()
    threading.Thread(target=run, name="careers-build", daemon=True).start()


def status(conn) -> dict:
    key = _db_path(conn)
    t = _CACHE.get(key)
    out = {"enabled": enabled(), "points": POINTS, "state": _STATE.get(key, {}).get("state", "ready" if t else "not built"),
           "model_file": str(_model_file(conn).name)}
    if _STATE.get(key, {}).get("error"):
        out["error"] = _STATE[key]["error"]
    if t:
        out |= {k: t.meta.get(k) for k in ("trained_on", "as_of", "snapshots", "examples", "epochs", "final_loss", "seconds", "dim",
                                           "graph_weight")}
        out["people"] = len(t.now.emp_ids)
        out["skills"] = len(t.hist.skills)
        ev = _eval_summary(conn)
        if ev:
            out["evaluation"] = ev
    return out


def _eval_summary(conn) -> dict | None:
    p = _model_file(conn).parent / "careers-eval.json"
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def reset():
    _CACHE.clear()
    _STATE.clear()


# ---------------------------------------------------------------- use in upskilling
def components(t: Trained | None, emp_id: str, held: dict, cands: set[str]) -> dict[str, dict]:
    """Per candidate skill: the bounded score component (0..POINTS) and grounded evidence.

    The component is the candidate's percentile among the person's own candidates, so it re-orders a person's list
    without inflating everyone's scores; it is scaled down when the model is unsure (flat scores)."""
    if t is None or not cands:
        return {}
    fit = t.fit(emp_id, held)
    if fit is None:
        return {}
    cs = [s for s in cands if s in fit]
    if not cs:
        return {}
    vals = np.array([fit[s] for s in cs])
    order = vals.argsort().argsort()
    pct = order / max(len(cs) - 1, 1)
    spread = float(vals.std())
    conf = min(1.0, spread / 1.0) if spread > 0 else 0.0
    k, counts = t.evidence(emp_id, held)
    out = {}
    for s, p, v in zip(cs, pct, vals):
        out[s] = {"points": round(POINTS * float(p) * conf, 1), "fit": round(float(v), 3), "similar": k,
                  "similar_gained": counts.get(s, 0)}
    return out


def top_skills(t: Trained | None, emp_id: str, held: dict, exclude: set[str], n: int = 10) -> list[str]:
    fit = t.fit(emp_id, held) if t else None
    if not fit:
        return []
    return [s for s, _ in sorted(fit.items(), key=lambda kv: -kv[1]) if s not in exclude][:n]
