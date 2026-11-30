"""Offline deterministic scout for Find & Convert.

Copies the one candidate in the discovery bundle whose SHA-256 matches the pinned text. A copy job: no model.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def pick_candidate(bundle: Any, pinned: bytes) -> dict[str, Any]:
    digest = hashlib.sha256(pinned).hexdigest()
    rows = bundle.get("candidates") if isinstance(bundle, dict) else None
    if not isinstance(rows, list):
        raise ValueError("The discovery bundle needs a candidates list")
    matches = [row for row in rows if isinstance(row, dict) and row.get("sha256") == digest]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one candidate matching the pinned text, found {len(matches)}")
    row = matches[0]
    if any(not isinstance(row.get(key), str) or not row[key].strip() for key in ("name", "skill_path")):
        raise ValueError("The matching candidate needs a name and a skill_path")
    return {"candidates": [{"name": row["name"], "skill_path": row["skill_path"], "sha256": digest}],
            "installed_candidate": False}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "convert-scout":
        raise ValueError("Station contract mismatch")
    inputs, outputs = contract.get("inputs"), contract.get("outputs")
    if not isinstance(inputs, list) or len(inputs) != 2 or not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("convert-scout requires the discovery bundle and the pinned text, in that order")
    bundle = json.loads((incoming / inputs[0]).read_text(encoding="utf-8"))
    pinned = (incoming / inputs[1]).read_bytes()
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(pick_candidate(bundle, pinned), sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
