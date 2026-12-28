"""Single-active-run demo coordinator wrapping backend.orchestrator.demo_trigger."""

from __future__ import annotations

import asyncio
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from backend.api.deps import ApiError, Scope
from backend.api.models.responses import DemoEvent, DemoRunStartData, DemoRunStateData
from backend.mlops.model_registry import ModelRegistry

try:
    from backend.orchestrator.demo_trigger import DemoCycleResult, run_demo_cycle
except ImportError:  # pragma: no cover
    DemoCycleResult = Any  # type: ignore[misc,assignment]
    run_demo_cycle = None  # type: ignore[assignment]


@dataclass
class _RunRecord:
    run_id: str
    status: str  # "running" | "completed" | "failed"
    source: str  # "live" | "mock"
    started_at: datetime
    completed_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    gate_decision: Optional[str] = None
    model_version: Optional[str] = None
    new_weights_checksum: Optional[str] = None
    production_alias_untouched: bool = True
    events: list[DemoEvent] = field(default_factory=list)
    raw_audit_entries: list[dict[str, Any]] = field(default_factory=list)
    done_event: threading.Event = field(default_factory=threading.Event)


def filter_demo_events_for_scope(events: list[DemoEvent], scope: Scope) -> list[DemoEvent]:
    """Filter DemoEvents by caller Scope (bank roles see only own lane + bank-neutral global steps)."""
    if scope.can_view_all_demo_lanes:
        return list(events)
    return [ev for ev in events if ev.bank is None or ev.bank == scope.bank_id]


def _build_fixture_events(run_id: str, start_seq: int = 2) -> tuple[list[DemoEvent], list[dict[str, Any]]]:
    now = datetime.now(timezone.utc)
    spec = [
        ("local_score", "passed", "bank_A", "Scored inside Bank A", "Local XGBoost and Global MLP scored sample batch.", None, "LOCAL_BATCH_SCORED", 0, {"scored": 1}),
        ("local_score", "passed", "bank_B", "Scored inside Bank B", "Local XGBoost and Global MLP scored sample batch.", None, "LOCAL_BATCH_SCORED", 0, {"scored": 1}),
        ("gate1", "blocked", "bank_A", "Blocked before leaving Bank A", "Raw account field rejected at egress firewall.", "M4", "FORBIDDEN_FIELD", 512, {"bytes": 512}),
        ("gate1", "passed", "bank_B", "Passed Gate 1 at Bank B", "Allow-listed M3 batch exited Bank B.", "M3", "ACCEPTED", 384, {"bytes": 384}),
        ("gate2", "passed", "bank_B", "Accepted at server ingress", "Verified signature and nonce for Bank B edges.", "M3", "ACCEPTED", 384, {"bytes": 384}),
        ("graph", "passed", None, "Updated Channel B token graph", "Server linked tokens reported across participating banks.", "M3", "GRAPH_INGESTED", 384, {"bank_count": 2}),
        ("hint", "passed", "bank_A", "Also flagged at another bank", "Released k>=2 hint for corroborated token.", "M6", "K_THRESHOLD_RELEASED", 256, {"bank_count": 2}),
        ("fedavg", "passed", None, "Aggregated round updates", "Sample-weighted FedAvg updated Global MLP candidate.", "M2", "FEDAVG_AGGREGATED", 1024, {"rounds_completed": 2, "banks_count": 4}),
        ("promotion_gate", "passed", None, "Promotion gate check passed", "Validation checks met thresholds in sample replay.", None, "PROMOTION_APPROVED", 0, {"passed_checks": 8, "total_checks": 8}),
        ("deploy", "passed", None, "Demo cycle completed (sample replay)", "Production alias remained untouched.", "M1", "ISOLATED_CYCLE_COMPLETE", 0, {"verified_banks": 4}),
    ]
    events: list[DemoEvent] = []
    audit_entries: list[dict[str, Any]] = []
    for offset, (stage, status, bank, title, detail, mtype, reason, b_count, counts) in enumerate(spec):
        ev_at = now + timedelta(milliseconds=offset * 50)
        audit_seq = offset + 1
        audit_entries.append(
            {
                "seq": audit_seq,
                "at": ev_at.isoformat(),
                "sender_bank_id": bank or "server",
                "message_type": mtype or "LIFECYCLE",
                "gate": "1" if stage == "gate1" else ("2" if stage == "gate2" else "none"),
                "outcome": "blocked" if status == "blocked" else "passed",
                "reason_code": reason,
                "reason_text": detail,
                "signature": "valid" if stage == "gate2" else "not_checked",
                "payload_bytes": b_count,
            }
        )
        events.append(
            DemoEvent(
                run_id=run_id,
                seq=start_seq + offset,
                stage=stage,  # type: ignore[arg-type]
                status=status,  # type: ignore[arg-type]
                bank=bank,
                title=title,
                detail=detail,
                message_type=mtype,
                reason=reason,
                bytes=b_count if b_count > 0 else None,
                audit_seq=audit_seq,
                counts=counts,
                measured_ms=None,
                source="mock",
                at=ev_at,
            )
        )
    return events, audit_entries


def convert_cycle_result_to_events(
    run_id: str,
    result: DemoCycleResult,
    start_seq: int = 2,
) -> tuple[list[DemoEvent], list[dict[str, Any]]]:
    """Convert DemoCycleResult into ordered per-lane DemoEvents + matching metadata-only audit entries."""
    events: list[DemoEvent] = []
    audit_entries: list[dict[str, Any]] = []
    seq = start_seq

    def _push_audit(
        *,
        bank: Optional[str],
        message_type: str,
        gate: str,
        outcome: str,
        reason_code: str,
        reason_text: str,
        signature: str = "not_checked",
        payload_bytes: int = 0,
        at: Optional[datetime] = None,
    ) -> int:
        aseq = len(audit_entries) + 1
        audit_entries.append(
            {
                "seq": aseq,
                "at": (at or datetime.now(timezone.utc)).isoformat(),
                "sender_bank_id": bank or "server",
                "message_type": message_type,
                "gate": gate,
                "outcome": outcome,
                "reason_code": reason_code,
                "reason_text": reason_text,
                "signature": signature,
                "payload_bytes": int(payload_bytes or 0),
            }
        )
        return aseq

    def _add(
        stage: str,
        status: str,
        bank: Optional[str],
        title: str,
        detail: str,
        *,
        message_type: Optional[str] = None,
        reason: Optional[str] = None,
        payload_bytes: Optional[int] = None,
        audit_seq: Optional[int] = None,
        counts: Optional[dict[str, int]] = None,
        measured_ms: Optional[float] = None,
    ) -> None:
        nonlocal seq
        events.append(
            DemoEvent(
                run_id=run_id,
                seq=seq,
                stage=stage,  # type: ignore[arg-type]
                status=status,  # type: ignore[arg-type]
                bank=bank,
                title=title,
                detail=detail,
                message_type=message_type,
                reason=reason,
                bytes=payload_bytes,
                audit_seq=audit_seq,
                counts=counts or {},
                measured_ms=measured_ms,
                source="live",
                at=datetime.now(timezone.utc),
            )
        )
        seq += 1

    # Convert real audit entries & rejections into per-bank lane events
    seen_local: set[str] = set()
    channel_b_banks: set[str] = set()
    fedavg_banks: set[str] = set()
    for entry in result.audit_entries:
        bank = entry.get("sender_bank_id")
        gate = str(entry.get("gate", "")).lower()
        outcome = str(entry.get("outcome", "")).lower()
        mtype = str(entry.get("message_type") or "message")
        rule = entry.get("rule_violated")
        payload_bytes = int(entry.get("payload_bytes", 0) or 0)

        if bank in ("bank_A", "bank_B", "bank_C", "bank_D") and bank not in seen_local:
            seen_local.add(bank)
            local_aseq = _push_audit(
                bank=bank,
                message_type="LOCAL",
                gate="none",
                outcome="passed",
                reason_code="LOCAL_BATCH_SCORED",
                reason_text=f"Local runtime inside {bank} scored batch.",
            )
            _add(
                "local_score",
                "passed",
                bank,
                f"Scored inside {bank}",
                "Bank runtime processed batch and prepared outbound messages.",
                reason="LOCAL_BATCH_SCORED",
                audit_seq=local_aseq,
                counts={"scored": 1},
            )

        if "egress" in gate:
            norm_outcome = "blocked" if outcome == "rejected" else "passed"
            reason_code = str(rule or "ACCEPTED")
            detail_text = (
                f"Gate 1 rejected {mtype}: {reason_code}."
                if norm_outcome == "blocked"
                else f"Allow-listed {mtype} exited {bank}."
            )
            aseq = _push_audit(
                bank=bank,
                message_type=mtype,
                gate="1",
                outcome=norm_outcome,
                reason_code=reason_code,
                reason_text=detail_text,
                payload_bytes=payload_bytes,
            )
            _add(
                "gate1",
                norm_outcome,
                bank,
                f"Blocked before leaving {bank or 'bank'}"
                if norm_outcome == "blocked"
                else f"Passed Gate 1 at {bank or 'bank'}",
                detail_text,
                message_type=mtype,
                reason=reason_code,
                payload_bytes=payload_bytes,
                audit_seq=aseq,
                counts={"bytes": payload_bytes},
            )
        elif "ingress" in gate:
            norm_outcome = "blocked" if outcome == "rejected" else "passed"
            reason_code = str(rule or "ACCEPTED")
            detail_text = f"Server ingress check for {bank}: {rule or 'signature and nonce valid'}."
            aseq = _push_audit(
                bank=bank,
                message_type=mtype,
                gate="2",
                outcome=norm_outcome,
                reason_code=reason_code,
                reason_text=detail_text,
                signature="invalid" if reason_code == "INVALID_SIGNATURE" else "valid",
                payload_bytes=payload_bytes,
            )
            _add(
                "gate2",
                norm_outcome,
                bank,
                f"Gate 2 {'blocked' if norm_outcome == 'blocked' else 'verified'} {mtype}",
                detail_text,
                message_type=mtype,
                reason=reason_code,
                payload_bytes=payload_bytes,
                audit_seq=aseq,
                counts={"bytes": payload_bytes},
            )
            if norm_outcome == "passed" and mtype == "M2" and bank in ("bank_A", "bank_B", "bank_C", "bank_D"):
                fedavg_banks.add(bank)
            if norm_outcome == "passed" and mtype in ("M3", "M4"):
                if bank in ("bank_A", "bank_B", "bank_C", "bank_D"):
                    channel_b_banks.add(bank)

    if channel_b_banks:
        g_aseq = _push_audit(
            bank="server",
            message_type="M3",
            gate="none",
            outcome="passed",
            reason_code="GRAPH_INGESTED",
            reason_text=f"Server linked tokens across {len(channel_b_banks)} banks.",
        )
        _add(
            "graph",
            "passed",
            None,
            "Updated Channel B token graph",
            f"Ingested token sketches reported by {len(channel_b_banks)} banks.",
            message_type="M3",
            reason="GRAPH_INGESTED",
            audit_seq=g_aseq,
            counts={"bank_count": len(channel_b_banks)},
        )

    hint_status = "passed" if result.k_release_status == "RELEASED" else "held"
    hint_reason = str(result.k_release_status or ("K_THRESHOLD_RELEASED" if hint_status == "passed" else "HELD_INSUFFICIENT_CORROBORATION"))
    hint_detail = f"Release gate returned {result.k_release_status} (band={result.corroboration_band})."
    hint_aseq = _push_audit(
        bank="bank_A",
        message_type="M6",
        gate="none",
        outcome="passed" if hint_status == "passed" else "info",
        reason_code=hint_reason,
        reason_text=hint_detail,
    )
    _add(
        "hint",
        hint_status,
        "bank_A",
        "Also flagged at another bank" if hint_status == "passed" else "Held: only 1 bank has reported this",
        hint_detail,
        message_type="M6",
        reason=hint_reason,
        audit_seq=hint_aseq,
        counts={"bank_count": len(channel_b_banks)} if channel_b_banks else {},
    )

    fedavg_detail = f"Aggregated candidate weights (sha256={result.new_weights_checksum[:12]}...)."
    fedavg_aseq = _push_audit(
        bank="server",
        message_type="M2",
        gate="none",
        outcome="passed",
        reason_code="FEDAVG_AGGREGATED",
        reason_text=fedavg_detail,
    )
    _add(
        "fedavg",
        "passed",
        None,
        f"Completed {result.rounds_completed} FedAvg rounds",
        fedavg_detail,
        message_type="M2",
        reason="FEDAVG_AGGREGATED",
        audit_seq=fedavg_aseq,
        counts={
            "rounds_completed": int(result.rounds_completed),
            "banks_count": len(fedavg_banks) if fedavg_banks else len(seen_local),
        },
    )

    passed_checks = sum(1 for c in result.gate_checks_summary if c.get("passed"))
    gate_passed = result.gate_decision == "approved"
    gate_reason = "PROMOTION_APPROVED" if gate_passed else "PROMOTION_GATE_REJECTED"
    gate_detail = f"{passed_checks} of {len(result.gate_checks_summary)} validation gate checks passed."
    gate_aseq = _push_audit(
        bank="server",
        message_type="LIFECYCLE",
        gate="none",
        outcome="passed" if gate_passed else "blocked",
        reason_code=gate_reason,
        reason_text=gate_detail,
    )
    _add(
        "promotion_gate",
        "passed" if gate_passed else "blocked",
        None,
        f"Promotion gate decision: {result.gate_decision}",
        gate_detail,
        reason=gate_reason,
        audit_seq=gate_aseq,
        counts={"passed_checks": passed_checks, "total_checks": len(result.gate_checks_summary)},
    )

    deploy_detail = (
        "Production registry alias untouched."
        if result.production_alias_untouched
        else "Registry alias changed."
    )
    deploy_aseq = _push_audit(
        bank="server",
        message_type="M1",
        gate="none",
        outcome="passed",
        reason_code="ISOLATED_CYCLE_COMPLETE",
        reason_text=deploy_detail,
    )
    _add(
        "deploy",
        "passed",
        None,
        "Live cycle finished (isolated namespace)",
        deploy_detail,
        message_type="M1",
        reason="ISOLATED_CYCLE_COMPLETE",
        audit_seq=deploy_aseq,
        counts={"verified_banks": len(seen_local)} if seen_local else {},
        measured_ms=round(float(result.duration_seconds) * 1000.0, 2),
    )
    return events, audit_entries


class DemoRunner:
    """Thread-safe manager allowing at most one active demo run at a time."""

    def __init__(
        self,
        *,
        mlruns_dir: Path,
        timeout_seconds: float = 60.0,
        trigger_fn: Optional[Callable[..., DemoCycleResult]] = None,
    ) -> None:
        self._mlruns_dir = mlruns_dir
        self._timeout_seconds = timeout_seconds
        self._trigger_fn = trigger_fn if trigger_fn is not None else run_demo_cycle
        self._lock = threading.Lock()
        self._runs: dict[str, _RunRecord] = {}
        self._active_run_id: Optional[str] = None

    def start_run(self) -> DemoRunStartData:
        with self._lock:
            if self._active_run_id is not None:
                active = self._runs.get(self._active_run_id)
                if active is not None and active.status == "running":
                    raise ApiError(
                        status_code=409,
                        code="DEMO_RUN_ACTIVE",
                        message=f"A live demo run is already in progress ({self._active_run_id}).",
                        hint=f"Subscribe to /api/demo/runs/{self._active_run_id}/events or wait for completion.",
                    )
            run_id = f"run-{uuid.uuid4().hex[:10]}"
            source_mode = "live" if self._trigger_fn is not None else "mock"
            now = datetime.now(timezone.utc)
            initial_event = DemoEvent(
                run_id=run_id,
                seq=1,
                stage="local_score",
                status="running",
                bank=None,
                title="Starting isolated live cycle",
                detail="Initializing isolated FedAvg rounds and Channel B security gates.",
                counts={},
                measured_ms=None,
                source=source_mode,  # type: ignore[arg-type]
                at=now,
            )
            record = _RunRecord(
                run_id=run_id,
                status="running",
                source=source_mode,
                started_at=now,
                events=[initial_event],
            )
            self._runs[run_id] = record
            self._active_run_id = run_id

        thread = threading.Thread(target=self._execute_run, args=(run_id,), daemon=True)
        thread.start()
        return DemoRunStartData(
            run_id=run_id,
            status="running",
            source=source_mode,  # type: ignore[arg-type]
            events_url=f"/api/demo/runs/{run_id}/events",
        )

    def _execute_run(self, run_id: str) -> None:
        rec = self._runs[run_id]
        try:
            if self._trigger_fn is None:
                new_events, raw_audit = _build_fixture_events(run_id, start_seq=2)
                with self._lock:
                    rec.events.extend(new_events)
                    rec.raw_audit_entries.extend(raw_audit)
                    rec.status = "completed"
                    rec.completed_at = datetime.now(timezone.utc)
                    rec.gate_decision = "approved"
                    rec.model_version = "v0.3.0-smpl"
                    rec.production_alias_untouched = True
                return

            result_holder: dict[str, Any] = {}
            err_holder: list[BaseException] = []

            def _worker() -> None:
                try:
                    reg = None
                    if self._mlruns_dir.exists():
                        reg = ModelRegistry(tracking_uri=self._mlruns_dir)
                    result_holder["res"] = self._trigger_fn(production_registry=reg)
                except BaseException as exc:  # pragma: no cover
                    err_holder.append(exc)

            worker = threading.Thread(target=_worker, daemon=True)
            worker.start()
            worker.join(timeout=self._timeout_seconds)

            if worker.is_alive():
                raise TimeoutError(f"Live demo run exceeded {int(self._timeout_seconds)}s timeout.")
            if err_holder:
                raise err_holder[0]

            res: DemoCycleResult = result_holder["res"]
            converted, raw_audit = convert_cycle_result_to_events(run_id, res, start_seq=2)
            with self._lock:
                rec.events.extend(converted)
                rec.raw_audit_entries.extend(raw_audit)
                rec.status = "completed"
                rec.completed_at = datetime.now(timezone.utc)
                rec.duration_seconds = res.duration_seconds
                rec.gate_decision = res.gate_decision
                rec.model_version = f"v0.demo.{int(res.rounds_completed)}"
                rec.new_weights_checksum = res.new_weights_checksum
                rec.production_alias_untouched = res.production_alias_untouched
        except BaseException as exc:
            with self._lock:
                fail_seq = len(rec.events) + 1
                rec.events.append(
                    DemoEvent(
                        run_id=run_id,
                        seq=fail_seq,
                        stage="deploy",
                        status="failed",
                        bank=None,
                        title="Demo run failed",
                        detail=f"Execution stopped: {type(exc).__name__}",
                        counts={},
                        measured_ms=None,
                        source=rec.source,  # type: ignore[arg-type]
                        at=datetime.now(timezone.utc),
                    )
                )
                rec.status = "failed"
                rec.completed_at = datetime.now(timezone.utc)
        finally:
            with self._lock:
                if self._active_run_id == run_id:
                    self._active_run_id = None
                rec.done_event.set()

    def get_run_state(self, run_id: str, scope: Scope) -> DemoRunStateData:
        with self._lock:
            rec = self._runs.get(run_id)
            if rec is None:
                raise ApiError(
                    status_code=404,
                    code="DEMO_RUN_NOT_FOUND",
                    message=f"Demo run '{run_id}' was not found.",
                    hint="Start a new demo run with POST /api/demo/runs.",
                )
            scoped_events = filter_demo_events_for_scope(rec.events, scope)
            return DemoRunStateData(
                run_id=rec.run_id,
                status=rec.status,  # type: ignore[arg-type]
                source=rec.source,  # type: ignore[arg-type]
                started_at=rec.started_at,
                completed_at=rec.completed_at,
                duration_seconds=rec.duration_seconds,
                gate_decision=rec.gate_decision,
                model_version=rec.model_version,
                new_weights_checksum=rec.new_weights_checksum,
                production_alias_untouched=rec.production_alias_untouched,
                events=scoped_events,
            )

    def get_run_audit_events(self, run_id: str) -> tuple[str, datetime, list[dict[str, Any]]]:
        """Return raw metadata-only audit entries generated by a specific isolated demo run."""
        with self._lock:
            rec = self._runs.get(run_id)
            if rec is None:
                raise ApiError(
                    status_code=404,
                    code="DEMO_RUN_NOT_FOUND",
                    message=f"Demo run '{run_id}' was not found.",
                    hint="Start a new demo run with POST /api/demo/runs.",
                )
            return rec.source, rec.completed_at or rec.started_at, list(rec.raw_audit_entries)

    async def stream_events(
        self,
        run_id: str,
        scope: Scope,
        *,
        last_event_id: Optional[int] = None,
        heartbeat_seconds: float = 10.0,
    ):
        """Async generator yielding SSE frames with Last-Event-ID replay and heartbeats."""
        with self._lock:
            rec = self._runs.get(run_id)
        if rec is None:
            raise ApiError(
                status_code=404,
                code="DEMO_RUN_NOT_FOUND",
                message=f"Demo run '{run_id}' was not found.",
                hint="Start a new demo run with POST /api/demo/runs.",
            )

        cursor_seq = last_event_id if last_event_id is not None else 0
        last_heartbeat = asyncio.get_running_loop().time()

        while True:
            with self._lock:
                pending = [
                    ev for ev in filter_demo_events_for_scope(rec.events, scope) if ev.seq > cursor_seq
                ]
                is_done = rec.done_event.is_set()

            for ev in pending:
                cursor_seq = ev.seq
                payload = ev.model_dump_json()
                yield f"id: {ev.seq}\nevent: demo_event\ndata: {payload}\n\n"
                last_heartbeat = asyncio.get_running_loop().time()

            if is_done:
                with self._lock:
                    remaining = [
                        ev for ev in filter_demo_events_for_scope(rec.events, scope) if ev.seq > cursor_seq
                    ]
                if not remaining:
                    break

            now = asyncio.get_running_loop().time()
            if now - last_heartbeat >= heartbeat_seconds:
                yield ": heartbeat\n\n"
                last_heartbeat = now

            await asyncio.sleep(0.05)
