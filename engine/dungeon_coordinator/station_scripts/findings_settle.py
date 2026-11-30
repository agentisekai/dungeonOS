"""Offline deterministic step: act on the second look at each unsettled question.

For each unsettled item the second-look room answered yes (naming the lines), no, or cannot say.

  yes, with lines that were among the candidates -> it becomes a finding, in the words of the ask that pointed there
  no                                             -> dropped, and recorded as settled no
  cannot say, no answer, or lines not offered    -> unresolved: it goes to the owner with both answers

The script decides nothing itself and rewords nothing; an answer it cannot use is treated as cannot say.
"""

from __future__ import annotations

import json
from pathlib import Path


def settle(looked_up: object, second_look: object) -> dict:
    if not isinstance(looked_up, dict) or not isinstance(looked_up.get("findings"), list) or not isinstance(looked_up.get("unsettled"), list):
        raise ValueError("looked-up.json must hold findings and unsettled lists")
    rows = second_look.get("settled") if isinstance(second_look, dict) else None
    by_id = {str(row.get("id")): row for row in rows if isinstance(row, dict)} if isinstance(rows, list) else {}
    findings = [dict(item) for item in looked_up["findings"]]
    answers = dict(looked_up.get("answers") or {})
    settled_no, unresolved = [], []
    for item in looked_up["unsettled"]:
        row = by_id.get(item["id"], {})
        answer = str(row.get("answer", "")).strip().lower()
        lines = [label for label in (row.get("lines") or []) if isinstance(label, str) and label in item["line_text"]] if isinstance(row.get("lines"), list) else []
        if answer == "yes" and lines:
            said = next((ask["said"] for ask in (item["first_ask"], item["second_ask"]) if set(ask["lines"]) & set(lines)), "")
            findings.append({"id": f"F{len(findings) + 1}", "check": item["check"], "issue": said, "criterion": lines[0] if item["check"] == "criteria" else "none",
                             "lines": sorted(lines), "line_text": {label: item["line_text"][label] for label in sorted(lines)},
                             "evidence": " | ".join(f"{label}: {item['line_text'][label]}" for label in sorted(lines)),
                             "raised_by": [item["check"]], "settled_by": "second look"})
            answers[item["check"]] = "yes"
        elif answer == "no":
            settled_no.append({"id": item["id"], "check": item["check"]})
            answers[item["check"]] = "no"
        else:
            unresolved.append(item)
    return {"answers": answers, "yes_count": sum(1 for v in answers.values() if v == "yes"), "finding_count": len(findings),
            "findings": findings, "settled_no": settled_no, "unresolved_count": len(unresolved), "unresolved": unresolved}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "findings-settle":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("findings-settle writes one file")
    result = settle(json.loads((incoming / "out/looked-up.json").read_text(encoding="utf-8")),
                    json.loads((incoming / "out/second-look.json").read_text(encoding="utf-8")))
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
