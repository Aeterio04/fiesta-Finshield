import { BankBadge, MetricTerm } from "@/components/domain";
import { Drawer, KeyValueList, Pill, Table, type TableColumn } from "@/components/ui";
import { formatPercent, formatScore } from "@/lib/format";
import type { Schema } from "@/lib/api/hooks";

export type ModelVersionItem = Schema["ModelVersion"];

interface RegistryDrawerProps {
  version: ModelVersionItem | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function RegistryDrawer({ version, open, onOpenChange }: RegistryDrawerProps) {
  const bankRows = version
    ? Object.entries(version.metrics.per_bank ?? {})
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([bank_id, m]) => ({ bank_id, ...m }))
    : [];

  const bankCols: readonly TableColumn<(typeof bankRows)[number]>[] = [
    { id: "bank", header: "Bank", priority: 1, render: (r) => <BankBadge bank={r.bank_id} showName /> },
    { id: "pr_auc", header: "PR-AUC", numeric: true, priority: 1, render: (r) => formatScore(r.pr_auc) },
    { id: "recall", header: "Recall @ FPR", numeric: true, priority: 1, render: (r) => formatScore(r.recall_at_fpr) },
    { id: "fpr", header: "FPR", numeric: true, priority: 2, render: (r) => formatPercent(r.fpr) },
    { id: "prev", header: "Prevalence", numeric: true, priority: 2, render: (r) => formatPercent(r.prevalence, 2) },
  ];

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title={version ? `Model ${version.version}` : "Model version"}
      description={version ? `Cycle ${version.cycle ?? "Not available"} · ${version.status}` : undefined}
    >
      {version ? (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2">
            <Pill tone={version.alias === "production" ? "ok" : version.status === "rejected" ? "high" : "neutral"}>
              {version.alias === "production" ? "Production" : version.status}
            </Pill>
            {version.is_drill ? <Pill tone="medium">Injected drill</Pill> : null}
            {version.gate_mode ? <Pill tone="neutral">{version.gate_mode}</Pill> : null}
          </div>

          <section className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <h3 className="type-table font-semibold text-ink">Artifact provenance</h3>
              <MetricTerm term="checksum" />
            </div>
            <KeyValueList
              items={[
                { label: "Parent version", value: version.parent ?? "None (initial cycle)" },
                { label: "Job ID", value: version.job_id ?? "Not available" },
                {
                  label: "Round IDs",
                  value:
                    (version.round_ids ?? []).length > 0
                      ? (version.round_ids ?? []).join(", ")
                      : "Not available",
                },
                { label: "SHA-256", value: <span className="font-mono-token break-all">{version.sha256 ?? "Not available"}</span> },
                { label: "Data hash", value: <span className="font-mono-token">{version.data_hash ?? "Not available"}</span> },
                { label: "Feature hash", value: <span className="font-mono-token">{version.feature_hash ?? "Not available"}</span> },
                { label: "Code hash", value: <span className="font-mono-token">{version.code_hash ?? "Not available"}</span> },
              ]}
            />
          </section>

          <section className="space-y-2 border-t border-line pt-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="type-table font-semibold text-ink">Privacy accountant state</h3>
              <MetricTerm term="privacy_budget" />
            </div>
            <KeyValueList
              items={[
                { label: "Privacy mode", value: version.privacy.mode ?? "Not available" },
                { label: "Privacy unit", value: version.privacy.unit ?? "Not available" },
                {
                  label: "Budget bounds",
                  value:
                    version.privacy.epsilon !== null && version.privacy.epsilon !== undefined
                      ? `eps=${formatScore(version.privacy.epsilon, 2)}, delta=${version.privacy.delta ?? "Not available"}`
                      : "Not available",
                },
                { label: "Accountant", value: version.privacy.accountant ?? "Not available" },
              ]}
            />
          </section>

          <section className="space-y-2 border-t border-line pt-3">
            <h3 className="type-table font-semibold text-ink">Per-bank validation metrics</h3>
            {bankRows.length === 0 ? (
              <p className="type-meta text-ink-muted">No per-bank validation breakdown recorded for this scope.</p>
            ) : (
              <Table
                ariaLabel="Version per-bank metrics"
                columns={bankCols}
                rows={bankRows}
                getRowId={(r) => r.bank_id}
                density="compact"
              />
            )}
          </section>

          <section className="space-y-2 border-t border-line pt-3">
            <h3 className="type-table font-semibold text-ink">Recorded lifecycle history</h3>
            {(version.history ?? []).length > 0 ? (
              <ul className="list-disc pl-4 space-y-1 type-meta text-ink-muted">
                {(version.history ?? []).map((entry, idx) => (
                  <li key={idx}>{entry}</li>
                ))}
              </ul>
            ) : (
              <p className="type-meta text-ink-muted">
                {version.promoted_bucket
                  ? `Promoted in bucket ${version.promoted_bucket}; verified at ${version.verified_bank_count ?? (version.verified_banks ?? []).length} of ${version.expected_bank_count ?? 4} banks.`
                  : "No promotion event recorded for this version."}
              </p>
            )}
          </section>
        </div>
      ) : null}
    </Drawer>
  );
}
