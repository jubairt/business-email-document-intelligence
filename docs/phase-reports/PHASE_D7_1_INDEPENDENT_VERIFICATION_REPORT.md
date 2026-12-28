# PHASE D.7.1 — INDEPENDENT READ-ONLY VERIFICATION REPORT

**Project:** Business Email & Document Intelligence System  
**Target:** `Financial.pdf` — Printed Page **182** / Physical PDF Page **183** (`page_183.png` / `page_183.json`)  
**Mode:** Strictly Read-Only Independent Verification  

---

## 1. Overall Verdict

**VERIFIED WITH LIMITATIONS**

All financial figures (`14/14` main rows, `4/4` SoFP totals, `3/3` quantified contingent rows), all `5/5` legend categories, and all `14/14` timeline bars in staging (`scratch/d7_staging_docling/extracted/page_183.json`) match the upright original PDF image (`p183_upright.png`) 100% accurately, with zero hallucinated or inverted numbers (including `(99)`).

Two structural/chunking limitations prevent an unconditional `VERIFIED` verdict:
1. In `Table 0`, column 6 (`Expected time period for receipt/payment`) is empty (`""`) in all 14 rows, and `reconstructed_timeline` is stored at top-level `page_183["reconstructed_timeline"]` rather than inside `visual_reconstructions` — so `chunker.chunk_single_page()` emits **4** table chunks with empty `Expected time period for receipt/payment:` fields and no timeline/legend chunk unless paired with the existing production visual chunk `chk_92dd29b4b5f26366`.
2. `Table 1` (`SoFP Totals`) and `Table 2` (`Quantified Contingent assets and liabilities`) have `bbox: None` (only `Table 0` has `bbox: [117, 220, 1110, 959]`).

---

## 2. Main Financial Table Row-by-Row Verification (`14/14` Rows Verified)

Compared directly against `p183_upright.png` (printed page 182):

| # | Article | Brief Description | SoFP Area | 2024–25 (£m) | 2023–24 (£m) | Match |
|---:|---|---|---|---:|---:|---|
| 1 | 136 | Own resources | Receivables | 106 | 1,301 | EXACT |
| 2 | 136 | Own resources | Payables | (99) | (58) | EXACT |
| 3 | 140 | Reste à Liquider | Receivables | 123 | 127 | EXACT |
| 4 | 140 | Reste à Liquider | Payables | (379) | (1,072) | EXACT |
| 5 | 140 | Reste à Liquider | Provision | (2,400) | (3,730) | EXACT |
| 6 | 141 | Fine Revenue | Receivables | 407 | 44 | EXACT |
| 7 | 142 | Pension Liabilities | Payables | (143) | (168) | EXACT |
| 8 | 142 | Pension Liabilities | Provision | (7,043) | (6,731) | EXACT |
| 9 | 143 | Loans | Receivables | 657 | 772 | EXACT |
| 10 | 143 | Loans | Payables | (2) | (3) | EXACT |
| 11 | 144 | Financial Instruments | Receivables | 304 | 343 | EXACT |
| 12 | 145 & 146 | Assets | Receivables | 36 | 73 | EXACT |
| 13 | 147 | Legal Cases | Provision | (87) | (93) | EXACT |
| 14 | 150 | European Investment Bank | Receivables | 1,478 | 1,710 | EXACT |

---

## 3. SoFP Totals Verification (`4/4` Rows Verified)

| Row | Description | 2024–25 (£m) | 2023–24 (£m) | Match |
|---:|---|---:|---:|---|
| 1 | Receivables (Note 7) | 3,111 | 4,370 | EXACT |
| 2 | Payables (Note 9) | (623) | (1,301) | EXACT |
| 3 | Provisions (Note 19) | (9,530) | (10,544) | EXACT |
| 4 | Total | (7,042) | (7,485) | EXACT |

---

## 4. Quantified Contingent Assets and Liabilities Verification (`3/3` Rows Verified)

| Row | Description | 2024–25 (£m) | 2023–24 (£m) | Match |
|---:|---|---:|---:|---|
| 1 | Assets (141) | 832 | 1,300 | EXACT |
| 2 | Liabilities (136 & 147) | (71) | (91) | EXACT |
| 3 | Remote liabilities (150) | (31,075) | (31,552) | EXACT |

---

## 5. Timeline Year and Bar Verification (`20/20` Years, `14/14` Bars Verified)

- **Timeline years:** `['2025', '2026', '2027', '2028', '2029', '2030', '2031', '2032', '2033', '2034', '2035', '2036', '2037', '2038', '2039', '2040', '2041', '2042', '2050', '2064']` (`20/20` exact match to `p183_upright.png`, including `→ 2050` and `→ 2064`).
- **Timeline bars (`14/14` verified against `p183_upright.png`):**
  - Row 1 (`136 | Own resources | Receivables`): `2025-2028`, `FVtPL asset`, `[1111, 362, 1288, 405]` — EXACT
  - Row 2 (`136 | Own resources | Payables`): `2025-2026`, `FVtPL liability`, `[1111, 405, 1199, 448]` — EXACT
  - Row 3 (`140 | Reste à Liquider | Receivables`): `2025-2042`, `FVtPL asset`, `[1111, 448, 1910, 492]` — EXACT
  - Row 4 (`140 | Reste à Liquider | Payables`): `2025-2025`, `Amortised cost liability`, `[1111, 492, 1154, 536]` — EXACT
  - Row 5 (`140 | Reste à Liquider | Provision`): `2025-2030`, `Provision`, `[1111, 536, 1377, 579]` — EXACT
  - Row 6 (`141 | Fine Revenue | Receivables`): `2025-2025`, `FVtPL asset`, `[1111, 579, 1154, 620]` — EXACT
  - Row 7 (`142 | Pension Liabilities | Payables`): `2025-2031`, `Amortised cost liability`, `[1111, 620, 1421, 664]` — EXACT
  - Row 8 (`142 | Pension Liabilities | Provision`): `2025-2064`, `Provision`, `[1111, 664, 2088, 706]` — EXACT
  - Row 9 (`143 | Loans | Receivables`): `2025-2050`, `FVtPL asset`, `[1111, 706, 1999, 747]` — EXACT
  - Row 10 (`143 | Loans | Payables`): `2025-2042`, `FVtPL liability`, `[1111, 747, 1910, 788]` — EXACT
  - Row 11 (`144 | Financial Instruments | Receivables`): `2025-2035`, `FVtPL asset`, `[1111, 788, 1599, 830]` — EXACT
  - Row 12 (`145 & 146 | Assets | Receivables`): `2025-2025`, `FVtPL asset`, `[1111, 830, 1154, 874]` — EXACT
  - Row 13 (`147 | Legal Cases | Provision`): `2025-2025`, `Provision`, `[1111, 874, 1154, 918]` — EXACT
  - Row 14 (`150 | European Investment Bank | Receivables`): `2025-2031`, `Amortised cost asset`, `[1111, 918, 1421, 959]` — EXACT

---

## 6. Legend Verification (`5/5` Verified)

1. `FVtPL asset` — pink (`BGR [186.0, 200.0, 240.0]`, `[1201, 960, 1289, 1001]`) — EXACT
2. `FVtPL liability` — yellow (`BGR [112.0, 212.0, 251.0]`, `[1601, 960, 1689, 1001]`) — EXACT
3. `Amortised cost asset` — dark pink (`BGR [168.0, 128.0, 233.0]`, `[1201, 1002, 1289, 1042]`) — EXACT
4. `Amortised cost liability` — light blue (`BGR [232.0, 216.0, 195.0]`, `[1601, 1002, 1689, 1042]`) — EXACT
5. `Provision` — green (`BGR [179.0, 198.0, 130.0]`, `[1601, 1043, 1689, 1083]`) — EXACT

---

## 7. Chunking & Provenance Verification

`chunker.chunk_single_page()` on staging `page_183.json` produced **4 chunks** (`page=[183]`, `Units: £m` in all 4):
- `chk_5313802252747b07` (`table_row_group`, part 1/2, rows 1–8 of Table 0)
- `chk_2d74e4ac930da858` (`table_row_group`, part 2/2, rows 9–14 of Table 0)
- `chk_4d858ddb14e43ed4` (`table_full`, Table 1 `SoFP Totals`, 4 rows)
- `chk_436c052e2ffd5322` (`table_full`, Table 2 `Quantified Contingent assets and liabilities`, 3 rows)

---

## 8. Discrepancies Found

1. **Empty column 6 in Table 0 chunks:** `Expected time period for receipt/payment` is `""` in all 14 rows of `Table 0`, and `reconstructed_timeline` is not passed into `chunk_single_page()` (`gemini_reconstructions` / `visual_reconstructions`).
2. **Missing `bbox` on Tables 1 & 2:** `tables_data[1]["bbox"]` and `tables_data[2]["bbox"]` are `None` (only `tables_data[0]` has `bbox: [117, 220, 1110, 959]`).

---

## 9. Checks Not Completed

- No production promotion or live Gemini QA on the staging chunks was performed (prohibited by strict read-only rules).

---

## 10. Promotion Recommendation

**SAFE TO PROMOTE CONDITIONALLY (with preservation of existing visual chunk `chk_92dd29b4b5f26366`):**
- Promoting staging `tables_data` + `table_signatures` into `data/extracted_pages/page_183.json` and replacing ONLY the collapsed `chk_b92150727e024950` (`table_full`) with the 4 new structured table chunks (`chk_5313802252747b07`, `chk_2d74e4ac930da858`, `chk_4d858ddb14e43ed4`, `chk_436c052e2ffd5322`) while **preserving** the existing `chk_92dd29b4b5f26366` (`chart_group`) visual chunk will eliminate the `1×1` collapsed table defect without losing timeline/legend searchability.
- Optionally, before promotion, populate `Table 0` column 6 (`Expected time period for receipt/payment`) with each row's verified `start_year–end_year` and add `bbox` to `Table 1` and `Table 2`.
