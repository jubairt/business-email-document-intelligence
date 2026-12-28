# PHASE D.7.2 — TARGETED TABLE COMPLETENESS REMEDIATION REPORT

**Project:** Business Email & Document Intelligence System  
**Target:** Printed Page 182 / Physical PDF Page 183 (Isolated Staging)  
**Verdict:** **COMPLETE IN STAGING**

---

## 1. Root Cause of Both Limitations

1. **Empty Timeline Column (`Expected time period for receipt/payment`):** `matrix_geometry.reconstruct_collapsed_grid_tables()` finalized `tables_out[0]` with `""` in the timeline column before running `analyze_matrix_image()`, and `chunker.chunk_single_page()` did not read `reconstructed_timeline` when formatting `local_tables`.
2. **Missing Bounding Boxes on Tables 1 & 2:** `extra_sections` (`SoFP Totals` and `Quantified Contingent assets and liabilities`) did not record their grid row spans (`r_start`, `r_end`), leaving `bbox: None`.

---

## 2. Files Modified / Added

- `matrix_geometry.py`:
  - Runs `analyze_matrix_image()` before finalizing `tables_out[0]`, populates each matched row's timeline column (`f"{start_year}–{end_year}"`) when row labels and bounds match, and records `timeline_row_provenance` (`start_year`, `end_year`, `legend_category`, `bounding_box`, `verification_status`).
  - Tracks `pending_banner_row`, `r_start`, and `r_end` per section in `extra_sections` and computes exact non-overlapping `bbox = [xs[0], ys[r_start], xs[data_cols], ys[r_end]]`.
- `chunker.py`:
  - Added generic `enrich_tables_with_timeline(local_tables, reconstructed_timeline)` and invoked it inside `chunk_single_page()` so pre-extracted JSONs carrying `reconstructed_timeline` populate empty timeline columns before chunking.
  - Preserved `timeline_row_provenance` in `chunk_local_table()` `relationships`.
- `tests/unit/test_phase_d7_2_table_completeness.py` (new): Synthetic/isolated tests for 14-row timeline enrichment, mismatch/missing guards, Table 0/1/2 non-overlapping bounding boxes, provenance, and deterministic chunking.
- `PHASE_D7_2_TABLE_COMPLETENESS_REMEDIATION_REPORT.md` (new).

---

## 3. Before / After & All 14 Row-to-Timeline Associations

- **Before (D.7.1):** `1. Article: 136 ; ... ; Expected time period for receipt/payment: ` (empty)
- **After (D.7.2 Staging):** `1. Article: 136 ; ... ; Expected time period for receipt/payment: 2025–2028`

| # | Article | Brief Description | SoFP Area | 2024–25 (£m) | 2023–24 (£m) | Expected Time Period |
|---:|---|---|---|---:|---:|---|
| 1 | 136 | Own resources | Receivables | 106 | 1,301 | `2025–2028` |
| 2 | 136 | Own resources | Payables | (99) | (58) | `2025–2026` |
| 3 | 140 | Reste à Liquider | Receivables | 123 | 127 | `2025–2042` |
| 4 | 140 | Reste à Liquider | Payables | (379) | (1,072) | `2025–2025` |
| 5 | 140 | Reste à Liquider | Provision | (2,400) | (3,730) | `2025–2030` |
| 6 | 141 | Fine Revenue | Receivables | 407 | 44 | `2025–2025` |
| 7 | 142 | Pension Liabilities | Payables | (143) | (168) | `2025–2031` |
| 8 | 142 | Pension Liabilities | Provision | (7,043) | (6,731) | `2025–2064` |
| 9 | 143 | Loans | Receivables | 657 | 772 | `2025–2050` |
| 10 | 143 | Loans | Payables | (2) | (3) | `2025–2042` |
| 11 | 144 | Financial Instruments | Receivables | 304 | 343 | `2025–2035` |
| 12 | 145 & 146 | Assets | Receivables | 36 | 73 | `2025–2025` |
| 13 | 147 | Legal Cases | Provision | (87) | (93) | `2025–2025` |
| 14 | 150 | European Investment Bank | Receivables | 1,478 | 1,710 | `2025–2031` |

---

## 4. Bounding Boxes (Upright 2200×1700 `rendered_page_pixels`)

- **Table 0 (`EU Financial Settlement – Summary`):** `[117, 220, 1110, 959]` (unchanged)
- **Table 1 (`SoFP Totals`):** `[117, 959, 1110, 1124]` (4 rows preserved)
- **Table 2 (`Quantified Contingent assets and liabilities`):** `[117, 1124, 1110, 1289]` (3 rows preserved)

---

## 5. Staging Chunk-Generation Results (`chunker.chunk_single_page`)

Produced **4 chunks** (all `page=[183]`, `Units: £m`, exact `bounding_boxes`):
- `chk_ba36ed965b5392dd` (`table_row_group`, part 1/2, rows 1–8 with populated `Expected time period for receipt/payment`)
- `chk_e01b8ed3f79fcf95` (`table_row_group`, part 2/2, rows 9–14 with populated `Expected time period for receipt/payment`)
- `chk_cc36503ceca5a935` (`table_full`, `SoFP Totals`, 4 rows, `bboxes=[[117, 959, 1110, 1124]]`)
- `chk_8bd4b3f42a89034a` (`table_full`, `Quantified Contingent assets and liabilities`, 3 rows, `bboxes=[[117, 1124, 1110, 1289]]`)

---

## 6. Test Results

- **`py_compile`:** Passed on `matrix_geometry.py`, `chunker.py`, and `tests/unit/test_phase_d7_2_table_completeness.py`.
- **Phase D.7 & D.7.2 Unit Suites (`test_phase_d7_2_table_completeness.py` + `test_phase_d7_table_reconstruction.py`):** **5/5 tests passed (`OK` in 0.909s)**.
- **Full `python -m unittest discover -s tests -v`:** **52 tests ran in 29.846s** — **50 passed**, **2 pre-existing unrelated failures** in `unit.test_diagram_extraction_and_page_refs` (`test_diagonal_curved_dashed_dotted_and_arrowheads`, `test_figure_12_regression_if_present`).
- **`python verify_stage2.py`:** **OVERALL RESULT: PASS**.

---

## 7. Production Data Protection Status

- PostgreSQL total `chunks`: **1,460** (`Financial.pdf`: **1,426**) — unchanged.
- FAISS `chunks.faiss` vectors (`ntotal`): **2,325** (`map_chunks=1,460`, `map_vectors=2,325`, `missing_faiss=0`, `orphan_faiss=0`; `updated_at: 2026-12-25T18:28:38.452019+00:00`, prior to Phase D.7.2 start) — not modified by Phase D.7.2.
- Staging JSON and chunks were **not** promoted into production.
