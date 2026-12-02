import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, readFileBase64 } from "../api";
import { useAuth } from "../auth";
import { Badge, Card, ErrorBox, Loading, useApi } from "../components/ui";

const STATUS_TONE = { shortlist_sent: "green", needs_details: "amber", rejected: "red", ignored: "grey", error: "red",
  delivered: "blue", sent: "blue", failed: "red", received: "grey" };
const STATUS_LABEL = { shortlist_sent: "shortlist sent", needs_details: "asked for details" };
const when = (iso) => new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });

function EmailView({ msg, onClose, onReply }) {
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Email">
        <header className="modal-head">
          <div><b>{msg.subject}</b>
            <div className="muted small">{msg.direction === "in" ? "From" : "To"} {msg.direction === "in" ? msg.from_addr : msg.to_addr} · {when(msg.at)}
              {msg.demand_id && <> · <Link to={`/demands/${msg.demand_id}`}>{msg.demand_id}</Link></>}
              {msg.attachments?.length > 0 && ` · attachments: ${msg.attachments.map((a) => a.name).join(", ")}`}</div></div>
          <div className="modal-actions">
            {onReply && <button className="btn btn-primary btn-sm" onClick={() => onReply(msg)}>Reply</button>}
            <button className="btn btn-ghost btn-sm" onClick={onClose}>Close</button></div>
        </header>
        <div className="modal-body email-body">
          {msg.body_html ? <iframe title="Email" sandbox="allow-popups allow-popups-to-escape-sandbox" srcDoc={msg.body_html.replace("<div", "<base target=\"_blank\"><div")} />
            : <pre>{msg.body_text}</pre>}
        </div>
        {msg.error && <div className="muted small">{msg.error}</div>}
      </div>
    </div>
  );
}

export default function Mailbox({ embedded = false }) {
  const { user } = useAuth();
  const admin = ["manager", "hr"].includes(user.app_role);
  const st = useApi("/api/mail/status");
  const msgs = useApi("/api/mail/messages", { limit: 200 });
  const aliases = useApi("/api/mail/aliases");
  const [f, setF] = useState({ subject: "", body: "", reply_to: "" });
  const [file, setFile] = useState(null);
  const fileRef = useRef(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [result, setResult] = useState(null);
  const [viewing, setViewing] = useState(null);
  const [alias, setAlias] = useState({ address: "", user: "" });
  const [polling, setPolling] = useState(false);

  // replies from the inbox that I can answer, newest first (one per thread)
  const threads = useMemo(() => {
    const seen = new Set();
    return (msgs.data || []).filter((m) => m.direction === "out" && m.kind === "reply" && m.session_id && m.user_id === user.user_id
      && !seen.has(m.session_id) && seen.add(m.session_id));
  }, [msgs.data, user.user_id]);

  const open = async (id) => { try { setViewing(await api(`/api/mail/messages/${id}`)); } catch (e) { setErr(e); } };
  const startReply = (m) => { setViewing(null); setF({ subject: "", body: "", reply_to: String(m.id) }); setResult(null); window.scrollTo(0, 0); };
  const send = async (e) => {
    e.preventDefault();
    setBusy(true); setErr(null); setResult(null);
    try {
      const body = { subject: f.subject, body: f.body, reply_to: f.reply_to ? Number(f.reply_to) : null };
      if (file) Object.assign(body, { attachment_name: file.name,
        attachment_base64: await readFileBase64(file, { exts: [".pdf", ".docx"], label: "PDF or Word (.docx) JD" }) });
      const r = await api("/api/mail/test/send", { method: "POST", body });
      setResult(r);
      setF({ subject: "", body: "", reply_to: r.reply_id && r.status === "needs_details" ? String(r.reply_id) : "" });
      setFile(null); if (fileRef.current) fileRef.current.value = "";
      msgs.reload();
    } catch (ex) { setErr(ex); } finally { setBusy(false); }
  };
  const poll = async () => {
    setPolling(true); setErr(null);
    try { const r = await api("/api/mail/poll", { method: "POST" }); setResult({ polled: r }); msgs.reload(); st.reload(); }
    catch (ex) { setErr(ex); } finally { setPolling(false); }
  };
  const addAlias = async (e) => {
    e.preventDefault(); setErr(null);
    try { await api("/api/mail/aliases", { method: "POST", body: { address: alias.address, user: alias.user || null } }); setAlias({ address: "", user: "" }); aliases.reload(); }
    catch (ex) { setErr(ex); }
  };
  const removeAlias = async (a) => {
    try { await api(`/api/mail/aliases/${encodeURIComponent(a)}`, { method: "DELETE" }); aliases.reload(); } catch (ex) { setErr(ex); }
  };

  const s = st.data;
  const replyTo = threads.find((t) => String(t.id) === f.reply_to);
  return (
    <div className="page">
      {embedded ? (
        <div className="callout callout-blue">Email <b>{s?.address || "the demand inbox"}</b> from your work address with the role, skills, client,
          location and start date — or attach the JD. The reply is the new demand with a ranked shortlist, or a list of what's still
          missing; answer on the same thread. Try it below with the test mailbox.</div>
      ) : (
      <div className="page-head">
        <div><h1>Email intake</h1>
          <p className="muted">Leads, managers and HR can raise a demand by emailing <b>{s?.address || "the demand inbox"}</b> — the reply is the
            shortlist, or a list of what's still missing. Replies on the same thread continue the request.</p></div>
        {s?.mode === "imap" && admin && <button className="btn btn-primary" disabled={polling} onClick={poll}>{polling ? "Checking…" : "Check mailbox now"}</button>}
      </div>
      )}
      <ErrorBox error={err || st.error} />

      {s && (
        <Card title="Demand inbox">
          <div className="grid-3">
            <div><div className="muted small">Address</div><b>{s.address}</b></div>
            <div><div className="muted small">Mode</div><b>{s.mode === "test" ? "Test mailbox (no real email)" : s.mode === "imap" ? "Real mailbox (IMAP/SMTP)" : "Off"}</b>
              {s.mode === "imap" && <div className="small">{s.ready ? `checked every ${s.poll_seconds}s` : <span className="text-red">{s.config_error}</span>}</div>}</div>
            <div><div className="muted small">Last check</div><b>{s.last_poll ? when(s.last_poll) : "—"}</b>
              {s.last_error && <div className="small text-red">{s.last_error}</div>}</div>
          </div>
          <p className="small muted">Accepted senders: app users and addresses linked to them. Others from {s.allowed_domains.join(", ")} get a
            "not registered" note; anyone else is ignored. Auto-replies and bounces are never answered{s.require_auth ? "; SPF/DKIM must pass" : ""}.
            {s.mode === "test" && " To use a real mailbox set EVOLVEX_MAIL_MODE=imap and the mailbox settings in backend/.env (see README)."}</p>
        </Card>
      )}

      <div className="grid-2">
        {s?.mode === "test" ? (
          <Card title={replyTo ? "Reply on the thread" : "Send a test email to the inbox"}>
            <form className="inline-form mail-compose" onSubmit={send}>
              <div className="small muted">From <b>{aliases.data?.find((a) => a.user_id === user.user_id)?.address || user.email}</b> to <b>{s.address}</b></div>
              <label>Thread<select value={f.reply_to} onChange={(e) => setF({ ...f, reply_to: e.target.value })}>
                <option value="">New email (new request)</option>
                {threads.map((t) => <option key={t.id} value={t.id}>Reply to: {t.subject.replace(/\s*\[EvolveX [^\]]+\]/, "")}</option>)}
              </select></label>
              {!replyTo && <label>Subject<input value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} placeholder="Need 3 data engineers for Halion" /></label>}
              <label>Message<textarea rows={7} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })}
                placeholder={replyTo ? "Location: Pune\nNeeded by: 15 Jan 2027" : "Hi, we need 3 data engineers with PySpark and Databricks for Halion Financial in Pune by 15 Jan 2027."} /></label>
              <label>Attach JD (PDF / Word, optional)<input ref={fileRef} type="file" accept=".pdf,.docx" onChange={(e) => setFile(e.target.files?.[0] || null)} /></label>
              <div className="form-row">
                <button className="btn btn-primary" disabled={busy || (!f.body.trim() && !file && !f.subject.trim())}>{busy ? "Sending…" : "Send"}</button>
                {replyTo && <button type="button" className="btn btn-ghost" onClick={() => setF({ ...f, reply_to: "" })}>New email instead</button>}
              </div>
            </form>
            {result?.status && (
              <div className={`callout ${result.status === "shortlist_sent" ? "callout-green" : result.status === "needs_details" ? "callout-blue" : ""}`}>
                {result.status === "shortlist_sent" ? <>Demand <Link to={`/demands/${result.demand_id}`}>{result.demand_id}</Link> raised — the reply has the shortlist.</>
                  : result.status === "needs_details" ? "The reply lists what's still missing — answer it on the same thread."
                  : `${result.status}${result.error ? `: ${result.error}` : ""}`}
                {result.reply_id && <> <button className="btn btn-link" onClick={() => open(result.reply_id)}>Read the reply</button></>}
              </div>)}
          </Card>
        ) : (
          <Card title="How to use it">
            <ol className="small">
              <li>Email <b>{s?.address}</b> from your work address — or link your own address below.</li>
              <li>Write the requirement in plain words, or attach the JD (PDF / Word).</li>
              <li>The reply has the shortlist and a share link, or the details still needed. Reply on the same thread to continue.</li>
            </ol>
            {result?.polled && <div className="callout">Checked the mailbox: {result.polled.processed ?? 0} new email(s){result.polled.error ? ` — ${result.polled.error}` : ""}.</div>}
          </Card>
        )}

        <Card title="Linked email addresses">
          <p className="small muted">Link a real address (e.g. your Gmail) to your profile: emails from it count as you, and your weekly digest is
            sent to it. Demo users have made-up @evolvex.com addresses, so link one to try real email.</p>
          <table className="table compact">
            <tbody>
              {(aliases.data || []).map((a) => (
                <tr key={a.address}><td>{a.address}</td><td className="small">{a.name} <span className="muted">({a.user_id} · {a.app_role})</span></td>
                  <td><button className="btn btn-link" onClick={() => removeAlias(a.address)}>Unlink</button></td></tr>))}
              {aliases.data?.length === 0 && <tr><td className="muted">No linked addresses yet</td></tr>}
            </tbody>
          </table>
          <form className="form-row" onSubmit={addAlias}>
            <input className="grow" type="email" required placeholder="you@gmail.com" value={alias.address} onChange={(e) => setAlias({ ...alias, address: e.target.value })} />
            {admin && <input placeholder="for user (ID/email, optional)" value={alias.user} onChange={(e) => setAlias({ ...alias, user: e.target.value })} />}
            <button className="btn btn-ghost">Link</button>
          </form>
        </Card>
      </div>

      <Card title={admin ? "All email" : "Your email"} actions={<button className="btn btn-ghost btn-sm" onClick={msgs.reload}>Refresh</button>}>
        {msgs.loading && !msgs.data ? <Loading /> : (
          <table className="table">
            <thead><tr><th>When</th><th /><th>{admin ? "From / to" : "Subject"}</th>{admin && <th>Subject</th>}<th>Result</th><th>Demand</th></tr></thead>
            <tbody>
              {(msgs.data || []).map((m) => (
                <tr key={m.id} className="clickable" onClick={() => open(m.id)}>
                  <td className="small">{when(m.at)}</td>
                  <td><Badge tone={m.direction === "in" ? "grey" : "blue"}>{m.direction === "in" ? "in" : m.kind === "digest" ? "digest" : "reply"}</Badge></td>
                  {admin && <td className="small">{m.direction === "in" ? m.from_addr : m.to_addr}</td>}
                  <td>{m.subject}<div className="muted small mail-preview">{m.preview}</div></td>
                  <td><Badge tone={STATUS_TONE[m.status] || "grey"}>{STATUS_LABEL[m.status] || m.status}</Badge>
                    {m.error && <div className="muted small">{m.error}</div>}</td>
                  <td>{m.demand_id && <Link to={`/demands/${m.demand_id}`} onClick={(e) => e.stopPropagation()}>{m.demand_id}</Link>}</td>
                </tr>))}
              {msgs.data?.length === 0 && <tr><td colSpan={6} className="muted">No email yet.</td></tr>}
            </tbody>
          </table>)}
      </Card>
      {viewing && <EmailView msg={viewing} onClose={() => setViewing(null)}
                             onReply={s?.mode === "test" && viewing.direction === "out" && viewing.kind === "reply" && viewing.user_id === user.user_id ? startReply : null} />}
    </div>
  );
}
