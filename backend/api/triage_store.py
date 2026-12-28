"""Thread-safe atomic JSON triage persistence with account-number leak guard."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from backend.api.deps import ApiError, Scope
from backend.api.models.responses import TriageHistoryEntry, TriageStatus
from backend.security.auditor import SecurityAuditor

ACCOUNT_DIGIT_PATTERN = re.compile(r"\d{8,}")


class TriageStore:
    """Persists UI-only triage transitions atomically to artifacts/ui_state/triage.json."""

    def __init__(self, triage_path: Path, audit_log_path: Optional[Path] = None) -> None:
        self._path = triage_path
        self._audit_log_path = audit_log_path
        self._lock = threading.Lock()

    def _read_unlocked(self) -> dict[str, dict[str, Any]]:
        if not self._path.is_file():
            return {}
        try:
            raw = self._path.read_text(encoding="utf-8")
            if not raw.strip():
                return {}
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_atomic_unlocked(self, payload: dict[str, dict[str, Any]]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(payload, indent=2, sort_keys=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".triage_",
            suffix=".tmp",
            dir=str(self._path.parent),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(serialized)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self._path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def get_all(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return self._read_unlocked()

    def get_alert_triage(self, alert_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            return self._read_unlocked().get(alert_id)

    def update_triage(
        self,
        *,
        alert_id: str,
        bank_id: str,
        new_status: TriageStatus,
        note: Optional[str],
        scope: Scope,
        emit_audit: bool = False,
    ) -> tuple[TriageStatus, list[TriageHistoryEntry]]:
        cleaned_note: Optional[str] = None
        if note is not None:
            stripped = note.strip()
            if len(stripped) > 500:
                raise ApiError(
                    status_code=422,
                    code="TRIAGE_NOTE_TOO_LONG",
                    message="Triage note exceeds the 500-character limit.",
                    hint="Shorten the note to 500 characters or fewer.",
                )
            if ACCOUNT_DIGIT_PATTERN.search(stripped):
                raise ApiError(
                    status_code=422,
                    code="TRIAGE_NOTE_ACCOUNT_DIGITS",
                    message="Triage note rejected because it contains 8 or more consecutive digits.",
                    hint="Do not paste account numbers or raw identifiers into triage notes; reference tokens instead.",
                )
            cleaned_note = stripped if stripped else None

        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            state = self._read_unlocked()
            existing = state.get(alert_id) or {"status": "new", "history": []}
            prev_status = existing.get("status", "new")
            history_raw = list(existing.get("history") or [])
            history_raw.append(
                {
                    "status": new_status,
                    "changed_by_role": scope.role,
                    "changed_at": now_iso,
                    "note": cleaned_note,
                }
            )
            state[alert_id] = {
                "bank_id": bank_id,
                "status": new_status,
                "updated_at": now_iso,
                "history": history_raw,
            }
            self._write_atomic_unlocked(state)

        if emit_audit and self._audit_log_path is not None:
            try:
                auditor = SecurityAuditor(log_path=self._audit_log_path)
                auditor._append_record(  # noqa: SLF001
                    {
                        "event_id": str(uuid.uuid4()),
                        "timestamp": now_iso,
                        "gate": "none",
                        "outcome": "info",
                        "sender_bank_id": bank_id,
                        "message_type": "UI_TRIAGE",
                        "reason_code": "TRIAGE_STATUS_CHANGED",
                        "reason_text": f"Role {scope.role} moved alert triage from {prev_status} to {new_status}.",
                        "signature": "not_checked",
                        "payload_bytes": 0,
                        "operator_role": scope.role,
                        "alert_id": alert_id,
                    }
                )
            except Exception:
                # Triage state already committed; never fail request on optional audit sink error
                pass

        history_models = [
            TriageHistoryEntry(
                status=h["status"],
                changed_by_role=h["changed_by_role"],
                changed_at=datetime.fromisoformat(h["changed_at"]),
                note=h.get("note"),
            )
            for h in history_raw
        ]
        return new_status, history_models
