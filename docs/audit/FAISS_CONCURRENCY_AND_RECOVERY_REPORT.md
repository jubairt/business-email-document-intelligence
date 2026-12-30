# FAISS Concurrency and Recovery Report

**Date:** 2026-12-29  
**Test Suite:** `tests/unit/test_phase3_adversarial_verification.py` (`TestPhase3TenRecoveryScenarios`, 10/10 executed in 0.427s)

## 10-Scenario Matrix

| # | Scenario | Result | Evidence |
|---|---|---|---|
| 1 | PG commit succeeds, FAISS sync fails | **PASS** | Pending marker records `document_ids=["doc_1"]`, `attempts=1`, `sync_pending=True`. |
| 2 | Restart with pending marker | **PASS** | Fresh `get_faiss_sync_health()` reads marker from disk accurately. |
| 3 | Reconciliation succeeds | **PASS** | Clears marker and returns `status="SYNCED"`, `sync_pending=False`. |
| 4 | Reconciliation fails repeatedly | **PASS** | `attempts` increments `1 -> 2 -> 3`, marker stays `sync_pending=True`. |
| 5 | Multiple pending document IDs | **PASS** | Merged and deduplicated (`["doc_a", "doc_b", "doc_c"]`). |
| 6 | Reconciliation called twice | **PASS** | Second call returns `status="UP_TO_DATE"`; `sync_faiss_index()` called only once. |
| 7 | Concurrent commit during reconcile | **FAIL (Confirmed Defect `P3-01`)** | `test_07` proved `_clear_faiss_sync_pending()` unconditionally unlinks the marker after syncing an older snapshot, **losing `doc_2`**! |
| 8 | Process dies writing `.json.tmp` | **PASS** | Truncated `.tmp` file does not affect the live `faiss_sync_pending.json`. |
| 9 | Corrupted marker JSON | **PASS** | `get_faiss_sync_health()` fails safe (`sync_pending=True`, `"Unreadable sync marker"`). |
| 10 | Recovering from corrupted marker | **PASS** | `reconcile_pending_faiss_sync()` runs full diff sync and clears corrupt marker. |

## Additional Architectural Findings

- **`P3-02` (HIGH) — No Cross-Process File Lock:** `search.py:88` uses `threading.RLock()` (in-process only). Running Streamlit + FastAPI simultaneously risks racing on the fixed `marker.with_suffix(".json.tmp")` filename and concurrent `sync_faiss_index()` writes.
- **`P3-03` (MEDIUM) — Multi-File Swap Window (`search.py:588-589`):** `chunks.faiss`, `faiss_mapping.json`, and `index_manifest.json` are swapped via 3 sequential `os.replace()` calls. A hard crash between calls leaves a torn live index, though a `backup` directory exists for manual recovery.
- **Duplicate Vectors Verdict:** `sync_faiss_index()` itself computes an exact diff against authoritative PostgreSQL `chunk_id`s and SHA-256 content hashes, so **single-writer** retries **cannot create duplicate vectors**.

## Recommended Fixes (Not Yet Applied)

1. Compare a monotonic generation token/revision before unlinking `faiss_sync_pending.json` (eliminates `P3-01`).
2. Use a unique temp filename (`f".{uuid4().hex}.tmp"`) and a cross-process lock file (`msvcrt.locking` on Windows) around both marker updates and `sync_faiss_index()` (eliminates `P3-02`).
3. Keep startup reconciliation opt-in / non-blocking via `GET /health` + explicit CLI/admin endpoint unless locked safely.
