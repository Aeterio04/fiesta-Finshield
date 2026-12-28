import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Maximize2,
  Minimize2,
  Play,
  RotateCcw,
  ShieldAlert,
} from "lucide-react";
import { SourceBadge } from "@/components/domain";
import { Button, Pill } from "@/components/ui";
import { useOverviewQuery } from "@/lib/api/hooks";
import { formatCount } from "@/lib/format";
import { isTypingTarget } from "@/lib/keyboard";
import { useAppRole } from "@/lib/roleStore";
import { useLiveRun } from "./LiveRunContext";
import { LiveRunLanes } from "./LiveRunLanes";
import {
  deriveRunSummary,
  deriveStageRailStates,
  formatFeedSentence,
  type StageRailStatus,
} from "./liveRunReducer";

function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const mins = Math.floor(s / 60);
  const secs = s % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function stageBadgeTone(status: StageRailStatus): string {
  switch (status) {
    case "passed":
      return "border-ok bg-ok-soft text-ok";
    case "active":
      return "border-accent bg-accent-soft text-accent";
    case "blocked":
    case "failed":
      return "border-risk-high bg-risk-high-soft text-risk-high";
    case "held":
      return "border-risk-medium bg-risk-medium-soft text-risk-medium";
    case "pending":
      return "border-line bg-surface text-ink-muted";
  }
}

export default function LiveRunPage() {
  const { role, roleOption } = useAppRole();
  const [searchParams] = useSearchParams();
  const overviewQuery = useOverviewQuery();
  const activeProdVersion = overviewQuery.data?.data?.active_global_model_version ?? null;
  const {
    state,
    startRun,
    attachToRun,
    retrySync,
    setReplayStep,
    presentationMode,
    togglePresentationMode,
  } = useLiveRun();

  const canTrigger = role === "consortium";
  const viewerBankId = roleOption.bankId;
  const viewerBankLetter = roleOption.bankLetter;

  // Optional ?runId= deep link attach (e.g. bank role inspecting an active/completed run)
  const attachParam = searchParams.get("runId");
  const attachedRef = useRef<string | null>(null);
  useEffect(() => {
    if (attachParam && attachParam !== state.runId && attachedRef.current !== attachParam) {
      attachedRef.current = attachParam;
      void attachToRun(attachParam);
    }
  }, [attachParam, attachToRun, state.runId]);

  // Live elapsed timer only while running
  const [tickNowMs, setTickNowMs] = useState<number>(() => Date.now());
  useEffect(() => {
    if (state.runStatus !== "running") return;
    const id = window.setInterval(() => setTickNowMs(Date.now()), 250);
    return () => window.clearInterval(id);
  }, [state.runStatus]);

  const elapsedSeconds = useMemo(() => {
    if (state.durationSeconds != null) return state.durationSeconds;
    if (!state.startedAt) return 0;
    const startMs = Date.parse(state.startedAt);
    if (Number.isNaN(startMs)) return 0;
    if (state.completedAt) {
      const endMs = Date.parse(state.completedAt);
      if (!Number.isNaN(endMs)) return Math.max(0, (endMs - startMs) / 1000);
    }
    if (state.runStatus === "running") {
      return Math.max(0, (tickNowMs - startMs) / 1000);
    }
    return 0;
  }, [state.completedAt, state.durationSeconds, state.runStatus, state.startedAt, tickNowMs]);

  const scopedEvents = useMemo(
    () =>
      state.events.filter(
        (ev) => viewerBankId === null || ev.bank == null || ev.bank === viewerBankId,
      ),
    [state.events, viewerBankId],
  );

  const visibleEvents = useMemo(() => {
    if (state.replayStepIndex === null) return scopedEvents;
    return scopedEvents.slice(0, state.replayStepIndex + 1);
  }, [scopedEvents, state.replayStepIndex]);

  const stageRail = useMemo(
    () => deriveStageRailStates(visibleEvents, state.runStatus),
    [visibleEvents, state.runStatus],
  );

  const summary = useMemo(() => deriveRunSummary(state), [state]);

  // Arrow-key step navigation when step-by-step replay is active
  useEffect(() => {
    if (state.replayStepIndex === null || scopedEvents.length === 0) return;
    const onKey = (e: KeyboardEvent) => {
      if (isTypingTarget(e.target)) return;
      if (e.key === "ArrowRight") {
        e.preventDefault();
        setReplayStep(Math.min(scopedEvents.length - 1, (state.replayStepIndex ?? 0) + 1));
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        setReplayStep(Math.max(0, (state.replayStepIndex ?? 0) - 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [scopedEvents.length, setReplayStep, state.replayStepIndex]);

  // Polite ARIA live announcement strictly per stage transition (never per-event)
  const stageAnnouncement = useMemo(() => {
    if (state.runStatus === "failed" && state.errorMessage) {
      return `Live run failed: ${state.errorMessage}`;
    }
    if (state.runStatus === "completed") {
      return state.gateDecision === "rejected"
        ? "Live cycle completed. Candidate was rejected at the promotion gates."
        : "Live cycle completed cleanly.";
    }
    const active = stageRail.find((s) => s.status === "active");
    if (active) return `Stage active: ${active.label}`;
    return "";
  }, [stageRail, state.errorMessage, state.gateDecision, state.runStatus]);

  const conflictMatch = state.errorMessage?.match(/\b(run-[a-zA-Z0-9]+)\b/);
  const activeReplayCursorSeq =
    state.replayStepIndex !== null
      ? (visibleEvents[visibleEvents.length - 1]?.seq ?? null)
      : null;
  const isBusy = state.runStatus === "running" || state.connectionState === "starting";

  return (
    <div className="space-y-3">
      {/* Header & primary action controls */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
            Live run
          </h1>
          {state.source ? (
            <SourceBadge
              source={state.source}
              meta={{
                run_id: state.runId ?? undefined,
                generated_at: state.completedAt ?? state.startedAt ?? undefined,
                notes:
                  state.source === "mock"
                    ? ["Sample replay active (backend live trigger unavailable)."]
                    : ["Isolated namespace per click; production alias untouched."],
              }}
            />
          ) : null}
          {state.runId ? (
            <span className="font-mono-token type-meta text-ink-muted">{state.runId}</span>
          ) : null}
          <span
            aria-label="Run elapsed duration"
            className="inline-flex items-center gap-1 rounded-control border border-line bg-surface-sunken px-2 h-7 type-meta tabular-nums text-ink"
          >
            <Clock className="h-3.5 w-3.5 text-ink-muted" strokeWidth={1.5} />
            {formatClock(elapsedSeconds)}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {state.runStatus === "completed" && scopedEvents.length > 0 ? (
            state.replayStepIndex === null ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setReplayStep(0)}
              >
                Replay step by step
              </Button>
            ) : (
              <div className="flex items-center gap-1.5 rounded-control border border-line-strong bg-surface px-2 h-8">
                <Button
                  variant="quiet"
                  size="sm"
                  aria-label="Previous step"
                  disabled={state.replayStepIndex <= 0}
                  onClick={() => setReplayStep(Math.max(0, (state.replayStepIndex ?? 0) - 1))}
                  icon={<ChevronLeft className="h-3.5 w-3.5" strokeWidth={1.5} />}
                >
                  Prev
                </Button>
                <span className="type-meta tabular-nums text-ink px-1">
                  Step {state.replayStepIndex + 1} of {scopedEvents.length}
                </span>
                <Button
                  variant="quiet"
                  size="sm"
                  aria-label="Next step"
                  disabled={state.replayStepIndex >= scopedEvents.length - 1}
                  onClick={() =>
                    setReplayStep(
                      Math.min(scopedEvents.length - 1, (state.replayStepIndex ?? 0) + 1),
                    )
                  }
                  icon={<ChevronRight className="h-3.5 w-3.5" strokeWidth={1.5} />}
                >
                  Next
                </Button>
                <Button variant="quiet" size="sm" onClick={() => setReplayStep(null)}>
                  Show all
                </Button>
              </div>
            )
          ) : null}

          <Button
            variant="secondary"
            size="sm"
            aria-pressed={presentationMode}
            icon={
              presentationMode ? (
                <Minimize2 className="h-3.5 w-3.5" strokeWidth={1.5} />
              ) : (
                <Maximize2 className="h-3.5 w-3.5" strokeWidth={1.5} />
              )
            }
            onClick={togglePresentationMode}
          >
            {presentationMode ? "Exit presentation" : "Presentation"}
          </Button>

          <Button
            variant="primary"
            size="sm"
            loading={isBusy}
            disabled={!canTrigger || isBusy}
            icon={<Play className="h-3.5 w-3.5" strokeWidth={1.5} />}
            onClick={() => void startRun()}
          >
            {isBusy ? "Running cycle..." : "Run live cycle"}
          </Button>
        </div>
      </div>

      {!canTrigger ? (
        <p className="type-meta text-ink-muted">
          {viewerBankId
            ? `Viewing Bank ${viewerBankLetter} lane and your bank's server interactions only. Switch Demo role to Consortium Operator to trigger a new cycle.`
            : "Read-only observer view. Switch Demo role to Consortium Operator to trigger a live cycle."}
        </p>
      ) : null}

      {/* Stage rail */}
      <nav aria-label="Pipeline stages" className="flex flex-wrap items-center gap-1.5">
        {stageRail.map((stage, idx) => (
          <div key={stage.id} className="inline-flex items-center gap-1.5">
            <span
              className={`inline-flex h-6 items-center rounded-control border px-2 type-meta font-medium ${stageBadgeTone(stage.status)}`}
            >
              {stage.label}
            </span>
            {idx < stageRail.length - 1 ? (
              <span aria-hidden="true" className="type-meta text-ink-faint">
                &gt;
              </span>
            ) : null}
          </div>
        ))}
      </nav>

      {/* Polite screen-reader stage announcement */}
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {stageAnnouncement}
      </div>

      {/* State banners: Reconnecting / Failed / Conflict / Rejected candidate */}
      {state.connectionState === "reconnecting" ? (
        <div
          role="status"
          className="flex items-center justify-between gap-3 rounded-control border border-risk-medium bg-risk-medium-soft px-3 py-2 type-table text-ink"
        >
          <span>
            Reconnecting to live stream (attempt {state.reconnectAttempts})...
          </span>
          <Button variant="secondary" size="sm" onClick={() => void retrySync()}>
            Check status
          </Button>
        </div>
      ) : null}

      {state.connectionState === "failed" && state.errorMessage ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-control border border-risk-high bg-risk-high-soft px-3 py-2 type-table text-ink"
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-risk-high shrink-0" strokeWidth={1.5} />
            <div>
              <span className="font-medium">{state.errorMessage}</span>
              {state.errorHint ? (
                <span className="ml-2 type-meta text-ink-muted">{state.errorHint}</span>
              ) : null}
            </div>
          </div>
          <div className="flex items-center gap-2">
            {state.errorCode === "DEMO_RUN_ACTIVE" && conflictMatch?.[1] ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => void attachToRun(conflictMatch[1]!)}
              >
                Watch active run
              </Button>
            ) : state.runId ? (
              <Button
                variant="secondary"
                size="sm"
                icon={<RotateCcw className="h-3.5 w-3.5" strokeWidth={1.5} />}
                onClick={() => void retrySync()}
              >
                Check status
              </Button>
            ) : (
              <Button
                variant="secondary"
                size="sm"
                icon={<RotateCcw className="h-3.5 w-3.5" strokeWidth={1.5} />}
                onClick={() => void startRun()}
              >
                Retry cycle
              </Button>
            )}
          </div>
        </div>
      ) : null}

      {state.runStatus === "completed" && state.gateDecision === "rejected" ? (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-risk-medium bg-risk-medium-soft px-3 py-2 type-table text-ink"
        >
          <div className="flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 text-risk-medium shrink-0" strokeWidth={1.5} />
            <span>
              Candidate rejected.{" "}
              {activeProdVersion ? `${activeProdVersion} stays in production.` : "Production model remains active."}
            </span>
          </div>
          <Pill tone="medium">Valid gate rejection</Pill>
        </div>
      ) : null}

      {state.runStatus === "idle" && canTrigger ? (
        <p className="type-meta text-ink-muted">
          {state.lastMeasuredDurationSeconds != null
            ? `Click "Run live cycle" to score a small batch, test Gate 1 and Gate 2, and run 2 isolated FedAvg rounds (last measured duration: ${state.lastMeasuredDurationSeconds.toFixed(1)} s).`
            : 'Click "Run live cycle" to score a small batch, test Gate 1 raw-field blocking, exchange Gate 2 token sketches, and run 2 isolated FedAvg rounds.'}
        </p>
      ) : null}

      {/* Main split workspace: 5 Bank Lanes (left) + What happened feed (right) */}
      <div className="grid grid-cols-1 min-[1100px]:grid-cols-[minmax(0,1fr)_292px] gap-4 items-stretch">
        <LiveRunLanes
          events={visibleEvents}
          runStatus={state.runStatus}
          viewerBankId={viewerBankId}
          viewerBankLetter={viewerBankLetter}
          activeCursorSeq={activeReplayCursorSeq}
        />

        <section
          aria-label="What happened"
          className="flex flex-col rounded-panel border border-line bg-surface overflow-hidden max-h-[312px]"
        >
          <div className="flex items-center justify-between border-b border-line bg-surface-sunken px-3 py-2">
            <h2 className="type-table font-semibold text-ink">What happened</h2>
            <span className="type-meta tabular-nums text-ink-muted">
              {visibleEvents.length} {visibleEvents.length === 1 ? "event" : "events"}
            </span>
          </div>

          {visibleEvents.length === 0 ? (
            <div className="flex-1 p-3 type-meta text-ink-muted">
              {viewerBankId
                ? `Only Bank ${viewerBankLetter} events and bank-neutral server checks appear here.`
                : "Events will appear here in sequence as each bank and gate reports."}
            </div>
          ) : (
            <ol
              tabIndex={0}
              aria-label="What happened event feed"
              className="flex-1 overflow-y-auto divide-y divide-line px-3 py-1"
            >
              {visibleEvents.map((ev, idx) => {
                const isActive = activeReplayCursorSeq === ev.seq;
                return (
                  <li
                    key={ev.seq}
                    className={[
                      "py-2 type-meta flex items-start gap-2",
                      isActive ? "text-ink font-medium" : "text-ink-muted",
                    ].join(" ")}
                  >
                    <span className="tabular-nums text-ink-faint shrink-0 w-5">
                      {idx + 1}.
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="text-ink">
                        {formatFeedSentence(ev, state.modelVersion)}
                      </p>
                      {ev.reason && ev.status === "blocked" ? (
                        <p className="font-mono-token text-[11px] text-risk-high">
                          {ev.reason}
                        </p>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ol>
          )}
        </section>
      </div>

      {/* Completed summary & links */}
      {state.runStatus === "completed" && state.runId ? (
        <section
          aria-label="Run result summary"
          className="flex flex-wrap items-center justify-between gap-3 rounded-panel border border-line bg-surface px-4 py-2.5"
        >
          <div className="flex flex-wrap items-center gap-4 type-meta">
            <span className="inline-flex items-center gap-1.5 font-medium text-ink">
              <CheckCircle2
                className={`h-4 w-4 ${state.gateDecision === "rejected" ? "text-risk-medium" : "text-ok"}`}
                strokeWidth={1.5}
              />
              {state.gateDecision === "rejected"
                ? `Candidate rejected${activeProdVersion ? ` · ${activeProdVersion} stays live` : ""}`
                : "Cycle complete"}
            </span>
            <span className="tabular-nums text-ink-muted">
              Scored: <strong className="text-ink">{formatCount(summary.scoredCount)}</strong>
            </span>
            <span className="tabular-nums text-ink-muted">
              Blocked: <strong className="text-ink">{formatCount(summary.blockedCount)}</strong>
            </span>
            <span className="tabular-nums text-ink-muted">
              Hints: <strong className="text-ink">{formatCount(summary.hintsReleasedCount)}</strong>
            </span>
            {summary.roundsCompleted != null ? (
              <span className="tabular-nums text-ink-muted">
                Rounds: <strong className="text-ink">{formatCount(summary.roundsCompleted)}</strong>
              </span>
            ) : null}
            <span className="text-ink-muted">
              Gate:{" "}
              <strong className="text-ink">
                {summary.gateDecision ?? "Not available"}
              </strong>
            </span>
            {summary.modelVersion ? (
              <span className="text-ink-muted">
                Candidate: <span className="font-mono-token text-ink">{summary.modelVersion}</span>
              </span>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center gap-3 type-meta font-medium">
            <Link
              to={
                summary.firstAuditSeq != null
                  ? `/privacy?tab=audit&run_id=${encodeURIComponent(state.runId)}&seq=${summary.firstAuditSeq}`
                  : `/privacy?tab=audit&run_id=${encodeURIComponent(state.runId)}`
              }
              className="text-accent hover:underline"
            >
              Audit log
            </Link>
            <Link to="/models" className="text-accent hover:underline">
              Models
            </Link>
            <Link to="/alerts" className="text-accent hover:underline">
              Alerts
            </Link>
          </div>
        </section>
      ) : null}
    </div>
  );
}
