"""Targeted synthetic unit tests for final Q5 (total metric vs sub-note) and Q7 (sibling opinion expansion)."""

import unittest

import search


class TestFinalQ5PrimaryStatementTotalRanking(unittest.TestCase):
    def test_prefers_primary_statement_total_assets_over_investment_subnote(self):
        q = "Compare Group total assets in Figure 2 with the exact financial-statement amounts for both years."
        primary_sofp_total = {
            "content_type": "table",
            "section_title": "Consolidated Statement of Financial Position as at 31 March 2025",
            "content": "Table Title: Consolidated Statement of Financial Position\n| Line | 2024-25 | 2023-24 |\n| Total assets | 28,873 | 30,169 |",
        }
        primary_sofp_other_part = {
            "content_type": "table",
            "section_title": "Consolidated Statement of Financial Position as at 31 March 2025",
            "content": "Table Title: Consolidated Statement of Financial Position\n| Line | 2024-25 | 2023-24 |\n| Inventory | 24 | 28 |",
        }
        investments_subnote = {
            "content_type": "table",
            "section_title": "Note 11 - Investments",
            "content": "Table Title: Investments\n| Entity | Listed shares | Unlisted investments |\n| Group | 9,618 | 14,112 |",
        }
        a1, r1 = search._score_statement_scope_adjustment(q, primary_sofp_total)
        a2, r2 = search._score_statement_scope_adjustment(q, primary_sofp_other_part)
        a3, r3 = search._score_statement_scope_adjustment(q, investments_subnote)
        self.assertGreater(a1, a2)
        self.assertEqual(r1, "primary_statement_total_match")
        self.assertEqual(r2, "primary_statement_scope_match")
        self.assertLess(a3, 0)
        self.assertEqual(r3, "subitem_table_without_requested_total")

    def test_non_statement_query_does_not_adjust(self):
        q = "What are the listed share holdings in Note 11?"
        subnote = {
            "content_type": "table",
            "section_title": "Note 11 - Investments",
            "content": "Listed shares 9,618",
        }
        adj, rsn = search._score_statement_scope_adjustment(q, subnote)
        self.assertEqual(adj, 0.0)
        self.assertIsNone(rsn)


class TestFinalQ7SiblingSectionExpansion(unittest.TestCase):
    def test_same_parent_same_section_same_page_sibling_gets_high_priority_and_excludes_unrelated(self):
        orig = {
            "chunk_id": "c_op_1",
            "parent_id": "doc_p10_txt_002",
            "document_id": "doc_syn",
            "content_type": "text",
            "section_title": "Opinion on financial statements",
            "page_numbers": [10],
            "content": "I have audited the consolidated financial statements of the Group.",
            "relationships": {"part_index": 1},
        }
        sibling_conclusion = {
            "chunk_id": "c_op_2",
            "parent_id": "doc_p10_txt_002",
            "document_id": "doc_syn",
            "content_type": "text",
            "section_title": "Opinion on financial statements",
            "page_numbers": [10],
            "content": "In my opinion, the financial statements give a true and fair view.",
            "relationships": {"part_index": 2},
        }
        unrelated_section = {
            "chunk_id": "c_other",
            "parent_id": "doc_p10_txt_003",
            "document_id": "doc_syn",
            "content_type": "text",
            "section_title": "Opinion on regularity",
            "page_numbers": [10],
            "content": "Parliamentary supply regularity paragraph.",
            "relationships": {"part_index": 1},
        }
        selected = search._select_text_context(orig, [orig, sibling_conclusion, unrelated_section])
        sel_ids = [c["chunk_id"] for c, _role, _prio, _rsn in selected]
        self.assertIn("c_op_2", sel_ids)
        self.assertNotIn("c_other", sel_ids)
        op2_prio = next(prio for c, _role, prio, _rsn in selected if c["chunk_id"] == "c_op_2")
        self.assertEqual(op2_prio, 2)

    def test_expand_retrieved_context_prioritizes_opinion_sibling_over_low_priority_noise(self):
        orig = {
            "chunk_id": "c_op_1",
            "parent_id": "p_op",
            "document_id": "d1",
            "content_type": "text",
            "section_title": "Opinion on financial statements",
            "page_numbers": [10],
            "content": "Audited Group financial statements.",
            "relationships": {"part_index": 1},
        }
        sib = {
            "chunk_id": "c_op_2",
            "parent_id": "p_op",
            "document_id": "d1",
            "content_type": "text",
            "section_title": "Opinion on financial statements",
            "page_numbers": [10],
            "content": "True and fair view.",
            "relationships": {"part_index": 2},
        }
        noise = {
            "chunk_id": "c_noise",
            "parent_id": "p_other",
            "document_id": "d1",
            "content_type": "text",
            "section_title": "Different section",
            "page_numbers": [11],
            "content": "Unrelated.",
            "relationships": {"part_index": 1},
        }
        out = search.expand_retrieved_context([orig], context_chunks_override=[sib, noise], max_context_chunks=1)
        added_ids = [c["chunk_id"] for c in out["context_chunks"]]
        self.assertEqual(added_ids, ["c_op_2"])


if __name__ == "__main__":
    unittest.main()
