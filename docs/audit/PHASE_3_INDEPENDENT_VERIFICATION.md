# Phase 3 Independent Adversarial Verification

**Date:** 2026-12-29  
**Mode:** Read-only against production PostgreSQL/FAISS; isolated temp-dir verification tests only.  
**Command Run:** `python -m unittest tests.unit.test_phase3_adversarial_verification -v` -> **11 tests in 0.427s — OK** (including one adversarial test explicitly proving a real lost-wakeup race!).

## Area Verdicts

| Area | Verdict | Rationale |
|---|---|---|
| **1. PG–FAISS Recovery (Single-Writer)** | **PASS** | Scenarios 1–6 & 8–10 all verified: marker created, survives restart, merges multiple doc IDs, retries safely, increments `attempts`, handles corrupt/partial `.tmp` files, and `sync_faiss_index()` deduplicates deterministically. |
| **2. PG–FAISS Concurrency & Crash Atomicity** | **FAIL** | **Two confirmed defects:** (1) `P3-01` lost-wakeup race when a new doc commits while `reconcile_pending_faiss_sync()` is running (empirically reproduced by `test_07`); (2) `P3-02` no cross-process lock + fixed `.json.tmp` filename + 3-file sequential `os.replace` swap window in `search.py:588-589`. |
| **3. Startup Recovery (FastAPI & Streamlit)** | **PARTIAL** | Neither `create_fastapi_app()` nor `app.py` runs automatic startup reconciliation. Health is exposed via `GET /health` (`faiss_sync_health`), avoiding slow startup blocks, but operators must trigger `reconcile_pending_faiss_sync()` explicitly. |
| **4. Generalisation (Synthetic + Edge Cases)** | **PARTIAL** | All 5 synthetic domains + unseen JPY/CHF/INR bid table with missing/dash values & prompt injection passed (`11/11` incl. Phase 2). Real-world non-financial PDF/DOCX/XLSX E2E benchmarks with live Gemini remain untested. |
| **5. Extraction Completeness / Conservation** | **PARTIAL** | Chunk-to-PostgreSQL and PostgreSQL-to-FAISS conservation **are** measured (IDs, counts, SHA-256). Source-PDF-to-extracted-JSON conservation (raw row/cell/heading/chart-label counts) is **not** measured. |

## Key Evidence

- Production stores verified untouched: PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `chunks.faiss ntotal=2,592`.
- Windows Defender fail-closed behavior (`MpCmdRun.exe`) preserved unchanged.
