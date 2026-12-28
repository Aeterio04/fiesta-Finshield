import { BankBadge, DataBoundary, SourceBadge } from "@/components/domain";
import { Skeleton } from "@/components/ui";
import { type Schema, useExperimentQuery } from "@/lib/api/hooks";
import { formatCount, formatPercent } from "@/lib/format";
import { getPatternDefinition } from "@/lib/featureLabels";
import { TypologyReplayChart } from "./TypologyReplayChart";

type E7Data = Schema["E7HeldoutTypologyData"];

function TypologySkeleton() {
  return (
    <div className="space-y-4" role="status" aria-label="Loading typology experiment">
      <div className="grid grid-cols-1 min-[768px]:grid-cols-3 gap-3">
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-20 w-full" />
      </div>
      <Skeleton className="h-[340px] w-full" />
    </div>
  );
}

export default function TypologyPage() {
  const e7Query = useExperimentQuery("e7");
  const rawData = e7Query.data?.data;
  const data = rawData && rawData.experiment_id === "e7" ? (rawData as E7Data) : null;
  const isMock = e7Query.data?.meta.source === "mock" || e7Query.data?.meta.source === "mixed";

  const typologyLabel = data ? getPatternDefinition(data.held_out_typology).label : "held-out";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
            Typology lab
          </h1>
          <p className="type-body text-ink-muted prose-measure">
            {data
              ? `The ${data.held_out_typology} pattern was held out of initial training. These curves show what happens after one bank observes it.`
              : "Held-out typology transfer across participating banks."}
          </p>
        </div>
        {e7Query.data?.meta ? <SourceBadge source={e7Query.data.meta.source} meta={e7Query.data.meta} /> : null}
      </div>

      <DataBoundary
        isLoading={e7Query.isLoading}
        error={e7Query.error}
        data={data}
        meta={e7Query.data?.meta}
        onRetry={() => void e7Query.refetch()}
        loadingFallback={<TypologySkeleton />}
      >
        {(e7) => (
          <div className="space-y-6">
            {/* Three-step flow header built from real experiment fields */}
            <section
              aria-label="Experiment sequence"
              className="rounded-panel border border-line bg-surface divide-y min-[768px]:divide-y-0 min-[768px]:divide-x divide-line grid grid-cols-1 min-[768px]:grid-cols-3"
            >
              <div className="p-4 space-y-1">
                <p className="type-meta text-ink-muted">1. Held out of initial training</p>
                <p className="type-section text-ink">
                  {e7.held_out_typology} ({typologyLabel})
                </p>
                <p className="type-meta text-ink-muted">
                  No bank receives labelled {e7.held_out_typology} examples in initial rounds.
                </p>
              </div>

              <div className="p-4 space-y-1">
                <p className="type-meta text-ink-muted">2. First observed at seeding bank</p>
                <div className="flex items-center gap-2">
                  {e7.seeding_bank_id ? (
                    <BankBadge bank={e7.seeding_bank_id} showName />
                  ) : (
                    <span className="type-section text-ink">Not available</span>
                  )}
                </div>
                <p className="type-meta text-ink-muted">
                  {e7.seeding_window
                    ? e7.seeding_window
                    : e7.outer_cycle !== null && e7.outer_cycle !== undefined
                      ? `Outer cycle ${formatCount(e7.outer_cycle)}`
                      : "Window not recorded"}
                </p>
              </div>

              <div className="p-4 space-y-1">
                <p className="type-meta text-ink-muted">3. Measured at receiving banks</p>
                <p className="type-section tabular-nums text-ink">
                  {formatCount(e7.round_results.length)} recorded rounds
                </p>
                <p className="type-meta text-ink-muted">
                  Compares MLP only, Channel B Graph only, and Fusion vs local-only control.
                </p>
              </div>
            </section>

            {/* Support / Prevalence / Seed count metadata bar */}
            <section
              aria-label="Experiment support and prevalence"
              className="grid grid-cols-2 min-[768px]:grid-cols-4 gap-4 border-b border-line pb-4"
            >
              <div>
                <p className="type-meta text-ink-muted">Positive prevalence</p>
                <p className="type-section tabular-nums text-ink">
                  {e7.prevalence !== null && e7.prevalence !== undefined
                    ? formatPercent(e7.prevalence, 2)
                    : "Not available"}
                </p>
              </div>
              <div>
                <p className="type-meta text-ink-muted">Positive support</p>
                <p className="type-section tabular-nums text-ink">
                  {e7.support !== null && e7.support !== undefined
                    ? formatCount(e7.support)
                    : "Not available"}
                </p>
              </div>
              <div>
                <p className="type-meta text-ink-muted">Seed count</p>
                <p className="type-section tabular-nums text-ink">
                  {e7.seed_count !== null && e7.seed_count !== undefined
                    ? formatCount(e7.seed_count)
                    : "Not available"}
                </p>
              </div>
              <div>
                <p className="type-meta text-ink-muted">Rounds</p>
                <p className="type-section tabular-nums text-ink">
                  {formatCount(e7.round_results.length)}
                </p>
              </div>
            </section>

            <TypologyReplayChart
              key={`${e7.held_out_typology}-${e7.outer_cycle ?? 0}-${e7.round_results.length}`}
              data={e7}
              isMock={isMock}
            />

            {e7.notes ? (
              <p className="type-meta text-ink-muted">{e7.notes}</p>
            ) : null}
          </div>
        )}
      </DataBoundary>
    </div>
  );
}
