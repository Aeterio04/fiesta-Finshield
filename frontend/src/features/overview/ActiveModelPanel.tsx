import { Link } from "react-router-dom";
import { BankBadge } from "@/components/domain/BankBadge";
import { KeyValueList, Pill } from "@/components/ui";
import type { ModelsLifecycleData } from "@/lib/api/hooks";
import { formatBucketLabel, truncateToken } from "@/lib/format";

export function ActiveModelPanel({
  lifecycle,
  fallbackVersion,
  verifiedBankIds,
}: {
  lifecycle: ModelsLifecycleData | null | undefined;
  fallbackVersion?: string | null;
  verifiedBankIds?: readonly string[];
}) {
  const activeVersion = lifecycle?.active_version ?? fallbackVersion ?? null;
  const activeRecord = lifecycle?.versions.find((v) => v.version === activeVersion);
  const gates = activeRecord?.gates ?? [];
  const passedCount = gates.filter((g) => g.passed).length;
  const verifiedBanks =
    verifiedBankIds && verifiedBankIds.length > 0
      ? verifiedBankIds
      : (activeRecord?.verified_banks ?? []);

  return (
    <section
      aria-label="Active model"
      className="rounded-panel border border-line bg-surface p-4 flex flex-col justify-between gap-3"
    >
      <div className="space-y-3">
        <div className="flex items-center justify-between gap-2 pb-2 border-b border-line">
          <h2 className="type-table font-semibold text-ink">Active model</h2>
          {lifecycle?.active_alias ? (
            <Pill tone="ok">{lifecycle.active_alias}</Pill>
          ) : null}
        </div>

        <KeyValueList
          items={[
            { label: "Version", value: activeVersion ?? "Not available", mono: true },
            {
              label: "Promoted",
              value: formatBucketLabel(activeRecord?.promoted_bucket),
            },
            {
              label: "Gates",
              value:
                gates.length > 0
                  ? `${passedCount} of ${gates.length} passed`
                  : "Not available",
            },
            {
              label: "Checksum",
              value: activeRecord?.sha256
                ? truncateToken(activeRecord.sha256, 8, 6)
                : "Not available",
              mono: true,
            },
          ]}
        />

        {verifiedBanks.length > 0 ? (
          <div className="space-y-1 pt-1">
            <div className="type-meta text-ink-muted">Verified banks</div>
            <div className="flex flex-wrap items-center gap-1.5">
              {verifiedBanks.map((b) => (
                <BankBadge key={b} bank={b} />
              ))}
            </div>
          </div>
        ) : null}
      </div>

      <Link
        to="/models"
        className="type-table font-medium text-accent hover:underline"
      >
        View model lineage
      </Link>
    </section>
  );
}
