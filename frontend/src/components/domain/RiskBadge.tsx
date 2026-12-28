
export type RiskLevel = "high" | "medium" | "low";

export interface RiskBadgeProps {
  risk: RiskLevel;
}

const STYLES: Record<RiskLevel, { label: string; wrap: string }> = {
  high: {
    label: "High",
    wrap: "bg-risk-high-soft text-risk-high border-line",
  },
  medium: {
    label: "Medium",
    wrap: "bg-risk-medium-soft text-risk-medium border-line",
  },
  low: {
    label: "Low",
    wrap: "bg-neutral-low-soft text-neutral-low border-line",
  },
};

function RiskGlyph({ risk }: { risk: RiskLevel }) {
  if (risk === "high") {
    return (
      <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
        <polygon points="5,1 9,9 1,9" fill="currentColor" />
      </svg>
    );
  }
  if (risk === "medium") {
    return (
      <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
        <circle cx="5" cy="5" r="4" fill="none" stroke="currentColor" strokeWidth="1.5" />
        <path d="M5 1 A4 4 0 0 0 5 9 Z" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
      <circle cx="5" cy="5" r="3.75" fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

export function RiskBadge({ risk }: RiskBadgeProps) {
  const cfg = STYLES[risk];
  return (
    <span
      className={[
        "inline-flex h-5 items-center gap-1 rounded-full border px-2 type-meta font-medium whitespace-nowrap",
        cfg.wrap,
      ].join(" ")}
    >
      <RiskGlyph risk={risk} />
      <span>{cfg.label}</span>
    </span>
  );
}
