"""Channel B k >= 2 corroboration release gate, query budgets & probing control (PRD 8.12 & 9.8)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Optional, Sequence

import fakeredis
import redis

from backend.graph.detectors import GraphPatternDetector
from backend.graph.graph_store import NetworkXGraphStore, parse_coarse_bucket_start
from shared.schemas.messages import CorroborationBand, M6CrossBankHint


class ReleaseGateDeniedError(PermissionError):
    """Raised when a Channel B hint request violates query budget, rate limit, or probing rules."""

    def __init__(self, reason_code: str, message: str) -> None:
        self.reason_code = reason_code
        super().__init__(f"[{reason_code}] {message}")


@dataclass(frozen=True)
class HintReleaseDecision:
    """Outcome for one requested token under the Channel B release gate."""

    token: str
    released: bool
    reason_code: str
    hint: Optional[M6CrossBankHint] = None


def _size_bucket(size: int) -> str:
    if size <= 1:
        return "singleton"
    if size <= 4:
        return "2_to_4"
    if size <= 10:
        return "5_to_10"
    return "gt_10"


def _score_band(score: float) -> str:
    if score >= 0.75:
        return "high"
    if score >= 0.4:
        return "medium"
    return "low"


class ChannelBReleaseGate:
    """Enforces k >= 2 distinct-bank corroboration, recipient scope, TTL, budgets, probing & stable cache."""

    def __init__(
        self,
        graph_store: NetworkXGraphStore,
        detector: Optional[GraphPatternDetector] = None,
        k_threshold: int = 2,
        hint_version: str = "v1.0.0",
        max_queries_per_period: int = 100,
        max_queries_per_window: int = 20,
        rate_window_seconds: int = 60,
        probing_threshold: int = 3,
        redis_client: Optional[Any] = None,
        redis_url: Optional[str] = None,
        namespace: str = "finshield:release_gate",
    ) -> None:
        if k_threshold < 2:
            raise ValueError("k_threshold must be >= 2 per PRD 8.12")
        self._store = graph_store
        self._detector = detector or GraphPatternDetector()
        self._k_threshold = k_threshold
        self._hint_version = hint_version
        self._max_queries_per_period = max_queries_per_period
        self._max_queries_per_window = max_queries_per_window
        self._rate_window_seconds = rate_window_seconds
        self._probing_threshold = probing_threshold
        self._namespace = namespace
        self._using_fakeredis = False
        self._audit_decisions: list[dict[str, Any]] = []

        if redis_client is not None:
            self._client = redis_client
        else:
            url = redis_url or os.environ.get("FINSHIELD_REDIS_URL")
            if url:
                try:
                    candidate = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=1)
                    candidate.ping()
                    self._client = candidate
                except Exception:
                    self._client = fakeredis.FakeRedis(decode_responses=True)
                    self._using_fakeredis = True
            else:
                self._client = fakeredis.FakeRedis(decode_responses=True)
                self._using_fakeredis = True

    @property
    def audit_decisions(self) -> list[dict[str, Any]]:
        return list(self._audit_decisions)

    def _record_audit(self, bank_id: str, token: str, released: bool, reason_code: str) -> None:
        self._audit_decisions.append(
            {
                "bank_id": bank_id,
                "token": token,
                "released": released,
                "reason_code": reason_code,
                "token_period_id": self._store.active_token_period_id,
            }
        )

    def _check_and_consume_budget(self, bank_id: str) -> None:
        period = self._store.active_token_period_id
        blocked_key = f"{self._namespace}:probing_blocked:{bank_id}:{period}"
        if self._client.get(blocked_key):
            raise ReleaseGateDeniedError(
                "PROBING_DETECTED_BLOCKED",
                f"Bank '{bank_id}' is blocked due to repeated out-of-scope token probing",
            )

        period_key = f"{self._namespace}:budget:{bank_id}:{period}"
        used = int(self._client.incr(period_key))
        if used > self._max_queries_per_period:
            raise ReleaseGateDeniedError(
                "QUERY_BUDGET_EXCEEDED",
                f"Bank '{bank_id}' exceeded period query budget ({self._max_queries_per_period})",
            )

        rate_key = f"{self._namespace}:rate:{bank_id}"
        rate_count = int(self._client.incr(rate_key))
        if rate_count == 1:
            self._client.expire(rate_key, self._rate_window_seconds)
        if rate_count > self._max_queries_per_window:
            raise ReleaseGateDeniedError(
                "RATE_LIMIT_EXCEEDED",
                f"Bank '{bank_id}' exceeded rate limit ({self._max_queries_per_window}/{self._rate_window_seconds}s)",
            )

    def _record_out_of_scope_probe(self, bank_id: str) -> None:
        period = self._store.active_token_period_id
        probe_key = f"{self._namespace}:probes:{bank_id}:{period}"
        count = int(self._client.incr(probe_key))
        if count >= self._probing_threshold:
            blocked_key = f"{self._namespace}:probing_blocked:{bank_id}:{period}"
            self._client.set(blocked_key, "1")

    def request_hints(
        self,
        requesting_bank_id: str,
        tokens: Sequence[str],
        current_bucket: str,
    ) -> list[HintReleaseDecision]:
        """Evaluate hint eligibility for requesting_bank_id under k >= 2, scope, expiry & cache."""
        # Evict expired flags/edges before release check
        self._store.expire_stale(current_bucket)
        period = self._store.active_token_period_id
        decisions: list[HintReleaseDecision] = []

        for token in tokens:
            self._check_and_consume_budget(requesting_bank_id)

            # 1. Recipient scope: bank must have submitted this token via M3 or M4
            if not self._store.has_submitted_token(requesting_bank_id, token):
                self._record_out_of_scope_probe(requesting_bank_id)
                self._record_audit(requesting_bank_id, token, False, "TOKEN_NOT_IN_SUBMITTED_SCOPE")
                decisions.append(
                    HintReleaseDecision(
                        token=token,
                        released=False,
                        reason_code="TOKEN_NOT_IN_SUBMITTED_SCOPE",
                    )
                )
                continue

            # 2. Check stable cached answer per (token, period) to resist differencing attacks
            cache_key = f"{self._namespace}:hint_cache:{period}:{token}"
            cached_raw = self._client.get(cache_key)
            if cached_raw is not None:
                cached_hint = M6CrossBankHint.model_validate_json(cached_raw)
                # Ensure cached hint itself has not expired at current_bucket
                if parse_coarse_bucket_start(cached_hint.expiry_bucket) > parse_coarse_bucket_start(current_bucket):
                    self._record_audit(requesting_bank_id, token, True, "RELEASED_CACHED")
                    decisions.append(
                        HintReleaseDecision(
                            token=token,
                            released=True,
                            reason_code="RELEASED_CACHED",
                            hint=cached_hint,
                        )
                    )
                    continue

            # 3. Corroboration threshold k >= 2 distinct authenticated banks
            corrob = self._store.get_token_corroboration(token)
            distinct_banks = int(corrob["distinct_bank_count"])
            if distinct_banks < self._k_threshold:
                code = "NO_ACTIVE_FLAGS" if distinct_banks == 0 else "INSUFFICIENT_CORROBORATION_K_LT_2"
                self._record_audit(requesting_bank_id, token, False, code)
                decisions.append(HintReleaseDecision(token=token, released=False, reason_code=code))
                continue

            # 4. Build M6 hint without exposing other banks' identities or exact contributor count
            comp_summary = self._store.get_component_summary(token)
            det_results = self._detector.detect_all(self._store)
            in_known_ring = bool(det_results["cycle"] or det_results["scatter_gather"] or det_results["gather_scatter"])
            pattern_types = sorted(
                {
                    *corrob["typologies"],
                    *[
                        k.upper()
                        for k, v in det_results.items()
                        if isinstance(v, list) and len(v) > 0
                    ],
                }
            )
            band = (
                CorroborationBand.THREE_PLUS_BANKS
                if distinct_banks >= 3
                else CorroborationBand.TWO_BANKS
            )
            comp_bank_band = "3_plus_banks" if comp_summary["component_bank_count"] >= 3 else "2_banks"
            raw_score = min(1.0, 0.35 * distinct_banks + (0.3 if in_known_ring else 0.0))

            hint = M6CrossBankHint(
                token=token,
                hint_version=self._hint_version,
                corroboration_band=band,
                seen_at_n_banks_band=comp_bank_band,
                component_size_bucket=_size_bucket(comp_summary["component_size"]),
                in_known_ring=in_known_ring,
                graph_detector_score_band=_score_band(raw_score),
                pattern_types=pattern_types,
                expiry_bucket=str(corrob["max_expiry_bucket"] or current_bucket),
            )
            # Cache stably for this (token, period)
            self._client.set(cache_key, hint.model_dump_json())
            self._record_audit(requesting_bank_id, token, True, "RELEASED_K_GE_2")
            decisions.append(
                HintReleaseDecision(
                    token=token,
                    released=True,
                    reason_code="RELEASED_K_GE_2",
                    hint=hint,
                )
            )
        return decisions
