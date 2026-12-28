# FinShield HTTP & SSE API Reference

Base URL: `http://127.0.0.1:8000` | Prefix: `/api` | OpenAPI docs: `/docs`

---

## 1. Authentication & Scoping Header

Pass `X-FinShield-Role` on every `/api/*` request (`?role=` is accepted only on `GET /api/demo/runs/{id}/events` because browser `EventSource` cannot set custom headers):

| Role value | Display name | Bank scope | Notes |
|---|---|---|---|
| `bank_a`..`bank_d` | Bank A–D Investigator | `bank_A`..`bank_D` | Own bank alerts + triage, own submitted tokens + M6 hints, own lane in Live Run |
| `consortium` | Consortium Operator | Central (all aggregate) | Aggregate alert counts only, full token graph, lifecycle/training, audit, triggers Live Run |
| `security` | Security Operator | Central (security/lineage) | Aggregate alert counts only, lifecycle lineage, privacy/audit/quarantine, all Live Run lanes; **403** on Network & Typology lab |
| `evaluator` | Evaluator | Central (read-only) | Aggregate alert counts only, pattern/E6 summaries (no token graph), models/training, privacy/audit read-only, all Live Run lanes |

Missing or unknown role -> `401`. Unauthorized role -> `403`. Another bank's alert ID -> `404` (existence hidden).

---

## 2. Standard Envelopes & Source Precedence

Resolution order per artifact:
1. `artifacts/experiments/<file>` -> `meta.source = "live"` (or `"unavailable"` if empty/corrupt/invalid)
2. `artifacts/mock/<file>` -> `meta.source = "mock"`
3. `backend/api/fixtures/` -> `meta.source = "mock"`

### Success Envelope
```json
{
  "data": {},
  "meta": {
    "source": "mock",
    "generated_at": "2022-09-08T12:00:00Z",
    "run_id": null,
    "model_version": "v0.3.0-smpl",
    "seeds": [42],
    "notes": ["..."]
  }
}
```

### Error Envelope
```json
{
  "error": {
    "code": "FORBIDDEN_ROLE",
    "message": "Active demo role is not permitted to access individual alert details.",
    "hint": "Switch to an authorized demo role to view this resource."
  }
}
```

---

## 3. Endpoints

### `GET /api/health`
Service mode (`dev` | `demo`), ML module readiness (`ml_ready`), and per-artifact status.
- **Allowed roles**: all 7 roles.
- **Sample `data`**:
```json
{
  "status": "ok",
  "mode": "dev",
  "ml_ready": false,
  "artifacts": [{"artifact": "overview", "status": "mock", "reason": "..."}]
}
```

### `GET /api/meta`
Role descriptors, synthetic dataset provenance, schema/protocol versions, and per-page visibility/readiness.
- **Allowed roles**: all 7 roles.

### `GET /api/overview`
Status facts, dataset split summary (`train`/`val`/`test`/`tail_audit`), scoped participants, alert counts, 3-speed pipeline counts, and honesty disclaimers.
- **Allowed roles**: all 7 roles (bank roles receive only their own participant row and bank alert counts; `evaluator` does not receive egress security block counts).
- **Sample `data` snippet**:
```json
{
  "active_global_model_version": "v0.3.0-mock",
  "alert_counts": {"total_open": 1, "by_bank": {"bank_A": 1}, "by_band": {"high": 1}},
  "pipeline_counts": {"instant_scored_events": 1270000, "blocked_before_egress": 2}
}
```

### `GET /api/alerts`
Paginated `AlertSummary` list with server-side RBAC scoping applied before counts and pagination.
- **Query**: `view` (`all|needs_review|cross_bank|escalated`), `band` (`high|medium|low`), `status` (`new|in_review|escalated|false_positive`), `pattern`, `q` (token prefix), `sort` (`fused_score|created_bucket|local_score|ring_score`), `order` (`asc|desc`), `page` (>=1), `page_size` (1..100).
- **Allowed roles**:
  - `bank_a`..`bank_d`: `counts_only: false`, scoped items for that bank only.
  - `consortium`, `security`, `evaluator`: `counts_only: true`, `items: []` (counts only).

### `GET /api/alerts/{id}`
Full `AlertDetail`: `summary`, XGBoost-only `reasons[]`, `hint` (nullable), `neighbourhood` (`nodes`, `edges`), `timeline[]`, `versions`, and `triage_history[]`.
- **Allowed roles**: `bank_a`..`bank_d` (owning bank -> `200`; another bank's alert or unknown ID -> `404`). Central roles -> `403`.

### `PATCH /api/alerts/{id}/triage`
Update alert triage status (`new`, `in_review`, `escalated`, `false_positive`) with optional note (`<= 500` chars; rejects `>= 8` consecutive digits to prevent pasting raw account numbers). Persisted atomically to `artifacts/ui_state/triage.json` + metadata-only event to audit log.
- **Body**: `{ "status": "in_review", "note": "Corroborated token spike across 6h window." }`
- **Allowed roles**: `bank_a`..`bank_d` (owning bank -> `200`; other bank -> `404`). Central roles -> `403`.

### `GET /api/network`
Scoped token graph subgraph (`nodes`, `edges`, `shown_nodes`, `total_nodes`, `shown_edges`, `total_edges`, `release_summary`).
- **Query**: `pattern_id`, `token`, `depth` (1..2), `limit` (1..300).
- **Allowed roles**: `bank_a`..`bank_d` (submitted tokens + released hints only), `consortium` (full token graph). `security` and `evaluator` -> `403`.

### `GET /api/network/patterns`
List of detected patterns (`CYCLE`, `FAN-OUT`, `FAN-IN`, `SCATTER-GATHER`, `BIPARTITE`, `STACK`) with `release_status` (`released|held|expired`).
- **Allowed roles**: `bank_a`..`bank_d` (only patterns containing bank's submitted tokens), `consortium` (full), `evaluator` (`tokens_redacted: true`, empty `tokens[]`). `security` -> `403`.

### `GET /api/network/evaluation`
E6 per-typology comparison of local-only visibility vs Channel B token graph (`RANDOM` marked `evaluation_only: true`, `precision: null`, `recall: null`, `coverage` populated).
- **Allowed roles**: `bank_a`..`bank_d`, `consortium`, `evaluator`. `security` -> `403`.

### `GET /api/models/lifecycle`
Outer refresh cycles, registry versions with `sha256`, `gates[]`, `metrics` (with `prevalence`), separate `privacy` metadata, latest rejected drill, latest rollback, and `drift` (`can_promote: false`).
- **Allowed roles**: all 7 roles (`bank_a`..`bank_d` see only their own bank inside `per_bank` metrics).

### `GET /api/models/training`
Inner FedAvg round PR-AUC curves, per-bank metrics, Vanilla vs Trust-Aware comparison, and trust weights.
- **Allowed roles**: `bank_a`..`bank_d` (own `per_bank` & `trust_scores`), `consortium`, `evaluator`. `security` -> `403`.

### `GET /api/experiments/{id}`
Typed endpoint for experiments `e1`, `e2`, `e3`, `e4`, `e5`, `e7`, `e8` (unknown -> `404`).
- **Allowed roles**:
  - `e3`, `e5`: all 7 roles.
  - `e1`, `e2`, `e4`, `e7`, `e8`: `bank_a`..`bank_d`, `consortium`, `evaluator` (`security` -> `403`).

### `GET /api/privacy`
Active mode (`P0`–`P3`), strictly separated `record_level_dp` (`P2`) and `client_level_dp` (`P1`) budgets, P3 simulation notice, boundary policy (`shared` vs `never_shared`), attack results (MIA, token linkage), and privacy-utility curve.
- **Allowed roles**: all 7 roles.

### `GET /api/privacy/firewall`
Gate 1 & Gate 2 rejection counts by reason code and Channel A/B message & byte counts.
- **Allowed roles**: all 7 roles (bank roles filtered to own bank events before counting).

### `GET /api/audit` and `GET /api/quarantine`
Paginated metadata-only `AuditEvent` entries (`quarantine` filters `outcome == "blocked"`).
- **Query**: `page` (>=1), `page_size` (1..200).
- **Allowed roles**: all 7 roles (bank roles filtered to own bank events before counting/pagination).

### `POST /api/demo/runs`, `GET /api/demo/runs/{id}`, `GET /api/demo/runs/{id}/events`
Starts and streams an isolated live demo run wrapping `backend/orchestrator/demo_trigger.py` (or fixture replay when unavailable).
- `POST /api/demo/runs`: `consortium` only -> `202` (`409` if another run is active; `403` for other roles).
- `GET /api/demo/runs/{id}`: all 7 roles (bank roles receive only their own lane + bank-neutral global stages).
- `GET /api/demo/runs/{id}/events?role=<role>`: SSE stream supporting `Last-Event-ID` resume and 10s `: heartbeat\n\n` keepalives.
