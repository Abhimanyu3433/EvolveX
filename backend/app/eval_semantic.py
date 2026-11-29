"""Evaluate semantic matching (Stage B) honestly, on this database.

    cd backend
    python -m app.eval_semantic                     # every backend that is available (transformer needs requirements-ml.txt)
    python -m app.eval_semantic --backends tfidf    # just one

Part 1 — talent search. 18 plain-English requests written for this evaluation, half naming skills ("Power BI developer with
DAX") and half paraphrased with no skill names ("analyst who builds interactive management dashboards"). For each, the
relevant people are defined by a rule on the data: right role family and at least k of the listed skills at level 3+.
Compared: the skill-keyword approach the app used before (find skill names in the text, rank by those skills' levels),
TF-IDF, and the transformer. Metrics: precision@20, nDCG@20, MRR.

Part 2 — matching. For every open demand: the ranking with and without the profile-similarity adjustment — how much of the
top 10 stays, how far people move, and how many of the top 10 have already worked on this project type.

Caveat: the data is synthetic and the relevance rule is ours, so read the numbers as "does the method understand wording
the skill list doesn't contain", not as real-world accuracy.
"""
from __future__ import annotations

import argparse
import math
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

from . import config
from .db import connect, rows
from .migrations import ensure_schema
from .services import matching, semantic
from .services.chat.rules import scan_skills
from .services.skills import get_index

# (query, kind, role families, skills, k = how many of the skills at level 3+ make someone relevant)
QUERIES = [
    ("Data engineer with PySpark, Databricks and Azure Data Factory", "skill names", {"DATA_ENG"}, ["PySpark", "Databricks", "Azure Data Factory"], 2),
    ("Selenium test automation engineer with Java and TestNG", "skill names", {"QA"}, ["Selenium", "TestNG", "Java"], 2),
    ("Power BI developer with DAX and SQL", "skill names", {"BI"}, ["Power BI", "DAX"], 2),
    ("Spring Boot microservices developer with Kafka", "skill names", {"JAVA_FS"}, ["Spring Boot", "Apache Kafka"], 2),
    ("React front-end developer with TypeScript", "skill names", {"FRONTEND"}, ["React", "TypeScript"], 2),
    ("Kubernetes and Terraform DevOps engineer", "skill names", {"DEVOPS"}, ["Kubernetes", "Terraform"], 2),
    ("Salesforce developer with Apex and Lightning Web Components", "skill names", {"SALESFORCE"}, ["Apex", "Lightning Web Components"], 1),
    ("SAP FICO consultant on S/4HANA", "skill names", {"SAP"}, ["SAP FICO", "SAP S/4HANA"], 2),
    ("COBOL and JCL mainframe developer", "skill names", {"MAINFRAME"}, ["COBOL", "JCL"], 1),
    ("someone who builds large-scale data processing jobs in Python on a lakehouse platform", "paraphrased", {"DATA_ENG"},
     ["PySpark", "Databricks", "Delta Lake", "Apache Spark"], 2),
    ("tester who automates browser-based regression suites", "paraphrased", {"QA"}, ["Selenium", "Cypress", "Playwright", "TestNG"], 1),
    ("analyst who builds interactive management dashboards and reports", "paraphrased", {"BI"}, ["Power BI", "Tableau", "DAX"], 1),
    ("backend engineer building event-driven services on the JVM", "paraphrased", {"JAVA_FS"}, ["Java", "Spring Boot", "Apache Kafka"], 2),
    ("UI developer building single-page web applications", "paraphrased", {"FRONTEND"}, ["React", "Angular", "TypeScript", "JavaScript"], 2),
    ("engineer who automates cloud infrastructure provisioning and container orchestration", "paraphrased", {"DEVOPS"},
     ["Terraform", "Kubernetes", "Docker"], 2),
    ("CRM platform developer for sales and service teams", "paraphrased", {"SALESFORCE"},
     ["Apex", "Salesforce Sales Cloud", "Salesforce Service Cloud", "Lightning Web Components"], 1),
    ("ERP finance and controlling functional consultant", "paraphrased", {"SAP"}, ["SAP FICO"], 1),
    ("engineer building assistants that answer questions over company documents with large language models", "paraphrased",
     {"GENAI"}, ["RAG", "Generative AI", "Azure OpenAI Service"], 1),
]
K = 20


def relevant_sets(conn) -> list[set[str]]:
    names = {r["name"]: r["skill_id"] for r in rows(conn, "SELECT skill_id, name FROM skills")}
    held = defaultdict(set)
    for r in rows(conn, "SELECT emp_id, skill_id FROM employee_skills WHERE proficiency >= 3"):
        held[r["emp_id"]].add(r["skill_id"])
    fam = {r["emp_id"]: r["role_family"] for r in rows(conn, "SELECT emp_id, role_family FROM employees WHERE function='Delivery'")}
    out = []
    for _, _, fams, skills, k in QUERIES:
        ids = {names[s] for s in skills if s in names}
        out.append({e for e, f in fam.items() if f in fams and len(held[e] & ids) >= min(k, len(ids))})
    return out


def keyword_ranker(conn):
    """What the app did before Stage B: recognise skill names in the text, rank people by their levels in those skills."""
    idx = get_index(conn)
    prof = defaultdict(dict)
    for r in rows(conn, """SELECT es.emp_id, es.skill_id, es.proficiency FROM employee_skills es JOIN employees e USING(emp_id)
                           WHERE e.function='Delivery'"""):
        prof[r["skill_id"]][r["emp_id"]] = r["proficiency"]

    def rank(q):
        found = [sid for sid, _ in scan_skills(q, idx)]
        score = defaultdict(float)
        for sid in found:
            for e, p in prof[sid].items():
                score[e] += p
        return [e for e, _ in sorted(score.items(), key=lambda x: (-x[1], x[0]))]
    return rank


def index_ranker(idx, conn=None):
    """Similarity alone, or (conn given) the hybrid the app's search uses: similarity + skill keywords."""
    def rank(q):
        s = idx.scores(q)
        if conn is not None:
            s = semantic.hybrid(s, idx.ids, semantic.keyword_scores(conn, q)[0])
        order = np.argsort(-s)
        return [idx.ids[i] for i in order[:500] if s[i] > 0]
    return rank


def metrics(ranked: list[str], rel: set[str]) -> dict:
    top = ranked[:K]
    hits = [1 if e in rel else 0 for e in top]
    dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits))
    ideal = sum(1 / math.log2(i + 2) for i in range(min(K, len(rel))))
    first = next((i for i, e in enumerate(ranked[:500]) if e in rel), None)
    return {"p@20": sum(hits) / K, "ndcg@20": dcg / ideal if ideal else 0.0, "mrr": 1 / (first + 1) if first is not None else 0.0}


def part1(conn, backends: list[str]) -> list[str]:
    texts = semantic.profile_texts(conn)
    rels = relevant_sets(conn)
    rankers = {"skill keywords (before)": keyword_ranker(conn)}
    if "tfidf" in backends:
        tf = semantic.TfidfIndex(texts)
        rankers["TF-IDF"] = index_ranker(tf)
        rankers["TF-IDF + keywords (hybrid)"] = index_ranker(tf, conn)
    if "transformer" in backends:
        t0 = time.time()
        enc = semantic.transformer_encoder(semantic.MODEL)
        ids = list(texts)
        vecs = enc([texts[i] for i in ids])
        emb = semantic.EmbeddingIndex(ids, vecs, enc, semantic.MODEL)
        name = semantic.MODEL.split("/")[-1]
        rankers[f"transformer ({name})"] = index_ranker(emb)
        rankers[f"transformer + keywords (hybrid, {name})"] = index_ranker(emb, conn)
        print(f"  embedded {len(ids)} profiles in {time.time() - t0:.0f}s")
    res = defaultdict(lambda: defaultdict(list))
    per_query = []
    for (q, kind, *_), rel in zip(QUERIES, rels):
        row = {"query": q, "kind": kind, "relevant": len(rel)}
        for name, rank in rankers.items():
            m = metrics(rank(q), rel)
            row[name] = m
            for k, v in m.items():
                res[(name, kind)][k].append(v)
                res[(name, "all")][k].append(v)
        per_query.append(row)
    lines = ["## Part 1 — talent search (18 plain-English requests)", "",
             f"Relevant people per request: median {int(np.median([len(r) for r in rels]))}. P@20 = share of the top 20 who are relevant.", "",
             "| Method | Requests | P@20 | nDCG@20 | MRR |", "|---|---|---|---|---|"]
    for name in rankers:
        for kind in ("skill names", "paraphrased", "all"):
            m = res[(name, kind)]
            lines.append(f"| {name} | {kind} | {np.mean(m['p@20']):.2f} | {np.mean(m['ndcg@20']):.2f} | {np.mean(m['mrr']):.2f} |")
    lines += ["", "Per request (P@20):", "", "| Request | Kind | Relevant | " + " | ".join(rankers) + " |",
              "|---|---|---|" + "---|" * len(rankers)]
    for r in per_query:
        lines.append(f"| {r['query']} | {r['kind']} | {r['relevant']} | " + " | ".join(f"{r[n]['p@20']:.2f}" for n in rankers) + " |")
    return lines


def part2(conn, backend: str) -> list[str]:
    semantic.reset()
    if backend == "transformer":
        semantic.build(conn, "transformer")
    else:
        semantic.build(conn, "tfidf")
    ptypes = defaultdict(set)
    for r in rows(conn, "SELECT DISTINCT a.emp_id, p.project_type FROM allocations a JOIN projects p USING(project_id)"):
        ptypes[r["emp_id"]].add(r["project_type"])
    overlap, moves, same_type_before, same_type_after, label_changes, n = [], [], [], [], 0, 0
    for d in rows(conn, "SELECT demand_id FROM demands WHERE status='Open' ORDER BY demand_id"):
        spec = matching.load_spec(conn, d["demand_id"])
        if not spec["mandatory"]:
            continue
        before = matching.run(conn, dict(spec, semantic=False), limit=10_000)["candidates"]
        after = matching.run(conn, dict(spec, semantic=True), limit=10_000)["candidates"]
        if len(before) < 10:
            continue
        n += 1
        b10, a10 = [c["emp_id"] for c in before[:10]], [c["emp_id"] for c in after[:10]]
        overlap.append(len(set(b10) & set(a10)) / 10)
        pos_after = {c["emp_id"]: i for i, c in enumerate(after)}
        moves.append(np.mean([abs(pos_after[c["emp_id"]] - i) for i, c in enumerate(before[:25]) if c["emp_id"] in pos_after]))
        if spec.get("project_type"):
            same_type_before.append(np.mean([spec["project_type"] in ptypes[e] for e in b10]))
            same_type_after.append(np.mean([spec["project_type"] in ptypes[e] for e in a10]))
        lb = {c["emp_id"]: c["fit_label"] for c in before}
        label_changes += sum(1 for c in after if lb.get(c["emp_id"]) != c["fit_label"])   # stays 0: labels describe skill fit
    return ["", f"## Part 2 — effect on matching ({backend}, ±{semantic.POINTS:g} points)", "",
            f"Open demands compared: {n}", "",
            "| Measure | Value |", "|---|---|",
            f"| Top 10 unchanged (share of people kept) | {np.mean(overlap):.0%} |",
            f"| Average move of the previous top 25 (places) | {np.mean(moves):.1f} |",
            f"| Top 10 who already worked on this project type — before | {np.mean(same_type_before):.0%} |",
            f"| … after | {np.mean(same_type_after):.0%} |",
            f"| Fit labels changed (all candidates, all demands) | {label_changes} |"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backends", default=None, help="comma-separated: tfidf,transformer (default: what's available)")
    a = ap.parse_args()
    avail = ["tfidf"] + (["transformer"] if semantic._transformer_installed() else [])
    backends = [b for b in (a.backends.split(",") if a.backends else avail) if b in ("tfidf", "transformer")]
    conn = connect()
    ensure_schema(conn)
    print(f"Evaluating on {config.DB_PATH} with: {', '.join(backends)}")
    lines = ["# Semantic matching — evaluation", "", f"Database: {config.DB_PATH} · as of {config.as_of()}", ""]
    lines += part1(conn, backends)
    lines += part2(conn, "transformer" if "transformer" in backends else "tfidf")
    lines += ["", "_Synthetic data and our own relevance rule: read these as a comparison between methods, not real-world accuracy._"]
    out = Path(config.DB_PATH).resolve().parent / "eval" / "semantic_eval.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\nSaved to {out}")


if __name__ == "__main__":
    main()
