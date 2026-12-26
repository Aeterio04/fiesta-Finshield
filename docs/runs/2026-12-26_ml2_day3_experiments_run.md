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

## E5 — Membership Inference (`38.12s`, `artifacts/experiments/e5_membership_inference.json`)

| Model | Loss Gap (`nm - m`) | Overall `loss_AUC` | Overall `lr_AUC` | Positive-Only `loss_AUC` | Positive-Only `lr_AUC` |
|---|---:|---:|---:|---:|---:|
| `local_mlp_bank_A_p0` | `+0.0180` | `0.5385` | `0.5352` | `0.5778` | `0.5375` |
| `global_mlp_e2_p0` | `-0.0196` | `0.5437` | `0.5403` | `0.4931` | `0.5174` |
| `global_mlp_p2_dp_sgd` (`ε=1.171`, `δ=1e-5`, RDP, `158` steps, `val_PR-AUC=0.0014`) | `-0.0002` | `0.5647` | `0.5917` | `0.4190` | `0.5734` |
| `overfit_stress_test` (`dropout=0.0`, `120` epochs) | `+0.3408` | `0.5260` | `0.5366` | **`0.8757`** | **`0.8718`** |

- `stress_test_detected_leakage`: **`true`**. Note: `global_mlp_p2_dp_sgd` after 2 noisy rounds is strongly underfit (`val_PR-AUC=0.0014`); mild overall `lr_AUC=0.5917` reflects temporal shift between `train` (Days 1–6) and `test` (Days 9–10) rather than loss memorization (`loss_gap=-0.0002`).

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
