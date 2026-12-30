"""Tests confirming one canonical structured formatter drives both extraction display and chunker."""

import unittest

import chunker
import structured_formatter


class TestStructuredFormatterCanonical(unittest.TestCase):
    def test_table_formatter_parity_with_chunker(self):
        args = dict(
            title="Quarterly Revenue",
            headers=["Region", "Q1 ($m)", "Q2 ($m)"],
            rows=[["North", "12.5", "14.0"], ["South", "(3.2)", "5.1"]],
            units="$m",
            footnotes=["Unaudited figures."],
            part_idx=1,
            total_parts=1,
        )
        direct = structured_formatter.format_table_text(**args)
        via_chunker = chunker._format_table_chunk_text(**args)
        self.assertEqual(direct, via_chunker)
        self.assertIn("Table Title: Quarterly Revenue", direct)
        self.assertIn("Units: $m", direct)
        self.assertIn("North", direct)
        self.assertIn("(3.2)", direct)

    def test_timeline_and_visual_parity_with_chunker(self):
        kwargs = dict(
            vis_title="Product Launch Timeline 2026",
            layout_kind="infographic",
            axes_obj=None,
            elements=[{"element_id": "el_1", "element_type": "text_box", "exact_text": "Beta Release"}],
            tables=[],
            relationships=[{"source_id": "el_1", "target_id": "el_2", "relationship_type": "arrow_to"}],
            uncertain_items=["Date label partially cropped"],
            timeline_structure={
                "document_level": {"reporting_period": "2026"},
                "timeline": [
                    {
                        "period": "Q1 2026",
                        "period_order": 1,
                        "events": [{"event_id": "ev_1", "position": "left", "vertical_order": 1, "connector": {"connected_to_timeline": True}, "icons": [], "text": "Beta Release ($1.2m)"}],
                    }
                ],
            },
            page_refs={"pdf_page_position": 3, "printed_page_number": 2},
        )
        direct = structured_formatter.format_visual_group_text(**kwargs)
        via_chunker = chunker._format_visual_group_text(**kwargs)
        self.assertEqual(direct, via_chunker)
        self.assertIn("Timeline Hierarchy:", direct)
        self.assertIn("Q1 2026", direct)
        self.assertIn("Beta Release ($1.2m)", direct)
        self.assertIn("Recorded Uncertainty:", direct)

    def test_canonical_page_text_mixed_content_and_standalone_matrix(self):
        canon_page = {
            "physical_page_number": 5,
            "source_selection": {"printed_page_number": 4},
            "quality_and_uncertainty": {"extraction_status": "COMPLETE"},
            "content": {
                "structured_blocks": [
                    {"block_type": "heading", "text": "Executive Summary"},
                    {"block_type": "paragraph", "text": "Operations remained on schedule."},
                ],
                "local_tables": [
                    {"table_title": "Budget", "headers": ["Item", "Amount (£m)"], "rows": [["Cloud", "4.5"]], "units": "£m"}
                ],
            },
            "gemini_reconstructions": [],
        }
        rt = {
            "timeline_years": ["2025", "2026", "2027"],
            "legend_items": [{"category": "Active", "bgr": [0, 200, 0], "bbox": [1, 2, 3, 4]}],
            "bars": [{"matrix_row": "Project A", "start_year": "2025", "end_year": "2026", "legend_category": "Active", "verification_status": "GEOMETRICALLY_VERIFIED"}],
        }
        out = structured_formatter.format_canonical_page_text(canon_page, recon_timeline=rt)
        self.assertIn("PDF Page Position: 5 | Printed Page Number: 4 | Extraction Status: COMPLETE", out)
        self.assertIn("MATRIX / TIMELINE GEOMETRY", out)
        self.assertIn("Project A: 2025–2026 [Active]", out)
        self.assertIn("Table Title: Budget", out)
        self.assertIn("## Executive Summary", out)
        self.assertIn("Operations remained on schedule.", out)


if __name__ == "__main__":
    unittest.main()
