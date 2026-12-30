# FAISS Write Protection Audit

**Date:** 2026-12-29

## All `sync_faiss_index()` Call Sites

| Call Site | Protected Before Phase 5? | Protected Now? |
|---|---|---|
| `main.py:1520` (`process_email_file()`) | Wrapper lock in `main.py` | **YES** (inside `search.sync_faiss_index()`) |
| `main.py:1855` (`reconcile_pending_faiss_sync()`) | Wrapper lock in `main.py` | **YES** (inside `search.sync_faiss_index()`) |
| `search.py:923` (wrapper) | **NO** | **YES** |
| `search.py:3709` (`__main__` CLI) | **NO** | **YES** |
| Any external/direct caller | **NO** | **YES** |

## Lock Properties Verified

- **Cross-process safe:** Windows `msvcrt.locking(LK_NBLCK)` / POSIX `fcntl.flock(LOCK_EX | LOCK_NB)`.
- **Reentrant same-thread:** Thread-local depth counter prevents nested-lock deadlocks.
- **Bounded wait:** Raises `TimeoutError` after `lock_timeout_seconds`.
- **Direct multi-process test:** `test_direct_sync_faiss_index_blocked_by_other_process_holding_lock` **PASS** (separate OS process blocked and returned `TIMEOUT_BLOCKED` while holder held `.faiss_index_write.lock`).
- **Backup folder alignment:** `recover_index_from_backup_if_incomplete()` checks `PREVIOUS_BACKUP_DIRNAME` (`_previous_valid`) first, matching `search.py`'s actual backup directory.
