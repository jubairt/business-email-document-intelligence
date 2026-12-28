# PHASE D.7 — PAGE 182 COMPLETE TABLE RECONSTRUCTION & EXTRACTION REMEDIATION REPORT

**Project:** Business Email & Document Intelligence System  
**Target:** `Financial.pdf` — Printed Page **182** (Physical PDF Page **183**, `page_183.png` / `page_183.json`)  
**Final Verdict:** **COMPLETE AND VERIFIED IN STAGING**

---

## 1. Original Root Cause

1. **Page-Numbering Distinction:** Printed page **182** (`EU Financial Settlement – Summary`) corresponds to physical PDF page **183** (`pdf[182]`, `data/rendered_pages/page_183.png`), while physical page 182 is printed page 181 (`15. EU Financial Settlement` narrative).
2. **Docling 1×1 Table Collapse:** Because physical page 183 is rotated 90° (`rotation=0` in PDF metadata, vector-outlined with 1,986 drawings and 0 native text) and combines a 5-column financial table, merged vertical cells, 20 narrow timeline year columns (`2025–2064`), and two lower summary blocks (`SoFP Totals` and `Quantified Contingent assets and liabilities`), Docling's table structure predictor discarded the grid (`Discarding the 1x3 structure predicted for table 0...`) and collapsed the entire table into a single 1×1 cell (`headers: ["0"]`, `rows: [[<1,262-char blob>]]`).
3. **RapidOCR Angle-Classifier Misread:** Default `RapidOCR()` with `ch_ppocr_mobile_v2.0_cls_mobile` inverted the small `(99)` cell in row 2 (`136 | Own resources | Payables | 2024-25`) to `(66)`. Disabling `Global.use_cls=False` recovers `(99)` accurately.

---

## 2. Files Modified / Added

- `matrix_geometry.py`: Added general `reconstruct_collapsed_grid_tables()` (plus `_cluster_line_coords`, `_extract_ocr_boxes_upright`) and added a `header_boxes` bottom-y filter to `analyze_matrix_image()` (`cand_bands`) so header rows matching data-row height are never treated as data rows.
- `document_processor.py`: Wired `reconstruct_collapsed_grid_tables()` into `extract_pages_with_docling()` whenever Docling emits a collapsed `1×1` multi-line table on an image with gridlines, updating `tables_data` and `table_signatures` cleanly.
- `tests/unit/test_phase_d7_table_reconstruction.py` (new): Synthetic complex grid-table test + ordinary PDF/non-grid regression test.
- `PHASE_D7_PAGE_182_TABLE_RECONSTRUCTION_REPORT.md` (new).

*(Zero hardcoded `Financial.pdf`, page 182/183, `EU Financial Settlement`, article numbers `136–150`, specific amounts, or specific legend/year strings exist in production code.)*

---

## 3. Extraction Method Used

General **OpenCV Gridline + `RapidOCR(use_cls=False)` + Geometric Cell-Span & Matrix Reconstruction**:
1. Morphological horizontal/vertical gridline detection (`ys`, `xs`).
2. Header vs. body detection (skipping year-header rows so `2025..2064` do not trigger false body detection).
3. Rightmost contiguous 4-digit single-year column grouping (`timeline_years`), keeping financial-year ranges (`2024-25`, `2023-24`) as financial columns.
4. Per-column horizontal border checking (`_has_hline`) to inherit vertically merged cells (`Article`, `Brief Description`, `SoFP Totals`).
5. Section splitting into separate `_build_table_dict()` tables for merged summary blocks (`SoFP Totals`) and spanning banner sections (`Quantified Contingent assets and liabilities`).
6. Legend swatch detection + `analyze_matrix_image()` geometric bar-to-year mapping.

---

## 4. Before-and-After Structured Table

- **Before (`data/extracted_pages/page_183.json`):** `1` table (`table_title: None`, `headers: ["0"]`, `rows: 1` containing a 1,262-character flat string).
- **After (Isolated Staging `scratch/d7_staging_docling/extracted/page_183.json`, `status: COMPLETE`):** **3 structured tables**:
  - **Table 0:** `EU Financial Settlement – Summary` — `6` headers (`Article`, `Brief Description`, `SoFP Area`, `Gross discounted payments (£m) 2024-25`, `Gross discounted payments (£m) 2023-24`, `Expected time period for receipt/payment`), `14` rows, `timeline_years: ['2025'..'2042', '2050', '2064']`.
  - **Table 1:** `SoFP Totals` — `3` headers (`Description`, `Gross discounted payments (£m) 2024-25`, `Gross discounted payments (£m) 2023-24`), `4` rows.
  - **Table 2:** `Quantified Contingent assets and liabilities` — `3` headers (`Description`, `Gross discounted payments (£m) 2024-25`, `Gross discounted payments (£m) 2023-24`), `3` rows.

---

## 5. All Reconstructed Main Financial Rows (14/14 Verified)

| # | Article | Brief Description | SoFP Area | 2024–25 (£m) | 2023–24 (£m) |
|---:|---|---|---|---:|---:|
| 1 | 136 | Own resources | Receivables | 106 | 1,301 |
| 2 | 136 | Own resources | Payables | (99) | (58) |
| 3 | 140 | Reste à Liquider | Receivables | 123 | 127 |
| 4 | 140 | Reste à Liquider | Payables | (379) | (1,072) |
| 5 | 140 | Reste à Liquider | Provision | (2,400) | (3,730) |
| 6 | 141 | Fine Revenue | Receivables | 407 | 44 |
| 7 | 142 | Pension Liabilities | Payables | (143) | (168) |
| 8 | 142 | Pension Liabilities | Provision | (7,043) | (6,731) |
| 9 | 143 | Loans | Receivables | 657 | 772 |
| 10 | 143 | Loans | Payables | (2) | (3) |
| 11 | 144 | Financial Instruments | Receivables | 304 | 343 |
| 12 | 145 & 146 | Assets | Receivables | 36 | 73 |
| 13 | 147 | Legal Cases | Provision | (87) | (93) |
| 14 | 150 | European Investment Bank | Receivables | 1,478 | 1,710 |

---

## 6. SoFP Totals (4/4 Verified)

| Description | 2024–25 (£m) | 2023–24 (£m) |
|---|---:|---:|
| Receivables (Note 7) | 3,111 | 4,370 |
| Payables (Note 9) | (623) | (1,301) |
| Provisions (Note 19) | (9,530) | (10,544) |
| Total | (7,042) | (7,485) |

---

## 7. Quantified Contingent Assets and Liabilities (3/3 Verified)

| Description | 2024–25 (£m) | 2023–24 (£m) |
|---|---:|---:|
| Assets (141) | 832 | 1,300 |
| Liabilities (136 & 147) | (71) | (91) |
| Remote liabilities (150) | (31,075) | (31,552) |

---

## 8. Timeline Bar Verification (14/14 `GEOMETRICALLY_VERIFIED`)

| Row | Financial Row | Period | Legend Category | Bounding Box (Upright Px) |
|---:|---|---|---|---|
| 1 | `136 \| Own resources \| Receivables` | `2025-2028` | `FVtPL asset` | `[1111, 362, 1288, 405]` |
| 2 | `136 \| Own resources \| Payables` | `2025-2026` | `FVtPL liability` | `[1111, 405, 1199, 448]` |
| 3 | `140 \| Reste à Liquider \| Receivables` | `2025-2042` | `FVtPL asset` | `[1111, 448, 1910, 492]` |
| 4 | `140 \| Reste à Liquider \| Payables` | `2025-2025` | `Amortised cost liability` | `[1111, 492, 1154, 536]` |
| 5 | `140 \| Reste à Liquider \| Provision` | `2025-2030` | `Provision` | `[1111, 536, 1377, 579]` |
| 6 | `141 \| Fine Revenue \| Receivables` | `2025-2025` | `FVtPL asset` | `[1111, 579, 1154, 620]` |
| 7 | `142 \| Pension Liabilities \| Payables` | `2025-2031` | `Amortised cost liability` | `[1111, 620, 1421, 664]` |
| 8 | `142 \| Pension Liabilities \| Provision` | `2025-2064` | `Provision` | `[1111, 664, 2088, 706]` |
| 9 | `143 \| Loans \| Receivables` | `2025-2050` | `FVtPL asset` | `[1111, 706, 1999, 747]` |
| 10 | `143 \| Loans \| Payables` | `2025-2042` | `FVtPL liability` | `[1111, 747, 1910, 788]` |
| 11 | `144 \| Financial Instruments \| Receivables` | `2025-2035` | `FVtPL asset` | `[1111, 788, 1599, 830]` |
| 12 | `145 & 146 \| Assets \| Receivables` | `2025-2025` | `FVtPL asset` | `[1111, 830, 1154, 874]` |
| 13 | `147 \| Legal Cases \| Provision` | `2025-2025` | `Provision` | `[1111, 874, 1154, 918]` |
| 14 | `150 \| European Investment Bank \| Receivables` | `2025-2031` | `Amortised cost asset` | `[1111, 918, 1421, 959]` |

---

## 9. Legend Verification (5/5 Verified)

| # | Category | Observed BGR | Bounding Box |
|---:|---|---|---|
| 1 | `FVtPL asset` | `[186.0, 200.0, 240.0]` (pink) | `[1201, 960, 1289, 1001]` |
| 2 | `FVtPL liability` | `[112.0, 212.0, 251.0]` (yellow) | `[1601, 960, 1689, 1001]` |
| 3 | `Amortised cost asset` | `[168.0, 128.0, 233.0]` (dark pink) | `[1201, 1002, 1289, 1042]` |
| 4 | `Amortised cost liability` | `[232.0, 216.0, 195.0]` (light blue) | `[1601, 1002, 1689, 1042]` |
| 5 | `Provision` | `[179.0, 198.0, 130.0]` (green) | `[1601, 1043, 1689, 1083]` |

---

## 10. Bounding-Box & Provenance Verification

- Every main table (`bbox: [117, 220, 1110, 959]`), legend swatch, and 14 timeline bars preserves `source_page: 183` (printed page 182) and pixel bounding boxes in the upright 2200×1700 coordinate frame.

---

## 11. Automated Test Results

- **`py_compile`:** Passed on `matrix_geometry.py`, `document_processor.py`, and `tests/unit/test_phase_d7_table_reconstruction.py`.
- **`python -m unittest discover -s tests -v`:** **Ran 43 tests in 31.888s — `OK`** (0 failures, 0 errors, 0 skipped).
- **`python verify_stage2.py`:** **OVERALL RESULT: PASS**.

---

## 12. Staging Retrieval Results

Chunked staging `page_183.json` via `chunker.chunk_single_page()` → **4 chunks** (`chk_5313802252747b07` `table_row_group`, `chk_2d74e4ac930da858` `table_row_group`, `chk_4d858ddb14e43ed4` `table_full` SoFP Totals, `chk_436c052e2ffd5322` `table_full` Quantified Contingent) and indexed in an isolated temporary FAISS `IndexIDMap2(IndexFlatIP)`:
- `"EU Financial Settlement Reste a Liquider Provision 2024-25"` → top hit `chk_5313802252747b07` (`0.5169`)
- `"SoFP Totals Provisions Note 19 Total"` → top hit `chk_4d858ddb14e43ed4` (`0.6261`)
- `"Quantified Contingent Remote liabilities 150"` → top hit `chk_436c052e2ffd5322` (`0.6029`)

---

## 13. Production Data Protection & Incremental Promotion Plan

- **Production integrity confirmed unchanged:** PostgreSQL holds **1,460** total chunks (**1,426** `Financial.pdf`), FAISS holds **2,315** vectors, **0** missing mappings, **0** orphan IDs.
- **Incremental promotion plan for physical page 183 (printed page 182) only:**
  1. Back up `data/extracted_pages/page_183.json`, `data/chunks/pages/page_183_chunks.json`, `chunks` rows for `document_id='fe89016601a8cee2'` and `page_numbers && ARRAY[183]`, and `data/vector_index/`.
  2. Copy staging `page_183.json` `tables_data`, `table_signatures`, and `status` to `data/extracted_pages/page_183.json` (preserving existing `visual_reconstructions` / `chk_92dd29b4b5f26366`).
  3. Re-chunk only page 183 via `chunker.chunk_single_page()`, call `database.update_chunks_for_pages()` scoped to `[183]`, and run incremental `search.sync_faiss_index()` without rebuilding the full index.

---

## 14. Remaining Limitations

- Production PostgreSQL and FAISS still contain the pre-D.7 `chk_b92150727e024950` (`1×1` collapsed table) until the incremental promotion plan above is approved and executed.
- The general reconstructor targets gridlined tables (`len(ys) >= 4` and `len(xs) >= 3`); borderless tables continue to use Docling / PyMuPDF / Gemini Vision.
