import importlib.util
import subprocess
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

import email_processor
import security


def _load_validation_page_module():
    p = Path(__file__).resolve().parents[2] / "pages" / "1_Page_Level_Validation.py"
    # Extract and compile only up to format_chunk_card_html or parse AST/exec helper safely without running Streamlit UI
    import ast
    src = p.read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn_node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "format_chunk_card_html")
    ns = {"html": __import__("html")}
    mod = ast.Module(body=[fn_node], type_ignores=[])
    exec(compile(mod, str(p), "exec"), ns)
    return ns["format_chunk_card_html"]


class TestPhaseD1Remediation(unittest.TestCase):
    def test_p0a_streamlit_chunk_card_escapes_xss_without_double_escaping(self):
        format_chunk_card_html = _load_validation_page_module()
        malicious_chunk = {
            "chunk_type": "<script>alert(1)</script>",
            "section_title": '<img src=x onerror="alert(1)"> & "Quotes\'',
            "page_numbers": [17],
            "quality_status": {"extraction_status": "<b>COMPLETE</b>"},
            "content": "Safe text & <script>evil()</script> 'test'",
        }
        rendered = format_chunk_card_html(malicious_chunk, 1, 17)
        self.assertNotIn("<script>", rendered)
        self.assertNotIn("<img ", rendered)
        self.assertNotIn("<b>COMPLETE</b>", rendered)
        self.assertIn("&lt;img src=x onerror=&quot;alert(1)&quot;&gt; &amp; &quot;Quotes&#x27;", rendered)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)
        self.assertNotIn("&amp;amp;", rendered)

    def test_p0b_defender_discovery_and_scan_cases(self):
        # 1. Discovery check (returns Path+version on Windows or (None, None))
        exe, ver = security.find_windows_defender()
        if exe is not None:
            self.assertTrue(Path(exe).is_file())

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            sample = td_p / "doc.txt"
            sample.write_text("clean content", encoding="utf-8")

            # 2. Missing Defender executable -> fail-closed
            res_missing = security.scan_file(sample, defender_path=td_p / "missing_MpCmdRun.exe")
            self.assertEqual(res_missing["status"], security.STATUS_SCAN_FAILED)
            self.assertFalse(res_missing["safe_to_process"])

            # Fake exe path so scan_file proceeds to subprocess.run
            fake_exe = td_p / "MpCmdRun.exe"
            fake_exe.write_bytes(b"")

            # 3. Clean scan (mocked subprocess)
            with mock.patch("security.subprocess.run") as m_run:
                m_run.return_value = mock.Mock(returncode=0, stdout="Scan finished.\nfound no threats.", stderr="")
                res_clean = security.scan_file(sample, defender_path=fake_exe)
                self.assertEqual(res_clean["status"], security.STATUS_CLEAN)
                self.assertTrue(res_clean["safe_to_process"])
                self.assertEqual(m_run.call_args.kwargs.get("shell"), False)

                # 4. Malware detection (mocked subprocess)
                m_run.return_value = mock.Mock(returncode=2, stdout="Threat detected: EICAR-Test-File", stderr="")
                res_threat = security.scan_file(sample, defender_path=fake_exe)
                self.assertEqual(res_threat["status"], security.STATUS_THREAT_DETECTED)
                self.assertFalse(res_threat["safe_to_process"])

                # 5. Unexpected exit code -> INCONCLUSIVE (blocked)
                m_run.return_value = mock.Mock(returncode=99, stdout="Done", stderr="")
                res_unk = security.scan_file(sample, defender_path=fake_exe)
                self.assertEqual(res_unk["status"], security.STATUS_INCONCLUSIVE)
                self.assertFalse(res_unk["safe_to_process"])

                # 6. Timeout -> SCAN_FAILED (blocked)
                m_run.side_effect = subprocess.TimeoutExpired(cmd="MpCmdRun.exe", timeout=5)
                res_to = security.scan_file(sample, defender_path=fake_exe, timeout_seconds=5)
                self.assertEqual(res_to["status"], security.STATUS_SCAN_FAILED)
                self.assertFalse(res_to["safe_to_process"])

                # 7. Subprocess launch failure -> SCAN_FAILED (blocked)
                m_run.side_effect = OSError("Access denied")
                res_os = security.scan_file(sample, defender_path=fake_exe)
                self.assertEqual(res_os["status"], security.STATUS_SCAN_FAILED)
                self.assertFalse(res_os["safe_to_process"])

            # 8. Invalid file path -> SCAN_FAILED (blocked)
            res_inv = security.scan_file(td_p / "does_not_exist.txt", defender_path=fake_exe)
            self.assertEqual(res_inv["status"], security.STATUS_SCAN_FAILED)
            self.assertFalse(res_inv["safe_to_process"])

    def test_p0c_eml_partial_complete_and_failure_outcomes(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)

            # 1. Two valid TXT + one empty TXT -> PARTIAL_SUCCESS, success=True, 2 attachments kept
            msg_partial = EmailMessage()
            msg_partial["Subject"] = "Partial Test"
            msg_partial["From"] = "a@example.invalid"
            msg_partial.set_content("Body text.")
            msg_partial.add_attachment(b"First valid", maintype="text", subtype="plain", filename="doc1.txt")
            msg_partial.add_attachment(b"Second valid", maintype="text", subtype="plain", filename="doc2.txt")
            msg_partial.add_attachment(b"", maintype="text", subtype="plain", filename="empty.txt")
            p_part = td_p / "partial.eml"
            p_part.write_bytes(msg_partial.as_bytes())
            r_part = email_processor.process_eml(p_part, output_dir=td_p / "out_part")
            self.assertTrue(r_part["success"])
            self.assertEqual(r_part["processing_outcome"], email_processor.OUTCOME_PARTIAL_SUCCESS)
            self.assertEqual(len(r_part["attachments"]), 2)
            self.assertEqual(len(r_part["unsupported_attachments"]), 1)
            self.assertIn("empty.txt", r_part["errors"][0])

            # 2. All attachments invalid (no body) -> TOTAL_FAILURE, success=False
            msg_all_bad = EmailMessage()
            msg_all_bad["Subject"] = "All Bad"
            msg_all_bad.add_attachment(b"MZ\x90\x00", maintype="application", subtype="octet-stream", filename="../../evil.exe")
            msg_all_bad.add_attachment(b"PK\x03\x04", maintype="application", subtype="vnd.ms-excel.sheet.macroEnabled.12", filename="bad.xlsm")
            p_bad = td_p / "all_bad.eml"
            p_bad.write_bytes(msg_all_bad.as_bytes())
            r_bad = email_processor.process_eml(p_bad, output_dir=td_p / "out_bad")
            self.assertFalse(r_bad["success"])
            self.assertEqual(r_bad["processing_outcome"], email_processor.OUTCOME_TOTAL_FAILURE)
            self.assertEqual(len(r_bad["attachments"]), 0)
            self.assertEqual(len(r_bad["unsupported_attachments"]), 2)

            # 3. Malformed EML (missing file / no headers) -> TOTAL_FAILURE
            p_mal = td_p / "malformed.eml"
            p_mal.write_bytes(b"not valid headers at all without colons")
            r_mal = email_processor.process_eml(p_mal, output_dir=td_p / "out_mal")
            self.assertFalse(r_mal["success"])
            self.assertEqual(r_mal["processing_outcome"], email_processor.OUTCOME_TOTAL_FAILURE)

            # 4. Multiple valid attachments + duplicate filenames -> COMPLETE_SUCCESS
            msg_ok = EmailMessage()
            msg_ok["Subject"] = "All Valid"
            msg_ok["From"] = "a@example.invalid"
            msg_ok.set_content("Body.")
            msg_ok.add_attachment(b"Content A", maintype="text", subtype="plain", filename="dup.txt")
            msg_ok.add_attachment(b"Content B", maintype="text", subtype="plain", filename="dup.txt")
            p_ok = td_p / "ok.eml"
            p_ok.write_bytes(msg_ok.as_bytes())
            r_ok = email_processor.process_eml(p_ok, output_dir=td_p / "out_ok")
            self.assertTrue(r_ok["success"])
            self.assertEqual(r_ok["processing_outcome"], email_processor.OUTCOME_COMPLETE_SUCCESS)
            self.assertEqual(len(r_ok["attachments"]), 2)
            self.assertNotEqual(r_ok["attachments"][0]["saved_filename"], r_ok["attachments"][1]["saved_filename"])
            self.assertNotEqual(r_ok["attachments"][0]["sha256"], r_ok["attachments"][1]["sha256"])


if __name__ == "__main__":
    unittest.main()
