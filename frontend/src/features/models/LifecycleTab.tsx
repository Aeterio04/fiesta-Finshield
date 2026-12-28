import { useMemo, useState } from "react";
import { CheckCircle2, Play, RotateCcw, XCircle } from "lucide-react";
import {
  ActivityTimeline,
  BankBadge,
  MetricTerm,
  type TimelineEntry,
} from "@/components/domain";
import { Button, Pill, Select, Table, type TableColumn } from "@/components/ui";
import { formatBucketLabel, formatCount, formatPercent, formatScore, formatSignedDelta } from "@/lib/format";
import type { ModelsLifecycleData, Schema } from "@/lib/api/hooks";
import { RegistryDrawer } from "./RegistryDrawer";

type ModelVersion = Schema["ModelVersion"];

interface LifecycleTabProps {
  data: ModelsLifecycleData;
  isBankRole: boolean;
  bankId: string | null;
}

const EXPECTED_GATES_ORDER = [
  "schema_compatibility",
  "global_pr_auc_delta",
  "global_recall_at_fpr",
  "per_bank_recall_regression",
  "fpr_alert_budget",
  "calibration_brier_delta",
  "privacy_budget",
  "finite_tensors",
  "checksum",
];

const GATE_LABELS: Readonly<Record<string, string>> = {
  schema_compatibility: "Schema compatibility",
  global_pr_auc_delta: "Global PR-AUC",
  global_recall_at_fpr: "Global recall",
  per_bank_recall_regression: "Per-bank regression",
  fpr_alert_budget: "False-positive rate",
  calibration_brier_delta: "Calibration",
  privacy_budget: "Privacy budget",
  finite_tensors: "Finite tensors",
  checksum: "Checksum",
};

const EXPECTED_CYCLE_WINDOWS: Readonly<Record<number, { train: string; eval: string }>> = {
  1: { train: "2022-09-01..2022-09-03", eval: "2022-09-03..2022-09-05" },
  2: { train: "2022-09-01..2022-09-05", eval: "2022-09-05..2022-09-07" },
  3: { train: "2022-09-01..2022-09-07", eval: "2022-09-07..2022-09-09" },
};

function formatStatusLabel(v: ModelVersion, activeVersion?: string | null, rollbackCand?: string | null): { label: string; tone: "ok" | "high" | "medium" | "neutral" } {
  if (v.version === activeVersion || v.alias === "production") return { label: "Production", tone: "ok" };
  if (v.status === "rejected") return { label: "Rejected", tone: "high" };
  if (v.status === "rolled_back") return { label: "Rolled back", tone: "medium" };
  if (v.version === rollbackCand || v.alias === "rollback_candidate") return { label: "Previous", tone: "neutral" };
  return { label: "Previous", tone: "neutral" };
}

function formatGateVal(val: unknown): string {
  if (val === null || val === undefined) return "Not available";
  if (typeof val === "boolean") return val ? "True" : "False";
  if (typeof val === "number") return Number.isInteger(val) ? String(val) : val.toFixed(3);
  return String(val);
}

export function LifecycleTab({ data, isBankRole, bankId }: LifecycleTabProps) {
  const prodVersion = useMemo(
    () =>
      data.versions.find((v) => v.version === data.active_version) ??
      data.versions.find((v) => v.alias === "production") ??
      null,
    [data.active_version, data.versions],
  );

  const [drawerVersion, setDrawerVersion] = useState<ModelVersion | null>(null);
  const [gateVersionId, setGateVersionId] = useState<string>(
    data.latest_rejection?.version ?? prodVersion?.version ?? data.versions[0]?.version ?? "",
  );
  const [compareLeft, setCompareLeft] = useState<string>(
    prodVersion?.version ?? data.versions[data.versions.length - 1]?.version ?? "",
  );
  const [compareRight, setCompareRight] = useState<string>(
    data.rollback_candidate_version ??
      data.versions.find((v) => v.version !== prodVersion?.version)?.version ??
      "",
  );
  const [drillStep, setDrillStep] = useState<number>(0);

  const gateVersion =
    data.versions.find((v) => v.version === gateVersionId) ?? prodVersion ?? data.versions[0] ?? null;

  // Production bank verification note
  const expectedCount = prodVersion?.expected_bank_count ?? 4;
  const verifiedCount = prodVersion?.verified_bank_count ?? (prodVersion?.verified_banks ?? []).length;
  const missingBankText = useMemo(() => {
    if (!prodVersion || verifiedCount >= expectedCount) return null;
    if (isBankRole && bankId && !(prodVersion.verified_banks ?? []).includes(bankId)) {
      return `${bankId.replace("_", " ")} has not verified this version. It is not using it.`;
    }
    const allBanks = ["bank_A", "bank_B", "bank_C", "bank_D"];
    const missing = allBanks.filter((b) => !(prodVersion.verified_banks ?? []).includes(b));
    if (!isBankRole && missing.length > 0) {
      return `${missing[0]!.replace("bank_", "Bank ")} has not verified this version. It is not using it.`;
    }
    return `Only ${verifiedCount} of ${expectedCount} banks verified this version.`;
  }, [bankId, expectedCount, isBankRole, prodVersion, verifiedCount]);

  // Day 1-10 schedule mismatch check
  const scheduleMismatches = useMemo(() => {
    const diffs: string[] = [];
    for (const c of data.cycles) {
      const exp = EXPECTED_CYCLE_WINDOWS[c.cycle_id];
      if (exp && (c.train_window !== exp.train || c.eval_window !== exp.eval)) {
        diffs.push(
          `Cycle ${c.cycle_id} reports train ${c.train_window} / eval ${c.eval_window} (expected ${exp.train} / ${exp.eval}).`,
        );
      }
    }
    return diffs;
  }, [data.cycles]);

  // Gate checklist sorted failed-first
  const sortedGates = useMemo(() => {
    if (!gateVersion) return [];
    return [...(gateVersion.gates ?? [])].sort((a, b) => {
      if (a.passed !== b.passed) return a.passed ? 1 : -1;
      const ia = EXPECTED_GATES_ORDER.indexOf(a.name);
      const ib = EXPECTED_GATES_ORDER.indexOf(b.name);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    });
  }, [gateVersion]);

  const passedGateCount = sortedGates.filter((g) => g.passed).length;
  const firstFailedGate = sortedGates.find((g) => !g.passed);

  // Version comparison rows
  const leftV = data.versions.find((v) => v.version === compareLeft) ?? null;
  const rightV = data.versions.find((v) => v.version === compareRight) ?? null;
  const compareRows = useMemo(() => {
    if (!leftV || !rightV) return [];
    const rows: Array<{
      id: string;
      scopeLabel: string;
      leftPrAuc: number | null | undefined;
      rightPrAuc: number | null | undefined;
      deltaPrAuc: number | null;
      leftRecall: number | null | undefined;
      rightRecall: number | null | undefined;
      deltaRecall: number | null;
    }> = [];

    const gmL = leftV.metrics.global_metrics;
    const gmR = rightV.metrics.global_metrics;
    rows.push({
      id: "global",
      scopeLabel: "Global validation",
      leftPrAuc: gmL.pr_auc,
      rightPrAuc: gmR.pr_auc,
      deltaPrAuc: gmL.pr_auc != null && gmR.pr_auc != null ? gmL.pr_auc - gmR.pr_auc : null,
      leftRecall: gmL.recall_at_fpr,
      rightRecall: gmR.recall_at_fpr,
      deltaRecall: gmL.recall_at_fpr != null && gmR.recall_at_fpr != null ? gmL.recall_at_fpr - gmR.recall_at_fpr : null,
    });

    const banks = Array.from(
      new Set([
        ...Object.keys(leftV.metrics.per_bank ?? {}),
        ...Object.keys(rightV.metrics.per_bank ?? {}),
      ]),
    ).sort();
    for (const b of banks) {
      const mL = leftV.metrics.per_bank?.[b];
      const mR = rightV.metrics.per_bank?.[b];
      rows.push({
        id: b,
        scopeLabel: b.replace("bank_", "Bank "),
        leftPrAuc: mL?.pr_auc,
        rightPrAuc: mR?.pr_auc,
        deltaPrAuc: mL?.pr_auc != null && mR?.pr_auc != null ? mL.pr_auc - mR.pr_auc : null,
        leftRecall: mL?.recall_at_fpr,
        rightRecall: mR?.recall_at_fpr,
        deltaRecall:
          mL?.recall_at_fpr != null && mR?.recall_at_fpr != null
            ? mL.recall_at_fpr - mR.recall_at_fpr
            : null,
      });
    }
    return rows;
  }, [leftV, rightV]);

  // Registry columns
  const registryCols: readonly TableColumn<ModelVersion>[] = [
    {
      id: "version",
      header: "Version",
      priority: 1,
      render: (v) => (
        <span className="inline-flex items-center gap-1.5">
          <span className="font-mono-token font-medium text-ink">{v.version}</span>
          {v.is_drill ? <Pill tone="medium">Drill</Pill> : null}
        </span>
      ),
    },
    {
      id: "parent",
      header: "Parent",
      priority: 2,
      render: (v) => <span className="font-mono-token text-ink-muted">{v.parent ?? "—"}</span>,
    },
    {
      id: "cycle",
      header: "Cycle",
      numeric: true,
      priority: 2,
      render: (v) => (v.cycle !== null && v.cycle !== undefined ? formatCount(v.cycle) : "—"),
    },
    {
      id: "status",
      header: "Status",
      priority: 1,
      render: (v) => {
        const s = formatStatusLabel(v, data.active_version, data.rollback_candidate_version);
        return <Pill tone={s.tone}>{s.label}</Pill>;
      },
    },
    {
      id: "pr_auc",
      header: "Global PR-AUC (prev)",
      numeric: true,
      priority: 1,
      render: (v) => (
        <span>
          {formatScore(v.metrics.global_metrics.pr_auc)}{" "}
          <span className="type-meta text-ink-muted">
            ({formatPercent(v.metrics.global_metrics.prevalence, 2)})
          </span>
        </span>
      ),
    },
    {
      id: "privacy",
      header: "Privacy",
      priority: 2,
      render: (v) => v.privacy.mode ?? "Not available",
    },
    {
      id: "promoted",
      header: "Promoted",
      priority: 3,
      render: (v) => formatBucketLabel(v.promoted_bucket),
    },
  ];

  // Rejection & rollback ActivityTimeline
  const timelineEntries: TimelineEntry[] = useMemo(() => {
    const items: TimelineEntry[] = [];
    if (data.latest_rejection) {
      const rej = data.latest_rejection;
      const failG = (rej.gates ?? []).find((g) => !g.passed);
      items.push({
        id: `rej-${rej.version}`,
        title: `Candidate ${rej.version} rejected at gate`,
        time: rej.promoted_bucket ?? `Cycle ${rej.cycle ?? "?"}`,
        status: "failed",
        fields: [
          { label: "Actor / mode", value: rej.gate_mode ?? "Automated gate" },
          { label: "Versions", value: `${rej.parent ?? "base"} -> ${rej.version} (blocked)` },
          {
            label: "Gate reason",
            value: failG
              ? `Rejected at ${GATE_LABELS[failG.name] ?? failG.name}: ${formatGateVal(failG.value)} against a limit of ${formatGateVal(failG.limit)}.`
              : "Promotion gate check failed.",
          },
          { label: "Checksums", value: `${rej.verified_bank_count ?? 0} of ${rej.expected_bank_count ?? 4} banks` },
        ],
      });
    }
    if (data.latest_rollback) {
      const rb = data.latest_rollback;
      items.push({
        id: rb.rollback_id ?? "latest-rb",
        title: `Rolled back from ${rb.from_version ?? "?"} to ${rb.to_version ?? "?"}`,
        time: rb.triggered_at ?? "Recorded rollback",
        status: "blocked",
        fields: [
          { label: "Reason", value: rb.reason ?? "Rollback bundle verified" },
          {
            label: "Checksums",
            value: `Rolled back from ${rb.from_version ?? "?"} to ${rb.to_version ?? "?"}. Checksums verified at ${(rb.verified_banks ?? []).length} of 4 banks.`,
          },
        ],
      });
    }
    return items;
  }, [data.latest_rejection, data.latest_rollback]);

  // 7-stage pipeline stepper computed strictly from real lifecycle fields
  const stepperStages = useMemo(() => {
    const prod = prodVersion;
    const driftStatus = data.drift?.status ?? "Not available";
    return [
      { name: "Schedule", status: `${data.cycles.length} cycles`, ok: data.cycles.length > 0 },
      { name: "Data validation", status: scheduleMismatches.length === 0 ? "Aligned" : "Date mismatch", ok: scheduleMismatches.length === 0 },
      {
        name: "Federated rounds",
        status: `${data.cycles.reduce((acc, c) => acc + c.rounds_completed, 0)} rounds`,
        ok: data.cycles.length > 0,
      },
      {
        name: "Gates",
        status: prod ? `${(prod.gates ?? []).filter((g) => g.passed).length}/${(prod.gates ?? []).length || 1} passed` : "Pending",
        ok: Boolean(prod && (prod.gates ?? []).every((g) => g.passed)),
      },
      { name: "Registry", status: `${data.versions.length} versions`, ok: data.versions.length > 0 },
      { name: "Deploy", status: prod ? `${verifiedCount}/4 banks` : "Not deployed", ok: verifiedCount === 4 },
      { name: "Monitor", status: driftStatus, ok: driftStatus === "healthy" },
    ];
  }, [data.cycles, data.drift?.status, data.versions.length, prodVersion, scheduleMismatches.length, verifiedCount]);

  // Drift signal rows
  const driftRows = useMemo(() => {
    const d = data.drift;
    if (!d) return [];
    return [
      {
        signal: "Feature PSI",
        baseline: "0.00 (val)",
        current: formatScore(d.max_feature_psi),
        limit: "0.20",
        state: (d.max_feature_psi ?? 0) <= 0.2 ? "Within limit" : "Alert",
      },
      {
        signal: "Score PSI",
        baseline: "0.00 (val)",
        current: formatScore(d.score_drift_psi),
        limit: "0.20",
        state: (d.score_drift_psi ?? 0) <= 0.2 ? "Within limit" : "Alert",
      },
      {
        signal: "Participation",
        baseline: "100.0%",
        current: formatPercent(d.participation_rate, 1),
        limit: ">= 75%",
        state: (d.participation_rate ?? 0) >= 0.75 ? "Healthy" : "Degraded",
      },
      {
        signal: "Rejection rate",
        baseline: "0.0%",
        current: formatPercent(d.rejection_rate, 1),
        limit: "<= 10%",
        state: (d.rejection_rate ?? 0) <= 0.1 ? "Within limit" : "Elevated",
      },
    ];
  }, [data.drift]);

  const drillSteps = [
    "1. Trigger recorded for drill bundle -> isolate previous production pointer",
    `2. Restore Global MLP + schema + calibration (${data.latest_rollback?.to_version ?? data.rollback_candidate_version ?? "v0.2.0"})`,
    `3. Verify SHA-256 checksums across ${(data.latest_rollback?.verified_banks ?? []).length || 4} of 4 banks`,
  ];

  return (
    <div className="space-y-6">
      {/* 1. Production record header (not stat cards) */}
      <section
        aria-label="Active production model record"
        className="rounded-panel border border-line bg-surface p-4 space-y-3"
      >
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line pb-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <Pill tone="ok">{data.active_alias}</Pill>
              <h2 className="type-section text-ink font-mono-token">
                {data.active_version ?? "Not available"}
              </h2>
            </div>
            <p className="type-body text-ink">
              {prodVersion
                ? `Version ${prodVersion.version} is in production, verified at ${verifiedCount} of ${expectedCount} banks.`
                : "No model version currently holds the production alias."}
            </p>
            {missingBankText ? (
              <p className="type-table font-medium text-risk-medium">{missingBankText}</p>
            ) : null}
          </div>

          {prodVersion ? (
            <Button variant="secondary" size="sm" onClick={() => setDrawerVersion(prodVersion)}>
              Inspect active bundle
            </Button>
          ) : null}
        </div>

        <dl className="grid grid-cols-2 min-[768px]:grid-cols-5 gap-4">
          <div>
            <dt className="type-meta text-ink-muted">Promoted bucket</dt>
            <dd className="type-table font-medium text-ink">
              {formatBucketLabel(prodVersion?.promoted_bucket)}
            </dd>
          </div>
          <div>
            <dt className="type-meta text-ink-muted">Parent version</dt>
            <dd className="type-table font-mono-token text-ink">
              {prodVersion?.parent ?? "Initial cycle"}
            </dd>
          </div>
          <div>
            <dt className="type-meta text-ink-muted">Privacy mode</dt>
            <dd className="type-table text-ink">
              {prodVersion?.privacy.mode ?? "Not available"}{" "}
              {prodVersion?.privacy.epsilon != null ? `(eps=${formatScore(prodVersion.privacy.epsilon, 2)})` : ""}
            </dd>
          </div>
          <div>
            <dt className="type-meta text-ink-muted">
              <MetricTerm term="checksum" />
            </dt>
            <dd className="type-table font-mono-token text-ink">
              {prodVersion?.sha256 ? `${prodVersion.sha256.slice(0, 12)}…` : "Not available"}
            </dd>
          </div>
          <div>
            <dt className="type-meta text-ink-muted">Next scheduled cycle</dt>
            <dd className="type-table text-ink">
              {data.next_cycle !== null && data.next_cycle !== undefined
                ? `Cycle ${data.next_cycle}`
                : "Cycle 3 complete (val window 7-8)"}
            </dd>
          </div>
        </dl>
      </section>

      {/* 2. Cycle strip on a Day 1-10 axis */}
      <section aria-label="10-day federated cycle schedule" className="rounded-panel border border-line bg-surface p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="type-section text-ink">Training & evaluation timeline (Days 1–10)</h2>
            <p className="type-meta text-ink-muted">
              Rolling cumulative training split with strict forward validation windows; Days 9–10 hold-out test split remains untouched during model selection.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {data.cycles.map((c) => (
              <Pill key={c.cycle_id} tone={c.status === "approved" || c.status === "promoted" ? "ok" : "neutral"}>
                Cycle {c.cycle_id}: {c.status} ({c.gate_mode})
              </Pill>
            ))}
          </div>
        </div>

        {/* 10-day header axis */}
        <div className="grid grid-cols-10 gap-1 text-center type-meta tabular-nums text-ink-muted">
          {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((d) => (
            <div key={d} className="rounded-control bg-surface-sunken py-1">
              Day {d}
            </div>
          ))}
        </div>

        {/* Cycle lanes + Untouched Days 9-10 */}
        <div className="space-y-1.5">
          {data.cycles.map((c) => {
            const trainCols = c.cycle_id === 1 ? "col-span-2" : c.cycle_id === 2 ? "col-span-4" : "col-span-6";
            return (
              <div key={c.cycle_id} className="grid grid-cols-10 gap-1 items-center">
                <div className={`${trainCols} rounded-control border border-line bg-surface-sunken px-2 py-1 type-meta text-ink truncate`}>
                  C{c.cycle_id} train ({c.train_window})
                </div>
                <div className="col-span-2 rounded-control border border-accent bg-accent-soft px-2 py-1 type-meta font-medium text-accent truncate">
                  {c.cycle_id === 3 ? "Formal val" : "Eval"} ({c.eval_window})
                </div>
                {c.cycle_id === 1 ? <div className="col-span-4" /> : null}
                {c.cycle_id === 2 ? <div className="col-span-2" /> : null}
                <div
                  className="col-span-2 rounded-control border border-dashed border-line-strong px-2 py-1 type-meta text-ink-muted text-center truncate"
                  style={{
                    backgroundImage:
                      "repeating-linear-gradient(-45deg, var(--surface-sunken), var(--surface-sunken) 4px, var(--line) 4px, var(--line) 5px)",
                  }}
                >
                  Untouched test
                </div>
              </div>
            );
          })}
        </div>

        {scheduleMismatches.length > 0 ? (
          <p className="type-meta text-risk-medium">
            Schedule notice: {scheduleMismatches.join(" ")}
          </p>
        ) : null}
      </section>

      {/* 3. Pipeline stepper */}
      <section aria-label="MLOps lifecycle stages" className="rounded-panel border border-line bg-surface p-4 space-y-2.5">
        <h2 className="type-section text-ink">Pipeline stages</h2>
        <div className="grid grid-cols-2 min-[768px]:grid-cols-7 gap-2">
          {stepperStages.map((st, idx) => (
            <div key={st.name} className="rounded-control border border-line bg-surface-sunken/60 p-2.5 space-y-1">
              <div className="flex items-center justify-between gap-1">
                <span className="type-meta text-ink-muted">{idx + 1}. {st.name}</span>
                {st.ok ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-ok shrink-0" strokeWidth={1.75} />
                ) : (
                  <XCircle className="h-3.5 w-3.5 text-risk-medium shrink-0" strokeWidth={1.75} />
                )}
              </div>
              <p className="type-table font-medium text-ink truncate">{st.status}</p>
            </div>
          ))}
        </div>
      </section>

      {/* 4 & 5. Registry Table + Promotion Gate Checklist (full width so all columns fit cleanly) */}
      <section aria-label="Model registry versions" className="rounded-panel border border-line bg-surface p-4 space-y-3 min-w-0">
        <div>
          <h2 className="type-section text-ink">Model registry</h2>
          <p className="type-meta text-ink-muted">
            Select a row to open full artifact hashes, per-bank metrics, privacy state, and history.
          </p>
        </div>
        <Table
          ariaLabel="Registered model versions"
          columns={registryCols}
          rows={data.versions}
          getRowId={(v) => v.version}
          selectedId={drawerVersion?.version ?? null}
          onSelectRow={(v) => setDrawerVersion(v)}
        />
      </section>

      <section aria-label="Promotion gates inspection" className="rounded-panel border border-line bg-surface p-4 space-y-3 min-w-0">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="type-section text-ink">Promotion gates</h2>
            <p className="type-meta tabular-nums text-ink-muted">
              {passedGateCount} of {sortedGates.length} passed
            </p>
          </div>
          <Select
            label="Inspect candidate"
            value={gateVersion?.version ?? ""}
            onChange={(e) => setGateVersionId(e.target.value)}
            options={data.versions.map((v) => ({
              value: v.version,
              label: `${v.version} (${v.status})`,
            }))}
          />
        </div>

        {firstFailedGate ? (
          <p className="rounded-control border border-risk-high bg-risk-high-soft px-3 py-2 type-table text-risk-high">
            Rejected at {GATE_LABELS[firstFailedGate.name] ?? firstFailedGate.name}:{" "}
            {formatGateVal(firstFailedGate.value)} against a limit of{" "}
            {formatGateVal(firstFailedGate.limit)}. {firstFailedGate.detail}
          </p>
        ) : sortedGates.length > 0 ? (
          <p className="rounded-control border border-line bg-ok-soft px-3 py-2 type-table text-ok">
            All {sortedGates.length} recorded promotion checks passed for {gateVersion?.version}.
          </p>
        ) : null}

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-line bg-surface-sunken type-meta text-ink-muted">
                <th className="px-2.5 py-2 font-medium">Gate</th>
                <th className="px-2.5 py-2 font-medium text-right">Measured</th>
                <th className="px-2.5 py-2 font-medium text-right">Limit</th>
                <th className="px-2.5 py-2 font-medium text-right">Result</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line type-table">
              {sortedGates.map((g) => (
                <tr key={g.name} className="hover:bg-surface-sunken">
                  <td className="px-2.5 py-2 text-ink">{GATE_LABELS[g.name] ?? g.name}</td>
                  <td className="px-2.5 py-2 text-right tabular-nums font-mono-token text-ink">
                    {formatGateVal(g.value)}
                  </td>
                  <td className="px-2.5 py-2 text-right tabular-nums font-mono-token text-ink-muted">
                    {g.comparator} {formatGateVal(g.limit)}
                  </td>
                  <td className="px-2.5 py-2 text-right">
                    <Pill tone={g.passed ? "ok" : "high"}>{g.passed ? "Pass" : "Fail"}</Pill>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* 6. Compare two versions */}
      <section aria-label="Compare two model versions" className="rounded-panel border border-line bg-surface p-4 space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="type-section text-ink">Compare two versions</h2>
            <p className="type-meta text-ink-muted">
              Validation metric deltas between two registered bundles within your role&apos;s visibility scope.
            </p>
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <Select
              label="Candidate A"
              value={compareLeft}
              onChange={(e) => setCompareLeft(e.target.value)}
              options={data.versions.map((v) => ({ value: v.version, label: v.version }))}
            />
            <Select
              label="Baseline B"
              value={compareRight}
              onChange={(e) => setCompareRight(e.target.value)}
              options={data.versions.map((v) => ({ value: v.version, label: v.version }))}
            />
          </div>
        </div>

        <Table
          ariaLabel="Model version comparison table"
          rows={compareRows}
          getRowId={(r) => r.id}
          columns={[
            {
              id: "scope",
              header: "Scope",
              priority: 1,
              render: (r) =>
                r.id.startsWith("bank_") ? (
                  <BankBadge bank={r.id} showName />
                ) : (
                  <span className="font-medium text-ink">{r.scopeLabel}</span>
                ),
            },
            { id: "l_pr", header: `${compareLeft || "A"} PR-AUC`, numeric: true, priority: 1, render: (r) => formatScore(r.leftPrAuc) },
            { id: "r_pr", header: `${compareRight || "B"} PR-AUC`, numeric: true, priority: 1, render: (r) => formatScore(r.rightPrAuc) },
            { id: "d_pr", header: "PR-AUC diff", numeric: true, priority: 1, render: (r) => formatSignedDelta(r.deltaPrAuc, 3) },
            { id: "l_rec", header: "A Recall", numeric: true, priority: 2, render: (r) => formatScore(r.leftRecall) },
            { id: "r_rec", header: "B Recall", numeric: true, priority: 2, render: (r) => formatScore(r.rightRecall) },
            { id: "d_rec", header: "Recall diff", numeric: true, priority: 2, render: (r) => formatSignedDelta(r.deltaRecall, 3) },
          ]}
        />
      </section>

      {/* 7 & 8. Rejection & Rollback Activity + Drift Monitoring */}
      <div className="grid grid-cols-1 min-[1024px]:grid-cols-2 gap-4 items-start">
        <section aria-label="Rejection and rollback timeline" className="rounded-panel border border-line bg-surface p-4 space-y-3 min-w-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="type-section text-ink">Rejection and rollback log</h2>
              <p className="type-meta text-ink-muted">
                Audit-verified candidate rejections and bundle rollback records.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                icon={drillStep === 0 ? <Play className="h-3.5 w-3.5" strokeWidth={1.5} /> : <RotateCcw className="h-3.5 w-3.5" strokeWidth={1.5} />}
                onClick={() => setDrillStep((s) => (s >= 3 ? 0 : s + 1))}
              >
                {drillStep >= 3 ? "Reset drill replay" : "Replay rollback drill"}
              </Button>
            </div>
          </div>

          {drillStep > 0 ? (
            <div className="rounded-control border border-line bg-surface-sunken p-3 space-y-1.5">
              <p className="type-meta font-medium text-ink">
                Replay of a recorded rollback drill (display only; never triggers live rollback)
              </p>
              <ol className="space-y-1 type-meta text-ink-muted">
                {drillSteps.slice(0, drillStep).map((txt) => (
                  <li key={txt} className="text-ink">{txt}</li>
                ))}
              </ol>
            </div>
          ) : null}

          {timelineEntries.length === 0 ? (
            <p className="type-table text-ink-muted">
              No candidate has been rejected in recorded runs.
            </p>
          ) : (
            <ActivityTimeline entries={timelineEntries} />
          )}
        </section>

        <section aria-label="Model drift monitoring" className="rounded-panel border border-line bg-surface p-4 space-y-3 min-w-0">
          <div>
            <h2 className="type-section text-ink">Production drift signals</h2>
            <p className="type-meta text-ink-muted">
              Drift can request retraining. It cannot skip promotion gates.
            </p>
          </div>
          {driftRows.length === 0 ? (
            <p className="type-table text-ink-muted">No drift report exported yet.</p>
          ) : (
            <Table
              ariaLabel="Production drift metrics"
              rows={driftRows}
              getRowId={(r) => r.signal}
              columns={[
                { id: "sig", header: "Signal", priority: 1, render: (r) => r.signal },
                { id: "base", header: "Baseline", priority: 3, render: (r) => r.baseline },
                { id: "cur", header: "Current", numeric: true, priority: 1, render: (r) => r.current },
                { id: "lim", header: "Limit", numeric: true, priority: 2, render: (r) => r.limit },
                { id: "st", header: "State", priority: 1, render: (r) => <Pill tone={r.state === "Within limit" || r.state === "Healthy" ? "ok" : "medium"}>{r.state}</Pill> },
              ]}
            />
          )}
        </section>
      </div>

      <RegistryDrawer
        version={drawerVersion}
        open={Boolean(drawerVersion)}
        onOpenChange={(open) => {
          if (!open) setDrawerVersion(null);
        }}
      />
    </div>
  );
}
