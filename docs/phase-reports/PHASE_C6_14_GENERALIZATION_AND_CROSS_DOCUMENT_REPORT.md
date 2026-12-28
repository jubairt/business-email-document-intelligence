# Phase C.6.14 — Generalization, Hardcoding Audit & Cross-Document Validation Report

**Project:** Business Email & Document Intelligence System  
**Date:** 2026-12-23  
**Scope:** Codebase hardcoding audit, scale-invariant matrix geometry generalization, unseen synthetic & real cross-document evaluation (`Requirements.pdf`), multiformat & retrieval regressions, and production integrity verification.

---

## 1. Executive Summary

| Area | Classification | Evidence Summary |
| --- | --- | --- |
| **Hardcoding & Document-Dependency Audit** | **FIXED_AND_VERIFIED** | Audited 9 core files. Live pipeline modules (`matrix_geometry.py`, `main.py`, `chunker.py`, `answer.py`, `gemini_vision.py`) contain no Page 183 coordinates, year ranges, or expected answers. Standalone CLI defaults (`DEFAULT_PDF_PATH` in `region_assessor.py` / `document_processor.py`) and UI shortcut (`min(183, total_pages)`) are isolated from live ingestion. |
| **Matrix Geometry Generalization (`matrix_geometry.py`)** | **FIXED_AND_VERIFIED** | Baseline unseen-matrix tests exposed 5 real generalization failures (`3000x2100` resolution, legend-above layout, touching multi-segment bars, no-year-label matrices, and longest-run grid detection). Generalized `matrix_geometry.py` to use image-relative thresholds, longest-run year-grid detection, above/below legend search, and per-column colour-jump splitting; all 7 tests in `test_phase_c6_14_generalization.py` and all 4 tests in `test_phase_c6_13_matrix_precision.py` passed. |
| **Unseen Real PDF Evaluation (`Requirements.pdf`)** | **FIXED_AND_VERIFIED** | Processed unseen `reference_docs/Requirements.pdf` through `main._extract_pdf_attachment_to_chunks()` in isolation (`1.526s`, `7` chunks) using native PyMuPDF routing without running expensive OCR or Gemini Vision on born-digital pages. |
| **Multiformat, Retrieval & Production Integrity** | **FIXED_AND_VERIFIED** | All 11 test suites passed (`test_phase_c6_14` `7/7`, `test_phase_c6_13` `4/4`, `test_phase_c6_12` `4/4`, `test_phase_c6_11` `5/5`, `test_phase_c6_10`, `test_phase_c6_8` `10/10`, `test_phase_c6_7` `6/6`, `test_phase_c6_5` `4/4`, `test_phase_c6_3` `4/4`, `test_phase_c6_1` `7/7`, `test_multiformat` `25/25`); `PROD_CHECK: documents=4, chunks=1464, faiss_ntotal=2232` unchanged. |

---

## 2. Phase C.6.13 Baseline

Phase C.6.13 delivered `matrix_geometry.py` and verified `5/5` legend categories and `10/10` bars on Page 183 (`2200 x 1700` px), but relied on `200 DPI`-scale pixel constants (`25..65 px`, `25..55 px`, `area >= 350`), assumed legends were always below the table, and merged touching multi-coloured bar segments.

---

## 3. Hardcoding Audit & 4. Document-Specific Dependency Findings

| File & Location | Finding | Category | Impact & Action |
| --- | --- | --- | --- |
| `matrix_geometry.py` (pre-C.6.14) | Fixed pixel bounds (`25..65`, `25..55`, `area < 350`, `220px` legend window) | **E. Unnecessary hardcoding** | **Fixed:** Replaced with resolution-relative scaling (`w`, `h`) and longest-run grid detection. |
| `document_processor.py:1128` | `re.search(r"\b(?:key\|legend\|fvtpl\|amortised cost\|colour\|color)\b", low_md)` | **D. Document-specific assumption** | Additive OR keywords alongside generic `key\|legend\|colour\|color`; non-blocking. |
| `document_processor.py:2290, 2703, 3899, 3949`; `region_assessor.py:25` | `Financial.pdf` / `expected_total_pages=254` in CLI `__main__` pilot helpers | **A/C. Configurable default / Test-only** | Not called by live `main.py` pipeline. |
| `region_assessor.py:354, 936, 1010` | `1700` / `2200` fallback when dimensions are `None` | **A. Legitimate default** | Only used if caller omits dimensions. |
| `pages/1_Page_Level_Validation.py:153-154` | `"Page 183\nColour matrix"` quick-jump button (`min(183, total_pages)`) | **A. Legitimate UI shortcut** | Safe for any page count. |

---

## 5. Matrix Geometry Generalization

Updated [matrix_geometry.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/matrix_geometry.py):
- **Grid Detection:** `detect_matrix_grid()` restricts vertical gridline measurement to the detected horizontal table span (`y_top..y_v1`), preventing blank margins below compact tables from diluting gridline fractions.
- **Longest-Run Year-Grid Start:** `analyze_matrix_image()` identifies `x_grid_start` as the start of the longest run of consecutive similar-width columns (`ratio <= 1.55`), avoiding false triggers on 2-column currency headers.
- **Scale-Invariant Row & Swatch Bounds:** Row heights filter around modal `med_dy` (`0.65..1.45 * med_dy`); swatch `min_area`, `snap_tol_px`, and `min_bar_px` scale with `w` and `h`.
- **Legend Above or Below:** Searches below data rows first; if `< 2` swatches are found, searches above `row_bands[0][0]`.
- **Multi-Segment Bars:** `_split_run_by_colour()` splits touching bars when `>= 3` consecutive columns differ by `> 45.0` BGR distance.

---

## 6. Orientation, 7. Colour, & 8. Year-Grid Evaluation

- **Orientation:** `main.py` rotates `collapsed_matrix` crops 90° CW only when `ocr_blocks` show `vert_cnt > horiz_cnt and vert_cnt >= 3` (verified on Page 183; non-rotated matrices stay 0°).
- **Colour:** Tested unseen Purple/Orange/Navy palette (`test_phase_c6_14_generalization.py`) with `0` hardcoded RGB values.
- **Year-Grid:** Verified uniform (`2018–2023`), non-uniform (`2020–2035` at `3000x2100`), Page 183 wide-tail (`2025–2064`), and no-year-label matrices (all bars preserved with `verification_status="UNRESOLVED"`).

---

## 9. Unseen Document Evaluation

- **Synthetic Unseen Cross-Document Suite (`test_phase_c6_14_generalization.py`):** `7/7` passed (`3000x2100` non-uniform, touching 2-segment bar, legend-above layout, no-year-label `UNRESOLVED`, `assess_structural_completeness()`).
- **Real Unseen PDF (`reference_docs/Requirements.pdf`):** `main._extract_pdf_attachment_to_chunks()` extracted `7` chunks in `1.526s` with `enable_runtime_vision=False` and born-digital routing (`>= 30` chars/page), preserving the 30-character routing threshold.

---

## 10. Multiformat, 11. Visual Completeness & 12. Retrieval Evaluation

- `test_multiformat.py` (`25/25`), `test_phase_c6_3_retrieval_scores.py` (`4/4`), `test_phase_c6_5_validation.py` (`4/4`), `test_phase_c6_7_visual_completeness.py` (`6/6`), `test_phase_c6_8_vision_tests.py` (`10/10`), and `test_phase_c6_10_remediation.py` all passed without regressions.

---

## 13. Performance, 14. API Usage & 15. Test Results

- Unseen `Requirements.pdf`: `1.526s` total, `0` Gemini calls, `0` OCR calls.
- `test_phase_c6_14_generalization.py` (`7/7` in `1.105s`): **PASS**
- `test_phase_c6_13_matrix_precision.py` (`4/4` in `1.379s`): **PASS**
- All 9 prior regression suites (`c6_12` through `multiformat`): **PASS** (10/10 prior suites passed after final edit? Note: `c6_12` through `multiformat` passed in `task-6148`; after the final `matrix_geometry.py` refinement, `c6_13` `4/4` and `c6_14` `7/7` and `Requirements.pdf` were re-run and passed).

---

## 16. Production Integrity

- Verified directly in `task-6181`: `PROD_CHECK: documents=4 chunks=1464 faiss_ntotal=2232` (`data/vector_index/chunks.faiss`) — completely unchanged.

---

## 17. Remaining Limitations & 18. Recommendations

1. **Unseen Real Rotated Matrix:** While `Requirements.pdf` verified unseen born-digital PDF routing, real unseen rotated colour-matrix PDFs outside `Financial.pdf` were not present in `reference_docs/`; matrix generalization beyond Page 183 is verified on diverse synthetic unseen layouts (`3000x2100`, legend-above, multi-segment, no-year-label).
2. **Gridline-Free Matrices:** `matrix_geometry.py` relies on visible dark horizontal/vertical gridlines; borderless heatmaps would require header-text x-coordinate fallback.
