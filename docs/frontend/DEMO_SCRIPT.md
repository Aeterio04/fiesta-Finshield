# FinShield 5-Minute Demo Script

Target setup: Start the single-port demo bundle with `.\run_demo.ps1` (or `./run_demo.sh`) and open `http://127.0.0.1:8000` at `1280x720` (projector) or `1440x900`. Verify the top bar **Demo role** switcher starts on `Consortium Operator` or switch cleanly at each step below.

---

## 0:00 – 0:45 · Overview: The Problem & Three Speeds
- **Clicks:** Open `/` (`Overview`) as **Consortium Operator** (or **Bank A Investigator**). Point out the top bar `Sample data` badge, active model version, and `How data moves` strip.
- **Say:**
  > "FinShield connects four simulated banks on the synthetic IBM AML HI-Small dataset without ever pooling raw account IDs or transaction amounts. It works at three speeds: **Instant** scoring inside each bank, **Seconds to minutes** cross-bank token sketches and `k >= 2` corroboration hints through a two-gate firewall, and **Periodic** federated model updates every two simulated days. Notice central roles only see aggregate alert counts by bank — raw alerts stay inside each bank."
- **Fallback:** If the browser API is slow or unreachable, click `Retry` on the error banner or verify `GET /api/overview` with `X-FinShield-Role: consortium`.

## 0:45 – 1:45 · Live Run: What Stays In, What Crosses, What Gets Blocked
- **Clicks:**
  1. Open **Live run** (`/live`) as `Consortium Operator`. Optionally toggle **Presentation** (`Esc` exits).
  2. Click **Run live cycle**.
  3. Point to the 5 lanes (`Bank A`, `Bank B`, `Server` middle, `Bank C`, `Bank D`). Click the dashed red `Blocked` block on `Bank A` -> click **View in audit log**, then navigate back to **Live run** and switch **Demo role** to `Bank A Investigator` on `?runId=...` (or point out how foreign lanes lock).
- **Say:**
  > "Watch the real backend orchestrator run in an isolated namespace. Each bank scores locally inside its boundary. Bank A deliberately tries to include a raw account field in an M4 flag — **Gate 1 blocks it before it ever leaves the bank**. Clean M2 updates and M3/M4 token sketches pass Gate 1 and Gate 2, reach the middle Server lane, run two FedAvg rounds, and pass the promotion gates without touching the active production alias. Under a single bank's role, the other three banks' lanes are hatched and locked."
- **Fallback:** If the SSE stream drops mid-run, the UI automatically syncs via `GET /api/demo/runs/{id}` and offers **Check status**. You can also run `python -c "from backend.orchestrator.demo_trigger import run_demo_cycle; print(run_demo_cycle().gate_decision)"` in terminal.

## 1:45 – 2:45 · Bank A Investigation: Scores, Reasons, Cross-Bank Evidence, Triage
- **Clicks:**
  1. Switch **Demo role** to `Bank A Investigator` and open **Alerts** (`/alerts`).
  2. Click `Band -> High` (or top alert `alert-smpl-001`). Press `Space` once on a row to show quick preview, then open `alert-smpl-001`.
  3. Scroll gently through **Fused score vs threshold**, **Component signals**, **Why it was flagged**, **Seen elsewhere**, and **Connected tokens**. Change triage dropdown to `In review` (or `Escalated` with a short non-numeric note).
  4. Switch **Demo role** to `Bank B Investigator` on the same URL to show **Alert not found** (`404`).
- **Say:**
  > "Investigators work inside their own bank queue. Alerts are priority aids, not automated fraud verdicts. We show the fused priority score beside Local XGBoost, Global MLP, and Graph signals without pretending it is a linear sum. The explanation bars explain only the local XGBoost component — never the whole fused score — and `Seen elsewhere` reveals a `Cycle` hint only because two or more distinct banks flagged the pseudonymous token. Switching to Bank B hides the alert completely at the API boundary."
- **Fallback:** If `alert-smpl-001` was already triaged in an earlier rehearsal, switch its status back via the triage dropdown or click **Show table** on Connected tokens if WebGL/canvas is constrained.

## 2:45 – 3:30 · Network as Consortium Operator: What No Single Bank Sees
- **Clicks:**
  1. Switch **Demo role** to `Consortium Operator` and open **Network** (`/network`).
  2. Keep the top `Cycle` pattern (`pat-smpl-01`, Ring score `88.4`) selected; hover/focus a node, toggle **View as table**, and show a `Held` (`FAN-IN`, 1 bank) pattern.
  3. Click the **Local vs consortium** tab (E6 comparison).
- **Say:**
  > "No single bank can see a multi-bank cycle on its own. Here in the central token graph, edges carry only HMAC tokens, currency-aware amount buckets, and 6-hour time buckets. `pat-smpl-01` spans three banks, so it is released; `pat-smpl-05` was seen at only one bank, so the release gate holds it. On `Local vs consortium`, we report ties and losses as plainly as wins across typologies, and `RANDOM` is flagged as evaluation-only."
- **Fallback:** Use **View as table** on the graph toolbar if showing edge lists is clearer on low-resolution projectors.

## 3:30 – 4:05 · Privacy and Firewall: Modes and Honest Limits
- **Clicks:**
  1. Open **Privacy and security** (`/privacy`).
  2. Point at **What leaves your bank** (Shared vs Never shared), toggle between `P2` (`transaction_record`) and `P1` (`participating_client`), and point to the separate Cumulative Budget and Privacy-vs-Usefulness charts and **Limits, in plain words**.
  3. Click **Attacks tested** (E5 MIA AUC + Overfit stress test + Token linkage) and **Firewall and audit** -> click **Gate 1**.
- **Say:**
  > "Every item leaving a bank is allow-listed and inspected twice. Notice we never merge or sum record-level epsilon (`P2`) with client-level epsilon (`P1`) because they protect different units. Under Attacks tested, normal DP training lowers MIA AUC toward `0.51` near random guessing, while our deliberate worst-case overfit stress test reaches `0.74` — and token linkage shows why keeping the HMAC key private matters. Gate 1 and Gate 2 logs store metadata only, never payloads."
- **Fallback:** Use **Security Operator** role to jump directly onto `Firewall and audit` with full-consortium filter controls.

## 4:05 – 4:35 · Models: Gates, Rejection, Rollback
- **Clicks:**
  1. Open **Models** (`/models`) on **Lifecycle**.
  2. Point out the 10-day timeline (`Days 9-10` hatched **Untouched test**), click **Promotion gates**, inspect the **Rejection & rollback** timeline (`Replay rollback drill`), and briefly click **Results** (`E1`, `E2`, `E8`).
- **Say:**
  > "Retraining runs on rolling 2-day windows while keeping days 9–10 completely untouched until final freeze. Global PR-AUC gain cannot hide a single-bank regression — if any bank drops below its limit, the candidate is rejected. Rollback restores the model, feature schema, calibration, and threshold as one atomic bundle verified by SHA-256 across all four banks."
- **Fallback:** If `mlops_lifecycle.json` is not on disk, explain that the page displays the clearly badged sample lifecycle trace and click **Copy as CSV** on Results to show aggregate export provenance.

## 4:35 – 5:00 · Typology Lab & Close
- **Clicks:**
  1. Open **Typology lab** (`/typology`).
  2. Point to `CYCLE` held out of initial training, seeded by `Bank C`, then press **Play** (or **Step back / forward**) across Rounds 1–5 and show the per-bank small multiples.
- **Say:**
  > "Finally, what happens when a brand-new typology appears? `CYCLE` was held out of initial training; once Bank C observes it, Cross-bank Graph + Fusion lifts recall across Banks A, B, and D well above the local-only control (`0.74` vs `0.08` at round 5). Everything is testable end to end, every mock view is clearly labelled, and alerts remain decision support for human investigators. Questions?"
- **Fallback:** If `prefers-reduced-motion` is enabled or animation stalls, step round-by-round cleanly using keyboard Prev/Next buttons.

---

## Likely Judge Questions & Honest Short Answers

1. **Are these metrics from live bank traffic?**
   No. The dataset is synthetic IBM AML HI-Small partitioned across 4 simulated banks, and because `artifacts/experiments/` is not populated in this workspace, pages 1–6 render clearly badged sample data (`Sample data`). Only **Live run** (`/live`) runs the real deterministic multi-bank orchestrator live on CPU.
2. **Are tokens encrypted or anonymous?**
   Neither. They are **pseudonymous** HMAC-SHA-256 digests (`smpl_...` in sample data, `acct|...` / `entity|...` in runtime). Behavioural correlation can still link high-frequency actors, and anyone holding the shared HMAC key can reverse them within a period.
3. **Why is `k >= 2` not called k-anonymity?**
   `k >= 2` means at least two distinct authenticated banks flagged the same token, reducing single-bank probing; it does not prevent collusion between two banks or guarantee k-anonymity.
4. **Why are P1 and P2 epsilon values never added together?**
   P2 protects individual `transaction_record` rows while P1 protects a whole `participating_client` (bank). Merging or comparing epsilons across different privacy units is mathematically invalid.
5. **Does SHAP explain the fused alert score?**
   No. The UI explicitly labels Top-5 SHAP bars as **local XGBoost only**, not the Global MLP or fused score.
6. **Is there real mTLS and production SecAgg?**
   No. In-process transport uses Ed25519 message signing, replay protection, and ACLs without TLS/mTLS (`NFR-SEC-01` is unimplemented). Mode `P3` is a prototype pairwise-mask simulation without dropout recovery.
7. **Is the Demo role dropdown real authentication?**
   No. It is labeled **Demo role** and demonstrates API-enforced RBAC scoping across bank and central roles.
