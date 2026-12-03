import { Sun, Zap } from "lucide-react";
import EnergyChart from "../components/EnergyChart.jsx";
import MetricCard from "../components/MetricCard.jsx";
import PageHeader from "../components/PageHeader.jsx";
import { formatNumber, getEvidenceCount, getEvidenceTotals, getRecords } from "../utils/energy.js";

export default function SolarPage({ data }) {
  const records = getRecords(data);
  const unverified = getEvidenceTotals(data, "unverified_actual");
  const solarReadings = records.filter((record) => record.solar_kwh != null);

  return (
    <>
      <PageHeader
        eyebrow="RENEWABLE ENERGY"
        title="Solar energy"
        description="Review solar generation and grid exchange from the available source calculations."
      />
      <div className="metrics-grid metrics-grid-two">
        <MetricCard
          icon={Sun}
          label="Solar generation"
          value={formatNumber(unverified.solar_kwh)}
          unit="kWh"
          evidence="Calculated · unverified actual"
          detail={`${solarReadings.filter((record) => record.evidence_status === "unverified_actual").length} records with values`}
        />
        <MetricCard
          icon={Zap}
          label="Grid import"
          value={formatNumber(unverified.import_kwh)}
          unit="kWh"
          evidence="Calculated · unverified actual"
          detail={`${getEvidenceCount(data, "unverified_actual")} unverified records`}
        />
      </div>

      <section className="panel trend-panel">
        <div className="panel-heading"><div><span className="eyebrow">HISTORICAL GENERATION</span><h2>Monthly solar generation</h2><p>Only source periods with a calculated solar value are plotted.</p></div></div>
        <EnergyChart
          records={records.filter((record) => record.solar_kwh != null)}
          metric="solar_kwh"
          metricLabel="Solar generation"
          evidenceStatus="all"
          height={300}
        />
        <div className="chart-caption"><span className="legend-swatch" /> Solar generation (kWh) <span className="caption-unit">Lines separated by evidence status</span></div>
      </section>

      <section className="panel section-panel">
        <div className="panel-heading"><div><span className="eyebrow">AVAILABLE INDICATORS</span><h2>Solar performance context</h2><p>Only values supported by the current overview API are shown.</p></div></div>
        <div className="solar-status-grid">
          {[
            ["verified_actual", "Verified actual"],
            ["unverified_actual", "Unverified actual"],
            ["estimated", "Estimated"],
          ].map(([status, label]) => (
            <article className="solar-status-card" key={status}>
              <span>{label}</span>
              <strong>{formatNumber(getEvidenceTotals(data, status).solar_kwh)} <small>kWh</small></strong>
              <p>{getEvidenceCount(data, status)} records in this evidence class</p>
            </article>
          ))}
        </div>
        <div className="notice-banner"><span className="notice-mark">i</span><p>Solar utilization and contribution share are not calculated: a verified total campus demand basis is not provided. Export, storage and real-time performance integrations are not available.</p></div>
      </section>
    </>
  );
}
