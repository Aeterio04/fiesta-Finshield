import { useState } from "react";
import { Cpu, Lock, ShieldCheck } from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ActivityTimeline,
  BankBadge,
  ChartFrame,
  ComparisonBars,
  ContextPanel,
  DataBoundary,
  GateChecklist,
  KeyFigure,
  PrAucFigure,
  RiskBadge,
  ScoreBar,
  SectionHeader,
  SettingRow,
  SourceBadge,
  TokenChip,
} from "@/components/domain";
import { CHART_SERIES_STYLES, CHART_THEME } from "@/components/charts/theme";
import { KeyValueList, SegmentedControl } from "@/components/ui";
import type { ApiMeta } from "@/lib/api/client";

const CHART_ROWS = [
  { round: "R1", globalPrAuc: 0.21, localPrAuc: 0.18 },
  { round: "R2", globalPrAuc: 0.27, localPrAuc: 0.21 },
  { round: "R3", globalPrAuc: 0.33, localPrAuc: 0.24 },
  { round: "R4", globalPrAuc: 0.36, localPrAuc: 0.27 },
];

const SAMPLE_META: ApiMeta = {
  source: "mock",
  generated_at: "2022-09-08T12:00:00Z",
  run_id: "run-smpl-001",
  model_version: "v0.3.0-smpl",
  seeds: [42],
  notes: ["Sample data active for gallery demonstration."],
};

export function DomainSection() {
  const [boundaryState, setBoundaryState] = useState<"ok" | "loading" | "error" | "unavailable" | "empty">("ok");

  return (
    <div className="flex flex-col-reverse xl:flex-row gap-6">
      <div className="min-w-0 flex-1 space-y-6">
        <SectionHeader
          title="Domain components"
          description="Banks, risk badges, tokens, score bars, PR-AUC with mandatory prevalence, provenance badges, and charts."
        />

        <div className="flex flex-wrap items-center gap-3">
          <BankBadge bank="A" showName />
          <BankBadge bank="B" showName />
          <BankBadge bank="C" showName />
          <BankBadge bank="D" showName />
          <RiskBadge risk="high" />
          <RiskBadge risk="medium" />
          <RiskBadge risk="low" />
          <TokenChip token="smpl_acct_01_a91fc03eb4d2" networkHref="/network" />
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <SourceBadge source="live" meta={{ ...SAMPLE_META, source: "live", notes: [] }} />
          <SourceBadge source="mock" meta={SAMPLE_META} />
          <SourceBadge source="mixed" meta={{ ...SAMPLE_META, source: "mixed" }} />
          <SourceBadge source="unavailable" meta={{ ...SAMPLE_META, source: "unavailable" }} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 border-y border-line py-4">
          <PrAucFigure label="Global MLP PR-AUC" prAuc={0.36} prevalence={0.0011} splitLabel="validation" />
          <KeyFigure label="Held-out fusion recall" value="74.0%" context="Cycle 2 · Token graph + MLP" />
          <KeyFigure label="Missing metric" value="Not available" context="Pending E5 evaluation run" />
        </div>

        <div className="space-y-2 max-w-md">
          <ScoreBar label="Fused score" value={0.89} threshold={0.65} />
          <ScoreBar label="Compact" value={0.52} threshold={0.65} compact />
          <ScoreBar label="Graph hint" value={null} threshold={0.65} />
        </div>

        <ComparisonBars
          items={[
            { label: "Out/in ratio", itemValue: 0.84, typicalValue: 0.31 },
            { label: "1h velocity", itemValue: 0.67, typicalValue: 0.22 },
            { label: "Relay indicator", itemValue: 0.52, typicalValue: 0.14 },
          ]}
        />

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <GateChecklist
            items={[
              { name: "Schema compatibility", passed: true, summary: "v1.0.0 verified across 4 banks" },
              { name: "Global PR-AUC delta", passed: true, summary: "+0.050 >= -0.005" },
              { name: "Per-bank recall regression", passed: false, summary: "Bank B dropped 0.15 > 0.03" },
              { name: "Privacy budget epsilon", passed: null, summary: "Pending formal validation" },
            ]}
          />

          <div className="rounded-panel border border-line bg-surface p-4 space-y-2">
            <SettingRow icon={<ShieldCheck className="h-4 w-4" strokeWidth={1.5} />} label="Privacy mode" description="Opacus per-record DP-SGD" value="P2 active" tone="ok" />
            <SettingRow icon={<Lock className="h-4 w-4" strokeWidth={1.5} />} label="Cross-bank hint release" value="k >= 2" tone="accent" />
            <SettingRow icon={<Cpu className="h-4 w-4" strokeWidth={1.5} />} label="P3 SecAgg" value="Simulation" tone="medium" />
          </div>
        </div>

        <ChartFrame
          title="Federated validation PR-AUC (prevalence 0.11%)"
          subtitle="Validation PR-AUC across inner FedAvg rounds compared against local-only mean."
          legend={[
            { label: "Global MLP", colorToken: CHART_SERIES_STYLES[0]?.stroke ?? "var(--accent)" },
            { label: "Local-only mean", colorToken: CHART_SERIES_STYLES[1]?.stroke ?? "var(--bank-b)", dashed: true },
          ]}
          rows={CHART_ROWS}
          getRowId={(r) => r.round}
          columns={[
            { id: "round", header: "Round", render: (r) => r.round },
            { id: "global", header: "Global PR-AUC", numeric: true, render: (r) => r.globalPrAuc.toFixed(2) },
            { id: "local", header: "Local PR-AUC", numeric: true, render: (r) => r.localPrAuc.toFixed(2) },
          ]}
        >
          <div className="h-[220px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={CHART_ROWS} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                <CartesianGrid vertical={false} stroke={CHART_THEME.gridStroke} strokeDasharray={CHART_THEME.gridDasharray} />
                <XAxis dataKey="round" tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} />
                <YAxis domain={[0, 0.5]} tick={CHART_THEME.axisTick} axisLine={CHART_THEME.axisLine} tickLine={CHART_THEME.tickLine} />
                <RechartsTooltip contentStyle={CHART_THEME.tooltipStyle} />
                <Line type="monotone" dataKey="globalPrAuc" name="Global MLP" stroke={CHART_SERIES_STYLES[0]?.stroke} strokeWidth={CHART_THEME.strokeWidth} isAnimationActive={false} dot={false} />
                <Line type="monotone" dataKey="localPrAuc" name="Local-only mean" stroke={CHART_SERIES_STYLES[1]?.stroke} strokeDasharray={CHART_SERIES_STYLES[1]?.dash} strokeWidth={CHART_THEME.strokeWidth} isAnimationActive={false} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </ChartFrame>

        <div className="space-y-3">
          <SegmentedControl
            label="DataBoundary state"
            value={boundaryState}
            onChange={setBoundaryState}
            options={[
              { value: "ok", label: "Success" },
              { value: "loading", label: "Loading" },
              { value: "error", label: "Error" },
              { value: "unavailable", label: "Unavailable" },
              { value: "empty", label: "Empty" },
            ]}
          />
          <DataBoundary
            isLoading={boundaryState === "loading"}
            error={boundaryState === "error" ? new Error("Gateway timeout after 15 seconds.") : null}
            data={boundaryState === "ok" ? [{ id: "1" }] : boundaryState === "empty" ? [] : null}
            meta={boundaryState === "unavailable" ? { ...SAMPLE_META, source: "unavailable", notes: ["Not available. The E5 run has not produced results yet."] } : SAMPLE_META}
            isEmpty={(items) => items.length === 0}
            onRetry={() => setBoundaryState("ok")}
          >
            {() => (
              <div className="rounded-panel border border-line bg-surface p-4 type-body text-ink">
                DataBoundary rendered verified content.
              </div>
            )}
          </DataBoundary>
        </div>

        {/* Narrow 340px container wrapping check */}
        <div className="max-w-[340px] rounded-panel border border-line bg-surface p-4 space-y-2">
          <div className="type-meta font-medium text-ink-muted">Narrow container check (340px)</div>
          <TokenChip token="smpl_acct_01_very_long_pseudonymous_token_identifier_value" networkHref="/network" />
          <ScoreBar label="Threshold" value={0.78} threshold={0.65} />
        </div>
      </div>

      <ContextPanel title="Token context" description="340px panel / drawer below 1200px">
        <ActivityTimeline
          banner="Also flagged at another bank (k >= 2 corroboration)."
          entries={[
            {
              id: "ev1",
              title: "Blocked before leaving Bank B",
              time: "2022-09-07T06:14Z",
              status: "blocked",
              fields: [
                { label: "Message", value: "M4 Flag" },
                { label: "Rule", value: "RAW_ACCOUNT_BLOCKED", mono: true },
              ],
              actionLabel: "Inspect audit event",
              onAction: () => {},
            },
            {
              id: "ev2",
              title: "Released M6 hint",
              time: "2022-09-07T06:21Z",
              status: "passed",
              fields: [{ label: "Band", value: "2_banks" }],
            },
          ]}
        />
        <KeyValueList
          items={[
            { label: "Model", value: "v0.3.0-smpl", mono: true },
            { label: "Schema", value: "v1.0.0", mono: true },
            { label: "Token period", value: "2022-09-P1", mono: true },
          ]}
        />
      </ContextPanel>
    </div>
  );
}
