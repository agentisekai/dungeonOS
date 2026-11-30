"""Offline deterministic blueprint builder for Find & Convert.

Turns the model's picks (sentence ids) into the blueprint: room names, file paths, the order of the rooms,
what each room produces and the gate type that goes with it, counts and the vetted risk flags. Nothing is
deployed.

Names are a script's job (playtest 2026-11-28: a picker asked to invent names called twelve rooms
"freeze-inputs"): a room is named from the words of its own sentence, so the name always says what the
sentence says and no model is asked.

What a room produces, and its gate type, are a script's job too. The picker used to guess one of five gate
type names; two careful readers agreed with it about 55% of the time. Now the sentence's own words decide
(gate_for): a "never" or a "must" is a limit, "check" or "report" is a finding, and so on. When no word
decides, the room gets no gate type and is flagged "no-gate-type"; nothing is guessed. This is a suggestion
read off one sentence. The real choice is made when the room is built and its outputs are declared.

One room per item (owner, 2026-11-28: "No room should have a checklist. Each item on a checklist should be
a room."): a sentence that lists several things to find or check ("inspect behavior, regressions, tests,
and scope") becomes one room per item, side by side. Each item is a word-for-word piece of the sentence and
the room keeps the whole sentence, because an item only means something together with it. A limit that
lists what is forbidden ("never edit, create, delete or move") stays one room: one lock holds the whole
list.

Order (owner, 2026-11-28: separate checks "can all be tested in parallel, but by different workers"):
rooms picked from bullets of the same list, and rooms cut from the same sentence, do not depend on each
other. They form one parallel group: each waits only for what came before the group, and the next room
waits for all of them. Everything else runs in the picked order.

Review: "is it a step" is answered by no judge, one or two, and the answers arrive already counted
(out/review-receipt.json). A judge never removes a room (owner, 2026-11-28: "rooms don't get dropped until
they are judged. As harmful or useless and only time will tell those things"). A "no" (one judge, or both
of two) keeps the room and marks it "doubted"; two judges who disagree mark it "step?". Whether a doubted
room is useless is decided later, from what it does when the module runs. A pick with an answer missing is
kept and listed as unreviewed. Every sentence nobody picked is listed too.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_WORD = re.compile(r"[a-z0-9]+")
_SMALL = frozenset("a an and are as at be by for in is it of on or that the this to with".split())
# two judges answer a question; when they disagree there is no verdict: the room is kept and marked
_DISPUTED = {"is_step": "step?"}

# What a room made from a sentence hands over, read from the sentence's own words; the first line that
# matches wins. Each kind of hand-over has one gate type (dungeon-gate-selection: "choose the gate type by
# the room's job"). Measured 2026-11-28 against two blind readers: right 78% of the time on the sentences
# this table was written on and 55% on 60 sentences from five other skills (the model picker: 59% and 20%).
_PRODUCES = (
    # a rule the room must stay inside: a must, a never, an only
    ("limit", "boundary_safety", re.compile(
        r"\b(never|do not|don't|must|cannot|can't|only|unless|without|no more than|at most|stop\w*|not allowed|"
        r"out of scope|avoid\w*|untrusted|modest|exclud\w*|treat|keep|remain\w*|limits?)\b|^no\b")),
    # a decision, a verdict, a sign-off
    ("decision", "release_authority", re.compile(r"\b(decid\w*|verdict|sign[- ]?off|approv\w*|go/no-go)\b")),
    # the same thing it was given, kept unchanged
    ("copy", "intake_freeze", re.compile(r"\b(copy|copies|record\w*|snapshot\w*|captur\w*|preserv\w*|freez\w*)\b")),
    # a list of items that refer to each other
    ("plan", "structured_graph", re.compile(r"\b(plan\w*|sequence|outline|dependenc\w*|in order|roadmap)\b")),
    # something found, checked or reported that must point at the material it was given
    ("finding", "evidence_grounded", re.compile(
        r"\b(check\w*|verif\w*|validat\w*|find\w*|search\w*|look for|read|inspect\w*|audit\w*|cite\w*|quot\w+|"
        r"extract\w*|compar\w*|confirm\w*|identif\w*|report\w*|list|run|rerun|test\w*|exercise|scan\w*|"
        r"falsif\w*|grep|diff|recompute|replay|say|print\w*|produce\w*|review)\b")),
)
# A bullet with no telling word of its own takes its kind from what introduces its list, but only when that
# says the list is a set of limits or a set of things to check.
_FROM_LEAD_IN = ("limit", "finding")

# where a list is joined: ", and", ", or", " and ", " or ", ", "
_JOIN = re.compile(r",\s*(?:and|or)\s+|\s+(?:and|or)\s+|,\s+", re.IGNORECASE)
# words that make a comma or an "and" join clauses (a condition, a reason, an order), not items of a list
_CLAUSE = re.compile(r"\b(if|when|unless|until|while|because|so|then|but|which|that|rather than|before|after|"
                     r"otherwise|not only|instead|e\.g\.|i\.e\.)\b|[;(]", re.IGNORECASE)
MAX_ITEMS = 12


# ---------------------------------------------------------------------------------------------------------
# Sort, never delete (owner, 2026-11-28: "Why do we care if it's a step? Why do they get to decide?" /
# "Chesterton fence. A model can't decide why it's there in a fog of war"). Every line of a part gets a
# pile. Nothing is thrown away, because a worker that sees one part cannot know why a sentence is there.
#   do          something to do or check: becomes a room
#   rule        a never, an only, a must: becomes a lock on the rooms of its part
#   output      says what the result must be: goes to the gate of its part (the quest gate)
#   background  what a worker needs to know: goes to the kit of the rooms of its part
#   sample      code, a table row, a template or an example: the sample that proves a gate
#   heading     names the part
# A script sorts from the words and the structure. When it is not sure, the pile is background and "sure"
# is false; only then may the picker's answer move the sentence to "do". A model moves, it never removes.
PILES = ("do", "rule", "output", "background", "sample", "heading")
_RULE = _PRODUCES[0][2]
_OUTPUT_HEAD = re.compile(r"\b(outputs?|reports?|format|results?|findings?|deliver\w*|returns?|verdict|schema)\b")
_SAMPLE_HEAD = re.compile(r"\b(examples?|templates?|samples?|usage)\b")
_PLACEHOLDER = re.compile(r":\s*X%?\s*$|<[a-z_ -]+>|\{[a-z_]+\}")
_DO_START = re.compile(
    r"^\W*(?:\[ \]\s*)?(?:\*\*)?(run|rerun|use|check|verify|validate|read|write|create|add|make|fix|save|work|report|"
    r"return|produce|compare|inspect|audit|review|search|find|list|record|copy|exercise|recompute|replay|"
    r"reject|pick|ask|fetch|discover|distinguish|release|preserve|pull|follow|grep|emit|post|enable|apply|"
    r"test|identify|confirm|extract|capture|cite|map|plan|decide|approve|install|open|start|set|update|"
    r"delete|remove|merge|commit|push|build|deploy|analyze|summarize|collect|gather|resolve)\b", re.IGNORECASE)


def sort_line(unit: Any, lead_in: Any = None, heading: Any = None) -> tuple[str, str, bool]:
    """(pile, why, sure) for one line of the store. `lead_in` is the text that introduces a bullet's list,
    `heading` the nearest heading above the line."""
    text = str((unit or {}).get("text", ""))
    head = str(heading or "").lower()
    if (unit or {}).get("kind") == "heading":
        return "heading", "a heading", True
    if (unit or {}).get("kind") == "code" or text.lstrip().startswith("|"):
        return "sample", "code or a table row", True
    if _PLACEHOLDER.search(text):
        return "sample", "a template line", True
    if _SAMPLE_HEAD.search(head):
        return "sample", "under an example heading", True
    if text.lstrip().startswith("[ ]"):
        return "do", "a checkbox", True
    found = _RULE.search(text.lower())
    if found:
        return "rule", found.group(0), True
    started = _DO_START.match(text)
    if _OUTPUT_HEAD.search(head) and not started:
        return "output", "under a heading about the result", True
    if started:
        return "do", started.group(1).lower(), True
    if isinstance(lead_in, str):
        produces, _gate, word = gate_for(lead_in)
        if produces == "finding":
            return "do", "listed under: " + str(word), True
        if produces == "limit":
            return "rule", "listed under: " + str(word), True
    return "background", "no word decides", False


def sort_store(store: Any) -> list[dict[str, Any]]:
    """Every line of the store, in order, with its pile. A line keeps its id, or its place when it has none."""
    lines = [row for row in (store.get("lines") if isinstance(store, dict) else None) or [] if isinstance(row, dict)]
    units = {row["id"]: row for row in lines if isinstance(row.get("id"), str)}
    context = {row["at"]: row for row in lines if type(row.get("at")) is int}
    heading, out = None, []
    for row in lines:
        if row.get("kind") == "heading":
            heading = row.get("text")
        under = row.get("under")
        lead_in = ((context if type(under) is int else units).get(under) or {}).get("text")
        pile, why, sure = sort_line(row, lead_in, heading)
        entry = {"pile": pile, "why": why, "sure": sure}
        entry["source_line" if "id" in row else "at"] = row.get("id", row.get("at"))
        out.append(entry)
    return out


def gate_for(sentence: Any, lead_in: Any = None) -> tuple[str | None, str | None, str | None]:
    """(what the room produces, its gate type, the word that decided it). A bullet is read first on its own
    words, then on the words of the sentence or heading that introduces its list. Nothing fits: all None."""
    for text, kinds in ((sentence, None), (lead_in, _FROM_LEAD_IN)):
        if not isinstance(text, str):
            continue
        lowered = text.lower()
        for produces, gate, pattern in _PRODUCES:
            found = pattern.search(lowered)
            if found and (kinds is None or produces in kinds):
                return produces, gate, found.group(0)
    return None, None, None


def list_items(text: Any) -> list[str]:
    """The items of a sentence that is a list ("A, B, or C"), each cut out of the sentence unchanged. A label
    before a colon ("Standard behavior: inspect ...") is not an item. Not a list: an empty result."""
    if not isinstance(text, str) or text.lstrip().startswith(("#", "|", "```", "~~~")):
        return []
    body = text.rsplit(": ", 1)[-1] if ": " in text else text
    if _CLAUSE.search(body):
        return []
    items, at = [], 0
    for cut in [*_JOIN.finditer(body), None]:
        piece = body[at:cut.start() if cut else len(body)].strip().rstrip(".!?").rstrip()
        at = cut.end() if cut else len(body)
        if not re.search(r"\w", piece):
            return []
        items.append(piece)
    return items if 2 <= len(items) <= MAX_ITEMS else []


def room_name(sentence: str, used: set[str], position: int) -> str:
    """Up to five words of the sentence itself, small words left out, made unique."""
    words = _WORD.findall(sentence.lower())
    words = [word for word in words if word not in _SMALL] or words
    text = "-".join(words[:5])[:40].strip("-") or f"room-{position}"
    name, bump = text, 2
    while name in used:
        name, bump = f"{text}-{bump}", bump + 1
    used.add(name)
    return name


def build_blueprint(picks: Any, candidates: Any, vet: Any, store: Any, review: Any = None,
                    options: Any = None) -> dict[str, Any]:
    """options {"rooms_from": "piles"}: rooms are made from the "do" pile and no sentence is dropped; a rule,
    an output description, background or a sample goes to its own place. Default ("picks"): rooms are made
    from the picker's picks as before. Either way the blueprint lists every sentence with its pile."""
    by_piles = isinstance(options, dict) and options.get("rooms_from") == "piles"
    rows = picks.get("picks") if isinstance(picks, dict) else None
    # The picker may answer "none": a part with no steps. That makes a blueprint with no rooms, and every
    # sentence of the part is then listed under "unpicked", so the "none" can be checked one layer up.
    none = isinstance(rows, list) and not rows and picks.get("answer") == "none"
    if not isinstance(rows, list) or (not rows and not none):
        raise ValueError('The picks file needs a picks list; an empty one only with the answer "none"')
    chosen = candidates.get("candidates") if isinstance(candidates, dict) else None
    if not isinstance(chosen, list) or len(chosen) != 1:
        raise ValueError("The blueprint needs exactly one scouted candidate")
    if not isinstance(vet, dict) or not isinstance(vet.get("risk_flags"), list):
        raise ValueError("The blueprint needs the security vet")
    lines = [row for row in (store.get("lines") if isinstance(store, dict) else None) or [] if isinstance(row, dict)]
    # sentences carry an id and may be picked; headings and code are context and carry only their place ("at")
    units = {row["id"]: row for row in lines if isinstance(row.get("id"), str)}
    context = {row["at"]: row for row in lines if type(row.get("at")) is int}
    # The check receipt carries every question; a bare review file carries one. Both are keyed by sentence id.
    # No review at all (review is None): no model decided which picks stay. Every pick becomes a room.
    receipt = isinstance(review, dict) and isinstance(review.get("questions"), dict)
    asked = list(review["questions"]) if receipt else ["is_step"] if review is not None else []
    answers = {row["source_line"]: row
               for row in ((review.get("answers") or review.get("reviews")) if isinstance(review, dict) else None) or []
               if isinstance(row, dict) and isinstance(row.get("source_line"), str)}
    # every line and its pile; the picker's answer and a judge's "no" move a sentence, they never remove it
    sentences = sort_store(store)
    picked_ids = [row.get("source_line") for row in rows if isinstance(row, dict)]
    for position, line in enumerate(picked_ids, start=1):
        if line not in units:
            raise ValueError(f"Pick {position} points at a sentence that is not in the store: {line!r}")
    moved: list[dict[str, Any]] = []
    for entry in sentences:
        line = entry.get("source_line")
        if line is None:
            continue
        entry["picked"] = line in picked_ids
        if entry["picked"] and not entry["sure"]:
            # the picker's move stands even when a judge says "no": the room is made and marked doubted
            entry.update(pile="do", why="picked")
            moved.append({"source_line": line, "from": "background", "to": "do", "by": "picker"})
        elif entry["picked"] and entry["pile"] != "do":
            # two sorters disagree: the script's pile stands and the disagreement is written down
            entry["picker_says"] = "do"
    if by_piles:
        rows = [{"source_line": entry["source_line"]} for entry in sentences if entry["pile"] == "do"]
    dropped: list[dict[str, Any]] = []
    doubted: list[str] = []  # a judge said "not a step": kept, marked, and left for time to tell
    considered: list[dict[str, Any]] = []
    unreviewed: list[str] = []
    split: list[dict[str, Any]] = []
    seen: set[str] = set()
    used: set[str] = set()
    rooms: list[dict[str, Any]] = []
    before: list[str] = []   # what the current group waits for
    group: list[str] = []    # rooms of the group being built
    group_key: Any = None
    groups = 0
    for position, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or not isinstance(row.get("source_line"), str):
            raise ValueError(f"Pick {position} needs a source_line")
        line = row["source_line"]
        if line not in units:
            raise ValueError(f"Pick {position} points at a sentence that is not in the store: {line!r}")
        mine = answers.get(line) or {}
        kind = units[line].get("kind")
        # only a script fact removes a pick: the same sentence picked twice, or a line that is not a
        # sentence. A judge's "no" does not: the room is kept and marked "doubted" further down.
        why = "repeat" if line in seen else "code" if kind == "code" else "heading" if kind == "heading" else None
        if line not in seen and (not by_piles or line in picked_ids):
            considered.append({"source_line": line, "kept": why is None})
        seen.add(line)
        if why:
            dropped.append({"source_line": line, "why": why})
            continue
        list_no = units[line].get("list")
        key = ("list", list_no) if list_no is not None else ("line", line)
        if group and key != group_key:
            before, group = group, []
        if not group:
            groups += 1
        group_key = key
        sentence = str(units[line].get("text", ""))
        under = units[line].get("under")
        lead_in = ((context if type(under) is int else units).get(under) or {}).get("text")
        produces, gate, word = gate_for(sentence, lead_in)
        # only a list of things to find or check is one room per item; a limit keeps its list in one room
        items = list_items(sentence) if produces == "finding" else []
        if items:
            split.append({"source_line": line, "items": len(items)})
        disputed = [question for question in mine.get("disputed") or [] if question in _DISPUTED]
        # a room the script made without the picker was never put to the judges: that is not a missing answer
        missing = (not by_piles or line in picked_ids) and any(
            type(mine.get(question)) is not bool and question not in disputed for question in asked)
        doubt = ["doubted"] if mine.get("is_step") is False else []
        if doubt:
            doubted.append(line)
        flags = sorted([_DISPUTED[question] for question in disputed] + doubt + ([] if gate else ["no-gate-type"]))
        for number, item in enumerate(items or [None], start=1):
            name = room_name(item or sentence, used, position)
            if missing:
                unreviewed.append(name)
            group.append(name)
            room: dict[str, Any] = {"id": name, "depends_on": list(before), "outputs": [f"out/{name}.json"],
                                    "produces": produces, "gate_pack": gate, "gate_why": word,
                                    "source_line": line, "parallel_group": groups}
            if produces == "finding":
                room["layered"] = True  # "nothing found" is a valid answer and clears on the first layer
            if item:
                room.update(item=item, item_no=number, item_count=len(items))
            if flags:
                room["flags"] = list(flags)
            rooms.append(room)
    if by_piles:
        # every sentence the picker picked is accounted for, also one that went to a pile other than "do"
        # (playtest 2026-11-28: a part where the picker picked only rules left this list empty and the gate,
        # rightly, refused the blueprint)
        made = {room["source_line"] for room in rooms}
        considered = [{"source_line": line, "kept": line in made} for line in dict.fromkeys(picked_ids)]
    sizes: dict[int, int] = {}
    for room in rooms:
        sizes[room["parallel_group"]] = sizes.get(room["parallel_group"], 0) + 1
    for room in rooms:  # a group of one is just a step in the chain
        if sizes[room["parallel_group"]] == 1:
            del room["parallel_group"]
    flagged = [{"id": room["id"], "why": room["flags"]} for room in rooms if room.get("flags")]
    complete = review.get("complete") is True if receipt else not unreviewed
    # Nothing is left out silently: every sentence no pick points at is listed (headings and code aside).
    unpicked = [line for line, unit in units.items()
                if line not in seen and unit.get("kind") not in ("code", "heading")]
    # "script": the picker picked nothing, and the rooms there are were made by the script from the words
    return {"picker_answer": ("script" if rooms else "none") if none else "steps", "reviewed_by": len(asked) and "judges" or "nobody",
            "module_name": chosen[0]["name"], "source_sha256": chosen[0]["sha256"], "risk_flags": vet["risk_flags"],
            "rooms": rooms, "room_count": len(rooms), "considered": considered, "dropped": dropped,
            "unreviewed": unreviewed, "flagged": flagged, "split": split, "reviews_complete": complete,
            "unpicked": unpicked, "doubted": doubted,
            # sort, never delete: every line of the part and where it went
            "rooms_from": "piles" if by_piles else "picks", "sentences": sentences, "moved": moved,
            "rules": [e["source_line"] for e in sentences if e["pile"] == "rule"],
            "gate": {"outputs": [e["source_line"] for e in sentences if e["pile"] == "output"],
                     "samples": [e.get("source_line", e.get("at")) for e in sentences if e["pile"] == "sample"]},
            "kit": [e["source_line"] for e in sentences if e["pile"] == "background"],
            "sorters_disagree": [e["source_line"] for e in sentences if e.get("picker_says")],
            "zero_distill_gaps": True, "owner_approval_required": True, "auto_deployed": False}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    wanted = {"convert-qualify": 6, "convert-qualify-0": 5}.get(contract.get("station_id"))
    if wanted is None:
        raise ValueError("Station contract mismatch")
    inputs, outputs = contract.get("inputs"), contract.get("outputs")
    if not isinstance(inputs, list) or len(inputs) != wanted or not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("convert-qualify requires the options, the picks, the candidate, the vet and the sentence store, in that order, then the review receipt when there was a review")
    options, picks, candidates, vet, store, *rest = (json.loads((incoming / path).read_text(encoding="utf-8")) for path in inputs)
    review = rest[0] if rest else None
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(build_blueprint(picks, candidates, vet, store, review, options), sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
