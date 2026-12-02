"""Shortlist explanations: one or two plain sentences per candidate saying why they fit and what's in the way.

Built from the match facts only (score breakdown, skills met, gaps + training, availability, approvals):
  - template   always available, deterministic
  - gemini     when GEMINI_API_KEY is set: rewrites the same facts into natural sentences (one call per demand)
Grounding check: a Gemini sentence that mentions a number not present in that candidate's facts, or is too long, is
discarded and the template is used for that candidate. Results are cached per (demand, candidate) and reused until the
candidate's facts change (e.g. after re-matching).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone

from pydantic import BaseModel

from ..db import one, rows
from . import matching
from .chat import llm

MAX_CHARS = 380
ROLE = {"bench": "available", "training": "in training", "rolling_off": "rolling off", "rotation": "rotation due",
        "allocated": "allocated"}


class _Item(BaseModel):
    emp_id: str
    text: str


class _Out(BaseModel):
    items: list[_Item]


SYSTEM = """You write short explanations for a staffing lead deciding which internal employees to put forward for a role.
For each candidate write ONE or TWO plain sentences (max 45 words) saying why they fit and what stands in the way.
Rules:
- Use ONLY the facts given for that candidate. Never invent skills, projects, dates, numbers or opinions.
- Lead with the deciding points: mandatory skill fit, gaps and the training needed (with the ready-by date), availability,
  and whether a release approval is needed. Mention good-to-have skills or flags only if they matter.
- Plain business English, no praise words ("excellent", "perfect"), no bullet points, no first names of other candidates.
- Dates as e.g. "4 Dec". Return JSON {"items": [{"emp_id": ..., "text": ...}]} with one item per candidate."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _day(d: str | None) -> str | None:
    if not d:
        return None
    x = date.fromisoformat(d[:10])
    return f"{x.day} {x.strftime('%b')}"                       # "4 Dec" (no %-d: it isn't supported on Windows)


def _dates(text: str | None) -> str | None:
    return re.sub(r"\b\d{4}-\d{2}-\d{2}\b", lambda m: _day(m.group(0)), text) if text else text


def facts(c: dict) -> dict:
    met = [m for m in c.get("matched", []) if m.get("met")]
    return {
        "emp_id": c["emp_id"], "name": c["name"], "designation": c["designation"], "grade": c["grade"],
        "role_family": c.get("role_family_name"), "experience_years": c.get("total_exp_years"), "location": c.get("base_location"),
        "fit": c["fit_label"], "score": round(c["score"]), "mandatory_met": c["mandatory_met"], "mandatory_total": c["mandatory_total"],
        "skills_met": [f"{m['name']} level {m['actual']}{', verified' if m.get('verified') else ''}" for m in met][:5],
        "gaps": [{"skill": g["name"], "has_level": g["actual"], "needs_level": g["required"], "training_days": g.get("training_days")}
                 for g in c.get("gaps", [])][:4],
        "ready_by": _day(c.get("ready_by")) if c.get("gaps") else None, "ready_in_time": c.get("ready_in_time"),
        "good_to_have_met": [n["name"] for n in c.get("nice", []) if n.get("met")][:4],
        "pool": ROLE.get(c["pool"], c["pool"]), "availability": _dates(c.get("availability_label")),
        "available_from": _day(c.get("availability_date")),
        "bench_days": round(c["bench_aging_days"]) if c.get("bench_aging_days") and c["pool"] in ("bench", "training") else None,
        "months_on_account": round(c["account_residency_months"]) if c.get("rotation_due") and c.get("account_residency_months") else None,
        "release_approval_needed": bool(c.get("requires_approval")),
        "flags": [f for f in c.get("flags", []) if f in ("remote", "relocation", "stretch_grade", "in_other_pipelines")],
    }


def template(f: dict) -> str:
    skills = "; ".join(f["skills_met"][:3])
    s1 = f"{f['fit']} fit: meets {f['mandatory_met']} of {f['mandatory_total']} mandatory skills" + (f" ({skills})" if skills else "")
    if f["good_to_have_met"]:
        s1 += f", plus {', '.join(f['good_to_have_met'][:2])}"
    parts = [s1 + "."]
    if f["gaps"]:
        g = ", ".join(f"{x['skill']} ({x['has_level']}→{x['needs_level']})" if x["has_level"] else x["skill"] for x in f["gaps"][:3])
        days = sum(x["training_days"] or 0 for x in f["gaps"])
        parts.append(f"Gap: {g} — about {days} training days, ready by {f['ready_by']}"
                     + ("" if f["ready_in_time"] else ", after the needed-by date") + ".")
    pool = f["pool"]
    if pool == "available":
        avail = "Available now" + (f", unallocated for {f['bench_days']} days" if f["bench_days"] else "")
    elif pool == "rotation due":
        avail = f"Rotation due after {f['months_on_account']} months on the account" if f["months_on_account"] else "Rotation due"
    else:
        avail = f["availability"] or pool.capitalize()
    if f["release_approval_needed"]:
        avail += "; release needs approval"
    extras = {"remote": "would work remotely", "relocation": "would relocate", "stretch_grade": "one grade below the band",
              "in_other_pipelines": "also in another demand's pipeline"}
    flags = [extras[x] for x in f["flags"]]
    parts.append(avail + (f" ({', '.join(flags)})" if flags else "") + ".")
    return " ".join(parts)


def _numbers(s: str) -> set[str]:
    return {n.lstrip("0") or "0" for n in re.findall(r"\d+(?:\.\d+)?", s.replace(",", ""))} | \
           {n.split(".")[0].lstrip("0") or "0" for n in re.findall(r"\d+\.\d+", s)}


def numbers_ok(text: str, f) -> bool:
    """Every number in the generated text appears somewhere in the facts (no invented years, counts, levels or dates)."""
    blob = json.dumps(f, ensure_ascii=False, default=str)
    allowed = _numbers(blob) | {str(int(x)) for x in re.findall(r"\d+", blob)}
    return _numbers(text) <= allowed


def grounded(text: str, f: dict) -> bool:
    """Short AI text: numbers must come from the facts, and the length is capped."""
    return bool(text) and len(text) <= MAX_CHARS and numbers_ok(text, f)


def _sig(f: dict) -> str:
    return hashlib.sha1(json.dumps(f, sort_keys=True).encode()).hexdigest()[:16]


def _demand_brief(conn, demand_id: str) -> dict:
    d = one(conn, """SELECT d.demand_id, d.role_title, d.positions, d.needed_by, d.locations, d.work_mode, a.name AS account
                     FROM demands d LEFT JOIN accounts a ON a.account_id=d.account_id WHERE d.demand_id=?""", (demand_id,))
    return {k: v for k, v in d.items() if v is not None} if d else {}


def for_candidates(conn, demand_id: str, candidates: list[dict], use_ai: bool = True) -> dict[str, dict]:
    """{emp_id: {'text', 'source'}} for the given match results, using the cache where the facts haven't changed."""
    if not candidates:
        return {}
    fs = {c["emp_id"]: facts(c) for c in candidates}
    cached = {r["emp_id"]: r for r in rows(conn, f"""SELECT emp_id, sig, text, source FROM match_explanations
                                                    WHERE demand_id=? AND emp_id IN ({','.join('?' * len(fs))})""",
                                          [demand_id, *fs])}
    out, todo = {}, []
    for eid, f in fs.items():
        c = cached.get(eid)
        if c and c["sig"] == _sig(f) and (c["source"] == "gemini" or not use_ai or llm.mode()["mode"] != "gemini"):
            out[eid] = {"text": c["text"], "source": c["source"]}
        else:
            todo.append(eid)
    if not todo:
        return out
    ai, source = ({}, "template")
    if use_ai:
        prompt = json.dumps({"role": _demand_brief(conn, demand_id), "candidates": [fs[e] for e in todo]}, ensure_ascii=False)
        data, source = llm.generate_json(SYSTEM, prompt, _Out)
        if data:
            ai = {i["emp_id"]: i["text"].strip() for i in data.get("items", []) if isinstance(i, dict) and i.get("emp_id") in fs}
    for eid in todo:
        f = fs[eid]
        text = ai.get(eid)
        src = "gemini"
        if not text or not grounded(text, f):
            text, src = template(f), ("template (AI text failed the fact check)" if text else source if source != "gemini" else "template")
        conn.execute("""INSERT OR REPLACE INTO match_explanations (demand_id, emp_id, sig, text, source, created_on)
                        VALUES (?,?,?,?,?,?)""", (demand_id, eid, _sig(f), text, src, _now()))
        out[eid] = {"text": text, "source": src}
    conn.commit()
    return out


def for_demand(conn, demand_id: str, top: int = 10, use_ai: bool = True) -> dict:
    m = matching.list_matches(conn, demand_id)
    keep = [c for c in m["candidates"] if c.get("status") not in ("rejected", "release_rejected", "client_rejected")][:max(1, min(top, 25))]
    ex = for_candidates(conn, demand_id, keep, use_ai)
    srcs = {v["source"] for v in ex.values()}
    return {"demand_id": demand_id, "explanations": ex, "engine": llm.mode()["mode"],
            "source": "gemini" if srcs == {"gemini"} else "mixed" if "gemini" in srcs else "template"}
