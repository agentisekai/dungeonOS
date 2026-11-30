"""Offline deterministic join for a decomposed Challenger Steelman review.

Owner's rule (2026-11-28): "No room should have a checklist. Each item on a checklist should be a room."
Each check room writes its own small findings file. This script copies those findings into one
findings.json, tags each with the check it came from, and attaches the handler another room chose for it.
It writes nothing of its own: no finding is added, reworded or dropped. A finding with no handler is left
without one, so the verdict script sends it to a person.
"""

from __future__ import annotations

import json
from pathlib import Path

CHECKS = ("assumptions", "edge-cases", "alternatives", "scope", "firewall", "criteria", "evidence")
HANDLERS = ("defect", "person", "script")


def join(checks: dict[str, object], handlers: object) -> dict:
    chosen: dict[tuple[str, int], str] = {}
    rows = handlers.get("handlers") if isinstance(handlers, dict) else None
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and str(row.get("handled_by", "")).strip().lower() in HANDLERS:
            try:
                chosen[(str(row.get("check")), int(row.get("n")))] = str(row["handled_by"]).strip().lower()
            except (TypeError, ValueError):
                continue
    findings = []
    for check in CHECKS:
        report = checks[check]
        items = report.get("findings") if isinstance(report, dict) else None
        if not isinstance(items, list):
            raise ValueError("Check file has no findings list: " + check)
        for n, item in enumerate(items, 1):
            if not isinstance(item, dict):
                raise ValueError("Each finding must be a JSON object: " + check)
            row = {"check": check, "n": n, "issue": item.get("issue"), "evidence": item.get("evidence"),
                   "criterion": item.get("criterion")}
            if (check, n) in chosen:
                row["handled_by"] = chosen[(check, n)]
            findings.append(row)
    # The engine allows a script room eight input files; the seven checks and the handlers use all of them,
    # so the packet's id is not read here.
    return {"scope_reviewed": "not stated", "findings": findings, "assumptions": [], "residual_risks": []}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "findings-join":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("findings-join writes one findings file")
    checks = {c: json.loads((incoming / f"out/k-{c}.json").read_text(encoding="utf-8")) for c in CHECKS}
    handlers = json.loads((incoming / "out/handlers.json").read_text(encoding="utf-8"))
    result = join(checks, handlers)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
