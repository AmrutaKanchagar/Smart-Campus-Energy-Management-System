import { statusLabel } from "../utils/energy.js";

export default function StatusBadge({ status = "missing" }) {
  const className = String(status).replaceAll("_", "-");
  return (
    <span className={`status-badge status-${className}`}>
      <span className="badge-dot" />
      {statusLabel(status)}
    </span>
  );
}
