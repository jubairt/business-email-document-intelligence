"""Phase D.10.5 regression tests for invoice observation scoping and confidence classification."""

import json
import types
import unittest

import answer


def _make_ev(cid, doc_id, content, citation="[invoice_test.pdf, page 1]"):
    return [
        {
            "evidence_id": "E1",
            "citation_label": citation,
            "chunk": {
                "chunk_id": cid,
                "document_id": doc_id,
                "content_type": "text",
                "section_title": "Page 1",
                "page_numbers": [1],
                "content": content,
                "source_references": {"printed_page_number": 1},
                "source_filename": "invoice_test.pdf",
                "source_type": "pdf",
                "quality_status": {"extraction_status": "COMPLETE"},
            },
        }
    ]


def _mock_gen_total(answer_text, claim_text, ev_id="E1"):
    payload = {
        "direct_answer": answer_text,
        "confidence_status": "SUPPORTED",
        "answer_claims": [{"statement": claim_text, "evidence_ids": [ev_id]}],
        "requested_calculations": [],
        "warnings": [],
        "missing_information": [],
    }
    return types.SimpleNamespace(text=json.dumps(payload), usage_metadata=None)


class TestInvoiceConfidenceScoping(unittest.TestCase):
    def test_01_subtotal_vat_total_no_false_conflict(self):
        ev = _make_ev(
            "chk_inv_01",
            "doc_inv_01",
            "Subtotal: EUR 6,200.00\nVAT (19%): EUR 1,178.00\nTotal Amount Due: EUR 7,378.00",
        )
        res = answer.answer_question(
            "What is the total amount due?",
            retrieved_chunks_override=[ev[0]["chunk"]],
            generate_fn=lambda *a, **kw: _mock_gen_total("The total amount due is EUR 7,378.00.", "Total Amount Due is EUR 7,378.00."),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")

    def test_02_multiple_line_items_no_false_conflict(self):
        ev = _make_ev(
            "chk_inv_02",
            "doc_inv_02",
            "Alpha Pump Assembly Qty: 4 Unit: EUR 1,250.00 Line: EUR 5,000.00\n"
            "Beta Valve Kit Qty: 10 Unit: EUR 120.00 Line: EUR 1,200.00\n"
            "Total Amount Due: EUR 6,200.00",
        )
        res = answer.answer_question(
            "What is the total amount due on the invoice?",
            retrieved_chunks_override=[ev[0]["chunk"]],
            generate_fn=lambda *a, **kw: _mock_gen_total("The total amount due is EUR 6,200.00.", "Total Amount Due is EUR 6,200.00."),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")

    def test_03_invoice_total_question_supported_and_cited(self):
        ev = _make_ev(
            "chk_inv_03",
            "doc_inv_03",
            "Vendor: Horizon MedTech AG\nInvoice Number: INV-9910\nSubtotal: $4,000.00\nShipping: $150.00\nTotal Due: $4,150.00",
            citation="[horizon_inv.pdf, page 1]",
        )
        res = answer.answer_question(
            "What is the invoice number and total due?",
            retrieved_chunks_override=[ev[0]["chunk"]],
            generate_fn=lambda *a, **kw: _mock_gen_total("Invoice INV-9910 has a total due of $4,150.00.", "Invoice INV-9910 total due is $4,150.00."),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertTrue(res["citations"])

    def test_04_contradictory_grand_total_is_conflicted(self):
        ev = _make_ev(
            "chk_inv_04",
            "doc_inv_04",
            "Grand Total: EUR 7,378.00\nGrand Total: EUR 8,100.00",
        )
        res = answer.answer_question(
            "What is the Grand Total?",
            retrieved_chunks_override=[ev[0]["chunk"]],
            generate_fn=lambda *a, **kw: _mock_gen_total("The Grand Total is EUR 7,378.00.", "Grand Total is EUR 7,378.00."),
        )
        self.assertEqual(res["confidence_status"], "CONFLICTED")

    def test_05_unclear_labels_two_different_amounts_cautious(self):
        ev = _make_ev(
            "chk_inv_05",
            "doc_inv_05",
            "Billing Adjustment: EUR 500.00\nBilling Adjustment: EUR 750.00",
        )
        res = answer.answer_question(
            "What is the Billing Adjustment?",
            retrieved_chunks_override=[ev[0]["chunk"]],
            generate_fn=lambda *a, **kw: _mock_gen_total("The Billing Adjustment is EUR 500.00.", "Billing Adjustment is EUR 500.00."),
        )
        self.assertEqual(res["confidence_status"], "CONFLICTED")

    def test_06_duplicate_identical_total_no_false_conflict(self):
        c1 = _make_ev("chk_inv_06a", "doc_inv_06", "Total Amount Due: EUR 3,200.00")[0]["chunk"]
        c2 = _make_ev("chk_inv_06b", "doc_inv_06", "Total Amount Due: EUR 3,200.00")[0]["chunk"]
        res = answer.answer_question(
            "What is the Total Amount Due?",
            retrieved_chunks_override=[c1, c2],
            generate_fn=lambda *a, **kw: _mock_gen_total("The Total Amount Due is EUR 3,200.00.", "Total Amount Due is EUR 3,200.00."),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")

    def test_07_negative_invoice_adjustment_credit(self):
        ev = _make_ev(
            "chk_inv_07",
            "doc_inv_07",
            "Subtotal: $2,000.00\nDiscount Credit Adjustment: -$250.00\nTotal Amount Due: $1,750.00",
        )
        res = answer.answer_question(
            "What is the Total Amount Due?",
            retrieved_chunks_override=[ev[0]["chunk"]],
            generate_fn=lambda *a, **kw: _mock_gen_total("The Total Amount Due is $1,750.00.", "Total Amount Due is $1,750.00."),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")

    def test_08_different_currencies_no_cross_currency_conflict(self):
        c1 = _make_ev("chk_inv_08a", "doc_inv_08a", "Total Amount Due: USD 5,000.00")[0]["chunk"]
        c2 = _make_ev("chk_inv_08b", "doc_inv_08b", "Total Amount Due: EUR 4,600.00")[0]["chunk"]
        res = answer.answer_question(
            "What is the Total Amount Due in USD?",
            retrieved_chunks_override=[c1, c2],
            generate_fn=lambda *a, **kw: _mock_gen_total("The Total Amount Due is USD 5,000.00.", "Total Amount Due is USD 5,000.00."),
        )
        self.assertNotEqual(res["confidence_status"], "CONFLICTED")

    def test_09_thousands_and_decimal_equivalent_no_conflict(self):
        c1 = _make_ev("chk_inv_09a", "doc_inv_09", "Total Amount Due: EUR 1,250.50")[0]["chunk"]
        c2 = _make_ev("chk_inv_09b", "doc_inv_09", "Total Amount Due: EUR 1250.50")[0]["chunk"]
        res = answer.answer_question(
            "What is the Total Amount Due?",
            retrieved_chunks_override=[c1, c2],
            generate_fn=lambda *a, **kw: _mock_gen_total("The Total Amount Due is EUR 1,250.50.", "Total Amount Due is EUR 1,250.50."),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")

    def test_10_ocr_label_and_value_on_separate_lines(self):
        ev = _make_ev(
            "chk_inv_10",
            "doc_inv_10",
            "Subtotal:\nEUR 4,000.00\nVAT:\nEUR 920.00\nTotal Amount Due:\nEUR 4,920.00",
        )
        obs, _ = answer._extract_chunk_observations(ev[0]["chunk"], "[ocr_inv, p1]", "E1")
        roles = {o["raw_value"]: o["invoice_role"] for o in obs}
        self.assertEqual(roles.get("4,000.00"), "subtotal")
        self.assertEqual(roles.get("920.00"), "tax")
        self.assertEqual(roles.get("4,920.00"), "total_due")
        res = answer.answer_question(
            "What is the Total Amount Due?",
            retrieved_chunks_override=[ev[0]["chunk"]],
            generate_fn=lambda *a, **kw: _mock_gen_total("The Total Amount Due is EUR 4,920.00.", "Total Amount Due is EUR 4,920.00."),
        )
        self.assertEqual(res["confidence_status"], "SUPPORTED")


if __name__ == "__main__":
    unittest.main()
