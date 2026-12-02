import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import CvViewer from "../components/CvViewer";
import ProfileView from "../components/ProfileView";
import ResumeUpload from "../components/ResumeUpload";
import { Badge, Card, ErrorBox, Loading, fmtDate, useApi } from "../components/ui";

const TABS = [
  ["details", "Personal details"],
  ["skills", "Skills"],
  ["resume", "Résumé upload"],
  ["certs", "Certifications upload"],
];

export default function MyProfile() {
  const { data, loading, error, reload } = useApi("/api/me/profile");
  const [params, setParams] = useSearchParams();
  const tab = TABS.some(([k]) => k === params.get("tab")) ? params.get("tab") : "details";
  const go = (k) => setParams(k === "details" ? {} : { tab: k }, { replace: true });
  const [certPrefill, setCertPrefill] = useState(null);
  const [cv, setCv] = useState(false);

  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const pendingCerts = data.certifications.filter((c) => c.verification_status === "pending").length;

  return (
    <div className="page">
      <div className="page-head">
        <div><h1>My profile</h1>
          <p className="muted">Keep it current: managers see these skills and your CV when they match people to demands, and verified skills rank higher.</p></div>
        <button className="btn btn-ghost" onClick={() => setCv(true)}>See my CV as managers see it</button>
      </div>
      <div className="tabs page-tabs">
        {TABS.map(([k, l]) => (
          <button key={k} className={`tab ${tab === k ? "active" : ""}`} onClick={() => go(k)}>
            {l}{k === "skills" && <span className="muted"> {data.skills.length}</span>}
            {k === "certs" && <span className="muted"> {data.certifications.length}</span>}
            {k === "resume" && data.resume && <span className="tick"> ✓</span>}
          </button>))}
      </div>

      {tab === "details" && <ProfileView p={data} sections={["head", "residency", "projects", "training"]} />}

      {tab === "skills" && <ProfileView p={data} editable onChanged={reload} sections={["skills"]} />}

      {tab === "resume" && (
        <>
          <Card title="Résumé on file">
            {data.resume ? (
              <div className="resume-meta">
                <span className="pdf-icon">{data.resume.kind === "docx" ? "DOC" : "PDF"}</span>
                <b>{data.resume.name}</b>
                <span className="muted small">{data.resume.pages ? `${data.resume.pages} page${data.resume.pages > 1 ? "s" : ""} · ` : ""}
                  uploaded {fmtDate(data.resume.uploaded_on.slice(0, 10))}</span>
                <button className="btn btn-link" onClick={() => setCv(true)}>View</button>
              </div>
            ) : <p className="muted small">No résumé uploaded yet. Managers see a CV generated from your profile until you upload one.</p>}
          </Card>
          <ResumeUpload onApplied={reload} onUploaded={reload}
                        onAddCert={(c) => { setCertPrefill({ ...c, at: Date.now() }); go("certs"); }} />
        </>)}

      {tab === "certs" && (
        <>
          {pendingCerts > 0 && <div className="callout callout-blue">
            <Badge tone="amber">{pendingCerts} pending</Badge> HR checks each certificate against its proof before it counts as verified.</div>}
          <ProfileView p={data} editable onChanged={reload} certPrefill={certPrefill} sections={["certs"]} />
        </>)}

      {cv && <CvViewer empId={data.emp_id} onClose={() => setCv(false)} />}
    </div>
  );
}
