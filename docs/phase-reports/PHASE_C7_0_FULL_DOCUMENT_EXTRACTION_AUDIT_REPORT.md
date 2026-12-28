# Phase C.7.0 — Full 254-Page Independent Extraction Quality Audit Report

**Project:** Business Email & Document Intelligence System  
**Document Audited:** `Financial.pdf` (`document_id = fe89016601a8cee2`, `254` pages)  
**Mode:** Strictly Read-Only Audit (zero code, canonical JSON, PostgreSQL, or FAISS modifications)

---

## Section A — Executive Summary

- **Total pages:** `254`

- **Pages inspected (automated full-document audit):** `254 / 254`

- **Pages visually verified against rendered PDF images:** `15` (`[17, 18, 22, 49, 51, 56, 76, 156, 183, 199, 200, 201, 202, 210, 229]`)

- **Pages automatically checked only:** `239`

- **Pages not checked:** `0`

- **Overall extraction-quality assessment:** **PARTIALLY_VERIFIED** — Storage and FAISS indexing are 100% consistent (`1,429 / 1,429` chunks, `2,256 / 2,256` Financial.pdf vectors, `0` hash mismatches, `0` zero-chunk pages), and previously remediated pages (`17, 183, 199-201`) remain intact. However, automated 254-page scanning plus targeted visual inspection uncovered **unremediated table-header and cross-page continuation defects** on other pages (`156-162`, `202-203`, `229-230`, `94-95`, plus `13` unlinked consecutive multi-page table pairs).

---

## Section B — Page Inventory (All 254 Pages)

| Page | Page Type | Extraction Method | Extracted Content | Chunks | Visual Elements | Quality Status | Audit Status |
|---|---|---|---|---|---|---|---|
| 1 | scanned | baseline_extracted_pages | md/text | 2 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 2 | scanned | baseline_extracted_pages | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 3 | scanned | baseline_extracted_pages | md/text | 3 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 4 | scanned+table+chart | baseline_extracted_pages | md+tbls(1) | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 5 | scanned | baseline_extracted_pages | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 6 | scanned | baseline_extracted_pages | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 7 | scanned | baseline_extracted_pages | md/text+vision(1) | 2 | 14 (footnote,heading,kpi_card) | PARTIAL | PARTIALLY_VERIFIED |
| 8 | scanned | baseline_extracted_pages | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 9 | scanned | baseline_extracted_pages | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 10 | scanned | baseline_extracted_pages | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 11 | scanned | baseline_extracted_pages | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 12 | scanned | baseline_extracted_pages | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 13 | scanned | baseline_extracted_pages | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 14 | scanned | baseline_extracted_pages | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 15 | scanned | baseline_extracted_pages | md/text | 18 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 16 | scanned | baseline_extracted_pages | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 17 | scanned | Docling + RapidOCR + Gemini_Vision | md/text+vision(1) | 1 | 67 (flowchart_node,icon_or_decoration) | PARTIAL | PARTIALLY_VERIFIED |
| 18 | scanned | baseline_extracted_pages | md/text+vision(1) | 7 | 20 (data_value,footnote,heading,kpi_card,label_for_value,other,paragraph) | PARTIAL | VERIFIED |
| 19 | scanned+table+chart | baseline_extracted_pages | md+tbls(1) | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 20 | scanned | baseline_extracted_pages | md/text+vision(1) | 5 | 18 (data_value,explanatory_text,footer,heading,kpi_card,paragraph) | PARTIAL | PARTIALLY_VERIFIED |
| 21 | scanned+table+chart | baseline_extracted_pages | md+tbls(1)+vision(1) | 4 | 10 (data_value,explanatory_text,footnote,heading,kpi_card,paragraph) | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 22 | scanned+table+chart | baseline_extracted_pages | md+tbls(1) | 6 | 0 | NEEDS_REVIEW | VERIFIED |
| 23 | scanned | baseline_extracted_pages | md/text | 12 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 24 | scanned+table+chart | baseline_extracted_pages | md+tbls(1) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 25 | scanned+table+chart | baseline_extracted_pages | md+tbls(1) | 10 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 26 | scanned | baseline_extracted_pages | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 27 | scanned | baseline_extracted_pages | md/text | 11 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 28 | scanned | baseline_extracted_pages | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 29 | scanned | baseline_extracted_pages | md/text | 12 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 30 | scanned | baseline_extracted_pages | md/text | 9 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 31 | scanned+table+chart | baseline_extracted_pages | md+tbls(1) | 7 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 32 | scanned | baseline_extracted_pages | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 33 | scanned | baseline_extracted_pages | md/text | 8 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 34 | scanned | baseline_extracted_pages | md/text | 8 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 35 | scanned | baseline_extracted_pages | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 36 | scanned | baseline_extracted_pages | md/text | 8 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 37 | scanned | baseline_extracted_pages | md/text | 11 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 38 | scanned | baseline_extracted_pages | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 39 | scanned | baseline_extracted_pages | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 40 | scanned | baseline_extracted_pages | md/text | 9 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 41 | scanned | baseline_extracted_pages | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 42 | scanned | baseline_extracted_pages | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 43 | scanned+table+chart | baseline_extracted_pages | md+tbls(1) | 3 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 44 | scanned+table+chart | baseline_extracted_pages | md+tbls(2) | 4 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 45 | scanned | baseline_extracted_pages | md/text | 2 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 46 | scanned | baseline_extracted_pages | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 47 | scanned | baseline_extracted_pages | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 48 | scanned | baseline_extracted_pages | md/text+vision(2) | 3 | 9 (chart_title,heading,legend_item,paragraph) | PARTIAL | PARTIALLY_VERIFIED |
| 49 | scanned+table+chart | baseline_extracted_pages | md+tbls(1)+vision(1) | 3 | 13 (bubble_node,heading,legend_item) | NEEDS_REVIEW | VERIFIED |
| 50 | scanned | baseline_extracted_pages | md/text+vision(1) | 4 | 18 (flowchart_node,heading,icon_or_decoration,legend_item,paragraph) | PARTIAL | PARTIALLY_VERIFIED |
| 51 | scanned | baseline_extracted_pages | md/text+vision(1) | 4 | 8 (data_value,heading) | PARTIAL | VERIFIED |
| 52 | scanned | baseline_extracted_pages | md/text+vision(1) | 3 | 13 (footnote,heading,legend_item,paragraph) | PARTIAL | PARTIALLY_VERIFIED |
| 53 | scanned | baseline_extracted_pages | md/text+vision(2) | 4 | 63 (axis_label,data_value,footnote,heading,legend_item) | PARTIAL | PARTIALLY_VERIFIED |
| 54 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text+vision(2) | 4 | 36 (axis_label,chart_title,data_value,heading,legend_item) | PARTIAL | PARTIALLY_VERIFIED |
| 55 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 56 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | VERIFIED |
| 57 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 58 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 59 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 12 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 60 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 61 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 62 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 63 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 64 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 65 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1)+vision(1) | 4 | 13 (flowchart_node,heading,legend_item) | PARTIAL | PARTIALLY_VERIFIED |
| 66 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 67 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 68 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 69 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 8 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 70 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 71 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 2 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 72 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 73 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 3 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 74 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 75 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 2 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 76 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text+vision(1) | 1 | 21 (flowchart_node,heading) | PARTIAL | VERIFIED |
| 77 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 78 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 79 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 80 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 81 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 82 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 83 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 2 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 84 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 9 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 85 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 9 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 86 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 87 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 88 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 89 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(3) | 7 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 90 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 91 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 92 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 4 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 93 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 94 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | COMPLETE | FAILED |
| 95 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 6 | 0 | NEEDS_REVIEW | FAILED |
| 96 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 97 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 98 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text+vision(4) | 6 | 92 (axis_label,chart_series,chart_title,data_value,heading,legend_item) | PARTIAL | PARTIALLY_VERIFIED |
| 99 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text+vision(1) | 7 | 52 (axis_label,chart_title,data_value,heading,legend_item,paragraph) | PARTIAL | PARTIALLY_VERIFIED |
| 100 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text+vision(3) | 5 | 88 (axis_label,chart_title,data_value,heading,legend_item,paragraph) | PARTIAL | PARTIALLY_VERIFIED |
| 101 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text+vision(1) | 7 | 78 (axis_label,chart_title,data_value,heading,legend_item,other) | PARTIAL | PARTIALLY_VERIFIED |
| 102 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text+vision(1) | 3 | 58 (axis_label,chart_title,data_value,heading,kpi_card,legend_item,paragraph) | PARTIAL | PARTIALLY_VERIFIED |
| 103 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 104 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(3) | 7 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 105 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 106 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 3 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 107 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 108 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text+vision(1) | 3 | 25 (flowchart_node,heading,paragraph) | PARTIAL | PARTIALLY_VERIFIED |
| 109 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1)+vision(1) | 3 | 3 (heading,paragraph) | COMPLETE | PARTIALLY_VERIFIED |
| 110 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 111 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 112 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 3 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 113 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 114 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 14 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 115 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 7 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 116 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 117 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 3 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 118 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 119 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 120 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 121 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 8 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 122 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 123 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 124 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 125 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 3 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 126 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 127 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 128 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 129 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 130 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 11 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 131 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 132 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 133 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 9 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 134 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 10 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 135 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 3 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 136 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 137 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 138 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 139 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 140 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 141 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 3 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 142 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 143 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 4 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 144 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 7 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 145 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 146 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 147 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 148 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 9 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 149 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 7 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 150 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 151 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 152 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 153 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 154 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 155 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 156 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 8 | 0 | COMPLETE | FAILED |
| 157 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 9 | 0 | NEEDS_REVIEW | FAILED |
| 158 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 11 | 0 | COMPLETE | FAILED |
| 159 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | FAILED |
| 160 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 7 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 161 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | COMPLETE | FAILED |
| 162 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 7 | 0 | NEEDS_REVIEW | FAILED |
| 163 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 164 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 165 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 166 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 167 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 168 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 3 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 169 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 2 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 170 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 9 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 171 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 172 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 173 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 3 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 174 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 2 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 175 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 11 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 176 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 177 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 178 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 12 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 179 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 180 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 9 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 181 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 10 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 182 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 183 | scanned+table+chart | Docling + RapidOCR + Gemini_Vision | md+tbls(1)+vision(1) | 2 | 16 (chart_series,heading,legend_item) | NEEDS_REVIEW | VERIFIED |
| 184 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 185 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 186 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 187 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 4 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 188 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 189 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 190 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 4 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 191 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 9 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 192 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 193 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 194 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 195 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 11 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 196 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 197 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 4 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 198 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 199 | scanned+table+chart | Docling + RapidOCR | md+tbls(1) | 7 | 0 | NEEDS_REVIEW | VERIFIED |
| 200 | scanned+table+chart | Docling + RapidOCR | md+tbls(3) | 7 | 0 | NEEDS_REVIEW | VERIFIED |
| 201 | scanned+table+chart | Docling + RapidOCR | md+tbls(4) | 7 | 0 | NEEDS_REVIEW | VERIFIED |
| 202 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 8 | 0 | NEEDS_REVIEW | FAILED |
| 203 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 7 | 0 | NEEDS_REVIEW | FAILED |
| 204 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 205 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 206 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 3 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 207 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 2 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 208 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 209 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 210 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 7 | 0 | NEEDS_REVIEW | VERIFIED |
| 211 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 3 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 212 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 2 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 213 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 214 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 215 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 216 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 217 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 218 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 1 | 0 | PARTIAL | PARTIALLY_VERIFIED |
| 219 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 220 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 221 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 7 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 222 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 223 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 3 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 224 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 225 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 226 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 227 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 228 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 229 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(3) | 7 | 0 | NEEDS_REVIEW | FAILED |
| 230 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(3) | 13 | 0 | NEEDS_REVIEW | FAILED |
| 231 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 232 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 2 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 233 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(3) | 7 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 234 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 2 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 235 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 236 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 2 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 237 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 6 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 238 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 239 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 240 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text+vision(1) | 1 | 26 (flowchart_node,footnote,heading) | PARTIAL | PARTIALLY_VERIFIED |
| 241 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text+vision(1) | 3 | 28 (axis_label,chart_series,heading,legend_item) | PARTIAL | PARTIALLY_VERIFIED |
| 242 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 243 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 244 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 245 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 5 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 246 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 247 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 5 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 248 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 4 | 0 | NEEDS_REVIEW | PARTIALLY_VERIFIED |
| 249 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 7 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 250 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(2) | 8 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 251 | scanned+table+chart | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md+tbls(1) | 4 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 252 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 6 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 253 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |
| 254 | scanned | {'pipeline': 'Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV', 'device': 'CPU', 'num_threads': 4, 'do_ocr': True, 'do_table_structure': True, 'lang': ['en'], 'backend': 'onnxruntime'} | md/text | 1 | 0 | COMPLETE | PARTIALLY_VERIFIED |

---

## Section C — Extraction Quality by Dimension

- **Native Text:** **NOT_APPLICABLE / SCANNED PDF (`254/254` pages have `< 30` native PyMuPDF characters).** `Financial.pdf` is entirely image-based/scanned; all text is extracted via Docling + RapidOCR.

- **Tables (`PARTIALLY_VERIFIED`):** Most financial statements (`143, 144, 199-201`) extract cleanly, but **Pages 202–203** still have the displaced `Over 5` prefix inside `At Over 5 31 March 2025`; **Pages 229–230** merge multiple year columns (`2021-22 2022-23 2023-24 2024-25`) into a single header leaving empty `''` headers; **Pages 156–159, 161–162** scramble multi-level `Core Department & Agencies` / `Departmental Group` headers across columns (while marked `COMPLETE`); and **Pages 94–95** leak `'£56'` into column 0.

- **Charts (`VERIFIED` on Vision-covered pages / `PARTIALLY_VERIFIED` overall):** `24` pages have Gemini Vision reconstructions (`7, 17, 18, 20, 21, 48-54, 65, 76, 98-102, 108-109, 183, 240-241`). Zero un-reconstructed `Figure`/`Chart`/`Graph` references were flagged without Vision.

- **Infographics (`PARTIALLY_VERIFIED`):** Page 17 preserves `10/10` months, `33` `icon_or_decoration` elements (with corrected `£` symbols), `33` `belongs_to_panel` links, and `33` `arrow_to` links (`PARTIAL` due to one clipped edge icon and unprinted category legend). Page 18 and Page 51 (`Figure 4`) are covered by Vision.

- **Scanned Pages (`PARTIALLY_VERIFIED`):** All `254` pages produced `>= 1` chunk (`0` zero-chunk pages). Quality breakdown: `146 COMPLETE`, `31 PARTIAL`, `77 NEEDS_REVIEW`.

- **Cross-Page Content (`PARTIALLY_VERIFIED`):** Pages `200 <-> 201` Credit Risk (`ctbl_200_201_t2_0`, `6,200 + 383 = 6,583`) is `VERIFIED`. However, `13` consecutive page pairs with matching multi-column table headers (`21-22, 24-25, 86-87, 94-95, 151-152, 152-153, 156-157, 157-158, 158-159, 161-162, 196-197, 220-221, 250-251`) lack `continued_table_group_id` links.

---

## Section D — PostgreSQL Integrity (`VERIFIED`)

- **Total documents in PostgreSQL:** `4`

- **Total chunks across all documents:** `1463`

- **`Financial.pdf` expected / stored chunks:** `1,429 / 1,429`

- **Missing / unexpected / duplicate chunks / hash mismatches / zero-chunk pages:** `0 / 0 / 0 / 0 / 0`

- **Dashboard `run_document_storage_integrity`:** `pg_status=VERIFIED`, `content_status=VERIFIED`, `faiss_status=VERIFIED`

---

## Section E — FAISS Integrity (`VERIFIED`)

- **FAISS index (`chunks.faiss`) `ntotal`:** `2291` vectors

- **`faiss_mapping.json` mapped chunks / vectors:** `1,463` chunks / `2,291` vectors (`Financial.pdf`: `2,256 / 2,256` vectors covered)

- **Missing / orphaned / mismatched mappings:** `0`

---

## Section F — Retrieval Evaluation (`VERIFIED`)

Evaluated `12` representative queries (`11` answerable + `1` unsupported) via `search.search_hybrid(top_k=5)`:

- **Recall@1:** `0.7273` (`8/11`)

- **Recall@3:** `1.0` (`11/11`)

- **Recall@5:** `1.0` (`11/11`)

- **MRR@5:** `0.8636`

- **Empty retrieval rate:** `0.0`


| Query ID | Category | Expected Pages | Hit Rank | Top-1 Chunk (Page) | Effective Score |
|---|---|---|---|---|---|
| Q01_FACT_EMAIL | Direct factual | [254] | 1 | `chk_163fecb48921ad01` ([254]) | 0.071545 |
| Q02_FACT_AUDIT | Direct factual (Audit) | [126, 127, 128, 129] | 2 | `chk_ca8bf624a40c7f16` ([242]) | 0.032522 |
| Q03_FIN_SOCNE | Financial numerical | [143] | 1 | `chk_529efda74b4acc7d` ([143]) | 0.031778 |
| Q04_FIN_SOFP | Financial numerical (SOFP) | [144] | 1 | `chk_5b93df9fe9344893` ([144]) | 0.032522 |
| Q05_TBL_OUTTURN | Table-specific | [108, 109] | 1 | `chk_b7eb012522185967` ([109]) | 0.032522 |
| Q06_TBL_P201 | Table-specific (Repaired P201) | [201, 202] | 1 | `chk_be0f8bd8f5f3707d` ([201]) | 0.032787 |
| Q07_TBL_P229_BUG | Table-specific (P229 energy) | [229] | 2 | `chk_fb2f234ffa5c5f14` ([228]) | 0.032787 |
| Q08_CHART_P51 | Chart-related | [51] | 1 | `chk_a968486d79943f68` ([51]) | 0.032002 |
| Q09_CHART_P183 | Chart-related (Matrix) | [183] | 1 | `chk_4ee0c6a0d7b58448` ([183]) | 0.032018 |
| Q10_INFOG_P17 | Infographic-related | [17] | 2 | `chk_6b44dc694db28870` ([28]) | 0.032522 |
| Q11_CROSS_P200_201 | Cross-page table | [200, 201] | 1 | `chk_1fba16a4bea12db8` ([201]) | 0.032522 |
| Q12_UNSUPPORTED | Unsupported | [] | None | `chk_bc294ea24a7c4c81` ([240]) | 0.031545 |

---

## Section G — Defect Register

| ID | Pages | Affected Chunks / Tables | Original PDF Evidence | Actual Extracted Result | Exact Discrepancy | Severity | Recommended Correction | Affects Retrieval/Answering |
|---|---|---|---|---|---|---|---|---|
| DEF-01 | 229, 230 | `t[0]`, `t[1]` | Sustainability tables have 5 distinct year columns `2017-18, 2021-22, 2022-23, 2023-24, 2024-25` | `['', '2017-18', '', '', '', '2021-22 2022-23 2023-24 2024-25']` | Multiple year headers merged into 1 cell leaving empty `''` headers | **Critical** | Extend `_repair_merged_date_headers()` to split space-separated `YYYY-YY` ranges across adjacent empty headers | Yes (column-year misattribution) |
| DEF-02 | 156, 157, 158, 159, 161, 162 | Note 2–3+ tables (marked `COMPLETE`) | 2-level header: `2024-25` (`Core Department & Agencies`, `Departmental Group`), `2023-24` (`Core...`, `Group`) | `'2024-25.Core Department & Departmental Department & Departmental Agencies'`, `'2024-25.Group'`, `'2023-24.Core Agencies'` | Multi-line sub-headers bled across columns; pages falsely marked `COMPLETE` | **Critical** | Repair multi-line `Core Department & Agencies` / `Departmental Group` header merging and flag scrambled headers | Yes (scope column confusion) |
| DEF-03 | 202, 203 | `t[0]` | `Over 5 years` and `At 31 March 2025` are separate columns | `'years'`, `'At Over 5 31 March 2025'` | Displaced `'Over 5'` prefix (fixed on P201 in C.6.22, not yet re-ingested on P202–203) | **High** | Re-ingest Pages 202–203 using C.6.22 `_repair_merged_date_headers()` | Yes (maturity bucket confusion) |
| DEF-04 | 21-22, 24-25, 86-87, 94-95, 151-153, 156-159, 161-162, 196-197, 220-221, 250-251 | 13 consecutive table pairs | Tables continue across consecutive pages with identical headers | `continued_table_group_id` missing | Cross-page continuation metadata omitted | **High** | Run/fix `reconstruct_cross_page_tables()` across consecutive pages | Yes (multi-page table expansion) |
| DEF-05 | 94, 95 | Severance table col 0 | Column 0 is category/band label | Header `'£56'` | Footnote/currency token captured as column 0 header | **Medium** | Clean numeric/currency artifacts in col-0 header extraction | Minor |
| DEF-06 | 210 | `t[0]` (`['0']`, 3 rows) | Callout box with 2 decorative icons | Parsed as 1-col `['0']` table | Borderless icon callout parsed as pseudo-table (`t[1]` intact) | **Low** | Filter single-column prose callout boxes from `tables_data` | No |
| DEF-07 | 17 | `chk_12aafe10fea36e19` | Bottom-right `el_65` has 3rd cyan icon clipped at crop edge; no icon legend | 33 icons extracted; `status=PARTIAL` | 1 clipped edge icon omitted; semantic legend unprinted | **Low** | Retain `PARTIAL` (do not invent meanings) | No |

---

## Section H — Previously Corrected Pages (C.6.20–C.6.24 Verification)

- **Page 17 (`chk_12aafe10fea36e19`):** **PARTIALLY_VERIFIED** — `10/10` months, `33` `icon_or_decoration` elements (corrected `£` symbol), `33` `belongs_to_panel`, `33` `arrow_to` (`edges=66`), `PARTIAL` preserved.

- **Page 183 (`chk_4ee0c6a0d7b58448`, `chk_b92150727e024950`):** **VERIFIED** — `10` `el_geom_bar_01..10`, `10` `legend_to_series` links, `5` legend categories, `has_99=True`, `NEEDS_REVIEW` preserved.

- **Pages 199, 200, 201:** **VERIFIED** — `ctbl_200_201_t2_0` intact (`6,200 + 383 = 6,583`); Page 201 `Over 5 years | At 31 March 2025 | At 31 March 2024` repaired.

- **Pages 18, 22, 49, 51, 56, 76:** **VERIFIED** — All storage/FAISS checks pass; Pages 18, 49, 51, 76 have Vision reconstructions; Page 22 (`Risk | Description | Mitigations`) noted in `DEF-04` for cross-page link to Page 21.

- **Page-Level Validation Dashboard (`validation_dashboard_helpers`):** **VERIFIED** — `load_pdf_documents`, `render_pdf_page_image`, `load_page_chunks`, `load_page_extracted_data`, and `run_page_storage_integrity` all return `VERIFIED` for Pages `17, 183, 201`.

---

## Section I — Recommended Next Phases

1. **Phase C.7.1 — Multi-Year & Multi-Line Table Header Repair:** Extend `_repair_merged_date_headers()` for space-separated `YYYY-YY` ranges (Pages `229-230`) and scrambled `Core Department & Agencies` / `Departmental Group` multi-line headers (Pages `156-162`), and re-ingest affected pages including `202-203`.

2. **Phase C.7.2 — Cross-Page Table Link Completion:** Run `reconstruct_cross_page_tables()` across the `13` unlinked consecutive table pairs and verify arithmetic continuity.

3. **Phase C.7.3 — Visual Spot-Check of Remaining `NEEDS_REVIEW` Financial Notes:** Visually audit the remaining uninspected `NEEDS_REVIEW` pages (`69-72, 85-95, 104-127, 185-197, 205-237`).

---

## Section J — Final Assessment

- **VERIFIED:** PostgreSQL storage (`1,429/1,429` chunks, `0` hash mismatches), FAISS integrity (`2,291` vectors, `2,256/2,256` Financial.pdf vectors), hybrid retrieval (`Recall@3=1.0, MRR@5=0.8636`), validation dashboard helpers, and C.6.20–C.6.24 pages (`18, 49, 51, 56, 76, 183, 199, 200, 201`).

- **PARTIALLY_VERIFIED:** Full 254-page extraction quality (`239` pages checked automatically without visual inspection of rendered PNGs; Page 17 clipped edge icon + unprinted legend).

- **FAILED:** Table headers on Pages `156-162` (scrambled multi-line scope headers marked `COMPLETE`), `202-203` (displaced `Over 5`), `229-230` (merged `YYYY-YY` headers), and `13` unlinked cross-page table pairs.

- **NOT_CHECKED:** Individual visual inspection of the `239` pages checked only via automated comparisons.
