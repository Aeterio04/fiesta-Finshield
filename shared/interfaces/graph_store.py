"""Abstract GraphStore interface for Channel B token graph storage."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from shared.schemas.messages import M3AggregatedEdgeSketch, M4FlagReport


class GraphStore(ABC):
    """Swappable graph backend (NetworkX prototype -> Spark GraphFrames / Neo4j)."""

    @abstractmethod
    def ingest_edge(self, bank_id: str, edge: M3AggregatedEdgeSketch) -> None:
        """Insert or update a bucketed directed token-edge sketch."""

    @abstractmethod
    def ingest_flag(self, bank_id: str, flag: M4FlagReport) -> None:
        """Record a tokenized risk-band flag submitted by bank_id."""

    @abstractmethod
    def expire_stale(self, current_bucket: str) -> int:
        """Evict expired flags/edges according to TTL; return count evicted."""

    @abstractmethod
    def get_subgraph_for_tokens(self, tokens: set[str], max_hops: int = 2) -> dict[str, Any]:
        """Return token-only neighbourhood subgraph with zero raw IDs."""

    @abstractmethod
    def get_token_corroboration(self, token: str) -> dict[str, Any]:
        """Return distinct submitting bank count and flag summary for a token."""
