import { useEffect, useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";

const ROLE = { manager: "Manager", hr: "HR", employee: "Employee", lead: "Lead" };

export default function Login() {
  const { user, login } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [demo, setDemo] = useState(null);
  const [backendDown, setBackendDown] = useState(false);

  useEffect(() => {
    let live = true, timer;
    const load = () => api("/api/auth/demo-users")
      .then((d) => { if (live) { setDemo(d); setBackendDown(false); } })
      .catch((e) => {
        if (!live) return;
        // 404 = demo mode switched off on purpose; anything else = the API can't be reached
        if (e.status !== 404) { setBackendDown(true); timer = setTimeout(load, 3000); }
      });
    load();
    return () => { live = false; clearTimeout(timer); };
  }, []);
  if (user) return <Navigate to="/" replace />;

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      nav("/");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-wrap">
      <aside className="login-aside">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round"><path d="M6 17l6-6 6 6M6 11l6-6 6 6" /></svg>
          </span>
          <span className="brand-word">Evolve<em>X</em></span>
        </div>
        <div className="login-statement">
          <h2>Close to a match is <em>not the end of the search.</em></h2>
          <p>Residency, skills and talent-to-demand matching in one place: see who is free, describe the role properly, and find the people who are ready or could be.</p>
        </div>
        <ul className="login-points">
          <li><span>01</span>Residency and availability, tracked across every project and account</li>
          <li><span>02</span>Job descriptions checked for the right skill combination</li>
          <li><span>03</span>Available employees matched, trained and upskilled</li>
        </ul>
      </aside>
      <main className="login-main">
      <form className="login" onSubmit={submit}>
        <h1>Sign in</h1>
        <p className="muted">Use your work account, or pick a demo account below.</p>
        <label>Email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></label>
        <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
        {error && <div className="error">{error}</div>}
        <button className="btn btn-primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        {backendDown && (
          <div className="error small">
            Can't reach the backend at <code>localhost:8000</code>, so sign-in and the demo accounts aren't available.
            Start it in a separate PowerShell window: <code>{"cd backend"}</code> (from the project folder) then{" "}
            <code>uvicorn app.main:app --reload --port 8000</code> (with the .venv activated). This page retries every 3 seconds.
          </div>
        )}
        {demo && (
          <div className="demo">
            <div className="small muted">Demo accounts (password <code>{demo.password}</code>) — click to fill</div>
            {demo.users.map((u) => (
              <button type="button" key={u.email} className="demo-user"
                      onClick={() => { setEmail(u.email); setPassword(demo.password); }}>
                <b>{ROLE[u.app_role] || u.app_role}</b> {u.name} <span className="muted">· {u.designation} · {u.ibu_id}</span>
              </button>
            ))}
          </div>
        )}
      </form>
      </main>
    </div>
  );
}
