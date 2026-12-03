import { useMemo, useState } from "react";
import { ArrowDownUp, Download, Search } from "lucide-react";
import EnergyChart from "../components/EnergyChart.jsx";
import PageHeader from "../components/PageHeader.jsx";
import RecordsTable from "../components/RecordsTable.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { csvCell, formatNumber, getRecords } from "../utils/energy.js";

const evidenceOptions = [
  ["all", "All evidence statuses"],
  ["verified_actual", "Verified actual"],
  ["unverified_actual", "Unverified actual"],
  ["estimated", "Estimated"],
  ["rejected", "Rejected"],
  ["missing", "Missing"],
];

function downloadCsv(records) {
  const columns = [
    ["period_start", "Period start"],
    ["period_end", "Period end"],
    ["evidence_status", "Evidence status"],
    ["validation_status", "Validation status"],
    ["calculation_status", "Calculation status"],
    ["import_kwh", "Grid import (kWh)"],
    ["export_kwh", "Grid export (kWh)"],
    ["net_kwh", "Net grid consumption (kWh)"],
    ["solar_kwh", "Solar generation (kWh)"],
  ];
  const content = [
    columns.map(([, label]) => csvCell(label)).join(","),
    ...records.map((record) =>
      columns.map(([key]) => csvCell(record[key])).join(","),
    ),
  ].join("\r\n");
  const url = URL.createObjectURL(new Blob([content], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "campus-energy-records.csv";
  link.click();
  URL.revokeObjectURL(url);
}

export default function ConsumptionPage({ data }) {
  const records = getRecords(data);
  const [query, setQuery] = useState("");
  const [evidence, setEvidence] = useState("all");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [newestFirst, setNewestFirst] = useState(true);

  const filteredRecords = useMemo(() => records
    .filter((record) => evidence === "all" || record.evidence_status === evidence)
    .filter((record) => !startDate || (record.period_start || "") >= startDate)
    .filter((record) => !endDate || (record.period_start || "") <= endDate)
    .filter((record) => !query || (record.period_start || "").toLowerCase().includes(query.toLowerCase()))
    .sort((a, b) => {
      const direction = newestFirst ? -1 : 1;
      return direction * (a.period_start || "").localeCompare(b.period_start || "");
    }), [records, evidence, startDate, endDate, query, newestFirst]);

  const yearlyComparison = useMemo(() => {
    const groups = new Map();
    for (const record of filteredRecords) {
      const year = record.period_start?.slice(0, 4);
      if (!year || !record.evidence_status) continue;
      const key = `${year}:${record.evidence_status}`;
      const group = groups.get(key) || {
        year,
        evidence_status: record.evidence_status,
        import_kwh: 0,
        export_kwh: 0,
        net_kwh: 0,
        counts: { import_kwh: 0, export_kwh: 0, net_kwh: 0 },
      };
      for (const field of ["import_kwh", "export_kwh", "net_kwh"]) {
        if (record[field] != null && Number.isFinite(Number(record[field]))) {
          group[field] += Number(record[field]);
          group.counts[field] += 1;
        }
      }
      groups.set(key, group);
    }
    return [...groups.values()].sort((a, b) =>
      a.year === b.year
        ? a.evidence_status.localeCompare(b.evidence_status)
        : a.year.localeCompare(b.year),
    );
  }, [filteredRecords]);

  return (
    <>
      <PageHeader
        eyebrow="ENERGY ANALYTICS"
        title="Energy consumption"
        description="Explore source meter calculations by month. Evidence status remains visible for every record."
        action={<button className="button-secondary" onClick={() => downloadCsv(filteredRecords)} disabled={!filteredRecords.length}><Download size={15} /> Export CSV</button>}
      />

      <section className="panel filter-panel">
        <div className="filter-toolbar">
          <label className="search-field">
            <Search size={16} aria-hidden="true" />
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search period..." aria-label="Search periods" />
          </label>
          <label className="filter-control">
            <span>Evidence status</span>
            <select value={evidence} onChange={(event) => setEvidence(event.target.value)}>
              {evidenceOptions.map(([value, label]) => <option value={value} key={value}>{label}</option>)}
            </select>
          </label>
          <label className="filter-control">
            <span>From</span>
            <input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} />
          </label>
          <label className="filter-control">
            <span>To</span>
            <input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} />
          </label>
          <button className="button-secondary sort-button" onClick={() => setNewestFirst((value) => !value)}>
            <ArrowDownUp size={15} /> {newestFirst ? "Newest first" : "Oldest first"}
          </button>
        </div>
        <div className="filter-summary">
          <span><strong>{filteredRecords.length}</strong> of {records.length} source records</span>
          <span>Derived totals are calculated values, not independent meter readings.</span>
        </div>
      </section>

      <div className="chart-toolbar">
        <label className="filter-control chart-status-filter"><span>Chart evidence</span><select value={evidence} onChange={(event) => setEvidence(event.target.value)}>{evidenceOptions.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
      </div>
      <div className="consumption-chart-grid">
        {[
          ["import_kwh", "Monthly grid import"],
          ["export_kwh", "Monthly grid export"],
          ["net_kwh", "Net grid consumption"],
          ["solar_kwh", "Solar generation"],
        ].map(([metric, label]) => (
          <section className="panel trend-panel consumption-trend" key={metric}>
            <div className="panel-heading"><div><span className="eyebrow">MONTHLY TREND · kWh</span><h2>{label}</h2><p>{evidence === "all" ? "Separate lines for each evidence status." : `Evidence status: ${evidence.replaceAll("_", " ")}.`}</p></div></div>
            <EnergyChart records={filteredRecords} metric={metric} metricLabel={label} evidenceStatus={evidence} height={250} />
          </section>
        ))}
      </div>

      <section className="panel section-panel annual-panel">
        <div className="panel-heading"><div><span className="eyebrow">YEAR-WISE COMPARISON</span><h2>Annual totals by evidence status</h2><p>Totals are aggregated from available monthly calculated values. Evidence classes are never combined.</p></div></div>
        {yearlyComparison.length ? (
          <div className="table-scroll"><table><thead><tr><th>Year</th><th>Evidence</th><th>Grid import</th><th>Grid export</th><th>Net grid</th></tr></thead><tbody>
            {yearlyComparison.map((row) => <tr key={`${row.year}-${row.evidence_status}`}><td className="period-cell">{row.year}</td><td><StatusBadge status={row.evidence_status} /></td>
              {["import_kwh", "export_kwh", "net_kwh"].map((field) => <td key={field}>{row.counts[field] ? `${formatNumber(row[field])} kWh` : "—"}</td>)}
            </tr>)}
          </tbody></table></div>
        ) : <div className="table-empty">No annual values are available for this selection.</div>}
      </section>

      <section className="panel distribution-panel">
        <div className="distribution-mark">i</div><div><h2>Consumption distribution unavailable</h2><p>The source currently represents one main electricity meter and does not provide verified building, department or end-use breakdowns.</p></div>
      </section>

      <section className="panel records-panel">
        <div className="panel-heading">
          <div><span className="eyebrow">SOURCE RECORDS</span><h2>Monthly records</h2><p>Use date and evidence filters to inspect this read-only dataset.</p></div>
        </div>
        <RecordsTable records={filteredRecords} />
      </section>

      <div className="notice-banner"><span className="notice-mark">i</span><p><strong>Evidence note:</strong> The dataset includes actual records that are not verified and separate estimated records. The API does not provide production-approved or billing-ready values.</p></div>
    </>
  );
}
