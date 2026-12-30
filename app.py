"""Streamlit interface for Email Upload, Processing, and Grounded Document Q&A (Stage 16)."""

import streamlit as st

import main


st.set_page_config(page_title="Document Intelligence System", layout="wide")
st.title("Business Email & Document Intelligence System")
st.caption("Upload .eml Emails -> Malware Scan -> Extract & Chunk -> PostgreSQL + FAISS -> Grounded Gemini Q&A")

# --- 1. Email Upload ---
st.header("1. Upload Email (.eml)")
uploaded_eml = st.file_uploader("Select an incoming .eml email file", type=["eml"])

if uploaded_eml is not None:
    st.info(f"Ready to process: **{uploaded_eml.name}** ({uploaded_eml.size:,} bytes)")
    if uploaded_eml.size > main.DEFAULT_MAX_EML_BYTES:
        st.error(
            f"File exceeds the maximum allowed upload size of "
            f"{main.DEFAULT_MAX_EML_BYTES // (1024 * 1024)} MB."
        )
    elif st.button("Process Email", type="primary"):
        with st.spinner("Running security scan, extraction, chunking, database storage, and FAISS sync..."):
            proc_result = main.process_uploaded_email_bytes(
                filename=uploaded_eml.name,
                raw_bytes=uploaded_eml.getvalue(),
            )
        st.session_state["last_email_result"] = proc_result
else:
    st.caption("Upload an .eml file above and click Process Email when ready.")

# --- 2. Processing Status ---
proc_result = st.session_state.get("last_email_result")
if proc_result is not None:
    st.header("2. Processing Status")
    overall_status = proc_result.get("status", "FAILED")
    if overall_status == "COMPLETED":
        st.success(f"Processing Status: {overall_status}")
    elif overall_status in ("COMPLETED_WITH_WARNINGS", "DUPLICATE_SKIPPED"):
        st.warning(f"Processing Status: {overall_status}")
    else:
        st.error(f"Processing Status: {overall_status}")

    for st_entry in proc_result.get("stages") or []:
        step_name = st_entry.get("step")
        step_state = st_entry.get("status")
        step_msg = st_entry.get("message")
        if step_state == "PASS":
            st.markdown(f"- **PASS** — **{step_name}**: {step_msg}")
        elif step_state in ("WARN", "SKIPPED"):
            st.markdown(f"- **{step_state}** — **{step_name}**: {step_msg}")
        else:
            st.markdown(f"- **FAIL** — **{step_name}**: {step_msg}")

    eml_info = proc_result.get("email") or {}
    atts = proc_result.get("attachments") or []
    unsup = proc_result.get("unsupported_attachments") or []
    if eml_info or atts or unsup:
        with st.expander("Email & Attachment Details", expanded=True):
            if eml_info:
                st.markdown(
                    f"**Subject:** {eml_info.get('subject') or 'N/A'} | "
                    f"**From:** {eml_info.get('sender') or 'N/A'} | "
                    f"**Date:** {eml_info.get('date') or 'N/A'} | "
                    f"**Document ID:** `{eml_info.get('document_id')}` | "
                    f"**Chunks Created:** {eml_info.get('chunks_created', 0)}"
                )
            if atts:
                st.markdown("**Attachments:**")
                for att in atts:
                    fmt_badge = f" (`{att.get('file_format')}`)" if att.get("file_format") else ""
                    err_note = f" — error: {att.get('error')}" if att.get("error") else ""
                    st.markdown(
                        f"- `{att.get('original_filename')}`{fmt_badge} — scan: `{att.get('scan_status')}` | "
                        f"extraction: `{att.get('extraction_status')}` | "
                        f"chunks: `{att.get('chunks_created', 0)}` | "
                        f"doc_id: `{att.get('document_id')}`{err_note}"
                    )
            if unsup:
                st.markdown("**Skipped / Rejected Attachments:**")
                for item in unsup:
                    st.markdown(
                        f"- `{item.get('original_filename') or 'unnamed'}` (`{item.get('status')}`) — "
                        f"{item.get('reason')}"
                    )

    for warn in proc_result.get("warnings") or []:
        st.warning(warn)
    for err in proc_result.get("errors") or []:
        st.error(err)

st.markdown("---")

# --- 3. Ask Questions ---
st.header("3. Ask Questions")
question = st.text_area(
    "Ask a question about any indexed emails or documents:",
    placeholder="e.g. What was the latest supplier quotation, or what is allocated to TB(SC)?",
    height=90,
)

if st.button("Ask Question"):
    if not question.strip():
        st.warning("Please enter a question before submitting.")
    else:
        with st.spinner("Running metadata-aware hybrid search, context expansion, and grounded answer generation..."):
            st.session_state["last_qa_result"] = main.ask_question(question=question.strip(), top_k=5)

result = st.session_state.get("last_qa_result")
if result is not None:
    status = result.get("confidence_status", "INSUFFICIENT_EVIDENCE")
    if status == "SUPPORTED":
        st.success(f"Confidence Status: {status}")
    elif status == "PARTIALLY_SUPPORTED":
        st.warning(f"Confidence Status: {status}")
    else:
        st.error(f"Confidence Status: {status}")

    st.subheader("Answer")
    st.markdown(result.get("answer") or "")

    limitations = result.get("limitations") or []
    if limitations:
        st.subheader("Limitations & Extraction Warnings")
        for note in limitations:
            st.warning(note)

    # Normal user view: only grouped, human-readable supporting sources (no internal IDs/scores/roles)
    citations = result.get("citations") or []
    grouped_sources = result.get("grouped_citations")
    if grouped_sources is None and citations:
        grouped_sources = main.answer.build_grouped_citations(citations)
    if grouped_sources:
        st.subheader("Sources")
        for idx, src in enumerate(grouped_sources, 1):
            st.markdown(f"**{idx}.** {src.get('source_label')}")

    # Separated optional developer/debug diagnostics (preserves full underlying records untouched)
    retrieved = result.get("retrieved_chunks") or []
    if citations or retrieved:
        st.markdown("---")
        if st.checkbox("Show developer / debug evidence", value=False, key="show_dev_debug"):
            def _debug_loc_str(rec):
                srefs = rec.get("source_references") or {}
                rels = rec.get("relationships") or {}
                umeta = srefs.get("unit_metadata") or {}
                sheet_name = rels.get("sheet_name") or umeta.get("sheet_name")
                utype = str(umeta.get("unit_type") or "").strip().lower()
                dtype = str(rec.get("document_type") or srefs.get("file_format") or umeta.get("file_format") or "").strip().lower()
                if sheet_name or utype == "sheet":
                    label = sheet_name or f"Sheet {(rec.get('page_numbers') or ['?'])[0]}"
                    return f"sheet: `{label}`"
                if utype in ("document", "table") or dtype in ("docx", "csv", "txt", "md"):
                    sec = str(rec.get("section_title") or "").strip()
                    uname = str(umeta.get("unit_name") or dtype or utype or "unit")
                    return f"unit: `{uname}`" + (f" ({sec})" if sec and sec.lower() != uname.lower() else "")
                return f"pages: `{rec.get('page_numbers')}`"

            st.subheader("Developer / Debug Evidence")
            if citations:
                st.markdown("**Supporting Citation Traceability**")
                for idx, cit in enumerate(citations, 1):
                    qst = (cit.get("quality_status") or {}).get("extraction_status", "UNKNOWN")
                    st.markdown(
                        f"**{idx}. {cit.get('evidence_id')} — {cit.get('citation')}** — "
                        f"doc: `{cit.get('original_filename')}` (`{cit.get('document_id')}`) | "
                        f"{_debug_loc_str(cit)} | `chunk_id`: `{cit.get('chunk_id')}` | "
                        f"role: `{cit.get('context_role')}` | source: `{cit.get('retrieval_source')}` | "
                        f"RRF: `{cit.get('rrf_score')}` | extraction: `{qst}`"
                    )
            if retrieved:
                with st.expander(f"Inspect Raw Retrieved Evidence ({len(retrieved)} chunks)", expanded=False):
                    for r in retrieved:
                        st.markdown(
                            f"**{r.get('chunk_id')}** (`{r.get('original_filename')}`, {_debug_loc_str(r)}, "
                            f"type `{r.get('content_type')}`, RRF `{r.get('rrf_score')}`)"
                        )
                        st.text((r.get("content") or "")[:1200])
                        st.markdown("---")
