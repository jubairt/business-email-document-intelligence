# PHASE D.12 — Complete Extraction Pipeline Investigation, PyMuPDF Role Verification & Optimised Architecture Design

**Mode:** Strictly Read-Only Investigation & Architecture Design (zero code, config, DB, or FAISS changes)  
**Target Hardware:** Windows 11 | 8 GB RAM | 250 GB SSD | Python 3.10 | PostgreSQL 16.4 | No Docker  
**Date:** 2026-12-28

---

## 1. Executive Summary

1. **PyMuPDF IS already implemented first** (`document_processor.profile_pdf()` at `L401`, called by `main.py:524`). On digital PDFs (`native_char_count >= 30`), `main.py` extracts text, column-sorted blocks, and `page.find_tables()` via PyMuPDF without invoking Docling or rendering 200-DPI PNGs (`main.py:351–459`).
2. **Why `Financial.pdf` still takes 90–174 minutes:** `Financial.pdf` is a **254-page image-only scanned PDF** (`native_char_count = 0` on all 10 audited pages). Therefore, PyMuPDF finds `0` characters on every page and routes **all 254 pages** to `document_processor.extract_pages_with_docling()`, which calls `converter.convert(str(working_img))` **sequentially one page at a time** with `do_ocr=True` and `do_table_structure=True` (`TableFormer`) on CPU.
3. **Verified Duplication:** `main.py` initializes a `RapidOCR` instance for `orientation_pilot`, `extract_pages_with_docling()` initializes a second `RapidOCR` instance + Docling initializes its own internal `RapidOCR`, `recover_infographic_text()` re-runs `RapidOCR` on pages with `<!-- image -->` or `<150` chars, and `matrix_geometry.reconstruct_collapsed_grid_tables(..., ocr_engine=None)` initializes another `RapidOCR` instance on collapsed grid tables.

---

## 2–3. Complete Current Architecture & Source-Code Evidence

```mermaid
flowchart TD
    A["1. EML Intake\nemail_processor.process_eml()"] --> B["2. Malware Scan\nsecurity.scan_file() (MpCmdRun.exe)"]
    B --> C["3. PDF Profile (PyMuPDF)\ndocument_processor.profile_pdf() (L401)\nNO rendering; char/img/drawing counts"]
    C --> D{"4. Routing Gate\nmain.assess_visual_complexity() (L298)\nnative_char_count < 30?"}
    D -->|"No (>=30, upright)"| E["5a. PyMuPDF Native\nmain._extract_native_pdf_page_record() (L351)\nget_text('blocks') + find_tables()"]
    D -->|"Yes (<30 or rotated)"| F["5b. Render 200-DPI PNG + Orientation\nmain._render_single_pdf_page_to_png() (L282)\norientation_pilot (OpenCV + RapidOCR)"]
    F --> G["6. Sequential Docling Loop\ndocument_processor.extract_pages_with_docling() (L2744)\nconverter.convert(img) (do_ocr=True, do_table_structure=True)"]
    G --> H["7. Fallback Re-OCR & Grid Repair\nrecover_infographic_text() (L2929)\nmatrix_geometry.reconstruct_collapsed_grid_tables() (L2949)"]
    E --> I["8. Region Gate & Optional Vision\nregion_assessor + gemini_vision (default OFF)"]
    H --> I
    I --> J["9. Completeness & Cross-Page Links\nassess_structural_completeness() + reconstruct_cross_page_tables()"]
    J --> K["10. Chunk -> PG (execute_values) -> FAISS (IndexIDMap2, batch=32)"]
```

| Stage | File & Line | Frequency | Conditional? | Output Reused? |
|---|---|---|---|---|
| EML + Attachment Acquisition | `email_processor.py:process_eml` | 1x / EML | No | Yes |
| Windows Defender Scan | `security.py:scan_file` | 1x / attachment | No | Gate only |
| PyMuPDF Profiling | `document_processor.py:401` | 1x / PDF (visits all pages) | No | Yes (routing + dims) |
| Complexity Routing | `main.py:298` | 1x / page | No | Yes |
| 200-DPI Render | `main.py:282, 548` | Per low-text / rotated page | Yes | Yes (orientation + Docling + Vision) |
| Orientation Check | `orientation_pilot.py`, `main.py:551` | Per low-text / rotated page | Yes | Image reused; **OCR text discarded** |
| Docling + RapidOCR + TableFormer | `document_processor.py:2834–2923` | **Per `docling_pages` page sequentially** | Yes (`<30` chars or rotated) | Yes |
| Infographic Re-OCR | `document_processor.py:2929` | Conditional (`<!-- image -->` or `<150` chars) | Yes | Appended to markdown |
| Collapsed Grid Repair | `document_processor.py:2949` | Conditional (1x1 collapsed table) | Yes | Replaces collapsed table |
| Region Assessment & Vision | `main.py:744–860` | Conditional (`ENABLE_RUNTIME_VISION=false`) | Yes | Appended to `gemini_reconstructions` |
| Cross-Page Continuity | `main.py:910–940` | 1x / PDF | No | Tagged on table chunks |
| Chunking | `chunker.py:chunk_single_page` | 1x / page | No | Yes |
| PostgreSQL Upsert | `database.py:635, 726` | Batched (`execute_values`) | No | Yes |
| MiniLM + FAISS Sync | `search.py:681, 822` | Incremental (`batch_size=32`) | Only changed/new chunks | Yes |

---

## 4. PyMuPDF Implementation Audit (All 13 Questions)

1. **Where called:** `document_processor.py:401` (`profile_pdf`), `main.py:253` (`_detect_native_text_rotation_deg`), `main.py:282` (`_render_single_pdf_page_to_png`), `main.py:351` (`_extract_native_pdf_page_record`).
2. **Native text:** Yes (`page.get_text("blocks")`, `page.get_text("text")`, `page.get_text("dict")`).
3. **Images:** `profile_pdf()` inspects image bboxes and `image_coverage_ratio`; it does not OCR images.
4. **Renders pages:** Yes, `_render_single_pdf_page_to_png(..., dpi=200)` (`main.py:548`) renders PNGs **only** when `comp["needs_docling"]` (`<30` chars), `pdf_rot != 0`, or `native_rot_suspected` (or lazily when Vision needs a crop).
5. **Tables:** Yes, for native digital pages (`>=30` chars) via `page.find_tables()` (`main.py:378`).
6. **Identifies scanned pages:** Yes (`native_char_count < 30` or `SCANNED_IMAGE`/`IMAGE_HEAVY`).
7. **Distinguishes native vs image-only:** Yes (`assess_visual_complexity()` at `main.py:298`).
8. **Coverage metrics:** Yes (`image_coverage_ratio`, `drawing_coverage_ratio`, `native_char_count`, `text_block_count`).
9. **Per-page vs whole-doc:** Classifies **each individual page** (`prof_by_pg`).
10. **Zero extractable text:** Cannot extract text from image-only scans (PyMuPDF only reads PDF text streams, not pixels); routes page to Docling+RapidOCR.
11. **Mixed text + scanned images:** If `>=30` native chars, stays on PyMuPDF native path and triggers `needs_region_assessment` (`main.py:336`) if image/drawing thresholds are met.
12. **Reuse vs re-render:** PyMuPDF renders the 200-DPI PNG once (`main.py:548`), `orientation_pilot` writes `page_XXX_upright.png`, and Docling reads that PNG directly (`ImageFormatOption`)—Docling does **not** re-render the PDF itself.
13. **Output lifecycle:** Native PyMuPDF output is used directly for `>=30`-char pages; on `<30`-char pages, PyMuPDF's profile + rendered PNG are reused downstream.

---

## 5–8. Scanned-PDF, Page-by-Page, OCR Duplication & TableFormer Investigation

- **How a 10-page scanned PDF executes today:**
  1. `profile_pdf()` visits pages 1–10 (`~0.1s` total), sees `0` chars on all 10.
  2. Loop `1..10` (`main.py:537`): renders page 1 PNG → runs `orientation_pilot` → renders page 2 PNG → runs `orientation_pilot` → ... → page 10.
  3. `extract_pages_with_docling([1..10])` (`document_processor.py:2855`): initializes `DocumentConverter` + `RapidOCR`, then loops `page 1` (`converter.convert(png1)` = RapidOCR + Layout + TableFormer) → `page 2` → ... → `page 10` sequentially.
  4. Waits for all 10 pages before `reconstruct_cross_page_tables()`, `chunk_single_page()`, `database.py`, and `search.sync_faiss_index()`.
- **Verified OCR Duplication:**
  - `orientation_pilot` runs RapidOCR (up to 4 rotations) and discards the text.
  - `Docling` runs RapidOCR again on the full upright PNG (`do_ocr=True`).
  - `recover_infographic_text()` (`L2929`) runs RapidOCR a **third** time if `<!-- image -->` or `<150` chars.
  - `matrix_geometry.reconstruct_collapsed_grid_tables()` (`L2949`) passes `ocr_engine=None`, running RapidOCR a **fourth** time on collapsed tables.
- **Unconditional TableFormer:** `PdfPipelineOptions(do_ocr=True, do_table_structure=True)` (`L2834–2836`) runs `TableFormer` on **every** Docling page regardless of whether any table exists.

---

## 9–10. Performance Bottleneck & 90-Minute vs. 174-Minute Discrepancy

| Operation | Frequency (254p Scanned) | Time / Op (Measured / Status) | Total Time | Evidence |
|---|---|---|---|---|
| PyMuPDF `profile_pdf` | 1x doc (254p) | ~`0.05s/1p` (`NOT MEASURED` 254p) | Est. `<2s` | `data/pdf_profile_report.json` |
| Page rendering (200 DPI) | 254p | `NOT MEASURED` separately | Est. `~15–30s` | `main.py:548` |
| Orientation detection | 254p (CV + selective OCR) | `NOT MEASURED` separately | Included in live run | `main.py:551` |
| Docling + RapidOCR + TableFormer | 254p sequential | **`50.18s/pg` avg (`146.60s` max)** | **`10,440.58s` (174 min)** | `data/full_extraction_report.json` |
| Gemini Vision | `0` (`ENABLE_RUNTIME_VISION=false`) | `NOT MEASURED` in batch | `0s` | `main.py:759` |
| Chunking / PG / MiniLM / FAISS | 1x doc (`1,425` chunks) | `NOT MEASURED` in 254p live log | Fast (batched) | `database.py:635`, `search.py:822` |

- **Why 90 minutes vs. 174 minutes (`10,440.58s`):**
  - `10,440.58s` (`174 min`) is the **measured** Stage 5 offline batch extraction report (`data/full_extraction_report.json`, `2026-12-11`, all 254 pages with `Docling + RapidOCR + TableFormer`, `peak_rss = 1,026.3 MB`).
  - `~90 minutes` is the **user-observed live Streamlit run** under different CPU/thermal conditions and without extra Stage 5 validation/output overhead. Both are dominated by the exact same sequential CPU `Docling + RapidOCR + TableFormer` loop.

---

## 11–14. Proposed Adaptive Architecture & Hardware Feasibility (8 GB RAM)

```mermaid
flowchart TD
    IN["1. Fast PyMuPDF Profile + Low-DPI OpenCV Prescreen\n(Text chars + Gridlines + Colour density)"] --> CLS{"2. Multi-Label Page Classification"}
    CLS -->|"Digital Prose (>=30 chars, no table)"| R1["PyMuPDF Native (<0.05s/pg)"]
    CLS -->|"Scanned Prose (no grid/table cues)"| R2["Shared RapidOCR-Only + Layout Grouping\n(Skip TableFormer!)"]
    CLS -->|"Table Cues Detected"| R3["Docling TableFormer (Shared OCR)\nOR matrix_geometry (colour matrix)"]
    CLS -->|"Diagram / Chart / Mixed"| R4["diagram_extractor + region_assessor\n+ SHA-256 Cached Gemini Vision Crops"]
    R2 -->|"Low confidence / <threshold"| R3
    R1 & R2 & R3 & R4 --> MERGE["Cross-Page Continuity + Completeness Gate\n-> Chunk -> PG (execute_values) -> FAISS"]
```

- **Shared OCR:** Note that Docling `ImageFormatOption` in the current version runs its own internal `RapidOcrOptions`; therefore, **skipping Docling entirely on prose-only scanned pages** (using a single shared `RapidOCR` instance whose output is also reused by `orientation_pilot`, `recover_infographic_text`, and `matrix_geometry`) delivers the biggest win without fighting Docling's internals.
- **Controlled Concurrency (8 GB RAM):** Cap at **`2` CPU workers** (each Docling/OCR worker uses `~0.8–1.1 GB` RSS → `~2.2 GB` total, safe alongside Windows 11 + PostgreSQL 16.4) + `ThreadPoolExecutor(max_workers=2)` for I/O (Vision/rendering). Set `OMP_NUM_THREADS=2` / `num_threads=2` per worker to avoid CPU thrashing.
- **Content-Addressed Caching:** Key per-page intermediate JSON/OCR by `(page_image_sha256, extractor_version, orientation_deg)`.
- **Completeness Safeguards:** Every fast-route page still passes `assess_structural_completeness()`; any low-confidence OCR, fragmented column layout, or missed table triggers automatic fallback to full `Docling TableFormer`.

---

## 15. Performance Estimates (Clearly Labeled Estimates — Not Benchmarks)

| Scenario | Est. Time (254p Scanned) | Est. Reduction vs 90–174m | Key Assumptions |
|---|---|---|---|
| **Conservative** (Reuse `orientation_pilot` OCR in `recover_infographic_text`/`matrix_geometry` + skip `TableFormer` on obvious prose pages) | **~55–105 min** | **~30–40%** | ~40–50% of pages lack table cues |
| **Moderate** (Decoupled `RapidOCR`-only for prose pages + `Docling TableFormer` only for table pages + `2` bounded workers + cached models) | **~22–45 min** | **~65–75%** | `RapidOCR`-only ~2–4s/pg vs Docling `50s/pg`; `2` workers ~1.6x |
| **Ambitious** (Cloud OCR/Document AI + async Vision workers + local chunk/PG/FAISS) | **~4–10 min** | **~90%+** | Network bandwidth & API RPM/TPM sufficient |

---

## 16–18. Risks, Roadmap & Target Files

- **Top Risk:** False-negative table prescreening skipping `TableFormer` on borderless tables. **Mitigation:** Bias the OpenCV + aligned-number column detector toward high recall, and auto-fallback to Docling if `assess_structural_completeness()` detects misaligned columns.
- **Target Files for Future Implementation (Phase D.13+):** `main.py` (`_extract_pdf_attachment_to_chunks`), `document_processor.py` (`profile_pdf`, `extract_pages_with_docling`), `orientation_pilot.py` (return OCR boxes for reuse), `matrix_geometry.py` (accept shared `ocr_engine`).

---

## Explicit Answers to Your 12 Final Questions

1. **Have I already implemented PyMuPDF first? Exactly what does it do?** **Yes (verified fact).** `document_processor.profile_pdf()` runs first on every PDF to count native characters, fonts, images, drawings, and rotation without rendering. On pages with `>=30` native chars, `main._extract_native_pdf_page_record()` extracts text blocks and `page.find_tables()` directly.
2. **Since my PDF is scanned, what happens after PyMuPDF finishes?** **Verified fact:** PyMuPDF finds `0` native chars (`<30`), so `main.py` renders a 200-DPI PNG, runs `orientation_pilot`, and sends every page to `extract_pages_with_docling()`.
3. **Is OCR being executed more than once?** **Yes (verified fact).** `orientation_pilot` runs RapidOCR and discards the text; Docling runs RapidOCR again; `recover_infographic_text()` and `matrix_geometry` (`ocr_engine=None`) can run RapidOCR a 3rd/4th time on the same page.
4. **Is Docling processing every page regardless of page type?** **Verified fact:** For digital PDFs (`>=30` chars), Docling is skipped. For scanned PDFs (`<30` chars, like `Financial.pdf`), **yes**, Docling processes every scanned page regardless of whether it is simple prose or a complex table.
5. **Is TableFormer running unnecessarily on pages without tables?** **Yes (verified fact).** `PdfPipelineOptions(do_ocr=True, do_table_structure=True)` runs `TableFormer` on every Docling page.
6. **Does the current system process pages sequentially?** **Yes (verified fact).** Both `main.py` and `extract_pages_with_docling()` process pages sequentially in `for` loops, and wait for all pages before cross-page linking, chunking, PG, and FAISS.
7. **What exactly would change in the optimised architecture?** Fast OpenCV table/layout prescreening routes scanned prose pages to a single shared `RapidOCR` pass (skipping `TableFormer`), reserves `Docling TableFormer` for pages with table cues, reuses `orientation_pilot` OCR boxes, and uses `2` bounded workers.
8. **Would the optimised architecture still inspect every page?** **Yes.** Every page still gets lightweight PyMuPDF + low-DPI prescreening and `assess_structural_completeness()`.
9. **Would it preserve all tables, diagrams, charts, text and scanned content?** **Yes**, provided table prescreening is recall-biased and `assess_structural_completeness()` triggers Docling fallback on any uncertain page, verified against all 10 `Financial.pdf` regression pages and unseen E2E tests.
10. **Which changes would give the greatest performance improvement?** (1) Skipping Docling `TableFormer` on non-table scanned pages (using shared `RapidOCR` instead), (2) reusing `orientation_pilot` OCR results, and (3) `2`-worker bounded concurrency.
11. **Can these improvements work on my 8 GB RAM Windows laptop?** **Yes**, as long as worker count is capped at `2` (`~2.2–3.0 GB` peak RSS) and models (`RapidOCR`, `MiniLM`) are shared/cached rather than duplicated across many processes.
12. **What should be implemented first, and what must be benchmarked before proceeding?** **First:** Benchmark a 20-page slice (`17, 18, 22, 49, 51, 56, 76, 183, 200, 201` + 10 prose/table pages) with per-stage timers (`render`, `orientation`, `RapidOCR`, `Docling`, `TableFormer`), then implement **shared `RapidOCR` reuse** and **conditional `TableFormer` gating**.
