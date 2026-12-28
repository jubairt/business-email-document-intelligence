# Phase C.6.20 — Controlled Re-Ingestion and Verification Report

**Project:** Business Email & Document Intelligence System  
**Document:** `Financial.pdf` (`document_id = fe89016601a8cee2`)  
**Target Pages:** `17`, `183`, `199`, `200`, `201` (249 other pages and 3 other documents untouched)  
**Date:** 2026-12-24

---

## 1. Safety & Backup Strategy

Before modifying any production record:
- Created a recoverable backup in `scratch/c620_backup/` containing:
  - Production PostgreSQL chunks for Pages `17, 183, 199, 200, 201` (`pg_target_pages_backup.json`, `25` chunks).
  - Complete `data/vector_index/` (`chunks.faiss`, `faiss_mapping.json`, `index_manifest.json`).
  - Original `data/canonical_dataset/pages/page_{017,183,199,200,201}.json`, `data/chunks/pages/page_{017,183,199,200,201}_chunks.json`, and `data/chunks/all_chunks.json`.
- Staged extraction and validation in `scratch/c620_staging/` before committing via existing `database.update_chunks_for_pages()` and incremental `search.sync_faiss_index()` (`rebuilt=False`).

---

## 2. Before-and-After Comparison

| Page | Before (Chunk IDs & Status) | After (Chunk IDs & Status) | Embeddings & Key Changes |
| --- | --- | --- | --- |
| **17** (Infographic) | `3` `text_section` chunks (`chk_7eaede7215022fbf`, `chk_afaf85d4f0c1d751`, `chk_b15097ae5a5f8c7b`), `PARTIAL`, `vis=NONE` | `1` `infographic_group` chunk (`chk_3cf69218da4c3927`), `PARTIAL`, `Gemini_Vision` (`8,626` tok, `16.141s`) | `11/11` FAISS vectors; all 10 months (`April`–`March`), separated left/right columns, and category icons preserved. |
| **183** (Color matrix) | `1` `table_full` chunk (`chk_b92150727e024950`), `COMPLETE` (false), `vis=NONE` | `2` chunks (`chk_951711dece4f9ecf` `chart_group` + `chk_b92150727e024950` `table_full`), `NEEDS_REVIEW` | `30/30` FAISS vectors; live `Gemini_Vision` (`9,162` tok) + `matrix_geometry.py` (`5/5` swatches, `10/10` `GEOMETRICALLY_VERIFIED` bars, `legend_to_series` links); false `COMPLETE` corrected to `NEEDS_REVIEW`. *(Note: Docling's raw 1x1 `table_full` still retains OCR `(66)`, whereas `chart_group` preserves `(99)` from Vision.)* |
| **199** | `7` chunks (`chk_30d9c3b6adff4f64`..`chk_f963f0e1db9cbb9e`), `NEEDS_REVIEW` | `7` chunks (same deterministic IDs), `NEEDS_REVIEW` | `7/7` FAISS vectors; `q_cells=2` preserved. |
| **200** | `7` chunks (`chk_37adfd585cbc44aa`..`chk_fc32297712170ddb`), `NEEDS_REVIEW`, merged `At 31 March 2025 At 31 March 2024` headers | `7` chunks (same deterministic IDs), `NEEDS_REVIEW` | `7/7` FAISS vectors; `_repair_merged_date_headers()` split merged date headers; `chk_37adfd585cbc44aa` linked via `continued_table_group_id="ctbl_200_201_t2_0"`, `continued_table_to_page=201`. |
| **201** | `7` chunks (`chk_0079815839a912ad`..`chk_be0f8bd8f5f3707d`), `NEEDS_REVIEW` | `7` chunks (same deterministic IDs), `NEEDS_REVIEW` | `10/10` FAISS vectors; `chk_1fba16a4bea12db8` linked via `continued_table_group_id="ctbl_200_201_t2_0"`, `continued_table_from_page=200`. Subtotal `6,583 != 383` reconciled across P200 Part 1 (`633 + 5,469 + 98 = 6,200`) + P201 Part 2 (`305 + 42 + 36 = 383` = `6,583`). |

---

## 3. PostgreSQL, FAISS & Retrieval Verification

- **Database Update:** `database.update_chunks_for_pages('fe89016601a8cee2', [17, 183, 199, 200, 201], ...)` → `deleted_stale_count=3, upserted_count=24`.
- **FAISS Sync:** `search.sync_faiss_index()` → `rebuilt=False` (incremental update).
- **Storage Integrity (`validation_dashboard_helpers`):**
  - All 12 checked pages (`1, 17, 18, 22, 49, 51, 56, 76, 183, 199, 200, 201`): **`VERIFIED / VERIFIED / VERIFIED`**.
  - Full document (`fe89016601a8cee2`): `exp=1429`, `stored=1429`, `missing=0`, `unexpected=0`, `duplicates=0`, `hash_mismatches=0`, `vectors=2233/2233`.
- **Global Counts:** `documents=4`, `chunks=1463`, `faiss_ntotal=2268`, `mapping_chunks=1463`, `mapping_vectors=2268` (100% consistent).
- **Hybrid Retrieval (post-cache-invalidation):**
  - `"April statutory instruments Treasury Approvals Process"` → `chk_3cf69218da4c3927` (`[17]`, `infographic_group`, `eff=0.03278689`)
  - `"EU Financial Settlement Article 142 Pension Liabilities Provision 2064"` → `chk_951711dece4f9ecf` (`[183]`, `chart_group`, `eff=0.03201844`)
  - `"Pool Re Short-term deposits 305 Total assets bearing credit risk 6583"` → `chk_ac7fe83742290932` (`[200]`) & `chk_1fba16a4bea12db8` (`[201]`, `table_full`, `eff=0.03200205`)
