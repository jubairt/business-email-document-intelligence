# PHASE D.10.3 — Independent General-Purpose Architecture & Hidden Dependency Audit

**Mode:** Strictly Read-Only Architecture & Code Audit  
**Date:** 2026-12-27

---

## A. Executive Verdict

**VERDICT: `GENERAL-PURPOSE WITH LIMITATIONS`**

The live Business Email & Document Intelligence System is **genuinely general-purpose in its core architecture**: zero production runtime paths depend on `Financial.pdf`, `marketmind.pdf`, document IDs, chunk IDs, fixed page numbers, or known assessment questions. All format extractors, table/matrix/diagram geometry engines, chunkers, hybrid retrieval, and Decimal-grounded QA operate on structural and semantic signals.

It is classified **`GENERAL-PURPOSE WITH LIMITATIONS`** (rather than `GENERAL-PURPOSE ARCHITECTURE VERIFIED`) because of **verified, concrete boundaries**:
1. **Multilingual retrieval & OCR gap:** PostgreSQL FTS uses `'english'` stemming exclusively (`database.py:81, 127, 1025`), embeddings use English-trained `all-MiniLM-L6-v2`, and non-English OCR/QA has not been tested end-to-end.
2. **API input length & PDF resource bounds:** FastAPI `QuestionRequest` (`main.py:1605`) enforces `top_k` (`1..20`) and non-empty `question`, but has no `max_length` bound on `question`.
3. **Unseen live-AI / isolated-PG E2E gap:** Unseen-document tests in `tests/unit/test_unseen_generalisation.py` verify real PyMuPDF, real EML/XLSX/CSV/TXT, and real RapidOCR, while live Gemini Vision/QA on unseen non-reference PDFs has not yet been executed in an isolated PG+FAISS E2E run.

---

## B. Project Architecture & Production Module Inventory

| Module | Classification | Responsibility |
|---|---|---|
| [app.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/app.py) | **Production runtime** | Streamlit upload, processing status, and QA UI |
| [pages/1_Page_Level_Validation.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/pages/1_Page_Level_Validation.py) | **Production runtime** | Page-Level Extraction & Storage Validation dashboard |
| [validation_dashboard_helpers.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/validation_dashboard_helpers.py) | **Production runtime** | Read-only PostgreSQL/FAISS/PDF inspection helpers for Streamlit |
| [main.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/main.py) | **Production runtime** | EML orchestration pipeline & FastAPI (`/health`, `/ask`) |
| [config.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/config.py) | **Production runtime** | Environment, DB, Gemini key, and feature-flag configuration |
| [email_processor.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/email_processor.py) | **Production runtime** | MIME parsing, body extraction, format/size/traversal validation |
| [security.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/security.py) | **Production runtime** | Fail-closed Windows Defender (`MpCmdRun.exe`) malware scanning |
| [document_processor.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/document_processor.py) | **Production runtime** | PDF (PyMuPDF + Docling/RapidOCR), DOCX, XLSX, CSV, TXT/MD extraction & table repair |
| [orientation_pilot.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/orientation_pilot.py) | **Production runtime** | 4-way (0/90/180/270°) OpenCV + RapidOCR polarity verification |
| [region_assessor.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/region_assessor.py) | **Production runtime** | Region grouping & 7-dimension quality gating |
| [gemini_vision.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/gemini_vision.py) | **Production runtime** | Multi-key Gemini Vision extraction with 503 retry & 429 quota stop |
| [matrix_geometry.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/matrix_geometry.py) | **Production runtime** | Gridline, legend swatch, bar span, and collapsed-grid reconstruction |
| [diagram_extractor.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/diagram_extractor.py) | **Production runtime** | Container, connector, arrowhead, icon, hierarchy, and timeline geometry |
| [chunker.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/chunker.py) | **Production runtime** | Structure-aware chunking (Text, Table, Visual, Unknown) & deterministic IDs |
| [database.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/database.py) | **Production runtime** | PostgreSQL schema, atomic upserts, GIN FTS, and table-row index |
| [search.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/search.py) | **Production runtime** | MiniLM embeddings, FAISS `IndexIDMap2` sync, RRF, and context expansion |
| [answer.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/answer.py) | **Production runtime** | Evidence bundling, Gemini grounded QA, Decimal math, conflict & citation checks |
| `tests/stage_validators.py` | **Validation-only** | Extracted Stage 6/8A/10/11/12.3/Vision validation helpers |
| `tests/unit/`, `tests/integration/`, `tests/regression/` | **Test-only** | Automated unit (`54`), regression (`13` unique), and integration (`9` files) suites |
| `verify_stage2.py`, `evaluate_diagram_qa_live.py`, `migrate_historical_diagrams.py` | **Development utility** | Standalone CLI verification/evaluation/migration scripts |

---

## C. Hidden Document-Specific Dependency Findings

- **Zero production runtime hits** for `Financial.pdf`, `Financial_Review_Incoming_Email.eml`, `marketmind.pdf`, `marketmind project report.eml`, `fe89016601a8cee2`, `8f5ca51854ac3d9b`, `a65dec29efd26656`, `5b054024e2178b9f`, `chk_*`, `Northstar`, or `UKGI` across all 17 production modules (only one docstring comment in `region_assessor.py:1010`).
- **Minor domain-vocabulary leftovers (LOW / INFORMATIONAL):**
  - `document_processor.py:1597` (`_classify_table_row_role`): additive UK phrases `"spending in del"`, `"taxpayers' equity"`.
  - `answer.py:360` (`_SCOPE_DISCRIMINATORS`): additive `"del"`, `"ame"`.
  - Neither alters or restricts non-UK business documents.

---

## D. Format Generalisation Matrix

| Format | Capability | Evidence & Status |
|---|---|---|
| **EML** | MIME parsing, plain/HTML bodies, duplicate filenames, Unicode, traversal & size guards | **Verified through real extraction tests** (`test_eml_and_security.py`, `test_unseen_generalisation.py:test_11`) |
| **PDF** | Text-based (PyMuPDF), scanned (`<30` chars Docling+RapidOCR), rotated (4-way CV+OCR), mixed visual/table | **Verified through real extraction tests** (`test_10`, `test_13`, `test_formats_and_chunking.py`) + **Regression** (`Financial.pdf`) |
| **DOCX** | Headings, paragraphs, tables, headers/footers, OLE2/encrypted & corrupt ZIP guards (`document_processor.py:3845`) | **Verified through real extraction tests** (`test_formats_and_chunking.py`); nested-table/embedded-image depth is **Partially implemented** |
| **XLSX** | Multi-sheet, `data_only=True` cached values + formula fallback, row/col caps (`5000 x 100`, `document_processor.py:4124`) | **Verified through real extraction tests** (`test_formats_and_chunking.py`, `test_11`) |
| **CSV / TXT / MD** | Delimiter/encoding handling, irregular rows, headings/prose (`document_processor.py:4304, 4450`) | **Verified through real extraction tests** (`test_formats_and_chunking.py`, `test_11`) |

---

## E. Extraction Generalisation Findings

- **OCR fallback & orientation:** `main.py` preserves the `< 30` native-char routing threshold; `orientation_pilot.py` evaluates all 4 rotations using CV + RapidOCR polarity without trusting PDF metadata.
- **Matrix & collapsed grid reconstruction:** `matrix_geometry.py` uses adaptive thresholding, morphological H/V line detection, resolution-aware tolerances, and colour-projection fallback; verified on both `Financial.pdf` p.183 and a synthetic 6-column quarterly matrix with top legend (`test_1`).
- **Diagram & hierarchy extraction:** `diagram_extractor.py` uses HSV/grayscale contour detection, connector tracing, arrowhead checks, and `_TIMELINE_PERIOD_RE`; verified on synthetic org charts (`test_2`) and timelines.
- **Header repair & cross-page continuation:** `_repair_merged_date_headers()` supports arbitrary column counts, `Q1–Q4`, `Month YYYY`, `YYYY-YY`, and `<period>.<sub_header>` deduplication without inventing headers (`test_6`); `reconstruct_cross_page_tables()` uses normalized column Jaccard `>= 0.85` (`test_4`).

---

## F. Currency & Numerical Generalisation Findings

- **Multi-currency & scale isolation (`answer.py:61-95`):** Verified in `test_8` across GBP (`£`), USD (`$`), EUR (`€`), JPY (`¥`), and ISO codes, keeping `(currency, scale)` distinct (`$m` vs `$bn`, `€000` vs `€m`, `USD millions` vs `EUR millions`). `calculate_with_decimal()` refuses cross-currency or cross-scale arithmetic.
- **Preservation:** Negative/parenthesised values, Decimal precision, original units, and citations are preserved deterministically.
- **Limitation:** `convert_currency_scale()` (`answer.py:244`) converts scales within a single currency; no exchange-rate conversion is performed (intentional and safe).

---

## G. Multilingual Support Findings

- **What works:** UTF-8 preservation across EML/DOCX/XLSX/CSV/TXT/MD/PDF, plus English/French/German/Spanish month recognition in `diagram_extractor.py:_TIMELINE_PERIOD_RE`.
- **Limitations (MEDIUM):**
  - PostgreSQL GIN FTS indexes and queries hardcode `'english'` stemming (`database.py:81, 127, 1025`).
  - Vector embeddings use `sentence-transformers/all-MiniLM-L6-v2` (English-centric).
  - Non-English end-to-end OCR + retrieval + QA has not been tested.

---

## H. Retrieval & Answer-Generation Findings

- **Generic path:** `search.py` combines FAISS cosine similarity (`IndexIDMap2`), PostgreSQL FTS, metadata intent, and RRF (`k=60`) with bidirectional cross-page table expansion (`continued_table_group_id`), without document-specific rules.
- **Answer grounding:** `answer.py` validates cited chunk IDs, verifies numeric operands against evidence text, enforces Decimal calculations, and downgrades/refuses when evidence is missing or conflicted.

---

## I. Security & Resource-Handling Findings

- **Windows Defender (`security.py`):** Preserved fail-closed (`shell=False`, `MpCmdRun.exe`, `120s` timeout, missing/error/non-clean blocks attachment).
- **EML & attachment safety (`email_processor.py`):** Path traversal sanitization, unique safe filenames, dangerous extension blocking, size caps, and corrupt/encrypted OOXML ZIP checks.
- **Resource & API limits (LOW):** FastAPI `QuestionRequest` (`main.py:1605`) validates `top_k` (`1..20`) and non-empty `question`, but lacks an explicit `max_length` cap on `question` (e.g. `max_length=2000`).

---

## J. Test Quality & Coverage Assessment

- **Unit suite (`tests/unit/`):** **54** unique tests (`54/54` passed in Phase D.10.1), including **real PyMuPDF**, **real EML/XLSX/CSV/TXT**, and **real RapidOCR + OpenCV** (`test_10`, `test_11`, `test_13`), alongside synthetic geometry/table/currency tests.
- **Regression suite (`tests/regression/`):** **13** unique tests (`26` executions due to `test_prior_phases.py` re-exports; `26/26` passed).
- **Integration suite (`tests/integration/`):** `test_table_row_disambiguation.py` + `test_table_row_hybrid_retrieval.py` (`5/5` passed under `pytest`); `test_isolated_pg_faiss_e2e.py` (isolated temp PG+FAISS+Gemini, not re-run in D.10.1); 6 read-only PG audit files for `Financial.pdf`.

---

## K. Complete Generalisation Gap Matrix

| Area | Production Implementation | Real Test Evidence | Generalisation Status | Severity |
|---|---|---|---|---|
| EML intake | `email_processor.py` | Real `.eml` tests (`test_eml_and_security.py`, `test_11`) | General-purpose | INFORMATIONAL |
| PDF text extraction | `document_processor.py` (PyMuPDF) | Real PyMuPDF test (`test_10`) + `Financial.pdf` | General-purpose | INFORMATIONAL |
| Scanned PDF OCR | `document_processor.py`, `orientation_pilot.py` (Docling+RapidOCR) | Real RapidOCR orientation (`test_13`) + `Financial.pdf` | General-purpose (English-centric OCR) | LOW |
| DOCX | `document_processor.py` | Real DOCX test (`test_formats_and_chunking.py`) | General-purpose (nested tables/images partial) | LOW |
| XLSX | `document_processor.py` | Real XLSX tests (`test_formats_and_chunking.py`, `test_11`) | General-purpose | INFORMATIONAL |
| CSV | `document_processor.py` | Real CSV tests (`test_formats_and_chunking.py`, `test_11`) | General-purpose | INFORMATIONAL |
| TXT/Markdown | `document_processor.py` | Real TXT/MD tests (`test_formats_and_chunking.py`, `test_11`) | General-purpose | INFORMATIONAL |
| Tables | `document_processor.py`, `matrix_geometry.py` | Synthetic + `Financial.pdf` regression | General-purpose | INFORMATIONAL |
| Charts | `gemini_vision.py`, `chunker.py` | Synthetic + `Financial.pdf` regression | General-purpose (live unseen Vision untested) | LOW |
| Diagrams | `diagram_extractor.py` | Synthetic org/timeline + `Financial.pdf` p.17/76 | General-purpose | INFORMATIONAL |
| Multi-page tables | `document_processor.py`, `search.py` | Synthetic 3-page invoice + `Financial.pdf` pp.200-201 | General-purpose | INFORMATIONAL |
| Currency handling | `answer.py`, `document_processor.py` | Unit tests (`test_8`, `test_9`) + `Financial.pdf` | General-purpose (no FX conversion) | INFORMATIONAL |
| Numerical calculations | `answer.py` (Decimal) | Unit tests (`test_answer_and_retrieval_unit.py`, `test_8`) | General-purpose (`sum`, `difference`, `pct_change`) | LOW |
| Multilingual documents | Unicode + multilingual timeline regex | Regex unit test (`test_12`) only | **Limited** (`'english'` FTS + MiniLM) | MEDIUM |
| Semantic chunking | `chunker.py` | Real + synthetic tests | General-purpose | INFORMATIONAL |
| FAISS retrieval | `search.py` (`IndexIDMap2`) | `pytest` integration + D.10.2 forensic audit | General-purpose | INFORMATIONAL |
| PostgreSQL retrieval | `database.py`, `search.py` | `pytest` + D.10.2 audit | General-purpose (English FTS) | MEDIUM |
| Evidence-based answers | `answer.py` | Unit + prior live Gemini evals | General-purpose (unseen live E2E pending) | LOW |
| Citations | `answer.py`, `chunker.py` | Unit + `pytest` integration | General-purpose | INFORMATIONAL |
| Malware scanning | `security.py` (`MpCmdRun.exe`) | Fail-closed unit tests (`test_eml_and_security.py`) | General-purpose (Windows-only by design) | INFORMATIONAL |
| API security | `main.py` FastAPI | Input checks inspected | Missing `question` `max_length` bound | LOW |
| Streamlit validation UI | `pages/1_Page_Level_Validation.py` | Browser-verified in D.6/D.7 | General-purpose | INFORMATIONAL |

---

## L. Prioritised Remediation Backlog

1. **[MEDIUM]** Add language-neutral `'simple'` FTS fallback index alongside `'english'` FTS in `database.py` (also improves SKU/code and non-English keyword matching).
2. **[LOW]** Add `max_length` validation on `QuestionRequest.question` in `main.py:1605` (e.g. `Field(..., max_length=2000)`).
3. **[LOW]** Run `tests/integration/test_isolated_pg_faiss_e2e.py` on an unseen multi-format EML package in an isolated temp PG+FAISS environment.
4. **[LOW]** Remove `test_prior_phases.py` duplicate `TestCase` re-execution or convert it to a non-test index module.

---

## M. Interview-Readiness Assessment

**Ready for independent technical review.** An interviewer inspecting the codebase will find clean separation between production algorithms and `Financial.pdf` regression fixtures, strong deterministic invariants (SHA-256 chunk IDs, `IndexIDMap2` reconciliation, Decimal math, fail-closed Windows Defender scanning), and transparent documentation of remaining limitations in `README.md`.

---

## N. Production Safety Confirmation

Verified via read-only SQL (`SET TRANSACTION READ ONLY`) and prior D.10.2 checksums:
- **PostgreSQL:** `4` documents, `1,459` chunks; Page 183 `chart_group` chunk `chk_92dd29b4b5f26366` intact.
- **FAISS:** `2,592` vectors, mappings and manifest unchanged.
- **Source & Config:** Zero production, test, or `.env` files modified during this audit.
