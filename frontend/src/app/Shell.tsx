import type { ReactNode } from "react";
import { Route } from "../lib/router";
import { useRelay } from "../state/RelayProvider";
import { Icon } from "../ui/Icon";
import { Logo } from "../ui/Logo";

const NAV: { key: Route; label: string; icon: string }[] = [
  { key: "overview", label: "Overview", icon: "overview" },
  { key: "jobs", label: "Jobs", icon: "jobs" },
  { key: "schedules", label: "Schedules", icon: "schedules" },
];

export function Shell({ route, go, children }: { route: Route; go: (r: Route) => void; children: ReactNode }) {
  const { user, logout, live, metrics, schedules } = useRelay();
  const idx = NAV.findIndex((n) => n.key === route);
  const badge = (k: Route) => (k === "jobs" && metrics ? metrics.queue_depth + metrics.running : k === "schedules" && schedules ? schedules.filter((s) => s.enabled).length : 0);
  return (
    <div className="app">
      <aside className="side">
        <div className="brand"><Logo size={30} /><span>Relay</span></div>
        <nav aria-label="Main" style={{ ["--idx" as string]: idx }}>
          <i className="nav-pill" aria-hidden="true" />
          {NAV.map((n) => (
            <a key={n.key} href={`#/${n.key}`} aria-current={route === n.key ? "page" : undefined} onClick={(e) => { e.preventDefault(); go(n.key); }}>
              <Icon name={n.icon} /><span>{n.label}</span>{badge(n.key) > 0 && <em>{badge(n.key)}</em>}
            </a>
          ))}
        </nav>
        <div className="side-foot">
          <div className={`live ${live}`} role="status">
            <i /><span>{live === "live" ? "Live" : live === "connecting" ? "Connecting" : "Reconnecting"}</span>
            {metrics && <small>{metrics.pool.database === "postgresql" ? "PostgreSQL" : "SQLite"}</small>}
          </div>
          <div className="who"><span title={user.email}>{user.email}</span><button className="icon-btn" onClick={logout} aria-label="Sign out" title="Sign out"><Icon name="logout" size={16} /></button></div>
        </div>
      </aside>
      <main key={route}>{children}</main>
    </div>
  );
}
