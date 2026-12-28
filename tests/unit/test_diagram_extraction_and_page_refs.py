import json
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

import answer
import chunker
import database
import diagram_extractor


def _draw_synthetic_diagram(out_path: Path):
    """Create a synthetic multi-section diagram with:
    - Outer diagram boundary
    - Two nested section containers with red banners
    - Two separate boxes with identical text ("Review Board")
    - Vertical connector passing behind a section banner
    - Shared bus junction (1-to-2)
    - Dangling/unresolved connector endpoint
    - Printed page number 'iv' in footer on PDF page position 6
    """
    img = np.full((900, 800, 3), 255, dtype=np.uint8)
    # Outer diagram boundary
    cv2.rectangle(img, (40, 40), (760, 800), (60, 60, 180), 2)

    # Section 1 container (light tint) + red banner
    cv2.rectangle(img, (70, 90), (730, 360), (242, 240, 248), -1)
    cv2.rectangle(img, (70, 90), (730, 360), (80, 80, 180), 2)
    cv2.rectangle(img, (250, 70), (550, 115), (40, 40, 180), -1)  # Banner 1

    # Top box A and bottom-row boxes B, C (C has duplicate text "Review Board")
    cv2.rectangle(img, (300, 140), (500, 195), (255, 255, 255), -1)
    cv2.rectangle(img, (300, 140), (500, 195), (60, 60, 180), 2)

    cv2.rectangle(img, (130, 260), (310, 320), (255, 255, 255), -1)
    cv2.rectangle(img, (130, 260), (310, 320), (60, 60, 180), 2)

    cv2.rectangle(img, (490, 260), (670, 320), (255, 255, 255), -1)
    cv2.rectangle(img, (490, 260), (670, 320), (60, 60, 180), 2)

    # Shared bus from Box A (x=400, y=195) down to y=228, across to x=220..580, down to B & C
    cv2.line(img, (400, 195), (400, 228), (40, 40, 40), 2)
    cv2.line(img, (220, 228), (580, 228), (40, 40, 40), 2)
    cv2.line(img, (220, 228), (220, 260), (40, 40, 40), 2)
    cv2.line(img, (580, 228), (580, 260), (40, 40, 40), 2)

    # Section 2 container + red banner
    cv2.rectangle(img, (70, 440), (730, 740), (242, 240, 248), -1)
    cv2.rectangle(img, (70, 440), (730, 740), (80, 80, 180), 2)
    cv2.rectangle(img, (250, 420), (550, 465), (40, 40, 180), -1)  # Banner 2

    # Box D inside Section 2 (also named "Review Board")
    cv2.rectangle(img, (490, 520), (670, 580), (255, 255, 255), -1)
    cv2.rectangle(img, (490, 520), (670, 580), (60, 60, 180), 2)

    # Vertical line from Box C (x=580, y=320) passing behind Banner 2 (x=580 is outside banner 250..550,
    # wait: let's make Banner 2 wider so it DOES cross behind Banner 2!)
    cv2.rectangle(img, (180, 420), (630, 465), (40, 40, 180), -1)  # Wide Banner 2
    cv2.line(img, (580, 320), (580, 420), (40, 40, 40), 2)
    cv2.line(img, (580, 465), (580, 520), (40, 40, 40), 2)

    # Unconnected Box E (stacked below Box B with NO connector!)
    cv2.rectangle(img, (130, 520), (310, 580), (255, 255, 255), -1)
    cv2.rectangle(img, (130, 520), (310, 580), (60, 60, 180), 2)

    # Dangling connector from Box D bottom (x=580, y=580..650) with no target box
    cv2.line(img, (580, 580), (580, 650), (40, 40, 40), 2)

    cv2.imwrite(str(out_path), img)

    ocr_items = [
        {"text": "Section One", "x0": 320, "y0": 80, "x1": 480, "y1": 105},
        {"text": "Top Council", "x0": 330, "y0": 155, "x1": 470, "y1": 180},
        {"text": "Audit Panel", "x0": 150, "y0": 275, "x1": 290, "y1": 305},
        {"text": "Review Board", "x0": 510, "y0": 275, "x1": 650, "y1": 305},
        {"text": "Section Two", "x0": 320, "y0": 430, "x1": 480, "y1": 455},
        {"text": "Independent Unit", "x0": 145, "y0": 535, "x1": 295, "y1": 565},
        {"text": "Review Board", "x0": 510, "y0": 535, "x1": 650, "y1": 565},
        {"text": "iv", "x0": 720, "y0": 855, "x1": 745, "y1": 875},
    ]
    return ocr_items


class TestDiagramExtractionAndPageRefs(unittest.TestCase):
    def test_page_numbering_conventions(self):
        # 1. Unnumbered cover page
        res_cover = diagram_extractor.extract_page_references(
            1, raw_text="Annual Report and Accounts 2024-25\nHM Treasury"
        )
        self.assertEqual(res_cover["pdf_page_position"], 1)
        self.assertIsNone(res_cover["printed_page_number"])
        self.assertEqual(res_cover["numbering_style"], "unnumbered")

        # 2. Roman-numeral front matter (PDF page 6, printed 'iv')
        res_roman = diagram_extractor.extract_page_references(
            6,
            ocr_items=[{"text": "iv", "x0": 700, "y0": 950, "x1": 730, "y1": 975}],
            page_width=800,
            page_height=1000,
        )
        self.assertEqual(res_roman["pdf_page_position"], 6)
        self.assertEqual(res_roman["printed_page_number"], "iv")
        self.assertEqual(res_roman["printed_page_number_int"], 4)
        self.assertEqual(res_roman["numbering_style"], "roman")
        self.assertEqual(res_roman["offset_from_pdf_position"], 2)

        # 3. Offset Arabic page number (PDF page 76, printed '75')
        res_arabic = diagram_extractor.extract_page_references(
            76,
            ocr_items=[{"text": "75", "x0": 1510, "y0": 2130, "x1": 1560, "y1": 2170}],
            page_width=1700,
            page_height=2200,
        )
        self.assertEqual(res_arabic["pdf_page_position"], 76)
        self.assertEqual(res_arabic["printed_page_number"], "75")
        self.assertEqual(res_arabic["offset_from_pdf_position"], 1)

    def test_synthetic_diagram_geometry_and_uncertainty(self):
        with tempfile.TemporaryDirectory() as td:
            img_p = Path(td) / "synthetic_diag.png"
            ocr_items = _draw_synthetic_diagram(img_p)
            res = diagram_extractor.analyze_diagram_image(
                img_p, ocr_items=ocr_items, pdf_page_position=6
            )

            elements = res["elements"]
            eids = [e["element_id"] for e in elements]
            self.assertEqual(len(eids), len(set(eids)), "Element IDs must be unique")

            # Duplicate text boxes preserved separately
            review_boards = [e for e in elements if e.get("exact_text") == "Review Board"]
            self.assertEqual(len(review_boards), 2)
            self.assertNotEqual(review_boards[0]["element_id"], review_boards[1]["element_id"])

            # Section containers and banners detected
            types = {e["element_type"] for e in elements}
            self.assertIn("section_container", types)
            self.assertIn("section_banner", types)
            self.assertIn("diagram_boundary", types)
            self.assertGreaterEqual(len(res["sections"]), 2)

            # Shared bus junction & banner-bridged connector & uncertain dangling connector
            conns = res["connectors"]
            self.assertTrue(any(c["connector_type"] == "shared_bus_junction" for c in conns))
            self.assertTrue(any(c["unresolved_endpoints"] == ["target"] for c in conns))

            # Independent Unit (unconnected box stacked below Audit Panel) must NOT be connected to Audit Panel
            indep_id = next(e["element_id"] for e in elements if e.get("exact_text") == "Independent Unit")
            audit_id = next(e["element_id"] for e in elements if e.get("exact_text") == "Audit Panel")
            non_contain_rels = [
                r for r in res["relationships"]
                if r["relationship_type"] not in ("contains", "uncertain")
            ]
            self.assertFalse(
                any(
                    {r.get("source_id"), r.get("target_id")} == {indep_id, audit_id}
                    for r in non_contain_rels
                ),
                "Must not infer connection from vertical stacking alone",
            )

            # Roman page reference preserved
            self.assertEqual(res["page_references"]["pdf_page_position"], 6)
            self.assertEqual(res["page_references"]["printed_page_number"], "iv")

    def test_chunking_referential_integrity_and_citations(self):
        with tempfile.TemporaryDirectory() as td:
            img_p = Path(td) / "synthetic_diag.png"
            ocr_items = _draw_synthetic_diagram(img_p)
            diag = diagram_extractor.analyze_diagram_image(
                img_p, ocr_items=ocr_items, pdf_page_position=6
            )
            canon_page = {
                "schema_version": "canonical_page_v1",
                "document_id": "doc_syn_01",
                "document_filename": "Synthetic.pdf",
                "physical_page_number": 6,
                "page_references": diag["page_references"],
                "source_selection": {
                    "source_stage": "test",
                    "canonical_image_path": str(img_p),
                    "image_dimensions_px": diag["image_dimensions_px"],
                    "coordinate_system": "rendered_page_pixels",
                },
                "quality_and_uncertainty": {"extraction_status": "COMPLETE"},
                "content": {"ocr_extracted_markdown": "", "structured_blocks": [], "local_tables": []},
                "gemini_reconstructions": [
                    {
                        "sidecar_id": "syn_r01",
                        "region_id": "P006_R01",
                        "expected_kind": "diagram",
                        "visual_elements": diag["elements"],
                        "connectors": diag["connectors"],
                        "relationships": diag["relationships"],
                        "sections": diag["sections"],
                        "alignment_groups": diag["alignment_groups"],
                        "tables": [],
                        "uncertain_items": [],
                    }
                ],
            }
            chunks_a = chunker.chunk_single_page(canon_page)[0]
            chunks_b = chunker.chunk_single_page(canon_page)[0]
            self.assertEqual([c["chunk_id"] for c in chunks_a], [c["chunk_id"] for c in chunks_b])
            self.assertEqual(len(chunks_a), 1)
            ch = chunks_a[0]
            ok, err = database.validate_chunk_record(ch)
            self.assertTrue(ok, err)
            self.assertEqual(ch["source_references"]["pdf_page_position"], 6)
            self.assertEqual(ch["source_references"]["printed_page_number"], "iv")
            self.assertTrue(ch["quality_status"]["has_unresolved_uncertainty"])

            # Citation preserves printed page 'iv' and PDF page 6 separately
            cit_str = answer.format_source_citation({**ch, "original_filename": "Synthetic.pdf"})
            self.assertIn("page iv (PDF page 6)", cit_str)

            # Broken referential integrity must fail validation
            bad_ch = json.loads(json.dumps(ch))
            bad_ch["relationships"]["visual_edges"].append({
                "source_id": "el_01",
                "target_id": "nonexistent_el_99",
                "relationship_type": "connected_to",
            })
            ok_bad, _ = database.validate_chunk_record(bad_ch)
            self.assertFalse(ok_bad)

    def test_figure_12_regression_if_present(self):
        p76_img = Path("data/rendered_pages/page_076.png")
        p76_ext = Path("data/extracted_pages/page_076.json")
        if not (p76_img.is_file() and p76_ext.is_file()):
            self.skipTest("Figure 12 fixture files not present in workspace")

        ext_data = json.loads(p76_ext.read_text(encoding="utf-8"))
        res = diagram_extractor.analyze_diagram_image(
            p76_img, ocr_items=ext_data.get("visual_items") or [], pdf_page_position=76
        )
        self.assertEqual(res["page_references"]["pdf_page_position"], 76)
        self.assertEqual(res["page_references"]["printed_page_number"], "75")

        el_by_id = {e["element_id"]: e for e in res["elements"]}
        op_comms = [e for e in res["elements"] if e.get("exact_text") == "Operating Committee"]
        self.assertEqual(len(op_comms), 2, "Must preserve both Operating Committee boxes")
        self.assertNotEqual(op_comms[0]["element_id"], op_comms[1]["element_id"])

        # Sub-Committee must connect to EMB, NOT directly to Audit and Risk Committee
        sub_id = next(e["element_id"] for e in res["elements"] if e.get("exact_text") == "Treasury Board (Sub-Committee)")
        arc_id = next(e["element_id"] for e in res["elements"] if e.get("exact_text") == "Audit and Risk Committee")
        emb_id = next(e["element_id"] for e in res["elements"] if e.get("exact_text") == "Executive Management Board")
        mon_id = next(e["element_id"] for e in res["elements"] if e.get("exact_text") == "Monitoring & Reporting")
        qrn_id = next(e["element_id"] for e in res["elements"] if "Quarterly risk note to HMT Boards" in (e.get("exact_text") or ""))

        conn_pairs = [
            (r.get("source_id"), r.get("target_id"))
            for r in res["relationships"]
            if r.get("relationship_type") in ("connected_to", "shared_junction_link")
        ]
        self.assertIn((sub_id, emb_id), conn_pairs)
        self.assertNotIn((sub_id, arc_id), conn_pairs)
        # EMB and upper Operating Committee connect to Quarterly risk note, NOT to Monitoring & Reporting banner
        self.assertIn((emb_id, qrn_id), conn_pairs)
        self.assertNotIn((emb_id, mon_id), conn_pairs)

        # Horizontal connectors with small hollow square markers must remain undirected horizontal_lines
        c_by_id = {c["connector_id"]: c for c in res["connectors"]}
        for cid, exp_src, exp_tgt in [("conn_03", "el_08", "el_09"), ("conn_04", "el_09", "el_10")]:
            c = c_by_id[cid]
            self.assertEqual(c["source_element_id"], exp_src)
            self.assertEqual(c["target_element_id"], exp_tgt)
            self.assertEqual(c["connector_type"], "horizontal_line")
            self.assertEqual(c["direction"], "undirected")
            self.assertEqual(c.get("arrowheads") or [], [])
            self.assertEqual(c.get("arrowhead_info"), "none")

    def test_hollow_square_markers_not_classified_as_arrowheads(self):
        with tempfile.TemporaryDirectory() as td:
            img_p = Path(td) / "square_markers.png"
            img = np.full((320, 720, 3), 255, dtype=np.uint8)
            # Three boxes in a row
            for x0, x1 in [(40, 190), (270, 440), (520, 680)]:
                cv2.rectangle(img, (x0, 100), (x1, 200), (40, 40, 160), 2)
            # Horizontal line Box1 <-> Box2 with thin hollow square endpoint marker on Box1 right edge
            cv2.line(img, (190, 150), (270, 150), (30, 30, 30), 2)
            cv2.rectangle(img, (191, 145), (200, 155), (255, 255, 255), -1)
            cv2.rectangle(img, (191, 145), (200, 155), (30, 30, 30), 1)
            # Genuine filled right-pointing arrowhead Box2 -> Box3
            cv2.line(img, (440, 150), (518, 150), (30, 30, 30), 2)
            tri = np.array([[518, 150], [506, 143], [506, 157]], dtype=np.int32)
            cv2.fillPoly(img, [tri], (30, 30, 30))
            cv2.imwrite(str(img_p), img)
            ocr_items = [
                {"text": "Left Box", "x0": 60, "y0": 140, "x1": 170, "y1": 160},
                {"text": "Mid Box", "x0": 295, "y0": 140, "x1": 415, "y1": 160},
                {"text": "Right Box", "x0": 540, "y0": 140, "x1": 660, "y1": 160},
            ]
            res = diagram_extractor.analyze_diagram_image(img_p, ocr_items=ocr_items, pdf_page_position=1)
            el_by_txt = {e["exact_text"]: e["element_id"] for e in res["elements"] if e.get("exact_text")}
            conns = res["connectors"]
            c12 = [c for c in conns if {c["source_element_id"], c["target_element_id"]} == {el_by_txt["Left Box"], el_by_txt["Mid Box"]}]
            self.assertEqual(len(c12), 1)
            self.assertEqual(c12[0]["connector_type"], "horizontal_line")
            self.assertEqual(c12[0]["direction"], "undirected")
            self.assertEqual(c12[0].get("arrowheads") or [], [])
            c23 = [c for c in conns if c["source_element_id"] == el_by_txt["Mid Box"] and c["target_element_id"] == el_by_txt["Right Box"]]
            self.assertEqual(len(c23), 1)
            self.assertEqual(c23[0]["connector_type"], "arrow")
            self.assertEqual(c23[0]["direction"], "source_to_target")
            self.assertTrue(any(a["orientation"] == "right" for a in c23[0].get("arrowheads") or []))

    def test_diagonal_curved_dashed_dotted_and_arrowheads(self):
        with tempfile.TemporaryDirectory() as td:
            img_p = Path(td) / "advanced_connectors.png"
            img = np.full((700, 900, 3), 255, dtype=np.uint8)

            def _box(x0, y0, x1, y1):
                cv2.rectangle(img, (x0, y0), (x1, y1), (40, 40, 160), 2)

            def _arrow_head(tip_x, tip_y, dx, dy):
                # Filled triangle pointing along (dx, dy) ending at (tip_x, tip_y)
                px, py = -dy, dx
                pts = np.array([
                    [int(tip_x), int(tip_y)],
                    [int(tip_x - dx * 12 + px * 7), int(tip_y - dy * 12 + py * 7)],
                    [int(tip_x - dx * 12 - px * 7), int(tip_y - dy * 12 - py * 7)],
                ], dtype=np.int32)
                cv2.fillPoly(img, [pts], (30, 30, 30))

            # Boxes: A(top-left), B(top-right), C(mid-left), D(mid-right), E(bot-left), F(bot-right)
            _box(50, 50, 210, 110)    # A
            _box(350, 50, 510, 110)   # B
            _box(650, 50, 820, 110)   # C
            _box(50, 250, 210, 310)   # D
            _box(350, 250, 510, 310)  # E
            _box(650, 250, 820, 310)  # F
            _box(350, 480, 510, 550)  # G

            # 1. Right-pointing horizontal arrow A -> B
            cv2.line(img, (210, 80), (348, 80), (30, 30, 30), 2)
            _arrow_head(348, 80, 1.0, 0.0)

            # 2. Bidirectional horizontal arrow B <-> C
            cv2.line(img, (512, 80), (648, 80), (30, 30, 30), 2)
            _arrow_head(512, 80, -1.0, 0.0)
            _arrow_head(648, 80, 1.0, 0.0)

            # 3. Left-pointing dashed arrow E -> D (at y=280)
            for x in range(214, 348, 12):
                cv2.line(img, (x, 280), (min(x + 6, 348), 280), (30, 30, 30), 2)
            _arrow_head(214, 280, -1.0, 0.0)

            # 4. Diagonal line A -> E (solid, no arrowhead)
            cv2.line(img, (180, 110), (380, 250), (30, 30, 30), 2)

            # 5. Curved arc from E(bottom) to G(top) bowing right
            arc_pts = []
            for t in np.linspace(0, 1, 30):
                ax = 430 + 70 * np.sin(np.pi * t)
                ay = 310 + 170 * t
                arc_pts.append([int(round(ax)), int(round(ay))])
            cv2.polylines(img, [np.array(arc_pts, dtype=np.int32)], False, (30, 30, 30), 2)

            # 6. Dotted vertical line F -> G (via diagonal/bent dots)
            for t in np.linspace(0.03, 0.97, 22):
                dx = int(round(735 - 225 * t))
                dy = int(round(310 + 205 * t))
                cv2.circle(img, (dx, dy), 2, (30, 30, 30), -1)

            cv2.imwrite(str(img_p), img)
            ocr_items = [
                {"text": "Box A", "x0": 90, "y0": 70, "x1": 170, "y1": 90},
                {"text": "Box B", "x0": 390, "y0": 70, "x1": 470, "y1": 90},
                {"text": "Box C", "x0": 690, "y0": 70, "x1": 780, "y1": 90},
                {"text": "Box D", "x0": 90, "y0": 270, "x1": 170, "y1": 290},
                {"text": "Box E", "x0": 390, "y0": 270, "x1": 470, "y1": 290},
                {"text": "Box F", "x0": 690, "y0": 270, "x1": 780, "y1": 290},
                {"text": "Box G", "x0": 390, "y0": 505, "x1": 470, "y1": 525},
            ]
            res = diagram_extractor.analyze_diagram_image(img_p, ocr_items=ocr_items, pdf_page_position=1)
            el_by_txt = {e["exact_text"]: e["element_id"] for e in res["elements"] if e.get("exact_text")}
            conns = res["connectors"]

            # Right arrow A -> B
            c_ab = [c for c in conns if c.get("source_element_id") == el_by_txt["Box A"] and c.get("target_element_id") == el_by_txt["Box B"]]
            self.assertTrue(c_ab and c_ab[0]["direction"] == "source_to_target")
            self.assertTrue(any(a["orientation"] == "right" for a in c_ab[0].get("arrowheads") or []))

            # Bidirectional arrow B <-> C
            c_bc = [c for c in conns if {c.get("source_element_id"), c.get("target_element_id")} == {el_by_txt["Box B"], el_by_txt["Box C"]}]
            self.assertTrue(c_bc and c_bc[0]["direction"] == "bidirectional")

            # Left dashed arrow E -> D
            c_ed = [c for c in conns if c.get("source_element_id") == el_by_txt["Box E"] and c.get("target_element_id") == el_by_txt["Box D"]]
            self.assertTrue(c_ed and c_ed[0]["direction"] == "source_to_target")
            self.assertEqual(c_ed[0].get("line_style"), "dashed")
            self.assertTrue(any(a["orientation"] == "left" for a in c_ed[0].get("arrowheads") or []))

            # Diagonal A <-> E (undirected)
            c_ae = [c for c in conns if {c.get("source_element_id"), c.get("target_element_id")} == {el_by_txt["Box A"], el_by_txt["Box E"]}]
            self.assertTrue(c_ae and c_ae[0]["connector_type"] == "diagonal_line" and c_ae[0]["direction"] == "undirected")

            # Curved E <-> G with waypoints
            c_eg = [c for c in conns if {c.get("source_element_id"), c.get("target_element_id")} == {el_by_txt["Box E"], el_by_txt["Box G"]}]
            self.assertTrue(c_eg and c_eg[0]["connector_type"] == "curved_line" and len(c_eg[0].get("waypoints") or []) >= 3)

            # Dotted F <-> G
            c_fg = [c for c in conns if {c.get("source_element_id"), c.get("target_element_id")} == {el_by_txt["Box F"], el_by_txt["Box G"]}]
            self.assertTrue(c_fg and c_fg[0].get("line_style") == "dotted")

    def test_figure_11_arrowheads_and_page_ref_if_present(self):
        p65_img = Path("data/rendered_pages/page_065.png")
        p65_ext = Path("data/extracted_pages/page_065.json")
        if not (p65_img.is_file() and p65_ext.is_file()):
            self.skipTest("Figure 11 fixture files not present in workspace")
        ext_data = json.loads(p65_ext.read_text(encoding="utf-8"))
        res = diagram_extractor.analyze_diagram_image(
            p65_img, ocr_items=ext_data.get("visual_items") or [], pdf_page_position=65
        )
        self.assertEqual(res["page_references"]["pdf_page_position"], 65)
        self.assertEqual(res["page_references"]["printed_page_number"], "64")
        dirs = {c["direction"] for c in res["connectors"]}
        self.assertIn("bidirectional", dirs)
        self.assertIn("source_to_target", dirs)

    def test_migration_checkpoint_recovery_and_idempotency(self):
        import migrate_historical_diagrams
        with tempfile.TemporaryDirectory() as td:
            cp_path = Path(td) / "ckpt.json"
            # Mock DB rows with 1 diagram_group + 1 chart_group, using page 76 if available
            if not Path("data/canonical_dataset/pages/page_076.json").is_file():
                self.skipTest("page_076 canonical fixture not present")

            fake_rows = [
                {
                    "document_id": "fe89016601a8cee2",
                    "original_filename": "Financial.pdf",
                    "chunk_id": "chk_4efe043cd0e80ce0",
                    "chunk_type": "diagram_group",
                    "page_numbers": [76],
                    "source_references": {},
                    "relationships": {},
                    "bbox_count": 0,
                },
                {
                    "document_id": "fe89016601a8cee2",
                    "original_filename": "Financial.pdf",
                    "chunk_id": "chk_chart_skip",
                    "chunk_type": "chart_group",
                    "page_numbers": [51],
                    "source_references": {},
                    "relationships": {},
                    "bbox_count": 0,
                },
            ]
            orig_find = migrate_historical_diagrams.find_historical_visual_chunks
            migrate_historical_diagrams.find_historical_visual_chunks = lambda env_path=None: fake_rows
            try:
                # Dry-run migrates 1 eligible diagram and skips 1 chart_group
                r_dry = migrate_historical_diagrams.migrate_historical_diagrams(
                    checkpoint_path=cp_path, dry_run=True
                )
                self.assertEqual(len(r_dry["migrated"]), 1)
                self.assertEqual(len(r_dry["skipped"]), 1)

                # Simulate checkpoint already recorded (recovery after interruption)
                migrate_historical_diagrams._save_checkpoint(
                    cp_path,
                    {"completed_keys": ["fe89016601a8cee2:p076:chk_4efe043cd0e80ce0"], "records": {}},
                )
                r_rec = migrate_historical_diagrams.migrate_historical_diagrams(
                    checkpoint_path=cp_path, dry_run=True
                )
                self.assertEqual(len(r_rec["migrated"]), 0)
                self.assertEqual(len(r_rec["skipped"]), 2)
            finally:
                migrate_historical_diagrams.find_historical_visual_chunks = orig_find


if __name__ == "__main__":
    unittest.main()
