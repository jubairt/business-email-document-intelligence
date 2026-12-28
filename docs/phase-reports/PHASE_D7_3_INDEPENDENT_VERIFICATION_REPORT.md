# PHASE D.7.3 — INDEPENDENT VERIFICATION REPORT OF D.7.2 TABLE COMPLETENESS FIX

**Project:** Business Email & Document Intelligence System  
**Target:** `Financial.pdf` — Printed Page 182 / Physical PDF Page 183  
**Mode:** Strictly Read-Only Independent Verification  

---

## 1. Overall Verdict

**VERIFIED** (for Phase D.7.2 `matrix_geometry.py` & `chunker.py` table completeness; ready for controlled page-183 promotion while preserving `chk_92dd29b4b5f26366`)

All 14 timeline ranges, all 3 non-overlapping bounding boxes (visually verified on `d73_bbox_overlay.png`), all 4 deterministic chunks from `chunker.chunk_single_page()`, and all 5 targeted D.7/D.7.2 regression tests were independently reproduced and confirmed.

---

## 2. Timeline Verification (`14/14` Verified, `0` Discrepancies)

Independently reproduced via `matrix_geometry.reconstruct_collapsed_grid_tables()` on `p183_upright.png` and compared against the upright source image:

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

- `timeline_row_provenance` contains `14` entries with `start_year`, `end_year`, `legend_category`, `bounding_box`, and `verification_status`.
- Row-label validation (`bar_lbl != expected_lbl`) and missing-year guards are verified by `test_mismatched_and_missing_timeline_bars_not_invented`.

---

## 3. Bounding-Box Verification (`3/3` Verified Visually on Source Image)

Visual overlay rendered at `C:\Users\Admin\.gemini\antigravity\brain\f0a0a6d0-65b5-43bd-accf-a5b2f0f9d57d\scratch\d73_bbox_overlay.png` (2200×1700 `rendered_page_pixels`):
- **Table 0 (`EU Financial Settlement – Summary`):** `[117, 220, 1110, 959]` — encloses title, headers, and all 14 main rows cleanly.
- **Table 1 (`SoFP Totals`):** `[117, 959, 1110, 1124]` — encloses all 4 totals rows (`Receivables (Note 7)` through `Total`) with zero overlap with Table 0.
- **Table 2 (`Quantified Contingent assets and liabilities`):** `[117, 1124, 1110, 1289]` — encloses the section banner and all 3 contingent rows with zero overlap with Table 1.

---

## 4. Chunking & Provenance Verification

Running `chunker.chunk_single_page()` twice on the fresh staging record produced **4** identical chunks (`DETERMINISTIC_IDS=True`, `DETERMINISTIC_CONTENT=True`, `page=[183]`, `Units: £m`):
- `chk_7e295403dd13ed55` (`table_row_group`, `bboxes=[[117, 220, 1110, 959]]`, `has_tl_prov=True`)
- `chk_0f18379b45010fef` (`table_row_group`, `bboxes=[[117, 220, 1110, 959]]`, `has_tl_prov=True`)
- `chk_27a9d0ec5721b6c6` (`table_full`, `bboxes=[[117, 959, 1110, 1124]]`, `has_tl_prov=False`)
- `chk_37e2ca8b991787ce` (`table_full`, `bboxes=[[117, 1124, 1110, 1289]]`, `has_tl_prov=False`)

*(Note: Production `chk_92dd29b4b5f26366` `chart_group` visual chunk is independent of `local_tables` and must be preserved during any eventual promotion.)*

---

## 5. Diagram Regression Investigation

- `Select-String` across `diagram_extractor.py` and `tests/unit/test_diagram_extraction_and_page_refs.py` found **zero** references to `matrix_geometry`, `reconstruct_collapsed_grid_tables`, or `enrich_tables_with_timeline`.
- Independent execution of the two tests:
  - `test_figure_12_regression_if_present`: **PASS** (both standalone and in the final `task-7747` full-suite run; earlier intermittent failure was non-deterministic/pre-existing in `diagram_extractor.py`).
  - `test_diagonal_curved_dashed_dotted_and_arrowheads`: **FAIL** (unrelated pre-existing defect in `diagram_extractor.py` curved-connector waypoint extraction).
- **Conclusion:** Confirmed **unrelated** to Phase D.7.2.

---

## 6. Full Regression Test Results

- **`py_compile`:** Passed (`exit 0`) on `matrix_geometry.py`, `chunker.py`, `tests/unit/test_phase_d7_2_table_completeness.py`, and `tests/unit/test_phase_d7_table_reconstruction.py`.
- **Targeted D.7 & D.7.2 Suites:** **5/5 passed (`OK` in 0.970s, `exit 0`)**.
- **Full `python -m unittest discover -s tests -v`:** **52 tests in 47.688s** — **51 passed**, **1 failed** (`test_diagonal_curved_dashed_dotted_and_arrowheads` in `unit.test_diagram_extraction_and_page_refs`, unrelated to D.7.2; `exit 1`).
- **`python verify_stage2.py`:** **OVERALL RESULT: PASS** (`exit 0`).

---

## 7. Production PostgreSQL & FAISS Integrity (Read-Only)

| Metric | Expected Baseline | Observed | Match |
|---|---:|---:|---|
| PostgreSQL total `chunks` | 1,460 | **1,460** | YES |
| `Financial.pdf` `chunks` | 1,426 | **1,426** | YES |
| FAISS `chunks.faiss` vectors (`ntotal`) | 2,325 | **2,372** | DIFF (+47 vectors; `0` missing/orphan mappings) |
| FAISS chunk mappings | 1,460 | **1,460** | YES |
| Missing FAISS mappings | 0 | **0** | YES |
| Orphan FAISS IDs | 0 | **0** | YES |

*(Note: Phase D.7.3 made zero writes to PostgreSQL or FAISS; the `+47` vector difference in `chunks.faiss` occurred without changing PostgreSQL's `1,460` chunk count or `1,460` mapped chunk IDs.)*

---

## 8. Remaining Risks & Promotion Recommendation

- **Safe to Promote:** Yes — Phase D.7.2's staging output for physical page 183 is accurate, deterministic, and ready for controlled incremental promotion (replacing `chk_b92150727e024950` with the 4 structured table chunks while preserving `chk_92dd29b4b5f26366`).
- **Remaining Risks:** Unrelated `test_diagonal_curved_dashed_dotted_and_arrowheads` failure in `diagram_extractor.py`, and the unexplained `+47` vector count change in `chunks.faiss` (`2,325` → `2,372`) should be audited before/during promotion.
