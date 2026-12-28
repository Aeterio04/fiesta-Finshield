import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";
import { formatCount } from "@/lib/format";

export interface DataMovesStage {
  id: string;
  title: string;
  speed: string;
  stats: readonly string[];
  linkLabel: string;
  to: string;
}

export interface DataMovesStripProps {
  scoredEvents: number | null | undefined;
  sharedEdges: number | null | undefined;
  sharedFlags: number | null | undefined;
  rejectedCount: number | null | undefined;
  hintsReturned: number | null | undefined;
  completedCycles: number | null | undefined;
  activeModelVersion: string | null | undefined;
  canViewNetwork: boolean;
}

export function DataMovesStrip({
  scoredEvents,
  sharedEdges,
  sharedFlags,
  rejectedCount,
  hintsReturned,
  completedCycles,
  activeModelVersion,
  canViewNetwork,
}: DataMovesStripProps) {
  const stage2Parts: string[] = [];
  if (sharedEdges !== null && sharedEdges !== undefined) {
    stage2Parts.push(`${formatCount(sharedEdges)} edges`);
  }
  if (sharedFlags !== null && sharedFlags !== undefined) {
    stage2Parts.push(`${formatCount(sharedFlags)} flags`);
  }
  if (rejectedCount !== null && rejectedCount !== undefined) {
    stage2Parts.push(`${formatCount(rejectedCount)} blocked`);
  }
  if (hintsReturned !== null && hintsReturned !== undefined) {
    stage2Parts.push(`${formatCount(hintsReturned)} hints returned`);
  }

  const stages: DataMovesStage[] = [
    {
      id: "inside",
      title: "Inside each bank",
      speed: "Instant",
      stats: [`${formatCount(scoredEvents)} scored payments`],
      linkLabel: "View alerts",
      to: "/alerts",
    },
    {
      id: "across",
      title: "Across banks",
      speed: "Seconds to minutes",
      stats: stage2Parts.length > 0 ? [stage2Parts.join(" · ")] : ["Not available"],
      linkLabel: canViewNetwork ? "Open network" : "View security",
      to: canViewNetwork ? "/network" : "/privacy",
    },
    {
      id: "learning",
      title: "Learning",
      speed: "Every 2 simulated days",
      stats: [
        completedCycles !== null && completedCycles !== undefined
          ? `${formatCount(completedCycles)} cycles · ${activeModelVersion ?? "No active model"}`
          : `Model ${activeModelVersion ?? "Not available"}`,
      ],
      linkLabel: "Inspect models",
      to: "/models",
    },
  ];

  return (
    <section
      aria-label="How data moves"
      className="rounded-panel border border-line bg-surface overflow-hidden"
    >
      <div className="border-b border-line bg-surface-sunken px-4 py-2 flex items-center justify-between">
        <h2 className="type-table font-semibold text-ink">How data moves</h2>
        <span className="type-meta text-ink-muted">Three-speed architecture</span>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-3 divide-y md:divide-y-0 md:divide-x divide-line">
        {stages.map((st, idx) => (
          <div key={st.id} className="relative flex flex-col justify-between gap-1.5 p-3">
            <div className="space-y-1">
              <div className="flex items-center justify-between gap-2">
                <span className="type-table font-semibold text-ink">{st.title}</span>
                <span className="type-meta text-ink-muted">{st.speed}</span>
              </div>
              {st.stats.map((line) => (
                <p key={line} className="type-table tabular-nums text-ink-muted">
                  {line}
                </p>
              ))}
            </div>
            <div className="flex items-center justify-between pt-1">
              <Link
                to={st.to}
                className="inline-flex items-center gap-1 type-table font-medium text-accent hover:underline"
              >
                <span>{st.linkLabel}</span>
                <ArrowRight className="h-3.5 w-3.5" strokeWidth={1.5} />
              </Link>
              {idx < stages.length - 1 ? (
                <span
                  aria-hidden="true"
                  className="hidden md:inline-flex text-ink-faint"
                >
                  <ArrowRight className="h-4 w-4" strokeWidth={1.5} />
                </span>
              ) : null}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
