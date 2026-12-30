"""Main pipeline orchestrator and FastAPI service for grounded document question answering."""

from contextlib import contextmanager
from datetime import datetime, timezone
import gc
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Optional
import uuid

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from PIL import Image
from pydantic import BaseModel
import pymupdf

import answer
import chunker
import config
import conservation_checker
import database
import document_processor
import email_processor
import gemini_vision
import orientation_pilot
import region_assessor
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


def _sort_native_pdf_blocks_reading_order(blocks, page_width):
    """Sort PyMuPDF text blocks cleanly, separating left/right columns on multi-column layouts."""
    valid = []
    for b in (blocks or []):
        if len(b) < 5:
            continue
        x0, y0, x1, y1, txt = float(b[0]), float(b[1]), float(b[2]), float(b[3]), str(b[4] or "").strip()
        if txt:
            valid.append((x0, y0, x1, y1, txt))
    if not valid or not page_width or page_width <= 0:
        valid.sort(key=lambda item: (round(item[1], 1), round(item[0], 1)))
        return valid

    mid = page_width * 0.5
    left_cols = [b for b in valid if b[2] <= page_width * 0.52 and (b[2] - b[0]) <= page_width * 0.52]
    right_cols = [b for b in valid if b[0] >= page_width * 0.48 and (b[2] - b[0]) <= page_width * 0.52]
    is_two_col = len(left_cols) >= 2 and len(right_cols) >= 2

    if not is_two_col:
        valid.sort(key=lambda item: (round(item[1], 1), round(item[0], 1)))
        return valid

    col_top = min(min(b[1] for b in left_cols), min(b[1] for b in right_cols))
    col_bottom = max(max(b[3] for b in left_cols), max(b[3] for b in right_cols))
    top_banners, mid_left, mid_right, bottom_footers = [], [], [], []
    for b in valid:
        width_ratio = (b[2] - b[0]) / page_width
        if b[3] <= col_top + 2.0 and width_ratio > 0.52:
            top_banners.append(b)
        elif b[1] >= col_bottom - 2.0 and width_ratio > 0.52:
            bottom_footers.append(b)
        elif b[2] <= page_width * 0.54:
            mid_left.append(b)
        else:
            mid_right.append(b)

    for grp in (top_banners, mid_left, mid_right, bottom_footers):
        grp.sort(key=lambda item: (round(item[1], 1), round(item[0], 1)))
    return top_banners + mid_left + mid_right + bottom_footers


def _detect_native_text_rotation_deg(pdf_doc, page_num):
    """Lightweight check of PyMuPDF line direction vectors to spot visually rotated text even when metadata=0."""
    try:
        page = pdf_doc.load_page(page_num - 1)
        tdict = page.get_text("dict") or {}
    except Exception:
        return False
    upright_chars = 0
    rotated_chars = 0
    for blk in tdict.get("blocks") or []:
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines") or []:
            d = ln.get("dir")
            txt = "".join(str(sp.get("text") or "") for sp in (ln.get("spans") or [])).strip()
            w = len(txt)
            if not w or not d or len(d) < 2:
                continue
            dx, dy = float(d[0]), float(d[1])
            if dx > 0.7 and abs(dy) < 0.5:
                upright_chars += w
            else:
                rotated_chars += w
    total = upright_chars + rotated_chars
    if total == 0:
        return False
    return (rotated_chars / total) >= 0.35


def _render_single_pdf_page_to_png(pdf_doc, page_num, out_path, dpi=200):
    """Render a single PDF page on demand at the requested DPI."""
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    page = pdf_doc.load_page(page_num - 1)
    zoom = float(dpi) / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    pix.save(str(out_p))
    return {
        "page_number": int(page_num),
        "image_path": str(out_p),
        "width": int(pix.width),
        "height": int(pix.height),
    }


def assess_visual_complexity(pprof, raw_text="", settings=None):
    """
    Preserve the primary 30-character routing threshold while using lightweight visual
    indicators to flag >=30-char mixed-content pages for selective region assessment.
    """
    cfg = settings or {}
    min_draw = int(cfg.get("visual_min_drawing_count", 25))
    min_img_cov = float(cfg.get("visual_min_image_cov", 0.10))
    min_draw_cov = float(cfg.get("visual_min_drawing_cov", 0.15))

    char_cnt = int(pprof.get("native_char_count") or 0)
    img_cnt = int(pprof.get("image_count") or 0)
    img_cov = float(pprof.get("image_coverage_ratio") or 0.0)
    draw_cnt = int(pprof.get("drawing_count") or 0)
    draw_cov = float(pprof.get("drawing_coverage_ratio") or 0.0)
    blk_cnt = int(pprof.get("text_block_count") or 0)
    classes = set(pprof.get("classifications") or [])

    reasons = []
    if not pprof.get("has_native_text") or char_cnt < 30:
        reasons.append("low_or_absent_native_text")
    if "SCANNED_IMAGE" in classes or "IMAGE_HEAVY" in classes:
        reasons.append("profile_image_heavy_or_scanned")
    if img_cnt > 0 and (img_cov >= min_img_cov or char_cnt < 600):
        reasons.append("significant_embedded_images")
    if draw_cnt >= min_draw and (draw_cov >= min_draw_cov or char_cnt < 800):
        reasons.append("significant_vector_drawings")
    if "MIXED_CONTENT" in classes and (img_cov >= min_img_cov or draw_cov >= min_draw_cov):
        reasons.append("mixed_text_and_visual_layout")
    if blk_cnt >= 12 and char_cnt > 0 and (char_cnt / max(1, blk_cnt)) < 35:
        reasons.append("fragmented_short_text_blocks")
    if "<!-- image -->" in str(raw_text or ""):
        reasons.append("image_placeholder_present")

    # Primary routing rule: native_char_count < 30 -> Docling + RapidOCR; >= 30 -> PyMuPDF native
    needs_docling = bool("low_or_absent_native_text" in reasons)
    needs_region = bool(
        reasons
        and (
            "significant_embedded_images" in reasons
            or "significant_vector_drawings" in reasons
            or "mixed_text_and_visual_layout" in reasons
            or "profile_image_heavy_or_scanned" in reasons
            or "image_placeholder_present" in reasons
        )
    )
    return {
        "needs_docling": needs_docling,
        "needs_region_assessment": needs_region,
        "reasons": reasons,
    }


def _extract_native_pdf_page_record(
    pdf_doc,
    page_num,
    doc_id,
    doc_filename,
    doc_sha256,
    total_pages,
    pprof,
    man_entry,
    orientation_rec=None,
):
    """Build a Stage 9/10 canonical_page_v1 dictionary from a born-digital PyMuPDF page with column-aware sorting."""
    page = pdf_doc.load_page(page_num - 1)
    page_w = float(page.rect.width or 1.0)
    page_h = float(page.rect.height or 1.0)
    sorted_blocks = _sort_native_pdf_blocks_reading_order(page.get_text("blocks"), page_w)
    raw_text = "\n\n".join(b[4] for b in sorted_blocks).strip() or (page.get_text("text") or "").strip()

    orient = orientation_rec or {}
    applied_rot = int(orient.get("applied_rotation_deg_clockwise") or 0)
    orig_dims = orient.get("original_dimensions") or {"width": man_entry.get("width"), "height": man_entry.get("height")}
    corr_dims = orient.get("corrected_dimensions") or orig_dims
    sx = (float(orig_dims["width"]) / page_w) if orig_dims.get("width") else 1.0
    sy = (float(orig_dims["height"]) / page_h) if orig_dims.get("height") else 1.0

    local_tables = []
    try:
        tf = page.find_tables()
        for t_idx, tbl in enumerate(getattr(tf, "tables", []) or []):
            rows = tbl.extract() or []
            if not rows:
                continue
            headers = [str(c or "").strip() for c in rows[0]]
            body_rows = [[str(c or "").strip() for c in r] for r in rows[1:]]
            bbox_px = None
            if getattr(tbl, "bbox", None):
                bx = [
                    round(float(tbl.bbox[0]) * sx, 2),
                    round(float(tbl.bbox[1]) * sy, 2),
                    round(float(tbl.bbox[2]) * sx, 2),
                    round(float(tbl.bbox[3]) * sy, 2),
                ]
                if applied_rot != 0 and orig_dims.get("width") and orig_dims.get("height"):
                    bx = orientation_pilot.transform_bbox(bx, orig_dims["width"], orig_dims["height"], applied_rot)
                bbox_px = bx
            local_tables.append({
                "table_index": t_idx,
                "headers": headers,
                "rows": body_rows,
                "bbox": bbox_px,
            })
    except Exception:
        local_tables = []

    orient_uncertain = orient.get("status") == "ORIENTATION_UNCERTAIN"
    ext_status = "NEEDS_REVIEW" if orient_uncertain else "COMPLETE"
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
            "rendered_image_sha256": orient.get("original_image_sha256"),
            "canonical_image_path": orient.get("corrected_image_path") or man_entry.get("image_path"),
            "canonical_image_sha256": orient.get("corrected_image_sha256"),
            "image_dimensions_px": corr_dims,
            "coordinate_system": "corrected_upright_pixels" if applied_rot else "rendered_page_pixels",
        },
        "orientation": {
            "pdf_rotation_metadata_deg": pprof.get("rotation_metadata", 0),
            "rotation_applied_deg": applied_rot,
            "is_orientation_corrected": bool(orient.get("is_orientation_corrected", False)),
            "orientation_status": orient.get("status", "ALREADY_UPRIGHT"),
            "coordinate_transformation": orient.get("coordinate_transformation"),
        },
        "page_profile": pprof,
        "quality_and_uncertainty": {
            "extraction_status": ext_status,
            "visual_reconstruction_status": "NONE",
            "human_verified": False,
            "error": orient.get("reason") if orient_uncertain else None,
            "questionable_ocr_cells": [],
            "flagged_financial_values": [],
            "not_verifiable_rows": [],
            "visual_diagram_metadata": {},
            "has_unresolved_uncertainty": orient_uncertain,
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
            "extraction_method": "PyMuPDF column-aware native text & table extraction (Phase 2 M1)",
        },
    }


def _crop_region_to_png(image_path, bbox_px, out_crop_path, padding=12):
    """Crop a pixel bbox [x0, y0, x1, y1] safely from an upright PNG for budgeted Vision extraction."""
    with Image.open(image_path) as im:
        w, h = im.size
        if not bbox_px or len(bbox_px) != 4:
            im.save(out_crop_path)
            return [0, 0, w, h]
        x0 = max(0, int(float(bbox_px[0])) - padding)
        y0 = max(0, int(float(bbox_px[1])) - padding)
        x1 = min(w, int(float(bbox_px[2])) + padding)
        y1 = min(h, int(float(bbox_px[3])) + padding)
        if x1 <= x0 + 10 or y1 <= y0 + 10:
            im.save(out_crop_path)
            return [0, 0, w, h]
        cropped = im.crop((x0, y0, x1, y1))
        cropped.save(out_crop_path)
        return [x0, y0, x1, y1]


def _run_pdf_conservation_check(pdf_path, canon_pages):
    """Run source-to-extraction conservation check on a PDF one page at a time."""
    path = Path(str(pdf_path or ""))
    if not path.is_file():
        return {
            "format": "pdf",
            "status": "ERROR",
            "pages_checked": 0,
            "pages_pass": 0,
            "pages_review_needed": 0,
            "pages_not_applicable": 0,
            "warnings": [f"Source PDF file not found for conservation check: {path}"],
        }
    pdf_doc = None
    pages_pass = 0
    pages_review = 0
    pages_na = 0
    warnings = []
    try:
        pdf_doc = pymupdf.open(str(path))
        for cp in canon_pages or []:
            pg_num = int(cp.get("physical_page_number") or 0)
            native_text = ""
            if 1 <= pg_num <= len(pdf_doc):
                native_text = pdf_doc[pg_num - 1].get_text("text") or ""
            res = conservation_checker.check_pdf_page_conservation(native_text, cp)
            st = res.get("status")
            if st == "PASS":
                pages_pass += 1
            elif st == "REVIEW_NEEDED":
                pages_review += 1
                warnings.append(f"Page {pg_num}: {'; '.join(res.get('warnings') or ['REVIEW_NEEDED'])}")
            else:
                pages_na += 1
    except Exception as exc:
        logger.warning("PDF conservation check error for %s: %s: %s", path.name, type(exc).__name__, exc)
        return {
            "format": "pdf",
            "status": "ERROR",
            "pages_checked": pages_pass + pages_review,
            "pages_pass": pages_pass,
            "pages_review_needed": pages_review,
            "pages_not_applicable": pages_na,
            "error": f"{type(exc).__name__}: {exc}",
            "warnings": [f"Conservation check failed: {type(exc).__name__}: {exc}"],
        }
    finally:
        if pdf_doc is not None:
            pdf_doc.close()

    checked = pages_pass + pages_review
    if checked == 0:
        status = "NOT_APPLICABLE"
        warnings.append("No native PDF text present (scanned/image PDF); native conservation check not applicable.")
    elif pages_review > 0:
        status = "REVIEW_NEEDED"
    else:
        status = "PASS"
    return {
        "format": "pdf",
        "status": status,
        "pages_checked": checked,
        "pages_pass": pages_pass,
        "pages_review_needed": pages_review,
        "pages_not_applicable": pages_na,
        "warnings": warnings[:25],
    }


def _run_document_conservation_check(file_path, file_format, unit_records):
    """Run format-appropriate source-to-extraction conservation check without blocking ingestion."""
    fmt = str(file_format or "").strip().lower()
    path = Path(str(file_path or ""))
    if fmt not in ("csv", "xlsx", "docx"):
        return {
            "format": fmt or "unknown",
            "status": "NOT_APPLICABLE",
            "warnings": [f"No independent source-to-extraction conservation method defined for format '{fmt or 'unknown'}'."],
        }
    if not path.is_file():
        return {
            "format": fmt,
            "status": "ERROR",
            "error": f"Source file not found: {path}",
            "warnings": [f"Source file not found for conservation check: {path}"],
        }
    try:
        if fmt == "csv":
            return conservation_checker.check_csv_conservation(path, unit_records)
        if fmt == "xlsx":
            return conservation_checker.check_xlsx_conservation(path, unit_records)
        return conservation_checker.check_docx_conservation(path, unit_records)
    except Exception as exc:
        logger.warning("Conservation check error (%s) for %s: %s: %s", fmt, path.name, type(exc).__name__, exc)
        return {
            "format": fmt,
            "status": "ERROR",
            "error": f"{type(exc).__name__}: {exc}",
            "warnings": [f"Conservation check failed: {type(exc).__name__}: {exc}"],
        }


def _extract_pdf_attachment_to_chunks(
    pdf_path,
    original_filename,
    pdf_sha256,
    email_link_meta,
    work_dir,
    use_docling_for_scanned=True,
    env_path=None,
    enable_runtime_vision=None,
    max_vision_calls=None,
    vision_generate_fn=None,
):
    """Validate, render, orientation-correct, profile, extract, optionally Vision-reconstruct, and chunk a PDF."""
    validation = document_processor.validate_pdf(pdf_path)
    if not validation.get("valid"):
        raise ValueError(validation.get("error") or "Invalid PDF file.")

    settings = config.load_env_settings(env_path=env_path)
    runtime_vision = (
        bool(settings.get("enable_runtime_vision", False))
        if enable_runtime_vision is None
        else bool(enable_runtime_vision)
    )
    vision_budget = (
        int(settings.get("max_vision_calls_per_doc", 5))
        if max_vision_calls is None
        else max(0, int(max_vision_calls))
    )

    doc_id = pdf_sha256[:16]
    total_pages = int(validation["page_count"])

    att_work = Path(work_dir) / f"att_{doc_id}"
    rendered_dir = att_work / "rendered_pages"
    corrected_dir = att_work / "corrected_pages"
    crops_dir = att_work / "vision_crops"
    extracted_dir = att_work / "extracted_pages"
    profile_path = att_work / "pdf_profile_report.json"

    # Fast lightweight PDF profile first (zero page rendering)
    profile_report = document_processor.profile_pdf(pdf_path, output_path=profile_path)
    prof_by_pg = {int(p["page_number"]): p for p in (profile_report.get("pages") or [])}

    pdf_doc = pymupdf.open(str(pdf_path))
    canon_pages = []
    failed_pages = []
    failed_pg_nums = set()
    methods_used = set()
    vision_calls_used = 0
    vision_quota_exhausted = False
    vision_telemetry = []
    try:
        # Stage 1 & 2: Primary 30-char routing + selective 200-DPI rendering & orientation check
        shared_ocr = None
        orientation_by_pg = {}
        image_override_map = {}
        man_by_pg = {}
        complexity_by_pg = {}
        docling_pages = []

        for pg in range(1, total_pages + 1):
            try:
                pprof = prof_by_pg.get(pg, {})
                comp = assess_visual_complexity(pprof, settings=settings)
                complexity_by_pg[pg] = comp
                pdf_rot = int(pprof.get("rotation_metadata") or 0)
                native_rot_suspected = (not comp["needs_docling"]) and _detect_native_text_rotation_deg(pdf_doc, pg)

                # Render 200-DPI PNG + run RapidOCR orientation check ONLY when low-text or rotation suspected
                if comp["needs_docling"] or pdf_rot != 0 or native_rot_suspected:
                    man_entry = _render_single_pdf_page_to_png(
                        pdf_doc, pg, rendered_dir / f"page_{pg:03d}.png", dpi=200
                    )
                    man_by_pg[pg] = man_entry
                    orec = orientation_pilot.correct_rendered_image_orientation(
                        man_entry["image_path"],
                        corrected_dir / f"page_{pg:03d}_upright.png",
                        page_number=pg,
                        pdf_rotation_metadata_deg=pdf_rot,
                        ocr_engine=shared_ocr,
                        use_cv_prescreen=True,
                    )
                    if shared_ocr is None and orec.get("polarity_candidates"):
                        try:
                            from rapidocr import RapidOCR
                            shared_ocr = RapidOCR(params={"Global.use_cls": False})
                        except Exception:
                            shared_ocr = None
                    orientation_by_pg[pg] = orec
                    if orec.get("is_orientation_corrected"):
                        image_override_map[pg] = orec["corrected_image_path"]
                else:
                    page_obj = pdf_doc.load_page(pg - 1)
                    zoom = 200.0 / 72.0
                    man_by_pg[pg] = {
                        "page_number": pg,
                        "image_path": None,
                        "width": int(round(float(page_obj.rect.width or 0) * zoom)),
                        "height": int(round(float(page_obj.rect.height or 0) * zoom)),
                    }
                    orientation_by_pg[pg] = {
                        "page_number": pg,
                        "status": "ALREADY_UPRIGHT",
                        "applied_rotation_deg_clockwise": 0,
                        "is_orientation_corrected": False,
                    }

                orec = orientation_by_pg[pg]
                if use_docling_for_scanned and (
                    comp["needs_docling"] or orec.get("is_orientation_corrected") or native_rot_suspected
                ):
                    docling_pages.append(pg)
            except Exception as pg_exc:
                failed_pg_nums.add(pg)
                failed_pages.append({"page_number": pg, "error": f"{type(pg_exc).__name__}: {pg_exc}"})

        docling_results = {}
        docling_pages_returned = 0
        if docling_pages:
            try:
                docling_out = document_processor.extract_pages_with_docling(
                    docling_pages,
                    rendered_dir=rendered_dir,
                    output_dir=extracted_dir,
                    report_path=att_work / "docling_report.json",
                    resume=False,
                    image_override_map=image_override_map or None,
                    orientation_metadata_map=orientation_by_pg or None,
                )
                if not isinstance(docling_out, dict) or not isinstance(docling_out.get("pages"), list):
                    raise ValueError("Docling extractor returned invalid output contract (expected dict with 'pages' list).")
                docling_items = docling_out["pages"]
                docling_pages_returned = len(docling_items)
                for p_item in docling_items:
                    if isinstance(p_item, dict) and p_item.get("page_number"):
                        docling_results[int(p_item["page_number"])] = p_item
                for dpg in docling_pages:
                    if dpg not in docling_results and dpg not in failed_pg_nums:
                        failed_pg_nums.add(dpg)
                        failed_pages.append({"page_number": dpg, "error": "Docling extractor did not return requested page."})
            except Exception as docling_exc:
                for dpg in docling_pages:
                    if dpg not in failed_pg_nums:
                        failed_pg_nums.add(dpg)
                        failed_pages.append({"page_number": dpg, "error": f"Docling batch error ({type(docling_exc).__name__}: {docling_exc})"})

        # Build canonical page records so cross-page tables and region checks can inspect across pages
        for pg in range(1, total_pages + 1):
            if pg in failed_pg_nums:
                continue
            try:
                pprof = prof_by_pg.get(pg, {})
                man_entry = man_by_pg.get(pg, {})
                orec = orientation_by_pg.get(pg, {})
                comp = complexity_by_pg.get(pg, {})

                if pg in docling_results:
                    src = docling_results[pg]
                    raw_md = src.get("raw_markdown") or ""
                    ext_st = src.get("status") or "PARTIAL"
                    if ext_st == "FAILED" or (not raw_md.strip() and not (src.get("tables_data") or [])):
                        failed_pg_nums.add(pg)
                        failed_pages.append({
                            "page_number": pg,
                            "error": src.get("error") or "Docling/OCR returned empty content (status=FAILED).",
                        })
                        continue
                    methods_used.add("Docling+RapidOCR")
                    if orec.get("status") == "ORIENTATION_UNCERTAIN" and ext_st == "COMPLETE":
                        ext_st = "NEEDS_REVIEW"
                    q_cells = src.get("questionable_ocr_cells") or []
                    canon_img = orec.get("corrected_image_path") or src.get("image_path") or man_entry.get("image_path")
                    canon_dims = orec.get("corrected_dimensions") or src.get("canonical_dimensions") or {
                        "width": man_entry.get("width"),
                        "height": man_entry.get("height"),
                    }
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
                            "rendered_image_sha256": orec.get("original_image_sha256"),
                            "canonical_image_path": canon_img,
                            "canonical_image_sha256": orec.get("corrected_image_sha256"),
                            "image_dimensions_px": canon_dims,
                            "coordinate_system": "corrected_upright_pixels" if orec.get("is_orientation_corrected") else "rendered_page_pixels",
                        },
                        "orientation": {
                            "pdf_rotation_metadata_deg": pprof.get("rotation_metadata", 0),
                            "rotation_applied_deg": orec.get("applied_rotation_deg_clockwise", src.get("rotation_applied_deg", 0)),
                            "is_orientation_corrected": bool(orec.get("is_orientation_corrected", False)),
                            "orientation_status": orec.get("status", "ALREADY_UPRIGHT"),
                            "coordinate_transformation": orec.get("coordinate_transformation"),
                        },
                        "page_profile": pprof,
                        "quality_and_uncertainty": {
                            "extraction_status": ext_st,
                            "visual_reconstruction_status": "NONE",
                            "human_verified": False,
                            "error": src.get("error") or (orec.get("reason") if orec.get("status") == "ORIENTATION_UNCERTAIN" else None),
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
                            "extraction_method": "Docling + RapidOCR (Phase 2 M1)",
                        },
                    }
                else:
                    methods_used.add("PyMuPDF_native")
                    canon_page = _extract_native_pdf_page_record(
                        pdf_doc,
                        pg,
                        doc_id,
                        original_filename,
                        pdf_sha256,
                        total_pages,
                        pprof,
                        man_entry,
                        orientation_rec=orec,
                    )

                # Stage 3: Region assessment & strictly budgeted Gemini Vision on flagged pages only
                md_cur = (canon_page.get("content") or {}).get("ocr_extracted_markdown") or ""
                ltbls_cur = (canon_page.get("content") or {}).get("local_tables") or []
                has_collapsed_tbl = any(
                    len(t.get("headers") or []) <= 1 and len(t.get("rows") or []) <= 1 and (t.get("rows") or [])
                    for t in ltbls_cur
                )
                should_assess_regions = bool(
                    comp.get("needs_region_assessment")
                    or "<!-- image -->" in md_cur
                    or has_collapsed_tbl
                    or (pg in docling_results and docling_results[pg].get("visual_items"))
                )
                if should_assess_regions:
                    docling_like = dict(docling_results.get(pg) or {})
                    if not docling_like:
                        docling_like = {
                            "raw_markdown": md_cur,
                            "tables_data": (canon_page.get("content") or {}).get("local_tables") or [],
                            "canonical_dimensions": (canon_page.get("source_selection") or {}).get("image_dimensions_px"),
                        }
                    canon_dims = (canon_page.get("source_selection") or {}).get("image_dimensions_px") or {}
                    canon_img_p = (canon_page.get("source_selection") or {}).get("canonical_image_path")
                    reg_res = region_assessor.assess_in_memory_page(
                        pg,
                        docling_like,
                        pdf_path=pdf_path,
                        page_width=canon_dims.get("width"),
                        page_height=canon_dims.get("height"),
                        image_path=canon_img_p,
                        min_image_cov=settings.get("visual_min_image_cov", 0.10),
                    )
                    gemini_regions = [r for r in reg_res.get("regions", []) if r.get("decision") == "GEMINI_REQUIRED"]
                    if gemini_regions:
                        crops_dir.mkdir(parents=True, exist_ok=True)
                        skipped_vision_reasons = []
                        for r_idx, greg in enumerate(gemini_regions, 1):
                            if not runtime_vision:
                                skipped_vision_reasons.append("ENABLE_RUNTIME_VISION=false")
                                break
                            if vision_quota_exhausted:
                                skipped_vision_reasons.append("Gemini quota exhausted (HTTP 429)")
                                break
                            if vision_calls_used >= vision_budget:
                                skipped_vision_reasons.append(f"Reached MAX_VISION_CALLS_PER_DOC={vision_budget}")
                                break
                            if not canon_img_p or not Path(canon_img_p).is_file():
                                lazy_man = _render_single_pdf_page_to_png(
                                    pdf_doc, pg, rendered_dir / f"page_{pg:03d}.png", dpi=200
                                )
                                canon_img_p = lazy_man["image_path"]
                                canon_page["source_selection"]["rendered_image_path"] = canon_img_p
                                canon_page["source_selection"]["canonical_image_path"] = canon_img_p
                            if not canon_img_p or not Path(canon_img_p).is_file():
                                skipped_vision_reasons.append("Missing upright PNG for Vision crop")
                                continue

                            crop_path = crops_dir / f"page_{pg:03d}_{greg['region_id']}.png"
                            used_bbox = _crop_region_to_png(canon_img_p, greg.get("bbox"), crop_path)
                            is_collapsed_matrix = bool((greg.get("metadata") or {}).get("collapsed_matrix"))
                            if is_collapsed_matrix and crop_path.is_file():
                                ocr_blks = (canon_page.get("content") or {}).get("ocr_blocks") or []
                                vert_cnt = 0
                                horiz_cnt = 0
                                for ob in ocr_blks:
                                    bb = ob.get("bbox")
                                    if isinstance(bb, (list, tuple)) and len(bb) == 4:
                                        bw = abs(float(bb[2]) - float(bb[0]))
                                        bh = abs(float(bb[3]) - float(bb[1]))
                                        if bh > bw * 1.25:
                                            vert_cnt += 1
                                        elif bw > bh * 1.25:
                                            horiz_cnt += 1
                                if vert_cnt > horiz_cnt and vert_cnt >= 3:
                                    with Image.open(crop_path) as m_img:
                                        m_img.rotate(-90, expand=True).save(crop_path)
                                else:
                                    try:
                                        import matrix_geometry
                                        matrix_geometry.ensure_upright_matrix_image(crop_path, save_in_place=True)
                                    except Exception as orient_err:
                                        print(f"Warning: matrix orientation check skipped on page {pg}: {orient_err}")
                            vision_calls_used += 1
                            vres = gemini_vision.extract_visual_page(
                                crop_path,
                                pg,
                                env_path=env_path,
                                generate_fn=vision_generate_fn,
                                layout_hint=(
                                    "matrix"
                                    if is_collapsed_matrix
                                    else ("infographic" if greg.get("region_type") in ("infographic", "timeline") else None)
                                ),
                            )
                            vision_telemetry.append({
                                "page_number": pg,
                                "region_id": greg["region_id"],
                                "region_type": greg.get("region_type"),
                                "model_name": vres.get("model_name"),
                                "response_status": vres.get("response_status"),
                                "error_category": vres.get("error_category"),
                                "attempts_made": vres.get("attempts_made"),
                                "retry_count": vres.get("retry_count"),
                                "processing_time_seconds": vres.get("processing_time_seconds"),
                                "prompt_token_count": vres.get("prompt_token_count"),
                                "candidates_token_count": vres.get("candidates_token_count"),
                                "total_token_count": vres.get("total_token_count"),
                            })
                            if vres.get("response_status") == "SUCCESS" and isinstance(vres.get("parsed_result"), dict):
                                methods_used.add("Gemini_Vision")
                                pr = vres["parsed_result"]
                                if is_collapsed_matrix and crop_path.is_file():
                                    try:
                                        import matrix_geometry
                                        pr, _geom_meta = matrix_geometry.refine_matrix_reconstruction(
                                            crop_path, pr, pg
                                        )
                                    except Exception as geom_err:
                                        print(f"Matrix geometry refinement skipped on page {pg}: {geom_err}")
                                sid = f"m1_r{r_idx:02d}"
                                canon_page["gemini_reconstructions"].append({
                                    "sidecar_id": sid,
                                    "region_id": greg["region_id"],
                                    "expected_kind": greg.get("region_type") or "chart",
                                    "source_stage": "phase2_m1_runtime_vision",
                                    "sidecar_path": None,
                                    "crop_image_path": str(crop_path),
                                    "crop_sha256": vres.get("input_image_sha256"),
                                    "output_sha256": vres.get("output_sha256"),
                                    "crop_bbox_px": used_bbox,
                                    "page_coordinate_system": (canon_page.get("source_selection") or {}).get("coordinate_system"),
                                    "model_name": vres.get("model_name"),
                                    "prompt_version": vres.get("prompt_version"),
                                    "processing_time_seconds": vres.get("processing_time_seconds"),
                                    "prompt_token_count": vres.get("prompt_token_count"),
                                    "candidates_token_count": vres.get("candidates_token_count"),
                                    "total_token_count": vres.get("total_token_count"),
                                    "attempts_made": vres.get("attempts_made"),
                                    "retry_count": vres.get("retry_count"),
                                    "visual_elements": pr.get("visual_elements") or [],
                                    "tables": pr.get("tables") or [],
                                    "relationships": pr.get("relationships") or [],
                                    "uncertain_items": pr.get("uncertain_items") or [],
                                })
                                canon_page["quality_and_uncertainty"]["visual_reconstruction_status"] = "RUNTIME_VISION_PARTIAL" if skipped_vision_reasons else "RUNTIME_VISION_COMPLETE"
                            else:
                                if vres.get("error_category") == "QUOTA_EXHAUSTED":
                                    vision_quota_exhausted = True
                                skipped_vision_reasons.append(
                                    vres.get("error_message") or vres.get("error_category") or "Vision extraction failed"
                                )

                        if skipped_vision_reasons:
                            qu = canon_page["quality_and_uncertainty"]
                            if qu.get("extraction_status") == "COMPLETE":
                                qu["extraction_status"] = "PARTIAL"
                            qu["has_unresolved_uncertainty"] = True
                            vdm = dict(qu.get("visual_diagram_metadata") or {})
                            flags = list(vdm.get("uncertain_visual_flags") or [])
                            flags.append(
                                f"Page {pg} has {len(gemini_regions)} GEMINI_REQUIRED region(s) not fully reconstructed: {'; '.join(dict.fromkeys(skipped_vision_reasons))}"
                            )
                            vdm["uncertain_visual_flags"] = flags
                            qu["visual_diagram_metadata"] = vdm

                # Stage 3b: Evidence-based structural completeness check (prevents false COMPLETE on collapsed matrices/missing visuals)
                qu_cur = canon_page["quality_and_uncertainty"]
                comp_struct = document_processor.assess_structural_completeness(
                    md_cur,
                    tables_data=(canon_page.get("content") or {}).get("local_tables") or [],
                    visual_diagram_metadata=qu_cur.get("visual_diagram_metadata") or {},
                    drawing_count=int(pprof.get("drawing_count") or 0),
                    visual_reconstructions=canon_page.get("gemini_reconstructions") or [],
                    questionable_cells=qu_cur.get("questionable_ocr_cells") or [],
                    flagged_values=qu_cur.get("flagged_financial_values") or [],
                    not_verifiable=qu_cur.get("not_verifiable_rows") or [],
                )
                if comp_struct["structural_warnings"]:
                    notes_cur = list(qu_cur.get("uncertain_notes") or [])
                    for sw in comp_struct["structural_warnings"]:
                        if sw not in notes_cur:
                            notes_cur.append(sw)
                    qu_cur["uncertain_notes"] = notes_cur
                    qu_cur["has_unresolved_uncertainty"] = True
                if comp_struct["status"] == "NEEDS_REVIEW":
                    qu_cur["extraction_status"] = "NEEDS_REVIEW"
                elif comp_struct["status"] == "PARTIAL" and qu_cur.get("extraction_status") == "COMPLETE":
                    qu_cur["extraction_status"] = "PARTIAL"

                canon_pages.append(canon_page)
            except Exception as pg_exc:
                failed_pg_nums.add(pg)
                failed_pages.append({"page_number": pg, "error": f"{type(pg_exc).__name__}: {pg_exc}"})
    finally:
        pdf_doc.close()

    # Stage 4: Cross-page table continuity tagging across consecutive pages
    page_sigs_for_links = []
    tbl_lookup = {}
    for cp in canon_pages:
        pg_num = int(cp.get("physical_page_number") or 0)
        ltbls = (cp.get("content") or {}).get("local_tables") or []
        sigs = []
        for t_pos, tbl in enumerate(ltbls):
            t_idx = tbl.get("table_index", t_pos)
            tbl_lookup[(pg_num, t_idx)] = tbl
            sigs.append({
                "table_index": t_idx,
                "columns": tbl.get("headers") or [],
                "row_count": len(tbl.get("rows") or []),
                "table_title": tbl.get("table_title") or "",
            })
        page_sigs_for_links.append({"page_number": pg_num, "table_signatures": sigs})

    cross_page_links = document_processor.reconstruct_cross_page_tables(page_sigs_for_links)
    if cross_page_links:
        group_map = {}
        for lnk in cross_page_links:
            k_from = (int(lnk["from_page"]), lnk["from_table_index"])
            k_to = (int(lnk["to_page"]), lnk["to_table_index"])
            gid = group_map.get(k_from) or f"{doc_id}_ctbl_{k_from[0]:03d}_{int(k_from[1]):03d}"
            group_map[k_from] = gid
            group_map[k_to] = gid
            if k_from in tbl_lookup:
                tbl_lookup[k_from]["continued_table_group_id"] = gid
                tbl_lookup[k_from]["continued_table_to_page"] = int(lnk["to_page"])
            if k_to in tbl_lookup:
                tbl_lookup[k_to]["continued_table_group_id"] = gid
                tbl_lookup[k_to]["continued_table_from_page"] = int(lnk["from_page"])

    all_chunks = []
    extraction_statuses = []
    for canon_page in canon_pages:
        pg_num = int(canon_page.get("physical_page_number") or 0)
        try:
            pg_chunks, _ex, _exc = chunker.chunk_single_page(canon_page)
            if not pg_chunks:
                failed_pg_nums.add(pg_num)
                failed_pages.append({"page_number": pg_num, "error": "Chunker produced 0 chunks for page."})
                continue
            extraction_statuses.append(canon_page["quality_and_uncertainty"]["extraction_status"])
            for ch in pg_chunks:
                srefs = dict(ch.get("source_references") or {})
                srefs["parent_email"] = dict(email_link_meta)
                ch["source_references"] = srefs
            all_chunks.extend(pg_chunks)
        except Exception as chk_exc:
            failed_pg_nums.add(pg_num)
            failed_pages.append({"page_number": pg_num, "error": f"Chunking error ({type(chk_exc).__name__}: {chk_exc})"})

    shared_ocr = None
    gc.collect()

    pages_complete = sum(1 for st in extraction_statuses if st == "COMPLETE")
    pages_partial = sum(1 for st in extraction_statuses if st == "PARTIAL")
    pages_needs_review = sum(1 for st in extraction_statuses if st == "NEEDS_REVIEW")
    pages_failed = len(failed_pg_nums)
    pages_processed_ok = pages_complete + pages_partial + pages_needs_review
    native_pages_attempted = max(0, total_pages - len(docling_pages))
    pages_returned_by_extractor = docling_pages_returned + sum(
        1 for pg in range(1, total_pages + 1) if pg not in docling_pages and pg not in failed_pg_nums
    )
    page_coverage_preserved = bool(all_chunks) and (pages_processed_ok + pages_failed == total_pages) and (pages_failed == 0)
    if not all_chunks or pages_failed >= total_pages:
        final_quality_status = "FAILED"
    elif pages_failed > 0 or pages_partial > 0:
        final_quality_status = "PARTIAL"
    elif pages_needs_review > 0:
        final_quality_status = "NEEDS_REVIEW"
    else:
        final_quality_status = "COMPLETE"

    conservation_result = _run_pdf_conservation_check(pdf_path, canon_pages)

    doc_row = {
        "document_id": doc_id,
        "original_filename": original_filename,
        "document_type": "pdf",
        "source_hash": pdf_sha256,
        "source_file_reference": str(Path(pdf_path).resolve()),
        "total_pages": total_pages,
        "metadata": {
            "schema_version": "stage16_pdf_attachment_v1",
            "file_format": "pdf",
            "extraction_method": ", ".join(sorted(methods_used)) or "PyMuPDF_native",
            "parent_email": dict(email_link_meta),
            "extraction_statuses": extraction_statuses,
            "final_quality_status": final_quality_status,
            "conservation_check": conservation_result,
            "pages_attempted": total_pages,
            "pages_returned_by_extractor": pages_returned_by_extractor,
            "docling_pages_requested": len(docling_pages),
            "docling_pages_returned": docling_pages_returned,
            "native_pages_attempted": native_pages_attempted,
            "pages_succeeded": pages_complete,
            "pages_partial": pages_partial + pages_needs_review,
            "pages_failed": pages_failed,
            "failed_pages": failed_pages,
            "chunks_generated": len(all_chunks),
            "page_coverage_preserved": page_coverage_preserved,
            "vision_calls_used": vision_calls_used,
            "vision_telemetry": vision_telemetry,
            "incomplete_ingestion": bool(pages_failed > 0 or not all_chunks or not page_coverage_preserved),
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

    units_complete = sum(1 for st in extraction_statuses if st == "COMPLETE")
    units_partial = sum(1 for st in extraction_statuses if st in ("PARTIAL", "NEEDS_REVIEW"))
    units_failed = 0 if all_chunks else total_units
    if not all_chunks:
        final_quality_status = "FAILED"
    elif any(st == "PARTIAL" for st in extraction_statuses):
        final_quality_status = "PARTIAL"
    elif any(st == "NEEDS_REVIEW" for st in extraction_statuses):
        final_quality_status = "NEEDS_REVIEW"
    else:
        final_quality_status = "COMPLETE"

    conservation_result = _run_document_conservation_check(file_path, file_format, unit_records)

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
            "extraction_method": f"multiformat_{file_format}_extractor",
            "mime_type": ext_res.get("mime_type") or mime_type,
            "parent_email": dict(email_link_meta),
            "extraction_statuses": extraction_statuses,
            "final_quality_status": final_quality_status,
            "conservation_check": conservation_result,
            "pages_attempted": total_units,
            "pages_succeeded": units_complete,
            "pages_partial": units_partial,
            "pages_failed": units_failed,
            "failed_pages": [],
            "chunks_generated": len(all_chunks),
            "incomplete_ingestion": not bool(all_chunks),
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
    enable_runtime_vision=None,
    max_vision_calls=None,
    vision_generate_fn=None,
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

    # 2. Check duplicate email by exact SHA-256 (allowing safe recovery if email or linked attachments failed/incomplete)
    existing_email = database.find_document_by_source_hash(eml_sha256, env_path=env_path)
    is_recovery_run = False
    if existing_email:
        eml_meta_db = existing_email.get("metadata") or {}
        eml_incomplete = (
            int(existing_email.get("chunk_count") or 0) == 0
            or bool(eml_meta_db.get("incomplete_ingestion"))
            or int(eml_meta_db.get("attachment_failures") or 0) > 0
        )
        linked_att_ids = list(eml_meta_db.get("attachment_document_ids") or [])
        expected_att_count = len(eml_out.get("attachments") or [])
        if expected_att_count > len(linked_att_ids):
            eml_incomplete = True
        if not eml_incomplete:
            for aid in linked_att_ids:
                asum = database.get_document_status_summary(aid, env_path=env_path)
                if not asum or int(asum.get("chunk_count") or 0) == 0:
                    eml_incomplete = True
                    break
                ameta = asum.get("metadata") or {}
                if ameta.get("final_quality_status") == "FAILED" or int(ameta.get("pages_failed") or 0) > 0 or bool(ameta.get("incomplete_ingestion")):
                    eml_incomplete = True
                    break

        if not eml_incomplete:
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

        is_recovery_run = True
        warnings.append(
            f"Recovering previously failed/incomplete email ingestion (document_id={existing_email['document_id']}, sha256={eml_sha256[:12]}...)."
        )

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
            ex_meta = existing_att.get("metadata") or {}
            att_needs_recovery = (
                int(existing_att.get("chunk_count") or 0) == 0
                or ex_meta.get("final_quality_status") == "FAILED"
                or int(ex_meta.get("pages_failed") or 0) > 0
                or bool(ex_meta.get("incomplete_ingestion"))
            )
            if not att_needs_recovery:
                att_rec["duplicate"] = True
                att_rec["document_id"] = existing_att["document_id"]
                att_rec["extraction_status"] = "DUPLICATE_LINKED"
                att_rec["chunks_stored"] = int(existing_att.get("chunk_count") or 0)
                warnings.append(
                    f"Attachment '{att_rec['original_filename']}' matches existing document_id={existing_att['document_id']}; reused without duplicate chunks."
                )
                continue
            warnings.append(
                f"Reprocessing previously failed/incomplete attachment '{att_rec['original_filename']}' (document_id={existing_att['document_id']})."
            )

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
                    env_path=env_path,
                    enable_runtime_vision=enable_runtime_vision,
                    max_vision_calls=max_vision_calls,
                    vision_generate_fn=vision_generate_fn,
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

            ameta = att_doc_row.get("metadata") or {}
            fq_status = ameta.get("final_quality_status") or ("COMPLETE" if att_chunks else "FAILED")
            att_failed_pages = ameta.get("failed_pages") or []
            diag = {
                "filename": att_rec["original_filename"],
                "file_type": fmt,
                "extraction_method": ameta.get("extraction_method") or fmt,
                "units_attempted": int(ameta.get("pages_attempted") or att_doc_row.get("total_pages") or 0),
                "pages_returned_by_extractor": int(
                    ameta.get("pages_returned_by_extractor")
                    if ameta.get("pages_returned_by_extractor") is not None
                    else (ameta.get("pages_attempted") or att_doc_row.get("total_pages") or 0)
                ),
                "units_succeeded": int(ameta.get("pages_succeeded") or 0),
                "units_partial": int(ameta.get("pages_partial") or 0),
                "units_failed": int(ameta.get("pages_failed") or 0),
                "failed_pages": att_failed_pages,
                "chunks_generated": len(att_chunks),
                "chunks_stored": 0,
                "page_coverage_preserved": bool(ameta.get("page_coverage_preserved", bool(att_chunks))),
                "final_quality_status": fq_status,
                "conservation_check": ameta.get("conservation_check"),
                "error": None,
            }
            att_rec["document_id"] = att_doc_row["document_id"]
            att_rec["chunks_created"] = len(att_chunks)
            att_rec["chunks_stored"] = 0
            att_rec["conservation_check"] = ameta.get("conservation_check")
            att_rec["diagnostics"] = diag

            if not att_chunks:
                att_extract_failures += 1
                err_msg = f"Attachment '{att_rec['original_filename']}' ({fmt}) produced 0 valid chunks (status=FAILED)."
                if att_failed_pages:
                    err_msg += f" Failed pages: {[fp.get('page_number') for fp in att_failed_pages]}."
                att_rec["extraction_status"] = "FAILED"
                att_rec["error"] = err_msg
                diag["error"] = err_msg
                errors.append(err_msg)
                continue

            att_rec["quality_status"] = fq_status
            att_rec["extraction_status"] = "EXTRACTED"
            if fq_status == "PARTIAL" and att_failed_pages:
                warnings.append(
                    f"Attachment '{att_rec['original_filename']}' extracted partially: {len(att_failed_pages)} page(s) failed ({[fp.get('page_number') for fp in att_failed_pages]})."
                )

            total_att_chunks += len(att_chunks)
            docs_and_chunks_to_store.append((att_doc_row, att_chunks, att_rec))
        except Exception as exc:
            att_extract_failures += 1
            att_rec["extraction_status"] = "FAILED"
            att_rec["chunks_created"] = 0
            att_rec["chunks_stored"] = 0
            att_rec["error"] = f"{type(exc).__name__}: {exc}"
            att_rec["diagnostics"] = {
                "filename": att_rec["original_filename"],
                "file_type": fmt,
                "extraction_method": fmt,
                "units_attempted": 0,
                "units_succeeded": 0,
                "units_partial": 0,
                "units_failed": 1,
                "failed_pages": [],
                "chunks_generated": 0,
                "chunks_stored": 0,
                "final_quality_status": "FAILED",
                "error": att_rec["error"],
            }
            errors.append(f"Failed processing attachment '{att_rec['original_filename']}': {att_rec['error']}")

    has_partial_att = any(r.get("quality_status") in ("PARTIAL", "NEEDS_REVIEW") for r in scanned_attachments)
    all_safe_failed = bool(safe_to_extract) and (len(docs_and_chunks_to_store) == 0) and (att_extract_failures > 0)
    ext_step_status = "FAILED" if all_safe_failed else ("WARN" if (att_extract_failures or errors or unsupported_list or has_partial_att) else "PASS")
    _emit(
        "Document extraction completed",
        ext_step_status,
        f"Extracted {len(docs_and_chunks_to_store)} attachment(s), {total_att_chunks} chunk(s) ({att_extract_failures} failed).",
    )

    # Build email chunks and include linked attachment document IDs cleanly
    eml_doc_row, eml_chunks = _build_email_doc_and_chunks(eml_out)
    eml_doc_row["metadata"]["attachment_document_ids"] = [r["document_id"] for r in scanned_attachments if r.get("document_id")]
    eml_doc_row["metadata"]["attachment_failures"] = att_extract_failures
    any_unit_failed = any(int((r.get("diagnostics") or {}).get("units_failed") or 0) > 0 for r in scanned_attachments)
    eml_doc_row["metadata"]["incomplete_ingestion"] = bool(att_extract_failures > 0 or any_unit_failed)
    if unsupported_list:
        eml_doc_row["metadata"]["unsupported_attachments"] = unsupported_list
    total_chunks_built = len(eml_chunks) + total_att_chunks
    chk_step_status = "FAILED" if total_chunks_built == 0 else ("WARN" if (safe_to_extract and total_att_chunks == 0) else "PASS")
    _emit(
        "Chunking completed",
        chk_step_status,
        f"Created {len(eml_chunks)} email chunk(s) and {total_att_chunks} attachment chunk(s) via Stage 10 chunking.",
    )

    # 6. Store email + safe extracted attachments in PostgreSQL (never overwriting existing docs)
    total_chunks_stored = 0
    committed_doc_ids = []
    try:
        eml_ing = database.ingest_document_chunks(eml_doc_row, eml_chunks, env_path=env_path)
        total_chunks_stored += eml_ing["chunks_upserted"]
        committed_doc_ids.append(eml_doc_row["document_id"])
        for att_doc_row, att_chunks, att_rec in docs_and_chunks_to_store:
            att_ing = database.ingest_document_chunks(att_doc_row, att_chunks, env_path=env_path)
            upserted = int(att_ing["chunks_upserted"])
            total_chunks_stored += upserted
            committed_doc_ids.append(att_doc_row["document_id"])
            att_rec["chunks_stored"] = upserted
            if isinstance(att_rec.get("diagnostics"), dict):
                att_rec["diagnostics"]["chunks_stored"] = upserted
            if att_chunks and upserted <= 0:
                att_extract_failures += 1
                storage_err = f"Attachment '{att_rec['original_filename']}' generated {len(att_chunks)} chunk(s) but stored 0 in PostgreSQL."
                att_rec["extraction_status"] = "FAILED"
                att_rec["quality_status"] = "FAILED"
                att_rec["error"] = storage_err
                if isinstance(att_rec.get("diagnostics"), dict):
                    att_rec["diagnostics"]["final_quality_status"] = "FAILED"
                    att_rec["diagnostics"]["error"] = storage_err
                errors.append(storage_err)
        all_stored_zero = bool(docs_and_chunks_to_store) and all(int(r.get("chunks_stored") or 0) <= 0 for _, _, r in docs_and_chunks_to_store)
        if all_stored_zero:
            all_safe_failed = True
        pg_status = "FAILED" if all_stored_zero else ("WARN" if (safe_to_extract and (total_att_chunks == 0 or att_extract_failures > 0)) else "PASS")
        _emit(
            "PostgreSQL storage completed",
            pg_status,
            f"Stored {1 + len(docs_and_chunks_to_store)} document(s) and {total_chunks_stored} chunk(s) in PostgreSQL.",
        )
    except Exception as exc:
        err = f"PostgreSQL storage failed: {config.sanitize_connection_error(exc, settings.get('database_url', ''))}"
        errors.append(err)
        _emit("PostgreSQL storage completed", "FAILED", err)
        result["attachments"] = scanned_attachments
        result["status"] = "FAILED"
        return result

    # Record durable pending-sync marker BEFORE calling FAISS sync so interrupted runs are recoverable
    pending_payload = _record_faiss_sync_pending(target_vec_dir, committed_doc_ids)
    expected_gen = pending_payload["generation"]

    # 7. Synchronize FAISS incrementally without rebuilding/losing existing chunks
    try:
        with cross_process_file_lock(_faiss_index_lock_path(target_vec_dir)):
            sync_res = search.sync_faiss_index(env_path=env_path, vector_index_dir=target_vec_dir)
        cleared, _post = _clear_faiss_sync_pending(target_vec_dir, expected_generation=expected_gen)
        result["faiss_sync"] = sync_res
        result["faiss_sync_pending"] = not cleared
        _emit(
            "FAISS synchronization completed",
            "PASS" if cleared else "WARN",
            f"FAISS synced: +{sync_res.get('added_chunks', 0)} chunk(s), total_indexed_chunks={sync_res.get('total_indexed_chunks')}, total_indexed_vectors={sync_res.get('total_indexed_vectors')}"
            + ("" if cleared else " (newer pending commit preserved)."),
        )
    except Exception as exc:
        safe_sync_err = config.sanitize_connection_error(exc, settings.get("database_url", ""))
        _record_faiss_sync_pending(target_vec_dir, committed_doc_ids, error_message=safe_sync_err)
        err = f"FAISS synchronization failed (pending reconciliation recorded): {safe_sync_err}"
        errors.append(err)
        _emit("FAISS synchronization completed", "FAILED", err)
        result["attachments"] = scanned_attachments
        result["faiss_sync_pending"] = True
        result["status"] = "FAILED"
        return result

    if all_safe_failed:
        result["success"] = False
        result["status"] = "FAILED"
    else:
        result["success"] = True
        if errors or warnings or has_partial_att:
            result["status"] = "COMPLETED_WITH_WARNINGS"
        else:
            result["status"] = "COMPLETED"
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


FAISS_SYNC_PENDING_FILENAME = "faiss_sync_pending.json"
FAISS_MARKER_LOCK_FILENAME = ".faiss_sync_pending.lock"
FAISS_INDEX_LOCK_FILENAME = search.FAISS_INDEX_LOCK_FILENAME
cross_process_file_lock = search.cross_process_file_lock


def _faiss_sync_marker_path(vector_index_dir=None, env_path=None):
    if vector_index_dir:
        return Path(vector_index_dir) / FAISS_SYNC_PENDING_FILENAME
    settings = config.load_env_settings(env_path=env_path)
    return Path(settings["vector_index_dir"]) / FAISS_SYNC_PENDING_FILENAME


def _faiss_marker_lock_path(vector_index_dir):
    return Path(vector_index_dir) / FAISS_MARKER_LOCK_FILENAME


def _faiss_index_lock_path(vector_index_dir):
    return Path(vector_index_dir) / FAISS_INDEX_LOCK_FILENAME


def _atomic_write_marker(marker, payload):
    """Write marker using a PID+UUID unique temp file, flush, fsync, and atomic os.replace."""
    marker.parent.mkdir(parents=True, exist_ok=True)
    tmp = marker.parent / f".{marker.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=2))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, marker)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def _record_faiss_sync_pending(vector_index_dir, document_ids, error_message=None):
    """Atomically persist a durable pending-FAISS-sync marker with monotonic generation."""
    marker = _faiss_sync_marker_path(vector_index_dir=vector_index_dir)
    with cross_process_file_lock(_faiss_marker_lock_path(vector_index_dir)):
        existing = {}
        if marker.is_file():
            try:
                parsed = json.loads(marker.read_text(encoding="utf-8"))
                existing = parsed if isinstance(parsed, dict) else {}
            except (OSError, ValueError):
                existing = {}
        prev_gen = int(existing.get("generation") or 0)
        new_gen = prev_gen + 1
        merged_ids = sorted(
            {str(d) for d in (existing.get("document_ids") or []) if d}
            | {str(d) for d in (document_ids or []) if d}
        )
        attempts = int(existing.get("attempts") or 0) + (1 if error_message else 0)
        payload = {
            "pending": True,
            "generation": new_gen,
            "document_ids": merged_ids,
            "recorded_at": existing.get("recorded_at") or datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "attempts": attempts,
            "last_error": str(error_message) if error_message else existing.get("last_error"),
        }
        _atomic_write_marker(marker, payload)
        return payload


def _clear_faiss_sync_pending(vector_index_dir, expected_generation=None):
    """Conditionally remove the pending-FAISS-sync marker only if its generation matches.

    Returns (cleared: bool, current_health: dict).
    """
    marker = _faiss_sync_marker_path(vector_index_dir=vector_index_dir)
    with cross_process_file_lock(_faiss_marker_lock_path(vector_index_dir)):
        if not marker.exists():
            return True, {
                "sync_pending": False,
                "generation": 0,
                "document_ids": [],
                "attempts": 0,
                "last_error": None,
                "marker_path": str(marker),
            }
        if expected_generation is not None:
            try:
                cur = json.loads(marker.read_text(encoding="utf-8"))
                cur_gen = int(cur.get("generation") or 0) if isinstance(cur, dict) else -1
            except (OSError, ValueError):
                # Corrupt/unreadable marker must NOT be blindly deleted
                return False, {
                    "sync_pending": True,
                    "generation": -1,
                    "document_ids": [],
                    "attempts": 0,
                    "last_error": "Unreadable sync marker preserved during conditional clear.",
                    "marker_path": str(marker),
                }
            if cur_gen != int(expected_generation):
                return False, {
                    "sync_pending": bool(cur.get("pending", True)),
                    "generation": cur_gen,
                    "document_ids": list(cur.get("document_ids") or []),
                    "attempts": int(cur.get("attempts") or 0),
                    "last_error": cur.get("last_error"),
                    "recorded_at": cur.get("recorded_at"),
                    "updated_at": cur.get("updated_at"),
                    "marker_path": str(marker),
                }
        marker.unlink()
        return True, {
            "sync_pending": False,
            "generation": 0,
            "document_ids": [],
            "attempts": 0,
            "last_error": None,
            "marker_path": str(marker),
        }


def get_faiss_sync_health(vector_index_dir=None, env_path=None):
    """Report durable PostgreSQL-to-FAISS reconciliation status without mutating stores."""
    marker = _faiss_sync_marker_path(vector_index_dir=vector_index_dir, env_path=env_path)
    if not marker.is_file():
        return {
            "sync_pending": False,
            "generation": 0,
            "document_ids": [],
            "attempts": 0,
            "last_error": None,
            "marker_path": str(marker),
        }
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Marker root is not a JSON object.")
    except (OSError, ValueError) as exc:
        return {
            "sync_pending": True,
            "generation": -1,
            "document_ids": [],
            "attempts": 0,
            "last_error": f"Unreadable sync marker: {exc}",
            "marker_path": str(marker),
        }
    return {
        "sync_pending": bool(data.get("pending", True)),
        "generation": int(data.get("generation") or 0),
        "document_ids": list(data.get("document_ids") or []),
        "attempts": int(data.get("attempts") or 0),
        "last_error": data.get("last_error"),
        "recorded_at": data.get("recorded_at"),
        "updated_at": data.get("updated_at"),
        "marker_path": str(marker),
    }


def reconcile_pending_faiss_sync(env_path=None, vector_index_dir=None, lock_timeout_seconds=30.0):
    """Idempotently retry FAISS synchronization with generation check & cross-process lock.

    Never clears newer pending work committed while synchronization was running (fixes P3-01).
    Uses separate leaf marker lock and index write lock to prevent deadlocks (fixes P3-02).
    """
    target_vec_dir = (
        Path(vector_index_dir)
        if vector_index_dir
        else Path(config.load_env_settings(env_path=env_path)["vector_index_dir"])
    )
    marker = _faiss_sync_marker_path(vector_index_dir=target_vec_dir)

    # Snapshot current marker generation under brief leaf lock
    with cross_process_file_lock(_faiss_marker_lock_path(target_vec_dir), timeout_seconds=lock_timeout_seconds):
        if not marker.is_file():
            return {
                "reconciled": False,
                "status": "UP_TO_DATE",
                "health": get_faiss_sync_health(vector_index_dir=target_vec_dir),
            }
        try:
            cur = json.loads(marker.read_text(encoding="utf-8"))
            if not isinstance(cur, dict):
                raise ValueError("Marker root is not a JSON object.")
            expected_gen = int(cur.get("generation") or 0)
            pending_ids = list(cur.get("document_ids") or [])
        except (OSError, ValueError):
            # Normalize corrupt marker to a fresh generation so it can be cleared safely only if unchanged
            norm = _atomic_write_marker(
                marker,
                {
                    "pending": True,
                    "generation": 1,
                    "document_ids": [],
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                    "attempts": 0,
                    "last_error": "Normalized corrupt sync marker prior to reconciliation.",
                },
            )
            del norm
            expected_gen = 1
            pending_ids = []

    # Run FAISS index sync under index write lock (marker lock NOT held so concurrent commits succeed)
    try:
        with cross_process_file_lock(_faiss_index_lock_path(target_vec_dir), timeout_seconds=lock_timeout_seconds):
            sync_res = search.sync_faiss_index(env_path=env_path, vector_index_dir=target_vec_dir)
    except Exception as exc:
        db_url = config.load_env_settings(env_path=env_path).get("database_url", "")
        safe_err = config.sanitize_connection_error(exc, db_url)
        _record_faiss_sync_pending(target_vec_dir, pending_ids, error_message=safe_err)
        return {
            "reconciled": False,
            "status": "FAILED",
            "error": safe_err,
            "health": get_faiss_sync_health(vector_index_dir=target_vec_dir),
        }

    # Conditionally clear ONLY if generation has not advanced during sync
    cleared, post_health = _clear_faiss_sync_pending(target_vec_dir, expected_generation=expected_gen)
    return {
        "reconciled": True,
        "status": "SYNCED" if cleared else "PARTIAL_NEWER_PENDING",
        "marker_cleared": cleared,
        "expected_generation": expected_gen,
        "faiss_sync": sync_res,
        "health": post_health,
    }


DEFAULT_MAX_EML_BYTES = 100 * 1024 * 1024  # 100 MB max uploaded .eml payload


def process_uploaded_email_bytes(
    filename,
    raw_bytes,
    env_path=None,
    vector_index_dir=None,
    uploads_root=None,
    scan_fn=None,
    status_callback=None,
    use_docling_for_scanned=True,
    max_eml_bytes=DEFAULT_MAX_EML_BYTES,
):
    """Save uploaded .eml bytes safely into an isolated workspace and run process_email_file()."""
    if max_eml_bytes and len(raw_bytes) > int(max_eml_bytes):
        err = (
            f"Uploaded email '{filename}' exceeds size limit "
            f"({len(raw_bytes)} bytes > {int(max_eml_bytes)} bytes)."
        )
        return {
            "success": False,
            "status": "FAILED",
            "stages": [{"step": "Email received", "status": "FAILED", "message": err}],
            "email": None,
            "attachments": [],
            "unsupported_attachments": [],
            "faiss_sync": None,
            "warnings": [],
            "errors": [err],
        }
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
            "faiss_sync_health": get_faiss_sync_health(),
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
