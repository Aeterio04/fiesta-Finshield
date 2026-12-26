# ML-1 Day 4 Run Report — Multi-Seed Verification & Leakage Audit (HI-Small)

- **Date:** 2026-12-27
- **Purpose:** Execute Day 4 ML-1 multi-seed reproducibility verification (`configs/seeds.yaml`: `[42, 1337, 2025]`) on `E1` and `E8`, and run the full real-data leakage, chronology, partition/tail, and pattern-sidecar integration audit.
- **Result:** **`51 / 51` tests pass** (`45` unit + `6 / 6` integration in `tests/integration/test_leakage_and_chronology.py`); `full_fusion` outperforms every baseline across all 3 seeds on both pooled PR-AUC and per-bank recall@1% FPR.

## Leakage & Chronology Audit (`tests/integration/test_leakage_and_chronology.py` — `6 / 6` passed in `4.59s`)

- Exact raw CSV → 4-bank split + `tail_audit.parquet` reconciliation (zero drops, zero duplicates, monotonic timestamps inside every split, strict half-open boundaries `1–6`, `7–8`, `9–10` Sep, tail `≥ 2022-09-11`).
- Pattern sidecar: all `3,209` rows `matched_unique`, all non-tail entries verified `is_laundering == 1`.
- Schema & forbidden fields: identical `schema_sha256` across `bank_A`–`bank_D`, finite values, zero target/ID/USD columns.
- Zero test-label leakage: currency constants & MLP scaler fit strictly on `train`; all calibrators & LR fusion stackers fit strictly on `val`; `investigation_alerts.json` has zero raw IDs and `explanation_source == "local_xgboost_only"`.
- Brute-force strictly-earlier (`t' < t`) 1h/6h/24h window causality spot-check passed on 15 real `bank_A` `val` rows.
- Live `M6CrossBankHint` join readiness verified on real `bank_A` rows (`raw_ids_emitted == False`, finite output).

## Multi-Seed Pooled Test PR-AUC (`[42, 1337, 2025]`, `artifacts/experiments/ml1_multiseed_summary.json`)

| Model / Ablation | Mean ± Std | Min – Max | Per-Seed Values (`42, 1337, 2025`) |
|---|---:|---:|---|
| `txn_only` (XGB 55) | `0.0686 ± 0.0091` | `0.0600 – 0.0781` | `[0.0781, 0.0600, 0.0676]` |
| `plus_local_graph` (XGB 61) | `0.0627 ± 0.0082` | `0.0550 – 0.0714` | `[0.0714, 0.0550, 0.0616]` |
| `local_only_mlp` (MLP 55) | `0.0796 ± 0.0121` | `0.0671 – 0.0912` | `[0.0912, 0.0806, 0.0671]` |
| `plus_cross_bank_graph` (`s_graph`, pre-M6) | `0.0202 ± 0.0037` | `0.0171 – 0.0242` | `[0.0242, 0.0192, 0.0171]` |
| **`full_fusion` (LR stacker)** | **`0.1197 ± 0.0250`** | **`0.0946 – 0.1446`** | **`[0.1446, 0.0946, 0.1200]`** |

## Multi-Seed Per-Bank Recall (`full_fusion` vs `txn_only`)

| Bank | `full_fusion` PR-AUC | `full_fusion` Rec@1% FPR | `txn_only` Rec@1% FPR | `full_fusion` Rec@5% FPR |
|---|---:|---:|---:|---:|
| `bank_A` | `0.0580 ± 0.0090` | **`50.06% ± 0.22%`** | `44.70% ± 4.27%` | `56.32% ± 0.00%` |
| `bank_B` | `0.1512 ± 0.0504` | **`83.94% ± 1.84%`** | `79.25% ± 7.45%` | `96.39% ± 1.39%` |
| `bank_C` | `0.1586 ± 0.0173` | **`86.79% ± 1.33%`** | `78.65% ± 3.49%` | `98.46% ± 0.27%` |
| `bank_D` | `0.1756 ± 0.0382` | **`87.19% ± 2.41%`** | `81.66% ± 2.66%` | `98.69% ± 0.44%` |

## Bug Fix Caught During Audit
- Fixed `e8_ablations.py` threshold lookup keys (`local_xgb` → `local_xgboost`, `local_xgb_shared` → `local_xgboost_shared_only`) matching `calibration_{bank_A..D}.json`, enabling real per-bank `txn_only` and `plus_local_graph` recall@FPR tracking.

## Honest Notes
- E8 uses the frozen `seed=42` `GlobalMLP` predictions (`artifacts/data/predictions/*_global_preds.parquet`) across seeds; variance reflects local XGBoost, local MLP, GraphXGBoost, calibration, and LR fusion stacker randomness.
- `M6` cross-bank columns remain neutral zeros until `BE-1` outputs live hints to `artifacts/data/m6_hints/`; re-running `python -m ml.experiments.e8_ablations` and `python -m ml.experiments.runner` picks them up automatically.
