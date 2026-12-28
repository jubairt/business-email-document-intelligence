"""Stage 11: PostgreSQL Storage, Transactional Ingestion, Indexing, and Readback Verification."""

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import time
from urllib.parse import urlparse, urlunparse

import psutil
import psycopg2
from psycopg2 import sql
from psycopg2.extras import Json, execute_values

import config


logger = logging.getLogger(__name__)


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
    """
    CREATE TABLE IF NOT EXISTS chunk_override_audit (
        audit_id BIGSERIAL PRIMARY KEY,
        chunk_id VARCHAR(128) NOT NULL,
        document_id VARCHAR(128) NOT NULL,
        page_numbers INTEGER[] NOT NULL,
        operation VARCHAR(64) NOT NULL,
        override_reason TEXT NOT NULL,
        authorized_by TEXT,
        previous_quality_status JSONB,
        previous_content_sha256 VARCHAR(64),
        new_content_sha256 VARCHAR(64),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_chunk_override_audit_chunk_id ON chunk_override_audit (chunk_id);",
    "CREATE INDEX IF NOT EXISTS idx_chunk_override_audit_document_id ON chunk_override_audit (document_id);",
    """
    CREATE TABLE IF NOT EXISTS table_row_search (
        row_id VARCHAR(128) PRIMARY KEY,
        parent_chunk_id VARCHAR(128) NOT NULL REFERENCES chunks(chunk_id) ON DELETE CASCADE,
        parent_table_id VARCHAR(128) NOT NULL,
        document_id VARCHAR(128) NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
        page_numbers INTEGER[] NOT NULL,
        pdf_page_position INTEGER,
        printed_page_number TEXT,
        table_title TEXT,
        section_title TEXT,
        units TEXT,
        column_names JSONB NOT NULL DEFAULT '[]'::jsonb,
        row_order INTEGER NOT NULL,
        row_label TEXT,
        row_values JSONB NOT NULL DEFAULT '{}'::jsonb,
        searchable_text TEXT NOT NULL,
        source_element_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
        source_references JSONB NOT NULL DEFAULT '{}'::jsonb,
        relationships JSONB NOT NULL DEFAULT '{}'::jsonb,
        content_sha256 VARCHAR(64) NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_table_row_search_parent_chunk ON table_row_search (parent_chunk_id);",
    "CREATE INDEX IF NOT EXISTS idx_table_row_search_document_id ON table_row_search (document_id);",
    "CREATE INDEX IF NOT EXISTS idx_table_row_search_page_numbers_gin ON table_row_search USING GIN (page_numbers);",
    "CREATE INDEX IF NOT EXISTS idx_table_row_search_fts ON table_row_search USING GIN (to_tsvector('english', searchable_text));",
    """
    ALTER TABLE table_row_search
    ADD COLUMN IF NOT EXISTS weighted_tsv tsvector
    GENERATED ALWAYS AS (
        setweight(to_tsvector('english', coalesce(row_label, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(table_title, '') || ' ' || coalesce(section_title, '')), 'B') ||
        setweight(to_tsvector('english', searchable_text), 'C')
    ) STORED;
    """,
    "CREATE INDEX IF NOT EXISTS idx_table_row_search_weighted_tsv ON table_row_search USING GIN (weighted_tsv);",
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

    # Referential integrity for diagram/visual chunks
    src_eids = chunk.get("source_element_ids") or []
    if isinstance(src_eids, list) and len(src_eids) != len(set(str(x) for x in src_eids)):
        return False, "Field 'source_element_ids' contains duplicate element IDs."

    bboxes = chunk.get("bounding_boxes") or []
    bb_eids = {str(b["element_id"]) for b in bboxes if isinstance(b, dict) and b.get("element_id")}
    if bb_eids:
        if len(bb_eids) != sum(1 for b in bboxes if isinstance(b, dict) and b.get("element_id")):
            return False, "Field 'bounding_boxes' contains duplicate element_id values."
        rels = chunk.get("relationships") or {}
        for edge in (rels.get("visual_edges") or []):
            if not isinstance(edge, dict):
                continue
            for end_key in ("source_id", "target_id"):
                end_val = edge.get(end_key)
                if end_val is not None and str(end_val) not in bb_eids:
                    return False, f"Relationship {end_key}='{end_val}' does not reference a valid element_id."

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


_CHUNK_UPSERT_BASE = """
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
        updated_at = NOW()"""

# Default upsert SQL physically blocks overwriting human_verified=true rows at the SQL layer.
CHUNK_UPSERT_SQL = (
    _CHUNK_UPSERT_BASE
    + "\n    WHERE COALESCE((chunks.quality_status->>'human_verified')::boolean, false) = false;\n"
)

# Explicit override SQL is used ONLY when allow_verified_override=True with a logged audit trail.
CHUNK_UPSERT_OVERRIDE_SQL = _CHUNK_UPSERT_BASE + ";\n"


def _sha256_text(text):
    """Return SHA-256 hex digest of a text string (or None if None)."""
    if text is None:
        return None
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def _validate_override_args(allow_verified_override, override_reason):
    """Require an explicit, non-empty reason whenever verified-record override is requested."""
    if allow_verified_override and not str(override_reason or "").strip():
        raise ValueError("allow_verified_override=True requires a non-empty override_reason.")


def _fetch_verified_chunks_for_update(cur, chunk_ids):
    """Lock and return existing human_verified=true rows matching chunk_ids."""
    if not chunk_ids:
        return {}
    cur.execute(
        """
        SELECT chunk_id, document_id, page_numbers, quality_status, content
        FROM chunks
        WHERE chunk_id = ANY(%s::varchar[])
          AND COALESCE((quality_status->>'human_verified')::boolean, false) = true
        FOR UPDATE;
        """,
        ([str(cid) for cid in chunk_ids],),
    )
    rows = {}
    for cid, doc_id, pages, qstatus, content in cur.fetchall():
        rows[cid] = {
            "chunk_id": cid,
            "document_id": doc_id,
            "page_numbers": pages,
            "quality_status": qstatus,
            "content": content,
        }
    return rows


def _record_override_audit(cur, existing_row, new_content, operation, override_reason, authorized_by):
    """Insert an append-only audit record for an authorized override of a human-verified chunk."""
    cur.execute(
        """
        INSERT INTO chunk_override_audit (
            chunk_id, document_id, page_numbers, operation,
            override_reason, authorized_by, previous_quality_status,
            previous_content_sha256, new_content_sha256
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
        """,
        (
            existing_row["chunk_id"],
            existing_row["document_id"],
            existing_row["page_numbers"],
            str(operation),
            str(override_reason).strip(),
            str(authorized_by).strip() if authorized_by else None,
            Json(existing_row.get("quality_status") or {}),
            _sha256_text(existing_row.get("content")),
            _sha256_text(new_content),
        ),
    )


def _filter_or_audit_batch(cur, batch, operation, allow_verified_override, override_reason, authorized_by):
    """Protect human_verified=true chunks from overwrite or record an authorized override audit trail."""
    verified_map = _fetch_verified_chunks_for_update(cur, [ch["chunk_id"] for ch in batch])
    if not verified_map:
        return batch, [], []

    if not allow_verified_override:
        allowed = []
        blocked_ids = []
        for ch in batch:
            cid = str(ch["chunk_id"])
            if cid in verified_map:
                existing = verified_map[cid]
                blocked_ids.append(cid)
                logger.warning(
                    "Blocked automatic overwrite of human-verified chunk_id=%s (document_id=%s, pages=%s, operation=%s)",
                    cid,
                    existing["document_id"],
                    existing["page_numbers"],
                    operation,
                )
            else:
                allowed.append(ch)
        return allowed, blocked_ids, []

    overridden_ids = []
    for ch in batch:
        cid = str(ch["chunk_id"])
        if cid in verified_map:
            existing = verified_map[cid]
            _record_override_audit(cur, existing, ch.get("content"), operation, override_reason, authorized_by)
            overridden_ids.append(cid)
            logger.info(
                "Authorized override of human-verified chunk_id=%s (document_id=%s, pages=%s, operation=%s, reason=%s)",
                cid,
                existing["document_id"],
                existing["page_numbers"],
                operation,
                str(override_reason).strip(),
            )
    return batch, [], overridden_ids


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


def get_document_status_summary(document_id, env_path=None, conn=None):
    """Return document metadata and actual stored chunk count for safe recovery checks."""
    clean_id = str(document_id or "").strip()
    if not clean_id:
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
                    d.metadata,
                    (SELECT COUNT(*) FROM chunks c WHERE c.document_id = d.document_id) AS chunk_count
                FROM documents d
                WHERE d.document_id = %s
                LIMIT 1;
                """,
                (clean_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        if owns_conn:
            active_conn.close()


def ingest_document_chunks(
    doc_row,
    chunks,
    batch_size=DEFAULT_BATCH_SIZE,
    env_path=None,
    allow_verified_override=False,
    override_reason=None,
    authorized_by=None,
):
    """Validate and store a single document plus its chunks in PostgreSQL without overwriting human-verified records."""
    _validate_override_args(allow_verified_override, override_reason)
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
    protected_chunk_ids = []
    overridden_chunk_ids = []
    upsert_sql = CHUNK_UPSERT_OVERRIDE_SQL if allow_verified_override else CHUNK_UPSERT_SQL
    try:
        initialize_schema(conn)
        with conn:
            with conn.cursor() as cur:
                _upsert_document_row(cur, doc_row)
                for start in range(0, len(valid_chunks), batch_size):
                    batch = valid_chunks[start : start + batch_size]
                    allowed_batch, blocked_ids, overridden_ids = _filter_or_audit_batch(
                        cur,
                        batch,
                        "ingest_document_chunks",
                        allow_verified_override,
                        override_reason,
                        authorized_by,
                    )
                    protected_chunk_ids.extend(blocked_ids)
                    overridden_chunk_ids.extend(overridden_ids)
                    if allowed_batch:
                        tuples = [_chunk_to_tuple(ch) for ch in allowed_batch]
                        execute_values(cur, upsert_sql, tuples, page_size=batch_size)
                        chunks_upserted += len(allowed_batch)
    finally:
        conn.close()

    return {
        "document_id": doc_row["document_id"],
        "chunks_upserted": chunks_upserted,
        "protected_skipped_count": len(protected_chunk_ids),
        "protected_chunk_ids": protected_chunk_ids,
        "overridden_verified_count": len(overridden_chunk_ids),
        "overridden_chunk_ids": overridden_chunk_ids,
        "failed_records_count": len(failed_records),
        "failed_records": failed_records,
    }


def ingest_chunks(
    all_chunks_path=None,
    canonical_index_path=None,
    batch_size=DEFAULT_BATCH_SIZE,
    env_path=None,
    allow_verified_override=False,
    override_reason=None,
    authorized_by=None,
):
    """Validate and idempotently ingest Stage 10 chunks into PostgreSQL while protecting human-verified records."""
    _validate_override_args(allow_verified_override, override_reason)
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
    protected_chunk_ids = []
    overridden_chunk_ids = []
    upsert_sql = CHUNK_UPSERT_OVERRIDE_SQL if allow_verified_override else CHUNK_UPSERT_SQL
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
            try:
                with conn:
                    with conn.cursor() as cur:
                        allowed_batch, blocked_ids, overridden_ids = _filter_or_audit_batch(
                            cur,
                            batch,
                            "ingest_chunks",
                            allow_verified_override,
                            override_reason,
                            authorized_by,
                        )
                        if allowed_batch:
                            tuples = [_chunk_to_tuple(ch) for ch in allowed_batch]
                            execute_values(cur, upsert_sql, tuples, page_size=batch_size)
                            chunks_upserted += len(allowed_batch)
                        protected_chunk_ids.extend(blocked_ids)
                        overridden_chunk_ids.extend(overridden_ids)
            except Exception as batch_exc:
                # Fall back to single-row isolated transactions for this failed batch so valid rows still succeed
                for row_idx, ch in enumerate(batch):
                    try:
                        with conn:
                            with conn.cursor() as cur:
                                allowed_single, blocked_single, overridden_single = _filter_or_audit_batch(
                                    cur,
                                    [ch],
                                    "ingest_chunks",
                                    allow_verified_override,
                                    override_reason,
                                    authorized_by,
                                )
                                if allowed_single:
                                    execute_values(cur, upsert_sql, [_chunk_to_tuple(ch)], page_size=1)
                                    chunks_upserted += 1
                                protected_chunk_ids.extend(blocked_single)
                                overridden_chunk_ids.extend(overridden_single)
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
        "protected_skipped_count": len(protected_chunk_ids),
        "protected_chunk_ids": protected_chunk_ids,
        "overridden_verified_count": len(overridden_chunk_ids),
        "overridden_chunk_ids": overridden_chunk_ids,
        "failed_records_count": len(failed_records),
        "failed_records": failed_records,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "rss_memory_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
    }


def update_chunks_for_pages(
    document_id,
    target_pages,
    updated_chunks,
    env_path=None,
    allow_verified_override=False,
    override_reason=None,
    authorized_by=None,
):
    """Atomically replace unverified chunks belonging to target_pages while protecting human-verified chunks."""
    _validate_override_args(allow_verified_override, override_reason)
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
    upsert_sql = CHUNK_UPSERT_OVERRIDE_SQL if allow_verified_override else CHUNK_UPSERT_SQL
    conn = get_connection(env_path=env_path)
    protected_chunk_ids = []
    overridden_chunk_ids = []
    deleted_stale = 0
    upserted_count = 0
    try:
        initialize_schema(conn)
        with conn:
            with conn.cursor() as cur:
                # Lock all existing human-verified chunks on target_pages
                cur.execute(
                    """
                    SELECT chunk_id, document_id, page_numbers, quality_status, content
                    FROM chunks
                    WHERE document_id = %s
                      AND page_numbers && %s::int[]
                      AND COALESCE((quality_status->>'human_verified')::boolean, false) = true
                    FOR UPDATE;
                    """,
                    (document_id, target_list),
                )
                verified_on_pages = {
                    row[0]: {
                        "chunk_id": row[0],
                        "document_id": row[1],
                        "page_numbers": row[2],
                        "quality_status": row[3],
                        "content": row[4],
                    }
                    for row in cur.fetchall()
                }

                # Handle stale deletions (never delete verified chunks unless allow_verified_override=True)
                if new_ids:
                    stale_verified = [cid for cid in verified_on_pages if cid not in new_ids]
                    if not allow_verified_override:
                        for cid in stale_verified:
                            logger.warning(
                                "Blocked deletion of human-verified chunk_id=%s (document_id=%s, pages=%s, operation=update_chunks_for_pages)",
                                cid,
                                document_id,
                                target_list,
                            )
                            protected_chunk_ids.append(cid)
                        cur.execute(
                            """
                            DELETE FROM chunks
                            WHERE document_id = %s
                              AND page_numbers && %s::int[]
                              AND NOT (chunk_id = ANY(%s::varchar[]))
                              AND COALESCE((quality_status->>'human_verified')::boolean, false) = false;
                            """,
                            (document_id, target_list, new_ids),
                        )
                        deleted_stale = cur.rowcount
                    else:
                        for cid in stale_verified:
                            _record_override_audit(
                                cur,
                                verified_on_pages[cid],
                                None,
                                "update_chunks_for_pages_delete",
                                override_reason,
                                authorized_by,
                            )
                            overridden_chunk_ids.append(cid)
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

                    allowed_updates, blocked_ids, overridden_upd_ids = _filter_or_audit_batch(
                        cur,
                        valid_updates,
                        "update_chunks_for_pages",
                        allow_verified_override,
                        override_reason,
                        authorized_by,
                    )
                    for cid in blocked_ids:
                        if cid not in protected_chunk_ids:
                            protected_chunk_ids.append(cid)
                    overridden_chunk_ids.extend(overridden_upd_ids)
                    if allowed_updates:
                        execute_values(
                            cur,
                            upsert_sql,
                            [_chunk_to_tuple(ch) for ch in allowed_updates],
                            page_size=200,
                        )
                        upserted_count = len(allowed_updates)
                else:
                    if not allow_verified_override:
                        for cid in verified_on_pages:
                            logger.warning(
                                "Blocked deletion of human-verified chunk_id=%s (document_id=%s, pages=%s, operation=update_chunks_for_pages)",
                                cid,
                                document_id,
                                target_list,
                            )
                            protected_chunk_ids.append(cid)
                        cur.execute(
                            """
                            DELETE FROM chunks
                            WHERE document_id = %s
                              AND page_numbers && %s::int[]
                              AND COALESCE((quality_status->>'human_verified')::boolean, false) = false;
                            """,
                            (document_id, target_list),
                        )
                        deleted_stale = cur.rowcount
                    else:
                        for cid, existing in verified_on_pages.items():
                            _record_override_audit(
                                cur,
                                existing,
                                None,
                                "update_chunks_for_pages_delete",
                                override_reason,
                                authorized_by,
                            )
                            overridden_chunk_ids.append(cid)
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
            "upserted_count": upserted_count,
            "protected_skipped_count": len(protected_chunk_ids),
            "protected_chunk_ids": protected_chunk_ids,
            "overridden_verified_count": len(overridden_chunk_ids),
            "overridden_chunk_ids": overridden_chunk_ids,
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


TABLE_ROW_UPSERT_SQL = """
INSERT INTO table_row_search (
    row_id, parent_chunk_id, parent_table_id, document_id,
    page_numbers, pdf_page_position, printed_page_number,
    table_title, section_title, units, column_names,
    row_order, row_label, row_values, searchable_text,
    source_element_ids, source_references, relationships, content_sha256
) VALUES %s
ON CONFLICT (row_id) DO UPDATE SET
    parent_chunk_id = EXCLUDED.parent_chunk_id,
    parent_table_id = EXCLUDED.parent_table_id,
    document_id = EXCLUDED.document_id,
    page_numbers = EXCLUDED.page_numbers,
    pdf_page_position = EXCLUDED.pdf_page_position,
    printed_page_number = EXCLUDED.printed_page_number,
    table_title = EXCLUDED.table_title,
    section_title = EXCLUDED.section_title,
    units = EXCLUDED.units,
    column_names = EXCLUDED.column_names,
    row_order = EXCLUDED.row_order,
    row_label = EXCLUDED.row_label,
    row_values = EXCLUDED.row_values,
    searchable_text = EXCLUDED.searchable_text,
    source_element_ids = EXCLUDED.source_element_ids,
    source_references = EXCLUDED.source_references,
    relationships = EXCLUDED.relationships,
    content_sha256 = EXCLUDED.content_sha256,
    updated_at = NOW();
"""


def _parse_table_chunk_rows(content_text, headers_hint=None):
    """Parse structured row entries from a formatted table chunk without inventing missing values."""
    lines = [ln.rstrip() for ln in str(content_text or "").splitlines() if ln.strip()]
    table_title = None
    units = None
    cols = list(headers_hint) if headers_hint else []
    context_note = None
    cont_note = None
    in_rows = False
    parsed_rows = []

    for ln in lines:
        if ln.startswith("Table Title:"):
            table_title = ln[len("Table Title:"):].strip() or None
        elif ln.startswith("Units:"):
            units = ln[len("Units:"):].strip() or None
        elif ln.startswith("Context:"):
            context_note = ln[len("Context:"):].strip() or None
        elif ln.startswith("Cross-Page Continuation:"):
            cont_note = ln[len("Cross-Page Continuation:"):].strip() or None
        elif ln.startswith("Columns:"):
            if not cols:
                raw_c = ln[len("Columns:"):].strip()
                cols = [c.strip() for c in raw_c.split(" | ")]
        elif ln == "Rows:":
            in_rows = True
        elif ln.startswith("Footnotes:"):
            in_rows = False
        elif in_rows:
            m = re.match(r"^\s*(\d+)\.\s+(.*)$", ln)
            if not m:
                continue
            r_num = int(m.group(1))
            body = m.group(2)
            # Split strictly on " ; " produced by chunker._format_table_chunk_text
            pairs = body.split(" ; ")
            row_vals = {}
            ordered_vals = []
            for p_idx, pair in enumerate(pairs):
                if ": " in pair:
                    k, v = pair.split(": ", 1)
                    k = k.strip()
                    v = v.strip()
                elif pair.endswith(":"):
                    k = pair[:-1].strip()
                    v = ""
                else:
                    k = cols[p_idx] if p_idx < len(cols) else f"Col_{p_idx + 1}"
                    v = pair.strip()
                if k in row_vals:
                    k = f"{k} (Col {p_idx + 1})"
                row_vals[k] = v
                ordered_vals.append((k, v))
            if ordered_vals:
                row_label = ordered_vals[0][1] or None
                parsed_rows.append((r_num, row_label, row_vals, ordered_vals))

    return {
        "table_title": table_title,
        "units": units,
        "columns": cols,
        "context_note": context_note,
        "continuation_note": cont_note,
        "rows": parsed_rows,
    }


def extract_table_rows_from_chunk(chunk):
    """Build deterministic searchable row records from one authoritative table chunk.

    Preserves parent_chunk_id, parent_table_id, page references, grouped/repeated headers,
    units, blank cells (as ''), negative values, percentages, and cross-page metadata.
    """
    if not isinstance(chunk, dict) or chunk.get("content_type") != "table":
        return []
    cid = str(chunk.get("chunk_id") or "").strip()
    if not cid:
        return []

    rels = chunk.get("relationships") if isinstance(chunk.get("relationships"), dict) else {}
    srefs = chunk.get("source_references") if isinstance(chunk.get("source_references"), dict) else {}
    headers_hint = rels.get("headers_repeated") if isinstance(rels.get("headers_repeated"), list) else None
    parsed = _parse_table_chunk_rows(chunk.get("content") or "", headers_hint=headers_hint)
    if not parsed["rows"]:
        return []

    parent_table_id = str(chunk.get("parent_id") or cid)
    doc_id = str(chunk.get("document_id") or "")
    pg_nums = list(chunk.get("page_numbers") or [])
    pdf_pg = srefs.get("pdf_page_position")
    if pdf_pg is None and pg_nums:
        pdf_pg = int(pg_nums[0])
    prt_pg = srefs.get("printed_page_number")
    prt_pg_str = str(prt_pg) if prt_pg is not None else None

    table_title = parsed["table_title"] or chunk.get("section_title")
    section_title = chunk.get("section_title")
    units = parsed["units"] or rels.get("units")
    cols = parsed["columns"]
    src_eids = list(chunk.get("source_element_ids") or [])

    row_records = []
    for r_num, row_label, row_vals, ordered_vals in parsed["rows"]:
        raw_id_str = "|".join([
            cid,
            str(r_num),
            str(row_label or ""),
            json.dumps(ordered_vals, ensure_ascii=False),
        ])
        row_id = "trow_" + hashlib.sha256(raw_id_str.encode("utf-8")).hexdigest()[:16]

        lines = []
        if row_label:
            lines.append(f"Row: {row_label}")
        if table_title:
            lines.append(f"Table Title: {table_title}")
        if section_title and section_title != table_title:
            lines.append(f"Section: {section_title}")
        if units:
            lines.append(f"Units: {units}")
        if parsed["context_note"]:
            lines.append(f"Context: {parsed['context_note']}")
        if parsed["continuation_note"]:
            lines.append(f"Cross-Page Continuation: {parsed['continuation_note']}")
        for k, v in ordered_vals:
            if v != "":
                lines.append(f"{k}: {v}")
        searchable_text = "\n".join(lines).strip()
        content_sha = hashlib.sha256(searchable_text.encode("utf-8")).hexdigest()

        row_rels = {
            "parent_table_index": rels.get("table_index"),
            "part_index": rels.get("part_index"),
            "total_parts": rels.get("total_parts"),
        }
        for rk in (
            "grouped_headers",
            "original_headers",
            "table_continuation_group_id",
            "continuation_from_page",
            "continuation_to_page",
            "is_continuation",
            "header_repeated",
            "source_page_positions",
            "cross_page_continuation",
        ):
            if rk in rels and rels[rk] is not None:
                row_rels[rk] = rels[rk]

        row_records.append({
            "row_id": row_id,
            "parent_chunk_id": cid,
            "parent_table_id": parent_table_id,
            "document_id": doc_id,
            "page_numbers": pg_nums,
            "pdf_page_position": int(pdf_pg) if pdf_pg is not None else None,
            "printed_page_number": prt_pg_str,
            "table_title": table_title,
            "section_title": section_title,
            "units": units,
            "column_names": cols,
            "row_order": r_num,
            "row_label": row_label,
            "row_values": row_vals,
            "searchable_text": searchable_text,
            "source_element_ids": src_eids,
            "source_references": srefs,
            "relationships": row_rels,
            "content_sha256": content_sha,
        })
    return row_records


def sync_table_row_search(document_id=None, env_path=None, conn=None, batch_size=DEFAULT_BATCH_SIZE):
    """Idempotently extract, upsert, and clean stale rows in table_row_search from authoritative chunks."""
    own_conn = conn is None
    db_conn = get_connection(env_path=env_path) if own_conn else conn
    try:
        initialize_schema(db_conn)
        with db_conn:
            with db_conn.cursor() as cur:
                if document_id:
                    cur.execute(
                        """
                        SELECT chunk_id, parent_id, document_id, content_type, chunk_type,
                               content, section_title, page_numbers, source_element_ids,
                               source_references, relationships
                        FROM chunks
                        WHERE content_type = 'table' AND document_id = %s
                        ORDER BY document_id, chunk_id;
                        """,
                        (str(document_id),),
                    )
                else:
                    cur.execute(
                        """
                        SELECT chunk_id, parent_id, document_id, content_type, chunk_type,
                               content, section_title, page_numbers, source_element_ids,
                               source_references, relationships
                        FROM chunks
                        WHERE content_type = 'table'
                        ORDER BY document_id, chunk_id;
                        """
                    )
                cols_sql = [
                    "chunk_id", "parent_id", "document_id", "content_type", "chunk_type",
                    "content", "section_title", "page_numbers", "source_element_ids",
                    "source_references", "relationships",
                ]
                tbl_chunks = [dict(zip(cols_sql, r)) for r in cur.fetchall()]

                all_rows = []
                for ch in tbl_chunks:
                    all_rows.extend(extract_table_rows_from_chunk(ch))

                # Determine existing row_ids in scope for stale cleanup
                if document_id:
                    cur.execute("SELECT row_id, content_sha256 FROM table_row_search WHERE document_id = %s;", (str(document_id),))
                else:
                    cur.execute("SELECT row_id, content_sha256 FROM table_row_search;")
                existing_map = {r[0]: r[1] for r in cur.fetchall()}

                target_ids = {r["row_id"] for r in all_rows}
                stale_ids = sorted(set(existing_map.keys()) - target_ids)
                deleted_count = 0
                if stale_ids:
                    cur.execute("DELETE FROM table_row_search WHERE row_id = ANY(%s);", (stale_ids,))
                    deleted_count = cur.rowcount

                to_upsert = [
                    r for r in all_rows
                    if existing_map.get(r["row_id"]) != r["content_sha256"]
                ]
                added_count = sum(1 for r in to_upsert if r["row_id"] not in existing_map)
                modified_count = sum(1 for r in to_upsert if r["row_id"] in existing_map)
                unchanged_count = len(all_rows) - len(to_upsert)

                if to_upsert:
                    tuples = [
                        (
                            r["row_id"],
                            r["parent_chunk_id"],
                            r["parent_table_id"],
                            r["document_id"],
                            r["page_numbers"],
                            r["pdf_page_position"],
                            r["printed_page_number"],
                            r["table_title"],
                            r["section_title"],
                            r["units"],
                            Json(r["column_names"]),
                            r["row_order"],
                            r["row_label"],
                            Json(r["row_values"]),
                            r["searchable_text"],
                            Json(r["source_element_ids"]),
                            Json(r["source_references"]),
                            Json(r["relationships"]),
                            r["content_sha256"],
                        )
                        for r in to_upsert
                    ]
                    execute_values(cur, TABLE_ROW_UPSERT_SQL, tuples, page_size=batch_size)

        return {
            "table_chunks_scanned": len(tbl_chunks),
            "total_rows": len(all_rows),
            "added_rows": added_count,
            "modified_rows": modified_count,
            "unchanged_rows": unchanged_count,
            "deleted_stale_rows": deleted_count,
        }
    finally:
        if own_conn:
            db_conn.close()


def fetch_table_rows_for_indexing(document_id=None, env_path=None, conn=None):
    """Fetch searchable table rows for incremental FAISS indexing."""
    own_conn = conn is None
    db_conn = get_connection(env_path=env_path) if own_conn else conn
    try:
        with db_conn.cursor() as cur:
            if document_id:
                cur.execute(
                    """
                    SELECT row_id, parent_chunk_id, parent_table_id, document_id,
                           page_numbers, pdf_page_position, printed_page_number,
                           table_title, section_title, row_order, row_label,
                           row_values, searchable_text, content_sha256
                    FROM table_row_search
                    WHERE document_id = %s
                    ORDER BY document_id, parent_chunk_id, row_order;
                    """,
                    (str(document_id),),
                )
            else:
                cur.execute(
                    """
                    SELECT row_id, parent_chunk_id, parent_table_id, document_id,
                           page_numbers, pdf_page_position, printed_page_number,
                           table_title, section_title, row_order, row_label,
                           row_values, searchable_text, content_sha256
                    FROM table_row_search
                    ORDER BY document_id, parent_chunk_id, row_order;
                    """
                )
            cols = [
                "row_id", "parent_chunk_id", "parent_table_id", "document_id",
                "page_numbers", "pdf_page_position", "printed_page_number",
                "table_title", "section_title", "row_order", "row_label",
                "row_values", "searchable_text", "content_sha256",
            ]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        if own_conn:
            db_conn.close()


def fetch_table_rows_by_ids(row_ids, env_path=None, conn=None):
    """Hydrate table_row_search records by row_id list."""
    ids = [str(x) for x in (row_ids or []) if x]
    if not ids:
        return {}
    own_conn = conn is None
    db_conn = get_connection(env_path=env_path) if own_conn else conn
    try:
        with db_conn.cursor() as cur:
            cur.execute(
                """
                SELECT row_id, parent_chunk_id, parent_table_id, document_id,
                       page_numbers, pdf_page_position, printed_page_number,
                       table_title, section_title, units, column_names,
                       row_order, row_label, row_values, searchable_text,
                       source_element_ids, source_references, relationships
                FROM table_row_search
                WHERE row_id = ANY(%s);
                """,
                (ids,),
            )
            cols = [
                "row_id", "parent_chunk_id", "parent_table_id", "document_id",
                "page_numbers", "pdf_page_position", "printed_page_number",
                "table_title", "section_title", "units", "column_names",
                "row_order", "row_label", "row_values", "searchable_text",
                "source_element_ids", "source_references", "relationships",
            ]
            return {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}
    finally:
        if own_conn:
            db_conn.close()


def search_table_rows_fts(
    query_text,
    top_k=10,
    document_id=None,
    allowed_document_ids=None,
    env_path=None,
    conn=None,
):
    """Run field-weighted PostgreSQL full-text search over table_row_search.

    Separates 4-digit reporting-year tokens from distinctive content/row tokens and
    weights row_label ('A') > table_title/section_title ('B') > remaining text ('C')
    so high-frequency years (e.g. 2024/2025) never drown out rare row labels (e.g. AAA/BBB).
    """
    clean_q = str(query_text or "").strip()
    if not clean_q:
        return []
    raw_tokens = re.findall(r"[A-Za-z0-9]{2,}", clean_q)
    stop = {
        "the", "and", "for", "was", "were", "what", "how", "much", "many", "who",
        "are", "with", "from", "that", "this", "which", "about", "into", "under",
        "did", "does", "has", "have", "had", "been", "being", "its", "their", "our",
        "percentage", "percent", "value", "amount", "total", "distribution",
        "invested", "securities", "rated", "consisted", "holdings", "profile",
        "exposure", "period", "year", "years", "previous", "current", "prior",
    }
    year_tokens = []
    content_tokens = []
    seen = set()
    for t in raw_tokens:
        tl = t.lower()
        if tl in stop or tl in seen:
            continue
        seen.add(tl)
        if re.fullmatch(r"(?:19|20)\d{2}", t):
            year_tokens.append(t)
        else:
            content_tokens.append(t)

    # Prefer distinctive content tokens for matching; fall back to years only if no content tokens exist
    match_tokens = content_tokens if content_tokens else year_tokens
    if not match_tokens:
        match_tokens = raw_tokens[:8]
    if not match_tokens:
        return []

    or_query = " | ".join(match_tokens[:12])
    # Preserve exact short uppercase codes (e.g., AAA, BBB, NWF) for IDF/exact row_label boost in SQL
    short_codes = [t for t in content_tokens if t.isupper() and 2 <= len(t) <= 8]

    clauses = ["weighted_tsv @@ to_tsquery('english', %s)"]
    params = [or_query]
    if document_id:
        clauses.append("document_id = %s")
        params.append(str(document_id))
    elif allowed_document_ids is not None:
        clauses.append("document_id = ANY(%s)")
        params.append([str(d) for d in allowed_document_ids])
    where_sql = " AND ".join(clauses)

    # Subtle exact-row-label bonus for short distinctive uppercase codes (e.g. AAA/BBB)
    # and bonus when queried reporting year appears in the row's columns/searchable_text
    rank_expr = "ts_rank_cd(ARRAY[0.1, 0.25, 0.5, 1.0], weighted_tsv, to_tsquery('english', %s))"
    exec_params = [or_query]
    if short_codes:
        rank_expr = (
            f"({rank_expr} + CASE WHEN upper(trim(coalesce(row_label, ''))) = ANY(%s) THEN 1.5 ELSE 0.0 END)"
        )
        exec_params.append([c.upper() for c in short_codes])
    if year_tokens:
        year_or = " | ".join(year_tokens[:4])
        rank_expr = (
            f"({rank_expr} + CASE WHEN to_tsvector('english', searchable_text) @@ to_tsquery('english', %s) THEN 0.05 ELSE 0.0 END)"
        )
        exec_params.append(year_or)

    sql_q = f"""
        SELECT row_id, parent_chunk_id, document_id, page_numbers,
               pdf_page_position, printed_page_number, row_label,
               {rank_expr} AS rank_score
        FROM table_row_search
        WHERE {where_sql}
        ORDER BY rank_score DESC, row_id ASC
        LIMIT %s;
    """
    exec_params = exec_params + params + [int(top_k)]

    own_conn = conn is None
    db_conn = get_connection(env_path=env_path) if own_conn else conn
    try:
        with db_conn.cursor() as cur:
            cur.execute(sql_q, exec_params)
            return [
                {
                    "row_id": r[0],
                    "parent_chunk_id": r[1],
                    "document_id": r[2],
                    "page_numbers": r[3],
                    "pdf_page_position": r[4],
                    "printed_page_number": r[5],
                    "row_label": r[6],
                    "rank_score": float(r[7] or 0.0),
                }
                for r in cur.fetchall()
            ]
    finally:
        if own_conn:
            db_conn.close()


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
        from tests.stage_validators import run_stage11_validation

        res = run_stage11_validation()
        print(json.dumps(res, indent=2))
        raise SystemExit(0 if res["overall_pass"] else 1)
