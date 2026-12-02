"""Shareable shortlists: a frozen, read-only snapshot of a demand's candidates behind an unguessable link.

The snapshot is taken when the link is made, so what HR reviewed is exactly what the recipient sees (re-running matching
later doesn't change it). Links expire (EVOLVEX_SHARE_DAYS, default 14) and can be revoked. The public page shows work
details only — no email addresses, phone numbers or other personal data.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone

from .. import config
from ..db import one, rows
from . import demands, explain, matching
from .errors import BadRequest, Forbidden, NotFound

DROPPED = {"rejected", "release_rejected", "client_rejected"}
DEFAULT_SIZE = 10
MAX_SIZE = 50


def _now() -> datetime:
    return datetime.now(timezone.utc)


def url(token: str) -> str:
    return f"{config.PUBLIC_URL}/share/{token}"


def _candidate(c: dict, note: str | None, why: dict | None = None) -> dict:
    return {
        "rank": c["rank"], "emp_id": c["emp_id"], "name": c["name"], "designation": c["designation"], "grade": c["grade"],
        "role_family": c.get("role_family_name"), "experience_years": c.get("total_exp_years"),
        "location": c.get("base_location"), "pool": c["pool"], "availability": c.get("availability_label"),
        "available_from": c.get("availability_date"), "score": c["score"], "fit": c["fit_label"],
        "mandatory_met": c["mandatory_met"], "mandatory_total": c["mandatory_total"],
        "skills": [{"name": m["name"], "level": m["actual"], "verified": m["verified"]} for m in c.get("matched", []) if m.get("met")],
        "gaps": [{"name": g["name"], "kind": g.get("kind"), "training_days": g.get("training_days")} for g in c.get("gaps", [])],
        "ready_by": c.get("ready_by"), "release_approval_needed": bool(c.get("requires_approval")),
        "pipeline_status": c.get("status"), "note": (note or "").strip()[:300] or None,
        "why": (why or {}).get("text"), "why_source": (why or {}).get("source"),
    }


def create(conn, user: dict, demand_id: str, emp_ids: list[str] | None = None, note: str | None = None,
           notes: dict | None = None, days: int | None = None, source: str = "app") -> dict:
    d = demands.get(conn, demand_id)
    cands = matching.list_matches(conn, demand_id)["candidates"]
    if emp_ids:
        by_id = {c["emp_id"]: c for c in cands}
        unknown = [e for e in emp_ids if e not in by_id]
        if unknown:
            raise BadRequest(f"Not on this demand's match list: {', '.join(unknown[:5])}")
        picked = [by_id[e] for e in dict.fromkeys(emp_ids)]
    else:
        picked = [c for c in cands if c.get("status") not in DROPPED][:DEFAULT_SIZE]
    if not picked:
        raise BadRequest("There are no candidates to share for this demand yet")
    if len(picked) > MAX_SIZE:
        raise BadRequest(f"Share at most {MAX_SIZE} candidates")
    days = int(days or config.SHARE_DAYS)
    if not 1 <= days <= 90:
        raise BadRequest("Links can last between 1 and 90 days")
    whys = explain.for_candidates(conn, demand_id, picked)
    me = one(conn, "SELECT first_name || ' ' || last_name AS name, designation FROM employees WHERE emp_id=?", (user["user_id"],))
    snapshot = {
        "demand": {k: d.get(k) for k in ("demand_id", "role_title", "positions", "grade_min", "grade_max", "exp_min", "exp_max",
                                          "account_name", "project_name", "ibu_name", "locations", "work_mode", "remote_allowed",
                                          "needed_by", "duration_months", "shift", "client_interview", "priority", "status")}
                  | {"mandatory": [f"{s['name']} ({s['min_proficiency']}+)" for s in d["skills"] if s["mandatory"]],
                     "nice": [s["name"] for s in d["skills"] if not s["mandatory"]]},
        "stats": {k: (d.get("match_stats") or {}).get(k) for k in ("eligible", "fully_matching", "fully_matching_in_time",
                                                                    "ready_in_time_with_training")},
        "candidates": [_candidate(c, (notes or {}).get(c["emp_id"]), whys.get(c["emp_id"])) for c in picked],
        "shared_by": {"name": me["name"] if me else user["user_id"], "designation": me["designation"] if me else None,
                      "role": user["app_role"]},
        "note": (note or "").strip()[:1000] or None,
        "as_of": config.as_of().isoformat(),
    }
    token = secrets.token_urlsafe(18)
    now = _now()
    conn.execute("""INSERT INTO share_links (token, demand_id, created_by, created_on, expires_on, hr_reviewed, note, snapshot, source)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 (token, demand_id, user["user_id"], now.isoformat(timespec="seconds"),
                  (now + timedelta(days=days)).isoformat(timespec="seconds"), int(user["app_role"] == "hr"),
                  snapshot["note"], json.dumps(snapshot), source))
    conn.commit()
    return _summary(one(conn, "SELECT * FROM share_links WHERE token=?", (token,)))


def _summary(r: dict) -> dict:
    snap = json.loads(r["snapshot"])
    return {"token": r["token"], "url": url(r["token"]), "demand_id": r["demand_id"], "created_by": r["created_by"],
            "created_by_name": snap["shared_by"]["name"], "created_on": r["created_on"], "expires_on": r["expires_on"],
            "revoked": bool(r["revoked"]), "expired": r["expires_on"] < _now().isoformat(timespec="seconds"),
            "hr_reviewed": bool(r["hr_reviewed"]), "note": r["note"], "candidates": len(snap["candidates"]),
            "views": r["views"], "last_viewed": r["last_viewed"], "source": r["source"]}


def list_for_demand(conn, demand_id: str) -> list[dict]:
    return [_summary(r) for r in rows(conn, "SELECT * FROM share_links WHERE demand_id=? ORDER BY created_on DESC", (demand_id,))]


def revoke(conn, user: dict, token: str) -> dict:
    r = one(conn, "SELECT * FROM share_links WHERE token=?", (token,))
    if not r:
        raise NotFound("Link not found")
    if r["created_by"] != user["user_id"] and user["app_role"] != "hr":
        raise Forbidden("Only the person who shared it, or HR, can revoke this link")
    conn.execute("UPDATE share_links SET revoked=1 WHERE token=?", (token,))
    conn.commit()
    return _summary(one(conn, "SELECT * FROM share_links WHERE token=?", (token,)))


def get_public(conn, token: str) -> dict:
    """What anyone holding the link sees. Same 'not found' for unknown and revoked links."""
    r = one(conn, "SELECT * FROM share_links WHERE token=?", (token,)) if token and len(token) <= 64 else None
    if not r or r["revoked"]:
        raise NotFound("This shortlist link isn't valid. Ask the sender for a new one.")
    if r["expires_on"] < _now().isoformat(timespec="seconds"):
        raise NotFound("This shortlist link has expired. Ask the sender for a new one.")
    conn.execute("UPDATE share_links SET views = views + 1, last_viewed=? WHERE token=?",
                 (_now().isoformat(timespec="seconds"), token))
    conn.commit()
    snap = json.loads(r["snapshot"])
    return snap | {"created_on": r["created_on"], "expires_on": r["expires_on"], "hr_reviewed": bool(r["hr_reviewed"]),
                   "app_url": f"{config.PUBLIC_URL}/demands/{r['demand_id']}"}
