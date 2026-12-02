"""Where email comes from and goes to.

test  built-in test mailbox: incoming mail is submitted from the app's Email intake page, replies are kept in the
      database (mail_messages) and shown there. Nothing leaves the laptop.
imap  a real mailbox: IMAP for reading (unread mail in INBOX, marked read after processing), SMTP for sending.
      Works with Gmail / Outlook / Zoho etc. using an app password.
off   email intake disabled.
"""
from __future__ import annotations

import imaplib
import smtplib
import ssl
from email.message import EmailMessage

from ... import config


class MailConfigError(Exception):
    pass


class TestTransport:
    name = "test"

    def fetch(self, limit: int = 25) -> list[bytes]:
        return []                                  # test mail is handed straight to intake.handle()

    def send(self, msg: EmailMessage) -> str:
        return "delivered to the test mailbox"


class ImapSmtpTransport:
    name = "imap"

    def __init__(self):
        missing = [k for k, v in (("EVOLVEX_MAIL_IMAP_HOST", config.MAIL_IMAP_HOST), ("EVOLVEX_MAIL_SMTP_HOST", config.MAIL_SMTP_HOST),
                                  ("EVOLVEX_MAIL_PASSWORD", config.MAIL_PASSWORD)) if not v]
        if missing:
            raise MailConfigError("Set " + ", ".join(missing) + " in backend/.env to use a real mailbox")

    def fetch(self, limit: int = 25) -> list[bytes]:
        out = []
        box = imaplib.IMAP4_SSL(config.MAIL_IMAP_HOST, config.MAIL_IMAP_PORT, ssl_context=ssl.create_default_context(), timeout=30)
        try:
            box.login(config.MAIL_USERNAME, config.MAIL_PASSWORD)
            box.select("INBOX")
            typ, data = box.search(None, "UNSEEN")
            ids = (data[0] or b"").split()[:limit] if typ == "OK" else []
            for i in ids:
                typ, parts = box.fetch(i, "(RFC822)")      # fetching RFC822 marks the message \\Seen
                if typ == "OK" and parts and isinstance(parts[0], tuple):
                    out.append(parts[0][1])
                    box.store(i, "+FLAGS", "\\Seen")
        finally:
            try:
                box.logout()
            except Exception:
                pass
        return out

    def send(self, msg: EmailMessage) -> str:
        ctx = ssl.create_default_context()
        if config.MAIL_SMTP_SECURITY == "starttls":
            with smtplib.SMTP(config.MAIL_SMTP_HOST, config.MAIL_SMTP_PORT, timeout=30) as s:
                s.starttls(context=ctx)
                s.login(config.MAIL_USERNAME, config.MAIL_PASSWORD)
                s.send_message(msg)
        else:
            with smtplib.SMTP_SSL(config.MAIL_SMTP_HOST, config.MAIL_SMTP_PORT, context=ctx, timeout=30) as s:
                s.login(config.MAIL_USERNAME, config.MAIL_PASSWORD)
                s.send_message(msg)
        return "sent"


_override = None


def use(transport):
    """Tests: swap in a fake transport (None restores the configured one)."""
    global _override
    _override = transport


def get():
    if _override is not None:
        return _override
    if config.MAIL_MODE == "imap":
        return ImapSmtpTransport()
    if config.MAIL_MODE == "off":
        return None
    return TestTransport()
