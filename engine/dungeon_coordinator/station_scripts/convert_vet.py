"""Offline deterministic security vet for Find & Convert.

Lists risk flags found in the pinned text by fixed patterns (the same three the skill finder uses). It reads
the text as data; nothing is installed or run. A pattern job: no model.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

RISK_PATTERNS = {
    "shell_exec": re.compile(r"\b(bash|subprocess|sh\b|rm\s+-rf|curl\s+.*\|\s*sh)\b", re.IGNORECASE),
    "network_call": re.compile(r"\b(https?://|requests\.|urllib|fetch\(|playwright|firecrawl)\b", re.IGNORECASE),
    "credential_ref": re.compile(r"\b(api[_-]?key|token|password|secret|oauth)\b", re.IGNORECASE),
}


def vet(text: str, candidates: Any) -> dict[str, Any]:
    rows = candidates.get("candidates") if isinstance(candidates, dict) else None
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0].get("name"), str):
        raise ValueError("The vet needs exactly one scouted candidate")
    flags = sorted(flag for flag, pattern in RISK_PATTERNS.items() if pattern.search(text))
    return {"selected_skill": rows[0]["name"], "risk_flags": flags, "auto_installed": False,
            "unvetted_shell_allowed": False}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "convert-vet":
        raise ValueError("Station contract mismatch")
    inputs, outputs = contract.get("inputs"), contract.get("outputs")
    if not isinstance(inputs, list) or len(inputs) != 2 or not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("convert-vet requires the pinned text and the scouted candidate, in that order")
    text = (incoming / inputs[0]).read_bytes().decode("utf-8")
    candidates = json.loads((incoming / inputs[1]).read_text(encoding="utf-8"))
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(vet(text, candidates), sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
