"""Phase D.9 unseen-document generalisation tests.

These tests verify that core extraction, table-repair, matrix, hierarchy,
infographic, orientation, and chunking pipelines work on arbitrary business
layouts unrelated to Financial.pdf.
"""

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

import chunker
import diagram_extractor
import document_processor
import matrix_geometry
import orientation_pilot


class TestUnseenDocumentGeneralisation(unittest.TestCase):
    def test_1_quarterly_colour_matrix_with_top_legend(self):
        # 6-column quarterly matrix with 3-category legend placed ABOVE the grid
        img = np.full((380, 760, 3), 255, dtype=np.uint8)
        x_cols = [220, 305, 390, 475, 560, 645, 730]
        y_rows = [120, 180, 240, 300]
        for y in y_rows:
            cv2.line(img, (40, y), (730, y), (40, 40, 40), 2)
        for x in x_cols:
            cv2.line(img, (x, 120), (x, 300), (40, 40, 40), 2)

        # Top legend swatches (3 unfamiliar categories, realistic chart fills)
        cv2.rectangle(img, (60, 35), (90, 60), (150, 225, 165), -1)    # Mint Green -> Active
        cv2.rectangle(img, (240, 35), (270, 60), (240, 200, 140), -1)  # Sky Blue -> Planned
        cv2.rectangle(img, (420, 35), (450, 60), (160, 170, 245), -1)  # Coral Red -> Deprecated

        # Row 0: Q1 2025 .. Q3 2025 (cols 0..3) in Mint Green
        cv2.rectangle(img, (224, 132), (471, 168), (150, 225, 165), -1)
        # Row 1: Q2 2025 .. Q1 2026 (cols 1..5) in Sky Blue
        cv2.rectangle(img, (309, 192), (641, 228), (240, 200, 140), -1)
        # Row 2: Q1 2026 .. Q2 2026 (cols 4..6) in Coral Red
        cv2.rectangle(img, (564, 252), (726, 288), (160, 170, 245), -1)

        for y in y_rows:
            cv2.line(img, (40, y), (730, y), (40, 40, 40), 2)
        for x in x_cols:
            cv2.line(img, (x, 120), (x, 300), (40, 40, 40), 2)

        with tempfile.TemporaryDirectory() as tmpdir:
            img_path = Path(tmpdir) / "quarterly_matrix.png"
            cv2.imwrite(str(img_path), img)
            res = matrix_geometry.analyze_matrix_image(
                img_path,
                year_headers=["Q1 2025", "Q2 2025", "Q3 2025", "Q4 2025", "Q1 2026", "Q2 2026"],
                row_labels=["Billing API", "SSO Gateway", "Legacy SOAP"],
                legend_labels=["Active", "Planned", "Deprecated"],
            )

        self.assertEqual(res["status"], "OK")
        self.assertEqual(len(res["legend_swatches"]), 3)
        self.assertEqual(len(res["bars"]), 3)
        self.assertEqual(res["bars"][0]["start_year"], "Q1 2025")
        self.assertEqual(res["bars"][0]["end_year"], "Q3 2025")
        self.assertEqual(res["bars"][0]["legend_category"], "Active")
        self.assertEqual(res["bars"][1]["start_year"], "Q2 2025")
        self.assertEqual(res["bars"][1]["end_year"], "Q1 2026")
        self.assertEqual(res["bars"][1]["legend_category"], "Planned")
        self.assertEqual(res["bars"][2]["start_year"], "Q1 2026")
        self.assertEqual(res["bars"][2]["end_year"], "Q2 2026")
        self.assertEqual(res["bars"][2]["legend_category"], "Deprecated")

    def test_2_unrelated_business_hierarchy_diagram(self):
        # Synthetic org/architecture hierarchy: VP Engineering -> (Backend, Platform)
        img = np.full((360, 640, 3), 255, dtype=np.uint8)
        # Parent box
        cv2.rectangle(img, (220, 30), (420, 90), (40, 40, 40), 2)
        # Child boxes
        cv2.rectangle(img, (80, 210), (260, 270), (40, 40, 40), 2)
        cv2.rectangle(img, (380, 210), (560, 270), (40, 40, 40), 2)
        # Connector lines: vertical stem -> horizontal bus -> vertical drops
        cv2.line(img, (320, 90), (320, 150), (40, 40, 40), 2)
        cv2.line(img, (170, 150), (470, 150), (40, 40, 40), 2)
        cv2.line(img, (170, 150), (170, 210), (40, 40, 40), 2)
        cv2.line(img, (470, 150), (470, 210), (40, 40, 40), 2)

        ocr_items = [
            {"text": "VP Engineering", "x0": 240, "y0": 48, "x1": 400, "y1": 72, "score": 0.99},
            {"text": "Backend Team", "x0": 100, "y0": 228, "x1": 240, "y1": 252, "score": 0.99},
            {"text": "Platform Team", "x0": 400, "y0": 228, "x1": 540, "y1": 252, "score": 0.99},
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            img_path = Path(tmpdir) / "org_hierarchy.png"
            cv2.imwrite(str(img_path), img)
            res = diagram_extractor.analyze_diagram_image(img_path, ocr_items=ocr_items, pdf_page_position=1)

        texts = {el.get("exact_text") for el in res.get("elements", []) if el.get("exact_text")}
        self.assertIn("VP Engineering", texts)
        self.assertIn("Backend Team", texts)
        self.assertIn("Platform Team", texts)
        self.assertGreaterEqual(len(res.get("connectors", [])), 1)
        self.assertGreaterEqual(len(res.get("relationships", [])), 1)

    def test_3_saas_kpi_infographic(self):
        vision_rec = {
            "page_number": 1,
            "page_layout_type": "kpi_infographic",
            "visual_elements": [
                {"element_id": "k1", "element_type": "kpi_card", "exact_text": "Annual Recurring Revenue", "numerical_value": "$4.8m", "unit_or_currency": "$m", "period_or_context": "Q4 2025", "bounding_box": [100, 50, 250, 300]},
                {"element_id": "k2", "element_type": "kpi_card", "exact_text": "Net Revenue Retention", "numerical_value": "118%", "unit_or_currency": "%", "period_or_context": "Q4 2025", "bounding_box": [100, 350, 250, 600]},
                {"element_id": "k3", "element_type": "kpi_card", "exact_text": "Logo Churn", "numerical_value": "1.8%", "unit_or_currency": "%", "period_or_context": "Q4 2025", "bounding_box": [100, 650, 250, 900]},
            ],
            "relationships": [],
        }
        out = document_processor.reconcile_kpi_infographic_reconstruction(vision_rec, page_number=1)
        self.assertEqual(len(out["visual_elements"]), 3)
        vals = {el["exact_text"]: el["numerical_value"] for el in out["visual_elements"]}
        self.assertEqual(vals["Annual Recurring Revenue"], "$4.8m")
        self.assertEqual(vals["Net Revenue Retention"], "118%")
        self.assertEqual(vals["Logo Churn"], "1.8%")

    def test_4_three_page_invoice_table_continuation(self):
        cols = ["SKU", "Item Description", "Qty", "Unit Price ($)", "Line Total ($)"]
        pages = [
            {
                "page_number": 1,
                "table_signatures": [{"table_index": 0, "table_title": "Invoice #INV-9042 Items", "columns": cols, "row_count": 18}],
            },
            {
                "page_number": 2,
                "table_signatures": [{"table_index": 0, "table_title": "Invoice #INV-9042 Items (continued)", "columns": cols, "row_count": 20}],
            },
            {
                "page_number": 3,
                "table_signatures": [{"table_index": 0, "table_title": "Invoice #INV-9042 Items (cont'd)", "columns": cols, "row_count": 9}],
            },
        ]
        links = document_processor.reconstruct_cross_page_tables(pages)
        self.assertEqual(len(links), 2)
        self.assertEqual((links[0]["from_page"], links[0]["to_page"]), (1, 2))
        self.assertEqual((links[1]["from_page"], links[1]["to_page"]), (2, 3))
        self.assertEqual(links[0]["shared_columns"], cols)

    def test_5_rotated_scanned_invoice_orientation(self):
        # Synthetic upright image with horizontal text-like bands, then rotated 90 deg CW
        upright = np.full((600, 420, 3), 255, dtype=np.uint8)
        for y in range(60, 420, 35):
            cv2.rectangle(upright, (40, y), (360, y + 12), (20, 20, 20), -1)
        rotated = orientation_pilot.rotate_image_by_deg(upright, 90)

        # Deterministic mock OCR returning readable horizontal boxes only at 270 deg CW (to undo 90 deg CW)
        from types import SimpleNamespace

        def mock_ocr(cand_img):
            h, w = cand_img.shape[:2]
            top_dark = (cand_img[: h // 2] < 100).sum()
            bot_dark = (cand_img[h // 2 :] < 100).sum()
            if h > w and top_dark > bot_dark:
                return SimpleNamespace(
                    boxes=[
                        [[40, 60], [220, 60], [220, 80], [40, 80]],
                        [[40, 100], [240, 100], [240, 120], [40, 120]],
                        [[40, 140], [200, 140], [200, 160], [40, 160]],
                        [[40, 180], [210, 180], [210, 200], [40, 200]],
                    ],
                    txts=["INVOICE #4410", "TOTAL DUE $1,250.00", "NET 30 DAYS", "ACME LOGISTICS"],
                    scores=[0.98, 0.97, 0.96, 0.95],
                )
            return SimpleNamespace(
                boxes=[[[60, 40], [80, 40], [80, 220], [60, 220]]],
                txts=["I"],
                scores=[0.40],
            )

        orient_res = orientation_pilot.verify_page_orientation_independently(rotated, mock_ocr)
        self.assertEqual(orient_res[0], 270)
        self.assertEqual(orient_res[1], "CORRECTED")

    def test_6_multi_level_headers_arbitrary_column_counts(self):
        # 4-column quarterly split
        self.assertEqual(
            document_processor._repair_merged_date_headers(["Segment", "Q1 2025 Q2 2025 Q3 2025", "", ""]),
            ["Segment", "Q1 2025", "Q2 2025", "Q3 2025"],
        )
        # 6-column 2-level deduplication without domain-specific words
        raw_6 = [
            "Region",
            "2025.North North America",
            "2025.EMEA",
            "2024.North North America",
            "2024.EMEA",
            "2023.Total",
        ]
        self.assertEqual(
            document_processor._repair_merged_date_headers(raw_6),
            ["Region", "2025.North America", "2025.EMEA", "2024.North America", "2024.EMEA", "2023.Total"],
        )
        # 7-column monthly header split
        self.assertEqual(
            document_processor._repair_merged_date_headers(["Store", "Jan 2025", "Feb 2025 Mar 2025", "", "Apr 2025", "May 2025 Jun 2025", ""]),
            ["Store", "Jan 2025", "Feb 2025", "Mar 2025", "Apr 2025", "May 2025", "Jun 2025"],
        )

    def test_7_unfamiliar_chart_axes_legend_and_chunking(self):
        canonical_page = {
            "document_id": "unseen_saas_001",
            "physical_page_number": 4,
            "page_id": "unseen_saas_001_p004",
            "source_selection": {
                "source_stage": "live_test",
                "source_json_path": "unseen_page_004.json",
                "source_json_sha256": "a" * 64,
                "canonical_image_path": "unseen_page_004.png",
                "canonical_image_sha256": "b" * 64,
            },
            "quality_and_uncertainty": {
                "extraction_status": "COMPLETE",
                "visual_reconstruction_status": "COMPLETE",
                "has_unresolved_uncertainty": False,
            },
            "content": {"structured_blocks": [], "local_tables": []},
            "gemini_reconstructions": [
                {
                    "sidecar_id": "chart_r01",
                    "expected_kind": "bar_chart",
                    "visual_elements": [
                        {"element_id": "t1", "element_type": "chart_title", "exact_text": "Cloud Latency by Region (ms)"},
                        {"element_id": "ax1", "element_type": "axis_label", "exact_text": "P95 Latency (ms)"},
                        {"element_id": "lg1", "element_type": "legend_item", "exact_text": "us-east-1", "description_or_label": "teal"},
                        {"element_id": "s1", "element_type": "chart_series", "exact_text": "us-east-1 Q1", "numerical_value": 42, "unit_or_currency": "ms"},
                    ],
                    "relationships": [
                        {"source_id": "lg1", "target_id": "s1", "relationship_type": "legend_to_series", "evidence": "Teal bar for us-east-1"}
                    ],
                    "tables": [],
                    "uncertain_items": [],
                }
            ],
            "extraction_provenance": {},
        }
        chunks, _, _ = chunker.chunk_single_page(canonical_page)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0]["content_type"], "visual")
        self.assertIn("Cloud Latency by Region (ms)", chunks[0]["content"])
        self.assertIn("us-east-1", chunks[0]["content"])
        comp = document_processor.assess_structural_completeness(
            "Cloud Latency by Region (ms)",
            tables_data=[],
            visual_reconstructions=canonical_page["gemini_reconstructions"],
        )
        self.assertEqual(comp["status"], "COMPLETE")

    def test_8_currency_and_unit_normalisation_isolation(self):
        import answer

        # Same currency, different scales must stay distinct
        self.assertEqual(answer._normalize_unit_family("$m"), "currency:usd:million")
        self.assertEqual(answer._normalize_unit_family("$bn"), "currency:usd:billion")
        self.assertEqual(answer._normalize_unit_family("€000"), "currency:eur:thousand")
        self.assertEqual(answer._normalize_unit_family("€m"), "currency:eur:million")
        self.assertEqual(answer._normalize_unit_family("£m"), "currency:gbp:million")
        self.assertEqual(answer._normalize_unit_family("£bn"), "currency:gbp:billion")
        self.assertEqual(answer._normalize_unit_family("¥"), "currency:jpy:base")

        # Different currencies with same scale must never collapse to the same family
        self.assertNotEqual(
            answer._normalize_unit_family("USD millions"),
            answer._normalize_unit_family("EUR millions"),
        )
        calc_mixed = answer.calculate_with_decimal(
            "sum",
            [{"label": "US", "number_str": "10", "unit": "USD millions"}, {"label": "EU", "number_str": "20", "unit": "EUR millions"}],
        )
        self.assertFalse(calc_mixed["valid"])
        self.assertIn("Incompatible units", calc_mixed["error"])

        # Same currency & scale succeeds
        calc_usd = answer.calculate_with_decimal(
            "sum",
            [{"label": "Q1", "number_str": "10.5", "unit": "$m"}, {"label": "Q2", "number_str": "14.5", "unit": "$m"}],
            unit="$m",
        )
        self.assertTrue(calc_usd["valid"])
        self.assertEqual(calc_usd["result"], "25.0")

        # Generic unit_hint inference
        self.assertEqual(document_processor._infer_unit_hint("Revenue ($000)"), "($000)")
        self.assertEqual(document_processor._infer_unit_hint("Operating Costs (€m)"), "(€m)")
        self.assertEqual(document_processor._infer_unit_hint("Staffing (FTE)"), "(FTE)")

    def test_9_multicurrency_and_non_financial_tables(self):
        # A. Multi-currency financial table
        tbl_mc = document_processor._build_table_dict(
            table_index=0,
            headers=["Subsidiary", "Revenue ($m)", "OpEx (€m)", "Tax (¥m)"],
            rows=[["North America", "120.5", "80.2", "0"], ["Europe", "45.0", "38.5", "0"]],
            title="Regional Results ($m / €m)",
        )
        self.assertIsNotNone(tbl_mc)
        self.assertEqual(tbl_mc["headers"][1], "Revenue ($m)")

        # B. Non-financial business table with unfamiliar headers
        tbl_nf = document_processor._build_table_dict(
            table_index=1,
            headers=["Service Region", "P99 Latency (ms)", "Error Budget (%)", "On-Call Team"],
            rows=[["us-west-2", "38", "99.95%", "Core-Infra"], ["eu-central-1", "44", "99.90%", "EU-SRE"]],
            title="Reliability Scorecard (%)",
        )
        self.assertEqual(tbl_nf["unit_hint"], "(%)")
        chunks = chunker.chunk_local_table(
            {"document_id": "sre_01", "physical_page_number": 2, "page_id": "sre_01_p002", "source_selection": {"source_stage": "test", "source_json_path": "p2.json", "source_json_sha256": "a" * 64, "canonical_image_path": "p2.png", "canonical_image_sha256": "b" * 64}, "quality_and_uncertainty": {"extraction_status": "COMPLETE"}, "extraction_provenance": {}},
            tbl_nf,
            0,
            "Reliability Scorecard",
            ["Reliability Scorecard"],
        )
        self.assertEqual(len(chunks), 1)
        self.assertIn("us-west-2", chunks[0]["content"])
        self.assertIn("99.95%", chunks[0]["content"])

    def test_10_pure_prose_pdf_real_pymupdf_and_chunking(self):
        import pymupdf

        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_path = Path(tmpdir) / "pure_prose.pdf"
            doc = pymupdf.open()
            page = doc.new_page()
            page.insert_text(
                (72, 72),
                "Quarterly Engineering Memo\n\n"
                "During the third quarter, the platform team migrated all batch pipelines "
                "to stateless workers. No tables or charts are included in this memorandum.",
                fontsize=12,
            )
            doc.save(str(pdf_path))
            doc.close()

            # Real PyMuPDF extraction
            rdoc = pymupdf.open(str(pdf_path))
            text = rdoc[0].get_text("text")
            rdoc.close()
            self.assertIn("stateless workers", text)

            canonical_page = {
                "document_id": "prose_001",
                "physical_page_number": 1,
                "page_id": "prose_001_p001",
                "source_selection": {"source_stage": "real_pymupdf", "source_json_path": "p1.json", "source_json_sha256": "a" * 64, "canonical_image_path": "p1.png", "canonical_image_sha256": "b" * 64},
                "quality_and_uncertainty": {"extraction_status": "COMPLETE", "visual_reconstruction_status": "NONE", "has_unresolved_uncertainty": False},
                "content": {"structured_blocks": [{"block_index": 0, "block_type": "paragraph", "text": text.strip()}], "local_tables": []},
                "gemini_reconstructions": [],
                "extraction_provenance": {},
            }
            chunks, _, _ = chunker.chunk_single_page(canonical_page)
            self.assertEqual(len(chunks), 1)
            self.assertEqual(chunks[0]["content_type"], "text")
            self.assertIn("stateless workers", chunks[0]["content"])

    def test_11_multi_attachment_eml_intake_and_extraction(self):
        from email.message import EmailMessage
        import openpyxl
        import email_processor

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            xlsx_path = tmp / "metrics.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Metrics"
            ws.append(["Region", "Sales ($000)"])
            ws.append(["APAC", 410])
            wb.save(xlsx_path)

            msg = EmailMessage()
            msg["Subject"] = "Q4 Unseen Package"
            msg["From"] = "ops@example.com"
            msg["To"] = "finance@example.com"
            msg.set_content("Please review the attached multi-format package.")
            msg.add_attachment(xlsx_path.read_bytes(), maintype="application", subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename="metrics.xlsx")
            msg.add_attachment(b"sku,qty\nA1,12\n", maintype="text", subtype="csv", filename="stock.csv")
            msg.add_attachment(b"Plain text summary note.", maintype="text", subtype="plain", filename="note.txt")
            msg.add_attachment(b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF", maintype="application", subtype="pdf", filename="brief.pdf")

            eml_path = tmp / "multi.eml"
            eml_path.write_bytes(msg.as_bytes())
            pkg = email_processor.process_eml(eml_path, output_dir=tmp / "out")
            names = sorted(a["original_filename"] for a in pkg["attachments"])
            self.assertEqual(names, ["brief.pdf", "metrics.xlsx", "note.txt", "stock.csv"])

            att_by_name = {a["original_filename"]: Path(a["saved_path"]) for a in pkg["attachments"]}
            xlsx_ext = document_processor.extract_xlsx_document(att_by_name["metrics.xlsx"])
            self.assertEqual(xlsx_ext["extraction_status"], "COMPLETE")
            csv_ext = document_processor.extract_csv_document(att_by_name["stock.csv"])
            self.assertEqual(csv_ext["extraction_status"], "COMPLETE")
            txt_ext = document_processor.extract_txt_or_md_document(att_by_name["note.txt"])
            self.assertEqual(txt_ext["extraction_status"], "COMPLETE")

    def test_12_multilingual_and_unfamiliar_timeline_periods(self):
        pat = diagram_extractor._TIMELINE_PERIOD_RE
        for lbl in [
            "Janvier", "Février", "Août", "Décembre",
            "März", "Oktober", "Dezember",
            "Enero", "Agosto", "Diciembre",
            "FY2025", "FY 2024-25", "Q3 2025", "2025 Q4",
            "Sprint 1", "Milestone 4", "2025-03-31", "31/03/2025",
        ]:
            self.assertIsNotNone(pat.match(lbl), f"Expected timeline period match for {lbl!r}")

    def test_13_real_rapidocr_scanned_image_orientation(self):
        """Real RapidOCR + OpenCV orientation test on a freshly generated scanned-style image."""
        from PIL import Image, ImageDraw, ImageFont
        from rapidocr import RapidOCR

        pil_img = Image.new("RGB", (700, 900), "white")
        draw = ImageDraw.Draw(pil_img)
        font = ImageFont.load_default()
        lines = [
            "ACME CLOUD SERVICES INVOICE #8841",
            "Billing Period: Q1 2026 (USD)",
            "Compute Cluster Usage: $3,200.00",
            "Managed Storage Tier: $1,050.00",
            "Total Amount Due: $4,250.00",
            "Payment Terms: Net 30 Days",
        ]
        for idx, txt in enumerate(lines):
            draw.text((60, 80 + idx * 70), txt, fill="black", font=font)
        # Scale up 2x so default bitmap font is crisp for real RapidOCR
        pil_img = pil_img.resize((1400, 1800), Image.Resampling.NEAREST)
        upright_bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
        rotated_bgr = orientation_pilot.rotate_image_by_deg(upright_bgr, 90)

        ocr_engine = RapidOCR()
        orient_res = orientation_pilot.verify_page_orientation_independently(rotated_bgr, ocr_engine)
        self.assertEqual(orient_res[0], 270)
        self.assertEqual(orient_res[1], "CORRECTED")


if __name__ == "__main__":
    unittest.main()
