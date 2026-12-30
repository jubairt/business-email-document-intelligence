# Phase 6H — Q6 Derived Calculation Consistency Report

**Date:** 2026-12-30  
**Scope:** Bounded remediation of the `Q6` `PARTIALLY_SUPPORTED` derived-claim rejection observed in Phase 6G (`task-9488`). No weakened validation, no hardcoded document names/pages/values/chunk IDs, no evidence-budget increase, no production PostgreSQL or FAISS changes.

---

## 1. Root Cause Trace

In Phase 6G (`task-9488`), `Q6` cited the exact `p.109` table (`chk_4cd8255fee9f3d78`, `Units: £000's`), reported all exact totals (`65,007,462` / `104,467,840` / `39,460,378`), preserved printed dashes (`–`), **but** returned `PARTIALLY_SUPPORTED` because Gemini wrote an incidental derived difference (`'£762 thousand'`, from `7,410 - 6,648` Non-Voted outturn minus estimate) in `answer_claims` without adding it to `requested_calculations`.

Tracing `_try_normalize_claim_calculation()` (`answer.py`, lines 3223–3345) revealed **four domain-general gaps**:

1. **Broken inline unit concatenation:** Line 3303 called `_parse_value_unit_scale(f"{cres['result']} {cres['unit']}", context_unit=cres['unit'])`. For units like `"£000's"`, `"762 £000's"` returned **`None`**, whereas `_parse_value_unit_scale("762", context_unit="£000's")` resolves accurately to `Decimal('762000'), currency:gbp`.
2. **Missing declared table-unit inheritance:** Bare table operands (`7,410`, `6,648`) passed `unit=""` into `calculate_with_decimal()`, producing scalar `762` instead of `762000` (`currency:gbp`), causing a mismatch against `'£762 thousand'`.
3. **Incomplete financial difference vocabulary & pair selection:** `op_name` detection checked only `difference | minus | subtract | less than`, missing standard financial terms (`excess`, `exceeded`, `saving`, `savings`, `shortfall`, `surplus`, `variance`, `gap`, `more than`, `higher than`, `lower than`, `below`, `above`, `net change`, `absolute change`). Multi-operand claims also checked only `(op[0], op[1])`.
4. **Prompt guidance gap:** Rule 5 in `build_grounded_qa_prompt()` did not explicitly call out *incidental* sub-differences (e.g., voted/non-voted excesses, savings, or shortfalls) as belonging in `requested_calculations` rather than prose.

---

## 2. Minimal Domain-General Fixes Applied

1. **`answer.py`**
   - **`build_grounded_qa_prompt()` Rule 5:** Added one concise reminder that *all* derived sub-differences, excesses, savings, or shortfalls must be emitted in `requested_calculations`, never as unverified mental-math prose in `answer_claims`.
   - **`_try_normalize_claim_calculation()`:**
     - Expanded explicit `difference` operator keywords for standard financial reporting phrasing.
     - Inherited each cited chunk's declared `relationships.units` or `Units:` header for bare numeric operands.
     - Checked bounded ordered operand pairs (`<= 6` operands) for `difference` while requiring strict `unit_group` and scale alignment (rejects scalar/unit mismatches and wrong currencies).
     - Parsed `cres["result"]` with `context_unit=cres["unit"]` first (fixing `"762 £000's" → None`), falling back to concatenated form only if needed.
     - Preserved strict rejection whenever operands are missing from the claim, result differs beyond tolerance (`0.01` for exact sum/difference, `0.05` for percentage change), or currency mismatches.
     - Recorded `raw_decimal` on normalized `verified_calc_entries` to match `requested_calculations`.
2. **`tests/unit/test_phase6h_calculation_consistency.py`** *(new — 6 synthetic tests)*:
   - Valid structured `requested_calculations` (`7,410 - 6,648` in `£000's`) → `SUPPORTED`.
   - Incorrect derived result (`£763 thousand`) → rejected (`NOT_SUPPORTED`, `rejected_claims_count = 1`).
   - Prose derived claim without `requested_calculations`:
     - With explicit operands + declared `£000's` unit (`7,410`, `6,648`, `excess of £762 thousand`) → normalized & Decimal-verified (`SUPPORTED`, `normalized_from_claim: True`, `result: "762"`, `unit: "£000's"`).
     - Without operands in prose → **not** invented; strictly rejected (`NOT_SUPPORTED`, `rejected_claims_count = 1`).
     - Wrong currency (`$762 thousand` vs `£000's`) → strictly rejected (`NOT_SUPPORTED`, `rejected_claims_count = 1`).
   - Cross-scale currency normalization (`18,500 - 15,000` in `$000` matching `$3.5m`) → `SUPPORTED`.
   - Source-supported table values only (`65,007,462` / `104,467,840` / `39,460,378`, dashes preserved) → `SUPPORTED`, `verified_calculations = []`.
   - Q3/Q5/Q7 validation rules unchanged (false-positive guard on `"Statement of Financial Position"` vs `"Derivative financial liabilities"` intact).

---

## 3. Unit & Regression Test Results

- **Phase 6B–6H targeted unit tests** (`test_phase6h` through `test_phase6b`): **63/63 OK (`0.386s`)**.
- **Regression suite** (`tests/regression`): **26/26 OK (`2.995s`)**.

---

## 4. Definitive Single-Run Live Acceptance (`task-9532`, `5m29s`, exit code `0`)

Saved artifact: `phase6_live_results.json` (Phase 6G baseline preserved at `phase6g_live_results.json`).

| Query | Phase 6G (`task-9488`) | Phase 6H (`task-9532`) | Citations & Key Verification | Conflicts / Rej Claims / Rej Calcs |
|---|---|---|---|---|
| **Q1** | `SUPPORTED` | **`SUPPORTED`** (`47.71s`) | `[[1]]` (`chk_126b846efc26a913`) | `0 / 0 / 0` |
| **Q2** | `SUPPORTED` | **`SUPPORTED`** (`29.50s`) | `[[7], [18]]` | `0 / 0 / 0` |
| **Q3** | `SUPPORTED` | `PARTIALLY_SUPPORTED` (`29.14s`) | `[[143], [143]]` — exact `£36,533m` vs `£38,445m`, Note 27, Decimal `-£1,912m` & `-4.97%` (`cited_align=0`, `align=1` uncited `p.115`). **Strict validator rejected 1 prose claim writing unsigned `'£1,912m'` vs signed `'-£1,912m'`.** | `0 / 1 / 0` |
| **Q4** | `SUPPORTED` | **`SUPPORTED`** (`42.70s`, 1× `503` retry) | `[[144], [144], [144]]` | `0 / 0 / 0` |
| **Q5** | `SUPPORTED` | **`SUPPORTED`** (`24.25s`) | **`[[49], [144]]`** — exact values + **both** Decimal calcs (`£28.9bn - £28.873bn = £0.027bn`, `£30.2bn - £30.169bn = £0.031bn`) | **`0 / 0 / 0`** |
| **Q6** | `PARTIALLY_SUPPORTED` | **`SUPPORTED`** (`18.67s`) | **`[[109]]`** (`chk_4cd8255fee9f3d78`) — exact `65,007,462` / `104,467,840` / `39,460,378` (`£000's`), dashes (`–`) preserved; `align=10` uncited, `cited_align=0`, **zero rejected claims or calcs** | **`0 / 0 / 0`** |
| **Q7** | `SUPPORTED` | `PARTIALLY_SUPPORTED` (`14.30s`) | `[[126], [128], [127]]` (`p.242` excluded) — exact opinion + both KAMs + risk-vs-misstatement wording. Gemini self-marked `PARTIALLY_SUPPORTED` (did not cite `p.136` Error Reporting Threshold in this sample). | `0 / 0 / 0` |
| **Q8** | `SUPPORTED` | **`SUPPORTED`** (`13.04s`) | `[[254]]` (`chk_163fecb48921ad01`) | `0 / 0 / 0` |
| **Q9** | `SUPPORTED` | **`SUPPORTED`** (`17.98s`, 1× `503` retry) | `[[1]]` (`chk_26fdd7f804a84f70`) | `0 / 0 / 0` |
| **ADV_UNSUPPORTED** | `INSUFFICIENT_EVIDENCE` | **`INSUFFICIENT_EVIDENCE`** (`24.36s`) | `[]` — proper refusal | `2 / 0 / 0` |
| **ADV_AUDIT_MISSTATEMENT** | `INSUFFICIENT_EVIDENCE` | **`PARTIALLY_SUPPORTED`** (`27.58s`) | `[[134]]` — explicitly states significant risk ≠ confirmed misstatement | `0 / 0 / 0` |
| **ADV_APPROVAL** | `SUPPORTED` | **`SUPPORTED`** (`20.22s`) | `[[1], [1]]` — explicitly not approved | `0 / 0 / 0` |

**Independent Python `Decimal` checks recorded in `task-9532`:**
- `Q3`: `abs_diff_m = -1912`, `pct_diff = -4.97`
- `Q4`: `reconciled_net = -163470` (`matches_printed_163470 = true`)
- `Q5`: `2024_25_diff_m = 27.0`, `2023_24_diff_m = 31.0`
- `Q6`: `saving_000s = 39460378` (`matches_printed_39460378 = true`)

---

## 5. Production Integrity Verification (Read-Only)

| Metric | Before Phase 6H Live Run | After Phase 6H Live Run |
|---|---:|---:|
| PostgreSQL `documents` | `4` | `4` |
| PostgreSQL `chunks` | `1,459` | `1,459` |
| PostgreSQL `table_row_search` | `1,210` | `1,210` |
| FAISS `data\vector_index\chunks.faiss` (`ntotal`) | `2,592` | `2,592` |

---

## 6. Honest Assessment & Remaining Limitations

- **Acceptance criterion check:** **`Q6` is now `SUPPORTED` with `0` rejected claims/calculations** and **`Q5` is `SUPPORTED` with both exact Decimal calculations (`£0.027bn`, `£0.031bn`)**, alongside `Q1`, `Q2`, `Q4`, `Q8`, `Q9`, and all 3 adversarial safety outcomes. However, **all 9 did not return `SUPPORTED` simultaneously in this single sample (`task-9532`)**:
  - **`Q3`** returned `PARTIALLY_SUPPORTED` strictly because Gemini wrote unsigned `'£1,912m'` in prose while the verified calculation stored signed `'-£1,912m'` (`Q3` passed `SUPPORTED` in both Phase 6F and Phase 6G).
  - **`Q7`** returned `PARTIALLY_SUPPORTED` strictly because Gemini self-reported a `missing_or_unverified` caveat without citing `p.136` Error Reporting Threshold (`Q7` passed `SUPPORTED` in Phase 6E, 6F, and 6G).
- **Upstream Gemini `503 SERVICE_UNAVAILABLE`:** Retried cleanly on `Q4` (1 retry) and `Q9` (1 retry).
- **No validation was weakened** and **no Phase 6I is started**, honoring the bounded stopping condition.

Phase 6H is **complete and stopped**.
