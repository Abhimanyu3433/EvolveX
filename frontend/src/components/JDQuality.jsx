import { useEffect, useState } from "react";
import { api } from "../api";
import { Badge, Card, ErrorBox, useApi, useDebounced } from "./ui";

const SEV = { high: ["red", "!"], medium: ["amber", "!"], low: ["grey", "i"] };
const VERDICT = { good: "green", "needs attention": "amber", weak: "red", incomplete: "grey" };
const FIX_LABEL = { add_mandatory: "Add as mandatory", add_nice: "Add as good-to-have", make_mandatory: "Make mandatory",
  move_to_nice: "Move to good-to-have", set_level: "Set to working level" };

/**
 * JD quality: the role's usual skills vs the ones entered, plus checks (too many mandatory, unusual skills, levels…).
 * payload — the draft demand; demandId — read a saved demand instead; onApply(fix) — enables one-click fixes;
 * fixes — which fix actions this host can apply (default: all).
 */
export default function JDQuality({ payload, demandId, onApply, fixes, title = "JD quality", compact = false, children }) {
  const aiOn = useApi("/api/chat/demand/status").data?.mode === "gemini";   // the AI review appears only when AI is connected
  const [q, setQ] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [ai, setAi] = useState(null);
  const [aiBusy, setAiBusy] = useState(false);
  const body = useDebounced(payload ? JSON.stringify(payload) : null, 500);
  const can = (a) => onApply && (!fixes || fixes.includes(a));

  useEffect(() => {
    let live = true;
    const go = demandId ? api(`/api/demands/${demandId}/quality`)
      : body ? api("/api/demands/quality", { method: "POST", body: JSON.parse(body) }) : null;
    if (!go) return;
    setBusy(true);
    go.then((r) => { if (live) { setQ(r); setErr(null); } }).catch((e) => live && setErr(e)).finally(() => live && setBusy(false));
    return () => { live = false; };
  }, [body, demandId]);
  useEffect(() => { setAi(null); }, [body]);

  const review = async () => {
    setAiBusy(true); setErr(null);
    try {
      const src = demandId ? { ...q, ...(payload || {}) } : JSON.parse(body);
      setAi(await api("/api/demands/quality/ai-review", { method: "POST", body: src }));
    } catch { setAi({ available: false }); } finally { setAiBusy(false); }
  };
  const apply = (fix) => onApply?.(fix, q);
  const chipAdd = (e, action) => can(action) && (
    <button key={e.skill_id} type="button" className="chip-btn" title={e.why?.join(" · ") || e.note}
            onClick={() => apply({ action, skills: [{ skill_id: e.skill_id, name: e.name }] })}>+ {e.name}</button>);

  if (!q && !err) return <Card title={title}><div className="muted small">{busy ? "Checking…" : "Fill in the role and skills to check the JD."}</div></Card>;
  return (
    <Card title={<>{title} {busy && <span className="muted small">checking…</span>}</>} className="jdq" actions={q && q.score != null && (
      <span className={`jdq-score jdq-${VERDICT[q.verdict]}`} title="100 minus points for each issue">{q.score}<small>/100</small></span>)}>
      <ErrorBox error={err} />
      {q && (
        <>
          <div className="small muted">
            {q.role_family_name ? <>Checked against <b>{q.role_family_name}</b> roles</> : "Role not recognised yet"}
            {q.typical_mandatory?.yours ? ` · ${q.typical_mandatory.yours} mandatory skill${q.typical_mandatory.yours > 1 ? "s" : ""} (usual ${q.typical_mandatory.median})` : ""}
            {q.verdict && q.verdict !== "incomplete" && <> · <Badge tone={VERDICT[q.verdict]}>{q.verdict}</Badge></>}
          </div>
          {q.issues.length === 0 && q.verdict !== "incomplete" && <div className="callout callout-green">No issues — this looks like a well-formed JD for the role.</div>}
          <ul className="jdq-issues">
            {q.issues.map((i, n) => (
              <li key={n} className={`sev-${i.severity}`}>
                <span className={`sev badge-${SEV[i.severity][0]}`}>{SEV[i.severity][1]}</span>
                <div>{i.message}
                  {i.fix && can(i.fix.action) && i.fix.skills?.length > 0 && (
                    <div><button type="button" className="btn btn-link" onClick={() => apply(i.fix)}>
                      {FIX_LABEL[i.fix.action]}{i.fix.skills.length ? `: ${i.fix.skills.map((s) => s.name).join(", ")}` : ""}</button></div>)}
                </div>
              </li>))}
          </ul>
          {!compact && q.suggested_mandatory?.length > 0 && (
            <div className="jdq-sugg"><div className="small"><b>Usually required for this role</b></div>
              <div className="chips">{q.suggested_mandatory.map((e) => chipAdd(e, "add_mandatory") || <span key={e.skill_id} className="chip" title={e.why.join(" · ")}>{e.name}</span>)}</div></div>)}
          {!compact && q.suggested_nice?.length > 0 && (
            <div className="jdq-sugg"><div className="small"><b>Often good-to-have</b></div>
              <div className="chips">{q.suggested_nice.map((e) => chipAdd(e, "add_nice") || <span key={e.skill_id} className="chip" title={e.why.join(" · ")}>{e.name}</span>)}</div></div>)}
          {q.verdict !== "incomplete" && aiOn && ai?.available !== false && (
            <div className="jdq-ai">
              {!ai ? <button type="button" className="btn btn-ghost btn-sm" disabled={aiBusy} onClick={review}>
                {aiBusy ? "Asking AI…" : "Ask AI to review the skills"}</button> : (
                <div className="jdq-ai-box">
                  <div className="small"><b>AI review</b> <span className="ai-tag">AI</span></div>
                  {ai.missing_must_have.length > 0 && <div className="small">Should be mandatory:{" "}
                    {ai.missing_must_have.map((s) => can("add_mandatory") ? chipAdd(s, "add_mandatory") : <span key={s.skill_id} className="chip" title={s.note}>{s.name}</span>)}</div>}
                  {ai.questionable.length > 0 && <div className="small">Questionable as mandatory:{" "}
                    {ai.questionable.map((s) => <span key={s.skill_id} className="chip chip-warn" title={s.note}>{s.name}
                      {can("move_to_nice") && <button type="button" title="Move to good-to-have" onClick={() => apply({ action: "move_to_nice", skills: [s] })}>↓</button>}</span>)}</div>}
                  {ai.add_nice.length > 0 && <div className="small">Good-to-have ideas:{" "}
                    {ai.add_nice.map((s) => can("add_nice") ? chipAdd(s, "add_nice") : <span key={s.skill_id} className="chip" title={s.note}>{s.name}</span>)}</div>}
                  {ai.notes.map((n, k) => <div key={k} className="small muted">• {n}</div>)}
                  {!ai.missing_must_have.length && !ai.questionable.length && !ai.add_nice.length && !ai.notes.length &&
                    <div className="small muted">The AI agrees with the skills as entered.</div>}
                </div>)}
            </div>)}
          {children}
        </>
      )}
    </Card>
  );
}

/** Apply a JD-quality fix to the form's { mandatory: [{skill, min_proficiency}], nice: [name] } state. */
export function applyFixToForm(state, fix, q) {
  const inputs = (name) => new Set([name.toLowerCase(), ...(q?.entered || []).filter((e) => e.name === name).map((e) => e.input.toLowerCase())]);
  let mandatory = state.mandatory.filter((m) => m.skill.trim());
  let nice = [...state.nice];
  for (const s of fix.skills || []) {
    const keys = inputs(s.name);
    const inM = mandatory.some((m) => keys.has(m.skill.toLowerCase()));
    const inN = nice.some((n) => keys.has(n.toLowerCase()));
    if (fix.action === "add_mandatory" || fix.action === "make_mandatory") {
      nice = nice.filter((n) => !keys.has(n.toLowerCase()));
      if (!inM) mandatory = [...mandatory, { skill: s.name, min_proficiency: 3 }];
    } else if (fix.action === "add_nice") {
      if (!inM && !inN) nice = [...nice, s.name];
    } else if (fix.action === "move_to_nice") {
      mandatory = mandatory.filter((m) => !keys.has(m.skill.toLowerCase()));
      if (!inN) nice = [...nice, s.name];
    } else if (fix.action === "set_level") {
      mandatory = mandatory.map((m) => (keys.has(m.skill.toLowerCase()) ? { ...m, min_proficiency: fix.level } : m));
    }
  }
  return { ...state, mandatory: mandatory.length ? mandatory : [{ skill: "", min_proficiency: 3 }], nice };
}
