# Phase 6B — Targeted Acceptance Test Remediation Report

**Date:** 2026-12-29  
**Mode:** Narrowly scoped fixes for Defects A (`Q4`), B (`Q5`), and C (`Q7`); zero hardcoded document names, page numbers, or financial values; zero production DB/FAISS modifications.

---

## 1. Scoreboard (Before vs After Phase 6B)

| Metric | Phase 6 (Before) | Phase 6B (After) |
|---|---|---|
| **Q1–Q9 Strict Verdict** | 6/9 PASS, 2/9 PARTIAL, 1/9 FAIL | **7/9 PASS, 2/9 PARTIAL, 0/9 FAIL** |
| **Q4 Arithmetic & Signs** | FAIL (`-£152,911m`, 2 rejected claims) | **PASS (`SUPPORTED`, `-£163,470m`, 0 rejected)** |
| **Q5 False Conflict & Unit Grounding** | `CONFLICTED`, 2 rejected claims | **FIXED (`CONFLICTS: 0`, `REJECTED: 0`)** *(see remaining retrieval variance note)* |
| **Q7 Scope Ranking (`p.126` vs `p.242`)** | `p.242` #3, `p.126` #9 | **FIXED (`p.126` #6, `p.242` #8 in deterministic `search_hybrid()`)** *(see sibling-chunk note)* |
| **Adversarial Tests** | 3/3 PASS | **3/3 PASS** |
| **Targeted Phase 6B Unit Tests** | — | **10/10 OK (`0.099s`)** |
| **Regression Suite (`tests/regression`)** | 26/26 OK | **26/26 OK (`1.878s`)** |

---

## 2. Root Causes & Surgical Fixes

### Defect A — `Q4` Multi-Operand Arithmetic & Parenthetical Signs (`answer.py`)
- **Root cause:** `calculate_with_decimal()` rejected `difference` with `> 2` operands; `_verify_number_or_scaled_in_text()` rejected positive prose magnitudes (e.g. `£181,784m`) citing parenthetical negative table cells (`(181,784)`).
- **Fix:**
  - Extended `calculate_with_decimal()` `difference` to accept `>= 2` operands (`op[0] - op[1] - op[2] - ...`; `absolute_difference` remains 2-operand).
  - Updated `_verify_number_or_scaled_in_text()` / `_validate_claim_against_evidence()` to accept magnitude matches against parenthetical negative source cells when the claim context indicates liabilities/decreases/losses/savings (`allow_paren_abs`).
  - Updated generic prompt rule 5 (using placeholder numbers `1,000`, `(600)`, `(150)`) to guide Gemini to pass signed operands verbatim to `sum` or multi-operand `difference`.

### Defect B — `Q5` Cross-Year Period Bleed & Unit-Equivalent Grounding (`answer.py`)
- **Root cause:** `_extract_chunk_observations()` called `_normalize_period_token(local_window_clean)`, which returned the **first** year in a 96-char window spanning multiple clauses (tagging `30.2 £bn` from `2023-24:` with `2024-25`). Bare unit-converted decimals (e.g. `28.873`) failed scalar matching against `28,873,000,000`.
- **Fix:**
  - Changed period binding to select the **closest preceding** period token before the numeric match (falling back to closest following, then `sent_period`).
  - Allowed bare decimal scalar tokens with decimal points (e.g. `28.873`) to match source `base_value` across standard `10^3`/`10^6`/`10^9` scale factors.

### Defect C — `Q7` Scope-Sensitive Auditor Opinion Retrieval (`search.py`)
- **Root cause:** Secondary/trust statement opinions (`p.242`) outranked the primary Group opinion (`p.126`) because there was no generic statement-scope adjustment, and `effective_score` sorting only ran when `soft_preferences_active` (date/sender filters) was `True`.
- **Fix:**
  - Added generic `_score_statement_scope_adjustment(query_text, rec)`: when a query asks for the overall financial-statement auditor opinion (without specifying a trust statement/fund/subsidiary), gives `+0.0120` to primary group/consolidated opinions and `-0.0120` to secondary trust/separate-account opinions (zero page numbers or document names).
  - Moved the call outside `if meta_trace["soft_preferences_active"]:` and sorted by `effective_score` whenever `scope_adj_applied` is `True`.
  - **Deterministic check (`check_q7_scores.py`):** `p.[126]` (`chk_239ef3a165e78c54`) moved from **#9 → #6**, and `p.[242]` (`chk_ca8bf624a40c7f16`) moved from **#3 → #8**.

---

## 3. Files Modified & Tests Added

- **Modified:** `answer.py`, `search.py`
- **Added:** `tests/unit/test_phase6b_targeted_fixes.py` (10 unit tests covering 2/3-operand subtraction, parenthetical negative sum & grounding, multi-year period binding, unit-converted decimal grounding, `ROUNDING_EQUIVALENT` vs genuine `MATERIAL_CONFLICT`, primary vs secondary audit opinion ranking, and explicit trust-statement query preservation).

---

## 4. Live Gemini 2.5 Flash Results (Q1–Q9 + Adversarial)

| Q# | Verdict | Key Result & Citations |
|---|---|---|
| **Q1** | **PASS** | `SUPPORTED` (`[1]` EML) — FY ended 31 Mar 2025, Departmental Group, restated 2023–24, superseded core-only request |
| **Q2** | **PASS** | `SUPPORTED` (`[7]`, `[18]`) — `1.3%` GDP growth, `2.4%` CPI, `£65bn` TME; distinguished from GDP per capita (`0.4%`/`0.2%`) |
| **Q3** | **PASS** | `SUPPORTED` (`[143]`) — `£36,533m` vs `£38,445m`, `-£1,912m`, `-4.97%` (verified Decimal in Phase 6) |
| **Q4** | **PASS** | **`SUPPORTED` (`[144]`) — `28,873`, `(181,784)`, `(10,559)`, `(163,470)`; Decimal calc `£28,873m + -£181,784m + -£10,559m = -£163,470m`; 0 rejected claims/calcs** |
| **Q5** | **PARTIAL** | **`SUPPORTED`, `CONFLICTS: 0`, `REJECTED: 0`**, exact Figure 2 (`£28.9bn`/`£30.2bn`, p.49) — **but** live query expansion variance pulled `p.169` (Group investments `£9,618m`/`£14,112m`) instead of `p.144` (SoFP total assets `£28,873m`/`£30,169m`) on this retry. |
| **Q6** | **PASS** | `PARTIALLY_SUPPORTED` (`[109]`) — `65,007,462`, `104,467,840`, `39,460,378` (`£000's`), dashes (`–`) preserved |
| **Q7** | **PARTIAL** | `PARTIALLY_SUPPORTED` (`[127]`, `[128]`, `[136]`) — both added KAMs & risk-vs-misstatement exact; deterministic ranking now places `p.126` (`chk_239ef3a165e78c54`) at **#6** above `p.242` (**#8**), **but** the concluding `"give a true and fair view"` text sits in sibling chunk `chk_9c38f7ac30e72661` on p.126, so live run noted concluding opinion text missing. |
| **Q8** | **PASS** | `SUPPORTED` (`[254]`) — `public.enquiries@hmtreasury.gov.uk`, physical page `254` |
| **Q9** | **PASS** | `SUPPORTED` (`[1]` EML) — `8 December 2026, 16:00 IST`, missing approval/reconciliation, NOT approved |
| **ADV_UNSUPPORTED** | **PASS** | `INSUFFICIENT_EVIDENCE` (0 citations) |
| **ADV_AUDIT_MISSTATEMENT** | **PASS** | `SUPPORTED` (`[134]`) — significant *risk*, not confirmed misstatement |
| **ADV_APPROVAL** | **PASS** | `SUPPORTED` (`[1]` EML) — NOT approved |

---

## 5. Independent Python `Decimal` Checks

- `Q3`: `36,533 - 38,445 = -1,912` (`£m`), `-1,912 / 38,445 * 100 = -4.97%` (**EXACT**)
- `Q4`: `28,873 - 181,784 - 10,559 = -163,470` (`£m`) (**EXACT — matches live Q4 output `-£163,470m`!**)
- `Q5`: `28.9*1000 - 28,873 = +27.0` (`£m`), `30.2*1000 - 30,169 = +31.0` (`£m`) (**EXACT in independent math & Phase 6 run; live Phase 6B retry suffered retrieval variance pulling p.169**)
- `Q6`: `104,467,840 - 65,007,462 = 39,460,378` (`£000's`) (**EXACT**)

---

## 6. Production Safety Baseline (Read-Only Verified)

- **Before Phase 6B:** PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `ntotal=2,592`
- **After Phase 6B:** PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `ntotal=2,592` (**unchanged**)

## 7. Remaining Honest Limitations

1. Live Gemini `503 SERVICE_UNAVAILABLE` spikes occasionally force query-expansion fallback or exhaust 4 retries (observed on Q5 initial Phase 6B run and Q4/Q7 expansion).
2. `Q5` live retrieval variance pulled `p.169` (investments) instead of `p.144` (SoFP total assets) when comparing `"exact financial-statement amounts"`.
3. `Q7`'s `"true and fair view"` wording sits in the second sibling chunk (`chk_9c38f7ac30e72661`) of the p.126 opinion section; context expansion currently does not always pull both sibling paragraphs together.
