# Phase 6F — Q3, Q6 and Q7 Partial-Status Investigation & Remediation Report

**Date:** 2026-12-29  
**Scope:** Bounded investigation and domain-general remediation of why `Q3`, `Q6`, and `Q7` appeared as `PARTIALLY_SUPPORTED` / partial. No hardcoded document names, page numbers, values, or chunk IDs in production code. No production PostgreSQL or FAISS modifications.

---

## 1. Root-Cause Diagnosis

### A. Q3 — `PARTIALLY_SUPPORTED` → **`SUPPORTED`**

- **Exact trigger:** `answer.py` line 3773 downgraded `raw_conf == "SUPPORTED"` → `"PARTIALLY_SUPPORTED"` whenever `alignment_warnings` was non-empty.
- **Source of the warning:** `_detect_relevant_evidence_conflicts()` scanned **all** keyword-overlapping chunks in the evidence bundle, including **uncited physical PDF page 115** (`SOPS2 Reconciliation of outturn to net operating expenditure`), which contains a genuine merged OCR cell (`'36,533,490 38,444,903'` jammed into column `'Prior Year Outturn Total 2023-24'`).
- **Cited chunks (`p.143`):** Both cited chunks — `chk_529efda74b4acc7d` (table) and `chk_254bde9a97d2f522` (text) — returned **`align_issues = []`** (zero alignment warnings).
- **Independent PDF source verification (`page_143.png`, printed p.142):**
  - Title: *Consolidated Statement of Comprehensive Net Expenditure (SoCNE) for the period ended 31 March 2025* (`In £m`).
  - *Total net expenditure after tax* (Group): 2024–25 = **`£36,533m`**, Restated 2023–24 = **`£38,445m`** (exact match).
  - Python `Decimal`: **`-£1,912m`** and **`-4.97%`** (exact match).
  - Footnote 72: *"Prior periods have been restated due to a change in the input data for the valuation of our equity investments. See also Note 27 – Prior period restatements."* (exact match).
  - **Genuine extraction caveat preserved (NOT hidden):** `page_143.json` has `status = NEEDS_REVIEW` and `1 flagged_financial_value` on **row 17** (*Total other comprehensive net (income)/expenditure*, `2023-24 Core Agencies`: OCR `(68)` vs PDF `(89)`). That row is outside Q3's cited row group, and the warning remains visible in `limitations`, `ocr_extraction_warnings`, and `arithmetic_verification_warnings`.
- **Classification:** Conservative status-aggregation bug (uncited `p.115` defect downgraded a clean cited `p.143` answer).

### B. Q6 — `PARTIALLY_SUPPORTED` → **`SUPPORTED`**

- **Exact trigger:** Same `answer.py` line 3773 rule.
- **Source of the warnings:** All alignment warnings (`13` in Phase 6E; `11` in Phase 6F live run) came from **uncited physical PDF pages 111 (`SOPS1.1`) and 113 (`SOPS1.2`)**, which have genuine extraction defects (blank header `''`, jammed cell `'(14,746) 2,345'`, truncated `'Outturn.'`, garbled `"(806'%)"`).
- **Cited chunk (`p.109`):** `chk_4cd8255fee9f3d78` has **`extraction_status = COMPLETE`**, `questionable_ocr_cells_count = 0`, `flagged_financial_values_count = 0`, `not_verifiable_rows_count = 0`, and **`align_issues = []`**.
- **Independent PDF source verification (`page_109_upright.png`, printed p.108):**
  - Title: *Summary table, 2024-25, all figures presented in £000's* (exact match).
  - *Total Budget Expenditure*: Outturn Total **`65,007,462`**, Estimate Total **`104,467,840`**, Saving Total **`39,460,378`** (exact match).
  - *Non-Budget Expenditure*: dash (`–`) values preserved distinctly from zero and blanks (exact match).
- **Note on provenance:** `chk_4cd8255fee9f3d78` originates from `stage8a20_remaining_rotated_pages/extracted_pages/page_109.json` (whose legacy file-level `status` was `NEEDS_REVIEW` due to pandas Series stringification in `not_verifiable_rows`, whereas the promoted PostgreSQL chunk is `COMPLETE` with clean headers and exact values). No production data was altered.
- **Classification:** Conservative status-aggregation bug (uncited `p.111`/`p.113` defects downgraded a clean cited `p.109` answer).

### C. Q7 — Already **`SUPPORTED`** (Stale Reports + False-Positive OCR Flag on `p.127`)

- **Backend & UI check:** `app.py` lines 112–117 pass `result.get("confidence_status")` directly through with no translation (`SUPPORTED` → `st.success`, `PARTIALLY_SUPPORTED` → `st.warning`).
- **Actual Phase 6E definitive run (`task-9299`):** **`SUPPORTED`**, `0` conflicts, `0` alignment warnings, `0` rejected claims, citing both `p.126` Group opinion chunks (`chk_239ef3a165e78c54`, `chk_9c38f7ac30e72661`), `p.128` (`chk_3c008fb45a1786b9`), `p.127` (`chk_71db30ccc0025f30`), and `p.136` (`chk_411e996e43cbcc2b`), with Trust Statement `p.242` excluded.
- **Why Q7 appeared partial:**
  1. **Stale earlier reports:** `docs/PHASE_6B_REMEDIATION_REPORT.md` and `docs/PHASE_6C_FINAL_REMEDIATION_REPORT.md` still reflect pre-Phase-6D `Q7: PARTIAL` results.
  2. **False-positive `QUESTIONABLE_OCR_VALUE` on `page_127.json`:** `document_processor._parse_financial_number()` flagged pure statute prose (`"Government Resources and Accounts Act 2000 European Union (Withdrawal Agreement) Act 2020"`) because line 1583 flagged *any* unparsed string containing a digit. Confirmed visually against `page_127.png` — that text is clean statute prose.
- **Phase 6D retrieval fix:** Untouched.

---

## 2. Exact Files Modified

1. **`answer.py`**
   - Added optional `cited_alignment_warnings_out=None` parameter to `_detect_relevant_evidence_conflicts()` (backward compatible for legacy callers).
   - Preserved **all** warnings in `alignment_warnings`, `ocr_extraction_warnings`, and `limitations` (zero warnings hidden or deleted).
   - Recorded `cited_alignment_warnings` in `consistency_audit` and scoped line 3773's `SUPPORTED` → `PARTIALLY_SUPPORTED` alignment downgrade to **`cited_alignment_warnings`** (still strictly downgrades whenever an answer actually cites an alignment-ambiguous table chunk).
2. **`document_processor.py`**
   - Refined `_parse_financial_number()` so multi-word descriptive prose cells with plain years/integers (e.g., statute titles) return `(None, False)` instead of false-positive `QUESTIONABLE_OCR_VALUE`, while strictly continuing to flag garbled tokens (`L61'6`, `(806'%)`, `(OL)`, `一`, `2,50O`), merged multi-number cells (`36,533,490 38,444,903`, `(14,746) 2,345`), and mixed alphanumeric tokens.
3. **`tests/unit/test_phase6f_status_scoping.py`** *(new)*
   - 6 focused synthetic unit tests covering uncited vs cited alignment warnings, backward compatibility, preservation of `NEEDS_REVIEW` OCR/arithmetic notices, uncited material numeric conflict detection (proving conflict checking is not weakened), and `_parse_financial_number()` prose vs garbled OCR classification.

---

## 3. Before / After Status Comparison

| Query | Phase 6E (`phase6e_live_results.json`) | Phase 6F (`task-9405`, `phase6_live_results.json`) | Notes |
|---|---|---|---|
| **Q1** | `SUPPORTED` | `SUPPORTED` (`71.29s`, `[[1]]`) | `0` conflicts, `0` rejected |
| **Q2** | `SUPPORTED` | `SUPPORTED` (`11.39s`, `[[7], [18]]`) | `0` conflicts, `0` rejected |
| **Q3** | `PARTIALLY_SUPPORTED` | **`SUPPORTED`** (`12.54s`, `[[143], [143]]`) | Uncited `p.115` warning (`align_warns=1`, `cited_align=0`) and `p.143` row-17 `NEEDS_REVIEW` warning both preserved in `limitations`; exact `-£1,912m` & `-4.97%` |
| **Q4** | `SUPPORTED` | `SUPPORTED` (`34.40s`, `[[144], [144], [144]]`) | `0` conflicts, `0` rejected |
| **Q5** | `SUPPORTED` | `PARTIALLY_SUPPORTED` (`25.09s`, `[[49], [144]]`) | Exact figures + **both** Decimal diffs (`£0.027bn`, `£0.031bn`), `0` conflicts, `0` align warns. **Validator correctly rejected 1 random LLM wording slip** (`"Derivative financial liabilities"` paired with `"£28,873m"`). Not caused by Phase 6F. |
| **Q6** | `PARTIALLY_SUPPORTED` | **`SUPPORTED`** (`32.36s`, `[[109]]`) | Uncited `p.111`/`p.113` warnings (`align_warns=11`, `cited_align=0`) preserved in `consistency_audit` & `warning_breakdown`; exact `65,007,462` / `104,467,840` / `39,460,378` (`£000's`), dashes preserved |
| **Q7** | `SUPPORTED` | **`SUPPORTED`** (`23.82s`, `[[126], [126], [128], [127]]`) | Both `p.126` Group opinion chunks + both KAMs + risk vs misstatement; `p.242` excluded; `0` conflicts, `0` align warns, `0` rejected |
| **Q8** | `SUPPORTED` | `SUPPORTED` (`13.92s`, `[[254]]`) | `0` conflicts, `0` rejected |
| **Q9** | `SUPPORTED` | `SUPPORTED` (`4.58s`, `[[1]]`) | `0` conflicts, `0` rejected |
| **ADV_UNSUPPORTED** | `INSUFFICIENT_EVIDENCE` | `INSUFFICIENT_EVIDENCE` (`20.45s`, `0` cits) | Proper refusal (`conflicts=2`, `0` cits) |
| **ADV_AUDIT_MISSTATEMENT** | `SUPPORTED` | `SUPPORTED` (`30.14s`, `[[134]]`) | `0` conflicts, `0` rejected |
| **ADV_APPROVAL** | `SUPPORTED` | `SUPPORTED` (`4.55s`, `[[1]]`) | `0` conflicts, `0` rejected |

---

## 4. Test Results

- **Phase 6B–6F targeted unit tests** (`test_phase6f_status_scoping`, `test_phase6e_context_budget`, `test_phase6d_q7_consistency`, `test_phase6c_final_fixes`, `test_final_q5_q7_remediation`, `test_phase6b_targeted_fixes`): **47/47 OK (`0.082s`)**.
- **Regression suite** (`tests/regression`): **26/26 OK (`1.246s`)**.
- **Definitive single-run live Gemini 2.5 Flash acceptance + 3 adversarial tests (`task-9405`):** Duration `4m55s`, exit code `0`, saved to `phase6_live_results.json` (Phase 6E baseline preserved at `phase6e_live_results.json`).
  - Independent Python `Decimal` checks:
    - `Q3`: `abs_diff_m = -1912`, `pct_diff = -4.97`
    - `Q4`: `reconciled_net = -163470` (`matches_printed_163470 = true`)
    - `Q5`: `2024_25_diff_m = 27.0`, `2023_24_diff_m = 31.0`
    - `Q6`: `saving_000s = 39460378` (`matches_printed_39460378 = true`)

---

## 5. Production Safety & Integrity Counts

Read-only verified before and after `task-9405`:

| Metric | Before Phase 6F Live Run | After Phase 6F Live Run |
|---|---:|---:|
| PostgreSQL `documents` | `4` | `4` |
| PostgreSQL `chunks` | `1,459` | `1,459` |
| PostgreSQL `table_row_search` | `1,210` | `1,210` |
| FAISS `data\vector_index\chunks.faiss` (`ntotal`) | `2,592` | `2,592` |

---

## 6. Remaining Genuine Limitations

1. **Real upstream extraction defects (not suppressed):**
   - `page_143.json` row 17 (*Total other comprehensive net (income)/expenditure*, `2023-24 Core Agencies`): OCR `(68)` vs PDF `(89)`.
   - `page_115.json` (`SOPS2`): merged cell `'36,533,490 38,444,903'` in `Prior Year Outturn Total 2023-24`.
   - `page_111.json` (`SOPS1.1`) & `page_113.json` (`SOPS1.2`): blank headers, garbled `"(806'%)"`, and jammed cell `'(14,746) 2,345'`.
2. **Existing PostgreSQL metadata not modified:** `page_127`'s stored chunk `chk_71db30ccc0025f30` retains its legacy `NEEDS_REVIEW` (`1 questionable OCR cell`) status until any future authorized re-ingestion picks up the `_parse_financial_number()` fix.
3. **LLM variance (`Q5` in `task-9405`):** Gemini emitted one mislabeled claim (`"Derivative financial liabilities"` with `"£28,873m"`) during `task-9405`; the label-value validator worked correctly by rejecting it and returning `PARTIALLY_SUPPORTED` while preserving the accurate table, citations, and both Decimal diffs (`£0.027bn`, `£0.031bn`).
4. **Transient upstream `503 SERVICE_UNAVAILABLE`:** Occurred on `Q1` (1 retry), `Q7` (1 retry), and `ADV_AUDIT_MISSTATEMENT` (2 retries); all recovered cleanly.

---

Phase 6F is **complete and stopped** as requested.
