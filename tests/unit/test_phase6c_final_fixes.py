"""Phase 6C targeted synthetic regression tests for Q5, Q7, Q8, and 503 fallback."""

from decimal import Decimal
import unittest
from unittest.mock import patch

import answer
import search


class TestPhase6CFinalFixes(unittest.TestCase):
    def test_q5_rank1_table_context_survives_ahead_of_rank6_unrelated_table(self):
        orig_rank1 = {
            "chunk_id": "sofp_p1",
            "parent_id": "tbl_sofp",
            "document_id": "d1",
            "content_type": "table",
            "section_title": "Consolidated Statement of Financial Position",
            "page_numbers": [10],
            "content": "Table Title: SoFP\nRow Group: 1 of 3\nNon-current assets | 19,252",
            "relationships": {"part_index": 1},
        }
        orig_rank6 = {
            "chunk_id": "payables_p1",
            "parent_id": "tbl_pay",
            "document_id": "d1",
            "content_type": "table",
            "section_title": "Trade and other payables",
            "page_numbers": [25],
            "content": "Table Title: Payables\nRow Group: 1 of 3\nAccruals | 500",
            "relationships": {"part_index": 1},
        }
        sofp_total = {
            "chunk_id": "sofp_total",
            "parent_id": "tbl_sofp",
            "document_id": "d1",
            "content_type": "table",
            "section_title": "Consolidated Statement of Financial Position",
            "page_numbers": [10],
            "content": "Table Title: SoFP\nRow Group: 3 of 3\nTotal assets | 28,873 | 30,169",
            "relationships": {"part_index": 3},
        }
        pay_sib = {
            "chunk_id": "payables_p2",
            "parent_id": "tbl_pay",
            "document_id": "d1",
            "content_type": "table",
            "section_title": "Trade and other payables",
            "page_numbers": [25],
            "content": "Table Title: Payables\nRow Group: 2 of 3\nOther | 200",
            "relationships": {"part_index": 2},
        }
        out = search.expand_retrieved_context(
            [orig_rank1, orig_rank6],
            context_chunks_override=[pay_sib, sofp_total],
            max_context_chunks=1,
        )
        added = [c["chunk_id"] for c in out["context_chunks"]]
        self.assertEqual(added, ["sofp_total"])

    def test_q5_unit_and_year_rounding_verification(self):
        d2425 = answer.calculate_with_decimal("difference", ["28.9", "28.873"], unit="£bn")
        d2324 = answer.calculate_with_decimal("difference", ["30.2", "30.169"], unit="£bn")
        self.assertTrue(d2425["valid"] and Decimal(d2425["result"]) == Decimal("0.027"))
        self.assertTrue(d2324["valid"] and Decimal(d2324["result"]) == Decimal("0.031"))

    def test_q7_primary_vs_secondary_opinion_margin_and_sibling_preservation(self):
        q = "What is the auditor's opinion on the financial statements?"
        primary = {
            "section_title": "Opinion on financial statements",
            "content": "I have audited the consolidated financial statements of the entity and of its regional group. True and fair view.",
        }
        secondary = {
            "section_title": "Opinion on financial statements",
            "content": "I have audited the Trust Statement for the year ended 31 March 2025. True and fair view.",
        }
        p_adj, p_rsn = search._score_statement_scope_adjustment(q, primary)
        s_adj, s_rsn = search._score_statement_scope_adjustment(q, secondary)
        self.assertEqual(p_rsn, "primary_group_opinion_scope_preferred")
        self.assertEqual(s_rsn, "secondary_opinion_scope_demoted")
        self.assertEqual(p_adj - s_adj, 0.04)

    def test_q8_bbox_and_photograph_metadata_excluded_from_observations(self):
        ch = {
            "chunk_id": "chk_img_meta",
            "document_id": "doc_syn",
            "content_type": "visual",
            "section_title": "Cover",
            "page_numbers": [5],
            "content": (
                "- [p005_img_01:photograph] Legislative chamber interior | sha256=deadbeef1234 "
                "| bbox_pt=[24.96, 222.96, 587.64, 793.68] | pdf_page=5 | width=600 | height=800\n"
                "Plain metadata line with bbox_pt=[10.5, 20.5, 300.25, 793.68] and sha256=abcdef123456."
            ),
        }
        obs, _ = answer._extract_chunk_observations(ch)
        vals = [str(o["decimal_value"]) for o in obs]
        self.assertNotIn("793.68", vals)
        self.assertNotIn("587.64", vals)
        self.assertNotIn("600", vals)
        self.assertNotIn("800", vals)

    def test_genuine_numerical_conflict_still_detected(self):
        o1 = {
            "subject": "annual revenue",
            "subject_tokens": {"annual", "revenue"},
            "local_subject_tokens": {"annual", "revenue"},
            "qualifiers": set(),
            "entity_tokens": set(),
            "decimal_value": Decimal("120"),
            "base_value": Decimal("120000000"),
            "unit_group": "usd",
            "scale_factor": Decimal("1000000"),
            "decimals": 0,
            "period": "2025",
            "source_kind": "narrative",
            "document_id": "d1",
            "chunk_id": "c1",
            "raw_value": "$120m",
        }
        o2 = dict(o1, decimal_value=Decimal("145"), base_value=Decimal("145000000"), chunk_id="c2", raw_value="$145m")
        decision, _ = answer._values_conflict_or_equivalent(o1, o2)
        self.assertEqual(decision, "MATERIAL_CONFLICT")

    def test_query_expansion_503_falls_back_gracefully(self):
        with patch("search._default_expand_text_fn", side_effect=RuntimeError("503 UNAVAILABLE")):
            exp = search.expand_query("Compare total assets in financial statement")
        self.assertTrue(exp["fallback_used"])
        self.assertEqual(exp["expanded_queries"], [])
        self.assertEqual(exp["original_query"], "Compare total assets in financial statement")


if __name__ == "__main__":
    unittest.main()
