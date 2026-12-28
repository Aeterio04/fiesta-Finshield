import { ComparisonBars, KeyFigure, ScoreBar } from "@/components/domain";
import type { AlertDetail } from "@/lib/api/hooks";
import {
  formatScore,
  formatScoreWithThresholdPrecision,
  NOT_AVAILABLE,
} from "@/lib/format";

function describeThresholdComparison(
  fused: number | null | undefined,
  threshold: number | null | undefined,
): string {
  const { scoreText, thresholdText } = formatScoreWithThresholdPrecision(fused, threshold);
  if (fused === null || fused === undefined || !Number.isFinite(fused)) {
    return "Fused score is not available for this alert.";
  }
  if (threshold === null || threshold === undefined || !Number.isFinite(threshold)) {
    return `${scoreText}. Decision threshold is not available.`;
  }
  if (fused > threshold) {
    return `${scoreText}, above the ${thresholdText} threshold`;
  }
  if (fused < threshold) {
    return `${scoreText}, below the ${thresholdText} threshold`;
  }
  return `${scoreText}, at the ${thresholdText} threshold`;
}

export function ScoreSummarySection({ detail }: { detail: AlertDetail }) {
  const { summary, typical_scores } = detail;
  const comparisonText = describeThresholdComparison(summary.fused_score, summary.threshold);
  const { scoreText } = formatScoreWithThresholdPrecision(summary.fused_score, summary.threshold);

  return (
    <section aria-label="Score summary" className="border-y border-line py-4 space-y-4">
      <div className="grid grid-cols-1 lg:grid-cols-5 gap-6 items-center">
        <div className="lg:col-span-2 space-y-2">
          <KeyFigure
            label="Fused priority score"
            value={scoreText}
            context={comparisonText}
          />
          <ScoreBar value={summary.fused_score} threshold={summary.threshold} />
        </div>

        <div className="lg:col-span-3 space-y-2">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="type-section text-ink">Component signals</h2>
            <span className="type-meta text-ink-muted">
              Shown side by side (not summed or averaged into fused score)
            </span>
          </div>
          <ComparisonBars
            itemSeriesLabel="This alert"
            typicalSeriesLabel="Bank median"
            items={[
              {
                label: "Local",
                itemValue: summary.local_score,
                typicalValue: typical_scores?.local_score ?? null,
              },
              {
                label: "Global",
                itemValue: summary.global_score,
                typicalValue: typical_scores?.global_score ?? null,
              },
              {
                label: "Graph",
                itemValue: summary.graph_score,
                typicalValue: typical_scores?.graph_score ?? null,
              },
            ]}
          />
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-1 type-meta text-ink-muted">
            <div>Local ({formatScore(summary.local_score)}): this bank&apos;s own transaction model</div>
            <div>Global ({formatScore(summary.global_score)}): model trained across banks</div>
            <div>
              Graph ({summary.graph_score !== null && summary.graph_score !== undefined ? formatScore(summary.graph_score) : NOT_AVAILABLE}): network pattern signal
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
