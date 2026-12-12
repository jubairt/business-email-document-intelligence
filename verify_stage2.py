"""Simple verification and demonstration script for Stage 2 (email_processor.py)."""

import filecmp
import hashlib
import sys
import tempfile
from pathlib import Path

from email_processor import process_eml


def get_sha256(file_path):
    """Calculate the SHA-256 hash of a file in chunks."""
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            sha256.update(chunk)
    return sha256.hexdigest()


def find_reference_file(project_dir, filename):
    """Look for a reference file inside project_dir/reference_docs or its parent."""
    candidates = [
        project_dir / "reference_docs" / filename,
        project_dir.parent / "reference_docs" / filename,
    ]
    for path in candidates:
        if path.is_file():
            return path, candidates
    return None, candidates


def main():
    # Always resolve paths relative to this script's folder, not the terminal's CWD
    project_dir = Path(__file__).resolve().parent

    eml_path, eml_checked = find_reference_file(
        project_dir, "Financial_Review_Incoming_Email.eml"
    )
    original_pdf_path, pdf_checked = find_reference_file(
        project_dir, "Financial.pdf"
    )

    print("=" * 60)
    print("STAGE 2 VERIFICATION AND DEMONSTRATION")
    print("=" * 60)
    print("Current working dir:", Path.cwd())
    print("Project directory:  ", project_dir)
    print("Resolved EML path:  ", eml_path)
    print("Resolved PDF path:  ", original_pdf_path)

    # Check that required input files exist before running tests
    if eml_path is None or not eml_path.exists():
        print("\nERROR: Input email file not found.")
        print("Checked paths:")
        for p in eml_checked:
            print(" -", p)
        sys.exit(1)

    if original_pdf_path is None or not original_pdf_path.exists():
        print("\nERROR: Original reference PDF file not found.")
        print("Checked paths:")
        for p in pdf_checked:
            print(" -", p)
        sys.exit(1)

    results = {}

    # Use a temporary folder so existing files in data/ are never overwritten
    with tempfile.TemporaryDirectory() as temp_dir:
        print("Temporary output dir:", temp_dir)

        # Run email_processor.process_eml()
        email_result = process_eml(str(eml_path), output_dir=temp_dir)

        # ------------------------------------------------------------
        # Test 1: Email metadata
        # ------------------------------------------------------------
        print("\n--- TEST 1: EMAIL METADATA ---")
        meta = email_result["metadata"]
        print("Subject:   ", meta["subject"])
        print("Sender:    ", meta["from"])
        print("Recipient: ", meta["to"])
        print("Date:      ", meta["date"])
        print("Message-ID:", meta["message_id"])

        metadata_ok = all(
            [
                email_result["success"],
                meta["subject"],
                meta["from"],
                meta["to"],
                meta["date"],
                meta["message_id"],
            ]
        )
        results["Email metadata"] = "PASS" if metadata_ok else "FAIL"
        print("Result:", results["Email metadata"])

        # ------------------------------------------------------------
        # Test 2: Email conversation
        # ------------------------------------------------------------
        print("\n--- TEST 2: EMAIL CONVERSATION ---")
        plain_body = email_result["body"]["plain_text"]
        print(plain_body)
        body_non_empty = len(plain_body.strip()) > 0
        print("\nBody is non-empty:", body_non_empty)
        results["Email body extraction"] = "PASS" if body_non_empty else "FAIL"
        print("Result:", results["Email body extraction"])

        # ------------------------------------------------------------
        # Test 3: PDF attachment extraction
        # ------------------------------------------------------------
        print("\n--- TEST 3: PDF ATTACHMENT EXTRACTION ---")
        attachments = email_result["attachments"]
        if attachments and Path(attachments[0]["saved_path"]).exists():
            extracted_pdf_path = Path(attachments[0]["saved_path"])
            original_size = original_pdf_path.stat().st_size
            extracted_size = extracted_pdf_path.stat().st_size

            print("Original PDF path: ", original_pdf_path)
            print("Extracted PDF path:", extracted_pdf_path)
            print("Original file size: ", original_size, "bytes")
            print("Extracted file size:", extracted_size, "bytes")

            extraction_ok = extracted_size > 0 and original_size == extracted_size
        else:
            extracted_pdf_path = None
            print("No PDF attachment was extracted.")
            extraction_ok = False

        results["PDF extraction"] = "PASS" if extraction_ok else "FAIL"
        print("Result:", results["PDF extraction"])

        # ------------------------------------------------------------
        # Test 4: Byte-for-byte comparison
        # ------------------------------------------------------------
        print("\n--- TEST 4: BYTE-FOR-BYTE COMPARISON ---")
        if extracted_pdf_path is not None and original_pdf_path.exists():
            byte_match = filecmp.cmp(
                str(original_pdf_path), str(extracted_pdf_path), shallow=False
            )
        else:
            byte_match = False

        results["Byte-for-byte comparison"] = "PASS" if byte_match else "FAIL"
        print(f"BYTE-FOR-BYTE MATCH: {results['Byte-for-byte comparison']}")

        # ------------------------------------------------------------
        # Test 5: SHA-256 comparison
        # ------------------------------------------------------------
        print("\n--- TEST 5: SHA-256 COMPARISON ---")
        if extracted_pdf_path is not None and original_pdf_path.exists():
            original_sha256 = get_sha256(original_pdf_path)
            extracted_sha256 = get_sha256(extracted_pdf_path)
            print("Original PDF SHA-256: ", original_sha256)
            print("Extracted PDF SHA-256:", extracted_sha256)
            sha_match = original_sha256 == extracted_sha256
        else:
            print("Cannot compute SHA-256 because file is missing.")
            sha_match = False

        results["SHA-256 comparison"] = "PASS" if sha_match else "FAIL"
        print(f"SHA-256 MATCH: {results['SHA-256 comparison']}")

    # ------------------------------------------------------------
    # Test 6: Missing email handling
    # ------------------------------------------------------------
    print("\n--- TEST 6: MISSING EMAIL HANDLING ---")
    missing_path = project_dir / "missing_test_file_12345.eml"
    missing_result = process_eml(str(missing_path))
    print("success:", missing_result["success"])
    print("errors: ", missing_result["errors"])
    missing_ok = (not missing_result["success"]) and len(missing_result["errors"]) > 0
    results["Missing email handling"] = "PASS" if missing_ok else "FAIL"
    print("Result:", results["Missing email handling"])

    # ------------------------------------------------------------
    # Final Summary
    # ------------------------------------------------------------
    print("\n" + "=" * 60)
    print("FINAL DEMONSTRATION SUMMARY")
    print("=" * 60)
    for test_name, status in results.items():
        print(f"- {test_name}: {status}")

    overall_pass = all(status == "PASS" for status in results.values())
    print("\nOVERALL RESULT:", "PASS" if overall_pass else "FAIL")


if __name__ == "__main__":
    main()
