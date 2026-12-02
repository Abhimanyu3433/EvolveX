import { useState } from "react";
import { api } from "../api";
import { Badge, Card, ErrorBox, Loading, useApi } from "../components/ui";

export default function SystemPage() {
  const health = useApi("/api/health");
  const runs = useApi("/api/admin/jobs", { limit: 15 });
  const chat = useApi("/api/chat/demand/status");
  const sem = useApi("/api/semantic/status");
  const car = useApi("/api/careers/status");
  const [carBusy, setCarBusy] = useState(false);
  const retrain = async () => {
    setCarBusy(true); setErr(null);
    try { await api("/api/admin/careers/build", { method: "POST" }); car.reload(); } catch (e) { setErr(e); } finally { setCarBusy(false); }
  };
  const [semBusy, setSemBusy] = useState(false);
  const rebuild = async () => {
    setSemBusy(true); setErr(null);
    try { await api("/api/admin/semantic/build", { method: "POST" }); sem.reload(); } catch (e) { setErr(e); } finally { setSemBusy(false); }
  };
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const runNow = async () => {
    setBusy(true); setErr(null);
    try { await api("/api/admin/jobs/nightly", { method: "POST" }); runs.reload(); health.reload(); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const h = health.data;
  return (
    <div className="page">
      <div className="page-head">
        <div><h1>System</h1><p className="muted">Nightly maintenance and environment</p></div>
        <button className="btn btn-primary" onClick={runNow} disabled={busy}>{busy ? "Running (~20 s)…" : "Run nightly job now"}</button>
      </div>
      <ErrorBox error={err || runs.error} />
      {h && (
        <Card title="Environment">
          <div className="grid-3">
            <div><div className="muted small">Version</div><b>{h.version}</b></div>
            <div><div className="muted small">Data as of</div><b>{h.as_of}</b></div>
            <div><div className="muted small">Employees</div><b>{h.employees}</b></div>
            <div><div className="muted small">Nightly schedule</div><b>{h.nightly_at}</b></div>
            <div><div className="muted small">Last nightly run</div><b>{h.last_nightly_run || "never"}</b></div>
            <div><div className="muted small">Demand assistant</div><b>{chat.data ? (chat.data.mode === "gemini" ? "AI" : "Built-in") : "…"}</b></div>
          </div>
          <p className="small muted">Database: <code>{h.db}</code></p>
        </Card>
      )}
      {sem.data && (
        <Card title="Semantic matching" actions={<button className="btn btn-ghost btn-sm" disabled={semBusy || sem.data.building} onClick={rebuild}>
          {sem.data.building ? "Building…" : semBusy ? "Starting…" : "Rebuild profile index"}</button>}>
          <div className="grid-3">
            <div><div className="muted small">Backend</div><b>{sem.data.backend === "transformer" ? "Meaning-based" : sem.data.backend === "tfidf" ? "Word-based" : "Off"}</b></div>
            <div><div className="muted small">Profiles indexed</div><b>{sem.data.ready && sem.data.profiles != null ? Number(sem.data.profiles).toLocaleString("en-IN") : sem.data.building ? "building…" : "not built yet"}</b>
              {sem.data.built_on && <div className="small muted">built {sem.data.built_on} · {sem.data.recomputed} embedded · {sem.data.seconds}s</div>}</div>
            <div><div className="muted small">Talent search</div><b>{sem.data.search === "transformer + keywords" ? "Meaning + skill names"
              : sem.data.search === "tfidf + keywords" ? "Words + skill names" : "Meaning only"}</b>
              <div className="small muted">{Math.round(100 * (1 - sem.data.keyword_weight))}% meaning · {Math.round(100 * sem.data.keyword_weight)}% skill names</div></div>
            <div><div className="muted small">Effect on matching</div><b>±{sem.data.points} points</b>
              <div className="small muted">re-orders similar skill scores; labels unchanged</div></div>
          </div>
          {sem.data.error && <div className="error small">{sem.data.error}</div>}
          {!sem.data.transformer_installed && <p className="small muted">For meaning-based matching: <code>pip install -r requirements-ml.txt</code> in
            the backend venv, then restart. The first build downloads the search model (~90 MB) and indexes all profiles (a few minutes).</p>}
        </Card>
      )}
      {car.data && <CareersCard c={car.data} busy={carBusy} onRetrain={retrain} />}
      <Card title="Job runs">
        {runs.loading && !runs.data ? <Loading /> : runs.data && (
          <table className="table">
            <thead><tr><th>Started (UTC)</th><th>By</th><th className="num">Seconds</th><th>Status</th><th>Details</th></tr></thead>
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.id}>
                  <td className="small">{r.started_on.replace("T", " ").slice(0, 19)}</td><td className="small">{r.triggered_by}</td>
                  <td className="num">{r.seconds}</td><td><Badge tone={r.status === "ok" ? "green" : "amber"}>{r.status}</Badge></td>
                  <td className="small">{Object.entries(r.detail).map(([k, v]) => (
                    <div key={k}><b>{k}</b>: {v.error ? <span className="text-red">{v.error}</span> :
                      Object.entries(v).filter(([kk]) => kk !== "computed_on").map(([kk, vv]) => `${kk.replace(/_/g, " ").replace(/\bbench\b/g, "available")} ${vv}`).join(" · ")}</div>))}</td>
                </tr>))}
              {runs.data.length === 0 && <tr><td colSpan={5} className="muted">No runs yet.</td></tr>}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

const METHODS = ["popular", "role popular", "role + industry popular", "co-occurrence", "similar people", "rules", "GNN graph only", "GNN", "rules + GNN"];
const LABEL = { "GNN graph only": "career model (graph only)", GNN: "career model", "rules + GNN": "rules + career model" };

function CareersCard({ c, busy, onRetrain }) {
  const ev = c.evaluation;
  return (
    <Card title="Career-path model" actions={c.enabled && <button className="btn btn-ghost btn-sm" disabled={busy} onClick={onRetrain}>
      {busy ? "Training (~20 s)…" : "Retrain now"}</button>}>
      <div className="grid-3">
        <div><div className="muted small">Status</div><b>{!c.enabled ? "Off (EVOLVEX_CAREERS=off)" : c.state === "ready" ? "Ready" : c.state}</b>
          {c.trained_on && <div className="small muted">trained {c.trained_on.replace("T", " ")} · {c.seconds}s</div>}</div>
        <div><div className="muted small">Learned from</div><b>{c.examples != null ? `${Number(c.examples).toLocaleString("en-IN")} skill gains` : "—"}</b>
          {c.snapshots && <div className="small muted">{c.snapshots.length} yearly windows from {c.snapshots[c.snapshots.length - 1]}</div>}</div>
        <div><div className="muted small">Effect on upskilling</div><b>up to +{c.points} points</b>
          <div className="small muted">"fit by similar careers" — re-orders each person's list</div></div>
      </div>
      {c.error && <div className="error small">{c.error}</div>}
      {ev ? (
        <>
          <h4>Offline test: skills people actually gained in the 12 months after {ev.cut_off}</h4>
          <table className="table">
            <thead><tr><th>Method</th><th className="num">Recall@5</th><th className="num">Recall@10</th><th className="num">Hit@5</th><th className="num">NDCG@10</th></tr></thead>
            <tbody>{METHODS.filter((m) => ev.results[m]).map((m) => (
              <tr key={m} className={m === "GNN" ? "row-strong" : ""}><td>{m === "GNN" ? <b>{LABEL[m]}</b> : LABEL[m] || m}</td>
                {["recall@5", "recall@10", "hit@5", "ndcg@10"].map((k) => <td key={k} className="num">{ev.results[m][k]}</td>)}</tr>))}</tbody>
          </table>
          <p className="small muted">{Number(ev.test_people).toLocaleString("en-IN")} people, {ev.avg_gained} new skills each on average. The rules are
            built for company demand, not for predicting what people learn, so they score low on this test by design.</p>
        </>
      ) : <p className="small muted">Run <code>python -m app.eval_careers</code> in the backend folder to see how the model compares with simpler methods.</p>}
    </Card>
  );
}
