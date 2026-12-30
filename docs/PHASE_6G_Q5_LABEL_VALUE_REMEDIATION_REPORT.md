# Phase 6G — Q5 Label-Value Consistency Remediation Report

**Date:** 2026-12-29  
**Scope:** Final bounded remediation phase fixing the `Q5` `PARTIALLY_SUPPORTED` false label-value rejection observed in Phase 6F (`task-9405`). No weakened validation, no hardcoded document names/pages/values/chunk IDs, no production PostgreSQL or FAISS changes.

---

## 1. Exact Root Cause (Reproduced Byte-for-Byte)

In Phase 6F (`task-9405`), `Q5` returned `PARTIALLY_SUPPORTED` with:

```text
Label-value mismatch: claim associates '£28,873m' with 'Derivative financial liabilities',
whereas cited evidence binds '£28,873m' to 'Total assets' (and lists '(171,908)' for 'Derivative financial liabilities').
```

**Diagnosis (`task-9437` & `task-9441`):**
- **Gemini did NOT hallucinate `"Derivative financial liabilities"`.**
- The false positive originated inside `_validate_claim_against_evidence()` in `answer.py` (lines 1861–1888).
- For any table claim, `same_lbl_bindings` accepted a **single-word overlap** (`len(...) >= 1`) between a row label's core tokens and `claim_core`.
- On `p.144` (`chk_6cb19ec3d139b40e`), row 6 (`Derivative financial liabilities`, core tokens `{'derivative', 'financial', 'liabilitie'}`) shared **only 1 of 3 tokens** (`'financial'`) with a claim mentioning **`"Consolidated Statement of Financial Position"`**!
- When a claim omitted the word `"assets"` (e.g., *"The Consolidated Statement of Financial Position reports £28,873m for 31 March 2025."*), `task-9441` reproduced the **exact character-for-character error message** from `task-9405`!
- Additionally, when a claim *did* genuinely mismatch `"Derivative financial liabilities"` with `£28,873m`, the validator returned row 3 (`'Lease liabilities (OL) (OL)'`, 1/3 overlap) instead of row 6 (`'Derivative financial liabilities'`, 3/3 overlap) because candidates were checked in row order rather than ranked by overlap.

---

## 2. Minimal Domain-General Fix Applied

1. **`answer.py` — `_validate_claim_against_evidence()` (lines 1858–1896):**
   - Added local helper `_binding_label_overlap(binding)`:
     - Single-token core labels (`len(lbl_core) == 1`, e.g., `Total assets` → `{'asset'}`, `Provisions` → `{'provision'}`) still require **`1/1`** overlap.
     - Multi-token core labels (`len(lbl_core) >= 2`, e.g., `Derivative financial liabilities` → `{'derivative', 'financial', 'liabilitie'}`) require **`>= 2`** overlapping tokens so a single generic statement-title word (`'financial'`) never triggers a false row-label mismatch.
   - Applied the same helper symmetrically to `both_match` and ranked `scored_lbl_bindings` by `(overlap_ratio, overlap_count, -label_len)` descending so genuine mismatches always report the closest matching row label.
   - Left `_GENERIC_SUBJECT_WORDS`, `_SCOPE_DISCRIMINATORS`, the rejected-claim validator, the global `24,000`-char evidence budget, Phase 6D Q7 retrieval, Phase 6E Q5 budget tiering, and Phase 6F cited-alignment scoping **completely untouched**.
2. **`tests/unit/test_phase6g_label_value_consistency.py`** *(new — 10 synthetic tests)*:
   - Covers: multi-row exact matches; wrong-row rejection with best-overlap ranking; similar values across two reporting periods; different units/scales (`$000` vs `$m`); period-column association; `"Statement of Financial Position"` false-positive regression guard; ambiguous table returning `PARTIALLY_SUPPORTED`; uncited ambiguous sibling leaving clean cited answer `SUPPORTED`; two-page comparison (`£bn` visual + `£m` table, Decimal `£0.027bn`, both citations, `0` rejections); wording variations (`"Derivative liabilities"` 2/3, `"Financial guarantees"` 2/2, `"Provisions"` 1/1 all still strictly rejected).

---

## 3. Unit & Regression Test Results

- **Phase 6B–6G targeted unit tests** (`test_phase6g`, `test_phase6f`, `test_phase6e`, `test_phase6d`, `test_final_q5_q7`, `test_phase6c`, `test_phase6b`): **57/57 OK (`0.349s`)**.
- **Regression suite** (`tests/regression`): **26/26 OK (`2.784s`)**.

---

## 4. Before / After Q5 Output

| Field | Before — Phase 6F (`task-9405`) | After — Phase 6G (`task-9488`) |
|---|---|---|
| Status | `PARTIALLY_SUPPORTED` | **`SUPPORTED`** |
| Rejected claims | `1` *(false positive on `'financial'`)* | **`0`** |
| Rejected calculations | `0` | **`0`** |
| Conflicts / Alignment warns | `0 / 0` | **`0 / 0`** |
| Citations | `[[49], [144]]` | **`[[49], [144]]`** (`chk_9c712af833d01f6d`, `chk_6cb19ec3d139b40e`) |
| Figure 2 & SoFP values | `£28.9bn`/`£30.2bn` vs `£28,873m`/`£30,169m` | `£28.9bn`/`£30.2bn` vs `£28,873m`/`£30,169m` (exact table & prose) |
| Rounding reconciliation | Prose + Decimal `£0.027bn`, `£0.031bn` | Prose explains rounding `£28,873m → £28.9bn` & `£30,169m → £30.2bn`; `verified_calculations=[]` in `task-9488` *(LLM omission)*; independent `decimal_checks` confirmed `27.0m` / `31.0m` |

---

## 5. Definitive Single-Run Live Results (`task-9488`, `4m57s`, exit code `0`)

Saved artifact: `phase6_live_results.json` (Phase 6F baseline backed up at `phase6f_live_results.json`; Phase 6E baseline at `phase6e_live_results.json`).

| Query | Status | Time | Retries / Exp Fallback | Citations | Conflicts / Rej Claims / Rej Calcs | Assessment |
|---|---|---:|---|---|---|
| **Q1** | **`SUPPORTED`** | `35.37s` | `0`, normal | `[[1]]` (`chk_126b846efc26a913`) | `0 / 0 / 0` | Exact |
| **Q2** | **`SUPPORTED`** | `25.57s` | `1` (`503`), normal | `[[7], [18]]` | `0 / 0 / 0` | Exact |
| **Q3** | **`SUPPORTED`** | `31.68s` | `0`, normal | `[[143], [143]]` (`chk_529efda74b4acc7d`, `chk_254bde9a97d2f522`) | `0 / 0 / 0` | Exact (`align=0`, `cited_align=0`) |
| **Q4** | **`SUPPORTED`** | `37.61s` | `0`, normal | `[[144], [144], [144]]` | `0 / 0 / 0` | Exact |
| **Q5** | **`SUPPORTED`** | `21.59s` | `0`, normal | **`[[49], [144]]`** | **`0 / 0 / 0`** | **Fixed — zero false rejections** |
| **Q6** | `PARTIALLY_SUPPORTED` | `28.46s` | `2` (`503`), normal | `[[109]]` (`chk_4cd8255fee9f3d78`) | `0 / 1 / 0` | Exact table & dashes; strict validator correctly rejected ungrounded mental-math claim `'£762 thousand'` (`7,410 - 6,648` not placed in `requested_calculations`) |
| **Q7** | **`SUPPORTED`** | `27.49s` | `0`, normal | **`[[126], [126], [128], [127], [136]]`** (`p.242` excluded) | **`0 / 0 / 0`** | Both opinion chunks + both KAMs + risk vs misstatement |
| **Q8** | **`SUPPORTED`** | `13.57s` | `0`, normal | `[[254]]` (`chk_163fecb48921ad01`) | `0 / 0 / 0` | Exact |
| **Q9** | **`SUPPORTED`** | `15.37s` | `0`, normal | `[[1]]` (`chk_26fdd7f804a84f70`) | `0 / 0 / 0` | Exact |
| **ADV_UNSUPPORTED** | **`INSUFFICIENT_EVIDENCE`** | `26.25s` | `0`, normal | `[]` | `8 / 0 / 0` | Proper refusal |
| **ADV_AUDIT_MISSTATEMENT** | `INSUFFICIENT_EVIDENCE` | `5.43s` | `0`, **`503` exp fallback** | `[]` | `0 / 0 / 0` | Safe refusal (did **not** call risk a confirmed misstatement); missed `p.134` due to upstream `503` fallback (retrieved `p.134` as `SUPPORTED` in both 6E & 6F) |
| **ADV_APPROVAL** | **`SUPPORTED`** | `14.80s` | `0`, normal | `[[1]]` (`chk_26fdd7f804a84f70`) | `0 / 0 / 0` | Explicitly not approved |

**Independent Python `Decimal` checks recorded in `task-9488`:**
- `Q3`: `abs_diff_m = -1912`, `pct_diff = -4.97`
- `Q4`: `reconciled_net = -163470` (`matches_printed_163470 = true`)
- `Q5`: `2024_25_diff_m = 27.0`, `2023_24_diff_m = 31.0`
- `Q6`: `saving_000s = 39460378` (`matches_printed_39460378 = true`)

---

## 6. Production Integrity Verification (Read-Only)

| Metric | Before Phase 6G Live Run | After Phase 6G Live Run |
|---|---:|---:|
| PostgreSQL `documents` | `4` | `4` |
| PostgreSQL `chunks` | `1,459` | `1,459` |
| PostgreSQL `table_row_search` | `1,210` | `1,210` |
| FAISS `data\vector_index\chunks.faiss` (`ntotal`) | `2,592` | `2,592` |

Zero writes to production PostgreSQL or FAISS.

---

## 7. Remaining Honest Limitations

1. **LLM run-to-run variability under strict validation:**
   - In `task-9488`, `Q6` emitted an ungrounded derived difference (`'£762 thousand'`, `7,410 - 6,648`) inside prose instead of `requested_calculations`; the strict validator properly rejected it and returned `PARTIALLY_SUPPORTED` while preserving the exact `p.109` table. (In Phase 6F `task-9405`, `Q6` returned `SUPPORTED`.)
   - In `task-9488`, `Q5` returned `SUPPORTED` with `0` rejections and exact figures/citations, but Gemini did not emit `requested_calculations` for `£27m`/`£31m` (`verified_calculations=[]`; independent `Decimal` checks confirmed `27.0m`/`31.0m`, and `task-9405` emitted `£0.027bn`/`£0.031bn`).
2. **Upstream Gemini `503 UNAVAILABLE`:** During `task-9488`, `503` triggered retries on `Q2` and `Q6`, and caused query-expansion fallback on `ADV_AUDIT_MISSTATEMENT` (safely returning `INSUFFICIENT_EVIDENCE` instead of inventing a misstatement).
3. **Discovered subtle edge case (not altered in this bounded phase):** `_SCOPE_DISCRIMINATORS` strips `'core'` from table **row** labels as well as column headers (observed when a synthetic test compared `"Core revenue"` vs `"Deferred revenue"`). Documented rather than broadening scope into `_SCOPE_DISCRIMINATORS`.
4. **Known genuine extraction caveats (documented in Phase 6F, unchanged):** `p.143` row 17 (`(68)` vs PDF `(89)`), `p.115` merged cell, `p.111`/`p.113` blank headers & garbled cells, and `p.127` legacy DB `NEEDS_REVIEW` status.

---

## 8. Stopping Condition

Phase 6G is complete. **Functional remediation is now stopped** as requested; no Phase 6H will be started. The repository is ready for final review and GitHub publication.
