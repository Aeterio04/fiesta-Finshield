# ML-2 Day 3 Handoff — E4, E5 MIA, Token Linkage & E7 Complete

- **Date:** 2026-12-26
- **From:** `ML-2` (`ml` branch)
- **To:** `BE-2`, `BE-3`, `ML-1`
- **Status:** Implemented, verified (`45 / 45` pytest green), and executed on real `HI-Small` data.
- **References:** Design → [ml2_day3_experiment_designs.md](../general/ml2_day3_experiment_designs.md); Results → [2026-12-26_ml2_day3_experiments_run.md](../runs/2026-12-26_ml2_day3_experiments_run.md).

## Completed Modules (All 36 `ml/` Files Now Implemented)

- `ml/experiments/e4_trust_robustness.py` → `artifacts/experiments/e4_trust_robustness.json`
- `ml/privacy/membership_inference.py` & `ml/experiments/e5_membership_inference.py` → `artifacts/experiments/e5_membership_inference.json`
- `ml/privacy/token_linkage.py` → `artifacts/experiments/token_linkage_risk.json`
- `ml/experiments/e7_heldout_typology.py` → `artifacts/experiments/e7_heldout_typology.json`
- `tests/unit/test_ml2_day3_privacy_and_experiments.py` (real-data tests covering E4 sign-flip detection, E5 overfit control + matched-distribution chance check, token linkage M5-vs-coarse privacy gap & zero raw IDs, and E7 `k>=2` release gate).

## Consumer Notes

### For `BE-3` (Dashboard Binding)
- **Page 2 (`2_federated_training.py`):** Bind trust vs. FedAvg table & round flag logs to `artifacts/experiments/e4_trust_robustness.json`.
- **Page 3 (`3_privacy.py`):** Bind MIA AUC & overfit stress test to `artifacts/experiments/e5_membership_inference.json` (always display full `privacy_context.record_level_summary` — never a bare epsilon) and token linkage panel to `artifacts/experiments/token_linkage_risk.json`.
- **Page 6 (`6_typology_demo.py`):** Bind separate `local_only_control`, `mlp_only_channel_a`, `graph_only_channel_b`, and `combined_fusion` curves to `artifacts/experiments/e7_heldout_typology.json`.

### For `BE-1` / `BE-2`
- All `ml/` modules (ML-1 + ML-2, Days 1–3) are now complete. Remaining `ml/` follow-up is **re-running `ml.experiments.e8_ablations`** once `BE-1` writes real `M6` hint files to `artifacts/data/m6_hints/`, plus Day 4 multi-seed verification (`[42, 1337, 2025]`).
