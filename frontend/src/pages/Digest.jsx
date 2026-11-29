import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { Card, ErrorBox, Loading, fmtDate, useApi } from "../components/ui";

export default function Digest() {
  const { user } = useAuth();
  const admin = ["manager", "hr"].includes(user.app_role);
  const [period, setPeriod] = useState(null);
  const { data, loading, error, reload } = useApi("/api/digests/me", { period });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [ran, setRan] = useState(null);
  const [addr, setAddr] = useState("");
  const d = data?.digest;

  useEffect(() => {                                   // opening it marks it read
    if (d && !d.read_on) api(`/api/digests/me/${d.id}/read`, { method: "POST" }).catch(() => {});
  }, [d]);

  const run = async () => {
    setBusy(true); setErr(null);
    try { setRan(await api("/api/admin/digests/run", { method: "POST" })); setPeriod(null); reload(); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const link = async (e) => {
    e.preventDefault(); setErr(null);
    try { await api("/api/mail/aliases", { method: "POST", body: { address: addr } }); setAddr(""); reload(); }
    catch (ex) { setErr(ex); }
  };

  return (
    <div className="page">
      <div className="page-head">
        <div><h1>Weekly digest</h1>
          <p className="muted">What needs your attention this week — made every week with the nightly job, so you don't have to go looking.</p></div>
        {admin && <button className="btn btn-primary" disabled={busy} onClick={run}>{busy ? "Generating…" : "Generate this week's digests now"}</button>}
      </div>
      <ErrorBox error={err || error} />
      {ran && <div className="callout callout-green">Made {ran.digests.toLocaleString("en-IN")} digests for the week of {fmtDate(ran.period)}
        {ran.emailed ? ` and emailed ${ran.emailed}` : ""} in {ran.seconds}s.</div>}
      {loading && !data ? <Loading /> : data && (
        <div className="grid-2 digest-grid">
          <div>
            {d ? (
              <Card title={`Week of ${fmtDate(d.period)}`} actions={<span className="muted small">{d.emailed ? "also emailed to you" : "in the app only"}</span>}>
                <div className="digest-headline">{d.headline}</div>
                {d.summary && <p className="digest-summary">{d.summary}
                  {d.summary_source === "gemini" && <span className="ai-tag" title="Summarised by Gemini from the items below, then fact-checked">Gemini</span>}</p>}
                {d.items.map((s) => (
                  <div key={s.key + s.title} className="digest-section">
                    <h4>{s.title}</h4>
                    <ul>
                      {s.items.map((it, i) => <li key={i}>{it.link ? <Link to={it.link}>{it.text}</Link> : it.text}</li>)}
                      {s.more > 0 && <li className="muted">… and {s.more} more</li>}
                    </ul>
                  </div>))}
              </Card>
            ) : (
              <Card><p className="muted">Nothing needs your attention yet{data.last_generated ? "" : " — digests haven't been generated this week"}.</p></Card>
            )}
          </div>
          <div>
            <Card title="Get it by email">
              {data.linked_address ? <p className="small">Your digest is emailed to <b>{data.linked_address}</b> every week.</p> : (
                <form onSubmit={link}>
                  <p className="small muted">Link an email address and the digest is sent there every week (and, for leads, managers and HR,
                    you can raise demands by emailing the demand inbox from it).</p>
                  <div className="form-row"><input className="grow" type="email" required placeholder="you@gmail.com" value={addr} onChange={(e) => setAddr(e.target.value)} />
                    <button className="btn btn-ghost">Link</button></div>
                </form>)}
            </Card>
            {data.history.length > 1 && (
              <Card title="Earlier weeks">
                {data.history.map((h) => (
                  <div key={h.id} className="res-line">
                    <button className="btn btn-link" onClick={() => setPeriod(h.period)}>Week of {fmtDate(h.period)}</button>
                    <span className="muted small">{h.headline}</span></div>))}
              </Card>)}
          </div>
        </div>
      )}
    </div>
  );
}
