import { Link } from "react-router-dom";
import { DataBoundary, RiskBadge, ScoreBar, TokenChip } from "@/components/domain";
import { Button, Drawer, KeyValueList, Pill } from "@/components/ui";
import { type AlertSummary, useAlertDetailQuery } from "@/lib/api/hooks";
import { getPlainFeatureLabel } from "@/lib/featureLabels";
import { formatScore, formatSignedDelta } from "@/lib/format";

export interface AlertPreviewDrawerProps {
  alert: AlertSummary | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onMarkInReview: (alertId: string) => void;
  alertIds: readonly string[];
  returnSearch?: string;
}

export function AlertPreviewDrawer({
  alert,
  open,
  onOpenChange,
  onMarkInReview,
  alertIds,
  returnSearch,
}: AlertPreviewDrawerProps) {
  const detailQuery = useAlertDetailQuery(open && alert ? alert.id : undefined);

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title={alert ? `Alert ${alert.id}` : "Alert preview"}
      description="Quick summary and top 3 local XGBoost reasons"
    >
      {alert ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <RiskBadge risk={alert.risk_band} />
            <Pill tone="neutral">{alert.triage_status}</Pill>
          </div>

          <div className="space-y-2 border-y border-line py-3">
            <ScoreBar label="Fused score" value={alert.fused_score} threshold={alert.threshold} />
            <KeyValueList
              items={[
                { label: "Local XGBoost", value: formatScore(alert.local_score) },
                { label: "Global MLP", value: formatScore(alert.global_score) },
                { label: "Graph signal", value: formatScore(alert.graph_score) },
                { label: "Sender", value: <TokenChip token={alert.sender_token} /> },
                {
                  label: "Receiver",
                  value: alert.receiver_token ? (
                    <TokenChip token={alert.receiver_token} />
                  ) : (
                    "Not available"
                  ),
                },
              ]}
            />
          </div>

          <div className="space-y-2">
            <div className="type-table font-semibold text-ink">
              Top 3 local XGBoost reasons
            </div>
            <p className="type-meta text-ink-muted">
              Explains the local XGBoost model only, not the fused score.
            </p>
            <DataBoundary
              isLoading={detailQuery.isLoading}
              error={detailQuery.error}
              data={detailQuery.data?.data}
              meta={detailQuery.data?.meta}
              isEmpty={(d) => d.reasons.length === 0}
              emptyTitle="No SHAP reasons recorded"
              emptyDescription="Local XGBoost feature explanations were not exported for this alert."
            >
              {(detail) => (
                <ul className="divide-y divide-line rounded-panel border border-line bg-surface-sunken/40 px-3">
                  {detail.reasons.slice(0, 3).map((r) => (
                    <li key={r.feature} className="py-2 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="type-table text-ink truncate">
                          {getPlainFeatureLabel(r.feature, r.label)}
                        </div>
                        <div className="type-meta text-ink-muted">{r.value_display}</div>
                      </div>
                      <span
                        className={[
                          "type-table tabular-nums font-medium shrink-0",
                          r.direction === "positive" ? "text-risk-high" : "text-ok",
                        ].join(" ")}
                      >
                        {formatSignedDelta(r.contribution, 2)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </DataBoundary>
          </div>

          <div className="flex flex-wrap items-center gap-2 pt-2">
            <Link
              to={`/alerts/${encodeURIComponent(alert.id)}`}
              state={{ alertIds, returnSearch }}
              className="inline-flex h-8 items-center justify-center rounded-control bg-accent px-3 type-table font-medium text-surface hover:opacity-95 no-underline"
            >
              Open investigation
            </Link>
            <Button
              variant="secondary"
              size="md"
              onClick={() => onMarkInReview(alert.id)}
              disabled={alert.triage_status === "in_review"}
            >
              Mark in review
            </Button>
          </div>
        </div>
      ) : null}
    </Drawer>
  );
}
