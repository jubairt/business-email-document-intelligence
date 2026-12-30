# System Architecture

## 1. End-to-End Pipeline

```text
.eml Upload (Streamlit app.py / FastAPI /ask)
  -> email_processor.py   (MIME parse, extension/MIME/magic-byte check, VBA block, 50 MB att / 100 MB .eml / OOXML ZIP-bomb guard)
  -> security.py          (Fail-closed Windows Defender MpCmdRun.exe -ScanType 3 -DisableRemediation)
  -> document_processor.py (PyMuPDF + Docling/RapidOCR for PDF; native DOCX/XLSX/CSV/TXT/MD -> canonical_page_v1)
  -> chunker.py + structured_formatter.py (Structure-aware Stage 10 chunks with deterministic chk_... IDs)
  -> database.py          (PostgreSQL 16 atomic upserts, GIN FTS, table_row_search)
  -> main.py              (Atomic faiss_sync_pending.json marker with monotonic generation + .faiss_sync_pending.lock)
  -> search.py            (Lazy MiniLM CPU embeddings, FAISS IndexIDMap2 under .faiss_index_write.lock, RRF hybrid search)
  -> answer.py            (Delimiter-escaped evidence bundle, grounded Gemini 2.5 Flash JSON, Decimal math, conflict checks)
```

## 2. Major Components

- **`app.py` & `pages/1_Page_Level_Validation.py`:** Streamlit UI for `.eml` intake, Q&A (`top_k=5`), and side-by-side PDF/extraction/PostgreSQL inspection (XSS-safe via `html.escape`).
- **`main.py`:** Pipeline orchestrator, FastAPI service (`GET /health`, `POST /ask`), durable pending-sync marker management, and `reconcile_pending_faiss_sync()`.
- **`email_processor.py`:** Parses `.eml` headers/bodies and validates **PDF, DOCX, XLSX, CSV, TXT, MD** attachments.
- **`security.py`:** Mandatory fail-closed Windows Defender CLI wrapper using `$env:DIS_DEFENDER_EXE` for version lookup and `shell=False`.
- **`document_processor.py` / `region_assessor.py` / `orientation_pilot.py` / `gemini_vision.py` / `matrix_geometry.py` / `diagram_extractor.py`:** Multi-format extraction, layout assessment, optional visual reconstruction, and geometry verification.
- **`conservation_checker.py`:** Standalone domain-agnostic source-to-extraction conservation checker (digital PDF numeric recall + char ratio; CSV/XLSX/DOCX row/cell counts).
- **`chunker.py` / `structured_formatter.py`:** Produces readable structured representations and retrieval-friendly chunks preserving headers, units, footnotes, and provenance.
- **`database.py`:** Authoritative permanent store (`documents`, `chunks`, `table_row_search`, `chunk_override_audit`).
- **`search.py`:** Vector store (`chunks.faiss`, `faiss_mapping.json`, `index_manifest.json`, `_previous_valid/` backup) with centralized cross-process lock (`cross_process_file_lock`) and lazy `SentenceTransformer` loading.
- **`answer.py`:** Evidence bundling with prompt-injection delimiter escaping (`<<<(END_)?EVIDENCE_CONTENT>>>`), Gemini synthesis, and deterministic `Decimal` verification.

## 3. PostgreSQL vs FAISS Responsibilities

- **PostgreSQL 16 (Source of Truth):** Permanent storage for documents, chunks, quality statuses, FTS GIN indexes, and structured `table_row_search`.
- **FAISS (`IndexIDMap2`):** Derived local vector index synced incrementally via SHA-256 diff against PostgreSQL (`added`, `modified`, `deleted`). Single-writer syncs cannot produce duplicate vectors.

## 4. Pending Synchronisation, Locking & Recovery

1. After PostgreSQL commits, `main.py` atomically writes `faiss_sync_pending.json` (PID+UUID unique temp file, `flush()`, `os.fsync()`, `os.replace()`) with a monotonic `generation` number under `.faiss_sync_pending.lock`.
2. `search.sync_faiss_index()` acquires the reentrant OS-backed `.faiss_index_write.lock` (`msvcrt.locking` on Windows / `fcntl.flock` on POSIX) so **all** callers—including direct CLI/script invocations—are serialized.
3. On completion, the marker is cleared **only if its `generation` still matches** the snapshot taken before sync (prevents lost-wakeup races).
4. `GET /health` exposes `faiss_sync_health` without blocking startup. Interrupted/corrupted indexes can be restored from `_previous_valid/` via `search.recover_index_from_backup_if_incomplete()`.
