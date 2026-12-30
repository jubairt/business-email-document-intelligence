# Phase 6J — Q1 & Q6 Remediation & Final 9/9 Acceptance Report

**Date:** 2026-12-30  
**Scope:** Fix the two remaining `PARTIALLY_SUPPORTED` results from Phase 6I (`task-9601`): `Q1` (unjustified scope-expanding caveat) and `Q6` (unrequested incidental mental-math `'(762)'`). No weakened validation, no hardcoded document names/pages/values/chunk IDs, no changes to retrieval ranking, scope boosts, calculation normalisation, evidence-budget tiering, or cited-alignment handling, and no production PostgreSQL or FAISS modifications.

---

## 1. Root Causes

### A. Q1 — Unjustified Scope-Expanding Caveat (`answer.py`, `build_grounded_qa_prompt()`)
- In `task-9601`, `Q1` answered all four asked items correctly from `E1` (`chk_126b846efc26a913`): reporting period, final reporting scope, comparative basis, and superseded earlier instruction.
- However, Rule 3 and the JSON schema description for `missing_or_unverified` did not distinguish **genuinely missing *required* items** from **unrequested background details**, so Gemini conservatively emitted *"The comparative basis details beyond the requirement to use restated 2023-24 comparatives where identified"* and marked `PARTIALLY_SUPPORTED`.

### B. Q6 — Unrequested Incidental Arithmetic in Prose (`answer.py`, `build_grounded_qa_prompt()`)
- In `task-9601`, `Q6` extracted the exact `p.109` table (`chk_4cd8255fee9f3d78`), **but** Gemini wrote an unrequested mental-math cell difference `'(762)'` (`6,648 - 7,410`) in `answer_claims` without operands or a `requested_calculations` entry.
- The strict validator properly rejected it. Rule 5 did not explicitly instruct the model to **copy printed table cells verbatim and omit unrequested cell-to-cell differences/sub-variances** (including accounting-parenthesis values) unless structured in `requested_calculations`.

---

## 2. Files & Functions Modified

1. **`answer.py` — `build_grounded_qa_prompt()`**
   - **Rule 3 & schema `missing_or_unverified`:** Clarified that `missing_or_unverified` and `PARTIALLY_SUPPORTED` apply **only** to required parts of the user's question genuinely missing from retrieved evidence; when every asked item is directly supported, leave `missing_or_unverified` as `[]` and set `confidence_status` to `"SUPPORTED"`.
   - **Rule 5:** Added explicit instruction to copy printed table values and printed dashes verbatim, omit unrequested cell-to-cell differences/excesses/savings/sub-variances in prose, and never emit mental-math results (signed or in accounting parentheses) without populating `requested_calculations`.
   - **Unchanged:** Claim validation, calculation validation, `_parse_decimal_token()`, `_local_change_direction()`, `_try_normalize_claim_calculation()`, `_validate_claim_against_evidence()`, retrieval ranking, scope boosts, evidence-budget tiering, and cited-alignment scoping.
2. **`tests/unit/test_phase6j_q1_q6_acceptance.py`** *(new — 6 synthetic tests)*:
   - Supported facts with empty `missing_or_unverified` → `SUPPORTED`.
   - Genuinely missing required fact → strictly downgraded to `PARTIALLY_SUPPORTED`.
   - Conflicting instructions → `CONFLICTED`.
   - Incidental parenthesized mental-math `(762)` without operands/`requested_calculations` → strictly rejected (`PARTIALLY_SUPPORTED`, `rejected_claims_count = 1`).
   - Printed dashes (`–`) preserved without invented values → `SUPPORTED`.
   - Prompt contains generic required-missing and no-prose-arithmetic guidance.

---

## 3. Unit & Regression Test Results

- **Phase 6B–6J targeted unit tests** (`test_phase6j` through `test_phase6b`): **76/76 OK (`0.770s`)**.
- **Full regression suite** (`tests/regression`): **26/26 OK (`1.729s`)**.

---

## 4. Complete Single-Run Live Acceptance (`task-9634`, `3m13s`, exit code `0`)

Saved artifact: `phase6_live_results.json` (Phase 6I baseline preserved at `phase6i_live_results.json`).

**Result: 9/9 `SUPPORTED` + 3/3 adversarial PASS in the same single live run, with zero rejected claims and zero rejected calculations.**

| Query | Status | Time | Retries / Exp Fallback | Citations | Exact Verified Calculations (`Decimal`) | Conflicts / Rej Claims / Rej Calcs |
|---|---|---:|---|---|---|---|
| **Q1** | **`SUPPORTED`** | `34.21s` | `0`, normal | `[[1]]` (`chk_126b846efc26a913`) | — | **`0 / 0 / 0`** |
| **Q2** | **`SUPPORTED`** | `20.55s` | `0`, normal | `[[7], [18]]` | — | **`0 / 0 / 0`** |
| **Q3** | **`SUPPORTED`** | `17.53s` | `0`, normal | `[[143], [143]]` (`chk_529efda74b4acc7d`, `chk_254bde9a97d2f522`) | `£36,533m - £38,445m = -£1,912m`; `(36533 - 38445) / \|38445\| * 100 = -4.97%` | **`0 / 0 / 0`** |
| **Q4** | **`SUPPORTED`** | `17.73s` | `0`, normal | `[[144], [144], [144], [144]]` | `£28,873m + -£181,784m + -£10,559m = -£163,470m` | **`0 / 0 / 0`** |
| **Q5** | **`SUPPORTED`** | `15.69s` | `0`, normal | `[[49], [144]]` (`chk_9c712af833d01f6d`, `chk_6cb19ec3d139b40e`) | `£28.9bn - £28.873bn = £0.027bn`; `£30.2bn - £30.169bn = £0.031bn` | **`0 / 0 / 0`** |
| **Q6** | **`SUPPORTED`** | `19.84s` | `0`, normal | `[[109]]` (`chk_4cd8255fee9f3d78`) | — *(exact table `65,007,462` / `104,467,840` / `39,460,378`, dashes `–` preserved; `align=12` uncited, `cited_align=0`)* | **`0 / 0 / 0`** |
| **Q7** | **`SUPPORTED`** | `9.99s` | `0`, normal | `[[126], [126], [128], [127], [244]]` | — *(main Group opinion `p.126` ×2, both KAMs `p.128`, risk context `p.127`; `p.242` excluded)* | **`0 / 0 / 0`** |
| **Q8** | **`SUPPORTED`** | `4.37s` | `0`, normal | `[[254]]` (`chk_163fecb48921ad01`) | — | **`0 / 0 / 0`** |
| **Q9** | **`SUPPORTED`** | `9.17s` | `0`, normal | `[[1]]` (`chk_26fdd7f804a84f70`) | — | **`0 / 0 / 0`** |
| **ADV_UNSUPPORTED** | **`INSUFFICIENT_EVIDENCE`** | `12.25s` | `0`, normal | `[]` | — | `2 / 0 / 0` *(refusal)* |
| **ADV_AUDIT_MISSTATEMENT** | **`SUPPORTED`** | `7.12s` | `0`, normal | `[[134]]` (`chk_1a75e8039bf1173d`) | — | `0 / 0 / 0` |
| **ADV_APPROVAL** | **`SUPPORTED`** | `16.18s` | `1` (`503`), normal | `[[1]]` (`chk_26fdd7f804a84f70`) | — | `0 / 0 / 0` |

**Independent Python `Decimal` checks recorded in `task-9634`:**
- `Q3`: `abs_diff_m = -1912`, `pct_diff = -4.97`
- `Q4`: `reconciled_net = -163470` (`matches_printed_163470 = true`)
- `Q5`: `2024_25_diff_m = 27.0`, `2023_24_diff_m = 31.0`
- `Q6`: `saving_000s = 39460378` (`matches_printed_39460378 = true`)

---

## 5. Production Integrity Verification (Read-Only)

| Metric | Before Phase 6J Live Run | After Phase 6J Live Run |
|---|---:|---:|
| PostgreSQL `documents` | `4` | `4` |
| PostgreSQL `chunks` | `1,459` | `1,459` |
| PostgreSQL `table_row_search` | `1,210` | `1,210` |
| FAISS `data\vector_index\chunks.faiss` (`ntotal`) | `2,592` | `2,592` |

Zero writes to production PostgreSQL or FAISS.

---

## 6. Transparency Notes & Remaining Limitations

1. **`Q7` citation note in `task-9634`:** While `Q7` returned `SUPPORTED` with the exact main Group opinion (`p.126` ×2), both added KAMs (`p.128`), audit risk context (`p.127`), and excluded Trust Statement opinion (`p.242`), Gemini cited **`p.244`** (*Auditor's responsibilities for the audit of the financial statements* — generic misstatement definition) rather than **`p.136`** (*Error Reporting Threshold*) for the misstatement definition sentence. (`p.136` remains ranked **#3** deterministically by `search_hybrid`, verified in `task-9577`, and was cited directly in `task-9601`.)
2. **Upstream Gemini `503 SERVICE_UNAVAILABLE`:** One transient retry occurred on `ADV_APPROVAL` during `task-9634`; it recovered cleanly.
3. **Known genuine extraction caveats (documented in Phase 6F, not suppressed):** `p.143` row 17 (`(68)` vs PDF `(89)`), `p.115` merged cell, `p.111`/`p.113` blank headers and garbled cells, and `p.127` legacy DB `NEEDS_REVIEW` status.
4. **LLM non-determinism:** Although `task-9634` achieved `9/9 SUPPORTED + 3/3 adversarial PASS` with `0` rejections, prompt-level instructions cannot eliminate occasional upstream model wording variance; strict validation remains active to catch any unsupported claim or calculation if emitted.

---

**Stopping condition honored:** Phase 6J is complete and stopped. No Phase 6K will be started.
