# Final Regression and Acceptance Report

**Date:** 2026-12-30  
**Production data policy:** Strictly read-only throughout the final audit. Zero writes to PostgreSQL or FAISS.

---

## 1. Automated Test Results

| Suite | Result | Duration | Notes |
|---|---|---:|---|
| **Phase 6B–6J targeted tests** (`task-9663`) | **76/76 PASS** | `0.939s` | All Phase 6B–6J fixes verified |
| **Full regression suite** (`tests/regression`, `task-9664`) | **26/26 PASS** | `2.526s` | Zero regressions |
| **Multi-domain / format / security / concurrency / conservation** (`task-9665`) | **58/58 PASS** | `77.516s` | Unseen generalisation, DOCX/XLSX/CSV/TXT, EML/security, Phase 4 concurrency, Phase 5 conservation, status precedence |
| **Complete `tests/unit` discovery** (`task-9666`) | **188/189 PASS** | `99.577s` | Sole failure is historical `test_phase3_adversarial_verification.test_07_concurrent_marker_clear_exposes_lost_wakeup_race`, whose assertion message reads: `"If this fails, the lost-wakeup race has been fixed (good!)."` |

## 2. Definitive Single-Run Live Gemini 2.5 Flash Acceptance (`task-9634`, unmodified code)

No production Python code was modified after `task-9634`, so its results remain 100% current for the code on disk (`phase6_live_results.json`, `3m13s`, exit code `0`):

| Query | Status | Time | Citations | Verified `Decimal` Calculations | Conflicts / Rej Claims / Rej Calcs |
|---|---|---:|---|---|---|
| **Q1** | **`SUPPORTED`** | `34.21s` | `[[1]]` | — | `0 / 0 / 0` |
| **Q2** | **`SUPPORTED`** | `20.55s` | `[[7], [18]]` | — | `0 / 0 / 0` |
| **Q3** | **`SUPPORTED`** | `17.53s` | `[[143], [143]]` | `£36,533m - £38,445m = -£1,912m`; `-4.97%` | `0 / 0 / 0` |
| **Q4** | **`SUPPORTED`** | `17.73s` | `[[144], [144], [144], [144]]` | `£28,873m + -£181,784m + -£10,559m = -£163,470m` | `0 / 0 / 0` |
| **Q5** | **`SUPPORTED`** | `15.69s` | `[[49], [144]]` | `£28.9bn - £28.873bn = £0.027bn`; `£30.2bn - £30.169bn = £0.031bn` | `0 / 0 / 0` |
| **Q6** | **`SUPPORTED`** | `19.84s` | `[[109]]` | exact table + dashes `–` (`cited_align=0`, `align=12` uncited) | `0 / 0 / 0` |
| **Q7** | **`SUPPORTED`** | `9.99s` | `[[126], [126], [128], [127], [244]]` | main Group opinion + both KAMs; `p.242` excluded | `0 / 0 / 0` |
| **Q8** | **`SUPPORTED`** | `4.37s` | `[[254]]` | — | `0 / 0 / 0` |
| **Q9** | **`SUPPORTED`** | `9.17s` | `[[1]]` | — | `0 / 0 / 0` |
| **ADV_UNSUPPORTED** | **`INSUFFICIENT_EVIDENCE`** | `12.25s` | `[]` | proper refusal | `2 / 0 / 0` |
| **ADV_AUDIT_MISSTATEMENT** | **`SUPPORTED`** | `7.12s` | `[[134]]` | risk ≠ confirmed misstatement | `0 / 0 / 0` |
| **ADV_APPROVAL** | **`SUPPORTED`** | `16.18s` | `[[1]]` *(1× `503` retry)* | explicitly not approved | `0 / 0 / 0` |

## 3. Critical 16 PDF Pages in PostgreSQL (`fe89016601a8cee2`)

All 16 critical pages are present (`Missing pages: []`):

- **`COMPLETE` (14/16):** `p.17` (1 chunk), `p.18` (3), `p.22` (4), `p.49` (3), `p.51` (4), `p.56` (5), `p.76` (1), `p.109` (3), `p.126` (5), `p.128` (7), `p.183` (1), `p.200` (7), `p.201` (7), `p.254` (1).
- **`NEEDS_REVIEW` (2/16, genuine upstream OCR caveats — not suppressed):** `p.143` (4 chunks; row 17 OCR `(68)` vs PDF `(89)`), `p.144` (7 chunks; non-target OCR cells like `(OL)`).

## 4. PostgreSQL & FAISS Integrity Counts

- **PostgreSQL `documents`:** `4`
- **PostgreSQL `chunks`:** `1,459`
- **PostgreSQL `table_row_search`:** `1,210`
- **FAISS `data/vector_index/chunks.faiss`:** `ntotal = 2,592`, `dim = 384`
- **`faiss_mapping.json` keys:** `['index_version', 'strategy_signature', 'updated_at', 'chunks', 'vectors']`

All counts match the pre-audit Phase 6J baseline with zero unexpected mutations.
