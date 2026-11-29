"""Shareable shortlists. GET /api/share/{token} is public (the token is the key); everything else needs a sign-in."""
from fastapi import APIRouter, Depends

from ..deps import get_db, privileged
from ..schemas import ShareIn
from ..services import sharing

router = APIRouter(prefix="/api", tags=["share"])


@router.post("/demands/{demand_id}/share")
def create(demand_id: str, body: ShareIn, user=Depends(privileged), conn=Depends(get_db)):
    return sharing.create(conn, user, demand_id, body.emp_ids, body.note, body.notes, body.days)


@router.get("/demands/{demand_id}/shares")
def list_links(demand_id: str, user=Depends(privileged), conn=Depends(get_db)):
    return sharing.list_for_demand(conn, demand_id)


@router.delete("/share/{token}")
def revoke(token: str, user=Depends(privileged), conn=Depends(get_db)):
    return sharing.revoke(conn, user, token)


@router.get("/share/{token}")
def public(token: str, conn=Depends(get_db)):
    return sharing.get_public(conn, token)
