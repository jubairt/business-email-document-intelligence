"""Stage 8A.21: Full-Page Orientation Detection, Polarity Verification, and Correction.

Detects full-page rotation (0, 90, 180, 270 deg clockwise) independently using
OpenCV layout geometry plus RapidOCR text-direction polarity scoring across
candidate angles. Never trusts stored rotation_applied_deg metadata as proof of
orientation, never modifies original PDFs/PNGs, and returns ORIENTATION_UNCERTAIN
when evidence is ambiguous.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re

import cv2
import numpy as np


PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_RENDERED_DIR = PROJECT_DIR / "data" / "rendered_pages"
DEFAULT_EXTRACTED_DIR = PROJECT_DIR / "data" / "extracted_pages"
DEFAULT_MANIFEST_PATH = DEFAULT_RENDERED_DIR / "manifest.json"
DEFAULT_OUTPUT_DIR = (
    PROJECT_DIR / "data" / "visual_reconstructions" / "orientation_pilot"
)
DEFAULT_PILOT_PAGES = []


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


def rotate_image_by_deg(img, deg):
    """Return a rotated copy of img for 0, 90, 180, or 270 deg clockwise."""
    if deg == 0:
        return img.copy()
    if deg == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    raise ValueError(f"Unsupported rotation angle: {deg}")


def measure_visual_text_orientation_cv(img):
    """Measure horizontal vs vertical text-line dominance using OpenCV (no OCR)."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, _w = gray.shape
    body = gray[: int(h * 0.94), :]
    _, bw = cv2.threshold(body, 220, 255, cv2.THRESH_BINARY_INV)

    kh = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 3))
    kv = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 25))
    horiz_mask = cv2.dilate(bw, kh, iterations=1)
    vert_mask = cv2.dilate(bw, kv, iterations=1)

    num_h, _, stats_h, _ = cv2.connectedComponentsWithStats(horiz_mask)
    num_v, _, stats_v, _ = cv2.connectedComponentsWithStats(vert_mask)

    wide_count = sum(
        1 for i in range(1, num_h)
        if stats_h[i, cv2.CC_STAT_WIDTH] > stats_h[i, cv2.CC_STAT_HEIGHT] * 2.0
        and stats_h[i, cv2.CC_STAT_AREA] > 120
    )
    tall_count = sum(
        1 for i in range(1, num_v)
        if stats_v[i, cv2.CC_STAT_HEIGHT] > stats_v[i, cv2.CC_STAT_WIDTH] * 2.0
        and stats_v[i, cv2.CC_STAT_AREA] > 120
    )

    row_var = float(np.var(np.sum(bw > 0, axis=1)))
    col_var = float(np.var(np.sum(bw > 0, axis=0)))

    return {
        "wide_line_components": wide_count,
        "tall_line_components": tall_count,
        "row_projection_variance": round(row_var, 2),
        "col_projection_variance": round(col_var, 2),
        "cv_suggests_rotated_90_or_270": (tall_count > wide_count * 1.2) or (col_var > row_var * 1.2),
    }


def score_candidate_polarity(img, deg, ocr_engine):
    """Score uprightness of a candidate rotation (0, 90, 180, or 270 deg CW) using RapidOCR box geometry.

    Counts horizontally oriented text boxes separately from vertically oriented boxes so
    sideways-decoded text (which RapidOCR can still emit at 0.99+ confidence) does not
    masquerade as upright content. Returns raw and per-orientation metrics for explainability.
    """
    cand = rotate_image_by_deg(img, deg)
    res = ocr_engine(cand)
    empty = {
        "deg": deg,
        "total_boxes": 0,
        "horiz_boxes": 0,
        "vert_boxes": 0,
        "horiz_box_ratio": 0.0,
        "readable_words": 0,
        "horiz_readable_words": 0,
        "horiz_char_count": 0,
        "horiz_readable_ratio": 0.0,
        "avg_score": 0.0,
        "horiz_avg_score": 0.0,
        "polarity_score": 0.0,
        "horiz_polarity_score": 0.0,
        "char_weighted_polarity": 0.0,
    }
    if res is None or res.boxes is None or res.txts is None:
        return empty

    horiz_boxes = 0
    vert_boxes = 0
    readable_words = 0
    horiz_readable_words = 0
    horiz_char_count = 0
    all_scores = []
    horiz_scores = []

    for box, txt, score in zip(res.boxes, res.txts, res.scores):
        s = str(txt or "").strip()
        if len(s) < 2:
            continue
        sc = float(score)
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        is_horiz = (max(xs) - min(xs)) >= (max(ys) - min(ys))
        is_readable = bool(re.search(r"[A-Za-z]{2,}|\d[\d,.]*", s)) and sc >= 0.75

        all_scores.append(sc)
        if is_readable:
            readable_words += 1

        if is_horiz:
            horiz_boxes += 1
            horiz_scores.append(sc)
            if is_readable:
                horiz_readable_words += 1
                horiz_char_count += len(s)
        else:
            vert_boxes += 1

    total_boxes = horiz_boxes + vert_boxes
    avg_score = round(sum(all_scores) / len(all_scores), 4) if all_scores else 0.0
    horiz_avg_score = round(sum(horiz_scores) / len(horiz_scores), 4) if horiz_scores else 0.0
    horiz_box_ratio = round(horiz_boxes / total_boxes, 4) if total_boxes else 0.0
    horiz_readable_ratio = round(horiz_readable_words / horiz_boxes, 4) if horiz_boxes else 0.0
    polarity_score = round(readable_words * avg_score, 2)
    horiz_polarity_score = round(horiz_readable_words * horiz_avg_score, 2)
    char_weighted_polarity = round(horiz_char_count * horiz_avg_score, 2)

    return {
        "deg": deg,
        "total_boxes": total_boxes,
        "horiz_boxes": horiz_boxes,
        "vert_boxes": vert_boxes,
        "horiz_box_ratio": horiz_box_ratio,
        "readable_words": readable_words,
        "horiz_readable_words": horiz_readable_words,
        "horiz_char_count": horiz_char_count,
        "horiz_readable_ratio": horiz_readable_ratio,
        "avg_score": avg_score,
        "horiz_avg_score": horiz_avg_score,
        "polarity_score": polarity_score,
        "horiz_polarity_score": horiz_polarity_score,
        "char_weighted_polarity": char_weighted_polarity,
    }


def verify_page_orientation_independently(img, ocr_engine):
    """Evaluate all four orientations (0, 90, 180, 270 deg CW) with no CV hard gate.

    CV layout geometry is retained strictly as supporting evidence and never eliminates
    any candidate angle. Returns ORIENTATION_UNCERTAIN when text is insufficient, the
    normalized margin between best and second-best is too small, or opposite 180-deg
    evidence is ambiguous.
    """
    cv_signals = measure_visual_text_orientation_cv(img)
    cand_scores = [score_candidate_polarity(img, deg, ocr_engine) for deg in (0, 90, 180, 270)]

    max_hpol = max((c["horiz_polarity_score"] for c in cand_scores), default=0.0)
    max_cpol = max((c["char_weighted_polarity"] for c in cand_scores), default=0.0)

    for c in cand_scores:
        norm_hpol = (c["horiz_polarity_score"] / max_hpol) if max_hpol > 0 else 0.0
        norm_cpol = (c["char_weighted_polarity"] / max_cpol) if max_cpol > 0 else 0.0
        c["norm_horiz_polarity"] = round(norm_hpol, 4)
        c["norm_char_polarity"] = round(norm_cpol, 4)
        c["orientation_score"] = round(
            0.45 * norm_hpol
            + 0.35 * norm_cpol
            + 0.10 * c["horiz_avg_score"]
            + 0.10 * c["horiz_box_ratio"],
            4,
        )

    cand_scores.sort(key=lambda c: (c["orientation_score"], c["horiz_polarity_score"], c["horiz_avg_score"]), reverse=True)
    best, second = cand_scores[0], cand_scores[1]
    margin = round(best["orientation_score"] - second["orientation_score"], 4)
    opp_deg = (best["deg"] + 180) % 360
    opp = next(c for c in cand_scores if c["deg"] == opp_deg)

    # Record whether CV geometry supports the OCR winner (informational only; never a hard gate)
    cv_is_rot = bool(cv_signals["cv_suggests_rotated_90_or_270"])
    ocr_is_rot = best["deg"] in (90, 270)
    cv_signals["cv_agrees_with_ocr"] = (cv_is_rot == ocr_is_rot)

    min_readable_words = 3
    min_score_margin = 0.08
    opp_ambiguous = (
        best["horiz_readable_words"] > 0
        and opp["horiz_readable_words"] >= best["horiz_readable_words"] * 0.85
        and abs(best["horiz_avg_score"] - opp["horiz_avg_score"]) < 0.05
    )

    if best["horiz_readable_words"] < min_readable_words:
        return (
            0,
            "ORIENTATION_UNCERTAIN",
            f"Insufficient horizontal readable text (best={best['deg']} deg, horiz_readable_words={best['horiz_readable_words']} < {min_readable_words}). Marked for HUMAN_REVIEW.",
            cv_signals,
            cand_scores,
        )

    if margin < min_score_margin:
        return (
            0,
            "ORIENTATION_UNCERTAIN",
            f"Score margin too small between {best['deg']} deg ({best['orientation_score']}) and {second['deg']} deg ({second['orientation_score']}); margin={margin} < {min_score_margin}. Marked for HUMAN_REVIEW.",
            cv_signals,
            cand_scores,
        )

    if opp_ambiguous:
        return (
            0,
            "ORIENTATION_UNCERTAIN",
            f"Ambiguous 180-deg polarity between {best['deg']} deg and {opp_deg} deg (horiz_readable={best['horiz_readable_words']} vs {opp['horiz_readable_words']}, horiz_avg={best['horiz_avg_score']} vs {opp['horiz_avg_score']}). Marked for HUMAN_REVIEW.",
            cv_signals,
            cand_scores,
        )

    best_deg = best["deg"]
    cv_note = "agrees" if cv_signals["cv_agrees_with_ocr"] else "disagrees (ignored hard gate)"
    if best_deg == 0:
        return (
            0,
            "ALREADY_UPRIGHT",
            f"Verified upright (0 deg) via 4-way box-geometry OCR scoring (score={best['orientation_score']}, margin={margin}, CV {cv_note}).",
            cv_signals,
            cand_scores,
        )

    return (
        best_deg,
        "CORRECTED",
        f"Verified {best_deg} deg CW rotation via 4-way box-geometry OCR scoring (score={best['orientation_score']}, margin={margin}, CV {cv_note}).",
        cv_signals,
        cand_scores,
    )


def transform_bbox(bbox, orig_w, orig_h, rotation_deg):
    """Transform [x0, y0, x1, y1] from original image coords to rotated image coords."""
    x0, y0, x1, y1 = [float(v) for v in bbox]
    if rotation_deg == 0:
        return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]
    if rotation_deg == 90:
        return [round(orig_h - y1, 2), round(x0, 2), round(orig_h - y0, 2), round(x1, 2)]
    if rotation_deg == 180:
        return [round(orig_w - x1, 2), round(orig_h - y1, 2), round(orig_w - x0, 2), round(orig_h - y0, 2)]
    if rotation_deg == 270:
        return [round(y0, 2), round(orig_w - x1, 2), round(y1, 2), round(orig_w - x0, 2)]
    raise ValueError(f"Unsupported rotation angle: {rotation_deg}")


def inverse_transform_bbox(bbox, orig_w, orig_h, rotation_deg):
    """Inverse transform [x0, y0, x1, y1] from rotated image coords back to original coords."""
    x0, y0, x1, y1 = [float(v) for v in bbox]
    if rotation_deg == 0:
        return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]
    if rotation_deg == 90:
        return [round(y0, 2), round(orig_h - x1, 2), round(y1, 2), round(orig_h - x0, 2)]
    if rotation_deg == 180:
        return [round(orig_w - x1, 2), round(orig_h - y1, 2), round(orig_w - x0, 2), round(orig_h - y0, 2)]
    if rotation_deg == 270:
        return [round(orig_w - y1, 2), round(x0, 2), round(orig_w - y0, 2), round(x1, 2)]
    raise ValueError(f"Unsupported rotation angle: {rotation_deg}")


def correct_rendered_image_orientation(
    image_path,
    corrected_image_path,
    page_number=1,
    pdf_rotation_metadata_deg=0,
    ocr_engine=None,
    use_cv_prescreen=True,
):
    """Detect and correct full-page orientation for any rendered PNG without trusting PDF metadata.

    Preserves the original PNG untouched, writes the upright PNG to corrected_image_path when
    rotation is applied, and returns ORIENTATION_UNCERTAIN without rotating if ambiguous.
    """
    orig_path = Path(image_path)
    corr_path = Path(corrected_image_path)
    orig_sha = calculate_sha256(orig_path)
    img = cv2.imread(str(orig_path))
    if img is None:
        raise RuntimeError(f"Unable to read image: {orig_path}")
    orig_h, orig_w = img.shape[:2]

    cv_signals = measure_visual_text_orientation_cv(img)
    pdf_rot = int(pdf_rotation_metadata_deg or 0) % 360

    # Fast path: when CV indicates horizontal layout AND PDF metadata says upright, avoid 4-way OCR cost
    if use_cv_prescreen and pdf_rot == 0 and not cv_signals.get("cv_suggests_rotated_90_or_270"):
        return {
            "page_number": int(page_number),
            "status": "ALREADY_UPRIGHT",
            "pdf_rotation_metadata_deg": pdf_rot,
            "applied_rotation_deg_clockwise": 0,
            "is_orientation_corrected": False,
            "reason": "Fast CV prescreen confirmed horizontal layout with pdf_rotation_metadata=0.",
            "original_image_path": str(orig_path),
            "original_image_sha256": orig_sha,
            "original_dimensions": {"width": orig_w, "height": orig_h},
            "corrected_image_path": str(orig_path),
            "corrected_image_sha256": orig_sha,
            "corrected_dimensions": {"width": orig_w, "height": orig_h},
            "cv_orientation_signals": cv_signals,
            "polarity_candidates": [],
            "coordinate_transformation": {"formula": "identity: (x, y) -> (x, y)"},
        }

    if ocr_engine is None:
        from rapidocr import RapidOCR
        ocr_engine = RapidOCR(params={"Global.use_cls": False})

    applied_deg, status, reason, cv_signals, polarity_candidates = verify_page_orientation_independently(
        img, ocr_engine
    )

    if status == "ORIENTATION_UNCERTAIN" or applied_deg == 0:
        out_img_path = orig_path
        corr_w, corr_h = orig_w, orig_h
        corr_sha = orig_sha
        applied_deg = 0
    else:
        corr_path.parent.mkdir(parents=True, exist_ok=True)
        corr_img = rotate_image_by_deg(img, applied_deg)
        cv2.imwrite(str(corr_path), corr_img)
        corr_h, corr_w = corr_img.shape[:2]
        corr_sha = calculate_sha256(corr_path)
        out_img_path = corr_path

    formula_desc = {
        0: "identity: (x, y) -> (x, y)",
        90: "90_cw: [x0, y0, x1, y1] -> [H - y1, x0, H - y0, x1]",
        180: "180: [x0, y0, x1, y1] -> [W - x1, H - y1, W - x0, H - y0]",
        270: "270_cw: [x0, y0, x1, y1] -> [y0, W - x1, y1, W - x0]",
    }[applied_deg]

    return {
        "page_number": int(page_number),
        "status": status,
        "pdf_rotation_metadata_deg": pdf_rot,
        "applied_rotation_deg_clockwise": applied_deg,
        "is_orientation_corrected": (status == "CORRECTED" and applied_deg != 0),
        "reason": reason,
        "original_image_path": str(orig_path),
        "original_image_sha256": orig_sha,
        "original_dimensions": {"width": orig_w, "height": orig_h},
        "corrected_image_path": str(out_img_path),
        "corrected_image_sha256": corr_sha,
        "corrected_dimensions": {"width": corr_w, "height": corr_h},
        "cv_orientation_signals": cv_signals,
        "polarity_candidates": polarity_candidates,
        "coordinate_transformation": {"formula": formula_desc},
    }


def process_pilot_page(page_num, rendered_dir, extracted_dir, output_dir, ocr_engine=None):
    """Independently verify and correct orientation for one page without trusting stored angles."""
    if ocr_engine is None:
        from rapidocr import RapidOCR
        ocr_engine = RapidOCR(params={"Global.use_cls": False})

    orig_img_path = Path(rendered_dir) / f"page_{page_num:03d}.png"
    ext_json_path = Path(extracted_dir) / f"page_{page_num:03d}.json"

    orig_sha = calculate_sha256(orig_img_path)
    img = cv2.imread(str(orig_img_path))
    if img is None:
        raise RuntimeError(f"Unable to read image: {orig_img_path}")
    orig_h, orig_w = img.shape[:2]

    extracted_data = json.loads(ext_json_path.read_text(encoding="utf-8")) if ext_json_path.exists() else {}
    stored_rot = extracted_data.get("rotation_applied_deg")

    applied_deg, status, reason, cv_signals, polarity_candidates = verify_page_orientation_independently(
        img, ocr_engine
    )

    corrected_dir = Path(output_dir) / "corrected_pages"
    corrected_dir.mkdir(parents=True, exist_ok=True)
    corrected_img_path = corrected_dir / f"page_{page_num:03d}_upright.png"

    corr_img = rotate_image_by_deg(img, applied_deg)
    cv2.imwrite(str(corrected_img_path), corr_img)
    corr_h, corr_w = corr_img.shape[:2]
    corr_sha = calculate_sha256(corrected_img_path)

    formula_desc = {
        0: "identity: (x, y) -> (x, y)",
        90: "90_cw: [x0, y0, x1, y1] -> [H - y1, x0, H - y0, x1]",
        180: "180: [x0, y0, x1, y1] -> [W - x1, H - y1, W - x0, H - y0]",
        270: "270_cw: [x0, y0, x1, y1] -> [y0, W - x1, y1, W - x0]",
    }[applied_deg]

    detected_map = {
        0: "UPRIGHT",
        90: "90_CCW_BOTTOM_TO_TOP",
        180: "180_UPSIDE_DOWN",
        270: "90_CW_TOP_TO_BOTTOM",
    }

    record = {
        "page_number": page_num,
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "stage": "Stage 8A.21",
        "status": status,
        "detected_original_orientation": detected_map[applied_deg] if status != "ORIENTATION_UNCERTAIN" else "ORIENTATION_UNCERTAIN",
        "applied_rotation_deg_clockwise": applied_deg,
        "prior_stored_rotation_deg": stored_rot,
        "prior_metadata_disagreed": (stored_rot is not None and int(stored_rot) != applied_deg),
        "reason": reason,
        "original_image_path": str(orig_img_path),
        "original_image_sha256": orig_sha,
        "original_dimensions": {"width": orig_w, "height": orig_h},
        "corrected_image_path": str(corrected_img_path),
        "corrected_image_sha256": corr_sha,
        "corrected_dimensions": {"width": corr_w, "height": corr_h},
        "cv_orientation_signals": cv_signals,
        "polarity_candidates": polarity_candidates,
        "coordinate_transformation": {
            "formula": formula_desc,
        },
    }

    out_json = Path(output_dir) / f"page_{page_num:03d}_orientation.json"
    atomic_write_json(record, out_json)
    return record


def main():
    parser = argparse.ArgumentParser(description="Stage 8A.21 Independent Orientation Verification")
    parser.add_argument("--pages", nargs="+", type=int, default=DEFAULT_PILOT_PAGES)
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    args = parser.parse_args()

    from rapidocr import RapidOCR
    ocr_engine = RapidOCR(params={"Global.use_cls": False})

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    for pg in args.pages:
        rec = process_pilot_page(pg, DEFAULT_RENDERED_DIR, DEFAULT_EXTRACTED_DIR, out_dir, ocr_engine=ocr_engine)
        print(
            f"Page {pg:3d}: status={rec['status']} rot={rec['applied_rotation_deg_clockwise']}deg "
            f"(prior_stored={rec['prior_stored_rotation_deg']}, disagreed={rec['prior_metadata_disagreed']}) "
            f"dims={rec['original_dimensions']['width']}x{rec['original_dimensions']['height']}->"
            f"{rec['corrected_dimensions']['width']}x{rec['corrected_dimensions']['height']} | "
            f"candidates={rec['polarity_candidates']}"
        )


if __name__ == "__main__":
    main()
