# PHASE D.7.5 — CONTROLLED PAGE 183 PRODUCTION PROMOTION REPORT

**Project:** Business Email & Document Intelligence System  
**Target:** `Financial.pdf` (`document_id: fe89016601a8cee2`), Physical PDF Page **183** (Printed Page **182**)  
**Final Verdict:** **PROMOTION SUCCESSFUL**

---

## 1. Pre-Promotion Baseline (Verified Before Writes)

- **PostgreSQL:** `1,460` total `chunks` (`1,426` `Financial.pdf`); Page 183 held `chk_b92150727e024950` (`table_full`, `wp=384`, 2 vectors) and `chk_92dd29b4b5f26366` (`chart_group`, `wp=4,698`, 38 vectors).
- **FAISS:** `chunks.faiss` held `2,372` vectors across `1,460` mapped chunks (`0` missing, `0` orphans).
- **Staging verification:** `tables_data` (`14` main rows, `4` SoFP totals, `3` contingent rows) produced the exact 4 deterministic chunk IDs: `chk_b92150727e024950`, `chk_7acba52bf26d4c2d`, `chk_318f1c087668a300`, `chk_133590069434eeb7`.

---

## 2. Backup Manifest & Checksum Verification

Timestamped backup created and SHA-256 verified at:  
`C:\Users\Admin\.gemini\antigravity\brain\f0a0a6d0-65b5-43bd-accf-a5b2f0f9d57d\scratch\d75_backup_20261225T190114Z\backup_manifest.json`

| Artifact | Original Path | SHA-256 | Size (bytes) |
|---|---|---|---:|
| `extracted_page_183` | `data/extracted_pages/page_183.json` | `96b8196bdd5a0685de88fae4b35a7fc9d486e75f0f109a95931034e20c8d7017` | 9,536 |
| `page_183_chunks` | `data/chunks/pages/page_183_chunks.json` | `f5912d304e15920a982971083d01b3a6100ab5fd34fbba3d254dc79b6b22bbf3` | 25,473 |
| `faiss_index` | `data/vector_index/chunks.faiss` | `4b7a74bf9f60548d7b710f95682abf80b6b9166901f1685a88f6b2d329244a36` | 3,662,458 |
| `faiss_mapping` | `data/vector_index/faiss_mapping.json` | `6a459377a96d107db95a2857af88088ab904d7ee05a6bbf47bf31011339892a1` | 1,502,766 |
| `pg_page_183_chunks` | PostgreSQL `chunks` (`page 183`, `2` rows) | `dd2ce9021b89d847b86cdef345aa7ce22749615001ef313db6c066be4e58ac36` | — |

---

## 3. Exact Production Changes

1. **`data/extracted_pages/page_183.json`:** Updated `tables_data`, `table_signatures`, `reconstructed_timeline`, `table_count=3`, and `status='COMPLETE'` via `document_processor.atomic_write_json()`, preserving all existing metadata and `vision_sidecar_path`.
2. **`data/chunks/pages/page_183_chunks.json` & PostgreSQL (`database.update_chunks_for_pages`):**
   - **Updated in place:** `chk_b92150727e024950` (`table_row_group`, Table 0 Part 1/2).
   - **Inserted (3):** `chk_7acba52bf26d4c2d` (`table_row_group`, Table 0 Part 2/2), `chk_318f1c087668a300` (`table_full`, `SoFP Totals`), `chk_133590069434eeb7` (`table_full`, `Quantified Contingent assets and liabilities`).
   - **Preserved verbatim:** `chk_92dd29b4b5f26366` (`chart_group`, `38` FAISS vectors unchanged).
   - `deleted_stale_count=0`, `upserted_count=5`.
3. **Incremental FAISS Sync (`search.sync_faiss_index(force_rebuild=False)`):**
   - `rebuilt=False`, `added_chunks=3`, `modified_chunks=1`, `deleted_chunks=0`, `unchanged_chunks=1,459`, `embeddings_generated=14`, `id_collisions_resolved=0`.

---

## 4. Before / After Counts & Vector Reconciliation

| Metric | Before | After |
|---|---:|---:|
| PostgreSQL total `chunks` | 1,460 | **1,463** |
| `Financial.pdf` `chunks` | 1,426 | **1,429** |
| Page 183 `chunks` | 2 | **5** (`4` table + `1` preserved visual) |
| FAISS `chunks.faiss` `ntotal` | 2,372 | **2,384** (`2,372 - 2 + 14`) |
| `faiss_mapping.json` `chunks` / `vectors` | 1,460 / 2,372 | **1,463 / 2,384** |
| Missing / orphan / stale / duplicate vectors | 0 | **0** |

- **Old `chk_b92150727e024950` vectors removed:** `[5837445483057237612, 9156304948718187952]` (verified absent from `idx.id_map`).
- **New structured table vectors:** `chk_b92150727e024950` (`7` windows), `chk_7acba52bf26d4c2d` (`5` windows), `chk_318f1c087668a300` (`1` window), `chk_133590069434eeb7` (`1` window).
- **Preserved visual chunk `chk_92dd29b4b5f26366`:** Retained all `38` original vector IDs unchanged.
- **Page 183 Storage Integrity (`validation_dashboard_helpers.run_page_storage_integrity`):** `pg_status='VERIFIED'`, `content_status='VERIFIED'`, `faiss_status='VERIFIED'` (`pg_stored=5`, `pg_expected=5`, `faiss_mapped=5`).

---

## 5. Production Retrieval Query Results (`search.search_hybrid(..., document_id="fe89016601a8cee2")`)

- `"EU Financial Settlement Reste a Liquider Provision 2024-25"` → Page 183 hits: `chk_92dd29b4b5f26366` (`0.03252`), `chk_b92150727e024950` (`0.03031`).
- `"SoFP Totals Provisions Note 19 Total"` → Page 183 hits: `chk_318f1c087668a300` (`0.02944`, #2 overall), `chk_92dd29b4b5f26366` (`0.01639`).
- `"Quantified Contingent Remote liabilities 150"` → Page 183 hit: `chk_92dd29b4b5f26366` (`0.01639`).
- `"Pension Liabilities expected time period 2025 2064"` → Page 183 hits: `chk_b92150727e024950` (`0.03154`, #1 overall), `chk_92dd29b4b5f26366` (`0.03126`, #2 overall), `chk_7acba52bf26d4c2d` (`0.01613`).
- `"FVtPL asset pink Amortised cost liability light blue legend"` → Page 183 hit: `chk_92dd29b4b5f26366` (`0.03279`, #1 overall).
- `"Article 142 Pension Liabilities Provision 2024-25 amount expected time period 2064 Provision green"` → Page 183 hits: `chk_92dd29b4b5f26366` (`0.01639`), `chk_b92150727e024950` (`0.01613`).

---

## 6. Regression Test Results

- **`python -m unittest discover -s tests -v`:** **Ran 55 tests in 35.041s — `OK`** (`0` failures, `0` errors, `0` skipped).
- **`python verify_stage2.py`:** **OVERALL RESULT: PASS**.

---

## 7. Rollback Status & Remaining Limitations

- **Rollback status:** Not needed (all checks passed); timestamped backups remain intact at `d75_backup_20261225T190114Z`.
- **Remaining limitations:** None for Page 183 promotion; `chk_92dd29b4b5f26366` and the 4 structured table chunks coexist cleanly in PostgreSQL and FAISS.
