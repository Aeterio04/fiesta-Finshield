# HI-Small Day 1 Data Preparation & Partition Audit Run

- **Date:** 2026-12-25
- **Role / Branch:** `ML-1` / `ml`
- **Purpose:** Verify pinned IBM AML-Data `HI-Small` raw files, profile schema and timestamp tail, execute target-independent LPT 4-bank partitioning (10 PRD §3.10 invariants), strictly parse/reconcile `HI-Small_Patterns.txt`, and generate chronological half-open 6/2/2 splits under `artifacts/data/`.
- **Result:** **PASS** — End-to-end run completed in **21.847 s** (`exit 0`). All 10 partition invariants passed, 3,209 / 3,209 pattern entries matched (0 unmatched), zero unknown vocab tokens vs `configs/feature_schema_v1.yaml`, and all row/positive totals reconciled exactly.

## 1. Pinned Raw Inputs (`configs/dataset_pin.yaml`)

| File | SHA-256 | Size / Count |
|---|---|---|
| `data/raw/hi_small/HI-Small_Trans.csv` | `b19d39f515523373f991b689c07e11e7b0b95c17a2c27a87d91584ae16c5b040` | 5,078,345 rows, 5,177 `Is Laundering=1` (0.10194%) |
| `data/raw/hi_small/HI-Small_accounts.csv` | `786808526e33cfc441212dd6fccda7edfc24172149bed59c6ef59b186836b014` | 518,581 rows, 166,207 distinct `Entity ID`s |
| `data/raw/hi_small/HI-Small_Patterns.txt` | `2c546b5ce6009e73851f0139af053cf845f08bf92f3bc82fe1eb937dec2ef39b` | 370 attempts, 3,209 entries |

## 2. Dataset Quality & Vocabulary Check

- Nulls across all columns: `0`
- Invalid timestamps / labels / negative amounts: `0`
- Full duplicate transaction rows: `9`
- Raw `From Bank` distinct strings: `30,528` → normalized: `30,470` (leading zeroes stripped; single `0` preserved; account strings untouched)
- Raw `To Bank` distinct strings: `15,850` → normalized: `15,811`
- Distinct union transaction composite entities: `515,088` (**0 unresolved** in `HI-Small_accounts.csv`; `3,493` metadata-only accounts)
- Self-transfer rows (composite key): `591,212`
- Unknown currencies vs `configs/feature_schema_v1.yaml`: `[]`
- Unknown payment formats vs `configs/feature_schema_v1.yaml`: `[]`
- Timestamp range: `2022-09-01T00:00:00+00:00` to `2022-09-18T16:18:00+00:00`
- Tail audit (`>= 2022-09-11T00:00:00Z`, preserved in `artifacts/data/tail_audit.parquet`): `1,108` rows, `655` positives (`59.12%`)

## 3. LPT 4-Bank Partition Results

- **Persisted mapping:** `artifacts/data/source_bank_to_client.csv` (SHA-256: `d4b97097e480a8e42ae8eff99888e40bb7f50edd13463ee579c64786135910b6`)
- **Algorithm:** `lpt_originated_tx_count_lex_tiebreak_v1` (target-independent; tie-break by ascending `normalized_bank_id`, then ascending client index)
- **Invariants (`PRD §3.10`):** `10 / 10 PASSED`

| Client | Assigned Bank IDs | Owned Tx Rows | `Is Laundering=1` | Prevalence | Account Metadata Rows |
|---|---:|---:|---:|---:|---:|
| `bank_A` | 7,605 | 1,269,587 | 1,505 | 0.1185% | 113,614 |
| `bank_B` | 7,621 | 1,269,586 | 1,206 | 0.0950% | 134,895 |
| `bank_C` | 7,622 | 1,269,586 | 1,204 | 0.0948% | 134,068 |
| `bank_D` | 7,622 | 1,269,586 | 1,262 | 0.0994% | 136,004 |
| **Total** | **30,470** | **5,078,345** | **5,177** | **0.1019%** | **518,581** |

- Cross-consortium transactions: `3,315,201` (`65.28%`) | laundering: `3,749` (`72.42%`)
- Cross-consortium synthetic `Entity ID`s: `58,473` (of `166,207`; `63,518` multi-account, `63,362` multi-source-bank)
- **Note on PRD snapshot delta:** Because no prior `source_bank_to_client.csv` existed in the repo, the deterministic lexicographical tie-break produces the exact same bank-ID and row counts per client as PRD §3.4 while differing slightly on tied small-bank placements (e.g., cross-consortium txns `65.28%` vs `65.24%`, cross-consortium pattern attempts `321/370 = 86.76%` vs `343/370 = 92.7%`). This persisted `source_bank_to_client.csv` is now authoritative for downstream experiments.

## 4. Pattern-Sidecar Reconciliation (`HI-Small_Patterns.txt`)

- Total attempts: `370` (`BIPARTITE`: 49, `CYCLE`: 54, `FAN-IN`: 40, `FAN-OUT`: 48, `GATHER-SCATTER`: 51, `RANDOM`: 41, `SCATTER-GATHER`: 44, `STACK`: 43)
- Total entries: `3,209` | matched: `3,209` | unmatched: **`0`** (`100.0%` lossless join coverage)
- Duplicate source-row key matches: `0` | multi-membership transactions: `0`
- Positive `Is Laundering=1` reconciliation: `3,209` with pattern membership + `1,968` without pattern membership = `5,177`
- Cross-consortium attempts: `321 / 370` (`86.76%`) | attempts touching tail window: `109`

## 5. Chronological 6/2/2 Split Summary (`half_open_utc_[start,end)`)

| Split | Period (UTC) | Total Rows | Positives | Prevalence | `bank_A` (pos) | `bank_B` (pos) | `bank_C` (pos) | `bank_D` (pos) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `train` | 2022-09-01 to 06 | 3,248,921 | 2,530 | 0.0779% | 804,470 (782) | 814,864 (555) | 814,619 (583) | 814,968 (610) |
| `val` | 2022-09-07 to 08 | 965,524 | 1,036 | 0.1073% | 245,725 (333) | 239,919 (223) | 240,195 (249) | 239,685 (231) |
| `test` | 2022-09-09 to 10 | 862,792 | 956 | 0.1108% | 219,173 (261) | 214,508 (249) | 214,506 (217) | 214,605 (229) |
| `tail_audit` | >= 2022-09-11 | 1,108 | 655 | 59.12% | — | — | — | — |

- Reconciliation: `main (5,077,237) + tail (1,108) == 5,078,345`; `4,522 + 655 == 5,177`
- Pairwise disjoint `raw_row_id` sets across all 12 split Parquets + `tail_audit.parquet`: `true`
- Promotion gate `min_val_positives_per_bank >= 20`: `bank_A=333, bank_B=223, bank_C=249, bank_D=231` (`ALL PASS`)

## 6. Stage Timings

- Step 1 (SHA-256 verification): `0.867 s`
- Step 2 (strict load + composite keys): `2.756 s`
- Step 3 (profile + tail audit): `6.056 s`
- Step 4 (LPT partition + 10 invariants + entity index): `6.663 s`
- Step 5 (strict pattern parser + lossless join): `2.022 s`
- Step 6 (chronological split + 12 Parquets): `3.483 s`
- **Total:** **`21.847 s`**
