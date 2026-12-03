import {
  Activity,
  ArrowDownRight,
  ArrowUpRight,
  Database,
  Leaf,
  ShieldCheck,
  Sun,
  Zap,
} from "lucide-react";
import ComingSoon from "../components/ComingSoon.jsx";
import EnergyChart from "../components/EnergyChart.jsx";
import MetricCard from "../components/MetricCard.jsx";
import PageHeader from "../components/PageHeader.jsx";
import RecordsTable from "../components/RecordsTable.jsx";
import {
  formatMonth,
  formatNumber,
  getEvidenceCount,
  getEvidenceTotals,
  getRecords,
} from "../utils/energy.js";

function dateRange(records) {
  const dates = records.map((record) => record.period_start).filter(Boolean).sort();
  return dates.length
    ? `${formatMonth(dates[0])} — ${formatMonth(dates[dates.length - 1])}`
    : "No source periods";
}

export default function OverviewPage({ data, onNavigate }) {
  const records = getRecords(data);
  const unverified = getEvidenceTotals(data, "unverified_actual");
  const recent = [...records]
    .sort((a, b) => (b.period_start || "").localeCompare(a.period_start || ""))
    .slice(0, 5);
  const findings = Array.isArray(data.validation_findings) ? data.validation_findings : [];
  const warningCount = records.reduce(
    (total, record) => total + (Array.isArray(record.warnings) ? record.warnings.length : 0),
    0,
  );
  const sheet = data.source?.sheet || "Source sheet not provided";

  return (
    <>
      {!records.length ? (
        <div className="notice-banner empty-data-banner">
          <span className="notice-mark">i</span>
          <p><strong>No monthly source records were returned.</strong> Energy totals and trends will appear when the overview API provides records.</p>
        </div>
      ) : null}
      <section className="welcome-strip">
        <div className="welcome-copy">
          <span className="eyebrow">SMART CAMPUS ENERGY MANAGEMENT</span>
          <h2>Welcome to Smart Campus Energy Intelligence</h2>
          <p>Monitor, analyze, forecast and optimize campus electricity consumption.</p>
          <div className="welcome-actions">
            <button className="button-primary" onClick={() => onNavigate("consumption")}>
              Explore consumption <ArrowUpRight size={16} />
            </button>
            <span className="welcome-proof"><ShieldCheck size={15} /> Evidence-led data</span>
          </div>
        </div>
        <div className="welcome-art" aria-hidden="true">
          <div className="art-ring art-ring-one" />
          <div className="art-ring art-ring-two" />
          <div className="art-bolt"><Zap size={42} fill="currentColor" /></div>
          <span className="art-spark art-spark-one">+</span>
          <span className="art-spark art-spark-two">·</span>
        </div>
      </section>

      <div className="section-block">
        <PageHeader
          eyebrow="LIVE FROM YOUR SOURCE DATA"
          title="Campus energy snapshot"
          description="Calculated totals are grouped by evidence status. Financial totals are withheld until verified."
          action={<span className="period-chip"><Activity size={14} /> {dateRange(records)}</span>}
        />
        <div className="metrics-grid">
          <MetricCard
            icon={Zap}
            label="Total grid import"
            value={formatNumber(unverified.import_kwh)}
            unit="kWh"
            evidence="Unverified actual"
            detail="Source meter calculations"
          />
          <MetricCard
            icon={ArrowDownRight}
            label="Net grid consumption"
            value={formatNumber(unverified.net_kwh)}
            unit="kWh"
            evidence="Calculated · unverified actual"
            detail="Import minus export"
          />
          <MetricCard
            icon={Sun}
            label="Solar energy generation"
            value={formatNumber(unverified.solar_kwh)}
            unit="kWh"
            evidence="Calculated · unverified actual"
            detail="Available source readings"
          />
          <MetricCard
            icon={ArrowUpRight}
            label="Grid export"
            value={formatNumber(unverified.export_kwh)}
            unit="kWh"
            evidence="Calculated · unverified actual"
            detail="Source meter calculations"
          />
        </div>
      </div>

      <div className="dashboard-grid">
        <section className="panel trend-panel">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">HISTORICAL PERFORMANCE</span>
              <h2>Monthly net grid consumption</h2>
              <p>Unverified actual records only · calculated values</p>
            </div>
            <button className="text-button" onClick={() => onNavigate("consumption")}>
              View analysis <ArrowUpRight size={14} />
            </button>
          </div>
          <EnergyChart
            records={records.filter((record) => record.evidence_status === "unverified_actual")}
            metric="net_kwh"
            metricLabel="Net grid consumption"
          />
          <div className="chart-caption"><span className="legend-swatch" /> Net grid consumption <span className="caption-unit">kWh</span></div>
        </section>

        <section className="panel evidence-panel">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">SOURCE RECORDS</span>
              <h2>Evidence status</h2>
              <p>Actual and estimated records remain separate</p>
            </div>
            <Database className="panel-icon" size={19} />
          </div>
          <div className="records-total">
            <strong>{formatNumber(data.summary?.record_count, 0)}</strong>
            <span>Monthly source records</span>
          </div>
          <div className="evidence-list">
            {[
              ["verified_actual", "Verified actual", "green"],
              ["unverified_actual", "Unverified actual", "amber"],
              ["estimated", "Estimated", "blue"],
              ["missing", "Missing", "muted"],
              ["rejected", "Rejected", "red"],
            ].map(([status, label, tone]) => (
              <div className="evidence-row" key={status}>
                <span className={`evidence-dot ${tone}`} />
                <span>{label}</span>
                <strong>{getEvidenceCount(data, status)}</strong>
              </div>
            ))}
          </div>
          <div className="evidence-footnote">
            <ShieldCheck size={15} />
            <p>Production ML training requires approved verified records. This dataset is not marked verified.</p>
          </div>
        </section>
      </div>

      <section className="panel records-panel">
        <div className="panel-heading">
          <div>
            <span className="eyebrow">SOURCE PERIODS</span>
            <h2>Recent monthly records</h2>
            <p>Null values remain unavailable; calculated values are identified by their evidence status.</p>
          </div>
          <button className="text-button" onClick={() => onNavigate("consumption")}>
            View all records <ArrowUpRight size={14} />
          </button>
        </div>
        <RecordsTable records={recent} />
        <div className="table-foot">
          <span><Leaf size={14} /> Source sheet: {sheet}</span>
          <span>{records.length} records received</span>
        </div>
      </section>

      <div className="section-block intelligence-block">
        <PageHeader
          eyebrow="SYSTEM HEALTH"
          title="Energy intelligence"
          description="Validation indicators from the current source-data processing run."
        />
        <div className="intelligence-grid">
          <article className="intelligence-card">
            <span className="intelligence-icon teal"><ShieldCheck size={18} /></span>
            <div><span>Validation findings</span><strong>{findings.length}</strong><p>Dataset review items</p></div>
          </article>
          <article className="intelligence-card">
            <span className="intelligence-icon orange"><Activity size={18} /></span>
            <div><span>Calculation warnings</span><strong>{warningCount}</strong><p>Energy calculation notes</p></div>
          </article>
          <article className="intelligence-card">
            <span className="intelligence-icon blue"><Database size={18} /></span>
            <div><span>Model readiness</span><strong className="text-status">Not approved</strong><p>Verified training records required</p></div>
          </article>
        </div>
      </div>

      <div className="lower-grid">
        <section className="panel integrity-panel">
          <div className="panel-heading">
            <div><span className="eyebrow">DATA POLICY</span><h2>Built on clear evidence</h2></div>
            <ShieldCheck className="panel-icon" size={19} />
          </div>
          <div className="policy-list">
            <p><span className="policy-check">✓</span> One main campus electricity meter; no fabricated building meters.</p>
            <p><span className="policy-check">✓</span> Unverified actuals are not treated as verified actuals.</p>
            <p><span className="policy-check">✓</span> Estimates are kept separate from source actuals.</p>
          </div>
          <button className="text-button" onClick={() => onNavigate("data")}>Review data management <ArrowUpRight size={14} /></button>
        </section>
        <ComingSoon
          title="AI-powered energy recommendations"
          description="Recommendations will be based on approved campus energy data and validated analysis."
          integration="Requires an approved analysis service and verified records."
        />
      </div>

      <div className="sr-only" aria-live="polite">
        {findings.length ? `${findings.length} validation findings available.` : "No validation findings returned."}
      </div>
    </>
  );
}
