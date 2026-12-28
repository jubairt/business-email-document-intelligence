# PHASE D.7.4 — FAISS RECONCILIATION & PAGE-183 PROMOTION READINESS REPORT

**Project:** Business Email & Document Intelligence System  
**Target:** `Financial.pdf` — Printed Page 182 / Physical PDF Page 183  
**Mode:** Strictly Read-Only Investigation & Readiness Assessment  

---

## 1. Explanation of the 47-Vector Discrepancy (`2,325` → `2,372`)

`chunks.faiss` (`IndexIDMap2(IndexFlatIP)`, dimension `384`, strategy `stage12_v1|sentence-transformers/all-MiniLM-L6-v2|384|240`) intentionally stores **multiple 240-token overlapping window vectors per chunk** (`total_windows`) whenever a chunk exceeds 240 WordPiece tokens (e.g., `chk_92dd29b4b5f26366` has `4,698` WordPiece tokens → `38` windows).

Inspecting `faiss_mapping.json` (`updated_at: 2026-12-25T18:39:34.915861+00:00`) shows the exact origin of the `2,315` → `2,325` → `2,372` progression:
- **`2026-12-25T18:28:35Z`:** 3 chunks on **Page 49** (`chk_098f2f8bede0b518`, `chk_9c712af833d01f6d`, `chk_a5a120cdb83ce363`) were incrementally re-indexed (`1 + 15 + 1 = 17` windows).
- **`2026-12-25T18:39:25Z`:** 4 chunks on **Pages 56, 65, 76, 240** (`chk_e15e51ec3a4489e4`, `chk_43216842e1aa0d5b`, `chk_4efe043cd0e80ce0`, `chk_bc294ea24a7c4c81`) were incrementally re-indexed (`30 + 10 + 14 + 22 = 76` windows).
- These incremental diagram/visual updates replaced prior smaller chunks/vectors, resulting in the net `+10` (`2,325`) and `+47` (`2,372`) vector count while PostgreSQL remained at `1,460` chunks.

---

## 2. PostgreSQL-to-FAISS Mapping Reconciliation

| Metric | Value | Consistency Check |
|---|---:|---|
| PostgreSQL total `chunks` | `1,460` | Baseline exact |
| `Financial.pdf` (`fe89016601a8cee2`) `chunks` | `1,426` | Baseline exact |
| `faiss_mapping.json['chunks']` | `1,460` | `PG - MAP = 0`, `MAP - PG = 0` |
| `chunks.faiss` `ntotal` / `id_map` | `2,372` | Exact match |
| `faiss_mapping.json['vectors']` | `2,372` | `FAISS_IDS ^ MAP_VECS = 0` |
| `SUM(total_windows)` / `SUM(vector_ids)` | `2,372` / `2,372` | 100% window-to-vector match |
| Vectors by `document_id` | `fe89016601a8cee2`: 2,337; `8f5ca51854ac3d9b`: 27; `a65dec29efd26656`: 6; `5b054024e2178b9f`: 2 | Sum = `2,372` |

---

## 3. Duplicate & Stale Vector Findings

- **`VEC_CIDS_NOT_IN_PG`:** `0`
- **`DUPLICATE_WINDOW_IDS`:** `0`
- **`FAISS_IDS_MINUS_MAP` / `MAP_MINUS_FAISS_IDS`:** `0` / `0`
- **Conclusion:** Zero stale, orphan, or duplicate vectors exist in `chunks.faiss`.

---

## 4. Page-183 Promotion Plan (Not Yet Executed)

Current production chunks on physical page 183 (`fe89016601a8cee2`):
1. `chk_b92150727e024950` (`table/table_full`, `wp=384`, 2 FAISS vectors: `[5837445483057237612, 9156304948718187952]`) — the collapsed `1×1` table chunk.
2. `chk_92dd29b4b5f26366` (`visual/chart_group`, `wp=4698`, 38 FAISS vectors) — verified timeline/legend visual chunk.

When D.7.2's staging `tables_data` (`document_id='fe89016601a8cee2'`, `physical_page_number=183`) is chunked via `chunker.chunk_single_page()`:
- **`chk_b92150727e024950`** is **updated in-place** (deterministic ID match!) with Table 0 Part 1/2.
- **3 new structured chunks** are inserted:
  - `chk_7acba52bf26d4c2d` (`table_row_group`, Table 0 Part 2/2)
  - `chk_318f1c087668a300` (`table_full`, `SoFP Totals`)
  - `chk_133590069434eeb7` (`table_full`, `Quantified Contingent assets and liabilities`)
- **`chk_92dd29b4b5f26366`** (`visual/chart_group`) is **preserved untouched**.

**Exact execution sequence (for a separate promotion phase):**
1. Back up `data/extracted_pages/page_183.json`, `data/chunks/pages/page_183_chunks.json`, PostgreSQL `chunks` rows where `document_id='fe89016601a8cee2' AND page_numbers && ARRAY[183]`, and `data/vector_index/`.
2. Update `data/extracted_pages/page_183.json` `tables_data`, `table_signatures`, `reconstructed_timeline`, and `status='COMPLETE'` (preserving existing visual sidecars).
3. Upsert the 4 structured table chunks + preserved `chk_92dd29b4b5f26366` into PostgreSQL for `[183]` (avoiding deletion of `chk_92dd29b4b5f26366`).
4. Run incremental `search.sync_faiss_index()` (no full index rebuild).
5. Verify PostgreSQL (`1,463` total chunks = `1,460 + 3`), `0` missing/orphan FAISS mappings, and `run_document_storage_integrity()`.

---

## 5. Rollback Plan

If any post-promotion check fails:
1. Restore `data/extracted_pages/page_183.json` and `data/chunks/pages/page_183_chunks.json` from backup.
2. Delete the 3 new `chunk_id`s (`chk_7acba52bf26d4c2d`, `chk_318f1c087668a300`, `chk_133590069434eeb7`) and restore `chk_b92150727e024950` in PostgreSQL from backup.
3. Restore `data/vector_index/chunks.faiss` and `data/vector_index/faiss_mapping.json` from backup (or run `search.sync_faiss_index()`).

---

## 6. Isolated Retrieval Results (4 Structured Chunks + Preserved `chk_92dd29b4b5f26366`)

All 5 queries succeeded with `COEXIST_CHECK: total_chunks=5, unique_ids=5` (`page=[183]`, `printed_page_number=182`):
- `"EU Financial Settlement Reste a Liquider Provision 2024-25"` → `chk_b92150727e024950` (`0.5372`), `chk_92dd29b4b5f26366` (`0.4903`)
- `"SoFP Totals Provisions Note 19 Total"` → `chk_318f1c087668a300` (`0.6261`)
- `"Quantified Contingent Remote liabilities 150"` → `chk_133590069434eeb7` (`0.6029`)
- `"Pension Liabilities expected time period 2025 2064"` → `chk_7acba52bf26d4c2d` (`0.3922`), `chk_133590069434eeb7` (`0.3921`), `chk_b92150727e024950` (`0.3911`)
- `"FVtPL asset pink Amortised cost liability light blue legend"` → `chk_92dd29b4b5f26366` (`0.3004`) retrieved alongside structured table chunks.

---

## 7. Full Regression Test Results

- **`test_diagonal_curved_dashed_dotted_and_arrowheads` (standalone):** **PASS** (`Ran 1 test in 0.389s — OK`).
- **Full `python -m unittest discover -s tests -v`:** **Ran 52 tests in 37.091s — `OK`** (`0` failures, `0` errors, `0` skipped).

---

## 8. Production Integrity Status

- PostgreSQL: `1,460` total chunks (`1,426` `Financial.pdf`) — untouched.
- FAISS: `2,372` vectors (`1,460` mapped chunks, `0` missing, `0` orphans, `0` duplicates) — untouched.

---

## 9. Final Verdict

**READY FOR PROMOTION**
