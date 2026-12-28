"""Controlled, cached live Gemini evaluation for diagram QA using existing answer.py & search.py.

Never prints or stores API keys. Reuses existing Gemini credentials and caches every
response in data/evaluations/live_diagram_qa_cache.json to avoid duplicate API calls.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

import answer
import database
import gemini_vision
import search


DEFAULT_CACHE_PATH = Path("data/evaluations/live_diagram_qa_cache.json")

# Manually verified expected answers derived from original images (page_065.png, page_076.png)
# and persisted PostgreSQL structured records. NEVER generated from model output.
EVAL_QUESTIONS: list[dict[str, Any]] = [
    {
        "eval_id": "Q1_connected_entities_fig12",
        "category": "connected_entities",
        "target_pdf_page": 76,
        "target_printed_page": "75",
        "question": "In Figure 12 (Risk management framework), which committees are directly connected by a connector line to Treasury Board (Sub-Committee), and how are Audit and Risk Committee and Operating Committee connected to Executive Management Board?",
        "expected_answer": (
            "Treasury Board (Sub-Committee) (el_07) has a direct vertical line to Treasury Board (el_06) above it "
            "and a direct vertical line to Executive Management Board (el_09) below it. It is NOT directly connected "
            "to Audit and Risk Committee (el_08) or Operating Committee (el_10). Instead, Audit and Risk Committee (el_08) "
            "and Operating Committee (el_10) are connected to Executive Management Board (el_09) via horizontal undirected lines."
        ),
        "must_include": ["Executive Management Board", "Audit and Risk Committee", "Operating Committee"],
        "must_not_claim": [],
        "expects_uncertainty": False,
    },
    {
        "eval_id": "Q2_reporting_comm_fig12",
        "category": "reporting_and_communication",
        "target_pdf_page": 76,
        "target_printed_page": "75",
        "question": "In Figure 12, where do the vertical connector lines descending from Executive Management Board and the upper Operating Committee terminate?",
        "expected_answer": (
            "Both vertical lines pass behind the Monitoring & Reporting section banner (el_11) and terminate at "
            "'Quarterly risk note to HMT Boards (EMB and TB(SC))' (el_13), not at the Monitoring & Reporting banner itself."
        ),
        "must_include": ["Quarterly risk note to HMT Boards"],
        "must_not_claim": [],
        "expects_uncertainty": False,
    },
    {
        "eval_id": "Q3_shared_junction_fig12",
        "category": "shared_connector_junction",
        "target_pdf_page": 76,
        "target_printed_page": "75",
        "question": "In Figure 12, what does the shared bus junction connector under 'Quarterly risk note to HMT Boards (EMB and TB(SC))' connect to?",
        "expected_answer": (
            "The shared bus junction (conn_07) links 'Quarterly risk note to HMT Boards (EMB and TB(SC))' (el_13) to five "
            "boxes: Fiscal Risk Group (el_14), Economic Risk Group (el_15), Operating Committee (el_16), "
            "People Committee (el_17), and Strategy & Delivery Forum (el_18)."
        ),
        "must_include": ["Fiscal Risk Group", "Economic Risk Group", "Operating Committee", "People Committee", "Strategy & Delivery Forum"],
        "must_not_claim": [],
        "expects_uncertainty": False,
    },
    {
        "eval_id": "Q4_section_containment_fig12",
        "category": "section_containment",
        "target_pdf_page": 76,
        "target_printed_page": "75",
        "question": "In Figure 12, which elements are contained inside the 'Strategic objectives and enablers' section container?",
        "expected_answer": (
            "Container el_21 (banner 'Strategic objectives and enablers', el_20) contains five boxes: "
            "Deliver economic growth and raise living standards in every region and nation of the UK (el_24), "
            "Build and maintain strong public finances... (el_25), Deliver economic and financial stability... (el_26), "
            "Assurance against Group financial, corporate and people risk(s) (el_22), and "
            "Arm's Length Bodies risk framework – heat map process (el_23)."
        ),
        "must_include": ["Deliver economic growth", "strong public finances", "financial stability", "Assurance against Group", "Arm's Length Bodies"],
        "must_not_claim": [],
        "expects_uncertainty": False,
    },
    {
        "eval_id": "Q5_arrow_direction_fig11",
        "category": "arrow_direction",
        "target_pdf_page": 65,
        "target_printed_page": "64",
        "question": "In Figure 11 (The Treasury Board and its committees), what is the detected arrow direction between Treasury Board and Executive Management Board, and between Executive Management Board and People Committee (PC)?",
        "expected_answer": (
            "Between Treasury Board (el_07) and Executive Management Board (el_11), conn_02 is a bidirectional arrow (up, down). "
            "Between Executive Management Board (el_11) and People Committee (PC) (el_13), conn_04 is a downward arrow "
            "(source_to_target, down_arrow_at_target)."
        ),
        "must_include": ["bidirectional", "People Committee"],
        "must_not_claim": [],
        "expects_uncertainty": False,
    },
    {
        "eval_id": "Q6_uncertain_connectors_fig12",
        "category": "uncertain_connectors",
        "target_pdf_page": 76,
        "target_printed_page": "75",
        "question": "In Figure 12, are there any connectors with unresolved or uncertain endpoints? If so, identify the connector ID and attached element.",
        "expected_answer": (
            "Yes. Connector conn_09 (diagonal_line) attached to el_27 ('HMT Director-led Groups' quarterly risk note...') "
            "has an unresolved target endpoint and is marked uncertain."
        ),
        "must_include": ["conn_09", "el_27"],
        "must_not_claim": [],
        "expects_uncertainty": True,
    },
    {
        "eval_id": "Q7_duplicate_labels_fig12",
        "category": "duplicate_element_labels",
        "target_pdf_page": 76,
        "target_printed_page": "75",
        "question": "In Figure 12, how many separate boxes are labeled 'Operating Committee', and what are their element IDs and containing sections?",
        "expected_answer": (
            "There are two visually distinct boxes labeled 'Operating Committee': "
            "el_10 inside container el_05 (HMT Senior Leadership section) and "
            "el_16 inside container el_12 (Monitoring & Reporting section)."
        ),
        "must_include": ["el_10", "el_16"],
        "must_not_claim": [],
        "expects_uncertainty": False,
    },
    {
        "eval_id": "Q8_strategic_objectives_fig12",
        "category": "strategic_objectives",
        "target_pdf_page": 76,
        "target_printed_page": "75",
        "question": "In Figure 12, which of the five boxes in the 'Strategic objectives and enablers' section are connected by the bottom shared bus junction to the red banner 'HMT Director-led Groups' quarterly risk note'?",
        "expected_answer": (
            "Three boxes are connected by shared bus junction conn_08 to bottom banner el_27: "
            "el_24 (Deliver economic growth...), el_25 (Build and maintain strong public finances...), "
            "and el_26 (Deliver economic and financial stability...)."
        ),
        "must_include": ["el_24", "el_25", "el_26"],
        "must_not_claim": [],
        "expects_uncertainty": False,
    },
    {
        "eval_id": "Q9_page_references_fig12",
        "category": "page_references",
        "target_pdf_page": 76,
        "target_printed_page": "75",
        "question": "Which PDF page position and which printed document page number contain Figure 12 (Risk management framework)?",
        "expected_answer": "PDF page position 76 (1-based) and printed document page number 75.",
        "must_include": ["76", "75"],
        "must_not_claim": [],
        "expects_uncertainty": False,
    },
]


def _load_cache(path: Path) -> dict[str, Any]:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"entries": {}}


def _save_cache(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _fetch_diagram_chunk_for_page(pdf_page: int) -> dict[str, Any]:
    conn = database.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.chunk_id, c.parent_id, c.document_id, d.original_filename,
                       d.document_type, c.content_type, c.chunk_type, c.content,
                       c.section_title, c.section_path, c.page_numbers,
                       c.source_element_ids, c.source_references, c.bounding_boxes,
                       c.relationships, c.quality_status, c.extraction_provenance
                FROM chunks c
                JOIN documents d ON d.document_id = c.document_id
                WHERE c.chunk_type = 'diagram_group' AND %s = ANY(c.page_numbers)
                LIMIT 1;
                """,
                (int(pdf_page),),
            )
            row = cur.fetchone()
            if not row:
                raise RuntimeError(f"No diagram_group chunk found for PDF page {pdf_page}")
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        conn.close()


def _check_grounding_fields(chunk: dict[str, Any]) -> dict[str, bool]:
    bundle = answer.prepare_evidence_bundle([chunk])
    txt = bundle["evidence_prompt_text"]
    srefs = chunk.get("source_references") or {}
    rels = chunk.get("relationships") or {}
    return {
        "has_element_ids": "el_" in txt,
        "has_bboxes_count": "elements_with_spatial_bboxes=" in txt,
        "has_connectors": "Connectors:" in txt or "connectors=" in txt,
        "has_arrowhead_or_direction": ("dir=" in txt) or ("directed_connectors=" in txt),
        "has_sections": "Sections:" in txt or "sections=" in txt,
        "has_visual_relationships": "Relationships:" in txt,
        "has_unresolved_endpoints": ("unresolved=" in txt) if any(c.get("unresolved_endpoints") for c in (rels.get("connectors") or [])) else True,
        "has_pdf_page_position": f"pdf_page_position={srefs.get('pdf_page_position')}" in txt,
        "has_printed_page_number": f"printed_page_number={srefs.get('printed_page_number')}" in txt,
    }


def _auto_check_answer(spec: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    ans_text = str(res.get("answer") or "")
    ans_low = ans_text.lower()
    hits = [m for m in spec["must_include"] if m.lower() in ans_low]
    misses = [m for m in spec["must_include"] if m.lower() not in ans_low]
    cits = res.get("grouped_citations") or []
    cit_ok = any(
        spec["target_pdf_page"] in (c.get("page_numbers") or [])
        and spec["target_printed_page"] in [str(x) for x in (c.get("printed_page_numbers") or [])]
        for c in cits
    )
    unc_noted = any(
        w in ans_low for w in ("uncertain", "unresolved", "partial", "cannot be determined")
    ) or bool(res.get("confidence_status") == "PARTIALLY_SUPPORTED")
    return {
        "must_include_hits": hits,
        "must_include_misses": misses,
        "citation_ok": cit_ok,
        "citation_labels": [c.get("source_label") for c in cits],
        "uncertainty_communicated": unc_noted,
        "confidence_status": res.get("confidence_status"),
        "api_called": (res.get("generation_metadata") or {}).get("api_called"),
        "error_category": (res.get("generation_metadata") or {}).get("error_category"),
        "token_usage": (res.get("generation_metadata") or {}).get("total_token_count"),
    }


def run_evaluation(
    *,
    credential_label: str = "KEY_1",
    cache_path: Path = DEFAULT_CACHE_PATH,
    force_refresh: bool = False,
) -> dict[str, Any]:
    cache = _load_cache(cache_path)
    entries = cache.setdefault("entries", {})
    results: list[dict[str, Any]] = []

    for spec in EVAL_QUESTIONS:
        chunk = _fetch_diagram_chunk_for_page(spec["target_pdf_page"])
        grounding = _check_grounding_fields(chunk)
        cache_key = hashlib.sha256(
            f"{spec['eval_id']}|{spec['question']}|{chunk['chunk_id']}|{gemini_vision.MODEL_NAME}".encode("utf-8")
        ).hexdigest()[:20]

        if not force_refresh and cache_key in entries:
            res = entries[cache_key]["result"]
            from_cache = True
        else:
            res = answer.answer_question(
                spec["question"],
                retrieved_chunks_override=[chunk],
                enable_context_expansion=False,
                credential_label=credential_label,
            )
            # Strip retrieved_chunks body from cache to keep cache compact and secret-free
            slim_res = {k: v for k, v in res.items() if k != "retrieved_chunks"}
            slim_res["retrieved_chunk_ids"] = [c.get("chunk_id") for c in (res.get("retrieved_chunks") or [])]
            if (res.get("generation_metadata") or {}).get("error_category") is None:
                entries[cache_key] = {
                    "eval_id": spec["eval_id"],
                    "cached_at": datetime.now(timezone.utc).isoformat(),
                    "result": slim_res,
                }
                _save_cache(cache_path, cache)
            res = slim_res
            from_cache = False

        checks = _auto_check_answer(spec, res)
        results.append({
            "eval_id": spec["eval_id"],
            "category": spec["category"],
            "question": spec["question"],
            "expected_answer": spec["expected_answer"],
            "actual_answer": res.get("answer"),
            "from_cache": from_cache,
            "grounding_checks": grounding,
            "auto_checks": checks,
            "limitations": res.get("limitations") or [],
        })

        # Respect quota rules: stop immediately on HTTP 429
        if checks.get("error_category") == "QUOTA_EXHAUSTED":
            print(f"Stopping evaluation early due to QUOTA_EXHAUSTED on {credential_label}.")
            break

    out = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "credential_label": credential_label,
        "total_questions": len(EVAL_QUESTIONS),
        "completed": len(results),
        "results": results,
    }
    report_path = Path("data/evaluations/live_diagram_qa_report.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run cached live Gemini diagram QA evaluation.")
    parser.add_argument("--credential", default="KEY_1")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    report = run_evaluation(credential_label=args.credential, force_refresh=args.force)
    for r in report["results"]:
        ac = r["auto_checks"]
        print(f"=== {r['eval_id']} (cache={r['from_cache']}) ===")
        print(f"  conf={ac['confidence_status']} | cit_ok={ac['citation_ok']} | unc={ac['uncertainty_communicated']} | err={ac['error_category']} | tokens={ac['token_usage']}")
        print(f"  hits={ac['must_include_hits']} | misses={ac['must_include_misses']}")
        print(f"  actual: {str(r['actual_answer'])[:280].replace(chr(10), ' ')}")
