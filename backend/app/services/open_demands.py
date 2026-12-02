"""An employee's view of open demands: am I eligible, if not why, and what is the gap.

Uses the same matching engine as the manager's ranked list (same hard filters, same score, same training-gap
calculation), applied to one person against every open demand, whatever their status (bench, training or allocated).
"""
from __future__ import annotations

from .. import config
from ..db import one, rows
from . import matching as m
from .errors import NotFound

PIPELINE_LABEL = {"shortlisted": "Shortlisted", "nominated": "Nominated", "release_requested": "Release requested",
                  "release_approved": "Release approved", "selected": "Selected", "rejected": "Not taken forward",
                  "release_rejected": "Release not approved", "client_rejected": "Not selected by client"}


def _join(xs: list[str]) -> str:
    xs = [x for x in xs if x]
    return ", ".join(xs[:-1]) + " or " + xs[-1] if len(xs) > 1 else (xs[0] if xs else "")


def _reason(code: str, cand: dict, spec: dict, d: dict, family: dict, coverage: float, met: int, total: int) -> str:
    if code == "grade":
        return (f"This role is for grades {spec['grade_min']}–{spec['grade_max']} (one grade below is allowed as a stretch); "
                f"you are {cand['grade']}.")
    if code == "already_on_project":
        return "You are already working on this project."
    if code == "cool_off":
        until = dict(x.split(":") for x in (cand["cool_off_accounts"] or "").split(";") if x).get(spec["account_id"])
        return f"You recently left {d['account_name'] or 'this account'}, so a cool-off period applies" + (f" until {until}." if until else ".")
    if code == "location":
        locs = _join([l for l in spec["locations"] if l]) or "the client location"
        return (f"The role is based in {locs} ({d['work_mode'] or 'on-site'}) and remote work isn't allowed; you are based in "
                f"{cand['base_location']} and not marked as open to relocate.")
    if code == "skills":
        return (f"You meet {met} of {total} mandatory skills (about {round(coverage * 100)}% coverage). "
                f"At least {round(m.MIN_MANDATORY_COVERAGE * 100)}% is needed to be considered.")
    if code == "different_role":
        return (f"The role is for {family.get(spec['role_family'], spec['role_family'])}; yours is {cand['role_family_name']}. "
                "People from an unrelated role family are only considered when they meet every mandatory skill.")
    return "Not eligible for this demand."


def for_employee(conn, emp_id: str) -> dict:
    emp = one(conn, "SELECT emp_id, function, status FROM employees WHERE emp_id=?", (emp_id,))
    if not emp:
        raise NotFound("Employee not found")
    today = config.as_of()
    if emp["function"] != "Delivery":
        return {"applicable": False, "message": "Open demands are matched to delivery roles only.", "items": [], "counts": {}}
    pool = m.load_pool(conn, {"needed_by": today.isoformat()}, emp_ids=[emp_id])
    if not pool:
        return {"applicable": False, "message": "Your profile isn't set up for matching yet.", "items": [], "counts": {}}
    cand = pool[0]
    ref = m.get_reference(conn)
    family = {r["role_family"]: r["role_family_name"] for r in rows(conn, "SELECT DISTINCT role_family, role_family_name FROM employees")}
    pipeline = {r["demand_id"]: r["status"] for r in rows(conn, "SELECT demand_id, status FROM matches WHERE emp_id=? AND status != 'suggested'", (emp_id,))}
    demands = rows(conn, """SELECT d.demand_id, d.role_title, d.grade_band, d.positions, d.needed_by, d.priority, d.ibu_id,
                                   d.work_mode, d.exp_min, d.exp_max, d.created_on, i.name ibu_name, a.name account_name,
                                   pr.name project_name
                            FROM demands d LEFT JOIN accounts a ON a.account_id=d.account_id
                            LEFT JOIN projects pr ON pr.project_id=d.project_id LEFT JOIN ibus i ON i.ibu_id=d.ibu_id
                            WHERE d.status='Open'""")
    items = []
    for d in demands:
        try:
            spec = m.load_spec(conn, d["demand_id"])
        except NotFound:
            continue
        if not spec["mandatory"]:
            continue
        cand["other_active"] = 0
        res, why = m.score_candidate(cand, spec, ref, today)
        coverage, mand = m._coverage(cand, spec["mandatory"], ref, today)
        _, nice = m._coverage(cand, spec["nice"], ref, today)
        avail, _pool, avail_label = m._availability(cand, spec, today)
        gaps, train_days, ready_by = m.gap_plan(mand, ref, avail)
        met, total = sum(1 for g in mand if g["met"]), len(mand)
        notes = []
        exp = cand["total_exp_years"]
        if spec["exp_min"] is not None and spec["exp_max"] is not None and not spec["exp_min"] <= exp <= spec["exp_max"]:
            notes.append(f"Asks for {spec['exp_min']:g}–{spec['exp_max']:g} years of experience; you have {exp:g}.")
        if res and res["requires_approval"]:
            notes.append("You are allocated to a project, so your project manager has to approve your release.")
        if gaps and ready_by > m._d(spec["needed_by"]):
            notes.append(f"Closing the gap takes about {train_days} training days, which runs past the need-by date.")
        if res and "stretch_grade" in res["flags"]:
            notes.append("This would be a stretch role: one grade above yours.")
        if res is None:
            verdict = "not_eligible"
        elif met == total:
            verdict = "ready"
        else:
            verdict = "trainable"
        items.append({
            **d, "locations": [l for l in spec["locations"] if l],
            "role_family_name": family.get(spec["role_family"], spec["role_family"]),
            "verdict": verdict, "eligible": res is not None,
            "score": res["score"] if res else None, "fit_label": res["fit_label"] if res else None,
            "reason": None if res else _reason(why, cand, spec, d, family, coverage, met, total),
            "reason_code": why, "notes": notes,
            "mandatory_met": met, "mandatory_total": total, "coverage": round(coverage * 100),
            "skills": mand, "nice": nice, "gaps": gaps, "training_days": train_days,
            "available_from": avail.isoformat(), "availability_label": avail_label,
            "ready_by": ready_by.isoformat(), "ready_in_time": ready_by <= m._d(spec["needed_by"]),
            "pipeline_status": pipeline.get(d["demand_id"]),
            "pipeline_label": PIPELINE_LABEL.get(pipeline.get(d["demand_id"])),
        })
    order = {"ready": 0, "trainable": 1, "not_eligible": 2}
    items.sort(key=lambda x: (order[x["verdict"]], -(x["score"] or 0), -x["coverage"], x["needed_by"]))
    return {"applicable": True, "as_of": today.isoformat(), "status": cand["status"], "items": items,
            "counts": {k: sum(1 for i in items if i["verdict"] == k) for k in order} | {"total": len(items)}}
