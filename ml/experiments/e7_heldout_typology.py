"""Experiment E7: Held-Out Typology / Emerging-Pattern Transfer (PRD §12.4).

Design reference: docs/general/ml2_day3_experiment_designs.md#e7.
Isolates detection recall across:
  1. Local-only MLP control (no FedAvg, no graph)
  2. Channel A Global MLP only (FedAvg, zero graph features)
  3. Channel B unsupervised cross-bank token-graph proxy (Graph XGBoost `s_graph` over
     local graph + unsupervised k>=2 HMAC token graph hints; zero laundering/pattern labels)
  4. Combined Fusion (val-only LR stacker combining [s_local, s_global, s_graph, *cross_bank])
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import time
from typing import Any

import numpy as np
import polars as pl
from sklearn.metrics import average_precision_score
import torch

from ml.experiments.runner import (
    load_seeds_config,
    save_experiment_artifact,
    set_all_seeds,
)
from ml.federated.client_mlp import FederatedClientMLP
from ml.federated.fedavg import FedAvgAggregator
from ml.features.cross_bank_features import (
    CROSS_BANK_FEATURE_COLUMNS,
    join_m6_hints_locally,
)
from ml.features.local_graph_features import LOCAL_GRAPH_COLUMNS
from ml.features.schema import (
    CONSORTIUM_CLIENTS,
    SHARED_CORE_COLUMNS,
    load_mlp_scaler,
    transform_for_mlp,
)
from ml.models.calibration import apply_calibrator, fit_calibrator, select_operating_thresholds
from ml.models.fusion import (
    FUSION_INPUT_COLUMNS,
    GraphXGBoostModel,
    LocalFusionStacker,
    build_fusion_matrix,
)
from ml.models.global_mlp import (
    build_global_mlp_from_config,
    get_clean_state_dict,
    load_clean_state_dict,
)
from ml.models.local_mlp import LocalOnlyMLPModel
from shared.schemas.messages import CorroborationBand, M6CrossBankHint


def _hmac_tok(key: bytes, entity_key: str, period: str = "2022-09-P1") -> str:
    return hmac.new(key, f"acct|{entity_key}|{period}".encode("utf-8"), hashlib.sha256).hexdigest()


@torch.no_grad()
def _predict_mlp(weights: dict[str, torch.Tensor], X: np.ndarray, batch_size: int = 8192) -> np.ndarray:
    model = build_global_mlp_from_config(input_dim=int(X.shape[1]))
    load_clean_state_dict(model, weights, check_finite=True)
    model.eval()
    n = int(X.shape[0])
    out = np.empty(n, dtype=np.float64)
    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        out[start:end] = torch.sigmoid(model(torch.as_tensor(X[start:end], dtype=torch.float32))).numpy().reshape(-1)
    return out


def _bucket_component_size(size: int) -> str:
    if size <= 1:
        return "1"
    if size <= 5:
        return "2_to_5"
    if size <= 15:
        return "6_to_15"
    if size <= 50:
        return "16_to_50"
    return "51_plus"


def _score_to_band(score: float) -> str:
    if score >= 0.80:
        return "critical"
    if score >= 0.55:
        return "high"
    if score >= 0.25:
        return "medium"
    return "low"


def _build_incremental_channel_b_hints(
    data_dir: Path,
    hmac_key: bytes,
) -> tuple[dict[str, dict[str, str]], dict[str, list[M6CrossBankHint]], dict[str, dict[str, Any]]]:
    """Build causal unsupervised k>=2 token-graph M6 hints incrementally across train/val/test.

    Processes each split once in chronological order (zero laundering labels or pattern sidecar):
      - `train` snapshot sees `train` edges only
      - `val` snapshot sees `train + val` edges only
      - `test` snapshot sees `train + val + test` edges only
    """
    token_banks: dict[str, set[str]] = defaultdict(set)
    in_deg: dict[str, int] = defaultdict(int)
    out_deg: dict[str, int] = defaultdict(int)
    parent: dict[str, str] = {}
    comp_size: dict[str, int] = {}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if comp_size[ra] < comp_size[rb]:
            ra, rb = rb, ra
        parent[rb] = ra
        comp_size[ra] += comp_size[rb]

    local_token_maps: dict[str, dict[str, str]] = {b: {} for b in CONSORTIUM_CLIENTS}
    hints_by_split: dict[str, list[M6CrossBankHint]] = {}
    meta_by_split: dict[str, dict[str, Any]] = {}
    cum_edges = 0
    seen_splits: list[str] = []

    for split in ("train", "val", "test"):
        seen_splits.append(split)
        for bank_id in CONSORTIUM_CLIENTS:
            df = pl.read_parquet(
                data_dir / f"{bank_id}_{split}.parquet",
                columns=["src_entity_key", "dst_entity_key", "dst_client"],
            )
            edges = df.select(["src_entity_key", "dst_entity_key", "dst_client"]).unique()
            cum_edges += edges.height
            for src_k, dst_k, dst_c in edges.iter_rows():
                st = local_token_maps[bank_id].get(src_k)
                if st is None:
                    st = _hmac_tok(hmac_key, src_k)
                    local_token_maps[bank_id][src_k] = st
                dt_tok = local_token_maps[bank_id].get(dst_k)
                if dt_tok is None:
                    dt_tok = _hmac_tok(hmac_key, dst_k)
                    local_token_maps[bank_id][dst_k] = dt_tok

                if st not in parent:
                    parent[st] = st
                    comp_size[st] = 1
                if dt_tok not in parent:
                    parent[dt_tok] = dt_tok
                    comp_size[dt_tok] = 1
                union(st, dt_tok)

                # Submitting bank observes BOTH endpoints of its own transaction;
                # receiving bank (dst_c) also participates in the cross-bank link.
                token_banks[st].add(bank_id)
                token_banks[dt_tok].add(bank_id)
                token_banks[dt_tok].add(str(dst_c))
                out_deg[st] += 1
                in_deg[dt_tok] += 1

        split_hints: list[M6CrossBankHint] = []
        for tok, banks in token_banks.items():
            if len(banks) < 2:
                continue  # k >= 2 distinct-client release gate (PRD §8.12)
            ind = in_deg[tok]
            outd = out_deg[tok]
            cs = comp_size[find(tok)]
            relay_signal = 1.0 if (ind >= 2 and outd >= 2) else (0.5 if (ind >= 1 and outd >= 1) else 0.0)
            deg_signal = min(np.log1p(ind + outd) / np.log1p(40.0), 1.0)
            bank_signal = min(len(banks) / 4.0, 1.0)
            struct_score = float(np.clip(0.45 * relay_signal + 0.35 * deg_signal + 0.20 * bank_signal, 0.0, 1.0))

            corr = CorroborationBand.THREE_PLUS_BANKS if len(banks) >= 3 else CorroborationBand.TWO_BANKS
            patterns: list[str] = []
            if ind >= 2 and outd >= 2:
                patterns.append("GATHER_SCATTER_OR_RELAY_STRUCT")
            elif outd >= 3:
                patterns.append("FAN_OUT_STRUCT")
            elif ind >= 3:
                patterns.append("FAN_IN_STRUCT")

            split_hints.append(
                M6CrossBankHint(
                    token=tok,
                    hint_version="e7_unsup_v1",
                    corroboration_band=corr,
                    seen_at_n_banks_band=corr.value,
                    component_size_bucket=_bucket_component_size(cs),
                    in_known_ring=bool(ind >= 2 and outd >= 2 and len(banks) >= 2),
                    graph_detector_score_band=_score_to_band(struct_score),
                    pattern_types=patterns,
                    expiry_bucket="2022-09-11T00",
                )
            )
        hints_by_split[split] = split_hints
        meta_by_split[split] = {
            "splits_included": list(seen_splits),
            "cumulative_unique_edges_processed": int(cum_edges),
            "unique_tokens": int(len(token_banks)),
            "k_ge_2_hints_released": int(len(split_hints)),
            "uses_labels": False,
            "uses_pattern_sidecar": False,
        }
        print(f"[E7-Graph] split={split} | tokens={len(token_banks)} | k>=2 hints={len(split_hints)}")

    return local_token_maps, hints_by_split, meta_by_split


def _recall_at_threshold(y_true: np.ndarray, probs: np.ndarray, thr: float) -> float:
    if y_true.size == 0 or int((y_true == 1).sum()) == 0:
        return 0.0
    preds = (probs >= float(thr)).astype(np.int32)
    return float(((preds == 1) & (y_true == 1)).sum() / int((y_true == 1).sum()))


def _summarize_channel(
    name: str,
    scores_by_bank: dict[str, dict[str, np.ndarray]],
    heldout_masks_val: dict[str, np.ndarray],
    heldout_masks_test: dict[str, np.ndarray],
    y_val_map: dict[str, np.ndarray],
    y_test_map: dict[str, np.ndarray],
    seeding_bank: str,
    seed: int,
) -> dict[str, Any]:
    """Calibrate & freeze thresholds strictly on val (excluding held-out typology on blind banks)."""
    per_bank: dict[str, Any] = {}
    blind_hits_01, blind_hits_05, blind_tot = 0, 0, 0
    blind_all_y, blind_all_p = [], []

    for b in CONSORTIUM_CLIENTS:
        vp = scores_by_bank[b]["val"]
        tp = scores_by_bank[b]["test"]
        yv = y_val_map[b]
        yt = y_test_map[b]
        h_val = heldout_masks_val[b]
        h_test = heldout_masks_test[b]

        # Blind banks never see held-out typology positives during calibration/threshold freeze.
        cal_mask = np.ones(yv.shape[0], dtype=bool) if b == seeding_bank else (~h_val)
        cal = fit_calibrator(vp[cal_mask], yv[cal_mask], fit_split_name="val", method="platt", seed=seed)
        vp_cal = apply_calibrator(cal, vp[cal_mask])
        tp_cal = apply_calibrator(cal, tp)
        thr = select_operating_thresholds(yv[cal_mask], vp_cal, fit_split_name="val", fpr_targets=(0.01, 0.05))

        t01 = thr["fpr_0.010"]["threshold"]
        t05 = thr["fpr_0.050"]["threshold"]
        held_rec_01 = _recall_at_threshold(yt[h_test], tp_cal[h_test], t01)
        held_rec_05 = _recall_at_threshold(yt[h_test], tp_cal[h_test], t05)
        n_held_test = int(h_test.sum())

        per_bank[b] = {
            "role": "seeding_bank" if b == seeding_bank else "blind_peer",
            "heldout_test_rows": n_held_test,
            "heldout_recall_at_1pct_fpr": held_rec_01,
            "heldout_recall_at_5pct_fpr": held_rec_05,
            "overall_test_pr_auc": float(average_precision_score(yt, tp_cal)),
            "val_threshold_1pct_fpr": float(t01),
            "val_threshold_5pct_fpr": float(t05),
        }

        if b != seeding_bank:
            blind_hits_01 += int(((tp_cal[h_test] >= t01) & (yt[h_test] == 1)).sum())
            blind_hits_05 += int(((tp_cal[h_test] >= t05) & (yt[h_test] == 1)).sum())
            blind_tot += n_held_test
            blind_all_y.append(yt)
            blind_all_p.append(tp_cal)

    return {
        "channel": name,
        "seeding_bank_heldout_recall_at_1pct_fpr": per_bank[seeding_bank]["heldout_recall_at_1pct_fpr"],
        "seeding_bank_heldout_recall_at_5pct_fpr": per_bank[seeding_bank]["heldout_recall_at_5pct_fpr"],
        "blind_peers_pooled_heldout_rows": int(blind_tot),
        "blind_peers_heldout_recall_at_1pct_fpr": float(blind_hits_01 / max(blind_tot, 1)),
        "blind_peers_heldout_recall_at_5pct_fpr": float(blind_hits_05 / max(blind_tot, 1)),
        "blind_peers_pooled_overall_test_pr_auc": float(
            average_precision_score(np.concatenate(blind_all_y), np.concatenate(blind_all_p))
        ),
        "per_bank": per_bank,
    }


def run_e7_heldout_typology(
    data_dir: Path = Path("artifacts/data"),
    features_dir: Path = Path("artifacts/data/features"),
    out_json: Path = Path("artifacts/experiments/e7_heldout_typology.json"),
    typology: str = "GATHER-SCATTER",
    seeding_bank: str = "bank_D",
    phase1_rounds: int = 4,
    phase2_rounds: int = 4,
    local_epochs: int = 1,
    seed: int | None = None,
) -> dict[str, Any]:
    """Run E7 isolating Local-Only, Channel A MLP, Channel B Graph, and Combined Fusion."""
    torch.set_num_threads(2)
    t0 = time.perf_counter()
    eff_seed = int(seed if seed is not None else load_seeds_config().get("primary_seed", 42))
    set_all_seeds(eff_seed)

    schema_manifest = json.loads((data_dir / "feature_schema_manifest.json").read_text(encoding="utf-8"))
    mlp_scaler = load_mlp_scaler(data_dir / "mlp_feature_scaler.json")
    schema_ver = str(schema_manifest.get("feature_schema_version", "v1.0.0"))

    pm = pl.read_parquet(data_dir / "pattern_memberships.parquet")
    heldout_ids = set(
        pm.filter((~pl.col("is_in_tail")) & (pl.col("typology") == typology))["raw_row_id"].to_list()
    )
    if not heldout_ids:
        raise ValueError(f"No non-tail pattern rows found for typology={typology!r}.")

    bank_data: dict[str, dict[str, dict[str, Any]]] = {}
    heldout_val_masks: dict[str, np.ndarray] = {}
    heldout_test_masks: dict[str, np.ndarray] = {}
    y_val_map: dict[str, np.ndarray] = {}
    y_test_map: dict[str, np.ndarray] = {}
    counts_summary: dict[str, dict[str, int]] = {}

    for b in CONSORTIUM_CLIENTS:
        bank_data[b] = {}
        counts_summary[b] = {}
        for split in ("train", "val", "test"):
            sh = pl.read_parquet(features_dir / f"{b}_{split}_shared.parquet")
            lg = pl.read_parquet(features_dir / f"{b}_{split}_local_graph.parquet")
            rids = sh["raw_row_id"].to_numpy()
            mask = np.isin(rids, list(heldout_ids))
            bank_data[b][split] = {
                "X": transform_for_mlp(sh.select(SHARED_CORE_COLUMNS), mlp_scaler),
                "lg": lg.select(LOCAL_GRAPH_COLUMNS).to_numpy().astype(np.float32),
                "y": sh["is_laundering"].to_numpy().astype(np.int32),
                "raw_row_id": sh["raw_row_id"],
                "heldout_mask": mask,
            }
            counts_summary[b][split] = int(mask.sum())
        heldout_val_masks[b] = bank_data[b]["val"]["heldout_mask"]
        heldout_test_masks[b] = bank_data[b]["test"]["heldout_mask"]
        y_val_map[b] = bank_data[b]["val"]["y"]
        y_test_map[b] = bank_data[b]["test"]["y"]

    print(f"[E7] Typology={typology} | Seeding={seeding_bank} | Non-tail row counts={counts_summary}")

    input_dim = len(SHARED_CORE_COLUMNS)
    aggregator = FedAvgAggregator()
    clients = {
        b: FederatedClientMLP(bank_id=b, input_dim=input_dim, feature_schema_version=schema_ver)
        for b in CONSORTIUM_CLIENTS
    }

    # --- Phase 1: All 4 banks blind to held-out typology ---
    global_weights = get_clean_state_dict(build_global_mlp_from_config(input_dim=input_dim))
    for r in range(1, int(phase1_rounds) + 1):
        rid = f"p1_r{r:02d}"
        mver = f"e7_p1_v{r - 1}"
        updates, sw = [], {}
        for b_idx, b in enumerate(CONSORTIUM_CLIENTS):
            keep = ~bank_data[b]["train"]["heldout_mask"]
            client = clients[b]
            client.load_global_weights(global_weights, mver, schema_ver)
            dw, meta = client.train_local(
                bank_data[b]["train"]["X"][keep],
                bank_data[b]["train"]["y"][keep],
                round_id=rid,
                job_id="e7_phase1_blind",
                privacy_mode="P0",
                local_epochs=local_epochs,
                batch_size=2048,
                lr=1.0e-3,
                clip_norm=1.0,
                sample_weight_policy="bucketed",
                seed=eff_seed + r * 100 + b_idx,
            )
            updates.append(
                {
                    "bank_id": b,
                    "delta": dw,
                    "feature_schema_version": meta["feature_schema_version"],
                    "model_version": meta["model_version"],
                    "round_id": rid,
                    "privacy_mode": "P0",
                    "sample_weight_policy": meta["sample_weight_policy"],
                    "is_masked_p3": False,
                }
            )
            sw[b] = float(meta["effective_sample_weight"])
        global_weights, _ = aggregator.aggregate(
            global_weights, updates, sw,
            {"min_clients_quorum": 4, "expected_feature_schema_version": schema_ver, "expected_model_version": mver, "expected_round_id": rid},
        )

    # --- Phase 2: Seeding bank discovers typology; peers stay blind ---
    # 1. Channel A: Global MLP via FedAvg (zero graph features)
    for r in range(1, int(phase2_rounds) + 1):
        rid = f"p2_r{r:02d}"
        mver = f"e7_p2_v{r - 1}"
        updates, sw = [], {}
        for b_idx, b in enumerate(CONSORTIUM_CLIENTS):
            keep = np.ones(bank_data[b]["train"]["y"].shape[0], dtype=bool) if b == seeding_bank else (~bank_data[b]["train"]["heldout_mask"])
            client = clients[b]
            client.load_global_weights(global_weights, mver, schema_ver)
            dw, meta = client.train_local(
                bank_data[b]["train"]["X"][keep],
                bank_data[b]["train"]["y"][keep],
                round_id=rid,
                job_id="e7_phase2_seed",
                privacy_mode="P0",
                local_epochs=local_epochs,
                batch_size=2048,
                lr=1.0e-3,
                clip_norm=1.0,
                sample_weight_policy="bucketed",
                seed=eff_seed + 1000 + r * 100 + b_idx,
            )
            updates.append(
                {
                    "bank_id": b,
                    "delta": dw,
                    "feature_schema_version": meta["feature_schema_version"],
                    "model_version": meta["model_version"],
                    "round_id": rid,
                    "privacy_mode": "P0",
                    "sample_weight_policy": meta["sample_weight_policy"],
                    "is_masked_p3": False,
                }
            )
            sw[b] = float(meta["effective_sample_weight"])
        global_weights, _ = aggregator.aggregate(
            global_weights, updates, sw,
            {"min_clients_quorum": 4, "expected_feature_schema_version": schema_ver, "expected_model_version": mver, "expected_round_id": rid},
        )

    global_scores = {
        b: {
            "val": _predict_mlp(global_weights, bank_data[b]["val"]["X"]),
            "test": _predict_mlp(global_weights, bank_data[b]["test"]["X"]),
        }
        for b in CONSORTIUM_CLIENTS
    }

    # 2. Local-only MLP controls (no FedAvg; only seeding_bank sees typology)
    local_scores: dict[str, dict[str, np.ndarray]] = {}
    for b_idx, b in enumerate(CONSORTIUM_CLIENTS):
        keep = np.ones(bank_data[b]["train"]["y"].shape[0], dtype=bool) if b == seeding_bank else (~bank_data[b]["train"]["heldout_mask"])
        lm = LocalOnlyMLPModel(
            bank_id=b,
            input_dim=input_dim,
            feature_names=SHARED_CORE_COLUMNS,
            seed=eff_seed + b_idx,
            lr=1.0e-3,
            batch_size=1024,
            max_epochs=max(4, phase1_rounds + phase2_rounds),
            patience=3,
        )
        lm.fit(
            bank_data[b]["train"]["X"][keep],
            bank_data[b]["train"]["y"][keep],
        )
        local_scores[b] = {
            "val": lm.predict_proba(bank_data[b]["val"]["X"]),
            "test": lm.predict_proba(bank_data[b]["test"]["X"]),
        }

    # 3. Channel B: Unsupervised causal k>=2 HMAC token graph + GraphXGBoost (`s_graph`)
    hmac_key = secrets.token_bytes(32)
    tmaps, hints_by_split, hint_meta_by_split = _build_incremental_channel_b_hints(data_dir, hmac_key)
    hints_tr, hints_va, hints_te = hints_by_split["train"], hints_by_split["val"], hints_by_split["test"]
    hint_meta_tr, hint_meta_va, hint_meta_te = hint_meta_by_split["train"], hint_meta_by_split["val"], hint_meta_by_split["test"]

    graph_scores: dict[str, dict[str, np.ndarray]] = {}
    cb_mats: dict[str, dict[str, np.ndarray]] = {}
    graph_feat_names = list(LOCAL_GRAPH_COLUMNS) + list(CROSS_BANK_FEATURE_COLUMNS)

    for b in CONSORTIUM_CLIENTS:
        cb_mats[b] = {}
        for split, hints in (("train", hints_tr), ("val", hints_va), ("test", hints_te)):
            tx_df = pl.read_parquet(data_dir / f"{b}_{split}.parquet", columns=["raw_row_id", "src_entity_key", "dst_entity_key"])
            cb_df, _ = join_m6_hints_locally(tx_df, hints, local_token_map=tmaps[b])
            cb_mats[b][split] = cb_df.select(CROSS_BANK_FEATURE_COLUMNS).to_numpy().astype(np.float32)

        keep_tr = np.ones(bank_data[b]["train"]["y"].shape[0], dtype=bool) if b == seeding_bank else (~bank_data[b]["train"]["heldout_mask"])
        keep_va = np.ones(bank_data[b]["val"]["y"].shape[0], dtype=bool) if b == seeding_bank else (~bank_data[b]["val"]["heldout_mask"])

        Xg_tr = np.hstack([bank_data[b]["train"]["lg"], cb_mats[b]["train"]])[keep_tr]
        Xg_va = np.hstack([bank_data[b]["val"]["lg"], cb_mats[b]["val"]])
        Xg_te = np.hstack([bank_data[b]["test"]["lg"], cb_mats[b]["test"]])

        gxgb = GraphXGBoostModel(bank_id=b, feature_names=graph_feat_names, seed=eff_seed)
        gxgb.fit(Xg_tr, bank_data[b]["train"]["y"][keep_tr], X_val=Xg_va[keep_va], y_val=bank_data[b]["val"]["y"][keep_va], val_split_name="val")
        graph_scores[b] = {"val": gxgb.predict_proba(Xg_va), "test": gxgb.predict_proba(Xg_te)}

    # 4. Combined Fusion (val-only LR stacker; blind banks exclude held-out typology in val!)
    fusion_scores: dict[str, dict[str, np.ndarray]] = {}
    for b in CONSORTIUM_CLIENTS:
        keep_va = np.ones(bank_data[b]["val"]["y"].shape[0], dtype=bool) if b == seeding_bank else (~bank_data[b]["val"]["heldout_mask"])
        X_fv = build_fusion_matrix(local_scores[b]["val"], global_scores[b]["val"], graph_scores[b]["val"], cb_mats[b]["val"])
        X_ft = build_fusion_matrix(local_scores[b]["test"], global_scores[b]["test"], graph_scores[b]["test"], cb_mats[b]["test"])
        stacker = LocalFusionStacker(bank_id=b, feature_names=FUSION_INPUT_COLUMNS, seed=eff_seed)
        stacker.fit(X_fv[keep_va], bank_data[b]["val"]["y"][keep_va], fit_split_name="val")
        fusion_scores[b] = {"val": stacker.predict_proba(X_fv), "test": stacker.predict_proba(X_ft)}

    # Summarize all 4 channels separately (PRD §12.4).
    comparison = {
        "local_only_control": _summarize_channel(
            "local_only_control", local_scores, heldout_val_masks, heldout_test_masks, y_val_map, y_test_map, seeding_bank, eff_seed
        ),
        "mlp_only_channel_a": _summarize_channel(
            "mlp_only_channel_a", global_scores, heldout_val_masks, heldout_test_masks, y_val_map, y_test_map, seeding_bank, eff_seed
        ),
        "graph_only_channel_b": _summarize_channel(
            "graph_only_channel_b", graph_scores, heldout_val_masks, heldout_test_masks, y_val_map, y_test_map, seeding_bank, eff_seed
        ),
        "combined_fusion": _summarize_channel(
            "combined_fusion", fusion_scores, heldout_val_masks, heldout_test_masks, y_val_map, y_test_map, seeding_bank, eff_seed
        ),
    }

    for k, v in comparison.items():
        print(
            f"[E7] {k:22s} | seed_rec@1%={v['seeding_bank_heldout_recall_at_1pct_fpr']:.4f} "
            f"| blind_rec@1%={v['blind_peers_heldout_recall_at_1pct_fpr']:.4f} "
            f"| blind_rec@5%={v['blind_peers_heldout_recall_at_5pct_fpr']:.4f} "
            f"| blind_PR-AUC={v['blind_peers_pooled_overall_test_pr_auc']:.4f}"
        )

    payload = {
        "experiment": "E7_heldout_typology",
        "design_ref": "docs/general/ml2_day3_experiment_designs.md#e7",
        "is_mock": False,
        "seed": eff_seed,
        "held_out_typology": typology,
        "seeding_bank_id": seeding_bank,
        "phase1_rounds": int(phase1_rounds),
        "phase2_rounds": int(phase2_rounds),
        "typology_row_counts_non_tail": counts_summary,
        "channel_b_unsupervised_graph_meta": {
            "train": hint_meta_tr,
            "val": hint_meta_va,
            "test": hint_meta_te,
        },
        "comparison_summary": comparison,
        "elapsed_sec_total": round(time.perf_counter() - t0, 2),
        "honest_claims_note": (
            "Channel A MLP-only transfer, Channel B unsupervised cross-bank graph proxy, "
            "and Combined Fusion are reported separately so graph-detected hits are never "
            "attributed to federated MLP learning (PRD §12.4)."
        ),
    }
    save_experiment_artifact(payload, out_json)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FinShield E7 held-out typology transfer experiment.")
    parser.add_argument("--typology", type=str, default="GATHER-SCATTER")
    parser.add_argument("--seeding-bank", type=str, default="bank_D")
    parser.add_argument("--phase1-rounds", type=int, default=4)
    parser.add_argument("--phase2-rounds", type=int, default=4)
    parser.add_argument("--out-json", type=str, default="artifacts/experiments/e7_heldout_typology.json")
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()
    run_e7_heldout_typology(
        typology=args.typology,
        seeding_bank=args.seeding_bank,
        phase1_rounds=args.phase1_rounds,
        phase2_rounds=args.phase2_rounds,
        out_json=Path(args.out_json),
        seed=args.seed,
    )


if __name__ == "__main__":
    main()
