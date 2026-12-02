import { Fragment, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api";
import { Badge, Card, ErrorBox, fmtDate, fmtMonths, Kpi, Loading, poolLabel, useApi } from "../components/ui";
import { daysLeft } from "./DemandsList";
import ShareDialog from "../components/ShareDialog";
import JDQuality from "../components/JDQuality";
import { ViewCvButton } from "../components/CvViewer";

const FIT_TONE = { Strong: "green", Good: "blue", Trainable: "amber", Weak: "grey" };
const STATUS_TONE = { suggested: "grey", shortlisted: "blue", nominated: "green", release_requested: "amber",
  release_approved: "green", release_rejected: "red", selected: "green", rejected: "red", client_rejected: "red" };
const POOLS = [["all", "All"], ["bench", "Available"], ["training", "In training"], ["rolling_off", "Rolling off"], ["rotation", "Rotation (24m+)"], ["allocated", "Allocated"]];
const COMPONENTS = [["mandatory", "Mandatory skills"], ["nice", "Good-to-have"], ["experience", "Experience"], ["role", "Role family"],
  ["context", "Domain / IBU / project type"], ["availability", "Availability"], ["location", "Location"], ["bench_priority", "Time-available priority"], ["gap_penalty", "Gap penalty"],
  ["semantic", "Profile similarity"]];
const ACTIONS = {
  suggested: [["shortlist", "Shortlist"], ["nominate", "Nominate"], ["reject", "Reject"]],
  shortlisted: [["nominate", "Nominate"], ["reject", "Reject"]],
  nominated: [["select", "Selected"], ["client_reject", "Client rejected"], ["reject", "Withdraw"]],
  release_requested: [["reject", "Withdraw"]],
  release_approved: [["select", "Selected"], ["client_reject", "Client rejected"]],
  rejected: [["reset", "Restore"]], release_rejected: [["reset", "Restore"]], client_rejected: [["reset", "Restore"]],
};
const POOL_TONE = { bench: "amber", training: "blue", rolling_off: "green", rotation: "red", allocated: "grey" };
const label = (s) => s.replace(/_/g, " ");
const SCORE_STEPS = [0, 50, 60, 70, 80, 90];

// Match / Gap sections of the mandatory skills: their filters and sort orders.
const SORTS = {
  rank: ["Rank (score)", (a, b) => a.rank - b.rank],
  pct: ["% match", (a, b) => b.pct - a.pct || a.rank - b.rank],
  matched: ["Most skills matched", (a, b) => b.mandatory_met - a.mandatory_met || b.match_level - a.match_level || a.rank - b.rank],
  match_level: ["Highest skill levels", (a, b) => b.match_level - a.match_level || a.rank - b.rank],
  verified: ["Most verified skills", (a, b) => b.verified_met - a.verified_met || b.mandatory_met - a.mandatory_met || a.rank - b.rank],
  gaps: ["Fewest gaps", (a, b) => a.gaps.length - b.gaps.length || a.training_days - b.training_days || a.rank - b.rank],
  training_days: ["Least training", (a, b) => a.training_days - b.training_days || a.rank - b.rank],
  ready_by: ["Ready soonest", (a, b) => (a.ready_by < b.ready_by ? -1 : a.ready_by > b.ready_by ? 1 : a.rank - b.rank)],
};
const MATCH_SORTS = ["matched", "match_level", "verified"];
const GAP_SORTS = ["gaps", "training_days", "ready_by"];
const GAP_TYPES = [["any", "Any"], ["none", "No gaps"], ["upskill", "Only upskilling"], ["missing", "Has missing skills"]];
const MAX_DAYS = [["", "Any"], ["5", "≤ 5 days"], ["10", "≤ 10 days"], ["20", "≤ 20 days"], ["40", "≤ 40 days"]];

export default function DemandDetail() {
  const { demandId } = useParams();
  const d = useApi(`/api/demands/${demandId}`);
  const m = useApi(`/api/demands/${demandId}/matches`);
  const why = useApi(m.data ? `/api/demands/${demandId}/explanations` : null, { top: 15 }, [m.data?.computed_on]);
  const [pool, setPool] = useState("all");
  const [statusF, setStatusF] = useState("all");
  const [minScore, setMinScore] = useState(0);
  const [minPct, setMinPct] = useState(0);            // % match range filter in the column heading
  const [maxPct, setMaxPct] = useState(100);
  const [showAll, setShowAll] = useState(false);      // the list holds every eligible person; show the top 25 until asked
  const [maxScore, setMaxScore] = useState(100);
  const [mustMeet, setMustMeet] = useState([]);       // Match: skills the candidate must meet
  const [minMatched, setMinMatched] = useState(0);    // Match: at least n mandatory skills met
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [gapType, setGapType] = useState("any");      // Gap: kind of gap allowed
  const [maxDays, setMaxDays] = useState("");         // Gap: max training days
  const [readyOnly, setReadyOnly] = useState(false);  // Gap: ready by the need-by date
  const [gapIn, setGapIn] = useState([]);             // Gap: only people with a gap in these skills
  const [sort, setSort] = useState("rank");
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [allAlloc, setAllAlloc] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [jd, setJd] = useState(null);
  const [jdBusy, setJdBusy] = useState(false);
  const draftJd = async () => {
    setJdBusy(true); setErr(null);
    try {
      const dem = d.data;
      const r = await api("/api/demands/jd-draft", { method: "POST", body: {
        ...dem, mandatory_skills: dem.skills.filter((s) => s.mandatory).map((s) => ({ skill: s.skill_id, min_proficiency: s.min_proficiency })),
        nice_skills: dem.skills.filter((s) => !s.mandatory).map((s) => ({ skill: s.skill_id })) } });
      setJd(r);
    } catch (e) { setErr(e); } finally { setJdBusy(false); }
  };
  const saveJd = async () => {
    setJdBusy(true); setErr(null);
    try { await api(`/api/demands/${demandId}/jd`, { method: "POST", body: { jd_text: jd.text } }); setJd(null); d.reload(); }
    catch (e) { setErr(e); } finally { setJdBusy(false); }
  };
  const meta = useApi("/api/meta");

  const rerun = async () => {
    setBusy(true); setErr(null);
    try { await api(`/api/demands/${demandId}/match`, { method: "POST", params: { include_all_allocated: allAlloc || undefined } }); m.reload(); d.reload(); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const act = async (emp, action) => {
    const note = ["reject", "client_reject"].includes(action) ? window.prompt("Reason (optional)") ?? null : null;
    setErr(null);
    try { await api(`/api/demands/${demandId}/matches/${emp}/action`, { method: "POST", body: { action, note } }); m.reload(); d.reload(); }
    catch (e) { setErr(e); }
  };
  const setStatus = async (status) => {
    try { await api(`/api/demands/${demandId}/status`, { method: "PATCH", body: { status } }); d.reload(); } catch (e) { setErr(e); }
  };

  if (d.loading && !d.data) return <Loading />;
  if (d.error) return <ErrorBox error={d.error} />;
  const dem = d.data;
  const st = m.data?.stats;
  const mandatory = dem.skills.filter((x) => x.mandatory);
  const all = (m.data?.candidates || []).map((c) => {
    const met = c.matched.filter((x) => x.met);
    return { ...c, met, training_days: c.training_days || 0, pct: Math.round((100 * c.mandatory_met) / (c.mandatory_total || 1)), verified_met: met.filter((x) => x.verified).length,
             match_level: met.reduce((t, x) => t + x.actual, 0) };
  });
  const toggle = (list, set, id) => set(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  const cands = all.filter((c) => c.score >= minScore && c.score <= maxScore && c.pct >= minPct && c.pct <= maxPct && (pool === "all" || c.pool === pool) &&
    (statusF === "all" || (statusF === "active" ? !["suggested", "rejected", "release_rejected", "client_rejected"].includes(c.status) : c.status === statusF)) &&
    // Match filters
    mustMeet.every((id) => c.met.some((x) => x.skill_id === id && (!verifiedOnly || x.verified))) &&
    c.mandatory_met >= minMatched && (!verifiedOnly || mustMeet.length > 0 || c.verified_met > 0) &&
    // Gap filters
    (gapType === "any" || (gapType === "none" ? c.gaps.length === 0 : gapType === "upskill"
      ? c.gaps.length > 0 && c.gaps.every((g) => g.kind === "upskill") : c.gaps.some((g) => g.kind === "new"))) &&
    (!maxDays || c.training_days <= Number(maxDays)) && (!readyOnly || c.gaps.length === 0 || c.ready_in_time) &&
    gapIn.every((id) => c.gaps.some((g) => g.skill_id === id))
  ).sort(SORTS[sort][1]);
  const pctFiltered = minPct > 0 || maxPct < 100;
  const TOP = 25;
  const capped = !showAll && !pctFiltered && cands.length > TOP;
  const shown = capped ? cands.slice(0, TOP) : cands;
  const matchFiltered = mustMeet.length > 0 || minMatched > 0 || verifiedOnly;
  const gapFiltered = gapType !== "any" || maxDays || readyOnly || gapIn.length > 0;
  const sortHead = (keys, first) => () => setSort(keys.includes(sort) ? (keys[keys.indexOf(sort) + 1] || "rank") : first);
  const left = daysLeft(dem.needed_by, meta.data?.as_of);

  return (
    <div className="page">
      <Link to="/demands" className="back">‹ Demand matching</Link>
      <Card>
        <div className="demand-head">
          <div>
            <h1>{dem.role_title} <Badge tone={dem.status === "Open" ? "green" : "grey"}>{dem.status}</Badge> <Badge tone={{ High: "red", Medium: "amber", Low: "grey" }[dem.priority]}>{dem.priority}</Badge></h1>
            <div className="muted">{dem.demand_id} · {dem.account_name || "—"} · {dem.project_name || "no project"} · {dem.ibu_name}</div>
            <div className="small">{dem.positions} position{dem.positions > 1 ? "s" : ""} · {dem.grade_band} · {dem.exp_min}–{dem.exp_max} yrs ·
              {" "}{dem.locations.join(", ") || "Remote"} ({dem.work_mode}{dem.remote_allowed ? ", remote OK" : ""}) · {dem.shift} ·
              {" "}needed by <b>{fmtDate(dem.needed_by)}</b> ({left} days) · over-provisioning ×{dem.overprovision_factor}
              {dem.client_interview ? " · client interview" : ""}</div>
            <div className="chips">
              {dem.skills.map((s) => <span key={s.skill_id} className={`chip ${s.mandatory ? "chip-hl" : ""}`}>{s.name}{s.mandatory && <b>{s.min_proficiency}+</b>}</span>)}
            </div>
            <p className="small muted">{dem.jd_text}</p>
            <div className="small muted">Raised by {dem.raised_by_name} on {fmtDate(dem.created_on)}</div>
          </div>
          <div className="demand-side">
            <select value={dem.status} onChange={(e) => setStatus(e.target.value)}>
              {["Open", "On Hold", "Fulfilled - Internal", "Fulfilled - External", "Cancelled"].map((s) => <option key={s}>{s}</option>)}
            </select>
            <button className="btn btn-primary" onClick={rerun} disabled={busy}>{busy ? "Matching…" : "Re-run matching"}</button>
            <button className="btn btn-ghost" disabled={!m.data?.candidates?.length} onClick={() => setSharing(true)}
                    title="Make a read-only link to paste into an email">Share shortlist</button>
            {dem.status === "Open" && <Link className="btn btn-ghost" to={`/training/new?demand=${dem.demand_id}`}>Plan training for gaps</Link>}
            <label className="check small"><input type="checkbox" checked={allAlloc} onChange={(e) => setAllAlloc(e.target.checked)} /> include all allocated people</label>
            {m.data?.computed_on && <span className="muted small">Last run {new Date(m.data.computed_on).toLocaleString()}</span>}
          </div>
        </div>
      </Card>
      <ErrorBox error={err || m.error} />

      {st && (
        <div className="kpis">
          <Kpi label="Searched" value={st.pool_size} sub="available, training, rolling off, rotation" />
          <Kpi label="Eligible" value={st.eligible} sub={Object.entries(st.excluded).map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`).join(" · ")} />
          <Kpi label="Fully match all mandatory" value={st.fully_matching} sub={`${st.fully_matching_in_time} available in time`} tone="blue" />
          <Kpi label="Ready in time incl. training" value={st.ready_in_time_with_training} tone="amber" />
          <Kpi label="Pipeline" value={Object.entries(m.data.status_counts).filter(([k]) => k !== "suggested").reduce((a, [, v]) => a + v, 0)}
               sub={Object.entries(m.data.status_counts).map(([k, v]) => `${v} ${label(k)}`).join(" · ")} />
        </div>
      )}

      <JDQuality demandId={demandId} payload={null} title="JD quality">
        <div className="form-row jd-actions">
          <button className="btn btn-ghost btn-sm" disabled={jdBusy} onClick={draftJd}>{jdBusy && !jd ? "Writing…" : "Write a clean JD"}</button>
          <span className="muted small">Drafts a job description from this demand's fields — review it, then save it as the demand's JD.</span>
        </div>
        {jd && (
          <div className="jd-draft">
            {jd.source === "gemini" && <div className="small"><span className="ai-tag">AI</span></div>}
            <textarea rows={14} value={jd.text} onChange={(e) => setJd({ ...jd, text: e.target.value })} />
            <div className="form-row">
              <button className="btn btn-primary btn-sm" disabled={jdBusy} onClick={saveJd}>Save as this demand's JD</button>
              <button className="btn btn-ghost btn-sm" onClick={() => navigator.clipboard?.writeText(jd.text)}>Copy</button>
              <button className="btn btn-ghost btn-sm" onClick={() => setJd(null)}>Discard</button>
            </div>
          </div>)}
      </JDQuality>

      <Card title={`Ranked candidates (${capped ? `top ${shown.length} of ${cands.length}` : cands.length}${cands.length !== all.length ? ` · ${all.length} eligible` : ""})`} actions={
        <div className="filters-inline">
          <div className="score-filter" title="Show only candidates whose match score is in this range">
            <span className="small muted">Score</span>
            <input type="number" min="0" max="100" step="5" value={minScore} aria-label="Minimum score"
                   onChange={(e) => setMinScore(Math.max(0, Math.min(100, Number(e.target.value) || 0)))} />
            <span className="small muted">to</span>
            <input type="number" min="0" max="100" step="5" value={maxScore} aria-label="Maximum score"
                   onChange={(e) => setMaxScore(Math.max(0, Math.min(100, Number(e.target.value) || 0)))} />
            <div className="tabs">{SCORE_STEPS.map((v) => (
              <button key={v} className={`tab ${minScore === v && maxScore === 100 ? "active" : ""}`}
                      onClick={() => { setMinScore(v); setMaxScore(100); }}>{v ? `${v}+` : "Any"}</button>))}</div>
          </div>
          <div className="tabs">{POOLS.map(([k, l]) => <button key={k} className={`tab ${pool === k ? "active" : ""}`} onClick={() => setPool(k)}>{l}{k !== "all" && st ? ` ${st.by_pool[k] ?? ""}` : ""}</button>)}</div>
          <select value={statusF} onChange={(e) => setStatusF(e.target.value)}>
            <option value="all">Any status</option><option value="active">In pipeline</option>
            {Object.keys(STATUS_TONE).map((s) => <option key={s} value={s}>{label(s)}</option>)}
          </select>
        </div>}>
        {m.data && (
          <div className="skill-panels">
            <div className={`skill-panel ${matchFiltered || MATCH_SORTS.includes(sort) ? "on" : ""}`}>
              <div className="skill-panel-head"><span className="chip chip-ok">Match</span><span className="muted small">mandatory skills the candidate already meets</span>
                {matchFiltered && <button className="btn btn-link btn-sm" onClick={() => { setMustMeet([]); setMinMatched(0); setVerifiedOnly(false); }}>Clear</button>}</div>
              <div className="skill-panel-row"><span className="small muted">Must meet</span>
                <div className="chips">{mandatory.map((x) => (
                  <button key={x.skill_id} type="button" className={`chip chip-btn ${mustMeet.includes(x.skill_id) ? "chip-ok" : ""}`}
                          onClick={() => toggle(mustMeet, setMustMeet, x.skill_id)}>{x.name} <b>{x.min_proficiency}+</b></button>))}</div></div>
              <div className="skill-panel-row">
                <label className="small">At least <select value={minMatched} onChange={(e) => setMinMatched(Number(e.target.value))}>
                  {Array.from({ length: mandatory.length + 1 }, (_, i) => <option key={i} value={i}>{i}</option>)}</select> of {mandatory.length} met</label>
                <label className="check small"><input type="checkbox" checked={verifiedOnly} onChange={(e) => setVerifiedOnly(e.target.checked)} /> Verified skills only</label>
                <label className="small">Sort <select value={MATCH_SORTS.includes(sort) ? sort : ""} onChange={(e) => setSort(e.target.value || "rank")}>
                  <option value="">—</option>{MATCH_SORTS.map((k) => <option key={k} value={k}>{SORTS[k][0]}</option>)}</select></label>
              </div>
            </div>
            <div className={`skill-panel ${gapFiltered || GAP_SORTS.includes(sort) ? "on" : ""}`}>
              <div className="skill-panel-head"><span className="chip chip-miss">Gap</span><span className="muted small">mandatory skills to learn or level up</span>
                {gapFiltered && <button className="btn btn-link btn-sm" onClick={() => { setGapType("any"); setMaxDays(""); setReadyOnly(false); setGapIn([]); }}>Clear</button>}</div>
              <div className="skill-panel-row"><span className="small muted">Gap in</span>
                <div className="chips">{mandatory.map((x) => (
                  <button key={x.skill_id} type="button" className={`chip chip-btn ${gapIn.includes(x.skill_id) ? "chip-miss" : ""}`}
                          onClick={() => toggle(gapIn, setGapIn, x.skill_id)}>{x.name}</button>))}</div></div>
              <div className="skill-panel-row">
                <label className="small">Type <select value={gapType} onChange={(e) => setGapType(e.target.value)}>
                  {GAP_TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
                <label className="small">Training <select value={maxDays} onChange={(e) => setMaxDays(e.target.value)}>
                  {MAX_DAYS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
                <label className="check small"><input type="checkbox" checked={readyOnly} onChange={(e) => setReadyOnly(e.target.checked)} /> Ready by need date</label>
                <label className="small">Sort <select value={GAP_SORTS.includes(sort) ? sort : ""} onChange={(e) => setSort(e.target.value || "rank")}>
                  <option value="">—</option>{GAP_SORTS.map((k) => <option key={k} value={k}>{SORTS[k][0]}</option>)}</select></label>
              </div>
            </div>
          </div>)}
        {m.data && sort !== "rank" && <div className="small muted sort-note">Sorted by <b>{SORTS[sort][0].toLowerCase()}</b> ·{" "}
          <button className="btn btn-link btn-sm" onClick={() => setSort("rank")}>back to rank</button></div>}
        {m.loading && !m.data ? <Loading /> : (
          <table className="table match-table">
            <thead>
              <tr><th rowSpan={2}>#</th><th rowSpan={2}>Candidate</th><th rowSpan={2} className="sortable" onClick={() => setSort("rank")}>Score{sort === "rank" ? " ↓" : ""}</th>
                <th rowSpan={2} className="sortable num" title="Share of the mandatory skills met at the required level. Click to sort."
                    onClick={() => setSort("pct")}>% match{sort === "pct" ? " ↓" : ""}
                  <span className="th-filter-wrap" onClick={(e) => e.stopPropagation()}>
                    <input type="number" min="0" max="100" step="1" list="pct-presets" placeholder="From" aria-label="% match from"
                           className={`th-filter ${minPct ? "on" : ""}`} value={minPct || ""}
                           onChange={(e) => setMinPct(e.target.value === "" ? 0 : Math.max(0, Math.min(100, Math.round(Number(e.target.value) || 0))))} />
                    <span className="th-to">–</span>
                    <input type="number" min="0" max="100" step="1" list="pct-presets" placeholder="To" aria-label="% match to"
                           className={`th-filter ${maxPct < 100 ? "on" : ""}`} value={maxPct < 100 ? maxPct : ""}
                           onChange={(e) => setMaxPct(e.target.value === "" ? 100 : Math.max(0, Math.min(100, Math.round(Number(e.target.value) || 0))))} />
                    {pctFiltered && <button type="button" className="th-clear" title="Clear" onClick={() => { setMinPct(0); setMaxPct(100); }}>×</button>}
                    <datalist id="pct-presets">{[100, 80, 60, 50].map((v) => <option key={v} value={v} />)}</datalist>
                  </span></th>
                <th rowSpan={2}>Availability</th><th colSpan={2} className="th-group">Mandatory skills</th><th rowSpan={2}>Status</th><th rowSpan={2} /></tr>
              <tr><th className="sortable" title="Click to sort: most matched → highest levels → most verified" onClick={sortHead(MATCH_SORTS, "matched")}>
                  Match{MATCH_SORTS.includes(sort) ? ` · ${SORTS[sort][0].toLowerCase()} ↓` : ""}</th>
                <th className="sortable" title="Click to sort: fewest gaps → least training → ready soonest" onClick={sortHead(GAP_SORTS, "gaps")}>
                  Gap{GAP_SORTS.includes(sort) ? ` · ${SORTS[sort][0].toLowerCase()} ↑` : ""}</th></tr>
            </thead>
            <tbody>
              {shown.map((c) => (
                <Fragment key={c.emp_id}>
                  <tr className={open === c.emp_id ? "selected" : ""}>
                    <td className="num">{c.rank}</td>
                    <td><Link to={`/employees/${c.emp_id}`}>{c.name}</Link>
                      <div className="muted small">{c.designation} · {c.grade} · {c.total_exp_years} yrs · {c.base_location}</div>
                      <div className="small">{c.flags.map((f) => <Badge key={f} tone={f === "rotation_due" ? "red" : "grey"}>{label(f)}</Badge>)}</div>
                      {why.data?.explanations?.[c.emp_id] ? (
                        <div className="why">{why.data.explanations[c.emp_id].text}
                          {why.data.explanations[c.emp_id].source === "gemini" && <span className="ai-tag" title="Written by AI from the match facts, then fact-checked">AI</span>}</div>
                      ) : why.loading && c.rank <= 15 && !["rejected", "release_rejected", "client_rejected"].includes(c.status) ? <div className="why muted">Writing explanation…</div> : null}</td>
                    <td><div className="score"><span style={{ width: `${c.score}%` }} /></div>
                      <b>{c.score}</b> <Badge tone={FIT_TONE[c.fit_label]}>{c.fit_label}</Badge></td>
                    <td className="num pct-cell" title={`${c.mandatory_met} of ${c.mandatory_total} mandatory skills met at the required level`}>
                      <b className={c.pct === 100 ? "text-green" : c.pct < 50 ? "text-red" : ""}>{c.pct}%</b>
                      <div className="muted small">{c.mandatory_met} of {c.mandatory_total}</div></td>
                    <td><Badge tone={POOL_TONE[c.pool]}>{poolLabel(c.pool)}</Badge>
                      <div className="small">{c.availability_label}</div><div className="muted small">from {fmtDate(c.availability_date)}</div>
                      {c.requires_approval && <Badge tone="amber" title={`Approver: ${c.approver_name || c.approver_id}`}>Approval needed</Badge>}
                      {c.rotation_due && <div className="muted small">{fmtMonths(c.account_residency_months)} on account</div>}</td>
                    <td className="skills-cell"><b>{c.mandatory_met}/{c.mandatory_total}</b> <span className="muted small">met</span>
                      <div className="chips">{c.met.length === 0 ? <span className="muted small">None yet</span> : c.met.map((s) => (
                        <span key={s.skill_id} className={`chip chip-ok ${mustMeet.includes(s.skill_id) ? "chip-hl" : ""}`}
                              title={`Has level ${s.actual}, needs ${s.required}${s.verified ? " · verified" : ""}`}>
                          {s.name} <b>{s.actual}/{s.required}</b>{s.verified && <span className="tick">✓</span>}</span>))}</div></td>
                    <td className="skills-cell">{c.gaps.length === 0 ? <span className="text-green">No gaps</span> : (<>
                      <b>{c.gaps.length}</b> <span className="muted small">to close · {c.training_days} training days</span>
                      <div className="chips">{c.gaps.map((g) => (
                        <span key={g.skill_id} className={`chip ${g.kind === "upskill" ? "chip-warn" : "chip-miss"} ${gapIn.includes(g.skill_id) ? "chip-hl" : ""}`}
                              title={`${g.kind === "upskill" ? `Upskill ${g.actual} → ${g.required}` : `New skill, needs ${g.required}`}${g.via ? ` · has related ${g.via}` : ""} · ${g.course_title || "self-study"}, ${g.training_days} days`}>
                          {g.name} <b>{g.actual || "–"}/{g.required}</b></span>))}</div>
                      <div className={`small ${c.ready_in_time ? "text-green" : "text-red"}`}>ready {fmtDate(c.ready_by)} {c.ready_in_time ? "✓" : "(late)"}</div></>)}</td>
                    <td><Badge tone={STATUS_TONE[c.status]}>{label(c.status)}</Badge>
                      {c.status === "release_requested" && <div className="muted small">awaiting {c.approver_name}</div>}
                      {c.note && <div className="muted small" title={c.note}>“{c.note.slice(0, 30)}”</div>}</td>
                    <td className="actions">
                      {(ACTIONS[c.status] || []).map(([a, l]) => (
                        <button key={a} className={`btn ${a === "nominate" || a === "select" ? "btn-primary" : "btn-ghost"} btn-sm`} onClick={() => act(c.emp_id, a)}>
                          {a === "nominate" && c.requires_approval ? "Request release" : l}</button>))}
                      <ViewCvButton empId={c.emp_id} />
                      <button className="btn btn-link btn-sm" onClick={() => setOpen(open === c.emp_id ? null : c.emp_id)}>{open === c.emp_id ? "Hide" : "Why?"}</button>
                    </td>
                  </tr>
                  {open === c.emp_id && (
                    <tr className="explain"><td /><td colSpan={8}>
                      <div className="grid-2">
                        <div>
                          <h4>Score breakdown</h4>
                          {COMPONENTS.map(([k, l]) => c.breakdown[k] && (
                            <div key={k} className="bar-row">
                              <span className="bar-label">{l}</span>
                              <span className="bar-track"><span className={`bar-fill ${c.breakdown[k].points < 0 ? "g5" : ""}`}
                                style={{ width: `${k === "semantic" ? (100 * Math.abs(c.breakdown[k].points)) / c.breakdown[k].max
                                  : c.breakdown[k].max ? (100 * Math.max(0, c.breakdown[k].points)) / c.breakdown[k].max : Math.min(100, -c.breakdown[k].points * 10)}%` }} /></span>
                              <span className="bar-value" title={k === "semantic" ? `How close this profile is to the demand text compared with the other candidates (${c.breakdown[k].backend})` : undefined}>
                                {k === "semantic" ? `${c.breakdown[k].points > 0 ? "+" : ""}${c.breakdown[k].points} (±${c.breakdown[k].max})`
                                  : <>{c.breakdown[k].points}{c.breakdown[k].max ? `/${c.breakdown[k].max}` : ""}</>}</span>
                            </div>))}
                        </div>
                        <div>
                          <h4>Training plan to close gaps</h4>
                          {c.gaps.length === 0 ? <p className="small">Meets every mandatory skill at the required level.</p> : (
                            <table className="table compact"><tbody>
                              {c.gaps.map((g) => <tr key={g.skill_id}><td>{g.name}{g.via && <div className="muted small">has related: {g.via}</div>}</td>
                                <td className="small">{g.kind === "upskill" ? `upskill ${g.actual}→${g.required}` : "new skill"}</td>
                                <td className="small">{g.course_title}</td><td className="num">{g.training_days} d</td></tr>)}
                            </tbody></table>)}
                          <h4>Good-to-have</h4>
                          <div className="chips">{c.nice.map((s) => <span key={s.skill_id} className={`chip ${s.actual ? "chip-ok" : "chip-miss"}`}>{s.name}{s.actual ? <b>{s.actual}</b> : null}</span>)}</div>
                          {c.other_active > 0 && <p className="small text-red">Also in {c.other_active} other active pipeline(s).</p>}
                        </div>
                      </div>
                    </td></tr>
                  )}
                </Fragment>
              ))}
              {cands.length === 0 && <tr><td colSpan={9} className="muted">No candidates for this filter{minScore > 0 || maxScore < 100 ? ` — try widening the score range (now ${minScore}–${maxScore})` : ""}{matchFiltered || gapFiltered ? " — or clear the Match / Gap filters" : ""}{pctFiltered ? ` — or clear the % match range (now ${minPct}–${maxPct}%)` : ""}.</td></tr>}
            </tbody>
          </table>
        )}
        {capped && <div className="show-all"><button className="btn btn-sm" onClick={() => setShowAll(true)}>Show all {cands.length} candidates</button></div>}
        {showAll && !pctFiltered && cands.length > TOP && <div className="show-all"><button className="btn btn-link btn-sm" onClick={() => setShowAll(false)}>Show top {TOP} only</button></div>}
      </Card>
      {sharing && <ShareDialog demand={dem} candidates={m.data?.candidates || []} onClose={() => setSharing(false)} />}
    </div>
  );
}
