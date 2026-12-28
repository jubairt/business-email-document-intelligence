import subprocess
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

import email_processor
import security


class TestEmlAndSecurity(unittest.TestCase):
    def test_eml_plain_and_html_bodies_and_sha256(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            msg = EmailMessage()
            msg["Subject"] = "Quarterly Update"
            msg["From"] = "sender@example.invalid"
            msg["To"] = "team@example.invalid"
            msg.set_content("Plain body text.")
            msg.add_alternative("<p>HTML body text.</p>", subtype="html")
            eml_p = td_p / "valid.eml"
            eml_p.write_bytes(msg.as_bytes())

            res = email_processor.process_eml(eml_p, output_dir=td_p / "out")
            self.assertTrue(res["success"])
            self.assertEqual(res["processing_outcome"], email_processor.OUTCOME_COMPLETE_SUCCESS)
            self.assertIn("Plain body text.", res["body"]["plain_text"])
            self.assertIn("HTML body text.", res["body"]["html"])
            self.assertEqual(len(res["eml_sha256"]), 64)

    def test_eml_unicode_duplicate_traversal_empty_and_oversized(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            msg = EmailMessage()
            msg["Subject"] = "Mixed Attachments"
            msg["From"] = "a@example.invalid"
            msg.set_content("Body.")
            msg.add_attachment(b"File one", maintype="text", subtype="plain", filename="résumé.txt")
            msg.add_attachment(b"File two", maintype="text", subtype="plain", filename="résumé.txt")
            msg.add_attachment(b"Traversal", maintype="text", subtype="plain", filename="../../safe.txt")
            msg.add_attachment(b"", maintype="text", subtype="plain", filename="empty.txt")
            msg.add_attachment(b"X" * 100, maintype="text", subtype="plain", filename="too_big.txt")
            msg.add_attachment(b"MZ\x90\x00", maintype="application", subtype="octet-stream", filename="evil.exe")
            eml_p = td_p / "mixed.eml"
            eml_p.write_bytes(msg.as_bytes())

            res = email_processor.process_eml(eml_p, output_dir=td_p / "out", max_attachment_bytes=50)
            self.assertTrue(res["success"])
            self.assertEqual(res["processing_outcome"], email_processor.OUTCOME_PARTIAL_SUCCESS)
            self.assertEqual(len(res["attachments"]), 3)
            saved_names = [a["saved_filename"] for a in res["attachments"]]
            self.assertEqual(len(set(saved_names)), 3)
            for a in res["attachments"]:
                self.assertNotIn("..", a["saved_filename"])
                self.assertTrue(Path(a["saved_path"]).is_file())
            self.assertEqual(len(res["unsupported_attachments"]), 3)

    def test_eml_malformed_and_missing_headers(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            missing = email_processor.process_eml(td_p / "missing.eml", output_dir=td_p)
            self.assertFalse(missing["success"])
            self.assertEqual(missing["processing_outcome"], email_processor.OUTCOME_TOTAL_FAILURE)

            mal_p = td_p / "no_headers.eml"
            mal_p.write_bytes(b"Not an email header block")
            mal = email_processor.process_eml(mal_p, output_dir=td_p)
            self.assertFalse(mal["success"])
            self.assertEqual(mal["processing_outcome"], email_processor.OUTCOME_TOTAL_FAILURE)

    def test_security_fail_closed_cases(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            f = td_p / "sample.txt"
            f.write_text("hello", encoding="utf-8")

            # Missing Defender
            r1 = security.scan_file(f, defender_path=td_p / "no_defender.exe")
            self.assertFalse(r1["safe_to_process"])
            self.assertEqual(r1["status"], security.STATUS_SCAN_FAILED)

            # Invalid timeout
            fake = td_p / "MpCmdRun.exe"
            fake.write_bytes(b"")
            r2 = security.scan_file(f, defender_path=fake, timeout_seconds=0)
            self.assertFalse(r2["safe_to_process"])
            self.assertEqual(r2["status"], security.STATUS_SCAN_FAILED)

            # Mocked threat, clean, timeout, unknown exit
            with mock.patch("security.subprocess.run") as m_run:
                m_run.return_value = mock.Mock(returncode=2, stdout="Threat detected", stderr="")
                self.assertEqual(security.scan_file(f, defender_path=fake)["status"], security.STATUS_THREAT_DETECTED)
                m_run.return_value = mock.Mock(returncode=99, stdout="Ambiguous", stderr="")
                self.assertEqual(security.scan_file(f, defender_path=fake)["status"], security.STATUS_INCONCLUSIVE)
                m_run.return_value = mock.Mock(returncode=0, stdout="Scan finished.\nfound no threats.", stderr="")
                self.assertTrue(security.scan_file(f, defender_path=fake)["safe_to_process"])
                m_run.side_effect = subprocess.TimeoutExpired(cmd="MpCmdRun.exe", timeout=5)
                self.assertEqual(security.scan_file(f, defender_path=fake, timeout_seconds=5)["status"], security.STATUS_SCAN_FAILED)
