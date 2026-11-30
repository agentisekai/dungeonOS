"""Offline deterministic kit for the second look: only what is needed to settle each unsettled question.

Owner's rule (2026-11-28): "a larger model should try to figure it out before it goes to me". When two asks of
the same question disagreed, the second-look room gets, for each one: the question, the lines either ask pointed
at (label and words), and what each ask said. It is not told which check it was or anything about the rest of
the level. Nothing is reworded.
"""

from __future__ import annotations

import json
from pathlib import Path

QUESTIONS = {
    "assumptions": "Does any of these lines rely on something that is not shown to be true?",
    "edge-cases": "Is there a situation in which one of these lines could go wrong that the evidence does not cover?",
    "alternatives": "Is there a clearly simpler or safer way to do what one of these lines does and still meet the task brief?",
    "scope": "Does any of these lines do something the task brief does not ask for?",
    "firewall": "Does any of these lines use or reveal information that the task brief gives no reason to use?",
    "criteria": "Is any of these acceptance criteria left without evidence that proves it?",
    "evidence": "Is any of these pieces of evidence stale, admitted to be missing, or only the author's own word?",
}


def to_settle(looked_up: object) -> dict:
    if not isinstance(looked_up, dict) or not isinstance(looked_up.get("unsettled"), list):
        raise ValueError("looked-up.json must hold an unsettled list")
    items = []
    for item in looked_up["unsettled"]:
        said = [ask["said"] for ask in (item["first_ask"], item["second_ask"]) if ask["answer"] == "yes"]
        items.append({"id": item["id"], "question": QUESTIONS[item["check"]],
                      "lines": [{"label": label, "text": text} for label, text in item["line_text"].items()],
                      "one_reader_said": said[0] if said else "", "another_reader_said": said[1] if len(said) > 1 else "nothing here"})
    return {"items": items}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "unsettled-to-settle":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("unsettled-to-settle writes one file")
    result = to_settle(json.loads((incoming / "out/looked-up.json").read_text(encoding="utf-8")))
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
