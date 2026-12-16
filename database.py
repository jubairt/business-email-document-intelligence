"""Stage 11: PostgreSQL Storage, Transactional Ingestion, Indexing, and Readback Verification."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import urlparse, urlunparse

import psutil
import psycopg2
from psycopg2 import sql
from psycopg2.extras import Json, execute_values

import config


DEFAULT_BATCH_SIZE = 200

REQUIRED_CHUNK_FIELDS = (
    "chunk_id",
    "parent_id",
    "document_id",
    "content_type",
    "chunk_type",
    "content",
    "page_numbers",
    "quality_status",
    "chunking_version",
)

SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS documents (
        document_id VARCHAR(128) PRIMARY KEY,
        original_filename TEXT NOT NULL,
        document_type VARCHAR(64) NOT NULL,
        source_hash VARCHAR(128),
        source_file_reference TEXT,
        total_pages INTEGER,
        metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS chunks (
        chunk_id VARCHAR(128) PRIMARY KEY,
        parent_id VARCHAR(128) NOT NULL,
        document_id VARCHAR(128) NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
        content_type VARCHAR(32) NOT NULL,
        chunk_type VARCHAR(64) NOT NULL,
        content TEXT NOT NULL,
        wordpiece_count INTEGER,
        section_title TEXT,
        section_path JSONB NOT NULL DEFAULT '[]'::jsonb,
        page_numbers INTEGER[] NOT NULL,
        source_element_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
        source_references JSONB NOT NULL DEFAULT '{}'::jsonb,
        bounding_boxes JSONB NOT NULL DEFAULT '[]'::jsonb,
        relationships JSONB NOT NULL DEFAULT '{}'::jsonb,
        quality_status JSONB NOT NULL DEFAULT '{}'::jsonb,
        extraction_provenance JSONB NOT NULL DEFAULT '{}'::jsonb,
        chunking_version VARCHAR(64) NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_chunks_document_id ON chunks (document_id);",
    "CREATE INDEX IF NOT EXISTS idx_chunks_parent_id ON chunks (parent_id);",
    "CREATE INDEX IF NOT EXISTS idx_chunks_content_type ON chunks (content_type);",
    "CREATE INDEX IF NOT EXISTS idx_chunks_chunk_type ON chunks (chunk_type);",
    "CREATE INDEX IF NOT EXISTS idx_chunks_page_numbers_gin ON chunks USING GIN (page_numbers);",
    "CREATE INDEX IF NOT EXISTS idx_chunks_source_elements_gin ON chunks USING GIN (source_element_ids);",
    "CREATE INDEX IF NOT EXISTS idx_chunks_quality_status_gin ON chunks USING GIN (quality_status);",
    "CREATE INDEX IF NOT EXISTS idx_chunks_content_fts ON chunks USING GIN (to_tsvector('english', content));",
]


def _calculate_sha256(file_path):
    """Calculate the SHA-256 hex digest of a file in 64 KB chunks."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            b = f.read(65536)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def ensure_database_exists(env_path=None):
    """Create the target PostgreSQL database if missing (never altering or dropping existing DBs)."""
    db_cfg = config.get_database_config(env_path=env_path)
    if not db_cfg["configured"]:
        raise RuntimeError(db_cfg["error"])
    if db_cfg["has_placeholder_password"]:
        raise PermissionError(db_cfg["error"])

    url = db_cfg["database_url"]
    try:
        conn = psycopg2.connect(url)
        conn.close()
        return {"connected": True, "created": False, "dbname": db_cfg["dbname"]}
    except psycopg2.OperationalError as exc:
        err_str = config.sanitize_connection_error(str(exc), url)
        # SQLSTATE 3D000 = invalid_catalog_name (database does not exist)
        if "does not exist" not in err_str.lower():
            raise ConnectionError(f"PostgreSQL connection failed: {err_str}") from exc

    parsed = urlparse(url)
    admin_url = urlunparse(parsed._replace(path="/postgres"))
    admin_conn = psycopg2.connect(admin_url)
    try:
        admin_conn.autocommit = True
        with admin_conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (db_cfg["dbname"],))
            if cur.fetchone() is None:
                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_cfg["dbname"])))
                return {"connected": True, "created": True, "dbname": db_cfg["dbname"]}
        return {"connected": True, "created": False, "dbname": db_cfg["dbname"]}
    finally:
        admin_conn.close()


def get_connection(env_path=None):
    """Open a safe parameterized PostgreSQL connection without logging secrets."""
    db_cfg = config.get_database_config(env_path=env_path)
    if not db_cfg["configured"]:
        raise RuntimeError(db_cfg["error"])
    if db_cfg["has_placeholder_password"]:
        raise PermissionError(db_cfg["error"])

    try:
        return psycopg2.connect(db_cfg["database_url"])
    except Exception as exc:
        safe_msg = config.sanitize_connection_error(str(exc), db_cfg["database_url"])
        raise ConnectionError(f"Could not connect to PostgreSQL ({db_cfg['masked_url']}): {safe_msg}") from exc


def initialize_schema(conn):
    """Create required documents/chunks tables and indexes inside a transaction if absent."""
    with conn:
        with conn.cursor() as cur:
            for stmt in SCHEMA_STATEMENTS:
                cur.execute(stmt)


def validate_chunk_record(chunk):
    """Validate one Stage 10 chunk dictionary before database insertion.

    Returns (is_valid, reason_or_none). Never silently coerces or drops malformed data.
    """
    if not isinstance(chunk, dict):
        return False, "Chunk record is not a JSON object."

    for key in REQUIRED_CHUNK_FIELDS:
        if key not in chunk or chunk[key] is None:
            return False, f"Missing required field '{key}'."

    if not str(chunk["chunk_id"]).strip():
        return False, "Empty 'chunk_id'."
    if not str(chunk["document_id"]).strip():
        return False, "Empty 'document_id'."
    if not isinstance(chunk["content"], str) or not chunk["content"].strip():
        return False, "Field 'content' must be a non-empty string."
    if not isinstance(chunk["page_numbers"], list) or not chunk["page_numbers"]:
        return False, "Field 'page_numbers' must be a non-empty list of integers."
    if not all(isinstance(p, int) and not isinstance(p, bool) for p in chunk["page_numbers"]):
        return False, "Field 'page_numbers' contains non-integer page numbers."
    if not isinstance(chunk["quality_status"], dict):
        return False, "Field 'quality_status' must be a JSON object."

    return True, None


def _upsert_document_row(cur, doc_row):
    """Idempotently insert or update one document row without overwriting rich metadata with empties."""
    cur.execute(
        """
        INSERT INTO documents (
            document_id,
            original_filename,
            document_type,
            source_hash,
            source_file_reference,
            total_pages,
            metadata
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (document_id) DO UPDATE SET
            original_filename = CASE
                WHEN EXCLUDED.original_filename <> '' THEN EXCLUDED.original_filename
                ELSE documents.original_filename
            END,
            document_type = CASE
                WHEN EXCLUDED.document_type <> '' THEN EXCLUDED.document_type
                ELSE documents.document_type
            END,
            source_hash = COALESCE(EXCLUDED.source_hash, documents.source_hash),
            source_file_reference = COALESCE(EXCLUDED.source_file_reference, documents.source_file_reference),
            total_pages = COALESCE(EXCLUDED.total_pages, documents.total_pages),
            metadata = CASE
                WHEN EXCLUDED.metadata <> '{}'::jsonb THEN EXCLUDED.metadata
                ELSE documents.metadata
            END,
            updated_at = NOW();
        """,
        (
            doc_row["document_id"],
            doc_row["original_filename"],
            doc_row["document_type"],
            doc_row.get("source_hash"),
            doc_row.get("source_file_reference"),
            doc_row.get("total_pages"),
            Json(doc_row.get("metadata") or {}),
        ),
    )


def _chunk_to_tuple(ch):
    """Convert a validated Stage 10 chunk dictionary into a parameterized SQL value tuple."""
    return (
        str(ch["chunk_id"]),
        str(ch["parent_id"]),
        str(ch["document_id"]),
        str(ch["content_type"]),
        str(ch["chunk_type"]),
        ch["content"],
        ch.get("wordpiece_count"),
        ch.get("section_title"),
        Json(ch.get("section_path") or []),
        [int(p) for p in ch["page_numbers"]],
        Json(ch.get("source_element_ids") or []),
        Json(ch.get("source_references") or {}),
        Json(ch.get("bounding_boxes") or []),
        Json(ch.get("relationships") or {}),
        Json(ch.get("quality_status") or {}),
        Json(ch.get("extraction_provenance") or {}),
        str(ch["chunking_version"]),
    )


CHUNK_UPSERT_SQL = """
    INSERT INTO chunks (
        chunk_id, parent_id, document_id, content_type, chunk_type,
        content, wordpiece_count, section_title, section_path, page_numbers,
        source_element_ids, source_references, bounding_boxes, relationships,
        quality_status, extraction_provenance, chunking_version
    )
    VALUES %s
    ON CONFLICT (chunk_id) DO UPDATE SET
        parent_id = EXCLUDED.parent_id,
        document_id = EXCLUDED.document_id,
        content_type = EXCLUDED.content_type,
        chunk_type = EXCLUDED.chunk_type,
        content = CASE WHEN length(EXCLUDED.content) > 0 THEN EXCLUDED.content ELSE chunks.content END,
        wordpiece_count = COALESCE(EXCLUDED.wordpiece_count, chunks.wordpiece_count),
        section_title = COALESCE(EXCLUDED.section_title, chunks.section_title),
        section_path = EXCLUDED.section_path,
        page_numbers = EXCLUDED.page_numbers,
        source_element_ids = EXCLUDED.source_element_ids,
        source_references = EXCLUDED.source_references,
        bounding_boxes = EXCLUDED.bounding_boxes,
        relationships = EXCLUDED.relationships,
        quality_status = EXCLUDED.quality_status,
        extraction_provenance = EXCLUDED.extraction_provenance,
        chunking_version = EXCLUDED.chunking_version,
        updated_at = NOW();
"""


def _build_document_record(chunks, canonical_index_path=None):
    """Build document-level metadata record dynamically from canonical index and chunk metadata."""
    docs = {}
    if canonical_index_path and Path(canonical_index_path).is_file():
        cidx = json.loads(Path(canonical_index_path).read_text(encoding="utf-8"))
        doc_id = cidx.get("document_id")
        if doc_id:
            fname = cidx.get("document_filename") or "unknown"
            ext = Path(fname).suffix.lstrip(".").lower() or "unknown"
            docs[doc_id] = {
                "document_id": doc_id,
                "original_filename": fname,
                "document_type": ext,
                "source_hash": cidx.get("document_sha256"),
                "source_file_reference": str(Path(canonical_index_path).resolve()),
                "total_pages": cidx.get("total_expected_pages") or cidx.get("pages_consolidated"),
                "metadata": {
                    "schema_version": cidx.get("schema_version"),
                    "extraction_status_counts": cidx.get("extraction_status_counts"),
                    "source_stage_counts": cidx.get("source_stage_counts"),
                    "gemini_reconstructions_integrated": cidx.get("gemini_reconstructions_integrated"),
                    "pages_with_gemini_reconstructions": cidx.get("pages_with_gemini_reconstructions"),
                },
            }

    for ch in chunks:
        did = ch.get("document_id")
        if not did or did in docs:
            continue
        sref = ch.get("source_references") or {}
        src_path = sref.get("source_json_path") or ""
        docs[did] = {
            "document_id": did,
            "original_filename": Path(src_path).name if src_path else did,
            "document_type": Path(src_path).suffix.lstrip(".").lower() or "unknown",
            "source_hash": None,
            "source_file_reference": src_path or None,
            "total_pages": None,
            "metadata": {},
        }
    return list(docs.values())


def find_document_by_source_hash(source_hash, env_path=None, conn=None):
    """Look up an existing document row by exact SHA-256 source_hash to avoid duplicate ingestion."""
    clean_hash = str(source_hash or "").strip().lower()
    if not clean_hash:
        return None

    owns_conn = conn is None
    active_conn = conn if conn is not None else get_connection(env_path=env_path)
    try:
        with active_conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    d.document_id,
                    d.original_filename,
                    d.document_type,
                    d.source_hash,
                    d.total_pages,
                    d.metadata,
                    (SELECT COUNT(*) FROM chunks c WHERE c.document_id = d.document_id) AS chunk_count
                FROM documents d
                WHERE LOWER(COALESCE(d.source_hash, '')) = %s
                LIMIT 1;
                """,
                (clean_hash,),
            )
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        if owns_conn:
            active_conn.close()


def ingest_document_chunks(doc_row, chunks, batch_size=DEFAULT_BATCH_SIZE, env_path=None):
    """Validate and store a single document plus its chunks in PostgreSQL without touching existing records."""
    if not isinstance(doc_row, dict) or not str(doc_row.get("document_id") or "").strip():
        raise ValueError("Invalid doc_row: missing document_id.")

    valid_chunks = []
    failed_records = []
    for idx, ch in enumerate(chunks or []):
        ok, reason = validate_chunk_record(ch)
        if ok:
            valid_chunks.append(ch)
        else:
            failed_records.append({
                "index": idx,
                "chunk_id": ch.get("chunk_id") if isinstance(ch, dict) else None,
                "reason": reason,
            })

    if not valid_chunks and failed_records:
        raise ValueError(f"All {len(failed_records)} chunk(s) failed validation: {failed_records[0]['reason']}")

    ensure_database_exists(env_path=env_path)
    conn = get_connection(env_path=env_path)
    chunks_upserted = 0
    try:
        initialize_schema(conn)
        with conn:
            with conn.cursor() as cur:
                _upsert_document_row(cur, doc_row)
                for start in range(0, len(valid_chunks), batch_size):
                    batch = valid_chunks[start : start + batch_size]
                    tuples = [_chunk_to_tuple(ch) for ch in batch]
                    execute_values(cur, CHUNK_UPSERT_SQL, tuples, page_size=batch_size)
                    chunks_upserted += len(batch)
    finally:
        conn.close()

    return {
        "document_id": doc_row["document_id"],
        "chunks_upserted": chunks_upserted,
        "failed_records_count": len(failed_records),
        "failed_records": failed_records,
    }


def ingest_chunks(
    all_chunks_path=None,
    canonical_index_path=None,
    batch_size=DEFAULT_BATCH_SIZE,
    env_path=None,
):
    """Validate and idempotently ingest Stage 10 chunks into PostgreSQL in sensible batches."""
    proc = psutil.Process()
    t0 = time.perf_counter()
    settings = config.load_env_settings(env_path=env_path)

    chunks_file = Path(all_chunks_path) if all_chunks_path else (settings["chunks_dir"] / "all_chunks.json")
    index_file = Path(canonical_index_path) if canonical_index_path else (settings["canonical_dir"] / "canonical_dataset_index.json")

    if not chunks_file.is_file():
        raise FileNotFoundError(f"Chunks JSON not found: {chunks_file}")

    raw_payload = json.loads(chunks_file.read_text(encoding="utf-8"))
    raw_chunks = raw_payload.get("chunks") if isinstance(raw_payload, dict) else None
    if not isinstance(raw_chunks, list):
        raise ValueError("Invalid all_chunks.json: top-level 'chunks' must be a list.")

    valid_chunks = []
    failed_records = []
    for idx, ch in enumerate(raw_chunks):
        ok, reason = validate_chunk_record(ch)
        if ok:
            valid_chunks.append(ch)
        else:
            failed_records.append({
                "index": idx,
                "chunk_id": ch.get("chunk_id") if isinstance(ch, dict) else None,
                "reason": reason,
            })

    doc_rows = _build_document_record(valid_chunks, canonical_index_path=index_file)

    ensure_database_exists(env_path=env_path)
    conn = get_connection(env_path=env_path)
    chunks_upserted = 0
    docs_upserted = 0
    try:
        initialize_schema(conn)

        # Register document records atomically
        with conn:
            with conn.cursor() as cur:
                for drow in doc_rows:
                    _upsert_document_row(cur, drow)
                    docs_upserted += 1

        # Insert/update chunks in bounded transactions to keep RAM & lock duration modest
        for start in range(0, len(valid_chunks), batch_size):
            batch = valid_chunks[start : start + batch_size]
            tuples = [_chunk_to_tuple(ch) for ch in batch]
            try:
                with conn:
                    with conn.cursor() as cur:
                        execute_values(cur, CHUNK_UPSERT_SQL, tuples, page_size=batch_size)
                chunks_upserted += len(batch)
            except Exception as batch_exc:
                # Fall back to single-row isolated transactions for this failed batch so valid rows still succeed
                for row_idx, ch in enumerate(batch):
                    try:
                        with conn:
                            with conn.cursor() as cur:
                                execute_values(cur, CHUNK_UPSERT_SQL, [_chunk_to_tuple(ch)], page_size=1)
                        chunks_upserted += 1
                    except Exception as row_exc:
                        failed_records.append({
                            "index": start + row_idx,
                            "chunk_id": ch.get("chunk_id"),
                            "reason": f"{type(row_exc).__name__}: {row_exc}",
                        })
    finally:
        conn.close()

    return {
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "chunks_input_count": len(raw_chunks),
        "documents_upserted": docs_upserted,
        "chunks_upserted": chunks_upserted,
        "failed_records_count": len(failed_records),
        "failed_records": failed_records,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "rss_memory_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
    }


def update_chunks_for_pages(document_id, target_pages, updated_chunks, env_path=None):
    """Atomically replace chunks belonging to target_pages without deleting unrelated chunks."""
    if not target_pages:
        raise ValueError("target_pages must be a non-empty list of physical page numbers.")

    target_list = [int(p) for p in target_pages]
    valid_updates = []
    for ch in updated_chunks:
        ok, reason = validate_chunk_record(ch)
        if not ok:
            raise ValueError(f"Refusing partial update with malformed chunk {ch.get('chunk_id')}: {reason}")
        valid_updates.append(ch)

    new_ids = [str(ch["chunk_id"]) for ch in valid_updates]
    conn = get_connection(env_path=env_path)
    try:
        with conn:
            with conn.cursor() as cur:
                # Delete stale chunks ONLY for this document & target_pages that are not in new_ids
                if new_ids:
                    cur.execute(
                        """
                        DELETE FROM chunks
                        WHERE document_id = %s
                          AND page_numbers && %s::int[]
                          AND NOT (chunk_id = ANY(%s::varchar[]));
                        """,
                        (document_id, target_list, new_ids),
                    )
                    deleted_stale = cur.rowcount
                    execute_values(
                        cur,
                        CHUNK_UPSERT_SQL,
                        [_chunk_to_tuple(ch) for ch in valid_updates],
                        page_size=200,
                    )
                else:
                    cur.execute(
                        """
                        DELETE FROM chunks
                        WHERE document_id = %s
                          AND page_numbers && %s::int[];
                        """,
                        (document_id, target_list),
                    )
                    deleted_stale = cur.rowcount
        return {
            "document_id": document_id,
            "target_pages": target_list,
            "deleted_stale_count": deleted_stale,
            "upserted_count": len(valid_updates),
        }
    finally:
        conn.close()


_FTS_STOPWORDS = frozenset({
    "what", "was", "were", "which", "where", "when", "who", "why", "how",
    "does", "did", "do", "is", "are", "am", "be", "been", "being",
    "have", "has", "had", "the", "a", "an", "and", "or", "but",
    "in", "on", "at", "to", "for", "of", "from", "by", "with", "into",
    "under", "across", "between", "versus", "vs", "against", "compared", "compare",
    "about", "its", "their", "that", "this", "these", "those",
    "many", "much", "until", "must", "not", "only", "both", "each", "same",
    "show", "shown", "explain", "describe", "identify", "list", "treat",
    "exact", "exactly", "difference", "please", "directly", "separately",
    "using", "based",
})


def _build_fts_or_query(query_text):
    """Extract clean alphanumeric terms into a safe websearch_to_tsquery OR expression."""
    tokens = re.findall(r"[A-Za-z0-9]+", str(query_text or "").lower())
    kept = []
    seen = set()
    for tok in tokens:
        if tok in _FTS_STOPWORDS:
            continue
        if len(tok) <= 1 and not tok.isdigit():
            continue
        if tok not in seen:
            seen.add(tok)
            kept.append(tok)
    if not kept:
        return str(query_text or "").strip()
    return " OR ".join(kept)


def search_chunks_full_text(
    query_text,
    limit=10,
    content_type=None,
    document_id=None,
    env_path=None,
    conn=None,
    allowed_document_ids=None,
):
    """Run parameterized PostgreSQL English full-text search returning ranked chunks + metadata."""
    clean_query = str(query_text or "").strip()
    if not clean_query:
        return []
    or_query = _build_fts_or_query(clean_query)
    raw_anchors = re.findall(
        r"\b(?:figure|fig\.?|table|note|section|chart|appendix|schedule|exhibit)\s+\d+[a-z]?\b",
        clean_query,
        flags=re.IGNORECASE,
    )
    anchors = []
    for anc in raw_anchors:
        norm_a = re.sub(r"\s+", " ", anc.replace(".", "").strip())
        if norm_a.lower() not in {x.lower() for x in anchors}:
            anchors.append(norm_a)
        if len(anchors) >= 3:
            break
    # Also boost contiguous two-word noun/concept phrases from non-stopword query words
    clean_words = [
        w for w in re.findall(r"[A-Za-z0-9]+", clean_query.lower())
        if w not in _FTS_STOPWORDS and (len(w) > 1 or w.isdigit())
    ]
    anchor_lowers = {a.lower() for a in anchors}
    bigrams = []
    for i in range(len(clean_words) - 1):
        bg = f"{clean_words[i]} {clean_words[i + 1]}"
        if bg not in anchor_lowers and bg not in bigrams and not (clean_words[i].isdigit() and clean_words[i + 1].isdigit()):
            bigrams.append(bg)
        if len(bigrams) >= 25:
            break

    owns_conn = conn is None
    active_conn = conn if conn is not None else get_connection(env_path=env_path)
    try:
        with active_conn.cursor() as cur:
            clauses = ["to_tsvector('english', content) @@ websearch_to_tsquery('english', %s)"]
            filter_params = []
            if content_type:
                clauses.append("content_type = %s")
                filter_params.append(content_type)
            if document_id:
                clauses.append("document_id = %s")
                filter_params.append(document_id)
            if allowed_document_ids is not None:
                allowed_list = sorted({str(d).strip() for d in allowed_document_ids if str(d or "").strip()})
                if not allowed_list:
                    return []
                clauses.append("document_id = ANY(%s::varchar[])")
                filter_params.append(allowed_list)

            anchor_boost_sql = ""
            anchor_params = []
            for anc in anchors:
                anchor_boost_sql += "\n                        + 2.5 * COALESCE(ts_rank(to_tsvector('english', content), phraseto_tsquery('english', %s), 32), 0.0)"
                anchor_params.append(anc)
            for bg in bigrams:
                anchor_boost_sql += "\n                        + 1.2 * COALESCE(ts_rank(to_tsvector('english', content), phraseto_tsquery('english', %s), 32), 0.0)"
                anchor_params.append(bg)

            sql_q = f"""
                SELECT
                    chunk_id,
                    parent_id,
                    document_id,
                    content_type,
                    chunk_type,
                    section_title,
                    page_numbers,
                    quality_status,
                    (
                        ts_rank(to_tsvector('english', content), websearch_to_tsquery('english', %s), 32)
                        + COALESCE(ts_rank(to_tsvector('english', content), plainto_tsquery('english', %s), 32), 0.0){anchor_boost_sql}
                    ) AS rank_score,
                    left(content, 240) AS preview
                FROM chunks
                WHERE {' AND '.join(clauses)}
                ORDER BY rank_score DESC, page_numbers ASC, chunk_id ASC
                LIMIT %s;
            """
            exec_params = [or_query, clean_query] + anchor_params + [or_query] + filter_params + [int(limit)]
            cur.execute(sql_q, exec_params)
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in rows]
    finally:
        if owns_conn:
            active_conn.close()


def fetch_chunks_for_indexing(document_id=None, env_path=None):
    """Fetch all eligible PostgreSQL chunks deterministically for vector indexing."""
    conn = get_connection(env_path=env_path)
    try:
        with conn.cursor() as cur:
            clauses = ["content IS NOT NULL", "length(btrim(content)) > 0"]
            params = []
            if document_id:
                clauses.append("document_id = %s")
                params.append(str(document_id))

            query = f"""
                SELECT
                    chunk_id,
                    parent_id,
                    document_id,
                    content_type,
                    chunk_type,
                    content,
                    wordpiece_count,
                    section_title,
                    page_numbers,
                    quality_status,
                    chunking_version,
                    updated_at
                FROM chunks
                WHERE {' AND '.join(clauses)}
                ORDER BY document_id ASC, chunk_id ASC;
            """
            cur.execute(query, params)
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            results = []
            for row in rows:
                rec = dict(zip(cols, row))
                if rec.get("updated_at") is not None:
                    rec["updated_at"] = rec["updated_at"].isoformat()
                results.append(rec)
            return results
    finally:
        conn.close()


_CHUNK_WITH_DOC_SELECT = """
    SELECT
        c.chunk_id,
        c.parent_id,
        c.document_id,
        d.original_filename,
        d.document_type,
        d.metadata AS document_metadata,
        c.content_type,
        c.chunk_type,
        c.content,
        c.wordpiece_count,
        c.section_title,
        c.section_path,
        c.page_numbers,
        c.source_element_ids,
        c.source_references,
        c.bounding_boxes,
        c.relationships,
        c.quality_status,
        c.extraction_provenance,
        c.chunking_version,
        c.updated_at
    FROM chunks c
    LEFT JOIN documents d ON d.document_id = c.document_id
"""


def _rows_to_chunk_dicts(rows, cols):
    """Convert raw psycopg2 chunk+document join rows into clean serialized dictionaries."""
    out = []
    for row in rows:
        rec = dict(zip(cols, row))
        if rec.get("updated_at") is not None:
            rec["updated_at"] = rec["updated_at"].isoformat()
        out.append(rec)
    return out


def fetch_document_metadata_catalog(env_path=None, conn=None):
    """Fetch document-level metadata plus representative email/date chunk source_references per document."""
    owns_conn = conn is None
    active_conn = conn if conn is not None else get_connection(env_path=env_path)
    try:
        with active_conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    d.document_id,
                    d.original_filename,
                    d.document_type,
                    COALESCE(
                        d.total_pages,
                        (SELECT MAX(p) FROM chunks c2, unnest(c2.page_numbers) AS p WHERE c2.document_id = d.document_id)
                    ) AS total_pages,
                    d.metadata AS document_metadata,
                    d.created_at,
                    d.updated_at,
                    COALESCE(c_meta.sample_source_refs, '{}'::jsonb) AS sample_source_refs
                FROM documents d
                LEFT JOIN LATERAL (
                    SELECT c.source_references AS sample_source_refs
                    FROM chunks c
                    WHERE c.document_id = d.document_id
                      AND (
                          c.source_references ?| ARRAY[
                              'sender', 'from', 'to', 'recipients', 'email_subject', 'subject',
                              'date', 'sent_date', 'document_date', 'publication_date',
                              'message_id', 'in_reply_to', 'references', 'thread_id'
                          ]
                      )
                    ORDER BY c.chunk_id ASC
                    LIMIT 1
                ) c_meta ON TRUE
                ORDER BY d.document_id ASC;
                """
            )
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            out = []
            for row in rows:
                rec = dict(zip(cols, row))
                if rec.get("created_at") is not None:
                    rec["created_at"] = rec["created_at"].isoformat()
                if rec.get("updated_at") is not None:
                    rec["updated_at"] = rec["updated_at"].isoformat()
                out.append(rec)
            return out
    finally:
        if owns_conn:
            active_conn.close()


def fetch_chunks_by_ids(chunk_ids, env_path=None, conn=None):
    """Fetch full chunk rows and metadata from PostgreSQL keyed by chunk_id."""
    if not chunk_ids:
        return {}
    clean_ids = [str(cid) for cid in chunk_ids]
    owns_conn = conn is None
    active_conn = conn if conn is not None else get_connection(env_path=env_path)
    try:
        with active_conn.cursor() as cur:
            cur.execute(
                _CHUNK_WITH_DOC_SELECT + "\nWHERE c.chunk_id = ANY(%s::varchar[]);",
                (clean_ids,),
            )
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            return {rec["chunk_id"]: rec for rec in _rows_to_chunk_dicts(rows, cols)}
    finally:
        if owns_conn:
            active_conn.close()


def fetch_chunks_by_document_pages(doc_page_pairs, content_type=None, env_path=None, conn=None):
    """Fetch full chunk rows for exact (document_id, physical_page_number) pairs without modifying indexes."""
    clean_pairs = sorted({
        (str(doc_id).strip(), int(pg))
        for doc_id, pg in (doc_page_pairs or [])
        if str(doc_id or "").strip() and int(pg) >= 1
    })
    if not clean_pairs:
        return []
    owns_conn = conn is None
    active_conn = conn if conn is not None else get_connection(env_path=env_path)
    try:
        with active_conn.cursor() as cur:
            pair_clauses = []
            params = []
            for did, pg in clean_pairs:
                pair_clauses.append("(c.document_id = %s AND %s = ANY(c.page_numbers))")
                params.extend([did, pg])
            where_sql = "(" + " OR ".join(pair_clauses) + ")"
            if content_type:
                where_sql += " AND c.content_type = %s"
                params.append(content_type)
            cur.execute(
                _CHUNK_WITH_DOC_SELECT + f"\nWHERE {where_sql}\nORDER BY c.document_id ASC, c.page_numbers ASC, c.chunk_id ASC;",
                params,
            )
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            return _rows_to_chunk_dicts(rows, cols)
    finally:
        if owns_conn:
            active_conn.close()


def fetch_related_chunks_batch(
    parent_ids=None,
    chunk_ids=None,
    doc_section_pairs=None,
    email_doc_ids=None,
    env_path=None,
    conn=None,
):
    """Fetch parent, sibling, same-section, and same-email candidate chunks in one parameterized query."""
    clean_parents = sorted({str(p).strip() for p in (parent_ids or []) if str(p or "").strip()})
    clean_cids = sorted({str(c).strip() for c in (chunk_ids or []) if str(c or "").strip()})
    clean_pairs = sorted({
        (str(doc_id).strip(), str(sec).strip())
        for doc_id, sec in (doc_section_pairs or [])
        if str(doc_id or "").strip() and str(sec or "").strip()
    })
    clean_email_docs = sorted({str(d).strip() for d in (email_doc_ids or []) if str(d or "").strip()})

    where_clauses = []
    params = []
    if clean_parents:
        where_clauses.append("c.parent_id = ANY(%s::varchar[])")
        params.append(clean_parents)
    if clean_cids:
        where_clauses.append("c.chunk_id = ANY(%s::varchar[])")
        params.append(clean_cids)
    for doc_id, sec in clean_pairs:
        where_clauses.append("(c.document_id = %s AND c.section_title = %s)")
        params.extend([doc_id, sec])
    if clean_email_docs:
        where_clauses.append("c.document_id = ANY(%s::varchar[])")
        params.append(clean_email_docs)

    if not where_clauses:
        return []

    owns_conn = conn is None
    active_conn = conn if conn is not None else get_connection(env_path=env_path)
    try:
        with active_conn.cursor() as cur:
            sql_q = (
                _CHUNK_WITH_DOC_SELECT
                + f"\nWHERE ({' OR '.join(where_clauses)})\n"
                + "ORDER BY c.document_id ASC, c.page_numbers ASC, c.parent_id ASC, c.chunk_id ASC;"
            )
            cur.execute(sql_q, params)
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            return _rows_to_chunk_dicts(rows, cols)
    finally:
        if owns_conn:
            active_conn.close()


def fetch_email_thread_chunks(exclude_document_ids=None, limit=100, env_path=None, conn=None):
    """Fetch stored email chunks eligible for explicit Message-ID/In-Reply-To/References thread linking."""
    clean_excludes = sorted({str(d).strip() for d in (exclude_document_ids or []) if str(d or "").strip()})
    owns_conn = conn is None
    active_conn = conn if conn is not None else get_connection(env_path=env_path)
    try:
        with active_conn.cursor() as cur:
            clauses = [
                "(LOWER(COALESCE(d.document_type, '')) IN ('eml', 'email') OR c.source_references ? 'message_id' OR d.metadata ? 'message_id')"
            ]
            params = []
            if clean_excludes:
                clauses.append("NOT (c.document_id = ANY(%s::varchar[]))")
                params.append(clean_excludes)
            params.append(int(limit))
            sql_q = (
                _CHUNK_WITH_DOC_SELECT
                + f"\nWHERE {' AND '.join(clauses)}\n"
                + "ORDER BY c.created_at ASC, c.document_id ASC, c.chunk_id ASC\nLIMIT %s;"
            )
            cur.execute(sql_q, params)
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            return _rows_to_chunk_dicts(rows, cols)
    finally:
        if owns_conn:
            active_conn.close()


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


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Stage 11 PostgreSQL Storage and Validation")
    parser.add_argument("--init-only", action="store_true", help="Initialize database schema only")
    parser.add_argument("--ingest", action="store_true", help="Run idempotent Stage 10 chunk ingestion")
    parser.add_argument("--validate", action="store_true", help="Run full Stage 11 validation suite")
    args = parser.parse_args()

    cfg = config.get_database_config()
    print("Database target:", cfg["masked_url"] or "(unconfigured)")
    if cfg["error"]:
        print("Configuration check:", cfg["error"])
        raise SystemExit(2)

    if args.init_only:
        ensure_database_exists()
        c = get_connection()
        try:
            initialize_schema(c)
            print("Schema initialized successfully.")
        finally:
            c.close()
    elif args.ingest:
        print(json.dumps(ingest_chunks(), indent=2))
    else:
        res = run_stage11_validation()
        print(json.dumps(res, indent=2))
        raise SystemExit(0 if res["overall_pass"] else 1)
