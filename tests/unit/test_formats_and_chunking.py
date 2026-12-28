import tempfile
import unittest
from pathlib import Path

import docx
import openpyxl
import pymupdf

import chunker
import document_processor


class TestFormatsAndChunking(unittest.TestCase):
    def test_all_non_eml_formats_extraction_and_chunking(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)

            # 1. Digital PDF (2 pages with heading & body)
            pdf_p = td_p / "digital.pdf"
            doc = pymupdf.open()
            p1 = doc.new_page()
            p1.insert_text((72, 72), "Northstar FY2025 Financial Overview\nRevenue reached £42,000k in Q4.")
            p2 = doc.new_page()
            p2.insert_text((72, 72), "Operating Costs\nTotal operating expenses were £31,500k.")
            doc.save(pdf_p)
            doc.close()
            v_res = document_processor.validate_pdf(pdf_p)
            self.assertTrue(v_res["valid"])
            self.assertEqual(v_res["page_count"], 2)

            # 2. DOCX (headings, paragraphs, table)
            dx_p = td_p / "sample.docx"
            dx = docx.Document()
            dx.add_heading("Executive Summary", level=1)
            dx.add_paragraph("Headcount grew to 120 employees.")
            tbl = dx.add_table(rows=2, cols=2)
            tbl.cell(0, 0).text = "Department"; tbl.cell(0, 1).text = "Budget"
            tbl.cell(1, 0).text = "Engineering"; tbl.cell(1, 1).text = "£5.2m"
            dx.save(dx_p)
            dx_res = document_processor.extract_docx_document(dx_p, document_id="doc_dx")
            self.assertTrue(dx_res["success"])
            self.assertEqual(dx_res["extraction_status"], "COMPLETE")
            dx_chunks = chunker.chunk_single_page(dx_res["unit_records"][0])[0]
            self.assertGreaterEqual(len(dx_chunks), 2)
            self.assertTrue(any("£5.2m" in c["content"] for c in dx_chunks))

            # 3. XLSX (multi-sheet, formula, empty sheet)
            xl_p = td_p / "sample.xlsx"
            wb = openpyxl.Workbook()
            ws1 = wb.active; ws1.title = "Revenue"
            ws1.append(["Quarter", "Amount (£k)"])
            ws1.append(["Q1", 100])
            ws1.append(["Q2", 150])
            ws1.append(["Total", "=SUM(B2:B3)"])
            wb.create_sheet("BlankSheet")
            wb.save(xl_p)
            xl_res = document_processor.extract_xlsx_document(xl_p, document_id="doc_xl")
            self.assertTrue(xl_res["success"])
            self.assertEqual(len(xl_res["unit_records"]), 1)
            self.assertTrue(any("BlankSheet" in w for w in xl_res["warnings"]))

            # 4. CSV
            csv_p = td_p / "sample.csv"
            csv_p.write_text("Region,Sales\nNorth,150\nSouth,200\n", encoding="utf-8")
            csv_res = document_processor.extract_csv_document(csv_p, document_id="doc_csv")
            self.assertTrue(csv_res["success"])
            csv_chunks = chunker.chunk_single_page(csv_res["unit_records"][0])[0]
            self.assertTrue(any("200" in c["content"] for c in csv_chunks))

            # 5. TXT & 6. MD
            txt_p = td_p / "sample.txt"
            txt_p.write_text("Plain text report line.\nSecond line.\n", encoding="utf-8")
            txt_res = document_processor.extract_txt_or_md_document(txt_p, document_id="doc_txt")
            self.assertTrue(txt_res["success"])

            md_p = td_p / "sample.md"
            md_p.write_text("# Heading One\n\nMarkdown paragraph with £99m.\n", encoding="utf-8")
            md_res = document_processor.extract_txt_or_md_document(md_p, document_id="doc_md")
            self.assertTrue(md_res["success"])

    def test_invalid_and_empty_documents_handled_safely(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            empty_csv = td_p / "empty.csv"
            empty_csv.write_text("", encoding="utf-8")
            r_csv = document_processor.extract_csv_document(empty_csv, document_id="e_csv")
            self.assertFalse(r_csv["success"])

            bad_docx = td_p / "corrupt.docx"
            bad_docx.write_bytes(b"not a zip archive")
            r_dx = document_processor.extract_docx_document(bad_docx, document_id="bad_dx")
            self.assertFalse(r_dx["success"])

    def test_chunker_token_limit_table_splitting_and_deterministic_ids(self):
        # Large text + 12-row table should split cleanly while preserving repeated headers & deterministic IDs
        long_para = " ".join(f"word{i}" for i in range(420))
        rows = [[f"Item {i}", f"{i * 10}"] for i in range(1, 13)]
        canon = {
            "schema_version": "canonical_page_v1",
            "document_id": "doc_det_01",
            "page_id": "doc_det_01_p001",
            "physical_page_number": 1,
            "source_selection": {"source_stage": "test", "coordinate_system": "rendered_page_pixels"},
            "content": {
                "ocr_extracted_markdown": f"## Financial Section\n\n{long_para}",
                "native_pdf_text": "",
                "structured_blocks": [
                    {"block_index": 0, "block_type": "heading", "text": "## Financial Section"},
                    {"block_index": 1, "block_type": "paragraph", "text": long_para},
                    {"block_index": 2, "block_type": "footnote", "text": "Footnote 1: Audited"},
                ],
                "local_tables": [{
                    "title": "Revenue Breakdown",
                    "units": "£m",
                    "headers": ["Category", "Amount"],
                    "rows": rows,
                    "footnotes": ["Footnote 1: Audited"],
                }],
            },
            "gemini_reconstructions": [],
            "quality_and_uncertainty": {"extraction_status": "COMPLETE"},
            "extraction_provenance": {"extraction_method": "test"},
        }
        c1 = chunker.chunk_single_page(canon)[0]
        c2 = chunker.chunk_single_page(canon)[0]
        self.assertEqual([c["chunk_id"] for c in c1], [c["chunk_id"] for c in c2])
        tbl_chunks = [c for c in c1 if "table" in c["chunk_type"]]
        self.assertGreaterEqual(len(tbl_chunks), 2)
        for tc in tbl_chunks:
            self.assertIn("Category | Amount", tc["content"])
        self.assertIn("Footnote 1: Audited", "\n".join(c["content"] for c in c1))
