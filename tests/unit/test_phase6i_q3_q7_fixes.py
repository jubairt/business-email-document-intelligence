import json
import unittest
from decimal import Decimal

import answer
import search


class _FakeResp:
    def __init__(self, payload):
        self.text = json.dumps(payload)


def _make_socne_chunk(chunk_id="chk_socne", page=50):
    return {
        "chunk_id": chunk_id,
        "document_id": "doc_synth_i",
        "original_filename": "Synthetic_Accounts.pdf",
        "document_type": "pdf",
        "page_numbers": [page],
        "section_title": "Consolidated Statement of Comprehensive Net Expenditure",
        "content_type": "table",
        "chunk_type": "table_row_group",
        "content": (
            "Table Title: Consolidated Statement of Comprehensive Net Expenditure\n"
            "Units: In £m\n"
            "Columns: Line | 2024-25.Group | 2023-24.Group (Restated)\n"
            "Rows:\n"
            "  1. Line: Total net expenditure after tax ; 2024-25.Group: 36,533 ; 2023-24.Group (Restated): 38,445\n"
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


def _neg_calc_entries(eid="E1"):
    return [
        {
            "base_value": Decimal("-1912000000"),
            "raw_decimal": Decimal("-1912"),
            "unit_group": "currency:gbp",
            "evidence_ids": {eid},
        },
        {
            "base_value": Decimal("-4.97"),
            "raw_decimal": Decimal("-4.97"),
            "unit_group": "percent",
            "evidence_ids": {eid},
        },
    ]


class TestPhase6IQ3Q7Fixes(unittest.TestCase):
    def setUp(self):
        self.socne = _make_socne_chunk()
        _, self.binds = answer._extract_chunk_observations(self.socne)
        self.ev_map = {"E1": {"chunk": self.socne}}

    def test_01_decrease_wording_allows_unsigned_magnitude_for_negative_calc(self):
        calcs = _neg_calc_entries("E1")
        for stmt in (
            "Total net expenditure after tax showed a decrease of £1,912m.",
            "Total net expenditure after tax fell by £1,912m.",
            "Total net expenditure after tax saw a reduction of £1,912m.",
            "Total net expenditure after tax declined by £1,912m (4.97%).",
            "Total net expenditure after tax dropped by 4.97%.",
        ):
            ok, msg = answer._validate_claim_against_evidence(
                {"statement": stmt, "evidence_ids": ["E1"]},
                self.ev_map,
                {"E1": self.binds},
                verified_calc_entries=calcs,
            )
            self.assertTrue(ok, f"Expected accept for {stmt!r}, got: {msg}")

    def test_02_increase_wording_strictly_rejected_for_negative_calc(self):
        calcs = _neg_calc_entries("E1")
        for stmt in (
            "Total net expenditure after tax showed an increase of £1,912m.",
            "Total net expenditure after tax rose by £1,912m.",
            "Total net expenditure after tax increased by 4.97%.",
        ):
            ok, _ = answer._validate_claim_against_evidence(
                {"statement": stmt, "evidence_ids": ["E1"]},
                self.ev_map,
                {"E1": self.binds},
                verified_calc_entries=calcs,
            )
            self.assertFalse(ok, f"Expected reject for {stmt!r}")

    def test_03_ambiguous_unsigned_wording_strictly_rejected_for_negative_calc(self):
        calcs = _neg_calc_entries("E1")
        for stmt in (
            "The change in total net expenditure after tax was £1,912m.",
            "The difference in total net expenditure after tax was £1,912m.",
            "The percentage change was 4.97%.",
        ):
            ok, _ = answer._validate_claim_against_evidence(
                {"statement": stmt, "evidence_ids": ["E1"]},
                self.ev_map,
                {"E1": self.binds},
                verified_calc_entries=calcs,
            )
            self.assertFalse(ok, f"Expected reject for ambiguous {stmt!r}")

    def test_04_signed_values_explicit_plus_and_wrong_magnitude(self):
        neg_calcs = _neg_calc_entries("E1")
        # Exact signed match allowed
        ok, msg = answer._validate_claim_against_evidence(
            {"statement": "Total net expenditure after tax changed by -£1,912m (-4.97%).", "evidence_ids": ["E1"]},
            self.ev_map,
            {"E1": self.binds},
            verified_calc_entries=neg_calcs,
        )
        self.assertTrue(ok, msg)
        # Explicit plus sign rejected even near decrease wording
        ok_plus, _ = answer._validate_claim_against_evidence(
            {"statement": "Total net expenditure after tax showed a decrease of +£1,912m.", "evidence_ids": ["E1"]},
            self.ev_map,
            {"E1": self.binds},
            verified_calc_entries=neg_calcs,
        )
        self.assertFalse(ok_plus)
        # Wrong magnitude rejected
        ok_mag, _ = answer._validate_claim_against_evidence(
            {"statement": "Total net expenditure after tax showed a decrease of £1,900m.", "evidence_ids": ["E1"]},
            self.ev_map,
            {"E1": self.binds},
            verified_calc_entries=neg_calcs,
        )
        self.assertFalse(ok_mag)
        # Negative claim rejected when verified result is positive
        pos_calcs = [
            {
                "base_value": Decimal("1912000000"),
                "raw_decimal": Decimal("1912"),
                "unit_group": "currency:gbp",
                "evidence_ids": {"E1"},
            }
        ]
        ok_flip, _ = answer._validate_claim_against_evidence(
            {"statement": "Total net expenditure after tax changed by -£1,912m.", "evidence_ids": ["E1"]},
            self.ev_map,
            {"E1": self.binds},
            verified_calc_entries=pos_calcs,
        )
        self.assertFalse(ok_flip)

    def test_05_mixed_clause_direction_isolated(self):
        calcs = [
            {
                "base_value": Decimal("500000000"),
                "raw_decimal": Decimal("500"),
                "unit_group": "currency:gbp",
                "evidence_ids": {"E1"},
            },
            *_neg_calc_entries("E1"),
        ]
        ok, msg = answer._validate_claim_against_evidence(
            {"statement": "Revenue increased by £500m, while total net expenditure decreased by £1,912m.", "evidence_ids": ["E1"]},
            self.ev_map,
            {"E1": self.binds},
            verified_calc_entries=calcs,
        )
        self.assertTrue(ok, msg)
        # Flip sign on first clause -> still rejected because clause isolation prevents bleed
        neg_only = _neg_calc_entries("E1")
        ok_bad, _ = answer._validate_claim_against_evidence(
            {"statement": "Total net expenditure increased by £1,912m, while costs fell slightly.", "evidence_ids": ["E1"]},
            self.ev_map,
            {"E1": self.binds},
            verified_calc_entries=neg_only,
        )
        self.assertFalse(ok_bad)

    def test_06_scope_intent_and_threshold_boost(self):
        self.assertTrue(search._has_statement_scope_intent("Distinguish an identified audit risk from an established misstatement."))
        self.assertTrue(search._has_statement_scope_intent("What is the error reporting threshold?"))

        q = "What is the auditor's opinion on the financial statements? Distinguish an identified audit risk from an established misstatement."
        rec_thresh = {
            "section_title": "Error Reporting Threshold",
            "content": "I agreed to report all uncorrected misstatements above $1 million. Total unadjusted audit differences were $2 million.",
            "content_type": "text",
        }
        rec_primary = {
            "section_title": "Opinion on financial statements",
            "content": "I have audited the Group financial statements of Acme Corp. In my opinion they give a true and fair view.",
            "content_type": "text",
        }
        rec_secondary = {
            "section_title": "Opinion on financial statements",
            "content": "Certificate and report on the Trust Statement separate accounts. In my opinion they give a true and fair view.",
            "content_type": "text",
        }
        rec_generic = {
            "section_title": "Governance overview",
            "content": "The board welcomes scrutiny from internal and external audit bodies.",
            "content_type": "text",
        }

        b_thresh, r_thresh = search._score_statement_scope_adjustment(q, rec_thresh)
        b_prim, r_prim = search._score_statement_scope_adjustment(q, rec_primary)
        b_sec, r_sec = search._score_statement_scope_adjustment(q, rec_secondary)
        b_gen, r_gen = search._score_statement_scope_adjustment(q, rec_generic)

        self.assertGreater(b_thresh, 0.0)
        self.assertEqual(r_thresh, "audit_misstatement_threshold_preferred")
        self.assertGreater(b_prim, 0.0)
        self.assertEqual(r_prim, "primary_group_opinion_scope_preferred")
        self.assertLess(b_sec, 0.0)
        self.assertEqual(r_sec, "secondary_opinion_scope_demoted")
        self.assertEqual(b_gen, 0.0)
        self.assertIsNone(r_gen)

    def test_07_threshold_chunk_included_and_cited_without_secondary_opinion(self):
        c_primary = {
            "chunk_id": "chk_op_main",
            "document_id": "doc_synth_audit",
            "original_filename": "Synthetic_Audit.pdf",
            "document_type": "pdf",
            "page_numbers": [10],
            "section_title": "Opinion on financial statements",
            "content_type": "text",
            "chunk_type": "text_section",
            "content": "I have audited the consolidated financial statements of Acme Corp and its Group. In my opinion they give a true and fair view.",
            "quality_status": {"extraction_status": "COMPLETE"},
            "source_references": {"page_numbers": [10]},
            "rrf_score": 0.9,
        }
        c_thresh = {
            "chunk_id": "chk_thresh",
            "document_id": "doc_synth_audit",
            "original_filename": "Synthetic_Audit.pdf",
            "document_type": "pdf",
            "page_numbers": [18],
            "section_title": "Error Reporting Threshold",
            "content_type": "text",
            "chunk_type": "text_section",
            "content": "I agreed to report all uncorrected misstatements exceeding $1 million and unadjusted audit differences between $300,000 and $1 million.",
            "quality_status": {"extraction_status": "COMPLETE"},
            "source_references": {"page_numbers": [18]},
            "rrf_score": 0.7,
        }
        payload = {
            "confidence_status": "SUPPORTED",
            "response_format": "numbered_sections",
            "answer_heading": "Audit Opinion and Reporting Threshold",
            "answer_claims": [
                {"section_heading": "Opinion", "statement": "The auditor concluded the consolidated financial statements give a true and fair view.", "evidence_ids": ["E1"]},
                {"section_heading": "Reporting Threshold", "statement": "Uncorrected misstatements above $1 million and unadjusted audit differences between $300,000 and $1 million are reported.", "evidence_ids": ["E2"]},
            ],
            "requested_calculations": [],
            "superseded_instructions": [],
            "conflicts": [],
            "missing_or_unverified": [],
        }
        res = answer.answer_question(
            "What is the auditor's opinion and the error reporting threshold for uncorrected misstatements?",
            retrieved_chunks_override=[c_primary, c_thresh],
            enable_query_expansion=False,
            enable_context_expansion=False,
            generate_fn=lambda *a, **kw: _FakeResp(payload),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        cited_pages = {tuple(c["page_numbers"]) for c in res["citations"]}
        self.assertEqual(cited_pages, {(10,), (18,)})
        self.assertEqual(res["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 0)


if __name__ == "__main__":
    unittest.main()
