# Phase 4 Concurrency Remediation Report

**Date:** 2026-12-29  
**Modified Production Files:** `main.py`, `search.py`  
**New Test File:** `tests/unit/test_phase4_concurrency_and_recovery.py`

## Summary of Fixes

1. **P3-01 — Lost-Wakeup Race Fixed (`main.py`):**
   - Added monotonic `generation` counter inside `faiss_sync_pending.json`.
   - `reconcile_pending_faiss_sync()` snapshots `(generation, document_ids)` under the brief leaf marker lock, releases it, runs `search.sync_faiss_index()` under the index write lock, and calls `_clear_faiss_sync_pending(..., expected_generation=expected_gen)`.
   - If a newer commit advances `generation` while sync runs, the marker is **preserved** (`status="PARTIAL_NEWER_PENDING"`, `marker_cleared=False`).
   - Same conditional clear now guards step 7 of `process_email_file()`.

2. **P3-02 — Cross-Process Locking & Unique Temp Files (`main.py`):**
   - Added `cross_process_file_lock()` combining an OS-backed byte-range lock (`msvcrt.locking` on Windows, `fcntl.flock` on POSIX) with a process-local `threading.Lock` and bounded timeout (`TimeoutError`).
   - Separated lock scopes to prevent deadlocks: `.faiss_sync_pending.lock` (brief leaf lock for marker read/modify/write/clear) and `.faiss_index_write.lock` (held during `sync_faiss_index()`).
   - Replaced fixed `.json.tmp` with PID+UUID unique temp filename (`.faiss_sync_pending.json.<pid>.<uuid>.tmp`) + `flush()` + `os.fsync()` + `os.replace()` + cleanup on error.

3. **Incomplete Index Publication Recovery (`search.py`):**
   - Added `recover_index_from_backup_if_incomplete(target_dir, expected_dim)` to detect a torn live index via `verify_index_directory()`, verify `backup/`, stage and validate, restore atomically via `os.replace()`, and invalidate the cache.

## Final Verdicts

| Area | Verdict | Rationale |
|---|---|---|
| Single-process recovery | **PASS** | All restart, retry, corrupt-marker, and idempotency tests passed. |
| Multi-process recovery | **PASS** | Real OS subprocess tests passed (`test_02`: 30/30 IDs, gen=30, zero leftover `.tmp`; `test_03`: clean dual reconcile; `test_04`: OS releases lock on `terminate()`). |
| Lost-wakeup prevention | **PASS** | Deterministically verified via `threading.Event` (`test_01` + `test_11`): stale generation cannot clear newer pending work. |
| Crash consistency | **PARTIAL** | Backup recovery (`test_06`, `test_10`) mitigates torn indexes, but live swap still performs 3 sequential `os.replace()` calls rather than a single generation-pointer switch. |
| Restart recovery | **PARTIAL** | Recovery helpers are rock-solid and idempotent, but automatic invocation on FastAPI/Streamlit startup is not wired yet. |
