# Test Coverage and Validation Report

**Audit Date:** 2026-12-29

## 1. Test Execution Summary (All Verified in This Audit)

| Suite / Command | Tests | Result | Duration |
|---|---|---|---|
| `python -m unittest discover -s tests/unit -p "test_*.py"` | 72 | **OK (72/72 passed)** | 76.73s (3m19s incl. cold import) |
| `python -m unittest discover -s tests/regression -p "test_*.py"` | 26 | **OK (26/26 passed)** | 1.97s |
| `pytest tests/integration/test_table_row_disambiguation.py tests/integration/test_table_row_hybrid_retrieval.py -v` | 5 | **5 passed** | 129.30s |
| `python -m unittest tests.unit.test_adversarial_audit_fixes -v` *(new)* | 5 | **OK (5/5 passed)** | 0.045s |
| **Total executed** | **108** | **108/108 passed** | — |

*(Note: `test_adversarial_audit_fixes.py` initially errored on one test because it called `answer.build_evidence_bundle` instead of `answer.prepare_evidence_bundle`; fixed and re-run cleanly 5/5 OK.)*

## 2. Module Coverage Matrix

| Module | Unit Tests | Integration / Regression | Key Gap |
|---|---|---|---|
| `email_processor.py` | Good (`test_eml_and_security.py`, `test_adversarial_audit_fixes.py`) | Moderate | No huge nested multipart fuzzing |
| `security.py` | Good (`test_eml_and_security.py`, `test_adversarial_audit_fixes.py`) | Mocked CLI paths | Real malware EICAR test not run in CI |
| `document_processor.py` | Moderate (`test_formats_and_chunking.py`, `test_multicolumn_and_table_recovery.py`) | Strong on `Financial.pdf` | Limited non-financial PDF diversity |
| `chunker.py` / `structured_formatter.py` | Good (`test_structured_formatter.py`, `test_formats_and_chunking.py`) | Good | No property-based chunk-boundary loss test |
| `database.py` | Limited (mostly mocked) | Strong via isolated E2E script | Concurrent-write and pool tests absent |
| `search.py` | Good (`test_answer_and_retrieval_unit.py`, `test_adversarial_audit_fixes.py`) | Strong (`test_table_row_hybrid_retrieval.py`) | No `'simple'` FTS SKU benchmark |
| `answer.py` | Good (`test_answer_and_retrieval_unit.py`, `test_invoice_confidence_scoping.py`, `test_adversarial_audit_fixes.py`) | Live Gemini not re-run in this audit | Live LLM adversarial prompt-injection eval absent |
| `validation_dashboard_helpers.py` | Good (`test_validation_status_precedence.py`) | UI verified in prior phase | — |
| `app.py` / FastAPI `/ask` | Minimal | Not exercised end-to-end here | No HTTP contract test suite for `/ask` |

## 3. Production Data Safety Verification

Read-only check confirmed production stores remained untouched:
- PostgreSQL: `documents = 4`, `chunks = 1,459`, `table_row_search = 1,210`
- FAISS: `chunks.faiss ntotal = 2,592`

## 4. Validation Limitations

- Live Gemini API calls were **not** executed during this audit to avoid quota consumption and external nondeterminism; prompt-injection delimiter escaping and domain-neutral prompt wording were verified deterministically.
- `tests/integration/test_isolated_pg_faiss_e2e.py` and other DB-connected integration tests were not re-run automatically here to keep the audit strictly non-destructive against production infrastructure.
- Passing 108/108 tests does **not** prove universal generalisation across untested business domains (HR, Legal, Healthcare, Education, Operations).
