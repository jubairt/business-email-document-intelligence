import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

import document_processor
import gemini_vision
import matrix_geometry


class TestPhaseC622TargetedCorrections(unittest.TestCase):
    def test_repair_merged_and_displaced_date_headers(self):
        # 1. Displaced duration prefix inside date header
        hdrs = [
            "In £m",
            "Within 1 year",
            "1 to 2 years",
            "2 to 5 years",
            "years",
            "At Over 5 31 March 2025",
            "At 31 March 2024",
        ]
        repaired = document_processor._repair_merged_date_headers(hdrs)
        self.assertEqual(
            repaired,
            [
                "In £m",
                "Within 1 year",
                "1 to 2 years",
                "2 to 5 years",
                "Over 5 years",
                "At 31 March 2025",
                "At 31 March 2024",
            ],
        )

        # 2. Generic synthetic displaced prefix
        gen = ["months", "At 6 to 12 30 June 2025", "At 30 June 2024"]
        self.assertEqual(
            document_processor._repair_merged_date_headers(gen),
            ["6 to 12 months", "At 30 June 2025", "At 30 June 2024"],
        )

        # 3. Existing merged repeated date headers
        merged = ["In £m", "At 31 March 2025 At 31 March 2024", ""]
        self.assertEqual(
            document_processor._repair_merged_date_headers(merged),
            ["In £m", "At 31 March 2025", "At 31 March 2024"],
        )

        # 4. Clean headers remain unchanged
        clean = ["In £m", "Over 5 years", "At 31 March 2025"]
        self.assertEqual(document_processor._repair_merged_date_headers(clean), clean)

    def test_matrix_orientation_auto_correction_on_synthetic_rotated_matrix(self):
        # Build a clean synthetic upright matrix (width > height) with 4 year columns, 2 coloured bars, 1 blank row
        img = np.full((320, 620, 3), 255, dtype=np.uint8)
        # Outer & inner gridlines
        x_cols = [220, 310, 400, 490, 580]
        y_rows = [80, 140, 200, 260]
        for y in y_rows:
            cv2.line(img, (40, y), (580, y), (40, 40, 40), 2)
        for x in x_cols:
            cv2.line(img, (x, 80), (x, 260), (40, 40, 40), 2)

        # Legend swatches above grid
        cv2.rectangle(img, (60, 25), (85, 45), (180, 105, 255), -1)   # Pinkish
        cv2.rectangle(img, (240, 25), (265, 45), (210, 130, 40), -1)  # Blue

        # Row 1 bar (col 0..2 -> 2025..2026) in Pinkish
        cv2.rectangle(img, (224, 92), (396, 128), (180, 105, 255), -1)
        # Row 2 blank (no bar)
        # Row 3 bar (col 0..3 -> 2025..2027) in Blue
        cv2.rectangle(img, (224, 212), (486, 248), (210, 130, 40), -1)

        # Rotate 90 degrees CCW so it is sideways portrait (like an unrotated landscape PDF page)
        sideways = cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)

        parsed_result = {
            "tables": [
                {
                    "headers": ["Category", "2025", "2026", "2027", "2028"],
                    "rows": [
                        ["Row A"],
                        ["Blank Row"],
                        ["Row C"],
                    ],
                }
            ],
            "visual_elements": [
                {"element_id": "el_leg_01", "element_type": "legend_item", "exact_text": "Cat Alpha"},
                {"element_id": "el_leg_02", "element_type": "legend_item", "exact_text": "Cat Beta"},
                {"element_id": "el_cs_hallucinated", "element_type": "chart_series", "exact_text": "Blank Row | Cat Alpha"},
            ],
            "relationships": [
                {"source_id": "el_leg_01", "target_id": "el_cs_hallucinated", "relationship_type": "legend_to_series"},
            ],
        }

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sideways_matrix.png"
            cv2.imwrite(str(p), sideways)

            # refine_matrix_reconstruction should auto-detect orientation and replace el_cs_hallucinated
            refined, geom = matrix_geometry.refine_matrix_reconstruction(p, parsed_result, 1)
            self.assertIsNotNone(geom)
            self.assertEqual(geom.get("status"), "OK")
            self.assertEqual(len(geom.get("bars") or []), 2)

            cs_els = [e for e in refined["visual_elements"] if e.get("element_type") == "chart_series"]
            self.assertEqual(len(cs_els), 2)
            self.assertTrue(all(e["element_id"].startswith("el_geom_bar_") for e in cs_els))
            self.assertFalse(any(e["element_id"] == "el_cs_hallucinated" for e in cs_els))

            # ensure_upright_matrix_image should rotate sideways image in-place
            rotated, deg = matrix_geometry.ensure_upright_matrix_image(p, save_in_place=True)
            self.assertTrue(rotated)
            self.assertEqual(deg, 90)
            upright_img = cv2.imread(str(p))
            self.assertGreater(upright_img.shape[1], upright_img.shape[0])

    def test_visual_prompt_includes_icon_and_all_period_relationship_rules(self):
        prompt = gemini_vision.build_visual_extraction_prompt(17)
        self.assertIn("icon_or_decoration", prompt)
        self.assertIn("EVERY period marker", prompt)
        self.assertIn("arrow_to", prompt)
        self.assertIn("without inventing unprinted category meanings", prompt)

        infog_prompt = gemini_vision.build_infographic_extraction_prompt(17)
        self.assertIn("belongs_to_panel", infog_prompt)
        self.assertIn("icon_or_decoration", infog_prompt)
        self.assertIn("NEVER invent unprinted category meanings", infog_prompt)

    def test_chunker_preserves_icon_currency_and_panel_relationships(self):
        import chunker
        canon_page = {
            "schema_version": "canonical_page_v1",
            "document_id": "doc_test_icon",
            "page_id": "doc_test_icon_p001",
            "physical_page_number": 1,
            "source_selection": {"source_stage": "test", "coordinate_system": "rendered_page_pixels"},
            "content": {"ocr_extracted_markdown": "", "native_pdf_text": "", "structured_blocks": [], "local_tables": []},
            "gemini_reconstructions": [{
                "sidecar_id": "r01",
                "region_id": "R01",
                "expected_kind": "infographic",
                "visual_elements": [
                    {"element_id": "el_01", "element_type": "flowchart_node", "exact_text": "Q1", "description_or_label": "Quarter marker"},
                    {"element_id": "el_02", "element_type": "flowchart_node", "exact_text": "Budget update", "description_or_label": "Event box"},
                    {"element_id": "el_03", "element_type": "icon_or_decoration", "exact_text": None, "description_or_label": "Red cogwheel badge containing three pound sterling (£) symbols", "spatial_relationship": "Inside el_02"},
                ],
                "tables": [],
                "relationships": [
                    {"source_id": "el_01", "target_id": "el_02", "relationship_type": "arrow_to"},
                    {"source_id": "el_03", "target_id": "el_02", "relationship_type": "belongs_to_panel"},
                ],
                "uncertain_items": [],
            }],
            "quality_and_uncertainty": {"extraction_status": "PARTIAL"},
            "extraction_provenance": {"extraction_method": "Gemini_Vision"},
        }
        chunks = chunker.chunk_single_page(canon_page)[0]
        self.assertEqual(len(chunks), 1)
        txt = chunks[0]["content"]
        self.assertIn(":icon_or_decoration]", txt)
        self.assertIn("pound sterling (£) symbols", txt)
        self.assertIn("--[belongs_to_panel]-->", txt)
        self.assertIn("--[arrow_to]-->", txt)


if __name__ == "__main__":
    unittest.main()
