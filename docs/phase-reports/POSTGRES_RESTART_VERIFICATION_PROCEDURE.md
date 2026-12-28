# PostgreSQL Restart Persistence Verification Procedure

Run the steps below from an **elevated (Run as Administrator) PowerShell** session.

## 1. Record Baseline Before Restart

```powershell
cd "c:\Users\Admin\Desktop\1-The Index\email automation project\document-intelligence-system"
@'
import database, json
conn = database.get_connection()
with conn.cursor() as cur:
    cur.execute("""
        SELECT chunk_id, page_numbers,
               source_references->>'pdf_page_position' AS pdf_pg,
               source_references->>'printed_page_number' AS prt_pg,
               jsonb_array_length(source_element_ids) AS src_el_cnt,
               jsonb_array_length(bounding_boxes) AS bbox_cnt,
               jsonb_array_length(COALESCE(relationships->'connectors', '[]'::jsonb)) AS conn_cnt,
               jsonb_array_length(COALESCE(relationships->'sections', '[]'::jsonb)) AS sec_cnt,
               jsonb_array_length(COALESCE(relationships->'visual_edges', '[]'::jsonb)) AS edge_cnt,
               md5(content) AS content_md5
        FROM chunks
        WHERE chunk_type = 'diagram_group'
        ORDER BY page_numbers;
    """)
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
print(json.dumps(rows, indent=2))
with open("data/migrations/pre_restart_snapshot.json", "w", encoding="utf-8") as f:
    json.dump(rows, f, indent=2)
conn.close()
'@ | python -
```

## 2. Restart the PostgreSQL Windows Service

```powershell
Restart-Service -Name "postgresql-x64-16" -Force
Get-Service -Name "postgresql-x64-16" | Select-Object Name, Status
```

Wait until `Status` is `Running`.

## 3. Reconnect and Compare Post-Restart State

```powershell
cd "c:\Users\Admin\Desktop\1-The Index\email automation project\document-intelligence-system"
@'
import database, json
with open("data/migrations/pre_restart_snapshot.json", "r", encoding="utf-8") as f:
    before = json.load(f)

conn = database.get_connection()
with conn.cursor() as cur:
    cur.execute("""
        SELECT chunk_id, page_numbers,
               source_references->>'pdf_page_position' AS pdf_pg,
               source_references->>'printed_page_number' AS prt_pg,
               jsonb_array_length(source_element_ids) AS src_el_cnt,
               jsonb_array_length(bounding_boxes) AS bbox_cnt,
               jsonb_array_length(COALESCE(relationships->'connectors', '[]'::jsonb)) AS conn_cnt,
               jsonb_array_length(COALESCE(relationships->'sections', '[]'::jsonb)) AS sec_cnt,
               jsonb_array_length(COALESCE(relationships->'visual_edges', '[]'::jsonb)) AS edge_cnt,
               md5(content) AS content_md5
        FROM chunks
        WHERE chunk_type = 'diagram_group'
        ORDER BY page_numbers;
    """)
    cols = [d[0] for d in cur.description]
    diag_rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    cur.execute("SELECT COUNT(*), COUNT(weighted_tsv) FROM table_row_search;")
    tr_total, tr_tsv = cur.fetchone()
    cur.execute("SELECT EXISTS(SELECT 1 FROM pg_indexes WHERE tablename='table_row_search' AND indexname='idx_table_row_search_weighted_tsv');")
    gin_ok = bool(cur.fetchone()[0])
conn.close()

after = {
    "diagram_groups": diag_rows,
    "table_row_search_count": tr_total,
    "weighted_tsv_non_null_count": tr_tsv,
    "weighted_tsv_gin_index_exists": gin_ok,
}
assert before == after, f"MISMATCH!\nBEFORE={before}\nAFTER={after}"
print(f"PASS: All {len(diag_rows)} diagram_group chunks + table_row_search ({tr_total} rows, weighted_tsv={tr_tsv}, GIN={gin_ok}) match identically after PostgreSQL restart.")
'@ | python -
```

## 4. Expected Result

All 5 `diagram_group` chunks (`chk_9c712af833d01f6d` p.49, `chk_e15e51ec3a4489e4` p.56, `chk_43216842e1aa0d5b` p.65, `chk_4efe043cd0e80ce0` p.76, `chk_bc294ea24a7c4c81` p.240) must have identical `chunk_id`, `pdf_pg`, `prt_pg`, `src_el_cnt`, `bbox_cnt`, `conn_cnt`, `sec_cnt`, `edge_cnt`, and `content_md5` before and after the restart.
