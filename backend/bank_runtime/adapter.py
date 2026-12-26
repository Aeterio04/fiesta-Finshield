"""Declarative YAML BankAdapter for canonical HI-Small & heterogeneous schemas (PRD 2.3 & 20.3)."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from backend.security.tokenizer import normalize_bank_id
from shared.interfaces.bank_adapter import BankAdapter

CANONICAL_COLUMNS: tuple[str, ...] = (
    "timestamp",
    "from_bank",
    "src_account",
    "to_bank",
    "dst_account",
    "amount_received",
    "receiving_currency",
    "amount_paid",
    "payment_currency",
    "payment_format",
    "is_laundering",
)


def _parse_timestamp(raw_ts: Any, formats: Sequence[str]) -> datetime:
    if isinstance(raw_ts, datetime):
        return raw_ts.replace(tzinfo=timezone.utc) if raw_ts.tzinfo is None else raw_ts.astimezone(timezone.utc)
    if not isinstance(raw_ts, str) or not raw_ts.strip():
        raise ValueError(f"Invalid timestamp value: {raw_ts!r}")
    text = raw_ts.strip()
    if text.endswith("Z"):
        text_iso = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text_iso)
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        except ValueError:
            pass
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(text)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError as exc:
        raise ValueError(f"Timestamp {raw_ts!r} did not match configured formats") from exc


class DeclarativeBankAdapter(BankAdapter):
    """Maps raw bank CSV/records into FinShield canonical local format via YAML spec."""

    def __init__(self, config_path: str | Path | None = None) -> None:
        self._spec: dict[str, Any] = {}
        if config_path is not None:
            self.load_mapping(str(config_path))

    def load_mapping(self, config_path: str) -> dict[str, Any]:
        """Load declarative YAML column/unit/UTC mapping specification."""
        raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
        if not isinstance(raw, Mapping):
            raise ValueError(f"Invalid adapter YAML spec: {config_path}")
        if raw.get("allow_silent_usd_conversion", False):
            raise ValueError("Silent USD conversion is forbidden by PRD 2.7")
        spec = dict(raw)
        col_map = spec.get("column_mapping", {})
        if any("usd" in str(v).lower() for v in col_map.values()):
            raise ValueError("Column mapping must not silently rename amounts to USD")
        self._spec = spec
        return dict(self._spec)

    def read_csv_rows(self, csv_path_or_text: str | Path, is_text: bool = False) -> list[dict[str, str]]:
        """Read CSV text/file positionally, asserting header and keeping all fields as strings."""
        if not self._spec:
            raise RuntimeError("Adapter mapping not loaded; call load_mapping() first")
        text = str(csv_path_or_text) if is_text else Path(csv_path_or_text).read_text(encoding="utf-8")
        reader = csv.reader(io.StringIO(text))
        try:
            header = next(reader)
        except StopIteration as exc:
            raise ValueError("Empty CSV input") from exc

        expected_header = self._spec.get("expected_raw_header")
        if expected_header is not None and header != list(expected_header):
            raise ValueError(f"Raw CSV header mismatch: expected {expected_header}, got {header}")

        pos_renames_raw = self._spec.get("positional_renames")
        if not pos_renames_raw:
            raise ValueError("positional_renames is required for duplicate-header CSV parsing")
        pos_renames = {int(k): str(v) for k, v in pos_renames_raw.items()}

        rows: list[dict[str, str]] = []
        for line_num, raw_row in enumerate(reader, start=2):
            if len(raw_row) != len(header):
                raise ValueError(f"Row {line_num} column count {len(raw_row)} != header count {len(header)}")
            record: dict[str, str] = {}
            for idx, val in enumerate(raw_row):
                col_name = pos_renames.get(idx, header[idx])
                record[col_name] = str(val)
            rows.append(record)
        return rows

    def to_canonical(self, raw_batch: Any) -> list[dict[str, Any]]:
        """Transform raw CSV path/text, sequence of row dicts, or pandas DataFrame to canonical dicts."""
        if not self._spec:
            raise RuntimeError("Adapter mapping not loaded; call load_mapping() first")

        if isinstance(raw_batch, Path):
            raw_rows = self.read_csv_rows(raw_batch, is_text=False)
        elif isinstance(raw_batch, str):
            raw_rows = self.read_csv_rows(raw_batch, is_text=("\n" in raw_batch or "," in raw_batch))
        elif hasattr(raw_batch, "columns") and hasattr(raw_batch, "itertuples"):
            # Handle DataFrame positionally if duplicate columns exist or via column_mapping
            cols = list(raw_batch.columns)
            pos_renames = {int(k): str(v) for k, v in self._spec.get("positional_renames", {}).items()}
            expected_header = self._spec.get("expected_raw_header")
            raw_rows = []
            use_pos = expected_header is not None and cols == list(expected_header)
            for row_tuple in raw_batch.itertuples(index=False, name=None):
                rec: dict[str, Any] = {}
                for idx, val in enumerate(row_tuple):
                    cname = pos_renames[idx] if (use_pos and idx in pos_renames) else str(cols[idx])
                    rec[cname] = val
                raw_rows.append(rec)
        elif isinstance(raw_batch, Sequence):
            raw_rows = [dict(r) for r in raw_batch]
        else:
            raise TypeError(f"Unsupported raw_batch type: {type(raw_batch).__name__}")

        col_map = {str(k): str(v) for k, v in self._spec.get("column_mapping", {}).items()}
        ts_formats = tuple(self._spec.get("timestamp_formats", ["%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M:%S"]))

        canonical_rows: list[dict[str, Any]] = []
        for row in raw_rows:
            mapped: dict[str, Any] = {}
            for src_key, val in row.items():
                dst_key = col_map.get(src_key, src_key)
                mapped[dst_key] = val

            # Preserve IDs strictly as strings; normalize bank IDs while leaving account strings unaltered
            raw_from_bank = mapped["from_bank"]
            raw_to_bank = mapped["to_bank"]
            raw_src_acct = mapped["src_account"]
            raw_dst_acct = mapped["dst_account"]
            if not isinstance(raw_from_bank, str) or not isinstance(raw_to_bank, str):
                raise TypeError("Bank IDs must be strings (never cast to integer)")
            if not isinstance(raw_src_acct, str) or not isinstance(raw_dst_acct, str):
                raise TypeError("Account IDs must be strings (never cast to integer)")

            canon = {
                "timestamp": _parse_timestamp(mapped["timestamp"], ts_formats),
                "from_bank": normalize_bank_id(raw_from_bank),
                "src_account": raw_src_acct,
                "to_bank": normalize_bank_id(raw_to_bank),
                "dst_account": raw_dst_acct,
                "raw_from_bank": raw_from_bank,
                "raw_to_bank": raw_to_bank,
                "amount_received": float(mapped["amount_received"]),
                "receiving_currency": str(mapped["receiving_currency"]).strip(),
                "amount_paid": float(mapped["amount_paid"]),
                "payment_currency": str(mapped["payment_currency"]).strip(),
                "payment_format": str(mapped["payment_format"]).strip(),
                "is_laundering": int(mapped["is_laundering"]),
            }
            canonical_rows.append(canon)
        return canonical_rows

    def validate_canonical(self, canonical_batch: Any) -> dict[str, Any]:
        """Verify canonical columns, types, non-negative amounts, and string IDs."""
        errors: list[str] = []
        if not isinstance(canonical_batch, Sequence):
            return {"valid": False, "row_count": 0, "errors": ["canonical_batch must be a sequence"]}

        for idx, row in enumerate(canonical_batch):
            missing = [c for c in CANONICAL_COLUMNS if c not in row]
            if missing:
                errors.append(f"Row {idx} missing canonical columns: {missing}")
                continue
            if not isinstance(row["timestamp"], datetime):
                errors.append(f"Row {idx} timestamp is not datetime")
            for id_col in ("from_bank", "src_account", "to_bank", "dst_account"):
                if not isinstance(row[id_col], str) or not row[id_col]:
                    errors.append(f"Row {idx} invalid string identifier in {id_col}")
            if float(row["amount_received"]) < 0 or float(row["amount_paid"]) < 0:
                errors.append(f"Row {idx} negative amount")
            if not row["receiving_currency"] or not row["payment_currency"]:
                errors.append(f"Row {idx} missing currency identifier")
            if row["is_laundering"] not in (0, 1):
                errors.append(f"Row {idx} invalid binary label {row['is_laundering']!r}")

        return {
            "valid": len(errors) == 0,
            "row_count": len(canonical_batch),
            "errors": errors,
        }
