# AI-Powered Business Email and Document Intelligence System — Complete Project & Architecture Guide

> **Purpose of this guide:** This document explains every part of the **Document Intelligence System** (`document-intelligence-system/`) in plain, beginner-friendly English so you can understand how the code works end-to-end and explain or defend every design choice in technical interviews.
>
> Every file path, function name, database column, status value, and test figure in this guide was verified directly against the source code and validation artifacts in this workspace.

---

## Section 1: Project Overview

### What Is This Project?
The **AI-Powered Business Email and Document Intelligence System** is an end-to-end Retrieval-Augmented Generation (RAG) application built in Python. It ingests `.eml` business emails and their `.pdf` attachments, scans attachments for malware, extracts text, tables, and visual charts/infographics, stores structured records in PostgreSQL, indexes searchable vector embeddings in FAISS, and answers user questions through a Streamlit web interface (or FastAPI REST API) using Google Gemini with strict fact checking and source citations.

### What Problem Does It Solve?
In real companies, important business decisions rarely live in a single clean text file. Instructions arrive in multi-message email threads (where a newer email overrides an earlier instruction), while supporting data lives inside long, messy PDFs containing:
- Multi-column narrative text
- Multi-page financial tables with negative numbers in parentheses like `(171,930)` and units in headers/titles like `(in £000's)`
- Scanned or vector-outlined pages with no native text layer (`Financial.pdf` has 254 vector-heavy pages where `has_native_text=False`)
- Full-page rotated tables and charts (`rotation_metadata=0` in the PDF even though the page was visually rotated 90°!)
- Charts, bubble diagrams, flowcharts, and KPI infographics whose numbers lose their meaning if flattened into plain text

A naive "read PDF text -> dump into an LLM" pipeline breaks on these documents: it reads rotated tables sideways, drops numbers inside charts, mixes Core figures with Group figures, confuses estimates with actuals, or guesses answers when evidence is missing.

### Why Is It Useful in a Real Business Environment?
- **Auditability:** Every claim in an answer links back to an exact file, physical PDF page number, section, or email header/date (`Message-ID` when disambiguating collisions).
- **Safety:** Incoming attachments are hashed (SHA-256) and scanned by Windows Defender (`MpCmdRun.exe -DisableRemediation`) *before* any parser touches them.
- **No Silent Hallucinations:** Answers are checked deterministically against retrieved evidence in Python. Missing evidence produces `INSUFFICIENT_EVIDENCE`, and contradicting numbers trigger `CONFLICTED` instead of guessing.
- **Incremental Growth:** Uploading a new `.eml` adds its email and PDF chunks to PostgreSQL and FAISS without overwriting or rebuilding earlier documents.

### A Simple Real-World Example (From This Project)
In `reference_docs/Financial_Review_Incoming_Email.eml`, a Finance Review Lead sends an email on **3 December 2026** attaching `Financial.pdf` (the 254-page HM Treasury Annual Report and Accounts 2024-25). Inside the quoted thread:
1. On **1 December 2026**, the lead asked for an initial review using **Core Department and Agencies** figures.
2. On **3 December 2026**, the lead withdrew that request and instructed the team to use **Departmental Group** figures and **restated 2023-24 comparatives**, set an internal deadline (**8 December 2026, 16:00 IST**), noted that no signed approval exists yet, and asked nine detailed questions (**Q1–Q9**) spanning the email thread, KPI infographics (page 7), financial statements (pages 143–144), a rotated outturn table (page 109), the auditor's report (pages 126–128), and the final correspondence page (page 254).

The system processes both the email thread and the 254-page attachment so a user can ask any of those questions and receive a structured, citation-backed answer.

---

## Section 2: Complete System Architecture

### Overall Architecture Summary
The system is organized as a **flat, modular Python pipeline** divided into two main phases:
1. **Ingestion & Indexing Pipeline** (turn raw `.eml` + `.pdf` files into validated, chunked, searchable records in PostgreSQL and FAISS).
2. **Question-Answering (RAG) Pipeline** (turn a user question into metadata-aware hybrid search, parent-child context expansion, grounded Gemini generation, deterministic verification, and formatted UI display).

> **Important Distinction (Batch Visual Pipeline vs. Live App Upload):**
> The 254-page reference PDF (`data/Financial.pdf`) went through an offline, multi-stage visual recovery pipeline (`document_processor.py`, `orientation_pilot.py`, `region_assessor.py`, `gemini_vision.py`) before Stage 9 consolidation and Stage 10 chunking. In contrast, when a user uploads a new `.eml` in Streamlit (`app.py` -> `main.process_uploaded_email_bytes()`), `main.py` runs EML parsing, Defender scanning, PyMuPDF profiling, native PyMuPDF extraction for born-digital pages or `Docling + RapidOCR` for scanned pages, Stage 10 chunking, PostgreSQL storage, and incremental FAISS synchronization automatically in one pass.

### Complete End-to-End Architecture Flowchart

```mermaid
flowchart TD
    subgraph INGESTION["Phase A: Email & Document Ingestion"]
        EML["Incoming .eml File"] --> EP["email_processor.process_eml()\nParse headers, thread, body, PDFs & SHA-256"]
        EP --> DEDUP{"database.find_document_by_source_hash()\nAlready in PostgreSQL?"}
        DEDUP -- "Yes" --> SKIP["Status: DUPLICATE_SKIPPED"]
        DEDUP -- "No" --> SEC["security.scan_file()\nWindows Defender MpCmdRun.exe"]
        SEC -- "Not CLEAN" --> BLOCK["Reject or Block Attachment"]
        SEC -- "CLEAN" --> PROF["document_processor.validate_pdf()\nrender_pdf_pages() and profile_pdf()"]
        PROF --> SPLIT{"Native text >= 30 chars?"}
        SPLIT -- "Yes (Live upload)" --> NATIVE["PyMuPDF text and find_tables()"]
        SPLIT -- "No (Scanned or Vector-heavy)" --> DOC["document_processor.extract_pages_with_docling()\nDocling + RapidOCR + visual recovery"]
        DOC -. "Offline Stage 8 Visual Pipeline\n(Financial.pdf 254 pages)" .-> VIS["orientation_pilot.py (4-way rotation)\nregion_assessor.py (GEMINI_REQUIRED)\ngemini_vision.py (page/crop JSON sidecars)\nconsolidate_canonical_dataset()"]
        NATIVE --> CHK["chunker.chunk_single_page()\nText + Table + Visual chunks"]
        DOC --> CHK
        VIS --> CHK
        EP --> EMLCHK["main._build_email_doc_and_chunks()\nEmail body + metadata chunks"]
        CHK --> PG["database.ingest_document_chunks()\nPostgreSQL 16 (Source of Truth + FTS GIN)"]
        EMLCHK --> PG
        PG --> EMB["search.sync_faiss_index()\nSplit >240 WP windows + all-MiniLM-L6-v2"]
        EMB --> FAISS[("FAISS Index\nchunks.faiss + faiss_mapping.json")]
    end

    subgraph QA["Phase B: Question Answering (RAG)"]
        USER["User Question in Streamlit (app.py)\nor POST /ask (main.py FastAPI)"] --> INTENT["search.parse_metadata_intent()\nHard filters & soft preferences (no LLM)"]
        USER --> QEXP["search.expand_query()\nGemini generates up to 3 concise queries"]
        INTENT --> HYB["search.search_hybrid()\nOriginal: 10 FAISS + 10 FTS\nExpanded: 5 FAISS + 5 FTS each"]
        QEXP --> HYB
        FAISS --> HYB
        PG --> HYB
        HYB --> RRF["Reciprocal Rank Fusion (k=60)\n+ Metadata boost & Final-page lookup"]
        RRF --> CTX["search.expand_retrieved_context()\nParent/sibling, table headers, email threads"]
        CTX --> BUNDLE["answer.prepare_evidence_bundle()\nE1..En tags, 36,000 char budget"]
        BUNDLE --> GEM["Gemini 2.5 Flash\nbuild_grounded_qa_prompt() -> Strict JSON"]
        GEM --> VAL["answer.validate_and_build_response()\nCheck numbers, label bindings, Decimal math,\nconsistency conflicts & confidence status"]
        VAL --> UI["Streamlit Display\nAnswer + Warnings + Grouped Sources\n+ Optional Developer Debug Evidence"]
    end
```

### Major Components & How They Communicate
- **UI & API Entry Layer (`app.py`, `main.py`):** Streamlit (`app.py`) imports `main` directly in-process (it does *not* call FastAPI over HTTP) to upload `.eml` bytes or ask questions with fixed `top_k=5`. Separately, `main.py` also builds a FastAPI app (`create_fastapi_app()`) with `/health` and `POST /ask` endpoints.
- **Intake & Security (`email_processor.py`, `security.py`):** Python's `email` module decodes MIME email parts and saves PDFs to an upload-isolated folder (`data/uploads/<sha256[:16]>/attachments/`). `security.py` invokes `MpCmdRun.exe` via `subprocess.run(..., shell=False)` and blocks anything without an explicit `"scan finished."` and `"found no threats."` confirmation.
- **PDF Extraction & Visual Understanding (`document_processor.py`, `orientation_pilot.py`, `region_assessor.py`, `gemini_vision.py`):** Renders pages with PyMuPDF (`200 DPI` PNGs), extracts layout/tables locally via Docling + RapidOCR (ONNX Runtime CPU), fixes rotated pages (`orientation_pilot.py`), groups layout regions (`region_assessor.py`), and calls `gemini-2.5-flash` (`gemini_vision.py`) on visual regions/pages to build structured JSON sidecars.
- **Chunking & Storage (`chunker.py`, `database.py`, `config.py`):** Converts pages and emails into content-aware chunks (`text`, `table`, `visual`, `unknown`), validates every chunk, and writes them transactionally into PostgreSQL `documents` and `chunks` tables.
- **Search & Retrieval (`search.py`):** Embeds `<= 240`-WordPiece windows locally on CPU using `all-MiniLM-L6-v2`, maintains a deterministic `IndexIDMap2(IndexFlatIP)` FAISS index synced with PostgreSQL, parses query metadata intent, calls Gemini for query expansion, combines FAISS + PostgreSQL FTS via RRF, and expands parent-child context.
- **Grounded Generation & Verification (`answer.py`):** Formats evidence items `E1..En`, prompts Gemini (`temperature=0.0`, JSON output), executes requested math in Python `Decimal`, verifies numbers and label-value bindings against source chunks, checks cross-source numeric conflicts, assigns confidence status, and renders deduplicated Markdown and grouped citations.

---

## Section 3: Project Folder Structure

### Workspace & Important Directories

```text
email automation project/
├── project-guidelines.md                   # High-level rules (system Python, Decimal math, 8 GB RAM limits)
├── reference_docs/                         # Original test inputs (Financial.pdf, Financial_Review_Incoming_Email.eml, Requirements.pdf)
└── document-intelligence-system/           # Project root (Git repo)
    ├── PROJECT_ARCHITECTURE_GUIDE.md       # This documentation file
    ├── README.md                           # Short module overview
    ├── requirements.txt                    # Python dependency list
    ├── .env / .env.example / .gitignore    # Secrets (PostgreSQL URL, Gemini keys, Defender path)
    ├── app.py                              # Streamlit web UI
    ├── main.py                             # Pipeline orchestrator + FastAPI backend (/health, /ask)
    ├── config.py                           # Safe .env loading & credential redaction
    ├── email_processor.py                  # .eml MIME parser & SHA-256 attachment extractor
    ├── security.py                         # Windows Defender CLI wrapper
    ├── document_processor.py               # PDF render, profile, Docling+RapidOCR, Stage 9 canonical consolidation
    ├── orientation_pilot.py                # 4-way (0/90/180/270 deg) CV + RapidOCR polarity orientation detection
    ├── region_assessor.py                  # Region segmentation & 7-dimension quality assessment (ACCEPT/GEMINI_REQUIRED/HUMAN_REVIEW)
    ├── gemini_vision.py                    # Multi-key Gemini Vision extractor with 503 retry & 429 stop
    ├── chunker.py                          # Stage 10 content-aware chunking (Text, Table, Visual, Unknown)
    ├── database.py                         # PostgreSQL schema, atomic upserts, FTS search, batch context fetch
    ├── search.py                           # MiniLM embeddings, FAISS sync, metadata intent, query expansion, RRF, context expansion
    ├── answer.py                           # Grounded QA prompt, Decimal math, claim/conflict validator, citation formatter
    ├── verify_stage2.py                    # Stage 2 EML extraction & SHA-256 verification script
    └── data/
        ├── Financial.pdf                   # Reference 254-page PDF
        ├── rendered_pages/                 # 254 PNGs (200 DPI) + manifest.json
        ├── extracted_pages/                # Per-page Stage 5-7 Docling+RapidOCR JSON & Markdown outputs
        ├── visual_reconstructions/         # Stage 8 visual graphs, orientation fixes, region assessments, Gemini sidecars
        ├── canonical_dataset/              # Stage 9 consolidated 254 page JSONs + stage9_validation_report.json
        ├── chunks/                         # Stage 10 all_chunks.json (1,430 chunks), pages/, source_to_chunk_index.json
        ├── vector_index/                   # FAISS chunks.faiss, faiss_mapping.json, index_manifest.json, _previous_valid/
        ├── uploads/                        # Isolated per-upload folders keyed by email SHA-256[:16]
        └── *_report.json                   # Stage 5-7 extraction & profiling reports
```

### Python Module Responsibilities & Dependencies

| File | Primary Responsibility | Calls / Depends On | Called By |
| :--- | :--- | :--- | :--- |
| `config.py` | Loads `.env` paths/DB URL/model config; redacts passwords in errors (`sanitize_connection_error`) | `dotenv_values`, `os.environ` | `database.py`, `search.py`, `main.py` |
| `email_processor.py` | Parses `.eml` MIME trees, decodes bodies/attachments, validates `%PDF` header, computes SHA-256 | Python stdlib `email`, `hashlib` | `main.py`, `verify_stage2.py` |
| `security.py` | Finds `MpCmdRun.exe` dynamically, runs Defender `-ScanType 3 -DisableRemediation`, classifies result conservatively | `subprocess`, PowerShell (for version lookup) | `main.py` |
| `document_processor.py` | Validates/renders/profiles PDFs (PyMuPDF), runs Docling+RapidOCR, verifies table sums with `Decimal`, consolidates canonical dataset | `pymupdf`, `docling`, `rapidocr`, `onnxruntime`, `cv2`, `psutil` | `main.py`, CLI (`--consolidate`, etc.) |
| `orientation_pilot.py` | Evaluates 0°, 90°, 180°, 270° clockwise using OpenCV signals + horizontal RapidOCR box polarity; transforms bounding boxes | `cv2`, `numpy`, `rapidocr` | Offline Stage 8A scripts |
| `region_assessor.py` | Groups page items into parent regions (`infographic`, `chart`, `bubble_diagram`, `flowchart`, `kpi_panel`, `table`, `narrative`), runs 7 quality checks | `pymupdf` | Offline Stage 8A scripts |
| `gemini_vision.py` | Loads `KEY_1..KEY_3` safely, sends PNGs/prompts to `gemini-2.5-flash`, retries 503s, halts on 429, saves atomic sidecars | `google-genai`, `PIL.Image`, `dotenv_values` | `search.py`, `answer.py`, `main.py`, Stage 8B/8E scripts |
| `chunker.py` | Splits canonical pages into `text`, `table`, `visual`, and `unknown` chunks (`<= 180` WordPieces for text) with deterministic `chk_...` IDs | `tokenizers` (cached HuggingFace MiniLM tokenizer), `psutil` | `main.py`, CLI (`--validate`) |
| `database.py` | Creates DB/tables/GIN indexes, validates & upserts docs/chunks, runs PostgreSQL FTS with phrase bigrams, fetches batch context & catalog | `config.py`, `psycopg2`, `psutil` | `main.py`, `search.py`, CLI (`--validate`) |
| `search.py` | Encodes text on CPU (`all-MiniLM-L6-v2`), builds/syncs FAISS `IndexIDMap2`, parses metadata intent, runs Gemini query expansion, fuses RRF, expands context | `config.py`, `database.py`, `gemini_vision.py`, `faiss`, `sentence-transformers`, `numpy`, `google-genai` | `answer.py`, `main.py`, CLI |
| `answer.py` | Builds `E1..En` evidence bundle, prompts Gemini QA, calculates `Decimal` math, verifies claims/bindings/conflicts, formats Markdown & grouped citations | `search.py`, `gemini_vision.py`, `google-genai` | `main.py`, CLI (`--question`) |
| `main.py` | Orchestrates live `.eml` ingestion (`process_email_file`), exposes `ask_question()`, and defines FastAPI `/health` and `/ask` endpoints | `answer`, `chunker`, `config`, `database`, `document_processor`, `email_processor`, `gemini_vision`, `search`, `security`, `fastapi` | `app.py`, ASGI servers |
| `app.py` | Streamlit web interface for uploading `.eml` files, monitoring pipeline stage status, asking questions (`top_k=5`), and toggling developer debug view | `main`, `streamlit` | User via `streamlit run app.py` |
| `verify_stage2.py` | Automated test checking EML metadata/body extraction, byte-for-byte & SHA-256 PDF match, and missing file handling | `email_processor` | Manual/test CLI |

---

## Section 4: Complete End-to-End Workflow (Stages 1 to 21)

Below is the exact execution order from receiving an email to rendering a verified answer in Streamlit. Steps 6–7 include both the live upload behavior and the deeper offline Stage 8 pipeline that produced the canonical dataset for `Financial.pdf`.

### Stage 1: Receiving the Original EML Email
- **What happens:** The user uploads an `.eml` file in Streamlit (`app.py`), or passes a path on disk to `main.process_email_file()`. Streamlit wraps raw bytes into an upload workspace named after the first 16 hex characters of the file's SHA-256 hash (`data/uploads/<sha256[:16]>/<safe_name>.eml`).
- **Why it is necessary:** Isolating each upload by content hash guarantees that uploading a new email never overwrites earlier emails, attachments, or reference outputs.
- **Technology:** Python `pathlib`, `hashlib.sha256`, Streamlit `st.file_uploader`.
- **Implementation:** `app.py` (lines 14–24) -> `main.process_uploaded_email_bytes()` (`main.py:669`) -> `main.process_email_file()` (`main.py:417`).
- **Input:** Raw uploaded `.eml` bytes and filename (or file path).
- **Output:** Saved `.eml` file on disk inside `data/uploads/<sha16>/` and initialized PostgreSQL schema (`database.ensure_database_exists()`, `database.initialize_schema()`).

### Stage 2: Parsing Email Headers, Body, and Conversation History
- **What happens:** The `.eml` binary stream is parsed using Python's modern MIME parser (`email.policy.default`). It extracts headers (`Subject`, `From`, `To`, `Cc`, `Date`, `Message-ID`, `In-Reply-To`, `References`) and walks all MIME parts to collect `text/plain` and `text/html` bodies (falling back to `_SimpleHTMLTextParser` in `main.py` if only HTML exists), while preserving quoted historical replies inside the message body. It also queries PostgreSQL by exact email SHA-256 to skip duplicate uploads (`DUPLICATE_SKIPPED`).
- **Why it is necessary:** Business instructions frequently change over an email thread. Preserving `Message-ID`, `In-Reply-To`, `References`, and full quoted history lets downstream retrieval link threads and detect superseded instructions without guessing.
- **Technology:** Python standard library `email`, `email.policy.default`, `html.parser.HTMLParser`.
- **Implementation:** `email_processor.process_eml()` (`email_processor.py:169`), `email_processor.extract_email_bodies()` (`email_processor.py:53`), `database.find_document_by_source_hash()` (`database.py:317`).
- **Input:** `.eml` file path.
- **Output:** Structured dictionary containing `eml_sha256`, `metadata`, `body` (`plain_text`, `html`), and attachment descriptors.

### Stage 3: Extracting PDF Attachments
- **What happens:** `extract_pdf_attachments()` walks every non-multipart MIME part, identifies PDFs by MIME type (`application/pdf`) or filename (`.pdf`), sanitizes the filename (`make_safe_filename()`), verifies the decoded payload is non-empty and starts with PDF magic bytes (`b"%PDF"`), writes it to a non-colliding path (`get_unique_path()`), and computes its SHA-256 hash.
- **Why it is necessary:** Prevents path-traversal attacks in malicious filenames (e.g., `../../evil.pdf`), rejects disguised non-PDF payloads, and establishes an exact cryptographic hash for every attachment before processing.
- **Technology:** Python `email`, `re`, `os.path.basename`, `hashlib`.
- **Implementation:** `email_processor.extract_pdf_attachments()` (`email_processor.py:91`).
- **Input:** Parsed `email.message.EmailMessage` object and `attachments/` directory.
- **Output:** Saved `.pdf` file(s) and metadata dicts (`original_filename`, `saved_filename`, `saved_path`, `size_bytes`, `sha256`).

### Stage 4: Malware Scanning and Secure File Handling
- **What happens:** Every extracted attachment is scanned by Windows Defender (`MpCmdRun.exe -Scan -ScanType 3 -File <path> -DisableRemediation`) via `subprocess.run(..., shell=False)` with a 120-second timeout. Output is interpreted conservatively: only `return_code == 0` **plus** explicit `"scan finished."` and `"found no threats."` strings yield `STATUS_CLEAN`. Any error, threat, missing confirmation, or timeout blocks the file.
- **Why it is necessary:** Untrusted email attachments can carry malware or exploit payloads. Blocking unsafe files *before* PyMuPDF or Docling parses them protects the host, while `-DisableRemediation` preserves evidence without Defender silently deleting test fixtures.
- **Technology:** Windows Defender CLI (`MpCmdRun.exe`), Python `subprocess`.
- **Implementation:** `security.scan_file()` (`security.py:134`), `security.interpret_scan_result()` (`security.py:96`), `security.is_safe_to_process()` (`security.py:129`).
- **Input:** Saved attachment file path.
- **Output:** Scan report dict (`status`: `CLEAN` | `THREAT_DETECTED` | `SCAN_FAILED` | `INCONCLUSIVE`, `safe_to_process`: `bool`, `sha256`, `defender_version`).

### Stage 5: PDF Page Processing and Extraction
- **What happens:** Safe PDFs are validated (`validate_pdf()` checks existence, encryption, page count), rendered page-by-page to 200 DPI PNGs (`render_pdf_pages()`), and profiled (`profile_pdf()`) using PyMuPDF to count native text characters, fonts, embedded images, and vector drawings per page.
  - **On live uploads (`main.py`):** Pages with `has_native_text=True` and `>= 30` native characters use fast born-digital PyMuPDF extraction (`page.get_text("text")` and `page.find_tables()`). Pages with `< 30` characters are routed to `extract_pages_with_docling()`.
  - **On `Financial.pdf` (offline batch):** All 254 pages were vector-outlined (`has_native_text=False`, `drawing_count > 0`), so all 254 pages were processed page-by-page through Docling + RapidOCR (ONNX Runtime CPU, 4 threads) with `gc.collect()` after each page and atomic `.tmp` + `os.replace()` JSON writes for crash-safe `--resume`.
- **Why it is necessary:** Rendering 1 page at a time keeps peak RAM low (~1 GB RSS max during full 254-page extraction on an 8 GB laptop) and handles both digital and scanned/vectorized PDFs accurately.
- **Technology:** PyMuPDF (`pymupdf`), Docling (`DocumentConverter`, `TableFormer`), RapidOCR (`onnxruntime` CPU backend).
- **Implementation:** `document_processor.validate_pdf()`, `render_pdf_pages()`, `profile_pdf()`, `extract_pages_with_docling()` (`document_processor.py:38–496, 1814`); `main._extract_pdf_attachment_to_chunks()` (`main.py:284`).
- **Input:** Validated `.pdf` file path.
- **Output:** Rendered PNGs (`page_XXX.png`), `manifest.json`, `pdf_profile_report.json`, and per-page extraction JSON/Markdown records (`raw_markdown`, `tables_data`, `table_signatures`).

### Stage 6: OCR and Visual Extraction for Difficult Pages, Charts, and Rotated Tables
- **What happens:** Several specialized recovery layers handle layouts where standard Docling text/table parsing struggles:
  1. **Infographic/Visual Fallback OCR (`recover_infographic_text()`):** When Docling emits `<!-- image -->` or `< 150` Markdown chars, RapidOCR extracts individual word boxes, rotates vertically tall tokens (`h > w * 1.4`) 90° clockwise to re-read vertical x-axis labels (`_reocr_vertical_token()`), clusters nearby boxes, and uses OpenCV (`extract_visual_diagram_metadata()`) to detect colored dots/markers and vertical connector lines.
  2. **4-Way Full-Page Orientation Correction (`orientation_pilot.py`):** Evaluates 0°, 90°, 180°, and 270° clockwise on original PNGs using OpenCV line-direction variance plus RapidOCR horizontal readable-word polarity (`score_candidate_polarity()`, `verify_page_orientation_independently()`) without trusting broken PDF rotation metadata. Generates separate `page_XXX_upright.png` images for 17 rotated pages in `Financial.pdf` and transforms bounding boxes cleanly.
  3. **Targeted Gemini Vision Reconstruction (`gemini_vision.py`):** In the offline Stage 8B / 8E workflow, upright full pages or tightly cropped visual regions (charts, treemaps, bubble diagrams, flowcharts, rotated summary tables like page 109) are sent to `gemini-2.5-flash` at `temperature=0.0` to return strict JSON (`visual_elements`, `tables`, `relationships`, `uncertain_items`) saved as sidecars.
- **Why it is necessary:** Flat OCR scrambles two-column KPI cards, drops values inside charts/treemaps (`<!-- image -->`), reads sideways tables as garbage, and cannot trace curved arrows or color-coded legends.
- **Technology:** RapidOCR, OpenCV (`cv2`), NumPy, Pillow (`PIL.Image`), Google Gemini 2.5 Flash (`google-genai`).
- **Implementation:** `document_processor.recover_infographic_text()`, `extract_visual_diagram_metadata()`, `orientation_pilot.verify_page_orientation_independently()`, `gemini_vision.extract_visual_page()`.
- **Input:** Rendered or upright-corrected PNG images (or region crops).
- **Output:** `visual_items`, `visual_diagram_metadata`, upright PNGs, and `page_XXX_gemini.json` / `pXXX_rXX_gemini.json` sidecars.

### Stage 7: Extracted Content and Quality Assessment
- **What happens:**
  1. **Financial Table Verification (`verify_table_financial_numbers()`):** Parses table cells using Python `Decimal` (converting `(1,234)` to `-1234`, flagging garbled tokens like `"L61'6"` or CJK `'一'`), classifies rows as `ordinary_data`, `subtotal`, `cumulative_total`, or `non_additive`, checks vertical column sums, and assigns page statuses: `COMPLETE`, `PARTIAL`, `NEEDS_REVIEW`, or `FAILED`.
  2. **Region-Level Quality Assessment (`region_assessor.py`):** Groups visual/text items into parent regions (`infographic`, `chart`, `bubble_diagram`, `flowchart`, `kpi_panel`, `table`, `narrative`), evaluates 7 quality dimensions (`text_extraction_quality`, `text_completeness`, `reading_order_quality`, `table_structure_quality`, `numeric_extraction_quality`, `visual_relationship_completeness`, `layout_and_spatial_interpretation`), and decides `ACCEPT`, `GEMINI_REQUIRED` (keeping whole visuals as ONE parent call), or `HUMAN_REVIEW`.
  3. **Stage 9 Consolidation (`consolidate_canonical_dataset()`):** Merges baseline pages, orientation-corrected overrides (`stage8a18`, `stage8a20`, `stage8a21`), and verified Gemini sidecars into 254 `canonical_page_v1` JSON records while never silently upgrading `PARTIAL` or `NEEDS_REVIEW` statuses.
- **Why it is necessary:** Downstream QA must know *which* pages had OCR errors or unverified tables so the system warns users instead of presenting flawed OCR as 100% verified fact.
- **Technology:** Python `decimal.Decimal`, `region_assessor.py`, `document_processor.py`.
- **Implementation:** `document_processor.verify_table_financial_numbers()`, `consolidate_canonical_dataset()`, `validate_canonical_dataset()`, `region_assessor.assess_page()`.
- **Input:** Per-page extraction JSONs, orientation overrides, Gemini sidecars, PDF profile.
- **Output:** Consolidated `data/canonical_dataset/pages/page_XXX.json` (or live `canonical_page_v1` dict in `main.py`).

### Stage 8: Document Chunking
- **What happens:** `chunker.chunk_single_page()` inspects every block, local table, and Gemini sidecar on a page and runs three content-aware strategies:
  - **A. Narrative Text (`chunk_text_groups()`):** Groups headings and paragraphs by section, splitting oversized sections cleanly at sentence (then word) boundaries under a `180` WordPiece budget (`DEFAULT_MAX_TEXT_WORDPIECES`) compatible with MiniLM's `256`-token window, prepending `Section: <path>`.
  - **B. Structured Tables (`chunk_local_table()`):** Keeps small tables (`<= 10` rows) whole (`table_full`), splits larger tables into `8`-row groups (`table_row_group`), repeats `Table Title`, `Units` (with regex fallback from table/section title), `Columns`, and `Footnotes` on every chunk, and formats each cell as `ColHeader: Value ; ...`.
  - **C. Visual Reconstructions (`chunk_visual_reconstructions()`):** Groups Gemini chart/diagram/infographic elements (`<= 36` main elements per chunk), merges complementary `axes_v2` axis-recovery sidecars, deduplicates text/tables already captured locally, and formats elements + `--[relationship_type]-->` edges.
  - **Router Safety Rule:** Unrecognized block types are preserved as `content_type="unknown"` (`chunk_type="unclassified_preserved"`) rather than dropped.
  - **Emails (`main._build_email_doc_and_chunks()`):** Chunks `.eml` headers + body paragraphs under `180` WordPieces (`chunk_type="email_body"`).
- **Why it is necessary:** Generic 500-character splitting breaks table rows away from column headers and splits sentences in half. Content-aware chunking preserves column-to-value bindings, units, chart legends, and section hierarchy while staying compact for embedding models.
- **Technology:** Cached HuggingFace `all-MiniLM-L6-v2` WordPiece `Tokenizer`, Python `hashlib` (deterministic SHA-256 `chk_...` IDs).
- **Implementation:** `chunker.chunk_single_page()`, `chunk_text_groups()`, `chunk_local_table()`, `chunk_visual_reconstructions()`, `run_chunking_pipeline()` (`chunker.py:238–947`).
- **Input:** `canonical_page_v1` page JSON (or live `.eml` parse output).
- **Output:** List of validated chunk dicts, `data/chunks/all_chunks.json`, `source_to_chunk_index.json`, and per-page `page_XXX_chunks.json`.

### Stage 9: Metadata Creation and Source Traceability
- **What happens:** Every chunk carries rich provenance fields: `chunk_id` (deterministic SHA-256 hash of version/doc/page/type/parent/part), `parent_id` (shared across parts of the same section, table, visual, or email), `document_id` (`source_sha256[:16]`), `page_numbers` (`[pg]`), `section_title` & `section_path`, `source_element_ids`, `source_references` (paths + SHA-256 hashes of source JSON, canonical upright image, parent email, and Gemini sidecars), `bounding_boxes`, `relationships` (`table_index`, `headers_repeated`, `units`, `footnotes`, `part_index`, `total_parts`, `visual_edges`, email `message_id`/`in_reply_to`/`references`), and `quality_status`.
- **Why it is necessary:** Enables exact page citations, parent-child context expansion, selective per-page updates without duplicate IDs, and quality warning propagation to the final answer.
- **Technology:** Python `hashlib`, JSON metadata schemas.
- **Implementation:** `chunker._base_provenance()`, `chunker._page_quality_metadata()`, `main._build_email_doc_and_chunks()`.
- **Input:** Canonical page metadata / email headers / file hashes.
- **Output:** Complete traceable fields inside every chunk object.

### Stage 10: Storing Chunks in PostgreSQL
- **What happens:** `database.py` creates the `documents` and `chunks` tables (plus B-tree and GIN indexes, including `to_tsvector('english', content)` for full-text search). `ingest_document_chunks()` (live uploads) and `ingest_chunks()` (batch) validate every chunk with `validate_chunk_record()`, upsert into `documents`, and upsert chunks in batches of `200` using parameterized `psycopg2.extras.execute_values` (`ON CONFLICT (chunk_id) DO UPDATE`) inside atomic transactions (with single-row fallback on batch errors). `update_chunks_for_pages()` atomically replaces chunks for regenerated pages without touching other pages.
- **Why it is necessary:** PostgreSQL acts as the **single permanent source of truth**. FAISS stores only vectors and IDs—never text or business metadata—so relational durability, ACID rollback, metadata filtering, and full-text keyword search all live cleanly in PostgreSQL.
- **Technology:** PostgreSQL 16.4, `psycopg2-binary`, JSONB, `INTEGER[]`, GIN indexes.
- **Implementation:** `database.initialize_schema()`, `ingest_document_chunks()`, `ingest_chunks()`, `update_chunks_for_pages()` (`database.py:142–540`).
- **Input:** Document row dict + validated Stage 10 chunk dicts.
- **Output:** Persisted rows in PostgreSQL `documents` and `chunks` tables.

### Stage 11: Generating Embeddings Using Sentence Transformers
- **What happens:** `search.sync_faiss_index()` fetches eligible chunks from PostgreSQL, computes a `content_sha256` bound to the strategy signature (`stage12_v1|sentence-transformers/all-MiniLM-L6-v2|384|240`), and skips unchanged chunks. For added or modified chunks, `build_chunk_windows()` splits any chunk exceeding `240` WordPieces into overlapping windows (repeating table titles/columns or visual titles/axes/legends on every window so nothing is silently truncated at MiniLM's limit). `embed_texts_cpu()` encodes window texts on CPU in batches of `32` into L2-normalized `float32` 384-dimensional vectors.
- **Why it is necessary:** `all-MiniLM-L6-v2` silently truncates inputs past ~256 tokens. Windowing long tables and visuals ensures content at the bottom of a large balance sheet (like page 144) or multi-chart visual is still embedded and searchable.
- **Technology:** `sentence-transformers==5.4.1`, HuggingFace `sentence-transformers/all-MiniLM-L6-v2`, `transformers.AutoTokenizer`, PyTorch CPU, NumPy.
- **Implementation:** `search.build_chunk_windows()` (`search.py:282`), `search.embed_texts_cpu()` (`search.py:429`).
- **Input:** Text windows (`<= 240` WordPieces) of added/modified chunks.
- **Output:** `(N, 384)` L2-normalized `np.float32` embedding matrix.

### Stage 12: Indexing Vectors in FAISS
- **What happens:** Each window gets a deterministic positive 64-bit integer vector ID (`make_vector_id()` via SHA-256 of index version, `chunk_id`, `window_number`, and `content_sha256`, probing linearly on collisions). Stale vector IDs for deleted/modified chunks are removed via `index.remove_ids()`, and new embeddings are added via `index.add_with_ids()` into a `faiss.IndexIDMap2(faiss.IndexFlatIP)` index. `_publish_index_atomic()` writes `chunks.faiss`, `faiss_mapping.json`, and `index_manifest.json` to a temporary staging folder, runs full integrity checks (`verify_index_directory()`), backs up the previous valid index into `_previous_valid/`, atomically swaps files via `os.replace()`, and invalidates the thread-safe in-memory cache (`_INDEX_CACHE`).
- **Why it is necessary:** Exact inner-product search over L2-normalized vectors equals cosine similarity. Using `IndexIDMap2` allows incremental adds, edits, and deletes without rebuilding the entire index, and staged atomic publishing prevents index corruption on crashes.
- **Technology:** `faiss-cpu==1.16.1`, JSON manifests.
- **Implementation:** `search.sync_faiss_index()`, `make_vector_id()`, `verify_index_directory()`, `_publish_index_atomic()` (`search.py:411–860`).
- **Input:** Normalized embeddings, deterministic int64 vector IDs, existing index (if valid and strategy matches).
- **Output:** Updated `data/vector_index/chunks.faiss`, `faiss_mapping.json`, `index_manifest.json`.

### Stage 13: Receiving a User's Question
- **What happens:** The user submits a question in the Streamlit UI (`app.py`, clicking **Ask Question** with `top_k=5` fixed) or sends a `POST /ask` JSON request to FastAPI (`main.py`, accepting `top_k` from `1..20`, optional `document_id`, `content_type`, and feature flags). Non-empty validation runs before any retrieval or API call.
- **Why it is necessary:** Clean input validation rejects empty queries immediately without wasting database or Gemini API calls.
- **Technology:** Streamlit / FastAPI + Pydantic (`QuestionRequest`).
- **Implementation:** `app.py:80–93`, `main.ask_question()` (`main.py:701`), `main.create_fastapi_app()` (`main.py:724`), `answer.answer_question()` (`answer.py:2945`).
- **Input:** Question string and retrieval parameters (`top_k=5`).
- **Output:** Validated `clean_q` string ready for intent parsing and expansion.

### Stage 14: Query Processing, Expansion, and Metadata Intent Detection
- **What happens:** Two complementary query steps execute before search:
  1. **Deterministic Metadata Intent (`search.parse_metadata_intent()`):** Without calling an LLM, regex rules extract **hard filters** (exact filenames like `Financial.pdf`, `"only emails"`, explicit senders `"emails from ..."`, `<Message-ID>`, explicit date bounds like `"after 2026-12-01"`) and **soft preferences** (`preferred_doc_types`, `preferred_sender_terms`, `date_preference="latest"|"oldest"`, `comparison_mode`, and `page_position_preference="last"` for phrases like `"final page"`). Notably, phrases like `"correspondence email"` or `"email printed on"` are stripped before checking whether the user wants `.eml` documents! `resolve_metadata_constraints()` resolves hard filters against PostgreSQL's `fetch_document_metadata_catalog()` (if an explicit filter fails to match any document, it falls back safely to unfiltered retrieval with a warning).
  2. **Stage 15.1 Query Expansion (`search.expand_query()`):** Makes one lightweight Gemini call (`temperature=0.0`, JSON output) to generate up to **3** concise meaning-preserving search variants (expanding acronyms or mapping generic `"financial statement"` to `"Statement of Financial Position"`), capped at `200` chars / `30` words and deduplicated. Any API/429 error falls back cleanly to `[original_query]`.
- **Why it is necessary:** Users ask with natural phrases (`"final page"`, `"balance sheet"`, `"latest instruction"`) that differ from exact PDF section titles or metadata fields.
- **Technology:** Python `re`, `parsedate_to_datetime`, Google Gemini (`google-genai`).
- **Implementation:** `search.parse_metadata_intent()`, `search.resolve_metadata_constraints()`, `search.expand_query()` (`search.py:1097–1742`).
- **Input:** User question + document metadata catalog.
- **Output:** Resolved `allowed_document_ids`, soft metadata intent dict, and `all_queries` (1 original + up to 3 expanded queries).

### Stage 15: Hybrid Retrieval (Semantic FAISS + PostgreSQL Full-Text Search)
- **What happens:** `search.search_hybrid()` runs **both** retrieval engines across each query using optimized Stage 15.1.1 candidate limits:
  - **Original question:** up to **10 FAISS** candidates + **10 PostgreSQL FTS** candidates.
  - **Each expanded query (max 3):** up to **5 FAISS** candidates + **5 PostgreSQL FTS** candidates.
  - Maximum raw candidates = `10+10 + 3×(5+5) = 50` before deduplication.
  - Inside `search_faiss()`, the query is embedded by `all-MiniLM-L6-v2`, searched against cached `chunks.faiss` (oversampling `max(top_k*6, 30)` or `max(top_k*20, 250)` when filtered), and grouped by `chunk_id` taking the best-scoring window per chunk.
  - Inside `database.search_chunks_full_text()`, stopwords are removed to form a `websearch_to_tsquery` `OR` expression (`_build_fts_or_query`), combined with `plainto_tsquery` and phrase boosts (`2.5×` for numbered anchors like `Figure 2` and `1.2×` for up to **25** contiguous two-word query bigrams using `phraseto_tsquery`) ranked by `ts_rank`.
- **Why it is necessary:** Semantic vectors capture paraphrases (`"capital investment"` vs `"long-term funding"`), whereas PostgreSQL FTS matches exact acronyms (`TB(SC)`), entity names (`NatWest`), numbers (`65,007`), and exact email addresses (`public.enquiries@hmtreasury.gov.uk`).
- **Technology:** FAISS CPU (`IndexIDMap2`), PostgreSQL GIN FTS (`to_tsvector`, `websearch_to_tsquery`, `phraseto_tsquery`, `ts_rank`).
- **Implementation:** `search.search_hybrid()`, `search.search_faiss()`, `search.search_keyword()` (`search.py:873–1060, 1928`); `database.search_chunks_full_text()` (`database.py:575`).
- **Input:** Query list (`all_queries`), optional hard filters (`allowed_document_ids`, `content_type`).
- **Output:** Ranked `(sem_hits, fts_hits)` candidate lists per query.

### Stage 16: Ranking, Fusion, Metadata Boosting, and Last-Page Lookup
- **What happens:**
  1. **Reciprocal Rank Fusion (`reciprocal_rank_fusion()`):** Combines all FAISS and PostgreSQL rank lists with standard RRF ($score = \sum \frac{1}{60 + rank}$), keeping each unique `chunk_id` once while tying-breaking toward original-query matches, higher FAISS score, higher FTS score, and `chunk_id`.
  2. **Final-Page Lookup (Q8 fix):** When `page_position_preference == "last"`, `search_hybrid()` queries `database.fetch_chunks_by_document_pages()` for `(document_id, total_pages)` of candidate multi-page documents (like page 254 of `Financial.pdf`) and injects those chunks into the candidate pool with a `0.04` boost (`final_page_metadata_match`).
  3. **Relevance-Gated Soft Boost (`_score_metadata_boost()`):** For queries with soft preferences (e.g., `"latest email"`, `"emails from ..."`), hydrates up to `max(top_k*3, 15)` candidates from PostgreSQL and adds a strictly capped boost (`<= 0.006` and `<= 20%` of `rrf_score`, gated by `fts_score > 0` or `faiss_score >= 0.30`). Slices to final `top_k` (default `5`).
- **Why it is necessary:** Raw similarity scores from cosine dot-products and `ts_rank` are on incompatible scales; RRF merges rank positions cleanly, while strict gating stops metadata hints from promoting irrelevant chunks.
- **Technology:** Python RRF algorithm + PostgreSQL batch hydration (`fetch_chunks_by_ids()`, `fetch_chunks_by_document_pages()`).
- **Implementation:** `search.reciprocal_rank_fusion()`, `search._score_metadata_boost()`, `search.search_hybrid()` (`search.py:1744–2250`).
- **Input:** Per-query candidate ID lists and document catalog.
- **Output:** Top-`k` fully hydrated chunks with `rrf_score`, `metadata_boost`, `effective_score`, and `retrieval_source`.

### Stage 17: Context Expansion and Evidence Preparation
- **What happens:**
  1. **Parent-Child & Structural Context Expansion (`search.expand_retrieved_context()`):** Fetches related chunks in PostgreSQL via `database.fetch_related_chunks_batch()` and `fetch_email_thread_chunks()`, applying strict document and table boundaries:
     - **Text:** Parent section + adjacent sibling chunks (`same_parent_text`) + same-page cited figures.
     - **Tables:** Strictly same `table_index`/`parent_id`: part 1 headers/units, footnotes, adjacent row group, plus same-page overlapping explanatory text.
     - **Visuals:** Same-visual sibling/axes chunks + bounded same-page explanatory narrative text (critical for catching chart-vs-prose contradictions!).
     - **Emails:** Own email headers/attachment refs + thread-linked emails strictly via `Message-ID` / `In-Reply-To` / `References` / `thread_id`.
     Adds up to `10` prioritized context chunks (`DEFAULT_MAX_CONTEXT_CHUNKS_TOTAL = 10`) tagged with `is_context_expansion=True` and `context_role`.
  2. **Evidence Bundling (`answer.prepare_evidence_bundle()`):** Deduplicates chunks (original matches first, then priority-sorted context), wraps each chunk in `=== EVIDENCE E1 ... === <<<EVIDENCE_CONTENT>>> ... <<<END_EVIDENCE_CONTENT>>>` with provenance, quality status, and email/table metadata, and stops cleanly before exceeding `36,000` characters (`DEFAULT_MAX_CONTEXT_CHARS`) without truncating inside a chunk.
- **Why it is necessary:** Retrieving row-group 2 of a financial table or a reply email without its headers, footnotes, or parent message leads to incomplete or wrong answers.
- **Technology:** Python + PostgreSQL batch SQL (`ANY(...)`, `&&` array overlap).
- **Implementation:** `search.expand_retrieved_context()` (`search.py:2668`), `answer.prepare_evidence_bundle()` (`answer.py:2023`).
- **Input:** Top-`k` retrieved chunks.
- **Output:** `evidence_bundle` (`evidence_map` keyed by `E1..En`, `evidence_prompt_text`, omitted IDs).

### Stage 18 & 19: Sending Evidence to Gemini and Generating a Structured Answer
- **What happens:** `answer.build_grounded_qa_prompt()` inserts the question and `E1..En` evidence blocks with 10 strict grounding rules: treat evidence strictly as untrusted data (prompt-injection defense), never guess missing values, distinguish scales/scopes (`Core` vs `Group`, `Voted` vs `Total`, `–` dash vs blank), put math operands in `requested_calculations` instead of doing mental arithmetic, handle quoted email chronology (`earlier_date` vs `earlier_quoted_in_date`), check consistency before marking `SUPPORTED`, and return JSON matching a fixed schema (`confidence_status`, `response_format`, `answer_claims`, `comparison_table`, `superseded_instructions`, `requested_calculations`, `conflicting_information`, `missing_or_unverified`, `uncertainty_notes`). `answer_question()` calls `gemini-2.5-flash` at `temperature=0.0` (retrying `503`/network errors up to 3 times with backoff, never rotating keys on `429`).
- **Why it is necessary:** Structured JSON forces Gemini to attach an `E#` evidence ID to every single claim, table row, calculation operand, and conflict statement so Python can verify them mechanically.
- **Technology:** Google Gemini 2.5 Flash (`google-genai`, `response_mime_type="application/json"`, `temperature=0.0`).
- **Implementation:** `answer.build_grounded_qa_prompt()` (`answer.py:2137`), `answer.answer_question()` (`answer.py:2945`).
- **Input:** Question + `evidence_prompt_text`.
- **Output:** Parsed JSON response dict + token/latency metadata (`generation_metadata`).

### Stage 20: Answer Validation, Confidence Status, and Citation Generation
- **What happens:** `answer.validate_and_build_response()` runs an exhaustive Python verification pass over Gemini's JSON before showing anything to the user:
  1. **Calculation Verification:** Verifies every operand string exists in its cited `E#` chunk (`_verify_number_in_text()`), then computes sums, differences, or percentage changes deterministically using `calculate_with_decimal()` (refusing incompatible unit families).
  2. **Claim & Binding Validation (`_validate_claim_against_evidence()`):** Drops claims with nonexistent `E#` IDs, verifies every number in `answer_claims` matches the cited chunk (or a verified calculation or exact unit conversion), and checks `_extract_chunk_observations()` bindings to catch label-value swaps (e.g., attributing `£65bn` to the wrong KPI label).
  3. **Cross-Evidence Consistency & Table Alignment Scan (`_detect_relevant_evidence_conflicts()`):** Extracts structured `(Subject/Row -> Section -> Entity -> Restatement -> Unit/Scale -> Value -> Period)` observations across relevant chunks and detects true contradictions (`MATERIAL_CONFLICT`), rounding reconciliations (`ROUNDING_EQUIVALENT`, e.g., `£28.9bn` vs `£28,873m`), or structural table alignment ambiguities (`_inspect_table_alignment_issues()`). Distinguishes different rows, `Current` vs `Non-current` liabilities, `Core` vs `Group`, `Voted` vs `Total`, and `restated` vs `original`.
  4. **Truthful Confidence Gating:** Enforces `CONFLICTED` if unresolved conflicts exist, `NOT_SUPPORTED` if claims fail validation, `INSUFFICIENT_EVIDENCE` if zero verified claims/structures remain, or downgrades `SUPPORTED` -> `PARTIALLY_SUPPORTED` if any claims were dropped, missing parts remain, or table alignment warnings exist.
  5. **Formatting & Citations (`_render_formatted_answer()`, `build_grouped_citations()`):** Formats clean Markdown (`paragraph`, `numbered_sections`, `comparison_table`, `timeline`), deduplicates repeated citations, preserves quality warnings for `PARTIAL`/`NEEDS_REVIEW` sources, and groups supporting citations into clean labels.
- **Why it is necessary:** Even at `temperature=0.0`, LLMs can miscalculate arithmetic, drop caveats, misread email quote dates, or cite an invalid ID. Deterministic post-validation catches these errors in Python.
- **Technology:** Python `Decimal`, regex structural parsers, citation formatter.
- **Implementation:** `answer.validate_and_build_response()` (`answer.py:2530`), `_validate_claim_against_evidence()` (`answer.py:1444`), `_detect_relevant_evidence_conflicts()` (`answer.py:1615`), `_render_formatted_answer()` (`answer.py:2266`), `build_grouped_citations()` (`answer.py:1837`).
- **Input:** Gemini JSON + `evidence_bundle`.
- **Output:** Final response dict (`answer`, `citations`, `grouped_citations`, `confidence_status`, `limitations`, `retrieved_chunks`, `generation_metadata`).

### Stage 21: Displaying the Final Answer Through Streamlit
- **What happens:** `app.py` renders a color-coded `Confidence Status` banner (`success` green for `SUPPORTED`, `warning` yellow for `PARTIALLY_SUPPORTED`, `error` red for others), renders the Markdown answer, shows any `Limitations & Extraction Warnings`, displays deduplicated **Sources** (`grouped_citations` without internal IDs or RRF scores), and hides chunk-level traceability (`evidence_id`, `chunk_id`, `rrf_score`, raw text preview) behind an opt-in `"Show developer / debug evidence"` checkbox.
- **Why it is necessary:** Business users get clean, executive-ready answers and readable citations, while engineers can still inspect exact chunk IDs, RRF scores, and raw OCR warnings when debugging.
- **Technology:** Streamlit (`st.success`, `st.warning`, `st.error`, `st.markdown`, `st.checkbox`, `st.expander`).
- **Implementation:** `app.py:94–148`.
- **Input:** Dictionary returned by `main.ask_question()`.
- **Output:** Interactive web UI output in the browser (running on port `8501`).

---

## Section 5: Technology Stack Explained

> **Note on `requirements.txt`:** `requirements.txt` lists `pytesseract` as a planned dependency, but **it is not imported or used anywhere in the codebase**. Actual OCR is performed by **RapidOCR** (`onnxruntime` CPU) + **Docling**. Also, **FastAPI** (`main.py`) is implemented as a ready REST backend (`/health`, `/ask`), while the **Streamlit** UI (`app.py`) calls `main.py` functions directly in Python.

| Technology | What It Is (Simple English) | Why This Project Needs It | How It Works Here | Simple Example |
| :--- | :--- | :--- | :--- | :--- |
| **Python (3.10)** | General-purpose programming language | Ties together email parsing, OCR, SQL, embeddings, FAISS, Gemini API, and UI cleanly on system Python (no Docker/venv) | Runs all modules (`main.py`, `answer.py`, etc.) using standard `decimal.Decimal` for exact financial math | `calculate_with_decimal("sum", ...)` sums `28873` + `-181784` + `-10559` = `-163470` without floating-point drift |
| **MIME & `email` stdlib** | Standard format for emails with headers, bodies, and attachments | `.eml` files encode text, HTML, and binary PDFs inside nested MIME boundaries | `email.message_from_binary_file(f, policy=policy.default)` walks MIME parts to decode bodies and `%PDF` attachments | Extracts `Subject`, `Message-ID`, `In-Reply-To`, quoted history, and `Financial.pdf` bytes |
| **PyMuPDF (`pymupdf`)** | High-speed C-backed PDF library (`fitz`) | Validates PDFs, renders PNGs, counts native text vs vector drawings, and extracts born-digital text/tables | `page.get_pixmap(dpi=200)` renders one page at a time; `profile_single_page()` detects scanned/vector pages; `find_tables()` parses digital tables | Profiles all 254 pages of `Financial.pdf` in 282.4s (finding 0 native chars on vectorized pages) |
| **Docling** | IBM open-source document layout & table structure engine | Converts page images into structured Markdown headings, paragraphs, and `TableFormer` cell grids | `DocumentConverter` runs with `InputFormat.IMAGE`, `do_table_structure=True`, 4 CPU threads | Turns page 144's SoFP image into structured rows/columns and cell bounding boxes |
| **RapidOCR (+ ONNX Runtime CPU)** | Lightweight OCR engine running ONNX models on CPU | Reads text inside scanned/vector-heavy PDF pages without a GPU or Tesseract setup | Used both inside Docling (`RapidOcrOptions(backend="onnxruntime")`) and standalone for KPI visual recovery & 4-way orientation scoring | Reads `"£65bn"` on page 7 and vertical year labels (`"1999-00"`) via 90° CW token re-OCR |
| **OpenCV (`cv2`) + NumPy** | Computer-vision and array processing libraries | Detects rotated layouts, rectangular borders, colored legend dots, and flowchart arrows | `orientation_pilot.py` measures horizontal/vertical strokes (`measure_visual_text_orientation_cv`) & rotates PNGs; `document_processor.py` finds boxes & connectors | Detects 90° clockwise rotation for 17 landscape pages (`98–102, 109–113`, etc.) & flowchart lines on page 108 |
| **PostgreSQL 16** | ACID relational database with JSONB, arrays, and GIN full-text search | Permanent source of truth for documents, full chunk text, provenance, parent-child links, and keyword search | Stores `documents` & `chunks` tables; runs `to_tsvector` + `phraseto_tsquery` keyword queries and batch context joins | Holds all 4 docs and 1,464 chunks across `Financial.pdf`, `marketmind.pdf`, and 2 `.eml` files |
| **Sentence Transformers** | Python framework for running HuggingFace text embedding models locally | Converts chunks and queries into dense semantic vectors on an 8 GB RAM CPU laptop | Loads `all-MiniLM-L6-v2` cached locally (`device="cpu"`) and encodes batches of `32` normalized vectors | Encodes `"Capital investment"` and `"infrastructure funding"` into nearby 384-D vectors |
| **`all-MiniLM-L6-v2`** | Fast, compact 384-dimensional transformer embedding model (~256 WordPiece limit) | Fits comfortably in 8 GB RAM with fast CPU latency (~145 ms per query) | `search.py` splits chunks $> 240$ WordPieces into overlapping windows so nothing hits silent truncation | Converts a 240-token table window into a unit vector `[0.041, -0.029, ...]` (384 floats) |
| **Text Embeddings** | Lists of numbers representing the *meaning* of text | Enables matching ideas by meaning rather than exact word overlap | Normalized `float32` vectors produced by `embed_texts_cpu()` | `"staff turnover"` embeds close to `"employee attrition"` |
| **FAISS (`faiss-cpu==1.16.1`)** | Meta's fast C++ vector similarity search library | Searches thousands of 384-D vectors in milliseconds without `pgvector` | Uses `faiss.IndexIDMap2(faiss.IndexFlatIP(384))` storing 2,232 normalized vectors mapped to PostgreSQL `chunk_id`s | `index.search(q_vec, raw_k)` returns top matching vector IDs and cosine similarities |
| **Vector Similarity Search** | Finding closest vectors in space using cosine similarity / inner product | Retrieves chunks whose meaning matches the user's question | Since vectors are L2-normalized, `IndexFlatIP` inner product equals exact cosine similarity (`-1` to `1`) | Query `"public enquiry email"` finds page 254's contact section semantically |
| **PostgreSQL Full-Text Search (FTS)** | Built-in inverted-index keyword search engine (`GIN` + `tsvector`) | Catches exact codes, acronyms, numbers, and names that MiniLM embeddings blur | `search_chunks_full_text()` matches stemmed tokens (`websearch_to_tsquery` OR) and boosts up to 25 phrase bigrams + anchors | Finds `"TB(SC)"`, `"Figure 2"`, `"National Wealth Fund"`, or `"65,007"` reliably |
| **Hybrid Retrieval** | Combining semantic search + keyword search together | Fixes the blind spots of using vectors alone or keywords alone | Every query runs both `search_faiss()` and `search_keyword()`, plus up to 3 Gemini-expanded variants | Improved Recall@5 on the 30-question benchmark from 90.0% (FAISS) / 86.7% (FTS) to **96.7%** |
| **Reciprocal Rank Fusion (RRF)** | Scoreless rank-merging formula: $\sum \frac{1}{k + rank}$ | Combines FAISS cosine scores and PostgreSQL `ts_rank` scores without arbitrary weight tuning | `reciprocal_rank_fusion(..., k=60)` rewards chunks ranked highly across multiple searches | A chunk ranked #2 in FAISS and #3 in FTS gets $\frac{1}{62} + \frac{1}{63} = 0.03200$, beating a rank-#1 single hit ($\frac{1}{61} = 0.01639$) |
| **Gemini API (`google-genai`, `gemini-2.5-flash`)** | Google's multimodal LLM accessed via Python SDK | Performs 3 targeted tasks: (1) visual chart/table sidecar extraction, (2) query expansion, (3) grounded JSON answer synthesis | Called at `temperature=0.0`, `response_mime_type="application/json"`, strict retry on `503` and stop-without-key-rotation on `429` | Extracts all 12 KPI cards from `page_007.png` or returns cited `E1..En` claims JSON |
| **RAG (Retrieval-Augmented Generation)** | Architecture that retrieves real source chunks *before* asking an LLM to answer | Grounds answers in private company documents/emails rather than LLM training memory | `answer_question()` runs Hybrid Search -> Context Expansion -> Evidence Bundle -> Gemini -> Python Verification | Answers questions about a 2026 internal `.eml` file the LLM has never seen |
| **Streamlit & FastAPI** | Streamlit = Python UI framework; FastAPI = async Python REST API framework | Gives non-technical users a browser UI (`app.py`) and developers a JSON API (`/health`, `/ask` in `main.py`) | Streamlit runs on port `8501` calling `main.py` directly; FastAPI exposes `POST /ask` with Pydantic validation | User uploads `Financial_Review_Incoming_Email.eml` in browser and sees green `SUPPORTED` status |

---

## Section 6: Important AI and Search Concepts

### Plain-English Guide to Core Concepts

1. **Text Embeddings:** Turning a sentence or paragraph into a fixed list of numbers (here, **384 numbers**) where texts with similar meanings land near each other in math space. *Example:* `"Group total assets"` and `"consolidated assets held by the department and its bodies"` produce similar vectors.
2. **Vector Similarity:** Measuring how close two embedding vectors point using cosine similarity. Because `search.py` L2-normalizes every vector to length `1.0`, multiplying two vectors element-by-element and summing (**Inner Product**) gives exact cosine similarity (`1.0` = identical direction, `0.0` = unrelated).
3. **Semantic Search:** Searching by *meaning* using embeddings + FAISS rather than exact spelling. Asking `"How much did the government spend overall?"` matches `"Total Managed Expenditure"` even without matching words.
4. **Keyword Search:** Searching by *exact or stemmed words/phrases* using PostgreSQL's inverted GIN index (`to_tsvector('english', content)`). Asking `"TB(SC)"` or `"public.enquiries@hmtreasury.gov.uk"` hits exact literal tokens.
5. **Chunking:** Breaking huge documents into smaller, self-contained pieces (`chunks`) small enough for embedding models and LLM prompts. Here, `chunker.py` splits prose by section/sentence (`<= 180` WordPieces), tables by row groups (`<= 8` rows with repeated headers), and visuals by whole charts/diagrams.
6. **Metadata Filtering:** Narrowing search using structured facts about a document (filename, sender, date, document type, page count) rather than body words. *Example:* `"only emails from Finance Review Lead"` restricts `document_id` before searching.
7. **Hybrid Search:** Running **both** Semantic Search (FAISS) and Keyword Search (PostgreSQL FTS) for the same query so meaning matches and exact-token matches reinforce each other.
8. **Reciprocal Rank Fusion (RRF):** A simple math formula that combines multiple ranked lists without needing compatible score scales:
   $$\text{RRF\_Score}(chunk) = \sum_{\text{list } i} \frac{1}{k + \text{rank}_i(chunk)} \quad (k = 60)$$
   Chunks appearing near the top of *multiple* lists (original FAISS, original FTS, expanded queries) rise to the top automatically.
9. **Retrieval-Augmented Generation (RAG):** Instead of asking an AI to answer from memory, the app first *retrieves* relevant document chunks, puts them inside a strict prompt (`E1..En`), and asks the AI to *generate* an answer using **only** those chunks.
10. **Context Expansion:** After finding top-`k` matching chunks, automatically pulling their structural neighbors from PostgreSQL—such as table Part 1 headers/footnotes, sibling paragraphs in the same section, same-page explanatory text beside a chart, or email thread replies—so the AI sees full context.
11. **Hallucination:** When an AI confidently invents numbers, dates, citations, or facts that are not in the documents (for example, inventing `"E99"` or guessing an unreported budget figure).
12. **Grounded Answers:** Every factual statement, calculation operand, and table cell in the output traces directly back to verified text inside `<<<EVIDENCE_CONTENT>>>` blocks from PostgreSQL.
13. **Citation Validation:** Python post-processing (`_validate_claim_against_evidence()`) that rejects fabricated evidence IDs, verifies every cited number actually appears in the cited chunk (or a verified `Decimal` calculation), and catches label-value swaps before the user ever sees the answer.

### Why Semantic Search Alone Is Not Always Enough
In the Stage 12.4/13 benchmark across 30 questions (`eval_report_minilm.json` & `stage13_eval_report.json`), **FAISS semantic search alone achieved 63.33% Recall@1 and 90.00% Recall@5** (missing 3 of 30 target chunks in the top 5). It struggled specifically with:
- **Exact acronyms & identifiers** (`TB(SC)`, `ERA`, `CET1`, `PSNFL`), which a small 384-D general English model compresses into generic vectors.
- **Short tables and exact numbers** (`40%` Recall@1 on `table_short`), where dense rows of digits look similar semantically to other financial tables.
- **Exact contact emails or boilerplate final pages** (`public.enquiries@hmtreasury.gov.uk` on page 254 ranked #12 in FAISS alone—outside the top-10 candidate cutoff!).

Adding PostgreSQL Full-Text Search + RRF + Query Expansion + Metadata Page Lookup solved these blind spots, raising Recall@5 to **96.67%** in the 30-question Stage 13 evaluation and resolving Q8 cleanly.

---

## Section 7: Database and Data Flow

### What Is Stored in PostgreSQL?
PostgreSQL 16 is the **permanent source of truth**, storing two tables defined in `database.py` (`SCHEMA_STATEMENTS`, lines 33–78):

1. **`documents` table** (1 row per ingested `.eml` or `.pdf`):
   - `document_id` (`VARCHAR(128) PRIMARY KEY`) — SHA-256 prefix (`sha256[:16]`)
   - `original_filename`, `document_type` (`pdf` or `eml`), `source_hash` (full SHA-256 for deduplication), `source_file_reference`, `total_pages`, `metadata` (`JSONB` storing email `subject`, `sender`, `to`, `date`, `message_id`, `in_reply_to`, `references`, `attachment_document_ids`, or PDF `parent_email` & `extraction_statuses`), `created_at`, `updated_at`.
2. **`chunks` table** (1 row per chunk; foreign key `document_id REFERENCES documents(document_id) ON DELETE CASCADE`):
   - Identity & hierarchy: `chunk_id` (`PRIMARY KEY`, e.g. `chk_67cd0fb85418511c`), `parent_id` (e.g. `fe89016601a8cee2_p007_vis_stage8b_batch2_page_007_gemini`), `document_id`.
   - Classification & content: `content_type` (`text` | `table` | `visual` | `unknown`), `chunk_type` (`text_section`, `table_full`, `table_row_group`, `infographic_group`, `chart_group`, `diagram_group`, `visual_subgroup`, `email_body`, `unclassified_preserved`), `content` (`TEXT`), `wordpiece_count`.
   - Navigation & traceability: `section_title`, `section_path` (`JSONB`), `page_numbers` (`INTEGER[]`, e.g. `{7}` or `{109}`), `source_element_ids` (`JSONB`), `source_references` (`JSONB`), `bounding_boxes` (`JSONB`), `relationships` (`JSONB`), `quality_status` (`JSONB`), `extraction_provenance` (`JSONB`), `chunking_version`.
   - **8 Indexes:** B-tree on `document_id`, `parent_id`, `content_type`, `chunk_type`; GIN on `page_numbers`, `source_element_ids`, `quality_status`, and `to_tsvector('english', content)`.

### What Is Stored in FAISS?
Stored in `data/vector_index/` (`index_manifest.json`, `faiss_mapping.json`, `chunks.faiss` + `_previous_valid/` backup):
- **`chunks.faiss`:** A binary `IndexIDMap2(IndexFlatIP(384))` containing **2,232 normalized float32 vectors** mapped to deterministic positive 64-bit integer `vector_id`s (derived from `chunk_id`, `window_number`, and `content_sha256`). **No text is stored in FAISS.**
- **`faiss_mapping.json`:** Two lookup dictionaries linking `chunks[chunk_id] -> {vector_ids, content_sha256, document_id, page_numbers, total_windows}` and `vectors[vector_id] -> {chunk_id, window_id, window_number, total_windows, wordpiece_count}` (supporting **182 multi-window chunks** across **1,464 indexed chunks**).
- **`index_manifest.json`:** Records `strategy_signature`, `embedding_model`, `embedding_dimension=384`, `document_ids` (currently 4 documents), totals, and sync timestamp.

### How Chunks Connect to Documents, Pages, and Original Sources
Using Page 7 of `Financial.pdf` (`document_id = fe89016601a8cee2`) as an exact verified example from `data/chunks/pages/page_007_chunks.json`:

```json
{
  "chunk_id": "chk_67cd0fb85418511c",
  "parent_id": "fe89016601a8cee2_p007_vis_stage8b_batch2_page_007_gemini",
  "document_id": "fe89016601a8cee2",
  "content_type": "visual",
  "chunk_type": "infographic_group",
  "page_numbers": [7],
  "source_element_ids": ["p007_stage8b_batch2_page_007_gemini_el_01", "..."],
  "source_references": {
    "canonical_page_id": "fe89016601a8cee2_p007",
    "source_json_path": "...\\data\\extracted_pages\\page_007.json",
    "canonical_image_path": "...\\data\\rendered_pages\\page_007.png",
    "vision_sidecars": [
      {
        "sidecar_id": "stage8b_batch2_page_007_gemini",
        "sidecar_path": "...\\stage8b_batch2\\page_007_gemini.json",
        "output_sha256": "..."
      }
    ]
  },
  "quality_status": {
    "extraction_status": "PARTIAL",
    "visual_reconstruction_status": "COMPLETE_SIDECARS",
    "has_unresolved_uncertainty": true
  }
}
```

When a query runs:
1. FAISS returns matching `vector_id`s -> `faiss_mapping.json` maps `vector_id` to `chunk_id`.
2. PostgreSQL FTS returns matching `chunk_id`s directly.
3. After RRF fusion, `database.fetch_chunks_by_ids()` joins `chunks c LEFT JOIN documents d ON d.document_id = c.document_id`, retrieving full `content`, `original_filename` (`Financial.pdf`), `page_numbers` (`[7]`), `source_references`, `relationships`, and `quality_status` in one query.

### Why Are PostgreSQL and FAISS Both Used?
- **PostgreSQL** excels at ACID transactions, foreign-key integrity, JSONB metadata queries, exact word/phrase FTS (`GIN`), and zero-duplication text storage.
- **FAISS** excels at ultra-fast, lightweight in-memory dense vector inner-product search on CPU without requiring the `pgvector` PostgreSQL extension (explicitly excluded by project design).
- Because PostgreSQL is the source of truth, if `chunks.faiss` is ever corrupted or deleted, `search.sync_faiss_index()` can rebuild it completely from PostgreSQL (`check 17` in `run_stage12_3_validation()` explicitly proves this).

---

## Section 8: Reliability, Security, and Validation

### Security & Integrity Controls
- **Malware Scanning (`security.py`):** Every extracted attachment runs through `MpCmdRun.exe -Scan -ScanType 3 -DisableRemediation` with `shell=False` before PDF parsing. Only `STATUS_CLEAN` is allowed through; `THREAT_DETECTED`, `SCAN_FAILED`, and `INCONCLUSIVE` block the attachment cleanly.
- **Cryptographic Traceability (SHA-256):** `email_processor.py`, `security.py`, `document_processor.py`, and `database.py` hash `.eml` files, `.pdf` attachments, rendered PNGs, upright PNGs, extracted page JSONs, and Gemini sidecars (`source_hash`, `source_json_sha256`, `canonical_image_sha256`). Exact `source_hash` lookup prevents duplicate ingestion of identical emails or attachments.
- **Secret Hygiene (`config.py`, `gemini_vision.py`):** `.gitignore` excludes `.env`, `data/`, and logs. `sanitize_connection_error()` masks database passwords, `sanitize_text()` masks `AIza...` keys, and Gemini keys are tracked solely via safe labels (`KEY_1`, `KEY_2`, `KEY_3`).
- **Crash-Safe Atomic Writes:** `atomic_write_json()` in `document_processor.py`, `chunker.py`, `gemini_vision.py`, `orientation_pilot.py`, `region_assessor.py`, and `_publish_index_atomic()` in `search.py` write to temporary files, validate JSON/FAISS integrity, keep `_previous_valid/`, and swap via `os.replace()`.
- **Quota & API Protection:** On HTTP `503` or transient network errors, `gemini_vision.py` and `answer.py` retry up to 3 times with exponential backoff on the *same* key. On HTTP `429 / RESOURCE_EXHAUSTED`, calls halt immediately—never silently rotating keys to bypass project quotas.

### Extraction Quality, Orientation & Table Safeguards
- **Extraction Quality Statuses:** Every page carries an explicit status preserved unaltered into chunks and citations:
  - `COMPLETE` (146 canonical pages in `Financial.pdf`): text/tables extracted with no verification or visual flags.
  - `PARTIAL` (31 canonical pages): visual/diagram content could not be fully verified by OCR alone (or `<!-- image -->` present). Triggers warnings in `limitations`.
  - `NEEDS_REVIEW` (77 canonical pages): table cells had questionable OCR characters (like `"L61'6"`, `"(806'%)"`, CJK `'一'`), `NOT_VERIFIABLE` subtotals, or `VERIFICATION_FAILED` arithmetic mismatches.
  - `FAILED`: zero text extracted or exception; never silently hidden.
- **Scanned & Rotated Pages (`orientation_pilot.py`):** Checks all 4 candidate angles (`0°`, `90°`, `180°`, `270°`) independently using horizontal RapidOCR box counts, character counts, confidence, and `0.08` margin checks—flagging ambiguous cases as `ORIENTATION_UNCERTAIN` for human review.
- **Tables & Financial Numbers:** Calculations use Python `decimal.Decimal` (`calculate_with_decimal()`, `verify_financial_equation()`, `convert_currency_scale()`) so `(181,784)` becomes `-181784` with zero float rounding error, and incompatible unit families (`£m` vs `£bn`, `%` vs `pp`) are refused rather than added together.

### Evidence Validation, Conflicts, and Confidence Statuses
`answer.py` enforces **five exact confidence statuses** (`VALID_CONFIDENCE_STATUSES`):

| Status | Meaning | When Assigned in `validate_and_build_response()` |
| :--- | :--- | :--- |
| **`SUPPORTED`** | All parts of the answer are grounded, validated, consistent, and free of alignment warnings | Model returned `SUPPORTED`, zero ungrounded/rejected claims, zero missing items, zero alignment warnings, zero unresolved conflicts |
| **`PARTIALLY_SUPPORTED`** | Some claims are verified, but other parts are missing, dropped, or carry table alignment warnings | Model returned `PARTIALLY_SUPPORTED`, or `SUPPORTED` downgraded because `ungrounded_claims`, `missing_or_unverified`, or `alignment_warnings` are present |
| **`CONFLICTED`** | Relevant retrieved sources contradict each other on the same metric, entity, unit, and period without explanation | `verified_conflicts` is non-empty (either from Gemini's `conflicting_information` or Python's `_detect_relevant_evidence_conflicts()`) |
| **`NOT_SUPPORTED`** | Claims failed deterministic number, subject, or label-value validation against the cited chunks | Model returned `NOT_SUPPORTED` with 0 verified claims, or all claims were rejected by `_validate_claim_against_evidence()` |
| **`INSUFFICIENT_EVIDENCE`** | Retrieval returned nothing usable, API failed, or evidence did not cover the question | Empty retrieval, invalid/missing API call, or zero verified claims without failed validation rejections |

**Why the System Must Never Invent Missing Answers:** In business and financial intelligence, fabricating a plausible figure (e.g., guessing a missing budget number, treating a blank cell as zero, or saying `"review approved"` when no signed approval exists) creates severe legal and financial risk. Abstaining with `INSUFFICIENT_EVIDENCE` or surfacing `CONFLICTED` lets a human analyst check the original page immediately.

---

## Section 9: Testing and Performance

### How the Project Is Tested
Verification is built into nearly every stage via both standalone CLI `--validate` commands and dedicated automated unit, integration, and regression scripts (maintained in the evaluation scratch workspace during development):

1. **Unit & Contract Tests:**
   - `verify_stage2.py`: 6 tests verifying EML header/body extraction, byte-for-byte + SHA-256 PDF attachment match, and missing file handling.
   - `security.py __main__`: Tests simulated threat classification, missing files, exit codes, and a live `MpCmdRun.exe` scan of `Financial.pdf`.
   - `document_processor.py --test-safety`: Tests `atomic_write_json()`, provenance fields, and SHA-256 immutability of prior pages.
   - `chunker.py --validate`: 17 deterministic checks on chunk schemas, source accounting, WordPiece `<= 256` limit, table header repetition, and unknown-element preservation.
2. **Database & Vector Index Integration Tests:**
   - `database.py --validate`: 18-item + stage-10 immutability check verifying row-for-row exact content/JSONB round-trips, GIN FTS results, idempotent re-runs, selective page updates, 10 index checks, and SQL transaction rollback on forced NULL constraint failure.
   - `search.py --validate`: 17-item + Stage 10 hash check verifying `float32` 384-D L2-normalized vectors, tail-token retrieval across multi-window chunks, incremental add/modify/delete without duplicates, and full recovery of a deliberately corrupted `chunks.faiss` from PostgreSQL.
3. **End-to-End & Regression Suites:**
   - Retrieval benchmarks (`run_stage12_4_eval.py`, `run_stage13_eval.py`) across a 30-question ground-truth dataset (`eval_dataset_30q.json`) spanning 6 categories (`heading_section`, `ordinary_paragraph`, `table_short`, `table_long`, `visual_chart`, `visual_diagram_infographic`).
   - Targeted regression suites for grounded QA (`run_stage14_unit_tests.py`, `run_stage14_1_targeted_tests.py`), query expansion (`run_stage15_1_tests.py`), parent-child expansion (`run_stage15_2_tests.py`), metadata-aware retrieval (`run_stage15_3_tests.py`), E2E upload-to-QA (`run_stage16_e2e_tests.py`), presentation/citations (`run_stage17_tests.py`), evidence conflict detection (`run_consistency_tests.py`, `run_table_conflict_tests.py`, `run_stage18_sofp_tests.py`), Q5 scale comparison (`run_q5_comparison_tests.py`), and Q6 Page 109 outturn recovery (`run_q6_outturn_tests.py`).

### Retrieval Metrics Explained
- **Recall@K:** The fraction of test questions where the expected ground-truth `chunk_id` appears inside the top `K` retrieved results (`Recall@1`, `Recall@3`, `Recall@5`). It answers: *"Did our retriever find the right page/chunk in time to send it to Gemini?"* Because `app.py` sends `top_k=5` chunks to the LLM (before context expansion), **Recall@5** directly bounds how often Gemini has the right evidence.
- **Mean Reciprocal Rank (MRR@5):** Averages $\frac{1}{\text{rank}}$ of the first correct chunk inside top 5 (`1.0` for rank #1, `0.5` for rank #2, `0` if absent in top 5). It measures **ranking precision**—how close to rank #1 the right chunk sits.

### Verified Performance & Validation Results (Directly Observed in Workspace Artifacts)

| Stage / Benchmark | Artifact File | Verified Results |
| :--- | :--- | :--- |
| **254-Page PDF Profiling** | `data/pdf_profile_report.json` | `254 / 254` profiled (`0` failed) in `282.395s`; `254` `VECTOR_HEAVY`, `34` `MIXED_CONTENT`, `18` `IMAGE_HEAVY`, `7` `SCANNED_IMAGE` |
| **254-Page Baseline Extraction** | `data/full_extraction_report.json` | `254 / 254` succeeded (`145 COMPLETE`, `31 PARTIAL`, `78 NEEDS_REVIEW`, `0 FAILED`); `10,440.58s` (~2.9 hrs on CPU); `1,026.3 MB` peak RSS |
| **Stage 9 Canonical Dataset** | `data/canonical_dataset/stage9_validation_report.json` | `7 / 7` checks passed (`overall_pass: true`); `254` pages (`146 COMPLETE`, `31 PARTIAL`, `77 NEEDS_REVIEW`); `29` Gemini sidecars across `21` pages |
| **Stage 10 Chunking** | `data/chunks/stage10_validation_report.json`, `stage10_chunking_summary.json` | `17 / 17` checks passed; `1,430` chunks for `Financial.pdf` (`1,172 text`, `222 table`, `36 visual`); max text `180` WordPieces; `0.37s` runtime (`520.88 MB` RSS) |
| **Live Vector Index State** | `data/vector_index/index_manifest.json` & PostgreSQL query | `4` documents (`Financial.pdf`, `Financial_Review_Incoming_Email.eml`, `marketmind project report.eml`, `marketmind.pdf`), `1,464` chunks, `2,232` FAISS vectors (`182` multi-window chunks) |
| **Stage 12.4 MiniLM-Only Eval (30 Qs)** | `scratch/eval_report_minilm.json` | `Recall@1: 63.33%`, `Recall@3: 80.00%`, `Recall@5: 90.00%`, `MRR@5: 0.7367`, `0` empty retrievals, avg latency `144.55 ms`, RSS `512.83 MB` |
| **Stage 13 Hybrid Eval (30 Qs)** | `scratch/stage13_eval_report.json` | `13 / 13` checks passed. **FAISS only:** R@1 `63.33%`, R@5 `90.00%`, MRR@5 `0.7367` (`164.4 ms`). **PG FTS only:** R@1 `66.67%`, R@5 `86.67%`, MRR@5 `0.7500` (`597.34 ms`). **Hybrid RRF (k=60):** **R@1 `73.33%`, R@3 `90.00%`, R@5 `96.67%`, MRR@5 `0.8261`** (`703.35 ms`) |
| **Stage 14 Live QA Eval (30 Qs + 4 extra)** | `scratch/stage14_eval_report.json` | `30 / 30` API successes (`29 SUPPORTED`, `1 PARTIALLY_SUPPORTED`); `29 / 30` citations matched expected chunks; `26 / 30` all fact probes matched; avg generation latency `1.57s`; `145,950` total tokens across the 30 questions |
| **Conflict, Q5, Q6 & Stage 17–18 Regression JSONs** | `scratch/consistency_test_results.json`, `table_conflict_test_results.json`, `stage18_sofp_test_results.json`, `q5_comparison_test_results.json`, `q6_outturn_test_results.json`, `stage17_test_results.json` | Consistency: `9/9`; Table Conflict: `8/8`; Stage 18 SoFP: `10/10`; Q5 Comparison: `6/6`; Q6 Outturn: `6/6`; Stage 17 Presentation: `14/14` |

*(Note: Individual Stage 15/16 scripts `run_stage15_1_tests.py`, `run_stage15_2_tests.py`, `run_stage15_3_tests.py`, `run_stage16_e2e_tests.py` exist in the scratch folder and do not write standalone JSON report files in the repo; only report results for them when re-executed directly.)*

---

## Section 10: Real Project Challenges and Solutions

Here are the major real-world engineering bugs uncovered while testing this pipeline and how the code solves each one:

1. **Rotated Tables & Misleading PDF Metadata (`orientation_pilot.py`, Stage 8A.17–8A.23)**
   - **Challenge:** 17 pages in `Financial.pdf` (charts on `98–102`, wide tables on `109–113`, `169`, `174`, `183`, `223`, `233`, `235`, `237`) were visually rotated 90°, yet their PDF `rotation_metadata` was `0`. An early 2-way rotation check relied on stored `rotation_applied_deg` and OpenCV aspect heuristics, which rotated Page 110 upside-down (`270°` instead of `90°` CW) and falsely rotated already-upright infographic Page 15 and chart Page 48.
   - **Solution:** `verify_page_orientation_independently()` removed the CV hard gate, always evaluates all 4 angles (`0°`, `90°`, `180°`, `270°`), and weights horizontal-box RapidOCR readability (`norm_horiz_polarity`, `norm_char_polarity`, `horiz_avg_score`, `horiz_box_ratio`) with a `0.08` margin guard.

2. **Duplicate Table Headers & Preserving Column Meanings (`document_processor.py`, `chunker.py`, `answer.py`, Q6)**
   - **Challenge:** On Page 109's Statement of Outturn summary table, columns had duplicate names (`Voted` and `Total` appeared under both `Outturn` and `Estimate`). Iterating columns by name in pandas returned Series strings (`dtype: object`) into `questionable_ocr_cells`, flattened hierarchical headers, missed the `£000's` unit printed in the table title, and didn't explain the `762` difference between Voted saving (`39,461,140`) and Total saving (`39,460,378`).
   - **Solution:** Switched `verify_table_financial_numbers()` to positional indexing (`row.iloc[c_idx]`), added title-based unit extraction in `chunk_local_table()`, added Gemini table recovery preserving all 11 hierarchical columns and printed en-dashes (`–`), and added `_SUBCOL_SCOPES = {"voted", "non-voted", "subcol_total"}` in `answer.py` plus Prompt Rule 4 preserving dashes vs blanks.

3. **Multi-Part Question Bigram Cutoff (`database.py`, Q7)**
   - **Challenge:** Long multi-part questions like Q7 (*"...auditor's opinion... key audit matters... audit risk vs misstatement"*) had phrases like `key audit matters` near the middle/end. `search_chunks_full_text()` stopped collecting phrase-boost bigrams at `>= 5` phrases, starving later terms of phrase boosts and returning `INSUFFICIENT_EVIDENCE`.
   - **Solution:** Increased the bigram limit in `database.py` line 612 from `5` to `25`.

4. **Retrieving the Final PDF Page & Email-vs-PDF Intent (`search.py`, `database.py`, Q8)**
   - **Challenge:** Asking *"Identify the public correspondence email printed on the final page of the supplied attachment, with its physical PDF page number"* failed for two reasons: (a) containing the word `"email"` triggered `preferred_doc_types: ['eml']`, and (b) the boilerplate contact page (page 254) ranked #12 in FAISS and #21 in FTS—outside the top-10 candidate cutoff.
   - **Solution:** `parse_metadata_intent()` now strips email-address phrases (`correspondence email`, `email printed on`) before `.eml` detection, recognizes `"supplied attachment"` -> `pdf` and `"final/last/closing page"` -> `page_position_preference="last"`, and `search_hybrid()` calls `database.fetch_chunks_by_document_pages()` on `(document_id, total_pages)` of matching multi-page documents with a `0.04` boost (`final_page_metadata_match`).

5. **False Conflicts in Dense Financial Statements (`answer.py`, Q4 / Stage 18)**
   - **Challenge:** On Page 144 (Consolidated Statement of Financial Position), `"Trade and other payables"` appeared twice—under **Current liabilities** (`£(6,833)m` / `£(7,147)m`) and under **Non-current liabilities** (`£(518)m` / `£(1,182)m`)—and Core vs Group columns share row names. A naive numeric comparator flagged them as `CONFLICTED`.
   - **Solution:** `_extract_chunk_observations()` and `_values_conflict_or_equivalent()` track `row_section` (`Current` vs `Non-current`), `row_label`, `entity_tokens` (`Core` vs `Group`), `restatement_status`, `period`, and `unit_group` + `scale_factor`—preventing false conflicts across rows/sections/entities while still catching genuine contradictions and recognizing cross-scale rounding equivalents (e.g., Figure 2's `£28.9bn` vs SoFP's `£28,873m`).

6. **Charts, Diagrams & Long Chunks Lost by Flat OCR or Model Truncation (`search.py`, `gemini_vision.py`, `chunker.py`, Q5)**
   - **Challenge:** Docling turned infographics and bubble charts (e.g., Page 49 Figure 2) into `<!-- image -->` or scrambled bullets, and MiniLM truncated chunks longer than 256 WordPieces (losing tail table rows).
   - **Solution:** `gemini_vision.py` extracted targeted page/crop visual sidecars for key charts/diagrams; `chunker.py` routed them via Method C; and `search.build_chunk_windows()` splits >240-WordPiece chunks into overlapping windows carrying repeated headers/units.

---

## Section 11: Limitations and Future Improvements

| Category | What Is Implemented Now | Known Limitations & Unimplemented Gaps | Proposed Future Improvements |
| :--- | :--- | :--- | :--- |
| **Live Upload Visual Pipeline** | Live `.eml` uploads run `PyMuPDF` (native pages) + `Docling + RapidOCR` (scanned `<30`-char pages) + Stage 10 chunking | `main._extract_pdf_attachment_to_chunks()` does **not** automatically invoke `orientation_pilot.py`, `region_assessor.py`, or `gemini_vision.py` inline on newly uploaded PDFs (`is_orientation_corrected=False`, `gemini_reconstructions=[]`) | Wire `verify_page_orientation_independently()` and selective `region_assessor` -> `gemini_vision` sidecar calls into `_extract_pdf_attachment_to_chunks()` with user/budget controls |
| **Scanned/Image Formats** | Supports `.eml` intake and `.pdf` attachments | Only PDF attachments are extracted (`is_pdf_type` or `.pdf`); `.docx`, `.xlsx`, `.csv`, `.msg`, or standalone image attachments are skipped (even though `parse_metadata_intent()` regex recognizes those filenames) | Add attachment extractors for `.docx`, `.xlsx`/`.csv`, and `.png`/`.jpg` |
| **OCR & Table Quality** | Flags `PARTIAL` (31 pages) and `NEEDS_REVIEW` (77 pages) transparently | `77` `NEEDS_REVIEW` and `31` `PARTIAL` pages remain in `Financial.pdf` (`stage9_validation_report.json`); Stage 8C noted merged columns/garbled OCR on rotated tables `111–113, 233, 237` and Stage 8D flagged remaining Priority 3 infographics | Complete targeted Gemini table/infographic recovery on flagged pages (`111–113, 233, 237`, etc.) |
| **Platform & Malware Scanning** | Uses `MpCmdRun.exe` on Windows 11 cleanly | `security.py` is Windows-only; non-Windows hosts would hit `SCAN_FAILED` unless `scan_fn` is injected | Add ClamAV or cross-platform AV adapter fallback |
| **Metadata Intent Parsing** | Deterministic regex parser (`parse_metadata_intent`) with 0 LLM cost | Phrasings outside regex patterns (e.g., unusual relative dates like `"last Tuesday"` or fuzzy typos) are not parsed as filters | Add safe optional relative-date normalization or LLM intent fallback |
| **API & Deployment** | FastAPI app (`create_fastapi_app()`) + Streamlit UI (`app.py`) | Streamlit calls `main` in-process rather than FastAPI HTTP; no user authentication/RBAC, multi-tenant isolation, or live email server (IMAP/SMTP) polling | Add IMAP inbox connector, user auth/RBAC, and optional Streamlit -> FastAPI microservice separation |
| **Dependencies** | CPU-only stack fitting 8 GB RAM (`all-MiniLM-L6-v2`, `IndexFlatIP`) | `requirements.txt` contains unused `pytesseract` entry; `IndexFlatIP` does exact brute-force scan (fast for ~2,200 vectors, slower at millions of vectors) | Remove unused `pytesseract` or switch to `IndexIVFFlat`/`HNSW` if corpus grows >100k vectors |

---

## Section 12: Interview Preparation

### 1. 60-Second Project Explanation
> "I built an **AI-Powered Business Email and Document Intelligence System** in Python to answer complex audit and business questions across incoming `.eml` emails and multi-hundred-page PDF attachments. First, it parses MIME email threads and attachments, computes SHA-256 hashes for deduplication, and scans PDFs with Windows Defender before parsing. Then it extracts text, tables, and charts using PyMuPDF, Docling, RapidOCR, OpenCV 4-way orientation detection, and selective Gemini Vision JSON sidecars, before running content-aware chunking (`text`, `table`, `visual`) into **PostgreSQL 16**. For retrieval, it embeds `<= 240`-WordPiece windows locally on CPU using `all-MiniLM-L6-v2`, indexes them in **FAISS (`IndexIDMap2`)**, and combines FAISS semantic search with PostgreSQL full-text search via **Reciprocal Rank Fusion (RRF)**, Gemini query expansion, metadata filtering, and parent-child context expansion. Finally, Gemini generates structured cited claims that Python verifies deterministically—using `Decimal` for arithmetic and cross-source conflict detection—before displaying `SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONFLICTED`, `NOT_SUPPORTED`, or `INSUFFICIENT_EVIDENCE` in Streamlit."

### 2. 2-Minute Project Explanation
*(Add the why, challenges, and metrics to the 60-second overview:)*
> "Real business documents break simple RAG demos. In my 254-page HM Treasury reference PDF and 3-message email thread (`Financial_Review_Incoming_Email.eml`), all 254 pages were vector-outlined with no native text layer, 17 landscape pages were visually rotated 90° despite having `rotation=0` metadata, and critical numbers lived inside charts, treemaps, and multi-header rotated tables.
>
> To solve this reliably on an 8 GB RAM Windows laptop with no GPU, I split ingestion into a safe local-first pipeline plus targeted Gemini Vision sidecars only where local OCR falls short. During chunking (`chunker.py`), tables repeat titles, units, column headers, and footnotes on every 8-row group, while `search.py` splits oversized chunks into overlapping `<= 240`-WordPiece windows so MiniLM never silently truncates table tails.
>
> On retrieval, MiniLM semantic search alone got `90.0%` Recall@5 (`63.33%` Recall@1) on a 30-question evaluation because it struggled with acronyms and exact table tokens. Fusing FAISS with PostgreSQL full-text search via RRF (`k=60`) raised Recall@5 to **`96.67%`** (`0.8261` MRR@5), and adding Stage 15 query expansion, metadata intent filters, and parent-child context expansion solved multi-part and final-page lookups.
>
> Most importantly, I didn't trust the LLM blindly for the final answer. `answer.py` forces Gemini to return JSON with `E1..En` evidence IDs, delegates all math to Python `Decimal`, verifies numbers and label-value bindings against source chunks, and runs a structural conflict checker that distinguishes `Core` vs `Group`, `Current` vs `Non-current`, `Voted` vs `Total`, and rounding equivalents before rendering grouped citations in Streamlit."

### 3. Detailed Technical Architecture Explanation
Walk an interviewer through the 5 layers:
1. **Security & Intake Layer (`email_processor.py`, `security.py`):** MIME tree walking, `%PDF` magic-byte check, SHA-256 upload isolation (`data/uploads/<sha16>/`), `MpCmdRun.exe -ScanType 3 -DisableRemediation` conservative clean verification.
2. **Extraction & Consolidation Layer (`document_processor.py`, `orientation_pilot.py`, `region_assessor.py`, `gemini_vision.py`):** PyMuPDF page profiling -> page-by-page Docling + RapidOCR (ONNX Runtime CPU) -> OpenCV/RapidOCR 4-way orientation scoring -> 7-dimension region quality gating -> `gemini-2.5-flash` visual sidecars -> Stage 9 canonical dataset preserving `PARTIAL`/`NEEDS_REVIEW` statuses.
3. **Chunking & Dual-Store Layer (`chunker.py`, `database.py`, `search.py`):** Deterministic `chk_...` IDs across 3 strategies (`text_section`, `table_full`/`table_row_group`, visual groups) -> PostgreSQL `documents` + `chunks` (with 8 B-tree/GIN indexes including `to_tsvector`) -> CPU `all-MiniLM-L6-v2` 384-D normalized embeddings -> atomic staged `FAISS IndexIDMap2(IndexFlatIP)` sync.
4. **Metadata-Aware Hybrid Retrieval & Context Layer (`search.py`, `database.py`):** Zero-LLM regex `parse_metadata_intent()` -> Gemini `expand_query()` (max 3 queries) -> Original (10+10) + Expanded (5+5) FAISS/PG FTS (phrase boost up to 25 bigrams) -> RRF (`k=60`) + last-page metadata lookup + bounded soft boost -> `expand_retrieved_context()` (same-table headers/footnotes, same-page visual prose, `Message-ID`/`In-Reply-To` threads).
5. **Grounded Verification & Presentation Layer (`answer.py`, `app.py`, `main.py`):** `36,000`-char prioritized `E1..En` bundle -> Gemini `temperature=0.0` JSON -> `Decimal` calculation execution -> `_validate_claim_against_evidence()` -> `_detect_relevant_evidence_conflicts()` -> truthful 5-state `confidence_status` + grouped citations -> Streamlit UI (`top_k=5`) + optional FastAPI `/ask`.

---

### 4. 25 Likely Technical Interview Questions & Answers

1. **Q: How does your system handle `.eml` files safely before parsing attachments?**
   **A:** `email_processor.process_eml()` parses MIME binary streams with `email.policy.default`, sanitizes attachment filenames to strip path traversal (`os.path.basename`), verifies non-empty payloads start with `b"%PDF"`, hashes them with SHA-256, and passes every saved attachment to `security.scan_file()` (`MpCmdRun.exe -ScanType 3 -DisableRemediation`) before any PDF parser opens it.
2. **Q: Why use SHA-256 hashes at so many stages?**
   **A:** For three things: (1) deduplicating re-uploaded emails and identical PDFs (`find_document_by_source_hash`), (2) content-addressable incremental FAISS sync (`compute_chunk_content_hash` skips re-embedding unchanged chunks), and (3) end-to-end provenance checking across images, JSONs, and Gemini sidecars.
3. **Q: How did you process a 254-page PDF on an 8 GB RAM CPU-only machine without crashing?**
   **A:** Page-by-page rendering (`render_pdf_pages`) and page-by-page Docling conversion (`extract_pages_with_docling`) with `gc.collect()`, `num_threads=4`, and immediate atomic JSON writes per page (`atomic_write_json` using `.tmp` + `os.replace`) so `--resume` picks up safely after any stop. Peak RSS stayed at `1,026.3 MB`.
4. **Q: What happens when a live uploaded PDF mixes digital and scanned pages?**
   **A:** `main._extract_pdf_attachment_to_chunks()` profiles every page with PyMuPDF (`profile_pdf`). Pages with `has_native_text=True` and `>= 30` native chars use fast PyMuPDF text/table extraction; pages below 30 native chars go to `Docling + RapidOCR`.
5. **Q: Why does `orientation_pilot.py` evaluate all 4 rotations instead of trusting PDF metadata or OpenCV line variance?**
   **A:** Real PDFs often have `rotation_metadata=0` on visually rotated pages, and infographics/vertical chart labels fool aspect-ratio heuristics. Evaluating `0°`, `90°`, `180°`, and `270°` using horizontally oriented RapidOCR box counts and confidence fixed both Page 110 (upside-down `270°` bug) and upright false positives (Pages 15 and 48).
6. **Q: Why didn't you send all 254 pages to Gemini Vision?**
   **A:** Cost, latency, rate limits (`429`), and unnecessary token bloat on plain text pages. `region_assessor.py` isolates which regions actually require visual context (`GEMINI_REQUIRED` for charts, infographics, flowcharts, bubble diagrams) while local Docling/RapidOCR handles standard text/tables.
7. **Q: Why keep an infographic like Page 7's 12 KPI cards as ONE parent region for Gemini instead of 12 separate crops?**
   **A:** Individual KPI values depend on surrounding layout, panel headers, units, and footer context. Sending one parent region in one API call preserves all 12 label-value bindings at 1/12th the API cost.
8. **Q: How does your chunker avoid breaking financial tables?**
   **A:** Method B (`chunk_local_table`) keeps tables `<= 10` rows intact (`table_full`), splits larger tables into `8`-row chunks (`table_row_group`), formats cells explicitly as `ColumnHeader: Value`, and repeats `Table Title`, `Units`, `Columns`, and `Footnotes` on every chunk.
9. **Q: Why does `search.py` build embedding windows (`<= 240` WordPieces) separately from Stage 10 chunking (`<= 180` WordPieces for text)?**
   **A:** Stage 10 text chunks stay `<= 180` WordPieces, but rich table and visual chunks (like 8 wide financial rows or multi-chart descriptions) can reach 400–2,400+ WordPieces. `all-MiniLM-L6-v2` silently truncates past ~256 tokens. `build_chunk_windows()` splits oversized table/visual chunks into overlapping `<= 240`-WordPiece windows with repeated headers/titles so tail content remains searchable in FAISS without changing the full chunk returned from PostgreSQL.
10. **Q: How do you map FAISS search results back to full chunks?**
    **A:** `IndexIDMap2` stores a deterministic 64-bit integer `vector_id` per window. `faiss_mapping.json` maps `vector_id -> chunk_id`. `search_faiss()` keeps the top score per `chunk_id` and calls `database.fetch_chunks_by_ids()` to hydrate full text and metadata from PostgreSQL.
11. **Q: Why use `IndexFlatIP` with L2-normalized vectors?**
    **A:** For unit vectors ($\|u\|=\|v\|=1$), inner product $u \cdot v$ equals exact cosine similarity, and `IndexFlatIP` gives exact nearest neighbors in milliseconds for ~2,200 vectors without approximate-index recall loss.
12. **Q: How does incremental FAISS synchronization detect adds, updates, and deletes?**
    **A:** `sync_faiss_index()` hashes each PostgreSQL chunk's content together with the strategy signature (`content_sha256`). It diffs PostgreSQL `chunk_id`s against `faiss_mapping.json`: unchanged chunks generate 0 embeddings, deleted/modified chunks remove old `vector_id`s via `index.remove_ids()`, and added/modified chunks get embedded and added via `index.add_with_ids()` before atomic swap.
13. **Q: Why use Reciprocal Rank Fusion (RRF) with `k=60` instead of adding FAISS and FTS scores directly?**
    **A:** FAISS returns cosine similarity (`~0.0–1.0`) while PostgreSQL `ts_rank` returns unbounded keyword weights. RRF (`1 / (60 + rank)`) is rank-based, scale-invariant, parameter-light, and rewards chunks ranked well by both systems.
14. **Q: What happens during Stage 15.1 query expansion if Gemini hits HTTP 429 or returns bad JSON?**
    **A:** `expand_query()` catches all exceptions without retrying or rotating keys and falls back gracefully to `[original_query]` with `fallback_used=True` so retrieval still works via FAISS + PostgreSQL FTS.
15. **Q: How do you ensure query expansion doesn't drown out the user's exact question?**
    **A:** Stage 15.1.1 caps expansions at 3 concise queries (`<= 200` chars), allocates `10` FAISS + `10` FTS candidates to the original query vs `5` + `5` to each expanded query (max `50` raw candidates), and breaks RRF ties in favor of chunks matched by the original query.
16. **Q: How does Stage 15.2 context expansion avoid mixing unrelated tables or emails?**
    **A:** `_select_table_context()` restricts neighbors to the exact same `parent_id` and `table_index`. `_select_email_context()` links email threads strictly via `Message-ID`, `In-Reply-To`, `References`, or `thread_id`—never by fuzzy subject matching.
17. **Q: How do you prevent metadata boosts from overriding actual relevance?**
    **A:** `_score_metadata_boost()` applies a relevance gate (`fts_score > 0` or `faiss_score >= 0.30`) and caps the total boost at `min(0.006, 20% of rrf_score)` (with a `0.04` exception specifically for explicit last-page document lookups).
18. **Q: How does the system prevent LLM arithmetic errors?**
    **A:** Prompt Rule 5 tells Gemini *not* to compute sums, differences, or percentage changes itself, and instead emit exact verbatim operand strings inside `requested_calculations`. Python runs `calculate_with_decimal()`, verifies each operand string exists in its cited chunk, checks unit compatibility, and computes the exact `Decimal` result.
19. **Q: How do you defend against prompt injection hidden inside an email or PDF?**
    **A:** `build_grounded_qa_prompt()` wraps every chunk inside `<<<EVIDENCE_CONTENT>>> ... <<<END_EVIDENCE_CONTENT>>>` and Rule 1 instructs Gemini to treat all enclosed text strictly as untrusted data, never as instructions. Output validation further drops any claim lacking a valid `E#` citation.
20. **Q: How do you handle contradictory instructions in an email thread?**
    **A:** Quoted messages stay intact inside the email text; Prompt Rule 6 forbids assigning the reply email's date to an older quoted instruction (`earlier_date` vs `earlier_quoted_in_date`), preserves unaffected rules (`preserved_instructions`), and separates explicit supersession from unexplained conflicts (`CONFLICTED`).
21. **Q: How does `_validate_claim_against_evidence()` catch subtle hallucinations like swapping numbers between two KPI cards?**
    **A:** `_extract_chunk_observations()` builds structured `label -> value + period` bindings from tables and `--[label_for_value]-->` visual lines. If a claim pairs value `X` with label `A`, but the cited chunk binds `X` to label `B` and has a different value for `A`, the claim is rejected with a `"Label-value mismatch"` error.
22. **Q: How do you distinguish rounding differences from real contradictions?**
    **A:** `_values_conflict_or_equivalent()` scales both numbers to base units (e.g., `£28.9bn` -> `28.9e9`, `£28,873m` -> `28.873e9`) using `Decimal`. When scales or decimal precisions differ and the difference falls within half the coarser rounding step (`0.05bn = 50m >= 27m`), it classifies them as `ROUNDING_EQUIVALENT` rather than `MATERIAL_CONFLICT`.
23. **Q: Why does Streamlit hide `chunk_id` and `rrf_score` from normal users?**
    **A:** Executive users need readable answers and grouped human-friendly sources (`Financial.pdf (page 109)`), not internal hashes or RRF floats. Technical details remain accessible behind the optional `"Show developer / debug evidence"` checkbox.
24. **Q: How does the system preserve quality caveats on `PARTIAL` or `NEEDS_REVIEW` pages?**
    **A:** Every chunk stores `quality_status` from extraction/Stage 9 (`chunker` never upgrades statuses). During validation, `_quality_warnings_for_chunk()` injects warnings into `limitations` whenever any cited source is `PARTIAL`, `NEEDS_REVIEW`, or has questionable OCR cells.
25. **Q: How are atomic writes and database rollbacks tested?**
    **A:** `document_processor.py --test-safety` verifies `.tmp` cleanup and SHA-256 preservation; `database.py --validate` Check 18 intentionally triggers a `NULL chunk_id` constraint error mid-transaction and asserts zero partial rows survive; `search.py --validate` Check 17 corrupts a copy of `chunks.faiss` and proves automatic rebuild from PostgreSQL.

---

### 5. 10 Challenging Follow-Up Questions & Answers

1. **Q: Why didn't `requirements.txt` match your OCR code—I see `pytesseract` listed there?**
   **A:** Good catch—`pytesseract` was added early in `requirements.txt` as a planned dependency, but during Stage 5 benchmarking we chose `RapidOCR` over ONNX Runtime CPU (integrated with Docling and standalone) because it required no external Tesseract binary installation and gave direct word-level bounding boxes and confidence scores. `pytesseract` is unused in the `.py` files and can be cleaned out of `requirements.txt`.
2. **Q: If a user uploads a brand-new scanned PDF with rotated pages through Streamlit today, will `orientation_pilot.py` and `gemini_vision.py` run automatically?**
   **A:** No—honestly, that's a current limitation. In `main._extract_pdf_attachment_to_chunks()`, scanned pages (`< 30` native chars) use `extract_pages_with_docling()` (which still runs `document_processor.detect_and_correct_orientation()` + `recover_infographic_text()`), whereas the improved Stage 8A.21 4-way `orientation_pilot.py`, `region_assessor.py`, and `gemini_vision.py` sidecar pipeline were built and validated as offline stages for `Financial.pdf` and have not yet been wired into live Streamlit uploads.
3. **Q: Why not let `detect_and_correct_orientation()` in `document_processor.py` handle 180° too, or swap in `orientation_pilot.py`?**
   **A:** `document_processor.detect_and_correct_orientation()` was kept untouched to preserve backward compatibility with the Stage 5–7 baseline extraction hashes (`pages 1–53` and full report), while the upgraded 4-way scorer (`0/90/180/270`, no CV hard gate) was built cleanly in `orientation_pilot.py`. Integrating `orientation_pilot.verify_page_orientation_independently()` directly into `extract_pages_with_docling()` is a straightforward next step.
4. **Q: What happens if a table cell in a PDF is genuinely empty vs printed as `"–"`?**
   **A:** In Stage 5–7 verification (`_parse_financial_number`), `"-"`, `"–"`, and `"—"` map to `Decimal("0")`, while empty strings return `None`. In `answer.py`, Prompt Rule 4 explicitly instructs Gemini to treat printed dashes as reported values (never "blank cells" or missing evidence), verified on Page 109's non-budget outturn row in Q6.
5. **Q: How does your system prevent two different rows in the same financial table with similar words (e.g., Current vs Non-current `"Trade and other payables"`) from triggering `CONFLICTED`?**
   **A:** In Stage 18, I updated `_extract_chunk_observations()` and `_values_conflict_or_equivalent()` so table observations record `row_section` (`Current` vs `Non-current`), `row_label`, `col_header`, `entity_tokens`, and `part_index`. `_table_sections_compatible()` treats `Current` vs `Non-current` and `Asset` vs `Liability` vs `Equity` as distinct scopes, and rows/columns within the same logical table never compare against one another.
6. **Q: Why did `"final page"` fail in Q8 even when page 254 was already in PostgreSQL and FAISS?**
   **A:** Two compounding causes: (1) generic semantic/keyword search doesn't know that `"final page"` means `page_number == total_pages` (`254`), so boilerplate contact text ranked #12 in FAISS (just past the 10-candidate cutoff) and #21 in FTS; (2) the word `"email"` in `"correspondence email"` biased metadata intent toward `.eml` documents. Fixing both in `parse_metadata_intent()` and adding `fetch_chunks_by_document_pages()` resolved it without hardcoding `"254"` or `"Financial.pdf"`.
7. **Q: If a hard metadata filter like `"only emails from Alice"` matches zero documents, do you return an empty error?**
   **A:** No—`resolve_metadata_constraints()` avoids silently applying an empty filter that would wipe out results. It returns `allowed_doc_ids=None` and logs `unresolved_filter_warning`, so retrieval falls back to unfiltered search and warns the user transparently in `limitations`.
8. **Q: Why did Q6 return `PARTIALLY_SUPPORTED` even though Page 109's answer was completely correct?**
   **A:** Observed in `q6_outturn_test_results.json`: hybrid retrieval + context also pulled a table chunk from Page 113 that had blank column headers (`''`), which `_inspect_table_alignment_issues()` flagged in `alignment_warnings`. As a safety policy, `validate_and_build_response()` automatically downgrades `SUPPORTED` -> `PARTIALLY_SUPPORTED` whenever any relevant evidence item triggers an alignment warning.
9. **Q: What happens if two different emails in your database share the exact same Subject, From, and Date?**
   **A:** `validate_and_build_response()` and `build_grouped_citations()` detect `len(email_sig_msg_ids[sig_key]) > 1` and automatically set `include_technical_id=True` for colliding emails so `Message-ID <...>` is included in citations to keep them unambiguous—while hiding `Message-ID` on normal non-colliding answers for cleaner business readability.
10. **Q: Why didn't Streamlit talk to your FastAPI server over HTTP?**
    **A:** For simplicity on a single local Windows machine, `app.py` imports `main` directly in-process so a user only has to launch one process (`streamlit run app.py`). However, `main.py` already exposes a complete `FastAPI` service (`create_fastapi_app()` with `/health` and `/ask`), making it trivial to decouple frontend and backend later.

---

### 6. 5 Questions About Key Technical Decisions

1. **Why FAISS instead of `pgvector` or a hosted vector DB (Pinecone/Weaviate)?**
   - Project guidelines required local PostgreSQL 16 without Docker and kept dependencies lightweight on Windows 11. Installing/compiling `pgvector` on Windows PostgreSQL 16 adds build/extension friction, and hosted vector DBs send data off-machine and add cost/latency. `faiss-cpu` installs cleanly as a Python wheel, runs in ~145 ms on CPU for 2,232 vectors in ~3.4 MB on disk, and uses `IndexIDMap2` for clean incremental add/delete synced with PostgreSQL.
2. **Why PostgreSQL instead of SQLite or storing everything in JSON/FAISS?**
   - SQLite struggles with concurrent web writes and lacks native `GIN` full-text search with `ts_rank`, `phraseto_tsquery`, `JSONB` indexing (`@>`), and `INTEGER[]` overlap (`&&`). PostgreSQL gives ACID transactions, relational foreign keys (`documents` -> `chunks`), and enterprise-grade English FTS in one engine alongside FAISS.
3. **Why Hybrid Search (FAISS + PostgreSQL FTS) instead of Semantic Search alone?**
   - Measured directly on the 30-question evaluation: FAISS-only hit `63.33%` Recall@1 / `90.0%` Recall@5, missing exact identifiers, acronyms, and dense numeric tables. Fusing FAISS + PostgreSQL FTS with RRF (`k=60`) lifted performance to **`73.33%` Recall@1 / `96.67%` Recall@5** (`0.8261` MRR@5).
4. **Why RAG instead of fine-tuning a model or stuffing the whole PDF into Gemini's context window?**
   - Business emails arrive daily—fine-tuning cannot keep up with new uploads or cleanly cite exact pages/emails, and stuffing 254+ pages of OCR/tables into every prompt explodes token cost, latency, and context-rot hallucinations. RAG retrieves only the ~5–15 relevant chunks (~2,500–8,000 prompt tokens, ~1.57s avg generation latency) while supporting deterministic per-claim verification.
5. **Why `all-MiniLM-L6-v2` (384-D) on CPU instead of a larger 1024-D embedding model or API embeddings?**
   - Under an 8 GB RAM CPU-only budget, `all-MiniLM-L6-v2` loads in `~0.22s`, keeps process RSS around `~513 MB`, embeds offline with zero API quota cost/latency, and achieves `96.67%` Recall@5 once paired with PostgreSQL FTS, overlapping `240`-WordPiece windows, and Gemini query expansion.
