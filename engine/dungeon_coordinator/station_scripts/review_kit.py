"""Offline deterministic kit builder for a review packet: each check room gets only what its one question needs.

Owner, 2026-11-28: a room is cut down three ways together - the question, the test, and "giving each room the
tools it needs to only answer that one question". This script makes the kit. The part of the packet a room may
point at is copied one labelled line each ("C3: text"); anything given only for context is copied unlabelled and
marked, so it cannot be pointed at. Text is copied word for word; nothing is summarised.

One script, four registered names; the name says what is labelled and what is context.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

NAMES = {"brief": "Task brief", "change": "Change", "evidence": "Evidence", "criteria": "Acceptance criteria"}
LABEL = {"change": "C", "evidence": "E", "criteria": "K"}
KITS = {  # station id -> (the section a room may point at, the section given for context or None)
    "kit-change-with-evidence": ("change", "evidence"),
    "kit-change-with-brief": ("change", "brief"),
    "kit-criteria-with-evidence": ("criteria", "evidence"),
    "kit-evidence": ("evidence", None),
}
# The same kit with its labelled lines printed last to first. A line keeps its label, so a room asked twice, once
# in each order, can be compared by label: a pick that holds in both orders is about what the line says, not where
# it sits (seen 2026-11-28: some rooms were pulled to the last line).
REVERSED = {name + "-rev": parts for name, parts in KITS.items()}
_ITEM = re.compile(r"^\s*(?:[-*]\s+|(\d{1,3})[.)]\s*)")


def _section_of(heading: str) -> str | None:
    text = heading.lstrip("#").strip().casefold()
    for key, name in NAMES.items():
        if text.startswith(name.casefold()):
            return key
    return None


def sections(packet: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    current = None
    for line in packet.splitlines():
        if line.startswith("## "):
            current = _section_of(line)
            if current is not None:
                found.setdefault(current, [])
            continue
        if current is not None:
            found[current].append(line)
    if not found and packet.strip():
        # No sections at all: someone described the change in plain words (for example in a chat). Treat every
        # sentence as a line of the change, so the rooms have something to point at.
        found['change'] = ['- ' + part.strip() for part in re.split(r'(?<=[.!?:;])\s+', packet) if part.strip()]
    return found


def items(lines: list[str]) -> list[tuple[str | None, str]]:
    """Split a section into items: a bullet or a numbered line starts one; other text lines continue or stand alone."""
    result: list[tuple[str | None, str]] = []
    for line in lines:
        if not line.strip():
            continue
        mark = _ITEM.match(line)
        if mark:
            result.append((mark.group(1), line[mark.end():].strip()))
        elif result and line[:1] in (" ", "\t"):
            result[-1] = (result[-1][0], result[-1][1] + " " + line.strip())
        else:
            result.append((None, line.strip()))
    return [(number, text) for number, text in result if text]


def labelled(section: str, lines: list[str]) -> list[tuple[str, str]]:
    prefix, used, out = LABEL[section], set(), []
    for position, (number, text) in enumerate(items(lines), 1):
        label = prefix + (number if section == "criteria" and number and prefix + number not in used else str(position))
        while label in used:
            label = prefix + str(len(used) + 1)
        used.add(label)
        out.append((label, text))
    return out


def build(packet: str, station_id: str) -> str:
    point_at, context = KITS.get(station_id) or REVERSED[station_id]
    found = sections(packet)
    parts = []
    if context:
        body = [line for line in found.get(context, []) if line.strip()]
        parts.append(f"{NAMES[context]} (for context only):")
        parts.extend(("> " + line.strip()) for line in body) if body else parts.append("> (none in this packet)")
        parts.append("")
    rows = labelled(point_at, found.get(point_at, []))
    if station_id in REVERSED:
        rows = rows[::-1]
    parts.append(f"{NAMES[point_at]}, one labelled line each:")
    parts.extend(f"{label}: {text}" for label, text in rows) if rows else parts.append("(none in this packet; there is nothing to point at)")
    return "\n".join(parts) + "\n"


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station_id = contract.get("station_id")
    if station_id not in KITS and station_id not in REVERSED:
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("review kit writes one kit file")
    text = build((incoming / "in/packet.md").read_text(encoding="utf-8"), station_id)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
