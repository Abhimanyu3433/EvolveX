"""Semantic layer: a text profile per employee, embedded once, compared with a demand (or a plain-English search).

Backends (EVOLVEX_SEMANTIC):
  auto         transformer if sentence-transformers is installed, otherwise tfidf          (default)
  transformer  sentence-transformers, EVOLVEX_EMBED_MODEL (default all-MiniLM-L6-v2, 384-d). Runs locally on the CPU;
               the model (~90 MB) is downloaded once on first use. pip install -r backend/requirements-ml.txt
  tfidf        TF-IDF over words and word pairs, no extra packages. Lexical, not semantic — the offline fallback.
  off          no profile similarity (matching is exactly the skill-based engine)

Profiles are rebuilt by the nightly job (only changed profiles are re-embedded; transformer vectors are cached in
data/embeddings/). In matching the similarity is a bounded adjustment (±EVOLVEX_SEMANTIC_POINTS, default 6) based on how
far a candidate sits above or below the eligible pool's average — it re-orders people with similar skill scores, it
never overrides the skill rules.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import threading
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

from .. import config
from ..db import rows

log = logging.getLogger("evolvex.semantic")

MODE = os.getenv("EVOLVEX_SEMANTIC", "auto").lower()
MODEL = os.getenv("EVOLVEX_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
POINTS = float(os.getenv("EVOLVEX_SEMANTIC_POINTS", "6"))
KEYWORD_WEIGHT = min(1.0, max(0.0, float(os.getenv("EVOLVEX_SEARCH_KEYWORD_WEIGHT", "0.5"))))   # search: share given to skill names
LEVEL = {1: "basic", 2: "beginner", 3: "working", 4: "advanced", 5: "expert"}
STOP = set("a an and are as at be by for from has have in is it of on or the to with was were will this that their our "
           "evolvex looking engagement experience years year location shift hybrid office remote work mandatory good "
           "level verified skills skill".split())


# ---------------------------------------------------------------- texts
def profile_texts(conn, emp_ids: list[str] | None = None) -> dict[str, str]:
    """One paragraph per delivery employee: role, skills with levels, recent project work, verified certificates."""
    where = "e.function='Delivery'" + (f" AND e.emp_id IN ({','.join('?' * len(emp_ids))})" if emp_ids else "")
    args = list(emp_ids or [])
    emps = rows(conn, f"""SELECT e.emp_id, e.designation, e.role_family_name, e.total_exp_years, i.name AS ibu
                          FROM employees e LEFT JOIN ibus i ON i.ibu_id=e.ibu_id WHERE {where}""", args)
    ids = {e["emp_id"] for e in emps}
    skills, work, certs = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in rows(conn, f"""SELECT es.emp_id, s.name, es.proficiency FROM employee_skills es JOIN skills s USING(skill_id)
                           JOIN employees e USING(emp_id) WHERE {where} ORDER BY es.emp_id, es.proficiency DESC, es.years_used DESC, s.name""", args):
        if len(skills[r["emp_id"]]) < 15:
            skills[r["emp_id"]].append(f"{r['name']} ({LEVEL.get(r['proficiency'], '')})")
    for r in rows(conn, f"""SELECT a.emp_id, a.role_on_project, a.work_description, p.project_type, i.name AS industry
                           FROM allocations a JOIN projects p USING(project_id) LEFT JOIN ibus i ON i.ibu_id=p.ibu_id
                           JOIN employees e ON e.emp_id=a.emp_id WHERE {where} ORDER BY a.emp_id, a.start_date DESC, a.allocation_id""", args):
        if len(work[r["emp_id"]]) < 4:
            work[r["emp_id"]].append(f"{r['role_on_project']} on a {r['project_type']} project in {r['industry']}: "
                                     f"{r['work_description']}")
    for r in rows(conn, f"""SELECT c.emp_id, c.name FROM certifications c JOIN employees e USING(emp_id)
                           WHERE {where} AND c.verification_status='verified' ORDER BY c.emp_id, c.name""", args):
        certs[r["emp_id"]].append(r["name"])
    out = {}
    for e in emps:
        t = [f"{e['designation']} in {e['role_family_name']}, {e['total_exp_years']:g} years of experience, {e['ibu']}."]
        if skills[e["emp_id"]]:
            t.append("Skills: " + ", ".join(skills[e["emp_id"]]) + ".")
        if work[e["emp_id"]]:
            t.append("Work: " + " ".join(work[e["emp_id"]]))
        if certs[e["emp_id"]]:
            t.append("Certified: " + ", ".join(certs[e["emp_id"]]) + ".")
        out[e["emp_id"]] = " ".join(t)
    return {k: v for k, v in out.items() if k in ids}


def demand_text(conn, spec: dict) -> str:
    from .matching import get_reference
    ref = get_reference(conn)
    name = lambda s: ref.name(s["skill_id"])  # noqa: E731
    parts = [spec.get("role_title") or "", spec.get("jd_text") or ""]
    if spec.get("mandatory"):
        parts.append("Must have: " + ", ".join(name(s) for s in spec["mandatory"]) + ".")
    if spec.get("nice"):
        parts.append("Good to have: " + ", ".join(name(s) for s in spec["nice"]) + ".")
    if spec.get("project_type"):
        parts.append(f"{spec['project_type']} project.")
    return " ".join(p for p in parts if p).strip()


# ---------------------------------------------------------------- encoders
def _tokens(text: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9+#./]+", text.lower()) if w not in STOP and len(w) > 1]
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]


class TfidfIndex:
    kind, model = "tfidf", "tf-idf (words + word pairs)"

    def __init__(self, texts: dict[str, str]):
        self.ids = list(texts)
        docs = [_tokens(texts[i]) for i in self.ids]
        df = defaultdict(int)
        for d in docs:
            for t in set(d):
                df[t] += 1
        n = len(docs)
        self.idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}
        post = defaultdict(lambda: ([], []))
        for row, d in enumerate(docs):
            vec = self._vec(d)
            for t, w in vec.items():
                post[t][0].append(row)
                post[t][1].append(w)
        self.post = {t: (np.array(r, dtype=np.int32), np.array(w, dtype=np.float32)) for t, (r, w) in post.items()}

    def _vec(self, toks: list[str]) -> dict[str, float]:
        tf = defaultdict(int)
        for t in toks:
            if t in self.idf:
                tf[t] += 1
        v = {t: (1 + math.log(c)) * self.idf[t] for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def scores(self, text: str) -> np.ndarray:
        out = np.zeros(len(self.ids), dtype=np.float32)
        for t, w in self._vec(_tokens(text)).items():
            r, x = self.post[t]
            np.add.at(out, r, x * w)
        return out


class EmbeddingIndex:
    kind = "transformer"

    def __init__(self, ids: list[str], vectors: np.ndarray, encoder, model: str):
        self.ids, self.vectors, self.encoder, self.model = ids, vectors, encoder, model

    def scores(self, text: str) -> np.ndarray:
        q = self.encoder(["query: " + text if "e5" in self.model else text])[0]
        return self.vectors @ q


_ENCODER = {}


def transformer_encoder(model: str = MODEL):
    """A function texts → L2-normalised float32 matrix, backed by sentence-transformers (loaded once)."""
    if model not in _ENCODER:
        from sentence_transformers import SentenceTransformer       # pip install -r backend/requirements-ml.txt
        m = SentenceTransformer(model, device="cpu")
        _ENCODER[model] = lambda texts: np.asarray(m.encode(list(texts), batch_size=64, normalize_embeddings=True,
                                                            show_progress_bar=False, convert_to_numpy=True), dtype=np.float32)
    return _ENCODER[model]


def backend() -> str:
    if MODE in ("tfidf", "off", "transformer"):
        return MODE
    try:
        import importlib.util
        return "transformer" if importlib.util.find_spec("sentence_transformers") else "tfidf"
    except Exception:
        return "tfidf"


# ---------------------------------------------------------------- index lifecycle (one per database file)
_INDEX: dict[str, object] = {}
_STATUS: dict[str, dict] = {}
_LOCK = threading.Lock()
_override_encoder = None        # tests: a fake encoder function


def _db_key(conn) -> str:
    return conn.execute("PRAGMA database_list").fetchone()[2] or config.DB_PATH


def _cache_file(conn, model: str) -> Path:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", model).strip("-")
    return Path(_db_key(conn)).resolve().parent / "embeddings" / f"profiles-{slug}.npz"


def _hash(t: str) -> str:
    return hashlib.sha1(t.encode()).hexdigest()[:12]


def build(conn, kind: str | None = None) -> dict:
    """(Re)build the profile index. Transformer: only new/changed profiles are re-embedded (cached on disk)."""
    kind = kind or backend()
    key = _db_key(conn)
    t0 = time.time()
    if kind == "off":
        _INDEX.pop(key, None)
        _STATUS[key] = {"backend": "off", "ready": False}
        return _STATUS[key]
    with _LOCK:
        _STATUS.setdefault(key, {})["building"] = True
        try:
            texts = profile_texts(conn)
            recomputed = 0
            if kind == "transformer":
                enc = _override_encoder or transformer_encoder(MODEL)
                f = _cache_file(conn, MODEL)
                old = {}
                if f.exists():
                    z = np.load(f, allow_pickle=False)
                    old = {i: (h, v) for i, h, v in zip(z["ids"].tolist(), z["hashes"].tolist(), z["vectors"])}
                ids = list(texts)
                hashes = [_hash(texts[i]) for i in ids]
                todo = [n for n, (i, h) in enumerate(zip(ids, hashes)) if old.get(i, (None,))[0] != h]
                new = enc([texts[ids[n]] for n in todo]) if todo else None
                dim = new.shape[1] if new is not None else len(next(iter(old.values()))[1])
                vecs = np.zeros((len(ids), dim), dtype=np.float32)
                fresh = set(todo)
                for n, i in enumerate(ids):
                    if n not in fresh:
                        vecs[n] = old[i][1]
                if new is not None:
                    vecs[todo] = new
                recomputed = len(todo)
                f.parent.mkdir(parents=True, exist_ok=True)
                np.savez(f, ids=np.array(ids), hashes=np.array(hashes), vectors=vecs)
                idx = EmbeddingIndex(ids, vecs, enc, MODEL)
            else:
                idx = TfidfIndex(texts)
                recomputed = len(texts)
            _INDEX[key] = idx
            _STATUS[key] = {"backend": idx.kind, "model": idx.model, "ready": True, "profiles": len(texts),
                            "recomputed": recomputed, "built_on": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "seconds": round(time.time() - t0, 1), "building": False}
            log.info("semantic index (%s) ready: %s profiles, %s embedded in %.1fs", idx.kind, len(texts), recomputed, time.time() - t0)
            return _STATUS[key]
        except Exception as e:
            _STATUS[key] = {"backend": kind, "ready": False, "building": False, "error": f"{e.__class__.__name__}: {e}"[:300]}
            log.warning("semantic index build failed: %s", e)
            raise


def index(conn, build_if_missing: bool = True):
    """The ready index, or None. TF-IDF builds on first use (seconds); a transformer index is loaded from the disk cache
    if present, otherwise built in the background so no request waits for 10,000 embeddings."""
    key = _db_key(conn)
    if key in _INDEX:
        return _INDEX[key]
    kind = backend()
    if kind == "off" or not build_if_missing:
        return None
    if kind == "tfidf":
        try:
            build(conn, "tfidf")
        except Exception:
            return None
        return _INDEX.get(key)
    if _cache_file(conn, MODEL).exists() and not _STATUS.get(key, {}).get("building"):
        try:
            build(conn, "transformer")                 # cache hit: only changed profiles are embedded
            return _INDEX.get(key)
        except Exception:
            return None
    start_background_build(key)
    return None


def start_background_build(key: str | None = None):
    from ..db import connect
    key = key or config.DB_PATH
    if _STATUS.get(key, {}).get("building"):
        return
    _STATUS[key] = {**_STATUS.get(key, {}), "building": True, "backend": backend()}

    def run():
        c = connect(key)
        try:
            build(c)
        except Exception:
            pass
        finally:
            c.close()
    threading.Thread(target=run, name="semantic-build", daemon=True).start()


def status(conn) -> dict:
    key = _db_key(conn)
    s = dict(_STATUS.get(key, {}))
    s.setdefault("backend", backend())
    s.setdefault("ready", key in _INDEX)
    s["mode"] = MODE
    s["points"] = POINTS
    s["search"] = search_mode(s["backend"], True) if s["backend"] != "off" else "keywords only"
    s["keyword_weight"] = KEYWORD_WEIGHT
    s["model"] = s.get("model") or (MODEL if s["backend"] == "transformer" else "tf-idf (words + word pairs)" if s["backend"] == "tfidf" else None)
    s["transformer_installed"] = backend() == "transformer" or _transformer_installed()
    return s


def _transformer_installed() -> bool:
    try:
        import importlib.util
        return bool(importlib.util.find_spec("sentence_transformers"))
    except Exception:
        return False


def reset():
    _INDEX.clear()
    _STATUS.clear()


# ---------------------------------------------------------------- uses
def similarities(conn, text: str, emp_ids: list[str]) -> dict[str, float] | None:
    idx = index(conn)
    if idx is None or not text.strip():
        return None
    sc = idx.scores(text)
    pos = {e: n for n, e in enumerate(idx.ids)}
    return {e: float(sc[pos[e]]) for e in emp_ids if e in pos}


def adjust(results: list[dict], sims: dict[str, float] | None, kind: str) -> None:
    """Add a bounded 'profile similarity' component (±POINTS) relative to the eligible pool, in place."""
    if not sims or len(results) < 2 or POINTS <= 0:
        return
    vals = np.array([sims.get(r["emp_id"], np.nan) for r in results], dtype=np.float64)
    ok = ~np.isnan(vals)
    if ok.sum() < 2:
        return
    mu, sd = float(np.nanmean(vals)), float(np.nanstd(vals)) or 1.0
    for r, v in zip(results, vals):                    # the fit label keeps describing skill fit; only the order moves
        z = 0.0 if math.isnan(v) else max(-1.0, min(1.0, (v - mu) / sd / 2))
        pts = round(POINTS * z, 1)
        r["breakdown"]["semantic"] = {"fit": None if math.isnan(v) else round(v, 3), "points": pts, "max": POINTS, "backend": kind}
        r["score"] = round(max(0.0, min(100.0, r["score"] + pts)), 1)
        r["semantic_similarity"] = None if math.isnan(v) else round(v, 3)


def keyword_scores(conn, query: str) -> tuple[dict[str, float], list[str]]:
    """The skill-name route: skills recognised in the text, people scored by their levels in them."""
    from .chat.rules import scan_skills
    from .skills import get_index
    found = [sid for sid, _ in scan_skills(query, get_index(conn))]
    score = defaultdict(float)
    if found:
        for r in rows(conn, f"""SELECT es.emp_id, es.proficiency FROM employee_skills es JOIN employees e USING(emp_id)
                               WHERE e.function='Delivery' AND es.skill_id IN ({','.join('?' * len(found))})""", found):
            score[r["emp_id"]] += r["proficiency"]
    return dict(score), found


def hybrid(sim: np.ndarray, ids: list[str], kw: dict[str, float], weight: float | None = None) -> np.ndarray:
    """Similarity blended with skill keywords (each scaled to its best score; KEYWORD_WEIGHT to keywords, default half).
    Pure similarity when no skill is named. Transformer + keywords was the best method in the evaluation (P@20 0.91)."""
    w = KEYWORD_WEIGHT if weight is None else weight
    if not kw or w <= 0:
        return sim
    top_s = float(sim.max()) or 1.0
    top_k = max(kw.values()) or 1.0
    k = np.array([kw.get(e, 0.0) for e in ids], dtype=np.float32)
    return (1 - w) * np.clip(sim, 0, None) / top_s + w * k / top_k


def search_mode(kind: str, skills_named: bool) -> str:
    """What a search actually used: 'transformer + keywords', 'transformer', 'tfidf + keywords' or 'tfidf'."""
    return f"{kind} + keywords" if skills_named and KEYWORD_WEIGHT > 0 else kind


def search(conn, query: str, limit: int = 25, statuses: list[str] | None = None) -> dict:
    """Plain-English talent search: 'someone who built claims data pipelines on Azure'. Hybrid when skills are named."""
    idx = index(conn)
    if idx is None:
        st = status(conn)
        return {"ready": False, "status": st, "results": []}
    kw, found = keyword_scores(conn, query)
    sc = hybrid(idx.scores(query), idx.ids, kw)
    order = np.argsort(-sc)
    allowed = None
    if statuses:
        allowed = {r["emp_id"] for r in rows(conn, f"SELECT emp_id FROM employees WHERE status IN ({','.join('?' * len(statuses))})",
                                             statuses)}
    picked = []
    for n in order:
        if sc[n] <= 0:
            break
        e = idx.ids[n]
        if allowed is None or e in allowed:
            picked.append((e, float(sc[n])))
        if len(picked) >= limit:
            break
    from .skills import get_index
    named = [get_index(conn).get(s)["name"] for s in found]
    mode = search_mode(idx.kind, bool(found))
    if not picked:
        return {"ready": True, "backend": idx.kind, "mode": mode, "model": idx.model, "skills_named": named, "results": []}
    info = {r["emp_id"]: r for r in rows(conn, f"""SELECT e.emp_id, e.first_name || ' ' || e.last_name AS name, e.designation, e.grade,
                                                       e.role_family_name, e.base_location, e.status, e.total_exp_years, e.ibu_id,
                                                       r.availability_date, r.bench_aging_days
                                                FROM employees e JOIN residency_snapshot r USING(emp_id)
                                                WHERE e.emp_id IN ({','.join('?' * len(picked))})""", [p[0] for p in picked])}
    texts = profile_texts(conn, [p[0] for p in picked])
    q = set(_tokens(query))
    out = []
    for e, s in picked:
        t = texts.get(e, "")
        sentences = re.split(r"(?<=[.:])\s+(?=[A-Z])", t)
        best = max(sentences, key=lambda x: len(q & set(_tokens(x)))) if sentences else ""
        out.append({**info.get(e, {"emp_id": e}), "similarity": round(s, 3), "evidence": best[:220]})
    return {"ready": True, "backend": idx.kind, "mode": mode, "model": idx.model, "skills_named": named, "results": out}
