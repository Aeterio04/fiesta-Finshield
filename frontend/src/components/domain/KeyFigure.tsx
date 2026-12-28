import { formatPercent, formatScore } from "@/lib/format";

export interface KeyFigureProps {
  label: string;
  value: string;
  context?: string;
}

export function KeyFigure({ label, value, context }: KeyFigureProps) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="type-meta text-ink-muted">{label}</span>
      <span className="type-figure text-ink">{value}</span>
      {context ? <span className="type-meta text-ink-muted">{context}</span> : null}
    </div>
  );
}

export interface PrAucFigureProps {
  label: string;
  prAuc: number | null | undefined;
  /** Positive prevalence is required at the type level whenever rendering a PR-AUC figure. */
  prevalence: number | null | undefined;
  splitLabel?: string;
}

export function PrAucFigure({
  label,
  prAuc,
  prevalence,
  splitLabel,
}: PrAucFigureProps) {
  const prevStr = formatPercent(prevalence, 2);
  const context = splitLabel
    ? `Prevalence ${prevStr} (${splitLabel})`
    : `Positive prevalence ${prevStr}`;
  return (
    <KeyFigure
      label={label}
      value={formatScore(prAuc, 3)}
      context={context}
    />
  );
}
