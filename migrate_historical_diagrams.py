"""Idempotent, checkpoint-resumable migration for historical PostgreSQL diagram chunks."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

import chunker
import database
import diagram_extractor
import document_processor


DEFAULT_CHECKPOINT_PATH = Path("data/migrations/diagram_migration_checkpoint.json")


def find_historical_visual_chunks(env_path=None) -> list[dict[str, Any]]:
    """Query PostgreSQL for all visual chunks and their migration readiness metadata."""
    conn = database.get_connection(env_path=env_path)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.document_id, d.original_filename, c.chunk_id, c.chunk_type,
                       c.page_numbers, c.source_references, c.relationships,
                       jsonb_array_length(c.bounding_boxes) AS bbox_count
                FROM chunks c
                JOIN documents d ON d.document_id = c.document_id
                WHERE c.content_type = 'visual'
                ORDER BY c.document_id, c.page_numbers, c.chunk_id;
                """
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        conn.close()


def _load_checkpoint(path: Path) -> dict[str, Any]:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"completed_keys": [], "records": {}}


def _save_checkpoint(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    chunker.atomic_write_json(path, state)


def migrate_historical_diagrams(
    *,
    env_path=None,
    checkpoint_path: str | Path = DEFAULT_CHECKPOINT_PATH,
    force: bool = False,
    dry_run: bool = False,
    target_pages: list[int] | None = None,
) -> dict[str, Any]:
    """Migrate eligible historical diagram_group records to the enhanced diagram representation.

    - Preserves original extracted_pages and rendered_pages files and hashes.
    - Preserves unrelated text/table chunks on migrated pages.
    - Supports safe recovery via checkpoint_path if interrupted.
    """
    cp_path = Path(checkpoint_path)
    state = _load_checkpoint(cp_path)
    completed = set(state.get("completed_keys") or [])

    rows = find_historical_visual_chunks(env_path=env_path)
    report: dict[str, Any] = {
        "total_visual_chunks_inspected": len(rows),
        "eligible": [],
        "migrated": [],
        "skipped": [],
        "failed": [],
        "unresolved": [],
    }

    for row in rows:
        doc_id = row["document_id"]
        cid = row["chunk_id"]
        ctype = row["chunk_type"]
        pages = row["page_numbers"] or []
        pg = int(pages[0]) if pages else None

        if target_pages is not None and pg not in target_pages:
            report["skipped"].append({"chunk_id": cid, "page": pg, "reason": "outside_target_pages"})
            continue

        if ctype != "diagram_group":
            report["skipped"].append({"chunk_id": cid, "page": pg, "chunk_type": ctype, "reason": "non_diagram_visual_chunk"})
            continue

        rels = row.get("relationships") or {}
        srefs = row.get("source_references") or {}
        already_rich = (
            ("connectors" in rels)
            and ("printed_page_number" in srefs)
            and (int(row.get("bbox_count") or 0) > 1)
        )
        ckpt_key = f"{doc_id}:p{pg:03d}:{cid}"

        if not force and (already_rich or ckpt_key in completed):
            report["skipped"].append({"chunk_id": cid, "page": pg, "reason": "already_migrated_or_checkpointed"})
            continue

        report["eligible"].append({"chunk_id": cid, "document_id": doc_id, "page": pg})

        if pg is None:
            report["failed"].append({"chunk_id": cid, "page": pg, "error": "Missing page number"})
            continue

        canon_path = Path(f"data/canonical_dataset/pages/page_{pg:03d}.json")
        ext_path = Path(f"data/extracted_pages/page_{pg:03d}.json")
        if not canon_path.is_file():
            report["failed"].append({"chunk_id": cid, "page": pg, "error": f"Missing canonical file {canon_path}"})
            continue

        try:
            canon = json.loads(canon_path.read_text(encoding="utf-8"))
            ext = json.loads(ext_path.read_text(encoding="utf-8")) if ext_path.is_file() else {}
            img_path = (canon.get("source_selection") or {}).get("canonical_image_path")
            if not img_path or not Path(img_path).is_file():
                img_path = str(Path(f"data/rendered_pages/page_{pg:03d}.png").resolve())
            if not Path(img_path).is_file():
                report["failed"].append({"chunk_id": cid, "page": pg, "error": f"Missing image {img_path}"})
                continue

            ocr_items = ext.get("visual_items") or []
            diag = diagram_extractor.analyze_diagram_image(img_path, ocr_items=ocr_items, pdf_page_position=pg)
            if diag.get("error"):
                report["failed"].append({"chunk_id": cid, "page": pg, "error": diag["error"]})
                continue

            canon["page_references"] = diag["page_references"]
            vrec_like = {
                "items": ocr_items,
                "grouped_blocks": [
                    {"text": e["exact_text"] or "", "bbox": e["bbox_px"]}
                    for e in diag["elements"]
                    if e.get("exact_text")
                ],
            }
            vdm = document_processor.extract_visual_diagram_metadata(img_path, vrec_like)
            canon.setdefault("quality_and_uncertainty", {})["visual_diagram_metadata"] = vdm

            vr_list = canon.get("gemini_reconstructions") or []
            if vr_list:
                vr = vr_list[0]
                vr["expected_kind"] = "diagram"
                vr["visual_elements"] = diag["elements"]
                vr["connectors"] = diag["connectors"]
                vr["relationships"] = diag["relationships"]
                vr["sections"] = diag["sections"]
                vr["alignment_groups"] = diag["alignment_groups"]
                vr["page_coordinate_system"] = "rendered_page_pixels"
                vr["element_bbox_coordinate_system"] = "rendered_page_pixels_and_normalized_0_1000"
                vr["uncertain_items"] = [
                    r["evidence"] for r in diag["relationships"] if r.get("relationship_type") == "uncertain"
                ]

            page_chunks = chunker.chunk_single_page(canon)[0]
            diag_chunks = [c for c in page_chunks if c.get("content_type") == "visual"]
            unres_conns = [c for c in diag["connectors"] if c.get("unresolved_endpoints")]

            if not dry_run:
                chunker.atomic_write_json(canon_path, canon)
                chunker.atomic_write_json(
                    Path(f"data/chunks/pages/page_{pg:03d}_chunks.json"),
                    {
                        "physical_page_number": pg,
                        "page_references": diag["page_references"],
                        "chunking_version": chunker.CHUNKING_VERSION,
                        "chunks_count": len(page_chunks),
                        "chunks": page_chunks,
                    },
                )
                pg_res = database.update_chunks_for_pages(doc_id, [pg], page_chunks, env_path=env_path)
                completed.add(ckpt_key)
                state["completed_keys"] = sorted(completed)
                state.setdefault("records", {})[ckpt_key] = {
                    "migrated_at": datetime.now(timezone.utc).isoformat(),
                    "upserted_count": pg_res["upserted_count"],
                    "deleted_stale_count": pg_res["deleted_stale_count"],
                    "elements": len(diag["elements"]),
                    "connectors": len(diag["connectors"]),
                    "unresolved_connectors": len(unres_conns),
                    "pdf_page_position": diag["page_references"]["pdf_page_position"],
                    "printed_page_number": diag["page_references"]["printed_page_number"],
                }
                _save_checkpoint(cp_path, state)

            report["migrated"].append({
                "chunk_id": diag_chunks[0]["chunk_id"] if diag_chunks else cid,
                "document_id": doc_id,
                "page": pg,
                "printed_page_number": diag["page_references"]["printed_page_number"],
                "elements": len(diag["elements"]),
                "connectors": len(diag["connectors"]),
                "sections": len(diag["sections"]),
                "relationships": len(diag["relationships"]),
            })
            if unres_conns:
                report["unresolved"].append({
                    "page": pg,
                    "chunk_id": diag_chunks[0]["chunk_id"] if diag_chunks else cid,
                    "unresolved_connectors": [
                        {"connector_id": u["connector_id"], "unresolved_endpoints": u["unresolved_endpoints"]}
                        for u in unres_conns
                    ],
                })
        except Exception as exc:
            report["failed"].append({"chunk_id": cid, "page": pg, "error": f"{type(exc).__name__}: {exc}"})

    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate historical diagram chunks in PostgreSQL.")
    parser.add_argument("--force", action="store_true", help="Reprocess even if already migrated/checkpointed.")
    parser.add_argument("--dry-run", action="store_true", help="Inspect and build without writing to DB or disk.")
    args = parser.parse_args()
    res = migrate_historical_diagrams(force=args.force, dry_run=args.dry_run)
    print(json.dumps(res, indent=2))
