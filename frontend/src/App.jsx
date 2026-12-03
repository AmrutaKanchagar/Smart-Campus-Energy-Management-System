
import { useEffect, useState } from "react";
import { AlertCircle, RefreshCw, Zap } from "lucide-react";
import Sidebar from "./components/Sidebar.jsx";
import Topbar from "./components/Topbar.jsx";
import OverviewPage from "./pages/OverviewPage.jsx";
import ConsumptionPage from "./pages/ConsumptionPage.jsx";
import SolarPage from "./pages/SolarPage.jsx";
import {
  AlertsPage,
  BillsPage,
  ComparisonPage,
  DataPage,
  ForecastPage,
  InsightsPage,
  ReportsPage,
  SettingsPage,
  SimulatorPage,
} from "./pages/UtilityPages.jsx";
import { fetchDashboardOverview } from "./services/dashboard.js";

function LoadingState() {
  return (
    <main className="screen-state">
      <div className="state-brand">
        <Zap size={18} fill="currentColor" />
        Campus<span>Energy</span>
      </div>
      <div className="loader" />
      <h1>Preparing your energy overview</h1>
      <p>Connecting to the read-only campus dashboard API…</p>
    </main>
  );
}

function ErrorState({ error, onRetry }) {
  return (
    <main className="screen-state">
      <div className="error-state-icon">
        <AlertCircle size={23} />
      </div>
      <span className="eyebrow">CONNECTION ISSUE</span>
      <h1>Dashboard data unavailable</h1>
      <p>{error}</p>
      <p className="error-hint">
        Check that the Flask backend is running and the overview API is reachable.
      </p>
      <button className="button-primary" onClick={onRetry}>
        <RefreshCw size={15} /> Try again
      </button>
    </main>
  );
}

function CurrentPage({ page, data, onNavigate }) {
  switch (page) {
    case "consumption":
      return <ConsumptionPage data={data} />;

    case "bills":
      return <BillsPage />;

    case "solar":
      return <SolarPage data={data} />;

    case "forecast":
      return <ForecastPage data={data} />;

    case "insights":
      return <InsightsPage data={data} />;

    case "anomalies":
      return <InsightsPage anomalies data={data} />;

    case "simulator":
      return <SimulatorPage data={data} />;

    case "comparison":
      return <ComparisonPage />;

    case "reports":
      return <ReportsPage />;

    case "alerts":
      return <AlertsPage data={data} />;

    case "data":
      return <DataPage data={data} />;

    case "settings":
      return <SettingsPage />;

    case "overview":
    default:
      return <OverviewPage data={data} onNavigate={onNavigate} />;
  }
}

function App() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retryCount, setRetryCount] = useState(0);
  const [activePage, setActivePage] = useState("overview");
  const [sidebarOpen, setSidebarOpen] = useState(false);

  useEffect(() => {
    const controller = new AbortController();

    setLoading(true);
    setError("");

    fetchDashboardOverview(controller.signal)
      .then(setData)
      .catch((cause) => {
        if (cause.name !== "AbortError") {
          setError(cause.message);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [retryCount]);

  const navigate = (page) => {
    setActivePage(page);
    setSidebarOpen(false);
  };

  if (loading) return <LoadingState />;

  if (error || !data) {
    return (
      <ErrorState
        error={error || "The API did not return dashboard data."}
        onRetry={() => setRetryCount((count) => count + 1)}
      />
    );
  }

  return (
    <div className="app-shell">
      <Sidebar
        activePage={activePage}
        onNavigate={navigate}
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
      />

      <main className="main-content">
        <Topbar
          activePage={activePage}
          connection="connected"
          onNavigate={navigate}
          onMenuClick={() => setSidebarOpen(true)}
        />

        <div className="page-content">
          <CurrentPage
            page={activePage}
            data={data}
            onNavigate={navigate}
          />

          <footer className="page-footer">
            <span>Smart Campus Energy Management System</span>
            <span>
              Read-only source · {data.source?.sheet || "Dataset sheet unavailable"}
            </span>
          </footer>
        </div>
      </main>
    </div>
  );
}

export default App;
