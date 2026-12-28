import type { DemoEvent, DemoRunStateData } from "@/lib/api/hooks";

export type LiveConnectionState =
  | "idle"
  | "starting"
  | "streaming"
  | "reconnecting"
  | "completed"
  | "failed";

export interface LiveRunState {
  runId: string | null;
  runStatus: "idle" | "running" | "completed" | "failed";
  connectionState: LiveConnectionState;
  source: "live" | "mock" | null;
  startedAt: string | null;
  completedAt: string | null;
  durationSeconds: number | null;
  lastMeasuredDurationSeconds: number | null;
  gateDecision: string | null;
  modelVersion: string | null;
  newWeightsChecksum: string | null;
  productionAliasUntouched: boolean;
  events: DemoEvent[];
  lastEventSeq: number;
  reconnectAttempts: number;
  errorCode: string | null;
  errorMessage: string | null;
  errorHint: string | null;
  replayStepIndex: number | null;
}

export const INITIAL_LIVE_RUN_STATE: LiveRunState = {
  runId: null,
  runStatus: "idle",
  connectionState: "idle",
  source: null,
  startedAt: null,
  completedAt: null,
  durationSeconds: null,
  lastMeasuredDurationSeconds: null,
  gateDecision: null,
  modelVersion: null,
  newWeightsChecksum: null,
  productionAliasUntouched: true,
  events: [],
  lastEventSeq: 0,
  reconnectAttempts: 0,
  errorCode: null,
  errorMessage: null,
  errorHint: null,
  replayStepIndex: null,
};

export type LiveRunAction =
  | { type: "START_REQUESTED" }
  | { type: "RUN_STARTED"; runId: string; source: "live" | "mock"; startedAt?: string }
  | { type: "EVENT_RECEIVED"; event: DemoEvent }
  | { type: "SNAPSHOT_SYNCED"; snapshot: DemoRunStateData }
  | { type: "SSE_RECONNECTING"; attempt: number }
  | { type: "SSE_CONNECTED" }
  | { type: "RUN_ERROR"; code: string; message: string; hint?: string | null }
  | { type: "SET_REPLAY_STEP"; index: number | null }
  | { type: "RESET_FOR_ROLE_CHANGE" };

function mergeEventsBySeq(existing: readonly DemoEvent[], incoming: readonly DemoEvent[]): DemoEvent[] {
  if (incoming.length === 0) return [...existing];
  const bySeq = new Map<number, DemoEvent>();
  for (const ev of existing) {
    bySeq.set(ev.seq, ev);
  }
  let changed = false;
  for (const ev of incoming) {
    const prev = bySeq.get(ev.seq);
    if (!prev || prev.status !== ev.status || prev.title !== ev.title) {
      bySeq.set(ev.seq, ev);
      changed = true;
    }
  }
  if (!changed) return [...existing];
  return Array.from(bySeq.values()).sort((a, b) => a.seq - b.seq);
}

export function reduceLiveRun(state: LiveRunState, action: LiveRunAction): LiveRunState {
  switch (action.type) {
    case "START_REQUESTED":
      return {
        ...INITIAL_LIVE_RUN_STATE,
        lastMeasuredDurationSeconds: state.lastMeasuredDurationSeconds,
        connectionState: "starting",
      };

    case "RUN_STARTED":
      return {
        ...state,
        runId: action.runId,
        runStatus: "running",
        connectionState: "streaming",
        source: action.source,
        startedAt: action.startedAt ?? new Date().toISOString(),
        completedAt: null,
        durationSeconds: null,
        gateDecision: null,
        modelVersion: null,
        newWeightsChecksum: null,
        events: [],
        lastEventSeq: 0,
        reconnectAttempts: 0,
        errorCode: null,
        errorMessage: null,
        errorHint: null,
        replayStepIndex: null,
      };

    case "EVENT_RECEIVED": {
      const ev = action.event;
      if (state.runId && ev.run_id !== state.runId) {
        return state;
      }
      const nextEvents = mergeEventsBySeq(state.events, [ev]);
      const nextLastSeq = Math.max(state.lastEventSeq, ev.seq);
      const isFail = ev.status === "failed";
      return {
        ...state,
        events: nextEvents,
        lastEventSeq: nextLastSeq,
        reconnectAttempts: 0,
        connectionState: isFail ? "failed" : state.connectionState === "reconnecting" ? "streaming" : state.connectionState,
        runStatus: isFail ? "failed" : state.runStatus,
        errorMessage: isFail ? ev.detail : state.errorMessage,
      };
    }

    case "SNAPSHOT_SYNCED": {
      const snap = action.snapshot;
      if (state.runId && snap.run_id !== state.runId) {
        return state;
      }
      const nextEvents = mergeEventsBySeq(state.events, snap.events);
      const maxSeq = nextEvents.reduce((acc, e) => Math.max(acc, e.seq), state.lastEventSeq);
      const measured = snap.duration_seconds ?? state.durationSeconds;
      const lastMeasured = measured != null ? measured : state.lastMeasuredDurationSeconds;

      let nextConn: LiveConnectionState = state.connectionState;
      if (snap.status === "completed") nextConn = "completed";
      else if (snap.status === "failed") nextConn = "failed";

      const failedEvent = snap.events.find((e) => e.status === "failed");

      return {
        ...state,
        runId: snap.run_id,
        runStatus: snap.status,
        connectionState: nextConn,
        source: snap.source,
        startedAt: snap.started_at,
        completedAt: snap.completed_at ?? null,
        durationSeconds: measured ?? null,
        lastMeasuredDurationSeconds: lastMeasured,
        gateDecision: snap.gate_decision ?? null,
        modelVersion: snap.model_version ?? null,
        newWeightsChecksum: snap.new_weights_checksum ?? null,
        productionAliasUntouched: snap.production_alias_untouched,
        events: nextEvents,
        lastEventSeq: maxSeq,
        reconnectAttempts: 0,
        errorMessage:
          snap.status === "failed"
            ? state.errorMessage ?? failedEvent?.detail ?? "Live run stopped due to an execution failure."
            : state.errorMessage,
      };
    }

    case "SSE_RECONNECTING":
      return {
        ...state,
        connectionState: "reconnecting",
        reconnectAttempts: action.attempt,
      };

    case "SSE_CONNECTED":
      return {
        ...state,
        connectionState: state.runStatus === "running" ? "streaming" : state.connectionState,
        reconnectAttempts: 0,
      };

    case "RUN_ERROR":
      return {
        ...state,
        runStatus: state.runStatus === "completed" ? "completed" : "failed",
        connectionState: "failed",
        errorCode: action.code,
        errorMessage: action.message,
        errorHint: action.hint ?? null,
      };

    case "SET_REPLAY_STEP": {
      if (action.index === null || state.events.length === 0) {
        return { ...state, replayStepIndex: null };
      }
      const clamped = Math.max(0, Math.min(state.events.length - 1, action.index));
      return { ...state, replayStepIndex: clamped };
    }

    case "RESET_FOR_ROLE_CHANGE":
      return { ...INITIAL_LIVE_RUN_STATE };
  }
}

export function formatBankLabel(bankId: string | null | undefined): string | null {
  switch (bankId) {
    case "bank_A":
      return "Bank A";
    case "bank_B":
      return "Bank B";
    case "bank_C":
      return "Bank C";
    case "bank_D":
      return "Bank D";
    default:
      return null;
  }
}

/**
 * Generates plain, honest feed sentences purely from event fields.
 * If a field is absent, returns a shorter sentence without guessing or fabricating values.
 */
export function formatFeedSentence(ev: DemoEvent, modelVersion?: string | null): string {
  const bankName = formatBankLabel(ev.bank);
  const counts = ev.counts ?? {};

  switch (ev.stage) {
    case "local_score":
      return bankName
        ? `${bankName} scored a payment inside the bank.`
        : "Starting an isolated federated and security cycle.";

    case "gate1":
      if (ev.status === "blocked") {
        return bankName
          ? `Raw field blocked before leaving ${bankName}.`
          : "Raw field blocked before leaving the bank.";
      }
      return bankName
        ? `${bankName}'s message passed the bank check and was sent.`
        : "Message passed the bank check and was sent.";

    case "gate2":
      if (ev.status === "blocked") {
        return bankName
          ? `The server rejected ${bankName}'s message at Gate 2.`
          : "The server rejected a message at Gate 2.";
      }
      return "The server checked the signature, freshness and format.";

    case "graph":
      return typeof counts.bank_count === "number" && counts.bank_count > 0
        ? `The server linked tokens reported by ${counts.bank_count} banks.`
        : "The server linked reported tokens in the graph.";

    case "hint":
      if (ev.status === "held" || ev.reason?.includes("HELD")) {
        return "Held: only 1 bank has reported this.";
      }
      return bankName
        ? `${bankName} received a hint about a token it had submitted.`
        : "A cross-bank hint was released.";

    case "fedavg":
      return typeof counts.banks_count === "number" && counts.banks_count > 0
        ? `Model updates from ${counts.banks_count} banks were combined.`
        : "Submitted model updates were combined.";

    case "promotion_gate":
      if (ev.status === "passed") {
        return "Candidate passed the release gates.";
      }
      if (ev.status === "blocked" || ev.status === "failed") {
        return "Candidate rejected the release gates.";
      }
      return "Promotion gates are evaluating the candidate.";

    case "deploy": {
      if (ev.status === "failed") {
        return "Live cycle failed before completion.";
      }
      const verified = counts.verified_banks;
      if (typeof verified === "number" && verified > 0 && modelVersion) {
        return `${verified} of 4 banks verified version ${modelVersion}.`;
      }
      if (typeof verified === "number" && verified > 0) {
        return `${verified} of 4 banks verified the candidate bundle.`;
      }
      return "Cycle verification finished with production untouched.";
    }
  }
}

export const STAGE_ORDER = [
  { id: "local_score", label: "Score" },
  { id: "gate1", label: "Gate 1" },
  { id: "gate2", label: "Gate 2" },
  { id: "graph", label: "Token graph" },
  { id: "hint", label: "Hint" },
  { id: "fedavg", label: "Federated round" },
  { id: "promotion_gate", label: "Promotion gate" },
  { id: "deploy", label: "Deploy" },
] as const;

export type StageRailStatus = "pending" | "active" | "passed" | "blocked" | "held" | "failed";

export function deriveStageRailStates(
  visibleEvents: readonly DemoEvent[],
  runStatus: LiveRunState["runStatus"],
): Array<{ id: DemoEvent["stage"]; label: string; status: StageRailStatus }> {
  const latestSeq = visibleEvents[visibleEvents.length - 1]?.seq ?? null;

  return STAGE_ORDER.map((stage) => {
    const matches = visibleEvents.filter((e) => e.stage === stage.id);
    if (matches.length === 0) {
      return { id: stage.id, label: stage.label, status: "pending" };
    }
    const isLatestAndRunning =
      runStatus === "running" && latestSeq !== null && matches.some((m) => m.seq === latestSeq);
    if (matches.some((m) => m.status === "failed")) {
      return { id: stage.id, label: stage.label, status: "failed" };
    }
    if (isLatestAndRunning) {
      return { id: stage.id, label: stage.label, status: "active" };
    }
    if (stage.id === "promotion_gate" && matches.some((m) => m.status === "blocked")) {
      return { id: stage.id, label: stage.label, status: "blocked" };
    }
    if (matches.some((m) => m.status === "held")) {
      return { id: stage.id, label: stage.label, status: "held" };
    }
    if (matches.some((m) => m.status === "passed")) {
      return { id: stage.id, label: stage.label, status: "passed" };
    }
    if (matches.some((m) => m.status === "blocked")) {
      return { id: stage.id, label: stage.label, status: "blocked" };
    }
    return { id: stage.id, label: stage.label, status: "active" };
  });
}

export type LaneId = "bank_A" | "bank_B" | "server" | "bank_C" | "bank_D";

export function resolveEventLane(ev: DemoEvent): LaneId {
  // Server checks & server-side stages live in the middle Server lane
  if (ev.stage === "gate2" || ev.stage === "graph" || ev.stage === "fedavg" || ev.stage === "promotion_gate") {
    return "server";
  }
  if (ev.bank === "bank_A" || ev.bank === "bank_B" || ev.bank === "bank_C" || ev.bank === "bank_D") {
    return ev.bank;
  }
  return "server";
}

export interface LaneLink {
  id: string;
  fromSeq: number;
  toSeq: number;
  fromLane: LaneId;
  toLane: LaneId;
  gateMarker: "G1" | "G2" | "M6" | null;
  tone: "ok" | "held" | "accent";
}

/**
 * Derives causal links ONLY between already-arrived, visible events.
 * Blocked Gate 1 events remain strictly inside their bank boundary and never create a crossing link.
 */
export function deriveLaneLinks(
  visibleEvents: readonly DemoEvent[],
  viewerBankId: string | null,
): LaneLink[] {
  const permitted = visibleEvents.filter(
    (ev) => viewerBankId === null || ev.bank == null || ev.bank === viewerBankId,
  );
  const links: LaneLink[] = [];
  const usedGate2Seqs = new Set<number>();

  for (let i = 0; i < permitted.length; i += 1) {
    const ev = permitted[i];
    if (!ev) continue;

    // 1. Bank Gate 1 passed -> Server Gate 2 matching bank & message_type
    if (ev.stage === "gate1" && ev.status === "passed" && ev.bank) {
      const target = permitted.find(
        (cand, idx) =>
          idx > i &&
          cand.stage === "gate2" &&
          cand.bank === ev.bank &&
          (ev.message_type == null || cand.message_type === ev.message_type) &&
          !usedGate2Seqs.has(cand.seq),
      );
      if (target) {
        usedGate2Seqs.add(target.seq);
        links.push({
          id: `link-${ev.seq}-${target.seq}`,
          fromSeq: ev.seq,
          toSeq: target.seq,
          fromLane: resolveEventLane(ev),
          toLane: "server",
          gateMarker: "G1",
          tone: "ok",
        });
      }
    }

    // 2. Server Gate 2 (M3/M4) -> Server Graph
    if (ev.stage === "gate2" && ev.status === "passed" && (ev.message_type === "M3" || ev.message_type === "M4")) {
      const graphEv = permitted.find((cand, idx) => idx > i && cand.stage === "graph");
      if (graphEv) {
        links.push({
          id: `link-${ev.seq}-${graphEv.seq}`,
          fromSeq: ev.seq,
          toSeq: graphEv.seq,
          fromLane: "server",
          toLane: "server",
          gateMarker: "G2",
          tone: "accent",
        });
      }
    }

    // 3. Server Graph -> Bank Hint (M6)
    if (ev.stage === "graph") {
      const hints = permitted.filter((cand, idx) => idx > i && cand.stage === "hint");
      for (const h of hints) {
        links.push({
          id: `link-${ev.seq}-${h.seq}`,
          fromSeq: ev.seq,
          toSeq: h.seq,
          fromLane: "server",
          toLane: resolveEventLane(h),
          gateMarker: "M6",
          tone: h.status === "held" ? "held" : "ok",
        });
      }
    }

    // 4. Server FedAvg -> Server Promotion Gate -> Deploy
    if (ev.stage === "fedavg") {
      const promo = permitted.find((cand, idx) => idx > i && cand.stage === "promotion_gate");
      if (promo) {
        links.push({
          id: `link-${ev.seq}-${promo.seq}`,
          fromSeq: ev.seq,
          toSeq: promo.seq,
          fromLane: "server",
          toLane: "server",
          gateMarker: null,
          tone: "accent",
        });
      }
    }

    if (ev.stage === "promotion_gate" && ev.status === "passed") {
      const dep = permitted.find((cand, idx) => idx > i && cand.stage === "deploy");
      if (dep) {
        links.push({
          id: `link-${ev.seq}-${dep.seq}`,
          fromSeq: ev.seq,
          toSeq: dep.seq,
          fromLane: "server",
          toLane: resolveEventLane(dep),
          gateMarker: null,
          tone: "ok",
        });
      }
    }
  }

  return links;
}

export interface LiveRunSummary {
  scoredCount: number;
  blockedCount: number;
  hintsReleasedCount: number;
  roundsCompleted: number | null;
  gateDecision: string | null;
  modelVersion: string | null;
  firstAuditSeq: number | null;
}

export function deriveRunSummary(state: LiveRunState): LiveRunSummary {
  const scoredCount = state.events.filter((e) => e.stage === "local_score").length;
  const blockedCount = state.events.filter((e) => e.status === "blocked").length;
  const hintsReleasedCount = state.events.filter(
    (e) => e.stage === "hint" && e.status === "passed",
  ).length;
  const fedavgEv = [...state.events].reverse().find((e) => e.stage === "fedavg");
  const roundsCompleted =
    typeof fedavgEv?.counts?.rounds_completed === "number"
      ? fedavgEv.counts.rounds_completed
      : null;
  const firstAuditSeq = state.events.find((e) => e.audit_seq != null)?.audit_seq ?? null;

  return {
    scoredCount,
    blockedCount,
    hintsReleasedCount,
    roundsCompleted,
    gateDecision: state.gateDecision,
    modelVersion: state.modelVersion,
    firstAuditSeq,
  };
}
