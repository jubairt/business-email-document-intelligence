import json
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import database
import search


def test_extract_table_rows_handles_grouped_headers_blanks_negatives_and_continuation():
    synthetic_chunk = {
        "chunk_id": "chk_syn_tbl_001",
        "parent_id": "syndoc_p010_tbl_000",
        "document_id": "syndoc",
        "content_type": "table",
        "chunk_type": "table_full",
        "section_title": "Portfolio Risk",
        "page_numbers": [10],
        "source_element_ids": ["p010_tbl_000"],
        "source_references": {"pdf_page_position": 10, "printed_page_number": "9"},
        "relationships": {
            "table_index": 0,
            "part_index": 1,
            "total_parts": 1,
            "units": "In £m",
            "headers_repeated": [
                "In £m",
                "FY25 (Amount £m)",
                "FY25 (%)",
                "FY24 (Amount £m)",
                "FY24 (%)",
            ],
            "table_continuation_group_id": "tblgrp_syn_1",
            "continuation_from_page": 9,
            "is_continuation": True,
            "header_repeated": True,
            "source_page_positions": [9, 10],
        },
        "content": (
            "Table Title: Portfolio Risk\n"
            "Cross-Page Continuation: Continued from PDF page 9 (header repeated; group tblgrp_syn_1)\n"
            "Units: In £m\n"
            "Columns: In £m | FY25 (Amount £m) | FY25 (%) | FY24 (Amount £m) | FY24 (%)\n"
            "Rows:\n"
            "  1. In £m: Tier One ; FY25 (Amount £m): 1,200 ; FY25 (%): 60% ; FY24 (Amount £m): (50) ; FY24 (%): \n"
            "  2. In £m: Tier Two ; FY25 (Amount £m):  ; FY25 (%):  ; FY24 (Amount £m):  ; FY24 (%): \n"
        ),
    }

    rows_1 = database.extract_table_rows_from_chunk(synthetic_chunk)
    rows_2 = database.extract_table_rows_from_chunk(synthetic_chunk)
    assert len(rows_1) == 2
    # Deterministic row IDs
    assert [r["row_id"] for r in rows_1] == [r["row_id"] for r in rows_2]

    r1, r2 = rows_1
    assert r1["parent_chunk_id"] == "chk_syn_tbl_001"
    assert r1["parent_table_id"] == "syndoc_p010_tbl_000"
    assert r1["pdf_page_position"] == 10
    assert r1["printed_page_number"] == "9"
    assert r1["row_label"] == "Tier One"
    assert r1["row_values"]["FY25 (Amount £m)"] == "1,200"
    assert r1["row_values"]["FY25 (%)"] == "60%"
    # Negative values preserved in parentheses
    assert r1["row_values"]["FY24 (Amount £m)"] == "(50)"
    # Blank cells preserved as "" (never invented zero)
    assert r1["row_values"]["FY24 (%)"] == ""
    assert r2["row_values"]["FY25 (Amount £m)"] == ""
    # Cross-page continuation metadata preserved
    assert r1["relationships"]["table_continuation_group_id"] == "tblgrp_syn_1"
    assert r1["relationships"]["source_page_positions"] == [9, 10]
    assert r1["relationships"]["is_continuation"] is True


def test_table_row_db_and_faiss_parity_and_idempotency():
    # Verify idempotent DB sync produces zero changes on repeat run
    res = database.sync_table_row_search()
    assert res["added_rows"] == 0
    assert res["modified_rows"] == 0
    assert res["deleted_stale_rows"] == 0
    assert res["total_rows"] > 0

    # Verify companion row FAISS index matches DB row count and is valid
    row_dir = search._default_row_index_dir()
    ok, reason, loaded = search.verify_index_directory(row_dir, expected_dim=384)
    assert ok, f"Row FAISS index invalid: {reason}"
    assert loaded["manifest"]["total_indexed_chunks"] == res["total_rows"]
    assert loaded["manifest"]["total_indexed_vectors"] == res["total_rows"]


def test_table_row_hybrid_retrieval_target_rows_and_citations():
    cases = [
        ("What percentage of Pool Re's assets was rated AAA in 2025?", "chk_2b505f1866cd49c7", "AAA", 201, "200"),
        ("What was the value of BBB-rated investments in 2024?", "chk_2b505f1866cd49c7", "BBB", 201, "200"),
        ("What was the deferred tax maturity distribution?", "chk_35582641cef82afa", "Deferred tax", 201, "200"),
    ]
    for query, exp_parent, exp_row, exp_pdf, exp_prt in cases:
        res = search.search_hybrid(query, top_k=5, use_query_expansion=False)
        matched = next((r for r in res if r.get("chunk_id") == exp_parent), None)
        assert matched is not None, f"Parent {exp_parent} missing in top-5 for: {query}"
        sr = matched["source_references"]
        assert sr["pdf_page_position"] == exp_pdf
        assert sr["printed_page_number"] == exp_prt
        row_labels = [mr["row_label"] for mr in (matched.get("matched_table_rows") or [])]
        assert exp_row in row_labels, f"Expected row {exp_row!r} in {row_labels} for: {query}"
