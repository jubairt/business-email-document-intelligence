"""Phase 2 tests: PG-FAISS reconciliation, de-hardcoding, error handling, upload limits, and 5-domain synthetic E2E."""

from email.message import EmailMessage
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import answer
import chunker
import config
import document_processor
import email_processor
import main
import region_assessor
import search


def _build_eml(subject, sender, body, attachment_name, attachment_bytes, maintype, subtype):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = "records@example.com"
    msg["Date"] = "Mon, 29 Dec 2026 09:00:00 +0000"
    msg["Message-ID"] = f"<{abs(hash(subject))}@example.com>"
    msg.set_content(body)
    msg.add_attachment(attachment_bytes, maintype=maintype, subtype=subtype, filename=attachment_name)
    return msg.as_bytes()


class TestPhase2Reconciliation(unittest.TestCase):
    def test_pending_sync_marker_lifecycle_and_restart_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            vec_dir = Path(td) / "vec"
            # Initially clean
            h0 = main.get_faiss_sync_health(vector_index_dir=vec_dir)
            self.assertFalse(h0["sync_pending"])

            # Simulate PG commit followed by FAISS sync failure
            main._record_faiss_sync_pending(vec_dir, ["doc_a", "doc_b"])
            with patch("main.search.sync_faiss_index", side_effect=RuntimeError("disk full")):
                r_fail = main.reconcile_pending_faiss_sync(vector_index_dir=vec_dir)
            self.assertFalse(r_fail["reconciled"])
            self.assertEqual(r_fail["status"], "FAILED")
            self.assertTrue(r_fail["health"]["sync_pending"])
            self.assertEqual(r_fail["health"]["attempts"], 1)
            self.assertEqual(r_fail["health"]["document_ids"], ["doc_a", "doc_b"])
            self.assertIn("disk full", r_fail["health"]["last_error"])

            # Simulate restart + idempotent successful reconciliation
            with patch(
                "main.search.sync_faiss_index",
                return_value={"added_chunks": 2, "total_indexed_chunks": 2, "total_indexed_vectors": 2},
            ) as mock_sync:
                r_ok = main.reconcile_pending_faiss_sync(vector_index_dir=vec_dir)
                r_noop = main.reconcile_pending_faiss_sync(vector_index_dir=vec_dir)
            self.assertTrue(r_ok["reconciled"])
            self.assertEqual(r_ok["status"], "SYNCED")
            self.assertFalse(r_ok["health"]["sync_pending"])
            self.assertEqual(r_noop["status"], "UP_TO_DATE")
            self.assertEqual(mock_sync.call_count, 1)


class TestPhase2GeneralisationAndErrorHandling(unittest.TestCase):
    def test_document_specific_tokens_removed_from_region_assessor(self):
        self.assertFalse(region_assessor._is_chart_or_axis_token("003-"))
        self.assertFalse(region_assessor._is_chart_or_axis_token("200abc"))
        self.assertTrue(region_assessor._is_chart_or_axis_token("Revenue"))
        self.assertTrue(region_assessor._is_chart_or_axis_token("2024-25"))

    def test_answer_consolidated_check_has_no_departmental_group(self):
        src = Path(answer.__file__).read_text(encoding="utf-8")
        self.assertNotIn('"departmental group"', src.lower())

    def test_document_processor_has_logger_and_no_hardcoded_stage9_pages(self):
        self.assertTrue(hasattr(document_processor, "logger"))
        src = Path(document_processor.__file__).read_text(encoding="utf-8")
        self.assertNotIn("[109, 111, 112, 113, 169, 174, 183, 235]", src)
        self.assertIn("--consolidation-config", src)

    def test_upload_limits_and_streamlit_config(self):
        cfg_path = Path(main.__file__).resolve().parent / ".streamlit" / "config.toml"
        self.assertTrue(cfg_path.is_file())
        cfg_text = cfg_path.read_text(encoding="utf-8")
        self.assertIn("maxUploadSize = 100", cfg_text)

        # Boundary: limit + 1 rejected before disk write
        over = main.process_uploaded_email_bytes("big.eml", b"x" * 1025, max_eml_bytes=1024)
        self.assertFalse(over["success"])
        self.assertEqual(over["status"], "FAILED")

    def test_narrowed_error_handlers_do_not_crash_on_malformed_inputs(self):
        self.assertIsNone(search._parse_date_bounds("not-a-date-at-all"))
        self.assertIsNone(search._extract_source_date_info({"source_references": {"date": "99/99/9999"}}))
        redacted = config.sanitize_connection_error("error with supersecret", "postgresql://u:supersecret@h:5432/db")
        self.assertNotIn("supersecret", redacted)


class TestPhase2FiveDomainSyntheticE2E(unittest.TestCase):
    """Verify intake -> extraction -> chunking -> evidence bundle across 5 non-HMT domains."""

    SCENARIOS = [
        (
            "HR Employee Records",
            "hr_roster.csv",
            b"EmployeeID,Department,Role,AnnualSalaryUSD\nE-101,Engineering,Senior Dev,142000\nE-102,People Ops,Manager,98500\n",
            "text",
            "csv",
            "142000",
        ),
        (
            "Legal Service Agreement",
            "msa_clauses.txt",
            b"MASTER SERVICES AGREEMENT\nSection 4.2 Liability Cap: USD 2,500,000 per contract year.\nSection 7.1 Renewal: 12 months auto-renewal with 60 days written notice.\n",
            "text",
            "plain",
            "2,500,000",
        ),
        (
            "Procurement Purchase Order",
            "po_8841.md",
            b"# Purchase Order PO-8841\n\n| Item | Qty | Unit Price (EUR) | Total (EUR) |\n|---|---|---|---|\n| Industrial Sensor | 40 | 215.50 | 8,620.00 |\n| Calibration Kit | 5 | 490.00 | 2,450.00 |\n",
            "text",
            "markdown",
            "8,620.00",
        ),
        (
            "Education Consultancy Tuition",
            "tuition_schedule.csv",
            b"University,Program,TuitionGBP,DepositGBP\nNorthbridge Univ,MSc Data Science,24500,4000\nRiverstone College,MBA,31200,5000\n",
            "text",
            "csv",
            "24500",
        ),
        (
            "Business Operations SLA Report",
            "ops_sla_q4.txt",
            b"Q4 OPERATIONS SLA SUMMARY\nAverage Ticket Resolution: 4.2 hours\nUptime Achieved: 99.94%\nSLA Credits Issued: USD 1,250.00\n",
            "text",
            "plain",
            "99.94%",
        ),
    ]

    def test_five_domains_extract_chunk_and_bundle_cleanly(self):
        for subject, att_name, att_bytes, maintype, subtype, expected_val in self.SCENARIOS:
            with self.subTest(domain=subject):
                with tempfile.TemporaryDirectory() as td:
                    td_path = Path(td)
                    eml_path = td_path / "incoming.eml"
                    eml_path.write_bytes(
                        _build_eml(
                            subject=subject,
                            sender="ops@example.org",
                            body=f"Please review the attached {subject} file.",
                            attachment_name=att_name,
                            attachment_bytes=att_bytes,
                            maintype=maintype,
                            subtype=subtype,
                        )
                    )
                    eml_out = email_processor.process_eml(eml_path, output_dir=td_path / "att")
                    self.assertTrue(eml_out["success"], msg=f"{subject} errors={eml_out['errors']}")
                    self.assertEqual(len(eml_out["attachments"]), 1)
                    att = eml_out["attachments"][0]

                    ext = document_processor.extract_document_units(
                        att["saved_path"],
                        file_format=att["file_format"],
                        original_filename=att["original_filename"],
                        file_sha256=att["sha256"],
                    )
                    self.assertTrue(ext["success"], msg=f"{subject} ext={ext}")
                    unit_records = ext.get("unit_records") or []
                    self.assertGreaterEqual(len(unit_records), 1)

                    chunks = []
                    for unit in unit_records:
                        pg_chunks, _ex, _exc = chunker.chunk_single_page(unit)
                        for ch in pg_chunks:
                            ch.setdefault("original_filename", att["original_filename"])
                        chunks.extend(pg_chunks)
                    self.assertGreaterEqual(len(chunks), 1)
                    joined = "\n".join(c.get("content", "") for c in chunks)
                    self.assertIn(expected_val, joined)

                    bundle = answer.prepare_evidence_bundle(chunks)
                    self.assertIn(expected_val, bundle["evidence_prompt_text"])
                    self.assertEqual(bundle["evidence_prompt_text"].count("<<<EVIDENCE_CONTENT>>>"), len(bundle["included_chunks"]))


if __name__ == "__main__":
    unittest.main()
