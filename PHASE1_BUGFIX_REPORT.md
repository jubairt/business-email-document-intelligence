# Phase 1 Minor Bugfix Report

**Date:** 2026-12-14  
**Source Findings:** `PHASE1_FINAL_INTEGRATION_REPORT.md` Section 6  
**Restrictions Preserved:** No Phase 2 features, no new formats, no unrelated refactoring, no commits/pushes, zero modifications to production PostgreSQL (`document_intelligence`) or FAISS (`data/vector_index/`).

---

## 1. Fixes Applied

### Fix 1 — Inline Attachment Body Duplication (`email_processor.py`)
- **Location:** `extract_email_bodies()` (`email_processor.py` line 62–64).
- **Change:** Updated the attachment skip condition from:
  ```python
  if part.get_content_disposition() == "attachment":
  ```
  to:
  ```python
  if part.get_content_disposition() == "attachment" or part.get_filename():
  ```
- **Result:** MIME parts carrying filenames with `Content-Disposition: inline` are no longer duplicated into `body["plain_text"]` / `body["html"]` while remaining properly handled as attachments by `extract_attachments()`. Normal inline `text/plain` and `text/html` body parts without filenames remain unaffected.

### Fix 2 — Streamlit Attachment & Debug Evidence Display (`app.py`)
- **Locations:** Email & Attachment Details (`app.py` lines 51–80) and Developer / Debug Evidence (`app.py` lines 140–178).
- **Changes:**
  - Unnested `atts` and `unsup` (`unsupported_attachments`) out of the `if eml_info:` guard using `if eml_info or atts or unsup:` so skipped, blocked, and rejected attachments render clearly even when email processing aborts early (`email=None`) or returns `DUPLICATE_SKIPPED`.
  - Added `_debug_loc_str(rec)` inside the optional Developer / Debug Evidence section (`citations` traceability and `Inspect Raw Retrieved Evidence`) to render `sheet: `<name>`` for XLSX worksheets and `unit: `<name>` (<section>)` for DOCX/CSV/TXT/MD units while preserving `pages: `<list>`` for PDF documents.

### Fix 3 — Scoped Stage 11 Database Validator (`database.py`)
- **Location:** `run_stage11_validation(env_path=None)` (`database.py` lines 947–1154).
- **Changes:**
  - Scoped all historical `Financial.pdf` Stage 11 expectations (`4_all_chunks_ingested`, `6_complete_content_preserved`, `7_jsonb_metadata_exact`, `8_parent_child_preserved`, `9_source_to_chunk_preserved`, `10_page_references_preserved`, `11_partial_and_needs_review_unchanged`, `13_rerun_idempotent_no_duplicates`, `14_update_selected_pages_preserves_unrelated`, `16_records_match_original_json`) to `target_doc = raw_chunks[0]["document_id"]` (`WHERE document_id = %s`).
  - Added explicit non-hardcoded global database integrity checks (`global_no_orphan_chunks`, `global_valid_chunk_fields`, `global_unrelated_docs_preserved`) verifying global consistency regardless of how many documents are ingested, without hardcoding any global chunk count.

---

## 2. Verification Results

All tests were executed after the final edits across all three modified files:

1. **Targeted Bugfix Suite (`scratch/verify_bugfixes.py`) — ALL PASSED (3/3):**
   - **Fix 1:** Normal inline `text/plain` and `text/html` body preserved; `Content-Disposition: inline; filename="inline_note.txt"` excluded from body and saved with `attached.txt` (`2` attachments).
   - **Fix 2:** Real `app.py` execution verified rendering of `evil.exe` (`BLOCKED`) when `email=None` / `DUPLICATE_SKIPPED`, plus `sheet: `EMEA_Sales``, `unit: `vendor.docx` (Audit Terms)`, and `pages: `[254]`` without leaking `pages: `[1]`` or `pages: `[2]``.
   - **Fix 3:** Isolated temporary database `test_fix3_db_val_tmp` pre-seeded with an extra CSV document (`2` chunks) + `Financial.pdf` (`1,430` Stage 10 chunks) passed `database.run_stage11_validation()` with **`22/22` checks** (`overall_pass: True`, `scoped_chunks_count: 1430`, `global_chunks_count: 1432`, `global_documents_count: 2`) and dropped the temporary DB cleanly in `finally:`.
2. **`python verify_stage2.py`:** **PASS** (`EXIT=0`).
3. **`test_multiformat.py` (isolated temp DB & FAISS):** **PASS (`25/25` checks, `EXIT=0`)**.
4. **`python -m py_compile` across all 14 project Python modules:** **PASS (`EXIT=0`)**.
5. **Production PostgreSQL & FAISS Integrity Verification:**
   - `PROD_DOCS: 4`, `PROD_CHUNKS: 1464`, `FAISS_NTOTAL: 2232`, `TMP_DBS_LEFT: []`. Production records and indexes remain untouched.
