"""Phase 6D synthetic regression tests for Q7 retrieval consistency and scope intent."""

import unittest
from unittest.mock import patch

import answer
import search


def _mk_chunk(cid, doc_id, pg, sec, content, pid=None, part_idx=1, ctype="text"):
    return {
        "chunk_id": cid,
        "parent_id": pid or f"{doc_id}_p{pg}_txt_001",
        "document_id": doc_id,
        "original_filename": f"{doc_id}.pdf",
        "document_type": "pdf",
        "content_type": ctype,
        "chunk_type": "paragraph",
        "section_title": sec,
        "section_path": [sec],
        "page_numbers": [pg],
        "content": content,
        "relationships": {"part_index": part_idx},
        "quality_status": {"extraction_status": "COMPLETE"},
        "source_references": {},
    }


class TestPhase6DQ7Consistency(unittest.TestCase):
    def test_01_has_statement_scope_intent_detects_audit_opinion_and_not_ordinary(self):
        self.assertTrue(search._has_statement_scope_intent("What is the auditor's opinion on the financial statements?"))
        self.assertTrue(search._has_statement_scope_intent("Summarize the audit opinion and key audit matters."))
        self.assertFalse(search._has_statement_scope_intent("What is the office contact email address?"))

    def test_02_original_query_primary_opinion_survives_competing_expanded_results(self):
        q = "What is the auditor's opinion on the financial statements?"
        c_prim = _mk_chunk(
            "c_prim_op", "syn_annual", 12, "Opinion on financial statements",
            "I have audited the consolidated financial statements of Acme Corp and of its regional group. True and fair view.",
        )
        c_sec = _mk_chunk(
            "c_sec_op", "syn_annual", 88, "Opinion on financial statements",
            "I have audited the Trust Statement for Acme Corp. True and fair view.",
        )
        noise = [
            _mk_chunk(f"c_noise_{i}", "syn_annual", 20 + i, "Audit response to identified risk", f"Audit procedure detail {i}.")
            for i in range(10)
        ]
        all_chunks = [c_prim, c_sec] + noise
        # Simulate original query ranking c_prim at #8 (outside top-6), while expanded queries flood top-6 with noise
        orig_sem = [{"chunk_id": c["chunk_id"], "score": 0.9 - 0.02 * i, "vector_id": i, "window_id": f"w{i}", "window_number": 1, "total_windows": 1} for i, c in enumerate(noise[:7] + [c_prim, c_sec])]
        orig_fts = []
        with patch("search.expand_query", return_value={
            "original_query": q,
            "expanded_queries": ["audit response details"],
            "all_queries": [q, "audit response details"],
            "expansion_succeeded": True,
            "fallback_used": False,
        }), patch("search.search_faiss", return_value=orig_sem):
            res = search.search_hybrid(
                q,
                top_k=4,
                use_query_expansion=True,
                chunks_override=all_chunks,
                keyword_override=orig_fts,
                enable_table_row_search=False,
                enable_metadata_retrieval=True,
            )
        returned_ids = [r["chunk_id"] for r in res]
        self.assertIn("c_prim_op", returned_ids)
        self.assertEqual(returned_ids[0], "c_prim_op")
        self.assertNotIn("c_sec_op", returned_ids)

    def test_03_secondary_opinion_cannot_displace_stronger_primary(self):
        q = "What is the auditor's opinion on the financial statements?"
        prim = _mk_chunk("c1", "d1", 5, "Opinion on financial statements", "Audited consolidated statement of financial position and group financial statements. True and fair view.")
        sec = _mk_chunk("c2", "d1", 40, "Opinion on financial statements", "Audited Trust Statement separate accounts. True and fair view.")
        p_adj, p_rsn = search._score_statement_scope_adjustment(q, prim)
        s_adj, s_rsn = search._score_statement_scope_adjustment(q, sec)
        self.assertGreater(p_adj, s_adj)
        self.assertEqual(p_rsn, "primary_group_opinion_scope_preferred")
        self.assertEqual(s_rsn, "secondary_opinion_scope_demoted")

    def test_04_same_section_sibling_chunks_retained_together(self):
        op1 = _mk_chunk("c_op1", "d1", 12, "Opinion on financial statements", "I have audited the Group financial statements.", pid="d1_p12_op", part_idx=1)
        op2 = _mk_chunk("c_op2", "d1", 12, "Opinion on financial statements", "In my opinion they give a true and fair view.", pid="d1_p12_op", part_idx=2)
        other = _mk_chunk("c_oth", "d1", 13, "Basis for opinions", "ISAs (UK) audit basis.", pid="d1_p13_basis", part_idx=1)
        ec = search.expand_retrieved_context([op1], context_chunks_override=[op2, other], max_context_chunks=1)
        self.assertEqual([c["chunk_id"] for c in ec["context_chunks"]], ["c_op2"])

    def test_05_deduplication_preserves_essential_evidence(self):
        op1 = _mk_chunk("c_op1", "d1", 12, "Opinion on financial statements", "Group opinion part 1.", pid="d1_p12_op", part_idx=1)
        op2 = _mk_chunk("c_op2", "d1", 12, "Opinion on financial statements", "Group opinion part 2.", pid="d1_p12_op", part_idx=2)
        ec = search.expand_retrieved_context([op1, op2], context_chunks_override=[op1, op2], max_context_chunks=2)
        all_ids = [c["chunk_id"] for c in ec["all_evidence_chunks"]]
        self.assertEqual(all_ids, ["c_op1", "c_op2"])

    def test_06_context_budget_keeps_priority_opinion_sibling(self):
        op1 = _mk_chunk("c_op1", "d1", 12, "Opinion on financial statements", "Main opinion opening.", pid="p_op", part_idx=1)
        op2 = _mk_chunk("c_op2", "d1", 12, "Opinion on financial statements", "True and fair view conclusion.", pid="p_op", part_idx=2)
        filler = _mk_chunk("c_fill", "d1", 30, "Appendix", "X" * 10000, pid="p_fill", part_idx=1)
        ec = search.expand_retrieved_context([op1, filler], context_chunks_override=[op2], max_context_chunks=2)
        bundle = answer.prepare_evidence_bundle(ec["all_evidence_chunks"], max_context_chars=12000)
        inc_ids = [c["chunk_id"] for c in bundle["included_chunks"]]
        self.assertIn("c_op1", inc_ids)
        self.assertIn("c_op2", inc_ids)

    def test_07_503_fallback_retains_deterministic_evidence(self):
        q = "What is the auditor's opinion on the financial statements?"
        c_prim = _mk_chunk("c_prim", "d1", 12, "Opinion on financial statements", "Consolidated financial statements of the entity. True and fair view.")
        with patch("search._default_expand_text_fn", side_effect=RuntimeError("503 UNAVAILABLE")), patch(
            "search.search_faiss",
            return_value=[{"chunk_id": "c_prim", "score": 0.9, "vector_id": 1, "window_id": "w1", "window_number": 1, "total_windows": 1}],
        ):
            res = search.search_hybrid(
                q,
                top_k=3,
                use_query_expansion=True,
                chunks_override=[c_prim],
                keyword_override=[],
                enable_table_row_search=False,
            )
        self.assertEqual([r["chunk_id"] for r in res], ["c_prim"])

    def test_08_unrelated_audit_response_cannot_displace_primary_opinion(self):
        q = "What is the auditor's opinion on the financial statements?"
        prim = _mk_chunk("c_prim", "d1", 8, "Opinion on financial statements", "Audited consolidated financial statements and group accounts. True and fair view.")
        resp = _mk_chunk("c_resp", "d1", 90, "Audit response to identified risk", "Tested sample of controls and journal entries.")
        self.assertGreater(search._score_statement_scope_adjustment(q, prim)[0], search._score_statement_scope_adjustment(q, resp)[0])

    def test_09_different_synthetic_company_with_multiple_opinions(self):
        q = "What is the auditor's opinion on the financial statements?"
        corp_main = _mk_chunk("acme_main", "acme", 4, "Independent Auditor Opinion on Financial Statements", "We have audited the consolidated statement of financial position and group financial statements of Acme Logistics Ltd. True and fair view.")
        corp_pension = _mk_chunk("acme_pen", "acme", 72, "Opinion on financial statements", "We have audited the separate accounts of the Acme Pension Fund Statement. True and fair view.")
        self.assertGreater(search._score_statement_scope_adjustment(q, corp_main)[0], search._score_statement_scope_adjustment(q, corp_pension)[0])

    def test_10_ordinary_non_audit_query_unaffected(self):
        q = "What is the supplier delivery timeline in the contract?"
        ch = _mk_chunk("c_ord", "d2", 2, "Delivery Terms", "Standard delivery lead time is 14 business days.")
        self.assertFalse(search._has_statement_scope_intent(q))
        self.assertEqual(search._score_statement_scope_adjustment(q, ch), (0.0, None))


if __name__ == "__main__":
    unittest.main()
