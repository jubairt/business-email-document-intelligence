# Remediation Changelog

**Audit Date:** 2026-12-29

All changes were narrowly scoped, verified against regression tests, and kept strictly isolated from production PostgreSQL, canonical datasets, and FAISS.

## Summary of Modified Files

| File | Change | Reason / Finding ID |
|---|---|---|
| `answer.py` | Escaped `<<<EVIDENCE_CONTENT>>>` / `<<<END_EVIDENCE_CONTENT>>>` delimiter variants inside untrusted chunk content before wrapping. | **AUD-01 / SEC-01** (HIGH): Prevent prompt-injection delimiter breakout. |
| `answer.py` | Generalized `build_grounded_qa_prompt()` rule 4 from UK-only wording (`£000's`, `Voted vs Non-Voted vs Total`, `£bn`/`£m`) to currency- and domain-neutral wording. | **AUD-06** (MEDIUM): Remove domain bias in generic prompt. |
| `security.py` | Added `import os` and switched `get_defender_version()` to pass `exe` via `$env:DIS_DEFENDER_EXE` instead of interpolating into a single-quoted PowerShell command. | **AUD-05 / SEC-04** (MEDIUM): Eliminate PowerShell quoting injection vector. |
| `email_processor.py` | Added `MAX_OOXML_UNCOMPRESSED_BYTES = 200 MB` and `MAX_OOXML_COMPRESSION_RATIO = 100` checks inside `_validate_attachment_signature()`. | **AUD-03 / SEC-03** (HIGH): Block OOXML ZIP-bomb payloads before parsing. |
| `main.py` | Added `DEFAULT_MAX_EML_BYTES = 100 MB` guard inside `process_uploaded_email_bytes()`, returning a structured `FAILED` result when exceeded. | **AUD-02 / SEC-02** (HIGH): Prevent unbounded `.eml` upload disk/memory exhaustion. |
| `search.py` | Generalized `build_query_expansion_prompt()` rule 2 by removing `TB(SC) -> Treasury Board Subcommittee` and using standard cross-domain business/financial examples. | **AUD-06** (MEDIUM): Remove HMT-specific acronym example from generic prompt. |
| `tests/unit/test_adversarial_audit_fixes.py` | Added 5 regression tests covering all remediated security and prompt-generalisation findings. | Verify fixes and prevent regressions. |

## Explicitly Preserved / Unchanged

- Production PostgreSQL (`documents=4`, `chunks=1,459`, `table_row_search=1,210`) — **untouched**.
- Production FAISS index (`chunks.faiss ntotal=2,592`) — **untouched**.
- Canonical dataset JSON files — **untouched**.
- Windows Defender fail-closed scanning architecture (`MpCmdRun.exe`) — **preserved**.
- Prior uncommitted changes (`chunker.py`, `pages/1_Page_Level_Validation.py`, `validation_dashboard_helpers.py`, `structured_formatter.py`, `tests/unit/test_structured_formatter.py`, `tests/unit/test_validation_status_precedence.py`) — **preserved**.
