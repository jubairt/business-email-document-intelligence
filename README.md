# Business Email & Document Intelligence System

An end-to-end Python Retrieval-Augmented Generation (RAG) application that ingests `.eml` business emails and multi-format attachments (**PDF, DOCX, XLSX, CSV, TXT, MD**), validates file signatures and scans attachments fail-closed with Windows Defender, extracts structured text/tables/visuals, stores chunks in PostgreSQL 16, indexes embeddings in FAISS CPU, and delivers cited, deterministically verified answers in Streamlit and FastAPI.

> **Architecture & Roadmap Docs:** See [architecture/ARCHITECTURE_DECISIONS.md](architecture/ARCHITECTURE_DECISIONS.md), [architecture/architecture_qa.md](architecture/architecture_qa.md), and [PHASE2_IMPLEMENTATION_ROADMAP.md](PHASE2_IMPLEMENTATION_ROADMAP.md).

---

## 1. Project Overview

This system turns incoming business emails (`.eml`) and complex PDF reports into an auditable question-answering knowledge base. Users upload an `.eml` email via a Streamlit interface (`app.py`) or query indexed documents via Streamlit or a FastAPI REST service (`main.py`), receiving structured answers grounded strictly in retrieved evidence with page- and email-level citations.

## 2. Problem It Solves

Real-world business workflows split critical instructions across multi-message email threads (where newer messages override earlier requests) and long, complex PDF attachments containing:
- Multi-column narrative text, footnotes, and multi-page financial statements
- Vector-outlined or scanned pages with no native PDF text layer
- Sideways rotated tables/charts whose PDF rotation metadata still reads `0`
- KPI infographics, bubble diagrams, flowcharts, and charts that flatten poorly in plain OCR

Standard "text-split + vector-only RAG" systems drop table headers, miss exact identifiers/acronyms, mix distinct accounting scopes (such as Core Department vs. Departmental Group), misread rotated tables, or hallucinate calculations and missing facts.

## 3. Key Features

- **Fail-Closed Multi-Format Intake & Validation (`email_processor.py`):** Parses MIME `.eml` headers, plain/HTML bodies (without duplicating named inline attachments), and attachments in **7 formats (`EML`, `PDF`, `DOCX`, `XLSX`, `CSV`, `TXT`, `MD`)** with `filetype` magic-byte signature verification, OOXML VBA macro blocking, `50 MB` per-attachment size cap, SHA-256 deduplication, and explicit `unsupported_attachments` reporting.
- **Mandatory Malware Scanning (`security.py`):** Scans every extracted attachment using Windows Defender CLI (`MpCmdRun.exe -ScanType 3 -DisableRemediation`) before any document parser opens it (`CLEAN`-only gate).
- **Multi-Format & Hybrid PDF Extraction (`document_processor.py`, `main.py`):**
  - **PDF:** Combines PyMuPDF (validation, 200 DPI PNG rendering, page profiling, native text/tables) with Docling + RapidOCR (ONNX Runtime CPU) for scanned pages (`< 30` native chars), plus offline 4-way orientation verification (`orientation_pilot.py`), region quality gating (`region_assessor.py`), and Gemini 2.5 Flash visual reconstruction (`gemini_vision.py`) used on `Financial.pdf`.
  - **DOCX, XLSX, CSV, TXT, MD:** Converts every format into a shared `canonical_page_v1` structure preserving Word reading order/tables, Excel multi-sheet names (`unit_type="sheet"`), CSV encodings/delimiters, and Markdown code fences/pipe tables.
- **Content-Aware Chunking (`stage10_v1`):** Routes elements into `text` (`<= 180` WordPieces via structure-aware recursive splitting), `table` (repeating titles, worksheet names, units, headers, and footnotes on 8-row groups), `visual` (charts, diagrams, infographics), and `unknown` chunks with deterministic `chk_...` IDs.
- **Dual-Store Architecture (PostgreSQL + FAISS):** Uses PostgreSQL 16 as the permanent source of truth (including GIN full-text search) and FAISS `IndexIDMap2(IndexFlatIP)` over CPU `all-MiniLM-L6-v2` embeddings with `<= 240`-WordPiece overlapping windows and incremental add/modify/delete sync.
- **Metadata-Aware Hybrid Retrieval:** Combines Gemini query expansion (max 3 variants), FAISS semantic search (`10` original + `5` expanded candidates), PostgreSQL FTS (`10` original + `5` expanded candidates with anchor + up to 25 phrase bigrams), Reciprocal Rank Fusion (`k=60`), regex metadata filtering/last-page lookup, and parent-child context expansion.
- **Deterministic Answer & Citation Validation:** Delegates arithmetic to Python `decimal.Decimal`, verifies numbers and label-value bindings against cited chunks, checks cross-source conflicts and table-alignment ambiguities, and assigns one of five confidence statuses: `SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONFLICTED`, `NOT_SUPPORTED`, or `INSUFFICIENT_EVIDENCE`.

## 4. Architecture and Workflow

```mermaid
flowchart TD
    EML["1. Upload .eml in Streamlit (app.py)"] --> PARSE["2. Parse headers, body & 6 attachment formats (email_processor.py)"]
    PARSE --> SCAN["3. Malware scan attachments (security.py -> MpCmdRun.exe)"]
    SCAN -- "CLEAN" --> EXT["4. Format-aware extraction into canonical units (main.py + document_processor.py)"]
    EXT --> CHK["5. Content-aware chunking (chunker.py)"]
    PARSE --> ECHK["5b. Email body & header chunks (main.py)"]
    CHK & ECHK --> PG["6. Transactional store + GIN FTS (database.py -> PostgreSQL 16)"]
    PG --> FAISS["7. Windowed MiniLM embeddings -> FAISS sync (search.py)"]

    Q["8. User Question (Streamlit top_k=5 or FastAPI POST /ask)"] --> HYB["9. Metadata intent + Gemini query expansion + RRF Hybrid Search (search.py)"]
    PG & FAISS --> HYB
    HYB --> CTX["10. Parent-child, table-header & email-thread context expansion (search.py)"]
    CTX --> GEM["11. Grounded Gemini 2.5 Flash JSON synthesis (answer.py)"]
    GEM --> VAL["12. Decimal math, claim/binding & conflict verification (answer.py)"]
    VAL --> OUT["13. Answer + Warnings + Grouped Citations + Optional Debug View (app.py)"]
```

> **Note:** On the 254-page reference report (`Financial.pdf`), an offline Stage 8 pipeline (`orientation_pilot.py`, `region_assessor.py`, `gemini_vision.py`, and Stage 9 consolidation in `document_processor.py`) was used prior to chunking. Live `.eml` uploads in `main.py` automatically run PyMuPDF (native digital pages) or `Docling + RapidOCR` (scanned `< 30`-char pages).

## 5. Technology Stack

| Layer | Technology |
|---|---|
| **Language & Runtime** | Python 3.10 (CPU-only, system Python) |
| **Email & Security** | Python `email` (`policy.default`), `hashlib` (SHA-256), Windows Defender CLI (`MpCmdRun.exe`) |
| **PDF, Office, Layout, OCR & CV** | `pymupdf`, `docling`, `rapidocr`, `onnxruntime`, `opencv-python`, `numpy`, `pillow`, `python-docx`, `openpyxl`, `filetype` |
| **Database & Keyword Search** | PostgreSQL 16 (`psycopg2-binary`), JSONB, `INTEGER[]`, GIN full-text search (`to_tsvector`) |
| **Embeddings & Vector Search** | `sentence-transformers==5.4.1` (`all-MiniLM-L6-v2`, 384-D), `transformers`, `tokenizers`, `faiss-cpu==1.16.1` |
| **LLM & Visual Understanding** | `google-genai` (`gemini-2.5-flash`) |
| **Backend API & Web UI** | `streamlit`, `fastapi==0.115.12`, `starlette==0.46.2`, `uvicorn`, `pydantic` |
| **Config & Telemetry** | `python-dotenv`, `psutil` |

## 6. Project Structure

```text
document-intelligence-system/
├── app.py                   # Streamlit UI (email upload, stage tracking, Q&A with fixed top_k=5, optional debug panel)
├── pages/
│   └── 1_Page_Level_Validation.py  # Streamlit Page-Level Extraction & Storage Validation Explorer
├── validation_dashboard_helpers.py # Read-only PostgreSQL/FAISS/artifact integrity helpers for validation UI
├── main.py                  # End-to-end orchestrator (process_email_file, ask_question) & FastAPI app (/health, /ask)
├── config.py                # Safe .env loading, path resolution & credential redaction
├── email_processor.py       # .eml MIME parser, body extractor & multi-format signature/macro/size validator
├── security.py              # Fail-closed Windows Defender (MpCmdRun.exe) scanner integration
├── document_processor.py    # PDF render/profile/Docling+RapidOCR/Stage 9 + DOCX/XLSX/CSV/TXT/MD extractors
├── orientation_pilot.py     # 4-way (0/90/180/270 deg) OpenCV + RapidOCR polarity orientation detection
├── region_assessor.py       # Layout region grouping & 7-dimension quality gate (ACCEPT/GEMINI_REQUIRED/HUMAN_REVIEW)
├── gemini_vision.py         # Multi-key Gemini Vision extractor with 503 retry & stop-on-429 policy
├── matrix_geometry.py       # OpenCV geometric bar, gridline & legend swatch verification for colour-coded matrices
├── diagram_extractor.py     # Deterministic diagram, hierarchy, connector, icon & timeline geometry extraction
├── chunker.py               # Stage 10 structure-aware chunking (Text, Table, Visual, Unknown)
├── database.py              # PostgreSQL schema init, atomic upserts, GIN FTS & batch context queries
├── search.py                # MiniLM embeddings, FAISS IndexIDMap2 sync, metadata intent, query expansion, RRF & context expansion
├── answer.py                # Evidence bundling, Gemini grounded QA, Decimal math, claim/conflict validator & citation formatting
├── tests/                   # Structured unittest suite (unit/, integration/, regression/)
├── verify_stage2.py         # Stage 2 EML extraction & SHA-256 verification script
├── requirements.txt         # Verified Python runtime dependencies
├── .env.example             # Sample environment configuration (no real secrets)
└── .gitignore               # Excludes .env, data/, caches, virtualenvs & logs
```

## 7. System Requirements

- **OS:** Windows 10 / Windows 11 (required for `MpCmdRun.exe` Windows Defender integration in `security.py`)
- **Python:** Python 3.10
- **Database:** PostgreSQL 16 (running locally or accessible over TCP)
- **Hardware Tested:** Intel i5 CPU, 8 GB RAM, SSD (no GPU or Docker required)
- **API Access:** Google Gemini API key (`gemini-2.5-flash`)

## 8. Installation Instructions

1. Clone the repository and navigate to the project directory:
   ```powershell
   git clone <your-repo-url>
   cd document-intelligence-system
   ```
2. Install the verified dependencies using Python 3.10:
   ```powershell
   python -m pip install -r requirements.txt
   ```
3. *(Optional)* Create your local environment file from the template:
   ```powershell
   Copy-Item .env.example .env
   ```

## 9. PostgreSQL Configuration

1. Ensure PostgreSQL 16 is installed and running on `localhost:5432`.
2. Set `DATABASE_URL` in `.env` with your real username, password, host, port, and database name (default database name expected in `.env.example` is `document_intelligence`):
   ```ini
   DATABASE_URL=postgresql://postgres:YOUR_PASSWORD@localhost:5432/document_intelligence
   ```
   > **Note:** `database.ensure_database_exists()` will automatically create the target database if it does not yet exist (provided the configured user has `CREATEDB` rights), and `database.initialize_schema()` creates the `documents` and `chunks` tables plus all 8 B-tree/GIN indexes.
3. Initialize the schema manually (optional, also runs automatically during ingestion):
   ```powershell
   python database.py --init-only
   ```

## 10. Environment Variables

Variables read by `config.py` and `gemini_vision.py`:

| Variable | Required | Default / Behaviour | Description |
|---|---|---|---|
| `DATABASE_URL` | **Yes** | *(none)* | PostgreSQL connection URI (passwords redacted automatically in errors) |
| `GEMINI_API_KEY_1` | **Yes*** | Falls back to `GEMINI_API_KEY` | Primary Gemini API credential (`KEY_1`) |
| `GEMINI_API_KEY_2` | No | *(unset)* | Optional secondary Gemini key (`KEY_2`, explicit use only) |
| `GEMINI_API_KEY_3` | No | *(unset)* | Optional tertiary Gemini key (`KEY_3`, explicit use only) |
| `GEMINI_API_KEY` | No* | *(unset)* | Fallback key for `KEY_1` if `GEMINI_API_KEY_1` is not set |
| `DATA_DIR` | No | `./data` | Base directory for uploads, extracted pages, chunks & vector index |
| `REFERENCE_DOCS_DIR` | No | `../reference_docs` | Reference fixtures folder used by `verify_stage2.py` |
| `VECTOR_INDEX_DIR` | No | `<DATA_DIR>/vector_index` | Directory storing `chunks.faiss`, `faiss_mapping.json` & `index_manifest.json` |
| `EMBEDDING_MODEL` | No | `sentence-transformers/all-MiniLM-L6-v2` | Local HuggingFace SentenceTransformer model name |
| `EMBEDDING_DIMENSION` | No | `384` | Vector dimensionality matching the embedding model |
| `DEFENDER_PATH` | No | Auto-detected | Optional override path to Windows Defender `MpCmdRun.exe` |

*\*Either `GEMINI_API_KEY_1` or `GEMINI_API_KEY` must be configured in `.env` for Gemini query expansion and Q&A.*

## 11. Windows Defender Requirement

`security.py` requires **Windows Defender CLI (`MpCmdRun.exe`)** to scan incoming email attachments before extraction:
- By default, `find_windows_defender()` scans `C:\ProgramData\Microsoft\Windows Defender\Platform\<highest-version>\MpCmdRun.exe` (falling back to `CurrentVersion` or `C:\Program Files\Windows Defender\MpCmdRun.exe`).
- Every file is scanned with `-Scan -ScanType 3 -File <path> -DisableRemediation` (`shell=False`) so threats are never silently deleted without audit logging.
- Scanning is **fail-closed**: if Defender is missing, times out (`120s`), returns an error, or fails to output `"Scan finished."` + `"found no threats."`, the attachment is blocked (`safe_to_process=False`).

## 12. How to Run the Application

### Launch the Streamlit Web UI (Recommended)
```powershell
python -m streamlit run app.py --server.port 8501 --server.headless true
```
Open **http://localhost:8501** in your browser to:
1. Upload a `.eml` file and click **Process Email** (runs scan -> extract -> chunk -> PostgreSQL -> FAISS sync).
2. View per-stage processing statuses and attachment metadata.
3. Ask questions (fixed `top_k=5`) and inspect confidence status banners, limitations/warnings, grouped sources, and optional developer debug evidence.

### Launch the FastAPI Backend Server (Optional)
```powershell
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### Run Question Answering via CLI
```powershell
python answer.py --question "What is the reporting scope in the latest email?" --top-k 5 --key KEY_1
```

## 13. API Usage

When running `uvicorn main:app --host 127.0.0.1 --port 8000`, two endpoints are available:

- **`GET /health`** — Checks PostgreSQL config readiness and cached FAISS index counters (without exposing secrets):
  ```powershell
  curl http://127.0.0.1:8000/health
  ```
- **`POST /ask`** — Runs metadata-aware hybrid retrieval, parent-child context expansion, and grounded Gemini QA (`top_k` allowed `1..20`, default `5`):
  ```powershell
  Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/ask" `
    -ContentType "application/json" `
    -Body '{"question": "What was Group total assets at 31 March 2025?", "top_k": 5}'
  ```
  Returns JSON with `answer`, `citations`, `grouped_citations`, `confidence_status`, `limitations`, `retrieved_chunks`, and `generation_metadata`.

## 14. Testing

Run the unit and unseen-document generalisation suite (`unittest`):
```powershell
python -m unittest discover -s tests/unit -p "test_*.py" -v
```

Run the reference-document & phase regression suite (`unittest`):
```powershell
python -m unittest discover -s tests/regression -p "test_*.py" -v
```

Run the DB-free `pytest`-style integration tests (`test_table_row_disambiguation.py` and `test_table_row_hybrid_retrieval.py` use `pytest` functions rather than `unittest.TestCase`):
```powershell
pytest tests/integration/test_table_row_disambiguation.py tests/integration/test_table_row_hybrid_retrieval.py -v
```

Verify individual modules safely:
```powershell
# Stage 2: EML parsing, attachment extraction & SHA-256 check (requires reference_docs fixtures)
python verify_stage2.py

# Stage 3: Windows Defender CLI & simulated scan classification tests
python security.py

# Stage 8A.6: Simulated Gemini 503 retry & 429 quota-stop tests (uses mock client)
python -c "from tests.stage_validators import run_simulated_error_tests; assert run_simulated_error_tests()"
```
Pipeline validation commands (note: `--validate` commands below verify and update PostgreSQL, `data/chunks/`, or `data/vector_index/` from local artifacts):
```powershell
python chunker.py --validate
python database.py --validate
python search.py --validate
```

## 15. Known Limitations & Planned Phase 2 Improvements

- **Live Uploaded PDFs vs Batch Pipeline:** Live `.eml` PDF uploads in `main.py` run PyMuPDF (native digital pages) or Docling + RapidOCR (scanned `< 30`-char pages) and support optional runtime Vision (`ENABLE_RUNTIME_VISION=true`, `MAX_VISION_CALLS_PER_DOC=5`, disabled by default) with `matrix_geometry.py` refinement for collapsed matrices.
- **Unsupported Formats:** Images (`.png`, `.jpg`), archives (`.zip`), legacy binary Office files (`.xls`, `.doc`), `.pptx`, `.msg`, macro-enabled Office files (`.docm`, `.xlsm`), and executables are blocked/skipped and explicitly reported in `unsupported_attachments`.
- **Retrieval & Verification Scope:** PostgreSQL FTS uses `'english'` stemming only (no unstemmed `'simple'` FTS index for SKUs/codes yet), cross-encoder reranking is not implemented yet, `calculate_with_decimal()` supports `sum`, `difference`, and `percentage_change` (not ratios/averages), and un-cached Excel formulas appear as formula text.
- **Windows Host Dependency:** `security.py` requires Windows Defender CLI (`MpCmdRun.exe`) on Windows hosts.
- **Roadmap:** See [PHASE2_IMPLEMENTATION_ROADMAP.md](PHASE2_IMPLEMENTATION_ROADMAP.md) for the planned Phase 2 milestones (M1–M4).
