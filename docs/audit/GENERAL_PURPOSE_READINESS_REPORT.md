# General-Purpose Readiness Report

**Audit Date:** 2026-12-29

## 1. Honest Assessment

**Verdict: PARTIALLY GENERAL-PURPOSE — Core pipeline is domain-agnostic, with residual UK financial/HMT heuristics and unverified breadth across non-financial business domains.**

The system genuinely processes arbitrary `.eml`, `.pdf`, `.docx`, `.xlsx`, `.csv`, `.txt`, and `.md` files without hardcoding a specific document ID, filename, or expected Q&A answer inside production execution paths. However, passing a single 254-page financial report (`Financial.pdf`) and a small set of synthetic unseen-document tests does **not** prove universal production readiness across legal, HR, healthcare, education, procurement, or operations.

## 2. Scan Results for Document-Specific Assumptions

| Pattern | Hits in Production `.py` | Classification |
|---|---|---|
| `Financial.pdf` | 1 (`region_assessor.py:1010` docstring only) | Benign documentation |
| `HM Treasury` / `HMT` | 1 (`search.py:1136` prompt example — **FIXED**) | Remediated |
| `fe89016601a8cee2` (doc ID) | 0 | Clean |
| `chk_<hex>` (hardcoded chunk ID) | 0 | Clean |
| `Article \d+` / `EU Financial Settlement` / `SoFP` | 0 | Clean |
| `Departmental Group` | 2 (`answer.py:1483-1484`) | Residual domain term (OPEN) |
| `"003-"`, `"200"`, `"2010- Liabilities"` | 2 (`region_assessor.py:114,803`) | Hardcoded OCR artifact heuristic (OPEN) |
| `pages: [109, 111, ..., 183, 235]` | 1 (`document_processor.py:4690` in `if __name__ == "__main__"`) | Legacy batch CLI config (OPEN) |
| `£` / `GBP` | 77 (mixed with `$`, `€`, `¥`, `INR`, `CHF`, etc. in regexes) | Mostly multi-currency; prompt bias fixed |

## 3. Domain Support Evaluation

| Domain | Architecture Support | Evidence | Key Gap |
|---|---|---|---|
| Finance & Accounting | **Strong** | Full `Financial.pdf` + invoice confidence scoping tests | Residual UK/HMT terminology in `answer.py` |
| Procurement / Invoices | **Moderate–Good** | Multi-currency normalization (`$`, `€`, `£`, `¥`), invoice scoping | No `'simple'` FTS index for SKU/PO codes |
| Human Resources | **Unverified** | DOCX/PDF/XLSX intake works structurally | No HR unseen-document E2E benchmark |
| Legal | **Unverified** | Text chunking preserves headings | No clause/cross-reference citation parser |
| Healthcare Admin | **Unverified** | Fail-closed Defender scan | No PHI/PII redaction or HIPAA controls |
| Education / Operations / PM | **Unverified** | Multi-format extraction supported | Not benchmarked end-to-end |

## 4. What Was Remediated in This Audit

- `search.py:1136` — Replaced `TB(SC) -> Treasury Board Subcommittee` and UK-specific financial statement wording in `build_query_expansion_prompt()` with generic business/financial terminology.
- `answer.py:2604` — Replaced `£000's`, `£bn`, `£m`, and `Voted vs Non-Voted vs Total` in `build_grounded_qa_prompt()` with currency-neutral (`$000s`, `€000s`, `£000s`) and domain-neutral (`Core vs Group, Budget vs Actual, Total`) wording.

## 5. Remaining Work to Prove Full Generalisation

1. Remove hardcoded OCR tokens (`"003-"`, `"200"`, `"2010- Liabilities"`) from `region_assessor.py` and replace with generic rotated-axis artifact detection.
2. Move `s9_overrides` / `s9_vision` hardcoded page lists out of `document_processor.py` `__main__` into an external config/script.
3. Add a `'simple'` FTS index alongside `'english'` for exact identifiers (SKUs, invoice IDs, policy codes, medical codes).
4. Add real-world unseen E2E benchmarks for HR, Legal, and Procurement documents.
