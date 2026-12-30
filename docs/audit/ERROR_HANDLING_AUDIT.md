# Error Handling & Failure Recovery Audit

**Audit Date:** 2026-12-29

## 1. Quantitative Exception Scan (18 Production Modules)

- **Broad `except Exception:` / `BaseException` / bare `except:` blocks:** `90`
- **Silent `pass`/`continue` or bare `except:` blocks:** `21`

| File | Line | Pattern | Assessment |
|---|---|---|---|
| `config.py` | 104 | `except Exception: pass` | Fallback inside URL password redaction (safe, could narrow to `ValueError`) |
| `security.py` | 51 | `except Exception: pass` | Falls back to parent folder version string (acceptable) |
| `document_processor.py` | 218, 834, 4178, 4239 | `except Exception: pass` | Should log at DEBUG level for diagnosis |
| `document_processor.py` | 990, 1623, 1862, 3122, 3626 | `except ...: continue` | Parsing/encoding fallback loops (mostly benign) |
| `document_processor.py` | 2171 | `except OSError: pass` | Best-effort cleanup/stat |
| `orientation_pilot.py`, `region_assessor.py`, `gemini_vision.py`, `chunker.py` | 61, 64, 380, 76 | `except OSError: pass` | Best-effort temp file cleanup |
| `search.py` | 1295, 1364, 1378 | `except Exception: pass` | Date-parsing fallback chain (should narrow to `(ValueError, TypeError, OverflowError)`) |
| `search.py` | 155, 3466 | `except OSError/(TypeError, ValueError): pass` | Benign fallback |

## 2. Stage-by-Stage Failure Behaviour Matrix

| Pipeline Stage | Success | Failure Handling | Partial-Success Risk |
|---|---|---|---|
| Email Intake (`email_processor.py`) | Extracts headers, bodies, attachments, hashes | Structured `errors`/`warnings`, `OUTCOME_PARTIAL_SUCCESS` / `TOTAL_FAILURE` | Body valid + 1 attachment rejected -> `PARTIAL_SUCCESS` |
| Security Scan (`security.py`) | `CLEAN` -> proceeds | Fail-closed (`THREAT_DETECTED`/`SCAN_FAILED`/`INCONCLUSIVE` blocks file) | Safe attachments continue while malicious ones are blocked and reported |
| Extraction (`document_processor.py`) | Canonical units returned | Zero-chunk guard marks attachment `FAILED`; per-page errors tracked | Partial PDF records `failed_pages` and sets status `PARTIAL` |
| Chunking (`chunker.py`) | Deterministic `chk_...` IDs | Returns empty -> blocked by zero-chunk guard in `main.py` | Safe |
| PostgreSQL (`database.py`) | Atomic upsert per document | Transaction rollback on error; sanitized connection errors | **If PostgreSQL succeeds and FAISS fails, DB holds committed rows while FAISS lags** |
| FAISS Sync (`search.py`) | Incremental add/update/delete | Exception caught in `main.py`, marks run `FAILED` | Manual/next-run `sync_faiss_index()` required to reconcile |
| Retrieval (`search.py`) | Hybrid RRF candidates | Query expansion failure gracefully falls back to original query | Safe |
| Answer Generation (`answer.py`) | Grounded JSON + Decimal math | `gemini_vision.classify_api_error()` stops on 429, retries 503 with backoff; FastAPI returns HTTP 503 | Safe |

## 3. Priority Improvement

Implement a durable reconciliation flag / retry queue between PostgreSQL commits and FAISS indexing in `main.py` so interrupted syncs are automatically flagged on `/health` and repaired on the next startup.
