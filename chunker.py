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
import html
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
    except Exception as exc:
        print(f"Warning: offline WordPiece tokenizer unavailable, using fallback word count ({type(exc).__name__}).")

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
    pg_pos = page_record.get("physical_page_number")
    page_refs = page_record.get("page_references")
    if not isinstance(page_refs, dict) and pg_pos is not None:
        try:
            import diagram_extractor
            vision_els = [
                el for vr in (extra_vision_records or []) for el in (vr.get("visual_elements") or [])
            ]
            raw_md = (page_record.get("content") or {}).get("ocr_extracted_markdown") or ""
            img_dims = sel.get("image_dimensions_px") or {}
            page_refs = diagram_extractor.extract_page_references(
                int(pg_pos),
                visual_elements=vision_els,
                raw_text=raw_md,
                page_width=img_dims.get("width"),
                page_height=img_dims.get("height"),
            )
        except Exception:
            page_refs = None
    if isinstance(page_refs, dict):
        refs["pdf_page_position"] = page_refs.get("pdf_page_position", pg_pos)
        refs["printed_page_number"] = page_refs.get("printed_page_number")
        refs["page_references"] = page_refs
    elif pg_pos is not None:
        refs["pdf_page_position"] = int(pg_pos)
        refs["printed_page_number"] = None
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

        para_texts = [html.unescape(str(b["text"])) if "&" in str(b["text"]) else b["text"] for b in grp["blocks"]]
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
    """Find nearest title/heading, units hint, and footnote blocks associated with a local table.

    Never lets a prose sentence overwrite an explicit preceding heading, and never pulls a
    heading that appears *after* the table.
    """
    blocks = (page_record.get("content") or {}).get("structured_blocks") or []
    table_blocks = [b for b in blocks if b.get("block_type") == "table_markdown"]
    tbl_blk_idx = table_blocks[table_index]["block_index"] if table_index < len(table_blocks) else None

    _caption_re = re.compile(r"^(?:table|figure|chart|schedule|exhibit|appendix)\b", re.IGNORECASE)
    title = None
    last_heading = None
    footnotes = []
    for b in blocks:
        btype = b.get("block_type")
        raw_txt = str(b.get("text", "") or "")
        txt = html.unescape(raw_txt) if "&" in raw_txt else raw_txt
        if btype == "heading":
            clean_h = _clean_heading_text(txt)
            if tbl_blk_idx is not None and b["block_index"] < tbl_blk_idx:
                last_heading = clean_h
                title = clean_h
            elif tbl_blk_idx is None:
                last_heading = clean_h
        elif tbl_blk_idx is not None and b["block_index"] < tbl_blk_idx and btype == "paragraph":
            stripped = txt.strip()
            if not stripped:
                continue
            # Explicit caption (e.g. "Table 4: ...") overrides heading
            if _caption_re.match(stripped) and len(stripped) <= 160:
                title = stripped
            # Standalone short non-sentence label (no trailing period/colon) only when no heading exists yet
            elif title is None and len(stripped) <= 100 and not stripped.endswith((".", ":")):
                title = stripped
        elif tbl_blk_idx is not None and b["block_index"] > tbl_blk_idx and btype == "paragraph":
            if re.match(r"^\d{1,3}\s+[A-Z]", txt) or txt.lower().startswith(("note:", "source:", "figures ", "*")):
                footnotes.append(txt)

    return (title if tbl_blk_idx is not None else (title or last_heading)), footnotes[:4]


def _format_table_chunk_text(
    title,
    headers,
    rows,
    units,
    footnotes,
    part_idx,
    total_parts,
    sheet_name=None,
    context_note=None,
    continuation_note=None,
):
    """Format a structured header-aware table chunk preserving column-to-value bindings."""
    lines = []
    if sheet_name:
        lines.append(f"Worksheet: {sheet_name}")
    if title:
        lines.append(f"Table Title: {title}")
    if context_note:
        lines.append(f"Context: {context_note}")
    if continuation_note:
        lines.append(f"Cross-Page Continuation: {continuation_note}")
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


def _extract_table_context_paragraph(page_record, table_index):
    """Return the short descriptive paragraph immediately preceding a table, if any."""
    blocks = (page_record.get("content") or {}).get("structured_blocks") or []
    table_blocks = [b for b in blocks if b.get("block_type") == "table_markdown"]
    if table_index >= len(table_blocks):
        return None
    tbl_blk_idx = table_blocks[table_index]["block_index"]
    prev_blocks = [b for b in blocks if b["block_index"] < tbl_blk_idx]
    if not prev_blocks:
        return None
    last_b = prev_blocks[-1]
    if last_b.get("block_type") != "paragraph":
        return None
    txt = str(last_b.get("text") or "").strip()
    if not txt:
        return None
    return html.unescape(txt) if "&" in txt else txt


def _disambiguate_grouped_headers(headers, rows, units=None):
    """Disambiguate repeated column headers using cell value patterns (e.g. Amount vs %).

    Returns (resolved_headers, grouped_headers_meta). When no duplicate headers exist,
    returns (headers, None) unchanged without altering any cell values.
    """
    if not headers:
        return headers, None
    norm_counts = Counter(str(h).strip() for h in headers if str(h).strip())
    dup_labels = {h for h, cnt in norm_counts.items() if cnt > 1}
    if not dup_labels:
        return headers, None

    # Extract concise unit token (e.g. "£m", "$m", "£000") from unit hint when available
    unit_tok = None
    if units:
        m_u = re.search(r"([£$€¥](?:000'?s?|bn|m|k))", str(units), re.IGNORECASE)
        if m_u:
            unit_tok = m_u.group(1)

    _pct_re = re.compile(r"^\(?-?\d+(?:[.,]\d+)?%\)?$")
    _num_re = re.compile(r"^\(?-?[£$€¥]?\d{1,3}(?:,\d{3})*(?:\.\d+)?\)?$|^\(?-?[£$€¥]?\d+(?:\.\d+)?\)?$")

    def _classify_col(col_idx):
        vals = [
            str(r[col_idx]).strip()
            for r in (rows or [])
            if col_idx < len(r) and str(r[col_idx]).strip() not in ("", "-", "–", "—")
        ]
        if not vals:
            return "empty"
        pct_cnt = sum(1 for v in vals if _pct_re.match(v))
        num_cnt = sum(1 for v in vals if _num_re.match(v))
        if pct_cnt / len(vals) >= 0.7:
            return "percentage"
        if num_cnt / len(vals) >= 0.7:
            return "amount"
        return "other"

    resolved = list(headers)
    grouped_meta = []
    seen_groups = {}
    for idx, h in enumerate(headers):
        h_s = str(h).strip()
        if h_s in dup_labels:
            seen_groups.setdefault(h_s, []).append(idx)

    for base_label, idxs in seen_groups.items():
        kinds = [_classify_col(i) for i in idxs]
        has_pct = "percentage" in kinds
        has_amt = "amount" in kinds
        group_cols = []
        for pos, (col_idx, kind) in enumerate(zip(idxs, kinds), 1):
            if has_pct and has_amt and kind == "percentage":
                new_lbl = f"{base_label} (%)"
            elif has_pct and has_amt and kind == "amount":
                new_lbl = f"{base_label} (Amount {unit_tok})" if unit_tok else f"{base_label} (Amount)"
            else:
                new_lbl = f"{base_label} (Col {pos})"
            resolved[col_idx] = new_lbl
            group_cols.append({"column_index": col_idx, "header": new_lbl, "value_kind": kind})
        grouped_meta.append({
            "group_header": base_label,
            "column_indices": idxs,
            "columns": group_cols,
        })

    return resolved, grouped_meta


def _normalize_table_headers(headers):
    return [re.sub(r"\s+", " ", str(h or "").strip().lower()) for h in (headers or [])]


def _last_heading_text(page_record):
    blocks = (page_record.get("content") or {}).get("structured_blocks") or []
    last_h = None
    for b in blocks:
        if b.get("block_type") == "heading":
            txt = html.unescape(str(b.get("text") or ""))
            last_h = _clean_heading_text(txt)
    return last_h


def _table_ends_with_total(table_data):
    rows = (table_data or {}).get("rows") or []
    if not rows:
        return False
    first_cell = str(rows[-1][0] if rows[-1] else "").strip().lower()
    return first_cell.startswith("total")


def _page_starts_with_table(page_record):
    blocks = (page_record.get("content") or {}).get("structured_blocks") or []
    for b in blocks:
        btype = b.get("block_type")
        if btype in ("image_placeholder",):
            continue
        return btype == "table_markdown"
    return False


def detect_cross_page_table_continuation(prev_page_record, cur_page_record):
    """Detect whether cur_page_record's leading table continues prev_page_record's trailing table.

    Uses purely generic structural evidence:
      1. cur_page_record begins with a table_markdown block (no preceding heading on current page).
      2. prev_page_record ends its table list with matching normalized column headers.
      3. prev_page_record's trailing table does not already terminate with a Total row.
    """
    if not prev_page_record or not cur_page_record:
        return None
    if not _page_starts_with_table(cur_page_record):
        return None
    prev_tables = (prev_page_record.get("content") or {}).get("local_tables") or []
    cur_tables = (cur_page_record.get("content") or {}).get("local_tables") or []
    if not prev_tables or not cur_tables:
        return None
    prev_tbl = prev_tables[-1]
    cur_tbl = cur_tables[0]
    prev_h = _normalize_table_headers(prev_tbl.get("headers"))
    cur_h = _normalize_table_headers(cur_tbl.get("headers"))
    if not prev_h or len(prev_h) != len(cur_h) or prev_h != cur_h:
        return None
    if _table_ends_with_total(prev_tbl):
        return None
    prev_pg = int(prev_page_record["physical_page_number"])
    cur_pg = int(cur_page_record["physical_page_number"])
    doc_id = cur_page_record.get("document_id") or prev_page_record.get("document_id")
    prev_t_idx = int(prev_tbl.get("table_index", len(prev_tables) - 1))
    cur_t_idx = int(cur_tbl.get("table_index", 0))
    group_id = prev_tbl.get("continued_table_group_id") or (
        f"tblgrp_{make_deterministic_id(doc_id, prev_pg, prev_t_idx, 'cont')}"
    )
    return {
        "group_id": group_id,
        "from_page": prev_pg,
        "from_table_index": prev_t_idx,
        "to_page": cur_pg,
        "to_table_index": cur_t_idx,
        "matched_headers": list(prev_tbl.get("headers") or []),
        "inherited_section_title": _last_heading_text(prev_page_record),
    }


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
    title = (
        table_explicit_title
        or inferred_title
        or section_title
        or page_record.get("previous_section_title")
    )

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

    resolved_headers, grouped_headers = _disambiguate_grouped_headers(headers, rows, units=units)
    context_paragraph = _extract_table_context_paragraph(page_record, table_pos_index)
    cont_meta = table_data.get("cross_page_continuation") if isinstance(table_data.get("cross_page_continuation"), dict) else None
    cont_from = table_data.get("continued_table_from_page")
    cont_to = table_data.get("continued_table_to_page")
    cont_gid = table_data.get("continued_table_group_id")
    if cont_meta:
        cont_gid = cont_gid or cont_meta.get("logical_table_id")
        if cont_from is None:
            cont_from = cont_meta.get("continued_from_page")
        if cont_to is None:
            cont_to = cont_meta.get("continued_to_page")

    continuation_note = None
    src_page_positions = [pg]
    if cont_from is not None:
        src_page_positions = [int(cont_from), pg]
        continuation_note = f"Continued from PDF page {cont_from} (header repeated; group {cont_gid})"
    elif cont_to is not None:
        src_page_positions = [pg, int(cont_to)]
        continuation_note = f"Continues onto PDF page {cont_to} (group {cont_gid})"

    context_note = None
    if context_paragraph:
        cp_clean = re.sub(r"\s+", " ", context_paragraph).strip()
        if len(cp_clean) <= 280:
            context_note = cp_clean
        else:
            # Keep the concluding sentence(s) that directly introduce the table
            sents = _split_sentences(cp_clean)
            context_note = sents[-1] if sents else cp_clean[-280:]

    chunks = []
    total_parts = len(row_groups)
    for idx, rg in enumerate(row_groups, 1):
        txt = _format_table_chunk_text(
            title,
            resolved_headers,
            rg,
            units,
            footnotes,
            idx,
            total_parts,
            sheet_name=sheet_name,
            context_note=context_note,
            continuation_note=continuation_note,
        )
        cid = "chk_" + make_deterministic_id(CHUNKING_VERSION, doc_id, pg, "table", parent_id, idx)
        rel_dict = {
            "table_index": tbl_idx,
            "headers_repeated": resolved_headers,
            "part_index": idx,
            "total_parts": total_parts,
            "row_count_in_chunk": len(rg),
            "total_rows_in_table": len(rows),
            "units": units,
            "footnotes": footnotes,
        }
        if grouped_headers:
            rel_dict["original_headers"] = headers
            rel_dict["grouped_headers"] = grouped_headers
        if context_paragraph:
            rel_dict["context_paragraph"] = context_paragraph
        if sheet_name:
            rel_dict["sheet_name"] = sheet_name
        if cont_gid:
            rel_dict["continued_table_group_id"] = cont_gid
            rel_dict["table_continuation_group_id"] = cont_gid
            rel_dict["is_continuation"] = cont_from is not None
            rel_dict["header_repeated"] = bool(cont_meta.get("matched_headers")) if cont_meta else (cont_from is not None)
            rel_dict["source_page_positions"] = src_page_positions
            rel_dict["continuation_from_page"] = cont_from
            rel_dict["continuation_to_page"] = cont_to
        if cont_from is not None:
            rel_dict["continued_table_from_page"] = cont_from
        if cont_to is not None:
            rel_dict["continued_table_to_page"] = cont_to
        if cont_meta:
            rel_dict["cross_page_continuation"] = cont_meta
        if table_data.get("timeline_row_provenance"):
            rel_dict["timeline_row_provenance"] = table_data["timeline_row_provenance"]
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


def _format_visual_group_text(
    vis_title,
    layout_kind,
    axes_obj,
    elements,
    tables,
    relationships,
    uncertain_items,
    sections=None,
    connectors=None,
    page_refs=None,
    timeline_structure=None,
):
    """Render structured visual elements, sections, connectors, tables, axes, and relationships into a coherent chunk body."""
    lines = []
    if vis_title:
        lines.append(f"Visual Title: {vis_title}")
    if layout_kind:
        lines.append(f"Visual Type: {layout_kind}")
    if isinstance(page_refs, dict) and page_refs.get("pdf_page_position") is not None:
        pdf_p = page_refs["pdf_page_position"]
        prt_p = page_refs.get("printed_page_number")
        if prt_p is not None and str(prt_p) != str(pdf_p):
            lines.append(f"Page References: PDF page position {pdf_p}, Printed page number {prt_p}")
        elif prt_p is not None:
            lines.append(f"Page References: PDF page position {pdf_p}, Printed page number {prt_p}")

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

    if sections:
        lines.append("Sections:")
        for sec in sections:
            stitle = sec.get("section_title") or sec.get("container_id") or sec.get("section_id")
            cids = sec.get("contained_element_ids") or []
            lines.append(f"  - [{sec.get('section_id')}] {stitle} | container={sec.get('container_id')} | elements={cids}")

    if isinstance(timeline_structure, dict) and timeline_structure.get("timeline"):
        lines.append("Timeline Hierarchy:")
        doc_lvl = timeline_structure.get("document_level") or {}
        if doc_lvl.get("reporting_period"):
            lines.append(f"  Reporting Period: {doc_lvl['reporting_period']}")
        for grp in timeline_structure["timeline"]:
            lines.append(f"  Month/Period: {grp.get('period')} (order={grp.get('period_order')})")
            for ev in grp.get("events") or []:
                ic_desc = ", ".join(
                    (ic.get("description") or ic.get("color_family") or "icon")
                    for ic in (ev.get("icons") or [])
                )
                ic_part = f" | icons=[{ic_desc}]" if ic_desc else " | icons=[]"
                conf_part = f" | uncertainty={ev['uncertainty']}" if ev.get("uncertainty") else ""
                lines.append(
                    f"    - [{ev.get('event_id')}] pos={ev.get('position')} ord={ev.get('vertical_order')} "
                    f"conn={bool((ev.get('connector') or {}).get('connected_to_timeline'))}{ic_part}{conf_part}: "
                    f"{ev.get('text')}"
                )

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
            cid = el.get("container_id")
            parts = [f"[{el.get('element_id')}:{etype}]"]
            if etxt:
                parts.append(str(etxt).replace("\n", " "))
            if val is not None:
                parts.append(f"(value={val}{(' ' + str(unit)) if unit else ''})")
            if desc and (not etxt or str(desc).lower() not in str(etxt).lower()):
                parts.append(f"| desc={desc}")
            if period:
                parts.append(f"| period={period}")
            if cid:
                parts.append(f"| container={cid}")
            if spat:
                parts.append(f"| pos={spat}")
            if el.get("uncertainty"):
                parts.append(f"| uncertain={el['uncertainty']}")
            lines.append("  - " + " ".join(parts))

    if connectors:
        lines.append("Connectors:")
        for c in connectors:
            unres = c.get("unresolved_endpoints") or []
            unres_note = f" | unresolved={unres}" if unres else ""
            lines.append(
                f"  - [{c.get('connector_id')}:{c.get('connector_type')}] "
                f"{c.get('source_element_id')} -> {c.get('target_element_id')} "
                f"(dir={c.get('direction')}{unres_note})"
            )

    if relationships:
        lines.append("Relationships:")
        el_map = {e.get("element_id"): (e.get("exact_text") or e.get("description_or_label") or e.get("element_id")) for e in elements}
        for r in relationships:
            sid = r.get("source_id")
            tid = r.get("target_id")
            src_lbl = f"[{sid}] {str(el_map.get(sid, sid)).replace(chr(10), ' ')[:55]}" if sid else "None"
            tgt_lbl = f"[{tid}] {str(el_map.get(tid, tid)).replace(chr(10), ' ')[:55]}" if tid else "None"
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
        seen_raw_eids = set()
        for el in (vr.get("visual_elements") or []):
            raw_eid = str(el.get("element_id") or f"el_{len(kept_els)+1:02d}").strip()
            eid = raw_eid
            if eid in seen_raw_eids:
                suffix = 2
                while f"{raw_eid}_{suffix}" in seen_raw_eids:
                    suffix += 1
                eid = f"{raw_eid}_{suffix}"
                el = dict(el, element_id=eid)
            seen_raw_eids.add(eid)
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
            kept_ids.add(eid)

        # Respect table deduplication policy: drop Gemini table only if local_tables has a non-collapsed table
        has_structured_local_table = any(
            len(t.get("headers") or []) > 1 or len(t.get("rows") or []) > 1
            for t in local_tables
        )
        kept_tables = []
        for t_i, gtbl in enumerate(vr.get("tables") or []):
            if has_structured_local_table:
                excluded_vis_elements.append({
                    "source_element_id": f"p{pg:03d}_{sidecar_id}_tbl_{t_i}",
                    "element_type": "gemini_table",
                    "reason": "deduplicated_against_canonical_local_table",
                })
            else:
                kept_tables.append((t_i, gtbl))

        kept_rels = [
            r for r in (vr.get("relationships") or [])
            if (not kept_ids) or (
                (r.get("source_id") is None or r.get("source_id") in kept_ids)
                and (r.get("target_id") is None or r.get("target_id") in kept_ids)
            )
        ]
        external_table_links = [
            r for r in (vr.get("relationships") or [])
            if kept_ids and (
                (r.get("source_id") in kept_ids and r.get("target_id") and r.get("target_id") not in kept_ids)
                or (r.get("target_id") in kept_ids and r.get("source_id") and r.get("source_id") not in kept_ids)
            )
        ]
        vr_connectors = list(vr.get("connectors") or [])
        vr_sections = list(vr.get("sections") or [])
        vr_alignment = vr.get("alignment_groups") or {}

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
        uncertain_rels = [
            r for r in kept_rels
            if r.get("relationship_type") == "uncertain" or r.get("target_id") is None or r.get("source_id") is None
        ]
        has_unres_conn = any(bool(c.get("unresolved_endpoints")) for c in vr_connectors)
        quality = _page_quality_metadata(
            page_record,
            uncertain_override=bool(uncertains or uncertain_rels or has_unres_conn),
            extra_flags=uncertains,
        )

        bboxes = []
        if vr.get("crop_bbox_px"):
            bboxes.append({"crop_bbox_px": vr["crop_bbox_px"], "coord_system": vr.get("page_coordinate_system")})
        for el in kept_els:
            bb_entry = {
                "element_id": el.get("element_id"),
                "element_type": el.get("element_type"),
                "container_id": el.get("container_id"),
                "spatial_relationship": el.get("spatial_relationship"),
            }
            if el.get("bbox_px") is not None:
                bb_entry["bbox_px"] = el["bbox_px"]
            if el.get("bbox_normalized") is not None or el.get("bounding_box") is not None:
                bb_entry["bbox_normalized"] = el.get("bbox_normalized") or el.get("bounding_box")
            if el.get("width_px") is not None:
                bb_entry["width_px"] = el["width_px"]
            if el.get("height_px") is not None:
                bb_entry["height_px"] = el["height_px"]
            if el.get("relative_position_section") is not None:
                bb_entry["relative_position_section"] = el["relative_position_section"]
            if el.get("visual_properties") is not None:
                bb_entry["visual_properties"] = el["visual_properties"]
            bboxes.append(bb_entry)

        # Skip emitting a content-free visual stub when all visual elements/tables were deduplicated
        if not kept_els and not kept_tables and not attached_axes and not uncertains:
            continue

        # If a structured KPI hierarchy is present, emit coherent KPI overview + per-KPI chunks
        kpi_struct = vr.get("kpi_structure")
        if isinstance(kpi_struct, dict) and kpi_struct.get("kpis"):
            el_by_id = {e.get("element_id"): e for e in kept_els}
            bb_by_id = {b.get("element_id"): b for b in bboxes if b.get("element_id")}
            page_refs = source_refs.get("page_references") or kpi_struct.get("page_references")
            mh = kpi_struct.get("main_heading") or {}
            so = kpi_struct.get("strategic_objective") or {}

            # 1. Overview / Strategic Objective chunk
            ov_ids = []
            if mh.get("element_id"):
                ov_ids.append(mh["element_id"])
            if (kpi_struct.get("intro_paragraph") or {}).get("element_id"):
                ov_ids.append(kpi_struct["intro_paragraph"]["element_id"])
            if so.get("element_id"):
                ov_ids.extend(so.get("icon_element_ids") or [])
                ov_ids.append(so["element_id"])
                if so.get("description_element_id"):
                    ov_ids.append(so["description_element_id"])
            for col in (kpi_struct.get("intro_columns") or []):
                if col.get("element_id"):
                    ov_ids.append(col["element_id"])
            for fn in (kpi_struct.get("source_attributions") or []):
                if fn.get("element_id"):
                    ov_ids.append(fn["element_id"])

            ov_id_set = set(ov_ids)
            ov_els = [el_by_id[eid] for eid in ov_ids if eid in el_by_id]
            ov_rels = [r for r in kept_rels if r.get("source_id") in ov_id_set and r.get("target_id") in ov_id_set]
            ov_lines = []
            if mh.get("text"):
                ov_lines.append(f"Visual Title: {mh['text']}")
            if isinstance(page_refs, dict) and page_refs.get("pdf_page_position") is not None:
                ov_lines.append(
                    f"Page References: PDF page position {page_refs['pdf_page_position']}, "
                    f"Printed page number {page_refs.get('printed_page_number')}"
                )
            if (kpi_struct.get("intro_paragraph") or {}).get("text"):
                ov_lines.append(f"Introduction: {kpi_struct['intro_paragraph']['text']}")
            if so.get("title"):
                ov_lines.append(f"Strategic Objective: {so['title']}")
                if so.get("description"):
                    ov_lines.append(f"Objective Description: {so['description']}")
            for idx_c, col in enumerate(kpi_struct.get("intro_columns") or [], 1):
                if col.get("text"):
                    ov_lines.append(f"Intro Column {idx_c}: {col['text']}")
            for fn in (kpi_struct.get("source_attributions") or []):
                if fn.get("text"):
                    ov_lines.append(f"Source Attribution: {fn['text']}")
            ov_txt = "\n".join(ov_lines)
            ov_bboxes = [bb_by_id[eid] for eid in ov_ids if eid in bb_by_id]
            ov_src_ids = [f"p{pg:03d}_{sidecar_id}_{eid}" for eid in ov_ids]
            ov_sec_path = [x for x in (mh.get("text"), so.get("title")) if x]
            chunks.append({
                "chunk_id": "chk_" + make_deterministic_id(CHUNKING_VERSION, doc_id, pg, "visual", parent_id, "kpi_overview"),
                "parent_id": parent_id,
                "document_id": doc_id,
                "content_type": "visual",
                "chunk_type": "kpi_overview",
                "content": ov_txt,
                "wordpiece_count": count_wordpieces(ov_txt),
                "section_title": mh.get("text") or vis_title or section_title,
                "section_path": ov_sec_path or list(section_path),
                "page_numbers": [pg],
                "source_element_ids": ov_src_ids,
                "source_references": source_refs,
                "bounding_boxes": ov_bboxes,
                "relationships": {
                    "region_id": reg_id,
                    "visual_edges": ov_rels,
                    "kpi_hierarchy": ov_sec_path,
                },
                "quality_status": _page_quality_metadata(page_record),
                "extraction_provenance": ext_prov,
                "chunking_version": CHUNKING_VERSION,
            })

            # 2. One coherent chunk per KPI
            for k_idx, kpi in enumerate(kpi_struct["kpis"], 1):
                k_ids = list(kpi.get("element_ids") or [])
                k_id_set = set(k_ids)
                k_rels = [
                    r for r in kept_rels
                    if r.get("source_id") in k_id_set and r.get("target_id") in k_id_set
                ]
                parent_links = [
                    r for r in kept_rels
                    if r.get("target_id") in k_id_set and r.get("source_id") not in k_id_set
                ]
                k_discs = list(kpi.get("discrepancies") or [])
                k_lines = []
                hier_path = [x for x in (mh.get("text"), so.get("title"), kpi.get("title")) if x]
                if hier_path:
                    k_lines.append("KPI Hierarchy: " + " -> ".join(hier_path))
                if isinstance(page_refs, dict) and page_refs.get("pdf_page_position") is not None:
                    k_lines.append(
                        f"Page References: PDF page position {page_refs['pdf_page_position']}, "
                        f"Printed page number {page_refs.get('printed_page_number')}"
                    )
                if kpi.get("definition"):
                    k_lines.append(f"Definition: {kpi['definition']}")
                if kpi.get("metric_label"):
                    k_lines.append(f"Metric Label: {kpi['metric_label']}")
                for kv in (kpi.get("values") or []):
                    k_lines.append(f"Value ({kv.get('period')}): {kv.get('value')}")
                if kpi.get("explanation"):
                    k_lines.append(f"Explanation: {kpi['explanation']}")
                for disc in k_discs:
                    k_lines.append(
                        f"Recorded Discrepancy ({disc.get('period')}): Chart ({disc.get('chart_element_id')}) "
                        f"displays {disc.get('chart_value')}; Explanatory text ({disc.get('prose_element_id')}) "
                        f"states {disc.get('prose_value')}. Both original values preserved."
                    )
                for fn in (kpi_struct.get("source_attributions") or []):
                    ftxt = str(fn.get("text") or "").strip()
                    if ftxt:
                        if ftxt.lower().startswith("source:"):
                            k_lines.append(ftxt)
                        else:
                            k_lines.append(f"Source: {ftxt}")

                k_txt = "\n".join(k_lines)
                k_bboxes = [bb_by_id[eid] for eid in k_ids if eid in bb_by_id]
                k_src_ids = [f"p{pg:03d}_{sidecar_id}_{eid}" for eid in k_ids]
                k_quality = _page_quality_metadata(
                    page_record,
                    uncertain_override=bool(k_discs),
                    extra_flags=[
                        f"Numerical discrepancy ({d['period']}): chart={d['chart_value']} vs prose={d['prose_value']}"
                        for d in k_discs
                    ],
                )
                chunks.append({
                    "chunk_id": "chk_" + make_deterministic_id(CHUNKING_VERSION, doc_id, pg, "visual", parent_id, f"kpi_{k_idx:02d}"),
                    "parent_id": parent_id,
                    "document_id": doc_id,
                    "content_type": "visual",
                    "chunk_type": "kpi_group",
                    "content": k_txt,
                    "wordpiece_count": count_wordpieces(k_txt),
                    "section_title": kpi.get("title") or section_title,
                    "section_path": hier_path,
                    "page_numbers": [pg],
                    "source_element_ids": k_src_ids,
                    "source_references": source_refs,
                    "bounding_boxes": k_bboxes,
                    "relationships": {
                        "region_id": reg_id,
                        "visual_edges": k_rels,
                        "parent_links": parent_links,
                        "kpi_hierarchy": hier_path,
                        "period_values": kpi.get("values") or [],
                        "discrepancies": k_discs,
                    },
                    "quality_status": k_quality,
                    "extraction_provenance": ext_prov,
                    "chunking_version": CHUNKING_VERSION,
                })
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
            s_el_ids = {e.get("element_id") for e in s_els}
            s_conns = [
                c for c in vr_connectors
                if (
                    (isinstance(c.get("source_element_id"), str) and c.get("source_element_id") in s_el_ids)
                    or (isinstance(c.get("target_element_id"), str) and c.get("target_element_id") in s_el_ids)
                    or (isinstance(c.get("source_element_id"), list) and any(x in s_el_ids for x in c["source_element_id"]))
                    or (isinstance(c.get("target_element_id"), list) and any(x in s_el_ids for x in c["target_element_id"]))
                    or total_parts == 1
                )
            ]
            s_secs = vr_sections if total_parts == 1 else [
                sec for sec in vr_sections
                if sec.get("container_id") in s_el_ids or any(cid in s_el_ids for cid in (sec.get("contained_element_ids") or []))
            ]
            txt = _format_visual_group_text(
                s_title,
                vr.get("expected_kind"),
                attached_axes if idx == 1 else None,
                s_els,
                [gt for _, gt in s_tbls],
                s_rels,
                uncertains,
                sections=s_secs,
                connectors=s_conns,
                page_refs=source_refs.get("page_references"),
                timeline_structure=vr.get("timeline_structure") if total_parts == 1 else None,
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
                    "external_links": external_table_links if total_parts == 1 else [],
                    "connectors": s_conns,
                    "sections": s_secs,
                    "alignment_groups": vr_alignment if total_parts == 1 else {},
                    "uncertain_relationships": [r for r in s_rels if r.get("relationship_type") == "uncertain" or r.get("target_id") is None],
                    "part_index": idx,
                    "total_parts": total_parts,
                },
                "quality_status": quality,
                "extraction_provenance": ext_prov,
                "chunking_version": CHUNKING_VERSION,
            })

    return chunks, excluded_vis_elements


def enrich_tables_with_timeline(local_tables, reconstructed_timeline):
    """Populate empty timeline columns on structured tables from verified reconstructed_timeline bars."""
    if not local_tables or not isinstance(reconstructed_timeline, dict):
        return local_tables
    bars = reconstructed_timeline.get("bars") or []
    if not bars:
        return local_tables

    enriched = []
    for tbl in local_tables:
        t_copy = dict(tbl)
        hdrs = list(t_copy.get("headers") or [])
        rows = [list(r) for r in (t_copy.get("rows") or [])]
        if hdrs and rows and t_copy.get("timeline_group_header"):
            tl_col = len(hdrs) - 1
            prov = list(t_copy.get("timeline_row_provenance") or [])
            seen_rows = {p.get("row_index") for p in prov if isinstance(p, dict)}
            for bar in bars:
                r_idx = bar.get("row_index")
                sy = bar.get("start_year")
                ey = bar.get("end_year")
                if not isinstance(r_idx, int) or not (0 <= r_idx < len(rows)) or not sy or not ey:
                    continue
                if len(rows[r_idx]) <= tl_col:
                    continue
                row_prefix = " | ".join(str(c).strip() for c in rows[r_idx][:3] if str(c).strip())
                bar_lbl = str(bar.get("matrix_row") or "").strip()
                if bar_lbl and row_prefix and bar_lbl != row_prefix:
                    continue
                if not str(rows[r_idx][tl_col] or "").strip():
                    rows[r_idx][tl_col] = f"{sy}–{ey}"
                if r_idx not in seen_rows:
                    seen_rows.add(r_idx)
                    prov.append({
                        "row_index": r_idx,
                        "matrix_row": row_prefix,
                        "start_year": str(sy),
                        "end_year": str(ey),
                        "legend_category": bar.get("legend_category"),
                        "bounding_box": bar.get("bounding_box"),
                        "verification_status": bar.get("verification_status"),
                    })
            t_copy["rows"] = rows
            if prov:
                t_copy["timeline_row_provenance"] = prov
        enriched.append(t_copy)
    return enriched


def chunk_single_page(page_record, max_text_wordpieces=DEFAULT_MAX_TEXT_WORDPIECES):
    """Route every element of a single canonical page into Text, Table, Visual, or Unknown chunks."""
    doc_id = page_record.get("document_id")
    pg = int(page_record["physical_page_number"])
    content_obj = page_record.get("content") or {}
    blocks = content_obj.get("structured_blocks") or []
    local_tables = enrich_tables_with_timeline(
        content_obj.get("local_tables") or [],
        page_record.get("reconstructed_timeline") or content_obj.get("reconstructed_timeline"),
    )
    vrecs = page_record.get("gemini_reconstructions") or []
    has_verified_vision = len(vrecs) > 0
    has_full_kpi_vision = any(isinstance(v.get("kpi_structure"), dict) and v["kpi_structure"].get("kpis") for v in vrecs)
    multi_col_structs = [
        (v, v["multicolumn_structure"]) for v in vrecs
        if isinstance(v.get("multicolumn_structure"), dict)
        and v["multicolumn_structure"].get("cross_column_continuations")
        and v["multicolumn_structure"].get("sections")
    ]
    has_cross_col_vision = len(multi_col_structs) > 0

    examined_elements = []
    excluded_elements = []
    section_groups = []
    table_sections_by_pos = []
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

        if has_full_kpi_vision and btype in ("heading", "paragraph", "bullet_or_ocr_list"):
            excluded_elements.append({
                "source_element_id": elem_id,
                "element_type": btype,
                "reason": "replaced_by_structured_kpi_visual_reconstruction",
            })
            continue
        if has_cross_col_vision and btype in ("heading", "paragraph", "bullet_or_ocr_list"):
            excluded_elements.append({
                "source_element_id": elem_id,
                "element_type": btype,
                "reason": "replaced_by_column_ordered_visual_reconstruction",
            })
            continue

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
            table_sections_by_pos.append((current_sec_title, list(current_sec_path)))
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
    if has_cross_col_vision:
        text_chunks = []
        vr_mc, mc_struct = multi_col_structs[0]
        mc_sid = vr_mc["sidecar_id"]
        mc_rels = vr_mc.get("relationships") or []
        mc_els_by_id = {e.get("element_id"): e for e in (vr_mc.get("visual_elements") or []) if e.get("element_id")}
        cont_map = {
            c["from_element_id"]: c["to_element_id"]
            for c in (mc_struct.get("cross_column_continuations") or [])
        }
        src_refs_mc, ext_prov_mc = _base_provenance(page_record, [vr_mc])
        q_mc = _page_quality_metadata(page_record)
        for sec in (mc_struct.get("sections") or []):
            h_eid = sec.get("heading_element_id")
            h_txt = sec.get("heading")
            p_items = sec.get("paragraph_elements") or []
            if not p_items:
                continue
            sec_eids = ([h_eid] if h_eid else []) + [p["element_id"] for p in p_items]
            body_parts = []
            skip_eids = set()
            for idx_p, p in enumerate(p_items):
                peid = p["element_id"]
                if peid in skip_eids:
                    continue
                ptxt = str(p.get("text") or "").strip()
                if peid in cont_map:
                    nxt_eid = cont_map[peid]
                    nxt_p = next((x for x in p_items[idx_p + 1 :] if x["element_id"] == nxt_eid), None)
                    if nxt_p:
                        nxt_txt = str(nxt_p.get("text") or "").strip()
                        # Join cross-column split paragraph (if right col has multiple \n\n paragraphs, join the first one)
                        nxt_split = nxt_txt.split("\n\n", 1)
                        ptxt = f"{ptxt} {nxt_split[0]}".strip()
                        if len(nxt_split) > 1:
                            ptxt = f"{ptxt}\n\n{nxt_split[1]}"
                        skip_eids.add(nxt_eid)
                body_parts.append(ptxt)
            full_txt = (f"Section: {h_txt}\n\n## {h_txt}\n\n" if h_txt else "") + "\n\n".join(body_parts)
            sec_id_set = set(sec_eids)
            sec_bboxes = []
            for eid in sec_eids:
                el_obj = mc_els_by_id.get(eid)
                if el_obj:
                    bb_e = {"element_id": eid, "element_type": el_obj.get("element_type")}
                    if el_obj.get("bbox_px") is not None:
                        bb_e["bbox_px"] = el_obj["bbox_px"]
                    if el_obj.get("bbox_normalized") is not None or el_obj.get("bounding_box") is not None:
                        bb_e["bbox_normalized"] = el_obj.get("bbox_normalized") or el_obj.get("bounding_box")
                    sec_bboxes.append(bb_e)
            sec_rels = [r for r in mc_rels if r.get("source_id") in sec_id_set and r.get("target_id") in sec_id_set]
            parent_id = f"{doc_id}_p{pg:03d}_mc_{h_eid or 'sec'}"
            cid = "chk_" + make_deterministic_id(CHUNKING_VERSION, doc_id, pg, "text", parent_id, 1)
            text_chunks.append({
                "chunk_id": cid,
                "parent_id": parent_id,
                "document_id": doc_id,
                "content_type": "text",
                "chunk_type": "text_section",
                "content": full_txt,
                "wordpiece_count": count_wordpieces(full_txt),
                "section_title": h_txt,
                "section_path": [h_txt] if h_txt else [],
                "page_numbers": [pg],
                "source_element_ids": [f"p{pg:03d}_{mc_sid}_{eid}" for eid in sec_eids],
                "source_references": src_refs_mc,
                "bounding_boxes": sec_bboxes,
                "relationships": {
                    "visual_edges": sec_rels,
                    "cross_column_continuations": [
                        c for c in (mc_struct.get("cross_column_continuations") or [])
                        if c["from_element_id"] in sec_id_set and c["to_element_id"] in sec_id_set
                    ],
                    "ocr_corrections": mc_struct.get("ocr_corrections") or [],
                },
                "quality_status": q_mc,
                "extraction_provenance": ext_prov_mc,
                "chunking_version": CHUNKING_VERSION,
            })
    else:
        active_groups = [g for g in section_groups if g["blocks"]]
        text_chunks = chunk_text_groups(page_record, active_groups, max_wordpieces=max_text_wordpieces)

    # Build Table Chunks (Method B)
    table_md_blocks = [b for b in blocks if b.get("block_type") == "table_markdown"]
    table_chunks = []
    table_order_by_cid = {}
    for t_pos, tbl in enumerate(local_tables):
        t_idx = int(tbl.get("table_index", t_pos))
        elem_id = f"p{pg:03d}_tbl_{t_idx:03d}"
        examined_elements.append({"source_element_id": elem_id, "element_type": "local_table"})
        t_sec_title, t_sec_path = (
            table_sections_by_pos[t_pos]
            if t_pos < len(table_sections_by_pos)
            else (current_sec_title, current_sec_path)
        )
        t_blk_idx = (
            int(table_md_blocks[t_pos]["block_index"])
            if t_pos < len(table_md_blocks)
            else 10**6 + t_pos
        )
        t_built = chunk_local_table(page_record, tbl, t_pos, t_sec_title, t_sec_path)
        for tc in t_built:
            table_order_by_cid[tc["chunk_id"]] = t_blk_idx
        table_chunks.extend(t_built)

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

    def _chunk_block_order(ch):
        cid = ch.get("chunk_id")
        if cid in table_order_by_cid:
            return (table_order_by_cid[cid], int((ch.get("relationships") or {}).get("part_index") or 1), str(cid))
        src_ids = ch.get("source_element_ids") or []
        if src_ids:
            m = re.search(r"_blk_(\d+)", str(src_ids[0]))
            if m:
                return (int(m.group(1)), int((ch.get("relationships") or {}).get("part_index") or 1), str(cid))
        return (10**7, int((ch.get("relationships") or {}).get("part_index") or 1), str(cid))

    interleaved_flow = sorted(text_chunks + table_chunks, key=_chunk_block_order)
    all_page_chunks = interleaved_flow + visual_chunks + unknown_chunks
    for r_ord, ch in enumerate(all_page_chunks, 1):
        ch.setdefault("relationships", {})["reading_order_index"] = r_ord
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
            pg_chunks = prev.get("chunks") or []
            pg_examined = prev.get("examined_elements") or []
            pg_excluded = prev.get("excluded_elements") or []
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


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Stage 10 Content-Aware Chunker")
    parser.add_argument("--pages", nargs="+", type=int, default=None, help="Optional subset of pages to regenerate")
    parser.add_argument("--validate", action="store_true", help="Run Stage 10 validation suite")
    args = parser.parse_args()

    summary = run_chunking_pipeline(target_pages=args.pages)
    print("Stage 10 Summary:", json.dumps(summary, indent=2))
    if args.validate:
        from tests.stage_validators import validate_chunking_output

        val = validate_chunking_output()
        print("Stage 10 Validation:", json.dumps(val, indent=2))
        raise SystemExit(0 if val["overall_pass"] else 1)
