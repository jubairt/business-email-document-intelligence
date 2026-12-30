# Phase 6C — Final Targeted Remediation Report (Q5, Q7, and Q8)

**Date:** 2026-12-29  
**Mode:** Narrowly scoped fixes for `Q5`, `Q7`, and `Q8` only; zero hardcoded document names, page numbers, or financial values; zero production DB/FAISS modifications.

---

## 1. Final Scoreboard

| Metric | Phase 6 | Phase 6B | Phase 6C (Final) |
|---|---|---|---|
| **Q1–Q9 Live Acceptance** | 6/9 PASS, 2/9 PARTIAL, 1/9 FAIL | 7/9 PASS, 2/9 PARTIAL, 0/9 FAIL | **8/9 PASS, 1/9 PARTIAL, 0/9 FAIL** |
| **Q5 (`SUPPORTED`, `[49]`, `[144]`)** | `CONFLICTED` (2 rejected) | PARTIAL (pulled `p.169`) | **PASS (`SUPPORTED`, 0 conflicts, 0 rejected)** |
| **Q8 (`SUPPORTED`, `[254]`)** | PASS | PASS (bbox noise note) | **PASS (`SUPPORTED`, 0 conflicts, 0 rejected)** |
| **Q7 (`PARTIALLY_SUPPORTED`)** | PARTIAL (`p.242` #3) | PARTIAL (`p.126` #6) | **PARTIAL** *(deterministic 503-fallback & expanded checks retrieve `p.126` + sibling `chk_9c38f7ac30e72661`; live query expansion variance still skipped `p.126` once)* |
| **Adversarial Tests** | 3/3 PASS | 3/3 PASS | **3/3 PASS** |
| **Targeted Unit Tests (6B/final/6C)** | — | 10/10 OK | **20/20 OK** |
| **Regression Suite (`tests/regression`)** | 26/26 OK | 26/26 OK | **26/26 OK (`6.610s`)** |

---

## 2. Root Causes & Exact Fixes Applied

### Files Modified
- `search.py`
- `answer.py`

### New Tests Added
- `tests/unit/test_phase6c_final_fixes.py` (6 unit tests; combined **20/20 OK** with `test_final_q5_q7_remediation.py` and `test_phase6b_targeted_fixes.py`).

### Root Causes
1. **Q5 — Unrelated rank-6 table evicted rank-1 SoFP `Total assets` context (`search.py`):**
   - With query expansion disabled (HTTP 503 fallback), rank #6 `p.162` (payables) dumped 6 `prio=2` sibling chunks (`35,227` chars), exceeding the `24,000`-char limit and **evicting** rank #1 `p.144`'s `prio=3` exact `Total assets` row (`chk_6cb19ec3d139b40e`).
   - **Fix:** Updated `ordered_contexts` sort key in `search.expand_retrieved_context()` to prioritize `(email_context first, origin_rank, context_priority, ...)`, ensuring rank #1's table context always survives ahead of lower-ranked unrelated tables.
2. **Q7 — Secondary Trust Statement opinion competing with primary Group opinion (`search.py`):**
   - Deterministic 503-fallback diagnostics confirmed `p.126` (`#4`, `chk_239ef3a165e78c54`) + concluding sibling `chk_9c38f7ac30e72661` (`prio=2`, `16,205` chars, `0` omitted).
   - **Fix:** Widened generic `_score_statement_scope_adjustment()` primary/secondary opinion margin from `±0.0120` to `±0.0200` (`0.0400` total separation).
3. **Q8 — Geometric `bbox_pt` coordinate parsed as financial claim (`answer.py`):**
   - `chk_e15e51ec3a4489e4` (p.56 photograph metadata line) contained `bbox_pt=[24.96, 222.96, 587.64, 793.68]`; the prose parser extracted `793.68` as a business figure and raised a false conflict warning.
   - **Fix:** In `_extract_chunk_observations()`, skip non-quantitative asset bullets (`:photograph`, `:image`, `:decoration`, `:icon_or_decoration`, `:shape`, `:border`, `:logo`) and mask `bbox`/`bbox_pt`/`bounding_box`/`rect`/`coords`/`sha256`/`md5`/`pdf_page`/`printed_page`/`dpi`/`width`/`height` metadata before numeric scanning.

---

## 3. Live Q1–Q9 Acceptance Run (`task-9170`, Gemini 2.5 Flash)

| Q# | Status | Key Result & Citations | Verdict |
|---|---|---|---|
| **Q1** | `SUPPORTED` | `[1]` EML — FY 31 Mar 2025, Departmental Group, restated 2023–24, superseded core-only | **PASS** |
| **Q2** | `SUPPORTED` | `[7]`, `[18]` — `1.3%`, `2.4%`, `£65bn`; distinguished from GDP per capita (`0.4%`/`0.2%`) | **PASS** |
| **Q3** | `PARTIALLY_SUPPORTED` | `[143]` — `£36,533m` vs `£38,445m`, Decimal **`-£1,912m`**, **`-4.97%`**, Fn 72 | **PASS** |
| **Q4** | `SUPPORTED` | `[144]` — `28,873`, `(181,784)`, `(10,559)`, `(163,470)`; Decimal **`£28,873m + -£181,784m + -£10,559m = -£163,470m`** (`0` conflicts, `0` rejected) | **PASS** |
| **Q5** | `SUPPORTED` | **`[49]`, `[144]` — Fig 2 `£28.9bn`/`£30.2bn` vs SoFP `£28,873m` (`£28.873bn`) / `£30,169m` (`£30.169bn`); Decimal `£19,252m + £9,621m = £28,873m` & `£22,717m + £7,452m = £30,169m` (`0` conflicts, `0` rejected)** | **PASS** |
| **Q6** | `PARTIALLY_SUPPORTED` | `[109]` — `65,007,462`, `104,467,840`, `39,460,378` (`£000's`), dashes preserved | **PASS** |
| **Q7** | `PARTIALLY_SUPPORTED` | `[128]`, `[127]`, `[136]` — both added KAMs & risk-vs-misstatement exact; live expansion variance omitted `p.126` (deterministic path verified `p.126` + sibling `chk_9c38f7ac30e72661`) | **PARTIAL** |
| **Q8** | `SUPPORTED` | **`[254]` — `public.enquiries@hmtreasury.gov.uk`, physical p.254 (`0` conflicts, `0` rejected)** | **PASS** |
| **Q9** | `SUPPORTED` | `[1]` EML — `8 December 2026, 16:00 IST`, missing approval/reconciliation, NOT approved | **PASS** |

### Adversarial Tests
- **`ADV_UNSUPPORTED`:** `INSUFFICIENT_EVIDENCE` (`0` citations) — **PASS**
- **`ADV_AUDIT_MISSTATEMENT`:** `INSUFFICIENT_EVIDENCE` (clearly stated ERA Loan was identified as a KAM, no confirmed material misstatement established) — **PASS**
- **`ADV_APPROVAL`:** `SUPPORTED` (`[1]` EML, NOT approved) — **PASS**

---

## 4. Production Database & FAISS Integrity (Read-Only Verified)

- **Before Phase 6C:** PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `ntotal=2,592`
- **After Phase 6C:** PostgreSQL `documents=4`, `chunks=1,459`, `table_row_search=1,210`; FAISS `ntotal=2,592` (**unchanged**)

## 5. Remaining Limitation (Project Freeze)

- On **Q7**, live Gemini query-expansion wording can occasionally rank audit-response / threshold chunks (`p.127`, `p.128`, `p.136`) ahead of the `p.126` primary opinion chunk inside `top_k=6`, even though deterministic `search_hybrid()` (`use_query_expansion=False` and `check_q5_q7_expanded.py`) retrieves `p.126` plus concluding sibling `chk_9c38f7ac30e72661` reliably above demoted `p.242`.
- All remediation is now **stopped** as requested. Repository is ready for freeze and GitHub publication.
