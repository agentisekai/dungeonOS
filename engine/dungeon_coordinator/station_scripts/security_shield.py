"""Offline deterministic R7 Security Shield station.

Scans added lines in room.diff for hardcoded secrets, unsafe shell execution,
insecure deserialization, dynamic execution, SQL string interpolation, and path traversal.
Never echoes raw secret strings in output findings.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_PLUS_HDR_RE = re.compile(r"^\+\+\+\s+(?:b/)?(.+)$")
_HUNK_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@")
_SECRET_ASSIGN_RE = re.compile(
    r"""(?i)\b(?:api_?key|secret(?:_?key)?|password|passwd|auth_?token|access_?token|private_?key)\b\s*[:=]\s*["']([A-Za-z0-9_./+=-]{8,})["']"""
)
_PLACEHOLDER_PREFIXES = ("changeme", "example", "placeholder", "your_", "dummy", "redacted", "<")

RULES: tuple[tuple[str, str, re.Pattern[str], str], ...] = (
    ("SEC_AWS_KEY", "critical", re.compile(r"AKIA[0-9A-Z]{16}"), "AWS access key pattern detected"),
    ("SEC_OPENAI_KEY", "critical", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "API secret key token pattern detected"),
    ("SEC_GITHUB_TOKEN", "critical", re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"), "GitHub personal access token pattern detected"),
    ("SEC_GOOGLE_KEY", "critical", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"), "Google API key pattern detected"),
    (
        "SEC_SUBPROCESS_SHELL",
        "high",
        re.compile(r"subprocess\.(?:run|Popen|call|check_output|check_call)\([^#\n]*shell\s*=\s*True|\bos\.system\("),
        "Shell-enabled subprocess invocation detected",
    ),
    (
        "SEC_UNSAFE_DESERIALIZE",
        "high",
        re.compile(r"\b(?:pickle\.loads?|marshal\.loads?)\(|yaml\.load\((?![^\n]*(?:SafeLoader|CSafeLoader))"),
        "Unsafe deserialization call detected",
    ),
    (
        "SEC_DYNAMIC_EXEC",
        "high",
        re.compile(r"(?<![.\w])(?:eval|exec)\s*\("),
        "Dynamic eval/exec execution detected",
    ),
    (
        "SEC_SQL_INTERPOLATION",
        "high",
        re.compile(r"\.execute\(\s*(?:f[\"']|[\"'][^\"']*%\s*[^)]|[^)\n]*\+\s*[A-Za-z_])"),
        "Dynamic SQL string interpolation in execute()",
    ),
    (
        "SEC_PATH_TRAVERSAL",
        "high",
        re.compile(r"\.\./\.\./|/etc/passwd|/etc/shadow|/bin/bash"),
        "Suspicious system path or traversal literal detected",
    ),
)


def _scan_added_line(
    file_path: str, line_no: int, code: str, findings: list[dict[str, Any]]
) -> None:
    m_secret = _SECRET_ASSIGN_RE.search(code)
    if m_secret:
        val = m_secret.group(1).lower()
        if not any(val.startswith(p) for p in _PLACEHOLDER_PREFIXES):
            findings.append(
                {
                    "rule_id": "SEC_HARDCODED_SECRET",
                    "severity": "critical",
                    "file": file_path,
                    "line": line_no,
                    "message": "Hardcoded credential assignment detected (value redacted)",
                }
            )
    for rule_id, severity, pattern, message in RULES:
        if pattern.search(code):
            findings.append(
                {
                    "rule_id": rule_id,
                    "severity": severity,
                    "file": file_path,
                    "line": line_no,
                    "message": message,
                }
            )


def scan_diff(diff_text: str) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    current_file = "<unknown>"
    line_no = 0
    for line in diff_text.splitlines():
        m_hdr = _PLUS_HDR_RE.match(line)
        if m_hdr:
            current_file = m_hdr.group(1).strip().split("\t", 1)[0]
            continue
        m_hunk = _HUNK_RE.match(line)
        if m_hunk:
            line_no = int(m_hunk.group(1))
            continue
        if line.startswith("+") and not line.startswith("+++"):
            _scan_added_line(current_file, line_no, line[1:], findings)
            line_no += 1
        elif line.startswith(" "):
            line_no += 1
    critical = sum(1 for f in findings if f["severity"] == "critical")
    high = sum(1 for f in findings if f["severity"] == "high")
    return {
        "station_id": "security-shield",
        "room_id": "R7_security_shield",
        "passed": critical == 0 and high == 0,
        "finding_count": len(findings),
        "critical_count": critical,
        "high_count": high,
        "findings": findings[:12],
    }


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "security-shield":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("security-shield requires exactly one declared output")
    inputs = contract.get('inputs')
    if not isinstance(inputs, list) or len(inputs) != 1:
        raise ValueError('security-shield requires one diff input')
    diff_text = (incoming / inputs[0]).read_text(encoding="utf-8")
    report = scan_diff(diff_text)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
