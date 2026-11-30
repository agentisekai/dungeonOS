"""Offline deterministic kit for the "is it a step" review of Find & Convert.

Fog of war (owner, 2026-11-28): a room is handed only the part of the input its question is about, and its
page states only its own job. The judge's question is about the picked sentences, one by one. So this
script cuts the kit: each picked sentence with its id and text, and, for a bullet, the text of the heading
or sentence that introduces its list ("lead_in"), because a bullet only means something together with it.
Nothing else from the part is handed over, the lead-in carries no label (the judge may not point at it),
and the kit does not say who picked the sentences or why.

When nothing was picked the kit says "answer": "none" and holds no lines; otherwise "answer": "sentences".
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def build_kit(picks: Any, store: Any) -> dict[str, Any]:
    rows = picks.get("picks") if isinstance(picks, dict) else None
    none = isinstance(rows, list) and not rows and picks.get("answer") == "none"
    if not isinstance(rows, list) or (not rows and not none):
        raise ValueError('The picks file needs a picks list; an empty one only with the answer "none"')
    lines = [row for row in (store.get("lines") if isinstance(store, dict) else None) or [] if isinstance(row, dict)]
    units = {row["id"]: row for row in lines if isinstance(row.get("id"), str)}
    context = {row["at"]: row for row in lines if type(row.get("at")) is int}
    kit: list[dict[str, Any]] = []
    seen: set[str] = set()
    for position, row in enumerate(rows, start=1):
        line = row.get("source_line") if isinstance(row, dict) else None
        if line not in units:
            raise ValueError(f"Pick {position} points at a sentence that is not in the store: {line!r}")
        if line in seen:
            continue
        seen.add(line)
        entry: dict[str, Any] = {"source_line": line, "text": units[line].get("text", "")}
        under = units[line].get("under")
        lead_in = ((context if type(under) is int else units).get(under) or {}).get("text")
        if lead_in:
            entry["lead_in"] = lead_in
        kit.append(entry)
    # "sentences", not "steps": whether a line is a step is the judge's question, not a fact in its kit
    return {"answer": "none" if none else "sentences", "lines": kit}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "convert-review-kit":
        raise ValueError("Station contract mismatch")
    inputs, outputs = contract.get("inputs"), contract.get("outputs")
    if not isinstance(inputs, list) or len(inputs) != 2 or not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("convert-review-kit requires the picks and the sentence store, in that order")
    picks, store = (json.loads((incoming / path).read_text(encoding="utf-8")) for path in inputs)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(build_kit(picks, store), sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
