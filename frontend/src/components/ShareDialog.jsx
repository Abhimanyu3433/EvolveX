import { useMemo, useState } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import { Badge, ErrorBox, fmtDate, useApi } from "./ui";

const DROPPED = ["rejected", "release_rejected", "client_rejected"];
const FIT_TONE = { Strong: "green", Good: "blue", Trainable: "amber", Weak: "grey" };

async function copy(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { return false; }
}

// Pick candidates, add notes, make a read-only link that can be pasted into an email. HR links are marked "HR-reviewed".
export default function ShareDialog({ demand, candidates, onClose }) {
  const { user } = useAuth();
  const links = useApi(`/api/demands/${demand.demand_id}/shares`);
  const pool = useMemo(() => candidates.filter((c) => !DROPPED.includes(c.status)).slice(0, 50), [candidates]);
  const [picked, setPicked] = useState(() => new Set(pool.slice(0, 10).map((c) => c.emp_id)));
  const [notes, setNotes] = useState({});
  const [note, setNote] = useState("");
  const [days, setDays] = useState(14);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [made, setMade] = useState(null);
  const [copied, setCopied] = useState(null);

  const toggle = (id) => setPicked((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const create = async () => {
    setBusy(true); setErr(null);
    try {
      const ids = pool.filter((c) => picked.has(c.emp_id)).map((c) => c.emp_id);
      const kept = Object.fromEntries(Object.entries(notes).filter(([k, v]) => picked.has(k) && v.trim()));
      setMade(await api(`/api/demands/${demand.demand_id}/share`, { method: "POST", body: { emp_ids: ids, note: note || null, notes: kept, days } }));
      links.reload();
    } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const emailText = (l) => `Hi,\n\nHere is the ${l.hr_reviewed ? "HR-reviewed " : ""}internal shortlist for ${demand.positions} × ${demand.role_title}` +
    `${demand.account_name ? ` (${demand.account_name})` : ""}, ${l.candidates} candidates:\n${l.url}\n\n` +
    `The link is read-only and valid until ${fmtDate(l.expires_on.slice(0, 10))}.${note ? `\n\n${note}` : ""}\n\nRegards,\n${user.name}`;
  const doCopy = async (what, text) => setCopied((await copy(text)) ? what : "failed");
  const revoke = async (token) => {
    try { await api(`/api/share/${token}`, { method: "DELETE" }); links.reload(); if (made?.token === token) setMade(null); } catch (e) { setErr(e); }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal share-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Share shortlist">
        <header className="modal-head">
          <div><b>Share shortlist — {demand.demand_id} · {demand.role_title}</b>
            <div className="muted small">Makes a read-only link with a frozen copy of the candidates you pick: work details only, no contact data.
              {user.app_role === "hr" ? " Your links are marked HR-reviewed." : ""}</div></div>
          <div className="modal-actions"><button className="btn btn-ghost btn-sm" onClick={onClose}>Close</button></div>
        </header>
        <ErrorBox error={err} />
        {made ? (
          <div className="share-made">
            <div className="callout callout-green">Link ready{made.hr_reviewed ? " (HR-reviewed)" : ""} — {made.candidates} candidates, valid until {fmtDate(made.expires_on.slice(0, 10))}.</div>
            <div className="form-row"><input readOnly value={made.url} onFocus={(e) => e.target.select()} className="grow" />
              <button className="btn btn-primary btn-sm" onClick={() => doCopy("link", made.url)}>Copy link</button>
              <button className="btn btn-ghost btn-sm" onClick={() => doCopy("email", emailText(made))}>Copy email text</button>
              <a className="btn btn-ghost btn-sm" href={made.url} target="_blank" rel="noreferrer">Open</a></div>
            {copied && <div className="small muted">{copied === "failed" ? "Couldn't copy — select the text and copy it." : `Copied the ${copied}.`}</div>}
            <button className="btn btn-link" onClick={() => setMade(null)}>Make another link</button>
          </div>
        ) : (
          <div className="modal-body share-body">
            <table className="table compact">
              <thead><tr><th /><th>#</th><th>Candidate</th><th>Fit</th><th>Status</th><th>Note for the reader (optional)</th></tr></thead>
              <tbody>
                {pool.map((c) => (
                  <tr key={c.emp_id} className={picked.has(c.emp_id) ? "" : "muted"}>
                    <td><input type="checkbox" checked={picked.has(c.emp_id)} onChange={() => toggle(c.emp_id)} /></td>
                    <td className="num">{c.rank}</td>
                    <td>{c.name}<div className="muted small">{c.designation} · {c.grade} · {c.base_location}</div></td>
                    <td><Badge tone={FIT_TONE[c.fit_label]}>{c.fit_label}</Badge> <span className="small">{c.score}</span></td>
                    <td className="small">{c.status.replace(/_/g, " ")}</td>
                    <td>{picked.has(c.emp_id) && <input value={notes[c.emp_id] || ""} maxLength={300} placeholder="e.g. strong client-facing"
                                                        onChange={(e) => setNotes({ ...notes, [c.emp_id]: e.target.value })} />}</td>
                  </tr>))}
                {pool.length === 0 && <tr><td colSpan={6} className="muted">No candidates to share yet — run matching first.</td></tr>}
              </tbody>
            </table>
          </div>
        )}
        {!made && (
          <div className="modal-foot form-row">
            <input className="grow" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} placeholder="Message shown at the top (optional)" />
            <label className="small">Valid for <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {[3, 7, 14, 30].map((n) => <option key={n} value={n}>{n} days</option>)}</select></label>
            <button className="btn btn-primary" disabled={busy || picked.size === 0} onClick={create}>
              {busy ? "Creating…" : `Create link (${picked.size})`}</button>
          </div>
        )}
        {links.data?.length > 0 && (
          <div className="share-links">
            <h4>Links for this demand</h4>
            <table className="table compact">
              <thead><tr><th>Created</th><th>By</th><th className="num">Candidates</th><th className="num">Views</th><th>Expires</th><th /></tr></thead>
              <tbody>
                {links.data.map((l) => (
                  <tr key={l.token} className={l.revoked || l.expired ? "muted" : ""}>
                    <td className="small">{fmtDate(l.created_on.slice(0, 10))} {l.source === "email" && <Badge tone="blue">email</Badge>}
                      {l.hr_reviewed && <Badge tone="green">HR-reviewed</Badge>}</td>
                    <td className="small">{l.created_by_name}</td>
                    <td className="num">{l.candidates}</td><td className="num">{l.views}</td>
                    <td className="small">{l.revoked ? "revoked" : l.expired ? "expired" : fmtDate(l.expires_on.slice(0, 10))}</td>
                    <td>{!l.revoked && !l.expired && (<>
                      <button className="btn btn-link" onClick={() => doCopy("link", l.url)}>Copy</button>{" "}
                      {(l.created_by === user.user_id || user.app_role === "hr") &&
                        <button className="btn btn-link" onClick={() => revoke(l.token)}>Revoke</button>}</>)}</td>
                  </tr>))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
