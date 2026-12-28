# PHASE D.10.4 — Unseen-Document End-to-End Generalisation & Accuracy Validation

**Date:** 2026-12-27  
**Environment:** Isolated temporary PostgreSQL (`document_intelligence_d10_4_e2e`, dropped on teardown) + isolated temporary FAISS directory + isolated temporary `.env.e2e`

---

## A. Executive Verdict

**VERDICT: `END-TO-END GENERALISATION VERIFIED`** *(with one minor confidence-status observation on multi-line-item scanned invoices noted in Section I/N)*

The complete production pipeline (`main.process_email_file()` → Windows Defender → PyMuPDF / Docling+RapidOCR / Runtime Gemini Vision / DOCX / XLSX → `chunker.py` → PostgreSQL → FAISS → `search.search_hybrid()` → `answer.answer_question()` with live `gemini-2.5-flash`) processed an unseen multi-attachment business email package from end to end without any `Financial.pdf` dependency, achieving **100% ground-truth conservation (`16/16`)**, **100% rank-#1 retrieval recall (`10/10`)**, **100% answer & citation accuracy (`10/10`)**, and **100% unsupported-question refusal (`1/1`)**.

---

## B. Test Corpus Description (100% Unseen Synthetic Business Package)

All documents used fictional entities (**Meridian Freight & Cold-Chain Ltd**, **Kestrel BioLogistics GmbH**, **Solstice Robotics**) with zero overlap with `Financial.pdf` or `Northstar`:

- **Document A (`meridian_q3_dispatch.eml`):** Unicode subject (`"Q3 Freight & Cold-Chain Review — Meridian Logistics (€ / $)"`), body with board sign-off deadline (`15 November 2026`), and 5 attachments.
- **Document B (`meridian_q3_report.pdf`, 3 pages):** Executive summary prose, division financial table (`$m`, `%`, negative `(12.4)`), footnote, embedded bar chart (`Q3 Freight Revenue by Mode ($m)`), 2-page cross-page table (`Fleet Utilization by Hub`, total `1,480` pallets), and hierarchy diagram (`Chief Operations Officer` → `EU Hub (Rotterdam)` & `NA Hub (Newark)`).
- **Document C (`kestrel_invoice_7742.pdf`, 1 page):** Image-only scanned invoice (`0` native chars, rotated 90° CW) with Vendor, `#INV-7742`, `2026-10-04`, 2 line items, `19% VAT`, and `EUR 7,378.00` total, processed via **real Docling + RapidOCR**.
- **Document D (`fleet_budget.xlsx`, 2 sheets):** `Regional_Budget` (merged title, `$000`, `%`, `=SUM(...)` formulas) and `Headcount_KPIs` (`Rotterdam` `48` FTE, `97.4%`).
- **Document E (`solstice_sla_agreement.docx`):** Headings, paragraphs, `99.92%` uptime, `$15,000` breach credit, and 2-column obligations table.
- **Document F (`cold_chain_sop.pdf`, 1 page):** Pure-prose SOP (`2C and 8C`, `45 minutes`, `4 hours`).

---

## C. Isolation Verification

- **Database:** Created and initialized temporary `document_intelligence_d10_4_e2e`; dropped via `DROP DATABASE IF EXISTS` on teardown (`test_db_exists=False`).
- **Storage & Index:** Temporary `DATA_DIR`, `uploads_dir`, and `vector_index` inside `tempfile.TemporaryDirectory()`.
- **Production Baseline:** Checked before and after (`documents=4`, `chunks=1459`, `chk_92dd29b4b5f26366` present, `chunks.faiss ntotal=2592`).

---

## D. Actual Production Pipeline Execution

Executed `main.process_email_file(..., scan_fn=None, use_docling_for_scanned=True, enable_runtime_vision=True, max_vision_calls=2)`:
- **Total ingestion time:** `148.72s` | **Status:** `COMPLETED`
- **Windows Defender (`MpCmdRun.exe`):** All 5 attachments scanned `CLEAN`.
- **Extraction status:** All 5 attachments `EXTRACTED` (`meridian_q3_report.pdf`, `kestrel_invoice_7742.pdf`, `fleet_budget.xlsx`, `solstice_sla_agreement.docx`, `cold_chain_sop.pdf`).

---

## E. Extraction & F. Information Conservation Assessment

- **Ground-Truth Conservation:** **`16 / 16` (100.0%)** expected ground-truth facts (`15 November 2026`, `2C`, `8C`, `45 minutes`, `4 hours`, `135.0`, `(12.4)`, `1,480`, `68.5`, `Rotterdam`, `Newark`, `7742`, `7,378`, `99.92%`, `$15,000`, `48`) were verified present in the stored PostgreSQL chunks.
- **Real OCR (`kestrel_invoice_7742.pdf`):** Routed through Docling + RapidOCR (`PP-OCRv6_det_small` + `PP-OCRv6_rec_small`) and recovered `#INV-7742` and `EUR 7,378.00`.

---

## G. Isolated PostgreSQL & FAISS Integrity

- **Documents stored:** `6 / 6` (1 EML + 5 attachments).
- **Chunks stored:** `15` total, `15` unique `chunk_id`s.
- **FAISS vectors:** `22` vectors (`chunks.faiss ntotal = 22`), `15` mapped chunks, `22` mapped vectors (`0` orphans, `0` missing).

---

## H. Retrieval & I. Answer Accuracy Evaluation (Live `gemini-2.5-flash`)

| ID | Category | Rank #1 Doc Hit? | Confidence Status | Answer & Citation Accurate? |
|---|---|---|---|---|
| `Q01_PROSE` | Pure prose PDF | Yes (`cold_chain_sop.pdf`) | `SUPPORTED` | Yes (`2C and 8C`, `45 minutes`, `4 hours`; page 1) |
| `Q02_TABLE_NEG` | Negative table value | Yes (`meridian_q3_report.pdf`) | `SUPPORTED` | Yes (`(12.4) $m`; page 1) |
| `Q03_CROSS_PAGE` | Cross-page table | Yes (`meridian_q3_report.pdf`) | `SUPPORTED` | Yes (`1,480`; page 3) |
| `Q04_CHART` | Embedded bar chart | Yes (`meridian_q3_report.pdf`) | `SUPPORTED` | Yes (`$68.5m`; page 1) |
| `Q05_DIAGRAM` | Hierarchy diagram | Yes (`meridian_q3_report.pdf`) | `SUPPORTED` | Yes (`EU Hub (Rotterdam)`, `NA Hub (Newark)`; page 3) |
| `Q06_OCR_INV` | Rotated scanned invoice | Yes (`kestrel_invoice_7742.pdf`) | `CONFLICTED` | Answer & citation accurate (`INV-7742`, `EUR 7,378.00`), but status flagged `CONFLICTED` across invoice line-item EUR amounts |
| `Q07_DOCX_SLA` | DOCX agreement & table | Yes (`solstice_sla_agreement.docx`) | `SUPPORTED` | Yes (`99.92%`, `$15,000`) |
| `Q08_XLSX_FTE` | XLSX second worksheet | Yes (`fleet_budget.xlsx`) | `SUPPORTED` | Yes (`48`; `Sheet 'Headcount_KPIs'`) |
| `Q09_CALC_SUM` | Decimal calculation | Yes (`meridian_q3_report.pdf`) | `SUPPORTED` | Yes (`$42.0m + $24.5m = $66.5m`; page 1) |
| `Q10_DEADLINE` | Email body deadline | Yes (`meridian_q3_dispatch.eml`) | `SUPPORTED` | Yes (`15 November 2026`; Email source) |
| `Q11_UNSUPPORTED` | Out-of-corpus refusal | N/A | `INSUFFICIENT_EVIDENCE` | Yes (refused to invent Bitcoin balance) |

---

## J. Live Gemini Results

- **Model:** `gemini-2.5-flash` (live API calls via `KEY_1`).
- **API Resilience Observed:** One transient `SERVICE_UNAVAILABLE` on attempt `1/4` was automatically retried and succeeded without failing the query.

---

## K. Failure-Path Results (Isolated)

- **Corrupt / empty PDF:** Handled without crashing or corrupting DB/FAISS.
- **Corrupt XLSX (`bad.xlsx`):** Returned `error_type = "corrupted"`.
- **Malformed binary EML (`bad.eml`):** Returned `0` attachments safely without crashing.
- **Missing Windows Defender (`missing.exe`):** Returned `safe_to_process = False` (fail-closed preserved).
- **Cross-currency arithmetic (`$m + €m`):** Refused (`valid = False`, `"Incompatible units"` — verified in `test_8`).

---

## L. Metrics & Limitations

| Metric | Result | Definition / Denominator |
|---|---|---|
| Documents processed | **6 / 6 (100%)** | 1 EML + 5 attachments in isolated DB |
| Attachments scanned & extracted | **5 / 5 (100%)** | `CLEAN` via Defender, `EXTRACTED` |
| Expected facts recovered | **16 / 16 (100%)** | Ground-truth tokens present in PG chunks |
| Retrieval evidence recall (Rank #1) | **10 / 10 (100%)** | Expected source doc ranked #1 on answerable queries |
| Correct answer & citation rate | **10 / 10 (100%)** | Exact value, unit, sign, and source citation |
| Confidence status exact match | **10 / 11 (90.9%)** | `Q06_OCR_INV` returned `CONFLICTED` instead of `SUPPORTED` |
| Unsupported refusal accuracy | **1 / 1 (100%)** | `Q11_UNSUPPORTED` → `INSUFFICIENT_EVIDENCE` |
| Isolated PG & FAISS consistency | **100% (`15/15` chunks, `22/22` vectors)** | Zero orphans/missing |

**Limitations:** Real-world messy scans (coffee stains, heavy skew, handwriting) were not tested; `Q06_OCR_INV` showed that multiple EUR amounts on a single OCR invoice chunk can trigger a `CONFLICTED` status when line-item labels are not separated.

---

## M. Production Safety Confirmation

Verified after teardown:
- **PostgreSQL:** `4` documents, `1,459` chunks; `chk_92dd29b4b5f26366` intact; temporary `document_intelligence_d10_4_e2e` dropped.
- **FAISS:** `2,592` vectors unchanged.

---

## N. Prioritised Remediation Backlog

1. **[LOW]** Refine `_extract_chunk_observations()` / conflict comparison in `answer.py` so distinct line-item amounts on a single invoice (`Subtotal`, `VAT`, `Total`) are scoped by their line label and do not trigger `CONFLICTED`.
