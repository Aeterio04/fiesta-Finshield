# FinShield Product Requirements Document (PRD) and Technical Architecture
## IBM AML-Data HI-Small | Privacy-Preserving Collaborative AML Intelligence

**Document status:** Integrated product requirements and technical architecture specification  
**Primary dataset:** IBM Transactions for Anti-Money Laundering (AML-Data), `HI-Small`  
**Core data files:** `HI-Small_Trans.csv` and `HI-Small_Patterns.txt`  
**Primary task:** Collaborative detection of illicit / money-laundering transactions and cross-institution laundering structures  
**Institution simulation:** Four consortium clients (Banks A–D), constructed from the source dataset's bank identifiers  
**Architecture basis:** FinShield FT-07, the verified HI-Small data-partitioning report, the project cybersecurity notes, and the periodic MLOps lifecycle. This document supersedes earlier generic PaySim partition assumptions and generic security summaries where they conflict with the requirements below.

---

## PRD control: purpose, users, goals, and scope

### Product purpose

FinShield is a four-institution simulated consortium platform for privacy-preserving collaborative detection of money-laundering and other illicit financial-transaction patterns. It combines local transaction classifiers, cross-silo federated learning, pseudonymous cross-institution graph intelligence, privacy controls, governed model releases, and an investigation interface.

The product requirement is not simply to train a high-scoring classifier. FinShield must demonstrate an auditable end-to-end workflow in which each simulated institution retains its raw transaction records, sends only explicitly approved collaboration payloads, receives privacy-gated intelligence, and controls the model versions used for local scoring.

### Primary users and responsibilities

| User / role | Responsibilities | Access boundary |
|---|---|---|
| Bank data / ML operator | Validate local files, run local preprocessing, train local models, execute federated client jobs, review local metrics | Access only to that consortium client's raw rows, account map, local labels, and local model artifacts |
| Bank investigator | Review institution-local alerts, local account identifiers, local explanations, and permitted cross-bank risk hints | Access only to cases and identifiers available to that institution under its local authorisation policy |
| Consortium / federated operator | Schedule federated jobs, validate model-update envelopes, aggregate permitted updates, maintain model lineage, monitor global metrics | No access to bank transaction tables, raw account identifiers, entity names, or local feature tables |
| Consortium security operator | Manage bank signing-key registry, token-key version metadata, replay controls, egress policies, release rules, and security audits | Access to security metadata and audit events; no routine access to raw bank records or token secrets |
| Evaluator / project reviewer | Inspect approved aggregate results, model lifecycle evidence, privacy measurements, and demonstration outputs | Read-only access to approved aggregate or pseudonymous dashboard views |

### Product goals

1. Provide four deterministic simulated consortium clients from one pinned HI-Small dataset release.
2. Preserve source-bank-aware transaction ownership and avoid duplicating full transaction rows between clients.
3. Train local XGBoost and local-only MLP baselines independently at each client.
4. Train one shared-schema Global MLP through synchronous federated learning; local federated client replicas must initialise from the currently approved Global MLP.
5. Exchange cross-institution entity and edge intelligence through a separately governed Channel B.
6. Detect transaction-level laundering labels and multi-hop graph typologies while distinguishing the two evaluation tasks.
7. Enforce authenticated, integrity-protected, replay-resistant, schema-constrained communication.
8. Apply and measure the selected privacy mode; do not equate encryption, pseudonymisation, differential privacy, and secure aggregation.
9. Govern global model promotion, deployment, monitoring, and rollback.
10. Present investigator-prioritised alerts and evidence without exposing raw identifiers through the central dashboard.

### In scope

- IBM AML-Data HI-Small as the single required core dataset.
- `HI-Small_Trans.csv`, `HI-Small_accounts.csv`, and `HI-Small_Patterns.txt` as the project data inputs, with separate requirements for each file.
- Four-client source-bank-aware partitioning using the persisted LPT mapping.
- Account and synthetic-entity identity normalisation and tokenisation.
- Local XGBoost, local-only MLP, federated client MLP, Global MLP, NetworkX token graph, and local fusion head.
- TLS / mutual TLS, per-bank digital signatures, replay protection, egress allow-list, HMAC tokenisation, privacy modes P0–P3, release thresholds, query controls, and audit logging.
- Two-simulated-day outer MLOps refresh cadence within the training window, inner FedAvg rounds, validation gates, model registry, deployment, monitoring, and rollback.
- Streamlit investigation and operations dashboard.

### Out of scope for the baseline

- Training on additional datasets such as PaySim, BankSim, IEEE-CIS, ULB Credit Card Fraud, or a separately generated AMLSim dataset.
- Treating the four consortium clients as four real banks or claiming that the partition corresponds to actual legal institutions.
- Production-grade hardware key management, formal key ceremonies, production secure aggregation with dropout recovery, or a certified trusted execution environment.
- Private set intersection, oblivious PRFs, threshold cryptography, or cryptographic entity resolution.
- A trained GNN in the baseline. The baseline graph component is a NetworkX token graph with rule-based detectors. A GNN is a separately scoped future extension.
- Automated account blocking, suspicious activity reporting, legal findings, or autonomous enforcement. FinShield produces investigation-priority signals for human review.

### Product success principle

A successful demonstration must show both technical utility and enforceable data boundaries. A model metric without correct data ownership, no-egress checks, privacy accounting, and an auditable release process is not sufficient evidence that the product requirement has been met.

---

## 0. Executive architecture decision

FinShield will use **one pinned release of IBM AML-Data HI-Small as its single core dataset**. The same underlying transaction release is partitioned into four simulated consortium institutions. It is not necessary to combine PaySim, BankSim, IEEE-CIS, ULB, AMLSim, or any other separate dataset to train the core FinShield models.

The system has two collaboration channels:

1. **Channel A — Federated model learning:** Each bank trains a client copy of a shared-schema MLP on locally held transaction data. It sends a privacy-protected model update to the federated server. The server aggregates compatible updates and returns a new Global MLP.
2. **Channel B — Cross-institution entity intelligence:** Each bank shares approved HMAC-tokenised entity references, risk flags, and aggregated transaction-edge sketches. The central graph engine joins the tokenised relationships, detects suspicious network structures, and returns approved graph features to banks.

The final transaction-risk layer combines:

- the bank's calibrated local XGBoost score;
- the calibrated Global MLP score; and
- cross-institution graph-derived risk features / graph score.

A fusion model produces a final prioritisation score for the investigation dashboard.

**The baseline graph component remains the FT-07 NetworkX token-graph and rule-based graph-pattern engine. It is not a trained GNN.** A trainable GNN is documented as a separately scoped future extension and must not be represented as part of the baseline implementation unless it is actually built and evaluated.

The MLOps layer runs scheduled data refresh and federated model-training jobs on a **two-simulated-day outer cadence** during the short HI-Small activity window (corresponding to daily or periodic retraining in a live deployment). This is a prototype simulation decision, not a cadence prescribed by IBM. The outer refresh schedule is distinct from the inner FedAvg rounds performed during a federated training job.

At runtime, FinShield follows a **three-speed operating model**:

1. **Instant (in-bank scoring):** each bank scores local transactions using event-time rolling counters (Redis or an in-memory equivalent in the prototype) and its local model service (`s_local` + active `Global MLP`). Raw payment events stay inside the originating bank.
2. **Near real time (cross-bank intelligence):** approved Channel B messages (`M3` broader bucketed edge sketches and `M4` flagged-token reports) pass through a **bank-side fail-closed egress firewall** before reaching the consortium bus/API, then a **server-side ingress validator**, producing `M6` hints after `k >= 2` corroboration.
3. **Periodic (federated learning & MLOps):** outer refresh cycles run synchronous inner FedAvg rounds, validation gates, and registry promotion/rollback.

For portability and future scale beyond the four simulated banks, the prototype uses lightweight local equivalents (in-process queue, Polars/DuckDB + Parquet, NetworkX) behind narrow swappable interfaces (`send`/`receive`, `BankAdapter`, `AggregatorStrategy`, `GraphStore`, `Tokenizer`) so **Redpanda/Kafka, Redis, Spark, and a distributed graph database** can be adopted for production without redesigning the security boundary (see Section 20).

---

## 1. Scope, terminology, and intended claim

### 1.1 Intended problem statement

The dataset is labelled for **money laundering / illicit transactions**, not generic card fraud. FinShield should therefore be described as a privacy-preserving collaborative financial-crime or anti-money-laundering (AML) intelligence prototype. It may be discussed as adjacent to fraud detection because laundering can involve proceeds of financial crime, but results on `Is Laundering` must not be relabelled as generic fraud-detection performance.

The core supervised target is the transaction-level field `Is Laundering`:

- `0`: the transaction is not labelled as laundering in this synthetic dataset;
- `1`: the transaction is labelled as laundering.

The model output is a risk estimate to support human investigation. It is not a legal determination that an account holder committed a crime, nor a definitive verdict about an individual or institution.

### 1.2 What the prototype demonstrates

FinShield is intended to demonstrate that four simulated institutions can:

- train local transaction-level models on their own partitions;
- improve a shared transaction model using federated learning without sending raw transaction rows to the central server;
- share restricted pseudonymous entity intelligence through a separate channel;
- identify graph structures that span simulated institutions;
- quantify selected privacy risks and utility trade-offs;
- release updated global models through a controlled MLOps lifecycle; and
- present risk scores, explanations, graph context, and privacy / training evidence to investigators.

It does not establish production-level compliance, complete privacy, real-world laundering prevalence, or real-world detection effectiveness. The data and institutions are synthetic simulations.

### 1.3 Terminology used in this document

| Term | Meaning in FinShield |
|---|---|
| Source bank ID | A bank identifier appearing in the IBM transaction data, such as the value in `From Bank` or `To Bank` |
| Consortium bank / client | One of the four simulated institutions A–D that hosts a group of source bank IDs |
| Account entity | An account uniquely identified by the composite key `(source_bank_id, account_id)` |
| Transaction owner | The consortium client responsible for the originating account and the transaction row's local record and label |
| Federated client MLP | The local copy of the shared MLP that starts each federated job from the current Global MLP and contributes protected updates |
| Local-only MLP | An independent neural-network baseline trained only on one consortium client's data; it does not contribute weights to FedAvg |
| Global MLP | The shared MLP produced by federated aggregation and distributed to all participating clients |
| Channel A | The model-update / federated-learning communication channel |
| Channel B | The HMAC-token and graph-edge intelligence channel |
| Pattern attempt | A multi-transaction laundering structure described in `HI-Small_Patterns.txt` |
| Outer MLOps cycle | The scheduled data-refresh, federated-training, validation, and possible release process |
| Inner federated round | One server-to-client model broadcast, client-local training, update return, and aggregation iteration within a federated job |

---

## 2. Dataset foundation: IBM AML-Data HI-Small

### 2.1 Dataset provenance and nature

IBM describes AML-Data as synthetic financial transactions generated using a multi-agent virtual-world model of banks, individuals, and companies. The data is not produced by anonymising real customers. It includes ordinary financial activity and labelled money-laundering activity. The dataset was introduced in the NeurIPS 2023 Datasets and Benchmarks paper *Realistic Synthetic Financial Transactions for Anti-Money Laundering Models*.

The core release selected for FinShield is the **HI-Small** variant, where HI denotes the higher-illicit group relative to the LI variants. IBM describes the data as synthetic multi-agent financial activity, and the dataset paper is published in the NeurIPS 2023 Datasets and Benchmarks track [1][2]. The working-scale profile commonly reported for HI-Small is approximately:

| Dataset property | Reported profile |
|---|---:|
| Transaction rows | 5,078,345 |
| Composite account / graph nodes | Approximately 515,088 |
| `Is Laundering = 1` rows | Approximately 5,177 |
| Transaction-level illicit prevalence | Approximately 0.102% |
| Nominal regular-activity window | 1–10 September 2022 |
| Transaction columns | 11 |
| Pattern typologies | Eight named typology categories |

These are **reference counts**, not constants to hard-code. Dataset mirrors and release revisions may differ, and account counts depend on the key definition. Every FinShield run must profile the exact downloaded files and save the resulting row counts, positive counts, account-key cardinalities, timestamp range, column schema, and file hashes in a run manifest.

### 2.2 Required and optional source files

The core pipeline requires:

| File | Role | Required? |
|---|---|---|
| `HI-Small_Trans.csv` | Transaction-level records and binary laundering target | Yes |
| `HI-Small_Patterns.txt` | Attempt-level laundering typology and transaction membership annotations | Yes for graph-pattern evaluation; not required to train the base binary transaction classifier |
| `HI-Small_accounts.csv` | Account metadata / synthetic Entity ID mapping | Required for the current metadata-backed entity-graph scope; not required for the base transaction-only classifier |

Do not assume every mirror or Kaggle revision contains identical files or schemas. Pin the Kaggle dataset version or source revision and record the download provenance. The transactions file and pattern sidecar must be checked to ensure they belong to the same release.

### 2.3 Transaction schema

The transaction CSV has the following logical fields:

| Source field | Logical meaning | Usage |
|---|---|---|
| `Timestamp` | Transaction timestamp, minute resolution | Time ordering, temporal splits, rolling windows |
| `From Bank` | Source institution identifier | Account identity, source ownership, consortium mapping |
| `Account` (first occurrence) | Source account identifier | Sender entity identity |
| `To Bank` | Destination institution identifier | Account identity, destination ownership, cross-bank mapping |
| `Account` (second occurrence; often loaded as `Account.1`) | Destination account identifier | Receiver entity identity |
| `Amount Received` | Amount received, denominated in `Receiving Currency` | Currency-aware transaction feature |
| `Receiving Currency` | Currency of received amount | Categorical currency feature and scale selection |
| `Amount Paid` | Amount paid, denominated in `Payment Currency` | Currency-aware transaction feature |
| `Payment Currency` | Currency of paid amount | Categorical currency feature and scale selection |
| `Payment Format` | Payment rail / format | Categorical transaction feature |
| `Is Laundering` | Binary transaction-level target | Supervised target; never an input feature |

**CSV parsing requirement:** The account column name is duplicated in the source header. The loader must assert the raw header and rename the two account fields positionally to canonical names such as `src_account` and `dst_account`. Do not rely on a pandas or Polars automatic duplicate-column renaming convention as part of the data contract.

**Identifier type requirement:** Read `From Bank`, `To Bank`, `Account`, and the destination account identifier as strings. Do not cast bank identifiers to integers if doing so can remove leading zeroes or merge distinct identifiers.

### 2.4 Dataset profile and integrity audit

The preparation pipeline must create a machine-readable dataset profile before any split or model training. At minimum, record:

- source URL, Kaggle slug, pinned version / revision, and retrieval time;
- SHA-256 hashes of every raw file;
- row count and exact column header of `HI-Small_Trans.csv`;
- count of `Is Laundering = 0` and `Is Laundering = 1`;
- minimum and maximum timestamp and daily transaction counts;
- number of distinct `From Bank` identifiers and `To Bank` identifiers;
- number of distinct source `(bank, account)` composite entities;
- number of distinct destination `(bank, account)` composite entities;
- number of distinct entities after taking the union of source and destination keys;
- number of self-transfer rows under the composite entity key;
- counts by payment format and currency pair;
- missing-value, malformed-value, duplicate-row, and invalid-timestamp counts;
- pattern-sidecar block count, transaction-entry count, typology counts, and join coverage;
- any rows excluded from the main activity window and the reason for exclusion.

The profile must distinguish the number of rows in `HI-Small_accounts.csv` from the number of unique transaction graph entities. These are not automatically the same quantity.

### 2.5 Important timestamp-tail audit

The nominal regular-activity period is commonly described as 1–10 September 2022. However, independent audits of particular HI-Small CSV releases report that some downloaded files contain a small trailing set of rows timestamped after 10 September, extending into 11–18 September.

One independent checksum-specific audit of a HI-Small CSV reports **1,108 rows** in this tail, of which **655 are labelled laundering**. That corresponds to approximately 59.1% positive in that tail, not 100% [8]. This is not an IBM guarantee for every mirror or revision. The exact file in the FinShield project must be checked locally before applying any date filter.

Required handling:

1. Profile all timestamps before selecting the main modeling window.
2. Treat 1–10 September as the planned regular-activity window, subject to verifying the selected file.
3. Exclude post-window tail rows from the primary chronological train / validation / test experiment if the audit confirms that they form an anomalous, label-concentrated tail.
4. Do not delete the tail. Preserve it in a separate audit partition or Parquet artifact with the source file hash and exclusion reason.
5. Report the number of removed rows and positive labels, and optionally run a separately labelled tail-sensitivity analysis.
6. Do not claim that all tail rows are laundering unless the exact pinned file's own label count establishes that claim.

The purpose of this control is to avoid a model learning a date-range shortcut that is unrelated to the underlying laundering behaviour.

### 2.6 Pattern sidecar and ground-truth limits

`HI-Small_Patterns.txt` contains `BEGIN LAUNDERING ATTEMPT` / `END LAUNDERING ATTEMPT` blocks that group transactions into named typologies. The eight typology names are:

- `FAN-IN`
- `FAN-OUT`
- `CYCLE`
- `BIPARTITE`
- `STACK`
- `RANDOM`
- `SCATTER-GATHER`
- `GATHER-SCATTER`

A checksum-specific third-party audit reports approximately 370 pattern attempts and 3,209 transaction entries across these pattern blocks; the same audit reconciles 1,968 additional positive rows that have no named pattern-sidecar membership [9]. The transaction-level `Is Laundering` label count is commonly reported as 5,177. Thus, the pattern sidecar should be treated as **partial typology attribution**, not a complete mapping from every positive row to a named pattern. Positive rows without a matching pattern-sidecar entry remain positive laundering labels; they are not negative examples.

Pattern parser requirements:

- Implement a strict state-machine parser for block boundaries.
- Reject nested `BEGIN` blocks, unmatched or mismatched `END` blocks, malformed rows, unknown typologies, empty attempts, and rows outside a block.
- Preserve `pattern_id`, typology, attempt detail if present, transaction key, and transaction position within the attempt.
- Preserve multiple pattern memberships if a transaction appears in more than one pattern attempt.
- Build transaction join keys from exact source-row text before casting amounts to floating point. Do not rebuild keys by formatting parsed floats to a fixed number of decimal places; some currency rows may carry more precision.
- Validate the pattern-to-transaction join through count reconciliation. Unmatched sidecar entries and duplicate memberships must be logged, not silently dropped.
- Keep `Is Laundering` and the pattern annotations out of model input features.

The pattern sidecar is used for graph-pattern evaluation and, if explicitly added, a separate typology-learning task. It is not needed as an extra dataset for the base MLP or XGBoost training.

### 2.7 Currency treatment: do not assume USD values

`Amount Paid` is denominated in `Payment Currency`; `Amount Received` is denominated in `Receiving Currency`. The transaction CSV does not provide a direct universal USD value or a complete timestamped FX-rate table as a separate feature.

Therefore:

- Do not rename raw amount fields to `amount_paid_usd` or `amount_received_usd` without a documented conversion source.
- Keep paid and received amount values associated with their own currency codes.
- Add currency identifiers as categorical features.
- Use `log1p` on non-negative amounts after applying a currency-aware scale or normalization policy.
- Fit any per-currency scaling constants using the training portion only, then freeze and distribute the same constants to all four clients.
- If an external FX table is later introduced, record its provider, timestamp convention, currency coverage, and version; apply it consistently and only using rates available at the transaction time.
- A ratio between paid and received numeric values is not inherently an amount difference or loss when the currencies differ. If used, call it an observed conversion ratio and retain both currency identifiers. Validate its meaning and stability before using it as a predictive feature.

For the first prototype, currency-aware raw features plus common training-derived scaling are safer than silently treating all amounts as one currency.

### 2.8 License and synthetic-data statement

IBM's GitHub repository notes that the repository code and the dataset have different licenses: the repository is under Apache-2.0, while the actual data is released under CDLA-Sharing-1.0. FinShield must observe the dataset license and include appropriate source attribution. Synthetic means the transactions are generated rather than copied from real customer records; it does not mean the model, token graph, or update channel has a mathematical privacy guarantee by default.

---

## 3. Four-consortium-client data partitioning and ownership model

### 3.1 Partitioning decision

FinShield uses **source-bank-aware partitioning with Largest Processing Time (LPT) greedy assignment**. The partitioning is performed over the source bank identifiers in the HI-Small release, not by random transaction-row shuffling and not by splitting the data into four arbitrary equal row samples.

The purpose is to create four simulated consortium clients with closely balanced transaction workloads while keeping each source bank identifier intact within one consortium client. This preserves source-bank ownership semantics and retains authentic cross-client transaction relationships under the constructed consortium mapping.

The current persisted mapping is the source of truth. The partitioning script and its `source_bank_to_client.csv` mapping must be versioned and hashed. Re-running a partition job must use the persisted mapping unless a new partition version is deliberately created and evaluated.

### 3.2 Identifier normalisation rules

The transaction and account metadata files encode bank IDs with inconsistent zero padding. Normalise bank IDs before any join or partition mapping.

Canonical bank-ID normalisation:

- trim surrounding whitespace;
- represent the value as a string;
- remove leading zeroes while preserving a single `0` for a zero-valued identifier;
- retain the original source value in an audit column where useful.

Do **not** remove leading zeroes from account numbers. Account numbers remain strings.

Canonical account identity:

`account_key = (normalized_bank_id, account_number)`

The composite key is required because an account-number string is not guaranteed to be globally unique across source banks. Use this key for account joins, entity indexing, graph node creation, source and destination behavioural histories, and account-token generation.

The two repeated account columns in the transaction CSV must be renamed by position to `src_account` and `dst_account`. Do not depend on a library's automatic duplicate-column naming behaviour.

### 3.3 LPT source-bank assignment algorithm

The implemented partition process is:

1. Read the set of distinct normalised bank IDs appearing in the union of `From Bank` and `To Bank`; include any additional bank IDs present in the validated accounts metadata file.
2. Count the number of transaction rows originating from each normalised source bank ID, using `From Bank` as the workload measure.
3. Sort source bank IDs in descending order of originated transaction count.
4. Assign each complete source bank ID to the consortium client with the smallest accumulated originated-transaction workload.
5. Use a deterministic tie-break order for equal workloads and source bank IDs so the mapping is reproducible.
6. Continue until every normalised bank ID has exactly one consortium-client assignment.
7. Persist the complete mapping, the source-file hashes, the algorithm version, the tie-break policy, the assignment timestamp, and a hash of the mapping artifact.
8. Validate that every source and destination bank ID in the transaction file and every bank ID in the accounts file resolves through the mapping.

The assignment is based on originated transaction workload and does not use `Is Laundering`, `Entity ID`, `Entity Name`, or the pattern sidecar. It must remain target-independent. The algorithm balances volume; it does not guarantee strongly non-IID label distributions. Any deliberate label-skew intervention must be a separately named experiment applied only to training data and must leave validation and test distributions unchanged.

### 3.4 Current partition audit snapshot

The following values are measurements from the project's uploaded HI-Small data and persisted mapping. They are run-specific audit values, not hard-coded dataset constants. Recompute and compare them whenever the raw release or mapping changes.

| Partition metric | Bank A | Bank B | Bank C | Bank D | Total |
|---|---:|---:|---:|---:|---:|
| Assigned source bank IDs | 7,605 | 7,621 | 7,622 | 7,622 | 30,470 |
| Owned transaction rows | 1,269,587 | 1,269,586 | 1,269,586 | 1,269,586 | 5,078,345 |
| `Is Laundering = 1` | 1,503 | 1,209 | 1,236 | 1,229 | 5,177 |
| Laundering prevalence | 0.1184% | 0.0952% | 0.0974% | 0.0968% | 0.10194% |
| Account metadata rows | 113,265 | 134,860 | 134,295 | 136,161 | 518,581 |

The observed prevalence is relatively close across the four current clients. Do not describe this particular LPT partition as a highly imbalanced or deliberately scarce-positive setup. A separate, explicitly documented scarcity / non-IID experiment is required if the team wants to make a claim about a strongly disadvantaged client.

### 3.5 Current cross-consortium transaction matrix

Rows identify the consortium client owning the source side; columns identify the consortium client owning the destination side. Values are transaction-row counts from the current partition audit.

| From / To | Bank A | Bank B | Bank C | Bank D | Row total |
|---|---:|---:|---:|---:|---:|
| Bank A | 370,546 | 298,367 | 296,080 | 304,594 | 1,269,587 |
| Bank B | 227,724 | 461,844 | 289,750 | 290,268 | 1,269,586 |
| Bank C | 226,538 | 291,568 | 462,474 | 289,006 | 1,269,586 |
| Bank D | 228,990 | 281,889 | 288,209 | 470,498 | 1,269,586 |

The current mapping contains 3,312,983 cross-consortium transactions, approximately 65.24% of all rows. It contains 3,797 cross-consortium laundering-labelled transactions, approximately 73.34% of the laundering-labelled rows. These values establish that the implemented mapping preserves a substantial number of cross-client relationships; they do not by themselves prove that the graph detector identifies those relationships correctly.

### 3.6 Transaction ownership rule

A complete transaction row belongs to the consortium client mapped from its originating `From Bank` identifier.

- The sender-side owner stores the original row, its transaction-level label, and locally generated features.
- The destination-side owner does not receive a duplicate full transaction row.
- The destination-side institution may contribute its own local account observations and may receive an approved relationship hint through Channel B.
- The central graph server receives only the approved tokenised edge representation, not the original CSV row. The partitioned accounts metadata is held by the client mapped from its normalised `Bank ID`; `Entity ID` and `Entity Name` remain local.

Each raw transaction row must have exactly one owning client. The receiving consortium client is identified by looking up the mapping for `To Bank`; this association is used for cross-consortium measurements and approved intelligence routing, not to copy the raw row.

### 3.7 Account metadata and entity mapping

The validated `HI-Small_accounts.csv` contains account-level metadata fields including bank name, bank ID, account number, entity ID, and entity name. The current file has 518,581 metadata records and 166,207 distinct synthetic Entity IDs.

Observed metadata relationships from the supplied partition audit:

- 63,518 entities are associated with multiple accounts;
- 63,362 entities are associated with accounts at multiple source banks; and
- 58,491 Entity IDs occur across more than one of the four simulated consortium clients.

Assign each metadata row to the client mapped from its normalised `Bank ID`. Use `(normalized_bank_id, account_number)` to join the metadata row to transaction endpoints. Keep `Entity ID` and `Entity Name` local. If cross-client synthetic-entity intelligence is enabled, generate a separately domain-separated HMAC entity token from the synthetic Entity ID. Never transmit raw Entity IDs or Entity Names.

The Entity ID metadata provides explicit synthetic linkage between accounts. This is a dataset-provided simulator relationship, not evidence that real financial institutions possess a common cross-bank customer identifier. Results based on these Entity IDs must be reported separately from behavioural candidate-linking results.

### 3.8 Pattern distribution under the current mapping

The supplied `HI-Small_Patterns.txt` contains 370 laundering pattern attempts and 3,209 transaction entries under the current parser/audit. Under the current source-bank-to-consortium mapping, 343 attempts span more than one consortium client, approximately 92.7% of the parsed attempts.

These measurements are used to plan graph evaluation. They must be recomputed after any parser, mapping, or raw-file version change. Pattern annotations remain evaluation metadata and are not model input features.

### 3.9 Required partition artifacts

The partition process must produce and version at least:

- `source_bank_to_client.csv` — complete normalised source-bank-to-client map;
- `partition_run_summary.csv` — per-client row, label, account, and source-bank counts;
- `cross_consortium_matrix.csv` — source-client to destination-client row counts;
- `partition_manifest.json` — raw file hashes, normalisation version, LPT algorithm version, tie-break policy, timestamp, output hashes, and reconciliation results;
- four transaction partitions, one per client;
- four account metadata partitions, one per client; and
- a partition validation report.

### 3.10 Partition acceptance invariants

A partition run is valid only if all of the following hold:

1. Every distinct normalised bank ID found in the transaction and metadata files appears exactly once in the mapping.
2. Every transaction row maps to exactly one owner through its `From Bank` value.
3. No raw transaction row is duplicated across client transaction partitions.
4. The sum of client transaction row counts equals the source transaction row count.
5. The sum of client positive-label counts equals the source positive-label count for the same selected time scope.
6. Every source and destination account reference resolves to a composite account key; unresolved references are reported and block release until explained.
7. Account metadata assignment uses the normalised metadata `Bank ID` and preserves account-number strings.
8. The mapping is deterministic and target-independent.
9. Cross-consortium counts recomputed from the mapping match the stored audit summary.
10. The mapping and output partition hashes are stored with every downstream experiment and model lineage record.

## 4. Data preparation, chronology, and split strategy

### 4.1 Canonical preparation pipeline

`data/prepare_aml.py` is responsible for:

1. Load and validate the pinned raw transaction file.
2. Assert the expected source header and rename duplicated account columns positionally.
3. Read all identifiers as strings. Normalise bank IDs under Section 3 while preserving leading zeroes in account numbers and retaining original source values for audit.
4. Parse `Timestamp` using the exact source format and retain the original source string for audit / sidecar joins.
5. Validate non-negative amounts, known currencies, known payment formats, valid binary labels, and non-null required fields.
6. Build a unique row identifier that does not depend on a lossy float formatting step.
7. Profile the complete date range, including any post-window tail.
8. Separate the anomalous tail from the primary activity window if verified.
9. Parse and reconcile `Patterns.txt` separately.
10. Build the source-bank-to-consortium mapping.
11. Create normalized Parquet artifacts and the split manifest.

Suggested data artifacts:

- `data/raw/hi_small/HI-Small_Trans.csv`
- `data/raw/hi_small/HI-Small_Patterns.txt`
- `data/raw/hi_small/HI-Small_accounts.csv` (required for the current metadata-backed entity-graph scope; the base transaction classifier can still run without it)
- `data/processed/hi_small/transactions.parquet`
- `data/processed/hi_small/pattern_memberships.parquet`
- `data/processed/hi_small/entity_index.parquet`
- `data/processed/hi_small/tail_audit.parquet`
- `data/processed/hi_small/split_manifest.json`
- `data/processed/hi_small/dataset_profile.json`

Raw data must not be committed to the source repository unless distribution is explicitly permitted by its license and project policy.

### 4.2 Primary chronological split

Use a calendar-time split over the verified regular-activity window. The planned first split is:

| Partition | Calendar period | Role |
|---|---|---|
| Train | 1–6 September 2022 | Local XGBoost, local MLP baseline, and federated MLP training |
| Validation | 7–8 September 2022 | Threshold selection, calibration, early stopping, privacy-utility selection, and final promotion gates |
| Test | 9–10 September 2022 | One-time final evaluation of the selected model and cross-bank graph pipeline |

This is a project-selected chronological 6/2/2 day split. It should not be described as an IBM-mandated split. The current supplied partition audit reports the following counts for the selected file and main activity window:

| Partition | Transaction rows | Positive laundering labels | Observed prevalence |
|---|---:|---:|---:|
| Train, 1–6 September | 3,248,921 | 2,530 | 0.0779% |
| Validation, 7–8 September | 965,524 | 1,036 | 0.1073% |
| Test, 9–10 September | 862,792 | 956 | 0.1108% |
| Tail audit, 11–18 September | 1,108 | 655 | 59.1% |

These are measurements from the project's current uploaded files and must be recomputed for any changed source-file hash. The three main partitions sum to 5,077,237 rows and 4,522 positive labels; the separate tail accounts for the remaining 1,108 rows and 655 positive labels. The tail is not silently discarded and is not merged into the primary test set.

After preparation, report the actual row and positive counts for each period because transaction volume is not uniform over calendar time.

The test period must not be used for training, feature-scaler fitting, threshold selection, calibration, early stopping, trust-threshold tuning, graph-detector threshold selection, or model promotion.

### 4.3 Timestamp boundaries and same-minute events

The timestamp field has minute resolution and does not encode an ordering for transactions sharing the same timestamp. Define deterministic half-open time boundaries, for example:

- Train: `2022-09-01 00:00 <= t < 2022-09-07 00:00`
- Validation: `2022-09-07 00:00 <= t < 2022-09-09 00:00`
- Test: `2022-09-09 00:00 <= t < 2022-09-11 00:00`

The boundaries must be adjusted if the exact selected file's audited regular window differs. For rolling features, use only records with timestamps strictly earlier than the scored transaction's timestamp. Do not use arbitrary row order to infer causal order among transactions with identical minute-level timestamps.

### 4.4 Expanding-window MLOps replay

The 2-day MLOps refresh schedule can be demonstrated using an expanding-window replay inside the six-day training period:

| Outer cycle | Newly available block | Cumulative data eligible for model training after labels mature | Forward evaluation block |
|---|---|---|---|
| Cycle 1 | Days 1–2 | Days 1–2 | Days 3–4 |
| Cycle 2 | Days 3–4 | Days 1–4 | Days 5–6 |
| Cycle 3 | Days 5–6 | Days 1–6 | Days 7–8 (formal validation) |

Days 3–4 and 5–6 are first used as forward evaluation windows for the model available before those periods, and may become training data in later cycles after their labels are available. This is a chronological replay, not random cross-validation.

Days 7–8 are the final formal validation window for promotion decisions. Days 9–10 remain the untouched final test window. Intermediate forward evaluations are useful operational evidence but do not replace the final holdout.

If a label-maturity delay is simulated, only labels that would have become available by the relevant cycle cutoff may enter that cycle's training set. The synthetic dataset exposes its labels in the file, but the prototype should explicitly state whether it assumes immediate label availability or applies a delay.

### 4.5 Class imbalance and sampling

The laundering class is rare. Preserve the natural class distribution in validation and test. If downsampling the normal class to reduce training cost:

- apply it only inside the training period;
- do it independently and reproducibly at the client level;
- save inclusion probabilities or sample counts;
- retain enough positive and negative examples for stable local training;
- do not alter the untouched test distribution; and
- report the natural test prevalence with every PR-AUC result.

A class-weighted loss or focal loss may be used. Do not report accuracy as the primary success metric.

---

## 5. Shared feature engineering for HI-Small

### 5.1 Feature contract

All clients must use the same ordered feature names, dtypes, categorical vocabularies, missing-value rules, scaling parameters, and feature-schema version for the federated MLP.

The feature schema is defined centrally as a versioned contract, while the feature values are calculated locally at each bank. The schema owner may publish the approved transformations and fixed scaling constants; it must not require raw client transactions to be uploaded to the central server.

### 5.2 Transaction-level features

The initial transaction feature family should include:

| Feature | Definition / control |
|---|---|
| `log_amount_paid_scaled` | `log1p` of paid amount after currency-aware scaling |
| `log_amount_received_scaled` | `log1p` of received amount after currency-aware scaling |
| `payment_currency` | One-hot or agreed embedding / categorical encoding |
| `receiving_currency` | One-hot or agreed embedding / categorical encoding |
| `currency_pair` | Agreed encoding of paid and received currency pair |
| `currency_mismatch_flag` | Indicates whether payment and receiving currencies differ |
| `observed_conversion_ratio` | Optional ratio of received to paid numeric values; use only with both currencies encoded and after validating the feature's interpretation |
| `payment_format` | One-hot encoding for the observed payment-format vocabulary |
| `hour_sin`, `hour_cos` | Cyclical hour-of-day representation |
| `day_sin`, `day_cos` | Cyclical day-of-week representation where the time span supports it |
| `self_transfer_flag` | Source and destination composite entity IDs are equal |

Do not include `Is Laundering` or fields from `Patterns.txt` as input features. Raw account strings and raw bank identifiers are not predictive feature inputs. Bank identifiers are used for ownership, mapping, and composite entity construction.

### 5.3 Sender and receiver behavioural windows

HI-Small supports repeated sender and receiver histories. Compute both sides of account behaviour using rolling windows of 1 hour, 6 hours, and 24 hours.

For the source entity:

- outgoing transaction count;
- unique destination counterparties;
- outgoing amount volume, represented in a currency-aware manner;
- outgoing transaction burst / velocity;
- average or robustly scaled outgoing amount; and
- recent change relative to the source entity's own historical activity.

For the destination entity:

- incoming transaction count;
- unique source counterparties;
- incoming amount volume, represented in a currency-aware manner;
- incoming burst / velocity;
- average or robustly scaled incoming amount; and
- recent change relative to the destination entity's own historical activity.

Additional flow features may include:

- outgoing-to-incoming transaction-count ratio;
- currency-consistent outgoing-to-incoming volume ratio;
- observed pass-through ratio over a defined window; and
- time from prior incoming activity to subsequent outgoing activity.

The flow ratios must define which currency-normalised values they use. A ratio that combines incompatible raw currencies is invalid. Zero-denominator handling and clipping must be deterministic and versioned.

### 5.4 Local graph features

The local client can derive graph features from the relationships it is permitted to observe:

- in-degree and out-degree;
- unique counterparties in recent time windows;
- relay indicator when an entity receives funds and later sends a similar currency-aware amount onward;
- number or risk-band summary of locally known flagged neighbours; and
- local connected-component or neighbourhood statistics, if they can be computed without using future edges.

A local graph feature must use only edge information available at the transaction's scoring time.

### 5.5 Cross-bank graph features

After the central token graph processes Channel B messages, it may return approved features such as:

- `seen_at_n_banks`;
- `neighbour_risk_global`;
- `component_size`;
- `component_bank_count`;
- `in_known_ring`; and
- graph detector scores or flags that are approved for the receiving bank.

A bank joins these features to its local entities using its own token map. These features are generated after a graph exchange and must not be treated as if they were available before the exchange occurred.

### 5.6 Leakage controls

Mandatory controls:

1. Rolling features use only timestamps strictly earlier than the row being scored.
2. The row's own `Is Laundering` label is never used in its feature computation.
3. `Patterns.txt` typology and membership annotations never enter the model input matrix for ordinary binary laundering classification.
4. Fit scalers, imputers, feature selectors, and calibration transforms on training data only.
5. Keep validation and test labels out of feature construction and graph-neighbour risk computation.
6. Do not compute graph neighbourhoods from future transactions when scoring historical transactions.
7. Keep exact source-row and pattern-sidecar keys for audit, not as model features.
8. Run a leakage audit before every reported experiment.

---

## 6. Transaction-level machine-learning models

### 6.1 Local XGBoost model

**Task:** transaction-level binary laundering classification within one simulated institution.

**Input:** local transaction features from the shared feature contract, excluding raw identifiers and target/typology labels.

**Output:** calibrated local transaction laundering score `s_local`.

**Training:** each client trains and evaluates its own XGBoost model on its private data. The tree model remains local and is not aggregated with FedAvg.

Initial FT-07 configuration to carry forward as a starting point, then tune using HI-Small validation data:

| Parameter | Starting configuration |
|---|---:|
| Estimators | Up to 400 |
| Maximum depth | 6 |
| Learning rate | 0.05 |
| Row subsample | 0.8 |
| Column sample by tree | 0.8 |
| Positive-class weight | Training negatives / training positives |
| Evaluation metric | PR-AUC / `aucpr` |
| Tree method | `hist` |

Use early stopping based on training-period validation only. Use SHAP TreeExplainer for the top feature contributions associated with each local XGBoost alert. These explanations describe the XGBoost score, not the MLP or graph-engine decision.

### 6.2 Local-only MLP baseline

**Task:** independent neural-network benchmark for a bank.

Each bank trains a separate MLP using only that bank's private data. This model is not the federated client model and does not contribute parameter updates to the Global MLP.

It exists to measure whether collaboration improves on a neural network that has access only to one institution's training data. It should be evaluated alongside local XGBoost in the baseline experiment.

### 6.3 Federated client MLP

**Task:** contribute locally learned transaction-level laundering patterns to a shared model.

At the start of each federated job, each participating bank loads the current approved Global MLP weights. It then trains that local copy on its own eligible transaction data and computes a model update relative to the global starting checkpoint.

This model is a client-side training replica. It is not an independently initialised network.

### 6.4 Global MLP

**Task:** transaction-level binary laundering classification using patterns learned across the four simulated institutions.

The Global MLP has the same input schema and parameter structure as every federated client MLP. Its weights are produced by federated aggregation. Each bank can run the approved Global MLP on its own private transaction features without sending those features or rows to the server.

**Output:** calibrated global transaction laundering score `s_global`.

### 6.5 MLP architecture and training settings

Carry the FT-07 architecture forward as the initial configuration:

`input -> 128 -> 64 -> 32 -> 1 logit`

- ReLU hidden activations.
- Dropout 0.2.
- `BCEWithLogitsLoss` with a positive-class weight initially near `sqrt(negative_count / positive_count)`, or an evaluated focal-loss alternative.
- Adam optimizer, learning rate 1e-3 for non-DP runs as an initial value.
- Batch size 1024 as an initial value.
- Use LayerNorm or no normalization layer; avoid BatchNorm in the non-IID FedAvg design because client-specific batch statistics can make parameter aggregation problematic.
- Apply sigmoid only when converting the output logit to a probability for scoring.

These are starting hyperparameters, not guaranteed optimal values. Tune with training and validation data only. Record every change in the experiment configuration.

### 6.6 Calibration and threshold selection

Calibrate local XGBoost and Global MLP scores so that the fusion stage receives comparable probability-like scores. Use Platt scaling or isotonic calibration fitted on validation data, with the calibration scope documented per bank or globally as selected.

Choose operating thresholds on validation data to meet a fixed false-positive-rate target or an operational alert budget. Report recall at the selected false-positive rate or alert budget on the test set. Do not tune the threshold on test labels.

---

## 7. Federated learning engine — Channel A

### 7.1 Protocol

Use synchronous cross-silo federated learning. All four clients are expected to participate in each core prototype round. The server does not access their raw transaction tables.

A federated job proceeds as follows:

1. The server loads the current approved Global MLP checkpoint.
2. The server broadcasts the same starting weights and feature-schema version to participating banks.
3. Each bank initialises its federated client MLP from those weights.
4. Each client trains locally for the configured number of local epochs on its private eligible data.
5. Each client computes its update relative to the starting global weights.
6. The client applies the selected privacy mode and update controls.
7. Each client sends only the permitted model update and approved metadata.
8. The server validates the update envelope and aggregates accepted updates.
9. The updated candidate weights are evaluated through bank-side evaluation calls; only approved metrics are returned.
10. The server repeats inner federated rounds until the configured maximum, early-stopping condition, or resource limit is reached.
11. The candidate Global MLP is passed to MLOps promotion gates.

### 7.2 Weight-delta definition

For client `k` in round `t`:

`delta_k = local_weights_k - global_weights_t`

The server may aggregate full updated weights using ordinary FedAvg, or aggregate deltas and add the aggregate to the previous global checkpoint. The chosen convention must be consistent across all clients and documented in model metadata.

### 7.3 FedAvg aggregation

The baseline sample-weighted FedAvg aggregation is:

`global_weights_(t+1) = sum_k (n_k / sum_j n_j) * local_weights_k`

where `n_k` is the number of eligible training examples used by client `k` in that round.

The loss objective is the weighted sum of local client objectives. Because the client distributions are non-IID and laundering labels are sparse, monitor each institution's evaluation performance. Do not assume that the largest client should always dominate the global model merely because it has more records.

### 7.4 Federated training settings

FT-07 proposes:

- synchronous training;
- four participating clients;
- two local epochs per round;
- up to 20 inner rounds;
- validation PR-AUC monitoring;
- early stopping if PR-AUC gain is below 0.002 for three consecutive rounds; and
- optional local last-layer fine-tuning for one to two epochs after global training as a personalisation experiment.

Revalidate these settings for HI-Small. The two-day MLOps refresh schedule does not mean there are only three inner FedAvg rounds in the entire project. It means there are up to three outer data-refresh / model-release cycles over the six-day training window; each outer cycle can run its own bounded inner federated job.

### 7.5 Non-IID mitigation

If client drift materially harms the Global MLP, evaluate FedProx by adding a proximal penalty to the local objective:

`L_local(w) + (mu / 2) * ||w - w_global||^2`

Test `mu` values such as 0.01 and 0.1 as starting candidates. Report whether this improves or harms bank-level and aggregate metrics. Personalised final-layer fine-tuning is also an optional experiment, but distinguish its personalised client model from the shared Global MLP.

### 7.6 Trust-aware aggregation

The FT-07 design adapts trust-aware aggregation from the referenced FedFraud work. The proposed FinShield variant:

- measures deviations on clipped client deltas rather than full weight vectors;
- uses a relative, median/MAD-based outlier test rather than a fixed absolute L2 threshold;
- uses cosine similarity to the coordinate-wise median as a second signal;
- flags a client only when the configured independent checks both indicate an outlier; and
- combines client trust with eligible sample count when computing aggregation weights.

A four-client median/MAD estimate is statistically fragile. A genuinely honest but non-IID client can be penalised because its learning direction differs from the other clients. Record this false-penalty rate and present trust scoring as an experimental robustness mechanism, not as a definitive malicious-client detector.

A controlled poisoning experiment may label-flip selected training positives or scale a client's update. The attack must be confined to the training simulation, logged, and evaluated against vanilla FedAvg and trust-weighted aggregation.

---

## 8. Cybersecurity, privacy, and secure communication architecture

### 8.1 Security objectives

FinShield must enforce the principle that raw transaction data remains inside the originating consortium client. The central server coordinates models and graph intelligence but is not a central transaction warehouse.

Security objectives:

1. Authenticate each bank client and the server endpoint.
2. Protect communication confidentiality and integrity in transit.
3. Prevent message forgery, modification, and replay.
4. Restrict each outbound message to a documented field allow-list.
5. Prevent raw transaction rows, raw identifiers, exact amounts, exact timestamps, raw labels, and unrestricted feature vectors from leaving a bank.
6. Reduce information exposed through model updates, graph sketches, flags, behavioural summaries, and returned hints.
7. Restrict cross-bank hints to corroborated, authorised, rate-limited releases.
8. Maintain auditable key versions, model versions, privacy configurations, message counts, rejections, and releases.
9. Make all privacy and cryptographic guarantees explicit and testable; do not describe pseudonymisation or TLS as complete privacy.

### 8.2 Trust model and threat assumptions

| Actor / component | Assumption | Threat | Required defence |
|---|---|---|---|
| External network attacker | Untrusted | Interception, modification, impersonation, replay, denial of service | TLS, mutual TLS where configured, message signatures, timestamps, nonce replay cache, request limits |
| Central intelligence server | Honest-but-curious for the prototype | Inspects received updates, token graph, release metadata, and observable patterns | No raw transaction access, HMAC tokens, bucketed/aggregated messages, DP, optional simulated secure aggregation, query and release controls |
| Participating bank client | Expected to be mostly honest but may be faulty or malicious | Sends malformed, poisoned, oversized, probing, or policy-violating messages | Authentication, signature verification, schema validation, clipping, update checks, trust-aware aggregation where compatible, query controls, audit |
| Compromised bank environment | Not trusted after compromise | Exposes local rows, local token map, signing key, or shared consortium HMAC key | Secret isolation, least privilege, key rotation, revocation, incident response, minimised retention |
| Shared consortium token key | High-value shared secret | Compromise permits candidate token generation and undermines token-linkage resistance | Versioned key lifecycle, protected distribution, no server copy, rotation, query limits, audit; production HSM/KMS or threshold/OPRF design |
| Dashboard user | Authenticated but role-limited | Views data beyond their institution or role | Role-based access, tenant scoping, tokenised central view, local identifier resolution only within the owning bank |

The prototype assumes a semi-honest server and cooperating consortium key holders. It does not claim protection against collusion between a compromised bank and the server, a malicious key-holding bank generating candidate tokens, collusion between banks to satisfy the release threshold, compromise of all bank-side token-key holders, endpoint compromise, or all possible inference attacks.

### 8.3 Security concepts that must remain distinct

| Mechanism | What it provides | What it does not provide |
|---|---|---|
| TLS / HTTPS | Confidentiality and integrity in transit between endpoints | Does not hide request contents from the receiving server |
| Mutual TLS | Adds client-certificate authentication to the transport connection | Does not replace payload authorisation, signatures, or egress validation |
| Digital signature | Sender authenticity and message integrity when keys are protected | Does not encrypt the message or prove that the sender's content is honest |
| HMAC tokenisation | Keyed pseudonymous identifiers with deterministic matching within a key scope | Is not encryption, decryption, anonymity, or proof that two accounts belong to one natural person |
| Differential privacy | A formal bound on specified information leakage under a defined privacy unit and accountant | Does not protect every message or graph feature automatically; does not make raw data sharing safe |
| Secure aggregation | Hides individual model updates from the server when a valid protocol is implemented | Does not prevent malicious aggregate poisoning or all side channels; the prototype mask simulation is not a production protocol |
| Egress firewall | Enforces the application-level outbound data contract | Does not prove that permitted fields cannot leak information through their values or combinations |
| `k >= 2` release threshold | Requires corroboration across multiple distinct clients before a hint is released | Is not k-anonymity or a formal anonymity guarantee; repeated queries can still leak information |

### 8.4 Cryptographic key inventory

FinShield uses three primary key/certificate roles, plus optional transport-client and server-release signing identities. They must not be reused interchangeably.

| Key / certificate | Holder | Purpose | Server access |
|---|---|---|---|
| Per-bank signing private key | One private key per bank client | Sign outbound message envelopes and prove which bank sent them | Server holds only the registered public verification key |
| Shared consortium HMAC token key | Participating bank environments under the consortium trust agreement | Generate deterministic, domain-separated account and synthetic-entity tokens | Never stored or loaded by the central server |
| Server TLS certificate and private key | Server endpoint | Authenticate the server and establish encrypted transport | Held by server endpoint; private key protected |
| Optional per-bank TLS client certificate | Bank client | Mutual TLS client authentication | Server trusts configured client certificate chain; does not use it as the HMAC key or payload-signing key |
| Optional server release-signing key | Server | Application-level signing of M1/M6 artifacts and release manifests | Banks hold the public verification key; private key remains server-side and is distinct from the TLS key |

Use asymmetric signatures for bank message authentication. The bank signing private key must never be sent to the server. The server maintains a bank-ID-to-public-key registry with key status, validity interval, and revocation state. A signing key rotation does not automatically rotate the HMAC token key.

The server TLS certificate is not a bank signing key. TLS protects the connection; the message signature provides application-level origin and integrity evidence that can remain verifiable in an audit record.

### 8.5 Key storage, distribution, rotation, and revocation

Prototype requirements:

- No private key or HMAC secret may be hard-coded in source code, notebooks, committed configuration, container images, or logs.
- Load secrets from a protected runtime secret store or environment-injected secret file with restrictive permissions.
- Keep signing keys separate from the shared HMAC token key.
- Store only public signing keys and key metadata in the server registry.
- Record key identifiers and versions in every relevant message envelope.
- Rotate or revoke a compromised bank signing key independently of the token key.
- Maintain an explicit consortium token-key version and token-period identifier.
- Never transmit the HMAC secret to the central server.

Production target: use a managed secret store, KMS, or HSM for key generation, access policy, rotation, and audit. The prototype's shared-key distribution is a simulation and must be disclosed as such.

**Token-period compatibility requirement:** token rotation must not silently destroy graph continuity during the detection-retention window. The graph engine can only join tokens created under compatible key versions and token periods. Therefore, the token period must be at least as long as the maximum graph look-back / pattern-retention window, or a controlled migration mechanism must be implemented. Rotating the HMAC key at every two-day MLOps refresh would create a new token namespace and break multi-day graph linkage unless old and new tokens are securely bridged. The model-refresh cadence and token-key rotation cadence are separate controls.

On rotation, either expire the previous token namespace after the declared retention period or execute a controlled bank-side re-tokenisation/transition process. Do not claim both immediate unlinkability across periods and unrestricted long-term graph continuity.

### 8.6 Transport security and message envelope

All six message types use an authenticated transport channel. TLS 1.2 or higher is the minimum baseline; TLS 1.3 is preferred where supported. Mutual TLS should be enabled for bank-to-server traffic in the integrated prototype where practical.

Every **bank-originated** message must contain a bank-signed envelope with the following logical metadata. Server-originated M1 and M6 messages are authenticated by the bank's validation of the server TLS endpoint and the integrity checksum of the distributed artifact/payload. A detached server release-signing key may be added if application-level server signatures are required; it must be distinct from the TLS private key.

| Envelope field | Requirement |
|---|---|
| `protocol_version` | Version of the message contract |
| `sender_bank_id` | Authenticated consortium client identifier |
| `recipient_id` | Intended server or bank recipient |
| `channel` | Channel A or Channel B |
| `message_type` | One of the six approved message types |
| `round_id` / `job_id` | Federated round or intelligence-processing job identifier |
| `model_version` | Required for model messages |
| `feature_schema_version` | Required for model-update and scoring compatibility |
| `timestamp` | Message creation time in the defined UTC format |
| `nonce` | Cryptographically random one-time message value |
| `sequence_number` | Monotonic or otherwise replay-detectable message sequence per sender/channel |
| `key_version` | HMAC token-key version where tokens are present |
| `token_period_id` | Token namespace / reporting period where tokens are present |
| `payload_hash` | Hash of canonical payload bytes |
| `signature` | Bank signature for bank-originated messages over canonical envelope metadata and payload hash; server-originated messages use authenticated TLS plus payload checksum unless a separate server release-signing key is configured |

Use deterministic canonical serialization before signing. The server must validate the bank signature over the canonical bytes, not a re-serialized ambiguous representation. Bank clients must validate the server TLS endpoint and payload checksum before accepting M1 or M6. If a separate server release-signing key is configured, clients must also verify that signature.

Server validation order for bank-originated messages:

1. Complete TLS certificate and peer authentication checks.
2. Validate envelope structure and protocol version.
3. Resolve the sender bank's active public signing key.
4. Verify the signature and payload hash.
5. Validate timestamp freshness and allowed clock skew.
6. Reject a duplicate nonce or replayed sequence number using a per-bank replay cache.
7. Validate message type, recipient, job/round context, model version, feature-schema version, token-key version, and token period.
8. Apply the strict payload schema and egress-policy checks.
9. Validate sizes, numerical ranges, and resource limits.
10. Process the payload, record an audit event, and return a signed acknowledgement or rejection code.

The replay cache must have a bounded retention policy at least as long as the accepted message-freshness window. Rejected messages must be logged without copying their forbidden raw payload into ordinary application logs.

### 8.7 Six approved message types and payload contracts

Only these six logical message types are permitted across the FinShield consortium boundary. Each type has a strict schema and version.

| ID | Message | Direction | Approved payload fields | Prohibited payload fields |
|---|---|---|---|---|
| M1 | Global model package | Server -> banks | Model artifact or tensors, model version, architecture ID, feature-schema version, checksum, calibration/threshold version where relevant | Client raw data, local identifiers, another bank's local metrics or records |
| M2 | Protected model update | Bank -> server | Clipped update or updated parameters, privacy-mode metadata, approved effective sample-weight metadata, model version, round ID, schema version | Transaction rows, raw labels, raw account IDs, unrestricted gradients, local features |
| M3 | Aggregated edge sketch | Bank -> server | Source account token, destination account token, currency-aware amount bucket, coarse time bucket, aggregate count, allowed edge type | Raw account IDs, exact amount, exact timestamp, raw transaction row, raw currency amount pair, row-level label |
| M4 | Flag report | Bank -> server | Account/entity token, coarse risk band, approved typology or detector category, coarse reporting period, expiry, submitting client identity in the signed envelope | Raw account/entity ID, exact score if not approved, exact time, raw SHAP row, transaction label |
| M5 | Behaviour sketch | Bank -> server | Optional quantised and bounded behavioural fingerprint for flagged tokens only, using an approved feature allow-list and minimum-support rule | Full local feature vector, raw counterparties, exact activity sequence, exact amount/time values, names, or unrestricted high-cardinality fingerprint |
| M6 | Cross-bank hint | Server -> eligible banks | Token already submitted by that receiving bank, coarse corroboration band, approved graph features, expiry and hint version | Other bank identities, raw account/entity IDs, exact graph path timestamps, exact counterparties, unbounded query results |

M5 is a higher-risk optional payload. It must be disabled in the initial implementation until its feature allow-list, quantisation, minimum-support rule, linkage risk, and release policy have been reviewed. Channel B can demonstrate the required baseline using M3 and M4, with M6 returned under the release gate.

**Sample-count metadata:** FedAvg requires a contribution weight. Exact per-client sample counts reveal transaction-volume metadata. The protocol must declare whether the server receives exact counts, capped counts, rounded / bucketed effective counts, or securely aggregated counts. The privacy-preserving default should use a capped or bucketed effective count unless the experiment explicitly measures the utility difference from exact sample counts. The local exact count remains local. The chosen policy must be recorded in each model round manifest.

### 8.8 Egress firewall and data-loss prevention

FinShield enforces a **two-gate validation boundary** so forbidden raw data never lands on a shared consortium bus, message broker, or central server log:

1. **Gate 1 — Bank-side egress firewall (fail closed):** runs *inside* each bank's private boundary **before** any message is published to an external API or consortium topic (`ingress.updates`, `ingress.edges`, `ingress.flags`). It blocks unknown fields, raw identifiers, exact amounts/timestamps, and row-level labels from leaving the institution.
2. **Gate 2 — Server-side ingress validator (fail closed):** runs centrally upon receipt, verifying mTLS, per-bank asymmetric signature, timestamp freshness, Redis/cache nonce replay protection, version headers, and the exact message-type allow-list **before** writing accepted messages to `validated.*` or invoking downstream processors.

If a broker-based `quarantine` topic or security audit log records a rejected message, it must store **only metadata and rejection reasons** (sender bank, message type, rule violated, timestamp, byte count, envelope hash)—**never the forbidden raw payload body**.

Every outbound payload is validated against a strict message-type allow-list. The firewall must reject unknown fields and nested objects, not merely inspect a few top-level names.

Checks include:

- exact allowed field names and types per message schema;
- maximum payload bytes and maximum list / tensor dimensions;
- numeric finiteness and configured value bounds;
- model tensor shape and dtype compatibility;
- no raw `Account`, `Account.1`, `Account Number`, `Entity ID`, `Entity Name`, or source transaction identifier fields;
- no exact transaction amounts or exact timestamps in Channel B payloads;
- no raw row-level `Is Laundering` label or pattern membership;
- no unapproved local feature vector or arbitrary free-text field;
- token format, key version, and period validation; and
- message count / rate limits.

The egress firewall must fail closed. Any unknown or invalid field causes rejection and a security audit event. The server API must not accept a generic client dataframe, file upload, arbitrary serialized object, or uncontrolled dictionary as a substitute for the six message contracts.

### 8.9 Channel A: model-update protection

Before a model update leaves a client:

1. Verify that the local model began from the expected approved global checkpoint.
2. Verify parameter names, shapes, dtypes, and finite values.
3. Compute the update using the agreed delta convention.
4. Apply the configured update norm clipping bound.
5. Apply the privacy mechanism selected for P0–P3.
6. Apply optional secure-aggregation masking only when P3 is enabled.
7. Attach only approved contribution metadata.
8. Sign the complete message envelope.
9. Pass the payload through the egress firewall.

The server validates model and schema versions, tensor shapes, finite values, clipping bounds where observable, update size, sample-weight policy, and job/round consistency. These checks protect protocol integrity but do not prove that an update is honest or free from poisoning.

For trust-aware aggregation, compare clipped deltas, not unbounded full model weights. The FT-07 robust variant uses a relative median/MAD deviation measure and cosine similarity to the coordinate-wise median; flag a client only when the configured independent checks both fire. With four clients, these statistics are fragile. The system must measure false penalties on honest non-IID clients and must not claim general Byzantine resilience.

### 8.10 Privacy modes P0–P3

| Mode | Mechanism | Privacy interpretation | Server visibility | Trust-scoring compatibility |
|---|---|---|---|---|
| P0 | No DP and no secure aggregation | Baseline with no formal DP guarantee | Individual updates visible | Yes |
| P1 | Clip client update and add Gaussian noise | Client-level DP only if the mechanism and accountant assumptions are satisfied; with four clients the guarantee may be weak and utility cost substantial | Individual noised updates visible | Yes, on noised updates |
| P2 | Record-level DP-SGD at each bank using Opacus, plus required update controls | Record-level transaction-example DP under the configured sampling, clipping, noise, and cumulative accountant | Individual protected updates visible unless P3 is also enabled | Yes, if individual updates remain visible |
| P3 | Pairwise-mask secure-aggregation simulation layered over P1 or P2 | Simulated server view of aggregate update only | Individual updates hidden in the simulation; aggregate visible | No ordinary per-client update deviation scoring |

The dashboard and documentation must identify which mode is active and what privacy unit it protects. Never display an epsilon value without the mechanism, privacy unit, delta, accountant, sample rate, and composition period.

#### P0 — Baseline

P0 is a no-DP comparison mode. It is useful for measuring baseline model utility and the effect of privacy mechanisms. It must never be described as privacy-preserving merely because raw data remains local.

#### P1 — Client-level update noise

P1 clips each client update to a declared norm bound and adds Gaussian noise scaled to the clipping norm. Compose privacy loss across all rounds and outer MLOps cycles using a documented RDP or other valid accountant. Since all four clients participate in the core synchronous protocol, do not claim subsampling amplification that does not apply.

Client-level DP protects a participating client contribution under its defined adjacency. With four clients, the resulting guarantee can be weak and the noise can materially reduce utility. Display client-level epsilon separately from record-level epsilon.

#### P2 — Record-level DP-SGD

P2 applies Opacus PrivacyEngine to the local PyTorch MLP training loop. Record-level DP-SGD requires per-sample gradient clipping, noise addition, and a correct accountant for the actual data-loader sampling and optimizer-step schedule.

Record the maximum gradient norm, noise multiplier, batch/sample rate, optimizer steps, number of epochs, delta, accountant state, and resulting epsilon. Compose the privacy loss across repeated MLOps training cycles if the same records are reused.

The privacy unit is a transaction training record under the stated setup. If multiple transaction rows belong to one account or synthetic entity, record-level transaction DP is not automatically account-level or entity-level DP. Do not claim account-level protection unless the sampler, clipping, and adjacency definition are changed to protect all records belonging to an account/entity.

#### P3 — Pairwise-mask secure-aggregation simulation

P3 adds pairwise masks to client updates so that masks cancel when all expected clients contribute and the server sees only the aggregate. The current prototype scope omits production key agreement, dropout recovery, malicious dropout handling, and a formal secure-aggregation protocol implementation. Describe it as a simulation.

Mandatory P3 invariant: the masked sum must equal the unmasked sum within numerical tolerance for the supported all-clients-present protocol. P3 cannot be combined with ordinary server-side per-client trust scoring because the server must not see individual updates. In P3, rely on clipping and other privacy-compatible aggregate robustness controls.

### 8.11 Channel B tokenisation and key scoping

Use HMAC-SHA-256 with domain separation. Account and synthetic-entity tokens must use different input namespaces.

Canonical account-token input:

`acct | normalized_bank_id | account_number | token_period_id`

Canonical synthetic-entity token input:

`entity | entity_id | token_period_id`

The HMAC key remains with bank clients and is not stored at the central server. The HMAC output is a pseudonymous token, not encrypted data; there is no decryption operation. Keep account tokens and entity tokens in separate token namespaces so they cannot collide semantically.

Because the key is shared across banks, all participating banks can generate tokens for candidate inputs. This makes local key protection and API query restrictions essential. The server should not expose a general-purpose token-existence oracle. Token creation must occur in the local client boundary, and the server accepts only tokens included in signed, policy-compliant reports and edge sketches.

Token rotation policy must be aligned with graph retention. A token created under a new HMAC key or new token period will not match the previous token namespace. If the consortium requires multi-period linking, implement and audit a controlled token migration or a longer-lived period key. Do not rotate at every two-day model refresh without accounting for graph continuity.

### 8.12 Channel B release controls and probing resistance

A cross-bank hint is eligible only when the token has been independently flagged by at least two distinct consortium clients (`k >= 2`) within the configured reporting / retention window.

Release requirements:

- Count distinct authenticated consortium client IDs, not the number of reports.
- Return hints only to a client that previously submitted the token or is otherwise explicitly authorised for that token under the release policy.
- Do not reveal the identity of the other contributing banks.
- Return only coarse corroboration bands and approved graph features.
- Expire flags and hints after the configured retention period.
- Enforce per-bank query budgets, rate limits, and a probing detector.
- Reject queries for tokens not present in that bank's approved submitted-token set.
- Require submitted activity metadata to be consistent with the bank's signed message period.
- Avoid repeated differencing releases by caching a stable release for the same token and period, and avoid exposing exact contributor counts beyond the approved coarse band.
- Log every eligible, denied, expired, and rate-limited release.

`k >= 2` is a corroboration rule, not a formal anonymity guarantee. It reduces single-client probing but does not prove that a report reflects a genuine locally observed transaction. A client can sign fabricated content, two clients can collude, and a bank with the shared HMAC key can generate candidate tokens for known or guessed identifiers. Repeated queries, a compromised shared key, or rare graph structures can still reveal information. The system must disclose these limitations. Stronger production designs should evaluate private set intersection, an oblivious / verifiable PRF, threshold token generation, or an independently operated tokenisation service; these are future scope, not current prototype guarantees.

### 8.13 Behaviour-sketch privacy

M5 behaviour sketches can increase linkability because a high-dimensional behavioural fingerprint may be distinctive even after identifiers are removed. Therefore:

- restrict M5 to flagged tokens only;
- use a versioned allow-list of low-dimensional, quantised aggregate descriptors;
- clip counts and cap histogram bins;
- use coarser time buckets and currency-aware amount bands;
- enforce minimum-support thresholds before release;
- prohibit raw counterparty lists, exact event sequences, raw feature vectors, exact timestamps, and free text;
- evaluate token-linkage and attribute-inference risk before enabling the feature; and
- support disabling M5 independently without disabling M3/M4 graph intelligence.

M5 is optional for the first secure baseline. Its value must be measured against the additional privacy risk and communication cost.

### 8.14 Audit logging, access control, and retention

The security audit log records metadata for all accepted and rejected communication events:

- event ID and UTC timestamp;
- authenticated sender and intended recipient;
- message type, channel, protocol version, round / job ID;
- model, schema, token-key, and token-period versions where applicable;
- payload byte count and approved field names;
- token / edge / report counts, without raw identifiers;
- signature, replay, schema, size, and policy-validation result;
- rejection code or release decision;
- privacy mode and accountant reference; and
- operator or service identity for privileged actions.

Do not put raw account IDs, raw entity IDs, exact transactions, HMAC keys, signing private keys, or unrestricted payload bodies into the audit log.

Apply role-based access to dashboard pages and registry operations. Investigators may resolve a token to a local account only inside the bank that owns the mapping and only where that bank's access policy allows. The central dashboard should use tokenised labels and approved summaries. The owning bank may resolve a token to a local account only within its own authorised interface; a central consortium view must not perform cross-bank raw-identifier resolution. Log privileged access, model promotion, rollback, key rotation, policy changes, and manual overrides.

Define retention by data class: local raw transactions, local token maps, central edge sketches, flags, hints, model updates, model artifacts, and security logs must each have explicit retention and deletion rules. Expired graph intelligence must be removed or made unavailable according to the configured TTL. The prototype must state its retention settings even if deletion is simulated.

### 8.15 Threat response and failure handling

- **Invalid signature:** reject, record a security event, and do not parse/process the payload beyond the minimum envelope needed for audit.
- **Stale timestamp or replayed nonce:** reject and record the replay event.
- **Unknown or forbidden field:** fail closed through the egress firewall; do not silently strip and continue.
- **Oversized or malformed update:** reject before tensor deserialisation or expensive processing where possible.
- **Out-of-range or non-finite model tensor:** reject the update and record the validation reason.
- **Token query outside submitted-token scope:** deny and increment the bank's query-risk counters.
- **Shared token-key compromise:** suspend affected token submissions, revoke the compromised key version, execute a controlled token-period transition, and treat the old token namespace as exposed.
- **Signing-key compromise:** revoke the bank public-key registration for the compromised key and require a new verified key version.
- **Candidate model degradation:** stop promotion and roll back to the last approved model-and-feature bundle.
- **Client dropout under P3:** abort or mark the round incomplete unless the implemented secure-aggregation protocol explicitly supports dropout recovery.

### 8.16 Security claims and non-claims

Permitted claim: the prototype keeps raw transaction rows in client-local storage and enforces an allow-listed protocol for the outbound payloads described in this specification.

Permitted claim: HMAC pseudonyms, bucketed graph sketches, differential privacy modes, and a simulated secure-aggregation mode reduce selected exposure risks, with measured limitations.

Not permitted: claiming that data is completely anonymous, that TLS hides content from the receiving server, that HMAC tokens are encrypted, that `k >= 2` guarantees anonymity, that P3 is production-grade secure aggregation, or that record-level transaction DP provides entity-level DP.

## 9. Channel B: cross-institution entity intelligence and graph engine

### 9.1 Purpose and baseline implementation

Channel B detects suspicious relationships that cannot be evaluated from a single transaction row or one institution's local view. It uses approved HMAC-tokenised account/entity references and aggregated edge sketches to build a central pseudonymous graph.

The baseline implementation is a **NetworkX graph engine with deterministic pattern detectors and numeric feature export**. It is not a trained GNN. A future GNN must be separately designed, trained, versioned, validated, and described as an extension; its weights are not part of the MLP FedAvg process.

### 9.2 Graph entity types

The graph supports two distinct node namespaces:

1. **Account nodes:** HMAC tokens generated from the canonical composite `(normalized_bank_id, account_number)` identity.
2. **Synthetic entity nodes:** domain-separated HMAC tokens generated from `HI-Small_accounts.csv` `Entity ID` values when the account-to-entity metadata is validated and the project enables this enrichment.

Account-to-entity membership edges are included only as tokenised, approved metadata relationships. `Entity Name` is never sent to the central server. The synthetic `Entity ID` mapping is simulator-provided linkage and must not be represented as a real-bank common customer identity system.

### 9.3 Graph construction

The server graph contains:

- tokenised account and optional synthetic-entity nodes;
- directed money-flow edges from source account token to destination account token;
- approved source/destination consortium-client metadata needed for distinct-client corroboration;
- currency-aware amount buckets, not unqualified cross-currency values;
- coarse time buckets;
- aggregated edge counts;
- approved risk bands and graph-release metadata; and
- token expiry and key-period metadata.

The graph server must reject edges that mix incompatible token key versions or token periods unless a documented migration has created a valid mapping. It must not infer identity across incompatible namespaces.

### 9.4 Edge construction and aggregation policy

The transaction owner creates the approved edge sketch from its locally owned transaction row after local token generation. The destination client does not receive the raw row. The sender client may submit an aggregated edge representation that contains only source token, destination token, currency-aware amount bucket, coarse time bucket, aggregate count, and permitted edge metadata.

Aggregation rules must define:

- edge direction;
- time-bucket width and timezone;
- amount-bucket scale per currency or currency-normalised unit;
- treatment of multiple transfers in the same bucket;
- count clipping and optional noise;
- self-transfer handling;
- expiry and graph retention; and
- handling of missing or invalid token metadata.

Exact amounts, exact timestamps, raw labels, raw transaction IDs, and local behavioural feature vectors are prohibited from edge sketches.

### 9.5 Graph-pattern detectors

| Detector | Structural criterion | Numeric output / label |
|---|---|---|
| Fan-in | Multiple distinct source tokens send to one destination token within a bounded window | `fan_in_z`, fan-in flag |
| Fan-out | One source token sends to multiple distinct destination tokens within a bounded window | `fan_out_z`, fan-out flag |
| Pass-through | Incoming and outgoing flow is temporally close and sufficiently similar after currency-aware aggregation | `pass_through_ratio` |
| Chain / relay | A directed multi-hop path preserves a declared amount-bucket relationship | `in_chain`, hop count / path feature |
| Round-trip / cycle | Directed path returns to an earlier token under the configured maximum path length and time window | `in_cycle`, cycle length |
| Structuring | Repeated transfers cluster near configured currency-aware amount bucket boundaries | `near_threshold_count` |
| Linked component | Connected token component spans multiple nodes and clients | `component_size`, `component_bank_count` |
| Scatter-gather | Fan-out structure followed by a fan-in structure within the time-window constraints | `scatter_gather` score / flag |
| Gather-scatter | Fan-in structure followed by fan-out within the time-window constraints | `gather_scatter` score / flag |
| Bipartite | Dense or repeated transfer pattern between two token sets | `bipartite` score / flag |
| Stack | Multi-layer sequence of transfers with configured path and amount-bucket constraints | `stack` score / flag |
| Random | Pattern-sidecar typology only unless a defensible detector is specified | Evaluation label; no unsupported deterministic rule |

The pattern sidecar contains eight named typologies: FAN-IN, FAN-OUT, CYCLE, BIPARTITE, STACK, RANDOM, SCATTER-GATHER, and GATHER-SCATTER. Detector output should be measured against those attempt-level annotations where exact joins are available. Do not claim a detector for `RANDOM` unless the implementation has a defined, testable statistical criterion; its sidecar label can remain an evaluation category.

### 9.6 Account and entity linkage

The graph can link account nodes through two different mechanisms:

- **Metadata-backed synthetic entity linkage:** accounts associated with a common synthetic `Entity ID` are joined through the corresponding entity token. This is a known simulator-provided relation, subject to metadata quality.
- **Behavioural candidate linkage:** accounts are compared through approved, quantised behaviour sketches and graph structure. This is probabilistic and must return a candidate-link confidence, not a same-person assertion.

The system must report which linkage mechanism produced a relationship. Do not merge the two as if they had the same evidentiary strength. Busy merchants and legitimate high-volume entities can produce similar behavioural fingerprints; include legitimate-lookalike evaluation and false-positive analysis.

### 9.7 Pattern-sidecar integration and evaluation

The current partition audit reports 370 parsed pattern attempts, 3,209 transaction entries, and 343 attempts spanning more than one consortium client. These are release- and parser-specific metrics and must be recomputed from the pinned files and mapping.

Use the pattern sidecar only for graph-engine evaluation and separately labelled typology experiments. Do not feed `pattern_id`, typology name, pattern membership, or the source `Is Laundering` label into ordinary classifier features.

Evaluation must distinguish:

- transaction-level laundering classification using `Is Laundering`;
- pattern-attempt detection using sidecar attempts;
- pattern typology classification, if implemented; and
- cross-consortium coverage based on the LPT partition map.

An unmatched pattern annotation must be logged. A positive `Is Laundering` transaction without a sidecar match remains positive for transaction classification.

### 9.8 Cross-bank feature response

The server may return approved cross-bank features per token:

- `seen_at_n_banks` as a coarse corroboration band;
- `neighbour_risk_global` as a bounded aggregate;
- `component_size` in a bucket or clipped value;
- `component_bank_count` as an approved band;
- `in_known_ring` or an approved typology flag; and
- optional behavioural-link confidence with a documented method and uncertainty statement.

Release is subject to the `k >= 2` distinct-client rule, recipient token-submission scope, query budgets, rate limits, expiry, and audit requirements in Section 8. These are graph hints, not authoritative criminality labels.

### 9.9 Local join and scoring

Each receiving bank joins returned token features to its own local token map and account features. The central server never receives the mapping from HMAC token to raw account identity.

The bank uses the returned features as part of its local scoring pipeline and local fusion model. A central investigator-facing view may show the tokenised graph and aggregate case context, but raw account resolution must remain in the owning bank's authorised environment.

### 9.10 Graph update and retention lifecycle

Graph state must be versioned by token-key version, token period, graph schema, detector configuration, time window, and source edge batch. Apply expiry to flags, edge aggregates, and hints. Retain only the minimum data needed for the configured detection window and approved audit retention. Recompute graph components and detector features when new approved edge sketches arrive; distinguish incremental graph-state refresh from retraining/tuning detector thresholds.

## 10. Global risk fusion and alert formation

### 10.1 Inputs to fusion

The fusion layer combines calibrated signals:

| Signal | Source | Meaning |
|---|---|---|
| `s_local` | Bank's local XGBoost | Local transaction-level laundering probability |
| `s_global` | Federated Global MLP | Cross-institution learned transaction-level laundering probability |
| `s_graph` | Graph feature head | Risk score derived from returned cross-bank graph features |
| Additional graph features | Channel B | Component size, bank count, detector scores, known-ring indicator, and other approved features |

In the baseline, `s_graph` may be produced by a small logistic-regression or XGBoost graph-feature head using the graph detector features. It is not a GNN prediction unless a trainable GNN has been built and evaluated.

### 10.2 Stacking model

The FT-07 fusion head is a **per-bank local stacking model**, initially logistic regression, trained on held-out / out-of-fold predictions and approved cross-bank features. It runs inside each bank because the final transaction-level input includes that bank's local XGBoost score and local transaction context. An XGBoost fusion head can be evaluated as an alternative. The central server does not need to receive raw transaction-level fused scores or resolve token-to-account mappings.

Conceptually:

`fusion_input = [s_local, s_global, s_graph, approved_cross_bank_features]`

`final_score = fusion_model(fusion_input)`

The fusion model must be trained on out-of-fold or temporally held-out base-model predictions. Do not train it using base-model scores produced on the same rows used to fit the base models, because that can lead to optimistic fusion performance.

### 10.3 Alert score and threshold

The fusion output is a calibrated transaction-level risk score. Select thresholds on validation data according to a fixed false-positive-rate target or an alert-capacity budget. The test set is evaluated once after model and threshold selection.

The system's output is an investigation priority, not a final legal conclusion.

### 10.4 Entity / ring severity

A ring-level severity can be calculated from:

- number of consortium banks contributing approved flags;
- mean fused risk of the related transactions; and
- normalised graph-pattern strength.

The initial FT-07 concept is:

`ring_score = banks_flagging * mean_fused_score * pattern_strength`

with a defined normalisation to 0–100. The exact scaling must be fixed using validation data and documented. A one-bank observation may be a low-priority local warning; cross-bank alert release uses the configured k-threshold.

### 10.5 Investigator alert contents

Each alert should include:

- final fused score and operating band;
- local XGBoost score;
- Global MLP score;
- graph-derived score / features;
- top five local XGBoost SHAP reasons;
- token-labelled graph neighbourhood;
- relevant detected pattern type;
- number of participating consortium banks;
- timeline / coarse time buckets; and
- model and feature-schema versions used for the prediction.

SHAP reasons should be clearly identified as XGBoost explanations. Do not label them as explanations of the entire stacked decision.

---

## 11. MLOps architecture and periodic learning lifecycle

### 11.1 Separation of inference and learning lifecycles

FinShield has two distinct operating loops.

**Inference loop — continuously available (instant in-bank + near-real-time cross-bank):**

- accept local transaction activity (e.g., via `bank.<id>.payments` or local replay stream);
- update rolling account counters using **event-time** (`tx_timestamp`, strictly earlier than the scored transaction—never wall-clock arrival time during high-speed dataset replay) in Redis or an in-memory equivalent;
- validate and transform it using the approved local feature pipeline;
- score locally with the currently deployed local XGBoost and Global MLP via the model service;
- publish approved `M3` aggregated edge sketches (broad bucketed coverage so multi-hop graph patterns can connect, not restricted solely to flagged transactions) and `M4` flag reports (for high-risk/flagged tokens) through the bank-side egress firewall;
- request / join currently available cross-bank `M6` features;
- calculate the fusion score; and
- create local or consortium investigation alerts under the release policy.

**Learning loop — scheduled:**

- ingest newly eligible labelled data;
- validate and prepare local training windows;
- train local federated client MLP replicas;
- protect and send updates;
- aggregate the Global MLP;
- evaluate candidate models;
- pass promotion gates;
- register and distribute approved versions; and
- monitor or roll back the deployment.

The inference loop must continue using the last approved model while a new candidate is being trained or evaluated.

### 11.2 Outer refresh cadence

Because the regular HI-Small activity period is short, use a **two-simulated-day outer refresh cadence** for the prototype. This creates up to three outer refresh cycles inside the six-day training period.

The two-day interval means that new data is made eligible for the next scheduled model refresh every 48 simulated hours. It does not mean that each inner FedAvg round waits two days.

The schedule is a simulation design choice. For a real deployment, retraining cadence would depend on label maturity, transaction volume, data drift, model performance, operational cost, and privacy-budget constraints.

### 11.3 Outer cycle versus inner FedAvg rounds

| Layer | Cadence | Responsibility |
|---|---|---|
| Data ingestion / local monitoring | Continuous or daily | Collect and validate new local transactions |
| Outer MLOps refresh | Every two simulated days | Freeze an eligible training snapshot and launch a model-refresh job |
| Inner FedAvg | Up to the configured number of synchronous rounds per job | Repeated client training and global aggregation on the eligible snapshot |
| Candidate evaluation | After configured inner rounds and at promotion gates | Evaluate each bank's local holdout metrics and aggregate approved metrics |
| Global model promotion | Only when gates pass | Register and deploy the new approved model |
| Drift monitoring | Daily / continuous over available stream | Detect changes and raise retraining recommendations |

The initial inner-job settings can retain the FT-07 proposal of up to 20 rounds with two local epochs per round, with early stopping. Re-profile runtime on HI-Small and reduce rounds only as an explicit documented experiment or runtime compromise.

### 11.4 Local training data policy per cycle

Each client should train on:

- newly eligible transactions from the latest two-day block;
- an expanding or rolling historical training window; and
- a local replay buffer containing representative prior normal and laundering-labelled records.

For the prototype's expanding-window replay, the eligible training windows grow as days become available. The replay buffer helps prevent catastrophic forgetting when later data windows have different class and payment-format distributions.

Do not replace the complete training history with only the most recent two days unless that is a separate evaluated experiment. The two-day schedule is a refresh interval, not an instruction to discard historical training records.

### 11.5 Local client training sequence

For each scheduled outer cycle:

1. Verify that the transaction window and label-availability cutoff are valid.
2. Run local schema and quality checks.
3. Generate currency-aware transaction features and sender / receiver rolling histories.
4. Confirm that no future events or labels enter the features.
5. Load the latest approved Global MLP checkpoint and its feature-schema version.
6. Initialise the federated client MLP from the global weights.
7. Train locally on eligible recent and replay data using the configured optimizer, loss, epochs, and privacy mode.
8. Evaluate locally on an available forward validation window.
9. Compute the client update relative to the global starting checkpoint.
10. Apply update clipping, noise, and/or pairwise masks according to P0–P3.
11. Pass the update envelope through the egress allow-list.
12. Submit the permitted update and metadata to the federated server.
13. Retain the local evaluation metrics and training lineage.

The separate local-only MLP baseline is trained and evaluated for comparison but never submitted to the federated server.

### 11.6 Server-side federated job

The server:

1. loads the current approved Global MLP;
2. verifies all participating clients use the same model and feature-schema versions;
3. receives only validated update envelopes;
4. rejects malformed or policy-violating updates;
5. applies vanilla FedAvg or the selected trust-aware strategy;
6. produces candidate global weights;
7. requests bank-side candidate evaluation;
8. records per-bank and aggregate evaluation metrics;
9. updates the privacy accountant and egress audit; and
10. passes the candidate to model-promotion gates.

The server must not access client transaction tables, raw entity IDs, or row-level labels.

### 11.7 Promotion gates

A candidate is not production merely because federated aggregation completed. It must pass gates that are fixed before the final test evaluation.

Recommended gate categories:

| Gate | Required check |
|---|---|
| Data / schema compatibility | Candidate matches the approved input schema, preprocessing version, categorical vocabulary, and model architecture |
| Global utility | PR-AUC and recall meet validation-defined minimums or improvement/tolerance rules |
| Institution-level utility | No participating bank experiences an unacceptable recall or false-positive regression |
| Alert burden | False-positive rate or alert volume remains within the validation-defined operational budget |
| Calibration | Probability calibration remains acceptable for the fusion stage |
| Privacy | Selected epsilon / delta settings remain within configured limits; accountant state is valid |
| Update integrity | Candidate is finite, correctly shaped, and derived from the recorded round and client participation set |
| Reproducibility | Model, data, feature, and configuration hashes are recorded |

Numeric thresholds are project decisions and must be established from training/validation experiments. They must not be invented in the architecture document as if they were measured results.

If positive counts in an institution's validation interval are too small for stable metrics, do not treat a noisy point estimate as a reliable gate. Use minimum-support checks, confidence intervals, longer validation aggregation, or defer promotion.

### 11.8 Model registry and lineage

Use MLflow Model Registry or an equivalent versioned registry. Store for every global candidate and every approved release:

- model name and semantic / sequential version;
- model artifact and checksum;
- parent Global MLP version;
- federated job ID and inner round count;
- participating client IDs and participation status;
- data-release hash and chronological training window;
- feature-schema and preprocessing version;
- source-code commit and experiment configuration;
- per-bank and aggregate PR-AUC, recall, precision, F1, and false-positive rate;
- calibration artifact and threshold;
- privacy mode, noise parameters, and cumulative accountant state;
- aggregation strategy and trust weights if used;
- promotion result and approval timestamp; and
- deployment / rollback history.

Model lineage must make it possible to trace how a candidate was created and which approved version it descended from. Do not store raw client transactions in the central model registry.

### 11.9 Deployment and rollback

If the candidate passes promotion gates:

1. Register the candidate as an approved version.
2. Assign the production alias / active release reference.
3. Distribute the model artifact and matching feature-schema version to clients.
4. Verify that every client loaded the expected checksums.
5. Keep the previous approved release available for rollback.

If the candidate fails promotion gates, retain the current approved version and mark the new candidate rejected or archived. Aggregation does not force a deployment.

If a deployed version later causes unacceptable degradation:

1. stop further promotion from the degraded release;
2. restore the last known-good Global MLP artifact;
3. restore the matching preprocessing, feature-schema, calibration, and threshold artifacts;
4. verify client checksums and scoring behaviour; and
5. record the rollback reason, affected version, and incident metrics.

Rollback must restore a compatible model-and-feature bundle, not only neural-network weights.

### 11.10 Other model refresh schedules

| Component | Proposed prototype policy | Notes |
|---|---|---|
| Local XGBoost | Train initially; refresh weekly in simulation or on a validated drift trigger | Remains local; no FedAvg |
| Local-only MLP baseline | Train for baseline experiments, not necessarily on every production cycle | Does not submit updates |
| Federated client MLP | Retrain during every outer federated job | Initialises from current approved Global MLP |
| Global MLP | Candidate produced after each federated job | Promoted only after evaluation gates |
| NetworkX graph structure | Refresh graph edges / rolling aggregates daily or as new edge sketches arrive | Graph state update is distinct from graph-rule threshold retraining |
| Graph detector parameters | Tune on training/validation only; refresh when a planned graph-model release is justified | Do not tune on test patterns |
| Optional future GNN | Separate, versioned training cycle | Not part of baseline FedAvg MLP |
| Fusion head | Retrain when enough new out-of-fold / temporally held-out base scores are available | Track base-model versions used to construct its training features |

### 11.11 Drift monitoring and event triggers

Monitor locally and centrally using approved aggregate metrics:

- feature-distribution drift;
- payment-format and currency-pair mix changes;
- changes in sender / receiver velocity distributions;
- score-distribution drift;
- recall and precision when labels mature;
- false-positive rate and alert volume;
- graph component and motif statistics; and
- client participation / update rejection rates.

A drift signal may trigger an early evaluation or recommendation to retrain. It must not bypass the promotion gates. A single distribution shift is not proof that a model is worse; compare the signal with label-backed evaluation when available.

---

## 12. Evaluation plan adapted to HI-Small

### 12.1 Primary metrics

Use:

- PR-AUC / average precision as the primary ranking metric;
- recall at a fixed false-positive rate;
- precision at a fixed alert budget (`precision@k`);
- precision, recall, and F1 at a validation-selected threshold;
- false-positive rate;
- calibration metrics where probability fusion is used; and
- per-bank results, not only the aggregate.

Always report the positive prevalence of the evaluated partition beside PR-AUC. Accuracy is not an appropriate headline metric for this highly imbalanced task.

Run multiple fixed seeds and report mean performance with bootstrap confidence intervals where computationally feasible. Save all configurations and random seeds.

### 12.2 Experiment matrix

| ID | Comparison | Question answered |
|---|---|---|
| E1 | Local XGBoost and local-only MLP per bank, with a centralised upper-bound reference if feasible | What can institutions achieve independently, and what is the centralised reference? |
| E2 | Local-only MLP versus FedAvg Global MLP, per bank | Does collaboration improve transaction-level laundering detection across the four clients, with per-client results reported? The current LPT partition has similar positive prevalence across clients, so a scarce-positive-client claim requires a separately controlled training-only intervention. |
| E3 | P0 versus P1 versus P2, across privacy settings | What utility cost accompanies the measured privacy settings? |
| E4 | Vanilla FedAvg versus trust-aware aggregation with a controlled malicious client | Does trust-weighting improve robustness, and does it penalise honest non-IID clients? |
| E5 | Membership-inference attack with and without DP, including a controlled overfit stress test | Does the chosen privacy mechanism reduce measured membership leakage? |
| E6 | Local-only graph visibility versus Channel B cross-bank token graph, using pattern-sidecar attempts | Does cross-institution graph information improve detection of labelled multi-bank structures? |
| E7 | Hold out a selected typology from ordinary model training and expose labelled examples through one client in a controlled later training window | How quickly does collaborative learning transfer a held-out pattern signal to other clients? |
| E8 | Ablations: transaction-only; transaction + local graph; transaction + cross-bank graph; different fusion inputs | Which information source contributes to the measured improvement? |

### 12.3 E6: cross-bank graph evaluation

For every pattern attempt whose sidecar join is valid:

1. reconstruct the directed transaction subgraph using composite entity keys;
2. map source bank IDs to the four consortium clients;
3. mark whether the pattern is single-client or cross-client;
4. run local graph detectors using only each client's permitted view;
5. run Channel B token-graph detectors;
6. compare detection against attempt-level and transaction-level ground truth; and
7. report per-typology precision, recall, detection coverage, and latency where measurable.

Tune detector thresholds on training/validation data. The test pattern attempts are for final evaluation only.

### 12.4 E7: held-out typology / emerging-pattern experiment

The pattern sidecar allows a more controlled held-out-typology experiment than hand-written synthetic injection, but the protocol must isolate which collaboration channel is responsible for detection.

Recommended design:

1. Choose one named pattern type for a held-out experiment before test evaluation.
2. Exclude that typology's labelled transaction examples from the normal MLP supervised training pool for all clients in the initial phase.
3. In a later chronological training window, make labelled examples of that typology available to one designated client only, subject to the experiment's simulated label-availability assumption.
4. Run federated update cycles and measure how the Global MLP's transaction-level recall changes on held-out examples at the other clients.
5. Evaluate the Global MLP without graph features to isolate Channel A.
6. Separately evaluate the graph-engine / fusion contribution through Channel B.
7. Compare with local-only client controls that do not receive the global model update.
8. Keep the final test timestamps and labels outside model tuning and promotion.

A graph detector may recognise a known structure immediately from Channel B even when the MLP has not learned it. Therefore report MLP-only transfer, graph-only detection, and combined-system detection separately. Do not claim that a federated MLP learned a typology if the measured detection came from a rule-based graph detector.

Because `Is Laundering` is a binary label and the typology sidecar covers only a subset of positive rows, define exactly how typology examples are selected and ensure that the pattern labels do not leak into model features.

### 12.5 E3 / E5 privacy experiments

For P1 and P2:

- report epsilon and delta with the mechanism and privacy unit clearly stated;
- report the cumulative privacy budget across outer MLOps cycles;
- report PR-AUC and recall at the same selected operating condition;
- run membership inference on held-out member/non-member examples;
- report attack AUC, including a separate analysis for positive laundering rows where support allows; and
- run a controlled overfit model to demonstrate whether the attack procedure can detect leakage under stress.

An attack AUC near 0.5 indicates that the specified attack has little discriminative power in that evaluation; it does not prove that no possible attack leaks information.

### 12.6 E4 trust-weighting experiment

Introduce a controlled poisoned or malicious client only in the training simulation. Compare:

- vanilla sample-weighted FedAvg;
- trust-aware aggregation; and
- the performance of honest clients, including an honest client with a strongly different non-IID distribution.

Report global PR-AUC, per-client recall, client trust history, update rejection, and false-penalty rate for honest clients. The aim is not to claim a complete Byzantine-robust solution.

### 12.7 E8 ablation experiment

Compare consistent model and fusion settings while removing one information source at a time:

- transaction-level features only;
- transaction-level + local graph features;
- transaction-level + cross-bank graph features;
- transaction-level + local + cross-bank graph features; and
- fusion with and without each base-model score.

Use the same chronological split and fixed thresholds / validation procedure. This identifies whether measured gains originate from tabular transaction features, local history, Channel B graph context, or the score-fusion layer.

---

## 13. Dashboard and investigation interface

The Streamlit dashboard is the user-facing output of FinShield. It should expose model behaviour, privacy evidence, cross-bank relationships, and investigation context without displaying raw identifiers that the central system is not permitted to hold.

### 13.1 Overview

- four consortium client status;
- transaction and entity counts by client;
- laundering prevalence by split and client;
- current Global MLP version;
- latest successful federated job; and
- alert counts and operational status.

### 13.2 Federated training and MLOps

- outer refresh cycle and inner FedAvg round;
- client participation and update status;
- local and global PR-AUC curves;
- per-bank recall and false-positive metrics;
- vanilla versus trust-weighted aggregation;
- candidate, approved, rejected, and rolled-back model versions;
- current registry alias / active version; and
- previous approved model available for rollback.

### 13.3 Privacy

- P0 / P1 / P2 / P3 mode;
- record-level and client-level epsilon shown separately;
- delta and accountant details;
- membership-inference AUC;
- token-linkage attack success;
- raw-field egress rejections;
- message bytes and counts for Channel A and Channel B; and
- privacy-utility curves.

### 13.4 Cross-bank intelligence

- token-labelled graph nodes only;
- detected pattern type;
- connected-component size;
- number of consortium clients involved;
- ring score;
- graph feature release status; and
- pattern-sidecar evaluation summary.

### 13.5 Investigation

- final fused risk score;
- local XGBoost score;
- Global MLP score;
- graph feature score;
- top five local XGBoost SHAP reasons;
- token-labelled neighbourhood graph;
- transaction time sequence using permitted time buckets; and
- the versions of all models and features used for the alert.

### 13.6 Held-out typology demonstration

- chosen held-out typology;
- which client first received labelled examples;
- outer cycle / federated round;
- Global MLP-only recall at other clients;
- graph-only detector results; and
- combined fusion results.

Precompute longer experiments for the live demonstration. Keep only a small, deterministic live federated job in the demo environment.

---

## 14. Software architecture and module responsibilities

### 14.1 Proposed project structure

```text
finshield/
  data/
    download_manifest.py
    profile_hi_small.py
    prepare_aml.py
    parse_patterns.py
    partition.py
    split.py
    entity_index.py

  features/
    schema.py
    currency.py
    transaction_features.py
    windows.py
    local_graph_features.py
    cross_bank_features.py

  bank/
    client.py
    local_models.py
    local_trainer.py
    fed_client_mlp.py
    tokens.py
    explain.py
    local_evaluator.py

  server/
    fedavg.py
    trust.py
    privacy.py
    secagg_sim.py
    graph_engine.py
    graph_release.py
    fusion.py
    auditor.py

  mlops/
    scheduler.py
    pipeline.py
    data_validation.py
    candidate_evaluation.py
    promotion_gates.py
    model_registry.py
    deployment.py
    monitoring.py
    rollback.py

  privacy/
    dp_training.py
    update_clipping.py
    privacy_accounting.py
    membership_inference.py
    token_linkage.py

  experiments/
    e1_baselines.py
    e2_federated_uplift.py
    e3_privacy_utility.py
    e4_trust_robustness.py
    e5_membership_inference.py
    e6_graph_patterns.py
    e7_heldout_typology.py
    e8_ablations.py
    configs/

  dashboard/
    app.py
    pages/
      overview.py
      federated_training.py
      privacy.py
      cross_bank_intelligence.py
      investigation.py
      typology_demo.py

  tests/
    test_no_raw_egress.py
    test_partition_lpt_reproducibility.py
    test_partition_row_conservation.py
    test_source_bank_mapping_coverage.py
    test_account_composite_identity.py
    test_signature_verification.py
    test_replay_protection.py
    test_egress_allowlist.py
    test_token_key_versioning.py
    test_k_threshold_release.py
    test_pattern_parser.py
    test_pattern_join.py
    test_composite_entity_keys.py
    test_no_future_features.py
    test_currency_features.py
    test_secagg_sum.py
    test_feature_schema_compatibility.py
    test_model_promotion.py
    test_model_rollback.py
```

### 14.2 Four essential adaptation areas

The IBM AML switch changes the data and feature semantics; it does not require rewriting all privacy and federated-learning algorithms. The practical adaptation work is grouped into these areas:

1. **Data ingestion and partitioning:** replace PaySim preparation and account-hash partitioning with HI-Small schema validation, composite entity indexing, source-bank-to-consortium mapping, pattern parsing, tail audit, and chronological splitting.
2. **Feature schema and windows:** remove PaySim balance-mismatch / balance-retention features; introduce currency-aware paid/received amounts, payment-format features, timestamp features, and both sender-side and receiver-side rolling behaviour.
3. **Graph intelligence and tokenisation:** use composite `(source_bank_id, account_id)` entity identity, parse the eight typologies, map pattern ground truth, tune the flow-ratio logic, and add scatter-gather detection. Keep NetworkX as the baseline graph engine.
4. **MLOps scheduler and evaluation configuration:** use two-day simulated outer refresh windows, preserve the inner FedAvg schedule, configure forward evaluation windows, and enforce validation-only promotion gates.

Core FedAvg, update clipping, DP accounting, pairwise-mask simulation, egress allow-list, score fusion pattern, registry lifecycle, and Streamlit structure remain reusable in principle. They still require updated configuration, feature dimensions, data manifests, validation tests, and model-version metadata. Do not claim a precise percentage of unchanged code without measuring the actual code diff.

### 14.3 Bank-client interface

The central server should interact with each bank only through narrow methods such as:

| Method | Returns |
|---|---|
| `get_update(global_weights, config)` | Protected model update and approved metadata |
| `report_flags(period)` | Tokenised flag reports only |
| `report_edges(period)` | Approved aggregated token-edge sketches only |
| `apply_server_features(feature_table)` | No raw data returned; joins features locally |
| `validate(global_weights, model_version)` | Privacy-approved evaluation metrics only |
| `get_data_quality_summary(period)` | Approved aggregate quality counts only |

The server must not receive direct references to local pandas / Polars dataframes, raw account maps, or local transaction stores.

---

## 15. Mandatory implementation tests and acceptance criteria

### 15.1 Dataset and parser tests

Partition reconciliation must also confirm the current run snapshot: 5,078,345 total transaction rows, 5,177 positive labels, 518,581 account metadata records, 30,470 normalised source bank IDs, and the per-client figures in Section 3. These are hash-specific assertions for the current project release, not universal HI-Small constants.


- raw transaction headers match the pinned data contract;
- duplicate `Account` header is handled positionally;
- bank and account identifiers remain strings;
- composite entity IDs prevent cross-bank account-string collisions;
- date-tail profile and exclusions reconcile exactly;
- every pattern-sidecar block is parsed or explicitly rejected;
- transaction-to-pattern joins use lossless keys;
- multiple pattern memberships are preserved; and
- pattern-sidecar positives are not mistaken for the complete set of laundering labels.

### 15.2 Feature and chronology tests

- every client produces the same feature names and order;
- feature dtypes and categorical vocabulary match;
- currency normalization does not treat different currencies as a common unit without a conversion source;
- rolling windows use only earlier timestamps;
- same-minute event handling is deterministic and does not invent causal order;
- target and pattern labels are excluded from model inputs;
- train-only scaling and calibration rules are enforced; and
- no test-period event contributes to historical training features.

### 15.3 Federated and privacy tests

- all clients initialise from the same global model version within a round;
- update dimensions and feature-schema versions match;
- malformed updates are rejected;
- clipping bounds are respected;
- privacy accountant composition is cumulative across scheduled cycles;
- P3 pairwise masks cancel in the aggregate;
- P3 mode does not expose individual client updates to trust scoring; and
- no outbound message contains raw account IDs, exact transaction rows, raw names, or forbidden exact amounts.

### 15.4 MLOps tests

- scheduler creates the expected outer refresh jobs;
- each run records data cut-off and label-availability cut-off;
- candidate model metrics are compared against the active model;
- promotion gates reject a candidate with a configured unacceptable bank-level regression;
- a rejected candidate does not replace the active model;
- registry records model, feature, data, and code lineage;
- deployment verifies artifact and schema checksums; and
- rollback restores the prior model and compatible feature / calibration artifacts.

### 15.5 Minimum prototype acceptance

The core prototype is considered end-to-end when:

1. HI-Small is loaded, profiled, and split reproducibly.
2. Four consortium clients own disjoint sender-side transaction records under a documented source-bank mapping.
3. Local XGBoost and local-only MLP baselines train and evaluate per client.
4. A common MLP is trained through multiple synchronous FedAvg rounds.
5. At least one evaluation demonstrates the local-versus-federated comparison without claiming an improvement that the results do not support.
6. Channel B produces HMAC-tokenised edge messages and a cross-client NetworkX graph.
7. At least one labelled pattern-sidecar evaluation is run with verified joins.
8. Privacy mode and egress audit are visible and correctly described.
9. A validated fusion output is shown in Streamlit.
10. The MLOps candidate, promotion, registry, and rollback lifecycle is demonstrable.

---

## 16. Assumptions, limitations, and risks to disclose

1. **Synthetic source data:** HI-Small is generated data. It is not a set of real bank customer records and does not establish real-world financial crime performance.
2. **Simulated institutions:** Four consortium banks are constructed by grouping source bank IDs. They are not four independent real financial institutions.
3. **Synthetic labels:** `Is Laundering` and pattern-sidecar annotations represent the simulator's ground truth, not court-established findings.
4. **Partial typology labels:** The pattern file annotates a subset of laundering transactions. Missing pattern membership does not mean the transaction is legitimate.
5. **Timestamp tail:** The exact file may contain rows beyond the nominal regular window. The tail must be profiled and separately preserved; the percentage of positive labels must be recomputed for the selected file.
6. **Currency semantics:** Paid and received amounts have different associated currencies. Any conversion or cross-currency ratio requires a defined conversion policy.
7. **Consortium key:** The simulation assumes banks can use the consortium HMAC key. Key compromise undermines token linkage protection.
8. **Pseudonymisation is not anonymity:** Cross-bank graph topology and metadata can still leak relationships.
9. **DP limitations:** Epsilon depends on the specified privacy unit, sampling, clipping, noise, and cumulative composition. Record-level transaction DP is not automatically account-level DP.
10. **Four-client trust scoring:** Median/MAD statistics are unstable with only four clients and can penalise honest non-IID banks.
11. **Secure-aggregation conflict:** If the server sees only the secure aggregate, it cannot ordinarily compute per-client deviation scores.
12. **Graph heuristics:** NetworkX pattern detectors are rule-based features, not a learned GNN. Their thresholds and detection rates require validation.
13. **Pattern-to-row reconciliation:** Exact matching can be sensitive to duplicated headers, float precision, and repeated transaction membership. Use raw-source-preserving keys and audit the joins.
14. **MLOps cadence:** Two simulated days is a prototype setting. Real retraining cadence depends on data volume, label maturity, drift, cost, and privacy budget.
15. **Model promotion:** A higher aggregate metric may conceal degradation at one institution. Bank-wise gates are required.
16. **Human investigation:** FinShield prioritises cases for review. It does not issue legal findings, freeze accounts, or autonomously determine criminality.

---

## 17. Implementation priorities

### Level 1 — Core data and collaborative ML

- Pin and profile HI-Small files.
- Build lossless transaction parsing and composite entity IDs.
- Audit and preserve the trailing timestamp tail.
- Build chronological splits and four-client mapping.
- Implement currency-aware shared features and sender / receiver windows.
- Train local XGBoost and local-only MLP baselines.
- Implement the federated client MLP and custom FedAvg.
- Complete E1 and E2.

**Exit condition:** reproducible per-client local-versus-federated evaluation with correct chronology and no raw transaction exchange.

### Level 2 — Privacy and cross-institution graph intelligence

- Implement P1 and/or P2 privacy modes and accounting.
- Implement HMAC composite entity tokens.
- Implement egress allow-list and audit logging.
- Parse and join `Patterns.txt`.
- Implement Channel B aggregated edge sketches and NetworkX detectors.
- Implement cross-bank feature release policy.
- Complete E3, E5, and E6.
- Build the core Streamlit pages.

**Exit condition:** verified token graph and graph-pattern evaluation, with measurable privacy and egress reporting.

### Level 3 — Robustness, MLOps hardening, and advanced evaluation

- Implement trust-aware aggregation and controlled poisoning experiment.
- Implement P3 secure-aggregation simulation if feasible.
- Implement two-day outer MLOps refresh cadence.
- Implement model registry, promotion gates, deployment, and rollback.
- Complete E4, E7, and E8.
- Add explainability and the full investigation dashboard.
- Add the trainable GNN only if time and evidence justify a distinct extension.

**Exit condition:** end-to-end repeatable model lifecycle with auditable promotion decisions, cross-bank intelligence, and reproducible experiments.

---

## 18. Product requirements and acceptance catalogue

This section turns the architecture into testable product requirements. The requirement IDs should be used in implementation tickets, test names, and the final demonstration checklist.

### 19.1 Functional requirements

| ID | Requirement | Acceptance evidence |
|---|---|---|
| FR-DATA-01 | The system shall load the pinned HI-Small transaction, account metadata, and pattern files with recorded hashes. | Dataset manifest includes path/version, hashes, schema, and row counts. |
| FR-DATA-02 | The system shall normalise bank IDs without changing account-number strings. | Automated tests reconcile sender and receiver references and account metadata joins. |
| FR-PART-01 | The system shall use the persisted source-bank-aware LPT mapping to assign source bank IDs to four consortium clients. | Mapping hash and deterministic rerun report match the approved mapping. |
| FR-PART-02 | The system shall assign every complete transaction row to the client owning its `From Bank` source ID. | No duplicate transaction ownership; row and label counts reconcile. |
| FR-PART-03 | The system shall assign account metadata using normalised `Bank ID` and composite account identity. | Every metadata record maps to one client or appears in an explicit unresolved-record report. |
| FR-PART-04 | The system shall preserve destination ownership metadata without copying the complete transaction row to the destination client. | Partition audit proves transaction rows are stored once; Channel B carries only allowed edge sketches. |
| FR-PART-05 | The system shall preserve and report the source-to-destination consortium transaction matrix. | Matrix sums to the source transaction count and matches the mapping version. |
| FR-SPLIT-01 | The system shall create chronological train, validation, test, and separate tail-audit partitions. | Split manifest contains boundaries, row counts, positive counts, and tail-exclusion reasons. |
| FR-FEAT-01 | All clients shall implement the same ordered feature schema and preprocessing version. | Per-client schema hash and tensor shape are identical. |
| FR-FEAT-02 | Rolling sender and receiver features shall exclude current/future events. | No-future-leakage tests pass on chronological fixtures and project data. |
| FR-FEAT-03 | Currency-aware amount features shall not assume common currency units without a versioned FX policy. | Feature audit verifies currency identifiers and conversion-policy metadata. |
| FR-ML-01 | Each client shall train a local XGBoost model that remains local. | Local model artifacts exist per client; no XGBoost tree payload is sent through Channel A. |
| FR-ML-02 | Each client shall train a local-only MLP baseline that does not contribute to FedAvg. | Experiment records identify this baseline separately from federated client replicas. |
| FR-FL-01 | Each federated client MLP shall initialise from the same approved Global MLP version for a given round. | Round manifest verifies model version and artifact hash at all clients. |
| FR-FL-02 | The server shall aggregate only compatible, validated client updates. | Schema, shape, finite-value, round, and signature validation tests pass. |
| FR-FL-03 | The system shall record client participation and effective aggregation weights for each round. | Federated job manifest includes participant set and weighting policy. |
| FR-GRAPH-01 | The system shall produce account-token and optional entity-token graph nodes without exposing raw IDs to the server. | Graph store contains tokenised keys only; raw-ID egress test passes. |
| FR-GRAPH-02 | The system shall retain directed edge semantics and apply currency-aware amount buckets and coarse time buckets. | Edge schema validation and graph reconstruction tests pass. |
| FR-GRAPH-03 | The graph engine shall implement the declared NetworkX pattern detectors and report unsupported typologies as evaluation-only. | Detector unit tests and per-typology evaluation report exist. |
| FR-GRAPH-04 | The system shall gate returned cross-bank hints using distinct-client corroboration and recipient scope. | One-client query is denied; eligible multi-client release is logged and returned only to authorised submitters. |
| FR-FUS-01 | Each bank shall generate its local final risk score from its local XGBoost score, Global MLP score, and approved graph features. | Fusion model and base-model versions are recorded per bank. |
| FR-FUS-02 | Fusion training shall use held-out or out-of-fold base predictions and shall not consume test labels. | Data-lineage tests prove no in-sample or test-label leakage. |
| FR-SEC-01 | Every bank-to-server message shall be authenticated and integrity protected. | Valid signatures accepted; forged or modified messages rejected. |
| FR-SEC-02 | Every accepted message shall pass freshness and replay checks. | Replayed nonce and stale timestamp tests are rejected. |
| FR-SEC-03 | Every outbound message shall comply with the strict message-type field allow-list. | Raw row, unknown field, oversize payload, and forbidden identifier tests are rejected. |
| FR-SEC-04 | The HMAC token secret shall never be present at the central server. | Secret scanning, runtime configuration review, and server filesystem checks pass. |
| FR-SEC-05 | Token namespaces shall be domain separated and versioned. | Account/entity token tests verify namespace separation and period behaviour. |
| FR-SEC-06 | Every hint release shall be subject to `k >= 2`, recipient scope, expiry, and query limits. | Release-policy unit tests and audit logs demonstrate all four controls. |
| FR-PRIV-01 | The system shall expose P0–P3 as distinct modes with accurate guarantee descriptions. | Dashboard labels match configured mechanisms and privacy accountant output. |
| FR-PRIV-02 | Privacy loss shall be composed across repeated training cycles where records are reused. | Cumulative accountant state is persisted and tested across cycles. |
| FR-PRIV-03 | P3 shall not expose individual updates to server-side trust scoring. | P3 execution path uses aggregate-only server view and disables per-client delta scoring. |
| FR-MLOPS-01 | The scheduler shall trigger the configured two-simulated-day outer refresh. | Scheduler log records eligible data cut-off, run ID, and client participation. |
| FR-MLOPS-02 | Each candidate shall pass promotion gates before becoming active. | Rejected candidate does not replace the active model. |
| FR-MLOPS-03 | The registry shall store model, data, feature, code, privacy, and evaluation lineage. | Registry metadata can reproduce the model's parent version and training configuration. |
| FR-MLOPS-04 | Rollback shall restore the last approved model and compatible preprocessing/calibration bundle. | Rollback test restores artifact hashes and successful scoring. |
| FR-UI-01 | The Streamlit dashboard shall expose only data authorised for the current role. | Role-scope tests prevent cross-bank raw identifier resolution. |
| FR-UI-02 | The dashboard shall distinguish transaction classification, graph pattern detection, and final investigation priority. | UI labels and model-output metadata identify each score's source. |

### 19.2 Non-functional requirements

| ID | Requirement | Acceptance / verification |
|---|---|---|
| NFR-SEC-01 | Communication uses authenticated encrypted transport. | TLS configuration and certificate validation are tested. |
| NFR-SEC-02 | Payload signing uses per-bank asymmetric signing identities. | Public-key registry and signature validation tests pass. |
| NFR-SEC-03 | Secrets are not committed to source control or logged. | Secret scan and deployment configuration review pass. |
| NFR-SEC-04 | The egress layer fails closed. | Unknown or malformed payloads are rejected rather than silently modified. |
| NFR-SEC-05 | Security audit events are attributable and tamper-evident to the extent supported by the prototype. | Every security-sensitive action has a unique event record and actor identity. |
| NFR-PRIV-01 | Privacy claims identify the mechanism, unit, and limitations. | Documentation and dashboard labels are checked against actual code paths. |
| NFR-PRIV-02 | Central server code has no dependency on bank dataframe or local identifier-map objects. | Dependency and interface tests confirm narrow client APIs. |
| NFR-DATA-01 | Partitioning is deterministic and reproducible. | Same source hashes and partition configuration recreate the same mapping. |
| NFR-DATA-02 | Transaction and label counts reconcile after partitioning and splitting. | Automated reconciliation report passes. |
| NFR-DATA-03 | Feature computation is causal and time-safe. | Future-event leakage tests pass. |
| NFR-ML-01 | Evaluation is prevalence-aware. | Every PR-AUC result includes positive prevalence and support counts. |
| NFR-ML-02 | Client-level metrics are retained, not hidden by aggregate-only reporting. | Dashboard and experiment artifacts show results per client. |
| NFR-OPS-01 | Every training and deployment action is traceable. | Run IDs, model versions, data hashes, and actor identity are recorded. |
| NFR-OPS-02 | A failed candidate cannot replace a known-good release. | Promotion-gate and rollback integration tests pass. |
| NFR-OPS-03 | Dashboard outputs remain usable if long experiments are precomputed. | Demo mode can load persisted results with explicit run metadata. |

### 19.3 Explicit data-sharing policy

| Data class | Local bank storage | Channel A | Channel B | Central dashboard |
|---|---|---|---|---|
| Raw transaction row | Yes | Never | Never | Never |
| Raw account number / account string | Yes | Never | Never | Never |
| Raw Entity ID / Entity Name | Yes where present | Never | Never | Never |
| Transaction-level `Is Laundering` label | Yes | Never | Never | Never |
| Pattern-sidecar membership | Local evaluation artifacts | Never | Never | Aggregate evaluation only |
| Local engineered feature vector | Yes | Never | Never | Never |
| Local XGBoost tree model | Yes | Never | Never | Model metrics only |
| Global MLP weights | Received locally | M1 server-to-bank | Not applicable | Version/metrics only |
| Protected MLP update | Created locally | M2 bank-to-server | Not applicable | Round status only |
| Account/entity HMAC token | Local token map | Not required | Approved token payloads | Tokenised view only |
| Aggregated edge sketch | Derived locally | Never | M3 bank-to-server | Token graph under access control |
| Risk-band flag | Derived locally | Never | M4 bank-to-server | Aggregated/pseudonymous case context |
| Behaviour sketch | Optional local aggregate | Never | M5 only after approval | Restricted pseudonymous context |
| Cross-bank hint | Received and joined locally | Not applicable | M6 server-to-bank | Coarse release status / permitted graph data |
| Privacy accountant state | Local DP details plus approved aggregate reporting | Approved metadata only | Not applicable | Approved epsilon/delta summaries |
| Security audit metadata | Local and central logs | Security metadata only | Security metadata only | Role-limited audit view |

### 19.4 Release readiness checklist

A release is ready for demonstration only when:

- data source and partition mapping hashes are pinned;
- partition reconciliation and no-duplicate ownership tests pass;
- chronological split and tail-audit counts are recorded;
- all model feature schemas match;
- local baseline and federated client model roles are separated;
- all outbound message types have strict schemas;
- TLS, signature, replay, and egress tests pass;
- HMAC secrets are absent from server runtime and repository;
- the chosen P0–P3 mode is accurately described;
- k-threshold and query-control tests pass;
- graph pattern joins and detector evaluation are auditable;
- model promotion, registry, and rollback tests pass; and
- dashboard role scoping is verified.

## 19. References and source notes

1. **IBM AML-Data repository and dataset description** — synthetic multi-agent virtual-world data, dataset provenance, and the distinction between repository license and data license: [IBM/AML-Data README](https://github.com/IBM/AML-Data#readme).
2. **Altman et al., NeurIPS 2023, *Realistic Synthetic Financial Transactions for Anti-Money Laundering Models*** — dataset and AMLworld generation paper: [NeurIPS paper](https://papers.nips.cc/paper_files/paper/2023/hash/5f38404edff6f3f642d6fa5892479c42-Abstract-Datasets_and_Benchmarks.html) and [PDF](https://proceedings.neurips.cc/paper_files/paper/2023/file/5f38404edff6f3f642d6fa5892479c42-Paper-Datasets_and_Benchmarks.pdf).
3. **Kaggle dataset release** — `ealtman2019/ibm-transactions-for-anti-money-laundering-aml`: [Kaggle dataset](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml).
4. **Pattern typology definitions** — IBM AMLSim typology identifiers include fan-in, fan-out, cycle, bipartite, stack, random, scatter-gather, and gather-scatter: [IBM AMLSim AMLTypology source](https://github.com/IBM/AMLSim/blob/master/src/main/java/amlsim/model/aml/AMLTypology.java). The HI-Small pattern sidecar itself remains the source of attempt-level annotations for this project.
5. **Flower documentation** — relevant only if Flower is selected as the federated orchestration implementation: [Flower documentation](https://flower.ai/docs/).
6. **Opacus documentation** — record-level differential privacy for PyTorch training: [Opacus documentation](https://opacus.ai/).
7. **MLflow Model Registry** — model versioning and lifecycle reference: [MLflow Model Registry](https://mlflow.org/docs/latest/ml/model-registry.html).
8. **Independent HI-Small timestamp-tail audit** — checksum-specific report of the 1,108 rows dated after the nominal 1–10 September activity window and their label distribution: [audit publication](https://academianexusjournal.com/index.php/anj/article/download/79/69). This is not an IBM-issued dataset guarantee; verify against the pinned local CSV.
9. **Independent HI-Small pattern-sidecar audit** — checksum-specific schema, composite-key, and pattern-membership reconciliation: [HI-Small data-card audit](https://github.com/MobsLInep/graph2text-aml/blob/main/docs/data_cards/amlworld_hi_small.md).

**Dataset-profile note:** Published and third-party audits can differ in reported account counts, row-date ranges, and pattern-join totals depending on the exact file revision and entity key. The FinShield run manifest and checksum-specific profile are the authoritative counts for each experiment. Do not hard-code a third-party mirror's counts as universal properties of every HI-Small download.


---

## 20. Three-speed real-time design and N-bank extensibility

This section records the architecture decision for operating FinShield in a **real-time replay or production setting** and for scaling beyond the four homogeneous HI-Small clients to **N institutions with heterogeneous local schemas**.

### 20.1 Three-speed processing model

| Speed | Responsibility | Prototype build (HI-Small) | Production target (N banks) |
|---|---|---|---|
| **Instant** (ms–s, inside each bank) | Maintain event-time 1h/6h/24h account counters and score every payment locally (`s_local` + active `Global MLP`) | Redis (or in-memory equivalent) + Python model service | Redis / low-latency feature store + scaled model-serving |
| **Near real time** (s–min, across banks) | Exchange signed `M3`/`M4` payloads, enforce two-gate firewall, build token graph, return `M6` hints (`k >= 2`) | In-process queue or **Redpanda** (behind `send`/`receive`) + **NetworkX** | **Redpanda / Kafka** with per-bank ACLs + **Spark Structured Streaming** (or Flink if sub-second SLA) + **Neo4j / Neptune / GraphFrames** |
| **Periodic** (2 simulated days in HI-Small replay; daily/periodic in prod) | Rebuild training windows, run inner FedAvg rounds, evaluate candidates, pass gates, promote/rollback | **Polars / DuckDB** + Parquet + custom FedAvg/Flower + MLflow | **Spark** batch jobs + orchestrated quorum FL + MLflow |

**Rule:** all bank-to-server communication flows through one `send` / `receive` interface so swapping an in-process queue for Redpanda/Kafka does not alter ML, privacy, or graph code. **Redis** is recommended even in the prototype because it serves three roles with minimal footprint: event-time rolling counters, nonce/sequence replay cache, and per-bank Channel B query-budget rate limiting.

### 20.2 Event-bus topic contract and security headers

When the Kafka-compatible bus (**Redpanda** recommended for lighter local/cluster ops, or Apache Kafka) is enabled, the logical topic layout is:

| Topic | Producer | Consumer | Content & isolation rule |
|---|---|---|---|
| `bank.<id>.payments` | Bank core system / replay | That bank's local consumers only | Raw live payments; **never leaves the bank boundary** |
| `ingress.updates` | Bank (post Gate 1) | Server Gate 2 validator | Signed, clipped/noised `M2` model updates (`round_id` tagged) |
| `ingress.edges` | Bank (post Gate 1) | Server Gate 2 validator | Signed `M3` aggregated token-edge sketches (broader than flagged txns) |
| `ingress.flags` | Bank (post Gate 1) | Server Gate 2 validator | Signed `M4` token flag reports + risk band + expiry |
| `validated.*` | Server Gate 2 validator | Central FL / Graph engine | Messages passing mTLS, signature, replay, and schema allow-list |
| `quarantine` | Server Gate 2 validator | Security / ops dashboard | **Metadata and rejection reason only** — never forbidden raw payloads |
| `global.model` | Central server | Participating banks | Approved `M1` weights/artifact reference + version + checksum |
| `hints.<id>` | Central server | Single owning bank (ACL-restricted) | `M6` hints for tokens submitted by `<id>` and corroborated by `k >= 2` |
| `audit.log` | All components | Immutable sink / dashboard | Append-only event metadata; sink long-term to append-only Postgres or Object Lock storage |

Every consortium message on `ingress.*`, `validated.*`, `global.model`, and `hints.<id>` must carry the Section 8.6 envelope headers (`protocol_version`, `feature_schema_version`, `model_version`, `key_version`, `token_period_id`, `round_id`/`job_id`, `timestamp`, `nonce`, `sequence_number`, `signature`). Per-bank ACLs must prevent Bank A from reading `hints.<bank_b>` or writing to another bank's identity scope.

### 20.3 Per-bank heterogeneous schema adaptation

When onboarding real or differently formatted banks, raw schemas will vary in column names, ID formatting, currencies, timezones, and extra local attributes. FinShield separates local translation from the shared consortium contract:

1. **Bank-local `BankAdapter` layer (inside each bank):** declarative YAML/JSON column-mapping specs translate raw core-banking records into the canonical local schema before `bank.<id>.payments`, paired with data-quality contract checks (e.g., Pandera / Great Expectations), UTC timestamp normalization, and a pluggable FX/currency normalization provider.
2. **Central Schema Registry (Protobuf / Avro / JSON Schema):** strictly separates:
   - **Shared Core Features** — ordered, typed, versioned contract required by the `Global MLP` and Channel B; and
   - **Bank-Specific Local Features** — retained strictly inside the bank for local XGBoost and local fusion.
3. **Graceful schema evolution:** version headers allow controlled migration and compatibility checks across banks; optional missing shared features must follow explicit contract-defined masks/imputation rules rather than breaking onboarding.

### 20.4 Scaling from 4 clients to N banks

| Dimension | 4-bank prototype | N-bank target architecture |
|---|---|---|
| **Participant lifecycle** | Static Banks A–D list | Dynamic **Participant Registry** (enrollment, mTLS/signing cert issuance, health status, capability tier, instant revocation) |
| **Channel A rounds** | Synchronous, all 4 clients required | **Quorum + timeout rounds** (`>= K` of `N` within timeout `T`), client sampling/cohorts (unlocking true DP subsampling amplification), and capped weighting so mega-banks do not dominate |
| **Robustness & SecAgg** | Pairwise-mask simulation; fragile N=4 median/MAD trust | Pluggable `AggregatorStrategy` interface supporting **dropout-resilient SecAgg+**, FedProx, and statistically meaningful median/trimmed-mean/cosine trust at larger `N` |
| **Tokenisation crypto** | Shared consortium HMAC-SHA-256 key | Pluggable `Tokenizer` interface; production path replaces shared HMAC key with **OPRF / PSI** or an **isolated HSM/TEE-backed tokenisation service** so one compromised bank cannot brute-force the consortium token space |
| **Channel B & graph** | In-process NetworkX, static `k >= 2` | Pluggable `GraphStore` interface (Neo4j / Neptune / GraphFrames), configurable risk-tiered `k`, optional DP noise on aggregate graph counts, and collusion monitoring |
| **Deployment topology** | Local multi-process / Docker Compose | Containerized **FinShield Edge Agent** inside each bank's VPC/on-prem connecting to the central Control Plane via mTLS / PrivateLink |

### 20.5 Honest claims and operational risks for the real-time stack

- **Cross-bank sharing is deliberately not instant:** time buckets, batching, noise, and the `k >= 2` corroboration rule introduce a seconds-to-minutes delay by privacy design. It is suited for AML/investigation prioritisation, not synchronous checkout/card blocking.
- **Event-time correctness:** live Redis/streaming counters must always be keyed on event-time (`tx_timestamp`), strictly excluding current/future timestamps during high-speed dataset replay.
- **Operational complexity:** Redpanda/Kafka and Spark add failure modes; keep the in-process queue and Polars/DuckDB fallback for prototype resilience.
- **No unmeasured latency claims:** specific latency figures (e.g., scoring ms, flag-to-hint delay) may only be reported after direct measurement on the target replay/runtime environment.
- **Shared HMAC key limit:** a single shared HMAC key is acceptable only for the simulated four-bank prototype; production N-bank deployments require non-shared tokenisation (OPRF/PSI/HSM).

### 20.6 Extensibility requirements

| ID | Requirement | Acceptance evidence |
|---|---|---|
| FR-EXT-01 | Outbound messages shall pass a bank-side fail-closed egress firewall before leaving the bank boundary, and a server-side ingress validator before reaching `validated.*`. | Tests confirm forbidden raw fields are blocked prior to transport and `quarantine` stores metadata/reason only. |
| FR-EXT-02 | Live/replay rolling counters (Redis or in-memory) shall update using strictly earlier event-time timestamps. | High-speed replay test matches batch no-future-leakage counts. |
| FR-EXT-03 | All bank-to-server transport shall be isolated behind a `send` / `receive` interface supporting in-process and Redpanda/Kafka backends. | Integration test runs unchanged across both adapters. |
| FR-EXT-04 | Each bank shall map its raw schema to the canonical contract through a declarative `BankAdapter` separating shared core features from local-only features. | Synthetic renamed/extra-column bank fixture passes contract validation and produces identical shared feature tensors. |
| FR-EXT-05 | `AggregatorStrategy`, `GraphStore`, and `Tokenizer` shall be defined as swappable interfaces so N-bank backends (quorum/SecAgg+, graph DB, OPRF/HSM) can replace prototype defaults. | Interface unit tests verify drop-in substitution without modifying core orchestration. |
| NFR-EXT-01 | Per-bank bus ACLs shall restrict each client to its own outbound ingress scope and its own `hints.<id>` topic. | ACL test verifies Bank A cannot read `hints.<bank_b>`. |
| NFR-EXT-02 | Audit records shall persist beyond short broker retention in append-only/immutable storage without raw identifiers. | Audit sink retains events after topic expiry/rotation with PII scan passing. |

---

## Document governance and authoritative artifacts

The following project artifacts are authoritative for a reproducible run:

1. The pinned raw HI-Small transaction, accounts, and pattern files, identified by SHA-256 hashes.
2. The normalisation and canonical-schema implementation.
3. The persisted `source_bank_to_client.csv` mapping and its hash.
4. The partition run summary and cross-consortium transaction matrix.
5. The chronological split manifest and separate timestamp-tail audit.
6. The feature-schema version and currency-scaling policy.
7. The message protocol schemas, egress allow-list, signing-key registry metadata, token-key version, and token-period policy.
8. The privacy-mode configuration and cumulative accountant state.
9. The federated round manifest, model artifact hashes, evaluation results, and model-registry lineage.
10. The graph schema, pattern-parser version, detector configuration, and release-policy version.

The persisted partition mapping supplied with the project takes precedence over a newly regenerated mapping. Any change to bank-ID normalisation, the LPT tie-break rule, source transaction file, account metadata file, or mapping algorithm creates a new partition version and requires recalculation of all partition statistics and downstream model results.

**No illustrative or fabricated transaction scenarios are used in this PRD.** Numerical dataset and partition figures are included only as the measured snapshot supplied with the current project partition report. They must be regenerated from the pinned local files for any reproducibility claim.
