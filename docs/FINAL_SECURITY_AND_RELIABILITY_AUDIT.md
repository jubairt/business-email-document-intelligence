# Final Security and Reliability Audit

**Date:** 2026-12-30  
**Scope:** EML/MIME intake, attachment & ZIP-bomb limits, Windows Defender fail-closed scanning, prompt injection, API/UI safety, secrets, PostgreSQL & FAISS integrity.

---

## 1. Security Controls Verified

| Control | Location | Implementation | Status |
|---|---|---|---|
| **Windows Defender scanning** | `security.py:66-195` | Dynamically locates latest `MpCmdRun.exe` (no `shell=True`), **fail-closed** if executable is missing or scan fails. | **Verified** |
| **EML upload size limit** | `main.py:1798,1813` | `DEFAULT_MAX_EML_BYTES = 100 * 1024 * 1024` (100 MB). | **Verified** |
| **Attachment size limit** | `email_processor.py:118,418` | `DEFAULT_MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024` (50 MB per attachment). | **Verified** |
| **ZIP-bomb protection (OOXML)** | `email_processor.py:119-120,247-263` | Blocks expanded OOXML > `200 MB` (`MAX_OOXML_UNCOMPRESSED_BYTES`) or compression ratio > `100x` (`MAX_OOXML_COMPRESSION_RATIO`). | **Verified** |
| **Prompt-injection defense** | `answer.py:2804` | Wraps retrieved source text in `<<<EVIDENCE_CONTENT>>>` and explicitly instructs model to treat it strictly as untrusted data. | **Verified** |
| **Secrets & `.gitignore`** | `.gitignore`, `.env.example` | `.env`, `data/`, `*.log`, `__pycache__/`, `.venv/` are ignored; no API keys committed. | **Verified** |
| **PG–FAISS consistency & locking** | `main.py`, `search.py` | Generation-token pending-sync marker + centralized cross-process lock inside `sync_faiss_index()`; Phase 4 concurrency tests pass. | **Verified** |

## 2. Reliability & Code-Quality Notes

- **Silent exceptions (17 occurrences across 11 modules):** `search.py` (7), `chunker.py` (1), `config.py` (1), `document_processor.py` (1), `evaluate_diagram_qa_live.py` (1), `gemini_vision.py` (1), `main.py` (1), `migrate_historical_diagrams.py` (1), `orientation_pilot.py` (1), `region_assessor.py` (1), `security.py` (1). Recommended as a low-risk future hardening pass (replace with `logger.debug`).
- **`conservation_checker.py`:** Standalone 314-line module tested by `test_phase5_integrity_and_conservation.py`; not yet wired into the live ingestion pipeline.
- **Dependency pinning (`requirements.txt`):** 4 packages pinned (`fastapi==0.115.12`, `starlette==0.46.2`, `sentence-transformers==5.4.1`, `faiss-cpu==1.16.1`); 21 unpinned. Pinning via a tested lockfile is recommended for future reproducibility.
- **Windows-only scanner:** Intentional architectural requirement (Windows Defender `MpCmdRun.exe`). No ClamAV or Docker added.
- **API authentication / deployment scope:** Designed as a local/internal Windows application; deploy behind an authenticating reverse proxy if exposed beyond localhost.
