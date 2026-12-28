import json
import tempfile
import types
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

import psycopg2
from fastapi.testclient import TestClient

import config
import database
import main
import search
import security
import validation_dashboard_helpers as vdh


TEST_DB_NAME = "document_intelligence_test_d2"


def _build_test_db_url():
    base_url = config.load_env_settings().get("database_url") or ""
    if not base_url or "/" not in base_url:
        return None
    return base_url.rsplit("/", 1)[0] + f"/{TEST_DB_NAME}"


class TestIsolatedPgFaissE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.td_p = Path(cls.td.name)
        cls.test_db_url = _build_test_db_url()
        if not cls.test_db_url:
            raise unittest.SkipTest("DATABASE_URL not configured for isolated PostgreSQL test.")

        cls.env_path = cls.td_p / ".env.test"
        cls.data_dir = cls.td_p / "data"
        cls.vec_dir = cls.td_p / "vector_index"
        cls.uploads_dir = cls.td_p / "uploads"
        cls.data_dir.mkdir(parents=True, exist_ok=True)
        cls.vec_dir.mkdir(parents=True, exist_ok=True)
        cls.uploads_dir.mkdir(parents=True, exist_ok=True)

        cls.env_path.write_text(
            f"DATABASE_URL={cls.test_db_url}\n"
            f"DATA_DIR={cls.data_dir}\n"
            "ENABLE_RUNTIME_VISION=false\n"
            "MAX_VISION_CALLS_PER_DOC=0\n",
            encoding="utf-8",
        )
        database.ensure_database_exists(env_path=cls.env_path)
        conn = database.get_connection(env_path=cls.env_path)
        try:
            database.initialize_schema(conn)
        finally:
            conn.close()

    @classmethod
    def tearDownClass(cls):
        try:
            admin_url = (config.load_env_settings().get("database_url") or "").rsplit("/", 1)[0] + "/postgres"
            conn = psycopg2.connect(admin_url)
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                    (TEST_DB_NAME,),
                )
                cur.execute(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}"')
            conn.close()
        except Exception:
            pass
        finally:
            cls.td.cleanup()

    def test_e2e_eml_to_pg_faiss_search_and_duplicate_skip(self):
        msg = EmailMessage()
        msg["Subject"] = "Isolated E2E Financial Memo"
        msg["From"] = "cfo@example.invalid"
        msg["To"] = "audit@example.invalid"
        msg.set_content("Please review the attached CSV revenue breakdown.")
        msg.add_attachment(
            b"Region,FY2025_Revenue\nNorth,48200\nSouth,31800\n",
            maintype="text",
            subtype="csv",
            filename="regional_sales.csv",
        )
        eml_p = self.td_p / "e2e.eml"
        eml_p.write_bytes(msg.as_bytes())

        def mock_clean_scan(fpath):
            return {
                "file_path": str(fpath),
                "sha256": security.calculate_sha256(fpath),
                "status": security.STATUS_CLEAN,
                "safe_to_process": True,
                "reason": "Mocked clean scan for isolated test",
            }

        res1 = main.process_email_file(
            eml_p,
            env_path=self.env_path,
            vector_index_dir=self.vec_dir,
            uploads_root=self.uploads_dir,
            scan_fn=mock_clean_scan,
        )
        self.assertTrue(res1["success"])
        self.assertGreater(len(res1["attachments"]), 0)
        self.assertGreater(res1["attachments"][0]["chunks_stored"], 0)

        # Duplicate ingestion should skip cleanly without duplicating chunks
        res2 = main.process_email_file(
            eml_p,
            env_path=self.env_path,
            vector_index_dir=self.vec_dir,
            uploads_root=self.uploads_dir,
            scan_fn=mock_clean_scan,
        )
        self.assertTrue(res2["success"])
        self.assertEqual(res2["status"], "DUPLICATE_SKIPPED")

        # Search in isolated FAISS & PostgreSQL
        search.invalidate_index_cache()
        hits = search.search_hybrid(
            "North regional_sales 48200",
            top_k=3,
            env_path=self.env_path,
            vector_index_dir=self.vec_dir,
        )
        self.assertGreater(len(hits), 0)
        self.assertTrue(any("48200" in h["content"] for h in hits))

    def test_db_connection_failure_handled_explicitly(self):
        bad_env = self.td_p / ".env.bad"
        bad_env.write_text("DATABASE_URL=postgresql://postgres:bad@127.0.0.1:59999/no_db\n", encoding="utf-8")
        with self.assertRaises(Exception):
            database.get_connection(env_path=bad_env)

    def test_fastapi_health_and_ask_endpoints(self):
        api = main.create_fastapi_app()
        client = TestClient(api)
        r_health = client.get("/health")
        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_health.json()["status"], "ok")

        with mock.patch("main.ask_question") as m_ask:
            m_ask.return_value = {"direct_answer": "Mocked ok", "confidence_status": "SUPPORTED"}
            r_ask = client.post("/ask", json={"question": "Test question?"})
            self.assertEqual(r_ask.status_code, 200)
            self.assertEqual(r_ask.json()["confidence_status"], "SUPPORTED")


if __name__ == "__main__":
    unittest.main()
