import { AlertCircle, CheckCircle2, Info, ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { KeyValueList, type KeyValueItem } from "@/components/ui/KeyValueList";

export type TimelineStatus = "passed" | "blocked" | "info" | "failed";

export interface TimelineEntry {
  id: string;
  title: string;
  time: string;
  status: TimelineStatus;
  fields?: readonly KeyValueItem[];
  actionLabel?: string;
  onAction?: () => void;
}

export interface ActivityTimelineProps {
  banner?: string;
  entries: readonly TimelineEntry[];
}

function StatusIcon({ status }: { status: TimelineStatus }) {
  if (status === "passed") {
    return <CheckCircle2 className="h-4 w-4 text-ok shrink-0" strokeWidth={1.75} />;
  }
  if (status === "blocked") {
    return <ShieldAlert className="h-4 w-4 text-risk-medium shrink-0" strokeWidth={1.75} />;
  }
  if (status === "failed") {
    return <AlertCircle className="h-4 w-4 text-risk-high shrink-0" strokeWidth={1.75} />;
  }
  return <Info className="h-4 w-4 text-accent shrink-0" strokeWidth={1.75} />;
}

export function ActivityTimeline({ banner, entries }: ActivityTimelineProps) {
  return (
    <div className="space-y-3">
      {banner ? (
        <div className="flex items-start gap-2 rounded-control border border-line bg-accent-soft px-3 py-2 type-table text-ink">
          <Info className="h-4 w-4 text-accent shrink-0 mt-0.5" strokeWidth={1.5} />
          <span>{banner}</span>
        </div>
      ) : null}

      <ol className="space-y-3">
        {entries.map((entry) => (
          <li key={entry.id} className="space-y-2 border-b border-line pb-3 last:border-b-0 last:pb-0">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <StatusIcon status={entry.status} />
                <span className="type-table font-medium text-ink truncate">
                  {entry.title}
                </span>
              </div>
              <span className="type-meta tabular-nums text-ink-muted whitespace-nowrap">
                {entry.time}
              </span>
            </div>

            {entry.fields && entry.fields.length > 0 ? (
              <div className="rounded-control border border-line bg-surface-sunken/50 px-3 py-1">
                <KeyValueList items={entry.fields} />
              </div>
            ) : null}

            {entry.actionLabel && entry.onAction ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={entry.onAction}
                className="w-full"
              >
                {entry.actionLabel}
              </Button>
            ) : null}
          </li>
        ))}
      </ol>
    </div>
  );
}
