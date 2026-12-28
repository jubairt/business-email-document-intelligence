# PHASE D.4.1 — INDEPENDENT REMEDIATION VERIFICATION REPORT

**Project:** Business Email & Document Intelligence System  
**Mode:** Strictly Read-Only Independent Adversarial Verification  
**Target:** Phase D.4 Remediation (`PHASE_D4_SELECTED_FINDINGS_REMEDIATION.md`) covering `D3-04`, `D3-05`, `D3-06`, and `D3-07`

---

## A. Executive Verdict

**VERIFIED WITH LIMITATIONS**

All four Phase D.4 remediation targets (`D3-04`, `D3-05`, `D3-06`, `D3-07`) are genuinely implemented, the 61-chunk PostgreSQL update is mathematically verified against the pre-update backup (`CONTENT_DIFFS=[]`, `SAME_CHUNK_IDS=True`, `16` relationship updates), production PostgreSQL (`1,460` total chunks, `1,426` `Financial.pdf` chunks) and FAISS (`2,315` vectors) show zero orphans or missing mappings, and all `31` `unittest` tests, `verify_stage2.py`, and `py_compile` pass.

Three limitations/minor defects were identified during independent adversarial testing (left untouched per strict read-only rules):
1. **D3-06 (`region_assessor.py` & `document_processor.py` CLI):** Setting `DEFAULT_PDF_PATH = None` in `region_assessor.py:25` causes `inspect_pdf_page_geometry(None, 1)` (`Path(pdf_path).exists()`) to raise `TypeError` when `assess_page()` is called with default `pdf_path`; and `document_processor.py:4033` reads `getattr(args, "pdf", None)` without registering `--pdf` in `ArgumentParser` (`lines 3963–3971`).
2. **D3-07 (`search.expand_retrieved_context`):** `search_hybrid` retrieves linked continuation pages directly (e.g. pages 196 and 197 ranked #1 and #2), and PostgreSQL `relationships` stores `continued_table_group_id` accurately, but `expand_retrieved_context()` on a `top_k=1` hit (`chk_56980137275d2401`, page 196) expanded only same-page context (`chk_b879bcf3731d29ec`) rather than automatically pulling in page 197 (`chk_fc480a1a74d87c98`).
3. **Test scope:** Live Gemini API answer quality and real malware detection are not exercised by the automated `unittest` suite (which uses mocks/simulated Defender cases), and `test_d3_07_cross_page_table_links_and_non_links` runs a read-only `SELECT` against production PostgreSQL.

---

## B. D3-04 Verification (`README.md` & `.gitignore`)

- **Documented files & directories:** Verified on disk (`True` for all 24 documented entries: `app.py`, `pages/1_Page_Level_Validation.py`, `validation_dashboard_helpers.py`, `main.py`, `config.py`, `email_processor.py`, `security.py`, `document_processor.py`, `orientation_pilot.py`, `region_assessor.py`, `gemini_vision.py`, `matrix_geometry.py`, `chunker.py`, `database.py`, `search.py`, `answer.py`, `tests`, `verify_stage2.py`, `requirements.txt`, `.env.example`, `.gitignore`, `architecture/ARCHITECTURE_DECISIONS.md`, `architecture/architecture_qa.md`, `PHASE2_IMPLEMENTATION_ROADMAP.md`).
- **Runtime Vision & entry points:** `README.md` Section 15 matches `main.py:489–505, 759–765` (`enable_runtime_vision` default `False`, `max_vision_calls_per_doc` default `5`, `matrix_geometry.py` refinement).
- **Testing commands:** `python -m unittest discover -s tests -v` and `python verify_stage2.py` both run and pass as documented.
- **`.gitignore`:** Contains 8 non-empty, non-comment rules (`['.env', '__pycache__/', '*.py[cod]', '.venv/', 'venv/', 'data/', '*.log']`) with **0 duplicates** and all essential secret/cache/data/log rules preserved.

---

## C. D3-05 Verification (All 19 Exception Handlers)

Independent AST scan across all 10 modules found **16** remaining `except ...: pass` blocks and confirmed the **3** reported fixes no longer use `pass`:

| # | File & Line | Current Behaviour | D4 Action | Independent Verdict | Evidence |
|---|---|---|---|---|---|
| 1 | `chunker.py:75` | `except OSError: pass` on `.tmp` unlink in `finally` | Retained | ACCEPTABLE INTENTIONAL IGNORE | Best-effort temp cleanup after atomic replace |
| 2 | `chunker.py:97` | Logs `Warning: offline WordPiece tokenizer unavailable... ({type(exc).__name__}).` | Fixed | VERIFIED CORRECT | No secrets exposed; falls back to word count |
| 3 | `config.py:104` | `except Exception: pass` around `urlparse` before regex DSN redaction | Retained | ACCEPTABLE INTENTIONAL IGNORE | Followed immediately by regex redaction fallback (`config.py:106`) |
| 4 | `database.py:1174` | `except Exception: pass` around deliberate `NULL chunk_id` insert | Retained | ACCEPTABLE INTENTIONAL IGNORE | Deliberate rollback verification test (`database.py:1172–1175`) |
| 5 | `document_processor.py:218` | `except Exception: pass` returning `None` on Windows memory probe | Retained | ACCEPTABLE INTENTIONAL IGNORE | Optional telemetry (`PeakWorkingSetSize`) |
| 6 | `document_processor.py:1442` | `except OSError: pass` on `.tmp` unlink | Retained | ACCEPTABLE INTENTIONAL IGNORE | Best-effort temp cleanup |
| 7 | `document_processor.py:2161` | Prints `Warning: failed to load cached Docling page {page_num} ({type(exc).__name__}); re-extracting.` | Fixed | VERIFIED CORRECT | No secrets exposed; safely falls back to re-extraction |
| 8 | `document_processor.py:3473` | `except Exception: pass` on `wb.close()` in `finally`/cleanup | Retained | ACCEPTABLE INTENTIONAL IGNORE | Workbook close cleanup |
| 9 | `document_processor.py:3534` | `except Exception: pass` on `wb.close()` in `finally`/cleanup | Retained | ACCEPTABLE INTENTIONAL IGNORE | Workbook close cleanup |
| 10 | `gemini_vision.py:358` | `except OSError: pass` on `.tmp` unlink | Retained | ACCEPTABLE INTENTIONAL IGNORE | Best-effort temp cleanup |
| 11 | `main.py:801` | Prints `Warning: matrix orientation check skipped on page {pg}: {orient_err}` | Fixed | VERIFIED CORRECT | No secrets exposed; preserves matrix processing |
| 12 | `orientation_pilot.py:61` | `except OSError: pass` on `.tmp` unlink | Retained | ACCEPTABLE INTENTIONAL IGNORE | Best-effort temp cleanup |
| 13 | `region_assessor.py:64` | `except OSError: pass` on `.tmp` unlink | Retained | ACCEPTABLE INTENTIONAL IGNORE | Best-effort temp cleanup |
| 14 | `search.py:144` | `except OSError: pass` on `.tmp` unlink | Retained | ACCEPTABLE INTENTIONAL IGNORE | Best-effort temp cleanup |
| 15 | `search.py:1263` | `except Exception: pass` in date parser before next format | Retained | ACCEPTABLE INTENTIONAL IGNORE | Multi-format date parse fallback |
| 16 | `search.py:1332` | `except Exception: pass` in timestamp parser | Retained | ACCEPTABLE INTENTIONAL IGNORE | Multi-format timestamp parse fallback |
| 17 | `search.py:1346` | `except Exception: pass` in timestamp parser | Retained | ACCEPTABLE INTENTIONAL IGNORE | Multi-format timestamp parse fallback |
| 18 | `search.py:2775` | `except (TypeError, ValueError): pass` on `int(pg_val)` | Retained | ACCEPTABLE INTENTIONAL IGNORE | Non-integer page guard in filter helper |
| 19 | `security.py:51` | `except Exception: pass` on optional Defender version string | Retained | ACCEPTABLE INTENTIONAL IGNORE | Optional version metadata; `exe` path still returned |

---

## D. D3-06 Verification (Generic Path & `Financial.pdf` Search)

Repository-wide search across `*.py` and `pages/*.py` for `Financial.pdf` and `DEFAULT_PDF_PATH`:
- **`region_assessor.py`:** `DEFAULT_PDF_PATH = None` (`line 25`); docstring at `line 1007` mentions `Financial.pdf` only to state no defaults exist. **Incomplete guard:** `inspect_pdf_page_geometry(pdf_path, page_num)` (`line 85`) runs `Path(pdf_path).exists()` without checking `if not pdf_path:`, raising `TypeError` when called with `DEFAULT_PDF_PATH` (`None`).
- **`document_processor.py`:** `run_stage6_safety_tests(pdf_path=None)` (`lines 2372–2375`) safely skips when `pdf_path` is `None`. **Incomplete CLI wiring:** `lines 4032–4035` check `getattr(args, "pdf", None)` and exit with `"Please pass --pdf <path-to-pdf> for batch extraction."`, but `--pdf` is not registered on `argparse.ArgumentParser` (`lines 3963–3971`).
- **`security.py`:** `__main__` (`lines 242, 278–280`) accepts `sys.argv[1]` or creates a temporary `.txt` file; zero `Financial.pdf` references remain.
- **`database.py`:** `lines 981, 1012` remain scoped inside the explicit `run_stage11_validation` utility.
- **`verify_stage2.py`:** `line 44` references `Financial.pdf` as an intentional Stage 2 fixture verification script.

---

## E. D3-07 Verification (11 vs 12 Pairs, PDF Evidence & PG Relationships)

### Original 11 vs 12 Candidates Reconciliation
`PHASE_D3_CLAUDE_INDEPENDENT_ADVERSARIAL_REVIEW.md` (`line 26`) states `11 consecutive multi-page table pairs` while listing 9 items where two are multi-page ranges:
- `24-25` (1), `86-87` (1), `94-95` (1), `151-153` (`151-152`, `152-153` = 2), `156-159` (`156-157`, `157-158`, `158-159` = 3), `161-162` (1), `196-197` (1), `220-221` (1), `250-251` (1) → **12 consecutive pairs**.

### Pair-by-Pair Independent Verification (PDF + Canonical JSON + PostgreSQL)

| Pair | PDF / Extracted Table Evidence | PG `continued_table_group_id` | Verdict |
|---|---|---|---|
| **24–25** | P24 `t[0]` & P25 `t[0]` share `['Risk', 'Description', 'Mitigations']` (CNI risks) | `ctbl_024_025_risk` (`chk_bcc1b871c533dbcb` ↔ `chk_1c302651d2e750ea`) | VERIFIED GENUINE |
| **86–87** | P86 `t[1]` & P87 `t[0]` share `["£'000", 'Accrued pension...', ...]` | `ctbl_086_087_pension` (`chk_22a84ae7e7ee2f53` ↔ `chk_38867352cd266a32`) | VERIFIED GENUINE |
| **94–95** | P94 `t[0]` & P95 `t[0]` share severance headers (`£56` / `£ (footnote 56)`, 2024-25/2023-24 Severance) | `ctbl_094_095_sev` (`chk_01218cff9435c9af`, `chk_a0cc7e3f188b4810` ↔ `chk_6b8f865be57bf3e8`, `chk_e3ee747cb85d1759`) | VERIFIED GENUINE |
| **196–197** | P196 `t[0]` & P197 `t[0]` share `['Project', 'Description', 'Maximum exposure £m94...']` | `ctbl_196_197_iuk` (`chk_56980137275d2401` ↔ `chk_fc480a1a74d87c98`) | VERIFIED GENUINE |
| **220–221** | P220 `t[0]` & P221 `t[0]` share `['In £m', 'Outturn Budget.2020-21'..'2025-26']` | `ctbl_220_221_outturn` (`3` chunks on P220 ↔ `3` chunks on P221) | VERIFIED GENUINE |
| 151–152 | P151 ends `Net comprehensive expenditure`; P152 `t[0]` is SoFP (`Total taxpayers' equity`) | None | VERIFIED SEPARATE |
| 152–153 | P152 `t[1]` ends `Net comprehensive expenditure`; P153 `t[0]` is Core SoFP | None | VERIFIED SEPARATE |
| 156–157 | P156 ends `Total (286)` (Note 3); P157 `t[0]`/`t[1]` are separate notes ending `Total` | None | VERIFIED SEPARATE |
| 157–158 | P157 `t[1]` ends `Total 8`; P158 `t[0]` is next note ending `Total 2,070` | None | VERIFIED SEPARATE |
| 158–159 | P158 ends `Total 2,070`; P159 `t[0]` ends `Total receivables 3,810` | None | VERIFIED SEPARATE |
| 161–162 | P161 ends `Total 6,129`; P162 `t[0]` ends `Total Payables 7,351` | None | VERIFIED SEPARATE |
| 250–251 | P250 `t[1]` ends `Total 172`; P251 `t[0]` ends `Total 15` (Consolidated Fund) | None | VERIFIED SEPARATE |
| **21–22** *(existing)* | P21 `t[0]` ↔ P22 `t[0]` (`['Risk', 'Description', 'Mitigations']`) | `ctbl_021_022_risk` (`chk_9a417bbe79bb3760` ↔ `chk_239ef96f5b5f858a`) | VERIFIED INTACT |
| **200–201** *(existing)* | P200 `t[2]` ↔ P201 `t[0]` (`In £m`, `At 31 March 2025`, `At 31 March 2024`) | `ctbl_200_201_t2_0` (`chk_37adfd585cbc44aa` ↔ `chk_1fba16a4bea12db8`) | VERIFIED INTACT |

**Retrieval check:** `search.search_hybrid("Uliving Gloucestershire guarantee maximum exposure", top_k=3)` returned `chk_56980137275d2401` (`[196]`, `0.032787`) and `chk_fc480a1a74d87c98` (`[197]`, `0.032258`) as top-2. However, `search.expand_retrieved_context()` on `top_k=1` (`[196]`) expanded only `chk_b879bcf3731d29ec` (`[196]`) without auto-fetching `[197]`.

---

## F. 61-Chunk Update Verification

Compared live PostgreSQL `chunks` on the 10 target pages (`24, 25, 86, 87, 94, 95, 196, 197, 220, 221`) directly against the pre-update snapshot (`scratch/d4_backup/pg_chunks_backup.json`):
- **Total chunks on 10 pages:** `61` (backup `61`, live `61`: `{24: 6, 25: 10, 86: 6, 87: 6, 94: 5, 95: 6, 196: 5, 197: 4, 220: 6, 221: 7}`).
- **Chunk IDs preserved:** `SAME_CHUNK_IDS = True` (`61/61` exact match).
- **Content unchanged:** `CONTENT_DIFFS = []` (`0` content changes).
- **Relationship metadata diffs:** Exactly `16` table chunks updated (`chk_01218cff9435c9af`, `chk_0c7d732ab22b91ce`, `chk_1c302651d2e750ea`, `chk_22a84ae7e7ee2f53`, `chk_38867352cd266a32`, `chk_56980137275d2401`, `chk_65bbe1956a80957a`, `chk_6b8f865be57bf3e8`, `chk_70d3a846971b1c82`, `chk_a0cc7e3f188b4810`, `chk_b0ced16b7ca352b6`, `chk_b7529d00db25bafc`, `chk_bcc1b871c533dbcb`, `chk_c1194b43f1a479f6`, `chk_e3ee747cb85d1759`, `chk_fc480a1a74d87c98`).
- **FAISS mapping:** `61/61` target-page chunks are present in `data/vector_index/faiss_mapping.json` (`chunks` & `vectors`).

---

## G. Production Storage Integrity (Read-Only)

| Metric | D4 Reported | D4.1 Independent Read-Only Check | Match |
|---|---:|---:|---|
| Total PostgreSQL `chunks` (`DISTINCT`) | 1,460 | **1,460** (`1,460` distinct) | YES |
| `Financial.pdf` (`fe89016601a8cee2`) `chunks` | 1,426 | **1,426** (`1,426` distinct) | YES |
| FAISS `chunks.faiss` `ntotal` / `id_map` | 2,315 | **2,315** (`2,315` in `faiss_mapping.json['vectors']`) | YES |
| Missing PG-to-FAISS mappings | 0 | **0** (`1,460` PG IDs = `1,460` `chunks` map keys) | YES |
| Orphan FAISS IDs / vector chunk IDs | 0 | **0** (`FAISS_VS_MAP_DIFF = 0`, `ORPHAN_VEC_CIDS = 0`) | YES |
| Storage Integrity (`pg` / `content` / `faiss`) | VERIFIED / VERIFIED / VERIFIED | **VERIFIED / VERIFIED / VERIFIED** | YES |

---

## H. Test Results (Re-run Read-Only in D4.1)

- **`py_compile`:** Passed across `app.py`, `chunker.py`, `config.py`, `database.py`, `document_processor.py`, `email_processor.py`, `gemini_vision.py`, `main.py`, `matrix_geometry.py`, `orientation_pilot.py`, `region_assessor.py`, `search.py`, `security.py`, `validation_dashboard_helpers.py`, `pages/1_Page_Level_Validation.py`, and `tests/unit/test_phase_d4_selected_fixes.py`.
- **`python -m unittest discover -s tests -v`:** **Ran 31 tests in 6.548s — `OK`** (0 failures, 0 errors, 0 skipped).
  - Integration tests (`TestIsolatedPgFaissE2E`) use isolated temp DB/FAISS; `TestAnswerAndRetrievalUnit` & `TestPhaseD1Remediation` mock Gemini/Defender; `test_d3_07_cross_page_table_links_and_non_links` runs a read-only `SELECT` on production PG.
- **`python verify_stage2.py`:** **OVERALL RESULT: PASS** (Email metadata, body extraction, PDF extraction, byte-for-byte match, SHA-256 match, missing email handling).

---

## I. Execution-History Review

1. **First `unittest` failure (`task-7169`, 1 fail / 3 errors):** Caused by newly authored assertions in `test_phase_d4_selected_fixes.py` (checking `pages/1_Page_Level_Validation.py` instead of `1_Page_Level_Validation.py`, patching non-existent `_WORDPIECE_TOKENIZER` instead of `_TOKENIZER_CACHE`, querying `source_page` instead of `page_numbers`, and `run_stage6_safety_tests(pdf_path=None)` hitting `calculate_sha256(None)`). All 27 pre-existing tests passed. Fixed in `document_processor.py` and `test_phase_d4_selected_fixes.py`.
2. **Second `test_phase_d4_selected_fixes.py` run (`task-7190`, 1 fail):** `test_d3_06` matched the word `Financial.pdf` inside `region_assessor.py:1007`'s docstring (`"without Financial.pdf defaults."`). Updated test to check quoted string literals; subsequently passed.
3. **Combined verification run (`task-7197`, exit code 1):** `py_compile`, `unittest` (`31/31 OK`), and `verify_stage2.py` (`PASS`) all succeeded; the exit code 1 came from the inline check calling `search.load_faiss_index()` (which does not exist) instead of `faiss.read_index(...)`. Subsequent read-only `PROD_CHECK` (`faiss.read_index`) exited `0`.

---

## J. Remaining Risks

1. **Minor D3-06 bugs (confirmed):** `region_assessor.inspect_pdf_page_geometry(None, 1)` raises `TypeError` when `DEFAULT_PDF_PATH` (`None`) is used; `document_processor.py` lacks `parser.add_argument("--pdf", ...)` for its `--pdf` check.
2. **Cross-page expansion gap (confirmed):** `search.expand_retrieved_context()` does not automatically fetch sibling pages linked via `continued_table_group_id` when only one page is in `top_k`.
3. **Out-of-scope D3 items (intentionally deferred):** `D3-01` (repo clutter), `D3-02` (`/ask` question length), `D3-03` (MIME pre-decode size check).

---

## K. Final Changed-File Check

This Phase D.4.1 audit ran strictly read-only: no source files, `README.md`, `.gitignore`, extracted JSON artifacts, PostgreSQL records, or FAISS index files were modified during D4.1. Only this report (`PHASE_D4_1_INDEPENDENT_VERIFICATION_REPORT.md`) was created.
