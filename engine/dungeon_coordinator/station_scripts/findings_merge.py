"""Offline deterministic merge for the Find problems quest of a decomposed Challenger Steelman review.

Each check room answers one question with yes or no and, on a yes, one or two findings. This script is the
quest's own step: it records every room's answer, copies the findings into one list, and folds findings that
quote the same evidence into one entry that names every check that raised it. It adds and rewords nothing.
"""

from __future__ import annotations

import json
from pathlib import Path

CHECKS = ("assumptions", "edge-cases", "alternatives", "scope", "firewall", "criteria", "evidence")


def _key(text: object) -> str:
    return " ".join(str(text or "").casefold().split()).strip(" .\"'")


def merge(checks: dict[str, object]) -> dict:
    answers, merged, by_quote = {}, [], {}
    for check in CHECKS:
        report = checks[check]
        if not isinstance(report, dict) or report.get("answer") not in ("yes", "no") or not isinstance(report.get("findings"), list):
            raise ValueError("Check file needs an answer of yes or no and a findings list: " + check)
        answers[check] = report["answer"]
        for item in report["findings"]:
            if not isinstance(item, dict):
                raise ValueError("Each finding must be a JSON object: " + check)
            quote = _key(item.get("evidence"))
            if quote and quote in by_quote:
                entry = by_quote[quote]
                if check not in entry["raised_by"]:
                    entry["raised_by"].append(check)
                continue
            entry = {"id": f"F{len(merged) + 1}", "issue": item.get("issue"), "evidence": item.get("evidence"),
                     "criterion": item.get("criterion"), "raised_by": [check]}
            merged.append(entry)
            if quote:
                by_quote[quote] = entry
    return {"answers": answers, "yes_count": sum(1 for a in answers.values() if a == "yes"),
            "finding_count": len(merged), "findings": merged}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") != "findings-merge":
        raise ValueError("Station contract mismatch")
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("findings-merge writes one merged file")
    result = merge({c: json.loads((incoming / f"out/k-{c}.json").read_text(encoding="utf-8")) for c in CHECKS})
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
