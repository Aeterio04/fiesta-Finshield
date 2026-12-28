import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CHART_THEME } from "@/components/charts/theme";
import { BankBadge, ChartFrame, DataBoundary, MetricTerm } from "@/components/domain";
import { Skeleton, Table, type TableColumn } from "@/components/ui";
import { formatCount, formatPercent, formatScore, formatSignedDelta } from "@/lib/format";
import { useAppRole } from "@/lib/roleStore";
import { type Schema, useExperimentQuery } from "@/lib/api/hooks";

type E1Data = Schema["E1BaselinesData"];
type E2Data = Schema["E2FederatedUpliftData"];
type E8Data = Schema["E8AblationsData"];

const VARIANT_LABELS: Readonly<Record<string, string>> = {
  transaction_only: "Transaction only",
  plus_local_graph_windows: "+ Local graph windows",
  plus_cross_bank_global_mlp: "+ Cross-bank Global MLP",
  full_fusion_local_global_graph: "Full fusion (Local + Global + Graph)",
  without_channel_b_graph: "Without Channel B graph",
  without_global_mlp: "Without Global MLP",
  without_local_windows: "Without local windows",
};

function formatVariantLabel(raw: string): string {
  return VARIANT_LABELS[raw] ?? raw.replace(/_/g, " ");
}

function seedFooter(
  seed: number | null | undefined,
  hasCi: boolean | undefined,
  split: string | undefined,
  isMock: boolean,
): string {
  const provenance = isMock ? "Sample data" : "Experiment artifact";
  const splitText = split ? `Split: ${split}.` : "";
  const ciText = hasCi
    ? `Seed ${seed ?? 42} with exported confidence intervals.`
    : `Single seed (${seed ?? 42}). Differences may not repeat.`;
  return `${provenance}. ${splitText} ${ciText}`.trim();
}

function buildE1Answer(e1: E1Data | null): string {
  if (!e1 || e1.per_bank_baselines.length === 0) {
    return "Local baseline results are not available yet.";
  }
  const vals = e1.per_bank_baselines
    .map((b) => b.xgboost_pr_auc)
    .filter((v): v is number => v !== null && v !== undefined);
  const mlpVals = e1.per_bank_baselines
    .map((b) => b.local_mlp_pr_auc)
    .filter((v): v is number => v !== null && v !== undefined);
  if (vals.length === 0) return "Local baseline PR-AUC values were not exported.";
  const minX = Math.min(...vals);
  const maxX = Math.max(...vals);
  const avgM = mlpVals.length > 0 ? mlpVals.reduce((a, b) => a + b, 0) / mlpVals.length : null;
  return `Local XGBoost ranks ${e1.per_bank_baselines.length === 1 ? "this bank" : "all 4 banks"} between ${formatScore(minX)} and ${formatScore(maxX)} PR-AUC on ${e1.split}${avgM !== null ? `, ahead of local-only MLP (mean ${formatScore(avgM)})` : ""}.`;
}

function buildE2Answer(e2: E2Data | null): string {
  if (!e2) return "Federated uplift results are not available yet.";
  const rows = e2.per_bank_uplift ?? [];
  if (rows.length > 0) {
    const diffs = rows
      .map((r) =>
        r.federated_pr_auc != null && r.local_pr_auc != null
          ? r.federated_pr_auc - r.local_pr_auc
          : null,
      )
      .filter((v): v is number => v !== null);
    if (diffs.length > 0) {
      const minD = Math.min(...diffs);
      const maxD = Math.max(...diffs);
      if (maxD <= 0) {
        return `Federated Global MLP did not exceed local-only MLP PR-AUC across the visible bank scope (${formatSignedDelta(minD, 2)} to ${formatSignedDelta(maxD, 2)}).`;
      }
      return `Federated Global MLP changed PR-AUC by ${formatSignedDelta(minD, 2)} to ${formatSignedDelta(maxD, 2)} over local-only MLP on ${e2.split}.`;
    }
  }
  const localOverall = e2.overall.find((o) => o.model_family.toLowerCase().includes("local"))?.pr_auc;
  const fedOverall = e2.overall.find((o) => o.model_family.toLowerCase().includes("global"))?.pr_auc;
  if (localOverall != null && fedOverall != null) {
    const d = fedOverall - localOverall;
    return d <= 0
      ? `Federated Global MLP (${formatScore(fedOverall)}) changed by ${formatSignedDelta(d, 2)} vs local-only MLP (${formatScore(localOverall)}).`
      : `Federated Global MLP reached ${formatScore(fedOverall)} PR-AUC (${formatSignedDelta(d, 2)} over local-only MLP ${formatScore(localOverall)}).`;
  }
  return "Federated uplift comparison points were not exported.";
}

function buildE8Answer(e8: E8Data | null): string {
  if (!e8 || e8.variants.length === 0) return "Ablation results are not available yet.";
  const full = e8.variants.find((v) => v.variant.includes("full_fusion"));
  const tx = e8.variants.find((v) => v.variant.includes("transaction_only"));
  if (full?.pr_auc != null && tx?.pr_auc != null) {
    const d = full.pr_auc - tx.pr_auc;
    return `Adding local windows, Global MLP, and Channel B graph changed overall PR-AUC from ${formatScore(tx.pr_auc)} to ${formatScore(full.pr_auc)} (${formatSignedDelta(d, 2)}).`;
  }
  return `Ablation comparison covers ${e8.variants.length} model configurations.`;
}

export function ResultsTab() {
  const { roleOption } = useAppRole();
  const isBankRole = roleOption.bankId !== null;

  const e1Query = useExperimentQuery("e1");
  const e2Query = useExperimentQuery("e2");
  const e8Query = useExperimentQuery("e8");

  const e1 = e1Query.data?.data?.experiment_id === "e1" ? (e1Query.data.data as E1Data) : null;
  const e2 = e2Query.data?.data?.experiment_id === "e2" ? (e2Query.data.data as E2Data) : null;
  const e8 = e8Query.data?.data?.experiment_id === "e8" ? (e8Query.data.data as E8Data) : null;

  const e1IsMock = e1Query.data?.meta.source === "mock" || e1Query.data?.meta.source === "mixed";
  const e2IsMock = e2Query.data?.meta.source === "mock" || e2Query.data?.meta.source === "mixed";
  const e8IsMock = e8Query.data?.meta.source === "mock" || e8Query.data?.meta.source === "mixed";

  const e1Cols: readonly TableColumn<E1Data["per_bank_baselines"][number]>[] = [
    { id: "bank", header: "Bank", priority: 1, render: (b) => <BankBadge bank={b.bank_id} showName /> },
    { id: "xgb_pr", header: "XGBoost PR-AUC", numeric: true, priority: 1, render: (b) => formatScore(b.xgboost_pr_auc) },
    { id: "mlp_pr", header: "Local MLP PR-AUC", numeric: true, priority: 1, render: (b) => formatScore(b.local_mlp_pr_auc) },
    { id: "xgb_rec", header: "XGB Recall @ FPR", numeric: true, priority: 2, render: (b) => formatScore(b.xgboost_recall_at_fpr) },
    { id: "mlp_rec", header: "MLP Recall @ FPR", numeric: true, priority: 2, render: (b) => formatScore(b.local_mlp_recall_at_fpr) },
    { id: "prev", header: "Prevalence", numeric: true, priority: 1, render: (b) => formatPercent(b.prevalence, 2) },
    { id: "sup", header: "Support", numeric: true, priority: 2, render: (b) => (b.support != null ? formatCount(b.support) : "Not available") },
  ];

  const e2Cols: readonly TableColumn<Schema["E2BankUplift"]>[] = [
    { id: "bank", header: "Bank", priority: 1, render: (b) => <BankBadge bank={b.bank_id} showName /> },
    { id: "lo_pr", header: "Local MLP PR-AUC", numeric: true, priority: 1, render: (b) => formatScore(b.local_pr_auc) },
    { id: "fed_pr", header: "Federated PR-AUC", numeric: true, priority: 1, render: (b) => formatScore(b.federated_pr_auc) },
    {
      id: "delta_pr",
      header: "PR-AUC diff",
      numeric: true,
      priority: 1,
      render: (b) =>
        b.federated_pr_auc != null && b.local_pr_auc != null
          ? formatSignedDelta(b.federated_pr_auc - b.local_pr_auc, 2)
          : "Not available",
    },
    { id: "lo_rec", header: "Local recall", numeric: true, priority: 2, render: (b) => formatScore(b.local_recall_at_fpr) },
    { id: "fed_rec", header: "Fed recall", numeric: true, priority: 2, render: (b) => formatScore(b.federated_recall_at_fpr) },
    { id: "prev", header: "Prevalence", numeric: true, priority: 2, render: (b) => formatPercent(b.prevalence, 2) },
  ];

  const e8Cols: readonly TableColumn<E8Data["variants"][number]>[] = [
    { id: "var", header: "Ingredient variant", priority: 1, render: (v) => formatVariantLabel(v.variant) },
    { id: "pr", header: "PR-AUC", numeric: true, priority: 1, render: (v) => formatScore(v.pr_auc) },
    { id: "rec", header: "Recall @ FPR", numeric: true, priority: 1, render: (v) => formatScore(v.recall_at_fpr) },
    { id: "prev", header: "Prevalence", numeric: true, priority: 2, render: (v) => formatPercent(v.prevalence, 2) },
    { id: "delta", header: "Diff vs full", numeric: true, priority: 1, render: (v) => formatSignedDelta(v.delta_vs_full, 2) },
  ];

  const e2ZoomTicks = [0.2, 0.3, 0.4, 0.5];

  return (
    <div className="space-y-6">
      {/* Three-question summary header */}
      <section aria-label="Results takeaways" className="rounded-panel border border-line bg-surface p-4 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="type-section text-ink">Evaluation summary</h2>
          <div className="flex flex-wrap items-center gap-3 type-meta text-ink-muted">
            <MetricTerm term="pr_auc" />
            <MetricTerm term="recall_at_fpr" />
            <MetricTerm term="prevalence" />
          </div>
        </div>
        <ol className="space-y-1.5 type-body text-ink">
          <li>
            <strong>1. Does each bank&apos;s local model work?</strong> {buildE1Answer(e1)}
          </li>
          <li>
            <strong>2. Does federation help?</strong> {buildE2Answer(e2)}
          </li>
          <li>
            <strong>3. What does each ingredient add?</strong> {buildE8Answer(e8)}
          </li>
        </ol>
        {isBankRole ? (
          <p className="type-meta text-ink-muted">
            Bank Investigator scope shows your bank&apos;s per-bank metrics alongside consortium aggregates only.
          </p>
        ) : null}
      </section>

      {/* 1. E1: Local Baselines */}
      <DataBoundary
        isLoading={e1Query.isLoading}
        error={e1Query.error}
        data={e1}
        meta={e1Query.data?.meta}
        onRetry={() => void e1Query.refetch()}
        loadingFallback={<Skeleton className="h-[280px] w-full" />}
      >
        {(e1Data) => {
          const chartRows = e1Data.per_bank_baselines.map((b) => ({
            bankLabel: b.bank_id.replace("bank_", "Bank "),
            xgboost: b.xgboost_pr_auc ?? 0,
            localMlp: b.local_mlp_pr_auc ?? 0,
          }));
          return (
            <ChartFrame
              headingAs="h2"
              title="1. Local baselines per bank (E1)"
              subtitle={`Zero-based PR-AUC comparison on ${e1Data.split}. Compare against positive prevalence in the table view.`}
              legend={[
                { label: "Local XGBoost", colorToken: "var(--accent)" },
                { label: "Local-only MLP", colorToken: "var(--bank-b)" },
              ]}
              columns={e1Cols}
              rows={e1Data.per_bank_baselines}
              getRowId={(r) => r.bank_id}
              csv={{
                provenanceNote: seedFooter(e1Data.seed, e1Data.confidence_intervals_available, e1Data.split, e1IsMock),
                headers: ["Bank", "XGBoost PR-AUC", "Local MLP PR-AUC", "XGB Recall@FPR", "MLP Recall@FPR", "Prevalence", "Support"],
                rows: e1Data.per_bank_baselines.map((b) => [
                  b.bank_id,
                  b.xgboost_pr_auc,
                  b.local_mlp_pr_auc,
                  b.xgboost_recall_at_fpr,
                  b.local_mlp_recall_at_fpr,
                  b.prevalence,
                  b.support,
                ]),
              }}
              footerNote={seedFooter(e1Data.seed, e1Data.confidence_intervals_available, e1Data.split, e1IsMock)}
            >
              <div className="h-[230px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartRows} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
                    <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                    <XAxis dataKey="bankLabel" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} />
                    <YAxis domain={[0, 0.6]} tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} width={38} />
                    <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                    <Bar dataKey="xgboost" name="Local XGBoost PR-AUC" fill="var(--accent)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                    <Bar dataKey="localMlp" name="Local-only MLP PR-AUC" fill="var(--bank-b)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </ChartFrame>
          );
        }}
      </DataBoundary>

      {/* 2. E2: Does federation help? (Paired dot plot on zoomed axis explicitly labelled) */}
      <DataBoundary
        isLoading={e2Query.isLoading}
        error={e2Query.error}
        data={e2}
        meta={e2Query.data?.meta}
        onRetry={() => void e2Query.refetch()}
        loadingFallback={<Skeleton className="h-[280px] w-full" />}
      >
        {(e2Data) => {
          const rows = e2Data.per_bank_uplift ?? [];
          return (
            <ChartFrame
              headingAs="h2"
              title="2. Does federation help? Local-only vs federated Global MLP (E2)"
              subtitle={`Paired PR-AUC comparison on ${e2Data.split}. Note: horizontal dot axis is zoomed to [0.20, 0.50] to make small differences legible.`}
              legend={[
                { label: "Local-only MLP", colorToken: "var(--ink-muted)" },
                { label: "Federated Global MLP", colorToken: "var(--accent)" },
              ]}
              columns={e2Cols}
              rows={rows}
              getRowId={(r) => r.bank_id}
              csv={{
                provenanceNote: seedFooter(e2Data.seed, e2Data.confidence_intervals_available, e2Data.split, e2IsMock),
                headers: ["Bank", "Local MLP PR-AUC", "Federated PR-AUC", "PR-AUC Diff", "Local Recall@FPR", "Federated Recall@FPR", "Prevalence"],
                rows: rows.map((r) => [
                  r.bank_id,
                  r.local_pr_auc,
                  r.federated_pr_auc,
                  r.federated_pr_auc != null && r.local_pr_auc != null
                    ? Number((r.federated_pr_auc - r.local_pr_auc).toFixed(4))
                    : null,
                  r.local_recall_at_fpr,
                  r.federated_recall_at_fpr,
                  r.prevalence,
                ]),
              }}
              footerNote={seedFooter(e2Data.seed, e2Data.confidence_intervals_available, e2Data.split, e2IsMock)}
            >
              {rows.length === 0 ? (
                <p className="type-table text-ink-muted">
                  Per-bank paired uplift breakdown was not exported; review overall summary above.
                </p>
              ) : (
                <div className="space-y-2 pt-1">
                  <div className="grid grid-cols-[150px_1fr_140px] items-center gap-3 px-2">
                    <span className="type-meta text-ink-muted">Bank (zoomed 0.20–0.50)</span>
                    <div className="relative h-5">
                      {e2ZoomTicks.map((t) => (
                        <span
                          key={t}
                          className="absolute -translate-x-1/2 type-meta tabular-nums text-ink-faint"
                          style={{ left: `${((t - 0.2) / 0.3) * 100}%` }}
                        >
                          {t.toFixed(2)}
                        </span>
                      ))}
                    </div>
                    <span className="text-right type-meta text-ink-muted">PR-AUC diff / recall</span>
                  </div>

                  <div className="divide-y divide-line border-t border-line">
                    {rows.map((r) => {
                      const lo = r.local_pr_auc ?? 0.2;
                      const fed = r.federated_pr_auc ?? 0.2;
                      const loPct = Math.max(0, Math.min(100, ((lo - 0.2) / 0.3) * 100));
                      const fedPct = Math.max(0, Math.min(100, ((fed - 0.2) / 0.3) * 100));
                      const diff =
                        r.federated_pr_auc != null && r.local_pr_auc != null
                          ? r.federated_pr_auc - r.local_pr_auc
                          : null;
                      const isLoss = diff !== null && diff < 0;
                      return (
                        <div
                          key={r.bank_id}
                          className="grid grid-cols-[150px_1fr_140px] items-center gap-3 px-2 py-2.5 hover:bg-surface-sunken"
                        >
                          <BankBadge bank={r.bank_id} showName />
                          <div className="relative h-6 flex items-center">
                            {e2ZoomTicks.map((t) => (
                              <span
                                key={t}
                                aria-hidden="true"
                                className="absolute inset-y-0 border-l border-dashed border-line"
                                style={{ left: `${((t - 0.2) / 0.3) * 100}%` }}
                              />
                            ))}
                            <span
                              aria-hidden="true"
                              className={["absolute h-0.5", isLoss ? "bg-risk-high" : "bg-line-strong"].join(" ")}
                              style={{ left: `${Math.min(loPct, fedPct)}%`, width: `${Math.abs(fedPct - loPct)}%` }}
                            />
                            <span
                              title={`Local MLP: ${formatScore(lo)}`}
                              className="absolute h-3 w-3 -translate-x-1/2 rounded-full border-2 border-ink-muted bg-surface"
                              style={{ left: `${loPct}%` }}
                            />
                            <span
                              title={`Federated MLP: ${formatScore(fed)}`}
                              className={[
                                "absolute h-3 w-3 -translate-x-1/2 rounded-full border",
                                isLoss ? "border-risk-high bg-risk-high" : "border-accent bg-accent",
                              ].join(" ")}
                              style={{ left: `${fedPct}%` }}
                            />
                          </div>
                          <div className="text-right tabular-nums">
                            <span className={isLoss ? "type-table font-medium text-risk-high" : "type-table font-medium text-ink"}>
                              {diff !== null ? formatSignedDelta(diff, 2) : "Not available"}
                            </span>
                            <div className="type-meta text-ink-muted">
                              Rec {formatScore(r.local_recall_at_fpr)} {"->"} {formatScore(r.federated_recall_at_fpr)}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </ChartFrame>
          );
        }}
      </DataBoundary>

      {/* 3. E8: What does each ingredient add? */}
      <DataBoundary
        isLoading={e8Query.isLoading}
        error={e8Query.error}
        data={e8}
        meta={e8Query.data?.meta}
        onRetry={() => void e8Query.refetch()}
        loadingFallback={<Skeleton className="h-[280px] w-full" />}
      >
        {(e8Data) => {
          const barRows = e8Data.variants.map((v) => ({
            label: formatVariantLabel(v.variant),
            pr_auc: v.pr_auc ?? 0,
            recall_at_fpr: v.recall_at_fpr ?? 0,
          }));
          const perBankRows = e8Data.per_bank ?? [];
          return (
            <div className="space-y-4">
              <ChartFrame
                headingAs="h2"
                title="3. What does each ingredient add? System ablations (E8)"
                subtitle="Zero-based PR-AUC and recall at fixed FPR across progressive feature and cross-bank graph additions (val 2022-09-07 to 2022-09-08)."
                legend={[
                  { label: "PR-AUC", colorToken: "var(--accent)" },
                  { label: "Recall at fixed FPR", colorToken: "var(--bank-b)" },
                ]}
                columns={e8Cols}
                rows={e8Data.variants}
                getRowId={(r) => r.variant}
                csv={{
                  provenanceNote: seedFooter(e8Data.seed, e8Data.confidence_intervals_available, "val", e8IsMock),
                  headers: ["Variant", "PR-AUC", "Recall@FPR", "Prevalence", "Delta vs Full"],
                  rows: e8Data.variants.map((v) => [
                    formatVariantLabel(v.variant),
                    v.pr_auc,
                    v.recall_at_fpr,
                    v.prevalence,
                    v.delta_vs_full,
                  ]),
                }}
                footerNote={seedFooter(e8Data.seed, e8Data.confidence_intervals_available, "val (2022-09-07 to 2022-09-08)", e8IsMock)}
              >
                <div className="h-[230px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={barRows} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
                      <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                      <XAxis dataKey="label" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} />
                      <YAxis domain={[0, 0.8]} tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} width={38} />
                      <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                      <Bar dataKey="pr_auc" name="PR-AUC" fill="var(--accent)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                      <Bar dataKey="recall_at_fpr" name="Recall @ FPR" fill="var(--bank-b)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </ChartFrame>

              {perBankRows.length > 0 ? (
                <section className="rounded-panel border border-line bg-surface p-4 space-y-2">
                  <h3 className="type-section text-ink">Per-bank ablation breakdown (E8)</h3>
                  <Table
                    ariaLabel="Per-bank ablation results"
                    rows={perBankRows}
                    getRowId={(r) => `${r.bank_id}-${r.variant}`}
                    columns={[
                      { id: "b", header: "Bank", priority: 1, render: (r) => <BankBadge bank={r.bank_id} showName /> },
                      { id: "v", header: "Variant", priority: 1, render: (r) => formatVariantLabel(r.variant) },
                      { id: "pr", header: "PR-AUC", numeric: true, priority: 1, render: (r) => formatScore(r.pr_auc) },
                      { id: "rec", header: "Recall @ FPR", numeric: true, priority: 1, render: (r) => formatScore(r.recall_at_fpr) },
                      { id: "prev", header: "Prevalence", numeric: true, priority: 2, render: (r) => formatPercent(r.prevalence, 2) },
                    ]}
                    density="compact"
                  />
                </section>
              ) : null}
            </div>
          );
        }}
      </DataBoundary>
    </div>
  );
}
