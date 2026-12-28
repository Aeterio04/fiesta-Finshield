import { useEffect, useMemo, useRef, useState } from "react";
import cytoscape from "cytoscape";
import fcose from "cytoscape-fcose";
import { Expand, Maximize2, PanelRightOpen, ZoomIn, ZoomOut } from "lucide-react";
import { Button, EmptyState, SegmentedControl, Select, Table, type TableColumn } from "@/components/ui";
import { formatBucketLabel, formatCount, truncateToken } from "@/lib/format";
import type { Schema } from "@/lib/api/hooks";

cytoscape.use(fcose);

export type GraphNode = Schema["GraphNode"];
export type GraphEdge = Schema["GraphEdge"];
export type LayoutKind = "fcose" | "hierarchical" | "concentric";

interface NetworkGraphCanvasProps {
  nodes: readonly GraphNode[];
  edges: readonly GraphEdge[];
  shownNodes: number;
  totalNodes: number;
  cacheKey: string;
  layoutKind: LayoutKind;
  onLayoutChange: (next: LayoutKind) => void;
  depth: 1 | 2;
  onExpandNeighbours: () => void;
  selectedNodeToken: string | null;
  selectedEdgeKey: string | null;
  onSelectNode: (node: GraphNode | null) => void;
  onSelectEdge: (edge: GraphEdge | null) => void;
  onOpenDetailsDrawer?: () => void;
  patternSummarySentence?: string;
}

function edgeIdFor(edge: GraphEdge): string {
  return `${edge.source}->${edge.target}:${edge.time_bucket}:${edge.amount_bucket}`;
}

function edgeWidthForCount(count: number): number {
  if (count >= 6) return 4.5;
  if (count >= 3) return 3;
  return 1.5;
}

function badgeTextForNode(node: GraphNode): string {
  const parts: string[] = [];
  if (node.risk_band === "high") parts.push("▲");
  if (node.bank_count !== null && node.bank_count !== undefined) {
    parts.push(String(node.bank_count));
  }
  return parts.join(" ");
}

function readCssToken(name: string, fallback: string): string {
  const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return val || fallback;
}

function computeHierarchicalPositions(
  nodes: readonly GraphNode[],
  edges: readonly GraphEdge[],
): Record<string, { x: number; y: number }> {
  const inDegree = new Map<string, number>();
  const adj = new Map<string, string[]>();
  for (const n of nodes) {
    inDegree.set(n.token, 0);
    adj.set(n.token, []);
  }
  for (const e of edges) {
    if (inDegree.has(e.target) && adj.has(e.source)) {
      inDegree.set(e.target, (inDegree.get(e.target) ?? 0) + 1);
      adj.get(e.source)?.push(e.target);
    }
  }
  const rank = new Map<string, number>();
  const queue: string[] = [];
  for (const n of nodes) {
    if ((inDegree.get(n.token) ?? 0) === 0) {
      rank.set(n.token, 0);
      queue.push(n.token);
    }
  }
  if (queue.length === 0 && nodes.length > 0) {
    rank.set(nodes[0]!.token, 0);
    queue.push(nodes[0]!.token);
  }
  const visited = new Set<string>(queue);
  let head = 0;
  while (head < queue.length) {
    const cur = queue[head++]!;
    const curRank = rank.get(cur) ?? 0;
    for (const nxt of adj.get(cur) ?? []) {
      const nextRank = curRank + 1;
      if (!visited.has(nxt)) {
        visited.add(nxt);
        rank.set(nxt, nextRank);
        queue.push(nxt);
      }
    }
  }
  for (const n of nodes) {
    if (!rank.has(n.token)) rank.set(n.token, 0);
  }
  const byCol = new Map<number, GraphNode[]>();
  for (const n of nodes) {
    const col = rank.get(n.token) ?? 0;
    const list = byCol.get(col) ?? [];
    list.push(n);
    byCol.set(col, list);
  }
  const positions: Record<string, { x: number; y: number }> = {};
  const xStep = 150;
  const yStep = 90;
  for (const [col, colNodes] of byCol.entries()) {
    const offset = ((colNodes.length - 1) * yStep) / 2;
    colNodes.forEach((n, idx) => {
      positions[n.token] = { x: col * xStep, y: idx * yStep - offset };
    });
  }
  return positions;
}

export function NetworkGraphCanvas({
  nodes,
  edges,
  shownNodes,
  totalNodes,
  cacheKey,
  layoutKind,
  onLayoutChange,
  depth,
  onExpandNeighbours,
  selectedNodeToken,
  selectedEdgeKey,
  onSelectNode,
  onSelectEdge,
  onOpenDetailsDrawer,
  patternSummarySentence,
}: NetworkGraphCanvasProps) {
  const [viewMode, setViewMode] = useState<"graph" | "table">("graph");
  const [hoverInfo, setHoverInfo] = useState<string>(
    "Hover a node or edge to inspect token type, risk border, and bucket details.",
  );
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  const positionCacheRef = useRef<Map<string, Record<string, { x: number; y: number }>>>(new Map());

  const nodeMap = useMemo(() => new Map(nodes.map((n) => [n.token, n])), [nodes]);
  const edgeMap = useMemo(() => new Map(edges.map((e) => [edgeIdFor(e), e])), [edges]);

  const sortedNeighbours = useMemo(() => {
    const map = new Map<string, string[]>();
    for (const n of nodes) map.set(n.token, []);
    for (const e of edges) {
      map.get(e.source)?.push(e.target);
      map.get(e.target)?.push(e.source);
    }
    for (const [k, vals] of map.entries()) {
      map.set(
        k,
        Array.from(new Set(vals)).sort((a, b) => a.localeCompare(b)),
      );
    }
    return map;
  }, [edges, nodes]);

  useEffect(() => {
    if (viewMode !== "graph" || !containerRef.current || nodes.length === 0) {
      return;
    }

    const ink = readCssToken("--ink", "currentColor");
    const surface = readCssToken("--surface", "white");
    const lineStrong = readCssToken("--line-strong", "gray");
    const accent = readCssToken("--accent", "blue");
    const riskHigh = readCssToken("--risk-high", "red");
    const riskMedium = readCssToken("--risk-medium", "orange");

    const fullCacheKey = `${cacheKey}:${layoutKind}`;
    const cachedPositions = positionCacheRef.current.get(fullCacheKey) ?? {};
    const allHavePositions = nodes.every((n) => cachedPositions[n.token] !== undefined);

    const elements: cytoscape.ElementDefinition[] = [
      ...nodes.map((n) => ({
        data: {
          id: n.token,
          kind: n.kind,
          risk_band: n.risk_band,
          bank_count: n.bank_count,
          badgeLabel: badgeTextForNode(n),
          fullLabel: `${badgeTextForNode(n) ? `${badgeTextForNode(n)} ` : ""}${truncateToken(n.token)}`,
        },
        position: cachedPositions[n.token],
      })),
      ...edges.map((e) => ({
        data: {
          id: edgeIdFor(e),
          source: e.source,
          target: e.target,
          width: edgeWidthForCount(e.count),
          amountBucket: e.amount_bucket,
          timeBucket: e.time_bucket,
          count: e.count,
        },
      })),
    ];

    let layoutOptions: cytoscape.LayoutOptions;
    if (allHavePositions) {
      layoutOptions = { name: "preset", fit: true, padding: 36 };
    } else if (layoutKind === "hierarchical") {
      const positions = computeHierarchicalPositions(nodes, edges);
      positionCacheRef.current.set(fullCacheKey, positions);
      layoutOptions = { name: "preset", positions, fit: true, padding: 36 };
    } else if (layoutKind === "concentric") {
      layoutOptions = {
        name: "concentric",
        animate: false,
        fit: true,
        padding: 36,
        concentric: (node) => node.degree(false),
        levelWidth: () => 2,
      } as cytoscape.LayoutOptions;
    } else {
      layoutOptions = {
        name: "fcose",
        animate: false,
        randomize: !Object.keys(cachedPositions).length,
        padding: 36,
        idealEdgeLength: 96,
        nodeRepulsion: 5200,
        // Deterministic initial node seed when supported by fcose runtime
        fixedNodeConstraint: undefined,
      } as cytoscape.LayoutOptions;
    }

    const cy = cytoscape({
      container: containerRef.current,
      elements,
      minZoom: 0.3,
      maxZoom: 2.2,
      style: [
        {
          selector: "node",
          style: {
            shape: "ellipse",
            "background-color": surface,
            "border-color": lineStrong,
            "border-width": 1,
            width: 34,
            height: 34,
            label: "data(badgeLabel)",
            color: ink,
            "font-size": "10px",
            "font-family": '"IBM Plex Mono", monospace',
            "text-valign": "center",
            "text-halign": "center",
            "text-wrap": "wrap",
            "transition-property": "opacity, border-color, border-width",
            "transition-duration": 120,
          },
        },
        {
          selector: 'node[kind = "entity"]',
          style: {
            shape: "round-rectangle",
            width: 36,
            height: 32,
          },
        },
        {
          selector: 'node[risk_band = "medium"]',
          style: {
            "border-color": riskMedium,
            "border-width": 2,
          },
        },
        {
          selector: 'node[risk_band = "high"]',
          style: {
            "border-color": riskHigh,
            "border-width": 3,
            color: riskHigh,
          },
        },
        {
          selector: "node.show-label",
          style: {
            label: "data(fullLabel)",
            "text-valign": "bottom",
            "text-margin-y": 5,
            "font-size": "11px",
            color: ink,
          },
        },
        {
          selector: "edge",
          style: {
            width: "data(width)",
            "line-color": lineStrong,
            "target-arrow-color": lineStrong,
            "target-arrow-shape": "triangle",
            "curve-style": "bezier",
            "arrow-scale": 0.9,
          },
        },
        {
          selector: "node.is-selected",
          style: {
            "border-color": accent,
            "border-width": 3.5,
          },
        },
        {
          selector: "edge.is-selected",
          style: {
            "line-color": accent,
            "target-arrow-color": accent,
          },
        },
        {
          selector: ".dimmed",
          style: {
            opacity: 0.25,
          },
        },
      ],
      layout: layoutOptions,
    });

    if (!allHavePositions && layoutKind !== "hierarchical") {
      const nextPos: Record<string, { x: number; y: number }> = { ...cachedPositions };
      cy.nodes().forEach((n) => {
        nextPos[n.id()] = { x: n.position("x"), y: n.position("y") };
      });
      positionCacheRef.current.set(fullCacheKey, nextPos);
    }

    const syncZoomLabels = () => {
      const highZoom = cy.zoom() >= 1.35;
      cy.nodes().forEach((n) => {
        if (highZoom || n.hasClass("is-hovered") || n.hasClass("is-selected")) {
          n.addClass("show-label");
        } else {
          n.removeClass("show-label");
        }
      });
    };

    cy.on("zoom", syncZoomLabels);

    cy.on("mouseover", "node", (evt) => {
      const node = evt.target;
      node.addClass("is-hovered show-label");
      const meta = nodeMap.get(node.id());
      if (meta) {
        const bcText =
          meta.bank_count !== null && meta.bank_count !== undefined
            ? ` · ${meta.bank_count} reporting banks`
            : "";
        setHoverInfo(`${meta.kind} ${meta.token} · ${meta.risk_band} risk${bcText}`);
      }
    });

    cy.on("mouseout", "node", (evt) => {
      evt.target.removeClass("is-hovered");
      syncZoomLabels();
    });

    cy.on("mouseover", "edge", (evt) => {
      const d = evt.target.data() as {
        source: string;
        target: string;
        amountBucket: string;
        timeBucket: string;
        count: number;
      };
      setHoverInfo(
        `${truncateToken(d.source)} -> ${truncateToken(d.target)} · ${formatBucketLabel(d.amountBucket)} · ${formatBucketLabel(d.timeBucket)} (${d.count} tx)`,
      );
    });

    cy.on("tap", "node", (evt) => {
      const meta = nodeMap.get(evt.target.id()) ?? null;
      onSelectEdge(null);
      onSelectNode(meta);
    });

    cy.on("tap", "edge", (evt) => {
      const meta = edgeMap.get(evt.target.id()) ?? null;
      onSelectNode(null);
      onSelectEdge(meta);
    });

    cy.on("tap", (evt) => {
      if (evt.target === cy) {
        onSelectNode(null);
        onSelectEdge(null);
      }
    });

    const ro = new ResizeObserver(() => {
      cy.resize();
    });
    ro.observe(containerRef.current);

    cyRef.current = cy;
    return () => {
      ro.disconnect();
      cy.destroy();
      cyRef.current = null;
    };
  }, [cacheKey, edgeMap, edges, layoutKind, nodeMap, nodes, onSelectEdge, onSelectNode, viewMode]);

  // Reflect React selection & 25% dimming cleanly without recreating Cytoscape
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.elements().removeClass("is-selected dimmed");
    const highZoom = cy.zoom() >= 1.35;

    if (selectedNodeToken) {
      const target = cy.getElementById(selectedNodeToken);
      if (target.length > 0) {
        const neighbourhood = target.closedNeighborhood();
        cy.elements().not(neighbourhood).addClass("dimmed");
        target.addClass("is-selected show-label");
      }
    } else if (selectedEdgeKey) {
      const target = cy.getElementById(selectedEdgeKey);
      if (target.length > 0) {
        const ends = target.connectedNodes();
        const keep = target.union(ends);
        cy.elements().not(keep).addClass("dimmed");
        target.addClass("is-selected");
        ends.addClass("show-label");
      }
    }

    if (!highZoom) {
      cy.nodes().forEach((n) => {
        if (!n.hasClass("is-selected") && !n.hasClass("is-hovered") && !selectedEdgeKey) {
          n.removeClass("show-label");
        }
      });
    }
  }, [selectedEdgeKey, selectedNodeToken]);

  const handleCanvasKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (viewMode !== "graph" || nodes.length === 0) return;
    if (e.key === "Escape") {
      e.preventDefault();
      onSelectNode(null);
      onSelectEdge(null);
      return;
    }
    if (e.key === "ArrowRight" || e.key === "ArrowDown" || e.key === "ArrowLeft" || e.key === "ArrowUp") {
      e.preventDefault();
      const forward = e.key === "ArrowRight" || e.key === "ArrowDown";
      const candidates =
        selectedNodeToken && (sortedNeighbours.get(selectedNodeToken)?.length ?? 0) > 0
          ? sortedNeighbours.get(selectedNodeToken)!
          : nodes.map((n) => n.token);
      if (candidates.length === 0) return;
      if (!selectedNodeToken || candidates === nodes.map((n) => n.token)) {
        const idx = selectedNodeToken ? candidates.indexOf(selectedNodeToken) : -1;
        const nextIdx =
          idx === -1
            ? 0
            : (idx + (forward ? 1 : candidates.length - 1)) % candidates.length;
        const tok = candidates[nextIdx]!;
        onSelectEdge(null);
        onSelectNode(nodeMap.get(tok) ?? null);
        return;
      }
      // Cycle deterministically through neighbours of currently selected node
      const nextTok = forward ? candidates[0]! : candidates[candidates.length - 1]!;
      onSelectEdge(null);
      onSelectNode(nodeMap.get(nextTok) ?? null);
    }
  };

  const edgeCols: readonly TableColumn<GraphEdge>[] = [
    {
      id: "source",
      header: "Source token",
      priority: 1,
      render: (e) => <span className="font-mono-token">{truncateToken(e.source)}</span>,
    },
    {
      id: "target",
      header: "Target token",
      priority: 1,
      render: (e) => <span className="font-mono-token">{truncateToken(e.target)}</span>,
    },
    {
      id: "amount",
      header: "Amount bucket",
      priority: 1,
      render: (e) => formatBucketLabel(e.amount_bucket),
    },
    {
      id: "time",
      header: "Time bucket",
      priority: 2,
      render: (e) => formatBucketLabel(e.time_bucket),
    },
    {
      id: "count",
      header: "Tx count",
      numeric: true,
      priority: 1,
      render: (e) => formatCount(e.count),
    },
  ];

  const isTruncated = totalNodes > shownNodes && shownNodes >= 300;

  return (
    <section
      aria-label="Token graph workspace"
      className="flex-1 min-w-0 rounded-panel border border-line bg-surface flex flex-col overflow-hidden"
    >
      {/* Toolbar */}
      <div className="border-b border-line p-3 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              variant="secondary"
              size="sm"
              icon={<Maximize2 className="h-3.5 w-3.5" strokeWidth={1.5} />}
              onClick={() => cyRef.current?.fit(undefined, 36)}
              disabled={viewMode !== "graph" || nodes.length === 0}
            >
              Fit
            </Button>
            <Button
              variant="secondary"
              size="sm"
              aria-label="Zoom in"
              icon={<ZoomIn className="h-3.5 w-3.5" strokeWidth={1.5} />}
              onClick={() => cyRef.current?.zoom(Math.min(2.2, (cyRef.current?.zoom() ?? 1) * 1.25))}
              disabled={viewMode !== "graph" || nodes.length === 0}
            />
            <Button
              variant="secondary"
              size="sm"
              aria-label="Zoom out"
              icon={<ZoomOut className="h-3.5 w-3.5" strokeWidth={1.5} />}
              onClick={() => cyRef.current?.zoom(Math.max(0.3, (cyRef.current?.zoom() ?? 1) * 0.8))}
              disabled={viewMode !== "graph" || nodes.length === 0}
            />
            <Button
              variant="secondary"
              size="sm"
              icon={<Expand className="h-3.5 w-3.5" strokeWidth={1.5} />}
              onClick={onExpandNeighbours}
              disabled={nodes.length === 0 || depth >= 2}
            >
              {depth >= 2 ? "1-hop expanded" : "Expand neighbours"}
            </Button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Select
              label="Layout"
              aria-label="Graph layout"
              value={layoutKind}
              onChange={(e) => onLayoutChange(e.target.value as LayoutKind)}
              options={[
                { value: "fcose", label: "Force-directed (fcose)" },
                { value: "hierarchical", label: "Hierarchical (left-to-right)" },
                { value: "concentric", label: "Concentric (hub)" },
              ]}
            />
            <SegmentedControl
              label="Network display mode"
              value={viewMode}
              onChange={setViewMode}
              options={[
                { value: "graph", label: "Graph" },
                { value: "table", label: "View as table" },
              ]}
            />
            {onOpenDetailsDrawer ? (
              <Button
                variant="secondary"
                size="sm"
                className="min-[1200px]:hidden"
                icon={<PanelRightOpen className="h-3.5 w-3.5" strokeWidth={1.5} />}
                onClick={onOpenDetailsDrawer}
              >
                Details
              </Button>
            ) : null}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 type-meta text-ink-muted">
          <span>
            {patternSummarySentence ??
              "Select a pattern to inspect its token subgraph."}
          </span>
          <span className="tabular-nums font-medium text-ink">
            {isTruncated
              ? `Showing the 300 most relevant of ${formatCount(totalNodes)} tokens. Select one to expand.`
              : `Showing ${formatCount(shownNodes)} of ${formatCount(totalNodes)} tokens`}
          </span>
        </div>
      </div>

      {/* Main workspace: Graph canvas with bottom-left legend OR table */}
      {nodes.length === 0 ? (
        <div className="p-6">
          <EmptyState
            title="No token graph edges in this view"
            description="Select another pattern or verify whether this bank submitted tokens for the selected component."
          />
        </div>
      ) : viewMode === "graph" ? (
        <div className="relative flex-1 min-h-[440px]">
          <div
            ref={containerRef}
            tabIndex={0}
            role="region"
            aria-label="Interactive token graph canvas. Use arrow keys to step across neighbours and Escape to clear selection."
            onKeyDown={handleCanvasKeyDown}
            className="h-[460px] w-full outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-inset"
          />

          {/* Bottom-left encoding legend */}
          <div
            aria-label="Graph encoding legend"
            className="pointer-events-none absolute bottom-3 left-3 rounded-control border border-line bg-surface/95 px-3 py-2 type-meta text-ink space-y-1 shadow-overlay max-w-[280px]"
          >
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="inline-flex items-center gap-1">
                <span className="inline-block h-3 w-3 rounded-full border border-line-strong bg-surface" />
                Account
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="inline-block h-3 w-3 rounded-control border border-line-strong bg-surface" />
                Entity
              </span>
              <span>{"->"} Tx volume (3 widths)</span>
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="inline-flex items-center gap-1">
                <span className="inline-block h-3 w-3 rounded-full border-2 border-risk-high" />
                High (▲)
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="inline-block h-3 w-3 rounded-full border-2 border-risk-medium" />
                Medium
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="inline-block h-3 w-3 rounded-full border border-line-strong" />
                Low
              </span>
              <span>Number = reporting banks</span>
            </div>
          </div>
        </div>
      ) : (
        <div className="p-3 overflow-x-auto">
          <Table
            ariaLabel="Scoped token graph edges"
            rows={edges}
            getRowId={(e) => edgeIdFor(e)}
            columns={edgeCols}
            onSelectRow={(e) => {
              onSelectNode(null);
              onSelectEdge(e);
            }}
            selectedId={selectedEdgeKey ?? undefined}
          />
        </div>
      )}

      {/* Footer hover status bar */}
      <div className="border-t border-line bg-surface-sunken px-3 py-1.5 type-meta font-mono-token text-ink-muted truncate">
        {hoverInfo}
      </div>
    </section>
  );
}
