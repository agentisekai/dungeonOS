"""Offline deterministic collector: the Find problems quest's own step and its gate.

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
_LINE = re.compile(r"(?m)^([A-Za-z]{1,4}[0-9]{1,4}): (.*)$")


def collect(answers_by_check: dict[str, object], kits: dict[str, str]) -> dict:
    answers, findings = {}, []
    for check, (kit_path, field) in CHECKS.items():
        report = answers_by_check[check]
        if not isinstance(report, dict) or report.get("answer") not in ("yes", "no") or not isinstance(report.get("lines"), list):
            raise ValueError("Check file needs an answer of yes or no and a list of lines: " + check)
        answers[check] = report["answer"]
        if report["answer"] == "no":
            if report["lines"]:
                raise ValueError("A no points at no lines: " + check)
            continue
        text_of = dict(_LINE.findall(kits[kit_path]))
        if not report["lines"] or any(label not in text_of for label in report["lines"]):
            raise ValueError("A yes must point at lines of its own kit: " + check)
        said = " ".join(str(report.get(field) or "").split())
        if not said:
            raise ValueError(f"A yes must fill its own field ({field}): {check}")
        if check == "evidence":
            said = f"{report.get('weakness')}: {said}"
        findings.append({"id": f"F{len(findings) + 1}", "check": check, "issue": said[:300],
                         "evidence": " | ".join(f"{label}: {text_of[label]}" for label in report["lines"]),
                         "criterion": report["lines"][0] if check == "criteria" else "none",
                         "lines": list(report["lines"]), "raised_by": [check]})
    return {"answers": answers, "yes_count": sum(1 for a in answers.values() if a == "yes"),
            "finding_count": len(findings), "findings": findings}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "findings-collect":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("findings-collect writes one file")
    kits = {path: (incoming / path).read_text(encoding="utf-8") for path in {kit for kit, _ in CHECKS.values()}}
    answers = {check: json.loads((incoming / f"out/k-{check}.json").read_text(encoding="utf-8")) for check in CHECKS}
    result = collect(answers, kits)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
