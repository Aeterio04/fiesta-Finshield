import { useMemo, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { Search, X } from "lucide-react";
import { BankBadge, DataBoundary, RiskBadge, ScoreBar, TokenChip } from "@/components/domain";
import {
  Button,
  EmptyState,
  Input,
  Pill,
  SegmentedControl,
  Select,
  Table,
  TableSkeleton,
  useToast,
  type TableColumn,
} from "@/components/ui";
import {
  type AlertsQueryParams,
  type AlertSummary,
  useAlertsQuery,
} from "@/lib/api/hooks";
import { apiFetch } from "@/lib/api/client";
import { formatBucketLabel, formatCount, formatScore } from "@/lib/format";
import { useAppRole } from "@/lib/roleStore";
import { useQueryClient } from "@tanstack/react-query";
import { AlertPreviewDrawer } from "./AlertPreviewDrawer";

type SavedViewId = "all_open" | "high_risk" | "cross_bank" | "in_review" | "escalated" | "false_positive";

const SAVED_VIEWS: readonly { id: SavedViewId; label: string }[] = [
  { id: "all_open", label: "All open" },
  { id: "high_risk", label: "High risk" },
  { id: "cross_bank", label: "2+ banks" },
  { id: "in_review", label: "In review" },
  { id: "escalated", label: "Escalated" },
  { id: "false_positive", label: "False pos." },
];

const PATTERN_OPTIONS = [
  { value: "", label: "All patterns" },
  { value: "CYCLE", label: "Cycle" },
  { value: "FAN-IN", label: "Fan-in" },
  { value: "FAN-OUT", label: "Fan-out" },
  { value: "SCATTER-GATHER", label: "Scatter-gather" },
  { value: "BIPARTITE", label: "Bipartite" },
  { value: "STACK", label: "Stack" },
];

const CROSS_BANK_LABELS: Record<string, { label: string; tone: "ok" | "medium" | "neutral" }> = {
  released: { label: "Released", tone: "ok" },
  held: { label: "Held", tone: "medium" },
  none: { label: "None", tone: "neutral" },
};

export default function AlertsPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { pushToast } = useToast();
  const { role, roleOption, tableDensity, setTableDensity } = useAppRole();
  const [searchParams, setSearchParams] = useSearchParams();

  // Keep token prefix search out of URL so no token identifier ever appears in URLs
  const [searchText, setSearchText] = useState("");
  const [previewAlert, setPreviewAlert] = useState<AlertSummary | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);

  const viewParam = (searchParams.get("view") as SavedViewId | null) ?? "all_open";
  const bandParam = searchParams.get("band") as AlertsQueryParams["band"] | undefined;
  const statusParam = searchParams.get("status") as AlertsQueryParams["status"] | undefined;
  const patternParam = searchParams.get("pattern") ?? "";
  const crossBankParam = searchParams.get("cross_bank") as AlertsQueryParams["cross_bank"] | undefined;
  const sortParam = (searchParams.get("sort") as AlertsQueryParams["sort"] | null) ?? "priority";
  const orderParam = (searchParams.get("order") as "asc" | "desc" | null) ?? "desc";
  const pageParam = Math.max(1, Number(searchParams.get("page") ?? "1") || 1);

  const queryParams: AlertsQueryParams = {
    view: viewParam,
    band: bandParam || undefined,
    status: statusParam || undefined,
    pattern: patternParam || undefined,
    cross_bank: crossBankParam || undefined,
    q: searchText.trim() || undefined,
    sort: sortParam,
    order: orderParam,
    page: pageParam,
    page_size: 50,
  };

  const alertsQuery = useAlertsQuery(queryParams);
  const data = alertsQuery.data?.data;
  const isBankRole = roleOption.bankId !== null;

  const updateParam = (updates: Record<string, string | null>) => {
    const next = new URLSearchParams(window.location.search);
    for (const [k, v] of Object.entries(updates)) {
      if (v === null || v === "") next.delete(k);
      else next.set(k, v);
    }
    if (!("page" in updates)) {
      next.delete("page");
    }
    setSearchParams(next, { replace: true });
  };

  const clearAllFilters = () => {
    setSearchText("");
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams();
        next.set("view", prev.get("view") ?? viewParam);
        return next;
      },
      { replace: true },
    );
  };

  const handleMarkInReview = async (alertId: string) => {
    try {
      await apiFetch(`/api/alerts/${encodeURIComponent(alertId)}/triage`, {
        role,
        method: "PATCH",
        body: { status: "in_review" },
      });
      void queryClient.invalidateQueries({ queryKey: [role, "alerts"] });
      void queryClient.invalidateQueries({ queryKey: [role, "overview"] });
      pushToast({ message: `${alertId} marked in review` });
    } catch (err) {
      pushToast({
        message: err instanceof Error ? err.message : "Unable to update triage status",
      });
    }
  };

  const activeChips = useMemo(() => {
    const chips: Array<{ key: string; label: string; clear: () => void }> = [];
    if (bandParam) chips.push({ key: "band", label: `Risk: ${bandParam}`, clear: () => updateParam({ band: null }) });
    if (statusParam) chips.push({ key: "status", label: `Status: ${statusParam}`, clear: () => updateParam({ status: null }) });
    if (crossBankParam) chips.push({ key: "cb", label: `Cross-bank: ${crossBankParam}`, clear: () => updateParam({ cross_bank: null }) });
    if (patternParam) chips.push({ key: "pat", label: `Pattern: ${patternParam}`, clear: () => updateParam({ pattern: null }) });
    if (searchText.trim()) chips.push({ key: "q", label: "Token filter active", clear: () => setSearchText("") });
    return chips;
  }, [bandParam, crossBankParam, patternParam, searchText, statusParam]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSortChange = (colId: string) => {
    const nextSort = colId as NonNullable<AlertsQueryParams["sort"]>;
    const nextOrder = sortParam === nextSort && orderParam === "desc" ? "asc" : "desc";
    updateParam({ sort: nextSort, order: nextOrder });
  };

  const alertIds = useMemo(() => (data?.items ?? []).map((a) => a.id), [data]);

  const columns: readonly TableColumn<AlertSummary>[] = [
    { id: "risk_band", header: "Risk", sortable: true, priority: 1, render: (a) => <RiskBadge risk={a.risk_band} /> },
    { id: "id", header: "Alert", priority: 1, render: (a) => <span className="font-mono-token">{a.id}</span> },
    {
      id: "tokens",
      header: "Sender -> Receiver",
      priority: 1,
      render: (a) => (
        <div className="inline-flex items-center gap-1.5">
          <TokenChip token={a.sender_token} />
          <span aria-hidden="true" className="text-ink-muted">{"->"}</span>
          {a.receiver_token ? <TokenChip token={a.receiver_token} /> : <span className="type-meta text-ink-muted">Not available</span>}
        </div>
      ),
    },
    { id: "fused_score", header: "Score", sortable: true, priority: 1, render: (a) => <ScoreBar value={a.fused_score} threshold={a.threshold} compact /> },
    { id: "local_score", header: "L", numeric: true, sortable: true, priority: 3, render: (a) => formatScore(a.local_score) },
    { id: "global_score", header: "G", numeric: true, sortable: true, priority: 3, render: (a) => formatScore(a.global_score) },
    { id: "graph_score", header: "Graph", numeric: true, sortable: true, priority: 3, render: (a) => formatScore(a.graph_score) },
    {
      id: "cross_bank",
      header: "Cross-bank",
      sortable: true,
      priority: 2,
      render: (a) => {
        const cfg = CROSS_BANK_LABELS[a.cross_bank] ?? { label: a.cross_bank, tone: "neutral" as const };
        return <Pill tone={cfg.tone}>{cfg.label}</Pill>;
      },
    },
    { id: "created_bucket", header: "When", sortable: true, priority: 3, render: (a) => formatBucketLabel(a.created_bucket) },
    { id: "status", header: "Status", sortable: true, priority: 1, render: (a) => <Pill tone={a.triage_status === "escalated" ? "high" : "neutral"}>{a.triage_status}</Pill> },
  ];

  const startItem = data && data.total_items > 0 ? (data.page - 1) * data.page_size + 1 : 0;
  const endItem = data ? Math.min(data.total_items, data.page * data.page_size) : 0;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
            Alerts
          </h1>
          <p className="type-meta text-ink-muted">
            Alerts support human investigation and are not automated fraud verdicts.
          </p>
        </div>

        {isBankRole ? (
          <div className="flex flex-wrap items-end gap-2">
            <Input
              label="Token prefix"
              placeholder="Search token or ID (/)"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              leadingIcon={<Search className="h-3.5 w-3.5" strokeWidth={1.5} />}
              data-page-search="true"
              className="w-48"
            />
            <Select
              label="Band"
              value={bandParam ?? ""}
              onChange={(e) => updateParam({ band: e.target.value || null })}
              options={[
                { value: "", label: "All bands" },
                { value: "high", label: "High" },
                { value: "medium", label: "Medium" },
                { value: "low", label: "Low" },
              ]}
            />
            <Select
              label="Status"
              value={statusParam ?? ""}
              onChange={(e) => updateParam({ status: e.target.value || null })}
              options={[
                { value: "", label: "All statuses" },
                { value: "new", label: "New" },
                { value: "in_review", label: "In review" },
                { value: "escalated", label: "Escalated" },
                { value: "false_positive", label: "False positive" },
              ]}
            />
            <Select
              label="Cross-bank"
              value={crossBankParam ?? ""}
              onChange={(e) => updateParam({ cross_bank: e.target.value || null })}
              options={[
                { value: "", label: "All cross-bank" },
                { value: "released", label: "Released" },
                { value: "held", label: "Held" },
                { value: "none", label: "None" },
              ]}
            />
            <Select
              label="Pattern"
              value={patternParam}
              onChange={(e) => updateParam({ pattern: e.target.value || null })}
              options={PATTERN_OPTIONS}
            />
            <SegmentedControl
              label="Table density"
              value={tableDensity}
              onChange={setTableDensity}
              options={[
                { value: "default", label: "Default" },
                { value: "compact", label: "Compact" },
              ]}
            />
          </div>
        ) : null}
      </div>

      {activeChips.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2">
          {activeChips.map((chip) => (
            <button
              key={chip.key}
              type="button"
              onClick={chip.clear}
              className="inline-flex h-6 items-center gap-1 rounded-full border border-line-strong bg-surface-sunken px-2 type-meta text-ink hover:bg-surface"
            >
              <span>{chip.label}</span>
              <X className="h-3 w-3" strokeWidth={1.5} />
            </button>
          ))}
          <Button variant="quiet" size="sm" onClick={clearAllFilters}>
            Clear all
          </Button>
        </div>
      ) : null}

      <DataBoundary
        isLoading={alertsQuery.isLoading}
        error={alertsQuery.error}
        data={data}
        meta={alertsQuery.data?.meta}
        onRetry={() => void alertsQuery.refetch()}
        loadingFallback={<TableSkeleton rows={8} columns={7} />}
      >
        {(d) =>
          d.counts_only ? (
            <div className="space-y-4">
              <EmptyState
                title="Counts only for central roles"
                description="Individual alert records and tokens stay inside each owning bank. Review aggregate counts below or switch to a Bank Investigator demo role."
              />
              <Table
                ariaLabel="Alert counts by bank"
                density={tableDensity}
                rows={Object.entries(d.counts.by_bank).map(([bank_id, total]) => ({ bank_id, total }))}
                getRowId={(r) => r.bank_id}
                columns={[
                  { id: "bank", header: "Bank", render: (r) => <BankBadge bank={r.bank_id} showName /> },
                  { id: "total", header: "Alerts", numeric: true, render: (r) => formatCount(r.total) },
                ]}
              />
            </div>
          ) : (
            <div className="flex flex-col min-[1400px]:flex-row gap-4 items-start">
              {/* Saved views rail */}
              <nav
                aria-label="Alert views"
                className="w-full min-[1400px]:w-[180px] shrink-0 flex min-[1400px]:flex-col gap-1 overflow-x-auto pb-1"
              >
                {SAVED_VIEWS.map((v) => {
                  const active = viewParam === v.id;
                  const count = d.counts.by_view?.[v.id] ?? 0;
                  return (
                    <button
                      key={v.id}
                      type="button"
                      onClick={() => updateParam({ view: v.id })}
                      className={[
                        "flex h-8 items-center justify-between gap-2 rounded-control px-2.5 type-table font-medium whitespace-nowrap transition-colors duration-fast",
                        active
                          ? "bg-accent-soft text-accent"
                          : "text-ink-muted hover:bg-surface-sunken hover:text-ink",
                      ].join(" ")}
                    >
                      <span>{v.label}</span>
                      <span className="tabular-nums type-meta">{formatCount(count)}</span>
                    </button>
                  );
                })}
              </nav>

              {/* Queue table & pagination */}
              <div className="min-w-0 flex-1 space-y-3">
                {d.items.length === 0 ? (
                  activeChips.length > 0 ? (
                    <EmptyState
                      title="No alerts match these filters"
                      description="Clear or adjust the active risk, status, pattern, or search filters."
                      actionLabel="Clear all filters"
                      onAction={clearAllFilters}
                    />
                  ) : (
                    <EmptyState
                      title="No alerts in this view"
                      description="No alerts are currently queued for this view inside your bank."
                    />
                  )
                ) : (
                  <>
                    <Table
                      ariaLabel="Alert investigation queue"
                      density={tableDensity}
                      columns={columns}
                      rows={d.items}
                      getRowId={(a) => a.id}
                      selectedId={previewAlert?.id ?? null}
                      sortBy={sortParam}
                      sortOrder={orderParam}
                      onSortChange={handleSortChange}
                      onSelectRow={(a) =>
                        navigate(`/alerts/${encodeURIComponent(a.id)}`, {
                          state: {
                            alertIds,
                            returnSearch: window.location.search || location.search,
                          },
                        })
                      }
                      onRowShortcutKey={(row, key, e) => {
                        if (key === " ") {
                          e.preventDefault();
                          setPreviewAlert(row);
                          setPreviewOpen(true);
                        } else if (key.toLowerCase() === "x") {
                          e.preventDefault();
                          void handleMarkInReview(row.id);
                        }
                      }}
                    />

                    <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                      <span className="type-meta tabular-nums text-ink-muted">
                        Showing {formatCount(startItem)}-{formatCount(endItem)} of{" "}
                        {formatCount(d.total_items)}
                      </span>
                      <div className="flex items-center gap-2">
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={d.page <= 1}
                          onClick={() => updateParam({ page: String(d.page - 1) })}
                        >
                          Previous
                        </Button>
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={d.page >= d.total_pages}
                          onClick={() => updateParam({ page: String(d.page + 1) })}
                        >
                          Next
                        </Button>
                      </div>
                    </div>
                  </>
                )}
              </div>
            </div>
          )
        }
      </DataBoundary>

      <AlertPreviewDrawer
        alert={previewAlert}
        open={previewOpen}
        onOpenChange={setPreviewOpen}
        onMarkInReview={(id) => void handleMarkInReview(id)}
        alertIds={alertIds}
        returnSearch={window.location.search || location.search}
      />
    </div>
  );
}
