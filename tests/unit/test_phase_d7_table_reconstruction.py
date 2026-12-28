import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pymupdf

import document_processor
import matrix_geometry


class TestPhaseD7TableReconstruction(unittest.TestCase):
    def test_synthetic_collapsed_grid_table_with_merged_cells_totals_and_timeline(self):
        with tempfile.TemporaryDirectory() as td:
            img_path = Path(td) / "synthetic_grid.png"
            h_img, w_img = 900, 1400
            img = np.full((h_img, w_img, 3), 255, dtype=np.uint8)

            # Vertical gridlines: 5 data cols + 6 timeline cols = 11 cols (12 x-lines)
            xs = [50, 150, 350, 510, 650, 790, 870, 950, 1030, 1110, 1190, 1270]
            # Horizontal gridlines: title(0-1), subhdr(1-2), 3 main rows(2-5), 2 totals(5-7), banner(7-8), 1 contingent(8-9)
            ys = [60, 110, 170, 230, 290, 350, 410, 470, 530, 590]

            # Draw outer & inner vertical lines
            for x in xs:
                cv2.line(img, (x, ys[0]), (x, ys[-1]), (0, 0, 0), 2)
            # Draw horizontal lines (omit inner h-line at ys[3] in cols 0 & 1 to create merged cells)
            for idx, y in enumerate(ys):
                if idx == 3:
                    cv2.line(img, (xs[2], y), (xs[-1], y), (0, 0, 0), 2)
                else:
                    cv2.line(img, (xs[0], y), (xs[-1], y), (0, 0, 0), 2)
            # Omit inner h-line at ys[6] in col 1 for "Totals" vertical merge
            cv2.rectangle(img, (xs[1] + 2, ys[6] - 2), (xs[2] - 2, ys[6] + 2), (255, 255, 255), -1)
            # Omit vertical dividers in title row (ys[0]..ys[1]) across cols 0..2
            for x in (xs[1], xs[2]):
                cv2.rectangle(img, (x - 2, ys[0] + 2), (x + 2, ys[1] - 2), (255, 255, 255), -1)

            # Coloured timeline bars in timeline zone (xs[5]..xs[11])
            # Row 1 (2025-2027): pink/blue-ish bar; Row 2 (2025-2028): green bar; Row 3 (2025-2026): pink bar
            cv2.rectangle(img, (xs[5] + 2, ys[2] + 6), (xs[8] - 2, ys[3] - 6), (180, 190, 240), -1)
            cv2.rectangle(img, (xs[5] + 2, ys[3] + 6), (xs[9] - 2, ys[4] - 6), (170, 200, 130), -1)
            cv2.rectangle(img, (xs[5] + 2, ys[4] + 6), (xs[7] - 2, ys[5] - 6), (180, 190, 240), -1)

            # Legend swatches below timeline
            cv2.rectangle(img, (810, 420), (860, 455), (180, 190, 240), -1)
            cv2.rectangle(img, (1010, 420), (1060, 455), (170, 200, 130), -1)
            cv2.imwrite(str(img_path), img)

            def _box(x0, y0, x1, y1, txt):
                return ([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], txt)

            items = [
                _box(70, 70, 320, 95, "Sample Settlement Summary"),
                _box(660, 70, 780, 95, "Net (£m)"),
                _box(820, 70, 1150, 95, "Expected period"),
                _box(60, 125, 130, 155, "Code"),
                _box(170, 125, 310, 155, "Description"),
                _box(360, 125, 490, 155, "Category"),
                _box(530, 125, 630, 155, "2024-25"),
                _box(670, 125, 770, 155, "2023-24"),
                _box(800, 125, 860, 155, "2025"),
                _box(880, 125, 940, 155, "2026"),
                _box(960, 125, 1020, 155, "2027"),
                _box(1040, 125, 1100, 155, "2028"),
                _box(1120, 125, 1180, 155, "2029"),
                _box(1200, 125, 1260, 155, "2030"),
                # Main rows (merged Code 101 / Alpha across rows 1 & 2)
                _box(70, 215, 120, 245, "101"),
                _box(170, 215, 290, 245, "Alpha"),
                _box(365, 185, 480, 215, "Receivables"),
                _box(550, 185, 610, 215, "250"),
                _box(690, 185, 750, 215, "310"),
                _box(365, 245, 480, 275, "Payables"),
                _box(540, 245, 620, 275, "(120)"),
                _box(680, 245, 760, 275, "(95)"),
                _box(70, 305, 120, 335, "102"),
                _box(170, 305, 290, 335, "Beta"),
                _box(365, 305, 480, 335, "Provision"),
                _box(540, 305, 620, 335, "(1,200)"),
                # Deliberately leave 2023-24 blank for row 3 (missing cell)
                # Totals section (col 0 blank, col 1 merged)
                _box(170, 395, 310, 425, "Summary Totals"),
                _box(365, 365, 495, 395, "Assets (Note 1)"),
                _box(550, 365, 610, 395, "250"),
                _box(690, 365, 750, 395, "310"),
                _box(365, 425, 450, 455, "Total"),
                _box(540, 425, 620, 455, "(1,070)"),
                _box(690, 425, 750, 455, "215"),
                # Contingent banner + 1 row
                _box(70, 485, 420, 515, "Contingent Items"),
                _box(365, 545, 495, 575, "Guarantees (10)"),
                _box(540, 545, 620, 575, "(50)"),
                _box(680, 545, 760, 575, "(40)"),
                # Legend labels
                _box(870, 425, 980, 450, "Asset"),
                _box(1070, 425, 1180, 450, "Provision"),
            ]

            def fake_ocr(_path):
                return SimpleNamespace(boxes=[x[0] for x in items], txts=[x[1] for x in items])

            out = matrix_geometry.reconstruct_collapsed_grid_tables(
                img_path, ocr_engine=fake_ocr, page_number=42
            )
            self.assertIsNotNone(out)
            self.assertEqual(len(out["tables"]), 3, f"Unexpected tables in out={out}")

            t0, t1, t2 = out["tables"]
            self.assertEqual(t0["table_title"], "Sample Settlement Summary")
            self.assertEqual(t0["source_page"], 42)
            self.assertIsInstance(t0["bbox"], list)
            self.assertEqual(len(t0["rows"]), 3)
            # Merged cell inheritance for row 2
            self.assertEqual(t0["rows"][1][:5], ["101", "Alpha", "Payables", "(120)", "(95)"])
            # Missing cell preserved as empty string rather than hallucinated
            self.assertEqual(t0["rows"][2][4], "")

            self.assertEqual(t1["table_title"], "Summary Totals")
            self.assertEqual(t1["rows"], [["Assets (Note 1)", "250", "310"], ["Total", "(1,070)", "215"]])

            self.assertEqual(t2["table_title"], "Contingent Items")
            self.assertEqual(t2["rows"], [["Guarantees (10)", "(50)", "(40)"]])

            tl = out["timeline"]
            self.assertIsNotNone(tl)
            self.assertEqual(tl["timeline_years"], ["2025", "2026", "2027", "2028", "2029", "2030"])
            self.assertEqual(len(tl["legend_items"]), 2)
            self.assertEqual(len(tl["bars"]), 3)
            self.assertEqual(tl["bars"][0]["start_year"], "2025")
            self.assertEqual(tl["bars"][0]["end_year"], "2027")

    def test_ordinary_pdf_and_non_grid_image_unaffected(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            # Non-grid blank image returns None
            blank_p = td_p / "blank.png"
            cv2.imwrite(str(blank_p), np.full((300, 400, 3), 255, dtype=np.uint8))
            self.assertIsNone(matrix_geometry.reconstruct_collapsed_grid_tables(blank_p))

            # Ordinary digital PDF profiling & text extraction remain intact
            pdf_p = td_p / "ordinary.pdf"
            doc = pymupdf.open()
            pg = doc.new_page()
            pg.insert_text((72, 72), "Quarterly Sales\nRegion | Q1 | Q2\nNorth | 100 | 120")
            doc.save(pdf_p)
            doc.close()
            v_res = document_processor.validate_pdf(pdf_p)
            self.assertTrue(v_res["valid"])
            self.assertEqual(v_res["page_count"], 1)


if __name__ == "__main__":
    unittest.main()

