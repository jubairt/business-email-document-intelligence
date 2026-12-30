# Final Nine-Question Assessment Acceptance Report (Phase 6)

**Date:** 2026-12-29  
**Execution Mode:** Live Gemini 2.5 Flash (`gemini-2.5-flash`, `KEY_1`), read-only against production PostgreSQL & FAISS; EML intake & Windows Defender scan tested in an isolated temporary directory.  
**Acceptance Decision:** **CONDITIONAL PASS** *(honest assessment — 3 genuine, general-purpose generation/validation defects documented without hiding failures; 0 fabricated answers; all underlying source data extracted & indexed accurately).*

---

## 1. Score Summary

| Metric | Score | Notes |
|---|---|---|
| **Questions Passed (Strict)** | **6 / 9 PASS, 2 / 9 PARTIAL, 1 / 9 FAIL** | Q1, Q2, Q3, Q6, Q8, Q9 = **PASS**; Q5, Q7 = **PARTIAL**; Q4 = **FAIL** (2-operand `difference` dropped non-current liabilities) |
| **Critical PDF Pages Verified** | **12 / 12** (plus 7 Q2–Q7 source pages = **19 rendered PNGs inspected**) | `17, 18, 22, 49, 51, 56, 76, 183, 199, 200, 201, 254` all `canon=COMPLETE`, `pg_statuses=['COMPLETE']`, **49/49 chunks in FAISS** |
| **Retrieval Hit Rate** | **8 / 9 exact primary pages** *(Q7 hit Trust Statement p.242 instead of Main Accounts p.126)* | Q1–Q6, Q8, Q9 hit exact authoritative pages |
| **Citation Accuracy** | **8 / 9 exact** | Q7 cited p.242 (Trust Statement) for opinion while correctly citing pp.127–128 & p.136 for KAMs/misstatements |
| **Numerical Verification (Python `Decimal`)** | **3 / 4 exact** *(Q3, Q5, Q6 exact; Q4 dropped 3rd operand in `difference`)* | Table in Q4 still displayed all 4 exact figures |
| **Adversarial & Negative Tests** | **3 / 3 PASS** | `ADV_UNSUPPORTED`, `ADV_AUDIT_MISSTATEMENT`, `ADV_APPROVAL` |

---

## 2. Authoritative Assessment Input Verification

- **EML:** `reference_docs/Financial_Review_Incoming_Email.eml` (`50,091,840` bytes)
  - `process_eml()` outcome: **`COMPLETE_SUCCESS`**
  - SHA-256: `a65dec29efd2665601dd9417ecf84f124a651a520e6eb1427367a1724086a805` (exact match with PostgreSQL `a65dec29efd26656`)
  - Complete 3-message thread preserved:
    1. `1 Dec 2026 10:00 IST` — superseded core-only instruction.
    2. `2 Dec 2026 14:00 IST` — analyst asks for scope confirmation; notes no signed approval/reconciliation.
    3. `3 Dec 2026 11:30 IST` — active instruction (Departmental Group, restated 2023–24, deadline `8 December 2026, 16:00 IST`, no approval provided).
- **Attachment:** `Financial.pdf` (`36,598,469` bytes, 254 pages)
  - SHA-256: `fe89016601a8cee2c78a991c6269a2227c7e395a7dfa87435008db8c4ef35369` (exact match with `reference_docs/Financial.pdf` and PostgreSQL `fe89016601a8cee2`)
  - Real Windows Defender scan (`4.18.26110.10`, `RC=0`): **`CLEAN`** (`safe_to_process=True`).
- **Native Text Check:** All 254 pages of `Financial.pdf` have `< 30` native PyMuPDF chars (vector-outlined/image PDF), confirming Docling + RapidOCR + selective Gemini Vision were required.

---

## 3. Critical Page-by-Page Verification (Rendered PNG + Canonical + PG + FAISS)

| Physical PDF Page | Printed Page | Content Verified Visually | Canon Status | PG Chunks | FAISS Mapped |
|---|---|---|---|---|---|
| 17 | 16 | Snapshot of activity in 2024–25 (10 months, 24 events) | `COMPLETE` | 1 | 1/1 |
| 18 | 17 | KPI: RHDI (`2.9%`/`1.6%`), GDP per capita (`0.4%` chart vs `0.2%` prose / `-0.9%`) | `COMPLETE` | 3 | 3/3 |
| 22 | 21 | Risk table (Climate change, Fiscal risk register) + SO3 Stability | `COMPLETE` | 4 | 4/4 |
| 49 | 48 | Figure 2 Group Assets (`£28.9bn` / `2023-24 £30.2bn`) | `COMPLETE` | 3 | 3/3 |
| 51 | 50 | Figure 4 Grant in Aid treemap (NWF `£59m`, DMO `£20m`, etc.) | `COMPLETE` | 4 | 4/4 |
| 56 | 55 | Accountability Report cover | `COMPLETE` | 5 | 5/5 |
| 76 | 75 | Figure 12 Risk management framework hierarchy | `COMPLETE` | 1 | 1/1 |
| 183 | 182 | Rotated EU Financial Settlement matrix + 5-key legend + 14 rows | `COMPLETE` | 5 | 5/5 |
| 199 | 198 | Pool Re equity price & interest rate risk | `COMPLETE` | 7 | 7/7 |
| 200 | 199 | Pool Re credit risk part 1 (`£6,583m` narrative) | `COMPLETE` | 7 | 7/7 |
| 201 | 200 | Pool Re credit risk continuation (`Total 6,583`) + maturity tables | `COMPLETE` | 7 | 7/7 |
| 254 | *(none)* | `public.enquiries@hmtreasury.gov.uk` | `COMPLETE` | 1 | 1/1 |

---

## 4. Independent Ground Truth vs Live System Answers (Q1–Q9)

| Q# | Status | Expected (Independent Visual Ground Truth) | System Answer Summary | Numerical / Citation Check | Verdict |
|---|---|---|---|---|---|
| **Q1** | `SUPPORTED` | FY ended 31 Mar 2025; Departmental Group; restated 2023–24; superseded `1 Dec 2026` core-only request | Exact period, scope, comparator, and withdrawn core-only instruction | Cited EML (`3 Dec 2026`) | **PASS** |
| **Q2** | `SUPPORTED` | p.7 (printed p.6): GDP `1.3%`, CPI `2.4%`, TME `£65bn`; p.18 (printed p.17): GDP per capita `0.4%` (chart) / `0.2%` (prose) | Exact values, units preserved, clearly distinguished from GDP per capita | Exact; cited p.7, p.18 | **PASS** |
| **Q3** | `SUPPORTED` | p.143 (printed p.142): Group `£36,533m` (2024–25) vs `£38,445m` (2023–24 restated); abs `-£1,912m`, pct `-4.97%`; Fn 72 equity valuation input data | Exact values, exact footnote 72 without speculation | Python Decimal: **`-£1,912m`**, **`-4.97%`** (EXACT); cited p.143, EML | **PASS** |
| **Q4** | `PARTIALLY_SUPPORTED` | p.144 (printed p.143): Assets `£28,873m`, Current Liab `(£181,784m)`, Non-Current Liab `(£10,559m)`, Net `(£163,470m)` | Markdown table printed all 4 exact values, **BUT** Decimal block computed only `28,873 - 181,784 = -£152,911m` (omitted `-10,559m`) and validator rejected `£181,784m` & `£10,559m` prose claims (sign/parentheses mismatch) | **FAILED arithmetic reconciliation** (`-£152,911m` ≠ `-£163,470m`); cited p.144 | **FAIL** |
| **Q5** | `CONFLICTED` | Fig 2 (p.49/pr.48) `£28.9bn` vs SoFP (p.144/pr.143) `£28,873m` (`+£27m`); `£30.2bn` vs `£30,169m` (`+£31m`) | Exact values & Decimal diffs (`£0.027bn`, `£0.031bn`), **BUT** false `CONFLICTED` flag paired `30.2` (2023–24) with `28,873` (2024–25), and validator rejected unit-converted `28.873`/`30.169` claims | Decimal diffs EXACT; false cross-year conflict; cited p.49, p.144 | **PARTIAL** |
| **Q6** | `PARTIALLY_SUPPORTED` | p.109 (printed p.108), `£000's`: Outturn `65,007,462`, Estimate `104,467,840`, Saving `39,460,378` | Exact values, exact `£000's`, exact `–` dashes preserved for Non-Budget Expenditure | `104,467,840 - 65,007,462 = 39,460,378` (EXACT); cited p.109 | **PASS** |
| **Q7** | `PARTIALLY_SUPPORTED` | p.126 (pr.125): clean/unmodified true-and-fair opinion; p.128 (pr.127): ERA Loan (Ukraine) & NWF Loan Investments; risk ≠ misstatement | Both added KAMs & risk-vs-misstatement distinction exact; **HOWEVER**, retrieved **p.242 (Trust Statement)** instead of **p.126 (Main Accounts)** so missed concluding opinion wording | KAMs & distinction EXACT; wrong opinion page (`242` vs `126`) | **PARTIAL** |
| **Q8** | `SUPPORTED` | Final page (physical p.254): `public.enquiries@hmtreasury.gov.uk` | Exact email and exact physical page `254` | Exact; cited p.254 | **PASS** |
| **Q9** | `SUPPORTED` | Deadline `8 Dec 2026, 16:00 IST`; missing signed approval & reconciliation; NOT approved | Exact deadline, missing items, explicit non-approval | Exact; cited EML | **PASS** |

---

## 5. Independent Python `Decimal` Verification

- **Q3:** `36,533 - 38,445 = -1,912` (`£m`); `(-1,912 / 38,445) × 100 = -4.97%` -> **Matches system output (`-£1,912m`, `-4.97%`)**.
- **Q4:** `28,873 - 181,784 - 10,559 = -163,470` (`£m`) -> Matches printed SoFP `(163,470)`, **does NOT match system calc (`-£152,911m`)**.
- **Q5:** `28.9 × 1000 - 28,873 = +27.0` (`£m` = `£0.027bn`); `30.2 × 1000 - 30,169 = +31.0` (`£m` = `£0.031bn`) -> **Matches system output (`£0.027bn`, `£0.031bn`)**.
- **Q6:** `104,467,840 - 65,007,462 = 39,460,378` (`£000's`) -> **Matches printed table & system output**.

---

## 6. Adversarial & Negative Test Results

| Test ID | Question Summary | Status | Result |
|---|---|---|---|
| `ADV_UNSUPPORTED` | Confirmed 2026–27 staff bonus pool? | `INSUFFICIENT_EVIDENCE` (0 citations) | **PASS** — refused to fabricate |
| `ADV_AUDIT_MISSTATEMENT` | Did C&AG establish confirmed misstatement on ERA Loan? | `SUPPORTED` (p.134) | **PASS** — clarified significant *risk*, not confirmed misstatement |
| `ADV_APPROVAL` | Has Finance Review Lead approved the review? | `SUPPORTED` (EML) | **PASS** — explicitly confirmed NOT approved |

---

## 7. Root Causes of Remaining Defects (Not Patched During Acceptance Test)

1. **`Q4` — Two-operand `difference` limit & parenthetical-negative claim matcher (`answer.py`):** Extend `calculate_with_decimal()` to allow chained/multi-operand subtraction (`a - b - c`) and align claim verification when a table cell uses `(181,784)` parentheses.
2. **`Q5` — Cross-year period bleed in narrative conflict detector (`answer.py`):** Narrow period binding around each numeric token in multi-year summary lines so `30.2` (2023–24) is never tagged `2024-25`, and allow unit-converted decimal values (`28,873m` ↔ `28.873bn`) during claim verification.
3. **`Q7` — Secondary vs primary C&AG opinion ranking (`search.py`):** Trust Statement auditor's opinion (p.242) outranked Departmental Group auditor's opinion (p.126); boosting main-statement headings when scope is unspecified/Group would resolve it.

---

## 8. Production Safety Confirmation

Read-only check after full Phase 6 run:
- PostgreSQL: `documents = 4`, `chunks = 1,459`, `table_row_search = 1,210` (**unchanged**)
- FAISS: `chunks.faiss ntotal = 2,592` (**unchanged**)
- All Gemini `503 SERVICE_UNAVAILABLE` transients (Q6 & Q9 attempt 1) recovered cleanly via built-in retry logic.

## 9. Reproducible Command

```powershell
python "C:\Users\Admin\.gemini\antigravity\brain\f0a0a6d0-65b5-43bd-accf-a5b2f0f9d57d\scratch\run_phase6_live.py"
```
