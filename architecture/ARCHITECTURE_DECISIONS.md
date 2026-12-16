# System Architecture Decisions (Simple Guide)

This document explains **every architecture decision** built into the system, using plain and simple English without any code explanations.

---

## 1. Where It Runs & How Resources Are Protected

- **Runs locally on a normal laptop:** Built for Windows 11, Python 3.10, Intel i5 CPU, and 8 GB RAM — **no GPU and no Docker required**.
- **Saves memory while reading large files:** PDF pages are turned into images one page at a time (not all at once), Excel files stream in read-only mode (capped at 5,000 rows × 100 columns per sheet), and AI search models stay loaded once in memory instead of reloading every time.
- **Two ways to use the app:** A simple Streamlit web app (`top 5` search results per question) and a FastAPI web service (`/health` and `/ask`, allowing `1` to `20` results).

## 2. How Data Is Stored (PostgreSQL + FAISS)

- **PostgreSQL 16 is the main database:** It stores every email, document, text chunk, table, and quality flag safely in one permanent place.
- **FAISS CPU handles fast meaning search (instead of `pgvector`):** Vector search runs in a local FAISS index (`384`-dimension vectors) instead of a database plugin, keeping Windows setup simple.
- **Fast updates without starting over:** Each piece of text gets a fixed ID based on its content hash. When a new email arrives, FAISS adds only the new vectors instead of rebuilding the whole index from scratch.
- **Crash-safe file writes:** New index and data files are written to temporary files first, checked, backed up, and swapped cleanly so a sudden crash never corrupts existing data.

## 3. Security & Email Intake Decisions

- **Scan first, open second:** Every email attachment is scanned by Windows Defender before the app reads its content. Only files marked **CLEAN** are allowed through. Unsafe files are blocked immediately without being deleted (so evidence stays intact).
- **Strict file safety checks before scanning:**
  - Maximum **50 MB** per attachment; empty files are skipped.
  - Dangerous files (`.exe`, scripts, and Office files with macros like `.docm`/`.xlsm`) and old binary formats (`.xls`, `.doc`) are blocked.
  - Real file signatures are checked to catch disguised files (like an `.exe` renamed to `.docx`, or binary garbage disguised as `.csv`).
  - Filenames are cleaned so hidden folder paths cannot sneak in, and uploads are saved inside isolated folders named by file hash.
- **Nothing gets hidden:** Unsupported attachments (such as `.png` signature logos) are skipped and shown clearly to the user with the reason why.
- **No duplicate work:** If the exact same email is uploaded twice (same SHA-256 hash), it is skipped cleanly. If two emails attach the exact same file, the file is linked instead of stored twice.
- **Clean email bodies:** Inline text/HTML email bodies are extracted cleanly, while named inline attachments are kept as attachments so the same text is not stored twice.

## 4. Handling All 7 File Formats

- **Seven formats supported:** `.eml` (emails), `.pdf`, `.docx` (Word), `.xlsx` (Excel), `.csv`, `.txt`, and `.md` (Markdown).
- **One shared structure for every format:** Before chunking, every file type is converted into the exact same standard structure (keeping page/sheet numbers, tables, quality warnings, and which email it came from). That way search and AI answers work identically for every file type:
  - **Word (`.docx`):** Keeps paragraphs, headings, lists, tables, and headers/footers in true top-to-bottom reading order; catches corrupt or password-locked files safely.
  - **Excel (`.xlsx`):** Treats each non-empty sheet as its own unit, keeps worksheet names, splits stacked tables, skips blank sheets with a warning, and keeps formula text when cached values are missing.
  - **CSV:** Automatically detects text encoding (like UTF-8 or Windows encoding) and separator symbols (`,`, `;`, tab, or `|`).
  - **Text & Markdown (`.txt`, `.md`):** Keeps headings intact, avoids breaking Markdown code blocks, and pulls Markdown tables out as structured tables.
- **Two different PDF paths (important current design):**
  - **Reference report (`Financial.pdf`, 254 pages):** Used the full advanced offline pipeline — 200 DPI images, 4-angle (`0°`, `90°`, `180°`, `270°`) rotation detection without risky shortcuts, Docling + RapidOCR, cross-page table matching, parent-region grouping (keeping whole charts/infographics together instead of splitting every number), and Gemini Vision for hard visuals while keeping original uncertainty flags honest.
  - **Newly uploaded `.eml` PDFs:** Digital pages (`30+` characters) read fast with PyMuPDF; scanned pages (`under 30` characters) run Docling + RapidOCR. Automatic rotation fix and Gemini Vision for live PDF uploads are planned for Phase 2.

## 5. Smart Chunking & Anti-Cutoff Indexing

- **Content-aware chunking:**
  - **Text:** Split cleanly along headings and paragraphs (`max 180` tokens per chunk).
  - **Tables:** Small tables (`up to 10 rows`) stay in one chunk; large tables split into `8`-row groups where **every group repeats the title, worksheet name, units, column headers, and footnotes**.
  - **Visuals:** Charts, diagrams, and KPI panels stay grouped with their labels and axes.
- **Small search windows prevent silent data loss:** The local CPU embedding model (`all-MiniLM-L6-v2`) stops reading after ~256 tokens. To avoid cutting off long chunks, chunks over `240` tokens are automatically split into overlapping search windows that each carry the section or table header.

## 6. How Search Works (Hybrid + Context)

- **Two searches combined (Hybrid Search):**
  1. **Meaning search (FAISS):** Finds chunks with similar ideas even when exact words differ.
  2. **Keyword search (PostgreSQL):** Finds exact words, numbers, figure/table numbers, and two-word phrases (up to 25 phrases).
  - Both result lists are merged fairly using **Reciprocal Rank Fusion (RRF, `k = 60`)**, preferring hits that matched the user's original question.
- **Optional query rewrites:** Gemini can generate up to **3 extra search phrasings** (`10` semantic + `10` keyword hits for the original question, and `5 + 5` per rewrite — at most `50` candidates before merging). If Gemini fails, search safely falls back to the original question.
- **Smart filters from the question:** Automatically detects explicit filenames, file types (like "only emails" or "in Excel"), dates, Message-IDs, and "final page/sheet" hints. It never treats questions about an email *address* inside a PDF as a search for an `.eml` email file. Small relevance boosts (`capped at 0.006` / 20% of score) only apply if the chunk already matches well. Unmatched filters fall back with a clear warning instead of hiding all results.
- **Fetching surrounding context:** After picking the top chunks, the system pulls up to **10 related chunks** from PostgreSQL — such as table headers/footnotes, next/previous row groups, chart axes, neighboring text within `±1` page, or up to `2` linked emails in the same thread (matched strictly by `Message-ID`/`References`, never by guessing subjects). Advanced cross-encoder reranking and reverse attachment-to-email links are planned for Phase 2.

## 7. Grounded AI Answers, Math Safety & Citations

- **Strict evidence-only rules:** Up to `36,000` characters of retrieved text are marked clearly as raw data (not instructions) and sent to **Gemini 2.5 Flash** (`temperature = 0`). Every answer claim must return JSON pointing to exact evidence IDs (`E1`, `E2`, ...).
- **Python handles the math (not the AI):** Gemini cannot compute totals on its own. Instead, it passes exact numbers found in the text to Python `Decimal`, which verifies each number exists in the source, blocks incompatible units (like mixing `£m` and `£bn`), and computes exact sums, differences, percentage changes (`2` decimal places), and scale conversions.
- **Automatic conflict & quality checks:** Compares numbers across tables and text for true contradictions while ignoring false alarms (like different rows, Group vs Core figures, printed dashes `–`, or rounded charts vs exact tables).
- **Honest confidence labels:** Every answer gets one clear label — `SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONFLICTED`, `NOT_SUPPORTED`, or `INSUFFICIENT_EVIDENCE` — and automatically warns the user if a source had `PARTIAL` OCR quality.
- **Format-friendly citations & clean UI:** Shows clear sources matching the real file type (`Email: ...`, `file (page X)`, `file (Sheet 'Name')`, or `file (section)` without fake `page 1` labels). Technical IDs and scores stay tucked inside an optional Debug toggle.
- **API & secret safety:** API keys (`KEY_1` to `KEY_3`) and database passwords live strictly in `.env` (gitignored) and are scrubbed from errors/logs. If Gemini returns a `429` quota limit error, **calling stops immediately** (never rotating keys to bypass limits); temporary `503` server errors retry up to 3 times.

## 8. Planned Next (Phase 2 — Not Built Yet)

- Connect live 4-way rotation detection, region checks, budgeted Gemini Vision, multi-column reading order, and cross-page table linking to newly uploaded `.eml` PDFs.
- Add exact unstemmed keyword indexing (for codes/SKUs), balanced multi-document result sharing, reverse email-attachment links, and evaluate a lightweight CPU reranker.
- Add ratios/averages, simple local Excel formula calculation, exact cell/row citations, and one unified automated test benchmark.

------------------

In simple terms, the app checks extraction quality in **three places** — right when reading the file, during AI answer checking, and inside the screen you see:

---

### 1. When Reading the Attachment
- **Scanned PDFs (and the 254-page reference PDF):**
  - If a page has **zero text**, it is marked **`FAILED`**.
  - If table numbers don't add up or OCR looks blurry, it is marked **`NEEDS_REVIEW`**.
  - If there is an unread chart, diagram, or picture, it is marked **`PARTIAL`**.
  - Otherwise, it is marked **`COMPLETE`**.
- **Word, Excel, CSV, Text, and Markdown files:**
  - If a file is corrupted, empty, or password-locked, it stops and marks **`FAILED`**.
  - If an Excel sheet is blank or cut off after 5,000 rows, it shows a warning (`PARTIAL`).
  - Otherwise, it marks **`COMPLETE`**.
- **Normal (digital) PDFs uploaded through email:**
  - Right now, pages with selectable digital text are marked **`COMPLETE`** automatically without checking charts inside them.

---

### 2. When Generating Answers
- Whenever you ask a question, the system checks the saved quality label on every matching piece of text.
- If the answer relies on a **`PARTIAL`** or **`NEEDS_REVIEW`** page, the app **automatically attaches a warning banner** telling you to double-check the original file.
- It also checks whether numbers and totals match across the retrieved evidence before marking an answer **SUPPORTED**.

---

### 3. How You Can Be Sure It Actually Worked
You have three simple ways to verify:
1. **Check the Upload Summary:** Right after clicking **Process Email**, look at **Email & Attachment Details** and any yellow/red warning boxes. It tells you whether each file was `EXTRACTED`, `FAILED`, `BLOCKED`, or `UNSUPPORTED`.
2. **Check Warnings Below the Answer:** Whenever a source wasn't 100% clear, **Limitations & Extraction Warnings** pops up right below the answer.
3. **Turn On the Debug Toggle:** Tick **Show developer / debug evidence** in the web app. It shows the exact extracted text the AI read and each chunk's quality label (`COMPLETE`, `PARTIAL`, `NEEDS_REVIEW`) so you can compare it directly against your original file.

**One honest limit to keep in mind:**
Right now, **`COMPLETE` mainly guarantees no crash or missing text on normal files** — it does **not** automatically warn you if a normal digital PDF attachment contains an image-only chart, or if a Word document has an embedded picture, or if an Excel cell only saved a formula without a cached value. For those, the debug text view lets you see exactly what was read.

------
1. Benchmark Metrics (30-Question Evaluation)

Recorded in architecture/PROJECT_ARCHITECTURE_GUIDE.md:

Recall@K (Recall@1, Recall@3, Recall@5)

What it measures: The percentage of test questions where the exact target chunk appeared inside the top 1, top 3, or top 5 search results.
Why it matters: Because Streamlit sends top_k = 5 results to Gemini, Recall@5 tells you how often the AI actually received the right answer chunk.
Results recorded:
FAISS meaning search alone: 63.33% Recall@1 · 80.00% Recall@3 · 90.00% Recall@5
PostgreSQL keyword search alone: 66.67% Recall@1 · 86.67% Recall@5
Hybrid (FAISS + PostgreSQL + RRF): 73.33% Recall@1 · 90.00% Recall@3 · 96.67% Recall@5

MRR@5 (Mean Reciprocal Rank at 5)

What it measures: How high up in the top 5 the first correct chunk ranked (1.0 for rank #1, 0.5 for rank #2, 0.33 for rank #3, 0 if missing from top 5).
Results recorded: Improved from 0.7367 (FAISS alone) and 0.7500 (keyword alone) to 0.8261 (Hybrid RRF).

Category-Level Recall (6 Content Types)

Questions were split across heading_section, ordinary_paragraph, table_short, table_long, visual_chart, and visual_diagram_infographic — which caught weak spots like short tables (40% Recall@1 with FAISS alone).
--------------
# Architecture Decisions and Technology Stack: Interview Preparation

This document explains the major technology choices and architecture decisions made in the Business Email & Document Intelligence System.

---

## 1. Why FastAPI over other frameworks?

**Technology:** FastAPI

**Purpose:** Building backend APIs.

### Why did I choose FastAPI?

1. High performance and asynchronous support.
2. Automatic API documentation using Swagger UI.
3. Request and response validation using Pydantic.
4. Supports Python type hints.
5. Easy integration with Python AI and ML libraries.
6. Requires less boilerplate for API development.

### Why not alternatives?

| Framework | Reason |
|---|---|
| Flask | Lightweight, but requires more manual configuration for validation and documentation. |
| Django | Provides many features that are unnecessary for an API-focused application. |
| FastAPI | Provides async support, validation and automatic documentation. |

**Interview answer:**

"I chose FastAPI because my application is API-driven and integrates multiple Python-based AI and document-processing components. It provides asynchronous support, automatic API documentation and request validation with minimal boilerplate."

---

## 2. Why PostgreSQL over other databases?

**Technology:** PostgreSQL

**Purpose:** Primary database and source of truth.

### Why did I choose PostgreSQL?

1. ACID transactions for reliable database operations.
2. JSONB for flexible document metadata.
3. Built-in full-text search.
4. GIN indexes for efficient search.
5. Foreign keys for maintaining document-to-chunk relationships.
6. Strong relational data management.
7. Mature and reliable database ecosystem.

### Why not alternatives?

| Database | Reason |
|---|---|
| MySQL | Good relational database, but PostgreSQL offers useful JSONB and full-text capabilities for this design. |
| MongoDB | Flexible document storage, but relational document-to-chunk relationships are natural in PostgreSQL. |
| SQLite | Lightweight, but less suitable for a multi-component application requiring concurrent access. |
| Elasticsearch | Powerful search engine, but unnecessary as the primary database for this application. |

### Important architecture decision

- PostgreSQL is the **source of truth**.
- FAISS is the **vector search index**.
- Actual documents, chunks and metadata are stored in PostgreSQL.

**Interview answer:**

"I selected PostgreSQL because my application needs reliable relational storage, JSONB metadata, full-text search and strong data integrity. It acts as the source of truth, while FAISS handles vector similarity search."

---

## 3. Why FAISS over other vector databases?

**Technology:** FAISS (Facebook AI Similarity Search)

**Purpose:** Semantic vector similarity search.

### Why did I choose FAISS?

1. Fast similarity search.
2. Supports CPU-based processing.
3. Low infrastructure complexity.
4. Supports different vector indexing algorithms.
5. Supports custom vector ID mapping.
6. Runs locally without requiring a separate vector database server.

### Why not alternatives?

| Technology | Reason |
|---|---|
| Pinecone | Managed cloud vector database requiring an external service. |
| Weaviate | Powerful vector database with additional infrastructure requirements. |
| Milvus | Suitable for distributed vector workloads but adds infrastructure complexity. |
| Chroma | Convenient for smaller RAG projects, but FAISS provides direct control over index selection and ID mapping. |
| FAISS | Efficient local vector search with low infrastructure overhead. |

**Interview answer:**

"I chose FAISS because it provides efficient CPU-based similarity search with low infrastructure overhead. Since PostgreSQL already stores my source data, I did not need a separate managed vector database."

---

## 4. Why Docling and RapidOCR?

**Technologies:** Docling and RapidOCR

**Purpose:** Document structure extraction and OCR.

These technologies solve different problems.

### Docling

Docling helps understand document structure.

It can help process:

- Headings.
- Paragraphs.
- Tables.
- Document layout.
- Structured content.

### RapidOCR

RapidOCR performs Optical Character Recognition (OCR).

It extracts text from:

- Scanned PDFs.
- Images.
- Image-based tables.
- Pages without selectable text.

### Why use both?

Consider a PDF containing a heading, two columns, a financial table and a chart.

- PyMuPDF extracts native PDF text.
- Docling helps identify document structure.
- RapidOCR recognises text inside images.

### Why not alternatives?

| Technology | Reason |
|---|---|
| PyMuPDF | Excellent for native PDF extraction, but native extraction alone cannot handle every scanned page or complex layout. |
| Tesseract | Established OCR engine, but RapidOCR was selected for this OCR pipeline. |
| PaddleOCR | Powerful alternative, but RapidOCR provides a lightweight integration option. |
| Unstructured | Another document-processing framework, but Docling was selected for the structured extraction workflow. |

**Interview answer:**

"I use PyMuPDF for native PDF extraction, Docling for structured document and layout extraction, and RapidOCR for image-based text recognition. This combination helps handle both digitally generated and scanned PDFs."

---

## 5. Why Windows Defender?

**Technology:** Microsoft Windows Defender

**Purpose:** Malware scanning before document processing.

### Why did I choose it?

1. Already integrated into Windows 11.
2. No additional antivirus installation required.
3. Supports command-line scanning.
4. Detects known malware.
5. Reduces additional infrastructure and licensing requirements.

### Why not ClamAV?

ClamAV is a good alternative, especially for cross-platform and server-based applications.

However, the development environment is Windows 11, where Windows Defender is already available.

### Important security decision

Antivirus scanning alone does not guarantee that a file is safe.

The application also uses:

- File signature validation.
- File size restrictions.
- Safe attachment handling.
- Quarantine and rejection behaviour.

**Interview answer:**

"I selected Windows Defender because the application was developed on Windows 11. It provides built-in malware scanning without introducing another security dependency. I also combine scanning with file signature validation and safe attachment handling."

---

## 6. Why all-MiniLM-L6-v2 over other embedding models?

**Technology:** Sentence Transformers - all-MiniLM-L6-v2

**Purpose:** Converting text into numerical embeddings.

### What is an embedding?

An embedding converts text into a list of numbers representing its meaning.

For example:

- "Government financial expenditure"
- "Public spending by the government"

These sentences use different words but have similar meanings.

An embedding model converts them into vectors so the system can compare their semantic similarity.

### Why did I choose MiniLM?

1. Lightweight compared with many larger embedding models.
2. Generates 384-dimensional embeddings.
3. Supports CPU-based inference.
4. Fast enough for local processing.
5. Suitable for general semantic similarity tasks.
6. Does not require a paid API for embedding generation.

### Why not alternatives?

| Model | Reason |
|---|---|
| BERT | General-purpose model, not the same lightweight sentence-embedding setup. |
| MPNet | Can provide strong sentence representations but is heavier. |
| BGE | Strong retrieval-focused embedding family with different model sizes and performance trade-offs. |
| OpenAI embeddings | Good alternative, but requires API access and associated costs. |
| MiniLM | Lightweight and suitable for CPU-based embedding generation. |

### Important limitation

MiniLM is a general-purpose embedding model, not a specialised financial embedding model.

It may struggle with:

- Dense financial tables.
- Unusual acronyms.
- Exact financial terminology.

**Interview answer:**

"I selected all-MiniLM-L6-v2 because it generates 384-dimensional sentence embeddings while remaining lightweight enough for CPU-based processing. It provides a practical balance between semantic retrieval quality, memory consumption and inference speed."

---

## 7. Why IndexFlatIP over other FAISS indexes?

**Technology:** `IndexIDMap2(IndexFlatIP)`

**Purpose:** Exact vector similarity search with custom ID mapping.

### What is IndexFlatIP?

- `IndexFlat`: Stores vectors directly and performs exact similarity search.
- `IP`: Stands for Inner Product.
- `IndexIDMap2`: Maps vectors to custom IDs, allowing retrieved vectors to be linked to PostgreSQL chunk IDs.

### Why Inner Product?

Suppose we have two vectors:

```python
A = [1, 0]
B = [0.9, 0.1]
```

Their inner product is:

```text
(1 × 0.9) + (0 × 0.1) = 0.9
```

For normalised vectors, inner product is equivalent to cosine similarity.

Formula:

```text
Cosine Similarity(A, B) = A · B
```

### Why not other indexes?

| FAISS index | How it works | Reason not selected |
|---|---|---|
| IndexFlatIP | Exact inner-product search | Selected for accuracy and simplicity. |
| IndexFlatL2 | Exact Euclidean distance search | Uses a different similarity metric. |
| IndexIVFFlat | Uses clusters to reduce search work | Requires training and adds complexity. |
| IndexHNSWFlat | Graph-based approximate search | Adds memory and configuration complexity. |
| IndexPQ | Compresses vectors | Introduces approximation and potential accuracy loss. |

### Why this decision?

- Exact similarity search.
- No index training required.
- Simple index management.
- Suitable for the current dataset size.
- Custom ID mapping through IndexIDMap2.

**Important limitation:** IndexFlatIP compares the query against all indexed vectors. Search time increases as the number of vectors grows.

**Interview answer:**

"I selected IndexFlatIP because my embeddings are normalised, making inner product equivalent to cosine similarity. It provides exact similarity search without requiring index training. I wrapped it with IndexIDMap2 to maintain custom chunk IDs and retrieve the corresponding PostgreSQL records."

---

## 8. What is RRF?

**Full form:** Reciprocal Rank Fusion.

**Purpose:** Combining search results from multiple retrieval systems.

My application uses two major retrieval methods:

1. Semantic search through FAISS.
2. Keyword search through PostgreSQL full-text search.

### Why combine them?

Semantic search finds content based on meaning.

Keyword search finds content based on matching words.

Both can return useful results, but their rankings may differ.

RRF combines their rankings into a single result list.

### RRF formula

```text
RRF(d) = Σ 1 / (k + rank(d))
```

Where:

- `d` = document or chunk.
- `k` = smoothing constant, commonly 60.
- `rank(d)` = position of the result in a search list.

### Example

| Chunk | FAISS rank | PostgreSQL rank |
|---|---:|---:|
| A | 1 | 4 |
| B | 2 | 1 |
| C | 3 | 2 |

For `k = 60`:

```text
Chunk A = 1/61 + 1/64

Chunk B = 1/62 + 1/61

Chunk C = 1/63 + 1/62
```

The system adds the scores and ranks the chunks.

Higher RRF score indicates a stronger combined ranking.

### Why RRF?

1. Combines semantic and keyword retrieval.
2. Does not require raw search scores to be comparable.
3. Helps retrieve relevant information missed by one search method.
4. Improves the overall hybrid retrieval process.

**Interview answer:**

"I use Reciprocal Rank Fusion to combine semantic search results from FAISS and keyword search results from PostgreSQL. It improves retrieval by considering the rankings from both systems rather than relying on only one search method."

---

## 9. What is cross-document retrieval?

**Purpose:** Retrieving information from multiple documents to answer one question.

Imagine the application contains:

1. Financial Report.pdf
2. Department Budget.xlsx
3. Finance Email.eml

The user asks:

"Compare the department's allocated budget with the actual expenditure mentioned in the annual financial report."

The answer requires information from multiple documents.

This is called cross-document retrieval.

### How does it work?

1. The user submits a question.
2. The system processes the query.
3. It identifies relevant search terms and intent.
4. FAISS performs semantic retrieval.
5. PostgreSQL performs keyword retrieval.
6. RRF combines the search rankings.
7. Relevant chunks are retrieved from different documents.
8. Context expansion adds related information.
9. Source metadata is preserved.
10. The combined context is sent to the LLM.
11. The LLM generates an answer using evidence from multiple sources.
12. Citations identify the original documents and locations.

### Important challenges

- One document dominating the search results.
- Different terminology across documents.
- Conflicting financial values.
- Different currencies and units.
- References between documents.
- Preserving the source of every retrieved value.

**Interview answer:**

"Cross-document retrieval allows the system to answer questions requiring evidence from multiple files. It retrieves relevant chunks across documents using hybrid search, combines the evidence, preserves source metadata and generates an answer with citations from the relevant documents."

---

## 10. How is Python Decimal used?

**Technology:** Python `decimal` module

**Purpose:** Accurate decimal arithmetic for financial calculations.

### Why not normal float?

Python floating-point numbers can produce representation errors.

Example:

```python
print(0.1 + 0.2)
```

Output:

```text
0.30000000000000004
```

This is not ideal for financial calculations.

### Solution: Decimal

Python provides the `decimal` module for decimal arithmetic.

Example:

```python
from decimal import Decimal

budget = Decimal("10000.10")
expenditure = Decimal("3000.20")

remaining = budget - expenditure

print(remaining)
```

Output:

```text
6999.90
```

### Why use strings?

Prefer:

```python
Decimal("0.1")
```

Avoid:

```python
Decimal(0.1)
```

The second version starts with an already approximated floating-point number.

### How does Decimal work internally?

A Decimal number is represented using:

1. Sign.
2. Digits.
3. Exponent.

For example:

```python
Decimal("123.45")
```

Conceptually:

- Sign: Positive.
- Digits: 12345.
- Exponent: -2.

This representation allows reliable decimal arithmetic without the same binary floating-point representation issue.

### How does your application use it?

Suppose the retrieved document contains:

```text
Allocated budget: 10000.10
Actual expenditure: 3000.20
```

Python calculates the difference:

```python
from decimal import Decimal

budget = Decimal("10000.10")
actual = Decimal("3000.20")

difference = budget - actual

percentage_used = (actual / budget) * Decimal("100")

print(difference)
print(percentage_used)
```

The difference is:

```text
6999.90
```

The percentage can be rounded:

```python
from decimal import ROUND_HALF_UP

percentage_used = percentage_used.quantize(
    Decimal("0.01"),
    rounding=ROUND_HALF_UP
)

print(percentage_used)
```

Output:

```text
30.00
```

### Why not let Gemini calculate?

LLMs can make arithmetic mistakes.

My architecture separates responsibilities:

| Component | Responsibility |
|---|---|
| Gemini | Understand the question and explain the answer. |
| Python Decimal | Perform decimal calculations. |
| Validation logic | Check numerical claims and calculations. |
| Citation system | Verify the source of the numbers. |

**Interview answer:**

"I use Python's Decimal module for financial calculations because binary floating-point arithmetic can introduce representation errors. Decimal supports reliable decimal arithmetic, allowing the system to calculate monetary values accurately. The LLM explains the results, while Python handles the arithmetic."

---

# 11. Quick Interview Revision Table

| Question | Short answer |
|---|---|
| Why FastAPI? | Async support, validation and automatic API documentation. |
| Why PostgreSQL? | ACID transactions, relational storage, JSONB and full-text search. |
| Why FAISS? | Fast local vector similarity search with low infrastructure overhead. |
| Why Docling? | Structured document and layout extraction. |
| Why RapidOCR? | Extracts text from scanned and image-based documents. |
| Why Windows Defender? | Built-in malware scanning on Windows 11. |
| Why MiniLM? | Lightweight 384-dimensional embeddings suitable for CPU. |
| Why IndexFlatIP? | Exact inner-product search; cosine similarity for normalised vectors. |
| What is RRF? | Combines rankings from multiple search systems. |
| What is cross-document retrieval? | Retrieves evidence from multiple documents for one answer. |
| Why Decimal? | Reliable decimal arithmetic for financial calculations. |

---

# 12. Most Important Architecture Decisions

1. PostgreSQL is the source of truth; FAISS is the vector search index.
2. Native extraction is preferred before expensive AI processing.
3. Gemini Vision is used selectively to control API costs.
4. Seven file formats share a common extraction representation.
5. Document metadata is preserved throughout the pipeline.
6. Deterministic chunk IDs support incremental indexing.
7. Hybrid retrieval combines semantic and keyword search.
8. Numerical calculations are verified using Python rather than trusting the LLM.
9. Citations are validated after answer generation.
10. Partial extraction is reported honestly.
11. Production database and vector indexes are protected during testing.
12. The architecture is designed for limited CPU, RAM and API budgets.

---

**Important note:** This document describes the established architecture and the Phase 2 M1 design decisions discussed so far. Features such as live PDF orientation integration and cross-page table stitching should only be described as fully implemented after successful verification. 

