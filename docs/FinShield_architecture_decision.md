# FinShield: Architecture Decision (Real-Time Design)

## 1. What we are deciding
How FinShield moves and processes data in a **real-time** setting: which tools carry messages, compute live features, score payments, and retrain models.

**Chosen stack:** Redpanda/Kafka + Spark + Redis + a model service.

---

## 2. The idea in one example
Ravi's account at **Bank A** sends money to an account at **Bank B**.

| Step | When | What happens |
|---|---|---|
| 1 | Instant (under a second) | Bank A's own model scores the payment |
| 2 | Seconds | Bank A publishes **M3** bucketed token-edge sketches (broader links) and, if risk is high, **M4** token + risk band — **both after passing the bank-side egress firewall** |
| 3 | Seconds to minutes | Server ingress validator checks signature/replay/schema, builds the token graph, sees the same token flagged at 2+ banks, and sends hints back |
| 4 | Immediately after | Each bank fuses its local, global and graph scores and shows an alert |
| 5 | Periodic | Banks retrain the shared model together (**2 simulated days** in HI-Small replay; daily/periodic in production) |

---

## 3. Three speeds (the key design rule)

| Speed | Work | Tools |
|---|---|---|
| **Instant** (milliseconds to seconds) | Score each payment inside the bank using **event-time** rolling counts | Redis + model service |
| **Near real time** (seconds to minutes) | Validate & share tokens/links, build the cross-bank graph, send hints | Redpanda/Kafka + two-gate firewall + Spark (NetworkX in prototype) |
| **Periodic** (2 sim days in replay / daily in prod) | Rebuild training data, inner FedAvg rounds, gated model release | Spark batch jobs (Polars/DuckDB in prototype) |

Federated learning cannot run per payment, so it is a periodic job. Scoring runs on every payment.

---

## 4. Components and what each one does

| Component | Plain meaning | Job in FinShield |
|---|---|---|
| **Redpanda / Kafka** | A fast post office for messages | Carries live payments inside a bank, and all bank-to-server messages. Gives an append-only record for the audit log |
| **Spark** | A big calculator that splits work over machines | Heavy window features, token-graph analytics, daily retraining |
| **Redis** | A fast memory store | Keeps live **event-time** counts per account (1h, 6h, 24h), plus nonce replay cache and Channel B query-budget rate limits |
| **Model service** | A small Python service holding the current model | Scores each payment (local XGBoost + global MLP) |
| **Two-gate firewall** | Checkpoints inside each bank and at server ingress | **Gate 1 (bank-side):** blocks forbidden raw fields *before* leaving the bank. **Gate 2 (server-side):** checks mTLS, signature, replay nonce, and schema before `validated.*` |
| **Server** | The central coordinator | Averages model updates, joins tokens into a graph, sends hints |
| **Dashboard** | The investigator interface | Alerts, audit feed, privacy view, graph |

---

## 5. Architecture

```text
INSIDE EACH BANK (private)
Raw bank schema -> BankAdapter (YAML map, FX/UTC) -> bank.<id>.payments (Redpanda)
        |
Live consumer updates event-time Redis counts  --->  Model service scores payment (instant)
        |
Tokenise (HMAC): M3 broader bucketed edges + M4 high-risk flags
        |
[GATE 1: Bank-side egress firewall (fail-closed)]  -- blocks raw fields BEFORE leaving bank

CONSORTIUM (shared bus, per-bank ACLs)
ingress.updates / ingress.edges / ingress.flags
        |
[GATE 2: Server ingress validator]  --reject (metadata/reason only)-->  quarantine topic
  (mTLS, signature, Redis nonce replay, version headers, schema allow-list)
        |
validated.* topics
        |
CENTRAL SERVER
  - Quorum FedAvg over model updates (AggregatorStrategy)
  - Token graph (GraphStore: NetworkX in prototype, Spark/Graph DB in prod)
        |
global.model, hints.<bank> (ACL-scoped)  ->  back to each bank
        |
Bank fuses local + global + graph score -> alert to dashboard

PERIODIC BATCH (2 sim days in HI-Small replay / daily in prod; Spark)
Rebuild training data -> inner FedAvg rounds -> candidate model -> gates -> release or rollback
```

### Topics (message mailboxes)

| Topic | From | To | Content |
|---|---|---|---|
| `bank.<id>.payments` | Bank adapter | Bank consumers | Live payments in canonical local schema (stays inside the bank) |
| `ingress.updates` | Banks (post Gate 1) | Gate 2 validator | Signed, clipped/noised `M2` model updates (`round_id` tagged) |
| `ingress.edges` | Banks (post Gate 1) | Gate 2 validator | Signed `M3` token-to-token links (bucketed amount, coarse time; broader than flagged txns) |
| `ingress.flags` | Banks (post Gate 1) | Gate 2 validator | Signed `M4` token + risk band + expiry |
| `validated.*` | Gate 2 validator | Server | Messages that passed mTLS, signature, replay, and schema checks |
| `quarantine` | Gate 2 validator | Dashboard | **Rejection reason + metadata only** (never raw payloads) |
| `global.model` | Server | Banks | Approved `M1` weights/artifact ref + version + checksum |
| `hints.<id>` | Server | One bank (ACL-restricted) | `M6` hints (only tokens submitted by `<id>` & flagged by 2+ banks) |
| `audit.log` | All | Immutable sink + Dashboard | Append-only event metadata (sink to Postgres/Object Lock long-term) |

Every consortium message carries the PRD envelope headers: `protocol_version`, `feature_schema_version`, `model_version`, `key_version`, `token_period_id`, `round_id`/`job_id`, `timestamp`, `nonce`, `sequence_number`, and `signature`.

---

## 6. Why this stack

1. **Real time stays simple.** Redis updates counts per event, so features are ready the moment a payment arrives.
2. **Kafka-compatible bus.** Gives access rules per bank, replay, and an audit trail. Redpanda is lighter to run.
3. **Spark in the right place.** Large batch work and graph analytics, not per-payment scoring.
4. **Matches the three speeds** in section 3.
5. **Privacy story stays intact.** The firewall and audit sit on the one path every message uses.

---

## 7. Options we compared

| Option | Verdict |
|---|---|
| **Kafka + Spark + Redis + model service (chosen)** | One engine to learn, covers batch and near-real-time |
| Kafka + Flink | True event-by-event processing, but a second engine to learn. Needed only for sub-second stream processing or very large volume |
| Kafka + Spark Streaming only | Works in small batches (seconds); fine for cross-bank sharing, but weaker for per-payment features, hence Redis |
| Cloud-managed (Pub/Sub, Kinesis) | Less setup, but cost and lock-in |
| Direct API calls | Simplest, but no replay, no audit trail, weak under load |
| Private set intersection, secure enclave, peer-to-peer | Alternative privacy designs; future scope |

**Spark vs Flink, in one line:** Spark covers batch retraining and near-real-time jobs; Flink adds value only if sub-second stream processing becomes a hard requirement. Per-payment scoring uses Redis, so we do not need a second engine.

---

## 8. What we build vs what we show

| Layer | Prototype (build) | Production path (show on slide) |
|---|---|---|
| Message bus | In-process queue first, then Redpanda if time allows | Kafka cluster with per-bank access control |
| Live features & security cache | **Redis** (recommended) or in-memory equivalent | Redis / feature store + replay/rate-limit cache |
| Bank schema mapping | Canonical HI-Small loader behind `BankAdapter` | Per-bank YAML adapter + central Schema Registry (shared vs. local-only features) |
| Scoring | Python model service | Scaled model-serving service |
| Heavy jobs | pandas / Polars / DuckDB | Spark batch and streaming |
| Graph | NetworkX (behind `GraphStore`) | Spark GraphFrames or Neo4j / Neptune |
| Aggregation & crypto | Custom FedAvg + HMAC (behind `AggregatorStrategy` / `Tokenizer`) | Quorum/timeout FL, dropout-resilient SecAgg+, OPRF/PSI or HSM tokeniser |
| Demo | **Replay**: stream dataset by **event-time** into the bus | Live bank feeds via FinShield Edge Agents |

**Rule:** all bank-to-server messages go through one `send` / `receive` interface, and future N-bank upgrades sit behind `BankAdapter`, `AggregatorStrategy`, `GraphStore`, and `Tokenizer` interfaces so swapping backends does not alter core ML/privacy code. Build Levels 1 and 2 on the simple version first.

---

## 9. What we can honestly claim

| Claim | Honest? |
|---|---|
| Each payment is scored in-bank in near real time (once measured) | Yes |
| Cross-bank intelligence arrives in seconds to minutes | Yes. The delay is deliberate: time buckets, 2+ bank rule, batching and noise |
| Daily federated retraining | Yes |
| Production-oriented design, validated by a replay prototype | Yes |
| Production-ready for real banks | **No** |
| Specific latency numbers (e.g. "5 ms") | Only after we measure them |

---

## 10. Limits and risks

- Cross-bank sharing is **not instant**, by privacy design. It would not suit blocking a card payment at checkout.
- Federated learning at scale across real banks is so far mostly piloted, not widely proven in production.
- Data is synthetic and banks are simulated; real-world accuracy is not established.
- Redis holds data in memory, so state must be rebuildable by replaying the topic, and counters must use **event-time** (`tx_timestamp`), never wall-clock arrival time.
- A single **shared HMAC key** is acceptable only for the simulated 4-bank prototype; scaling to N real banks requires non-shared tokenisation (OPRF/PSI or an isolated HSM/TEE service) so one compromised bank cannot probe everyone's tokens.
- Channel A requires a **round coordinator / quorum state machine** (`>= K` of `N` within timeout `T`) as banks scale beyond 4; pub/sub alone does not manage synchronous rounds.
- Kafka topics expire/compact, so `audit.log` must sink to immutable storage (append-only Postgres / Object Lock) for long-term compliance.
- Kafka/Spark add setup and failure points. Keep the in-process fallback so the demo can't break.
- Cross-bank sharing needs legal and compliance sign-off in real deployments.
- Latency and throughput comparisons here are general behaviour, not measured on our data.

---

## 11. Decisions to confirm as a team

1. Message bus: **Redpanda** (lighter) or Apache Kafka?
2. Spark in the prototype: skip, or use for one job (window features, local mode)?
3. Redis in the prototype: use it, or simulate counts in memory?
4. Graph in the prototype: NetworkX (recommended) or Spark GraphFrames?
5. Replay demo speed and what we measure (scoring time, flag-to-hint delay, firewall rejections)?

## 12. Pitch lines

> "Instant inside each bank, near real time across banks, periodic for learning."

> "Redpanda carries validated messages behind a two-gate firewall, Redis handles event-time counters and replay protection, a model service scores each payment, and Spark runs the heavy and periodic jobs at scale."
