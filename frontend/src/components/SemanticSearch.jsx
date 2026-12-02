import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { ViewCvButton } from "./CvViewer";
import { Card, ErrorBox, StatusBadge, fmtDate } from "./ui";

const EXAMPLES = [
  "engineer who automates cloud infrastructure provisioning and container orchestration",
  "analyst who builds interactive management dashboards",
  "someone who built claims systems for insurers",
];

// Plain-English search over employee profiles — meaning-based, blended with skill names.
export default function SemanticSearch() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("bench,training");
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  const run = async (text) => {
    const query = (text ?? q).trim();
    if (query.length < 3) return;
    setQ(query); setBusy(true); setErr(null);
    try { setRes(await api("/api/semantic/search", { params: { q: query, limit: 20, status: status || undefined } })); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const top = res?.results?.[0]?.similarity || 1;

  return (
    <Card title="Describe who you need" actions={res?.ready && (
      <span className="muted small" title={res.backend === "transformer"
        ? "Understands the meaning of every profile, blended with the skills named in the request"
        : "Word-based matching, blended with the skills named in the request"}>
        {res.backend === "transformer"
          ? (res.mode === "transformer + keywords" ? "meaning + skill names" : "meaning-based")
          : (res.mode === "tfidf + keywords" ? "word-based + skill names" : "word-based")}</span>)}>
      <form className="form-row" onSubmit={(e) => { e.preventDefault(); run(); }}>
        <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} maxLength={500}
               placeholder="e.g. someone who builds streaming data pipelines on Azure for banks" />
        <select value={status} onChange={(e) => setStatus(e.target.value)} title="Who to search">
          <option value="bench,training">Available & in training</option>
          <option value="bench,training,allocated">Everyone available or allocated</option>
          <option value="">All statuses</option>
        </select>
        <button className="btn btn-primary" disabled={busy || q.trim().length < 3}>{busy ? "Searching…" : "Search"}</button>
      </form>
      {!res && <div className="small muted">Try: {EXAMPLES.map((x, i) => (
        <span key={x}>{i > 0 && " · "}<button className="btn btn-link" onClick={() => run(x)}>{x}</button></span>))}</div>}
      <ErrorBox error={err} />
      {res && !res.ready && <div className="callout">The profile index is still being built ({res.status?.backend}). Try again in a minute.</div>}
      {res?.ready && (
        <>
          {res.skills_named?.length > 0 && <div className="small muted">Skills recognised in your request: {res.skills_named.join(", ")} — combined with
            profile similarity.</div>}
          <table className="table compact sem-results">
            <tbody>
              {res.results.map((r) => (
                <tr key={r.emp_id}>
                  <td style={{ width: 90 }}><div className="sim"><span style={{ width: `${(100 * r.similarity) / top}%` }} /></div></td>
                  <td><Link to={`/employees/${r.emp_id}`}>{r.name}</Link> <StatusBadge status={r.status} />
                    <div className="muted small">{r.designation} · {r.grade} · {r.role_family_name} · {r.total_exp_years} yrs · {r.base_location}
                      {r.status === "bench" && r.bench_aging_days != null ? ` · available ${Math.round(r.bench_aging_days)} days` : ""}
                      {r.availability_date && r.status !== "bench" ? ` · available ${fmtDate(r.availability_date)}` : ""}</div>
                    <div className="why">{r.evidence}</div></td>
                  <td className="actions"><ViewCvButton empId={r.emp_id} /></td>
                </tr>))}
              {res.results.length === 0 && <tr><td className="muted">No one matched — try describing the work differently.</td></tr>}
            </tbody>
          </table>
        </>
      )}
    </Card>
  );
}
