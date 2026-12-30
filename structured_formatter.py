"""Canonical structured extraction formatter shared by extraction output, Streamlit UI, and chunker.

Provides one single source of truth so human-readable structured content is
produced immediately after extraction/reconstruction and reused directly by
chunk generation without duplicating formatting logic or drifting.
"""

from __future__ import annotations

from typing import Any


def format_table_text(
    title: str | None,
    headers: list[Any] | None,
    rows: list[Any] | None,
    units: str | None,
    footnotes: list[Any] | None,
    part_idx: int = 1,
    total_parts: int = 1,
    sheet_name: str | None = None,
    context_note: str | None = None,
    continuation_note: str | None = None,
) -> str:
    """Format a structured header-aware table preserving column-to-value bindings."""
    lines: list[str] = []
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
    for r_i, row in enumerate(rows or [], 1):
        pairs = []
        for c_i, val in enumerate(row):
            col_name = headers[c_i] if headers and c_i < len(headers) else f"Col_{c_i + 1}"
            pairs.append(f"{col_name}: {val}")
        lines.append(f"  {r_i}. " + " ; ".join(pairs))
    if footnotes:
        lines.append("Footnotes: " + " | ".join(str(fn) for fn in footnotes))
    return "\n".join(lines)


def format_visual_group_text(
    vis_title: str | None,
    layout_kind: str | None,
    axes_obj: dict[str, Any] | None,
    elements: list[dict[str, Any]] | None,
    tables: list[dict[str, Any]] | None,
    relationships: list[dict[str, Any]] | None,
    uncertain_items: list[Any] | None,
    sections: list[dict[str, Any]] | None = None,
    connectors: list[dict[str, Any]] | None = None,
    page_refs: dict[str, Any] | None = None,
    timeline_structure: dict[str, Any] | None = None,
) -> str:
    """Render structured visual elements, timelines, charts, sections, connectors, and relationships."""
    lines: list[str] = []
    if vis_title:
        lines.append(f"Visual Title: {vis_title}")
    if layout_kind:
        lines.append(f"Visual Type: {layout_kind}")
    if isinstance(page_refs, dict) and page_refs.get("pdf_page_position") is not None:
        pdf_p = page_refs["pdf_page_position"]
        prt_p = page_refs.get("printed_page_number")
        if prt_p is not None:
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
        lines.append(
            format_table_text(
                tbl.get("title") or vis_title,
                tbl.get("headers") or [],
                tbl.get("rows") or [],
                tbl.get("units"),
                tbl.get("footnotes") or [],
                1,
                1,
            )
        )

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
        el_map = {
            e.get("element_id"): (e.get("exact_text") or e.get("description_or_label") or e.get("element_id"))
            for e in (elements or [])
        }
        for r in relationships:
            sid = r.get("source_id")
            tid = r.get("target_id")
            src_lbl = f"[{sid}] {str(el_map.get(sid, sid)).replace(chr(10), ' ')[:55]}" if sid else "None"
            tgt_lbl = f"[{tid}] {str(el_map.get(tid, tid)).replace(chr(10), ' ')[:55]}" if tid else "None"
            lines.append(f"  - {src_lbl} --[{r.get('relationship_type')}]--> {tgt_lbl}")

    if uncertain_items:
        lines.append("Recorded Uncertainty: " + "; ".join(str(u) for u in uncertain_items))

    return "\n".join(lines)


def format_canonical_page_text(
    canon_page: dict[str, Any] | None,
    docl_page: dict[str, Any] | None = None,
    vis_recons: list[dict[str, Any]] | None = None,
    recon_timeline: dict[str, Any] | None = None,
    tables: list[dict[str, Any]] | None = None,
) -> str:
    """Build the single human-readable structured extraction representation for a page.

    Consumed immediately after extraction/reconstruction (e.g. Streamlit View 2)
    using the exact same canonical formatters reused by chunker.py.
    """
    sections_out: list[str] = []
    canon = canon_page or {}
    docl = docl_page or {}
    content = canon.get("content") or {}
    src_sel = canon.get("source_selection") or {}
    qu = canon.get("quality_and_uncertainty") or {}

    pdf_pg = canon.get("physical_page_number") or docl.get("page_number")
    prt_pg = (src_sel.get("page_references") or {}).get("printed_page_number") or src_sel.get("printed_page_number")
    ext_status = qu.get("extraction_status") or docl.get("status")
    hdr_parts = []
    if pdf_pg is not None:
        hdr_parts.append(f"PDF Page Position: {pdf_pg}")
    if prt_pg is not None:
        hdr_parts.append(f"Printed Page Number: {prt_pg}")
    if ext_status:
        hdr_parts.append(f"Extraction Status: {ext_status}")
    if hdr_parts:
        sections_out.append(" | ".join(hdr_parts))

    # 1. Visual reconstructions (timelines, KPIs, charts, colour matrices, diagrams)
    v_list = vis_recons if vis_recons is not None else (canon.get("gemini_reconstructions") or [])
    for vr in v_list:
        if not isinstance(vr, dict):
            continue
        vis_title = vr.get("visual_title") or vr.get("page_layout_type") or vr.get("expected_kind")
        layout_kind = vr.get("page_layout_type") or vr.get("expected_kind") or vr.get("visual_type")
        page_refs = vr.get("page_references") or (
            {"pdf_page_position": pdf_pg, "printed_page_number": prt_pg} if pdf_pg is not None else None
        )
        formatted_vis = format_visual_group_text(
            vis_title=vis_title,
            layout_kind=layout_kind,
            axes_obj=vr.get("axes_and_legend"),
            elements=vr.get("visual_elements") or vr.get("elements") or [],
            tables=vr.get("tables") or [],
            relationships=vr.get("relationships") or [],
            uncertain_items=vr.get("uncertain_items") or [],
            sections=vr.get("sections"),
            connectors=vr.get("connectors"),
            page_refs=page_refs,
            timeline_structure=vr.get("timeline_structure"),
        )
        if formatted_vis.strip():
            sections_out.append(formatted_vis)

    # 2. Standalone geometry-reconstructed timeline/matrix (when no Gemini wrapper exists)
    rt = recon_timeline if recon_timeline is not None else (docl.get("reconstructed_timeline") or canon.get("reconstructed_timeline"))
    if isinstance(rt, dict) and (rt.get("bars") or rt.get("legend_items")) and not v_list:
        rt_lines = ["MATRIX / TIMELINE GEOMETRY"]
        if rt.get("timeline_years"):
            rt_lines.append("Timeline Years: " + ", ".join(str(y) for y in rt["timeline_years"]))
        if rt.get("legend_items"):
            rt_lines.append("Legend Categories:")
            for li in rt["legend_items"]:
                rt_lines.append(f"  - {li.get('category')} (BGR={li.get('bgr')}, bbox={li.get('bbox')})")
        if rt.get("bars"):
            rt_lines.append("Timeline Bars:")
            for b in rt["bars"]:
                rt_lines.append(
                    f"  - {b.get('matrix_row')}: {b.get('start_year')}–{b.get('end_year')} "
                    f"[{b.get('legend_category')}] ({b.get('verification_status')})"
                )
        sections_out.append("\n".join(rt_lines))

    # 3. Structured tables
    tbl_list = tables if tables is not None else (content.get("local_tables") or docl.get("tables_data") or [])
    for tbl in tbl_list:
        if not isinstance(tbl, dict):
            continue
        cont_note = None
        if tbl.get("continued_table_from_page"):
            cont_note = f"Continued from PDF page {tbl['continued_table_from_page']}"
        elif tbl.get("continued_table_to_page"):
            cont_note = f"Continues onto PDF page {tbl['continued_table_to_page']}"
        sections_out.append(
            format_table_text(
                title=tbl.get("table_title") or tbl.get("title"),
                headers=tbl.get("headers") or [],
                rows=tbl.get("rows") or [],
                units=tbl.get("units") or tbl.get("unit_hint"),
                footnotes=tbl.get("footnotes") or [],
                part_idx=1,
                total_parts=1,
                sheet_name=tbl.get("sheet_name"),
                continuation_note=cont_note,
            )
        )

    # 4. Structured text blocks / heading hierarchy (fallback to raw markdown/native text)
    s_blocks = content.get("structured_blocks") or []
    if s_blocks:
        txt_lines: list[str] = []
        for blk in s_blocks:
            btype = str(blk.get("block_type") or "paragraph").lower()
            btxt = str(blk.get("text") or "").strip()
            if not btxt:
                continue
            if "heading" in btype or "title" in btype:
                txt_lines.append(f"\n## {btxt}")
            else:
                txt_lines.append(btxt)
        if txt_lines:
            sections_out.append("STRUCTURED TEXT\n" + "\n".join(txt_lines).strip())
    else:
        fallback_txt = (
            content.get("ocr_extracted_markdown")
            or content.get("native_pdf_text")
            or docl.get("raw_markdown")
            or ""
        ).strip()
        if fallback_txt:
            sections_out.append("STRUCTURED TEXT\n" + fallback_txt)

    return "\n\n---\n\n".join(s for s in sections_out if s.strip())
