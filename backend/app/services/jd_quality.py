"""JD quality check: what a role usually needs, compared with what the requester entered.

Expected skills for a role come from three data sources (always available, instant):
  role family    the family's core / common skills (e.g. Data Engineering: Python, SQL, PySpark, Spark core)
  demand history how often each skill was mandatory in past demands for this role family
  project stack  skills used on the chosen project that also belong to this kind of role
"Ask AI to review" adds Gemini's view for the exact title and seniority, limited to real catalogue skills and fact-checked.

Checks (each an issue with severity and, where possible, a one-click fix):
  missing core skills · core skills only under good-to-have · unusual mandatory skills · too many mandatory skills
  (with how much internal supply each costs) · alternatives both mandatory (Snowflake *and* Databricks) · levels too high
  for the grade · experience vs grade · tight start date with little supply · no good-to-have skills
"""
from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections import defaultdict
from datetime import date, timedelta

from pydantic import BaseModel

from .. import config
from ..db import one, rows
from . import matching
from .chat import llm, slots
from .skills import get_index

TIER = {"core": 1.0, "common": 0.55, "optional": 0.25}
SEVERITY_COST = {"high": 25, "medium": 12, "low": 5}
LEVEL_WORD = {1: "basic", 2: "beginner", 3: "working", 4: "advanced", 5: "expert"}
GRADE_EXP = dict(slots.GRADE_MIN_EXP)
GRADES = [g for g, _ in slots.GRADE_MIN_EXP]


# ---------------------------------------------------------------- reference data (per database)
class _Ref:
    def __init__(self, conn):
        self.family_name = {r["role_family"]: r["role_family_name"] for r in rows(conn, """SELECT DISTINCT role_family,
                                                                                        role_family_name FROM role_family_skills""")}
        self.tier = defaultdict(dict)
        for r in rows(conn, "SELECT role_family, skill_id, tier FROM role_family_skills"):
            self.tier[r["role_family"]][r["skill_id"]] = r["tier"]
        self.hist = defaultdict(lambda: defaultdict(lambda: [0, 0]))      # family → skill → [mandatory, any]
        self.n_demands = defaultdict(int)
        self.mand_counts = defaultdict(list)
        per = defaultdict(lambda: [0, None])
        for r in rows(conn, """SELECT d.demand_id, d.role_family, ds.skill_id, ds.mandatory FROM demands d
                               JOIN demand_skills ds USING(demand_id) WHERE d.role_family IS NOT NULL"""):
            h = self.hist[r["role_family"]][r["skill_id"]]
            h[0] += r["mandatory"]
            h[1] += 1
            per[r["demand_id"]][0] += r["mandatory"]
            per[r["demand_id"]][1] = r["role_family"]
        for n, fam in per.values():
            self.n_demands[fam] += 1
            self.mand_counts[fam].append(n)
        self.alt = defaultdict(set)
        self.related = defaultdict(set)
        for r in rows(conn, "SELECT skill_a, skill_b, relation, strength FROM skill_relations"):
            self.related[r["skill_a"]].add(r["skill_b"])
            self.related[r["skill_b"]].add(r["skill_a"])
            if r["relation"] == "same_family":
                self.alt[r["skill_a"]].add(r["skill_b"])
                self.alt[r["skill_b"]].add(r["skill_a"])

    def typical_mandatory(self, fam) -> tuple[int, int]:
        c = sorted(self.mand_counts.get(fam) or [5])
        return int(statistics.median(c)), c[min(len(c) - 1, int(len(c) * 0.9))]


_REF: dict[str, _Ref] = {}


def _ref(conn) -> _Ref:
    k = conn.execute("PRAGMA database_list").fetchone()[2]
    if k not in _REF:
        _REF[k] = _Ref(conn)
    return _REF[k]


# ---------------------------------------------------------------- draft normalisation (lenient: works on half-filled forms)
def _skills(conn, items, mandatory: bool) -> list[dict]:
    idx = get_index(conn)
    out, seen = [], set()
    for it in items or []:
        if isinstance(it, str):
            it = {"skill": it}
        name = (it.get("skill") or it.get("skill_id") or "").strip()
        if not name:
            continue
        s = idx.get(name) or idx.normalize(name)["match"]
        if s and s["skill_id"] not in seen:
            seen.add(s["skill_id"])
            out.append({"skill_id": s["skill_id"], "name": s["name"], "type": s["type"], "input": name,
                        "min_proficiency": it.get("min_proficiency") or (3 if mandatory else 2)})
    return out


def _draft(conn, p: dict) -> dict:
    d = {"role_title": (p.get("role_title") or "").strip(), "positions": p.get("positions") or 1,
         "grade_min": p.get("grade_min"), "grade_max": p.get("grade_max"), "exp_min": p.get("exp_min"), "exp_max": p.get("exp_max"),
         "needed_by": p.get("needed_by"), "project_id": p.get("project_id"), "account_id": p.get("account_id"),
         "ibu_id": p.get("ibu_id"), "locations": p.get("locations") or [], "work_mode": p.get("work_mode"),
         "remote_allowed": bool(p.get("remote_allowed")), "overprovision_factor": p.get("overprovision_factor") or 1.0,
         "shift": p.get("shift"), "duration_months": p.get("duration_months"), "client_interview": p.get("client_interview"),
         "priority": p.get("priority")}
    d["mandatory"] = _skills(conn, p.get("mandatory_skills"), True)
    mand = {m["skill_id"] for m in d["mandatory"]}
    d["nice"] = [n for n in _skills(conn, p.get("nice_skills"), False) if n["skill_id"] not in mand]
    if d["project_id"]:
        pr = one(conn, """SELECT p.project_id, p.name, p.project_type, p.account_id, p.ibu_id, a.name account
                          FROM projects p JOIN accounts a USING(account_id) WHERE p.project_id=?""", (d["project_id"],))
        if pr:
            d.update(project_name=pr["name"], project_type=pr["project_type"], account_id=pr["account_id"],
                     ibu_id=pr["ibu_id"], account_name=pr["account"])
    if d["account_id"] and not d.get("account_name"):
        a = one(conn, "SELECT name, ibu_id FROM accounts WHERE account_id=?", (d["account_id"],))
        if a:
            d["account_name"], d["ibu_id"] = a["name"], d["ibu_id"] or a["ibu_id"]
    fam = p.get("role_family") or slots.family_from_title(d["role_title"])
    if not fam and d["mandatory"]:
        from .demands import guess_role_family
        fam = guess_role_family(conn, [m["skill_id"] for m in d["mandatory"]])
    d["role_family"] = fam
    return d


# ---------------------------------------------------------------- expected skills
def expected_skills(conn, fam: str | None, project_id: str | None = None, limit: int = 14) -> list[dict]:
    R = _ref(conn)
    if not fam:
        return []
    idx = get_index(conn)
    n = max(1, R.n_demands.get(fam, 0))
    stack = {r["skill_id"] for r in rows(conn, "SELECT skill_id FROM project_skills WHERE project_id=?", (project_id,))} if project_id else set()
    vocab = set(R.tier[fam]) | set(R.hist[fam])
    out = []
    for sid in vocab | (stack & vocab):
        tier = R.tier[fam].get(sid)
        m, a = R.hist[fam].get(sid, (0, 0))
        mand_share, any_share = m / n, a / n
        on_project = sid in stack
        score = 0.5 * TIER.get(tier, 0) + 0.4 * mand_share + 0.15 * any_share + (0.25 if on_project else 0)
        usually_mandatory = tier == "core" or mand_share >= 0.5
        often = usually_mandatory or tier == "common" or any_share >= 0.2 or on_project
        if not often:
            continue
        s = idx.get(sid)
        why = []
        if tier:
            why.append(f"{tier} skill for {R.family_name.get(fam, fam)}")
        if R.n_demands.get(fam) and m:
            why.append(f"mandatory in {round(100 * mand_share)}% of past {R.family_name.get(fam, fam)} demands")
        if on_project:
            why.append("used on the chosen project")
        out.append({"skill_id": sid, "name": s["name"], "type": s["type"], "score": round(score, 3),
                    "usually_mandatory": usually_mandatory, "tier": tier, "mandatory_share": round(mand_share, 2),
                    "on_project": on_project, "why": why})
    out.sort(key=lambda x: (-x["usually_mandatory"], -x["score"], x["name"]))
    return out[:limit]


# ---------------------------------------------------------------- analysis
def analyse(conn, payload: dict, with_supply: bool = False, supply: dict | None = None) -> dict:
    R = _ref(conn)
    d = _draft(conn, payload)
    fam = d["role_family"]
    fam_name = R.family_name.get(fam, fam) if fam else None
    exp = expected_skills(conn, fam, d.get("project_id"))
    mand = {m["skill_id"]: m for m in d["mandatory"]}
    nice = {n["skill_id"]: n for n in d["nice"]}
    issues = []

    def issue(code, sev, msg, fix=None):
        issues.append({"code": code, "severity": sev, "message": msg, **({"fix": fix} if fix else {})})

    if not fam:
        issue("unknown_role", "low", "Add a role title (e.g. “Senior Data Engineer”) so the role's usual skills can be checked.")
    # 1. missing core skills
    missing = [e for e in exp if e["usually_mandatory"] and e["skill_id"] not in mand and e["skill_id"] not in nice]
    if missing and d["mandatory"]:
        names = ", ".join(e["name"] for e in missing[:4])
        issue("missing_core", "medium", f"Usually required for a {fam_name} role but not listed: {names}.",
              {"action": "add_mandatory", "skills": [{"skill_id": e["skill_id"], "name": e["name"]} for e in missing[:4]]})
    # 2. core skill only good-to-have
    demoted = [e for e in exp if e["usually_mandatory"] and e["skill_id"] in nice]
    if demoted:
        issue("core_as_nice", "low", f"{', '.join(e['name'] for e in demoted[:3])} is usually mandatory for {fam_name} — "
                                     f"keep it good-to-have only if it really is optional.",
              {"action": "make_mandatory", "skills": [{"skill_id": e["skill_id"], "name": e["name"]} for e in demoted[:3]]})
    # 3. unusual mandatory skills (not part of this kind of role, the project, or related to its usual skills)
    if fam and d["mandatory"]:
        vocab = set(R.tier[fam]) | set(R.hist[fam]) | ({e["skill_id"] for e in exp if e["on_project"]})
        usual = {e["skill_id"] for e in exp}
        odd = [m for sid, m in mand.items() if sid not in vocab and not (R.related[sid] & (usual | set(mand) - {sid}))
               and m["type"] != "domain"]
        if odd:
            issue("unusual_mandatory", "medium" if len(odd) > 1 else "low",
                  f"Unusual for a {fam_name} role: {', '.join(m['name'] for m in odd)} — make "
                  f"{'them' if len(odd) > 1 else 'it'} good-to-have unless {'they are' if len(odd) > 1 else 'it is'} truly required.",
                  {"action": "move_to_nice", "skills": [{"skill_id": m["skill_id"], "name": m["name"]} for m in odd]})
    # 4. too many mandatory skills
    median, p90 = R.typical_mandatory(fam)
    k = len(d["mandatory"])
    relax = (supply or {}).get("relaxations") or []
    sup = supply
    if with_supply and sup is None and d["mandatory"] and d.get("ibu_id") and d.get("needed_by"):
        try:
            from .demands import to_spec
            sp = to_spec(conn, _spec_payload(d))
            sup = matching.supply_check(conn, sp)
            relax = sup.get("relaxations") or []
        except Exception:
            sup = None
    if k > max(p90, 6):
        best = [r for r in relax if r.get("gain", 0) > 0][:2]
        if best:
            extra = " Making " + " and ".join(f"{r['name']} good-to-have would add {r['gain']} full matches" for r in best) + "."
            move = [{"skill_id": r["skill_id"], "name": r["name"]} for r in best]
        else:                       # no supply signal: suggest the least typical mandatory skills for this role
            typ = {e["skill_id"]: e["score"] for e in exp}
            least = sorted(d["mandatory"], key=lambda m: (typ.get(m["skill_id"], -1), m["name"]))[:max(1, k - median)]
            move = [{"skill_id": m["skill_id"], "name": m["name"]} for m in least]
            extra = f" The least typical for this role: {', '.join(m['name'] for m in move)}."
        issue("too_many_mandatory", "high" if k >= p90 + 3 else "medium",
              f"{k} mandatory skills — {fam_name or 'similar'} demands usually list {median} (rarely more than {p90}). "
              f"Every extra mandatory skill shrinks the internal pool.{extra}",
              {"action": "move_to_nice", "skills": move})
    elif relax and sup and sup.get("verdict") == "scarce":
        best = next((r for r in relax if r.get("gain", 0) > 0), None)
        if best:
            issue("bottleneck_skill", "medium", f"Internal supply is short. Making {best['name']} good-to-have would add "
                                                f"{best['gain']} full matches.",
                  {"action": "move_to_nice", "skills": [{"skill_id": best["skill_id"], "name": best["name"]}]})
    # 5. alternatives both mandatory
    seen = set()
    for a in mand:
        for b in R.alt[a] & set(mand):
            pair = tuple(sorted((a, b)))
            if pair in seen:
                continue
            seen.add(pair)
            issue("alternatives_mandatory", "low", f"{mand[a]['name']} and {mand[b]['name']} do the same job — if either is fine, "
                                                   f"make one of them good-to-have.",
                  {"action": "move_to_nice", "skills": [{"skill_id": b, "name": mand[b]["name"]}]})
    # 6. levels vs grade
    gmax = d.get("grade_max") or d.get("grade_min")
    junior = gmax in ("A1", "A2", "A3")
    experts = [m for m in d["mandatory"] if (m["min_proficiency"] or 0) >= 5]
    advanced = [m for m in d["mandatory"] if (m["min_proficiency"] or 0) >= 4]
    if junior and (experts or len(advanced) >= 3):
        issue("levels_high", "medium", f"{'Expert' if experts else 'Advanced'} level on {len(experts) or len(advanced)} skill(s) is rare at "
                                        f"grade {d.get('grade_min') or ''}–{gmax}; working level (3) is typical.",
              {"action": "set_level", "level": 3, "skills": [{"skill_id": m["skill_id"], "name": m["name"]} for m in (experts or advanced)]})
    elif len(experts) >= 3:
        issue("levels_high", "low", f"Expert level on {len(experts)} skills narrows the pool a lot — keep 5 for the one or two that matter most.")
    # 7. experience vs grade
    if d.get("grade_min") in GRADE_EXP and d.get("exp_min") is not None:
        lo = GRADE_EXP[d["grade_min"]]
        nxt = GRADES[min(len(GRADES) - 1, GRADES.index(gmax) + 1)] if gmax in GRADES else None
        hi = GRADE_EXP.get(nxt, 30) + 3 if nxt and nxt != gmax else 30
        if float(d["exp_min"]) > hi:
            issue("exp_vs_grade", "medium", f"{d['exp_min']:g}+ years is above the usual range for grade {d['grade_min']}–{gmax} "
                                            f"(about {lo}–{hi} years) — raise the grade band or lower the experience.")
        elif d.get("exp_max") is not None and float(d["exp_max"]) < lo:
            issue("exp_vs_grade", "medium", f"Up to {d['exp_max']:g} years is below the usual range for grade {d['grade_min']} "
                                            f"(from about {lo} years).")
    # 8. timing
    if d.get("needed_by"):
        try:
            days = (date.fromisoformat(str(d["needed_by"])[:10]) - config.as_of()).days
            if days < 14 and sup and sup.get("verdict") != "healthy":
                issue("tight_timing", "high", f"Needed in {days} days but internal supply is {sup['verdict']} — there's no time to train; "
                                              f"move the date or plan external hiring in parallel.")
        except ValueError:
            pass
    # 9. no good-to-have
    nice_sugg = [e for e in exp if not e["usually_mandatory"] and e["skill_id"] not in mand and e["skill_id"] not in nice]
    if d["mandatory"] and not d["nice"] and nice_sugg:
        issue("no_nice", "low", "No good-to-have skills — adding a few helps rank candidates who are otherwise equal.",
              {"action": "add_nice", "skills": [{"skill_id": e["skill_id"], "name": e["name"]} for e in nice_sugg[:3]]})

    score = max(0, 100 - sum(SEVERITY_COST[i["severity"]] for i in issues))
    if not d["mandatory"]:
        score, verdict = None, "incomplete"
    else:
        verdict = "good" if score >= 85 else "needs attention" if score >= 60 else "weak"
    order = {"high": 0, "medium": 1, "low": 2}
    issues.sort(key=lambda i: order[i["severity"]])
    return {
        "role_family": fam, "role_family_name": fam_name, "score": score, "verdict": verdict, "issues": issues,
        "expected": exp,
        "suggested_mandatory": [e for e in exp if e["usually_mandatory"] and e["skill_id"] not in mand][:6],
        "suggested_nice": nice_sugg[:6],
        "typical_mandatory": {"median": median, "p90": p90, "yours": k},
        "entered": [{"input": m["input"], "skill_id": m["skill_id"], "name": m["name"], "mandatory": True} for m in d["mandatory"]]
                   + [{"input": n["input"], "skill_id": n["skill_id"], "name": n["name"], "mandatory": False} for n in d["nice"]],
        "supply": {k2: sup.get(k2) for k2 in ("verdict", "needed", "fully_matching_in_time", "ready_in_time_with_training")} if sup else None,
    }


def _spec_payload(d: dict) -> dict:
    return {"ibu_id": d.get("ibu_id"), "account_id": d.get("account_id"), "project_id": d.get("project_id"),
            "role_family": d.get("role_family"), "grade_min": d.get("grade_min") or "A2", "grade_max": d.get("grade_max") or "C1",
            "exp_min": d.get("exp_min") if d.get("exp_min") is not None else 0, "exp_max": d.get("exp_max") if d.get("exp_max") is not None else 30,
            "locations": d.get("locations") or [], "work_mode": d.get("work_mode") or "Hybrid", "remote_allowed": d.get("remote_allowed") or not d.get("locations"),
            "needed_by": str(d["needed_by"])[:10], "positions": int(d.get("positions") or 1),
            "overprovision_factor": float(d.get("overprovision_factor") or 1.0),
            "mandatory": [{"skill_id": m["skill_id"], "mandatory": 1, "min_proficiency": m["min_proficiency"], "weight": 1.0} for m in d["mandatory"]],
            "nice": [{"skill_id": n["skill_id"], "mandatory": 0, "min_proficiency": n["min_proficiency"], "weight": 0.5} for n in d["nice"]],
            "role_title": d.get("role_title")}


def for_demand(conn, demand_id: str) -> dict:
    from . import demands
    dem = demands.get(conn, demand_id)
    payload = {**{k: dem.get(k) for k in ("role_title", "role_family", "positions", "grade_min", "grade_max", "exp_min", "exp_max",
                                           "needed_by", "project_id", "account_id", "ibu_id", "locations", "work_mode",
                                           "remote_allowed", "overprovision_factor", "shift", "duration_months",
                                           "client_interview", "priority")},
               "mandatory_skills": [{"skill": s["skill_id"], "min_proficiency": s["min_proficiency"]} for s in dem["skills"] if s["mandatory"]],
               "nice_skills": [{"skill": s["skill_id"]} for s in dem["skills"] if not s["mandatory"]]}
    sup = dem.get("match_stats")
    need = max(1, math.ceil((dem.get("positions") or 1) * (dem.get("overprovision_factor") or 1)))
    return analyse(conn, payload, supply={**sup, "needed": need, "verdict": _verdict(sup, dem)} if sup else None) | {"demand_id": demand_id}


def _verdict(stats: dict, dem: dict) -> str:
    need = max(1, math.ceil((dem.get("positions") or 1) * (dem.get("overprovision_factor") or 1)))
    return "healthy" if stats.get("fully_matching_in_time", 0) >= need else \
        "trainable" if stats.get("ready_in_time_with_training", 0) >= need else "scarce"


# ---------------------------------------------------------------- AI review (Gemini, on request)
class _Pick(BaseModel):
    skill: str
    note: str


class _Review(BaseModel):
    must_have: list[_Pick]
    nice_to_have: list[_Pick]
    questionable: list[_Pick]
    notes: list[str]


REVIEW_SYSTEM = """You review the skills on an internal staffing request at an IT services company.
Given the role title, seniority, project context, the skills the requester entered, and a list of skills usually seen for
this kind of role, decide:
- must_have: skills this exact role really needs as mandatory (from either list) — at most 6.
- nice_to_have: helpful extras — at most 5.
- questionable: entered mandatory skills that look unnecessary or too much for this role — with a short reason.
- notes: up to 3 short, practical remarks (e.g. seniority vs levels, too many mandatory skills).
Use ONLY skill names that appear in the input lists, spelled exactly. Each note max 20 words. No numbers that are not in the input.
Return JSON {"must_have": [{"skill","note"}], "nice_to_have": [...], "questionable": [...], "notes": [...]}."""
_REVIEW_CACHE: dict[str, dict] = {}


def ai_review(conn, payload: dict) -> dict:
    """Gemini's view of the skills for this exact title/seniority; names are checked against the catalogue."""
    from .explain import grounded
    base = analyse(conn, payload)
    d = _draft(conn, payload)
    facts = {"role_title": d["role_title"], "role_family": base["role_family_name"], "grade": f"{d.get('grade_min') or ''}-{d.get('grade_max') or ''}",
             "experience_years": [d.get("exp_min"), d.get("exp_max")], "project": d.get("project_name"), "project_type": d.get("project_type"),
             "account": d.get("account_name"),
             "entered_mandatory": [f"{m['name']} (level {m['min_proficiency']})" for m in d["mandatory"]],
             "entered_good_to_have": [n["name"] for n in d["nice"]],
             "usually_seen": [{"skill": e["name"], "usually_mandatory": e["usually_mandatory"]} for e in base["expected"]],
             "typical_mandatory_count": base["typical_mandatory"]["median"]}
    key = hashlib.sha1(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()
    if key in _REVIEW_CACHE:
        return _REVIEW_CACHE[key]
    data, source = llm.generate_json(REVIEW_SYSTEM, json.dumps(facts, ensure_ascii=False, default=str), _Review)
    if not data:
        return {"source": source, "available": False, "message": "The AI review isn't available — the checks above are data-driven."}
    allowed = {e["name"].lower(): e for e in base["expected"]} | {m["name"].lower(): m for m in d["mandatory"] + d["nice"]}

    def clean(items):
        out = []
        for i in items or []:
            n = str(i.get("skill", "")).strip().lower()
            if n in allowed and grounded(str(i.get("note", "")), facts):
                s = allowed[n]
                out.append({"skill_id": s["skill_id"], "name": s["name"], "note": str(i.get("note", ""))[:160]})
        return out
    mand = {m["skill_id"] for m in d["mandatory"]}
    nice = {n["skill_id"] for n in d["nice"]}
    res = {
        "source": "gemini", "available": True,
        "must_have": clean(data.get("must_have"))[:6], "nice_to_have": clean(data.get("nice_to_have"))[:5],
        "questionable": [q for q in clean(data.get("questionable")) if q["skill_id"] in mand][:5],
        "notes": [n[:200] for n in (data.get("notes") or []) if isinstance(n, str) and grounded(n, facts)][:3],
    }
    res["missing_must_have"] = [m for m in res["must_have"] if m["skill_id"] not in mand]
    res["add_nice"] = [m for m in res["nice_to_have"] if m["skill_id"] not in mand and m["skill_id"] not in nice]
    _REVIEW_CACHE[key] = res
    return res
