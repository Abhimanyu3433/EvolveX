"""Email bodies (plain text + HTML) for intake replies, shortlists, notices and weekly digests."""
from __future__ import annotations

import html
import re

from ... import config
from ..chat import slots
from .message import REPLY_MARKER

# fill-in template: label the parser understands, hint shown above the blank line
TEMPLATE = {
    "role_title": ("Role", "e.g. Senior Data Engineer"),
    "positions": ("Positions", "number of people, e.g. 3"),
    "mandatory": ("Mandatory skills", "comma separated, optional level 1–5, e.g. PySpark 4, SQL, Databricks"),
    "skill_level": ("Mandatory skills", "add a level 1–5 to each, e.g. PySpark 4, SQL 3"),
    "nice": ("Good to have", "e.g. Airflow, Snowflake — or none"),
    "experience": ("Experience", "e.g. 4-8 years"),
    "engagement": ("Client", "client / account name — or none"),
    "project": ("Project", "project name — or none"),
    "locations": ("Location", "city or cities, e.g. Pune, Hyderabad — add 'remote OK' if it is"),
    "work_mode": ("Work mode", "Hybrid / Work from Office / Remote"),
    "needed_by": ("Needed by", "start date, e.g. 15 Jan 2027"),
    "duration_months": ("Duration", "e.g. 12 months"),
    "shift": ("Shift", "General (IST) / UK Overlap / US Overlap / 24x7 Rotational"),
    "client_interview": ("Client interview", "yes / no"),
    "priority": ("Priority", "High / Medium / Low"),
    "overprovision_factor": ("Over-provisioning", "candidates per position to shortlist/train, e.g. 1.5"),
}
DEFAULTS = {
    "skill_level": "level 3 (working) on each mandatory skill", "nice": "no good-to-have skills",
    "experience": "2–6 years", "project": "no specific project", "work_mode": "Hybrid",
    "duration_months": "12 months", "shift": "General (IST)", "client_interview": "no client interview",
    "priority": "Medium", "overprovision_factor": "×1.0 (no over-provisioning)",
}
FIELD_NAMES = {"role_title": "the role", "positions": "how many people", "mandatory": "the mandatory skills",
               "engagement": "the client (or 'none')", "locations": "the location", "needed_by": "the start date"}
POOL = {"bench": "On bench", "training": "In training", "rolling_off": "Rolling off", "rotation": "Rotation due (24m+)",
        "allocated": "Allocated"}

CSS_P = "margin:0 0 12px"
CSS_TD = "padding:6px 8px;border-bottom:1px solid #e5e7eb;vertical-align:top;font-size:13px"
CSS_TH = "padding:6px 8px;border-bottom:2px solid #d1d5db;text-align:left;font-size:12px;color:#6b7280"


def _plain(md: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"\1", md or "")


def _html(md: str) -> str:
    h = html.escape(md or "")
    h = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", h)
    return h.replace("\n", "<br>")


def _wrap(inner: str) -> str:
    return (f'<div style="font-family:Segoe UI,Arial,sans-serif;color:#111827;font-size:14px;line-height:1.5;max-width:760px">'
            f'<p style="color:#9ca3af;font-size:11px;margin:0 0 12px">{html.escape(REPLY_MARKER)}</p>{inner}'
            f'<p style="color:#9ca3af;font-size:12px;margin-top:20px">Coforce Talent · automatic reply from {html.escape(config.MAIL_ADDRESS)}'
            f' · reply to this email to continue</p></div>')


def _footer_text() -> str:
    return (f"\n--\nCoforce Talent · automatic reply from {config.MAIL_ADDRESS}. Reply to this email (keep the subject) to continue, "
            f"or reply 'cancel' to discard this request.")


def chat_link(session_id: str) -> str:
    return f"{config.PUBLIC_URL}/demands/assistant?session={session_id}"


# ---------------------------------------------------------------- need more details
def need_more(first_name: str, view: dict, notes: list[str], supply_line: str | None, attachment_notes: list[str],
              started: bool) -> tuple[str, str]:
    req = view["required_missing"]
    optional = [f for f in view["missing"] if f not in req and f in DEFAULTS]
    asked_fields = req + [f for f in optional if f in ("experience", "work_mode", "client_interview", "priority")]
    have_any = any(f not in view["missing"] for f in slots.REQUIRED_FOR_CREATE)
    intro = ("Thanks — I've started a demand from your email." if started else "Thanks, I've updated the demand.") \
        if have_any else "Thanks for your email. I couldn't find the requirement details in it yet."
    need = ", ".join(FIELD_NAMES[f] for f in req)
    summary = slots.summary({"draft": view["draft"]}) if have_any else ""

    lines = [f"Hi {first_name},", "", intro]
    for n in attachment_notes + notes:
        lines.append(f"- {_plain(n)}")
    if summary:
        lines += ["", "What I have so far:", _plain(summary)]
    if supply_line:
        lines += ["", _plain(supply_line)]
    lines += ["", f"To find suitable employees I still need {need}. What to write:"]
    for f in asked_fields:
        label, hint = TEMPLATE[f]
        lines.append(f"  * {label} — {hint}")
    lines += ["", "Copy these lines into your reply and fill them in (delete any you don't want to set):", ""]
    lines += [f"{TEMPLATE[f][0]}: " for f in asked_fields]
    if optional:
        lines += ["", "If you don't mention them, I'll use these defaults: " +
                  "; ".join(f"{TEMPLATE[f][0].lower()}: {DEFAULTS[f]}" for f in optional) + "."]
    lines += ["", f"You can also attach the job description as a PDF or Word file, or continue in the app: {chat_link(view['session_id'])}",
              _footer_text()]
    text = "\n".join(lines)

    rows_html = "".join(
        f'<tr><td style="{CSS_TD};white-space:nowrap"><b>{html.escape(TEMPLATE[f][0])}:</b></td>'
        f'<td style="{CSS_TD};color:#6b7280">{html.escape(TEMPLATE[f][1])}</td></tr>' for f in asked_fields)
    notes_html = "".join(f"<li>{_html(n)}</li>" for n in attachment_notes + notes)
    h = [f'<p style="{CSS_P}">Hi {html.escape(first_name)},</p>', f'<p style="{CSS_P}">{html.escape(intro)}</p>']
    if notes_html:
        h.append(f'<ul style="{CSS_P}">{notes_html}</ul>')
    if summary:
        h.append(f'<p style="{CSS_P}"><b>What I have so far</b><br>{_html(summary)}</p>')
    if supply_line:
        h.append(f'<p style="{CSS_P};background:#eff6ff;padding:8px 10px;border-radius:6px">{_html(supply_line)}</p>')
    h.append(f'<p style="{CSS_P}"><b>To find suitable employees I still need {html.escape(need)}.</b> '
             f'Reply with these lines filled in — copy them into your reply:</p>')
    h.append(f'<table style="border-collapse:collapse;margin:0 0 12px">{rows_html}</table>')
    h.append(f'<pre style="background:#f3f4f6;padding:10px;border-radius:6px;font-size:13px;margin:0 0 12px">'
             + html.escape("\n".join(f"{TEMPLATE[f][0]}: " for f in asked_fields)) + "</pre>")
    if optional:
        h.append(f'<p style="{CSS_P};color:#4b5563">If you don\'t mention them, I\'ll use these defaults: '
                 + html.escape("; ".join(f"{TEMPLATE[f][0].lower()}: {DEFAULTS[f]}" for f in optional)) + ".</p>")
    h.append(f'<p style="{CSS_P}">You can also attach the JD as a PDF or Word file, or '
             f'<a href="{html.escape(chat_link(view["session_id"]))}">continue in the app</a>.</p>')
    return text, _wrap("".join(h))


# ---------------------------------------------------------------- shortlist
def shortlist(first_name: str, demand: dict, matches: dict, share: dict | None, extra: list[str], top: int = 10,
              whys: dict | None = None) -> tuple[str, str]:
    whys = whys or {}
    st = matches.get("stats") or demand.get("match_stats") or {}
    cands = [c for c in matches["candidates"] if c.get("status") not in ("rejected", "release_rejected", "client_rejected")][:top]
    app_url = f"{config.PUBLIC_URL}/demands/{demand['demand_id']}"
    head = (f"I've raised {demand['demand_id']} — {demand['positions']} × {demand['role_title']} "
            f"({demand.get('account_name') or demand.get('ibu_name') or demand['ibu_id']}), needed by {demand['needed_by']}.")
    stats = (f"Internal supply: {st.get('eligible', 0)} eligible, {st.get('fully_matching', 0)} match every mandatory skill "
             f"({st.get('fully_matching_in_time', 0)} available in time), {st.get('ready_in_time_with_training', 0)} "
             f"could be ready in time with short training.")

    def avail(c):
        a = c.get("availability_label") or POOL.get(c["pool"], c["pool"])
        return a + (" · release approval needed" if c.get("requires_approval") else "")

    def gaps(c):
        if not c.get("gaps"):
            return "—"
        g = ", ".join(x["name"] for x in c["gaps"][:3])
        return g + (f" (ready by {c['ready_by']})" if c.get("ready_by") and c.get("training_days") else "")

    lines = [f"Hi {first_name},", "", head, stats]
    lines += [f"- {_plain(x)}" for x in extra]
    if cands:
        lines += ["", f"Top {len(cands)} internal candidates:", ""]
        for c in cands:
            lines.append(f"{c['rank']:>2}. {c['name']} ({c['emp_id']}) — {c['designation']}, {c['grade']}, {c.get('base_location')}")
            lines.append(f"    {c['fit_label']} fit, score {c['score']:.0f} · mandatory {c['mandatory_met']}/{c['mandatory_total']} · "
                         f"{avail(c)} · gaps: {gaps(c)}")
            if whys.get(c["emp_id"]):
                lines.append(f"    Why: {whys[c['emp_id']]['text']}")
    else:
        lines += ["", "No internal candidates passed the filters (grade, location, availability, skills). "
                      "Consider relaxing a mandatory skill or the location, or plan training in the app."]
    lines += [""]
    if share:
        lines.append(f"Shareable shortlist (read-only, valid until {share['expires_on'][:10]}): {share['url']}")
    lines += [f"Open in the app to shortlist, nominate or plan training: {app_url}", "",
              "To change the requirement, edit it in the app. To raise another demand, send a new email (not a reply).",
              _footer_text()]
    text = "\n".join(lines)

    trs = "".join(
        f"<tr><td style='{CSS_TD}'>{c['rank']}</td>"
        f"<td style='{CSS_TD}'><b>{html.escape(c['name'])}</b><br><span style='color:#6b7280'>{html.escape(c['emp_id'])} · "
        f"{html.escape(c['designation'])} · {html.escape(c['grade'])}</span>"
        + (f"<div style='margin-top:4px;color:#374151;font-size:12px'>{html.escape(whys[c['emp_id']]['text'])}</div>"
           if whys.get(c["emp_id"]) else "") + "</td>"
        f"<td style='{CSS_TD}'>{html.escape(c.get('base_location') or '')}</td>"
        f"<td style='{CSS_TD}'>{html.escape(avail(c))}</td>"
        f"<td style='{CSS_TD}'>{html.escape(c['fit_label'])}<br><span style='color:#6b7280'>{c['score']:.0f} · "
        f"{c['mandatory_met']}/{c['mandatory_total']} mandatory</span></td>"
        f"<td style='{CSS_TD}'>{html.escape(gaps(c))}</td></tr>" for c in cands)
    h = [f"<p style='{CSS_P}'>Hi {html.escape(first_name)},</p>", f"<p style='{CSS_P}'><b>{html.escape(head)}</b></p>",
         f"<p style='{CSS_P};background:#eff6ff;padding:8px 10px;border-radius:6px'>{html.escape(stats)}</p>"]
    if extra:
        h.append(f"<ul style='{CSS_P};color:#4b5563'>" + "".join(f"<li>{_html(x)}</li>" for x in extra) + "</ul>")
    if cands:
        h.append(f"<table style='border-collapse:collapse;width:100%;margin:0 0 12px'><tr>"
                 + "".join(f"<th style='{CSS_TH}'>{x}</th>" for x in ("#", "Candidate", "Location", "Availability", "Fit", "Gaps"))
                 + f"</tr>{trs}</table>")
    else:
        h.append(f"<p style='{CSS_P}'>No internal candidates passed the filters. Consider relaxing a mandatory skill or the "
                 f"location, or plan training in the app.</p>")
    links = []
    if share:
        links.append(f"<a href='{html.escape(share['url'])}'>Shareable shortlist</a> (read-only, valid until {share['expires_on'][:10]})")
    links.append(f"<a href='{html.escape(app_url)}'>Open {html.escape(demand['demand_id'])} in the app</a> to shortlist, nominate or plan training")
    h.append(f"<p style='{CSS_P}'>" + "<br>".join(links) + "</p>")
    h.append(f"<p style='{CSS_P};color:#4b5563'>To change the requirement, edit it in the app. To raise another demand, "
             f"send a new email (not a reply).</p>")
    return text, _wrap("".join(h))


# ---------------------------------------------------------------- short notices
def notice(first_name: str | None, message: str) -> tuple[str, str]:
    hi = f"Hi {first_name}," if first_name else "Hello,"
    return f"{hi}\n\n{message}{_footer_text()}", _wrap(f"<p style='{CSS_P}'>{html.escape(hi)}</p><p style='{CSS_P}'>{_html(message)}</p>")


# ---------------------------------------------------------------- weekly digest
def digest(first_name: str, period: str, headline: str, sections: list[dict], summary: str | None = None) -> tuple[str, str]:
    url = f"{config.PUBLIC_URL}/digest"
    lines = [f"Hi {first_name},", "", f"Your Coforce Talent digest for the week of {period}: {headline}", ""]
    h = [f"<p style='{CSS_P}'>Hi {html.escape(first_name)},</p>",
         f"<p style='{CSS_P}'>Your Coforce Talent digest for the week of {html.escape(period)}: <b>{html.escape(headline)}</b></p>"]
    if summary:
        lines += [summary, ""]
        h.append(f"<p style='{CSS_P};background:#f3f4f6;padding:8px 10px;border-radius:6px'>{html.escape(summary)}</p>")
    for s in sections:
        lines.append(s["title"] + ":")
        lis = []
        for it in s["items"]:
            lines.append(f"- {it['text']}" + (f"  {config.PUBLIC_URL}{it['link']}" if it.get("link") else ""))
            t = html.escape(it["text"])
            lis.append(f"<li><a href='{html.escape(config.PUBLIC_URL + it['link'])}'>{t}</a></li>" if it.get("link") else f"<li>{t}</li>")
        if s.get("more"):
            lines.append(f"- … and {s['more']} more")
            lis.append(f"<li style='color:#6b7280'>… and {s['more']} more</li>")
        lines.append("")
        h.append(f"<p style='margin:16px 0 4px'><b>{html.escape(s['title'])}</b></p><ul style='margin:0 0 8px'>{''.join(lis)}</ul>")
    lines += [f"See it in the app: {url}", "", f"--\nCoforce Talent weekly digest · sent to the address linked to your profile."]
    h.append(f"<p style='{CSS_P}'><a href='{html.escape(url)}'>Open your digest in the app</a></p>")
    inner = "".join(h)
    return "\n".join(lines), (f'<div style="font-family:Segoe UI,Arial,sans-serif;color:#111827;font-size:14px;line-height:1.5;'
                              f'max-width:760px">{inner}<p style="color:#9ca3af;font-size:12px;margin-top:20px">Coforce Talent '
                              f'weekly digest · sent to the address linked to your profile</p></div>')
