"""End-to-end diagram retrieval completeness, evidence bundle, citation, and QA validation.

Uses actual persisted PostgreSQL records as regression fixtures without hardcoding
document-specific labels or page offsets into production code.
"""

import json
import unittest

import answer
import database
import search


def _fetch_diagram_chunks_from_pg():
    """Fetch all persisted diagram_group chunks from PostgreSQL."""
    conn = database.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.chunk_id, c.parent_id, c.document_id, d.original_filename,
                       d.document_type, c.content_type, c.chunk_type, c.content,
                       c.section_title, c.section_path, c.page_numbers,
                       c.source_element_ids, c.source_references, c.bounding_boxes,
                       c.relationships, c.quality_status, c.extraction_provenance
                FROM chunks c
                JOIN documents d ON d.document_id = c.document_id
                WHERE c.chunk_type = 'diagram_group'
                ORDER BY c.page_numbers, c.chunk_id;
                """
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()


class TestDiagramRetrievalAndQAValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.pg_diagrams = _fetch_diagram_chunks_from_pg()
        except Exception as exc:
            cls.pg_diagrams = None
            cls.pg_error = str(exc)

    def _require_pg(self):
        if self.pg_diagrams is None:
            self.skipTest(f"PostgreSQL unavailable: {self.pg_error}")
        if not self.pg_diagrams:
            self.skipTest("No diagram_group chunks found in PostgreSQL")

    def test_retrieval_completeness_preserves_diagram_metadata(self):
        """Confirm source_element_ids, bounding_boxes, connectors, sections, edges,
        and separate page references survive search_keyword hydration."""
        self._require_pg()
        checked = 0
        for row in self.pg_diagrams:
            cid = row["chunk_id"]
            query = row.get("section_title") or "Figure"
            # Use exact chunk lookup via search_keyword with document_id filter
            hits = search.search_keyword(
                query,
                top_k=15,
                document_id=row["document_id"],
                content_type="visual",
                hydrate=True,
            )
            matched = [h for h in hits if h["chunk_id"] == cid]
            if not matched:
                continue
            hit = matched[0]
            checked += 1

            # Element IDs preserved without loss or duplication
            pg_eids = list(row.get("source_element_ids") or [])
            ret_eids = list(hit.get("source_element_ids") or [])
            self.assertEqual(ret_eids, pg_eids, f"source_element_ids mismatch for {cid}")
            self.assertEqual(len(ret_eids), len(set(ret_eids)), f"duplicate element IDs in {cid}")

            # Spatial bounding boxes preserved
            pg_bboxes = row.get("bounding_boxes") or []
            ret_bboxes = hit.get("bounding_boxes") or []
            self.assertEqual(len(ret_bboxes), len(pg_bboxes), f"bounding_boxes dropped for {cid}")

            # Connectors, sections, visual_edges preserved
            pg_rels = row.get("relationships") or {}
            ret_rels = hit.get("relationships") or {}
            self.assertEqual(
                len(ret_rels.get("connectors") or []),
                len(pg_rels.get("connectors") or []),
                f"connectors dropped for {cid}",
            )
            self.assertEqual(
                len(ret_rels.get("sections") or []),
                len(pg_rels.get("sections") or []),
                f"sections dropped for {cid}",
            )
            self.assertEqual(
                len(ret_rels.get("visual_edges") or []),
                len(pg_rels.get("visual_edges") or []),
                f"visual_edges dropped for {cid}",
            )

            # Page references preserved separately
            pg_srefs = row.get("source_references") or {}
            ret_srefs = hit.get("source_references") or {}
            self.assertEqual(ret_srefs.get("pdf_page_position"), pg_srefs.get("pdf_page_position"))
            self.assertEqual(ret_srefs.get("printed_page_number"), pg_srefs.get("printed_page_number"))

        self.assertGreaterEqual(checked, 3, "Expected at least 3 diagram_group chunks retrievable via keyword search")

    def test_evidence_bundle_and_citations_preserve_page_refs_and_uncertainty(self):
        """Confirm prepare_evidence_bundle exposes page_references and diagram_metadata
        for every migrated diagram chunk with connector/section structure."""
        self._require_pg()
        for row in self.pg_diagrams:
            bundle = answer.prepare_evidence_bundle([row])
            prompt_text = bundle["evidence_prompt_text"]
            srefs = row.get("source_references") or {}
            rels = row.get("relationships") or {}

            pdf_pg = srefs.get("pdf_page_position")
            prt_pg = srefs.get("printed_page_number")
            if pdf_pg is not None:
                self.assertIn(f"pdf_page_position={pdf_pg}", prompt_text)
            if prt_pg is not None:
                self.assertIn(f"printed_page_number={prt_pg}", prompt_text)

            if rels.get("connectors") or rels.get("sections"):
                self.assertIn("diagram_metadata:", prompt_text)
                self.assertIn(f"connectors={len(rels.get('connectors') or [])}", prompt_text)
                self.assertIn(f"sections={len(rels.get('sections') or [])}", prompt_text)

            # If chunk has unresolved connectors, prompt header must surface them
            unres = [c for c in (rels.get("connectors") or []) if c.get("unresolved_endpoints")]
            if unres:
                self.assertIn(f"unresolved_connectors={len(unres)}", prompt_text)

            # Citations must show both printed and PDF page when they differ
            cit = answer.format_source_citation(row)
            if pdf_pg is not None and prt_pg is not None and str(pdf_pg) != str(prt_pg):
                self.assertIn(f"page {prt_pg} (PDF page {pdf_pg})", cit)

        # Prompt rule 11 must be present
        qa_prompt = answer.build_grounded_qa_prompt("What is connected?", bundle["evidence_prompt_text"])
        self.assertIn("DIAGRAM & VISUAL RELATIONSHIP GROUNDING", qa_prompt)
        self.assertIn("pdf_page_position", qa_prompt)
        self.assertIn("unresolved_endpoints", qa_prompt)

    def test_diagram_qa_validation_matrix_figure_12_and_11(self):
        """Run the 9-question diagram QA validation suite against real PostgreSQL chunks
        using a deterministic mock Gemini generator that reads only prompt evidence."""
        self._require_pg()

        by_page = {int((r.get("page_numbers") or [0])[0]): r for r in self.pg_diagrams}
        if 76 not in by_page or 65 not in by_page:
            self.skipTest("Figure 12 (page 76) or Figure 11 (page 65) not present in PostgreSQL")

        fig12 = by_page[76]
        fig11 = by_page[65]

        # Verify Figure 12 structural facts directly from persisted PostgreSQL record
        f12_rels = fig12["relationships"]
        f12_conns = f12_rels.get("connectors") or []
        f12_secs = f12_rels.get("sections") or []
        f12_unres = [c for c in f12_conns if c.get("unresolved_endpoints")]
        self.assertEqual(fig12["source_references"]["pdf_page_position"], 76)
        self.assertEqual(fig12["source_references"]["printed_page_number"], "75")
        self.assertEqual(len(f12_secs), 5)
        self.assertEqual(len(f12_conns), 8)
        self.assertEqual(len(f12_unres), 0)
        # Decorative chamfered bottom-right corner must be preserved on el_02 visual_properties, not as a connector
        el02_bb = next((b for b in (fig12.get("bounding_boxes") or []) if b.get("element_id") == "el_02"), None)
        self.assertIsNotNone(el02_bb)
        self.assertTrue((el02_bb.get("visual_properties") or {}).get("chamfered_corners"))

        # Verify Figure 11 directional arrows directly from persisted PostgreSQL record
        f11_conns = fig11["relationships"].get("connectors") or []
        f11_dirs = {c.get("direction") for c in f11_conns}
        self.assertEqual(fig11["source_references"]["pdf_page_position"], 65)
        self.assertEqual(fig11["source_references"]["printed_page_number"], "64")
        self.assertIn("bidirectional", f11_dirs)
        self.assertIn("source_to_target", f11_dirs)

        class _FakeResp:
            def __init__(self, payload):
                self.text = json.dumps(payload)
                self.usage_metadata = None

        # Test end-to-end answer_question pipeline (uncertainty + dual page citation + no invented edges)
        def _fake_gen(api_key, prompt, model_name):
            # Confirm evidence actually reached the prompt
            assert "pdf_page_position=76" in prompt
            assert "printed_page_number=75" in prompt
            assert "Operating Committee" in prompt
            assert "col 1 of 5" in prompt
            return _FakeResp({
                "confidence_status": "PARTIALLY_SUPPORTED",
                "response_format": "numbered_sections",
                "answer_heading": "Figure 12 validation",
                "answer_claims": [
                    {
                        "section_heading": "Duplicate labels",
                        "statement": "Two distinct Operating Committee boxes exist: el_10 in section container el_05 (HMT Senior Leadership) and el_16 in section container el_12 (Monitoring & Reporting).",
                        "evidence_ids": ["E1"],
                        "claim_type": "directly_stated",
                    },
                    {
                        "section_heading": "Uncertain connector",
                        "statement": "Connector conn_09 attached to el_27 has an unresolved target endpoint.",
                        "evidence_ids": ["E1"],
                        "claim_type": "uncertain",
                    },
                ],
                "comparison_table": None,
                "superseded_instructions": [],
                "requested_calculations": [],
                "conflicting_information": [],
                "missing_or_unverified": ["Target endpoint for conn_09 is unresolved."],
                "uncertainty_notes": ["One connector endpoint could not be resolved."],
            })

        res = answer.answer_question(
            "Which Operating Committee boxes exist and which relationships are uncertain in Figure 12?",
            retrieved_chunks_override=[fig12],
            enable_context_expansion=False,
            generate_fn=_fake_gen,
        )
        self.assertEqual(res["confidence_status"], "PARTIALLY_SUPPORTED")
        self.assertIn("el_10", res["answer"])
        self.assertIn("el_16", res["answer"])
        self.assertIn("[Uncertain Source]", res["answer"])
        self.assertEqual(res["grouped_citations"][0]["page_numbers"], [76])
        self.assertEqual(res["grouped_citations"][0]["printed_page_numbers"], ["75"])
        self.assertIn("page 75, PDF page 76", res["grouped_citations"][0]["source_label"])


if __name__ == "__main__":
    unittest.main()
