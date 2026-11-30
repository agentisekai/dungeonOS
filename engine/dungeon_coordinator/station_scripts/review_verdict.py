"""Offline deterministic review verdict station.

Turns the scope audit and the security audit into one verdict. Fixed logic only: it copies the two "passed"
values, approves only when both are true, and lists what the audits found. No model, so it cannot contradict
the audits (the failure recorded on 2026-11-25 as LLM_CONTRADICTED_STATION_VERDICT).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _flag(report: Any, name: str) -> bool:
    if not isinstance(report, dict) or type(report.get("passed")) is not bool:
        raise ValueError(f"{name} audit must be a JSON object with a boolean passed")
    return report["passed"]


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def build_verdict(scope: Any, security: Any) -> dict[str, Any]:
    scope_passed = _flag(scope, "scope")
    security_passed = _flag(security, "security")
    findings: list[str] = []
    for reason in scope.get("reasons") or []:
        findings.append(f"scope: {str(reason)[:300]}")
    for item in security.get("findings") or []:
        if not isinstance(item, dict):
            continue
        where = f"{item.get('file', '?')}:{item.get('line', '?')}"
        findings.append(f"security ({item.get('severity', 'unrated')}): {str(item.get('message', ''))[:240]} — {where}")
    files = [str(path) for path in (scope.get("modified_files") or [])]
    changed = f"{_plural(len(files), 'file')} changed" + (f" ({', '.join(files[:5])}{', …' if len(files) > 5 else ''})" if files else "")
    lines = f"{scope.get('added_lines', 0)} added and {scope.get('removed_lines', 0)} removed lines"
    scope_part = "inside the allowed files and line budget" if scope_passed else "outside the allowed files or line budget"
    high = int(security.get("critical_count") or 0) + int(security.get("high_count") or 0)
    security_part = ("the security scan found nothing critical or high" if security_passed
                     else f"the security scan found {_plural(high, 'critical or high problem')}")
    approved = scope_passed and security_passed
    return {
        "station_id": "review-verdict",
        "verdict": "APPROVE" if approved else "REJECT",
        "scope_passed": scope_passed,
        "security_passed": security_passed,
        "finding_count": len(findings),
        "findings": findings[:24],
        "summary": f"{changed}, {lines}: {scope_part}; {security_part}.",
    }


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "review-verdict":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("review-verdict requires exactly one declared output")
    inputs = contract.get("inputs")
    if not isinstance(inputs, list) or len(inputs) != 2:
        raise ValueError("review-verdict requires the scope audit and the security audit, in that order")
    scope = json.loads((incoming / inputs[0]).read_text(encoding="utf-8"))
    security = json.loads((incoming / inputs[1]).read_text(encoding="utf-8"))
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(build_verdict(scope, security), sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
