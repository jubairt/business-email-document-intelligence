# Business Email & Document Intelligence System

## 1. Overview

The **Business Email & Document Intelligence System** is a Windows-first, CPU-friendly Python Retrieval-Augmented Generation (RAG) application that processes `.eml` business emails and multi-format attachments (**PDF, DOCX, XLSX, CSV, TXT, MD**). It validates file signatures, scans every attachment fail-closed with Windows Defender, extracts structured text/tables/visuals, stores chunks in PostgreSQL, indexes embeddings in FAISS, and returns grounded, cited answers with deterministic `Decimal` arithmetic verification via Streamlit and FastAPI.

## 2. Problem Statement

Real-world business reviews and operations struggle with:

- **Processing email attachments:** Critical instructions are split across multi-message threads where later replies amend or supersede earlier requests.
- **Extracting complex document information:** Reports combine multi-column prose, footnotes, multi-page tables, rotated charts, colour-coded matrices, infographics, and scanned pages with no native text layer.
- **Searching large reports:** Vector-only search misses exact identifiers, codes, and table headers, while keyword-only search misses paraphrased concepts.
- **Finding accurate numerical information:** Naive LLM pipelines hallucinate totals, mix units (thousands vs. millions vs. billions), or confuse accounting signs.
- **Verifying AI-generated answers:** Ungrounded summaries provide no way to tell whether a claim is directly supported, conflicted, or missing.
- **Tracking answers back to original sources:** Audit and finance workflows require exact file, page, section, and chunk-level citations.

## 3. Key Features

- **EML email processing (`email_processor.py`):** Parses MIME headers, plain/HTML bodies, quoted thread chronology, and SHA-256 metadata.
- **MIME attachment extraction (`email_processor.py`):** Supports **EML, PDF, DOCX, XLSX, CSV, TXT, and MD** with `filetype` magic-byte checks, OOXML VBA macro blocking, `50 MB` per-attachment cap, and explicit `unsupported_attachments` reporting.
- **Windows Defender malware scanning (`security.py`):** Fail-closed scanning of every extracted attachment using `MpCmdRun.exe -ScanType 3 -DisableRemediation` (`shell=False`) before any parser opens it.
- **Multi-format document processing (`document_processor.py`, `main.py`):** Converts PDF, DOCX, XLSX, CSV, TXT, and MD into a shared `canonical_page_v1` structure preserving headings, tables, worksheet names, encodings, and Markdown blocks.
- **PDF text, table, image, chart, and diagram extraction (`document_processor.py`, `matrix_geometry.py`, `diagram_extractor.py`, `region_assessor.py`, `orientation_pilot.py`):** Combines PyMuPDF native extraction with Docling + RapidOCR (ONNX Runtime CPU), 4-way orientation detection, OpenCV matrix/bar geometry recovery, and deterministic diagram/hierarchy extraction.
- **OCR and visual recovery (`document_processor.py`, `gemini_vision.py`, `structured_formatter.py`):** Routes low-text/scanned pages through OCR and optional Gemini Vision reconstruction (`ENABLE_RUNTIME_VISION=true`, disabled by default), formatted into human-readable structured blocks prior to chunking.
- **Structure-aware semantic chunking (`chunker.py`):** Produces deterministic `chk_...` IDs for `text`, `table` (repeating titles, units, headers, footnotes across row groups), `visual`, and `unknown` chunks with cross-page continuation metadata.
- **Information conservation checks (`conservation_checker.py`, `main.py`):** Domain-agnostic numeric-token, character-length, and table-structure conservation validation wired into PDF and non-PDF ingestion.
- **PostgreSQL storage (`database.py`):** Atomic transactional storage with JSONB metadata, `INTEGER[]` page references, `table_row_search` indexing, and GIN full-text search.
- **FAISS vector indexing (`search.py`):** `IndexIDMap2(IndexFlatIP)` over 384-D `all-MiniLM-L6-v2` embeddings with cross-process write locking and persistent pending-sync recovery (`faiss_sync_pending.json`).
- **Hybrid retrieval & Reciprocal Rank Fusion (`search.py`):** Combines Gemini query expansion (with deterministic single-query fallback), FAISS cosine search, PostgreSQL FTS, RRF fusion (`k=60`), metadata/date/scope filtering, and parent-child/table-header context expansion.
- **Gemini-powered grounded question answering (`answer.py`):** Uses `gemini-3.5-flash-lite` with deterministic 4-key credential fallback (`KEY_1` → `KEY_2` → `KEY_3` → `KEY_4`), prompt-injection isolation (`<<<EVIDENCE_CONTENT>>>`), and strict JSON schema output.
- **Deterministic Decimal calculations (`answer.py`):** Delegates `sum`, `difference`, and `percentage_change` to Python `decimal.Decimal` and validates claims, signs, units, and label-value bindings against cited evidence.
- **Source citations and traceability (`answer.py`, `database.py`):** Returns grouped citations linking every answer claim back to filename, physical PDF page position, printed page number, section title, and chunk ID, with one of five confidence statuses: `SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONFLICTED`, `NOT_SUPPORTED`, or `INSUFFICIENT_EVIDENCE`.
- **Streamlit validation dashboard (`app.py`, `pages/1_Page_Level_Validation.py`, `validation_dashboard_helpers.py`):** Provides `.eml` upload, per-stage status tracking, grounded Q&A, and a read-only page-level extraction/storage validation explorer.

## 4. Architecture

```mermaid
flowchart TD
    EML["1. Upload .eml (app.py)"] --> PARSE["2. MIME Parse & Validation (email_processor.py)"]
    PARSE --> SCAN["3. Fail-Closed Malware Scan (security.py -> MpCmdRun.exe)"]
    SCAN -- "CLEAN" --> EXT["4. Format-Aware Extraction & OCR (document_processor.py)"]
    EXT --> VIS["4b. Optional Vision / Geometry (gemini_vision.py, matrix_geometry.py, diagram_extractor.py)"]
    VIS --> CONS["5. Conservation Check (conservation_checker.py)"]
    CONS --> CHK["6. Structure-Aware Chunking (chunker.py)"]
    PARSE --> ECHK["6b. Email Thread Chunks (main.py)"]
    CHK & ECHK --> PG["7. Transactional Store + GIN FTS (database.py -> PostgreSQL)"]
    PG --> FAISS["8. Locked Incremental Sync (search.py -> FAISS IndexIDMap2)"]

    Q["9. User Question (Streamlit or FastAPI /ask)"] --> HYB["10. Hybrid Search + RRF + Context Expansion (search.py)"]
    PG & FAISS --> HYB
    HYB --> GEM["11. Grounded QA (answer.py -> gemini-3.5-flash-lite, KEY_1..KEY_4)"]
    GEM --> VAL["12. Decimal Math, Claim & Citation Validation (answer.py)"]
    VAL --> OUT["13. Answer + Status + Citations + Warnings (app.py / API)"]
```

## 5. Technology Stack

| Layer | Technology (Verified Versions) |
|---|---|
| **Language & Runtime** | Python 3.10.0 (CPU-only) |
| **Email & Security** | Python `email`, `hashlib` (SHA-256), `filetype==1.2.0`, Windows Defender CLI (`MpCmdRun.exe`) |
| **Extraction, OCR & CV** | `pymupdf==1.28.2`, `docling==2.158.0`, `rapidocr==3.10.1`, `onnxruntime==1.23.2`, `opencv-python==4.12.0.88`, `numpy==2.2.6`, `pillow==11.3.0`, `python-docx==1.2.0`, `openpyxl==3.1.5` |
| **Database** | PostgreSQL (`psycopg2-binary==2.9.11`), JSONB, GIN full-text search |
| **Embeddings & Vector Store** | `sentence-transformers==5.4.1` (`all-MiniLM-L6-v2`, 384-D), `transformers==5.8.0`, `tokenizers==0.22.2`, `faiss-cpu==1.16.1` |
| **LLM & Vision** | `google-genai==1.75.0` (`gemini-3.5-flash-lite`) |
| **UI & API** | `streamlit==1.18.1`, `fastapi==0.115.12`, `starlette==0.46.2`, `uvicorn==0.52.4`, `pydantic==2.13.4` |
| **Config & Telemetry** | `python-dotenv==1.0.0`, `psutil==5.9.8` |

## 6. Project Structure

```text
document-intelligence-system/
├── app.py                          # Streamlit UI (email intake, status tracking, Q&A)
├── pages/
│   └── 1_Page_Level_Validation.py  # Read-only Page-Level Validation Explorer
├── validation_dashboard_helpers.py # Validation dashboard PG/FAISS/artifact helpers
├── main.py                         # Orchestrator (process_email_file, ask_question) & FastAPI app
├── config.py                       # .env loading, path resolution & credential redaction
├── email_processor.py              # MIME .eml parser & attachment security validator
├── security.py                     # Fail-closed Windows Defender (MpCmdRun.exe) scanner
├── document_processor.py           # PDF/DOCX/XLSX/CSV/TXT/MD extractors & OCR pipeline
├── orientation_pilot.py            # 4-way (0/90/180/270 deg) orientation detection
├── region_assessor.py              # Layout region grouping & quality gating
├── matrix_geometry.py              # OpenCV colour-coded matrix & timeline bar reconstruction
├── diagram_extractor.py            # Deterministic diagram, connector & hierarchy extraction
├── gemini_vision.py                # 4-key Gemini Vision extractor (`gemini-3.5-flash-lite`)
├── structured_formatter.py         # Readable structured formatting prior to chunking
├── conservation_checker.py         # Domain-agnostic source-to-extraction conservation checks
├── chunker.py                      # Structure-aware chunking with deterministic IDs
├── database.py                     # PostgreSQL schema, atomic upserts & FTS queries
├── search.py                       # Embeddings, locked FAISS sync, RRF hybrid retrieval
├── answer.py                       # Grounded QA, 4-key fallback, Decimal math & validation
├── .streamlit/config.toml          # Streamlit upload size configuration
├── tests/                          # unittest/pytest suite (unit/, integration/, regression/)
├── docs/                           # Architecture & phase verification reports
├── requirements.txt                # Pinned Python 3.10 runtime dependencies
├── .env.example                    # Placeholder environment template (no real secrets)
└── .gitignore                      # Excludes .env, data/, caches, dumps, logs & private docs
```

## 7. Installation (Windows 11)

1. **Install Python 3.10** and verify it is on `PATH`:
   ```powershell
   python --version
   ```
2. **Clone the repository:**
   ```powershell
   git clone https://github.com/jubairt/business-email-document-intelligence.git
   cd business-email-document-intelligence
   ```
3. **Create and activate a virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
4. **Install pinned dependencies:**
   ```powershell
   python -m pip install -r requirements.txt
   ```
5. **Prepare PostgreSQL:**
   Ensure PostgreSQL is installed and running (default `localhost:5432`). Create a database or let `database.py` create `document_intelligence` automatically if your user has `CREATEDB` permissions.
6. **Configure environment variables:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Edit `.env` locally with your real `DATABASE_URL` and Gemini API keys (`GEMINI_API_KEY_1` through `GEMINI_API_KEY_4`). Never commit `.env`.
   - `GEMINI_API_KEY_1` is the primary credential; `KEY_2`–`KEY_4` are optional fallback slots tried automatically on quota (`429`), availability (`404`/`503`), or auth errors.
   - All optional directory and vision thresholds are documented in [.env.example](.env.example).
7. **Verify Windows Defender:**
   `security.py` auto-detects `MpCmdRun.exe` under `C:\ProgramData\Microsoft\Windows Defender\Platform\`. Set `DEFENDER_PATH` in `.env` only if you need to override the auto-detected path.
8. **Initialize the database schema (optional; also runs on first ingestion):**
   ```powershell
   python database.py --init-only
   ```

## 8. Running the Application

### Streamlit Web UI
```powershell
python -m streamlit run app.py --server.port 8501 --server.headless true
```
Open `http://localhost:8501` in your browser.

### FastAPI REST Server (Optional)
```powershell
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```
Endpoints:
- `GET /health` — PostgreSQL readiness and FAISS index summary (no secrets exposed).
- `POST /ask` — JSON body `{"question": "...", "top_k": 5}` (`top_k` allowed `1..20`).

### CLI Question Answering
```powershell
python answer.py --question "Summarize the latest instruction in the email thread." --top-k 5 --key KEY_1
```

## 9. Usage

1. Upload a `.eml` file in the Streamlit UI and click **Process Email**.
2. Review per-stage statuses (MIME parsing, Defender scan, extraction, conservation check, chunking, PostgreSQL commit, FAISS sync).
3. Ask questions in natural language from the Q&A panel (or `POST /ask`).
4. Inspect the confidence status banner (`SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONFLICTED`, `NOT_SUPPORTED`, `INSUFFICIENT_EVIDENCE`), verified Decimal calculations, grouped source citations, and any extraction warnings.
5. Open the **Page-Level Validation** page in the Streamlit sidebar to inspect extracted content, tables, and storage consistency read-only.

## 10. Testing and Validation

Verified commands and results from the **tested assessment environment** (not a guarantee of universal accuracy across arbitrary unseen documents):

```powershell
# Unit & unseen-document tests
python -m unittest discover -s tests/unit -p "test_*.py"

# Phase 6B–6J + targeted Q5/Q7/citation tests
python -m unittest tests.unit.test_phase6b_targeted_fixes tests.unit.test_phase6c_final_fixes tests.unit.test_phase6d_q7_consistency tests.unit.test_phase6e_context_budget tests.unit.test_phase6f_status_scoping tests.unit.test_phase6g_label_value_consistency tests.unit.test_phase6h_calculation_consistency tests.unit.test_phase6i_q3_q7_fixes tests.unit.test_phase6j_q1_q6_acceptance tests.unit.test_issue3_threshold_citation_priority tests.unit.test_final_q5_q7_remediation

# Regression suite
python -m unittest discover -s tests/regression -p "test_*.py"
```

| Verification Suite | Result |
|---|---|
| Unit tests (`tests/unit`) | **208/208 passed** |
| Phase 6B–6J + targeted Q5/Q7/citation tests | **80/80 passed** |
| Regression suite (`tests/regression`) | **26/26 passed** |
| Live assessment (Q1–Q9, `gemini-3.5-flash-lite`) | **9/9 `SUPPORTED`** |
| Adversarial tests | **3/3 passed** |

## 11. Security

- **API key protection:** Credentials are loaded strictly from `.env` or environment variables; error messages and database URLs are redacted by `config.sanitize_connection_error()`.
- **`.env` exclusion:** `.gitignore` excludes `.env`, `.env.*` (except `.env.example`), `data/`, `uploads/`, `quarantine/`, `backups/`, `*.faiss`, `*.sql`, `*.dump`, `*.log`, and private document formats.
- **Malware scanning & quarantine:** Every extracted attachment is scanned fail-closed by Windows Defender (`MpCmdRun.exe`, `shell=False`). Non-`CLEAN` files are blocked and never opened by document parsers.
- **Evidence-grounded answers:** Retrieved content is wrapped in `<<<EVIDENCE_CONTENT>>>` tags and treated strictly as untrusted data; claims and calculations must match cited evidence.
- **Local deployment limitations:** The FastAPI and Streamlit servers do not ship with built-in user authentication, TLS termination, or rate limiting. Do not expose them directly to the public internet without adding authentication, HTTPS, and network controls.

## 12. Limitations

- **Windows Defender dependency:** `security.py` requires Windows with `MpCmdRun.exe` (intentional project requirement).
- **Gemini API quota and availability:** Free-tier keys are subject to daily request limits (`429 RESOURCE_EXHAUSTED`) and transient `503` errors. Note that `search.expand_query()` currently falls back to single-query retrieval on error rather than rotating keys.
- **Resource-intensive visual extraction:** OCR, Docling layout parsing, and matrix/diagram geometry on large scanned or complex PDFs are CPU-heavy on modest hardware.
- **Unseen-domain validation:** Although unit tests cover multiple synthetic domains, broader evaluation across additional real-world industries, languages, and layouts is recommended.
- **Deployment hardening:** Authentication, RBAC, TLS, structured audit log shipping, and container/service hardening are out of scope for this local deployment.

## 13. Future Improvements

- Add optional key rotation to `search.expand_query()` to mirror `answer.py` and `gemini_vision.py`.
- Add PostgreSQL unstemmed (`simple`) FTS indexing alongside English stemming for exact part numbers/SKUs.
- Add authentication, TLS, and rate limiting for multi-user network deployments.
- Add asynchronous background job queueing for large PDF ingestion so uploads do not block UI sessions.
- Expand evaluation datasets across additional non-financial business domains and languages.

## 14. Licence

No licence file is currently included in this repository. Before public redistribution or external reuse, confirm ownership and third-party dependency terms and add an explicit licence (for example, MIT or Apache-2.0) in a `LICENSE` file.
