"""Abstract BankAdapter interface for heterogeneous per-bank schema mapping."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BankAdapter(ABC):
    """Maps a bank's local raw schema into the canonical FinShield local schema."""

    @abstractmethod
    def load_mapping(self, config_path: str) -> dict[str, Any]:
        """Load declarative YAML column/unit/FX/UTC mapping specification."""

    @abstractmethod
    def to_canonical(self, raw_batch: Any) -> Any:
        """Transform a local raw batch into canonical bank-local format."""

    @abstractmethod
    def validate_canonical(self, canonical_batch: Any) -> dict[str, Any]:
        """Verify canonical columns, types, and absence of malformed IDs/timestamps."""
