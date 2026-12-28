import json
import sys
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import chunker
import document_processor


class TestKPIInfographicRecovery(unittest.TestCase):
    def test_synthetic_three_kpi_three_period_layout_with_discrepancy(self):
        """Verify generic KPI hierarchy, relationships, chunking, and discrepancy detection on a 3-KPI layout."""
        vr = {
            "sidecar_id": "synth_kpi_1",
            "region_id": "full_page",
            "expected_kind": "kpi_infographic",
            "page_coordinate_system": "200dpi_px",
            "visual_elements": [
                {"element_id": "e1", "element_type": "heading", "exact_text": "Annual Metrics Overview", "bounding_box": [40, 100, 70, 600]},
                {"element_id": "e2", "element_type": "paragraph", "exact_text": "Summary of key operational metrics.", "bounding_box": [80, 100, 110, 800]},
                # KPI 1 (3 periods, consistent)
                {"element_id": "k1_t", "element_type": "kpi_card", "exact_text": "KPI: Operating Margin", "bounding_box": [150, 100, 210, 320]},
                {"element_id": "k1_d", "element_type": "paragraph", "exact_text": "Ratio of operating profit to revenue.", "bounding_box": [150, 340, 210, 860]},
                {"element_id": "k1_m", "element_type": "kpi_card", "exact_text": "Operating margin (%)", "bounding_box": [230, 100, 280, 320]},
                {"element_id": "k1_p1", "element_type": "data_value", "exact_text": "2024-25", "bounding_box": [220, 340, 235, 410]},
                {"element_id": "k1_v1", "element_type": "data_value", "exact_text": "12.5%", "bounding_box": [240, 340, 290, 410]},
                {"element_id": "k1_p2", "element_type": "data_value", "exact_text": "2023-24", "bounding_box": [220, 430, 235, 500]},
                {"element_id": "k1_v2", "element_type": "data_value", "exact_text": "11.0%", "bounding_box": [240, 430, 290, 500]},
                {"element_id": "k1_p3", "element_type": "data_value", "exact_text": "2022-23", "bounding_box": [220, 520, 235, 590]},
                {"element_id": "k1_v3", "element_type": "data_value", "exact_text": "9.8%", "bounding_box": [240, 520, 290, 590]},
                {"element_id": "k1_e", "element_type": "paragraph", "exact_text": "In 2024-25, margin reached 12.5% compared with 11.0% in 2023-24.", "bounding_box": [220, 610, 300, 880]},
                # KPI 2 (2 periods, directional decline consistent)
                {"element_id": "k2_t", "element_type": "kpi_card", "exact_text": "KPI: Unit Cost Change", "bounding_box": [340, 100, 400, 320]},
                {"element_id": "k2_d", "element_type": "paragraph", "exact_text": "Year-on-year change in unit cost.", "bounding_box": [340, 340, 400, 860]},
                {"element_id": "k2_m", "element_type": "kpi_card", "exact_text": "Unit cost change (%)", "bounding_box": [420, 100, 470, 320]},
                {"element_id": "k2_p1", "element_type": "data_value", "exact_text": "2024-25", "bounding_box": [410, 340, 425, 410]},
                {"element_id": "k2_v1", "element_type": "data_value", "exact_text": "-1.2%", "bounding_box": [430, 340, 480, 410]},
                {"element_id": "k2_e", "element_type": "paragraph", "exact_text": "Unit cost fell by 1.2% in 2024-25 due to automation.", "bounding_box": [410, 610, 490, 880]},
                # KPI 3 (2 periods, mismatch in 2024-25: 4.5% vs 4.1%)
                {"element_id": "k3_t", "element_type": "kpi_card", "exact_text": "KPI: Productivity Index", "bounding_box": [530, 100, 590, 320]},
                {"element_id": "k3_d", "element_type": "paragraph", "exact_text": "Output per hour worked.", "bounding_box": [530, 340, 590, 860]},
                {"element_id": "k3_m", "element_type": "kpi_card", "exact_text": "Productivity growth (%)", "bounding_box": [610, 100, 660, 320]},
                {"element_id": "k3_p1", "element_type": "data_value", "exact_text": "2024-25", "bounding_box": [600, 340, 615, 410]},
                {"element_id": "k3_v1", "element_type": "data_value", "exact_text": "4.5%", "bounding_box": [620, 340, 670, 410]},
                {"element_id": "k3_e", "element_type": "paragraph", "exact_text": "In 2024-25, productivity grew by 4.1% across all regions.", "bounding_box": [600, 610, 680, 880]},
                {"element_id": "fn1", "element_type": "footnote", "exact_text": "Source: Internal Finance Ledger", "bounding_box": [900, 100, 920, 500]},
            ],
            "relationships": [
                {"source_id": "k1_p1", "target_id": "k1_v1", "relationship_type": "label_for_value"},
                {"source_id": "k1_p2", "target_id": "k1_v2", "relationship_type": "label_for_value"},
                {"source_id": "k1_p3", "target_id": "k1_v3", "relationship_type": "label_for_value"},
                {"source_id": "k2_p1", "target_id": "k2_v1", "relationship_type": "label_for_value"},
                {"source_id": "k3_p1", "target_id": "k3_v1", "relationship_type": "label_for_value"},
            ],
        }
        page_refs = {"pdf_page_position": 22, "printed_page_number": "21", "printed_page_number_int": 21}
        document_processor.reconcile_kpi_infographic_reconstruction(
            vr, page_number=22, page_references=page_refs, page_width=1700, page_height=2200
        )

        self.assertEqual(vr["page_coordinate_system"], "normalized_1000")
        ks = vr["kpi_structure"]
        self.assertEqual(len(ks["kpis"]), 3)
        self.assertEqual(len(ks["kpis"][0]["values"]), 3)
        self.assertEqual(len(ks["discrepancies"]), 1)
        d = ks["discrepancies"][0]
        self.assertEqual(d["kpi_id"], "kpi_03")
        self.assertEqual(d["chart_value"], "4.5%")
        self.assertEqual(d["prose_value"], "4.1%")

        page_rec = {
            "document_id": "doc_synth",
            "physical_page_number": 22,
            "page_references": page_refs,
            "source_selection": {"source_stage": "test", "coordinate_system": "rendered_page_pixels"},
            "quality_and_uncertainty": {"extraction_status": "COMPLETE"},
            "content": {
                "structured_blocks": [{"block_index": 1, "block_type": "heading", "text": "## Annual Metrics Overview"}],
                "local_tables": [],
            },
            "gemini_reconstructions": [vr],
            "extraction_provenance": {"extraction_method": "synthetic"},
        }
        chunks, _, excluded = chunker.chunk_single_page(page_rec)
        self.assertEqual(len(chunks), 4)  # 1 overview + 3 KPI groups
        self.assertEqual(chunks[0]["chunk_type"], "kpi_overview")
        self.assertEqual([c["chunk_type"] for c in chunks[1:]], ["kpi_group", "kpi_group", "kpi_group"])
        self.assertTrue(any(ex["reason"] == "replaced_by_structured_kpi_visual_reconstruction" for ex in excluded))
        self.assertIn("4.5%", chunks[3]["content"])
        self.assertIn("4.1%", chunks[3]["content"])
        self.assertTrue(chunks[3]["quality_status"]["has_unresolved_uncertainty"])
        self.assertFalse(chunks[2]["quality_status"]["has_unresolved_uncertainty"])

    def test_page_18_canonical_kpi_hierarchy_and_chunks(self):
        """Validate PDF page 18 (printed page 17) canonical record and chunks."""
        canon_path = PROJECT_DIR / "data" / "canonical_dataset" / "pages" / "page_018.json"
        chunks_path = PROJECT_DIR / "data" / "chunks" / "pages" / "page_018_chunks.json"
        self.assertTrue(canon_path.is_file(), f"Missing {canon_path}")
        self.assertTrue(chunks_path.is_file(), f"Missing {chunks_path}")

        canon = json.loads(canon_path.read_text(encoding="utf-8"))
        self.assertEqual(canon["physical_page_number"], 18)
        self.assertEqual(canon["page_references"]["pdf_page_position"], 18)
        self.assertEqual(canon["page_references"]["printed_page_number_int"], 17)

        vr0 = canon["gemini_reconstructions"][0]
        self.assertEqual(vr0["page_coordinate_system"], "normalized_1000")
        ks = vr0.get("kpi_structure")
        self.assertIsNotNone(ks)
        self.assertEqual(ks["main_heading"]["text"], "Our performance against KPIs")
        self.assertEqual(ks["strategic_objective"]["title"], "SO1: Growth")
        self.assertEqual(len(ks["intro_columns"]), 2)
        self.assertEqual(len(ks["kpis"]), 2)

        rhdi, gdp = ks["kpis"]
        self.assertIn("Real Household Disposable Income per Capita", rhdi["title"])
        self.assertEqual([(v["period"], v["value"]) for v in rhdi["values"]], [("2024-25", "2.9%"), ("2023-24", "1.6%")])
        self.assertEqual(rhdi["discrepancies"], [])

        self.assertIn("Gross Domestic Product per capita", gdp["title"])
        self.assertEqual([(v["period"], v["value"]) for v in gdp["values"]], [("2024-25", "0.4%"), ("2023-24", "-0.9%")])
        self.assertEqual(len(gdp["discrepancies"]), 1)
        self.assertEqual(gdp["discrepancies"][0]["period"], "2024-25")
        self.assertEqual(gdp["discrepancies"][0]["chart_value"], "0.4%")
        self.assertEqual(gdp["discrepancies"][0]["prose_value"], "0.2%")

        # Verify required relationship types exist
        rel_types = {r["relationship_type"] for r in vr0["relationships"]}
        for expected_rt in (
            "belongs_to_panel", "contains_section", "has_description", "has_intro_text",
            "continues_to", "contains_kpi", "has_definition", "has_metric_label",
            "label_for_value", "has_value", "has_explanation", "source_for",
        ):
            self.assertIn(expected_rt, rel_types)

        chunks_data = json.loads(chunks_path.read_text(encoding="utf-8"))
        self.assertEqual(chunks_data["chunks_count"], 3)
        c_ov, c_rhdi, c_gdp = chunks_data["chunks"]
        self.assertEqual(c_ov["chunk_type"], "kpi_overview")
        self.assertEqual(c_rhdi["chunk_type"], "kpi_group")
        self.assertEqual(c_gdp["chunk_type"], "kpi_group")
        self.assertNotIn("Gross Domestic Product", c_rhdi["content"])
        self.assertNotIn("RHDI", c_gdp["content"])
        self.assertIn("0.4%", c_gdp["content"])
        self.assertIn("0.2%", c_gdp["content"])
        self.assertIn("PDF page position 18, Printed page number 17", c_gdp["content"])


if __name__ == "__main__":
    unittest.main()
