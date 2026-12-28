# Phase C.6.22 — Targeted Extraction Corrections Report

**Date:** 2026-12-24  
**Scope:** Targeted root-cause fixes and controlled re-ingestion for the three defects identified in `PHASE_C6_21_POST_REINGESTION_AUDIT_REPORT.md` (Pages 17, 183, and 201 of `Financial.pdf`).

---

## 1. Root Causes Identified

1. **Page 183 (`P183_MATRIX01` / `chart_group`) — Unrotated Crop Passed to Gemini Vision & Matrix Geometry**
   - `main.py` previously rotated `is_collapsed_matrix` crops only when `ocr_blocks` contained `>= 3` vertical blocks. Because Page 183 had `ocr_blocks == []` in `page_183.json`, `page_183_P183_MATRIX01.png` remained in sideways portrait orientation (`2200x1700`).
   - As a result, Gemini Vision received a sideways image (producing `el_cs_01..13` with hallucinated blank-row bars) and `matrix_geometry.refine_matrix_reconstruction()` returned `bars == []` on the sideways image, silently falling back to Gemini's unrefined bars.

2. **Page 201 (`chk_35582641cef82afa`) — Displaced Header Prefix Inside Date Header**
   - Docling exported `['In £m', 'Within 1 year', '1 to 2 years', '2 to 5 years', 'years', 'At Over 5 31 March 2025', 'At 31 March 2024']`.
   - `document_processor._repair_merged_date_headers()` previously only split repeated `At <DD Month YYYY>` strings followed by `""`, so it did not repair a non-empty column (`'years'`) whose prefix (`'Over 5'`) was displaced inside the adjacent `'At <prefix> <DD Month YYYY>'` header.

3. **Page 17 (`chk_6748c365569eecf5`) — Omitted Timeline Relationships & Icon Coverage**
   - `gemini_vision.build_visual_extraction_prompt()` Rule 8 did not explicitly instruct the model to emit `arrow_to` / `belongs_to_panel` relationships for **every** period marker (not just the first) and `icon_or_decoration` elements when icons appear.

---

## 2. General Code Changes Implemented

- **[`matrix_geometry.py`](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/matrix_geometry.py)**:
  - Added `_score_matrix_orientation()` and `ensure_upright_matrix_image(image_path, save_in_place=False)` using OpenCV gridline and horizontal colour-bar detection (with `90° CW` preferred on horizontal-bar ties so upside-down `270°` is not selected).
  - Updated `refine_matrix_reconstruction()` to fall back to `90° CW` / `90° CCW` orientation checks if `0°` yields zero bars.
- **[`main.py`](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/main.py)**:
  - Updated `is_collapsed_matrix` crop handling to call `matrix_geometry.ensure_upright_matrix_image(crop_path, save_in_place=True)` when `ocr_blocks` does not trigger rotation, ensuring both Gemini Vision and `refine_matrix_reconstruction()` receive upright crops.
- **[`document_processor.py`](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/document_processor.py)**:
  - Extended `_repair_merged_date_headers()` generally (no hardcoded labels) to restore displaced prefixes from `At <prefix> <DD Month YYYY>` into the preceding column when the cell is not a merged repeated date header.
- **[`gemini_vision.py`](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/gemini_vision.py)**:
  - Strengthened `build_visual_extraction_prompt()` Rule 8 to require `icon_or_decoration` elements/descriptions without inventing unprinted meanings and `arrow_to` / `belongs_to_panel` relationships for every period marker and consecutive period pair.
- **[`test_phase_c6_22_targeted_corrections.py`](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/test_phase_c6_22_targeted_corrections.py)**:
  - Added unit tests covering displaced/merged header repair, synthetic sideways matrix auto-orientation and bar replacement, and prompt rules.

---

## 3. Regression & Unit Test Results

- `py_compile` on `matrix_geometry.py`, `main.py`, `document_processor.py`, `gemini_vision.py`, `test_phase_c6_22_targeted_corrections.py`: **PASS**
- `python -m unittest test_phase_c6_22_targeted_corrections.py -v`: **3/3 PASS** (`0.054s`)
- `python verify_stage2.py`: **PASS** (all 6 stage-2 checks)

---

## 4. Controlled Re-Ingestion & Independent Post-Commit Verification

**Backup:** PostgreSQL chunks for Pages `[17, 183, 201]` (10 rows), `data/canonical_dataset/pages/page_{017,183,201}.json`, `data/chunks/pages/page_{017,183,201}_chunks.json`, and `data/vector_index/{faiss.index,faiss_mapping.json}` backed up to `scratch/c622_backup/`.

**Controlled Commit (`Pages [17, 183, 201]` only):**
- `PG_UPDATE`: `deleted_stale_count=2, upserted_count=10`
- `FAISS_SYNC`: `{'rebuilt': False}`
- Global PostgreSQL counts: `documents=4`, `total_chunks=1463` (`Financial.pdf = 1429`)
- FAISS consistency: `index_ntotal=2276`, `id_map_len=2276`, `mapping_chunks=1463`, `mapping_vectors=2276`, `id_map == mapping_vectors: True`
- Storage integrity (`audit_c6_21_readonly.py`): `FULL_DOC: pg=VERIFIED content=VERIFIED faiss=VERIFIED exp=1429 stored=1429 missing=0 unexp=0 dups=0 hash_bad=0 vec=2241/2241`

### Verification Status by Target Page

| Target | Outcome | Verified Details |
|---|---|---|
| **Page 183 (`chk_4ee0c6a0d7b58448`)** | **VERIFIED** | Crop auto-rotated `90° CW`; live Gemini Vision succeeded (`5521` tokens); `matrix_geometry.refine_matrix_reconstruction()` replaced unrefined bars with `10` `el_geom_bar_01..10` bars (`bars_count=10`), `10` `legend_to_series` edges, all `5` legend categories, `has_99=True`, `has_66=False`, `status=NEEDS_REVIEW`. Hybrid retrieval ranks `#1`. |
| **Page 201 (`chk_35582641cef82afa`)** | **VERIFIED** | Re-extracted via `document_processor.extract_pages_with_docling([201])`; header repaired to `In £m \| Within 1 year \| 1 to 2 years \| 2 to 5 years \| Over 5 years \| At 31 March 2025 \| At 31 March 2024`; `chk_1fba16a4bea12db8` preserves `ctbl_200_201_t2_0` and ranks `#1` in hybrid retrieval. |
| **Page 17 (`chk_6748c365569eecf5`)** | **PARTIALLY_VERIFIED** | Live Gemini Vision succeeded (`10459` tokens); `10/10` months preserved; timeline relationships increased from `2` to `24` (`edges=24`); `status=PARTIAL`; hybrid retrieval ranks `#1`. Icon presence was noted in Gemini `evidence` fields (`page_017.json`), though Gemini did not emit standalone `icon_or_decoration` elements so `icon_mentions` in chunk `content` remained `0`. |
