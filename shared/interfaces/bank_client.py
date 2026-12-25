"""Narrow BankClient RPC interface (PRD Section 14.3).

The server must never receive direct references to local dataframes, raw account
maps, or local transaction stores.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from shared.schemas.envelopes import MessageEnvelope
from shared.schemas.messages import M6CrossBankHint


class BankClient(ABC):
    """Approved consortium RPC contract exposed by each simulated bank node."""

    @property
    @abstractmethod
    def bank_id(self) -> str:
        """Authenticated consortium client identifier."""

    @abstractmethod
    def get_update(self, global_weights: dict[str, Any], config: dict[str, Any]) -> MessageEnvelope:
        """Return a signed, clipped/noised M2 model update envelope."""

    @abstractmethod
    def report_flags(self, period: str) -> list[MessageEnvelope]:
        """Return signed, tokenized M4 flag report envelopes for the period."""

    @abstractmethod
    def report_edges(self, period: str) -> list[MessageEnvelope]:
        """Return signed, bucketed M3 edge-sketch envelopes for the period."""

    @abstractmethod
    def apply_server_features(self, hints: list[M6CrossBankHint]) -> None:
        """Join approved M6 cross-bank hints locally using bank-local token map."""

    @abstractmethod
    def validate(self, global_weights: dict[str, Any], model_version: str) -> dict[str, float]:
        """Evaluate candidate global weights locally; return approved aggregate metrics only."""

    @abstractmethod
    def get_data_quality_summary(self, period: str) -> dict[str, Any]:
        """Return approved aggregate data-quality counts without row-level records."""
