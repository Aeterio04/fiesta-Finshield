import { Tooltip } from "@/components/ui/Tooltip";
import { formatScore } from "@/lib/format";

export interface ComparisonBarItem {
  label: string;
  itemValue: number | null | undefined;
  typicalValue: number | null | undefined;
  unitLabel?: string;
}

export interface ComparisonBarsProps {
  items: readonly ComparisonBarItem[];
  max?: number;
  itemSeriesLabel?: string;
  typicalSeriesLabel?: string;
}

export function ComparisonBars({
  items,
  max = 1,
  itemSeriesLabel = "This item",
  typicalSeriesLabel = "Typical",
}: ComparisonBarsProps) {
  const safeMax = max > 0 ? max : 1;

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-4 type-meta text-ink-muted">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-3 rounded-control bg-accent" />
          <span>{itemSeriesLabel}</span>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-3 rounded-control bg-surface-sunken border border-line-strong" />
          <span>{typicalSeriesLabel}</span>
        </span>
      </div>

      <div className="relative space-y-3">
        {/* Dotted gridlines aligned to bar track (112px label + 12px gap on left; 56px value + 12px gap on right) */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 left-[124px] right-[68px] flex justify-between"
        >
          {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
            <div key={tick} className="h-full border-l border-dashed border-line" />
          ))}
        </div>

        {items.map((item) => {
          const v1 =
            item.itemValue !== null && item.itemValue !== undefined && Number.isFinite(item.itemValue)
              ? Math.min(100, Math.max(0, (item.itemValue / safeMax) * 100))
              : 0;
          const v2 =
            item.typicalValue !== null && item.typicalValue !== undefined && Number.isFinite(item.typicalValue)
              ? Math.min(100, Math.max(0, (item.typicalValue / safeMax) * 100))
              : 0;
          const tip = (
            <div className="space-y-0.5 tabular-nums">
              <div>
                {itemSeriesLabel}: {formatScore(item.itemValue)}
                {item.unitLabel ? ` ${item.unitLabel}` : ""}
              </div>
              <div>
                {typicalSeriesLabel}: {formatScore(item.typicalValue)}
                {item.unitLabel ? ` ${item.unitLabel}` : ""}
              </div>
            </div>
          );

          return (
            <Tooltip key={item.label} content={tip} side="top">
              <div
                tabIndex={0}
                className="relative flex items-center gap-3 rounded-control py-0.5 outline-none hover:bg-surface-sunken/60"
              >
                <span className="w-28 shrink-0 truncate type-table text-ink">
                  {item.label}
                </span>
                <div className="flex-1 space-y-1">
                  <div className="h-2 w-full rounded-control bg-transparent">
                    <div
                      className="h-full rounded-control bg-accent transition-all duration-fast"
                      style={{ width: `${v1}%` }}
                    />
                  </div>
                  <div className="h-2 w-full rounded-control bg-transparent">
                    <div
                      className="h-full rounded-control bg-surface-sunken border border-line-strong transition-all duration-fast"
                      style={{ width: `${v2}%` }}
                    />
                  </div>
                </div>
                <span className="w-14 shrink-0 text-right type-meta tabular-nums text-ink-muted">
                  {formatScore(item.itemValue)}
                </span>
              </div>
            </Tooltip>
          );
        })}
      </div>
    </div>
  );
}
