# PHASE D.5 — LIVE GEMINI VALIDATION & CONTROLLED REPOSITORY CLEANUP REPORT

**Project:** Business Email & Document Intelligence System  
**Timestamp (Live Gemini Run):** `2026-12-24T17:13:37.177638+00:00`  
**Gemini Model:** `gemini-2.5-flash`

---

## 1. Live Gemini Verification Results

All 11 tests executed through the live `answer.answer_question()` pipeline (`search_hybrid` -> `expand_retrieved_context` -> `gemini-2.5-flash` -> deterministic validation & citation builder). Two transient `503 SERVICE_UNAVAILABLE` errors occurred on attempt 1/4 during the run and recovered automatically on retry; **0 tests were blocked**. No duplicate evidence IDs occurred in any test.

### Summary Table

| Test | Retrieval (`top_k` / orig pages) | Context expansion (exp chunk -> page) | Gemini answer (`confidence_status`) | Accuracy | Citations |
|---|---|---|---|---|---|
| `Q_021_022` (`ctbl_021_022_risk`) | `top_k=1` / `[21]` | `chk_239ef96f5b5f858a` -> `[22]` | `SUPPORTED` | **PASS** (Pensions + Climate change accurate) | `[21, 22]` |
| `Q_024_025` (`ctbl_024_025_risk`) | `top_k=1` / `[24]` | `chk_1c302651d2e750ea` -> `[25]` | `SUPPORTED` | **PASS** (Macroeconomic stability + CNI failure accurate) | `[24, 25]` |
| `Q_086_087` (`ctbl_086_087_pension`) | `top_k=1` / `[86]` | `chk_38867352cd266a32` -> `[87]` | `SUPPORTED` | **PASS** (Bowler 80–85/200–205; Glover 50–55/115–120 £'000) | `[86, 87]` |
| `Q_094_095` (`ctbl_094_095_sev`) | `top_k=1` / `[94]` | `chk_6b8f865be57bf3e8` -> `[95]` | `SUPPORTED` | **PASS** (Simon Hart £7,920; Mark Fletcher £4,479) | `[94, 95]` |
| `Q_196_197` (`ctbl_196_197_iuk`) | `top_k=1` / `[197]` | `chk_56980137275d2401` -> `[196]` | `PARTIALLY_SUPPORTED` | **PARTIAL** (NWF £1,640m accurate; treated Mortgage guarantees as absent under NWF) | `[196, 197]` |
| `Q_200_201` (`ctbl_200_201_t2_0`) | `top_k=1` / `[200]` | None (hit non-linked P200 table `t[0]`/`t[1]`) | `PARTIALLY_SUPPORTED` | **PARTIAL** (Debt & fixed income £5,469m accurate; P201 Total assets not reached at `top_k=1`) | `[200]` |
| `Q_220_221` (`ctbl_220_221_outturn`) | `top_k=1` / `[221]` | `chk_70d3a846971b1c82` -> `[220]` | `SUPPORTED` | **PASS** (Resource DEL/AME £34,946m; Capital AME £29,297m) | `[220, 221]` |
| `Q_A3_SINGLE` (Single P200) | `top_k=3` / `[200, 201]` | None needed | `PARTIALLY_SUPPORTED` | **PASS** (£633m in 2025, £608m in 2024; status partial due to P201 OCR warnings in `top_k=3`) | `[200]` |
| `Q_A3_CROSS_CALC` (`ctbl_200_201_t2_0`) | `top_k=1` / `[200]` | `chk_1fba16a4bea12db8` -> `[201]` | `PARTIALLY_SUPPORTED` | **PARTIAL** (Retrieved & stated £633m & £305m accurately, declined sum across Credit vs Liquidity headings) | `[200, 201]` |
| `Q_A3_UNSUPPORTED` (Mars budget) | `top_k=3` / `[51, 54, 219]` | None | `INSUFFICIENT_EVIDENCE` | **PASS** (Refused without inventing values) | `[]` |
| `Q_A3_UNIT` (P95 unit check) | `top_k=1` / `[95]` | `chk_a0cc7e3f188b4810` -> `[94]` | `SUPPORTED` | **PASS** (£16,406 in pounds £, nearest £1) | `[94, 95]` |

### Counts & Observations
- **Executed:** 11 live Gemini tests (`gemini-2.5-flash`).
- **Fully Passed:** 8 (`Q_021_022`, `Q_024_025`, `Q_086_087`, `Q_094_095`, `Q_220_221`, `Q_A3_SINGLE`, `Q_A3_UNSUPPORTED`, `Q_A3_UNIT`).
- **Partially Correct:** 3 (`Q_196_197`, `Q_200_201`, `Q_A3_CROSS_CALC`). No factually wrong or hallucinated numbers were produced (`0` incorrect).
- **Blocked:** 0.
- **API Errors:** Two transient `503 SERVICE_UNAVAILABLE` on attempt 1/4; both succeeded on retry.
- **Key Takeaways:** D4.2 cross-page context expansion (`cross_page_table_continuation`) reliably delivered the missing continuation page in 6/6 `top_k=1` hits that landed on a linked table chunk. When Page 200's `top_k=1` hit landed on a non-linked Pool Re table (`Q_200_201`), only `[200]` was retrieved (expected, since unrelated tables must not be forced together).

---

## 2. Repository Cleanup Results (`D3-01`)

- **Moved to `docs/phase-reports/` (34 files total, 0 deleted):**
  - 5 tracked historical reports moved via `git mv`: `FINAL_PROJECT_REVIEW.md`, `GITHUB_PREPARATION_REPORT.md`, `MULTI_FORMAT_IMPLEMENTATION_REPORT.md`, `PHASE1_BUGFIX_REPORT.md`, `PHASE1_FINAL_INTEGRATION_REPORT.md`.
  - 29 untracked historical phase/audit reports moved via `Move-Item`: `PHASE_C6_8..C6_24`, `PHASE_C7_0..C7_4`, `PHASE_D0..D4_2`, and `TARGETED_PAGE_QUALITY_AUDIT_REPORT.md`.
- **Deleted:** None (0 files deleted; all historical evidence preserved in `docs/phase-reports/`).
- **Retained in Root:**
  - Core application & pipeline modules (`app.py`, `main.py`, `answer.py`, `search.py`, `chunker.py`, `database.py`, `document_processor.py`, `email_processor.py`, `security.py`, `config.py`, `gemini_vision.py`, `orientation_pilot.py`, `region_assessor.py`, `matrix_geometry.py`, `validation_dashboard_helpers.py`, `verify_stage2.py`).
  - Essential root docs & config (`README.md`, `PHASE2_IMPLEMENTATION_ROADMAP.md` linked in README, `ATTACHMENT_FORMAT_SUPPORT_AUDIT.md`, `requirements.txt`, `.env.example`, `.gitignore`).
  - Root `test_phase_*.py` modules (`test_phase_c6_22_targeted_corrections.py`, `test_phase_c7_1_table_headers.py`, `test_phase_c7_3_remediation.py`, `test_phase_d1_remediation.py`) because `tests/regression/test_prior_phases.py` imports them directly.
- **Git Safety:** No `git reset --hard`, no `git clean -fd`, no commits/pushes performed, and all Phase D.1–D.4.2 changes remain intact.

---

## 3. Regression and Production Integrity Results

- **`py_compile`:** Passed across all 16 Python source/UI modules and D4/D4.2 test files.
- **`python -m unittest discover -s tests -v`:** **Ran 37 tests in 19.882s — `OK`** (0 failures, 0 errors, 0 skipped).
- **`python verify_stage2.py`:** **OVERALL RESULT: PASS**.
- **Production Storage Integrity:**
  - PostgreSQL total `chunks`: **1,460**
  - `Financial.pdf` `chunks`: **1,426**
  - FAISS `chunks.faiss` vectors (`ntotal`): **2,315**
  - Missing PG-to-FAISS mappings: **0**
  - Orphan FAISS IDs: **0**

---

## 4. Remaining Risks

- Multi-table pages where `top_k=1` selects a different table on the same page (e.g., Page 200 Pool Re) will not expand a sibling table unless `top_k` is higher (Streamlit UI uses `top_k=5`).
- Out-of-scope Phase D.3 findings (`D3-02` `/ask` question-length validation, `D3-03` MIME pre-decode size check) remain deferred per scope rules.
- Uncommitted working-tree changes remain unstaged/uncommitted until the user chooses to commit.

---

## 5. Final Verdict

**COMPLETE WITH LIMITATIONS**
