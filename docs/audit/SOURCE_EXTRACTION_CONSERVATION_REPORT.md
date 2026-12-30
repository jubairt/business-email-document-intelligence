# Source-to-Extraction Conservation Report

**Date:** 2026-12-29  
**Module:** `conservation_checker.py`

## Capabilities Implemented

| Format | What Is Measured | Status Semantics |
|---|---|---|
| Digital PDF page | Native PyMuPDF text vs canonical text: `char_ratio`, `exact_match_count`, `normalized_match_count` (commas, `()`, `-`, currencies, `%`, trailing zeros), `unexplained_mismatches` | `PASS`, `REVIEW_NEEDED` |
| Scanned PDF page | Detects zero native characters | `NOT_APPLICABLE` (never falsely claims `PASS`) |
| CSV | Non-empty source rows/cells vs canonical `local_tables`/`tables_data` | `PASS`, `REVIEW_NEEDED` |
| XLSX | Non-empty `openpyxl` worksheet rows/cells vs canonical tables | `PASS`, `REVIEW_NEEDED` |
| DOCX | Paragraph count, paragraph numeric recall, non-empty table rows/cells | `PASS`, `REVIEW_NEEDED` |

## Test Results (`test_phase5_integrity_and_conservation.py`)

- `test_pdf_numeric_normalization_exact_vs_normalized_vs_missing` — **PASS** (`1` exact, `2` normalized, `1` unexplained `9999`)
- `test_scanned_pdf_page_marked_not_applicable` — **PASS**
- `test_csv_conservation_pass_and_detects_dropped_row` — **PASS** (`3` rows, `9` cells; dropped row flagged `REVIEW_NEEDED`)
- `test_xlsx_conservation_matches_extracted_units` — **PASS** (`3` rows, `6` cells)
- `test_docx_conservation_matches_extracted_units` — **PASS** (`1` paragraph, `2` rows, `4` cells)

## Explicit Limitations

- Numeric recall alone does **not** prove complete semantic extraction (e.g., swapped column associations or missing unnumbered headings/chart labels).
- Not yet wired automatically into live ingestion UI or batch dashboards (provided as a reusable verified module).
