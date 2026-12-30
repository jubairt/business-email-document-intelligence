import json
import unittest

import answer


class _FakeResp:
    def __init__(self, payload):
        self.text = json.dumps(payload)


def _make_outturn_table_chunk(chunk_id="chk_out_1", page=20, unit="£000's"):
    return {
        "chunk_id": chunk_id,
        "document_id": "doc_synth_h",
        "original_filename": "Synthetic_Outturn.pdf",
        "document_type": "pdf",
        "page_numbers": [page],
        "section_title": "Summary Outturn Table",
        "content_type": "table",
        "chunk_type": "table_row_group",
        "content": (
            "Table Title: Summary Outturn Table\n"
            f"Units: {unit}\n"
            "Columns: Type | Outturn - Voted | Outturn - Non-Voted | Outturn - Total | Estimate - Voted | Estimate - Non-Voted | Estimate - Total | Saving / (Excess) - Total\n"
            "Rows:\n"
            "  1. Type: Total Budget Expenditure ; Outturn - Voted: 65,000,052 ; Outturn - Non-Voted: 7,410 ; Outturn - Total: 65,007,462 ; Estimate - Voted: 104,461,192 ; Estimate - Non-Voted: 6,648 ; Estimate - Total: 104,467,840 ; Saving / (Excess) - Total: 39,460,378\n"
            "  2. Type: Non-Budget Expenditure ; Outturn - Voted: – ; Outturn - Non-Voted: – ; Outturn - Total: – ; Estimate - Voted: – ; Estimate - Non-Voted: – ; Estimate - Total: – ; Saving / (Excess) - Total: –\n"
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


class TestPhase6HCalculationConsistency(unittest.TestCase):
    def test_01_valid_structured_calculation_is_verified(self):
        ch = _make_outturn_table_chunk()
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Non-Voted Excess",
            "answer_claims": [
                {
                    "statement": "Non-Voted outturn was 7,410 and Non-Voted estimate was 6,648 (£000's), an excess of £762 thousand.",
                    "evidence_ids": ["E1"],
                }
            ],
            "requested_calculations": [
                {
                    "description": "Non-Voted outturn minus estimate",
                    "operation": "difference",
                    "unit": "£000's",
                    "operands": [
                        {"label": "Outturn - Non-Voted", "number_str": "7,410", "evidence_id": "E1"},
                        {"label": "Estimate - Non-Voted", "number_str": "6,648", "evidence_id": "E1"},
                    ],
                }
            ],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "What is the Non-Voted outturn versus estimate?",
            retrieved_chunks_override=[ch],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(res["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 0)
        self.assertEqual(res["generation_metadata"]["verified_calculations"][0]["result"], "762")

    def test_02_incorrect_derived_result_is_rejected(self):
        ch = _make_outturn_table_chunk()
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Non-Voted Excess",
            "answer_claims": [
                {
                    "statement": "Non-Voted outturn was 7,410 and Non-Voted estimate was 6,648 (£000's), an excess of £763 thousand.",
                    "evidence_ids": ["E1"],
                }
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "What is the Non-Voted outturn versus estimate?",
            retrieved_chunks_override=[ch],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "NOT_SUPPORTED")
        self.assertEqual(res["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 1)

    def test_03_prose_derived_claim_normalizes_only_when_operands_and_unit_are_unambiguous(self):
        ch = _make_outturn_table_chunk()
        # (a) Explicit operands + table unit (£000's) -> normalized & Decimal-verified
        payload_ok = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Non-Voted Excess",
            "answer_claims": [
                {
                    "statement": "Non-Voted outturn was 7,410 and Non-Voted estimate was 6,648 (£000's), an excess of £762 thousand.",
                    "evidence_ids": ["E1"],
                }
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res_ok = answer.answer_question(
            "What is the Non-Voted outturn versus estimate?",
            retrieved_chunks_override=[ch],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload_ok),
        )
        self.assertEqual(res_ok["confidence_status"], "SUPPORTED")
        self.assertEqual(res_ok["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 0)
        vcalcs = res_ok["generation_metadata"]["verified_calculations"]
        self.assertEqual(len(vcalcs), 1)
        self.assertTrue(vcalcs[0].get("normalized_from_claim"))
        self.assertEqual(vcalcs[0]["result"], "762")
        self.assertEqual(vcalcs[0]["unit"], "£000's")

        # (b) Missing operands in prose -> must NOT invent operands; strictly rejected
        payload_no_ops = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Non-Voted Excess",
            "answer_claims": [
                {
                    "statement": "Non-Voted outturn exceeded estimate by £762 thousand.",
                    "evidence_ids": ["E1"],
                }
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res_no_ops = answer.answer_question(
            "What is the Non-Voted excess?",
            retrieved_chunks_override=[ch],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload_no_ops),
        )
        self.assertEqual(res_no_ops["confidence_status"], "NOT_SUPPORTED")
        self.assertEqual(res_no_ops["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 1)

        # (c) Mismatched currency ($ vs £000's) -> strictly rejected
        payload_bad_ccy = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Non-Voted Excess",
            "answer_claims": [
                {
                    "statement": "Non-Voted outturn was 7,410 and Non-Voted estimate was 6,648, an excess of $762 thousand.",
                    "evidence_ids": ["E1"],
                }
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res_bad_ccy = answer.answer_question(
            "What is the Non-Voted excess?",
            retrieved_chunks_override=[ch],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload_bad_ccy),
        )
        self.assertEqual(res_bad_ccy["confidence_status"], "NOT_SUPPORTED")
        self.assertEqual(res_bad_ccy["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 1)

    def test_04_different_currency_and_scale_normalization(self):
        ch_usd = {
            **_make_outturn_table_chunk(chunk_id="chk_usd_h", page=30, unit="$000"),
            "content": (
                "Table Title: Spend Summary\n"
                "Units: $000\n"
                "Columns: Line | Actual | Budget\n"
                "Rows:\n"
                "  1. Line: Cloud spend ; Actual: 18,500 ; Budget: 15,000\n"
            ),
        }
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Cloud Variance",
            "answer_claims": [
                {
                    "statement": "Actual cloud spend was 18,500 vs budget of 15,000 ($000), a variance of $3.5m.",
                    "evidence_ids": ["E1"],
                }
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "What was the cloud spend variance?",
            retrieved_chunks_override=[ch_usd],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(res["generation_metadata"]["verified_calculations"][0]["result"], "3500")
        self.assertEqual(res["generation_metadata"]["verified_calculations"][0]["unit"], "$000")

    def test_05_source_supported_table_values_only(self):
        ch = _make_outturn_table_chunk()
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Total Budget Expenditure",
            "answer_claims": [
                {
                    "statement": "Total Budget Expenditure had outturn of 65,007,462, estimate of 104,467,840, and saving of 39,460,378 (£000's). Non-Budget Expenditure shows printed dashes (–).",
                    "evidence_ids": ["E1"],
                }
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "Report Total Budget and Non-Budget Expenditure.",
            retrieved_chunks_override=[ch],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(res["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 0)
        self.assertEqual(res["generation_metadata"]["verified_calculations"], [])

    def test_06_q3_q5_q7_validation_rules_unchanged(self):
        # Statement-title word 'financial' does not falsely match 'Derivative financial liabilities'
        stmt_ch = {
            **_make_outturn_table_chunk(chunk_id="chk_sofp_h", page=50, unit="In £m"),
            "section_title": "Consolidated Statement of Financial Position as at 31 March 2025",
            "content": (
                "Table Title: Consolidated Statement of Financial Position as at 31 March 2025\n"
                "Units: In £m\n"
                "Columns: In £m | 31 March 2025.Group\n"
                "Rows:\n"
                "  1. In £m: Total assets ; 31 March 2025.Group: 28,800\n"
                "  2. In £m: Derivative financial liabilities ; 31 March 2025.Group: (170,000)\n"
            ),
        }
        _, binds = answer._extract_chunk_observations(stmt_ch)
        ok_good, _ = answer._validate_claim_against_evidence(
            {"statement": "The Consolidated Statement of Financial Position reports £28,800m as at 31 March 2025.", "evidence_ids": ["E1"]},
            {"E1": {"chunk": stmt_ch}},
            {"E1": binds},
        )
        self.assertTrue(ok_good)
        ok_bad, msg_bad = answer._validate_claim_against_evidence(
            {"statement": "Derivative financial liabilities were £28,800m as at 31 March 2025.", "evidence_ids": ["E1"]},
            {"E1": {"chunk": stmt_ch}},
            {"E1": binds},
        )
        self.assertFalse(ok_bad)
        self.assertIn("Derivative financial liabilities", msg_bad)


if __name__ == "__main__":
    unittest.main()
