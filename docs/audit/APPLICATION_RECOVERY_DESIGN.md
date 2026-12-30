# Application Recovery Design (Single-Node Windows)

**Date:** 2026-12-29

## Recommendation

For the target **single-node Windows, Python 3.10, 8 GB RAM** deployment:

1. **Do NOT run blocking FAISS reconciliation on FastAPI/Streamlit startup.** Re-embedding large documents can take minutes on CPU and would block readiness probes or make Streamlit appear frozen.
2. **Keep startup visibility instant:** FastAPI `GET /health` already exposes `faiss_sync_health` (`sync_pending`, `generation`, `document_ids`, `attempts`, `last_error`) with zero mutation and millisecond cost.
3. **Explicit administrative reconciliation:** Operators or scheduled maintenance invoke `main.reconcile_pending_faiss_sync()`, which is now:
   - Cross-process lock protected (both marker lock and centralized `search.sync_faiss_index()` write lock),
   - Generation-token protected (zero lost-wakeup races),
   - Idempotent (`UP_TO_DATE` when clean).
4. **Optional next step (not implemented yet):** Surface a non-blocking warning banner in `app.py` when `get_faiss_sync_health()["sync_pending"]` is `True` with a manual "Reconcile FAISS Index" button.

## Why No Background Worker / Queue

Adding Celery, Redis, or Docker violates the project's zero-Docker, 8 GB RAM single-node constraint and adds operational complexity with little benefit over the locked, durable marker design.
