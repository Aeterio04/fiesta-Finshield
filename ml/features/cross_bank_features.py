"""Bank-local join of Channel B M6 cross-bank hints (PRD §5.5, §9.8–9.9).

Joins server-returned M6CrossBankHint records strictly inside the bank using the
bank-local token map. Raw account/entity IDs never leave the bank and are never
emitted in feature matrices, summaries, or logs.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import polars as pl

from shared.schemas.messages import CorroborationBand, M6CrossBankHint

# Exact approved cross-bank feature names from configs/feature_schema_v1.yaml
CROSS_BANK_FEATURE_COLUMNS: list[str] = [
    "seen_at_n_banks",
    "neighbour_risk_global",
    "component_size",
    "component_bank_count",
    "in_known_ring",
    "graph_detector_score",
]

_CORROBORATION_TO_BANK_COUNT: dict[str, float] = {
    CorroborationBand.TWO_BANKS.value: 2.0,
    CorroborationBand.THREE_PLUS_BANKS.value: 3.0,
}

_SCORE_BAND_MAP: dict[str, float] = {
    "none": 0.0,
    "low": 0.25,
    "medium": 0.55,
    "high": 0.80,
    "critical": 0.95,
}

_COMPONENT_BUCKET_MAP: dict[str, float] = {
    "1": 1.0,
    "2_to_5": 3.5,
    "2_5": 3.5,
    "6_to_15": 10.5,
    "6_15": 10.5,
    "16_to_50": 33.0,
    "16_50": 33.0,
    "51_plus": 64.0,
    "50_plus": 64.0,
}


def _parse_bank_count_band(band: str | None) -> float:
    """Convert coarse seen_at_n_banks_band / corroboration_band to conservative float."""
    if not band:
        return 0.0
    key = band.strip().lower()
    if key in _CORROBORATION_TO_BANK_COUNT:
        return _CORROBORATION_TO_BANK_COUNT[key]
    digits = re.findall(r"\d+", key)
    if digits:
        return float(max(int(d) for d in digits))
    return 0.0


def _parse_component_size_bucket(bucket: str | None) -> float:
    """Convert coarse component_size_bucket string into a deterministic numeric estimate."""
    if not bucket:
        return 0.0
    key = bucket.strip().lower()
    if key in _COMPONENT_BUCKET_MAP:
        return _COMPONENT_BUCKET_MAP[key]
    digits = [int(d) for d in re.findall(r"\d+", key)]
    if len(digits) == 2:
        return float(sum(digits) / 2.0)
    if len(digits) == 1:
        return float(digits[0])
    return 0.0


def _parse_score_band(band: str | None) -> float:
    """Convert coarse graph_detector_score_band string into [0.0, 1.0]."""
    if not band:
        return 0.0
    key = band.strip().lower()
    if key in _SCORE_BAND_MAP:
        return _SCORE_BAND_MAP[key]
    try:
        val = float(key)
        return float(min(max(val, 0.0), 1.0))
    except ValueError:
        return 0.0


def validate_m6_hint(hint: M6CrossBankHint | dict[str, Any]) -> M6CrossBankHint:
    """Fail-closed validation against the frozen M6CrossBankHint Pydantic schema."""
    if isinstance(hint, M6CrossBankHint):
        return hint
    return M6CrossBankHint.model_validate(hint)


def encode_m6_hint_to_features(hint: M6CrossBankHint | dict[str, Any]) -> dict[str, float]:
    """Encode a single validated M6 hint into the 6 approved cross-bank float features."""
    h = validate_m6_hint(hint)
    corr_count = _parse_bank_count_band(h.corroboration_band.value)
    seen_banks = max(corr_count, _parse_bank_count_band(h.seen_at_n_banks_band))
    comp_size = _parse_component_size_bucket(h.component_size_bucket)
    det_score = _parse_score_band(h.graph_detector_score_band)
    in_ring = 1.0 if h.in_known_ring else 0.0

    # Conservative risk summary derived strictly from approved coarse hint bands.
    corr_norm = min(seen_banks / 4.0, 1.0)
    neighbour_risk = float(np.clip(0.45 * det_score + 0.35 * corr_norm + 0.20 * in_ring, 0.0, 1.0))

    return {
        "seen_at_n_banks": float(seen_banks),
        "neighbour_risk_global": neighbour_risk,
        "component_size": float(comp_size),
        "component_bank_count": float(corr_count),
        "in_known_ring": in_ring,
        "graph_detector_score": float(det_score),
    }


def build_token_feature_lookup(hints: Iterable[M6CrossBankHint | dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Build token -> approved feature dict lookup, keeping element-wise max on duplicates."""
    lookup: dict[str, dict[str, float]] = {}
    for raw_hint in hints:
        h = validate_m6_hint(raw_hint)
        feats = encode_m6_hint_to_features(h)
        existing = lookup.get(h.token)
        if existing is None:
            lookup[h.token] = feats
        else:
            lookup[h.token] = {col: max(existing[col], feats[col]) for col in CROSS_BANK_FEATURE_COLUMNS}
    return lookup


def empty_cross_bank_features(raw_row_ids: pl.Series | np.ndarray | list[int]) -> pl.DataFrame:
    """Return all-zero neutral cross-bank features aligned to raw_row_id."""
    if isinstance(raw_row_ids, pl.Series):
        n = raw_row_ids.len()
        id_series = raw_row_ids.cast(pl.UInt64).alias("raw_row_id")
    else:
        arr = np.asarray(raw_row_ids, dtype=np.uint64).reshape(-1)
        n = int(arr.shape[0])
        id_series = pl.Series("raw_row_id", arr, dtype=pl.UInt64)

    data: dict[str, Any] = {"raw_row_id": id_series}
    for col in CROSS_BANK_FEATURE_COLUMNS:
        data[col] = np.zeros(n, dtype=np.float32)
    return pl.DataFrame(data)


def join_m6_hints_locally(
    local_tx_df: pl.DataFrame,
    hints: Iterable[M6CrossBankHint | dict[str, Any]],
    local_token_map: dict[str, str] | None = None,
    src_key_col: str = "src_entity_key",
    dst_key_col: str = "dst_entity_key",
    src_token_col: str = "src_token",
    dst_token_col: str = "dst_token",
    allowed_tokens: set[str] | None = None,
) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Locally join M6 cross-bank hints onto bank transactions using tokens only.

    For each transaction row:
      1. Resolve `src_token` / `dst_token` either directly from token columns or via the
         bank-private `local_token_map` (`entity_key -> token`).
      2. Enforce recipient-token scoping: ignore any hint whose token is not in `allowed_tokens`
         (defaults to the bank's own known tokens when `local_token_map` is provided).
      3. Combine source and destination hint features via element-wise max so the highest
         corroborated risk band propagates to the transaction row.

    Returns:
      - `pl.DataFrame` with columns `["raw_row_id", *CROSS_BANK_FEATURE_COLUMNS]` (no raw IDs).
      - Metadata dict containing aggregate match statistics (zero PII).
    """
    if "raw_row_id" not in local_tx_df.columns:
        raise ValueError("local_tx_df must contain 'raw_row_id'.")

    raw_row_ids = local_tx_df["raw_row_id"]
    n = local_tx_df.height
    if n == 0:
        return empty_cross_bank_features(raw_row_ids), {
            "total_rows": 0,
            "hints_received": 0,
            "hints_in_scope": 0,
            "hints_ignored_out_of_scope": 0,
            "rows_matched": 0,
            "match_rate": 0.0,
            "raw_ids_emitted": False,
        }

    hints_list = list(hints)
    if not hints_list:
        return empty_cross_bank_features(raw_row_ids), {
            "total_rows": n,
            "hints_received": 0,
            "hints_in_scope": 0,
            "hints_ignored_out_of_scope": 0,
            "rows_matched": 0,
            "match_rate": 0.0,
            "raw_ids_emitted": False,
        }

    raw_lookup = build_token_feature_lookup(hints_list)

    # Resolve source/destination tokens strictly locally.
    if src_token_col in local_tx_df.columns and dst_token_col in local_tx_df.columns:
        src_tokens = local_tx_df[src_token_col].to_list()
        dst_tokens = local_tx_df[dst_token_col].to_list()
    elif local_token_map is not None:
        if src_key_col not in local_tx_df.columns or dst_key_col not in local_tx_df.columns:
            raise ValueError(
                f"Expected token columns ({src_token_col}, {dst_token_col}) or "
                f"local key columns ({src_key_col}, {dst_key_col})."
            )
        src_tokens = [local_token_map.get(k) for k in local_tx_df[src_key_col].to_list()]
        dst_tokens = [local_token_map.get(k) for k in local_tx_df[dst_key_col].to_list()]
    else:
        raise ValueError(
            "Provide either pre-tokenized src_token/dst_token columns or local_token_map."
        )

    # Recipient-token scoping (PRD §8.12): only accept hints for tokens belonging to this bank.
    if allowed_tokens is None:
        if local_token_map is not None:
            scope_tokens = set(local_token_map.values())
        else:
            scope_tokens = {t for t in src_tokens if t is not None} | {t for t in dst_tokens if t is not None}
    else:
        scope_tokens = set(allowed_tokens)

    scoped_lookup = {tok: feats for tok, feats in raw_lookup.items() if tok in scope_tokens}
    ignored_count = len(raw_lookup) - len(scoped_lookup)

    # Vectorized-style array fill for deterministic float32 output.
    arrays: dict[str, np.ndarray] = {col: np.zeros(n, dtype=np.float32) for col in CROSS_BANK_FEATURE_COLUMNS}
    matched = 0
    for i in range(n):
        f_src = scoped_lookup.get(src_tokens[i]) if src_tokens[i] is not None else None
        f_dst = scoped_lookup.get(dst_tokens[i]) if dst_tokens[i] is not None else None
        if f_src is None and f_dst is None:
            continue
        matched += 1
        for col in CROSS_BANK_FEATURE_COLUMNS:
            v_src = f_src[col] if f_src is not None else 0.0
            v_dst = f_dst[col] if f_dst is not None else 0.0
            arrays[col][i] = np.float32(max(v_src, v_dst))

    out_data: dict[str, Any] = {"raw_row_id": raw_row_ids.cast(pl.UInt64).alias("raw_row_id")}
    for col in CROSS_BANK_FEATURE_COLUMNS:
        out_data[col] = arrays[col]

    out_df = pl.DataFrame(out_data)
    meta = {
        "total_rows": n,
        "hints_received": len(hints_list),
        "hints_in_scope": len(scoped_lookup),
        "hints_ignored_out_of_scope": int(ignored_count),
        "rows_matched": int(matched),
        "match_rate": float(matched / n),
        "feature_columns": list(CROSS_BANK_FEATURE_COLUMNS),
        "raw_ids_emitted": False,
    }
    return out_df, meta


def load_m6_hints_json(path: Path) -> list[M6CrossBankHint]:
    """Load and schema-validate a JSON file containing a list of M6CrossBankHint objects."""
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "hints" in payload:
        items = payload["hints"]
    elif isinstance(payload, list):
        items = payload
    else:
        raise ValueError(f"Unexpected M6 hints JSON structure in {path}")
    return [M6CrossBankHint.model_validate(item) for item in items]
