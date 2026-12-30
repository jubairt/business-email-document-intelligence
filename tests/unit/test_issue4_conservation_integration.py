import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import docx
import openpyxl
import pymupdf

import main


class TestIssue4ConservationIntegration(unittest.TestCase):
    def test_01_digital_pdf_conservation_pass_and_review_needed(self):
        with tempfile.TemporaryDirectory() as td:
            pdf_path = Path(td) / "digital.pdf"
            doc = pymupdf.open()
            pg = doc.new_page()
            pg.insert_text((72, 72), "Revenue 2025: $1,250,000 and margin 14.5%.")
            doc.save(str(pdf_path))
            doc.close()

            cp_ok = {
                "physical_page_number": 1,
                "content": {"raw_markdown": "Revenue 2025: $1,250,000 and margin 14.5%."},
            }
            res_ok = main._run_pdf_conservation_check(pdf_path, [cp_ok])
            self.assertEqual(res_ok["status"], "PASS")
            self.assertEqual(res_ok["pages_checked"], 1)
            self.assertEqual(res_ok["pages_pass"], 1)

            cp_miss = {
                "physical_page_number": 1,
                "content": {"raw_markdown": "Revenue summary only."},
            }
            res_miss = main._run_pdf_conservation_check(pdf_path, [cp_miss])
            self.assertEqual(res_miss["status"], "REVIEW_NEEDED")
            self.assertEqual(res_miss["pages_review_needed"], 1)
            self.assertTrue(res_miss["warnings"])

    def test_02_scanned_pdf_reports_not_applicable_never_pass(self):
        with tempfile.TemporaryDirectory() as td:
            pdf_path = Path(td) / "scanned.pdf"
            doc = pymupdf.open()
            doc.new_page()  # blank/image-only page with 0 native text
            doc.save(str(pdf_path))
            doc.close()

            cp = {"physical_page_number": 1, "content": {"raw_markdown": "OCR text here"}}
            res = main._run_pdf_conservation_check(pdf_path, [cp])
            self.assertEqual(res["status"], "NOT_APPLICABLE")
            self.assertNotEqual(res["status"], "PASS")
            self.assertEqual(res["pages_not_applicable"], 1)

    def test_03_missing_source_file_reports_error(self):
        missing = Path("nonexistent_conservation_source_xyz.pdf")
        res_pdf = main._run_pdf_conservation_check(missing, [])
        self.assertEqual(res_pdf["status"], "ERROR")
        res_csv = main._run_document_conservation_check(missing, "csv", [])
        self.assertEqual(res_csv["status"], "ERROR")

    def test_04_csv_xlsx_docx_and_txt_formats_through_production_helper(self):
        with tempfile.TemporaryDirectory() as td:
            # CSV -> PASS
            csv_path = Path(td) / "data.csv"
            with open(csv_path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["Item", "Amount"])
                w.writerow(["Widget", "100"])
            csv_units = [{"tables_data": [{"headers": ["Item", "Amount"], "rows": [["Widget", "100"]]}]}]
            self.assertEqual(main._run_document_conservation_check(csv_path, "csv", csv_units)["status"], "PASS")

            # XLSX -> PASS
            xlsx_path = Path(td) / "data.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.append(["Dept", "Budget"])
            ws.append(["Ops", 500])
            wb.save(str(xlsx_path))
            xlsx_units = [{"tables_data": [{"headers": ["Dept", "Budget"], "rows": [["Ops", "500"]]}]}]
            self.assertEqual(main._run_document_conservation_check(xlsx_path, "xlsx", xlsx_units)["status"], "PASS")

            # DOCX -> REVIEW_NEEDED when table row missing
            docx_path = Path(td) / "memo.docx"
            d = docx.Document()
            d.add_paragraph("Approved budget is $500.")
            t = d.add_table(rows=2, cols=2)
            t.cell(0, 0).text = "Role"
            t.cell(0, 1).text = "Count"
            t.cell(1, 0).text = "Analyst"
            t.cell(1, 1).text = "4"
            d.save(str(docx_path))
            docx_units = [{"content": {"raw_markdown": "Approved budget is $500."}, "tables_data": []}]
            self.assertEqual(main._run_document_conservation_check(docx_path, "docx", docx_units)["status"], "REVIEW_NEEDED")

            # TXT -> NOT_APPLICABLE
            txt_path = Path(td) / "note.txt"
            txt_path.write_text("Plain text memo.", encoding="utf-8")
            self.assertEqual(main._run_document_conservation_check(txt_path, "txt", [])["status"], "NOT_APPLICABLE")

    def test_05_non_pdf_production_extractor_invokes_conservation_checker_and_exposes_status(self):
        with tempfile.TemporaryDirectory() as td:
            csv_path = Path(td) / "prod_sample.csv"
            with open(csv_path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["Metric", "Value"])
                w.writerow(["Orders", "42"])

            with patch("main.conservation_checker.check_csv_conservation", wraps=main.conservation_checker.check_csv_conservation) as spy:
                doc_row, chunks, _warnings = main._extract_non_pdf_attachment_to_chunks(
                    file_path=str(csv_path),
                    original_filename="prod_sample.csv",
                    file_sha256="a" * 64,
                    file_format="csv",
                    mime_type="text/csv",
                    email_link_meta={"email_subject": "Test"},
                )

            self.assertEqual(spy.call_count, 1)
            self.assertTrue(len(chunks) >= 1)
            cc = doc_row["metadata"]["conservation_check"]
            self.assertEqual(cc["status"], "PASS")
            self.assertEqual(cc["format"], "csv")


if __name__ == "__main__":
    unittest.main()
