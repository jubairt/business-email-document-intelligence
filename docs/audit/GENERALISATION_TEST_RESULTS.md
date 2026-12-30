# Generalisation Test Results (5 Synthetic Domains)

**Date:** 2026-12-29  
**Test File:** `tests/unit/test_phase2_reconciliation_and_generalisation.py`  
**Important Note:** These are **synthetic** isolated pipeline tests (`.eml` intake → attachment validation → `extract_document_units()` → `chunker.chunk_single_page()` → `answer.prepare_evidence_bundle()`). They do **not** run live Gemini API QA, production PostgreSQL, or production FAISS, and they do **not** prove universal real-world generalisation.

| # | Domain | Attachment Format | Verified Value Preserved | Delimiter Safety | Result |
|---|---|---|---|---|---|
| 1 | HR Employee Records | `hr_roster.csv` | `142000` (USD salary) | 1:1 `<<<EVIDENCE_CONTENT>>>` | **PASS** |
| 2 | Legal Service Agreement | `msa_clauses.txt` | `2,500,000` (USD liability cap) | 1:1 `<<<EVIDENCE_CONTENT>>>` | **PASS** |
| 3 | Procurement Purchase Order | `po_8841.md` | `8,620.00` (EUR line total) | 1:1 `<<<EVIDENCE_CONTENT>>>` | **PASS** |
| 4 | Education Consultancy Tuition | `tuition_schedule.csv` | `24500` (GBP tuition) | 1:1 `<<<EVIDENCE_CONTENT>>>` | **PASS** |
| 5 | Business Operations SLA Report | `ops_sla_q4.txt` | `99.94%` (uptime SLA) | 1:1 `<<<EVIDENCE_CONTENT>>>` | **PASS** |

## Summary

- **Synthetic pipeline coverage:** `5/5` passed in `0.233s` total suite runtime.
- **What this proves:** Core email intake, multi-format extraction, Stage 10 chunking, and evidence bundling operate cleanly across diverse non-HMT domains, layouts, and currencies (`USD`, `EUR`, `GBP`, `%`) without document-specific extraction rules.
- **What this does NOT prove:** Real-world scanned PDF OCR accuracy, complex multi-page legal/HR layouts, live Gemini answer fidelity, or PostgreSQL+FAISS retrieval ranking on those domains.
