import React from "react";
import { Pill, type PillTone } from "@/components/ui/Pill";

export interface SettingRowProps {
  icon?: React.ReactNode;
  label: string;
  description?: string;
  value: string;
  tone?: PillTone;
}

export function SettingRow({
  icon,
  label,
  description,
  value,
  tone = "neutral",
}: SettingRowProps) {
  return (
    <div className="flex items-center justify-between gap-4 border-b border-line py-3 last:border-b-0">
      <div className="flex items-start gap-2.5 min-w-0">
        {icon ? <span className="mt-0.5 text-ink-muted shrink-0">{icon}</span> : null}
        <div className="min-w-0">
          <div className="type-table font-medium text-ink">{label}</div>
          {description ? (
            <div className="type-meta text-ink-muted prose-measure">{description}</div>
          ) : null}
        </div>
      </div>
      <Pill tone={tone}>{value}</Pill>
    </div>
  );
}
