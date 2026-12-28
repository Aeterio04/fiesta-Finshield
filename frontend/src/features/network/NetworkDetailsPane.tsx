import { PatternGlyph, RiskBadge, TokenChip } from "@/components/domain";
import { Button, KeyValueList, Pill } from "@/components/ui";
import { formatBucketLabel, formatCount, formatScore } from "@/lib/format";
import { getPatternDefinition } from "@/lib/featureLabels";
import type { Schema } from "@/lib/api/hooks";

export type GraphNode = Schema["GraphNode"];
export type GraphEdge = Schema["GraphEdge"];
export type PatternItem = Schema["Pattern"];

interface NetworkDetailsPaneProps {
  selectedNode: GraphNode | null;
  selectedEdge: GraphEdge | null;
  selectedPattern: PatternItem | null;
  incidentEdges: readonly GraphEdge[];
  matchingPatterns: readonly PatternItem[];
  tokensRedacted: boolean;
  isBankRole: boolean;
  onFocusToken?: (token: string) => void;
  onSelectPattern?: (patternId: string) => void;
}

function statusExplanation(status: PatternItem["release_status"]): string {
  if (status === "released") return "Released: reported by 2 or more banks (k >= 2), so a hint is returned.";
  if (status === "expired") return "Expired: this hint is older than its time limit.";
  return "Held: only one bank has reported this, so no hint is sent.";
}

export function NetworkDetailsPane({
  selectedNode,
  selectedEdge,
  selectedPattern,
  incidentEdges,
  matchingPatterns,
  tokensRedacted,
  isBankRole,
  onFocusToken,
  onSelectPattern,
}: NetworkDetailsPaneProps) {
  if (selectedNode) {
    return (
      <div className="space-y-4">
        <div className="space-y-1">
          <p className="type-meta text-ink-muted">Selected token</p>
          <TokenChip token={selectedNode.token} />
        </div>

        <KeyValueList
          items={[
            { label: "Token type", value: selectedNode.kind === "entity" ? "Entity (square)" : "Account (circle)" },
            { label: "Risk band", value: <RiskBadge risk={selectedNode.risk_band} /> },
            {
              label: "Corroboration",
              value:
                selectedNode.bank_count !== null && selectedNode.bank_count !== undefined
                  ? `${formatCount(selectedNode.bank_count)} ${selectedNode.bank_count === 1 ? "bank" : "banks"}`
                  : isBankRole
                    ? "Not released (held or single bank)"
                    : "Not available",
            },
            { label: "Visible links", value: formatCount(incidentEdges.length) },
          ]}
        />

        {onFocusToken ? (
          <Button variant="secondary" size="sm" onClick={() => onFocusToken(selectedNode.token)}>
            Expand 1-hop neighbourhood
          </Button>
        ) : null}

        {matchingPatterns.length > 0 ? (
          <div className="border-t border-line pt-3 space-y-2">
            <h3 className="type-table font-medium text-ink">Related patterns</h3>
            <ul className="space-y-1.5">
              {matchingPatterns.map((pat) => (
                <li key={pat.id}>
                  <button
                    type="button"
                    onClick={() => onSelectPattern?.(pat.id)}
                    className="w-full flex items-center justify-between gap-2 rounded-control border border-line px-2.5 py-1.5 text-left hover:bg-surface-sunken"
                  >
                    <span className="inline-flex items-center gap-1.5 min-w-0">
                      <PatternGlyph patternType={pat.type} />
                      <span className="type-meta font-medium text-ink truncate">
                        {getPatternDefinition(pat.type).label}
                      </span>
                    </span>
                    <span className="type-meta font-mono-token text-ink-muted">{pat.id}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    );
  }

  if (selectedEdge) {
    return (
      <div className="space-y-4">
        <div className="space-y-1">
          <p className="type-meta text-ink-muted">Selected edge</p>
          <div className="flex flex-wrap items-center gap-1.5">
            <TokenChip token={selectedEdge.source} />
            <span aria-hidden="true" className="text-ink-muted">{"->"}</span>
            <TokenChip token={selectedEdge.target} />
          </div>
        </div>

        <KeyValueList
          items={[
            { label: "Amount bucket", value: formatBucketLabel(selectedEdge.amount_bucket) },
            { label: "Time bucket", value: formatBucketLabel(selectedEdge.time_bucket) },
            { label: "Transfer count", value: formatCount(selectedEdge.count) },
          ]}
        />
      </div>
    );
  }

  if (selectedPattern) {
    const def = getPatternDefinition(selectedPattern.type);
    return (
      <div className="space-y-4">
        <div className="space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5">
              <PatternGlyph patternType={selectedPattern.type} />
              <span className="type-section text-ink">{def.label}</span>
            </span>
            <Pill
              tone={
                selectedPattern.release_status === "released"
                  ? "ok"
                  : selectedPattern.release_status === "expired"
                    ? "neutral"
                    : "medium"
              }
            >
              {selectedPattern.release_status === "released"
                ? "Released"
                : selectedPattern.release_status === "expired"
                  ? "Expired"
                  : "Held"}
            </Pill>
          </div>
          <p className="type-meta font-mono-token text-ink-muted">{selectedPattern.id}</p>
          <p className="type-meta text-ink-muted">{def.definition}</p>
        </div>

        <KeyValueList
          items={[
            {
              label: "Ring score",
              value:
                selectedPattern.ring_score !== null && selectedPattern.ring_score !== undefined
                  ? formatScore(selectedPattern.ring_score, 1)
                  : "Not available",
            },
            { label: "Component size", value: `${formatCount(selectedPattern.component_size)} tokens` },
            {
              label: "Banks reporting",
              value:
                selectedPattern.bank_count !== null && selectedPattern.bank_count !== undefined
                  ? formatCount(selectedPattern.bank_count)
                  : "Not available",
            },
          ]}
        />

        <p className="rounded-control border border-line bg-surface-sunken px-3 py-2 type-meta text-ink-muted">
          {statusExplanation(selectedPattern.release_status)}
        </p>

        <div className="border-t border-line pt-3 space-y-2">
          <h3 className="type-table font-medium text-ink">Permitted tokens</h3>
          {tokensRedacted ? (
            <p className="type-meta text-ink-muted">
              Individual token identifiers are omitted for the Evaluator role.
            </p>
          ) : (selectedPattern.tokens ?? []).length === 0 ? (
            <p className="type-meta text-ink-muted">
              No permitted tokens exported for this pattern in the current scope.
            </p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {(selectedPattern.tokens ?? []).map((tok) => (
                <TokenChip key={tok} token={tok} />
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <h3 className="type-section text-ink">Details</h3>
      <p className="type-meta text-ink-muted">
        Select a pattern on the left, or click any token or edge on the canvas to inspect its details.
      </p>
    </div>
  );
}
