import json
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import database


PAGES_DIR = PROJECT_DIR / "data" / "canonical_dataset" / "pages"
CHUNKS_DIR = PROJECT_DIR / "data" / "chunks" / "pages"
VECTOR_META = PROJECT_DIR / "data" / "vector_index" / "faiss_mapping.json"
DOC_ID = "fe89016601a8cee2"


def _num(val):
    s = str(val or "").strip().replace(",", "").replace("%", "")
    if s in ("", "-", "–", "—"):
        return 0
    if s.startswith("(") and s.endswith(")"):
        return -int(s[1:-1])
    return int(s)


def test_page201_table_structures_and_numerical_accuracy():
    p200 = json.loads((PAGES_DIR / "page_200.json").read_text(encoding="utf-8"))
    p201 = json.loads((PAGES_DIR / "page_201.json").read_text(encoding="utf-8"))
    p202 = json.loads((PAGES_DIR / "page_202.json").read_text(encoding="utf-8"))

    t0, t1, t2, t3 = p201["content"]["local_tables"]

    # Table 0: Credit risk continuation (3 cols, 4 rows)
    assert len(t0["headers"]) == 3 and len(t0["rows"]) == 4
    assert t0["rows"][0] == ["Short-term deposits", "305", "226"]
    assert t0["rows"][1] == ["Cash at bank and in hand", "42", "46"]
    assert t0["rows"][2] == ["Other debtors", "36", "91"]
    assert t0["rows"][3] == ["Total assets bearing credit risk", "6,583", "6,573"]
    cr200 = p200["content"]["local_tables"][2]["rows"]
    assert sum(_num(r[1]) for r in cr200) + sum(_num(r[1]) for r in t0["rows"][:-1]) == 6583
    assert sum(_num(r[2]) for r in cr200) + sum(_num(r[2]) for r in t0["rows"][:-1]) == 6573

    # Table 1: Credit-rating distribution (5 cols, 9 rows)
    assert len(t1["headers"]) == 5 and len(t1["rows"]) == 9
    assert sum(_num(r[1]) for r in t1["rows"][:-1]) == _num(t1["rows"][-1][1]) == 6583
    assert sum(_num(r[2]) for r in t1["rows"][:-1]) == _num(t1["rows"][-1][2]) == 100
    assert sum(_num(r[3]) for r in t1["rows"][:-1]) == _num(t1["rows"][-1][3]) == 6573
    assert sum(_num(r[4]) for r in t1["rows"][:-1]) == _num(t1["rows"][-1][4]) == 100

    # Table 2: Contractual maturity profile (7 cols, 4 rows, blank cells preserved)
    assert len(t2["headers"]) == 7 and len(t2["rows"]) == 4
    assert t2["rows"][1][2] == "" and t2["rows"][2][3] == ""
    for col_i, expected in [(1, 999), (2, 819), (3, 3108), (4, 831), (5, 5757), (6, 5818)]:
        assert sum(_num(r[col_i]) for r in t2["rows"][:-1]) == _num(t2["rows"][-1][col_i]) == expected

    # Table 3: Financial liabilities maturity analysis (7 cols, 3 rows, blanks preserved, continues on p.202)
    assert len(t3["headers"]) == 7 and len(t3["rows"]) == 3
    assert t3["rows"][0] == ["Derivatives", "21", "", "", "", "21", "25"]
    assert t3["rows"][1] == ["Claims outstanding", "", "", "", "", "", ""]
    assert t3["rows"][2] == ["Deferred tax", "", "40", "24", "", "64", "60"]
    fl202 = p202["content"]["local_tables"][0]["rows"]
    for col_i, expected in [(1, 493), (2, 334), (3, 24), (4, 0), (5, 851), (6, 822)]:
        assert sum(_num(r[col_i]) for r in t3["rows"]) + sum(_num(r[col_i]) for r in fl202[:-1]) == expected


def test_page201_reading_order_titles_headers_and_continuity_metadata():
    p201_data = json.loads((CHUNKS_DIR / "page_201_chunks.json").read_text(encoding="utf-8"))
    chunks = p201_data["chunks"]
    assert len(chunks) == 7
    assert [c["chunk_type"] for c in chunks] == [
        "table_full",
        "table_full",
        "text_section",
        "text_section",
        "table_full",
        "text_section",
        "table_full",
    ]
    assert [c["relationships"]["reading_order_index"] for c in chunks] == [1, 2, 3, 4, 5, 6, 7]

    # Separate PDF page position vs printed page number
    for c in chunks:
        sr = c["source_references"]
        assert sr["pdf_page_position"] == 201
        assert sr["printed_page_number"] == "200"

    # Section ownership: earlier tables belong to Credit risk, NOT Liquidity risk
    assert chunks[0]["section_title"] == "Credit risk - Pool Re"
    assert chunks[1]["section_title"] == "Credit risk - Pool Re"
    assert chunks[4]["section_title"] == "Liquidity risk- Pool Re"
    assert chunks[6]["section_title"] == "Liquidity risk- Pool Re"

    # Unambiguous separated Amount/% headers
    hdrs = chunks[1]["relationships"]["headers_repeated"]
    assert len(hdrs) == len(set(hdrs)) == 5
    assert "Amount" in hdrs[1] and "%" in hdrs[2]
    assert "Amount" in hdrs[3] and "%" in hdrs[4]

    # Explicit standardized continuation metadata
    r0 = chunks[0]["relationships"]
    assert r0["table_continuation_group_id"] == "tblgrp_aafdfc5ddd6869e1"
    assert r0["continuation_from_page"] == 200
    assert r0["continuation_to_page"] is None
    assert r0["is_continuation"] is True
    assert r0["header_repeated"] is True
    assert r0["source_page_positions"] == [200, 201]

    r3 = chunks[6]["relationships"]
    assert r3["table_continuation_group_id"] == "tblgrp_c897d9fdcaabc623"
    assert r3["continuation_from_page"] is None
    assert r3["continuation_to_page"] == 202
    assert r3["is_continuation"] is False
    assert r3["source_page_positions"] == [201, 202]


def test_page201_postgresql_parity_idempotency_and_faiss_coverage():
    p201_chunks = json.loads((CHUNKS_DIR / "page_201_chunks.json").read_text(encoding="utf-8"))["chunks"]

    # PostgreSQL parity
    conn = database.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT chunk_id, chunk_type, section_title, source_references, relationships "
                "FROM chunks WHERE document_id = %s AND page_numbers = %s",
                (DOC_ID, [201]),
            )
            rows = cur.fetchall()
            db_map = {r[0]: r for r in rows}
            assert len(rows) == len(db_map) == len(p201_chunks) == 7
            for fc in p201_chunks:
                row = db_map[fc["chunk_id"]]
                assert row[1] == fc["chunk_type"]
                assert row[2] == fc["section_title"]
                assert row[3]["pdf_page_position"] == 201
                assert row[3]["printed_page_number"] == "200"
                assert row[4]["reading_order_index"] == fc["relationships"]["reading_order_index"]
    finally:
        conn.close()

    # FAISS coverage: every eligible chunk on page 201 is present in faiss_mapping.json
    vmeta = json.loads(VECTOR_META.read_text(encoding="utf-8"))
    indexed_cids = set(vmeta["chunks"].keys())
    for fc in p201_chunks:
        assert fc["chunk_id"] in indexed_cids, f"Missing from FAISS: {fc['chunk_id']}"
