# Known Limitations

## 1. Incomplete Integrations
- **`conservation_checker.py` is standalone:** Verified on synthetic PDF/CSV/XLSX/DOCX fixtures, but not yet wired automatically into live `.eml` ingestion or the validation UI.
- **No automatic startup reconciliation:** FastAPI and Streamlit do not auto-run `main.reconcile_pending_faiss_sync()` on boot (intentional to avoid blocking startup on CPU re-indexing); operators monitor `GET /health` (`faiss_sync_health`) and invoke reconciliation explicitly.
- **Live upload vs offline Stage 8 parity:** Offline orientation pilot (`orientation_pilot.py`) is not automatically executed for live `.eml` uploads, and `ENABLE_RUNTIME_VISION` defaults to `false`.

## 2. Generalisation & Language Limitations
- **Real-world non-financial benchmarks open:** Synthetic multi-domain tests (HR, Legal, Procurement, Education, Operations) and a real-Defender HR DOCX test passed, but full live-Gemini evaluation on real-world non-financial PDFs/DOCXs remains untested.
- **English-centric FTS:** PostgreSQL FTS uses `'english'` stemming only; exact SKUs, PO numbers, and non-English identifiers would benefit from a parallel `'simple'` FTS index.
- **Deterministic math scope:** `calculate_with_decimal()` supports `sum`, `difference`, and `percentage_change` (not ratios, averages, or CAGR).

## 3. Unsupported File Formats
Images (`.png`, `.jpg`), archives (`.zip`), legacy binary Office files (`.doc`, `.xls`), `.pptx`, `.msg`, macro-enabled Office files (`.docm`, `.xlsm`, `.pptm`), and executables are blocked/skipped and reported in `unsupported_attachments`.

## 4. Security, Concurrency & Deployment Limitations
- **Windows-only malware scanner:** `security.py` intentionally requires Windows Defender (`MpCmdRun.exe`) and fails closed if absent.
- **Localhost-only FastAPI `/ask`:** No authentication, rate limiting, or CORS policy configured; do not expose directly to untrusted networks.
- **Multi-file FAISS swap window:** Live publication performs 3 sequential `os.replace()` calls (mitigated by `_previous_valid/` backup recovery, not a single generation-pointer switch).
- **No PostgreSQL connection pooling:** Opens/closes a connection per operation; suitable for single-user local Streamlit on 8 GB RAM, not high-concurrency API traffic.
- **No PII redaction or retention policy:** Uploaded emails and attachments persist on disk under `data/uploads/` and in PostgreSQL.

## 5. Maintainability & Reproducibility
- **Monolithic modules:** `document_processor.py` (~4,770 lines), `answer.py` (~4,000 lines), `search.py` (~3,870 lines).
- **Broad exception blocks:** Key silent handlers were narrowed/logged, though ~80+ broad `except Exception:` blocks remain for top-level resilience.
- **Partially pinned `requirements.txt`:** Only critical runtime packages are version-pinned; full lockfile recommended for long-term reproducibility.
- **Remaining cold-import latency:** Lazy `SentenceTransformer` import cut `search`/`answer` cold imports by ~68–69%, though `faiss`/`google.genai`/`cv2`/`fastapi` still take ~9–13s on Windows CPU.
