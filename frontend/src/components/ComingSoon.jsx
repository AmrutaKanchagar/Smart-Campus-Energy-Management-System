import { ArrowUpRight, Sparkles } from "lucide-react";

export default function ComingSoon({
  title,
  description,
  integration = "A dedicated backend integration is required before this feature can be enabled.",
  compact = false,
}) {
  return (
    <article className={`coming-card${compact ? " coming-card-compact" : ""}`}>
      <div className="coming-icon"><Sparkles size={19} /></div>
      <span className="coming-label">COMING SOON</span>
      <h3>{title}</h3>
      <p>{description}</p>
      <div className="integration-note"><ArrowUpRight size={14} />{integration}</div>
    </article>
  );
}
