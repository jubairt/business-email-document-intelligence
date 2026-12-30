"""Phase 5 tests: centralised FAISS write lock, direct multi-process sync, and source-to-extraction conservation."""

import multiprocessing
from pathlib import Path
import shutil
import tempfile
import threading
import unittest

import docx
import faiss
import numpy as np
import openpyxl

import conservation_checker
import document_processor
import search


def _mp_hold_index_lock(lock_path_str, acquired_evt):
    with search.cross_process_file_lock(Path(lock_path_str), timeout_seconds=10.0):
        acquired_evt.set()
        threading.Event().wait(30.0)


def _mp_direct_sync_times_out_when_locked(vec_dir_str, result_queue):
    try:
        search.sync_faiss_index(
            vector_index_dir=Path(vec_dir_str),
            chunks_override=[],
            lock_timeout_seconds=0.4,
        )
        result_queue.put("UNEXPECTED_SUCCESS")
    except TimeoutError:
        result_queue.put("TIMEOUT_BLOCKED")
    except Exception as exc:
        result_queue.put(f"ERROR:{type(exc).__name__}:{exc}")


class TestPhase5CentralisedFaissLock(unittest.TestCase):
    def test_reentrant_lock_same_thread_does_not_deadlock(self):
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / search.FAISS_INDEX_LOCK_FILENAME
            with search.cross_process_file_lock(lp, timeout_seconds=2.0):
                with search.cross_process_file_lock(lp, timeout_seconds=2.0):
                    entered_twice = True
            self.assertTrue(entered_twice)

    def test_direct_sync_faiss_index_blocked_by_other_process_holding_lock(self):
        with tempfile.TemporaryDirectory() as td:
            vec_dir = Path(td) / "vec"
            vec_dir.mkdir(parents=True)
            lp = vec_dir / search.FAISS_INDEX_LOCK_FILENAME
            acq = multiprocessing.Event()
            holder = multiprocessing.Process(target=_mp_hold_index_lock, args=(str(lp), acq))
            holder.start()
            try:
                self.assertTrue(acq.wait(timeout=30.0))
                q = multiprocessing.Queue()
                syncer = multiprocessing.Process(target=_mp_direct_sync_times_out_when_locked, args=(str(vec_dir), q))
                syncer.start()
                syncer.join(timeout=30.0)
                try:
                    self.assertEqual(syncer.exitcode, 0)
                    outcome = q.get(timeout=5.0)
                    self.assertEqual(outcome, "TIMEOUT_BLOCKED")
                finally:
                    if syncer.is_alive():
                        syncer.terminate()
                        syncer.join(timeout=5.0)
            finally:
                if holder.is_alive():
                    holder.terminate()
                    holder.join(timeout=5.0)

    def test_backup_recovery_supports_previous_valid_dirname(self):
        with tempfile.TemporaryDirectory() as td:
            live = Path(td) / "live"
            backup = live / search.PREVIOUS_BACKUP_DIRNAME
            live.mkdir(parents=True)
            backup.mkdir(parents=True)
            dim = 4
            idx = faiss.IndexIDMap2(faiss.IndexFlatIP(dim))
            idx.add_with_ids(np.array([[1.0, 0.0, 0.0, 0.0]], dtype="float32"), np.array([1], dtype="int64"))
            faiss.write_index(idx, str(backup / search.FAISS_INDEX_FILENAME))
            (backup / search.MAPPING_FILENAME).write_text(
                '{"embedding_dimension":4,"next_vector_id":2,"chunks":{"c1":{"chunk_id":"c1","vector_ids":[1],"content_sha256":"x","total_windows":1}},"vectors":{"1":{"chunk_id":"c1","window_index":0}}}',
                encoding="utf-8",
            )
            (backup / search.MANIFEST_FILENAME).write_text(
                '{"embedding_dimension":4,"total_indexed_chunks":1,"total_indexed_vectors":1}',
                encoding="utf-8",
            )
            shutil.copy2(backup / search.FAISS_INDEX_FILENAME, live / search.FAISS_INDEX_FILENAME)
            rec = search.recover_index_from_backup_if_incomplete(live, expected_dim=dim)
            self.assertTrue(rec["recovered"])
            self.assertEqual(rec["status"], "RECOVERED_FROM_BACKUP")


class TestPhase5ConservationChecker(unittest.TestCase):
    def test_pdf_numeric_normalization_exact_vs_normalized_vs_missing(self):
        src = "Budget $1,250.00 Variance (500) Growth 12.5% Missing 9999"
        unit = {"raw_markdown": "Budget 1250 Variance -500 Growth 12.5%"}
        res = conservation_checker.check_pdf_page_conservation(src, unit)
        self.assertEqual(res["status"], "REVIEW_NEEDED")
        self.assertEqual(res["numeric"]["exact_match_count"], 1)  # 12.5%
        self.assertEqual(res["numeric"]["normalized_match_count"], 2)  # $1,250.00 & (500)
        self.assertEqual(res["numeric"]["unexplained_mismatch_count"], 1)  # 9999
        self.assertIn("9999", res["numeric"]["unexplained_mismatches"])

    def test_scanned_pdf_page_marked_not_applicable(self):
        res = conservation_checker.check_pdf_page_conservation("", {"raw_markdown": "OCR text"})
        self.assertEqual(res["status"], "NOT_APPLICABLE")

    def test_csv_conservation_pass_and_detects_dropped_row(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sample.csv"
            p.write_text("Item,Qty,Price\nWidget,10,5.50\nGadget,3,12.00\n", encoding="utf-8")
            ext = document_processor.extract_document_units(p, "csv", original_filename="sample.csv")
            ok_res = conservation_checker.check_csv_conservation(p, ext["unit_records"])
            self.assertEqual(ok_res["status"], "PASS")
            self.assertEqual(ok_res["source_rows"], 3)
            self.assertEqual(ok_res["source_cells"], 9)

            bad_res = conservation_checker.check_csv_conservation(p, [{"tables_data": [{"headers": ["Item"], "rows": [["Widget"]]}]}])
            self.assertEqual(bad_res["status"], "REVIEW_NEEDED")

    def test_xlsx_conservation_matches_extracted_units(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sample.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Budget"
            ws.append(["Category", "AmountUSD"])
            ws.append(["Travel", 4200])
            ws.append(["Cloud", 18500])
            wb.save(str(p))
            wb.close()
            ext = document_processor.extract_document_units(p, "xlsx", original_filename="sample.xlsx")
            res = conservation_checker.check_xlsx_conservation(p, ext["unit_records"])
            self.assertEqual(res["status"], "PASS")
            self.assertEqual(res["source_rows"], 3)
            self.assertEqual(res["source_cells"], 6)

    def test_docx_conservation_matches_extracted_units(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sample.docx"
            d = docx.Document()
            d.add_paragraph("Contract total is EUR 45,000 for 2026.")
            tbl = d.add_table(rows=2, cols=2)
            tbl.cell(0, 0).text = "Phase"
            tbl.cell(0, 1).text = "Fee"
            tbl.cell(1, 0).text = "Phase 1"
            tbl.cell(1, 1).text = "EUR 45,000"
            d.save(str(p))
            ext = document_processor.extract_document_units(p, "docx", original_filename="sample.docx")
            res = conservation_checker.check_docx_conservation(p, ext["unit_records"])
            self.assertEqual(res["status"], "PASS")
            self.assertEqual(res["source_paragraphs"], 1)
            self.assertEqual(res["source_rows"], 2)
            self.assertEqual(res["source_cells"], 4)


if __name__ == "__main__":
    unittest.main()
