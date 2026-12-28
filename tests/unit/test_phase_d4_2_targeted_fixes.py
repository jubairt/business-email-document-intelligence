import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

import database
import region_assessor
import search


REPO_ROOT = Path(__file__).resolve().parents[2]


class TestPhaseD42TargetedFixes(unittest.TestCase):
    # ------------------------------------------------------------------
    # D4.2-A: region_assessor.py None / empty / invalid / valid paths
    # ------------------------------------------------------------------
    def test_d42a_inspect_pdf_page_geometry_paths(self):
        for bad_path in (None, "", "   ", str(REPO_ROOT / "nonexistent_d42_test.pdf")):
            res = region_assessor.inspect_pdf_page_geometry(bad_path, 1)
            self.assertFalse(res["pdf_available"], f"Expected pdf_available=False for {bad_path!r}")
            self.assertEqual(res["text_blocks"], [])
            self.assertEqual(res["image_count"], 0)
            self.assertEqual(res["drawing_count"], 0)

        with tempfile.TemporaryDirectory() as td:
            pdf_path = Path(td) / "sample_d42.pdf"
            doc = pymupdf.open()
            pg = doc.new_page()
            pg.insert_text((72, 72), "Sample D4.2 test page")
            doc.save(pdf_path)
            doc.close()

            ok = region_assessor.inspect_pdf_page_geometry(str(pdf_path), 1)
            self.assertTrue(ok["pdf_available"])
            self.assertGreaterEqual(ok["text_block_count"], 1)

    def test_d42a_assess_page_with_default_none_pdf_path(self):
        self.assertIsNone(region_assessor.DEFAULT_PDF_PATH)
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            ext_dir = td_p / "extracted"
            out_dir = td_p / "assessed"
            ext_dir.mkdir()
            (ext_dir / "page_001.json").write_text(
                json.dumps(
                    {
                        "page_number": 1,
                        "raw_markdown": "# Heading\n\nSample paragraph.",
                        "tables_data": [],
                        "visual_items": [],
                        "canonical_dimensions": {"width": 1700, "height": 2200},
                    }
                ),
                encoding="utf-8",
            )
            res = region_assessor.assess_page(1, {}, ext_dir, out_dir)
            self.assertEqual(res["page_number"], 1)
            self.assertGreaterEqual(res["total_regions"], 1)

    # ------------------------------------------------------------------
    # D4.2-B: document_processor.py --pdf CLI registration & validation
    # ------------------------------------------------------------------
    def test_d42b_document_processor_cli_pdf_argument(self):
        help_proc = subprocess.run(
            [sys.executable, "document_processor.py", "--help"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        self.assertIn("--pdf", help_proc.stdout)

        no_pdf_proc = subprocess.run(
            [sys.executable, "document_processor.py", "--start", "1", "--end", "1"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertNotEqual(no_pdf_proc.returncode, 0)
        self.assertIn("Please pass --pdf", no_pdf_proc.stderr + no_pdf_proc.stdout)

        missing_pdf_proc = subprocess.run(
            [sys.executable, "document_processor.py", "--pdf", str(REPO_ROOT / "does_not_exist_d42.pdf")],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertNotEqual(missing_pdf_proc.returncode, 0)
        self.assertIn("PDF file not found", missing_pdf_proc.stderr + missing_pdf_proc.stdout)

    # ------------------------------------------------------------------
    # D4.2-C: Cross-page table continuation retrieval expansion
    # ------------------------------------------------------------------
    def _fetch_pg_chunk_by_id(self, chunk_id):
        with database.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    database._CHUNK_WITH_DOC_SELECT + "\nWHERE c.chunk_id = %s;",
                    (chunk_id,),
                )
                rows = cur.fetchall()
                cols = [d[0] for d in cur.description]
        res = database._rows_to_chunk_dicts(rows, cols)
        self.assertEqual(len(res), 1, f"Missing chunk {chunk_id}")
        return res[0]

    def test_d42c_all_seven_continuation_groups_bidirectional_from_pg(self):
        # (group_id, left_chunk_id, left_page, right_chunk_id, right_page)
        groups = [
            ("ctbl_021_022_risk", "chk_9a417bbe79bb3760", 21, "chk_239ef96f5b5f858a", 22),
            ("ctbl_024_025_risk", "chk_bcc1b871c533dbcb", 24, "chk_1c302651d2e750ea", 25),
            ("ctbl_086_087_pension", "chk_22a84ae7e7ee2f53", 86, "chk_38867352cd266a32", 87),
            ("ctbl_094_095_sev", "chk_01218cff9435c9af", 94, "chk_6b8f865be57bf3e8", 95),
            ("ctbl_196_197_iuk", "chk_56980137275d2401", 196, "chk_fc480a1a74d87c98", 197),
            ("ctbl_200_201_t2_0", "chk_37adfd585cbc44aa", 200, "chk_1fba16a4bea12db8", 201),
            ("ctbl_220_221_outturn", "chk_70d3a846971b1c82", 220, "chk_0c7d732ab22b91ce", 221),
        ]
        for gid, l_cid, l_pg, r_cid, r_pg in groups:
            left_ch = self._fetch_pg_chunk_by_id(l_cid)
            exp_l = search.expand_retrieved_context([left_ch])
            l_ctx_pages = {p for c in exp_l["context_chunks"] for p in (c.get("page_numbers") or [])}
            self.assertIn(r_pg, l_ctx_pages, f"{gid}: {l_pg}->{r_pg} failed")

            right_ch = self._fetch_pg_chunk_by_id(r_cid)
            exp_r = search.expand_retrieved_context([right_ch])
            r_ctx_pages = {p for c in exp_r["context_chunks"] for p in (c.get("page_numbers") or [])}
            self.assertIn(l_pg, r_ctx_pages, f"{gid}: {r_pg}->{l_pg} failed")

            # Evidence integrity check
            for ch in exp_l["all_evidence_chunks"]:
                self.assertTrue(ch.get("chunk_id"))
                self.assertTrue(ch.get("page_numbers"))
                self.assertIn("extraction_provenance", ch)

    def test_d42c_separate_tables_not_expanded_across_pages(self):
        unlinked_pages = [151, 152, 156, 157, 158, 161, 250]
        with database.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    database._CHUNK_WITH_DOC_SELECT
                    + "\nWHERE c.document_id = %s AND c.content_type = 'table' AND c.page_numbers && %s;",
                    ("fe89016601a8cee2", unlinked_pages),
                )
                rows = cur.fetchall()
                cols = [d[0] for d in cur.description]
        table_chunks = database._rows_to_chunk_dicts(rows, cols)
        self.assertTrue(table_chunks)
        for ch in table_chunks:
            pg = ch["page_numbers"][0]
            exp = search.expand_retrieved_context([ch])
            ctx_pages = {p for c in exp["context_chunks"] for p in (c.get("page_numbers") or [])}
            self.assertNotIn(pg + 1, ctx_pages, f"Unlinked table on page {pg} expanded to {pg + 1}")

    def test_d42c_duplicate_prevention_and_no_relationship_fallback(self):
        ch_196 = self._fetch_pg_chunk_by_id("chk_56980137275d2401")
        ch_197 = self._fetch_pg_chunk_by_id("chk_fc480a1a74d87c98")
        exp = search.expand_retrieved_context([ch_196, ch_197])
        all_ids = [c["chunk_id"] for c in exp["all_evidence_chunks"]]
        self.assertEqual(len(all_ids), len(set(all_ids)), "Duplicate chunks found in expanded context")

        # Chunk without continued_table_group_id retains standard expansion
        no_rel = {
            "chunk_id": "chk_no_rel_1",
            "parent_id": "p_1",
            "document_id": "doc_x",
            "content_type": "table",
            "chunk_type": "table_full",
            "content": "Table without continuation",
            "page_numbers": [5],
            "relationships": {"table_index": 0},
        }
        exp_no_rel = search.expand_retrieved_context([no_rel], context_chunks_override=[])
        self.assertEqual(exp_no_rel["context_chunks"], [])
        self.assertEqual([c["chunk_id"] for c in exp_no_rel["all_evidence_chunks"]], ["chk_no_rel_1"])


if __name__ == "__main__":
    unittest.main()
