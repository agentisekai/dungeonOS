"""Offline deterministic step for the Sort the findings quest: attach the chosen handler to each merged finding.

Reads the merged findings and the handlers a room chose by finding id, and writes the findings file the verdict
script reads. A finding with no handler, or with a handler outside the three allowed, is left without one, so
the verdict script sends it to a person. Handlers for ids that do not exist are ignored. Nothing is reworded.
"""

from __future__ import annotations

import json
from pathlib import Path

HANDLERS = ("defect", "person", "script")


def assign(merged: object, handlers: object) -> dict:
    if not isinstance(merged, dict) or not isinstance(merged.get("findings"), list):
        raise ValueError("merged.json must hold a findings list")
    chosen = {}
    rows = handlers.get("handlers") if isinstance(handlers, dict) else None
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and str(row.get("handled_by", "")).strip().lower() in HANDLERS:
            chosen[str(row.get("id"))] = str(row["handled_by"]).strip().lower()
    findings = []
    for item in merged["findings"]:
        if not isinstance(item, dict):
            raise ValueError("Each merged finding must be a JSON object")
        row = {k: item.get(k) for k in ("id", "issue", "evidence", "criterion", "raised_by")}
        if str(item.get("id")) in chosen:
            row["handled_by"] = chosen[str(item.get("id"))]
        findings.append(row)
    return {"scope_reviewed": "not stated", "findings": findings, "assumptions": [], "residual_risks": []}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "findings-assign":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("findings-assign writes one findings file")
    result = assign(json.loads((incoming / "out/merged.json").read_text(encoding="utf-8")),
                    json.loads((incoming / "out/handlers.json").read_text(encoding="utf-8")))
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
