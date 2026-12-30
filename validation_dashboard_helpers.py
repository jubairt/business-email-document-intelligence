"""Read-only helpers for the Page-Level Extraction & Storage Validation Dashboard."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF

import database

PROJECT_DIR = Path(__file__).resolve().parent


def load_pdf_documents(env_path: str | Path | None = None) -> tuple[list[dict[str, Any]], str | None]:
    """Load PDF documents and per-page chunk summaries from PostgreSQL (read-only)."""
    try:
        conn = database.get_connection(env_path=env_path)
    except Exception as exc:
        return [], f"Database connection failed: {exc}"

    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT d.document_id, d.original_filename, d.document_type, d.source_hash,
                   d.source_file_reference, d.total_pages, d.metadata,
                   COUNT(c.chunk_id) AS stored_chunks
            FROM documents d
            LEFT JOIN chunks c ON c.document_id = d.document_id
            WHERE LOWER(COALESCE(d.document_type, '')) = 'pdf'
            GROUP BY d.document_id, d.original_filename, d.document_type, d.source_hash,
                     d.source_file_reference, d.total_pages, d.metadata
            ORDER BY d.total_pages DESC, d.original_filename ASC
            """
        )
        rows = cur.fetchall()
        docs: list[dict[str, Any]] = []
        for r in rows:
            meta = r[6] if isinstance(r[6], dict) else {}
            docs.append({
                "document_id": r[0],
                "original_filename": r[1],
                "document_type": r[2],
                "source_hash": r[3],
                "source_file_reference": r[4],
                "total_pages": int(r[5] or 0),
                "metadata": meta,
                "stored_chunks": int(r[7] or 0),
            })
        cur.close()
        return docs, None
    except Exception as exc:
        return [], f"Failed to query PDF documents: {exc}"
    finally:
        conn.close()


def load_document_page_index(document_id: str, total_pages: int, env_path: str | Path | None = None) -> tuple[dict[int, dict[str, Any]], str | None]:
    """Fetch per-page chunk counts, statuses, types, and extraction methods for filtering (1 query)."""
    page_index: dict[int, dict[str, Any]] = {
        pg: {
            "chunk_count": 0,
            "statuses": set(),
            "chunk_types": set(),
            "content_types": set(),
            "methods": set(),
        }
        for pg in range(1, max(1, total_pages) + 1)
    }
    try:
        conn = database.get_connection(env_path=env_path)
    except Exception as exc:
        return page_index, f"Database connection failed: {exc}"

    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT page_numbers, chunk_type, content_type,
                   COALESCE(quality_status->>'extraction_status', ''),
                   COALESCE(extraction_provenance->>'extraction_method', ''),
                   COALESCE(extraction_provenance->>'source_stage', ''),
                   COALESCE(quality_status->>'visual_reconstruction_status', '')
            FROM chunks
            WHERE document_id = %s
            """,
            (document_id,),
        )
        for pg_nums, ctype, cnt_type, ext_st, ext_m, src_st, vis_st in cur.fetchall():
            for pg in (pg_nums or []):
                pg_i = int(pg)
                if pg_i not in page_index:
                    page_index[pg_i] = {
                        "chunk_count": 0,
                        "statuses": set(),
                        "chunk_types": set(),
                        "content_types": set(),
                        "methods": set(),
                    }
                rec = page_index[pg_i]
                rec["chunk_count"] += 1
                if ext_st:
                    rec["statuses"].add(ext_st.upper())
                if ctype:
                    rec["chunk_types"].add(str(ctype).lower())
                if cnt_type:
                    rec["content_types"].add(str(cnt_type).lower())
                combined_m = f"{ext_m} {src_st} {vis_st}".lower()
                if "native" in combined_m or "pymupdf" in combined_m:
                    rec["methods"].add("Native text")
                if "docling" in combined_m:
                    rec["methods"].add("Docling")
                if "rapidocr" in combined_m or "ocr" in combined_m:
                    rec["methods"].add("RapidOCR")
                if "gemini" in combined_m or "vision" in combined_m or "sidecar" in combined_m:
                    rec["methods"].add("Gemini Vision")
        cur.close()
        return page_index, None
    except Exception as exc:
        return page_index, f"Failed to load page index: {exc}"
    finally:
        conn.close()


def resolve_pdf_file_path(doc_row: dict[str, Any]) -> tuple[Path | None, str | None]:
    """Resolve the original PDF path on disk without hardcoding document IDs."""
    ref = str(doc_row.get("source_file_reference") or "").strip()
    fname = str(doc_row.get("original_filename") or "").strip()

    candidates: list[Path] = []
    if ref:
        p_ref = Path(ref)
        if p_ref.suffix.lower() == ".pdf":
            candidates.append(p_ref)
    if fname:
        candidates.append(PROJECT_DIR / "data" / fname)
        candidates.append(PROJECT_DIR.parent / "reference_docs" / fname)
        uploads_dir = PROJECT_DIR / "data" / "uploads"
        if uploads_dir.exists():
            for match in uploads_dir.glob(f"*/attachments/{fname}"):
                candidates.append(match)

    for cand in candidates:
        if cand.exists() and cand.is_file() and cand.suffix.lower() == ".pdf":
            return cand, None

    return None, f"Original PDF file '{fname or ref}' not found on disk."


def render_pdf_page_image(
    pdf_path: Path, page_number: int, zoom: float = 1.5, rotate_deg: int = 0
) -> tuple[bytes | None, dict[str, Any], str | None]:
    """Render a single PDF page to PNG bytes without loading the full PDF into memory."""
    if not pdf_path or not pdf_path.exists():
        return None, {}, "PDF file does not exist."
    doc = None
    try:
        doc = fitz.open(str(pdf_path))
        if page_number < 1 or page_number > len(doc):
            return None, {}, f"Page {page_number} is out of range (1..{len(doc)})."
        page = doc.load_page(page_number - 1)
        mat = fitz.Matrix(zoom, zoom)
        if int(rotate_deg or 0) % 360 != 0:
            mat = mat.prerotate(int(rotate_deg))
        pix = page.get_pixmap(matrix=mat, alpha=False)
        info = {
            "width_px": pix.width,
            "height_px": pix.height,
            "rotation_deg": int(page.rotation or 0),
            "total_pages": len(doc),
        }
        return pix.tobytes("png"), info, None
    except Exception as exc:
        return None, {}, f"Failed to render PDF page {page_number}: {exc}"
    finally:
        if doc is not None:
            doc.close()


def _safe_read_json(path: Path) -> dict[str, Any] | None:
    try:
        if path.exists() and path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
    except Exception:
        return None
    return None


def is_collapsed_single_cell_table(tbl: dict[str, Any] | None) -> bool:
    """Return True when a table entry is a 1x1 collapsed multi-line text blob."""
    if not isinstance(tbl, dict):
        return False
    hdrs = tbl.get("headers") or []
    rows = tbl.get("rows") or []
    if len(hdrs) > 1 or len(rows) != 1 or not isinstance(rows[0], (list, tuple)) or len(rows[0]) > 1:
        return False
    cell_txt = str(rows[0][0] or "") if rows[0] else ""
    return len(cell_txt) > 100


def select_display_tables(
    local_tables: list[dict[str, Any]] | None,
    docling_tables: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Prefer structured reconstructed tables when canonical local_tables only holds a collapsed 1x1 blob.

    Returns (display_tables, raw_collapsed_tables).
    """
    loc = list(local_tables or [])
    docl = list(docling_tables or [])
    if docl:
        loc_all_collapsed = bool(loc) and all(is_collapsed_single_cell_table(t) for t in loc)
        docl_has_structured = any(not is_collapsed_single_cell_table(t) for t in docl)
        docl_has_geom = any(t.get("reconstruction_method") == "geometric_grid_and_ocr" for t in docl)
        if not loc or (loc_all_collapsed and (docl_has_structured or docl_has_geom)):
            return docl, (loc if loc_all_collapsed else [])
    return (loc or docl), []


def load_page_extracted_data(doc_row: dict[str, Any], page_number: int, page_chunks: list[dict[str, Any]]) -> dict[str, Any]:
    """Load actual extracted page data, OCR/Docling JSON, and visual sidecars for this document/page."""
    doc_id = str(doc_row.get("document_id") or "")
    ref = str(doc_row.get("source_file_reference") or "")
    canonical_page: dict[str, Any] | None = None
    docling_page: dict[str, Any] | None = None
    visual_sidecars: list[dict[str, Any]] = []

    # 1. Check provenance paths referenced by stored chunks
    for ch in page_chunks:
        prov = ch.get("extraction_provenance") or {}
        for k in ("source_json_path", "canonical_json_path"):
            p_str = prov.get(k)
            if p_str:
                data = _safe_read_json(Path(p_str))
                if data:
                    if data.get("schema_version") == "canonical_page_v1":
                        canonical_page = canonical_page or data
                    else:
                        docling_page = docling_page or data

    # 2. Check canonical_dataset / extracted_pages if this document points to canonical_dataset
    if "canonical_dataset" in ref or (canonical_page is None and (PROJECT_DIR / "data" / "canonical_dataset" / "pages" / f"page_{page_number:03d}.json").exists()):
        cand_canon = PROJECT_DIR / "data" / "canonical_dataset" / "pages" / f"page_{page_number:03d}.json"
        data = _safe_read_json(cand_canon)
        if data and (not data.get("document_id") or data.get("document_id") == doc_id or "canonical_dataset" in ref):
            canonical_page = canonical_page or data

        cand_docling = PROJECT_DIR / "data" / "extracted_pages" / f"page_{page_number:03d}.json"
        d_data = _safe_read_json(cand_docling)
        if d_data and int(d_data.get("page_number") or 0) == page_number:
            docling_page = docling_page or d_data

    # 3. Check visual reconstructions matching this page (when canonical dataset applies)
    vis_dir = PROJECT_DIR / "data" / "visual_reconstructions"
    if vis_dir.exists() and ("canonical_dataset" in ref or canonical_page is not None):
        for vf in sorted(vis_dir.glob("*.json")):
            vdata = _safe_read_json(vf)
            if vdata and int(vdata.get("page_number") or 0) == page_number:
                visual_sidecars.append(vdata)

    return {
        "canonical_page": canonical_page,
        "docling_page": docling_page,
        "visual_sidecars": visual_sidecars,
    }


def load_page_chunks(document_id: str, page_number: int, env_path: str | Path | None = None) -> tuple[list[dict[str, Any]], str | None]:
    """Load PostgreSQL chunks for (document_id, page_number) reusing database.fetch_chunks_by_document_pages."""
    try:
        chunks = database.fetch_chunks_by_document_pages([(document_id, page_number)], env_path=env_path)
        return chunks, None
    except Exception as exc:
        return [], f"Failed to load chunks for page {page_number}: {exc}"


def find_cross_page_table_links(document_id: str, target_text: str = "", env_path: str | Path | None = None) -> tuple[list[dict[str, Any]], str | None]:
    """Dynamically locate cross-page table chunks in PostgreSQL matching continued_table_group_id or optional target_text."""
    try:
        conn = database.get_connection(env_path=env_path)
    except Exception as exc:
        return [], f"Database connection failed: {exc}"

    try:
        cur = conn.cursor()
        if target_text:
            cur.execute(
                """
                SELECT chunk_id, page_numbers, section_title,
                       relationships->>'continued_table_group_id' AS grp_id,
                       LEFT(content, 240) AS preview
                FROM chunks
                WHERE document_id = %s
                  AND (
                    relationships ? 'continued_table_group_id'
                    OR relationships ? 'continued_table_to_page'
                    OR relationships ? 'continued_table_from_page'
                    OR content ILIKE %s
                  )
                ORDER BY page_numbers[1] ASC, chunk_id ASC
                LIMIT 40
                """,
                (document_id, f"%{target_text}%"),
            )
        else:
            cur.execute(
                """
                SELECT chunk_id, page_numbers, section_title,
                       relationships->>'continued_table_group_id' AS grp_id,
                       LEFT(content, 240) AS preview
                FROM chunks
                WHERE document_id = %s
                  AND (
                    relationships ? 'continued_table_group_id'
                    OR relationships ? 'continued_table_to_page'
                    OR relationships ? 'continued_table_from_page'
                  )
                ORDER BY page_numbers[1] ASC, chunk_id ASC
                LIMIT 40
                """,
                (document_id,),
            )
        rows = [
            {
                "chunk_id": r[0],
                "page_numbers": list(r[1] or []),
                "section_title": r[2],
                "group_id": r[3],
                "preview": r[4],
            }
            for r in cur.fetchall()
        ]
        cur.close()
        return rows, None
    except Exception as exc:
        return [], f"Failed to query cross-page tables: {exc}"
    finally:
        conn.close()


def compute_page_verification(
    doc_row: dict[str, Any],
    page_number: int,
    extracted_data: dict[str, Any],
    page_chunks: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute honest page-level verification summary without assuming 1 chunk == COMPLETE."""
    total_pages = int(doc_row.get("total_pages") or 0)
    doc_meta = doc_row.get("metadata") or {}
    canon = extracted_data.get("canonical_page")
    docl = extracted_data.get("docling_page")

    in_range = 1 <= page_number <= total_pages
    requested = "Yes" if in_range else "No"

    failed_pages_meta = {
        int(fp["page_number"]): fp.get("error")
        for fp in (doc_meta.get("failed_pages") or [])
        if isinstance(fp, dict) and fp.get("page_number")
    }

    returned_by_extractor = "Unknown (no on-disk extractor JSON)"
    if canon is not None or docl is not None:
        returned_by_extractor = "Yes"
    elif page_number in failed_pages_meta:
        returned_by_extractor = "No (recorded in failed_pages)"
    elif page_chunks:
        returned_by_extractor = "Yes (inferred from stored chunk provenance)"

    # Content produced?
    content_produced = False
    if canon is not None:
        c_obj = canon.get("content") or {}
        if (c_obj.get("ocr_extracted_markdown") or "").strip() or (c_obj.get("native_pdf_text") or "").strip() or (c_obj.get("local_tables") or []):
            content_produced = True
    if docl is not None:
        if (docl.get("raw_markdown") or "").strip() or (docl.get("tables_data") or []):
            content_produced = True
    if any((ch.get("content") or "").strip() for ch in page_chunks):
        content_produced = True

    chunks_generated = "Yes" if page_chunks else "No"
    chunks_stored = "Yes" if page_chunks else "No"
    stored_count = len(page_chunks)

    errors: list[str] = []
    if page_number in failed_pages_meta and failed_pages_meta[page_number]:
        errors.append(str(failed_pages_meta[page_number]))
    if canon is not None:
        qu = canon.get("quality_and_uncertainty") or {}
        if qu.get("error"):
            errors.append(str(qu["error"]))
        for n in (qu.get("uncertain_notes") or []):
            errors.append(str(n))
        if qu.get("questionable_ocr_cells"):
            errors.append(f"{len(qu['questionable_ocr_cells'])} questionable OCR cell(s)")
        if qu.get("flagged_financial_values"):
            errors.append(f"{len(qu['flagged_financial_values'])} flagged financial value(s)")
    if docl is not None:
        if docl.get("error"):
            errors.append(str(docl["error"]))
        if docl.get("questionable_ocr_cells"):
            errors.append(f"{len(docl['questionable_ocr_cells'])} Docling questionable OCR cell(s)")
    for ch in page_chunks:
        qs = ch.get("quality_status") or {}
        for n in (qs.get("uncertain_notes") or []):
            if str(n) not in errors:
                errors.append(str(n))

    # Determine status strictly from authoritative sources (canonical_page + PostgreSQL chunks),
    # falling back to legacy raw Docling status only when authoritative status is unavailable.
    authoritative_statuses: set[str] = set()
    if canon is not None:
        st_c = str((canon.get("quality_and_uncertainty") or {}).get("extraction_status") or "").upper()
        if st_c and st_c != "UNKNOWN":
            authoritative_statuses.add(st_c)
    for ch in page_chunks:
        st_ch = str((ch.get("quality_status") or {}).get("extraction_status") or "").upper()
        if st_ch and st_ch != "UNKNOWN":
            authoritative_statuses.add(st_ch)

    if authoritative_statuses:
        observed_statuses = authoritative_statuses
    else:
        observed_statuses = set()
        if docl is not None:
            st_d = str(docl.get("status") or "").upper()
            if st_d and st_d != "UNKNOWN":
                observed_statuses.add(st_d)

    if page_number in failed_pages_meta or "FAILED" in observed_statuses:
        final_status = "FAILED"
    elif not page_chunks and not content_produced:
        final_status = "NO_DATA"
    elif "NEEDS_REVIEW" in observed_statuses:
        final_status = "NEEDS_REVIEW"
    elif "PARTIAL" in observed_statuses:
        final_status = "PARTIAL"
    elif "COMPLETE" in observed_statuses and content_produced and page_chunks:
        final_status = "COMPLETE"
    elif page_chunks and not observed_statuses:
        final_status = "PARTIAL"
    else:
        final_status = "PARTIAL" if page_chunks else "NO_DATA"

    manual_review_note = None
    if final_status != "COMPLETE":
        manual_review_note = "Completeness cannot be guaranteed automatically; manual verification is required."
    elif canon is None and docl is None:
        manual_review_note = "On-disk extractor JSON not available; completeness inferred from chunk metadata — manual verification is required."

    return {
        "requested": requested,
        "returned_by_extractor": returned_by_extractor,
        "content_produced": "Yes" if content_produced else "No",
        "chunks_generated": chunks_generated,
        "chunks_stored": chunks_stored,
        "stored_count": stored_count,
        "errors": errors,
        "status": final_status,
        "manual_review_note": manual_review_note,
    }


# ---------------------------------------------------------------------------
# Phase C.6.17 — Read-Only PostgreSQL & FAISS Storage Integrity Validation
# ---------------------------------------------------------------------------

def sha256_text(text: Any) -> str:
    """Calculate exact UTF-8 SHA-256 hash without silently normalizing content."""
    raw = "" if text is None else str(text)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_expected_page_chunks(
    doc_row: dict[str, Any],
    page_number: int,
    extracted_data: dict[str, Any] | None = None,
    chunks_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], str, bool, str | None]:
    """Load expected chunks for (doc_row, page_number) from authoritative extraction/chunking artifacts.

    Never treats PostgreSQL itself as the expected source. Returns:
    (expected_chunks, source_label, artifacts_available, error_message)
    """
    doc_id = str(doc_row.get("document_id") or "")
    c_dir = Path(chunks_dir) if chunks_dir is not None else (PROJECT_DIR / "data" / "chunks")

    # 1. Authoritative per-page chunk artifact
    page_json = c_dir / "pages" / f"page_{int(page_number):03d}_chunks.json"
    pdata = _safe_read_json(page_json)
    if pdata is not None and isinstance(pdata.get("chunks"), list):
        matching = [
            c for c in pdata["chunks"]
            if isinstance(c, dict) and (not c.get("document_id") or c.get("document_id") == doc_id)
        ]
        if matching or any(c.get("document_id") == doc_id for c in pdata["chunks"] if isinstance(c, dict)):
            return matching, f"chunks_artifact:{page_json.name}", True, None

    # 2. Authoritative all_chunks.json filtered to (doc_id, page_number)
    all_json = c_dir / "all_chunks.json"
    if all_json.exists() and all_json.is_file():
        try:
            raw_all = json.loads(all_json.read_text(encoding="utf-8"))
            all_list = raw_all.get("chunks", []) if isinstance(raw_all, dict) else (raw_all if isinstance(raw_all, list) else [])
            doc_chunks = [c for c in all_list if isinstance(c, dict) and c.get("document_id") == doc_id]
            if doc_chunks:
                pg_chunks = [c for c in doc_chunks if int(page_number) in [int(p) for p in (c.get("page_numbers") or [])]]
                return pg_chunks, f"chunks_artifact:{all_json.name}", True, None
        except Exception as exc:
            return [], "chunks_artifact:error", False, f"Failed to read {all_json.name}: {exc}"

    # 3. Deterministic chunker from authoritative canonical_page artifact
    canon = (extracted_data or {}).get("canonical_page")
    if isinstance(canon, dict) and canon.get("content") is not None:
        try:
            import chunker
            canon_copy = dict(canon)
            if not canon_copy.get("document_id"):
                canon_copy["document_id"] = doc_id
            generated = chunker.chunk_single_page(canon_copy)[0]
            return generated, "canonical_page_chunker", True, None
        except Exception as exc:
            return [], "canonical_page_chunker:error", False, f"Failed to compute expected chunks from canonical page: {exc}"

    return [], "unavailable", False, "Expected extraction/chunking artifacts are not available on disk."


def load_expected_document_chunks(
    doc_row: dict[str, Any],
    chunks_dir: Path | None = None,
    canonical_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], str, bool, str | None]:
    """Load expected chunks for the entire document from authoritative artifacts (never PostgreSQL)."""
    doc_id = str(doc_row.get("document_id") or "")
    c_dir = Path(chunks_dir) if chunks_dir is not None else (PROJECT_DIR / "data" / "chunks")
    can_dir = Path(canonical_dir) if canonical_dir is not None else (PROJECT_DIR / "data" / "canonical_dataset" / "pages")

    all_json = c_dir / "all_chunks.json"
    if all_json.exists() and all_json.is_file():
        try:
            raw_all = json.loads(all_json.read_text(encoding="utf-8"))
            all_list = raw_all.get("chunks", []) if isinstance(raw_all, dict) else (raw_all if isinstance(raw_all, list) else [])
            doc_chunks = [c for c in all_list if isinstance(c, dict) and c.get("document_id") == doc_id]
            if doc_chunks:
                return doc_chunks, f"chunks_artifact:{all_json.name}", True, None
        except Exception as exc:
            return [], "chunks_artifact:error", False, f"Failed to read {all_json.name}: {exc}"

    pages_dir = c_dir / "pages"
    if pages_dir.exists():
        collected: list[dict[str, Any]] = []
        for pf in sorted(pages_dir.glob("page_*_chunks.json")):
            pdata = _safe_read_json(pf)
            if pdata and isinstance(pdata.get("chunks"), list):
                collected.extend(
                    c for c in pdata["chunks"]
                    if isinstance(c, dict) and c.get("document_id") == doc_id
                )
        if collected:
            return collected, "chunks_artifact:pages_dir", True, None

    if can_dir.exists():
        try:
            import chunker
            collected = []
            found_any = False
            for cf in sorted(can_dir.glob("page_*.json")):
                cdata = _safe_read_json(cf)
                if cdata and (not cdata.get("document_id") or cdata.get("document_id") == doc_id):
                    found_any = True
                    c_copy = dict(cdata)
                    c_copy.setdefault("document_id", doc_id)
                    collected.extend(chunker.chunk_single_page(c_copy)[0])
            if found_any:
                return collected, "canonical_dataset_chunker", True, None
        except Exception as exc:
            return [], "canonical_dataset_chunker:error", False, f"Failed to chunk canonical dataset: {exc}"

    return [], "unavailable", False, "Expected document-level extraction/chunking artifacts are not available."


def verify_chunks_against_postgres(
    expected_chunks: list[dict[str, Any]],
    stored_chunks: list[dict[str, Any]],
    expected_doc_id: str,
    expected_page_number: int | None = None,
) -> dict[str, Any]:
    """Compare expected chunks against actual PostgreSQL records using exact set & SHA-256 checks."""
    exp_by_id: dict[str, dict[str, Any]] = {}
    exp_dups: list[str] = []
    for ch in expected_chunks:
        cid = str(ch.get("chunk_id") or "")
        if cid in exp_by_id:
            exp_dups.append(cid)
        else:
            exp_by_id[cid] = ch

    stored_by_id: dict[str, dict[str, Any]] = {}
    stored_dups: list[str] = []
    for ch in stored_chunks:
        cid = str(ch.get("chunk_id") or "")
        if cid in stored_by_id:
            stored_dups.append(cid)
        else:
            stored_by_id[cid] = ch

    exp_ids = set(exp_by_id.keys())
    stored_ids = set(stored_by_id.keys())

    missing_ids = sorted(exp_ids - stored_ids)
    unexpected_ids = sorted(stored_ids - exp_ids)
    common_ids = sorted(exp_ids & stored_ids)
    duplicate_ids = sorted(set(exp_dups) | set(stored_dups))

    hash_matches = 0
    hash_mismatches = 0
    mismatches: list[dict[str, Any]] = []

    for cid in duplicate_ids:
        mismatches.append({
            "chunk_id": cid,
            "field": "chunk_id",
            "expected_value": "unique",
            "actual_value": "duplicate",
            "source_page": expected_page_number,
            "status": "DUPLICATE",
            "explanation": f"Duplicate chunk_id '{cid}' detected.",
        })

    for cid in missing_ids:
        ech = exp_by_id[cid]
        mismatches.append({
            "chunk_id": cid,
            "field": "existence",
            "expected_value": f"present ({ech.get('chunk_type')})",
            "actual_value": "MISSING in PostgreSQL",
            "source_page": ech.get("page_numbers") or expected_page_number,
            "status": "MISSING",
            "explanation": "Expected chunk was not found in PostgreSQL.",
        })

    for cid in unexpected_ids:
        sch = stored_by_id[cid]
        mismatches.append({
            "chunk_id": cid,
            "field": "existence",
            "expected_value": "absent",
            "actual_value": f"present ({sch.get('chunk_type')})",
            "source_page": sch.get("page_numbers") or expected_page_number,
            "status": "MISMATCH",
            "explanation": "Unexpected chunk exists in PostgreSQL that is not in expected artifacts.",
        })

    for cid in common_ids:
        ech = exp_by_id[cid]
        sch = stored_by_id[cid]
        src_pg = sch.get("page_numbers") or ech.get("page_numbers") or expected_page_number

        # 1. Document ID consistency
        s_doc = str(sch.get("document_id") or "")
        e_doc = str(ech.get("document_id") or expected_doc_id)
        if s_doc != expected_doc_id or s_doc != e_doc:
            mismatches.append({
                "chunk_id": cid,
                "field": "document_id",
                "expected_value": e_doc,
                "actual_value": s_doc,
                "source_page": src_pg,
                "status": "MISMATCH",
                "explanation": f"Document ID mismatch: expected '{e_doc}', found '{s_doc}'.",
            })

        # 2. Source page consistency
        e_pages = sorted(int(p) for p in (ech.get("page_numbers") or []))
        s_pages = sorted(int(p) for p in (sch.get("page_numbers") or []))
        if e_pages != s_pages or (expected_page_number is not None and int(expected_page_number) not in s_pages):
            mismatches.append({
                "chunk_id": cid,
                "field": "page_numbers",
                "expected_value": e_pages,
                "actual_value": s_pages,
                "source_page": src_pg,
                "status": "MISMATCH",
                "explanation": f"Source page mismatch: expected {e_pages}, found {s_pages}.",
            })

        # 3. Chunk type consistency
        e_ct = str(ech.get("chunk_type") or "")
        s_ct = str(sch.get("chunk_type") or "")
        if e_ct and s_ct != e_ct:
            mismatches.append({
                "chunk_id": cid,
                "field": "chunk_type",
                "expected_value": e_ct,
                "actual_value": s_ct,
                "source_page": src_pg,
                "status": "MISMATCH",
                "explanation": f"Chunk type mismatch: expected '{e_ct}', found '{s_ct}'.",
            })

        # 4. Exact UTF-8 SHA-256 content integrity
        e_hash = sha256_text(ech.get("content"))
        s_hash = sha256_text(sch.get("content"))
        if e_hash == s_hash:
            hash_matches += 1
        else:
            hash_mismatches += 1
            mismatches.append({
                "chunk_id": cid,
                "field": "content_sha256",
                "expected_value": e_hash[:16] + "...",
                "actual_value": s_hash[:16] + "...",
                "source_page": src_pg,
                "status": "MISMATCH",
                "explanation": "PostgreSQL chunk content SHA-256 does not match expected extracted content.",
            })

    if duplicate_ids:
        pg_status = "DUPLICATE"
        content_status = "MISMATCH" if hash_mismatches else "VERIFIED"
    elif missing_ids:
        pg_status = "MISSING"
        content_status = "MISMATCH" if (hash_mismatches or missing_ids) else "VERIFIED"
    elif mismatches:
        pg_status = "MISMATCH"
        content_status = "MISMATCH" if hash_mismatches else "VERIFIED"
    else:
        pg_status = "VERIFIED"
        content_status = "VERIFIED"

    return {
        "pg_status": pg_status,
        "content_status": content_status,
        "expected_count": len(expected_chunks),
        "stored_count": len(stored_chunks),
        "missing_ids": missing_ids,
        "unexpected_ids": unexpected_ids,
        "duplicate_ids": duplicate_ids,
        "hash_matches": hash_matches,
        "hash_mismatches": hash_mismatches,
        "mismatches": mismatches,
    }


def verify_faiss_coverage(
    expected_chunks: list[dict[str, Any]],
    expected_doc_id: str,
    faiss_index_path: Path | None = None,
    faiss_mapping_path: Path | None = None,
) -> dict[str, Any]:
    """Independently verify FAISS vector existence and chunk-to-vector ID mapping (read-only)."""
    idx_path = Path(faiss_index_path) if faiss_index_path is not None else (PROJECT_DIR / "data" / "vector_index" / "chunks.faiss")
    map_path = Path(faiss_mapping_path) if faiss_mapping_path is not None else (PROJECT_DIR / "data" / "vector_index" / "faiss_mapping.json")

    if not map_path.exists() or not idx_path.exists():
        return {
            "faiss_status": "ERROR",
            "expected_chunks": len(expected_chunks),
            "mapped_chunks": 0,
            "expected_vectors": 0,
            "mapped_vectors": 0,
            "index_ntotal": None,
            "mapping_vectors_total": None,
            "missing_chunk_ids": [str(c.get("chunk_id") or "") for c in expected_chunks],
            "mismatches": [{
                "chunk_id": "N/A",
                "field": "faiss_files",
                "expected_value": "index + mapping present",
                "actual_value": f"index={idx_path.exists()}, mapping={map_path.exists()}",
                "source_page": None,
                "status": "ERROR",
                "explanation": "FAISS index or mapping file is missing.",
            }],
        }

    try:
        fm = json.loads(map_path.read_text(encoding="utf-8"))
        import faiss
        idx = faiss.read_index(str(idx_path))
        index_ntotal = int(idx.ntotal)
        index_id_set: set[int] | None = None
        if hasattr(idx, "id_map"):
            index_id_set = set(int(v) for v in faiss.vector_to_array(idx.id_map))
    except Exception as exc:
        return {
            "faiss_status": "ERROR",
            "expected_chunks": len(expected_chunks),
            "mapped_chunks": 0,
            "expected_vectors": 0,
            "mapped_vectors": 0,
            "index_ntotal": None,
            "mapping_vectors_total": None,
            "missing_chunk_ids": [],
            "mismatches": [{
                "chunk_id": "N/A",
                "field": "faiss_load",
                "expected_value": "readable FAISS index & mapping",
                "actual_value": str(exc),
                "source_page": None,
                "status": "ERROR",
                "explanation": f"Failed to read FAISS index or mapping: {exc}",
            }],
        }

    chunks_map = fm.get("chunks") or {}
    vectors_map = fm.get("vectors") or {}
    mapping_vectors_total = len(vectors_map)
    mismatches: list[dict[str, Any]] = []

    if index_ntotal != mapping_vectors_total:
        mismatches.append({
            "chunk_id": "INDEX_GLOBAL",
            "field": "index_ntotal",
            "expected_value": mapping_vectors_total,
            "actual_value": index_ntotal,
            "source_page": None,
            "status": "MISMATCH",
            "explanation": f"FAISS index ntotal ({index_ntotal}) disagrees with mapping vectors count ({mapping_vectors_total}).",
        })

    mapped_chunks = 0
    expected_vectors = 0
    mapped_vectors = 0
    missing_chunk_ids: list[str] = []
    seen_vids: set[int] = set()
    has_dup_vid = False

    for ech in expected_chunks:
        cid = str(ech.get("chunk_id") or "")
        src_pg = ech.get("page_numbers")
        centry = chunks_map.get(cid)
        if not isinstance(centry, dict):
            missing_chunk_ids.append(cid)
            expected_vectors += 1
            mismatches.append({
                "chunk_id": cid,
                "field": "faiss_chunk_mapping",
                "expected_value": "mapped in faiss_mapping.json",
                "actual_value": "MISSING",
                "source_page": src_pg,
                "status": "MISSING",
                "explanation": f"Chunk '{cid}' has no FAISS mapping entry.",
            })
            continue

        if str(centry.get("document_id") or "") != expected_doc_id:
            mismatches.append({
                "chunk_id": cid,
                "field": "faiss_document_id",
                "expected_value": expected_doc_id,
                "actual_value": centry.get("document_id"),
                "source_page": src_pg,
                "status": "MISMATCH",
                "explanation": "FAISS mapping document_id does not match expected document_id.",
            })

        vids = [int(v) for v in (centry.get("vector_ids") or [])]
        total_win = int(centry.get("total_windows") or len(vids) or 1)
        expected_vectors += total_win

        if not vids or len(vids) != total_win:
            mismatches.append({
                "chunk_id": cid,
                "field": "vector_ids_count",
                "expected_value": total_win,
                "actual_value": len(vids),
                "source_page": src_pg,
                "status": "MISSING" if not vids else "MISMATCH",
                "explanation": f"Expected {total_win} FAISS vector(s) for chunk '{cid}', found {len(vids)}.",
            })

        chunk_ok = bool(vids) and len(vids) == total_win
        for vid in vids:
            if vid in seen_vids:
                has_dup_vid = True
                chunk_ok = False
                mismatches.append({
                    "chunk_id": cid,
                    "field": "vector_id",
                    "expected_value": "unique vector_id",
                    "actual_value": f"duplicate {vid}",
                    "source_page": src_pg,
                    "status": "DUPLICATE",
                    "explanation": f"Duplicate FAISS vector_id {vid}.",
                })
            seen_vids.add(vid)
            ventry = vectors_map.get(str(vid))
            in_vectors = isinstance(ventry, dict) and str(ventry.get("chunk_id") or "") == cid
            in_index = (index_id_set is None) or (vid in index_id_set)
            if in_vectors and in_index:
                mapped_vectors += 1
            else:
                chunk_ok = False
                mismatches.append({
                    "chunk_id": cid,
                    "field": "faiss_vector_presence",
                    "expected_value": f"vector_id {vid} in mapping & index",
                    "actual_value": f"in_mapping={in_vectors}, in_index={in_index}",
                    "source_page": src_pg,
                    "status": "MISSING",
                    "explanation": f"FAISS vector {vid} for chunk '{cid}' missing from vectors map or index.",
                })
        if chunk_ok:
            mapped_chunks += 1

    if has_dup_vid:
        f_status = "DUPLICATE"
    elif missing_chunk_ids or mapped_vectors < expected_vectors:
        f_status = "MISSING"
    elif mismatches:
        f_status = "MISMATCH"
    else:
        f_status = "VERIFIED"

    return {
        "faiss_status": f_status,
        "expected_chunks": len(expected_chunks),
        "mapped_chunks": mapped_chunks,
        "expected_vectors": expected_vectors,
        "mapped_vectors": mapped_vectors,
        "index_ntotal": index_ntotal,
        "mapping_vectors_total": mapping_vectors_total,
        "missing_chunk_ids": missing_chunk_ids,
        "mismatches": mismatches,
    }


def load_document_chunks_from_postgres(
    document_id: str, env_path: str | Path | None = None
) -> tuple[list[dict[str, Any]], str | None]:
    """Fetch all PostgreSQL chunks for a document (read-only)."""
    try:
        conn = database.get_connection(env_path=env_path)
    except Exception as exc:
        return [], f"Database connection failed: {exc}"

    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT chunk_id, document_id, content_type, chunk_type, content,
                   section_title, page_numbers, quality_status, extraction_provenance
            FROM chunks
            WHERE document_id = %s
            ORDER BY page_numbers[1] ASC NULLS LAST, chunk_id ASC
            """,
            (document_id,),
        )
        rows = [
            {
                "chunk_id": r[0],
                "document_id": r[1],
                "content_type": r[2],
                "chunk_type": r[3],
                "content": r[4],
                "section_title": r[5],
                "page_numbers": list(r[6] or []),
                "quality_status": r[7] or {},
                "extraction_provenance": r[8] or {},
            }
            for r in cur.fetchall()
        ]
        cur.close()
        return rows, None
    except Exception as exc:
        return [], f"Failed to query document chunks: {exc}"
    finally:
        conn.close()


def run_page_storage_integrity(
    doc_row: dict[str, Any],
    page_number: int,
    stored_chunks: list[dict[str, Any]],
    extracted_data: dict[str, Any] | None = None,
    chunks_dir: Path | None = None,
    faiss_index_path: Path | None = None,
    faiss_mapping_path: Path | None = None,
    db_error: str | None = None,
) -> dict[str, Any]:
    """Run independent PostgreSQL + Content-Hash + FAISS storage integrity validation for one page."""
    doc_id = str(doc_row.get("document_id") or "")
    if db_error:
        return {
            "pg_status": "ERROR",
            "content_status": "NOT_CHECKED",
            "faiss_status": "NOT_CHECKED",
            "expected_source": "not_checked",
            "error": db_error,
            "pg": {"expected_count": 0, "stored_count": len(stored_chunks), "missing_ids": [], "unexpected_ids": [], "duplicate_ids": [], "hash_matches": 0, "hash_mismatches": 0, "mismatches": []},
            "faiss": {"expected_chunks": 0, "mapped_chunks": 0, "expected_vectors": 0, "mapped_vectors": 0, "mismatches": []},
        }

    exp_chunks, exp_src, avail, exp_err = load_expected_page_chunks(
        doc_row, page_number, extracted_data=extracted_data, chunks_dir=chunks_dir
    )
    if not avail:
        return {
            "pg_status": "ERROR" if "error" in exp_src else "NOT_CHECKED",
            "content_status": "NOT_CHECKED",
            "faiss_status": "NOT_CHECKED",
            "expected_source": exp_src,
            "error": exp_err,
            "pg": {"expected_count": None, "stored_count": len(stored_chunks), "missing_ids": [], "unexpected_ids": [], "duplicate_ids": [], "hash_matches": 0, "hash_mismatches": 0, "mismatches": []},
            "faiss": {"expected_chunks": None, "mapped_chunks": None, "expected_vectors": None, "mapped_vectors": None, "mismatches": []},
        }

    pg_res = verify_chunks_against_postgres(exp_chunks, stored_chunks, doc_id, expected_page_number=page_number)
    faiss_res = verify_faiss_coverage(exp_chunks, doc_id, faiss_index_path=faiss_index_path, faiss_mapping_path=faiss_mapping_path)
    return {
        "pg_status": pg_res["pg_status"],
        "content_status": pg_res["content_status"],
        "faiss_status": faiss_res["faiss_status"],
        "expected_source": exp_src,
        "expected_by_id": {str(c.get("chunk_id") or ""): c for c in exp_chunks},
        "error": None,
        "pg": pg_res,
        "faiss": faiss_res,
    }


def run_document_storage_integrity(
    doc_row: dict[str, Any],
    chunks_dir: Path | None = None,
    canonical_dir: Path | None = None,
    faiss_index_path: Path | None = None,
    faiss_mapping_path: Path | None = None,
    env_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run independent document-level PostgreSQL + Content-Hash + FAISS storage integrity validation."""
    doc_id = str(doc_row.get("document_id") or "")
    stored_chunks, db_err = load_document_chunks_from_postgres(doc_id, env_path=env_path)
    if db_err:
        return {
            "pg_status": "ERROR",
            "content_status": "NOT_CHECKED",
            "faiss_status": "NOT_CHECKED",
            "expected_source": "not_checked",
            "error": db_err,
            "pg": {"expected_count": 0, "stored_count": 0, "missing_ids": [], "unexpected_ids": [], "duplicate_ids": [], "hash_matches": 0, "hash_mismatches": 0, "mismatches": []},
            "faiss": {"expected_chunks": 0, "mapped_chunks": 0, "expected_vectors": 0, "mapped_vectors": 0, "mismatches": []},
        }

    exp_chunks, exp_src, avail, exp_err = load_expected_document_chunks(
        doc_row, chunks_dir=chunks_dir, canonical_dir=canonical_dir
    )
    if not avail:
        return {
            "pg_status": "ERROR" if "error" in exp_src else "NOT_CHECKED",
            "content_status": "NOT_CHECKED",
            "faiss_status": "NOT_CHECKED",
            "expected_source": exp_src,
            "error": exp_err,
            "pg": {"expected_count": None, "stored_count": len(stored_chunks), "missing_ids": [], "unexpected_ids": [], "duplicate_ids": [], "hash_matches": 0, "hash_mismatches": 0, "mismatches": []},
            "faiss": {"expected_chunks": None, "mapped_chunks": None, "expected_vectors": None, "mapped_vectors": None, "mismatches": []},
        }

    pg_res = verify_chunks_against_postgres(exp_chunks, stored_chunks, doc_id, expected_page_number=None)
    faiss_res = verify_faiss_coverage(exp_chunks, doc_id, faiss_index_path=faiss_index_path, faiss_mapping_path=faiss_mapping_path)
    return {
        "pg_status": pg_res["pg_status"],
        "content_status": pg_res["content_status"],
        "faiss_status": faiss_res["faiss_status"],
        "expected_source": exp_src,
        "error": None,
        "pg": pg_res,
        "faiss": faiss_res,
    }
