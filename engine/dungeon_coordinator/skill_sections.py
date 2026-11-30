"""Cut a skill into small sections that each fit one conversion job, and join the results back.

Owner, 2026-11-28: big single-room skills should be divided (by heading, almost by sentence) so every job is
small. The parts always concatenate back to the exact source, so nothing can be dropped silently, and the join
refuses a blueprint that does not match its part.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from .station_scripts.source_line_index import build_index

GATE_PACKS = ("intake_freeze", "boundary_safety", "structured_graph", "evidence_grounded", "release_authority")
# One plain line per gate type. No model is handed these any more: the blueprint script reads what a room
# produces off its sentence (convert_qualify.gate_for). Kept as the plain-word key to the five names.
GATE_PACK_MEANINGS = {
    "intake_freeze": "the room copies or records what it was given, unchanged",
    "boundary_safety": "the room must stay inside a limit or a rule: a must, a never, an only",
    "structured_graph": "the room produces a list of items that refer to each other: a plan, an order, a map",
    "evidence_grounded": "the room finds or reports things that must point at something in its input",
    "release_authority": "the room is a decision, a verdict or a sign-off",
}


def review_workers(room_workers: Any, picker: str = "map-rooms",
                   reviews: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Who answered each review, from the run's own record: was it a different worker than the picker?

    A worker is a model on a machine. Same model on another machine is a different worker, and is noted,
    because a second opinion from the same model is weaker. A question has one judge (room "review-picks")
    or two ("review-picks-a", "review-picks-b"); the review rooms are read from the record unless named.
    """
    played = room_workers if isinstance(room_workers, dict) else {}
    if reviews is None:
        reviews = tuple(room for room in played if isinstance(room, str) and room.startswith("review-"))
    first = played.get(picker) if isinstance(played.get(picker), dict) else None
    rows: dict[str, Any] = {}
    for room in reviews:
        worker = played.get(room) if isinstance(played.get(room), dict) else None
        rows[room] = None if not worker or not first else {
            "alias": worker.get("alias"),
            "different_worker": (worker.get("model"), worker.get("endpoint")) != (first.get("model"), first.get("endpoint")),
            "different_model": worker.get("model") != first.get("model")}
    # two judges of one question should be different models: a twin only agrees with itself
    pairs: dict[str, list[Any]] = {}
    for room in reviews:
        question = room[:-2] if room.endswith(("-a", "-b")) else room
        pairs.setdefault(question, []).append((played.get(room) or {}).get("model")
                                              if isinstance(played.get(room), dict) else None)
    judges = {question: len(models) for question, models in pairs.items()}
    differ = bool(pairs) and all(len(models) == 2 and None not in models and models[0] != models[1]
                                 for models in pairs.values())
    return {"picker": (first or {}).get("alias"), "reviews": rows, "judges": judges, "judges_differ": differ,
            "independent": bool(first) and bool(rows) and all(
                row is not None and row["different_worker"] for row in rows.values())}


_HEADING = re.compile(r"^ {0,3}#{1,6}\s+\S")
_FENCE = re.compile(r"^ {0,3}(```|~~~)")
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _front_matter_end(lines: list[str]) -> int:
    if not lines or lines[0].strip() != "---":
        return 0
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return index + 1
    return 0


def _pieces(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Group lines into (break strength, lines): a heading starts a strong piece, a blank line ends a weak one."""
    pieces: list[tuple[str, list[str]]] = []
    current: list[str] = []
    strength = "strong"
    fenced = False
    for line in lines:
        if _FENCE.match(line):
            fenced = not fenced
        if not fenced and _HEADING.match(line) and current:
            pieces.append((strength, current))
            current, strength = [], "strong"
        current.append(line)
        if not fenced and not line.strip() and any(row.strip() for row in current):
            pieces.append((strength, current))
            current, strength = [], "weak"
    if current:
        pieces.append((strength, current))
    return _keep_together(pieces)


def _first_text(lines: list[str]) -> str:
    return next((row for row in lines if row.strip()), "")


def _last_text(lines: list[str]) -> str:
    return next((row for row in reversed(lines) if row.strip()), "")


def _keep_together(pieces: list[tuple[str, list[str]]]) -> list[tuple[str, list[str]]]:
    """A sentence that introduces a list stays with the list; a bare heading stays with what follows it.

    Playtest 2026-11-28: a part ended with "Try to falsify the slice:" and the next part began with the
    bullets. Shown alone, the bullets were judged "not instructions" and seven rooms were dropped.
    """
    out: list[tuple[str, list[str]]] = []
    for strength, lines in pieces:
        if out:
            before = out[-1][1]
            last, first = _last_text(before), _first_text(lines)
            bare_heading = bool(_HEADING.match(_first_text(before))) and sum(1 for row in before if row.strip()) == 1
            introduces = bool(_ITEM.match(first)) and not _ITEM.match(last) and not _FENCE.match(last)
            if strength == "weak" and (introduces or bare_heading):
                out[-1] = (out[-1][0], before + lines)
                continue
        out.append((strength, lines))
    return out


def _first_heading(chunk: list[str]) -> str:
    """The first real heading in a part. A part cut inside a code block has none: '#' there is code."""
    fences = sum(1 for row in chunk if _FENCE.match(row))
    fenced = fences % 2 == 1 and not _FENCE.match(next((row for row in chunk if row.strip()), ""))
    for row in chunk:
        if _FENCE.match(row):
            fenced = not fenced
        elif not fenced and _HEADING.match(row):
            return row.strip().lstrip("#").strip()
    return "(continued)"


def _hard_cut(lines: list[str], max_bytes: int) -> list[list[str]]:
    out, current, size = [], [], 0
    for line in lines:
        length = len(line.encode("utf-8"))
        if current and size + length > max_bytes:
            out.append(current)
            current, size = [], 0
        current.append(line)
        size += length
    if current:
        out.append(current)
    return out


def split_skill(source: str, max_bytes: int = 1000) -> list[dict[str, Any]]:
    """Parts in order; ''.join(part['text']) == source. Front matter and blank-only parts are not converted."""
    if not isinstance(source, str) or not source.strip():
        raise ValueError("The skill source is empty")
    if not 200 <= max_bytes <= 16384:
        raise ValueError("Section size must be between 200 and 16384 bytes")
    lines = source.splitlines(keepends=True)
    cut = _front_matter_end(lines)
    chunks: list[list[str]] = []
    current: list[str] = []
    size = 0
    for strength, piece in _pieces(lines[cut:]):
        for block in ([piece] if len("".join(piece).encode("utf-8")) <= max_bytes else _hard_cut(piece, max_bytes)):
            length = len("".join(block).encode("utf-8"))
            starts_heading = strength == "strong" and block is piece
            # a heading opens a new part once the current one is at least half full; otherwise pack greedily
            if current and (size + length > max_bytes or (starts_heading and size >= max_bytes // 2)):
                chunks.append(current)
                current, size = [], 0
            current = current + block
            size += length
    if current:
        chunks.append(current)
    merged: list[list[str]] = []
    for chunk in chunks:  # a blank-only chunk rides with the one before it
        if merged and not any(row.strip() for row in chunk):
            merged[-1] = merged[-1] + chunk
        else:
            merged.append(chunk)
    parts: list[dict[str, Any]] = []
    if cut:
        text = "".join(lines[:cut])
        parts.append({"index": 0, "heading": "(front matter)", "text": text, "sha256": _sha(text), "convert": False})
    for chunk in merged:
        text = "".join(chunk)
        heading = _first_heading(chunk)
        parts.append({"index": len(parts), "heading": heading[:120], "text": text, "sha256": _sha(text),
                      "convert": bool(text.strip())})
    if "".join(part["text"] for part in parts) != source:
        raise ValueError("Split parts do not add back up to the source")
    return parts


def join_blueprints(module_name: str, source: str, parts: list[dict[str, Any]],
                    blueprints: dict[int, dict[str, Any]],
                    workers: dict[int, dict[str, Any]] | None = None) -> dict[str, Any]:
    """One blueprint for the whole skill from the per-section blueprints. Refuses anything that does not add up."""
    if "".join(part["text"] for part in parts) != source:
        raise ValueError("The parts do not add back up to the source")
    wanted = [part["index"] for part in parts if part["convert"]]
    if sorted(blueprints) != wanted:
        missing = sorted(set(wanted) - set(blueprints))
        raise ValueError(f"Every converted section needs its blueprint; missing sections {missing}")
    rooms: list[dict[str, Any]] = []
    sections = []
    flags: set[str] = set()
    previous_ends: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if not part["convert"]:
            continue
        index = part["index"]
        blueprint = blueprints[index]
        if not isinstance(blueprint, dict) or blueprint.get("source_sha256") != part["sha256"]:
            raise ValueError(f"Section {index}: the blueprint was made from a different text")
        if blueprint.get("auto_deployed") is not False or blueprint.get("owner_approval_required") is not True:
            raise ValueError(f"Section {index}: the blueprint must stay undeployed and owner-approved")
        local = blueprint.get("rooms")
        if not isinstance(local, list):
            raise ValueError(f"Section {index}: the blueprint has no rooms list")
        prefix = f"s{index:02d}-"
        ids = [room.get("id") for room in local]
        if any(not isinstance(rid, str) or not rid for rid in ids) or len(set(ids)) != len(ids):
            raise ValueError(f"Section {index}: room ids must be distinct names")
        depended_on = {dep for room in local for dep in room.get("depends_on") or []}
        if not depended_on <= set(ids):
            raise ValueError(f"Section {index}: a room waits for a room that is not in its section")
        # The sentences are pasted here, by script, from the same store the run used: never retyped by a model.
        store = {row["id"]: row["text"] for row in build_index(part["text"])["lines"] if "id" in row}
        for room in local:
            # no gate type is allowed: the script found no word that decides it, and the room is flagged
            if room.get("gate_pack") is not None and room.get("gate_pack") not in GATE_PACKS:
                raise ValueError(f"Section {index}: room {room['id']!r} names an unknown gate type {room.get('gate_pack')!r}")
            line = room.get("source_line")
            if line not in store:
                raise ValueError(f"Section {index}: room {room['id']!r} points at a sentence that is not in its section: {line!r}")
            deps = [prefix + dep for dep in room.get("depends_on") or []]
            if not deps:
                deps = list(previous_ends)  # the first rooms of a section follow the section before it
            new_id = prefix + room["id"]
            if new_id in seen:
                raise ValueError(f"Duplicate room id after joining: {new_id}")
            seen.add(new_id)
            joined_room = {"id": new_id, "depends_on": deps, "outputs": [f"out/{new_id}.json"],
                           "gate_pack": room.get("gate_pack"), "section": index, "quest": f"q{index:02d}", "source_line": line,
                           "source_section": store[line]}
            if "parallel_group" in room:
                joined_room["parallel_group"] = f"s{index:02d}-g{room['parallel_group']}"
            for key in ("produces", "gate_why", "layered", "item", "item_no", "item_count"):
                if room.get(key) is not None:  # what the room hands over, and the item it was cut for
                    joined_room[key] = room[key]
            if room.get("flags"):
                joined_room["flags"] = list(room["flags"])
            rooms.append(joined_room)
        if local:  # a part with no steps (background only) leaves the chain as it was
            previous_ends = [prefix + rid for rid in ids if rid not in depended_on]
        flags.update(flag for flag in blueprint.get("risk_flags") or [] if isinstance(flag, str))
        sections.append({"index": index, "quest": f"q{index:02d}", "heading": part["heading"], "sha256": part["sha256"],
                         "bytes": len(part["text"].encode("utf-8")), "room_count": len(local),
                         # sort, never delete: where every line of this part went
                         "sentences": blueprint.get("sentences") or [],
                         "rules": [{"source_line": line, "text": store[line]} for line in blueprint.get("rules") or [] if line in store],
                         "outputs": [{"source_line": line, "text": store[line]}
                                     for line in (blueprint.get("gate") or {}).get("outputs") or [] if line in store],
                         "samples": len((blueprint.get("gate") or {}).get("samples") or []),
                         "kit": [line for line in blueprint.get("kit") or [] if line in store],
                         "sorters_disagree": [line for line in blueprint.get("sorters_disagree") or [] if line in store],
                         "lines": len(build_index(part["text"])["lines"]),
                         "picker_answer": blueprint.get("picker_answer") or ("steps" if blueprint.get("considered") or local else None),
                         "split": blueprint.get("split") or [],
                         "dropped": blueprint.get("dropped") or [],
                         "doubted": [line for line in blueprint.get("doubted") or [] if line in store],
                         "unreviewed": [prefix + rid for rid in blueprint.get("unreviewed") or []],
                         "flagged": [{"id": prefix + row["id"], "why": row["why"]}
                                     for row in blueprint.get("flagged") or []],
                         "reviews_complete": blueprint.get("reviews_complete") is True,
                         "unpicked": [{"source_line": line, "text": store[line]}
                                      for line in blueprint.get("unpicked") or [] if line in store],
                         **({"workers": workers[index]} if workers and index in workers else {})})
    if len(rooms) < 2:
        raise ValueError("A converted skill needs at least two rooms")
    return {
        "module_name": module_name, "source_sha256": _sha(source), "sections": sections, "rooms": rooms,
        # Owner, 2026-11-28: room < quest < level, and a module is a packaged level. A quest is a batch of
        # rooms toward one result and needs its own gate to clear. Here one part of the skill is one quest.
        # The quest gates and the level gate are not chosen yet, and the blueprint says so.
        "level": module_name,
        # A quest's gate is still not built, but it is no longer empty-handed: the rules of the part are
        # the locks its rooms must hold, and the sentences that say what the result must be are what the
        # quest gate has to check (owner, 2026-11-28: "Gates need to be also custom designed for the
        # specific room"). A part with no sorted material keeps "gate": None.
        "quests": [{"id": section["quest"], "heading": section["heading"],
                    "gate": ({"rules": section["rules"], "outputs": section["outputs"], "samples": section["samples"]}
                             if section["rules"] or section["outputs"] or section["samples"] else None),
                    "rooms": [room["id"] for room in rooms if room["quest"] == section["quest"]]}
                   for section in sections],
        "level_gate": None,
        # rules that sit in a part with no rooms of its own govern the whole level
        "level_rules": [rule for section in sections if not section["room_count"] for rule in section["rules"]],
        "pile_counts": {pile: sum(1 for section in sections for entry in section["sentences"] if entry["pile"] == pile)
                        for pile in ("do", "rule", "output", "background", "sample", "heading")},
        # nothing silent: every line of every part has a pile
        "every_line_placed": all(len(section["sentences"]) == section["lines"] for section in sections),
        "sorters_disagree_count": sum(len(section["sorters_disagree"]) for section in sections),
        "room_count": len(rooms), "risk_flags": sorted(flags),
        # every pick got an answer to every review question / every answer came from a different worker
        "reviews_complete": all(section["reviews_complete"] for section in sections),
        "reviews_independent": bool(workers) and all(
            (workers.get(index) or {}).get("independent") is True for index in wanted),
        "flagged_count": sum(len(section["flagged"]) for section in sections),
        # rooms a judge doubted: kept, because a room is only dropped once it has been shown harmful or useless
        "doubted_count": sum(len(section["doubted"]) for section in sections),
        # parts the picker said hold no steps; sentences cut into one room per item
        "no_step_sections": [section["index"] for section in sections if section["picker_answer"] == "none"],
        # "None" is free at the room and accountable here: a part called "no steps" that still holds plain
        # sentences (not only code, headings and table rows) is listed for a second look. Playtest 2026-11-28:
        # 15 parts answered "none"; 13 were code or tables, and the 2 that were wrong are the 2 this lists.
        "no_step_sections_to_check": [
            section["index"] for section in sections if section["picker_answer"] == "none"
            and any(not row["text"].lstrip().startswith("|") for row in section["unpicked"])],
        "split_count": sum(len(section["split"]) for section in sections),
        "judges_differ": bool(workers) and all(
            (workers.get(index) or {}).get("judges_differ") is True for index in wanted),
        "unpicked_count": sum(len(section["unpicked"]) for section in sections),
        "zero_distill_gaps": all(blueprints[i].get("zero_distill_gaps") is True for i in wanted),
        "owner_approval_required": True, "auto_deployed": False,
    }
