# Phase 2 Remediation Report

**Date:** 2026-12-29  
**Production Baseline (Read-Only Verified):** PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `chunks.faiss ntotal=2,592`.

## 1. Completed Remediations by Priority

### Priority 1 — PostgreSQL–FAISS Consistency (`main.py`)
- Added durable atomic pending-sync marker (`faiss_sync_pending.json`) written right after PostgreSQL commits and before `search.sync_faiss_index()`.
- Added `get_faiss_sync_health()` and exposed `faiss_sync_health` in FastAPI `GET /health`.
- Added idempotent `reconcile_pending_faiss_sync()` that retries `search.sync_faiss_index()` (which deduplicates via `IndexIDMap2` + `faiss_mapping.json`), increments `attempts` and records sanitized errors on failure, and clears the marker only on verified success.
- Caught and fixed missing `import json` in `main.py` via the new unit test!

### Priority 2 — Remaining Document-Specific Production Assumptions
- **`region_assessor.py`:** Removed hardcoded `"003-"`, `"200"`, and `"2010- Liabilities"` literals; replaced with generic dangling-hyphen (`^\d{2,4}-$`) and low-confidence truncated numeric-plus-label collision (`^\d{4}-\s+[A-Za-z]{4,}`) detection.
- **`answer.py`:** Removed `"departmental group"` from consolidated-statement scope comparison; retained generic `\b(?:consolidated|combined)\b` and `multi_entity_table`.
- **`document_processor.py`:** Removed hardcoded Stage 9 consolidation page lists (`[98..237]`) from `if __name__ == "__main__":`; replaced with `--consolidation-config <path.json>`.

### Priority 3 — Error-Handling Remediation
- **`config.py:104`:** Narrowed `except Exception: pass` in `sanitize_connection_error()` to `except ValueError: pass`.
- **`search.py:1295,1364,1378`:** Narrowed 3 silent `except Exception: pass` date-parsing fallbacks to `(ValueError, TypeError, OverflowError[, IndexError])`.
- **`document_processor.py`:** Added module-level `logging` + `logger`; narrowed Windows telemetry fallback (`218`) to `(AttributeError, OSError, ValueError)` with debug logging; replaced silent diagram-enrichment swallow (`834`) with `logger.warning(...)`; narrowed `wb.close()` cleanup (`4178,4239`) to `(OSError, ValueError, RuntimeError)` with debug logging.
- *Remaining:* ~80+ other broad `except Exception:` blocks remain across the monolithic modules where top-level resilience/reporting is intended.

### Priority 4 — Upload Resource Protection
- Created `.streamlit/config.toml` setting `maxUploadSize = 100` (100 MB) so Streamlit rejects oversized `.eml` uploads before reading into memory.
- Added defensive size check in `app.py` before calling `uploaded_eml.getvalue()` / `Process Email`.
- Paired with `main.DEFAULT_MAX_EML_BYTES = 100 MB` and `email_processor.py` OOXML ZIP-bomb guards from Phase 1.

### Priority 5 — General-Purpose 5-Domain Synthetic E2E Tests
- Added `tests/unit/test_phase2_reconciliation_and_generalisation.py` verifying 5 distinct non-HMT domains through `email_processor.process_eml()` → `document_processor.extract_document_units()` → `chunker.chunk_single_page()` → `answer.prepare_evidence_bundle()`.

## 2. Verification Results

- `py_compile` on all 8 modified/added files: **PASS**
- `python -m unittest tests.unit.test_phase2_reconciliation_and_generalisation -v`: **7/7 OK (0.233s)**
- `python -m unittest discover -s tests/regression -p "test_*.py"`: **26/26 OK (2.628s)**
- Production data read-only check: **Unchanged (`docs=4`, `chunks=1,459`, `table_rows=1,210`, `faiss=2,592`)**

## 3. What Remains Unverified / Open

- Real-world (non-synthetic) E2E ingestion + live Gemini QA across HR, Legal, Procurement, Education, and Operations documents.
- PostgreSQL connection pooling, `'simple'` FTS index for SKUs/codes, FastAPI authentication/rate limiting, and modular splitting of monolithic files.
- Windows Defender (`MpCmdRun.exe`) remains Windows-only and fail-closed by design.
