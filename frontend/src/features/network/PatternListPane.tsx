import { Search } from "lucide-react";
import { PatternGlyph } from "@/components/domain";
import { EmptyState, Input, Pill, Select, Tooltip } from "@/components/ui";
import { formatCount, formatScore } from "@/lib/format";
import { getPatternDefinition } from "@/lib/featureLabels";
import type { Schema } from "@/lib/api/hooks";

export type PatternItem = Schema["Pattern"];

interface PatternListPaneProps {
  patterns: readonly PatternItem[];
  selectedPatternId: string | null;
  onSelectPattern: (patternId: string | null) => void;
  searchQuery: string;
  onSearchChange: (val: string) => void;
  typeFilter: string;
  onTypeFilterChange: (val: string) => void;
  tokensRedacted?: boolean;
}

function statusPillInfo(status: PatternItem["release_status"]): {
  label: string;
  tone: "ok" | "medium" | "neutral";
  tooltip: string;
} {
  if (status === "released") {
    return {
      label: "Released",
      tone: "ok",
      tooltip: "Released: reported by 2 or more banks (k >= 2), so a hint is returned.",
    };
  }
  if (status === "expired") {
    return {
      label: "Expired",
      tone: "neutral",
      tooltip: "Expired: this hint is older than its time limit.",
    };
  }
  return {
    label: "Held",
    tone: "medium",
    tooltip: "Held: only one bank has reported this, so no hint is sent.",
  };
}

export function PatternListPane({
  patterns,
  selectedPatternId,
  onSelectPattern,
  searchQuery,
  onSearchChange,
  typeFilter,
  onTypeFilterChange,
  tokensRedacted = false,
}: PatternListPaneProps) {
  const uniqueTypes = Array.from(new Set(patterns.map((p) => p.type))).sort();
  const typeOptions = [
    { value: "", label: "All pattern types" },
    ...uniqueTypes.map((t) => ({ value: t, label: getPatternDefinition(t).label })),
  ];

  const qNorm = searchQuery.trim().toLowerCase();
  const filtered = patterns.filter((p) => {
    if (typeFilter && p.type !== typeFilter) return false;
    if (!qNorm) return true;
    const def = getPatternDefinition(p.type);
    const inTokens = !tokensRedacted && (p.tokens ?? []).some((tok) => tok.toLowerCase().includes(qNorm));
    return (
      p.id.toLowerCase().includes(qNorm) ||
      p.type.toLowerCase().includes(qNorm) ||
      def.label.toLowerCase().includes(qNorm) ||
      inTokens
    );
  });

  return (
    <aside
      aria-label="Detected patterns"
      className="w-full min-[1024px]:w-[280px] shrink-0 rounded-panel border border-line bg-surface flex flex-col max-h-[680px]"
    >
      <div className="border-b border-line p-3 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <h2 className="type-section text-ink">Patterns</h2>
          <span className="type-meta tabular-nums text-ink-muted">
            {formatCount(filtered.length)} of {formatCount(patterns.length)}
          </span>
        </div>

        <Input
          label="Search patterns"
          placeholder="ID, typology, or token (/)"
          value={searchQuery}
          onChange={(e) => onSearchChange(e.target.value)}
          leadingIcon={<Search className="h-3.5 w-3.5" strokeWidth={1.5} />}
          data-page-search="true"
        />

        <Select
          label="Typology"
          value={typeFilter}
          onChange={(e) => onTypeFilterChange(e.target.value)}
          options={typeOptions}
        />

        {selectedPatternId !== null ? (
          <button
            type="button"
            onClick={() => onSelectPattern(null)}
            className="type-meta font-medium text-accent hover:underline"
          >
            Show all scoped tokens
          </button>
        ) : null}
      </div>

      <div className="flex-1 overflow-y-auto divide-y divide-line">
        {patterns.length === 0 ? (
          <div className="p-3">
            <EmptyState
              title="No patterns yet"
              description="No patterns yet. They appear after banks report token links."
            />
          </div>
        ) : filtered.length === 0 ? (
          <div className="p-3">
            <EmptyState
              title="No matching patterns"
              description="No patterns match the current search or typology filter."
              actionLabel="Clear filters"
              onAction={() => {
                onSearchChange("");
                onTypeFilterChange("");
              }}
            />
          </div>
        ) : (
          filtered.map((pat) => {
            const active = selectedPatternId === pat.id;
            const def = getPatternDefinition(pat.type);
            const pill = statusPillInfo(pat.release_status);
            return (
              <button
                key={pat.id}
                type="button"
                aria-pressed={active}
                onClick={() => onSelectPattern(pat.id)}
                className={[
                  "w-full text-left px-3 py-2.5 transition-colors duration-fast space-y-1.5",
                  active
                    ? "bg-accent-soft border-l-2 border-l-accent"
                    : "hover:bg-surface-sunken",
                ].join(" ")}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 min-w-0">
                    <PatternGlyph patternType={pat.type} />
                    <span className="type-table font-medium text-ink truncate">{def.label}</span>
                  </span>
                  <Tooltip content={pill.tooltip}>
                    <span>
                      <Pill tone={pill.tone}>{pill.label}</Pill>
                    </span>
                  </Tooltip>
                </div>

                <div className="flex items-center justify-between gap-2 type-meta tabular-nums text-ink-muted">
                  <span className="font-mono-token truncate">{pat.id}</span>
                  <span>
                    Ring{" "}
                    <strong className="font-medium text-ink">
                      {pat.ring_score === null || pat.ring_score === undefined
                        ? "Not available"
                        : formatScore(pat.ring_score, 1)}
                    </strong>
                  </span>
                </div>

                <div className="flex items-center justify-between gap-2 type-meta tabular-nums text-ink-muted">
                  <span>{formatCount(pat.component_size)} tokens</span>
                  <span>
                    {pat.bank_count === null || pat.bank_count === undefined
                      ? "Banks: Not available"
                      : `${formatCount(pat.bank_count)} ${pat.bank_count === 1 ? "bank" : "banks"}`}
                  </span>
                </div>
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
}
