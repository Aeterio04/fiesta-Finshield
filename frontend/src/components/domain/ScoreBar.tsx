import { Tooltip } from "@/components/ui/Tooltip";
import { formatScoreWithThresholdPrecision } from "@/lib/format";

export interface ScoreBarProps {
  value: number | null | undefined;
  threshold?: number | null | undefined;
  compact?: boolean;
  label?: string;
}

export function ScoreBar({
  value,
  threshold,
  compact = false,
  label,
}: ScoreBarProps) {
  const missing = value === null || value === undefined || !Number.isFinite(value);
  const clamped = missing ? 0 : Math.min(1, Math.max(0, value));
  const clampedThreshold =
    threshold !== null && threshold !== undefined && Number.isFinite(threshold)
      ? Math.min(1, Math.max(0, threshold))
      : null;
  const { scoreText, thresholdText } = formatScoreWithThresholdPrecision(value, threshold);

  const fillClass =
    missing
      ? "bg-surface-sunken"
      : clamped >= 0.75
        ? "bg-risk-high"
        : clamped >= 0.45
          ? "bg-risk-medium"
          : "bg-neutral-low";

  return (
    <div
      className={[
        "inline-flex items-center gap-2",
        compact ? "w-32 min-w-[128px]" : "w-full",
      ].join(" ")}
    >
      {label ? <span className="w-24 shrink-0 type-meta text-ink-muted">{label}</span> : null}
      <div
        className={[
          "relative flex-1 rounded-full bg-surface-sunken border border-line overflow-visible",
          compact ? "h-1.5 min-w-[56px]" : "h-2",
        ].join(" ")}
        role="progressbar"
        aria-label={label ?? "Score"}
        aria-valuemin={0}
        aria-valuemax={1}
        aria-valuenow={missing ? undefined : Number(clamped.toFixed(2))}
      >
        <div
          className={["h-full rounded-full transition-all duration-fast", fillClass].join(" ")}
          style={{ width: `${Math.round(clamped * 100)}%` }}
        />
        {clampedThreshold !== null ? (
          <Tooltip content={`Threshold: ${thresholdText}`}>
            <span
              tabIndex={0}
              aria-label={`Threshold ${thresholdText}`}
              className="absolute -top-1 -bottom-1 w-0.5 bg-ink"
              style={{ left: `${Math.round(clampedThreshold * 100)}%` }}
            />
          </Tooltip>
        ) : null}
      </div>
      <span
        className={[
          "shrink-0 whitespace-nowrap text-right type-table tabular-nums text-ink",
          missing ? "min-w-[84px]" : "min-w-[36px]",
        ].join(" ")}
      >
        {scoreText}
      </span>
    </div>
  );
}
