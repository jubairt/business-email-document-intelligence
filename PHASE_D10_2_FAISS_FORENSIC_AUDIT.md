# PHASE D.10.2 — Independent FAISS Integrity & Vector-Count Anomaly Audit

**Mode:** Strictly Read-Only Forensic Audit  
**Date:** 2026-12-27

---

## A. Executive Verdict

**VERDICT: `VERIFIED HEALTHY`**

The production FAISS index (`2,592` vectors) and PostgreSQL (`1,459` chunks across `4` documents) are **100% consistent at the individual ID level** (`0` missing vectors, `0` orphan vectors, `0` duplicate vector IDs, `0` missing PostgreSQL chunks, `0` bidirectional mapping mismatches). The higher vector count (`2,592` vs. `1,459` chunks) is **not an anomaly** — it is the deterministic result of `stage12_v2` `240`-wordpiece embedding-window splitting across `190` multi-window chunks (`152` table, `37` visual, `1` text), plus a documented `+17`-vector incremental update to Page 17 visual chunk `chk_23d16d20c1f0bd60` (`30 → 47` windows) on `2026-12-27T10:27:49Z`.

---

## B. Production Environment

- **PostgreSQL Database:** `postgresql://postgres:***@localhost:5432/document_intelligence` (inspected via `SET TRANSACTION READ ONLY`).
- **Production Vector Index Directory:** `data/vector_index/`
  - `chunks.faiss` — `4,002,138` bytes | `mtime`: `2026-12-27T10:27:49.438867+00:00` | `SHA-256`: `6f0521f04bafe86bcd8d128c86bda0243e5d1d928ef77ac36fdcaaa6804394e6`
  - `faiss_mapping.json` — `1,575,656` bytes | `mtime`: `2026-12-27T10:27:49.783160+00:00` | `SHA-256`: `2deffbd326bab365e018848735dfee0f6d0f24af4a1777e32c624e28dbbed76a`
  - `index_manifest.json` — `760` bytes | `mtime`: `2026-12-27T10:27:49.864811+00:00` | `SHA-256`: `31ffdff1932b689a868120b6ccd7a3b8d621c2c43d0ba2911a47dfa8ecf4c2da`
- **Backup Snapshot:** `data/vector_index/_previous_valid/` (`2026-12-26T17:22:37Z`–`38Z`, `1,459` chunks / `2,575` vectors).
- **Index & Sync Implementation:** [search.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/search.py) (`make_vector_id()` L437, `sync_faiss_index()` L681, `rebuild_faiss_index()` L889).

---

## C. FAISS Structure

Loaded strictly with `faiss.read_index(..., faiss.IO_FLAG_READ_ONLY)`:

- **Index Class:** `IndexIDMap2` wrapping `IndexFlatIP` (`IndexIDMap2(IndexFlatIP)`)
- **Embedding Model / Strategy:** `stage12_v2|sentence-transformers/all-MiniLM-L6-v2|384|240`
- **Dimension (`d`):** `384`
- **Metric Type:** `0` (`METRIC_INNER_PRODUCT` on L2-normalized vectors = cosine similarity)
- **`is_trained`:** `True`
- **`ntotal`:** `2,592`
- **Vector IDs (`idx.id_map`):**
  - Unique IDs: `2,592` (`0` duplicates)
  - Negative / invalid IDs: `0`
  - Minimum ID: `180498146252000`
  - Maximum ID: `9220932833299733679`

---

## D. Mapping Reconciliation (`faiss_mapping.json`)

- **Top-level keys (`5`):** `index_version` (`faiss_idmap2_flatip_v1`), `strategy_signature`, `updated_at` (`2026-12-27T10:27:49.419478+00:00`), `chunks` (`1,459` entries), `vectors` (`2,592` entries).
- **Bidirectional Reconciliation:**
  - `(vector_id, chunk_id)` pairs in `vectors` minus `chunks`: **`0`**
  - `(vector_id, chunk_id)` pairs in `chunks` minus `vectors`: **`0`**
  - FAISS `id_map` IDs missing from `vectors`: **`0`**
  - `vectors` IDs missing from FAISS `id_map`: **`0`**
  - `total_windows` vs. `len(vector_ids)` mismatches: **`0`**

---

## E. PostgreSQL Reconciliation

Executed inside `SET TRANSACTION READ ONLY`:

- **Documents (`4`):**
  - `5b054024e2178b9f` (`marketmind project report.eml`, `eml`, 1p): `2` chunks / `2` vectors
  - `8f5ca51854ac3d9b` (`marketmind.pdf`, `pdf`, 20p): `27` chunks / `27` vectors
  - `a65dec29efd26656` (`Financial_Review_Incoming_Email.eml`, `eml`, 1p): `5` chunks / `6` vectors
  - `fe89016601a8cee2` (`Financial.pdf`, `pdf`, 254p): `1,425` chunks / `2,557` vectors
- **Chunk & Mapping Counts:**
  - Total PostgreSQL chunks: `1,459` (`1,459` unique `chunk_id`s)
  - PostgreSQL chunks with `>= 1` mapped vector: **`1,459` (100.0%)**
  - PostgreSQL chunks with `0` mapped vectors: **`0`**
  - PostgreSQL chunks with `> 1` mapped vectors: **`190`** (`152` `table`, `37` `visual`, `1` `text`; distribution from `1` up to `47` vectors/chunk)
  - Mapping `chunk_id`s missing from PostgreSQL: **`0`**

---

## F. Historical Vector-Count Investigation

| Count | Classification | Evidence & Explanation |
|---|---|---|
| **2,315** | **Proven** | Baseline across `1,460` chunks recorded in `PHASE_C7_3` through `PHASE_D6_1` reports (`0` orphans/missing). |
| **2,325** | **Proven** | Recorded in `PHASE_D7_2_TABLE_COMPLETENESS_REMEDIATION_REPORT.md` (`1,460` chunks); reconciled in `PHASE_D7_4` as net `+10` vectors from incremental diagram/visual chunk updates. |
| **2,372** | **Proven** | Recorded in `PHASE_D7_3` & `PHASE_D7_4` (`+47` vectors across `1,460` chunks from incremental indexing of 7 visual/diagram chunks). |
| **2,384** | **Proven** | Recorded in `PHASE_D7_5_PAGE_183_PRODUCTION_PROMOTION_REPORT.md`: Page 183 controlled promotion (`2,372 - 2 + 14 = 2,384` across `1,463` chunks). *(Unrelated coincidence: `page_044.json` has `"drawing_count": 2384`.)* |
| **2,575 → 2,592** | **Proven** | `data/vector_index/_previous_valid/index_manifest.json` (`2026-12-26T17:22:37Z`) records `1,459` chunks / `2,575` vectors. Direct diff against current `faiss_mapping.json` (`2026-12-27T10:27:49Z`) shows `added_chunks = 0`, `removed_chunks = 0`, `changed_chunks = 1` (`chk_23d16d20c1f0bd60` on Page `17` grew from `30` to `47` windows = `+17` vectors; `2,575 + 17 = 2,592`). |

---

## G. Root Cause & Synchronization Code Trace

- **Deterministic IDs & Multi-Window Splitting:** `make_vector_id()` ([search.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/search.py#L437)) hashes `INDEX_FORMAT_VERSION|chunk_id|window_number|content_sha256` into a 63-bit positive `int64`. `build_chunk_windows()` splits chunks exceeding `MAX_WINDOW_WORDPIECES = 240` into overlapping windows, legitimately producing multiple vectors per chunk.
- **Incremental Sync Safety:** `sync_faiss_index()` ([search.py](file:///c:/Users/Admin/Desktop/1-The%20Index/email%20automation%20project/document-intelligence-system/search.py#L681)) compares `content_sha256` and `strategy_signature`, removes old vector IDs via `index.remove_ids()` for `deleted_cids + modified_cids`, and inserts new vectors via `index.add_with_ids()`. Repeated incremental synchronization is idempotent and does **not** append duplicate vectors.

---

## H. Production Safety Confirmation

- **SHA-256 Checksums, File Sizes, and Modification Timestamps:** Identical before and after the audit (`before_stats == after_stats: True` for `chunks.faiss`, `faiss_mapping.json`, and `index_manifest.json`).
- **PostgreSQL:** Accessed exclusively inside `SET TRANSACTION READ ONLY`; counts (`4` documents, `1,459` chunks) remained unchanged.

---

## I. Promotion Readiness

**READY.** There is no FAISS or PostgreSQL anomaly. The index is 100% reconciled and safe for future controlled production operations.

---

## J. Recommended Next Phase

No FAISS or PostgreSQL repair is needed. Proceed with normal development or controlled promotion workflows, keeping `data/vector_index/_previous_valid/` as a clean rollback point.
