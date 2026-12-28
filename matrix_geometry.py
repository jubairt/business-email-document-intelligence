"""Geometric matrix boundary detection and pixel-to-year coordinate mapping.

Uses OpenCV connected-component / colour-segmentation and gridline detection
to measure exact coloured bar boundaries in upright matrix images and map them
to year columns without relying on LLM spatial guesses or fixed resolutions.
"""

from pathlib import Path
import re
import tempfile
import cv2
import numpy as np


def _group_line_indices(indices, max_gap=3):
    """Group adjacent 1D line pixel indices into line center coordinates."""
    groups = []
    for idx in indices:
        val = int(idx)
        if not groups or val - groups[-1][-1] > max_gap:
            groups.append([val])
        else:
            groups[-1].append(val)
    return [round(sum(g) / len(g), 1) for g in groups]


def detect_matrix_grid(gray_img):
    """Detect horizontal row boundaries and vertical column boundaries in an upright matrix image."""
    h, w = gray_img.shape[:2]
    dark = gray_img < 175

    # Horizontal gridlines spanning at least 40% of the table width
    h_frac = dark[:, int(0.08 * w):int(0.92 * w)].mean(axis=1)
    h_centers = _group_line_indices(np.where(h_frac > 0.40)[0])

    # Measure vertical gridlines strictly over the detected table y-span when available
    if len(h_centers) >= 2:
        y_top = max(0, int(h_centers[0]))
        y_bot = min(h, int(h_centers[-1]))
        # Use upper-to-mid 70% of the table so legend rows below do not dilute vertical lines
        y_v1 = min(h, y_top + max(20, int(0.70 * (y_bot - y_top))))
        v_roi = dark[y_top:y_v1, :]
    else:
        v_roi = dark[int(0.15 * h):int(0.70 * h), :]

    v_frac = v_roi.mean(axis=0)
    v_centers = _group_line_indices(np.where(v_frac > 0.42)[0])

    return h_centers, v_centers


def detect_legend_swatches(bgr_img, hsv_img, y_min, y_max, x_min=0):
    """Detect coloured legend swatches via connected components (resolution-aware)."""
    h, w = bgr_img.shape[:2]
    if y_max <= y_min:
        return []
    roi_hsv = hsv_img[y_min:y_max, x_min:]
    roi_bgr = bgr_img[y_min:y_max, x_min:]
    mask = (roi_hsv[:, :, 1] > 25) & (roi_hsv[:, :, 2] > 100)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))

    min_area = max(180, int(0.00025 * w * h))
    min_bw = max(8, int(0.006 * w))
    min_bh = max(6, int(0.005 * h))

    swatches = []
    for lbl in range(1, num_labels):
        x, y, bw, bh, area = stats[lbl]
        if area < min_area or bw < min_bw or bh < min_bh:
            continue
        comp_mask = labels == lbl
        med_bgr = np.median(roi_bgr[comp_mask], axis=0).astype(float)
        med_hsv = np.median(roi_hsv[comp_mask], axis=0).astype(float)
        swatches.append({
            "bbox": [int(x + x_min), int(y + y_min), int(x + x_min + bw), int(y + y_min + bh)],
            "area": int(area),
            "median_bgr": med_bgr.tolist(),
            "median_hsv": med_hsv.tolist(),
        })
    swatches.sort(key=lambda s: (s["bbox"][1] // max(15, int(0.015 * h)), s["bbox"][0]))
    return swatches


def match_colour_to_legend(med_bgr, legend_swatches, max_bgr_dist=65.0):
    """Match a bar's median BGR colour to the closest legend swatch within tolerance."""
    if not legend_swatches:
        return None, 999.0
    vec = np.array(med_bgr, dtype=float)
    best_swatch = None
    best_dist = 999.0
    for sw in legend_swatches:
        dist = float(np.linalg.norm(vec - np.array(sw["median_bgr"], dtype=float)))
        if dist < best_dist:
            best_dist = dist
            best_swatch = sw
    if best_dist > max_bgr_dist:
        return None, round(best_dist, 2)
    return best_swatch, round(best_dist, 2)


def build_year_columns(v_centers, year_headers, x_grid_start):
    """Map detected vertical gridlines starting at x_grid_start to year column intervals.

    Handles both uniform and non-uniform column widths (e.g. wide trailing columns)
    and subdivides occluded narrow-column gaps when an internal gridline was hidden by a bar.
    """
    grid_xs = [x for x in v_centers if x >= x_grid_start - 2.0]
    if len(grid_xs) < 2 or not year_headers:
        return [], "insufficient_gridlines"

    raw_widths = [grid_xs[i + 1] - grid_xs[i] for i in range(len(grid_xs) - 1)]
    std_w = float(np.median(raw_widths))

    cols = []
    method = "exact_gridline"
    if len(grid_xs) - 1 == len(year_headers):
        for i, yr in enumerate(year_headers):
            cols.append({"year": str(yr), "x0": grid_xs[i], "x1": grid_xs[i + 1]})
        return cols, method

    # Align trailing wide columns (>= 1.6 * std_w) with trailing year headers when present
    n_tail_wide = 0
    for rw in reversed(raw_widths):
        if rw >= 1.6 * std_w:
            n_tail_wide += 1
        else:
            break

    if n_tail_wide > 0 and len(year_headers) > len(grid_xs) - 1:
        n_narrow = (len(grid_xs) - 1) - n_tail_wide
        for i in range(max(0, n_narrow)):
            cols.append({"year": str(year_headers[i]), "x0": grid_xs[i], "x1": grid_xs[i + 1]})
        for j in range(n_tail_wide):
            g_idx = n_narrow + j
            h_idx = len(year_headers) - n_tail_wide + j
            cols.append({"year": str(year_headers[h_idx]), "x0": grid_xs[g_idx], "x1": grid_xs[g_idx + 1]})
        return cols, "exact_gridline_with_wide_tail"

    # Subdivide occluded narrow gaps earlier in the grid if needed
    expanded_xs = [grid_xs[0]]
    needed_cols = len(year_headers)
    for i in range(len(grid_xs) - 1):
        rw = grid_xs[i + 1] - grid_xs[i]
        is_tail_wide = i >= len(grid_xs) - 3 and rw >= 1.6 * std_w
        if not is_tail_wide and rw >= 1.75 * std_w and (len(expanded_xs) - 1 + (len(grid_xs) - 1 - i)) < needed_cols:
            n_sub = max(2, int(round(rw / std_w)))
            step = rw / n_sub
            for k in range(1, n_sub):
                expanded_xs.append(round(grid_xs[i] + k * step, 1))
            method = "gridline_plus_subdivision"
        expanded_xs.append(grid_xs[i + 1])

    n_map = min(len(expanded_xs) - 1, len(year_headers))
    for i in range(n_map):
        cols.append({"year": str(year_headers[i]), "x0": expanded_xs[i], "x1": expanded_xs[i + 1]})
    return cols, method


def build_year_columns_from_header_boxes(header_boxes):
    """Build column intervals from OCR/text header bounding boxes when vertical gridlines are absent."""
    cleaned = []
    for hb in header_boxes or []:
        lbl = str(hb.get("label") or hb.get("text") or "").strip()
        if not lbl:
            continue
        if "x0" in hb and "x1" in hb:
            cx = 0.5 * (float(hb["x0"]) + float(hb["x1"]))
        elif "bbox" in hb and len(hb["bbox"]) == 4:
            cx = 0.5 * (float(hb["bbox"][0]) + float(hb["bbox"][2]))
        else:
            continue
        cleaned.append((cx, lbl))
    cleaned.sort(key=lambda t: t[0])
    if len(cleaned) < 2:
        return [], "insufficient_header_boxes"

    cols = []
    for i, (cx, lbl) in enumerate(cleaned):
        if i == 0:
            x0 = cx - 0.5 * (cleaned[1][0] - cx)
        else:
            x0 = 0.5 * (cleaned[i - 1][0] + cx)
        if i == len(cleaned) - 1:
            x1 = cx + 0.5 * (cx - cleaned[i - 1][0])
        else:
            x1 = 0.5 * (cx + cleaned[i + 1][0])
        cols.append({"year": lbl, "x0": round(x0, 1), "x1": round(x1, 1)})
    return cols, "ocr_header_alignment"


def detect_row_bands_from_colour(hsv_img, x0_int, x1_int):
    """Fallback row-band detector via horizontal HSV colour projection when horizontal gridlines are absent."""
    h = hsv_img.shape[0]
    roi = hsv_img[:, x0_int:x1_int]
    if roi.size == 0:
        return []
    mask = (roi[:, :, 1] > 25) & (roi[:, :, 2] > 100)
    row_frac = mask.mean(axis=1)
    active_ys = np.where(row_frac > 0.04)[0]
    groups = []
    for y in active_ys:
        yv = int(y)
        if not groups or yv - groups[-1][-1] > 4:
            groups.append([yv])
        else:
            groups[-1].append(yv)
    min_h = max(10, int(0.012 * h))
    return [(g[0], g[-1]) for g in groups if (g[-1] - g[0] + 1) >= min_h]


def map_px_span_to_years(x_start, x_end, year_cols, snap_tol_px=8.0):
    """Convert pixel [x_start, x_end] into (start_year, end_year, verification_status, confidence)."""
    if not year_cols:
        return None, None, "UNRESOLVED", "low"

    start_col = None
    for c in year_cols:
        if abs(x_start - c["x0"]) <= snap_tol_px or (c["x0"] <= x_start <= c["x1"]):
            start_col = c
            break

    end_col = None
    exact_end = False
    for c in year_cols:
        if abs(x_end - c["x1"]) <= snap_tol_px:
            end_col = c
            exact_end = True
            break
        if c["x0"] < x_end < c["x1"]:
            end_col = c
            exact_end = (c["x1"] - x_end) <= snap_tol_px
            break

    if start_col is None or end_col is None:
        return None, None, "UNRESOLVED", "low"

    if exact_end:
        return start_col["year"], end_col["year"], "GEOMETRICALLY_VERIFIED", "high"
    return start_col["year"], end_col["year"], "MODEL_ASSISTED", "medium"


def _split_run_by_colour(run_xs, strip_bgr, col_mask, x0_int, min_seg_px, colour_jump_thresh=45.0):
    """Split a contiguous horizontal coloured run into sub-segments when colour changes sharply."""
    if len(run_xs) < min_seg_px:
        return []
    segments = []
    cur_xs = [run_xs[0]]
    c0 = run_xs[0] - x0_int
    seg_bgr = np.median(strip_bgr[col_mask[:, c0], c0], axis=0).astype(float)
    diff_streak = 0

    for idx_in_run, x_abs in enumerate(run_xs[1:], 1):
        cx = x_abs - x0_int
        px_col = strip_bgr[col_mask[:, cx], cx]
        if len(px_col) == 0 or col_mask[:, cx].mean() < 0.40:
            cur_xs.append(x_abs)
            continue
        col_med = np.median(px_col, axis=0).astype(float)
        if float(np.linalg.norm(col_med - seg_bgr)) > colour_jump_thresh:
            diff_streak += 1
            if diff_streak >= 3 and len(cur_xs) >= min_seg_px:
                split_pt = max(1, len(cur_xs) - (diff_streak - 1))
                segments.append(cur_xs[:split_pt])
                cur_xs = cur_xs[split_pt:] + [x_abs]
                seg_bgr = col_med
                diff_streak = 0
                continue
        else:
            diff_streak = 0
            if len(cur_xs) <= 8:
                seg_bgr = 0.8 * seg_bgr + 0.2 * col_med
        cur_xs.append(x_abs)
    if len(cur_xs) >= min_seg_px:
        segments.append(cur_xs)
    return segments


def analyze_matrix_image(image_path, year_headers, row_labels=None, legend_labels=None, header_boxes=None):
    """Detect gridlines, legend swatches, and coloured bars from an upright matrix image."""
    img_path = Path(image_path)
    bgr = cv2.imread(str(img_path))
    if bgr is None:
        return {"status": "ERROR", "error": f"Could not load image: {img_path}"}

    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    snap_tol_px = max(6.0, 0.004 * w)
    min_bar_px = max(10, int(0.006 * w))

    h_centers, v_centers = detect_matrix_grid(gray)

    # Find the start of the longest run of consecutive similar-width columns (the year grid)
    x_grid_start = None
    col_widths = [v_centers[i + 1] - v_centers[i] for i in range(len(v_centers) - 1)]
    best_run_len = 0
    best_start_idx = None
    i = 0
    while i < len(col_widths) - 1:
        w_base = col_widths[i]
        if w_base < max(12.0, 0.012 * w) or w_base > 0.15 * w:
            i += 1
            continue
        j = i + 1
        while j < len(col_widths):
            wj = col_widths[j]
            ratio = max(w_base, wj) / max(1.0, min(w_base, wj))
            if ratio <= 1.55 and wj <= 0.15 * w:
                j += 1
            else:
                break
        run_len = j - i
        if run_len >= 2 and run_len > best_run_len:
            best_run_len = run_len
            best_start_idx = i
        i = max(i + 1, j)
    if best_start_idx is not None:
        x_grid_start = v_centers[best_start_idx]
        # Recover faint leftmost grid border (1 col width left of best_start_idx) if bars start there or year_headers need 1 more col
        if best_start_idx > 0 and year_headers:
            med_cw = float(np.median(col_widths[best_start_idx:best_start_idx + best_run_len]))
            x_cand = x_grid_start - med_cw
            if x_cand > v_centers[best_start_idx - 1]:
                xc_int = int(round(x_cand))
                roi_v = (gray[int(0.15 * h):int(0.70 * h), max(0, xc_int - 3):min(w, xc_int + 4)] < 175)
                has_faint_line = roi_v.size > 0 and float(roi_v.mean(axis=0).max()) > 0.15
                has_left_bar = False
                if not has_faint_line:
                    strip_l = bgr[int(0.20 * h):int(0.65 * h), max(0, xc_int + 2):min(w, int(round(x_grid_start)) - 2)]
                    if strip_l.size > 0:
                        ch_l = strip_l.max(axis=2).astype(int) - strip_l.min(axis=2).astype(int)
                        has_left_bar = float((ch_l > 14).mean()) > 0.05
                if (has_faint_line or has_left_bar) and len(v_centers[best_start_idx:]) <= len(year_headers):
                    v_centers = sorted(list(v_centers) + [round(x_cand, 1)])
                    x_grid_start = round(x_cand, 1)
    elif len(v_centers) >= 2:
        x_grid_start = v_centers[1] if len(v_centers) > 2 else v_centers[0]

    year_cols, mapping_method = build_year_columns(v_centers, year_headers or [], x_grid_start or 0.0)
    if not year_cols and header_boxes:
        year_cols, mapping_method = build_year_columns_from_header_boxes(header_boxes)
        if year_cols:
            x_grid_start = year_cols[0]["x0"]
    x_grid_end = year_cols[-1]["x1"] if year_cols else (v_centers[-1] if v_centers else float(w))

    # Identify uniform data row bands (resolution-aware), falling back to colour projection if gridlines are absent
    raw_dys = [h_centers[i + 1] - h_centers[i] for i in range(len(h_centers) - 1)]
    plausible_dys = [dy for dy in raw_dys if max(14.0, 0.012 * h) <= dy <= max(90.0, 0.14 * h)]
    med_dy = float(np.median(plausible_dys)) if plausible_dys else 40.0
    cand_bands = [
        (int(h_centers[i]), int(h_centers[i + 1]))
        for i, dy in enumerate(raw_dys)
        if 0.78 * med_dy <= dy <= 1.25 * med_dy
    ]
    if header_boxes:
        hdr_bot = max(float(hb[3]) for hb in header_boxes if len(hb) >= 4)
        filtered_bands = [(y0, y1) for y0, y1 in cand_bands if y0 >= hdr_bot - 5]
        if filtered_bands:
            cand_bands = filtered_bands
    if not cand_bands:
        cand_bands = detect_row_bands_from_colour(hsv, int(x_grid_start or 0), int(min(w, x_grid_end)))

    # Separate legend bands (only when a band contains >= 2 small non-bar legend swatches, or exceeds row_labels)
    row_bands = []
    legend_y_start = None
    x0_int = int(x_grid_start or 0)
    x1_int = int(min(w, x_grid_end))
    med_cw = float(np.median([c["x1"] - c["x0"] for c in year_cols])) if year_cols else 60.0
    for y0, y1 in cand_bands:
        if row_labels is not None and len(row_bands) >= len(row_labels):
            if legend_y_start is None:
                legend_y_start = y0
            continue
        if row_bands and (row_labels is None or len(cand_bands) > len(row_labels)):
            band_sw = detect_legend_swatches(bgr, hsv, y0, y1, x0_int)
            small_sw = [s for s in band_sw if (s["bbox"][2] - s["bbox"][0]) <= 0.65 * med_cw]
            if len(small_sw) >= 2:
                if legend_y_start is None:
                    legend_y_start = y0
                continue
        if legend_y_start is not None:
            continue
        row_bands.append((y0, y1))

    # Search below data rows first; if fewer than 2 swatches found, also search above table
    leg_y_min = legend_y_start if legend_y_start is not None else (row_bands[-1][1] if row_bands else int(0.55 * h))
    leg_y_max = min(h, leg_y_min + max(120, int(0.13 * h)))
    swatches = detect_legend_swatches(bgr, hsv, leg_y_min, leg_y_max, x0_int)
    if len(swatches) < 2 and row_bands and row_bands[0][0] > 20:
        above_swatches = detect_legend_swatches(bgr, hsv, 0, row_bands[0][0], 0)
        if len(above_swatches) > len(swatches):
            swatches = above_swatches

    if legend_labels and len(swatches) == len(legend_labels):
        for sw, lbl in zip(swatches, legend_labels):
            sw["legend_category"] = lbl

    bars = []
    for r_idx, (y0, y1) in enumerate(row_bands):
        if row_labels is not None and r_idx >= len(row_labels):
            break
        y_pad = max(3, int(0.08 * (y1 - y0)))
        y_pad0, y_pad1 = y0 + y_pad, y1 - y_pad
        if y_pad1 <= y_pad0:
            continue
        strip_hsv = hsv[y_pad0:y_pad1, x0_int:x1_int]
        strip_bgr = bgr[y_pad0:y_pad1, x0_int:x1_int]
        chroma = strip_bgr.max(axis=2).astype(int) - strip_bgr.min(axis=2).astype(int)
        col_mask = ((chroma > 14) | (strip_hsv[:, :, 1] > 25)) & (strip_hsv[:, :, 2] > 100)
        col_frac = col_mask.mean(axis=0)
        active = np.where(col_frac > 0.40)[0]
        if len(active) < min_bar_px:
            continue

        # Split contiguous horizontal runs by gaps, then by sharp colour transitions
        gap_runs = []
        for ax in active:
            x_abs = int(ax) + x0_int
            if not gap_runs or x_abs - gap_runs[-1][-1] > 5:
                gap_runs.append([x_abs])
            else:
                gap_runs[-1].append(x_abs)

        final_runs = []
        for gr in gap_runs:
            final_runs.extend(_split_run_by_colour(gr, strip_bgr, col_mask, x0_int, min_bar_px))

        for run_idx, run in enumerate(final_runs):
            bx0, bx1 = run[0], run[-1]
            sub_mask = col_mask[:, (bx0 - x0_int):(bx1 - x0_int + 1)]
            sub_bgr = strip_bgr[:, (bx0 - x0_int):(bx1 - x0_int + 1)]
            med_bgr = np.median(sub_bgr[sub_mask], axis=0).astype(float).tolist()
            matched_sw, colour_dist = match_colour_to_legend(med_bgr, swatches)
            s_yr, e_yr, v_stat, conf = map_px_span_to_years(bx0, bx1, year_cols, snap_tol_px=snap_tol_px)
            if mapping_method == "ocr_header_alignment" and v_stat == "GEOMETRICALLY_VERIFIED":
                v_stat = "MODEL_ASSISTED"
                conf = "medium"
            bars.append({
                "bar_id": f"bar_r{r_idx + 1:02d}_{run_idx + 1}",
                "row_index": r_idx,
                "matrix_row": row_labels[r_idx] if row_labels and r_idx < len(row_labels) else f"Row {r_idx + 1}",
                "legend_category": matched_sw.get("legend_category") if matched_sw else None,
                "observed_bgr": [int(round(v)) for v in med_bgr],
                "colour_distance": colour_dist,
                "bounding_box": [bx0, y0, bx1, y1],
                "start_boundary_px": bx0,
                "end_boundary_px": bx1,
                "start_year": s_yr,
                "end_year": e_yr,
                "coordinate_mapping_method": mapping_method,
                "confidence": conf,
                "verification_status": v_stat if matched_sw else "UNRESOLVED",
            })

    return {
        "status": "OK",
        "image_width": w,
        "image_height": h,
        "x_grid_start": x_grid_start,
        "x_grid_end": x_grid_end,
        "coordinate_mapping_method": mapping_method,
        "year_columns": year_cols,
        "legend_swatches": swatches,
        "bars": bars,
    }


def _score_matrix_orientation(bgr_img):
    """Score an image orientation for upright horizontal-bar matrix layout."""
    if bgr_img is None or bgr_img.size == 0:
        return (0, 0, 0)
    gray = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2HSV)
    h_centers, v_centers = detect_matrix_grid(gray)
    x0 = int(v_centers[0]) if v_centers else int(bgr_img.shape[1] * 0.25)
    x1 = int(v_centers[-1]) if len(v_centers) >= 2 else int(bgr_img.shape[1] * 0.98)
    bands = detect_row_bands_from_colour(hsv, x0, max(x0 + 10, x1)) if x1 > x0 else []
    horiz_bars = 0
    for y0, y1 in bands:
        strip = hsv[y0:y1 + 1, x0:max(x0 + 10, x1)]
        mask = (strip[:, :, 1] >= 45) & (strip[:, :, 2] >= 70)
        xs = np.where(mask.sum(axis=0) >= max(3, int(mask.shape[0] * 0.35)))[0]
        if len(xs) >= max(10, (y1 - y0 + 1) * 1.1):
            horiz_bars += 1
    return (horiz_bars, len(v_centers), len(h_centers))


def ensure_upright_matrix_image(image_path, save_in_place=False):
    """Detect whether a matrix image is rotated 90 degrees and return/save the upright orientation.

    Returns (rotated: bool, rotation_degrees_cw: int).
    """
    bgr = cv2.imread(str(image_path))
    if bgr is None:
        return False, 0

    best_rot = 0
    best_code = None
    best_score = _score_matrix_orientation(bgr)

    # Only consider 90-degree rotations when current orientation shows weak/no horizontal bars
    if best_score[0] < 2:
        for deg_cw, code in ((90, cv2.ROTATE_90_CLOCKWISE), (270, cv2.ROTATE_90_COUNTERCLOCKWISE)):
            rot_img = cv2.rotate(bgr, code)
            sc = _score_matrix_orientation(rot_img)
            # Prefer 90 CW when horizontal bar count is tied; only switch if strictly more bars
            if sc[0] >= 2 and sc[0] > best_score[0]:
                best_score = sc
                best_rot = deg_cw
                best_code = code

    if best_code is not None:
        if save_in_place:
            cv2.imwrite(str(image_path), cv2.rotate(bgr, best_code))
        return True, best_rot
    return False, 0


def refine_matrix_reconstruction(image_path, parsed_result, page_number):
    """Refine a Gemini Vision matrix parsed_result using geometric bar & gridline measurements.

    Preserves Gemini's legend categories and table structure while replacing hallucinated
    or drifted bar boundaries with pixel-measured start/end years and bounding boxes.
    """
    if not isinstance(parsed_result, dict):
        return parsed_result, None

    tables = parsed_result.get("tables") or []
    year_headers = []
    row_labels = []
    if tables:
        hdrs = tables[0].get("headers") or []
        year_headers = [
            re.search(r"(?:19|20)\d{2}", str(h).strip()).group(0)
            for h in hdrs
            if len(str(h).strip()) <= 12
            and "-" not in str(h)
            and re.search(r"(?:19|20)\d{2}", str(h).strip())
        ]
        for row in (tables[0].get("rows") or []):
            if isinstance(row, list) and row:
                row_labels.append(" | ".join(str(c).strip() for c in row[:3] if str(c).strip()))

    els = parsed_result.get("visual_elements") or []
    legend_els = [e for e in els if e.get("element_type") == "legend_item"]
    legend_labels = [str(e.get("exact_text") or "").strip() for e in legend_els]

    geom = analyze_matrix_image(
        image_path,
        year_headers=year_headers,
        row_labels=row_labels or None,
        legend_labels=legend_labels or None,
    )
    if geom.get("status") != "OK" or not geom.get("bars"):
        bgr = cv2.imread(str(image_path))
        if bgr is not None:
            for code in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
                rot_img = cv2.rotate(bgr, code)
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    tmp_path = Path(tf.name)
                try:
                    cv2.imwrite(str(tmp_path), rot_img)
                    rot_geom = analyze_matrix_image(
                        tmp_path,
                        year_headers=year_headers,
                        row_labels=row_labels or None,
                        legend_labels=legend_labels or None,
                    )
                    if rot_geom.get("status") == "OK" and len(rot_geom.get("bars") or []) > len(geom.get("bars") or []):
                        geom = rot_geom
                        break
                finally:
                    tmp_path.unlink(missing_ok=True)
    if geom.get("status") != "OK" or not geom.get("bars"):
        return parsed_result, geom

    leg_id_by_cat = {
        str(e.get("exact_text") or "").strip().lower(): e.get("element_id")
        for e in legend_els
        if e.get("exact_text")
    }

    non_series_els = [e for e in els if e.get("element_type") != "chart_series"]
    other_rels = [r for r in (parsed_result.get("relationships") or []) if r.get("relationship_type") != "legend_to_series"]

    new_series_els = []
    new_l2s_rels = []
    for idx, bar in enumerate(geom["bars"], 1):
        eid = f"el_geom_bar_{idx:02d}"
        cat = bar.get("legend_category") or "Unresolved"
        yr_span = f"{bar['start_year']}-{bar['end_year']}" if bar["start_year"] and bar["end_year"] else "unresolved"
        new_series_els.append({
            "element_id": eid,
            "element_type": "chart_series",
            "reading_order": len(non_series_els) + idx,
            "exact_text": f"{bar['matrix_row']} | {cat}",
            "numerical_value": None,
            "unit_or_currency": None,
            "description_or_label": f"{bar['matrix_row']} | {cat} | BGR={bar['observed_bgr']}",
            "period_or_context": yr_span,
            "spatial_relationship": f"Row {bar['row_index'] + 1} ({bar['coordinate_mapping_method']})",
            "bounding_box": bar["bounding_box"],
            "start_year": bar["start_year"],
            "end_year": bar["end_year"],
            "start_boundary_px": bar["start_boundary_px"],
            "end_boundary_px": bar["end_boundary_px"],
            "coordinate_mapping_method": bar["coordinate_mapping_method"],
            "verification_status": bar["verification_status"],
            "source_page": int(page_number),
            "evidence": (
                f"Geometric bar [{bar['start_boundary_px']}..{bar['end_boundary_px']}]px -> {yr_span} "
                f"({bar['verification_status']}, colour_dist={bar['colour_distance']})"
            ),
            "confidence": bar["confidence"],
            "uncertainty": None if bar["verification_status"] == "GEOMETRICALLY_VERIFIED" else "Boundary or colour ambiguous",
        })
        leg_id = leg_id_by_cat.get(cat.lower())
        if leg_id:
            new_l2s_rels.append({
                "source_id": leg_id,
                "target_id": eid,
                "relationship_type": "legend_to_series",
                "direction": "source_to_target",
                "evidence": f"{bar['matrix_row']} | {cat} | {yr_span} ({bar['verification_status']})",
                "confidence": bar["confidence"],
                "uncertainty": None if bar["verification_status"] == "GEOMETRICALLY_VERIFIED" else "Ambiguous",
            })

    refined = dict(parsed_result)
    refined["visual_elements"] = non_series_els + new_series_els
    refined["relationships"] = other_rels + new_l2s_rels
    refined["matrix_geometry"] = {
        "coordinate_mapping_method": geom["coordinate_mapping_method"],
        "x_grid_start": geom["x_grid_start"],
        "x_grid_end": geom["x_grid_end"],
        "year_columns": geom["year_columns"],
        "bars_detected": len(geom["bars"]),
    }
    return refined, geom


_NUMERIC_CELL_RE = re.compile(r"^-?\(?[\d,]+(?:\.\d+)?\)?$")
_YEAR_4_RE = re.compile(r"^(?:19|20)\d{2}$")
_YEAR_4_INLINE_RE = re.compile(r"\b(?:19|20)\d{2}\b")


def _cluster_line_coords(proj, thresh, min_gap=8):
    idxs = np.where(proj >= thresh)[0]
    if len(idxs) == 0:
        return []
    groups = [[int(idxs[0])]]
    for x in idxs[1:]:
        if int(x) - groups[-1][-1] <= min_gap:
            groups[-1].append(int(x))
        else:
            groups.append([int(x)])
    return [int(np.mean(g)) for g in groups]


def _extract_ocr_boxes_upright(image_path, ocr_engine=None):
    """Run OCR with angle classifier disabled so symmetric digits like (99) are not inverted."""
    eng = ocr_engine
    if eng is None:
        from rapidocr import RapidOCR
        eng = RapidOCR(params={"Global.use_cls": False})
    ores = eng(str(image_path))
    boxes = getattr(ores, "boxes", None)
    txts = getattr(ores, "txts", None)
    if boxes is None or txts is None:
        return []
    out = []
    for b, t in zip(boxes, txts):
        s = str(t or "").strip()
        if not s:
            continue
        xs_b = [float(p[0]) for p in b]
        ys_b = [float(p[1]) for p in b]
        x0, y0, x1, y1 = min(xs_b), min(ys_b), max(xs_b), max(ys_b)
        out.append({
            "x0": x0, "y0": y0, "x1": x1, "y1": y1,
            "cx": (x0 + x1) * 0.5, "cy": (y0 + y1) * 0.5,
            "text": s,
        })
    return out


def reconstruct_collapsed_grid_tables(image_path, ocr_engine=None, page_number=None):
    """Reconstruct structured multi-level tables, totals sections, and timeline metadata from a gridlined image.

    Returns None when the image does not contain a clear multi-column grid table.
    """
    bgr = cv2.imread(str(image_path))
    if bgr is None:
        return None
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    h_img, w_img = gray.shape
    bw = cv2.adaptiveThreshold(~gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -2)

    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(30, w_img // 25), 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(30, h_img // 20)))
    h_lines = cv2.dilate(cv2.erode(bw, h_kernel), h_kernel)
    v_lines = cv2.dilate(cv2.erode(bw, v_kernel), v_kernel)

    ys = _cluster_line_coords(np.sum(h_lines > 0, axis=1), w_img * 0.25)
    xs = _cluster_line_coords(np.sum(v_lines > 0, axis=0), h_img * 0.20)
    if len(ys) < 4 or len(xs) < 3:
        return None

    ocr_boxes = _extract_ocr_boxes_upright(image_path, ocr_engine=ocr_engine)
    if not ocr_boxes:
        return None

    def _has_hline(y_coord, x_left, x_right):
        xl = max(0, int(x_left) + 4)
        xr = min(w_img, int(x_right) - 4)
        if xr <= xl:
            return True
        y0 = max(0, int(y_coord) - 3)
        y1 = min(h_img, int(y_coord) + 4)
        band = h_lines[y0:y1, xl:xr]
        return float(np.mean(np.max(band, axis=0) > 0)) >= 0.45

    def _has_vline(x_coord, y_top, y_bot):
        yt = max(0, int(y_top) + 4)
        yb = min(h_img, int(y_bot) - 4)
        if yb <= yt:
            return True
        x0 = max(0, int(x_coord) - 3)
        x1 = min(w_img, int(x_coord) + 4)
        band = v_lines[yt:yb, x0:x1]
        return float(np.mean(np.max(band, axis=1) > 0)) >= 0.45

    def _cell_text(x_left, x_right, y_top, y_bot):
        hits = [
            b for b in ocr_boxes
            if x_left <= b["cx"] <= x_right and y_top <= b["cy"] <= y_bot
        ]
        hits.sort(key=lambda b: (round(b["cy"] / 10.0), b["cx"]))
        return " ".join(b["text"] for b in hits).strip()

    n_rows = len(ys) - 1
    n_cols = len(xs) - 1

    # Detect first body row: first grid row containing >= 2 numeric non-year values
    # (skip header rows that contain >= 4 consecutive 4-digit year labels)
    body_start_r = None
    for r in range(n_rows):
        row_texts = [_cell_text(xs[c], xs[c + 1], ys[r], ys[r + 1]) for c in range(n_cols)]
        yr_cnt = sum(1 for t in row_texts if t and len(t) <= 10 and _YEAR_4_RE.search(t))
        if yr_cnt >= 4:
            continue
        num_cnt = 0
        for t in row_texts:
            tc = t.replace(" ", "")
            if tc and _NUMERIC_CELL_RE.match(tc) and not _YEAR_4_RE.match(tc):
                num_cnt += 1
        if num_cnt >= 2:
            body_start_r = r
            break
    if body_start_r is None or body_start_r == 0:
        return None

    # Detect rightmost contiguous timeline year columns (>= 4 consecutive 4-digit year headers)
    # Inspect the bottom header row (ys[body_start_r - 1] .. ys[body_start_r]) so spanning top banners don't pollute year text
    timeline_start_c = n_cols
    timeline_years = []
    year_header_boxes = []
    c_probe = n_cols - 1
    rev_years = []
    rev_hboxes = []
    yr_row_top = ys[body_start_r - 1]
    yr_row_bot = ys[body_start_r]
    while c_probe >= 1:
        col_txt = _cell_text(xs[c_probe], xs[c_probe + 1], yr_row_top, yr_row_bot)
        ym = _YEAR_4_INLINE_RE.search(col_txt)
        if ym and len(col_txt) <= 12 and "-" not in col_txt and "–" not in col_txt:
            rev_years.append(ym.group(0))
            rev_hboxes.append((xs[c_probe], yr_row_top, xs[c_probe + 1], yr_row_bot, ym.group(0)))
            c_probe -= 1
        else:
            break
    if len(rev_years) >= 4:
        timeline_years = list(reversed(rev_years))
        year_header_boxes = list(reversed(rev_hboxes))
        timeline_start_c = c_probe + 1

    data_cols = timeline_start_c
    if data_cols < 2:
        return None

    # Extract page/table title if row 0 left columns form a spanning title above sub-headers
    table_title = None
    left_title_cols = 0
    if body_start_r >= 2 and not _has_vline(xs[1], ys[0], ys[1]):
        # Find where the spanning title block ends horizontally
        c_end = 1
        while c_end < data_cols and not _has_vline(xs[c_end], ys[0], ys[1]):
            c_end += 1
        title_cand = _cell_text(xs[0], xs[c_end], ys[0], ys[1])
        if title_cand:
            table_title = title_cand
            left_title_cols = c_end

    # Build multi-level headers for the financial/data columns
    headers = []
    for c in range(data_cols):
        parts = []
        r_start = 1 if (table_title and c < left_title_cols) else 0
        for r in range(r_start, body_start_r):
            c_l, c_r = c, c + 1
            while c_l > 0 and not _has_vline(xs[c_l], ys[r], ys[r + 1]):
                c_l -= 1
            while c_r < data_cols and not _has_vline(xs[c_r], ys[r], ys[r + 1]):
                c_r += 1
            txt = _cell_text(xs[c_l], xs[c_r], ys[r], ys[r + 1])
            if txt and txt not in parts:
                parts.append(txt)
        headers.append(" ".join(parts).strip() or f"Column {c + 1}")

    timeline_group_header = None
    if timeline_years:
        timeline_group_header = _cell_text(xs[timeline_start_c], xs[n_cols], ys[0], ys[1]) or "Timeline"

    # Identify rightmost contiguous numeric value columns (avoiding left ID columns like Article)
    numeric_cols = []
    for c in range(data_cols - 1, 0, -1):
        hits = 0
        for r in range(body_start_r, n_rows):
            t = _cell_text(xs[c], xs[c + 1], ys[r], ys[r + 1]).replace(" ", "")
            if t and _NUMERIC_CELL_RE.match(t):
                hits += 1
        if hits >= max(2, (n_rows - body_start_r) // 3):
            numeric_cols.append(c)
        elif numeric_cols:
            break
    numeric_cols.sort()

    first_num_c = min(numeric_cols) if numeric_cols else max(1, data_cols - 2)
    desc_c = max(0, first_num_c - 1)

    # Extract body rows with vertical merged-cell inheritance and section splitting
    main_rows = []
    extra_sections = []
    cur_section = None
    pending_banner = None
    pending_banner_row = None

    for r in range(body_start_r, n_rows):
        row_vals = []
        col_spans = []
        for c in range(data_cols):
            r_top, r_bot = r, r + 1
            while r_top > body_start_r and not _has_hline(ys[r_top], xs[c], xs[c + 1]):
                r_top -= 1
            while r_bot < n_rows and not _has_hline(ys[r_bot], xs[c], xs[c + 1]):
                r_bot += 1
            col_spans.append((r_top, r_bot))
            row_vals.append(_cell_text(xs[c], xs[c + 1], ys[r_top], ys[r_bot]))

        has_num_vals = any(
            row_vals[c] and _NUMERIC_CELL_RE.match(row_vals[c].replace(" ", ""))
            for c in numeric_cols
        )
        # Check for full-width/left-spanning section banner row with no numeric values
        if not has_num_vals:
            banner_txt = _cell_text(xs[0], xs[data_cols], ys[r], ys[r + 1])
            if banner_txt:
                if cur_section is not None and cur_section["rows"]:
                    extra_sections.append(cur_section)
                    cur_section = None
                pending_banner = banner_txt
                pending_banner_row = r
            continue

        # Detect sub-table / totals block: leftmost column (c=0) is empty while either
        # a spanning banner preceded it, or a middle-left label is merged across >= 2 rows,
        # or left columns are all empty.
        left_merged_span = max((col_spans[c][1] - col_spans[c][0]) for c in range(desc_c)) if desc_c > 0 else 1
        left_empty = all(not row_vals[c] for c in range(desc_c))
        left_text = " ".join(row_vals[c] for c in range(desc_c) if row_vals[c]).strip()
        first_col_empty = (desc_c >= 1 and not row_vals[0])
        is_sub_section = bool(pending_banner) or (
            first_col_empty and (left_empty or (left_merged_span >= 2 and left_text and (col_spans[desc_c][1] - col_spans[desc_c][0]) == 1))
        )

        if is_sub_section:
            if pending_banner:
                sec_title = pending_banner
                sec_start_r = pending_banner_row if pending_banner_row is not None else r
                pending_banner = None
                pending_banner_row = None
            elif not left_empty and left_text:
                sec_title = left_text
                sec_start_r = r
            elif cur_section is not None:
                sec_title = cur_section["title"]
                sec_start_r = cur_section["r_start"]
            else:
                sec_title = "Summary Totals"
                sec_start_r = r
            if cur_section is None or cur_section["title"] != sec_title:
                if cur_section is not None and cur_section["rows"]:
                    extra_sections.append(cur_section)
                cur_section = {
                    "title": sec_title,
                    "headers": ["Description"] + [headers[c] for c in numeric_cols],
                    "rows": [],
                    "r_start": sec_start_r,
                    "r_end": r + 1,
                }
            cur_section["rows"].append([row_vals[desc_c]] + [row_vals[c] for c in numeric_cols])
            cur_section["r_end"] = r + 1
        else:
            main_rows.append(row_vals)

    if cur_section is not None and cur_section["rows"]:
        extra_sections.append(cur_section)

    tables_out = []
    main_headers = list(headers)
    if timeline_group_header:
        main_headers.append(timeline_group_header)
        main_rows_out = [list(r) + [""] for r in main_rows]
    else:
        main_rows_out = [list(r) for r in main_rows]

    # Reconstruct timeline bars + legend before finalizing Table 0 so verified ranges populate the timeline column
    timeline_recon = None
    timeline_row_prov = []
    if timeline_years and main_rows:
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        leg_y_min = ys[body_start_r + len(main_rows)] if (body_start_r + len(main_rows)) < len(ys) else ys[-1]
        swatches = detect_legend_swatches(bgr, hsv, y_min=leg_y_min, y_max=h_img, x_min=xs[timeline_start_c])
        legend_items = []
        for sw in swatches:
            sx0, sy0, sx1, sy1 = sw["bbox"]
            lbl_hits = [
                b for b in ocr_boxes
                if b["cx"] > sx1 and b["cx"] <= sx1 + 260 and abs(b["cy"] - (sy0 + sy1) * 0.5) <= 20
            ]
            lbl_hits.sort(key=lambda b: b["cx"])
            lbl_txt = " ".join(b["text"] for b in lbl_hits).strip()
            if lbl_txt:
                legend_items.append({
                    "category": lbl_txt,
                    "bgr": sw["median_bgr"],
                    "bbox": sw["bbox"],
                })

        row_labels = [" | ".join(c for c in r[:desc_c + 1] if c) for r in main_rows]
        geom = analyze_matrix_image(
            image_path,
            year_headers=timeline_years,
            row_labels=row_labels,
            legend_labels=[li["category"] for li in legend_items] or None,
            header_boxes=year_header_boxes,
        )
        bars = geom.get("bars") or []
        if timeline_group_header:
            for bar in bars:
                r_idx = bar.get("row_index")
                sy = bar.get("start_year")
                ey = bar.get("end_year")
                if not isinstance(r_idx, int) or not (0 <= r_idx < len(main_rows_out)):
                    continue
                if not sy or not ey:
                    continue
                expected_lbl = row_labels[r_idx]
                bar_lbl = str(bar.get("matrix_row") or "").strip()
                if bar_lbl and expected_lbl and bar_lbl != expected_lbl:
                    continue
                if not main_rows_out[r_idx][-1]:
                    main_rows_out[r_idx][-1] = f"{sy}–{ey}"
                timeline_row_prov.append({
                    "row_index": r_idx,
                    "matrix_row": expected_lbl,
                    "start_year": str(sy),
                    "end_year": str(ey),
                    "legend_category": bar.get("legend_category"),
                    "bounding_box": bar.get("bounding_box"),
                    "verification_status": bar.get("verification_status"),
                })

        timeline_recon = {
            "timeline_years": timeline_years,
            "legend_items": legend_items,
            "bars": bars,
            "coordinate_mapping_method": geom.get("coordinate_mapping_method"),
            "source_page": page_number,
        }

    if main_rows_out:
        main_tbl_entry = {
            "table_index": 0,
            "table_title": table_title or "Reconstructed Financial Table",
            "headers": main_headers,
            "rows": main_rows_out,
            "timeline_years": timeline_years,
            "timeline_group_header": timeline_group_header,
            "reconstruction_method": "geometric_grid_and_ocr",
            "source_page": page_number,
            "bbox": [int(xs[0]), int(ys[0]), int(xs[data_cols]), int(ys[body_start_r + len(main_rows)])],
        }
        if timeline_row_prov:
            main_tbl_entry["timeline_row_provenance"] = timeline_row_prov
        tables_out.append(main_tbl_entry)

    for idx_sec, sec in enumerate(extra_sections, start=len(tables_out)):
        sec_bbox = None
        if 0 <= sec.get("r_start", -1) < sec.get("r_end", -1) <= len(ys) - 1:
            sec_bbox = [int(xs[0]), int(ys[sec["r_start"]]), int(xs[data_cols]), int(ys[sec["r_end"]])]
        tables_out.append({
            "table_index": idx_sec,
            "table_title": sec["title"],
            "headers": sec["headers"],
            "rows": sec["rows"],
            "reconstruction_method": "geometric_grid_and_ocr",
            "source_page": page_number,
            "bbox": sec_bbox,
        })

    return {
        "tables": tables_out,
        "timeline": timeline_recon,
        "grid_dimensions": {"h_lines": len(ys), "v_lines": len(xs)},
    }

