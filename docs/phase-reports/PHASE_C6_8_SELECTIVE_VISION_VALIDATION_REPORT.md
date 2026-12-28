# Phase C.6.8 — Selective Gemini Vision Validation and Visual Reconstruction Report

## 1. Executive Summary

Selective runtime Gemini Vision (`gemini-2.5-flash`, `ENABLE_RUNTIME_VISION=true`, `MAX_VISION_CALLS_PER_DOC=5`) was validated end-to-end in an isolated environment against the real target pages of `reference_docs/Financial.pdf` (**Pages 17, 49, 51, 183, 200, and 201**).

- **Real Vision execution:** `4` live `gemini-2.5-flash` Vision calls were triggered selectively (Pages `17`, `49`, `51`, `183`; Pages `200` and `201` used `0` Vision calls). `3` calls succeeded (`Pages 17, 51, 183`) and `1` call failed transiently (`Page 49` after `3` attempts on `SERVICE_UNAVAILABLE`).
- **Critical pipeline bugs found & fixed:**
  1. `chunker.py` previously dropped Gemini's recovered `tables` whenever `local_tables` was non-empty—including when `local_tables` only contained a collapsed `1x1` blob (Page 183).
  2. `document_processor.py` now inspects `gemini_reconstructions` (`uncertain_items`, recovered `tables`/`visual_elements`) inside `assess_structural_completeness()` and wires `order_two_column_ocr_blocks()` + `pair_spatial_label_values()` into `extract_pages_with_docling()`.
  3. `main.py` now records full Vision API telemetry (`model_name`, `attempts_made`, `retry_count`, `processing_time_seconds`, token counts) in `canon_page["gemini_reconstructions"]` and `documents.metadata["vision_telemetry"]`.
- **Production safety:** Production PostgreSQL (`4` documents, `1,464` chunks) and FAISS (`2,232` vectors) remained completely untouched.

---

## 2. Existing Pipeline Inspection

Before any edits, inspection of `document_processor.py`, `region_assessor.py`, `main.py`, `gemini_vision.py`, and `chunker.py` established:
- `main.py` already called `region_assessor.assess_in_memory_page()` and `gemini_vision.extract_visual_page()` for `GEMINI_REQUIRED` regions when `enable_runtime_vision=True`, appending results to `canon_page["gemini_reconstructions"]`.
- `chunker.py` already read `page_record.get("gemini_reconstructions")`, **but** dropped `vr["tables"]` whenever `local_tables` was non-empty (blocking Page 183 matrix table recovery).
- `order_two_column_ocr_blocks()` and `pair_spatial_label_values()` were defined in `document_processor.py` (Phase C.6.7) but not yet wired into `extract_pages_with_docling()`.

---

## 3. Actual Vision Integration Status (Files Modified)

- **[chunker.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/chunker.py)** (`chunk_single_page` / `_build_visual_chunks`, [lines 632–646](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/chunker.py#L632-L646)): Only deduplicates Gemini's recovered tables when `local_tables` contains at least one non-collapsed (`> 1` column or `> 1` row) table.
- **[document_processor.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/document_processor.py)** (`assess_structural_completeness()`, [lines 1142–1168](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/document_processor.py#L1142-L1168); `extract_pages_with_docling()`, [lines 2183–2194](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/document_processor.py#L2183-L2194)): Validates Vision `uncertain_items` and table/element recovery in `assess_structural_completeness()`, and wires `order_two_column_ocr_blocks()` and `pair_spatial_label_values()` into Docling's visual-item recovery path.
- **[main.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/main.py)** (`_extract_pdf_attachment_to_chunks()`, [lines 525–527](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/main.py#L525-L527), [lines 773–825](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/main.py#L773-L825), [lines 955–957](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation project/document-intelligence-system/main.py#L955-L957)): Records per-call Vision telemetry on canonical pages and `documents.metadata["vision_telemetry"]`.

---

## 4. Isolated Environment Details

- **Source Subset:** 6 physical pages (`17, 49, 51, 183, 200, 201`) extracted from `reference_docs/Financial.pdf` into a temporary PDF (`financial_target_pages.pdf`) wrapped in a temporary `.eml`.
- **Isolated PostgreSQL DB:** `test_phase_c6_8_vision` (dropped after test).
- **Isolated FAISS Index:** Temporary directory (`vec_dir`), `ENABLE_RUNTIME_VISION=true`, `MAX_VISION_CALLS_PER_DOC=5`.

---

## 5. Page 17 Results (Incident Timeline)

- **Original extraction:** Merged month headings (`May July`, `August September`), interleaved left/right November boxes, no icon/category mapping (`PARTIAL`).
- **New extraction (`P001_R003`, `infographic`):** Live Gemini Vision (`SUCCESS`, `2` attempts, `28.368s`, `8,077` tokens) produced `chk_a096c83b8bcab24c` (`infographic_group/visual`, `vis_st=RUNTIME_VISION_COMPLETE`), recovering timeline nodes with positions and events (`[el_01:flowchart_node] May | desc=Timeline month`, `[el_02:flowchart_node] Sale of NatWest shares via directed buyback, raising £1.24 billion.`).
- **Final quality status:** `PARTIAL` (conservative, reflecting remaining OCR/timeline complexity).

---

## 6. Page 49 Results (£28.9bn Source — Figure 2)

- **Original extraction:** `Figure 2: HM Treasury Group Assets as at 31 March 2025 (£bn)` text + summary table.
- **New extraction (`P002_R004`, `bubble_diagram`):** Live Gemini Vision call `FAILED` with `SERVICE_UNAVAILABLE` after `3` attempts (`20.745s`), so `vis_st=NONE`. Docling + RapidOCR fallback preserved `5` chunks (`chk_2ab75092507869ed`, `chk_08e2ab5d02262438`, `chk_a31992064fd2188d`, etc.) containing Figure 2's context and risk table.
- **Final quality status:** `NEEDS_REVIEW` (honest downgrade; API failure was not hidden).

---

## 7. Page 51 Results (Figure 4 Treemap Infographic)

- **Original extraction:** RapidOCR detached bottom-right labels (`NIC`, `GIAA`, `OBR`) from `£4m`, `£3m`, `£6m` (`PARTIAL`).
- **New extraction (`P003_R002`, `chart`):** Live Gemini Vision (`SUCCESS`, `2` attempts, `18.952s`, `3,532` tokens) produced `chk_969d2319ceb78746` (`chart_group/visual`, `vis_st=RUNTIME_VISION_COMPLETE`), preserving `Figure 4: Grant in Aid funding (£m)` and node bindings (`NWF £59m (value=59 £m)`, etc.), alongside `3` text chunks (`4` total).
- **Final quality status:** `PARTIAL`.

---

## 8. Page 183 Results (Complex Colour-Coded Matrix)

- **Original extraction:** Falsely marked `COMPLETE` with a collapsed `1x1` table (`headers=["0"]`, `rows=[[...]]`), losing the 5-colour legend (`FVtPL asset`, `FVtPL liability`, `Amortised cost asset`, `Amortised cost liability`, `Provision`) and `2025`–`2064` year-span bars.
- **New extraction (`P004_MATRIX01`, `chart`):** Routed to Gemini Vision (`SUCCESS`, `2` attempts, `16.237s`, `3,883` tokens) and preserved in `chk_9a1751b2ca62a75e` (`chart_group/visual`, `vis_st=RUNTIME_VISION_COMPLETE`), recovering structured table columns (`Table Title: EU Financial Settlement - Summary`, `Units: £m`, `Columns: Article | Brief Description | SoFP Area | Gross discounted payments (£m) 2024-25 | Gross discounted payments (£m) 2023-24 | ...`), alongside the local collapsed table chunk (`chk_56e9ffe74df7b26e`).
- **Final quality status:** `NEEDS_REVIEW` (never falsely marked `COMPLETE`).

---

## 9. Pages 200–201 Results (Cross-Page Table `6,583`)

- **Vision calls used:** `0` (not routed to Vision).
- **Cross-page continuity:** `reconstruct_cross_page_tables()` automatically linked Page `200` (`chk_2db193b84da1571c`) and Page `201` (`chk_fb177917a456c92b`) under `continued_table_group_id = db15e12d93c5174f_ctbl_005_002`, preserving `Units: In £m`, headers (`At 31 March 2025 | At 31 March 2024`), and `Short-term deposits` / `Total assets bearing credit risk` (`6,583`).
- **Final quality status:** `NEEDS_REVIEW` (preserving OCR cell review flags on those dense financial tables).

---

## 10. Before-and-After Comparison

| Page | Baseline (No Vision) | Phase C.6.8 (Selective Vision) |
|---|---|---|
| Page 17 | `PARTIAL`, merged months / interleaved text | `PARTIAL`, Vision `infographic_group` timeline nodes recovered |
| Page 49 | `NEEDS_REVIEW`, OCR text/table only | `NEEDS_REVIEW` (Vision 503 recorded honestly; OCR chunks preserved) |
| Page 51 | `PARTIAL`, detached treemap labels | `PARTIAL`, Vision `chart_group` recovered (`NWF £59m`, etc.) |
| Page 183 | **False `COMPLETE`**, collapsed `1x1` blob | **`NEEDS_REVIEW`**, Vision `chart_group` structured matrix recovered |
| Pages 200–201 | `continued_table_group_id=None` | **`continued_table_group_id` linked** (`0` Vision calls) |

---

## 11–13. PostgreSQL, FAISS & Retrieval Validation (Isolated)

- **PostgreSQL (`test_phase_c6_8_vision`):** `27` chunks total (`26` PDF + `1` EML), `27` distinct `chunk_id`s, `page_coverage_preserved=True`.
- **FAISS:** `63` vectors indexed (`faiss_ntotal=63`, multi-window embeddings for long chunks).
- **Hybrid Retrieval (`search_hybrid`, top 3):**
  - `Q_P17_TIMELINE`: Rank #1 `chk_a096c83b8bcab24c` (`[17]`, `infographic_group`, `eff=0.03278689`)
  - `Q_P49_28_9BN`: Rank #1 `chk_2ab75092507869ed` (`[49]`, `text_section`, `eff=0.03278689`)
  - `Q_P51_TREEMAP`: Rank #1 & #2 `[51]` (`text_section` & `chart_group`, `eff=0.03252247`)
  - `Q_P183_MATRIX`: Rank #1 `chk_56e9ffe74df7b26e` (`[183]`, `table_full`, `eff=0.03278689`) & Rank #2 `chk_9a1751b2ca62a75e` (`[183]`, `chart_group`, `eff=0.03225806`)
  - `Q_P200_201_6583`: Rank #1 `chk_fb177917a456c92b` (`[201]`, `table_full`, `grp=db15e12d93c5174f_ctbl_005_002`, `eff=0.03252247`)

---

## 14–16. Quality Statuses, API Usage, Cost & Processing Time

- **Total pages processed:** `6` | **Pages sent to Vision:** `4` | **Vision API calls:** `4` (`3` `SUCCESS`, `1` `FAILED` on `SERVICE_UNAVAILABLE`) | **Model:** `gemini-2.5-flash`
- **Recorded token usage (3 successful calls):**
  - Page 17: `2,080` prompt + `5,997` output = `8,077` total tokens (`28.368s`)
  - Page 51: `2,036` prompt + `1,496` output = `3,532` total tokens (`18.952s`)
  - Page 183: `2,072` prompt + `1,811` output = `3,883` total tokens (`16.237s`)
  - **Combined (3 successful calls):** `6,188` prompt + `9,304` output = `15,492` total tokens (`84.302s` total Vision API time including Page 49 retries out of `771.39s` total 6-page CPU Docling + Vision ingestion).
- **Cost note:** Exact dollar cost depends on the active Google AI Studio / Vertex AI tier (free tier vs paid `gemini-2.5-flash` per-million token rates) and is not fabricated here; `MAX_VISION_CALLS_PER_DOC=5` strictly bounds per-document Vision spend.

---

## 17. Tests Executed

All 6 isolated test suites passed (`Command exited with code 0`):

| Suite | Result |
|---|---|
| `test_phase_c6_8_vision_tests.py` | PASS (`ALL_10_PHASE_C6_8_VISION_TESTS_PASS`, 10/10) |
| `test_phase_c6_7_visual_completeness.py` | PASS (`ALL_6_PHASE_C6_7_VISUAL_COMPLETENESS_TESTS_PASS`, 6/6) |
| `test_phase_c6_5_validation.py` | PASS (`ALL_4_PHASE_C6_5_VALIDATION_TESTS_PASS`, 4/4) |
| `test_phase_c6_3_retrieval_scores.py` | PASS (`ALL_4_PHASE_C6_3_RETRIEVAL_SCORE_TESTS_PASS`, 4/4) |
| `test_phase_c6_1_pdf_ingestion.py` | PASS (`ALL_7_PHASE_C6_1_PDF_INGESTION_TESTS_PASS`, 7/7) |
| `test_multiformat.py` | PASS (`ALL MULTI-FORMAT ISOLATED CHECKS PASSED: 25/25`) |

---

## 18. Remaining Problems

1. Upstream Gemini API `503 SERVICE_UNAVAILABLE` caused Page `49` Vision extraction to fail after 3 retries (fallback OCR chunks still preserved).
2. `Page 183` still retains its historical collapsed `1x1` `local_tables` chunk alongside the recovered Vision `chart_group` chunk when Docling fails to parse the colour matrix natively.
3. Production PostgreSQL (`Financial.pdf`) was intentionally not re-ingested, so production records remain at their Stage 11 baseline.

---

## 19. Production Safety Verification

Verified directly after all tests (`PROD_CHECK`):
- **PostgreSQL `documents`:** `4`
- **PostgreSQL `chunks`:** `1,464`
- **FAISS `chunks.faiss` vectors:** `2,232`

---

## 20. Recommendations for Next Phase

1. Keep `ENABLE_RUNTIME_VISION=false` as the safe default for routine batch runs and enable selectively (`ENABLE_RUNTIME_VISION=true`, `MAX_VISION_CALLS_PER_DOC=5`) for visual-heavy financial reports.
2. Consider a targeted page-level re-ingestion (`update_chunks_for_pages`) for high-value visual pages (`17, 51, 183, 200–201`) only when explicitly approved by the user.
