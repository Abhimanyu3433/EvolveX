import UpskillRecs from "../components/UpskillRecs";
import { Badge, Card, fmtDate, useApi } from "../components/ui";

// The employee's own learning: what to learn next (and why), and the training they're booked on.
export default function SelfUpskilling() {
  const upcoming = useApi("/api/training/my");
  return (
    <div className="page">
      <div className="page-head">
        <div><h1>Self upskilling</h1>
          <p className="muted">What to learn next to get onto more projects, based on your skills, your role, open demand and the paths people with
            similar profiles have taken. Start a course and it's added to your training.</p></div>
      </div>
      {upcoming.data?.length > 0 && (
        <Card title="Your upcoming training">
          {upcoming.data.map((t) => (
            <div key={t.enrollment_id} className="res-line"><span>{fmtDate(t.start_date)} – {fmtDate(t.end_date)}</span>
              <b>{t.title}</b> <Badge tone="blue">{t.mode}</Badge>
              <span className="muted small">{t.status.replace("_", " ")}{t.plan_id ? ` · plan ${t.plan_id}` : ""}</span></div>))}
        </Card>
      )}
      <UpskillRecs editable onStarted={() => upcoming.reload()} />
    </div>
  );
}
