from fastapi import APIRouter, Depends, Query

from .. import jobs
from ..deps import get_db, require_roles

router = APIRouter(prefix="/api/admin", tags=["admin"])
admins = require_roles("manager", "hr")


@router.get("/jobs")
def job_runs(limit: int = Query(20, ge=1, le=200), user=Depends(admins), conn=Depends(get_db)):
    return jobs.recent_runs(conn, limit)


@router.post("/semantic/build")
def semantic_build(user=Depends(admins), conn=Depends(get_db)):
    """Rebuild employee profile embeddings in the background (transformer: ~1-3 min the first time, then only changes)."""
    from ..services import semantic
    if semantic.backend() == "tfidf":
        return semantic.build(conn, "tfidf")
    semantic.start_background_build(conn.execute("PRAGMA database_list").fetchone()[2])
    return semantic.status(conn)


@router.post("/careers/build")
def careers_build(user=Depends(admins), conn=Depends(get_db)):
    """Retrain the career-path model now (~20 s) and refresh the bench upskilling snapshot with it."""
    from ..services import careers, upskilling
    if not careers.enabled():
        return careers.status(conn)
    out = careers.build(conn, force=True)
    upskilling.refresh_bench(conn)
    return out


@router.post("/jobs/nightly")
def run_now(user=Depends(admins), conn=Depends(get_db)):
    """Run the nightly maintenance now (takes ~15-20 s)."""
    return jobs.run_nightly(conn, triggered_by=user["user_id"])
