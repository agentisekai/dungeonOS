"""Offline deterministic lookup: copy in the text of the lines each agreed finding points at.

The check rooms answered with labels, and the agree script compared labels. This script reads the four kits and
writes, for each finding, the words of the lines it rests on. A label that is not in its kit stops the run.
Nothing is reworded.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

KITS = ("out/kit-change-with-evidence.md", "out/kit-change-with-brief.md", "out/kit-criteria-with-evidence.md", "out/kit-evidence.md")
_LINE = re.compile(r"(?m)^([A-Za-z]{1,4}[0-9]{1,4}): (.*)$")


def lookup(agreed: object, kits: dict[str, str]) -> dict:
    if not isinstance(agreed, dict) or not isinstance(agreed.get("findings"), list):
        raise ValueError("agreed.json must hold a findings list")
    findings = []
    for item in agreed["findings"]:
        text_of = dict(_LINE.findall(kits[item["kit"]]))
        if any(label not in text_of for label in item["lines"]):
            raise ValueError("A finding points at a line that is not in its kit: " + str(item.get("check")))
        row = {key: value for key, value in item.items() if key != "kit"}
        row["evidence"] = " | ".join(f"{label}: {text_of[label]}" for label in item["lines"])
        findings.append(row)
    return {**agreed, "findings": findings}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "findings-lookup":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("findings-lookup writes one file")
    result = lookup(json.loads((incoming / "out/agreed.json").read_text(encoding="utf-8")),
                    {path: (incoming / path).read_text(encoding="utf-8") for path in KITS})
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
