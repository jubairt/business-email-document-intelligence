"""General-purpose diagram visual extraction, connector geometry tracing,
spatial structure preservation, and PDF/printed page reference separation.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any


_ROMAN_RE = re.compile(
    r"^(?=[ivxlcdm]+$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$",
    re.IGNORECASE,
)

_YEAR_RANGE_RE = re.compile(r"^\d{4}[-–/]\d{2,4}$")


def roman_to_int(token: str) -> int | None:
    """Convert a valid Roman numeral string (1..3999) to int, or return None."""
    t = (token or "").strip().lower()
    if not t or not _ROMAN_RE.match(t):
        return None
    vals = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
    total = 0
    prev = 0
    for ch in reversed(t):
        v = vals[ch]
        if v < prev:
            total -= v
        else:
            total += v
            prev = v
    return total if 1 <= total <= 3999 else None


def extract_page_references(
    pdf_page_position: int,
    *,
    ocr_items: list[dict] | None = None,
    visual_elements: list[dict] | None = None,
    raw_text: str | None = None,
    page_width: float | None = None,
    page_height: float | None = None,
) -> dict[str, Any]:
    """Identify PDF page position (1-based) and printed document page number separately.

    Works generically across documents with covers, unnumbered pages, Roman-numeral
    front matter, and arbitrary PDF-to-printed-page offsets. Never hardcodes offsets.
    """
    pdf_pos = int(pdf_page_position)
    candidates: list[dict[str, Any]] = []

    def _parse_page_token(raw_tok: str) -> tuple[str, int, str] | None:
        tok = re.sub(r"^(?:page|pg|p\.?)\s*", "", (raw_tok or "").strip(), flags=re.IGNORECASE)
        tok = tok.strip("[]()|.,:; ")
        if not tok or _YEAR_RANGE_RE.match(tok):
            return None
        if re.fullmatch(r"\d{1,4}", tok):
            num = int(tok)
            if 1 <= num <= 5000 and not (1900 <= num <= 2100 and len(tok) == 4):
                return tok, num, "arabic"
        r_val = roman_to_int(tok)
        if r_val is not None and r_val <= 200:
            # Avoid mistaking uppercase single-letter 'I' in prose unless it's clearly isolated
            return tok.lower(), r_val, "roman"
        return None

    # 1. Check explicit visual_elements (from Gemini Vision or structured extraction)
    for el in (visual_elements or []):
        etype = str(el.get("element_type") or "").lower()
        desc = str(el.get("description_or_label") or "").lower()
        spat = str(el.get("spatial_relationship") or "").lower()
        txt = str(el.get("exact_text") or "").strip()
        is_page_el = (
            etype in ("page_number_badge", "page_number")
            or "page number" in desc
            or ("footer" in spat and "page" in desc)
        )
        if is_page_el and txt:
            parsed = _parse_page_token(txt)
            if parsed:
                p_str, p_int, style = parsed
                candidates.append({
                    "printed_str": p_str,
                    "printed_int": p_int,
                    "style": style,
                    "source": "visual_element",
                    "score": 95,
                })

    # 2. Check OCR items in header/footer bands (top 10% or bottom 10%)
    if ocr_items:
        max_y = page_height or max((float(it.get("y1") or 0) for it in ocr_items), default=0.0)
        max_x = page_width or max((float(it.get("x1") or 0) for it in ocr_items), default=0.0)
        if max_y > 0:
            for it in ocr_items:
                txt = str(it.get("text") or "").strip()
                y0 = float(it.get("y0") or 0)
                y1 = float(it.get("y1") or 0)
                x0 = float(it.get("x0") or 0)
                x1 = float(it.get("x1") or 0)
                cy = (y0 + y1) / 2.0
                cx = (x0 + x1) / 2.0
                in_footer = cy >= 0.89 * max_y
                in_header = cy <= 0.10 * max_y
                if not (in_footer or in_header):
                    continue
                # Skip long prose lines
                if len(txt) > 16:
                    continue
                parsed = _parse_page_token(txt)
                if not parsed:
                    continue
                p_str, p_int, style = parsed
                score = 70 if in_footer else 60
                # Strongly prefer candidates in the outermost margin band (rejects low table cells)
                if (in_footer and cy >= 0.95 * max_y) or (in_header and cy <= 0.05 * max_y):
                    score += 20
                if max_x > 0 and (cx <= 0.20 * max_x or cx >= 0.80 * max_x or 0.42 * max_x <= cx <= 0.58 * max_x):
                    score += 15
                if max_x > 0 and (cx <= 0.12 * max_x or cx >= 0.88 * max_x):
                    score += 10
                if style == "arabic":
                    score += 5
                edge_dist = (max_y - cy) if in_footer else cy
                candidates.append({
                    "printed_str": p_str,
                    "printed_int": p_int,
                    "style": style,
                    "source": "footer_ocr" if in_footer else "header_ocr",
                    "score": score,
                    "edge_dist": edge_dist,
                })

    # 3. Fallback: check first/last non-empty lines of raw_text
    if not candidates and raw_text:
        lines = [ln.strip(" -*\t") for ln in raw_text.splitlines() if ln.strip()]
        edge_lines = []
        if lines:
            edge_lines.extend([(ln, "header_text") for ln in lines[:2]])
            edge_lines.extend([(ln, "footer_text") for ln in lines[-2:]])
        for ln, src in edge_lines:
            if len(ln) <= 16:
                parsed = _parse_page_token(ln)
                if parsed:
                    p_str, p_int, style = parsed
                    candidates.append({
                        "printed_str": p_str,
                        "printed_int": p_int,
                        "style": style,
                        "source": src,
                        "score": 55 if src == "footer_text" else 45,
                    })

    if not candidates:
        return {
            "pdf_page_position": pdf_pos,
            "printed_page_number": None,
            "printed_page_number_int": None,
            "numbering_style": "unnumbered",
            "offset_from_pdf_position": None,
            "source": "none",
            "confidence": "low",
        }

    best = max(candidates, key=lambda c: (c["score"], -c.get("edge_dist", 0.0)))
    return {
        "pdf_page_position": pdf_pos,
        "printed_page_number": best["printed_str"],
        "printed_page_number_int": best["printed_int"],
        "numbering_style": best["style"],
        "offset_from_pdf_position": pdf_pos - best["printed_int"],
        "source": best["source"],
        "confidence": "high" if best["score"] >= 80 else "medium",
    }


def _classify_rgb_color(r: int, g: int, b: int) -> str:
    """Classify an RGB color into a human-readable family."""
    if r > 235 and g > 235 and b > 235:
        return "white"
    if r > 140 and g < 90 and b < 90:
        return "red"
    if r > 205 and 150 <= g <= 210 and 150 <= b <= 210 and r > g + 25:
        return "light_red_or_salmon"
    if r > 215 and 180 <= g <= 230 and 180 <= b <= 230 and r > g + 10:
        return "light_red_tint"
    if 120 <= r <= 185 and 185 <= g <= 230 and 175 <= b <= 220 and g > r + 25 and b > r + 20:
        return "light_teal"
    if g > 115 and r < 110 and b < 120:
        return "green"
    if g > 200 and b > 190 and r < 210:
        return "light_green_tint"
    if b > 55 and r < 45 and g < 65:
        return "dark_blue"
    if b > 110 and r < 95 and g < 120:
        return "blue"
    if r < 65 and g < 65 and b < 65:
        return "dark_neutral"
    if abs(r - g) < 18 and abs(g - b) < 18:
        return "light_gray" if r > 180 else "gray"
    return "other"


def _human_position_label(cx_norm: float, cy_norm: float) -> str:
    """Generate a human-readable position label alongside normalized coordinates."""
    v = "top" if cy_norm < 0.33 else ("middle" if cy_norm < 0.67 else "bottom")
    h = "left" if cx_norm < 0.33 else ("center" if cx_norm < 0.67 else "right")
    return f"{v} {h}"


def _bbox_iou(a: list[float], b: list[float]) -> float:
    ix0 = max(a[0], b[0])
    iy0 = max(a[1], b[1])
    ix1 = min(a[2], b[2])
    iy1 = min(a[3], b[3])
    iw = max(0.0, ix1 - ix0)
    ih = max(0.0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(1.0, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / (area_a + area_b - inter)


def _contains_box(outer: list[float], inner: list[float], tol: float = 8.0) -> bool:
    return (
        outer[0] - tol <= inner[0]
        and outer[1] - tol <= inner[1]
        and outer[2] + tol >= inner[2]
        and outer[3] + tol >= inner[3]
        and (outer[2] - outer[0]) * (outer[3] - outer[1]) > (inner[2] - inner[0]) * (inner[3] - inner[1]) * 1.15
    )


def _point_to_box_edge_dist(px: float, py: float, box: list[float]) -> tuple[float, str]:
    """Return minimum distance from point (px, py) to a box and which side it is closest to."""
    x0, y0, x1, y1 = box
    cx_clamped = min(max(px, x0), x1)
    cy_clamped = min(max(py, y0), y1)
    dx = px - cx_clamped
    dy = py - cy_clamped
    dist = math.hypot(dx, dy)
    if dist == 0.0:
        # Inside box: pick nearest edge
        dists = [("left", abs(px - x0)), ("right", abs(px - x1)), ("top", abs(py - y0)), ("bottom", abs(py - y1))]
        side, d = min(dists, key=lambda t: t[1])
        return d, side
    if abs(dx) >= abs(dy):
        side = "left" if dx < 0 else "right"
    else:
        side = "top" if dy < 0 else "bottom"
    return dist, side


def analyze_diagram_image(
    image_path: str | Path,
    ocr_items: list[dict] | None = None,
    *,
    pdf_page_position: int | None = None,
) -> dict[str, Any]:
    """Deterministically extract diagram containers, banners, text boxes, connectors,
    junctions, spatial coordinates, and page references from a rendered diagram image.

    Works generically without hardcoding document-specific labels or layouts.
    """
    import cv2
    import numpy as np

    img = cv2.imread(str(image_path))
    if img is None:
        return {"error": f"Could not load image: {image_path}"}

    h_img, w_img = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

    # 1. Detect solid filled colored banners/boxes (erode away 2-4px colored borders via MORPH_OPEN)
    sat_raw = cv2.inRange(hsv, np.array([0, 80, 30]), np.array([180, 255, 225]))
    sat_open = cv2.morphologyEx(sat_raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11)))
    sat_cnts, _ = cv2.findContours(sat_open, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled_boxes: list[dict[str, Any]] = []
    for cnt in sat_cnts:
        x, y, w, h = cv2.boundingRect(cnt)
        if w < 35 or h < 20:
            continue
        area_rect = w * h
        cnt_area = cv2.contourArea(cnt)
        if cnt_area / max(1.0, area_rect) < 0.55:
            continue
        roi_bgr = img[y : y + h, x : x + w]
        mean_bgr = roi_bgr.mean(axis=(0, 1))
        r, g, b = int(mean_bgr[2]), int(mean_bgr[1]), int(mean_bgr[0])
        color_name = _classify_rgb_color(r, g, b)
        filled_boxes.append({
            "bbox": [float(x), float(y), float(x + w), float(y + h)],
            "fill_color": color_name,
            "fill_rgb": [r, g, b],
            "border_color": color_name,
            "is_filled": True,
        })

    # 2. Detect tinted section containers (light background fill, ignoring thin connector lines)
    tinted_raw = (gray < 246).astype(np.uint8) * 255
    tinted_open = cv2.morphologyEx(tinted_raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (17, 17)))
    # Subtract solid filled banners so a banner overlapping a container's top edge doesn't merge two containers
    tinted_minus_banners = cv2.subtract(tinted_open, cv2.dilate(sat_open, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))))
    t_cnts, _ = cv2.findContours(tinted_minus_banners, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    tinted_containers: list[dict[str, Any]] = []
    for cnt in t_cnts:
        x, y, w, h = cv2.boundingRect(cnt)
        if w < 120 or h < 70:
            continue
        if w > 0.98 * w_img and h > 0.98 * h_img:
            continue
        ix0, iy0 = min(w_img - 1, x + 10), min(h_img - 1, y + 10)
        ix1, iy1 = max(ix0 + 1, x + w - 10), max(iy0 + 1, y + h - 10)
        interior = img[iy0:iy1, ix0:ix1]
        med_bgr = np.median(interior.reshape(-1, 3), axis=0) if interior.size > 0 else [255, 255, 255]
        r, g, b = int(med_bgr[2]), int(med_bgr[1]), int(med_bgr[0])
        fill_color = _classify_rgb_color(r, g, b)
        tinted_containers.append({
            "bbox": [float(x), float(y), float(x + w), float(y + h)],
            "fill_color": fill_color,
            "fill_rgb": [r, g, b],
            "border_color": "red" if fill_color == "light_red_tint" else "gray",
            "is_filled": False,
        })

    # 3. Detect bordered rectangular/chamfered leaf boxes & outer diagram boundary
    edges = cv2.Canny(gray, 40, 140)
    border_mask = cv2.bitwise_or(edges, cv2.inRange(hsv, np.array([0, 40, 40]), np.array([180, 255, 245])))
    k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    border_closed = cv2.morphologyEx(border_mask, cv2.MORPH_CLOSE, k_close)
    cnts, _ = cv2.findContours(border_closed, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    raw_rects: list[dict[str, Any]] = []
    for cnt in cnts:
        x, y, w, h = cv2.boundingRect(cnt)
        if w < 45 or h < 28:
            continue
        if w > 0.98 * w_img and h > 0.98 * h_img:
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        if len(approx) < 4 or len(approx) > 10:
            continue
        if min(w, h) < 25:
            continue
        bbox = [float(x), float(y), float(x + w), float(y + h)]
        ix0, iy0 = min(w_img - 1, x + 8), min(h_img - 1, y + 8)
        ix1, iy1 = max(ix0 + 1, x + w - 8), max(iy0 + 1, y + h - 8)
        interior = img[iy0:iy1, ix0:ix1]
        med_bgr = np.median(interior.reshape(-1, 3), axis=0) if interior.size > 0 else [255, 255, 255]
        r, g, b = int(med_bgr[2]), int(med_bgr[1]), int(med_bgr[0])
        fill_color = _classify_rgb_color(r, g, b)
        top_strip = img[max(0, y) : min(h_img, y + 4), max(0, x + 6) : min(w_img, x + w - 6)]
        b_color = "unknown"
        if top_strip.size > 0:
            dark_px = top_strip[top_strip.mean(axis=2) < 210]
            if len(dark_px) > 0:
                mb = np.median(dark_px, axis=0)
                b_color = _classify_rgb_color(int(mb[2]), int(mb[1]), int(mb[0]))

        raw_rects.append({
            "bbox": bbox,
            "fill_color": fill_color,
            "fill_rgb": [r, g, b],
            "border_color": b_color,
            "is_filled": fill_color not in ("white", "light_gray", "light_red_tint", "light_green_tint"),
            "rect_score": round(cv2.contourArea(cnt) / max(1.0, w * h), 3),
        })

    # 3b. Detect white/light-filled boxes inside large tinted containers (e.g. rounded event cards)
    light_boxes_in_tinted: list[dict[str, Any]] = []
    b_ch, g_ch, r_ch = cv2.split(img)
    white_px = ((r_ch > 246) & (g_ch > 246) & (b_ch > 246)).astype(np.uint8) * 255
    page_area_px = float(w_img * h_img)
    container_cands = [
        tc for tc in tinted_containers
        if tc.get("fill_color") != "white"
    ] + [
        rr for rr in raw_rects
        if rr.get("fill_color") not in ("white", "unknown")
        and (rr["bbox"][2] - rr["bbox"][0]) * (rr["bbox"][3] - rr["bbox"][1]) > 0.20 * page_area_px
        and not any(_bbox_iou(rr["bbox"], tc["bbox"]) > 0.70 for tc in tinted_containers)
    ]
    for tc in container_cands:
        tx0, ty0, tx1, ty1 = [int(round(v)) for v in tc["bbox"]]
        roi_mask = np.zeros((h_img, w_img), dtype=np.uint8)
        roi_mask[max(0, ty0 + 4) : min(h_img, ty1 - 4), max(0, tx0 + 4) : min(w_img, tx1 - 4)] = white_px[
            max(0, ty0 + 4) : min(h_img, ty1 - 4), max(0, tx0 + 4) : min(w_img, tx1 - 4)
        ]
        closed_w = cv2.morphologyEx(roi_mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 3)))
        opened_w = cv2.morphologyEx(closed_w, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15)))
        w_cnts, _ = cv2.findContours(opened_w, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in w_cnts:
            x, y, bw, bh = cv2.boundingRect(cnt)
            if bw < 120 or bh < 35:
                continue
            if bw > 0.90 * (tx1 - tx0) and bh > 0.90 * (ty1 - ty0):
                continue
            cand_bb = [float(x), float(y), float(x + bw), float(y + bh)]
            # Skip ghost white bands that merely wrap 2+ already-detected bordered boxes
            contained_rects = sum(1 for rr in raw_rects if _contains_box(cand_bb, rr["bbox"], tol=6.0))
            if contained_rects >= 2:
                continue
            light_boxes_in_tinted.append({
                "bbox": [float(x), float(y), float(x + bw), float(y + bh)],
                "fill_color": "white",
                "fill_rgb": [255, 255, 255],
                "border_color": "none",
                "is_filled": False,
            })

    # Merge filled_boxes, light_boxes_in_tinted, tinted_containers, and raw_rects, deduplicating high-IoU boxes
    all_candidates = filled_boxes + light_boxes_in_tinted + tinted_containers + raw_rects
    dedup_boxes: list[dict[str, Any]] = []
    for cand in sorted(
        all_candidates,
        key=lambda b: (b["is_filled"], b.get("rect_score", 0.95), (b["bbox"][2] - b["bbox"][0]) * (b["bbox"][3] - b["bbox"][1])),
        reverse=True,
    ):
        if any(_bbox_iou(cand["bbox"], kept["bbox"]) > 0.70 for kept in dedup_boxes):
            continue
        dedup_boxes.append(cand)

    # 3. Assign OCR items to smallest containing box
    items = list(ocr_items or [])
    box_ocr: dict[int, list[dict]] = {i: [] for i in range(len(dedup_boxes))}
    unassigned_ocr: list[dict] = []

    for it in items:
        cx = (float(it["x0"]) + float(it["x1"])) / 2.0
        cy = (float(it["y0"]) + float(it["y1"])) / 2.0
        containing = [
            (i, (b["bbox"][2] - b["bbox"][0]) * (b["bbox"][3] - b["bbox"][1]))
            for i, b in enumerate(dedup_boxes)
            if b["bbox"][0] - 4 <= cx <= b["bbox"][2] + 4 and b["bbox"][1] - 4 <= cy <= b["bbox"][3] + 4
        ]
        if containing:
            smallest_idx = min(containing, key=lambda t: t[1])[0]
            box_ocr[smallest_idx].append(it)
        else:
            unassigned_ocr.append(it)

    # Filter out empty ghost boxes that have neither OCR text nor children
    # First compute containment among dedup_boxes
    has_child = set()
    for i, b_out in enumerate(dedup_boxes):
        for j, b_in in enumerate(dedup_boxes):
            if i != j and _contains_box(b_out["bbox"], b_in["bbox"]):
                has_child.add(i)
                break

    valid_indices = [
        i for i in range(len(dedup_boxes))
        if box_ocr[i] or i in has_child
    ]
    # Re-index
    boxes = [dedup_boxes[i] for i in valid_indices]
    box_texts: list[str] = []
    for new_i, old_i in enumerate(valid_indices):
        its = sorted(box_ocr[old_i], key=lambda it: (round(float(it["y0"]) / 14.0), float(it["x0"])))
        txt = " ".join(str(it.get("text") or "").strip() for it in its if str(it.get("text") or "").strip())
        box_texts.append(txt)

    # Classify boxes: diagram_boundary, section_container, section_banner, text_box, page_number_badge
    page_area = float(w_img * h_img)
    elements: list[dict[str, Any]] = []
    box_to_el_idx: dict[int, int] = {}

    # Identify containment parent for each box (smallest box strictly containing it)
    parent_box_of: dict[int, int | None] = {}
    children_of_box: dict[int, list[int]] = {i: [] for i in range(len(boxes))}
    for i, b in enumerate(boxes):
        parents = [
            (j, (boxes[j]["bbox"][2] - boxes[j]["bbox"][0]) * (boxes[j]["bbox"][3] - boxes[j]["bbox"][1]))
            for j in range(len(boxes))
            if i != j and _contains_box(boxes[j]["bbox"], b["bbox"])
        ]
        p_idx = min(parents, key=lambda t: t[1])[0] if parents else None
        parent_box_of[i] = p_idx
        if p_idx is not None:
            children_of_box[p_idx].append(i)

    for i, b in enumerate(boxes):
        x0, y0, x1, y1 = b["bbox"]
        w, h = x1 - x0, y1 - y0
        area = w * h
        txt = box_texts[i]
        cy_norm = ((y0 + y1) / 2.0) / h_img
        cx_norm = ((x0 + x1) / 2.0) / w_img

        if children_of_box[i]:
            if area > 0.35 * page_area and parent_box_of[i] is None:
                etype = "diagram_boundary"
            else:
                etype = "section_container"
        elif b["is_filled"] and cy_norm > 0.89 and re.fullmatch(r"\d{1,4}|[ivxlcdm]+", txt.strip(), re.I):
            etype = "page_number_badge"
        elif b["is_filled"] and w > 0.20 * w_img and h < 0.08 * h_img and w / max(1.0, h) >= 2.2:
            etype = "section_banner"
        else:
            etype = "text_box"

        el_idx = len(elements)
        box_to_el_idx[i] = el_idx
        elements.append({
            "_box_idx": i,
            "element_type": etype,
            "exact_text": txt or None,
            "bbox_px": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
            "bbox_normalized": [
                round(y0 / h_img * 1000, 1),
                round(x0 / w_img * 1000, 1),
                round(y1 / h_img * 1000, 1),
                round(x1 / w_img * 1000, 1),
            ],
            "width_px": round(w, 1),
            "height_px": round(h, 1),
            "cx_norm": round(cx_norm, 4),
            "cy_norm": round(cy_norm, 4),
            "spatial_relationship": _human_position_label(cx_norm, cy_norm),
            "visual_properties": {
                "background_color": b["fill_color"],
                "background_rgb": b["fill_rgb"],
                "border_color": b.get("border_color", "unknown"),
                "is_filled": b["is_filled"],
            },
            "confidence": "high",
        })

    # Group unassigned OCR items by line into headings / labels / footers
    unassigned_sorted = sorted(unassigned_ocr, key=lambda it: (round(float(it["y0"]) / 16.0), float(it["x0"])))
    line_groups: list[list[dict]] = []
    for it in unassigned_sorted:
        if not line_groups:
            line_groups.append([it])
            continue
        prev = line_groups[-1][-1]
        if abs(float(it["y0"]) - float(prev["y0"])) <= 16.0 and (float(it["x0"]) - float(prev["x1"])) <= 90.0:
            line_groups[-1].append(it)
        else:
            line_groups.append([it])

    for grp in line_groups:
        txt = " ".join(str(it.get("text") or "").strip() for it in grp if str(it.get("text") or "").strip())
        if not txt:
            continue
        x0 = min(float(it["x0"]) for it in grp)
        y0 = min(float(it["y0"]) for it in grp)
        x1 = max(float(it["x1"]) for it in grp)
        y1 = max(float(it["y1"]) for it in grp)
        cy_norm = ((y0 + y1) / 2.0) / h_img
        cx_norm = ((x0 + x1) / 2.0) / w_img
        if cy_norm > 0.89:
            etype = "page_footer"
        elif re.match(r"^(Figure|Chart|Diagram|Table)\s+\d+", txt, re.I) or cy_norm < 0.15:
            etype = "heading"
        else:
            etype = "label"
        elements.append({
            "_box_idx": None,
            "element_type": etype,
            "exact_text": txt,
            "bbox_px": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
            "bbox_normalized": [
                round(y0 / h_img * 1000, 1),
                round(x0 / w_img * 1000, 1),
                round(y1 / h_img * 1000, 1),
                round(x1 / w_img * 1000, 1),
            ],
            "width_px": round(x1 - x0, 1),
            "height_px": round(y1 - y0, 1),
            "cx_norm": round(cx_norm, 4),
            "cy_norm": round(cy_norm, 4),
            "spatial_relationship": _human_position_label(cx_norm, cy_norm),
            "visual_properties": {"background_color": "none", "is_filled": False},
            "confidence": "high",
        })

    # Sort elements in reading order and assign stable unique element_id
    elements.sort(key=lambda e: (e["bbox_px"][1], e["bbox_px"][0]))
    box_idx_to_eid: dict[int, str] = {}
    for idx, el in enumerate(elements, 1):
        eid = f"el_{idx:02d}"
        el["element_id"] = eid
        el["reading_order"] = idx
        b_idx = el.pop("_box_idx", None)
        if b_idx is not None:
            box_idx_to_eid[b_idx] = eid

    # Attach container_id and relative_position_section
    el_by_id = {e["element_id"]: e for e in elements}
    for b_idx, eid in box_idx_to_eid.items():
        p_b = parent_box_of.get(b_idx)
        if p_b is not None and p_b in box_idx_to_eid:
            cid = box_idx_to_eid[p_b]
            el_by_id[eid]["container_id"] = cid
            pb = el_by_id[cid]["bbox_px"]
            eb = el_by_id[eid]["bbox_px"]
            pw = max(1.0, pb[2] - pb[0])
            ph = max(1.0, pb[3] - pb[1])
            el_by_id[eid]["relative_position_section"] = {
                "x0_ratio": round((eb[0] - pb[0]) / pw, 4),
                "y0_ratio": round((eb[1] - pb[1]) / ph, 4),
                "x1_ratio": round((eb[2] - pb[0]) / pw, 4),
                "y1_ratio": round((eb[3] - pb[1]) / ph, 4),
            }
        else:
            el_by_id[eid]["container_id"] = None
            el_by_id[eid]["relative_position_section"] = None

    # Also assign container_id for unassigned elements inside diagram_boundary/section_container
    containers = [e for e in elements if e["element_type"] in ("diagram_boundary", "section_container")]
    for e in elements:
        if "container_id" not in e:
            e["container_id"] = None
            e["relative_position_section"] = None
        if e["container_id"] is None and e["element_type"] not in ("diagram_boundary", "page_footer", "page_number_badge"):
            ex0, ey0, ex1, ey1 = e["bbox_px"]
            ecx, ecy = (ex0 + ex1) / 2.0, (ey0 + ey1) / 2.0
            matching = [
                c for c in containers
                if c["element_id"] != e["element_id"]
                and c["bbox_px"][0] <= ecx <= c["bbox_px"][2]
                and c["bbox_px"][1] <= ecy <= c["bbox_px"][3]
            ]
            if matching:
                smallest_c = min(matching, key=lambda c: c["width_px"] * c["height_px"])
                e["container_id"] = smallest_c["element_id"]

    # 4. Connector line, junction, and endpoint tracing
    connectors, relationships = _extract_connectors_and_relationships(gray, elements, h_img, w_img)

    # 4a. General-purpose photographic/textured-background noise guard:
    # A photograph (e.g., building interior, wood paneling) produces many unresolved dangling
    # segments and/or edges between empty texture-crop boxes. Never fabricate flowchart edges from it.
    unres_conns_cnt = sum(1 for c in connectors if c.get("unresolved_endpoints"))
    el_text_map = {e["element_id"]: bool((e.get("exact_text") or "").strip()) for e in elements}
    empty_box_conns = 0
    for c in connectors:
        s_id = c.get("source_element_id")
        t_id = c.get("target_element_id")
        ids_check = []
        if isinstance(s_id, str):
            ids_check.append(s_id)
        elif isinstance(s_id, list):
            ids_check.extend(x for x in s_id if isinstance(x, str))
        if isinstance(t_id, str):
            ids_check.append(t_id)
        elif isinstance(t_id, list):
            ids_check.extend(x for x in t_id if isinstance(x, str))
        if ids_check and not any(el_text_map.get(x, False) for x in ids_check):
            empty_box_conns += 1
    unres_ratio = unres_conns_cnt / max(1, len(connectors))
    empty_ratio = empty_box_conns / max(1, len(connectors))
    is_noisy_photo_overlay = (
        len(connectors) >= 15
        and (
            unres_ratio >= 0.45
            or (unres_conns_cnt >= 10 and empty_ratio >= 0.35)
        )
    )
    layout_classification = "diagram"
    if is_noisy_photo_overlay:
        layout_classification = "photo_or_textured_overlay"
        connectors = []
        relationships = [
            r for r in relationships
            if r.get("relationship_type") == "contains"
        ]

    # 4b. Detect compact visual icons/badges inside leaf text_boxes
    icon_elements, icon_rels = _detect_icons_in_leaf_boxes(img, hsv, elements, items, h_img, w_img)
    if icon_elements:
        elements.extend(icon_elements)
        relationships.extend(icon_rels)

    # 5. Alignment groups (rows & columns of leaf text_box / section_banner)
    leaf_boxes = [e for e in elements if e["element_type"] in ("text_box", "section_banner")]
    alignment_groups = _compute_alignment_groups(leaf_boxes)

    # Enrich aligned rows with explicit left-to-right ordinal positions (preserving existing label)
    el_by_id_final = {e["element_id"]: e for e in elements}
    for row_ids in alignment_groups.get("horizontal_rows") or []:
        if len(row_ids) >= 3:
            total_cols = len(row_ids)
            for col_idx, rid in enumerate(row_ids, 1):
                el = el_by_id_final.get(rid)
                if el is not None:
                    el["horizontal_order"] = {"column": col_idx, "total_in_row": total_cols}
                    base_pos = el.get("spatial_relationship") or ""
                    if "col " not in base_pos:
                        el["spatial_relationship"] = f"{base_pos} (col {col_idx} of {total_cols})".strip()

    # 6. Section hierarchy summary
    sections = _build_section_hierarchy(elements, relationships)

    # 7. Page references
    page_refs = (
        extract_page_references(
            pdf_page_position,
            ocr_items=items,
            visual_elements=elements,
            page_width=w_img,
            page_height=h_img,
        )
        if pdf_page_position is not None
        else None
    )

    # 8. Generic timeline infographic structure recovery (if layout is a central-spine timeline)
    timeline_structure = _extract_timeline_structure(
        gray, elements, page_refs, h_img, w_img
    )

    return {
        "image_dimensions_px": {"width": w_img, "height": h_img},
        "layout_classification": layout_classification,
        "filtered_noise_connector_count": unres_conns_cnt if is_noisy_photo_overlay else 0,
        "elements": elements,
        "connectors": connectors,
        "relationships": relationships,
        "sections": sections,
        "alignment_groups": alignment_groups,
        "page_references": page_refs,
        "timeline_structure": timeline_structure,
    }


def _extract_connectors_and_relationships(
    gray,
    elements: list[dict[str, Any]],
    h_img: int,
    w_img: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Trace orthogonal & bent connector lines, shared bus junctions, and endpoints."""
    import cv2
    import numpy as np

    # Binary mask of dark stroke pixels (connector lines & borders)
    line_mask = (gray < 175).astype(np.uint8) * 255

    # Mask out interiors and borders of text_box, section_banner, page_number_badge, page_footer, heading
    node_elements = [
        e for e in elements
        if e["element_type"] in ("text_box", "section_banner")
    ]
    el_by_id_map = {e["element_id"]: e for e in node_elements}
    mask_out_elements = [
        e for e in elements
        if e["element_type"] in ("text_box", "section_banner", "page_number_badge", "page_footer", "heading", "label")
    ]
    for e in mask_out_elements:
        x0, y0, x1, y1 = [int(round(v)) for v in e["bbox_px"]]
        cv2.rectangle(line_mask, (max(0, x0 - 2), max(0, y0 - 2)), (min(w_img - 1, x1 + 2), min(h_img - 1, y1 + 2)), 0, -1)

    line_mask_raw = line_mask.copy()

    # Extract horizontal and vertical line segments BEFORE removing container borders,
    # then erase horizontal container borders ONLY from h_mask and vertical container borders ONLY from v_mask
    # so connector lines crossing a section container boundary are never severed!
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (14, 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 14))
    h_mask = cv2.morphologyEx(line_mask, cv2.MORPH_OPEN, h_kernel)
    v_mask = cv2.morphologyEx(line_mask, cv2.MORPH_OPEN, v_kernel)

    for e in elements:
        if e["element_type"] in ("section_container", "diagram_boundary"):
            x0, y0, x1, y1 = [int(round(v)) for v in e["bbox_px"]]
            # Top & bottom horizontal borders -> erase from h_mask only
            cv2.line(h_mask, (max(0, x0 - 4), max(0, y0)), (min(w_img - 1, x1 + 4), max(0, y0)), 0, 9)
            cv2.line(h_mask, (max(0, x0 - 4), min(h_img - 1, y1)), (min(w_img - 1, x1 + 4), min(h_img - 1, y1)), 0, 9)
            # Left & right vertical borders -> erase from v_mask only
            cv2.line(v_mask, (max(0, x0), max(0, y0 - 4)), (max(0, x0), min(h_img - 1, y1 + 4)), 0, 9)
            cv2.line(v_mask, (min(w_img - 1, x1), max(0, y0 - 4)), (min(w_img - 1, x1), min(h_img - 1, y1 + 4)), 0, 9)

    # Re-clean tiny stubs after border removal
    h_mask = cv2.morphologyEx(h_mask, cv2.MORPH_OPEN, h_kernel)
    v_mask = cv2.morphologyEx(v_mask, cv2.MORPH_OPEN, v_kernel)

    # Combine into clean orthogonal linework mask
    ortho_mask = cv2.bitwise_or(h_mask, v_mask)
    # Dilate slightly (2px) to bridge 1-2px corner/junction gaps
    ortho_dil = cv2.dilate(ortho_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)

    # Bridge vertical lines that pass behind a section_banner (collinear within 6px across banner)
    banners = [e for e in elements if e["element_type"] == "section_banner"]
    v_cnts_raw, _ = cv2.findContours(v_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    v_segs = []
    for cnt in v_cnts_raw:
        vx, vy, vw, vh = cv2.boundingRect(cnt)
        if vh >= 12 and vw <= 14:
            v_segs.append([vx + vw / 2.0, float(vy), float(vy + vh)])

    for b in banners:
        bx0, by0, bx1, by1 = b["bbox_px"]
        # Find vertical segments ending just above banner and starting just below banner
        above_segs = [s for s in v_segs if bx0 <= s[0] <= bx1 and abs(s[2] - by0) <= 12]
        below_segs = [s for s in v_segs if bx0 <= s[0] <= bx1 and abs(s[1] - by1) <= 12]
        for sa in above_segs:
            for sb in below_segs:
                if abs(sa[0] - sb[0]) <= 8.0:
                    # Draw bridge through banner in ortho_dil so connected components link them!
                    mx = int(round((sa[0] + sb[0]) / 2.0))
                    cv2.line(ortho_dil, (mx, int(by0) - 4), (mx, int(by1) + 4), 255, 3)

    # Connected components of ortho_dil represent individual connectors or shared bus networks
    num_labels, labels_img, stats, _ = cv2.connectedComponentsWithStats(ortho_dil, connectivity=8)

    connectors: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []
    conn_counter = 0
    traced_ortho_mask = np.zeros_like(ortho_dil)

    for lbl in range(1, num_labels):
        comp_w = int(stats[lbl, cv2.CC_STAT_WIDTH])
        comp_h = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        comp_area = int(stats[lbl, cv2.CC_STAT_AREA])
        if comp_area < 25 or (comp_w < 14 and comp_h < 14):
            continue

        comp_mask = (labels_img == lbl).astype(np.uint8) * 255
        # Extract individual horizontal and vertical segments inside this component
        comp_h_segs = []
        comp_v_segs = []
        hc, _ = cv2.findContours(cv2.bitwise_and(h_mask, comp_mask), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in hc:
            x, y, w, h = cv2.boundingRect(c)
            if w >= 12:
                comp_h_segs.append({"x0": float(x), "x1": float(x + w), "y": float(y + h / 2.0)})
        vc, _ = cv2.findContours(cv2.bitwise_and(v_mask, comp_mask), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in vc:
            x, y, w, h = cv2.boundingRect(c)
            if h >= 12:
                comp_v_segs.append({"x": float(x + w / 2.0), "y0": float(y), "y1": float(y + h)})

        # Find junction points where horizontal and vertical segments meet
        junctions: list[list[float]] = []
        for hs in comp_h_segs:
            for vs in comp_v_segs:
                if (hs["x0"] - 8 <= vs["x"] <= hs["x1"] + 8) and (vs["y0"] - 8 <= hs["y"] <= vs["y1"] + 8):
                    junctions.append([round(vs["x"], 1), round(hs["y"], 1)])

        # Find all endpoints of segments in this component that touch a node_element
        # (Use a 16px port distance)
        endpoints: list[tuple[float, float]] = []
        for vs in comp_v_segs:
            endpoints.append((vs["x"], vs["y0"]))
            endpoints.append((vs["x"], vs["y1"]))
        for hs in comp_h_segs:
            endpoints.append((hs["x0"], hs["y"]))
            endpoints.append((hs["x1"], hs["y"]))

        touched_nodes: list[dict[str, Any]] = []
        seen_node_ids = set()
        for px, py in endpoints:
            best_el = None
            best_d = 18.0
            best_side = "unknown"
            for ne in node_elements:
                d, side = _point_to_box_edge_dist(px, py, ne["bbox_px"])
                if d < best_d:
                    best_d = d
                    best_el = ne
                    best_side = side
            if best_el is not None and best_el["element_id"] not in seen_node_ids:
                # Ignore banners that we bridged through (if segment continues on both sides)
                if best_el["element_type"] == "section_banner":
                    bx0, by0, bx1, by1 = best_el["bbox_px"]
                    # Check if component spans both above and below this banner
                    cx_min = int(stats[lbl, cv2.CC_STAT_LEFT])
                    cy_min = int(stats[lbl, cv2.CC_STAT_TOP])
                    cy_max = cy_min + comp_h
                    if cy_min < by0 - 8 and cy_max > by1 + 8 and bx0 <= px <= bx1:
                        continue
                seen_node_ids.add(best_el["element_id"])
                touched_nodes.append({
                    "element_id": best_el["element_id"],
                    "element_type": best_el["element_type"],
                    "port_point": [round(px, 1), round(py, 1)],
                    "side": best_side,
                    "cy": best_el["bbox_px"][1],
                    "cx": (best_el["bbox_px"][0] + best_el["bbox_px"][2]) / 2.0,
                })

        if not touched_nodes:
            continue

        # Only mark 2+ node orthogonal components as traced_ortho_mask; 1-node stubs may be
        # arrowheads or ends of dashed/curved lines that residual tracing will complete.
        if len(touched_nodes) >= 2:
            traced_ortho_mask = cv2.bitwise_or(traced_ortho_mask, comp_mask)
        else:
            continue

        conn_counter += 1
        cid = f"conn_{conn_counter:02d}"

        # Sort touched nodes top-to-bottom, left-to-right
        touched_nodes.sort(key=lambda n: (round(n["cy"] / 20.0), n["cx"]))

        if len(touched_nodes) == 1:
            # Unresolved endpoint! Preserve connector and mark uncertainty
            n0 = touched_nodes[0]
            # Find farthest point of component from n0 as the unresolved tip
            ys_c, xs_c = np.where(comp_mask > 0)
            p0 = np.array(n0["port_point"], dtype=float)
            pts_c = np.column_stack([xs_c, ys_c])
            dists_c = np.linalg.norm(pts_c - p0, axis=1)
            far_pt = pts_c[int(np.argmax(dists_c))]
            far_xy = [round(float(far_pt[0]), 1), round(float(far_pt[1]), 1)]
            away_vec = _unit_vec(far_xy, n0["port_point"])
            arr_far = _detect_arrowhead_at_endpoint(line_mask_raw, far_xy, away_vec, w_img, h_img)
            arrowheads = [arr_far] if arr_far else []
            connectors.append({
                "connector_id": cid,
                "source_element_id": n0["element_id"],
                "target_element_id": None,
                "connector_type": "orthogonal_arrow" if arr_far else "orthogonal_line",
                "line_style": "solid",
                "direction": "uncertain",
                "start_point": n0["port_point"],
                "end_point": far_xy,
                "waypoints": junctions,
                "junction_points": junctions,
                "arrowheads": arrowheads,
                "arrowhead_info": arr_far["orientation"] if arr_far else "none_detected",
                "confidence": "low",
                "unresolved_endpoints": ["target"],
            })
            relationships.append({
                "connector_id": cid,
                "source_id": n0["element_id"],
                "target_id": None,
                "relationship_type": "uncertain",
                "direction": "uncertain",
                "evidence": f"Line attached to {n0['element_id']} ({n0['side']}) without a resolved second endpoint",
                "confidence": "low",
                "uncertainty": "Second endpoint could not be resolved to a visual element.",
            })
        elif len(touched_nodes) == 2:
            n_src, n_tgt = touched_nodes[0], touched_nodes[1]
            p_src = n_src["port_point"]
            p_tgt = n_tgt["port_point"]
            b_src = _closest_point_on_box(p_src, el_by_id_map[n_src["element_id"]]["bbox_px"])
            b_tgt = _closest_point_on_box(p_tgt, el_by_id_map[n_tgt["element_id"]]["bbox_px"])
            arr_src = _detect_arrowhead_at_endpoint(line_mask_raw, b_src, _unit_vec(b_src, b_tgt), w_img, h_img)
            arr_tgt = _detect_arrowhead_at_endpoint(line_mask_raw, b_tgt, _unit_vec(b_tgt, b_src), w_img, h_img)

            is_horiz = abs(n_src["cy"] - n_tgt["cy"]) < 30.0
            base_ctype = "horizontal_line" if is_horiz else "vertical_line"
            arrowheads = []
            if arr_src and arr_tgt:
                direction = "bidirectional"
                ctype = "bidirectional_arrow"
                rel_type = "arrow_to"
                arr_src["endpoint"] = "start"
                arr_tgt["endpoint"] = "end"
                arrowheads = [arr_src, arr_tgt]
                ah_info = f"bidirectional ({arr_src['orientation']}, {arr_tgt['orientation']})"
            elif arr_tgt:
                direction = "source_to_target"
                ctype = "arrow"
                rel_type = "arrow_to"
                arr_tgt["endpoint"] = "end"
                arrowheads = [arr_tgt]
                ah_info = f"{arr_tgt['orientation']}_arrow_at_target"
            elif arr_src:
                # Arrow points into n_src, so reverse source/target so source -> target follows arrow
                n_src, n_tgt = n_tgt, n_src
                p_src, p_tgt = p_tgt, p_src
                direction = "source_to_target"
                ctype = "arrow"
                rel_type = "arrow_to"
                arr_src["endpoint"] = "end"
                arrowheads = [arr_src]
                ah_info = f"{arr_src['orientation']}_arrow_at_target"
            else:
                direction = "undirected"
                ctype = base_ctype
                rel_type = "connected_to"
                ah_info = "none"

            connectors.append({
                "connector_id": cid,
                "source_element_id": n_src["element_id"],
                "target_element_id": n_tgt["element_id"],
                "connector_type": ctype,
                "line_style": "solid",
                "direction": direction,
                "start_point": p_src,
                "end_point": p_tgt,
                "waypoints": junctions,
                "junction_points": junctions,
                "arrowheads": arrowheads,
                "arrowhead_info": ah_info,
                "confidence": "high",
                "unresolved_endpoints": [],
            })
            relationships.append({
                "connector_id": cid,
                "source_id": n_src["element_id"],
                "target_id": n_tgt["element_id"],
                "relationship_type": rel_type,
                "direction": direction,
                "evidence": f"Verified {ctype} ({ah_info}) from {n_src['element_id']} ({n_src['side']}) to {n_tgt['element_id']} ({n_tgt['side']})",
                "confidence": "high",
                "uncertainty": None,
            })
        else:
            # Shared bus / multi-branch junction!
            # Determine if hub is at top (1 top -> N bottom) or at bottom (N top -> 1 bottom)
            top_row_y = min(n["cy"] for n in touched_nodes)
            bot_row_y = max(n["cy"] for n in touched_nodes)
            top_nodes = [n for n in touched_nodes if abs(n["cy"] - top_row_y) < 35.0]
            bot_nodes = [n for n in touched_nodes if abs(n["cy"] - bot_row_y) < 35.0]

            if len(top_nodes) == 1 and len(bot_nodes) >= 2:
                hub = top_nodes[0]
                branches = [n for n in touched_nodes if n["element_id"] != hub["element_id"]]
                hub_role = "source"
            elif len(bot_nodes) == 1 and len(top_nodes) >= 2:
                hub = bot_nodes[0]
                branches = [n for n in touched_nodes if n["element_id"] != hub["element_id"]]
                hub_role = "target"
            else:
                hub = touched_nodes[0]
                branches = touched_nodes[1:]
                hub_role = "hub"

            connectors.append({
                "connector_id": cid,
                "source_element_id": hub["element_id"] if hub_role != "target" else [b["element_id"] for b in branches],
                "target_element_id": [b["element_id"] for b in branches] if hub_role != "target" else hub["element_id"],
                "connector_type": "shared_bus_junction",
                "direction": "source_to_target" if hub_role in ("source", "target") else "undirected",
                "start_point": hub["port_point"],
                "end_point": [b["port_point"] for b in branches],
                "waypoints": junctions,
                "junction_points": junctions,
                "arrowhead_info": "shared_collector_bus",
                "confidence": "high",
                "unresolved_endpoints": [],
            })
            for br in branches:
                src_id = hub["element_id"] if hub_role != "target" else br["element_id"]
                tgt_id = br["element_id"] if hub_role != "target" else hub["element_id"]
                relationships.append({
                    "connector_id": cid,
                    "source_id": src_id,
                    "target_id": tgt_id,
                    "relationship_type": "shared_junction_link",
                    "direction": "source_to_target" if hub_role in ("source", "target") else "undirected",
                    "evidence": f"Verified shared bus junction {cid} connecting {src_id} and {tgt_id}",
                    "confidence": "high",
                    "uncertainty": None,
                })

    # Trace residual non-orthogonal, diagonal, curved, dashed, dotted, multi-bend, and obscured connectors
    res_conns, res_rels = _trace_residual_connectors(
        line_mask_raw=line_mask_raw,
        ortho_dil=traced_ortho_mask,
        elements=elements,
        node_elements=node_elements,
        w_img=w_img,
        h_img=h_img,
        start_conn_idx=conn_counter + 1,
    )
    connectors.extend(res_conns)
    relationships.extend(res_rels)

    # Add explicit containment relationships (distinct from connector relationships!)
    for e in elements:
        cid = e.get("container_id")
        if cid:
            relationships.append({
                "connector_id": None,
                "source_id": cid,
                "target_id": e["element_id"],
                "relationship_type": "contains",
                "direction": "source_to_target",
                "evidence": f"Spatial containment: {e['element_id']} is inside {cid}",
                "confidence": "high",
                "uncertainty": None,
            })

    return connectors, relationships


def _closest_point_on_box(pt: list[float], box: list[float]) -> list[float]:
    """Project point (px, py) onto the nearest point on the perimeter of `box`."""
    px, py = float(pt[0]), float(pt[1])
    x0, y0, x1, y1 = box
    cx = min(max(px, x0), x1)
    cy = min(max(py, y0), y1)
    if x0 < px < x1 and y0 < py < y1:
        dists = [(abs(px - x0), [x0, py]), (abs(px - x1), [x1, py]), (abs(py - y0), [px, y0]), (abs(py - y1), [px, y1])]
        return min(dists, key=lambda t: t[0])[1]
    return [cx, cy]


def _unit_vec(p_from: list[float], p_to: list[float]) -> tuple[float, float]:
    """Return normalized vector from p_from to p_to."""
    dx = float(p_to[0]) - float(p_from[0])
    dy = float(p_to[1]) - float(p_from[1])
    norm = math.hypot(dx, dy)
    if norm < 1e-6:
        return (0.0, 0.0)
    return (dx / norm, dy / norm)


def _detect_arrowhead_at_endpoint(
    line_mask_raw,
    pt: list[float],
    away_vec: tuple[float, float],
    w_img: int,
    h_img: int,
) -> dict[str, Any] | None:
    """Detect a tapered arrowhead near `pt` along `away_vec`, distinguishing it from plain lines and square markers."""
    ux, uy = away_vec
    if abs(ux) < 1e-6 and abs(uy) < 1e-6:
        return None
    px, py = float(pt[0]), float(pt[1])
    # Perpendicular unit vector
    nx, ny = -uy, ux

    widths: list[int] = []
    for t in range(1, 23):
        cx = px + ux * t
        cy = py + uy * t
        cnt = 0
        for s in range(-12, 13):
            sx = int(round(cx + nx * s))
            sy = int(round(cy + ny * s))
            if 0 <= sx < w_img and 0 <= sy < h_img and line_mask_raw[sy, sx] > 0:
                cnt += 1
        widths.append(cnt)

    if len(widths) < 20:
        return None
    # An arrowhead tip near t=1..3 must be narrow (<=5px, rejecting flat square marker edges)
    if widths[0] > 5:
        return None

    tip_w = min(widths[0], widths[1], widths[2], widths[3])
    head_zone = widths[3:15]
    shaft_zone = sorted(widths[14:22])
    head_max = max(head_zone)
    shaft_ref = shaft_zone[max(0, len(shaft_zone) // 4)]

    # Verify NO hollow interior exists between tip and peak (hollow square/circle markers
    # have 2 separated parallel wall runs even when each wall is thin, e.g. 1-2px -> width 3 < 4).
    peak_idx = 3 + head_zone.index(head_max)
    for chk_idx in range(1, peak_idx + 1):
        t_cur = chk_idx + 1
        cx_p, cy_p = px + ux * t_cur, py + uy * t_cur
        runs = 0
        in_run = False
        for s in range(-12, 13):
            sx, sy = int(round(cx_p + nx * s)), int(round(cy_p + ny * s))
            on = (0 <= sx < w_img and 0 <= sy < h_img and line_mask_raw[sy, sx] > 0)
            if on and not in_run:
                runs += 1
                in_run = True
            elif not on:
                in_run = False
        if runs >= 2:
            return None

    # Require a solid triangular body (at least 3 slices in head_zone with width >= 4)
    solid_slices = sum(1 for w in head_zone if w >= 4)
    if solid_slices < 3:
        return None

    # Tapered triangle/wedge arrowhead: flares in head_zone (>=6px, >=2.0x shaft) and tapers at tip
    if head_max >= 6 and head_max >= max(5, shaft_ref * 2.0) and tip_w <= head_max * 0.72:
        into_x, into_y = -ux, -uy
        if abs(into_x) >= abs(into_y) * 1.5:
            orient = "right" if into_x > 0 else "left"
        elif abs(into_y) >= abs(into_x) * 1.5:
            orient = "down" if into_y > 0 else "up"
        else:
            orient = "diagonal"
        conf = "high" if head_max >= 8 and tip_w <= head_max * 0.55 else "medium"
        return {
            "position": [round(px, 1), round(py, 1)],
            "orientation": orient,
            "angle_deg": round(math.degrees(math.atan2(into_y, into_x)), 1),
            "confidence": conf,
            "max_width_px": int(head_max),
        }
    return None


def _is_chamfered_container_corner(
    p1_xy: list[float],
    p2_xy: list[float],
    elements: list[dict[str, Any]],
    corner_tol: float = 85.0,
) -> dict[str, Any] | None:
    """Return container metadata if a short diagonal segment matches a chamfered border corner."""
    dx = abs(p2_xy[0] - p1_xy[0])
    dy = abs(p2_xy[1] - p1_xy[1])
    if dx < 12 or dy < 12:
        return None
    # Chamfered corners are ~45° (aspect ratio within 0.55..1.85) and short (<= 110px per axis)
    ratio = dx / max(1.0, dy)
    if not (0.55 <= ratio <= 1.85) or max(dx, dy) > 110:
        return None
    for e in elements:
        if e.get("element_type") not in ("diagram_boundary", "section_container"):
            continue
        x0, y0, x1, y1 = e["bbox_px"]
        corners = [
            ("top_left", (x0, y0)),
            ("top_right", (x1, y0)),
            ("bottom_left", (x0, y1)),
            ("bottom_right", (x1, y1)),
        ]
        for corner_name, (cx, cy) in corners:
            if (
                abs(p1_xy[0] - cx) <= corner_tol and abs(p1_xy[1] - cy) <= corner_tol
                and abs(p2_xy[0] - cx) <= corner_tol and abs(p2_xy[1] - cy) <= corner_tol
            ):
                # Endpoints lie near the two perpendicular edges meeting at this corner
                d1_edge = min(abs(p1_xy[0] - cx), abs(p1_xy[1] - cy))
                d2_edge = min(abs(p2_xy[0] - cx), abs(p2_xy[1] - cy))
                if d1_edge <= 12.0 and d2_edge <= 12.0:
                    return {
                        "container_id": e["element_id"],
                        "corner": corner_name,
                        "start_point": p1_xy,
                        "end_point": p2_xy,
                        "shape_type": "chamfered_border_corner",
                    }
    return None


def _trace_residual_connectors(
    *,
    line_mask_raw,
    ortho_dil,
    elements: list[dict[str, Any]],
    node_elements: list[dict[str, Any]],
    w_img: int,
    h_img: int,
    start_conn_idx: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Trace diagonal, curved, dashed, dotted, multi-bend, and obscured connectors from residual linework."""
    import cv2
    import numpy as np

    residual = cv2.bitwise_and(
        line_mask_raw,
        cv2.bitwise_not(cv2.dilate(ortho_dil, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)),
    )
    # Erase container/diagram borders from residual so they aren't treated as dashed connectors
    for e in elements:
        if e["element_type"] in ("section_container", "diagram_boundary"):
            x0, y0, x1, y1 = [int(round(v)) for v in e["bbox_px"]]
            cv2.rectangle(residual, (max(0, x0), max(0, y0)), (min(w_img - 1, x1), min(h_img - 1, y1)), 0, 7)

    # Bridge small gaps (up to ~12px) in dashed/dotted segments without merging separate connectors
    _dil = cv2.dilate(residual, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13)))
    closed = cv2.erode(_dil, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))

    # Bridge aligned segments obscured behind section_banner or small labels
    obscuring = [e for e in elements if e["element_type"] in ("section_banner", "label")]
    raw_num, raw_lbl, raw_stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)

    num_labels, labels_img, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
    connectors: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []
    conn_idx = start_conn_idx

    for lbl in range(1, num_labels):
        comp_w = int(stats[lbl, cv2.CC_STAT_WIDTH])
        comp_h = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        comp_area = int(stats[lbl, cv2.CC_STAT_AREA])
        if comp_area < 20 or max(comp_w, comp_h) < 22:
            continue

        comp_closed = (labels_img == lbl).astype(np.uint8) * 255
        comp_raw = cv2.bitwise_and(residual, comp_closed)
        sub_n, _, sub_stats, _ = cv2.connectedComponentsWithStats(comp_raw, connectivity=8)
        valid_subs = [
            int(max(sub_stats[s, cv2.CC_STAT_WIDTH], sub_stats[s, cv2.CC_STAT_HEIGHT]))
            for s in range(1, sub_n)
            if int(sub_stats[s, cv2.CC_STAT_AREA]) >= 2
        ]
        if len(valid_subs) >= 3:
            avg_sub = sum(valid_subs) / len(valid_subs)
            line_style = "dotted" if avg_sub <= 5.5 else "dashed"
        else:
            line_style = "solid"

        # Find farthest pair of points on component (approximate endpoints)
        ys, xs = np.where(comp_closed > 0)
        if len(xs) < 4:
            continue
        pts = np.column_stack([xs, ys]).astype(float)
        # Subsample for speed on large components
        step = max(1, len(pts) // 250)
        sub_pts = pts[::step]
        centroid = sub_pts.mean(axis=0)
        d_cent = np.linalg.norm(sub_pts - centroid, axis=1)
        p1 = sub_pts[int(np.argmax(d_cent))]
        d_p1 = np.linalg.norm(sub_pts - p1, axis=1)
        p2 = sub_pts[int(np.argmax(d_p1))]

        p1_xy = [round(float(p1[0]), 1), round(float(p1[1]), 1)]
        p2_xy = [round(float(p2[0]), 1), round(float(p2[1]), 1)]

        # Compute max perpendicular deviation from straight line p1-p2 and sample waypoints
        line_vec = p2 - p1
        line_len = float(np.linalg.norm(line_vec))
        if line_len < 16.0:
            continue
        u_line = line_vec / line_len
        diff = sub_pts - p1
        proj = diff @ u_line
        perp = np.abs(diff[:, 0] * u_line[1] - diff[:, 1] * u_line[0])
        max_dev = float(np.max(perp)) if len(perp) > 0 else 0.0

        waypoints: list[list[float]] = []
        if max_dev > 9.0:
            # Sample 5 intermediate medial points ordered along projection p1 -> p2
            for frac in (0.2, 0.35, 0.5, 0.65, 0.8):
                target_t = frac * line_len
                near_mask = np.abs(proj - target_t) <= max(6.0, line_len * 0.06)
                if np.any(near_mask):
                    m_pt = sub_pts[near_mask].mean(axis=0)
                    waypoints.append([round(float(m_pt[0]), 1), round(float(m_pt[1]), 1)])

        # Classify geometry type
        if line_style == "dotted":
            geom_type = "dotted_line"
        elif line_style == "dashed":
            geom_type = "dashed_line"
        elif max_dev <= 9.0:
            dx = abs(p2_xy[0] - p1_xy[0])
            dy = abs(p2_xy[1] - p1_xy[1])
            geom_type = "diagonal_line" if (dx >= 12 and dy >= 12) else ("horizontal_line" if dx > dy else "vertical_line")
        else:
            # Check sharp corners via approxPolyDP on largest contour
            cnts_c, _ = cv2.findContours(comp_closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            approx = cv2.approxPolyDP(cnts_c[0], 0.005 * cv2.arcLength(cnts_c[0], True), True) if cnts_c else []
            geom_type = "multi_bend_line" if len(approx) <= 8 else "curved_line"

        # Match p1 and p2 to node_elements (within 20px)
        def _match_node(pt_xy):
            best_el, best_d, best_side = None, 20.0, "unknown"
            for ne in node_elements:
                d, side = _point_to_box_edge_dist(pt_xy[0], pt_xy[1], ne["bbox_px"])
                if d < best_d:
                    best_d, best_el, best_side = d, ne, side
            return best_el, best_side

        n1, s1 = _match_node(p1_xy)
        n2, s2 = _match_node(p2_xy)

        if n1 is None and n2 is None:
            continue
        if n1 is not None and n2 is not None and n1["element_id"] == n2["element_id"]:
            continue

        # Exclude decorative chamfered border corners of containers/diagram boundaries
        # while preserving their geometry under the owning container's visual_properties.
        if (n1 is None or n2 is None) and geom_type == "diagonal_line":
            corner_info = _is_chamfered_container_corner(p1_xy, p2_xy, elements)
            if corner_info is not None:
                for ce in elements:
                    if ce["element_id"] == corner_info["container_id"]:
                        vp = ce.setdefault("visual_properties", {})
                        corners_list = vp.setdefault("chamfered_corners", [])
                        corners_list.append({
                            "corner": corner_info["corner"],
                            "start_point": corner_info["start_point"],
                            "end_point": corner_info["end_point"],
                            "shape_type": corner_info["shape_type"],
                        })
                        break
                continue

        # Detect arrowheads at both endpoints using box border projection and local tangent
        b1_pt = _closest_point_on_box(p1_xy, n1["bbox_px"]) if n1 is not None else p1_xy
        b2_pt = _closest_point_on_box(p2_xy, n2["bbox_px"]) if n2 is not None else p2_xy
        tan1_target = waypoints[0] if waypoints else b2_pt
        tan2_target = waypoints[-1] if waypoints else b1_pt
        arr1 = _detect_arrowhead_at_endpoint(line_mask_raw, b1_pt, _unit_vec(b1_pt, tan1_target), w_img, h_img)
        arr2 = _detect_arrowhead_at_endpoint(line_mask_raw, b2_pt, _unit_vec(b2_pt, tan2_target), w_img, h_img)

        cid = f"conn_{conn_idx:02d}"
        conn_idx += 1

        if n1 is not None and n2 is not None:
            arrowheads = []
            if arr1 and arr2:
                direction = "bidirectional"
                ctype = f"{line_style}_bidirectional_arrow" if line_style != "solid" else "bidirectional_arrow"
                rel_type = "arrow_to"
                arr1["endpoint"] = "start"
                arr2["endpoint"] = "end"
                arrowheads = [arr1, arr2]
                ah_info = f"bidirectional ({arr1['orientation']}, {arr2['orientation']})"
            elif arr2:
                direction = "source_to_target"
                ctype = f"{line_style}_arrow" if line_style != "solid" else (geom_type if "curved" in geom_type or "diagonal" in geom_type else "arrow")
                rel_type = "arrow_to"
                arr2["endpoint"] = "end"
                arrowheads = [arr2]
                ah_info = f"{arr2['orientation']}_arrow_at_target"
            elif arr1:
                n1, n2 = n2, n1
                s1, s2 = s2, s1
                p1_xy, p2_xy = p2_xy, p1_xy
                waypoints = list(reversed(waypoints))
                direction = "source_to_target"
                ctype = f"{line_style}_arrow" if line_style != "solid" else (geom_type if "curved" in geom_type or "diagonal" in geom_type else "arrow")
                rel_type = "arrow_to"
                arr1["endpoint"] = "end"
                arrowheads = [arr1]
                ah_info = f"{arr1['orientation']}_arrow_at_target"
            else:
                direction = "undirected"
                ctype = geom_type
                rel_type = "connected_to"
                ah_info = "none"

            connectors.append({
                "connector_id": cid,
                "source_element_id": n1["element_id"],
                "target_element_id": n2["element_id"],
                "connector_type": ctype,
                "line_style": line_style,
                "direction": direction,
                "start_point": p1_xy,
                "end_point": p2_xy,
                "waypoints": waypoints,
                "junction_points": [],
                "arrowheads": arrowheads,
                "arrowhead_info": ah_info,
                "confidence": "high" if line_style == "solid" else "medium",
                "unresolved_endpoints": [],
            })
            relationships.append({
                "connector_id": cid,
                "source_id": n1["element_id"],
                "target_id": n2["element_id"],
                "relationship_type": rel_type,
                "direction": direction,
                "evidence": f"Verified {ctype} ({line_style}, {ah_info}) from {n1['element_id']} ({s1}) to {n2['element_id']} ({s2})",
                "confidence": "high" if line_style == "solid" else "medium",
                "uncertainty": None,
            })
        else:
            # Single resolved endpoint -> preserve connector and mark uncertain
            resolved_n = n1 if n1 is not None else n2
            resolved_pt = p1_xy if n1 is not None else p2_xy
            unres_pt = p2_xy if n1 is not None else p1_xy
            unres_arr = arr2 if n1 is not None else arr1
            connectors.append({
                "connector_id": cid,
                "source_element_id": resolved_n["element_id"],
                "target_element_id": None,
                "connector_type": geom_type,
                "line_style": line_style,
                "direction": "uncertain",
                "start_point": resolved_pt,
                "end_point": unres_pt,
                "waypoints": waypoints,
                "junction_points": [],
                "arrowheads": [unres_arr] if unres_arr else [],
                "arrowhead_info": unres_arr["orientation"] if unres_arr else "none_detected",
                "confidence": "low",
                "unresolved_endpoints": ["target"],
            })
            relationships.append({
                "connector_id": cid,
                "source_id": resolved_n["element_id"],
                "target_id": None,
                "relationship_type": "uncertain",
                "direction": "uncertain",
                "evidence": f"Residual {geom_type} ({line_style}) attached to {resolved_n['element_id']} without resolved second endpoint",
                "confidence": "low",
                "uncertainty": "Second endpoint could not be resolved (possibly obscured or dangling).",
            })

    return connectors, relationships


def _compute_alignment_groups(leaf_boxes: list[dict[str, Any]]) -> dict[str, list[list[str]]]:
    """Group elements aligned in horizontal rows or vertical columns."""
    rows: list[list[dict]] = []
    for e in sorted(leaf_boxes, key=lambda x: x["cy_norm"]):
        if not rows or abs(e["cy_norm"] - rows[-1][0]["cy_norm"]) > 0.025:
            rows.append([e])
        else:
            rows[-1].append(e)

    cols: list[list[dict]] = []
    for e in sorted(leaf_boxes, key=lambda x: x["cx_norm"]):
        if not cols or abs(e["cx_norm"] - cols[-1][0]["cx_norm"]) > 0.035:
            cols.append([e])
        else:
            cols[-1].append(e)

    return {
        "horizontal_rows": [
            [x["element_id"] for x in sorted(r, key=lambda k: k["cx_norm"])]
            for r in rows if len(r) >= 2
        ],
        "vertical_columns": [
            [x["element_id"] for x in sorted(c, key=lambda k: k["cy_norm"])]
            for c in cols if len(c) >= 2
        ],
    }


def _build_section_hierarchy(
    elements: list[dict[str, Any]],
    relationships: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build explicit section boundaries and contained element groupings."""
    el_by_id = {e["element_id"]: e for e in elements}
    containers = [e for e in elements if e["element_type"] == "section_container"]
    banners = [e for e in elements if e["element_type"] == "section_banner"]

    sections: list[dict[str, Any]] = []
    for idx, cont in enumerate(containers, 1):
        cb = cont["bbox_px"]
        # Find overlapping/header banner near top edge of container
        matched_banner = None
        for b in banners:
            bb = b["bbox_px"]
            horiz_overlap = min(cb[2], bb[2]) - max(cb[0], bb[0])
            if horiz_overlap > 0.25 * (bb[2] - bb[0]) and abs(bb[3] - cb[1]) <= 45:
                matched_banner = b
                break
        contained_ids = [
            e["element_id"] for e in elements
            if e.get("container_id") == cont["element_id"]
        ]
        sections.append({
            "section_id": f"sec_{idx:02d}",
            "container_id": cont["element_id"],
            "banner_id": matched_banner["element_id"] if matched_banner else None,
            "section_title": matched_banner["exact_text"] if matched_banner else None,
            "bbox_px": cont["bbox_px"],
            "bbox_normalized": cont["bbox_normalized"],
            "contained_element_ids": contained_ids,
        })
    return sections


def extract_embedded_images_for_page(
    pdf_path: str | Path,
    pdf_page_position: int,
    output_dir: str | Path,
    *,
    printed_page_number: str | None = None,
) -> list[dict[str, Any]]:
    """Extract embedded image assets from a 1-based PDF page and return traceable metadata.

    Preserves pixel dimensions, PDF-point bounding box, normalized bbox (0-1000),
    SHA-256 hash, file path, and separate PDF page position / printed page number.
    """
    import hashlib
    import pymupdf

    pdf_p = Path(pdf_path)
    out_p = Path(output_dir)
    if not pdf_p.is_file():
        return []
    out_p.mkdir(parents=True, exist_ok=True)

    assets: list[dict[str, Any]] = []
    doc = pymupdf.open(str(pdf_p))
    try:
        idx = int(pdf_page_position) - 1
        if idx < 0 or idx >= len(doc):
            return []
        pg = doc[idx]
        pg_w = float(pg.rect.width) or 1.0
        pg_h = float(pg.rect.height) or 1.0

        seen_xrefs = set()
        for img_i, img_info in enumerate(pg.get_images(full=True), 1):
            xref = img_info[0]
            if xref in seen_xrefs:
                continue
            seen_xrefs.add(xref)
            extracted = doc.extract_image(xref)
            img_bytes = extracted.get("image") or b""
            ext = str(extracted.get("ext") or "png").lower()
            if not img_bytes:
                continue
            sha = hashlib.sha256(img_bytes).hexdigest()
            asset_path = out_p / f"page_{int(pdf_page_position):03d}_img_{img_i:02d}_xref{xref}.{ext}"
            asset_path.write_bytes(img_bytes)
            rects = pg.get_image_rects(xref)
            rect = rects[0] if rects else None
            bbox_pt = [round(float(rect.x0), 2), round(float(rect.y0), 2), round(float(rect.x1), 2), round(float(rect.y1), 2)] if rect else None
            bbox_norm = (
                [
                    round(float(rect.y0) / pg_h * 1000.0, 1),
                    round(float(rect.x0) / pg_w * 1000.0, 1),
                    round(float(rect.y1) / pg_h * 1000.0, 1),
                    round(float(rect.x1) / pg_w * 1000.0, 1),
                ]
                if rect
                else None
            )
            assets.append({
                "asset_id": f"p{int(pdf_page_position):03d}_img_{img_i:02d}",
                "xref": int(xref),
                "file_path": str(asset_path.resolve()),
                "sha256": sha,
                "width_px": int(extracted.get("width") or 0),
                "height_px": int(extracted.get("height") or 0),
                "format": ext,
                "bbox_pt": bbox_pt,
                "bbox_normalized": bbox_norm,
                "pdf_page_position": int(pdf_page_position),
                "printed_page_number": printed_page_number,
            })
    finally:
        doc.close()

    return assets


def detect_vector_shapes_and_bullets(
    image_path: str | Path,
) -> dict[str, list[dict[str, Any]]]:
    """Generically detect large non-rectangular/polygonal filled banners and vertically
    aligned circular bullet markers using color saturation (no hardcoded hue/page coords).

    Photo speckles are rejected by requiring circularity >= 0.78 and vertical x-alignment
    clustering of at least 2 markers.
    """
    import cv2
    import numpy as np

    img = cv2.imread(str(image_path))
    if img is None:
        return {"polygonal_banners": [], "bullet_markers": []}

    h_img, w_img = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat_mask = cv2.inRange(hsv, np.array([0, 90, 60]), np.array([180, 255, 255]))
    cnts, _ = cv2.findContours(sat_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    banners: list[dict[str, Any]] = []
    dot_cands: list[dict[str, Any]] = []

    for c in cnts:
        area = cv2.contourArea(c)
        x, y, w, h = cv2.boundingRect(c)
        if area >= 20000 and w < 0.98 * w_img and h < 0.98 * h_img:
            peri = cv2.arcLength(c, True)
            approx = cv2.approxPolyDP(c, 0.015 * peri, True)
            fill_ratio = area / max(1.0, float(w * h))
            # Only keep solid/clean filled banner shapes (skip jagged photo blobs)
            if 4 <= len(approx) <= 10 and fill_ratio >= 0.65:
                roi_mask = np.zeros((h_img, w_img), dtype=np.uint8)
                cv2.drawContours(roi_mask, [c], -1, 255, -1)
                mean_bgr = cv2.mean(img, mask=roi_mask)[:3]
                r, g, b = int(mean_bgr[2]), int(mean_bgr[1]), int(mean_bgr[0])
                banners.append({
                    "shape_type": "polygon_banner" if len(approx) > 4 else "rectangle_banner",
                    "vertex_count": int(len(approx)),
                    "vertices_px": approx.reshape(-1, 2).tolist(),
                    "bbox_px": [int(x), int(y), int(x + w), int(y + h)],
                    "bbox_normalized": [
                        round(y / h_img * 1000.0, 1),
                        round(x / w_img * 1000.0, 1),
                        round((y + h) / h_img * 1000.0, 1),
                        round((x + w) / w_img * 1000.0, 1),
                    ],
                    "color": _classify_rgb_color(r, g, b),
                    "fill_ratio": round(fill_ratio, 3),
                    "confidence": "high",
                })
        elif 25 <= area <= 450 and 6 <= w <= 24 and 6 <= h <= 24:
            aspect = w / max(1.0, float(h))
            if 0.65 <= aspect <= 1.5:
                peri = cv2.arcLength(c, True)
                circ = 4.0 * math.pi * area / max(1.0, peri * peri)
                if circ >= 0.78:
                    roi_mask = np.zeros((h_img, w_img), dtype=np.uint8)
                    cv2.drawContours(roi_mask, [c], -1, 255, -1)
                    mean_bgr = cv2.mean(img, mask=roi_mask)[:3]
                    r, g, b = int(mean_bgr[2]), int(mean_bgr[1]), int(mean_bgr[0])
                    dot_cands.append({
                        "cx": round(x + w / 2.0, 1),
                        "cy": round(y + h / 2.0, 1),
                        "bbox_px": [int(x), int(y), int(x + w), int(y + h)],
                        "bbox_normalized": [
                            round(y / h_img * 1000.0, 1),
                            round(x / w_img * 1000.0, 1),
                            round((y + h) / h_img * 1000.0, 1),
                            round((x + w) / w_img * 1000.0, 1),
                        ],
                        "circularity": round(circ, 3),
                        "color": _classify_rgb_color(r, g, b),
                        "confidence": "high",
                    })

    # Keep only vertically aligned clusters of >= 2 dots (rejects isolated photo speckles)
    clusters: list[list[dict[str, Any]]] = []
    for d in sorted(dot_cands, key=lambda item: item["cx"]):
        if not clusters or abs(d["cx"] - clusters[-1][0]["cx"]) > 6.0:
            clusters.append([d])
        else:
            clusters[-1].append(d)

    aligned_bullets = [
        b
        for cl in clusters
        if len(cl) >= 2
        for b in sorted(cl, key=lambda item: item["cy"])
    ]
    return {
        "polygonal_banners": sorted(banners, key=lambda b: (b["bbox_px"][1], b["bbox_px"][0])),
        "bullet_markers": aligned_bullets,
    }


def _detect_icons_in_leaf_boxes(
    img,
    hsv,
    elements: list[dict[str, Any]],
    ocr_items: list[dict],
    h_img: int,
    w_img: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Detect compact colored icon/badge regions inside leaf text boxes."""
    import cv2
    import numpy as np

    icon_elements: list[dict[str, Any]] = []
    icon_rels: list[dict[str, Any]] = []
    next_idx = len(elements) + 1

    leaf_boxes = [
        e for e in elements
        if e["element_type"] in ("text_box", "section_container")
        and e.get("width_px", 0) >= 110
        and e.get("height_px", 0) >= 35
        and e.get("width_px", 0) < 0.55 * w_img
        and e.get("height_px", 0) < 0.30 * h_img
        and (e.get("visual_properties") or {}).get("background_color") in ("white", "light_gray", "none", "other")
    ]

    for box in leaf_boxes:
        bx0, by0, bx1, by1 = [int(round(v)) for v in box["bbox_px"]]
        bx0c, by0c = max(0, bx0 + 2), max(0, by0 + 2)
        bx1c, by1c = min(w_img, bx1 - 2), min(h_img, by1 - 2)
        if bx1c - bx0c < 40 or by1c - by0c < 25:
            continue

        roi_hsv = hsv[by0c:by1c, bx0c:bx1c]
        sat = cv2.inRange(roi_hsv, np.array([0, 35, 40]), np.array([180, 255, 255]))
        sat_closed = cv2.morphologyEx(sat, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
        cnts, _ = cv2.findContours(sat_closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        box_area = max(1.0, (bx1c - bx0c) * (by1c - by0c))
        detected: list[dict[str, Any]] = []
        for cnt in cnts:
            ix, iy, iw, ih = cv2.boundingRect(cnt)
            if not (22 <= iw <= 125 and 22 <= ih <= 125):
                continue
            aspect = iw / max(1.0, ih)
            if not (0.50 <= aspect <= 1.90):
                continue
            if iw * ih < 500 or (iw * ih) > 0.45 * box_area:
                continue

            ax0, ay0 = bx0c + ix, by0c + iy
            ax1, ay1 = ax0 + iw, ay0 + ih
            roi_bgr = img[ay0:ay1, ax0:ax1]
            mask_ic = sat[iy : iy + ih, ix : ix + iw]
            mean_bgr = cv2.mean(roi_bgr, mask=mask_ic)[:3]
            r, g, b = int(mean_bgr[2]), int(mean_bgr[1]), int(mean_bgr[0])
            color_family = _classify_rgb_color(r, g, b)

            cnt_area = cv2.contourArea(cnt)
            fill_ratio = cnt_area / max(1.0, iw * ih)
            shape_hint = "square_badge" if fill_ratio >= 0.72 else "circular_or_cogwheel_badge"

            ic_texts = []
            for it in (ocr_items or []):
                icx = (float(it["x0"]) + float(it["x1"])) / 2.0
                icy = (float(it["y0"]) + float(it["y1"])) / 2.0
                if ax0 - 4 <= icx <= ax1 + 4 and ay0 - 4 <= icy <= ay1 + 4:
                    t = str(it.get("text") or "").strip()
                    if t:
                        ic_texts.append(t)

            desc = f"{color_family.replace('_', ' ')} {shape_hint.replace('_', ' ')}"
            detected.append({
                "ax0": ax0,
                "ay0": ay0,
                "ax1": ax1,
                "ay1": ay1,
                "iw": iw,
                "ih": ih,
                "rgb": [r, g, b],
                "color_family": color_family,
                "shape_hint": shape_hint,
                "desc": desc,
                "exact_text": " ".join(ic_texts) if ic_texts else None,
            })

        detected.sort(key=lambda d: (d["ax0"], d["ay0"]))
        for order_idx, d in enumerate(detected, 1):
            eid = f"el_{next_idx:02d}"
            next_idx += 1
            cx_norm = ((d["ax0"] + d["ax1"]) / 2.0) / w_img
            cy_norm = ((d["ay0"] + d["ay1"]) / 2.0) / h_img
            el = {
                "element_id": eid,
                "element_type": "icon_or_decoration",
                "reading_order": next_idx - 1,
                "exact_text": d["exact_text"],
                "description_or_label": d["desc"],
                "bbox_px": [float(d["ax0"]), float(d["ay0"]), float(d["ax1"]), float(d["ay1"])],
                "bbox_normalized": [
                    round(d["ay0"] / h_img * 1000, 1),
                    round(d["ax0"] / w_img * 1000, 1),
                    round(d["ay1"] / h_img * 1000, 1),
                    round(d["ax1"] / w_img * 1000, 1),
                ],
                "width_px": float(d["iw"]),
                "height_px": float(d["ih"]),
                "cx_norm": round(cx_norm, 4),
                "cy_norm": round(cy_norm, 4),
                "container_id": box["element_id"],
                "spatial_relationship": f"Inside {box['element_id']} (icon {order_idx} of {len(detected)})",
                "visual_properties": {
                    "color_family": d["color_family"],
                    "dominant_rgb": d["rgb"],
                    "shape_hint": d["shape_hint"],
                    "icon_order_in_box": order_idx,
                },
                "confidence": "high",
            }
            icon_elements.append(el)
            icon_rels.append({
                "connector_id": None,
                "source_id": eid,
                "target_id": box["element_id"],
                "relationship_type": "belongs_to_panel",
                "direction": "source_to_target",
                "evidence": f"Icon {eid} ({d['desc']}) is spatially contained inside {box['element_id']}",
                "confidence": "high",
                "uncertainty": None,
            })

    return icon_elements, icon_rels


_TIMELINE_PERIOD_RE = re.compile(
    r"^(?:"
    # English months (full + short)
    r"January|February|March|April|May|June|July|August|September|October|November|December"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
    # French months
    r"|Janvier|F[ée]vrier|Mars|Avril|Mai|Juin|Juillet|Ao[ûu]t|Septembre|Octobre|Novembre|D[ée]cembre"
    r"|Janv|F[ée]v|Avr|Juil|D[ée]c"
    # German months
    r"|Januar|Februar|M[äa]rz|Juni|Juli|Oktober|Dezember|M[äa]r|Okt|Dez"
    # Spanish months
    r"|Enero|Febrero|Marzo|Abril|Mayo|Junio|Julio|Agosto|Septiembre|Octubre|Noviembre|Diciembre|Ene|Ago|Dic"
    # Quarters, financial years, calendar years, sequences, and explicit dates
    r"|Q[1-4](?:\s*(?:FY\s*)?\d{2,4})?|\d{4}\s*Q[1-4]"
    r"|FY\s*\d{2,4}(?:[-–/]\d{2,4})?"
    r"|\d{4}(?:[-–/]\d{2,4})?"
    r"|(?:Phase|Stage|Step|Year|Sprint|Milestone)\s+\d+"
    r"|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}"
    r")(?:\s+\d{4})?$",
    re.IGNORECASE,
)


def _extract_timeline_structure(
    gray,
    elements: list[dict[str, Any]],
    page_refs: dict[str, Any] | None,
    h_img: int,
    w_img: int,
) -> dict[str, Any] | None:
    """Generically recover hierarchical structure for central-spine timeline infographics."""
    import cv2
    import numpy as np

    period_candidates = [
        e for e in elements
        if e["element_type"] in ("text_box", "section_banner")
        and e.get("exact_text")
        and _TIMELINE_PERIOD_RE.match(str(e["exact_text"]).strip())
        and (e.get("visual_properties") or {}).get("background_color") not in ("white", "none", None)
    ]
    if len(period_candidates) < 3:
        return None

    cxs = sorted((e["bbox_px"][0] + e["bbox_px"][2]) / 2.0 for e in period_candidates)
    spine_x = cxs[len(cxs) // 2]
    period_markers = [
        e for e in period_candidates
        if abs(((e["bbox_px"][0] + e["bbox_px"][2]) / 2.0) - spine_x) <= 45.0
    ]
    if len(period_markers) < 3:
        return None
    period_markers.sort(key=lambda e: e["bbox_px"][1])
    marker_ids = {m["element_id"] for m in period_markers}

    heading_el = next(
        (e for e in elements if e["element_type"] == "heading" or (
            e["element_type"] == "text_box"
            and e["bbox_px"][3] < period_markers[0]["bbox_px"][1]
            and e.get("exact_text")
        )),
        None,
    )
    excluded_ids = set(marker_ids)
    if heading_el is not None:
        excluded_ids.add(heading_el["element_id"])

    event_boxes = [
        e for e in elements
        if e["element_type"] in ("text_box", "section_container")
        and e["element_id"] not in excluded_ids
        and e["bbox_px"][3] >= period_markers[0]["bbox_px"][1]
        and e.get("width_px", 0) >= 110
        and e.get("height_px", 0) >= 35
        and e.get("width_px", 0) < 0.55 * w_img
        and e.get("height_px", 0) < 0.30 * h_img
        and e.get("exact_text")
    ]
    if not event_boxes:
        return None

    line_mask = (gray < 155).astype(np.uint8) * 255
    for e in period_markers + event_boxes:
        x0, y0, x1, y1 = [int(round(v)) for v in e["bbox_px"]]
        cv2.rectangle(line_mask, (max(0, x0 - 1), max(0, y0 - 1)), (min(w_img - 1, x1 + 1), min(h_img - 1, y1 + 1)), 0, -1)

    h_lines = cv2.morphologyEx(line_mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (35, 1)))
    h_cnts, _ = cv2.findContours(h_lines, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    min_y = period_markers[0]["bbox_px"][1] - 60
    max_y = max(e["bbox_px"][3] for e in event_boxes) + 40

    spine_connectors: list[dict[str, Any]] = []
    for cnt in h_cnts:
        x, y, w, h = cv2.boundingRect(cnt)
        yc = y + h / 2.0
        if not (min_y <= yc <= max_y and w >= 35 and h <= 16):
            continue
        touches_spine_right = abs(x - spine_x) <= 35 and (x + w) > spine_x + 35
        touches_spine_left = abs((x + w) - spine_x) <= 35 and x < spine_x - 35
        if not (touches_spine_left or touches_spine_right):
            continue
        side = "left" if touches_spine_left else "right"
        spine_connectors.append({
            "y_px": round(yc, 1),
            "x0_px": float(x),
            "x1_px": float(x + w),
            "bbox_px": [float(x), float(y), float(x + w), float(y + h)],
            "bbox_normalized": [
                round(y / h_img * 1000, 1),
                round(x / w_img * 1000, 1),
                round((y + h) / h_img * 1000, 1),
                round((x + w) / w_img * 1000, 1),
            ],
            "side": side,
            "connection_point_px": [round(spine_x, 1), round(yc, 1)],
            "used": False,
        })
    spine_connectors.sort(key=lambda c: c["y_px"])

    icons_by_box: dict[str, list[dict[str, Any]]] = {}
    for e in elements:
        if e["element_type"] == "icon_or_decoration" and e.get("container_id"):
            icons_by_box.setdefault(e["container_id"], []).append(e)
    for ic_list in icons_by_box.values():
        ic_list.sort(key=lambda ic: (ic["bbox_px"][0], ic["bbox_px"][1]))

    event_records: list[dict[str, Any]] = []
    for eb in sorted(event_boxes, key=lambda b: (b["bbox_px"][1], b["bbox_px"][0])):
        bx0, by0, bx1, by1 = eb["bbox_px"]
        bcx = (bx0 + bx1) / 2.0
        bcy = (by0 + by1) / 2.0
        side = "left" if bcx < spine_x else "right"

        best_conn = None
        best_score = 99999.0
        for sc in spine_connectors:
            if sc["used"] or sc["side"] != side:
                continue
            cy = sc["y_px"]
            if by0 - 15 <= cy <= by1 + 15:
                dist_x = abs(sc["x1_px"] - bx0) if side == "left" else abs(sc["x0_px"] - bx1)
                dist_y = abs(cy - bcy) * 0.25
                score = dist_x + dist_y
                if score < best_score:
                    best_score = score
                    best_conn = sc
        if best_conn is not None:
            best_conn["used"] = True

        ref_y = best_conn["y_px"] if best_conn is not None else bcy

        assigned_idx = 0
        uncertainty = None
        confidence = "high"

        for idx, pm in enumerate(period_markers):
            if pm["bbox_px"][1] <= ref_y:
                assigned_idx = idx

        if assigned_idx + 1 < len(period_markers):
            cur_y1 = period_markers[assigned_idx]["bbox_px"][3]
            nxt = period_markers[assigned_idx + 1]
            ny0, ny1 = nxt["bbox_px"][1], nxt["bbox_px"][3]
            if by0 > cur_y1 and by1 > ny0 + 12 and by0 < ny1:
                if bcy >= ny0:
                    assigned_idx = assigned_idx + 1
                else:
                    if (ny0 - ref_y) < (ref_y - cur_y1):
                        assigned_idx = assigned_idx + 1
                    confidence = "uncertain"
                    uncertainty = (
                        f"Connector y={ref_y} and box center y={round(bcy, 1)} lie above "
                        f"'{nxt['exact_text']}' marker top y={ny0}, while box bottom y={by1} overlaps it."
                    )

        pm = period_markers[assigned_idx]
        ev_icons = icons_by_box.get(eb["element_id"], [])
        event_records.append({
            "_period_idx": assigned_idx,
            "_sort_y": ref_y,
            "source_element_id": eb["element_id"],
            "position": side,
            "text": eb["exact_text"],
            "bbox_px": eb["bbox_px"],
            "bbox_normalized": eb["bbox_normalized"],
            "icons": [
                {
                    "icon_id": ic["element_id"],
                    "description": ic["description_or_label"],
                    "exact_text": ic.get("exact_text"),
                    "color_family": (ic.get("visual_properties") or {}).get("color_family"),
                    "bbox_px": ic["bbox_px"],
                    "bbox_normalized": ic["bbox_normalized"],
                }
                for ic in ev_icons
            ],
            "connector": (
                {
                    "side": best_conn["side"],
                    "bbox_px": best_conn["bbox_px"],
                    "bbox_normalized": best_conn["bbox_normalized"],
                    "connection_point_px": best_conn["connection_point_px"],
                    "connected_to_timeline": True,
                }
                if best_conn is not None
                else {"side": side, "connected_to_timeline": False}
            ),
            "relationships": {
                "belongs_to_period": pm["exact_text"],
                "connected_to_timeline": best_conn is not None,
            },
            "confidence": confidence,
            "uncertainty": uncertainty,
        })

    timeline_groups: list[dict[str, Any]] = []
    for p_idx, pm in enumerate(period_markers):
        p_label = str(pm["exact_text"]).strip()
        p_slug = re.sub(r"[^a-z0-9]+", "_", p_label.lower()).strip("_")
        p_events = [ev for ev in event_records if ev["_period_idx"] == p_idx]
        p_events.sort(key=lambda ev: (ev["_sort_y"], 0 if ev["position"] == "left" else 1))
        cleaned_events = []
        for v_ord, ev in enumerate(p_events, 1):
            ev_copy = {k: v for k, v in ev.items() if not k.startswith("_")}
            ev_copy["event_id"] = f"{p_slug}_{v_ord:02d}"
            ev_copy["vertical_order"] = v_ord
            cleaned_events.append(ev_copy)
        timeline_groups.append({
            "period": p_label,
            "period_order": p_idx + 1,
            "marker_element_id": pm["element_id"],
            "marker_bbox_px": pm["bbox_px"],
            "marker_bbox_normalized": pm["bbox_normalized"],
            "events": cleaned_events,
        })

    title_text = heading_el["exact_text"] if heading_el else None
    period_match = re.search(r"\b(\d{4}[-–/]\d{2,4})\b", title_text or "")
    reporting_period = period_match.group(1) if period_match else None

    badge_el = next((e for e in elements if e["element_type"] == "page_number_badge"), None)
    footer_el = next((e for e in elements if e["element_type"] == "page_footer"), None)

    return {
        "type": "timeline_infographic",
        "coordinate_system": "rendered_page_pixels",
        "image_dimensions_px": {"width": w_img, "height": h_img},
        "document_level": {
            "title": title_text,
            "title_bbox_px": heading_el["bbox_px"] if heading_el else None,
            "title_bbox_normalized": heading_el["bbox_normalized"] if heading_el else None,
            "reporting_period": reporting_period,
            "pdf_page_number": page_refs.get("pdf_page_position") if page_refs else None,
            "printed_page_number": page_refs.get("printed_page_number_int") if page_refs else None,
        },
        "central_spine": {
            "spine_x_px": round(spine_x, 1),
            "y_range_px": [
                round(period_markers[0]["bbox_px"][1], 1),
                round(max(e["bbox_px"][3] for e in event_boxes), 1),
            ],
        },
        "timeline": timeline_groups,
        "footer": {
            "printed_page_number": page_refs.get("printed_page_number_int") if page_refs else (
                badge_el["exact_text"] if badge_el else None
            ),
            "document_title": footer_el["exact_text"] if footer_el else None,
            "page_number_bbox_px": badge_el["bbox_px"] if badge_el else None,
            "footer_text_bbox_px": footer_el["bbox_px"] if footer_el else None,
        },
    }
