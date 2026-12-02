import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Card, ErrorBox, Kpi, Loading, fmtDate, statusLabel, useApi } from "../components/ui";

const VERDICT = {
  ready: ["Eligible", "green", "You meet every mandatory skill"],
  trainable: ["Eligible with training", "blue", "Considered now; close the gap to be fully ready"],
  not_eligible: ["Not eligible yet", "grey", "See why, and the gap to close"],
};
const FILTERS = [["all", "All"], ["ready", "Eligible"], ["trainable", "With training"]];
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

const SORTS = {
  best: ["Best match", (a, b) => (b.score ?? 0) - (a.score ?? 0)],
  gaps: ["Fewest gap skills", (a, b) => a.gaps.length - b.gaps.length || a.training_days - b.training_days || (b.score ?? 0) - (a.score ?? 0)],
  training: ["Least training", (a, b) => a.training_days - b.training_days || (b.score ?? 0) - (a.score ?? 0)],
  needed_by: ["Start date (soonest)", (a, b) => (a.needed_by < b.needed_by ? -1 : a.needed_by > b.needed_by ? 1 : 0)],
  newest: ["Newest first", (a, b) => (a.created_on < b.created_on ? 1 : a.created_on > b.created_on ? -1 : 0)],
  priority: ["Priority (high first)", (a, b) => ({ High: 0, Medium: 1, Low: 2 }[a.priority] - { High: 0, Medium: 1, Low: 2 }[b.priority]) || (b.score ?? 0) - (a.score ?? 0)],
};

export default function OpenDemands() {
  const { data, loading, error } = useApi("/api/me/open-demands");
  const [filter, setFilter] = useState("all");
  const [role, setRole] = useState("");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState("best");
  const [meetF, setMeetF] = useState("");   // column filter: a skill you meet
  const [gapF, setGapF] = useState("");     // column filter: "none", "max1", "max2" or a gap skill id
  const [open, setOpen] = useState(null);

  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  if (!data.applicable) return <div className="page"><div className="callout">{data.message}</div></div>;

  // Only demands the employee is eligible for (now, or with training) are shown.
  const base = data.items.filter((d) => d.verdict !== "not_eligible");
  const roles = Object.entries(base.reduce((m, d) => ({ ...m, [d.role_title]: (m[d.role_title] || 0) + 1 }), {}))
    .sort((a, b) => a[0].localeCompare(b[0]));
  const needle = q.trim().toLowerCase();
  // Role, search and the column filters narrow everything below, so the counts always match what's listed.
  const pre = base.filter((d) => (!role || d.role_title === role) &&
    (!needle || [d.role_title, d.account_name, d.project_name, d.demand_id, ...d.skills.map((s) => s.name)].join(" ").toLowerCase().includes(needle)));
  const tally = (list) => Object.entries(list.reduce((m, [id, name]) => { m[id] = m[id] || [name, 0]; m[id][1] += 1; return m; }, {}))
    .map(([id, [name, n]]) => ({ id, name, n })).sort((a, b) => b.n - a.n || a.name.localeCompare(b.name));
  const meetOpts = tally(pre.flatMap((d) => d.skills.filter((x) => x.met).map((x) => [String(x.skill_id), x.name])));
  const gapOpts = tally(pre.flatMap((d) => d.gaps.map((g) => [String(g.skill_id), g.name])));
  const gapOk = (d) => !gapF || (gapF === "none" ? d.gaps.length === 0 : gapF === "max1" ? d.gaps.length <= 1 : gapF === "max2" ? d.gaps.length <= 2
    : d.gaps.some((g) => String(g.skill_id) === gapF));
  const scoped = pre.filter((d) => (!meetF || d.skills.some((x) => x.met && String(x.skill_id) === meetF)) && gapOk(d));
  const c = { ready: scoped.filter((d) => d.verdict === "ready").length, trainable: scoped.filter((d) => d.verdict === "trainable").length, all: scoped.length };
  const items = scoped.filter((d) => filter === "all" || d.verdict === filter).sort(SORTS[sort][1]);
  const narrowed = role || needle || meetF || gapF;

  return (
    <div className="page">
      <div className="page-head">
        <div><h1>Open job demands</h1>
          <p className="muted">Open roles you're eligible for, checked against your profile with the same rules managers use, with the skills
            you'd need to close the gap.</p></div>
      </div>
      <div className="kpis">
        <Kpi label="Eligible" value={c.ready} sub="meet every mandatory skill" tone="green" />
        <Kpi label="Eligible with training" value={c.trainable} sub="considered now, with skill gaps" tone="blue" />
        <Kpi label={narrowed ? "Matching your filter" : "Open demands for you"} value={c.all}
             sub={narrowed ? `of ${base.length} you're eligible for` : `your status: ${statusLabel(data.status)}`} />
      </div>
      <Card title={`${items.length} demand${items.length === 1 ? "" : "s"}${narrowed || filter !== "all" ? ` of ${base.length}` : ""}`} actions={
        <div className="filters-inline">
          <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role">
            <option value="">All roles ({base.length})</option>
            {roles.map(([r, n]) => <option key={r} value={r}>{r} ({n})</option>)}
          </select>
          <input placeholder="Search role, client, skill" value={q} onChange={(e) => setQ(e.target.value)} />
          <div className="tabs">{FILTERS.map(([k, l]) => (
            <button key={k} className={`tab ${filter === k ? "active" : ""}`} onClick={() => setFilter(k)}>{l} <span className="muted">{c[k]}</span></button>))}</div>
          <label className="inline-sort small">Sort <select value={sort} onChange={(e) => setSort(e.target.value)}>
            {Object.entries(SORTS).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}</select></label>
          {narrowed && <button className="btn btn-link btn-sm" onClick={() => { setRole(""); setQ(""); setMeetF(""); setGapF(""); }}>Clear</button>}
        </div>}>
        <table className="table">
          <thead><tr><th>Role</th><th>Location</th><th>Needed by</th><th>Fit</th><th>Skills you meet
            <div className="th-filter-wrap">
              <select className={`th-select ${meetF ? "on" : ""}`} value={meetF} onChange={(e) => setMeetF(e.target.value)} aria-label="Filter by a skill you meet">
                <option value="">Any skill</option>
                {meetOpts.map((o) => <option key={o.id} value={o.id}>{o.name} ({o.n})</option>)}
              </select>
              {meetF && <button type="button" className="th-clear" title="Clear" onClick={() => setMeetF("")}>×</button>}
            </div></th>
            <th>Gap skills
            <div className="th-filter-wrap">
              <select className={`th-select ${gapF ? "on" : ""}`} value={gapF} onChange={(e) => setGapF(e.target.value)} aria-label="Filter by gap">
                <option value="">Any gap</option>
                <option value="none">No gap ({pre.filter((d) => d.gaps.length === 0).length})</option>
                <option value="max1">At most 1 gap ({pre.filter((d) => d.gaps.length <= 1).length})</option>
                <option value="max2">At most 2 gaps ({pre.filter((d) => d.gaps.length <= 2).length})</option>
                {gapOpts.length > 0 && <optgroup label="Has this gap skill">
                  {gapOpts.map((o) => <option key={o.id} value={o.id}>{o.name} ({o.n})</option>)}</optgroup>}
              </select>
              {gapF && <button type="button" className="th-clear" title="Clear" onClick={() => setGapF("")}>×</button>}
            </div></th><th /></tr></thead>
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
                    <div className="small">match score <b>{d.score}</b></div></td>
                  <td className="skills-cell"><b>{d.mandatory_met}/{d.mandatory_total}</b>
                    <div className="chips">{d.skills.filter((s) => s.met).map((s) => (
                      <span key={s.skill_id} className="chip chip-ok" title={`You have level ${s.actual}, needs ${s.required}`}>{s.name} <b>{s.actual}/{s.required}</b></span>))}</div></td>
                  <td className="skills-cell">{d.gaps.length === 0 ? <span className="text-green">None — you're ready</span> : (<>
                    <span className="small"><b>{d.gaps.length}</b> to close · {d.training_days} training days</span>
                    <div className="chips">{d.gaps.map((g) => (
                      <span key={g.skill_id} className={`chip ${g.kind === "upskill" ? "chip-warn" : "chip-miss"}`}
                            title={`${g.kind === "upskill" ? `Level up ${g.actual} → ${g.required}` : `New skill, needs level ${g.required}`} · ${g.course_title || "self-study"}, ${g.training_days} days`}>
                        {g.name} <b>{g.actual || "–"}/{g.required}</b></span>))}</div>
                    <div className={`small ${d.ready_in_time ? "text-green" : "text-red"}`}>ready by {fmtDate(d.ready_by)} {d.ready_in_time ? "✓" : "(after start)"}</div></>)}</td>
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
