import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Card, ErrorBox, Kpi, Loading, fmtDate, useApi } from "../components/ui";

const VERDICT = {
  ready: ["Eligible", "green", "You meet every mandatory skill"],
  trainable: ["Eligible with training", "blue", "Considered now; close the gap to be fully ready"],
  not_eligible: ["Not eligible yet", "grey", "See why, and the gap to close"],
};
const FILTERS = [["all", "All"], ["ready", "Eligible"], ["trainable", "With training"], ["not_eligible", "Not eligible yet"]];
const PRIORITY_TONE = { High: "red", Medium: "amber", Low: "grey" };

function SkillRow({ s }) {
  const status = s.met ? ["Meets", "chip-ok"] : s.actual ? [`Level ${s.actual}, needs ${s.required}`, "chip-warn"] : ["Missing", "chip-miss"];
  return (
    <tr>
      <td>{s.name}{s.verified && <span className="tick" title="Verified">✓</span>}
        {!s.actual && s.via && <div className="muted small">you have the related skill {s.via}</div>}</td>
      <td className="num">{s.required}+</td>
      <td className="num">{s.actual || "–"}</td>
      <td><span className={`chip ${status[1]}`}>{status[0]}</span></td>
    </tr>
  );
}

function Detail({ d }) {
  return (
    <div className="grid-2">
      <div>
        {d.reason && <div className="callout callout-red"><b>Why you're not eligible: </b>{d.reason}</div>}
        {d.notes.length > 0 && <ul className="od-notes">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
        <h4>Mandatory skills</h4>
        <table className="table compact">
          <thead><tr><th>Skill</th><th className="num">Needs</th><th className="num">You</th><th /></tr></thead>
          <tbody>{d.skills.map((s) => <SkillRow key={s.skill_id} s={s} />)}</tbody>
        </table>
        {d.nice.length > 0 && <>
          <h4>Good to have</h4>
          <div className="chips">{d.nice.map((s) => <span key={s.skill_id} className={`chip ${s.actual ? "chip-ok" : "chip-miss"}`}>{s.name}{s.actual ? <b>{s.actual}</b> : null}</span>)}</div>
        </>}
      </div>
      <div>
        <h4>Your gap</h4>
        {d.gaps.length === 0 ? <p className="text-green">No gap: you meet every mandatory skill at the required level.</p> : (
          <>
            <table className="table compact"><tbody>
              {d.gaps.map((g) => (
                <tr key={g.skill_id}>
                  <td>{g.name}<div className="muted small">{g.kind === "upskill" ? `level ${g.actual} → ${g.required}` : "new skill"}</div></td>
                  <td className="small">{g.course_title || "Self-study"}</td>
                  <td className="num">{g.training_days} d</td>
                </tr>))}
            </tbody></table>
            <p className="small">About <b>{d.training_days} training days</b>. Starting {d.available_from === d.as_of ? "now" : fmtDate(d.available_from)}, you'd be
              ready by <b>{fmtDate(d.ready_by)}</b>{" "}
              {d.ready_in_time ? <span className="text-green">— before the need-by date ✓</span> : <span className="text-red">— after the need-by date ({fmtDate(d.needed_by)})</span>}.</p>
            <Link className="btn btn-ghost btn-sm" to="/me/upskilling">Plan my learning</Link>
          </>)}
        <h4>Role</h4>
        <div className="small">{d.role_family_name} · grades {d.grade_band} · {d.exp_min}–{d.exp_max} yrs · {d.positions} position{d.positions > 1 ? "s" : ""}</div>
        <div className="small muted">{d.availability_label}</div>
      </div>
    </div>
  );
}

export default function OpenDemands() {
  const { data, loading, error } = useApi("/api/me/open-demands");
  const [filter, setFilter] = useState("all");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(null);

  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  if (!data.applicable) return <div className="page"><div className="callout">{data.message}</div></div>;
  const c = data.counts;
  const needle = q.trim().toLowerCase();
  const items = data.items.filter((d) => (filter === "all" || d.verdict === filter) &&
    (!needle || [d.role_title, d.account_name, d.project_name, d.demand_id, ...d.skills.map((s) => s.name)].join(" ").toLowerCase().includes(needle)));

  return (
    <div className="page">
      <div className="page-head">
        <div><h1>Open job demands</h1>
          <p className="muted">Every open role, checked against your profile with the same rules managers use: whether you're eligible, why not if you
            aren't, and the skills to close the gap.</p></div>
      </div>
      <div className="kpis">
        <Kpi label="Eligible" value={c.ready} sub="meet every mandatory skill" tone="green" />
        <Kpi label="Eligible with training" value={c.trainable} sub="considered now, with a skill gap" tone="blue" />
        <Kpi label="Not eligible yet" value={c.not_eligible} sub="see the reason and the gap" />
        <Kpi label="Open demands" value={c.total} sub={`your status: ${data.status}`} />
      </div>
      <Card title={`${items.length} demand${items.length === 1 ? "" : "s"}`} actions={
        <div className="filters-inline">
          <input placeholder="Search role, client, skill" value={q} onChange={(e) => setQ(e.target.value)} />
          <div className="tabs">{FILTERS.map(([k, l]) => (
            <button key={k} className={`tab ${filter === k ? "active" : ""}`} onClick={() => setFilter(k)}>{l} <span className="muted">{k === "all" ? c.total : c[k]}</span></button>))}</div>
        </div>}>
        <table className="table">
          <thead><tr><th>Role</th><th>Location</th><th>Needed by</th><th>Your eligibility</th><th>Mandatory skills</th><th>Gap</th><th /></tr></thead>
          <tbody>
            {items.map((d) => (
              <Fragment key={d.demand_id}>
                <tr className={`clickable ${open === d.demand_id ? "selected" : ""}`} onClick={() => setOpen(open === d.demand_id ? null : d.demand_id)}>
                  <td><b>{d.role_title}</b> <Badge tone={PRIORITY_TONE[d.priority]}>{d.priority}</Badge>
                    <div className="muted small">{d.demand_id} · {d.account_name || d.ibu_name}{d.project_name ? ` · ${d.project_name}` : ""}</div>
                    {d.pipeline_label && <Badge tone="blue">{d.pipeline_label}</Badge>}</td>
                  <td className="small">{d.locations.join(", ") || "Remote"}<div className="muted">{d.work_mode}</div></td>
                  <td className="small">{fmtDate(d.needed_by)}</td>
                  <td><Badge tone={VERDICT[d.verdict][1]}>{VERDICT[d.verdict][0]}</Badge>
                    {d.score != null ? <div className="small">match score <b>{d.score}</b></div>
                      : <div className="small muted" title={d.reason}>{d.reason_code === "skills" ? `${d.coverage}% skill coverage` : d.reason?.split(";")[0].split(".")[0]}</div>}</td>
                  <td><b>{d.mandatory_met}/{d.mandatory_total}</b>
                    <div className="chips">{d.skills.map((s) => <span key={s.skill_id} className={`chip ${s.met ? "chip-ok" : s.actual ? "chip-warn" : "chip-miss"}`}>{s.name}</span>)}</div></td>
                  <td className="small">{d.gaps.length === 0 ? <span className="text-green">None</span>
                    : <>{d.gaps.length} skill{d.gaps.length > 1 ? "s" : ""}<div className="muted">{d.training_days} training days</div></>}</td>
                  <td><button className="btn btn-link btn-sm">{open === d.demand_id ? "Hide" : "Details"}</button></td>
                </tr>
                {open === d.demand_id && <tr className="explain"><td colSpan={7}><Detail d={{ ...d, as_of: data.as_of }} /></td></tr>}
              </Fragment>))}
            {items.length === 0 && <tr><td colSpan={7} className="muted">No open demands match this filter.</td></tr>}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
