# Failure Recovery Test Report

**Date:** 2026-12-29

## 1. PostgreSQL–FAISS Partial-Failure & Restart Recovery

Tested via `TestPhase2Reconciliation.test_pending_sync_marker_lifecycle_and_restart_recovery` using an isolated temporary directory (`tempfile.TemporaryDirectory`):

| Step | Scenario Simulated | Observed Behaviour | Result |
|---|---|---|---|
| 1 | Clean initial state | `get_faiss_sync_health()` returns `sync_pending=False`, `attempts=0` | **PASS** |
| 2 | PostgreSQL commit succeeds; FAISS sync fails (`RuntimeError("disk full")`) | Atomic marker `faiss_sync_pending.json` written with `document_ids=["doc_a", "doc_b"]`, `attempts=1`, `last_error="disk full"`, `sync_pending=True` | **PASS** |
| 3 | Application restart + retry succeeds | `reconcile_pending_faiss_sync()` invokes `sync_faiss_index()` once, clears marker, returns `status="SYNCED"`, `sync_pending=False` | **PASS** |
| 4 | Subsequent idempotent call | Returns `status="UP_TO_DATE"` without calling `sync_faiss_index()` again (prevents redundant work / duplicate vectors) | **PASS** |

## 2. Malformed Input & Resource-Limit Resilience

| Scenario | Test | Result |
|---|---|---|
| Oversized `.eml` payload (`limit + 1` bytes) | `test_upload_limits_and_streamlit_config` | **PASS** (rejected cleanly with `status="FAILED"`) |
| Streamlit upload cap configured | `.streamlit/config.toml` (`maxUploadSize = 100`) | **PASS** |
| Malformed dates (`"not-a-date-at-all"`, `"99/99/9999"`) | `test_narrowed_error_handlers_do_not_crash_on_malformed_inputs` | **PASS** (returns `None` cleanly) |
| Connection string secret redaction | `config.sanitize_connection_error()` | **PASS** (password redacted) |

## 3. Remaining Untested Recovery Scenarios

- Real disk-full OS error during `chunks.faiss` atomic write replacement.
- Concurrent multi-process writes to `faiss_sync_pending.json` (single-writer lock not yet added).
- Automatic background reconciliation on FastAPI/Streamlit startup (currently exposed explicitly via `reconcile_pending_faiss_sync()` and monitored via `GET /health`).
