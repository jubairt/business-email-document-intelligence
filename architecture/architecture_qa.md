# Architecture Q&A — Explained Simply

Simple, everyday explanations for every question about how this system works under the hood (with zero code dumps).

---

## 1. How do Streamlit and FastAPI work together in this project?

Think of **`main.py`** as the **shared kitchen**, while **Streamlit (`app.py`)** and **FastAPI (`main.py` web endpoints)** are **two separate order counters**:

- **Streamlit does NOT call FastAPI over the internet/HTTP.** Instead, Streamlit imports `main` directly in Python and calls its functions (`process_uploaded_email_bytes` and `ask_question`).
- **FastAPI** wraps the *exact same* `ask_question` function inside HTTP endpoints (`/health` and `/ask`) so external apps, Postman, or scripts can also ask questions over the network.
- **Why this helps:** You write the search and answer logic **once** in `main.py`, and both the web UI (Streamlit) and the REST API (FastAPI) use the exact same pipeline.

---

## 2. Why did we use FAISS instead of `pgvector` here?

Both store vectors, so why pick FAISS CPU?

1. **Windows 11 without Docker:** Installing PostgreSQL's `pgvector` extension natively on Windows often requires C++ build tools or Docker. `faiss-cpu` installs cleanly as a standard Python package on Windows 11 + Python 3.10.
2. **8 GB RAM friendly:** FAISS keeps a tiny, fast index file on disk (`data/vector_index/chunks.faiss`) and loads cleanly into RAM on CPU without turning PostgreSQL into a heavy vector engine.
3. **Zero database risk:** PostgreSQL stays 100% focused on what it does best (safe tables, ACID transactions, JSONB filtering, and keyword search). Even if the FAISS index file gets corrupted on disk, we can rebuild it anytime directly from PostgreSQL.

---

## 3. How does PostgreSQL store chunks and manage columns?

PostgreSQL keeps **two clean tables**:

1. **`documents` table (1 row per email or attachment):**
   - Stores basic identity: `document_id`, `original_filename`, `document_type` (`pdf`, `eml`, `docx`, `xlsx`, `csv`, `txt`, `md`), `total_pages` (or sheet count for Excel), `source_hash`, and a flexible `metadata` box.
2. **`chunks` table (many rows per document, linked by `document_id`):**
   - **Fixed columns** for fast filtering and sorting: `chunk_id`, `parent_id`, `content_type` (`text`, `table`, `visual`), `chunk_type`, `content` (the actual text), `section_title`, and `page_numbers` (array like `[7]`).
   - **Flexible `JSONB` columns** for rich details: `source_references` (email sender, parent email link, sheet metadata), `relationships` (headers, units, sheet names, footnotes), `bounding_boxes`, `quality_status`, and `extraction_provenance`.
   - **Why mix fixed columns + JSONB?** Different file formats carry different extra details (Excel has `sheet_name`; emails have `message_id`; PDFs have bounding boxes). Fixed columns keep searches fast, while JSONB stores format-specific details cleanly without needing 50 extra empty columns!
   - If a document is deleted from `documents`, `ON DELETE CASCADE` automatically cleans up all its chunks too.

---

## 4. How are FAISS and PostgreSQL connected, and what do they gain?

Think of **PostgreSQL as the library**, and **FAISS as the quick topic locator**:

- **FAISS does NOT store the full text.** It only stores:
  - A `vector_id` (number)
  - A `384`-number embedding (the meaning fingerprint)
  - A lookup map (`faiss_mapping.json`) linking that vector back to a PostgreSQL `chunk_id`.
- **When you search:**
  1. FAISS finds the top matching `vector_id`s by meaning -> maps them to `chunk_id`s.
  2. PostgreSQL finds the top matching `chunk_id`s by exact keywords.
  3. The system merges both lists, then asks PostgreSQL to hand over the **full chunk text, table headers, page/sheet numbers, and quality warnings**.
- **What they gain together:** Neither alone is complete. FAISS understands *meaning* ("profit drop" ≈ "earnings fell"), while PostgreSQL understands *exact words/codes* (`INC-7742`, `£65bn`, `V-205`) and stores all safety/source metadata safely.

---

## 5. Making sense of "Fast updates without starting over" & "Crash-safe file writes"

### A. "Fast updates without starting over"
Suppose you already indexed a 254-page PDF (`1,464` chunks), and today you upload 1 short email (`2` new chunks).
- Instead of wiping FAISS and re-calculating embeddings for all `1,464` old chunks (which takes time on a CPU), PostgreSQL gives each chunk a content hash (like a digital fingerprint).
- When `sync_faiss_index()` runs, it checks fingerprints:
  - Old chunks with the **same fingerprint** are skipped untouched.
  - Only **new or changed chunks** are turned into vectors and added into FAISS. Deleted chunks have their vector IDs removed.

### B. "Crash-safe file writes"
Imagine your laptop loses power *halfway through* saving `chunks.faiss`. Half-written files get corrupted and refuse to open!
- To prevent this, the system **never overwrites the live file directly**.
- Step 1: Write everything into a temporary `.tmp` file and force Windows to flush it to disk.
- Step 2: Test reading the `.tmp` file to prove it isn't broken.
- Step 3: Move the old live files into a backup folder (`_previous_valid/`).
- Step 4: Rename `.tmp` to the real filename instantaneously (`os.replace`). If anything fails at steps 1–3, the live index remains untouched!

---

## 6. Explaining "Real file signatures are checked to catch disguised files"

Every file on your computer has **two identities**:
1. Its **filename extension** on the outside (like `report.docx`) — anyone can right-click and rename `virus.exe` to `report.docx`!
2. Its **file signature ("magic bytes")** on the inside — the very first few hidden bytes of the file data:
   - Real Windows `.exe` files always start with bytes `MZ`.
   - Real `.pdf` files start with `%PDF`.
   - Real `.docx` and `.xlsx` files are actually ZIP packages (`PK...`) containing specific XML folders (`word/document.xml` or `xl/workbook.xml`) — and if they contain `vbaProject.bin`, they secretly hold VBA macros!
   - Real plain text / `.csv` files shouldn't contain raw `00` binary NUL bytes.

Before opening any attachment with Word, Excel, or PDF libraries, our validator peeks at the **inside bytes** (using `filetype` + ZIP/prefix checks). If someone renamed an `.exe` or binary file to `.docx` or `.csv`, the inside signature exposes the trick and **blocks the file immediately**.

---

## 7. How are emails and attachments linked together? What about in the consolidated file?

Let's separate the two cases clearly:

1. **In the Stage 9 consolidated dataset (`data/canonical_dataset/`):**
   - That consolidated folder was built specifically for the **254 pages of `Financial.pdf`**. It stores `Financial.pdf`'s pages cleanly (`document_id = fe89016601a8cee2`).
2. **In PostgreSQL (`documents` & `chunks` tables) across multiple emails and multiple attachments:**
   - **Every `.eml` email** gets its own `document_id` (from its SHA-256 hash). Its metadata stores `attachment_document_ids` — a list pointing **downward** to all attachments that came inside that email.
   - **Every attachment** (PDF, DOCX, XLSX, CSV, TXT, MD) gets its own `document_id`. **Every chunk** saved from that attachment carries a `parent_email` object inside its `source_references` (`email_document_id`, `email_subject`, `sender`, `date`, `message_id`) — pointing **upward** to the exact email that sent it.
   - **Multiple emails in a conversation** store `message_id`, `in_reply_to`, and `references` headers so replies link into a thread cleanly without mixing up separate emails that happen to share similar subjects.

---

## 8. Why RapidOCR on ONNX instead of heavier OCRs?

- Heavy OCR models (like PaddlePaddle GPU stacks, large TrOCR transformers, or running Vision LLMs on every page) require either a dedicated GPU or huge RAM + very slow minutes-per-page runtime.
- Your system runs on **Windows 11, Intel i5 CPU, and 8 GB RAM with no GPU**.
- **RapidOCR running on ONNX Runtime (`onnxruntime` CPU)** is a super lightweight, compiled C++ inference runtime that uses low RAM (~1 GB peak even alongside Docling layout analysis) and recognizes printed text + bounding boxes reliably on a normal laptop CPU.

---

## 9. How does it know when to use Docling? How do Docling and RapidOCR work together?

Not every file or PDF page needs heavy OCR!

### When Docling runs vs when it doesn't:
1. **Non-PDF files (`DOCX`, `XLSX`, `CSV`, `TXT`, `MD`):** Docling is **never used**. Dedicated Python readers (`python-docx`, `openpyxl`, `csv`) read their structure directly and much faster.
2. **PDF files:** First, **PyMuPDF (`profile_pdf`) peeks at each page** to count selectable digital characters, fonts, images, and drawings:
   - **During live `.eml` PDF uploads (`main.py`):** If a page already has `30+` real selectable text characters, it **skips Docling** and reads cleanly with PyMuPDF. Only scanned/image pages (`under 30` characters) run **Docling + RapidOCR**.
   - **For the static `Financial.pdf` corpus:** Because Financial.pdf mixed vector-drawn text, rotated tables, and embedded charts, all `254` rendered pages were processed through Docling + RapidOCR.

### How Docling and RapidOCR work together:
Think of **Docling as the "Architect"** and **RapidOCR as the "Eyes"**:
- **RapidOCR (Eyes):** Scans the PNG page image to find boxes containing letters and numbers, and reads what the characters say.
- **Docling (Architect):** Uses those OCR detections plus layout/table-structure models to figure out reading order, headings, paragraph blocks, and **which numbers belong in which table column and row**.
- *(When Docling still hits a tough infographic/image placeholder or low text `< 150` chars, our code also runs RapidOCR directly to recover extra vertical/visual text blocks.)*

---

## 10. How can it detect infographic or chart regions and send them to Gemini?

First, an honest note on where this runs today: this pipeline (`region_assessor.py` + `gemini_vision.py`) **was built and used on the `Financial.pdf` corpus** (for new live `.eml` PDF uploads, hooking it in automatically is planned for Phase 2).

Here is **how it detects** chart and infographic regions:
1. **Signs left behind by local tools:**
   - Docling drops an `<!-- image -->` placeholder where a graphic couldn't be converted to Markdown text.
   - Or RapidOCR recovers scattered text boxes inside an image with very little narrative prose (`< 150` chars).
   - Or PyMuPDF sees heavy vector drawings / embedded images (`drawing_count`, `image_count`).
   - OpenCV (`detect_visual_containers`) also detects colored boxes, cards, and graphic panels.
2. **Region Grouping & 7 Quality Checks (`region_assessor.py`):**
   - Instead of sending 12 tiny numbers separately to Gemini, `region_assessor.py` groups the whole chart, flowchart, bubble diagram, or KPI infographic into **one parent region** (with child items inside).
   - It checks 7 rules: OCR token confidence (`< 0.85`), garbled rotated axis text, disconnected visual reading order, missing legend/arrow relationships, and flagged table errors.
   - If a region is a chart/infographic/diagram or unverified image placeholder that OCR cannot understand reliably, it marks the region **`GEMINI_REQUIRED`**.
3. **Sending to Gemini (`gemini_vision.py`):**
   - Only those flagged pages/cropped regions are sent as upright PNG images to **Gemini 2.5 Flash**, asking for structured JSON (labels, values, legend links, flow arrows) — keeping API cost tiny while capturing complex visuals.

---

## 11. What does PyMuPDF do, and how did we split the PDF into images?

**PyMuPDF (`pymupdf`)** is the fast C-powered PDF toolbox used before any heavy AI runs:
1. **Validates the PDF:** Checks if the file exists, isn't corrupted, isn't password-locked, and counts physical pages.
2. **Profiles each page:** Checks page dimensions, whether rotation metadata is set, and counts text chars vs images vs vector drawings.
3. **Reads digital text & simple tables** cleanly on born-digital PDF pages.
4. **Splits the PDF into images (`render_pdf_pages`) safely for 8 GB RAM:**
   - Loops through pages **one by one** (Page 1 -> save `page_001.png`, Page 2 -> save `page_002.png`, ... at `200 DPI`).
   - Right after saving each PNG, it **clears the page image from memory (`pix = None`)** before rendering the next page—so even a 254-page PDF never spikes laptop RAM!

---

## 12 & 13. What chunking techniques are used, and how does the system choose which one?

Inside `chunker.py` (`chunk_single_page`), every page/unit is sorted into **4 smart chunking methods** based on what kind of block each piece is:

1. **Method A — Structure-Aware Text Chunking (`text`):**
   - **When used:** For headings, normal paragraphs, bullet lists, and plain OCR text blocks (and email bodies).
   - **How it works:** Groups paragraphs under their active `#` heading and splits oversized sections cleanly at paragraph/sentence edges so chunks stay at or below **`180` WordPiece tokens**.
2. **Method B — Header-Aware Table Chunking (`table`):**
   - **When used:** Automatically chosen whenever structured `local_tables` exist on the page/sheet/CSV. (When `local_tables` already exist, duplicate raw Markdown table text blocks are skipped so tables aren't chunked twice!)
   - **How it works:** Small tables (`<= 10` rows) stay in **one complete chunk**. Bigger tables split into **`8`-row groups**, and **every group repeats the Table Title, Worksheet Name, Units (`£m`, `%`), Column Headers, and Footnotes** so no row ever loses its column name!
3. **Method C — Visual / Chart Grouping (`visual`):**
   - **When used:** Automatically used whenever Gemini Vision sidecars (`gemini_reconstructions`) are attached to that page.
   - **How it works:** Keeps chart titles, x/y axes, legends, KPI label-value pairs, and diagram arrows together (up to `36` elements per chunk).
4. **Method D — Unknown Element Preservation (`unknown`):**
   - **When used:** Safety fallback if an unexpected block type appears — keeps the content instead of throwing it away.

---

## 14. Explaining "Small search windows prevent silent data loss (240 tokens vs 256 limit)"

Imagine your embedding model (`all-MiniLM-L6-v2`) is a reader who **automatically closes the book after reading 256 word-pieces**!
- Suppose a dense financial table chunk is `500` word-pieces long.
- If you feed the whole `500`-token chunk to MiniLM at once, MiniLM encodes the first `256` tokens and **silently throws away tokens 257–500**! Then searching for a row near the bottom of that table will **never find it** by meaning!
- **Our fix (`build_chunk_windows`):** Before storing into FAISS, any chunk longer than **`240` word-pieces** is cut into **overlapping mini-windows** (e.g., Window 1 = rows 1–5, Window 2 = rows 5–9) — AND each window copies the **section heading or table header** at the top!
- So **every single row** gets a valid vector in FAISS, while PostgreSQL still stores the complete chunk unsplit!

---

## 15. Explaining "Reciprocal Rank Fusion (RRF, k = 60)"

When we search, we get **two very different scorecards**:
- **FAISS** gives cosine similarity scores between `0.0` and `1.0` (e.g., `0.58`).
- **PostgreSQL Keyword Search** gives text-rank scores like `1.84` or `0.12`.

You **cannot** simply add `0.58 + 1.84` because they are on totally different scales (like adding meters and kilograms!).

**Reciprocal Rank Fusion (RRF)** solves this using **positions (ranks)** instead of raw scores:
$$\text{RRF Score} = \frac{1}{60 + \text{rank in FAISS}} + \frac{1}{60 + \text{rank in Keyword Search}}$$

- **Why `+ 60` (`k = 60`)?** Adding `60` prevents rank #1 (`1/61 = 0.0164`) from wildly overpowering rank #2 (`1/62 = 0.0161`) or #3, so a chunk that ranks decently in **BOTH** searches (`#3` in FAISS + `#3` in Keywords = `0.0159 + 0.0159 = 0.0318`) beats a lucky #1 match from only one search (`0.0164`)!
- **Tie-breaker:** If a chunk came from the **user's exact original question** vs a Gemini rephrased query, the original-question match wins the tie.

---

## 16. How does an email matter when asking questions? Why do instructions inside emails matter?

In real business workflows, attachments don't tell the whole story — **the email tells you how to use the attachment!**

For example, in your test thread (`Financial_Review_Incoming_Email.eml`):
- Earlier email (Dec 1): *"Use Core Department and Agencies figures."*
- Later reply (Dec 3): *"For our internal review, use Departmental Group figures, not Core... My earlier request is withdrawn... Internal deadline is 8 Dec 2026... Please do not claim the review is approved."*

Because **every email body and header is ALSO chunked and indexed into PostgreSQL and FAISS**:
1. When you ask a question, retrieval pulls **both** the numbers from the attachment (PDF/XLSX/DOCX) **and** the manager's rules/questions/deadlines from the email chunks.
2. In `answer.py`, strict chronology rules check the dates inside quoted vs latest emails so the AI follows the **withdrawing/updated rule** (`Group` instead of `Core`), preserves unaffected instructions, and refuses to falsely say a review is approved when the email says approval is still missing!

---

## 17. Explaining "Fetching surrounding context (up to 10 helper chunks)"

Sometimes the top search hit gives you **just the middle of a story** — for instance:
- You found **Row Group 2** of a table, which has numbers like `(7,147)`, while the **unit (`£m`)** was in Part 1 and the **footnote explaining restatement** was at the bottom!
- Or you found a **chart** on page 50, while the **paragraph explaining what the chart means** sits right below it on page 50!
- Or you found an **email reply**, while the **earlier email it answered** is another `.eml` row in PostgreSQL!

So after finding the top 5 main chunks, `expand_retrieved_context()` asks PostgreSQL for **up to 10 connected helper chunks**:
- For **tables:** Part 1 headers/units, footnote parts, ±1 neighboring row groups, and matching explanatory prose on the same page.
- For **visuals/charts:** parent summary, axes/legends, and co-located text on the same page.
- For **text:** same parent section or same heading within ±1 page.
- For **emails:** email intro/header, attachment summary reference, and up to `2` thread emails linked strictly via technical email IDs (`Message-ID`, `In-Reply-To`, `References`) — **never guessing links just because two emails have similar Subject lines**.

*(Planned for Phase 2: automatically jumping from an attachment chunk back up to its parent email, and trying a lightweight CPU reranker.)*

---

## 18. How does it determine Extraction Quality?

1. **Scanned / OCR PDF pages (`document_processor.py`):**
   - Zero text extracted -> **`FAILED`**.
   - `verify_table_financial_numbers()` finds math subtotal errors, non-verifiable rows, or blurry OCR numbers -> **`NEEDS_REVIEW`**.
   - Missing chart values or unread `<!-- image -->` graphic placeholders -> **`PARTIAL`**.
   - Otherwise -> **`COMPLETE`**.
2. **Non-PDF files (`DOCX`, `XLSX`, `CSV`, `TXT`, `MD`):**
   - Corrupt, empty, or password-locked -> **`FAILED`**.
   - Empty Excel sheets skipped or hit 5,000-row limit -> **`PARTIAL`**.
   - Readable text/tables extracted -> **`COMPLETE`**.
3. **Never hidden downstream:** Chunks copy this status verbatim (`PARTIAL`/`NEEDS_REVIEW` are never upgraded to `COMPLETE`), `answer.py` prints warning banners whenever an answer uses a `PARTIAL`/`NEEDS_REVIEW` source, and Streamlit's debug panel displays each chunk's exact extraction status.

---

## 19. How does it determine Retrieval Quality?

1. **Offline 30-Question Benchmark (`Recall@K` & `MRR@5`):**
   - **Recall@1 / @3 / @5:** How often the exact right chunk appeared in the top 1, 3, or 5 results. Hybrid search (`FAISS + PostgreSQL FTS + RRF`) raised **Recall@5 from 90.00% to 96.67%** and **Recall@1 from 63.33% to 73.33%** (fixing blind spots like short tables, where FAISS alone only got 40% Recall@1).
   - **MRR@5:** How close to rank #1 the first right chunk appeared — improved from **0.7367 to 0.8261**.
   - **Zero empty retrievals (`0/30`)**, plus latency (`~703 ms`) and memory (`~513 MB` RSS) tracking.
2. **Every Live Query Safeguards:**
   - Tracks `faiss_score`, `fts_score`, `rrf_score`, and `metadata_boost` (relevance-gated at `>= 0.30` FAISS score or keyword hit).
   - Warns if an explicit filter failed to match any file, warns if chunks hit the `36,000`-char limit, stops with `INSUFFICIENT_EVIDENCE` if nothing useful came back, and lets you inspect exact search sources (`both`, `semantic`, `full_text`) inside **Show developer / debug evidence**.
