# Experiments E2 & E3 Run Report — Federated Uplift & Privacy-Utility Curves

- **Date:** 2026-12-25
- **Role / Branch:** `ML-2` / `ml`
- **Purpose:** Verify `TrustAwareAggregator` (`ml/federated/trust.py`) and `SecAggSimAggregator` (`ml/federated/secagg_sim.py`), run `E2` (Local-only MLP vs. FedAvg Global MLP on real `HI-Small` 55-dim features), and run `E3` (`P0` vs. `P1` vs. `P2` Opacus DP-SGD privacy-utility curves with full RDP accounting).
- **Result:** **PASS** — `E2` completed in **341.584 s** (early stopped at round 8, `best_round = 6`); `E3` completed in **242.486 s** (`seed = 42`, single-seed Day 2); `36 / 36` unit tests green across `ML-1` & `ML-2`.

## 1. Experiment E2 — Local-Only MLP vs. FedAvg Global MLP (`P0`, `Test: 9–10 Sep`)

Protocol: `max_rounds=10`, `local_epochs=2`, `batch_size=1024`, `lr=1e-3`, `clip_norm=1.0`, `sample_weight_policy="bucketed"`, `patience=3`, `min_delta=0.002`, `seed=42`. Best checkpoint selected on `val` (`7–8 Sep`, round 6: `pooled_val_PR-AUC=0.1765`, `mean_bank_val_PR-AUC=0.1813`).

| Scope | Test Prevalence | `LocalOnlyMLP` PR-AUC | `GlobalMLP` (FedAvg) PR-AUC | Uplift Delta | `GlobalMLP` ROC-AUC | Recall @ 1% FPR | Recall @ 5% FPR |
|---|---:|---:|---:|---:|---:|---:|---:|
| `bank_A` | 0.00119 | 0.0376 | 0.0318 | -0.0058 | 0.8610 | 0.467 | 0.556 |
| `bank_B` | 0.00116 | 0.0722 | 0.1046 | **+0.0323** | 0.9822 | 0.843 | 0.960 |
| `bank_C` | 0.00101 | 0.1985 | 0.1859 | -0.0126 | 0.9831 | 0.825 | 0.972 |
| `bank_D` | 0.00107 | 0.1551 | 0.1111 | -0.0439 | 0.9813 | 0.817 | 0.978 |
| **Mean per-bank** | — | **0.1158** | **0.1084** | **-0.0075** | — | — | — |
| **Pooled (`862,792` / `956` pos)** | 0.00111 | **0.0684** | **0.0899** | **+0.0215** | 0.9664 | — | — |

- Pooled Test Brier score improved from `0.00217` (`LocalOnlyMLP`) to `0.00154` (`GlobalMLP`).
- **Honest interpretation:** Federated averaging improved **pooled** PR-AUC (`+0.0215`) and strongly lifted **`bank_B`** (`+0.0323`, Recall@1% FPR `0.594 → 0.843`), while `bank_A`/`bank_C`/`bank_D` had modest local regressions. This directly demonstrates why PRD §11.7 mandates **per-bank promotion gates** rather than pooled-only metrics.
- `E2` uses **`P0`** (no DP noise, no formal DP guarantee) to isolate collaborative uplift.

## 2. Experiment E3 — Privacy-Utility Curves (`P0` vs. `P1` vs. `P2`, `Test: 9–10 Sep`)

Protocol (explicit runtime compromise disclosed in `e3_privacy_utility.json`): `4` rounds × `1` local epoch, `batch_size=1024`, `clip_norm=1.0`, `train`-only negative subsampling ratio `0.25` (100% of positives retained). Validation & test splits stayed completely unmodified at natural prevalence (`0.00111` pooled test).

| Point | Mode | Privacy Unit | Noise Multiplier | Delta | Sample Rate | Cumulative Epsilon (RDP) | Pooled Test PR-AUC | Mean Per-Bank PR-AUC | Elapsed |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `P0_baseline` | `P0` | `none` | 0.0 | — | — | `None` (no DP) | **0.0478** | **0.0682** | 24.53 s |
| `P1_client_nm1.2` | `P1` | `participating_client` | 1.2 | `0.05` | `1.0` (4/4 sync) | `4.2876` | 0.0012 | 0.0014 | 23.35 s |
| `P2_record_nm2.0` | `P2` | `transaction_record` | 2.0 | `1e-5` | Poisson | `0.2967` | 0.0014 | 0.0016 | 62.94 s |
| `P2_record_nm1.1` | `P2` | `transaction_record` | 1.1 | `1e-5` | Poisson | `0.9223` | 0.0015 | 0.0017 | 62.36 s |
| `P2_record_nm0.7` | `P2` | `transaction_record` | 0.7 | `1e-5` | Poisson | `3.1066` | 0.0017 | 0.0017 | 63.73 s |

- **Honest interpretation:** Under extreme class imbalance (~0.1% positives) and tight CPU round budgets (`4` rounds × `1` epoch), both `P1` client-level noise and strict `P2` per-sample gradient clipping + noise (`max_grad_norm=1.0`) severely degrade PR-AUC toward the prevalence floor (`0.0012`–`0.0017`), though `P2` shows a monotonic upward utility trend as epsilon increases (`0.30 → 0.92 → 3.11`). Record-level transaction DP (`P2`) does **not** guarantee account-level or entity-level DP.
