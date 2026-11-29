"""Weekly digests."""
from fastapi import APIRouter, Depends

from ..deps import current_user, get_db, require_roles
from ..services import digests

router = APIRouter(prefix="/api", tags=["digests"])


@router.get("/digests/me")
def mine(period: str | None = None, user=Depends(current_user), conn=Depends(get_db)):
    return digests.for_user(conn, user["user_id"], period)


@router.post("/digests/me/{digest_id}/read")
def read(digest_id: int, user=Depends(current_user), conn=Depends(get_db)):
    return digests.mark_read(conn, user["user_id"], digest_id)


@router.post("/admin/digests/run")
def run_now(user=Depends(require_roles("manager", "hr")), conn=Depends(get_db)):
    """Build this week's digests now and email the people who linked an address."""
    return digests.generate(conn)
