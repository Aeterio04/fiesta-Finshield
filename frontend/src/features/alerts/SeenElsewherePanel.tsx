import { PatternGlyph } from "@/components/domain";
import { EmptyState, KeyValueList, Pill } from "@/components/ui";
import type { AlertDetail } from "@/lib/api/hooks";
import { getPatternDefinition } from "@/lib/featureLabels";
import { formatBucketLabel, formatCount } from "@/lib/format";

export function SeenElsewherePanel({ detail }: { detail: AlertDetail }) {
  const { summary, hint } = detail;
  const released = summary.cross_bank === "released" && hint !== null && hint !== undefined;

  return (
    <section aria-label="Seen elsewhere" className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="type-section text-ink">Seen elsewhere</h2>
        {released ? (
          <Pill tone="ok">Also flagged at another bank</Pill>
        ) : (
          <Pill tone={summary.cross_bank === "held" ? "medium" : "neutral"}>
            {summary.cross_bank === "held" ? "Held" : "No release"}
          </Pill>
        )}
      </div>

      {!released ? (
        <EmptyState
          title="No released cross-bank signal"
          description="No released cross-bank signal. This can mean none exists, or fewer than 2 banks have reported it."
        />
      ) : (
        <div className="rounded-panel border border-line bg-surface p-4 space-y-3">
          <KeyValueList
            items={[
              { label: "Corroboration", value: formatBucketLabel(hint.corroboration_band) },
              {
                label: "Component size",
                value:
                  hint.component_size !== null && hint.component_size !== undefined
                    ? `${formatCount(hint.component_size)} tokens`
                    : "Not available",
              },
              ...(hint.component_bank_count !== null && hint.component_bank_count !== undefined
                ? [
                    {
                      label: "Reporting banks",
                      value: `${formatCount(hint.component_bank_count)} banks (identities withheld)`,
                    },
                  ]
                : []),
              { label: "Hint expires", value: formatBucketLabel(hint.expires_bucket) },
            ]}
          />

          {(hint.pattern_types ?? []).length > 0 ? (
            <div className="space-y-2 pt-1">
              <div className="type-meta font-medium text-ink-muted">Detected patterns</div>
              <ul className="space-y-2">
                {(hint.pattern_types ?? []).map((pt) => {
                  const def = getPatternDefinition(pt);
                  return (
                    <li
                      key={pt}
                      className="flex items-start gap-2.5 rounded-control border border-line bg-surface-sunken/50 p-2.5"
                    >
                      <PatternGlyph patternType={def.code} />
                      <div className="min-w-0">
                        <div className="type-table font-medium text-ink">{def.label}</div>
                        <p className="type-meta text-ink-muted">{def.definition}</p>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}
