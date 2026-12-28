"""Shared helper utilities for FinShield API adapters (never default missing scores to 0)."""

from __future__ import annotations

import math
from typing import Any, Literal, Optional, Sequence

from backend.api.models.responses import RiskBand, SourceStatus


def opt_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        val = float(value)
        return val if math.isfinite(val) else None
    try:
        val = float(value)
        return val if math.isfinite(val) else None
    except (TypeError, ValueError):
        return None


def opt_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def opt_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def normalize_risk_band(value: Any, fused_score: Optional[float] = None) -> RiskBand:
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("high", "critical"):
            return "high"
        if v == "medium":
            return "medium"
        if v == "low":
            return "low"
    if fused_score is not None:
        if fused_score >= 0.75:
            return "high"
        if fused_score >= 0.45:
            return "medium"
    return "low"


def bank_count_from_band(band: Any) -> Optional[int]:
    if isinstance(band, int) and not isinstance(band, bool):
        return band
    if not isinstance(band, str):
        return None
    b = band.strip().lower()
    if b in ("3_plus_banks", "3_banks", "4_banks"):
        return 3
    if b in ("2_banks",):
        return 2
    if b in ("1_bank", "single_bank"):
        return 1
    return None


def combine_sources(statuses: Sequence[SourceStatus]) -> SourceStatus:
    unique = set(statuses)
    if not unique or unique == {"unavailable"}:
        return "unavailable"
    non_unavail = unique - {"unavailable"}
    if len(non_unavail) > 1:
        return "mixed"
    if "unavailable" in unique and non_unavail:
        return "mixed"
    return next(iter(non_unavail))
