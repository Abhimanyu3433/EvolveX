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
  more: "M5 12h.01M12 12h.01M19 12h.01",
  bench: "M4 14h16M6 14v5M18 14v5M7 10h10v4H7z",
  allocated: "M4 7h16v12H4zM9 7V5h6v2",
  notice: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 8v4l3 2",
  rotation: "M4 12a8 8 0 0 1 14-5.3L20 9M20 4v5h-5M20 12a8 8 0 0 1-14 5.3L4 15M4 20v-5h5",
  chevron: "M6 9l6 6 6-6",
};

export const Icon = ({ name }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={PATHS[name]} />
  </svg>
);

// Sidebar per role. Manager (and lead) and HR share one layout; HR adds certification reviews.
// Employees get their own three sections. `match` decides which item is highlighted for a path.
const isCreate = (p) => /^\/demands\/(create|assistant|upload|new|email)$/.test(p);
function navItems(user) {
  const r = user.app_role;
  if (!["lead", "manager", "hr"].includes(r)) return [
    { to: "/me", label: "My profile", icon: "profile", match: (p) => p === "/me" },
    { to: "/me/demands", label: "Open job demands", icon: "demands" },
    { to: "/me/upskilling", label: "Self upskilling", icon: "upskilling" },
  ];
  return [
    { to: "/me", label: "My profile", icon: "profile", match: (p) => p === "/me" },
    { to: "/dashboard", label: "Residency dashboard", icon: "residency" },
    { key: "pool", label: "Employee pool", icon: "talent", also: (p) => p.startsWith("/employees/"), children: [
      { to: "/talent", label: "All", icon: "talent", match: (p) => p === "/talent" },
      { to: "/talent/available", label: "Available", icon: "bench" },
      { to: "/talent/allocated", label: "Allocated", icon: "allocated" },
      { to: "/talent/training", label: "In training", icon: "training" },
      { to: "/talent/notice", label: "On notice", icon: "notice" },
      { to: "/talent/rotation", label: "Rotation due (24 m+)", icon: "rotation" },
    ] },
    { to: "/demands", label: "Demand matching", icon: "approvals", match: (p) => (p === "/demands" || p.startsWith("/demands/")) && !isCreate(p) },
    { to: "/demands/create", label: "Create demand", icon: "form", match: isCreate },
    r === "hr" && { to: "/certifications", label: "Reviews", icon: "certs" },
    { key: "others", label: "Others", icon: "more", children: [
      { to: "/mailbox", label: "Email intake", icon: "mail" },
      { to: "/approvals", label: "Release approvals", icon: "approvals" },
      { to: "/system", label: "System", icon: "system" },
      { to: "/digest", label: "Weekly digest", icon: "digest" },
      { to: "/training", label: "Training planner", icon: "training" },
      { to: "/upskilling", label: "Upskilling advisor", icon: "upskilling" },
    ] },
  ].filter(Boolean);
}

const hits = (it, p) => (it.match ? it.match(p) : p === it.to || p.startsWith(it.to + "/"));

// Breadcrumb: detail pages get a readable name; everything else uses the highlighted item.
const DETAIL = [
  [/^\/employees\//, "Employee profile"],
  [/^\/demands\/assistant$/, "Describe it to the assistant"],
  [/^\/demands\/upload$/, "Upload a JD"],
  [/^\/demands\/new$/, "Fill in a form"],
  [/^\/demands\/email$/, "By email"],
  [/^\/demands\/(?!create$)[^/]+$/, "Demand detail"],
  [/^\/training\/new$/, "New training plan"],
  [/^\/training\/plans\//, "Training plan"],
];
function locate(pathname, items) {
  for (const it of items) {
    const kids = it.children || [it];
    const hit = kids.find((k) => hits(k, pathname));
    const detail = DETAIL.find(([re]) => re.test(pathname));
    if (!hit) {
      if (it.also?.(pathname)) return { group: it.label, label: detail ? detail[1] : "" };
      continue;
    }
    const group = it.children ? `${it.label} / ${hit.label}` : hit.label;
    return detail && detail[1] !== hit.label ? { group, label: detail[1] } : { group: it.children ? it.label : "", label: hit.label };
  }
  return { group: "", label: "" };
}

const initials = (name = "") => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();

export default function Layout() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const items = navItems(user);
  const here = locate(pathname, items);
  const activeGroup = items.find((it) => it.children && (it.children.some((k) => hits(k, pathname)) || it.also?.(pathname)))?.key;
  const [openGroups, setOpenGroups] = useState(() => new Set(activeGroup ? [activeGroup] : []));
  const toggle = (k) => setOpenGroups((g) => { const n = new Set(g); n.has(k) ? n.delete(k) : n.add(k); return n; });

  useEffect(() => {
    setOpen(false);
    if (activeGroup) setOpenGroups((g) => (g.has(activeGroup) ? g : new Set([...g, activeGroup])));
  }, [pathname, activeGroup]);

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
          <div className="nav-group">
            <div className="nav-label">{ROLE_LABEL[user.app_role]} workspace</div>
            {items.map((it) => it.children ? (
              <div key={it.key} className={`nav-sub ${openGroups.has(it.key) ? "open" : ""}`}>
                <button type="button" className={`nav-toggle ${activeGroup === it.key ? "has-active" : ""}`} aria-expanded={openGroups.has(it.key)}
                        onClick={() => toggle(it.key)}>
                  <Icon name={it.icon} />{it.label}<span className="nav-chevron"><Icon name="chevron" /></span>
                </button>
                {openGroups.has(it.key) && <div className="nav-children">
                  {it.children.map((k) => (
                    <NavLink key={k.to} to={k.to} className={() => (hits(k, pathname) ? "active" : "")}><Icon name={k.icon} />{k.label}</NavLink>
                  ))}
                </div>}
              </div>
            ) : (
              <NavLink key={it.to} to={it.to} className={() => (hits(it, pathname) ? "active" : "")}><Icon name={it.icon} />{it.label}</NavLink>
            ))}
          </div>
        </nav>
        <div className="sidebar-foot">Residency · skills · talent-to-demand</div>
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
