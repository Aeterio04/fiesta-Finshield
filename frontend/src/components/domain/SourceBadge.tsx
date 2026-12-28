import React from "react";
import { AlertTriangle, CheckCircle2, HelpCircle, Layers } from "lucide-react";
import { Popover } from "@/components/ui/Popover";
import { KeyValueList } from "@/components/ui/KeyValueList";
import type { ApiMeta, SourceKind } from "@/lib/api/client";

export interface SourceBadgeProps {
  source: SourceKind;
  meta?: Partial<ApiMeta>;
}

const SOURCE_CONFIG: Record<
  SourceKind,
  { label: string; cls: string; icon: React.ReactNode }
> = {
  live: {
    label: "Live",
    cls: "bg-ok-soft text-ok border-line",
    icon: <CheckCircle2 className="h-3.5 w-3.5" strokeWidth={1.75} />,
  },
  mock: {
    label: "Sample data",
    cls: "bg-risk-medium-soft text-risk-medium border-risk-medium",
    icon: <AlertTriangle className="h-3.5 w-3.5" strokeWidth={1.75} />,
  },
  mixed: {
    label: "Mixed",
    cls: "bg-risk-medium-soft text-risk-medium border-line",
    icon: <Layers className="h-3.5 w-3.5" strokeWidth={1.75} />,
  },
  unavailable: {
    label: "Unavailable",
    cls: "bg-neutral-low-soft text-neutral-low border-line",
    icon: <HelpCircle className="h-3.5 w-3.5" strokeWidth={1.75} />,
  },
};

export function SourceBadge({ source, meta }: SourceBadgeProps) {
  const cfg = SOURCE_CONFIG[source];
  const trigger = (
    <button
      type="button"
      className={[
        "inline-flex h-6 items-center gap-1.5 rounded-full border px-2 type-meta font-medium whitespace-nowrap",
        "transition-colors duration-fast hover:opacity-90",
        cfg.cls,
      ].join(" ")}
    >
      {cfg.icon}
      <span>{cfg.label}</span>
    </button>
  );

  return (
    <Popover trigger={trigger} align="end">
      <div className="space-y-2 w-[300px]">
        <p className="type-table font-semibold text-ink">
          Data provenance: {cfg.label}
        </p>
        <KeyValueList
          items={[
            { label: "Run ID", value: meta?.run_id ?? "Not available", mono: true },
            { label: "Model version", value: meta?.model_version ?? "Not available", mono: true },
            { label: "Generated", value: meta?.generated_at ?? "Not available" },
          ]}
        />
        {meta?.notes && meta.notes.length > 0 ? (
          <ul className="list-disc pl-4 type-meta text-ink-muted space-y-1">
            {meta.notes.map((n, idx) => (
              <li key={idx}>{n}</li>
            ))}
          </ul>
        ) : null}
      </div>
    </Popover>
  );
}
