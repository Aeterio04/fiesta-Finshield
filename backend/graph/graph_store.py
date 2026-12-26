"""NetworkX Channel B GraphStore with separate account/entity namespaces and event-time TTL (PRD 9.1-9.3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import networkx as nx

from shared.interfaces.graph_store import GraphStore
from shared.schemas.messages import EdgeType, M3AggregatedEdgeSketch, M4FlagReport, RiskBand


def parse_coarse_bucket_start(bucket: str) -> datetime:
    """Parse coarse time bucket like '2022-09-01T00_to_06' or ISO timestamp to UTC datetime."""
    cleaned = bucket.strip()
    if "_to_" in cleaned:
        date_part, hours_part = cleaned.split("T", 1)
        start_h = int(hours_part.split("_to_", 1)[0])
        return datetime.strptime(date_part, "%Y-%m-%d").replace(hour=start_h, tzinfo=timezone.utc)
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def make_node_key(namespace: str, token: str) -> str:
    if namespace not in ("acct", "entity"):
        raise ValueError(f"Unsupported token namespace: {namespace!r}")
    return f"{namespace}:{token}"


@dataclass
class FlagRecord:
    """Internal server-side flag entry (submitting bank_id is never leaked via M6)."""

    token: str
    token_namespace: str
    bank_id: str
    risk_band: RiskBand
    typology_category: str
    coarse_reporting_period: str
    expiry_bucket: str
    key_version: str
    token_period_id: str


class NetworkXGraphStore(GraphStore):
    """In-memory NetworkX token graph with strict namespace, key-version, and period isolation."""

    def __init__(
        self,
        active_key_version: str = "v1",
        active_token_period_id: str = "2022-09-P1",
        edge_ttl_hours: int = 7 * 24,
    ) -> None:
        self._active_key_version = active_key_version
        self._active_token_period_id = active_token_period_id
        self._edge_ttl = timedelta(hours=edge_ttl_hours)
        self._graph: nx.MultiDiGraph = nx.MultiDiGraph()
        # Keyed by (token_namespace, token, bank_id) so repeated reports from same bank count once
        self._flags: dict[tuple[str, str, str], FlagRecord] = {}
        # Tracks which tokens each authenticated bank has submitted (via M3 or M4)
        self._submitted_tokens: dict[str, set[str]] = {}

    @property
    def graph(self) -> nx.MultiDiGraph:
        return self._graph

    @property
    def active_key_version(self) -> str:
        return self._active_key_version

    @property
    def active_token_period_id(self) -> str:
        return self._active_token_period_id

    def _validate_namespace_and_version(self, key_version: str, token_period_id: str) -> None:
        if key_version != self._active_key_version:
            raise ValueError(
                f"Mismatched key_version '{key_version}' (active '{self._active_key_version}')"
            )
        if token_period_id != self._active_token_period_id:
            raise ValueError(
                f"Mismatched token_period_id '{token_period_id}' (active '{self._active_token_period_id}')"
            )

    def has_submitted_token(self, bank_id: str, token: str) -> bool:
        return token in self._submitted_tokens.get(bank_id, set())

    def ingest_edge(self, bank_id: str, edge: M3AggregatedEdgeSketch) -> None:
        """Insert or aggregate a bucketed directed token-edge sketch."""
        self._validate_namespace_and_version(edge.key_version, edge.token_period_id)
        src_ns = "acct"
        dst_ns = "acct" if edge.edge_type == EdgeType.ACCOUNT_TO_ACCOUNT else "entity"
        src_key = make_node_key(src_ns, edge.src_token)
        dst_key = make_node_key(dst_ns, edge.dst_token)

        self._graph.add_node(src_key, namespace=src_ns, token=edge.src_token)
        self._graph.add_node(dst_key, namespace=dst_ns, token=edge.dst_token)

        self._submitted_tokens.setdefault(bank_id, set()).add(edge.src_token)
        self._submitted_tokens[bank_id].add(edge.dst_token)

        edge_id = (
            f"{edge.edge_type.value}|{edge.currency_aware_amount_bucket}|"
            f"{edge.coarse_time_bucket}|{edge.key_version}|{edge.token_period_id}"
        )
        if self._graph.has_edge(src_key, dst_key, key=edge_id):
            data = self._graph[src_key][dst_key][edge_id]
            data["aggregate_count"] += int(edge.aggregate_count)
            data["submitting_banks"].add(bank_id)
        else:
            self._graph.add_edge(
                src_key,
                dst_key,
                key=edge_id,
                edge_type=edge.edge_type.value,
                currency_aware_amount_bucket=edge.currency_aware_amount_bucket,
                coarse_time_bucket=edge.coarse_time_bucket,
                bucket_start_dt=parse_coarse_bucket_start(edge.coarse_time_bucket),
                aggregate_count=int(edge.aggregate_count),
                key_version=edge.key_version,
                token_period_id=edge.token_period_id,
                submitting_banks={bank_id},
            )

    def ingest_flag(self, bank_id: str, flag: M4FlagReport) -> None:
        """Record a tokenized risk-band flag submitted by authenticated bank_id."""
        self._validate_namespace_and_version(flag.key_version, flag.token_period_id)
        nkey = make_node_key(flag.token_namespace, flag.token)
        self._graph.add_node(nkey, namespace=flag.token_namespace, token=flag.token)
        self._submitted_tokens.setdefault(bank_id, set()).add(flag.token)

        fkey = (flag.token_namespace, flag.token, bank_id)
        self._flags[fkey] = FlagRecord(
            token=flag.token,
            token_namespace=flag.token_namespace,
            bank_id=bank_id,
            risk_band=flag.risk_band,
            typology_category=flag.typology_category,
            coarse_reporting_period=flag.coarse_reporting_period,
            expiry_bucket=flag.expiry_bucket,
            key_version=flag.key_version,
            token_period_id=flag.token_period_id,
        )

    def expire_stale(self, current_bucket: str) -> int:
        """Evict expired flags and edges using event-time bucket comparison; return count evicted."""
        now_dt = parse_coarse_bucket_start(current_bucket)
        evicted = 0

        expired_flag_keys = [
            fkey
            for fkey, frec in self._flags.items()
            if parse_coarse_bucket_start(frec.expiry_bucket) <= now_dt
        ]
        for fkey in expired_flag_keys:
            del self._flags[fkey]
            evicted += 1

        edge_cutoff = now_dt - self._edge_ttl
        edges_to_remove = [
            (u, v, k)
            for u, v, k, data in self._graph.edges(keys=True, data=True)
            if data["bucket_start_dt"] <= edge_cutoff
        ]
        for u, v, k in edges_to_remove:
            self._graph.remove_edge(u, v, key=k)
            evicted += 1

        active_flag_nodes = {make_node_key(ns, tok) for ns, tok, _ in self._flags}
        isolated = [
            n
            for n in list(self._graph.nodes)
            if self._graph.degree(n) == 0 and n not in active_flag_nodes
        ]
        self._graph.remove_nodes_from(isolated)
        return evicted

    def get_subgraph_for_tokens(self, tokens: set[str], max_hops: int = 2) -> dict[str, Any]:
        """Return token-only neighbourhood subgraph with zero raw IDs or bank identities."""
        seed_nodes = [
            n for n, data in self._graph.nodes(data=True) if data.get("token") in tokens
        ]
        if not seed_nodes:
            return {"nodes": [], "edges": []}

        undirected = self._graph.to_undirected()
        visited: set[str] = set(seed_nodes)
        frontier = set(seed_nodes)
        for _ in range(max(0, max_hops)):
            next_frontier: set[str] = set()
            for node in frontier:
                next_frontier.update(undirected.neighbors(node))
            next_frontier -= visited
            visited.update(next_frontier)
            frontier = next_frontier

        sub = self._graph.subgraph(visited)
        nodes_out = [
            {
                "id": data["token"],
                "namespace": data["namespace"],
                "flag_bank_count": len(self._distinct_flag_banks(data["token"], data["namespace"])),
            }
            for _, data in sub.nodes(data=True)
        ]
        edges_out = [
            {
                "src": sub.nodes[u]["token"],
                "src_namespace": sub.nodes[u]["namespace"],
                "dst": sub.nodes[v]["token"],
                "dst_namespace": sub.nodes[v]["namespace"],
                "edge_type": data["edge_type"],
                "currency_aware_amount_bucket": data["currency_aware_amount_bucket"],
                "coarse_time_bucket": data["coarse_time_bucket"],
                "aggregate_count": data["aggregate_count"],
            }
            for u, v, _, data in sub.edges(keys=True, data=True)
        ]
        return {"nodes": nodes_out, "edges": edges_out}

    def _distinct_flag_banks(self, token: str, namespace: Optional[str] = None) -> set[str]:
        return {
            frec.bank_id
            for (ns, tok, _), frec in self._flags.items()
            if tok == token and (namespace is None or ns == namespace)
        }

    def get_token_corroboration(self, token: str, namespace: Optional[str] = None) -> dict[str, Any]:
        """Return distinct submitting bank count and flag summary for a token (no bank IDs)."""
        matching = [
            frec
            for (ns, tok, _), frec in self._flags.items()
            if tok == token and (namespace is None or ns == namespace)
        ]
        distinct_banks = {f.bank_id for f in matching}
        typologies = sorted({f.typology_category for f in matching})
        risk_bands = sorted({f.risk_band.value for f in matching})
        expiries = [f.expiry_bucket for f in matching]
        return {
            "token": token,
            "distinct_bank_count": len(distinct_banks),
            "corroborated": len(distinct_banks) >= 2,
            "typologies": typologies,
            "risk_bands": risk_bands,
            "max_expiry_bucket": max(expiries, key=parse_coarse_bucket_start) if expiries else None,
        }

    def get_component_summary(self, token: str) -> dict[str, Any]:
        """Return component size and distinct contributing bank count for token's component."""
        matching_nodes = [n for n, d in self._graph.nodes(data=True) if d.get("token") == token]
        if not matching_nodes:
            return {"component_size": 0, "component_bank_count": 0}
        undirected = self._graph.to_undirected()
        comp = nx.node_connected_component(undirected, matching_nodes[0])
        comp_sub = self._graph.subgraph(comp)
        banks: set[str] = set()
        for _, _, data in comp_sub.edges(data=True):
            banks.update(data.get("submitting_banks", set()))
        for n in comp:
            tok = self._graph.nodes[n]["token"]
            ns = self._graph.nodes[n]["namespace"]
            banks.update(self._distinct_flag_banks(tok, ns))
        return {
            "component_size": len(comp),
            "component_bank_count": len(banks),
        }
