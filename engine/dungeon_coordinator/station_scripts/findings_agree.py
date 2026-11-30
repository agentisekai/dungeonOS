"""Offline deterministic collector with a two-order agreement check: the Find problems quest's own step and its gate.

Each check room was asked twice, once with its labelled lines first to last and once last to first. A pick
counts only when both asks agree: both said no, or both said yes and pointed at the same lines. Anything else
is listed as unsettled, with both answers, and is not a finding. This script compares labels only; the
text of each line is copied in by the lookup script that follows (a room may read at most 16 files).

The rest is as before.

Each check room answered one question with yes or no and, on a yes, pointed at labelled lines of its kit and
filled the one field that belongs to its question. This script checks every room answered in that form, looks
up the text of each line the room pointed at (the room never retyped it), and writes one list of findings. It
adds no finding and rewords nothing: the issue is the room's own field, the evidence is the kit's own line.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

# check -> (the kit it was given, the field that belongs to its question)
CHECKS = {
    "assumptions": ("out/kit-change-with-evidence.md", "assumption"),
    "edge-cases": ("out/kit-change-with-evidence.md", "case"),
    "alternatives": ("out/kit-change-with-brief.md", "alternative"),
    "scope": ("out/kit-change-with-brief.md", "outside"),
    "firewall": ("out/kit-change-with-brief.md", "exposed"),
    "criteria": ("out/kit-criteria-with-evidence.md", "missing"),
    "evidence": ("out/kit-evidence.md", "why"),
}
_LABEL = re.compile(r"[A-Za-z]{1,4}[0-9]{1,4}")


def _read(check: str, field: str, report: object) -> tuple[str, list[str], str]:
    if not isinstance(report, dict) or report.get("answer") not in ("yes", "no") or not isinstance(report.get("lines"), list):
        raise ValueError("Check file needs an answer of yes or no and a list of lines: " + check)
    if report["answer"] == "no":
        if report["lines"]:
            raise ValueError("A no points at no lines: " + check)
        return "no", [], ""
    if not report["lines"] or any(not isinstance(label, str) or not _LABEL.fullmatch(label) for label in report["lines"]):
        raise ValueError("A yes must point at labelled lines: " + check)
    said = " ".join(str(report.get(field) or "").split())
    if not said:
        raise ValueError(f"A yes must fill its own field ({field}): {check}")
    if check == "evidence":
        said = f"{report.get('weakness')}: {said}"
    return "yes", sorted(report["lines"]), said[:300]


def collect(forward: dict[str, object], second: dict[str, object]) -> dict:
    answers, findings, unsettled = {}, [], []
    for check, (kit_path, field) in CHECKS.items():
        a = _read(check, field, forward[check])
        b = _read(check + " (second ask)", field, second[check])
        if a[0] == b[0] == "no":
            answers[check] = "no"
        elif a[0] == b[0] == "yes" and a[1] == b[1]:
            answers[check] = "yes"
            findings.append({"id": f"F{len(findings) + 1}", "check": check, "issue": a[2],
                             "kit": kit_path,
                             "criterion": a[1][0] if check == "criteria" else "none", "lines": a[1], "raised_by": [check]})
        else:
            answers[check] = "unsettled"
            unsettled.append({"check": check,
                              "first_ask": {"answer": a[0], "lines": a[1], "said": a[2]},
                              "second_ask": {"answer": b[0], "lines": b[1], "said": b[2]}})
    return {"answers": answers, "yes_count": sum(1 for v in answers.values() if v == "yes"),
            "unsettled_count": len(unsettled), "finding_count": len(findings), "findings": findings, "unsettled": unsettled}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "findings-agree":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("findings-agree writes one file")
    forward = {check: json.loads((incoming / f"out/k-{check}.json").read_text(encoding="utf-8")) for check in CHECKS}
    second = {check: json.loads((incoming / f"out/k-{check}-r.json").read_text(encoding="utf-8")) for check in CHECKS}
    result = collect(forward, second)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
