"""Offline deterministic final check of the pre-reviews for Find & Convert.

Owner, 2026-11-28: the review is split into small yes/no questions, and "the final reviewer just needs to
make sure the prereviews were verified". Counting answers, and comparing two of them, is a script's job.

A question is answered by one judge or by two ("two judges for one result" is a choice per question). For
every picked sentence and every question: is there an answer, and with two judges, do they agree?

  one judge:   yes -> true      no -> false
  two judges:  both yes -> true      both no -> false      one of each -> disputed (no verdict)

When the picker answered "none" (no steps in this part) there is nothing to count: the receipt says
"answer": "none" and is complete. Otherwise "answer" is "counted".

A missing answer or a dispute does not fail the work. It is written down, the blueprint keeps the room and
flags it, and "complete" is false when an answer is missing, so nobody can read the result as fully reviewed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# review file (without the judge letter) -> the question it answers
REVIEW_FILES = {"out/pick-review": "is_step"}
QUESTIONS = tuple(REVIEW_FILES.values())
STATIONS = ("convert-review-check", "convert-review-check-1")


def question_of(path: str) -> str:
    """out/pick-review.json, out/pick-review-a.json and out/pick-review-b.json all answer "is_step"."""
    stem = path[:-len(".json")] if path.endswith(".json") else path
    if stem[-2:] in ("-a", "-b"):
        stem = stem[:-2]
    if stem not in REVIEW_FILES:
        raise ValueError("Not a review file this check knows: " + path)
    return REVIEW_FILES[stem]


def _given(review: Any, question: str, table: dict[str, Any]) -> tuple[dict[str, bool], list[str]]:
    given: dict[str, bool] = {}
    extra: list[str] = []
    for row in (review.get("reviews") if isinstance(review, dict) else None) or []:
        if not isinstance(row, dict) or not isinstance(row.get("source_line"), str):
            continue
        if row["source_line"] not in table:
            extra.append(row["source_line"])
        elif type(row.get(question)) is bool and row["source_line"] not in given:
            given[row["source_line"]] = row[question]
    return given, extra


def check_reviews(picks: Any, reviews: dict[str, Any]) -> dict[str, Any]:
    """`reviews` maps each question to the list of its judges' review files (one or two)."""
    rows = picks.get("picks") if isinstance(picks, dict) else None
    # "No steps in this part" is a valid answer from the picker: nothing to count, and the receipt says so.
    none = isinstance(rows, list) and not rows and picks.get("answer") == "none"
    if not isinstance(rows, list) or (not rows and not none):
        raise ValueError('The picks file needs a picks list; an empty one only with the answer "none"')
    lines = [str(row.get("source_line")) if isinstance(row, dict) else "" for row in rows]
    order = list(dict.fromkeys(lines))
    table: dict[str, dict[str, Any]] = {line: {} for line in order}
    questions: dict[str, dict[str, Any]] = {}
    for question, files in reviews.items():
        files = files if isinstance(files, list) else [files]
        answers = [_given(review, question, table) for review in files]
        missing = [line for line in order if any(line not in given for given, _extra in answers)]
        disputed = [line for line in order if line not in missing
                    and len({given[line] for given, _extra in answers}) > 1]
        for line in order:
            if line in missing:
                continue
            if line in disputed:
                table[line].setdefault("disputed", []).append(question)
            else:
                table[line][question] = answers[0][0][line]
        questions[question] = {
            "judges": len(files), "answered": len(order) - len(missing),
            "no": [line for line in order if table[line].get(question) is False],
            "disputed": disputed, "missing": missing,
            "extra": sorted({line for _given_, extra in answers for line in extra})}
    return {"answer": "none" if none else "counted", "picks": len(order), "repeated_picks": sorted({line for line in lines if lines.count(line) > 1}),
            "questions": questions, "answers": [{"source_line": line, **table[line]} for line in order],
            "complete": all(not row["missing"] and not row["extra"] for row in questions.values())}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    if contract.get("station_id") not in STATIONS:
        raise ValueError("Station contract mismatch")
    inputs, outputs = contract.get("inputs"), contract.get("outputs")
    if not isinstance(inputs, list) or len(inputs) < 2 or not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("convert-review-check requires the picks and at least one review file")
    picks, *files = (json.loads((incoming / path).read_text(encoding="utf-8")) for path in inputs)
    grouped: dict[str, list[Any]] = {}
    for path, review in zip(inputs[1:], files):
        grouped.setdefault(question_of(path), []).append(review)
    if set(grouped) != set(QUESTIONS) or any(len(reviews) > 2 for reviews in grouped.values()):
        raise ValueError("Every review question needs one judge or two")
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(check_reviews(picks, grouped), sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
