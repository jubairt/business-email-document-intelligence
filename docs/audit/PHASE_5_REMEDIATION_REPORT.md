# Phase 5 Remediation Report

**Date:** 2026-12-29  
**Modified Files:** `search.py`, `main.py`  
**New Files:** `conservation_checker.py`, `tests/unit/test_phase5_integrity_and_conservation.py`

## Completed Work

1. **Priority 1 — Centralised FAISS Write Protection (`search.py`, `main.py`):**
   - Moved `cross_process_file_lock()` into `search.py` with thread-local reentrancy tracking (no nested-lock deadlocks on same thread; strict serialization across threads and OS processes).
   - Wrapped `search.sync_faiss_index()` directly with `.faiss_index_write.lock`, protecting ALL callers (`main.py`, `search.py` internal wrappers, `search.py __main__` CLI, and any direct caller).
   - Updated `main.py` to alias `cross_process_file_lock = search.cross_process_file_lock` (zero duplicate lock code, backward-compatible).
   - Updated `search.recover_index_from_backup_if_incomplete()` to support `PREVIOUS_BACKUP_DIRNAME` (`_previous_valid`) as well as `backup/`.

2. **Priority 2 — Source-to-Extraction Conservation (`conservation_checker.py`):**
   - Implemented lightweight, domain-agnostic checks for Digital PDF numeric-token recall (exact vs normalized vs unexplained mismatch + char ratio), scanned PDF (`NOT_APPLICABLE`), CSV, XLSX, and DOCX non-empty row/cell counts.
   - Supports both `canonical_page_v1` (`content.local_tables`) and raw page JSON (`tables_data`).
   - Verified on synthetic fixtures; never silently claims 100% conservation.

3. **Priority 3 — Lazy Import Speedup (`search.py`):**
   - Moved `from sentence_transformers import SentenceTransformer` from top-level module scope into `_get_model()`.
   - Measured cold-import speedup: `search` `39.388s -> 12.708s` (**-68%**), `answer` `31.410s -> 9.642s` (**-69%**), `main` `14.744s -> 13.578s`.

4. **Priority 4 — Application Recovery Design:**
   - Documented optimal single-node Windows recovery strategy in `APPLICATION_RECOVERY_DESIGN.md` (keep startup instant; expose health via `GET /health`; explicit reconciliation via `reconcile_pending_faiss_sync()`).

## Verification Results

- `tests.unit.test_phase5_integrity_and_conservation`: **8/8 OK (18.774s)**
- `tests/regression`: **26/26 OK (2.266s)** (total runtime halved from 36s to 18s!)
- Production stores unchanged: PostgreSQL `docs=4`, `chunks=1,459`, `table_rows=1,210`; FAISS `ntotal=2,592`.
