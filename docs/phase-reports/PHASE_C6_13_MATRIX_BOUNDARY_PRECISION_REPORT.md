# Phase C.6.13 — Precision-Based Matrix Boundary Detection & Year-Range Verification Report

**Project:** Business Email & Document Intelligence System  
**Date:** 2026-12-23  
**Scope:** Geometric gridline & HSV/BGR bar-boundary detection, non-uniform pixel-to-year mapping, elimination of hallucinated bars on blank rows, end-to-end PostgreSQL/FAISS/retrieval verification, Streamlit visual overlay, and full regression verification.

---

## 1. Executive Summary

| Result | Classification | Evidence Summary |
| --- | --- | --- |
| **Original Image Geometry & Non-Uniform Grid Mapping** | **FIXED_AND_VERIFIED** | Measured exact vertical gridlines on upright Page 183 (`2200 x 1700` px): 17 narrow columns (`44.0–45.0 px` each, `x=1155.0..1911.0`) followed by 2 wide arrow-span columns (`89.0 px` each: `1911.0..2000.0` for `2050`, `2000.0..2089.0` for `2064`). Implemented `exact_gridline_with_wide_tail` mapping in `matrix_geometry.py`. |
| **Coloured Bar Segmentation & Hallucination Elimination** | **FIXED_AND_VERIFIED** | OpenCV HSV/BGR connected-component legend detection (`5/5` swatches) + row-wise bar segmentation detected **10/10** true bars with `colour_distance = 0.0` and **0** false bars on pure-white rows (`Row 4 Art 140 Payables`, `Row 6 Art 141`, `Row 12 Art 145 & 146`, `Row 13 Art 147`, which Gemini Vision previously hallucinated). |
| **End-to-End Storage, Retrieval & QA** | **FIXED_AND_VERIFIED** | Live isolated 6-page run (`audit_c6_9_run.py`) persisted all 10 `el_geom_bar_01..10` bars and 10 `legend_to_series` edges into PostgreSQL chunk `chk_f676f4632c5444c2` and FAISS; `QA_P183_MATRIX` returned `SUPPORTED` (`cits=2`). |
| **All Regressions & Production Integrity** | **FIXED_AND_VERIFIED** | All 10 test suites (`test_phase_c6_13` `4/4` through `test_multiformat` `25/25`) passed; `PROD_CHECK: docs=4, chunks=1464, faiss_ntotal=2232` unchanged. |

---

## 2. Phase C.6.12 Baseline

- Phase C.6.12 recovered `5/5` legend categories and `14/14` Gemini-proposed `legend_to_series` links, but **8/14** bar end-years drifted by 1–2 columns and Gemini hallucinated bars on 4 blank rows.

---

## 3. Root Cause Analysis

1. **Non-Uniform Year Grid:** The trailing `2050` and `2064` columns (`89.0 px` each) are twice as wide as the `2025–2041` columns (`44.5 px` each). Without a pixel ruler, Gemini drifted by 1–2 columns.
2. **Hallucinated Bars on Blank Rows:** `Row 4` (`Article 140 Payables`), `Row 6` (`Article 141 Fine Revenue`), `Row 12` (`Articles 145 & 146`), and `Row 13` (`Article 147 Legal Cases`) are pure white (`BGR=[255,255,255]`) in the original PDF, yet Gemini emitted bars for them.

---

## 4. Original Image Geometry & 5. Rotation and Coordinate Mapping

- **PDF Page 183 (`index 182`):** `Rect(0.0, 0.0, 612.0, 792.0)`, `rotation=0` (table printed 90° CCW).
- **Upright Image (`page_183_upright.png`):** `2200 x 1700` px after 90° CW rotation in `main.py`.
- **Year Grid (`x = 1155.0 .. 2089.0`):** `17` narrow columns (`44.0–45.0 px`) + `2` trailing wide columns (`89.0 px` at `1911..2000` and `2000..2089`).
- **Header Filtering (`matrix_geometry.py`):** Filters out multi-word currency headers (`"Gross discounted payments (£m) 2024-25"`) so only standalone year headers map to grid columns.

---

## 6. Colour Segmentation & 7. Bar Boundary Detection & 8. Pixel-to-Year Conversion

Implemented in [matrix_geometry.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/matrix_geometry.py):
- **Legend Swatches (`5/5`):** Detected via `cv2.connectedComponentsWithStats` (`S > 25, V > 100, area >= 350`).
- **Bars Detected (`10/10` on Page 183, `dist=0.0`, `GEOMETRICALLY_VERIFIED`):**
  - `el_geom_bar_01` (Row 1, `Art 136 Receivables`, `FVtPL asset`): `[1156..1288]` px → `2025–2027`
  - `el_geom_bar_02` (Row 2, `Art 136 Payables`, `FVtPL liability`): `[1156..1199]` px → `2025–2025`
  - `el_geom_bar_03` (Row 3, `Art 140 Receivables`, `FVtPL asset`): `[1156..1910]` px → `2025–2041`
  - `el_geom_bar_04` (Row 5, `Art 140 Provision`, `Provision`): `[1156..1377]` px → `2025–2029`
  - `el_geom_bar_05` (Row 7, `Art 142 Payables`, `Amortised cost liability`): `[1156..1421]` px → `2025–2030`
  - `el_geom_bar_06` (Row 8, `Art 142 Provision`, `Provision`): `[1156..2088]` px → `2025–2064`
  - `el_geom_bar_07` (Row 9, `Art 143 Receivables`, `FVtPL asset`): `[1156..1999]` px → `2025–2050`
  - `el_geom_bar_08` (Row 10, `Art 143 Payables`, `FVtPL liability`): `[1156..1910]` px → `2025–2041`
  - `el_geom_bar_09` (Row 11, `Art 144 Receivables`, `FVtPL asset`): `[1156..1599]` px → `2025–2034`
  - `el_geom_bar_10` (Row 14, `Art 150 Receivables`, `Amortised cost asset`): `[1156..1421]` px → `2025–2030`

---

## 9. Independent Verification

- **Start-year accuracy:** `10/10` (`100%`) verified at `x=1156` (`2025`).
- **End-year accuracy:** `10/10` (`100%`) of true coloured bars snapped within `<= 2 px` of exact vertical gridlines (`GEOMETRICALLY_VERIFIED`, `0` 1-year errors, `0` 2-year errors, `0` hallucinated white-row bars).

---

## 10. PostgreSQL & 11. FAISS/Retrieval Validation

- Isolated PostgreSQL chunk `chk_f676f4632c5444c2` (`chart_group`, `visual`) stored all 10 `el_geom_bar_01..10` elements, `10` `legend_to_series` `visual_edges`, and `25`-column table (`chunks_generated=24, chunks_stored=24`).
- `QA_P183_MATRIX`: `SUPPORTED` (`cits=2`).
- `QA_P17_TIMELINE`: `SUPPORTED` (`cits=1`).
- `QA_P49_FIG2`: `PARTIALLY_SUPPORTED` (`cits=1`).
- `QA_P51_TREEMAP`: `SUPPORTED` (`cits=1`).
- `QA_P200_201_CREDIT`: `PARTIALLY_SUPPORTED` (`cits=1`).

---

## 12. Streamlit Validation

Updated [pages/1_Page_Level_Validation.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/pages/1_Page_Level_Validation.py#L344-L377) to display `start_year`, `end_year`, `start_px`, `end_px`, `mapping`, `verification`, and an `"Overlay detected bar boundaries on matrix image"` checkbox that draws detected bounding boxes in red on the matrix image.

---

## 13. Regression Test Results

- `python -m py_compile matrix_geometry.py main.py pages/1_Page_Level_Validation.py`: **PASS**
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

## 14. Performance & 15. API Usage and Cost

- OpenCV geometry + colour segmentation ran in **< 0.2s** locally with **0** extra Gemini API calls.
- Live Vision telemetry in `audit_c6_9_run.py`: `4/4` Vision calls succeeded (`P001_R003` `8,244` tok / `14.03s`, `P002_R004` `5,668` tok / `12.821s`, `P003_R002` `3,723` tok / `9.682s`, `P004_MATRIX01` `9,166` tok / `30.109s`).

---

## 16. Production Integrity

- Verified `PROD_CHECK: docs=4, chunks=1464, faiss_ntotal=2232` — completely unchanged.

---

## 17. Remaining Limitations & 18. Recommendations

1. In `page_183.png`, the header prints 17 narrow columns (`2025–2041`) plus 2 wide arrow-span columns (`2050`, `2064`), so bars ending at `x=1910` map to `2041` (last narrow gridline) and bars extending into `1911..2000` / `2000..2089` map to `2050` / `2064`.
2. For future multi-bar rows with adjacent different-coloured segments touching without a gap, segmented HSV clustering per column can be added if needed.
