# Phase 2 Implementation Roadmap — Business Email & Document Intelligence System

**Status:** Analysis & Planning Only (No Code Changes Started)  
**Target Environment:** Windows 11, Python 3.10, Intel i5 CPU, 8 GB RAM, No Local GPU, No Docker, PostgreSQL 16 + FAISS CPU + Controlled Gemini 2.5 Flash Usage  
**Baseline Preserved:** Phase 1 complete (`EML`, `PDF`, `DOCX`, `XLSX`, `CSV`, `TXT`, `MD`; `4` production documents, `1,464` PostgreSQL chunks, `2,232` FAISS vectors untouched)

---

## 1. Current Architecture Assessment

The system already implements a clean, modular local-first pipeline orchestrated through `main.py` and exposed via Streamlit (`app.py`) and FastAPI (`create_fastapi_app()`):

```text
[EML Intake: email_processor.py]
    -> Format ID + Signature/Size/Macro Validation
    -> [Malware Scan: security.py (Windows Defender MpCmdRun.exe, fail-closed)]
    -> [Extraction: main.py + document_processor.py]
         |- Offline Financial.pdf Pipeline: render -> profile -> orientation_pilot.py
         |    -> Docling+RapidOCR -> region_assessor.py -> gemini_vision.py -> Stage 9 canonical_page_v1
         |- Runtime PDF Attachment (_extract_pdf_attachment_to_chunks):
         |    pymupdf native text/tables OR Docling when native_char_count < 30
         |- Runtime Multi-Format (DOCX/XLSX/CSV/TXT/MD): extract_document_units() -> canonical_page_v1
    -> [Chunking: chunker.py (Stage 10 Text/Table/Visual methods)]
    -> [Storage: database.py (PostgreSQL 16 + GIN FTS)]
    -> [Vector Indexing & Search: search.py (all-MiniLM-L6-v2 CPU + FAISS IndexIDMap2 + RRF + Stages 15.1–15.3)]
    -> [Grounded QA & Citations: answer.py (Decimal verification, conflict checks, grouped citations)]
```

**Architectural Strength:** Existing separation between canonical extraction (`canonical_page_v1`), deterministic Stage 10 chunking, PostgreSQL as permanent source of truth, incremental FAISS synchronization, and post-generation claim/numeric validation makes iterative Phase 2 upgrades low-risk without replacing core infrastructure.

**Critical Structural Finding:** Several advanced components built during Stages 8A–9 (`orientation_pilot.py`, `region_assessor.py`, `gemini_vision.py`, and Method C visual chunking) exist in the repository for the static `Financial.pdf` corpus, **but are not yet wired into live attachment processing inside `main._extract_pdf_attachment_to_chunks()`**.

---

## 2. Existing Capabilities (Verified Baseline)

1. **Multi-Format Intake & Security:**
   - Supports `.eml`, `.pdf`, `.docx`, `.xlsx`, `.csv`, `.txt`, and `.md` with extension/MIME/`filetype` validation, OOXML macro blocking (`vbaproject.bin`), disguised binary checks (`MZ`, `ELF`, NUL bytes), 50 MB limits, and fail-closed Windows Defender scanning (`security.scan_file`).
   - Inline MIME parts with filenames are separated cleanly from email bodies (`email_processor.extract_email_bodies`), and SHA-256 deduplication skips duplicate emails/attachments idempotently.
2. **Document Extraction & Provenance:**
   - Static `Financial.pdf` leverages 4-way orientation detection (`orientation_pilot.py`), region segmentation (`region_assessor.py`), selective Gemini Vision reconstruction (`gemini_vision.py` with `KEY_1..3` rotation rules, 429 quota-stop, and 503 retries), and Stage 9 canonical consolidation.
   - Multi-format extractors preserve DOCX native reading order and tables, XLSX multi-sheet boundaries (`unit_type="sheet"`), CSV auto-delimited tables, and Markdown GFM tables + fenced code blocks.
3. **Chunking, PostgreSQL & FAISS Search:**
   - `chunker.py` builds 180-wordpiece text chunks, header-repeated table row groups (`8–10` rows/chunk), and visual chunks.
   - `database.py` stores documents/chunks with JSONB metadata, `page_numbers` GIN indexes, and English FTS (`to_tsvector('english', content)`), verified by scoped Stage 11 + global integrity validation.
   - `search.py` runs `all-MiniLM-L6-v2` 384-d embeddings (`MAX_WINDOW_WORDPIECES = 240`, batch 32 on CPU), normalized `IndexFlatIP` FAISS search, Stage 15.1 Gemini query expansion (up to 3 queries; `10/10` original + `5/5` expanded candidate limits), Stage 15.2 parent-child/section/table/visual/thread expansion (`DEFAULT_MAX_CONTEXT_CHUNKS_TOTAL = 10`), and Stage 15.3 deterministic metadata filtering and bounded boosts (`MAX_METADATA_BOOST = 0.006`).
4. **Grounded Generation & Citations:**
   - `answer.py` enforces strict `<<<EVIDENCE_CONTENT>>>` grounding, Python `Decimal` arithmetic checks (`sum`, `difference`, `percentage_change`), table-observation conflict auditing (`_detect_relevant_evidence_conflicts`), numeric operand verification (`_verify_number_in_text`), and grouped citations (`Sheet '<name>'` for XLSX, document/section labels for DOCX/CSV/TXT/MD, and `page X` for PDFs).

---

## 3. Identified Limitations & Weaknesses

1. **Live Uploaded PDFs Bypass Existing Visual & Orientation Intelligence:**
   - `main._extract_pdf_attachment_to_chunks()` hardcodes `is_orientation_corrected: False` (line 360) and `gemini_reconstructions: []` (lines 276, 380). It neither calls `orientation_pilot.py` nor `region_assessor.py` / `gemini_vision.py`.
   - Any page with `native_char_count >= 30` uses `_extract_native_pdf_page_record()` (`page.get_text("text")` + `page.find_tables()`), losing charts, infographics, borderless financial tables, rotated tables, and multi-column reading order on newly uploaded PDFs.
2. **Weak Cross-Page & Multi-Page Continuation Handling:**
   - PDF tables continuing across page boundaries receive separate per-page `table_index` values and `parent_id`s, severing column header inheritance across pages.
   - `_select_text_context()` (`search.py` lines 2509–2519) only pulls `same_section_adjacent_text` within `abs(page - orig_pg) <= 1` and only when `same_parent` yields `<= 1` neighbor; long sections spanning 3+ pages, forward footnote references (`"see Note 14"`), and bidirectional email <-> attachment links are under-connected.
3. **Retrieval Ceiling & Identifier Sensitivity:**
   - `all-MiniLM-L6-v2` (384-d) has limited precision on dense tables, subtle comparative queries, and domain acronyms.
   - PostgreSQL FTS uses only `'english'` stemming (`to_tsvector('english', content)`), harming exact matching on codes/SKUs/identifiers (`INC-7742`, `TB(SC)`, `V-101`, `£28.9bn`), while retrieval lacks a CPU cross-encoder reranker over top fused candidates.
4. **Cross-Document Question Answering Bottleneck:**
   - Fixed `top_k=5` (`app.py`, `answer.DEFAULT_TOP_K`) and global un-diversified ranking allow one large document (e.g., 254-page PDF) to crowd out smaller relevant attachments/worksheets during cross-document comparisons or multi-attachment packages.
   - Metadata intent resolver checks explicit filenames/types well, but does not enforce per-document / per-email-thread representation or aggregate evidence cleanly across `N > 2` heterogeneous sources within `DEFAULT_MAX_CONTEXT_CHARS = 36000`.
5. **Numerical Verification & Spreadsheet Formula Gaps:**
   - `calculate_with_decimal()` supports only `sum`, `difference`, and `percentage_change` — lacking ratios, averages, scale normalization verification (`£bn` vs `£m` vs `£000`), and tabular row-sum sanity checks.
   - `extract_xlsx_document()` falls back to raw Excel formula text (`=SUM(...)`) when cached `data_only=True` values are absent (common in generated `.xlsx` files), without lightweight local formula evaluation or explicit un-evaluated formula uncertainty flags.
6. **Citation Granularity on Dense & Multi-Format Sources:**
   - Non-PDF sources lack cell/row/paragraph coordinate granularity (e.g., `Sheet 'EMEA_Sales'!A2:D3`, CSV row range `rows 2–15`, DOCX table index/paragraph range), and PDFs lack region/bounding-box highlighting links back to rendered crops.
7. **No Automated Continuous Benchmark Framework:**
   - Verification currently depends on ad-hoc stage scripts (`verify_stage2.py`, `test_multiformat.py`) without an automated regression suite scoring extraction fidelity, retrieval Recall@k/MRR/nDCG, and answer groundedness/numerical accuracy together.

---

## 4. Proposed Phase 2 Features (Improving Existing Modules)

| ID | Feature | Improves Existing Module(s) | Memory / Gemini Budget Impact |
|---|---|---|---|
| **P2-1** | **Wire Orientation Correction & Selective Region Assessment into Live PDF Pipeline** | `main.py`, `document_processor.py`, `orientation_pilot.py`, `region_assessor.py`, `gemini_vision.py` | **CPU:** +0.3–1.2s per rotated/visual PDF page (~150 MB RAM peak reuse of RapidOCR). **Gemini:** 0 calls for plain text/clean tables; 1 crop-level call ONLY when `region_assessor` flags `GEMINI_REQUIRED` (strict configurable per-document page cap, e.g., max 5–10 pages/upload). |
| **P2-2** | **Layout-Aware Native PDF Extraction & Cross-Page Table/Section Stitching** | `document_processor.py`, `main.py`, `chunker.py` | **CPU:** Uses PyMuPDF block/column ordering (`sort=True` + column clustering) & borderless-table heuristics (`0` new models). **RAM:** Negligible (`<50 MB`). |
| **P2-3** | **Cross-Document Diversity, Exact-Token Hybrid FTS & Lightweight CPU Reranking** | `database.py`, `search.py` | **CPU:** Optional cached tiny cross-encoder (e.g., `ms-marco-MiniLM-L-6-v2` ~85 MB on top-20 fused candidates takes `~0.25–0.45s` on i5 CPU) + additive `'simple'` FTS/trigram expression index in PostgreSQL. **Gemini:** `0` extra calls. |
| **P2-4** | **Bidirectional Email-Attachment & Cross-Page Reference Context Graph** | `search.py`, `database.py` | **CPU:** Deterministic PostgreSQL lookups resolving explicit `"Note X"` / `"Figure Y"` / `"parent_email"` <-> `attachment_document_ids` links (`0` extra RAM, `0` Gemini calls). |
| **P2-5** | **Extended Deterministic Numerical Engine & Safe Spreadsheet Formula Evaluator** | `answer.py`, `document_processor.py` | **CPU:** Python `Decimal` extension (`ratio`, `average`, `unit_scale_compare`, row-reconciliation) + safe read-only AST/openpyxl formula evaluator for basic Excel formulas (`SUM`, `AVERAGE`, `MIN`, `MAX`, `+ - * /`) with explicit uncertainty flags on unsupported formulas. |
| **P2-6** | **Fine-Grained Cell/Row/Region Citations & Visual Traceability** | `document_processor.py`, `chunker.py`, `answer.py`, `app.py` | **CPU/Storage:** Stores cell ranges (`A1:D10`), CSV row intervals, and PDF normalized bbox coordinates in existing `bounding_boxes` / `relationships` JSONB fields (backwards-compatible schema). |
| **P2-7** | **Unified Offline-First Evaluation Harness (Extraction + Retrieval + QA)** | New standalone runner `evaluate_phase2.py` + small golden fixtures | **CPU:** Runs locally on synthetic + representative benchmark queries (`Recall@k`, `MRR@k`, table cell F1, numeric exactness, citation precision, mocked + optional sampled live Gemini gate). |

---

## 5. Priority Order (Recommended Execution Sequence)

1. **Priority 1 — Live PDF Visual, Orientation & Layout Integration (`P2-1` + `P2-2`):** Biggest accuracy gap today; closes the disconnect between the offline `Financial.pdf` pipeline and live uploaded PDFs while staying within 8 GB RAM and strict Gemini caps.
2. **Priority 2 — Cross-Document Retrieval Diversity, Bidirectional Links & Exact-Token FTS (`P2-3` part 1 + `P2-4`):** Immediately enables reliable multi-document QA across emails, PDFs, DOCX, and XLSX without heavy ML model overhead.
3. **Priority 3 — Numerical Accuracy, Scale Verification & Spreadsheet Formula Resolution (`P2-5`):** Directly strengthens financial/business correctness where LLM errors carry high risk.
4. **Priority 4 — Cell/Row/Region Citation Traceability (`P2-6`):** Surfaces exact audit coordinates (`Sheet 'X'!rows 2–8`, `bbox`) across all formats.
5. **Priority 5 — Unified Evaluation Benchmark + Selective CPU Cross-Encoder Reranking (`P2-7` + `P2-3` part 2):** Quantifies gains empirically; only enable CPU cross-encoder reranking if benchmark `MRR@5` / `Recall@5` improves materially within `<500 ms` latency and `<300 MB` extra RAM.

---

## 6. Technical Implementation Approach (Incremental, Reuse-First)

1. **`P2-1` (Live Orientation & Region-Gated Vision):**
   - Refactor `orientation_pilot.py` so `correct_page_orientation(image_path, output_dir)` works cleanly for arbitrary uploaded `work_dir` images without referencing `data/rendered_pages/`. Run CV pre-screen (`measure_visual_text_orientation_cv`) on rendered PDF pages; only invoke full 4-way RapidOCR scoring on pages where CV flags rotation or native PDF text has vertical rotation matrix (`page.rotation != 0` or rotated spans), keeping portrait born-digital PDFs fast.
   - Refactor `region_assessor.py` entrypoints to accept generic `(pdf_path, page_num, raw_text, tables_data, rendered_img_path)` instead of `Financial.pdf` paths. In `main._extract_pdf_attachment_to_chunks()`, run region assessment on pages with images/vector drawings (`image_count > 0` or `drawing_count > 25`) or low confidence; route `GEMINI_REQUIRED` crops (up to a configurable `MAX_VISION_REGIONS_PER_DOC` budget in `.env`) to `gemini_vision.py`, falling back explicitly to `PARTIAL` + warning if quota (HTTP 429) or cap is reached.
2. **`P2-2` (Native Layout & Cross-Page Table Continuation):**
   - Enhance `_extract_native_pdf_page_record()` to reconstruct multi-column reading order via `page.get_text("blocks")` X/Y column clustering before feeding `_parse_markdown_blocks()`.
   - Add deterministic cross-page table continuation detector in `document_processor.py` / `chunker.py`: when page `P` ends with a table and page `P+1` starts with a table having identical column count & matching headers (or explicit `"continued"` marker), link them via shared `continued_table_group_id` inside `relationships` while keeping deterministic per-page `chunk_id` stability.
3. **`P2-3` & `P2-4` (Exact-Token Search, Cross-Document Quota Balancing & Bidirectional Links):**
   - Keep `to_tsvector('english', content)` intact; add a non-destructive `CREATE INDEX IF NOT EXISTS idx_chunks_content_fts_simple ON chunks USING GIN (to_tsvector('simple', content));` in `database.initialize_schema()` so `search_chunks_full_text()` scores both stemmed English concepts AND exact unstemmed tokens (`INC-7742`, `V-205`, `TB(SC)`).
   - Add per-document diversity balancing (`max_chunks_per_doc` / round-robin floor when multiple documents match in comparative/cross-document queries) before final `top_k` / `expand_retrieved_context()` cutoff, plus configurable context budget (`DEFAULT_MAX_CONTEXT_CHUNKS_TOTAL = 12–14` for multi-doc queries).
   - In `expand_retrieved_context()`, follow bidirectional links cleanly: chunk -> `source_references["parent_email"]["email_document_id"]`, email chunk -> `document_metadata["attachment_document_ids"]` intro/overview chunks, and explicit cross-page anchors (`"Note 14"`, `"Table 3"`, `"Schedule A"`).
4. **`P2-5` (Numerical Engine & Safe Formula Evaluation):**
   - Extend `answer.calculate_with_decimal()` with `ratio`, `average`, `weighted_average`, and `scale_conversion_check` (using `_normalize_unit_family` scales `k`, `m`, `bn` -> `10^3`, `10^6`, `10^9`), verifying computed rounding differences deterministically instead of trusting LLM prose.
   - In `document_processor.extract_xlsx_document()`, evaluate simple safe Excel formulas locally when cached values are missing (restricted AST evaluator supporting `SUM`, `AVERAGE`, `COUNT`, `MIN`, `MAX`, arithmetic over sheet cell coordinates), recording `"formula_evaluation": "local_safe_eval"` or explicit `"unevaluated_formula"` warnings when complex macros/external links exist.
5. **`P2-6` (Fine-Grained Citations):**
   - Store `"cell_range"` (e.g., `"A3:C5"`), `"row_range"` (e.g., `"rows 2-9"`), or normalized PDF `bbox` inside existing `relationships` / `bounding_boxes` JSONB fields so `answer.format_source_citation()` and `app.py` Debug View surface pinpoint coordinates (`metrics.xlsx, Sheet 'EMEA_Sales', rows 1-3`).
6. **`P2-7` (Evaluation Framework):**
   - Create `evaluate_phase2.py` running: (a) deterministic extraction assertions on complex PDF/XLSX/DOCX/CSV fixtures, (b) PostgreSQL+FAISS retrieval metrics (`Recall@1/3/5`, `MRR@5`, cross-document coverage), and (c) offline QA harness verifying numerical calculation exactness, citation precision, conflict detection, and abstention (`INSUFFICIENT_EVIDENCE`) with `0` required Gemini calls plus optional flagged live check.

---

## 7. Files & Modules Likely to Change

- **`config.py`**: Add optional Phase 2 settings (`ENABLE_RUNTIME_VISION`, `MAX_VISION_CALLS_PER_DOC`, `ENABLE_CROSS_ENCODER_RERANK`, `CROSS_ENCODER_MODEL`) with conservative CPU/budget defaults.
- **`document_processor.py`**: Generalized PyMuPDF column-aware native extraction, safe local XLSX formula evaluation, cell/row coordinate recording, and cross-page table continuation tagging.
- **`orientation_pilot.py` & `region_assessor.py`**: Expose stateless single-page/attachment helpers (`assess_and_correct_orientation()`, `assess_rendered_page_regions()`) decoupled from hardcoded `Financial.pdf` paths.
- **`main.py`**: Integrate orientation check, region assessment, budget-capped `gemini_vision` calls, and layout-aware PDF extraction into `_extract_pdf_attachment_to_chunks()`.
- **`chunker.py`**: Propagate cell/row ranges and `continued_table_group_id` into `relationships` without breaking `CHUNKING_VERSION = "stage10_v1"` determinism for existing data.
- **`database.py`**: Additive `'simple'` FTS index (`idx_chunks_content_fts_simple`) + dual FTS ranking in `search_chunks_full_text()` + cross-reference note lookup helper (zero destructive table alterations).
- **`search.py`**: Cross-document diversity balancing, bidirectional email <-> attachment / cross-page note expansion, and optional gated CPU cross-encoder reranking.
- **`answer.py`**: Expanded `Decimal` math operations, scale-conversion cross-checks, cell/row-range citation formatting, and multi-document evidence synthesis rules in `build_grounded_qa_prompt()`.
- **`app.py`**: Display multi-document retrieval coverage, PDF page crop/vision cost status (`EXTRACTED` vs `GEMINI_BUDGET_CAPPED`), and cell/row citations cleanly without UI redesign.
- **New Test/Eval Files:** `evaluate_phase2.py` (isolated benchmark suite) and updated `requirements.txt` (only if optional lightweight reranker/formula package is selected; standard `transformers`/`tokenizers`/`openpyxl` are already installed!).

---

## 8. Testing Strategy

All Phase 2 changes must pass automated isolated verification before touching production:

1. **Isolation Guarantee:** Use temporary PostgreSQL databases (e.g., `test_phase2_*_tmp`, dropped in `finally:`) and temporary FAISS directories; never alter `document_intelligence` (`1,464` chunks) or `data/vector_index/` (`2,232` vectors).
2. **Baseline Non-Regression Gates (Every Milestone):**
   - `verify_stage2.py`, `test_multiformat.py` (`25/25`), `verify_bugfixes.py` (`3/3`), `database.run_stage11_validation()` (scoped + global integrity), and read-only `Financial.pdf` Q1–Q9 retrieval checks.
3. **Extraction & Visual Benchmarks:**
   - Test rotated PDF tables (`90°`/`180°`/`270°` synthetic PDFs), multi-column PDFs, cross-page tables, Excel files with un-cached formulas, and budget-capped mock Gemini Vision calls.
4. **Retrieval & Cross-Document QA Benchmarks:**
   - Measure `Recall@1/3/5`, `MRR@5`, and **Cross-Document Source Coverage** on multi-attachment `.eml` queries requiring evidence from 3+ attachments simultaneously (e.g., email body + XLSX sheet + DOCX contract + PDF addendum).
5. **Memory & Latency Profiling (`psutil`):**
   - Assert peak RSS stays safely below `~3.5–4.5 GB` on Windows 11 (8 GB RAM system headroom for OS + PostgreSQL + Streamlit) and per-query local retrieval + reranking stays under `~2.0 seconds` on Intel i5 CPU.

---

## 9. Risks & Safeguards

| Risk | Impact | Concrete Safeguard |
|---|---|---|
| **Out-of-Memory (OOM) on 8 GB RAM** when running Docling + MiniLM + optional Cross-Encoder + Streamlit concurrently | System swap thrashing or process crash | Enforce lazy singleton caching + mutually exclusive batch phases (never load Docling OCR & cross-encoder simultaneously during ingestion), reuse existing `transformers` tiny models (`<100 MB` weights) or stick to RRF+FTS if RSS delta exceeds `400 MB`, keep batch size `<= 16–32`. |
| **Uncontrolled Gemini API Cost / HTTP 429 Quota Exhaustion** on multi-page uploaded PDFs | Failed extractions or unexpected billing | Default `GEMINI_REQUIRED` to strict visual-defect crops only (never whole text PDFs), enforce `MAX_VISION_CALLS_PER_DOC` (default `5`), stop immediately on HTTP `429` without key rotation (per `gemini_vision.py` policy), and fall back to `PARTIAL` local extraction cleanly. |
| **FAISS Index Compatibility Break** (`data/vector_index/`) | Production `2,232` vectors invalidated or corrupted | **Do not change embedding model (`all-MiniLM-L6-v2`, 384-d) or `INDEXING_STRATEGY_VERSION = "stage12_v1"`!** Phase 2 retrieval/FTS/reranking improvements operate cleanly at query time and additive PostgreSQL FTS index level without forcing a production FAISS rebuild. |
| **PostgreSQL Schema Migration Breaking Existing Rows** | `Financial.pdf` (`1,430` chunks) or `marketmind.pdf` regressions | Use additive DDL only (`CREATE INDEX IF NOT EXISTS ...`, optional JSONB keys inside `relationships`/`source_references`). Keep `NOT NULL` columns and `CHUNKING_VERSION` backward compatible. |
| **Over-Expansion Noise in Multi-Doc Context** | Confusing the LLM with irrelevant neighboring pages/attachments | Keep hard character cap (`DEFAULT_MAX_CONTEXT_CHARS = 36000`), relevance-gate expansion, preserve `original_match` vs `PARENT / RELATED CONTEXT` role tags, and validate all claims/numbers deterministically in `answer.validate_and_build_response()`. |

---

## 10. Estimated Implementation Time

| Milestone | Scope | Estimated Effort |
|---|---|---|
| **M1: Runtime PDF Orientation, Layout & Budgeted Vision (`P2-1` + `P2-2`)** | Refactor `orientation_pilot`/`region_assessor` entrypoints, column/cross-page PDF extraction, wire into `main.py` with unit tests | **1.5 – 2 days** |
| **M2: Hybrid Search, Exact FTS, Cross-Doc Diversity & Graph Expansion (`P2-3` + `P2-4`)** | Additive `'simple'` FTS index, cross-doc quota balancing, bidirectional email/attachment/note expansion, optional CPU reranker evaluation | **1.5 – 2 days** |
| **M3: Extended Numerical Verification, Safe XLSX Formulas & Traceable Citations (`P2-5` + `P2-6`)** | Extended `Decimal` operations + scale checks, safe local formula evaluation, cell/row/bbox citation formatting, minor `app.py` metadata badges | **1.5 – 2 days** |
| **M4: Unified Evaluation Harness & Full Regression Sign-off (`P2-7`)** | Build `evaluate_phase2.py`, construct cross-doc/visual/numerical benchmark dataset, run RAM/latency profiling & non-regression gates | **1 – 1.5 days** |
| **Total Estimated Phase 2 Effort** | Full end-to-end delivery & verification | **5.5 – 7.5 engineering days** |
