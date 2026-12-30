# Final Remediation Changelog

**Date:** 2026-12-30  
**Final Audit Code Changes:** **None (read-only audit confirmed zero production hardcoding or blocker defects).** Working Phase 6B–6J extraction, retrieval, validation, and QA code was preserved intact.

---

## Summary of Phase 6B–6J Changes Leading to Final Baseline

| Phase | Files Modified / Added | Summary |
|---|---|---|
| **6F** | `answer.py`, `document_processor.py`, `tests/unit/test_phase6f_status_scoping.py` | Scoped `PARTIALLY_SUPPORTED` alignment downgrade to `cited_alignment_warnings` (uncited warnings remain visible in `limitations`/`warning_breakdown`). Stopped `_parse_financial_number()` from flagging multi-word descriptive statute prose containing plain years as `QUESTIONABLE_OCR_VALUE`. |
| **6G** | `answer.py`, `tests/unit/test_phase6g_label_value_consistency.py` | Required `≥2` overlapping tokens for multi-token row labels in `_validate_claim_against_evidence()` (eliminating false `"financial"` matches against `"Derivative financial liabilities"` from `"Statement of Financial Position"`) and ranked mismatch candidates by overlap ratio/count. |
| **6H** | `answer.py`, `tests/unit/test_phase6h_calculation_consistency.py` | Fixed `_try_normalize_claim_calculation()` to inherit declared table units (`£000's`, `$000`), parse `result` with `context_unit` first (fixing `"762 £000's" → None`), recognize financial difference terms, and check bounded operand pairs (`<= 6`). Added Rule 5 prompt guidance for incidental sub-differences. |
| **6I** | `answer.py`, `search.py`, `tests/unit/test_phase6i_q3_q7_fixes.py` | Added `_local_change_direction()` and `allow_decrease_abs` for explicit decrease-wording magnitude matching against strictly negative verified calcs (with explicit-`+` guard). Fixed `_parse_decimal_token()` for leading-sign-before-currency (`-£1,912m`, `-$50m`). Added generic `audit_misstatement_threshold_preferred` (`+0.0180`) in `search.py` and widened `_has_statement_scope_intent()` for misstatement/threshold queries. |
| **6J** | `answer.py`, `tests/unit/test_phase6j_q1_q6_acceptance.py` | Refined `build_grounded_qa_prompt()` Rule 3/`missing_or_unverified` (required items only) and Rule 5 (no unrequested cell-to-cell prose arithmetic or accounting-parenthesis mental math). Achieved **9/9 `SUPPORTED` + 3/3 adversarial PASS** in single live run `task-9634`. |
| **Final Audit** | 6 reports under `docs/` | Completed full repository, hardcoding, security, architecture, critical-page, PG–FAISS, and test verification audit. Zero production code changes required. |
