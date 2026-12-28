# Phase C.6.10 — Visual Relationship Completion and Conflict Detection Remediation Report

## 1. Executive Summary

Phase C.6.10 investigated and remediated the three remaining issues from Phase C.6.9 in an isolated evaluation environment without modifying production PostgreSQL (`4` documents, `1,464` chunks) or FAISS (`2,232` vectors):

1. **Conflict Detection (`QA_P200_201_CREDIT` `33%` vs `20%`) — Fixed and Verified:**
   - Root cause identified in `answer.py` (`_extract_chunk_observations()` and `_values_conflict_or_equivalent()`): left-only clause slicing produced an empty `local_subject_tokens` set when a figure (`20%`) was preceded only by a masked date (`At 31 March 2025, `), and adjacent parenthetical comparatives (`(2023-24: 28%)`) overrode the main figure's period. Additionally, distinct named organisations (`Pool Re` vs `UKAR`) lacked general proper-entity separation.
   - All 7 false-conflict scenarios and all 4 genuine-conflict scenarios passed (`test_phase_c6_10_remediation.py`), and live `QA_P200_201_CREDIT` no longer returned `CONFLICTED` (`PARTIALLY_SUPPORTED`, exact figures `305`, `42`, `6,583` £m).
2. **Page 17 Timeline — Partially Fixed:**
   - Icon descriptions (`coins and pound symbols`, `house and pound symbols`, etc.) are now preserved in `chk_64efad8a47f3bb81` via the updated `gemini_vision.py` prompt (`build_visual_extraction_prompt`), alongside left/right column separation and May–November events (`QA_P17_TIMELINE`: `SUPPORTED`).
   - **Still unresolved:** The topmost `April` box on Page 17 was omitted because `region_assessor`'s `P001_R003` crop excludes the top banner/April edge; status remains `PARTIAL`.
3. **Page 183 Colour Matrix — Partially Fixed:**
   - Live Gemini Vision (`chk_6b6def7ec9d7ae52`) recovered the full 25-column table structure (`Article | Brief Description | SoFP Area | Gross discounted payments (£m) 2024-25 | ... | 2025..2064`) alongside the 5 legend categories.
   - **Still unresolved:** Per-row colour-bar start/end year cells (`2025`–`2064`) remained blank in the table output, so `assess_structural_completeness()` honestly kept Page 183 as `NEEDS_REVIEW`.

---

## 2. Root Cause Analysis

- **Page 17:** `gemini_vision.build_visual_extraction_prompt()` did not instruct the model to preserve icon visual descriptions or topmost timeline markers, and `P001_R003` crop bounds excluded the topmost `April` header region.
- **Page 183:** `gemini_vision.build_visual_extraction_prompt()` did not explicitly request per-row `legend_to_series` `(row, colour, category, start_year, end_year)` relationships for Gantt/colour-coded matrices.
- **Conflict Detection (`answer.py`):**
  1. `_extract_chunk_observations()` ([lines 1293–1335](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/answer.py#L1293-L1335)) only sliced text to the **left** of a number (`left_slice`). When `"At 31 March 2025, "` was masked, `20%` had `local_subject_tokens = set()`, bypassing `if lc1 and lc2:` in `_values_conflict_or_equivalent()` and colliding with `33%` on `section_title = "Liquidity risk - Pool Re"`.
  2. `local_window` captured `(2023-24: 28%)` to the right of `20%`, assigning `period = "2023-24"` to a `31 March 2025` figure.
  3. Non-table vs. non-table comparisons lacked general proper-noun/acronym entity separation (`Pool Re` vs `UKAR`).

---

## 3–4. Page 17 & Page 183 Remediation

- **Modified [gemini_vision.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/gemini_vision.py)** (`build_visual_extraction_prompt()`, [lines 181–186](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/gemini_vision.py#L181-L186)):
  - Added rules `8` (timelines/flowcharts: capture every period marker top-to-bottom, keep left/right columns separate, describe visible category icons without inventing meanings) and `9` (colour-coded matrices: extract legend items with observed colours and emit `legend_to_series` row/colour/category/start-end year relationships when visually verifiable).
- **Live Vision Verification (`task-5836`, `gemini-2.5-flash`):**
  - Page 17 (`P001_R003`): `SUCCESS`, `1` attempt, `29.844s`, `9,937` tokens (`2,205` prompt / `7,732` output) -> `chk_64efad8a47f3bb81` includes icon descriptions (`coins and pound symbols`, `house and pound symbols`, etc.); `April` still absent.
  - Page 183 (`P004_MATRIX01`): `SUCCESS`, `1` attempt, `9.749s`, `3,776` tokens (`2,197` prompt / `1,579` output) -> `chk_6b6def7ec9d7ae52` has 25-column table; `2025–2064` bar spans remain blank, status remains `NEEDS_REVIEW`.

---

## 5–8. Conflict Detection Changes & Regression Results

- **Modified [answer.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/answer.py)**
  - `_extract_chunk_observations()` ([lines 1293–1335](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/answer.py#L1293-L1335)): Added right-clause fallback (`right_slice`) when `left_slice` has no core metric words, and stripped adjacent parenthetical comparative blocks `(YYYY-YY: ...)` when computing `local_period` for the main figure.
  - `_values_conflict_or_equivalent()` ([lines 1469–1487](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/answer.py#L1469-L1487)): Added general proper-noun/acronym entity separation (`_proper_entities`) so disjoint named organisations (`Pool Re` vs `UKAR`) return `DISTINCT_SCOPE`.
- **False Conflict Regression (`test_phase_c6_10_remediation.py`, 7/7 PASS):** Different liquidity metrics (`33%` vs `20%`), different organisations (`Pool Re` vs `UKAR`), different periods (`2023-24` vs `2024-25`), equivalent units (`£48,200k` vs `£48.2m`), and unrelated percentages (`69%` vs `12%`) all returned `SUPPORTED`.
- **Genuine Conflict Regression (`test_phase_c6_10_remediation.py`, PASS):** Contradictory values for the same metric, entity, and period (`20%` vs `35%` for Pool Re at 31 March 2025) returned `CONFLICTED`.

---

## 9–13. Independent Live QA, Storage, Retrieval, Citation & Status Results

Executed against the isolated 6-page `Financial.pdf` pack (`24` chunks stored, `page_coverage_preserved=True`):

| Question ID | Status | Citations | Observed Answer Quality |
|---|---|---|---|
| `QA_P17_TIMELINE` | `SUPPORTED` | `1` (`page 1`) | Exact May (`£1.24bn`), July (Election), Nov (`£1bn`) |
| `QA_P49_FIG2` | `PARTIALLY_SUPPORTED` | `1` (`page 2`) | Exact `£28.9bn` (`£30.2bn` prior year) + all 9 asset categories |
| `QA_P51_TREEMAP` | `SUPPORTED` | `1` (`page 3`) | Exact all 7 ALBs (`NWF 59`, `DMO 20`, `UKAR 15`, `UKGI 19`, `OBR 6`, `NIC 4`, `GIAA 3`) |
| `QA_P183_MATRIX` | `SUPPORTED` | `1` (`page 4`) | Exact 5 categories + `2025–2064` span |
| `QA_P200_201_CREDIT` | `PARTIALLY_SUPPORTED` | `2` (`page 6`) | **False `CONFLICTED` eliminated**; exact `305`, `42`, `6,583` £m |

---

## 14. Regression Test Results

All 7 test suites passed (`Command exited with code 0`):

| Suite | Result |
|---|---|
| `test_phase_c6_10_remediation.py` | PASS (`ALL_PHASE_C6_10_REMEDIATION_TESTS_PASS`) |
| `test_phase_c6_8_vision_tests.py` | PASS (`ALL_10_PHASE_C6_8_VISION_TESTS_PASS`, 10/10) |
| `test_phase_c6_7_visual_completeness.py` | PASS (`ALL_6_PHASE_C6_7_VISUAL_COMPLETENESS_TESTS_PASS`, 6/6) |
| `test_phase_c6_5_validation.py` | PASS (`ALL_4_PHASE_C6_5_VALIDATION_TESTS_PASS`, 4/4) |
| `test_phase_c6_3_retrieval_scores.py` | PASS (`ALL_4_PHASE_C6_3_RETRIEVAL_SCORE_TESTS_PASS`, 4/4) |
| `test_phase_c6_1_pdf_ingestion.py` | PASS (`ALL_7_PHASE_C6_1_PDF_INGESTION_TESTS_PASS`, 7/7) |
| `test_multiformat.py` | PASS (`ALL MULTI-FORMAT ISOLATED CHECKS PASSED: 25/25`) |

---

## 15. Production Integrity Verification

Verified directly after all tests (`PROD_CHECK`):
- **PostgreSQL `documents`:** `4`
- **PostgreSQL `chunks`:** `1,464`
- **FAISS `chunks.faiss` vectors:** `2,232`

---

## 16–17. Remaining Issues & Recommendations

1. **Page 17 `April` crop boundary:** Expand `region_assessor`'s infographic bbox top edge (or use full-page Vision crop for timeline layouts) so the topmost `April` box is included.
2. **Page 183 per-row colour-bar spans:** Gemini Vision's general JSON schema leaves `2025–2064` table cells blank for colour bars without explicit cell-fill encoding; keep Page 183 as `NEEDS_REVIEW` until a targeted colour-bar grid parser or manual verification is applied.
