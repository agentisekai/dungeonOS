"""Offline deterministic steps of the Craft Anything level. One file; every script room of the level; no model.

Craft Anything studies a tool from the owner's notes and writes a clean-room spec to rebuild it from: what it
does, its limits and errors, what depends on what, and a list of comparisons still to be run.

Why these are scripts (owner, 2026-11-28: "script first"; "a room points at stored text, it does not retype it";
"the gates should only be testing for the premise of the question that part is answering"; "i don't want to
fail work a simple script can fix"; "No room should have a checklist. Each item on a checklist should be a
room."; 2026-11-29: "one good prompt for one thing", "need to know and fog of war"):

  Quest Study
  craft-number-study    labels each sentence of the study notes (S1, S2, ...). The studied tool's own source
                        (fenced blocks, a section whose heading says "source", code-shaped lines) gets no label
                        and is not passed on, so no later room sees it: that is the clean room
  craft-study-gate      quest gate: the numbered study is exactly what the notes say, in order, with no source
                        line in it; counts what was withheld; names the lines there is no slot for

  Quest Spec
  craft-slot-01 .. 12   one line of the study per slot file, with the heading it sat under: what ONE model room
                        is handed to answer ONE question about ONE line. A slot with no line starts with
                        EMPTY-SLOT and carries the answer, so no model is called for it
  craft-collect-does    collects the line answers into the list of lines that state a thing the tool does
  craft-collect-cases   collects the line answers into the list of lines that state a limit, error or case
  craft-behavior-list   copies the picked lines into one list: B1.. things the tool does, E1.. cases
  craft-case-slot-NN    one case per slot file, above the things the tool does: which is it a case of?
  craft-thing-slot-NN   one thing the tool does per slot file, above the other ones: does it build on one?
  craft-collect-owners  collects the case answers into one owner per case (the file the old pick-many room wrote)
  craft-collect-needs   collects the thing answers into the dependencies (the file the old pick-many room wrote)
  craft-build-spec      settles one owner per case and the dependencies from the two collected answers (what an
                        answer got wrong becomes "unknown" or is set aside as disputed, and is written down),
                        joins them with the list, computes the build order
  craft-spec-gate       quest gate: the spec holds together, and every file of the quest is what its script
                        would write from the answers. Counts the answers and marks the ones worth a second look

  Quest Check
  craft-test-kit        one labelled line per behavior, its cases beneath it
  craft-try-slot-NN     one line of the kit per slot file: can it be tried from what is written?
  craft-collect-tried   collects the try answers into the list of lines that can be tried
  craft-checklist       one row per behavior, in build order. The result column is always "not run"
  craft-copy-check      counts lines, and pieces of lines, of the studied tool's source in the spec or checklist
  craft-leak-check      counts credential-shaped text in the study, the spec and the checklist. Kinds only
  craft-parity-gate     quest gate: the checklist, the kit and the can-be-tried list are what the scripts would
                        write, no row claims a result, nothing was copied, nothing leaked

  Second look (marks for the owner; nothing depends on them)
  craft-word-slot-NN    the request and one word of it per slot file: does the word name a command or feature?
  craft-collect-missing looks the words answered yes up in the kit and names the ones no line uses
  craft-filed-slot-NN   one filed case and the line it sits under per slot file: does it belong there?
  craft-collect-misplaced  collects the cases answered no

  Level gate
  craft-intake          the kind of target and the stack to build in, when the request names exactly one
  craft-receipt         reads the three quest gates and the second look. "ready" is computed. Nothing is built,
                        compared or pushed here, and the receipt says so with values this script sets

Every family of one-item rooms has twelve slots. A collector writes each slot's answer into its own file, so a
quest gate can work the collected list out again without reading the slot files (a script room takes 16 files).

The old pack asked a model to write clean_room_only: true, proprietary_source_copied: false, credential_leaks: 0,
parity_checks_passed: true, pushed_to_main: false and five more. Nothing checked any of them.
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

_LABEL = re.compile(r"^([A-Z]\d+):\s*(.*)$")
_FENCE = re.compile(r"^\s*(```+|~~~+)")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
_SOURCE_HEAD = re.compile(r"\bsource\b", re.I)
_METHOD_HEAD = re.compile(r"\b(?:studied|method|how i)\b", re.I)
_LIMIT_HEAD = re.compile(r"\b(?:limits?|errors?|edge cases?|unusual|caveats?|failures?)\b", re.I)
# A line is the studied tool's source when it has the shape of a statement, not of a sentence.
_CODE = re.compile(
    r"[;{}]\s*$"
    r"|^(?:def \w+\s*\(|class \w+\s*[(:]|function\b.*\(|#include\b|(?:const|let|var) \w+\s*=|public |private )"
    r"|^(?:package|using) [\w.]+;?$"
    r"|^import [\w.]+(?: as \w+)?(?:\s*,\s*[\w.]+(?: as \w+)?)*$"
    r"|^from [\w.]+ import [\w.*]+(?:\s*,\s*[\w.*]+)*$"
    r"|^return\s*(?:[\w.]+\(.*\)|[\w.\[\]]+|\(.*\)|[\"'].*[\"']|\d+)?$"
    r"|^(?:if|while|for) \(|^for \w+(?:\s*,\s*\w+)* in .+:|^(?:if|elif|while) .+:\s*$|^(?:else|try|finally):\s*$"
    r"|^[A-Za-z_][\w.]*(?:\[[^\]]*\])?\s*(?:=|\+=|-=|\*=|:=)\s*\S"
    r"|^[A-Za-z_][\w.]*\([^)]*\)\s*$")
_SENTENCE_END = re.compile(r"(?:(?<=[.!?])|(?<=[.!?][\"')]))\s+(?=[A-Z0-9\"'(`])")
# A source line shorter than this (after squeezing spaces) is a brace, "else:" or similar: it would match by chance.
SOURCE_LINE_MIN = 12
# A piece of a source line this long, holding at least one code character, counts as copied.
COPY_PIECE = 20
_CODE_CHAR = re.compile(r"[()\[\]{}=_;<>+*/\\\"']")
SLOTS = 12               # rooms per family of one-item questions (lines, cases, things, request words)
# What a line of the notes IS, in the word a reader would use for it. Three of the words mean "a case".
KINDS = ("behavior", "limit", "error", "case", "both", "other")
DOES_KINDS = ("behavior", "both")
CASE_KINDS = ("limit", "error", "case", "both")
NEED_MAX = 3             # the most lines one line may be said to build on
# A slot with nothing in it: the first line tells the engine to call no model, the rest is the room's answer.
EMPTY_SLOT = 'EMPTY-SLOT\n{"kind": "other"}\n'
EMPTY_OWNER = 'EMPTY-SLOT\n{"owner": "unknown"}\n'
EMPTY_NEED = 'EMPTY-SLOT\n{"answer": "no", "lines": []}\n'
EMPTY_NO = 'EMPTY-SLOT\n{"answer": "no"}\n'
EMPTY_YES = 'EMPTY-SLOT\n{"answer": "yes"}\n'
ALL_FILED = "every thing the tool does (the case is said to hold for all of them)"
_CASE_LINE = re.compile(r"^\s+unusual case ([A-Z]\d+): (.*)$")
_WORD = re.compile(r"`[^`\n]+`|[A-Za-z][A-Za-z0-9]*(?:[-_'][A-Za-z0-9]+)*")
# Words that name nothing. A guess list: a word left in only costs one small question.
_STOP = frozenset(
    "a an the and or but of for from in on to into onto with without by at as is are was were be been it its this that "
    "these those i me my we our you your they their them please so then than if not no do does can could should would "
    "will shall may might must have has had what which who how when where why all any some each every also just only".split())
POINT_MAX = 32           # the most items a receipt repeats from a second look
# The old pack's intake choices and the words that give them away.
_KIND_CUES = (("cli-tool", r"\bcli\b|command[- ]line"), ("web-app", r"\bweb[- ]?app\b"), ("website", r"\bweb ?site\b"),
              ("api-service", r"\bapi\b"), ("desktop-app", r"\bdesktop\b"))
_STACK_CUES = (("python", r"\bpython\b"), ("typescript", r"\btypescript\b"), ("rust", r"\brust\b"),
               ("html-css-js", r"\bhtml\b|\bcss\b|\bjavascript\b"), ("mcp-server", r"\bmcp\b"))
_SECRETS = (("openai_or_anthropic_key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
            ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
            ("github_token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})\b")),
            ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
            ("password_assignment", re.compile(r"(?i)\b(?:password|passwd|secret|api[_-]?key)\s*[:=]\s*\S{6,}")))
_SECRET_KEY = re.compile(r"(?i)^(?:password|passwd|secret|api[_-]?key|token)$")
CHECKLIST_HEAD = ["behavior", "what_to_compare", "unusual_cases", "can_be_tried_from_the_study", "result"]
NOT_RUN = "not run"
OTHER_OWNERS = ("all", "unknown")
OWNERS_LINE = "Other owners a case may have: all (it holds for every B line), unknown (not clear from these lines)."
# Words that make a "no" worth a second look. They mark; they never fail a run.
_LIMIT_WORDS = re.compile(r"(?i)\b(?:errors?|fails?|cannot|can't|does not|doesn't|no such|empty|missing|at most|limits?|maximum|invalid|exits? with code)\b")
_REFERENCE_WORDS = re.compile(r"(?i)\b(?:same way|instead of|after|before|once|requires?|needs?|depends? on|builds? on)\b")
_RESULT_WORDS = re.compile(r"(?i)\b(?:prints?|shows?|returns?|displays?|outputs?|writes?|exits?)\b")


def _squash(text: str) -> str:
    return " ".join(text.casefold().split())


def _unix(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _split_brief(brief: str) -> tuple[list[tuple[str, str]], list[str], bool]:
    """(items, source lines, a fence was left open). An item is ("heading", line) or ("prose", line).

    Source is: what sits inside a fenced block (a fence closes only with its own kind; one left open withholds
    the rest, the safe side for a clean room), every line under a heading that says "source", and a line shaped
    like a statement. The last rule is a guess by shape; the first two are the owner's own marking."""
    items, source, fence, in_source = [], [], None, False
    for raw in _unix(brief).split("\n"):
        mark = _FENCE.match(raw)
        if mark:
            kind = mark.group(1)[0]
            if fence is None:
                fence = kind
            elif fence == kind:
                fence = None
            else:
                source.append(raw.strip())
            continue
        line = raw.strip()
        if not line:
            continue
        if fence:
            source.append(line)
            continue
        head = _HEADING.match(line)
        if head:
            in_source = bool(_SOURCE_HEAD.search(head.group(2)))
            items.append(("heading", line))
            continue
        line = _BULLET.sub("", line)
        if in_source or _CODE.search(line):
            source.append(line)
        else:
            items.append(("prose", line))
    return items, source, fence is not None


def source_lines(brief: str) -> list[str]:
    return list(dict.fromkeys(_squash(line) for line in _split_brief(brief)[1] if len(_squash(line)) >= SOURCE_LINE_MIN))


def number_study(brief: str) -> str:
    """One labelled line per sentence or bullet of prose. A heading is context, without a label. Source is left out."""
    out, count = [], 0
    for kind, line in _split_brief(brief)[0]:
        if kind == "heading":
            out.append(line)
            continue
        for piece in _SENTENCE_END.split(line):
            piece = piece.strip()
            if len(piece) >= 3:
                count += 1
                out.append(f"S{count}: {piece}")
    if not count:
        raise ValueError("study-brief.md has no lines to label")
    return "\n".join(out) + "\n"


def _lines(text: str, letter: str = "") -> dict[str, str]:
    found = {}
    for raw in _unix(text).split("\n"):
        match = _LABEL.match(raw.strip())
        if match and (not letter or match.group(1).startswith(letter)):
            found[match.group(1)] = match.group(2)
    return found


def limit_labels(study: str, heading: re.Pattern = _LIMIT_HEAD) -> list[str]:
    """Labels of the lines the owner's notes put under a heading that names limits, errors or unusual cases."""
    found, under = [], False
    for raw in _unix(study).split("\n"):
        line = raw.strip()
        head = _HEADING.match(line)
        if head:
            under = bool(heading.search(head.group(2)))
        elif under and _LABEL.match(line):
            found.append(_LABEL.match(line).group(1))
    return found


def study_gate(brief: str, study: str) -> dict:
    """The study quest's gate. The numbered study must be the notes, cut and labelled, and nothing else."""
    wrong = []
    items, source, open_fence = _split_brief(brief)
    known = _lines(study, "S")
    try:
        expected = number_study(brief)
    except ValueError:
        expected = None
    if expected is None or not _same_text(study, expected):
        wrong.append("the numbered study is not what the notes give when cut and labelled")
    if list(known) != [f"S{n}" for n in range(1, len(known) + 1)] or not known:
        wrong.append("the labels do not run S1, S2, ... without a gap")
    prose = _squash(" ".join(line for _, line in items))
    if any(_squash(text) not in prose for text in known.values()):
        wrong.append("a labelled line is not in the notes")
    squashed = _squash(study)
    if any(line in squashed for line in source_lines(brief)):
        wrong.append("a line of the studied tool's source is in the numbered study")
    return {"ok": not wrong, "wrong": wrong, "lines": len(known), "slots": SLOTS, "not_asked": list(known)[SLOTS:],
            "source_lines_withheld": len(source), "fence_left_open": "yes" if open_fence else "no",
            "limits_section": "yes" if limit_labels(study) else "no"}


def slot(study: str, study_check: object, number: int) -> str:
    """The kit of ONE question about ONE line: the line and the heading it sat under. No label, no other line."""
    if not isinstance(study_check, dict) or study_check.get("ok") is not True:
        raise ValueError("study-check.json does not say ok: no slot is cut from a study that failed its gate")
    heading, n = "(none)", 0
    for raw in _unix(study).split("\n"):
        line = raw.strip()
        head = _HEADING.match(line)
        if head:
            heading = head.group(2).strip()
        elif _LABEL.match(line) and line.startswith("S"):
            n += 1
            if n == number:
                return f"Heading it sat under: {heading}\nLine: {_LABEL.match(line).group(2)}\n"
    return EMPTY_SLOT


def slot_kinds(study: str, answers: list) -> dict[str, str]:
    """Label -> the kind its slot answered. A slot with no line is not in it. An answer that is not one of the
    six words counts as "other" (the room's lock refuses it before this is reached)."""
    labels = list(_lines(study, "S"))[:SLOTS]
    kinds = {}
    for label, answer in zip(labels, answers):
        said = answer.get("kind") if isinstance(answer, dict) else None
        kinds[label] = said if said in KINDS else "other"
    return kinds


def _tally(study: str, kinds: dict) -> dict:
    """What a collector writes beside its list: the answer of every slot (so the quest gate can work the list out
    again without reading twelve more files), how many slots held a line, and the lines no slot was left for."""
    return {"answers": kinds, "asked": len(kinds), "empty_slots": SLOTS - len(kinds), "not_asked": list(_lines(study, "S"))[SLOTS:],
            "said": {kind: sum(1 for said in kinds.values() if said == kind) for kind in KINDS}}


def does_file(study: str, kinds: dict) -> dict:
    return {"lines": [label for label, kind in kinds.items() if kind in DOES_KINDS], **_tally(study, kinds)}


def cases_file(study: str, kinds: dict) -> dict:
    """The lines answered limit, error, case or both. A line the owner's own notes put under a limits or errors
    heading is a case whatever its slot answered (the owner's marking outranks a guess): named in from_heading."""
    headed = set(limit_labels(study))
    lines = [label for label, kind in kinds.items() if kind in CASE_KINDS or label in headed]
    return {"answer": "yes" if lines else "no", "lines": lines,
            "from_heading": [label for label in lines if kinds[label] not in CASE_KINDS], **_tally(study, kinds)}


def collect_does(study: str, answers: list) -> dict:
    return does_file(study, slot_kinds(study, answers))


def collect_cases(study: str, answers: list) -> dict:
    return cases_file(study, slot_kinds(study, answers))


def _recorded(file: object, labels: list, valid) -> dict | None:
    """The slot answers a collector wrote into its file, when they are one valid answer per asked item, in order."""
    said = file.get("answers") if isinstance(file, dict) else None
    if not isinstance(said, dict) or list(said) != list(labels) or not all(valid(value) for value in said.values()):
        return None
    return said


# ---- one case, one question: which thing the tool does is it a case of?

def case_slot(behaviors_md: str, number: int) -> str:
    """The kit of ONE question about ONE case: the case, and the things the tool does to choose among."""
    things, cases = _lines(behaviors_md, "B"), _lines(behaviors_md, "E")
    if number > len(cases) or not things:
        return EMPTY_OWNER
    # 2026-11-29: the answers this room may give, each as the answer it is, made from this file's own labels.
    # Before, the page showed the shape "with a label from another file: {"owner": "K4"}", and in runs 4 and 5 the
    # room of case 2 wrote exactly {"owner":"K4"}: it copied the only labelled answer it was shown.
    return (f"Unusual case: {list(cases.values())[number - 1]}\nThings the tool does:\n"
            + "".join(f"{label}: {text}\n" for label, text in things.items())
            + "Answers you may give (one of these):\n"
            + "".join(f'{{"owner": "{label}"}} = it is a case of {label}\n' for label in things)
            + '{"owner": "all"} = it holds for every one of those things\n'
            + '{"owner": "unknown"} = these lines do not make it clear\n')


def owners_file(behaviors_md: str, said: dict) -> dict:
    """The owner answers in the shape the spec is built from. "none" is read as "unknown". A label that is not in
    the list is passed on as given: craft-build-spec sets it to unknown and writes that down."""
    pairs = [{"edge": case, "behavior": "unknown" if owner == "none" else owner} for case, owner in said.items()]
    return {"answer": "paired" if pairs else "none", "pairs": pairs, "answers": said, "asked": len(said), "empty_slots": SLOTS - len(said)}


def collect_owners(behaviors_md: str, answers: list) -> dict:
    said = {}
    for case, answer in zip(list(_lines(behaviors_md, "E"))[:SLOTS], answers):
        owner = answer.get("owner") if isinstance(answer, dict) else None
        said[case] = owner if isinstance(owner, str) and owner else "unknown"
    return owners_file(behaviors_md, said)


# ---- one thing the tool does, one question: does it build on another one?

def thing_slot(behaviors_md: str, number: int) -> str:
    """The kit of ONE question about ONE line: the line, and the other lines it could build on (labelled, so the
    answer can point). The line itself has no label here, so it cannot be pointed at. One line alone: no question."""
    things = _lines(behaviors_md, "B")
    if number > len(things) or len(things) < 2:
        return EMPTY_NEED
    own = list(things)[number - 1]
    return (f"This line: {things[own]}\nOther lines:\n"
            + "".join(f"{label}: {text}\n" for label, text in things.items() if label != own))


def _need_answer(answer: object) -> dict:
    said = answer.get("answer") if isinstance(answer, dict) else None
    said = said if said in ("yes", "no", "unknown") else "unknown"
    lines = answer.get("lines") if isinstance(answer, dict) and isinstance(answer.get("lines"), list) else []
    # the room's lock lets at most NEED_MAX labels by; a longer list is cut here, never refused
    return {"answer": said, "lines": [label for label in lines if isinstance(label, str)][:NEED_MAX] if said == "yes" else []}


def needs_file(behaviors_md: str, said: dict) -> dict:
    links = [{"behavior": label, "needs": dep} for label, answer in said.items() for dep in answer["lines"]]
    overall = "yes" if links else "unknown" if any(answer["answer"] == "unknown" for answer in said.values()) else "no"
    asked = len(said) if len(said) > 1 else 0
    return {"answer": overall, "needs": links, "answers": said, "asked": asked, "empty_slots": SLOTS - asked}


def collect_needs(behaviors_md: str, answers: list) -> dict:
    things = list(_lines(behaviors_md, "B"))[:SLOTS]
    return needs_file(behaviors_md, {label: _need_answer(answer) for label, answer in zip(things, answers)})


def _picked(answer: object, known: dict[str, str]) -> list[str]:
    labels = answer.get("lines") if isinstance(answer, dict) else None
    chosen = {label for label in labels if isinstance(label, str)} if isinstance(labels, list) else set()
    return [label for label in known if label in chosen]  # in the order of the study, each once


def _roles(study: str, behavior_lines: object, edge_lines: object) -> tuple[list[str], list[str], list[str]]:
    """(labels listed as things the tool does, labels listed as cases, labels picked as both).

    A line picked as both keeps both roles, unless the notes themselves put it under a limits heading: then it is
    a case only (as long as something else is left that the tool does)."""
    known = _lines(study, "S")
    does = _picked(behavior_lines, known)
    says_yes = isinstance(edge_lines, dict) and edge_lines.get("answer") == "yes"
    cases = _picked(edge_lines, known) if says_yes else []
    both = [label for label in does if label in cases]
    under_limits = set(limit_labels(study))
    for label in both:
        if label in under_limits and len(does) > 1:
            does.remove(label)
    return does, cases, both


def behavior_list(study: str, behavior_lines: object, edge_lines: object) -> str:
    known = _lines(study, "S")
    does, cases, _ = _roles(study, behavior_lines, edge_lines)
    if not does:
        raise ValueError("behavior-lines.json picks no line of study.md")
    out = ["Things the tool does:"] + [f"B{n}: {known[label]}" for n, label in enumerate(does, 1)]
    out += ["", "Limits, errors and unusual cases:"] + ([f"E{n}: {known[label]}" for n, label in enumerate(cases, 1)] or ["(none)"])
    out += ["", OWNERS_LINE]
    return "\n".join(out) + "\n"


def _short(value: object) -> str:
    return str(value)[:16]


def settle_owners(behaviors_md: str, answer: object) -> dict:
    """Exactly one owner per case: a B label that is in the list, "all" or "unknown". Never fails on the answer:
    what it cannot use becomes "unknown" and the reason is written down."""
    things, cases = _lines(behaviors_md, "B"), _lines(behaviors_md, "E")
    said = answer.get("answer") if isinstance(answer, dict) else None
    pairs = answer.get("pairs") if isinstance(answer, dict) and said == "paired" and isinstance(answer.get("pairs"), list) else []
    owner, repairs = {}, []
    if cases and said != "paired":
        repairs.append(f"the answer was {_short(said)!r} although {len(cases)} case(s) are listed; every owner set to unknown")
    for pair in pairs:
        case, behavior = (pair.get("edge"), pair.get("behavior")) if isinstance(pair, dict) else (None, None)
        if case not in cases:
            repairs.append(f"left out a pair for {_short(case)!r}, which is not a case in the list")
        elif case in owner:
            repairs.append(f"{case} was given a second owner; the first one is kept")
        elif behavior in things or behavior in OTHER_OWNERS:
            owner[case] = behavior
        else:
            owner[case] = "unknown"
            repairs.append(f"{case} was given {_short(behavior)!r}, which is not a label in the list; owner set to unknown")
    for case in cases:
        if case not in owner:
            owner[case] = "unknown"
            if said == "paired":
                repairs.append(f"{case} was given no owner; owner set to unknown")
    return {"owners": [{"edge": case, "behavior": owner[case]} for case in cases], "repairs": repairs, "cases": len(cases)}


def _reaches(graph: dict[str, list[str]], start: str, goal: str) -> bool:
    todo, seen = [start], set()
    while todo:
        node = todo.pop()
        if node == goal:
            return True
        if node not in seen:
            seen.add(node)
            todo.extend(graph.get(node, []))
    return False


def _order(graph: dict[str, list[str]]) -> list[str] | None:
    """Every id after the ids it depends on; ties in the order given. None when something is circular or unknown."""
    done, left = [], list(graph)
    while left:
        ready = next((node for node in left if all(dep in done for dep in graph[node])), None)
        if ready is None:
            return None
        done.append(ready)
        left.remove(ready)
    return done


def settle_needs(behaviors_md: str, answer: object) -> dict:
    """The dependencies the answer gives, as far as they can stand together.

    A link naming a label that is not in the list, or a line needing itself, is left out. The same pair in both
    directions cannot both be true: both halves are set aside as disputed, neither is kept. A link that would
    close a longer circle is set aside too. Nothing here decides which half was right; the owner does."""
    things = _lines(behaviors_md, "B")
    said = answer.get("answer") if isinstance(answer, dict) else None
    given = answer.get("needs") if isinstance(answer, dict) and said == "yes" and isinstance(answer.get("needs"), list) else []
    repairs, valid = [], []
    for link in given:
        behavior, dep = (link.get("behavior"), link.get("needs")) if isinstance(link, dict) else (None, None)
        if behavior not in things or dep not in things:
            repairs.append(f"left out a dependency that names a label not in the list: {_short(behavior)!r} needs {_short(dep)!r}")
        elif behavior == dep:
            repairs.append(f"left out {behavior} needing itself")
        elif (behavior, dep) not in valid:
            valid.append((behavior, dep))
    graph: dict[str, list[str]] = {label: [] for label in things}
    disputed = []
    for behavior, dep in valid:
        if (dep, behavior) in valid:
            disputed.append({"behavior": behavior, "needs": dep, "why": "the answer gives this pair in both directions"})
        elif _reaches(graph, dep, behavior):
            disputed.append({"behavior": behavior, "needs": dep, "why": "it would close a circle with links before it"})
        else:
            graph[behavior].append(dep)
    return {"answer": said if said in ("yes", "no", "unknown") else "unknown",
            "links": [{"behavior": behavior, "needs": dep} for behavior, deps in graph.items() for dep in deps],
            "disputed": disputed, "repairs": repairs}


def _dict_rows(value: object, key: str) -> list[dict]:
    rows = value.get(key) if isinstance(value, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def build_spec(study: str, behaviors_md: str, owners_answer: object, needs_answer: object) -> dict:
    """Settle the owners and the dependencies from the two answers, join them with the list, compute the build
    order. Never fails on an answer: what it cannot use is set aside and written down."""
    owners, needs = settle_owners(behaviors_md, owners_answer), settle_needs(behaviors_md, needs_answer)
    behaviors, cases = _lines(behaviors_md, "B"), _lines(behaviors_md, "E")
    if not behaviors:
        raise ValueError("behaviors.md lists nothing the tool does")
    labels_of: dict[str, list[str]] = {}
    for label, text in _lines(study, "S").items():
        labels_of.setdefault(text, []).append(label)

    used: dict[tuple[str, str], int] = {}

    def came_from(text: str, role: str) -> str:
        labels = labels_of.get(text) or ["unknown"]
        seen = used.get((role, text), 0)
        used[(role, text)] = seen + 1
        return labels[min(seen, len(labels) - 1)]  # two identical sentences: the first use gets the first label

    owner = {row.get("edge"): row.get("behavior") for row in _dict_rows(owners, "owners")}
    owner = {case: (owner.get(case) if owner.get(case) in behaviors or owner.get(case) == "all" else "unknown") for case in cases}
    graph: dict[str, list[str]] = {label: [] for label in behaviors}
    for link in _dict_rows(needs, "links"):
        behavior, dep = link.get("behavior"), link.get("needs")
        if behavior in behaviors and dep in behaviors and behavior != dep and dep not in graph[behavior] and not _reaches(graph, dep, behavior):
            graph[behavior].append(dep)
    case_row = {case: {"id": case, "text": text, "source_line": came_from(text, "E")} for case, text in cases.items()}
    repairs = owners["repairs"] + needs["repairs"]
    return {
        "behaviors": [{"id": label, "contract": text, "source_line": came_from(text, "B"),
                       "edge_cases": [case_row[case] for case in cases if owner[case] == label],
                       "depends_on": graph[label]} for label, text in behaviors.items()],
        "general_edge_cases": [case_row[case] for case in cases if owner[case] == "all"],
        "unattached_edge_cases": [case_row[case] for case in cases if owner[case] == "unknown"],
        "disputed_dependencies": [{"behavior": row.get("behavior"), "needs": row.get("needs"), "why": row.get("why")}
                                  for row in _dict_rows(needs, "disputed")],
        "build_order": _order(graph),
        "repairs": repairs,
    }


def _rows(spec: object) -> list[dict]:
    return _dict_rows(spec, "behaviors")


def _is_cases(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(case, dict) and isinstance(case.get("id"), str) and case["id"]
                                           and isinstance(case.get("text"), str) and case["text"].strip()
                                           and isinstance(case.get("source_line"), str) for case in value)


def _same(left: object, right: object) -> bool:
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _same_text(left: str, right: str) -> bool:
    return _unix(left).rstrip("\n") == _unix(right).rstrip("\n")


def _counts(file: object) -> dict:
    """How many slots of a family held a question and how many were empty, as its collector wrote it."""
    number = lambda key: file.get(key) if isinstance(file, dict) and type(file.get(key)) is int else -1
    return {"asked": number("asked"), "empty_slots": number("empty_slots")}


def spec_gate(spec: object, study: str, behaviors_md: str, behavior_lines: object, edge_lines: object,
              owners_answer: object, needs_answer: object) -> dict:
    """The spec quest's gate. Two questions: does the spec hold together, and is every file of the quest what its
    script would write from the answers? Then it counts the answers and marks the ones worth a second look.
    A case without an owner and a disputed dependency are findings for the owner, not faults: they are counted.

    The slot rooms' own files are not read here (thirty-six of them; a script room takes sixteen files). Each
    collector records every slot's answer in its file, and this gate works each collected list out again from
    that record. The two collectors of the line answers read the same twelve files and must record the same."""
    rows, wrong = _rows(spec), []
    spec = spec if isinstance(spec, dict) else {}
    ids = [row.get("id") for row in rows]
    declared = spec.get("behaviors")
    if not isinstance(declared, list) or not declared or len(rows) != len(declared):
        wrong.append("the spec has no list of behaviors")
    if len(set(map(str, ids))) != len(ids) or any(not isinstance(i, str) or not i for i in ids):
        wrong.append("behavior ids are missing or repeated")
    if any(not isinstance(row.get("contract"), str) or not row["contract"].strip() for row in rows):
        wrong.append("a behavior has no contract")
    if any(not isinstance(row.get("source_line"), str) or not _is_cases(row.get("edge_cases")) for row in rows):
        wrong.append("a behavior lacks its source line or its list of cases")
    for key in ("general_edge_cases", "unattached_edge_cases"):
        if not _is_cases(spec.get(key)):
            wrong.append(f"the spec has no well-formed {key}")
    if not isinstance(spec.get("disputed_dependencies"), list) or not isinstance(spec.get("repairs"), list):
        wrong.append("the spec does not say what was disputed or repaired")
    general = spec.get("general_edge_cases") if _is_cases(spec.get("general_edge_cases")) else []
    loose = spec.get("unattached_edge_cases") if _is_cases(spec.get("unattached_edge_cases")) else []
    case_ids = [case["id"] for row in rows if _is_cases(row.get("edge_cases")) for case in row["edge_cases"]] + [case["id"] for case in general + loose]
    if len(set(case_ids)) != len(case_ids):
        wrong.append("a case is listed twice")
    graph = {str(row.get("id")): [str(dep) for dep in row.get("depends_on") or []] if isinstance(row.get("depends_on"), list) else ["?"]
             for row in rows}
    if any(dep not in graph for deps in graph.values() for dep in deps):
        wrong.append("a behavior depends on an id that is not in the spec")
    elif _order(graph) is None:
        wrong.append("the dependencies are circular")
    order = spec.get("build_order")
    if (not isinstance(order, list) or sorted(map(str, order)) != sorted(graph)
            or any(order.index(dep) > order.index(node) for node, deps in graph.items() for dep in deps if dep in order and node in order)):
        wrong.append("the build order does not list every behavior after the ones it depends on")

    # Is each file what its script writes from the answers? (A made-up or edited file does not pass.)
    study_lines = _lines(study, "S")
    things_md, cases_md = _lines(behaviors_md, "B"), _lines(behaviors_md, "E")
    kinds = _recorded(behavior_lines, list(study_lines)[:SLOTS], lambda kind: kind in KINDS)
    owner_said = _recorded(owners_answer, list(cases_md)[:SLOTS], lambda owner: isinstance(owner, str) and bool(owner))
    need_said = _recorded(needs_answer, list(things_md)[:SLOTS], lambda answer: isinstance(answer, dict) and _same(_need_answer(answer), answer))
    try:
        if not _same_text(behavior_list(study, behavior_lines, edge_lines), behaviors_md):
            wrong.append("the behavior list is not the picked lines of the study")
        if not _same(build_spec(study, behaviors_md, owners_answer, needs_answer), spec):
            wrong.append("the spec does not follow from the list and the two answers")
    except ValueError as error:
        wrong.append(f"a file of the quest cannot be rebuilt: {error}")
    if kinds is None or not _same(does_file(study, kinds), behavior_lines) or not _same(cases_file(study, kinds), edge_lines):
        wrong.append("the collected lines are not what the slot rooms answered")
    if owner_said is None or not _same(owners_file(behaviors_md, owner_said), owners_answer):
        wrong.append("the collected owners are not what the slot rooms answered")
    if need_said is None or not _same(needs_file(behaviors_md, need_said), needs_answer):
        wrong.append("the collected dependencies are not what the slot rooms answered")
    kinds, owner_said, need_said = kinds or {}, owner_said or {}, need_said or {}
    if any(row.get("contract") not in study_lines.values() for row in rows):
        wrong.append("a contract is not a line of the study")

    does, cases, both = _roles(study, behavior_lines, edge_lines)
    edges_said = edge_lines.get("answer") if isinstance(edge_lines, dict) else None
    needs_said = needs_answer.get("answer") if isinstance(needs_answer, dict) else None
    disputed = spec.get("disputed_dependencies") if isinstance(spec.get("disputed_dependencies"), list) else []
    marks = []
    if edges_said == "no":
        cue = [label for label, text in study_lines.items() if _LIMIT_WORDS.search(text)]
        if cue:
            marks.append(f"the cases question was answered no, yet {len(cue)} line(s) use words such as 'error' or 'empty': {', '.join(cue)}")
    cue = [label for label, text in things_md.items()
           if _REFERENCE_WORDS.search(text) and (need_said.get(label) or {}).get("answer") != "yes"]
    if cue:
        marks.append(f"{len(cue)} line(s) use words such as 'instead of' or 'same way', yet were not answered as building on another line: {', '.join(cue)}")
    if len(study_lines) >= 4 and len(set(does) | {label for label in both}) == len(study_lines):
        marks.append("every labelled line of the study was picked as a thing the tool does")
    if both:
        marks.append(f"picked as both a thing the tool does and a case: {', '.join(both)}")
    if loose:
        marks.append(f"{len(loose)} case(s) have no owner: {', '.join(case['id'] for case in loose)}")
    if disputed:
        marks.append(f"{len(disputed)} dependency answer(s) were set aside as disputed")
    repairs = spec.get("repairs") if isinstance(spec.get("repairs"), list) else []
    under_limits = [label for label in limit_labels(study) if kinds.get(label) in ("behavior", "other")]
    if under_limits:
        marks.append(f"under a limits heading in the notes, yet not answered as a case (listed as a case all the same): {', '.join(under_limits)}")
    method = [label for label in limit_labels(study, _METHOD_HEAD) if kinds.get(label) in DOES_KINDS]
    if method:
        marks.append(f"under a heading about how the notes were made, yet answered as a thing the tool does: {', '.join(method)}")
    line_slots = {key: value for key, value in _tally(study, kinds).items() if key != "answers"}
    return {"ok": not wrong, "wrong": wrong,
            "slots": {"lines": line_slots, "owners": _counts(owners_answer), "needs": _counts(needs_answer)},
            "behaviors": len(rows), "edge_cases": len(case_ids), "general_cases": len(general),
            "unattached": len(loose), "dependencies": sum(len(deps) for deps in graph.values()), "disputed": len(disputed),
            "repairs": len(repairs), "answers": {"cases": edges_said if edges_said in ("yes", "no") else "unknown",
                                                 "needs": needs_said if needs_said in ("yes", "no", "unknown") else "unknown"},
            "marks": marks}


def tryout_kit(spec: object, spec_check: object) -> str:
    """What the questions about the finished list are handed. Refuses to write one from a spec its gate turned down."""
    if not isinstance(spec_check, dict) or spec_check.get("ok") is not True:
        raise ValueError("spec-check.json does not say ok: the kit is not written from a spec that failed its gate")
    rows = _rows(spec)
    if not rows:
        raise ValueError("clean-room-spec.json has no behaviors")
    case_line = lambda case: f"    unusual case {case['id']}: {case['text']}"
    out = []
    for row in rows:
        out.append(f"{row['id']}: {row['contract']}")
        out += [case_line(case) for case in row.get("edge_cases") or [] if isinstance(case, dict)]
    for title, key in (("Holds for every line above:", "general_edge_cases"), ("No owner found:", "unattached_edge_cases")):
        cases = _dict_rows(spec, key)
        if cases:
            out += [title] + [case_line(case) for case in cases]
    return "\n".join(out) + "\n"


def _kit_things(kit: str) -> dict[str, str]:
    """The labelled lines of the kit (B1: ...). A case line is indented and has no label of its own at the start."""
    found = {}
    for raw in _unix(kit).split("\n"):
        match = _LABEL.match(raw)
        if match:
            found[match.group(1)] = match.group(2)
    return found


# ---- one thing the tool does, one question: can it be tried from what is written?

def try_slot(kit: str, number: int) -> str:
    things = _kit_things(kit)
    if number > len(things):
        return EMPTY_NO
    return f"Line: {list(things.values())[number - 1]}\n"


def testable_file(kit: str, said: dict) -> dict:
    lines = [label for label, answer in said.items() if answer == "yes"]
    return {"answer": "yes" if lines else "no", "lines": lines, "answers": said, "asked": len(said), "empty_slots": SLOTS - len(said)}


def _yes_no(answer: object) -> str:
    said = answer.get("answer") if isinstance(answer, dict) else None
    return said if said in ("yes", "no") else "unknown"


def collect_tried(kit: str, answers: list) -> dict:
    return testable_file(kit, {label: _yes_no(answer) for label, answer in zip(list(_kit_things(kit))[:SLOTS], answers)})


def checklist(spec: object, testable: object) -> str:
    rows = {row["id"]: row for row in _rows(spec) if isinstance(row.get("id"), str)}
    if not rows:
        raise ValueError("clean-room-spec.json has no behaviors")
    said = testable.get("answer") if isinstance(testable, dict) else None
    can = set(label for label in testable["lines"] if isinstance(label, str)) if said == "yes" and isinstance(testable.get("lines"), list) else set()
    given = spec.get("build_order") if isinstance(spec, dict) and isinstance(spec.get("build_order"), list) else []
    order = list(dict.fromkeys(label for label in given if label in rows))
    order += [label for label in rows if label not in order]  # an incomplete build order never drops a row
    out = io.StringIO()
    table = csv.writer(out, lineterminator="\n")
    table.writerow(CHECKLIST_HEAD)
    for label in order:
        tried = ("yes" if label in can else "no") if said in ("yes", "no") else "unknown"
        table.writerow([label, " ".join(str(rows[label].get("contract", "")).split()) or "unknown",
                        str(len(rows[label].get("edge_cases") or [])), tried, NOT_RUN])
    return out.getvalue()


def _strings(json_text: str) -> str:
    """Every key and string in a JSON file, as written before JSON escaped it. The raw text when it does not parse."""
    def walk(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, str):
                    yield f"{key}: {item}"  # a key and its value read as one assignment
                else:
                    yield str(key)
                    yield from walk(item)
        elif isinstance(value, list):
            for item in value:
                yield from walk(item)
    try:
        return "\n".join(walk(json.loads(json_text)))
    except ValueError:
        return json_text


def _cells(csv_text: str) -> str:
    try:
        return "\n".join(cell for row in csv.reader(io.StringIO(csv_text), strict=True) for cell in row)
    except csv.Error:
        return csv_text


def _pieces(line: str) -> list[str]:
    if len(line) <= COPY_PIECE:
        return [line]
    return [piece for piece in (line[n:n + COPY_PIECE] for n in range(len(line) - COPY_PIECE + 1)) if _CODE_CHAR.search(piece)] or [line]


def copy_check(brief: str, spec_text: str, checklist_text: str) -> dict:
    """Source of the studied tool must not turn up in what this level hands over: a whole line, or a piece of one
    (twenty characters with a code character in it). Counts and names only, never the text."""
    source = source_lines(brief)
    files = {"out/clean-room-spec.json": _squash(_strings(spec_text)), "out/parity-checklist.csv": _squash(_cells(checklist_text))}
    hits = {name: sum(1 for line in source if any(piece in text for piece in _pieces(line))) for name, text in files.items()}
    return {"source_lines_in_brief": len(source), "copied": sum(hits.values()), "where": [name for name, n in hits.items() if n],
            "checked": list(files)}


def leak_check(study: str, spec_text: str, checklist_text: str) -> dict:
    """Credential-shaped text in the numbered study (what every model room was handed), the spec and the checklist.
    Looks at the files as written and at their values as read (so JSON escaping or a "password" key hides nothing)."""
    texts = [study, spec_text, _strings(spec_text), checklist_text, _cells(checklist_text)]
    found = [name for name, pattern in _SECRETS if any(pattern.search(text) for text in texts)]
    return {"leaks": len(found), "kinds": found,  # kinds only: the matched text is never written out
            "checked": ["out/study.md", "out/clean-room-spec.json", "out/parity-checklist.csv"]}


def parity_gate(spec: object, checklist_text: str, copied: object, leaked: object, testable: object, kit: str) -> dict:
    """The check quest's gate: the checklist and the kit are what the scripts write from the spec and the answer,
    no row claims a result, and the two counts are zero and consistent."""
    ids, wrong = [row.get("id") for row in _rows(spec)], []
    try:
        table = [row for row in csv.reader(io.StringIO(checklist_text.strip()), strict=True) if row]
    except csv.Error:
        table = []
    body = table[1:] if table and table[0] == CHECKLIST_HEAD else []
    if not body:
        wrong.append("the checklist is not a table with the expected columns")
    elif sorted(row[0] for row in body) != sorted(map(str, ids)):
        wrong.append("the checklist does not have exactly one row for every behavior")
    claimed = sum(1 for row in body if len(row) != len(CHECKLIST_HEAD) or row[-1] != NOT_RUN)
    if claimed:
        wrong.append(f"{claimed} row claims a result; nothing was run here")
    try:
        if not _same_text(checklist(spec, testable), checklist_text):
            wrong.append("a row of the checklist does not follow from the spec and the can-be-tried answer")
        if not _same_text(tryout_kit(spec, {"ok": True}), kit):
            wrong.append("the tryout kit is not the spec's behaviors and cases")
    except (ValueError, KeyError, TypeError) as error:
        wrong.append(f"the checklist or the kit cannot be rebuilt from the spec: {error}")
    n_copied = copied.get("copied") if isinstance(copied, dict) and type(copied.get("copied")) is int else -1
    n_leaked = leaked.get("leaks") if isinstance(leaked, dict) and type(leaked.get("leaks")) is int else -1
    if n_copied != 0 or copied.get("where") != []:
        wrong.append("source of the studied tool turns up in the output, or the copy check's report does not agree with itself")
    if n_leaked != 0 or leaked.get("kinds") != []:
        wrong.append("credential-shaped text in the output, or the leak check's report does not agree with itself")
    tried_said = _recorded(testable, list(_kit_things(kit))[:SLOTS], lambda answer: answer in ("yes", "no", "unknown"))
    if tried_said is None or not _same(testable_file(kit, tried_said), testable):
        wrong.append("the collected can-be-tried lines are not what the slot rooms answered")
    tried_said = tried_said or {}
    said = testable.get("answer") if isinstance(testable, dict) else None
    tried = sum(1 for row in body if len(row) == len(CHECKLIST_HEAD) and row[3] == "yes")
    marks = []
    cue = [row.get("id") for row in _rows(spec) if isinstance(row.get("contract"), str) and _RESULT_WORDS.search(row["contract"])
           and tried_said.get(row.get("id")) != "yes"]
    if cue:
        marks.append(f"{len(cue)} line(s) use words such as 'prints', yet were not answered as can be tried: {', '.join(map(str, cue))}")
    if said == "yes" and len(body) >= 4 and tried == len(body):
        marks.append("every behavior was marked as can be tried")
    return {"ok": not wrong, "wrong": wrong, "behaviors": len(ids), "rows": len(body), "can_be_tried": tried,
            "comparisons_run": 0, "copied": n_copied, "leaks": n_leaked, "slots": _counts(testable),
            "answers": {"can_be_tried": said if said in ("yes", "no") else "unknown"}, "marks": marks}


# ---- second look, one word of the request, one question: does it name a command or feature to rebuild?

def request_words(task: str) -> list[str]:
    """The words of the request that could name something, in order, each once. A span in backticks is one word."""
    words, seen = [], set()
    for match in _WORD.finditer(" ".join(_unix(task).split())):
        word = " ".join(match.group(0).strip("`").split())
        key = word.casefold()
        if len(key) >= 2 and key not in _STOP and key not in seen:
            seen.add(key)
            words.append(word)
    return words


def _gate_passed(check: object, name: str) -> None:
    if not isinstance(check, dict) or check.get("ok") is not True:
        raise ValueError(f"{name} does not say ok: the second look is not started on a result its gate turned down")


def word_slot(task: str, parity_check: object, number: int) -> str:
    _gate_passed(parity_check, "parity-check.json")
    words = request_words(task)
    if number > len(words):
        return EMPTY_NO
    return f"Request: {' '.join(_unix(task).split())}\nWord: {words[number - 1]}\n"


def _covering(kit: str, word: str) -> list[str]:
    """Labels of the kit's lines (things and cases) that use the word. Matching words is a script's job: whole
    words, any letter case, with or without a plural s."""
    stem = word.casefold()
    stem = stem[:-1] if len(stem) > 3 and stem.endswith("s") and not stem.endswith("ss") else stem
    pattern = re.compile(r"(?<![a-z0-9])" + re.escape(stem) + r"(?:s|es)?(?![a-z0-9])")
    found = []
    for raw in _unix(kit).split("\n"):
        line, case = _LABEL.match(raw), _CASE_LINE.match(raw)
        label, text = (line.group(1), line.group(2)) if line else (case.group(1), case.group(2)) if case else (None, "")
        if label and pattern.search(text.casefold()):
            found.append(label)
    return found


def missing_file(task: str, kit: str, said: dict) -> dict:
    words = request_words(task)
    named = [word for word, answer in said.items() if answer == "yes"]
    covered = {word: _covering(kit, word) for word in named}
    not_covered = [word for word in named if not covered[word]]
    return {"missing": "yes" if not_covered else "no", "named": named, "not_covered": not_covered, "covered_by": covered,
            "answers": said, "asked": len(said), "empty_slots": SLOTS - len(said), "not_asked": words[SLOTS:]}


def collect_missing(task: str, kit: str, answers: list) -> dict:
    return missing_file(task, kit, {word: _yes_no(answer) for word, answer in zip(request_words(task)[:SLOTS], answers)})


# ---- second look, one filed case, one question: does it belong where it is filed?

def filed_cases(kit: str) -> tuple[list[tuple[str, str, str]], list[str]]:
    """((case id, its text, where it is filed) in the order of the kit, ids of the cases with no owner)."""
    filed, loose, where = [], [], None
    for raw in _unix(kit).split("\n"):
        line, case = _LABEL.match(raw), _CASE_LINE.match(raw)
        if line:
            where = line.group(2)
        elif raw.strip() == "Holds for every line above:":
            where = ALL_FILED
        elif raw.strip() == "No owner found:":
            where = None
        elif case and where is None:
            loose.append(case.group(1))
        elif case:
            filed.append((case.group(1), case.group(2), where))
    return filed, loose


def filed_slot(kit: str, parity_check: object, number: int) -> str:
    _gate_passed(parity_check, "parity-check.json")
    filed = filed_cases(kit)[0]
    if number > len(filed):
        return EMPTY_YES
    _, text, where = filed[number - 1]
    return f"Unusual case: {text}\nFiled under: {where}\n"


def misplaced_file(kit: str, said: dict) -> dict:
    cases = [case for case, answer in said.items() if answer == "no"]
    return {"misplaced": "yes" if cases else "no", "cases": cases, "answers": said, "asked": len(said), "empty_slots": SLOTS - len(said),
            "not_filed": filed_cases(kit)[1]}


def collect_misplaced(kit: str, answers: list) -> dict:
    filed = [case for case, _, _ in filed_cases(kit)[0]][:SLOTS]
    return misplaced_file(kit, {case: _yes_no(answer) for case, answer in zip(filed, answers)})


def _look(answer: object, key: str, list_keys: tuple) -> dict:
    said = answer.get(key) if isinstance(answer, dict) else None
    strings = lambda name: [item for item in answer[name] if isinstance(item, str)][:POINT_MAX] if isinstance(answer, dict) and isinstance(answer.get(name), list) else []
    return {"answer": said if said in ("yes", "no") else "unknown", **{name: strings(name) for name in list_keys}, "slots": _counts(answer)}


def _found(cues: tuple, text: str) -> list[str]:
    return [choice for choice, pattern in cues if re.search(pattern, text, re.I)]


def intake(task: str, brief: str) -> dict:
    """The old pack's intake choices, read by a script instead of asked of a model: the kind of target (from the
    request and the title line of the notes) and the stack to build in (from the request only). A choice is
    reported when exactly one is found; none, or more than one, is "unknown". Nothing in the level depends on it."""
    title = next((line for line in _unix(brief).split("\n") if line.strip()), "")
    kinds, stacks = _found(_KIND_CUES, task + "\n" + title), _found(_STACK_CUES, task)
    return {"target_kind": kinds[0] if len(kinds) == 1 else "unknown", "target_stack": stacks[0] if len(stacks) == 1 else "unknown",
            "visual_parity_opt_in": "off-no-screenshots",  # no room of this level can take a screenshot
            "found": {"target_kind": kinds, "target_stack": stacks}}


def receipt(study_check: object, spec_check: object, parity_check: object, spec: object,
            missing: object, wrong_owner: object, asked_for: object = None) -> dict:
    """The level's gate. Reads the three quest gates and reports the second look without acting on it.

    ready means: every quest gate passed, their counts agree with the spec, and nothing is left for the owner to
    settle (no case without an owner, no disputed dependency). The second look's marks never change it."""
    gates = {"study": study_check, "spec": spec_check, "check": parity_check}
    passed = {name: isinstance(gate, dict) and gate.get("ok") is True and gate.get("wrong") == [] for name, gate in gates.items()}
    count = lambda source, key: source.get(key) if isinstance(source, dict) and type(source.get(key)) is int else -1
    marks = lambda source: [mark for mark in source.get("marks", []) if isinstance(mark, str)] if isinstance(source, dict) and isinstance(source.get("marks"), list) else []
    behaviors = len(_rows(spec))
    agree = behaviors > 0 and behaviors == count(spec_check, "behaviors") == count(parity_check, "behaviors") == count(parity_check, "rows")
    open_findings = []
    if not all(passed.values()):
        open_findings.append("a quest gate did not pass: " + ", ".join(name for name, ok in passed.items() if not ok))
    if not agree:
        open_findings.append("the gates' counts do not agree with the spec")
    not_asked = [label for label in study_check.get("not_asked", []) if isinstance(label, str)] if isinstance(study_check, dict) and isinstance(study_check.get("not_asked"), list) else []
    if not_asked:
        open_findings.append(f"{len(not_asked)} line(s) of the study were never asked about (no slot left): {', '.join(not_asked[:POINT_MAX])}")
    if count(spec_check, "unattached") > 0:
        open_findings.append(f"{count(spec_check, 'unattached')} case(s) have no owner")
    if count(spec_check, "disputed") > 0:
        open_findings.append(f"{count(spec_check, 'disputed')} dependency answer(s) are disputed")
    return {"behaviors": behaviors, "edge_cases": max(count(spec_check, "edge_cases"), 0), "dependencies": max(count(spec_check, "dependencies"), 0),
            "repairs_made_by_script": max(count(spec_check, "repairs"), 0),
            "can_be_tried_from_the_study": max(count(parity_check, "can_be_tried"), 0),
            "source_lines_withheld": max(count(study_check, "source_lines_withheld"), 0),
            "slots": {**(spec_check.get("slots") if isinstance(spec_check, dict) and isinstance(spec_check.get("slots"), dict) else {}),
                      "can_be_tried": parity_check.get("slots") if isinstance(parity_check, dict) and isinstance(parity_check.get("slots"), dict) else {}},
            "quest_gates": passed, "open_findings": open_findings, "marks_from_the_gates": marks(spec_check) + marks(parity_check),
            "second_look": {"the_request_names_something_the_list_leaves_out": _look(missing, "missing", ("named", "not_covered", "not_asked")),
                            "a_case_sits_under_the_wrong_line": _look(wrong_owner, "misplaced", ("cases",))},
            "asked_for": {key: asked_for.get(key) if isinstance(asked_for, dict) and isinstance(asked_for.get(key), str) else "unknown"
                          for key in ("target_kind", "target_stack", "visual_parity_opt_in")},
            "comparisons_run": 0, "parity_verified": False, "built": False, "pushed_to_main": False,
            "ready": not open_findings}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station, outputs = contract.get("station_id"), contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each craft step writes one file")

    def text(path: str) -> str:
        return (incoming / path).read_text(encoding="utf-8")

    def data(path: str) -> object:
        return json.loads(text(path))

    def dump(value: object) -> str:
        return json.dumps(value, indent=1) + "\n"

    def answers(stem: str) -> list:
        return [data(f"out/{stem}-{n:02d}.json") for n in range(1, SLOTS + 1)]

    def kinds() -> list:
        return answers("kind")

    cut = re.fullmatch(r"craft-(slot|case-slot|thing-slot|try-slot|word-slot|filed-slot)-(\d\d)", station) if isinstance(station, str) else None
    number = int(cut.group(2)) if cut and 1 <= int(cut.group(2)) <= SLOTS else 0
    if station == "craft-number-study":
        wrote = number_study(text("in/study-brief.md"))
    elif station == "craft-study-gate":
        wrote = dump(study_gate(text("in/study-brief.md"), text("out/study.md")))
    elif number and cut.group(1) == "slot":
        wrote = slot(text("out/study.md"), data("out/study-check.json"), number)
    elif number and cut.group(1) == "case-slot":
        wrote = case_slot(text("out/behaviors.md"), number)
    elif number and cut.group(1) == "thing-slot":
        wrote = thing_slot(text("out/behaviors.md"), number)
    elif number and cut.group(1) == "try-slot":
        wrote = try_slot(text("out/test-kit.md"), number)
    elif number and cut.group(1) == "word-slot":
        wrote = word_slot(text("in/task.txt"), data("out/parity-check.json"), number)
    elif number and cut.group(1) == "filed-slot":
        wrote = filed_slot(text("out/test-kit.md"), data("out/parity-check.json"), number)
    elif station == "craft-collect-does":
        wrote = dump(collect_does(text("out/study.md"), kinds()))
    elif station == "craft-collect-cases":
        wrote = dump(collect_cases(text("out/study.md"), kinds()))
    elif station == "craft-collect-owners":
        wrote = dump(collect_owners(text("out/behaviors.md"), answers("owner")))
    elif station == "craft-collect-needs":
        wrote = dump(collect_needs(text("out/behaviors.md"), answers("need")))
    elif station == "craft-collect-tried":
        wrote = dump(collect_tried(text("out/test-kit.md"), answers("tried")))
    elif station == "craft-collect-missing":
        wrote = dump(collect_missing(text("in/task.txt"), text("out/test-kit.md"), answers("named")))
    elif station == "craft-collect-misplaced":
        wrote = dump(collect_misplaced(text("out/test-kit.md"), answers("belongs")))
    elif station == "craft-behavior-list":
        wrote = behavior_list(text("out/study.md"), data("out/behavior-lines.json"), data("out/edge-lines.json"))
    elif station == "craft-build-spec":
        wrote = dump(build_spec(text("out/study.md"), text("out/behaviors.md"), data("out/edge-owners.json"), data("out/needs.json")))
    elif station == "craft-spec-gate":
        wrote = dump(spec_gate(data("out/clean-room-spec.json"), text("out/study.md"), text("out/behaviors.md"),
                               data("out/behavior-lines.json"), data("out/edge-lines.json"), data("out/edge-owners.json"),
                               data("out/needs.json")))
    elif station == "craft-test-kit":
        wrote = tryout_kit(data("out/clean-room-spec.json"), data("out/spec-check.json"))
    elif station == "craft-checklist":
        wrote = checklist(data("out/clean-room-spec.json"), data("out/testable.json"))
    elif station == "craft-copy-check":
        wrote = dump(copy_check(text("in/study-brief.md"), text("out/clean-room-spec.json"), text("out/parity-checklist.csv")))
    elif station == "craft-leak-check":
        wrote = dump(leak_check(text("out/study.md"), text("out/clean-room-spec.json"), text("out/parity-checklist.csv")))
    elif station == "craft-parity-gate":
        wrote = dump(parity_gate(data("out/clean-room-spec.json"), text("out/parity-checklist.csv"), data("out/copy-check.json"),
                                 data("out/leak-check.json"), data("out/testable.json"), text("out/test-kit.md")))
    elif station == "craft-receipt":
        wrote = dump(receipt(data("out/study-check.json"), data("out/spec-check.json"), data("out/parity-check.json"),
                             data("out/clean-room-spec.json"), data("out/spot-missing.json"), data("out/spot-owner.json"),
                             data("out/intake.json")))
    elif station == "craft-intake":
        wrote = dump(intake(text("in/task.txt"), text("in/study-brief.md")))
    else:
        raise ValueError("Station contract mismatch")
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(wrote, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
