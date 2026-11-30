"""Offline deterministic verdict for the Challenger Steelman review.

the owner's rule (2026-11-28): "unusual cases go to the user... and a small spelling mistake a linter/ spell
corrector should just catch and fix. i don't want to fail work a simple script can fix".

Each finding carries who should handle it: "script" (a simple script can fix it), "person" (an unusual case
that needs the owner's judgment) or "defect" (broken, unproven, or outside what was allowed). The verdict is fixed
logic over those: any defect -> revise; otherwise any person case -> escalate; otherwise pass. Script-fixable
findings never fail the work; they are listed for a fixer. No model decides the verdict.

the owner is the last resort (same day): "a larger model should try to figure it out before it goes to me" and
"you can flag it, but also try to solve it still". So this script normally reads the file a larger model wrote
after trying the unusual cases; whatever is still marked "person" is flagged for the owner together with that
model's best attempt.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HANDLERS = ("defect", "person", "script")
NEXT_GATE = {"revise": "executor revision", "pass": "AgentHQ acceptance",
             "escalate": "the owner decides what a larger model could not settle; its best attempt is given with each case"}


def _line(value: Any, limit: int = 300) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def build_verdict(report: Any) -> tuple[dict[str, Any], str]:
    if not isinstance(report, dict) or not isinstance(report.get("findings"), list):
        raise ValueError("findings.json must be a JSON object with a findings list")
    sorted_findings: dict[str, list[dict[str, Any]]] = {name: [] for name in HANDLERS}
    for item in report["findings"]:
        if not isinstance(item, dict):
            raise ValueError("Each finding must be a JSON object")
        handler = str(item.get("handled_by") or "").strip().lower()
        # A finding with no clear handler is not waved through and not failed outright: a person looks at it.
        sorted_findings[handler if handler in HANDLERS else "person"].append(item)
    verdict = "revise" if sorted_findings["defect"] else "escalate" if sorted_findings["person"] else "pass"

    def rows(items: list[dict[str, Any]]) -> list[str]:
        return [f"- {_line(i.get('issue'))} (evidence: {_line(i.get('evidence'), 200) or 'none given'}; "
                f"criterion: {_line(i.get('criterion'), 80) or 'none'})"
                + (f" [a larger model's best attempt: {_line(i.get('resolution'), 260)}]" if i.get('resolution') else '')
                for i in items] or ["- none"]

    assumptions = [f"- {_line(a.get('assumption') if isinstance(a, dict) else a)}: {_line(a.get('result') if isinstance(a, dict) else '')}"
                   for a in (report.get("assumptions") or [])] or ["- none"]
    risks = [f"- {_line(r)}" for r in (report.get("residual_risks") or [])] or ["- none"]
    text = "\n".join([
        f"Challenger verdict: {verdict}",
        f"Scope reviewed: {_line(report.get('scope_reviewed')) or 'not stated'}",
        "Findings:", *rows(sorted_findings["defect"]),
        "Unusual cases for the owner:", *rows(sorted_findings["person"]),
        "For a script to fix (does not fail the work):", *rows(sorted_findings["script"]),
        "Assumptions challenged:", *assumptions,
        "Residual risks:", *risks,
        "Next gate:", f"- {NEXT_GATE[verdict]}",
    ]) + "\n"
    summary = {"station_id": "steelman-verdict", "verdict": verdict,
               "defect_count": len(sorted_findings["defect"]), "person_count": len(sorted_findings["person"]),
               "script_fixable_count": len(sorted_findings["script"])}
    return summary, text


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "steelman-verdict":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    inputs = contract.get("inputs")
    if not isinstance(outputs, list) or len(outputs) != 1 or not isinstance(inputs, list) or len(inputs) != 1:
        raise ValueError("steelman-verdict takes the findings file and writes one verdict file")
    _summary, text = build_verdict(json.loads((incoming / inputs[0]).read_text(encoding="utf-8")))
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
