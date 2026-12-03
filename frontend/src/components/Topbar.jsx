import { useState } from "react";
import { Bell, ChevronDown, Menu, UserRound } from "lucide-react";
import { pageTitles } from "./Sidebar.jsx";

export default function Topbar({ activePage, connection, onNavigate, onMenuClick }) {
  const [profileOpen, setProfileOpen] = useState(false);
  const date = new Intl.DateTimeFormat("en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(new Date());
  const title = pageTitles[activePage] || "Energy intelligence";

  return (
    <header className="topbar">
      <div className="topbar-leading">
        <button className="mobile-menu" onClick={onMenuClick} aria-label="Open navigation">
          <Menu size={20} />
        </button>
        <div>
          <div className="breadcrumb">Campus energy <span>/</span> {title}</div>
          <h1>{title}</h1>
        </div>
      </div>
      <div className="topbar-right">
        <span className="topbar-date">{date}</span>
        <span className={`connection-pill connection-${connection}`}>
          <span className="status-dot" />
          {connection === "connected" ? "DATA CONNECTED" : connection === "loading" ? "CONNECTING" : "API OFFLINE"}
        </span>
        <button
          className="icon-button notification-button"
          onClick={() => onNavigate("alerts")}
          aria-label="View alerts and notifications"
          title="Alerts and notifications"
        >
          <Bell size={18} />
        </button>
        <div className="profile-wrap">
          <button
            className="profile-button"
            aria-expanded={profileOpen}
            onClick={() => setProfileOpen((value) => !value)}
          >
            <span className="profile-mark"><UserRound size={17} /></span>
            <span className="profile-copy"><strong>Admin</strong><small>Workspace</small></span>
            <ChevronDown size={14} />
          </button>
          {profileOpen ? (
            <div className="profile-menu">
              <p>Administrator workspace</p>
              <span>Authentication is not connected.</span>
              <button onClick={() => { onNavigate("settings"); setProfileOpen(false); }}>
                Admin settings
              </button>
            </div>
          ) : null}
        </div>
      </div>
    </header>
  );
}
