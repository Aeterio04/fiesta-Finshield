"""Abstract AggregatorStrategy interface for Channel A federated aggregation."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class AggregatorStrategy(ABC):
    """Swappable aggregation backend (FedAvg, FedProx, Trust-aware, SecAgg sim)."""

    @abstractmethod
    def aggregate(
        self,
        global_weights: dict[str, Any],
        client_updates: list[dict[str, Any]],
        sample_weights: dict[str, float],
        config: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Aggregate protected client deltas into new global weights plus metadata."""
