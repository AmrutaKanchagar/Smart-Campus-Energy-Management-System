import {
  Activity,
  Bell,
  Bot,
  ChartNoAxesCombined,
  ChevronRight,
  CircleDollarSign,
  Database,
  Gauge,
  LayoutDashboard,
  Lightbulb,
  Settings,
  Sun,
  Target,
  TrendingUp,
  X,
  Zap,
} from "lucide-react";

const navigation = [
  {
    heading: "WORKSPACE",
    items: [
      { id: "overview", label: "Overview", icon: LayoutDashboard },
      { id: "consumption", label: "Energy consumption", icon: ChartNoAxesCombined },
      { id: "bills", label: "Electricity bills", icon: CircleDollarSign },
      { id: "solar", label: "Solar energy", icon: Sun },
      { id: "forecast", label: "AI forecasting", icon: TrendingUp },
      { id: "insights", label: "Energy insights", icon: Lightbulb },
      { id: "anomalies", label: "Anomaly detection", icon: Activity },
      { id: "simulator", label: "Energy saving simulator", icon: Gauge },
      { id: "comparison", label: "Actual vs predicted", icon: Target },
    ],
  },
  {
    heading: "MANAGEMENT",
    items: [
      { id: "reports", label: "Reports", icon: ChartNoAxesCombined },
      { id: "alerts", label: "Alerts & notifications", icon: Bell },
      { id: "data", label: "Data management", icon: Database },
      { id: "settings", label: "Admin settings", icon: Settings },
    ],
  },
];

export const pageTitles = Object.fromEntries(
  navigation.flatMap((group) => group.items.map(({ id, label }) => [id, label])),
);

export default function Sidebar({ activePage, onNavigate, open, onClose }) {
  return (
    <>
      {open ? (
        <button
          className="sidebar-backdrop"
          aria-label="Close navigation menu"
          onClick={onClose}
        />
      ) : null}
      <aside className={`sidebar${open ? " sidebar-open" : ""}`}>
        <div className="brand">
          <div className="brand-mark"><Zap size={21} fill="currentColor" /></div>
          <div className="brand-copy">
            <strong>Campus<span>Energy</span></strong>
            <small>INTELLIGENCE PLATFORM</small>
          </div>
          <button className="sidebar-close" onClick={onClose} aria-label="Close menu">
            <X size={19} />
          </button>
        </div>

        <div className="sidebar-caption">CAMPUS OPERATIONS</div>
        <nav className="side-nav" aria-label="Main navigation">
          {navigation.map((group) => (
            <div className="nav-group" key={group.heading}>
              <div className="nav-heading">{group.heading}</div>
              {group.items.map(({ id, label, icon: Icon }) => (
                <button
                  type="button"
                  className={`nav-link${activePage === id ? " active" : ""}`}
                  key={id}
                  onClick={() => onNavigate(id)}
                  aria-current={activePage === id ? "page" : undefined}
                >
                  <Icon size={17} aria-hidden="true" />
                  <span>{label}</span>
                  {activePage === id ? <ChevronRight className="nav-current" size={14} /> : null}
                </button>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="sidebar-promo">
            <span className="promo-orb"><Bot size={17} /></span>
            <strong>Campus intelligence</strong>
            <p>Evidence-led insights for a more efficient campus.</p>
            <span className="promo-tag">PLATFORM PREVIEW</span>
          </div>
          <div className="system-status">
            <span className="status-dot" />
            <div><strong>Overview API</strong><small>Connection status shown above</small></div>
          </div>
          <div className="sidebar-footer">SMART CAMPUS ENERGY · 2026</div>
        </div>
      </aside>
    </>
  );
}
