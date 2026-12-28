"""Artifact discovery, mtime-based caching, strict validation, and safe reads."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal, Optional, Sequence

from pydantic import BaseModel, ValidationError

from backend.api.settings import ApiSettings

logger = logging.getLogger("finshield.api.sources")

ArtifactKind = Literal["live", "mock", "unavailable"]


@dataclass(frozen=True)
class LoadedSource:
    """Result of resolving a logical artifact through experiments -> mock -> fixture."""

    artifact_key: str
    status: ArtifactKind
    payload: Optional[Any]
    notes: tuple[str, ...]
    generated_at: datetime
    run_id: Optional[str] = None
    model_version: Optional[str] = None
    seeds: tuple[int, ...] = ()


@dataclass(frozen=True)
class _CacheEntry:
    mtime_ns: int
    size: int
    parsed: Any
    generated_at: datetime


class ArtifactSourceManager:
    """Discovers and caches artifacts without ever crashing on missing/corrupt files."""

    def __init__(self, settings: ApiSettings) -> None:
        self._settings = settings
        self._cache: dict[str, _CacheEntry] = {}

    @property
    def settings(self) -> ApiSettings:
        return self._settings

    def _read_json_cached(self, path: Path) -> Any:
        stat = path.stat()
        if stat.st_size == 0:
            raise ValueError("Artifact file is empty (0 bytes).")
        key = str(path.resolve())
        cached = self._cache.get(key)
        if cached is not None and cached.mtime_ns == stat.st_mtime_ns and cached.size == stat.st_size:
            return cached.parsed

        raw_text = path.read_text(encoding="utf-8")
        if not raw_text.strip():
            raise ValueError("Artifact file contains only whitespace.")
        parsed = json.loads(raw_text)
        if not isinstance(parsed, (dict, list)):
            raise ValueError("Artifact JSON root must be an object or array.")
        gen_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        self._cache[key] = _CacheEntry(
            mtime_ns=stat.st_mtime_ns,
            size=stat.st_size,
            parsed=parsed,
            generated_at=gen_at,
        )
        return parsed

    def _extract_provenance(
        self,
        raw: Any,
        fallback_dt: datetime,
    ) -> tuple[datetime, Optional[str], Optional[str], tuple[int, ...]]:
        if not isinstance(raw, dict):
            return fallback_dt, None, None, ()
        gen_at = fallback_dt
        ts = raw.get("timestamp") or raw.get("generated_at")
        if isinstance(ts, str):
            try:
                gen_at = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            except ValueError:
                gen_at = fallback_dt
        run_id = raw.get("run_id") or raw.get("latest_federated_job_id")
        model_ver = raw.get("active_global_model_version") or raw.get("active_version")
        seeds: tuple[int, ...] = ()
        if isinstance(raw.get("seed"), int):
            seeds = (int(raw["seed"]),)
        elif isinstance(raw.get("seeds"), list):
            seeds = tuple(int(s) for s in raw["seeds"] if isinstance(s, int))
        return (
            gen_at,
            str(run_id) if isinstance(run_id, str) else None,
            str(model_ver) if isinstance(model_ver, str) else None,
            seeds,
        )

    def _try_load_file(
        self,
        artifact_key: str,
        path: Path,
        kind: Literal["live", "mock"],
        validator: Optional[type[BaseModel]] = None,
    ) -> LoadedSource:
        try:
            raw = self._read_json_cached(path)
            if validator is not None:
                validator.model_validate(raw)
            mtime_dt = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
            gen_at, run_id, model_ver, seeds = self._extract_provenance(raw, mtime_dt)
            effective_kind: Literal["live", "mock"] = kind
            if isinstance(raw, dict) and raw.get("is_mock") is True:
                effective_kind = "mock"
            notes = ()
            if effective_kind == "mock":
                notes = (f"Serving sample/mock artifact for {artifact_key}; live run output is not available.",)
            return LoadedSource(
                artifact_key=artifact_key,
                status=effective_kind,
                payload=raw,
                notes=notes,
                generated_at=gen_at,
                run_id=run_id,
                model_version=model_ver,
                seeds=seeds,
            )
        except (OSError, ValueError, json.JSONDecodeError, ValidationError) as exc:
            logger.warning("Failed to load %s artifact '%s': %s", kind, artifact_key, exc)
            return LoadedSource(
                artifact_key=artifact_key,
                status="unavailable",
                payload=None,
                notes=(f"Artifact '{artifact_key}' is invalid or unreadable; verify pipeline output and retry.",),
                generated_at=datetime.now(timezone.utc),
            )

    def load_json_artifact(
        self,
        artifact_key: str,
        real_filenames: Sequence[str],
        mock_filenames: Sequence[str] = (),
        validator: Optional[type[BaseModel]] = None,
        fixture_provider: Optional[Callable[[], Any]] = None,
        extra_real_validator: Optional[Callable[[Any], None]] = None,
    ) -> LoadedSource:
        """Load JSON artifact in order: experiments -> mock -> fixture.

        If a real experiment file exists on disk and is corrupt/empty/invalid, return
        status='unavailable' rather than silently falling back to mock data.
        """
        exp_dir = self._settings.experiments_dir
        mock_dir = self._settings.mock_dir

        for name in real_filenames:
            candidate = exp_dir / name
            if candidate.exists():
                loaded = self._try_load_file(artifact_key, candidate, "live", validator=validator)
                if loaded.status == "unavailable":
                    return loaded
                if extra_real_validator is not None:
                    try:
                        extra_real_validator(loaded.payload)
                    except ValueError as exc:
                        logger.warning("Custom validation failed for '%s': %s", artifact_key, exc)
                        return LoadedSource(
                            artifact_key=artifact_key,
                            status="unavailable",
                            payload=None,
                            notes=(f"Artifact '{artifact_key}' failed validation checks.",),
                            generated_at=datetime.now(timezone.utc),
                        )
                return loaded

        if not self._settings.prefer_coherent_fixtures:
            for name in mock_filenames:
                candidate = mock_dir / name
                if candidate.exists():
                    return self._try_load_file(artifact_key, candidate, "mock", validator=validator)

        if self._settings.use_fixtures and fixture_provider is not None:
            payload = fixture_provider()
            return LoadedSource(
                artifact_key=artifact_key,
                status="mock",
                payload=payload,
                notes=(f"Serving coherent built-in sample fixture for '{artifact_key}' (no experiment artifact present).",),
                generated_at=datetime(2022, 9, 8, 12, 0, tzinfo=timezone.utc),
                seeds=(42,),
            )

        return LoadedSource(
            artifact_key=artifact_key,
            status="unavailable",
            payload=None,
            notes=(f"Not available. The {artifact_key} run has not produced results yet.",),
            generated_at=datetime.now(timezone.utc),
        )

    def load_audit_events(
        self,
        fixture_provider: Optional[Callable[[], list[dict[str, Any]]]] = None,
    ) -> LoadedSource:
        """Load JSONL events from SecurityAuditor log or fall back to sample audit fixture."""
        log_path = self._settings.audit_log_path
        if log_path.exists():
            try:
                stat = log_path.stat()
                if stat.st_size == 0:
                    raise ValueError("Audit log file is empty.")
                key = f"jsonl::{log_path.resolve()}"
                cached = self._cache.get(key)
                if cached is not None and cached.mtime_ns == stat.st_mtime_ns and cached.size == stat.st_size:
                    events = cached.parsed
                else:
                    events = []
                    for line in log_path.read_text(encoding="utf-8").splitlines():
                        if line.strip():
                            rec = json.loads(line)
                            if not isinstance(rec, dict):
                                raise ValueError("Audit log line must be a JSON object.")
                            events.append(rec)
                    self._cache[key] = _CacheEntry(
                        mtime_ns=stat.st_mtime_ns,
                        size=stat.st_size,
                        parsed=events,
                        generated_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
                    )
                if (
                    self._settings.use_fixtures
                    and fixture_provider is not None
                    and events
                    and all(str(e.get("message_type", "")) == "UI_TRIAGE" for e in events)
                ):
                    return LoadedSource(
                        artifact_key="audit_log",
                        status="mixed",
                        payload=[*fixture_provider(), *events],
                        notes=(
                            "Sample security audit events combined with live UI triage audit entries.",
                        ),
                        generated_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
                        seeds=(42,),
                    )
                return LoadedSource(
                    artifact_key="audit_log",
                    status="live",
                    payload=events,
                    notes=(),
                    generated_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
                )
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                logger.warning("Failed to read audit log: %s", exc)
                return LoadedSource(
                    artifact_key="audit_log",
                    status="unavailable",
                    payload=None,
                    notes=("Audit log exists but is unreadable or contains invalid JSONL.",),
                    generated_at=datetime.now(timezone.utc),
                )

        if self._settings.use_fixtures and fixture_provider is not None:
            return LoadedSource(
                artifact_key="audit_log",
                status="mock",
                payload=fixture_provider(),
                notes=("Serving coherent built-in sample audit events (no audit.log present yet).",),
                generated_at=datetime(2022, 9, 8, 12, 0, tzinfo=timezone.utc),
                seeds=(42,),
            )

        return LoadedSource(
            artifact_key="audit_log",
            status="unavailable",
            payload=None,
            notes=("Not available. No security audit log has been generated yet.",),
            generated_at=datetime.now(timezone.utc),
        )

    def read_parquet_bounded(
        self,
        path: Path,
        columns: Sequence[str],
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Read selected columns up to limit rows from a Parquet artifact without loading raw datasets."""
        if not path.is_file():
            return []
        try:
            import pyarrow.parquet as pq

            pf = pq.ParquetFile(path)
            available = set(pf.schema_arrow.names)
            selected = [c for c in columns if c in available]
            if not selected:
                return []
            rows: list[dict[str, Any]] = []
            for batch in pf.iter_batches(batch_size=min(limit, 512), columns=selected):
                rows.extend(batch.to_pylist())
                if len(rows) >= limit:
                    break
            return rows[:limit]
        except Exception as exc:
            logger.warning("Failed to read parquet bounded (%s): %s", path.name, exc)
            return []
