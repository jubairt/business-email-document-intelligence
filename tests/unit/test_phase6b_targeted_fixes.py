"""Phase 6B targeted unit tests for Defects A (Q4), B (Q5), and C (Q7)."""

from decimal import Decimal
import unittest

import answer
import search


class TestPhase6BDefectAMultiOperandArithmetic(unittest.TestCase):
    def test_two_operand_subtraction(self):
        res = answer.calculate_with_decimal("difference", ["500", "180"], unit="£m")
        self.assertTrue(res["valid"])
        self.assertEqual(res["result"], "320")

    def test_three_operand_subtraction(self):
        res = answer.calculate_with_decimal("difference", ["28,873", "181,784", "10,559"], unit="£m")
        self.assertTrue(res["valid"])
        self.assertEqual(res["result"], "-163470")
        self.assertIn("-£163,470m", res["formatted_result"])

    def test_sum_with_parenthetical_negative_values(self):
        res = answer.calculate_with_decimal("sum", ["1,000", "(600)", "(150)"], unit="$m")
        self.assertTrue(res["valid"])
        self.assertEqual(res["result"], "250")

    def test_mixed_positive_and_negative_difference_invalid_single_operand(self):
        res_bad = answer.calculate_with_decimal("difference", ["100"], unit="£m")
        self.assertFalse(res_bad["valid"])
        res_mix = answer.calculate_with_decimal("sum", ["28,873", "(181,784)", "(10,559)"], unit="£m")
        self.assertTrue(res_mix["valid"])
        self.assertEqual(Decimal(res_mix["result"]), Decimal("-163470"))

    def test_parenthetical_negative_liability_claim_grounding(self):
        ch = {
            "chunk_id": "chk_syn_sofp",
            "document_id": "doc_syn",
            "content_type": "table",
            "section_title": "Statement of Financial Position",
            "page_numbers": [1],
            "relationships": {"units": "£m"},
            "content": "| Line Item | Total (£m) |\n| --- | --- |\n| Total assets | 1,000 |\n| Total current liabilities | (400) |\n| Total non-current liabilities | (150) |\n",
        }
        ev_map = {"E1": {"chunk": ch}}
        ok, _ = answer._validate_claim_against_evidence(
            {"statement": "Total current liabilities were £400m and non-current liabilities were £150m.", "evidence_ids": ["E1"]},
            ev_map,
            {},
        )
        self.assertTrue(ok)


class TestPhase6BDefectBPeriodAndUnitEquivalence(unittest.TestCase):
    def test_multi_year_reconciliation_binds_closest_preceding_period(self):
        ch = {
            "chunk_id": "chk_syn_fig",
            "document_id": "doc_syn",
            "content_type": "text",
            "section_title": "Summary Assets",
            "page_numbers": [1],
            "content": (
                "Totals Reconciliation: - 2024-25: Current (9.6 £bn) + Non-current (19.3 £bn) = 28.9 £bn "
                "- 2023-24: Current (7.5 £bn) + Non-current (22.7 £bn) = 30.2 £bn."
            ),
        }
        obs, _ = answer._extract_chunk_observations(ch)
        obs_302 = [o for o in obs if o["decimal_value"] == Decimal("30.2")]
        obs_289 = [o for o in obs if o["decimal_value"] == Decimal("28.9")]
        self.assertTrue(obs_289 and all(o["period"] == "2024-25" for o in obs_289))
        self.assertTrue(obs_302 and all(o["period"] == "2023-24" for o in obs_302))

    def test_unit_converted_bare_decimal_claim_is_accepted(self):
        ch = {
            "chunk_id": "chk_syn_exact",
            "document_id": "doc_syn",
            "content_type": "table",
            "section_title": "Statement of Financial Position",
            "page_numbers": [2],
            "relationships": {"units": "£m"},
            "content": "| Item | 2024-25 (£m) |\n| --- | --- |\n| Total assets | 28,873 |\n",
        }
        self.assertTrue(answer._verify_number_or_scaled_in_text("28.873", [ch]))
        self.assertFalse(answer._verify_number_or_scaled_in_text("99.123", [ch]))

    def test_rounding_difference_not_flagged_as_material_conflict(self):
        o_fig = {
            "subject": "group total assets",
            "subject_tokens": {"group", "total", "assets"},
            "local_subject_tokens": {"group", "total", "assets"},
            "qualifiers": set(),
            "entity_tokens": {"group"},
            "decimal_value": Decimal("28.9"),
            "base_value": Decimal("28900000000"),
            "unit_group": "gbp",
            "scale_factor": Decimal("1000000000"),
            "decimals": 1,
            "period": "2024-25",
            "source_kind": "visual",
            "document_id": "d1",
            "chunk_id": "c1",
            "raw_value": "£28.9bn",
        }
        o_tbl = {
            "subject": "group total assets",
            "subject_tokens": {"group", "total", "assets"},
            "local_subject_tokens": {"group", "total", "assets"},
            "qualifiers": set(),
            "entity_tokens": {"group"},
            "decimal_value": Decimal("28873"),
            "base_value": Decimal("28873000000"),
            "unit_group": "gbp",
            "scale_factor": Decimal("1000000"),
            "decimals": 0,
            "period": "2024-25",
            "source_kind": "table",
            "document_id": "d1",
            "chunk_id": "c2",
            "raw_value": "28,873",
            "row_tokens": {"total", "assets"},
        }
        decision, _ = answer._values_conflict_or_equivalent(o_fig, o_tbl)
        self.assertEqual(decision, "ROUNDING_EQUIVALENT")

        # Genuine conflict (different figure for same metric, unit, period) MUST still flag MATERIAL_CONFLICT
        o_bad = dict(o_tbl, decimal_value=Decimal("25000"), base_value=Decimal("25000000000"), raw_value="25,000")
        decision_bad, _ = answer._values_conflict_or_equivalent(o_fig, o_bad)
        self.assertEqual(decision_bad, "MATERIAL_CONFLICT")


class TestPhase6BDefectCScopeSensitiveOpinionRetrieval(unittest.TestCase):
    def test_prefers_primary_group_opinion_over_secondary_trust_opinion(self):
        q = "What is the auditor's opinion on the financial statements?"
        primary = {
            "section_title": "Opinion on financial statements",
            "content": "I have audited the consolidated statement of financial position and group financial statements. In my opinion, they give a true and fair view.",
        }
        secondary = {
            "section_title": "Trust Statement Opinion on financial statements",
            "content": "I have audited the Trust Statement for the year ended 31 March 2025. In my opinion, the separate accounts give a true and fair view.",
        }
        p_adj, p_rsn = search._score_statement_scope_adjustment(q, primary)
        s_adj, s_rsn = search._score_statement_scope_adjustment(q, secondary)
        self.assertGreater(p_adj, 0)
        self.assertEqual(p_rsn, "primary_group_opinion_scope_preferred")
        self.assertLess(s_adj, 0)
        self.assertEqual(s_rsn, "secondary_opinion_scope_demoted")

    def test_explicit_trust_statement_query_does_not_demote_trust_opinion(self):
        q = "What is the auditor's opinion on the Trust Statement?"
        secondary = {
            "section_title": "Trust Statement Opinion on financial statements",
            "content": "I have audited the Trust Statement. True and fair view.",
        }
        adj, rsn = search._score_statement_scope_adjustment(q, secondary)
        self.assertEqual(adj, 0.0)
        self.assertIsNone(rsn)


if __name__ == "__main__":
    unittest.main()
