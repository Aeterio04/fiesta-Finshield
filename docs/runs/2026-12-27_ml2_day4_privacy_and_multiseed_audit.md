# ML-2 Day 4 Run Report — Privacy Invariants, 3-Seed E2/E3 & Honest-Claims Audit

- **Date:** 2026-12-27
- **Purpose:** Verify `P3` invariants, cumulative 3-cycle RDP accounting, 3-seed reproducibility (`[42, 1337, 2025]`) on `E2` & `E3`, and PRD §8.16 / §16 honest-claims + zero-PII compliance across all experiment JSONs.
- **Result:** **`55 / 55` tests pass** (`45` unit + `6` leakage integration + `4` privacy/claims integration in `tests/integration/test_privacy_invariants.py`); `e3_privacy_utility.json` generated locally; honest-claims audit green across all artifacts.

## Privacy Invariants (`tests/integration/test_privacy_invariants.py` — `4 / 4` passed)

- **`P3` masked-sum invariance:** Verified on real 4-bank `HI-Small` `GlobalMLP` deltas (`atol=1e-5, rtol=1e-4`), matches uniform `FedAvg`.
- **`P3` trust & dropout safety:** `TrustAwareAggregator` hard-rejects `is_masked_p3=True`; `SecAggSimAggregator` aborts cleanly on missing client.
- **Cumulative 3-cycle RDP persistence:** Monotonic across Cycles 1–3 (`save_state()` / `load_state()` round-trips), `record_level` and `client_level` isolated strictly.
- **Real-data MIA overfit positive control:** `pos_loss_AUC > 0.85`, `loss_gap > 0.20`.
- **Automated PRD §8.16 / §16 claims & zero-PII audit:** Passed across all `artifacts/experiments/*.json` (zero raw IDs/keys, zero bare `epsilon` values, `m5_baseline_status == "disabled"`, required disclaimers present).

## 3-Seed `E2` Federated Uplift (`[42, 1337, 2025]`, `artifacts/experiments/ml2_multiseed_summary.json`)

| Metric | Mean ± Std | Min – Max | Per-Seed (`42, 1337, 2025`) |
|---|---:|---:|---|
| Pooled Test `GlobalMLP` PR-AUC | **`0.0796 ± 0.0051`** | `0.0738 – 0.0837` | `[0.0813, 0.0738, 0.0837]` |
| Mean Per-Bank `GlobalMLP` PR-AUC | `0.0966 ± 0.0123` | `0.0825 – 0.1043` | `[0.0825, 0.1031, 0.1043]` |
| Pooled Uplift vs `LocalOnlyMLP` | `-0.0000 ± 0.0145` | `-0.0099 – +0.0166` | `[-0.0099, -0.0068, +0.0166]` |

*Honest note:* On standalone MLP PR-AUC across 3 seeds, `GlobalMLP` matches `LocalOnlyMLP` mean (`0.0796` vs `0.0796`) with **2.4× lower variance** (`±0.0051` vs `±0.0121`) — real pooled gains arrive from combining `GlobalMLP` + `LocalXGBoost` + `GraphXGBoost` in **`full_fusion` (`0.1197 ± 0.0250`)**.

## 3-Seed `E3` Privacy-Utility Curves (`[42, 1337, 2025]`)

| Point | Mode | Privacy Unit | `δ` | Mean `ε` (RDP) | Pooled Test PR-AUC |
|---|---|---|---:|---:|---:|
| `P0_baseline` | `P0` | `none` | — | `None` (no DP) | `0.0241 ± 0.0018` |
| `P1_client_nm1.2` | `P1` | `participating_client` | `0.05` | `3.475` | `0.0018 ± 0.0007` |
| `P2_record_nm2.0` | `P2` | `transaction_record` | `1e-5` | `0.424` | `0.0012 ± 0.0000` |
| `P2_record_nm1.1` | `P2` | `transaction_record` | `1e-5` | `1.285` | `0.0015 ± 0.0002` |
| `P2_record_nm0.7` | `P2` | `transaction_record` | `1e-5` | `4.256` | `0.0015 ± 0.0003` |

## 3-Cycle Cumulative RDP Verification (`configs/mlops_schedule.yaml`)

- `monotonic_record_level = True`, `monotonic_client_level = True`
- Cycle 1 (Days 1–2): `record_eps = 1.0102` (`δ=1e-5`, `75` steps) | `client_eps = 3.4755` (`δ=0.05`, `3` rounds)
- Cycle 2 (Days 1–4): `record_eps = 1.1209` (`δ=1e-5`, `150` steps) | `client_eps = 5.7761` (`δ=0.05`, `6` rounds)
- Cycle 3 (Days 1–6): `record_eps = 1.2201` (`δ=1e-5`, `225` steps) | `client_eps = 7.8057` (`δ=0.05`, `9` rounds)

## PRD §8.16 & §16 Honest-Claims Sign-Off Checklist

- `P0` never labelled privacy-preserving.
- Record-level `P2` DP explicitly distinguished from account/entity-level DP.
- No bare `epsilon` emitted anywhere; all paired with mechanism, privacy unit, `δ`, accountant, sample rate, and composition period.
- `P3` framed as prototype pairwise-mask simulation (no production SecAgg+ / dropout recovery).
- `N=4` trust scoring framed as experimental heuristic, not general Byzantine resilience.
- MIA AUC near `0.50` explicitly disclaimed as attack-specific (not proof of zero leakage).
- `M5` disabled and empirically justified via `token_linkage_risk.json` (`100%` uniqueness vs `0.67%`).
