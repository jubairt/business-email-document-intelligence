"""Regression tests for generic table-title association, reading order, HTML unescaping,
margin-aware printed page detection, and PDF page 200 (printed page 199) parity.
"""

import json
from pathlib import Path
import unittest

import answer
import chunker
import database
import diagram_extractor


class TestPage200TableAudit(unittest.TestCase):
    def test_generic_table_title_ignores_body_sentences(self):
        """A short prose sentence ending in '.' must never overwrite a preceding heading."""
        fake_page = {
            "content": {
                "structured_blocks": [
                    {"block_index": 1, "block_type": "heading", "text": "## Market Risk Summary"},
                    {"block_index": 2, "block_type": "paragraph", "text": "The group manages exposure using forward contracts."},
                    {"block_index": 3, "block_type": "table_markdown", "text": "| Col A | Col B |"},
                ]
            }
        }
        title, _footnotes = chunker._extract_table_context(fake_page, 0)
        self.assertEqual(title, "Market Risk Summary")

    def test_generic_footer_page_beats_low_table_cell(self):
        """A printed page number in the outermost bottom corner must beat a table cell above it."""
        items = [
            {"text": "10", "x0": 1442.0, "y0": 2035.0, "x1": 1477.0, "y1": 2065.0},
            {"text": "199", "x0": 1514.0, "y0": 2137.0, "x1": 1556.0, "y1": 2161.0},
        ]
        res = diagram_extractor.extract_page_references(
            200, ocr_items=items, page_width=1700, page_height=2200
        )
        self.assertEqual(res["pdf_page_position"], 200)
        self.assertEqual(res["printed_page_number"], "199")

    def test_page200_titles_order_encoding_numbers_and_pg_parity(self):
        canon_p = Path("data/canonical_dataset/pages/page_200.json")
        chunks_p = Path("data/chunks/pages/page_200_chunks.json")
        if not (canon_p.is_file() and chunks_p.is_file()):
            self.skipTest("page_200 fixture files not present")

        chunks_f = json.loads(chunks_p.read_text(encoding="utf-8"))
        cj_chunks = chunks_f["chunks"]
        self.assertEqual(len(cj_chunks), 7)

        try:
            conn = database.get_connection()
        except Exception as exc:
            self.skipTest(f"PostgreSQL unavailable: {exc}")
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT chunk_id, content_type, chunk_type, section_title,
                           page_numbers, source_references, relationships, content
                    FROM chunks
                    WHERE document_id = 'fe89016601a8cee2' AND 200 = ANY(page_numbers)
                    ORDER BY (relationships->>'reading_order_index')::int ASC;
                    """
                )
                cols = [d[0] for d in cur.description]
                pg_rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        finally:
            conn.close()

        self.assertEqual(len(pg_rows), 7)
        # Reading order: text(1), table(2), text(3), table(4), text(5), text(6), table(7)
        self.assertEqual(
            [r["content_type"] for r in pg_rows],
            ["text", "table", "text", "table", "text", "text", "table"],
        )
        self.assertEqual(
            [r["chunk_id"] for r in pg_rows],
            [c["chunk_id"] for c in cj_chunks],
        )

        # No HTML entity corruption & exact P&L present
        for r, c in zip(pg_rows, cj_chunks):
            self.assertEqual(r["content"], c["content"])
            self.assertNotIn("&amp;", r["content"])
            sr = r["source_references"] or {}
            self.assertEqual(sr.get("pdf_page_position"), 200)
            self.assertEqual(sr.get("printed_page_number"), "199")
            cit = answer.format_source_citation({**r, "original_filename": "Financial.pdf"})
            self.assertIn("page 199 (PDF page 200)", cit)
        self.assertTrue(any("P&L" in r["content"] for r in pg_rows if r["content_type"] == "text"))

        # Exact table-title associations & numerical verification
        tbls = [r for r in pg_rows if r["content_type"] == "table"]
        self.assertEqual(len(tbls), 3)
        self.assertIn("Interest rate risk", tbls[0]["section_title"])
        self.assertIn("Currency risk", tbls[1]["section_title"])
        self.assertIn("Credit risk", tbls[2]["section_title"])
        for t in tbls:
            self.assertEqual(t["relationships"].get("units"), "In £m")
            self.assertEqual(len(t["relationships"].get("headers_repeated") or []), 3)
            self.assertEqual(t["relationships"].get("total_rows_in_table"), 3)

        # Spot-check values & parentheses negatives + no cross-table row bleed
        self.assertIn("6,228", tbls[0]["content"])
        self.assertIn("6,196", tbls[0]["content"])
        self.assertIn("2.59 years", tbls[0]["content"])
        self.assertNotIn("Unhedged investments", tbls[0]["content"])

        self.assertIn("576", tbls[1]["content"])
        self.assertIn("(112)", tbls[1]["content"])
        self.assertIn("(89)", tbls[1]["content"])
        self.assertNotIn("Equities and investment funds", tbls[1]["content"])

        self.assertIn("633", tbls[2]["content"])
        self.assertIn("5,469", tbls[2]["content"])
        self.assertIn("5,592", tbls[2]["content"])
        self.assertIn("98", tbls[2]["content"])
        self.assertNotIn("Average modified duration", tbls[2]["content"])


if __name__ == "__main__":
    unittest.main()
