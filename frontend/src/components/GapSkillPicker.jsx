import { useState } from "react";
import { Card } from "./ui";

const SORTS = {
  people: ["Most people", (a, b) => b.people - a.people || a.name.localeCompare(b.name)],
  only: ["Only gap for most people", (a, b) => b.only_gap - a.only_gap || b.people - a.people],
  days: ["Shortest training", (a, b) => a.avg_days - b.avg_days || b.people - a.people],
  new: ["Most new learners", (a, b) => b.new - a.new || b.people - a.people],
  name: ["Name (A–Z)", (a, b) => a.name.localeCompare(b.name)],
};
const TYPES = [["all", "Any"], ["new", "Has new learners"], ["upskill", "Level-up only"]];
const SHOW = [["all", "All"], ["selected", "Selected"], ["unselected", "Not selected"]];

// Choose which gap skills the training plan covers, with filters and sorting.
// `selected` is null (= every gap skill) or a list of skill ids.
export default function GapSkillPicker({ options, selected, onChange, planned = {} }) {
  const [q, setQ] = useState("");
  const [type, setType] = useState("all");
  const [minPeople, setMinPeople] = useState(1);
  const [show, setShow] = useState("all");
  const [sort, setSort] = useState("people");

  const isOn = (id) => selected === null || selected.includes(id);
  const ids = options.map((o) => o.skill_id);
  const current = selected === null ? ids : selected;
  const set = (list) => onChange(list.length === ids.length && ids.every((i) => list.includes(i)) ? null : list);
  const toggle = (id) => set(isOn(id) ? current.filter((x) => x !== id) : [...current, id]);

  const needle = q.trim().toLowerCase();
  const shown = options.filter((o) => (!needle || o.name.toLowerCase().includes(needle) || (o.course_title || "").toLowerCase().includes(needle)) &&
    (type === "all" || (type === "new" ? o.new > 0 : o.new === 0)) && o.people >= minPeople &&
    (show === "all" || (show === "selected") === isOn(o.skill_id))).sort(SORTS[sort][1]);
  const nOn = options.filter((o) => isOn(o.skill_id)).length;
  const filtered = needle || type !== "all" || minPeople > 1 || show !== "all";

  return (
    <Card title={`Gap skills to train (${nOn} of ${options.length} selected)`} actions={
      <div className="filters-inline">
        <button className="btn btn-ghost btn-sm" onClick={() => onChange(null)} disabled={selected === null}>Select all</button>
        {filtered && <button className="btn btn-ghost btn-sm" onClick={() => set([...new Set([...current, ...shown.map((o) => o.skill_id)])])}>Select shown</button>}
        <button className="btn btn-ghost btn-sm" onClick={() => onChange([])} disabled={nOn === 0}>Clear</button>
      </div>}>
      <p className="small muted">Tick the skills this plan should train. Unticking a skill only drops its training: everyone still gets the ticked
        skills they need, and anyone who also needs an unticked skill is shown as still missing it (so not counted as covered).</p>
      <div className="filters-inline gap-filters">
        <input placeholder="Search skill or course" value={q} onChange={(e) => setQ(e.target.value)} />
        <label className="inline-sort small">Type <select value={type} onChange={(e) => setType(e.target.value)}>
          {TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        <label className="inline-sort small">Needed by at least <select value={minPeople} onChange={(e) => setMinPeople(Number(e.target.value))}>
          {[1, 2, 3, 5, 10].map((n) => <option key={n} value={n}>{n} {n === 1 ? "person" : "people"}</option>)}</select></label>
        <div className="tabs">{SHOW.map(([k, l]) => <button key={k} className={`tab ${show === k ? "active" : ""}`} onClick={() => setShow(k)}>{l}</button>)}</div>
        <label className="inline-sort small">Sort <select value={sort} onChange={(e) => setSort(e.target.value)}>
          {Object.entries(SORTS).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}</select></label>
      </div>
      <table className="table compact gap-table">
        <thead><tr><th /><th>Gap skill</th><th className="num">People with this gap</th><th>New / level-up</th>
          <th className="num" title="People for whom this is the only missing skill">Only gap for</th><th>Course</th><th className="num">Avg days</th><th className="num">In this plan</th></tr></thead>
        <tbody>
          {shown.map((o) => (
            <tr key={o.skill_id} className={`clickable ${isOn(o.skill_id) ? "" : "row-off"}`} onClick={() => toggle(o.skill_id)}>
              <td><input type="checkbox" checked={isOn(o.skill_id)} onChange={() => toggle(o.skill_id)} onClick={(e) => e.stopPropagation()} aria-label={`Train ${o.name}`} /></td>
              <td><b>{o.name}</b></td>
              <td className="num">{o.people}</td>
              <td className="small">{o.new > 0 && <span className="chip chip-miss">{o.new} new</span>}{o.upskill > 0 && <span className="chip chip-warn">{o.upskill} level-up</span>}</td>
              <td className="num">{o.only_gap}</td>
              <td className="small">{o.course_title || <span className="muted">self-study</span>}</td>
              <td className="num">{o.avg_days}</td>
              <td className="num">{planned[o.name] ? <b>{planned[o.name]}</b> : <span className="muted">–</span>}</td>
            </tr>))}
          {shown.length === 0 && <tr><td colSpan={8} className="muted">No gap skills match these filters.</td></tr>}
        </tbody>
      </table>
    </Card>
  );
}
