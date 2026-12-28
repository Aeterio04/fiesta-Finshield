import { CheckCircle2, Circle, XCircle } from "lucide-react";

export interface GateCheckRow {
  name: string;
  passed: boolean | null;
  summary: string;
}

export interface GateChecklistProps {
  title?: string;
  items: readonly GateCheckRow[];
}

export function GateChecklist({ title = "Promotion gates", items }: GateChecklistProps) {
  const complete = items.filter((i) => i.passed === true).length;
  const pct = items.length > 0 ? Math.round((complete / items.length) * 100) : 0;

  return (
    <div className="rounded-panel border border-line bg-surface p-4 space-y-3">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="type-section text-ink">{title}</h3>
        <span className="type-meta tabular-nums text-ink-muted">
          {complete} of {items.length} complete
        </span>
      </div>

      <div className="h-1.5 w-full rounded-full bg-surface-sunken overflow-hidden">
        <div
          className="h-full rounded-full bg-ok transition-all duration-fast"
          style={{ width: `${pct}%` }}
        />
      </div>

      <ul className="divide-y divide-line">
        {items.map((item) => (
          <li key={item.name} className="flex items-start gap-2.5 py-2">
            {item.passed === true ? (
              <CheckCircle2 className="h-4 w-4 text-ok shrink-0 mt-0.5" strokeWidth={1.75} />
            ) : item.passed === false ? (
              <XCircle className="h-4 w-4 text-risk-high shrink-0 mt-0.5" strokeWidth={1.75} />
            ) : (
              <Circle className="h-4 w-4 text-ink-faint shrink-0 mt-0.5" strokeWidth={1.5} />
            )}
            <div className="min-w-0 flex-1">
              <div className="type-table font-medium text-ink">{item.name}</div>
              <div className="type-meta text-ink-muted">{item.summary}</div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
