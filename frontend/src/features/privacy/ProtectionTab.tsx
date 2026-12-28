import { useState } from "react";
import { Lock, Shield, Sliders, Users } from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CHART_THEME } from "@/components/charts/theme";
import { ChartFrame, DataBoundary, MetricTerm, SettingRow } from "@/components/domain";
import { Pill, SegmentedControl, Skeleton, type TableColumn } from "@/components/ui";
import { formatCount, formatPercent, formatScore } from "@/lib/format";
import { type PrivacyData, type Schema, useExperimentQuery } from "@/lib/api/hooks";

type E3Data = Schema["E3PrivacyUtilityData"];
type ModeId = "P0" | "P1" | "P2" | "P3";

interface ProtectionTabProps {
  privacy: PrivacyData;
  isMock: boolean;
}

const MODE_OPTIONS: readonly { value: ModeId; label: string }[] = [
  { value: "P0", label: "P0 · No added noise" },
  { value: "P1", label: "P1 · Client-level noise" },
  { value: "P2", label: "P2 · Record-level DP" },
  { value: "P3", label: "P3 · Secure aggregation (simulation)" },
];

const MODE_DESCRIPTIONS: Readonly<Record<ModeId, string>> = {
  P0: "No added DP noise or masking. Used strictly as a utility baseline.",
  P1: "Noise is added to each bank's model update. The protected unit is a whole bank.",
  P2: "Noise is added during each bank's training. The protected unit is one record.",
  P3: "Simulation: the server sees only the combined update, not each bank's.",
};

const KNOWN_LIMITS = [
  "Tokens can still be linked by behaviour across repeated timing or amount patterns.",
  "One shared HMAC key (hmac_v1.json) suits only this 4-bank prototype and requires rotation per period.",
  "Record-level DP (P2) bounds single-transaction influence; it does not protect a whole customer or entity across many transfers.",
  "The central server is assumed semi-honest (honest-but-curious); cryptographic verification against a malicious server is not implemented.",
  "All data comes from the synthetic IBM AML HI-Small dataset with 4 simulated banks.",
  "The k >= 2 threshold is a release rule preventing single-bank hints; it is not formal anonymity.",
];

export function ProtectionTab({ privacy, isMock }: ProtectionTabProps) {
  const [selectedMode, setSelectedMode] = useState<ModeId>(privacy.active_mode);
  const e3Query = useExperimentQuery("e3");
  const e3 = e3Query.data?.data?.experiment_id === "e3" ? (e3Query.data.data as E3Data) : null;

  const provenanceNote = isMock ? "Source: Sample data" : "Source: Live run output";

  // Build 12 SettingRow rows cleanly for selectedMode without ever merging P1 and P2 values
  const rec = privacy.record_level_dp;
  const cli = privacy.client_level_dp;

  const settingRows = (() => {
    if (selectedMode === "P0") {
      return [
        { label: "What is protected", value: "No differential privacy noise added", tone: "neutral" as const },
        { label: "Privacy unit", value: "None", tone: "neutral" as const },
        { label: "Mechanism", value: "Standard FedAvg (baseline)", tone: "neutral" as const },
        { label: "Epsilon", value: "Not applicable", tone: "neutral" as const },
        { label: "Delta", value: "Not applicable", tone: "neutral" as const },
        { label: "Accountant", value: "Not applicable", tone: "neutral" as const },
        { label: "Clipping norm", value: "Not applicable", tone: "neutral" as const },
        { label: "Noise multiplier", value: "Not applicable", tone: "neutral" as const },
        { label: "Sampling rate", value: "Not applicable", tone: "neutral" as const },
        { label: "Steps or rounds", value: rec.steps_or_rounds != null ? formatCount(rec.steps_or_rounds) : "Not available", tone: "neutral" as const },
        { label: "Trust scoring", value: "Enabled (FedAvg / Trust-aware)", tone: "ok" as const },
        { label: "Aggregate-only visibility", value: "Off", tone: "neutral" as const },
      ];
    }
    if (selectedMode === "P1") {
      return [
        { label: "What is protected", value: "Bank-level model update participation", tone: "ok" as const },
        { label: "Privacy unit", value: cli.privacy_unit, tone: "neutral" as const },
        { label: "Mechanism", value: cli.mechanism, tone: "neutral" as const },
        { label: "Epsilon", value: cli.epsilon != null ? formatScore(cli.epsilon, 2) : "Not available", tone: "medium" as const },
        { label: "Delta", value: cli.delta != null ? String(cli.delta) : "Not available", tone: "neutral" as const },
        { label: "Accountant", value: cli.accountant ?? "Not available", tone: "neutral" as const },
        { label: "Clipping norm", value: cli.max_grad_norm != null ? formatScore(cli.max_grad_norm, 2) : "Not available", tone: "neutral" as const },
        { label: "Noise multiplier", value: cli.noise_multiplier != null ? formatScore(cli.noise_multiplier, 2) : "Not available", tone: "neutral" as const },
        { label: "Sampling rate", value: "Not applicable (full 4-bank cohort)", tone: "neutral" as const },
        { label: "Steps or rounds", value: cli.steps_or_rounds != null ? formatCount(cli.steps_or_rounds) : "Not available", tone: "neutral" as const },
        { label: "Trust scoring", value: "Enabled", tone: "ok" as const },
        { label: "Aggregate-only visibility", value: "Off", tone: "neutral" as const },
      ];
    }
    if (selectedMode === "P2") {
      return [
        { label: "What is protected", value: "Individual transaction records inside each bank", tone: "ok" as const },
        { label: "Privacy unit", value: rec.privacy_unit, tone: "neutral" as const },
        { label: "Mechanism", value: rec.mechanism, tone: "neutral" as const },
        { label: "Epsilon", value: rec.epsilon != null ? formatScore(rec.epsilon, 2) : "Not available", tone: "medium" as const },
        { label: "Delta", value: rec.delta != null ? String(rec.delta) : "Not available", tone: "neutral" as const },
        { label: "Accountant", value: rec.accountant ?? "Not available", tone: "neutral" as const },
        { label: "Clipping norm", value: rec.max_grad_norm != null ? formatScore(rec.max_grad_norm, 2) : "Not available", tone: "neutral" as const },
        { label: "Noise multiplier", value: rec.noise_multiplier != null ? formatScore(rec.noise_multiplier, 2) : "Not available", tone: "neutral" as const },
        { label: "Sampling rate", value: rec.sample_rate != null ? String(rec.sample_rate) : "Not available", tone: "neutral" as const },
        { label: "Steps or rounds", value: rec.steps_or_rounds != null ? formatCount(rec.steps_or_rounds) : "Not available", tone: "neutral" as const },
        { label: "Trust scoring", value: "Enabled", tone: "ok" as const },
        { label: "Aggregate-only visibility", value: "Off", tone: "neutral" as const },
      ];
    }
    return [
      { label: "What is protected", value: "Per-bank updates masked before summation (simulation)", tone: "medium" as const },
      { label: "Privacy unit", value: "aggregate_only_view_simulation", tone: "medium" as const },
      { label: "Mechanism", value: "Pairwise-mask Secure Aggregation (Simulation)", tone: "medium" as const },
      { label: "Epsilon", value: "Not applicable (cryptographic masking simulation)", tone: "neutral" as const },
      { label: "Delta", value: "Not applicable", tone: "neutral" as const },
      { label: "Accountant", value: "Not applicable", tone: "neutral" as const },
      { label: "Clipping norm", value: "Not applicable", tone: "neutral" as const },
      { label: "Noise multiplier", value: "Not applicable", tone: "neutral" as const },
      { label: "Sampling rate", value: "Not applicable", tone: "neutral" as const },
      { label: "Steps or rounds", value: rec.steps_or_rounds != null ? formatCount(rec.steps_or_rounds) : "Not available", tone: "neutral" as const },
      { label: "Trust scoring", value: "Off (per-client updates masked)", tone: "medium" as const },
      { label: "Aggregate-only visibility", value: "On (simulated)", tone: "medium" as const },
    ];
  })();

  const budgetCols: readonly TableColumn<Schema["BudgetCyclePoint"]>[] = [
    { id: "cycle", header: "Outer cycle", numeric: true, priority: 1, render: (c) => formatCount(c.cycle_id) },
    { id: "eps", header: "Cumulative epsilon", numeric: true, priority: 1, render: (c) => formatScore(c.cumulative_epsilon, 2) },
    { id: "delta", header: "Delta", numeric: true, priority: 2, render: (c) => (c.delta != null ? String(c.delta) : "Not available") },
    { id: "unit", header: "Privacy unit", priority: 1, render: (c) => c.privacy_unit },
  ];

  const e3Cols: readonly TableColumn<Schema["PrivacyUtilityPoint"]>[] = [
    { id: "mode", header: "Mode", priority: 1, render: (p) => p.mode },
    { id: "eps", header: "Epsilon", numeric: true, priority: 1, render: (p) => (p.epsilon != null ? formatScore(p.epsilon, 1) : "Baseline (no DP)") },
    { id: "delta", header: "Delta", numeric: true, priority: 2, render: (p) => (p.delta != null ? String(p.delta) : "Not applicable") },
    { id: "pr", header: "PR-AUC", numeric: true, priority: 1, render: (p) => formatScore(p.pr_auc, 2) },
    { id: "rec", header: "Recall @ FPR", numeric: true, priority: 1, render: (p) => formatScore(p.recall_at_fpr, 2) },
    { id: "prev", header: "Prevalence", numeric: true, priority: 2, render: (p) => formatPercent(p.prevalence, 2) },
  ];

  const recCurve = [...(e3?.record_dp_curve ?? [])].sort((a, b) => (b.epsilon ?? 0) - (a.epsilon ?? 0));
  const cliCurve = [...(e3?.client_dp_curve ?? [])].sort((a, b) => (b.epsilon ?? 0) - (a.epsilon ?? 0));
  const p0Baseline = e3?.baseline_p0;

  return (
    <div className="space-y-6">
      {/* 1. What leaves your bank (two columns) */}
      <section aria-label="What leaves a bank" className="rounded-panel border border-line bg-surface p-4 space-y-3">
        <div>
          <h2 className="type-section text-ink">What leaves your bank</h2>
          <p className="type-meta text-ink-muted prose-measure">
            Gate 1 inspects outbound traffic against a strict Pydantic allow-list before anything leaves a bank.
          </p>
        </div>

        <div className="grid grid-cols-1 min-[768px]:grid-cols-2 gap-4">
          <div className="rounded-control border border-line bg-surface-sunken/40 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="type-table font-semibold text-ink">Shared (allow-listed only)</h3>
              <Pill tone="ok">Channel A & B</Pill>
            </div>
            <ul className="space-y-1.5 type-table text-ink">
              {privacy.boundary_policy.shared.map((item) => (
                <li key={item} className="border-b border-line pb-1.5 last:border-b-0 last:pb-0">
                  {item}
                </li>
              ))}
            </ul>
          </div>

          <div className="rounded-control border border-line bg-risk-high-soft/40 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="type-table font-semibold text-ink">Never shared (fail-closed blocked)</h3>
              <Pill tone="high">Stays inside bank</Pill>
            </div>
            <ul className="space-y-1.5 type-table text-ink">
              {privacy.boundary_policy.never_shared.map((item) => (
                <li key={item} className="border-b border-line pb-1.5 last:border-b-0 last:pb-0">
                  {item}
                </li>
              ))}
            </ul>
          </div>
        </div>

        <p className="type-meta text-ink-muted">
          Allow-list audit vs <span className="font-mono-token">messages.py</span> & <span className="font-mono-token">egress_firewall.py</span>: M4 also transmits a coarse <span className="font-mono-token">typology_category</span> label alongside risk band and expiry; raw identifiers, exact amounts, exact timestamps, labels, features, M5, and <span className="font-mono-token">hmac_v1.json</span> never pass Gate 1.
        </p>
      </section>

      {/* 2 & 3. Mode selector + 12 SettingRow controls */}
      <section aria-label="Privacy protection mode configuration" className="rounded-panel border border-line bg-surface p-4 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line pb-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="type-section text-ink">Protection modes</h2>
              <Pill tone="ok">Recorded run: {privacy.active_mode}</Pill>
              <MetricTerm term="privacy_budget" />
            </div>
            <p className="type-meta text-ink-muted">
              Viewing recorded run. This does not change the system.
            </p>
          </div>
          <SegmentedControl
            label="Inspect protection mode"
            value={selectedMode}
            onChange={setSelectedMode}
            options={MODE_OPTIONS}
          />
        </div>

        <p className="rounded-control border border-line bg-surface-sunken px-3 py-2 type-table text-ink">
          <strong>{selectedMode}:</strong> {MODE_DESCRIPTIONS[selectedMode]}
        </p>

        <div className="divide-y divide-line">
          {settingRows.map((row, idx) => (
            <SettingRow
              key={row.label}
              icon={
                idx < 3 ? (
                  <Shield className="h-4 w-4" strokeWidth={1.5} />
                ) : idx < 9 ? (
                  <Sliders className="h-4 w-4" strokeWidth={1.5} />
                ) : idx === 10 ? (
                  <Users className="h-4 w-4" strokeWidth={1.5} />
                ) : (
                  <Lock className="h-4 w-4" strokeWidth={1.5} />
                )
              }
              label={row.label}
              value={row.value}
              tone={row.tone}
            />
          ))}
        </div>
      </section>

      {/* 4. Cumulative budget across cycles (strictly separate panels per unit) */}
      <div className="grid grid-cols-1 min-[1024px]:grid-cols-2 gap-4">
        <ChartFrame
          headingAs="h2"
          title="Cumulative budget: Record-level DP (P2)"
          subtitle={`Privacy unit: ${rec.privacy_unit}. Delta: ${rec.delta ?? "Not available"}. Accountant: ${rec.accountant ?? "Not available"}.`}
          columns={budgetCols}
          rows={rec.cumulative_by_cycle ?? []}
          getRowId={(r) => `rec-${r.cycle_id}`}
          csv={{
            provenanceNote,
            headers: ["Cycle", "Cumulative Epsilon (P2)", "Delta", "Privacy Unit"],
            rows: (rec.cumulative_by_cycle ?? []).map((c) => [c.cycle_id, c.cumulative_epsilon, c.delta, c.privacy_unit]),
          }}
        >
          {(rec.cumulative_by_cycle ?? []).length === 0 ? (
            <p className="type-table text-ink-muted">
              Per-cycle cumulative epsilon series was not exported for P2 (final epsilon: {formatScore(rec.epsilon, 2)}).
            </p>
          ) : (
            <div className="h-[200px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={rec.cumulative_by_cycle} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
                  <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                  <XAxis dataKey="cycle_id" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} tickFormatter={(v) => `Cycle ${String(v)}`} />
                  <YAxis tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} width={36} />
                  <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                  <Line type="monotone" dataKey="cumulative_epsilon" name="Record epsilon (P2)" stroke="var(--accent)" strokeWidth={2.5} dot={{ r: 3 }} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </ChartFrame>

        <ChartFrame
          headingAs="h2"
          title="Cumulative budget: Client-level DP (P1)"
          subtitle={`Privacy unit: ${cli.privacy_unit}. Delta: ${cli.delta ?? "Not available"}. Never combined with record-level epsilon.`}
          columns={budgetCols}
          rows={cli.cumulative_by_cycle ?? []}
          getRowId={(r) => `cli-${r.cycle_id}`}
          csv={{
            provenanceNote,
            headers: ["Cycle", "Cumulative Epsilon (P1)", "Delta", "Privacy Unit"],
            rows: (cli.cumulative_by_cycle ?? []).map((c) => [c.cycle_id, c.cumulative_epsilon, c.delta, c.privacy_unit]),
          }}
        >
          {(cli.cumulative_by_cycle ?? []).length === 0 ? (
            <p className="type-table text-ink-muted">
              Per-cycle cumulative epsilon series was not exported for P1 ({cli.notes ?? "inactive in P2-only run"}).
            </p>
          ) : (
            <div className="h-[200px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={cli.cumulative_by_cycle} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
                  <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                  <XAxis dataKey="cycle_id" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} tickFormatter={(v) => `Cycle ${String(v)}`} />
                  <YAxis tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} width={36} />
                  <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                  <Line type="monotone" dataKey="cumulative_epsilon" name="Client epsilon (P1)" stroke="var(--bank-b)" strokeWidth={2.5} dot={{ r: 3 }} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </ChartFrame>
      </div>

      {/* 5. Privacy vs Usefulness (E3) - separate panels per privacy unit */}
      <DataBoundary
        isLoading={e3Query.isLoading}
        error={e3Query.error}
        data={e3}
        meta={e3Query.data?.meta}
        onRetry={() => void e3Query.refetch()}
        loadingFallback={<Skeleton className="h-[280px] w-full" />}
      >
        {(e3Data) => (
          <div className="space-y-4">
            <div className="grid grid-cols-1 min-[1024px]:grid-cols-2 gap-4">
              <ChartFrame
                headingAs="h2"
                title="Privacy vs usefulness: Record-level DP (E3)"
                subtitle={`Unit: transaction_record · Positive prevalence: ${formatPercent(recCurve[0]?.prevalence ?? p0Baseline?.prevalence, 2)}.`}
                legend={[
                  { label: "PR-AUC", colorToken: "var(--accent)" },
                  { label: "Recall at fixed FPR", colorToken: "var(--bank-b)", dashed: true },
                  { label: "P0 baseline PR-AUC", colorToken: "var(--ink-faint)", dashed: true },
                ]}
                columns={e3Cols}
                rows={recCurve}
                getRowId={(r) => `${r.mode}-${r.epsilon ?? "base"}`}
                csv={{
                  provenanceNote,
                  headers: ["Mode", "Privacy Unit", "Epsilon", "Delta", "PR-AUC", "Recall@FPR", "Prevalence"],
                  rows: recCurve.map((p) => [p.mode, p.privacy_unit, p.epsilon, p.delta, p.pr_auc, p.recall_at_fpr, p.prevalence]),
                }}
                footerNote="Smaller epsilon means stronger privacy. Axis shows record-level epsilon only."
              >
                {recCurve.length === 0 ? (
                  <p className="type-table text-ink-muted">No record-level E3 curve exported.</p>
                ) : (
                  <div className="h-[220px] w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={recCurve} margin={{ top: 10, right: 14, bottom: 4, left: 0 }}>
                        <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                        <XAxis dataKey="epsilon" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} tickFormatter={(v) => `eps=${String(v)}`} />
                        <YAxis domain={[0, 0.8]} tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} width={36} />
                        <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                        {p0Baseline?.pr_auc != null ? (
                          <ReferenceLine
                            y={p0Baseline.pr_auc}
                            stroke="var(--ink-faint)"
                            strokeDasharray="3 3"
                            label={{ value: `P0 PR-AUC ${formatScore(p0Baseline.pr_auc)}`, position: "insideTopRight", fill: "var(--ink-muted)", fontSize: 11 }}
                          />
                        ) : null}
                        <Line type="monotone" dataKey="pr_auc" name="PR-AUC" stroke="var(--accent)" strokeWidth={2.5} dot={{ r: 3 }} isAnimationActive={false} />
                        <Line type="monotone" dataKey="recall_at_fpr" name="Recall @ FPR" stroke="var(--bank-b)" strokeWidth={2} strokeDasharray="5 3" dot={{ r: 3 }} isAnimationActive={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </ChartFrame>

              <ChartFrame
                headingAs="h2"
                title="Privacy vs usefulness: Client-level DP (E3)"
                subtitle={`Unit: participating_client · Positive prevalence: ${formatPercent(cliCurve[0]?.prevalence ?? p0Baseline?.prevalence, 2)}.`}
                legend={[
                  { label: "PR-AUC", colorToken: "var(--accent)" },
                  { label: "Recall at fixed FPR", colorToken: "var(--bank-b)", dashed: true },
                  { label: "P0 baseline PR-AUC", colorToken: "var(--ink-faint)", dashed: true },
                ]}
                columns={e3Cols}
                rows={cliCurve}
                getRowId={(r) => `${r.mode}-${r.epsilon ?? "base"}`}
                csv={{
                  provenanceNote,
                  headers: ["Mode", "Privacy Unit", "Epsilon", "Delta", "PR-AUC", "Recall@FPR", "Prevalence"],
                  rows: cliCurve.map((p) => [p.mode, p.privacy_unit, p.epsilon, p.delta, p.pr_auc, p.recall_at_fpr, p.prevalence]),
                }}
                footerNote="Smaller epsilon means stronger privacy. Axis shows client-level epsilon only."
              >
                {cliCurve.length === 0 ? (
                  <p className="type-table text-ink-muted">No client-level E3 curve exported.</p>
                ) : (
                  <div className="h-[220px] w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={cliCurve} margin={{ top: 10, right: 14, bottom: 4, left: 0 }}>
                        <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                        <XAxis dataKey="epsilon" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} tickFormatter={(v) => `eps=${String(v)}`} />
                        <YAxis domain={[0, 0.8]} tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} width={36} />
                        <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                        {p0Baseline?.pr_auc != null ? (
                          <ReferenceLine
                            y={p0Baseline.pr_auc}
                            stroke="var(--ink-faint)"
                            strokeDasharray="3 3"
                            label={{ value: `P0 PR-AUC ${formatScore(p0Baseline.pr_auc)}`, position: "insideTopRight", fill: "var(--ink-muted)", fontSize: 11 }}
                          />
                        ) : null}
                        <Line type="monotone" dataKey="pr_auc" name="PR-AUC" stroke="var(--accent)" strokeWidth={2.5} dot={{ r: 3 }} isAnimationActive={false} />
                        <Line type="monotone" dataKey="recall_at_fpr" name="Recall @ FPR" stroke="var(--bank-b)" strokeWidth={2} strokeDasharray="5 3" dot={{ r: 3 }} isAnimationActive={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </ChartFrame>
            </div>
            <p className="type-meta text-ink-muted">{e3Data.p3_simulation_note}</p>
          </div>
        )}
      </DataBoundary>

      {/* 6. Limits, in plain words (visible directly on Protection tab) */}
      <section aria-label="Privacy and architecture limits" className="rounded-panel border border-line bg-surface p-4 space-y-2.5">
        <h2 className="type-section text-ink">Limits, in plain words</h2>
        <ul className="list-disc pl-5 space-y-1.5 type-body text-ink">
          {KNOWN_LIMITS.map((limit) => (
            <li key={limit} className="prose-measure">
              {limit}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
