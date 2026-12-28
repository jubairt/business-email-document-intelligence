"""Stage 8A.23: Independent Regression Runner for Four-Way Orientation Algorithm."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time

import cv2
import numpy as np
import psutil
from rapidocr import RapidOCR

PROJ = Path(r"c:\Users\Admin\Desktop\1-The Index\email automation project\document-intelligence-system")
sys.path.insert(0, str(PROJ))

import orientation_pilot

RENDERED_DIR = PROJ / "data" / "rendered_pages"
S22_VAL_PATH = PROJ / "data" / "visual_reconstructions" / "stage8a22_orientation_regression_audit" / "stage8a22_validation.json"
S22_REG_PATH = PROJ / "data" / "visual_reconstructions" / "stage8a22_orientation_regression_audit" / "stage8a22_orientation_regression.json"
OUT_DIR = PROJ / "data" / "visual_reconstructions" / "stage8a23_orientation_algorithm_correction"
OUT_DIR.mkdir(parents=True, exist_ok=True)

EXPECTED_ORIENTATIONS = {
    1: 0,
    15: 0,
    20: 0,
    48: 0,
    143: 0,
    98: 90,
    99: 90,
    100: 90,
    110: 90,
    112: 90,
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(65536)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def run_eval(img, ocr_engine):
    applied_deg, status, reason, cv_sig, cand_scores = orientation_pilot.verify_page_orientation_independently(
        img, ocr_engine
    )
    best = cand_scores[0]
    second = cand_scores[1]
    margin = round(best["orientation_score"] - second["orientation_score"], 4)
    return {
        "final_decision": status,
        "applied_deg": applied_deg,
        "best_deg": best["deg"],
        "second_best_deg": second["deg"],
        "score_margin": margin,
        "is_ambiguous": (status == "ORIENTATION_UNCERTAIN"),
        "reason": reason,
        "cv_signals": cv_sig,
        "candidates_4way": cand_scores,
    }


def main():
    proc = psutil.Process()
    t0 = time.perf_counter()
    ocr_engine = RapidOCR(params={"Global.use_cls": False})

    ckpt_path = OUT_DIR / "stage8a23_checkpoint.json"
    ckpt = json.loads(ckpt_path.read_text(encoding="utf-8")) if ckpt_path.exists() else {"reg": {}, "ctrl": {}}

    orig_hashes_before = {}
    regression_results = []
    exact_match = 0
    false_positives = []
    false_negatives = []
    wrong_angles = []
    uncertain_pages = []

    for pg, exp_deg in EXPECTED_ORIENTATIONS.items():
        img_path = RENDERED_DIR / f"page_{pg:03d}.png"
        orig_hashes_before[pg] = sha256_file(img_path)
        key = str(pg)
        if key in ckpt["reg"]:
            ev = ckpt["reg"][key]
        else:
            img = cv2.imread(str(img_path))
            ev = run_eval(img, ocr_engine)
            ckpt["reg"][key] = ev
            ckpt_path.write_text(json.dumps(ckpt, indent=2), encoding="utf-8")

        if ev["final_decision"] == "ORIENTATION_UNCERTAIN":
            outcome = "UNCERTAIN"
            uncertain_pages.append(pg)
        elif ev["applied_deg"] == exp_deg:
            outcome = "EXACT_MATCH"
            exact_match += 1
        elif exp_deg == 0 and ev["applied_deg"] != 0:
            outcome = "FALSE_POSITIVE"
            false_positives.append(pg)
        elif exp_deg != 0 and ev["applied_deg"] == 0:
            outcome = "FALSE_NEGATIVE"
            false_negatives.append(pg)
        else:
            outcome = "WRONG_ANGLE"
            wrong_angles.append(pg)

        regression_results.append({
            "page_number": pg,
            "expected_correction_deg": exp_deg,
            "outcome": outcome,
            "matches_visual_ground_truth": (outcome == "EXACT_MATCH"),
            **ev,
        })
        print(
            f"Reg Page {pg:3d}: exp={exp_deg:3d} got={ev['applied_deg']:3d} "
            f"({ev['final_decision']}) margin={ev['score_margin']:.4f} "
            f"cv_agree={ev['cv_signals']['cv_agrees_with_ocr']} outcome={outcome}"
        )

    # Controlled rotation & ambiguity tests (never modifying originals)
    img20 = cv2.imread(str(RENDERED_DIR / "page_020.png"))
    img218 = cv2.imread(str(RENDERED_DIR / "page_218.png"))
    orig_hashes_before[218] = sha256_file(RENDERED_DIR / "page_218.png")
    blank_img = np.full((2200, 1700, 3), 255, dtype=np.uint8)

    ctrl_specs = [
        ("rot_180_of_page20", orientation_pilot.rotate_image_by_deg(img20, 180), 180, "CORRECTED"),
        ("rot_90ccw_of_page20", orientation_pilot.rotate_image_by_deg(img20, 270), 90, "CORRECTED"),
        ("rot_90cw_of_page20", orientation_pilot.rotate_image_by_deg(img20, 90), 270, "CORRECTED"),
        ("sparse_divider_page218", img218, 0, "ORIENTATION_UNCERTAIN"),
        ("blank_insufficient_ocr", blank_img, 0, "ORIENTATION_UNCERTAIN"),
    ]
    controlled_results = []
    for name, test_img, exp_deg, exp_status in ctrl_specs:
        if name in ckpt["ctrl"]:
            ev = ckpt["ctrl"][name]
        else:
            ev = run_eval(test_img, ocr_engine)
            ckpt["ctrl"][name] = ev
            ckpt_path.write_text(json.dumps(ckpt, indent=2), encoding="utf-8")
        passed = (ev["final_decision"] == exp_status) and (ev["applied_deg"] == exp_deg)
        controlled_results.append({
            "test_name": name,
            "expected_status": exp_status,
            "expected_deg": exp_deg,
            "passed": passed,
            **ev,
        })
        print(
            f"Ctrl {name:24s}: exp=({exp_status},{exp_deg}) "
            f"got=({ev['final_decision']},{ev['applied_deg']}) margin={ev['score_margin']:.4f} pass={passed}"
        )

    all_orig_unchanged = all(
        sha256_file(RENDERED_DIR / f"page_{pg:03d}.png") == orig_hashes_before[pg]
        for pg in orig_hashes_before
    )

    elapsed = round(time.perf_counter() - t0, 3)
    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

    reg_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "stage": "Stage 8A.23",
        "scoring_weights": {
            "norm_horiz_polarity": 0.45,
            "norm_char_polarity": 0.35,
            "horiz_avg_score": 0.10,
            "horiz_box_ratio": 0.10,
        },
        "ambiguity_policy": {
            "min_horiz_readable_words": 3,
            "min_score_margin": 0.08,
            "opposite_180_word_ratio": 0.85,
            "opposite_180_conf_diff": 0.05,
        },
        "known_pages_total": len(regression_results),
        "known_pages_exact_match": exact_match,
        "false_positive_rotations": false_positives,
        "false_negative_rotations": false_negatives,
        "wrong_angle_rotations": wrong_angles,
        "uncertain_decisions": uncertain_pages,
        "controlled_tests_total": len(controlled_results),
        "controlled_tests_passed": sum(1 for c in controlled_results if c["passed"]),
        "original_images_unchanged": all_orig_unchanged,
        "elapsed_seconds": elapsed,
        "peak_rss_memory_mb": rss_mb,
        "known_orientation_results": regression_results,
        "controlled_test_results": controlled_results,
    }
    (OUT_DIR / "stage8a23_orientation_regression.json").write_text(
        json.dumps(reg_payload, indent=2), encoding="utf-8"
    )

    # Compare against Stage 8A.22
    s22_reg = json.loads(S22_REG_PATH.read_text(encoding="utf-8"))
    s22_by_pg = {r["page_number"]: r for r in s22_reg["known_orientation_results"]}

    lines = [
        "# Stage 8A.23: Orientation Algorithm Correction Comparison Report",
        "",
        "## Root Cause of Stage 8A.22 False-Positive Rotations",
        "1. **CV hard gate:** `orientation_pilot.py` previously restricted OCR scoring to `(90°, 270°)` whenever `tall_count > wide_count * 1.2` or `col_var > row_var * 1.2`, preventing `0°` from even being evaluated on **Page 15** (infographic) and **Page 48** (vertical bar chart).",
        "2. **Box-orientation-blind scoring:** `readable_words × avg_score` counted sideways-decoded text boxes emitted by RapidOCR at `0.99+` confidence, letting `90°` outscore `0°` on upright Pages `1`, `15`, and `20`, and letting `180°` outscore `90°` on rotated Pages `110` and `112`.",
        "",
        "## New Four-Way Normalized Scoring Method",
        "All four candidate angles (`0°`, `90°`, `180°`, `270°`) are evaluated on every page with **no CV hard gate**. For each candidate angle, only **horizontally oriented** OCR text boxes (`width >= height`) contribute to upright polarity metrics:",
        "- `orientation_score = 0.45 * norm_horiz_polarity + 0.35 * norm_char_polarity + 0.10 * horiz_avg_score + 0.10 * horiz_box_ratio`",
        "- Ambiguity policy returns `ORIENTATION_UNCERTAIN` if `horiz_readable_words < 3`, `margin < 0.08`, or opposite-180° evidence is ambiguous (`opp_words >= 0.85 * best_words` and `|best_avg - opp_avg| < 0.05`).",
        "",
        "## Regression Summary",
        f"- **Exact match vs. visual ground truth:** `{exact_match}/{len(regression_results)}`",
        f"- **False-positive rotations:** `{len(false_positives)}` ({false_positives})",
        f"- **False-negative rotations:** `{len(false_negatives)}` ({false_negatives})",
        f"- **Wrong-angle rotations:** `{len(wrong_angles)}` ({wrong_angles})",
        f"- **Uncertain decisions (excluded from exact match):** `{len(uncertain_pages)}` ({uncertain_pages})",
        f"- **Controlled rotation & ambiguity tests:** `{sum(1 for c in controlled_results if c['passed'])}/{len(controlled_results)}` passed",
        f"- **Original PNG integrity:** `original_images_unchanged = {all_orig_unchanged}`",
        f"- **Runtime & RSS memory:** `{elapsed} s`, `{rss_mb} MB`",
        "",
        "## Page-by-Page Comparison (Stage 8A.22 vs. Stage 8A.23)",
        "| Page | Expected | S8A.22 Decision | S8A.23 Decision | S8A.23 Margin | CV Agrees | Outcome |",
        "| ---: | ---: | :--- | :--- | ---: | :--- | :--- |",
    ]
    for r in regression_results:
        pg = r["page_number"]
        old = s22_by_pg.get(pg, {})
        old_str = f"{old.get('final_decision')} ({old.get('applied_deg')}°)" if old else "N/A"
        new_str = f"{r['final_decision']} ({r['applied_deg']}°)"
        lines.append(
            f"| {pg} | {r['expected_correction_deg']}° | {old_str} | {new_str} | {r['score_margin']:.4f} | {r['cv_signals']['cv_agrees_with_ocr']} | {r['outcome']} |"
        )

    lines.extend([
        "",
        "## Controlled Rotation & Ambiguity Tests",
        "| Test Case | Expected | Got | Margin | Pass |",
        "| :--- | :--- | :--- | ---: | :--- |",
    ])
    for c in controlled_results:
        lines.append(
            f"| {c['test_name']} | {c['expected_status']} ({c['expected_deg']}°) | {c['final_decision']} ({c['applied_deg']}°) | {c['score_margin']:.4f} | {c['passed']} |"
        )
    (OUT_DIR / "stage8a23_comparison_report.md").write_text("\n".join(lines), encoding="utf-8")

    overall_pass = (
        all_orig_unchanged
        and exact_match == len(regression_results)
        and not false_positives
        and not false_negatives
        and not wrong_angles
        and not uncertain_pages
        and all(c["passed"] for c in controlled_results)
    )
    val = {
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "stage": "Stage 8A.23",
        "original_images_unchanged": all_orig_unchanged,
        "known_pages_total": len(regression_results),
        "known_pages_exact_match": exact_match,
        "false_positive_count": len(false_positives),
        "false_negative_count": len(false_negatives),
        "wrong_angle_count": len(wrong_angles),
        "uncertain_count": len(uncertain_pages),
        "controlled_tests_total": len(controlled_results),
        "controlled_tests_passed": sum(1 for c in controlled_results if c["passed"]),
        "elapsed_seconds": elapsed,
        "peak_rss_memory_mb": rss_mb,
        "overall_pass": overall_pass,
    }
    (OUT_DIR / "stage8a23_validation.json").write_text(json.dumps(val, indent=2), encoding="utf-8")
    shutil.copy2(__file__, OUT_DIR / "run_stage8a23.py")
    print("Stage 8A.23 validation:", json.dumps(val, indent=2))


if __name__ == "__main__":
    main()
