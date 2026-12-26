# ML-1 Day 4 Sign-Off Handoff — Multi-Seed Verified & Leakage Audit Green

- **Date:** 2026-12-27
- **From:** `ML-1` (`ml` branch)
- **To:** `BE-1`, `BE-2`, `BE-3`, `ML-2`
- **Status:** Complete & signed off (`51 / 51` unit + integration tests green). Run report: [2026-12-27_ml1_day4_multiseed_and_leakage_audit.md](../runs/2026-12-27_ml1_day4_multiseed_and_leakage_audit.md).

## Frozen Verified Artifacts (Local `artifacts/`)

- `artifacts/experiments/e1_baselines.json` (primary `seed=42`)
- `artifacts/experiments/e8_ablations.json` (primary `seed=42`, refreshed with fixed threshold lookup keys)
- `artifacts/experiments/investigation_alerts.json` (zero raw IDs, XGBoost-only top-5 SHAP)
- `artifacts/experiments/ml1_multiseed_summary.json` (3-seed `[42, 1337, 2025]` mean/std/min/max)
- `artifacts/data/dataset_profile.json` & `split_manifest.json` (reconciled exactly against raw `HI-Small_Trans.csv`)

## Live-Data Integration Contract (Ready for `BE-1`)

When `BE-1` starts emitting real `M6CrossBankHint` payloads, drop them into `artifacts/data/m6_hints/m6_hints_{bank_id}_{split}.json` (plus per-bank token maps at `artifacts/models/token_map_{bank_id}.json`) and re-run:

```powershell
.\.venv\Scripts\python -m ml.experiments.e8_ablations
.\.venv\Scripts\python -m ml.experiments.runner
.\.venv\Scripts\python -m pytest tests\integration\test_leakage_and_chronology.py -v
```
