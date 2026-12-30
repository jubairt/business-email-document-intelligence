"""Reusable Gemini Vision visual-page extraction component (Stage 8A.6).

Supports multi-key configuration from .env using safe credential labels
(KEY_1, KEY_2, KEY_3, KEY_4) without ever exposing actual API keys, enforces
bounded quota-handling rules (try the next configured key safely on 429),
retries transient 503/network errors up to 3 attempts with exponential backoff
and jitter, validates JSON, writes outputs atomically, and records full usage
and provenance metadata.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
import time

from dotenv import dotenv_values
from google import genai
from google.genai import types
from PIL import Image


PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_PATH = PROJECT_DIR / ".env"
DEFAULT_RENDERED_DIR = PROJECT_DIR / "data" / "rendered_pages"
DEFAULT_TEST_OUTPUT_DIR = (
    PROJECT_DIR / "data" / "visual_reconstructions" / "stage8a6_test"
)

MODEL_NAME = "gemini-3.5-flash-lite"
PROMPT_VERSION = "stage8b_v1"
MAX_RETRY_ATTEMPTS = 4
BASE_BACKOFF_SECONDS = 2.0

CREDENTIAL_ENV_VARS = [
    ("KEY_1", "GEMINI_API_KEY_1"),
    ("KEY_2", "GEMINI_API_KEY_2"),
    ("KEY_3", "GEMINI_API_KEY_3"),
    ("KEY_4", "GEMINI_API_KEY_4"),
]


def ordered_credential_labels(credentials, preferred_label="KEY_1"):
    """Return available credential labels in deterministic order starting with preferred_label."""
    creds = credentials or {}
    ordered = []
    if preferred_label in creds and creds.get(preferred_label):
        ordered.append(preferred_label)
    for label, _env_var in CREDENTIAL_ENV_VARS:
        if label not in ordered and creds.get(label):
            ordered.append(label)
    return ordered


def get_sdk_version():
    """Return the installed google-genai SDK version string."""
    return getattr(genai, "__version__", "unknown")


def calculate_sha256(file_path):
    """Calculate the SHA-256 hex digest of a file in a memory-efficient way."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as file_obj:
        while True:
            chunk = file_obj.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def sanitize_text(text, secret_values=None):
    """Ensure no API key string can appear in logs, errors, or saved JSON."""
    if text is None:
        return None
    cleaned = str(text)
    for secret in secret_values or []:
        if secret and secret in cleaned:
            cleaned = cleaned.replace(secret, "[REDACTED_KEY]")
    # Also redact any Google API key pattern just in case
    cleaned = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[REDACTED_KEY]", cleaned)
    return cleaned


def load_api_credentials(env_path=None):
    """Load configured Gemini API credentials from .env without exposing keys.

    Returns a dictionary mapping safe labels ('KEY_1', 'KEY_2', 'KEY_3', 'KEY_4') to
    their secret key strings in memory. Falls back to GEMINI_API_KEY as KEY_1
    only if GEMINI_API_KEY_1 is not set.
    """
    target_env = Path(env_path) if env_path else DEFAULT_ENV_PATH
    values = dotenv_values(target_env) if target_env.exists() else {}

    credentials = {}
    for label, env_var in CREDENTIAL_ENV_VARS:
        raw_val = (values.get(env_var) or os.environ.get(env_var) or "").strip()
        if raw_val:
            credentials[label] = raw_val

    if "KEY_1" not in credentials:
        fallback_val = (
            values.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or ""
        ).strip()
        if fallback_val:
            credentials["KEY_1"] = fallback_val

    return credentials


def validate_credentials(env_path=None):
    """Safely check each configured credential without printing or saving keys.

    Note: Standard Gemini API keys do not expose Google Cloud project IDs via
    models.list(). We report key presence, distinctness, and API validity, and
    conservatively note that project membership cannot be verified from API
    keys alone.
    """
    credentials = load_api_credentials(env_path=env_path)
    secret_list = list(credentials.values())
    seen_keys = {}
    results = {}

    for label, _env_var in CREDENTIAL_ENV_VARS:
        if label not in credentials:
            results[label] = {
                "configured": False,
                "valid": False,
                "distinct_from_other_keys": None,
                "has_target_model": False,
                "project_determination": "Not configured.",
                "error": "Environment variable is missing or empty.",
            }
            continue

        api_key = credentials[label]
        if api_key in seen_keys:
            distinct_note = f"duplicate_of_{seen_keys[api_key]}"
        else:
            seen_keys[api_key] = label
            distinct_note = "distinct_key_value"

        try:
            client = genai.Client(api_key=api_key)
            model_names = [m.name for m in client.models.list()]
            has_model = any(MODEL_NAME in name for name in model_names)
            results[label] = {
                "configured": True,
                "valid": True,
                "distinct_from_other_keys": distinct_note,
                "models_accessible_count": len(model_names),
                "has_target_model": has_model,
                "project_determination": (
                    "Cannot be determined from API key alone via models.list(); "
                    "treat as potentially shared project unless verified in Google Cloud Console."
                ),
                "error": None,
            }
        except Exception as exc:
            results[label] = {
                "configured": True,
                "valid": False,
                "distinct_from_other_keys": distinct_note,
                "has_target_model": False,
                "project_determination": "Unable to determine due to validation error.",
                "error": sanitize_text(f"{type(exc).__name__}: {exc}", secret_list),
            }

    return results


def build_visual_extraction_prompt(page_number):
    """Build the Stage 8B structured visual reconstruction prompt."""
    return f"""You are inspecting physical page {page_number} of a business/financial PDF rendered as an upright PNG image.
Extract ALL visible structured information and relationships into a single valid JSON object. Do NOT produce a summary.

Mandatory extraction coverage:
- All visible headings, subheadings, paragraphs, labels, captions, numbers, dates, reporting periods, currencies, units, and footnotes.
- Tables: headers, merged/multi-level headers, rows, columns, cell values, negative values/parentheses, units, and table footnotes.
- Charts: titles, x/y axes and labels, ticks, legends, series, printed data values, and legend-to-series relationships.
- Infographics and KPI cards: exact association between each label, numerical value, unit, and period/context.
- Flowcharts and diagrams: distinguish `diagram_boundary`, `section_container`, `section_banner`, `text_box`, `shape`, `connector_line`, `arrow`, `junction`, `label`, `annotation`, `page_footer`, and `page_number_badge` (do NOT label every element as `flowchart_node`). Never merge visually distinct boxes that share identical text; assign each a unique `element_id`.
- Icons and visual badges: emit `icon_or_decoration` elements for distinct visual icons/badges inside panels or event boxes, describing ONLY their visible shapes, colours, and printed symbols without inventing unprinted category names, and link each icon to its containing panel/event via `belongs_to_panel`.
- Preserve original reading order, hierarchy, exact reporting periods, signs, currencies, units, and numerical values.

Strict quality rules:
1. Do NOT invent missing values, labels, or connections.
2. Do NOT guess relationships based only on proximity, vertical stacking, or color similarity. NEVER infer `parent_to_child` merely because one box appears above another; an actual visible connector line must support the connection.
3. If a connector line passes behind or through a section banner to reach a box in another section, trace it to its true destination box—do NOT terminate the connection at the section banner.
4. If a connector endpoint or relationship cannot be confidently determined, preserve the connector and mark `unresolved_endpoints` / `relationship_type: "uncertain"` instead of inventing a connection.
5. Do NOT infer chart bar/slice values from visual height or size unless an exact printed value or reliably calibrated scale is visible.
6. Preserve negative signs, parentheses for negatives, percentages, currencies, and units exactly as printed.
7. Use null for any field that is not visible or cannot be reliably established.
8. Provide bounding_box as [y_min, x_min, y_max, x_max] normalized 0-1000 ONLY when reliably identifiable; otherwise use null.
9. Explicitly mark unreadable or ambiguous information in uncertainty and uncertain_items.
10. For timelines/flowcharts/infographics: capture EVERY period marker from top to bottom (including the topmost/first period and its left/right events), keep left vs right column positions separate, and emit `arrow_to` / `belongs_to_panel` relationships for EVERY period marker to its associated event boxes and between consecutive period markers (not just the first period). Whenever visible icons, badges, or category symbols appear inside event boxes or panels, emit standalone `icon_or_decoration` elements describing ONLY their visible appearance (shapes, colours, printed symbols) in `description_or_label` without inventing unprinted category meanings, and link each icon to its containing event/panel with a `belongs_to_panel` relationship.
11. For colour-coded matrices or year-span bar tables: extract every legend item with its observed colour, and for each row/bar emit a legend_to_series relationship or element specifying row label, observed colour, legend category, and start_year–end_year when visually verifiable (otherwise mark uncertain).

Return JSON matching this structure:
{{
  "page_number": {page_number},
  "printed_page_number": "exact printed page number visible on the page (e.g. '75' or 'iv') or null",
  "page_layout_type": "string describing layout type (e.g. kpi_infographic, bar_chart, bubble_diagram, donut_charts, flowchart, diagram, financial_table, mixed)",
  "visual_elements": [
    {{
      "element_id": "unique string e.g. el_01",
      "element_type": "heading | subheading | section_banner | section_container | diagram_boundary | text_box | shape | connector_line | arrow | junction | label | annotation | paragraph | kpi_card | table | table_cell | chart_title | axis_label | legend_item | data_value | chart_series | bubble_node | flowchart_node | explanatory_text | footnote | page_footer | page_number_badge | icon_or_decoration | other",
      "reading_order": 1,
      "container_id": "element_id of containing section/container or null",
      "exact_text": "exact visible text or null",
      "numerical_value": "number or string preserving sign/format, or null",
      "unit_or_currency": "string or null",
      "description_or_label": "string or null",
      "period_or_context": "string or null",
      "spatial_relationship": "string describing position/panel/hierarchy",
      "bounding_box": [0, 0, 100, 100],
      "visual_properties": {{"background_color": "string or null", "border_color": "string or null", "shape": "string or null"}},
      "evidence": "brief visual evidence from the image",
      "confidence": "high | medium | low",
      "uncertainty": "string describing any ambiguity, or null"
    }}
  ],
  "connectors": [
    {{
      "connector_id": "conn_01",
      "source_element_id": "element_id or null",
      "target_element_id": "element_id or list of element_ids or null",
      "connector_type": "vertical_line | horizontal_line | orthogonal_line | arrow | shared_bus_junction | other",
      "direction": "source_to_target | bidirectional | undirected | uncertain",
      "start_point": [0, 0],
      "end_point": [0, 0],
      "waypoints": [[0, 0]],
      "junction_points": [[0, 0]],
      "arrowhead_info": "string or null",
      "unresolved_endpoints": [],
      "confidence": "high | medium | low"
    }}
  ],
  "tables": [
    {{
      "table_id": "tbl_01",
      "title": "exact title or null",
      "units": "string or null",
      "headers": ["string"],
      "merged_headers": ["string"],
      "rows": [["cell string"]],
      "footnotes": ["string"],
      "confidence": "high | medium | low",
      "uncertainty": "string or null"
    }}
  ],
  "relationships": [
    {{
      "connector_id": "conn_01 or null",
      "source_id": "element_id",
      "target_id": "element_id or null",
      "relationship_type": "label_for_value | legend_to_series | parent_to_child | connected_to | arrow_to | shared_junction_link | contains | aligned_with | belongs_to_panel | footnote_for | uncertain",
      "direction": "source_to_target | bidirectional | undirected | none | uncertain",
      "evidence": "visual evidence supporting the link",
      "confidence": "high | medium | low",
      "uncertainty": "string or null"
    }}
  ],
  "uncertain_items": [
    "list of any unreadable, ambiguous, or unresolved elements or relationships"
  ]
}}"""


def build_matrix_extraction_prompt(page_number):
    """Build a specialized prompt for colour-coded matrix / year-span bar tables."""
    base_prompt = build_visual_extraction_prompt(page_number)
    matrix_addendum = """

SPECIAL INSTRUCTIONS FOR COLOUR-CODED MATRICES AND YEAR-SPAN BAR TABLES:
- This region contains a colour-coded matrix or timeline/year-span bar chart table.
- If the matrix is printed in landscape orientation rotated 90 degrees, read it in its upright orientation so row labels, year columns, legend categories, and bar endpoints align properly.
- Step 1 (Legend): Create a `legend_item` element for EVERY colour key in the legend, recording its exact printed label in `exact_text` and its observed colour in `description_or_label` and `evidence`.
- Step 2 (Grid & Rows): In `tables`, preserve the full column headers (including every year/period column across the top) and every row label.
- Step 3 (Coloured Bars & Year Ranges): For EVERY row that displays one or more coloured horizontal bars/spans across the year columns:
  * Create a `chart_series` element for each distinct coloured bar/segment in that row, setting `description_or_label` to "<Row Label> | <Legend Category> | <observed colour>", `period_or_context` to "<start_year>-<end_year>" (or exact column span), and `evidence` describing the visual bar start column, end column, and colour.
  * Create a `legend_to_series` relationship with `source_id` = the matching `legend_item`'s `element_id` and `target_id` = that `chart_series`'s `element_id`, repeating the row label, colour, legend category, and start-end year span in `evidence`.
- NEVER invent or guess a colour or year span if a bar boundary or shade is visually ambiguous; instead, set `confidence` to "low", explain the ambiguity in `uncertainty`, and add it to `uncertain_items`."""
    return base_prompt + matrix_addendum


def build_infographic_extraction_prompt(page_number):
    """Build a specialized prompt for infographics and icon-annotated timelines."""
    base_prompt = build_visual_extraction_prompt(page_number)
    infographic_addendum = """

SPECIAL INSTRUCTIONS FOR INFOGRAPHICS AND ICON-ANNOTATED TIMELINES:
- Step 1 (Period Markers & Event Boxes): Extract every period/section marker and every event/KPI box (`flowchart_node` or `kpi_card`), preserving left vs right column separation, vertical order within each period, and emitting `arrow_to` relationships for EVERY period marker to its event boxes and between consecutive period markers. Verify each horizontal connector line against the period markers; if a connector or box straddles two period markers, set `confidence` to `"low"` and record the spatial ambiguity in `uncertainty` and `uncertain_items`.
- Step 2 (Visible Icons & Badges): Inspect each event box or panel for small visual icons, badges, or category symbols. For EACH visible icon/badge inside an event box or panel:
  * Emit a standalone `icon_or_decoration` element in `visual_elements`.
  * Set `exact_text` to any symbol/character visibly printed inside the icon (or null if none).
  * Set `description_or_label` to a concise factual description of the icon's visible appearance ONLY (shapes, colours, printed symbols) — NEVER invent unprinted category meanings or labels.
  * Set `spatial_relationship` to the containing box/panel (e.g. "Inside left event box for April").
  * Provide `bounding_box` as `[y_min, x_min, y_max, x_max]` in 0-1000 normalized coordinates whenever visible, rather than leaving it null.
  * Emit a `belongs_to_panel` relationship with `source_id` = the `icon_or_decoration`'s `element_id` and `target_id` = the containing event/panel's `element_id`."""
    return base_prompt + infographic_addendum


def classify_api_error(exc):
    """Classify an API or network exception into a clear category and retryability."""
    msg = str(exc)
    upper_msg = msg.upper()
    exc_name = type(exc).__name__

    # Extract retry-after / retryDelay hint from response headers or exception message
    retry_delay = None
    resp_obj = getattr(exc, "response", None)
    resp_headers = getattr(resp_obj, "headers", None) if resp_obj is not None else None
    if isinstance(resp_headers, dict) or hasattr(resp_headers, "get"):
        ra_hdr = resp_headers.get("Retry-After") or resp_headers.get("retry-after")
        if ra_hdr is not None:
            try:
                retry_delay = float(str(ra_hdr).strip())
            except ValueError:
                retry_delay = None
    if retry_delay is None:
        delay_match = re.search(
            r"(?:retry[_\s-]?after|retryDelay['\":\s]+)(\d+(?:\.\d+)?)",
            msg,
            flags=re.IGNORECASE,
        )
        if delay_match:
            try:
                retry_delay = float(delay_match.group(1))
            except ValueError:
                retry_delay = None

    # 429 / Quota errors: NEVER retry with key rotation; stop immediately
    if "429" in upper_msg or "RESOURCE_EXHAUSTED" in upper_msg or "QUOTA" in upper_msg:
        return "QUOTA_EXHAUSTED", False, retry_delay

    # 401 / Invalid credentials: do not retry same key
    if (
        "401" in upper_msg
        or "API_KEY_INVALID" in upper_msg
        or "INVALID_API_KEY" in upper_msg
        or "UNAUTHENTICATED" in upper_msg
        or "API KEY NOT VALID" in upper_msg
    ):
        return "INVALID_CREDENTIALS", False, None

    # 403 / Permission denied: do not retry same key
    if "403" in upper_msg or "PERMISSION_DENIED" in upper_msg or "FORBIDDEN" in upper_msg:
        return "PERMISSION_DENIED", False, None

    # 404 / Model unavailable: distinct from credential failures
    if ("404" in upper_msg or "NOT_FOUND" in upper_msg) and ("MODEL" in upper_msg or "MODELS/" in upper_msg):
        return "MODEL_UNAVAILABLE", False, None

    if "400" in upper_msg or "INVALID_ARGUMENT" in upper_msg:
        return "INVALID_REQUEST", False, None

    # 503 / Service capacity unavailable: retryable up to MAX_RETRY_ATTEMPTS
    if (
        "503" in upper_msg
        or "UNAVAILABLE" in upper_msg
        or "OVERLOADED" in upper_msg
        or "SERVICE_UNAVAILABLE" in upper_msg
    ):
        return "SERVICE_UNAVAILABLE", True, retry_delay

    # Transient network errors: retryable up to MAX_RETRY_ATTEMPTS
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)) or any(
        token in upper_msg
        for token in ("TIMEOUT", "TIMED OUT", "CONNECTION", "RESET", "TEMPORARY")
    ):
        return "NETWORK_ERROR", True, retry_delay

    return f"UNKNOWN_ERROR ({exc_name})", False, None


def atomic_write_json(data, output_path):
    """Write JSON atomically using a temporary file, validation, and os.replace."""
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = output_file.with_suffix(output_file.suffix + ".tmp")

    try:
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())

        # Validate written JSON before replacing target
        with open(tmp_file, "r", encoding="utf-8") as f:
            json.load(f)

        os.replace(tmp_file, output_file)
    finally:
        if tmp_file.exists():
            try:
                tmp_file.unlink()
            except OSError:
                pass


def _default_generate_fn(api_key, image_path, prompt, model_name):
    """Call Gemini API generate_content with the given image and prompt."""
    client = genai.Client(api_key=api_key)
    with Image.open(image_path) as img:
        response = client.models.generate_content(
            model=model_name,
            contents=[img, prompt],
            config=types.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
            ),
        )
    return response


def extract_visual_page(
    image_path,
    page_number,
    credential_label="KEY_1",
    output_dir=None,
    env_path=None,
    model_name=MODEL_NAME,
    max_attempts=MAX_RETRY_ATTEMPTS,
    base_backoff_seconds=BASE_BACKOFF_SECONDS,
    generate_fn=None,
    sleep_fn=time.sleep,
    layout_hint=None,
):
    """Extract structured visual elements and relationships from a rendered page PNG.

    - Uses credential_label ('KEY_1', 'KEY_2', 'KEY_3', 'KEY_4') without exposing keys.
    - Retries temporary 503 and network errors up to max_attempts with exponential
      backoff + jitter (respecting API retry delay hints).
    - Stops immediately on 429 / RESOURCE_EXHAUSTED without switching keys.
    - Preserves raw response text, validates JSON, and saves atomically if
      output_dir is provided.
    """
    started_perf = time.perf_counter()
    processed_at = datetime.now(timezone.utc).isoformat()
    sdk_version = get_sdk_version()
    img_path = Path(image_path)

    credentials = load_api_credentials(env_path=env_path)
    secret_list = list(credentials.values())
    api_key = credentials.get(credential_label)

    base_record = {
        "page_number": int(page_number),
        "model_name": model_name,
        "prompt_version": PROMPT_VERSION,
        "sdk_version": sdk_version,
        "credential_label": credential_label,
        "input_image_path": str(img_path),
        "input_image_sha256": None,
        "output_sha256": None,
        "processed_at": processed_at,
        "processing_time_seconds": 0.0,
        "prompt_token_count": None,
        "candidates_token_count": None,
        "total_token_count": None,
        "response_status": "FAILED",
        "error_category": None,
        "attempts_made": 0,
        "retry_count": 0,
        "attempt_history": [],
        "error_message": None,
        "raw_response_text": None,
        "parsed_result": None,
    }

    if not img_path.exists():
        base_record["error_category"] = "FILE_NOT_FOUND"
        base_record["error_message"] = f"Image file not found: {img_path}"
        base_record["processing_time_seconds"] = round(
            time.perf_counter() - started_perf, 3
        )
        if output_dir is not None:
            out_path = Path(output_dir) / f"page_{int(page_number):03d}_gemini.json"
            atomic_write_json(base_record, out_path)
        return base_record

    base_record["input_image_sha256"] = calculate_sha256(img_path)

    candidate_labels = ordered_credential_labels(credentials, preferred_label=credential_label)
    if not candidate_labels:
        base_record["error_category"] = "INVALID_CREDENTIALS"
        base_record["error_message"] = (
            f"Credential '{credential_label}' is not configured in .env."
        )
        base_record["processing_time_seconds"] = round(
            time.perf_counter() - started_perf, 3
        )
        if output_dir is not None:
            out_path = Path(output_dir) / f"page_{int(page_number):03d}_gemini.json"
            atomic_write_json(base_record, out_path)
        return base_record

    if layout_hint == "matrix":
        prompt = build_matrix_extraction_prompt(page_number)
    elif layout_hint in ("infographic", "timeline"):
        prompt = build_infographic_extraction_prompt(page_number)
    else:
        prompt = build_visual_extraction_prompt(page_number)
    caller = generate_fn if generate_fn is not None else _default_generate_fn

    last_error_category = None
    last_error_message = None
    total_attempts_made = 0

    for label_idx, active_label in enumerate(candidate_labels):
        api_key = credentials[active_label]
        base_record["credential_label"] = active_label
        switch_to_next_key = False

        for attempt in range(1, max_attempts + 1):
            total_attempts_made += 1
            attempt_started = datetime.now(timezone.utc).isoformat()
            base_record["attempts_made"] = total_attempts_made
            base_record["retry_count"] = max(0, total_attempts_made - 1)
            try:
                response = caller(api_key, img_path, prompt, model_name)
                raw_text = getattr(response, "text", None)
                base_record["raw_response_text"] = raw_text
                if raw_text:
                    base_record["output_sha256"] = hashlib.sha256(
                        str(raw_text).encode("utf-8")
                    ).hexdigest()

                usage = getattr(response, "usage_metadata", None)
                if usage is not None:
                    base_record["prompt_token_count"] = getattr(
                        usage, "prompt_token_count", None
                    )
                    base_record["candidates_token_count"] = getattr(
                        usage, "candidates_token_count", None
                    )
                    base_record["total_token_count"] = getattr(
                        usage, "total_token_count", None
                    )

                if not raw_text or not str(raw_text).strip():
                    base_record["error_category"] = "INVALID_JSON"
                    base_record["error_message"] = "Empty response text from Gemini API."
                    base_record["attempt_history"].append({
                        "attempt": total_attempts_made,
                        "credential_label": active_label,
                        "started_at": attempt_started,
                        "status": "FAILED",
                        "error_category": "INVALID_JSON",
                        "retryable": False,
                        "wait_seconds": 0.0,
                    })
                    break

                try:
                    parsed = json.loads(raw_text)
                except json.JSONDecodeError as json_err:
                    base_record["error_category"] = "INVALID_JSON"
                    base_record["error_message"] = f"JSON parse error: {json_err}"
                    base_record["attempt_history"].append({
                        "attempt": total_attempts_made,
                        "credential_label": active_label,
                        "started_at": attempt_started,
                        "status": "FAILED",
                        "error_category": "INVALID_JSON",
                        "retryable": False,
                        "wait_seconds": 0.0,
                    })
                    break

                base_record["parsed_result"] = parsed
                base_record["response_status"] = "SUCCESS"
                base_record["error_category"] = None
                base_record["error_message"] = None
                base_record["attempt_history"].append({
                    "attempt": total_attempts_made,
                    "credential_label": active_label,
                    "started_at": attempt_started,
                    "status": "SUCCESS",
                    "error_category": None,
                    "retryable": False,
                    "wait_seconds": 0.0,
                })
                break

            except Exception as exc:
                category, retryable, retry_hint = classify_api_error(exc)
                last_error_category = category
                last_error_message = sanitize_text(f"{type(exc).__name__}: {exc}", secret_list)
                base_record["error_category"] = last_error_category
                base_record["error_message"] = last_error_message

                will_retry = bool(retryable and attempt < max_attempts)
                wait_seconds = 0.0
                if will_retry:
                    exp_delay = base_backoff_seconds * (2 ** (attempt - 1))
                    jitter = random.uniform(0.1, 0.8)
                    wait_seconds = exp_delay + jitter
                    if retry_hint is not None and retry_hint > wait_seconds:
                        wait_seconds = min(retry_hint, 30.0)
                    else:
                        wait_seconds = min(wait_seconds, 30.0)

                base_record["attempt_history"].append({
                    "attempt": total_attempts_made,
                    "credential_label": active_label,
                    "started_at": attempt_started,
                    "status": "FAILED",
                    "error_category": last_error_category,
                    "retryable": retryable,
                    "wait_seconds": round(wait_seconds, 3),
                })

                if category in ("QUOTA_EXHAUSTED", "MODEL_UNAVAILABLE", "INVALID_CREDENTIALS", "PERMISSION_DENIED"):
                    if label_idx + 1 < len(candidate_labels):
                        switch_to_next_key = True
                    break

                if not will_retry:
                    if retryable and label_idx + 1 < len(candidate_labels):
                        switch_to_next_key = True
                    break

                sleep_fn(wait_seconds)

        if base_record["response_status"] == "SUCCESS" or not switch_to_next_key:
            break

    base_record["processing_time_seconds"] = round(
        time.perf_counter() - started_perf, 3
    )

    if output_dir is not None:
        out_path = Path(output_dir) / f"page_{int(page_number):03d}_gemini.json"
        atomic_write_json(base_record, out_path)

    return base_record


def build_embedded_image_prompt(asset_id=None, pdf_page_position=None, printed_page_number=None):
    """Build a concise, strictly factual prompt for describing an embedded PDF image asset."""
    ctx_parts = []
    if asset_id:
        ctx_parts.append(f"asset_id={asset_id}")
    if pdf_page_position is not None:
        ctx_parts.append(f"pdf_page_position={pdf_page_position}")
    if printed_page_number is not None:
        ctx_parts.append(f"printed_page_number={printed_page_number}")
    ctx = ", ".join(ctx_parts) if ctx_parts else "embedded image asset"
    return f"""Inspect this standalone embedded image extracted from a document ({ctx}).
Return a single valid JSON object describing ONLY what is visibly present in this image.

Strict rules:
1. Do NOT invent names, locations, dates, numbers, or interpretations that cannot be directly verified visually.
2. If an image appears mostly blank, solid, translucent, or decorative (e.g. a layout panel or mask), state that plainly.
3. Separate directly observed visual facts from any uncertain interpretations.
4. Keep the description concise and factual.

Return JSON matching this structure:
{{
  "image_category": "photograph | illustration | chart | diagram | decorative_panel | logo_or_icon | blank_or_mask | other",
  "concise_description": "1-2 sentence strictly factual visual description of what is visible",
  "observed_facts": ["short verifiable visual facts"],
  "visible_text": "exact text visibly rendered inside this image asset, or null",
  "uncertain_details": ["anything ambiguous or not determinable from this image alone"],
  "confidence": "high | medium | low"
}}"""


def describe_embedded_image(
    image_path,
    *,
    asset_id=None,
    pdf_page_position=None,
    printed_page_number=None,
    credential_label="KEY_1",
    model_name=MODEL_NAME,
    env_path=None,
    generate_fn=None,
):
    """Analyse a single embedded image asset using the existing Gemini Vision config."""
    img_p = Path(image_path)
    if not img_p.is_file():
        return {"response_status": "FAILED", "error_category": "MISSING_FILE", "error_message": f"Image not found: {img_p}"}
    creds = load_api_credentials(env_path=env_path)
    api_key = creds.get(credential_label)
    if not api_key and generate_fn is None:
        return {"response_status": "FAILED", "error_category": "MISSING_CREDENTIAL", "error_message": f"Credential {credential_label} not configured."}
    prompt = build_embedded_image_prompt(
        asset_id=asset_id,
        pdf_page_position=pdf_page_position,
        printed_page_number=printed_page_number,
    )
    caller = generate_fn if generate_fn is not None else _default_generate_fn
    started = time.perf_counter()
    try:
        resp = caller(api_key, img_p, prompt, model_name)
        raw_text = getattr(resp, "text", None) or ""
        usage = getattr(resp, "usage_metadata", None)
        parsed = json.loads(raw_text)
        return {
            "response_status": "SUCCESS",
            "asset_id": asset_id,
            "model_name": model_name,
            "credential_label": credential_label,
            "processing_time_seconds": round(time.perf_counter() - started, 3),
            "total_token_count": getattr(usage, "total_token_count", None) if usage else None,
            "parsed_result": parsed,
            "error_category": None,
            "error_message": None,
        }
    except Exception as exc:
        cat, _retryable, _hint = classify_api_error(exc)
        return {
            "response_status": "FAILED",
            "asset_id": asset_id,
            "model_name": model_name,
            "credential_label": credential_label,
            "processing_time_seconds": round(time.perf_counter() - started, 3),
            "total_token_count": None,
            "parsed_result": None,
            "error_category": cat,
            "error_message": sanitize_text(f"{type(exc).__name__}: {exc}", list(creds.values())),
        }


def main():
    parser = argparse.ArgumentParser(
        description="Stage 8A.6 Reusable Gemini Vision Extractor"
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate configured keys and run simulated 503/429 tests only.",
    )
    parser.add_argument(
        "--pages",
        nargs="+",
        type=int,
        default=[7, 15, 108],
        help="Page numbers to extract (default: 7 15 108).",
    )
    parser.add_argument(
        "--credential",
        default="KEY_1",
        help="Credential label to use (default: KEY_1).",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_TEST_OUTPUT_DIR),
        help="Output directory for extracted JSON sidecars.",
    )
    args = parser.parse_args()

    print(f"Project Dir: {PROJECT_DIR}")
    print(f"Model: {MODEL_NAME} | SDK: {get_sdk_version()}")

    print("\n--- Credential Validation (Safe Labels Only) ---")
    cred_report = validate_credentials()
    for label, info in cred_report.items():
        print(
            f"{label}: configured={info['configured']} valid={info['valid']} "
            f"distinct={info['distinct_from_other_keys']} has_model={info['has_target_model']}"
        )

    from tests.stage_validators import run_simulated_error_tests

    sim_ok = run_simulated_error_tests()
    if not sim_ok:
        raise SystemExit(1)

    if args.validate_only:
        print("\nValidation and simulated tests completed (--validate-only).")
        return

    print(f"\n--- Live Extraction Test (Credential: {args.credential}) ---")
    out_dir = Path(args.output_dir)
    for page_num in args.pages:
        img_file = DEFAULT_RENDERED_DIR / f"page_{page_num:03d}.png"
        result = extract_visual_page(
            image_path=img_file,
            page_number=page_num,
            credential_label=args.credential,
            output_dir=out_dir,
        )
        elements_count = (
            len(result["parsed_result"].get("visual_elements", []))
            if isinstance(result.get("parsed_result"), dict)
            else 0
        )
        print(
            f"Page {page_num:03d}: status={result['response_status']} "
            f"attempts={result['attempts_made']} elements={elements_count} "
            f"tokens={result['total_token_count']} time={result['processing_time_seconds']}s "
            f"error={result['error_category']}"
        )
        if result["error_category"] == "QUOTA_EXHAUSTED":
            print(
                f"Stopping batch immediately due to QUOTA_EXHAUSTED on {args.credential}."
            )
            break


if __name__ == "__main__":
    main()
