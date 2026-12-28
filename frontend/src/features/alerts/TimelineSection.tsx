import { useState } from "react";
import { Popover, SegmentedControl, Table, type TableColumn } from "@/components/ui";
import type { AlertDetail } from "@/lib/api/hooks";
import { formatBucketLabel } from "@/lib/format";

type TimelineRow = AlertDetail["timeline"][number];

function isHeldOrBlocked(ev: TimelineRow): boolean {
  const txt = `${ev.kind} ${ev.title} ${ev.detail}`.toLowerCase();
  return txt.includes("block") || txt.includes("held") || txt.includes("reject");
}

export function TimelineSection({ detail }: { detail: AlertDetail }) {
  const [viewMode, setViewMode] = useState<"axis" | "list">("axis");
  const sorted = [...detail.timeline].sort((a, b) => a.seq - b.seq);

  const columns: readonly TableColumn<TimelineRow>[] = [
    { id: "seq", header: "#", numeric: true, render: (e) => e.seq },
    { id: "bucket", header: "When", render: (e) => formatBucketLabel(e.bucket) },
    { id: "title", header: "Event", render: (e) => e.title },
    { id: "detail", header: "Detail", render: (e) => <span className="whitespace-normal">{e.detail}</span> },
  ];

  return (
    <section aria-label="What happened" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="type-section text-ink">What happened</h2>
          <p className="type-meta text-ink-muted">
            Coarse time buckets along the event timeline. Dashed outline indicates blocked or held items.
          </p>
        </div>
        <SegmentedControl
          label="Timeline display mode"
          value={viewMode}
          onChange={setViewMode}
          options={[
            { value: "axis", label: "Axis" },
            { value: "list", label: "List" },
          ]}
        />
      </div>

      {viewMode === "list" ? (
        <Table
          ariaLabel="Alert event timeline"
          rows={sorted}
          getRowId={(e) => String(e.seq)}
          columns={columns}
        />
      ) : (
        <div className="rounded-panel border border-line bg-surface p-3">
          <div className="relative flex flex-wrap md:flex-nowrap items-stretch gap-3 py-1">
            <div
              aria-hidden="true"
              className="pointer-events-none hidden md:block absolute inset-x-4 top-1/2 h-px bg-line-strong"
            />
            {sorted.map((ev) => {
              const dashed = isHeldOrBlocked(ev);
              return (
                <Popover
                  key={ev.seq}
                  align="start"
                  trigger={
                    <button
                      type="button"
                      className={[
                        "relative z-[var(--z-sticky)] min-w-[148px] flex-1 flex flex-col items-start gap-0.5 rounded-control px-2.5 py-2 text-left transition-colors duration-fast",
                        dashed
                          ? "border border-dashed border-risk-medium bg-risk-medium-soft hover:bg-surface"
                          : "border border-line-strong bg-surface hover:bg-surface-sunken",
                      ].join(" ")}
                    >
                      <span className="type-meta text-ink-muted tabular-nums whitespace-nowrap">
                        {formatBucketLabel(ev.bucket)}
                      </span>
                      <span className="type-table font-medium text-ink leading-snug">
                        {ev.title}
                      </span>
                    </button>
                  }
                >
                  <div className="space-y-1 max-w-xs">
                    <div className="type-table font-semibold text-ink">{ev.title}</div>
                    <div className="type-meta text-ink-muted">
                      Step {ev.seq} · {formatBucketLabel(ev.bucket)}
                    </div>
                    <p className="type-body text-ink">{ev.detail}</p>
                  </div>
                </Popover>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
