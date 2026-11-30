"""Offline deterministic steps of the Archify level. One file, every script room of the level; no model.

Why these are scripts (owner, 2026-11-28: "script first"; "a room points at stored text, it does not retype it";
"the gates should only be testing for the premise of the question that part is answering"; "i don't want to fail
work a simple script can fix"; 2026-11-29: "No room should have a checklist. Each item on a checklist should be
a room."):

  archify-label-lines      cuts the description into sentences and labels each one (D1, D2, ...)
  archify-lines-gate       quest gate: the labelled sentences are the words of the brief, in order, nothing else
  archify-candidates       lists every thing the description names (its noun phrases), one labelled line each
                           (C1, C2, ...), with the sentences that name it
  archify-cand-slot-NN     one thing, alone, for one room (NN = 01..24); an empty slot answers itself (EMPTY-SLOT)
  archify-collect-cands-N  reads twelve one-thing answers (N = 1, 2: a script room reads at most 16 files)
  archify-join-parts       joins the two halves into the one file the old "which things are parts" room wrote
  archify-part-names       cleans the names: drops "the", finds each one in the description, removes repeats,
                           drops a name the description does not contain (and says so)
  archify-parts-gate       quest gate: two or more different parts, every one found in a labelled line
  archify-part-list        the parts labelled P1.., with the description as context
  archify-outside-slot-NN  one part, alone, with the sentences that name it (NN = 01..15)
  archify-collect-outside  reads the fifteen one-part answers and writes the file the old "outside" room wrote
  archify-pair-candidates  every pair of parts that share a sentence, one labelled line per pair (E1, E2, ...),
                           each with only its own sentences
  archify-pair-slot-NN     one pair, alone, for one room (NN = 01..15)
  archify-collect-pairs    reads the fifteen one-pair answers and writes the one file the old pick-many room wrote
  archify-links-gate       quest gate: the kits are what the scripts write, the two collected files hold
                           together, the outside answer fits the parts; counts the answers
  archify-assemble-spec    builds the typed diagram spec the existing archify-render room reads
  archify-spec-gate        the spec is these parts and only arrows between parts that share a sentence
  archify-page-gate        quest gate of Build: every card, label and link of the page is the spec's
  archify-outline          the diagram as plain lines, connections labelled K1.., for the second look
  archify-arrow-slot-NN    one arrow of the diagram, alone, with the sentences that name both parts (NN = 01..15)
  archify-collect-arrows   reads the fifteen one-arrow answers and writes the second look's "not stated" mark
  archify-sentence-slot-NN one sentence, alone, beside the names of the diagram's boxes (NN = 01..15)
  archify-collect-sentences reads the fifteen one-sentence answers and writes the second look's "missing" mark
  archify-receipt         the level's gate: reads every quest gate, reports the second look's marks without
                           acting on them; "ready" is computed; auto_publish is always false

archify-render (the old pack's renderer) is not in this file and is used exactly as registered.
"""

from __future__ import annotations

import json
import re
from html import escape
from pathlib import Path

DIAGRAM_TYPES = ("architecture", "workflow", "sequence", "dataflow", "lifecycle")
THEMES = ("dark", "light", "auto")
GROUPS = ("Outside", "System", "unknown")
MAX_NODES, MAX_EDGES_PER_NODE, MAX_TEXT = 32, 24, 160  # the limits of the existing archify-render room
# How many one-item rooms the level has. A description this level can honestly take is about fifteen sentences
# (the second look has one room per sentence). The sample runs at one part, one pair and about 1.6 named things
# per sentence, so: 15 sentences, 15 parts, 15 pairs, 15 arrows, 24 things. More than that is reported, not hidden.
SLOTS = 15                                             # one-pair rooms
CAND_SLOTS, CAND_HALF = 24, 12                         # one-thing rooms, collected in two halves
PART_SLOTS = ARROW_SLOTS = SENTENCE_SLOTS = 15
SAYS = ("first", "second", "both", "neither", "unknown")
YES_NO = ("yes", "no", "unknown")
EMPTY_SLOT = "EMPTY-SLOT"
EMPTY_ANSWER = '{"says": "neither"}'
EMPTY_BOX, EMPTY_OUTSIDE, EMPTY_STATED, EMPTY_MISSING = '{"box": "no"}', '{"outside": "no"}', '{"stated": "yes"}', '{"missing": "no"}'
_D_LABEL = re.compile(r"^(D\d{1,4}):\s*(.*)$")
_C_LINE = re.compile(r"^(C\d{1,4}): (.+)$")
_P_LINE = re.compile(r"^(P\d{1,4}): (.+)$")
_E_LINE = re.compile(r"^(E\d{1,4}): (.+?) / (.+)$")
_K_LINE = re.compile(r"^(K\d{1,4}): (.+)$")
_ARTICLE = re.compile(r"^(?:the|a|an)\s+", re.I)
_BULLET = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
_ABBREVIATIONS = {"dr", "mr", "mrs", "ms", "prof", "st", "vs", "etc", "e.g", "i.e", "inc", "ltd", "fig", "approx"}
PAIRS_HEAD = "Each line with a label names two parts. The indented lines under it are the only sentences that name both."
CANDS_HEAD = "Each line with a label is one thing the description names. The indented lines under it are the sentences that name it."

# Plain word lists for cutting a sentence into the things it names. No grammar library: a named thing is what is
# left between these words. The verb list is only used to find where a subject ends ("the card reader SENDS ...").
_DETERMINERS = frozenset("a an the each every this these those its their his her our your my some any all both no another "
                         "one two three four five six seven eight nine ten several many few".split())
_AUXILIARIES = frozenset("is are was were be been being am has have had does do did can could will would shall should may "
                         "might must gets get got".split())
_PREPOSITIONS = frozenset("to on in into onto by of from with for at beside besides near next under over through via between "
                          "behind above below after before about across against along around inside outside within without "
                          "until upon toward towards as per off out up down back".split())
_CLAUSE_WORDS = frozenset("and or but then so when while if because which who whom whose that whether where than once "
                          "it they he she we you i them him us itself".split())
_FILLERS = frozenset("also not only again there here always never often sometimes now later first finally immediately "
                     "automatically directly night day hour minute week month year morning evening time nightly daily hourly "
                     "weekly monthly yearly end start".split())
_VERBS = frozenset("""send tap record copy print read write store keep save load call ask answer return show display check use
    receive forward pass push pull fetch query update log notify tell give take hand scan open close run stand sit wait
    listen talk speak connect link feed post publish sync hold move upload download process handle create make build
    delete remove add issue look find search request respond reply emit trigger queue deliver route relay sign verify
    validate approve reject pay charge bill report watch monitor serve host share grant sort pick enter type press swipe
    insert collect put place lend borrow register email message alert warn poll cache encrypt lock unlock own manage
    track count compare match convert render draw generate compute calculate schedule set reset turn switch plug live
    belong depend rely work go come arrive leave stay need want let help try""".split())
_TOKEN = re.compile(r"\d+(?:\.\d+)+|[^\W_][\w'’-]*|[^\w\s]")


# ---------------------------------------------------------------- quest 1: know the description

def _split_sentences(line: str) -> list[str]:
    """Cut after . ! ? when more text follows, whatever its letter case; not after an abbreviation such as Dr."""
    pieces, start = [], 0
    for stop in re.finditer(r"[.!?]+(?=\s+\S)", line):
        before = re.search(r"[\w.]+$", line[start:stop.start()])
        if stop.group(0) == "." and before and before.group(0).casefold() in _ABBREVIATIONS:
            continue
        pieces.append(line[start:stop.end()])
        start = stop.end()
    pieces.append(line[start:])
    return [" ".join(piece.split()) for piece in pieces if piece.strip()]


def label_lines(brief: str) -> str:
    """One labelled line per sentence or bullet. A heading is kept as context, without a label."""
    out, count = [], 0
    for raw in brief.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            out.append(line)
            continue
        for piece in _split_sentences(_BULLET.sub("", line)):
            count += 1
            out.append(f"D{count}: {piece}")
    if not count:
        raise ValueError("diagram-brief.md has no sentences to label")
    return "\n".join(out) + "\n"


def _sentences(lines: str) -> list[tuple[str, str]]:
    found = []
    for raw in lines.split("\n"):
        match = _D_LABEL.match(raw.strip())
        if match:
            found.append((match.group(1), match.group(2)))
    return found


def lines_gate(brief: str, lines: str) -> dict:
    """The quest gate of "know the description". It does not call label_lines: it compares words with the brief."""
    wrong, rows, headings = [], [], 0
    for raw in lines.split("\n"):
        line = raw.strip()
        if not line:
            continue
        match = _D_LABEL.match(line)
        if match:
            rows.append((match.group(1), match.group(2)))
        elif line.startswith("#"):
            headings += 1
        else:
            wrong.append("a line is neither a labelled sentence nor a heading: " + line[:60])
    if [label for label, _text in rows] != [f"D{number}" for number in range(1, len(rows) + 1)]:
        wrong.append("the labels are not D1, D2, D3, ... in order")
    source = []
    for raw in brief.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if line and not line.startswith("#"):
            source.extend(_BULLET.sub("", line).split())
    copied = [word for _label, text in rows for word in text.split()]
    if copied != source:
        at = next((index for index, pair in enumerate(zip(copied, source)) if pair[0] != pair[1]), min(len(copied), len(source)))
        wrong.append("the labelled sentences are not the words of the brief, in order; first difference at word "
                     f"{at + 1}: " + " ".join(copied[at:at + 4])[:60])
    if not rows:
        wrong.append("no labelled sentence")
    return {"ok": not wrong, "wrong": wrong[:8], "sentences": len(rows), "headings": headings, "words": len(source)}


# ---------------------------------------------------------------- quest 2: parts

def _is_verb_form(word: str) -> bool:
    """A third-person or past form of a verb on the list: sends, copies, stored, tapped."""
    low = word.casefold()
    stems = [low[:-1]] if low.endswith("s") else []
    if low.endswith(("ies", "ied")):
        stems.append(low[:-3] + "y")
    if low.endswith(("es", "ed")):
        stems.extend((low[:-2], low[:-1]))
    if low.endswith("ed") and len(low) > 4 and low[-3] == low[-4]:
        stems.append(low[:-3])
    return any(stem in _VERBS for stem in stems)


def _named_things(sentence: str) -> list[str]:
    """The things a sentence names, in its own words and order: what is left between "the", "to", "is", "and" and
    the like. Where a subject runs into its verb ("the card reader sends the ..."), the verb is cut off. It offers
    too much rather than too little (a room answers yes or no for each); it never invents a word."""
    tokens = _TOKEN.findall(sentence)
    kinds = []
    for token in tokens:
        low = token.casefold()
        kinds.append("det" if low in _DETERMINERS else "aux" if low in _AUXILIARIES else "clause" if low in _CLAUSE_WORDS
                     else "stop" if low in _PREPOSITIONS or not re.match(r"\w", token) else "word")
    things, index, before, clause_first = [], 0, "start", True
    while index < len(tokens):
        if kinds[index] != "word":
            if kinds[index] == "clause" or tokens[index] in ",;:(":
                clause_first = True
            before, index = kinds[index], index + 1
            continue
        end = index
        while end < len(tokens) and kinds[end] == "word":
            end += 1
        run, after = tokens[index:end], kinds[end] if end < len(tokens) else "end"
        if before == "aux":                                   # "is copied", "is valid": what follows is not a thing
            pieces = []
        elif not clause_first and len(run) < 3:               # "user requests": two words after the subject stay whole
            pieces = [run]
        elif clause_first and after == "det" and len(run) >= 2:   # "card reader sends | the ...": the last word is the verb
            pieces = [run[:-1]]
        elif clause_first and after == "det" and before != "det":  # "and prints | a slip": a bare verb
            pieces = []
        else:                                                 # "event log stores entries": cut at the first verb form
            cut = next((at for at in range(0 if before == "clause" else 1, len(run)) if _is_verb_form(run[at])), None)
            pieces = [run] if cut is None else [run[:cut], run[cut + 1:]]
        for piece in pieces:
            while piece and piece[0].casefold() in _FILLERS:
                piece = piece[1:]
            while piece and piece[-1].casefold() in _FILLERS:
                piece = piece[:-1]
            text = " ".join(piece)
            if re.search(r"[^\W\d_]", text) and len(text) <= MAX_TEXT:
                things.append(text)
        before, index, clause_first = "word", end, False
    return things


def candidates(lines: str) -> str:
    """Every thing the description names, once, as a labelled line, with the sentences that name it under it."""
    found: dict[str, tuple[str, list[str]]] = {}
    for _label, sentence in _sentences(lines):
        for thing in _named_things(sentence):
            row = found.setdefault(thing.casefold(), (thing, []))
            if sentence not in row[1]:
                row[1].append(sentence)
    if not found:
        raise ValueError("a script found nothing the description names")
    out = [CANDS_HEAD, ""]
    for number, (name, sentences) in enumerate(found.values(), 1):
        out.append(f"C{number}: {name}")
        out.extend("  - " + sentence for sentence in sentences)
        out.append("")
    return "\n".join(out)


def _labelled_rows(text: str, line: re.Pattern) -> list[tuple[str, str, list[str]]]:
    rows: list[tuple[str, str, list[str]]] = []
    for raw in text.split("\n"):
        match = line.match(raw)
        if match:
            rows.append((match.group(1), match.group(2).strip(), []))
        elif raw.startswith("  - ") and rows:
            rows[-1][2].append(raw[4:])
    return rows


def _alone(what: str, name: str, told_as: str, sentences: list[str]) -> str:
    return f"{what}: {name}\n\n{told_as}:\n" + "\n".join("- " + sentence for sentence in sentences or ["(none)"]) + "\n"


def _empty(answer: str) -> str:
    """A slot with nothing in it answers itself: the engine writes the rest of the file as that room's answer."""
    return f"{EMPTY_SLOT}\n{answer}\n"


def cand_slot(cands_text: str, slot: int) -> str:
    """One named thing, alone, with the sentences that name it. Nothing about any other thing."""
    rows = _labelled_rows(cands_text, _C_LINE)
    if not 1 <= slot <= CAND_SLOTS:
        raise ValueError("no such slot")
    if slot > len(rows):
        return _empty(EMPTY_BOX)
    _label, name, sentences = rows[slot - 1]
    return _alone("Thing", name, "The sentences that name it", sentences)


def _collect(labels: list[str], answers: list, key: str, allowed: tuple, empty: str, first: int = 0) -> tuple[dict, list]:
    """What each one-item room said, by the label of its item. Copies; decides nothing. An answer in a slot that
    had no item is not used; if it is not the empty-slot answer its slot number is listed."""
    says, off = {}, []
    for position, answer in enumerate(answers):
        said = answer.get(key) if isinstance(answer, dict) else None
        if position < len(labels):
            if said not in allowed:
                raise ValueError(f"the answer about {labels[position]} is not one of: " + ", ".join(allowed))
            says[labels[position]] = said
        elif answer != json.loads(empty):
            off.append(first + position + 1)
    return says, off


def _tally(says: dict, allowed: tuple) -> dict:
    return {word: sum(1 for said in says.values() if said == word) for word in allowed}


def collect_cands(cands_text: str, answers: list, half: int) -> dict:
    """Twelve one-thing answers (slots 1 to 12, or 13 to 24), by label."""
    if half not in (1, 2) or len(answers) != CAND_HALF:
        raise ValueError(f"a candidate collector reads exactly {CAND_HALF} answers")
    first = (half - 1) * CAND_HALF
    labels = [row[0] for row in _labelled_rows(cands_text, _C_LINE)][first:first + CAND_HALF]
    says, off = _collect(labels, answers, "box", YES_NO, EMPTY_BOX, first)
    return {"half": half, "says": says, "off_slots": off}


def join_parts(cands_text: str, one: object, two: object) -> dict:
    """The file the old "which things are parts" room wrote: the names answered yes, in the description's order."""
    rows = _labelled_rows(cands_text, _C_LINE)
    says, off = {}, []
    for half in (one, two):
        if not isinstance(half, dict) or not isinstance(half.get("says"), dict) or not isinstance(half.get("off_slots"), list):
            raise ValueError("a half of the one-thing answers is missing")
        says.update(half["says"])
        off.extend(half["off_slots"])
    if list(says) != [row[0] for row in rows[:CAND_SLOTS]] or any(said not in YES_NO for said in says.values()):
        raise ValueError("the one-thing answers are not one answer per listed thing, in order")
    return {"parts": [name for label, name, _told in rows[:CAND_SLOTS] if says[label] == "yes"], "says": says,
            "unsure": [name for label, name, _told in rows[:CAND_SLOTS] if says[label] == "unknown"],
            "asked": len(says), "empty_slots": CAND_SLOTS - len(says), "not_asked": [name for _label, name, _told in rows[CAND_SLOTS:]],
            "counts": _tally(says, YES_NO), "off_slots": off}


def _pattern(name: str, plural: bool = True) -> re.Pattern:
    words = [re.escape(word) for word in name.split()]
    return re.compile(r"(?<!\w)(" + r"\s+".join(words) + r")" + (r"(?:s|es)?" if plural else "") + r"(?!\w)", re.I)


def _find_name(name: str, sentences: list[str]) -> tuple[str | None, str]:
    """The description's own wording of a name, or None and the reason. A one-word name must be there as that
    exact word: "read" is not found in "reads". A longer name may be there as a plain plural ("card readers")."""
    for plural in (False, True):
        if plural and " " not in name:
            break
        for sentence in sentences:
            found = _pattern(name, plural).search(sentence)
            if found:
                return " ".join(found.group(1).split()), ""
    if any(_pattern(name, True).search(sentence) for sentence in sentences):
        return None, "only found inside a longer word"
    return None, "not in the description"


def part_names(lines: str, answer: object) -> dict:
    """Clean the names: a script can drop "the", fix letter case and remove a repeat, so none of that fails the work.
    A name the description does not contain is dropped and listed; it is never kept on trust."""
    given = answer.get("parts") if isinstance(answer, dict) else None
    if not isinstance(given, list):
        raise ValueError('parts-answer.json needs one key "parts" holding a list')
    sentences = [sentence for _label, sentence in _sentences(lines)]
    kept, dropped, seen = [], [], set()
    for item in given:
        if not isinstance(item, str) or not item.strip():
            dropped.append({"name": str(item)[:80], "why": "not a name"})
            continue
        name = _ARTICLE.sub("", " ".join(item.split()).strip(" .,;:\"'"))
        if (not name or len(name) > MAX_TEXT or "->" in name or " / " in name or any(ord(char) < 32 for char in name)
                or not re.search(r"\w", name)):
            dropped.append({"name": item[:80], "why": "not usable as a label"})
            continue
        found, why = _find_name(name, sentences)
        if found is None:
            dropped.append({"name": name, "why": why})
            continue
        key = found.casefold()
        singular = key[:-1] if key.endswith("s") else key
        if key in seen or singular in seen or key + "s" in seen:
            dropped.append({"name": found, "why": "named twice"})
            continue
        seen.add(key)
        # a first word that is all lower case gets a capital; "iPad" and "API" are left as the description has them
        kept.append({"name": found[0].upper() + found[1:] if found.split()[0].islower() else found})
    return {"parts": kept, "dropped": dropped}


def _names(parts: object) -> list[str]:
    rows = parts.get("parts") if isinstance(parts, dict) else None
    if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("name"), str) for row in rows):
        raise ValueError("part-names.json needs parts, each with a name")
    return [row["name"] for row in rows]


def parts_gate(lines: str, parts: object, lines_check: object = None, picked: object = None) -> dict:
    """The Parts quest's gate: is this a list of parts of this description? Says what is wrong; decides nothing else.
    With the collected one-thing answers it also checks the names are those answers, cleaned, and counts them."""
    names = _names(parts)
    sentences = _sentences(lines)
    dropped = parts.get("dropped") if isinstance(parts.get("dropped"), list) else []
    # a repeat is a repair, not a loss: only names that were not parts of this description count against the answer
    lost = [row for row in dropped if not (isinstance(row, dict) and row.get("why") == "named twice")]
    wrong, findings, to_check, counted = [], [], [], {}
    if picked is not None:
        try:
            if part_names(lines, picked) != parts:
                wrong.append("part-names.json is not the cleaned names of the one-thing answers")
        except ValueError as error:
            wrong.append(str(error))
        if isinstance(picked, dict):
            not_asked = picked.get("not_asked") if isinstance(picked.get("not_asked"), list) else []
            unsure = picked.get("unsure") if isinstance(picked.get("unsure"), list) else []
            if not_asked:
                findings.append(f"the level has {CAND_SLOTS} one-thing rooms and the description names more things; not asked: "
                                + ", ".join(map(str, not_asked[:12])))
            to_check.extend(f"{name}: the room could not tell whether it is a box; it was left out" for name in unsure[:12])
            to_check.extend(f"slot {slot} had no thing but its answer was not the empty-slot answer"
                            for slot in (picked.get("off_slots") if isinstance(picked.get("off_slots"), list) else []))
            counted = {"candidates": picked.get("asked", 0) + len(not_asked), "asked": picked.get("asked"),
                       "empty_slots": picked.get("empty_slots"), "not_asked": not_asked, "said": picked.get("counts")}
    if lines_check is not None and not (isinstance(lines_check, dict) and lines_check.get("ok") is True):
        wrong.append("the gate of the labelled description did not clear")
    if not 2 <= len(names) <= MAX_NODES:
        wrong.append(f"a diagram needs 2 to {MAX_NODES} parts; there are {len(names)}")
    if len({name.casefold() for name in names}) != len(names):
        wrong.append("a part is listed twice")
    nowhere = [name for name in names if not any(_pattern(name).search(sentence) for _label, sentence in sentences)]
    if nowhere:
        wrong.append("not found in any labelled line: " + ", ".join(nowhere[:5]))
    if len(lost) > len(names):
        wrong.append("more names were dropped as not in the description than were kept")
    return {"ok": not wrong, "wrong": wrong, "findings": findings, "to_check": to_check, "parts": len(names), "dropped": len(lost),
            "repeats_removed": len(dropped) - len(lost), "sentences": len(sentences), **counted}


# ---------------------------------------------------------------- quest 3: connections

def part_list(lines: str, parts: object) -> str:
    """The description as context (no labels), then the parts as the only lines a room can point at."""
    names = _names(parts)
    context = "\n".join("- " + sentence for _label, sentence in _sentences(lines))
    listed = "\n".join(f"P{number}: {name}" for number, name in enumerate(names, 1))
    return f"Description (context; these lines have no label):\n{context}\n\nParts (point at these):\n{listed}\n"


def _part_rows(parts_md: str) -> tuple[list[str], list[tuple[str, str]]]:
    """The context sentences and the labelled parts of parts.md."""
    head, _mark, listed = parts_md.partition("\nParts (point at these):\n")
    sentences = [raw[2:] for raw in head.split("\n") if raw.startswith("- ")]
    return sentences, [(match.group(1), match.group(2).strip()) for match in map(_P_LINE.match, listed.split("\n")) if match]


def outside_slot(parts_md: str, slot: int) -> str:
    """One part, alone, with the sentences that name it. Nothing about any other part."""
    sentences, rows = _part_rows(parts_md)
    if not 1 <= slot <= PART_SLOTS:
        raise ValueError("no such slot")
    if slot > len(rows):
        return _empty(EMPTY_OUTSIDE)
    names, name = [row[1] for row in rows], rows[slot - 1][1]
    return _alone("Part", name, "The sentences that name it", [sentence for sentence in sentences if name in _mentioned(sentence, names)])


def collect_outside(parts_md: str, answers: list) -> dict:
    """The fifteen one-part answers as the file the old "which parts are outside" room wrote. Copies; decides nothing."""
    if len(answers) != PART_SLOTS:
        raise ValueError(f"the collector reads exactly {PART_SLOTS} answers")
    labels = [label for label, _name in _part_rows(parts_md)[1]]
    says, off = _collect(labels[:PART_SLOTS], answers, "outside", YES_NO, EMPTY_OUTSIDE)
    counts = _tally(says, YES_NO)
    return {"outside": "yes" if counts["yes"] else "unknown" if says and counts["unknown"] == len(says) else "no",
            "lines": [label for label, said in says.items() if said == "yes"], "says": says, "asked": len(says),
            "empty_slots": PART_SLOTS - len(says), "not_asked": labels[PART_SLOTS:], "counts": counts, "off_slots": off}


def _mentioned(sentence: str, names: list[str]) -> list[str]:
    """The parts a sentence names, in the order it names them. Longer names are matched first and blanked out,
    so "card" is not found inside "card reader"."""
    masked, where = sentence, {}
    for name in sorted(names, key=len, reverse=True):
        pattern = _pattern(name)
        first = pattern.search(masked)
        if first:
            where[name] = first.start()
            masked = pattern.sub(lambda match: " " * len(match.group(0)), masked)
    return sorted(where, key=where.get)


def _pairs(lines: str, names: list[str]) -> list[tuple[str, str, list[str]]]:
    found: dict[tuple[str, str], list[str]] = {}
    for _label, sentence in _sentences(lines):
        named = _mentioned(sentence, names)
        for index, first in enumerate(named):
            for second in named[index + 1:]:
                key = (first, second) if (second, first) not in found else (second, first)
                found.setdefault(key, []).append(sentence)
    return [(first, second, sentences) for (first, second), sentences in found.items()]


def pair_candidates(lines: str, parts: object) -> str:
    """Every pair of parts that share a sentence: ONE labelled line per pair, then only that pair's sentences.
    The first part is the one the first shared sentence names first. No direction is offered here."""
    pairs = _pairs(lines, _names(parts))
    if not pairs:
        raise ValueError("no sentence of the description names two parts, so there is nothing to connect")
    out = [PAIRS_HEAD, ""]
    for number, (first, second, sentences) in enumerate(pairs, 1):
        out.append(f"E{number}: {first} / {second}")
        out.extend("  - " + sentence for sentence in sentences)
        out.append("")
    return "\n".join(out)


def _pair_rows(pairs_text: str) -> list[tuple[str, str, str, list[str]]]:
    rows: list[tuple[str, str, str, list[str]]] = []
    for raw in pairs_text.split("\n"):
        match = _E_LINE.match(raw)
        if match:
            rows.append((match.group(1), match.group(2).strip(), match.group(3).strip(), []))
        elif raw.startswith("  - ") and rows:
            rows[-1][3].append(raw[4:])
    return rows


def pair_slot(pairs_text: str, slot: int) -> str:
    """One pair, alone: what one room needs to answer one question about it. Nothing about any other pair.
    A slot with no pair answers itself: the engine writes the rest of the file as that room's answer."""
    rows = _pair_rows(pairs_text)
    if not 1 <= slot <= SLOTS:
        raise ValueError("no such slot")
    if slot > len(rows):
        return _empty(EMPTY_ANSWER)
    _label, first, second, sentences = rows[slot - 1]
    told = "\n".join("- " + sentence for sentence in sentences)
    # each choice written out for these two parts, so the room compares plain claims with the sentence.
    # 2026-11-29: all five allowed answers, each as the answer it is. Before, only "first" and "second" were spelled
    # out and none as an answer; in run 4 four rooms wrote a part's name ({"says":"Visitor"}).
    return (f"First part: {first}\nSecond part: {second}\n\nThe only sentences that name both:\n{told}\n\n"
            f'The five answers, for these two parts:\n{{"says": "first"}} = {first} acts on {second}\n'
            f'{{"says": "second"}} = {second} acts on {first}\n{{"says": "both"}} = each acts on the other\n'
            '{"says": "neither"} = no action passes between them; they are only near each other or named together\n'
            '{"says": "unknown"} = the sentences do not let you tell\n')


def collect_pairs(pairs_text: str, answers: list) -> dict:
    """The fifteen one-pair answers as the one file the old pick-many room wrote. Copies; decides nothing."""
    if len(answers) != SLOTS:
        raise ValueError(f"the collector reads exactly {SLOTS} answers")
    labels = [row[0] for row in _pair_rows(pairs_text)]
    says, off = _collect(labels[:SLOTS], answers, "says", SAYS, EMPTY_ANSWER)
    return {"lines": [label for label, said in says.items() if said in ("first", "second", "both")], "says": says,
            "asked": len(says), "empty_slots": SLOTS - len(says), "not_asked": labels[SLOTS:], "counts": _tally(says, SAYS),
            "off_slots": off}


def _collected_wrong(collected: object, labels: list[str], slots: int, allowed: tuple, name: str) -> list[str]:
    """Does a collected file hold together: one allowed answer per asked line, in order, and its own counts?"""
    says = collected.get("says") if isinstance(collected, dict) else None
    if not isinstance(says, dict) or list(says) != labels[:slots] or any(said not in allowed for said in says.values()):
        return [f"{name} does not hold one allowed answer for each asked line, in order"]
    if (collected.get("counts") != _tally(says, allowed) or collected.get("asked") != len(says)
            or collected.get("empty_slots") != slots - len(says) or collected.get("not_asked") != labels[slots:]):
        return [f"the counts in {name} are not the counts of its answers"]
    return []


def _passive_between(sentence: str, first: str, second: str) -> bool:
    """Plain wording check: "<first> is/are/was <done> by <second>", with at least one word between "is" and "by"
    ("is by the door" is a place, not an action). It never changes the diagram; it is reported to the owner."""
    start, end = _pattern(first).search(sentence), _pattern(second).search(sentence)
    if not start or not end or start.end() > end.start():
        return False
    return re.search(r"\b(?:is|are|was|were|be|been|being|gets?|got)\s+(?:[\w'-]+\s+){1,4}by\b", sentence[start.end():end.start()], re.I) is not None


def _edges(pairs_text: str, connected: object) -> list[tuple[str, str]]:
    says = connected.get("says") if isinstance(connected, dict) and isinstance(connected.get("says"), dict) else {}
    edges = []
    for label, first, second, _sentences in _pair_rows(pairs_text):
        said = says.get(label)
        for start, end in (((first, second),) if said == "first" else ((second, first),) if said == "second"
                           else ((first, second), (second, first)) if said == "both" else ()):
            if (start, end) not in edges:
                edges.append((start, end))
    return edges


def _outside(outside: object, names: list[str]) -> dict:
    """What the outside answer comes to. A script repairs what it safely can and says so."""
    labels = {f"P{number}": name for number, name in enumerate(names, 1)}
    answer = outside.get("outside") if isinstance(outside, dict) else None
    wrong, repaired, marked = [], [], []
    if answer not in ("yes", "no", "unknown"):
        wrong.append("the outside answer is not yes, no or unknown")
    else:
        picked = outside.get("lines")
        if answer != "yes":
            if picked not in (None, []):
                repaired.append(f"the outside answer was {answer}; the labels written beside it were not used")
        elif not isinstance(picked, list) or not picked or any(not isinstance(label, str) or label not in labels for label in picked):
            wrong.append("the outside answer is yes but does not point at labels of parts.md")
        else:
            marked = list(dict.fromkeys(picked))
            if len(marked) != len(picked):
                repaired.append("a part marked outside twice was counted once")
    every = bool(names) and len(marked) == len(names)
    if every:
        repaired.append("every part was marked outside, which says nothing; all groups are written as unknown")
    # one answer per part: a part whose own room said unknown, or that no room was asked about, stays unknown
    says = outside.get("says") if isinstance(outside, dict) and isinstance(outside.get("says"), dict) else None
    open_names = [name for label, name in labels.items() if says is not None and says.get(label) not in ("yes", "no")]
    if answer == "unknown" or every or wrong:
        groups = {name: "unknown" for name in names}
    else:
        outside_names = {labels[label] for label in marked}
        groups = {name: "unknown" if name in open_names else "Outside" if name in outside_names else "System" for name in names}
    return {"wrong": wrong, "repaired": repaired, "groups": groups, "marked": 0 if every else len(marked), "every": every,
            "answer": answer if answer in ("yes", "no", "unknown") else None,
            "unsure": [name for label, name in labels.items() if says is not None and says.get(label) == "unknown"],
            "not_asked": [name for label, name in labels.items() if says is not None and label not in says]}


def links_gate(lines: str, parts: object, parts_md: str, pairs_md: str, connected: object, outside: object) -> dict:
    """The Connections quest's gate. Three things: the kits are what the scripts write from the description; the
    two collected files hold together (one allowed answer per asked line, their own counts); the outside answer
    fits the parts. Then it counts the answers. It does not read the thirty single answers again: a script room
    reads at most sixteen files, each answer has its own lock, and the collectors only copy."""
    names = _names(parts)
    wrong, findings, to_check = [], [], []

    def same(collected: dict, again: dict) -> bool:
        return all(collected.get(key) == value for key, value in again.items() if key != "off_slots")

    part_labels = [f"P{number}" for number in range(1, len(names) + 1)]
    wrong.extend(_collected_wrong(outside, part_labels, PART_SLOTS, YES_NO, "outside.json"))
    if not wrong:
        said = [{"outside": word} for word in outside["says"].values()]
        if not same(outside, collect_outside(part_list(lines, parts), said + [json.loads(EMPTY_OUTSIDE)] * (PART_SLOTS - len(said)))):
            wrong.append("outside.json is not what a script collects from its own answers")
    if parts_md != part_list(lines, parts):
        wrong.append("parts.md is not the part list a script writes from the names")
    try:
        pairs_ok = pairs_md == pair_candidates(lines, parts)
    except ValueError:
        pairs_ok = False
    if not pairs_ok:
        wrong.append("pairs.md is not the pair list a script writes from the description and the names")
    rows = _pair_rows(pairs_md)
    held = _collected_wrong(connected, [row[0] for row in rows], SLOTS, SAYS, "connected.json")
    wrong.extend(held)
    if not held:
        said = [{"says": word} for word in connected["says"].values()]
        if not same(connected, collect_pairs(pairs_md, said + [json.loads(EMPTY_ANSWER)] * (SLOTS - len(said)))):
            wrong.append("connected.json is not what a script collects from its own answers")
    says = connected["says"] if not held else {}
    if not _edges(pairs_md, connected):
        wrong.append("no pair was answered as connected")
    if any(end not in names for _label, first, second, _told in rows for end in (first, second)):
        wrong.append("a pair names something that is not a part")
    for name, collected in (("pair", connected), ("part", outside)):
        for slot in (collected.get("off_slots") if isinstance(collected, dict) and isinstance(collected.get("off_slots"), list) else []):
            to_check.append(f"{name} slot {slot} was empty but its answer was not the empty-slot answer")
    not_asked = [row[0] for row in rows[SLOTS:]]
    if not_asked:
        findings.append(f"the level has {SLOTS} one-pair rooms and the description has {len(rows)} pairs; not asked: "
                        + ", ".join(f"{label} {first} / {second}" for label, first, second, _told in rows[SLOTS:]))
    asked = [row for row in rows[:SLOTS] if row[0] in says]
    if len(asked) >= 3 and all(says[row[0]] == "both" for row in asked):
        findings.append("every pair was answered as running both ways; check each arrow against its sentence")
    for label, first, second, told in asked:
        said, passive = says[label], bool(told) and _passive_between(told[0], first, second)
        if said == "unknown":
            to_check.append(f"{label} {first} / {second}: the room could not tell; no arrow was drawn")
        elif said == "first" and passive:
            # run 3 (2026-11-29): the room answered "first" for "is copied by the backup job", the old second look said
            # nothing was wrong, and the receipt said ready. A script can see this wording, so it is a finding now.
            findings.append(f"{label}: drawn {first} -> {second}, but the sentence reads as done by {second}")
        elif said == "second" and not passive:
            to_check.append(f"{label}: drawn {second} -> {first} although the sentence names {first} first and is not worded as done by {second}")
    out = _outside(outside, names)
    wrong.extend(out["wrong"])
    if out["every"]:
        findings.append("every part was marked outside; groups are unknown")
    if out["not_asked"]:
        findings.append(f"the level has {PART_SLOTS} one-part rooms and the description has {len(names)} parts; not asked whether "
                        "outside (group unknown): " + ", ".join(out["not_asked"][:12]))
    to_check.extend(f"{name}: the room could not tell whether it is outside the system; its group is unknown" for name in out["unsure"][:12])
    counts = {word: sum(1 for row in asked if says[row[0]] == word) for word in SAYS}
    return {"ok": not wrong, "wrong": wrong, "repaired": out["repaired"], "findings": findings, "to_check": to_check,
            "candidates": len(rows), "asked": len(asked), "empty_slots": max(0, SLOTS - len(rows)), "not_asked": not_asked,
            "said": counts, "said_connected": counts["first"] + counts["second"] + counts["both"],
            "connections": len(_edges(pairs_md, connected)), "outside_answer": out["answer"], "outside": out["marked"],
            "outside_said": outside.get("counts") if isinstance(outside, dict) else None, "outside_not_asked": out["not_asked"]}


# ---------------------------------------------------------------- quest 4: build

def _setting(task: str) -> tuple[str, bool, str, bool]:
    text = " ".join(task.casefold().split())
    kind, kind_found = "architecture", False
    for word, value in (("data flow", "dataflow"), ("dataflow", "dataflow"), ("workflow", "workflow"), ("work flow", "workflow"),
                        ("sequence", "sequence"), ("life cycle", "lifecycle"), ("lifecycle", "lifecycle"), ("architecture", "architecture")):
        if re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text):
            kind, kind_found = value, True
            break
    theme = re.search(r"(?<!\w)(dark|light|auto)[ -](?:theme|mode|diagram|page|background|colou?rs?|version|look)(?!\w)"
                      r"|(?<!\w)theme:? (dark|light|auto)(?!\w)", text)
    return kind, kind_found, (theme.group(1) or theme.group(2)) if theme else "dark", bool(theme)


def settings(task: str) -> dict:
    """Diagram type and theme from the words of the request; the defaults of the old pack when it names none."""
    kind, _found, theme, _named = _setting(task)
    return {"diagram_type": kind, "theme": theme}


def focus(task: str) -> str:
    """The old pack's optional intake field "focus": the words after "focus on" in the request, or nothing."""
    found = re.search(r"(?i)\bfocus(?:ed|es|ing)?\s+(?:only\s+)?on\s+(.+?)(?:[.;,\n]|$)", task)
    text = " ".join(found.group(1).split()) if found else ""
    return text if 1 <= len(text) <= MAX_TEXT and not any(ord(char) < 32 for char in text) else ""


def assemble_spec(task: str, parts: object, pairs_text: str, connected: object, outside: object) -> dict:
    """The spec the existing archify-render room reads. Every label in it is copied from a stored line."""
    names = _names(parts)
    ids = {name: f"p{number}" for number, name in enumerate(names, 1)}
    edges: dict[str, list[str]] = {name: [] for name in names}
    for start, end in _edges(pairs_text, connected):
        if start not in ids or end not in ids:
            raise ValueError("connected.json answers about a pair that is not two parts")
        edges[start].append(ids[end])
    out = _outside(outside, names)
    if out["wrong"]:
        raise ValueError(out["wrong"][0])
    paired = {name for _label, first, second, _told in _pair_rows(pairs_text) for name in (first, second)}
    kind, kind_found, theme, theme_found = _setting(task)
    return {"diagram_type": kind, "theme": theme,
            "settings_from": {"diagram_type": "request" if kind_found else "default", "theme": "request" if theme_found else "default"},
            "focus_scope": focus(task) or "none stated",
            "nodes": [{"id": ids[name], "label": name, "group": out["groups"][name], "edges": edges[name]} for name in names],
            "allowed_unconnected": [ids[name] for name in names if name not in paired]}


def _short_text(value: object) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= MAX_TEXT and bool(value.strip()) and not any(ord(char) < 32 for char in value)


def spec_gate(spec: object, parts: object, pairs_text: str) -> dict:
    """Is this spec these parts, joined only where the description puts two parts in one sentence?
    A part left with no connection is listed, not failed: that is a finding for the owner."""
    nodes = spec.get("nodes") if isinstance(spec, dict) else None
    wrong = []
    if not isinstance(nodes, list) or not 2 <= len(nodes) <= MAX_NODES or any(
            not isinstance(node, dict) or not all(_short_text(node.get(key)) for key in ("id", "label", "group"))
            or not isinstance(node.get("edges"), list) or not all(_short_text(edge) for edge in node["edges"]) for node in nodes):
        return {"ok": False, "wrong": [f"the spec needs 2 to {MAX_NODES} nodes, each with id, label, group and edges"],
                "nodes": 0, "edges": 0, "unconnected_allowed": [], "unconnected_unexplained": []}
    names = _names(parts)
    ids = [node["id"] for node in nodes]
    labels = [node["label"].casefold() for node in nodes]
    if len(set(ids)) != len(ids):
        wrong.append("two nodes share an id")
    if len(set(labels)) != len(labels):
        wrong.append("two nodes share a label")
    if [node["label"] for node in nodes] != names or ids != [f"p{number}" for number in range(1, len(nodes) + 1)]:
        wrong.append("the nodes are not the cleaned part names, in order, as p1, p2, ...")
    if any(node["group"] not in GROUPS for node in nodes):
        wrong.append("a group is not Outside, System or unknown")
    label_of = {node["id"]: node["label"] for node in nodes}
    offered = {frozenset((first, second)) for _label, first, second, _told in _pair_rows(pairs_text)}
    paired = {name for pair in offered for name in pair}
    touched, count = set(), 0
    for node in nodes:
        if len(node["edges"]) > MAX_EDGES_PER_NODE:
            wrong.append(f"{node['label']} has more than {MAX_EDGES_PER_NODE} edges")
        if len(set(node["edges"])) != len(node["edges"]):
            wrong.append(f"{node['label']} lists the same edge twice")
        if node["id"] in node["edges"]:
            wrong.append(f"{node['label']} is connected to itself")
        missing = [edge for edge in node["edges"] if edge not in ids]
        if missing:
            wrong.append(f"{node['label']} has an edge to an undeclared node: " + ", ".join(missing[:3]))
        for edge in node["edges"]:
            count += 1
            touched.update((node["id"], edge))
            if edge in label_of and edge != node["id"] and frozenset((node["label"], label_of[edge])) not in offered:
                wrong.append(f"{node['label']} -> {label_of[edge]}: no sentence names both, so no room was asked about it")
    if not count:
        wrong.append("the diagram has no connection")
    if spec.get("diagram_type", "architecture") not in DIAGRAM_TYPES or spec.get("theme", "dark") not in THEMES:
        wrong.append("unknown diagram type or theme")
    allowed = spec.get("allowed_unconnected", [])
    expected_allowed = [node["id"] for node in nodes if node["label"] not in paired]
    if allowed != expected_allowed:
        wrong.append("allowed_unconnected is not exactly the parts that share no sentence with another part")
        allowed = []
    alone = [node for node in nodes if node["id"] not in touched]
    return {"ok": not wrong, "wrong": wrong[:12], "nodes": len(nodes), "edges": count,
            "unconnected_allowed": [node["label"] for node in alone if node["id"] in allowed],
            "unconnected_unexplained": [node["label"] for node in alone if node["id"] not in allowed]}


def _html_text(text: str) -> str:
    return escape(text).replace("!", "&#33;")


def _page(html: str) -> list[tuple[str, str, str, list[tuple[str, str]]]]:
    cards = re.findall(r'<details id="node-(\d+)" open><summary>(.*?)</summary><small>(.*?)</small>(.*?)</details>', html, flags=re.S)
    return [(index, label, group, re.findall(r'<li><a href="#node-(\d+)">(.*?)</a></li>', body, flags=re.S))
            for index, label, group, body in cards]


def _outside_addresses(html: str) -> int:
    """Looked for in the markup and the style sheet only, so a label that reads like an address is not counted."""
    markup = " ".join(re.findall(r"<[^>]*>", html)) + " " + " ".join(re.findall(r"<style>(.*?)</style>", html, flags=re.S))
    return len(re.findall(r"(?i)<script\b|<link\b|<iframe\b|<img\b|<object\b|<embed\b|<form\b|\bhttps?:|\bsrc\s*=|url\s*\(|@import"
                          r"|href\s*=\s*(?![\"']?#)", markup))


def page_gate(spec: object, html: str, spec_check: object) -> dict:
    """The Build quest's gate, written apart from the renderer: is every card, label, group and link of the page
    the spec's, in order, and does the page reach for nothing outside itself?"""
    wrong = []
    if not (isinstance(spec_check, dict) and spec_check.get("ok") is True):
        wrong.append("the spec gate did not clear")
    nodes = spec.get("nodes") if isinstance(spec, dict) and isinstance(spec.get("nodes"), list) else []
    position = {node.get("id"): (str(number), _html_text(str(node.get("label")))) for number, node in enumerate(nodes, 1) if isinstance(node, dict)}
    expected = [(str(number), _html_text(str(node.get("label"))), _html_text(str(node.get("group"))),
                 [position.get(edge, ("?", "?")) for edge in node.get("edges") or []])
                for number, node in enumerate(nodes, 1) if isinstance(node, dict)]
    shown = _page(html)
    if not nodes or len(shown) != len(html.split("<details")) - 1 or len(shown) != len(nodes):
        wrong.append("the page does not show one card per part")
    elif shown != expected:
        at = next(index for index, pair in enumerate(zip(shown, expected)) if pair[0] != pair[1])
        wrong.append(f"card {at + 1} of the page is not node {at + 1} of the spec (label, group or links differ)")
    nav = re.search(r"<nav[^>]*><ul>(.*?)</ul></nav>", html, flags=re.S)
    if not nav or re.findall(r'<li><a href="#node-(\d+)">(.*?)</a></li>', nav.group(1)) != [(index, label) for index, label, _g, _l in expected]:
        wrong.append("the list of parts at the top of the page is not the spec's parts")
    theme = re.search(r'<html lang="en" class="([a-z]+)">', html)
    if not theme or theme.group(1) != (spec.get("theme", "dark") if isinstance(spec, dict) else None):
        wrong.append("the page's theme is not the spec's")
    kind = re.search(r'<p class="eyebrow">(.*?)</p>', html)
    if not kind or kind.group(1).casefold() != str(spec.get("diagram_type", "architecture") if isinstance(spec, dict) else "").casefold():
        wrong.append("the page's diagram type is not the spec's")
    outside = _outside_addresses(html)
    if outside:
        wrong.append("the page has a script or an outside address")
    return {"ok": not wrong, "wrong": wrong, "cards": len(shown), "links": sum(len(card[3]) for card in shown),
            "scripts_or_outside_addresses": outside}


def outline(lines: str, spec: object) -> str:
    """The diagram as plain lines beside the description. Only the connections carry a label: they are what a
    second look may point at."""
    nodes = spec["nodes"]
    label = {node["id"]: node["label"] for node in nodes}
    context = "\n".join("- " + sentence for _label, sentence in _sentences(lines))
    parts = "\n".join(f"- {node['label']} ({node['group']})" for node in nodes)
    arrows = [f"{node['label']} -> {label[edge]}" for node in nodes for edge in node["edges"]]
    links = "\n".join(f"K{number}: {arrow}" for number, arrow in enumerate(arrows, 1)) or "- none"
    return (f"Description (context; these lines have no label):\n{context}\n\nParts in the diagram (context):\n{parts}\n\n"
            f"Connections in the diagram (point at these):\n{links}\n")


def _outline_rows(outline_text: str) -> tuple[list[str], list[str], list[tuple[str, str, str]]]:
    """The sentences, the box names and the labelled arrows of the outline."""
    sentences, names, arrows, section = [], [], [], ""
    for raw in outline_text.split("\n"):
        if raw.startswith(("Description", "Parts in the diagram", "Connections in the diagram")):
            section = raw[:5]
        elif raw.startswith("- ") and section == "Descr":
            sentences.append(raw[2:])
        elif raw.startswith("- ") and section == "Parts":
            names.append(raw[2:].rsplit(" (", 1)[0])
        elif _K_LINE.match(raw) and " -> " in raw:
            label, arrow = _K_LINE.match(raw).groups()
            start, end = arrow.split(" -> ", 1)
            arrows.append((label, start, end))
    return sentences, names, arrows


def arrow_slot(outline_text: str, slot: int) -> str:
    """One arrow of the diagram, alone, with the only sentences that name both of its parts."""
    sentences, names, arrows = _outline_rows(outline_text)
    if not 1 <= slot <= ARROW_SLOTS:
        raise ValueError("no such slot")
    if slot > len(arrows):
        return _empty(EMPTY_STATED)
    _label, start, end = arrows[slot - 1]
    return _alone("Arrow", f"{start} -> {end}", "The only sentences that name both parts",
                  [sentence for sentence in sentences if {start, end} <= set(_mentioned(sentence, names))])


def collect_arrows(outline_text: str, answers: list) -> dict:
    """The fifteen one-arrow answers as the second look's mark: which arrows a fresh reader says are not stated."""
    if len(answers) != ARROW_SLOTS:
        raise ValueError(f"the collector reads exactly {ARROW_SLOTS} answers")
    labels = [label for label, _start, _end in _outline_rows(outline_text)[2]]
    says, off = _collect(labels[:ARROW_SLOTS], answers, "stated", YES_NO, EMPTY_STATED)
    lines = [label for label, said in says.items() if said == "no"]
    return {"unstated": "yes" if lines else "no", "lines": lines, "says": says,
            "unsure": [label for label, said in says.items() if said == "unknown"], "asked": len(says),
            "empty_slots": ARROW_SLOTS - len(says), "not_asked": labels[ARROW_SLOTS:], "counts": _tally(says, YES_NO), "off_slots": off}


def sentence_slot(outline_text: str, slot: int) -> str:
    """One sentence of the description, alone, beside the names of the boxes the diagram has."""
    sentences, names, _arrows = _outline_rows(outline_text)
    if not 1 <= slot <= SENTENCE_SLOTS:
        raise ValueError("no such slot")
    if slot > len(sentences):
        return _empty(EMPTY_MISSING)
    return f"Sentence: {sentences[slot - 1]}\n\nBoxes the diagram has:\n" + "\n".join("- " + name for name in names) + "\n"


def collect_sentences(lines: str, answers: list) -> dict:
    """The fifteen one-sentence answers as the second look's mark: which sentences name a box the diagram lacks."""
    if len(answers) != SENTENCE_SLOTS:
        raise ValueError(f"the collector reads exactly {SENTENCE_SLOTS} answers")
    labels = [label for label, _sentence in _sentences(lines)]
    says, off = _collect(labels[:SENTENCE_SLOTS], answers, "missing", YES_NO, EMPTY_MISSING)
    marked = [label for label, said in says.items() if said == "yes"]
    return {"missing": "yes" if marked else "no", "lines": marked, "says": says,
            "unsure": [label for label, said in says.items() if said == "unknown"], "asked": len(says),
            "empty_slots": SENTENCE_SLOTS - len(says), "not_asked": labels[SENTENCE_SLOTS:], "counts": _tally(says, YES_NO),
            "off_slots": off}


# ---------------------------------------------------------------- level gate

def _mark(answer: object, key: str, where: dict[str, str]) -> dict:
    """A second-look answer, with the text of the lines it points at copied in by script. Reported, never acted on."""
    def shown(listed: object) -> list[str]:
        return [f"{label}: {where.get(label, '(no such line)')}" for label in listed if isinstance(label, str)] if isinstance(listed, list) else []

    said = answer.get(key) if isinstance(answer, dict) else None
    told = answer if isinstance(answer, dict) else {}
    return {"answer": said if said in ("yes", "no") else "unreadable", "pointed_at": shown(told.get("lines")) if said == "yes" else [],
            "could_not_tell": shown(told.get("unsure")), "not_asked": shown(told.get("not_asked")),
            "asked": told.get("asked") if isinstance(told.get("asked"), int) else None}


def receipt(spec: object, html: str, lines: str, outline_text: str, lines_check: object, parts_check: object, links_check: object,
            spec_check: object, page_check: object, missing: object, unstated: object) -> dict:
    """The level's gate. It reads every quest gate and the page. "gates_cleared" is the fault line; "ready" also
    wants no open finding. The second look's marks are copied in for the owner and change nothing."""
    def ok(check: object) -> bool:
        return isinstance(check, dict) and check.get("ok") is True

    def listed(check: object, key: str) -> list:
        return check.get(key) if isinstance(check, dict) and isinstance(check.get(key), list) else []

    nodes = spec.get("nodes") if isinstance(spec, dict) and isinstance(spec.get("nodes"), list) else []
    edges = sum(len(node.get("edges") or []) for node in nodes if isinstance(node, dict))
    shown = _page(html)
    links = sum(len(card[3]) for card in shown)
    outside_calls = _outside_addresses(html)
    gates = {"description": ok(lines_check), "parts": ok(parts_check), "connections": ok(links_check), "spec": ok(spec_check),
             "page": ok(page_check)}
    try:
        outline_matches = bool(nodes) and outline_text == outline(lines, spec)
    except (KeyError, TypeError):
        outline_matches = False
    faults = [f"the {name} gate did not clear" for name, cleared in gates.items() if not cleared]
    if len(shown) != len(nodes) or not nodes:
        faults.append("the page does not show one card per part")
    if links != edges:
        faults.append("the page does not show every connection")
    if outside_calls:
        faults.append("the page has a script or an outside address")
    if not outline_matches:
        faults.append("the outline is not the spec written as plain lines")
    unexplained = listed(spec_check, "unconnected_unexplained")
    findings = list(listed(parts_check, "findings")) + list(listed(links_check, "findings"))
    if unexplained:
        findings.append("a part has no connection although the description mentions it with another part: "
                        + ", ".join(map(str, unexplained[:5])))
    connection_text = {match.group(1): match.group(2) for match in map(_K_LINE.match, outline_text.split("\n")) if match}
    return {"parts": len(nodes), "connections": edges, "cards_on_page": len(shown), "connections_on_page": links,
            "scripts_or_outside_addresses": outside_calls, "gates": gates, "gates_cleared": not faults,
            "diagram_type": spec.get("diagram_type") if isinstance(spec, dict) else None,
            "theme": spec.get("theme") if isinstance(spec, dict) else None,
            "settings_from": spec.get("settings_from") if isinstance(spec, dict) else None,
            "focus_scope": spec.get("focus_scope") if isinstance(spec, dict) else None,
            "things_named": {key: parts_check.get(key) if isinstance(parts_check, dict) else None
                             for key in ("candidates", "asked", "empty_slots", "not_asked", "said")},
            "outside": {key: links_check.get(key) if isinstance(links_check, dict) else None
                        for key in ("outside_said", "outside_not_asked")},
            "pairs": {key: links_check.get(key) if isinstance(links_check, dict) else None
                      for key in ("candidates", "asked", "empty_slots", "not_asked", "said")},
            "unconnected_allowed": listed(spec_check, "unconnected_allowed"), "unconnected_unexplained": unexplained,
            "repaired_by_script": listed(links_check, "repaired"), "to_check": listed(parts_check, "to_check") + listed(links_check, "to_check"),
            "second_look": {"part_missing": _mark(missing, "missing", dict(_sentences(lines))),
                            "connection_not_stated": _mark(unstated, "unstated", connection_text)},
            "second_look_note": "marks for the owner; nothing above depends on them",
            "not_ready_because": faults + findings, "ready": not faults and not findings, "auto_publish": False, "published": False}


def run(station: object, incoming: Path) -> str:
    """What one script room writes, from the files under `incoming`."""
    def text(path: str) -> str:
        return (incoming / path).read_text(encoding="utf-8")

    def data(path: str) -> object:
        return json.loads(text(path))

    def dump(value: object) -> str:
        return json.dumps(value, indent=1) + "\n"

    def answers(name: str, first: int, last: int) -> list:
        return [data(f"out/{name}-answer-{slot:02d}.json") for slot in range(first, last + 1)]

    def numbered(prefix: str) -> int:
        found = re.fullmatch(re.escape(prefix) + r"-(\d\d)", station) if isinstance(station, str) else None
        return int(found.group(1)) if found else 0

    if station == "archify-label-lines":
        return label_lines(text("in/diagram-brief.md"))
    if station == "archify-lines-gate":
        return dump(lines_gate(text("in/diagram-brief.md"), text("out/lines.md")))
    if station == "archify-candidates":
        return candidates(text("out/lines.md"))
    if numbered("archify-cand-slot"):
        return cand_slot(text("out/candidates.md"), numbered("archify-cand-slot"))
    if station in ("archify-collect-cands-1", "archify-collect-cands-2"):
        half = int(station[-1])
        return dump(collect_cands(text("out/candidates.md"), answers("cand", (half - 1) * CAND_HALF + 1, half * CAND_HALF), half))
    if station == "archify-join-parts":
        return dump(join_parts(text("out/candidates.md"), data("out/parts-picked-1.json"), data("out/parts-picked-2.json")))
    if station == "archify-part-names":
        return dump(part_names(text("out/lines.md"), data("out/parts-answer.json")))
    if station == "archify-parts-gate":
        return dump(parts_gate(text("out/lines.md"), data("out/part-names.json"), data("out/lines-check.json"),
                               data("out/parts-answer.json")))
    if station == "archify-part-list":
        return part_list(text("out/lines.md"), data("out/part-names.json"))
    if station == "archify-pair-candidates":
        return pair_candidates(text("out/lines.md"), data("out/part-names.json"))
    if numbered("archify-outside-slot"):
        return outside_slot(text("out/parts.md"), numbered("archify-outside-slot"))
    if station == "archify-collect-outside":
        return dump(collect_outside(text("out/parts.md"), answers("outside", 1, PART_SLOTS)))
    if numbered("archify-pair-slot"):
        return pair_slot(text("out/pairs.md"), numbered("archify-pair-slot"))
    if station == "archify-collect-pairs":
        return dump(collect_pairs(text("out/pairs.md"), answers("pair", 1, SLOTS)))
    if station == "archify-links-gate":
        return dump(links_gate(text("out/lines.md"), data("out/part-names.json"), text("out/parts.md"), text("out/pairs.md"),
                               data("out/connected.json"), data("out/outside.json")))
    if numbered("archify-arrow-slot"):
        return arrow_slot(text("out/diagram-outline.md"), numbered("archify-arrow-slot"))
    if station == "archify-collect-arrows":
        return dump(collect_arrows(text("out/diagram-outline.md"), answers("arrow", 1, ARROW_SLOTS)))
    if numbered("archify-sentence-slot"):
        return sentence_slot(text("out/diagram-outline.md"), numbered("archify-sentence-slot"))
    if station == "archify-collect-sentences":
        return dump(collect_sentences(text("out/lines.md"), answers("sentence", 1, SENTENCE_SLOTS)))
    if station == "archify-assemble-spec":
        return dump(assemble_spec(text("in/task.txt"), data("out/part-names.json"), text("out/pairs.md"),
                                  data("out/connected.json"), data("out/outside.json")))
    if station == "archify-spec-gate":
        return dump(spec_gate(data("out/diagram-spec.json"), data("out/part-names.json"), text("out/pairs.md")))
    if station == "archify-page-gate":
        return dump(page_gate(data("out/diagram-spec.json"), text("out/diagram.html"), data("out/spec-check.json")))
    if station == "archify-outline":
        return outline(text("out/lines.md"), data("out/diagram-spec.json"))
    if station == "archify-receipt":
        return dump(receipt(data("out/diagram-spec.json"), text("out/diagram.html"), text("out/lines.md"), text("out/diagram-outline.md"),
                            data("out/lines-check.json"), data("out/parts-check.json"), data("out/links-check.json"),
                            data("out/spec-check.json"), data("out/page-check.json"), data("out/spot-missing.json"),
                            data("out/spot-unstated.json")))
    raise ValueError("Station contract mismatch")


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station, outputs = contract.get("station_id"), contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each archify step writes one file")
    wrote = run(station, incoming)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(wrote, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
