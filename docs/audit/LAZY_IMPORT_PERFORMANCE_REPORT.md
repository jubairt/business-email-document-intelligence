# Lazy Import Performance Report

**Date:** 2026-12-29  
**Change Made:** Moved `from sentence_transformers import SentenceTransformer` inside `search._get_model()`.

## Exact Cold-Import Measurements (Windows 11, Python 3.10, CPU)

| Module | Before | After | Change |
|---|---|---|---|
| `security` | `0.077s` | *(unchanged)* | — |
| `chunker` | `0.139s` | *(unchanged)* | — |
| `config` | `0.156s` | *(unchanged)* | — |
| `email_processor` | `0.203s` | *(unchanged)* | — |
| `database` | `0.312s` | *(unchanged)* | — |
| `document_processor` | `0.598s` | *(unchanged)* | — |
| `search` | `39.388s` | **`12.708s`** | **-26.680s (-67.7%)** |
| `answer` | `31.410s` | **`9.642s`** | **-21.768s (-69.3%)** |
| `main` | `14.744s` | **`13.578s`** | **-1.166s (-7.9%)** |
| `tests/regression` (wall clock) | `36s` | **`18s`** | **-18s (-50.0%)** |

## Remaining Cold-Import Contributors

Remaining ~9–13s in `search`/`answer`/`main` comes from top-level imports of `faiss`, `google.genai`, `cv2`/`numpy`, and `fastapi`. Deferring those would yield further CLI startup improvements without affecting runtime behavior, though `search`/`answer` already gained a ~3x speedup from the single-line `SentenceTransformer` change.
