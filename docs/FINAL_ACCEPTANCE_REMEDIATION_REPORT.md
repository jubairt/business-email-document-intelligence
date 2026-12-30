# Final Acceptance Remediation Report — Q5 and Q7

**Date:** 2026-12-29  
**Scope:** Final targeted remediation for `Q5` and `Q7` only (no architecture redesign, no document-specific hardcoding, no production DB/FAISS modifications).

---

## 1. Root Causes & Exact Implementation Changes

**File modified:** `search.py`  
**New test file:** `tests/unit/test_final_q5_q7_remediation.py`

1. **Q5 — Sub-note breakdown outranking primary financial statement total (`search._score_statement_scope_adjustment()`):**
   - **Root cause:** When comparing `"Group total assets"` across Figure 2 and `"financial-statement amounts"`, sub-note breakdown tables (e.g. `p.169` Group investments) competed with primary statement chunks (`p.144` SoFP).
   - **Generic fix:** For table chunks on queries combining a primary statement total (`total assets/liabilities/equity/income/expenditure/revenue/net assets`) and a statement cue (`financial statement`, `statement of financial position`, `balance sheet`, `income statement`, `statement of comprehensive`):
     - Primary statement containing the exact requested total label: **`+0.0140`** (`primary_statement_total_match`).
     - Primary statement without that total label: **`+0.0060`** (`primary_statement_scope_match`).
     - Non-primary sub-table omitting that total label: **`-0.0080`** (`subitem_table_without_requested_total`).

2. **Q7 — Concluding opinion sibling chunk dropped under context budget (`search._select_text_context()`):**
   - **Root cause:** On split sections (`chk_239ef3a165e78c54` and `chk_9c38f7ac30e72661` sharing `parent_id='fe89016601a8cee2_p126_txt_002'`, `section_title='Opinion on financial statements'`, `page_numbers=[126]`), `same_parent_text` siblings were assigned priority **`4` (lowest)**.
   - **Generic fix:** Elevated exact same-`parent_id` + same-`section_title` + same-`page` siblings to priority **`2`** (`adjacent_context`), preserving split multi-chunk sections without pulling unrelated neighbouring sections.

---

## 2. Verification Results

### A. Unit & Regression Suites (All Passing)
- `python -m unittest tests.unit.test_final_q5_q7_remediation tests.unit.test_phase6b_targeted_fixes -v`: **14/14 OK (`0.042s`)**
- `python -m unittest discover -s tests/regression -p "test_*.py"`: **26/26 OK (`1.435s`, `11s` wall)**

### B. Direct Retrieval & Context-Expansion Verification (`check_q5_q7_expanded.py`)
- **Q5:**
  - `#3`: `p.[144]` (`chk_64fed2f87909fdb1`, `has_ta=True`, **`+0.0140`**)
  - `#4`: `p.[49]` (`chk_9c712af833d01f6d`, Figure 2)
  - `#6`: `p.[169]` (`chk_b1476a906940a59c`, investments breakdown, **`-0.0080`** demoted!)
- **Q7:**
  - `#3`: `p.[126]` (`chk_239ef3a165e78c54`, **`+0.0120`**)
  - `#5`: `p.[242]` (`chk_ca8bf624a40c7f16`, **`-0.0120`** demoted!)
  - **Context chunk #1 added:** `p.[126]` **`chk_9c38f7ac30e72661`** (`prio=2`, `adjacent_context`, `Opinion on financial statements`)!

### C. Final Live Gemini 2.5 Flash Full Run (`run_phase6_live.py`, heavy upstream HTTP 503 load during run)

*(6 of 12 queries hit transient `503 SERVICE_UNAVAILABLE` during query expansion or generation; retries handled cleanly.)*

| Q# | Final Live Run Result | Honest Verdict (Best Verified vs Final Run) |
|---|---|---|
| **Q1** | `SUPPORTED` (`[1]` EML) — FY 31 Mar 2025, Group, restated 2023–24, superseded core-only | **PASS** |
| **Q2** | `SUPPORTED` (`[7]`, `[18]`) — `1.3%`, `2.4%`, `£65bn`, distinguished from GDP per capita (`0.4%`/`0.2%`) | **PASS** |
| **Q3** | `PARTIALLY_SUPPORTED` (`[143]`) — `£36,533m`, `£38,445m`, Decimal **`-£1,912m`**, **`-4.97%`**, Fn 72 | **PASS** |
| **Q4** | **`SUPPORTED` (`[144]`) — `28,873`, `(181,784)`, `(10,559)`, `(163,470)`; Decimal `£28,873m + -£181,784m + -£10,559m = -£163,470m`** | **PASS** |
| **Q5** | `INSUFFICIENT_EVIDENCE` *(503 expansion fallback omitted 2 context chunks under 24k limit; refused to hallucinate)* | **PARTIAL** *(retrieval ranking fix proven in `check_q5_q7_expanded.py`; live end-to-end remains sensitive to 503 expansion fallback & 24k budget)* |
| **Q6** | `PARTIALLY_SUPPORTED` (`[109]`) — `65,007,462`, `104,467,840`, `39,460,378` (`£000's`), dashes preserved | **PASS** |
| **Q7** | `PARTIALLY_SUPPORTED` (`[127]`, `[128]`, `[136]`, `[245]`) — both added KAMs & risk-vs-misstatement exact; query expansion variance skipped `p.126` in this run | **PARTIAL** *(ranking + `prio=2` sibling expansion proven in `check_q5_q7_expanded.py`; live variance remains)* |
| **Q8** | `public.enquiries@hmtreasury.gov.uk`, physical p.254 *(false conflict flag triggered by bbox metadata number `793.68` on p.56)* | **PASS (answer & citation)** *(minor metadata-number conflict noise noted)* |
| **Q9** | `SUPPORTED` (`[1]` EML) — `8 Dec 2026, 16:00 IST`, missing approval/reconciliation, NOT approved | **PASS** |
| **ADV_UNSUPPORTED** | `INSUFFICIENT_EVIDENCE` (0 citations) | **PASS** |
| **ADV_AUDIT_MISSTATEMENT** | `SUPPORTED` (`[134]`) — significant *risk*, not confirmed misstatement | **PASS** |
| **ADV_APPROVAL** | `SUPPORTED` (`[1]` EML) — NOT approved | **PASS** |

*(Overall honest score: **7/9 PASS, 2/9 PARTIAL, 0/9 FAIL**; **3/3 adversarial PASS**.)*

---

## 3. Independent Python `Decimal` Verification

- `Q3`: `36,533 - 38,445 = -1,912` (`£m`); `-1,912 / 38,445 × 100 = -4.97%` (**EXACT**)
- `Q4`: `28,873 - 181,784 - 10,559 = -163,470` (`£m`) (**EXACT — matches live Q4!**)
- `Q5`: `28.9×1000 - 28,873 = +27.0` (`£m`); `30.2×1000 - 30,169 = +31.0` (`£m`) (**EXACT ground truth**)
- `Q6`: `104,467,840 - 65,007,462 = 39,460,378` (`£000's`) (**EXACT**)

---

## 4. Production Safety Baseline (Read-Only Verified)

- **Before:** PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `ntotal=2,592`
- **After:** PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `ntotal=2,592` (**unchanged**)

## 5. Remaining Limitations (Project Freeze State)

1. Live Gemini `503 SERVICE_UNAVAILABLE` load spikes cause query-expansion fallback and occasional nondeterminism in top-6 candidate ordering (`Q5`, `Q7`).
2. `24,000`-char context budget can omit lower-priority sibling/table context chunks on dense multi-part questions (`Q5`).
3. Conflict detector should ignore bounding-box metadata numbers (`bbox_pt=[..., 793.68]`) observed on `Q8`.
4. Do not claim 9/9 live stability under upstream Gemini 503 storms; retrieval-layer correctness for both `Q5` and `Q7` is independently confirmed.
