"""Email intake: status, test mailbox, message log, linked addresses."""
import asyncio

from fastapi import APIRouter, Depends, Query

from ..deps import current_user, get_db, privileged, require_roles
from ..schemas import AliasIn, TestMailIn
from ..services.mail import intake

router = APIRouter(prefix="/api/mail", tags=["email intake"])
admins = require_roles("manager", "hr")


@router.get("/status")
def status(user=Depends(current_user)):
    return intake.status()


@router.post("/poll")
async def poll(user=Depends(admins)):
    """Check the real mailbox now (also runs every EVOLVEX_MAIL_POLL_SECONDS)."""
    return await asyncio.to_thread(intake.poll_once)


@router.post("/test/send")
def send_test(body: TestMailIn, user=Depends(privileged), conn=Depends(get_db)):
    """Test mailbox: send an email from yourself to the demand inbox and get the automatic reply back."""
    return intake.send_test(conn, user, body.subject, body.body, body.reply_to, body.attachment_name, body.attachment_base64)


@router.get("/messages")
def messages(limit: int = Query(100, ge=1, le=500), session_id: str | None = None, user=Depends(privileged), conn=Depends(get_db)):
    return intake.list_messages(conn, user, limit, session_id)


@router.get("/messages/{mid}")
def message(mid: int, user=Depends(privileged), conn=Depends(get_db)):
    return intake.get_message(conn, user, mid)


@router.get("/aliases")
def aliases(user=Depends(current_user), conn=Depends(get_db)):
    return intake.list_aliases(conn, user)


@router.post("/aliases")
def add_alias(body: AliasIn, user=Depends(current_user), conn=Depends(get_db)):
    return intake.add_alias(conn, user, body.address, body.user)


@router.delete("/aliases/{address}")
def remove_alias(address: str, user=Depends(current_user), conn=Depends(get_db)):
    intake.remove_alias(conn, user, address)
    return {"ok": True}
