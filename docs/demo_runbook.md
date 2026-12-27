# FinShield 5-Minute Demo Runbook

> **Doc-location note:** `AGENTS.md` §3 reserves root-level `docs/` for source-of-truth docs and `GETTING_STARTED.md`; this file is placed at `docs/demo_runbook.md` per Day 4 BE-3 sprint plan and explicit user instruction.

## Current Data & Implementation Status (Honest Claims — PRD 8.16 & 16)

| Component / Page | Status | Data Source |
|---|---|---|
| Pages 1–6 (`frontend/pages/*.py`) | Functional UI + RBAC | **MOCK DATA** — `artifacts/experiments/` does not exist locally, so all 6 pages fall back to `artifacts/mock/*.json` with explicit `MOCK DATA` banners. |
| Live Federated & Graph Trigger (`Consortium Operator` only) | Live (in-memory) | Deterministic mini-batch in `backend/orchestrator/demo_trigger.py` (2 inner FedAvg rounds, 1 Gate 1 egress block, 1 `k >= 2` release, 1 gate check; never mutates `production`). |
| In-Process Transport ACLs & Two-Gate Firewall | Live (tested) | `InProcessBus`, `EgressFirewall`, `IngressValidator`, `ChannelBReleaseGate`. |
| TLS 1.2/1.3 & mTLS (`NFR-SEC-01`) | **NOT IMPLEMENTED** | Neither `InProcessBus` nor `RedpandaBus` configures TLS/mTLS certificates. |
| Redpanda/Kafka Live Broker | Skipped locally | Default is `InProcessBus` (`test_redpanda_bus.py` skipped: no local broker). |
| Backend-Native P3 Pairwise-Mask SecAgg | **BLOCKED** in `backend/` | Lives in `ml/federated/secagg_sim.py` (`SecAggSimAggregator`); `backend/` aborts generically on client dropout. |

*Notice: Sidebar role selector is a **Demo Role Switch (not authentication)**. No central role can resolve raw bank identifiers.*

---

## Setup Commands (Windows PowerShell)

1. Verify Python environment and core imports:
```powershell
.\.venv\Scripts\python.exe -c "import streamlit, plotly, networkx, pydantic, polars, mlflow; print('imports OK')"
```

2. Verify the deterministic live demo trigger works offline (no server needed):
```powershell
.\.venv\Scripts\python.exe -c "from backend.orchestrator.demo_trigger import run_demo_cycle; r = run_demo_cycle(); print(r.run_id, round(r.duration_seconds, 4), r.rounds_completed, r.egress_block_rule, r.k_release_status, r.gate_decision)"
```

3. Run the release-readiness security & RBAC checks (optional pre-demo smoke test):
```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/test_rbac.py tests/integration/test_mlops_fault_drills.py -q -rs
```

4. Launch the Streamlit dashboard (run outside sandbox if opening in your own browser):
```powershell
.\.venv\Scripts\streamlit.exe run frontend/app.py --server.headless true --server.port 8501
```
Open `http://localhost:8501` in a browser.

---

## 5-Minute Live Demo Script

| Time | Segment | Action | Talking Points & Data Labels |
|---|---|---|---|
| **0:00–0:45** | **Three-Speed Pitch** | Open **Home** and **1. Consortium Overview**. | Explain Instant (bank-local event-time counters + scoring), Near-Real-Time (signed `M3`/`M4` → NetworkX token graph → `k >= 2` `M6` hints), and Periodic (2-simulated-day FedAvg + MLflow gates). Point out the **`MOCK DATA`** banner and synthetic HI-Small 4-bank disclaimer. |
| **0:45–1:45** | **Live Federated & Graph Trigger** | Open **2. Federated Training & MLOps**, keep role as `Consortium Operator`, click **Run Live Federated & Graph Cycle**. | Runs live in-memory (measured on Windows 11 Intel64 Family 6 Model 140, 8 CPUs, Python 3.12.3, 20 runs: min `0.0280s`, median `0.0321s`, max `0.0825s`). Show 2 inner FedAvg rounds, `k >= 2` release (`2_banks`), and `production` alias untouched. |
| **1:45–2:30** | **Firewall Rejection Audit** | Expand **Live Run Metadata** on Page 2, then open **3. Privacy & Security Audit**. | Show live Gate 1 egress rejection (`FORBIDDEN_FIELD`) and metadata-only `audit.log` (zero raw IDs, zero payload bodies). Show Page 3 separates record-level DP (P2 Opacus) from client-level DP (P1) — currently **`MOCK DATA`** on Page 3. |
| **2:30–3:30** | **Promotion & Rollback** | Return to **2. Federated Training & MLOps** and review **Model Registry Lineage**. | Walk through outer 2-sim-day cycles, per-bank regression gates (global gain cannot hide single-bank drop), and atomic rollback (`model + schema + calibration + threshold`). Note the baseline curve caveat on the Strategy toggle and that registry table uses **`MOCK DATA`** locally; fault drills are verified by `test_mlops_fault_drills.py`. |
| **3:30–4:30** | **Investigation: SHAP & Token Graph** | Open **4. Cross-Bank Intelligence**, then **5. Investigator Workbench**; switch role from `Bank A Investigator` to `Bank B Investigator`. | Page 4 shows token-only NetworkX graph (not a GNN) and `k >= 2` release (`MOCK DATA`). Page 5 shows fused/local/global/graph scores + **Top-5 SHAP (XGBoost only, not full-fusion)** and demonstrates Bank B sees zero Bank A alerts. |
| **4:30–5:00** | **Limitations & Wrap-Up** | Briefly open **6. Held-Out Typology Demo** (`MOCK DATA`). | Reiterate honest claims: synthetic data, 4 simulated banks, TLS `NFR-SEC-01` not implemented, single-seed/mock disclosures, and human-in-the-loop review only. |

---

## Reset Step (Between Rehearsals)

1. Stop Streamlit with `Ctrl+C`.
2. Restart Streamlit or clear browser session state (Streamlit keeps `st.session_state["demo_role"]` and `last_demo_cycle_result` in memory only; restarting resets everything cleanly).
3. Remove cached demo artifacts only if you passed a custom `--audit-dir` (by default `run_demo_cycle()` uses `tempfile.TemporaryDirectory()` and leaves no files behind). Do not delete `artifacts/mock/`.

---

## Fallback If Live Trigger Fails

1. Switch to CLI output directly:
```powershell
.\.venv\Scripts\python.exe -c "from backend.orchestrator.demo_trigger import run_demo_cycle; import json; r = run_demo_cycle(); print(json.dumps({'rounds': r.rounds_completed, 'egress_block': r.egress_block_rule, 'k_release': r.k_release_status, 'gate': r.gate_decision, 'duration_s': round(r.duration_seconds, 4), 'audit_count': len(r.audit_entries)}, indent=2))"
```
2. If the browser UI cannot bind port `8501`, use port `8502`:
```powershell
.\.venv\Scripts\streamlit.exe run frontend/app.py --server.headless true --server.port 8502
```
3. If the button is greyed out, verify the sidebar **Demo Role Switch** is set to `Consortium Operator` (button is intentionally disabled for all other roles).

---

## Measured Prototype Timings (Do Not Extrapolate to Production)

All timings measured on `Windows-11-10.0.26300-SP0 | Intel64 Family 6 Model 140 Stepping 1, GenuineIntel | CPUs: 8 | Python: 3.12.3`:
- **Live demo trigger (`run_demo_cycle`, 20 runs, built-in mini-batch):** min `0.0280s` | median `0.0321s` | max `0.0825s` (1 unique outcome).
- **In-process scoring (`EventTimeCounters` + `BankModelService` stub scorer, `n = 200` txns):** median `0.938 ms` | p95 `1.802 ms` | max `2.526 ms` (no trained ML artifacts locally).
- **In-process flag-to-hint (`FinShieldBankNode` → Gate 1 → `InProcessBus` → Gate 2 → `NetworkXGraphStore` → `ChannelBReleaseGate` → `hints.bank_A`, `n = 50` pairs / 100 flags):** median `4.864 ms` | p95 `8.466 ms` | max `10.703 ms`.

---

## Likely Reviewer Questions & Honest Answers

1. **Are these real bank results?** No. HI-Small is synthetic IBM AML-Data split across 4 simulated consortium banks, and Pages 1–6 currently render `artifacts/mock/*.json` because `artifacts/experiments/` is not populated locally.
2. **Is traffic encrypted with TLS/mTLS?** Not in the prototype (`NFR-SEC-01`: **NOT IMPLEMENTED**). `InProcessBus` enforces Ed25519 signatures, Gate 1/Gate 2 validation, replay protection, and per-bank topic ACLs, not TLS.
3. **Does `k >= 2` guarantee anonymity?** No. It is a distinct-client corroboration rule that reduces single-client probing; it is not k-anonymity and does not prevent collusion between two banks.
4. **Is record-level DP the same as account/entity DP?** No. P2 Opacus DP-SGD protects individual transaction records under the configured accountant; multiple rows can belong to one account or entity.
5. **Does SHAP explain the fused alert score?** No. Top-5 SHAP reasons are strictly **Local XGBoost TreeExplainer** contributions for `s_local`, not full-fusion or Global MLP explanations.
6. **Is the Channel B graph a GNN?** No. It is a NetworkX store with deterministic rule-based pattern detectors over HMAC-SHA-256 pseudonymous tokens (not encryption).
7. **Is the sidebar role switcher real authentication?** No. It is explicitly labeled `Demo Role Switch (not authentication)` for UI scoping demonstration only.
8. **What about P3 secure aggregation?** Pairwise-mask SecAgg simulation lives in `ml/federated/secagg_sim.py` (`SecAggSimAggregator`) and is **BLOCKED** for backend-native integration; `backend/` currently aborts rounds generically on client dropout.
