"""Regression fixture and completeness audit tests for PDF page 56 (printed page 55)
and generic vector-shape / bullet-marker extraction.
"""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import cv2
import numpy as np

import answer
import database
import diagram_extractor


class TestPage56CompletenessAudit(unittest.TestCase):
    def test_generic_polygonal_banner_and_aligned_bullets(self):
        """Synthetic test: detects a blue chamfered banner and 3 aligned green bullet dots
        while rejecting isolated stray dots."""
        with tempfile.TemporaryDirectory() as td:
            img_p = Path(td) / "synthetic_divider.png"
            img = np.full((800, 600, 3), 255, dtype=np.uint8)
            # Blue chamfered pentagon banner
            poly = np.array([[40, 40], [40, 220], [400, 220], [460, 160], [460, 40]], dtype=np.int32)
            cv2.fillPoly(img, [poly], (180, 90, 20))
            # 3 aligned circular green bullet dots at x=120
            for cy in (320, 380, 440):
                cv2.circle(img, (120, cy), 6, (40, 160, 40), -1)
            # 1 isolated stray dot at (510, 620) — must be rejected
            cv2.circle(img, (510, 620), 5, (40, 160, 40), -1)
            cv2.imwrite(str(img_p), img)

            res = diagram_extractor.detect_vector_shapes_and_bullets(img_p)
            self.assertEqual(len(res["polygonal_banners"]), 1)
            self.assertEqual(res["polygonal_banners"][0]["shape_type"], "polygon_banner")
            self.assertEqual(res["polygonal_banners"][0]["vertex_count"], 5)
            self.assertEqual(len(res["bullet_markers"]), 3)
            self.assertTrue(all(abs(b["cx"] - 120.0) <= 2.0 for b in res["bullet_markers"]))

    def test_page56_postgresql_faiss_and_asset_traceability(self):
        canon_p = Path("data/canonical_dataset/pages/page_056.json")
        chunks_p = Path("data/chunks/pages/page_056_chunks.json")
        if not (canon_p.is_file() and chunks_p.is_file()):
            self.skipTest("page_056 fixture files not present")

        canon = json.loads(canon_p.read_text(encoding="utf-8"))
        chunks_f = json.loads(chunks_p.read_text(encoding="utf-8"))

        # Check rendered PNG SHA-256
        sel = canon["source_selection"]
        png_sha = hashlib.sha256(Path(sel["canonical_image_path"]).read_bytes()).hexdigest()
        self.assertEqual(png_sha, sel["canonical_image_sha256"])

        # Check both embedded image assets & Vision descriptions
        emb = canon.get("embedded_images") or []
        self.assertEqual(len(emb), 2)
        for asset in emb:
            fp = Path(asset["file_path"])
            self.assertTrue(fp.is_file())
            self.assertEqual(hashlib.sha256(fp.read_bytes()).hexdigest(), asset["sha256"])
            self.assertEqual(asset["pdf_page_position"], 56)
            self.assertEqual(asset["printed_page_number"], "55")
            va = asset.get("vision_analysis") or {}
            self.assertTrue(va.get("concise_description"))
            self.assertTrue(va.get("observed_facts"))
            self.assertTrue(va.get("uncertain_details"))

        # Check PostgreSQL parity
        try:
            conn = database.get_connection()
        except Exception as exc:
            self.skipTest(f"PostgreSQL unavailable: {exc}")
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT chunk_id, content_type, chunk_type, page_numbers,
                           source_references, source_element_ids, content, relationships
                    FROM chunks
                    WHERE 56 = ANY(page_numbers)
                    ORDER BY chunk_id;
                    """
                )
                cols = [d[0] for d in cur.description]
                pg_rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        finally:
            conn.close()

        self.assertEqual(len(pg_rows), 5)
        cj_by_id = {c["chunk_id"]: c for c in chunks_f["chunks"]}
        self.assertEqual(set(cj_by_id.keys()), {r["chunk_id"] for r in pg_rows})

        text_rows = [r for r in pg_rows if r["content_type"] == "text"]
        vis_rows = [r for r in pg_rows if r["content_type"] == "visual"]
        self.assertEqual(len(text_rows), 4)
        self.assertEqual(len(vis_rows), 1)

        # Zero duplicate source_element_ids across page 56
        all_eids = [e for r in pg_rows for e in (r["source_element_ids"] or [])]
        self.assertEqual(len(all_eids), len(set(all_eids)))

        # Exactly 8 bullet lines across the 4 text_section chunks
        bullets = [
            ln.strip()
            for r in text_rows
            for ln in r["content"].splitlines()
            if ln.strip().startswith("- ")
        ]
        self.assertEqual(len(bullets), 8)

        # Every chunk preserves separate PDF page 56 and printed page 55
        for r in pg_rows:
            sr = r["source_references"] or {}
            self.assertEqual(sr.get("pdf_page_position"), 56)
            self.assertEqual(sr.get("printed_page_number"), "55")
            cit = answer.format_source_citation({**r, "original_filename": "Financial.pdf"})
            self.assertIn("page 55 (PDF page 56)", cit)

        # Visual chunk has zero fabricated connectors, 1 polygonal banner, 8 aligned bullets, 2 assets
        vis = vis_rows[0]
        self.assertEqual((vis["relationships"] or {}).get("connectors") or [], [])
        vs = (vis["source_references"] or {}).get("vector_shapes") or {}
        self.assertEqual(len(vs.get("polygonal_banners") or []), 1)
        self.assertEqual(vs["polygonal_banners"][0]["vertex_count"], 5)
        self.assertEqual(len(vs.get("bullet_markers") or []), 8)
        self.assertEqual(len((vis["source_references"] or {}).get("embedded_images") or []), 2)

        # Confirm all 5 chunks are indexed in FAISS mapping JSON
        map_path = next(Path("data/vector_index").glob("*.json"), None)
        if map_path and map_path.is_file():
            mp = json.loads(map_path.read_text(encoding="utf-8"))
            indexed = mp.get("chunks") or {}
            for r in pg_rows:
                self.assertIn(r["chunk_id"], indexed)

        # Verify semantic_structure separates 3 report sections from 5 geometric containers
        sem = (vis["source_references"] or {}).get("semantic_structure") or {}
        self.assertEqual(sem.get("pdf_page_position"), 56)
        self.assertEqual(sem.get("printed_page_number"), "55")
        sem_secs = sem.get("semantic_sections") or []
        self.assertEqual(len(sem_secs), 3)
        self.assertEqual([s["bullet_count"] for s in sem_secs], [3, 3, 2])
        self.assertEqual(len(sem.get("bullet_marker_associations") or []), 8)
        # All 5 geometric containers explicitly classified (1 foreground panel + 4 photo texture regions)
        geo_cls = sem.get("geometric_containers_classification") or []
        self.assertEqual(len(geo_cls), 5)
        self.assertEqual(sum(1 for g in geo_cls if g["geometric_role"] == "foreground_text_panel"), 1)
        self.assertEqual(sum(1 for g in geo_cls if g["geometric_role"] == "photo_texture_region"), 4)
        # Canonical JSON and PostgreSQL semantic_structure match identically
        self.assertEqual(sem, canon.get("semantic_structure"))


if __name__ == "__main__":
    unittest.main()
