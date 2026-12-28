# Attachment Format Support & Multi-Format Architecture Audit

> **Audit Mode:** READ-ONLY technical inspection of `document-intelligence-system/`. No application code, database records, FAISS indexes, packages, or API state were modified.
>
> **Short Verdict:** End-to-end ingestion currently supports **only `.eml` emails (as the outer container) and `.pdf` email attachments**. Every other attachment format (`.docx`, `.xlsx`, `.pptx`, `.csv`, `.txt`, images, nested `.eml`, `.msg`, `.zip`, etc.) is **silently igno
red** during MIME extraction before saving or malware scanning ever happens.

---

## 1. Executive Summary

- **What works end-to-end today:**
  - **Outer `.eml` emails:** Parsed via Python's `email` library (`text/plain`, `text/html` converted to plain text, plus email headers/thread metadata), chunked, stored in PostgreSQL, indexed in FAISS, and searchable/citable in RAG.
  - **`.pdf` attachments inside `.eml` emails:** Extracted, validated via `%PDF` header check, scanned with Windows Defender (`MpCmdRun.exe`), profiled with PyMuPDF, extracted (PyMuPDF native text/tables or Docling + RapidOCR), chunked via Stage 10 logic, stored in PostgreSQL, synced incrementally to FAISS, and answered with grounded Gemini citations.
- **What fails or is skipped today:**
  - **All non-PDF email attachments** (`.doc`, `.docx`, `.xls`, `.xlsx`, `.ppt`, `.pptx`, `.txt`, `.md`, `.rtf`, `.csv`, `.json`, `.xml`, `.png`, `.jpg`, `.jpeg`, `.tiff`, `.bmp`, `.webp`, nested `.eml`, `.msg`, `.zip`, `.7z`, `.rar`) are **silently skipped** inside `email_processor.extract_pdf_attachments()` (`email_processor.py:113-115`).
  - No attachment warning or log entry is emitted when non-PDF attachments are present—they are never saved to disk, never malware-scanned, and never reported in the Streamlit UI.
- **Good news for expansion:**
  - The downstream storage (`database.py`), vector index (`search.py`), chunker (`chunker.py`), and validator (`answer.py`) are **already largely format-agnostic** conceptually (accepting arbitrary `document_type` strings, `text`/`table`/`visual` chunk types, and JSONB metadata).
  - Many candidate parsing libraries (`docling==2.158.0`, `python-docx==1.2.0`, `openpyxl==3.1.5`, `xlrd==2.0.2`, `python-pptx==1.0.2`, `pandas==2.3.2`, `filetype==1.2.0`, `defusedxml==0.7.1`, `beautifulsoup4==4.14.0`, `rapidocr==3.10.1`, `pillow==11.3.0`) are **already installed** in the existing Python 3.10 environment (largely as Docling/data dependencies).

---

## 2. Current Attachment Processing Architecture

Below is the exact path an uploaded `.eml` email and its attachments take in the existing codebase:

```mermaid
flowchart TD
    UI["app.py: st.file_uploader(type=['eml'])"] --> BYTES["main.process_uploaded_email_bytes()\nSaves .eml into data/uploads/sha16/"]
    BYTES --> EML["main.process_email_file() -> email_processor.process_eml()"]
    EML --> BODY["extract_email_bodies()\ntext/plain & text/html kept"]
    EML --> ATTLOOP["extract_pdf_attachments()\nWalks non-multipart MIME parts"]
    ATTLOOP --> CHECK{"is_pdf_type or\n(is_attachment and .pdf)?"}
    CHECK -- "No (docx, xlsx, csv, png, zip, nested eml...)" --> SILENT["SILENTLY SKIPPED (continue)\nNot saved, not scanned, no warning"]
    CHECK -- "Yes" --> MAGIC{"Starts with %PDF\nand non-empty?"}
    MAGIC -- "No" --> ERR["Appends error to errors[]\nSkipped from attachments[]"]
    MAGIC -- "Yes" --> SAVE["Saves to attachments/ + SHA-256 hash"]
    SAVE --> DEF["security.scan_file()\nWindows Defender MpCmdRun.exe"]
    DEF -- "Not CLEAN" --> BLK["Blocked: extraction_status = BLOCKED"]
    DEF -- "CLEAN" --> DEDUP{"Duplicate PDF\nSHA-256 in PG?"}
    DEDUP -- "Yes" --> LINK["Reuses existing document_id"]
    DEDUP -- "No" --> PDF["main._extract_pdf_attachment_to_chunks()\nPyMuPDF render & profile -> PyMuPDF or Docling+RapidOCR"]
    PDF --> CHK["chunker.chunk_single_page()"]
    BODY --> ECHK["main._build_email_doc_and_chunks()"]
    CHK --> DB["database.ingest_document_chunks()\nPostgreSQL 16 documents + chunks"]
    ECHK --> DB
    DB --> FAISS["search.sync_faiss_index()\nMiniLM embeddings -> FAISS IndexIDMap2"]
```

### Key Observations From Tracing the Flow
1. **Upload Gate (`app.py:14`):** `st.file_uploader` accepts `type=["eml"]` only. Standalone `.pdf` or Office files cannot be uploaded directly through the UI.
2. **Attachment Filter (`email_processor.py:103-115`):** `extract_pdf_attachments()` checks only `content_type == "application/pdf"` or `.pdf` filename extension. Everything else hits `continue` silently.
3. **Magic-Byte Check (`email_processor.py:139-143`):** Only checks `payload.lstrip().startswith(b"%PDF")`. It prevents a renamed `.exe` or `.docx` from pretending to be a `.pdf`, **but** does not validate or dispatch non-PDF formats.
4. **Security Scanner (`security.py:134-234`):** `scan_file()` takes any file path on disk and invokes `MpCmdRun.exe -Scan -ScanType 3 -File <path> -DisableRemediation`. It is technically **format-agnostic**, so it would support scanning `.docx`, `.xlsx`, `.png`, etc. if called—but `main.py` never saves or passes non-PDF attachments to it.
5. **PDF-Only Extraction (`main.py:284-414` & `document_processor.py:38-496`):** `_extract_pdf_attachment_to_chunks()` immediately calls `document_processor.validate_pdf()`, `render_pdf_pages()`, `profile_pdf()`, `pymupdf.open()`, and `extract_pages_with_docling()`. All of these fail or error on non-PDF files.

---

## 3. Supported Versus Unsupported Format Matrix

The table below classifies every requested format based strictly on direct inspection of `app.py`, `email_processor.py`, `security.py`, `main.py`, `document_processor.py`, `chunker.py`, `database.py`, `search.py`, and `answer.py`.

*(Legend: **Outer EML** = uploaded directly as the `.eml` container; **Attachment** = attached inside an `.eml` email.)*

| Category | Format | Accepted in Attachment Extraction? | Saved to Disk? | Malware Scanner Supports It? | Content Extracted? | Passed to Chunking? | Stored in PostgreSQL? | Indexed in FAISS? | Retrievable via RAG? | Overall Status |
|---|---|---|---|---|---|---|---|---|---|---|
| **PDF** | `.pdf` | Yes | Yes | Yes (called by `main.py`) | Yes (PyMuPDF / Docling+RapidOCR) | Yes | Yes | Yes | Yes | **Fully Supported** (for `.eml` attachments) |
| **Word** | `.doc` | No | No | Tool can scan any file, but never reached | No | No | No | No | No | **Completely Unsupported** |
| **Word** | `.docx` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Excel** | `.xls` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Excel** | `.xlsx` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **PowerPoint** | `.ppt` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **PowerPoint** | `.pptx` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Text** | `.txt` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Text** | `.md` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Text** | `.rtf` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Data** | `.csv` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Data** | `.json` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Data** | `.xml` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Images** | `.png` | No as attachment *(internal PDF renders only)* | No as attachment | Never reached | No as attachment | No | No | No | No | **Completely Unsupported as attachment** |
| **Images** | `.jpg` / `.jpeg` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Images** | `.tiff` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Images** | `.bmp` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Images** | `.webp` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Email** | `.eml` (outer upload) | N/A (Outer input) | Yes (`uploads/`) | Not scanned by Defender (`main.py` scans attachments only) | Yes (`email` parser) | Yes (`_build_email_doc_and_chunks`) | Yes | Yes | Yes | **Fully Supported as top-level upload** |
| **Email** | `.eml` (nested attachment) | No (`message/rfc822` skipped) | No | Never reached | No | No | No | No | No | **Completely Unsupported as nested attachment** |
| **Email** | `.msg` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Archives** | `.zip` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Archives** | `.7z` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |
| **Archives** | `.rar` | No | No | Never reached | No | No | No | No | No | **Completely Unsupported** |

> **Note on "Accepted or stored but not processed":** None of the non-PDF attachment formats are currently accepted or stored at all—because `email_processor.py` filters exclusively for `.pdf` before saving. The *only* partial/metadata-only hint in the codebase is `search.parse_metadata_intent()` (`search.py:1422`), whose filename regex recognizes `.msg`, `.txt`, `.docx`, `.xlsx`, `.csv`, even though no ingestion path can store those files yet.

---

## 4. Actual Code Files and Functions Responsible

| Question | File & Exact Function / Lines | Verified Behaviour |
|---|---|---|
| Upload file type restriction | `app.py:14` | `st.file_uploader(..., type=["eml"])` restricts direct browser uploads to `.eml` only. |
| Email attachment filter | `email_processor.py:91-116` (`extract_pdf_attachments`) | Checks `is_pdf_type = content_type == "application/pdf"` and `is_pdf_name = original_filename.lower().endswith(".pdf")`. All other MIME parts hit `continue` with zero logging or warning. |
| Filename sanitization | `email_processor.py:23-35` (`make_safe_filename`) | Uses `os.path.basename()` and strips `< > : " / \ | ? *` control chars to prevent directory traversal. |
| PDF magic-byte validation | `email_processor.py:139-143` | Checks `payload.lstrip().startswith(b"%PDF")`. Does not trust `.pdf` extension blindly if bytes are non-PDF, **but** performs no magic-byte check for any other format. |
| Attachment email metadata | `main.py:87, 100-101, 132` (`_build_email_doc_and_chunks`) | Populates `att_names` from `eml_result["attachments"]`, so skipped non-PDF attachments are omitted even from the email chunk's `Attachments:` line. |
| Malware scanning | `security.py:134-234` (`scan_file`) | Format-agnostic CLI call to Windows Defender (`MpCmdRun.exe -ScanType 3 -DisableRemediation`). Supports any file path, though `main.py:535` only passes extracted PDFs. |
| PDF-only processing | `main.py:284-415` (`_extract_pdf_attachment_to_chunks`) | Hardwired to `document_processor.validate_pdf()`, `render_pdf_pages()`, `profile_pdf()`, `pymupdf.open()`, and `extract_pages_with_docling()`. |
| Live upload vs offline visual gap | `main.py:320-390` | Live PDF uploads run PyMuPDF + Docling/RapidOCR, **without** calling `orientation_pilot.py`, `region_assessor.py`, or `gemini_vision.py`. |
| Inline image extraction | `email_processor.py:58-84, 99-115` | `extract_email_bodies` skips inline images (`image/png`, `image/jpeg`); `extract_pdf_attachments` also skips them unless named `.pdf`. So logos, screenshots, or embedded charts inside HTML emails are ignored. |
| Chunking schema flexibility | `chunker.py:700-852` (`chunk_single_page`) | Expects a `canonical_page_v1` dictionary (`physical_page_number`, `content.structured_blocks`, `content.local_tables`, `gemini_reconstructions`). Does **not** depend on PyMuPDF directly—ready for reuse by other formats if normalized into a common schema. |
| PostgreSQL schema flexibility | `database.py:35-68` (`SCHEMA_STATEMENTS`), `database.py:150-175` (`validate_chunk_record`) | `documents.document_type` is `VARCHAR(64)` (any format works). However, `chunks.page_numbers` is `INTEGER[] NOT NULL` and `validate_chunk_record` requires non-empty integer `page_numbers` (no native `unit_type`/`sheet_name` column, though JSONB `source_references`/`relationships` can hold them). |
| Retrieval intent & filter gaps | `search.py:1422, 1447-1463, 2104-2127` | Regex at line 1422 knows `.pdf/.eml/.msg/.txt/.docx/.xlsx/.csv`, but `hard_doc_types`/`preferred_doc_types` only recognize `eml` and `pdf`, and `page_position_preference="last"` assumes `total_pages`. |
| Citation formatting | `answer.py:1784-1938` (`format_source_citation`, `build_grouped_citations`) | Formats non-email documents strictly as `[filename, page X]` / `filename (page X)`. Has no `"sheet"`, `"slide"`, or `"row"` display formatting yet. |

---

## 5. Identified Limitations and Risks

### Technical Limitations Found in the Inspection
1. **Silent Data Loss on Non-PDF Attachments:** If a vendor sends a price quote in `quotation.xlsx`, a contract amendment in `terms.docx`, or a screenshot in `error.png`, `email_processor.py` silently skips it. Neither the user nor the Q&A engine knows an attachment was dropped—creating a serious risk of answering questions with missing evidence (`INSUFFICIENT_EVIDENCE` or incomplete answers without warning about the skipped attachment).
2. **Inline HTML Email Images Dropped:** Many business emails paste screenshots or tables directly into the email body as `Content-ID` (`cid:`) inline images (`image/png`, `image/jpeg`). Both `extract_email_bodies()` and `extract_pdf_attachments()` skip them.
3. **Spoofing & Format Validation Gaps:**
   - Currently, `email_processor.py` checks `%PDF` magic bytes for PDFs, which stops renamed files from breaking PyMuPDF. However, there is no generic magic-byte validator (`filetype`) or MIME-vs-extension mismatch detector for future formats, nor is there a size quota check before reading an attachment payload (`part.get_payload(decode=True)` loads the whole attachment into RAM).
4. **No Archive / Nested Email Handling:** `.zip` bundles (common for multi-document tenders) and forwarded `.eml` (`message/rfc822`) or Outlook `.msg` attachments are ignored completely.
5. **No Password-Protected / Encrypted Document Handling Beyond PDF:** `validate_pdf()` cleanly catches encrypted PDFs (`doc.is_encrypted`), but future Office/ZIP formats can also be password-protected or macro-enabled (`.docm`, `.xlsm`, `.pptm`).
6. **Citation & Structural Model Assumes "Pages":** `database.py` (`page_numbers INTEGER[] NOT NULL`) and `answer.py` (`"page X"`) assume every document is paginated by integer page number. Excel sheets (`"Q4_Forecast"`), CSV rows, and PowerPoint slides need an explicit unit abstraction so citations say `[budget.xlsx, sheet "Summary"]` rather than `[budget.xlsx, page 2]`.
7. **Streamlit Uploader Only Accepts `.eml`:** Even if users want to test a standalone `.docx` or `.pdf`, `app.py` forces everything through an `.eml` upload wrapper.

---

## 6. Recommended Multi-Format Architecture

The clean, lowest-risk way to support multiple formats **without rewriting Stage 10 chunking, PostgreSQL, FAISS, or RAG** is to introduce a **Format Dispatcher + Common Internal Document Schema (`canonical_document_v1` / `canonical_page_v1`-compatible)** between `security.py` and `chunker.py`.

### High-Level Architecture

```mermaid
flowchart LR
    ATT["Safe Cleaned Attachment\n(Passed Windows Defender + Size + Magic-Byte Check)"] --> DISP["Format Dispatcher\n(MIME + Magic Bytes + Extension)"]
    DISP --> P1["PDF Processor\n(Existing PyMuPDF / Docling+RapidOCR)"]
    DISP --> P2["Word Processor (.docx)\n(python-docx / Docling)"]
    DISP --> P3["Excel Processor (.xlsx/.xls)\n(openpyxl / xlrd - data_only=True)"]
    DISP --> P4["PowerPoint Processor (.pptx)\n(python-pptx + slide notes)"]
    DISP --> P5["Image OCR Processor (.png/.jpg/.tiff/.webp)\n(RapidOCR + optional Gemini Vision)"]
    DISP --> P6["Data Processor (.csv/.json/.xml)\n(csv / json / defusedxml)"]
    DISP --> P7["Plain Text / MD / RTF Processor\n(charset detect + block parser)"]
    DISP --> P8["Nested Email Processor (.eml/.msg)\n(email stdlib / extract-msg)"]

    P1 & P2 & P3 & P4 & P5 & P6 & P7 & P8 --> NORM["Common Internal Representation\ncanonical_unit (page / sheet / slide / image / file)\nblocks + tables + metadata + unit_label + quality_status"]
    NORM --> CHK["Existing Stage 10 Chunker (chunker.py)\nText / Table / Visual + unit metadata"]
    CHK --> PG["Existing PostgreSQL (database.py)\nJSONB source_references stores unit_type & unit_label"]
    PG --> FAISS["Existing FAISS Sync (search.py)\nNo vector architecture change needed"]
```

### Common Internal Document Representation (Backwards-Compatible)
Keep compatibility with existing `canonical_page_v1` so all 254 pages of `Financial.pdf` and existing chunker methods work untouched, adding **optional generalized location fields** inside `source_selection` / `source_references` / `relationships`:

```json
{
  "schema_version": "canonical_page_v1",
  "document_id": "<sha256[:16]>",
  "document_filename": "Q4_Budget.xlsx",
  "document_type": "xlsx",
  "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "document_sha256": "<full_sha256>",
  "total_document_pages": 3,
  "physical_page_number": 2,
  "unit_metadata": {
    "unit_type": "sheet",
    "unit_index": 2,
    "unit_name": "Departmental_Forecast",
    "display_location": "Sheet 2: Departmental_Forecast"
  },
  "quality_and_uncertainty": {
    "extraction_status": "COMPLETE | PARTIAL | NEEDS_REVIEW | FAILED",
    "has_unresolved_uncertainty": false,
    "uncertain_notes": []
  },
  "content": {
    "structured_blocks": [{"block_index": 1, "block_type": "heading | paragraph", "text": "..."}],
    "local_tables": [{"table_index": 0, "title": "...", "units": "£000's", "headers": [...], "rows": [...]}],
    "gemini_reconstructions": []
  }
}
```

### How Each Format Processor Should Work (Preserving Structure)

1. **PDF Processor (`.pdf`):** Reuse existing `_extract_pdf_attachment_to_chunks()` (PyMuPDF native text/tables for digital pages, `Docling + RapidOCR` for scanned/vector-heavy pages). Optionally integrate `orientation_pilot.py` + `gemini_vision.py` later for rotated/chart uploads.
2. **Word Document Processor (`.docx`):** Walk `doc.element.body` in true document order so **headings, paragraphs, and tables stay interleaved** in reading order (`unit_type="section"` or `"document"`, `physical_page_number=1` or logical section splits). Extract headers/footers, preserve table headers/merged cells into `local_tables`, and optionally OCR embedded images (`doc.inline_shapes`). *(Note: Legacy binary `.doc` files are far riskier and harder on Windows without LibreOffice/COM; keep unsupported initially or convert safely in an isolated sandbox.)*
3. **Excel Spreadsheet Processor (`.xlsx`, carefully `.xls`):** Process **one worksheet per unit** (`unit_type="sheet"`, `unit_index=1..N`, `unit_name=sheet.title`). Read with `openpyxl(..., data_only=True, read_only=True)` so cached evaluated formula values are read (flagging `NEEDS_REVIEW` / note if formula cells have no cached value `None`, and reading explicit number formats/currency/title rows for `units`). Detect multiple distinct tables or header banners within a sheet rather than naively dumping blank rows, and feed rows directly into `chunker.chunk_local_table()` (Method B) so column headers repeat on every 8-row chunk!
4. **PowerPoint Processor (`.pptx`):** Process **one slide per unit** (`unit_type="slide"`, `unit_index=1..N`). Extract slide title, shapes/bullets in top-to-bottom spatial order, PowerPoint tables into `local_tables`, **speaker notes** (`slide.notes_slide`, labeled clearly as `"Speaker Notes"`), and embedded images/charts (OCR or flag `PARTIAL`).
5. **Image OCR Processor (`.png`, `.jpg`, `.jpeg`, `.tiff`, `.bmp`, `.webp`):** Validate/normalize with Pillow (`Image.verify()`, handle multi-frame `.tiff` as pages `1..N`, strip EXIF or log metadata safely). Run `orientation_pilot.verify_page_orientation_independently()` -> `RapidOCR` + `recover_infographic_text()` (or Docling `InputFormat.IMAGE`). Preserve `extraction_status="PARTIAL"` when charts/diagrams are detected so `answer.py` emits visual warnings unless Gemini Vision sidecar is run.
6. **CSV & Structured Data Processor (`.csv`, `.json`, `.xml`):**
   - **`.csv`:** Sniff delimiter & encoding (`utf-8-sig`, fallback `cp1252`/`latin-1`), treat header + rows directly as a structured `local_tables` entry (`unit_type="table"`), and pass straight to `chunker.chunk_local_table()` (preserving every column-to-value pair per row group instead of destroying CSV columns via plain-text splitting!).
   - **`.json`:** Pretty-normalize or flatten object/array paths (`key.subkey: value`) into logical blocks or tables (if list of homogeneous dicts) without blowing up token counts.
   - **`.xml`:** Parse exclusively with `defusedxml` (never standard `xml.etree`) to prevent XXE/billion-laughs attacks, converting repeating elements to structured key-value blocks/tables.
7. **Plain Text / Markdown / RTF Processor (`.txt`, `.md`, `.rtf`):**
   - **`.txt` / `.md`:** Decode safely with UTF-8 / BOM / encoding fallback. Parse Markdown headings (`#`) and pipe tables (`|...|`) using `_parse_markdown_blocks()` into `chunk_text_groups()` and `chunk_local_table()`.
   - **`.rtf`:** Strip RTF control codes (`striprtf`) into plain blocks; flag complex RTF tables as `PARTIAL` if table structure is lost.
8. **Nested Email / `.msg` Processor (Optional Phase 3):**
   - **Nested `.eml` (`message/rfc822`):** Call `email_processor.process_eml()` recursively up to strict depth limit (e.g., `max_depth=2`) and link to `parent_email_document_id`.
   - **`.msg`:** Extract headers/body/attachments with `extract-msg` / `olefile` inside the same quarantine/Defender scan pipeline.

### How Outputs Flow Into Existing Downstream Modules (Minimal Changes Required)
- **`chunker.py`:** Minimal changes—pass `unit_metadata` into `source_references` / `relationships`. Method A (Text), Method B (Tables), Method C (Visuals) already work unchanged.
- **`database.py`:** Keep `documents` + `chunks` tables intact! Use `document_type` (`docx`, `xlsx`, `pptx`, `csv`, `png`, etc.), keep `page_numbers` populated with `[unit_index]` (e.g., `[sheet_index]` or `[slide_index]` or `[1]`), and store `unit_type`, `unit_label`, and `mime_type` inside `documents.metadata` and `chunks.source_references`.
- **`search.py`:** Extend `parse_metadata_intent()` to recognize format keywords (`"spreadsheet"`, `"excel"`, `"word document"`, `"presentation"`, `"slide"`, `"csv"`, `"image"`), `"last slide"` / `"last sheet"`, and map `unit_index` citations cleanly. Existing `all-MiniLM-L6-v2` embeddings, `240`-WP windowing, FAISS `IndexIDMap2`, RRF, and context expansion work **with zero vector schema changes**.
- **`answer.py`:** Update `_format_display_source()`, `format_source_citation()`, and `build_grouped_citations()` to read `unit_type`/`unit_label` (e.g., `[budget.xlsx, Sheet "Summary"]`, `[deck.pptx, slide 4]`, `[invoice.png, image]`) instead of hardcoding `"page X"` for all non-email files.

---

## 7. Suggested Libraries and Their Purpose

Many suitable libraries are **already installed** in the system Python environment (verified via `pip list`), while a few missing ones would need approval before installing:

| Format / Capability | Suggested Library | Already Installed? | Purpose & Notes |
|---|---|---|---|
| Magic-byte & MIME validation | `filetype` (`1.2.0`) | **Yes** | Inspects file magic bytes independently of filename extension / MIME header. |
| Word (`.docx`) | `python-docx` (`1.2.0`) | **Yes** | Reads `.docx` paragraphs, headings, tables, and styles in body order. (`docling 2.158.0` is also installed.) |
| Excel (`.xlsx`) | `openpyxl` (`3.1.5`) | **Yes** | Streaming `read_only=True, data_only=True` reading of sheets, cached formula values, and cell number formats. |
| Legacy Excel (`.xls`) | `xlrd` (`2.0.2`) | **Yes** | Reads older binary `.xls` workbooks (without executing macros). |
| PowerPoint (`.pptx`) | `python-pptx` (`1.0.2`) | **Yes** | Reads slides, shapes, tables, and speaker notes. |
| Structured XML (`.xml`) | `defusedxml` (`0.7.1`) | **Yes** | Safe XML parsing immune to XXE and XML-bomb attacks. |
| Structured CSV / Tables | Python stdlib `csv` + `pandas` (`2.3.2`) | **Yes** | Delimiter sniffing, encoding handling, tabular normalization. |
| Images | `pillow` (`11.3.0`), `rapidocr` (`3.10.1`), `tifffile` (`2025.5.10`), `opencv-python` (`4.12.0.88`) | **Yes** | Image verification, multi-page TIFF frame extraction, orientation fix, OCR. |
| RTF (`.rtf`) | `striprtf` | **No** *(not installed)* | Lightweight pure-Python RTF-to-text converter. |
| Outlook `.msg` | `extract-msg` *(note `python-oxmsg 0.0.2` and `olefile 0.47` are installed)* | **No (`extract-msg`)** | Needed only if legacy Outlook `.msg` attachments must be parsed cleanly; `python-oxmsg` is already present via Docling. |
| `.7z` / `.rar` Archives | `py7zr` / `rarfile` | **No** *(not installed)* | High risk / low priority; recommend keeping unsupported initially. |

---

## 8. Security Considerations

Supporting arbitrary business attachments dramatically increases attack surface. All security gates must run **before** any format-specific parser opens a file:

| Security Control | Current State in Code | Required Enhancements for Multi-Format Support |
|---|---|---|
| **Malware Scanning** | **Implemented** (`security.py:scan_file` via `MpCmdRun.exe -DisableRemediation`) for PDF attachments only. | Keep mandatory Defender scan for **every** saved attachment (plus unpacked archive members before any parser runs). |
| **MIME & Magic-Byte Validation** | **Partial:** Checks `b"%PDF"` only (`email_processor.py:139`). Trusts non-PDF exclusion. | Verify **true magic bytes** (`filetype.guess()`) + OOXML ZIP internals (`word/`, `xl/`, `ppt/`) against the claimed extension and MIME header. Flag/reject dangerous mismatches (e.g., an `.exe` MZ header or `.html` disguised as `.pdf`/`.docx`). |
| **Executable & Active-Content Blocking** | Implicitly ignored because only `.pdf` is saved. | Maintain an explicit **denylist** for executables/scripts (`.exe`, `.dll`, `.bat`, `.cmd`, `.ps1`, `.vbs`, `.js`, `.msi`, `.scr`, `.hta`, `.jar`) **and** macro-enabled Office containers (`.docm`, `.xlsm`, `.pptm`) or reject/strip VBA macro streams (`vbaProject.bin`). **Never execute macros, scripts, DDE links, or embedded OLE objects.** |
| **File Size & Resource Limits** | **Missing:** `part.get_payload(decode=True)` decodes arbitrarily large attachments into memory (`email_processor.py:130`). | Enforce configurable per-attachment max size (e.g., 25–50 MB), total upload size, max pages/sheets/rows per document, and streaming writes to disk so an 8 GB RAM host cannot OOM. |
| **ZIP Archive Extraction & ZIP Bombs** | **Not implemented** (`.zip` ignored). | If `.zip` support is ever added: use `zipfile`, reject encrypted entries, block Zip Slip (`..` / absolute paths), limit max recursion depth (`<= 1–2`), max file count, max uncompressed size, and compression ratio (`e.g. <= 100:1`) before writing bytes; scan every extracted child via Defender before parsing. |
| **Password-Protected / Encrypted Files** | PDF checks `doc.is_encrypted` (`document_processor.py:68`). | Catch encrypted OOXML/ZIP/PDF cleanly without crashing, record status `ENCRYPTED_UNREADABLE` / `FAILED`, and surface a clear limitation warning (`"Password-protected file skipped"`). |
| **Corrupted Files & XXE** | PDF errors are caught per-attachment (`main.py:595-599`). | Wrap every parser in `try/except`, validate images with `Image.verify()`, use `defusedxml` instead of standard `xml.etree` for XML/OOXML inspection, and ensure malformed files fail safely without halting the rest of the email. |
| **Temporary Files & Quarantine** | Uploads isolate cleanly by email SHA-256 (`data/uploads/<sha16>/`), and `atomic_write_json` cleans `.tmp` files. | Quarantine blocked/malicious attachments separately (or delete/mark `QUARANTINED` with metadata preserved) so failed/blocked files are never mixed with verified workspace artifacts; clean temp decode buffers in `finally:` blocks. |

---

## 9. Phased Implementation Roadmap

### Phase 0: Honest Visibility & Safety Guardrails (Pre-requisite)
- **Goal:** Stop silently dropping unsupported attachments and add size + magic-byte checks before adding new parsers.
- **Changes:**
  - `email_processor.py`: Record **all** MIME attachments in a separate `"skipped_attachments"` (or `"unsupported_attachments"`) list with filename, MIME type, size, and SHA-256; add configurable max attachment size guard.
  - `main.py` & `app.py`: Store unsupported-attachment notices in email metadata/warnings and display them clearly in Streamlit (`"Skipped unsupported attachment 'forecast.xlsx' (unsupported format)"`) so users and RAG know something exists that wasn't indexed.
  - **New dependencies:** None (`filetype` already installed).

### Phase 1: High-Value Text, Spreadsheet, & Word Business Formats (`.txt`, `.md`, `.csv`, `.docx`, `.xlsx`)
- **Goal:** Cover ~85–90% of common business email attachments while reusing Stage 10 chunking + PostgreSQL + FAISS.
- **Changes:**
  - Create a modular `format_processors.py` (or extend `document_processor.py`) with:
    - Plain text / Markdown processor (`.txt`, `.md`)
    - CSV structured table processor (`.csv`)
    - Word processor (`.docx` using `python-docx`)
    - Excel sheet-by-sheet processor (`.xlsx` using `openpyxl` read-only `data_only=True`; optional `.xls` via `xlrd`)
  - `email_processor.py`: Allowlist MIME/magic-byte check for Phase 1 extensions + Defender scan in `main.py`.
  - `main.py`: Replace PDF-only call in `process_email_file()` with a format router returning `canonical_page_v1`-compatible units (`unit_metadata`).
  - `answer.py` & `search.py`: Update citations to render `sheet` / `table` / `section` labels instead of `"page X"` when `unit_type != "page"`, and add format keywords in `parse_metadata_intent()`.
  - **New dependencies:** **Zero** (`python-docx`, `openpyxl`, `xlrd`, `pandas`, `filetype`, `defusedxml` are already installed).

### Phase 2: Presentations, Images, & Structured Data (`.pptx`, `.png`/`.jpg`/`.tiff`/`.bmp`/`.webp`, `.json`, `.xml`, `.rtf`)
- **Goal:** Support slide decks, scanned image attachments/screenshots, inline email images, and structured feeds.
- **Changes:**
  - Add `.pptx` processor (`python-pptx`) extracting slides + tables + speaker notes (`unit_type="slide"`).
  - Add Image OCR processor reusing `orientation_pilot.py` + `RapidOCR` + `recover_infographic_text()` (plus optional `gemini_vision.py` hook when charts/infographics are detected).
  - Add `.json` and `defusedxml` `.xml` formatters, and `.rtf` text stripping.
  - Optional: extract `cid:` inline images from HTML emails cleanly while filtering tiny <10 KB email signature logos/icons.
  - Optional: enable standalone file upload in `app.py` alongside `.eml`.
  - **New dependencies:** Only `striprtf` if `.rtf` is included (`python-pptx`, `pillow`, `rapidocr`, `tifffile`, `defusedxml` are already installed).

### Phase 3: Nested Emails (`.eml`, `.msg`) & Hardened `.zip` Archives
- **Goal:** Handle forwarded `.eml`/`.msg` chains and safe `.zip` bundles.
- **Changes:**
  - Recursive `.eml` parsing (`message/rfc822`, `max_depth=2`) + `.msg` parser (`extract-msg` / `python-oxmsg`), preserving parent-child email thread metadata.
  - Strict ZIP extraction sandbox: ZIP-bomb limits (size/ratio/count), Zip Slip path check, mandatory per-entry Defender scan before parsing.
  - **New dependencies:** `extract-msg` (if `.msg` needed cleanly).

### Formats Recommended to Remain Unsupported Initially
- **`.rar` and `.7z`:** Require non-standard decompression libraries/binaries and expand archive-bomb / malware-evasion risk for low business ROI compared to `.zip`.
- **Legacy binary `.doc` and `.ppt`:** Proprietary OLE2 binary formats are fragile in pure Python without LibreOffice/COM automation and carry higher macro/exploit risk (`docx`/`pptx` cover modern Office).
- **Macro-enabled `.docm`, `.xlsm`, `.pptm` & executables/scripts:** Reject outright or strip macros strictly (`read_only` XML values only) for security.

---

## 10. Testing Requirements

Before shipping any new format support, add automated tests covering:
1. **Format Matrix & Routing Tests:** Verify allowed formats extract into expected `unit_type`s and disallowed formats (`.exe`, `.bat`, `.xlsm`, `.rar`) are blocked/logged with clear warnings rather than silently dropped.
2. **Magic-Byte & Mismatch Security Tests:** Rename a `.docx` or `.exe` to `.pdf` (and vice versa), verify MIME/magic-byte validation catches the spoofing, and verify Windows Defender (`security.scan_file`) executes on every accepted attachment before extraction.
3. **ZIP Bomb / Traversal / Encryption Tests:** Synthetic Zip Slip (`../evil.txt`), compressed-ratio bomb, corrupted OOXML/image/PDF bytes, and password-protected `.pdf`/`.xlsx`/`.docx` all fail gracefully without crashing the pipeline or polluting PostgreSQL/FAISS.
4. **Structure & Fidelity Tests:**
   - `.xlsx`: Multi-sheet workbook preserves sheet names, cached formula values, numeric signs/units, and repeats column headers across `table_row_group` chunks.
   - `.csv`: Multi-column CSV preserves row-to-header pairing (`Col: Val`) rather than generic prose splitting.
   - `.docx` & `.pptx`: Reading order of headings/tables/notes preserved.
   - `.png`/`.jpg`: Rotated scanned invoice/receipt triggers orientation correction + OCR and marks `PARTIAL` uncertainty when appropriate.
5. **E2E Multi-Format RAG & Citation Regression Tests:** Upload an `.eml` containing mixed attachments (e.g., `.pdf` + `.xlsx` + `.docx` + `.csv` + rejected `.exe`), ask cross-document questions, verify citations render accurate sheet/slide/page labels, and run existing `Financial.pdf` regression checks (`Stage 11`, `Stage 12.3`, `Stage 14`, `Stage 15–18`, `Q5`, `Q6`) to ensure zero breakage.

---

## 11. Final Recommendations

1. **First fix silent dropping (Phase 0):** Before adding any new parser, surface skipped/unsupported attachments in `email_processor.py`, `main.py`, and `app.py` so users are immediately warned when an email contains an `.xlsx` or `.docx` that wasn't indexed.
2. **Prioritize Phase 1 (`.docx`, `.xlsx`, `.csv`, `.txt`, `.md`) using already-installed libraries:** Zero new pip installs are needed because `python-docx`, `openpyxl`, `xlrd`, `pandas`, `filetype`, and `defusedxml` are already in the environment.
3. **Preserve table/sheet/slide structure—never flatten everything to plain text:** Route `.xlsx` sheets and `.csv` files directly into `chunker.chunk_local_table()` (Method B) so `answer.py`'s `Decimal` verification and column-alignment guards keep working out of the box.
4. **Update citation labels beyond `"page X"`:** Add `unit_type` / `unit_label` formatting in `answer.py` and `search.py` so Excel sheets, PowerPoint slides, and images cite accurately.
5. **Never sacrifice security gates for convenience:** Every future attachment and extracted ZIP entry must pass size limits, magic-byte validation, macro/executable rejection, and Windows Defender scanning before touching any parser.
