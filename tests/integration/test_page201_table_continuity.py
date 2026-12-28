import json
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import chunker
import database


PAGES_DIR = PROJECT_DIR / "data" / "canonical_dataset" / "pages"
CHUNKS_DIR = PROJECT_DIR / "data" / "chunks" / "pages"


def _num(val):
    s = str(val or "").strip().replace(",", "").replace("%", "")
    if s in ("", "-", "–", "—"):
        return 0
    if s.startswith("(") and s.endswith(")"):
        return -int(s[1:-1])
    return int(s)


def test_disambiguate_grouped_headers_generic():
    headers = ["Category", "FY25", "FY25", "FY24", "FY24"]
    rows = [
        ["Alpha", "1,200", "60%", "900", "45%"],
        ["Beta", "800", "40%", "1,100", "55%"],
    ]
    resolved, meta = chunker._disambiguate_grouped_headers(headers, rows, units="£m")
    assert len(resolved) == len(set(resolved)) == 5
    assert resolved == [
        "Category",
        "FY25 (Amount £m)",
        "FY25 (%)",
        "FY24 (Amount £m)",
        "FY24 (%)",
    ]
    assert meta is not None and len(meta) == 2


def test_cross_page_continuation_generic_rules():
    prev_open = {
        "document_id": "syndoc",
        "physical_page_number": 10,
        "content": {
            "structured_blocks": [
                {"block_index": 1, "block_type": "heading", "text": "## Operating Expenses"},
                {"block_index": 2, "block_type": "table_markdown", "text": "| Item | 2025 |"},
            ],
            "local_tables": [
                {"table_index": 0, "headers": ["Item", "2025"], "rows": [["Rent", "100"], ["Payroll", "200"]]}
            ],
        },
    }
    cur_cont = {
        "document_id": "syndoc",
        "physical_page_number": 11,
        "content": {
            "structured_blocks": [
                {"block_index": 1, "block_type": "table_markdown", "text": "| Item | 2025 |"},
            ],
            "local_tables": [
                {"table_index": 0, "headers": ["Item", "2025"], "rows": [["Utilities", "50"], ["Total", "350"]]}
            ],
        },
    }
    link = chunker.detect_cross_page_table_continuation(prev_open, cur_cont)
    assert link is not None
    assert link["from_page"] == 10 and link["to_page"] == 11
    assert link["inherited_section_title"] == "Operating Expenses"

    # Negative case: prev table already ends with Total
    prev_closed = json.loads(json.dumps(prev_open))
    prev_closed["content"]["local_tables"][0]["rows"].append(["Total", "300"])
    assert chunker.detect_cross_page_table_continuation(prev_closed, cur_cont) is None

    # Negative case: cur starts with a heading
    cur_headed = json.loads(json.dumps(cur_cont))
    cur_headed["content"]["structured_blocks"].insert(0, {"block_index": 0, "block_type": "heading", "text": "## Other"})
    assert chunker.detect_cross_page_table_continuation(prev_open, cur_headed) is None


def test_page201_structure_titles_order_and_financial_integrity():
    p200 = json.loads((PAGES_DIR / "page_200.json").read_text(encoding="utf-8"))
    p201 = json.loads((PAGES_DIR / "page_201.json").read_text(encoding="utf-8"))
    p202 = json.loads((PAGES_DIR / "page_202.json").read_text(encoding="utf-8"))

    # Separate PDF vs printed page references
    assert p200["page_references"]["pdf_page_position"] == 200
    assert p200["page_references"]["printed_page_number"] == "199"
    assert p201["page_references"]["pdf_page_position"] == 201
    assert p201["page_references"]["printed_page_number"] == "200"
    assert p202["page_references"]["pdf_page_position"] == 202
    assert p202["page_references"]["printed_page_number"] == "201"

    # Cross-page financial reconciliation: 200->201 Credit risk
    cr_rows_200 = p200["content"]["local_tables"][2]["rows"]
    cr_rows_201 = p201["content"]["local_tables"][0]["rows"]
    assert sum(_num(r[1]) for r in cr_rows_200) + sum(_num(r[1]) for r in cr_rows_201[:-1]) == _num(cr_rows_201[-1][1]) == 6583
    assert sum(_num(r[2]) for r in cr_rows_200) + sum(_num(r[2]) for r in cr_rows_201[:-1]) == _num(cr_rows_201[-1][2]) == 6573

    # Credit rating table: 2025/2024 amounts and percentages
    rating_rows = p201["content"]["local_tables"][1]["rows"]
    assert sum(_num(r[1]) for r in rating_rows[:-1]) == _num(rating_rows[-1][1]) == 6583
    assert sum(_num(r[2]) for r in rating_rows[:-1]) == _num(rating_rows[-1][2]) == 100
    assert sum(_num(r[3]) for r in rating_rows[:-1]) == _num(rating_rows[-1][3]) == 6573
    assert sum(_num(r[4]) for r in rating_rows[:-1]) == _num(rating_rows[-1][4]) == 100

    # Liquidity assets maturity table
    liq_rows = p201["content"]["local_tables"][2]["rows"]
    for col_i, expected_total in [(1, 999), (2, 819), (3, 3108), (4, 831), (5, 5757), (6, 5818)]:
        assert sum(_num(r[col_i]) for r in liq_rows[:-1]) == _num(liq_rows[-1][col_i]) == expected_total
    # Blank cells must remain empty strings, not "0"
    assert liq_rows[1][1] == "304" and liq_rows[1][2] == "" and liq_rows[2][1] == "41"

    # Cross-page financial reconciliation: 201->202 Financial liabilities
    fl_rows_201 = p201["content"]["local_tables"][3]["rows"]
    fl_rows_202 = p202["content"]["local_tables"][0]["rows"]
    assert fl_rows_201[1][1] == "" and fl_rows_201[1][5] == ""  # Claims outstanding blanks preserved
    for col_i, expected_total in [(1, 493), (2, 334), (3, 24), (4, 0), (5, 851), (6, 822)]:
        calc = sum(_num(r[col_i]) for r in fl_rows_201) + sum(_num(r[col_i]) for r in fl_rows_202[:-1])
        assert calc == _num(fl_rows_202[-1][col_i]) == expected_total

    # Chunks: reading order, titles, grouped headers, continuation IDs
    c201 = json.loads((CHUNKS_DIR / "page_201_chunks.json").read_text(encoding="utf-8"))["chunks"]
    c202 = json.loads((CHUNKS_DIR / "page_202_chunks.json").read_text(encoding="utf-8"))["chunks"]

    assert [c["chunk_type"] for c in c201] == [
        "table_full", "table_full", "text_section", "text_section", "table_full", "text_section", "table_full"
    ]
    assert [c["relationships"]["reading_order_index"] for c in c201] == list(range(1, 8))
    assert c201[0]["section_title"] == "Credit risk - Pool Re"
    assert c201[1]["section_title"] == "Credit risk - Pool Re"
    assert c201[4]["section_title"] == "Liquidity risk- Pool Re"
    assert c201[6]["section_title"] == "Liquidity risk- Pool Re"
    assert c202[0]["section_title"] == "Liquidity risk- Pool Re"
    assert c202[0]["chunk_type"] == "table_full"
    assert c202[-1]["section_title"] == "Liquidity risk-NWF"

    # Disambiguated headers on credit-rating table
    rating_hdrs = c201[1]["relationships"]["headers_repeated"]
    assert len(rating_hdrs) == len(set(rating_hdrs)) == 5
    assert "grouped_headers" in c201[1]["relationships"]

    # Continuation links match across pages
    c200 = json.loads((CHUNKS_DIR / "page_200_chunks.json").read_text(encoding="utf-8"))["chunks"]
    assert c200[-1]["relationships"]["continued_table_group_id"] == c201[0]["relationships"]["continued_table_group_id"]
    assert c200[-1]["relationships"]["continued_table_to_page"] == 201
    assert c201[0]["relationships"]["continued_table_from_page"] == 200

    assert c201[-1]["relationships"]["continued_table_group_id"] == c202[0]["relationships"]["continued_table_group_id"]
    assert c201[-1]["relationships"]["continued_table_to_page"] == 202
    assert c202[0]["relationships"]["continued_table_from_page"] == 201


def test_page201_postgresql_parity():
    conn = database.get_connection()
    try:
        with conn.cursor() as cur:
            for pg in (200, 201, 202):
                file_chunks = json.loads((CHUNKS_DIR / f"page_{pg:03d}_chunks.json").read_text(encoding="utf-8"))["chunks"]
                cur.execute(
                    "SELECT chunk_id, chunk_type, section_title, source_references, relationships "
                    "FROM chunks WHERE document_id = %s AND page_numbers = %s",
                    ("fe89016601a8cee2", [pg]),
                )
                rows = cur.fetchall()
                db_map = {r[0]: r for r in rows}
                assert len(db_map) == len(rows) == len(file_chunks)
                for fc in file_chunks:
                    row = db_map[fc["chunk_id"]]
                    assert row[1] == fc["chunk_type"]
                    assert row[2] == fc["section_title"]
                    assert row[3]["pdf_page_position"] == pg
                    assert row[3]["printed_page_number"] == str(pg - 1)
                    assert row[4]["reading_order_index"] == fc["relationships"]["reading_order_index"]
    finally:
        conn.close()
