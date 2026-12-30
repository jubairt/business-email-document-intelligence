import json
import unittest

import answer


class _FakeResp:
    def __init__(self, payload):
        self.text = json.dumps(payload)


def _make_email_chunk(chunk_id="chk_em_1", subject="RE: Review Scope", body=""):
    return {
        "chunk_id": chunk_id,
        "document_id": "doc_synth_j",
        "original_filename": "Synthetic_Thread.eml",
        "document_type": "eml",
        "page_numbers": [1],
        "section_title": subject,
        "content_type": "text",
        "chunk_type": "email_message",
        "content": body,
        "quality_status": {
            "extraction_status": "COMPLETE",
            "classification_uncertain": False,
            "questionable_ocr_cells_count": 0,
            "flagged_financial_values_count": 0,
            "not_verifiable_rows_count": 0,
            "uncertain_notes": [],
        },
        "source_references": {
            "email_subject": subject,
            "email_from": "Lead <lead@example.invalid>",
            "email_date": "Thu, 03 Dec 2026 11:30:00 +0530",
        },
        "extraction_provenance": {},
        "retrieval_source": "hybrid",
        "rrf_score": 0.9,
        "is_context_expansion": False,
        "context_role": "original_match",
        "expanded_from_chunk_ids": [],
    }


def _make_table_chunk(chunk_id="chk_tbl_j", page=15):
    return {
        "chunk_id": chunk_id,
        "document_id": "doc_synth_j2",
        "original_filename": "Synthetic_Summary.pdf",
        "document_type": "pdf",
        "page_numbers": [page],
        "section_title": "Summary Table",
        "content_type": "table",
        "chunk_type": "table_row_group",
        "content": (
            "Table Title: Summary Table\n"
            "Units: £000's\n"
            "Columns: Type | Outturn - Voted | Outturn - Non-Voted | Outturn - Total | Estimate - Voted | Estimate - Non-Voted | Estimate - Total | Saving - Total\n"
            "Rows:\n"
            "  1. Type: Total Budget Expenditure ; Outturn - Voted: 65,000,052 ; Outturn - Non-Voted: 7,410 ; Outturn - Total: 65,007,462 ; Estimate - Voted: 104,461,192 ; Estimate - Non-Voted: 6,648 ; Estimate - Total: 104,467,840 ; Saving - Total: 39,460,378\n"
            "  2. Type: Non-Budget Expenditure ; Outturn - Voted: – ; Outturn - Non-Voted: – ; Outturn - Total: – ; Estimate - Voted: – ; Estimate - Non-Voted: – ; Estimate - Total: – ; Saving - Total: –\n"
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


class TestPhase6JQ1Q6Acceptance(unittest.TestCase):
    def test_01_supported_facts_with_empty_missing_list_return_supported(self):
        em = _make_email_chunk(
            body=(
                "Earlier instruction to use unit-only figures is withdrawn. "
                "Use consolidated figures for the year ended 31 March 2025 with restated 2023-24 comparatives."
            )
        )
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "paragraph",
            "answer_heading": "",
            "answer_claims": [
                {
                    "statement": "Use consolidated figures for the year ended 31 March 2025 with restated 2023-24 comparatives; unit-only figures were withdrawn.",
                    "evidence_ids": ["E1"],
                }
            ],
            "superseded_instructions": [
                {
                    "topic": "Reporting scope",
                    "status": "superseded",
                    "earlier_instruction": "Use unit-only figures",
                    "earlier_evidence_id": "E1",
                    "current_instruction": "Use consolidated figures",
                    "current_evidence_id": "E1",
                    "resolution_note": "Withdrawn explicitly.",
                }
            ],
            "requested_calculations": [],
            "conflicting_information": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "Confirm the reporting period, scope, comparative basis, and superseded instruction.",
            retrieved_chunks_override=[em],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(res["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 0)

    def test_02_genuinely_missing_required_fact_still_downgrades_to_partially_supported(self):
        em = _make_email_chunk(
            body="Use consolidated figures for the year ended 31 March 2025."
        )
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "paragraph",
            "answer_heading": "",
            "answer_claims": [
                {"statement": "Use consolidated figures for the year ended 31 March 2025.", "evidence_ids": ["E1"]}
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicting_information": [],
            "missing_or_unverified": ["The signed approval date requested by the user is not present in the email."],
        }
        res = answer.answer_question(
            "What is the reporting scope and the signed approval date?",
            retrieved_chunks_override=[em],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "PARTIALLY_SUPPORTED")
        self.assertTrue(any("signed approval date" in lim for lim in res["limitations"]))

    def test_03_conflicting_instructions_stay_conflicted(self):
        e1 = _make_email_chunk(chunk_id="chk_em_a", body="Deadline is 10 December 2026.")
        e2 = _make_email_chunk(chunk_id="chk_em_b", body="Deadline is 15 December 2026.")
        payload = {
            "confidence_status": "CONFLICTED",
            "response_format": "paragraph",
            "answer_heading": "",
            "answer_claims": [],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicting_information": [
                {
                    "topic": "Submission deadline",
                    "statements": [
                        {"summary": "Deadline is 10 December 2026.", "date_or_period": "2026-12-10", "evidence_id": "E1"},
                        {"summary": "Deadline is 15 December 2026.", "date_or_period": "2026-12-15", "evidence_id": "E2"},
                    ],
                    "chronology_note": "No explicit withdrawal found.",
                }
            ],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "What is the submission deadline?",
            retrieved_chunks_override=[e1, e2],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "CONFLICTED")

    def test_04_incidental_parenthesized_mental_math_still_strictly_rejected(self):
        tbl = _make_table_chunk()
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "paragraph",
            "answer_heading": "",
            "answer_claims": [
                {
                    "statement": "Total Budget Expenditure saving was 39,460,378 (£000's).",
                    "evidence_ids": ["E1"],
                },
                {
                    "statement": "Non-Voted saving/(excess) was (762).",
                    "evidence_ids": ["E1"],
                },
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicting_information": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "Report Total Budget and Non-Budget Expenditure.",
            retrieved_chunks_override=[tbl],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "PARTIALLY_SUPPORTED")
        self.assertEqual(res["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 1)

    def test_05_printed_dashes_preserved_without_invented_values(self):
        tbl = _make_table_chunk()
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "paragraph",
            "answer_heading": "",
            "answer_claims": [
                {
                    "statement": "Total Budget Expenditure had outturn 65,007,462, estimate 104,467,840, and saving 39,460,378 (£000's). Non-Budget Expenditure shows printed dashes (–).",
                    "evidence_ids": ["E1"],
                }
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicting_information": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "Report Total Budget and Non-Budget Expenditure.",
            retrieved_chunks_override=[tbl],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(res["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 0)
        self.assertIn("–", res["answer"])

    def test_06_prompt_contains_generic_required_missing_and_no_prose_arithmetic_rules(self):
        prompt = answer.build_grounded_qa_prompt("Sample question?", "[E1] Sample content")
        self.assertIn("REQUIRED part of the user's question", prompt)
        self.assertIn("unrequested background details", prompt)
        self.assertIn("unrequested cell-to-cell differences", prompt)
        self.assertIn("accounting parentheses", prompt)


if __name__ == "__main__":
    unittest.main()
