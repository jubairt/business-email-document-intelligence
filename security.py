"""Windows Defender (MpCmdRun.exe) malware scanning integration."""

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess


# Allowed scan result statuses
STATUS_CLEAN = "CLEAN"
STATUS_THREAT_DETECTED = "THREAT_DETECTED"
STATUS_SCAN_FAILED = "SCAN_FAILED"
STATUS_INCONCLUSIVE = "INCONCLUSIVE"


def calculate_sha256(file_path):
    """Calculate the SHA-256 hash of a file in 64 KB chunks."""
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            sha256.update(chunk)
    return sha256.hexdigest()


def parse_version_numbers(text):
    """Extract numeric version parts so folder versions sort properly."""
    numbers = re.findall(r"\d+", text)
    return tuple(int(num) for num in numbers)


def get_defender_version(exe_path):
    """Retrieve the ProductVersion of MpCmdRun.exe without using shell=True."""
    exe = Path(exe_path)
    try:
        ps_env = dict(os.environ)
        ps_env["DIS_DEFENDER_EXE"] = str(exe)
        ps_command = "(Get-Item -LiteralPath $env:DIS_DEFENDER_EXE).VersionInfo.ProductVersion"
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_command],
            capture_output=True,
            text=True,
            timeout=10,
            shell=False,
            env=ps_env,
        )
        version = result.stdout.strip()
        if result.returncode == 0 and version:
            return version
    except Exception:
        pass

    # Fallback: use the parent folder name if it looks like a version number
    parent_name = exe.parent.name
    if re.search(r"\d+\.\d+", parent_name):
        return parent_name
    return "unknown"


def find_windows_defender():
    """Dynamically locate the latest installed MpCmdRun.exe on Windows."""
    platform_root = Path(r"C:\ProgramData\Microsoft\Windows Defender\Platform")
    candidates = []

    if platform_root.is_dir():
        for entry in platform_root.iterdir():
            if not entry.is_dir():
                continue
            exe = entry / "MpCmdRun.exe"
            if exe.is_file() and re.match(r"^\d+(\.\d+)+", entry.name):
                candidates.append((parse_version_numbers(entry.name), exe))

    # Pick the highest versioned folder if available
    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        latest_exe = candidates[0][1]
        return latest_exe, get_defender_version(latest_exe)

    # Fallback locations if versioned folders are not present
    fallback_paths = [
        platform_root / "CurrentVersion" / "MpCmdRun.exe",
        Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe"),
    ]
    which_path = shutil.which("MpCmdRun.exe")
    if which_path:
        fallback_paths.append(Path(which_path))

    for exe in fallback_paths:
        if exe.is_file():
            return exe, get_defender_version(exe)

    return None, None


def interpret_scan_result(return_code, stdout, stderr):
    """
    Interpret Windows Defender output conservatively.

    Exit code 0 alone is never treated as CLEAN without explicit output confirmation,
    and unknown exit codes default to INCONCLUSIVE unless evidence proves otherwise.
    """
    combined = f"{stdout}\n{stderr}".lower()

    # Check for explicit scanning errors first (even if return_code is 2)
    if "scan failed" in combined or "error" in combined:
        return STATUS_SCAN_FAILED, f"Scan reported an error (return_code={return_code})."

    # Check for explicit threat detection confirmation
    if "threat" in combined and "found no threats" not in combined:
        return STATUS_THREAT_DETECTED, f"Windows Defender confirmed a threat (return_code={return_code})."

    # Mark CLEAN only when scan finished and Defender explicitly confirmed no threats
    if (
        return_code == 0
        and "scan finished." in combined
        and "found no threats." in combined
    ):
        return STATUS_CLEAN, "Scan finished and Windows Defender confirmed no threats."

    # Unknown exit codes or exit 0 without clear confirmation are INCONCLUSIVE
    return STATUS_INCONCLUSIVE, (
        f"Result cannot be confidently classified (return_code={return_code})."
    )


def is_safe_to_process(scan_result):
    """Allow a file to proceed only if its scan status is explicitly CLEAN."""
    return isinstance(scan_result, dict) and scan_result.get("status") == STATUS_CLEAN


def scan_file(file_path, defender_path=None, timeout_seconds=120):
    """
    Scan a single file with Windows Defender (MpCmdRun.exe) without auto-remediation.

    Returns a dictionary containing status, hash, Defender info, outputs, and errors.
    """
    project_dir = Path(__file__).resolve().parent
    raw_path = Path(file_path)
    target_path = raw_path if raw_path.is_absolute() else (project_dir / raw_path)
    target_path = target_path.resolve()

    scanned_at = datetime.now(timezone.utc).isoformat()
    result = {
        "file_path": str(target_path),
        "sha256": None,
        "status": STATUS_SCAN_FAILED,
        "safe_to_process": False,
        "reason": "",
        "defender_path": None,
        "defender_version": None,
        "return_code": None,
        "stdout": "",
        "stderr": "",
        "scanned_at": scanned_at,
        "error": None,
    }

    # 1. Check whether the target file exists and timeout is valid
    if timeout_seconds is None or float(timeout_seconds) <= 0:
        result["error"] = f"Invalid scan timeout: {timeout_seconds}"
        result["reason"] = result["error"]
        return result

    if not target_path.exists() or not target_path.is_file():
        result["error"] = f"Target file does not exist: {target_path}"
        result["reason"] = result["error"]
        return result

    # 2. Calculate SHA-256 hash
    try:
        result["sha256"] = calculate_sha256(target_path)
    except Exception as exc:
        result["error"] = f"Failed to calculate SHA-256: {exc}"
        result["reason"] = result["error"]
        return result

    # 3. Locate Windows Defender (or use explicit path for testing)
    if defender_path is not None:
        exe_path = Path(defender_path)
        if not exe_path.is_file():
            result["defender_path"] = str(exe_path)
            result["error"] = f"Windows Defender executable not found: {exe_path}"
            result["reason"] = result["error"]
            return result
        version = get_defender_version(exe_path)
    else:
        exe_path, version = find_windows_defender()
        if exe_path is None:
            result["error"] = "Windows Defender (MpCmdRun.exe) could not be located."
            result["reason"] = result["error"]
            return result

    result["defender_path"] = str(exe_path)
    result["defender_version"] = version

    # 4. Run custom scan (-ScanType 3) with -DisableRemediation so files are never auto-deleted
    command = [
        str(exe_path),
        "-Scan",
        "-ScanType",
        "3",
        "-File",
        str(target_path),
        "-DisableRemediation",
    ]

    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        result["error"] = f"Windows Defender scan timed out after {timeout_seconds} seconds."
        result["reason"] = result["error"]
        return result
    except Exception as exc:
        result["error"] = f"Failed to execute Windows Defender: {exc}"
        result["reason"] = result["error"]
        return result

    # 5-7. Record return code, stdout, stderr, and status
    result["return_code"] = proc.returncode
    result["stdout"] = (proc.stdout or "").strip()
    result["stderr"] = (proc.stderr or "").strip()

    status, reason = interpret_scan_result(
        proc.returncode, result["stdout"], result["stderr"]
    )
    result["status"] = status
    result["reason"] = reason
    result["safe_to_process"] = is_safe_to_process(result)

    return result


if __name__ == "__main__":
    import sys
    import tempfile

    project_dir = Path(__file__).resolve().parent
    cli_target = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None

    print("=" * 60)
    print("STAGE 3: WINDOWS DEFENDER MALWARE SCAN TEST")
    print("=" * 60)
    print("Current working dir:", Path.cwd())
    print("Project directory:  ", project_dir)
    print("Target path:      ", cli_target or "(temporary sample file)")

    # Test 1: Simulated threat detection (Return code 2 + explicit threat output)
    print("\n[Test 1] Threat Detection (Simulated)")
    t1_status, t1_reason = interpret_scan_result(
        2, "Scan starting...\nThreat detected: Test.Simulated.Threat", ""
    )
    print("Return code: 2 | Output: Threat detected")
    print("Status:", t1_status, "| Safe:", t1_status == STATUS_CLEAN, "|", t1_reason)

    # Test 2: Missing-file handling
    print("\n[Test 2] Missing-file handling")
    missing_res = scan_file(project_dir / "data" / "nonexistent_file.pdf")
    print("Status:", missing_res["status"], "| Safe:", missing_res["safe_to_process"])
    print("Error: ", missing_res["error"])

    # Test 3: All result classifications
    print("\n[Test 3] All Result Classifications (Simulated)")
    cases = [
        ("Exit 0 + explicit clean confirmation", 0, "Scan starting...\nScan finished.\nScanning file found no threats.", ""),
        ("Exit 2 + explicit threat confirmation", 2, "Scan finished.\nThreat detected in file.", ""),
        ("Exit 2 + scanning error", 2, "", "Scan failed due to internal error."),
        ("Exit 0 without confirmation", 0, "Scan starting...", ""),
        ("Unknown exit code (99)", 99, "Unexpected status output", ""),
    ]
    for label, code, out, err in cases:
        st, rsn = interpret_scan_result(code, out, err)
        print(f" - {label}: {st} ({rsn})")

    # Test 4: Actual Defender detection + scan of CLI target or temporary sample file
    exe, ver = find_windows_defender()
    print("\n[Test 4] Defender Detection & Actual File Scan")
    print("Executable:", exe)
    print("Version:   ", ver)
    if cli_target is not None:
        scan_res = scan_file(cli_target)
    else:
        with tempfile.TemporaryDirectory() as _td:
            _tmp = Path(_td) / "defender_smoke.txt"
            _tmp.write_text("Clean Defender CLI smoke test.", encoding="utf-8")
            scan_res = scan_file(_tmp)
    print("Status:         ", scan_res["status"])
    print("Safe to process:", scan_res["safe_to_process"])
    print("Return code:    ", scan_res["return_code"])
    print("SHA-256:        ", scan_res["sha256"])
    print("Stdout:\n" + (scan_res["stdout"] or "(empty)"))
