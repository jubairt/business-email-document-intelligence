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

        # Skip attachments and named parts (even when inline) so they are not duplicated in the body
        if part.get_content_disposition() == "attachment" or part.get_filename():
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


SUPPORTED_ATTACHMENT_EXTENSIONS = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".csv": "csv",
    ".txt": "txt",
    ".md": "md",
}

SUPPORTED_MIME_TO_FORMAT = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "text/csv": "csv",
    "application/csv": "csv",
    "application/vnd.ms-excel": "csv",
    "text/plain": "txt",
    "text/markdown": "md",
    "text/x-markdown": "md",
}

DANGEROUS_ATTACHMENT_EXTENSIONS = {
    ".exe", ".dll", ".bat", ".cmd", ".ps1", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".scr", ".com", ".pif",
    ".msi", ".msp", ".hta", ".cpl", ".jar", ".docm", ".xlsm", ".pptm",
}

DEFAULT_MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024  # 50 MB per attachment
MAX_OOXML_UNCOMPRESSED_BYTES = 200 * 1024 * 1024  # 200 MB max expanded OOXML size
MAX_OOXML_COMPRESSION_RATIO = 100  # Block suspected ZIP bombs (>100x expansion)

OUTCOME_COMPLETE_SUCCESS = "COMPLETE_SUCCESS"
OUTCOME_PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
OUTCOME_TOTAL_FAILURE = "TOTAL_FAILURE"


def identify_attachment_format(original_filename, content_type, payload=None):
    """Identify an attachment's canonical format using extension, MIME type, and signature.

    Returns (file_format, reason) where file_format is one of
    {'pdf', 'docx', 'xlsx', 'csv', 'txt', 'md'} or None if unsupported/blocked.
    """
    filename_str = str(original_filename or "").strip()
    ext = Path(filename_str).suffix.lower() if filename_str else ""
    mime = str(content_type or "").split(";")[0].strip().lower()

    if ext in DANGEROUS_ATTACHMENT_EXTENSIONS:
        return None, f"Blocked dangerous or macro-enabled attachment extension '{ext}'."

    if ext == ".xls" or (
        mime == "application/vnd.ms-excel"
        and ext != ".csv"
        and payload is not None
        and bytes(payload).startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    ):
        return None, "Legacy binary .xls format is not supported in Phase 1; convert to .xlsx or .csv."

    if ext in SUPPORTED_ATTACHMENT_EXTENSIONS:
        ext_fmt = SUPPORTED_ATTACHMENT_EXTENSIONS[ext]
        mime_fmt = SUPPORTED_MIME_TO_FORMAT.get(mime)
        # Disallow incompatible explicit MIME vs extension mismatches while allowing generic/plain MIME types
        generic_mimes = {
            "",
            "application/octet-stream",
            "binary/octet-stream",
            "application/download",
            "text/plain",
        }
        if mime_fmt and mime_fmt != ext_fmt and mime not in generic_mimes:
            # Windows often labels .csv as application/vnd.ms-excel (already mapped to csv above)
            return None, (
                f"Mismatched MIME type '{mime}' for extension '{ext}'."
            )
        return ext_fmt, None

    if ext:
        return None, f"Unsupported attachment extension '{ext}' (MIME '{mime or 'unknown'}')."

    if mime in SUPPORTED_MIME_TO_FORMAT:
        if mime == "application/vnd.ms-excel":
            return None, "Ambiguous MIME 'application/vnd.ms-excel' without '.csv' extension."
        return SUPPORTED_MIME_TO_FORMAT[mime], None

    return None, f"Unsupported attachment MIME type '{mime or 'unknown'}'."


def _validate_attachment_signature(file_format, payload, filename_label):
    """Validate basic file signature consistency and block disguised binaries/macros.

    Returns (is_valid, error_message, warnings_list).
    """
    import io
    import zipfile

    notes = []
    if not payload:
        return False, f"Attachment '{filename_label}' is empty and was skipped.", notes

    head = payload[:32]
    # Reject disguised executable binaries across all document formats
    if head.startswith(b"MZ") or head.startswith(b"\x7fELF") or head[:4] in (
        b"\xca\xfe\xba\xbe",
        b"\xfe\xed\xfa\xce",
        b"\xfe\xed\xfa\xcf",
        b"\xcf\xfa\xed\xfe",
    ):
        return (
            False,
            f"Attachment '{filename_label}' has an executable binary signature disguised as '{file_format}'.",
            notes,
        )

    guessed_mime = None
    try:
        import filetype
        kind = filetype.guess(payload)
        if kind is not None:
            guessed_mime = kind.mime
    except Exception:
        guessed_mime = None

    if file_format == "pdf":
        if not payload.lstrip().startswith(b"%PDF"):
            return (
                False,
                f"Attachment '{filename_label}' does not contain valid PDF data.",
                notes,
            )
        if guessed_mime and guessed_mime != "application/pdf":
            return (
                False,
                f"Attachment '{filename_label}' signature matched '{guessed_mime}' instead of PDF.",
                notes,
            )
        return True, None, notes

    if file_format in ("docx", "xlsx"):
        # OLE2 container may be encrypted/password-protected OOXML — allow extractor to report cleanly
        if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            notes.append(
                f"Attachment '{filename_label}' uses an OLE2 wrapper (possibly password-protected); extractor will verify."
            )
            return True, None, notes

        # Reject completely unrelated detected binary formats (e.g. PNG/ELF/PDF renamed to .docx)
        if guessed_mime and guessed_mime not in (
            "application/zip",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ):
            return (
                False,
                f"Attachment '{filename_label}' has signature '{guessed_mime}' and is not a valid {file_format.upper()} archive.",
                notes,
            )

        if zipfile.is_zipfile(io.BytesIO(payload)):
            try:
                with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                    infos = zf.infolist()
                    total_uncompressed = sum(max(0, int(zi.file_size)) for zi in infos)
                    total_compressed = sum(max(0, int(zi.compress_size)) for zi in infos)
                    if total_uncompressed > MAX_OOXML_UNCOMPRESSED_BYTES:
                        return (
                            False,
                            f"Attachment '{filename_label}' expanded size ({total_uncompressed} bytes) exceeds safety limit ({MAX_OOXML_UNCOMPRESSED_BYTES} bytes).",
                            notes,
                        )
                    if total_compressed > 0 and (total_uncompressed / total_compressed) > MAX_OOXML_COMPRESSION_RATIO:
                        return (
                            False,
                            f"Attachment '{filename_label}' has suspicious compression ratio ({total_uncompressed / total_compressed:.1f}x) and was blocked as a potential ZIP bomb.",
                            notes,
                        )
                    names = {zi.filename for zi in infos}
                    lower_names = {n.lower() for n in names}
                    if any(n.endswith("vbaproject.bin") for n in lower_names):
                        return (
                            False,
                            f"Attachment '{filename_label}' contains embedded VBA macros and was blocked.",
                            notes,
                        )
                    if file_format == "docx" and "word/document.xml" not in lower_names:
                        notes.append(
                            f"Attachment '{filename_label}' ZIP archive lacks 'word/document.xml'; extractor will validate."
                        )
                    elif file_format == "xlsx" and "xl/workbook.xml" not in lower_names:
                        notes.append(
                            f"Attachment '{filename_label}' ZIP archive lacks 'xl/workbook.xml'; extractor will validate."
                        )
            except Exception as exc:
                notes.append(
                    f"Attachment '{filename_label}' OOXML structure check failed ({exc}); extractor will handle safely."
                )
        else:
            notes.append(
                f"Attachment '{filename_label}' is not a valid ZIP OOXML container; extractor will handle safely."
            )
        return True, None, notes

    if file_format in ("csv", "txt", "md"):
        if guessed_mime is not None:
            return (
                False,
                f"Attachment '{filename_label}' contains binary '{guessed_mime}' data instead of plain {file_format.upper()} text.",
                notes,
            )
        has_utf16_bom = payload.startswith(b"\xff\xfe") or payload.startswith(b"\xfe\xff")
        if b"\x00" in payload and not has_utf16_bom:
            return (
                False,
                f"Attachment '{filename_label}' contains unexpected NUL binary bytes for a {file_format.upper()} file.",
                notes,
            )
        return True, None, notes

    return False, f"Unsupported format '{file_format}'.", notes


def extract_attachments(
    msg,
    output_dir,
    warnings,
    errors,
    allowed_formats=None,
    max_attachment_bytes=DEFAULT_MAX_ATTACHMENT_BYTES,
):
    """Find supported attachments in MIME parts, validate, save to output_dir, and hash them.

    Returns (attachments, attachment_hashes, unsupported_attachments).
    """
    attachments = []
    attachment_hashes = {}
    unsupported_attachments = []
    att_index = 0

    target_formats = (
        set(allowed_formats)
        if allowed_formats is not None
        else set(SUPPORTED_ATTACHMENT_EXTENSIONS.values())
    )

    Path(output_dir).mkdir(parents=True, exist_ok=True)

    for part in msg.walk():
        if part.is_multipart():
            continue

        content_type = str(part.get_content_type() or "").strip().lower()
        disposition = str(part.get_content_disposition() or "").strip().lower() or None
        original_filename = part.get_filename()

        # Skip inline body parts (text/plain or text/html without filename or attachment disposition)
        is_explicit_doc_mime = content_type in (
            "application/pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        is_attachment_part = (
            disposition == "attachment"
            or bool(original_filename)
            or is_explicit_doc_mime
        )
        if not is_attachment_part:
            continue

        try:
            payload = part.get_payload(decode=True)
        except Exception as exc:
            label = original_filename or f"attachment_{att_index + 1}"
            errors.append(f"Failed to decode attachment '{label}': {exc}")
            unsupported_attachments.append(
                {
                    "original_filename": original_filename or "",
                    "content_type": content_type,
                    "status": "REJECTED",
                    "reason": f"MIME decode failure: {exc}",
                }
            )
            continue

        file_format, format_reason = identify_attachment_format(
            original_filename, content_type, payload=payload
        )
        if file_format is None or file_format not in target_formats:
            reason = format_reason or f"Format '{file_format}' is not enabled."
            label = original_filename or content_type or "unnamed_attachment"
            if allowed_formats is None:
                warnings.append(f"Skipped unsupported/blocked attachment '{label}': {reason}")
                unsupported_attachments.append(
                    {
                        "original_filename": original_filename or "",
                        "content_type": content_type,
                        "detected_format": file_format,
                        "status": "BLOCKED" if Path(str(original_filename or "")).suffix.lower() in DANGEROUS_ATTACHMENT_EXTENSIONS else "UNSUPPORTED",
                        "reason": reason,
                    }
                )
            continue

        att_index += 1
        ext = f".{file_format}"
        if not original_filename:
            warnings.append(
                f"Attachment #{att_index} has no filename; using fallback name."
            )

        safe_name = make_safe_filename(
            original_filename, f"attachment_{att_index}{ext}"
        )
        if not safe_name.lower().endswith(ext):
            safe_name = f"{safe_name}{ext}"

        if not payload:
            msg_err = f"Attachment '{safe_name}' is empty and was skipped."
            errors.append(msg_err)
            unsupported_attachments.append(
                {
                    "original_filename": original_filename or "",
                    "content_type": content_type,
                    "detected_format": file_format,
                    "status": "REJECTED",
                    "reason": msg_err,
                }
            )
            continue

        if max_attachment_bytes and len(payload) > int(max_attachment_bytes):
            msg_err = (
                f"Attachment '{safe_name}' exceeds size limit "
                f"({len(payload)} bytes > {int(max_attachment_bytes)} bytes)."
            )
            errors.append(msg_err)
            unsupported_attachments.append(
                {
                    "original_filename": original_filename or "",
                    "content_type": content_type,
                    "detected_format": file_format,
                    "status": "REJECTED",
                    "reason": msg_err,
                }
            )
            continue

        sig_ok, sig_err, sig_notes = _validate_attachment_signature(
            file_format, payload, safe_name
        )
        warnings.extend(sig_notes)
        if not sig_ok:
            errors.append(sig_err)
            unsupported_attachments.append(
                {
                    "original_filename": original_filename or "",
                    "content_type": content_type,
                    "detected_format": file_format,
                    "status": "REJECTED",
                    "reason": sig_err,
                }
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
                "file_format": file_format,
                "size_bytes": len(payload),
                "sha256": file_hash,
            }
        )

    return attachments, attachment_hashes, unsupported_attachments


def extract_pdf_attachments(msg, output_dir, warnings, errors):
    """Backward-compatible helper that finds only PDF attachments in MIME parts."""
    attachments, attachment_hashes, _ = extract_attachments(
        msg, output_dir, warnings, errors, allowed_formats={"pdf"}
    )
    return attachments, attachment_hashes


def process_eml(eml_path, output_dir="data", max_attachment_bytes=DEFAULT_MAX_ATTACHMENT_BYTES):
    """Read an .eml file, extract metadata, body, and supported attachments with hashes."""
    warnings = []
    errors = []

    result = {
        "success": False,
        "processing_outcome": OUTCOME_TOTAL_FAILURE,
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
        "unsupported_attachments": [],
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
    attachments, attachment_hashes, unsupported_attachments = extract_attachments(
        msg,
        output_dir,
        warnings,
        errors,
        max_attachment_bytes=max_attachment_bytes,
    )
    result["attachments"] = attachments
    result["attachment_hashes"] = attachment_hashes
    result["unsupported_attachments"] = unsupported_attachments

    has_issues = bool(errors or unsupported_attachments)
    has_valid_body = bool(
        (result["body"].get("plain_text") or "").strip()
        or (result["body"].get("html") or "").strip()
    )
    if not has_issues:
        result["processing_outcome"] = OUTCOME_COMPLETE_SUCCESS
        result["success"] = True
    elif len(attachments) > 0:
        # Valid attachments were extracted alongside rejected/failed ones
        result["processing_outcome"] = OUTCOME_PARTIAL_SUCCESS
        result["success"] = True
    elif has_valid_body:
        result["processing_outcome"] = OUTCOME_PARTIAL_SUCCESS
        result["success"] = False
    else:
        result["processing_outcome"] = OUTCOME_TOTAL_FAILURE
        result["success"] = False

    return result
