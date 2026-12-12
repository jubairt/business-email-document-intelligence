"""Reusable Gemini Vision visual-page extraction component (Stage 8A.6).

Supports multi-key configuration from .env using safe credential labels
(KEY_1, KEY_2, KEY_3) without ever exposing actual API keys, enforces strict
quota-handling rules (stop on 429 without rotating keys to bypass limits),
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

MODEL_NAME = "gemini-2.5-flash"
PROMPT_VERSION = "stage8b_v1"
MAX_RETRY_ATTEMPTS = 3
BASE_BACKOFF_SECONDS = 1.5

CREDENTIAL_ENV_VARS = [
    ("KEY_1", "GEMINI_API_KEY_1"),
    ("KEY_2", "GEMINI_API_KEY_2"),
    ("KEY_3", "GEMINI_API_KEY_3"),
]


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

    Returns a dictionary mapping safe labels ('KEY_1', 'KEY_2', 'KEY_3') to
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
- Flowcharts and diagrams: nodes, labels, connectors/arrows, hierarchy, and direction of flow.
- Preserve original reading order, hierarchy, exact reporting periods, signs, currencies, units, and numerical values.

Strict quality rules:
1. Do NOT invent missing values, labels, or connections.
2. Do NOT guess relationships based only on proximity or color similarity.
3. Do NOT infer chart bar/slice values from visual height or size unless an exact printed value or reliably calibrated scale is visible.
4. Preserve negative signs, parentheses for negatives, percentages, currencies, and units exactly as printed.
5. Use null for any field that is not visible or cannot be reliably established.
6. Provide bounding_box as [y_min, x_min, y_max, x_max] normalized 0-1000 ONLY when reliably identifiable; otherwise use null.
7. Explicitly mark unreadable or ambiguous information in uncertainty and uncertain_items.

Return JSON matching this structure:
{{
  "page_number": {page_number},
  "page_layout_type": "string describing layout type (e.g. kpi_infographic, bar_chart, bubble_diagram, donut_charts, flowchart, financial_table, mixed)",
  "visual_elements": [
    {{
      "element_id": "unique string e.g. el_01",
      "element_type": "heading | paragraph | kpi_card | table | table_cell | chart_title | axis_label | legend_item | data_value | chart_series | bubble_node | flowchart_node | explanatory_text | footnote | icon_or_decoration | other",
      "reading_order": 1,
      "exact_text": "exact visible text or null",
      "numerical_value": "number or string preserving sign/format, or null",
      "unit_or_currency": "string or null",
      "description_or_label": "string or null",
      "period_or_context": "string or null",
      "spatial_relationship": "string describing position/panel/hierarchy",
      "bounding_box": [0, 0, 100, 100],
      "evidence": "brief visual evidence from the image",
      "confidence": "high | medium | low",
      "uncertainty": "string describing any ambiguity, or null"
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
      "source_id": "element_id",
      "target_id": "element_id",
      "relationship_type": "label_for_value | legend_to_series | parent_to_child | arrow_to | belongs_to_panel | footnote_for | uncertain",
      "direction": "source_to_target | bidirectional | none",
      "evidence": "visual evidence supporting the link",
      "confidence": "high | medium | low",
      "uncertainty": "string or null"
    }}
  ],
  "uncertain_items": [
    "list of any unreadable, ambiguous, or unresolved elements or relationships"
  ]
}}"""


def classify_api_error(exc):
    """Classify an API or network exception into a clear category and retryability."""
    msg = str(exc)
    upper_msg = msg.upper()
    exc_name = type(exc).__name__

    # Extract retry-after / retryDelay hint if present in the message
    retry_delay = None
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

    # Invalid credentials / permission / bad request: do not retry
    if (
        "401" in upper_msg
        or "403" in upper_msg
        or "API_KEY_INVALID" in upper_msg
        or "PERMISSION_DENIED" in upper_msg
    ):
        return "INVALID_CREDENTIALS", False, None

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
):
    """Extract structured visual elements and relationships from a rendered page PNG.

    - Uses credential_label ('KEY_1', 'KEY_2', 'KEY_3') without exposing keys.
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

    if not api_key:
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

    prompt = build_visual_extraction_prompt(page_number)
    caller = generate_fn if generate_fn is not None else _default_generate_fn

    last_error_category = None
    last_error_message = None

    for attempt in range(1, max_attempts + 1):
        base_record["attempts_made"] = attempt
        base_record["retry_count"] = max(0, attempt - 1)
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
                break

            try:
                parsed = json.loads(raw_text)
            except json.JSONDecodeError as json_err:
                base_record["error_category"] = "INVALID_JSON"
                base_record["error_message"] = f"JSON parse error: {json_err}"
                break

            base_record["parsed_result"] = parsed
            base_record["response_status"] = "SUCCESS"
            base_record["error_category"] = None
            base_record["error_message"] = None
            break

        except Exception as exc:
            category, retryable, retry_hint = classify_api_error(exc)
            last_error_category = category
            last_error_message = sanitize_text(f"{type(exc).__name__}: {exc}", secret_list)
            base_record["error_category"] = last_error_category
            base_record["error_message"] = last_error_message

            # Never retry 429 quota errors or non-retryable errors, and never rotate keys
            if not retryable or attempt >= max_attempts:
                break

            # Exponential backoff with jitter, respecting API retry hints if larger
            exp_delay = base_backoff_seconds * (2 ** (attempt - 1))
            jitter = random.uniform(0.1, 0.6)
            wait_seconds = exp_delay + jitter
            if retry_hint is not None and retry_hint > wait_seconds:
                wait_seconds = min(retry_hint, 30.0)
            sleep_fn(wait_seconds)

    base_record["processing_time_seconds"] = round(
        time.perf_counter() - started_perf, 3
    )

    if output_dir is not None:
        out_path = Path(output_dir) / f"page_{int(page_number):03d}_gemini.json"
        atomic_write_json(base_record, out_path)

    return base_record


def run_simulated_error_tests():
    """Test 503 retry behavior and 429 stop-without-rotation using mocks (zero API calls)."""
    print("--- Simulated Error-Handling Tests ---")
    sample_img = DEFAULT_RENDERED_DIR / "page_007.png"
    if not sample_img.exists():
        print("FAIL: page_007.png not found for simulated test.")
        return False

    # Test 1: 503 twice, then success on attempt 3 (same KEY_1, no key switch)
    used_keys_503 = []
    sleeps_503 = []

    class FakeUsage:
        prompt_token_count = 100
        candidates_token_count = 50
        total_token_count = 150

    class FakeResponse:
        text = '{"page_number": 7, "visual_elements": [], "relationships": [], "uncertain_items": []}'
        usage_metadata = FakeUsage()

    def mock_503_then_ok(api_key, img_path, prompt, model_name):
        used_keys_503.append(api_key)
        if len(used_keys_503) < 3:
            raise RuntimeError("503 UNAVAILABLE: model overloaded, retry-after 0.2")
        return FakeResponse()

    res_503 = extract_visual_page(
        sample_img,
        7,
        credential_label="KEY_1",
        generate_fn=mock_503_then_ok,
        sleep_fn=lambda s: sleeps_503.append(round(s, 3)),
        base_backoff_seconds=0.1,
    )
    ok_503 = (
        res_503["response_status"] == "SUCCESS"
        and res_503["attempts_made"] == 3
        and len(set(used_keys_503)) == 1
        and len(sleeps_503) == 2
        and res_503["credential_label"] == "KEY_1"
    )
    print(
        f"Test 503 retry (max 3 attempts, same key): {'PASS' if ok_503 else 'FAIL'} "
        f"(status={res_503['response_status']}, attempts={res_503['attempts_made']}, sleeps={sleeps_503})"
    )

    # Test 2: 429 RESOURCE_EXHAUSTED stops immediately on attempt 1 without key rotation
    used_keys_429 = []
    sleeps_429 = []

    def mock_429(api_key, img_path, prompt, model_name):
        used_keys_429.append(api_key)
        raise RuntimeError("429 RESOURCE_EXHAUSTED: Quota exceeded for project.")

    res_429 = extract_visual_page(
        sample_img,
        7,
        credential_label="KEY_1",
        generate_fn=mock_429,
        sleep_fn=lambda s: sleeps_429.append(s),
    )
    ok_429 = (
        res_429["response_status"] == "FAILED"
        and res_429["error_category"] == "QUOTA_EXHAUSTED"
        and res_429["attempts_made"] == 1
        and len(used_keys_429) == 1
        and len(sleeps_429) == 0
    )
    print(
        f"Test 429 stop without rotation: {'PASS' if ok_429 else 'FAIL'} "
        f"(status={res_429['response_status']}, category={res_429['error_category']}, attempts={res_429['attempts_made']})"
    )

    return ok_503 and ok_429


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
