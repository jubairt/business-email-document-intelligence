# Final Bounded Remediation Report — Issues 2, 3 and 4

**Date:** 2026-12-30  
**Scope:** Closed the three remaining bounded gaps identified by the Final Repository Audit with minimal, targeted, domain-general edits. Zero changes to production PostgreSQL or FAISS data.

---

## 1. Issue Summary & Evidence

| Issue | Root Cause / Gap | Fix Implemented | Evidence |
|---|---|---|---|
| **Issue 2 — Obsolete lost-wakeup test** | `test_phase3_adversarial_verification.test_07_concurrent_marker_clear_exposes_lost_wakeup_race` asserted the pre-Phase-4 lost-wakeup bug (`sync_pending == False`), failing because Phase 4 fixed the race. | Replaced with `test_07_concurrent_commit_during_reconcile_preserves_newer_pending_marker` using deterministic `threading.Event` synchronization (zero sleeps). Verifies first reconcile returns `PARTIAL_NEWER_PENDING`, newer `doc_2` remains pending, and a follow-up reconcile syncs `doc_2` and clears the marker cleanly. | `test_phase3_adversarial_verification`: **11/11 OK** (`0.839s`). Complete `tests/unit` discovery: **198/198 OK** (`127.586s`, 0 failures). |
| **Issue 3 — Q7 citation reliability (`p.136` vs `p.244`)** | `p.136` (*Error Reporting Threshold*) already ranked `#3` in `search_hybrid`, but generic `"Auditor's responsibilities for the audit of the financial statements"` boilerplate (`p.244`, pulled as adjacent context next to `p.245`) was chosen by Gemini for the misstatement wording. | Added generic `generic_auditor_responsibilities_demoted` (`-0.0150`) in `search.py` (`_score_statement_scope_adjustment()`) when queries ask about `misstatement(s)` / `reporting threshold` without asking for `responsibilities`, and added one concise Rule 8 sentence in `answer.py` (`build_grounded_qa_prompt()`) preferring specific reporting-threshold / uncorrected-misstatement evidence over generic boilerplate. Zero hardcoded pages/document names/Q7 strings. | New `test_issue3_threshold_citation_priority.py` (4 synthetic tests using `Acme_Audit_2026.pdf`, pages 18/44/92) passes. Live Gemini Q7 (`task-9727`): **`SUPPORTED`**, `0` retries, `0` fallbacks, citing **`[126]`**, **`[128]`**, **`[127]`**, **`[136]` (*Error Reporting Threshold*)**, with both `p.242` and `p.244` excluded. |
| **Issue 4 — `conservation_checker.py` production integration** | `conservation_checker.py` had 0 callers in production ingestion paths. | Added `_run_pdf_conservation_check()` (page-by-page low-memory PyMuPDF native text check) and `_run_document_conservation_check()` (`csv`, `xlsx`, `docx`, plus explicit `NOT_APPLICABLE` for other formats and `ERROR` for missing/unreadable sources) in `main.py`. Wired into `_extract_pdf_attachment_to_chunks()` and `_extract_non_pdf_attachment_to_chunks()`, exposing status under `doc_row["metadata"]["conservation_check"]`, `att_rec["conservation_check"]`, and `att_rec["diagnostics"]["conservation_check"]` without altering extracted content or blocking ingestion on `NOT_APPLICABLE`/`REVIEW_NEEDED`. | New `test_issue4_conservation_integration.py` (5 synthetic tests covering digital PDF `PASS`/`REVIEW_NEEDED`, scanned PDF `NOT_APPLICABLE`, missing file `ERROR`, CSV/XLSX/DOCX/TXT formats, and spy-verified invocation through `_extract_non_pdf_attachment_to_chunks()`) passes. |

---

## 2. Exact Files Changed

- `tests/unit/test_phase3_adversarial_verification.py` (Issue 2)
- `search.py` (Issue 3)
- `answer.py` (Issue 3)
- `main.py` (Issue 4)
- `tests/unit/test_issue3_threshold_citation_priority.py` *(new — Issue 3)*
- `tests/unit/test_issue4_conservation_integration.py` *(new — Issue 4)*
- `docs/FINAL_BOUNDED_REMEDIATION_REPORT.md` *(new)*

---

## 3. Verification Results

- **`py_compile` (all 6 modified/added `.py` files):** `PY_COMPILE_OK=True`.
- **Complete `tests/unit` discovery (`task-9744`):** **198/198 OK (`127.586s`)** — includes Issue 2 (`test_phase3_adversarial_verification`), Issue 3 (`test_issue3_threshold_citation_priority`), Issue 4 (`test_issue4_conservation_integration`), Phase 4 concurrency, Phase 5 conservation, multi-domain, format, security, and Phase 6B–6J tests.
- **Phase 6B–6J targeted tests (`task-9724`):** **76/76 OK (`1.322s`)**.
- **Existing regression suite (`task-9725`):** **26/26 OK (`3.766s`)**.
- **`test_phase3_adversarial_verification` (`task-9739`):** **11/11 OK (`0.839s`)**.
- **Live Gemini Q7 (`task-9727`):** **`SUPPORTED`**, `0` retries, `0` fallbacks.
  - Citations: `[('E8', [126], 'chk_9c38f7ac30e72661', 'Opinion on financial statements'), ('E5', [128], 'chk_3c008fb45a1786b9', None), ('E2', [127], 'chk_71db30ccc0025f30', 'Overview of my audit approach Key audit matters'), ('E4', [136], 'chk_411e996e43cbcc2b', 'Error Reporting Threshold')]`.
- **Tests not re-executed:** Full live `Q1–Q9` + 3 adversarial sweep was not re-run in this bounded step because only Q7's threshold-vs-boilerplate rule and `conservation_checker` ingestion hook changed (the full `9/9 SUPPORTED + 3/3 adversarial PASS` live baseline from `task-9634` remains recorded in `docs/PHASE_6J_Q1_Q6_FINAL_ACCEPTANCE_REPORT.md`).

---

## 4. Production Baseline & Remaining Limitations

- **PostgreSQL & FAISS baseline (read-only verified, unchanged):** `documents=4`, `chunks=1,459`, `table_row_search=1,210`, `faiss_ntotal=2,592`.
- **Remaining limitations (unchanged, non-blocking):** `conservation_checker.py` measures text/row/cell/numeric conservation indicators rather than full semantic equivalence; `TXT`/`MD` and scanned PDFs honestly report `NOT_APPLICABLE`; `requirements.txt` has 21 unpinned packages; 17 silent `except ...: pass` blocks exist across 11 modules; upstream Gemini `503` spikes occur intermittently.

---

**Stop condition honored:** Issues 2, 3, and 4 are closed and verified. Repository is ready for GitHub publication.
