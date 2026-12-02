import { useEffect, useRef, useState } from "react";
import { apiBlob } from "../api";
import { ErrorBox, Loading, fmtDate, statusLabel, useApi } from "./ui";

const monthYear = (d) => (d ? new Date(d + "T00:00:00").toLocaleDateString("en-IN", { month: "short", year: "numeric" }) : "");
const LEVEL = ["", "Beginner", "Basic", "Working", "Advanced", "Expert"];
const GROUPS = [
  ["Technical skills", (s) => !["tool", "domain", "business", "methodology"].includes(s.type)],
  ["Tools", (s) => s.type === "tool"],
  ["Domain", (s) => s.type === "domain"],
  ["Methods & business", (s) => ["business", "methodology"].includes(s.type)],
];

function summary(p) {
  const top = p.skills.slice(0, 5).map((s) => s.name);
  const accounts = [...new Set(p.allocations.map((a) => a.account_name))];
  const now = p.allocations.find((a) => a.is_current);
  return `${p.designation} with ${p.total_exp_years} years of experience in ${p.role_family_name}` +
    (top.length ? `, strongest in ${top.slice(0, -1).join(", ")}${top.length > 1 ? " and " : ""}${top[top.length - 1]}` : "") + ". " +
    (accounts.length ? `Has delivered for ${accounts.length} client account${accounts.length > 1 ? "s" : ""}` +
      (now ? `, currently on ${now.project_name} for ${now.account_name}.` : ".") : "") +
    (p.status === "bench" ? " Available now." : "");
}

// The CV generated from the employee's EvolveX profile (always available).
function ProfileCv({ p }) {
  const verified = p.certifications.filter((c) => c.verification_status === "verified");
  const other = p.certifications.filter((c) => c.verification_status !== "verified");
  const courses = p.trainings.filter((t) => t.status === "completed");
  return (
    <article className="cv">
      <header className="cv-head">
        <div>
          <h2>{p.name}</h2>
          <div className="cv-role">{p.designation} · {p.grade}</div>
        </div>
        <div className="cv-contact small">
          <div>{p.email}</div>
          <div>{p.base_location}{p.open_to_relocate ? " · open to relocate" : ""}</div>
          <div>{p.emp_id} · {p.ibu_name}</div>
        </div>
      </header>

      <section><h3>Summary</h3><p>{summary(p)}</p></section>

      <section>
        <h3>Skills</h3>
        {GROUPS.map(([label, test]) => {
          const list = p.skills.filter(test);
          return list.length ? (
            <div key={label} className="cv-skills">
              <b>{label}</b>
              <span>{list.map((s) => `${s.name} (${LEVEL[s.proficiency]}${s.years_used ? `, ${Number(s.years_used).toFixed(1).replace(/\.0$/, "")} yrs` : ""}${s.verified ? " ✓" : ""})`).join(" · ")}</span>
            </div>) : null;
        })}
        <div className="muted small">✓ verified by project, training or certification history</div>
      </section>

      <section>
        <h3>Experience</h3>
        {p.allocations.length === 0 && <p className="muted">No project history yet.</p>}
        {p.allocations.map((a) => (
          <div key={a.allocation_id} className="cv-job">
            <div className="cv-job-head">
              <span><b>{a.role_on_project}</b> — {a.project_name}, {a.account_name}</span>
              <span className="cv-dates">{monthYear(a.start_date)} – {a.is_current ? "Present" : monthYear(a.end_date)}</span>
            </div>
            {a.work_description && <p>{a.work_description}</p>}
            {a.skills_used.length > 0 && <div className="muted small">Skills used: {a.skills_used.join(", ")}</div>}
          </div>
        ))}
        {p.exp_at_joining > 0 && <div className="cv-job muted small">Plus {p.exp_at_joining} years of experience before joining as {p.hired_as_role}.</div>}
      </section>

      {p.certifications.length > 0 && (
        <section>
          <h3>Certifications</h3>
          {[...verified, ...other].map((c) => (
            <div key={c.cert_id} className="cv-line">
              <span><b>{c.name}</b> — {c.issuer}{c.credential_id ? ` · ${c.credential_id}` : ""}</span>
              <span className="cv-dates">{monthYear(c.issued_on)}{c.verification_status !== "verified" ? ` · ${c.verification_status}` : ""}</span>
            </div>))}
        </section>)}

      {courses.length > 0 && (
        <section>
          <h3>Training</h3>
          {courses.map((t) => (
            <div key={t.enrollment_id} className="cv-line">
              <span>{t.title} <span className="muted">({t.level}, {t.mode})</span></span>
              <span className="cv-dates">{monthYear(t.end_date)}{t.assessment_score != null ? ` · score ${t.assessment_score}` : ""}</span>
            </div>))}
        </section>)}
      <footer className="muted small">Generated from the EvolveX profile on {fmtDate(new Date().toISOString().slice(0, 10))}.</footer>
    </article>
  );
}

// The employee's own uploaded résumé (PDF shown inline, Word offered as a download).
function UploadedResume({ p }) {
  const [url, setUrl] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let u = null;
    apiBlob(`/api/employees/${p.emp_id}/resume`).then((b) => { u = URL.createObjectURL(b); setUrl(u); }).catch(setError);
    return () => { if (u) URL.revokeObjectURL(u); };
  }, [p.emp_id, p.resume?.uploaded_on]);
  if (error) return <ErrorBox error={error} />;
  if (!url) return <Loading />;
  return p.resume.kind === "pdf" ? (
    <div className="cv-file">
      <div className="cv-file-bar small">
        <span className="pdf-icon">PDF</span> <b>{p.resume.name}</b>
        <a className="btn btn-ghost btn-sm" href={url} target="_blank" rel="noreferrer">Open in new tab</a>
        <a className="btn btn-ghost btn-sm" href={url} download={p.resume.name}>Download</a>
      </div>
      <iframe title="Uploaded résumé" src={url} />
    </div>) : (
    <div className="center">
      <p>This résumé is a Word file and can't be previewed here.</p>
      <a className="btn btn-primary" href={url} download={p.resume.name}>Download {p.resume.name}</a>
    </div>);
}

// "View CV" for any employee: the profile CV, plus their uploaded résumé when they have one.
export default function CvViewer({ empId, onClose }) {
  const { data: p, error } = useApi(`/api/employees/${empId}`);
  const [tab, setTab] = useState("profile");
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && close.current();
    window.addEventListener("keydown", esc);
    document.body.classList.add("cv-open");
    return () => { window.removeEventListener("keydown", esc); document.body.classList.remove("cv-open"); };
  }, []);
  useEffect(() => { if (p?.resume) setTab("resume"); }, [p?.resume]);
  return (
    <div className="modal-backdrop cv-backdrop" onClick={onClose}>
      <div className="modal cv-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="CV">
        <header className="modal-head">
          <div>
            <b>{p ? p.name : "CV"}</b>
            {p && <div className="muted small">{p.designation} · {p.total_exp_years} yrs · {statusLabel(p.status)}
              {p.resume ? ` · résumé uploaded ${fmtDate(p.resume.uploaded_on.slice(0, 10))}` : " · no résumé uploaded yet"}</div>}
          </div>
          <div className="modal-actions">
            {p && <div className="tabs">
              <button className={`tab ${tab === "resume" ? "active" : ""}`} disabled={!p.resume} onClick={() => setTab("resume")}
                      title={p.resume ? p.resume.name : "The employee hasn't uploaded a résumé"}>Uploaded résumé</button>
              <button className={`tab ${tab === "profile" ? "active" : ""}`} onClick={() => setTab("profile")}>Profile CV</button>
            </div>}
            {p && tab === "profile" && <button className="btn btn-ghost btn-sm" onClick={() => window.print()}>Print / PDF</button>}
            <button className="btn btn-ghost btn-sm" onClick={onClose}>Close</button>
          </div>
        </header>
        <ErrorBox error={error} />
        <div className={`modal-body ${tab === "profile" ? "cv-body" : ""}`}>
          {!p && !error && <Loading />}
          {p && (tab === "resume" && p.resume ? <UploadedResume p={p} /> : <ProfileCv p={p} />)}
        </div>
        {p && !p.resume && <div className="muted small">{p.name.split(" ")[0]} hasn't uploaded a résumé, so this CV is generated from the profile.</div>}
      </div>
    </div>
  );
}

// Small button used in tables: <ViewCvButton empId=… />
export function ViewCvButton({ empId, className = "btn btn-ghost btn-sm" }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={className} onClick={(e) => { e.stopPropagation(); setOpen(true); }}>View CV</button>
      {open && <CvViewer empId={empId} onClose={() => setOpen(false)} />}
    </>
  );
}
