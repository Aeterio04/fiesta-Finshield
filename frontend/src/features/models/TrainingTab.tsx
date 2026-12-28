import { useMemo } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CHART_THEME } from "@/components/charts/theme";
import { BankBadge, ChartFrame, DataBoundary } from "@/components/domain";
import { Pill, Skeleton, Table, type TableColumn } from "@/components/ui";
import { formatCount, formatPercent, formatScore } from "@/lib/format";
import type { ApiMeta } from "@/lib/api/client";
import { type ModelsTrainingData, type Schema } from "@/lib/api/hooks";

type E4Data = Schema["E4TrustRobustnessData"];

interface TrainingTabProps {
  training: ModelsTrainingData;
  trainingMeta?: ApiMeta;
  e4: E4Data | null;
  e4Meta?: ApiMeta;
  e4Error: Error | null;
  e4Loading: boolean;
  onRetryE4: () => void;
  isBankRole: boolean;
}

export function TrainingTab({
  training,
  trainingMeta,
  e4,
  e4Meta,
  e4Error,
  e4Loading,
  onRetryE4,
  isBankRole,
}: TrainingTabProps) {
  const isMock = trainingMeta?.source === "mock" || trainingMeta?.source === "mixed";
  const provenanceNote = isMock ? "Source: Sample data (seed 42)" : "Source: Live run output";
  const { rounds, per_bank, per_bank_round_metrics } = training;

  // 1. Group rounds by outer cycle
  const roundsByCycle = useMemo(() => {
    const map = new Map<number, typeof rounds>();
    for (const r of rounds) {
      const list = map.get(r.cycle_id) ?? [];
      list.push(r);
      map.set(r.cycle_id, list);
    }
    return Array.from(map.entries()).sort(([a], [b]) => a - b);
  }, [rounds]);

  // 2. Group per-bank round curves (or fall back to final per-bank points)
  const bankCurves = useMemo(() => {
    const byBank = new Map<string, Array<{ label: string; pr_auc: number | null | undefined; recall_at_fpr: number | null | undefined; prevalence: number | null | undefined }>>();
    for (const row of per_bank_round_metrics ?? []) {
      const list = byBank.get(row.bank_id) ?? [];
      list.push({
        label: `C${row.cycle_id}R${row.round}`,
        pr_auc: row.pr_auc,
        recall_at_fpr: row.recall_at_fpr,
        prevalence: row.prevalence,
      });
      byBank.set(row.bank_id, list);
    }
    if (byBank.size === 0) {
      for (const pb of per_bank) {
        byBank.set(pb.bank_id, [
          { label: "Final", pr_auc: pb.pr_auc, recall_at_fpr: pb.recall_at_fpr, prevalence: pb.prevalence },
        ]);
      }
    }
    return Array.from(byBank.entries()).sort(([a], [b]) => a.localeCompare(b));
  }, [per_bank, per_bank_round_metrics]);

  const roundTableCols: readonly TableColumn<(typeof training.rounds)[number]>[] = [
    { id: "cycle", header: "Cycle", numeric: true, priority: 1, render: (r) => formatCount(r.cycle_id) },
    { id: "round", header: "Round", numeric: true, priority: 1, render: (r) => formatCount(r.round) },
    { id: "global", header: "Global PR-AUC", numeric: true, priority: 1, render: (r) => formatScore(r.global_pr_auc, 3) },
    { id: "local", header: "Local mean PR-AUC", numeric: true, priority: 2, render: (r) => formatScore(r.local_mean_pr_auc, 3) },
    { id: "prev", header: "Prevalence", numeric: true, priority: 2, render: (r) => formatPercent(r.prevalence, 2) },
    { id: "clients", header: "Clients", numeric: true, priority: 1, render: (r) => formatCount(r.participating_clients) },
  ];

  const aggChartData = [
    { name: "Vanilla FedAvg", pr_auc: training.aggregation_comparison.vanilla_fedavg_pr_auc ?? 0 },
    { name: "Trust-aware", pr_auc: training.aggregation_comparison.trust_aware_pr_auc ?? 0 },
  ];

  const trustCols: readonly TableColumn<(typeof training.trust_scores)[number]>[] = [
    { id: "bank", header: "Bank", priority: 1, render: (t) => <BankBadge bank={t.bank_id} showName /> },
    { id: "round", header: "Round", numeric: true, priority: 1, render: (t) => formatCount(t.round) },
    { id: "weight", header: "Trust weight", numeric: true, priority: 1, render: (t) => formatScore(t.trust_weight, 3) },
    { id: "cos", header: "Cosine sim.", numeric: true, priority: 2, render: (t) => formatScore(t.cosine_similarity, 3) },
    {
      id: "flagged",
      header: "Status",
      priority: 1,
      render: (t) => <Pill tone={t.flagged ? "high" : "ok"}>{t.flagged ? "Flagged" : "Trusted"}</Pill>,
    },
  ];

  return (
    <div className="space-y-6">
      {/* 1. Global PR-AUC by inner round, one panel per outer cycle */}
      <ChartFrame
        headingAs="h2"
        title="Global PR-AUC by inner FedAvg round"
        subtitle="Validation PR-AUC per inner round across outer training cycles, shown alongside mean local-only MLP PR-AUC and positive prevalence."
        legend={[
          { label: "Global MLP (FedAvg)", colorToken: "var(--accent)" },
          { label: "Local-only mean", colorToken: "var(--ink-faint)", dashed: true },
        ]}
        columns={roundTableCols}
        rows={training.rounds}
        getRowId={(r) => `${r.cycle_id}-${r.round}`}
        csv={{
          provenanceNote,
          headers: ["Cycle", "Round", "Global PR-AUC", "Local Mean PR-AUC", "Prevalence", "Participating Clients"],
          rows: training.rounds.map((r) => [
            r.cycle_id,
            r.round,
            r.global_pr_auc,
            r.local_mean_pr_auc,
            r.prevalence,
            r.participating_clients,
          ]),
        }}
      >
        <div className="grid grid-cols-1 min-[768px]:grid-cols-3 gap-4">
          {roundsByCycle.map(([cycleId, cycleRounds]) => {
            const prevVal = cycleRounds[0]?.prevalence;
            return (
              <div key={cycleId} className="rounded-control border border-line bg-surface-sunken/30 p-3 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="type-table font-medium text-ink">Outer cycle {cycleId}</span>
                  <span className="type-meta tabular-nums text-ink-muted">
                    Prev: {formatPercent(prevVal, 2)}
                  </span>
                </div>
                <div className="h-[180px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={cycleRounds} margin={{ top: 8, right: 8, bottom: 4, left: 0 }}>
                      <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                      <XAxis dataKey="round" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} tickFormatter={(v) => `R${String(v)}`} />
                      <YAxis domain={[0, 0.5]} tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} width={36} />
                      <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                      <Line type="monotone" dataKey="global_pr_auc" name="Global PR-AUC" stroke="var(--accent)" strokeWidth={2.5} dot={{ r: 3 }} isAnimationActive={false} />
                      <Line type="monotone" dataKey="local_mean_pr_auc" name="Local mean" stroke="var(--ink-faint)" strokeWidth={1.75} strokeDasharray="4 3" dot={{ r: 2 }} isAnimationActive={false} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>
            );
          })}
        </div>
      </ChartFrame>

      {/* 2. Per-bank validation curves on shared [0, 1] scale */}
      <section aria-label="Per-bank validation curves" className="rounded-panel border border-line bg-surface p-4 space-y-3">
        <div>
          <h2 className="type-section text-ink">Per-bank validation curves (shared [0, 0.5] PR-AUC scale)</h2>
          <p className="type-meta text-ink-muted">
            {isBankRole
              ? "Bank Investigator scope displays your own bank validation curve alongside the global curve above."
              : "Four small multiples plotted on the same validation PR-AUC scale."}
          </p>
        </div>

        <div className="grid grid-cols-1 min-[768px]:grid-cols-2 min-[1200px]:grid-cols-4 gap-3">
          {bankCurves.map(([bid, pts]) => (
            <div key={bid} className="rounded-control border border-line p-3 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <BankBadge bank={bid} showName />
                <span className="type-meta tabular-nums text-ink-muted">
                  Prev: {formatPercent(pts[0]?.prevalence, 2)}
                </span>
              </div>
              <div className="h-[150px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={pts} margin={{ top: 6, right: 6, bottom: 2, left: 0 }}>
                    <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                    <XAxis dataKey="label" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} />
                    <YAxis domain={[0, 0.5]} tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} width={34} />
                    <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                    <Line type="monotone" dataKey="pr_auc" name="PR-AUC" stroke="var(--accent)" strokeWidth={2} dot={{ r: 3 }} isAnimationActive={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* 3. Trust-aware vs Vanilla FedAvg under simulated poisoning (E4) + P3 note */}
      <section aria-label="Trust-aware aggregation and simulated poisoning" className="rounded-panel border border-line bg-surface p-4 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="type-section text-ink">Vanilla FedAvg vs trust-aware aggregation</h2>
              <Pill tone="medium">Simulated attack</Pill>
            </div>
            <p className="type-meta text-ink-muted">
              Evaluated under a synthetic label-flip poisoning drill on one participating client; compares PR-AUC and honest-client false-penalty rate.
            </p>
          </div>
          <div className="type-table tabular-nums text-ink">
            Honest false-penalty rate:{" "}
            <strong className="font-semibold">
              {formatPercent(training.aggregation_comparison.honest_false_penalty_rate, 1)}
            </strong>
          </div>
        </div>

        <div className="rounded-control border border-line bg-surface-sunken px-3 py-2 type-table text-ink">
          Per-client trust scoring is disabled under <strong>P3</strong> secure aggregation simulation because individual masked bank updates are summed before inspection.
        </div>

        <div className="grid grid-cols-1 min-[1024px]:grid-cols-2 gap-4">
          <div className="space-y-2">
            <h3 className="type-table font-semibold text-ink">Aggregation comparison (zero-based PR-AUC)</h3>
            <div className="h-[190px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={aggChartData} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
                  <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                  <XAxis dataKey="name" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} />
                  <YAxis domain={[0, 0.5]} tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} width={36} />
                  <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                  <Bar dataKey="pr_auc" name="PR-AUC" fill="var(--accent)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="space-y-2">
            <h3 className="type-table font-semibold text-ink">Per-bank trust scores by round</h3>
            <Table
              ariaLabel="Per-bank trust scores"
              rows={training.trust_scores}
              getRowId={(t) => `${t.bank_id}-${t.round}`}
              columns={trustCols}
              density="compact"
            />
          </div>
        </div>

        <DataBoundary
          isLoading={e4Loading}
          error={e4Error}
          data={e4}
          meta={e4Meta}
          onRetry={onRetryE4}
          loadingFallback={<Skeleton className="h-28 w-full" />}
        >
          {(e4Data) => (
            <Table
              ariaLabel="E4 poisoning drill scenarios"
              rows={e4Data.scenarios}
              getRowId={(s) => `${s.scenario}-${s.aggregator}`}
              columns={[
                { id: "sc", header: "Simulated scenario", priority: 1, render: (s) => s.scenario },
                { id: "ag", header: "Aggregator", priority: 1, render: (s) => s.aggregator },
                { id: "cln", header: "Clean PR-AUC", numeric: true, priority: 2, render: (s) => formatScore(s.clean_pr_auc) },
                { id: "atk", header: "Attacked PR-AUC", numeric: true, priority: 1, render: (s) => formatScore(s.attacked_pr_auc) },
                { id: "det", header: "Malicious det.", numeric: true, priority: 2, render: (s) => formatPercent(s.malicious_detection_rate, 0) },
                { id: "fp", header: "Honest penalty", numeric: true, priority: 1, render: (s) => formatPercent(s.honest_false_penalty_rate, 1) },
              ]}
              density="compact"
            />
          )}
        </DataBoundary>
      </section>

      {/* 4. Participation and rejected updates */}
      <section aria-label="Client participation and rejected updates" className="rounded-panel border border-line bg-surface p-4 space-y-3">
        <h2 className="type-section text-ink">Round participation & rejected client updates</h2>
        {(training.rejected_updates ?? []).length === 0 ? (
          <p className="type-table text-ink-muted">
            No rejected client updates in the visible role scope ({training.rounds.length} rounds recorded).
          </p>
        ) : (
          <Table
            ariaLabel="Rejected client updates"
            rows={training.rejected_updates ?? []}
            getRowId={(u) => `${u.cycle_id}-${u.round}-${u.bank_id ?? "unknown"}`}
            columns={[
              { id: "c", header: "Cycle", numeric: true, priority: 1, render: (u) => formatCount(u.cycle_id) },
              { id: "r", header: "Round", numeric: true, priority: 1, render: (u) => formatCount(u.round) },
              { id: "b", header: "Client", priority: 1, render: (u) => (u.bank_id ? <BankBadge bank={u.bank_id} showName /> : "Redacted") },
              { id: "reason", header: "Rejection reason", priority: 1, render: (u) => u.reason },
            ]}
          />
        )}
      </section>
    </div>
  );
}
