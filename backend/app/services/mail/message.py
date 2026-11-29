"""Read incoming email (RFC 822 bytes) and build outgoing email. Standard library only."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formataddr, getaddresses, make_msgid, parseaddr

REPLY_MARKER = "##- Please type your reply above this line -##"
TAG_RE = re.compile(r"\[Coforce (CH[0-9a-f]{12})\]")
PREFIX_RE = re.compile(r"^\s*((re|fw|fwd|aw|sv|antw)\s*(\[\d+\])?\s*:\s*)+", re.I)

WROTE_RE = re.compile(r"^On\b.{0,300}\bwrote:$", re.I)                          # Gmail / Apple Mail
CUT_RE = re.compile(r"^(-{2,}\s*(Original|Forwarded) Message\s*-{2,}|_{10,})", re.I)   # Outlook, forwards
SIGNATURE_RE = re.compile(r"^(--|—|__)\s*$")


@dataclass
class Attachment:
    filename: str
    content_type: str
    data: bytes


@dataclass
class Incoming:
    sender: str
    sender_name: str
    to: list[str]
    subject: str
    message_id: str
    in_reply_to: str
    references: list[str]
    text: str                       # full plain text (HTML converted if needed)
    new_text: str                   # only what the sender wrote this time (quoted history and signature removed)
    attachments: list[Attachment] = field(default_factory=list)
    auto: bool = False              # auto-reply, bounce or bulk mail — never answer these
    auth_results: str = ""
    forwarded: bool = False


def html_to_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style|head).*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>|</h\d>", "\n", h)
    h = re.sub(r"(?i)<li[^>]*>", "- ", h)
    h = re.sub(r"(?i)<blockquote", "\n" + REPLY_MARKER + "\n<blockquote", h, count=1)   # Gmail/Outlook HTML quotes
    h = re.sub(r"<[^>]+>", "", h)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(h)).strip()


def strip_quoted(text: str) -> str:
    """Keep only the new part of a reply: cut at our marker or the client's quote header, skip '>' lines, drop the signature."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    out = []
    for i, line in enumerate(lines):
        s = line.strip()
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if REPLY_MARKER in s or CUT_RE.match(s) or WROTE_RE.match(s) or (s.lower().startswith("on ") and WROTE_RE.match(f"{s} {nxt}")):
            break
        if re.match(r"^From:\s", s, re.I) and any(re.match(r"^\s*(Sent|Date):", l, re.I) for l in lines[i + 1:i + 4]):
            break
        if s.startswith(">"):
            continue
        if SIGNATURE_RE.match(s):
            break
        out.append(line)
    return "\n".join(out).strip()


def clean_subject(subject: str) -> str:
    s = TAG_RE.sub("", subject or "")
    return re.sub(r"\s+", " ", PREFIX_RE.sub("", s)).strip()


def _is_auto(msg) -> bool:
    if (msg.get("Auto-Submitted") or "no").strip().lower() != "no":
        return True
    if (msg.get("Precedence") or "").strip().lower() in ("bulk", "junk", "list", "auto_reply"):
        return True
    if msg.get("X-Autoreply") or msg.get("X-Autorespond") or msg.get("List-Id"):
        return True
    sender = parseaddr(msg.get("From") or "")[1].lower()
    local = sender.split("@")[0]
    return local in ("mailer-daemon", "postmaster", "no-reply", "noreply", "donotreply", "do-not-reply")


def parse(raw: bytes) -> Incoming:
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    name, sender = parseaddr(msg.get("Reply-To") or msg.get("From") or "")
    if not sender:
        name, sender = parseaddr(msg.get("From") or "")
    body = msg.get_body(preferencelist=("plain", "html"))
    text = ""
    if body is not None:
        try:
            content = body.get_content()
        except (LookupError, UnicodeError):
            content = body.get_payload(decode=True).decode("utf-8", errors="replace")
        text = html_to_text(content) if body.get_content_type() == "text/html" else content
    atts = []
    for part in msg.iter_attachments():
        fn = part.get_filename() or "attachment"
        try:
            data = part.get_payload(decode=True) or b""
        except Exception:
            data = b""
        atts.append(Attachment(fn, part.get_content_type(), data))
    subject = str(msg.get("Subject") or "")
    refs = re.findall(r"<[^>]+>", str(msg.get("References") or ""))
    return Incoming(
        sender=sender.strip().lower(), sender_name=name.strip(),
        to=[a.lower() for _, a in getaddresses([str(msg.get("To") or ""), str(msg.get("Cc") or "")]) if a],
        subject=subject, message_id=str(msg.get("Message-ID") or "").strip(),
        in_reply_to=str(msg.get("In-Reply-To") or "").strip(), references=refs,
        text=(text or "").strip(), new_text=strip_quoted(text),
        attachments=atts, auto=_is_auto(msg), auth_results=str(msg.get("Authentication-Results") or ""),
        forwarded=bool(re.match(r"^\s*(fw|fwd)\s*:", subject, re.I)),
    )


def auth_passed(inc: Incoming) -> bool:
    a = inc.auth_results.lower()
    return "dkim=pass" in a or "spf=pass" in a or "dmarc=pass" in a


def build(sender: str, to: str, subject: str, text: str, html_body: str | None = None, in_reply_to: str | None = None,
          references: list[str] | None = None, sender_name: str = "Coforce Talent") -> EmailMessage:
    m = EmailMessage()
    m["From"] = formataddr((sender_name, sender))
    m["To"] = to
    m["Subject"] = subject
    m["Message-ID"] = make_msgid(domain=sender.split("@")[-1] or "coforce.local")
    m["Auto-Submitted"] = "auto-replied" if in_reply_to else "auto-generated"     # stops other robots replying to us
    m["X-Auto-Response-Suppress"] = "All"
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
        m["References"] = " ".join([*(references or []), in_reply_to])
    m.set_content(text)
    if html_body:
        m.add_alternative(html_body, subtype="html")
    return m


def build_incoming(sender: str, sender_name: str, to: str, subject: str, text: str, in_reply_to: str | None = None,
                   references: list[str] | None = None, attachment: tuple[str, bytes] | None = None) -> bytes:
    """Used by the built-in test mailbox to create a realistic email from a form."""
    m = EmailMessage()
    m["From"] = formataddr((sender_name, sender))
    m["To"] = to
    m["Subject"] = subject
    m["Message-ID"] = make_msgid(domain=sender.split("@")[-1] or "example.com")
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
        m["References"] = " ".join([*(references or []), in_reply_to])
    m.set_content(text or "")
    if attachment:
        fn, data = attachment
        maintype, subtype = ("application", "pdf") if fn.lower().endswith(".pdf") else \
            ("application", "vnd.openxmlformats-officedocument.wordprocessingml.document") if fn.lower().endswith(".docx") \
            else ("application", "octet-stream")
        m.add_attachment(data, maintype=maintype, subtype=subtype, filename=fn)
    return bytes(m)
