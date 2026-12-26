# ML-2 Day 3 Experiment Run Report (HI-Small)

- **Date:** 2026-12-26
- **Purpose:** Execute E4, E5 (including Opacus P2 DP-SGD & overfit stress test), token-linkage risk, and E7 against real `HI-Small` artifacts and production ML modules.
- **Design Reference:** [ml2_day3_experiment_designs.md](../general/ml2_day3_experiment_designs.md) (protocols not repeated here).
- **Result:** All 4 experiments completed cleanly; `45 / 45` unit tests pass (`pytest tests/unit`).

## E4 — Trust Robustness (`444.35s`, `artifacts/experiments/e4_trust_robustness.json`)

| Scenario | `FedAvg` PR-AUC (ROC-AUC) | `TrustAware` PR-AUC (ROC-AUC) | Attacker Detection | Honest FP Rate |
|---|---:|---:|---:|---:|
| `honest_baseline` | `0.1033` (`0.9587`) | `0.1033` (`0.9587`) | — | `0.0%` |
| `label_flip_poison` | `0.0308` (`0.9352`) | `0.0652` (`0.9503`) | `66.7%` (`4/6` rounds) | `0.0%` |
| `scaled_sign_flip_attack` | `0.0375` (`0.9466`) | `0.0882` (`0.9608`) | `100.0%` (`6/6` rounds) | `0.0%` |
| `honest_non_iid_shift` | `0.0950` (`0.9514`) | `0.0950` (`0.9514`) | — | `0.0%` |

## E5 — Membership Inference (`artifacts/experiments/e5_membership_inference.json`, refined)

| Model | `loss_AUC` (vs test) | `lr_AUC` (vs test) | `lr_AUC` (`vs val`, low drift) | Positive-Only `loss_AUC` |
|---|---:|---:|---:|---:|
| `local_mlp_bank_A_p0` | `0.5413` | `0.5428` | — | — |
| `global_mlp_e2_p0` | `0.5437` | `0.5403` | `0.5857` | — |
| `global_mlp_p2_dp_sgd` (`ε=4.362`, `δ=1e-5`, RDP, `6` rounds, `val_PR-AUC=0.0013`) | `0.4233` | `0.6057` | **`0.5409`** | — |
| `overfit_stress_test` (`dropout=0.0`, `120` epochs) | `0.4957` | `0.5636` | — | **`0.8892`** |

- `stress_test_detected_leakage`: **`true`**. Low-drift `train vs val` `lr_AUC` (`0.5409` vs `0.6057` `vs test`) confirms temporal shift drives the higher `P2` test `lr_AUC`, not loss memorization (`loss_AUC=0.4233`). Honest caveat: Opacus per-sample clipping (`max_grad_norm=1.0`, `noise=0.75`) still underfits `0.07%` prevalence (`val_PR-AUC=0.0013`).

## Token Linkage Risk (`artifacts/experiments/token_linkage_risk.json`)

- Overlapping real accounts evaluated: `1,500` (out of `8,533`); `raw_ids_emitted = false`, `m5_baseline_status = "disabled"`.

| Regime | Top-1 Accuracy | Top-5 Accuracy | MRR | Amplification vs Random | Singleton Uniqueness |
|---|---:|---:|---:|---:|---:|
| `channel_b_coarse_baseline` | `0.27%` | `0.47%` | `0.0067` | `4.0×` | `0.67%` |
| `m5_style_behaviour_fingerprint` | `4.27%` | `11.47%` | `0.0870` | `64.0×` | `100.0%` |

## E7 — Held-Out Typology `GATHER-SCATTER` (`582.93s`, `artifacts/experiments/e7_heldout_typology.json`)

- Seeding bank: `bank_D` (`32` held-out test rows); blind peers: `bank_A..C` (`95` held-out test rows); test-time unsupervised graph: `1,586,134` unique edges, `515,078` tokens, `250,364` `k≥2` hints released (`uses_labels=false`).

| Channel | Seeding Recall@1% FPR | Blind Recall@1% FPR | Blind Recall@5% FPR | Blind Overall Test PR-AUC |
|---|---:|---:|---:|---:|
| `local_only_control` | `78.12%` | `89.47%` | `95.79%` | `0.0741` |
| `mlp_only_channel_a` | `78.12%` | `84.21%` | `95.79%` | `0.1078` |
| `graph_only_channel_b` | `31.25%` | `22.11%` | `36.84%` | `0.0193` |
| **`combined_fusion`** | **`93.75%`** | **`91.58%`** | **`98.95%`** | **`0.1038`** |

## E7 — Held-Out Typology `CYCLE` (`artifacts/experiments/e7_heldout_typology_cycle.json`)

- Seeding bank: `bank_D` (`18` held-out test rows); blind peers: `bank_A..C` (`37` held-out test rows); same unsupervised causal graph (`250,364` `k≥2` hints, `uses_labels=false`).

| Channel | Seeding Recall@1% FPR | Blind Recall@1% FPR | Blind Recall@5% FPR | Blind Overall Test PR-AUC |
|---|---:|---:|---:|---:|
| `local_only_control` | `94.44%` | `86.49%` | `94.59%` | `0.0872` |
| `mlp_only_channel_a` | `94.44%` | `81.08%` | **`97.30%`** | `0.1108` |
| `graph_only_channel_b` | `38.89%` | `13.51%` | `27.03%` | `0.0171` |
| **`combined_fusion`** | **`94.44%`** | **`91.89%`** | `94.59%` | **`0.1186`** |
