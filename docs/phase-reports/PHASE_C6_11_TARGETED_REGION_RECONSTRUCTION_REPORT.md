# Phase C.6.11 — Targeted Region-Level Visual Reconstruction Report

**Project:** Business Email & Document Intelligence System  
**Date:** 2026-12-23  
**Scope:** Isolated remediation and verification of Page 17 (`April` timeline box), Page 183 (collapsed colour matrix `legend_to_series` relationships), Pages 200–201 (`QA_P200_201_CREDIT` conservative confidence status), and conflict-detection regression protection.

---

## 1. Executive Summary & Issue Classification

| Issue | Classification | Summary of Observed Outcome |
| --- | --- | --- |
| **Page 17 — Missing `April` timeline box** | **FIXED_AND_VERIFIED** | `region_assessor.py` `Case 2A` top-banner cutoff was reduced from `530px` to `min(int(page_height * 0.16), 340)` (`340px` on a `2200px` page). In the live isolated 6-page run (`audit_c6_9_run.py`), `P001_R003` (`gemini-2.5-flash`) succeeded in `14.0s` (`8,530` tokens) and extracted `el_01` (`April`, Top center), `el_02` (left event box under April), and `el_03` (right event box under April) into PostgreSQL chunk `chk_74b1f4418cf330d9` and FAISS. |
| **Page 183 — Matrix `legend_to_series` & year-span bars** | **PARTIALLY_FIXED** | Code-level matrix prompt (`build_matrix_extraction_prompt()`), `layout_hint="matrix"` routing in `main.py` & `gemini_vision.py`, and stricter structural completeness gating in `document_processor.py` (`assess_structural_completeness()` requires both `has_structured_vtbl` and `has_series_links` when `collapsed_tables > 0`) are **implemented and verified in unit tests**. Live Gemini API verification on `P004_MATRIX01` / Page 183 returned transient HTTP `503 SERVICE_UNAVAILABLE` after 3 bounded retries (`28.932s` in `audit_c6_9_run.py`, `22.091s` in standalone retry), so Page 183 remained `NEEDS_REVIEW` / `PARTIAL` without inventing unverified mappings. |
| **Pages 200–201 — `QA_P200_201_CREDIT` (`PARTIALLY_SUPPORTED`)** | **FIXED_AND_VERIFIED (Expected Conservative Behavior)** | `QA_P200_201_CREDIT` retrieved `£305m`, `£42m`, and `£6,583m` accurately and returned `PARTIALLY_SUPPORTED` because Page 201 carries `NEEDS_REVIEW` quality warnings (`36 questionable OCR cells`). Verified not to weaken this conservative downgrade. |
| **Conflict Detection & Regression Suites** | **FIXED_AND_VERIFIED** | All 5 new `test_phase_c6_11_targeted_regions.py` checks and all 7 existing Phase C.6 / multi-format regression suites passed with zero failures. |

---

## 2. Root Causes Identified

1. **Page 17 (`April` box excluded from `P017_R003`):**  
   In `region_assessor.py` (`identify_regions_from_visual_items`, `Case 2A`), `head_y_limit` was hardcoded to `530` for non-icon-group infographics. Because the topmost `April` timeline box sits at `y ~ 390..566`, it was absorbed into the `heading` region (`P017_R002`, marked `ACCEPT`) instead of `P017_R003` (`infographic`, marked `GEMINI_REQUIRED`).
2. **Page 183 (Matrix `legend_to_series` missing):**  
   `gemini_vision.extract_visual_page()` used the generic `build_visual_extraction_prompt()` even when `region_assessor.py` flagged `collapsed_matrix=True` (`P004_MATRIX01`), and `document_processor.assess_structural_completeness()` did not enforce `legend_to_series` relationships when evaluating collapsed matrices.
3. **Pages 200–201 (`QA_P200_201_CREDIT`):**  
   `answer.py` surfaces `quality_status` (`extraction_status=NEEDS_REVIEW`, `questionable_ocr_cells`) into the grounded QA prompt (Rule 7) and `limitations` (`ocr_extraction_warnings`). When Page 201 has `36 questionable OCR cells`, `PARTIALLY_SUPPORTED` is the intended conservative status.

---

## 3. Exact Code Changes Applied

1. [region_assessor.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/region_assessor.py#L429):  
   Changed `head_y_limit = 200 if is_icon_group_infographic else 530` to `head_y_limit = 200 if is_icon_group_infographic else min(int(page_height * 0.16), 340)` so only the top 16% title banner (max `340px`) is split into the heading region.
2. [gemini_vision.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/gemini_vision.py#L230-L435):  
   Added `build_matrix_extraction_prompt(page_number)` instructing Gemini to extract every `legend_item` with observed colour, full matrix headers/rows, and `chart_series` + `legend_to_series` relationships with start/end year spans (marking ambiguous bars uncertain rather than guessing). Added `layout_hint=None` to `extract_visual_page(...)` to dispatch `build_matrix_extraction_prompt` when `layout_hint == "matrix"`.
3. [main.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/main.py#L781):  
   Passed `layout_hint=("matrix" if (greg.get("metadata") or {}).get("collapsed_matrix") else None)` to `gemini_vision.extract_visual_page(...)`.
4. [document_processor.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/document_processor.py#L1155):  
   Updated `assess_structural_completeness()` so a collapsed matrix (`collapsed_tables > 0`) only counts as structurally recovered when both `has_structured_vtbl` and `has_series_links` (`relationship_type == "legend_to_series"`) are present.

---

## 4. Verification & Test Results

### 4.1 Compilation & Phase C.6.11 Targeted Unit Tests
- `python -m py_compile gemini_vision.py region_assessor.py document_processor.py main.py`: **PASS** (exit code `0`).
- `test_phase_c6_11_targeted_regions.py` (`5/5` passed in `0.043s`, exit code `0`):
  - `test_top_banner_cutoff_keeps_timeline_top_box_in_infographic`: **ok**
  - `test_matrix_prompt_and_layout_hint_dispatch`: **ok**
  - `test_collapsed_matrix_completeness_requires_legend_to_series`: **ok**
  - `test_quality_downgrade_preserves_partially_supported_on_ocr_warnings`: **ok**
  - `test_conflict_detection_respects_distinct_entities_and_detects_real_conflict`: **ok**

### 4.2 Regression Test Suites (7/7 Passed)
- `test_phase_c6_10_remediation.py`: **PASS** (`ALL_PHASE_C6_10_REMEDIATION_TESTS_PASS`, exit `0`)
- `test_phase_c6_8_vision_tests.py`: **PASS** (`10/10`, exit `0`)
- `test_phase_c6_7_visual_completeness.py`: **PASS** (`6/6`, exit `0`)
- `test_phase_c6_5_validation.py`: **PASS** (`4/4`, exit `0`)
- `test_phase_c6_3_retrieval_scores.py`: **PASS** (`4/4`, exit `0`)
- `test_phase_c6_1_pdf_ingestion.py`: **PASS** (`7/7`, exit `0`)
- `test_multiformat.py`: **PASS** (`25/25`, exit `0`)

### 4.3 Live Isolated 6-Page Evaluation (`audit_c6_9_run.py`)
- **Ingestion:** `COMPLETED_WITH_WARNINGS` (`units_attempted=6`, `pages_returned_by_extractor=6`, `units_partial=6`, `units_failed=0`, `chunks_generated=23`, `chunks_stored=23`, `page_coverage_preserved=True`, `final_quality_status=PARTIAL`).
- **Selective Vision Telemetry (`gemini-2.5-flash`):**
  - `P001_R003` (Page 17, `infographic`): `SUCCESS`, `attempts=1`, `prompt_tokens=2,159`, `candidates_tokens=6,371`, `total_tokens=8,530`, `14.0s`. Recovered `April` (`el_01`), left event (`el_02`), and right event (`el_03`) in chunk `chk_74b1f4418cf330d9`.
  - `P002_R004` (Page 49, `bubble_diagram`): `SUCCESS`, `attempts=2` (`retry_count=1`), `total_tokens=5,644`, `11.285s`.
  - `P003_R002` (Page 51, `chart`): `SUCCESS`, `attempts=1`, `total_tokens=3,736`, `5.043s`.
  - `P004_MATRIX01` (Page 183, `chart` / collapsed matrix): `FAILED` (`SERVICE_UNAVAILABLE` HTTP 503 after `attempts=3`, `28.932s`). Standalone retry (`p183_live`) also hit `SERVICE_UNAVAILABLE` after `22.091s`.
- **QA Results:**
  - `QA_P17_TIMELINE`: `SUPPORTED` (`cits=1`)
  - `QA_P49_FIG2`: `PARTIALLY_SUPPORTED` (`cits=1`)
  - `QA_P51_TREEMAP`: `SUPPORTED` (`cits=1`)
  - `QA_P183_MATRIX`: `SUPPORTED` (`cits=1`, answered colour-key categories and `2025–2064` period from OCR/table text)
  - `QA_P200_201_CREDIT`: `PARTIALLY_SUPPORTED` (`cits=1`, accurately reported `£305m`, `£42m`, `£6,583m`)

---

## 5. Production Integrity Check

Verified at the end of `audit_c6_9_run.py`:
- `PROD_CHECK: docs=4, chunks=1464, faiss_ntotal=2232` — production PostgreSQL and FAISS remain **completely unchanged**.
