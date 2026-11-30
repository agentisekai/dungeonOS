"""Offline deterministic sentence store.

Cuts a source document into small numbered units so a model can point at a unit by its id instead of
retyping it. A heading or a line of code is one unit; prose and list items are cut at each sentence end.
Ids run S001, S002, ... with no gaps. Every unit is a word-for-word piece of its source: a sentence that
wraps onto the next line is one unit and keeps its line break. Units that are
bullets of the same list carry the same "list" number: such steps do not depend on each other, so the rooms
made from them can run side by side. A bullet also carries "under": the id of the sentence that introduces
its list, because a bullet such as "Edge cases." only means something together with "Check for:".
A fenced code block is one unit (its first line) marked "kind": "code", and a heading is marked
"kind": "heading": whether a unit is code or a heading is a fact a script knows, so no model is asked.
Only the lines a room may point at carry a label (owner, 2026-11-28: point, don't retype; "only the lines a
room may point at carry labels; context is unlabelled"). A sentence has an "id". A heading or a code block
is context: it has no id, only "at", its place in the order. The numbering counts every line, so a
sentence keeps the same id whatever sits around it. A bullet's "under" is the id of the sentence that
introduces its list, or the "at" number when a heading does.

The store holds only what the rooms that read it need. It no longer counts the "and / or / comma" joins of a
sentence: that fed a review question that is gone; the blueprint script cuts a list into its items itself.

Owner's rule (2026-11-28): store each line and copy and paste it; do not ask a model to reproduce text
exactly; "we almost want to divide most of them by sentence".
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

MAX_UNITS = 999
_FENCE = re.compile(r"^ {0,3}(```|~~~)")
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+(?=[A-Z0-9\"'`(\[*])")
_KEEP_WHOLE = re.compile(r"^(#{1,6}\s|\||```|~~~)")
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def _units(text: str, fenced: bool) -> list[str]:
    if fenced or _KEEP_WHOLE.match(text):
        return [text]
    return [piece.strip() for piece in _SENTENCE_END.split(text) if piece.strip()]


def build_index(source: str) -> dict[str, Any]:
    lines: list[dict[str, Any]] = []
    fenced = False
    lists = 0
    in_list = False
    lead_in = None
    block_open = 0
    # A paragraph or a bullet is gathered whole before it is cut, so a sentence that wraps onto the next
    # line stays one unit. The gathered text is an exact slice of the source, line break included.
    chunk: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal chunk
        if chunk is None:
            return
        body, list_no, under = chunk["text"].strip(), chunk["list"], chunk["under"]
        chunk = None
        for piece in _units(body, False):
            unit: dict[str, Any] = {"id": f"S{len(lines) + 1:03d}", "text": piece}
            if _KEEP_WHOLE.match(piece) and piece.startswith("#"):
                unit["kind"] = "heading"
            if list_no is not None:
                unit["list"] = list_no
                if under:
                    unit["under"] = under
            lines.append(unit)

    for raw_line in source.splitlines(keepends=True):
        raw = raw_line.rstrip("\r\n")
        text = raw.strip()
        is_fence = bool(_FENCE.match(raw))
        if not text:
            flush()  # a blank line ends the paragraph or the bullet
            continue
        if is_fence or fenced:
            flush()
            # one unit per code block: the first line inside it (or the fence itself when it is empty)
            if is_fence and not fenced:
                lines.append({"id": f"S{len(lines) + 1:03d}", "text": text, "kind": "code"})
                block_open = len(lines) - 1
            elif fenced and not is_fence and lines[block_open]["text"].lstrip().startswith(("```", "~~~")):
                lines[block_open]["text"] = text
            if is_fence:
                fenced = not fenced
            continue
        if _ITEM.match(raw):
            flush()
            if not in_list:
                lists, in_list = lists + 1, True
                lead_in = lines[-1]["id"] if lines and "list" not in lines[-1] else None
            body = _ITEM.sub("", raw_line, count=1)
            chunk = {"text": body if body.strip() else raw_line, "list": lists, "under": lead_in, "whole": False}
            continue
        if in_list and not raw[:1].isspace():
            flush()
            in_list = False  # anything that is not a bullet or an indented continuation ends the list
        whole = bool(_KEEP_WHOLE.match(text))  # a heading or a table row never joins its neighbours
        if chunk is not None and not whole and not chunk["whole"]:
            chunk["text"] += raw_line
            continue
        flush()
        chunk = {"text": raw_line, "list": lists if in_list else None, "under": lead_in if in_list else None,
                 "whole": whole}
    flush()
    if not lines:
        raise ValueError("The source has no text to index")
    if len(lines) > MAX_UNITS:
        raise ValueError("The source has too many sentences for one store; split it first")
    return {"line_count": len(lines), "lines": _unlabel_context(lines)}


def _unlabel_context(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Headings and code lose their id and keep their place as "at"; "under" follows."""
    place = {row["id"]: number for number, row in enumerate(lines, start=1) if row.get("kind")}
    out = []
    for row in lines:
        row = dict(row)
        if row.get("under") in place:
            row["under"] = place[row["under"]]
        if row.get("kind"):
            row["at"] = place[row.pop("id")]
        out.append(row)
    return out


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "source-line-index":
        raise ValueError("Station contract mismatch")
    inputs, outputs = contract.get("inputs"), contract.get("outputs")
    if not isinstance(inputs, list) or len(inputs) != 1 or not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("source-line-index requires one source and one declared output")
    source = (incoming / inputs[0]).read_bytes().decode("utf-8")
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(build_index(source), sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
