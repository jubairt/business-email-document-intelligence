import json
import unittest
from decimal import Decimal

import answer
import document_processor


class _FakeGeminiResp:
    def __init__(self, payload):
        import json
        self.text = json.dumps(payload)


def _make_clean_table_chunk(chunk_id="chk_clean_1", page=10, section="Summary Results"):
    return {
        "chunk_id": chunk_id,
        "document_id": "doc_synth_1",
        "original_filename": "Synthetic_Report.pdf",
        "document_type": "pdf",
        "page_numbers": [page],
        "section_title": section,
        "content_type": "table",
        "chunk_type": "table_row_group",
        "content": (
            f"Table Title: {section}\n"
            "Units: USD millions\n"
            "Columns: Metric | 2025 | 2024\n"
            "Rows:\n"
            "  1. Metric: Total Operating Cost ; 2025: 500 ; 2024: 450\n"
            "  2. Metric: Special Levy ; 2025: – ; 2024: –\n"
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


def _make_ambiguous_table_chunk(chunk_id="chk_ambig_2", page=12, section="Detail Schedule"):
    return {
        "chunk_id": chunk_id,
        "document_id": "doc_synth_1",
        "original_filename": "Synthetic_Report.pdf",
        "document_type": "pdf",
        "page_numbers": [page],
        "section_title": section,
        "content_type": "table",
        "chunk_type": "table_row_group",
        "content": (
            f"Table Title: {section}\n"
            "Units: USD millions\n"
            "Columns: Line Item |  | Prior Year 2024\n"
            "Rows:\n"
            "  1. Line Item: Total Operating Cost ; : 100 ; Prior Year 2024: 500 450\n"
        ),
        "quality_status": {
            "extraction_status": "NEEDS_REVIEW",
            "classification_uncertain": False,
            "questionable_ocr_cells_count": 1,
            "flagged_financial_values_count": 0,
            "not_verifiable_rows_count": 0,
            "uncertain_notes": [],
        },
        "source_references": {"page_numbers": [page]},
        "extraction_provenance": {},
        "retrieval_source": "hybrid",
        "rrf_score": 0.4,
        "is_context_expansion": True,
        "context_role": "table_context",
        "expanded_from_chunk_ids": ["chk_clean_1"],
    }


class TestPhase6FStatusScoping(unittest.TestCase):
    def test_uncited_ambiguous_chunk_keeps_warning_without_downgrading_clean_cited_answer(self):
        clean = _make_clean_table_chunk()
        ambig = _make_ambiguous_table_chunk()

        def fake_gen(_prompt):
            return {
                "confidence_status": "SUPPORTED",
                "response_format": "direct_summary",
                "answer_heading": "Total Operating Cost",
                "answer_claims": [
                    {
                        "statement": "Total Operating Cost was 500 USD millions in 2025 and 450 USD millions in 2024.",
                        "evidence_ids": ["E1"],
                    }
                ],
                "summary_table": [],
                "requested_calculations": [],
                "superseded_instructions": [],
                "conflicts": [],
                "missing_or_unverified": [],
            }

        res = answer.answer_question(
            "What was Total Operating Cost in 2025 and 2024?",
            retrieved_chunks_override=[clean, ambig],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeGeminiResp(fake_gen(None)),
        )

        self.assertEqual(res["confidence_status"], "SUPPORTED")
        audit = res["generation_metadata"]["consistency_audit"]
        self.assertTrue(len(audit["alignment_warnings"]) >= 1)
        self.assertEqual(audit["cited_alignment_warnings"], [])
        # Uncited warning MUST remain visible in limitations & warning_breakdown
        self.assertTrue(any("Detail Schedule" in w for w in res["limitations"]))
        self.assertTrue(
            any("Detail Schedule" in w for w in res["generation_metadata"]["warning_breakdown"]["ocr_extraction_warnings"])
        )

    def test_cited_ambiguous_chunk_still_downgrades_to_partially_supported(self):
        ambig = _make_ambiguous_table_chunk(chunk_id="chk_ambig_only", page=12, section="Detail Schedule")

        def fake_gen(_prompt):
            return {
                "confidence_status": "SUPPORTED",
                "response_format": "direct_summary",
                "answer_heading": "Detail Schedule",
                "answer_claims": [
                    {
                        "statement": "Detail Schedule shows Total Operating Cost row with values 500 and 450.",
                        "evidence_ids": ["E1"],
                    }
                ],
                "summary_table": [],
                "requested_calculations": [],
                "superseded_instructions": [],
                "conflicts": [],
                "missing_or_unverified": [],
            }

        res = answer.answer_question(
            "Report Total Operating Cost from the Detail Schedule.",
            retrieved_chunks_override=[ambig],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeGeminiResp(fake_gen(None)),
        )

        self.assertEqual(res["confidence_status"], "PARTIALLY_SUPPORTED")
        audit = res["generation_metadata"]["consistency_audit"]
        self.assertTrue(len(audit["cited_alignment_warnings"]) >= 1)
        self.assertTrue(len(audit["alignment_warnings"]) >= 1)

    def test_detect_conflicts_backwards_compatible_and_preserves_uncited_warnings(self):
        clean = _make_clean_table_chunk()
        ambig = _make_ambiguous_table_chunk()
        ev_map = {
            "E1": {"chunk": clean, "citation_label": "[Synthetic_Report.pdf, page 10, Summary Results]"},
            "E2": {"chunk": ambig, "citation_label": "[Synthetic_Report.pdf, page 12, Detail Schedule]"},
        }
        all_warns = []
        cited_warns = []
        parsed = {"answer_claims": [{"statement": "Total Operating Cost was 500.", "evidence_ids": ["E1"]}]}
        answer._detect_relevant_evidence_conflicts(
            question="Total Operating Cost 2025",
            ev_map=ev_map,
            obs_by_eid={"E1": [], "E2": []},
            parsed_json=parsed,
            cited_eids=["E1"],
            alignment_warnings_out=all_warns,
            cited_alignment_warnings_out=cited_warns,
        )
        self.assertTrue(len(all_warns) >= 1)
        self.assertEqual(cited_warns, [])

        # Without cited_alignment_warnings_out (legacy caller)
        legacy_warns = []
        answer._detect_relevant_evidence_conflicts(
            question="Total Operating Cost 2025",
            ev_map=ev_map,
            obs_by_eid={"E1": [], "E2": []},
            parsed_json=parsed,
            cited_eids=["E1"],
            alignment_warnings_out=legacy_warns,
        )
        self.assertEqual(legacy_warns, all_warns)

    def test_cited_needs_review_ocr_warning_remains_visible(self):
        flagged = _make_clean_table_chunk(chunk_id="chk_flagged", page=20, section="Income Statement")
        flagged["quality_status"] = {
            "extraction_status": "NEEDS_REVIEW",
            "classification_uncertain": False,
            "questionable_ocr_cells_count": 0,
            "flagged_financial_values_count": 1,
            "not_verifiable_rows_count": 0,
            "uncertain_notes": ["1 arithmetic verification mismatch(es) on this table."],
        }

        def fake_gen(_prompt):
            return {
                "confidence_status": "SUPPORTED",
                "response_format": "direct_summary",
                "answer_heading": "Income Statement",
                "answer_claims": [
                    {
                        "statement": "Total Operating Cost was 500 USD millions in 2025.",
                        "evidence_ids": ["E1"],
                    }
                ],
                "summary_table": [],
                "requested_calculations": [],
                "superseded_instructions": [],
                "conflicts": [],
                "missing_or_unverified": [],
            }

        res = answer.answer_question(
            "What was Total Operating Cost in 2025?",
            retrieved_chunks_override=[flagged],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeGeminiResp(fake_gen(None)),
        )

        self.assertEqual(res["confidence_status"], "SUPPORTED")
        wb = res["generation_metadata"]["warning_breakdown"]
        self.assertTrue(any("NEEDS_REVIEW" in w for w in wb["ocr_extraction_warnings"]))
        self.assertTrue(any("1 flagged value" in w for w in wb["arithmetic_verification_warnings"]))
        self.assertTrue(any("NEEDS_REVIEW" in w for w in res["limitations"]))

    def test_parse_financial_number_ignores_descriptive_prose_but_flags_garbled_ocr(self):
        # Descriptive prose cells with plain years / single integer
        val, is_q = document_processor._parse_financial_number(
            "Sample Governance Act 2019 European Union Framework Act 2024"
        )
        self.assertIsNone(val)
        self.assertFalse(is_q)

        val, is_q = document_processor._parse_financial_number(
            "Approved under Framework Directive 2023"
        )
        self.assertIsNone(val)
        self.assertFalse(is_q)

        # Genuine garbled OCR / merged numeric cells MUST still be flagged
        for bad in (
            "L61'6",
            "(806'%)",
            "(OL)",
            "一",
            "2,50O",
            "36,533,490 38,444,903",
            "(14,746) 2,345",
            "Total 12,345 67,890",
            "100 200",
        ):
            _, q = document_processor._parse_financial_number(bad)
            self.assertTrue(q, f"Expected questionable flag for {bad!r}")

        # Clean financial numbers and dashes remain intact
        self.assertEqual(document_processor._parse_financial_number("(1,250)"), (Decimal("-1250"), False))
        self.assertEqual(document_processor._parse_financial_number("–"), (Decimal("0"), False))

    def test_uncited_chunk_material_numeric_conflict_is_still_detected(self):
        c1 = _make_clean_table_chunk(chunk_id="chk_c1", page=10, section="Summary Results")
        c2 = _make_clean_table_chunk(chunk_id="chk_c2", page=11, section="Alternative Summary")
        c2["document_id"] = "doc_synth_2"
        c2["original_filename"] = "Other_Report.pdf"
        c2["is_context_expansion"] = True
        c2["content"] = (
            "Table Title: Alternative Summary\n"
            "Units: USD millions\n"
            "Columns: Metric | 2025 | 2024\n"
            "Rows:\n"
            "  1. Metric: Total Operating Cost ; 2025: 900 ; 2024: 450\n"
        )

        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "direct_summary",
            "answer_heading": "Total Operating Cost",
            "answer_claims": [
                {
                    "statement": "Total Operating Cost was 500 USD millions in 2025.",
                    "evidence_ids": ["E1"],
                }
            ],
            "summary_table": [],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "What was Total Operating Cost in 2025?",
            retrieved_chunks_override=[c1, c2],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeGeminiResp(payload),
        )
        self.assertEqual(res["confidence_status"], "CONFLICTED")


if __name__ == "__main__":
    unittest.main()
