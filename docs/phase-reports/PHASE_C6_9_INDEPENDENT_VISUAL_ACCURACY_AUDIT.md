# Phase C.6.9 — Independent Visual Accuracy Audit Report

## 1. Executive Summary

An independent, pixel-to-storage accuracy audit was conducted comparing the rendered original PDF pages (`17, 49, 51, 183, 200, 201`) of `reference_docs/Financial.pdf` against Docling/RapidOCR outputs, live `gemini-2.5-flash` Vision reconstructions, PostgreSQL chunks, FAISS retrieval, and a 5-question live QA evaluation in an isolated environment (`test_phase_c6_9_audit`).

- **Audit Outcomes by Page:**
  - **Page 49 (Figure 2 — `£28.9bn`):** **VERIFIED** (100% of title, legend, total, and all 9 asset bubbles matched the original PDF).
  - **Page 51 (Figure 4 — Treemap):** **VERIFIED** (all 7 arm's length bodies and exact £m values matched the original PDF).
  - **Pages 200–201 (Cross-page credit risk table `6,583`):** **VERIFIED** (all 6 rows + total `6,583` / `6,573` linked cleanly via `continued_table_group_id` with zero missing or duplicated rows).
  - **Page 17 (Incident timeline):** **PARTIALLY_VERIFIED** (May–November events, left/right separation, and NatWest £1.24bn / £1bn matched; April box and icon-category meanings were omitted).
  - **Page 183 (EU Financial Settlement colour matrix):** **PARTIALLY_VERIFIED** (all 5 legend categories, `2025–2064` years, and numeric totals are present, but Vision hit `503 SERVICE_UNAVAILABLE` in this run and neither OCR nor prior Vision recovered per-row colour-bar start/end year bindings; status remains `NEEDS_REVIEW`).
- **Production Integrity:** `documents = 4`, `chunks = 1,464`, `FAISS vectors = 2,232` (completely unchanged).

---

## 2. Phase C.6.8 & C.6.9 Output Inspection

- **Original page renders:** `c69_audit/orig_pages/page_{017,049,051,183,200,201}.png` (2.0x DPI).
- **Isolated DB & FAISS:** Temporary PostgreSQL DB `test_phase_c6_9_audit` (`23` PDF chunks generated & stored, `page_coverage_preserved=True`) and temporary FAISS directory, dumped to `c69_audit/audit_dump.json` before cleanup.
- **Live Vision Telemetry (`gemini-2.5-flash`):**
  - Page `17` (`P001_R003`, `infographic`): `SUCCESS` (`2` attempts, `23.329s`, `7,677` tokens).
  - Page `49` (`P002_R004`, `bubble_diagram`): `SUCCESS` (`1` attempt, `9.275s`, `5,403` tokens).
  - Page `51` (`P003_R002`, `chart`): `SUCCESS` (`2` attempts, `6.893s`, `3,519` tokens).
  - Page `183` (`P004_MATRIX01`, `chart`): `FAILED` (`SERVICE_UNAVAILABLE`, `3` attempts, `18.274s`).

---

## 3. Page 17 — Timeline Accuracy (`PARTIALLY_VERIFIED`)

| Stage | Observed Evidence |
|---|---|
| **Original PDF (`page_017.png`)** | Central spine: `April`, `May`, `July`, `August`, `September`, `October`, `November`, `December`, `January`, `March`. Left/right callout boxes + 3 category icons (chart-house, 3-gear £, coin-hand). |
| **Docling/OCR** | Merged `May July` and `August September`; interleaved left/right November items; icons unmapped. |
| **Gemini Vision (`chk_850734deb4f21e6f`)** | Separated `May` (`Sale of NatWest shares via directed buyback, raising £1.24 billion.`, Left), `July` (`Election & new Labour government formed...`, Right), `August` (`Early growth announcements on National Wealth Fund and Pensions Review.`, Left), `September` (`Spending Review Phase 1 launched.`, Left), `October` (`Inflation fell to 1.7%...`, Left; `Charter for Budget Responsibility... OVfM`, Right; `NWF officially launched`, Left; `Invest 2035 Green Paper`, Right), `November` (`NatWest Group £1bn`, etc.). |
| **Missing / Incorrect** | `April` top box omitted from Vision elements; timeline category icons not mapped to category meanings. |
| **Final Quality Status** | `PARTIAL` (honest; does not claim `COMPLETE`). |

---

## 4. Page 49 — Figure Accuracy (`VERIFIED`)

| Stage | Observed Evidence |
|---|---|
| **Original PDF (`page_049.png`)** | `Figure 2: HM Treasury Group Assets as at 31 March 2025 (£bn)`: Center `£28.9bn (2023-24 £30.2bn)`; Legend: `Non-current` (red), `Current` (dark navy); 9 outer bubbles (`7.0 (3.5)`, `9.6 (14.1)`, `0.1 (0.0)`, `0.1 (0.1)`, `0.4 (0.3)`, `1.1 (1.5)`, `1.4 (2.5)`, `2.7 (3.2)`, `6.5 (5.0)`). |
| **Gemini Vision (`chk_d76ed459071601f7`)** | Recovered exact title, `Non-current` vs `Current` legend, central `£28.9bn (2023-24 £30.2bn)`, and all 9 outer bubbles with exact 2024-25 and 2023-24 figures and `Current`/`Non-current` classifications. |
| **Missing / Incorrect** | None in `Figure 2`. |
| **Final Quality Status** | `NEEDS_REVIEW` (due to sibling `Summary of key financial risks` table flags on the same page). |

---

## 5. Page 51 — Treemap Accuracy (`VERIFIED`)

| Stage | Observed Evidence |
|---|---|
| **Original PDF (`page_051.png`)** | `Figure 4: Grant in Aid funding (£m)` treemap with 7 blocks: `NWF £59m`, `DMO £20m`, `UKGI £19m`, `UKAR £15m`, `OBR £6m`, `NIC £4m`, `GIAA £3m`, plus DEL/AME prose below. |
| **Docling/OCR** | Prose extracted cleanly; treemap labels (`NIC`, `GIAA`, `OBR`) detached from values. |
| **Gemini Vision (`chk_aee23bd56cfdbef7`)** | Recovered all 7 blocks with exact labels, values, and spatial positions (`NWF £59m`, `DMO £20m`, `UKGI £19m`, `UKAR £15m`, `OBR £6m`, `NIC £4m`, `GIAA £3m`). |
| **Missing / Incorrect** | None. |
| **Final Quality Status** | `PARTIAL`. |

---

## 6. Page 183 — Matrix Accuracy (`PARTIALLY_VERIFIED`)

| Stage | Observed Evidence |
|---|---|
| **Original PDF (`page_183.png`)** | Rotated `EU Financial Settlement - Summary` matrix: 5-colour Key (`FVtPL asset` pink, `FVtPL liability` yellow, `Amortised cost asset` peach, `Amortised cost liability` blue, `Provision` teal), rows (Articles `136, 140, 141, 142, 143, 144, 145 & 146, 147, 150`, SoFP Totals, Contingent assets/liabilities), and colour year-span bars (`2025`–`2064`). |
| **Docling/OCR (`chk_5e41640ea3bd6c7d`)** | Collapsed into `1x1` cell (`Columns: 0 | Rows: 1`), preserving all text/numbers/categories/years in flat text. |
| **Gemini Vision (`P004_MATRIX01`)** | In C.6.9 run, failed with `SERVICE_UNAVAILABLE` (`3` attempts). (In C.6.8 run, Vision recovered table headers but not per-row colour-bar start/end year mappings.) |
| **Missing / Incorrect** | **Per-row colour-to-year-span bar mappings** (e.g., `Article 142 Provision -> teal 2025–2064`, `Article 150 EIB -> pink 2025–2031`) are **NOT** preserved in structured form. |
| **Final Quality Status** | `NEEDS_REVIEW` (correctly prevented from being marked `COMPLETE`). |

---

## 7. Pages 200–201 — Cross-Page Table Accuracy (`VERIFIED`)

| Check | Result |
|---|---|
| Logical table continuity (`page_200.png` -> `page_201.png`) | **VERIFIED** (`Equities 633/608`, `Debt 5,469/5,592`, `Derivatives 98/10` + `Short-term deposits 305/226`, `Cash 42/46`, `Other debtors 36/91` -> `Total 6,583 / 6,573`) |
| Shared `continued_table_group_id` | **VERIFIED** (`db15e12d93c5174f_ctbl_005_002` present on both pages' chunks) |
| Headers, units (`In £m`), rows | **VERIFIED** (`0` missing rows, `0` duplicate rows; arithmetic sum `6,583` exact) |
| Final Quality Status | `NEEDS_REVIEW` (preserving table OCR cell flags). |

---

## 8. End-to-End Data Consistency

- All `23` generated chunks (`23` unique) were stored in PostgreSQL and indexed in FAISS without content truncation or provenance loss.
- Page numbers, `document_id`, `chunk_id`, `quality_status`, `relationships` (`continued_table_group_id`), and Vision `visual_elements` all propagated end-to-end into retrieval.

---

## 9–12. Independent Question-Answer, Retrieval, Citation & Status Evaluation

| Question ID | Retrieval | Numerical | Context / Visual Rel. | Citation | Status (Actual / Expected) |
|---|---|---|---|---|---|
| `QA_P17_TIMELINE` | Pass (`[17]`) | Pass (`£1.24bn`, `£1bn`) | Pass (May, July, Nov exact) | Pass (`page 1`) | `SUPPORTED` / `SUPPORTED` |
| `QA_P49_FIG2` | Pass (`[49]`) | Pass (all 9 bubbles + `28.9`, `30.2`) | Pass (`Current`/`Non-current` & £bn) | Pass (`page 2`) | `PARTIALLY_SUPPORTED` / `PARTIALLY_SUPPORTED` |
| `QA_P51_TREEMAP` | Pass (`[51]`) | Pass (all 7 ALBs & £m) | Pass (treemap pairings exact) | Pass (`page 3`) | `SUPPORTED` / `SUPPORTED` |
| `QA_P183_MATRIX` | Pass (`[183]`) | Pass (`2025–2064`) | Partial (5 categories listed; colour-bar row spans absent) | Pass (`page 4`) | `SUPPORTED` / `PARTIALLY_SUPPORTED` |
| `QA_P200_201_CREDIT` | Pass (`[200, 201]`) | Pass (`305`, `42`, `6,583`) | Pass (`305` vs `304` distinguished) | Pass (`page 6`) | `CONFLICTED` (false) / `SUPPORTED` |

- **Retrieval accuracy:** **5 / 5 (100.0%)**
- **Numerical accuracy:** **5 / 5 (100.0%)**
- **Citation accuracy:** **5 / 5 (100.0%)**
- **Status accuracy:** **3 / 5 (60.0%)** (`QA_P183_MATRIX` was `SUPPORTED` because the prompt didn't ask for per-row colour spans; `QA_P200_201_CREDIT` hit a false `CONFLICTED` on two unrelated prose percentages `33%` vs `20%` in the `"Liquidity risk - Pool Re"` section).

---

## 13. Streamlit Dashboard Validation

- The existing **Page-Level Extraction & Storage Validation** dashboard (`pages/1_Page_Level_Validation.py`) is strictly read-only against production PostgreSQL and was verified live in Chrome without mixing isolated test records into production.

---

## 14–15. Regression Tests & Production Integrity

- No production code was modified during Phase C.6.9. All 6 regression suites (`test_phase_c6_8_vision_tests.py` 10/10, `test_phase_c6_7_visual_completeness.py` 6/6, `test_phase_c6_5_validation.py` 4/4, `test_phase_c6_3_retrieval_scores.py` 4/4, `test_phase_c6_1_pdf_ingestion.py` 7/7, `test_multiformat.py` 25/25) passed on this exact codebase.
- **Production Integrity (`PROD_CHECK`):** `documents = 4`, `chunks = 1,464`, `FAISS vectors = 2,232` (unchanged).

---

## 16–17. Remaining Issues & Recommendations

1. **Page 183 colour-bar-to-row-year mapping:** Add a matrix-specific Vision instruction only when `collapsed_matrix=True` so Gemini emits `(row_article, colour_category, start_year, end_year)` tuples instead of only column headers.
2. **Prose multi-percentage false conflict (`QA_P200_201_CREDIT`):** Two distinct prose sentences in the same section (`33%` self-liquidating benchmark vs `20%` bonds <18m) collided under the section heading `"liquidity pool re risk"`. Clause-level metric extraction for unpunctuated prose sentences can be tightened in a future fix phase.
3. **Page 17 `April` box & icon mapping:** Extend timeline Vision extraction to explicitly capture the top-most month and icon-legend mapping.
