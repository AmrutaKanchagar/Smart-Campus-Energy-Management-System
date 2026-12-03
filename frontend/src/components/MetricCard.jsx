export default function MetricCard({
  icon: Icon,
  label,
  value,
  unit,
  evidence,
  detail,
}) {
  return (
    <article className="metric-card">
      <div className="metric-top">
        <span className="metric-icon"><Icon size={18} aria-hidden="true" /></span>
        <span className="metric-label">{label}</span>
      </div>
      <div className="metric-value">{value}</div>
      <div className="metric-bottom">
        <span className="metric-unit">{unit}</span>
        <span className="metric-detail">{detail}</span>
      </div>
      <div className="metric-evidence">{evidence}</div>
    </article>
  );
}
