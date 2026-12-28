import { EmptyState, Tooltip } from "@/components/ui";
import type { AlertDetail } from "@/lib/api/hooks";
import { getPlainFeatureLabel } from "@/lib/featureLabels";
import { formatSignedDelta } from "@/lib/format";

export function DivergingReasonsSection({ detail }: { detail: AlertDetail }) {
  const sorted = [...detail.reasons]
    .sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution))
    .slice(0, 5);

  const maxMag = Math.max(
    0.05,
    ...sorted.map((r) => Math.abs(r.contribution)),
  );

  return (
    <section aria-label="Why it was flagged" className="space-y-3">
      <div className="space-y-0.5">
        <h2 className="type-section text-ink">Why it was flagged</h2>
        <p className="type-meta text-ink-muted">
          Explains the local XGBoost model only, not the fused score.
        </p>
      </div>

      {sorted.length === 0 ? (
        <EmptyState
          title="No local SHAP reasons available"
          description="Top-5 XGBoost feature contributions were not exported for this alert."
        />
      ) : (
        <div className="rounded-panel border border-line bg-surface p-4 space-y-3">
          <div className="flex items-center justify-between type-meta text-ink-muted pb-1 border-b border-line">
            <span>Lowers risk</span>
            <span>Raises risk</span>
          </div>

          <ul className="space-y-2.5">
            {sorted.map((reason) => {
              const label = getPlainFeatureLabel(reason.feature, reason.label);
              const pct = Math.min(100, Math.round((Math.abs(reason.contribution) / maxMag) * 100));
              const raises = reason.contribution >= 0;

              return (
                <li key={reason.feature} className="space-y-1">
                  <div className="flex items-baseline justify-between gap-2">
                    <Tooltip
                      content={
                        <span className="font-mono-token">Feature: {reason.feature}</span>
                      }
                    >
                      <span
                        tabIndex={0}
                        className="type-table text-ink break-words max-w-[70%] outline-none underline decoration-dotted decoration-line-strong underline-offset-2"
                      >
                        {label}
                      </span>
                    </Tooltip>
                    <div className="flex items-baseline gap-2 shrink-0">
                      <span className="type-meta text-ink-muted">{reason.value_display}</span>
                      <span
                        className={[
                          "type-table font-medium tabular-nums w-14 text-right",
                          raises ? "text-risk-high" : "text-ok",
                        ].join(" ")}
                      >
                        {formatSignedDelta(reason.contribution, 2)}
                      </span>
                    </div>
                  </div>

                  {/* Diverging bar split cleanly at 50% zero axis */}
                  <div className="grid grid-cols-2 items-center h-2.5 bg-surface-sunken rounded-control overflow-hidden">
                    <div className="flex justify-end pr-px h-full border-r border-line-strong">
                      {!raises ? (
                        <div
                          className="h-full bg-ok rounded-l-control"
                          style={{ width: `${pct}%` }}
                        />
                      ) : null}
                    </div>
                    <div className="flex justify-start pl-px h-full">
                      {raises ? (
                        <div
                          className="h-full bg-risk-high rounded-r-control"
                          style={{ width: `${pct}%` }}
                        />
                      ) : null}
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </section>
  );
}
