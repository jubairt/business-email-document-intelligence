# Phase C.7.1 — Multi-Year & Multi-Level Financial Table Header Repair Report

**Date:** 2026-12-24  
**Project:** Business Email & Document Intelligence System  
**Scope:** Targeted generalized table-header repairs for `DEF-01` (Pages 229–230), `DEF-02` (Pages 156–162), `DEF-03` (Pages 202–203), and `DEF-05` (Pages 94–95), without modifying cross-page continuation logic (deferred to Phase C.7.2).

---

## 1. Root Causes & Original PDF Evidence

1. **DEF-01 (Pages 229–230) — `VERIFIED`:**
   - **Original PDF:** Sustainability tables on Pages 229–230 have separate year columns `2017-18 | 2021-22 | 2022-23 | 2023-24 | 2024-25`.
   - **Root Cause:** Docling merged space-separated `YYYY-YY` labels into a single header cell (`'2021-22 2022-23 2023-24 2024-25'`, `'2022-23 2023-24 2024-25'`, `'2023-24 2024-25'`) leaving adjacent empty `''` headers, plus a stray `'2'` on `'2022-23 2'` (`Page 230 t[0]`). `_repair_merged_date_headers()` previously only handled `At <DD Month YYYY>` date headers.
2. **DEF-02 (Pages 156–159, 161–162) — `VERIFIED`:**
   - **Original PDF:** Notes 2–3+ tables have 2-level headers: `2024-25` (`Core Department & Agencies`, `Departmental Group`) and `2023-24` (`Core Department & Agencies`, `Departmental Group`). Note: Page 160 (`['Receivables from Pool Re (In £m)', '2024-25', '2023-24']`) was already clean and left untouched.
   - **Root Cause:** Docling scrambled multi-line sub-headers across columns: `['In £m', '2024-25.Core Department & Departmental Department & Departmental Agencies', '2024-25.Group', '2023-24.Core Agencies', '2023-24.Group']`.
3. **DEF-03 (Pages 202–203) — `VERIFIED`:**
   - **Original PDF:** Maturity tables have separate columns `Over 5 years` and `At 31 March 2025`.
   - **Root Cause:** The C.6.22 displaced-prefix fix in `_repair_merged_date_headers()` already handled `'years'` + `'At Over 5 31 March 2025'`, but Pages 202–203 had not yet been re-ingested.
4. **DEF-05 (Pages 94–95) — `VERIFIED`:**
   - **Original PDF:** The top-left header cell of the Severance Payments table literally prints **`£⁵⁶`** (currency unit `£` with superscript footnote `56`: *"56 Severance payments are presented to the nearest £1"*).
   - **Root Cause:** Flattening superscript `⁵⁶` produced `'£56'`, which could be misread as an amount (`56` pounds). Separated into `'£ (footnote 56)'` to preserve `£` and footnote `56` cleanly.

---

## 2. Files and Functions Modified

- **[`document_processor.py`](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/document_processor.py)**:
  - Extended `_repair_merged_date_headers(cols)` generally (zero hardcoded page numbers) to:
    1. Split space-separated `YYYY-YY` year tokens into contiguous empty `''` header slots (and strip stray single-digit OCR noise like `'2022-23 2'` when surrounded by year headers).
    2. Reconstruct scrambled 5-column 2-level `<YYYY-YY>.<Core/Group>` headers only when full structural evidence holds (`P1 == P2` pairs, `Core` + `Agencies`, and `Group`).
    3. Separate superscript footnote numbers on standalone currency-unit col-0 headers (`£56` -> `£ (footnote 56)`).
- **[`test_phase_c7_1_table_headers.py`](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/test_phase_c7_1_table_headers.py)**:
  - Added targeted unit tests and negative tests for DEF-01, DEF-02, DEF-03, and DEF-05.

---

## 3. Exact Before-and-After Headers

| Defect / Pages | Before | After |
|---|---|---|
| **DEF-01** (`229 t[0]`) | `['', '2017-18', '', '', '', '2021-22 2022-23 2023-24 2024-25']` | `['', '2017-18', '2021-22', '2022-23', '2023-24', '2024-25']` |
| **DEF-01** (`230 t[0]`) | `['', '2017-18', '2021-22', '2022-23 2', '', '2023-24 2024-25']` | `['', '2017-18', '2021-22', '2022-23', '2023-24', '2024-25']` |
| **DEF-01** (`230 t[1]`) | `['', '', '2017-18', '2021-22', '', '', '2022-23 2023-24 2024-25']` | `['', '', '2017-18', '2021-22', '2022-23', '2023-24', '2024-25']` |
| **DEF-02** (`156–159, 161–162`) | `['In £m', '2024-25.Core Department & Departmental Department & Departmental Agencies', '2024-25.Group', '2023-24.Core Agencies', '2023-24.Group']` | `['In £m', '2024-25.Core Department & Agencies', '2024-25.Departmental Group', '2023-24.Core Department & Agencies', '2023-24.Departmental Group']` |
| **DEF-03** (`202 t[0]`) | `['In £m', 'Within 1 year', '1 to 2 years', '2 to 5 years', 'years', 'At Over 5 31 March 2025', 'At 31 March 2024']` | `['In £m', 'Within 1 year', '1 to 2 years', '2 to 5 years', 'Over 5 years', 'At 31 March 2025', 'At 31 March 2024']` |
| **DEF-03** (`203 t[0]`) | `['In £m', 'On demand', 'Up to 3 months', '3 to 12 months', '1 to 5 years', 'years', 'At Over 5 31 March 2025']` | `['In £m', 'On demand', 'Up to 3 months', '3 to 12 months', '1 to 5 years', 'Over 5 years', 'At 31 March 2025']` |
| **DEF-05** (`94–95 t[0]`) | `['£56', '2024-25.Actual Severance Received', ...]` | `['£ (footnote 56)', '2024-25.Actual Severance Received', ...]` |

---

## 4. Controlled Re-Ingestion, PostgreSQL, FAISS & Tests (`VERIFIED`)

- **Backup:** `92` PostgreSQL chunks, canonical JSONs, chunk JSONs for Pages `[94, 95, 156, 157, 158, 159, 161, 162, 202, 203, 229, 230]`, and `data/vector_index/` backed up to `scratch/c71_backup/`.
- **Controlled Commit:** `PG_UPDATE: {'document_id': 'fe89016601a8cee2', 'target_pages': [94, 95, 156, 157, 158, 159, 161, 162, 202, 203, 229, 230], 'deleted_stale_count': 0, 'upserted_count': 92}`; `FAISS_SYNC: {'rebuilt': False}`.
- **PostgreSQL & FAISS Integrity:**
  - `documents_count=4`, `total_chunks=1463` (`Financial.pdf=1429`), `index_ntotal=2291`, `id_map == mapping_vectors: True`.
  - `FULL_DOC: pg=VERIFIED content=VERIFIED faiss=VERIFIED exp=1429 stored=1429 missing=0 unexp=0 dups=0 hash_bad=0 vec=2256/2256`.
  - All `12` re-ingested pages individually confirmed `pg=VERIFIED content=VERIFIED faiss=VERIFIED`.
  - C.6.20–C.6.24 pages (`17, 183, 199–201`) confirmed intact and `VERIFIED`.
- **Unit & Regression Tests:**
  - `test_phase_c7_1_table_headers.py` + `test_phase_c6_22_targeted_corrections.py`: **8/8 PASS** (`0.137s`).
  - `verify_stage2.py`: **PASS**.
- **Retrieval Checks (`search.search_hybrid`):**
  - Energy `2022-23` query -> `chk_6aa8f7695514f3d2` (Page `229`) at rank #2.
  - Other operating income `Departmental Group` -> `chk_cf36fa5aeed5a912` (Page `156`) at rank #1.
  - Reinsurance `Over 5 years` -> `chk_f839596218b84fcb` (Page `202`) at rank #1.
  - Severance `Simon Hart 7,920` -> `chk_a0cc7e3f188b4810` (Page `94`) at rank #1.

---

## 5. Remaining Uncertainties

- Cross-page table continuation links across the `13` consecutive table pairs (`DEF-04`, including `94-95`, `156-159`, `161-162`) were intentionally left untouched in this phase and remain queued for **Phase C.7.2**.
- On Page `157 t[0]` (`row0`), OCR value `(6LL)` (noted during inspection) is a cell-level OCR artifact outside table-header repair scope.
