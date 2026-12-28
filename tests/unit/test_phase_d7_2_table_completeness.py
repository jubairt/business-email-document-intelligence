import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

import chunker
import matrix_geometry


class TestPhaseD72TableCompleteness(unittest.TestCase):
    def _build_synthetic_14_row_table_and_timeline(self):
        rows = [[f"A{i}", f"Item {i}", "Area", str(100 + i), str(200 + i), ""] for i in range(1, 15)]
        tbl = {
            "table_index": 0,
            "table_title": "Synthetic Settlement Summary",
            "headers": ["Article", "Brief Description", "SoFP Area", "2024-25 (£m)", "2023-24 (£m)", "Expected period"],
            "rows": rows,
            "timeline_group_header": "Expected period",
            "bbox": [100, 200, 900, 800],
            "units": "£m",
        }
        bars = [
            {
                "row_index": i,
                "matrix_row": f"A{i+1} | Item {i+1} | Area",
                "start_year": "2025",
                "end_year": str(2025 + i),
                "legend_category": "Category A",
                "bounding_box": [910, 250 + i * 30, 980 + i * 10, 275 + i * 30],
                "verification_status": "GEOMETRICALLY_VERIFIED",
            }
            for i in range(14)
        ]
        return tbl, {"bars": bars}

    def test_14_timeline_ranges_and_values_unchanged_and_deterministic_chunks(self):
        tbl, tl = self._build_synthetic_14_row_table_and_timeline()
        orig_fin_cols = [r[:5] for r in tbl["rows"]]
        enriched = chunker.enrich_tables_with_timeline([tbl], tl)
        self.assertEqual(len(enriched), 1)
        for i, row in enumerate(enriched[0]["rows"]):
            self.assertEqual(row[:5], orig_fin_cols[i])
            self.assertEqual(row[5], f"2025–{2025 + i}")
        self.assertEqual(enriched[0]["bbox"], [100, 200, 900, 800])

        page_rec = {
            "document_id": "synth_d72_doc",
            "original_filename": "synthetic.pdf",
            "physical_page_number": 7,
            "content_type": "pdf",
            "content": {"structured_blocks": [], "local_tables": [tbl]},
            "reconstructed_timeline": tl,
            "source_references": {"source_stage": "unit_test"},
            "extraction_provenance": {"extraction_method": "unit_test"},
            "quality_status": {"extraction_status": "COMPLETE"},
        }
        c1 = chunker.chunk_single_page(page_rec)[0]
        c2 = chunker.chunk_single_page(page_rec)[0]
        self.assertEqual([c["chunk_id"] for c in c1], [c["chunk_id"] for c in c2])
        self.assertEqual([c["content"] for c in c1], [c["content"] for c in c2])
        for ch in c1:
            self.assertEqual(ch["page_numbers"], [7])
            self.assertEqual(ch["bounding_boxes"], [[100, 200, 900, 800]])
            self.assertIn("timeline_row_provenance", ch["relationships"])
        joined = "\n".join(ch["content"] for ch in c1)
        self.assertIn("Expected period: 2025–2038", joined)

    def test_mismatched_and_missing_timeline_bars_not_invented(self):
        tbl, _ = self._build_synthetic_14_row_table_and_timeline()
        tbl["rows"] = tbl["rows"][:3]
        bad_tl = {
            "bars": [
                {"row_index": 0, "matrix_row": "WRONG | LABEL", "start_year": "2025", "end_year": "2030"},
                {"row_index": 1, "matrix_row": "A2 | Item 2 | Area", "start_year": "2025", "end_year": None},
                {"row_index": 2, "matrix_row": "A3 | Item 3 | Area", "start_year": "2025", "end_year": "2029"},
            ]
        }
        enriched = chunker.enrich_tables_with_timeline([tbl], bad_tl)
        self.assertEqual(enriched[0]["rows"][0][5], "")
        self.assertEqual(enriched[0]["rows"][1][5], "")
        self.assertEqual(enriched[0]["rows"][2][5], "2025–2029")

    def test_section_bboxes_valid_and_non_overlapping_in_synthetic_grid(self):
        with tempfile.TemporaryDirectory() as td:
            img_path = Path(td) / "grid_bboxes.png"
            h_img, w_img = 900, 1400
            img = np.full((h_img, w_img, 3), 255, dtype=np.uint8)
            xs = [50, 150, 350, 510, 650, 790, 870, 950, 1030, 1110]
            ys = [60, 110, 170, 230, 290, 350, 410, 470, 530, 590]
            for x in xs:
                cv2.line(img, (x, ys[0]), (x, ys[-1]), (0, 0, 0), 2)
            for y in ys:
                cv2.line(img, (xs[0], y), (xs[-1], y), (0, 0, 0), 2)
            cv2.rectangle(img, (xs[1] + 2, ys[6] - 2), (xs[2] - 2, ys[6] + 2), (255, 255, 255), -1)
            cv2.rectangle(img, (xs[5] + 2, ys[2] + 6), (xs[7] - 2, ys[3] - 6), (180, 190, 240), -1)
            cv2.imwrite(str(img_path), img)

            def _b(x0, y0, x1, y1, t):
                return ([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], t)

            items = [
                _b(60, 125, 130, 155, "Code"), _b(170, 125, 310, 155, "Desc"),
                _b(360, 125, 490, 155, "Cat"), _b(530, 125, 630, 155, "2024-25"),
                _b(670, 125, 770, 155, "2023-24"),
                _b(800, 125, 860, 155, "2025"), _b(880, 125, 940, 155, "2026"),
                _b(960, 125, 1020, 155, "2027"), _b(1040, 125, 1100, 155, "2028"),
                _b(70, 185, 120, 215, "101"), _b(170, 185, 290, 215, "Alpha"),
                _b(365, 185, 480, 215, "Rec"), _b(550, 185, 610, 215, "100"), _b(690, 185, 750, 215, "200"),
                _b(70, 245, 120, 275, "102"), _b(170, 245, 290, 275, "Beta"),
                _b(365, 245, 480, 275, "Pay"), _b(540, 245, 620, 275, "(50)"), _b(680, 245, 760, 275, "(40)"),
                _b(70, 305, 120, 335, "103"), _b(170, 305, 290, 335, "Gamma"),
                _b(365, 305, 480, 335, "Prov"), _b(540, 305, 620, 335, "(10)"), _b(680, 305, 760, 335, "(20)"),
                _b(170, 395, 310, 425, "Totals"),
                _b(365, 365, 480, 395, "SubA"), _b(550, 365, 610, 395, "100"), _b(690, 365, 750, 395, "200"),
                _b(365, 425, 480, 455, "Total"), _b(550, 425, 610, 455, "40"), _b(690, 425, 750, 455, "140"),
                _b(70, 485, 420, 515, "Contingent"),
                _b(365, 545, 480, 575, "RiskX"), _b(540, 545, 620, 575, "(5)"), _b(680, 545, 760, 575, "(6)"),
            ]
            out = matrix_geometry.reconstruct_collapsed_grid_tables(
                img_path,
                ocr_engine=lambda _: SimpleNamespace(boxes=[i[0] for i in items], txts=[i[1] for i in items]),
                page_number=9,
            )
            self.assertIsNotNone(out)
            self.assertEqual(len(out["tables"]), 3)
            b0, b1, b2 = [t["bbox"] for t in out["tables"]]
            for b in (b0, b1, b2):
                self.assertEqual(len(b), 4)
                self.assertLess(b[0], b[2])
                self.assertLess(b[1], b[3])
            self.assertLessEqual(b0[3], b1[1])
            self.assertLessEqual(b1[3], b2[1])


if __name__ == "__main__":
    unittest.main()
