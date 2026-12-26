# ML-2 Day 3 Experiment & Real-Service Test Designs

authoritative design reference for **E4**, **E5**, **Token Linkage Risk**, and **E7** (PRD §8.10–8.13, §12.4–12.6). Run reports under `docs/runs/` reference this file rather than repeating experimental protocols.

All experiments run on the pinned real **IBM AML-Data `HI-Small`** artifacts (`artifacts/data/bank_{A..D}_{train,val,test}.parquet`, 55-column causal shared features, `pattern_memberships.parquet` with `is_in_tail == False`) and exercise the **production ML modules** directly (`GlobalMLP`, `FederatedClientMLP`, `FedAvgAggregator`, `TrustAwareAggregator`, `train_client_dp`, `CumulativePrivacyAccountant`, `LocalOnlyMLPModel`, `GraphXGBoostModel`, `LocalFusionStacker`).

---

## E4 — Poisoning & Non-IID Trust-Aware Robustness (`ml/experiments/e4_trust_robustness.py`)

- **Goal:** Test whether `TrustAwareAggregator` (dual-trigger clipped-delta median/MAD + cosine similarity) mitigates realistic compromised-client updates on `HI-Small` without unfairly penalizing honest non-IID banks.
- **Setup:** 4-bank synchronous FL (`bank_A`–`bank_D`, `P0` clipped deltas with `clip_norm=1.0`, `local_epochs=1`, `rounds=6`, `batch_size=2048`, `seed=42`, `sample_weight_policy="bucketed"`). To keep 48 full rounds tractable on CPU, each bank trains on **100% of its real laundering positives** plus a stratified real negative sample capped at `200,000` rows/bank (full `3.25M` available via `--max-train-rows 0`). Evaluation strictly uses **100% untouched `val`** (7–8 Sep) for round tracking and **100% untouched `test`** (9–10 Sep) for final metrics (`PR-AUC`, `ROC-AUC`, per-bank recall at a `1%` FPR budget frozen on `val`, trust-weight trajectory, `flagged_clients`, and `honest_false_penalty_rate`).
- **Scenarios (each compares `FedAvgAggregator` vs. `TrustAwareAggregator`):**
  1. `honest_baseline` — All 4 banks train honestly on their real `HI-Small` partitions. Measures any clean-setting utility drop and honest false-penalty rate.
  2. `label_flip_poison` — `bank_D` flips binary labels (`y -> 1 - y`) on its training batch before computing local updates, simulating corrupted analyst labels or sabotage.
  3. `scaled_sign_flip_attack` — `bank_D` submits a sign-flipped, amplified gradient delta (`-5.0 * delta_D`) subsequently re-clipped to `clip_norm=1.0`, simulating a stealthy adversary that obeys the Gate 1 norm bound.
  4. `honest_non_iid_shift` — No attacker; `bank_A` trains on a realistic skewed local slice (first `45%` chronological slice when capped, or dominant payment-format subset when run on full train) to stress-test whether median/MAD over `N=4` clients falsely flags an honest shifted institution.
- **Honest-Claim Boundary:** `N=4` median/MAD statistics are fragile; this tests an experimental robustness heuristic, **not** general Byzantine resilience.

---

## E5 — Membership Inference Attack & Overfit Stress Test (`ml/privacy/membership_inference.py`, `ml/experiments/e5_membership_inference.py`)

- **Goal:** Quantify whether a black-box attacker observing model outputs can distinguish training members (`train`, 1–6 Sep) from non-members (`test`, 9–10 Sep) on real `HI-Small` transactions, compare `P0` vs. `P2` (Opacus DP-SGD), and verify the attack itself has strong detection power via a controlled overfit stress test.
- **Attack Features (per transaction, class-balanced evaluation):** `[predicted_prob, confidence_max_p, binary_cross_entropy_loss, abs_logit_distance_from_boundary]`.
- **Attackers Evaluated (both reported):**
  1. **Loss-threshold attack (unsupervised):** Predicts member when loss is below threshold; ROC-AUC directly measures confidence/loss memorization gap.
  2. **5-fold stratified Logistic Regression shadow-score attack:** Supervised distinguisher over the 4 attack features evaluated strictly out-of-fold; reports `attack_auc`, `tpr_at_1pct_fpr`, `tpr_at_5pct_fpr`, and **positive-laundering-only MIA AUC** (PRD §12.5).
- **Sampling Policy:** Class-balanced member/non-member evaluation sets drawn from real `HI-Small` (`n_neg_per_side=5000` + all available positives in `test`, matched in `train`, plus an all-row natural-prevalence negative vs. positive breakdown).
- **Target Models Tested:**
  1. `local_mlp_bank_A` (`P0`, non-federated baseline checkpoint `artifacts/models/local_mlp_bank_A.pt`)
  2. `global_mlp_e2_fedavg` (`P0`, federated non-DP checkpoint `artifacts/models/global_mlp_e2_fedavg.pt`)
  3. `global_mlp_p2_dp_sgd` (`P2`, freshly trained real 4-bank Opacus DP-SGD run via `train_client_dp` + `CumulativePrivacyAccountant` emitting full `(epsilon, delta, sample_rate, noise_multiplier, max_grad_norm, steps, privacy_unit="transaction_record")` metadata)
  4. `overfit_stress_test` (`P0`, `GlobalMLP(dropout=0.0)` intentionally trained for `60` epochs on a `2,000`-row real `bank_A` `train` subset containing real positives) — proves the MIA pipeline catches real memorization when present.
- **Honest-Claim Boundary:** An attack AUC near `0.50` shows *this specified attack* has weak discriminative power — it does **not** prove zero information leakage against all possible attacks. Record-level `P2` DP protects individual transaction rows, **not** entire accounts/entities.

---

## Token Linkage & Lookalike Risk (`ml/privacy/token_linkage.py`)

- **Goal:** Measure re-identification / cross-period linkage risk for HMAC-SHA-256 pseudonymized tokens on real `HI-Small` (`bank_{A..D}_accounts.parquet` + `train` 1–6 Sep vs. `val` 7–8 Sep), empirically justifying why **M5 Behaviour Sketch** remains disabled in the baseline (PRD §8.13).
- **Strict Hygiene:** Uses an ephemeral in-memory dev HMAC key (`key_version="v1"`, `token_period_id="2022-09-P1"` / `"2022-09-P2"`) inside the evaluator only; **zero raw account or entity IDs** appear in output artifacts or logs.
- **Cross-Period Linkage Simulation:** Active accounts present in both Period 1 (`train`) and Period 2 (`val`) are tokenized under separate period namespaces (`token_p1 != token_p2`). A simulated honest-but-curious server attempts nearest-neighbour matching (cosine similarity on standardized behavioural vectors) between Period 2 and Period 1 tokens across two exposure regimes:
  1. `channel_b_coarse_baseline` (M3/M4-equivalent coarse buckets: rounded log tx-count bucket, coarse volume bucket, binary cross-bank indicator).
  2. `m5_style_behaviour_fingerprint` (hypothetical richer sketch: exact tx count, mean/std paid amount, unique counterparty count, payment-format distribution vector, 4-bin hour-of-day histogram).
- **Metrics Reported:** `top1_accuracy`, `top5_accuracy`, `mrr`, `random_baseline_top1` (`1 / N_candidates`), `risk_amplification_vs_random`, and `singleton_uniqueness_rate` (fraction of tokens whose coarse fingerprint is globally unique, `k=1`).

---

## E7 — Held-Out Typology / Emerging-Pattern Transfer (`ml/experiments/e7_heldout_typology.py`)

- **Goal:** Isolate which collaboration channel detects an emerging AML typology (`Channel A` Global MLP transfer vs. `Channel B` unsupervised cross-bank graph structure vs. `Combined Fusion`) when **only one bank** receives labelled examples of that typology (PRD §12.4).
- **Typology & Seeding Bank:** Default **`GATHER-SCATTER`** (`is_in_tail == False`: `train=239` rows, `val=96` rows, `test=127` rows across all 4 banks). Designated seeding bank: **`bank_D`** (`73` train rows). Blind peer banks: **`bank_A`, `bank_B`, `bank_C`**. CLI flags allow testing other typologies (e.g., `CYCLE`).
- **Chronological & Supervision Isolation:**
  - **Phase 1 (All 4 banks blind):** Drop **all** `GATHER-SCATTER` `raw_row_id` rows from supervised training across `bank_A`–`bank_D`. Train `GlobalMLP` (blind) and `LocalOnlyMLP` (blind).
  - **Phase 2 (Single-bank discovery):** Restore real labelled `GATHER-SCATTER` rows **only** to `bank_D` in the later training phase (`bank_A`–`bank_C` remain blind to `GATHER-SCATTER` labels). Run:
    1. **Local-only control (`LocalOnlyMLP`)** — `bank_D` retrains with typology; `bank_A`–`bank_C` stay blind.
    2. **Channel A only (`GlobalMLP` via `FedAvgAggregator`)** — zero graph features, evaluated on held-out `GATHER-SCATTER` rows in untouched `test` (9–10 Sep) at the 3 blind banks (using `val`-frozen `1%` and `5%` FPR operating thresholds).
    3. **Channel B unsupervised cross-bank graph proxy (`GraphXGBoostModel` → `s_graph`)** — constructs an **unsupervised** directed account-token graph using real 4-bank edges from `train`/`val`/`test` (strictly causal per split, zero laundering or pattern labels!), derives `k >= 2` cross-bank node/component structural hints formatted as real `M6CrossBankHint` records, joins them locally via `join_m6_hints_locally()`, and trains `GraphXGBoostModel` (using only non-held-out typology labels on blind banks!) to emit `s_graph`.
    4. **Combined Fusion (`LocalFusionStacker` LR head)** — combines `[s_local, s_global, s_graph, *CROSS_BANK_FEATURE_COLUMNS]` fit strictly on `val` (with `GATHER-SCATTER` excluded from blind banks' `val` labels so there is zero leakage of the held-out typology into fusion weights!) and evaluated on untouched `test` `GATHER-SCATTER` rows.
- **Honest-Claim Boundary:** Reports `local_only_control`, `mlp_only_channel_a`, `graph_only_channel_b`, and `combined_fusion` **separately** for seeding vs. blind banks. Never attributes graph-detected hits to federated MLP learning.
