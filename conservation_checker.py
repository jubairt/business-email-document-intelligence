"""Domain-agnostic source-to-extraction conservation checker (Phase 5).

Measures measurable conservation properties between source documents and
canonical extracted unit records WITHOUT claiming complete semantic accuracy:
- Digital PDF pages: exact vs normalized numeric-token recall & native char ratio.
- DOCX: paragraph count & non-empty table row/cell counts.
- XLSX & CSV: non-empty row/cell counts.

Always distinguishes exact matches, normalized matches, and unexplained
mismatches, and emits explicit review warnings whenever verification is partial.
"""

import csv
from pathlib import Path
import re


_CURRENCY_RE = re.compile(r"[$€£¥₹]|(?:USD|EUR|GBP|JPY|CHF|CAD|AUD|INR)\b", re.IGNORECASE)
_NUM_TOKEN_RE = re.compile(
    r"(?:[$€£¥₹]\s*)?(?:\(\s*)?-?\d[\d,]*(?:\.\d+)?(?:\s*%|\s*(?:bn|mn|m|k))?(?:\s*\))?",
    re.IGNORECASE,
)


def _extract_raw_numeric_tokens(text):
    """Extract stripped numeric/currency/percentage tokens from arbitrary text."""
    return [m.group(0).strip() for m in _NUM_TOKEN_RE.finditer(str(text or "")) if re.search(r"\d", m.group(0))]


def normalize_numeric_token(token):
    """Normalize a numeric token across commas, parentheses negatives, currencies, and spaces."""
    raw = str(token or "").strip()
    if not raw:
        return ""
    neg = False
    if raw.startswith("(") and raw.endswith(")"):
        neg = True
        raw = raw[1:-1].strip()
    if raw.startswith("-"):
        neg = True
        raw = raw[1:].strip()
    is_pct = raw.endswith("%")
    raw = raw.rstrip("%").strip()
    raw = _CURRENCY_RE.sub("", raw).strip()
    raw = raw.replace(",", "").replace(" ", "").lower()
    # Normalize trailing zeros on decimals (e.g. 100.00 -> 100, 4.20 -> 4.2)
    m = re.fullmatch(r"(\d+)(?:\.(\d+))?(bn|mn|m|k)?", raw)
    if m:
        whole, frac, suffix = m.group(1), m.group(2), m.group(3) or ""
        whole = whole.lstrip("0") or "0"
        if frac:
            frac = frac.rstrip("0")
        num_str = f"{whole}.{frac}" if frac else whole
        raw = f"{num_str}{suffix}"
    sign = "-" if neg and raw != "0" else ""
    pct = "%" if is_pct else ""
    return f"{sign}{raw}{pct}"


def _iter_tables(unit_record):
    """Yield table dicts from either canonical_page_v1 (content.local_tables) or raw page JSON (tables_data)."""
    if not isinstance(unit_record, dict):
        return
    for tbl in unit_record.get("tables_data") or []:
        if isinstance(tbl, dict):
            yield tbl
    content_obj = unit_record.get("content")
    if isinstance(content_obj, dict):
        for tbl in content_obj.get("local_tables") or []:
            if isinstance(tbl, dict):
                yield tbl


def _canonical_unit_text(unit_record):
    """Collect text and table-cell text from a canonical page/unit record."""
    parts = []
    if not isinstance(unit_record, dict):
        return ""
    for key in ("raw_markdown", "text", "content"):
        val = unit_record.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val)
    content_obj = unit_record.get("content")
    if isinstance(content_obj, dict):
        for key in ("ocr_extracted_markdown", "native_pdf_text", "raw_markdown"):
            val = content_obj.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val)
        for blk in content_obj.get("structured_blocks") or []:
            if isinstance(blk, dict):
                for k in ("text", "exact_text", "content", "markdown"):
                    if str(blk.get(k) or "").strip():
                        parts.append(str(blk[k]))
    for tbl in _iter_tables(unit_record):
        for h in tbl.get("headers") or []:
            if str(h or "").strip():
                parts.append(str(h))
        for row in tbl.get("rows") or []:
            if isinstance(row, (list, tuple)):
                for cell in row:
                    if str(cell or "").strip():
                        parts.append(str(cell))
    for blk in unit_record.get("elements") or unit_record.get("blocks") or []:
        if isinstance(blk, dict):
            for k in ("text", "exact_text", "content"):
                if str(blk.get(k) or "").strip():
                    parts.append(str(blk[k]))
    return "\n".join(parts)


def _canonical_table_counts(unit_record):
    """Count non-empty table rows and cells in a canonical unit record."""
    row_count = 0
    cell_count = 0
    for tbl in _iter_tables(unit_record):
        headers = tbl.get("headers") or []
        if any(str(h or "").strip() for h in headers):
            row_count += 1
            cell_count += sum(1 for h in headers if str(h or "").strip())
        for row in tbl.get("rows") or []:
            if isinstance(row, (list, tuple)):
                non_empty = sum(1 for c in row if str(c or "").strip())
                if non_empty > 0:
                    row_count += 1
                    cell_count += non_empty
    return row_count, cell_count


def compare_numeric_tokens(source_text, extracted_text):
    """Compare numeric tokens distinguishing exact, normalized, and unexplained mismatches."""
    src_tokens = _extract_raw_numeric_tokens(source_text)
    ext_tokens = _extract_raw_numeric_tokens(extracted_text)
    ext_raw_set = set(ext_tokens)
    ext_norm_set = {normalize_numeric_token(t) for t in ext_tokens if normalize_numeric_token(t)}

    exact_matches = []
    normalized_matches = []
    unexplained_mismatches = []

    for tok in src_tokens:
        if tok in ext_raw_set:
            exact_matches.append(tok)
        else:
            nt = normalize_numeric_token(tok)
            if nt and nt in ext_norm_set:
                normalized_matches.append(tok)
            else:
                unexplained_mismatches.append(tok)

    total = len(src_tokens)
    recall = round((len(exact_matches) + len(normalized_matches)) / total, 4) if total > 0 else None
    return {
        "source_token_count": total,
        "extracted_token_count": len(ext_tokens),
        "exact_match_count": len(exact_matches),
        "normalized_match_count": len(normalized_matches),
        "unexplained_mismatch_count": len(unexplained_mismatches),
        "unexplained_mismatches": unexplained_mismatches[:50],
        "numeric_recall": recall,
    }


def check_pdf_page_conservation(native_text, unit_record):
    """Compare a digital PDF page's native PyMuPDF text against its canonical record."""
    src = str(native_text or "")
    ext = _canonical_unit_text(unit_record)
    src_chars = len(re.sub(r"\s+", "", src))
    ext_chars = len(re.sub(r"\s+", "", ext))
    char_ratio = round(ext_chars / src_chars, 4) if src_chars > 0 else None
    nums = compare_numeric_tokens(src, ext)
    warnings = []
    if src_chars == 0:
        warnings.append("No native PDF text present (scanned/image page); native conservation check not applicable.")
    else:
        if char_ratio is not None and char_ratio < 0.85:
            warnings.append(f"Extracted character ratio is low ({char_ratio:.2%}) vs native PDF text.")
        if nums["unexplained_mismatch_count"] > 0:
            warnings.append(
                f"{nums['unexplained_mismatch_count']} source numeric token(s) not matched in extracted content."
            )
    status = "NOT_APPLICABLE" if src_chars == 0 else ("PASS" if not warnings else "REVIEW_NEEDED")
    return {
        "format": "pdf",
        "status": status,
        "native_chars_nonws": src_chars,
        "extracted_chars_nonws": ext_chars,
        "char_ratio": char_ratio,
        "numeric": nums,
        "warnings": warnings,
    }


def check_csv_conservation(csv_path, unit_records):
    """Compare non-empty CSV rows and cells against canonical unit records."""
    path = Path(csv_path)
    src_rows = 0
    src_cells = 0
    with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.reader(fh)
        for row in reader:
            non_empty = sum(1 for c in row if str(c or "").strip())
            if non_empty > 0:
                src_rows += 1
                src_cells += non_empty

    ext_rows = 0
    ext_cells = 0
    for u in unit_records or []:
        r, c = _canonical_table_counts(u)
        ext_rows += r
        ext_cells += c

    warnings = []
    if ext_rows < src_rows or ext_cells < src_cells:
        warnings.append(
            f"Canonical table counts ({ext_rows} rows, {ext_cells} cells) below CSV source ({src_rows} rows, {src_cells} cells)."
        )
    return {
        "format": "csv",
        "status": "PASS" if not warnings else "REVIEW_NEEDED",
        "source_rows": src_rows,
        "source_cells": src_cells,
        "extracted_rows": ext_rows,
        "extracted_cells": ext_cells,
        "warnings": warnings,
    }


def check_xlsx_conservation(xlsx_path, unit_records):
    """Compare non-empty XLSX worksheet rows/cells against canonical unit records."""
    import openpyxl

    wb = openpyxl.load_workbook(str(xlsx_path), read_only=True, data_only=True)
    src_rows = 0
    src_cells = 0
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                non_empty = sum(1 for v in row if v is not None and str(v).strip() != "")
                if non_empty > 0:
                    src_rows += 1
                    src_cells += non_empty
    finally:
        wb.close()

    ext_rows = 0
    ext_cells = 0
    for u in unit_records or []:
        r, c = _canonical_table_counts(u)
        ext_rows += r
        ext_cells += c

    warnings = []
    if ext_rows < src_rows or ext_cells < src_cells:
        warnings.append(
            f"Canonical table counts ({ext_rows} rows, {ext_cells} cells) below XLSX source ({src_rows} rows, {src_cells} cells)."
        )
    return {
        "format": "xlsx",
        "status": "PASS" if not warnings else "REVIEW_NEEDED",
        "source_rows": src_rows,
        "source_cells": src_cells,
        "extracted_rows": ext_rows,
        "extracted_cells": ext_cells,
        "warnings": warnings,
    }


def check_docx_conservation(docx_path, unit_records):
    """Compare DOCX non-empty paragraphs and table rows/cells against canonical records."""
    import docx

    doc = docx.Document(str(docx_path))
    src_paras = sum(1 for p in doc.paragraphs if (p.text or "").strip())
    src_rows = 0
    src_cells = 0
    for tbl in doc.tables:
        for row in tbl.rows:
            non_empty = sum(1 for cell in row.cells if (cell.text or "").strip())
            if non_empty > 0:
                src_rows += 1
                src_cells += non_empty

    ext_rows = 0
    ext_cells = 0
    ext_text_parts = []
    for u in unit_records or []:
        r, c = _canonical_table_counts(u)
        ext_rows += r
        ext_cells += c
        ext_text_parts.append(_canonical_unit_text(u))
    src_text = "\n".join(p.text for p in doc.paragraphs if (p.text or "").strip())
    nums = compare_numeric_tokens(src_text, "\n".join(ext_text_parts))

    warnings = []
    if ext_rows < src_rows or ext_cells < src_cells:
        warnings.append(
            f"Canonical table counts ({ext_rows} rows, {ext_cells} cells) below DOCX source ({src_rows} rows, {src_cells} cells)."
        )
    if nums["unexplained_mismatch_count"] > 0:
        warnings.append(
            f"{nums['unexplained_mismatch_count']} paragraph numeric token(s) not matched in extracted content."
        )
    return {
        "format": "docx",
        "status": "PASS" if not warnings else "REVIEW_NEEDED",
        "source_paragraphs": src_paras,
        "source_rows": src_rows,
        "source_cells": src_cells,
        "extracted_rows": ext_rows,
        "extracted_cells": ext_cells,
        "numeric": nums,
        "warnings": warnings,
    }
