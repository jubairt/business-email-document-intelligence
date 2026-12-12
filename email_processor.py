"""Email intake and MIME attachment extraction."""

import email
import hashlib
import os
import re
from email import policy
from pathlib import Path


def calculate_sha256(file_path):
    """Calculate the SHA-256 hash of a file in small chunks to save memory."""
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            sha256.update(chunk)
    return sha256.hexdigest()


def make_safe_filename(filename, fallback_name):
    """Clean an attachment filename and fall back to a safe default if missing."""
    if not filename:
        return fallback_name

    # Keep only the base filename so folder paths cannot sneak in
    clean_name = os.path.basename(filename).strip()
    clean_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", clean_name)

    if not clean_name:
        return fallback_name
    return clean_name


def get_unique_path(output_dir, filename):
    """Return a file path inside output_dir without overwriting existing files."""
    target = Path(output_dir) / filename
    if not target.exists():
        return target

    stem = target.stem
    suffix = target.suffix
    counter = 1
    while True:
        candidate = Path(output_dir) / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def extract_email_bodies(msg, warnings):
    """Extract plain-text and HTML bodies while keeping quoted thread history."""
    plain_parts = []
    html_parts = []

    for part in msg.walk():
        if part.is_multipart():
            continue

        # Skip attachments so we only collect the email message text
        if part.get_content_disposition() == "attachment":
            continue

        content_type = part.get_content_type()
        if content_type not in ("text/plain", "text/html"):
            continue

        try:
            text = part.get_content()
        except Exception as exc:
            warnings.append(f"Could not decode {content_type} body part: {exc}")
            continue

        if isinstance(text, bytes):
            charset = part.get_content_charset() or "utf-8"
            text = text.decode(charset, errors="replace")

        if content_type == "text/plain":
            plain_parts.append(text)
        elif content_type == "text/html":
            html_parts.append(text)

    return {
        "plain_text": "\n".join(plain_parts).strip(),
        "html": "\n".join(html_parts).strip(),
    }


def extract_pdf_attachments(msg, output_dir, warnings, errors):
    """Find PDF attachments in MIME parts, save them to output_dir, and hash them."""
    attachments = []
    attachment_hashes = {}
    pdf_index = 0

    Path(output_dir).mkdir(parents=True, exist_ok=True)

    for part in msg.walk():
        if part.is_multipart():
            continue

        content_type = part.get_content_type()
        disposition = part.get_content_disposition()
        original_filename = part.get_filename()

        is_pdf_type = content_type == "application/pdf"
        is_pdf_name = bool(
            original_filename and original_filename.lower().endswith(".pdf")
        )
        is_attachment = disposition == "attachment" or original_filename is not None

        # Only process parts that are PDFs or PDF-named attachments
        if not (is_pdf_type or (is_attachment and is_pdf_name)):
            continue

        pdf_index += 1
        if not original_filename:
            warnings.append(
                f"Attachment #{pdf_index} has no filename; using fallback name."
            )

        safe_name = make_safe_filename(
            original_filename, f"attachment_{pdf_index}.pdf"
        )
        if not safe_name.lower().endswith(".pdf"):
            safe_name = f"{safe_name}.pdf"

        try:
            payload = part.get_payload(decode=True)
        except Exception as exc:
            errors.append(f"Failed to decode attachment '{safe_name}': {exc}")
            continue

        if not payload:
            errors.append(f"Attachment '{safe_name}' is empty and was skipped.")
            continue

        if not payload.lstrip().startswith(b"%PDF"):
            errors.append(
                f"Attachment '{safe_name}' does not contain valid PDF data."
            )
            continue

        save_path = get_unique_path(output_dir, safe_name)
        try:
            with open(save_path, "wb") as out_file:
                out_file.write(payload)
            file_hash = calculate_sha256(save_path)
        except Exception as exc:
            errors.append(f"Failed to save attachment '{safe_name}': {exc}")
            continue

        attachment_hashes[save_path.name] = file_hash
        attachments.append(
            {
                "original_filename": original_filename or "",
                "saved_filename": save_path.name,
                "saved_path": str(save_path),
                "content_type": content_type,
                "size_bytes": len(payload),
                "sha256": file_hash,
            }
        )

    return attachments, attachment_hashes


def process_eml(eml_path, output_dir="data"):
    """Read an .eml file, extract metadata, body, and PDF attachments with hashes."""
    warnings = []
    errors = []

    result = {
        "success": False,
        "eml_path": str(eml_path),
        "eml_sha256": None,
        "metadata": {
            "subject": "",
            "from": "",
            "to": "",
            "cc": "",
            "date": "",
            "message_id": "",
            "in_reply_to": "",
            "references": "",
        },
        "body": {
            "plain_text": "",
            "html": "",
        },
        "attachments": [],
        "attachment_hashes": {},
        "warnings": warnings,
        "errors": errors,
    }

    eml_file = Path(eml_path)
    if not eml_file.exists():
        errors.append(f"Email file does not exist: {eml_path}")
        return result

    if not eml_file.is_file():
        errors.append(f"Email path is not a file: {eml_path}")
        return result

    # Hash the original .eml file before parsing
    try:
        result["eml_sha256"] = calculate_sha256(eml_file)
    except Exception as exc:
        errors.append(f"Could not read email file '{eml_path}': {exc}")
        return result

    # Parse the MIME structure using Python's built-in email library
    try:
        with open(eml_file, "rb") as f:
            msg = email.message_from_binary_file(f, policy=policy.default)
    except Exception as exc:
        errors.append(f"Invalid or unreadable email file '{eml_path}': {exc}")
        return result

    if not msg.keys():
        errors.append(f"Email file '{eml_path}' contains no valid email headers.")
        return result

    result["metadata"] = {
        "subject": str(msg.get("Subject", "") or ""),
        "from": str(msg.get("From", "") or ""),
        "to": str(msg.get("To", "") or ""),
        "cc": str(msg.get("Cc", "") or ""),
        "date": str(msg.get("Date", "") or ""),
        "message_id": str(msg.get("Message-ID", "") or ""),
        "in_reply_to": str(msg.get("In-Reply-To", "") or ""),
        "references": str(msg.get("References", "") or ""),
    }

    result["body"] = extract_email_bodies(msg, warnings)
    attachments, attachment_hashes = extract_pdf_attachments(
        msg, output_dir, warnings, errors
    )
    result["attachments"] = attachments
    result["attachment_hashes"] = attachment_hashes
    result["success"] = len(errors) == 0

    return result
