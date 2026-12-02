import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../api";
import { Badge, fmtDate } from "../components/ui";

const FIT_TONE = { Strong: "green", Good: "blue", Trainable: "amber", Weak: "grey" };
const POOL = { bench: "Available", training: "In training", rolling_off: "Rolling off", rotation: "Rotation due", allocated: "Allocated" };

// Public, read-only page behind an unguessable link (no sign-in). Shows the frozen snapshot made when the link was shared.
export default function SharedShortlist() {
  const { token } = useParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api(`/api/share/${token}`).then(setData).catch(setError); }, [token]);

  if (error) return (
    <div className="share-page"><div className="share-card"><h1>EvolveX</h1><p>{error.message}</p></div></div>);
  if (!data) return <div className="share-page"><div className="muted">Loading…</div></div>;
  const d = data.demand;
  const st = data.stats || {};
  return (
    <div className="share-page">
      <div className="share-card">
        <div className="share-top">
          <div className="brand"><span className="brand-word">Evolve<em>X</em></span></div>
          <div className="share-actions no-print">
            <button className="btn btn-ghost btn-sm" onClick={() => window.print()}>Print / save as PDF</button>
            <a className="btn btn-ghost btn-sm" href={data.app_url}>Open in the app</a>
          </div>
        </div>
        <h1>{d.positions} × {d.role_title} {data.hr_reviewed && <Badge tone="green">HR-reviewed</Badge>}</h1>
        <div className="muted">{d.demand_id} · {d.account_name || d.ibu_name}{d.project_name ? ` · ${d.project_name}` : ""}</div>
        <div className="small share-facts">
          <span>{(d.locations || []).join(", ") || "Remote"} ({d.work_mode}{d.remote_allowed ? ", remote OK" : ""})</span>
          <span>{d.exp_min}–{d.exp_max} yrs · {d.grade_min}–{d.grade_max}</span>
          <span>needed by <b>{fmtDate(d.needed_by)}</b>{d.duration_months ? ` · ${d.duration_months} months` : ""}</span>
          <span>{d.shift}{d.client_interview ? " · client interview" : ""}</span>
        </div>
        <div className="chips">{d.mandatory.map((s) => <span key={s} className="chip chip-hl">{s}</span>)}
          {d.nice.map((s) => <span key={s} className="chip">{s}</span>)}</div>
        {data.note && <div className="callout callout-blue">{data.note}</div>}
        <div className="small muted">Internal supply when shared: {st.eligible ?? "—"} eligible · {st.fully_matching ?? "—"} match every
          mandatory skill · {st.ready_in_time_with_training ?? "—"} ready in time with training</div>

        <table className="table share-table">
          <thead><tr><th>#</th><th>Candidate</th><th>Fit</th><th>Availability</th><th>Skills</th><th>Gaps</th></tr></thead>
          <tbody>
            {data.candidates.map((c, i) => (
              <tr key={c.emp_id}>
                <td className="num">{i + 1}</td>
                <td><b>{c.name}</b><div className="muted small">{c.emp_id} · {c.designation} · {c.grade} · {c.experience_years} yrs · {c.location}</div>
                  {c.why && <div className="why">{c.why}{c.why_source === "gemini" && <span className="ai-tag">AI</span>}</div>}
                  {c.note && <div className="share-note">{c.note}</div>}</td>
                <td><Badge tone={FIT_TONE[c.fit]}>{c.fit}</Badge><div className="small">{c.score} · {c.mandatory_met}/{c.mandatory_total} mandatory</div></td>
                <td className="small">{POOL[c.pool] || c.pool}<div>{c.availability}</div>
                  {c.release_approval_needed && <Badge tone="amber">Release approval needed</Badge>}</td>
                <td><div className="chips">{c.skills.map((s) => (
                  <span key={s.name} className="chip chip-ok">{s.name} <b>{s.level}</b>{s.verified && <span className="tick">✓</span>}</span>))}</div></td>
                <td className="small">{c.gaps.length ? c.gaps.map((g) => g.name).join(", ") : "—"}
                  {c.gaps.length > 0 && c.ready_by && <div className="muted">ready by {fmtDate(c.ready_by)}</div>}</td>
              </tr>))}
          </tbody>
        </table>
        <div className="small muted share-foot">
          Shared by {data.shared_by.name}{data.shared_by.designation ? `, ${data.shared_by.designation}` : ""} on {fmtDate(data.created_on.slice(0, 10))}
          {" "}· a snapshot as of {fmtDate(data.as_of)} · link valid until {fmtDate(data.expires_on.slice(0, 10))} · internal — do not forward outside EvolveX
        </div>
      </div>
    </div>
  );
}
