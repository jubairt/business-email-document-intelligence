"""Regression tests for validation dashboard status precedence."""

import unittest

import validation_dashboard_helpers as vh


def _doc_row():
    return {"document_id": "doc_test", "original_filename": "sample.pdf", "total_pages": 10, "metadata": {}}


def _chunk(status="COMPLETE", notes=None):
    return {
        "chunk_id": "chk_1",
        "content": "Verified extracted content.",
        "quality_status": {"extraction_status": status, "uncertain_notes": notes or []},
    }


class TestValidationStatusPrecedence(unittest.TestCase):
    def test_authoritative_complete_overrides_legacy_docling_and_keeps_notes(self):
        ed = {
            "canonical_page": {
                "content": {"ocr_extracted_markdown": "Structured text"},
                "quality_and_uncertainty": {
                    "extraction_status": "COMPLETE",
                    "uncertain_notes": ["Informational: undocumented colour legend."],
                },
            },
            "docling_page": {"status": "NEEDS_REVIEW", "raw_markdown": "Old raw", "questionable_ocr_cells": ["x"]},
        }
        v = vh.compute_page_verification(_doc_row(), 1, ed, [_chunk("COMPLETE")])
        self.assertEqual(v["status"], "COMPLETE")
        self.assertTrue(any("undocumented colour legend" in e for e in v["errors"]))

    def test_legacy_docling_used_as_fallback_when_authoritative_missing(self):
        ed = {"canonical_page": None, "docling_page": {"status": "NEEDS_REVIEW", "raw_markdown": "Raw text"}}
        ch = {"chunk_id": "chk_2", "content": "Raw text", "quality_status": {"extraction_status": "UNKNOWN"}}
        v = vh.compute_page_verification(_doc_row(), 2, ed, [ch])
        self.assertEqual(v["status"], "NEEDS_REVIEW")

    def test_authoritative_failed_partial_needs_review_preserved(self):
        for st in ("FAILED", "PARTIAL", "NEEDS_REVIEW"):
            ed = {
                "canonical_page": {
                    "content": {"ocr_extracted_markdown": "Text"},
                    "quality_and_uncertainty": {"extraction_status": st},
                },
                "docling_page": {"status": "COMPLETE", "raw_markdown": "Text"},
            }
            v = vh.compute_page_verification(_doc_row(), 3, ed, [_chunk("COMPLETE")])
            self.assertEqual(v["status"], st)

    def test_failed_pages_meta_always_wins(self):
        doc = _doc_row()
        doc["metadata"] = {"failed_pages": [{"page_number": 4, "error": "OCR crash"}]}
        ed = {
            "canonical_page": {
                "content": {"ocr_extracted_markdown": "Text"},
                "quality_and_uncertainty": {"extraction_status": "COMPLETE"},
            },
            "docling_page": None,
        }
        v = vh.compute_page_verification(doc, 4, ed, [_chunk("COMPLETE")])
        self.assertEqual(v["status"], "FAILED")

    def test_all_ten_critical_financial_pages_report_complete(self):
        docs, err = vh.load_pdf_documents()
        self.assertIsNone(err)
        fin = next((d for d in docs if d["document_id"] == "fe89016601a8cee2"), None)
        if fin is None:
            self.skipTest("Financial.pdf not present in current PostgreSQL database.")
        for pg in (17, 18, 22, 49, 51, 56, 76, 183, 200, 201):
            chks, cerr = vh.load_page_chunks(fin["document_id"], pg)
            self.assertIsNone(cerr)
            ed = vh.load_page_extracted_data(fin, pg, chks)
            v = vh.compute_page_verification(fin, pg, ed, chks)
            self.assertEqual(v["status"], "COMPLETE", f"PDF page {pg} returned {v['status']} instead of COMPLETE")


if __name__ == "__main__":
    unittest.main()
