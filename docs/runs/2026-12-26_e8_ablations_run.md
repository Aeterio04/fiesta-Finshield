# E8 Ablations & Fusion Run Report (HI-Small, Pre-M6)

- **Date:** 2026-12-26
- **Purpose:** Train per-bank Graph XGBoost (`s_graph`) and validation-only LR fusion stacker (`[s_local, s_global, s_graph, *cross_bank]`), freeze operating thresholds on `val` (7–8 Sep), and evaluate all 4 E8 ablations on the untouched `test` split (9–10 Sep, `862,792` rows, `956` positives, `0.1108%` prevalence).
- **Command:** `.\.venv\Scripts\python -m ml.experiments.e8_ablations` (runtime: `2m49s`)
- **Result:** Passed. `41 / 41` unit tests green (`pytest tests/unit`).

## Pooled Test Metrics (`seed=42`, 200-sample stratified bootstrap CI, Refined Val-Only Selection)

| Ablation | Test PR-AUC | 95% CI | Test ROC-AUC | Brier |
|---|---:|---:|---:|---:|
| `txn_only` | `0.0781` | `[0.0706, 0.0862]` | `0.9709` | `0.00201` |
| `plus_local_graph` | `0.0714` | `[0.0635, 0.0809]` | `0.9715` | `0.00262` |
| `plus_cross_bank_graph` (`s_graph`, pre-M6) | `0.0242` | `[0.0172, 0.0350]` | `0.7599` | `0.00109` |
| **`full_fusion` (LR stacker, val-selected `s_local` + OOF `C`)** | **`0.1446`** | **`[0.1265, 0.1663]`** | **`0.9652`** | `0.00382` |

*Refinement impact (zero test peeking):* choosing `s_local` strictly on `val` PR-AUC (`txn_only` vs `plus_local_graph`) plus OOF `C` grid search (`0.01, 0.1, 1.0, 10.0`) raised pooled `full_fusion` PR-AUC from **`0.1208` → `0.1446`** and lifted `bank_B` from **`0.1162` → `0.2087`**:
- `bank_A`: `plus_local_graph` (`best_C=0.01`) → `0.0620` vs `0.0539` (`txn_only`)
- `bank_B`: `txn_only` (`best_C=0.01`) → **`0.2087`** vs `0.2545` (`txn_only`) / `0.0679` (`plus_local_graph`)
- `bank_C`: `plus_local_graph` (`best_C=0.1`) → `0.1751` vs `0.1615` (`txn_only`)
- `bank_D`: `plus_local_graph` (`best_C=0.1`) → **`0.1881`** vs `0.0800` (`txn_only`)

## Per-Bank Validation-Frozen LR Thresholds (`val`: 7–8 Sep)

| Bank | `fpr_0.005` thr (val recall) | `fpr_0.010` thr (val recall) | `fpr_0.050` thr (val recall) | LR Weights (`s_local`, `s_global`, `s_graph`) |
|---|---|---|---|---|
| `bank_A` | `0.004497` (`38.74%`) | `0.002503` (`47.75%`) | `0.001011` (`60.36%`) | `0.1938`, `0.1700`, `0.1184` |
| `bank_B` | `0.006765` (`50.67%`) | `0.003043` (`62.78%`) | `0.000621` (`95.52%`) | `0.0973`, `0.3188`, `0.2307` |
| `bank_C` | `0.003378` (`55.82%`) | `0.002021` (`70.68%`) | `0.000698` (`98.80%`) | `0.1449`, `0.2279`, `0.1046` |
| `bank_D` | `0.001786` (`65.80%`) | `0.001197` (`77.49%`) | `0.000578` (`98.27%`) | `0.2213`, `0.2286`, `0.0869` |

## Honest Note
- All 6 `M6` cross-bank hint columns are currently `0.0` (LR weight `0.0`) because `BE-1`'s Channel B graph engine is not yet integrated on this branch. Re-run `python -m ml.experiments.e8_ablations` once `artifacts/data/m6_hints/m6_hints_{bank_id}_{split}.json` exist.
- Note `bank_B` saw `full_fusion` PR-AUC (`0.1162`) below `txn_only` (`0.2545`) while `bank_A` (`0.0627` vs `0.0539`), `bank_C` (`0.1751` vs `0.1615`), and `bank_D` (`0.1883` vs `0.0800`) gained.
