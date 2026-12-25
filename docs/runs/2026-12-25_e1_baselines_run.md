# Experiment E1 Run Report — Causal Shared Features & Local Baselines

- **Date:** 2026-12-25
- **Role / Branch:** `ML-1` / `ml`
- **Purpose:** Materialize train-only currency-aware scaling, causal (`t' < t`) 1h/6h/24h rolling windows, causal bank-local graph features, and run Experiment `E1` (Local XGBoost + Local-only MLP baselines with validation-only calibration/thresholding and top-5 XGBoost SHAP explanations).
- **Result:** **PASS** — Feature build completed in **106.117 s** (`schema_sha256 = cd154ec5dac8f90b49afcaee35593a3c9351f5586c988968e6be909e6083089b` identical across all 4 banks); `E1` completed in **272.240 s** (`seed = 42`, single-seed Day 2 run); `32 / 32` unit tests passing.

## 1. Feature Schema & Leakage Audit (`ml.features.schema`)

- **Shared Core (`55` features):** `13` transaction features (`log_amount_{paid,received}_scaled`, currency/format IDs, `currency_mismatch_flag`, `observed_conversion_ratio`, cyclical `hour`/`day`, `self_transfer_flag`) + `36` sender/receiver rolling window features (`1h`/`6h`/`24h`) + `6` causal flow features.
- **Local Graph (`6` features):** `local_in_degree`, `local_out_degree`, `local_unique_counterparties_24h`, `local_relay_indicator`, `local_flagged_neighbour_band_count`, `local_component_size`.
- **Leakage Controls Verified:**
  - Currency constants (`artifacts/data/currency_scaling_constants.json`) & MLP z-score scaler (`artifacts/data/mlp_feature_scaler.json`) fit strictly on `train` (`2022-09-01`–`06`), `allow_silent_usd_conversion = false`.
  - Rolling windows exclude same-minute and future rows (`t' < t`), verified shuffle-invariant within the same minute.
  - `local_flagged_neighbour_band_count` strictly reads train-period labels (`t' < 2022-09-07T00:00:00Z`), zero `val`/`test` label access.
  - Calibrators (Platt vs Isotonic selected via 3-fold stratified CV on `val`) and operating thresholds fit strictly on `val` (`7–8 Sep`); `test` (`9–10 Sep`) evaluated once.

## 2. Experiment E1 Results (`Test: 2022-09-09` to `2022-09-10`, Single Seed `42`)

Natural positive prevalence on test: `bank_A = 0.00119` (`261 / 219,173`), `bank_B = 0.00116` (`249 / 214,508`), `bank_C = 0.00101` (`217 / 214,506`), `bank_D = 0.00107` (`229 / 214,605`), pooled `0.00111` (`956 / 862,792`).

| Bank | Model | Features | Calibrator | Val PR-AUC | Test PR-AUC | Test ROC-AUC | Test Brier | Test Recall @ 1% FPR | Test Recall @ 5% FPR |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| `bank_A` | `LocalXGBoost` | 61 | isotonic | 0.1153 | 0.0373 | 0.8747 | 0.00219 | 0.429 | 0.529 |
| `bank_A` | `LocalXGBoost (shared)` | 55 | isotonic | 0.0424 | 0.0315 | 0.8707 | 0.00285 | 0.425 | 0.544 |
| `bank_A` | `LocalOnlyMLP` | 55 | isotonic | 0.0692 | 0.0376 | 0.8697 | 0.00163 | 0.467 | 0.674 |
| `bank_B` | `LocalXGBoost` | 61 | isotonic | 0.0728 | 0.0700 | 0.9792 | 0.00249 | 0.647 | 0.976 |
| `bank_B` | `LocalXGBoost (shared)` | 55 | isotonic | 0.1359 | 0.1617 | 0.9844 | 0.00177 | 0.843 | 0.980 |
| `bank_B` | `LocalOnlyMLP` | 55 | isotonic | 0.0738 | 0.0722 | 0.9748 | 0.00350 | 0.594 | 0.924 |
| `bank_C` | `LocalXGBoost` | 61 | isotonic | 0.1842 | 0.0950 | 0.9847 | 0.00229 | 0.737 | 0.982 |
| `bank_C` | `LocalXGBoost (shared)` | 55 | platt | 0.0693 | 0.1111 | 0.9838 | 0.00100 | 0.742 | 0.982 |
| `bank_C` | `LocalOnlyMLP` | 55 | platt | 0.1143 | 0.1985 | 0.9843 | 0.00124 | 0.894 | 0.991 |
| `bank_D` | `LocalXGBoost` | 61 | isotonic | 0.1299 | 0.0531 | 0.9854 | 0.00362 | 0.699 | 0.965 |
| `bank_D` | `LocalXGBoost (shared)` | 55 | isotonic | 0.1773 | 0.0881 | 0.9872 | 0.00363 | 0.790 | 0.991 |
| `bank_D` | `LocalOnlyMLP` | 55 | platt | 0.1821 | 0.1551 | 0.9846 | 0.00233 | 0.865 | 0.987 |

- **Mean per-bank Test PR-AUC:** `LocalXGBoost (61) = 0.0639`, `LocalXGBoost (55) = 0.0981`, `LocalOnlyMLP (55) = 0.1158`.
- **Pooled Test PR-AUC:** `LocalXGBoost (61) = 0.0617` (`ROC-AUC = 0.9707`), `LocalOnlyMLP (55) = 0.0684` (`ROC-AUC = 0.9660`).

## 3. Diagnostic Observations & Honest Disclosures

- **Why `XGB(55)` outperformed `XGB(61)` on Banks B–D:** SHAP inspection on `XGB(61)` showed heavy reliance on `local_flagged_neighbour_band_count` (`train`-only label signal accumulating through Day 6). That drove premature early stopping on Day 6 (`31–61` trees vs `52–128` trees on `XGB(55)`), whereas unseen `val`/`test` accounts have fewer train-period flagged neighbors. Keeping both `55`- and `61`-feature XGBoost scores in `e1_preds.parquet` makes this effect transparent for Day 3 `E8` ablations.
- **Honest scope:** Synthetic `HI-Small` dataset, single seed `42` (multi-seed verification runs Day 4), and SHAP values explain `LocalXGBoost` only — never `LocalOnlyMLP`, `GlobalMLP`, or fused scores.
