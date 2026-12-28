import { useMemo, useState } from "react";
import { ChartFrame, KeyFigure } from "@/components/domain";
import { CHART_THEME } from "@/components/charts/theme";
import { Pill, SegmentedControl, type TableColumn } from "@/components/ui";
import { formatCount, formatPercent, formatScore, formatSignedDelta } from "@/lib/format";
import type { NetworkEvaluationData } from "@/lib/api/hooks";
import { getPatternDefinition } from "@/lib/featureLabels";

interface LocalVsConsortiumTabProps {
  evaluation: NetworkEvaluationData;
}

type EvalMetric = "recall" | "precision" | "coverage";

export function LocalVsConsortiumTab({ evaluation }: LocalVsConsortiumTabProps) {
  const [metric, setMetric] = useState<EvalMetric>("recall");

  const rows = useMemo(() => {
    return evaluation.rows.map((r) => {
      const localVal =
        metric === "recall"
          ? r.local_only_recall
          : metric === "precision"
            ? r.local_only_precision
            : r.local_only_coverage;
      const cbVal =
        metric === "recall"
          ? r.channel_b_recall
          : metric === "precision"
            ? r.channel_b_precision
            : r.channel_b_coverage;
      const delta =
        localVal !== null && localVal !== undefined && cbVal !== null && cbVal !== undefined
          ? cbVal - localVal
          : null;
      return {
        ...r,
        label: r.evaluation_only ? "RANDOM (eval only)" : getPatternDefinition(r.typology).label,
        localVal,
        cbVal,
        delta,
      };
    });
  }, [evaluation.rows, metric]);

  const recallDiff =
    evaluation.channel_b_overall_recall !== null &&
    evaluation.channel_b_overall_recall !== undefined &&
    evaluation.local_only_overall_recall !== null &&
    evaluation.local_only_overall_recall !== undefined
      ? evaluation.channel_b_overall_recall - evaluation.local_only_overall_recall
      : null;

  const metricLabel =
    metric === "recall" ? "Recall" : metric === "precision" ? "Precision" : "Coverage";

  const columns: readonly TableColumn<(typeof rows)[number]>[] = [
    {
      id: "typology",
      header: "Typology",
      priority: 1,
      render: (r) => (
        <span className="inline-flex items-center gap-1.5">
          <span className="font-medium text-ink">{r.label}</span>
          {r.evaluation_only ? <Pill tone="neutral">Evaluation only</Pill> : null}
        </span>
      ),
    },
    {
      id: "attempts",
      header: "Support",
      numeric: true,
      priority: 2,
      render: (r) => (r.attempt_count !== null && r.attempt_count !== undefined ? formatCount(r.attempt_count) : "Not available"),
    },
    {
      id: "local_recall",
      header: "Local recall",
      numeric: true,
      priority: 2,
      render: (r) => (r.evaluation_only ? "Eval only" : formatScore(r.local_only_recall)),
    },
    {
      id: "cb_recall",
      header: "Channel B recall",
      numeric: true,
      priority: 1,
      render: (r) => (r.evaluation_only ? "Eval only" : formatScore(r.channel_b_recall)),
    },
    {
      id: "local_prec",
      header: "Local prec.",
      numeric: true,
      priority: 3,
      render: (r) => (r.evaluation_only ? "Eval only" : formatScore(r.local_only_precision)),
    },
    {
      id: "cb_prec",
      header: "Channel B prec.",
      numeric: true,
      priority: 3,
      render: (r) => (r.evaluation_only ? "Eval only" : formatScore(r.channel_b_precision)),
    },
    {
      id: "local_cov",
      header: "Local cov.",
      numeric: true,
      priority: 3,
      render: (r) => formatScore(r.local_only_coverage),
    },
    {
      id: "cb_cov",
      header: "Channel B cov.",
      numeric: true,
      priority: 2,
      render: (r) => formatScore(r.channel_b_coverage),
    },
    {
      id: "delta",
      header: `${metricLabel} diff`,
      numeric: true,
      priority: 1,
      render: (r) => (
        <span className={r.delta !== null && r.delta < 0 ? "text-risk-high font-medium" : "text-ink"}>
          {r.delta !== null ? formatSignedDelta(r.delta, 2) : r.evaluation_only && metric !== "coverage" ? "Coverage only" : "Not available"}
        </span>
      ),
    },
  ];

  const ticks = [0, 0.25, 0.5, 0.75, 1];

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 min-[768px]:grid-cols-3 gap-4 border-b border-line pb-4">
        <KeyFigure
          label="Local-only recall (non-RANDOM)"
          value={formatScore(evaluation.local_only_overall_recall)}
          context="Each bank inspects only its own sender-side edges."
        />
        <KeyFigure
          label="Consortium Channel B recall"
          value={formatScore(evaluation.channel_b_overall_recall)}
          context={
            recallDiff !== null
              ? `${formatSignedDelta(recallDiff, 2)} change across non-RANDOM typologies`
              : "Cross-bank token graph"
          }
        />
        <KeyFigure
          label="Evaluated positive prevalence"
          value={evaluation.prevalence !== null && evaluation.prevalence !== undefined ? formatPercent(evaluation.prevalence) : "Not available"}
          context="RANDOM receives coverage only, never precision or recall."
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="type-meta text-ink-muted prose-measure">
          {evaluation.matching_rule}
        </p>
        <SegmentedControl
          label="Paired evaluation metric"
          value={metric}
          onChange={setMetric}
          options={[
            { value: "recall", label: "Recall" },
            { value: "precision", label: "Precision" },
            { value: "coverage", label: "Coverage" },
          ]}
        />
      </div>

      <ChartFrame
        title={`Local-only vs consortium ${metricLabel.toLowerCase()} by typology`}
        subtitle="Paired dots compare each bank acting alone against the Channel B token graph. Ties and losses appear directly alongside gains."
        legend={[
          { label: "Local only", colorToken: CHART_THEME.axisTick.fill },
          { label: "Channel B (consortium)", colorToken: "var(--accent)" },
        ]}
        columns={columns}
        rows={rows}
        getRowId={(r) => r.typology}
      >
        <div className="space-y-2 pt-1">
          {/* Axis ticks header */}
          <div className="grid grid-cols-[190px_1fr_92px] items-center gap-3 px-2">
            <span className="type-meta text-ink-muted">Typology</span>
            <div className="relative h-5">
              {ticks.map((t) => (
                <span
                  key={t}
                  className="absolute -translate-x-1/2 type-meta tabular-nums text-ink-faint"
                  style={{ left: `${t * 100}%` }}
                >
                  {t.toFixed(2)}
                </span>
              ))}
            </div>
            <span className="text-right type-meta text-ink-muted">Diff</span>
          </div>

          <div className="divide-y divide-line border-t border-line">
            {rows.map((row) => {
              const showDots =
                row.localVal !== null &&
                row.localVal !== undefined &&
                row.cbVal !== null &&
                row.cbVal !== undefined;
              const lo = showDots ? Math.max(0, Math.min(1, row.localVal!)) : 0;
              const cb = showDots ? Math.max(0, Math.min(1, row.cbVal!)) : 0;
              const leftPct = Math.min(lo, cb) * 100;
              const widthPct = Math.abs(cb - lo) * 100;
              const isLoss = row.delta !== null && row.delta < 0;

              return (
                <div
                  key={row.typology}
                  className="grid grid-cols-[190px_1fr_92px] items-center gap-3 px-2 py-2.5 hover:bg-surface-sunken"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="type-table font-medium text-ink truncate">{row.label}</span>
                    </div>
                    <p className="type-meta tabular-nums text-ink-muted">
                      {row.attempt_count !== null && row.attempt_count !== undefined
                        ? `${formatCount(row.attempt_count)} attempts`
                        : "Attempts: Not available"}
                    </p>
                  </div>

                  {showDots ? (
                    <div
                      className="relative h-6 flex items-center"
                      aria-label={`${row.label}: Local ${formatScore(lo)}, Channel B ${formatScore(cb)}`}
                    >
                      {ticks.map((t) => (
                        <span
                          key={t}
                          aria-hidden="true"
                          className="absolute inset-y-0 border-l border-dashed border-line"
                          style={{ left: `${t * 100}%` }}
                        />
                      ))}
                      {/* Dumbbell connector */}
                      <span
                        aria-hidden="true"
                        className={[
                          "absolute h-0.5",
                          isLoss ? "bg-risk-high" : "bg-line-strong",
                        ].join(" ")}
                        style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                      />
                      {/* Local dot */}
                      <span
                        title={`Local only: ${formatScore(lo)}`}
                        className="absolute h-3 w-3 -translate-x-1/2 rounded-full border-2 border-ink-muted bg-surface"
                        style={{ left: `${lo * 100}%` }}
                      />
                      {/* Channel B dot */}
                      <span
                        title={`Channel B: ${formatScore(cb)}`}
                        className={[
                          "absolute h-3 w-3 -translate-x-1/2 rounded-full border",
                          isLoss
                            ? "border-risk-high bg-risk-high"
                            : "border-accent bg-accent",
                        ].join(" ")}
                        style={{ left: `${cb * 100}%` }}
                      />
                    </div>
                  ) : (
                    <div className="type-meta text-ink-muted">
                      {row.evaluation_only
                        ? "Evaluation only (switch to Coverage to compare)"
                        : "Not available"}
                    </div>
                  )}

                  <div className="text-right type-table tabular-nums">
                    {row.delta !== null ? (
                      <div className="space-y-0.5">
                        <span className={isLoss ? "font-medium text-risk-high" : "font-medium text-ink"}>
                          {formatSignedDelta(row.delta, 2)}
                        </span>
                        <div className="type-meta text-ink-muted">
                          {formatScore(row.localVal)} {"->"} {formatScore(row.cbVal)}
                        </div>
                      </div>
                    ) : (
                      <span className="type-meta text-ink-muted">Not available</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </ChartFrame>
    </div>
  );
}
