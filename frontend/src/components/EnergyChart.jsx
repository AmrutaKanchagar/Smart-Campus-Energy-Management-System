import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatMonth, formatNumber, statusLabel } from "../utils/energy.js";

const EVIDENCE_STATUSES = [
  { id: "verified_actual", color: "#39c98a" },
  { id: "unverified_actual", color: "#35b9e8" },
  { id: "estimated", color: "#f5b942" },
  { id: "rejected", color: "#f16b6b" },
  { id: "missing", color: "#7c8c9c" },
];

export default function EnergyChart({
  records,
  metric = "net_kwh",
  metricLabel = "Net grid consumption",
  evidenceStatus = "unverified_actual",
  height = 270,
}) {
  const statuses =
    evidenceStatus === "all"
      ? EVIDENCE_STATUSES
      : EVIDENCE_STATUSES.filter(({ id }) => id === evidenceStatus);
  const series = statuses.map(({ id, color }) => ({
    key: evidenceStatus === "all" ? `${metric}_${id}` : metric,
    name: `${metricLabel} · ${statusLabel(id)}`,
    color,
  }));
  const chartData = [...records]
    .sort((a, b) => (a.period_start || "").localeCompare(b.period_start || ""))
    .map((record) => {
      const item = { period: record.period_start, label: formatMonth(record.period_start) };
      for (const { id } of statuses) {
        if (record.evidence_status === id) {
          const key = evidenceStatus === "all" ? `${metric}_${id}` : metric;
          item[key] = record[metric] == null ? null : Number(record[metric]);
        }
      }
      return item;
    });

  if (!chartData.length || !chartData.some((row) => series.some(({ key }) => row[key] != null))) {
    return <div className="chart-empty">No {metricLabel.toLowerCase()} values are available for this selection.</div>;
  }

  return (
    <div className="energy-chart" role="img" aria-label={`${metricLabel} by month`}>
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={chartData} margin={{ top: 10, right: 12, left: 2, bottom: 0 }}>
          <CartesianGrid stroke="#25364b" strokeDasharray="3 5" vertical={false} />
          <XAxis
            dataKey="label"
            tick={{ fill: "#8296ad", fontSize: 11 }}
            axisLine={{ stroke: "#2b3b50" }}
            tickLine={false}
            minTickGap={24}
          />
          <YAxis
            tick={{ fill: "#8296ad", fontSize: 11 }}
            axisLine={false}
            tickLine={false}
            width={62}
            tickFormatter={(value) => formatNumber(value, 0)}
          />
          <Tooltip
            contentStyle={{
              background: "#142238",
              border: "1px solid #2a3d55",
              borderRadius: 10,
              color: "#f2f6fc",
            }}
            labelStyle={{ color: "#a9bbce", marginBottom: 5 }}
            formatter={(value, name) => [`${formatNumber(value)} kWh`, name]}
          />
          {evidenceStatus === "all" ? (
            <Legend wrapperStyle={{ color: "#a9bbce", fontSize: 11, paddingTop: 12 }} />
          ) : null}
          {series.map(({ key, name, color }) => (
            <Line
              key={key}
              type="monotone"
              dataKey={key}
              name={name}
              stroke={color}
              strokeWidth={2.5}
              dot={{ r: 3, fill: color, strokeWidth: 0 }}
              activeDot={{ r: 5, stroke: "#0d1828", strokeWidth: 2 }}
              connectNulls={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
