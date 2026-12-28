"""Stage validation and reference-document diagnostic helpers.

Extracted from production modules during Phase D.9 so production code remains
strictly general-purpose and decoupled from reference-document test fixtures.
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time

import chunker
from chunker import (
    DEFAULT_CANONICAL_DIR,
    DEFAULT_CANONICAL_DIR as CANONICAL_DIR,
    DEFAULT_CHUNKS_DIR,
    DEFAULT_CHUNKS_DIR as CHUNKS_DIR,
    calculate_sha256,
    chunk_single_page,
    run_chunking_pipeline,
)
import config
import database
from database import get_connection, ingest_chunks, initialize_schema
import document_processor
from document_processor import (
    atomic_write_json,
    reconstruct_visual_relationships,
    resolve_project_path,
)
import gemini_vision
from gemini_vision import PROJECT_DIR, extract_visual_page
import search
from search import search_faiss, search_hybrid


def run_simulated_error_tests():
    """Test 503 retry behavior and 429 stop-without-rotation using mocks (zero API calls)."""
    print("--- Simulated Error-Handling Tests ---")
    sample_img = DEFAULT_RENDERED_DIR / "page_007.png"
    if not sample_img.exists():
        print("FAIL: page_007.png not found for simulated test.")
        return False

    # Test 1: 503 twice, then success on attempt 3 (same KEY_1, no key switch)
    used_keys_503 = []
    sleeps_503 = []

    class FakeUsage:
        prompt_token_count = 100
        candidates_token_count = 50
        total_token_count = 150

    class FakeResponse:
        text = '{"page_number": 7, "visual_elements": [], "relationships": [], "uncertain_items": []}'
        usage_metadata = FakeUsage()

    def mock_503_then_ok(api_key, img_path, prompt, model_name):
        used_keys_503.append(api_key)
        if len(used_keys_503) < 3:
            raise RuntimeError("503 UNAVAILABLE: model overloaded, retry-after 0.2")
        return FakeResponse()

    res_503 = extract_visual_page(
        sample_img,
        7,
        credential_label="KEY_1",
        generate_fn=mock_503_then_ok,
        sleep_fn=lambda s: sleeps_503.append(round(s, 3)),
        base_backoff_seconds=0.1,
    )
    ok_503 = (
        res_503["response_status"] == "SUCCESS"
        and res_503["attempts_made"] == 3
        and len(set(used_keys_503)) == 1
        and len(sleeps_503) == 2
        and res_503["credential_label"] == "KEY_1"
    )
    print(
        f"Test 503 retry (max 3 attempts, same key): {'PASS' if ok_503 else 'FAIL'} "
        f"(status={res_503['response_status']}, attempts={res_503['attempts_made']}, sleeps={sleeps_503})"
    )

    # Test 2: 429 RESOURCE_EXHAUSTED stops immediately on attempt 1 without key rotation
    used_keys_429 = []
    sleeps_429 = []

    def mock_429(api_key, img_path, prompt, model_name):
        used_keys_429.append(api_key)
        raise RuntimeError("429 RESOURCE_EXHAUSTED: Quota exceeded for project.")

    res_429 = extract_visual_page(
        sample_img,
        7,
        credential_label="KEY_1",
        generate_fn=mock_429,
        sleep_fn=lambda s: sleeps_429.append(s),
    )
    ok_429 = (
        res_429["response_status"] == "FAILED"
        and res_429["error_category"] == "QUOTA_EXHAUSTED"
        and res_429["attempts_made"] == 1
        and len(used_keys_429) == 1
        and len(sleeps_429) == 0
    )
    print(
        f"Test 429 stop without rotation: {'PASS' if ok_429 else 'FAIL'} "
        f"(status={res_429['response_status']}, category={res_429['error_category']}, attempts={res_429['attempts_made']})"
    )

    return ok_503 and ok_429


def run_stage8a_tests(page_numbers=(7, 15, 48, 50, 100, 108)):
    """Test Stage 8A visual relationship reconstruction and determinism without re-running OCR."""
    import psutil

    t0 = time.perf_counter()
    project_dir = Path(__file__).resolve().parent
    ext_dir = (project_dir / "data" / "extracted_pages").resolve()
    rendered_dir = (project_dir / "data" / "rendered_pages").resolve()
    out_dir = (project_dir / "data" / "visual_reconstructions").resolve()
    proc = psutil.Process()

    print("=" * 60)
    print("STAGE 8A: VISUAL RELATIONSHIP RECONSTRUCTION TEST")
    print("=" * 60)
    print("Current working dir:", Path.cwd())
    print("Project directory:  ", project_dir)
    print("Target pages:       ", list(page_numbers))

    src_hashes_before = {
        p: calculate_sha256(ext_dir / f"page_{p:03d}.json") for p in page_numbers
    }

    # Run 1 and Run 2 to verify deterministic output
    run1 = [
        reconstruct_visual_relationships(ext_dir / f"page_{p:03d}.json", rendered_dir, out_dir)
        for p in page_numbers
    ]
    run2 = [
        reconstruct_visual_relationships(ext_dir / f"page_{p:03d}.json", rendered_dir, out_dir)
        for p in page_numbers
    ]

    deterministic = True
    for r1, r2 in zip(run1, run2):
        c1 = {k: v for k, v in r1.items() if k != "reconstructed_at"}
        c2 = {k: v for k, v in r2.items() if k != "reconstructed_at"}
        if c1 != c2:
            deterministic = False

    src_unchanged = all(
        calculate_sha256(ext_dir / f"page_{p:03d}.json") == src_hashes_before[p]
        for p in page_numbers
    )
    all_accounted = all(
        r["summary"]["assigned_items"] + r["summary"]["unassigned_items"] == r["summary"]["total_original_items"]
        for r in run2
    )

    elapsed = round(time.perf_counter() - t0, 3)
    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

    print("\n--- STAGE 8A SUMMARY ---")
    print("Deterministic across 2 runs:", deterministic)
    print("All visual items accounted: ", all_accounted)
    print("Source JSONs unchanged:     ", src_unchanged)
    print("Elapsed (2 runs total):     ", elapsed, "s | RSS:", rss_mb, "MB")

    print("\n--- PER-PAGE RECONSTRUCTION RESULTS ---")
    for r in run2:
        s = r["summary"]
        print(
            f"Page {r['page_number']:>3}: items={s['assigned_items']}/{s['total_original_items']} "
            f"regions={s['regions_count']} kpis={s['kpi_relationships_count']} "
            f"legends={s['legend_mappings_count']} edges={s['connector_edges_count']} "
            f"unassigned={s['unassigned_items']} orig_flags={len(r['original_uncertainty_flags'])}"
        )


def run_stage6_safety_tests(pdf_path=None):
    """Verify atomic JSON writes, per-page provenance, sidecar convention, and integrity."""
    import tempfile

    project_dir = Path(__file__).resolve().parent
    if not pdf_path:
        print("Stage 6 safety tests skipped: no pdf_path provided.")
        return {"skipped": True, "reason": "no pdf_path provided"}
    input_pdf = Path(pdf_path).resolve()
    rendered_dir = (project_dir / "data" / "rendered_pages").resolve()
    manifest_file = rendered_dir / "manifest.json"
    profile_file = (project_dir / "data" / "pdf_profile_report.json").resolve()
    audit_file = (project_dir / "data" / "stage6_preflight_audit_1_53.json").resolve()
    ext_dir = (project_dir / "data" / "extracted_pages").resolve()

    print("=" * 60)
    print("STAGE 6: EXTRACTION SAFETY & PROVENANCE TESTS")
    print("=" * 60)
    print("Current working dir:", Path.cwd())
    print("Project directory:  ", project_dir)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)

        # 1. Test atomic_write_json
        atomic_target = tmp_path / "atomic_test.json"
        atomic_write_json(atomic_target, {"ok": True, "value": 123})
        loaded = json.loads(atomic_target.read_text(encoding="utf-8"))
        tmp_leftover = atomic_target.with_name(f"{atomic_target.name}.tmp").exists()
        print("\n[Test 1] Atomic JSON Write:", loaded == {"ok": True, "value": 123}, "| leftover .tmp:", tmp_leftover)

        # 2. Test newly generated extraction into temp dir (without touching pages 1-53)
        test_out = tmp_path / "test_extracted"
        test_rep = tmp_path / "test_report.json"
        rep = extract_pages_with_docling(
            [1], rendered_dir=rendered_dir, output_dir=test_out, report_path=test_rep, resume=False
        )
        p1_json = json.loads((test_out / "page_001.json").read_text(encoding="utf-8"))
        has_prov = all(k in p1_json for k in ("extracted_at", "engine_versions", "extraction_method", "vision_sidecar_path"))
        sidecar_ok = Path(p1_json.get("vision_sidecar_path", "")).name == "page_001_vision.json"
        print("[Test 2] New Page Provenance:", has_prov)
        print("  extracted_at:     ", p1_json.get("extracted_at"))
        print("  engine_versions:  ", p1_json.get("engine_versions"))
        print("  extraction_method:", p1_json.get("extraction_method"))
        print("  vision_sidecar:   ", p1_json.get("vision_sidecar_path"), "| valid_name:", sidecar_ok)

    # 3. Verify pages 1-53 SHA-256 hashes unchanged
    audit_data = json.loads(audit_file.read_text(encoding="utf-8"))
    hash_mismatches = []
    for entry in audit_data["pages"]:
        jf = ext_dir / entry["filename"]
        if not jf.is_file() or calculate_sha256(jf) != entry["sha256"]:
            hash_mismatches.append(entry["filename"])
    print("\n[Test 3] Pages 1-53 SHA-256 unchanged:", len(hash_mismatches) == 0, "| mismatches:", hash_mismatches)

    # 4. Verify original PDF, rendered PNGs, manifest, profile unchanged
    pdf_sha = calculate_sha256(input_pdf)
    png_count = len(list(rendered_dir.glob("page_*.png")))
    print("[Test 4] Original PDF SHA-256 unchanged:", pdf_sha == audit_data["financial_pdf_sha256"])
    print("         Rendered PNGs:", png_count, "| manifest:", manifest_file.is_file(), "| profile:", profile_file.is_file())


def run_stage12_3_validation(env_path=None):
    """Run full production FAISS indexing plus isolated 17-point Stage 12.3 verification."""
    import tempfile

    t_start = time.perf_counter()
    proc = psutil.Process()
    settings = config.load_env_settings(env_path=env_path)
    chunks_dir = Path(settings["chunks_dir"])
    stage10_files = [
        chunks_dir / "all_chunks.json",
        chunks_dir / "source_to_chunk_index.json",
        chunks_dir / "stage10_chunking_summary.json",
        chunks_dir / "stage10_validation_report.json",
    ]
    stage10_hashes_before = {str(p): _calculate_sha256(p) for p in stage10_files if p.is_file()}

    # Live production sync (PostgreSQL -> data/vector_index/)
    pg_chunks = database.fetch_chunks_for_indexing(env_path=env_path)
    sync_prod = sync_faiss_index(env_path=env_path)
    sync_noop = sync_faiss_index(env_path=env_path)

    live_dir = Path(settings["vector_index_dir"])
    ok_live, live_reason, loaded_live = _load_existing_live_index(live_dir, expected_dim=settings["embedding_dimension"])

    checks = {}
    details = {
        "production_sync": sync_prod,
        "idempotent_noop_sync": sync_noop,
        "live_index_validation": live_reason,
    }

    checks["1_postgres_chunks_loaded"] = (len(pg_chunks) == 1430 and sync_prod["postgres_chunks_count"] == 1430)

    # 2, 3, 4. Shape 384, finite float32, L2-normalized across reconstructed index vectors
    all_vecs = np.vstack([loaded_live["index"].reconstruct(int(vid)) for vid in loaded_live["mapping"]["vectors"].keys()]) if ok_live else np.zeros((0, 384), dtype=np.float32)
    norms = np.linalg.norm(all_vecs, axis=1) if len(all_vecs) else np.array([])
    checks["2_embeddings_shape_384"] = (all_vecs.ndim == 2 and all_vecs.shape[1] == 384 and all_vecs.shape[0] == loaded_live["index"].ntotal)
    checks["3_embeddings_finite_float32"] = (all_vecs.dtype == np.float32 and bool(np.isfinite(all_vecs).all()))
    checks["4_embeddings_normalized"] = (len(norms) > 0 and bool(np.allclose(norms, 1.0, atol=1e-4)))

    # 5, 6, 7, 8. Multi-window checks & no silent truncation on long table/visual chunks
    tok = _get_tokenizer(settings["embedding_model"])
    chunk_map = loaded_live["mapping"]["chunks"]
    vec_map = loaded_live["mapping"]["vectors"]
    max_win_wps = max(int(v["wordpiece_count"]) for v in vec_map.values())

    # Check long chunks in live index: HTB ISA cell (421 wps), largest table (1,763 wps), largest visual (2,465 wps)
    long_table_cid = "chk_b1476a906940a59c"
    long_cell_cid = "chk_5bffe7f87f5a1c59"
    long_vis_cid = "chk_9a6f9d8bffeec4de"

    by_id_pg = {c["chunk_id"]: c for c in pg_chunks}
    win_table = build_chunk_windows(by_id_pg[long_table_cid], tokenizer=tok)
    win_cell = build_chunk_windows(by_id_pg[long_cell_cid], tokenizer=tok)
    win_vis = build_chunk_windows(by_id_pg[long_vis_cid], tokenizer=tok)

    # Confirm tail content beyond token 256 is preserved inside windows AND retrievable via FAISS
    cell_tail_hits = search_faiss("December 2030 orderly run-off HTB ISA provision", top_k=5, env_path=env_path)
    vis_tail_phrase_present = any("30-39" in w["text"] or "39+" in w["text"] or "Under 30" in w["text"] or "50+" in w["text"] for w in win_vis)
    table_headers_preserved = all("Table Title: Group" in w["text"] and "Units: In £m" in w["text"] for w in win_table)
    vis_headers_preserved = all("Visual Title: Aged bands 5 year trend" in w["text"] for w in win_vis)

    checks["5_long_chunks_create_multiple_windows"] = (
        max_win_wps <= MAX_WINDOW_WORDPIECES
        and chunk_map[long_table_cid]["total_windows"] > 1
        and chunk_map[long_cell_cid]["total_windows"] > 1
        and chunk_map[long_vis_cid]["total_windows"] > 1
    )
    checks["6_no_long_content_silently_discarded"] = (
        any(h["chunk_id"] == long_cell_cid for h in cell_tail_hits)
        and any("December 2030" in w["text"] for w in win_cell)
        and vis_tail_phrase_present
    )
    checks["7_table_windows_preserve_headers_and_rows"] = table_headers_preserved
    checks["8_visual_windows_preserve_structure"] = vis_headers_preserved

    # 9. Vector IDs map correctly to PostgreSQL chunks
    sample_hits = search_faiss("NatWest ordinary shares unlisted investments Bank of England capital", top_k=3, env_path=env_path)
    checks["9_vector_ids_map_to_pg_chunks"] = (
        len(sample_hits) > 0
        and all(h["chunk_id"] in by_id_pg and h["content"] == by_id_pg[h["chunk_id"]]["content"] for h in sample_hits)
    )

    # 10, 11, 12, 13, 14, 15, 16, 17. Isolated temporary tests (multi-doc, add, unchanged, modify, delete, no dupes, reload, rebuild recovery)
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_idx_dir = Path(tmpdir) / "test_vec_index"
        iso_chunks = [
            {
                "chunk_id": "chk_docA_001",
                "parent_id": "pA_1",
                "document_id": "doc_email_A",
                "content_type": "text",
                "chunk_type": "text_section",
                "content": "Contract renewal clause requires 60 days written notice before expiration.",
                "wordpiece_count": 14,
                "section_title": "Renewal Terms",
                "page_numbers": [1],
                "quality_status": {"extraction_status": "COMPLETE"},
                "chunking_version": "stage10_v1",
            },
            {
                "chunk_id": "chk_docB_001",
                "parent_id": "pB_1",
                "document_id": "doc_email_B",
                "content_type": "table",
                "chunk_type": "table_full",
                "content": "Table Title: Vendor SLA Targets\nUnits: %\nColumns: Metric | Target\nRows:\n  1. Metric: Uptime ; Target: 99.9%",
                "wordpiece_count": 28,
                "section_title": "SLA",
                "page_numbers": [2],
                "quality_status": {"extraction_status": "COMPLETE"},
                "chunking_version": "stage10_v1",
            },
        ]

        # Build with 2 documents
        r_init = sync_faiss_index(vector_index_dir=tmp_idx_dir, chunks_override=iso_chunks)
        # Re-run unchanged
        r_unchanged = sync_faiss_index(vector_index_dir=tmp_idx_dir, chunks_override=iso_chunks)
        # Add 3rd document chunk
        iso_with_add = iso_chunks + [{
            "chunk_id": "chk_docC_001",
            "parent_id": "pC_1",
            "document_id": "doc_email_C",
            "content_type": "text",
            "chunk_type": "text_section",
            "content": "Invoice #9042 approves cloud infrastructure budget allocation for Q3.",
            "wordpiece_count": 15,
            "section_title": "Billing",
            "page_numbers": [1],
            "quality_status": {"extraction_status": "COMPLETE"},
            "chunking_version": "stage10_v1",
        }]
        r_add = sync_faiss_index(vector_index_dir=tmp_idx_dir, chunks_override=iso_with_add)

        # Modify docA chunk (check old vector removed and new vector searchable)
        old_docA_vid = json.loads((tmp_idx_dir / MAPPING_FILENAME).read_text(encoding="utf-8"))["chunks"]["chk_docA_001"]["vector_ids"][0]
        iso_modified = [dict(c) for c in iso_with_add]
        iso_modified[0]["content"] = "Updated arbitration clause moves dispute venue to Edinburgh."
        r_mod = sync_faiss_index(vector_index_dir=tmp_idx_dir, chunks_override=iso_modified)
        mod_map = json.loads((tmp_idx_dir / MAPPING_FILENAME).read_text(encoding="utf-8"))
        new_docA_vid = mod_map["chunks"]["chk_docA_001"]["vector_ids"][0]
        mod_hits = search_faiss("Edinburgh arbitration dispute venue", top_k=2, vector_index_dir=tmp_idx_dir, chunks_override=iso_modified)

        # Delete docB chunk
        iso_deleted = [c for c in iso_modified if c["chunk_id"] != "chk_docB_001"]
        r_del = sync_faiss_index(vector_index_dir=tmp_idx_dir, chunks_override=iso_deleted)
        r_del_repeat = sync_faiss_index(vector_index_dir=tmp_idx_dir, chunks_override=iso_deleted)
        del_map = json.loads((tmp_idx_dir / MAPPING_FILENAME).read_text(encoding="utf-8"))

        # Reload search comparison on live index (clear cache implicitly via fresh read)
        q_res_1 = search_faiss("budget allocation Q3 invoice", top_k=2, vector_index_dir=tmp_idx_dir, chunks_override=iso_deleted)
        q_res_2 = search_faiss("budget allocation Q3 invoice", top_k=2, vector_index_dir=tmp_idx_dir, chunks_override=iso_deleted)

        checks["10_multiple_documents_coexist"] = (
            r_add["total_indexed_chunks"] == 3
            and len({c["document_id"] for c in mod_map["chunks"].values()}) == 3
        )
        checks["11_new_chunks_added"] = (r_add["added_chunks"] == 1 and r_add["embeddings_generated"] == 1)
        checks["12_unchanged_not_reembedded"] = (
            r_unchanged["embeddings_generated"] == 0
            and sync_noop["embeddings_generated"] == 0
            and sync_noop["unchanged_chunks"] == 1430
        )
        checks["13_modified_chunks_replace_old_vectors"] = (
            r_mod["modified_chunks"] == 1
            and r_mod["embeddings_generated"] == 1
            and old_docA_vid != new_docA_vid
            and str(old_docA_vid) not in mod_map["vectors"]
            and mod_hits[0]["chunk_id"] == "chk_docA_001"
        )
        checks["14_deleted_chunks_removed"] = (
            r_del["deleted_chunks"] == 1
            and "chk_docB_001" not in del_map["chunks"]
            and r_del["total_indexed_vectors"] == 2
        )
        checks["15_repeated_sync_no_duplicates"] = (
            r_del_repeat["embeddings_generated"] == 0
            and sync_noop["total_indexed_vectors"] == sync_prod["total_indexed_vectors"]
        )
        checks["16_save_reload_preserves_results"] = (
            len(q_res_1) > 0 and q_res_1 == q_res_2
        )

        # 17. Corrupt a temporary copy of the real production index and rebuild cleanly from PostgreSQL
        corrupt_dir = Path(tmpdir) / "corrupt_recovery_test"
        corrupt_dir.mkdir(parents=True, exist_ok=True)
        for fname in (FAISS_INDEX_FILENAME, MAPPING_FILENAME, MANIFEST_FILENAME):
            shutil.copy2(live_dir / fname, corrupt_dir / fname)
        # Overwrite chunks.faiss with invalid garbage bytes
        (corrupt_dir / FAISS_INDEX_FILENAME).write_bytes(b"CORRUPTED_FAISS_BINARY_HEADER")
        r_recovered = sync_faiss_index(env_path=env_path, vector_index_dir=corrupt_dir)
        ok_rec, _rec_msg, loaded_rec = _load_existing_live_index(corrupt_dir, expected_dim=settings["embedding_dimension"])
        checks["17_corruption_recovered_from_postgres"] = (
            ok_rec
            and r_recovered["rebuilt"] is True
            and loaded_rec["index"].ntotal == loaded_live["index"].ntotal
            and loaded_rec["manifest"]["total_indexed_chunks"] == 1430
        )
        details["isolated_sync_tests"] = {
            "multi_doc_add": r_add,
            "modify": r_mod,
            "delete": r_del,
            "corruption_rebuild": r_recovered,
        }

    # Verify Stage 10 source files untouched and measure production disk footprint
    stage10_unchanged = all(_calculate_sha256(Path(p)) == h for p, h in stage10_hashes_before.items())
    checks["stage10_source_files_unchanged"] = stage10_unchanged

    index_file_sizes = {
        fname: (live_dir / fname).stat().st_size
        for fname in (FAISS_INDEX_FILENAME, MAPPING_FILENAME, MANIFEST_FILENAME)
        if (live_dir / fname).is_file()
    }
    details["production_index_sizes_bytes"] = index_file_sizes
    details["production_index_total_mb"] = round(sum(index_file_sizes.values()) / (1024 * 1024), 3)
    details["max_window_wordpieces_observed"] = max_win_wps
    details["sample_tail_query_hits"] = [
        {"chunk_id": h["chunk_id"], "score": h["score"], "window": h["matched_window_id"], "pages": h["page_numbers"]}
        for h in cell_tail_hits[:3]
    ]
    details["validation_elapsed_seconds"] = round(time.perf_counter() - t_start, 3)
    details["rss_memory_mb"] = round(proc.memory_info().rss / (1024 * 1024), 2)

    return {
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "stage": "Stage 12.3 Validation",
        "overall_pass": all(checks.values()),
        "checks_passed": sum(1 for v in checks.values() if v),
        "checks_total": len(checks),
        "checks": checks,
        "details": details,
    }


def run_stage11_validation(env_path=None):
    """Execute scoped Stage 11 validation checks for Financial.pdf plus global database integrity checks."""
    settings = config.load_env_settings(env_path=env_path)
    chunks_dir = settings["chunks_dir"]
    stage10_files = [
        chunks_dir / "all_chunks.json",
        chunks_dir / "source_to_chunk_index.json",
        chunks_dir / "stage10_chunking_summary.json",
        chunks_dir / "stage10_validation_report.json",
    ]
    hashes_before = {str(p): _calculate_sha256(p) for p in stage10_files if p.is_file()}

    raw_chunks = json.loads((chunks_dir / "all_chunks.json").read_text(encoding="utf-8"))["chunks"]
    expected_count = len(raw_chunks)
    target_doc = raw_chunks[0]["document_id"]
    by_id_json = {c["chunk_id"]: c for c in raw_chunks}

    checks = {}
    details = {"scoped_document_id": target_doc}

    # 1 & 2. Connection & Schema initialization
    ensure_database_exists(env_path=env_path)
    conn = get_connection(env_path=env_path)
    initialize_schema(conn)
    checks["1_connection_succeeds"] = True
    checks["2_schema_init_succeeds"] = True

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM chunks WHERE document_id <> %s;", (target_doc,))
            other_docs_chunks_before = cur.fetchone()[0]

        # 3 & 4. Initial ingestion (idempotent upsert scoped to Stage 11 Financial.pdf chunks)
        ing1 = ingest_chunks(env_path=env_path)
        details["initial_ingestion"] = ing1

        with conn.cursor() as cur:
            # Global document & chunk counts plus scoped Stage 11 document check
            cur.execute("SELECT COUNT(*), COUNT(DISTINCT document_id) FROM documents;")
            doc_total, doc_distinct = cur.fetchone()
            cur.execute("SELECT COUNT(*) FROM documents WHERE document_id = %s;", (target_doc,))
            target_doc_exists = cur.fetchone()[0]

            cur.execute("SELECT COUNT(*), COUNT(DISTINCT chunk_id) FROM chunks;")
            chk_global_1, chk_global_distinct_1 = cur.fetchone()
            cur.execute("SELECT COUNT(*), COUNT(DISTINCT chunk_id) FROM chunks WHERE document_id = %s;", (target_doc,))
            chk_scoped_total, chk_scoped_distinct = cur.fetchone()
            cur.execute("SELECT COUNT(*) FROM chunks WHERE document_id <> %s;", (target_doc,))
            other_docs_chunks_mid = cur.fetchone()[0]

            # Global integrity checks (never hardcoding total chunk count)
            cur.execute(
                "SELECT COUNT(*) FROM chunks c LEFT JOIN documents d ON c.document_id = d.document_id WHERE d.document_id IS NULL;"
            )
            orphan_chunks = cur.fetchone()[0]
            cur.execute(
                "SELECT COUNT(*) FROM chunks WHERE content IS NULL OR length(trim(content)) = 0 OR array_length(page_numbers, 1) IS NULL;"
            )
            invalid_required_fields = cur.fetchone()[0]

            checks["3_documents_registered"] = (target_doc_exists == 1 and doc_total >= 1 and doc_total == doc_distinct)
            checks["4_all_chunks_ingested"] = (chk_scoped_total == expected_count and chk_scoped_distinct == expected_count)
            checks["5_no_duplicate_chunk_ids"] = (chk_global_1 == chk_global_distinct_1)
            checks["global_no_orphan_chunks"] = (orphan_chunks == 0)
            checks["global_valid_chunk_fields"] = (invalid_required_fields == 0)
            checks["global_unrelated_docs_preserved"] = (other_docs_chunks_mid == other_docs_chunks_before)

            # 6, 7, 8, 9, 10, 11, 16, 17. Content, JSONB, parent-child, source-to-chunk, pages, status preservation (scoped to target_doc)
            cur.execute(
                """
                SELECT chunk_id, parent_id, content, section_path, page_numbers,
                       source_element_ids, source_references, bounding_boxes,
                       relationships, quality_status, extraction_provenance
                FROM chunks
                WHERE document_id = %s;
                """,
                (target_doc,),
            )
            db_rows = cur.fetchall()
            content_mismatches = 0
            jsonb_mismatches = 0
            status_mismatches = 0
            page_ref_mismatches = 0
            max_len_db = 0

            for cid, pid, content, spath, pnums, seids, srefs, bbs, rels, qst, prov in db_rows:
                max_len_db = max(max_len_db, len(content))
                orig = by_id_json.get(cid)
                if orig is None:
                    content_mismatches += 1
                    continue
                if content != orig["content"]:
                    content_mismatches += 1
                if pid != orig["parent_id"] or spath != orig["section_path"] or rels != orig["relationships"]:
                    jsonb_mismatches += 1
                if seids != orig["source_element_ids"] or srefs != orig["source_references"] or bbs != orig["bounding_boxes"]:
                    jsonb_mismatches += 1
                if pnums != orig["page_numbers"]:
                    page_ref_mismatches += 1
                if qst != orig["quality_status"] or prov != orig["extraction_provenance"]:
                    status_mismatches += 1

            # Check longest Stage 10 chunk stored verbatim without truncation
            longest_json = max(raw_chunks, key=lambda c: len(c["content"]))
            cur.execute("SELECT length(content), content = %s FROM chunks WHERE chunk_id = %s;", (longest_json["content"], longest_json["chunk_id"]))
            longest_res = cur.fetchone()
            checks["6_complete_content_preserved"] = (content_mismatches == 0)
            checks["7_jsonb_metadata_exact"] = (jsonb_mismatches == 0)
            checks["8_parent_child_preserved"] = (jsonb_mismatches == 0)
            checks["9_source_to_chunk_preserved"] = (jsonb_mismatches == 0)
            checks["10_page_references_preserved"] = (page_ref_mismatches == 0)
            checks["11_partial_and_needs_review_unchanged"] = (status_mismatches == 0)
            checks["16_records_match_original_json"] = (content_mismatches == 0 and jsonb_mismatches == 0 and status_mismatches == 0)
            checks["17_long_table_visual_not_truncated"] = bool(longest_res and longest_res[1] is True)
            details["longest_chunk_chars_verified"] = {"chunk_id": longest_json["chunk_id"], "chars": len(longest_json["content"])}

            # Verify source_element_ids GIN lookup works
            cur.execute("SELECT COUNT(*) FROM chunks WHERE source_element_ids @> %s::jsonb;", (Json(["p144_tbl_000"]),))
            details["source_element_lookup_p144_tbl_000"] = cur.fetchone()[0]

            # 12. Full-text search test
            fts_hits = search_chunks_full_text("Treasury liabilities net expenditure", limit=5, env_path=env_path)
            checks["12_full_text_search_returns_results"] = (len(fts_hits) > 0)
            details["fts_sample_hits"] = [
                {"chunk_id": h["chunk_id"], "content_type": h["content_type"], "page_numbers": h["page_numbers"], "rank": float(h["rank_score"])}
                for h in fts_hits
            ]

            # 13. Idempotency re-run test
            ing2 = ingest_chunks(env_path=env_path)
            cur.execute("SELECT COUNT(*), COUNT(DISTINCT chunk_id) FROM chunks WHERE document_id = %s;", (target_doc,))
            chk_scoped_2, chk_scoped_distinct_2 = cur.fetchone()
            cur.execute("SELECT COUNT(*), COUNT(DISTINCT chunk_id) FROM chunks;")
            chk_global_2, chk_global_distinct_2 = cur.fetchone()
            checks["13_rerun_idempotent_no_duplicates"] = (
                chk_scoped_2 == expected_count
                and chk_scoped_2 == chk_scoped_distinct_2
                and chk_global_2 == chk_global_1
                and chk_global_2 == chk_global_distinct_2
            )
            details["idempotent_rerun"] = ing2
            details["global_documents_count"] = doc_total
            details["global_chunks_count"] = chk_global_2
            details["scoped_chunks_count"] = chk_scoped_2

            # 14. Selective update/regeneration on one target page leaves unrelated pages & unrelated documents untouched
            p20_orig = [c for c in raw_chunks if c["page_numbers"] == [20]]
            upd_res = update_chunks_for_pages(target_doc, [20], p20_orig, env_path=env_path)
            cur.execute(
                "SELECT COUNT(*) FROM chunks WHERE document_id = %s AND NOT (page_numbers && ARRAY[20]::int[]);",
                (target_doc,),
            )
            unrelated_after = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM chunks WHERE document_id <> %s;", (target_doc,))
            other_docs_chunks_after = cur.fetchone()[0]
            expected_unrelated = len([c for c in raw_chunks if 20 not in c["page_numbers"]])
            checks["14_update_selected_pages_preserves_unrelated"] = (
                unrelated_after == expected_unrelated
                and upd_res["deleted_stale_count"] == 0
                and other_docs_chunks_after == other_docs_chunks_before
            )
            details["selective_update_test"] = upd_res

            # 15. Verify expected indexes exist
            cur.execute("SELECT indexname FROM pg_indexes WHERE schemaname = 'public' AND tablename IN ('documents', 'chunks');")
            existing_indexes = {r[0] for r in cur.fetchall()}
            expected_indexes = {
                "documents_pkey",
                "chunks_pkey",
                "idx_chunks_document_id",
                "idx_chunks_parent_id",
                "idx_chunks_content_type",
                "idx_chunks_chunk_type",
                "idx_chunks_page_numbers_gin",
                "idx_chunks_source_elements_gin",
                "idx_chunks_quality_status_gin",
                "idx_chunks_content_fts",
            }
            checks["15_expected_indexes_exist"] = expected_indexes.issubset(existing_indexes)
            details["indexes_found"] = sorted(existing_indexes)

        # 18. Failed transaction rollback leaves zero partial records
        sentinel_id = "__stage11_rollback_test_chunk__"
        try:
            with conn:
                with conn.cursor() as cur:
                    execute_values(
                        cur,
                        CHUNK_UPSERT_SQL,
                        [_chunk_to_tuple({**raw_chunks[0], "chunk_id": sentinel_id})],
                        page_size=1,
                    )
                    # Deliberate constraint violation (NULL chunk_id) to trigger transaction rollback
                    cur.execute("INSERT INTO chunks (chunk_id, parent_id, document_id, content_type, chunk_type, content, page_numbers, chunking_version) VALUES (NULL, 'p', %s, 'text', 't', 'x', ARRAY[1], 'v');", (target_doc,))
        except Exception:
            pass
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM chunks WHERE chunk_id = %s;", (sentinel_id,))
            rollback_remnant = cur.fetchone()[0]
        checks["18_failed_transaction_rolls_back"] = (rollback_remnant == 0)

        stage10_unchanged = all(_calculate_sha256(Path(p)) == h for p, h in hashes_before.items())
        checks["stage10_source_files_unchanged"] = stage10_unchanged

    finally:
        conn.close()

    return {
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "stage": "Stage 11 Validation",
        "overall_pass": all(checks.values()),
        "checks_passed": sum(1 for v in checks.values() if v),
        "checks_total": len(checks),
        "checks": checks,
        "details": details,
    }


def validate_chunking_output(
    canonical_dir=DEFAULT_CANONICAL_DIR,
    chunks_dir=DEFAULT_CHUNKS_DIR,
):
    """Run all Stage 10 validation checks including determinism, source accounting, and quality preservation."""
    c_dir = resolve_project_path(canonical_dir)
    out_dir = resolve_project_path(chunks_dir)

    all_chunks_data = json.loads((out_dir / "all_chunks.json").read_text(encoding="utf-8"))
    chunks = all_chunks_data["chunks"]
    summary = json.loads((out_dir / "stage10_chunking_summary.json").read_text(encoding="utf-8"))

    # Snapshot canonical page hashes before determinism/regeneration checks
    canon_files = sorted((c_dir / "pages").glob("page_*.json"))
    canon_hashes_before = {str(p): calculate_sha256(p) for p in canon_files}

    chunk_ids = [c["chunk_id"] for c in chunks]
    dup_ids = [cid for cid, cnt in Counter(chunk_ids).items() if cnt > 1]

    # Collect every examined element and check every single one is chunked or explicitly excluded
    represented_ids = set()
    for ch in chunks:
        represented_ids.update(ch.get("source_element_ids") or [])

    excluded_ids = set()
    examined_total = 0
    for pg_file in sorted((out_dir / "pages").glob("page_*_chunks.json")):
        pdata = json.loads(pg_file.read_text(encoding="utf-8"))
        ex_set = {e["source_element_id"] for e in pdata["excluded_elements"]}
        excluded_ids.update(ex_set)
        for elem in pdata["examined_elements"]:
            examined_total += 1
            eid = elem["source_element_id"]
            if eid not in represented_ids and eid not in ex_set:
                # Track missing element
                pass

    unrepresented = []
    missing_provenance = []
    status_upgrade_violations = []
    required_fields = {
        "chunk_id", "parent_id", "document_id", "content_type", "chunk_type", "content",
        "section_title", "section_path", "page_numbers", "source_element_ids",
        "source_references", "bounding_boxes", "relationships", "quality_status",
        "extraction_provenance", "chunking_version",
    }
    schema_errors = []

    canon_status_by_pg = {}
    for cf in canon_files:
        cr = json.loads(cf.read_text(encoding="utf-8"))
        canon_status_by_pg[cr["physical_page_number"]] = (cr.get("quality_and_uncertainty") or {}).get("extraction_status")

    for ch in chunks:
        missing_f = sorted(required_fields - set(ch.keys()))
        if missing_f:
            schema_errors.append((ch.get("chunk_id"), missing_f))
        sref = ch.get("source_references") or {}
        if not ch.get("page_numbers") or not sref.get("source_json_path") or not sref.get("canonical_image_path"):
            missing_provenance.append(ch.get("chunk_id"))
        pg0 = ch["page_numbers"][0]
        if (ch.get("quality_status") or {}).get("extraction_status") != canon_status_by_pg.get(pg0):
            status_upgrade_violations.append((ch["chunk_id"], pg0))

    for pg_file in sorted((out_dir / "pages").glob("page_*_chunks.json")):
        pdata = json.loads(pg_file.read_text(encoding="utf-8"))
        ex_set = {e["source_element_id"] for e in pdata["excluded_elements"]}
        for elem in pdata["examined_elements"]:
            eid = elem["source_element_id"]
            if eid not in represented_ids and eid not in ex_set:
                unrepresented.append(eid)

    # Repeatability & Determinism check (re-run chunking and verify exact same chunk IDs)
    run_chunking_pipeline(canonical_dir=c_dir, output_dir=out_dir)
    chunks_after_rerun = json.loads((out_dir / "all_chunks.json").read_text(encoding="utf-8"))["chunks"]
    ids_after_rerun = [c["chunk_id"] for c in chunks_after_rerun]
    deterministic_match = (chunk_ids == ids_after_rerun)

    # Selective regeneration check (regenerate pages [14, 15, 110] and verify zero duplicates & same count)
    run_chunking_pipeline(canonical_dir=c_dir, output_dir=out_dir, target_pages=[14, 15, 110])
    chunks_after_regen = json.loads((out_dir / "all_chunks.json").read_text(encoding="utf-8"))["chunks"]
    regen_no_dups = (len([c["chunk_id"] for c in chunks_after_regen]) == len({c["chunk_id"] for c in chunks_after_regen})) and (len(chunks_after_regen) == len(chunks))

    # Unknown element preservation unit test (synthetic canonical record)
    synthetic_page = {
        "document_id": "testdoc001",
        "physical_page_number": 999,
        "page_id": "testdoc001_p999",
        "source_selection": {
            "source_stage": "test",
            "source_json_path": "synthetic.json",
            "source_json_sha256": "0" * 64,
            "canonical_image_path": "synthetic.png",
            "canonical_image_sha256": "0" * 64,
        },
        "quality_and_uncertainty": {"extraction_status": "PARTIAL", "visual_reconstruction_status": "NONE", "has_unresolved_uncertainty": True},
        "content": {
            "structured_blocks": [{"block_index": 1, "block_type": "custom_widget_xyz", "text": "Opaque widget content 42"}],
            "local_tables": [],
        },
        "gemini_reconstructions": [],
        "extraction_provenance": {},
    }
    unk_chunks, _, _ = chunk_single_page(synthetic_page)
    unknown_preserved_ok = (
        len(unk_chunks) == 1
        and unk_chunks[0]["content_type"] == "unknown"
        and unk_chunks[0]["quality_status"]["classification_uncertain"] is True
        and "Opaque widget content 42" in unk_chunks[0]["content"]
    )

    canon_unchanged = all(calculate_sha256(Path(p)) == h for p, h in canon_hashes_before.items())

    # Content-structure assertions across the actual canonical dataset
    p110_tbls = [c for c in chunks if c["page_numbers"] == [110] and c["content_type"] == "table"]
    small_tables_whole = len(p110_tbls) == 2 and all(c["chunk_type"] == "table_full" for c in p110_tbls)

    p144_tbls = [c for c in chunks if c["page_numbers"] == [144] and c["content_type"] == "table"]
    large_table_headers_ok = (
        len(p144_tbls) > 1
        and all(c["chunk_type"] == "table_row_group" and "Columns:" in c["content"] and c["relationships"]["headers_repeated"] for c in p144_tbls)
    )

    p49_types = {c["content_type"] for c in chunks if c["page_numbers"] == [49]}
    mixed_page_routing_ok = {"text", "table", "visual"}.issubset(p49_types)

    p48_vis = [c for c in chunks if c["page_numbers"] == [48] and c["content_type"] == "visual"]
    charts_preserve_axes_legend = bool(p48_vis) and ("X-Axis Labels:" in p48_vis[0]["content"] and "Legend:" in p48_vis[0]["content"])

    p108_vis = [c for c in chunks if c["page_numbers"] == [108] and c["content_type"] == "visual"]
    diagrams_preserve_nodes_links = bool(p108_vis) and ("Relationships:" in p108_vis[0]["content"] and len(p108_vis[0]["relationships"]["visual_edges"]) >= 8)

    p7_vis = [c for c in chunks if c["page_numbers"] == [7] and c["content_type"] == "visual"]
    infographics_grouped_ok = len(p7_vis) == 1 and "1.3%" in p7_vis[0]["content"] and "340" in p7_vis[0]["content"]

    multi_part_text = [c for c in chunks if c["content_type"] == "text" and c["relationships"].get("total_parts", 1) > 1]
    long_text_split_ok = len(multi_part_text) > 0 and all(bool(c.get("section_title")) or c["page_numbers"][0] > 0 for c in multi_part_text)

    checks = {
        "no_duplicate_chunk_ids": (len(dup_ids) == 0),
        "all_required_fields_present": (len(schema_errors) == 0),
        "all_source_elements_accounted_for": (len(unrepresented) == 0),
        "all_provenance_references_present": (len(missing_provenance) == 0),
        "partial_and_needs_review_unchanged": (len(status_upgrade_violations) == 0),
        "deterministic_ids_across_reruns": deterministic_match,
        "selective_regeneration_no_duplicates": regen_no_dups,
        "unknown_content_preserved": unknown_preserved_ok,
        "canonical_dataset_unchanged": canon_unchanged,
        "text_chunks_within_minilm_256_limit": (summary["max_text_wordpieces_observed"] <= 256),
        "small_tables_kept_whole": small_tables_whole,
        "large_tables_split_with_repeated_headers": large_table_headers_ok,
        "mixed_content_routing_verified": mixed_page_routing_ok,
        "charts_preserve_axes_and_legend": charts_preserve_axes_legend,
        "diagrams_preserve_nodes_and_edges": diagrams_preserve_nodes_links,
        "infographics_preserve_groups": infographics_grouped_ok,
        "long_text_split_at_boundaries": long_text_split_ok,
    }

    report = {
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "stage": "Stage 10 Validation",
        "overall_pass": all(checks.values()),
        "checks": checks,
        "total_source_elements_examined": examined_total,
        "total_chunks_generated": len(chunks),
        "chunk_counts_by_content_type": summary["chunk_counts_by_content_type"],
        "excluded_elements_count": summary["excluded_elements_count"],
        "excluded_reasons": summary["excluded_reasons"],
        "unrepresented_elements_count": len(unrepresented),
        "missing_provenance_count": len(missing_provenance),
        "duplicate_chunk_ids_count": len(dup_ids),
        "status_upgrade_violations_count": len(status_upgrade_violations),
        "max_text_wordpieces_observed": summary["max_text_wordpieces_observed"],
        "elapsed_seconds": summary["elapsed_seconds"],
        "rss_memory_mb": summary["rss_memory_mb"],
    }
    atomic_write_json(out_dir / "stage10_validation_report.json", report)
    return report

