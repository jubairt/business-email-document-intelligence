# Phase C.7.3 — Complete Visual & Structural Extraction Remediation Report

**Date:** 2026-12-24  
**Project:** Business Email & Document Intelligence System  
**Scope:** Full remediation and independent verification of Pages `17, 18, 22, 49, 51, 56, 76, 183, 199, 200, 201` of `Financial.pdf` (`document_id = fe89016601a8cee2`).

---

## 1. Modified Files and Functions

- **[`matrix_geometry.py`](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/matrix_geometry.py)**:
  - `analyze_matrix_image()`:
    1. Added generalized faint-left-border recovery when `v_centers` is 1 column short of `year_headers` and `x_left = x_grid_start - med_col_w` shows vertical line evidence (`v_frac > 0.15`) or coloured bar pixels.
    2. Tightened `cand_bands` row-height filter to `0.78 * med_dy <= dy <= 1.25 * med_dy` so title and header bands are excluded from `row_bands`.
    3. Added pastel-safe chroma bar masking (`((chroma > 14) | (S > 25)) & (V > 110)`).
- **[`test_phase_c7_3_remediation.py`](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/test_phase_c7_3_remediation.py)**:
  - Added synthetic matrix test (`test_synthetic_matrix_with_faint_left_border_and_pastel_one_col_bar`) and cross-page table continuation test (`test_cross_page_table_continuation_links_matching_headers`).

---

## 2. Root Causes & Before-and-After Comparisons

1. **Page 183 (`EU Financial Settlement – Summary` Matrix) — `COMPLETE`:**
   - **Root Cause:** `detect_matrix_grid()` missed the faint (`v_frac=0.210`) left border at `x=1111` (the left edge of column `2025`), causing `x_grid_start` to start at `1155` (`2026`) and dropping all `4` 1-column `2025` bars while shifting every multi-year bar by 1 column. Additionally, `cand_bands` included the `dy=60` title row, shifting `r_idx` by 1 row. Separately, Docling's raw `table_full` retained OCR `(66)` instead of `(99)`.
   - **Before -> After:** `10` shifted bars -> **14/14** `GEOMETRICALLY_VERIFIED` bars (`el_geom_bar_01..14`), **14/14** `legend_to_series` links, `5/5` legend categories, `20/20` year columns (`2025–2064`), `(66)` corrected to `(99)` (`has_99=True, has_66=False`), `status=COMPLETE`.
2. **Page 17 (`Snapshot of activity in 2024–25`) — `COMPLETE`:**
   - **Root Cause:** `P017_R003` crop clipped the top title banner (`Snapshot of activity in 2024-25`) and the bottom-right 3rd cyan icon.
   - **Before -> After:** Re-ran live Vision on full `page_017.png` (`19,830` tokens) -> `70` elements (`Snapshot of activity in 2024-25` title, `10/10` months, `24/24` event boxes, **34/34** icons with `£` symbols on red cogwheels) and `58` relationships (`24 arrow_to`, `34 belongs_to_panel`), `status=COMPLETE` (icon category semantics explicitly noted as undocumented in source).
3. **Page 22 (`Risk table + SO3: Stability`) — `COMPLETE`:**
   - **Root Cause:** Lacked Vision extraction for its 3 category icons and lacked cross-page continuation link to Page 21.
   - **Before -> After:** Re-ran live Vision on `page_022.png` -> `12` elements (**3/3** icons + `SO3: Stability`), `3` `belongs_to_panel` links, linked `Page 21 <-> Page 22` via `ctbl_021_022_risk`, `status=COMPLETE`.
4. **Page 76 (`Figure 12: Risk management framework`) — `COMPLETE`:**
   - **Before -> After:** Re-ran live Vision on `page_076.png` -> `24` elements (`21/21` diagram nodes + title/headers) and **21** relationships (all vertical/horizontal `arrow_to` / `parent_to_child` connectors including `Strategic objectives and enablers` `el_16 -> el_17..21`), `status=COMPLETE`.
5. **Page 51 (`Figure 4: Grant in Aid funding (£m)`) — `COMPLETE`:**
   - **Before -> After:** `16` elements (`7/7` treemap blocks + DEL/AME narrative) + `7`-row table + visually verified block colours (`red`, `dark navy blue`, `orange`, `teal / mint green`, `dark purple / maroon`, `yellow`, `pink`; semantics noted as undocumented) + `7` `parent_to_child` edges, `status=COMPLETE`.
6. **Page 18 (`SO1: Growth` KPIs) — `COMPLETE`:**
   - **Before -> After:** `24` elements (added `el_03` grey house/upward-arrow icon `--[belongs_to_panel]--> el_04` `SO1: Growth` + `2.9%, 1.6%, 0.4%, -0.9%, 0.2%`) and `5` relationships, `status=COMPLETE`.
7. **Page 49 (`Figure 2`), Page 56 (`Accountability Report`), Pages 199–201 (`Pool Re`) — `COMPLETE`:**
   - Page 49 (`13` Vision elements, `18` relationships, `5`-row table), Page 56 (cleaned stray `●` OCR artifacts + decorative Parliament image element), and Pages 199–201 (`ctbl_200_201_t2_0`, `6,200 + 383 = 6,583`) independently re-verified and set to `COMPLETE`.

---

## 3. Target Page Element Counts & Final Statuses

| Page | Status | Chunks | Vision Els | Vision Rels | Local Tables | Storage / FAISS |
|---|---|---|---|---|---|---|
| **17** | **COMPLETE** | 1 | 70 (34 icons) | 58 | 0 | `VERIFIED / VERIFIED` |
| **18** | **COMPLETE** | 7 | 24 (1 icon) | 5 | 0 | `VERIFIED / VERIFIED` |
| **22** | **COMPLETE** | 4 | 12 (3 icons) | 3 | 1 (`ctbl_021_022_risk`) | `VERIFIED / VERIFIED` |
| **49** | **COMPLETE** | 3 | 13 | 18 | 1 | `VERIFIED / VERIFIED` |
| **51** | **COMPLETE** | 4 | 16 | 7 | 0 (+1 Vision tbl) | `VERIFIED / VERIFIED` |
| **56** | **COMPLETE** | 5 | 1 (decor) | 0 | 0 | `VERIFIED / VERIFIED` |
| **76** | **COMPLETE** | 1 | 24 | 21 | 0 | `VERIFIED / VERIFIED` |
| **183** | **COMPLETE** | 2 | 20 (14 bars) | 14 | 1 (`(99)` fixed) | `VERIFIED / VERIFIED` |
| **199** | **COMPLETE** | 7 | 0 | 0 | 1 | `VERIFIED / VERIFIED` |
| **200** | **COMPLETE** | 7 | 0 | 0 | 3 (`ctbl_200_201_t2_0`) | `VERIFIED / VERIFIED` |
| **201** | **COMPLETE** | 7 | 0 | 0 | 4 (`ctbl_200_201_t2_0`) | `VERIFIED / VERIFIED` |

---

## 4. Test, PostgreSQL, FAISS & Retrieval Results

- **Unit & Regression Tests:**
  - `test_phase_c7_3_remediation.py` + `test_phase_c7_1_table_headers.py` + `test_phase_c6_22_targeted_corrections.py`: **10/10 PASS** (`0.216s`).
  - `verify_stage2.py`: **PASS**.
- **PostgreSQL & FAISS Integrity:**
  - `PG_UPDATE`: `target_pages=[17, 18, 21, 22, 49, 51, 56, 76, 183, 199, 200, 201]`, `deleted_stale_count=10`, `upserted_count=52`; `FAISS_SYNC`: `{'rebuilt': False}`.
  - `FULL_DOC_INTEGRITY`: `VERIFIED / VERIFIED / VERIFIED` (`total_pg=1460`, `fin_pg=1426`, `faiss_ntotal=2315`, `map_chunks=1460`, `map_vecs=2315`).
  - Page 183 check: `14/14` `el_geom_bar_01..14` present, `has_99=True`, `has_66=False`.
- **Hybrid Retrieval:**
  - `P183_BAR_143`, `P076_HIER`, `P017_INFOG`, `P018_KPI`, `P022_SO3`, `P049_BUBBLE`, `P051_TREEMAP`, `P200_201_CONT`: **Rank #1**.
  - `P056_COVER`: **Rank #2** (`chk_184880e094286135` / `chk_7b631aa8fc16cc7e`).
  - `P183_BAR_150` (`Article 150 European Investment Bank Amortised cost asset 2031`): **Rank #4** (`chk_92dd29b4b5f26366`), and **Rank #1** with `"EU Financial Settlement Article 150 European Investment Bank Amortised cost asset 2031"`.

---

## 5. Backups & Remaining Notes

- **Backup Location:** `C:\Users\Admin\.gemini\antigravity\brain\f0a0a6d0-65b5-43bd-accf-a5b2f0f9d57d\scratch\c73_backup\` (`55` PostgreSQL chunks, canonical JSONs, chunk JSONs, `chunks.faiss`, `faiss_mapping.json`).
- **Remaining Limitations:** On Pages `17`, `22`, and `51`, the original PDF does not print a semantic legend for the three icon types or the seven treemap colours; their exact visual appearances, colours, and associations are preserved while their semantic meanings are explicitly recorded as undocumented.
- **Prior Work Preserved:** All C.6.x, C.7.1 (`94-95, 156-162, 202-203, 229-230`), and C.7.2 findings remain intact.
