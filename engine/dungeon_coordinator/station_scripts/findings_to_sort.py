"""Offline deterministic kit for the Sort the findings quest: only what the sorting room needs.

The sorting room answers one question per finding: who should deal with it. It needs the finding's id, what was
said and the line it rests on. It does not need which check raised it, the other rooms' answers or the counts,
so this script leaves those out (fog of war). Nothing is reworded.
"""

from __future__ import annotations

import json
from pathlib import Path


def to_sort(merged: object) -> dict:
    if not isinstance(merged, dict) or not isinstance(merged.get("findings"), list):
        raise ValueError("merged.json must hold a findings list")
    return {"findings": [{"id": item.get("id"), "issue": item.get("issue"), "evidence": item.get("evidence")}
                         for item in merged["findings"] if isinstance(item, dict)]}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "findings-to-sort":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("findings-to-sort writes one file")
    result = to_sort(json.loads((incoming / "out/merged.json").read_text(encoding="utf-8")))
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
