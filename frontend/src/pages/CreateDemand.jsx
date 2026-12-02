import { NavLink } from "react-router-dom";
import DemandAssistant from "./DemandAssistant";
import DemandForm from "./DemandForm";
import Mailbox from "./Mailbox";

// Every way to raise a demand, one tab each. Each tab keeps its own address so links (e.g. chat → form) still work.
const WAYS = [
  { key: "assistant", to: "/demands/assistant", label: "Describe it", hint: "Type the need in plain words or paste a JD; the assistant asks for anything missing." },
  { key: "upload", to: "/demands/upload", label: "Upload a JD", hint: "Upload a job-description PDF; it's read and turned into a demand." },
  { key: "form", to: "/demands/new", label: "Fill in a form", hint: "Every field in one structured form, with the JD check beside it." },
  { key: "email", to: "/demands/email", label: "By email", hint: "Email the demand inbox; the reply is the shortlist or the missing details." },
];

export default function CreateDemand({ mode }) {
  const way = WAYS.find((w) => w.key === mode) || WAYS[0];
  return (
    <div className="page">
      <div className="page-head">
        <div><h1>Create demand</h1>
          <p className="muted">Raise a demand whichever way suits you. Every route runs the same JD check, supply check and matching.</p></div>
      </div>
      <div className="create-ways">
        {WAYS.map((w) => (
          <NavLink key={w.key} to={w.to} className={() => `create-way ${w.key === way.key ? "active" : ""}`}>
            <b>{w.label}</b><span className="small">{w.hint}</span>
          </NavLink>))}
      </div>
      {way.key === "assistant" && <DemandAssistant key="chat" embedded />}
      {way.key === "upload" && <DemandAssistant key="upload" embedded uploadFirst />}
      {way.key === "form" && <DemandForm embedded />}
      {way.key === "email" && <Mailbox embedded />}
    </div>
  );
}
