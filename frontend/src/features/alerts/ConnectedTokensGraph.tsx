import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import cytoscape from "cytoscape";
import fcose from "cytoscape-fcose";
import { Maximize2 } from "lucide-react";
import { Button, SegmentedControl, Table, type TableColumn } from "@/components/ui";
import type { AlertDetail } from "@/lib/api/hooks";
import { formatBucketLabel, formatCount, truncateToken } from "@/lib/format";

let fcoseRegistered = false;
function ensureFcose() {
  if (!fcoseRegistered) {
    cytoscape.use(fcose);
    fcoseRegistered = true;
  }
}

function cssVar(name: string, fallback: string): string {
  const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return val || fallback;
}

type EdgeRow = AlertDetail["neighbourhood"]["edges"][number];

export function ConnectedTokensGraph({ detail }: { detail: AlertDetail }) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  const [mode, setMode] = useState<"graph" | "table">("graph");
  const [hoveredText, setHoveredText] = useState<string>(
    "Select or hover an edge to inspect amount and time buckets.",
  );

  const { neighbourhood, summary } = detail;

  useEffect(() => {
    if (mode !== "graph" || !containerRef.current) return;
    ensureFcose();

    const accent = cssVar("--accent", "blue");
    const ink = cssVar("--ink", "black");
    const surface = cssVar("--surface", "white");
    const sunken = cssVar("--surface-sunken", "gray");
    const lineStrong = cssVar("--line-strong", "gray");
    const riskHigh = cssVar("--risk-high", "red");

    const elements = [
      ...neighbourhood.nodes.map((n) => ({
        data: {
          id: n.token,
          label: truncateToken(n.token, 5, 4),
          isSubject: n.token === summary.sender_token || n.token === summary.receiver_token,
          isHigh: n.risk_band === "high",
        },
      })),
      ...neighbourhood.edges.map((e, idx) => ({
        data: {
          id: `e-${idx}`,
          source: e.source,
          target: e.target,
          amountBucket: e.amount_bucket,
          timeBucket: e.time_bucket,
          count: e.count,
        },
      })),
    ];

    try {
      const cy = cytoscape({
        container: containerRef.current,
        elements,
        minZoom: 0.35,
        maxZoom: 1.35,
        style: [
          {
            selector: "node",
            style: {
              label: "data(label)",
              "font-size": "11px",
              "font-family": '"IBM Plex Mono", monospace',
              color: ink,
              "background-color": sunken,
              "border-color": lineStrong,
              "border-width": 1.5,
              width: 28,
              height: 28,
              "text-valign": "bottom",
              "text-margin-y": 4,
            },
          },
          {
            selector: "node[?isHigh]",
            style: {
              "background-color": riskHigh,
              color: ink,
            },
          },
          {
            selector: "node[?isSubject]",
            style: {
              "border-color": accent,
              "border-width": 3,
              "background-color": surface,
            },
          },
          {
            selector: "edge",
            style: {
              width: 1.75,
              "line-color": lineStrong,
              "target-arrow-color": lineStrong,
              "target-arrow-shape": "triangle",
              "curve-style": "bezier",
            },
          },
        ],
        layout: {
          name: "fcose",
          animate: false,
          padding: 24,
        } as cytoscape.LayoutOptions,
      });

      cy.on("mouseover tap", "edge", (evt) => {
        const d = evt.target.data() as {
          source: string;
          target: string;
          amountBucket: string;
          timeBucket: string;
          count: number;
        };
        setHoveredText(
          `${truncateToken(d.source)} -> ${truncateToken(d.target)} · ${d.amountBucket} · ${d.timeBucket} (${d.count}x)`,
        );
      });

      cy.on("mouseover tap", "node", (evt) => {
        const d = evt.target.data() as { id: string };
        setHoveredText(`Token: ${d.id}`);
      });

      cyRef.current = cy;
      return () => {
        cy.destroy();
        cyRef.current = null;
      };
    } catch {
      return undefined;
    }
  }, [mode, neighbourhood.edges, neighbourhood.nodes, summary.receiver_token, summary.sender_token]);

  const edgeCols: readonly TableColumn<EdgeRow>[] = [
    { id: "src", header: "Source", render: (e) => <span className="font-mono-token">{truncateToken(e.source)}</span> },
    { id: "dst", header: "Target", render: (e) => <span className="font-mono-token">{truncateToken(e.target)}</span> },
    { id: "amt", header: "Amount bucket", render: (e) => formatBucketLabel(e.amount_bucket) },
    { id: "time", header: "Time bucket", render: (e) => formatBucketLabel(e.time_bucket) },
    { id: "cnt", header: "Count", numeric: true, render: (e) => formatCount(e.count) },
  ];

  return (
    <section aria-label="Connected tokens" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="type-section text-ink">Connected tokens</h2>
          <p className="type-meta text-ink-muted">
            Permitted 1–2 hop neighbourhood around the sender and receiver tokens.
          </p>
        </div>
        <div className="flex items-center gap-2 no-print">
          {mode === "graph" ? (
            <Button
              variant="secondary"
              size="sm"
              icon={<Maximize2 className="h-3.5 w-3.5" strokeWidth={1.5} />}
              onClick={() => cyRef.current?.fit(undefined, 24)}
            >
              Fit
            </Button>
          ) : null}
          <SegmentedControl
            label="Connected tokens view"
            value={mode}
            onChange={setMode}
            options={[
              { value: "graph", label: "Graph" },
              { value: "table", label: "View as table" },
            ]}
          />
          <Link
            to={`/network?token=${encodeURIComponent(summary.sender_token)}`}
            className="type-table font-medium text-accent hover:underline ml-1"
          >
            Open in network
          </Link>
        </div>
      </div>

      {mode === "graph" ? (
        <div className="rounded-panel border border-line bg-surface overflow-hidden">
          <div
            ref={containerRef}
            role="region"
            aria-label="Alert token neighbourhood graph"
            className="h-[260px] w-full"
          />
          <div className="border-t border-line bg-surface-sunken px-3 py-1.5 type-meta font-mono-token text-ink-muted break-words">
            {hoveredText}
          </div>
        </div>
      ) : (
        <Table
          ariaLabel="Connected token edges"
          rows={neighbourhood.edges}
          getRowId={(e) => `${e.source}-${e.target}-${e.time_bucket}`}
          columns={edgeCols}
        />
      )}
    </section>
  );
}
