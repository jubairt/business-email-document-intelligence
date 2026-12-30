# FAISS Crash Consistency Report

**Date:** 2026-12-29

## Current Publication Mechanism (`search.py:570-595`)

1. Writes `chunks.faiss`, `faiss_mapping.json`, and `index_manifest.json` into a unique `staging` directory.
2. Runs `verify_index_directory(staging, expected_dim)`.
3. Copies current live files to `backup_tmp` and swaps into `backup/` via `os.replace()`.
4. Sequentially executes 3 `os.replace()` calls to replace the 3 live files.
5. Invalidates in-process cache.

## Evaluation: 3 Sequential `os.replace()` vs Generation-Pointer Directory

- **Residual Risk:** A hard OS crash or power loss strictly between file 1 and file 3 leaves a torn live directory (new index + old manifest).
- **Mitigation Added in Phase 4:** `search.recover_index_from_backup_if_incomplete(target_dir, expected_dim)` detects any torn live directory via `verify_index_directory()`, verifies `backup/`, and restores all 3 files cleanly (tested by `test_06` and `test_10`).
- **Why a full generation-pointer directory redesign was deferred:** Switching to `generations/gen_XXXX/` + atomic `current.json` pointer requires changing every reader, writer, validator, and the existing production directory layout (`chunks.faiss` directly under `data/vector_index/`). Given the single-node Windows desktop deployment, backup-based recovery + cross-process locking delivers high safety without risking production layout churn.

## Verdict: **PARTIAL**

Well-protected against application errors and recoverable from interrupted publication when `backup/` is valid; true single-pointer atomic multi-file switching remains a future enhancement.
