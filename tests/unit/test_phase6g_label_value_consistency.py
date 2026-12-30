import json
import unittest

import answer


class _FakeResp:
    def __init__(self, payload):
        self.text = json.dumps(payload)


def _make_statement_chunk(chunk_id="chk_stmt_1", page=40):
    return {
        "chunk_id": chunk_id,
        "document_id": "doc_synth_g",
        "original_filename": "Synthetic_Accounts.pdf",
        "document_type": "pdf",
        "page_numbers": [page],
        "section_title": "Consolidated Statement of Financial Position as at 31 March 2025",
        "content_type": "table",
        "chunk_type": "table_row_group",
        "content": (
            "Table Title: Consolidated Statement of Financial Position as at 31 March 2025\n"
            "Units: In £m\n"
            "Columns: In £m | 31 March 2025.Group | 31 March 2024.Group (Restated)\n"
            "Rows:\n"
            "  1. In £m: Total assets ; 31 March 2025.Group: 28,500 ; 31 March 2024.Group (Restated): 29,800\n"
            "  2. In £m: Lease liabilities ; 31 March 2025.Group: (12) ; 31 March 2024.Group (Restated): (14)\n"
            "  3. In £m: Trade and other payables ; 31 March 2025.Group: (4,200) ; 31 March 2024.Group (Restated): (3,900)\n"
            "  4. In £m: Provisions ; 31 March 2025.Group: (1,100) ; 31 March 2024.Group (Restated): (1,200)\n"
            "  5. In £m: Derivative financial liabilities ; 31 March 2025.Group: (120,000) ; 31 March 2024.Group (Restated): (121,500)\n"
            "  6. In £m: Financial guarantees ; 31 March 2025.Group: (25) ; 31 March 2024.Group (Restated): (30)\n"
        ),
        "quality_status": {
            "extraction_status": "COMPLETE",
            "classification_uncertain": False,
            "questionable_ocr_cells_count": 0,
            "flagged_financial_values_count": 0,
            "not_verifiable_rows_count": 0,
            "uncertain_notes": [],
        },
        "source_references": {"page_numbers": [page]},
        "extraction_provenance": {},
        "retrieval_source": "hybrid",
        "rrf_score": 0.9,
        "is_context_expansion": False,
        "context_role": "original_match",
        "expanded_from_chunk_ids": [],
    }


def _make_summary_visual_chunk(chunk_id="chk_vis_1", page=12):
    return {
        "chunk_id": chunk_id,
        "document_id": "doc_synth_g",
        "original_filename": "Synthetic_Accounts.pdf",
        "document_type": "pdf",
        "page_numbers": [page],
        "section_title": "Figure 1: Group Total Assets (£bn)",
        "content_type": "visual",
        "chunk_type": "visual_reconstruction",
        "content": (
            "Visual Title: Figure 1: Group Total Assets (£bn)\n"
            "Visual Type: bubble_diagram\n"
            "Visual Elements:\n"
            "  - [el_01:bubble_node] Group Total Assets 2024-25 £28.5bn (2023-24 £29.8bn) | current=28.5 £bn (2024-25) | comparative=29.8 £bn (2023-24)\n"
        ),
        "quality_status": {
            "extraction_status": "COMPLETE",
            "classification_uncertain": False,
            "questionable_ocr_cells_count": 0,
            "flagged_financial_values_count": 0,
            "not_verifiable_rows_count": 0,
            "uncertain_notes": [],
        },
        "source_references": {"page_numbers": [page]},
        "extraction_provenance": {},
        "retrieval_source": "hybrid",
        "rrf_score": 0.88,
        "is_context_expansion": False,
        "context_role": "original_match",
        "expanded_from_chunk_ids": [],
    }


class TestPhase6GLabelValueConsistency(unittest.TestCase):
    def setUp(self):
        self.stmt_chunk = _make_statement_chunk()
        _, self.stmt_binds = answer._extract_chunk_observations(self.stmt_chunk)
        self.ev_map = {"E1": {"chunk": self.stmt_chunk}}

    def test_01_correct_label_value_associations_across_multiple_rows(self):
        for stmt in (
            "Total assets were £28,500m as at 31 March 2025.",
            "Provisions were (£1,100m) as at 31 March 2025.",
            "Trade and other payables were (£4,200m) as at 31 March 2025.",
            "Derivative financial liabilities were (£120,000m) as at 31 March 2025.",
        ):
            ok, msg = answer._validate_claim_against_evidence(
                {"statement": stmt, "evidence_ids": ["E1"]},
                self.ev_map,
                {"E1": self.stmt_binds},
            )
            self.assertTrue(ok, f"Unexpected failure for {stmt!r}: {msg}")

    def test_02_incorrect_label_value_rejection_and_best_overlap_ranking(self):
        ok, msg = answer._validate_claim_against_evidence(
            {
                "statement": "The Consolidated Statement of Financial Position lists Derivative financial liabilities of £28,500m as at 31 March 2025.",
                "evidence_ids": ["E1"],
            },
            self.ev_map,
            {"E1": self.stmt_binds},
        )
        self.assertFalse(ok)
        self.assertIn("Derivative financial liabilities", msg)
        self.assertNotIn("Lease liabilities", msg)

    def test_03_two_reporting_periods_with_similar_values(self):
        ch = _make_statement_chunk()
        ch["content"] = (
            "Table Title: Consolidated Statement of Financial Position as at 31 March 2025\n"
            "Units: In £m\n"
            "Columns: In £m | 31 March 2025.Group | 31 March 2024.Group\n"
            "Rows:\n"
            "  1. In £m: Total assets ; 31 March 2025.Group: 10,000 ; 31 March 2024.Group: 10,100\n"
            "  2. In £m: Other receivables ; 31 March 2025.Group: 5,000 ; 31 March 2024.Group: 5,050\n"
        )
        _, binds = answer._extract_chunk_observations(ch)
        ok_good, msg_good = answer._validate_claim_against_evidence(
            {"statement": "Total assets were £10,000m as at 31 March 2025 and £10,100m as at 31 March 2024.", "evidence_ids": ["E1"]},
            {"E1": {"chunk": ch}},
            {"E1": binds},
        )
        self.assertTrue(ok_good, msg_good)
        ok_bad, msg_bad = answer._validate_claim_against_evidence(
            {"statement": "Other receivables were £10,000m as at 31 March 2025.", "evidence_ids": ["E1"]},
            {"E1": {"chunk": ch}},
            {"E1": binds},
        )
        self.assertFalse(ok_bad)
        self.assertIn("Label-value mismatch", msg_bad)

    def test_04_different_units_and_scales(self):
        ch = {
            **_make_statement_chunk(chunk_id="chk_usd"),
            "content": (
                "Table Title: Revenue Breakdown\n"
                "Units: $000\n"
                "Columns: $000 | 2025 | 2024\n"
                "Rows:\n"
                "  1. $000: Operating revenue ; 2025: 250,000 ; 2024: 200,000\n"
                "  2. $000: Deferred revenue ; 2025: 50,000 ; 2024: 45,000\n"
            ),
        }
        _, binds = answer._extract_chunk_observations(ch)
        ok_good, msg_good = answer._validate_claim_against_evidence(
            {"statement": "Operating revenue was $250m in 2025.", "evidence_ids": ["E1"]},
            {"E1": {"chunk": ch}},
            {"E1": binds},
        )
        self.assertTrue(ok_good, msg_good)
        ok_bad, msg_bad = answer._validate_claim_against_evidence(
            {"statement": "Deferred revenue was $250m in 2025.", "evidence_ids": ["E1"]},
            {"E1": {"chunk": ch}},
            {"E1": binds},
        )
        self.assertFalse(ok_bad)
        self.assertIn("Label-value mismatch", msg_bad)

    def test_05_table_labels_and_reporting_period_columns(self):
        ok, msg = answer._validate_claim_against_evidence(
            {"statement": "Total assets were £29,800m as at 31 March 2024.", "evidence_ids": ["E1"]},
            self.ev_map,
            {"E1": self.stmt_binds},
        )
        self.assertTrue(ok, msg)

    def test_06_statement_title_word_financial_does_not_falsely_match_derivative_liabilities(self):
        # Exact pattern that caused Q5 false rejection in task-9405
        stmt = "The Consolidated Statement of Financial Position reports £28,500m as at 31 March 2025."
        ok, msg = answer._validate_claim_against_evidence(
            {"statement": stmt, "evidence_ids": ["E1"]},
            self.ev_map,
            {"E1": self.stmt_binds},
        )
        self.assertTrue(ok, f"False positive label-value mismatch: {msg}")

    def test_07_ambiguous_table_structure_returns_partially_supported(self):
        ambig = _make_statement_chunk(chunk_id="chk_ambig_g", page=42)
        ambig["content"] = (
            "Table Title: Ambiguous Schedule\n"
            "Units: In £m\n"
            "Columns: Metric |  | 2024\n"
            "Rows:\n"
            "  1. Metric: Total assets ; : 28,500 ; 2024: 28,500 29,800\n"
        )
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Ambiguous Schedule",
            "answer_claims": [{"statement": "Total assets appear as £28,500m.", "evidence_ids": ["E1"]}],
            "summary_table": [],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "What are Total assets from the Ambiguous Schedule?",
            retrieved_chunks_override=[ambig],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "PARTIALLY_SUPPORTED")
        self.assertTrue(res["generation_metadata"]["consistency_audit"]["cited_alignment_warnings"])

    def test_08_uncited_ambiguous_sibling_and_clean_opinion_stay_supported(self):
        ambig = _make_statement_chunk(chunk_id="chk_ambig_uncited", page=45)
        ambig["content"] = (
            "Table Title: Detail Schedule\n"
            "Units: In £m\n"
            "Columns: Metric |  | 2024\n"
            "Rows:\n"
            "  1. Metric: Total assets ; : 100 ; 2024: 100 200\n"
        )
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Group Assets",
            "answer_claims": [{"statement": "Total assets were £28,500m as at 31 March 2025.", "evidence_ids": ["E1"]}],
            "summary_table": [],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "What were Total assets as at 31 March 2025?",
            retrieved_chunks_override=[self.stmt_chunk, ambig],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        audit = res["generation_metadata"]["consistency_audit"]
        self.assertTrue(audit["alignment_warnings"])
        self.assertEqual(audit["cited_alignment_warnings"], [])

    def test_09_two_page_comparison_retains_both_citations_and_zero_rejections(self):
        vis = _make_summary_visual_chunk()
        stmt = _make_statement_chunk()
        stmt["content"] = stmt["content"].replace("28,500", "28,473").replace("29,800", "29,769")
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Comparison of Group Total Assets",
            "answer_claims": [
                {"statement": "Figure 1 reports Group Total Assets as £28.5bn for 2024-25 and £29.8bn for 2023-24.", "evidence_ids": ["E1"]},
                {"statement": "The Consolidated Statement of Financial Position reports £28,473m (£28.473bn) as at 31 March 2025.", "evidence_ids": ["E2"]},
            ],
            "summary_table": [],
            "requested_calculations": [
                {
                    "operation": "difference",
                    "description": "Rounding difference 2024-25",
                    "unit": "£bn",
                    "operands": [
                        {"label": "Figure 1 2024-25", "number_str": "28.5", "evidence_id": "E1"},
                        {"label": "Statement 2024-25 in bn", "number_str": "28.473", "evidence_id": "E2"},
                    ],
                }
            ],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "Compare Figure 1 Group Total Assets against the Statement of Financial Position.",
            retrieved_chunks_override=[vis, stmt],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(res["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 0)
        self.assertEqual(res["generation_metadata"]["validation_diagnostics"]["rejected_calculations_count"], 0)
        pages = {tuple(c["page_numbers"]) for c in res["citations"]}
        self.assertEqual(pages, {(12,), (40,)})
        self.assertEqual(res["generation_metadata"]["verified_calculations"][0]["formatted_result"], "£0.027bn")

    def test_10_wording_variations_do_not_weaken_validation(self):
        # 2/3 overlap ("Derivative liabilities") and 1/1 overlap ("Provisions") must STILL be rejected
        for bad_stmt, expected_label in (
            ("Derivative liabilities were £28,500m as at 31 March 2025.", "Derivative financial liabilities"),
            ("Financial guarantees were £28,500m as at 31 March 2025.", "Financial guarantees"),
            ("Provisions were £28,500m as at 31 March 2025.", "Provisions"),
        ):
            ok, msg = answer._validate_claim_against_evidence(
                {"statement": bad_stmt, "evidence_ids": ["E1"]},
                self.ev_map,
                {"E1": self.stmt_binds},
            )
            self.assertFalse(ok, f"Expected rejection for {bad_stmt!r}")
            self.assertIn(expected_label, msg)


if __name__ == "__main__":
    unittest.main()
