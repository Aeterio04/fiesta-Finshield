import React, { useRef, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import type { TableDensity } from "@/lib/storage";

export type ColumnPriority = 1 | 2 | 3;

export interface TableColumn<T> {
  id: string;
  header: string;
  numeric?: boolean;
  sortable?: boolean;
  priority?: ColumnPriority;
  render: (row: T) => React.ReactNode;
}

export interface TableProps<T> {
  columns: readonly TableColumn<T>[];
  rows: readonly T[];
  getRowId: (row: T) => string;
  selectedId?: string | null;
  onSelectRow?: (row: T) => void;
  onRowFocusChange?: (row: T) => void;
  onRowShortcutKey?: (row: T, key: string, event: React.KeyboardEvent<HTMLTableRowElement>) => void;
  sortBy?: string;
  sortOrder?: "asc" | "desc";
  onSortChange?: (colId: string) => void;
  density?: TableDensity;
  ariaLabel: string;
}

function priorityClass(priority: ColumnPriority | undefined): string {
  if (priority === 3) return "hidden min-[1400px]:table-cell";
  if (priority === 2) return "hidden lg:table-cell";
  return "";
}

export function Table<T>({
  columns,
  rows,
  getRowId,
  selectedId,
  onSelectRow,
  onRowFocusChange,
  onRowShortcutKey,
  sortBy,
  sortOrder = "desc",
  onSortChange,
  density = "default",
  ariaLabel,
}: TableProps<T>) {
  const rowHeightClass = density === "compact" ? "h-7" : "h-9";
  const [focusedIndex, setFocusedIndex] = useState<number>(0);
  const rowRefs = useRef<Array<HTMLTableRowElement | null>>([]);

  const handleRowKeyDown = (idx: number, row: T, e: React.KeyboardEvent<HTMLTableRowElement>) => {
    if (e.key === "j" || e.key === "ArrowDown") {
      e.preventDefault();
      const next = Math.min(rows.length - 1, idx + 1);
      setFocusedIndex(next);
      const nextRow = rows[next];
      if (nextRow) onRowFocusChange?.(nextRow);
      rowRefs.current[next]?.focus();
    } else if (e.key === "k" || e.key === "ArrowUp") {
      e.preventDefault();
      const prev = Math.max(0, idx - 1);
      setFocusedIndex(prev);
      const prevRow = rows[prev];
      if (prevRow) onRowFocusChange?.(prevRow);
      rowRefs.current[prev]?.focus();
    } else if (e.key === "Enter" && onSelectRow) {
      e.preventDefault();
      onSelectRow(row);
    } else {
      onRowShortcutKey?.(row, e.key, e);
    }
  };

  return (
    <div className="w-full overflow-x-auto rounded-panel border border-line bg-surface">
      <table aria-label={ariaLabel} className="w-full border-collapse text-left">
        <thead className="sticky top-0 z-[var(--z-sticky)] bg-surface-sunken border-b border-line">
          <tr className="h-9">
            {columns.map((col) => {
              const isSorted = sortBy === col.id;
              const ariaSort = col.sortable
                ? isSorted
                  ? sortOrder === "asc"
                    ? "ascending"
                    : "descending"
                  : "none"
                : undefined;
              return (
                <th
                  key={col.id}
                  scope="col"
                  aria-sort={ariaSort}
                  className={[
                    "px-3 type-meta font-medium text-ink-muted whitespace-nowrap select-none",
                    col.numeric ? "text-right" : "text-left",
                    priorityClass(col.priority),
                  ].join(" ")}
                >
                  {col.sortable && onSortChange ? (
                    <button
                      type="button"
                      onClick={() => onSortChange(col.id)}
                      className={[
                        "inline-flex items-center gap-1 hover:text-ink",
                        col.numeric ? "flex-row-reverse" : "",
                      ].join(" ")}
                    >
                      <span>{col.header}</span>
                      {isSorted ? (
                        sortOrder === "asc" ? (
                          <ArrowUp className="h-3.5 w-3.5 text-accent" strokeWidth={1.5} />
                        ) : (
                          <ArrowDown className="h-3.5 w-3.5 text-accent" strokeWidth={1.5} />
                        )
                      ) : (
                        <ArrowUpDown className="h-3.5 w-3.5 text-ink-faint" strokeWidth={1.5} />
                      )}
                    </button>
                  ) : (
                    col.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map((row, idx) => {
            const id = getRowId(row);
            const selected = selectedId === id;
            return (
              <tr
                key={id}
                ref={(el) => {
                  rowRefs.current[idx] = el;
                }}
                tabIndex={idx === focusedIndex ? 0 : -1}
                aria-selected={selected || undefined}
                onClick={() => {
                  setFocusedIndex(idx);
                  onSelectRow?.(row);
                }}
                onKeyDown={(e) => handleRowKeyDown(idx, row, e)}
                className={[
                  rowHeightClass,
                  "type-table text-ink transition-colors duration-fast outline-none",
                  onSelectRow ? "cursor-pointer" : "",
                  selected
                    ? "bg-accent-soft shadow-[inset_2px_0_0_var(--accent)]"
                    : "hover:bg-surface-sunken",
                ].join(" ")}
              >
                {columns.map((col) => (
                  <td
                    key={col.id}
                    className={[
                      "px-3 whitespace-nowrap",
                      col.numeric ? "text-right tabular-nums" : "text-left",
                      priorityClass(col.priority),
                    ].join(" ")}
                  >
                    {col.render(row)}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
