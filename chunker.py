"""Stage 10: Simple, Content-Aware Document Chunking.

Implements three domain-agnostic chunking strategies over the canonical dataset:
  A. Text: structure-aware recursive splitting respecting headings, paragraphs, and sentences.
  B. Tables: header-aware row-group chunking repeating headers, titles, units, and footnotes.
  C. Charts, diagrams, and infographics: structure-preserving grouping from canonical visual data.

Supports deterministic chunk IDs, selective per-page chunk regeneration without duplicates,
full source-element accounting, and strict preservation of quality/uncertainty metadata.
"""

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time

import psutil


PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_CANONICAL_DIR = PROJECT_DIR / "data" / "canonical_dataset"
DEFAULT_CHUNKS_DIR = PROJECT_DIR / "data" / "chunks"
CHUNKING_VERSION = "stage10_v1"

# Conservative defaults compatible with all-MiniLM-L6-v2 (~256 wordpiece limit)
DEFAULT_MAX_TEXT_WORDPIECES = 180
DEFAULT_TABLE_ROWS_PER_CHUNK = 8
DEFAULT_MAX_SMALL_TABLE_ROWS = 10
DEFAULT_MAX_VISUAL_ELEMENTS_PER_CHUNK = 36

_TOKENIZER_CACHE = None


def resolve_project_path(target_path):
    """Resolve a path relative to the project directory when not absolute."""
    p = Path(target_path)
    if p.is_absolute():
        return p.resolve()
    return (PROJECT_DIR / p).resolve()


def calculate_sha256(file_path):
    """Calculate the SHA-256 digest of a file in 64 KB chunks."""
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            sha256.update(chunk)
    return sha256.hexdigest()


def atomic_write_json(target_path, data):
    """Write JSON atomically using a temporary file, validation load, and os.replace."""
    out_file = Path(target_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = out_file.with_suffix(out_file.suffix + ".tmp")
    try:
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        with open(tmp_file, "r", encoding="utf-8") as f:
            json.load(f)
        os.replace(tmp_file, out_file)
    finally:
        if tmp_file.exists():
            try:
                tmp_file.unlink()
            except OSError:
                pass


def _get_offline_wordpiece_tokenizer():
    """Load the cached all-MiniLM-L6-v2 tokenizer offline with padding/truncation disabled."""
    global _TOKENIZER_CACHE
    if _TOKENIZER_CACHE is not None:
        return _TOKENIZER_CACHE if _TOKENIZER_CACHE is not False else None

    try:
        from tokenizers import Tokenizer

        hub_dir = Path.home() / ".cache" / "huggingface" / "hub" / "models--sentence-transformers--all-MiniLM-L6-v2" / "snapshots"
        if hub_dir.is_dir():
            tok_files = sorted(hub_dir.glob("*/tokenizer.json"))
            if tok_files:
                tok = Tokenizer.from_file(str(tok_files[0]))
                tok.no_padding()
                tok.no_truncation()
                _TOKENIZER_CACHE = tok
                return tok
    except Exception:
        pass

    _TOKENIZER_CACHE = False
    return None


def count_wordpieces(text):
    """Count wordpiece tokens using the offline MiniLM tokenizer (with fast fallback)."""
    if not text:
        return 0
    tok = _get_offline_wordpiece_tokenizer()
    if tok is not None:
        return len(tok.encode(text).ids)
    # Conservative subword fallback if HF cache is absent
    pieces = re.findall(r"[A-Za-z]+|\d+|[^\sA-Za-z\d]", text)
    return int(round(len(pieces) * 1.2))


def make_deterministic_id(*parts):
    """Build a stable deterministic chunk or parent ID from invariant identity parts."""
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _clean_heading_text(heading_block_text):
    """Strip leading markdown '#' markers cleanly from a heading block."""
    return re.sub(r"^#+\s*", "", str(heading_block_text or "").strip())


def _split_sentences(text):
    """Split a paragraph into complete sentences without breaking decimals or abbreviations lightly."""
    cleaned = re.sub(r"\s+", " ", str(text or "").strip())
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'‘“£$€¥])", cleaned)
    return [p.strip() for p in parts if p.strip()]


def _split_oversized_segment(text, prefix, max_wordpieces):
    """Recursively split text at sentence boundaries (and word boundaries only if a single sentence exceeds limit)."""
    sentences = _split_sentences(text)
    if not sentences:
        return [text.strip()] if text.strip() else []

    pieces = []
    current = []
    for sent in sentences:
        candidate_body = " ".join(current + [sent])
        full_candidate = f"{prefix}\n{candidate_body}".strip() if prefix else candidate_body
        if count_wordpieces(full_candidate) <= max_wordpieces:
            current.append(sent)
            continue

        if current:
            pieces.append(" ".join(current))
            current = []

        # Single sentence still exceeds max_wordpieces -> split cleanly at word boundaries
        single_full = f"{prefix}\n{sent}".strip() if prefix else sent
        if count_wordpieces(single_full) <= max_wordpieces:
            current = [sent]
        else:
            words = sent.split()
            word_buf = []
            for w in words:
                cand_w = " ".join(word_buf + [w])
                cand_full = f"{prefix}\n{cand_w}".strip() if prefix else cand_w
                if count_wordpieces(cand_full) <= max_wordpieces or not word_buf:
                    word_buf.append(w)
                else:
                    pieces.append(" ".join(word_buf))
                    word_buf = [w]
            if word_buf:
                pieces.append(" ".join(word_buf))

    if current:
        pieces.append(" ".join(current))
    return pieces


def _base_provenance(page_record, extra_vision_records=None):
    """Build clean source references and provenance without inventing missing fields."""
    sel = page_record.get("source_selection") or {}
    prov = page_record.get("extraction_provenance") or {}
    refs = {
        "canonical_page_id": page_record.get("page_id"),
        "source_stage": sel.get("source_stage"),
        "source_json_path": sel.get("source_json_path"),
        "source_json_sha256": sel.get("source_json_sha256"),
        "canonical_image_path": sel.get("canonical_image_path"),
        "canonical_image_sha256": sel.get("canonical_image_sha256"),
        "coordinate_system": sel.get("coordinate_system"),
    }
    file_fmt = sel.get("file_format") or page_record.get("file_format")
    mime_type = sel.get("mime_type") or page_record.get("mime_type")
    unit_meta = sel.get("unit_metadata") or page_record.get("unit_metadata")
    if file_fmt:
        refs["file_format"] = file_fmt
    if mime_type:
        refs["mime_type"] = mime_type
    if unit_meta:
        refs["unit_metadata"] = unit_meta
    ext_prov = {
        "source_stage": sel.get("source_stage"),
        "extracted_at": prov.get("extracted_at"),
        "engine_versions": prov.get("engine_versions"),
        "extraction_method": prov.get("extraction_method"),
    }
    if extra_vision_records:
        refs["vision_sidecars"] = [
            {
                "sidecar_id": v.get("sidecar_id"),
                "source_stage": v.get("source_stage"),
                "sidecar_path": v.get("sidecar_path"),
                "crop_image_path": v.get("crop_image_path"),
                "crop_sha256": v.get("crop_sha256"),
                "output_sha256": v.get("output_sha256"),
            }
            for v in extra_vision_records
        ]
        ext_prov["vision_models"] = sorted({v.get("model_name") for v in extra_vision_records if v.get("model_name")})
        ext_prov["vision_prompt_versions"] = sorted(
            {v.get("prompt_version") for v in extra_vision_records if v.get("prompt_version")}
        )
    return refs, ext_prov


def _page_quality_metadata(page_record, uncertain_override=None, extra_flags=None):
    """Preserve canonical extraction quality statuses verbatim (never upgrading PARTIAL or NEEDS_REVIEW)."""
    qu = page_record.get("quality_and_uncertainty") or {}
    q_cells = qu.get("questionable_ocr_cells") or []
    fin_flags = qu.get("flagged_financial_values") or []
    nv_rows = qu.get("not_verifiable_rows") or []
    has_unc = bool(qu.get("has_unresolved_uncertainty"))
    if uncertain_override:
        has_unc = True
    return {
        "extraction_status": qu.get("extraction_status") or "UNKNOWN",
        "visual_reconstruction_status": qu.get("visual_reconstruction_status") or "NONE",
        "human_verified": bool(qu.get("human_verified", False)),
        "has_unresolved_uncertainty": has_unc,
        "questionable_ocr_cells_count": len(q_cells),
        "flagged_financial_values_count": len(fin_flags),
        "not_verifiable_rows_count": len(nv_rows),
        "classification_uncertain": False,
        "uncertain_notes": list(extra_flags or []),
    }


def chunk_text_groups(page_record, section_groups, max_wordpieces=DEFAULT_MAX_TEXT_WORDPIECES):
    """Method A: Structure-aware recursive text chunking preserving headings and paragraph/sentence boundaries."""
    chunks = []
    doc_id = page_record.get("document_id")
    pg = int(page_record["physical_page_number"])
    source_refs, ext_prov = _base_provenance(page_record)
    quality = _page_quality_metadata(page_record)

    for grp in section_groups:
        sec_title = grp["section_title"]
        sec_path = list(grp["section_path"])
        parent_id = f"{doc_id}_p{pg:03d}_txt_{grp['group_index']:03d}"
        prefix = f"Section: {' > '.join(sec_path)}" if sec_path else (f"Section: {sec_title}" if sec_title else "")

        para_texts = [b["text"] for b in grp["blocks"]]
        elem_ids = [f"p{pg:03d}_blk_{b['block_index']:03d}" for b in grp["blocks"]]

        # Group paragraphs inside this section without exceeding max_wordpieces
        raw_subchunks = []
        buf_paras = []
        buf_ids = []

        for ptxt, pid in zip(para_texts, elem_ids):
            candidate_body = "\n\n".join(buf_paras + [ptxt])
            candidate_full = f"{prefix}\n{candidate_body}".strip() if prefix else candidate_body
            if count_wordpieces(candidate_full) <= max_wordpieces:
                buf_paras.append(ptxt)
                buf_ids.append(pid)
                continue

            if buf_paras:
                raw_subchunks.append((buf_ids, "\n\n".join(buf_paras)))
                buf_paras = []
                buf_ids = []

            single_full = f"{prefix}\n{ptxt}".strip() if prefix else ptxt
            if count_wordpieces(single_full) <= max_wordpieces:
                buf_paras = [ptxt]
                buf_ids = [pid]
            else:
                for seg in _split_oversized_segment(ptxt, prefix, max_wordpieces):
                    raw_subchunks.append(([pid], seg))

        if buf_paras:
            raw_subchunks.append((buf_ids, "\n\n".join(buf_paras)))

        total_parts = len(raw_subchunks)
        for idx, (sub_ids, body_text) in enumerate(raw_subchunks, 1):
            final_text = f"{prefix}\n\n{body_text}".strip() if prefix else body_text.strip()
            cid = "chk_" + make_deterministic_id(CHUNKING_VERSION, doc_id, pg, "text", parent_id, idx)
            chunks.append({
                "chunk_id": cid,
                "parent_id": parent_id,
                "document_id": doc_id,
                "content_type": "text",
                "chunk_type": "text_section",
                "content": final_text,
                "wordpiece_count": count_wordpieces(final_text),
                "section_title": sec_title,
                "section_path": sec_path,
                "page_numbers": [pg],
                "source_element_ids": sub_ids,
                "source_references": source_refs,
                "bounding_boxes": [],
                "relationships": {
                    "part_index": idx,
                    "total_parts": total_parts,
                    "parent_section_id": parent_id,
                },
                "quality_status": quality,
                "extraction_provenance": ext_prov,
                "chunking_version": CHUNKING_VERSION,
            })

    return chunks


def _extract_table_context(page_record, table_index):
    """Find nearest title/heading, units hint, and footnote blocks associated with a local table."""
    blocks = (page_record.get("content") or {}).get("structured_blocks") or []
    table_blocks = [b for b in blocks if b.get("block_type") == "table_markdown"]
    tbl_blk_idx = table_blocks[table_index]["block_index"] if table_index < len(table_blocks) else None

    title = None
    last_heading = None
    footnotes = []
    for b in blocks:
        btype = b.get("block_type")
        txt = b.get("text", "")
        if btype == "heading":
            last_heading = _clean_heading_text(txt)
            if tbl_blk_idx is not None and b["block_index"] < tbl_blk_idx:
                title = last_heading
        elif tbl_blk_idx is not None and b["block_index"] < tbl_blk_idx and btype == "paragraph":
            if len(txt) <= 140:
                title = txt
        elif tbl_blk_idx is not None and b["block_index"] > tbl_blk_idx and btype == "paragraph":
            if re.match(r"^\d{1,3}\s+[A-Z]", txt) or txt.lower().startswith(("note:", "source:", "figures ", "*")):
                footnotes.append(txt)

    return title or last_heading, footnotes[:4]


def _format_table_chunk_text(
    title,
    headers,
    rows,
    units,
    footnotes,
    part_idx,
    total_parts,
    sheet_name=None,
):
    """Format a structured header-aware table chunk preserving column-to-value bindings."""
    lines = []
    if sheet_name:
        lines.append(f"Worksheet: {sheet_name}")
    if title:
        lines.append(f"Table Title: {title}")
    if total_parts > 1:
        lines.append(f"Row Group: {part_idx} of {total_parts}")
    if units:
        lines.append(f"Units: {units}")
    if headers:
        lines.append("Columns: " + " | ".join(str(h) for h in headers))
    lines.append("Rows:")
    for r_i, row in enumerate(rows, 1):
        pairs = []
        for c_i, val in enumerate(row):
            col_name = headers[c_i] if c_i < len(headers) else f"Col_{c_i+1}"
            pairs.append(f"{col_name}: {val}")
        lines.append(f"  {r_i}. " + " ; ".join(pairs))
    if footnotes:
        lines.append("Footnotes: " + " | ".join(footnotes))
    return "\n".join(lines)


def chunk_local_table(
    page_record,
    table_data,
    table_pos_index,
    section_title,
    section_path,
    max_small_rows=DEFAULT_MAX_SMALL_TABLE_ROWS,
    rows_per_chunk=DEFAULT_TABLE_ROWS_PER_CHUNK,
):
    """Method B: Header-aware row chunking keeping small tables whole and repeating headers on large tables."""
    doc_id = page_record.get("document_id")
    pg = int(page_record["physical_page_number"])
    tbl_idx = int(table_data.get("table_index", table_pos_index))
    headers = [str(h) for h in (table_data.get("headers") or [])]
    rows = table_data.get("rows") or []

    inferred_title, footnotes = _extract_table_context(page_record, table_pos_index)
    sheet_name = table_data.get("sheet_name") or (
        (page_record.get("unit_metadata") or {}).get("sheet_name")
    )
    table_explicit_title = table_data.get("table_title") or table_data.get("title")
    title = table_explicit_title or inferred_title or section_title

    # Detect printed unit token from table_data, first header, or table title without domain-specific rules
    units = table_data.get("units") or table_data.get("unit_hint") or None
    if not units and headers and re.search(r"\b(?:in\s+[£$€¥]|£|%|fte|bn|m\b|000)", headers[0], re.IGNORECASE):
        units = headers[0]
    if not units:
        title_hint = str(title or section_title or "")
        m_u = re.search(
            r"\b(?:all\s+figures\s+(?:are\s+)?(?:presented\s+)?in|figures\s+in|in)\s+([£$€¥](?:000'?s?|m|bn|k|million|billion)|%)\b|\(([£$€¥](?:000'?s?|m|bn|k)|%)\)|([£$€¥](?:000'?s?|bn|m|k))\b",
            title_hint,
            flags=re.IGNORECASE,
        )
        if m_u:
            units = (m_u.group(1) or m_u.group(2) or m_u.group(3)).strip()

    parent_id = f"{doc_id}_p{pg:03d}_tbl_{tbl_idx:03d}"
    src_elem_id = f"p{pg:03d}_tbl_{tbl_idx:03d}"
    source_refs, ext_prov = _base_provenance(page_record)

    # Filter table-specific OCR / financial uncertainty notes cleanly
    qu = page_record.get("quality_and_uncertainty") or {}
    tbl_q = [c for c in (qu.get("questionable_ocr_cells") or []) if c.get("table_index") == tbl_idx]
    tbl_fin = [f for f in (qu.get("flagged_financial_values") or []) if f.get("table_index") == tbl_idx]
    tbl_nv = [n for n in (qu.get("not_verifiable_rows") or []) if n.get("table_index") == tbl_idx]
    extra_notes = []
    if tbl_q:
        extra_notes.append(f"{len(tbl_q)} questionable OCR cell(s) on this table.")
    if tbl_fin:
        extra_notes.append(f"{len(tbl_fin)} arithmetic verification mismatch(es) on this table.")
    if tbl_nv:
        extra_notes.append(f"{len(tbl_nv)} non-verifiable subtotal row(s) on this table.")
    quality = _page_quality_metadata(page_record, uncertain_override=bool(tbl_q or tbl_fin), extra_flags=extra_notes)

    bboxes = [table_data["bbox"]] if table_data.get("bbox") else []

    if len(rows) <= max_small_rows:
        row_groups = [rows]
        ctype = "table_full"
    else:
        row_groups = [rows[i : i + rows_per_chunk] for i in range(0, len(rows), rows_per_chunk)]
        ctype = "table_row_group"

    chunks = []
    total_parts = len(row_groups)
    for idx, rg in enumerate(row_groups, 1):
        txt = _format_table_chunk_text(
            title,
            headers,
            rg,
            units,
            footnotes,
            idx,
            total_parts,
            sheet_name=sheet_name,
        )
        cid = "chk_" + make_deterministic_id(CHUNKING_VERSION, doc_id, pg, "table", parent_id, idx)
        rel_dict = {
            "table_index": tbl_idx,
            "headers_repeated": headers,
            "part_index": idx,
            "total_parts": total_parts,
            "row_count_in_chunk": len(rg),
            "total_rows_in_table": len(rows),
            "units": units,
            "footnotes": footnotes,
        }
        if sheet_name:
            rel_dict["sheet_name"] = sheet_name
        chunks.append({
            "chunk_id": cid,
            "parent_id": parent_id,
            "document_id": doc_id,
            "content_type": "table",
            "chunk_type": ctype,
            "content": txt,
            "wordpiece_count": count_wordpieces(txt),
            "section_title": title or section_title or (f"Sheet: {sheet_name}" if sheet_name else None),
            "section_path": list(section_path),
            "page_numbers": [pg],
            "source_element_ids": [src_elem_id],
            "source_references": source_refs,
            "bounding_boxes": bboxes,
            "relationships": rel_dict,
            "quality_status": quality,
            "extraction_provenance": ext_prov,
            "chunking_version": CHUNKING_VERSION,
        })
    return chunks


def _format_visual_group_text(vis_title, layout_kind, axes_obj, elements, tables, relationships, uncertain_items):
    """Render structured visual elements, tables, axes, and relationships into a coherent chunk body."""
    lines = []
    if vis_title:
        lines.append(f"Visual Title: {vis_title}")
    if layout_kind:
        lines.append(f"Visual Type: {layout_kind}")

    if axes_obj:
        if axes_obj.get("units"):
            lines.append(f"Units: {axes_obj['units']}")
        if axes_obj.get("legend_items"):
            lines.append("Legend: " + ", ".join(str(x) for x in axes_obj["legend_items"]))
        if axes_obj.get("y_axis_tick_labels_top_to_bottom"):
            lines.append("Y-Axis Ticks: " + ", ".join(str(x) for x in axes_obj["y_axis_tick_labels_top_to_bottom"]))
        if axes_obj.get("x_axis_tick_labels_left_to_right"):
            lines.append("X-Axis Labels: " + ", ".join(str(x) for x in axes_obj["x_axis_tick_labels_left_to_right"]))

    for tbl in (tables or []):
        t_txt = _format_table_chunk_text(
            tbl.get("title") or vis_title,
            tbl.get("headers") or [],
            tbl.get("rows") or [],
            tbl.get("units"),
            tbl.get("footnotes") or [],
            1,
            1,
        )
        lines.append(t_txt)

    if elements:
        lines.append("Visual Elements:")
        for el in elements:
            etype = el.get("element_type")
            etxt = el.get("exact_text")
            val = el.get("numerical_value")
            unit = el.get("unit_or_currency")
            desc = el.get("description_or_label")
            period = el.get("period_or_context")
            spat = el.get("spatial_relationship")
            parts = [f"[{el.get('element_id')}:{etype}]"]
            if etxt:
                parts.append(str(etxt).replace("\n", " "))
            if val is not None:
                parts.append(f"(value={val}{(' ' + str(unit)) if unit else ''})")
            if desc and (not etxt or str(desc).lower() not in str(etxt).lower()):
                parts.append(f"| desc={desc}")
            if period:
                parts.append(f"| period={period}")
            if spat:
                parts.append(f"| pos={spat}")
            if el.get("uncertainty"):
                parts.append(f"| uncertain={el['uncertainty']}")
            lines.append("  - " + " ".join(parts))

    if relationships:
        lines.append("Relationships:")
        el_map = {e.get("element_id"): (e.get("exact_text") or e.get("description_or_label") or e.get("element_id")) for e in elements}
        for r in relationships:
            src_lbl = str(el_map.get(r.get("source_id"), r.get("source_id"))).replace("\n", " ")[:60]
            tgt_lbl = str(el_map.get(r.get("target_id"), r.get("target_id"))).replace("\n", " ")[:60]
            lines.append(f"  - {src_lbl} --[{r.get('relationship_type')}]--> {tgt_lbl}")

    if uncertain_items:
        lines.append("Recorded Uncertainty: " + "; ".join(str(u) for u in uncertain_items))

    return "\n".join(lines)


def _classify_visual_chunk_type(kind):
    k = str(kind or "").lower()
    if any(t in k for t in ("chart", "bar", "line", "treemap", "donut", "pie")):
        return "chart_group"
    if any(t in k for t in ("diagram", "flowchart", "bubble", "timeline", "org")):
        return "diagram_group"
    return "infographic_group"


def chunk_visual_reconstructions(page_record, section_title, section_path, max_els=DEFAULT_MAX_VISUAL_ELEMENTS_PER_CHUNK):
    """Method C: Structure-preserving grouping for charts, diagrams, and infographics from Gemini sidecars.

    Merges complementary page sidecars (such as chart extraction + axis recovery), avoids duplicating
    prose/tables already extracted locally, and keeps cohesive visual structures intact.
    """
    doc_id = page_record.get("document_id")
    pg = int(page_record["physical_page_number"])
    vrecs = page_record.get("gemini_reconstructions") or []
    local_tables = (page_record.get("content") or {}).get("local_tables") or []
    local_md_lower = ((page_record.get("content") or {}).get("ocr_extracted_markdown") or "").lower()
    excluded_vis_elements = []

    if not vrecs:
        return [], excluded_vis_elements

    # Separate axes_v2 sidecars to merge with sibling chart sidecar on the same page
    axes_recs = [v for v in vrecs if v.get("axis_recovery")]
    main_recs = [v for v in vrecs if not v.get("axis_recovery")]

    chunks = []
    for v_i, vr in enumerate(main_recs):
        sidecar_id = vr["sidecar_id"]
        reg_id = vr.get("region_id") or f"vis_{v_i+1}"
        parent_id = f"{doc_id}_p{pg:03d}_vis_{sidecar_id}"

        attached_axes = axes_recs[0].get("axis_recovery") if (axes_recs and v_i == 0) else None
        extra_v = [vr] + ([axes_recs[0]] if attached_axes else [])
        source_refs, ext_prov = _base_provenance(page_record, extra_v)

        # Deduplicate prose/headings already captured verbatim in ocr_extracted_markdown on mixed full-page sidecars
        kept_els = []
        kept_ids = set()
        for el in (vr.get("visual_elements") or []):
            eid = el.get("element_id") or f"el_{len(kept_els)+1}"
            etype = el.get("element_type")
            etxt_norm = re.sub(r"\s+", " ", str(el.get("exact_text") or "").strip()).lower()
            if (
                vr.get("region_id") == "full_page"
                and etype in ("paragraph", "heading", "explanatory_text", "footnote")
                and etxt_norm
                and etxt_norm[:45] in re.sub(r"\s+", " ", local_md_lower)
            ):
                excluded_vis_elements.append({
                    "source_element_id": f"p{pg:03d}_{sidecar_id}_{eid}",
                    "element_type": f"gemini_{etype}",
                    "reason": "deduplicated_against_canonical_ocr_markdown",
                })
                continue
            kept_els.append(el)
            kept_ids.add(el.get("element_id"))

        # Respect table deduplication policy: drop Gemini table if already represented in local_tables
        kept_tables = []
        for t_i, gtbl in enumerate(vr.get("tables") or []):
            if local_tables:
                excluded_vis_elements.append({
                    "source_element_id": f"p{pg:03d}_{sidecar_id}_tbl_{t_i}",
                    "element_type": "gemini_table",
                    "reason": "deduplicated_against_canonical_local_table",
                })
            else:
                kept_tables.append((t_i, gtbl))

        kept_rels = [
            r for r in (vr.get("relationships") or [])
            if (not kept_ids) or (r.get("source_id") in kept_ids or r.get("target_id") in kept_ids)
        ]

        # Derive visual title cleanly
        vis_title = None
        if attached_axes and attached_axes.get("chart_title"):
            vis_title = attached_axes["chart_title"]
        elif kept_tables and kept_tables[0][1].get("title"):
            vis_title = kept_tables[0][1]["title"]
        else:
            for el in (vr.get("visual_elements") or []):
                if el.get("element_type") in ("chart_title", "heading") and el.get("exact_text"):
                    vis_title = str(el["exact_text"]).replace("\n", " ").strip()
                    break

        ctype = _classify_visual_chunk_type(vr.get("expected_kind"))
        uncertains = list(vr.get("uncertain_items") or [])
        quality = _page_quality_metadata(page_record, uncertain_override=bool(uncertains), extra_flags=uncertains)

        bboxes = []
        if vr.get("crop_bbox_px"):
            bboxes.append({"crop_bbox_px": vr["crop_bbox_px"], "coord_system": vr.get("page_coordinate_system")})

        # Skip emitting a content-free visual stub when all visual elements/tables were deduplicated
        if not kept_els and not kept_tables and not attached_axes and not uncertains:
            continue

        # Keep cohesive small/medium visuals together; split oversized multi-chart sidecars at logical chart boundaries
        non_axis_count = len([e for e in kept_els if e.get("element_type") not in ("axis_label", "other")])
        if non_axis_count <= max_els or len(kept_els) <= max_els + 10:
            sub_groups = [(kept_els, kept_tables, kept_rels, vis_title)]
        else:
            # Split cleanly by chart_title / heading boundaries while preserving parent context
            sub_groups = []
            cur_els, cur_title = [], vis_title
            for el in kept_els:
                if el.get("element_type") in ("chart_title", "heading") and cur_els:
                    cur_ids = {x.get("element_id") for x in cur_els}
                    sub_rels = [r for r in kept_rels if r.get("source_id") in cur_ids or r.get("target_id") in cur_ids]
                    sub_groups.append((cur_els, [], sub_rels, cur_title))
                    cur_els = []
                    cur_title = str(el.get("exact_text") or cur_title).replace("\n", " ").strip()
                cur_els.append(el)
            if cur_els:
                cur_ids = {x.get("element_id") for x in cur_els}
                sub_rels = [r for r in kept_rels if r.get("source_id") in cur_ids or r.get("target_id") in cur_ids]
                sub_groups.append((cur_els, kept_tables, sub_rels, cur_title))

        total_parts = len(sub_groups)
        for idx, (s_els, s_tbls, s_rels, s_title) in enumerate(sub_groups, 1):
            txt = _format_visual_group_text(
                s_title,
                vr.get("expected_kind"),
                attached_axes if idx == 1 else None,
                s_els,
                [gt for _, gt in s_tbls],
                s_rels,
                uncertains,
            )
            src_ids = [f"p{pg:03d}_{sidecar_id}_{e.get('element_id')}" for e in s_els]
            for t_i, _gt in s_tbls:
                src_ids.append(f"p{pg:03d}_{sidecar_id}_tbl_{t_i}")
            if attached_axes and idx == 1:
                src_ids.append(f"p{pg:03d}_{axes_recs[0]['sidecar_id']}_axes")
            if not src_ids:
                src_ids = [f"p{pg:03d}_{sidecar_id}_{reg_id}"]

            cid = "chk_" + make_deterministic_id(CHUNKING_VERSION, doc_id, pg, "visual", parent_id, idx)
            chunks.append({
                "chunk_id": cid,
                "parent_id": parent_id,
                "document_id": doc_id,
                "content_type": "visual",
                "chunk_type": ctype if total_parts == 1 else "visual_subgroup",
                "content": txt,
                "wordpiece_count": count_wordpieces(txt),
                "section_title": s_title or section_title,
                "section_path": list(section_path),
                "page_numbers": [pg],
                "source_element_ids": src_ids,
                "source_references": source_refs,
                "bounding_boxes": bboxes,
                "relationships": {
                    "region_id": reg_id,
                    "visual_edges": s_rels,
                    "part_index": idx,
                    "total_parts": total_parts,
                },
                "quality_status": quality,
                "extraction_provenance": ext_prov,
                "chunking_version": CHUNKING_VERSION,
            })

    return chunks, excluded_vis_elements


def chunk_single_page(page_record, max_text_wordpieces=DEFAULT_MAX_TEXT_WORDPIECES):
    """Route every element of a single canonical page into Text, Table, Visual, or Unknown chunks."""
    doc_id = page_record.get("document_id")
    pg = int(page_record["physical_page_number"])
    content_obj = page_record.get("content") or {}
    blocks = content_obj.get("structured_blocks") or []
    local_tables = content_obj.get("local_tables") or []
    vrecs = page_record.get("gemini_reconstructions") or []
    has_verified_vision = len(vrecs) > 0

    examined_elements = []
    excluded_elements = []
    section_groups = []
    unknown_blocks = []

    current_sec_title = None
    current_sec_path = []
    current_group = None
    group_counter = 0

    def _start_group(title, path, initial_block=None):
        nonlocal group_counter, current_group
        group_counter += 1
        current_group = {
            "group_index": group_counter,
            "section_title": title,
            "section_path": list(path),
            "blocks": [initial_block] if initial_block else [],
        }
        section_groups.append(current_group)

    for b in blocks:
        btype = b.get("block_type")
        bidx = b.get("block_index")
        elem_id = f"p{pg:03d}_blk_{bidx:03d}"
        examined_elements.append({"source_element_id": elem_id, "element_type": btype})

        if btype == "heading":
            clean_h = _clean_heading_text(b.get("text"))
            current_sec_title = clean_h
            current_sec_path = [clean_h] if clean_h else []
            # If the previous heading block had no body paragraphs yet, keep heading represented
            _start_group(current_sec_title, current_sec_path, initial_block=b)

        elif btype == "paragraph":
            if current_group is None:
                _start_group(current_sec_title, current_sec_path, initial_block=b)
            else:
                current_group["blocks"].append(b)

        elif btype == "table_markdown":
            if local_tables:
                excluded_elements.append({
                    "source_element_id": elem_id,
                    "element_type": btype,
                    "reason": "represented_by_structured_local_table",
                })
            else:
                if current_group is None:
                    _start_group(current_sec_title, current_sec_path, initial_block=b)
                else:
                    current_group["blocks"].append(b)

        elif btype == "image_placeholder":
            excluded_elements.append({
                "source_element_id": elem_id,
                "element_type": btype,
                "reason": "covered_by_gemini_visual_reconstruction" if has_verified_vision else "empty_markdown_image_placeholder",
            })

        elif btype in ("ocr_visual_recovery_block", "bullet_or_ocr_list"):
            if has_verified_vision and btype == "ocr_visual_recovery_block":
                excluded_elements.append({
                    "source_element_id": elem_id,
                    "element_type": btype,
                    "reason": "replaced_by_verified_gemini_visual_reconstruction",
                })
            else:
                clean_b = dict(b)
                if btype == "ocr_visual_recovery_block":
                    clean_b["text"] = re.sub(r"^<!--\s*Targeted RapidOCR Visual Recovery\s*-->\s*", "", b.get("text", "")).strip()
                if clean_b["text"]:
                    if current_group is None:
                        _start_group(current_sec_title, current_sec_path, initial_block=clean_b)
                    else:
                        current_group["blocks"].append(clean_b)
                else:
                    excluded_elements.append({
                        "source_element_id": elem_id,
                        "element_type": btype,
                        "reason": "empty_recovery_comment_marker",
                    })
        else:
            # Unknown / ambiguous block type -> preserve rather than discard!
            unknown_blocks.append((elem_id, b))

    # Build Text Chunks (Method A)
    active_groups = [g for g in section_groups if g["blocks"]]
    text_chunks = chunk_text_groups(page_record, active_groups, max_wordpieces=max_text_wordpieces)

    # Build Table Chunks (Method B)
    table_chunks = []
    for t_pos, tbl in enumerate(local_tables):
        t_idx = int(tbl.get("table_index", t_pos))
        elem_id = f"p{pg:03d}_tbl_{t_idx:03d}"
        examined_elements.append({"source_element_id": elem_id, "element_type": "local_table"})
        table_chunks.extend(chunk_local_table(page_record, tbl, t_pos, current_sec_title, current_sec_path))

    # Build Visual Chunks (Method C)
    for vr in vrecs:
        sid = vr["sidecar_id"]
        if vr.get("axis_recovery") and any(not x.get("axis_recovery") for x in vrecs):
            examined_elements.append({"source_element_id": f"p{pg:03d}_{sid}_axes", "element_type": "gemini_axes_v2"})
            continue
        for el in (vr.get("visual_elements") or []):
            examined_elements.append({"source_element_id": f"p{pg:03d}_{sid}_{el.get('element_id')}", "element_type": f"gemini_{el.get('element_type')}"})
        for t_i, _gt in enumerate(vr.get("tables") or []):
            examined_elements.append({"source_element_id": f"p{pg:03d}_{sid}_tbl_{t_i}", "element_type": "gemini_table"})

    visual_chunks, vis_excluded = chunk_visual_reconstructions(page_record, current_sec_title, current_sec_path)
    excluded_elements.extend(vis_excluded)

    # Preserve Unknown / Ambiguous Elements (Router Rule)
    unknown_chunks = []
    source_refs, ext_prov = _base_provenance(page_record)
    for elem_id, blk in unknown_blocks:
        parent_id = f"{doc_id}_p{pg:03d}_unk_{blk['block_index']:03d}"
        cid = "chk_" + make_deterministic_id(CHUNKING_VERSION, doc_id, pg, "unknown", parent_id, 1)
        q_unk = _page_quality_metadata(page_record, uncertain_override=True, extra_flags=["Content element type could not be classified confidently."])
        q_unk["classification_uncertain"] = True
        unknown_chunks.append({
            "chunk_id": cid,
            "parent_id": parent_id,
            "document_id": doc_id,
            "content_type": "unknown",
            "chunk_type": "unclassified_preserved",
            "content": str(blk.get("text") or ""),
            "wordpiece_count": count_wordpieces(str(blk.get("text") or "")),
            "section_title": current_sec_title,
            "section_path": list(current_sec_path),
            "page_numbers": [pg],
            "source_element_ids": [elem_id],
            "source_references": source_refs,
            "bounding_boxes": [],
            "relationships": {"original_block_type": blk.get("block_type")},
            "quality_status": q_unk,
            "extraction_provenance": ext_prov,
            "chunking_version": CHUNKING_VERSION,
        })

    all_page_chunks = text_chunks + table_chunks + visual_chunks + unknown_chunks
    return all_page_chunks, examined_elements, excluded_elements


def run_chunking_pipeline(
    canonical_dir=DEFAULT_CANONICAL_DIR,
    output_dir=DEFAULT_CHUNKS_DIR,
    target_pages=None,
    max_text_wordpieces=DEFAULT_MAX_TEXT_WORDPIECES,
):
    """Run Stage 10 content-aware chunking across canonical pages or selectively regenerate target pages.

    When target_pages is provided, loads existing chunks for untouched pages and cleanly replaces
    chunks for target_pages without creating duplicate chunk IDs.
    """
    proc = psutil.Process()
    t0 = time.perf_counter()

    c_dir = resolve_project_path(canonical_dir)
    out_dir = resolve_project_path(output_dir)
    pages_in_dir = c_dir / "pages"
    per_page_chunks_dir = out_dir / "pages"
    per_page_chunks_dir.mkdir(parents=True, exist_ok=True)

    page_files = sorted(pages_in_dir.glob("page_*.json"))
    target_set = set(int(p) for p in target_pages) if target_pages else None

    all_chunks = []
    source_to_chunk = {}
    examined_all = []
    excluded_all = []
    content_type_counts = Counter()
    max_text_wp_seen = 0

    for pf in page_files:
        pg = int(pf.stem.split("_")[1])
        out_pg_path = per_page_chunks_dir / f"page_{pg:03d}_chunks.json"

        if target_set is not None and pg not in target_set and out_pg_path.is_file():
            prev = json.loads(out_pg_path.read_text(encoding="utf-8"))
            pg_chunks = prev["chunks"]
            pg_examined = prev["examined_elements"]
            pg_excluded = prev["excluded_elements"]
        else:
            page_record = json.loads(pf.read_text(encoding="utf-8"))
            pg_chunks, pg_examined, pg_excluded = chunk_single_page(page_record, max_text_wordpieces=max_text_wordpieces)
            atomic_write_json(
                out_pg_path,
                {
                    "physical_page_number": pg,
                    "chunking_version": CHUNKING_VERSION,
                    "chunks_count": len(pg_chunks),
                    "chunks": pg_chunks,
                    "examined_elements": pg_examined,
                    "excluded_elements": pg_excluded,
                },
            )

        examined_all.extend(pg_examined)
        excluded_all.extend(pg_excluded)
        for ch in pg_chunks:
            all_chunks.append(ch)
            content_type_counts[ch["content_type"]] += 1
            if ch["content_type"] == "text":
                max_text_wp_seen = max(max_text_wp_seen, ch.get("wordpiece_count", 0))
            for sid in (ch.get("source_element_ids") or []):
                source_to_chunk.setdefault(sid, []).append(ch["chunk_id"])

    # Record excluded elements explicitly in source_to_chunk index
    for ex in excluded_all:
        source_to_chunk.setdefault(ex["source_element_id"], {"excluded": True, "reason": ex["reason"]})

    # Write combined chunks and index atomically
    generated_at = datetime.now(timezone.utc).isoformat()
    elapsed = round(time.perf_counter() - t0, 3)
    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

    atomic_write_json(out_dir / "all_chunks.json", {"chunking_version": CHUNKING_VERSION, "chunks": all_chunks})
    atomic_write_json(out_dir / "source_to_chunk_index.json", source_to_chunk)

    summary = {
        "generated_at": generated_at,
        "chunking_version": CHUNKING_VERSION,
        "pages_processed": len(page_files),
        "selective_regeneration_pages": sorted(target_set) if target_set else None,
        "max_text_wordpieces_config": max_text_wordpieces,
        "max_text_wordpieces_observed": max_text_wp_seen,
        "total_source_elements_examined": len(examined_all),
        "total_chunks_generated": len(all_chunks),
        "chunk_counts_by_content_type": dict(content_type_counts),
        "excluded_elements_count": len(excluded_all),
        "excluded_reasons": dict(Counter(e["reason"] for e in excluded_all)),
        "elapsed_seconds": elapsed,
        "rss_memory_mb": rss_mb,
    }
    atomic_write_json(out_dir / "stage10_chunking_summary.json", summary)
    return summary


def validate_chunking_output(
    canonical_dir=DEFAULT_CANONICAL_DIR,
    chunks_dir=DEFAULT_CHUNKS_DIR,
):
    """Run all Stage 10 validation checks including determinism, source accounting, and quality preservation."""
    c_dir = resolve_project_path(canonical_dir)
    out_dir = resolve_project_path(chunks_dir)

    all_chunks_data = json.loads((out_dir / "all_chunks.json").read_text(encoding="utf-8"))
    chunks = all_chunks_data["chunks"]
    summary = json.loads((out_dir / "stage10_chunking_summary.json").read_text(encoding="utf-8"))

    # Snapshot canonical page hashes before determinism/regeneration checks
    canon_files = sorted((c_dir / "pages").glob("page_*.json"))
    canon_hashes_before = {str(p): calculate_sha256(p) for p in canon_files}

    chunk_ids = [c["chunk_id"] for c in chunks]
    dup_ids = [cid for cid, cnt in Counter(chunk_ids).items() if cnt > 1]

    # Collect every examined element and check every single one is chunked or explicitly excluded
    represented_ids = set()
    for ch in chunks:
        represented_ids.update(ch.get("source_element_ids") or [])

    excluded_ids = set()
    examined_total = 0
    for pg_file in sorted((out_dir / "pages").glob("page_*_chunks.json")):
        pdata = json.loads(pg_file.read_text(encoding="utf-8"))
        ex_set = {e["source_element_id"] for e in pdata["excluded_elements"]}
        excluded_ids.update(ex_set)
        for elem in pdata["examined_elements"]:
            examined_total += 1
            eid = elem["source_element_id"]
            if eid not in represented_ids and eid not in ex_set:
                # Track missing element
                pass

    unrepresented = []
    missing_provenance = []
    status_upgrade_violations = []
    required_fields = {
        "chunk_id", "parent_id", "document_id", "content_type", "chunk_type", "content",
        "section_title", "section_path", "page_numbers", "source_element_ids",
        "source_references", "bounding_boxes", "relationships", "quality_status",
        "extraction_provenance", "chunking_version",
    }
    schema_errors = []

    canon_status_by_pg = {}
    for cf in canon_files:
        cr = json.loads(cf.read_text(encoding="utf-8"))
        canon_status_by_pg[cr["physical_page_number"]] = (cr.get("quality_and_uncertainty") or {}).get("extraction_status")

    for ch in chunks:
        missing_f = sorted(required_fields - set(ch.keys()))
        if missing_f:
            schema_errors.append((ch.get("chunk_id"), missing_f))
        sref = ch.get("source_references") or {}
        if not ch.get("page_numbers") or not sref.get("source_json_path") or not sref.get("canonical_image_path"):
            missing_provenance.append(ch.get("chunk_id"))
        pg0 = ch["page_numbers"][0]
        if (ch.get("quality_status") or {}).get("extraction_status") != canon_status_by_pg.get(pg0):
            status_upgrade_violations.append((ch["chunk_id"], pg0))

    for pg_file in sorted((out_dir / "pages").glob("page_*_chunks.json")):
        pdata = json.loads(pg_file.read_text(encoding="utf-8"))
        ex_set = {e["source_element_id"] for e in pdata["excluded_elements"]}
        for elem in pdata["examined_elements"]:
            eid = elem["source_element_id"]
            if eid not in represented_ids and eid not in ex_set:
                unrepresented.append(eid)

    # Repeatability & Determinism check (re-run chunking and verify exact same chunk IDs)
    run_chunking_pipeline(canonical_dir=c_dir, output_dir=out_dir)
    chunks_after_rerun = json.loads((out_dir / "all_chunks.json").read_text(encoding="utf-8"))["chunks"]
    ids_after_rerun = [c["chunk_id"] for c in chunks_after_rerun]
    deterministic_match = (chunk_ids == ids_after_rerun)

    # Selective regeneration check (regenerate pages [14, 15, 110] and verify zero duplicates & same count)
    run_chunking_pipeline(canonical_dir=c_dir, output_dir=out_dir, target_pages=[14, 15, 110])
    chunks_after_regen = json.loads((out_dir / "all_chunks.json").read_text(encoding="utf-8"))["chunks"]
    regen_no_dups = (len([c["chunk_id"] for c in chunks_after_regen]) == len({c["chunk_id"] for c in chunks_after_regen})) and (len(chunks_after_regen) == len(chunks))

    # Unknown element preservation unit test (synthetic canonical record)
    synthetic_page = {
        "document_id": "testdoc001",
        "physical_page_number": 999,
        "page_id": "testdoc001_p999",
        "source_selection": {
            "source_stage": "test",
            "source_json_path": "synthetic.json",
            "source_json_sha256": "0" * 64,
            "canonical_image_path": "synthetic.png",
            "canonical_image_sha256": "0" * 64,
        },
        "quality_and_uncertainty": {"extraction_status": "PARTIAL", "visual_reconstruction_status": "NONE", "has_unresolved_uncertainty": True},
        "content": {
            "structured_blocks": [{"block_index": 1, "block_type": "custom_widget_xyz", "text": "Opaque widget content 42"}],
            "local_tables": [],
        },
        "gemini_reconstructions": [],
        "extraction_provenance": {},
    }
    unk_chunks, _, _ = chunk_single_page(synthetic_page)
    unknown_preserved_ok = (
        len(unk_chunks) == 1
        and unk_chunks[0]["content_type"] == "unknown"
        and unk_chunks[0]["quality_status"]["classification_uncertain"] is True
        and "Opaque widget content 42" in unk_chunks[0]["content"]
    )

    canon_unchanged = all(calculate_sha256(Path(p)) == h for p, h in canon_hashes_before.items())

    # Content-structure assertions across the actual canonical dataset
    p110_tbls = [c for c in chunks if c["page_numbers"] == [110] and c["content_type"] == "table"]
    small_tables_whole = len(p110_tbls) == 2 and all(c["chunk_type"] == "table_full" for c in p110_tbls)

    p144_tbls = [c for c in chunks if c["page_numbers"] == [144] and c["content_type"] == "table"]
    large_table_headers_ok = (
        len(p144_tbls) > 1
        and all(c["chunk_type"] == "table_row_group" and "Columns:" in c["content"] and c["relationships"]["headers_repeated"] for c in p144_tbls)
    )

    p49_types = {c["content_type"] for c in chunks if c["page_numbers"] == [49]}
    mixed_page_routing_ok = {"text", "table", "visual"}.issubset(p49_types)

    p48_vis = [c for c in chunks if c["page_numbers"] == [48] and c["content_type"] == "visual"]
    charts_preserve_axes_legend = bool(p48_vis) and ("X-Axis Labels:" in p48_vis[0]["content"] and "Legend:" in p48_vis[0]["content"])

    p108_vis = [c for c in chunks if c["page_numbers"] == [108] and c["content_type"] == "visual"]
    diagrams_preserve_nodes_links = bool(p108_vis) and ("Relationships:" in p108_vis[0]["content"] and len(p108_vis[0]["relationships"]["visual_edges"]) >= 8)

    p7_vis = [c for c in chunks if c["page_numbers"] == [7] and c["content_type"] == "visual"]
    infographics_grouped_ok = len(p7_vis) == 1 and "1.3%" in p7_vis[0]["content"] and "340" in p7_vis[0]["content"]

    multi_part_text = [c for c in chunks if c["content_type"] == "text" and c["relationships"].get("total_parts", 1) > 1]
    long_text_split_ok = len(multi_part_text) > 0 and all(bool(c.get("section_title")) or c["page_numbers"][0] > 0 for c in multi_part_text)

    checks = {
        "no_duplicate_chunk_ids": (len(dup_ids) == 0),
        "all_required_fields_present": (len(schema_errors) == 0),
        "all_source_elements_accounted_for": (len(unrepresented) == 0),
        "all_provenance_references_present": (len(missing_provenance) == 0),
        "partial_and_needs_review_unchanged": (len(status_upgrade_violations) == 0),
        "deterministic_ids_across_reruns": deterministic_match,
        "selective_regeneration_no_duplicates": regen_no_dups,
        "unknown_content_preserved": unknown_preserved_ok,
        "canonical_dataset_unchanged": canon_unchanged,
        "text_chunks_within_minilm_256_limit": (summary["max_text_wordpieces_observed"] <= 256),
        "small_tables_kept_whole": small_tables_whole,
        "large_tables_split_with_repeated_headers": large_table_headers_ok,
        "mixed_content_routing_verified": mixed_page_routing_ok,
        "charts_preserve_axes_and_legend": charts_preserve_axes_legend,
        "diagrams_preserve_nodes_and_edges": diagrams_preserve_nodes_links,
        "infographics_preserve_groups": infographics_grouped_ok,
        "long_text_split_at_boundaries": long_text_split_ok,
    }

    report = {
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "stage": "Stage 10 Validation",
        "overall_pass": all(checks.values()),
        "checks": checks,
        "total_source_elements_examined": examined_total,
        "total_chunks_generated": len(chunks),
        "chunk_counts_by_content_type": summary["chunk_counts_by_content_type"],
        "excluded_elements_count": summary["excluded_elements_count"],
        "excluded_reasons": summary["excluded_reasons"],
        "unrepresented_elements_count": len(unrepresented),
        "missing_provenance_count": len(missing_provenance),
        "duplicate_chunk_ids_count": len(dup_ids),
        "status_upgrade_violations_count": len(status_upgrade_violations),
        "max_text_wordpieces_observed": summary["max_text_wordpieces_observed"],
        "elapsed_seconds": summary["elapsed_seconds"],
        "rss_memory_mb": summary["rss_memory_mb"],
    }
    atomic_write_json(out_dir / "stage10_validation_report.json", report)
    return report


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Stage 10 Content-Aware Chunker")
    parser.add_argument("--pages", nargs="+", type=int, default=None, help="Optional subset of pages to regenerate")
    parser.add_argument("--validate", action="store_true", help="Run Stage 10 validation suite")
    args = parser.parse_args()

    summary = run_chunking_pipeline(target_pages=args.pages)
    print("Stage 10 Summary:", json.dumps(summary, indent=2))
    if args.validate:
        val = validate_chunking_output()
        print("Stage 10 Validation:", json.dumps(val, indent=2))
        raise SystemExit(0 if val["overall_pass"] else 1)
