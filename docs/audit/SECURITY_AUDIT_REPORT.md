# Security Audit Report

**Audit Date:** 2026-12-29

## 1. Positive Security Controls Verified

- **Secrets management:** `.env` is excluded by `.gitignore` and confirmed **not tracked** by Git (`git ls-files .env` returned empty). `config.sanitize_connection_error()` and `gemini_vision.sanitize_text()` redact passwords and `AIza...` API keys.
- **No dangerous code execution primitives:** AST/regex scan found **zero** occurrences of `shell=True`, `eval(`, `exec(`, `pickle`, `os.system(`, `yaml.load(`, or f-string / `.format()` SQL execution.
- **SQL parameterization:** All PostgreSQL queries inspected use psycopg2 parameterized `%s` placeholders or `psycopg2.sql.Identifier`.
- **XSS protection in validation dashboard:** `format_chunk_card_html()` in `pages/1_Page_Level_Validation.py` escapes all untrusted fields with `html.escape(..., quote=True)`.
- **Fail-closed Windows Defender scanning:** `security.py` requires `return_code == 0`, `"scan finished."`, and `"found no threats."` to mark `CLEAN`; missing executable, timeout (`120s`), and unknown exit codes block the attachment. Uses `-DisableRemediation` and `shell=False`.
- **Attachment validation:** `email_processor.py` blocks dangerous/macro extensions (`.exe`, `.docm`, `.xlsm`, etc.), checks `filetype` magic bytes, blocks embedded `vbaProject.bin`, and caps per-attachment size at 50 MB.

## 2. Security Vulnerabilities Found & Remediation Status

| ID | Severity | Location | Vulnerability | Status |
|---|---|---|---|---|
| SEC-01 | **HIGH** | `answer.py:2564` | **Prompt-injection delimiter breakout:** Untrusted email/document text containing `<<<END_EVIDENCE_CONTENT>>>` could escape the evidence boundary in the Gemini prompt. | **FIXED** — Escapes delimiter variants (`<<<(END_)?EVIDENCE_CONTENT>>>`) before wrapping. |
| SEC-02 | **HIGH** | `main.py:1555` | **Unbounded `.eml` upload size:** `process_uploaded_email_bytes()` wrote arbitrary `raw_bytes` to disk with no size limit. | **FIXED** — Enforces `DEFAULT_MAX_EML_BYTES = 100 MB`, returning structured `FAILED`. |
| SEC-03 | **HIGH** | `email_processor.py:225` | **OOXML ZIP-bomb risk:** `.docx`/`.xlsx` archives were inspected with `zipfile.ZipFile` without checking uncompressed size or compression ratio. | **FIXED** — Blocks expanded size `> 200 MB` or compression ratio `> 100x`. |
| SEC-04 | **MEDIUM** | `security.py:40-41` | **PowerShell quoting injection risk:** `exe` path was interpolated inside single quotes in `powershell -Command`. | **FIXED** — Passes path via `$env:DIS_DEFENDER_EXE` environment variable; static PowerShell command. |
| SEC-05 | **MEDIUM** | `main.py:1580-1689` | **Unauthenticated FastAPI `/ask` endpoint:** No auth token, rate limit, or CORS restriction. Intended for localhost (`127.0.0.1`) only. | **OPEN** — Documented; add API key / rate limit before any non-localhost deployment. |
| SEC-06 | **LOW** | `app.py` / `main.py` | **No PII redaction or retention policy:** Emails and attachments are persisted on disk under `data/uploads/` and in PostgreSQL indefinitely. | **OPEN** — Documented limitation. |

## 3. Intentional Architecture Constraint

Windows Defender CLI (`MpCmdRun.exe`) is an intentional Windows-only, fail-closed requirement and was strictly preserved.
