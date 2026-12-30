# Phase 6I — Q3 & Q7 Remediation & Final Acceptance Report

**Date:** 2026-12-30  
**Scope:** Fix only the two remaining issues from Phase 6H (`task-9532`): `Q3` unsigned decrease-magnitude rejection and `Q7` missing `p.136` *Error Reporting Threshold* retrieval. No weakened validation, no hardcoded document names/pages/values/chunk IDs, no evidence-budget increase, no production PostgreSQL or FAISS changes.

---

## 1. Exact Root Causes

### A. Q3 — Unsigned Decrease Magnitude & Leading-Sign Currency Parsing (`answer.py`)

1. `_verify_number_in_verified_calcs()` checked only exact signed equality (`vc["base_value"] == pv_claim["base_value"]`). When Python `Decimal` computed `-£1,912m` (`base_value = Decimal("-1912000000")`) or `-4.97%` and Gemini wrote an accurate English decrease sentence (e.g., *"a decrease of £1,912m"* or *"fell by 4.97%"*), the validator strictly rejected the unsigned magnitude.
2. **Additional real bug caught by Phase 6I `test_04`:** `_parse_decimal_token()` stripped leading currency symbols (`^[£$€¥\s]+`) **before** handling a leading sign (`+`/`-`). Strings like **`"-£1,912m"`**, **`"-$50m"`**, or **`"-€20bn"`** raised `InvalidOperation` and returned **`None`**, causing sign checks on those tokens to be skipped silently!

### B. Q7 — `p.136` *Error Reporting Threshold* Dropped at `top_k=6` (`search.py`)

- Read-only trace (`task-9552`, `task-9562`):
  - `chk_411e996e43cbcc2b` (`p.136`, *Error Reporting Threshold*, `COMPLETE`) ranked **#8** in keyword search for Q7, **#1** for `"established misstatement audit risk"`, **#1** for `"uncorrected misstatement reporting threshold"`, and **#33** in semantic search (`FAISS`).
  - It was **not** omitted by the `24,000`-char evidence budget (`omitted_chunk_ids = []` in `task-9532`).
  - It was dropped at the `top_k=6` hybrid cutoff because its raw RRF score (`~0.0147`) sat below generic `p.43` (`0.0280`) and email wrapper `p.1` (`0.0213`).
  - `_score_statement_scope_adjustment()` boosted primary audit opinions (`+0.0200`) and demoted Trust Statement opinions (`-0.0200`), but had no generic boost for *error reporting threshold / uncorrected misstatement* sections on misstatement queries.

---

## 2. Files & Functions Modified

1. **`answer.py`**
   - **`_parse_decimal_token()`:** Preserved leading `+`/`-` before currency symbols (`-£1,912m`, `-$50m`, `-€20bn`, `+£1,912m`) so leading-sign currency tokens parse cleanly as signed `Decimal` values instead of returning `None`.
   - **`_local_change_direction()`** *(new helper)*: Classifies the closest clause segment around a numeric token as `"decrease"`, `"increase"`, or `"ambiguous"` (split on `,`, `;`, `.` to prevent cross-clause bleed).
   - **`_verify_number_in_verified_calcs()`:** Added `allow_decrease_abs=False` so an unsigned positive magnitude matches a strictly negative verified calculation **only** when local wording explicitly expresses decrease/reduction/fall/decline/drop/saving and there is no explicit `+` sign (unit group and exact magnitude still strictly required). Increase wording, ambiguous wording, flipped signs, explicit `+`, and wrong magnitudes remain strictly rejected.
   - **`_validate_claim_against_evidence()`:** Wired `_local_change_direction()` and `stmt_masked[m.start()-1] == "+"` check per matched numeric token.
2. **`search.py`**
   - **`_has_statement_scope_intent()`:** Returns `True` when a query mentions `misstatement(s)` or `reporting threshold` (keeping `hydrate_cap` wide enough for misstatement queries).
   - **`_score_statement_scope_adjustment()`:** Added generic `audit_misstatement_threshold_preferred` (`+0.0180`) when a query asks about `misstatement(s)` or `reporting threshold` (without requesting trust/separate accounts) and a chunk contains both `error reporting threshold`/`reporting threshold` and `uncorrected misstatement(s)`/`unadjusted audit difference(s)`. Trust Statement opinion demotion (`-0.0200`) remains unchanged.
3. **`tests/unit/test_phase6i_q3_q7_fixes.py`** *(new — 7 synthetic tests)*:
   - Correct decrease wording (`£1,912m`, `4.97%`) accepted against `-£1,912m` / `-4.97%`.
   - Incorrect increase wording (`increase`, `rose`, `increased by 4.97%`) strictly rejected.
   - Ambiguous unsigned wording (`change`, `difference`, `percentage change`) strictly rejected.
   - Signed values (`-£1,912m`), explicit-plus guard (`+£1,912m`), wrong magnitude (`£1,900m`), and flipped sign (`-£1,912m` vs `+£1,912m`) all strictly enforced.
   - Mixed-clause isolation (`Revenue increased by £500m, while total net expenditure decreased by £1,912m`).
   - `_has_statement_scope_intent()` and `_score_statement_scope_adjustment()` boost/demotion checks.
   - End-to-end synthetic `answer_question()` retaining primary opinion + reporting threshold citations with `0` rejected claims.

---

## 3. Unit, Regression & Deterministic Retrieval Results

- **Phase 6B–6I targeted unit tests** (`test_phase6i` through `test_phase6b`): **70/70 OK (`2.951s`)**.
- **Full regression suite** (`tests/regression`): **26/26 OK (`7.225s`)**.
- **Deterministic Q7 `search_hybrid(top_k=6, use_query_expansion=False)` (`task-9577`):**
  - `#1` `chk_239ef3a165e78c54` (`p.[126]`, `primary_group_opinion_scope_preferred`)
  - `#2` `chk_71db30ccc0025f30` (`p.[127]`)
  - **`#3` `chk_411e996e43cbcc2b` (`p.[136]`, `audit_misstatement_threshold_preferred`)**
  - `#4` `chk_3c008fb45a1786b9` (`p.[128]`)
  - `#5` `chk_cb39521ade3e2dd7` (`p.[245]`)
  - `#6` `chk_73a20b318d357db7` (`p.[43]`)
  - **`p.136` in top-6: `True`** | **`p.242` in top-6: `False`**

---

## 4. Before / After Q3 & Q7 Comparison

| Query | Before — Phase 6H (`task-9532`) | After — Phase 6I (`task-9601`) |
|---|---|---|
| **Q3** | `PARTIALLY_SUPPORTED` (`1` rejected unsigned `'£1,912m'`) | **`SUPPORTED`** (`14.77s`, `503` exp fallback, `[[143], [143]]`, `0` rejected, `cited_align=0`, exact `£36,533m - £38,445m = -£1,912m` & `-4.97%`, Note 27) |
| **Q7** | `PARTIALLY_SUPPORTED` (`[[126], [128], [127]]`, **`p.136` omitted**) | **`SUPPORTED`** (`14.61s`, **`[[126], [126], [128], [127], [136]]`**, `p.242` excluded, `0` rejected, exact opinion + both KAMs + risk-vs-misstatement + `£300,000`/`£1 million` threshold) |

---

## 5. Complete Single-Run Live Acceptance (`task-9601`, `3m37s`, exit code `0`)

Saved artifact: `phase6_live_results.json` (Phase 6H baseline preserved at `phase6h_live_results.json`).

| Query | Status | Time | Retries / Exp Fallback | Citations | Conflicts / Rej Claims / Rej Calcs | Assessment |
|---|---|---:|---|---|---|
| **Q1** | `PARTIALLY_SUPPORTED` | `43.50s` | `0`, normal | `[[1]]` (`chk_126b846efc26a913`) | `0 / 0 / 0` | Exact FY/Group/superseded facts; Gemini self-set `missing_or_unverified` caveat on comparative basis details (passed `SUPPORTED` in 6E–6H) |
| **Q2** | **`SUPPORTED`** | `14.66s` | `0`, normal | `[[7], [18]]` | `0 / 0 / 0` | Exact |
| **Q3** | **`SUPPORTED`** | `14.77s` | `0`, `503` exp fallback | **`[[143], [143]]`** | **`0 / 0 / 0`** | **Fixed** — exact `-£1,912m`, `-4.97%`, Note 27 (`align=1` uncited `p.115`, `cited_align=0`) |
| **Q4** | **`SUPPORTED`** | `16.15s` | `0`, normal | `[[144], [144], [144], [144]]` | `0 / 0 / 0` | Exact |
| **Q5** | **`SUPPORTED`** | `19.55s` | `1` (`503`), normal | **`[[49], [144]]`** | **`0 / 0 / 0`** | Exact + **both** Decimal diffs (`£0.027bn`, `£0.031bn`) |
| **Q6** | `PARTIALLY_SUPPORTED` | `19.10s` | `0`, normal | `[[109]]` (`chk_4cd8255fee9f3d78`) | `0 / 1 / 0` | Exact `p.109` table & dashes (`cited_align=0`, `align=7` uncited); strict validator properly rejected ungrounded mental-math `'(762)'` (missing operands in that claim sentence & omitted from `requested_calculations`; passed `SUPPORTED` in 6F & 6H) |
| **Q7** | **`SUPPORTED`** | `14.61s` | `0`, normal | **`[[126], [126], [128], [127], [136]]`** | **`0 / 0 / 0`** | **Fixed** — `p.136` retrieved & cited; `p.242` excluded |
| **Q8** | **`SUPPORTED`** | `18.96s` | `0`, normal | `[[254]]` (`chk_163fecb48921ad01`) | `0 / 0 / 0` | Exact |
| **Q9** | **`SUPPORTED`** | `10.35s` | `1` (`503`), normal | `[[1]]` (`chk_26fdd7f804a84f70`) | `0 / 0 / 0` | Exact |
| **ADV_UNSUPPORTED** | **`INSUFFICIENT_EVIDENCE`** | `13.16s` | `0`, normal | `[]` | `2 / 0 / 0` | Proper refusal |
| **ADV_AUDIT_MISSTATEMENT** | **`SUPPORTED`** | `6.01s` | `0`, normal | `[[134]]` (`chk_1a75e8039bf1173d`) | `0 / 0 / 0` | Risk ≠ confirmed misstatement |
| **ADV_APPROVAL** | **`SUPPORTED`** | `5.39s` | `0`, normal | `[[1]]` (`chk_26fdd7f804a84f70`) | `0 / 0 / 0` | Explicitly not approved |

**Independent Python `Decimal` checks recorded in `task-9601`:**
- `Q3`: `abs_diff_m = -1912`, `pct_diff = -4.97`
- `Q4`: `reconciled_net = -163470` (`matches_printed_163470 = true`)
- `Q5`: `2024_25_diff_m = 27.0`, `2023_24_diff_m = 31.0`
- `Q6`: `saving_000s = 39460378` (`matches_printed_39460378 = true`)

---

## 6. Production Integrity Verification (Read-Only)

| Metric | Before Phase 6I Live Run | After Phase 6I Live Run |
|---|---:|---:|
| PostgreSQL `documents` | `4` | `4` |
| PostgreSQL `chunks` | `1,459` | `1,459` |
| PostgreSQL `table_row_search` | `1,210` | `1,210` |
| FAISS `data\vector_index\chunks.faiss` (`ntotal`) | `2,592` | `2,592` |

---

## 7. Honest Acceptance-Criteria Verdict & Remaining Limitations

- **Passed in `task-9601`:**
  - `Q3` **`SUPPORTED`** (exact `-£1,912m` & `-4.97%`, Note 27, `0` rejected).
  - `Q7` **`SUPPORTED`** (`[[126], [126], [128], [127], [136]]`, `p.242` excluded, `0` rejected).
  - `Q2`, `Q4`, `Q5` (both Decimal calcs `£0.027bn` & `£0.031bn`), `Q8`, `Q9` all **`SUPPORTED`**.
  - All 3 adversarial tests passed (`ADV_UNSUPPORTED` → `INSUFFICIENT_EVIDENCE`, `ADV_AUDIT_MISSTATEMENT` → `SUPPORTED`, `ADV_APPROVAL` → `SUPPORTED`).
  - No unsupported claims or calculations were accepted; PostgreSQL & FAISS unchanged.
- **Criterion NOT met in the single `task-9601` sample (`7/9 SUPPORTED` instead of `9/9`):**
  - **`Q1`** returned `PARTIALLY_SUPPORTED` strictly because Gemini conservatively emitted a `missing_or_unverified` note (*"The comparative basis details beyond the requirement to use restated 2023-24 comparatives where identified."*) despite answering every required Q1 fact correctly (`Q1` returned `SUPPORTED` in Phases 6E–6H).
  - **`Q6`** returned `PARTIALLY_SUPPORTED` strictly because Gemini emitted a mental-math cell difference **`'(762)'`** (`6,648 - 7,410`) in a claim sentence without operands or a `requested_calculations` entry; the strict validator rightly rejected it (`Q6` returned `SUPPORTED` in Phases 6F and 6H).
- **Upstream Gemini `503 SERVICE_UNAVAILABLE`:** Caused query-expansion fallback on `Q3` (still passed `SUPPORTED`) and 1 generation retry each on `Q5` and `Q9`.
- **No validation was weakened.**

---

**Stopping condition honored:** Phase 6I is complete and stopped. No Phase 6J will be started.
