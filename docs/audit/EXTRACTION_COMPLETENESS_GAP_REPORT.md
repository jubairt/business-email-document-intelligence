# Extraction Completeness Gap Report

**Date:** 2026-12-29

## 1. What Is Currently Measured (Verified)

In `validation_dashboard_helpers.py`:
- **`verify_chunks_against_postgres()`** checks: `expected_count`, `stored_count`, `missing_ids`, `unexpected_ids`, `duplicate_ids`, `hash_matches`, `hash_mismatches`.
- **`verify_faiss_coverage()`** checks: `missing_chunk_ids`, `mapped_vectors < expected_vectors`, vector existence in `chunks.faiss`.
- **`compute_page_verification()`** reports authoritative `canonical_page` / PostgreSQL `chunks` statuses while preserving informational warnings.

**Verdict on Storage Conservation: PASS.** Chunk-to-PostgreSQL and PostgreSQL-to-FAISS integrity are genuinely measured.

## 2. What Is NOT Currently Measured (Gap)

There is **no automated source-to-extracted conservation check** comparing the original document unit against the canonical extracted JSON:
- Missing table rows or silently dropped cells between PyMuPDF/Docling output and reconstructed tables.
- Missing headings or footnotes dropped during layout grouping.
- Missing chart axis ticks, legend labels, or small diagram text.
- Dropped numerical values (e.g., comparing regex-extracted numbers on native PDF text vs numbers present in canonical extracted JSON).

**Verdict on Source-to-Extraction Conservation: PARTIAL / NOT MEASURED.**

## 3. Feasibility of a Generic Conservation Check

A lightweight, **domain-agnostic** conservation check is feasible without heavy models:
1. For **digital PDFs** (where PyMuPDF extracts native text): compute normalized numeric-token recall (`len(source_nums ∩ extracted_nums) / len(source_nums)`) and native char-length ratio per page.
2. For **DOCX/XLSX/CSV**: compare raw `openpyxl`/`python-docx`/`csv.reader` non-empty row and cell counts directly against extracted table rows/cells.
3. Surface any `< 100%` mismatch as a **review warning** (never silently claiming complete conservation).
