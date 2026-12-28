# Phase C.6.15 — Real-World Visual Generalization & Gridline-Free Matrix Detection Report

**Project:** Business Email & Document Intelligence System  
**Date:** 2026-12-23  
**Scope:** Real-world document search across workspace resources, gridline-free matrix fallback (`ocr_header_alignment` + HSV row-band projection), non-matrix false-positive protection, and full regression verification.

---

## 1. Existing Limitations

1. **Limited Real-World Colour-Coded Matrices in Workspace:** Inspecting `reference_docs/Requirements.pdf` (3 born-digital text pages) and scanning all 254 pages of `reference_docs/Financial.pdf` (`data/rendered_pages`) showed that Page 183 is the only colour-coded Gantt/year-span matrix in the repository's available PDFs. Other unseen visual pages (`page_015.png` horizontal-only icon table, `page_022.png` coloured-row risk table, `page_036.png` callout box, `page_056.png` photo banner) are non-matrix layouts.
2. **Gridline Dependency in `matrix_geometry.py`:** Prior to Phase C.6.15, `analyze_matrix_image()` returned `insufficient_gridlines` / `0` rows when horizontal or vertical dark gridlines were absent.

---

## 2. Real-World Documents Inspected & 3. Independent Evaluation Dataset

- **`reference_docs/Requirements.pdf`** (`3` pages, born-digital): `P1` (`2,398` chars, `0` imgs, `2` drawings), `P2` (`2,659` chars), `P3` (`2,962` chars).
- **`reference_docs/Financial.pdf` unseen visual pages** (`data/rendered_pages`):
  - `page_015.png`: Icon-and-text table with horizontal divider lines only (`0` vertical gridlines).
  - `page_022.png`: Risk table with coloured row backgrounds + 2-column narrative text.
  - `page_036.png`: Coloured callout box with icons + photograph.
  - `page_056.png`: Section title page with photograph.
- **Honest Availability Note:** No unseen real-world borderless colour-coded Gantt matrix PDF exists in `reference_docs/`. Therefore, borderless and horizontal-only matrix detection accuracy is measured on **synthetic** test matrices (`test_phase_c6_15_gridline_free.py`), while **real-world** evaluation covers `Requirements.pdf` (born-digital routing), `Financial.pdf` Page 183 (real rotated gridded matrix), and `page_015.png` / `page_022.png` (real unseen non-matrix visual pages, verifying no fabricated year ranges).

---

## 4. Gridline-Free Detection Findings & 5. Implemented Changes

Updated [matrix_geometry.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation project/document-intelligence-system/matrix_geometry.py):
- Added `build_year_columns_from_header_boxes(header_boxes)`: constructs midpoint Voronoi column intervals `[x0, x1]` from OCR/text header bounding boxes when vertical gridlines are absent (`coordinate_mapping_method = "ocr_header_alignment"`).
- Added `detect_row_bands_from_colour(hsv_img, x0_int, x1_int)`: detects horizontal coloured bar bands via HSV projection (`row_frac > 0.04`) when horizontal gridlines are absent.
- Conservative status: bars mapped via `ocr_header_alignment` are marked `MODEL_ASSISTED` (`confidence = "medium"`) rather than `GEOMETRICALLY_VERIFIED`, preserving uncertainty.

---

## 6. Before-and-After Measurements

| Scenario | Before C.6.15 | After C.6.15 | Classification |
| --- | --- | --- | --- |
| Borderless matrix (0 H-lines, 0 V-lines, `header_boxes` provided) | `0` bars / `insufficient_gridlines` | `2/2` bars (`Q1–Q3`, `Q1–Q2`), `2/2` swatches, `0` blank-row false positives, `MODEL_ASSISTED` | **FIXED_AND_VERIFIED** (Synthetic) |
| Horizontal-only gridlines (0 V-lines, `header_boxes` provided) | `0` year columns | `2/2` bars (`Q1–Q3`, `Q1–Q2`), `ocr_header_alignment` | **FIXED_AND_VERIFIED** (Synthetic) |
| Real unseen `page_015.png` & `page_022.png` (`year_headers=[]`) | N/A | `0` fabricated years, `0` false `GEOMETRICALLY_VERIFIED` bars | **FIXED_AND_VERIFIED** (Real Unseen) |
| Real unseen `Requirements.pdf` | `1.526s`, `7` chunks | `1.526s`, `7` chunks, `0` OCR/Vision calls | **FIXED_AND_VERIFIED** (Real Unseen) |
| Unseen real-world borderless colour-matrix PDF | Not available in workspace | Not available in workspace | **UNRESOLVED** (Data availability limitation) |

---

## 7. Real-World Evaluation Results (Reported Separately)

- `Requirements.pdf` (`3` pages): `100%` born-digital routing (`>= 30` chars/page), `7` chunks, `1.526s`.
- `Financial.pdf` `page_015.png` & `page_022.png`: `0` invented years, `0` `GEOMETRICALLY_VERIFIED` false claims.
- `Financial.pdf` `page_183_upright.png`: `5/5` swatches, `10/10` bars (`GEOMETRICALLY_VERIFIED`, `dist=0.0`), `0` blank-row false positives.

---

## 8. Synthetic Evaluation Results (Reported Separately)

- `test_phase_c6_15_gridline_free.py` (`3/3` in `0.342s`): completely borderless (`2/2` bars, `2/2` swatches), horizontal-only (`2/2` bars), real non-matrix safety check (`0` invented years).
- `test_phase_c6_14_generalization.py` (`7/7` in `0.638s`): `3000x2100` non-uniform, multi-segment touching bars, legend-above, no-year `UNRESOLVED`.

---

## 9. Regression Test Results (All 12 Suites Passed)

- `python -m py_compile matrix_geometry.py`: **PASS**
- `test_phase_c6_15_gridline_free.py`: **3/3 PASS**
- `test_phase_c6_14_generalization.py`: **7/7 PASS**
- `test_phase_c6_13_matrix_precision.py`: **4/4 PASS**
- `test_phase_c6_12_matrix_resilience.py`: **4/4 PASS**
- `test_phase_c6_11_targeted_regions.py`: **5/5 PASS**
- `test_phase_c6_10_remediation.py`: **PASS**
- `test_phase_c6_8_vision_tests.py`: **10/10 PASS**
- `test_phase_c6_7_visual_completeness.py`: **6/6 PASS**
- `test_phase_c6_5_validation.py`: **4/4 PASS**
- `test_phase_c6_3_retrieval_scores.py`: **4/4 PASS**
- `test_phase_c6_1_pdf_ingestion.py`: **7/7 PASS**
- `test_multiformat.py`: **25/25 PASS**

---

## 10. Performance & API Usage

- `test_phase_c6_15_gridline_free.py`: `0.342s`, `0` Gemini API calls, `0` extra dependencies.

---

## 11. Production Integrity

Verified after all edits and tests:
- `PROD_CHECK: documents=4 chunks=1464 faiss_ntotal=2232` (`data/vector_index/chunks.faiss`) — completely unchanged.

---

## 12. Remaining Limitations

1. Real-world unseen borderless colour-coded Gantt/year-span matrices were not available in `reference_docs/`, so gridline-free matrix accuracy is verified on synthetic borderless/horizontal-only fixtures rather than an external real-world borderless matrix PDF.
2. When `header_boxes` are not supplied for a gridline-free matrix, `matrix_geometry.py` conservatively leaves year columns empty and marks detected bars `UNRESOLVED`.
