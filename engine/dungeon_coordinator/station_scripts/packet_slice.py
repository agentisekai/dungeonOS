"""Offline deterministic slicer for a review packet: each check room sees only the parts its question is about.

Owner, 2026-11-28: "the gates should only be testing for the premise of the question that part is answering",
and earlier, rooms work "on a fog of war need to know". A room that may quote only from its own slice cannot
answer a neighbour's question with a neighbour's evidence, and the quote lock then checks the premise as well
as the quote. The slice is copied word for word; nothing is summarised.

One script, four registered names; the name says which sections the slice holds.
"""

from __future__ import annotations

import json
from pathlib import Path

SLICES = {
    "packet-slice-brief-change": ("brief", "change"),
    "packet-slice-change-evidence": ("change", "evidence"),
    "packet-slice-criteria-evidence": ("criteria", "evidence"),
    "packet-slice-evidence": ("evidence",),
}
NAMES = {"brief": "task brief", "change": "change", "evidence": "evidence", "criteria": "acceptance criteria"}


def _section_of(heading: str) -> str | None:
    text = heading.lstrip("#").strip().casefold()
    for key, name in NAMES.items():
        if text.startswith(name):
            return key
    return None


def split(packet: str) -> tuple[str, dict[str, str]]:
    header, sections, current = [], {}, None
    for line in packet.splitlines(keepends=True):
        if line.startswith("## "):
            current = _section_of(line)
            if current is not None and current not in sections:
                sections[current] = ""
        if current is None:
            if not line.startswith("## "):
                header.append(line)
        else:
            sections[current] += line
    return "".join(header), sections


def build(packet: str, station_id: str) -> str:
    header, sections = split(packet)
    parts = [header.rstrip("\n") + "\n"] if header.strip() else []
    for key in SLICES[station_id]:
        parts.append(sections[key].rstrip("\n") + "\n" if sections.get(key, "").strip()
                     else f"(This packet has no {NAMES[key]} section.)\n")
    return "\n".join(parts)


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station_id = contract.get("station_id")
    if station_id not in SLICES:
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("packet-slice writes one slice file")
    text = build((incoming / "in/packet.md").read_text(encoding="utf-8"), station_id)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
