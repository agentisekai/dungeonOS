"""Offline deterministic step: a value that is not in the evidence becomes the word unknown.

Owner, 2026-11-28: "i don't want to fail work a simple script can fix". A model that reads looked-up pages and
writes a table sometimes rewords a value (16 GB for 16GB DDR4) or fills a gap from memory. Neither can be told
from an invented value by a gate, so the gate used to reject the whole table. This script makes the table safe
instead: every value cell (after the first column) is kept only when its text is really in evidence.md, letter
case and spacing aside; otherwise it is replaced by unknown. Names, header and row order are not touched.
It adds nothing and rewords nothing. No model.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path


def _squash(text: str) -> str:
    return " ".join(text.casefold().split())


def keep_evidenced(table: str, evidence: str) -> tuple[str, int, int]:
    rows = [row for row in csv.reader(io.StringIO(table.strip()), strict=True) if row]
    if len(rows) < 2 or len(rows[0]) < 2 or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("draft-table.csv must be a table: a header and rows with the same number of cells")
    known = _squash(evidence)
    kept = replaced = 0
    for row in rows[1:]:
        for index in range(1, len(row)):
            cell = _squash(row[index])
            if cell == "unknown":
                row[index] = "unknown"
            elif cell and cell in known:
                kept += 1
            else:
                row[index] = "unknown"
                replaced += 1
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue(), kept, replaced


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "table-keep-evidenced":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("table-keep-evidenced writes one file")
    table, _kept, _replaced = keep_evidenced((incoming / "out/draft-table.csv").read_text(encoding="utf-8"),
                                             (incoming / "in/evidence.md").read_text(encoding="utf-8"))
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(table, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
