"""Page-Level Extraction & Storage Validation Dashboard (Read-Only)."""

from __future__ import annotations

import base64
import html
from pathlib import Path

import streamlit as st

import validation_dashboard_helpers as vh

_rerun = getattr(st, "rerun", None) or st.experimental_rerun

st.set_page_config(
    page_title="Page-Level Validation",
    layout="wide",
)

STATUS_COLORS = {
    "COMPLETE": ("#22c55e", "rgba(34, 197, 94, 0.14)"),
    "PARTIAL": ("#f59e0b", "rgba(245, 158, 11, 0.14)"),
    "NEEDS_REVIEW": ("#f97316", "rgba(249, 115, 22, 0.14)"),
    "FAILED": ("#ef4444", "rgba(239, 68, 68, 0.14)"),
    "NO_DATA": ("#9ca3af", "rgba(156, 163, 175, 0.14)"),
}

st.markdown(
    """
    <style>
    .main .block-container {
        max-width: 100%;
        padding: 1.2rem 1.5rem 2rem 1.5rem;
        box-sizing: border-box;
    }
    [data-testid="stHorizontalBlock"] {
        max-width: 100%;
        box-sizing: border-box;
    }
    [data-testid="stHorizontalBlock"] > div,
    [data-testid="column"],
    [data-testid="stColumn"] {
        min-width: 0 !important;
        box-sizing: border-box;
    }
    [data-testid="metric-container"] {
        min-width: 0;
        max-width: 100%;
        box-sizing: border-box;
    }
    [data-testid="metric-container"] label,
    [data-testid="metric-container"] [data-testid="stMarkdownContainer"],
    [data-testid="metric-container"] [data-testid="stMarkdownContainer"] p {
        white-space: normal !important;
        overflow-wrap: anywhere;
        word-break: break-word;
        overflow: visible !important;
    }
    [data-testid="stDataFrameResizable"],
    section.main .stDataFrame {
        max-width: 100% !important;
        box-sizing: border-box;
    }
    [data-testid="stMarkdownContainer"] {
        max-width: 100%;
        overflow-wrap: anywhere;
        word-break: break-word;
    }
    [data-testid="stMarkdownContainer"] code,
    .val-chunk-meta code {
        white-space: normal;
        overflow-wrap: anywhere;
        word-break: break-word;
    }
    .val-header-bar {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 10px 14px;
        padding: 10px 16px;
        border: 1px solid rgba(255, 255, 255, 0.12);
        border-radius: 8px;
        background: rgba(255, 255, 255, 0.03);
        margin-bottom: 12px;
        max-width: 100%;
        box-sizing: border-box;
    }
    .val-header-title {
        font-size: 1.15rem;
        font-weight: 700;
        margin: 0;
        flex-shrink: 0;
    }
    .val-header-meta {
        font-size: 0.92rem;
        opacity: 0.9;
        min-width: 0;
        overflow-wrap: anywhere;
        word-break: break-word;
    }
    .val-status-pill {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        font-weight: 600;
        font-size: 0.82rem;
        letter-spacing: 0.02em;
        flex-shrink: 0;
        white-space: nowrap;
    }
    .val-verify-strip {
        display: flex;
        flex-wrap: wrap;
        gap: 8px 16px;
        padding: 8px 14px;
        border: 1px solid rgba(255, 255, 255, 0.10);
        border-radius: 6px;
        background: rgba(255, 255, 255, 0.02);
        font-size: 0.86rem;
        margin-bottom: 10px;
        max-width: 100%;
        box-sizing: border-box;
        overflow-wrap: anywhere;
    }
    .val-pdf-scroll-box {
        width: 100%;
        max-width: 100%;
        overflow: auto;
        border: 1px solid rgba(255, 255, 255, 0.10);
        border-radius: 6px;
        background: rgba(0, 0, 0, 0.2);
        box-sizing: border-box;
    }
    .val-chunk-card {
        border: 1px solid rgba(255, 255, 255, 0.12);
        border-radius: 8px;
        padding: 10px 14px;
        background: rgba(255, 255, 255, 0.025);
        margin-bottom: 6px;
        max-width: 100%;
        box-sizing: border-box;
    }
    .val-chunk-meta {
        font-size: 0.85rem;
        opacity: 0.85;
        margin-bottom: 6px;
        overflow-wrap: anywhere;
        word-break: break-word;
    }
    .val-chunk-preview {
        font-size: 0.90rem;
        line-height: 1.45;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
        word-break: break-word;
    }
    @media (max-width: 1280px) {
        .main .block-container {
            padding: 1rem 1rem 1.75rem 1rem;
        }
        [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap !important;
            gap: 0.5rem !important;
        }
        [data-testid="metric-container"] {
            min-width: 120px;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# --- Load PDF documents from PostgreSQL (1 query) ---
docs, db_err = vh.load_pdf_documents()
if db_err:
    st.error(db_err)
    st.stop()

if not docs:
    st.warning("No PDF documents found in PostgreSQL.")
    st.stop()

doc_labels = [f"{d['original_filename']} ({d['total_pages']} pages)" for d in docs]
selected_idx = int(st.session_state.get("val_doc_idx", 0))
if selected_idx >= len(docs):
    selected_idx = 0
    st.session_state["val_doc_idx"] = 0

doc_row = docs[selected_idx]
doc_id = doc_row["document_id"]
total_pages = max(1, int(doc_row["total_pages"] or 1))
doc_meta = doc_row.get("metadata") or {}

# Reset page state cleanly when switching documents
if st.session_state.get("val_active_doc_id") != doc_id:
    st.session_state["val_active_doc_id"] = doc_id
    st.session_state["val_page_num"] = 1
    st.session_state.pop("val_doc_integrity_res", None)

if "val_page_num" not in st.session_state:
    st.session_state["val_page_num"] = 1
else:
    clamped = max(1, min(total_pages, int(st.session_state["val_page_num"])))
    if clamped != st.session_state["val_page_num"]:
        st.session_state["val_page_num"] = clamped


def _go_prev() -> None:
    st.session_state["val_page_num"] = max(1, int(st.session_state.get("val_page_num", 1)) - 1)


def _go_next(max_pg: int) -> None:
    st.session_state["val_page_num"] = min(max_pg, int(st.session_state.get("val_page_num", 1)) + 1)


# --- B. COMPACT DOCUMENT AND PAGE NAVIGATION ---
nav_doc, nav_prev, nav_num, nav_next, nav_total = st.columns([2.4, 1.0, 1.0, 1.0, 1.2], gap="small")
with nav_doc:
    chosen_idx = st.selectbox(
        "Document",
        range(len(docs)),
        format_func=lambda i: doc_labels[i],
        key="val_doc_idx",
        label_visibility="collapsed",
    )
    if chosen_idx != selected_idx:
        _rerun()

with nav_num:
    st.number_input(
        "Page",
        min_value=1,
        max_value=total_pages,
        step=1,
        key="val_page_num",
        label_visibility="collapsed",
    )

cur_page = max(1, min(total_pages, int(st.session_state.get("val_page_num", 1))))

with nav_prev:
    st.button("Previous", disabled=(cur_page <= 1), on_click=_go_prev, use_container_width=True)
with nav_next:
    st.button("Next", disabled=(cur_page >= total_pages), on_click=_go_next, args=(total_pages,), use_container_width=True)
with nav_total:
    st.markdown(
        f"<div style='padding-top:6px; font-weight:600; white-space:nowrap;'>Page {cur_page} of {total_pages}</div>",
        unsafe_allow_html=True,
    )

# --- Fetch Synchronized Page Data ---
page_chunks, chunks_err = vh.load_page_chunks(doc_id, cur_page)
extracted_data = vh.load_page_extracted_data(doc_row, cur_page, page_chunks)
verif = vh.compute_page_verification(doc_row, cur_page, extracted_data, page_chunks)
v_status = verif["status"]
fg_col, bg_col = STATUS_COLORS.get(v_status, STATUS_COLORS["NO_DATA"])

# --- A. COMPACT HEADER ---
st.markdown(
    f"""
    <div class="val-header-bar">
        <div class="val-header-title">Page-Level Validation</div>
        <div class="val-header-meta">
            <strong>{html.escape(str(doc_row['original_filename']))}</strong> &nbsp;&middot;&nbsp;
            Page {cur_page} of {total_pages} &nbsp;&middot;&nbsp;
            Stored chunks: {verif['stored_count']}
        </div>
        <span class="val-status-pill" style="color:{fg_col}; background:{bg_col}; border:1px solid {fg_col};">
            Status: {v_status}
        </span>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- Prepare Extracted Data & Verification Counts ---
canon = extracted_data.get("canonical_page")
docl = extracted_data.get("docling_page")
sidecars = extracted_data.get("visual_sidecars") or []
content_obj = (canon or {}).get("content") or {}
src_sel = (canon or {}).get("source_selection") or {}
qu = (canon or {}).get("quality_and_uncertainty") or {}

md_text = content_obj.get("ocr_extracted_markdown") or (docl or {}).get("raw_markdown") or ""
native_text = content_obj.get("native_pdf_text") or ""
tables, raw_collapsed_tables = vh.select_display_tables(
    content_obj.get("local_tables") or [],
    (docl or {}).get("tables_data") or [],
)
recon_timeline = (docl or {}).get("reconstructed_timeline") or (canon or {}).get("reconstructed_timeline")
vis_recons = (canon or {}).get("gemini_reconstructions") or sidecars
q_cells = qu.get("questionable_ocr_cells") or (docl or {}).get("questionable_ocr_cells") or []
flagged = qu.get("flagged_financial_values") or (docl or {}).get("flagged_financial_values") or []

stored_table_chunks = sum(
    1 for c in page_chunks if "table" in f"{c.get('chunk_type', '')} {c.get('content_type', '')}".lower()
)
stored_visual_chunks = sum(
    1 for c in page_chunks if any(k in f"{c.get('chunk_type', '')} {c.get('content_type', '')}".lower() for k in ("vis", "chart", "kpi", "infographic"))
)
vdm = src_sel.get("visual_diagram_metadata") or {}
vis_detected_flag = bool(vdm.get("has_visual_diagram") or "<!-- image -->" in md_text or vis_recons or recon_timeline)
vis_extracted_count = sum(len(vr.get("visual_elements") or vr.get("elements") or []) for vr in vis_recons)
if vis_extracted_count == 0 and isinstance(recon_timeline, dict):
    vis_extracted_count = len(recon_timeline.get("legend_items") or []) + len(recon_timeline.get("bars") or [])
has_unresolved_vis = any(bool(vr.get("uncertain_items")) for vr in vis_recons)

# --- Quality & Error Visibility (never hidden) ---
if chunks_err:
    st.error(chunks_err)
if verif["content_produced"] == "Yes" and not page_chunks:
    st.error("ERROR: Extraction produced content for this page, but no corresponding database chunks were found.")
elif v_status == "COMPLETE" and not page_chunks:
    st.error("ERROR: Page is marked COMPLETE, but no database chunks are stored.")
elif v_status == "FAILED":
    st.error("ERROR: Extraction failed on this page. See Recorded Warnings / Technical details.")

if tables and stored_table_chunks == 0:
    st.warning("WARNING: Extracted tables were found on this page, but no table chunks are stored in PostgreSQL.")
if vis_detected_flag and (not vis_recons or has_unresolved_vis or v_status in ("PARTIAL", "NEEDS_REVIEW")):
    st.warning(
        "WARNING: Visual elements were detected on this page, "
        "but complete reconstruction could not be verified."
    )
if verif["errors"]:
    st.warning("Recorded Warnings: " + " | ".join(verif["errors"]))

# --- Compact Extraction Verification Summary ---
count_note = (
    "Counts match — content validation still required."
    if (len(tables) == stored_table_chunks and page_chunks)
    else "Not verified automatically — inspect extracted content and database chunks below."
)
st.markdown(
    f"""
    <div class="val-verify-strip">
        <span><strong>Extracted tables:</strong> {len(tables)}</span>
        <span><strong>Stored table chunks:</strong> {stored_table_chunks}</span>
        <span><strong>Visual elements extracted:</strong> {vis_extracted_count if vis_recons else ('0 (detected)' if vis_detected_flag else '0')}</span>
        <span><strong>Stored visual chunks:</strong> {stored_visual_chunks}</span>
        <span><strong>Total chunks stored:</strong> {verif['stored_count']}</span>
        <span style="opacity:0.8;"><em>{count_note}</em></span>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- C. THREE VALIDATION VIEWS ---
# Primary two-column comparison: View 1 (Original PDF) and View 2 (Extracted Content)
col_pdf, col_ext = st.columns([1.05, 1.05], gap="medium")

# VIEW 1: ORIGINAL PDF
with col_pdf:
    st.subheader("View 1: Original PDF")
    pdf_ctrl1, pdf_ctrl2 = st.columns([1.8, 1.0])
    with pdf_ctrl1:
        zoom_level = st.select_slider(
            "Zoom", options=[0.75, 1.0, 1.25, 1.5, 2.0], value=1.0, key="val_zoom"
        )
    with pdf_ctrl2:
        rotate_deg = st.selectbox(
            "Rotate", [0, 90, 180, 270], format_func=lambda d: f"{d}°", key="val_rotate_deg"
        )

    pdf_path, pdf_err = vh.resolve_pdf_file_path(doc_row)
    if pdf_err or pdf_path is None:
        st.error(pdf_err or "Original PDF file unavailable.")
    else:
        render_zoom = max(1.5, float(zoom_level) * 1.25)
        img_bytes, img_info, render_err = vh.render_pdf_page_image(
            pdf_path, cur_page, zoom=render_zoom, rotate_deg=int(rotate_deg)
        )
        if render_err or img_bytes is None:
            st.error(render_err or "Could not render PDF page.")
        else:
            st.caption(
                f"{img_info.get('width_px')}x{img_info.get('height_px')} px | "
                f"PDF rotation: {img_info.get('rotation_deg')}° | View rotation: {rotate_deg}° | Zoom: {zoom_level}x"
            )
            b64_img = base64.b64encode(img_bytes).decode("ascii")
            zoom_pct = int(round(float(zoom_level) * 100))
            st.markdown(
                f"""
                <div class="val-pdf-scroll-box">
                    <img src="data:image/png;base64,{b64_img}" style="width:{zoom_pct}%; max-width:none; height:auto; display:block;" />
                </div>
                """,
                unsafe_allow_html=True,
            )

# VIEW 2: EXTRACTED CONTENT
with col_ext:
    st.subheader("View 2: Extracted Content")
    ext_method = (
        ((canon or {}).get("extraction_provenance") or {}).get("extraction_method")
        or src_sel.get("source_stage")
        or ("Docling + RapidOCR" if docl else "Unavailable")
    )

    if v_status == "FAILED":
        vis_state_label = "Extraction failed"
    elif not vis_detected_flag and not vis_recons:
        vis_state_label = "No visual elements detected"
    elif vis_recons and not has_unresolved_vis and v_status == "COMPLETE":
        vis_state_label = "Visual elements detected and extracted"
    elif vis_recons:
        vis_state_label = "Visual elements detected but incompletely extracted"
    elif vis_detected_flag and not vis_recons:
        vis_state_label = "Visual extraction unavailable"
    else:
        vis_state_label = "No visual elements detected"

    st.caption(f"Method: `{ext_method}` | Visual status: `{vis_state_label}`")

    if canon is None and docl is None and not sidecars:
        st.info("No on-disk extractor JSON found for this page.")
    else:
        import structured_formatter

        canonical_structured_text = structured_formatter.format_canonical_page_text(
            canon_page=canon,
            docl_page=docl,
            vis_recons=vis_recons,
            recon_timeline=recon_timeline,
            tables=tables,
        )
        # 1. Human-readable canonical structured extraction (primary, expanded by default)
        if canonical_structured_text.strip():
            st.text_area(
                "Structured Extraction (Canonical — same formatter used by chunker)",
                canonical_structured_text,
                height=340,
                key=f"ext_canon_struct_{doc_id}_{cur_page}",
                disabled=True,
            )
        else:
            st.caption("No structured extracted content recorded for this page.")

        # 1b. Raw OCR / Markdown output (collapsed by default for side-by-side provenance inspection)
        with st.expander("Raw OCR / Markdown Output", expanded=False):
            if md_text.strip():
                st.text_area("Extracted Text / Markdown", md_text, height=240, key=f"ext_md_{doc_id}_{cur_page}", disabled=True)
            elif native_text.strip():
                st.text_area("Native PDF Text", native_text, height=240, key=f"ext_nat_{doc_id}_{cur_page}", disabled=True)
            else:
                st.caption("No raw OCR/markdown text recorded for this page.")

        # 2. Extracted Tables (collapsed by default)
        with st.expander(f"Extracted Tables ({len(tables)})", expanded=False):
            if not tables:
                st.caption("No tables extracted on this page.")
            for ti, tbl in enumerate(tables, 1):
                tbl_title = tbl.get("table_title") or tbl.get("title") or "Untitled"
                st.markdown(f"**Table {ti}:** {tbl_title}")
                hdrs = tbl.get("headers") or []
                rows = tbl.get("rows") or []
                meta_parts = []
                if tbl.get("units") or tbl.get("unit_hint"):
                    meta_parts.append(f"Units: `{tbl.get('units') or tbl.get('unit_hint')}`")
                if tbl.get("bbox"):
                    meta_parts.append(f"BBox: `{tbl.get('bbox')}`")
                if tbl.get("reconstruction_method"):
                    meta_parts.append(f"Method: `{tbl.get('reconstruction_method')}`")
                if meta_parts:
                    st.caption(" | ".join(meta_parts))
                if hdrs:
                    st.caption("Headers: " + " | ".join(str(h) for h in hdrs))
                if rows:
                    if hdrs and all(isinstance(r, (list, tuple)) for r in rows):
                        named_rows = [
                            {
                                (str(hdrs[ci]) if ci < len(hdrs) else f"Col {ci + 1}"): val
                                for ci, val in enumerate(r)
                            }
                            for r in rows
                        ]
                        st.dataframe(named_rows, use_container_width=True)
                    else:
                        st.dataframe(rows, use_container_width=True)
            if raw_collapsed_tables:
                if st.checkbox(
                    "Show original raw collapsed extraction (diagnostic)",
                    value=False,
                    key=f"raw_tbl_diag_{doc_id}_{cur_page}",
                ):
                    st.caption("Legacy 1x1 collapsed extractor output superseded by reconstructed tables above.")
                    st.json(raw_collapsed_tables)

        # 3, 4, 5. Visual Elements, Labels/BBoxes & Visual Relationships (collapsed by default)
        vis_exp_count = len(vis_recons) if vis_recons else (1 if isinstance(recon_timeline, dict) and (recon_timeline.get("bars") or recon_timeline.get("legend_items")) else 0)
        with st.expander(f"Visual Elements, Bounding Boxes & Relationships ({vis_exp_count})", expanded=False):
            if not vis_recons and isinstance(recon_timeline, dict) and (recon_timeline.get("bars") or recon_timeline.get("legend_items")):
                st.markdown("**Timeline & Legend Geometry (separate from structured tables)**")
                tl_years = recon_timeline.get("timeline_years") or []
                if tl_years:
                    st.caption("Timeline years: " + ", ".join(str(y) for y in tl_years))
                leg_items = recon_timeline.get("legend_items") or []
                if leg_items:
                    st.markdown("Legend Categories:")
                    st.dataframe(leg_items, use_container_width=True)
                tl_bars = recon_timeline.get("bars") or []
                if tl_bars:
                    st.markdown("Timeline Bars:")
                    st.dataframe(
                        [
                            {
                                "row": b.get("matrix_row"),
                                "start_year": b.get("start_year"),
                                "end_year": b.get("end_year"),
                                "category": b.get("legend_category"),
                                "status": b.get("verification_status"),
                                "bbox": b.get("bounding_box"),
                            }
                            for b in tl_bars
                        ],
                        use_container_width=True,
                    )
            elif not vis_recons:
                st.caption(vis_state_label)
            for vi, vr in enumerate(vis_recons, 1):
                st.markdown(f"**Visual {vi}:** `{vr.get('visual_title') or vr.get('visual_type') or 'Visual'}`")
                els = vr.get("visual_elements") or vr.get("elements") or []
                legend_els = [e for e in els if e.get("element_type") == "legend_item"]
                series_els = [e for e in els if e.get("element_type") == "chart_series"]
                if legend_els:
                    st.markdown("Matrix Legend Categories & Colours:")
                    st.dataframe(
                        [
                            {
                                "id": e.get("element_id"),
                                "category": e.get("exact_text") or e.get("text_or_label"),
                                "colour": e.get("description_or_label"),
                                "confidence": e.get("confidence"),
                            }
                            for e in legend_els
                        ],
                        use_container_width=True,
                    )
                if series_els:
                    st.markdown("Matrix Bars & Year Ranges:")
                    st.dataframe(
                        [
                            {
                                "id": e.get("element_id"),
                                "row_and_category": e.get("exact_text") or e.get("description_or_label"),
                                "start_year": e.get("start_year"),
                                "end_year": e.get("end_year"),
                                "year_range": e.get("period_or_context"),
                                "start_px": e.get("start_boundary_px"),
                                "end_px": e.get("end_boundary_px"),
                                "mapping": e.get("coordinate_mapping_method"),
                                "verification": e.get("verification_status"),
                                "bbox": e.get("bounding_box") or e.get("bbox") or e.get("bbox_px"),
                                "confidence": e.get("confidence"),
                            }
                            for e in series_els
                        ],
                        use_container_width=True,
                    )
                    crop_p = vr.get("crop_image_path") or src_sel.get("canonical_image_path")
                    bars_with_bbox = [
                        e for e in series_els if isinstance(e.get("bounding_box"), (list, tuple)) and len(e["bounding_box"]) == 4
                    ]
                    if crop_p and bars_with_bbox and Path(crop_p).is_file():
                        if st.checkbox("Overlay detected bar boundaries on matrix image", key=f"ov_{cur_page}_{vi}"):
                            from PIL import Image, ImageDraw
                            ov_img = Image.open(crop_p).convert("RGB")
                            draw = ImageDraw.Draw(ov_img)
                            for be in bars_with_bbox:
                                x0, y0, x1, y1 = [int(v) for v in be["bounding_box"]]
                                draw.rectangle([x0, y0, x1, y1], outline="red", width=3)
                            st.image(ov_img, caption="Detected Matrix Bar Boundaries (Red)", use_column_width=True)
                if els:
                    st.markdown("Labels & Bounding Boxes:")
                    for el in els[:25]:
                        st.markdown(
                            f"- `[{el.get('element_id')}:{el.get('element_type')}]` "
                            f"{el.get('exact_text') or el.get('text_or_label')} | "
                            f"val=`{el.get('numerical_value') or el.get('value')}` | "
                            f"bbox=`{el.get('bounding_box') or el.get('bbox') or el.get('bbox_px')}`"
                        )
                rels = vr.get("relationships") or []
                if rels:
                    st.markdown("Visual Relationships:")
                    st.json(rels)
                u_items = vr.get("uncertain_items") or []
                if u_items:
                    st.warning("Unresolved / Uncertain Visual Items: " + "; ".join(str(u) for u in u_items))

        if q_cells or flagged:
            with st.expander(f"OCR Warnings & Flagged Values ({len(q_cells) + len(flagged)})", expanded=False):
                if q_cells:
                    st.json(q_cells)
                if flagged:
                    st.json(flagged)

# --- VIEW 3: DATABASE CHUNKS (Full-Width Section Below) ---
st.subheader(f"View 3: Database Chunks ({len(page_chunks)})")

# --- STORAGE INTEGRITY (Compact Page-Level + Optional Document-Level) ---
def _overall_integrity_badge(res_dict: dict) -> tuple[str, str, str]:
    pg_s = res_dict.get("pg_status")
    ct_s = res_dict.get("content_status")
    fa_s = res_dict.get("faiss_status")
    if pg_s == "VERIFIED" and ct_s == "VERIFIED" and fa_s == "VERIFIED":
        return "VERIFIED", "#22c55e", "rgba(34, 197, 94, 0.14)"
    if pg_s == "NOT_CHECKED":
        return "NOT CHECKED", "#9ca3af", "rgba(156, 163, 175, 0.14)"
    return "ISSUES FOUND", "#ef4444", "rgba(239, 68, 68, 0.14)"


integrity = vh.run_page_storage_integrity(
    doc_row, cur_page, page_chunks, extracted_data=extracted_data, db_error=chunks_err
)
pg_int = integrity["pg"]
f_int = integrity["faiss"]
int_label, int_fg, int_bg = _overall_integrity_badge(integrity)

st.markdown(
    f"""
    <div style="display:flex; align-items:center; justify-content:space-between; gap:12px; margin:6px 0 8px 0;">
        <strong>STORAGE INTEGRITY</strong>
        <span class="val-status-pill" style="color:{int_fg}; background:{int_bg}; border:1px solid {int_fg};">
            {int_label}
        </span>
    </div>
    """,
    unsafe_allow_html=True,
)

si1, si2, si3, si4, si5 = st.columns(5)
si1.metric("Expected chunks", pg_int["expected_count"] if pg_int["expected_count"] is not None else "N/A")
si2.metric("PostgreSQL records found", pg_int["stored_count"])
si3.metric("Missing chunks", len(pg_int["missing_ids"]))
si4.metric("Content mismatches", pg_int["hash_mismatches"])
f_cov_str = (
    f"{f_int['mapped_chunks']}/{f_int['expected_chunks']}"
    if f_int.get("expected_chunks") is not None
    else "N/A"
)
si5.metric("FAISS coverage", f_cov_str)

# Actual PostgreSQL records table (queried directly from PostgreSQL `chunks` table)
if page_chunks:
    pg_rows_table = []
    for ch in page_chunks:
        c_raw = ch.get("content") or ""
        c_short = c_raw[:140].replace("\n", " ") + ("..." if len(c_raw) > 140 else "")
        q_st = (ch.get("quality_status") or {}).get("extraction_status", "UNKNOWN")
        pg_rows_table.append({
            "Chunk ID": ch.get("chunk_id"),
            "Document ID": ch.get("document_id"),
            "Source page": ", ".join(str(p) for p in (ch.get("page_numbers") or [])),
            "Chunk type": ch.get("chunk_type"),
            "Content": c_short,
            "Quality status": q_st,
        })
    st.dataframe(pg_rows_table, use_container_width=True)

    # Expandable side-by-side comparison: actual PostgreSQL content vs expected extracted content
    with st.expander("Inspect & compare PostgreSQL record content", expanded=False):
        sel_cid = st.selectbox(
            "Select PostgreSQL Chunk ID",
            [str(ch.get("chunk_id")) for ch in page_chunks],
            key=f"pg_cmp_sel_{doc_id}_{cur_page}",
        )
        actual_ch = next((ch for ch in page_chunks if str(ch.get("chunk_id")) == sel_cid), None)
        expected_ch = (integrity.get("expected_by_id") or {}).get(sel_cid)
        cmp_l, cmp_r = st.columns(2)
        with cmp_l:
            st.caption("Actual PostgreSQL `content`")
            st.text_area(
                "Actual PostgreSQL Content",
                (actual_ch or {}).get("content") or "",
                height=200,
                key=f"pg_act_{sel_cid}_{cur_page}",
                disabled=True,
                label_visibility="collapsed",
            )
        with cmp_r:
            st.caption(f"Expected extracted `content` (`{integrity['expected_source']}`)")
            if expected_ch is not None:
                st.text_area(
                    "Expected Extracted Content",
                    expected_ch.get("content") or "",
                    height=200,
                    key=f"pg_exp_{sel_cid}_{cur_page}",
                    disabled=True,
                    label_visibility="collapsed",
                )
            else:
                st.info("No matching expected artifact record for this chunk ID.")

all_page_mismatches = list(pg_int.get("mismatches") or []) + list(f_int.get("mismatches") or [])
if all_page_mismatches or integrity.get("error"):
    with st.expander(f"Page {cur_page} integrity details ({len(all_page_mismatches)} issue(s))", expanded=False):
        if integrity.get("error"):
            st.warning(integrity["error"])
        if all_page_mismatches:
            st.dataframe(all_page_mismatches, use_container_width=True)

doc_btn_col, _doc_sp = st.columns([1.6, 3.4])
with doc_btn_col:
    if st.button("Validate entire document", key="val_doc_integrity_btn", use_container_width=True):
        st.session_state["val_doc_integrity_res"] = vh.run_document_storage_integrity(doc_row)

doc_int = st.session_state.get("val_doc_integrity_res")
if isinstance(doc_int, dict):
    d_pg = doc_int["pg"]
    d_f = doc_int["faiss"]
    d_lbl, d_fg, d_bg = _overall_integrity_badge(doc_int)
    d_cov = (
        f"{d_f['mapped_chunks']}/{d_f['expected_chunks']}"
        if d_f.get("expected_chunks") is not None
        else "N/A"
    )
    st.markdown(
        f"""
        <div class="val-verify-strip" style="align-items:center;">
            <span class="val-status-pill" style="color:{d_fg}; background:{d_bg}; border:1px solid {d_fg};">
                Document: {d_lbl}
            </span>
            <span><strong>Expected:</strong> {d_pg['expected_count'] if d_pg['expected_count'] is not None else 'N/A'}</span>
            <span><strong>PostgreSQL:</strong> {d_pg['stored_count']}</span>
            <span><strong>Missing:</strong> {len(d_pg['missing_ids'])}</span>
            <span><strong>Content mismatches:</strong> {d_pg['hash_mismatches']}</span>
            <span><strong>FAISS coverage:</strong> {d_cov}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    with st.expander("View detailed validation results", expanded=False):
        if doc_int.get("error"):
            st.warning(doc_int["error"])
        st.caption(
            f"PostgreSQL: `{doc_int['pg_status']}` | "
            f"Content hash: `{doc_int['content_status']}` | "
            f"FAISS: `{doc_int['faiss_status']}` | "
            f"Source: `{doc_int['expected_source']}`"
        )
        st.markdown(
            f"- **Unexpected chunks:** {len(d_pg['unexpected_ids'])} &nbsp;|&nbsp; "
            f"**Duplicate IDs:** {len(d_pg['duplicate_ids'])} &nbsp;|&nbsp; "
            f"**Content hash matches:** {d_pg['hash_matches']} &nbsp;|&nbsp; "
            f"**FAISS vectors:** {d_f.get('mapped_vectors')} / {d_f.get('expected_vectors')}"
        )
        d_mismatches = list(d_pg.get("mismatches") or []) + list(d_f.get("mismatches") or [])
        if d_mismatches:
            st.dataframe(d_mismatches[:100], use_container_width=True)

def format_chunk_card_html(ch: dict, ci: int, cur_page: int) -> str:
    """Build an XSS-safe HTML card for a database chunk by escaping all untrusted fields."""
    qs = ch.get("quality_status") or {}
    c_status = html.escape(str(qs.get("extraction_status", "UNKNOWN")), quote=True)
    c_type = html.escape(str(ch.get("chunk_type") or "unknown"), quote=True)
    sec_title = html.escape(str(ch.get("section_title") or "N/A"), quote=True)
    src_pages = html.escape(str(ch.get("page_numbers") or [cur_page]), quote=True)
    content_full = ch.get("content") or ""
    preview = html.escape(
        content_full[:320] + ("..." if len(content_full) > 320 else ""), quote=True
    ).replace("\n", "<br>")
    return (
        '<div class="val-chunk-card">'
        '<div class="val-chunk-meta">'
        f"<strong>Chunk {int(ci)}</strong> &nbsp;&middot;&nbsp; "
        f"Type: <code>{c_type}</code> &nbsp;&middot;&nbsp; "
        f"Section: {sec_title} &nbsp;&middot;&nbsp; "
        f"Source page: {src_pages} &nbsp;&middot;&nbsp; "
        f"Status: <code>{c_status}</code>"
        "</div>"
        f'<div class="val-chunk-preview">{preview}</div>'
        "</div>"
    )


if not page_chunks:
    st.error("NO DATABASE CHUNKS FOUND FOR THIS PAGE.")
else:
    for ci, ch in enumerate(page_chunks, 1):
        qs = ch.get("quality_status") or {}
        rels = ch.get("relationships") or {}
        prov = ch.get("extraction_provenance") or {}
        content_full = ch.get("content") or ""

        st.markdown(
            format_chunk_card_html(ch, ci, cur_page),
            unsafe_allow_html=True,
        )
        with st.expander(f"Chunk {ci} full content & metadata", expanded=False):
            st.text_area(
                "Full Chunk Content",
                content_full,
                height=180,
                key=f"chk_txt_{ch.get('chunk_id')}_{ci}",
                disabled=True,
            )
            st.markdown(
                f"**Chunk ID:** `{ch.get('chunk_id')}` | "
                f"**Document ID:** `{ch.get('document_id')}` | "
                f"**Content Type:** `{ch.get('content_type')}`"
            )
            if rels:
                st.markdown("**Relationships:**")
                st.json(rels)
            if prov:
                st.markdown("**Provenance:**")
                st.json(prov)
            if ch.get("source_references"):
                st.markdown("**Metadata / Source References:**")
                st.json(ch.get("source_references"))
            st.markdown("**Raw Chunk JSON:**")
            st.json(ch)

# --- D. TECHNICAL DETAILS (Collapsed by default) ---
with st.expander("Technical details", expanded=False):
    st.markdown(
        f"**Document ID:** `{doc_id}` | "
        f"**Source Hash (SHA-256):** `{doc_row.get('source_hash') or 'N/A'}` | "
        f"**Source File Reference:** `{doc_row.get('source_file_reference') or 'N/A'}`"
    )
    if canon is not None:
        st.markdown(
            f"**Canonical Page ID:** `{canon.get('page_id') or 'N/A'}` | "
            f"**Canonical Image Path:** `{src_sel.get('canonical_image_path') or 'N/A'}` | "
            f"**Coordinate System:** `{src_sel.get('coordinate_system') or 'N/A'}`"
        )
    st.markdown("**Verification Summary Payload:**")
    st.json(verif)
    st.markdown("**Raw Extraction JSON:**")
    st.json({"canonical_page": canon, "docling_page": docl, "visual_sidecars": sidecars})
    st.markdown("**Raw Page Chunks JSON:**")
    st.json(page_chunks)
