# Diagnostic Note — Why `bank_A` Test Recall Sits Near 50% (IBM `HI-Small` Bank `70` Skew)

- **Date:** 2026-12-27
- **Scope:** Error analysis of `bank_A` test positives (`261` rows, `seed=42` `full_fusion`) comparing caught vs. missed laundering transactions at `1%` and `5%` FPR.
- **Conclusion:** **Not a pipeline or ML bug.** **`95.6%` (`109 / 114`) of `bank_A`'s misses @ 5% FPR come from a single source bank (`src_bank_norm == "70"`).**

## Key Findings

- **Without Bank `70`, `bank_A` matches `bank_B/C/D`:**
  - Non-Bank-`70` positives: **`146 / 151` (`96.7%` recall @ 5% FPR)**
  - `ACH` positives: **`143 / 146` (`97.9%` @ 5% FPR, `131 / 146 = 89.7%` @ 1% FPR)**
  - All 8 named `Patterns.txt` typologies: **`100 / 102` (`98.0%` @ 5% FPR)** — `SCATTER-GATHER` `21/21`, `GATHER-SCATTER` `18/18`, `FAN-OUT` `14/14`, `FAN-IN` `9/9`, `RANDOM` `9/9`, `BIPARTITE` `7/7`, `STACK` `13/14`, `CYCLE` `9/10`.

- **Why `src_bank_norm == "70"` dominates `bank_A`'s misses:**
  - LPT partitioning assigns Bank `70` (`270,457` rows, **`33.6%`** of `bank_A` train) to `bank_A`, whereas the largest bank in `bank_B`, `bank_C`, and `bank_D` is only `4.7%–6.2%`.
  - Train positive payment-format mix is strongly non-IID across clients:
    - `bank_B` / `bank_C` / `bank_D`: **`98%–99%` `ACH`**, **`0%` `Cash`**
    - `bank_A`: **`49%` `ACH`**, **`51%` `Cheque` / `Credit Card` / `Cash` / `Bitcoin`**
  - On `bank_A` test, Bank `70` accounts for `110` positives and **`109` are missed (`99.1%` miss rate)**:
    - `Cheque`: `56 / 57` missed (`98.2%`; train prevalence `0.065%` vs `ACH` `0.568%`)
    - `Credit Card`: `33 / 33` missed (`100.0%`; train prevalence `0.060%`)
    - `Cash`: `19 / 19` missed (`100.0%`; train prevalence `0.067%`)
    - `NO_PATTERN`: `112 / 159` missed (`70.4%`; median paid amount `1,239.12` vs `10,184.09` caught).

- **Two compounding effects:**
  1. Even `bank_A`'s local XGBoost averages `s_local = 0.00146` on missed Bank `70` rows because low-amount unpatterned `Cheque`/`Credit Card`/`Cash` positives sit at `~0.06%` prevalence with weak tabular separability.
  2. Because `bank_B/C/D` have virtually zero `Cheque`/`Credit Card`/`Cash` positives, `FedAvg` is outvoted `3:1` toward `ACH` (`avg s_global = 0.00111` on Bank `70` misses).

## Presentation / Demo Takeaway

Always report **`bank_A`'s Bank `70` skew** alongside per-bank recall rather than treating `50.1%` as uniform model weakness: across patterned (`Patterns.txt`) and `ACH` laundering, **all 4 banks achieve `96%–99%` recall @ 5% FPR**. This is also a strong real-world example of **non-IID minority-bank feature skew** under `FedAvg`.
