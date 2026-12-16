"""Main pipeline orchestrator and FastAPI service for grounded document question answering."""

from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import re
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import pymupdf

import answer
import chunker
import config
import database
import document_processor
import email_processor
import gemini_vision
import search
import security


class _SimpleHTMLTextParser(HTMLParser):
    """Lightweight standard-library HTML-to-text converter for HTML-only emails."""

    def __init__(self):
        super().__init__()
        self._parts = []
        self._skip = False

    def handle_starttag(self, tag, attrs):
        t = str(tag).lower()
        if t in ("script", "style"):
            self._skip = True
        elif t in ("p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4"):
            self._parts.append("\n")

    def handle_endtag(self, tag):
        t = str(tag).lower()
        if t in ("script", "style"):
            self._skip = False
        elif t in ("p", "div", "li", "tr"):
            self._parts.append("\n")

    def handle_data(self, data):
        if not self._skip and data:
            self._parts.append(data)

    def get_text(self):
        raw = "".join(self._parts)
        return re.sub(r"\n{3,}", "\n\n", raw).strip()


def _html_to_plain_text(raw_html):
    """Extract readable text from an HTML email body safely."""
    if not raw_html:
        return ""
    parser = _SimpleHTMLTextParser()
    parser.feed(str(raw_html))
    parser.close()
    return parser.get_text()


def _build_email_doc_and_chunks(eml_result):
    """Build Stage 10-compatible PostgreSQL document row and chunks for a parsed .eml file."""
    eml_path = Path(eml_result["eml_path"])
    eml_sha256 = eml_result["eml_sha256"]
    doc_id = eml_sha256[:16]
    meta = eml_result.get("metadata") or {}
    body_obj = eml_result.get("body") or {}

    plain_body = (body_obj.get("plain_text") or "").strip()
    if not plain_body and body_obj.get("html"):
        plain_body = _html_to_plain_text(body_obj.get("html"))

    subject = (meta.get("subject") or "").strip() or eml_path.name
    sender = (meta.get("from") or "").strip()
    to_val = (meta.get("to") or "").strip()
    cc_val = (meta.get("cc") or "").strip()
    date_val = (meta.get("date") or "").strip()
    msg_id = (meta.get("message_id") or "").strip()
    in_reply_to = (meta.get("in_reply_to") or "").strip()
    references = (meta.get("references") or "").strip()
    att_names = [a.get("original_filename") or a.get("saved_filename") for a in (eml_result.get("attachments") or [])]

    header_lines = [f"Email Subject: {subject}"]
    if sender:
        header_lines.append(f"From: {sender}")
    if to_val:
        header_lines.append(f"To: {to_val}")
    if cc_val:
        header_lines.append(f"Cc: {cc_val}")
    if date_val:
        header_lines.append(f"Date: {date_val}")
    if msg_id:
        header_lines.append(f"Message-ID: {msg_id}")
    if att_names:
        header_lines.append("Attachments: " + ", ".join(str(x) for x in att_names if x))
    header_block = "\n".join(header_lines)

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", plain_body) if p.strip()]
    if not paragraphs:
        paragraphs = ["(Email contained no readable text body.)"]

    parent_id = f"{doc_id}_p001_txt_001"
    max_wp = chunker.DEFAULT_MAX_TEXT_WORDPIECES
    raw_groups = []
    buf = [header_block]
    for para in paragraphs:
        candidate = "\n\n".join(buf + [para])
        if chunker.count_wordpieces(candidate) <= max_wp:
            buf.append(para)
        else:
            raw_groups.append("\n\n".join(buf))
            buf = [f"Email Subject: {subject}", para]
    if buf:
        raw_groups.append("\n\n".join(buf))

    source_refs = {
        "source_stage": "stage16_email_upload",
        "email_subject": subject,
        "sender": sender,
        "to": to_val,
        "cc": cc_val,
        "date": date_val,
        "message_id": msg_id,
        "in_reply_to": in_reply_to,
        "references": references,
        "attachments": att_names,
        "eml_sha256": eml_sha256,
    }
    quality = {
        "extraction_status": "COMPLETE",
        "visual_reconstruction_status": "NONE",
        "human_verified": False,
        "has_unresolved_uncertainty": False,
        "questionable_ocr_cells_count": 0,
        "flagged_financial_values_count": 0,
        "not_verifiable_rows_count": 0,
        "uncertain_notes": list(eml_result.get("warnings") or []),
    }
    ext_prov = {
        "source_stage": "stage16_email_upload",
        "extracted_at": datetime.now(timezone.utc).isoformat(),
        "extraction_method": "email.policy.default MIME parser",
    }

    total_parts = len(raw_groups)
    email_chunks = []
    for idx, text_part in enumerate(raw_groups, 1):
        cid = "chk_" + chunker.make_deterministic_id(
            chunker.CHUNKING_VERSION, doc_id, 1, "email", parent_id, idx
        )
        email_chunks.append({
            "chunk_id": cid,
            "parent_id": parent_id,
            "document_id": doc_id,
            "content_type": "text",
            "chunk_type": "email_body",
            "content": text_part,
            "wordpiece_count": chunker.count_wordpieces(text_part),
            "section_title": subject,
            "section_path": [subject],
            "page_numbers": [1],
            "source_element_ids": [f"eml_p001_part_{idx:03d}"],
            "source_references": source_refs,
            "bounding_boxes": [],
            "relationships": {
                "part_index": idx,
                "total_parts": total_parts,
                "parent_section_id": parent_id,
                "attachments": att_names,
                "message_id": msg_id,
                "in_reply_to": in_reply_to,
                "references": references,
            },
            "quality_status": quality,
            "extraction_provenance": ext_prov,
            "chunking_version": chunker.CHUNKING_VERSION,
        })

    doc_row = {
        "document_id": doc_id,
        "original_filename": eml_path.name,
        "document_type": "eml",
        "source_hash": eml_sha256,
        "source_file_reference": str(eml_path.resolve()),
        "total_pages": 1,
        "metadata": {
            "subject": subject,
            "sender": sender,
            "to": to_val,
            "cc": cc_val,
            "date": date_val,
            "message_id": msg_id,
            "in_reply_to": in_reply_to,
            "references": references,
            "attachments": att_names,
            "schema_version": "stage16_email_v1",
        },
    }
    return doc_row, email_chunks


def _extract_native_pdf_page_record(pdf_doc, page_num, doc_id, doc_filename, doc_sha256, total_pages, pprof, man_entry):
    """Build a Stage 9/10 canonical_page_v1 dictionary directly from a born-digital PyMuPDF page."""
    page = pdf_doc.load_page(page_num - 1)
    raw_text = (page.get_text("text") or "").strip()

    local_tables = []
    try:
        tf = page.find_tables()
        for t_idx, tbl in enumerate(getattr(tf, "tables", []) or []):
            rows = tbl.extract() or []
            if not rows:
                continue
            headers = [str(c or "").strip() for c in rows[0]]
            body_rows = [[str(c or "").strip() for c in r] for r in rows[1:]]
            local_tables.append({
                "table_index": t_idx,
                "headers": headers,
                "rows": body_rows,
                "bbox": list(tbl.bbox) if getattr(tbl, "bbox", None) else None,
            })
    except Exception:
        local_tables = []

    blocks = document_processor._parse_markdown_blocks(raw_text)
    return {
        "schema_version": "canonical_page_v1",
        "document_id": doc_id,
        "document_filename": doc_filename,
        "document_sha256": doc_sha256,
        "total_document_pages": total_pages,
        "page_id": f"{doc_id}_p{page_num:03d}",
        "physical_page_number": page_num,
        "source_selection": {
            "source_stage": "stage16_native_pdf_pymupdf",
            "source_json_path": None,
            "source_json_sha256": None,
            "source_markdown_path": None,
            "rendered_image_path": man_entry.get("image_path"),
            "rendered_image_sha256": None,
            "canonical_image_path": man_entry.get("image_path"),
            "canonical_image_sha256": None,
            "image_dimensions_px": {"width": man_entry.get("width"), "height": man_entry.get("height")},
            "coordinate_system": "rendered_page_pixels",
        },
        "orientation": {
            "pdf_rotation_metadata_deg": pprof.get("rotation_metadata", 0),
            "rotation_applied_deg": 0,
            "is_orientation_corrected": False,
        },
        "page_profile": pprof,
        "quality_and_uncertainty": {
            "extraction_status": "COMPLETE",
            "visual_reconstruction_status": "NONE",
            "human_verified": False,
            "error": None,
            "questionable_ocr_cells": [],
            "flagged_financial_values": [],
            "not_verifiable_rows": [],
            "visual_diagram_metadata": {},
            "has_unresolved_uncertainty": False,
        },
        "content": {
            "native_pdf_text": raw_text,
            "ocr_extracted_markdown": raw_text,
            "markdown_chars": len(raw_text),
            "structured_blocks": blocks,
            "local_tables": local_tables,
        },
        "gemini_reconstructions": [],
        "extraction_provenance": {
            "extracted_at": datetime.now(timezone.utc).isoformat(),
            "extraction_method": "PyMuPDF native text & table extraction (Stage 16)",
        },
    }


def _extract_pdf_attachment_to_chunks(
    pdf_path,
    original_filename,
    pdf_sha256,
    email_link_meta,
    work_dir,
    use_docling_for_scanned=True,
):
    """Validate, render, profile, extract, and Stage-10 chunk a scanned/safe PDF attachment."""
    validation = document_processor.validate_pdf(pdf_path)
    if not validation.get("valid"):
        raise ValueError(validation.get("error") or "Invalid PDF file.")

    doc_id = pdf_sha256[:16]
    total_pages = int(validation["page_count"])

    att_work = Path(work_dir) / f"att_{doc_id}"
    rendered_dir = att_work / "rendered_pages"
    extracted_dir = att_work / "extracted_pages"
    profile_path = att_work / "pdf_profile_report.json"

    render_manifest = document_processor.render_pdf_pages(pdf_path, output_dir=rendered_dir, dpi=200)
    if not render_manifest.get("success"):
        raise RuntimeError(render_manifest.get("error") or "Failed rendering PDF pages.")

    profile_report = document_processor.profile_pdf(pdf_path, output_path=profile_path)
    prof_by_pg = {int(p["page_number"]): p for p in (profile_report.get("pages") or [])}
    man_by_pg = {int(p["page_number"]): p for p in (render_manifest.get("pages") or [])}

    scanned_pages = []
    for pg in range(1, total_pages + 1):
        pprof = prof_by_pg.get(pg, {})
        if (not pprof.get("has_native_text")) or int(pprof.get("native_char_count") or 0) < 30:
            scanned_pages.append(pg)

    docling_results = {}
    if scanned_pages and use_docling_for_scanned:
        docling_out = document_processor.extract_pages_with_docling(
            scanned_pages,
            rendered_dir=rendered_dir,
            output_dir=extracted_dir,
            report_path=att_work / "docling_report.json",
            resume=False,
        )
        for p_item in docling_out.get("results", []) if isinstance(docling_out, dict) else []:
            if isinstance(p_item, dict) and p_item.get("page_number"):
                docling_results[int(p_item["page_number"])] = p_item

    all_chunks = []
    extraction_statuses = []
    pdf_doc = pymupdf.open(str(pdf_path))
    try:
        for pg in range(1, total_pages + 1):
            pprof = prof_by_pg.get(pg, {})
            man_entry = man_by_pg.get(pg, {})
            if pg in docling_results:
                src = docling_results[pg]
                raw_md = src.get("raw_markdown") or ""
                ext_st = src.get("status") or "PARTIAL"
                q_cells = src.get("questionable_ocr_cells") or []
                canon_page = {
                    "schema_version": "canonical_page_v1",
                    "document_id": doc_id,
                    "document_filename": original_filename,
                    "document_sha256": pdf_sha256,
                    "total_document_pages": total_pages,
                    "page_id": f"{doc_id}_p{pg:03d}",
                    "physical_page_number": pg,
                    "source_selection": {
                        "source_stage": "stage16_docling_ocr",
                        "source_json_path": str(extracted_dir / f"page_{pg:03d}.json"),
                        "rendered_image_path": man_entry.get("image_path"),
                        "canonical_image_path": src.get("image_path") or man_entry.get("image_path"),
                        "image_dimensions_px": {"width": man_entry.get("width"), "height": man_entry.get("height")},
                        "coordinate_system": "rendered_page_pixels",
                    },
                    "orientation": {"pdf_rotation_metadata_deg": pprof.get("rotation_metadata", 0), "rotation_applied_deg": src.get("rotation_applied_deg", 0), "is_orientation_corrected": False},
                    "page_profile": pprof,
                    "quality_and_uncertainty": {
                        "extraction_status": ext_st,
                        "visual_reconstruction_status": "NONE",
                        "human_verified": False,
                        "error": src.get("error"),
                        "questionable_ocr_cells": q_cells,
                        "flagged_financial_values": src.get("flagged_financial_values") or [],
                        "not_verifiable_rows": src.get("not_verifiable_rows") or [],
                        "visual_diagram_metadata": src.get("visual_diagram_metadata") or {},
                        "has_unresolved_uncertainty": bool(ext_st != "COMPLETE" or q_cells),
                    },
                    "content": {
                        "native_pdf_text": "",
                        "ocr_extracted_markdown": raw_md,
                        "markdown_chars": len(raw_md),
                        "structured_blocks": document_processor._parse_markdown_blocks(raw_md),
                        "local_tables": src.get("tables_data") or [],
                    },
                    "gemini_reconstructions": [],
                    "extraction_provenance": {
                        "extracted_at": src.get("extracted_at") or datetime.now(timezone.utc).isoformat(),
                        "extraction_method": "Docling + RapidOCR (Stage 16)",
                    },
                }
            else:
                canon_page = _extract_native_pdf_page_record(
                    pdf_doc, pg, doc_id, original_filename, pdf_sha256, total_pages, pprof, man_entry
                )

            extraction_statuses.append(canon_page["quality_and_uncertainty"]["extraction_status"])
            pg_chunks, _ex, _exc = chunker.chunk_single_page(canon_page)
            for ch in pg_chunks:
                srefs = dict(ch.get("source_references") or {})
                srefs["parent_email"] = dict(email_link_meta)
                ch["source_references"] = srefs
            all_chunks.extend(pg_chunks)
    finally:
        pdf_doc.close()

    doc_row = {
        "document_id": doc_id,
        "original_filename": original_filename,
        "document_type": "pdf",
        "source_hash": pdf_sha256,
        "source_file_reference": str(Path(pdf_path).resolve()),
        "total_pages": total_pages,
        "metadata": {
            "schema_version": "stage16_pdf_attachment_v1",
            "parent_email": dict(email_link_meta),
            "extraction_statuses": extraction_statuses,
        },
    }
    return doc_row, all_chunks


def _extract_non_pdf_attachment_to_chunks(
    file_path,
    original_filename,
    file_sha256,
    file_format,
    mime_type,
    email_link_meta,
):
    """Extract a DOCX, XLSX, CSV, TXT, or MD attachment into common units and chunk via Stage 10."""
    doc_id = file_sha256[:16]
    ext_res = document_processor.extract_document_units(
        file_path,
        file_format=file_format,
        original_filename=original_filename,
        file_sha256=file_sha256,
        mime_type=mime_type,
        document_id=doc_id,
    )
    if not ext_res.get("success"):
        raise RuntimeError(
            ext_res.get("error") or f"Failed to extract {file_format.upper()} attachment '{original_filename}'."
        )

    unit_records = ext_res.get("unit_records") or []
    total_units = int(ext_res.get("total_units") or len(unit_records) or 1)
    extraction_statuses = []
    unit_summaries = []
    all_chunks = []

    for u_rec in unit_records:
        extraction_statuses.append(
            (u_rec.get("quality_and_uncertainty") or {}).get("extraction_status") or "COMPLETE"
        )
        u_meta = u_rec.get("unit_metadata") or {}
        unit_summaries.append(
            {
                "unit_index": u_rec.get("physical_page_number"),
                "unit_type": u_meta.get("unit_type"),
                "unit_name": u_meta.get("unit_name"),
                "sheet_name": u_meta.get("sheet_name"),
            }
        )
        pg_chunks, _ex, _exc = chunker.chunk_single_page(u_rec)
        for ch in pg_chunks:
            srefs = dict(ch.get("source_references") or {})
            srefs["parent_email"] = dict(email_link_meta)
            if "file_format" not in srefs:
                srefs["file_format"] = file_format
            if "unit_metadata" not in srefs and u_meta:
                srefs["unit_metadata"] = dict(u_meta)
            ch["source_references"] = srefs
        all_chunks.extend(pg_chunks)

    doc_row = {
        "document_id": doc_id,
        "original_filename": original_filename,
        "document_type": file_format,
        "source_hash": file_sha256,
        "source_file_reference": str(Path(file_path).resolve()),
        "total_pages": total_units,
        "metadata": {
            "schema_version": f"multiformat_{file_format}_attachment_v1",
            "file_format": file_format,
            "mime_type": ext_res.get("mime_type") or mime_type,
            "parent_email": dict(email_link_meta),
            "extraction_statuses": extraction_statuses,
            "units": unit_summaries,
            "warnings": ext_res.get("warnings") or [],
        },
    }
    return doc_row, all_chunks, (ext_res.get("warnings") or [])


def process_email_file(
    eml_path,
    env_path=None,
    vector_index_dir=None,
    uploads_root=None,
    scan_fn=None,
    status_callback=None,
    use_docling_for_scanned=True,
):
    """Run complete Stage 16 multi-format workflow: EML -> Security Scan -> Format Extract -> Stage 10 Chunk -> PostgreSQL -> FAISS Sync."""
    def _emit(step_name, state, message):
        entry = {"step": step_name, "status": state, "message": message}
        stages.append(entry)
        if status_callback is not None:
            status_callback(entry)

    stages = []
    warnings = []
    errors = []
    settings = config.load_env_settings(env_path=env_path)
    base_uploads = Path(uploads_root) if uploads_root else (Path(settings["data_dir"]) / "uploads")
    target_vec_dir = Path(vector_index_dir) if vector_index_dir else Path(settings["vector_index_dir"])
    eml_file = Path(eml_path)

    result = {
        "success": False,
        "status": "FAILED",
        "stages": stages,
        "email": None,
        "attachments": [],
        "unsupported_attachments": [],
        "faiss_sync": None,
        "warnings": warnings,
        "errors": errors,
    }

    if not eml_file.is_file():
        err = f"Email file does not exist: {eml_file}"
        errors.append(err)
        _emit("Email received", "FAILED", err)
        return result

    _emit("Email received", "PASS", f"Received '{eml_file.name}'.")

    # Ensure PostgreSQL schema exists cleanly before hash deduplication
    database.ensure_database_exists(env_path=env_path)
    init_conn = database.get_connection(env_path=env_path)
    try:
        database.initialize_schema(init_conn)
    finally:
        init_conn.close()

    # Create upload-isolated working folder keyed by email SHA-256 so nothing overwrites prior uploads
    raw_sha = email_processor.calculate_sha256(eml_file)
    upload_work_dir = base_uploads / raw_sha[:16]
    att_out_dir = upload_work_dir / "attachments"
    att_out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Extract email metadata, body, and supported attachments
    eml_out = email_processor.process_eml(eml_file, output_dir=att_out_dir)
    warnings.extend(eml_out.get("warnings") or [])
    errors.extend(eml_out.get("errors") or [])
    unsupported_list = list(eml_out.get("unsupported_attachments") or [])
    result["unsupported_attachments"] = unsupported_list

    if not eml_out.get("eml_sha256") or (not eml_out.get("success") and not eml_out.get("body", {}).get("plain_text") and not eml_out.get("attachments")):
        _emit("Email details extracted", "FAILED", "; ".join(errors) or "Failed parsing email.")
        return result

    eml_sha256 = eml_out["eml_sha256"]
    eml_doc_id = eml_sha256[:16]
    meta = eml_out.get("metadata") or {}
    _emit(
        "Email details extracted",
        "PASS",
        f"Subject: '{meta.get('subject') or eml_file.name}' | Attachments found: {len(eml_out.get('attachments') or [])}.",
    )

    # 2. Check duplicate email by exact SHA-256
    existing_email = database.find_document_by_source_hash(eml_sha256, env_path=env_path)
    if existing_email:
        msg = f"Duplicate email detected (document_id={existing_email['document_id']}, sha256={eml_sha256[:12]}...); skipped duplicate ingestion."
        warnings.append(msg)
        _emit("Attachment security scan completed", "SKIPPED", "Skipped because identical email was already ingested.")
        _emit("Document extraction completed", "SKIPPED", msg)
        _emit("Chunking completed", "SKIPPED", "No new chunks needed.")
        _emit("PostgreSQL storage completed", "SKIPPED", f"Existing record retained ({existing_email.get('chunk_count', 0)} chunks).")
        _emit("FAISS synchronization completed", "SKIPPED", "No new chunks added to FAISS.")
        result["success"] = True
        result["status"] = "DUPLICATE_SKIPPED"
        result["email"] = {
            "document_id": existing_email["document_id"],
            "filename": existing_email.get("original_filename"),
            "subject": meta.get("subject"),
            "sender": meta.get("from"),
            "date": meta.get("date"),
            "message_id": meta.get("message_id"),
            "sha256": eml_sha256,
            "duplicate": True,
            "chunks_created": 0,
        }
        return result

    email_link_meta = {
        "email_document_id": eml_doc_id,
        "email_subject": meta.get("subject") or eml_file.name,
        "sender": meta.get("from") or "",
        "date": meta.get("date") or "",
        "message_id": meta.get("message_id") or "",
    }

    # 3. Malware scan every attachment before processing
    scanner = scan_fn if scan_fn is not None else security.scan_file
    raw_attachments = eml_out.get("attachments") or []
    scanned_attachments = []
    safe_to_extract = []

    if not raw_attachments:
        if unsupported_list:
            _emit(
                "Attachment security scan completed",
                "WARN",
                f"No supported attachments to scan ({len(unsupported_list)} unsupported/blocked attachment(s) skipped).",
            )
        else:
            _emit("Attachment security scan completed", "PASS", "No supported attachments to scan.")
    else:
        blocked_count = 0
        for att in raw_attachments:
            scan_res = scanner(att["saved_path"])
            safe = security.is_safe_to_process(scan_res)
            att_name = att.get("original_filename") or att.get("saved_filename")
            att_fmt = att.get("file_format") or Path(att_name or "").suffix.lower().lstrip(".") or "unknown"
            att_record = {
                "original_filename": att_name,
                "saved_path": att.get("saved_path"),
                "sha256": att.get("sha256"),
                "file_format": att_fmt,
                "content_type": att.get("content_type"),
                "scan_status": scan_res.get("status"),
                "safe_to_process": safe,
                "scan_reason": scan_res.get("reason") or scan_res.get("error"),
                "extraction_status": "PENDING" if safe else f"BLOCKED ({scan_res.get('status')})",
                "document_id": None,
                "duplicate": False,
                "chunks_created": 0,
                "error": None if safe else (scan_res.get("reason") or scan_res.get("error")),
            }
            scanned_attachments.append(att_record)
            if safe:
                safe_to_extract.append((att, att_record))
            else:
                blocked_count += 1
                errors.append(
                    f"Attachment '{att_record['original_filename']}' rejected by security scan ({att_record['scan_status']}): {att_record['scan_reason']}"
                )
        _emit(
            "Attachment security scan completed",
            "WARN" if (blocked_count or unsupported_list) else "PASS",
            f"Scanned {len(raw_attachments)} attachment(s): {len(safe_to_extract)} CLEAN, {blocked_count} blocked/failed"
            + (f", {len(unsupported_list)} unsupported/rejected." if unsupported_list else "."),
        )

    # 4 & 5. Extract and Stage-10 chunk safe attachments (PDF, DOCX, XLSX, CSV, TXT, MD)
    docs_and_chunks_to_store = []
    total_att_chunks = 0
    att_extract_failures = 0

    for att, att_rec in safe_to_extract:
        existing_att = database.find_document_by_source_hash(att["sha256"], env_path=env_path)
        if existing_att:
            att_rec["duplicate"] = True
            att_rec["document_id"] = existing_att["document_id"]
            att_rec["extraction_status"] = "DUPLICATE_LINKED"
            warnings.append(
                f"Attachment '{att_rec['original_filename']}' matches existing document_id={existing_att['document_id']}; reused without duplicate chunks."
            )
            continue

        fmt = (att.get("file_format") or att_rec.get("file_format") or "").lower()
        try:
            if fmt == "pdf":
                att_doc_row, att_chunks = _extract_pdf_attachment_to_chunks(
                    att["saved_path"],
                    att_rec["original_filename"],
                    att["sha256"],
                    email_link_meta,
                    upload_work_dir,
                    use_docling_for_scanned=use_docling_for_scanned,
                )
            elif fmt in ("docx", "xlsx", "csv", "txt", "md"):
                att_doc_row, att_chunks, ext_warnings = _extract_non_pdf_attachment_to_chunks(
                    att["saved_path"],
                    att_rec["original_filename"],
                    att["sha256"],
                    fmt,
                    att.get("content_type"),
                    email_link_meta,
                )
                warnings.extend(ext_warnings)
            else:
                raise ValueError(f"Unsupported safe attachment format '{fmt}'.")
            att_rec["document_id"] = att_doc_row["document_id"]
            att_rec["chunks_created"] = len(att_chunks)
            att_rec["extraction_status"] = "EXTRACTED"
            total_att_chunks += len(att_chunks)
            docs_and_chunks_to_store.append((att_doc_row, att_chunks, att_rec))
        except Exception as exc:
            att_extract_failures += 1
            att_rec["extraction_status"] = "FAILED"
            att_rec["error"] = f"{type(exc).__name__}: {exc}"
            errors.append(f"Failed processing attachment '{att_rec['original_filename']}': {att_rec['error']}")

    _emit(
        "Document extraction completed",
        "WARN" if (att_extract_failures or errors or unsupported_list) else "PASS",
        f"Extracted {len(docs_and_chunks_to_store)} new safe attachment(s) ({att_extract_failures} failed).",
    )

    # Build email chunks and include linked attachment document IDs cleanly
    eml_doc_row, eml_chunks = _build_email_doc_and_chunks(eml_out)
    eml_doc_row["metadata"]["attachment_document_ids"] = [r["document_id"] for r in scanned_attachments if r.get("document_id")]
    if unsupported_list:
        eml_doc_row["metadata"]["unsupported_attachments"] = unsupported_list
    total_chunks_built = len(eml_chunks) + total_att_chunks
    _emit(
        "Chunking completed",
        "PASS",
        f"Created {len(eml_chunks)} email chunk(s) and {total_att_chunks} attachment chunk(s) via Stage 10 chunking.",
    )

    # 6. Store email + safe extracted attachments in PostgreSQL (never overwriting existing Treasury docs)
    total_chunks_stored = 0
    try:
        eml_ing = database.ingest_document_chunks(eml_doc_row, eml_chunks, env_path=env_path)
        total_chunks_stored += eml_ing["chunks_upserted"]
        for att_doc_row, att_chunks, att_rec in docs_and_chunks_to_store:
            att_ing = database.ingest_document_chunks(att_doc_row, att_chunks, env_path=env_path)
            total_chunks_stored += att_ing["chunks_upserted"]
        _emit(
            "PostgreSQL storage completed",
            "PASS",
            f"Stored {1 + len(docs_and_chunks_to_store)} document(s) and {total_chunks_stored} chunk(s) in PostgreSQL.",
        )
    except Exception as exc:
        err = f"PostgreSQL storage failed: {config.sanitize_connection_error(exc, settings.get('database_url', ''))}"
        errors.append(err)
        _emit("PostgreSQL storage completed", "FAILED", err)
        return result

    # 7. Synchronize FAISS incrementally without rebuilding/losing existing chunks
    try:
        sync_res = search.sync_faiss_index(env_path=env_path, vector_index_dir=target_vec_dir)
        result["faiss_sync"] = sync_res
        _emit(
            "FAISS synchronization completed",
            "PASS",
            f"FAISS synced: +{sync_res.get('added_chunks', 0)} chunk(s), total_indexed_chunks={sync_res.get('total_indexed_chunks')}, total_indexed_vectors={sync_res.get('total_indexed_vectors')}.",
        )
    except Exception as exc:
        err = f"FAISS synchronization failed: {exc}"
        errors.append(err)
        _emit("FAISS synchronization completed", "FAILED", err)
        return result

    result["success"] = True
    result["status"] = "COMPLETED_WITH_WARNINGS" if (errors or warnings) else "COMPLETED"
    result["email"] = {
        "document_id": eml_doc_id,
        "filename": eml_file.name,
        "subject": eml_doc_row["metadata"]["subject"],
        "sender": eml_doc_row["metadata"]["sender"],
        "to": eml_doc_row["metadata"]["to"],
        "date": eml_doc_row["metadata"]["date"],
        "message_id": eml_doc_row["metadata"]["message_id"],
        "sha256": eml_sha256,
        "duplicate": False,
        "chunks_created": len(eml_chunks),
    }
    result["attachments"] = scanned_attachments
    return result


def process_uploaded_email_bytes(
    filename,
    raw_bytes,
    env_path=None,
    vector_index_dir=None,
    uploads_root=None,
    scan_fn=None,
    status_callback=None,
    use_docling_for_scanned=True,
):
    """Save uploaded .eml bytes safely into an isolated workspace and run process_email_file()."""
    settings = config.load_env_settings(env_path=env_path)
    base_uploads = Path(uploads_root) if uploads_root else (Path(settings["data_dir"]) / "uploads")
    sha = hashlib.sha256(raw_bytes).hexdigest()
    safe_name = email_processor.make_safe_filename(filename, "uploaded_email.eml")
    if not safe_name.lower().endswith(".eml"):
        safe_name = f"{safe_name}.eml"
    incoming_dir = base_uploads / sha[:16]
    incoming_dir.mkdir(parents=True, exist_ok=True)
    saved_eml = incoming_dir / safe_name
    saved_eml.write_bytes(raw_bytes)
    return process_email_file(
        saved_eml,
        env_path=env_path,
        vector_index_dir=vector_index_dir,
        uploads_root=base_uploads,
        scan_fn=scan_fn,
        status_callback=status_callback,
        use_docling_for_scanned=use_docling_for_scanned,
    )


def ask_question(
    question: str,
    top_k: int = 5,
    document_id: Optional[str] = None,
    content_type: Optional[str] = None,
    credential_label: str = "KEY_1",
    enable_query_expansion: bool = True,
    enable_context_expansion: bool = True,
    enable_metadata_retrieval: bool = True,
):
    """Run hybrid retrieval (Stage 15.1 + 15.3), parent-child context expansion (Stage 15.2), and grounded Gemini QA."""
    return answer.answer_question(
        question=question,
        top_k=top_k,
        document_id=document_id,
        content_type=content_type,
        credential_label=credential_label,
        enable_query_expansion=enable_query_expansion,
        enable_context_expansion=enable_context_expansion,
        enable_metadata_retrieval=enable_metadata_retrieval,
    )


def create_fastapi_app():
    """Create and configure the FastAPI backend application cleanly."""
    fastapi_app = FastAPI(title="Document Intelligence System", version="stage14_v1")

    class QuestionRequest(BaseModel):
        question: str
        top_k: int = 5
        document_id: Optional[str] = None
        content_type: Optional[str] = None
        enable_query_expansion: bool = True
        enable_context_expansion: bool = True
        enable_metadata_retrieval: bool = True

    @fastapi_app.get("/health")
    def health_check():
        """Verify PostgreSQL configuration and cached FAISS index readiness without exposing secrets."""
        db_cfg = config.get_database_config()
        cache_stats = search.get_index_cache_stats()
        return {
            "status": "ok",
            "database_configured": bool(db_cfg.get("configured")),
            "database_ready": bool(db_cfg.get("configured") and not db_cfg.get("error")),
            "vector_cache": cache_stats,
        }

    @fastapi_app.post("/ask")
    def ask_endpoint(payload: QuestionRequest):
        """Answer a document or email question using Stage 13 hybrid search and Stage 14 Gemini grounding."""
        clean_q = str(payload.question or "").strip()
        if not clean_q:
            return JSONResponse(
                status_code=400,
                content={
                    "answer": "Please enter a non-empty question.",
                    "citations": [],
                    "confidence_status": "INSUFFICIENT_EVIDENCE",
                    "limitations": ["Empty question provided."],
                    "retrieved_chunks": [],
                    "generation_metadata": {"error_category": "INVALID_INPUT", "api_called": False},
                },
            )

        if payload.top_k < 1 or payload.top_k > 20:
            return JSONResponse(
                status_code=400,
                content={
                    "answer": "top_k must be between 1 and 20.",
                    "citations": [],
                    "confidence_status": "INSUFFICIENT_EVIDENCE",
                    "limitations": ["Invalid top_k parameter."],
                    "retrieved_chunks": [],
                    "generation_metadata": {"error_category": "INVALID_INPUT", "api_called": False},
                },
            )

        try:
            return ask_question(
                question=clean_q,
                top_k=payload.top_k,
                document_id=payload.document_id,
                content_type=payload.content_type,
                enable_query_expansion=payload.enable_query_expansion,
                enable_context_expansion=payload.enable_context_expansion,
                enable_metadata_retrieval=payload.enable_metadata_retrieval,
            )
        except Exception as exc:
            creds = gemini_vision.load_api_credentials()
            db_url = config.load_env_settings().get("database_url", "")
            safe_err = config.sanitize_connection_error(
                gemini_vision.sanitize_text(f"{type(exc).__name__}: {exc}", list(creds.values())),
                db_url,
            )
            return JSONResponse(
                status_code=503,
                content={
                    "answer": "Retrieval or processing failed cleanly before answer generation.",
                    "citations": [],
                    "confidence_status": "INSUFFICIENT_EVIDENCE",
                    "limitations": [safe_err],
                    "retrieved_chunks": [],
                    "generation_metadata": {"error_category": "SERVICE_UNAVAILABLE", "error_message": safe_err, "api_called": False},
                },
            )

    return fastapi_app


FASTAPI_ERROR = None
app = create_fastapi_app()
