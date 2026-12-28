import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

import document_processor
import matrix_geometry


class TestPhaseC73Remediation(unittest.TestCase):
    def test_synthetic_matrix_with_faint_left_border_and_pastel_one_col_bar(self):
        # Build upright synthetic matrix with title row + 3 data rows, faint left border, and pastel 1-col bar
        img = np.full((340, 620, 3), 255, dtype=np.uint8)
        # Title row [30..85] (dy=55), Data rows [85..125, 125..165, 165..205] (dy=40)
        for y in (30, 85, 125, 165, 205):
            cv2.line(img, (40, y), (580, y), (50, 50, 50), 2)
        # Faint left border at x=220 (gray=185, only in data rows), strong borders at 280, 340, 400, 460
        cv2.line(img, (220, 85), (220, 205), (165, 165, 165), 1)
        for x in (280, 340, 400, 460):
            cv2.line(img, (x, 85), (x, 205), (50, 50, 50), 2)

        # Legend below grid
        cv2.rectangle(img, (240, 240), (265, 260), (186, 200, 240), -1)  # Pastel peach
        cv2.rectangle(img, (380, 240), (405, 260), (179, 198, 130), -1)  # Pastel teal

        # Row 0: pastel peach 1-column bar in col 0 [222..278]
        cv2.rectangle(img, (222, 91), (278, 119), (186, 200, 240), -1)
        # Row 1: blank
        # Row 2: pastel teal 3-column bar [222..398]
        cv2.rectangle(img, (222, 171), (398, 199), (179, 198, 130), -1)

        parsed = {
            "tables": [{
                "headers": ["Item", "2025", "2026", "2027", "2028"],
                "rows": [["Row Alpha"], ["Row Blank"], ["Row Gamma"]],
            }],
            "visual_elements": [
                {"element_id": "el_leg_1", "element_type": "legend_item", "exact_text": "Cat Peach"},
                {"element_id": "el_leg_2", "element_type": "legend_item", "exact_text": "Cat Teal"},
            ],
            "relationships": [],
        }

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "synth_pastel.png"
            cv2.imwrite(str(p), img)
            refined, geom = matrix_geometry.refine_matrix_reconstruction(p, parsed, 1)
            self.assertEqual(geom["status"], "OK")
            bars = geom["bars"]
            self.assertEqual(len(bars), 2)
            self.assertEqual(bars[0]["matrix_row"], "Row Alpha")
            self.assertEqual(bars[0]["start_year"], "2025")
            self.assertEqual(bars[0]["end_year"], "2025")
            self.assertEqual(bars[0]["legend_category"], "Cat Peach")
            self.assertEqual(bars[1]["matrix_row"], "Row Gamma")
            self.assertEqual(bars[1]["start_year"], "2025")
            self.assertEqual(bars[1]["end_year"], "2027")
            self.assertEqual(bars[1]["legend_category"], "Cat Teal")

    def test_cross_page_table_continuation_links_matching_headers(self):
        pages = [
            {
                "page_number": 21,
                "table_signatures": [{"table_index": 0, "columns": ["Risk", "Description", "Mitigations"], "table_title": "Principal risks"}],
            },
            {
                "page_number": 22,
                "table_signatures": [{"table_index": 0, "columns": ["Risk", "Description", "Mitigations"], "table_title": "Principal risks"}],
            },
        ]
        links = document_processor.reconstruct_cross_page_tables(pages)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["from_page"], 21)
        self.assertEqual(links[0]["to_page"], 22)


if __name__ == "__main__":
    unittest.main()
