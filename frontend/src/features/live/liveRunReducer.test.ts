import { describe, expect, it } from "vitest";
import type { DemoEvent, DemoRunStateData } from "@/lib/api/hooks";
import {
  deriveLaneLinks,
  deriveRunSummary,
  deriveStageRailStates,
  formatFeedSentence,
  INITIAL_LIVE_RUN_STATE,
  reduceLiveRun,
} from "./liveRunReducer";

function makeEvent(overrides: Partial<DemoEvent>): DemoEvent {
  return {
    run_id: "run-123",
    seq: 1,
    stage: "local_score",
    status: "passed",
    bank: "bank_A",
    title: "Test event",
    detail: "Permitted test detail",
    message_type: null,
    reason: null,
    bytes: null,
    audit_seq: null,
    counts: {},
    measured_ms: null,
    source: "live",
    at: "2022-09-07T00:00:00Z",
    ...overrides,
  };
}

describe("liveRunReducer", () => {
  it("orders out-of-order events by seq and deduplicates repeated seq IDs", () => {
    let state = reduceLiveRun(INITIAL_LIVE_RUN_STATE, {
      type: "RUN_STARTED",
      runId: "run-123",
      source: "live",
    });

    state = reduceLiveRun(state, {
      type: "EVENT_RECEIVED",
      event: makeEvent({ seq: 5, stage: "gate2", bank: "bank_A", message_type: "M3" }),
    });
    state = reduceLiveRun(state, {
      type: "EVENT_RECEIVED",
      event: makeEvent({ seq: 2, stage: "gate1", bank: "bank_A", message_type: "M3" }),
    });
    // Duplicate seq=2 must be ignored without doubling
    state = reduceLiveRun(state, {
      type: "EVENT_RECEIVED",
      event: makeEvent({ seq: 2, stage: "gate1", bank: "bank_A", message_type: "M3" }),
    });
    state = reduceLiveRun(state, {
      type: "EVENT_RECEIVED",
      event: makeEvent({ seq: 3, stage: "gate1", status: "blocked", bank: "bank_B" }),
    });

    expect(state.events.map((e) => e.seq)).toEqual([2, 3, 5]);
    expect(state.lastEventSeq).toBe(5);
    expect(state.events).toHaveLength(3);
  });

  it("merges snapshot recovery cleanly and preserves completed metrics including rejected candidate", () => {
    let state = reduceLiveRun(INITIAL_LIVE_RUN_STATE, {
      type: "RUN_STARTED",
      runId: "run-123",
      source: "live",
    });
    state = reduceLiveRun(state, {
      type: "SSE_RECONNECTING",
      attempt: 2,
    });

    const snapshot: DemoRunStateData = {
      run_id: "run-123",
      status: "completed",
      source: "live",
      started_at: "2022-09-07T00:00:00Z",
      completed_at: "2022-09-07T00:00:05Z",
      duration_seconds: 4.2,
      gate_decision: "rejected",
      model_version: "v0.demo.2",
      new_weights_checksum: "abc123",
      production_alias_untouched: true,
      events: [
        makeEvent({ seq: 1, stage: "local_score", bank: "bank_A", audit_seq: 1 }),
        makeEvent({
          seq: 2,
          stage: "fedavg",
          bank: null,
          counts: { rounds_completed: 2, banks_count: 4 },
        }),
        makeEvent({
          seq: 3,
          stage: "promotion_gate",
          status: "blocked",
          bank: null,
          reason: "PROMOTION_GATE_REJECTED",
        }),
      ],
    };

    state = reduceLiveRun(state, { type: "SNAPSHOT_SYNCED", snapshot });
    expect(state.runStatus).toBe("completed");
    expect(state.connectionState).toBe("completed");
    expect(state.gateDecision).toBe("rejected");
    expect(state.lastMeasuredDurationSeconds).toBe(4.2);

    const summary = deriveRunSummary(state);
    expect(summary.roundsCompleted).toBe(2);
    expect(summary.gateDecision).toBe("rejected");
    expect(summary.firstAuditSeq).toBe(1);

    const rail = deriveStageRailStates(state.events, state.runStatus);
    expect(rail.find((s) => s.id === "promotion_gate")?.status).toBe("blocked");
  });

  it("resets completely on role change and rejects mismatched runId events", () => {
    let state = reduceLiveRun(INITIAL_LIVE_RUN_STATE, {
      type: "RUN_STARTED",
      runId: "run-A",
      source: "mock",
    });
    state = reduceLiveRun(state, {
      type: "EVENT_RECEIVED",
      event: makeEvent({ run_id: "run-OTHER", seq: 99 }),
    });
    expect(state.events).toHaveLength(0);

    state = reduceLiveRun(state, {
      type: "EVENT_RECEIVED",
      event: makeEvent({ run_id: "run-A", seq: 1 }),
    });
    expect(state.events).toHaveLength(1);

    state = reduceLiveRun(state, { type: "RESET_FOR_ROLE_CHANGE" });
    expect(state).toEqual(INITIAL_LIVE_RUN_STATE);
  });

  it("never draws links for blocked gate1 or unvisible foreign bank events", () => {
    const events: DemoEvent[] = [
      makeEvent({ seq: 1, stage: "gate1", status: "blocked", bank: "bank_A", message_type: "M4" }),
      makeEvent({ seq: 2, stage: "gate1", status: "passed", bank: "bank_B", message_type: "M3" }),
      makeEvent({ seq: 3, stage: "gate2", status: "passed", bank: "bank_B", message_type: "M3" }),
      makeEvent({ seq: 4, stage: "graph", status: "passed", bank: null, message_type: "M3" }),
    ];

    const fullLinks = deriveLaneLinks(events, null);
    expect(fullLinks.some((l) => l.fromSeq === 2 && l.toSeq === 3)).toBe(true);
    expect(fullLinks.some((l) => l.fromSeq === 1)).toBe(false);

    // Bank A viewer cannot see Bank B events or links
    const bankALinks = deriveLaneLinks(events, "bank_A");
    expect(bankALinks).toHaveLength(0);
  });

  it("falls back to honest shorter feed sentences when optional counts are absent", () => {
    expect(
      formatFeedSentence(makeEvent({ stage: "graph", bank: null, counts: {} })),
    ).toBe("The server linked reported tokens in the graph.");
    expect(
      formatFeedSentence(makeEvent({ stage: "graph", bank: null, counts: { bank_count: 2 } })),
    ).toBe("The server linked tokens reported by 2 banks.");
    expect(
      formatFeedSentence(makeEvent({ stage: "gate1", status: "blocked", bank: "bank_B" })),
    ).toBe("Raw field blocked before leaving Bank B.");
    expect(
      formatFeedSentence(makeEvent({ stage: "hint", status: "held", bank: "bank_A" })),
    ).toBe("Held: only 1 bank has reported this.");
  });
});
