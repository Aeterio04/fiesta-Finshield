import { useSearchParams } from "react-router-dom";
import { DataBoundary, SourceBadge } from "@/components/domain";
import { Skeleton, Tabs } from "@/components/ui";
import { usePrivacyFirewallQuery, usePrivacyQuery } from "@/lib/api/hooks";
import { useAppRole } from "@/lib/roleStore";
import { AttacksTab } from "./AttacksTab";
import { AuditAndFirewallTab } from "./AuditAndFirewallTab";
import { ProtectionTab } from "./ProtectionTab";

type PrivacyTabId = "protection" | "attacks" | "audit" | "quarantine";

function ProtectionSkeleton() {
  return (
    <div className="space-y-4" role="status" aria-label="Loading privacy protection data">
      <Skeleton className="h-40 w-full" />
      <Skeleton className="h-48 w-full" />
      <Skeleton className="h-56 w-full" />
    </div>
  );
}

export default function PrivacyPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { role, roleOption } = useAppRole();
  const isBankRole = roleOption.bankId !== null;
  const isSecurity = role === "security";

  const rawTab = searchParams.get("tab");
  const defaultTab: PrivacyTabId = isSecurity ? "audit" : "protection";
  const activeTab: PrivacyTabId =
    rawTab === "protection" || rawTab === "attacks" || rawTab === "audit" || rawTab === "quarantine"
      ? rawTab
      : defaultTab;

  const privacyQuery = usePrivacyQuery();
  const firewallQuery = usePrivacyFirewallQuery();

  const activeMeta =
    activeTab === "audit" || activeTab === "quarantine"
      ? (firewallQuery.data?.meta ?? privacyQuery.data?.meta)
      : privacyQuery.data?.meta;

  const isMock = activeMeta?.source === "mock" || activeMeta?.source === "mixed";

  const selectTab = (tabId: string) => {
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("tab", tabId);
        return next;
      },
      { replace: true },
    );
  };

  const updateAuditFilters = (updates: Record<string, string | null>) => {
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        const currentTab = prev.get("tab");
        next.set("tab", currentTab === "quarantine" ? "quarantine" : "audit");
        for (const [k, v] of Object.entries(updates)) {
          if (v === null || v === "") next.delete(k);
          else next.set(k, v);
        }
        if (!("page" in updates)) {
          next.delete("page");
        }
        return next;
      },
      { replace: true },
    );
  };

  const clearAuditFilters = () => {
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams();
        next.set("tab", prev.get("tab") ?? activeTab);
        return next;
      },
      { replace: true },
    );
  };

  const seqParam = searchParams.get("seq") ?? searchParams.get("event");
  const seqHighlight = seqParam && /^\d+$/.test(seqParam) ? Number(seqParam) : null;

  const auditFilters = {
    run_id: searchParams.get("run_id") ?? "",
    bank: searchParams.get("bank") ?? "",
    gate: searchParams.get("gate") ?? "",
    outcome: searchParams.get("outcome") ?? "",
    message_type: searchParams.get("message_type") ?? "",
    reason: searchParams.get("reason") ?? "",
    seq_min: searchParams.get("seq_min") ?? "",
    seq_max: searchParams.get("seq_max") ?? "",
    page: Math.max(1, Number(searchParams.get("page") ?? "1") || 1),
    seqHighlight,
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
            Privacy and security
          </h1>
          <p className="type-body text-ink-muted prose-measure">
            What leaves each bank, how federated updates are protected, what empirical attacks were tested, and what the two-gate firewall stopped.
          </p>
        </div>
        {activeMeta ? <SourceBadge source={activeMeta.source} meta={activeMeta} /> : null}
      </div>

      <Tabs
        ariaLabel="Privacy and security sections"
        value={activeTab}
        onChange={selectTab}
        items={[
          { id: "protection", label: "Protection" },
          { id: "attacks", label: "Attacks tested" },
          { id: "audit", label: "Firewall and audit" },
          {
            id: "quarantine",
            label: "Quarantine",
            count: firewallQuery.data?.data?.quarantine_count,
          },
        ]}
      />

      {activeTab === "protection" || activeTab === "attacks" ? (
        <DataBoundary
          isLoading={privacyQuery.isLoading}
          error={privacyQuery.error}
          data={privacyQuery.data?.data}
          meta={privacyQuery.data?.meta}
          onRetry={() => void privacyQuery.refetch()}
          loadingFallback={<ProtectionSkeleton />}
        >
          {(privData) =>
            activeTab === "protection" ? (
              <ProtectionTab privacy={privData} isMock={isMock} />
            ) : (
              <AttacksTab privacy={privData} isMock={isMock} />
            )
          }
        </DataBoundary>
      ) : (
        <AuditAndFirewallTab
          mode={activeTab === "quarantine" ? "quarantine" : "audit"}
          firewall={firewallQuery.data?.data ?? null}
          firewallLoading={firewallQuery.isLoading}
          firewallError={firewallQuery.error}
          onRetryFirewall={() => void firewallQuery.refetch()}
          isBankRole={isBankRole}
          isMock={isMock}
          filters={auditFilters}
          onUpdateFilters={updateAuditFilters}
          onClearFilters={clearAuditFilters}
        />
      )}
    </div>
  );
}
