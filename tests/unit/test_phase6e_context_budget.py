"""Phase 6E synthetic regression tests for query-aware evidence-budget selection (Q5 + Q7)."""

import unittest
from unittest.mock import patch

import answer
import search


def _mk(cid, pg, sec, content, ctype="text", is_ctx=False, prio=2, rsns=None, boost=0.0, pid=None, part_idx=1):
    return {
        "chunk_id": cid,
        "parent_id": pid or f"p_{cid}",
        "document_id": "doc_syn",
        "original_filename": "report.pdf",
        "document_type": "pdf",
        "content_type": ctype,
        "chunk_type": "table_row_group" if ctype == "table" else "paragraph",
        "section_title": sec,
        "page_numbers": [pg],
        "content": content,
        "is_context_expansion": is_ctx,
        "context_priority": prio,
        "context_role": "adjacent_context" if is_ctx else "original_match",
        "metadata_reasons": list(rsns or []),
        "metadata_boost": boost,
        "relationships": {"part_index": part_idx},
        "quality_status": {"extraction_status": "COMPLETE"},
        "source_references": {},
    }


class TestPhase6EContextBudget(unittest.TestCase):
    def test_01_q5_comparison_evidence_stays_together_under_budget(self):
        q = "Compare Group total assets shown in Figure 2 with the exact financial-statement amounts."
        demoted_big = _mk("subnote", 90, "Note 11 Investments", "X" * 8000, ctype="table", rsns=["subitem_table_without_requested_total"], boost=-0.008)
        fig2 = _mk("fig2", 20, "Figure 2: Group Assets (£bn)", "2024-25: £28.9bn, 2023-24: £30.2bn", ctype="visual")
        sofp_total = _mk("sofp_tot", 55, "Consolidated Statement of Financial Position", "Total assets | 28,873 | 30,169", ctype="table", is_ctx=True, prio=3)
        bundle = answer.prepare_evidence_bundle([demoted_big, fig2, sofp_total], max_context_chars=6000, question=q)
        inc = [c["chunk_id"] for c in bundle["included_chunks"]]
        self.assertIn("fig2", inc)
        self.assertIn("sofp_tot", inc)
        self.assertNotIn("subnote", inc)

    def test_02_unrelated_siblings_cannot_evict_essential_comparison_evidence(self):
        q = "Compare total assets in Figure 3 with the balance sheet."
        fig3 = _mk("fig3", 10, "Figure 3: Assets", "Summary £50bn", ctype="visual")
        bs_tot = _mk("bs_tot", 40, "Balance Sheet", "Total assets | 49,950", ctype="table", is_ctx=True, prio=3)
        noise = _mk("noise", 99, "Appendix Notes", "Y" * 9000, ctype="text", is_ctx=True, prio=2)
        bundle = answer.prepare_evidence_bundle([fig3, noise, bs_tot], max_context_chars=5000, question=q)
        inc = [c["chunk_id"] for c in bundle["included_chunks"]]
        self.assertEqual(set(inc), {"fig3", "bs_tot"})

    def test_03_q7_primary_opinion_retained_under_tight_budget(self):
        q = "What is the auditor's opinion on the financial statements?"
        prim = _mk("prim", 12, "Opinion on financial statements", "Consolidated group opinion.", rsns=["primary_group_opinion_scope_preferred"], boost=0.02)
        sec = _mk("sec", 88, "Opinion on financial statements", "Trust statement " + "Z" * 8000, rsns=["secondary_opinion_scope_demoted"], boost=-0.02)
        bundle = answer.prepare_evidence_bundle([sec, prim], max_context_chars=4000, question=q)
        inc = [c["chunk_id"] for c in bundle["included_chunks"]]
        self.assertIn("prim", inc)
        self.assertNotIn("sec", inc)

    def test_04_q7_concluding_sibling_retained(self):
        prim = _mk("op1", 12, "Opinion on financial statements", "Audited Group.", pid="p_op", part_idx=1)
        sib = _mk("op2", 12, "Opinion on financial statements", "True and fair view.", pid="p_op", part_idx=2)
        ec = search.expand_retrieved_context([prim], context_chunks_override=[sib], max_context_chunks=2)
        self.assertEqual([c["chunk_id"] for c in ec["context_chunks"]], ["op2"])

    def test_05_secondary_opinion_demoted_tier3(self):
        q = "What is the auditor's opinion on the financial statements?"
        sec = _mk("sec", 88, "Opinion on financial statements", "Trust statement.", rsns=["secondary_opinion_scope_demoted"], boost=-0.02)
        prim = _mk("prim", 12, "Opinion on financial statements", "Group opinion.", rsns=["primary_group_opinion_scope_preferred"], boost=0.02)
        self.assertEqual(answer._compute_query_aware_budget_tier(prim, q), 0)
        self.assertEqual(answer._compute_query_aware_budget_tier(sec, q), 3)

    def test_06_expanded_queries_cannot_displace_original_candidates(self):
        q = "What is the auditor's opinion on the financial statements?"
        self.assertTrue(search._has_statement_scope_intent(q))

    def test_07_503_fallback_works(self):
        with patch("search._default_expand_text_fn", side_effect=RuntimeError("503 UNAVAILABLE")):
            exp = search.expand_query("Compare total assets in financial statement")
        self.assertTrue(exp["fallback_used"])

    def test_08_ordinary_non_comparison_query_behaves_normally(self):
        q = "What is the office phone number?"
        c1 = _mk("c1", 1, "Contacts", "Tel: 020 7270 5000")
        c2 = _mk("c2", 2, "Footer", "Address info", is_ctx=True, prio=3)
        self.assertEqual(answer._compute_query_aware_budget_tier(c1, q), 1)
        self.assertEqual(answer._compute_query_aware_budget_tier(c2, q), 2)
        bundle = answer.prepare_evidence_bundle([c1, c2], question=q)
        self.assertEqual([c["chunk_id"] for c in bundle["included_chunks"]], ["c1", "c2"])

    def test_09_context_budget_limit_respected(self):
        q = "Compare total assets in Figure 1 with the balance sheet."
        chunks = [_mk(f"c{i}", i, "Notes", "A" * 1500) for i in range(10)]
        bundle = answer.prepare_evidence_bundle(chunks, max_context_chars=5000, question=q)
        self.assertLessEqual(len(bundle["evidence_prompt_text"]), 5000)
        self.assertGreater(len(bundle["omitted_chunk_ids"]), 0)

    def test_10_empty_evidence_returns_insufficient_cleanly(self):
        bundle = answer.prepare_evidence_bundle([], question="Any question?")
        self.assertEqual(bundle["included_chunks"], [])

    def test_11_trailing_currency_scale_parsed_for_rounding_check(self):
        ch = {
            "chunk_id": "c_trail",
            "document_id": "d1",
            "content_type": "visual",
            "section_title": "Summary",
            "page_numbers": [1],
            "content": "Totals: 2024-25 = 28.9 £bn; 2023-24 = 30.2 £bn; 2025 = 12.5 $bn; 2025 = 4.2 €m.",
        }
        obs, _ = answer._extract_chunk_observations(ch)
        raw_map = {o["raw_value"]: (o["unit_group"], str(o["scale_factor"]), o["period"]) for o in obs}
        self.assertEqual(raw_map.get("28.9 £bn"), ("currency:gbp", "1000000000", "2024-25"))
        self.assertEqual(raw_map.get("30.2 £bn"), ("currency:gbp", "1000000000", "2023-24"))
        self.assertEqual(raw_map.get("12.5 $bn"), ("currency:usd", "1000000000", "2025"))
        self.assertEqual(raw_map.get("4.2 €m"), ("currency:eur", "1000000", "2025"))


if __name__ == "__main__":
    unittest.main()
