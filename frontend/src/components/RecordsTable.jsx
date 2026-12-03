import { formatMonth, formatNumber } from "../utils/energy.js";
import StatusBadge from "./StatusBadge.jsx";

export default function RecordsTable({ records }) {
  if (!records.length) {
    return <div className="table-empty">No monthly records match these filters.</div>;
  }

  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            <th>Period</th>
            <th>Grid import</th>
            <th>Grid export</th>
            <th>Net grid</th>
            <th>Solar</th>
            <th>Evidence</th>
            <th>Validation</th>
          </tr>
        </thead>
        <tbody>
          {records.map((record, index) => (
            <tr key={`${record.period_start}-${record.evidence_status}-${index}`}>
              <td className="period-cell">{formatMonth(record.period_start)}</td>
              <td>{formatNumber(record.import_kwh)} <span>kWh</span></td>
              <td>{formatNumber(record.export_kwh)} <span>kWh</span></td>
              <td>{formatNumber(record.net_kwh)} <span>kWh</span></td>
              <td>{formatNumber(record.solar_kwh)} <span>kWh</span></td>
              <td><StatusBadge status={record.evidence_status} /></td>
              <td><span className="validation-text">{record.validation_status || "Not provided"}</span></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
