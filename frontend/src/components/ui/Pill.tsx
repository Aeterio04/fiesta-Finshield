import React from "react";

export type PillTone = "neutral" | "accent" | "ok" | "medium" | "high";

export interface PillProps {
  tone?: PillTone;
  icon?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}

const TONE_MAP: Record<PillTone, string> = {
  neutral: "bg-neutral-low-soft text-neutral-low border border-line",
  accent: "bg-accent-soft text-accent border border-line",
  ok: "bg-ok-soft text-ok border border-line",
  medium: "bg-risk-medium-soft text-risk-medium border border-line",
  high: "bg-risk-high-soft text-risk-high border border-line",
};

export function Pill({ tone = "neutral", icon, children, className = "" }: PillProps) {
  return (
    <span
      className={[
        "inline-flex h-5 items-center gap-1 rounded-full px-2 type-meta font-medium whitespace-nowrap",
        TONE_MAP[tone],
        className,
      ].join(" ")}
    >
      {icon ? <span className="inline-flex shrink-0">{icon}</span> : null}
      <span>{children}</span>
    </span>
  );
}
