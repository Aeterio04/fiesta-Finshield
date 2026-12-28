import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, ChevronLeft, ChevronRight, MoreHorizontal } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { ContextPanel, DataBoundary, RiskBadge, TokenChip } from "@/components/domain";
import {
  Button,
  Collapsible,
  DropdownMenu,
  EmptyState,
  KeyValueList,
  Pill,
  Select,
  TableSkeleton,
  useToast,
} from "@/components/ui";
import { ApiClientError, type UnwrappedResponse } from "@/lib/api/client";
import {
  type AlertDetail,
  type TriagePatchRequest,
  useAlertDetailQuery,
  useTriageMutation,
} from "@/lib/api/hooks";
import { formatBucketLabel, formatScore } from "@/lib/format";
import { useAppRole } from "@/lib/roleStore";
import { ConnectedTokensGraph } from "./ConnectedTokensGraph";
import { DivergingReasonsSection } from "./DivergingReasonsSection";
import { ScoreSummarySection } from "./ScoreSummarySection";
import { SeenElsewherePanel } from "./SeenElsewherePanel";
import { TimelineSection } from "./TimelineSection";
import { TriageNoteDialog } from "./TriageNoteDialog";

export default function AlertDetailPage() {
  const { id } = useParams<{ id: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { pushToast } = useToast();
  const { role } = useAppRole();

  const detailQuery = useAlertDetailQuery(id);
  const triageMutation = useTriageMutation(id ?? "");
  const [noteDialogStatus, setNoteDialogStatus] = useState<TriagePatchRequest["status"] | null>(null);

  const navState = location.state as { alertIds?: string[]; returnSearch?: string } | null;
  const alertIds = navState?.alertIds ?? [];
  const returnSearch = navState?.returnSearch ?? "";
  const backTo = returnSearch ? `/alerts${returnSearch}` : "/alerts";
  const currentIdx = id ? alertIds.indexOf(id) : -1;
  const prevId = currentIdx > 0 ? alertIds[currentIdx - 1] : undefined;
  const nextId = currentIdx >= 0 && currentIdx < alertIds.length - 1 ? alertIds[currentIdx + 1] : undefined;

  const commitTriage = async (newStatus: TriagePatchRequest["status"], note?: string) => {
    if (!id) return;
    const cacheKey = [role, "alerts", "detail", id] as const;
    const previous = queryClient.getQueryData<UnwrappedResponse<AlertDetail>>(cacheKey);
    const prevStatus = previous?.data?.summary.triage_status;

    if (previous?.data) {
      queryClient.setQueryData<UnwrappedResponse<AlertDetail>>(cacheKey, {
        ...previous,
        data: {
          ...previous.data,
          summary: { ...previous.data.summary, triage_status: newStatus },
        },
      });
    }

    try {
      await triageMutation.mutateAsync({ status: newStatus, note });
      pushToast({
        message: `Alert ${id} set to ${newStatus.replace("_", " ")}`,
        undoLabel: prevStatus ? "Undo" : undefined,
        onUndo: prevStatus
          ? () => {
              void triageMutation.mutateAsync({ status: prevStatus });
            }
          : undefined,
      });
    } catch (err) {
      if (previous) {
        queryClient.setQueryData(cacheKey, previous);
      }
      pushToast({
        message: err instanceof Error ? err.message : "Failed to save triage status; reverted.",
      });
      throw err;
    }
  };

  const handleStatusSelect = (next: TriagePatchRequest["status"]) => {
    if (next === "escalated" || next === "false_positive") {
      setNoteDialogStatus(next);
      return;
    }
    void commitTriage(next);
  };

  // Explicit 404 / 403 error handling
  if (detailQuery.error instanceof ApiClientError) {
    if (detailQuery.error.status === 404) {
      return (
        <div className="space-y-4">
          <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
            Alert not found
          </h1>
          <EmptyState
            title="Alert not found"
            description="This alert does not exist inside your bank's scope."
            actionLabel="Back to alerts"
            onAction={() => navigate(backTo)}
          />
        </div>
      );
    }
    if (detailQuery.error.status === 403) {
      return (
        <div className="space-y-4">
          <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
            Not available for this role
          </h1>
          <EmptyState
            title="Restricted to bank investigators"
            description="Switch to the owning bank investigator role to inspect individual alert records."
            actionLabel="Back to alerts"
            onAction={() => navigate(backTo)}
          />
        </div>
      );
    }
  }

  return (
    <DataBoundary
      isLoading={detailQuery.isLoading}
      error={detailQuery.error}
      data={detailQuery.data?.data}
      meta={detailQuery.data?.meta}
      onRetry={() => void detailQuery.refetch()}
      loadingFallback={<TableSkeleton rows={6} columns={4} />}
    >
      {(detail) => {
        const { summary, versions } = detail;
        return (
          <div className="flex flex-col-reverse xl:flex-row gap-6">
            <div className="min-w-0 flex-1 space-y-6">
              {/* Investigation header */}
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <Link
                      to={backTo}
                      className="no-print inline-flex items-center gap-1 type-table text-ink-muted hover:text-ink"
                    >
                      <ArrowLeft className="h-4 w-4" strokeWidth={1.5} />
                      <span>Back to alerts</span>
                    </Link>
                    <h1 id="page-heading" tabIndex={-1} className="type-page font-mono-token text-ink outline-none">
                      {summary.id}
                    </h1>
                    <RiskBadge risk={summary.risk_band} />
                  </div>

                  <div className="flex flex-wrap items-center gap-2 no-print">
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={!prevId}
                      icon={<ChevronLeft className="h-3.5 w-3.5" strokeWidth={1.5} />}
                      onClick={() => prevId && navigate(`/alerts/${encodeURIComponent(prevId)}`, { state: { alertIds, returnSearch } })}
                    >
                      Prev
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={!nextId}
                      icon={<ChevronRight className="h-3.5 w-3.5" strokeWidth={1.5} />}
                      onClick={() => nextId && navigate(`/alerts/${encodeURIComponent(nextId)}`, { state: { alertIds, returnSearch } })}
                    >
                      Next
                    </Button>

                    <Select
                      label="Triage status"
                      hideLabel
                      value={summary.triage_status}
                      onChange={(e) => handleStatusSelect(e.target.value as TriagePatchRequest["status"])}
                      options={[
                        { value: "new", label: "New" },
                        { value: "in_review", label: "In review" },
                        { value: "escalated", label: "Escalated" },
                        { value: "false_positive", label: "False positive" },
                      ]}
                    />

                    <DropdownMenu
                      trigger={
                        <Button variant="secondary" size="sm" icon={<MoreHorizontal className="h-4 w-4" strokeWidth={1.5} />}>
                          More
                        </Button>
                      }
                      items={[
                        {
                          id: "copy",
                          label: "Copy alert ID",
                          onSelect: () => {
                            void navigator.clipboard?.writeText(summary.id);
                            pushToast({ message: `Copied ${summary.id}` });
                          },
                        },
                        {
                          id: "network",
                          label: "View in network",
                          onSelect: () => navigate(`/network?token=${encodeURIComponent(summary.sender_token)}`),
                        },
                        {
                          id: "print",
                          label: "Print summary",
                          onSelect: () => window.print(),
                        },
                      ]}
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 type-table text-ink-muted">
                  <span>Sender</span>
                  <TokenChip token={summary.sender_token} />
                  <span aria-hidden="true">{"->"}</span>
                  <span>Receiver</span>
                  {summary.receiver_token ? (
                    <TokenChip token={summary.receiver_token} />
                  ) : (
                    <span>Not available</span>
                  )}
                  <span>·</span>
                  <span>{formatBucketLabel(summary.created_bucket)}</span>
                  <span>·</span>
                  <span>{formatBucketLabel(summary.amount_bucket)}</span>
                  <span>·</span>
                  <span className="break-words">{formatBucketLabel(summary.payment_format)}</span>
                </div>
              </div>

              <ScoreSummarySection detail={detail} />

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <DivergingReasonsSection detail={detail} />
                <SeenElsewherePanel detail={detail} />
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <ConnectedTokensGraph detail={detail} />
                <TimelineSection detail={detail} />
              </div>
            </div>

            <ContextPanel title="Case context" description="Token facts, versions, and audit trail">
              <div className="space-y-3">
                <div className="rounded-control border border-line bg-surface-sunken/60 p-3 type-meta text-ink-muted">
                  Alerts support human investigation. They are not a fraud verdict.
                </div>

                <Collapsible title="Other alerts in this bank">
                  {(detail.related_alerts ?? []).length === 0 ? (
                    <p className="type-meta text-ink-muted">No other alerts share these tokens in your bank.</p>
                  ) : (
                    <ul className="divide-y divide-line">
                      {(detail.related_alerts ?? []).map((rel) => (
                        <li key={rel.id} className="py-1.5 flex items-center justify-between gap-2">
                          <Link
                            to={`/alerts/${encodeURIComponent(rel.id)}`}
                            className="font-mono-token type-meta text-accent hover:underline"
                          >
                            {rel.id}
                          </Link>
                          <div className="flex items-center gap-1.5">
                            <span className="type-meta text-ink-muted">{formatScore(rel.fused_score)}</span>
                            <Pill tone={rel.risk_band === "high" ? "high" : "neutral"}>{rel.risk_band}</Pill>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </Collapsible>

                <Collapsible title="Model & feature versions">
                  <KeyValueList
                    items={[
                      { label: "Global MLP", value: versions.model ?? "Not available", mono: true },
                      { label: "Schema", value: versions.feature_schema ?? "Not available", mono: true },
                      { label: "Calibration", value: versions.calibration ?? "Not available", mono: true },
                      { label: "Token period", value: versions.token_period ?? "Not available", mono: true },
                    ]}
                  />
                </Collapsible>

                <Collapsible title="Triage history">
                  {detail.triage_history.length === 0 ? (
                    <p className="type-meta text-ink-muted">No triage updates recorded yet.</p>
                  ) : (
                    <ul className="space-y-2">
                      {detail.triage_history.map((h, idx) => (
                        <li key={idx} className="rounded-control border border-line p-2 type-meta space-y-0.5">
                          <div className="flex justify-between font-medium text-ink">
                            <span>{h.status}</span>
                            <span className="text-ink-muted">{h.changed_by_role}</span>
                          </div>
                          <div className="text-ink-muted">{h.changed_at.slice(0, 19)}Z</div>
                          {h.note ? <p className="text-ink pt-1">{h.note}</p> : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </Collapsible>
              </div>
            </ContextPanel>

            <TriageNoteDialog
              open={noteDialogStatus !== null}
              targetStatus={noteDialogStatus}
              onOpenChange={(open) => {
                if (!open) setNoteDialogStatus(null);
              }}
              onConfirm={commitTriage}
            />
          </div>
        );
      }}
    </DataBoundary>
  );
}
