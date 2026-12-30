"""Phase 4 adversarial multi-process concurrency, lost-wakeup, and crash recovery tests."""

from concurrent.futures import ThreadPoolExecutor
import json
import multiprocessing
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

import numpy as np
import faiss

import main
import search


def _mp_record_worker(vec_dir_str, doc_ids):
    """Separate OS process appending document IDs to the shared pending marker."""
    for did in doc_ids:
        main._record_faiss_sync_pending(Path(vec_dir_str), [did])


def _mp_hold_lock_forever(lock_path_str, acquired_evt):
    """Separate OS process holding cross-process lock until killed."""
    with main.cross_process_file_lock(Path(lock_path_str), timeout_seconds=10.0):
        acquired_evt.set()
        threading.Event().wait(30.0)


def _mp_reconcile_worker(vec_dir_str, result_queue):
    """Separate OS process attempting reconciliation."""
    with patch("main.search.sync_faiss_index", return_value={"added_chunks": 1}):
        res = main.reconcile_pending_faiss_sync(vector_index_dir=Path(vec_dir_str), lock_timeout_seconds=10.0)
        result_queue.put(res["status"])


class TestPhase4ConcurrencyAndRecovery(unittest.TestCase):
    def test_01_new_doc_committed_during_reconciliation_is_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            vec_dir = Path(td) / "vec"
            main._record_faiss_sync_pending(vec_dir, ["doc_1"])

            started = threading.Event()
            proceed = threading.Event()

            def _slow_sync(**_kwargs):
                started.set()
                proceed.wait(timeout=5.0)
                return {"added_chunks": 1}

            def _reconcile():
                with patch("main.search.sync_faiss_index", side_effect=_slow_sync):
                    return main.reconcile_pending_faiss_sync(vector_index_dir=vec_dir)

            with ThreadPoolExecutor(max_workers=2) as pool:
                fut = pool.submit(_reconcile)
                self.assertTrue(started.wait(timeout=5.0))
                main._record_faiss_sync_pending(vec_dir, ["doc_2"])
                proceed.set()
                res = fut.result(timeout=10.0)

            self.assertEqual(res["status"], "PARTIAL_NEWER_PENDING")
            self.assertFalse(res["marker_cleared"])
            health = main.get_faiss_sync_health(vector_index_dir=vec_dir)
            self.assertTrue(health["sync_pending"])
            self.assertIn("doc_2", health["document_ids"])
            self.assertGreaterEqual(health["generation"], 2)

    def test_02_two_processes_updating_pending_marker_no_lost_ids(self):
        with tempfile.TemporaryDirectory() as td:
            vec_dir = Path(td) / "vec"
            p1_ids = [f"p1_doc_{i}" for i in range(15)]
            p2_ids = [f"p2_doc_{i}" for i in range(15)]
            p1 = multiprocessing.Process(target=_mp_record_worker, args=(str(vec_dir), p1_ids))
            p2 = multiprocessing.Process(target=_mp_record_worker, args=(str(vec_dir), p2_ids))
            p1.start()
            p2.start()
            p1.join(timeout=90)
            p2.join(timeout=90)
            try:
                self.assertEqual(p1.exitcode, 0)
                self.assertEqual(p2.exitcode, 0)
            finally:
                for proc in (p1, p2):
                    if proc.is_alive():
                        proc.terminate()
                        proc.join(timeout=5)
            health = main.get_faiss_sync_health(vector_index_dir=vec_dir)
            self.assertTrue(health["sync_pending"])
            self.assertEqual(set(health["document_ids"]), set(p1_ids + p2_ids))
            self.assertEqual(health["generation"], 30)
            # Zero leftover temp files
            self.assertEqual(list(vec_dir.glob("*.tmp")), [])

    def test_03_two_processes_attempting_reconciliation_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            vec_dir = Path(td) / "vec"
            main._record_faiss_sync_pending(vec_dir, ["doc_shared"])
            q = multiprocessing.Queue()
            p1 = multiprocessing.Process(target=_mp_reconcile_worker, args=(str(vec_dir), q))
            p2 = multiprocessing.Process(target=_mp_reconcile_worker, args=(str(vec_dir), q))
            p1.start()
            p2.start()
            p1.join(timeout=90)
            p2.join(timeout=90)
            try:
                self.assertEqual(p1.exitcode, 0)
                self.assertEqual(p2.exitcode, 0)
            finally:
                for proc in (p1, p2):
                    if proc.is_alive():
                        proc.terminate()
                        proc.join(timeout=5)
            statuses = [q.get(timeout=5), q.get(timeout=5)]
            self.assertTrue(all(s in ("SYNCED", "UP_TO_DATE") for s in statuses))
            self.assertFalse(main.get_faiss_sync_health(vector_index_dir=vec_dir)["sync_pending"])

    def test_04_process_killed_while_holding_lock_releases_automatically(self):
        with tempfile.TemporaryDirectory() as td:
            lock_path = Path(td) / ".faiss_index_write.lock"
            acq = multiprocessing.Event()
            proc = multiprocessing.Process(target=_mp_hold_lock_forever, args=(str(lock_path), acq))
            proc.start()
            try:
                self.assertTrue(acq.wait(timeout=90.0))
                # While child holds lock, parent times out quickly
                with self.assertRaises(TimeoutError):
                    with main.cross_process_file_lock(lock_path, timeout_seconds=0.3):
                        pass
                # Kill child forcefully; OS kernel must release lock
                proc.terminate()
                proc.join(timeout=10.0)
            finally:
                if proc.is_alive():
                    proc.terminate()
                    proc.join(timeout=5.0)
            with main.cross_process_file_lock(lock_path, timeout_seconds=5.0):
                acquired_after_kill = True
            self.assertTrue(acquired_after_kill)

    def test_05_interrupted_marker_temp_file_preserves_live_marker(self):
        with tempfile.TemporaryDirectory() as td:
            vec_dir = Path(td) / "vec"
            main._record_faiss_sync_pending(vec_dir, ["doc_live"])
            (vec_dir / ".faiss_sync_pending.json.99999.deadbeef.tmp").write_text("{partial", encoding="utf-8")
            health = main.get_faiss_sync_health(vector_index_dir=vec_dir)
            self.assertTrue(health["sync_pending"])
            self.assertEqual(health["document_ids"], ["doc_live"])

    def test_06_incomplete_index_publication_recovers_from_backup(self):
        with tempfile.TemporaryDirectory() as td:
            live = Path(td) / "live"
            backup = live / "backup"
            live.mkdir(parents=True)
            backup.mkdir(parents=True)
            # Build a valid minimal 4-dim index in backup
            dim = 4
            idx = faiss.IndexIDMap2(faiss.IndexFlatIP(dim))
            vec = np.array([[1.0, 0.0, 0.0, 0.0]], dtype="float32")
            idx.add_with_ids(vec, np.array([1], dtype="int64"))
            faiss.write_index(idx, str(backup / search.FAISS_INDEX_FILENAME))
            mapping = {
                "embedding_dimension": dim,
                "next_vector_id": 2,
                "chunks": {"chk_1": {"chunk_id": "chk_1", "vector_ids": [1], "content_sha256": "abc", "total_windows": 1}},
                "vectors": {"1": {"chunk_id": "chk_1", "window_index": 0}},
            }
            manifest = {
                "embedding_dimension": dim,
                "total_indexed_chunks": 1,
                "total_indexed_vectors": 1,
            }
            (backup / search.MAPPING_FILENAME).write_text(json.dumps(mapping), encoding="utf-8")
            (backup / search.MANIFEST_FILENAME).write_text(json.dumps(manifest), encoding="utf-8")
            # Simulate torn live index: valid index + missing manifest
            shutil.copy2(backup / search.FAISS_INDEX_FILENAME, live / search.FAISS_INDEX_FILENAME)
            shutil.copy2(backup / search.MAPPING_FILENAME, live / search.MAPPING_FILENAME)

            rec = search.recover_index_from_backup_if_incomplete(live, expected_dim=dim)
            self.assertTrue(rec["recovered"])
            self.assertEqual(rec["status"], "RECOVERED_FROM_BACKUP")
            ok, _reason, _ = search.verify_index_directory(live, expected_dim=dim)
            self.assertTrue(ok)

    def test_07_corrupted_marker_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            vec_dir = Path(td) / "vec"
            vec_dir.mkdir(parents=True)
            (vec_dir / main.FAISS_SYNC_PENDING_FILENAME).write_text("{broken", encoding="utf-8")
            self.assertTrue(main.get_faiss_sync_health(vector_index_dir=vec_dir)["sync_pending"])
            with patch("main.search.sync_faiss_index", return_value={"added_chunks": 0}):
                res = main.reconcile_pending_faiss_sync(vector_index_dir=vec_dir)
            self.assertEqual(res["status"], "SYNCED")
            self.assertFalse(main.get_faiss_sync_health(vector_index_dir=vec_dir)["sync_pending"])

    def test_08_multiple_pending_doc_ids_and_09_repeated_reconcile(self):
        with tempfile.TemporaryDirectory() as td:
            vec_dir = Path(td) / "vec"
            main._record_faiss_sync_pending(vec_dir, ["d3", "d1"])
            main._record_faiss_sync_pending(vec_dir, ["d2", "d1"])
            self.assertEqual(main.get_faiss_sync_health(vector_index_dir=vec_dir)["document_ids"], ["d1", "d2", "d3"])
            with patch("main.search.sync_faiss_index", return_value={"added_chunks": 3}) as mock_sync:
                r1 = main.reconcile_pending_faiss_sync(vector_index_dir=vec_dir)
                r2 = main.reconcile_pending_faiss_sync(vector_index_dir=vec_dir)
            self.assertEqual(r1["status"], "SYNCED")
            self.assertEqual(r2["status"], "UP_TO_DATE")
            self.assertEqual(mock_sync.call_count, 1)

    def test_10_incomplete_index_without_backup_reports_clearly(self):
        with tempfile.TemporaryDirectory() as td:
            live = Path(td) / "live_no_backup"
            live.mkdir(parents=True)
            (live / search.FAISS_INDEX_FILENAME).write_bytes(b"corrupt")
            rec = search.recover_index_from_backup_if_incomplete(live, expected_dim=4)
            self.assertFalse(rec["recovered"])
            self.assertEqual(rec["status"], "NO_VALID_BACKUP")

    def test_11_stale_generation_clear_refused(self):
        with tempfile.TemporaryDirectory() as td:
            vec_dir = Path(td) / "vec"
            p1 = main._record_faiss_sync_pending(vec_dir, ["doc_old"])
            p2 = main._record_faiss_sync_pending(vec_dir, ["doc_new"])
            self.assertGreater(p2["generation"], p1["generation"])
            cleared, health = main._clear_faiss_sync_pending(vec_dir, expected_generation=p1["generation"])
            self.assertFalse(cleared)
            self.assertTrue(health["sync_pending"])
            self.assertEqual(health["document_ids"], ["doc_new", "doc_old"])


if __name__ == "__main__":
    unittest.main()
