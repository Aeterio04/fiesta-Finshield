import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { DataBoundary, SectionHeader, SourceBadge } from "@/components/domain";
import { Button, Drawer, EmptyState, Skeleton, TableSkeleton, Tabs } from "@/components/ui";
import {
  type Schema,
  useNetworkEvaluationQuery,
  useNetworkPatternsQuery,
  useNetworkQuery,
} from "@/lib/api/hooks";
import { formatCount, formatScore } from "@/lib/format";
import { getPatternDefinition } from "@/lib/featureLabels";
import { useAppRole } from "@/lib/roleStore";
import { LocalVsConsortiumTab } from "./LocalVsConsortiumTab";
import { NetworkDetailsPane } from "./NetworkDetailsPane";
import { type LayoutKind, NetworkGraphCanvas } from "./NetworkGraphCanvas";
import { PatternListPane } from "./PatternListPane";

type GraphNode = Schema["GraphNode"];
type GraphEdge = Schema["GraphEdge"];
type PatternItem = Schema["Pattern"];

function suggestedLayoutForType(patternType: string | undefined): LayoutKind {
  const norm = (patternType ?? "").toUpperCase().replace(/_/g, "-");
  if (norm === "CHAIN" || norm === "STACK" || norm === "PASS-THROUGH") return "hierarchical";
  if (norm === "FAN-IN" || norm === "FAN-OUT") return "concentric";
  return "fcose";
}

function buildPatternSentence(pat: PatternItem | null): string | undefined {
  if (!pat) return undefined;
  const def = getPatternDefinition(pat.type);
  const score =
    pat.ring_score !== null && pat.ring_score !== undefined
      ? formatScore(pat.ring_score, 1)
      : "Not available";
  const banks =
    pat.bank_count !== null && pat.bank_count !== undefined
      ? `${formatCount(pat.bank_count)} ${pat.bank_count === 1 ? "bank" : "banks"}`
      : "an undisclosed bank count";
  return `${def.label} pattern (${pat.id}) spans ${formatCount(pat.component_size)} tokens across ${banks}, ring score ${score}.`;
}

function ThreePaneSkeleton() {
  return (
    <div className="flex flex-col min-[1024px]:flex-row gap-4" role="status" aria-label="Loading network workspace">
      <div className="w-full min-[1024px]:w-[280px] shrink-0 rounded-panel border border-line bg-surface p-3 space-y-3">
        <Skeleton className="h-5 w-24" />
        <Skeleton className="h-8 w-full" />
        <Skeleton className="h-14 w-full" />
        <Skeleton className="h-14 w-full" />
      </div>
      <div className="flex-1 rounded-panel border border-line bg-surface p-4 space-y-3">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-[400px] w-full" />
      </div>
      <div className="hidden min-[1200px]:block w-[320px] shrink-0 rounded-panel border border-line bg-surface p-4 space-y-3">
        <Skeleton className="h-5 w-28" />
        <Skeleton className="h-24 w-full" />
      </div>
    </div>
  );
}

export default function NetworkPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { role, roleOption } = useAppRole();
  const isBankRole = roleOption.bankId !== null;
  const isEvaluator = role === "evaluator";

  const activeTab = searchParams.get("tab") === "evaluation" ? "evaluation" : "graph";
  const tokenParam = searchParams.get("token") ?? undefined;
  const patternParam = searchParams.get("pattern_id") ?? undefined;

  const [selectedPatternState, setSelectedPatternState] = useState<{ role: string; id: string | null } | null>(
    patternParam ? { role, id: patternParam } : null,
  );
  const [hasUserSelectedState, setHasUserSelectedState] = useState<{ role: string; value: boolean }>({
    role,
    value: Boolean(patternParam || tokenParam),
  });
  const [searchQuery, setSearchQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [depthState, setDepthState] = useState<{ role: string; value: 1 | 2 }>({ role, value: 1 });
  const [focusTokenState, setFocusTokenState] = useState<{ role: string; value: string | undefined }>({
    role,
    value: tokenParam,
  });
  const [layoutKind, setLayoutKind] = useState<LayoutKind>("fcose");
  const [selectedNodeState, setSelectedNodeState] = useState<{ role: string; node: GraphNode | null }>({
    role,
    node: null,
  });
  const [selectedEdgeState, setSelectedEdgeState] = useState<{ role: string; edge: GraphEdge | null }>({
    role,
    edge: null,
  });

  const selectedPatternId = selectedPatternState?.role === role ? selectedPatternState.id : (patternParam ?? null);
  const hasUserSelected = hasUserSelectedState.role === role ? hasUserSelectedState.value : Boolean(patternParam || tokenParam);
  const depth: 1 | 2 = depthState.role === role ? depthState.value : 1;
  const focusToken = focusTokenState.role === role ? focusTokenState.value : tokenParam;
  const selectedNode = selectedNodeState.role === role ? selectedNodeState.node : null;
  const selectedEdge = selectedEdgeState.role === role ? selectedEdgeState.edge : null;

  const setSelectedPatternId = (id: string | null) => setSelectedPatternState({ role, id });
  const setHasUserSelected = (value: boolean) => setHasUserSelectedState({ role, value });
  const setDepth = (updater: 1 | 2 | ((prev: 1 | 2) => 1 | 2)) => {
    const next = typeof updater === "function" ? updater(depth) : updater;
    setDepthState({ role, value: next });
  };
  const setFocusToken = (value: string | undefined) => setFocusTokenState({ role, value });
  const setSelectedNode = (node: GraphNode | null) => setSelectedNodeState({ role, node });
  const setSelectedEdge = (edge: GraphEdge | null) => setSelectedEdgeState({ role, edge });

  const [detailsOpen, setDetailsOpen] = useState(false);
  const [isNarrowViewport, setIsNarrowViewport] = useState<boolean>(() =>
    typeof window !== "undefined" ? window.innerWidth < 1200 : false,
  );

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return undefined;
    }
    const mq = window.matchMedia("(max-width: 1199px)");
    const sync = () => {
      setIsNarrowViewport(mq.matches);
      if (!mq.matches) setDetailsOpen(false);
    };
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  const patternsQuery = useNetworkPatternsQuery();
  const patternsData = patternsQuery.data?.data;

  // Pick highest ring-score pattern automatically once loaded unless user picked explicitly or passed ?token=
  const sortedPatterns = useMemo(() => {
    const list = patternsData?.items ?? [];
    return [...list].sort((a, b) => (b.ring_score ?? -1) - (a.ring_score ?? -1));
  }, [patternsData?.items]);

  const effectivePatternId = useMemo(() => {
    if (focusToken && !selectedPatternId) return null;
    if (hasUserSelected) return selectedPatternId;
    return sortedPatterns[0]?.id ?? null;
  }, [focusToken, hasUserSelected, selectedPatternId, sortedPatterns]);

  const selectedPattern = useMemo(
    () => sortedPatterns.find((p) => p.id === effectivePatternId) ?? null,
    [effectivePatternId, sortedPatterns],
  );

  const networkQuery = useNetworkQuery(
    {
      pattern_id: effectivePatternId ?? undefined,
      token: focusToken,
      depth,
      limit: 300,
    },
    !isEvaluator,
  );
  const evaluationQuery = useNetworkEvaluationQuery();

  const graphData = networkQuery.data?.data;
  const pageMeta =
    activeTab === "evaluation"
      ? evaluationQuery.data?.meta
      : (networkQuery.data?.meta ?? patternsQuery.data?.meta);

  const handleSelectPattern = (patId: string | null) => {
    setHasUserSelected(true);
    setSelectedPatternId(patId);
    setFocusToken(undefined);
    setDepth(1);
    setSelectedNode(null);
    setSelectedEdge(null);
    if (patId) {
      const nextPat = sortedPatterns.find((p) => p.id === patId);
      setLayoutKind(suggestedLayoutForType(nextPat?.type));
    } else {
      setLayoutKind("fcose");
    }
  };

  const handleFocusToken = (tok: string) => {
    setHasUserSelected(true);
    setSelectedPatternId(null);
    setFocusToken(tok);
    setDepth(1);
    setSelectedEdge(null);
  };

  const handleSelectTab = (tabId: string) => {
    const next = new URLSearchParams(searchParams);
    next.set("tab", tabId);
    setSearchParams(next, { replace: true });
  };

  const selectedEdgeKey = selectedEdge
    ? `${selectedEdge.source}->${selectedEdge.target}:${selectedEdge.time_bucket}:${selectedEdge.amount_bucket}`
    : null;

  const incidentEdges = useMemo(() => {
    if (!selectedNode || !graphData) return [];
    return (graphData.edges ?? []).filter(
      (e) => e.source === selectedNode.token || e.target === selectedNode.token,
    );
  }, [graphData, selectedNode]);

  const matchingPatternsForNode = useMemo(() => {
    if (!selectedNode) return [];
    return sortedPatterns.filter((p) => (p.tokens ?? []).includes(selectedNode.token));
  }, [selectedNode, sortedPatterns]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
            Network
          </h1>
          <p className="type-body text-ink-muted">
            Connections between tokens that banks have reported. Tokens are pseudonymous.
          </p>
        </div>
        {pageMeta ? <SourceBadge source={pageMeta.source} meta={pageMeta} /> : null}
      </div>

      {isBankRole ? (
        <div className="rounded-control border border-line bg-surface-sunken px-3 py-2 type-table text-ink">
          You see your bank&apos;s tokens and released hints. Other banks&apos; links are not shown.
        </div>
      ) : null}

      <Tabs
        ariaLabel="Network views"
        value={activeTab}
        onChange={handleSelectTab}
        items={[
          { id: "graph", label: "Graph", count: patternsData?.total },
          { id: "evaluation", label: "Local vs consortium" },
        ]}
      />

      {activeTab === "graph" ? (
        <DataBoundary
          isLoading={patternsQuery.isLoading}
          error={patternsQuery.error}
          data={patternsData}
          meta={patternsQuery.data?.meta}
          onRetry={() => {
            void patternsQuery.refetch();
            if (!isEvaluator) void networkQuery.refetch();
          }}
          loadingFallback={<ThreePaneSkeleton />}
        >
          {(pData) => (
            <div className="flex flex-col min-[1024px]:flex-row gap-4 items-stretch">
              <PatternListPane
                patterns={sortedPatterns}
                selectedPatternId={effectivePatternId}
                onSelectPattern={handleSelectPattern}
                searchQuery={searchQuery}
                onSearchChange={setSearchQuery}
                typeFilter={typeFilter}
                onTypeFilterChange={setTypeFilter}
                tokensRedacted={pData.tokens_redacted}
              />

              {isEvaluator ? (
                <section
                  aria-label="Evaluator aggregate scope"
                  className="flex-1 min-w-0 rounded-panel border border-line bg-surface p-6 flex items-center justify-center"
                >
                  <EmptyState
                    title="Aggregate pattern results only"
                    description="Evaluator role views pattern summaries and Local vs consortium evaluation results without individual token graphs. Switch to Consortium Operator or a Bank Investigator role to inspect the token graph."
                    actionLabel="Open Local vs consortium"
                    onAction={() => handleSelectTab("evaluation")}
                  />
                </section>
              ) : (
                <DataBoundary
                  isLoading={networkQuery.isLoading}
                  error={networkQuery.error}
                  data={graphData}
                  meta={networkQuery.data?.meta}
                  onRetry={() => void networkQuery.refetch()}
                >
                  {(gData) => (
                    <NetworkGraphCanvas
                      nodes={gData.nodes ?? []}
                      edges={gData.edges ?? []}
                      shownNodes={gData.shown_nodes ?? 0}
                      totalNodes={gData.total_nodes ?? 0}
                      cacheKey={effectivePatternId ?? focusToken ?? `all-${role}`}
                      layoutKind={layoutKind}
                      onLayoutChange={setLayoutKind}
                      depth={depth}
                      onExpandNeighbours={() => setDepth((d) => (d === 1 ? 2 : 1))}
                      selectedNodeToken={selectedNode?.token ?? null}
                      selectedEdgeKey={selectedEdgeKey}
                      onSelectNode={(n) => {
                        setSelectedNode(n);
                        if (isNarrowViewport && n) setDetailsOpen(true);
                      }}
                      onSelectEdge={(e) => {
                        setSelectedEdge(e);
                        if (isNarrowViewport && e) setDetailsOpen(true);
                      }}
                      onOpenDetailsDrawer={() => setDetailsOpen(true)}
                      patternSummarySentence={buildPatternSentence(selectedPattern)}
                    />
                  )}
                </DataBoundary>
              )}

              {/* Desktop inline right details pane (>= 1200px) */}
              <aside
                aria-label="Network selection details"
                className="hidden min-[1200px]:block w-[320px] shrink-0 rounded-panel border border-line bg-surface p-4"
              >
                <NetworkDetailsPane
                  selectedNode={selectedNode}
                  selectedEdge={selectedEdge}
                  selectedPattern={selectedPattern}
                  incidentEdges={incidentEdges}
                  matchingPatterns={matchingPatternsForNode}
                  tokensRedacted={pData.tokens_redacted}
                  isBankRole={isBankRole}
                  onFocusToken={isEvaluator ? undefined : handleFocusToken}
                  onSelectPattern={handleSelectPattern}
                />
              </aside>

              {/* Drawer details pane below 1200px only */}
              {isNarrowViewport ? (
                <Drawer
                  open={detailsOpen}
                  onOpenChange={setDetailsOpen}
                  title="Network details"
                >
                  <NetworkDetailsPane
                    selectedNode={selectedNode}
                    selectedEdge={selectedEdge}
                    selectedPattern={selectedPattern}
                    incidentEdges={incidentEdges}
                    matchingPatterns={matchingPatternsForNode}
                    tokensRedacted={pData.tokens_redacted}
                    isBankRole={isBankRole}
                    onFocusToken={
                      isEvaluator
                        ? undefined
                        : (tok) => {
                            handleFocusToken(tok);
                            setDetailsOpen(false);
                          }
                    }
                    onSelectPattern={(pid) => {
                      handleSelectPattern(pid);
                      setDetailsOpen(false);
                    }}
                  />
                </Drawer>
              ) : null}
            </div>
          )}
        </DataBoundary>
      ) : (
        <section className="rounded-panel border border-line bg-surface p-4 space-y-4">
          <SectionHeader
            title="Local-only vs consortium Channel B (E6)"
            description="Evaluation of pattern recovery when each bank inspects sender-side edges alone vs the Channel B token graph."
            actions={
              <Button variant="secondary" size="sm" onClick={() => void evaluationQuery.refetch()}>
                Refresh
              </Button>
            }
          />
          <DataBoundary
            isLoading={evaluationQuery.isLoading}
            error={evaluationQuery.error}
            data={evaluationQuery.data?.data}
            meta={evaluationQuery.data?.meta}
            onRetry={() => void evaluationQuery.refetch()}
            loadingFallback={<TableSkeleton rows={6} columns={7} />}
          >
            {(evalData) => <LocalVsConsortiumTab evaluation={evalData} />}
          </DataBoundary>
        </section>
      )}
    </div>
  );
}
