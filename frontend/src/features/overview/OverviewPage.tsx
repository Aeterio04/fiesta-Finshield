import { useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  BankBadge,
  DataBoundary,
  DataMovesStrip,
  RiskBadge,
  ScoreBar,
} from "@/components/domain";
import { Pill, Table, TableSkeleton, type TableColumn } from "@/components/ui";
import {
  type AlertSummary,
  useAlertsQuery,
  useModelsLifecycleQuery,
  useOverviewQuery,
  useQuarantineQuery,
} from "@/lib/api/hooks";
import {
  formatBucketLabel,
  formatCount,
  formatPercent,
  truncateToken,
} from "@/lib/format";
import { useAppRole } from "@/lib/roleStore";
import { ActiveModelPanel } from "./ActiveModelPanel";

interface BankBandRow {
  bank_id: string;
  high: number;
  medium: number;
  low: number;
  total: number;
}

export default function OverviewPage() {
  const navigate = useNavigate();
  const { role, roleOption, canAccessPage, tableDensity } = useAppRole();
  const isBankRole = roleOption.bankId !== null;
  const isSecurityRole = role === "security";

  const overviewQuery = useOverviewQuery();
  const alertsQuery = useAlertsQuery(
    { view: "all_open", sort: "priority", order: "desc", page: 1, page_size: 5 },
    isBankRole,
  );
  const lifecycleQuery = useModelsLifecycleQuery();
  const quarantineQuery = useQuarantineQuery({ page: 1, page_size: 5 }, isSecurityRole);

  const overviewData = overviewQuery.data?.data;
  const lifecycleData = lifecycleQuery.data?.data;

  const statusSentence = useMemo(() => {
    const parts: string[] = [];
    if (overviewData) {
      const highCount = overviewData.alert_counts.by_band["high"];
      const openTotal = overviewData.alert_counts.total_open;
      if (isBankRole && roleOption.shortLabel) {
        if (highCount !== undefined) {
          parts.push(
            `${formatCount(highCount)} high-risk ${highCount === 1 ? "alert is" : "alerts are"} open at ${roleOption.shortLabel}.`,
          );
        } else if (openTotal !== undefined) {
          parts.push(`${formatCount(openTotal)} alerts are open at ${roleOption.shortLabel}.`);
        }
      } else if (highCount !== undefined && openTotal !== undefined) {
        parts.push(
          `${formatCount(highCount)} high-risk and ${formatCount(openTotal)} total open alerts exist across the consortium.`,
        );
      }
      const ver = lifecycleData?.active_version ?? overviewData.active_global_model_version;
      const activeRec = lifecycleData?.versions.find((v) => v.version === ver);
      if (ver) {
        const syncedCount = overviewData.participants.filter((p) => p.verified).length;
        const verifiedCount = syncedCount > 0 ? syncedCount : activeRec?.verified_banks?.length;
        parts.push(
          verifiedCount
            ? `Model ${ver} is in production on ${verifiedCount} of 4 verified banks.`
            : `Model ${ver} is active.`,
        );
      }
    }
    return parts.join(" ");
  }, [isBankRole, lifecycleData, overviewData, roleOption.shortLabel]);

  const centralBandRows: BankBandRow[] = useMemo(() => {
    const mat = overviewData?.alert_counts.by_bank_and_band ?? {};
    return Object.entries(mat)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([bank_id, counts]) => {
        const high = counts["high"] ?? 0;
        const medium = counts["medium"] ?? 0;
        const low = counts["low"] ?? 0;
        return { bank_id, high, medium, low, total: high + medium + low };
      });
  }, [overviewData]);

  const alertCols: readonly TableColumn<AlertSummary>[] = [
    { id: "risk", header: "Risk", priority: 1, render: (a) => <RiskBadge risk={a.risk_band} /> },
    { id: "id", header: "Alert", priority: 1, render: (a) => <span className="font-mono-token">{a.id}</span> },
    {
      id: "tokens",
      header: "Sender -> Receiver",
      priority: 2,
      render: (a) => (
        <span className="font-mono-token text-ink">
          {truncateToken(a.sender_token)} {"->"} {truncateToken(a.receiver_token)}
        </span>
      ),
    },
    { id: "score", header: "Fused", priority: 1, render: (a) => <ScoreBar value={a.fused_score} threshold={a.threshold} compact /> },
    {
      id: "status",
      header: "Status",
      priority: 2,
      render: (a) => <Pill tone={a.triage_status === "escalated" ? "high" : "neutral"}>{a.triage_status}</Pill>,
    },
  ];

  const bandCols: readonly TableColumn<BankBandRow>[] = [
    { id: "bank", header: "Bank", priority: 1, render: (r) => <BankBadge bank={r.bank_id} showName /> },
    { id: "high", header: "High", numeric: true, priority: 1, render: (r) => formatCount(r.high) },
    { id: "medium", header: "Medium", numeric: true, priority: 1, render: (r) => formatCount(r.medium) },
    { id: "low", header: "Low", numeric: true, priority: 1, render: (r) => formatCount(r.low) },
    { id: "total", header: "Total open", numeric: true, priority: 1, render: (r) => formatCount(r.total) },
  ];

  return (
    <div className="space-y-4">
      <div className="space-y-1">
        <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
          Overview
        </h1>
        {statusSentence ? (
          <p className="type-body text-ink-muted prose-measure">{statusSentence}</p>
        ) : null}
      </div>

      <DataBoundary
        isLoading={overviewQuery.isLoading}
        error={overviewQuery.error}
        data={overviewData}
        meta={overviewQuery.data?.meta}
        onRetry={() => void overviewQuery.refetch()}
        loadingFallback={<TableSkeleton rows={5} columns={5} />}
      >
        {(ov) => (
          <div className="space-y-4">
            {/* Priority alerts / central matrix + Active model */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-stretch">
              <div className="lg:col-span-2 flex flex-col gap-2">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="type-section text-ink">
                    {isBankRole ? "Priority alerts" : "Alerts by bank and risk band"}
                  </h2>
                  {isBankRole ? (
                    <Link to="/alerts" className="type-table font-medium text-accent hover:underline">
                      View all alerts
                    </Link>
                  ) : (
                    <span className="type-meta text-ink-muted">
                      Alert details stay inside each bank.
                    </span>
                  )}
                </div>

                {isBankRole ? (
                  <DataBoundary
                    isLoading={alertsQuery.isLoading}
                    error={alertsQuery.error}
                    data={alertsQuery.data?.data}
                    meta={alertsQuery.data?.meta}
                    isEmpty={(d) => d.items.length === 0}
                    emptyTitle="No open alerts"
                    emptyDescription="All alerts for this bank have been triaged."
                    onRetry={() => void alertsQuery.refetch()}
                    loadingFallback={<TableSkeleton rows={5} columns={4} />}
                  >
                    {(alertsData) => (
                      <Table
                        ariaLabel="Priority open alerts"
                        density={tableDensity}
                        columns={alertCols}
                        rows={alertsData.items.slice(0, 5)}
                        getRowId={(a) => a.id}
                        onSelectRow={(a) =>
                          navigate(`/alerts/${encodeURIComponent(a.id)}`, {
                            state: { alertIds: alertsData.items.map((x) => x.id) },
                          })
                        }
                      />
                    )}
                  </DataBoundary>
                ) : (
                  <Table
                    ariaLabel="Alert counts by bank and risk band"
                    density={tableDensity}
                    columns={bandCols}
                    rows={centralBandRows}
                    getRowId={(r) => r.bank_id}
                  />
                )}
              </div>

              <ActiveModelPanel
                lifecycle={lifecycleData}
                fallbackVersion={ov.active_global_model_version}
                verifiedBankIds={ov.participants.filter((p) => p.verified).map((p) => p.bank_id)}
              />
            </div>

            {/* Connected 3-speed strip */}
            <DataMovesStrip
              scoredEvents={ov.pipeline_counts.instant_scored_events}
              sharedEdges={ov.pipeline_counts.near_real_time_edges}
              sharedFlags={ov.pipeline_counts.near_real_time_flags}
              rejectedCount={ov.pipeline_counts.blocked_before_egress}
              hintsReturned={ov.pipeline_counts.near_real_time_hints_released}
              completedCycles={ov.pipeline_counts.periodic_completed_cycles}
              activeModelVersion={ov.active_global_model_version}
              canViewNetwork={canAccessPage("network")}
            />

            {/* Security operator: latest 5 blocked messages */}
            {isSecurityRole ? (
              <section aria-label="Latest blocked messages" className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="type-section text-ink">Latest blocked messages</h2>
                  <Link to="/privacy" className="type-table font-medium text-accent hover:underline">
                    View audit log
                  </Link>
                </div>
                <DataBoundary
                  isLoading={quarantineQuery.isLoading}
                  error={quarantineQuery.error}
                  data={quarantineQuery.data?.data}
                  meta={quarantineQuery.data?.meta}
                  isEmpty={(q) => q.items.length === 0}
                  emptyTitle="No blocked messages"
                  emptyDescription="Gate 1 and Gate 2 have recorded zero blocked payloads."
                  loadingFallback={<TableSkeleton rows={3} columns={5} />}
                >
                  {(qData) => (
                    <Table
                      ariaLabel="Latest blocked messages"
                      density="compact"
                      rows={qData.items.slice(0, 5)}
                      getRowId={(ev) => String(ev.seq)}
                      columns={[
                        { id: "time", header: "When", priority: 2, render: (ev) => formatBucketLabel(ev.at.slice(0, 19) + "Z") },
                        { id: "bank", header: "Bank", priority: 1, render: (ev) => <BankBadge bank={ev.bank} showName /> },
                        { id: "gate", header: "Gate", priority: 1, render: (ev) => <Pill tone="medium">Gate {ev.gate}</Pill> },
                        { id: "rule", header: "Rule", priority: 1, render: (ev) => <span className="font-mono-token">{ev.reason_code}</span> },
                        { id: "msg", header: "Reason", priority: 2, render: (ev) => <span className="truncate max-w-[320px] inline-block">{ev.reason_text}</span> },
                      ]}
                    />
                  )}
                </DataBoundary>
              </section>
            ) : null}

            {/* Consortium participant status table */}
            <section aria-label="Consortium participants" className="space-y-2">
              <h2 className="type-section text-ink">Consortium</h2>
              <Table
                ariaLabel="Consortium bank participants"
                density={tableDensity}
                rows={ov.participants}
                getRowId={(p) => p.bank_id}
                columns={[
                  {
                    id: "bank",
                    header: "Bank",
                    priority: 1,
                    render: (p) => <BankBadge bank={p.bank_id} showName />,
                  },
                  {
                    id: "rows",
                    header: "Rows",
                    numeric: true,
                    priority: 2,
                    render: (p) =>
                      p.is_own_bank === false
                        ? "Restricted to bank"
                        : formatCount(p.transaction_count),
                  },
                  {
                    id: "prev",
                    header: "Fraud prevalence (val)",
                    numeric: true,
                    priority: 2,
                    render: (p) =>
                      p.is_own_bank === false
                        ? "Restricted to bank"
                        : formatPercent(p.prevalence_val, 2),
                  },
                  {
                    id: "model",
                    header: "Model",
                    priority: 1,
                    render: (p) => (
                      <span className="font-mono-token">
                        {p.active_model_version ?? "Not available"}
                      </span>
                    ),
                  },
                  {
                    id: "verified",
                    header: "Verified",
                    priority: 2,
                    render: (p) =>
                      p.verified ? (
                        <Pill tone="ok">Verified</Pill>
                      ) : (
                        <Pill tone="medium">Pending</Pill>
                      ),
                  },
                  {
                    id: "status",
                    header: "Status",
                    priority: 1,
                    render: (p) => <Pill tone="neutral">{p.status}</Pill>,
                  },
                ]}
              />
            </section>
          </div>
        )}
      </DataBoundary>
    </div>
  );
}
