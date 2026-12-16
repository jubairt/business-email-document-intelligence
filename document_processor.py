"""PDF page rendering, validation, manifest generation, and adaptive page profiling."""

from collections import Counter
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
from importlib import metadata as importlib_metadata
import json
import os
from pathlib import Path
import re
import time

import pymupdf


def calculate_sha256(file_path):
    """Calculate the SHA-256 hash of a file in 64 KB chunks."""
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            sha256.update(chunk)
    return sha256.hexdigest()


def resolve_project_path(target_path):
    """Resolve a path relative to this script's project directory if not absolute."""
    project_dir = Path(__file__).resolve().parent
    p = Path(target_path)
    if p.is_absolute():
        return p.resolve()
    return (project_dir / p).resolve()


def validate_pdf(pdf_path):
    """Check whether the PDF exists, opens safely, and return page count and metadata."""
    resolved_path = resolve_project_path(pdf_path)
    info = {
        "valid": False,
        "file_path": str(resolved_path),
        "filename": resolved_path.name,
        "sha256": None,
        "page_count": 0,
        "metadata": {},
        "error": None,
    }

    if not resolved_path.exists():
        info["error"] = f"PDF file does not exist: {resolved_path}"
        return info

    if not resolved_path.is_file():
        info["error"] = f"PDF path is not a file: {resolved_path}"
        return info

    try:
        info["sha256"] = calculate_sha256(resolved_path)
    except Exception as exc:
        info["error"] = f"Could not read PDF bytes: {exc}"
        return info

    doc = None
    try:
        doc = pymupdf.open(str(resolved_path))
        if doc.is_encrypted and not doc.authenticate(""):
            info["error"] = "PDF is encrypted and cannot be opened without a password."
            return info

        info["page_count"] = len(doc)
        info["metadata"] = dict(doc.metadata or {})
        if info["page_count"] <= 0:
            info["error"] = "PDF contains 0 pages."
            return info

        info["valid"] = True
    except Exception as exc:
        info["error"] = f"Failed to open or read PDF: {exc}"
    finally:
        if doc is not None:
            doc.close()

    return info


def render_pdf_pages(pdf_path, output_dir=None, dpi=200):
    """
    Render every physical page of a PDF to PNG images, one page at a time.

    Saves a manifest.json file inside output_dir and returns the manifest dict.
    """
    project_dir = Path(__file__).resolve().parent
    resolved_pdf = resolve_project_path(pdf_path)

    if output_dir is None:
        resolved_out = (project_dir / "data" / "rendered_pages").resolve()
    else:
        resolved_out = resolve_project_path(output_dir)

    resolved_out.mkdir(parents=True, exist_ok=True)
    manifest_path = resolved_out / "manifest.json"

    validation = validate_pdf(resolved_pdf)
    manifest = {
        "original_pdf_filename": validation["filename"],
        "original_pdf_path": validation["file_path"],
        "original_pdf_sha256": validation["sha256"],
        "output_dir": str(resolved_out),
        "manifest_path": str(manifest_path),
        "dpi": dpi,
        "total_physical_pages": validation["page_count"],
        "rendered_count": 0,
        "failed_count": 0,
        "success": False,
        "error": validation["error"],
        "pages": [],
    }

    if not validation["valid"]:
        with open(manifest_path, "w", encoding="utf-8") as mf:
            json.dump(manifest, mf, indent=2)
        return manifest

    zoom = dpi / 72.0
    matrix = pymupdf.Matrix(zoom, zoom)

    doc = None
    try:
        doc = pymupdf.open(str(resolved_pdf))
        total_pages = len(doc)

        # Render one page at a time to keep RAM usage low on 8 GB systems
        for page_index in range(total_pages):
            page_number = page_index + 1
            image_filename = f"page_{page_number:03d}.png"
            image_path = resolved_out / image_filename

            page_record = {
                "page_number": page_number,
                "image_filename": image_filename,
                "image_path": str(image_path),
                "width": None,
                "height": None,
                "status": "FAILED",
                "error": None,
            }

            pix = None
            try:
                page = doc.load_page(page_index)
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                pix.save(str(image_path))
                page_record["width"] = pix.width
                page_record["height"] = pix.height
                page_record["status"] = "RENDERED"
                manifest["rendered_count"] += 1
            except Exception as exc:
                page_record["error"] = str(exc)
                manifest["failed_count"] += 1
            finally:
                # Release pixmap memory immediately after each page
                pix = None

            manifest["pages"].append(page_record)
    except Exception as exc:
        manifest["error"] = f"Error during rendering loop: {exc}"
    finally:
        if doc is not None:
            doc.close()

    manifest["success"] = (
        manifest["error"] is None
        and manifest["failed_count"] == 0
        and manifest["rendered_count"] == manifest["total_physical_pages"]
    )

    with open(manifest_path, "w", encoding="utf-8") as mf:
        json.dump(manifest, mf, indent=2)

    return manifest


def get_directory_size_bytes(folder_path):
    """Calculate total size in bytes of PNG images in folder_path."""
    total = 0
    for item in Path(folder_path).glob("page_*.png"):
        total += item.stat().st_size
    return total


def get_peak_memory_mb():
    """Return peak process working-set RAM in MB on Windows using ctypes."""
    try:
        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(
            handle, ctypes.byref(counters), counters.cb
        ):
            return round(counters.PeakWorkingSetSize / (1024 * 1024), 2)
    except Exception:
        pass
    return None


def round_bbox(rect):
    """Convert a PyMuPDF Rect or 4-tuple into a rounded [x0, y0, x1, y1] list."""
    return [round(float(rect[0]), 2), round(float(rect[1]), 2), round(float(rect[2]), 2), round(float(rect[3]), 2)]


def sum_rect_area_ratio(rects, page_area):
    """Approximate coverage ratio of bounding boxes relative to page area (clamped to 1.0)."""
    if page_area <= 0 or not rects:
        return 0.0
    total_area = 0.0
    for r in rects:
        width = max(0.0, float(r[2]) - float(r[0]))
        height = max(0.0, float(r[3]) - float(r[1]))
        total_area += width * height
    return round(min(1.0, total_area / page_area), 4)


def classify_page_characteristics(obs):
    """
    Assign multi-label page characteristics and recommended extraction methods.

    These are initial observations only, not proof that all content has been understood.
    """
    classifications = []
    observations = []
    suggested_methods = []

    char_count = obs["native_char_count"]
    font_count = obs["font_count"]
    img_count = obs["image_count"]
    img_cov = obs["image_coverage_ratio"]
    draw_count = obs["drawing_count"]
    draw_cov = obs["drawing_coverage_ratio"]

    has_native = char_count >= 50 or (char_count > 0 and font_count > 0)
    has_images = img_count > 0
    has_heavy_vectors = draw_count >= 100 or (draw_count > 0 and char_count == 0)

    if has_native:
        classifications.append("NATIVE_TEXT")

    if char_count == 0 and has_images and img_cov >= 0.50:
        classifications.append("SCANNED_IMAGE")

    if has_images and (img_cov >= 0.25 or img_count >= 3):
        classifications.append("IMAGE_HEAVY")

    if has_heavy_vectors:
        classifications.append("VECTOR_HEAVY")

    active_modalities = sum([1 if has_native else 0, 1 if has_images else 0, 1 if has_heavy_vectors else 0])
    if active_modalities >= 2:
        classifications.append("MIXED_CONTENT")

    if char_count == 0 and img_count == 0 and draw_count == 0:
        classifications.append("POSSIBLY_BLANK")
        observations.append("no_text_images_or_drawings_detected")

    if not classifications:
        classifications.append("UNKNOWN")

    if obs["rotation_metadata"] != 0:
        observations.append(f"pdf_rotation_metadata_{obs['rotation_metadata']}")

    if obs["unusual_dimensions"]:
        observations.append("unusual_page_dimensions")

    if char_count == 0 and (has_images or draw_count > 0):
        observations.append("no_native_text_layer_visual_rotation_possible")

    # Recommend extraction methods without executing them
    if "NATIVE_TEXT" in classifications and "VECTOR_HEAVY" not in classifications and "IMAGE_HEAVY" not in classifications:
        suggested_methods.append("NATIVE_TEXT_EXTRACTION")

    if char_count == 0 and ("VECTOR_HEAVY" in classifications or "SCANNED_IMAGE" in classifications or has_images):
        suggested_methods.append("OCR_WITH_ORIENTATION_CHECK")

    if "VECTOR_HEAVY" in classifications or "MIXED_CONTENT" in classifications:
        suggested_methods.append("TABLE_AND_LAYOUT_ANALYSIS")

    if "IMAGE_HEAVY" in classifications or ("MIXED_CONTENT" in classifications and has_images):
        suggested_methods.append("VISUAL_CHART_OR_VLM_INSPECTION")

    if "POSSIBLY_BLANK" in classifications or "UNKNOWN" in classifications:
        suggested_methods.append("MANUAL_OR_BLANK_VERIFICATION")

    return classifications, observations, suggested_methods


def profile_single_page(page, page_number, dominant_dims=None, max_drawing_bboxes=50):
    """Inspect one PDF page and return its structural observations and classifications."""
    rect = page.rect
    width_pt = round(float(rect.width), 2)
    height_pt = round(float(rect.height), 2)
    page_area = max(1.0, float(rect.width) * float(rect.height))

    if width_pt > height_pt:
        orientation = "landscape"
    elif height_pt > width_pt:
        orientation = "portrait"
    else:
        orientation = "square"

    unusual_dims = False
    if dominant_dims is not None:
        unusual_dims = (width_pt, height_pt) != dominant_dims

    rotation_metadata = int(page.rotation or 0)

    # Native text and text block bounding boxes
    raw_text = page.get_text("text") or ""
    native_char_count = len(raw_text.strip())
    fonts = page.get_fonts()
    raw_blocks = page.get_text("blocks") or []
    text_bboxes = []
    for blk in raw_blocks:
        # Block tuple: (x0, y0, x1, y1, text, block_no, block_type); block_type 0 = text
        if len(blk) >= 7 and blk[6] == 0 and str(blk[4]).strip():
            text_bboxes.append(round_bbox(blk[:4]))

    # Image count and image bounding boxes
    image_infos = page.get_image_info(xrefs=True) or []
    image_bboxes = [round_bbox(info["bbox"]) for info in image_infos if "bbox" in info]

    # Vector drawing count and bounding boxes (keep bounded sample + full union bbox)
    drawings = page.get_drawings() or []
    drawing_rects = [d["rect"] for d in drawings if d.get("rect") is not None]
    drawing_bboxes = [round_bbox(r) for r in drawing_rects[:max_drawing_bboxes]]

    drawing_union_bbox = None
    if drawing_rects:
        ux0 = min(float(r[0]) for r in drawing_rects)
        uy0 = min(float(r[1]) for r in drawing_rects)
        ux1 = max(float(r[2]) for r in drawing_rects)
        uy1 = max(float(r[3]) for r in drawing_rects)
        drawing_union_bbox = round_bbox((ux0, uy0, ux1, uy1))

    text_cov = sum_rect_area_ratio(text_bboxes, page_area)
    img_cov = sum_rect_area_ratio(image_bboxes, page_area)
    draw_cov = sum_rect_area_ratio([drawing_union_bbox], page_area) if drawing_union_bbox else 0.0
    content_density = round(min(1.0, text_cov + img_cov + draw_cov), 4)

    appears_blank = (native_char_count == 0 and len(image_bboxes) == 0 and len(drawings) == 0)

    obs = {
        "page_number": page_number,
        "width_pt": width_pt,
        "height_pt": height_pt,
        "orientation": orientation,
        "unusual_dimensions": unusual_dims,
        "rotation_metadata": rotation_metadata,
        "has_native_text": native_char_count > 0,
        "native_char_count": native_char_count,
        "font_count": len(fonts),
        "text_block_count": len(text_bboxes),
        "text_bboxes": text_bboxes,
        "image_count": len(image_bboxes),
        "image_bboxes": image_bboxes,
        "image_coverage_ratio": img_cov,
        "drawing_count": len(drawings),
        "drawing_union_bbox": drawing_union_bbox,
        "drawing_bboxes": drawing_bboxes,
        "drawing_bboxes_truncated": len(drawings) > max_drawing_bboxes,
        "drawing_coverage_ratio": draw_cov,
        "text_coverage_ratio": text_cov,
        "content_density": content_density,
        "appears_blank": appears_blank,
        "status": "PROFILED",
        "error": None,
    }

    classifications, notes, suggested = classify_page_characteristics(obs)
    obs["classifications"] = classifications
    obs["observations"] = notes
    obs["suggested_extraction_methods"] = suggested
    return obs


def profile_pdf(pdf_path, output_path=None):
    """
    Inspect every physical page of a PDF one page at a time and save a JSON profile report.

    Does not run OCR, call external APIs, or modify the original PDF or rendered PNGs.
    """
    start_time = time.perf_counter()
    project_dir = Path(__file__).resolve().parent
    resolved_pdf = resolve_project_path(pdf_path)

    if output_path is None:
        resolved_out = (project_dir / "data" / "pdf_profile_report.json").resolve()
    else:
        resolved_out = resolve_project_path(output_path)

    resolved_out.parent.mkdir(parents=True, exist_ok=True)
    validation = validate_pdf(resolved_pdf)

    report = {
        "original_pdf_filename": validation["filename"],
        "original_pdf_path": validation["file_path"],
        "original_pdf_sha256": validation["sha256"],
        "report_path": str(resolved_out),
        "total_physical_pages": validation["page_count"],
        "profiled_count": 0,
        "failed_count": 0,
        "classification_counts": {},
        "dominant_dimensions_pt": None,
        "elapsed_seconds": 0.0,
        "peak_ram_mb": None,
        "success": False,
        "error": validation["error"],
        "pages": [],
    }

    if not validation["valid"]:
        report["elapsed_seconds"] = round(time.perf_counter() - start_time, 3)
        report["peak_ram_mb"] = get_peak_memory_mb()
        with open(resolved_out, "w", encoding="utf-8") as rf:
            json.dump(report, rf, indent=2)
        return report

    doc = None
    class_counter = Counter()
    try:
        doc = pymupdf.open(str(resolved_pdf))
        total_pages = len(doc)

        # Quick lightweight pass to find dominant page dimensions
        dim_counts = Counter(
            (round(float(doc.load_page(i).rect.width), 2), round(float(doc.load_page(i).rect.height), 2))
            for i in range(total_pages)
        )
        dominant_dims = dim_counts.most_common(1)[0][0] if dim_counts else None
        report["dominant_dimensions_pt"] = list(dominant_dims) if dominant_dims else None

        # Profile one page at a time to keep RAM usage low
        for page_index in range(total_pages):
            page_number = page_index + 1
            try:
                page = doc.load_page(page_index)
                page_obs = profile_single_page(page, page_number, dominant_dims=dominant_dims)
                report["profiled_count"] += 1
                for label in page_obs["classifications"]:
                    class_counter[label] += 1
            except Exception as exc:
                page_obs = {
                    "page_number": page_number,
                    "status": "FAILED",
                    "error": str(exc),
                    "classifications": ["UNKNOWN"],
                    "observations": ["inspection_failed"],
                    "suggested_extraction_methods": ["MANUAL_OR_BLANK_VERIFICATION"],
                }
                report["failed_count"] += 1
                class_counter["UNKNOWN"] += 1

            report["pages"].append(page_obs)
    except Exception as exc:
        report["error"] = f"Error during PDF profiling: {exc}"
    finally:
        if doc is not None:
            doc.close()

    report["classification_counts"] = dict(sorted(class_counter.items()))
    report["elapsed_seconds"] = round(time.perf_counter() - start_time, 3)
    report["peak_ram_mb"] = get_peak_memory_mb()
    report["success"] = (
        report["error"] is None
        and report["failed_count"] == 0
        and report["profiled_count"] == report["total_physical_pages"]
    )

    with open(resolved_out, "w", encoding="utf-8") as rf:
        json.dump(report, rf, indent=2)

    return report


def verify_ocr_configuration():
    """Verify RapidOCR and ONNX Runtime CPU execution provider configuration."""
    import onnxruntime as ort
    from docling.datamodel.pipeline_options import RapidOcrOptions

    providers = ort.get_available_providers()
    ro_opts = RapidOcrOptions(lang=["en"])
    opts_dict = ro_opts.model_dump()
    return {
        "ocr_options_class": type(ro_opts).__name__,
        "configured_backend": opts_dict.get("backend"),
        "lang": opts_dict.get("lang"),
        "force_full_page_ocr": opts_dict.get("force_full_page_ocr"),
        "onnxruntime_version": getattr(ort, "__version__", "unknown"),
        "onnxruntime_providers": providers,
        "cpu_provider_active": "CPUExecutionProvider" in providers,
        "cuda_provider_present": "CUDAExecutionProvider" in providers,
    }


def _count_box_orientations(ocr_result):
    """Count horizontal vs vertical text boxes and average confidence from RapidOCR."""
    horiz = 0
    vert = 0
    scores = []
    if ocr_result is None or ocr_result.boxes is None or ocr_result.txts is None:
        return 0, 0, 0.0

    for box, txt, score in zip(ocr_result.boxes, ocr_result.txts, ocr_result.scores):
        if len(str(txt).strip()) < 3:
            continue
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        w = max(xs) - min(xs)
        h = max(ys) - min(ys)
        if w >= h:
            horiz += 1
        else:
            vert += 1
        scores.append(float(score))

    avg_score = round(sum(scores) / len(scores), 4) if scores else 0.0
    return horiz, vert, avg_score


def detect_and_correct_orientation(image_path, ocr_engine, temp_dir):
    """
    Detect visually rotated pages even when PDF rotation metadata is 0.

    Returns (working_image_path, rotation_applied_deg, box_stats).
    Never modifies the original image and never rotates already-upright pages.
    """
    import cv2

    raw_res = ocr_engine(str(image_path))
    horiz, vert, avg_score = _count_box_orientations(raw_res)
    stats = {"horiz_boxes": horiz, "vert_boxes": vert, "avg_score": avg_score}

    # If majority of boxes are already horizontal, do not rotate
    if horiz >= vert or vert < 5:
        return Path(image_path), 0, stats

    img = cv2.imread(str(image_path))
    if img is None:
        return Path(image_path), 0, stats

    best_deg = 0
    best_img = None
    best_key = (horiz, avg_score)

    for deg, cv_code in ((90, cv2.ROTATE_90_CLOCKWISE), (270, cv2.ROTATE_90_COUNTERCLOCKWISE)):
        rotated = cv2.rotate(img, cv_code)
        rot_res = ocr_engine(rotated)
        rh, rv, rscore = _count_box_orientations(rot_res)
        cand_key = (rh - rv, rscore)
        if rh > rv and cand_key > best_key:
            best_key = cand_key
            best_deg = deg
            best_img = rotated

    if best_deg == 0 or best_img is None:
        return Path(image_path), 0, stats

    temp_dir.mkdir(parents=True, exist_ok=True)
    rotated_path = temp_dir / f"{Path(image_path).stem}_rot{best_deg}.png"
    cv2.imwrite(str(rotated_path), best_img)
    return rotated_path, best_deg, stats


def _reocr_vertical_token(img, box_coords, ocr_engine):
    """Crop a vertically oriented token (e.g. rotated x-axis year) and re-OCR at 90deg CW."""
    import cv2

    if img is None:
        return None, 0.0
    h_img, w_img = img.shape[:2]
    x0 = max(0, int(box_coords["x0"]) - 6)
    y0 = max(0, int(box_coords["y0"]) - 6)
    x1 = min(w_img, int(box_coords["x1"]) + 6)
    y1 = min(h_img, int(box_coords["y1"]) + 6)
    if x1 <= x0 or y1 <= y0:
        return None, 0.0

    crop = img[y0:y1, x0:x1]
    rot = cv2.rotate(crop, cv2.ROTATE_90_CLOCKWISE)
    res = ocr_engine(rot)
    if res is not None and res.txts:
        txt = " ".join(str(t).strip() for t in res.txts if str(t).strip())
        score = float(min(res.scores)) if res.scores else 0.0
        return txt, round(score, 4)
    return None, 0.0


def recover_infographic_text(image_path, ocr_engine):
    """
    Extract text and KPI figures from visual/infographic pages using targeted RapidOCR,
    re-reading vertical axis tokens at 90deg CW and grouping tightly aligned lines.
    """
    import cv2

    res = ocr_engine(str(image_path))
    if res is None or res.boxes is None or res.txts is None:
        return {"items": [], "grouped_blocks": [], "markdown": "", "vertical_tokens_reocr": 0}

    img = cv2.imread(str(image_path))
    items = []
    vertical_reocr_count = 0

    for box, txt, score in zip(res.boxes, res.txts, res.scores):
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        w = round(max(xs) - min(xs), 1)
        h = round(max(ys) - min(ys), 1)
        item = {
            "text": str(txt).strip(),
            "raw_ocr_text": str(txt).strip(),
            "score": round(float(score), 4),
            "x0": round(min(xs), 1),
            "y0": round(min(ys), 1),
            "x1": round(max(xs), 1),
            "y1": round(max(ys), 1),
            "cx": round((min(xs) + max(xs)) / 2.0, 1),
            "width": w,
            "height": h,
            "rotated_token_reocr": False,
        }

        # Re-read vertical axis/label tokens (e.g., rotated x-axis years on charts)
        if h > w * 1.4 and h >= 30:
            rot_txt, rot_score = _reocr_vertical_token(img, item, ocr_engine)
            if rot_txt and rot_score >= 0.6:
                item["text"] = rot_txt
                item["rotated_token_reocr"] = True
                item["rotated_score"] = rot_score
                vertical_reocr_count += 1

        items.append(item)

    # Sort top-to-bottom, left-to-right; group only tightly aligned lines in the same column
    items.sort(key=lambda it: (it["y0"], it["x0"]))
    blocks = []
    for it in items:
        best_blk = None
        best_dist = None
        for blk in blocks:
            last = blk[-1]
            anchor_cx = sum(x["cx"] for x in blk) / len(blk)
            v_gap = it["y0"] - last["y1"]
            max_gap = max(32.0, min(55.0, last["height"] * 1.15))
            cx_diff = abs(it["cx"] - anchor_cx)
            x_overlap = min(it["x1"], last["x1"]) - max(it["x0"], last["x0"])
            if (cx_diff <= 55.0 or x_overlap > 10.0) and -5.0 <= v_gap <= max_gap:
                dist = cx_diff + max(0.0, v_gap)
                if best_dist is None or dist < best_dist:
                    best_dist = dist
                    best_blk = blk
        if best_blk is not None:
            best_blk.append(it)
        else:
            blocks.append([it])

    grouped = []
    md_lines = ["<!-- Targeted RapidOCR Visual Recovery -->"]
    for blk in blocks:
        combined = " ".join(x["text"] for x in blk)
        min_score = min(x["score"] for x in blk)
        bx0 = min(x["x0"] for x in blk)
        by0 = min(x["y0"] for x in blk)
        bx1 = max(x["x1"] for x in blk)
        by1 = max(x["y1"] for x in blk)
        grouped.append(
            {
                "text": combined,
                "min_score": min_score,
                "bbox": [bx0, by0, bx1, by1],
                "parts": blk,
            }
        )
        md_lines.append(f"- {combined}")

    return {
        "items": items,
        "grouped_blocks": grouped,
        "markdown": "\n".join(md_lines),
        "vertical_tokens_reocr": vertical_reocr_count,
    }


def _classify_bgr_color(b, g, r):
    """Classify a BGR pixel into a simple deterministic color family without guessing."""
    if r > 140 and b < 90 and g < 90:
        return "red"
    if b > 60 and r < 60 and g < 70:
        return "dark_blue"
    if g > 110 and r < 100 and b < 110:
        return "green"
    if r < 65 and g < 65 and b < 65:
        return "dark_neutral"
    return "other"


def extract_visual_diagram_metadata(image_path, visual_rec):
    """
    Extract deterministic color-marker metadata (for bubble/legend charts) and
    physical connector edges (for flowcharts). Flags uncertain relationships.
    """
    import cv2
    import numpy as np

    img = cv2.imread(str(image_path))
    if img is None or not visual_rec or not visual_rec.get("items"):
        return {}

    items = visual_rec["items"]
    blocks = visual_rec.get("grouped_blocks", [])
    full_text = " ".join(it["text"].lower() for it in items)

    meta = {
        "diagram_type": "unknown_visual",
        "chart_values_status": None,
        "color_markers_detected": 0,
        "node_color_associations": [],
        "flowchart_edges": [],
        "uncertain_visual_flags": [],
    }

    # Detect colored non-white/non-light-gray connected blobs for bubble/legend charts
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat_mask = cv2.inRange(hsv, np.array([0, 45, 25]), np.array([180, 255, 240]))
    contours, _ = cv2.findContours(sat_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    markers = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if 120 <= area <= 150000:
            x, y, w, h = cv2.boundingRect(cnt)
            if 0.6 <= (w / max(1, h)) <= 1.5:
                roi_mask = np.zeros(img.shape[:2], dtype=np.uint8)
                cv2.drawContours(roi_mask, [cnt], -1, 255, -1)
                mean_bgr = cv2.mean(img, mask=roi_mask)[:3]
                b, g, r = int(mean_bgr[0]), int(mean_bgr[1]), int(mean_bgr[2])
                markers.append(
                    {
                        "cx": round(x + w / 2.0, 1),
                        "cy": round(y + h / 2.0, 1),
                        "bbox": [x, y, x + w, y + h],
                        "rgb": [r, g, b],
                        "color_name": _classify_bgr_color(b, g, r),
                    }
                )
    meta["color_markers_detected"] = len(markers)

    # Associate blocks with nearby colored markers only within 130 px (never guess)
    if "figure " in full_text or "%" in full_text or "non-current" in full_text:
        meta["diagram_type"] = "chart_or_bubble_diagram"
        meta["chart_values_status"] = "BAR_OR_SERIES_VALUES_NOT_RECOVERABLE_FROM_OCR_ALONE"
        for blk in blocks:
            bx0, by0, bx1, by1 = blk["bbox"]
            bcx, bcy = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
            nearest = None
            nearest_dist = 99999.0
            for mk in markers:
                dist = ((mk["cx"] - bcx) ** 2 + (mk["cy"] - bcy) ** 2) ** 0.5
                if dist < nearest_dist:
                    nearest_dist = dist
                    nearest = mk
            if nearest is not None and nearest_dist <= 130.0:
                meta["node_color_associations"].append(
                    {
                        "text": blk["text"],
                        "marker_rgb": nearest["rgb"],
                        "marker_color": nearest["color_name"],
                        "distance_px": round(nearest_dist, 1),
                    }
                )
            elif any(ch.isdigit() for ch in blk["text"]):
                meta["uncertain_visual_flags"].append(
                    f"No nearby color marker within 130px for '{blk['text']}' (needs visual/VLM review)"
                )

    # Detect physical vertical connector lines between flowchart nodes
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    _, bw = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY_INV)
    vert_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 25))
    vert_lines = cv2.morphologyEx(bw, cv2.MORPH_OPEN, vert_kernel)
    v_cnts, _ = cv2.findContours(vert_lines, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    for cnt in v_cnts:
        vx, vy, vw, vh = cv2.boundingRect(cnt)
        if vh < 25 or vw > 12:
            continue
        vcx = vx + vw / 2.0
        # Find block directly above vy and directly below vy+vh
        above = [
            b for b in blocks
            if b["bbox"][0] - 30 <= vcx <= b["bbox"][2] + 30 and 0 <= (vy - b["bbox"][3]) <= 45
        ]
        below = [
            b for b in blocks
            if b["bbox"][0] - 30 <= vcx <= b["bbox"][2] + 30 and 0 <= (b["bbox"][1] - (vy + vh)) <= 45
        ]
        if above and below:
            parent_blk = min(above, key=lambda b: abs(vy - b["bbox"][3]))
            child_blk = min(below, key=lambda b: abs(b["bbox"][1] - (vy + vh)))
            if parent_blk["text"] != child_blk["text"]:
                edge = {"parent": parent_blk["text"], "child": child_blk["text"], "connector_x": round(vcx, 1)}
                if edge not in meta["flowchart_edges"]:
                    meta["flowchart_edges"].append(edge)

    return meta


def _parse_financial_number(raw_text):
    """
    Parse a table cell string into (Decimal_or_None, is_questionable_ocr).

    Preserves raw OCR text; flags garbled numeric-like tokens (e.g. "L61'6") without guessing.
    """
    from decimal import Decimal, InvalidOperation
    import re

    s = str(raw_text or "").strip()
    if not s:
        return None, False
    if s in ("-", "–", "—"):
        return Decimal("0"), False

    is_negative = False
    inner = s
    if inner.startswith("(") and inner.endswith(")"):
        is_negative = True
        inner = inner[1:-1].strip()

    cleaned = inner.replace(",", "").replace("£", "").replace("$", "").strip()
    if re.fullmatch(r"-?\d+(\.\d+)?", cleaned):
        try:
            val = Decimal(cleaned)
            return (-val if is_negative else val), False
        except InvalidOperation:
            return None, True

    # Flag parenthesized/short malformed tokens like (OL), (LL), (906'0L), or CJK dash
    if is_negative and inner:
        return None, True
    if any(ch.isdigit() for ch in s) or s == "一":
        return None, True

    return None, False


def _classify_table_row_role(label):
    """Classify a table row label into ordinary_data, subtotal, cumulative_total, or non_additive."""
    low = str(label or "").strip().lower()
    if not low:
        return "non_additive"

    # Explicit non-additive descriptive rows (Net pension asset IS an ordinary asset row)
    if "items that will not" in low:
        return "non_additive"

    if low.startswith("total "):
        if any(k in low for k in ("net expenditure after tax", "net comprehensive expenditure", "spending in del", "assets less liabilities", "taxpayers' equity")):
            return "cumulative_total"
        return "subtotal"

    if any(low.startswith(p) for p in ("net operating costs", "net expenditure before tax", "net comprehensive expenditure", "total assets less liabilities")):
        return "cumulative_total"

    return "ordinary_data"


def verify_table_financial_numbers(docling_doc):
    """
    Verify extracted financial tables using role-aware vertical arithmetic checks.

    Distinguishes ordinary rows, section subtotals, cumulative totals, and non-additive rows.
    Reports genuine mismatches, questionable OCR tokens, and NOT_VERIFIABLE relationships
    without ever replacing raw OCR values.
    """
    genuine_failures = []
    not_verifiable = []
    questionable_cells = []
    tables = getattr(docling_doc, "tables", []) or []

    for t_idx, tbl in enumerate(tables):
        try:
            df = tbl.export_to_dataframe(doc=docling_doc)
        except Exception:
            continue

        if df.empty or df.shape[1] < 2:
            continue

        num_col_indices = [
            c_idx for c_idx in range(1, df.shape[1])
            if str(df.columns[c_idx]).strip().lower() != "note"
        ]
        section_sums = {c_idx: None for c_idx in num_col_indices}
        section_has_unparsed = {c_idx: False for c_idx in num_col_indices}
        cumulative_sums = {c_idx: None for c_idx in num_col_indices}
        cumulative_has_unparsed = {c_idx: False for c_idx in num_col_indices}

        for r_idx, row in df.iterrows():
            label = str(row.iloc[0] or "").strip()
            role = _classify_table_row_role(label)

            for c_idx in num_col_indices:
                col = df.columns[c_idx]
                raw_cell = row.iloc[c_idx]
                raw_val = "" if (raw_cell is None or raw_cell != raw_cell) else str(raw_cell).strip()
                parsed, is_questionable = _parse_financial_number(raw_val)

                if is_questionable:
                    questionable_cells.append(
                        {
                            "table_index": t_idx,
                            "row_index": int(r_idx),
                            "row_label": label,
                            "column": str(col),
                            "raw_ocr_value": raw_val,
                            "status": "QUESTIONABLE_OCR_VALUE",
                            "reason": "Cell contains garbled or non-standard numeric/OCR characters.",
                        }
                    )

                if role == "non_additive":
                    continue

                if role == "ordinary_data":
                    if parsed is None:
                        if raw_val:
                            section_has_unparsed[c_idx] = True
                            cumulative_has_unparsed[c_idx] = True
                    else:
                        section_sums[c_idx] = parsed if section_sums[c_idx] is None else (section_sums[c_idx] + parsed)
                        cumulative_sums[c_idx] = parsed if cumulative_sums[c_idx] is None else (cumulative_sums[c_idx] + parsed)
                    continue

                # Subtotal or cumulative_total row verification
                if parsed is None:
                    if raw_val:
                        not_verifiable.append(
                            {
                                "table_index": t_idx,
                                "row_index": int(r_idx),
                                "row_label": label,
                                "column": str(col),
                                "raw_ocr_value": raw_val,
                                "status": "NOT_VERIFIABLE",
                                "reason": "Total cell could not be parsed cleanly as a number.",
                            }
                        )
                    if role == "subtotal":
                        section_sums[c_idx] = None
                        section_has_unparsed[c_idx] = False
                    continue

                if role == "subtotal":
                    expected = section_sums[c_idx]
                    unparsed_in_block = section_has_unparsed[c_idx]
                    # Reset section accumulator after subtotal
                    section_sums[c_idx] = None
                    section_has_unparsed[c_idx] = False
                else:
                    expected = cumulative_sums[c_idx]
                    unparsed_in_block = cumulative_has_unparsed[c_idx]
                    section_sums[c_idx] = None
                    section_has_unparsed[c_idx] = False

                if expected is None or unparsed_in_block:
                    not_verifiable.append(
                        {
                            "table_index": t_idx,
                            "row_index": int(r_idx),
                            "row_label": label,
                            "column": str(col),
                            "raw_ocr_value": raw_val,
                            "status": "NOT_VERIFIABLE",
                            "reason": "Missing or unparsed operand cells in this column block.",
                        }
                    )
                elif expected != parsed:
                    # For subtotals, also check if it matches cumulative_sum (e.g., Total spending in DEL)
                    if role == "subtotal" and cumulative_sums[c_idx] is not None and not cumulative_has_unparsed[c_idx] and parsed == cumulative_sums[c_idx]:
                        continue
                    genuine_failures.append(
                        {
                            "table_index": t_idx,
                            "row_index": int(r_idx),
                            "row_label": label,
                            "column": str(col),
                            "raw_ocr_value": raw_val,
                            "parsed_ocr_value": str(parsed),
                            "expected_sum": str(expected),
                            "status": "VERIFICATION_FAILED",
                            "reason": f"{role} differs from arithmetic sum of preceding operands ({expected}).",
                        }
                    )

    return {
        "genuine_failures": genuine_failures,
        "not_verifiable": not_verifiable,
        "questionable_cells": questionable_cells,
    }


def _docling_bbox_to_topleft(bbox_obj, page_height=None):
    """Convert a Docling BoundingBox to [x0, y0, x1, y1] in TOPLEFT image coords."""
    if bbox_obj is None:
        return None
    l_val = float(getattr(bbox_obj, "l", 0.0))
    t_val = float(getattr(bbox_obj, "t", 0.0))
    r_val = float(getattr(bbox_obj, "r", 0.0))
    b_val = float(getattr(bbox_obj, "b", 0.0))
    origin = str(getattr(bbox_obj, "coord_origin", "")).upper()
    if "BOTTOMLEFT" in origin and page_height is not None:
        y0 = float(page_height) - t_val
        y1 = float(page_height) - b_val
    else:
        y0 = min(t_val, b_val)
        y1 = max(t_val, b_val)
    x0, x1 = min(l_val, r_val), max(l_val, r_val)
    return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]


def extract_table_signatures(docling_doc, page_height=None):
    """Extract column headers, row keys, full cell data, and table/cell bboxes where available."""
    sigs = []
    tables_data = []
    for t_idx, tbl in enumerate(getattr(docling_doc, "tables", []) or []):
        try:
            df = tbl.export_to_dataframe(doc=docling_doc)
        except Exception:
            continue
        if df.empty:
            continue
        cols = [str(c).strip() for c in df.columns]
        row_labels = [str(r or "").strip() for r in df.iloc[:, 0].tolist()]
        rows = [[str(cell or "").strip() for cell in row] for row in df.values.tolist()]

        tbl_bbox = None
        prov_list = getattr(tbl, "prov", None) or []
        if prov_list:
            tbl_bbox = _docling_bbox_to_topleft(getattr(prov_list[0], "bbox", None), page_height)

        cell_bboxes = []
        tbl_data_obj = getattr(tbl, "data", None)
        for cell in getattr(tbl_data_obj, "table_cells", []) or []:
            cb = _docling_bbox_to_topleft(getattr(cell, "bbox", None), page_height)
            if cb is not None:
                cell_bboxes.append({
                    "row_index": getattr(cell, "start_row_offset_idx", None),
                    "col_index": getattr(cell, "start_col_offset_idx", None),
                    "text": str(getattr(cell, "text", "") or "").strip(),
                    "bbox": cb,
                })

        sigs.append(
            {
                "table_index": t_idx,
                "columns": cols,
                "row_count": len(df),
                "first_row": row_labels[0] if row_labels else "",
                "last_row": row_labels[-1] if row_labels else "",
            }
        )
        tables_data.append(
            {
                "table_index": t_idx,
                "headers": cols,
                "rows": rows,
                "bbox": tbl_bbox,
                "cell_bboxes_count": len(cell_bboxes),
                "cell_bboxes": cell_bboxes,
            }
        )
    return sigs, tables_data


def reconstruct_cross_page_tables(page_results):
    """
    Detect consecutive pages whose extracted tables share matching column headers,
    linking them without duplicating rows.
    """
    links = []
    for i in range(len(page_results) - 1):
        p_curr = page_results[i]
        p_next = page_results[i + 1]
        if p_next["page_number"] != p_curr["page_number"] + 1:
            continue
        sigs_curr = p_curr.get("table_signatures") or []
        sigs_next = p_next.get("table_signatures") or []
        if not sigs_curr or not sigs_next:
            continue

        cols_curr = sigs_curr[-1]["columns"]
        cols_next = sigs_next[0]["columns"]
        if len(cols_curr) >= 3 and len(cols_curr) == len(cols_next):
            # Normalize footnote digits at end of header names for matching
            import re
            norm_curr = [re.sub(r"\d+$", "", c) for c in cols_curr]
            norm_next = [re.sub(r"\d+$", "", c) for c in cols_next]
            if norm_curr == norm_next:
                links.append(
                    {
                        "from_page": p_curr["page_number"],
                        "to_page": p_next["page_number"],
                        "shared_columns": cols_curr,
                        "from_rows": sigs_curr[-1]["row_count"],
                        "to_rows": sigs_next[0]["row_count"],
                        "duplicated_rows_detected": 0,
                        "continuity_verified": True,
                    }
                )
    return links


VISION_SIDECAR_SCHEMA = {
    "description": "Sidecar schema for future Vision-AI interpretations stored separately as page_XXX_vision.json.",
    "fields": [
        "page_number",
        "model_name",
        "model_version",
        "processed_at",
        "prompt_config_id",
        "page_or_region_ref",
        "ai_interpretation",
        "confidence_or_uncertainty",
        "ocr_comparison",
    ],
}


def get_vision_sidecar_path(output_dir, page_number):
    """Return the separate sidecar path (page_XXX_vision.json) for future Vision-AI outputs."""
    return Path(output_dir) / f"page_{page_number:03d}_vision.json"


def atomic_write_json(target_path, data):
    """
    Write JSON to a temporary file, validate it parses cleanly, then atomically replace target_path.
    """
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f"{target.name}.tmp")
    try:
        payload = json.dumps(data, indent=2)
        tmp_path.write_text(payload, encoding="utf-8")
        # Validate temporary file contains valid JSON before replacing final file
        json.loads(tmp_path.read_text(encoding="utf-8"))
        os.replace(str(tmp_path), str(target))
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def get_engine_versions():
    """Return versions of Docling, ONNX Runtime, and PyMuPDF for per-page provenance."""
    def _pkg_ver(name):
        try:
            return importlib_metadata.version(name)
        except Exception:
            return "unknown"

    return {
        "docling": _pkg_ver("docling"),
        "onnxruntime": _pkg_ver("onnxruntime"),
        "pymupdf": getattr(pymupdf, "VersionBind", _pkg_ver("PyMuPDF")),
    }


def detect_visual_containers(img):
    """
    Detect meaningful bordered cards, boxes, and panels in a page image using OpenCV.

    Excludes full-page outer borders and tiny decorative shapes.
    """
    import cv2

    if img is None:
        return []
    h_img, w_img = img.shape[:2]
    page_area = float(h_img * w_img)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 40, 140)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)
    contours, _ = cv2.findContours(closed, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    raw_boxes = []
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        area = float(w * h)
        if w < 45 or h < 35 or area < 3500 or area > page_area * 0.90:
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
        # Accept rectangular/polygonal containers with good bounding-box fill
        if len(approx) <= 10 and (cv2.contourArea(cnt) / area) >= 0.45:
            raw_boxes.append((area, [float(x), float(y), float(x + w), float(y + h)]))

    # Deduplicate near-identical overlapping boxes (keep smallest/innermost)
    raw_boxes.sort(key=lambda b: b[0])
    containers = []
    for area, bbox in raw_boxes:
        dup = False
        for existing in containers:
            eb = existing["bbox"]
            ix0, iy0 = max(bbox[0], eb[0]), max(bbox[1], eb[1])
            ix1, iy1 = min(bbox[2], eb[2]), min(bbox[3], eb[3])
            inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
            union = area + existing["area"] - inter
            if union > 0 and (inter / union) > 0.85:
                dup = True
                break
        if not dup:
            containers.append(
                {
                    "container_id": f"C{len(containers) + 1:03d}",
                    "bbox": [round(v, 1) for v in bbox],
                    "area": round(area, 1),
                }
            )
    return containers


def _is_kpi_value_token(text):
    """Identify tokens that look like KPI numbers, currency amounts, or percentages."""
    import re

    s = str(text or "").strip()
    if not s or len(s) > 25:
        return False
    return bool(re.search(r"(£|\$|€)\s*\d|\d+(\.\d+)?\s*%|\b\d{1,3}(,\d{3})+(\.\d+)?\b", s))


def _is_axis_or_date_token(text):
    """Identify fiscal-year, date-tick, or bare axis-number tokens."""
    import re

    s = str(text or "").strip()
    return bool(
        re.fullmatch(r"\d{4}-\d{2}", s)
        or re.fullmatch(r"\d{1,2}-[A-Za-z]{3}-\d{2,4}", s)
        or re.fullmatch(r"-?\d{1,3}(,\d{3})+", s)
        or re.fullmatch(r"-?\d+(\.\d+)?%", s)
    )


def _extract_unit(text):
    """Extract simple unit indicator from a KPI token if present."""
    import re

    s = str(text or "").strip()
    for pat, unit in (
        (r"%", "%"),
        (r"£\s*[\d.,]+\s*bn\b", "£bn"),
        (r"£\s*[\d.,]+\s*m\b", "£m"),
        (r"£", "£"),
        (r"\bbn\b", "bn"),
        (r"\bm\b", "m"),
    ):
        if re.search(pat, s, re.IGNORECASE):
            return unit
    return None


def _cluster_items_spatially(indexed_items):
    """Group items by same-line or height-normalized vertical column proximity."""
    if not indexed_items:
        return []

    sorted_items = sorted(indexed_items, key=lambda it: (it["y0"], it["x0"]))
    clusters = []
    for it in sorted_items:
        best_cl = None
        best_dist = None
        ih = max(12.0, float(it["y1"] - it["y0"]))
        icx = (it["x0"] + it["x1"]) / 2.0

        for cl in clusters:
            last = cl[-1]
            lh = max(12.0, float(last["y1"] - last["y0"]))
            anchor_cx = sum((x["x0"] + x["x1"]) / 2.0 for x in cl) / len(cl)
            v_gap = it["y0"] - last["y1"]
            same_line = abs(it["y0"] - last["y0"]) <= max(10.0, 0.45 * min(ih, lh)) and -10.0 <= (it["x0"] - last["x1"]) <= 45.0
            max_v_gap = max(28.0, 1.8 * max(ih, lh))
            x_overlap = min(it["x1"], last["x1"]) - max(it["x0"], last["x0"])
            cx_diff = abs(icx - anchor_cx)

            if same_line or ((cx_diff <= 75.0 or x_overlap > 10.0) and -8.0 <= v_gap <= max_v_gap):
                dist = abs(v_gap) + cx_diff * 0.5
                if best_dist is None or dist < best_dist:
                    best_dist = dist
                    best_cl = cl

        if best_cl is not None:
            best_cl.append(it)
        else:
            clusters.append([it])
    return clusters


def reconstruct_regions_from_items(visual_items, containers):
    """
    Group all visual_items into reconstructed regions (container-first, then spatial)
    and extract unverified KPI value/unit/description candidates.
    """
    if not visual_items:
        return [], []

    heights = sorted(max(1.0, float(it["y1"] - it["y0"])) for it in visual_items)
    median_h = heights[len(heights) // 2]

    indexed = []
    for idx, it in enumerate(visual_items):
        copy_it = dict(it)
        copy_it["item_index"] = idx
        indexed.append(copy_it)

    # Assign each item to smallest enclosing container (containers are sorted smallest-first)
    by_container = {c["container_id"]: [] for c in containers}
    unboxed = []
    for it in indexed:
        cx = (it["x0"] + it["x1"]) / 2.0
        cy = (it["y0"] + it["y1"]) / 2.0
        assigned_cid = None
        for c in containers:
            bx0, by0, bx1, by1 = c["bbox"]
            if bx0 <= cx <= bx1 and by0 <= cy <= by1:
                assigned_cid = c["container_id"]
                break
        if assigned_cid is not None:
            by_container[assigned_cid].append(it)
        else:
            unboxed.append(it)

    raw_groups = []
    for c in containers:
        items_in_c = by_container[c["container_id"]]
        if not items_in_c:
            continue
        # If container is very large (e.g. chart/panel frame), sub-cluster inside it
        if len(items_in_c) > 8 and c["area"] > 120000:
            for sub in _cluster_items_spatially(items_in_c):
                raw_groups.append((c["container_id"], "panel_subregion", sub))
        else:
            raw_groups.append((c["container_id"], "boxed_region", items_in_c))

    for sub in _cluster_items_spatially(unboxed):
        raw_groups.append((None, "unboxed_spatial_region", sub))

    # Sort all regions in reading order (top-to-bottom bands, left-to-right)
    def _sort_key(grp):
        its = grp[2]
        min_y = min(x["y0"] for x in its)
        min_x = min(x["x0"] for x in its)
        return (int(min_y // 60), min_x, min_y)

    raw_groups.sort(key=_sort_key)

    # Merge vertically stacked boxed fragments belonging to the same KPI card
    # (e.g. a large standalone integer in a top sub-box above its description box)
    merged_groups = []
    skip_indices = set()
    for i, grp in enumerate(raw_groups):
        if i in skip_indices:
            continue
        cid, rtype, its = grp
        if (
            rtype == "boxed_region"
            and len(its) == 1
            and its[0]["text"].strip().isdigit()
            and float(its[0]["y1"] - its[0]["y0"]) >= 1.25 * median_h
            and i + 1 < len(raw_groups)
        ):
            nxt_cid, nxt_rtype, nxt_its = raw_groups[i + 1]
            if nxt_rtype == "boxed_region":
                ax0, ay0, ax1, ay1 = min(x["x0"] for x in its), min(x["y0"] for x in its), max(x["x1"] for x in its), max(x["y1"] for x in its)
                bx0, by0, bx1, by1 = min(x["x0"] for x in nxt_its), min(x["y0"] for x in nxt_its), max(x["x1"] for x in nxt_its), max(x["y1"] for x in nxt_its)
                x_ov = min(ax1, bx1) - max(ax0, bx0)
                min_w = max(1.0, min(ax1 - ax0, bx1 - bx0))
                if (x_ov / min_w) >= 0.5 and 0 <= (by0 - ay1) <= 45.0:
                    merged_groups.append((cid, "boxed_region", its + nxt_its))
                    skip_indices.add(i + 1)
                    continue
        merged_groups.append(grp)

    raw_groups = merged_groups
    container_bbox_map = {c["container_id"]: c["bbox"] for c in containers}

    regions = []
    unassigned = []
    for cid, rtype, grp_items in raw_groups:
        grp_items_sorted = sorted(grp_items, key=lambda x: (x["y0"], x["x0"]))
        text = " ".join(x["text"] for x in grp_items_sorted).strip()
        if not text:
            for x in grp_items_sorted:
                unassigned.append({"item_index": x["item_index"], "item": x, "reason": "empty_ocr_text"})
            continue

        bx0 = round(min(x["x0"] for x in grp_items_sorted), 1)
        by0 = round(min(x["y0"] for x in grp_items_sorted), 1)
        bx1 = round(max(x["x1"] for x in grp_items_sorted), 1)
        by1 = round(max(x["y1"] for x in grp_items_sorted), 1)
        min_conf = round(min(float(x.get("score", 0.0)) for x in grp_items_sorted), 4)

        # Reject axis/tick/year-series regions from KPI detection
        axis_like_count = sum(1 for x in grp_items_sorted if _is_axis_or_date_token(x["text"]))
        is_axis_or_series = axis_like_count >= 3 or (
            sum(1 for x in grp_items_sorted if len(x["text"].strip()) == 7 and "-" in x["text"]) >= 2
        )

        # Detect potential KPI value + unit + description inside valid card/bubble regions
        kpi_rels = []
        if not is_axis_or_series and len(grp_items_sorted) >= 2:
            kpi_tokens = [
                x for x in grp_items_sorted
                if (
                    _is_kpi_value_token(x["text"])
                    or (
                        rtype == "boxed_region"
                        and x["text"].strip().isdigit()
                        and float(x["y1"] - x["y0"]) >= 1.25 * median_h
                    )
                )
            ]
            # Avoid merged multi-KPI regions (e.g. > 2 distinct KPI values in one region)
            if 1 <= len(kpi_tokens) <= 2:
                kpi_idxs = {x["item_index"] for x in kpi_tokens}
                desc_parts = [x for x in grp_items_sorted if x["item_index"] not in kpi_idxs]
                desc_text = " ".join(x["text"] for x in desc_parts).strip()
                alpha_chars = sum(1 for ch in desc_text if ch.isalpha())
                if desc_text and alpha_chars >= 4:
                    for kt in kpi_tokens:
                        kpi_rels.append(
                            {
                                "value": kt["text"],
                                "unit": _extract_unit(kt["text"]),
                                "description": desc_text,
                                "source_item_indices": [kt["item_index"]] + [d["item_index"] for d in desc_parts],
                                "bbox": [bx0, by0, bx1, by1],
                                "relationship_type": "kpi_card",
                                "supporting_large_font": float(kt["y1"] - kt["y0"]) >= 1.25 * median_h,
                                "confidence": min_conf,
                                "verification_status": "UNVERIFIABLE",
                            }
                        )

        regions.append(
            {
                "region_id": f"R{len(regions) + 1:03d}",
                "container_id": cid,
                "container_bbox": container_bbox_map.get(cid),
                "region_type": rtype,
                "bbox": [bx0, by0, bx1, by1],
                "reconstructed_text": text,
                "item_indices": [x["item_index"] for x in grp_items_sorted],
                "min_ocr_confidence": min_conf,
                "kpi_relationships": kpi_rels,
                "legend_category": None,
                "marker_rgb": None,
                "uncertainty_flags": [],
            }
        )

    return regions, unassigned


def _rgb_distance(c1, c2):
    """Euclidean distance between two [R, G, B] colors."""
    return ((c1[0] - c2[0]) ** 2 + (c1[1] - c2[1]) ** 2 + (c1[2] - c2[2]) ** 2) ** 0.5


def bind_legends_and_connectors(img, regions, visual_items=None):
    """
    Detect repeated chart legend swatches/lines and physical diagram connector components
    between boxed/node regions without inventing connections or mistaking axes/headings.
    """
    import cv2
    import numpy as np

    if img is None or not regions:
        return [], []

    # 1. Detect compact colored/dark circular dots AND small legend swatches/lines
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    # Include both saturated colors (red, green) and dark navy/black markers (low value)
    color_mask = cv2.inRange(hsv, np.array([0, 35, 10]), np.array([180, 255, 240]))
    dark_mask = cv2.inRange(img, np.array([0, 0, 0]), np.array([95, 95, 110]))
    combined_mask = cv2.bitwise_or(color_mask, dark_mask)

    contours, _ = cv2.findContours(combined_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    swatches = []
    markers = []

    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 40 or area > 150000:
            continue
        x, y, w, h = cv2.boundingRect(cnt)
        aspect = w / max(1, h)
        roi = np.zeros(img.shape[:2], dtype=np.uint8)
        cv2.drawContours(roi, [cnt], -1, 255, -1)
        b, g, r = [int(v) for v in cv2.mean(img, mask=roi)[:3]]

        is_compact_dot_or_square = (0.6 <= aspect <= 1.6) and (10 <= w <= 38) and (10 <= h <= 38)
        is_legend_line = (16 <= w <= 55) and (2 <= h <= 10)
        if is_compact_dot_or_square or is_legend_line:
            swatches.append(
                {
                    "cx": round(x + w / 2.0, 1),
                    "cy": round(y + h / 2.0, 1),
                    "bbox": [x, y, x + w, y + h],
                    "area": round(float(area), 1),
                    "rgb": [r, g, b],
                    "color_family": _classify_bgr_color(b, g, r),
                }
            )
        if (0.55 <= aspect <= 1.8) and (120 <= area <= 150000):
            markers.append(
                {
                    "cx": round(x + w / 2.0, 1),
                    "cy": round(y + h / 2.0, 1),
                    "bbox": [x, y, x + w, y + h],
                    "area": round(float(area), 1),
                    "rgb": [r, g, b],
                    "color_family": _classify_bgr_color(b, g, r),
                }
            )

    # Match swatches against individual short visual_items (so "Non-current" and "Current" match separately)
    candidate_labels = []
    if visual_items:
        for idx, it in enumerate(visual_items):
            txt = str(it.get("text", "")).strip()
            if 2 <= len(txt) <= 28 and not _is_axis_or_date_token(txt):
                candidate_labels.append(
                    {
                        "label": txt,
                        "item_index": idx,
                        "bbox": [it["x0"], it["y0"], it["x1"], it["y1"]],
                        "cy": (it["y0"] + it["y1"]) / 2.0,
                    }
                )

    raw_legend_hits = []
    used_swatches = set()
    for cl in candidate_labels:
        lx0, ly0, lx1, ly1 = cl["bbox"]
        for s_idx, sw in enumerate(swatches):
            if s_idx in used_swatches:
                continue
            # Swatch must sit immediately to the LEFT of the legend label
            gap_left = lx0 - sw["bbox"][2]
            if 3.0 <= gap_left <= 45.0 and abs(cl["cy"] - sw["cy"]) <= 18.0:
                used_swatches.add(s_idx)
                raw_legend_hits.append(
                    {
                        "label": cl["label"],
                        "source_item_index": cl["item_index"],
                        "swatch_rgb": sw["rgb"],
                        "color_family": sw["color_family"],
                        "swatch_bbox": sw["bbox"],
                        "relationship_type": "legend_swatch",
                        "verification_status": "UNVERIFIABLE",
                    }
                )
                break

    # Require >= 2 legend entries to avoid single decorative icon/heading false positives
    legend_mappings = raw_legend_hits if len(raw_legend_hits) >= 2 else []

    if legend_mappings:
        for reg in regions:
            rx0, ry0, rx1, ry1 = reg["bbox"]
            rcx, rcy = (rx0 + rx1) / 2.0, (ry0 + ry1) / 2.0
            nearest = None
            nearest_d = 99999.0
            for mk in markers:
                d = ((mk["cx"] - rcx) ** 2 + (mk["cy"] - rcy) ** 2) ** 0.5
                if d < nearest_d:
                    nearest_d = d
                    nearest = mk
            if nearest is not None and nearest_d <= 140.0:
                reg["marker_rgb"] = nearest["rgb"]
                matches = [
                    lm for lm in legend_mappings
                    if _rgb_distance(lm["swatch_rgb"], nearest["rgb"]) <= 50.0
                ]
                if len(matches) == 1:
                    reg["legend_category"] = matches[0]["label"]
                elif len(matches) > 1:
                    reg["uncertainty_flags"].append("ambiguous_legend_color_match")
                else:
                    reg["uncertainty_flags"].append("unmatched_marker_color")

    # 2. Detect physical flowchart/diagram connectors between boxed_region nodes
    # Use container_bbox when available so lines touching the outer box are captured
    boxed_nodes = [r for r in regions if r["region_type"] == "boxed_region" and r.get("container_bbox")]
    edges = []
    if len(boxed_nodes) >= 3:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        # Capture thin gray lines (< 215) but subtract filled boxed_nodes interiors
        _, line_bw = cv2.threshold(gray, 215, 255, cv2.THRESH_BINARY_INV)
        for node in boxed_nodes:
            cx0, cy0, cx1, cy1 = [int(v) for v in node["container_bbox"]]
            cv2.rectangle(line_bw, (cx0 + 2, cy0 + 2), (cx1 - 2, cy1 - 2), 0, -1)

        # Keep only thin horizontal/vertical line strokes (filter out text glyphs)
        v_kern = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 12))
        h_kern = cv2.getStructuringElement(cv2.MORPH_RECT, (12, 1))
        thin_lines = cv2.bitwise_or(
            cv2.morphologyEx(line_bw, cv2.MORPH_OPEN, v_kern),
            cv2.morphologyEx(line_bw, cv2.MORPH_OPEN, h_kern),
        )
        # Dilate slightly (2 px) so orthogonal T-junctions/square hubs bridge cleanly
        thin_lines = cv2.dilate(thin_lines, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
        num_labels, labels_img, stats, _ = cv2.connectedComponentsWithStats(thin_lines)

        for lbl in range(1, num_labels):
            area = stats[lbl, cv2.CC_STAT_AREA]
            if area < 40:
                continue
            comp_mask = (labels_img == lbl).astype(np.uint8) * 255
            touching = []
            for node in boxed_nodes:
                nx0, ny0, nx1, ny1 = [int(v) for v in node["container_bbox"]]
                # Check 10 px halo around node box boundary
                hx0, hy0 = max(0, nx0 - 10), max(0, ny0 - 10)
                hx1, hy1 = min(img.shape[1], nx1 + 10), min(img.shape[0], ny1 + 10)
                if cv2.countNonZero(comp_mask[hy0:hy1, hx0:hx1]) > 0:
                    touching.append(node)

            if len(touching) >= 2:
                # Topmost box in component is parent; boxes below it are children
                touching.sort(key=lambda n: (n["container_bbox"][1], n["container_bbox"][0]))
                parent = touching[0]
                for child in touching[1:]:
                    if child["container_bbox"][1] > parent["container_bbox"][3] - 5:
                        edge_obj = {
                            "from_region_id": parent["region_id"],
                            "from_text": parent["reconstructed_text"],
                            "to_region_id": child["region_id"],
                            "to_text": child["reconstructed_text"],
                            "direction": "top_to_bottom",
                            "relationship_type": "diagram_connector",
                            "verification_status": "UNVERIFIABLE",
                        }
                        if edge_obj not in edges:
                            edges.append(edge_obj)

    return legend_mappings, edges


def reconstruct_visual_relationships(page_json_path, rendered_dir=None, output_dir=None):
    """
    Reconstruct visual relationships from existing page_XXX.json and rendered PNG
    without re-running OCR or modifying the source JSON.
    """
    import cv2

    project_dir = Path(__file__).resolve().parent
    src_json = resolve_project_path(page_json_path)
    src_data = json.loads(src_json.read_text(encoding="utf-8"))
    page_num = int(src_data["page_number"])
    src_sha = calculate_sha256(src_json)

    res_rendered = (project_dir / "data" / "rendered_pages").resolve() if rendered_dir is None else resolve_project_path(rendered_dir)
    res_out = (project_dir / "data" / "visual_reconstructions").resolve() if output_dir is None else resolve_project_path(output_dir)
    res_out.mkdir(parents=True, exist_ok=True)
    out_file = res_out / f"page_{page_num:03d}_visual_graph.json"

    img_path = res_rendered / f"page_{page_num:03d}.png"
    img = cv2.imread(str(img_path)) if img_path.is_file() else None
    rot_deg = int(src_data.get("rotation_applied_deg", 0) or 0)
    if img is not None and rot_deg == 90:
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    elif img is not None and rot_deg == 180:
        img = cv2.rotate(img, cv2.ROTATE_180)
    elif img is not None and rot_deg == 270:
        img = cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)

    visual_items = src_data.get("visual_items") or []
    containers = detect_visual_containers(img)
    regions, unassigned = reconstruct_regions_from_items(visual_items, containers)
    legend_mappings, connector_edges = bind_legends_and_connectors(img, regions, visual_items=visual_items)

    kpi_count = sum(len(r["kpi_relationships"]) for r in regions)
    orig_vm = src_data.get("visual_diagram_metadata") or {}
    orig_flags = list(orig_vm.get("uncertain_visual_flags") or [])

    sidecar = {
        "page_number": page_num,
        "source_json_path": str(src_json),
        "source_json_sha256": src_sha,
        "source_extraction_status": src_data.get("status"),
        "rotation_applied_deg": rot_deg,
        "reconstructed_at": datetime.now(timezone.utc).isoformat(),
        "reconstruction_method": "stage8a_geometric_v1.0",
        "human_verified": False,
        "containers_detected": containers,
        "regions": regions,
        "original_visual_items": visual_items,
        "legend_mappings": legend_mappings,
        "connector_edges": connector_edges,
        "unassigned_items": unassigned,
        "original_uncertainty_flags": orig_flags,
        "summary": {
            "total_original_items": len(visual_items),
            "assigned_items": sum(len(r["item_indices"]) for r in regions),
            "unassigned_items": len(unassigned),
            "regions_count": len(regions),
            "kpi_relationships_count": kpi_count,
            "legend_mappings_count": len(legend_mappings),
            "connector_edges_count": len(connector_edges),
        },
        "output_path": str(out_file),
    }

    atomic_write_json(out_file, sidecar)
    return sidecar


def run_stage8a_tests(page_numbers=(7, 15, 48, 50, 100, 108)):
    """Test Stage 8A visual relationship reconstruction and determinism without re-running OCR."""
    import psutil

    t0 = time.perf_counter()
    project_dir = Path(__file__).resolve().parent
    ext_dir = (project_dir / "data" / "extracted_pages").resolve()
    rendered_dir = (project_dir / "data" / "rendered_pages").resolve()
    out_dir = (project_dir / "data" / "visual_reconstructions").resolve()
    proc = psutil.Process()

    print("=" * 60)
    print("STAGE 8A: VISUAL RELATIONSHIP RECONSTRUCTION TEST")
    print("=" * 60)
    print("Current working dir:", Path.cwd())
    print("Project directory:  ", project_dir)
    print("Target pages:       ", list(page_numbers))

    src_hashes_before = {
        p: calculate_sha256(ext_dir / f"page_{p:03d}.json") for p in page_numbers
    }

    # Run 1 and Run 2 to verify deterministic output
    run1 = [
        reconstruct_visual_relationships(ext_dir / f"page_{p:03d}.json", rendered_dir, out_dir)
        for p in page_numbers
    ]
    run2 = [
        reconstruct_visual_relationships(ext_dir / f"page_{p:03d}.json", rendered_dir, out_dir)
        for p in page_numbers
    ]

    deterministic = True
    for r1, r2 in zip(run1, run2):
        c1 = {k: v for k, v in r1.items() if k != "reconstructed_at"}
        c2 = {k: v for k, v in r2.items() if k != "reconstructed_at"}
        if c1 != c2:
            deterministic = False

    src_unchanged = all(
        calculate_sha256(ext_dir / f"page_{p:03d}.json") == src_hashes_before[p]
        for p in page_numbers
    )
    all_accounted = all(
        r["summary"]["assigned_items"] + r["summary"]["unassigned_items"] == r["summary"]["total_original_items"]
        for r in run2
    )

    elapsed = round(time.perf_counter() - t0, 3)
    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

    print("\n--- STAGE 8A SUMMARY ---")
    print("Deterministic across 2 runs:", deterministic)
    print("All visual items accounted: ", all_accounted)
    print("Source JSONs unchanged:     ", src_unchanged)
    print("Elapsed (2 runs total):     ", elapsed, "s | RSS:", rss_mb, "MB")

    print("\n--- PER-PAGE RECONSTRUCTION RESULTS ---")
    for r in run2:
        s = r["summary"]
        print(
            f"Page {r['page_number']:>3}: items={s['assigned_items']}/{s['total_original_items']} "
            f"regions={s['regions_count']} kpis={s['kpi_relationships_count']} "
            f"legends={s['legend_mappings_count']} edges={s['connector_edges_count']} "
            f"unassigned={s['unassigned_items']} orig_flags={len(r['original_uncertainty_flags'])}"
        )


def extract_pages_with_docling(
    page_numbers,
    rendered_dir=None,
    output_dir=None,
    report_path=None,
    num_threads=4,
    resume=True,
    image_override_map=None,
    orientation_metadata_map=None,
):
    """
    Run adaptive Docling + RapidOCR (CPU-only) one rendered PNG page at a time.

    Persists per-page structured JSON (raw OCR, bboxes, scores, tables, flags) immediately
    after each page so interrupted runs can resume safely without duplicates.
    """
    import gc
    import tempfile
    import psutil
    from rapidocr import RapidOCR
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        AcceleratorDevice,
        AcceleratorOptions,
        PdfPipelineOptions,
        RapidOcrOptions,
    )
    from docling.document_converter import DocumentConverter, ImageFormatOption

    start_total = time.perf_counter()
    project_dir = Path(__file__).resolve().parent
    resolved_rendered = (
        (project_dir / "data" / "rendered_pages").resolve()
        if rendered_dir is None
        else resolve_project_path(rendered_dir)
    )
    resolved_out = (
        (project_dir / "data" / "docling_test_outputs").resolve()
        if output_dir is None
        else resolve_project_path(output_dir)
    )
    resolved_out.mkdir(parents=True, exist_ok=True)
    if report_path is None:
        resolved_report = (project_dir / "data" / "batch_extraction_report.json").resolve()
    else:
        resolved_report = resolve_project_path(report_path)
    resolved_report.parent.mkdir(parents=True, exist_ok=True)

    ocr_config_check = verify_ocr_configuration()
    engine_versions = get_engine_versions()
    extraction_method = {
        "pipeline": "Docling + RapidOCR (ONNX Runtime CPU) + PyMuPDF + OpenCV",
        "device": "CPU",
        "num_threads": num_threads,
        "do_ocr": True,
        "do_table_structure": True,
        "lang": ["en"],
        "backend": "onnxruntime",
    }
    process = psutil.Process()
    rss_before_mb = round(process.memory_info().rss / (1024 * 1024), 2)
    peak_rss_mb = rss_before_mb

    # Deduplicate requested page numbers while preserving order
    unique_pages = list(dict.fromkeys(page_numbers))
    results_by_page = {}
    pages_to_process = []

    if resume:
        for page_num in unique_pages:
            json_file = resolved_out / f"page_{page_num:03d}.json"
            if json_file.is_file():
                try:
                    cached = json.loads(json_file.read_text(encoding="utf-8"))
                    if cached.get("status") in ("COMPLETE", "PARTIAL", "NEEDS_REVIEW"):
                        cached["resumed_from_existing"] = True
                        results_by_page[page_num] = cached
                        continue
                except Exception:
                    pass
            pages_to_process.append(page_num)
    else:
        pages_to_process = unique_pages

    converter_init_sec = 0.0
    rss_after_init_mb = rss_before_mb
    converter = None
    rapid_ocr = None

    if pages_to_process:
        pipeline_options = PdfPipelineOptions(
            do_ocr=True,
            do_table_structure=True,
            ocr_options=RapidOcrOptions(lang=["en"], backend="onnxruntime"),
            accelerator_options=AcceleratorOptions(
                num_threads=num_threads, device=AcceleratorDevice.CPU
            ),
        )
        converter_start = time.perf_counter()
        converter = DocumentConverter(
            format_options={
                InputFormat.IMAGE: ImageFormatOption(pipeline_options=pipeline_options)
            }
        )
        rapid_ocr = RapidOCR()
        converter_init_sec = round(time.perf_counter() - converter_start, 3)
        rss_after_init_mb = round(process.memory_info().rss / (1024 * 1024), 2)
        peak_rss_mb = max(peak_rss_mb, rss_after_init_mb)

    with tempfile.TemporaryDirectory() as temp_rot_dir:
        temp_rot_path = Path(temp_rot_dir)
        for page_num in pages_to_process:
            override_img = (image_override_map or {}).get(page_num)
            img_path = Path(override_img) if override_img else (resolved_rendered / f"page_{page_num:03d}.png")
            orient_meta = (orientation_metadata_map or {}).get(page_num) or {}
            json_file = resolved_out / f"page_{page_num:03d}.json"
            page_entry = {
                "page_number": page_num,
                "image_path": str(img_path),
                "canonical_coordinate_system": "CORRECTED_UPRIGHT_IMAGE",
                "original_image_sha256": orient_meta.get("original_image_sha256"),
                "corrected_image_sha256": calculate_sha256(img_path) if img_path.is_file() else None,
                "original_dimensions": orient_meta.get("original_dimensions"),
                "canonical_dimensions": orient_meta.get("corrected_dimensions"),
                "orientation_provenance": orient_meta.get("reason"),
                "coordinate_transformation": orient_meta.get("coordinate_transformation"),
                "extracted_at": datetime.now(timezone.utc).isoformat(),
                "engine_versions": engine_versions,
                "extraction_method": extraction_method,
                "vision_sidecar_path": str(get_vision_sidecar_path(resolved_out, page_num)),
                "status": "FAILED",
                "human_verified": False,
                "resumed_from_existing": False,
                "elapsed_seconds": 0.0,
                "rss_mb": None,
                "rotation_applied_deg": 0,
                "orientation_stats": {},
                "infographic_recovery_used": False,
                "recovered_visual_blocks": 0,
                "vertical_tokens_reocr": 0,
                "visual_items": [],
                "visual_diagram_metadata": {},
                "table_signatures": [],
                "flagged_financial_values": [],
                "not_verifiable_rows": [],
                "questionable_ocr_cells": [],
                "markdown_chars": 0,
                "table_count": 0,
                "ocr_ran": False,
                "markdown_path": None,
                "json_path": str(json_file),
                "error": None,
            }

            if not img_path.is_file():
                page_entry["error"] = f"Rendered image not found: {img_path}"
                atomic_write_json(json_file, page_entry)
                results_by_page[page_num] = page_entry
                continue

            t0 = time.perf_counter()
            try:
                if override_img:
                    working_img = img_path
                    rot_deg = int(orient_meta.get("applied_rotation_deg_clockwise") or 0)
                    orient_stats = orient_meta.get("cv_orientation_signals") or {}
                else:
                    working_img, rot_deg, orient_stats = detect_and_correct_orientation(
                        img_path, rapid_ocr, temp_rot_path
                    )
                page_entry["rotation_applied_deg"] = rot_deg
                page_entry["orientation_stats"] = orient_stats

                import cv2 as _cv2
                _w_img = _cv2.imread(str(working_img))
                _page_h, _page_w = (_w_img.shape[0], _w_img.shape[1]) if _w_img is not None else (None, None)
                if page_entry["canonical_dimensions"] is None and _page_w is not None:
                    page_entry["canonical_dimensions"] = {"width": int(_page_w), "height": int(_page_h)}

                conv_result = converter.convert(str(working_img))
                doc = conv_result.document
                md_text = doc.export_to_markdown() or ""
                tables = getattr(doc, "tables", []) or []

                visual_meta = {}
                if "<!-- image -->" in md_text or len(md_text.strip()) < 150:
                    visual_rec = recover_infographic_text(working_img, rapid_ocr)
                    if visual_rec["items"]:
                        page_entry["infographic_recovery_used"] = True
                        page_entry["recovered_visual_blocks"] = len(visual_rec["grouped_blocks"])
                        page_entry["vertical_tokens_reocr"] = visual_rec.get("vertical_tokens_reocr", 0)
                        page_entry["visual_items"] = visual_rec["items"]
                        visual_meta = extract_visual_diagram_metadata(working_img, visual_rec)
                        page_entry["visual_diagram_metadata"] = visual_meta
                        md_text = f"{md_text.strip()}\n\n{visual_rec['markdown']}".strip()

                sigs, tables_data = extract_table_signatures(doc, page_height=_page_h)
                page_entry["table_signatures"] = sigs
                page_entry["tables_data"] = tables_data
                verif = verify_table_financial_numbers(doc)
                page_entry["flagged_financial_values"] = verif["genuine_failures"]
                page_entry["not_verifiable_rows"] = verif["not_verifiable"]
                page_entry["questionable_ocr_cells"] = verif["questionable_cells"]

                md_file = resolved_out / f"page_{page_num:03d}.md"
                md_file.write_text(md_text, encoding="utf-8")
                page_entry["raw_markdown"] = md_text

                rss_now = round(process.memory_info().rss / (1024 * 1024), 2)
                peak_rss_mb = max(peak_rss_mb, rss_now)

                has_review_issues = bool(
                    verif["genuine_failures"]
                    or verif["questionable_cells"]
                    or verif["not_verifiable"]
                )
                has_visual_uncertainty = bool(
                    visual_meta.get("uncertain_visual_flags")
                    or visual_meta.get("chart_values_status")
                    or ("<!-- image -->" in md_text and not page_entry["infographic_recovery_used"])
                )

                if len(md_text.strip()) == 0:
                    page_entry["status"] = "FAILED"
                    page_entry["error"] = "Zero text extracted from non-blank page."
                elif has_review_issues:
                    page_entry["status"] = "NEEDS_REVIEW"
                elif has_visual_uncertainty:
                    page_entry["status"] = "PARTIAL"
                else:
                    page_entry["status"] = "COMPLETE"

                page_entry["elapsed_seconds"] = round(time.perf_counter() - t0, 3)
                page_entry["rss_mb"] = rss_now
                page_entry["markdown_chars"] = len(md_text.strip())
                page_entry["table_count"] = len(tables)
                page_entry["ocr_ran"] = len(md_text.strip()) > 0
                page_entry["markdown_path"] = str(md_file)
                page_entry["preview"] = md_text.strip()[:300]
            except Exception as exc:
                page_entry["status"] = "FAILED"
                page_entry["elapsed_seconds"] = round(time.perf_counter() - t0, 3)
                page_entry["rss_mb"] = round(process.memory_info().rss / (1024 * 1024), 2)
                peak_rss_mb = max(peak_rss_mb, page_entry["rss_mb"])
                page_entry["error"] = str(exc)
            finally:
                gc.collect()

            # Persist per-page JSON atomically for safe resume on failure
            atomic_write_json(json_file, page_entry)
            results_by_page[page_num] = page_entry

    results = [results_by_page[p] for p in unique_pages]
    cross_page_links = reconstruct_cross_page_tables(results)
    status_counts = dict(Counter(r["status"] for r in results))

    report = {
        "engine": "Docling + RapidOCR (ONNX Runtime CPU)",
        "ocr_config": ocr_config_check,
        "device": "CPU",
        "num_threads": num_threads,
        "pages_requested": unique_pages,
        "status_counts": status_counts,
        "pages_succeeded": sum(1 for r in results if r["status"] in ("COMPLETE", "PARTIAL", "NEEDS_REVIEW")),
        "pages_needing_review": status_counts.get("NEEDS_REVIEW", 0),
        "pages_partial": status_counts.get("PARTIAL", 0),
        "pages_complete": status_counts.get("COMPLETE", 0),
        "pages_failed": status_counts.get("FAILED", 0),
        "cross_page_table_links": cross_page_links,
        "converter_init_seconds": converter_init_sec,
        "total_elapsed_seconds": round(time.perf_counter() - start_total, 3),
        "rss_before_mb": rss_before_mb,
        "rss_after_init_mb": rss_after_init_mb,
        "peak_rss_mb": peak_rss_mb,
        "report_path": str(resolved_report),
        "pages": results,
    }

    atomic_write_json(resolved_report, report)

    return report


def run_stage6_safety_tests():
    """Verify atomic JSON writes, per-page provenance, sidecar convention, and 1-53 integrity."""
    import tempfile

    project_dir = Path(__file__).resolve().parent
    input_pdf = (project_dir / "data" / "Financial.pdf").resolve()
    rendered_dir = (project_dir / "data" / "rendered_pages").resolve()
    manifest_file = rendered_dir / "manifest.json"
    profile_file = (project_dir / "data" / "pdf_profile_report.json").resolve()
    audit_file = (project_dir / "data" / "stage6_preflight_audit_1_53.json").resolve()
    ext_dir = (project_dir / "data" / "extracted_pages").resolve()

    print("=" * 60)
    print("STAGE 6: EXTRACTION SAFETY & PROVENANCE TESTS")
    print("=" * 60)
    print("Current working dir:", Path.cwd())
    print("Project directory:  ", project_dir)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)

        # 1. Test atomic_write_json
        atomic_target = tmp_path / "atomic_test.json"
        atomic_write_json(atomic_target, {"ok": True, "value": 123})
        loaded = json.loads(atomic_target.read_text(encoding="utf-8"))
        tmp_leftover = atomic_target.with_name(f"{atomic_target.name}.tmp").exists()
        print("\n[Test 1] Atomic JSON Write:", loaded == {"ok": True, "value": 123}, "| leftover .tmp:", tmp_leftover)

        # 2. Test newly generated extraction into temp dir (without touching pages 1-53)
        test_out = tmp_path / "test_extracted"
        test_rep = tmp_path / "test_report.json"
        rep = extract_pages_with_docling(
            [1], rendered_dir=rendered_dir, output_dir=test_out, report_path=test_rep, resume=False
        )
        p1_json = json.loads((test_out / "page_001.json").read_text(encoding="utf-8"))
        has_prov = all(k in p1_json for k in ("extracted_at", "engine_versions", "extraction_method", "vision_sidecar_path"))
        sidecar_ok = Path(p1_json.get("vision_sidecar_path", "")).name == "page_001_vision.json"
        print("[Test 2] New Page Provenance:", has_prov)
        print("  extracted_at:     ", p1_json.get("extracted_at"))
        print("  engine_versions:  ", p1_json.get("engine_versions"))
        print("  extraction_method:", p1_json.get("extraction_method"))
        print("  vision_sidecar:   ", p1_json.get("vision_sidecar_path"), "| valid_name:", sidecar_ok)

    # 3. Verify pages 1-53 SHA-256 hashes unchanged
    audit_data = json.loads(audit_file.read_text(encoding="utf-8"))
    hash_mismatches = []
    for entry in audit_data["pages"]:
        jf = ext_dir / entry["filename"]
        if not jf.is_file() or calculate_sha256(jf) != entry["sha256"]:
            hash_mismatches.append(entry["filename"])
    print("\n[Test 3] Pages 1-53 SHA-256 unchanged:", len(hash_mismatches) == 0, "| mismatches:", hash_mismatches)

    # 4. Verify original PDF, rendered PNGs, manifest, profile unchanged
    pdf_sha = calculate_sha256(input_pdf)
    png_count = len(list(rendered_dir.glob("page_*.png")))
    print("[Test 4] Original PDF SHA-256 unchanged:", pdf_sha == audit_data["financial_pdf_sha256"])
    print("         Rendered PNGs:", png_count, "| manifest:", manifest_file.is_file(), "| profile:", profile_file.is_file())


def _parse_markdown_blocks(raw_markdown):
    """Split markdown into ordered heading/paragraph/table/image-placeholder blocks without altering text."""
    blocks = []
    if not raw_markdown:
        return blocks
    order = 0
    for para in str(raw_markdown).split("\n\n"):
        cleaned = para.strip()
        if not cleaned:
            continue
        order += 1
        if cleaned.startswith("#"):
            btype = "heading"
        elif cleaned.startswith("|") and "\n|" in cleaned:
            btype = "table_markdown"
        elif cleaned == "<!-- image -->":
            btype = "image_placeholder"
        elif cleaned.startswith("<!-- Targeted RapidOCR Visual Recovery -->"):
            btype = "ocr_visual_recovery_block"
        elif cleaned.startswith("- "):
            btype = "bullet_or_ocr_list"
        else:
            btype = "paragraph"
        blocks.append({"block_index": order, "block_type": btype, "text": cleaned})
    return blocks


def _collect_vision_sidecars(vision_sources):
    """Collect successful Gemini Vision sidecars plus failed/superseded attempts grouped by physical page."""
    verified_by_page = {}
    excluded_by_page = {}

    for spec in vision_sources:
        stage_name = spec["stage_name"]
        base_dir = resolve_project_path(spec["directory"])
        if not base_dir.exists():
            continue
        superseded = set(spec.get("superseded_files") or [])
        iterator = sorted(
            base_dir.rglob(spec["glob_pattern"])
            if spec.get("recursive")
            else base_dir.glob(spec["glob_pattern"])
        )

        for path in iterator:
            if "_stage8e" in path.name or path.name.endswith("_summary.json") or path.name == "crop_manifest.json":
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue

            pg = data.get("page_number")
            if pg is None:
                continue
            pg = int(pg)
            status = data.get("response_status")

            if path.name in superseded:
                excluded_by_page.setdefault(pg, []).append({
                    "source_stage": stage_name,
                    "sidecar_path": str(path),
                    "response_status": "SUPERSEDED",
                    "error_category": data.get("error_category"),
                    "reason": "Superseded by targeted region-crop extraction in a later stage.",
                })
                continue

            if status != "SUCCESS" or not isinstance(data.get("parsed_result"), dict):
                excluded_by_page.setdefault(pg, []).append({
                    "source_stage": stage_name,
                    "sidecar_path": str(path),
                    "response_status": status or "FAILED",
                    "error_category": data.get("error_category"),
                    "reason": data.get("error_message") or "Sidecar did not produce a valid SUCCESS JSON result.",
                })
                continue

            parsed = data["parsed_result"]
            is_axes_recovery = (
                "x_axis_tick_labels_left_to_right" in parsed
                or "y_axis_tick_labels_top_to_bottom" in parsed
            )
            entry = {
                "sidecar_id": f"{stage_name}_{path.stem}",
                "source_stage": stage_name,
                "sidecar_path": str(path),
                "sidecar_sha256": calculate_sha256(path),
                "region_id": data.get("region_id") or ("chart_axes_v2" if is_axes_recovery else "full_page"),
                "expected_kind": data.get("expected_kind") or parsed.get("page_layout_type") or parsed.get("page_summary_type"),
                "model_name": data.get("model_name"),
                "prompt_version": data.get("prompt_version"),
                "credential_label": data.get("credential_label"),
                "source_image_path": data.get("source_image_path") or data.get("input_image_path"),
                "source_image_sha256": data.get("source_image_sha256") or data.get("input_image_sha256"),
                "crop_image_path": data.get("crop_image_path"),
                "crop_sha256": data.get("crop_sha256"),
                "crop_bbox_px": data.get("crop_bbox_px"),
                "page_dims_px": data.get("page_dims_px"),
                "page_coordinate_system": data.get("page_coordinate_system") or "image_normalized_0_1000",
                "element_bbox_coordinate_system": data.get("element_bbox_coordinate_system") or "image_normalized_0_1000",
                "output_sha256": data.get("output_sha256"),
                "prompt_token_count": data.get("prompt_token_count"),
                "candidates_token_count": data.get("candidates_token_count"),
                "total_token_count": data.get("total_token_count"),
                "processing_time_seconds": data.get("processing_time_seconds"),
                "attempts_made": data.get("attempts_made"),
                "retry_count": data.get("retry_count"),
                "processed_at": data.get("processed_at"),
                "visual_elements": parsed.get("visual_elements") or [],
                "tables": parsed.get("tables") or [],
                "relationships": parsed.get("relationships") or [],
                "axis_recovery": parsed if is_axes_recovery else None,
                "uncertain_items": parsed.get("uncertain_items") or [],
            }
            verified_by_page.setdefault(pg, []).append(entry)

    return verified_by_page, excluded_by_page


def consolidate_canonical_dataset(
    baseline_extracted_dir="data/extracted_pages",
    rendered_dir="data/rendered_pages",
    profile_report_path="data/pdf_profile_report.json",
    output_dir="data/canonical_dataset",
    stage_overrides=None,
    vision_sources=None,
):
    """Consolidate native metadata, local OCR/Docling extractions, corrected rotations, and verified Gemini sidecars.

    Produces one unique JSON record per physical page without modifying any source files.
    """
    base_ext = resolve_project_path(baseline_extracted_dir)
    ren_dir = resolve_project_path(rendered_dir)
    prof_path = resolve_project_path(profile_report_path)
    out_root = resolve_project_path(output_dir)
    pages_out_dir = out_root / "pages"
    pages_out_dir.mkdir(parents=True, exist_ok=True)

    profile = json.loads(prof_path.read_text(encoding="utf-8"))
    total_pages = int(profile.get("total_physical_pages") or 0)
    doc_sha256 = profile.get("original_pdf_sha256")
    doc_filename = profile.get("original_pdf_filename")
    doc_id = (doc_sha256 or "unknown")[:16]
    profile_by_page = {int(p["page_number"]): p for p in (profile.get("pages") or [])}

    manifest_path = ren_dir / "manifest.json"
    manifest_by_page = {}
    if manifest_path.is_file():
        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        for item in manifest_data.get("pages", []):
            manifest_by_page[int(item["page_number"])] = item

    override_by_page = {}
    for ov in (stage_overrides or []):
        ov_dir = resolve_project_path(ov["extracted_dir"])
        for pg in ov.get("pages", []):
            override_by_page[int(pg)] = (ov["stage_name"], ov_dir)

    verified_vision, excluded_vision = _collect_vision_sidecars(vision_sources or [])

    status_counts = Counter()
    source_stage_counts = Counter()
    consolidated_index_pages = []
    missing_sources = []
    integrated_vision_count = 0
    consolidated_at = datetime.now(timezone.utc).isoformat()

    for pg in range(1, total_pages + 1):
        if pg in override_by_page:
            source_stage, chosen_dir = override_by_page[pg]
        else:
            source_stage, chosen_dir = "baseline_extracted_pages", base_ext

        src_json_path = chosen_dir / f"page_{pg:03d}.json"
        if not src_json_path.is_file():
            missing_sources.append({"page_number": pg, "expected_path": str(src_json_path)})
            continue

        src_data = json.loads(src_json_path.read_text(encoding="utf-8"))
        src_sha256 = calculate_sha256(src_json_path)

        man_entry = manifest_by_page.get(pg, {})
        orig_img_path = man_entry.get("image_path") or str((ren_dir / f"page_{pg:03d}.png").resolve())
        orig_img_sha = man_entry.get("sha256") or src_data.get("original_image_sha256") or (
            calculate_sha256(orig_img_path) if Path(orig_img_path).is_file() else None
        )

        canon_img_path = src_data.get("image_path") or orig_img_path
        canon_img_sha = src_data.get("corrected_image_sha256") or (
            calculate_sha256(canon_img_path) if canon_img_path and Path(canon_img_path).is_file() else None
        )

        canon_dims = src_data.get("canonical_dimensions")
        canon_sys_label = src_data.get("canonical_coordinate_system")
        if isinstance(canon_dims, dict) and canon_dims.get("width") and canon_dims.get("height"):
            img_dims = {"width": canon_dims["width"], "height": canon_dims["height"]}
            coord_sys_name = str(canon_sys_label or "upright_page_pixels")
        elif isinstance(canon_sys_label, dict) and canon_sys_label.get("width_px"):
            img_dims = {"width": canon_sys_label["width_px"], "height": canon_sys_label["height_px"]}
            coord_sys_name = canon_sys_label.get("coordinate_system") or "upright_page_pixels"
        else:
            img_dims = {
                "width": man_entry.get("width") or man_entry.get("width_px"),
                "height": man_entry.get("height") or man_entry.get("height_px"),
            }
            coord_sys_name = "rendered_page_pixels"

        pprof = profile_by_page.get(pg, {})
        raw_md = src_data.get("raw_markdown") or ""
        local_tables = src_data.get("tables_data") or []
        q_cells = src_data.get("questionable_ocr_cells") or []
        fin_flags = src_data.get("flagged_financial_values") or []
        nv_rows = src_data.get("not_verifiable_rows") or []
        vis_meta = src_data.get("visual_diagram_metadata") or {}
        ext_status = src_data.get("status") or "UNKNOWN"

        pg_vision = verified_vision.get(pg, [])
        pg_excluded = excluded_vision.get(pg, [])
        integrated_vision_count += len(pg_vision)

        if pg_vision:
            vis_status = "COMPLETE_SIDECARS" if not pg_excluded else "COMPLETE_WITH_PRIOR_FAILURES"
        elif pg_excluded:
            vis_status = "FAILED_OR_SUPERSEDED_ONLY"
        else:
            vis_status = "NONE"

        has_uncertainty = bool(
            ext_status != "COMPLETE"
            or q_cells
            or fin_flags
            or nv_rows
            or vis_meta.get("uncertain_visual_flags")
            or any(v.get("uncertain_items") for v in pg_vision)
        )

        vision_tables_count = sum(len(v.get("tables") or []) for v in pg_vision)
        if local_tables:
            table_policy = "prefer_local_tables_for_tabular_structure"
        elif vision_tables_count > 0:
            table_policy = "use_gemini_vision_tables_for_chart_or_diagram_regions"
        else:
            table_policy = "no_tables"

        record = {
            "schema_version": "canonical_page_v1",
            "document_id": doc_id,
            "document_filename": doc_filename,
            "document_sha256": doc_sha256,
            "total_document_pages": total_pages,
            "page_id": f"{doc_id}_p{pg:03d}",
            "physical_page_number": pg,
            "source_selection": {
                "source_stage": source_stage,
                "source_json_path": str(src_json_path),
                "source_json_sha256": src_sha256,
                "source_markdown_path": src_data.get("markdown_path"),
                "rendered_image_path": orig_img_path,
                "rendered_image_sha256": orig_img_sha,
                "canonical_image_path": canon_img_path,
                "canonical_image_sha256": canon_img_sha,
                "image_dimensions_px": img_dims,
                "coordinate_system": coord_sys_name,
            },
            "orientation": {
                "pdf_rotation_metadata_deg": pprof.get("rotation_metadata", 0),
                "rotation_applied_deg": src_data.get("rotation_applied_deg", 0),
                "is_orientation_corrected": source_stage in {"stage8a18", "stage8a20", "stage8a21"} or int(src_data.get("rotation_applied_deg", 0) or 0) != 0,
                "orientation_provenance": src_data.get("orientation_provenance") or src_data.get("orientation_stats"),
                "coordinate_transformation": src_data.get("coordinate_transformation"),
            },
            "page_profile": {
                "width_pt": pprof.get("width_pt"),
                "height_pt": pprof.get("height_pt"),
                "orientation": pprof.get("orientation"),
                "has_native_text": bool(pprof.get("has_native_text", False)),
                "native_char_count": int(pprof.get("native_char_count") or 0),
                "text_block_count": int(pprof.get("text_block_count") or 0),
                "image_count": int(pprof.get("image_count") or 0),
                "drawing_count": int(pprof.get("drawing_count") or 0),
                "classifications": pprof.get("classifications") or [],
            },
            "quality_and_uncertainty": {
                "extraction_status": ext_status,
                "visual_reconstruction_status": vis_status,
                "human_verified": bool(src_data.get("human_verified", False)),
                "error": src_data.get("error"),
                "questionable_ocr_cells": q_cells,
                "flagged_financial_values": fin_flags,
                "not_verifiable_rows": nv_rows,
                "visual_diagram_metadata": vis_meta,
                "has_unresolved_uncertainty": has_uncertainty,
            },
            "content": {
                "native_pdf_text": "",
                "ocr_extracted_markdown": raw_md,
                "markdown_chars": int(src_data.get("markdown_chars") or len(raw_md)),
                "structured_blocks": _parse_markdown_blocks(raw_md),
                "local_tables": local_tables,
                "table_count": int(src_data.get("table_count") or len(local_tables)),
                "local_visual_items": src_data.get("visual_items") or [],
                "recovered_visual_blocks": int(src_data.get("recovered_visual_blocks") or 0),
                "representation_policy": {
                    "primary_text_source": "ocr_extracted_markdown",
                    "table_source_policy": table_policy,
                    "preferred_visual_source": "gemini_vision_reconstructions" if pg_vision else "local_visual_items",
                },
            },
            "gemini_reconstructions": pg_vision,
            "excluded_or_superseded_vision_attempts": pg_excluded,
            "extraction_provenance": {
                "extracted_at": src_data.get("extracted_at"),
                "engine_versions": src_data.get("engine_versions"),
                "extraction_method": src_data.get("extraction_method"),
                "consolidated_at": consolidated_at,
                "canonical_record_version": "stage9_v1",
            },
        }

        out_page_path = pages_out_dir / f"page_{pg:03d}.json"
        atomic_write_json(out_page_path, record)

        status_counts[ext_status] += 1
        source_stage_counts[source_stage] += 1
        consolidated_index_pages.append({
            "physical_page_number": pg,
            "page_id": record["page_id"],
            "canonical_page_path": str(out_page_path),
            "canonical_page_sha256": calculate_sha256(out_page_path),
            "source_stage": source_stage,
            "source_json_sha256": src_sha256,
            "extraction_status": ext_status,
            "visual_reconstruction_status": vis_status,
            "gemini_sidecars_count": len(pg_vision),
            "has_unresolved_uncertainty": has_uncertainty,
        })

    dataset_index = {
        "schema_version": "canonical_dataset_index_v1",
        "consolidated_at": consolidated_at,
        "document_id": doc_id,
        "document_filename": doc_filename,
        "document_sha256": doc_sha256,
        "total_expected_pages": total_pages,
        "pages_consolidated": len(consolidated_index_pages),
        "missing_source_pages": missing_sources,
        "extraction_status_counts": dict(status_counts),
        "source_stage_counts": dict(source_stage_counts),
        "gemini_reconstructions_integrated": integrated_vision_count,
        "pages_with_gemini_reconstructions": sum(1 for x in consolidated_index_pages if x["gemini_sidecars_count"] > 0),
        "pages": consolidated_index_pages,
    }
    atomic_write_json(out_root / "canonical_dataset_index.json", dataset_index)
    return dataset_index


def validate_canonical_dataset(
    output_dir="data/canonical_dataset",
    expected_total_pages=254,
    expected_stage_overrides=None,
    expected_vision_min_count=None,
):
    """Independently verify the consolidated canonical dataset on disk without altering any files."""
    out_root = resolve_project_path(output_dir)
    pages_dir = out_root / "pages"
    index_path = out_root / "canonical_dataset_index.json"

    checks = {}
    errors = []

    if not index_path.is_file():
        return {"overall_pass": False, "errors": [f"Missing index: {index_path}"], "checks": {}}

    page_files = sorted(pages_dir.glob("page_*.json"))

    seen_pages = []
    status_counts = Counter()
    source_stage_mismatches = []
    hash_mismatches = []
    vision_page_mismatches = []
    vision_count = 0
    pages_with_vision = 0
    upgraded_status_violations = []

    expected_stage_by_pg = {}
    for ov in (expected_stage_overrides or []):
        for pg in ov.get("pages", []):
            expected_stage_by_pg[int(pg)] = (ov["stage_name"], resolve_project_path(ov["extracted_dir"]))

    for pf in page_files:
        try:
            rec = json.loads(pf.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"Invalid JSON in {pf.name}: {exc}")
            continue

        pg = rec.get("physical_page_number")
        seen_pages.append(pg)
        if pg != int(pf.stem.split("_")[1]):
            errors.append(f"Filename vs physical_page_number mismatch in {pf.name}: {pg}")

        sel = rec.get("source_selection") or {}
        src_path = Path(sel.get("source_json_path") or "")
        if not src_path.is_file():
            hash_mismatches.append((pg, "missing source_json_path"))
        elif calculate_sha256(src_path) != sel.get("source_json_sha256"):
            hash_mismatches.append((pg, "source_json_sha256 mismatch"))
        else:
            src_raw = json.loads(src_path.read_text(encoding="utf-8"))
            if rec.get("quality_and_uncertainty", {}).get("extraction_status") != src_raw.get("status"):
                upgraded_status_violations.append((pg, src_raw.get("status"), rec["quality_and_uncertainty"].get("extraction_status")))

        canon_img = Path(sel.get("canonical_image_path") or "")
        if not canon_img.is_file() or calculate_sha256(canon_img) != sel.get("canonical_image_sha256"):
            hash_mismatches.append((pg, "canonical_image_sha256 mismatch"))

        if pg in expected_stage_by_pg:
            exp_stage, exp_dir = expected_stage_by_pg[pg]
            if sel.get("source_stage") != exp_stage or Path(sel.get("source_json_path") or "").parent.resolve() != exp_dir.resolve():
                source_stage_mismatches.append((pg, exp_stage, sel.get("source_stage")))

        st = (rec.get("quality_and_uncertainty") or {}).get("extraction_status")
        status_counts[st] += 1

        vrecs = rec.get("gemini_reconstructions") or []
        if vrecs:
            pages_with_vision += 1
        for vr in vrecs:
            vision_count += 1
            spath = Path(vr.get("sidecar_path") or "")
            if not spath.is_file() or calculate_sha256(spath) != vr.get("sidecar_sha256"):
                vision_page_mismatches.append((pg, vr.get("sidecar_id"), "sidecar missing or hash mismatch"))
            else:
                sraw = json.loads(spath.read_text(encoding="utf-8"))
                if int(sraw.get("page_number", -1)) != pg or sraw.get("response_status") != "SUCCESS":
                    vision_page_mismatches.append((pg, vr.get("sidecar_id"), "page/status mismatch"))

    missing_nums = sorted(set(range(1, expected_total_pages + 1)) - set(seen_pages))
    dup_nums = [n for n, cnt in Counter(seen_pages).items() if cnt > 1]

    checks["exact_page_count"] = (len(page_files) == expected_total_pages)
    checks["contiguous_1_to_N"] = (not missing_nums and not dup_nums)
    checks["designated_rotated_sources_match"] = (not source_stage_mismatches)
    checks["all_source_and_image_hashes_match"] = (not hash_mismatches)
    checks["all_vision_sidecars_valid_and_page_matched"] = (not vision_page_mismatches)
    checks["statuses_preserved_without_upgrade"] = (not upgraded_status_violations)
    if expected_vision_min_count is not None:
        checks["expected_vision_count_met"] = (vision_count >= expected_vision_min_count)

    overall_pass = all(checks.values()) and not errors
    report = {
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "stage": "Stage 9 Validation",
        "overall_pass": overall_pass,
        "total_canonical_pages": len(page_files),
        "missing_page_numbers": missing_nums,
        "duplicate_page_numbers": dup_nums,
        "extraction_status_counts": dict(status_counts),
        "gemini_reconstructions_integrated": vision_count,
        "pages_with_gemini_reconstructions": pages_with_vision,
        "source_stage_mismatches": source_stage_mismatches,
        "hash_mismatches": hash_mismatches,
        "vision_page_mismatches": vision_page_mismatches,
        "upgraded_status_violations": upgraded_status_violations,
        "checks": checks,
        "errors": errors,
    }
    atomic_write_json(out_root / "stage9_validation_report.json", report)
    return report


# ==============================================================================
# MULTI-FORMAT DOCUMENT EXTRACTION (DOCX, XLSX, CSV, TXT, MD)
# ==============================================================================

MULTI_FORMAT_MIME_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
    "txt": "text/plain",
    "md": "text/markdown",
}


def _decode_text_bytes(raw_bytes):
    """Decode raw bytes into Unicode text with BOM awareness and encoding fallbacks."""
    if not raw_bytes:
        return "", "utf-8"

    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        return raw_bytes.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    if raw_bytes.startswith(b"\xff\xfe") or raw_bytes.startswith(b"\xfe\xff"):
        return raw_bytes.decode("utf-16", errors="replace"), "utf-16"

    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace"), "utf-8-replace"


def _escape_md_cell(value):
    """Normalize a table cell for Markdown display without dropping numeric content."""
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    text = " ".join(part.strip() for part in text.splitlines() if part.strip())
    return text.replace("|", "\\|")


def _rows_to_markdown_table(headers, rows):
    """Render headers and rows into a clean GFM Markdown table string."""
    cols = max([len(headers)] + [len(r) for r in rows] + [1])
    norm_headers = [_escape_md_cell(headers[i] if i < len(headers) else "") for i in range(cols)]
    lines = [
        "| " + " | ".join(norm_headers) + " |",
        "| " + " | ".join("---" for _ in range(cols)) + " |",
    ]
    for row in rows:
        norm_row = [_escape_md_cell(row[i] if i < len(row) else "") for i in range(cols)]
        lines.append("| " + " | ".join(norm_row) + " |")
    return "\n".join(lines)


def _normalize_cell_value(value):
    """Convert cell values (numbers, dates, booleans, formulas, strings) into clean strings."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:g}" if abs(value) >= 1e12 else str(value).rstrip("0").rstrip(".") if "." in str(value) else str(value)
    return str(value).strip()


def _infer_unit_hint(text):
    """Look for a simple unit notation such as ($000), (£m), (%), or USD in a title/text."""
    if not text:
        return None
    m = re.search(r"(\([^)]*(?:£|\$|€|%|000|bn|mn|m|usd|gbp|eur)[^)]*\)|£m|£bn|\$m|\$bn)", str(text), re.IGNORECASE)
    return m.group(0).strip() if m else None


def _build_table_dict(
    table_index,
    headers,
    rows,
    title=None,
    sheet_name=None,
    unit_hint=None,
    extraction_method="local",
):
    """Build a canonical local_tables entry compatible with Stage 10 chunker.chunk_local_table."""
    clean_headers = [_normalize_cell_value(h) for h in headers]
    max_cols = max([len(clean_headers)] + [len(r) for r in rows] + [0])
    if max_cols == 0:
        return None

    while len(clean_headers) < max_cols:
        clean_headers.append(f"Column {len(clean_headers) + 1}")
    for idx, h in enumerate(clean_headers):
        if not h:
            clean_headers[idx] = f"Column {idx + 1}"

    clean_rows = []
    for raw_r in rows:
        norm_r = [_normalize_cell_value(raw_r[i] if i < len(raw_r) else "") for i in range(max_cols)]
        if any(cell != "" for cell in norm_r):
            clean_rows.append(norm_r)

    if not clean_rows and not any(headers):
        return None

    md_table = _rows_to_markdown_table(clean_headers, clean_rows)
    resolved_unit = unit_hint or _infer_unit_hint(title) or _infer_unit_hint(" ".join(clean_headers))
    return {
        "table_index": int(table_index),
        "sheet_name": sheet_name,
        "table_title": title,
        "unit_hint": resolved_unit,
        "headers": clean_headers,
        "rows": clean_rows,
        "row_count": len(clean_rows),
        "col_count": max_cols,
        "raw_markdown": md_table,
        "markdown": md_table,
        "extraction_method": extraction_method,
    }


def _build_common_unit_record(
    document_id,
    document_filename,
    document_sha256,
    file_format,
    mime_type,
    unit_index,
    total_units,
    unit_metadata,
    structured_blocks,
    local_tables,
    raw_text="",
    markdown_text="",
    extraction_method="local",
    extraction_status="COMPLETE",
    error=None,
):
    """Build a canonical_page_v1-compatible unit record for chunker.chunk_single_page."""
    unit_num = int(unit_index)
    md_out = markdown_text or "\n\n".join(b.get("text", "") for b in structured_blocks if b.get("text"))
    return {
        "schema_version": "canonical_page_v1",
        "document_id": document_id,
        "document_filename": document_filename,
        "document_sha256": document_sha256,
        "total_document_pages": int(total_units),
        "page_id": f"{document_id}_u{unit_num:03d}",
        "physical_page_number": unit_num,
        "file_format": file_format,
        "mime_type": mime_type,
        "unit_metadata": unit_metadata,
        "source_selection": {
            "source_stage": f"multiformat_{file_format}",
            "source_json_path": None,
            "source_json_sha256": None,
            "source_markdown_path": None,
            "rendered_image_path": None,
            "rendered_image_sha256": None,
            "canonical_image_path": None,
            "canonical_image_sha256": None,
            "image_dimensions_px": None,
            "coordinate_system": "document_unit_logical",
            "file_format": file_format,
            "mime_type": mime_type,
            "unit_metadata": unit_metadata,
        },
        "orientation": {
            "pdf_rotation_metadata_deg": 0,
            "rotation_applied_deg": 0,
            "is_orientation_corrected": False,
            "orientation_provenance": None,
            "coordinate_transformation": None,
        },
        "page_profile": {
            "width_pt": None,
            "height_pt": None,
            "orientation": "logical",
            "has_native_text": bool(raw_text or md_out),
            "native_char_count": len(raw_text or md_out),
            "text_block_count": len(structured_blocks),
            "image_count": 0,
            "drawing_count": 0,
            "classifications": [f"format:{file_format}", f"extraction:{extraction_method}"],
        },
        "quality_and_uncertainty": {
            "extraction_status": extraction_status,
            "visual_reconstruction_status": "NONE",
            "human_verified": False,
            "error": error,
            "questionable_ocr_cells": [],
            "flagged_financial_values": [],
            "not_verifiable_rows": [],
            "visual_diagram_metadata": {},
            "has_unresolved_uncertainty": extraction_status != "COMPLETE" or bool(error),
        },
        "content": {
            "native_pdf_text": raw_text,
            "ocr_extracted_markdown": md_out,
            "markdown_chars": len(md_out),
            "structured_blocks": structured_blocks,
            "local_tables": local_tables,
            "table_policy": (
                "prefer_local_tables_for_tabular_structure"
                if local_tables
                else "no_tables"
            ),
        },
        "gemini_reconstructions": [],
    }


def _failure_extraction_result(
    document_id,
    filename,
    sha256,
    file_format,
    mime_type,
    error_message,
    error_type="extraction_error",
):
    """Return a consistent failure dictionary for unreadable, corrupt, or encrypted attachments."""
    return {
        "success": False,
        "document_id": document_id,
        "filename": filename,
        "sha256": sha256,
        "file_format": file_format,
        "mime_type": mime_type,
        "extraction_status": "FAILED",
        "error_type": error_type,
        "error": error_message,
        "warnings": [],
        "total_units": 0,
        "unit_records": [],
    }


def extract_docx_document(
    file_path,
    original_filename=None,
    file_sha256=None,
    mime_type=None,
    document_id=None,
):
    """Extract headings, paragraphs, lists, tables, and headers/footers from a DOCX file."""
    import zipfile
    import docx
    from docx.text.paragraph import Paragraph
    from docx.table import Table

    path = Path(file_path)
    filename = original_filename or path.name
    sha256 = file_sha256 or calculate_sha256(path)
    doc_id = document_id or sha256[:16]
    mime = mime_type or MULTI_FORMAT_MIME_TYPES["docx"]

    try:
        with open(path, "rb") as f:
            magic = f.read(16)
    except Exception as exc:
        return _failure_extraction_result(
            doc_id, filename, sha256, "docx", mime,
            f"Could not open DOCX file '{filename}': {exc}",
            error_type="io_error",
        )

    if magic.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return _failure_extraction_result(
            doc_id, filename, sha256, "docx", mime,
            f"DOCX file '{filename}' appears password-protected or encrypted (OLE2 container).",
            error_type="password_protected",
        )

    if not zipfile.is_zipfile(path):
        return _failure_extraction_result(
            doc_id, filename, sha256, "docx", mime,
            f"DOCX file '{filename}' is corrupted or not a valid OOXML ZIP archive.",
            error_type="corrupted",
        )

    try:
        document = docx.Document(str(path))
    except Exception as exc:
        msg = str(exc)
        err_type = "password_protected" if "encrypt" in msg.lower() or "password" in msg.lower() else "corrupted"
        return _failure_extraction_result(
            doc_id, filename, sha256, "docx", mime,
            f"Failed to parse DOCX file '{filename}': {exc}",
            error_type=err_type,
        )

    blocks = []
    local_tables = []
    raw_lines = []
    md_parts = []
    block_idx = 0
    table_idx = 0
    last_heading_or_caption = None

    def _add_block(block_type, text):
        nonlocal block_idx
        cleaned = str(text or "").strip()
        if not cleaned:
            return
        block_idx += 1
        blocks.append({"block_index": block_idx, "block_type": block_type, "text": cleaned})
        raw_lines.append(cleaned)
        md_parts.append(cleaned)

    try:
        # Walk direct body children in document reading order (paragraphs + tables)
        for child in document.element.body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                para = Paragraph(child, document)
                text = para.text.strip()
                if not text:
                    continue
                style_name = str(getattr(para.style, "name", "") or "")
                heading_match = re.match(r"Heading\s*(\d+)", style_name, re.IGNORECASE)
                if heading_match:
                    level = min(max(int(heading_match.group(1)), 1), 6)
                    md_heading = f"{'#' * level} {text}"
                    _add_block("heading", md_heading)
                    last_heading_or_caption = text
                elif style_name.lower() == "title":
                    _add_block("heading", f"# {text}")
                    last_heading_or_caption = text
                elif style_name.lower() == "subtitle":
                    _add_block("heading", f"## {text}")
                    last_heading_or_caption = text
                elif "list" in style_name.lower() or para._p.pPr is not None and getattr(para._p.pPr, "numPr", None) is not None:
                    _add_block("bullet_or_ocr_list", f"- {text}")
                else:
                    _add_block("paragraph", text)
                    if len(text) <= 140 and text.endswith(":"):
                        last_heading_or_caption = text.rstrip(":")
            elif tag == "tbl":
                tbl = Table(child, document)
                extracted_rows = []
                for row in tbl.rows:
                    # Deduplicate merged horizontal cells gracefully if identical adjacent object refs appear
                    row_vals = []
                    prev_tc = None
                    for cell in row.cells:
                        if cell._tc is prev_tc:
                            row_vals.append("")
                        else:
                            row_vals.append(" ".join(cell.text.split()))
                        prev_tc = cell._tc
                    if any(v != "" for v in row_vals):
                        extracted_rows.append(row_vals)
                if not extracted_rows:
                    continue
                table_idx += 1
                headers = extracted_rows[0]
                data_rows = extracted_rows[1:]
                tbl_dict = _build_table_dict(
                    table_index=table_idx,
                    headers=headers,
                    rows=data_rows,
                    title=last_heading_or_caption,
                    sheet_name=None,
                    extraction_method="python_docx",
                )
                if tbl_dict:
                    local_tables.append(tbl_dict)
                    raw_lines.append(tbl_dict["markdown"])
                    md_parts.append(tbl_dict["markdown"])

        # Append unique non-empty header/footer notes if any
        extra_notes = []
        seen_hf = set()
        for sec in document.sections:
            for hf in (sec.header, sec.footer):
                for p in hf.paragraphs:
                    txt = p.text.strip()
                    if txt and txt not in seen_hf:
                        seen_hf.add(txt)
                        extra_notes.append(txt)
        if extra_notes:
            _add_block("paragraph", "Document Header/Footer Notes: " + " | ".join(extra_notes))
    except Exception as exc:
        return _failure_extraction_result(
            doc_id, filename, sha256, "docx", mime,
            f"Error reading contents of DOCX '{filename}': {exc}",
            error_type="corrupted",
        )

    warnings = []
    if not blocks and not local_tables:
        warnings.append(f"DOCX file '{filename}' contained no extractable text or tables.")
        ext_status = "PARTIAL"
    else:
        ext_status = "COMPLETE"

    unit_meta = {
        "unit_type": "document",
        "unit_index": 1,
        "unit_name": filename,
        "sheet_name": None,
        "file_format": "docx",
        "table_count": len(local_tables),
        "block_count": len(blocks),
    }
    record = _build_common_unit_record(
        document_id=doc_id,
        document_filename=filename,
        document_sha256=sha256,
        file_format="docx",
        mime_type=mime,
        unit_index=1,
        total_units=1,
        unit_metadata=unit_meta,
        structured_blocks=blocks,
        local_tables=local_tables,
        raw_text="\n\n".join(raw_lines),
        markdown_text="\n\n".join(md_parts),
        extraction_method="python_docx",
        extraction_status=ext_status,
        error=warnings[0] if warnings else None,
    )
    return {
        "success": True,
        "document_id": doc_id,
        "filename": filename,
        "sha256": sha256,
        "file_format": "docx",
        "mime_type": mime,
        "extraction_status": ext_status,
        "error_type": None,
        "error": None,
        "warnings": warnings,
        "total_units": 1,
        "unit_records": [record],
    }


def _split_xlsx_sheet_into_tables_and_notes(raw_rows, sheet_name):
    """Split a trimmed 2D worksheet grid into preamble notes and cohesive tables."""
    # Trim completely blank trailing rows and trailing empty columns
    non_empty_row_indices = [
        i for i, row in enumerate(raw_rows) if any(_normalize_cell_value(v) != "" for v in row)
    ]
    if not non_empty_row_indices:
        return [], []

    blocks_by_blank = []
    current = []
    for r_idx in range(non_empty_row_indices[0], non_empty_row_indices[-1] + 1):
        row = raw_rows[r_idx]
        if any(_normalize_cell_value(v) != "" for v in row):
            current.append(row)
        elif current:
            blocks_by_blank.append(current)
            current = []
    if current:
        blocks_by_blank.append(current)

    preamble_notes = []
    tables = []
    table_idx = 0
    pending_title = None

    for grp in blocks_by_blank:
        # Trim empty leading/trailing columns inside group
        norm_grp = [[_normalize_cell_value(c) for c in r] for r in grp]
        # Remove empty trailing columns per group
        used_cols = [
            c_idx for c_idx in range(max(len(r) for r in norm_grp))
            if any(c_idx < len(r) and r[c_idx] != "" for r in norm_grp)
        ]
        if not used_cols:
            continue
        min_c, max_c = used_cols[0], used_cols[-1]
        trimmed = [r[min_c:max_c + 1] if len(r) > min_c else [] for r in norm_grp]
        trimmed = [r + [""] * ((max_c - min_c + 1) - len(r)) for r in trimmed]

        # Single-row single-populated-cell group before a table acts as section title
        if len(trimmed) == 1 and sum(1 for c in trimmed[0] if c != "") == 1:
            note_text = next(c for c in trimmed[0] if c != "")
            preamble_notes.append(note_text)
            pending_title = note_text
            continue

        # Peel off single-cell banner/title rows at the top of a multi-row group
        while len(trimmed) > 2 and sum(1 for c in trimmed[0] if c != "") == 1 and sum(1 for c in trimmed[1] if c != "") >= 2:
            banner = next(c for c in trimmed[0] if c != "")
            preamble_notes.append(banner)
            pending_title = f"{pending_title} - {banner}" if pending_title else banner
            trimmed = trimmed[1:]

        headers = trimmed[0]
        data_rows = trimmed[1:]
        if not data_rows and sum(1 for c in headers if c != "") <= 2:
            preamble_notes.append(" | ".join(c for c in headers if c != ""))
            continue

        table_idx += 1
        title = pending_title or f"Worksheet {sheet_name}" + (f" (Table {table_idx})" if table_idx > 1 else "")
        tbl = _build_table_dict(
            table_index=table_idx,
            headers=headers,
            rows=data_rows,
            title=title,
            sheet_name=sheet_name,
            unit_hint=_infer_unit_hint(pending_title),
            extraction_method="openpyxl",
        )
        if tbl:
            tables.append(tbl)
        pending_title = None

    return preamble_notes, tables


def extract_xlsx_document(
    file_path,
    original_filename=None,
    file_sha256=None,
    mime_type=None,
    document_id=None,
    max_rows_per_sheet=5000,
    max_cols_per_sheet=100,
):
    """Extract worksheets, headers, rows, and metadata from an XLSX workbook safely."""
    import zipfile
    import openpyxl

    path = Path(file_path)
    filename = original_filename or path.name
    sha256 = file_sha256 or calculate_sha256(path)
    doc_id = document_id or sha256[:16]
    mime = mime_type or MULTI_FORMAT_MIME_TYPES["xlsx"]

    try:
        with open(path, "rb") as f:
            magic = f.read(16)
    except Exception as exc:
        return _failure_extraction_result(
            doc_id, filename, sha256, "xlsx", mime,
            f"Could not open XLSX file '{filename}': {exc}",
            error_type="io_error",
        )

    if magic.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return _failure_extraction_result(
            doc_id, filename, sha256, "xlsx", mime,
            f"XLSX file '{filename}' appears password-protected or encrypted (OLE2 container).",
            error_type="password_protected",
        )

    if not zipfile.is_zipfile(path):
        return _failure_extraction_result(
            doc_id, filename, sha256, "xlsx", mime,
            f"XLSX file '{filename}' is corrupted or not a valid OOXML ZIP archive.",
            error_type="corrupted",
        )

    wb_values = None
    wb_formulas = None
    try:
        wb_values = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        wb_formulas = openpyxl.load_workbook(str(path), read_only=True, data_only=False)
        sheet_names = list(wb_values.sheetnames)
    except Exception as exc:
        for wb in (wb_values, wb_formulas):
            if wb is not None:
                try:
                    wb.close()
                except Exception:
                    pass
        msg = str(exc)
        err_type = "password_protected" if "encrypt" in msg.lower() or "password" in msg.lower() else "corrupted"
        return _failure_extraction_result(
            doc_id, filename, sha256, "xlsx", mime,
            f"Failed to parse XLSX workbook '{filename}': {exc}",
            error_type=err_type,
        )

    warnings = []
    sheet_payloads = []
    try:
        for s_name in sheet_names:
            ws_val = wb_values[s_name]
            ws_frm = wb_formulas[s_name]
            raw_rows = []
            truncated_rows = False
            for r_i, (vals_row, frm_row) in enumerate(
                zip(
                    ws_val.iter_rows(values_only=True),
                    ws_frm.iter_rows(values_only=True),
                ),
                start=1,
            ):
                if r_i > max_rows_per_sheet:
                    truncated_rows = True
                    break
                merged_row = []
                for c_i, (v_cell, f_cell) in enumerate(zip(vals_row, frm_row), start=1):
                    if c_i > max_cols_per_sheet:
                        break
                    if v_cell is not None:
                        merged_row.append(v_cell)
                    elif isinstance(f_cell, str) and f_cell.startswith("="):
                        merged_row.append(f_cell)
                    else:
                        merged_row.append(None)
                raw_rows.append(merged_row)

            if truncated_rows:
                warnings.append(
                    f"Worksheet '{s_name}' truncated to first {max_rows_per_sheet} rows."
                )

            notes, tables = _split_xlsx_sheet_into_tables_and_notes(raw_rows, s_name)
            if not notes and not tables:
                warnings.append(f"Worksheet '{s_name}' is empty and was skipped.")
                continue
            sheet_payloads.append((s_name, notes, tables))
    except Exception as exc:
        return _failure_extraction_result(
            doc_id, filename, sha256, "xlsx", mime,
            f"Error reading worksheets of '{filename}': {exc}",
            error_type="corrupted",
        )
    finally:
        for wb in (wb_values, wb_formulas):
            if wb is not None:
                try:
                    wb.close()
                except Exception:
                    pass

    if not sheet_payloads:
        return _failure_extraction_result(
            doc_id, filename, sha256, "xlsx", mime,
            f"XLSX workbook '{filename}' contains no non-empty worksheets.",
            error_type="empty_content",
        )

    total_units = len(sheet_payloads)
    unit_records = []
    for idx, (s_name, notes, tables) in enumerate(sheet_payloads, start=1):
        blocks = [{"block_index": 1, "block_type": "heading", "text": f"# Sheet: {s_name}"}]
        b_idx = 1
        for note in notes:
            b_idx += 1
            blocks.append({"block_index": b_idx, "block_type": "paragraph", "text": note})
        md_parts = [b["text"] for b in blocks] + [t["markdown"] for t in tables]
        raw_text = "\n\n".join(md_parts)
        unit_meta = {
            "unit_type": "sheet",
            "unit_index": idx,
            "unit_name": s_name,
            "sheet_name": s_name,
            "file_format": "xlsx",
            "table_count": len(tables),
            "row_count": sum(t["row_count"] for t in tables),
        }
        unit_records.append(
            _build_common_unit_record(
                document_id=doc_id,
                document_filename=filename,
                document_sha256=sha256,
                file_format="xlsx",
                mime_type=mime,
                unit_index=idx,
                total_units=total_units,
                unit_metadata=unit_meta,
                structured_blocks=blocks,
                local_tables=tables,
                raw_text=raw_text,
                markdown_text=raw_text,
                extraction_method="openpyxl",
                extraction_status="PARTIAL" if warnings else "COMPLETE",
                error=None,
            )
        )

    return {
        "success": True,
        "document_id": doc_id,
        "filename": filename,
        "sha256": sha256,
        "file_format": "xlsx",
        "mime_type": mime,
        "extraction_status": "PARTIAL" if any("truncated" in w.lower() for w in warnings) else "COMPLETE",
        "error_type": None,
        "error": None,
        "warnings": warnings,
        "total_units": total_units,
        "unit_records": unit_records,
    }


def extract_csv_document(
    file_path,
    original_filename=None,
    file_sha256=None,
    mime_type=None,
    document_id=None,
):
    """Extract delimited tabular content from a CSV file with delimiter and encoding detection."""
    import csv
    import io

    path = Path(file_path)
    filename = original_filename or path.name
    sha256 = file_sha256 or calculate_sha256(path)
    doc_id = document_id or sha256[:16]
    mime = mime_type or MULTI_FORMAT_MIME_TYPES["csv"]

    try:
        raw_bytes = path.read_bytes()
    except Exception as exc:
        return _failure_extraction_result(
            doc_id, filename, sha256, "csv", mime,
            f"Could not read CSV file '{filename}': {exc}",
            error_type="io_error",
        )

    text, encoding = _decode_text_bytes(raw_bytes)
    if not text.strip():
        return _failure_extraction_result(
            doc_id, filename, sha256, "csv", mime,
            f"CSV file '{filename}' is empty.",
            error_type="empty_content",
        )

    sample = "\n".join(text.splitlines()[:25])
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        # Fallback: pick candidate delimiter with highest consistent count across first 10 lines
        lines = [ln for ln in text.splitlines()[:10] if ln.strip()]
        best_delim, best_score = ",", 0
        for cand in (",", ";", "\t", "|"):
            counts = [ln.count(cand) for ln in lines]
            if counts and min(counts) > 0 and sum(counts) > best_score:
                best_score = sum(counts)
                best_delim = cand
        delimiter = best_delim

    try:
        rows = [
            [cell.strip() for cell in row]
            for row in csv.reader(io.StringIO(text), delimiter=delimiter)
            if any(str(cell).strip() for cell in row)
        ]
    except Exception as exc:
        return _failure_extraction_result(
            doc_id, filename, sha256, "csv", mime,
            f"Failed to parse CSV file '{filename}': {exc}",
            error_type="corrupted",
        )

    if not rows:
        return _failure_extraction_result(
            doc_id, filename, sha256, "csv", mime,
            f"CSV file '{filename}' contains no non-empty rows.",
            error_type="empty_content",
        )

    headers = rows[0]
    data_rows = rows[1:]
    tbl = _build_table_dict(
        table_index=1,
        headers=headers,
        rows=data_rows,
        title=Path(filename).stem,
        sheet_name=None,
        extraction_method="python_csv",
    )
    if not tbl:
        return _failure_extraction_result(
            doc_id, filename, sha256, "csv", mime,
            f"CSV file '{filename}' yielded no valid tabular structure.",
            error_type="corrupted",
        )

    summary_text = (
        f"# {filename}\n\n"
        f"CSV dataset with {tbl['row_count']} data rows and {tbl['col_count']} columns "
        f"(columns: {', '.join(tbl['headers'])}; encoding: {encoding})."
    )
    blocks = [
        {"block_index": 1, "block_type": "heading", "text": f"# {filename}"},
        {
            "block_index": 2,
            "block_type": "paragraph",
            "text": (
                f"CSV dataset with {tbl['row_count']} data rows and {tbl['col_count']} columns "
                f"(columns: {', '.join(tbl['headers'])}; delimiter: {repr(delimiter)}; encoding: {encoding})."
            ),
        },
    ]
    unit_meta = {
        "unit_type": "table",
        "unit_index": 1,
        "unit_name": filename,
        "sheet_name": None,
        "file_format": "csv",
        "encoding": encoding,
        "delimiter": delimiter,
        "row_count": tbl["row_count"],
        "col_count": tbl["col_count"],
    }
    record = _build_common_unit_record(
        document_id=doc_id,
        document_filename=filename,
        document_sha256=sha256,
        file_format="csv",
        mime_type=mime,
        unit_index=1,
        total_units=1,
        unit_metadata=unit_meta,
        structured_blocks=blocks,
        local_tables=[tbl],
        raw_text=summary_text + "\n\n" + tbl["markdown"],
        markdown_text=summary_text + "\n\n" + tbl["markdown"],
        extraction_method="python_csv",
        extraction_status="COMPLETE",
    )
    return {
        "success": True,
        "document_id": doc_id,
        "filename": filename,
        "sha256": sha256,
        "file_format": "csv",
        "mime_type": mime,
        "extraction_status": "COMPLETE",
        "error_type": None,
        "error": None,
        "warnings": [],
        "total_units": 1,
        "unit_records": [record],
    }


def extract_txt_or_md_document(
    file_path,
    file_format="txt",
    original_filename=None,
    file_sha256=None,
    mime_type=None,
    document_id=None,
):
    """Extract structured blocks and any Markdown tables from a TXT or MD file."""
    path = Path(file_path)
    filename = original_filename or path.name
    sha256 = file_sha256 or calculate_sha256(path)
    doc_id = document_id or sha256[:16]
    fmt = "md" if str(file_format).lower() == "md" else "txt"
    mime = mime_type or MULTI_FORMAT_MIME_TYPES[fmt]

    try:
        raw_bytes = path.read_bytes()
    except Exception as exc:
        return _failure_extraction_result(
            doc_id, filename, sha256, fmt, mime,
            f"Could not read {fmt.upper()} file '{filename}': {exc}",
            error_type="io_error",
        )

    text, encoding = _decode_text_bytes(raw_bytes)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return _failure_extraction_result(
            doc_id, filename, sha256, fmt, mime,
            f"{fmt.upper()} file '{filename}' is empty.",
            error_type="empty_content",
        )

    blocks = []
    local_tables = []

    if fmt == "md":
        # Parse lines respecting fenced code blocks so blank lines inside ```...``` stay intact
        lines = normalized.splitlines()
        raw_segments = []
        buf = []
        in_fence = False
        for ln in lines:
            stripped = ln.strip()
            if stripped.startswith("```"):
                in_fence = not in_fence
                buf.append(ln)
                continue
            if not in_fence and stripped == "":
                if buf:
                    raw_segments.append("\n".join(buf).strip())
                    buf = []
            elif not in_fence and stripped.startswith("#"):
                if buf:
                    raw_segments.append("\n".join(buf).strip())
                    buf = []
                raw_segments.append(stripped)
            else:
                buf.append(ln)
        if buf:
            raw_segments.append("\n".join(buf).strip())

        b_idx = 0
        t_idx = 0
        last_heading = Path(filename).stem
        for seg in raw_segments:
            if not seg:
                continue
            if seg.startswith("#"):
                b_idx += 1
                blocks.append({"block_index": b_idx, "block_type": "heading", "text": seg})
                last_heading = seg.lstrip("#").strip() or last_heading
            elif seg.startswith("|") and "\n|" in seg:
                # Parse GFM pipe table into structured local_table
                tbl_lines = [l.strip() for l in seg.splitlines() if l.strip().startswith("|")]
                parsed_rows = []
                for idx_l, tl in enumerate(tbl_lines):
                    cells = [c.strip() for c in tl.strip("|").split("|")]
                    if idx_l == 1 and all(re.match(r"^:?-{2,}:?$", c or "") for c in cells):
                        continue
                    parsed_rows.append(cells)
                if len(parsed_rows) >= 2:
                    t_idx += 1
                    tbl = _build_table_dict(
                        table_index=t_idx,
                        headers=parsed_rows[0],
                        rows=parsed_rows[1:],
                        title=last_heading,
                        extraction_method="markdown_table",
                    )
                    if tbl:
                        local_tables.append(tbl)
                        continue
                b_idx += 1
                blocks.append({"block_index": b_idx, "block_type": "paragraph", "text": seg})
            elif seg.startswith("- ") or seg.startswith("* "):
                b_idx += 1
                blocks.append({"block_index": b_idx, "block_type": "bullet_or_ocr_list", "text": seg})
            else:
                b_idx += 1
                blocks.append({"block_index": b_idx, "block_type": "paragraph", "text": seg})
    else:
        # Plain TXT: keep top heading or split on blank lines
        raw_paras = [p.strip() for p in re.split(r"\n\s*\n", normalized) if p.strip()]
        blocks.append({"block_index": 1, "block_type": "heading", "text": f"# {filename}"})
        b_idx = 1
        for para in raw_paras:
            b_idx += 1
            first_line = para.splitlines()[0].strip() if para else ""
            if len(para.splitlines()) == 1 and len(first_line) <= 90 and (first_line.isupper() or first_line.endswith(":")):
                blocks.append({"block_index": b_idx, "block_type": "heading", "text": f"## {first_line.rstrip(':')}"})
            else:
                blocks.append({"block_index": b_idx, "block_type": "paragraph", "text": para})

    md_parts = [b["text"] for b in blocks] + [t["markdown"] for t in local_tables]
    md_out = "\n\n".join(md_parts)
    unit_meta = {
        "unit_type": "document",
        "unit_index": 1,
        "unit_name": filename,
        "sheet_name": None,
        "file_format": fmt,
        "encoding": encoding,
        "table_count": len(local_tables),
        "block_count": len(blocks),
    }
    record = _build_common_unit_record(
        document_id=doc_id,
        document_filename=filename,
        document_sha256=sha256,
        file_format=fmt,
        mime_type=mime,
        unit_index=1,
        total_units=1,
        unit_metadata=unit_meta,
        structured_blocks=blocks,
        local_tables=local_tables,
        raw_text=normalized,
        markdown_text=md_out,
        extraction_method=f"plain_{fmt}",
        extraction_status="COMPLETE",
    )
    return {
        "success": True,
        "document_id": doc_id,
        "filename": filename,
        "sha256": sha256,
        "file_format": fmt,
        "mime_type": mime,
        "extraction_status": "COMPLETE",
        "error_type": None,
        "error": None,
        "warnings": [],
        "total_units": 1,
        "unit_records": [record],
    }


def extract_document_units(
    file_path,
    file_format,
    original_filename=None,
    file_sha256=None,
    mime_type=None,
    document_id=None,
):
    """Unified multi-format extractor dispatcher for DOCX, XLSX, CSV, TXT, and MD."""
    fmt = str(file_format or "").strip().lower().lstrip(".")
    if fmt == "docx":
        return extract_docx_document(
            file_path,
            original_filename=original_filename,
            file_sha256=file_sha256,
            mime_type=mime_type,
            document_id=document_id,
        )
    if fmt == "xlsx":
        return extract_xlsx_document(
            file_path,
            original_filename=original_filename,
            file_sha256=file_sha256,
            mime_type=mime_type,
            document_id=document_id,
        )
    if fmt == "csv":
        return extract_csv_document(
            file_path,
            original_filename=original_filename,
            file_sha256=file_sha256,
            mime_type=mime_type,
            document_id=document_id,
        )
    if fmt in ("txt", "md"):
        return extract_txt_or_md_document(
            file_path,
            file_format=fmt,
            original_filename=original_filename,
            file_sha256=file_sha256,
            mime_type=mime_type,
            document_id=document_id,
        )
    sha256 = file_sha256 or calculate_sha256(file_path)
    doc_id = document_id or sha256[:16]
    return _failure_extraction_result(
        doc_id,
        original_filename or Path(file_path).name,
        sha256,
        fmt,
        mime_type or "application/octet-stream",
        f"Unsupported non-PDF document format '{file_format}' in extract_document_units.",
        error_type="unsupported_format",
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Adaptive batch PDF extraction")
    parser.add_argument("--start", type=int, default=1, help="First physical page (1-based)")
    parser.add_argument("--end", type=int, default=10, help="Last physical page (inclusive)")
    parser.add_argument("--output-dir", default="data/extracted_pages", help="Output folder")
    parser.add_argument("--report-path", default="data/batch_001_010_report.json", help="Batch JSON report path")
    parser.add_argument("--no-resume", action="store_true", help="Reprocess even if page JSON exists")
    parser.add_argument("--test-safety", action="store_true", help="Run Stage 6 safety & provenance tests")
    parser.add_argument("--test-visual-recon", action="store_true", help="Run Stage 8A visual reconstruction tests")
    parser.add_argument("--consolidate", action="store_true", help="Run Stage 9 canonical dataset consolidation & validation")
    args = parser.parse_args()

    if args.consolidate:
        s9_overrides = [
            {
                "stage_name": "stage8a18",
                "extracted_dir": "data/visual_reconstructions/stage8a18_orientation_integration/extracted_pages",
                "pages": [98, 99, 100, 101, 102, 223, 233, 237],
            },
            {
                "stage_name": "stage8a20",
                "extracted_dir": "data/visual_reconstructions/stage8a20_remaining_rotated_pages/extracted_pages",
                "pages": [109, 111, 112, 113, 169, 174, 183, 235],
            },
            {
                "stage_name": "stage8a21",
                "extracted_dir": "data/visual_reconstructions/stage8a21_page110_orientation_fix/extracted_pages",
                "pages": [110],
            },
        ]
        s9_vision = [
            {
                "stage_name": "stage8b_batch1",
                "directory": "data/visual_reconstructions/stage8b_batch1",
                "glob_pattern": "page_*_gemini.json",
            },
            {
                "stage_name": "stage8b_batch2",
                "directory": "data/visual_reconstructions/stage8b_batch2",
                "glob_pattern": "page_*_gemini.json",
                "superseded_files": ["page_098_gemini.json"],
            },
            {
                "stage_name": "stage8e1",
                "directory": "data/visual_reconstructions/stage8e1_targeted_recovery",
                "glob_pattern": "p*_gemini.json",
            },
            {
                "stage_name": "stage8e2",
                "directory": "data/visual_reconstructions/stage8e2_priority2_recovery",
                "glob_pattern": "p*_gemini.json",
            },
        ]
        idx = consolidate_canonical_dataset(stage_overrides=s9_overrides, vision_sources=s9_vision)
        val = validate_canonical_dataset(
            expected_total_pages=idx["total_expected_pages"],
            expected_stage_overrides=s9_overrides,
            expected_vision_min_count=1,
        )
        print("Stage 9 Consolidation Index:", json.dumps({k: v for k, v in idx.items() if k != "pages"}, indent=2))
        print("Stage 9 Validation Report:", json.dumps(val, indent=2))
        raise SystemExit(0 if val["overall_pass"] else 1)

    if args.test_visual_recon:
        run_stage8a_tests()
        raise SystemExit(0)

    if args.test_safety:
        run_stage6_safety_tests()
        raise SystemExit(0)

    project_dir = Path(__file__).resolve().parent
    input_pdf = (project_dir / "data" / "Financial.pdf").resolve()
    rendered_dir = (project_dir / "data" / "rendered_pages").resolve()
    manifest_file = rendered_dir / "manifest.json"
    profile_file = (project_dir / "data" / "pdf_profile_report.json").resolve()
    target_pages = list(range(args.start, args.end + 1))

    print("=" * 60)
    print(f"BATCH EXTRACTION: PAGES {args.start} TO {args.end}")
    print("=" * 60)
    print("Current working dir:", Path.cwd())
    print("Project directory:  ", project_dir)
    print("Resolved PNG dir:   ", rendered_dir)
    print("Resolved output dir:", resolve_project_path(args.output_dir))
    print("Target pages:       ", target_pages)

    pdf_hash_before = calculate_sha256(input_pdf) if input_pdf.is_file() else None
    manifest_hash_before = calculate_sha256(manifest_file) if manifest_file.is_file() else None
    profile_hash_before = calculate_sha256(profile_file) if profile_file.is_file() else None

    report = extract_pages_with_docling(
        target_pages,
        rendered_dir=rendered_dir,
        output_dir=args.output_dir,
        report_path=args.report_path,
        resume=not args.no_resume,
    )

    pdf_hash_after = calculate_sha256(input_pdf) if input_pdf.is_file() else None
    manifest_hash_after = calculate_sha256(manifest_file) if manifest_file.is_file() else None
    profile_hash_after = calculate_sha256(profile_file) if profile_file.is_file() else None

    print("\n--- BATCH EXTRACTION SUMMARY ---")
    print("Status counts:         ", report["status_counts"])
    print("Pages processed:       ", report["pages_succeeded"], "/", len(target_pages))
    print("Pages failed:          ", report["pages_failed"])
    print("Total elapsed (s):     ", report["total_elapsed_seconds"])
    print("Peak RSS (MB):         ", report["peak_rss_mb"])
    print("Report saved to:       ", report["report_path"])
    print("Original PDF SHA-256:  ", pdf_hash_before)
    print("Post-batch PDF SHA-256:", pdf_hash_after)
    print("PDF unchanged:         ", pdf_hash_before == pdf_hash_after)
    print("Manifest unchanged:    ", manifest_hash_before == manifest_hash_after)
    print("Profile unchanged:     ", profile_hash_before == profile_hash_after)

    print("\n--- PER-PAGE DETAILS ---")
    for p in report["pages"]:
        vm = p.get("visual_diagram_metadata") or {}
        u_flags = len(vm.get("uncertain_visual_flags", []))
        print(
            f"Page {p['page_number']:>3}: status={p['status']} resumed={p.get('resumed_from_existing')} "
            f"rot={p['rotation_applied_deg']}deg time={p['elapsed_seconds']}s chars={p['markdown_chars']} "
            f"tables={p['table_count']} visual_blocks={p['recovered_visual_blocks']} "
            f"visual_flags={u_flags} fails={len(p.get('flagged_financial_values', []))} "
            f"not_verif={len(p.get('not_verifiable_rows', []))} "
            f"questionable={len(p.get('questionable_ocr_cells', []))} err={p['error']}"
        )
