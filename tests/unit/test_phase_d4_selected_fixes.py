import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import chunker
import database
import document_processor
import region_assessor


REPO_ROOT = Path(__file__).resolve().parents[2]


class TestPhaseD4SelectedFixes(unittest.TestCase):
    def test_d3_04_readme_and_gitignore(self):
        readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        for expected in (
            "matrix_geometry.py",
            "1_Page_Level_Validation.py",
            "validation_dashboard_helpers.py",
            "tests/",
            "ENABLE_RUNTIME_VISION",
        ):
            self.assertIn(expected, readme_text, f"README.md missing {expected}")

        gitignore_lines = [
            ln.strip()
            for ln in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        self.assertEqual(
            len(gitignore_lines),
            len(set(gitignore_lines)),
            f"Duplicate entries remain in .gitignore: {gitignore_lines}",
        )

    def test_d3_05_tokenizer_fallback_logs_warning(self):
        buf = io.StringIO()
        with patch.object(chunker, "_TOKENIZER_CACHE", None):
            with patch("builtins.__import__", side_effect=ImportError("mock missing tokenizers")):
                with redirect_stdout(buf):
                    tok = chunker._get_offline_wordpiece_tokenizer()
        self.assertIsNone(tok)
        self.assertIn("Warning:", buf.getvalue())

    def test_d3_06_no_financial_pdf_dependency_in_general_modules(self):
        from tests import stage_validators

        self.assertIsNone(region_assessor.DEFAULT_PDF_PATH)

        stage6_res = stage_validators.run_stage6_safety_tests(pdf_path=None)
        self.assertTrue(stage6_res.get("skipped"))

        for rel_path in ("region_assessor.py", "document_processor.py", "security.py"):
            src = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
            self.assertNotIn('"Financial.pdf"', src, f'{rel_path} still references "Financial.pdf"')
            self.assertNotIn("'Financial.pdf'", src, f"{rel_path} still references 'Financial.pdf'")

    def test_d3_07_cross_page_table_links_and_non_links(self):
        target_pages = [
            21, 22, 24, 25, 86, 87, 94, 95,
            151, 152, 153, 156, 157, 158, 159, 161, 162,
            196, 197, 200, 201, 220, 221, 250, 251,
        ]
        with database.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT page_numbers, relationships
                    FROM chunks
                    WHERE document_id = %s
                      AND page_numbers && %s
                    """,
                    ("fe89016601a8cee2", target_pages),
                )
                rows = cur.fetchall()

        self.assertTrue(rows, "Expected Financial.pdf chunks in PostgreSQL")

        ctbl_ids_by_page = {}
        cont_links = set()
        for page_nums, rel in rows:
            if isinstance(rel, str):
                rel = json.loads(rel)
            if not isinstance(rel, dict) or not page_nums:
                continue
            pg = int(page_nums[0])
            ctbl = rel.get("continued_table_group_id")
            if ctbl:
                ctbl_ids_by_page.setdefault(pg, set()).add(ctbl)
            to_pg = rel.get("continued_table_to_page")
            if to_pg is not None:
                cont_links.add((pg, int(to_pg)))

        expected_pairs = [
            (21, 22, "ctbl_021_022_risk"),
            (24, 25, "ctbl_024_025_risk"),
            (86, 87, "ctbl_086_087_pension"),
            (94, 95, "ctbl_094_095_sev"),
            (196, 197, "ctbl_196_197_iuk"),
            (200, 201, "tblgrp_aafdfc5ddd6869e1"),
            (220, 221, "ctbl_220_221_outturn"),
        ]
        for p1, p2, ctbl_id in expected_pairs:
            self.assertIn(ctbl_id, ctbl_ids_by_page.get(p1, set()))
            self.assertIn(ctbl_id, ctbl_ids_by_page.get(p2, set()))

        non_linked_pairs = [
            (151, 152),
            (152, 153),
            (156, 157),
            (157, 158),
            (158, 159),
            (161, 162),
            (250, 251),
        ]
        for p1, p2 in non_linked_pairs:
            self.assertNotIn((p1, p2), cont_links, f"Separate tables {p1}-{p2} must not be linked")
            shared = ctbl_ids_by_page.get(p1, set()) & ctbl_ids_by_page.get(p2, set())
            self.assertFalse(shared, f"Separate tables {p1}-{p2} share continued_table_group_id {shared}")


if __name__ == "__main__":
    unittest.main()
