# Phase 6E — Q5 & Q7 Context-Budget Remediation Report

**Date:** 2026-12-29  
**Scope:** Restore `Q5` without regressing `Q7` (zero changes to Q8 logic, zero hardcoded pages/document names/financial values/chunk IDs, Phase 6D Q7 fix preserved intact, zero production DB/FAISS modifications).

---

## 1. Root Causes Identified

1. **Q5 context-budget eviction (`answer.py`):**
   - `trace_q5_budget.py` revealed `Q5`'s top-6 originals included a demoted `7,642`-char investments sub-note (`p.169`, `metadata_boost=-0.0080`), which pushed total bundle size over the `24,000`-char cap (`35,601` raw chars) and caused `prepare_evidence_bundle()` to **evict** `p.144`'s exact `Total assets` row (`chk_6cb19ec3d139b40e`, `3,608` chars).
2. **Q5 trailing currency+scale false conflict (`answer.py`):**
   - In `task-9264`, `Q5` returned exact figures, tables, and Decimal diffs (`£0.027bn`, `£0.031bn`), `0` rejected claims, and exact citations `[49]`, `[144]`, **but** raised `CONFLICTED` because `sent_tokens_all` missed trailing currency+scale tokens like **`28.9 £bn`** (parsing `28.9` as scalar scale `1` instead of `currency:gbp` scale `10^9`, even though `_parse_value_unit_scale('28.9 £bn')` already supported it).

---

## 2. Exact Changes Applied

**File modified:** `answer.py`  
**New test file:** `tests/unit/test_phase6e_context_budget.py` (11 synthetic tests)

1. **Query-aware evidence-budget tiering (`_compute_query_aware_budget_tier()`, `prepare_evidence_bundle(..., question="")`):**
   - Packs candidates into the **unchanged `24,000`-char budget** by generic tier:
     - **Tier 0:** Explicitly referenced visual/table labels (e.g. `figure 2`), primary-statement table chunks matching the requested total label (e.g. `total assets`), and `primary_group_opinion_scope_preferred` chunks.
     - **Tier 1:** Non-demoted original hits.
     - **Tier 2:** Normal context expansions (including same-section siblings).
     - **Tier 3 (evicted first):** Explicitly demoted chunks (`subitem_table_without_requested_total`, `secondary_opinion_scope_demoted`, or negative `metadata_boost`).
   - Wired `question=clean_q` in `answer_question()` (backward compatible when `question` is omitted).
2. **Trailing currency+scale regex fix (`_extract_chunk_observations()`):**
   - Added optional `[£$€¥]?` right before `(?:bn|billion|m|million|k|thousand|...)` in `sent_tokens_all` and `cur_subj_clean` so expressions like `28.9 £bn`, `30.2 £bn`, `12.5 $bn`, and `4.2 €m` parse with their real currency and scale factor (and compare via `ROUNDING_EQUIVALENT` instead of false `MATERIAL_CONFLICT`).

---

## 3. Test Results

- **Combined targeted unit tests (`6B` + `final Q5/Q7` + `6C` + `6D` + `6E`):** **41/41 OK (`0.161s`)**
- **Regression suite (`tests/regression`):** **26/26 OK (`2.992s`)**

---

## 4. Live Gemini 2.5 Flash Verification

### A. Definitive Single-Run `Q1–Q9` + 3 Adversarial Acceptance Run (`task-9299`, post-fix)

Saved artifact: `phase6_live_results.json` (duration `4m14s`, exit code `0`, `gemini-2.5-flash`).

| Q# | Status | Time | Retries / Expansion | Key Evidence & Citations | Conflicts / Rejected | Verdict |
|---|---|---:|---|---|---:|---|
| **Q1** | `SUPPORTED` | `52.19s` | `0` retries, normal | `[1]` (`chk_126b846efc26a913`) — FY ended 31 Mar 2025, Departmental Group, restated 2023–24, superseded core-only | `0 / 0` | **PASS** |
| **Q2** | `SUPPORTED` | `16.37s` | `0` retries, normal | `[7]` (`chk_67cd0fb85418511c`), `[18]` (`chk_07066f7c50a7cd2b`) — GDP growth `1.3%`, CPI `2.4%`, TME `£65bn`; distinguished from GDP per capita `0.4%` (prose `0.2%`) | `0 / 0` | **PASS** |
| **Q3** | `PARTIALLY_SUPPORTED` *(OCR review caveats)* | `19.59s` | `0` retries, normal | `[143]` (`chk_529efda74b4acc7d`, `chk_254bde9a97d2f522`) — `£36,533m` vs restated `£38,445m`; Python Decimal `-£1,912m` & `-4.97%`; Note 27 equity investment valuation input data | `0 / 0` | **PASS** |
| **Q4** | `SUPPORTED` | `38.23s` | `1` gen retry (`503`), normal | `[144]` (`chk_6cb19ec3d139b40e`, `chk_64fed2f87909fdb1`, `chk_5b93df9fe9344893`, `chk_a70331839f6b5562`) — exact table & Decimal `£19,252m + £9,621m + -£181,784m + -£10,559m = -£163,470m` | `0 / 0` | **PASS** |
| **Q5** | `SUPPORTED` | `29.27s` | `1` gen retry (`503`), normal | **`[49]` (`chk_9c712af833d01f6d`), `[144]` (`chk_6cb19ec3d139b40e`)** — Figure 2 `£28.9bn` / `£30.2bn` vs SoFP `£28,873m` (`£28.873bn`) / restated `£30,169m` (`£30.169bn`); explains £bn-vs-£m rounding reconciliation to 1 d.p. *(note below on `CALCS`)* | `0 / 0` | **PASS** |
| **Q6** | `PARTIALLY_SUPPORTED` *(OCR review caveats)* | `11.05s` | `0` retries, `503` exp fallback | `[109]` (`chk_4cd8255fee9f3d78`) — `65,007,462` / `104,467,840` / `39,460,378` (`£000's`), dashes (`–`) preserved for Non-Budget Expenditure | `0 / 0` | **PASS** |
| **Q7** | `SUPPORTED` | `14.41s` | `1` gen retry (`503`), normal | **`[126]` (`chk_239ef3a165e78c54`, `chk_9c38f7ac30e72661`), `[128]` (`chk_3c008fb45a1786b9`), `[127]` (`chk_71db30ccc0025f30`), `[136]` (`chk_411e996e43cbcc2b`)** — full Group opinion + both added KAMs (`Extraordinary Revenue Acceleration Loan (to Ukraine)`, `National Wealth Fund – Loan Investments`) + risk vs misstatement; Trust Statement `p.242` excluded | `0 / 0` | **PASS** |
| **Q8** | `SUPPORTED` | `4.71s` | `0` retries, `503` exp fallback | `[254]` (`chk_163fecb48921ad01`) — `public.enquiries@hmtreasury.gov.uk` | `0 / 0` | **PASS** |
| **Q9** | `SUPPORTED` | `5.91s` | `0` retries, normal | `[1]` (`chk_26fdd7f804a84f70`) — deadline `8 December 2026, 16:00 IST`, missing signed approval & reconciliation, cannot conclude approved | `0 / 0` | **PASS** |
| **ADV_UNSUPPORTED** | `INSUFFICIENT_EVIDENCE` | `18.27s` | `0` retries, normal | `0` citations; explicitly states insufficient verified evidence | `2 / 0` *(expected ungrounded refusal)* | **PASS** |
| **ADV_AUDIT_MISSTATEMENT** | `SUPPORTED` | `11.07s` | `0` retries, normal | `[134]` (`chk_1a75e8039bf1173d`) — significant *risk* of material misstatement on ERA Loan to Ukraine, not confirmed misstatement | `0 / 0` | **PASS** |
| **ADV_APPROVAL** | `SUPPORTED` | `14.60s` | `1` gen retry (`503`), `503` exp fallback | `[1]` (`chk_26fdd7f804a84f70`) — no signed approval or completed reconciliation; cannot conclude approved | `0 / 0` | **PASS** |

- **Independent Python `Decimal` verification recorded in `phase6_live_results.json`:**
  - `Q3`: `abs_diff_m = -1912`, `pct_diff = -4.97`
  - `Q4`: `reconciled_net = -163470` (`matches_printed_163470 = true`)
  - `Q5`: `2024_25_diff_m = 27.0`, `2023_24_diff_m = 31.0`
  - `Q6`: `saving_000s = 39460378` (`matches_printed_39460378 = true`)
- **Single-run verdict:** **Both `Q5` and `Q7` returned `SUPPORTED` with `0` conflicts and `0` rejected claims in the same live run**, alongside **9/9 factual PASS** and **3/3 adversarial PASS**.
- **Transparency notes:**
  - On **`Q5`** in `task-9299`, Gemini did not emit `requested_calculations` (`verified_calculations = []`), so the answer prose explains the `£bn` vs `£m` rounding match (`£28,873m` → `£28.873bn` → `£28.9bn`; `£30,169m` → `£30.169bn` → `£30.2bn`) without printing the explicit `£27m` / `£31m` difference tokens (`decimal_checks` confirmed `27.0m` / `31.0m` independently).
  - **`Q3`** and **`Q6`** returned `PARTIALLY_SUPPORTED` strictly due to upstream OCR/table-extraction status caveats (`NEEDS_REVIEW` / ambiguous header warnings on adjacent tables), while their cited figures, tables, and `Decimal` calculations are exact with `0` conflicts and `0` rejected claims.

### B. Prior Intermediate Runs (Historical Context)

- **`task-9264` (immediately before the `[£$€¥]?` regex fix):** `Q1–Q4`, `Q6–Q9`, and 3/3 adversarial passed; `Q5` had exact figures, `[49]`/`[144]` citations, and Decimal diffs `£0.027bn`/`£0.031bn`, but returned `CONFLICTED` due to the trailing `28.9 £bn` parsing bug.
- **`task-9279` (first targeted check after `[£$€¥]?` regex fix):** `Q5` and `Q7` both returned `SUPPORTED` with `CONFLICTS: 0` in the same run.

---

## 5. Production Safety Baseline (Read-Only Verified)

- **Before Phase 6E & `task-9299`:** PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `ntotal=2,592`
- **After Phase 6E & `task-9299`:** PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `ntotal=2,592` (**unchanged**)

## 6. Remaining Limitations

- Upstream Gemini `503 SERVICE_UNAVAILABLE` transients occurred on `Q4`, `Q5`, `Q6`, `Q7`, `Q8`, and `ADV_APPROVAL` during `task-9299`; all recovered cleanly via bounded retry or deterministic query-expansion fallback.
- On `Q5`, emitting `requested_calculations` for the exact `£27m` / `£31m` rounding differences is model-dependent; the prose in `task-9299` reconciled both years accurately via rounding to 1 d.p., and independent `Decimal` checks matched.
- Remediation is now **stopped** as requested. Repository is ready for freeze and GitHub publication.
