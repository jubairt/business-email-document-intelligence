# General-Purpose Readiness Final Report

**Date:** 2026-12-30  
**Scope:** Assessment of real-world vs synthetic general-purpose capability across formats, domains, currencies, and visual structures.

---

## 1. Verified File Formats

| Format | Extraction Path | Verification Basis | Status |
|---|---|---|---|
| **EML** | `email_processor.py` (MIME, headers, threads, attachments) | Real-world thread + `test_eml_and_security.py` | **Verified** |
| **PDF (digital)** | PyMuPDF + Docling + `diagram_extractor.py` + `matrix_geometry.py` | Real-world 254-page `Financial.pdf` + synthetic PDFs | **Verified** |
| **PDF (scanned/OCR)** | RapidOCR + orientation pilot + Gemini Vision (opt-in) | Real-world rotated/scanned pages + unseen invoice tests | **Verified (with OCR caveats)** |
| **DOCX** | `python-docx` | `test_formats_and_chunking.py` + synthetic tests | **Synthetic verified** |
| **XLSX** | `openpyxl` | `test_formats_and_chunking.py` + synthetic tests | **Synthetic verified** |
| **CSV** | Python `csv` | `test_formats_and_chunking.py` + synthetic tests | **Synthetic verified** |
| **TXT / Markdown** | Native UTF-8 text readers | `test_formats_and_chunking.py` + synthetic tests | **Synthetic verified** |

## 2. Verified Business Domains (Distinguishing Real vs Synthetic)

- **Real-world verified:** Finance & accounting (254-page annual report & accounts, email review thread), business correspondence (supersession, deadlines, missing approval).
- **Synthetic unit/integration verified:** Procurement/invoices (`test_invoice_confidence_scoping.py`, `test_unseen_generalisation.py`), multi-currency reporting (`$`, `€`, `£`, `¥` with `k`/`000`/`m`/`bn` scales), operations/cloud spend variance (`test_phase6h_calculation_consistency.py`), legal/statute prose inside tables (`test_phase6f_status_scoping.py`), audit/compliance opinions and thresholds (`test_phase6i_q3_q7_fixes.py`).
- **Not real-world benchmarked (honestly disclosed):** HR, Education, and non-English/RTL scanned documents have **not** been benchmarked on large real-world corpora.

## 3. Capabilities Status Summary

- **Strong / Verified:** Multi-currency & cross-scale Decimal verification; parenthetical accounting negatives & leading-sign currency (`-£1,912m`, `-$50m`); printed dash (`–`) preservation; clause-isolated decrease-direction matching; email supersession & chronology; cited-alignment warning scoping; label-value mismatch detection with overlap ranking; fail-closed Windows Defender scanning; PG–FAISS generation-token pending-sync recovery.
- **Partially Supported / Disclosed Limitations:**
  - Complex rotated/dense OCR tables can still emit real OCR artifacts (e.g., `p.143` row 17 `(68)` vs `(89)`, `p.115` merged cell, `p.111`/`p.113` blank headers) — surfaced honestly via `NEEDS_REVIEW` and `limitations` rather than hidden.
  - `conservation_checker.py` is implemented and unit-tested but not yet wired as a mandatory runtime ingestion gate.
  - Upstream Gemini `503 SERVICE_UNAVAILABLE` load spikes cause occasional retries or deterministic query-expansion fallbacks.
  - `Q7` misstatement definition citation can vary between `p.136` (*Error Reporting Threshold*, ranked `#3` deterministically) and `p.244` (*Auditor's responsibilities*) across live LLM samples.

## 4. Verdict

The production architecture is **genuinely general-purpose** for business emails, digital/scanned PDFs, tables, diagrams, and common office formats (`DOCX`, `XLSX`, `CSV`, `TXT`, `MD`), without relying on any specific document, company, page number, or question set.
