import { useEffect, useMemo, useState } from "react";
import { Pause, Play, SkipBack, SkipForward } from "lucide-react";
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
import { BankBadge, ChartFrame } from "@/components/domain";
import { Button, EmptyState, Pill, SegmentedControl, type TableColumn } from "@/components/ui";
import { formatCount, formatPercent, formatScore, formatSignedDelta } from "@/lib/format";
import type { Schema } from "@/lib/api/hooks";

type E7Data = Schema["E7HeldoutTypologyData"];
type E7RoundRow = Schema["E7RoundRecall"];

interface TypologyReplayChartProps {
  data: E7Data;
  isMock: boolean;
}

function buildTakeawaySentence(
  activeRound: E7RoundRow | undefined,
  controlRecall: number | null | undefined,
): string {
  if (!activeRound) {
    return "Round metrics are not available to compare Fusion against Graph only.";
  }
  const f = activeRound.fusion_recall;
  const g = activeRound.graph_only_recall;
  const m = activeRound.mlp_only_recall;
  if (f === null || f === undefined || g === null || g === undefined) {
    return "Insufficient recall metrics at this round to compare Fusion against Graph only.";
  }
  if (f <= g) {
    return `At round ${activeRound.round}, Fusion (${formatScore(f)}) did not improve on Graph only (${formatScore(g)}).`;
  }
  if (m !== null && m !== undefined && f <= m) {
    return `At round ${activeRound.round}, Fusion (${formatScore(f)}) did not improve on MLP only (${formatScore(m)}).`;
  }
  const vsGraph = formatSignedDelta(f - g, 2);
  const vsCtrl =
    controlRecall !== null && controlRecall !== undefined
      ? ` and local-only control (${formatScore(controlRecall)}) by ${formatSignedDelta(f - controlRecall, 2)}`
      : "";
  return `At round ${activeRound.round}, Fusion (${formatScore(f)}) outperformed Graph only (${formatScore(g)}) by ${vsGraph}${vsCtrl}.`;
}

export function TypologyReplayChart({ data, isMock }: TypologyReplayChartProps) {
  const rounds = data.round_results;
  const lastIdx = Math.max(0, rounds.length - 1);

  const [stepIdx, setStepIdx] = useState<number>(lastIdx);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<"1x" | "2x">("1x");
  const [reducedMotion, setReducedMotion] = useState<boolean>(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false,
  );

  // Sync reduced-motion media query
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return undefined;
    }
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => {
      setReducedMotion(mq.matches);
      if (mq.matches) setPlaying(false);
    };
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  useEffect(() => {
    if (!playing || reducedMotion || rounds.length <= 1) return undefined;
    const ms = speed === "2x" ? 450 : 900;
    const id = window.setInterval(() => {
      setStepIdx((prev) => {
        if (prev >= rounds.length - 1) {
          setPlaying(false);
          return prev;
        }
        return prev + 1;
      });
    }, ms);
    return () => window.clearInterval(id);
  }, [playing, reducedMotion, rounds.length, speed]);

  const clampedIdx = Math.min(stepIdx, lastIdx);
  const visibleRounds = useMemo(
    () => rounds.slice(0, clampedIdx + 1),
    [clampedIdx, rounds],
  );
  const activeRound = rounds[clampedIdx];
  const seedingMarkerRound =
    data.seeding_round !== null &&
    data.seeding_round !== undefined &&
    visibleRounds.some((r) => r.round === data.seeding_round)
      ? data.seeding_round
      : null;

  const hasPrecisionOrFpr = rounds.some(
    (r) =>
      r.fusion_precision !== null && r.fusion_precision !== undefined ||
      r.graph_only_precision !== null && r.graph_only_precision !== undefined ||
      r.mlp_only_precision !== null && r.mlp_only_precision !== undefined ||
      r.fusion_fpr !== null && r.fusion_fpr !== undefined,
  );

  const tableRows = useMemo(
    () =>
      rounds.map((r) => ({
        ...r,
        control_recall: data.local_only_control_recall,
        fusion_vs_control:
          r.fusion_recall !== null &&
          r.fusion_recall !== undefined &&
          data.local_only_control_recall !== null &&
          data.local_only_control_recall !== undefined
            ? r.fusion_recall - data.local_only_control_recall
            : null,
      })),
    [data.local_only_control_recall, rounds],
  );

  const tableCols: readonly TableColumn<(typeof tableRows)[number]>[] = [
    {
      id: "round",
      header: "Round",
      numeric: true,
      priority: 1,
      render: (r) => formatCount(r.round),
    },
    {
      id: "control",
      header: "Local control",
      numeric: true,
      priority: 2,
      render: (r) => formatScore(r.control_recall),
    },
    {
      id: "mlp",
      header: "MLP only recall",
      numeric: true,
      priority: 1,
      render: (r) => formatScore(r.mlp_only_recall),
    },
    {
      id: "graph",
      header: "Graph only recall",
      numeric: true,
      priority: 1,
      render: (r) => formatScore(r.graph_only_recall),
    },
    {
      id: "fusion",
      header: "Fusion recall",
      numeric: true,
      priority: 1,
      render: (r) => formatScore(r.fusion_recall),
    },
    ...(hasPrecisionOrFpr
      ? [
          {
            id: "fusion_prec",
            header: "Fusion prec.",
            numeric: true,
            priority: 2 as const,
            render: (r: (typeof tableRows)[number]) => formatScore(r.fusion_precision),
          },
        ]
      : []),
    {
      id: "diff",
      header: "Fusion vs ctrl",
      numeric: true,
      priority: 1,
      render: (r) =>
        r.fusion_vs_control !== null ? formatSignedDelta(r.fusion_vs_control, 2) : "Not available",
    },
  ];

  const readoutSeries = [
    {
      label: "Fusion (Local + Global + Graph)",
      recall: activeRound?.fusion_recall,
      precision: activeRound?.fusion_precision,
      fpr: activeRound?.fusion_fpr,
      accentClass: "border-l-2 border-l-accent pl-2.5",
    },
    {
      label: "Graph only (Channel B)",
      recall: activeRound?.graph_only_recall,
      precision: activeRound?.graph_only_precision,
      fpr: activeRound?.graph_only_fpr,
      accentClass: "border-l-2 border-l-bank-d pl-2.5",
    },
    {
      label: "MLP only (FedAvg)",
      recall: activeRound?.mlp_only_recall,
      precision: activeRound?.mlp_only_precision,
      fpr: activeRound?.mlp_only_fpr,
      accentClass: "border-l-2 border-l-bank-b pl-2.5",
    },
  ];

  const takeaway = buildTakeawaySentence(activeRound, data.local_only_control_recall);

  const handleTogglePlay = () => {
    if (reducedMotion) return;
    if (playing) {
      setPlaying(false);
    } else {
      if (clampedIdx >= lastIdx) {
        setStepIdx(0);
      }
      setPlaying(true);
    }
  };

  const bankCurves = data.per_bank_curves ?? [];

  if (rounds.length === 0) {
    return (
      <div className="space-y-4">
        <div className="rounded-control border border-line bg-surface-sunken px-3 py-2 flex flex-wrap items-center justify-between gap-2">
          <p className="type-table font-medium text-ink">{takeaway}</p>
          {isMock ? <Pill tone="medium">Sample data</Pill> : null}
        </div>
        <EmptyState
          title="No typology round results"
          description="Not available. Run the E7 held-out typology benchmark to generate round curves."
        />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Deterministic comparison takeaway */}
      <div className="rounded-control border border-line bg-surface-sunken px-3 py-2 flex flex-wrap items-center justify-between gap-2">
        <p className="type-table font-medium text-ink">{takeaway}</p>
        {isMock ? <Pill tone="medium">Sample data</Pill> : null}
      </div>

      {/* Main ChartFrame + adjacent round readout */}
      <ChartFrame
        title={`Cross-bank recall progression for held-out ${data.held_out_typology}`}
        subtitle="Recall by federated round on a fixed [0, 1] scale compared against local-only control. No synthetic target threshold is drawn."
        headingAs="h2"
        legend={[
          { label: "Fusion (thick solid)", colorToken: "var(--accent)" },
          { label: "Graph only (dashed)", colorToken: "var(--bank-d)", dashed: true },
          { label: "MLP only (solid)", colorToken: "var(--bank-b)" },
          { label: "Local-only control", colorToken: "var(--ink-faint)", dashed: true },
        ]}
        columns={tableCols}
        rows={tableRows}
        getRowId={(r) => String(r.round)}
      >
        <div className="grid grid-cols-1 min-[1024px]:grid-cols-[1fr_280px] gap-4 items-start">
          <div className="space-y-3">
            <div className="h-[260px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={visibleRounds}
                  margin={{ top: 12, right: 16, bottom: 8, left: 0 }}
                >
                  <CartesianGrid
                    vertical={false}
                    stroke={CHART_THEME.gridStroke}
                    strokeDasharray={CHART_THEME.gridDasharray}
                  />
                  <XAxis
                    dataKey="round"
                    tick={CHART_THEME.axisTick}
                    axisLine={CHART_THEME.axisLine}
                    tickLine={CHART_THEME.tickLine}
                    tickFormatter={(v) => `R${String(v)}`}
                  />
                  <YAxis
                    domain={[0, 1]}
                    ticks={[0, 0.25, 0.5, 0.75, 1]}
                    tick={CHART_THEME.axisTick}
                    axisLine={CHART_THEME.axisLine}
                    tickLine={CHART_THEME.tickLine}
                    width={42}
                  />
                  <RechartsTooltip
                    contentStyle={CHART_THEME.tooltipStyle}
                    formatter={(val, name) => [
                      typeof val === "number" ? formatScore(val) : "Not available",
                      String(name),
                    ]}
                    labelFormatter={(label) => `Round ${String(label)}`}
                  />
                  {data.local_only_control_recall !== null &&
                  data.local_only_control_recall !== undefined ? (
                    <ReferenceLine
                      y={data.local_only_control_recall}
                      stroke="var(--ink-faint)"
                      strokeDasharray="2 3"
                      label={{
                        value: `Local control ${formatScore(data.local_only_control_recall)}`,
                        position: "insideBottomRight",
                        fill: "var(--ink-muted)",
                        fontSize: 11,
                      }}
                    />
                  ) : null}
                  {seedingMarkerRound !== null ? (
                    <ReferenceLine
                      x={seedingMarkerRound}
                      stroke="var(--ink-muted)"
                      strokeDasharray="4 4"
                      label={{
                        value: "Seed bank observed",
                        position: "insideTopLeft",
                        fill: "var(--ink-muted)",
                        fontSize: 11,
                      }}
                    />
                  ) : null}
                  <Line
                    type="monotone"
                    dataKey="mlp_only_recall"
                    name="MLP only"
                    stroke="var(--bank-b)"
                    strokeWidth={2}
                    dot={{ r: 3 }}
                    isAnimationActive={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="graph_only_recall"
                    name="Graph only"
                    stroke="var(--bank-d)"
                    strokeWidth={2}
                    strokeDasharray="6 4"
                    dot={{ r: 3 }}
                    isAnimationActive={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="fusion_recall"
                    name="Fusion"
                    stroke="var(--accent)"
                    strokeWidth={3.5}
                    dot={{ r: 4 }}
                    isAnimationActive={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>

            {/* Replay player */}
            <div
              role="region"
              aria-label="Replay controls"
              className="rounded-control border border-line bg-surface-sunken px-3 py-2 flex flex-wrap items-center justify-between gap-3"
            >
              <div className="flex flex-wrap items-center gap-2">
                <Pill tone="neutral">Replay of a recorded run</Pill>
                {!reducedMotion ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={handleTogglePlay}
                    disabled={rounds.length <= 1}
                    icon={
                      playing ? (
                        <Pause className="h-3.5 w-3.5" strokeWidth={1.5} />
                      ) : (
                        <Play className="h-3.5 w-3.5" strokeWidth={1.5} />
                      )
                    }
                  >
                    {playing ? "Pause" : "Play"}
                  </Button>
                ) : (
                  <span className="type-meta text-ink-muted">
                    Reduced motion active: step controls only.
                  </span>
                )}
                <Button
                  variant="secondary"
                  size="sm"
                  aria-label="Step back"
                  onClick={() => {
                    setPlaying(false);
                    setStepIdx((i) => Math.max(0, i - 1));
                  }}
                  disabled={clampedIdx <= 0}
                  icon={<SkipBack className="h-3.5 w-3.5" strokeWidth={1.5} />}
                />
                <Button
                  variant="secondary"
                  size="sm"
                  aria-label="Step forward"
                  onClick={() => {
                    setPlaying(false);
                    setStepIdx((i) => Math.min(lastIdx, i + 1));
                  }}
                  disabled={clampedIdx >= lastIdx}
                  icon={<SkipForward className="h-3.5 w-3.5" strokeWidth={1.5} />}
                />
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <label className="inline-flex items-center gap-2 type-meta text-ink-muted">
                  <span>
                    Round {activeRound ? activeRound.round : "—"} ({clampedIdx + 1}/{rounds.length})
                  </span>
                  <input
                    type="range"
                    aria-label="Replay round scrubber"
                    min={0}
                    max={lastIdx}
                    step={1}
                    value={clampedIdx}
                    onChange={(e) => {
                      setPlaying(false);
                      setStepIdx(Number(e.target.value));
                    }}
                    className="w-28 accent-[var(--accent)]"
                  />
                </label>

                {!reducedMotion ? (
                  <SegmentedControl
                    label="Replay speed"
                    value={speed}
                    onChange={setSpeed}
                    options={[
                      { value: "1x", label: "1x" },
                      { value: "2x", label: "2x" },
                    ]}
                  />
                ) : null}
              </div>
            </div>
          </div>

          {/* Readout beside chart for active round */}
          <aside
            aria-label="Current round readout"
            className="rounded-control border border-line bg-surface p-3 space-y-3"
          >
            <div className="flex items-center justify-between border-b border-line pb-2">
              <span className="type-table font-medium text-ink">
                Round {activeRound ? activeRound.round : "Not available"}
              </span>
              <span className="type-meta tabular-nums text-ink-muted">
                Control: {formatScore(data.local_only_control_recall)}
              </span>
            </div>

            <div className="space-y-3">
              {readoutSeries.map((s) => {
                const diff =
                  s.recall !== null &&
                  s.recall !== undefined &&
                  data.local_only_control_recall !== null &&
                  data.local_only_control_recall !== undefined
                    ? s.recall - data.local_only_control_recall
                    : null;
                return (
                  <div key={s.label} className={s.accentClass}>
                    <div className="type-meta text-ink-muted">{s.label}</div>
                    <div className="mt-0.5 flex items-baseline justify-between gap-2 tabular-nums">
                      <span className="type-section text-ink">
                        {formatScore(s.recall)}
                      </span>
                      <span className="type-meta text-ink-muted">
                        {diff !== null ? `${formatSignedDelta(diff, 2)} vs ctrl` : "Diff: Not available"}
                      </span>
                    </div>
                    {s.precision !== null && s.precision !== undefined ? (
                      <div className="type-meta tabular-nums text-ink-muted">
                        Precision: {formatScore(s.precision)}
                      </div>
                    ) : null}
                    {s.fpr !== null && s.fpr !== undefined ? (
                      <div className="type-meta tabular-nums text-ink-muted">
                        FPR: {formatPercent(s.fpr)}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>

            {data.seeding_round === null || data.seeding_round === undefined ? (
              <p className="border-t border-line pt-2 type-meta text-ink-muted">
                Exact seeding round marker was not exported in this artifact.
              </p>
            ) : null}
          </aside>
        </div>
      </ChartFrame>

      {/* Small multiples per receiving bank on the same [0, 1] Y scale */}
      <section aria-label="Per-receiving-bank trajectories" className="space-y-3">
        <div>
          <h2 className="type-section text-ink">Receiving banks (shared scale)</h2>
          <p className="type-meta text-ink-muted">
            One small multiple per receiving bank plotted on the same [0, 1] recall axis.
          </p>
        </div>

        {bankCurves.length === 0 ? (
          <div className="rounded-panel border border-line bg-surface p-4 type-table text-ink-muted">
            Per-receiving-bank curves are not available in this exported artifact. Showing aggregate receiving-bank performance above.
          </div>
        ) : (
          <div className="grid grid-cols-1 min-[768px]:grid-cols-3 gap-4">
            {bankCurves.map((bank) => {
              const bankVisible = bank.round_results.slice(0, clampedIdx + 1);
              return (
                <div
                  key={bank.bank_id}
                  className="rounded-panel border border-line bg-surface p-3 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <BankBadge bank={bank.bank_id} showName />
                    <span className="type-meta tabular-nums text-ink-muted">
                      {bank.support !== null && bank.support !== undefined
                        ? `${formatCount(bank.support)} positives`
                        : "Support: N/A"}
                    </span>
                  </div>
                  <div className="h-[160px] w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart
                        data={bankVisible}
                        margin={{ top: 8, right: 8, bottom: 4, left: 0 }}
                      >
                        <CartesianGrid
                          vertical={false}
                          stroke={CHART_THEME.gridStroke}
                          strokeDasharray={CHART_THEME.gridDasharray}
                        />
                        <XAxis
                          dataKey="round"
                          tick={CHART_THEME.axisTick}
                          axisLine={CHART_THEME.axisLine}
                          tickLine={CHART_THEME.tickLine}
                          tickFormatter={(v) => `R${String(v)}`}
                        />
                        <YAxis
                          domain={[0, 1]}
                          ticks={[0, 0.5, 1]}
                          tick={CHART_THEME.axisTick}
                          axisLine={CHART_THEME.axisLine}
                          tickLine={CHART_THEME.tickLine}
                          width={34}
                        />
                        {bank.local_only_control_recall !== null &&
                        bank.local_only_control_recall !== undefined ? (
                          <ReferenceLine
                            y={bank.local_only_control_recall}
                            stroke="var(--ink-faint)"
                            strokeDasharray="2 3"
                          />
                        ) : null}
                        <Line
                          type="monotone"
                          dataKey="mlp_only_recall"
                          stroke="var(--bank-b)"
                          strokeWidth={1.75}
                          dot={false}
                          isAnimationActive={false}
                        />
                        <Line
                          type="monotone"
                          dataKey="graph_only_recall"
                          stroke="var(--bank-d)"
                          strokeWidth={1.75}
                          strokeDasharray="5 3"
                          dot={false}
                          isAnimationActive={false}
                        />
                        <Line
                          type="monotone"
                          dataKey="fusion_recall"
                          stroke="var(--accent)"
                          strokeWidth={3}
                          dot={{ r: 3 }}
                          isAnimationActive={false}
                        />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                  <p className="type-meta tabular-nums text-ink-muted">
                    Control: {formatScore(bank.local_only_control_recall)} · Prev:{" "}
                    {bank.prevalence !== null && bank.prevalence !== undefined
                      ? formatPercent(bank.prevalence, 2)
                      : "Not available"}
                  </p>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
