import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import { useQueryClient } from "@tanstack/react-query";
import { apiFetch, ApiClientError } from "@/lib/api/client";
import type { DemoEvent, DemoRunStartData, DemoRunStateData } from "@/lib/api/hooks";
import { useAppRole } from "@/lib/roleStore";
import type { FinShieldRoleId } from "@/lib/storage";
import {
  INITIAL_LIVE_RUN_STATE,
  type LiveRunState,
  reduceLiveRun,
} from "./liveRunReducer";

interface LiveRunContextValue {
  state: LiveRunState;
  startRun: () => Promise<void>;
  attachToRun: (runId: string) => Promise<void>;
  retrySync: () => Promise<void>;
  setReplayStep: (index: number | null) => void;
  presentationMode: boolean;
  setPresentationMode: (next: boolean) => void;
  togglePresentationMode: () => void;
}

const LiveRunContext = createContext<LiveRunContextValue | null>(null);

const BACKOFF_MS = [500, 1000, 2000, 4000];

export function LiveRunProvider({ children }: { children: React.ReactNode }) {
  const { role } = useAppRole();
  const queryClient = useQueryClient();
  const [state, dispatch] = useReducer(reduceLiveRun, INITIAL_LIVE_RUN_STATE);
  const [presentationMode, setPresentationMode] = useState(false);

  const eventSourceRef = useRef<EventSource | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const pollTimerRef = useRef<number | null>(null);
  const startInFlightRef = useRef(false);
  const activeRoleRef = useRef<FinShieldRoleId>(role);
  const stateRef = useRef<LiveRunState>(state);
  const invalidatedRunRef = useRef<string | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  const closeStreamAndTimers = useCallback(() => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const invalidateAfterCompletion = useCallback(
    (runId: string, forRole: FinShieldRoleId) => {
      if (invalidatedRunRef.current === runId) return;
      invalidatedRunRef.current = runId;
      void queryClient.invalidateQueries({ queryKey: [forRole, "overview"] });
      void queryClient.invalidateQueries({ queryKey: [forRole, "alerts"] });
      void queryClient.invalidateQueries({ queryKey: [forRole, "models"] });
      void queryClient.invalidateQueries({ queryKey: [forRole, "privacy"] });
      void queryClient.invalidateQueries({ queryKey: [forRole, "audit"] });
      void queryClient.invalidateQueries({ queryKey: [forRole, "quarantine"] });
    },
    [queryClient],
  );

  const syncRunSnapshot = useCallback(
    async (runId: string, forRole: FinShieldRoleId): Promise<DemoRunStateData | null> => {
      try {
        const res = await apiFetch<DemoRunStateData>(
          `/api/demo/runs/${encodeURIComponent(runId)}`,
          { role: forRole },
        );
        if (!mountedRef.current || activeRoleRef.current !== forRole || !res.data) return null;
        dispatch({ type: "SNAPSHOT_SYNCED", snapshot: res.data });
        if (res.data.status === "completed") {
          closeStreamAndTimers();
          invalidateAfterCompletion(res.data.run_id, forRole);
        } else if (res.data.status === "failed") {
          closeStreamAndTimers();
        }
        return res.data;
      } catch {
        return null;
      }
    },
    [closeStreamAndTimers, invalidateAfterCompletion],
  );

  const connectSse = useCallback(
    function openConnection(runId: string, forRole: FinShieldRoleId, attempt: number) {
      closeStreamAndTimers();
      if (!mountedRef.current || activeRoleRef.current !== forRole) return;

      const lastSeq = stateRef.current.lastEventSeq;
      const params = new URLSearchParams({ role: forRole });
      if (lastSeq > 0) params.set("last_event_id", String(lastSeq));

      const url = `/api/demo/runs/${encodeURIComponent(runId)}/events?${params.toString()}`;
      const es = new EventSource(url);
      eventSourceRef.current = es;

      const handleParsedEvent = (rawData: string) => {
        if (!mountedRef.current || activeRoleRef.current !== forRole) return;
        try {
          const parsed = JSON.parse(rawData) as DemoEvent;
          dispatch({ type: "EVENT_RECEIVED", event: parsed });
          if (parsed.stage === "deploy" || parsed.status === "failed") {
            void syncRunSnapshot(runId, forRole);
          }
        } catch {
          // Ignore malformed keepalive or non-JSON comment frames
        }
      };

      es.addEventListener("demo_event", (ev) => {
        handleParsedEvent((ev as MessageEvent<string>).data);
      });
      es.onmessage = (ev) => {
        handleParsedEvent(ev.data);
      };
      es.onopen = () => {
        if (mountedRef.current && activeRoleRef.current === forRole) {
          dispatch({ type: "SSE_CONNECTED" });
        }
      };
      es.onerror = () => {
        es.close();
        if (eventSourceRef.current === es) {
          eventSourceRef.current = null;
        }
        if (!mountedRef.current || activeRoleRef.current !== forRole) return;

        // First fetch authoritative run snapshot: server closes SSE cleanly when completed/failed
        void syncRunSnapshot(runId, forRole).then((snap) => {
          if (!mountedRef.current || activeRoleRef.current !== forRole) return;
          if (snap && (snap.status === "completed" || snap.status === "failed")) {
            return;
          }
          const nextAttempt = attempt + 1;
          if (nextAttempt <= BACKOFF_MS.length) {
            dispatch({ type: "SSE_RECONNECTING", attempt: nextAttempt });
            reconnectTimerRef.current = window.setTimeout(() => {
              openConnection(runId, forRole, nextAttempt);
            }, BACKOFF_MS[nextAttempt - 1]);
          } else {
            dispatch({
              type: "RUN_ERROR",
              code: "SSE_CONNECTION_LOST",
              message: "Lost connection to the live event stream.",
              hint: "Check your connection or fetch the latest run state.",
            });
          }
        });
      };
    },
    [closeStreamAndTimers, syncRunSnapshot],
  );

  // Close SSE cleanly and reset state whenever the demo role changes
  useEffect(() => {
    if (activeRoleRef.current !== role) {
      activeRoleRef.current = role;
      startInFlightRef.current = false;
      invalidatedRunRef.current = null;
      closeStreamAndTimers();
      dispatch({ type: "RESET_FOR_ROLE_CHANGE" });
      setPresentationMode(false);
    }
  }, [closeStreamAndTimers, role]);

  // Clean up SSE on provider unmount
  useEffect(() => closeStreamAndTimers, [closeStreamAndTimers]);

  const attachToRun = useCallback(
    async (runId: string) => {
      const currentRole = activeRoleRef.current;
      closeStreamAndTimers();
      dispatch({ type: "RUN_STARTED", runId, source: "live" });
      const snap = await syncRunSnapshot(runId, currentRole);
      if (!mountedRef.current || activeRoleRef.current !== currentRole) return;
      if (!snap) {
        dispatch({
          type: "RUN_ERROR",
          code: "DEMO_RUN_UNREACHABLE",
          message: `Could not load status for run ${runId}.`,
          hint: "Try starting a new live cycle or refreshing run status.",
        });
        return;
      }
      if (snap.status === "running") {
        connectSse(runId, currentRole, 0);
      }
    },
    [closeStreamAndTimers, connectSse, syncRunSnapshot],
  );

  const startRun = useCallback(async () => {
    const currentRole = activeRoleRef.current;
    if (
      startInFlightRef.current ||
      stateRef.current.runStatus === "running" ||
      stateRef.current.connectionState === "starting"
    ) {
      return;
    }

    startInFlightRef.current = true;
    closeStreamAndTimers();
    dispatch({ type: "START_REQUESTED" });

    try {
      const res = await apiFetch<DemoRunStartData>("/api/demo/runs", {
        role: currentRole,
        method: "POST",
      });
      if (!mountedRef.current || activeRoleRef.current !== currentRole) return;
      if (!res.data) {
        dispatch({
          type: "RUN_ERROR",
          code: "EMPTY_DEMO_RESPONSE",
          message: "Live run service returned an empty start response.",
          hint: "Verify the backend service is healthy and retry.",
        });
        return;
      }

      const startData = res.data;
      dispatch({
        type: "RUN_STARTED",
        runId: startData.run_id,
        source: startData.source,
      });

      connectSse(startData.run_id, currentRole, 0);

      // Safety fallback poll in case the background run finishes before SSE opens
      pollTimerRef.current = window.setTimeout(() => {
        if (stateRef.current.runId === startData.run_id && stateRef.current.runStatus === "running") {
          void syncRunSnapshot(startData.run_id, currentRole);
        }
      }, 1500);
    } catch (err) {
      if (!mountedRef.current || activeRoleRef.current !== currentRole) return;
      if (err instanceof ApiClientError) {
        dispatch({
          type: "RUN_ERROR",
          code: err.code,
          message: err.message,
          hint: err.hint,
        });
      } else {
        dispatch({
          type: "RUN_ERROR",
          code: "DEMO_START_FAILED",
          message: "Could not start live cycle.",
          hint: "Verify the backend service is reachable and retry.",
        });
      }
    } finally {
      startInFlightRef.current = false;
    }
  }, [closeStreamAndTimers, connectSse, syncRunSnapshot]);

  const retrySync = useCallback(async () => {
    const currentRole = activeRoleRef.current;
    const runId = stateRef.current.runId;
    if (!runId) {
      await startRun();
      return;
    }
    const snap = await syncRunSnapshot(runId, currentRole);
    if (snap && snap.status === "running") {
      connectSse(runId, currentRole, 0);
    } else if (!snap) {
      dispatch({
        type: "RUN_ERROR",
        code: "SYNC_FAILED",
        message: "Still unable to reach the backend run status.",
        hint: "Ensure the API server is running and retry.",
      });
    }
  }, [connectSse, startRun, syncRunSnapshot]);

  const setReplayStep = useCallback((index: number | null) => {
    dispatch({ type: "SET_REPLAY_STEP", index });
  }, []);

  const togglePresentationMode = useCallback(() => {
    setPresentationMode((prev) => !prev);
  }, []);

  const value = useMemo<LiveRunContextValue>(
    () => ({
      state,
      startRun,
      attachToRun,
      retrySync,
      setReplayStep,
      presentationMode,
      setPresentationMode,
      togglePresentationMode,
    }),
    [
      state,
      startRun,
      attachToRun,
      retrySync,
      setReplayStep,
      presentationMode,
      togglePresentationMode,
    ],
  );

  return <LiveRunContext.Provider value={value}>{children}</LiveRunContext.Provider>;
}

export function useLiveRun(): LiveRunContextValue {
  const ctx = useContext(LiveRunContext);
  if (!ctx) {
    throw new Error("useLiveRun must be used inside LiveRunProvider");
  }
  return ctx;
}
