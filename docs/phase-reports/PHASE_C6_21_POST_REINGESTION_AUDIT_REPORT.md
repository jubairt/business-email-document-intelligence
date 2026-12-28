# Phase C.6.21 — Independent Post-Re-Ingestion Audit Report

**Project:** Business Email & Document Intelligence System  
**Document:** `Financial.pdf` (`document_id = fe89016601a8cee2`)  
**Scope:** Read-only independent audit of Phase C.6.20 re-ingested Pages **17, 183, 199, 200, and 201**, unchanged sample pages (**1, 18, 22, 49, 51, 56, 76**), PostgreSQL, FAISS, and hybrid retrieval. Zero code, database, or FAISS modifications were performed.

---

## 1. What Was Inspected

- [PHASE_C6_20_CONTROLLED_REINGESTION_REPORT.md](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/PHASE_C6_20_CONTROLLED_REINGESTION_REPORT.md)
- Live PostgreSQL `documents` and `chunks` tables (read-only queries)
- On-disk `data/canonical_dataset/pages/page_*.json` and `data/chunks/pages/page_*_chunks.json` + `data/chunks/all_chunks.json`
- Live FAISS `data/vector_index/chunks.faiss` (`IndexIDMap2`) and `data/vector_index/faiss_mapping.json`
- Live hybrid retrieval (`search.search_hybrid`)

---

## 2. Actual Current PostgreSQL and FAISS Counts

| Store | Item | Observed Count | Classification |
| --- | --- | --- | --- |
| **PostgreSQL `documents`** | Total documents | `4` (`marketmind project report.eml`: 2, `marketmind.pdf`: 27, `Financial_Review_Incoming_Email.eml`: 5, `Financial.pdf`: 1,429) | **VERIFIED** |
| **PostgreSQL `chunks`** | Total chunks | `1,463` (`Financial.pdf` = `1,429`) | **VERIFIED** |
| **FAISS `chunks.faiss` + `faiss_mapping.json`** | `index_ntotal` / `id_map` / `mapping_vectors` | `2,268` vectors, `1,463` mapped chunks (`id_map == mapping_vectors: True`) | **VERIFIED** |

---

## 3. Page-by-Page Audit Results

### Page 17 — Infographic (`chk_3cf69218da4c3927`, `infographic_group`, `PARTIAL`) — **PARTIALLY_VERIFIED**
- **Verified:** All **10 months** (`April`, `May`, `July`, `August`, `September`, `October`, `November`, `December`, `January`, `March`) are present; left and right columns are cleanly separated (`Left event box for April`, `Right event box for April`, etc.); `2` `arrow_to` relationships (`el_01 -> el_02`, `el_01 -> el_03`) are stored.
- **Discrepancy Found:** Category icons (blue house/chart, red gears, teal pound-bag) and their icon-category descriptions were **not** emitted in this Vision run (`icon_mentions: 0`), and only `2` `visual_edges` (for `April`) were emitted. Conservative status `PARTIAL` is appropriate.

### Page 183 — Colour Matrix (`chk_951711dece4f9ecf` `chart_group` + `chk_b92150727e024950` `table_full`, `NEEDS_REVIEW`) — **PARTIALLY_VERIFIED (Geometric Refinement Defect Found)**
- **Verified:** Status is conservatively `NEEDS_REVIEW` (false `COMPLETE` was fixed). All 5 legend categories exist in `page_183.json` (`FVTPL asset`, `FVTPL liability`, `Amortised cost asset`, `Amortised cost liability`, `Provision`), and `(99)` is present in `chk_951711dece4f9ecf` (`has_99=True`, `has_66=False`).
- **Critical Discrepancy Found (missed by C.6.20 report):** `chk_951711dece4f9ecf` does **not** contain `matrix_geometry.py`'s `el_geom_bar_01..10` bars (`bars_count: 0`)! Instead, it still holds Gemini's unrefined `el_cs_01..13` elements and only `7` `legend_to_series` edges (and `chk_951711dece4f9ecf` only matched 3 of 5 category names in `visual_edges`). Specifically, Gemini's unrefined output contains hallucinated bars on blank white rows (`Legal Cases | Provision | Pink | 2025-2031`, `Assets | Receivables | Teal | 2025-2025`) and misreads `European Investment Bank` as `Pink | 2027-2028` (true PDF is `Amortised cost asset`, `2025-2030`). Meanwhile, Docling's raw `table_full` (`chk_b92150727e024950`) still contains OCR `(66)`.

### Pages 199, 200, 201 — Continued Table (`7` chunks each, `NEEDS_REVIEW`) — **VERIFIED (Credit Risk Continuation) / PARTIALLY_VERIFIED (P201 Separate Table Header)**
- **Verified:**
  - All 3 tables on Page 200 have repaired date headers (`Columns: In £m | At 31 March 2025 | At 31 March 2024`).
  - `chk_37adfd585cbc44aa` (Page 200 Credit Risk Part 1) ↔ `chk_1fba16a4bea12db8` (Page 201 Credit Risk Part 2) are linked via `continued_table_group_id='ctbl_200_201_t2_0'`, `continued_table_to_page=201`, `continued_table_from_page=200`.
  - Arithmetic reconciliation confirmed: P200 Part 1 (`633 + 5,469 + 98 = 6,200`) + P201 Part 2 (`305 + 42 + 36 = 383`) = `6,583`. No duplicate or missing rows.
- **Minor Remaining Defect:** On Page 201, `chk_35582641cef82afa` (the separate Financial Liabilities maturity table) still has Docling's split header `Columns: In £m | Within 1 year | 1 to 2 years | 2 to 5 years | years | At Over 5 31 March 2025 | At 31 March 2024`.

---

## 4. Content Hash & 5. Cross-Page Table & Storage Integrity Verification — **VERIFIED**

- **Pages 17, 183, 199, 200, 201:** `pg=VERIFIED`, `content=VERIFIED` (`hash_bad=0` across all chunks), `faiss=VERIFIED` (`11/11`, `30/30`, `7/7`, `7/7`, `10/10` vectors).
- **Unchanged Sample Pages (1, 18, 22, 49, 51, 56, 76):** All `VERIFIED / VERIFIED / VERIFIED`.
- **Full Document (`Financial.pdf`):** `exp=1429`, `stored=1429`, `missing=0`, `unexpected=0`, `duplicates=0`, `hash_bad=0`, `vectors=2233/2233`.

---

## 6. Retrieval Results (`search.search_hybrid`) — **VERIFIED**

- `"April statutory instruments Treasury Approvals Process"` → Rank #1: `chk_3cf69218da4c3927` (`pages=[17]`, `infographic_group`, `eff=0.03278689`)
- `"Snapshot of activity 2024-25 Sale of NatWest shares £1.24 billion"` → Did **not** rank Page 17 in top 3 (ranked Pages `115`, `170` NatWest share-sale sections; `chk_3cf69218da4c3927` has `£1.24 billion` too).
- `"EU Financial Settlement Article 142 Pension Liabilities Provision 2064"` → Rank #1: `chk_951711dece4f9ecf` (`pages=[183]`, `chart_group`, `eff=0.03201844`)
- `"Pool Re Short-term deposits 305 Total assets bearing credit risk 6,583"` → Rank #1: `chk_1fba16a4bea12db8` (`pages=[201]`, `table_full`, `eff=0.03252247`), Rank #2: `chk_ac7fe83742290932` (`pages=[200]`, `text_section`, `eff=0.03200205`), Rank #3: `chk_fc32297712170ddb` (`pages=[200]`, `text_section`, `eff=0.03177806`).

---

## 7. Regression Test Results — **VERIFIED**

All 7 Phase C.6 suites passed with zero failures:
- `test_phase_c6_19_targeted_audit.py`: **3/3 PASS** (`0.002s`)
- `test_phase_c6_17_storage_integrity.py`: **12/12 PASS** (`0.187s`)
- `test_phase_c6_15_gridline_free.py`: **3/3 PASS** (`0.709s`)
- `test_phase_c6_14_generalization.py`: **7/7 PASS** (`1.173s`)
- `test_phase_c6_13_matrix_precision.py`: **4/4 PASS** (`0.683s`)
- `test_phase_c6_12_matrix_resilience.py`: **4/4 PASS** (`0.185s`)
- `test_phase_c6_11_targeted_regions.py`: **5/5 PASS** (`0.089s`)

---

## 8. Remaining Extraction / Storage Issues Requiring Follow-Up (If Approved)

1. **Page 183 (`chk_951711dece4f9ecf`):** `matrix_geometry.refine_matrix_reconstruction()` did not replace Gemini's `el_cs_01..13` on the `P183_MATRIX01` crop during C.6.20, leaving 2 hallucinated blank-row bars and `7` `legend_to_series` edges instead of the `10` `GEOMETRICALLY_VERIFIED` bars (`el_geom_bar_01..10`).
2. **Page 17 (`chk_3cf69218da4c3927`):** Category icons (`icon_mentions=0`) were omitted in the C.6.20 Vision response.
3. **Page 201 (`chk_35582641cef82afa`):** Docling split `"Over 5 years"` + `"At 31 March 2025"` into `"years | At Over 5 31 March 2025"`.
