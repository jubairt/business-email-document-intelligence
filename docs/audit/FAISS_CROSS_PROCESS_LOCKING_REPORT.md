# FAISS Cross-Process Locking Report

**Date:** 2026-12-29

## Lock Architecture (`main.py`)

| Lock File | Scope | Held During | OS Mechanism |
|---|---|---|---|
| `.faiss_sync_pending.lock` | Leaf lock | Read/modify/write/conditional-clear of `faiss_sync_pending.json` | Windows `msvcrt.locking(LK_NBLCK)` / POSIX `fcntl.flock(LOCK_EX \| LOCK_NB)` + process-local `threading.Lock` |
| `.faiss_index_write.lock` | Index write lock | `search.sync_faiss_index()` | Same OS-backed + process-local lock |

## Deadlock & Crash Safety

- **No lock inversion:** `reconcile_pending_faiss_sync()` acquires and releases `.faiss_sync_pending.lock` *before* acquiring `.faiss_index_write.lock`, then re-acquires `.faiss_sync_pending.lock` *after* releasing `.faiss_index_write.lock`. Concurrent commits never block on slow FAISS embedding/indexing.
- **Bounded wait:** Exceeding `timeout_seconds` raises `TimeoutError` cleanly instead of hanging forever.
- **Crash cleanup:** OS kernel automatically releases `msvcrt`/`fcntl` byte-range locks upon process termination (empirically proven by `test_04` using `proc.terminate()`).
- **Temp-file isolation:** `_atomic_write_marker()` writes `.faiss_sync_pending.json.<pid>.<uuid>.tmp` with `flush()` + `os.fsync()` before `os.replace()`.

## Remaining Caveat

Direct callers of `search.sync_faiss_index()` that bypass `main.py` do not automatically acquire `.faiss_index_write.lock` (only `main.process_email_file()` and `main.reconcile_pending_faiss_sync()` wrap it).
