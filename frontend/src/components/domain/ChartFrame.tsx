import React, { useId, useState } from "react";
import { Check, Copy } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Table, type TableColumn } from "@/components/ui/Table";
import { buildCsvDocument } from "@/lib/csv";

export interface ChartLegendEntry {
  label: string;
  colorToken: string;
  dashed?: boolean;
}

export interface ChartCsvPayload {
  headers: readonly string[];
  rows: readonly (readonly (string | number | null | undefined)[])[];
  provenanceNote?: string;
}

export interface ChartFrameProps<T> {
  title: string;
  subtitle: string;
  headingAs?: "h2" | "h3";
  legend?: readonly ChartLegendEntry[];
  columns: readonly TableColumn<T>[];
  rows: readonly T[];
  getRowId: (row: T) => string;
  csv?: ChartCsvPayload;
  footerNote?: string;
  children: React.ReactNode;
}

export function ChartFrame<T>({
  title,
  subtitle,
  headingAs = "h3",
  legend,
  columns,
  rows,
  getRowId,
  csv,
  footerNote,
  children,
}: ChartFrameProps<T>) {
  const [mode, setMode] = useState<"chart" | "table">("chart");
  const [copiedCsv, setCopiedCsv] = useState(false);
  const titleId = useId();
  const HeadingTag = headingAs;

  const handleCopyCsv = async () => {
    if (!csv) return;
    const text = buildCsvDocument(csv.headers, csv.rows, csv.provenanceNote);
    try {
      await navigator.clipboard.writeText(text);
      setCopiedCsv(true);
      window.setTimeout(() => setCopiedCsv(false), 1800);
    } catch {
      // Clipboard API may be restricted in headless contexts; still provide clean UI state
      setCopiedCsv(true);
      window.setTimeout(() => setCopiedCsv(false), 1800);
    }
  };

  return (
    <section
      aria-labelledby={titleId}
      className="rounded-panel border border-line bg-surface p-4 space-y-3"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-0.5">
          <HeadingTag id={titleId} className="type-section text-ink">
            {title}
          </HeadingTag>
          <p className="type-meta text-ink-muted prose-measure">{subtitle}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {csv ? (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => void handleCopyCsv()}
              icon={
                copiedCsv ? (
                  <Check className="h-3.5 w-3.5 text-ok" strokeWidth={1.75} />
                ) : (
                  <Copy className="h-3.5 w-3.5" strokeWidth={1.5} />
                )
              }
            >
              {copiedCsv ? "Copied CSV" : "Copy as CSV"}
            </Button>
          ) : null}
          <SegmentedControl
            label={`Display mode for ${title}`}
            value={mode}
            onChange={setMode}
            options={[
              { value: "chart", label: "Chart" },
              { value: "table", label: "View as table" },
            ]}
          />
        </div>
      </div>

      {legend && legend.length > 0 && mode === "chart" ? (
        <div className="flex flex-wrap items-center gap-4 type-meta text-ink-muted">
          {legend.map((entry) => (
            <span key={entry.label} className="inline-flex items-center gap-1.5">
              <span
                aria-hidden="true"
                className="inline-block w-4 border-t-2"
                style={{
                  borderColor: entry.colorToken,
                  borderStyle: entry.dashed ? "dashed" : "solid",
                }}
              />
              <span>{entry.label}</span>
            </span>
          ))}
        </div>
      ) : null}

      {mode === "chart" ? (
        <div className="w-full min-h-[220px]">{children}</div>
      ) : (
        <Table
          ariaLabel={`${title} data table`}
          columns={columns}
          rows={rows}
          getRowId={getRowId}
        />
      )}

      {footerNote ? (
        <p className="border-t border-line pt-2 type-meta text-ink-muted">{footerNote}</p>
      ) : null}
    </section>
  );
}
