import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import search


def test_parse_table_query_facets_and_column_mapping():
    row_vals = {
        "In £m": "AAA",
        "At 31 March 2025 (Amount £m)": "940",
        "At 31 March 2025 (%)": "14%",
        "At 31 March 2024 (Amount £m)": "1,152",
        "At 31 March 2024 (%)": "18%",
    }

    # Explicit year + amount
    f1 = search.parse_table_query_facets("What was the amount invested in AAA-rated securities in 2024?")
    assert f1["years"] == ["2024"]
    assert f1["value_kind"] == "amount"
    assert "AAA" in f1["short_codes"]
    m1 = search.match_row_columns_for_query(row_vals, f1)
    assert len(m1) == 1
    assert m1[0]["column"] == "At 31 March 2024 (Amount £m)"
    assert m1[0]["value"] == "1,152"
    assert m1[0]["value_kind"] == "amount"

    # Explicit year + percentage
    f2 = search.parse_table_query_facets("What percentage was rated AAA in 2025?")
    assert f2["years"] == ["2025"]
    assert f2["value_kind"] == "percentage"
    m2 = search.match_row_columns_for_query(row_vals, f2)
    assert len(m2) == 1
    assert m2[0]["column"] == "At 31 March 2025 (%)"
    assert m2[0]["value"] == "14%"
    assert m2[0]["value_kind"] == "percentage"

    # Relative period: previous year -> 2024, current year -> 2025
    f_prev = search.parse_table_query_facets("What was the percentage in the previous year?")
    assert f_prev["relative_period"] == "previous"
    m_prev = search.match_row_columns_for_query(row_vals, f_prev)
    assert len(m_prev) == 1 and m_prev[0]["value"] == "18%"

    f_curr = search.parse_table_query_facets("What was the value in the current year?")
    assert f_curr["relative_period"] == "current"
    m_curr = search.match_row_columns_for_query(row_vals, f_curr)
    assert len(m_curr) == 1 and m_curr[0]["value"] == "940"


def test_short_distinctive_code_and_ambiguous_queries():
    # Missing company name, rare row label AAA + year 2024
    res_aaa = search.search_hybrid("What was the amount invested in AAA-rated securities in 2024?", top_k=5)
    hit_aaa = next((r for r in res_aaa if r["chunk_id"] == "chk_2b505f1866cd49c7"), None)
    assert hit_aaa is not None
    assert hit_aaa["source_references"]["pdf_page_position"] == 201
    assert hit_aaa["source_references"]["printed_page_number"] == "200"
    aaa_row = next((mr for mr in hit_aaa["matched_table_rows"] if mr["row_label"] == "AAA"), None)
    assert aaa_row is not None
    assert aaa_row["exact_code_match"] is True
    assert any(c["value"] == "1,152" and c["value_kind"] == "amount" for c in aaa_row["matched_columns"])

    # Ambiguous query across multiple tables returns multiple valid candidates without collapsing to one
    res_ambig = search.search_hybrid("What was the amount of derivatives under financial liabilities?", top_k=5)
    assert len(res_ambig) >= 3
    distinct_pages = {tuple(r["page_numbers"]) for r in res_ambig}
    assert len(distinct_pages) >= 2
