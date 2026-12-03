export function formatNumber(value, digits = 1) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  return new Intl.NumberFormat("en-IN", {
    maximumFractionDigits: digits,
  }).format(Number(value));
}

export function formatMonth(date) {
  if (!date) return "Unknown period";
  const parsed = new Date(`${date}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return "Unknown period";
  return parsed.toLocaleDateString("en-IN", {
    month: "short",
    year: "numeric",
  });
}

export function statusLabel(status = "missing") {
  return String(status).replaceAll("_", " ");
}

export function getRecords(data) {
  return Array.isArray(data?.records) ? data.records : [];
}

export function getEvidenceTotals(data, status) {
  return data?.totals_by_evidence_status?.[status] || {};
}

export function getEvidenceCount(data, status) {
  return data?.summary?.evidence_status_counts?.[status] || 0;
}

export function csvCell(value) {
  const text = value == null ? "" : String(value);
  return `"${text.replaceAll('"', '""')}"`;
}
