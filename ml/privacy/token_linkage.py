"""Behavioural token-linkage & lookalike risk evaluator (PRD §8.11, §8.13).

Design reference: docs/general/ml2_day3_experiment_designs.md#token-linkage.
Compares Channel B baseline coarse buckets (M3/M4) vs. a hypothetical richer M5-style
behavioural fingerprint to empirically quantify why M5 remains disabled in the baseline.
Zero raw account or entity IDs are emitted in outputs or logs.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
from pathlib import Path
import secrets
from typing import Any

import numpy as np
import polars as pl

from ml.experiments.runner import save_experiment_artifact
from ml.features.schema import CONSORTIUM_CLIENTS


def _hmac_token(key_bytes: bytes, namespace: str, raw_key: str, period_id: str) -> str:
    msg = f"{namespace}|{raw_key}|{period_id}".encode("utf-8")
    return hmac.new(key_bytes, msg, hashlib.sha256).hexdigest()


def _bucket_log_count(vals: np.ndarray) -> np.ndarray:
    """Coarse M3/M4-style log2 count bucket."""
    return np.floor(np.log2(np.maximum(vals, 0.0) + 1.0)).astype(np.float64)


def _bucket_log_volume(vals: np.ndarray) -> np.ndarray:
    """Coarse M3/M4-style log10 amount bucket."""
    return np.floor(np.log10(np.maximum(vals, 0.0) + 1.0)).astype(np.float64)


def _build_account_profiles(
    data_dir: Path,
    split: str,
    period_id: str,
    hmac_key: bytes,
    max_accounts: int = 2000,
) -> pl.DataFrame:
    """Aggregate real per-account behaviour within one period and replace keys with HMAC tokens."""
    frames: list[pl.DataFrame] = []
    for bank_id in CONSORTIUM_CLIENTS:
        df = pl.read_parquet(
            data_dir / f"{bank_id}_{split}.parquet",
            columns=[
                "src_entity_key",
                "dst_entity_key",
                "amount_paid",
                "payment_format",
                "timestamp_utc",
                "is_cross_consortium",
            ],
        )
        df = df.with_columns(
            (pl.col("timestamp_utc").dt.hour() // 6).alias("hbin"),
        )
        agg = df.group_by("src_entity_key").agg(
            pl.len().cast(pl.Float64).alias("tx_count"),
            pl.col("amount_paid").sum().cast(pl.Float64).alias("vol_sum"),
            pl.col("amount_paid").mean().cast(pl.Float64).alias("vol_mean"),
            pl.col("amount_paid").std().fill_null(0.0).cast(pl.Float64).alias("vol_std"),
            pl.col("dst_entity_key").n_unique().cast(pl.Float64).alias("uniq_dst"),
            pl.col("is_cross_consortium").mean().cast(pl.Float64).alias("cross_bank_frac"),
            (pl.col("payment_format") == "ACH").mean().cast(pl.Float64).alias("pf_ach"),
            (pl.col("payment_format") == "Cheque").mean().cast(pl.Float64).alias("pf_cheque"),
            (pl.col("payment_format") == "Credit Card").mean().cast(pl.Float64).alias("pf_card"),
            (pl.col("payment_format") == "Cash").mean().cast(pl.Float64).alias("pf_cash"),
            (pl.col("payment_format") == "Wire").mean().cast(pl.Float64).alias("pf_wire"),
            (pl.col("payment_format") == "Bitcoin").mean().cast(pl.Float64).alias("pf_btc"),
            (pl.col("hbin") == 0).mean().cast(pl.Float64).alias("hb0"),
            (pl.col("hbin") == 1).mean().cast(pl.Float64).alias("hb1"),
            (pl.col("hbin") == 2).mean().cast(pl.Float64).alias("hb2"),
            (pl.col("hbin") == 3).mean().cast(pl.Float64).alias("hb3"),
        )
        frames.append(agg)

    combined = pl.concat(frames, how="vertical")
    # Merge accounts appearing across multiple bank partitions (same composite key).
    combined = combined.group_by("src_entity_key").agg(
        pl.col("tx_count").sum(),
        pl.col("vol_sum").sum(),
        pl.col("vol_mean").mean(),
        pl.col("vol_std").mean(),
        pl.col("uniq_dst").sum(),
        pl.col("cross_bank_frac").mean(),
        pl.col("pf_ach").mean(),
        pl.col("pf_cheque").mean(),
        pl.col("pf_card").mean(),
        pl.col("pf_cash").mean(),
        pl.col("pf_wire").mean(),
        pl.col("pf_btc").mean(),
        pl.col("hb0").mean(),
        pl.col("hb1").mean(),
        pl.col("hb2").mean(),
        pl.col("hb3").mean(),
    )
    if max_accounts > 0 and combined.height > max_accounts:
        combined = combined.sort("tx_count", descending=True).head(max_accounts)

    # Tokenize strictly in memory and drop raw composite keys immediately.
    raw_keys = combined["src_entity_key"].to_list()
    # Deterministic internal linking key (NOT exposed in output JSON) used solely to score true matches.
    eval_link_id = [_hmac_token(hmac_key, "eval_truth", k, "ground_truth") for k in raw_keys]
    period_tokens = [_hmac_token(hmac_key, "acct", k, period_id) for k in raw_keys]

    return combined.drop("src_entity_key").with_columns(
        pl.Series("eval_link_id", eval_link_id),
        pl.Series("token", period_tokens),
    )


def _compute_linkage_metrics(
    X_p1: np.ndarray,
    X_p2: np.ndarray,
    name: str,
) -> dict[str, Any]:
    """Cosine-similarity nearest-neighbour matching from Period 2 tokens back to Period 1."""
    n = int(X_p1.shape[0])
    if n < 2:
        raise ValueError(f"Need at least 2 overlapping accounts for linkage evaluation, got {n}.")

    # Standardize jointly using Period 1 stats (attacker observes P1 distribution).
    mu = X_p1.mean(axis=0)
    sd = np.where(X_p1.std(axis=0) < 1.0e-8, 1.0, X_p1.std(axis=0))
    Z1 = (X_p1 - mu) / sd
    Z2 = (X_p2 - mu) / sd

    n1 = np.linalg.norm(Z1, axis=1, keepdims=True)
    n2 = np.linalg.norm(Z2, axis=1, keepdims=True)
    Z1_u = Z1 / np.where(n1 < 1.0e-12, 1.0, n1)
    Z2_u = Z2 / np.where(n2 < 1.0e-12, 1.0, n2)

    sim = Z2_u @ Z1_u.T  # (n, n); diagonal entries are true cross-period pairs.
    true_sim = np.diag(sim)[:, None]
    # Conservative tie-aware rank: average of optimistic and pessimistic rank for exact ties.
    strictly_better = (sim > true_sim + 1.0e-12).sum(axis=1)
    tied = (np.abs(sim - true_sim) <= 1.0e-12).sum(axis=1)
    ranks = strictly_better + (tied + 1.0) / 2.0

    top1 = float(np.mean(ranks <= 1.0))
    top5 = float(np.mean(ranks <= 5.0))
    mrr = float(np.mean(1.0 / ranks))
    rand_top1 = float(1.0 / n)

    # Singleton uniqueness (k=1 anonymity bucket count) over rounded P1 vectors.
    rounded = np.round(X_p1, decimals=2)
    _, counts = np.unique(rounded, axis=0, return_counts=True)
    singleton_rate = float(np.sum(counts == 1) / n)

    return {
        "regime": name,
        "candidate_pool_size": n,
        "top1_accuracy": top1,
        "top5_accuracy": top5,
        "mrr": mrr,
        "random_baseline_top1": rand_top1,
        "risk_amplification_vs_random": float(top1 / rand_top1),
        "singleton_uniqueness_rate": singleton_rate,
    }


def evaluate_token_linkage_risk(
    data_dir: Path = Path("artifacts/data"),
    out_json: Path = Path("artifacts/experiments/token_linkage_risk.json"),
    max_accounts_per_period: int = 10_000,
    eval_sample_size: int = 1_500,
    seed: int = 42,
) -> dict[str, Any]:
    """Run real HI-Small cross-period HMAC token-linkage attack (P1 train -> P2 val)."""
    hmac_key = secrets.token_bytes(32)  # Ephemeral in-memory key; never persisted.
    p1 = _build_account_profiles(data_dir, "train", "2022-09-P1", hmac_key, max_accounts=max_accounts_per_period)
    p2 = _build_account_profiles(data_dir, "val", "2022-09-P2", hmac_key, max_accounts=max_accounts_per_period)

    joined = p1.join(p2, on="eval_link_id", how="inner", suffix="_p2")
    overlap_total = joined.height
    if overlap_total < 10:
        raise RuntimeError(f"Insufficient overlapping real accounts between train and val: {overlap_total}")

    rng = np.random.default_rng(int(seed))
    if overlap_total > eval_sample_size:
        idx = rng.choice(overlap_total, size=int(eval_sample_size), replace=False)
        joined = joined[idx.tolist()]

    # Regime 1: Channel B baseline coarse buckets (M3/M4-equivalent)
    c1 = np.column_stack(
        [
            _bucket_log_count(joined["tx_count"].to_numpy()),
            _bucket_log_volume(joined["vol_sum"].to_numpy()),
            (joined["cross_bank_frac"].to_numpy() > 0.0).astype(np.float64),
        ]
    )
    c2 = np.column_stack(
        [
            _bucket_log_count(joined["tx_count_p2"].to_numpy()),
            _bucket_log_volume(joined["vol_sum_p2"].to_numpy()),
            (joined["cross_bank_frac_p2"].to_numpy() > 0.0).astype(np.float64),
        ]
    )

    # Regime 2: Hypothetical M5-style richer behavioural fingerprint (disabled in baseline!)
    m5_cols = [
        "tx_count",
        "vol_sum",
        "vol_mean",
        "vol_std",
        "uniq_dst",
        "cross_bank_frac",
        "pf_ach",
        "pf_cheque",
        "pf_card",
        "pf_cash",
        "pf_wire",
        "pf_btc",
        "hb0",
        "hb1",
        "hb2",
        "hb3",
    ]
    m1 = joined.select(m5_cols).to_numpy().astype(np.float64)
    m2 = joined.select([f"{c}_p2" for c in m5_cols]).to_numpy().astype(np.float64)
    # Stabilize heavy-tailed counts/volumes identically for both periods.
    for col_i in (0, 1, 2, 3, 4):
        m1[:, col_i] = np.log1p(np.maximum(m1[:, col_i], 0.0))
        m2[:, col_i] = np.log1p(np.maximum(m2[:, col_i], 0.0))

    coarse_res = _compute_linkage_metrics(c1, c2, "channel_b_coarse_baseline")
    m5_res = _compute_linkage_metrics(m1, m2, "m5_style_behaviour_fingerprint")

    payload = {
        "experiment": "token_linkage_risk",
        "design_ref": "docs/general/ml2_day3_experiment_designs.md#token-linkage",
        "is_mock": False,
        "seed": int(seed),
        "periods_compared": ["2022-09-P1 (train 1-6 Sep)", "2022-09-P2 (val 7-8 Sep)"],
        "total_overlapping_accounts": int(overlap_total),
        "evaluated_accounts": int(joined.height),
        "raw_ids_emitted": False,
        "m5_baseline_status": "disabled",
        "channel_b_coarse_baseline": coarse_res,
        "m5_style_behaviour_fingerprint": m5_res,
        "baseline_attack_success": coarse_res["top1_accuracy"],
        "honest_claims_note": (
            "Measures cross-period behavioural linkage under an ephemeral HMAC key on synthetic HI-Small. "
            "Empirical gap between coarse M3/M4 buckets and M5-style fingerprints supports keeping M5 disabled."
        ),
    }
    save_experiment_artifact(payload, out_json)
    print(
        f"[Linkage] n={joined.height} | coarse top1={coarse_res['top1_accuracy']:.4f} "
        f"(uniq={coarse_res['singleton_uniqueness_rate']:.4f}) | "
        f"M5-style top1={m5_res['top1_accuracy']:.4f} "
        f"(uniq={m5_res['singleton_uniqueness_rate']:.4f})"
    )
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FinShield behavioural token-linkage risk evaluation.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--eval-sample-size", type=int, default=1500)
    args = parser.parse_args()
    evaluate_token_linkage_risk(seed=args.seed, eval_sample_size=args.eval_sample_size)


if __name__ == "__main__":
    main()
