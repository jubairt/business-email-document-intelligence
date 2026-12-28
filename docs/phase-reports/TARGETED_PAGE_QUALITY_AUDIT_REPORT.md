# Targeted PDF Page Quality Audit Report

**Project:** Business Email & Document Intelligence System  
**Document Audited:** `Financial.pdf` (`document_id = fe89016601a8cee2`, `254` pages, `1,430` stored chunks in PostgreSQL)  
**Date:** 2026-12-24  
**Scope:** Visual, OCR, table, database, and FAISS audit of Pages **17, 18, 22, 49, 51, 56, 76, 183, and 200** (plus surrounding Pages **199 and 201** for multi-page table boundaries).

---

## 1. Executive Summary Table

| Page | Element | Extraction Status (Production DB) | Issues Found | Required Action / Code Status |
| --- | --- | --- | --- | --- |
| **183** | Color matrix | **FAILED (False COMPLETE)** | Stored as collapsed `1x1` blob (`chk_b92150727e024950`, `vis=NONE`), falsified `(99)` as `(66)`, lost all 5 legend colours & 10 bar year spans, falsely marked `COMPLETE`. | **Code Fixed (C.6.13–C.6.15):** Upright rotation + Gemini matrix prompt + `matrix_geometry.py` (`5/5` swatches, `10/10` bars). Production DB still holds baseline ingestion until controlled re-ingestion. |
| **76** | Hierarchy | **VERIFIED** | `chk_7db05fd03be3d42e` (`diagram_group`, `COMPLETE`, `15` `visual_edges`) preserves all hierarchy levels, nodes, and parent-child/arrow relationships. | None required. |
| **17** | Infographic | **PARTIALLY_VERIFIED** | `3` `text_section` chunks (`PARTIAL`, `vis=NONE`) capture all 10 months' text, but left/right columns interleave slightly and category icons + `infographic_group` are absent in production. | **Code Fixed (C.6.11):** `region_assessor.py` top-banner fix recovers `April` + icons in `infographic_group`. Production DB holds baseline ingestion. |
| **18** | Infographic | **VERIFIED** | `chk_ea07c7044b9618e7` (`infographic_group`, `4` `label_for_value` edges) accurately binds `2.9%`, `1.6%`, `0.4%`, `-0.9%` to RHDI & GDP per capita; minor OCR `"KPl"` typo in `chk_51709edad0912d0a`. | Minor OCR typo noted (`KPl` vs `KPI`); numeric values verified. |
| **22** | Infographic | **PARTIALLY_VERIFIED** | Table numbers (`£59 billion`, `2025-26`, `2029-30`, `2.6%`, `2027`, `3%`) accurate; `3 questionable_ocr_cells` flagged (`NEEDS_REVIEW`), `AIIB` OCR'd as `AllB`, icon glyphs OCR'd as `ooo`, `SO3` icon `vis=NONE`. | Conservative `NEEDS_REVIEW` status is appropriate; no silent suppression. |
| **49** | Currency | **VERIFIED** | Table (`7.6`, `(0.2)`, `1.3`, `(171.9)`, `2.5` £bn) and `Figure 2` bubble diagram (`£28.9bn` vs `£30.2bn`, all 9 asset pairs, `18` `visual_edges`) match original PDF; `7&9` conservatively flagged (`NEEDS_REVIEW`). | None required. |
| **51** | Graphs | **VERIFIED** | `chk_7b94e3b8ac610670` (`chart_group`) accurately extracts all 7 entities & `£m` values (`59, 20, 19, 15, 6, 4, 3`) in both structured table and `visual_elements`. | Optional: block fill colours are not stored in the table rows, though all data values/labels are exact. |
| **56** | Colors | **VERIFIED** | Decorative divider (`Accountability Report`); all 3 sub-sections and bullets extracted in `6` `text_section` chunks (`COMPLETE`). Minor `●` + `-` bullet artifact. | None required (no data-bearing colour legend on page). |
| **200** (+199, 201) | Multi-page table | **FAILED (Needs Re-ingestion)** | (1) `continued_table_group_id` / `from_page` / `to_page` missing on P199/P200/P201 chunks; (2) 3 tables on P200 have merged header `"At 31 March 2025 At 31 March 2024"` + blank 3rd header; (3) P201 `chk_35582641cef82afa` splits `"At Over 5 31 March 2025"`; (4) P201 subtotal check flags `6,583 != 383` because P199 Part 1 isn't linked. | **Code Fixed:** Added `_repair_merged_date_headers()` in `document_processor.py` (`test_phase_c6_19_targeted_audit.py` `3/3` PASS) enabling `reconstruct_cross_page_tables()` to link P199↔P200. Production DB untouched per safety rules. |

---

## 2. Database & FAISS Storage Verification (Production `fe89016601a8cee2`)

Verified via `validation_dashboard_helpers.run_page_storage_integrity()`:
- **Page 17:** `VERIFIED / VERIFIED / VERIFIED` (`3/3` chunks, `3/3` FAISS vectors)
- **Page 18:** `VERIFIED / VERIFIED / VERIFIED` (`7/7` chunks, `10/10` FAISS vectors)
- **Page 22:** `VERIFIED / VERIFIED / VERIFIED` (`6/6` chunks, `7/7` FAISS vectors)
- **Page 49:** `VERIFIED / VERIFIED / VERIFIED` (`3/3` chunks, `13/13` FAISS vectors)
- **Page 51:** `VERIFIED / VERIFIED / VERIFIED` (`4/4` chunks, `6/6` FAISS vectors)
- **Page 56:** `VERIFIED / VERIFIED / VERIFIED` (`6/6` chunks, `6/6` FAISS vectors)
- **Page 76:** `VERIFIED / VERIFIED / VERIFIED` (`1/1` chunk, `2/2` FAISS vectors)
- **Page 183:** `VERIFIED / VERIFIED / VERIFIED` (`1/1` chunk, `2/2` FAISS vectors)
- **Page 199:** `VERIFIED / VERIFIED / VERIFIED` (`7/7` chunks, `7/7` FAISS vectors)
- **Page 200:** `VERIFIED / VERIFIED / VERIFIED` (`7/7` chunks, `7/7` FAISS vectors)
- **Page 201:** `VERIFIED / VERIFIED / VERIFIED` (`7/7` chunks, `10/10` FAISS vectors)

*(Note: Storage integrity confirms PostgreSQL & FAISS match the baseline on-disk chunk artifacts; visual/extraction defects on Pages 17, 183, and 200–201 stem from the baseline ingestion artifacts prior to Phases C.6.11–C.6.19.)*

---

## 3. Code Fix Implemented & Verified

- **Merged Date Header Repair ([document_processor.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation project/document-intelligence-system/document_processor.py#L1044-L1072)):** Added `_repair_merged_date_headers(cols)` inside `extract_table_signatures()` to split `"At 31 March 2025 At 31 March 2024"` followed by `""` into `["At 31 March 2025", "At 31 March 2024"]`, restoring cross-page header matching in `reconstruct_cross_page_tables()`.
- **Verification:**
  - `python -m py_compile document_processor.py`: **PASS**
  - `test_phase_c6_19_targeted_audit.py`: **3/3 PASS** (`0.001s`)
  - **Production Integrity:** `PROD_CHECK: documents=4 chunks=1464 faiss_ntotal=2232` — unchanged.
