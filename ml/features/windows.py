"""Strictly-earlier (t' < t) event-time 1h/6h/24h rolling windows and flow features (PRD §4.3, §5.3).

All windows operate on minute-epoch buckets using half-open intervals [t - W, t) so rows
sharing the exact same minute timestamp strictly exclude each other (100% shuffle-invariant
within the same minute).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import polars as pl

WINDOWS_MINUTES: dict[str, int] = {
    "1h": 60,
    "6h": 360,
    "24h": 1440,
}

ROLLING_METRICS = (
    "tx_count",
    "unique_counterparties",
    "currency_aware_volume",
    "tx_velocity",
    "scaled_avg_amount",
    "relative_activity_change",
)

FLOW_FEATURE_COLUMNS = [
    "out_to_in_tx_count_ratio",
    "out_to_in_volume_ratio_currency_consistent",
    "pass_through_ratio_1h",
    "pass_through_ratio_6h",
    "pass_through_ratio_24h",
    "time_since_prev_incoming_sec",
]

ROLLING_WINDOW_COLUMNS = [
    f"{side}_{w}_{metric}"
    for side in ("src", "dst")
    for w in ("1h", "6h", "24h")
    for metric in ROLLING_METRICS
]

ALL_WINDOW_COLUMNS = ROLLING_WINDOW_COLUMNS + FLOW_FEATURE_COLUMNS
NO_PRIOR_INCOMING_FILL_SEC = 604_800.0  # 7 days sentinel when no strictly-earlier incoming tx exists.


def _factorize_entities(df: pl.DataFrame) -> tuple[np.ndarray, np.ndarray, int]:
    """Map union of src_entity_key and dst_entity_key deterministically to compact int32 IDs."""
    all_keys = (
        pl.concat(
            [
                df.select(pl.col("src_entity_key").alias("k")),
                df.select(pl.col("dst_entity_key").alias("k")),
            ],
            how="vertical",
        )
        .unique()
        .sort("k")
        .with_row_index(name="eid")
    )
    src_ids = (
        df.select(pl.col("src_entity_key").alias("k"))
        .join(all_keys, on="k", how="left")["eid"]
        .to_numpy()
        .astype(np.int32, copy=False)
    )
    dst_ids = (
        df.select(pl.col("dst_entity_key").alias("k"))
        .join(all_keys, on="k", how="left")["eid"]
        .to_numpy()
        .astype(np.int32, copy=False)
    )
    return src_ids, dst_ids, int(all_keys.height)


def _compute_stream_window_stats(
    event_ent: np.ndarray,
    event_min: np.ndarray,
    event_cp: np.ndarray,
    event_vol: np.ndarray,
    query_ent: np.ndarray,
    query_min: np.ndarray,
    compute_unique_cp: bool = True,
    compute_last_seen: bool = False,
) -> dict[str, Any]:
    """Compute strictly-earlier [t - W, t) window stats for each (query_ent, query_min).

    Algorithm:
    - Collapse unique (query_ent, query_min) pairs sorted ascending.
    - Process each entity's sorted event stream via two-pointer window [t - W, t) where right
      stops BEFORE any event at minute >= t.
    - Completely invariant to row ordering within the same minute.
    """
    n_q = query_ent.shape[0]
    counts = {w: np.zeros(n_q, dtype=np.float32) for w in WINDOWS_MINUTES}
    vols = {w: np.zeros(n_q, dtype=np.float32) for w in WINDOWS_MINUTES}
    uniq_cps = {w: np.zeros(n_q, dtype=np.float32) for w in WINDOWS_MINUTES} if compute_unique_cp else {}
    cum_counts = np.zeros(n_q, dtype=np.float32)
    hist_span_hours = np.zeros(n_q, dtype=np.float32)
    last_seen_delta_sec = np.full(n_q, NO_PRIOR_INCOMING_FILL_SEC, dtype=np.float32) if compute_last_seen else None

    if n_q == 0 or event_ent.shape[0] == 0:
        return {
            "counts": counts,
            "vols": vols,
            "uniq_cps": uniq_cps,
            "cum_counts": cum_counts,
            "hist_span_hours": hist_span_hours,
            "last_seen_delta_sec": last_seen_delta_sec,
        }

    # Sort events by (entity, minute).
    ev_order = np.lexsort((event_min, event_ent))
    ev_ent_s = event_ent[ev_order]
    ev_min_s = event_min[ev_order]
    ev_cp_s = event_cp[ev_order]
    ev_vol_s = event_vol[ev_order]

    # Sort queries by (entity, minute).
    q_order = np.lexsort((query_min, query_ent))
    q_ent_s = query_ent[q_order]
    q_min_s = query_min[q_order]

    # Build entity index ranges for events.
    ev_bounds = np.flatnonzero(np.diff(ev_ent_s)) + 1
    ev_starts = np.concatenate(([0], ev_bounds))
    ev_ends = np.concatenate((ev_bounds, [ev_ent_s.shape[0]]))
    ev_entities = ev_ent_s[ev_starts]

    # Build entity index ranges for queries.
    q_bounds = np.flatnonzero(np.diff(q_ent_s)) + 1
    q_starts = np.concatenate(([0], q_bounds))
    q_ends = np.concatenate((q_bounds, [q_ent_s.shape[0]]))
    q_entities = q_ent_s[q_starts]

    # Map entity -> event slice using two-pointer merge over sorted entity IDs.
    w_names = ("1h", "6h", "24h")
    w_mins = (60, 360, 1440)

    ev_idx = 0
    n_ev_ents = ev_entities.shape[0]

    # Temporary output arrays in sorted query order (scattered back at end).
    c_out = [np.zeros(n_q, dtype=np.float32) for _ in range(3)]
    v_out = [np.zeros(n_q, dtype=np.float32) for _ in range(3)]
    u_out = [np.zeros(n_q, dtype=np.float32) for _ in range(3)] if compute_unique_cp else []
    cum_out = np.zeros(n_q, dtype=np.float32)
    span_out = np.zeros(n_q, dtype=np.float32)
    last_out = np.full(n_q, NO_PRIOR_INCOMING_FILL_SEC, dtype=np.float32) if compute_last_seen else None

    for qi in range(q_entities.shape[0]):
        eid = q_entities[qi]
        while ev_idx < n_ev_ents and ev_entities[ev_idx] < eid:
            ev_idx += 1
        if ev_idx >= n_ev_ents or ev_entities[ev_idx] != eid:
            continue

        es = int(ev_starts[ev_idx])
        ee = int(ev_ends[ev_idx])
        qs = int(q_starts[qi])
        qe = int(q_ends[qi])

        # Convert local slices to Python lists for fast tight two-pointer indexing.
        e_mins = ev_min_s[es:ee].tolist()
        e_vols = ev_vol_s[es:ee].tolist()
        e_cps = ev_cp_s[es:ee].tolist() if compute_unique_cp else None
        q_mins = q_min_s[qs:qe].tolist()
        e_len = ee - es
        first_min = e_mins[0]

        right = 0
        running_vol = 0.0
        lefts = [0, 0, 0]
        win_vols = [0.0, 0.0, 0.0]
        cp_dicts: list[dict[int, int]] | None = [{}, {}, {}] if compute_unique_cp else None

        prev_qt = None
        cached_vals = None

        for offset, qt in enumerate(q_mins):
            out_pos = qs + offset
            if prev_qt is not None and qt == prev_qt and cached_vals is not None:
                c0, c1, c2, v0, v1, v2, u0, u1, u2, cum_c, sp_h, ld_s = cached_vals
                c_out[0][out_pos] = c0
                c_out[1][out_pos] = c1
                c_out[2][out_pos] = c2
                v_out[0][out_pos] = v0
                v_out[1][out_pos] = v1
                v_out[2][out_pos] = v2
                if compute_unique_cp:
                    u_out[0][out_pos] = u0
                    u_out[1][out_pos] = u1
                    u_out[2][out_pos] = u2
                cum_out[out_pos] = cum_c
                span_out[out_pos] = sp_h
                if last_out is not None:
                    last_out[out_pos] = ld_s
                continue

            # Advance right strictly before qt (event_min < qt).
            while right < e_len and e_mins[right] < qt:
                ev_v = e_vols[right]
                running_vol += ev_v
                if cp_dicts is not None and e_cps is not None:
                    cp_id = e_cps[right]
                    for wi in range(3):
                        win_vols[wi] += ev_v
                        d = cp_dicts[wi]
                        d[cp_id] = d.get(cp_id, 0) + 1
                else:
                    for wi in range(3):
                        win_vols[wi] += ev_v
                right += 1

            # Advance left pointers to exclude events strictly older than qt - window.
            for wi in range(3):
                cutoff = qt - w_mins[wi]
                lw = lefts[wi]
                wv = win_vols[wi]
                if cp_dicts is not None and e_cps is not None:
                    d = cp_dicts[wi]
                    while lw < right and e_mins[lw] < cutoff:
                        wv -= e_vols[lw]
                        cp_id = e_cps[lw]
                        cnt = d[cp_id]
                        if cnt == 1:
                            del d[cp_id]
                        else:
                            d[cp_id] = cnt - 1
                        lw += 1
                else:
                    while lw < right and e_mins[lw] < cutoff:
                        wv -= e_vols[lw]
                        lw += 1
                lefts[wi] = lw
                win_vols[wi] = wv if wv > 0.0 else 0.0

            c0 = float(right - lefts[0])
            c1 = float(right - lefts[1])
            c2 = float(right - lefts[2])
            v0 = float(win_vols[0])
            v1 = float(win_vols[1])
            v2 = float(win_vols[2])
            if cp_dicts is not None:
                u0 = float(len(cp_dicts[0]))
                u1 = float(len(cp_dicts[1]))
                u2 = float(len(cp_dicts[2]))
            else:
                u0 = u1 = u2 = 0.0

            cum_c = float(right)
            sp_h = float(max((qt - first_min) / 60.0, 1.0)) if right > 0 else 0.0
            ld_s = (
                float(min((qt - e_mins[right - 1]) * 60.0, NO_PRIOR_INCOMING_FILL_SEC))
                if right > 0
                else NO_PRIOR_INCOMING_FILL_SEC
            )

            c_out[0][out_pos] = c0
            c_out[1][out_pos] = c1
            c_out[2][out_pos] = c2
            v_out[0][out_pos] = v0
            v_out[1][out_pos] = v1
            v_out[2][out_pos] = v2
            if compute_unique_cp:
                u_out[0][out_pos] = u0
                u_out[1][out_pos] = u1
                u_out[2][out_pos] = u2
            cum_out[out_pos] = cum_c
            span_out[out_pos] = sp_h
            if last_out is not None:
                last_out[out_pos] = ld_s

            prev_qt = qt
            cached_vals = (c0, c1, c2, v0, v1, v2, u0, u1, u2, cum_c, sp_h, ld_s)

    # Scatter back to original row order.
    for wi, w_name in enumerate(w_names):
        counts[w_name][q_order] = c_out[wi]
        vols[w_name][q_order] = v_out[wi]
        if compute_unique_cp:
            uniq_cps[w_name][q_order] = u_out[wi]
    cum_counts[q_order] = cum_out
    hist_span_hours[q_order] = span_out
    if last_seen_delta_sec is not None and last_out is not None:
        last_seen_delta_sec[q_order] = last_out

    return {
        "counts": counts,
        "vols": vols,
        "uniq_cps": uniq_cps,
        "cum_counts": cum_counts,
        "hist_span_hours": hist_span_hours,
        "last_seen_delta_sec": last_seen_delta_sec,
    }


def _safe_ratio(num: np.ndarray, den: np.ndarray, clip_hi: float = 100.0) -> np.ndarray:
    out = np.zeros_like(num, dtype=np.float32)
    mask = den > 1.0e-9
    out[mask] = np.clip(num[mask] / den[mask], 0.0, clip_hi).astype(np.float32)
    return out


def compute_rolling_and_flow_features(
    df: pl.DataFrame,
    paid_vol_col: str = "_paid_vol_unit",
    recv_vol_col: str = "_recv_vol_unit",
) -> pl.DataFrame:
    """Compute all 36 rolling window features + 6 flow features strictly causally (t' < t).

    Expects df to include timestamp_utc, src_entity_key, dst_entity_key, and positive
    currency-aware volume unit columns from ml.features.currency.
    """
    required = {"timestamp_utc", "src_entity_key", "dst_entity_key", paid_vol_col, recv_vol_col}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns for rolling windows: {sorted(missing)}")

    # Minute-epoch integer (HI-Small has minute resolution).
    minutes = (df["timestamp_utc"].dt.epoch("s").to_numpy() // 60).astype(np.int64, copy=False)
    src_ids, dst_ids, _ = _factorize_entities(df)
    paid_vol = df[paid_vol_col].to_numpy().astype(np.float64, copy=False)
    recv_vol = df[recv_vol_col].to_numpy().astype(np.float64, copy=False)

    # 1. Sender outgoing history queried at src.
    src_out = _compute_stream_window_stats(
        event_ent=src_ids,
        event_min=minutes,
        event_cp=dst_ids,
        event_vol=paid_vol,
        query_ent=src_ids,
        query_min=minutes,
        compute_unique_cp=True,
        compute_last_seen=False,
    )

    # 2. Receiver incoming history queried at dst.
    dst_in = _compute_stream_window_stats(
        event_ent=dst_ids,
        event_min=minutes,
        event_cp=src_ids,
        event_vol=recv_vol,
        query_ent=dst_ids,
        query_min=minutes,
        compute_unique_cp=True,
        compute_last_seen=False,
    )

    # 3. Sender's OWN prior incoming history queried at src (for flow & pass-through ratios).
    src_in = _compute_stream_window_stats(
        event_ent=dst_ids,
        event_min=minutes,
        event_cp=src_ids,
        event_vol=recv_vol,
        query_ent=src_ids,
        query_min=minutes,
        compute_unique_cp=False,
        compute_last_seen=True,
    )

    cols: dict[str, np.ndarray] = {}
    for side, stats in (("src", src_out), ("dst", dst_in)):
        rate_24h = stats["counts"]["24h"] / 24.0
        hist_rate = _safe_ratio(stats["cum_counts"], stats["hist_span_hours"], clip_hi=1.0e6)
        for w_name, w_hours in (("1h", 1.0), ("6h", 6.0), ("24h", 24.0)):
            cnt = stats["counts"][w_name]
            vol = stats["vols"][w_name]
            ucp = stats["uniq_cps"][w_name]
            vel = (cnt / w_hours).astype(np.float32)
            avg_amt = _safe_ratio(vol, cnt, clip_hi=1.0e4)
            if w_name == "24h":
                # Compare 24h velocity vs cumulative historical velocity strictly < t.
                rel_chg = np.where(
                    hist_rate > 1.0e-9,
                    np.clip((vel - hist_rate) / (hist_rate + 1.0e-6), -10.0, 100.0),
                    0.0,
                ).astype(np.float32)
            else:
                rel_chg = np.where(
                    rate_24h > 1.0e-9,
                    np.clip((vel - rate_24h) / (rate_24h + 1.0e-6), -10.0, 100.0),
                    0.0,
                ).astype(np.float32)

            cols[f"{side}_{w_name}_tx_count"] = cnt
            cols[f"{side}_{w_name}_unique_counterparties"] = ucp
            cols[f"{side}_{w_name}_currency_aware_volume"] = vol
            cols[f"{side}_{w_name}_tx_velocity"] = vel
            cols[f"{side}_{w_name}_scaled_avg_amount"] = avg_amt
            cols[f"{side}_{w_name}_relative_activity_change"] = rel_chg

    # 6 flow features for the originating entity (src)
    cols["out_to_in_tx_count_ratio"] = _safe_ratio(
        src_out["counts"]["24h"], src_in["counts"]["24h"], clip_hi=100.0
    )
    cols["out_to_in_volume_ratio_currency_consistent"] = _safe_ratio(
        src_out["vols"]["24h"], src_in["vols"]["24h"], clip_hi=100.0
    )
    for w_name in ("1h", "6h", "24h"):
        in_v = src_in["vols"][w_name]
        out_v = src_out["vols"][w_name]
        cols[f"pass_through_ratio_{w_name}"] = _safe_ratio(np.minimum(out_v, in_v), in_v, clip_hi=10.0)

    cols["time_since_prev_incoming_sec"] = src_in["last_seen_delta_sec"]

    return pl.DataFrame({k: cols[k] for k in ALL_WINDOW_COLUMNS})
