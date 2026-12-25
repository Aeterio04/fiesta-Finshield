"""Causal bank-local graph features (6 columns; PRD §5.4, configs/feature_schema_v1.yaml).

Processed strictly minute-by-minute so all edges and labels from minute t (and later) are
excluded when computing features for minute t. Flagged-neighbour counts ONLY read training-period
labels (t' < train_end_utc); val and test labels are NEVER accessed.
"""

from __future__ import annotations

import datetime as dt
import numpy as np
import polars as pl

from ml.features.windows import _factorize_entities

LOCAL_GRAPH_COLUMNS = [
    "local_in_degree",
    "local_out_degree",
    "local_unique_counterparties_24h",
    "local_relay_indicator",
    "local_flagged_neighbour_band_count",
    "local_component_size",
]

WINDOW_24H_MIN = 1440
WINDOW_6H_MIN = 360


class _UnionFind:
    """Path-compressed Union-Find tracking component sizes for causal local graphs."""

    __slots__ = ("parent", "size")

    def __init__(self, n: int) -> None:
        self.parent = list(range(n))
        self.size = [1] * n

    def find(self, x: int) -> int:
        parent = self.parent
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra = self.find(a)
        rb = self.find(b)
        if ra == rb:
            return
        if self.size[ra] < self.size[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.size[ra] += self.size[rb]

    def component_size(self, x: int) -> int:
        return self.size[self.find(x)]


def compute_local_graph_features(
    df: pl.DataFrame,
    train_end_utc: dt.datetime,
    paid_vol_col: str = "_paid_vol_unit",
    recv_vol_col: str = "_recv_vol_unit",
    max_component_size_clip: float = 10_000.0,
) -> pl.DataFrame:
    """Compute 6 strictly-causal bank-local graph features (zero future edges, zero val/test labels).

    For rows sharing minute t:
      1. Query every row's local graph features BEFORE committing any edge/label from minute t.
      2. Commit minute t edges into degree sets, 24h counterparty tracker, 6h relay tracker,
         Union-Find components, and (ONLY if t < train_end_utc) train-only flagged-neighbour counts.
    """
    required = {
        "timestamp_utc",
        "src_entity_key",
        "dst_entity_key",
        "is_laundering",
        paid_vol_col,
        recv_vol_col,
    }
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns for local graph features: {sorted(missing)}")

    n = df.height
    if n == 0:
        return pl.DataFrame({c: pl.Series([], dtype=pl.Float32) for c in LOCAL_GRAPH_COLUMNS})

    minutes = (df["timestamp_utc"].dt.epoch("s").to_numpy() // 60).astype(np.int64, copy=False)
    train_end_min = int(train_end_utc.astimezone(dt.timezone.utc).timestamp() // 60)

    src_ids, dst_ids, n_entities = _factorize_entities(df)
    paid_vols = df[paid_vol_col].to_numpy().astype(np.float64, copy=False)
    recv_vols = df[recv_vol_col].to_numpy().astype(np.float64, copy=False)
    labels = df["is_laundering"].to_numpy().astype(np.int8, copy=False)

    # Sort indices strictly by minute (within a minute, query runs before commit -> order-invariant).
    order = np.argsort(minutes, kind="mergesort")
    mins_s = minutes[order]
    src_s = src_ids[order].tolist()
    dst_s = dst_ids[order].tolist()
    pvol_s = paid_vols[order].tolist()
    rvol_s = recv_vols[order].tolist()
    lbl_s = labels[order].tolist()
    mins_list = mins_s.tolist()

    out_in_deg = np.zeros(n, dtype=np.float32)
    out_out_deg = np.zeros(n, dtype=np.float32)
    out_ucp_24h = np.zeros(n, dtype=np.float32)
    out_relay = np.zeros(n, dtype=np.float32)
    out_flagged_nbr = np.zeros(n, dtype=np.float32)
    out_comp_size = np.ones(n, dtype=np.float32)

    in_neighbors: list[set[int]] = [set() for _ in range(n_entities)]
    out_neighbors: list[set[int]] = [set() for _ in range(n_entities)]
    # Recent counterparties map: entity -> dict[neighbor, last_seen_minute]
    recent_24h: list[dict[int, int]] = [{} for _ in range(n_entities)]
    last_in_min: list[int] = [-10_000_000] * n_entities
    last_in_vol: list[float] = [0.0] * n_entities
    last_out_min: list[int] = [-10_000_000] * n_entities
    last_out_vol: list[float] = [0.0] * n_entities
    # Train-only flagged entities strictly observed in training window (t' < train_end_min).
    flagged_entities_train: set[int] = set()
    uf = _UnionFind(n_entities)

    i = 0
    while i < n:
        cur_min = mins_list[i]
        j = i + 1
        while j < n and mins_list[j] == cur_min:
            j += 1

        cutoff_24h = cur_min - WINDOW_24H_MIN
        cutoff_6h = cur_min - WINDOW_6H_MIN

        # Phase A: Query all rows at minute cur_min BEFORE any edge/label commit at cur_min.
        for k in range(i, j):
            orig_idx = int(order[k])
            s = src_s[k]

            in_set = in_neighbors[s]
            out_set = out_neighbors[s]
            out_in_deg[orig_idx] = float(len(in_set))
            out_out_deg[orig_idx] = float(len(out_set))

            # Prune expired >24h entries lazily for entity s.
            r_map = recent_24h[s]
            if r_map:
                expired = [nbr for nbr, ts in r_map.items() if ts < cutoff_24h]
                for nbr in expired:
                    del r_map[nbr]
                out_ucp_24h[orig_idx] = float(len(r_map))

            # Local relay indicator: received & sent within prior 6h with similar scaled volume.
            if last_in_min[s] >= cutoff_6h and last_out_min[s] >= cutoff_6h:
                iv = last_in_vol[s]
                ov = last_out_vol[s]
                denom = max(iv, ov)
                if denom > 1.0e-9 and (min(iv, ov) / denom) >= 0.5:
                    out_relay[orig_idx] = 1.0

            # Train-only flagged neighbour count (never includes s's own current-row label).
            if flagged_entities_train:
                cnt = 0
                if in_set:
                    cnt += len(in_set & flagged_entities_train)
                if out_set:
                    cnt += len(out_set & flagged_entities_train)
                out_flagged_nbr[orig_idx] = float(cnt)

            out_comp_size[orig_idx] = float(min(uf.component_size(s), max_component_size_clip))

        # Phase B: Commit all edges at minute cur_min. Labels ONLY committed if cur_min < train_end_min.
        allow_label_commit = cur_min < train_end_min
        for k in range(i, j):
            s = src_s[k]
            d = dst_s[k]
            out_neighbors[s].add(d)
            in_neighbors[d].add(s)

            recent_24h[s][d] = cur_min
            recent_24h[d][s] = cur_min

            last_out_min[s] = cur_min
            last_out_vol[s] = pvol_s[k]
            last_in_min[d] = cur_min
            last_in_vol[d] = rvol_s[k]

            uf.union(s, d)

            # Strictly train-period labels only; val/test labels NEVER enter flagged_entities_train.
            if allow_label_commit and lbl_s[k] == 1:
                flagged_entities_train.add(s)
                flagged_entities_train.add(d)

        i = j

    return pl.DataFrame(
        {
            "local_in_degree": out_in_deg,
            "local_out_degree": out_out_deg,
            "local_unique_counterparties_24h": out_ucp_24h,
            "local_relay_indicator": out_relay,
            "local_flagged_neighbour_band_count": out_flagged_nbr,
            "local_component_size": out_comp_size,
        }
    )
