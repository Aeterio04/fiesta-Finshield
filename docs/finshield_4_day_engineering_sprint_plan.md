# FinShield: 3-to-4-Day Engineering Sprint Plan & Task Distribution

**Source of Truth:** `FinShield_PRD_IBM_AML_HI_Small_Cybersecurity_Data_Partitioning.md` & `FinShield_architecture_decision.md`  
**Team Composition:** 5 Engineers — `ML-1`, `ML-2` (Machine Learning & Privacy), `BE-1`, `BE-2`, `BE-3` (Backend, Security, Orchestration, MLOps & Frontend/Dashboard)  
**Primary Dataset:** IBM AML-Data `HI-Small` (`HI-Small_Trans.csv`, `HI-Small_accounts.csv`, `HI-Small_Patterns.txt`)  
**Hard Feature Freeze / Demo-Ready Cutline:** End of Day 3  
**Hardening, Verification & Demo Rehearsal:** Day 4

---

## Section 0: Project Bootstrap Checklist (Unallocated)

*All items in Section 0 are shared Day-0 prerequisites completed before Day 1 Morning begins. Do not assign these to individual sprint blocks.*

### 0.1 Repository File Structure

The repository is strictly partitioned into `shared/`, `ml/`, `backend/`, `frontend/`, `tests/`, and `artifacts/` to prevent merge conflicts across the 5-person team.

```text
finshield/
├── requirements.txt
├── pyproject.toml
├── .env.example                          # Non-secret template (paths, Redis URL, MLflow URI)
├── docker-compose.yml                    # Optional Redis + MLflow + Redpanda local services
├── configs/
│   ├── seeds.yaml                        # Locked global random seeds (e.g., [42, 1337, 2025])
│   ├── dataset_pin.yaml                  # Pinned HI-Small file paths & expected SHA-256 hashes
│   ├── feature_schema_v1.yaml            # Frozen shared core vs. local-only feature contract
│   ├── privacy_modes.yaml                # P0, P1, P2 (Opacus), P3 (SecAgg sim) configs
│   ├── mlops_schedule.yaml               # 2-sim-day outer cadence, inner FedAvg, promotion gates
│   └── bank_adapters/
│       └── hi_small_default.yaml         # Declarative BankAdapter column-mapping spec
│
├── shared/                               # FROZEN DAY-0 CONTRACTS (change requires team sync)
│   ├── __init__.py
│   ├── schemas/
│   │   ├── envelopes.py                  # Section 8.6 signed message envelope (Pydantic)
│   │   ├── messages.py                   # Strict allow-listed M1–M6 payload schemas (M5 disabled)
│   │   ├── artifacts.py                  # JSON schemas for dashboard & experiment outputs
│   │   └── registry_models.py            # Model lineage, promotion gate, and rollback records
│   └── interfaces/
│       ├── transport.py                  # Abstract send() / receive() bus interface
│       ├── bank_client.py                # Narrow Section 14.3 BankClient RPC interface
│       ├── bank_adapter.py               # Abstract BankAdapter interface
│       ├── aggregator.py                 # Abstract AggregatorStrategy interface
│       ├── graph_store.py                # Abstract GraphStore interface
│       └── tokenizer.py                  # Abstract Tokenizer interface
│
├── ml/                                   # OWNED BY ML-1 & ML-2
│   ├── data/                             # [ML-1]
│   │   ├── download_manifest.py          # Raw file SHA-256 verification & provenance manifest
│   │   ├── profile_hi_small.py           # Dataset profile & 11–18 Sep timestamp-tail audit
│   │   ├── parse_patterns.py             # Strict state-machine parser for HI-Small_Patterns.txt
│   │   ├── entity_index.py               # Bank-ID normalization & (bank_id, account) composite keys
│   │   ├── partition.py                  # Deterministic LPT 4-bank partitioning & invariants
│   │   ├── split.py                      # Chronological 6/2/2 split (1–6, 7–8, 9–10 Sep) + tail
│   │   └── prepare_aml.py                # End-to-end Polars/DuckDB preparation entrypoint
│   ├── features/                         # [ML-1]
│   │   ├── schema.py                     # Feature-schema validator & version hash generator
│   │   ├── currency.py                   # Currency-aware train-only scaling (no silent USD)
│   │   ├── transaction_features.py       # Log amounts, currency pair, payment format, cyclical time
│   │   ├── windows.py                    # Strictly-earlier 1h/6h/24h sender/receiver rolling windows
│   │   ├── local_graph_features.py       # Causal local degree, counterparties, relay indicators
│   │   └── cross_bank_features.py        # Local join of M6 hints to bank-local token map
│   ├── models/                           # [ML-1: local/fusion/calib; ML-2: global_mlp]
│   │   ├── local_xgboost.py              # Per-bank XGBoost (hist, aucpr, scale_pos_weight)
│   │   ├── local_mlp.py                  # Independent local-only MLP baseline (no FedAvg)
│   │   ├── global_mlp.py                 # Shared MLP (input->128->64->32->1, LayerNorm, no BN)
│   │   ├── calibration.py                # Validation-only Platt / isotonic calibration & thresholds
│   │   └── fusion.py                     # Per-bank local stacking head (OOF/held-out) + ring score
│   ├── explain/                          # [ML-1]
│   │   └── shap_explainer.py             # Top-5 local XGBoost SHAP TreeExplainer reasons
│   ├── federated/                        # [ML-2]
│   │   ├── client_mlp.py                 # Federated client replica (init from Global MLP, delta calc)
│   │   ├── fedavg.py                     # Sample-weighted FedAvg (bucketed/capped counts) + FedProx
│   │   ├── trust.py                      # Clipped-delta median/MAD + cosine similarity trust scoring
│   │   └── secagg_sim.py                 # P3 pairwise-mask simulation (aggregate-only invariant)
│   ├── privacy/                          # [ML-2]
│   │   ├── update_clipping.py            # L2 norm clipping & P1 client-level Gaussian noise
│   │   ├── dp_training.py                # P2 record-level DP-SGD via Opacus PrivacyEngine
│   │   ├── privacy_accounting.py         # Cumulative RDP accountant across outer MLOps cycles
│   │   ├── membership_inference.py       # E5 MIA evaluator + controlled overfit stress test
│   │   └── token_linkage.py              # Behavioural linkage / lookalike risk evaluator
│   └── experiments/                      # [ML-1: E1, E8; ML-2: E2, E3, E4, E5, E7]
│       ├── runner.py                     # Multi-seed runner & bootstrap CI helper
│       ├── e1_baselines.py               # Local XGBoost + Local-only MLP per bank
│       ├── e2_federated_uplift.py        # Local-only MLP vs. FedAvg Global MLP per bank
│       ├── e3_privacy_utility.py         # P0 vs. P1 vs. P2 privacy-utility curves
│       ├── e4_trust_robustness.py        # Vanilla FedAvg vs. Trust-aware under poisoning
│       ├── e5_membership_inference.py    # MIA with/without DP + overfit stress test
│       ├── e7_heldout_typology.py        # Held-out typology transfer (MLP-only vs. Graph vs. Fusion)
│       └── e8_ablations.py               # Txn-only vs. +Local Graph vs. +Cross-Bank vs. Fusion
│
├── backend/                              # OWNED BY BE-1 & BE-2
│   ├── security/                         # [BE-1]
│   │   ├── keys.py                       # Per-bank asymmetric signing keys & server pubkey registry
│   │   ├── tokenizer.py                  # Domain-separated HMAC-SHA-256 (acct| & entity|; bank-only)
│   │   ├── envelope_signer.py            # Canonical JSON serialization, signing & verification
│   │   ├── replay_cache.py               # Redis / in-memory nonce + sequence replay protection
│   │   ├── egress_firewall.py            # Gate 1 (bank-side fail-closed allow-list DLP)
│   │   ├── ingress_validator.py          # Gate 2 (server-side mTLS/sig/replay/schema + quarantine)
│   │   └── auditor.py                    # Append-only audit.log sink (metadata-only, zero PII)
│   ├── transport/                        # [BE-1]
│   │   ├── inprocess_bus.py              # Default prototype send/receive queue + per-bank ACLs
│   │   └── redpanda_bus.py               # Optional Redpanda/Kafka adapter behind same interface
│   ├── bank_runtime/                     # [BE-1]
│   │   ├── adapter.py                    # Declarative YAML BankAdapter (HI-Small canonical loader)
│   │   ├── event_counters.py             # Event-time 1h/6h/24h Redis / in-memory rolling counters
│   │   ├── model_service.py              # Instant in-bank scoring (s_local + active Global MLP)
│   │   └── client_node.py                # Narrow BankClient implementation (get_update, report_*, etc.)
│   ├── graph/                            # [BE-1]
│   │   ├── graph_store.py                # NetworkX GraphStore (token nodes, bucketed directed edges)
│   │   ├── detectors.py                  # Fan-in, fan-out, pass-through, chain, cycle, structuring,
│   │   │                                 # linked component, scatter-gather, gather-scatter, bipartite, stack
│   │   ├── release_gate.py               # k >= 2 distinct-client corroboration, recipient scope,
│   │   │                                 # TTL expiry, Redis query budgets & probing detector
│   │   └── eval_e6.py                    # E6: Local-only vs. Channel B graph evaluation vs. Patterns.txt
│   ├── mlops/                            # [BE-2]
│   │   ├── scheduler.py                  # 2-simulated-day outer cadence (Cycles 1–3 expanding window)
│   │   ├── data_validation.py            # Pre-cycle local schema, cutoff & label-maturity checks
│   │   ├── candidate_evaluation.py       # Bank-side validation call & aggregate metric collector
│   │   ├── promotion_gates.py            # Global + per-bank regression, FPR, calibration, privacy gates
│   │   ├── model_registry.py             # MLflow Model Registry wrapper + full lineage metadata
│   │   ├── deployment.py                 # M1 artifact distribution & 4-bank SHA-256 checksum verify
│   │   ├── monitoring.py                 # Feature/score/velocity drift & participation rejection monitor
│   │   └── rollback.py                   # Atomic rollback of Global MLP + feature schema + calibration
│   └── orchestrator/                     # [BE-2]
│       ├── fl_coordinator.py             # Synchronous inner FedAvg round coordinator (Channel A)
│       ├── pipeline.py                   # End-to-end 3-speed replay & periodic MLOps runner
│       └── demo_trigger.py               # Lightweight deterministic 1-cycle live FL/graph trigger for UI
│
├── frontend/                             # OWNED BY BE-3
│   ├── app.py                            # Streamlit entrypoint, navigation & role-based access control
│   ├── state/
│   │   ├── artifact_loader.py            # Loads live artifacts with fallback to artifacts/mock/
│   │   └── rbac.py                       # Role scoping (Bank A–D Investigator, Consortium Ops, Reviewer)
│   ├── components/
│   │   ├── charts.py                     # PR-AUC, privacy-utility, drift & per-bank metric charts
│   │   └── graph_viz.py                  # Token-labelled PyVis / Plotly network graph renderer
│   └── pages/
│       ├── 1_overview.py                 # 4-bank status, prevalence, active Global MLP, alerts
│       ├── 2_federated_training.py       # Outer cycles, inner rounds, trust vs. FedAvg, registry/rollback
│       ├── 3_privacy.py                  # P0–P3 mode, record/client epsilon, MIA AUC, egress rejections
│       ├── 4_cross_bank_intelligence.py  # Token graph, pattern types, ring score, k>=2 release, E6
│       ├── 5_investigation.py            # Fused/local/global/graph scores, top-5 SHAP, timeline, versions
│       └── 6_typology_demo.py            # E7 held-out typology: MLP-only vs. Graph-only vs. Fusion
│
├── artifacts/                            # Git-ignored outputs (except mock/)
│   ├── mock/                             # Committed Day-0 mock JSONs so FE is never blocked
│   ├── data/                             # Partitioned Parquet, manifests, tail_audit.parquet
│   ├── models/                           # Checkpoints, calibration, MLflow local store
│   ├── experiments/                      # Precomputed E1–E8 JSON/CSV results
│   └── audit/                            # Append-only audit.log & quarantine metadata logs
│
└── tests/                                # Shared test suite mapped to PRD Section 15 & 18
    ├── unit/                             # Per-module tests owned by respective module owners
    └── integration/                      # Cross-team end-to-end & release-readiness tests
```

### 0.2 Pinned `requirements.txt`

```text
# Core Data & Compute
polars==1.21.0
duckdb==1.2.0
pyarrow==19.0.0
pandas==2.2.3
numpy==1.26.4
scipy==1.15.1
pyyaml==6.0.2
pydantic==2.10.6

# Machine Learning, FL & Privacy
torch==2.5.1
opacus==1.5.2
xgboost==2.1.3
scikit-learn==1.6.1
shap==0.46.0

# Graph Intelligence
networkx==3.4.2

# MLOps & Registry
mlflow==2.20.1

# Backend, Security & Runtime
cryptography==44.0.0
redis==5.2.1
fakeredis==2.26.2
kafka-python-ng==2.2.3

# Frontend / Dashboard
streamlit==1.42.0
plotly==6.0.0
pyvis==0.3.2

# Testing & Quality
pytest==8.3.4
pytest-cov==6.0.0
```

### 0.3 Day-0 Unallocated Setup Checklist

- [ ] **Environment & Tooling:** Create Python 3.11 virtual environment, install pinned `requirements.txt`, verify `torch`, `opacus`, `xgboost`, `polars`, `mlflow`, and `streamlit` imports. Start local Redis (or confirm `fakeredis` fallback) and MLflow tracking server (`artifacts/models/mlruns`).
- [ ] **Pin Raw Dataset & Verify Hashes:** Place `HI-Small_Trans.csv`, `HI-Small_accounts.csv`, and `HI-Small_Patterns.txt` under `data/raw/hi_small/` (git-ignored). Compute SHA-256 hashes and record them in `configs/dataset_pin.yaml` along with Kaggle provenance.
- [ ] **Lock Global Seeds & Configs:** Commit `configs/seeds.yaml` (`[42, 1337, 2025]`), `configs/feature_schema_v1.yaml`, `configs/privacy_modes.yaml`, and `configs/mlops_schedule.yaml`.
- [ ] **Freeze Cross-Team Interface Contracts (`shared/`):** Commit Pydantic models in `shared/schemas/envelopes.py`, `messages.py` (M1–M6 with M5 disabled), `artifacts.py`, and `registry_models.py`, plus abstract base classes in `shared/interfaces/`.
- [ ] **Generate Mock Frontend Artifacts (`artifacts/mock/`):** Commit schema-valid mock JSON files for all 6 dashboard pages (`overview.json`, `federated_training.json`, `privacy.json`, `cross_bank.json`, `investigation.json`, `typology_demo.json`) so `BE-3` builds the entire UI independently from Hour 1.
- [ ] **Generate Dev Keys (Git-Ignored):** Run a one-time local script to generate 4 per-bank Ed25519/ECDSA signing keypairs, 1 server TLS dev cert, and 1 bank-only shared HMAC-SHA-256 key (`key_version=v1`, `token_period_id=2022-09-P1`) stored outside the repo and never mounted to the server runtime.

---

## Section 1: Team Ownership Matrix

| Engineer | Primary Directories | Core Deliverables & PRD Coverage |
|---|---|---|
| **ML-1** | `ml/data/`, `ml/features/`, `ml/models/{local_xgboost,local_mlp,calibration,fusion}.py`, `ml/explain/`, `ml/experiments/{runner,e1_baselines,e8_ablations}.py` | HI-Small ingestion, positional duplicate-header fix, bank-ID normalization, LPT 4-bank partition & audit invariants, 11–18 Sep tail audit, 6/2/2 chronological split, `Patterns.txt` state-machine parser, currency-aware & strictly-earlier 1h/6h/24h rolling features, Local XGBoost + SHAP TreeExplainer, Local-only MLP baseline, calibration, local stacking fusion head, E1 & E8. |
| **ML-2** | `ml/models/global_mlp.py`, `ml/federated/`, `ml/privacy/`, `ml/experiments/{e2,e3,e4,e5,e7}_*.py` | Shared Global MLP (`128->64->32->1`, LayerNorm), Federated Client MLP replica, FedAvg (with bucketed/capped sample weights) & FedProx, trust-aware aggregation (clipped-delta median/MAD + cosine), P0/P1/P2 (Opacus DP-SGD + cumulative RDP accountant)/P3 (pairwise-mask SecAgg sim), MIA (E5) + overfit stress test, E2, E3, E4, E7 (held-out typology). |
| **BE-1** | `backend/security/`, `backend/transport/`, `backend/bank_runtime/`, `backend/graph/` | Per-bank asymmetric signing & pubkey registry, bank-only domain-separated HMAC-SHA-256 tokenizer, Redis/in-memory nonce replay cache, Two-Gate Fail-Closed Firewall (Gate 1 egress + Gate 2 ingress + metadata-only `quarantine`), `audit.log`, `send`/`receive` bus (in-process + optional Redpanda), `BankAdapter`, event-time Redis counters, in-bank model service, NetworkX `GraphStore`, 11 rule-based pattern detectors, `k >= 2` release gate & query budgets, E6 graph evaluation. |
| **BE-2** | `backend/mlops/`, `backend/orchestrator/` | Automated 2-simulated-day outer MLOps scheduler (Cycles 1–3 expanding window), inner FedAvg round coordinator (`fl_coordinator.py`), pre-cycle data validation, bank-side candidate evaluation, promotion gates (global + per-bank regression, FPR, calibration, privacy, integrity), MLflow Model Registry & full lineage, M1 deployment + 4-bank checksum verification, drift monitoring, atomic rollback (model + feature schema + calibration), lightweight live demo trigger. |
| **BE-3** | `frontend/` | Complete 6-page Streamlit application (`Overview`, `Federated Training & MLOps`, `Privacy`, `Cross-Bank Intelligence`, `Investigation`, `Held-Out Typology Demo`), role-based access control (Bank A–D Investigator vs. Consortium Ops vs. Reviewer; zero cross-bank raw ID resolution), interactive token-labelled PyVis/Plotly graph, live demo trigger integration, mock-to-real artifact binding. |

---

## Section 2: Detailed Day-by-Day Task Breakdown (Days 1–4)

### Day 1: Core Foundations — Data, Security Boundary, FL Core, MLOps Skeleton & UI Shell

#### `ML-1` (Data Pipeline & Feature Engineering)
- **Morning:**
  - Implement `ml/data/download_manifest.py` and `ml/data/profile_hi_small.py`: assert raw CSV header, positionally rename duplicate `Account` columns to `src_account`/`dst_account`, read bank/account IDs as strings, profile timestamps, and isolate the 11–18 Sep anomalous tail into `artifacts/data/tail_audit.parquet`.
  - Implement `ml/data/entity_index.py` (strip leading zeroes on bank IDs while preserving single `0`; keep account strings intact; build `(normalized_bank_id, account_number)` composite keys) and `ml/data/partition.py` (deterministic target-independent LPT assignment producing `source_bank_to_client.csv`, `cross_consortium_matrix.csv`, `partition_manifest.json`, and 4 disjoint client Parquet partitions).
- **Afternoon/Evening:**
  - Implement `ml/data/parse_patterns.py` (strict state-machine parser for `HI-Small_Patterns.txt`, lossless source-text join keys, multi-membership preservation, unmatched-entry reconciliation).
  - Implement `ml/data/split.py` (half-open chronological 6/2/2 split: Train 1–6 Sep, Val 7–8 Sep, Test 9–10 Sep) and `ml/data/prepare_aml.py`.
  - Run `prepare_aml.py` and write/pass `tests/unit/test_partition_invariants.py` and `tests/unit/test_pattern_parser.py`.
- **End-of-Day Handoff:** Partitioned, chronologically split Parquet files (`artifacts/data/bank_{A..D}_{train,val,test}.parquet`), `pattern_memberships.parquet`, and verified `partition_manifest.json` ready for `ML-2`, `BE-1`, and `BE-2`.

#### `ML-2` (Global MLP, FedAvg & Privacy Primitives)
- **Morning:**
  - Implement `ml/models/global_mlp.py` (`input -> 128 -> 64 -> 32 -> 1` logit, ReLU, Dropout 0.2, LayerNorm, `BCEWithLogitsLoss` with `sqrt(neg/pos)` weighting) and `ml/federated/client_mlp.py` (initializes from Global MLP weights, trains local epochs, computes `delta_k = local - global`).
  - Implement `ml/federated/fedavg.py` (sample-weighted FedAvg with configurable bucketed/capped effective sample counts + optional FedProx proximal term `mu`).
- **Afternoon/Evening:**
  - Implement `ml/privacy/update_clipping.py` (L2 norm clipping + P1 client-level Gaussian noise) and `ml/privacy/dp_training.py` (P2 Opacus `PrivacyEngine` wrapper with per-sample clipping and noise multiplier).
  - Implement `ml/privacy/privacy_accounting.py` (cumulative RDP accountant persisting state across outer MLOps cycles; tracks client-level and record-level epsilon separately).
  - Unit-test P0, P1, and P2 on synthetic tensors matching `configs/feature_schema_v1.yaml`.
- **End-of-Day Handoff:** Verified `GlobalMLP`, `FederatedClientMLP`, `FedAvg` aggregator, and P0/P1/P2 privacy modules ready to plug into `ML-1`'s real feature tensors and `BE-2`'s FL coordinator.

#### `BE-1` (Security Layer, Two-Gate Firewall & Transport Bus)
- **Morning:**
  - Implement `backend/security/keys.py` (per-bank asymmetric key loader + server public-key registry with revocation status), `backend/security/envelope_signer.py` (canonical JSON serialization + Ed25519/ECDSA sign/verify), and `backend/security/replay_cache.py` (Redis/fakeredis nonce + monotonic sequence check).
  - Implement `backend/security/tokenizer.py` (bank-only domain-separated HMAC-SHA-256 for `acct|bank|acct|period` and `entity|entity_id|period`; assert server runtime never loads HMAC key).
- **Afternoon/Evening:**
  - Implement `backend/security/egress_firewall.py` (**Gate 1** fail-closed bank-side allow-list blocking raw IDs, exact amounts/timestamps, raw labels, unknown fields) and `backend/security/ingress_validator.py` (**Gate 2** server-side signature/replay/version/schema validator routing rejections to metadata-only `quarantine`).
  - Implement `backend/security/auditor.py` (append-only `audit.log` without PII) and `backend/transport/inprocess_bus.py` (narrow `send`/`receive` with per-bank ACLs).
  - Write and pass `tests/unit/test_security_gates.py` (forged sig, replayed nonce, raw account egress, M5 rejected).
- **End-of-Day Handoff:** Working, tested two-gate security boundary and in-process transport bus ready for `BE-2` (Channel A M1/M2) and `BE-1` Day 2 (Channel B M3/M4/M6).

#### `BE-2` (MLOps Registry, Promotion Gates & FL Coordinator)
- **Morning:**
  - Implement `backend/mlops/model_registry.py` (MLflow Model Registry wrapper storing artifact SHA-256, parent version, job/round IDs, data/feature/code hashes, per-bank & aggregate metrics, privacy accountant state, and deployment/rollback history).
  - Implement `backend/mlops/promotion_gates.py` (configurable validation-only gates: schema compatibility, global PR-AUC/recall, per-bank regression tolerance, FPR/alert budget, calibration, privacy budget, finite-tensor integrity).
- **Afternoon/Evening:**
  - Implement `backend/orchestrator/fl_coordinator.py` (synchronous inner FedAvg round loop over `BE-1`'s `send`/`receive` bus using `M1`/`M2` envelopes; enforces version/schema alignment across all 4 clients).
  - Implement `backend/mlops/scheduler.py` (2-simulated-day outer cadence over Days 1–6: Cycle 1 Days 1–2 -> eval 3–4, Cycle 2 Days 1–4 -> eval 5–6, Cycle 3 Days 1–6 -> formal val 7–8) and `backend/mlops/data_validation.py`.
- **End-of-Day Handoff:** End-to-end MLOps registry, promotion gate engine, and outer/inner FL orchestrator tested with dummy client updates over `BE-1`'s transport.

#### `BE-3` (Streamlit App Shell, RBAC & Pages 1–3 on Mock Artifacts)
- **Morning:**
  - Implement `frontend/app.py`, `frontend/state/rbac.py` (role selector: `Bank A–D Investigator`, `Consortium Operator`, `Security Operator`, `Evaluator`; enforces zero cross-bank raw ID resolution), and `frontend/state/artifact_loader.py` (reads `artifacts/experiments/` with automatic fallback to `artifacts/mock/`).
  - Build `frontend/components/charts.py` (reusable prevalence-aware PR-AUC, per-bank bar, and privacy-utility Plotly components).
- **Afternoon/Evening:**
  - Build `frontend/pages/1_overview.py` (4-bank status, row/entity counts, prevalence by split/client, active Global MLP version, alert summary).
  - Build `frontend/pages/2_federated_training.py` (outer cycles, inner FedAvg curves, vanilla vs. trust-aware toggle, registry lineage table, active alias & rollback status).
  - Build `frontend/pages/3_privacy.py` (P0–P3 indicator, separate record-level vs. client-level epsilon + delta/accountant metadata, MIA AUC, egress rejection counts, Channel A/B byte metrics).
- **End-of-Day Handoff:** Running Streamlit app with RBAC and Pages 1–3 fully interactive against `artifacts/mock/`.

---

### Day 2: Full ML Baselines, Channel B Graph Engine, Automated MLOps Lifecycle & Remaining UI Pages

#### `ML-1` (Shared Features, Local Baselines, Calibration & SHAP)
- **Morning:**
  - Implement `ml/features/currency.py` (train-only per-currency scaling constants frozen and distributed to all 4 clients), `ml/features/transaction_features.py`, `ml/features/windows.py` (strictly-earlier 1h/6h/24h sender/receiver rolling counts, unique counterparties, currency-aware volume, velocity, pass-through ratios), and `ml/features/local_graph_features.py`.
  - Implement `ml/features/schema.py` and verify identical ordered feature schema hash across all 4 clients + zero future-event leakage (`tests/unit/test_no_future_features.py`).
- **Afternoon/Evening:**
  - Implement `ml/models/local_xgboost.py` (`hist`, `aucpr`, early stopping on train-period val), `ml/models/local_mlp.py` (local-only MLP baseline), `ml/models/calibration.py` (Platt/isotonic on validation), and `ml/explain/shap_explainer.py` (top-5 local XGBoost SHAP reasons).
  - Run `ml/experiments/e1_baselines.py` across all 4 banks and save calibrated predictions, thresholds, and `artifacts/experiments/e1_baselines.json`.
- **End-of-Day Handoff:** Frozen feature matrices/pipelines for all 4 banks, E1 baseline results, calibrated `s_local` predictions, and SHAP explainer ready for `ML-2`, `BE-1`, and `BE-3`.

#### `ML-2` (Trust-Aware Aggregation, P3 SecAgg Sim & E2/E3 Experiments)
- **Morning:**
  - Implement `ml/federated/trust.py` (clipped-delta median/MAD + cosine similarity to coordinate-wise median; dual-trigger flagging + false-penalty rate logging).
  - Implement `ml/federated/secagg_sim.py` (P3 pairwise-mask simulation; verify masked sum == unmasked sum within tolerance; enforce P3 disables per-client trust scoring).
- **Afternoon/Evening:**
  - Integrate `ML-1`'s real feature pipeline with `BE-2`'s `fl_coordinator.py`.
  - Run `ml/experiments/e2_federated_uplift.py` (Local-only MLP vs. FedAvg Global MLP per bank, recording prevalence + PR-AUC + recall@FPR) and `ml/experiments/e3_privacy_utility.py` (P0 vs. P1 vs. P2 across privacy budgets).
  - Save `e2_federated_uplift.json` and `e3_privacy_utility.json` to `artifacts/experiments/`.
- **End-of-Day Handoff:** Trained Global MLP checkpoints, E2/E3 experiment artifacts, and verified trust-aware + P3 SecAgg modules.

#### `BE-1` (Bank Runtime, NetworkX Graph Engine & Channel B Release Gate)
- **Morning:**
  - Implement `backend/bank_runtime/adapter.py` (declarative YAML `BankAdapter`), `backend/bank_runtime/event_counters.py` (event-time Redis/fakeredis 1h/6h/24h counters matching batch no-future-leakage), `backend/bank_runtime/model_service.py` (`s_local` + active Global MLP), and `backend/bank_runtime/client_node.py` (narrow `BankClient` API).
  - Implement `backend/graph/graph_store.py` (NetworkX `GraphStore` with separate account-token and entity-token namespaces, directed currency-aware amount-bucketed & coarse time-bucketed edges, TTL expiry).
- **Afternoon/Evening:**
  - Implement `backend/graph/detectors.py` (Fan-in, Fan-out, Pass-through, Chain/Relay, Cycle, Structuring, Linked Component, Scatter-Gather, Gather-Scatter, Bipartite, Stack; `RANDOM` marked evaluation-only).
  - Implement `backend/graph/release_gate.py` (`k >= 2` distinct-client corroboration, recipient-submitted token scope, coarse corroboration bands, Redis query-budget rate limits & probing detector, M6 hint generation).
  - Write and pass `tests/unit/test_k_threshold_release.py`.
- **End-of-Day Handoff:** Operational Channel B graph engine and `k >= 2` release gate returning `M6` hints to `ML-1` (for fusion) and ready for E6 evaluation.

#### `BE-2` (Deployment, Checksum Verification, Drift Monitoring & Rollback)
- **Morning:**
  - Implement `backend/mlops/candidate_evaluation.py` (invokes `BankClient.validate()` per bank, collects only approved metrics, checks minimum positive support).
  - Implement `backend/mlops/deployment.py` (registers approved candidate in MLflow, assigns `production` alias, broadcasts `M1` bundle, verifies SHA-256 checksums on all 4 clients).
- **Afternoon/Evening:**
  - Implement `backend/mlops/monitoring.py` (feature/velocity/payment-format/score drift metrics, participation/rejection rate tracking, retrain recommendation trigger—never bypasses promotion gates).
  - Implement `backend/mlops/rollback.py` (atomic restoration of prior known-good Global MLP + matching feature schema + calibration/threshold bundle + 4-bank checksum verification + incident audit log).
  - Implement `backend/orchestrator/pipeline.py` wiring all 3 outer cycles (Days 1–2, 1–4, 1–6) end-to-end.
- **End-of-Day Handoff:** Complete automated periodic FL/MLOps lifecycle (schedule -> train -> gate -> register -> deploy -> monitor -> rollback) ready for Day 3 full-data integration.

#### `BE-3` (Dashboard Pages 4–6 & Live Artifact Binding)
- **Morning:**
  - Build `frontend/components/graph_viz.py` (interactive PyVis/Plotly token-labelled subgraph viewer with node-type badges and coarse time-bucket tooltips—never raw account/entity IDs).
  - Build `frontend/pages/4_cross_bank_intelligence.py` (token graph, detected pattern types, component size, bank count, ring score, `k >= 2` release status, E6 pattern-sidecar summary).
- **Afternoon/Evening:**
  - Build `frontend/pages/5_investigation.py` (final fused score, local XGBoost, Global MLP, graph score, top-5 local XGBoost SHAP reasons clearly labelled as XGBoost-only, token neighbourhood graph, coarse timeline, model/schema versions).
  - Build `frontend/pages/6_typology_demo.py` (chosen held-out typology, seeding bank, outer cycle/round, separate MLP-only vs. Graph-only vs. Fusion recall curves).
  - Bind Pages 1–3 to real `e1_baselines.json`, `e2_federated_uplift.json`, and `e3_privacy_utility.json` produced today.
- **End-of-Day Handoff:** All 6 dashboard pages functional; Pages 1–3 rendering real Day 2 ML outputs, Pages 4–6 ready to flip from mock to live Day 3 artifacts.

---

### Day 3: Full System Integration, Fusion, E4–E8 & Feature Freeze (Demo-Ready Cutline)

#### `ML-1` (Cross-Bank Join, Local Stacking Fusion & E8 Ablations)
- **Morning:**
  - Implement `ml/features/cross_bank_features.py` (joins `BE-1`'s `M6` hints to bank-local token maps without exposing raw IDs to server).
  - Implement `ml/models/fusion.py` (per-bank local logistic-regression stacking head trained strictly on out-of-fold / validation base scores `[s_local, s_global, s_graph, approved_cross_bank_features]` + normalized 0–100 `ring_score`).
- **Afternoon/Evening:**
  - Run `ml/experiments/e8_ablations.py` (Txn-only vs. +Local Graph vs. +Cross-Bank Graph vs. Full Fusion on untouched 9–10 Sep Test set once thresholds are frozen on 7–8 Sep Val).
  - Export final investigation alert payload (`artifacts/experiments/investigation_alerts.json`) with top-5 XGBoost SHAP reasons, scores, and model/schema versions for `BE-3`.
- **End-of-Day Handoff:** Frozen local fusion models, E8 ablation results, and real investigation alerts ready for dashboard binding.

#### `ML-2` (E4 Trust Robustness, E5 MIA & E7 Held-Out Typology)
- **Morning:**
  - Run `ml/experiments/e4_trust_robustness.py` (controlled label-flip/scaling poisoning client in training simulation; compare vanilla FedAvg vs. trust-aware aggregation; log global PR-AUC, per-client recall, and honest-client false-penalty rate).
  - Implement and run `ml/privacy/membership_inference.py` and `ml/experiments/e5_membership_inference.py` (MIA AUC with/without DP + controlled overfit stress test).
- **Afternoon/Evening:**
  - Run `ml/experiments/e7_heldout_typology.py` (hold out one named typology from initial MLP training, expose to one client in a later chronological window, report Global MLP-only transfer, Graph-only detection, and Combined Fusion separately alongside local-only controls).
  - Export `e4_trust_robustness.json`, `e5_membership_inference.json`, and `e7_heldout_typology.json` to `artifacts/experiments/`.
- **End-of-Day Handoff:** Complete E2–E5 and E7 precomputed experiment suite with accurate privacy accounting and honest claim metadata.

#### `BE-1` (E6 Graph Evaluation, 3-Speed Replay & Optional Redpanda Adapter)
- **Morning:**
  - Implement and run `backend/graph/eval_e6.py` (reconstruct valid `Patterns.txt` attempts, map to Banks A–D, compare local-only graph visibility vs. Channel B token graph, report per-typology precision/recall/coverage). Export `artifacts/experiments/e6_graph_patterns.json` and `cross_bank_intelligence.json`.
- **Afternoon/Evening:**
  - Verify event-time high-speed replay parity (`backend/bank_runtime/event_counters.py` vs. `ml/features/windows.py` batch counts).
  - Implement `backend/transport/redpanda_bus.py` (optional Redpanda/Kafka adapter behind `send`/`receive` with topic layout `ingress.*`, `validated.*`, `quarantine`, `global.model`, `hints.<id>`, `audit.log`); verify in-process fallback remains default and 100% green.
- **End-of-Day Handoff:** E6 graph evaluation results, verified 3-speed replay, and production-aligned transport adapters ready for integration.

#### `BE-2` (Full 3-Cycle MLOps Run, Live Demo Trigger & Lineage Export)
- **Morning:**
  - Execute full 3-cycle expanding-window MLOps replay (`backend/orchestrator/pipeline.py`) with real `ML-1`/`ML-2`/`BE-1` components: Cycle 1 -> Cycle 2 -> Cycle 3 (formal 7–8 Sep promotion gates) -> MLflow registration -> 4-bank M1 deployment + checksum verification.
  - Intentionally inject one failing candidate (e.g., per-bank recall regression) to capture a real rejected-candidate lineage record and execute a live rollback drill.
- **Afternoon/Evening:**
  - Implement `backend/orchestrator/demo_trigger.py` (lightweight, deterministic 1-round live FL + Channel B edge/flag/hint + promotion-gate trigger that completes in <15 seconds for live demo).
  - Export `artifacts/experiments/mlops_lifecycle.json` and `overview.json` for `BE-3`.
- **End-of-Day Handoff:** Full MLOps lineage, promotion/rejection/rollback evidence, and fast live demo trigger wired to `BE-3`.

#### `BE-3` (Full Live Binding, Demo Trigger UI & Feature Freeze)
- **Morning:**
  - Bind Pages 4, 5, and 6 to real `e6_graph_patterns.json`, `investigation_alerts.json`, `e7_heldout_typology.json`, and `mlops_lifecycle.json`.
  - Add the "Run Live Federated & Graph Cycle" button on Page 2 / Page 4 wired to `BE-2`'s `demo_trigger.py`, displaying live audit log entries, firewall rejections, and promotion gate outcomes.
- **Afternoon/Evening:**
  - Verify all PRD UI disclaimers and honest-claim labels (SHAP labelled as XGBoost-only, P0–P3 privacy unit/delta/accountant shown, synthetic data & `k >= 2` limitations stated, zero raw IDs in central views).
  - **Hard Feature Freeze:** Lock UI layout and artifact schemas; verify zero broken charts or missing keys across all 4 RBAC roles.
- **End-of-Day Handoff:** **Demo-ready v1.0** of the entire FinShield platform with all 6 pages live on real precomputed artifacts + working live trigger.

---

### Day 4: Hardening, Multi-Seed Reproducibility, Fault/Rollback Drills & Demo Rehearsal

#### `ML-1` (Multi-Seed Verification & Leakage Audit)
- **Morning:**
  - Run multi-seed verification (`configs/seeds.yaml`: `[42, 1337, 2025]`) on E1 and E8 using `ml/experiments/runner.py`; compute mean PR-AUC, recall@FPR, and bootstrap confidence intervals.
  - Run full leakage audit (`tests/integration/test_leakage_and_chronology.py`): confirm zero test-label leakage, zero future rolling features, and exact partition/tail reconciliation.
- **Afternoon/Evening:**
  - Freeze final `artifacts/experiments/e1_baselines.json`, `e8_ablations.json`, and `dataset_profile.json`; participate in full team demo rehearsal.
- **End-of-Day Handoff:** Reproducible, multi-seed verified ML baseline/fusion artifacts and signed-off leakage audit.

#### `ML-2` (Multi-Seed FL/Privacy Verification & Honest Claims Audit)
- **Morning:**
  - Run multi-seed verification on E2 and E3; verify cumulative RDP privacy accountant state across all 3 outer MLOps cycles.
  - Run `tests/integration/test_privacy_invariants.py`: verify P3 masked-sum invariance, P3 disables per-client trust scoring, and MIA overfit stress test detects leakage as expected.
- **Afternoon/Evening:**
  - Audit all experiment JSONs and dashboard text against PRD Section 8.16 & Section 16 (no overclaiming anonymity, no conflating record-level DP with entity-level DP, accurate P3 simulation framing). Participate in demo rehearsal.
- **End-of-Day Handoff:** Verified FL/privacy experiment artifacts and privacy-claims sign-off.

#### `BE-1` (Security Penetration Tests & Release Readiness Audit)
- **Morning:**
  - Run full security & Channel B integration suite (`tests/integration/test_release_security.py`): forged signatures, stale timestamps, replayed nonces, raw-field egress attempts, M5 disabled check, server filesystem scan confirming HMAC key absence, `k < 2` hint denial, probing rate-limit enforcement, and `quarantine` metadata-only verification.
- **Afternoon/Evening:**
  - Verify `BankAdapter` heterogeneous-schema test (synthetic renamed/extra-column bank fixture produces identical shared feature tensor).
  - Run end-to-end 3-speed replay stress test and log measured prototype timings (never fabricate unmeasured latency numbers). Participate in demo rehearsal.
- **End-of-Day Handoff:** Green security & extensibility test suite and measured replay metrics.

#### `BE-2` (Fault/Rollback Drills & End-to-End CI Verification)
- **Morning:**
  - Execute formal MLOps fault & rollback drills (`tests/integration/test_mlops_fault_drills.py`):
    1. Corrupted M1 checksum rejected by bank client.
    2. Candidate with single-bank recall regression blocked by promotion gate (active model unchanged).
    3. Post-deployment degradation triggers atomic rollback restoring prior Global MLP + feature schema + calibration bundle + verified checksums.
    4. Client dropout under P3 cleanly aborts round without partial aggregation.
- **Afternoon/Evening:**
  - Run full `pytest` suite across `tests/unit/` and `tests/integration/`; generate final Release Readiness Checklist report (PRD Section 19.4).
  - Verify `demo_trigger.py` determinism under repeated clicks. Participate in demo rehearsal.
- **End-of-Day Handoff:** Verified MLOps fault tolerance, passing full test suite, and rock-solid live demo backend.

#### `BE-3` (UI Polish, RBAC Verification & Demo Runbook)
- **Morning:**
  - Refresh dashboard with Day 4 multi-seed verified artifacts; verify all confidence intervals, prevalence badges, and lineage tables render cleanly.
  - Run RBAC verification checklist: switch across `Bank A Investigator`, `Bank B Investigator`, `Consortium Operator`, and `Evaluator`—confirm Bank A cannot resolve Bank B tokens or view Bank B raw data.
- **Afternoon/Evening:**
  - Write a 5-minute scripted demo runbook (`docs/demo_runbook.md`) covering the 3-speed pitch, live federated/graph trigger, firewall rejection audit, promotion/rollback view, and investigation SHAP + token graph walkthrough.
  - Lead full team end-to-end demo rehearsal and verify zero-network/offline resilience.
- **End-of-Day Handoff:** Polished, rehearsed, demo-ready Streamlit application and runbook.

---

## Section 3: Execution Guardrails, Integration Cadence & 3-Day Cutline

### 3.1 Daily Integration & Merge Cadence

To keep ML, Backend, and Frontend unblocked across 3–4 days, the team operates on **two fixed daily merge checkpoints** (no long-lived feature branches):

| Checkpoint | Time | Required Sync & Merge Actions |
|---|---|---|
| **Midday Sync (15 min)** | 13:00 | Verify `shared/` contracts are unbroken; `ML-1` shares data/feature artifacts with `ML-2`/`BE-1`; `BE-1` shares security/bus updates with `BE-2`; `BE-3` validates any new JSON fields. |
| **End-of-Day Integration Merge (20 min)** | 19:00 | All 5 engineers merge to `main` via green unit tests; run smoke test connecting `ML` -> `Backend` -> `Frontend`; update `artifacts/experiments/` so `BE-3` always works against the latest real outputs. |

### 3.2 Explicit 3-Day Scope Cutline

If the sprint is constrained to **3 full days** (stopping at the Day 3 feature freeze), apply the following scope simplifications **without** compromising PRD Section 15.5 Minimum Prototype Acceptance:

- **Defer / Simplify:**
  - **Redpanda/Kafka live broker (`redpanda_bus.py`):** Run exclusively on the in-process `send`/`receive` bus (still behind the identical swappable interface).
  - **Multi-seed runs (`[42, 1337, 2025]`):** Run single locked seed (`42`) for E1–E8 and clearly disclose single-seed status.
  - **FedProx (`mu` sweep) & P3 SecAgg simulation:** Keep P0 + P2 (Opacus DP-SGD) as the primary privacy comparison; ship P3 as unit-tested simulation without full multi-cycle E3 sweep.
  - **E4 (Poisoning/Trust) & E7 (Held-Out Typology):** Precompute on a smaller deterministic subset of inner rounds (e.g., 5–8 rounds instead of 20) with explicit runtime-compromise documentation.
  - **M5 Behaviour Sketch:** Remains disabled (already required by PRD baseline).
- **Non-Negotiable (Must Ship in 3 Days):**
  - Pinned HI-Small LPT 4-bank partition + 6/2/2 chronological split + 11–18 Sep tail audit.
  - Currency-aware & strictly-earlier rolling features + Local XGBoost (SHAP) + Local-only MLP + Federated Global MLP (E1, E2).
  - Two-gate fail-closed firewall, asymmetric signatures, replay cache, bank-only HMAC tokenizer, `k >= 2` NetworkX graph & E6 pattern evaluation.
  - Automated 2-sim-day outer MLOps cycle with promotion gates, MLflow registry, checksum deployment, and rollback test.
  - All 6 Streamlit pages (using real artifacts for Pages 1–5 and lightweight E7 for Page 6) + 1-click live demo trigger.

### 3.3 Practical Demo-Readiness Guardrails

1. **Precompute Heavy, Trigger Light:** Precompute all full-scale HI-Small experiments (E1–E8, 3-cycle MLOps replay) and store them under `artifacts/experiments/` with explicit run metadata (hashes, seeds, timestamps, prevalence). Never run a 20-round full-dataset Opacus training loop live during a presentation.
2. **Deterministic Live Execution Trigger:** Keep `backend/orchestrator/demo_trigger.py` scoped to a small, deterministic mini-batch (e.g., 1 outer cycle, 2 inner FedAvg rounds, 1 intentional raw-field egress block, 1 `k >= 2` graph hint release, and 1 promotion-gate check) that executes end-to-end in **<15 seconds** on CPU.
3. **In-Process Fallbacks Always Active:** Both `fakeredis` (for Redis counters/replay/rate limits) and `inprocess_bus.py` (for Redpanda) must remain zero-config defaults so Docker or external broker hiccups cannot break the live demo.
4. **Honest-Claims Verification:** Before presenting, confirm every dashboard metric displays positive prevalence alongside PR-AUC, distinguishes XGBoost SHAP from full-fusion explanations, separates record-level from client-level epsilon, and never exposes raw account or entity IDs in central views.