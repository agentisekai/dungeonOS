"""Offline deterministic R6 Scope Guard station.

Verifies a unified diff against spec.json allowed_files and line-delta budget.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_DIFF_HEADER_RE = re.compile(r"^\+\+\+\s+(?:b/)?(.+)$")
_DIFF_GIT_RE = re.compile(r"^diff --git a/(.+?)\s+b/(.+)$")


def _norm_path(raw: str) -> str:
    cleaned = raw.strip().split("\t", 1)[0]
    return cleaned.removeprefix("./")


def _parse_diff(diff_text: str) -> tuple[list[str], int, int]:
    files: list[str] = []
    seen: set[str] = set()
    added = 0
    removed = 0
    for line in diff_text.splitlines():
        m_git = _DIFF_GIT_RE.match(line)
        if m_git:
            candidate = _norm_path(m_git.group(2))
            if candidate and candidate != "/dev/null" and candidate not in seen:
                seen.add(candidate)
                files.append(candidate)
            continue
        m_hdr = _DIFF_HEADER_RE.match(line)
        if m_hdr:
            candidate = _norm_path(m_hdr.group(1))
            if candidate and candidate != "/dev/null" and candidate not in seen:
                seen.add(candidate)
                files.append(candidate)
            continue
        if line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return files, added, removed


def evaluate_scope(spec: dict[str, Any], diff_text: str) -> dict[str, Any]:
    allowed = [_norm_path(str(p)) for p in (spec.get("allowed_files") or []) if str(p).strip()]
    allowed_set = set(allowed)
    max_delta = int(spec.get("max_line_delta") or 200)
    modified, added, removed = _parse_diff(diff_text)
    line_delta = added + removed
    unexpected = sorted(f for f in modified if f not in allowed_set)
    within_budget = line_delta <= max_delta
    has_changes = len(modified) > 0 and line_delta > 0
    passed = has_changes and not unexpected and within_budget
    reasons: list[str] = []
    if not has_changes:
        reasons.append("empty diff")
    if unexpected:
        reasons.append(f"out-of-scope files: {', '.join(unexpected[:5])}")
    if not within_budget:
        reasons.append(f"line_delta {line_delta} exceeds max_line_delta {max_delta}")
    return {
        "station_id": "scope-guard",
        "room_id": str(spec.get("room_id") or "R6_scope_guard"),
        "passed": passed,
        "allowed_files": allowed[:25],
        "modified_files": modified[:25],
        "unexpected_files": unexpected[:25],
        "added_lines": added,
        "removed_lines": removed,
        "line_delta": line_delta,
        "max_line_delta": max_delta,
        "within_budget": within_budget,
        "reasons": reasons,
    }


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "scope-guard":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("scope-guard requires exactly one declared output")
    inputs = contract.get('inputs')
    if not isinstance(inputs, list) or len(inputs) != 2:
        raise ValueError('scope-guard requires spec and diff inputs, in that order')
    spec = json.loads((incoming / inputs[0]).read_text(encoding="utf-8"))
    diff_text = (incoming / inputs[1]).read_text(encoding="utf-8")
    report = evaluate_scope(spec, diff_text)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
