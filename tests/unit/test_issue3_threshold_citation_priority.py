import json
import unittest

import answer
import search


class _FakeResp:
    def __init__(self, payload):
        self.text = json.dumps(payload)


class TestIssue3ThresholdCitationPriority(unittest.TestCase):
    def test_01_threshold_evidence_boosted_over_generic_responsibilities(self):
        q = (
            "What is the auditor's opinion on the consolidated financial statements, "
            "and what is the error reporting threshold for uncorrected misstatements?"
        )
        rec_threshold = {
            "section_title": "Error Reporting Threshold",
            "content": (
                "I agreed to report all uncorrected misstatements exceeding $500,000. "
                "Total unadjusted audit differences reported were $1.2 million."
            ),
            "content_type": "text",
        }
        rec_generic_resp = {
            "section_title": "Auditor's responsibilities for the audit of the financial statements",
            "content": (
                "My objectives are to obtain reasonable assurance about whether the financial statements "
                "are free from material misstatement, whether due to fraud or error."
            ),
            "content_type": "text",
        }
        rec_trust_opinion = {
            "section_title": "Opinion on financial statements",
            "content": "Certificate and report on the Trust Statement separate accounts. True and fair view.",
            "content_type": "text",
        }

        b_thresh, r_thresh = search._score_statement_scope_adjustment(q, rec_threshold)
        b_gen, r_gen = search._score_statement_scope_adjustment(q, rec_generic_resp)
        b_trust, r_trust = search._score_statement_scope_adjustment(q, rec_trust_opinion)

        self.assertGreater(b_thresh, 0.0)
        self.assertEqual(r_thresh, "audit_misstatement_threshold_preferred")
        self.assertLess(b_gen, 0.0)
        self.assertEqual(r_gen, "generic_auditor_responsibilities_demoted")
        self.assertLess(b_trust, 0.0)
        self.assertEqual(r_trust, "secondary_opinion_scope_demoted")

    def test_02_responsibilities_query_does_not_demote_responsibilities_section(self):
        q = "What are the auditor's responsibilities regarding misstatement?"
        rec_generic_resp = {
            "section_title": "Auditor's responsibilities for the audit of the financial statements",
            "content": "My responsibility is to obtain reasonable assurance about whether misstatements exist.",
            "content_type": "text",
        }
        b_gen, r_gen = search._score_statement_scope_adjustment(q, rec_generic_resp)
        self.assertEqual(b_gen, 0.0)
        self.assertIsNone(r_gen)

    def test_03_synthetic_end_to_end_cites_specific_threshold_page(self):
        c_main_op = {
            "chunk_id": "chk_acme_op",
            "document_id": "doc_acme_2026",
            "original_filename": "Acme_Audit_2026.pdf",
            "document_type": "pdf",
            "page_numbers": [18],
            "section_title": "Opinion on financial statements",
            "content_type": "text",
            "chunk_type": "text_section",
            "content": "I audited the consolidated Group financial statements of Acme Corp. In my opinion they give a true and fair view.",
            "quality_status": {"extraction_status": "COMPLETE"},
            "source_references": {"page_numbers": [18]},
            "rrf_score": 0.9,
        }
        c_thresh = {
            "chunk_id": "chk_acme_thresh",
            "document_id": "doc_acme_2026",
            "original_filename": "Acme_Audit_2026.pdf",
            "document_type": "pdf",
            "page_numbers": [44],
            "section_title": "Clearly Trivial Reporting Threshold",
            "content_type": "text",
            "chunk_type": "text_section",
            "content": "I agreed to report all uncorrected misstatements above EUR 250,000 and unadjusted audit differences between EUR 75,000 and EUR 250,000.",
            "quality_status": {"extraction_status": "COMPLETE"},
            "source_references": {"page_numbers": [44]},
            "rrf_score": 0.75,
        }
        c_generic = {
            "chunk_id": "chk_acme_resp",
            "document_id": "doc_acme_2026",
            "original_filename": "Acme_Audit_2026.pdf",
            "document_type": "pdf",
            "page_numbers": [92],
            "section_title": "Auditor's responsibilities for the audit of the financial statements",
            "content_type": "text",
            "chunk_type": "text_section",
            "content": "Reasonable assurance is obtained regarding whether statements are free from material misstatement due to fraud or error.",
            "quality_status": {"extraction_status": "COMPLETE"},
            "source_references": {"page_numbers": [92]},
            "rrf_score": 0.6,
        }
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "numbered_sections",
            "answer_heading": "Acme Audit Summary",
            "answer_claims": [
                {"section_heading": "Opinion", "statement": "Acme Corp's consolidated Group financial statements give a true and fair view.", "evidence_ids": ["E1"]},
                {"section_heading": "Reporting Threshold", "statement": "Uncorrected misstatements above EUR 250,000 and unadjusted audit differences between EUR 75,000 and EUR 250,000 are reported.", "evidence_ids": ["E2"]},
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicting_information": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "What is the auditor's opinion and reporting threshold for uncorrected misstatements?",
            retrieved_chunks_override=[c_main_op, c_thresh, c_generic],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        cited_pages = {tuple(c["page_numbers"]) for c in res["citations"]}
        self.assertIn((18,), cited_pages)
        self.assertIn((44,), cited_pages)
        self.assertNotIn((92,), cited_pages)

    def test_04_prompt_prefers_specific_threshold_over_generic_boilerplate(self):
        prompt = answer.build_grounded_qa_prompt("Explain reporting thresholds.", "[E1] text")
        self.assertIn("prefer specific reporting-threshold or uncorrected-misstatement evidence", prompt)
        self.assertIn("auditor's responsibilities", prompt)


if __name__ == "__main__":
    unittest.main()
