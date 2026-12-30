# Complete Repository Adversarial Audit

**Audit Date:** 2026-12-29  
**Repository:** `document-intelligence-system`  
**Production Baseline Verified (Read-Only):** PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `chunks.faiss ntotal=2,592`.  
**Git HEAD:** `ff7cc93` (with prior uncommitted changes in `chunker.py`, `pages/1_Page_Level_Validation.py`, `validation_dashboard_helpers.py`, `structured_formatter.py`, `tests/unit/test_structured_formatter.py`, `tests/unit/test_validation_status_precedence.py`).

## 1. Executive Summary

This is a substantial, working Windows-targeted Python RAG system that genuinely implements email intake, MIME attachment extraction, fail-closed Windows Defender scanning (`MpCmdRun.exe`), multi-format document extraction (PDF, DOCX, XLSX, CSV, TXT, MD), structure-aware chunking, PostgreSQL storage with GIN FTS, FAISS vector indexing, hybrid RRF retrieval, and grounded Gemini 2.5 Flash QA with deterministic `Decimal` arithmetic.

However, from a critical external reviewer's perspective, the repository exhibits:
1. **Verified security vulnerabilities fixed in this audit:** Prompt-injection delimiter breakout in `answer.py`, PowerShell path-quoting injection risk in `security.py`, missing OOXML ZIP-bomb guard in `email_processor.py`, and missing `.eml` payload size cap in `main.py`.
2. **Residual domain-bias / hardcoding:** While much cleaner than earlier phases, several heuristics remain tied to the development PDF (`Financial.pdf`) and UK public-sector accounting terminology (details in `GENERAL_PURPOSE_READINESS_REPORT.md`).
3. **Architectural & maintainability debt:** Four monolithic modules (`document_processor.py` 4,287 lines, `answer.py` 3,663 lines, `search.py` 3,299 lines, `diagram_extractor.py` 1,956 lines), dual-store partial-failure risk (PostgreSQL commits before FAISS sync), no PostgreSQL connection pooling, and 90 broad `except Exception:` blocks (21 silent `pass`/`continue`).
4. **Heavy cold-start import latency:** Importing `main` or `search` pulls in heavy ML/PDF dependencies (`torch`/`sentence_transformers`/`faiss`), slowing CLI and unit test startup.

## 2. Repository Architecture Inventory

| Module | Lines | Responsibility | Status |
|---|---|---|---|
| `document_processor.py` | 4,287 | PDF render/profile/Docling+RapidOCR/Stage 9 + DOCX/XLSX/CSV/TXT/MD extractors | Implemented (monolithic) |
| `answer.py` | 3,663 | Evidence bundling, Gemini grounded QA, Decimal math, claim/conflict validator | Implemented (monolithic) |
| `search.py` | 3,299 | MiniLM embeddings, FAISS `IndexIDMap2` sync, metadata intent, query expansion, RRF | Implemented (monolithic) |
| `diagram_extractor.py` | 1,956 | Deterministic diagram, hierarchy, connector, icon & timeline extraction | Implemented |
| `database.py` | 1,726 | PostgreSQL schema init, atomic upserts, GIN FTS, `table_row_search` | Implemented (no pooling) |
| `main.py` | 1,572 | Orchestrator (`process_email_file`, `ask_question`) & FastAPI (`/health`, `/ask`) | Implemented |
| `chunker.py` | 1,492 | Stage 10 structure-aware chunking (`text`, `table`, `visual`, `unknown`) | Implemented |
| `region_assessor.py` | 1,107 | Layout region grouping & quality gate | Implemented (contains legacy heuristics) |
| `validation_dashboard_helpers.py` | 966 | Read-only PostgreSQL/FAISS/artifact integrity helpers | Implemented |
| `matrix_geometry.py` | 917 | OpenCV geometric bar, gridline & legend swatch verification | Implemented |
| `pages/1_Page_Level_Validation.py` | 775 | Streamlit Page-Level Extraction & Storage Validation Explorer | Implemented |
| `gemini_vision.py` | 676 | Multi-key Gemini Vision extractor with 503 retry & stop-on-429 | Implemented |
| `email_processor.py` | 491 | `.eml` MIME parser, body extractor & multi-format signature/macro/size validator | Implemented |
| `orientation_pilot.py` | 438 | 4-way (0/90/180/270 deg) OpenCV + RapidOCR orientation detection | Implemented |
| `structured_formatter.py` | 287 | Structured extraction display formatter shared by chunker & validation UI | Implemented |
| `security.py` | 249 | Fail-closed Windows Defender (`MpCmdRun.exe`) scanner | Implemented (Windows-only by design) |
| `app.py` | 156 | Streamlit main UI (upload, stage tracking, Q&A) | Implemented |
| `config.py` | 127 | Safe `.env` loading, path resolution & credential redaction | Implemented |

*Auxiliary scripts in root:* `evaluate_diagram_qa_live.py` (304 lines), `migrate_historical_diagrams.py` (196 lines), `verify_stage2.py` (164 lines).

## 3. Severity-Classified Findings

| ID | Severity | Area | File & Line | Finding | Status |
|---|---|---|---|---|---|
| AUD-01 | **HIGH** | Security | `answer.py:2564` | Prompt-injection delimiter breakout: untrusted `content` could contain `<<<END_EVIDENCE_CONTENT>>>` | **FIXED** |
| AUD-02 | **HIGH** | Security / DoS | `main.py:1555` | No upper size bound on uploaded `.eml` bytes in `process_uploaded_email_bytes()` | **FIXED** |
| AUD-03 | **HIGH** | Security / DoS | `email_processor.py:225` | No ZIP-bomb uncompressed size / ratio guard for `.docx`/`.xlsx` archives | **FIXED** |
| AUD-04 | **HIGH** | Data Consistency | `main.py:1395-1415` | PostgreSQL commits before `search.sync_faiss_index()`; FAISS failure leaves dual stores temporarily out of sync | OPEN (documented) |
| AUD-05 | **MEDIUM** | Security | `security.py:40-41` | `exe` path interpolated into single-quoted PowerShell command | **FIXED** |
| AUD-06 | **MEDIUM** | Generalisation | `search.py:1136`, `answer.py:2604` | UK/HMT-specific examples (`TB(SC)`, `Voted vs Non-Voted`, `£000's`) in generic prompts | **FIXED** |
| AUD-07 | **MEDIUM** | Generalisation | `region_assessor.py:114,803` | Hardcoded OCR artifacts (`"003-"`, `"200"`, `"2010- Liabilities"`) from `Financial.pdf` | OPEN |
| AUD-08 | **MEDIUM** | Generalisation | `answer.py:1483-1484` | `"departmental group"` hardcoded in consolidated-statement discriminator | OPEN |
| AUD-09 | **MEDIUM** | Maintainability | `document_processor.py`, `answer.py`, `search.py` | Monolithic modules (3,300–4,287 lines each) | OPEN |
| AUD-10 | **MEDIUM** | Reliability | Multiple modules | 90 broad `except Exception:` / bare blocks; 21 silent `pass`/`continue` blocks | OPEN |
| AUD-11 | **MEDIUM** | Performance | `database.py` | No PostgreSQL connection pooling; opens/closes connection per call | OPEN |
| AUD-12 | **MEDIUM** | Security | `main.py:1580-1689` | FastAPI `/ask` lacks auth, rate limiting, and CORS policy (localhost only) | OPEN |
| AUD-13 | **LOW** | Retrieval | `database.py:72` | FTS GIN index uses `'english'` stemming only (no `'simple'` index for codes/SKUs) | OPEN |
| AUD-14 | **LOW** | Reproducibility | `requirements.txt` | Only 4 of 25+ dependencies pinned to exact versions | OPEN |
| AUD-15 | **LOW** | Hygiene | `document_processor.py:4682-4698` | Hardcoded batch consolidation page lists (`[98..237]`) inside `__main__` CLI block | OPEN |

## 4. Production Safety Statement

All audit inspections and tests were strictly read-only against production data. No production PostgreSQL tables, canonical dataset JSON files, or FAISS index files were modified, truncated, rebuilt, or overwritten.
