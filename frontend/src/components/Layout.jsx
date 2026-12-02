import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth";

const ROLE_LABEL = { manager: "Manager", lead: "Lead", hr: "HR", employee: "Employee" };

// Simple inline stroke icons (no icon library), 24×24 grid.
const PATHS = {
  residency: "M4 20V10M10 20V4M16 20v-7M22 20H2",
  talent: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-5-5",
  demands: "M8 6h12M8 12h12M8 18h12M3.5 6h.01M3.5 12h.01M3.5 18h.01",
  assistant: "M4 5h16v11H9l-5 4V5zM8 9.5h8M8 12.5h5",
  form: "M6 3h9l4 4v14H6zM14 3v5h5M9 13h7M9 17h7",
  mail: "M3 6h18v12H3zM3 7l9 6 9-6",
  approvals: "M4 12.5 9 17.5 20 6.5",
  profile: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c1.2-4 4.3-6 8-6s6.8 2 8 6",
  digest: "M5 4h14v16H5zM9 8h6M9 12h6M9 16h4",
  certs: "M12 3l7 3v5c0 4.5-3 8.5-7 10-4-1.5-7-5.5-7-10V6l7-3zM9 12l2 2 4-4",
  training: "M3 9l9-5 9 5-9 5-9-5zM7 11.5V16c0 1.5 2.5 3 5 3s5-1.5 5-3v-4.5",
  upskilling: "M4 19 10 13l4 4 6-8M15 9h5v5",
  system: "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z",
  menu: "M4 7h16M4 12h16M4 17h16",
  out: "M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10",
};

export const Icon = ({ name }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={PATHS[name]} />
  </svg>
);

// Same links and the same role rules as before, grouped by what people come to do.
function navGroups(user, isPrivileged) {
  const r = user.app_role;
  return [
    { label: "Overview", items: [
      isPrivileged && { to: "/dashboard", label: "Residency dashboard", icon: "residency" },
      isPrivileged && { to: "/talent", label: "Talent explorer", icon: "talent" },
    ] },
    { label: "Demands", items: [
      isPrivileged && { to: "/demands", label: "Demands", icon: "demands", end: true },
      isPrivileged && { to: "/demands/assistant", label: "Demand assistant", icon: "assistant" },
      isPrivileged && { to: "/demands/new", label: "Raise demand (form)", icon: "form" },
      isPrivileged && { to: "/mailbox", label: "Email intake", icon: "mail" },
      ["lead", "manager"].includes(r) && { to: "/approvals", label: "Release approvals", icon: "approvals" },
    ] },
    { label: "Development", items: [
      isPrivileged && { to: "/training", label: "Training planner", icon: "training" },
      isPrivileged && { to: "/upskilling", label: "Upskilling advisor", icon: "upskilling" },
      r === "hr" && { to: "/certifications", label: "Certification reviews", icon: "certs" },
    ] },
    { label: "My workspace", items: [
      { to: "/me", label: "My profile", icon: "profile" },
      { to: "/digest", label: "Weekly digest", icon: "digest" },
    ] },
    { label: "Admin", items: [
      ["manager", "hr"].includes(r) && { to: "/system", label: "System", icon: "system" },
    ] },
  ].map((g) => ({ ...g, items: g.items.filter(Boolean) })).filter((g) => g.items.length);
}

// Where am I? Detail routes borrow their parent's group.
const DETAIL = [
  [/^\/employees\//, "Talent", "Employee profile"],
  [/^\/demands\/(?!new$|assistant$)[^/]+$/, "Demands", "Demand detail"],
  [/^\/training\/new$/, "Development", "New training plan"],
  [/^\/training\/plans\//, "Development", "Training plan"],
];
function locate(pathname, groups) {
  for (const [re, group, label] of DETAIL) if (re.test(pathname)) return { group, label };
  let best = null;
  for (const g of groups) for (const it of g.items) {
    const hit = it.end ? pathname === it.to : pathname === it.to || pathname.startsWith(it.to + "/");
    if (hit && (!best || it.to.length > best.to.length)) best = { ...it, group: g.label };
  }
  return best ? { group: best.group, label: best.label } : { group: "", label: "" };
}

const initials = (name = "") => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();

export default function Layout() {
  const { user, logout, isPrivileged } = useAuth();
  const nav = useNavigate();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const groups = navGroups(user, isPrivileged);
  const here = locate(pathname, groups);

  useEffect(() => { setOpen(false); }, [pathname]);

  return (
    <div className={`shell ${open ? "nav-open" : ""}`}>
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round"><path d="M6 17l6-6 6 6M6 11l6-6 6 6" /></svg>
          </span>
          <span className="brand-word">Evolve<em>X</em></span>
        </div>
        <nav>
          {groups.map((g) => (
            <div className="nav-group" key={g.label}>
              <div className="nav-label">{g.label}</div>
              {g.items.map((it) => (
                <NavLink key={it.to} to={it.to} end={it.end}><Icon name={it.icon} />{it.label}</NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">Residency · skills · bench-to-demand</div>
      </aside>
      <div className="scrim" onClick={() => setOpen(false)} />
      <div className="main">
        <header className="topbar">
          <div className="crumbs">
            <button className="menu-btn" aria-label="Open navigation" onClick={() => setOpen(true)}><Icon name="menu" /></button>
            {here.group && <><span className="crumb-group">{here.group}</span><span className="sep">/</span></>}
            <b>{here.label}</b>
          </div>
          <div className="user">
            <div>
              <div className="user-name">{user.name}</div>
              <div className="muted small">{user.designation} · {user.ibu_id} · <span className="role-tag">{ROLE_LABEL[user.app_role]}</span></div>
            </div>
            <span className="user-avatar" title={`${user.name} · ${ROLE_LABEL[user.app_role]}`}>{initials(user.name)}</span>
            <button className="btn btn-ghost btn-sm" onClick={() => { logout(); nav("/login"); }}>Sign out</button>
          </div>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
