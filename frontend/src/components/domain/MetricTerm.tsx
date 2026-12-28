import { HelpCircle } from "lucide-react";
import { Tooltip } from "@/components/ui/Tooltip";
import { type GlossaryTermId, METRIC_GLOSSARY } from "@/lib/glossary";

export interface MetricTermProps {
  term: GlossaryTermId;
  labelOverride?: string;
}

export function MetricTerm({ term, labelOverride }: MetricTermProps) {
  const entry = METRIC_GLOSSARY[term];
  return (
    <Tooltip content={entry.explanation}>
      <button
        type="button"
        aria-label={`${labelOverride ?? entry.label}: ${entry.explanation}`}
        className="inline-flex items-center gap-1 underline decoration-dotted decoration-line-strong underline-offset-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent rounded-control"
      >
        <span>{labelOverride ?? entry.label}</span>
        <HelpCircle className="h-3 w-3 text-ink-faint shrink-0" strokeWidth={1.5} aria-hidden="true" />
      </button>
    </Tooltip>
  );
}
