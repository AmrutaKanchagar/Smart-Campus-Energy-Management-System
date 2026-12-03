import { useEffect, useState } from "react";
import {
  Activity,
  Bell,
  Bot,
  Building2,
  CalendarDays,
  ChartNoAxesCombined,
  CircleDollarSign,
  Database,
  Download,
  Gauge,
  Lightbulb,
  LockKeyhole,
  Settings,
  ShieldAlert,
  Sun,
  Target,
  TrendingUp,
  Zap,
} from "lucide-react";
import ComingSoon from "../components/ComingSoon.jsx";
import EnergyChart from "../components/EnergyChart.jsx";
import PageHeader from "../components/PageHeader.jsx";
import { formatNumber, getRecords } from "../utils/energy.js";
import { fetchExperimentalForecast } from "../services/forecast.js";

export function BillsPage() {
  return (
    <>
      <PageHeader eyebrow="FINANCIAL ANALYSIS" title="Electricity bills" description="Bill totals and component breakdowns will be shown only after verified tariff and reconciliation logic is integrated." />
      <section className="panel empty-feature-panel">
        <div className="empty-feature-icon"><CircleDollarSign size={27} /></div>
        <span className="coming-label">AWAITING VERIFIED BILL LOGIC</span>
        <h2>Awaiting verified tariff and bill calculation integration.</h2>
        <p>The current dashboard API returns energy calculations, but no verified bill-component values or approved tariff schedule. Financial amounts are intentionally not estimated.</p>
      </section>
      <div className="coming-grid">
        {[
          ["Monthly bill trend", "Bill comparison by billing period.", "Requires verified bill values and a billing-period API."],
          ["Bill component breakdown", "Energy, fixed, tax and other charges.", "Requires source-backed bill component data."],
          ["Tariff analysis", "Review applicable tariff details.", "Requires an approved tariff source and effective dates."],
        ].map(([title, description, integration]) => <ComingSoon key={title} title={title} description={description} integration={integration} compact />)}
      </div>
    </>
  );
}

export function ForecastPage({ data }) {
  const historicalRecords = getRecords(data).filter(
    (record) => record.evidence_status === "unverified_actual" && record.net_kwh != null,
  );
  const [forecastResult, setForecastResult] = useState(null);
  const [forecastLoading, setForecastLoading] = useState(true);
  const [forecastError, setForecastError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    fetchExperimentalForecast(controller.signal)
      .then(setForecastResult)
      .catch((error) => {
        if (error.name !== "AbortError") setForecastError(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setForecastLoading(false);
      });
    return () => controller.abort();
  }, []);

  const report = forecastResult?.report;
  const future = report?.future_forecast;
  const selection = report?.selection;
  const metrics = selection ? report?.model_comparison?.[selection.model_name] : null;

  return (
    <>
      <PageHeader
        eyebrow="MACHINE LEARNING"
        title="AI forecasting"
        description="Experimental November 2026 estimate using eligible historical records. Not a production forecast."
      />
      <section className="panel forecast-panel">
        <div className="forecast-panel-head">
          <div>
            <span className="coming-label">EXPERIMENTAL — UNVERIFIED DATA</span>
            <h2>November 2026 consumption forecast</h2>
            <p>Net grid consumption · Not for operational or billing decisions.</p>
          </div>
        </div>

        {forecastLoading && <div className="empty-inline">Loading experimental forecast…</div>}
        {forecastError && (
          <div className="empty-inline" role="alert">
            Unable to load experimental forecast: {forecastError}
          </div>
        )}

        {future && (
          <>
            <div className="forecast-metrics">
              <div><span>November estimate</span><strong>{formatNumber(future.predicted_kwh)} kWh</strong></div>
              <div><span>Selected model</span><strong>{selection.model_name.replaceAll("_", " ")}</strong></div>
              <div><span>Training observations</span><strong>{formatNumber(future.training_observation_count)}</strong></div>
              <div><span>Evaluation predictions</span><strong>{formatNumber(metrics?.n_predictions ?? 0)}</strong></div>
              <div><span>Chronological MAE</span><strong>{metrics?.mae_kwh == null ? "Not available" : `${formatNumber(metrics.mae_kwh)} kWh`}</strong></div>
              <div><span>Chronological RMSE</span><strong>{metrics?.rmse_kwh == null ? "Not available" : `${formatNumber(metrics.rmse_kwh)} kWh`}</strong></div>
              <div><span>Chronological MAPE</span><strong>{metrics?.mape_percent == null ? "Not available" : `${formatNumber(metrics.mape_percent)}%`}</strong></div>
            </div>
            <div className="historical-forecast-block">
              <div className="panel-heading">
                <div>
                  <span className="eyebrow">MODEL SELECTION</span>
                  <h2>{selection.model_name.replaceAll("_", " ")}</h2>
                  <p>{selection.reason}</p>
                </div>
              </div>
              <p>Training history ends in {future.last_training_month}. Calendar gaps are not imputed.</p>
            </div>
          </>
        )}

        <div className="historical-forecast-block">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">SOURCE HISTORY</span>
              <h2>Historical net grid consumption</h2>
              <p>Unverified actual records · calculated values only; not a model forecast.</p>
            </div>
          </div>
          <EnergyChart records={historicalRecords} metric="net_kwh" metricLabel="Historical net grid consumption" height={225} />
        </div>
        <div className="empty-inline" role="note">
          This experimental result uses unverified records. It is not approved for operational decisions, electricity billing, or production deployment. No model artifact was saved and no database writes were performed.
        </div>
      </section>
    </>
  );
}

export function InsightsPage({ anomalies = false, data }) {
  const findings = Array.isArray(data?.validation_findings) ? data.validation_findings : [];
  const title = anomalies ? "Anomaly detection" : "Energy insights";
  const description = anomalies
    ? "No anomaly-detection endpoint is integrated; no operational anomaly alerts are claimed."
    : "Review validated data context and planned analysis capabilities.";
  return (
    <>
      <PageHeader eyebrow="ENERGY INTELLIGENCE" title={title} description={description} />
      {findings.length ? (
        <section className="panel section-panel">
          <div className="panel-heading"><div><span className="eyebrow">SOURCE VALIDATION</span><h2>Dataset findings</h2><p>These are validation findings, not energy anomalies.</p></div><ShieldAlert className="panel-icon" size={19} /></div>
          <div className="finding-list">
            {findings.slice(0, 8).map((finding, index) => {
              const label = typeof finding === "string" ? finding : finding.message || finding.finding || finding.code || "Validation finding";
              return <article className="finding-row" key={`${label}-${index}`}><span className="finding-number">{String(index + 1).padStart(2, "0")}</span><p>{label}</p><span className="finding-tag">DATA VALIDATION</span></article>;
            })}
          </div>
        </section>
      ) : <div className="empty-inline"><Activity size={18} /><span>No validation findings were returned by the API.</span></div>}
      <div className="coming-grid">
        {[
          ["Unusual consumption detection", "Identify unusual period-to-period changes with supporting evidence.", "Requires an anomaly detection service and approved thresholds."],
          ["Solar generation irregularities", "Flag unexpected solar generation changes.", "Requires validated solar history and a detection API."],
          ["Energy-saving recommendations", "Suggest actions grounded in validated campus data.", "Requires an approved recommendation engine."],
        ].map(([cardTitle, cardDescription, integration]) => <ComingSoon key={cardTitle} title={cardTitle} description={cardDescription} integration={integration} compact />)}
      </div>
    </>
  );
}

export function SimulatorPage({ data }) {
  const actualImports = getRecords(data)
    .filter((record) => record.evidence_status === "unverified_actual" && Number.isFinite(Number(record.import_kwh)) && record.import_kwh != null)
    .map((record) => Number(record.import_kwh));
  const baseline = actualImports.length
    ? actualImports.reduce((sum, value) => sum + value, 0) / actualImports.length
    : null;
  const [reduction, setReduction] = useState(10);
  const [baselineHours, setBaselineHours] = useState("");
  const [scenarioHours, setScenarioHours] = useState("");
  const hoursValid = Number(baselineHours) > 0 && Number(scenarioHours) >= 0;
  const scenario = baseline != null && hoursValid
    ? baseline * (Number(scenarioHours) / Number(baselineHours)) * (1 - Number(reduction) / 100)
    : null;
  const saved = scenario == null ? null : baseline - scenario;

  return (
    <>
      <PageHeader eyebrow="WHAT-IF ANALYSIS" title="Energy saving simulator" description="Explore a user-defined scenario based on the average historical grid import. Outputs are estimates, not actual savings." />
      <div className="simulator-layout">
        <section className="panel simulator-controls">
          <div className="panel-heading"><div><span className="eyebrow">SCENARIO ASSUMPTIONS</span><h2>Configure a scenario</h2><p>These inputs are not campus operating data and are not saved.</p></div><Gauge className="panel-icon" size={19} /></div>
          <label className="range-control"><span>Assumed consumption reduction <strong>{reduction}%</strong></span><input type="range" min="0" max="50" step="1" value={reduction} onChange={(event) => setReduction(Number(event.target.value))} /><small>Additional efficiency reduction assumption</small></label>
          <div className="input-pair">
            <label>Baseline operating hours<input type="number" min="0.1" max="24" step="0.5" placeholder="Enter hours" value={baselineHours} onChange={(event) => setBaselineHours(event.target.value)} /><small>Hours per day · assumed</small></label>
            <label>Scenario operating hours<input type="number" min="0" max="24" step="0.5" placeholder="Enter hours" value={scenarioHours} onChange={(event) => setScenarioHours(event.target.value)} /><small>Hours per day · assumed</small></label>
          </div>
          <div className="formula-note">Scenario grid import = average baseline grid import × (scenario hours ÷ baseline hours) × (1 − reduction assumption).</div>
        </section>
        <section className="panel scenario-result">
          <span className="eyebrow">SCENARIO ESTIMATE · NOT ACTUAL</span>
          <h2>Potential monthly change</h2>
          <div className="scenario-savings">{saved == null ? "—" : formatNumber(saved)} <small>kWh</small></div>
          <p>Estimated monthly grid-import reduction</p>
          <div className="scenario-breakdown">
            <div><span>Baseline grid import</span><strong>{baseline == null ? "—" : `${formatNumber(baseline)} kWh`}</strong></div>
            <div><span>Scenario grid import</span><strong>{scenario == null ? "Enter hours" : `${formatNumber(scenario)} kWh`}</strong></div>
            <div><span>Estimated reduction</span><strong>{saved == null ? "—" : `${formatNumber(baseline ? (saved / baseline) * 100 : 0)}%`}</strong></div>
            <div><span>Estimated cost savings</span><strong>Unavailable</strong></div>
          </div>
          <div className="scenario-disclaimer">Baseline uses the mean monthly grid import from unverified actual records ({actualImports.length} available periods). It does not represent total campus demand or guaranteed savings.</div>
        </section>
      </div>
    </>
  );
}

export function ComparisonPage() {
  return (
    <>
      <PageHeader eyebrow="MODEL EVALUATION" title="Actual vs predicted" description="Model performance comparison will become available when prediction and actual-record tracking are integrated." />
      <section className="panel empty-feature-panel">
        <div className="empty-feature-icon"><Target size={27} /></div><span className="coming-label">BACKEND INTEGRATION PENDING</span>
        <h2>Awaiting actual-vs-predicted backend integration.</h2>
        <p>Monthly actual and predicted values, error percentages, MAE, RMSE and performance trends are not available from the current API.</p>
      </section>
      <div className="forecast-metrics comparison-metrics">{["Actual monthly consumption", "Predicted consumption", "Difference", "Error percentage", "MAE", "RMSE"].map((item) => <div key={item}><span>{item}</span><strong>Not available</strong></div>)}</div>
    </>
  );
}

export function ReportsPage() {
  const reports = [
    ["Monthly energy report", "A summary of source energy records by month.", CalendarDays],
    ["Annual energy report", "Year-wise energy totals when supported by data.", ChartNoAxesCombined],
    ["Electricity bill report", "Verified bill and charge analysis.", CircleDollarSign],
    ["Solar energy report", "Source-backed solar generation analysis.", Sun],
    ["Anomaly report", "Detected anomalies with evidence and severity.", ShieldAlert],
    ["Energy savings report", "Scenario estimates or validated savings.", Lightbulb],
    ["Prediction report", "Model forecasts with evaluation and reliability.", TrendingUp],
  ];
  return (
    <>
      <PageHeader eyebrow="REPORT CENTER" title="Reports" description="Report templates are prepared for future generation APIs. Downloads are disabled until a matching endpoint is available." />
      <section className="panel report-filters">
        <label>Report period from<input type="date" disabled /></label>
        <label>Report period to<input type="date" disabled /></label>
        <span>Date selection will be enabled with report generation.</span>
      </section>
      <div className="report-grid">{reports.map(([title, description, Icon]) => <article className="report-card" key={title}><span className="report-icon"><Icon size={18} /></span><span className="coming-label">COMING SOON</span><h3>{title}</h3><p>{description}</p><button disabled className="button-secondary"><Download size={14} /> Coming Soon</button></article>)}</div>
    </>
  );
}

export function AlertsPage({ data }) {
  const STORAGE_KEY = "campus-energy-alert-threshold-kwh-v1";
  const ACK_KEY = "campus-energy-acknowledged-alerts-v1";

  const [thresholdInput, setThresholdInput] = useState(
    () => localStorage.getItem(STORAGE_KEY) || ""
  );
  const [savedThreshold, setSavedThreshold] = useState(
    () => localStorage.getItem(STORAGE_KEY) || ""
  );
  const [acknowledged, setAcknowledged] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(ACK_KEY) || "[]");
    } catch {
      return [];
    }
  });
  const [error, setError] = useState("");

  const records = getRecords(data);
  const threshold = Number(savedThreshold);

  const alerts =
    savedThreshold !== "" && Number.isFinite(threshold) && threshold > 0
      ? records
          .filter(
            (record) =>
              record.evidence_status === "unverified_actual" &&
              Number.isFinite(Number(record.net_kwh)) &&
              Number(record.net_kwh) > threshold
          )
          .map((record) => ({
            ...record,
            id: `${record.period_start}:${threshold}`,
          }))
          .sort(
            (a, b) =>
              new Date(b.period_start) - new Date(a.period_start)
          )
      : [];

  function saveThreshold() {
    const value = Number(thresholdInput);

    if (!Number.isFinite(value) || value <= 0) {
      setError("Enter a valid threshold greater than zero.");
      return;
    }

    localStorage.setItem(STORAGE_KEY, String(value));
    setSavedThreshold(String(value));
    setError("");
  }

  function acknowledgeAlert(id) {
    const updated = [...new Set([...acknowledged, id])];
    setAcknowledged(updated);
    localStorage.setItem(ACK_KEY, JSON.stringify(updated));
  }

  return (
    <>
      <PageHeader
        eyebrow="OPERATIONS"
        title="Alerts & notifications"
        description="Monitor monthly electricity consumption against your configured threshold."
      />

      <section className="panel section-panel threshold-panel">
        <div className="panel-heading">
          <div>
            <span className="eyebrow">ALERT CONFIGURATION</span>
            <h2>Monthly consumption threshold</h2>
            <p>Set the maximum monthly net grid consumption limit.</p>
          </div>
          <Settings className="panel-icon" size={19} />
        </div>

        <div className="threshold-fields">
          <label>
            Monthly consumption limit (kWh)
            <input
              type="number"
              min="0"
              step="any"
              placeholder="Enter kWh threshold"
              value={thresholdInput}
              onChange={(event) => setThresholdInput(event.target.value)}
            />
          </label>
          <button className="button-primary" onClick={saveThreshold}>
            Save threshold
          </button>
        </div>

        {error && <p role="alert">{error}</p>}

        <div className="notice-banner">
          <span className="notice-mark">i</span>
          <p>
            Settings and acknowledgements are stored only in this browser.
            These are in-dashboard checks, not secure administrator settings.
            No email or SMS notifications are sent.
          </p>
        </div>
      </section>

      <section className="panel alert-panel">
        <div className="panel-heading">
          <div>
            <span className="eyebrow">ALERT ACTIVITY</span>
            <h2>Consumption alert history</h2>
            <p>
              {savedThreshold
                ? `${alerts.length} monthly threshold crossing(s) found.`
                : "Set and save a threshold to evaluate monthly records."}
            </p>
          </div>
          <Bell className="panel-icon" size={19} />
        </div>

        <div className="table-scroll alert-table">
          <table>
            <thead>
              <tr>
                <th>Period</th>
                <th>Net consumption</th>
                <th>Threshold</th>
                <th>Evidence</th>
                <th>Severity</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {alerts.length === 0 ? (
                <tr>
                  <td colSpan="7" className="alert-empty-cell">
                    {savedThreshold
                      ? "No monthly threshold crossings found."
                      : "No alerts to display. Configure a threshold first."}
                  </td>
                </tr>
              ) : (
                alerts.map((alert) => {
                  const isAcknowledged = acknowledged.includes(alert.id);

                  return (
                    <tr key={alert.id}>
                      <td>
                        {new Date(`${alert.period_start}T00:00:00`).toLocaleDateString(
                          "en-IN",
                          { month: "short", year: "numeric" }
                        )}
                      </td>
                      <td>{formatNumber(alert.net_kwh)} kWh</td>
                      <td>{formatNumber(threshold)} kWh</td>
                      <td>Unverified actual</td>
                      <td>Warning</td>
                      <td>{isAcknowledged ? "Acknowledged" : "Active"}</td>
                      <td>
                        {!isAcknowledged && (
                          <button
                            className="button-secondary"
                            onClick={() => acknowledgeAlert(alert.id)}
                          >
                            Acknowledge
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

export function DataPage({ data }) {
  const records = getRecords(data);
  const sourcePath = data.source?.path;
  const sourceName = sourcePath ? sourcePath.split(/[\\/]/).pop() : "Source file not provided by API";
  const counts = data.summary?.evidence_status_counts || {};
  const validationFindings = Array.isArray(data.validation_findings) ? data.validation_findings : [];
  const warnings = records.reduce((sum, record) => sum + (Array.isArray(record.warnings) ? record.warnings.length : 0), 0);
  return (
    <>
      <PageHeader eyebrow="DATA GOVERNANCE" title="Data management" description="Read-only view of the college electricity dataset and current validation context." />
      <div className="data-summary-grid">
        <article className="panel data-fact"><span>Dataset</span><strong>College electricity source</strong><small>Single main meter · no building-level data</small></article>
        <article className="panel data-fact"><span>Source file</span><strong className="source-name">{sourceName}</strong><small>Sheet: {data.source?.sheet || "Not provided"}</small></article>
        <article className="panel data-fact"><span>Monthly records</span><strong>{formatNumber(data.summary?.record_count, 0)}</strong><small>Read from dashboard API</small></article>
        <article className="panel data-fact"><span>Last processed</span><strong>Not available</strong><small>The API does not return a processing timestamp</small></article>
      </div>
      <section className="panel section-panel">
        <div className="panel-heading"><div><span className="eyebrow">RECORD EVIDENCE</span><h2>Evidence status counts</h2><p>Actual and estimated records are reported separately.</p></div><Database className="panel-icon" size={19} /></div>
        <div className="evidence-count-grid">{[
          ["verified_actual", "Verified actual", "green"],
          ["unverified_actual", "Unverified actual", "amber"],
          ["estimated", "Estimated", "blue"],
          ["missing", "Missing", "muted"],
          ["rejected", "Rejected", "red"],
        ].map(([status, label, tone]) => <div className="evidence-count-card" key={status}><span className={`evidence-dot ${tone}`} /><span>{label}</span><strong>{formatNumber(counts[status] || 0, 0)}</strong></div>)}</div>
      </section>
      <section className="panel section-panel">
        <div className="panel-heading"><div><span className="eyebrow">QUALITY REVIEW</span><h2>Validation findings & warnings</h2><p>{validationFindings.length} validation findings · {warnings} calculation warnings</p></div><Activity className="panel-icon" size={19} /></div>
        <div className="unavailable-count">Unavailable field count <strong>{formatNumber(data.summary?.unavailable_field_count, 0)}</strong></div>
        {validationFindings.length ? <div className="finding-list">{validationFindings.slice(0, 12).map((finding, index) => {const text = typeof finding === "string" ? finding : finding.message || finding.finding || finding.code || "Validation finding"; return <article className="finding-row" key={`${text}-${index}`}><span className="finding-number">{index + 1}</span><p>{text}</p></article>;})}</div> : <div className="empty-inline"><ShieldAlert size={18} /><span>No validation findings were returned.</span></div>}
      </section>
      <div className="notice-banner"><span className="notice-mark">i</span><p>Dataset upload and write operations are not enabled: no upload endpoint is available. Production model training must use approved verified records.</p></div>
      <ComingSoon title="Dataset upload and validation" description="Upload an approved source file and inspect its validation preview before ingestion." integration="Requires a protected upload and validation-preview API." />
    </>
  );
}

export function SettingsPage() {
  const future = [
    ["IoT smart meter integration", "Connect approved smart-meter telemetry.", Building2, "Requires device registry, authentication and telemetry ingestion."],
    ["Real-time electricity monitoring", "View live grid measurements and operational status.", Activity, "Requires a streaming meter-data endpoint."],
    ["Building-wise energy monitoring", "Compare usage by instrumented building.", Building2, "Requires approved building submeter deployment and labeled readings."],
    ["Department consumption", "Analyze energy by department.", Database, "Requires validated department mappings and submeter data."],
    ["Smart energy control", "Manage connected energy-control devices.", Zap, "Requires secure device control and authorization."],
    ["Automated energy optimization", "Apply approved optimization schedules.", Gauge, "Requires validated optimization logic and control integration."],
    ["AI chatbot for energy queries", "Ask questions grounded in campus energy data.", Bot, "Requires a secure assistant service with source-grounded answers."],
    ["AI-powered recommendations", "Receive evidence-based energy recommendations.", Lightbulb, "Requires an approved recommendation engine."],
    ["Solar ROI analysis", "Evaluate solar investment scenarios.", Sun, "Requires verified capex, tariff, generation and operating data."],
    ["Battery storage recommendations", "Assess storage sizing and dispatch options.", Zap, "Requires load profiles, tariffs and battery constraints."],
    ["Campus expansion readiness", "Assess capacity needs for future campus growth.", Building2, "Requires approved expansion plans and electrical capacity data."],
    ["Automated model retraining", "Control model refresh and review lifecycle.", TrendingUp, "Requires a governed production model lifecycle service."],
    ["Role-based admin access", "Separate access by administrator role.", LockKeyhole, "Requires backend authentication and role-based authorization."],
  ];
  return (
    <>
      <PageHeader eyebrow="ADMINISTRATION" title="Admin settings" description="Workspace settings and future integrations are clearly separated from active capabilities." />
      <section className="panel settings-status">
        <span className="settings-avatar"><Settings size={19} /></span>
        <div><h2>Administrator workspace</h2><p>Authentication is not connected. No credentials are stored in this frontend.</p></div>
        <span className="coming-label">PREVIEW MODE</span>
      </section>
      <section className="panel login-preview">
        <div className="panel-heading"><div><span className="eyebrow">ADMIN ACCESS</span><h2>Administrator sign-in</h2><p>Authentication is not implemented; this form is a non-operational design preview.</p></div><LockKeyhole className="panel-icon" size={19} /></div>
        <div className="login-fields">
          <label>Email or username<input type="text" placeholder="Authentication unavailable" disabled /></label>
          <label>Password<input type="password" placeholder="Not connected" disabled /></label>
          <label className="remember-label"><input type="checkbox" disabled /> Remember me</label>
          <button className="button-primary" disabled>Sign in unavailable</button>
        </div>
      </section>
      <div className="settings-grid">
        <ComingSoon title="Profile information" description="Connect profile details to a secure admin account." integration="Requires authenticated user profile API." compact />
        <ComingSoon title="Password management" description="Manage account credentials securely." integration="Requires backend authentication and password management." compact />
        <ComingSoon title="System preferences" description="Configure platform preferences for an authenticated administrator." integration="Requires persistent preferences API." compact />
        <ComingSoon title="Alert thresholds" description="Set campus energy and monthly bill limits." integration="Requires a protected settings API and alert evaluation service." compact />
      </div>
      <PageHeader eyebrow="PLATFORM ROADMAP" title="Future integrations" description="These modules are planned and are not operational in this release." />
      <div className="future-grid">{future.map(([title, description, Icon, integration]) => <article className="future-card" key={title}><span className="future-icon"><Icon size={18} /></span><span className="coming-label">PLANNED</span><h3>{title}</h3><p>{description}</p><div className="integration-note">{integration}</div></article>)}</div>
      <div className="notice-banner"><span className="notice-mark">i</span><p>All future features require the listed backend and/or hardware integrations before they can be represented as active.</p></div>
    </>
  );
}
