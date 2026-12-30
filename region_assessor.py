"""Reusable Region-Level Extraction Quality Assessment (Stage 8A.16).

Identifies page regions from existing extraction metadata (bounding boxes in
visual_items, tables_data, raw_markdown, PyMuPDF native text blocks, and
visual_graph sidecars) without modifying any source files or calling external
APIs. Handles portrait and rotated pages, icon-and-text infographics, bubble
diagrams, flowcharts, charts, KPI panels, and vector-outlined tables.
Preserves meaningful visual compositions as ONE parent region with internal
child_elements, evaluates seven independent quality dimensions per region, and
assigns ACCEPT, GEMINI_REQUIRED, or HUMAN_REVIEW.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re

import pymupdf


PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_PDF_PATH = None
DEFAULT_MANIFEST_PATH = PROJECT_DIR / "data" / "rendered_pages" / "manifest.json"
DEFAULT_EXTRACTED_DIR = PROJECT_DIR / "data" / "extracted_pages"
DEFAULT_VISUAL_DIR = PROJECT_DIR / "data" / "visual_reconstructions"
DEFAULT_OUTPUT_DIR = (
    PROJECT_DIR / "data" / "visual_reconstructions" / "region_assessment"
)
DEFAULT_TEST_PAGES = []


def calculate_sha256(file_path):
    """Calculate SHA-256 hex digest of a file."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def atomic_write_json(data, output_path):
    """Write JSON atomically using a temporary file and os.replace."""
    out_file = Path(output_path)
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


def union_bbox(items, page_width=None, page_height=None):
    """Compute bounding box [x0, y0, x1, y1] enclosing all items without silent clamping."""
    xs0, ys0, xs1, ys1 = [], [], [], []
    for it in items:
        if all(k in it and it[k] is not None for k in ("x0", "y0", "x1", "y1")):
            xs0.append(float(it["x0"]))
            ys0.append(float(it["y0"]))
            xs1.append(float(it["x1"]))
            ys1.append(float(it["y1"]))
    if not xs0:
        return None
    x0, y0, x1, y1 = min(xs0), min(ys0), max(xs1), max(ys1)
    return [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)]


def inspect_pdf_page_geometry(pdf_path, page_num):
    """Read-only PyMuPDF check for native text blocks, images, and vector drawings."""
    if not pdf_path or (isinstance(pdf_path, str) and not pdf_path.strip()):
        return {"pdf_available": False, "text_blocks": [], "image_count": 0, "drawing_count": 0}
    pdf_p = Path(pdf_path)
    if not pdf_p.is_file():
        return {"pdf_available": False, "text_blocks": [], "image_count": 0, "drawing_count": 0}
    with pymupdf.open(pdf_p) as doc:
        if page_num < 1 or page_num > len(doc):
            return {"pdf_available": False, "text_blocks": [], "image_count": 0, "drawing_count": 0}
        page = doc[page_num - 1]
        blocks = page.get_text("blocks")
        return {
            "pdf_available": True,
            "pdf_rect": [round(page.rect.x0, 1), round(page.rect.y0, 1), round(page.rect.x1, 1), round(page.rect.y1, 1)],
            "text_blocks": blocks,
            "text_block_count": len(blocks),
            "image_count": len(page.get_images()),
            "drawing_count": len(page.get_drawings()),
        }


def _is_chart_or_axis_token(text):
    """Heuristic check for chart axis ticks, years, series labels, or figure captions."""
    t = (text or "").strip()
    if re.match(r"^(Figure|Chart|Diagram|Graph)\s+\d+", t, re.I):
        return True
    if re.match(r"^-?\d{1,3}(,\d{3})*(\.\d+)?$", t):
        return True
    if re.match(r"^\d{4}-\d{2}$", t):
        return True
    if re.match(r"^(Assets|Liabilities|Net\s+balance|Total|Revenue|Expenses|Profit|Loss)\b", t, re.I):
        return True
    return False


def _detect_markdown_column_break_defect(raw_markdown):
    """Detect mid-sentence interruption in raw_markdown (e.g. KPI heading injected between columns)."""
    lines = [ln.strip() for ln in (raw_markdown or "").splitlines() if ln.strip()]
    for idx in range(len(lines) - 2):
        cur = lines[idx]
        nxt = lines[idx + 1]
        if (
            len(cur) > 80
            and cur[-1].isalpha()
            and not cur.endswith((".", "!", "?", ":"))
            and len(nxt) < 60
            and (nxt.startswith("KPI:") or nxt.istitle() or "£" in nxt)
        ):
            return f"Mid-sentence interruption in raw_markdown after '{cur[-45:]}' by '{nxt}'."
    return None


def _classify_figure_region_type(figure_items, page_data):
    """Classify a Figure/Diagram band into chart, bubble_diagram, or flowchart when evidence supports it."""
    vdm = page_data.get("visual_diagram_metadata") or {}
    texts = [(it.get("text") or "").strip() for _, it in figure_items]
    joined = " ".join(texts).lower()

    # Count numeric axis ticks (e.g., 200,000, -50,000, 50%, 0)
    axis_tick_count = sum(
        1 for t in texts if re.match(r"^-?\d{1,3}(,\d{3})*(?:\.\d+)?%?$", t)
    )
    has_circle_token = any(t in ("O", "o", "0") and float(it.get("width") or 0) > 100 for (_, it), t in zip(figure_items, texts))
    node_colors = len(vdm.get("node_color_associations") or [])
    color_markers = int(vdm.get("color_markers_detected") or 0)

    # Flowchart evidence: hierarchy/system/process caption or flowchart_edges, without numeric axis ticks
    if (
        (vdm.get("flowchart_edges") or re.search(r"\b(flowchart|budgeting system|hierarchy|workflow|organogram)\b", joined))
        and axis_tick_count < 3
        and not has_circle_token
    ):
        return "flowchart", "flowchart_node"

    # Bubble diagram evidence: large circle/bubble marker or high color markers + node_color_associations without axis ticks
    if (
        (has_circle_token or ("non-current" in joined and "current" in joined) or "bubble" in joined)
        and color_markers >= 10
        and node_colors >= 1
        and axis_tick_count < 3
    ):
        return "bubble_diagram", "bubble_element"

    return "chart", "chart_token"


def _load_visual_graph_children(page_num, parent_region_id, parent_item_indices, visual_dir):
    """Load internal child elements from an existing visual_graph sidecar when available."""
    vg_path = Path(visual_dir) / f"page_{page_num:03d}_visual_graph.json"
    if not vg_path.exists():
        return []
    vg = json.loads(vg_path.read_text(encoding="utf-8"))
    parent_set = set(parent_item_indices)
    children = []
    c_idx = 1
    for vg_reg in vg.get("regions", []):
        vg_indices = vg_reg.get("item_indices") or []
        if not vg_indices or not set(vg_indices).issubset(parent_set):
            continue
        txt = (vg_reg.get("reconstructed_text") or "").strip()
        val_match = re.match(r"^([£$€]?-?\d[\d,.]*(?:bn|m|k|%)?)\s+(.*)$", txt, re.I)
        extracted_val = val_match.group(1) if val_match else None
        desc = val_match.group(2) if val_match else txt
        children.append(
            {
                "child_id": f"{parent_region_id}_C{c_idx:02d}",
                "child_type": "kpi_card" if extracted_val else "visual_sub_element",
                "bbox": vg_reg.get("bbox"),
                "associated_item_ids": [f"visual_items[{i}]" for i in vg_indices],
                "raw_text": txt,
                "extracted_value": extracted_val,
                "description": desc,
                "relationship": "label_for_value" if extracted_val else "visual_group",
                "source_visual_graph_region_id": vg_reg.get("region_id"),
                "independent_gemini_routing": False,
            }
        )
        c_idx += 1
    return children


def _build_visual_children(parent_region_id, item_pairs, child_type="kpi_element"):
    """Build internal child elements for a visual panel/chart/diagram from its visual_items."""
    children = []
    for c_idx, (idx, it) in enumerate(item_pairs, start=1):
        txt = (it.get("text") or "").strip()
        children.append(
            {
                "child_id": f"{parent_region_id}_C{c_idx:02d}",
                "child_type": child_type,
                "bbox": [round(float(it["x0"]), 1), round(float(it["y0"]), 1), round(float(it["x1"]), 1), round(float(it["y1"]), 1)],
                "associated_item_ids": [f"visual_items[{idx}]"],
                "raw_text": txt,
                "independent_gemini_routing": False,
            }
        )
    return children


def _append_unaccounted_image_placeholders(regions, page_num, page_data, reg_counter, accounted_visual_regions):
    """Consistently emit image_placeholder regions across ALL detection branches."""
    raw_md = page_data.get("raw_markdown") or ""
    total_ph = raw_md.count("<!-- image -->")
    if total_ph <= 0:
        return reg_counter

    unaccounted = max(0, total_ph - accounted_visual_regions)
    if unaccounted > 0:
        regions.append(
            {
                "region_id": f"P{page_num:03d}_R{reg_counter:03d}",
                "page_number": page_num,
                "region_type": "image_placeholder",
                "bbox": None,
                "coordinate_provenance": {
                    "source": "none_available",
                    "checked_sources": ["visual_items", "raw_markdown"],
                    "reason": "Docling '<!-- image -->' placeholder has no bounding box in page JSON.",
                },
                "associated_item_ids": ["raw_markdown:<!-- image -->"],
                "item_count": unaccounted,
                "existing_extraction_method": "Docling_markdown_placeholder",
                "text_preview": f"<!-- image --> (unaccounted placeholders: {unaccounted} of {total_ph})",
                "routing_unit": "INDIVIDUAL_REGION",
                "child_elements": [],
                "metadata": {
                    "total_markdown_image_placeholders": total_ph,
                    "accounted_by_chart_or_infographic": accounted_visual_regions,
                    "unaccounted_placeholders": unaccounted,
                },
            }
        )
        reg_counter += 1
    return reg_counter


def _separate_heading_and_narrative(item_pairs, raw_markdown):
    """Separate a leading short section heading from following narrative items when supported."""
    if not item_pairs:
        return [], []
    sorted_items = sorted(item_pairs, key=lambda p: (p[1].get("y0", 0), p[1].get("x0", 0)))
    first_idx, first_it = sorted_items[0]
    first_txt = (first_it.get("text") or "").strip()

    md_lines = [ln.strip() for ln in (raw_markdown or "").splitlines() if ln.strip()]
    is_md_heading = any(
        ln.lstrip("# ").strip() == first_txt and (ln.startswith("#") or len(ln) < 50)
        for ln in md_lines
    )
    if (
        len(sorted_items) > 1
        and len(first_txt) <= 55
        and not first_txt.endswith((".", ","))
        and (is_md_heading or float(first_it.get("height") or 0) >= 34.0)
    ):
        second_it = sorted_items[1][1]
        if second_it.get("y0", 0) > first_it.get("y1", 0) - 2:
            return [(first_idx, first_it)], sorted_items[1:]
    return [], sorted_items


def identify_regions_from_visual_items(page_num, page_data, md_text, page_width, page_height, visual_dir):
    """Identify layout regions using existing visual_items bounding boxes (portrait & rotated)."""
    vis = page_data.get("visual_items") or []
    rot = int(page_data.get("rotation_applied_deg") or 0)
    vdm = page_data.get("visual_diagram_metadata") or {}
    raw_md = page_data.get("raw_markdown") or ""
    total_ph = raw_md.count("<!-- image -->")

    indexed = list(enumerate(vis))
    regions = []
    assigned = set()
    reg_counter = 1
    accounted_visual_regions = 0

    def add_region(
        region_type,
        item_pairs,
        extraction_method,
        extra_meta=None,
        routing_unit="INDIVIDUAL_REGION",
        child_elements=None,
    ):
        nonlocal reg_counter
        if not item_pairs:
            return None
        indices = [idx for idx, _ in item_pairs]
        assigned.update(indices)
        items = [it for _, it in item_pairs]
        bbox = union_bbox(items, page_width, page_height)
        text_preview = " ".join((it.get("text") or "").strip() for it in items[:12]).strip()
        if len(text_preview) > 220:
            text_preview = text_preview[:217] + "..."
        rid = f"P{page_num:03d}_R{reg_counter:03d}"
        reg = {
            "region_id": rid,
            "page_number": page_num,
            "region_type": region_type,
            "bbox": bbox,
            "coordinate_provenance": {
                "source": "visual_items",
                "checked_sources": ["visual_items"],
                "reason": "Union of RapidOCR visual_items bounding boxes.",
            },
            "associated_item_ids": [f"visual_items[{idx}]" for idx in indices],
            "item_count": len(indices),
            "existing_extraction_method": extraction_method,
            "text_preview": text_preview,
            "routing_unit": routing_unit,
            "child_elements": child_elements if child_elements is not None else [],
            "metadata": extra_meta or {},
        }
        regions.append(reg)
        reg_counter += 1
        return reg

    # 1. Header & Footer detection (rotation/landscape-aware: upright 2200x1700 pages place footer along x0 < 95)
    is_landscape = (rot in (90, 270)) or (page_width > page_height)
    if is_landscape:
        footer_items = [
            (i, it) for i, it in indexed
            if (it.get("x0", 9999) < 95 and (
                "annual report" in (it.get("text") or "").lower()
                or re.match(r"^\d{1,3}$", (it.get("text") or "").strip())
            ))
        ]
        if footer_items:
            add_region("footer", footer_items, "RapidOCR_visual_items", {"rotation_applied_deg": rot})
    else:
        header_items = [(i, it) for i, it in indexed if it.get("y0", 9999) < 85]
        if header_items:
            add_region("header", header_items, "RapidOCR_visual_items")

        footer_y = (page_height or 2200) - 120
        footer_items = [(i, it) for i, it in indexed if i not in assigned and it.get("y0", 0) > footer_y]
        if footer_items:
            add_region("footer", footer_items, "RapidOCR_visual_items")

    remaining = [(i, it) for i, it in indexed if i not in assigned]
    if not remaining:
        _append_unaccounted_image_placeholders(regions, page_num, page_data, reg_counter, 0)
        return regions

    # Case 2R: Rotated / landscape chart / diagram pages (do not apply portrait y0 < 530 assumptions)
    if is_landscape and (vdm.get("diagram_type") == "chart_or_bubble_diagram" or total_ph >= 1):
        sorted_rem = sorted(remaining, key=lambda p: (p[1].get("x0", 0), p[1].get("y0", 0)))
        # Optional rotated page title strip along x0 < 160
        title_items = [
            (i, it) for i, it in sorted_rem
            if it.get("x0", 9999) < 160 and len((it.get("text") or "").strip()) > 3
        ]
        if title_items:
            add_region("heading", title_items, "RapidOCR_visual_items", {"rotation_applied_deg": rot})
        chart_items = [(i, it) for i, it in sorted_rem if i not in assigned]
        if chart_items:
            next_rid = f"P{page_num:03d}_R{reg_counter:03d}"
            children = _load_visual_graph_children(
                page_num, next_rid, [i for i, _ in chart_items], visual_dir
            )
            if not children:
                children = _build_visual_children(next_rid, chart_items, child_type="chart_token")
            add_region(
                "chart",
                chart_items,
                "RapidOCR_visual_items+RotatedVisualRecovery",
                extra_meta={
                    "rotation_applied_deg": rot,
                    "parent_policy": "Keep rotated chart composition as ONE Gemini parent region.",
                    "child_count": len(children),
                },
                routing_unit="PARENT_SINGLE_GEMINI_CALL",
                child_elements=children,
            )
            accounted_visual_regions += 1
        _append_unaccounted_image_placeholders(
            regions, page_num, page_data, reg_counter, accounted_visual_regions
        )
        return regions

    fig_starts = [
        it.get("y0")
        for _, it in remaining
        if re.match(r"^(Figure|Chart|Diagram|Graph)\s+\d+", (it.get("text") or "").strip(), re.I)
    ]
    kpi_starts = [
        it.get("y0")
        for _, it in remaining
        if (it.get("text") or "").strip().startswith("KPI:")
    ]
    at_a_glance = any("at a glance" in (it.get("text") or "").lower() for _, it in remaining)

    # Icon-and-text infographic signal (e.g., multiple embedded icons/images paired with text groups)
    is_icon_group_infographic = (
        total_ph >= 3
        and not fig_starts
        and not kpi_starts
        and int(vdm.get("color_markers_detected") or 0) >= 6
        and (page_data.get("table_count") or 0) == 0
    )

    # Case 2A: Infographic (KPI building OR icon-to-group infographic)
    if at_a_glance or is_icon_group_infographic or (
        vdm.get("diagram_type") == "chart_or_bubble_diagram"
        and not fig_starts
        and not kpi_starts
        and len(remaining) >= 15
        and sum(1 for _, it in remaining if len((it.get("text") or "").strip()) <= 35) / len(remaining) > 0.75
    ):
        head_y_limit = 200 if is_icon_group_infographic else min(int(page_height * 0.16), 340)
        head_items = [(i, it) for i, it in remaining if it.get("y0", 9999) < head_y_limit and len((it.get("text") or "").strip()) <= 60]
        if head_items:
            add_region("heading", head_items, "RapidOCR_visual_items")
        info_items = [(i, it) for i, it in remaining if i not in assigned]
        if info_items:
            next_rid = f"P{page_num:03d}_R{reg_counter:03d}"
            children = _load_visual_graph_children(
                page_num, next_rid, [i for i, _ in info_items], visual_dir
            )
            if not children:
                children = _build_visual_children(next_rid, info_items, child_type="infographic_element")
            add_region(
                "infographic",
                info_items,
                "RapidOCR_visual_items+TargetedVisualRecovery",
                extra_meta={
                    "parent_policy": "Keep complete infographic as ONE Gemini parent region.",
                    "icon_group_infographic": is_icon_group_infographic,
                    "child_count": len(children),
                },
                routing_unit="PARENT_SINGLE_GEMINI_CALL",
                child_elements=children,
            )
            accounted_visual_regions += total_ph if is_icon_group_infographic else 1
        _append_unaccounted_image_placeholders(
            regions, page_num, page_data, reg_counter, accounted_visual_regions
        )
        return regions

    # Case 2B: Figure / Chart / Bubble Diagram / Flowchart band embedded in narrative
    if fig_starts:
        chart_y_start = min(fig_starts) - 5
        sorted_rem = sorted(remaining, key=lambda p: (p[1].get("y0", 0), p[1].get("x0", 0)))
        above_chart = [(i, it) for i, it in sorted_rem if it.get("y0", 0) < chart_y_start]
        if above_chart:
            h_items, n_items = _separate_heading_and_narrative(above_chart, raw_md)
            if h_items:
                add_region("heading", h_items, "Docling+RapidOCR")
            if n_items:
                add_region("narrative", n_items, "Docling+RapidOCR")

        chart_items = []
        below_chart = []
        in_below = False
        for i, it in sorted_rem:
            if it.get("y0", 0) < chart_y_start:
                continue
            txt = (it.get("text") or "").strip()
            width = float(it.get("width") or 0)
            y0 = float(it.get("y0") or 0)
            if not in_below and y0 > chart_y_start + 550 and not _is_chart_or_axis_token(txt) and (
                len(txt) > 35 or (width > 180 and re.match(r"^[A-Z][a-z]+", txt))
            ):
                # Avoid splitting chart node labels inside a diagram (e.g. short labels)
                if len(txt) > 45 or width > 320 or y0 > chart_y_start + 750:
                    in_below = True
            if in_below:
                below_chart.append((i, it))
            else:
                chart_items.append((i, it))

        if chart_items:
            next_rid = f"P{page_num:03d}_R{reg_counter:03d}"
            reg_type, child_type = _classify_figure_region_type(chart_items, page_data)
            children = _build_visual_children(next_rid, chart_items, child_type=child_type)
            add_region(
                reg_type,
                chart_items,
                "RapidOCR_visual_items+TargetedVisualRecovery",
                extra_meta={
                    "has_rotated_tokens": any(it.get("rotated_token_reocr") for _, it in chart_items),
                    "parent_policy": f"Keep complete {reg_type} as ONE Gemini parent region.",
                    "child_count": len(children),
                },
                routing_unit="PARENT_SINGLE_GEMINI_CALL",
                child_elements=children,
            )
            accounted_visual_regions += 1

        if below_chart:
            h_items, n_items = _separate_heading_and_narrative(below_chart, raw_md)
            if h_items:
                add_region("heading", h_items, "Docling+RapidOCR")
            if n_items:
                add_region("narrative", n_items, "Docling+RapidOCR")

        _append_unaccounted_image_placeholders(
            regions, page_num, page_data, reg_counter, accounted_visual_regions
        )
        return regions

    # Case 2C: Narrative + KPI panel
    if kpi_starts:
        kpi_y_start = min(kpi_starts) - 25
        top_heading = [(i, it) for i, it in remaining if it.get("y0", 0) < 330]
        if top_heading:
            add_region("heading_and_subtitle", top_heading, "Docling+RapidOCR")

        narrative_items = [
            (i, it) for i, it in remaining if i not in assigned and it.get("y0", 0) < kpi_y_start
        ]
        if narrative_items:
            xs = [float(it.get("x0") or 0) for _, it in narrative_items]
            is_two_col = any(x < 400 for x in xs) and any(x > 800 for x in xs)
            add_region(
                "narrative",
                narrative_items,
                "Docling+RapidOCR",
                {"layout": "two_column" if is_two_col else "single_column"},
            )

        kpi_items = [(i, it) for i, it in remaining if i not in assigned]
        if kpi_items:
            next_rid = f"P{page_num:03d}_R{reg_counter:03d}"
            children = _build_visual_children(next_rid, kpi_items, child_type="kpi_element")
            add_region(
                "kpi_panel",
                kpi_items,
                "RapidOCR_visual_items+TargetedVisualRecovery",
                extra_meta={
                    "parent_policy": "Keep complete KPI panel as ONE Gemini parent region.",
                    "child_count": len(children),
                },
                routing_unit="PARENT_SINGLE_GEMINI_CALL",
                child_elements=children,
            )

        _append_unaccounted_image_placeholders(
            regions, page_num, page_data, reg_counter, accounted_visual_regions
        )
        return regions

    # Default fallback
    add_region("mixed_content", remaining, "Docling+RapidOCR")
    _append_unaccounted_image_placeholders(
        regions, page_num, page_data, reg_counter, accounted_visual_regions
    )
    return regions


def identify_regions_without_visual_items(page_num, page_data, pdf_info, page_width, page_height):
    """Identify regions on pages without visual_items, checking PyMuPDF blocks for coords/footers."""
    regions = []
    reg_counter = 1
    raw_md = page_data.get("raw_markdown") or ""
    lines = [ln.strip() for ln in raw_md.splitlines() if ln.strip()]
    pdf_blocks = pdf_info.get("text_blocks") or []

    pdf_rect = pdf_info.get("pdf_rect") or [0.0, 0.0, 612.0, 792.0]
    scale_x = float(page_width) / max(1.0, float(pdf_rect[2] - pdf_rect[0]))
    scale_y = float(page_height) / max(1.0, float(pdf_rect[3] - pdf_rect[1]))

    def recover_bbox_from_pdf_blocks(target_texts):
        if not pdf_blocks:
            return None, {
                "source": "none_available",
                "checked_sources": ["visual_items", "tables_data.bbox", "pymupdf.get_text('blocks')"],
                "reason": (
                    f"visual_items is empty, tables_data bbox is null, and PyMuPDF found 0 native text blocks "
                    f"({pdf_info.get('drawing_count', 0)} vector drawings; vector-outlined PDF)."
                ),
            }
        matched = []
        joined = " ".join(target_texts).lower()
        for blk in pdf_blocks:
            btxt = (blk[4] or "").strip().lower()
            if btxt and (btxt in joined or any(t.lower()[:25] in btxt for t in target_texts if len(t) >= 8)):
                matched.append({
                    "x0": blk[0] * scale_x,
                    "y0": blk[1] * scale_y,
                    "x1": blk[2] * scale_x,
                    "y1": blk[3] * scale_y,
                })
        if matched:
            return union_bbox(matched, page_width, page_height), {
                "source": "pymupdf_text_blocks",
                "checked_sources": ["visual_items", "pymupdf.get_text('blocks')"],
                "reason": "Recovered from native PDF text block geometry.",
            }
        return None, {
            "source": "none_available",
            "checked_sources": ["visual_items", "pymupdf.get_text('blocks')"],
            "reason": "No matching PyMuPDF text block found for this region.",
        }

    if pdf_blocks:
        top_lim = pdf_rect[3] * 0.06
        bot_lim = pdf_rect[3] * 0.94
        hdr_blks = [b for b in pdf_blocks if b[1] < top_lim and (b[4] or "").strip()]
        ftr_blks = [b for b in pdf_blocks if b[3] > bot_lim and (b[4] or "").strip()]
        if hdr_blks:
            bbox = union_bbox(
                [{"x0": b[0]*scale_x, "y0": b[1]*scale_y, "x1": b[2]*scale_x, "y1": b[3]*scale_y} for b in hdr_blks],
                page_width, page_height,
            )
            regions.append({
                "region_id": f"P{page_num:03d}_R{reg_counter:03d}",
                "page_number": page_num,
                "region_type": "header",
                "bbox": bbox,
                "coordinate_provenance": {"source": "pymupdf_text_blocks", "checked_sources": ["pymupdf.get_text('blocks')"]},
                "associated_item_ids": ["pymupdf_header_blocks"],
                "item_count": len(hdr_blks),
                "existing_extraction_method": "PyMuPDF_native_text",
                "text_preview": " ".join((b[4] or "").strip() for b in hdr_blks)[:220],
                "routing_unit": "INDIVIDUAL_REGION",
                "child_elements": [],
                "metadata": {},
            })
            reg_counter += 1
        if ftr_blks:
            bbox = union_bbox(
                [{"x0": b[0]*scale_x, "y0": b[1]*scale_y, "x1": b[2]*scale_x, "y1": b[3]*scale_y} for b in ftr_blks],
                page_width, page_height,
            )
            regions.append({
                "region_id": f"P{page_num:03d}_R{reg_counter:03d}",
                "page_number": page_num,
                "region_type": "footer",
                "bbox": bbox,
                "coordinate_provenance": {"source": "pymupdf_text_blocks", "checked_sources": ["pymupdf.get_text('blocks')"]},
                "associated_item_ids": ["pymupdf_footer_blocks"],
                "item_count": len(ftr_blks),
                "existing_extraction_method": "PyMuPDF_native_text",
                "text_preview": " ".join((b[4] or "").strip() for b in ftr_blks)[:220],
                "routing_unit": "INDIVIDUAL_REGION",
                "child_elements": [],
                "metadata": {},
            })
            reg_counter += 1

    heading_lines, footnote_lines, narrative_lines = [], [], []
    seen_table = False
    for idx, ln in enumerate(lines):
        if ln.startswith("|") or ln == "<!-- image -->":
            if ln.startswith("|"):
                seen_table = True
            continue
        if ln.startswith("## ") or (not seen_table and idx < 3):
            heading_lines.append((idx, ln))
        elif re.match(r"^\d{1,3}\s+[A-Z]", ln) or "restated" in ln.lower() or "note " in ln.lower():
            footnote_lines.append((idx, ln))
        else:
            narrative_lines.append((idx, ln))

    if heading_lines:
        bbox, prov = recover_bbox_from_pdf_blocks([t for _, t in heading_lines])
        regions.append({
            "region_id": f"P{page_num:03d}_R{reg_counter:03d}",
            "page_number": page_num,
            "region_type": "heading",
            "bbox": bbox,
            "coordinate_provenance": prov,
            "associated_item_ids": [f"raw_markdown_line[{i}]" for i, _ in heading_lines],
            "item_count": len(heading_lines),
            "existing_extraction_method": "Docling",
            "text_preview": " ".join(t for _, t in heading_lines)[:220],
            "routing_unit": "INDIVIDUAL_REGION",
            "child_elements": [],
            "metadata": {},
        })
        reg_counter += 1

    for t_idx, tbl in enumerate(page_data.get("tables_data") or []):
        tbl_bbox = tbl.get("bbox")
        if tbl_bbox is not None:
            prov = {
                "source": "docling_table_prov",
                "checked_sources": ["tables_data.bbox"],
                "cell_bboxes_count": tbl.get("cell_bboxes_count", 0),
            }
        else:
            tbl_bbox, prov = recover_bbox_from_pdf_blocks([str(tbl.get("headers") or "")])
        regions.append({
            "region_id": f"P{page_num:03d}_R{reg_counter:03d}",
            "page_number": page_num,
            "region_type": "table",
            "bbox": tbl_bbox,
            "coordinate_provenance": prov,
            "associated_item_ids": [f"tables_data[{t_idx}]"],
            "item_count": len(tbl.get("rows") or []),
            "existing_extraction_method": "Docling_TableFormer",
            "text_preview": f"Table {t_idx}: {len(tbl.get('rows') or [])} rows, headers={tbl.get('headers')}",
            "routing_unit": "INDIVIDUAL_REGION",
            "child_elements": [],
            "metadata": {
                "table_index": tbl.get("table_index", t_idx),
                "cell_bboxes_count": tbl.get("cell_bboxes_count", 0),
            },
        })
        reg_counter += 1

    if narrative_lines:
        bbox, prov = recover_bbox_from_pdf_blocks([t for _, t in narrative_lines])
        regions.append({
            "region_id": f"P{page_num:03d}_R{reg_counter:03d}",
            "page_number": page_num,
            "region_type": "narrative",
            "bbox": bbox,
            "coordinate_provenance": prov,
            "associated_item_ids": [f"raw_markdown_line[{i}]" for i, _ in narrative_lines],
            "item_count": len(narrative_lines),
            "existing_extraction_method": "Docling",
            "text_preview": " ".join(t for _, t in narrative_lines)[:220],
            "routing_unit": "INDIVIDUAL_REGION",
            "child_elements": [],
            "metadata": {},
        })
        reg_counter += 1

    if footnote_lines:
        bbox, prov = recover_bbox_from_pdf_blocks([t for _, t in footnote_lines])
        regions.append({
            "region_id": f"P{page_num:03d}_R{reg_counter:03d}",
            "page_number": page_num,
            "region_type": "footnote",
            "bbox": bbox,
            "coordinate_provenance": prov,
            "associated_item_ids": [f"raw_markdown_line[{i}]" for i, _ in footnote_lines],
            "item_count": len(footnote_lines),
            "existing_extraction_method": "Docling",
            "text_preview": " ".join(t for _, t in footnote_lines)[:220],
            "routing_unit": "INDIVIDUAL_REGION",
            "child_elements": [],
            "metadata": {},
        })
        reg_counter += 1

    reg_counter = _append_unaccounted_image_placeholders(regions, page_num, page_data, reg_counter, 0)
    return regions


VISUAL_REGION_TYPES = {"infographic", "kpi_panel", "chart", "bubble_diagram", "flowchart"}


def assess_region(region, page_data):
    """Independently evaluate 7 quality dimensions and assign ACCEPT, GEMINI_REQUIRED, or HUMAN_REVIEW."""
    rtype = region["region_type"]
    raw_md = page_data.get("raw_markdown") or ""
    vis = page_data.get("visual_items") or []
    vdm = page_data.get("visual_diagram_metadata") or {}
    fin_flags = page_data.get("flagged_financial_values") or []
    q_ocr = page_data.get("questionable_ocr_cells") or []
    nv_rows = page_data.get("not_verifiable_rows") or []

    scores = []
    items_for_region = []
    for ref in region["associated_item_ids"]:
        if ref.startswith("visual_items["):
            idx = int(ref.split("[")[1].rstrip("]"))
            if 0 <= idx < len(vis):
                it = vis[idx]
                items_for_region.append(it)
                if it.get("score") is not None:
                    scores.append(float(it["score"]))

    min_score = round(min(scores), 4) if scores else None
    defects = []
    unresolved_issues = []

    low_score_items = [it for it in items_for_region if (it.get("score") or 1.0) < 0.85]
    if low_score_items:
        text_q = "LOW_CONFIDENCE_TOKENS_PRESENT"
        defects.append(f"{len(low_score_items)} token(s) with OCR score < 0.85.")
    elif scores or region["item_count"] > 0:
        text_q = "GOOD"
    else:
        text_q = "UNCERTAIN"

    if rtype in ("chart", "bubble_diagram", "flowchart"):
        garbled = [
            it.get("text")
            for it in items_for_region
            if (
                re.fullmatch(r"\d{2,4}-", (it.get("text") or "").strip())
                or (
                    (it.get("score") is None or float(it.get("score")) < 0.70)
                    and re.fullmatch(r"\d{4}-\s+[A-Za-z]{4,}", (it.get("text") or "").strip())
                )
            )
        ]
        if garbled:
            text_comp = "INCOMPLETE_OR_GARBLED"
            defects.append(f"Garbled/truncated rotated axis tokens observed: {garbled}.")
        else:
            text_comp = "PARTIAL"
    elif rtype == "image_placeholder":
        text_comp = "NON_TEXT_PLACEHOLDER"
        unresolved_issues.append(
            "Placeholder '<!-- image -->' has no bounding box or OCR text; cannot determine decorative vs informative without visual inspection."
        )
    else:
        text_comp = "GOOD"

    col_break_msg = _detect_markdown_column_break_defect(raw_md)
    if rtype == "narrative" and region["metadata"].get("layout") == "two_column" and col_break_msg:
        ro_q = "DEFECTIVE"
        defects.append(col_break_msg)
    elif rtype in VISUAL_REGION_TYPES:
        ro_q = "DISCONNECTED_VISUAL_ORDER"
        defects.append("Flat Markdown/OCR order does not preserve visual grouping across panels/axes/nodes.")
    else:
        ro_q = "GOOD"

    if rtype == "table":
        t_idx = region["metadata"].get("table_index", 0)
        t_fin = [f for f in fin_flags if isinstance(f, dict) and f.get("table_index") == t_idx]
        t_qocr = [q for q in q_ocr if isinstance(q, dict) and q.get("table_index", t_idx) == t_idx] if isinstance(q_ocr, list) else []
        t_nv = [n for n in nv_rows if isinstance(n, dict) and n.get("table_index", t_idx) == t_idx] if isinstance(nv_rows, list) else []
        if t_fin or t_qocr or t_nv:
            table_q = "FLAGS_DETECTED"
            num_q = "VERIFICATION_FAILURE_OR_QUESTIONABLE"
            for f in t_fin:
                defects.append(
                    f"Financial verification flag row {f.get('row_index')} ({f.get('row_label')}): "
                    f"raw={f.get('raw_ocr_value')}, expected_sum={f.get('expected_sum')} ({f.get('status')})."
                )
            if t_qocr:
                defects.append(f"{len(t_qocr)} questionable OCR cell(s) flagged.")
            if t_nv:
                defects.append(f"{len(t_nv)} non-verifiable row(s) flagged.")
        else:
            table_q = "GOOD"
            num_q = "GOOD"
    elif rtype in VISUAL_REGION_TYPES:
        table_q = "NOT_APPLICABLE"
        num_q = "DETACHED_FROM_CONTEXT" if rtype in ("infographic", "kpi_panel") else "UNRECOVERED_SERIES_VALUES"
        if rtype in ("chart", "bubble_diagram", "flowchart"):
            defects.append(
                f"Visual values/connections not recoverable from OCR alone ({vdm.get('chart_values_status', 'UNRESOLVED')})."
            )
    else:
        table_q = "NOT_APPLICABLE"
        num_q = "GOOD"

    if rtype in VISUAL_REGION_TYPES:
        vis_rel_q = "INCOMPLETE"
        layout_q = "REQUIRES_VISUAL_INTERPRETATION"
        defects.append("Visual relationships (label-to-value, icon-to-group, legend-to-series, or node-to-edge) are not reconstructed reliably by OCR alone.")
    elif rtype == "image_placeholder":
        vis_rel_q = "UNCERTAIN"
        layout_q = "UNCERTAIN"
    elif ro_q == "DEFECTIVE":
        vis_rel_q = "PARTIAL"
        layout_q = "TWO_COLUMN_FLOW_BROKEN"
    else:
        vis_rel_q = "NOT_REQUIRED"
        layout_q = "GOOD"

    if region["bbox"] is None and rtype != "image_placeholder":
        unresolved_issues.append(region["coordinate_provenance"]["reason"])

    # Explicit defect-aware decision rule (no region with unresolved meaningful defects receives ACCEPT)
    if rtype == "table" and (table_q == "FLAGS_DETECTED" or num_q != "GOOD"):
        decision = "HUMAN_REVIEW"
        rationale = (
            "Dense financial table has flagged numeric/verification error(s) "
            "(e.g., VERIFICATION_FAILED subtotal mismatch or questionable OCR cells). Requires human verification."
        )
    elif rtype in VISUAL_REGION_TYPES:
        decision = "GEMINI_REQUIRED"
        rationale = (
            f"Parent {rtype} region kept intact for a single Gemini call; OCR alone loses shared "
            "visual context (label-to-value, icon-to-group, chart axes, legend, or flowchart edges)."
        )
    elif ro_q == "DEFECTIVE":
        decision = "GEMINI_REQUIRED"
        rationale = (
            "Two-column narrative reading order is broken by mid-sentence injection of another region's heading in raw_markdown."
        )
    elif rtype == "image_placeholder":
        decision = "HUMAN_REVIEW"
        rationale = (
            "Unaccounted image placeholder lacks bounding box and visual classification in local JSON; "
            "cannot mark ACCEPT without confirming whether it is decorative."
        )
    elif defects:
        decision = "HUMAN_REVIEW"
        rationale = (
            f"Region has unresolved extraction defect(s) ({'; '.join(defects)}); held for HUMAN_REVIEW rather than false ACCEPT."
        )
    else:
        decision = "ACCEPT"
        rationale = (
            "Text, reading order, and numeric extraction are intact with no visual-relationship "
            "dependencies or verification flags."
        )

    return {
        **region,
        "quality_signals": {
            "min_ocr_score": min_score,
            "text_extraction_quality": text_q,
            "text_completeness": text_comp,
            "reading_order_quality": ro_q,
            "table_structure_quality": table_q,
            "numeric_extraction_quality": num_q,
            "visual_relationship_completeness": vis_rel_q,
            "layout_and_spatial_interpretation": layout_q,
        },
        "identified_defects": defects,
        "unresolved_issues": unresolved_issues,
        "decision": decision,
        "decision_rationale": rationale,
    }


def assess_page(page_num, manifest_map, extracted_dir, output_dir, pdf_path=DEFAULT_PDF_PATH, visual_dir=DEFAULT_VISUAL_DIR):
    """Run region identification and quality assessment for a single page."""
    json_path = Path(extracted_dir) / f"page_{page_num:03d}.json"
    md_path = Path(extracted_dir) / f"page_{page_num:03d}.md"
    page_data = json.loads(json_path.read_text(encoding="utf-8"))
    md_text = md_path.read_text(encoding="utf-8") if md_path.exists() else ""

    man_entry = manifest_map.get(page_num, {})
    canon_dims = page_data.get("canonical_dimensions") or {}
    page_width = canon_dims.get("width") or man_entry.get("width", 1700)
    page_height = canon_dims.get("height") or man_entry.get("height", 2200)
    pdf_info = inspect_pdf_page_geometry(pdf_path, page_num)

    page_unresolved = []
    if page_data.get("visual_items"):
        raw_regions = identify_regions_from_visual_items(
            page_num, page_data, md_text, page_width, page_height, visual_dir
        )
    else:
        raw_regions = identify_regions_without_visual_items(
            page_num, page_data, pdf_info, page_width, page_height
        )
        if not any(r["region_type"] == "footer" for r in raw_regions):
            page_unresolved.append(
                "No running footer recovered: visual_items is empty, raw_markdown has no footer, "
                f"and PyMuPDF found {pdf_info.get('text_block_count', 0)} native text blocks "
                f"({pdf_info.get('drawing_count', 0)} vector drawings)."
            )

    assessed_regions = [assess_region(r, page_data) for r in raw_regions]

    decision_counts = {}
    type_counts = {}
    gemini_parent_calls = 0
    total_child_elements = 0
    for r in assessed_regions:
        decision_counts[r["decision"]] = decision_counts.get(r["decision"], 0) + 1
        type_counts[r["region_type"]] = type_counts.get(r["region_type"], 0) + 1
        if r["decision"] == "GEMINI_REQUIRED":
            gemini_parent_calls += 1
        total_child_elements += len(r.get("child_elements") or [])

    result = {
        "page_number": page_num,
        "assessed_at": datetime.now(timezone.utc).isoformat(),
        "assessment_stage": "Stage 8A.16",
        "source_extraction_status": page_data.get("status"),
        "source_json_path": str(json_path),
        "source_json_sha256": calculate_sha256(json_path),
        "source_image_path": man_entry.get("image_path"),
        "page_dimensions": {"width": page_width, "height": page_height},
        "pdf_geometry_check": {
            "text_block_count": pdf_info.get("text_block_count", 0),
            "image_count": pdf_info.get("image_count", 0),
            "drawing_count": pdf_info.get("drawing_count", 0),
        },
        "total_regions": len(assessed_regions),
        "gemini_parent_calls_needed": gemini_parent_calls,
        "total_child_elements": total_child_elements,
        "decision_counts": decision_counts,
        "region_type_counts": type_counts,
        "page_level_unresolved_issues": page_unresolved,
        "regions": assessed_regions,
    }

    out_path = Path(output_dir) / f"page_{page_num:03d}_regions.json"
    atomic_write_json(result, out_path)
    return result


def assess_in_memory_page(
    page_num,
    page_data,
    pdf_path,
    page_width=None,
    page_height=None,
    image_path=None,
    visual_dir=None,
    min_image_cov=0.10,
):
    """Assess regions for any in-memory canonical/Docling page record without Financial.pdf defaults."""
    md_text = page_data.get("raw_markdown") or ""
    canon_dims = page_data.get("canonical_dimensions") or {}
    pw = int(page_width or canon_dims.get("width") or 1700)
    ph = int(page_height or canon_dims.get("height") or 2200)
    pdf_info = inspect_pdf_page_geometry(pdf_path, page_num)

    if page_data.get("visual_items"):
        raw_regions = identify_regions_from_visual_items(
            page_num, page_data, md_text, pw, ph, visual_dir or Path(".")
        )
    else:
        raw_regions = identify_regions_without_visual_items(
            page_num, page_data, pdf_info, pw, ph
        )

    # Detect embedded raster images/charts on born-digital pages when OCR placeholders didn't fire
    has_visual_or_placeholder = any(
        r.get("region_type") in VISUAL_REGION_TYPES or r.get("region_type") == "image_placeholder"
        for r in raw_regions
    )
    img_count = int(pdf_info.get("image_count") or 0)
    if img_count > 0 and not has_visual_or_placeholder and pdf_path and Path(pdf_path).is_file():
        img_boxes = []
        try:
            with pymupdf.open(str(pdf_path)) as doc:
                if 1 <= page_num <= len(doc):
                    pg = doc[page_num - 1]
                    rect = pg.rect
                    sx = pw / rect.width if rect.width else 1.0
                    sy = ph / rect.height if rect.height else 1.0
                    for im_info in pg.get_image_info(xrefs=False) or []:
                        ib = im_info.get("bbox")
                        if ib and len(ib) == 4:
                            x0, y0, x1, y1 = [float(v) for v in ib]
                            px_box = [round(x0 * sx, 1), round(y0 * sy, 1), round(x1 * sx, 1), round(y1 * sy, 1)]
                            cov = ((px_box[2] - px_box[0]) * (px_box[3] - px_box[1])) / max(1.0, float(pw * ph))
                            if cov >= float(min_image_cov) * 0.5:
                                img_boxes.append((px_box, cov))
        except Exception:
            img_boxes = []

        for idx_b, (px_box, cov) in enumerate(img_boxes, 1):
            raw_regions.append({
                "region_id": f"P{page_num:03d}_IMG{idx_b:02d}",
                "page_number": page_num,
                "region_type": "chart",
                "bbox": px_box,
                "coordinate_provenance": {"source": "pymupdf_image_info", "coverage": round(cov, 4)},
                "associated_item_ids": [],
                "item_count": 1,
                "existing_extraction_method": "PyMuPDF_image_bbox",
                "text_preview": f"Embedded raster visual/chart region ({round(cov * 100, 1)}% page area).",
                "routing_unit": "PARENT_VISUAL_REGION",
                "child_elements": [],
                "metadata": {"image_coverage": round(cov, 4)},
            })

    # Detect collapsed 1x1 colour/legend matrices with heavy vector drawings (e.g. EU settlement matrix)
    tables_list = page_data.get("tables_data") or []
    has_collapsed_matrix = any(
        len(t.get("headers") or []) <= 1 and len(t.get("rows") or []) <= 1 and (t.get("rows") or [])
        for t in tables_list
    )
    if has_collapsed_matrix and int(pdf_info.get("drawing_count") or 0) >= 100 and not any(
        r.get("region_type") in VISUAL_REGION_TYPES for r in raw_regions
    ):
        raw_regions.append({
            "region_id": f"P{page_num:03d}_MATRIX01",
            "page_number": page_num,
            "region_type": "chart",
            "bbox": [0.0, 0.0, float(pw), float(ph)],
            "coordinate_provenance": {"source": "collapsed_matrix_vector_heuristic", "drawing_count": int(pdf_info.get("drawing_count") or 0)},
            "associated_item_ids": [],
            "item_count": 1,
            "existing_extraction_method": "Docling_collapsed_table",
            "text_preview": "Collapsed 1x1 matrix with vector drawings/legend requiring visual reconstruction.",
            "routing_unit": "PARENT_VISUAL_REGION",
            "child_elements": [],
            "metadata": {"collapsed_matrix": True, "drawing_count": int(pdf_info.get("drawing_count") or 0)},
        })

    assessed_regions = [assess_region(r, page_data) for r in raw_regions]
    decision_counts = {}
    gemini_calls = 0
    for r in assessed_regions:
        decision_counts[r["decision"]] = decision_counts.get(r["decision"], 0) + 1
        if r["decision"] == "GEMINI_REQUIRED":
            gemini_calls += 1

    return {
        "page_number": page_num,
        "source_image_path": str(image_path) if image_path else None,
        "page_dimensions": {"width": pw, "height": ph},
        "pdf_geometry_check": {
            "text_block_count": pdf_info.get("text_block_count", 0),
            "image_count": img_count,
            "drawing_count": pdf_info.get("drawing_count", 0),
        },
        "total_regions": len(assessed_regions),
        "gemini_parent_calls_needed": gemini_calls,
        "decision_counts": decision_counts,
        "regions": assessed_regions,
    }


def validate_assessments(results, extracted_dir, expected_pages=None):
    """Validate uniqueness, coordinate bounds, references, rationales, and defect-aware decisions."""
    errors = []
    if expected_pages is not None and sorted(r["page_number"] for r in results) != sorted(expected_pages):
        errors.append(f"Assessed pages {[r['page_number'] for r in results]} do not match expected {expected_pages}.")

    for res in results:
        pg = res["page_number"]
        pw = res["page_dimensions"]["width"]
        ph = res["page_dimensions"]["height"]
        page_data = json.loads(
            (Path(extracted_dir) / f"page_{pg:03d}.json").read_text(encoding="utf-8")
        )
        vis_len = len(page_data.get("visual_items") or [])
        tbl_len = len(page_data.get("tables_data") or [])
        md_lines = [
            ln.strip()
            for ln in (page_data.get("raw_markdown") or "").splitlines()
            if ln.strip()
        ]

        seen_ids = set()
        for reg in res["regions"]:
            rid = reg["region_id"]
            if rid in seen_ids:
                errors.append(f"Duplicate region_id {rid} on page {pg}.")
            seen_ids.add(rid)

            if not reg.get("decision_rationale"):
                errors.append(f"Missing decision_rationale on {rid}.")

            bbox = reg.get("bbox")
            if bbox is not None:
                x0, y0, x1, y1 = bbox
                if not (0 <= x0 < x1 <= pw and 0 <= y0 < y1 <= ph):
                    errors.append(f"Invalid bbox {bbox} on {rid} (bounds {pw}x{ph}).")

            for ref in reg.get("associated_item_ids", []):
                if ref.startswith("visual_items["):
                    idx = int(ref.split("[")[1].rstrip("]"))
                    if not (0 <= idx < vis_len):
                        errors.append(f"Invalid visual_items ref {ref} on {rid}.")
                elif ref.startswith("tables_data["):
                    idx = int(ref.split("[")[1].rstrip("]"))
                    if not (0 <= idx < tbl_len):
                        errors.append(f"Invalid tables_data ref {ref} on {rid}.")
                elif ref.startswith("raw_markdown_line["):
                    idx = int(ref.split("[")[1].rstrip("]"))
                    if not (0 <= idx < len(md_lines)):
                        errors.append(f"Invalid raw_markdown_line ref {ref} on {rid}.")

            for ch in reg.get("child_elements", []):
                if ch.get("independent_gemini_routing") is not False:
                    errors.append(f"Child element {ch.get('child_id')} has independent_gemini_routing != False.")

            if reg["identified_defects"] and reg["decision"] == "ACCEPT":
                errors.append(f"Region {rid} has defects but was marked ACCEPT.")
            if reg["region_type"] == "image_placeholder" and reg["decision"] == "ACCEPT":
                errors.append(f"Unverified image_placeholder {rid} was marked ACCEPT.")

    return errors


def main():
    parser = argparse.ArgumentParser(
        description="Stage 8A.16 Generalised Region-Level Extraction Quality Assessment"
    )
    parser.add_argument(
        "--pages",
        nargs="+",
        type=int,
        default=DEFAULT_TEST_PAGES,
        help="Pages to assess (default: 7 15 20 48 50 98 99 108 143).",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Output directory for Stage 8A.16 region assessment JSONs.",
    )
    args = parser.parse_args()

    manifest = json.loads(DEFAULT_MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest_map = {p["page_number"]: p for p in manifest.get("pages", [])}

    results = [
        assess_page(pg, manifest_map, DEFAULT_EXTRACTED_DIR, args.output_dir)
        for pg in args.pages
    ]
    val_errors = validate_assessments(results, DEFAULT_EXTRACTED_DIR, expected_pages=args.pages)

    print(f"Project Dir: {PROJECT_DIR}")
    print(f"Validation Errors: {len(val_errors)} {val_errors}")
    for res in results:
        print(
            f"Page {res['page_number']:03d}: regions={res['total_regions']} "
            f"gemini_calls={res['gemini_parent_calls_needed']} children={res['total_child_elements']} "
            f"decisions={res['decision_counts']} types={res['region_type_counts']}"
        )
    if val_errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
