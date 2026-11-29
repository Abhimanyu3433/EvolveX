"""JD writer: a clean job description from the demand's fields.

  template  deterministic, always available
  gemini    rewrites the same facts into a polished JD; rejected (template used) if it drops a mandatory skill, mentions a
            number not in the facts, or runs too long
"""
from __future__ import annotations

import json
from datetime import date

from pydantic import BaseModel

from .chat import llm
from .jd_quality import LEVEL_WORD, _draft, _ref

DUTIES = {
    "DATA_ENG": ["Design, build and run batch and streaming data pipelines", "Model data for analytics and keep it reliable, tested and documented",
                 "Tune jobs for cost and performance and support releases"],
    "DATA_SCI": ["Build, evaluate and deploy machine learning models", "Turn business questions into analyses and experiments",
                 "Monitor models in production and explain results to stakeholders"],
    "GENAI": ["Build LLM-based assistants and retrieval (RAG) solutions", "Evaluate prompts, models and guardrails for quality and safety",
              "Integrate generative AI features into client applications"],
    "BI": ["Build dashboards and reports that answer business questions", "Model data and define reliable metrics",
           "Work with business users to refine requirements"],
    "JAVA_FS": ["Build and maintain backend services and APIs", "Write tested, reviewable code and take part in design discussions",
                "Support releases and production issues"],
    "DOTNET": ["Build and maintain .NET services and applications", "Write tested, reviewable code and take part in design discussions",
               "Support releases and production issues"],
    "FRONTEND": ["Build responsive, accessible web interfaces", "Integrate front-end features with APIs", "Keep UI code tested and maintainable"],
    "MOBILE": ["Build and release mobile app features", "Integrate apps with backend APIs", "Keep apps stable, fast and well tested"],
    "DEVOPS": ["Automate infrastructure, build and deployment pipelines", "Run and monitor cloud environments reliably",
               "Improve security, cost and recovery practices"],
    "QA": ["Plan and run functional and regression testing", "Build and maintain automated test suites",
           "Report defects clearly and work with developers to resolve them"],
    "APP_SUPPORT": ["Resolve incidents and service requests within SLA", "Find root causes and prevent repeat issues",
                    "Keep runbooks and monitoring up to date"],
    "SECURITY": ["Assess and reduce security risks across applications and infrastructure", "Run vulnerability and access reviews",
                 "Respond to and document security incidents"],
    "SAP": ["Configure and support SAP modules for business processes", "Gather requirements and design solutions with business teams",
            "Test, document and support releases"],
    "SALESFORCE": ["Build and configure Salesforce features", "Integrate Salesforce with other systems", "Test and deploy changes safely"],
    "SERVICENOW": ["Configure and extend ServiceNow modules", "Automate IT workflows", "Support upgrades and releases"],
    "BA": ["Gather and document business requirements", "Write user stories and acceptance criteria", "Work with delivery teams through testing and release"],
    "PM": ["Plan and track delivery against scope, schedule and budget", "Manage risks, dependencies and stakeholders",
           "Report status clearly to the client and leadership"],
    "MAINFRAME": ["Develop and maintain mainframe programs and batch jobs", "Analyse and fix production issues", "Support modernisation work"],
    "INS_PLATFORMS": ["Configure and extend insurance platform modules", "Integrate the platform with surrounding systems",
                      "Support testing and releases"],
}
GENERIC = ["Deliver the work described below with the client team", "Write clear, tested, maintainable work", "Support releases and issues"]


def facts(conn, payload: dict) -> dict:
    d = _draft(conn, payload)
    R = _ref(conn)
    ibu = None
    if d.get("ibu_id"):
        from ..db import one
        r = one(conn, "SELECT name FROM ibus WHERE ibu_id=?", (d["ibu_id"],))
        ibu = r["name"] if r else None
    nb = None
    if d.get("needed_by"):
        try:
            x = date.fromisoformat(str(d["needed_by"])[:10])
            nb = f"{x.day} {x.strftime('%b %Y')}"
        except ValueError:
            nb = None
    return {
        "role_title": d["role_title"] or "Role", "positions": int(d.get("positions") or 1),
        "role_family": R.family_name.get(d["role_family"]) if d["role_family"] else None, "family_key": d["role_family"],
        "grade": f"{d['grade_min']}–{d['grade_max']}" if d.get("grade_min") and d.get("grade_max") and d["grade_min"] != d["grade_max"]
        else d.get("grade_min"),
        "experience": (f"{d['exp_min']:g}–{d['exp_max']:g} years" if d.get("exp_min") is not None and d.get("exp_max") is not None
                       else f"{d['exp_min']:g}+ years" if d.get("exp_min") is not None else None),
        "account": d.get("account_name"), "industry": ibu, "project": d.get("project_name"), "project_type": d.get("project_type"),
        "locations": d.get("locations") or [], "work_mode": d.get("work_mode"), "remote_allowed": d.get("remote_allowed"),
        "shift": d.get("shift"), "start_by": nb, "duration_months": d.get("duration_months"),
        "client_interview": d.get("client_interview"),
        "must_have": [{"skill": m["name"], "level": LEVEL_WORD.get(m["min_proficiency"] or 3)} for m in d["mandatory"]],
        "good_to_have": [n["name"] for n in d["nice"]],
    }


def template(f: dict) -> str:
    t = f"{f['role_title']}" + (f" — {f['positions']} positions" if f["positions"] > 1 else "")
    lines = [t, ""]
    about = []
    if f["project"] or f["account"]:
        kind = f["project_type"] if f["project_type"] and f["project_type"].lower() not in (f["project"] or "").lower() else None
        about.append(f"You'll join the {f['project'] or 'client'} team" + (f" for {f['account']}" if f["account"] else "")
                     + (f" ({f['industry']})" if f["industry"] else "") + (f", a {kind.lower()} engagement" if kind else "") + ".")
    elif f["industry"]:
        about.append(f"You'll work with our {f['industry']} clients.")
    if about:
        lines += ["About the role", *about, ""]
    lines.append("What you'll do")
    lines += [f"- {x}" for x in DUTIES.get(f["family_key"], GENERIC)]
    if f["must_have"]:
        lines += ["", "Must have"] + [f"- {m['skill']} ({m['level']} level)" for m in f["must_have"]]
    if f["good_to_have"]:
        lines += ["", "Good to have", "- " + ", ".join(f["good_to_have"])]
    det = []
    if f["experience"] or f["grade"]:
        det.append("Experience: " + " · ".join(x for x in (f["experience"], f"grade {f['grade']}" if f["grade"] else None) if x))
    if f["locations"] or f["remote_allowed"]:
        det.append("Location: " + (", ".join(f["locations"]) or "Remote") + (f" ({f['work_mode']}" if f["work_mode"] else " (")
                   + (", remote possible" if f["remote_allowed"] and f["work_mode"] != "Remote" else "") + ")")
    if f["shift"]:
        det.append(f"Shift: {f['shift']}")
    timing = []
    if f["start_by"]:
        timing.append(f"start by {f['start_by']}")
    if f["duration_months"]:
        timing.append(f"{f['duration_months']} months")
    if timing:
        det.append("Timing: " + ", ".join(timing))
    if f["client_interview"] is not None:
        det.append("Client interview: " + ("yes" if f["client_interview"] else "no"))
    if det:
        lines += ["", "Details"] + [f"- {x}" for x in det]
    return "\n".join(lines).replace(" ()", "").strip()


class _JD(BaseModel):
    text: str


SYSTEM = """You write internal job descriptions for an IT services company's staffing requests.
Write a clear, plain-English JD (max 230 words) with these sections, each heading on its own line:
the role title line, "About the role", "What you'll do" (3-5 bullets starting with "- "), "Must have" (one bullet per
mandatory skill with its level), "Good to have", "Details" (experience/grade, location and work mode, shift, timing,
client interview). Use ONLY the facts given — never invent company names, numbers, benefits, tools or requirements.
Keep every mandatory skill. No marketing language. Return JSON {"text": "..."}."""


def draft(conn, payload: dict, use_ai: bool = True) -> dict:
    from .explain import numbers_ok
    f = facts(conn, payload)
    base = template(f)
    if not use_ai or not f["must_have"]:
        return {"text": base, "source": "template", "facts": f}
    data, source = llm.generate_json(SYSTEM, json.dumps({k: v for k, v in f.items() if k != "family_key"} | {"duties": DUTIES.get(
        f["family_key"], GENERIC)}, ensure_ascii=False), _JD)
    text = (data or {}).get("text", "").strip() if isinstance(data, dict) else ""
    if text:
        missing = [m["skill"] for m in f["must_have"] if m["skill"].lower() not in text.lower()]
        if not missing and len(text) <= 2500 and numbers_ok(text, {"f": f, "x": base}):
            return {"text": text, "source": "gemini", "facts": f}
        source = "template (AI draft failed the fact check)"
    return {"text": base, "source": source, "facts": f}
