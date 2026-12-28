import React from "react";

export interface KeyValueItem {
  label: string;
  value: React.ReactNode;
  mono?: boolean;
}

export interface KeyValueListProps {
  items: readonly KeyValueItem[];
  className?: string;
}

export function KeyValueList({ items, className = "" }: KeyValueListProps) {
  return (
    <dl className={["divide-y divide-line", className].join(" ")}>
      {items.map((item) => (
        <div key={item.label} className="flex items-start gap-3 py-1.5">
          <dt className="w-[120px] shrink-0 type-meta text-ink-muted">
            {item.label}
          </dt>
          <dd
            className={[
              "min-w-0 flex-1 type-table text-ink break-words",
              item.mono ? "font-mono-token" : "tabular-nums",
            ].join(" ")}
          >
            {item.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}
