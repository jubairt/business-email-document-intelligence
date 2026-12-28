import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import answer
import database
import search


def test_weighted_tsv_column_and_gin_index_exist():
    conn = database.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM table_row_search;")
            total_rows = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM table_row_search WHERE weighted_tsv IS NOT NULL;")
            tsv_rows = cur.fetchone()[0]
            assert total_rows > 0 and total_rows == tsv_rows
            cur.execute(
                "SELECT 1 FROM pg_indexes WHERE tablename='table_row_search' AND indexname='idx_table_row_search_weighted_tsv';"
            )
            assert cur.fetchone() is not None
    finally:
        conn.close()


def test_detect_table_ambiguity_distinguishes_ambiguous_and_clear_winner():
    # Case 1: genuinely ambiguous multi-table match (close scores, different pages, no unique code)
    ambig_results = [
        {
            "chunk_id": "c1", "document_id": "d1", "content_type": "table",
            "section_title": "Table A", "page_numbers": [144], "rrf_score": 0.041,
            "source_references": {"pdf_page_position": 144, "printed_page_number": "143"},
            "matched_table_rows": [{"row_label": "Derivative liabilities", "table_title": "Table A", "matched_columns": []}],
        },
        {
            "chunk_id": "c2", "document_id": "d1", "content_type": "table",
            "section_title": "Table B", "page_numbers": [178], "rrf_score": 0.039,
            "source_references": {"pdf_page_position": 178, "printed_page_number": "177"},
            "matched_table_rows": [{"row_label": "Current derivative liabilities", "table_title": "Table B", "matched_columns": []}],
        },
    ]
    amb = search.detect_table_ambiguity(ambig_results)
    assert amb["is_ambiguous"] is True
    assert amb["candidate_count"] == 2
    assert amb["clarification_prompt"] is not None
    assert "printed page 143 (PDF page 144)" in amb["clarification_prompt"]
    assert "printed page 177 (PDF page 178)" in amb["clarification_prompt"]

    # Case 2: clear single winner via unique exact short-code match
    clear_results = [
        {
            "chunk_id": "c1", "document_id": "d1", "content_type": "table",
            "section_title": "Ratings", "page_numbers": [201], "rrf_score": 0.055,
            "source_references": {"pdf_page_position": 201, "printed_page_number": "200"},
            "matched_table_rows": [{"row_label": "AAA", "exact_code_match": True, "matched_columns": []}],
        },
        {
            "chunk_id": "c2", "document_id": "d1", "content_type": "table",
            "section_title": "Other", "page_numbers": [200], "rrf_score": 0.048,
            "source_references": {"pdf_page_position": 200, "printed_page_number": "199"},
            "matched_table_rows": [{"row_label": "Bonds", "exact_code_match": False, "matched_columns": []}],
        },
    ]
    clr = search.detect_table_ambiguity(clear_results)
    assert clr["is_ambiguous"] is False
    assert clr["reason"] == "unique_exact_row_code_match"
    assert clr["clarification_prompt"] is None


def test_answer_evidence_bundle_surfaces_matched_table_rows_and_page_refs():
    sample_chunk = {
        "chunk_id": "chk_2b505f1866cd49c7",
        "parent_id": "fe89016601a8cee2_p201_tbl_001",
        "document_id": "fe89016601a8cee2",
        "original_filename": "Financial.pdf",
        "content_type": "table",
        "chunk_type": "table_full",
        "section_title": "Credit risk - Pool Re",
        "page_numbers": [201],
        "source_references": {"pdf_page_position": 201, "printed_page_number": "200"},
        "relationships": {
            "units": "In £m",
            "headers_repeated": ["In £m", "At 31 March 2025 (Amount £m)", "At 31 March 2025 (%)"],
            "part_index": 1,
            "total_parts": 1,
        },
        "quality_status": {"extraction_status": "COMPLETE", "has_unresolved_uncertainty": False},
        "content": "Table Title: Credit risk - Pool Re\nRows:\n  1. In £m: AAA ; At 31 March 2025 (Amount £m): 940 ; At 31 March 2025 (%): 14%",
        "matched_table_rows": [
            {
                "row_label": "AAA",
                "units": "In £m",
                "pdf_page_position": 201,
                "printed_page_number": "200",
                "matched_columns": [
                    {"column": "At 31 March 2025 (%)", "value": "14%", "value_kind": "percentage"}
                ],
                "row_values": {"In £m": "AAA", "At 31 March 2025 (Amount £m)": "940", "At 31 March 2025 (%)": "14%", "Blank": ""},
            }
        ],
    }

    bundle = answer.prepare_evidence_bundle([sample_chunk])
    txt = bundle["evidence_prompt_text"]
    assert "page_references: pdf_page_position=201 | printed_page_number=200" in txt
    assert "matched_table_rows:" in txt
    assert "row='AAA'" in txt
    assert "At 31 March 2025 (%)='14%' (percentage)" in txt
    assert "units=In £m" in txt
