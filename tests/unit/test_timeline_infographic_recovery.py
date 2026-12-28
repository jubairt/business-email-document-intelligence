import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import diagram_extractor


class TestTimelineInfographicRecovery(unittest.TestCase):
    def _build_and_analyze_synth(self, title, periods, cards, pdf_page=13, printed_page=12):
        w_img, h_img = 1100, 1400
        img = np.full((h_img, w_img, 3), 255, dtype=np.uint8)
        cv2.rectangle(img, (60, 110), (1040, 1300), (235, 245, 235), -1)
        cv2.rectangle(img, (60, 110), (1040, 1300), (120, 140, 120), 2)
        cv2.line(img, (550, 150), (550, 1260), (60, 60, 60), 5)

        ocr_items = [{"text": title, "x0": 300, "y0": 40, "x1": 800, "y1": 85}]
        for label, y0, y1 in periods:
            cv2.rectangle(img, (485, y0), (615, y1), (180, 90, 30), -1)
            ocr_items.append({"text": label, "x0": 505, "y0": y0 + 8, "x1": 595, "y1": y1 - 8})

        for side, y0, y1, conn_y, text, icons in cards:
            x0, x1 = (90, 440) if side == "left" else (660, 1010)
            cv2.rectangle(img, (x0, y0), (x1, y1), (255, 255, 255), -1)
            if side == "left":
                cv2.line(img, (x1, conn_y), (550, conn_y), (60, 60, 60), 3)
            else:
                cv2.line(img, (550, conn_y), (x0, conn_y), (60, 60, 60), 3)
            ix_cursor = x1 - 50
            for bgr in icons:
                cv2.rectangle(img, (ix_cursor, y0 + 18), (ix_cursor + 34, y0 + 52), bgr, -1)
                ix_cursor -= 44
            ocr_items.append({"text": text, "x0": x0 + 14, "y0": y0 + 18, "x1": x0 + 230, "y1": y1 - 18})

        ocr_items.append({"text": str(printed_page), "x0": 50, "y0": 1335, "x1": 85, "y1": 1365})
        ocr_items.append({"text": "Generic Report", "x0": 110, "y0": 1335, "x1": 400, "y1": 1365})

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "synth.png"
            cv2.imwrite(str(p), img)
            return diagram_extractor.analyze_diagram_image(p, ocr_items=ocr_items, pdf_page_position=pdf_page)

    def test_synthetic_quarterly_timeline_generic_recovery(self):
        """Verify generic recovery of white cards on tinted background, icons, connectors, and timeline hierarchy."""
        res = self._build_and_analyze_synth(
            "Quarterly Roadmap 2025-26",
            [("Q1", 180, 220), ("Q2", 460, 500), ("Q3", 760, 800)],
            [
                ("left", 210, 310, 260, "Alpha launch £5.0m", [(180, 90, 40)]),
                ("right", 480, 580, 530, "Beta review 2.5%", [(50, 60, 190), (170, 190, 130)]),
                ("left", 800, 900, 850, "Gamma release", []),
            ],
            pdf_page=13,
            printed_page=12,
        )
        tl = res.get("timeline_structure")
        self.assertIsNotNone(tl)
        self.assertEqual(tl["document_level"]["title"], "Quarterly Roadmap 2025-26")
        self.assertEqual(tl["document_level"]["reporting_period"], "2025-26")
        self.assertEqual(tl["document_level"]["pdf_page_number"], 13)
        self.assertEqual(tl["document_level"]["printed_page_number"], 12)
        self.assertEqual([g["period"] for g in tl["timeline"]], ["Q1", "Q2", "Q3"])
        self.assertEqual(len(tl["timeline"][0]["events"]), 1)
        self.assertEqual(tl["timeline"][0]["events"][0]["position"], "left")
        self.assertEqual(len(tl["timeline"][0]["events"][0]["icons"]), 1)
        self.assertTrue(tl["timeline"][0]["events"][0]["connector"]["connected_to_timeline"])
        self.assertEqual(tl["timeline"][1]["events"][0]["position"], "right")
        self.assertEqual(len(tl["timeline"][1]["events"][0]["icons"]), 2)
        self.assertEqual(tl["timeline"][2]["events"][0]["icons"], [])

    def test_synthetic_multi_phase_and_straddling_uncertainty(self):
        """Verify multi-phase and multi-year layouts plus explicit straddling uncertainty detection."""
        res1 = self._build_and_analyze_synth(
            "Multi-Phase Timeline 2026-27",
            [("Phase 1", 160, 200), ("Phase 2", 420, 460), ("Phase 3", 680, 720), ("Phase 4", 900, 940), ("Phase 5", 1100, 1140)],
            [
                ("left", 170, 250, 210, "P1 Alpha", [(180, 80, 30)]),
                ("right", 260, 340, 300, "P1 Beta", [(40, 150, 40), (40, 40, 190)]),
                ("left", 430, 510, 470, "P2 Gamma", []),
                ("right", 520, 600, 560, "P2 Delta", [(170, 190, 130)]),
                ("left", 690, 770, 730, "P3 Epsilon", [(180, 80, 30)]),
                ("right", 910, 990, 950, "P4 Zeta", [(40, 40, 190)]),
                ("left", 1110, 1190, 1150, "P5 Eta", [(170, 190, 130), (180, 80, 30)]),
            ],
        )
        tl1 = res1["timeline_structure"]
        self.assertEqual([g["period"] for g in tl1["timeline"]], ["Phase 1", "Phase 2", "Phase 3", "Phase 4", "Phase 5"])
        ev1 = [ev for g in tl1["timeline"] for ev in g["events"]]
        self.assertEqual(len(ev1), 7)
        self.assertEqual(sum(len(ev["icons"]) for ev in ev1), 8)
        self.assertTrue(all(ev["confidence"] == "high" for ev in ev1))

        res2 = self._build_and_analyze_synth(
            "Year Timeline 2021-24",
            [("2021", 160, 200), ("2022", 440, 480), ("2023", 760, 800), ("2024", 1020, 1060)],
            [
                ("left", 180, 260, 220, "Y2021 Event", [(40, 40, 190)]),
                ("right", 390, 465, 415, "Straddling Event", [(180, 80, 30)]),
                ("left", 780, 860, 820, "Y2023 Event", [(170, 190, 130)]),
                ("right", 1040, 1120, 1080, "Y2024 Event", []),
            ],
        )
        tl2 = res2["timeline_structure"]
        ev2 = [ev for g in tl2["timeline"] for ev in g["events"]]
        self.assertEqual(len(ev2), 4)
        unc = [ev for ev in ev2 if ev["confidence"] == "uncertain"]
        self.assertEqual(len(unc), 1)
        self.assertIn("Straddling Event", unc[0]["text"])
        self.assertIsNotNone(unc[0]["uncertainty"])

    def test_page_17_canonical_timeline_completeness(self):
        """Validate PDF page 17 canonical record and chunks against all visual recovery criteria."""
        canon_path = PROJECT_DIR / "data" / "canonical_dataset" / "pages" / "page_017.json"
        chunks_path = PROJECT_DIR / "data" / "chunks" / "pages" / "page_017_chunks.json"
        self.assertTrue(canon_path.is_file(), f"Missing {canon_path}")
        self.assertTrue(chunks_path.is_file(), f"Missing {chunks_path}")

        canon = json.loads(canon_path.read_text(encoding="utf-8"))
        self.assertEqual(canon["physical_page_number"], 17)
        self.assertEqual(canon["page_references"]["pdf_page_position"], 17)
        self.assertEqual(canon["page_references"]["printed_page_number_int"], 16)

        vr0 = canon["gemini_reconstructions"][0]
        self.assertEqual(vr0["page_coordinate_system"], "normalized_1000")
        icons = [e for e in vr0["visual_elements"] if e.get("element_type") == "icon_or_decoration"]
        self.assertEqual(len(icons), 34)
        self.assertTrue(all(ic.get("bounding_box") is not None and ic.get("bbox_px") is not None for ic in icons))

        tl = vr0.get("timeline_structure")
        self.assertIsNotNone(tl)
        self.assertEqual(tl["document_level"]["title"], "Snapshot of activity in 2024-25")
        self.assertEqual(tl["document_level"]["reporting_period"], "2024-25")
        self.assertEqual(tl["document_level"]["pdf_page_number"], 17)
        self.assertEqual(tl["document_level"]["printed_page_number"], 16)

        expected_months = [
            "April", "May", "July", "August", "September",
            "October", "November", "December", "January", "March",
        ]
        self.assertEqual([g["period"] for g in tl["timeline"]], expected_months)

        all_events = [ev for g in tl["timeline"] for ev in g["events"]]
        self.assertEqual(len(all_events), 24)
        self.assertTrue(all(ev["connector"]["connected_to_timeline"] for ev in all_events))
        self.assertEqual(sum(len(ev["icons"]) for ev in all_events), 34)

        all_text = " ".join(ev["text"] for ev in all_events)
        for phrase in ("£1.24 billion", "£1 billion", "1.7%", "£2.26bn", "2.5% of its GDP", "3% in the next Parliament"):
            self.assertIn(phrase, all_text)

        chunks_data = json.loads(chunks_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(chunks_data["chunks_count"], 1)
        self.assertIn("Timeline Hierarchy:", chunks_data["chunks"][0]["content"])


if __name__ == "__main__":
    unittest.main()
