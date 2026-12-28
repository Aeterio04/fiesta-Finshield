import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertOctagon,
  Check,
  Clock,
  Lock,
  Radio,
  Server,
  ShieldX,
  X,
} from "lucide-react";
import { BankBadge } from "@/components/domain";
import { Pill } from "@/components/ui";
import type { DemoEvent } from "@/lib/api/hooks";
import { formatBytes } from "@/lib/format";
import { getPlainReasonLabel, MESSAGE_TYPE_PLAIN } from "@/lib/securityCodes";
import {
  deriveLaneLinks,
  formatBankLabel,
  type LaneId,
  resolveEventLane,
} from "./liveRunReducer";

interface LiveRunLanesProps {
  events: readonly DemoEvent[];
  runStatus: "idle" | "running" | "completed" | "failed";
  viewerBankId: string | null;
  viewerBankLetter: "A" | "B" | "C" | "D" | null;
  activeCursorSeq: number | null;
}

interface LaneMeta {
  id: LaneId;
  label: string;
  bankLetter: "A" | "B" | "C" | "D" | null;
  isServer: boolean;
}

const LANES: readonly LaneMeta[] = [
  { id: "bank_A", label: "Bank A", bankLetter: "A", isServer: false },
  { id: "bank_B", label: "Bank B", bankLetter: "B", isServer: false },
  { id: "server", label: "Server", bankLetter: null, isServer: true },
  { id: "bank_C", label: "Bank C", bankLetter: "C", isServer: false },
  { id: "bank_D", label: "Bank D", bankLetter: "D", isServer: false },
];

const RULER_H = 26;
const LANE_H = 52;
const LANE_GAP = 6;
const COL_W = 132;
const COL_GAP = 14;
const TRACK_PAD_X = 16;

function laneCenterY(laneId: LaneId): number {
  const idx = LANES.findIndex((l) => l.id === laneId);
  return RULER_H + idx * (LANE_H + LANE_GAP) + LANE_H / 2;
}

function laneTrackTop(laneId: LaneId): number {
  const idx = LANES.findIndex((l) => l.id === laneId);
  return RULER_H + idx * (LANE_H + LANE_GAP);
}

function shortBlockLabel(ev: DemoEvent): string {
  switch (ev.stage) {
    case "local_score":
      return ev.bank ? "Scored" : "Init";
    case "gate1":
      if (ev.status === "blocked") return "Blocked";
      return ev.message_type ? `G1 ${ev.message_type}` : "Sent";
    case "gate2":
      if (ev.status === "blocked") return "G2 Blocked";
      return ev.message_type ? `G2 ${ev.message_type}` : "Verified";
    case "graph":
      return "Token graph";
    case "hint":
      return ev.status === "held" ? "Held (k<2)" : "Hint M6";
    case "fedavg":
      return "FedAvg";
    case "promotion_gate":
      return ev.status === "blocked" ? "Rejected" : "Gates OK";
    case "deploy":
      return ev.status === "failed" ? "Failed" : "Verified";
  }
}

function blockClasses(ev: DemoEvent, isHighlighted: boolean, isDimmed: boolean, isCurrent: boolean): string {
  const base =
    "live-block-enter inline-flex h-7 w-[124px] items-center gap-1.5 rounded-control px-2 text-left type-meta font-medium transition-opacity duration-fast focus-visible:outline-none";

  let tone = "border border-line-strong bg-surface text-ink";
  if (ev.status === "passed") {
    tone = "border border-ok bg-ok-soft text-ok hover:bg-ok-soft";
  } else if (ev.status === "blocked" || ev.status === "failed") {
    tone = "border border-dashed border-risk-high bg-risk-high-soft text-risk-high";
  } else if (ev.status === "held") {
    tone = "border border-dashed border-risk-medium bg-risk-medium-soft text-risk-medium";
  } else if (ev.status === "running") {
    tone = "border border-accent bg-accent-soft text-accent";
  }

  const ring = isCurrent
    ? "ring-2 ring-accent ring-offset-1"
    : isHighlighted
      ? "ring-2 ring-accent/70"
      : "";

  const dim = isDimmed ? "opacity-35" : "opacity-100";
  return `${base} ${tone} ${ring} ${dim}`;
}

function BlockIcon({ status }: { status: DemoEvent["status"] }) {
  if (status === "passed") return <Check className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} />;
  if (status === "blocked") return <ShieldX className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} />;
  if (status === "held") return <Clock className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} />;
  if (status === "failed") return <AlertOctagon className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} />;
  return <Radio className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} />;
}

const STAGE_PLAIN: Record<DemoEvent["stage"], string> = {
  local_score: "Inside bank scoring",
  gate1: "Gate 1 (bank egress)",
  gate2: "Gate 2 (server ingress)",
  graph: "Channel B token graph",
  hint: "Cross-bank hint release",
  fedavg: "Federated round",
  promotion_gate: "Promotion gate check",
  deploy: "Deployment verification",
};

export function LiveRunLanes({
  events,
  runStatus,
  viewerBankId,
  viewerBankLetter,
  activeCursorSeq,
}: LiveRunLanesProps) {
  const [hoveredSeq, setHoveredSeq] = useState<number | null>(null);
  const [selectedEvent, setSelectedEvent] = useState<DemoEvent | null>(null);
  const scrollerRef = useRef<HTMLDivElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);

  const visibleEvents = useMemo(
    () =>
      events.filter(
        (ev) => viewerBankId === null || ev.bank == null || ev.bank === viewerBankId,
      ),
    [events, viewerBankId],
  );

  const links = useMemo(
    () => deriveLaneLinks(visibleEvents, viewerBankId),
    [visibleEvents, viewerBankId],
  );

  const colIndexBySeq = useMemo(() => {
    const map = new Map<number, number>();
    visibleEvents.forEach((ev, idx) => map.set(ev.seq, idx));
    return map;
  }, [visibleEvents]);

  const highlightedSeqs = useMemo(() => {
    if (hoveredSeq === null) return new Set<number>();
    const set = new Set<number>([hoveredSeq]);
    for (const lk of links) {
      if (lk.fromSeq === hoveredSeq) set.add(lk.toSeq);
      if (lk.toSeq === hoveredSeq) set.add(lk.fromSeq);
    }
    return set;
  }, [hoveredSeq, links]);

  // Keep latest event visible horizontally while streaming
  useEffect(() => {
    if (runStatus === "running" && scrollerRef.current) {
      scrollerRef.current.scrollLeft = scrollerRef.current.scrollWidth;
    }
  }, [visibleEvents.length, runStatus]);

  // Close popover on Escape
  useEffect(() => {
    if (!selectedEvent) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setSelectedEvent(null);
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [selectedEvent]);

  const trackHeight = RULER_H + LANES.length * LANE_H + (LANES.length - 1) * LANE_GAP;
  const colCount = Math.max(visibleEvents.length, 4);
  const trackWidth = TRACK_PAD_X * 2 + colCount * COL_W + Math.max(0, colCount - 1) * COL_GAP;
  const nowColX =
    visibleEvents.length > 0
      ? TRACK_PAD_X + (visibleEvents.length - 1) * (COL_W + COL_GAP) + COL_W / 2
      : null;

  const currentFocusSeq =
    activeCursorSeq ?? visibleEvents[visibleEvents.length - 1]?.seq ?? null;

  return (
    <div className="relative min-w-0 rounded-panel border border-line bg-surface">
      <div className="flex overflow-hidden rounded-panel">
        {/* Sticky lane headers */}
        <div
          aria-label="Lane directory"
          className="w-[164px] shrink-0 border-r border-line bg-surface z-10"
        >
          <div
            className="flex items-center px-3 border-b border-line type-meta text-ink-muted"
            style={{ height: RULER_H }}
          >
            Event sequence
          </div>
          <div className="space-y-[6px]">
            {LANES.map((lane) => {
              const isLocked =
                viewerBankId !== null && !lane.isServer && lane.id !== viewerBankId;
              const laneEvents = visibleEvents.filter((e) => resolveEventLane(e) === lane.id);
              const sentCount = laneEvents.filter((e) => e.status === "passed").length;
              const blockedCount = laneEvents.filter((e) => e.status === "blocked" || e.status === "failed").length;

              let laneState = "Idle";
              if (isLocked) laneState = "Locked";
              else if (blockedCount > 0) laneState = "Blocked";
              else if (runStatus === "running" && laneEvents.length > 0) laneState = "Active";
              else if (laneEvents.length > 0) laneState = "Done";

              return (
                <div
                  key={lane.id}
                  className={[
                    "flex flex-col justify-center px-3 border-b border-line last:border-b-0",
                    lane.isServer ? "bg-surface-sunken/70" : "bg-surface",
                  ].join(" ")}
                  style={{ height: LANE_H }}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    {lane.bankLetter ? (
                      <BankBadge bank={lane.bankLetter} showName />
                    ) : (
                      <span className="inline-flex items-center gap-1.5 type-table font-semibold text-ink">
                        <Server className="h-3.5 w-3.5 text-ink-muted" strokeWidth={1.5} />
                        Server
                      </span>
                    )}
                    <span className="type-meta text-ink-muted">{laneState}</span>
                  </div>
                  <div className="type-meta tabular-nums text-ink-faint truncate">
                    {isLocked
                      ? "Private lane"
                      : laneEvents.length === 0
                        ? "0 events"
                        : `${sentCount} passed · ${blockedCount} blocked`}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Scrollable event sequence canvas */}
        <div
          ref={scrollerRef}
          className="relative flex-1 overflow-x-auto bg-canvas/35"
          tabIndex={0}
          aria-label="Live bank lanes event timeline"
        >
          {visibleEvents.length === 0 ? (
            <div className="relative" style={{ height: trackHeight, minWidth: "100%" }}>
              <div
                className="flex items-center px-4 border-b border-line type-meta text-ink-muted"
                style={{ height: RULER_H }}
              >
                Waiting for event stream
              </div>
              <div className="relative" style={{ height: trackHeight - RULER_H }}>
                {LANES.map((lane) => {
                  const isLocked =
                    viewerBankId !== null && !lane.isServer && lane.id !== viewerBankId;
                  const top = laneTrackTop(lane.id) - RULER_H;
                  return (
                    <div
                      key={lane.id}
                      style={{ top, height: LANE_H }}
                      className={[
                        "absolute inset-x-3 flex items-center px-3 rounded-control",
                        isLocked
                          ? "bank-lane-hatched border border-dashed border-line-strong"
                          : lane.isServer
                            ? "border border-line bg-surface-sunken/50"
                            : "border border-dashed border-line-strong bg-surface",
                      ].join(" ")}
                    >
                      {isLocked ? (
                        <span className="inline-flex items-center gap-1.5 type-meta text-ink-muted">
                          <Lock className="h-3.5 w-3.5" strokeWidth={1.5} />
                          Not visible to Bank {viewerBankLetter}
                        </span>
                      ) : lane.isServer ? (
                        <span className="type-meta text-ink-muted">
                          Central server verifies signatures, links token sketches, and aggregates updates.
                        </span>
                      ) : (
                        <span className="type-meta text-ink-muted">
                          Raw records stay inside {lane.label}; outbound messages pass Gate 1.
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          ) : (
            <div className="relative" style={{ width: trackWidth, minWidth: "100%", height: trackHeight }}>
              {/* Top seq ruler */}
              <div
                className="relative border-b border-line bg-surface/80"
                style={{ height: RULER_H }}
              >
                {visibleEvents.map((ev, idx) => {
                  const left = TRACK_PAD_X + idx * (COL_W + COL_GAP);
                  return (
                    <span
                      key={ev.seq}
                      style={{ left, width: COL_W }}
                      className="absolute top-0 bottom-0 flex items-center justify-center type-meta tabular-nums text-ink-faint"
                    >
                      #{ev.seq}
                    </span>
                  );
                })}
              </div>

              {/* Lane institutional boundaries & locked hatch backgrounds */}
              {LANES.map((lane) => {
                const isLocked =
                  viewerBankId !== null && !lane.isServer && lane.id !== viewerBankId;
                return (
                  <div
                    key={lane.id}
                    style={{ top: laneTrackTop(lane.id) + 2, height: LANE_H - 4 }}
                    className={[
                      "absolute left-2 right-2 rounded-control",
                      isLocked
                        ? "bank-lane-hatched border border-dashed border-line-strong flex items-center px-3"
                        : lane.isServer
                          ? "bg-surface-sunken/60 border border-line"
                          : "bg-surface border border-line-strong",
                    ].join(" ")}
                  >
                    {isLocked ? (
                      <span className="inline-flex items-center gap-1.5 type-meta text-ink-muted">
                        <Lock className="h-3.5 w-3.5" strokeWidth={1.5} />
                        Not visible to Bank {viewerBankLetter}
                      </span>
                    ) : null}
                  </div>
                );
              })}

              {/* Vertical "now" line at the latest visible event */}
              {nowColX !== null ? (
                <div
                  aria-hidden="true"
                  style={{ left: nowColX, top: RULER_H, bottom: 2 }}
                  className="pointer-events-none absolute w-px border-l border-accent/60"
                >
                  <span className="absolute -top-5 -translate-x-1/2 rounded-full bg-accent px-1.5 py-0.5 text-[10px] leading-none font-medium text-surface">
                    Now
                  </span>
                </div>
              ) : null}

              {/* SVG causal links & boundary gate markers */}
              <svg
                width={trackWidth}
                height={trackHeight}
                aria-hidden="true"
                className="pointer-events-none absolute inset-0"
              >
                {links.map((lk) => {
                  const fromIdx = colIndexBySeq.get(lk.fromSeq);
                  const toIdx = colIndexBySeq.get(lk.toSeq);
                  if (fromIdx === undefined || toIdx === undefined) return null;

                  const x1 = TRACK_PAD_X + fromIdx * (COL_W + COL_GAP) + COL_W / 2;
                  const y1 = laneCenterY(lk.fromLane);
                  const x2 = TRACK_PAD_X + toIdx * (COL_W + COL_GAP) + COL_W / 2;
                  const y2 = laneCenterY(lk.toLane);

                  const dx = Math.max(24, (x2 - x1) * 0.45);
                  const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
                  const isLinkActive =
                    hoveredSeq !== null &&
                    (lk.fromSeq === hoveredSeq || lk.toSeq === hoveredSeq);
                  const isLinkDimmed = hoveredSeq !== null && !isLinkActive;

                  const stroke =
                    lk.tone === "held"
                      ? "var(--risk-medium)"
                      : lk.tone === "accent"
                        ? "var(--accent)"
                        : "var(--ok)";

                  const midX = (x1 + x2) / 2;
                  const midY = (y1 + y2) / 2;

                  return (
                    <g key={lk.id} opacity={isLinkDimmed ? 0.2 : isLinkActive ? 1 : 0.72}>
                      <path
                        d={d}
                        fill="none"
                        stroke={stroke}
                        strokeWidth={isLinkActive ? 2.25 : 1.5}
                        strokeDasharray={lk.tone === "held" ? "4 3" : undefined}
                        className="live-link-draw"
                      />
                      {lk.gateMarker ? (
                        <g transform={`translate(${midX}, ${midY})`}>
                          <rect
                            x={-12}
                            y={-8}
                            width={24}
                            height={16}
                            rx={4}
                            fill="var(--surface)"
                            stroke={stroke}
                            strokeWidth={1}
                          />
                          <text
                            x={0}
                            y={3.5}
                            textAnchor="middle"
                            fontSize={9}
                            fontWeight={600}
                            fill={stroke}
                          >
                            {lk.gateMarker}
                          </text>
                        </g>
                      ) : null}
                    </g>
                  );
                })}
              </svg>

              {/* Event blocks (keyboard focusable in sequence order) */}
              {visibleEvents.map((ev, idx) => {
                const laneId = resolveEventLane(ev);
                const left = TRACK_PAD_X + idx * (COL_W + COL_GAP) + (COL_W - 124) / 2;
                const top = laneCenterY(laneId) - 14;
                const isHighlighted = highlightedSeqs.has(ev.seq);
                const isDimmed = hoveredSeq !== null && !isHighlighted;
                const isCurrent = currentFocusSeq === ev.seq;
                const bankDisplay = formatBankLabel(ev.bank) ?? "Server";
                const labelText = shortBlockLabel(ev);

                return (
                  <button
                    key={ev.seq}
                    type="button"
                    style={{ left, top }}
                    className={`absolute ${blockClasses(ev, isHighlighted, isDimmed, isCurrent)}`}
                    aria-label={`${labelText} — Event ${ev.seq}: ${bankDisplay}, ${STAGE_PLAIN[ev.stage]}, ${ev.title}, outcome ${ev.status}`}
                    aria-expanded={selectedEvent?.seq === ev.seq}
                    onMouseEnter={() => setHoveredSeq(ev.seq)}
                    onMouseLeave={() => setHoveredSeq(null)}
                    onFocus={() => setHoveredSeq(ev.seq)}
                    onBlur={() => setHoveredSeq(null)}
                    onClick={() =>
                      setSelectedEvent((prev) => (prev?.seq === ev.seq ? null : ev))
                    }
                  >
                    <BlockIcon status={ev.status} />
                    <span className="truncate">{labelText}</span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Anchored Popover details panel for selected event */}
      {selectedEvent ? (
        <div
          ref={popoverRef}
          role="dialog"
          aria-label={`Event ${selectedEvent.seq} details`}
          className="absolute right-3 bottom-3 z-30 w-[340px] max-w-[calc(100%-24px)] rounded-panel border border-line-strong bg-surface p-4 shadow-overlay space-y-3"
        >
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="flex items-center gap-2">
                <span className="type-meta tabular-nums text-ink-muted">
                  Event #{selectedEvent.seq}
                </span>
                <Pill
                  tone={
                    selectedEvent.status === "passed"
                      ? "ok"
                      : selectedEvent.status === "held"
                        ? "medium"
                        : selectedEvent.status === "blocked" || selectedEvent.status === "failed"
                          ? "high"
                          : "accent"
                  }
                >
                  {selectedEvent.status}
                </Pill>
              </div>
              <p className="type-table font-semibold text-ink mt-0.5">{selectedEvent.title}</p>
            </div>
            <button
              type="button"
              aria-label="Close event popover"
              onClick={() => setSelectedEvent(null)}
              className="rounded-control p-1 text-ink-muted hover:bg-surface-sunken hover:text-ink"
            >
              <X className="h-4 w-4" strokeWidth={1.5} />
            </button>
          </div>

          <dl className="grid grid-cols-[110px_1fr] gap-x-2 gap-y-1.5 type-meta">
            <dt className="text-ink-muted">Stage</dt>
            <dd className="text-ink">{STAGE_PLAIN[selectedEvent.stage]}</dd>
            <dt className="text-ink-muted">Actor</dt>
            <dd className="text-ink">{formatBankLabel(selectedEvent.bank) ?? "Central server"}</dd>
            <dt className="text-ink-muted">Message type</dt>
            <dd className="text-ink">
              {selectedEvent.message_type
                ? (MESSAGE_TYPE_PLAIN[selectedEvent.message_type] ?? selectedEvent.message_type)
                : "Internal lifecycle"}
            </dd>
            <dt className="text-ink-muted">Outcome</dt>
            <dd className="text-ink">{selectedEvent.status}</dd>
            <dt className="text-ink-muted">Reason</dt>
            <dd className="text-ink">
              {selectedEvent.reason ? getPlainReasonLabel(selectedEvent.reason) : "Not applicable"}
            </dd>
            <dt className="text-ink-muted">Bytes</dt>
            <dd className="text-ink tabular-nums">
              {selectedEvent.bytes != null ? formatBytes(selectedEvent.bytes) : "Not applicable"}
            </dd>
            {selectedEvent.measured_ms != null ? (
              <>
                <dt className="text-ink-muted">Measured time</dt>
                <dd className="text-ink tabular-nums">
                  {(selectedEvent.measured_ms / 1000).toFixed(2)} s ({selectedEvent.measured_ms} ms)
                </dd>
              </>
            ) : null}
          </dl>

          <p className="type-meta text-ink-muted border-t border-line pt-2">{selectedEvent.detail}</p>

          <div className="flex items-center justify-between pt-1">
            <Link
              to={
                selectedEvent.audit_seq != null &&
                (viewerBankId === null || selectedEvent.bank === viewerBankId)
                  ? `/privacy?tab=audit&run_id=${encodeURIComponent(selectedEvent.run_id)}&seq=${selectedEvent.audit_seq}`
                  : `/privacy?tab=audit&run_id=${encodeURIComponent(selectedEvent.run_id)}`
              }
              className="type-meta font-medium text-accent hover:underline"
            >
              View in audit log
            </Link>
            <span className="type-meta text-ink-faint">Metadata only</span>
          </div>
        </div>
      ) : null}
    </div>
  );
}
