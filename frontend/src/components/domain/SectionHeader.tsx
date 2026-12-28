import React from "react";

export interface SectionHeaderProps {
  title: string;
  description?: string;
  actions?: React.ReactNode;
}

export function SectionHeader({ title, description, actions }: SectionHeaderProps) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 pb-3 border-b border-line">
      <div className="space-y-0.5">
        <h2 className="type-section text-ink">{title}</h2>
        {description ? (
          <p className="type-meta text-ink-muted prose-measure">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
    </div>
  );
}
