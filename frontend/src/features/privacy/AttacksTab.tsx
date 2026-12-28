import {
  Bar,
  BarChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CHART_THEME } from "@/components/charts/theme";
import { ChartFrame, DataBoundary } from "@/components/domain";
import { Pill, Skeleton, type TableColumn } from "@/components/ui";
import { formatPercent, formatScore } from "@/lib/format";
import { type PrivacyData, type Schema, useExperimentQuery } from "@/lib/api/hooks";

type E5Data = Schema["E5MembershipInferenceData"];

interface AttacksTabProps {
  privacy: PrivacyData;
  isMock: boolean;
}

export function AttacksTab({ privacy, isMock }: AttacksTabProps) {
  const e5Query = useExperimentQuery("e5");
  const e5 = e5Query.data?.data?.experiment_id === "e5" ? (e5Query.data.data as E5Data) : null;
  const provenanceNote = isMock ? "Source: Sample data" : "Source: Live run output";

  const scenarios = e5?.scenarios ?? [
    {
      mode: "P0",
      attack_name: "loss_threshold_mia",
      mia_auc: privacy.attack_results.p0_mia_auc,
      advantage: privacy.attack_results.p0_mia_auc != null ? (privacy.attack_results.p0_mia_auc - 0.5) * 2 : null,
      notes: "Standard training without differential privacy noise",
    },
    {
      mode: "P2",
      attack_name: "loss_threshold_mia",
      mia_auc: privacy.attack_results.p2_mia_auc,
      advantage: privacy.attack_results.p2_mia_auc != null ? (privacy.attack_results.p2_mia_auc - 0.5) * 2 : null,
      notes: "Record-level DP-SGD training",
    },
    {
      mode: "P0_overfit_stress",
      attack_name: "loss_threshold_mia",
      mia_auc: privacy.attack_results.overfit_stress_mia_auc,
      advantage: privacy.attack_results.overfit_stress_mia_auc != null ? (privacy.attack_results.overfit_stress_mia_auc - 0.5) * 2 : null,
      notes: "Intentional high-epoch overfit stress baseline",
    },
  ];

  const normalScenarios = scenarios.filter((s) => !s.mode.toLowerCase().includes("overfit"));
  const overfitScenarios = scenarios.filter((s) => s.mode.toLowerCase().includes("overfit"));

  const withKey = e5?.token_linkage_with_key_success ?? privacy.attack_results.token_linkage_with_key_success;
  const withoutKey =
    e5?.token_linkage_without_key_success ??
    privacy.attack_results.token_linkage_without_key_success ??
    privacy.attack_results.token_linkage_attack_success;

  const miaCols: readonly TableColumn<(typeof normalScenarios)[number]>[] = [
    { id: "mode", header: "Mode", priority: 1, render: (s) => s.mode },
    { id: "atk", header: "Attack", priority: 2, render: (s) => s.attack_name },
    { id: "auc", header: "Attack AUC", numeric: true, priority: 1, render: (s) => formatScore(s.mia_auc, 2) },
    { id: "adv", header: "Advantage", numeric: true, priority: 1, render: (s) => formatScore(s.advantage, 2) },
    { id: "note", header: "Condition", priority: 2, render: (s) => s.notes },
  ];

  const attackAuditRows = [
    {
      id: "mia-normal",
      attack: "Loss-threshold membership inference (P0 vs P2)",
      knows: "Model confidence / loss values on held-out vs training transaction batches.",
      measured: "ROC AUC of distinguishing training vs non-training rows (0.50 = random guessing).",
      result: `P0 AUC ${formatScore(normalScenarios.find((s) => s.mode === "P0")?.mia_auc, 2)} vs P2 AUC ${formatScore(normalScenarios.find((s) => s.mode === "P2")?.mia_auc, 2)}.`,
      doesNotProve: "Does not prove resistance against stronger white-box gradient inversion or attribute inference.",
    },
    {
      id: "mia-stress",
      attack: "Overfit stress test (Deliberate worst case, not normal training)",
      knows: "Unregularized high-epoch model memorization signal without DP.",
      measured: "Loss-threshold attack AUC under deliberate overfitting.",
      result: `AUC ${formatScore(overfitScenarios[0]?.mia_auc, 2)}.`,
      doesNotProve: "Measures memorized worst-case behavior only; never treated as typical federated deployment.",
    },
    {
      id: "token-linkage",
      attack: "Token linkage across Channel B edges",
      knows: "Coarse amount/time buckets and frequency counts on Channel B without HMAC key, vs known key.",
      measured: "Top-1 re-identification linkage accuracy.",
      result: `Without HMAC key: ${withoutKey != null ? formatPercent(withoutKey, 1) : "Not available"} · With key: ${withKey != null ? formatPercent(withKey, 1) : "Not available"}.`,
      doesNotProve: "Does not rule out behavioural correlation when an attacker already holds external side-channel context.",
    },
  ];

  return (
    <div className="space-y-6">
      <DataBoundary
        isLoading={e5Query.isLoading}
        error={e5Query.error}
        data={scenarios}
        meta={e5Query.data?.meta}
        onRetry={() => void e5Query.refetch()}
        loadingFallback={<Skeleton className="h-[280px] w-full" />}
      >
        {() => (
          <div className="space-y-6">
            <div className="grid grid-cols-1 min-[1024px]:grid-cols-[1.35fr_1fr] gap-4 items-start">
              <ChartFrame
                headingAs="h2"
                title="Membership inference attack AUC (normal training)"
                subtitle="Evaluated on a 0.4–1.0 labelled scale where 0.50 represents random guessing."
                columns={miaCols}
                rows={normalScenarios}
                getRowId={(r) => `${r.mode}-${r.attack_name}`}
                csv={{
                  provenanceNote,
                  headers: ["Mode", "Attack", "MIA AUC", "Advantage", "Notes"],
                  rows: normalScenarios.map((s) => [s.mode, s.attack_name, s.mia_auc, s.advantage, s.notes]),
                }}
              >
                <div className="h-[220px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={normalScenarios.map((s) => ({ mode: s.mode, auc: s.mia_auc ?? 0.5 }))}
                      margin={{ top: 12, right: 16, bottom: 4, left: 0 }}
                    >
                      <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                      <XAxis dataKey="mode" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} />
                      <YAxis domain={[0.4, 1.0]} ticks={[0.4, 0.5, 0.6, 0.8, 1.0]} tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} width={40} />
                      <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                      <Bar dataKey="auc" name="Attack AUC" fill="var(--accent)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                      <ReferenceLine
                        y={0.5}
                        stroke="var(--ink)"
                        strokeDasharray="3 3"
                        label={{ value: "0.50 random guessing", position: "insideBottomRight", dy: -8, fill: "var(--ink)", fontSize: 11 }}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </ChartFrame>

              {/* Separated Overfit stress test + Token linkage */}
              <div className="space-y-4">
                <section
                  aria-label="Overfit stress test"
                  className="rounded-panel border border-risk-medium bg-surface p-4 space-y-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="type-section text-ink">Overfit stress test</h2>
                    <Pill tone="medium">Deliberate worst case, not normal training</Pill>
                  </div>
                  <p className="type-meta text-ink-muted">
                    Models trained deliberately past convergence without DP to verify attack sensitivity.
                  </p>
                  <div className="pt-1 flex items-baseline justify-between border-t border-line tabular-nums">
                    <span className="type-table text-ink">Measured stress MIA AUC</span>
                    <span className="type-figure text-risk-medium">
                      {formatScore(overfitScenarios[0]?.mia_auc, 2)}
                    </span>
                  </div>
                  <p className="type-meta text-ink-muted">
                    Reference baseline: 0.50 is random guessing; normal P2 achieved {formatScore(normalScenarios.find((s) => s.mode === "P2")?.mia_auc, 2)}.
                  </p>
                </section>

                <section
                  aria-label="Token linkage evaluation"
                  className="rounded-panel border border-line bg-surface p-4 space-y-2"
                >
                  <h2 className="type-section text-ink">Token linkage results</h2>
                  <dl className="grid grid-cols-2 gap-3 pt-1">
                    <div className="rounded-control border border-line bg-surface-sunken/50 p-2.5">
                      <dt className="type-meta text-ink-muted">Without HMAC key</dt>
                      <dd className="type-section tabular-nums text-ink">
                        {withoutKey != null ? formatPercent(withoutKey, 1) : "Not available"}
                      </dd>
                    </div>
                    <div className="rounded-control border border-line bg-surface-sunken/50 p-2.5">
                      <dt className="type-meta text-ink-muted">With shared HMAC key</dt>
                      <dd className="type-section tabular-nums text-ink">
                        {withKey != null ? formatPercent(withKey, 1) : "Not available"}
                      </dd>
                    </div>
                  </dl>
                  <p className="type-meta text-ink-muted">
                    Tokens are pseudonymous HMAC-SHA-256 digests; possessing the key reverses pseudonymity within a period.
                  </p>
                </section>
              </div>
            </div>

            {/* Structured limitation breakdown (never writes "safe" or "secure") */}
            <section aria-label="Attack methodology and bounds" className="rounded-panel border border-line bg-surface p-4 space-y-3">
              <div>
                <h2 className="type-section text-ink">Empirical threat assessment</h2>
                <p className="type-meta text-ink-muted">
                  Each test reports what the attacker observed, the measured metric, and what remains unproven.
                </p>
              </div>
              <div className="divide-y divide-line">
                {attackAuditRows.map((row) => (
                  <div key={row.id} className="py-3 first:pt-0 last:pb-0 space-y-1">
                    <h3 className="type-table font-semibold text-ink">{row.attack}</h3>
                    <div className="grid grid-cols-1 min-[768px]:grid-cols-2 gap-2 type-meta text-ink-muted">
                      <p><strong className="text-ink">Attacker knows:</strong> {row.knows}</p>
                      <p><strong className="text-ink">Measured:</strong> {row.measured}</p>
                      <p><strong className="text-ink">Result:</strong> {row.result}</p>
                      <p><strong className="text-ink">Does not prove:</strong> {row.doesNotProve}</p>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        )}
      </DataBoundary>
    </div>
  );
}
