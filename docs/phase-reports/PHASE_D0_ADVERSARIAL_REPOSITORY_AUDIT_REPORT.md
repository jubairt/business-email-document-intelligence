# Phase D.0 — Adversarial Full-Repository Pre-Submission Audit Report

**Date:** 2026-12-24  
**Project:** Business Email & Document Intelligence System  
**Mode:** Strictly Read-Only Audit (zero production code, JSON, PostgreSQL, or FAISS modifications).

---

## 1. Repository Inventory

- **Python Source Files (`20`):**
  - Core App & Orchestration: `app.py`, `main.py` (includes FastAPI `/health`, `/ask`), `config.py`
  - Intake & Security: `email_processor.py`, `security.py`
  - Extraction & Vision: `document_processor.py` (4,000+ lines), `orientation_pilot.py`, `region_assessor.py`, `gemini_vision.py`, `matrix_geometry.py`
  - Chunking, DB, Search, QA: `chunker.py`, `database.py`, `search.py`, `answer.py`
  - Dashboard: `pages/1_Page_Level_Validation.py`, `validation_dashboard_helpers.py`
  - Tests in Repo Root: `verify_stage2.py`, `test_phase_c6_22_targeted_corrections.py`, `test_phase_c7_1_table_headers.py`, `test_phase_c7_3_remediation.py`
- **Other Tracked/Untracked Files (`36`):** `.env` (gitignored), `.env.example`, `.gitignore`, `requirements.txt`, `README.md`, `architecture/ARCHITECTURE_DECISIONS.md`, `architecture/architecture_qa.md`, plus **25** phase/audit `.md` reports cluttering the repo root (`22` untracked `PHASE_C6_*.md` / `PHASE_C7_*.md` / `TARGETED_PAGE_QUALITY_AUDIT_REPORT.md` files).
- **Local `data/` Directory (gitignored):** `canonical_dataset` (`256`), `chunks` (`258`), `extracted_pages` (`508`), `rendered_pages` (`255`), `visual_reconstructions` (`288`), `docling_test_outputs` (`30`), `uploads` (`31`), `vector_index` (`6`).

---

## 2. Actual Architecture & Execution Flow

1. **UI / API Entrypoints:** `app.py` (Streamlit UI -> `main.process_email_file()`, `main.ask_question()`), `pages/1_Page_Level_Validation.py` (Streamlit multi-page validation explorer -> `validation_dashboard_helpers.py`), and `main.create_fastapi_app()` (FastAPI `/health` and `/ask`).
2. **Ingestion Flow:** `email_processor.process_eml()` -> `security.scan_file()` (`MpCmdRun.exe`) -> `document_processor` (PyMuPDF `< 30` native chars -> Docling + RapidOCR + `region_assessor` + optional `gemini_vision` + `matrix_geometry`; `>= 30` chars -> PyMuPDF; Office/Text -> `extract_{docx,xlsx,csv,txt_or_md}_document`) -> `chunker.chunk_single_page()` -> `database.update_chunks_for_pages()` -> `search.sync_faiss_index()`.
3. **QA Flow:** `search.search_hybrid()` (MiniLM FAISS + PostgreSQL GIN FTS + RRF `k=60` + context expansion) -> `answer.answer_question()` (evidence bundle with `<<<EVIDENCE_CONTENT>>>` untrusted delimiters -> Gemini 2.5 Flash JSON -> `Decimal` math & consistency/citation validator).

---

## 3. Feature Implementation Matrix

| Feature | Status | Evidence |
|---|---|---|
| **7 Formats (EML, PDF, DOCX, XLSX, CSV, TXT, MD)** | **Implemented & Verified** | Tested in isolated temp (`docx, xlsx, csv, txt, md` all `COMPLETE`; `Financial.pdf` `1,426` chunks) |
| **Attachment Security (`.exe`/`.xlsm`/traversal/empty)** | **Implemented & Verified (Windows-only)** | Blocked `.exe`, `.xlsm`, `empty.txt`, sanitized `../../` and Unicode duplicate filenames |
| **Malware Scanning (`security.py`)** | **Windows-Only (`MpCmdRun.exe`)** | Fail-closed works on Windows; blocks ALL attachments on Linux/macOS/Docker |
| **Phase 2 M1 Runtime Vision (`main.py`)** | **Implemented (Disabled by default)** | `ENABLE_RUNTIME_VISION=false`, `MAX_VISION_CALLS_PER_DOC=5` |
| **Hybrid Search + RRF + Context Expansion** | **Implemented & Verified** | `Recall@5 = 11/11` (`100%`), `MRR@5 = 0.7985` |
| **Grounded QA + `Decimal` Math + Conflict Validation** | **Implemented** | `<<<EVIDENCE_CONTENT>>>` prompt-injection boundary + `_build_model_metadata()` |
| **FastAPI (`/health`, `/ask`)** | **Implemented (Secondary)** | Defined in `main.py`; `uvicorn` in `requirements.txt` is unused elsewhere |

---

## 4. Functional Correctness, Extraction, Data Integrity & Retrieval Findings

- **Confirmed Defect — Partial-failure `.eml` status (`email_processor.py`):** In our isolated test, an `.eml` with `2` valid `.txt` attachments and `1` `empty.txt` attachment returned `success=False` at `process_eml()` level, even though valid attachments were extracted.
- **Confirmed Defect — Unremediated Table Headers outside C.7.1:** Phase C.7.0 `DEF-04` (`13` unlinked consecutive multi-page table pairs across `Financial.pdf`, excluding `21-22` and `200-201`) remains unlinked.
- **Verified Integrity:** PostgreSQL (`1,460` chunks) and FAISS (`2,315` vectors) have `0` missing/orphan/hash mismatches.

---

## 5. Security Audit Findings

1. **HIGH (Confirmed Defect) — Cross-Site Scripting (XSS) via Unescaped `section_title` in Streamlit:**
   - **Location:** `pages/1_Page_Level_Validation.py:606`
   - **Evidence:** `content_full` on line `608` is wrapped in `html.escape(...)`, but `Section: {ch.get('section_title') or 'N/A'}` on line `606` is interpolated raw into `st.markdown(..., unsafe_allow_html=True)`. A malicious document heading containing `<img src=x onerror=...>` executes raw HTML/JS in the validation UI.
2. **HIGH (Confirmed Platform Limitation) — Windows-Only Malware Gate (`security.py:find_windows_defender`, `scan_file`):**
   - **Evidence:** `scan_file(clean_txt, defender_path=nonexistent)` returns `STATUS_SCAN_FAILED` (`safe_to_process=False`). On Linux/macOS/containerized review environments, **every** attachment is blocked.
3. **GOOD (Verified):** No hardcoded API keys or `.env` tracked in git; `<<<EVIDENCE_CONTENT>>>` delimiters in `answer.py:2435` guard against prompt injection; no `shell=True`, `eval`, `exec`, or SQL f-string interpolation (`database.py:530` hit was a `ValueError` message, not SQL).

---

## 6. Code Quality, Architecture, Performance & Reproducibility Findings

1. **Confirmed Defect — Repository Clutter & Uncommitted Working Tree:**
   - `git status` shows `12` modified tracked files and `28` untracked files (including `22` phase/audit `.md` reports in the repo root).
2. **Confirmed Defect — Stale `README.md` & Redundant `.gitignore`:**
   - `README.md` Project Structure omits `matrix_geometry.py`, `pages/1_Page_Level_Validation.py`, `validation_dashboard_helpers.py`, and inaccurately states live `.eml` uploads never use Vision (ignoring `ENABLE_RUNTIME_VISION` in `main.py`).
   - `.gitignore` duplicates `.env`, `__pycache__/`, `*.log`, and `data/` subdirectories.
3. **Confirmed Defect — Production Hardcoding & Monolithic Files:**
   - `document_processor.py` (`4,000+` lines) and `search.py` (`2,700+` lines) are oversized monoliths; `Financial.pdf` default paths appear in `document_processor.py:2372,4031`, `region_assessor.py:25`, `database.py:981,1012`, `security.py:239,275`.
   - `19` silent `except ...: pass` blocks exist across `chunker.py`, `config.py`, `database.py`, `document_processor.py`, `gemini_vision.py`, `main.py`, `orientation_pilot.py`, `region_assessor.py`, `search.py`, `security.py`.
4. **Confirmed Risk — Environment Reproducibility (`pip check`):**
   - `pip check` reported `28` dependency conflicts in the global Python 3.10 environment (e.g., `protobuf 3.20.3` vs `google-ai-generativelanguage` / `onnx`, `starlette 0.46.2` vs `sse-starlette`), with no `.venv` lockfile or upper-bound pins in `requirements.txt`.
5. **Missing Evidence — Test Coverage Gaps:**
   - Earlier Phase A/B/C/multiformat test scripts (`test_phase_a_reliability.py`, `test_phase_b_reliability.py`, `test_multiformat.py`, `verify_bugfixes.py`) are in external `scratch/` rather than inside the repository, leaving only `4` test/verify scripts in the repo root (`verify_stage2.py`, `test_phase_c6_22_*`, `test_phase_c7_1_*`, `test_phase_c7_3_*`).

---

## 7. Interviewer Objection List (Critical Reviewer Simulation)

| # | File & Function | Objection & Reproducible Evidence | Severity | Genuine Defect? | Recommended Fix |
|---|---|---|---|---|---|
| **1** | `pages/1_Page_Level_Validation.py` (line 606) | `section_title` is injected unescaped into `unsafe_allow_html=True`, creating an XSS vector from untrusted documents | **HIGH** | Genuine defect | Wrap `section_title` (and any dynamic text in `unsafe_allow_html=True`) with `html.escape()` |
| **2** | `security.py:scan_file()` | Hard dependency on `MpCmdRun.exe` blocks 100% of attachments on Linux/macOS/CI | **HIGH** | Genuine portability defect | Add optional ClamAV (`clamscan`) / configurable scanner backend or explicit `SCANNER_BACKEND` setting |
| **3** | Repo Root (`git status`, `test_*.py`) | `22` internal phase reports clutter the root, `12` modified files are uncommitted, and core Phase A/B/multiformat tests live outside the repo | **HIGH** | Genuine repo hygiene defect | Archive phase reports under `docs/reports/`, bring core unit/regression tests into `tests/`, commit cleanly |
| **4** | `README.md` & `.gitignore` | `README.md` omits `matrix_geometry.py`, `pages/`, `validation_dashboard_helpers.py` and misstates runtime Vision; `.gitignore` has duplicate lines | **MEDIUM** | Genuine doc defect | Update `README.md` architecture/structure and deduplicate `.gitignore` |
| **5** | `document_processor.py` (`4000+` lines), `search.py` (`2700+` lines) | Monolithic modules + `19` silent `except: pass` blocks + hardcoded `Financial.pdf` defaults in `__main__`/helpers | **MEDIUM** | Genuine maintainability risk | Log warnings in `except` blocks; move `Financial.pdf` self-tests out of prod modules |
| **6** | `requirements.txt` & `pip check` | `28` global `pip check` conflicts (`protobuf 3.20.3`), unused `uvicorn` pin, no isolated `.venv` instructions | **MEDIUM** | Genuine reproducibility risk | Document `.venv` setup in `README.md` and audit/clean `requirements.txt` |
| **7** | `Financial.pdf` (`DEF-04`) | `11` remaining consecutive multi-page table pairs lack `continued_table_group_id` links | **MEDIUM** | Genuine extraction gap | Run `reconstruct_cross_page_tables()` in a follow-up pass |

---

## 8. Prioritised Remediation Roadmap (Pending Approval for Phase D.1)

1. **P0 (Security & Correctness):** Escape `section_title` (and all dynamic fields) with `html.escape()` in `pages/1_Page_Level_Validation.py`; add a clean pluggable/documented scanner fallback or explicit platform guard in `security.py`.
2. **P1 (Repository & Test Hygiene):** Move phase reports into `docs/reports/` (or archive), restore/add core unit tests (`email_processor`, `security`, `multiformat`, `answer`, `database`) into `tests/`, update `README.md`, and clean `.gitignore`.
3. **P2 (Code Quality & Reproducibility):** Replace silent `except: pass` blocks in critical paths with structured logging, remove hardcoded `Financial.pdf` defaults from production modules, and verify clean `.venv` installation from `requirements.txt`.

**Audit Complete — Production code, PostgreSQL, and FAISS remain untouched. Awaiting approval to begin Phase D.1 remediation.**
