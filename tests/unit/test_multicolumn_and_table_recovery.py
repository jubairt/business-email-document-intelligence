import json
import sys
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import chunker
import database
import document_processor


class TestMulticolumnAndTableRecovery(unittest.TestCase):
    def test_synthetic_top_table_no_subsequent_heading_and_cross_col_continuation(self):
        """Verify top-of-page table does not inherit a later heading, and cross-column continuation & OCR acronym are recovered."""
        vr = {
            "sidecar_id": "synth_mc",
            "region_id": "P999_FULL",
            "expected_kind": "infographic",
            "page_coordinate_system": "200dpi_px",
            "visual_elements": [
                {"element_id": "el_01", "element_type": "heading", "exact_text": "Section Alpha", "bounding_box": [400, 100, 430, 420]},
                {"element_id": "el_02", "element_type": "paragraph", "exact_text": "Intro paragraph for alpha ending with (ORG1,", "bounding_box": [440, 100, 560, 450]},
                {"element_id": "el_03", "element_type": "paragraph", "exact_text": "ORG2), continuing the sentence cleanly.", "bounding_box": [400, 510, 500, 860]},
                {"element_id": "el_04", "element_type": "footnote", "exact_text": "Report Title 98", "bounding_box": [960, 550, 980, 900]},
            ],
            "relationships": [],
        }
        page_rec = {
            "document_id": "doc_mc",
            "physical_page_number": 99,
            "page_references": {"pdf_page_position": 99, "printed_page_number": "98", "printed_page_number_int": 98},
            "source_selection": {"source_stage": "test", "coordinate_system": "rendered_page_pixels"},
            "quality_and_uncertainty": {"extraction_status": "COMPLETE"},
            "content": {
                "ocr_extracted_markdown": "| ColA | ColB |\n|---|---|\n| r1 | v1 |\n\n## Section Alpha\n\nORG2), continuing...",
                "structured_blocks": [
                    {"block_index": 1, "block_type": "table_markdown", "text": "| ColA | ColB |\n|---|---|\n| r1 | v1 |"},
                    {"block_index": 2, "block_type": "heading", "text": "## Section Alpha"},
                    {"block_index": 3, "block_type": "paragraph", "text": "Intro paragraph..."},
                ],
                "local_tables": [
                    {"table_index": 0, "headers": ["ColA", "ColB"], "rows": [["r1", "v1"]], "continued_table_from_page": 98}
                ],
                "local_visual_items": [{"text": "0RG2), continuing"}],
            },
            "gemini_reconstructions": [vr],
            "extraction_provenance": {"extraction_method": "synthetic"},
        }
        document_processor.reconcile_multicolumn_and_table_visual_reconstruction(
            vr, page_record=page_rec, page_references=page_rec["page_references"], page_width=1700, page_height=2200
        )
        rel_types = {(r["source_id"], r["relationship_type"], r["target_id"]) for r in vr["relationships"]}
        self.assertIn(("el_02", "continues_to", "el_03"), rel_types)
        self.assertIn(("el_01", "has_description", "el_02"), rel_types)
        self.assertIn(("el_04", "footer_of", "el_01"), rel_types)

        chunks, _, _ = chunker.chunk_single_page(page_rec)
        tbl_chunks = [c for c in chunks if c["content_type"] == "table"]
        self.assertEqual(len(tbl_chunks), 1)
        self.assertIsNone(tbl_chunks[0]["section_title"])
        self.assertNotIn("Table Title: Section Alpha", tbl_chunks[0]["content"])

        txt_chunks = [c for c in chunks if c["content_type"] == "text"]
        self.assertEqual(len(txt_chunks), 1)
        self.assertIn("(ORG1, ORG2), continuing the sentence cleanly.", txt_chunks[0]["content"])

    def test_page_22_canonical_table_and_multicolumn_completeness(self):
        """Validate PDF page 22 (printed page 21) canonical record and chunks."""
        canon_path = PROJECT_DIR / "data" / "canonical_dataset" / "pages" / "page_022.json"
        chunks_path = PROJECT_DIR / "data" / "chunks" / "pages" / "page_022_chunks.json"
        self.assertTrue(canon_path.is_file(), f"Missing {canon_path}")
        self.assertTrue(chunks_path.is_file(), f"Missing {chunks_path}")

        canon = json.loads(canon_path.read_text(encoding="utf-8"))
        self.assertEqual(canon["physical_page_number"], 22)
        self.assertEqual(canon["page_references"]["pdf_page_position"], 22)
        self.assertEqual(canon["page_references"]["printed_page_number_int"], 21)

        corrs = canon["quality_and_uncertainty"].get("ocr_corrections") or []
        self.assertTrue(any(c["verified_visual_token"] == "AIIB" for c in corrs))

        vr0 = canon["gemini_reconstructions"][0]
        self.assertEqual(vr0["page_coordinate_system"], "normalized_1000")
        rel_triples = {(r["source_id"], r["relationship_type"], r["target_id"]) for r in vr0["relationships"]}
        self.assertIn(("el_10", "continues_to", "el_11"), rel_triples)

        ch_data = json.loads(chunks_path.read_text(encoding="utf-8"))
        self.assertEqual(ch_data["chunks_count"], 4)
        for c in ch_data["chunks"]:
            ok, reason = database.validate_chunk_record(c)
            self.assertTrue(ok, reason)

        tbl_c = next(c for c in ch_data["chunks"] if c["content_type"] == "table")
        self.assertIsNone(tbl_c["section_title"])
        self.assertNotIn("HM Treasury's work internationally", tbl_c["content"])
        self.assertIn("Climate change", tbl_c["content"])
        self.assertIn("Fiscal risk register", tbl_c["content"])

        intl_c = next(c for c in ch_data["chunks"] if "internationally" in (c.get("section_title") or ""))
        self.assertIn("(IMF, EBRD, AIIB)", intl_c["content"])


if __name__ == "__main__":
    unittest.main()
