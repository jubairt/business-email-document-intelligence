# PHASE D.11 — Comprehensive Architecture, Performance Bottleneck & Future Optimisation Assessment

**Mode:** Strictly Analysis-Only (zero code, configuration, database, or FAISS modifications)  
**Target Environment:** Windows 11 | 8 GB RAM | 250 GB SSD | Python 3.10 | PostgreSQL 16.4 | No Docker  
**Date:** 2026-12-28

---

## 1. Executive Summary

- **Why the 254-page `Financial.pdf` takes ~90–174 minutes:** Measured telemetry in `data/full_extraction_report.json` proves that **>95% of wall-clock time** is consumed by **sequential, per-page CPU execution of Docling (`TableFormer` + `RapidOCR` via ONNX Runtime CPU)** inside `document_processor.extract_pages_with_docling()` (`10,440.58s` total; `avg = 50.18s/page`, `max = 146.60s/page`, `peak_rss = 1,026.3 MB`).
- **What is NOT the bottleneck:** PostgreSQL persistence (`database.py` already uses `psycopg2.extras.execute_values` batching), MiniLM embeddings (`search.py` already batches `batch_size=32`), and FAISS (`sync_faiss_index()` is already incremental via `content_sha256`).
- **Primary Architectural Opportunity:** Replacing the monolithic per-page `Docling(do_ocr=True, do_table_structure=True)` loop with **inexpensive OpenCV/PyMuPDF page classification + decoupled RapidOCR-first routing + conditional table-structure inference + bounded 2-worker execution + content-addressed page caching** can cut local 8 GB RAM processing time substantially without sacrificing any accuracy on the 10 regression pages (`17, 18, 22, 49, 51, 56, 76, 183, 200, 201`) or unseen documents.

---

## 2. Existing Architecture Diagram (Reconstructed from Source)

```mermaid
flowchart TD
    EML["EML Upload (app.py / main.py)"] --> EP["email_processor.process_eml()\nMIME parse, body, safe filenames"]
    EP --> SEC["security.scan_file()\nWindows Defender MpCmdRun.exe (Fail-Closed)"]
    SEC --> FMT{"Attachment Format"}
    FMT -->|"DOCX/XLSX/CSV/TXT/MD"| MFP["document_processor.extract_*_document()\nSequential local extraction"]
    FMT -->|"PDF"| PROF["document_processor.profile_pdf()\nPyMuPDF char/image/drawing count"]
    PROF --> ROUTE{"native_char_count < 30\nor rotation suspected?"}
    ROUTE -->|"No (>=30 chars, upright)"| NAT["main._extract_native_pdf_page_record()\nPyMuPDF native text & tables"]
    ROUTE -->|"Yes (<30 chars or rotated)"| REND["Render 200-DPI PNG + orientation_pilot\n(OpenCV + RapidOCR polarity)"]
    REND --> DOC["document_processor.extract_pages_with_docling()\nSequential page-by-page Docling + RapidOCR + TableFormer (CPU)"]
    NAT --> REG["region_assessor.assess_in_memory_page()\n+ optional Gemini Vision (budgeted, off by default)"]
    DOC --> REG
    REG --> COMP["assess_structural_completeness() +\nreconstruct_cross_page_tables()"]
    MFP --> CHK["chunker.chunk_single_page()\nDeterministic SHA-256 chunk IDs"]
    COMP --> CHK
    CHK --> PG["database.py\nBatched execute_values() -> PostgreSQL 16.4"]
    PG --> FAISS["search.sync_faiss_index()\nMiniLM-L6-v2 (batch=32) -> FAISS IndexIDMap2"]
```

---

## 3. Actual Processing Pipeline & Component/Dependency Analysis

| Stage | Module & Entry Point | Input → Output | Execution | Expensive Resource |
|---|---|---|---|---|
| 1. EML Intake | `email_processor.py:process_eml()` | `.eml` → body text + attachment files | Sequential | Disk I/O |
| 2. Malware Scan | `security.py:scan_file()` | File path → `CLEAN` / blocked | Sequential subprocess | `MpCmdRun.exe` process spawn |
| 3. PDF Profile | `document_processor.py:profile_pdf()` | PDF → char/image/drawing counts | Sequential (`0.05s` on 1p) | Lightweight PyMuPDF |
| 4. Orientation | `orientation_pilot.py:correct_rendered_image_orientation()` | 200-DPI PNG → upright PNG + deg | Sequential | OpenCV + up to 4x RapidOCR CPU |
| 5. Docling + OCR | `document_processor.py:extract_pages_with_docling()` | Upright PNGs → markdown + tables + OCR | **Sequential per page** (`converter.convert`) | **Heavy CPU (`50.18s/pg` avg)** + `1.0 GB` RSS |
| 6. Region & Vision | `region_assessor.py` + `gemini_vision.py` | Page/crop → structured JSON | Sequential (`ENABLE_RUNTIME_VISION=false` default) | Network latency + API quota |
| 7. Matrix / Diagram | `matrix_geometry.py`, `diagram_extractor.py` | Image/OCR → bars, legends, connectors | Sequential | Fast OpenCV (`<0.5s/pg`) |
| 8. Chunking | `chunker.py:chunk_single_page()` | Canonical JSON → deterministic chunks | Sequential | WordPiece tokenizing (CPU, fast) |
| 9. PostgreSQL | `database.py` (`execute_values`) | Chunks → `documents`, `chunks`, `table_row_search` | Batched SQL | Fast local DB I/O |
| 10. FAISS Sync | `search.py:sync_faiss_index()` | Changed/new chunks → `chunks.faiss` | Incremental, `batch_size=32` | MiniLM CPU inference (fast) |

---

## 4. Performance Bottleneck Investigation (Evidence-Backed)

### A. PDF Processing (`main.py:537–590`, `document_processor.py:2855–2923`)
- **Sequential per-page Docling calls:** `extract_pages_with_docling()` iterates `for page_num in pages_to_process:` and calls `converter.convert(str(working_img))` one image at a time. On `Financial.pdf` (`254` scanned pages, `0` native chars on target pages), all `254` pages hit this loop (`avg = 50.18s/pg`, `total = 10,440.58s` in `full_extraction_report.json`).
- **Always-on TableFormer (`do_table_structure=True`):** Docling runs deep-learning table structure inference on **every** Docling page—even pure-prose or cover pages without tables.

### B. OCR (`main.py:548–567`, `orientation_pilot.py`, `document_processor.py:2837`)
- **Duplicate RapidOCR initialization & execution:** `main.py` initializes `shared_ocr = RapidOCR(...)` for `orientation_pilot` (`L564`), runs up to 4-way OCR polarity checks on rotated/ambiguous pages, **discards** the recognized text/boxes, and passes the upright PNG to Docling, which initializes its **own** `RapidOCR` instance and re-OCRs the full page from scratch.
- **Full-page OCR on mixed pages:** No region-only OCR crop path exists for pages that need OCR only inside a chart/diagram.

### C. Gemini Vision (`main.py:744–860`, `gemini_vision.py`)
- **Region-level cropping IS implemented** (`_crop_region_to_png()` + `region_assessor.assess_in_memory_page()`), and `ENABLE_RUNTIME_VISION=false` by default (`MAX_VISION_CALLS_PER_DOC=5`). When enabled, calls are sequential HTTP requests with up to 4 retries (`503` backoff).

### D. Tables, Diagrams & Charts (`matrix_geometry.py`, `diagram_extractor.py`, `document_processor.py`)
- `matrix_geometry.py` (`<0.2s/pg`) and `diagram_extractor.py` are fast OpenCV routines. `reconstruct_cross_page_tables()` is linear in page count (`O(P)`). No quadratic bottleneck here.

### E. Chunking, Embeddings, PostgreSQL & FAISS (`chunker.py`, `database.py`, `search.py`)
- **Confirmed NOT bottlenecks:** `database.py` batches via `execute_values(..., page_size=batch_size)`; `search.py` batches embeddings (`batch_size=32`) and skips unchanged chunks via `content_sha256` in `sync_faiss_index()`.

### F. CPU, RAM & I/O on 8 GB Windows 11
- `full_extraction_report.json` measured `peak_rss_mb = 1,026.3 MB` for sequential Docling+RapidOCR. Running `4+` separate Python processes each loading Docling + TableFormer + RapidOCR + MiniLM (`~1 GB` each) would exceed `8 GB` RAM alongside Windows 11 + PostgreSQL and trigger heavy SSD paging.

---

## 5. Evaluation of Architectural Approaches (A–H)

- **A. Intelligent Page Classification (Recommended):** Extend `profile_pdf()` with fast OpenCV line/table-grid/colour-density prescreening on a low-DPI (`100 DPI`) thumbnail *before* invoking Docling or `TableFormer`. Skip `TableFormer` on prose-only scanned pages!
- **B. Adaptive Extraction Pipeline (Recommended):**
  - Native digital text (`>= 30` chars, upright, no tables) → PyMuPDF only (`<0.05s/pg`).
  - Scanned prose-only page (no grid/column-table cues) → **Direct RapidOCR + layout line grouping** (`~1–3s/pg` vs `50s/pg` Docling+TableFormer!).
  - Scanned page with table cues → Docling `TableFormer` (or `matrix_geometry` for collapsed colour matrices).
  - Visual/diagram/chart regions → `region_assessor` + cropped `diagram_extractor` / budgeted `gemini_vision`.
- **C. Parallel Page Processing (Bounded Hybrid):**
  - **Do NOT** use `ProcessPoolExecutor` with `>= 4` Docling workers on 8 GB RAM (risks OOM/swapping).
  - **Use:** `1–2` bounded CPU workers for OCR/Docling (or shared in-process ONNX session + `ThreadPoolExecutor(max_workers=2)` for I/O-bound Gemini Vision & PNG rendering), keeping peak RSS under `~2.5 GB`.
- **D. Region-Level Vision Processing:** Already implemented in `main.py` (`_crop_region_to_png`); extend with content-hash caching (`crop_sha256`) so identical crops are never sent twice.
- **E. Incremental & Content-Addressed Processing:** Key page caches by `(page_sha256, extractor_version, orientation_deg)` so re-runs only reprocess modified pages.
- **F. Optimised Embedding Pipeline:** Keep `batch_size=32` and `240`-wordpiece windows; add an in-memory singleton model cache across sequential uploads in Streamlit/FastAPI so `all-MiniLM-L6-v2` is not reloaded per request.
- **G. Efficient Storage:** Keep PostgreSQL 16.4 (`execute_values`) + incremental FAISS `IndexIDMap2`; avoid full-table re-reads during `sync_faiss_index()` when only one document was added.
- **H. Pipeline Orchestration:** Lightweight Python `concurrent.futures` + per-page JSON checkpointing (already partially present via `extracted_pages/page_XXX.json`) is far preferable to Celery/Airflow/Docker under the current constraints.

---

## 6. Three Future Architecture Proposals & Comparison

- **Option 1 — Local Optimised Architecture (Windows 11, 8 GB RAM, No Docker):** Decouple RapidOCR from Docling for non-table scanned pages, reuse `orientation_pilot`'s RapidOCR output, gate `TableFormer` behind fast OpenCV table-presence detection, batch Docling calls (`batch_size=8–16`), cache Vision crops by SHA-256, and cap CPU workers at `2`.
- **Option 2 — Hybrid Local + Cloud Architecture:** Keep EML intake, Windows Defender, PyMuPDF, chunking, and PostgreSQL local; offload heavy scanned-PDF OCR/table parsing & Vision to cloud APIs (Gemini Vision / Document AI) and/or cloud embedding APIs via bounded `ThreadPoolExecutor`.
- **Option 3 — Scalable Production Architecture (Future Enterprise):** S3/Blob object storage, queue-backed stateless worker pools (GPU/multi-core OCR workers + separate Vision workers), managed PostgreSQL + pgvector/Qdrant, Prometheus/OpenTelemetry observability, and dead-letter retry queues.

| Metric | Option 1 (Local Optimised) | Option 2 (Hybrid Local + Cloud) | Option 3 (Scalable Production) |
|---|---|---|---|
| **Processing speed (254p)** | Fast (estimated `3–6x` faster) | Very Fast (API-parallelised) | Fastest (horizontally scaled) |
| **RAM requirements** | `2.0–3.5 GB` (fits `8 GB`) | `1.0–2.0 GB` local | `8–32+ GB` per cloud worker |
| **Infrastructure cost** | \$0 (existing hardware) | Moderate (per-page API fees) | High (cloud compute + storage) |
| **Complexity** | Low–Moderate | Moderate | High |
| **Scalability** | Single-document / low concurrency | Medium | High (multi-tenant) |
| **Maintenance** | Low | Moderate | High |
| **Privacy** | Maximum (100% local except optional Vision) | Mixed (scanned pages sent to cloud) | Controlled by VPC/cloud tenancy |
| **Extraction quality risks** | Low (if table detector has high recall) | Low–Moderate (API schema drift) | Low |

---

## 7. Performance Modelling (254-Page `Financial.pdf`)

- **Measured Baseline (`data/full_extraction_report.json`):** `10,440.58s` (~174 min) total (`avg = 50.18s/pg`, `peak_rss = 1,026.3 MB`). User-reported recent run: **~90 minutes** (`~21s/pg` effective with partial native/cached/skipped stages).
- **Scenarios (Estimates — require benchmarking on actual hardware):**
  - **Conservative (skip `TableFormer` on non-table scanned pages + reuse `orientation_pilot` OCR):** ~**25–45% reduction** (High confidence; zero accuracy risk if table prescreen is conservative).
  - **Moderate (decoupled RapidOCR for prose pages + Docling only on table/complex pages + 2-worker bounded pool + cached models):** ~**50–70% reduction** (Medium confidence; requires regression verification across all 10 critical pages).
  - **Aggressive (Option 2/3 cloud-parallel OCR & Vision):** ~**75–90% reduction** (Medium confidence; constrained by Gemini RPM/TPM quotas).
- **Proposed Benchmark Methodology (Do Not Execute Now):** Instrument per-stage wall-clock timers (`profile_s`, `render_s`, `orientation_s`, `ocr_s`, `docling_table_s`, `vision_s`, `chunk_s`, `pg_s`, `faiss_s`), `psutil` peak RSS, Vision call count, and extractor-routing counts across a 20-page representative slice (including pages `17, 18, 22, 49, 51, 56, 76, 183, 200, 201`).

---

## 8. Prioritised Optimisation Roadmap

| Priority | Recommendation | Expected Benefit | Complexity | Risk | Infra Change? | Accuracy Impact |
|---|---|---|---|---|---|---|
| **P1** (High impact, Low complexity) | Reuse `orientation_pilot` RapidOCR results & singleton `RapidOCR`/`MiniLM` instances | Eliminates duplicate OCR & model reloads | Low | Low | No | None |
| **P1** (High impact, Low complexity) | Cache Vision crops & page results by SHA-256 + extractor version | Zero redundant work on retries/re-runs | Low | Low | No | None |
| **P2** (High impact, Moderate complexity) | Gate Docling `TableFormer` (`do_table_structure`) behind fast OpenCV table-line/column prescreening | Major CPU savings on prose-only scanned pages | Moderate | Low–Med | No | Preserved if recall-biased |
| **P2** (High impact, Moderate complexity) | Bounded `2`-worker pipeline + `ThreadPoolExecutor` for I/O (Vision/render) | Overlap CPU OCR with I/O without exceeding 8 GB RAM | Moderate | Moderate | No | None |
| **P3** (Architectural redesign) | Decoupled RapidOCR-first extractor for non-table scanned pages (Docling reserved for tables/complex layouts) | Largest local speedup (`50s/pg` → `~2–5s/pg` on prose) | High | Moderate | No | Must pass all 10 regression pages |
| **P4** (Future scalability) | Cloud worker pool + object storage + `pgvector`/Qdrant | Multi-document enterprise throughput | High | Moderate | Yes (Cloud) | None |

---

## 9. Accuracy & Regression Protection Strategy

Every optimisation must pass:
1. All **10 `Financial.pdf` regression pages** (`17, 18, 22, 49, 51, 56, 76, 183, 200, 201`) verifying PDF-position vs. printed-page mapping, negative parentheses, `£`/`$`/`€` units, chart legends, Figure 12 connectors, Page 183 14+4+3 rows & 14 bars, and `pp. 200–201` continuity.
2. All **64 unit tests**, **13 unique regression tests**, **5 pytest integration tests**, and **unseen-document E2E validation**.

---

## 10. Direct Answer to Final Question

> *"If we redesigned this system today while preserving all its existing capabilities, what would be the most efficient architecture for processing a 254-page complex financial PDF on the current hardware, and what would the future scalable architecture look like?"*

- **On Current Hardware (Windows 11, 8 GB RAM, CPU-only, No Docker):**
  Use an **Adaptive, Content-Addressed 2-Worker Pipeline**:
  1. Fast PyMuPDF + low-DPI OpenCV prescreening classifies every page in `<1s` total.
  2. Upright digital pages (`>=30` chars) stay on PyMuPDF; rotated/scanned prose pages use **one shared RapidOCR pass** (reusing orientation-check OCR) without invoking Docling `TableFormer`.
  3. Only pages with detected table/grid/multi-column cues invoke Docling `TableFormer` (or `matrix_geometry` for colour matrices), and only `GEMINI_REQUIRED` cropped regions invoke Gemini Vision—capped at `2` CPU workers so peak RAM stays safely around `2–3 GB`.
- **Future Scalable Architecture:**
  Move to a **Decoupled Event-Driven Pipeline** with object storage for PDFs/renders, separate stateless worker pools (GPU/multi-core OCR + `TableFormer` workers, async I/O Vision workers, batched embedding workers), managed PostgreSQL + vector store, and SHA-256 page/region caching so a 254-page report processes in parallel across dozens of workers in seconds to a few minutes.
