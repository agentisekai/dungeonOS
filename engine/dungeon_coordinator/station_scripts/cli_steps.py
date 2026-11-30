"""Offline deterministic steps of the CLI-Anything level. One file, twenty-one script rooms; no model.

The level turns a short description of a tool into a command specification, its help text, a SKILL.md and a
test plan. Nothing is installed and nothing is run: the old pack asked a model to write
{"app_installed_verified": true, "harness_tests_passed": true} and nothing checked it.

  cli-number-brief      cuts the tool brief into labelled lines (N1, N2, ...) and adds N0, the line that means "none"
  cli-slot-01 .. -07    one line of the brief per slot file, for the room that asks one question about that one
                        line; a slot with no line starts with EMPTY-SLOT and carries its own answer
  cli-collect-commands  the lines whose slot answered "action", as the list the old pick-many room wrote
  cli-collect-options   the lines whose slot answered argument, value, switch or input
  cli-parts-gate        the Find quest's gate: the numbering is the brief's, every slot answered, the two lists
                        are what the answers give, there is a command; counts the answers and what was not asked
  cli-kit               the chosen lines relabelled: C lines are commands, F lines are things the user gives or chooses
  cli-collect-kinds     the kind of each F line, from its slot's answer ("input" becomes "unknown")
  cli-spec              builds the specification from the three answers; tidies a name's spelling; an answer of
                        "unknown" is kept as unsettled, never guessed
  cli-spec-gate         the Design quest's gate: the specification follows from the kit, names present and not repeated
  cli-help              writes the help text from the specification; an example is used only when it fits it
  cli-help-gate         the Help quest's gate: reads the help text back and compares it with the specification
  cli-test-plan         a test plan written from the specification, with hostile cases; nothing is run
  cli-skill             SKILL.md written from the specification
  cli-leaks             the Check quest's gate: no credential-shaped text in what the level wrote (kinds reported,
                        never the text); the test plan and SKILL.md agree with the specification; every path has
                        a climbing-path case and no example teaches one
  cli-receipt           the level gate: "ready" is computed from the gates; installed, executed, tests_run are false
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from pathlib import Path

KINDS = ("argument", "value", "switch")
NONE_LINE = "N0: (none of the lines)"
SLOTS = 7
PICKS = ("action", "argument", "value", "switch", "input", "none")
EMPTY_SLOT = 'EMPTY-SLOT\n{"is": "none"}\n'
UNKNOWN_LINE = "unknown: the lines do not say which command"
TIERS = ("plain-script", "cli-hub-existing", "generate-7-phase-harness", "mcp-server", "gui-last-resort")
HELP_ABOUT = "Show this help text."
JSON_ABOUT = "Print the result as JSON instead of plain text."
OUTSIDE = "../../outside-the-folder"
_N = re.compile(r"^(N\d{1,4}):\s*(.*)$")
_CF = re.compile(r"^([CF]\d{1,4}):\s*(.*)$")
_NAME = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
_TOOL = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SHELL = re.compile(r"[;|&$`<>\[\]\n]")
_CLIMB = re.compile(r"(?:^|[\\/=])\.\.(?:[\\/]|$)")
_PATHISH = re.compile(r"(?i)\b(?:file|files|filename|folder|folders|directory|directories|path|paths)\b")
_XML = re.compile(r"(?i)\bxml\b")
_MUST = re.compile(r"(?i)\b(?:must|always|required|has to|have to|needs? to)\b")
_CHOICES = re.compile(r"\b(?:can be|must be|is|are|one of|either)\s+"
                      r"((?:[A-Za-z0-9][\w.+-]*)(?:\s*,\s*[A-Za-z0-9][\w.+-]*)*,?\s+or\s+[A-Za-z0-9][\w.+-]*)\s*\.?\s*$")
_SECRETS = (("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
            ("access_key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
            ("api_token", re.compile(r"\b(?:sk|pk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{16,}\b")),
            ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}")),
            ("password_assignment", re.compile(r"(?i)\b(?:password|passwd|secret|api[_-]?key|token)\s*[:=]\s*\S{6,}")))


def _sha(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def tidy_name(raw: object) -> str:
    """A name's spelling is something a script can fix: case, spaces, underscores, leading dashes. '' when nothing is left."""
    if not isinstance(raw, str):
        return ""
    name = re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")[:24].strip("-")
    return name if _NAME.match(name) else ""


def tidy_tool(raw: object) -> str:
    """A tool's name may start with a digit (7zip); a command's or an option's name may not."""
    if not isinstance(raw, str):
        return ""
    name = re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")[:24].strip("-")
    return name if _TOOL.match(name) else ""


# ---------------------------------------------------------------------------------------------- Find the parts

def number_brief(brief: str) -> str:
    """One labelled line per sentence or bullet. A heading is kept as context, without a label. N0 means none."""
    out, count = [], 0
    for raw in brief.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            out.append(line)
            continue
        line = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)
        for piece in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", line):
            piece = piece.strip()
            if re.search(r"[A-Za-z0-9]", piece):
                count += 1
                out.append(f"N{count}: {piece}")
    if not count:
        raise ValueError("tool-brief.md has no lines to label")
    if count > 9999:
        raise ValueError("tool-brief.md has more lines than there are labels (9999)")
    return "\n".join(out) + "\n" + NONE_LINE + "\n"


def _brief_lines(brief_md: str) -> dict[str, str]:
    found = {}
    for raw in brief_md.split("\n"):
        match = _N.match(raw.strip())
        if match and match.group(1) not in found:
            found[match.group(1)] = match.group(2)
    return found


def _tool(brief_md: str) -> str:
    for raw in brief_md.split("\n"):
        if raw.strip().startswith("#"):
            return tidy_tool(raw.strip().lstrip("#")) or "tool"
    return "tool"


def _picked(answer: object) -> list:
    lines = answer.get("lines") if isinstance(answer, dict) else None
    return list(dict.fromkeys(lines)) if isinstance(lines, list) and all(isinstance(x, str) for x in lines) else []


def _chosen(brief_md: str, command_lines: object, option_lines: object):
    """The lines of the brief, and which were chosen as commands and as options, both in the brief's own order."""
    known = _brief_lines(brief_md)
    order = [label for label in known if label != "N0"]
    commands, options = set(_picked(command_lines)), set(_picked(option_lines))
    return known, [x for x in order if x in commands], [x for x in order if x in options]


def slot_file(brief_md: str, number: int) -> str:
    """Slot `number` holds line `number` of the brief and nothing else of it. A slot with no line carries its own
    answer after the first line EMPTY-SLOT: no model is asked a question that does not exist."""
    known = _brief_lines(brief_md)
    labels = [label for label in known if label != "N0"]
    if not 1 <= number <= SLOTS:
        raise ValueError("there is no such slot")
    if number > len(labels):
        return EMPTY_SLOT
    return f"Tool: {_tool(brief_md)}\nLine: {known[labels[number - 1]]}\n"


def slot_answers(brief_md: str, answers: list) -> dict[str, str]:
    """label -> the one word its slot answered, for the lines that have a slot. 'unreadable' when it is not one of the six."""
    labels = [label for label in _brief_lines(brief_md) if label != "N0"][:SLOTS]
    found = {}
    for label, answer in zip(labels, list(answers) + [None] * SLOTS):
        word = answer.get("is") if isinstance(answer, dict) else None
        found[label] = word if isinstance(word, str) and word in PICKS else "unreadable"
    return found


def collect(brief_md: str, answers: list, wanted: tuple) -> dict:
    """The labels whose slot answered one of `wanted`, in the brief's order; N0 alone when there are none."""
    lines = [label for label, word in slot_answers(brief_md, answers).items() if word in wanted]
    return {"lines": lines or ["N0"]}


def collect_commands(brief_md: str, answers: list) -> dict:
    return collect(brief_md, answers, ("action",))


def collect_options(brief_md: str, answers: list) -> dict:
    return collect(brief_md, answers, ("argument", "value", "switch", "input"))


def collect_kinds(brief_md: str, option_lines: object, answers: list) -> dict:
    """The kind of each F line is the word its slot answered. "input" (the line does not let the room tell) becomes
    "unknown". F lines are the option lines in the brief's order, the same rule the kit uses."""
    _, _, options = _chosen(brief_md, None, option_lines)
    words = slot_answers(brief_md, answers)
    rows = [{"line": f"F{i}", "kind": words.get(label) if words.get(label) in KINDS else "unknown"} for i, label in enumerate(options, 1)]
    return {"kinds": rows or [{"line": "F0", "kind": "none"}]}


def parts_gate(raw_brief: str, brief_md: str, answers: list, command_lines: object, option_lines: object) -> dict:
    """The Find quest's gate: the numbering is the brief's own, every slot that has a line answered with one of the
    six words, the two collected lists are what those answers give, and at least one line is an action.
    It counts the answers, the empty slots and the lines that had no slot (`not_asked`): nothing is dropped silently."""
    brief_md = brief_md.replace("\r\n", "\n")
    known = _brief_lines(brief_md)
    labels = [label for label in known if label != "N0"]
    wrong = []
    try:
        faithful = number_brief(raw_brief) == brief_md
    except ValueError:
        faithful = False
    if not faithful:
        wrong.append("out/brief.md is not the numbering of in/tool-brief.md")
    words = slot_answers(brief_md, answers)
    for label, word in words.items():
        if word == "unreadable":
            wrong.append(f"the slot of {label} did not answer with one of the six words")
    if command_lines != collect_commands(brief_md, answers):
        wrong.append("out/command-lines.json is not what the slot answers give")
    if option_lines != collect_options(brief_md, answers):
        wrong.append("out/option-lines.json is not what the slot answers give")
    if "action" not in words.values():
        wrong.append("no line was chosen as a command")
    return {"ok": not wrong, "wrong": wrong, "brief_lines": len(labels), "slots": SLOTS, "slots_empty": max(0, SLOTS - len(labels)),
            "not_asked": labels[SLOTS:], "answers": {pick: sum(1 for word in words.values() if word == pick) for pick in PICKS},
            "commands": sum(1 for word in words.values() if word == "action"),
            "options": sum(1 for word in words.values() if word in ("argument", "value", "switch", "input")),
            "lines_none": [label for label, word in words.items() if word == "none"],
            "kinds_unknown": [label for label, word in words.items() if word == "input"]}


# ------------------------------------------------------------------------------------------------------ Design

def kit(brief_md: str, command_lines: object, option_lines: object) -> str:
    known, commands, options = _chosen(brief_md, command_lines, option_lines)
    if not commands:
        raise ValueError("no line of the brief was chosen as a command")
    out = [f"Tool: {_tool(brief_md)}", "", "Commands (C lines):", "C0: every command"]
    out += [f"C{i}: {known[label]}" for i, label in enumerate(commands, 1)]
    out += [UNKNOWN_LINE, "", "Things the user gives or chooses (F lines):"]
    out += [f"F{i}: {known[label]}" for i, label in enumerate(options, 1)] or ["F0: (there are none)"]
    return "\n".join(out) + "\n"


def _parts(parts_md: str) -> tuple[str, dict[str, str], dict[str, str]]:
    tool, commands, options = "tool", {}, {}
    for raw in parts_md.split("\n"):
        line = raw.strip()
        if line.startswith("Tool:"):
            tool = tidy_tool(line[5:]) or "tool"
        match = _CF.match(line)
        if match and match.group(1) not in ("C0", "F0"):
            (commands if match.group(1)[0] == "C" else options).setdefault(match.group(1), match.group(2))
    return tool, commands, options


def _rows(answer: object, key: str) -> list[dict]:
    rows = answer.get(key) if isinstance(answer, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def choices_in(about: str) -> list[str]:
    """The allowed values a line spells out at its end ("... can be png or jpg."), or []. Read by pattern, not guessed."""
    match = _CHOICES.search(about.strip())
    if not match:
        return []
    found = [x.rstrip(".") for x in re.split(r"\s*,\s*|\s+or\s+", match.group(1).strip()) if x.rstrip(".")]
    return found if len(found) >= 2 and all(len(x) <= 16 for x in found) and len(set(found)) == len(found) else []


def _placeholder(p: dict) -> str:
    return "|".join(p.get("choices") or []) or p.get("name") or "?"


def usage_line(tool: str, command: dict) -> str:
    parts = [tool, command["name"] or "?"]
    for p in command["parameters"]:
        if p["kind"] == "argument":
            parts.append(f"<{_placeholder(p)}>")
    for p in command["parameters"]:
        if p["kind"] == "value":
            parts.append(f"[--{p['name'] or '?'} <{_placeholder(p)}>]")
        elif p["kind"] != "argument":
            parts.append(f"[--{p['name'] or '?'}]")
    return " ".join(parts)


def build_spec(parts_md: str, names: object, kinds: object, owners: object) -> dict:
    """The specification, from the kit and the three answers. Text is copied from the kit, never from a model.
    A badly spelled name is tidied and counted. An answer about a line that does not exist is ignored and counted.
    Two different answers about one line are a conflict: listed, never silently settled for a kind.
    An F line whose kind or command is unknown is left out of every command and listed under "unsettled".
    Every command also gets --help and --json (unless the brief has its own option named json)."""
    tool, commands, options = _parts(parts_md)
    tidied = ignored = 0
    conflicts: list[str] = []
    name_of: dict[str, str] = {}
    for row in _rows(names, "names"):
        line = row.get("line")
        if line not in commands and line not in options:
            ignored += 1
            continue
        name = tidy_name(row.get("name"))
        if name == "unknown":
            name = ""
        if name and line in name_of and name_of[line] != name:
            conflicts.append(f"{line} was given two names: {name_of[line]} and {name}")
        elif name and line not in name_of:
            name_of[line] = name
            tidied += name != row.get("name")
    kind_of: dict[str, str] = {}
    for row in _rows(kinds, "kinds"):
        line, kind = row.get("line"), str(row.get("kind", "")).strip().lower()
        kind = kind if kind in KINDS else "unknown"
        if line not in options:
            ignored += line != "F0"
        elif line in kind_of and kind_of[line] != kind:
            conflicts.append(f"{line} was given two kinds")
            kind_of[line] = "unknown"
        elif line not in kind_of:
            kind_of[line] = kind
    owned: dict[str, list[str]] = {label: [] for label in options}
    for row in _rows(owners, "pairs"):
        option, command = row.get("option"), row.get("command")
        if option in options and isinstance(command, str) and command.strip().lower() == "unknown":
            continue  # an honest "the lines do not say": the option stays unplaced
        if option not in options or (command != "C0" and command not in commands):
            ignored += option != "F0"
            continue
        for target in (list(commands) if command == "C0" else [command]):
            if target not in owned[option]:
                owned[option].append(target)

    def parameter(f: str) -> dict:
        about, kind = options[f], kind_of.get(f, "unknown")
        choices = choices_in(about) if kind in ("argument", "value") else []
        # a line that speaks of a file, folder or path, and does not list its allowed values, takes a path
        return {"id": f, "name": name_of.get(f, ""), "kind": kind, "about": about, "choices": choices,
                "takes_path": bool(_PATHISH.search(about)) and not choices}

    settled = [f for f in options if kind_of.get(f, "unknown") in KINDS and owned[f]]
    spec_commands = []
    for label, text in commands.items():
        command = {"id": label, "name": name_of.get(label, ""), "summary": text,
                   "parameters": [parameter(f) for f in settled if label in owned[f]]}
        command["usage"] = usage_line(tool, command)
        spec_commands.append(command)
    unsettled = []
    for f in options:
        why = ([] if kind_of.get(f, "unknown") in KINDS else ["its kind is not settled"]) + ([] if owned[f] else ["its command is not settled"])
        if why:
            unsettled.append({"id": f, "name": name_of.get(f, ""), "about": options[f], "why": " and ".join(why)})
    every = [{"name": "help", "about": HELP_ABOUT}]
    if "json" not in {name_of.get(f) for f in options}:
        every.append({"name": "json", "about": JSON_ABOUT})
    return {"tool": tool, "commands": spec_commands, "every_command": every, "unsettled": unsettled,
            "reads_xml": bool(_XML.search("\n".join(list(commands.values()) + list(options.values())))),
            "names_tidied": tidied, "answers_ignored": ignored, "conflicts": conflicts}


def _name_in_line(name: str, text: str) -> bool:
    low = text.lower()
    return any(len(word) >= 3 and word[:4] in low for word in name.split("-"))


def spec_gate(brief_md: str, parts_md: str, spec_text: str) -> dict:
    """The Design quest's gate. Stops on what a script cannot honestly repair: the specification does not follow
    from the kit, a name is missing or repeated or is `help`. Counts what the owner should look at: what is
    unsettled, conflicts, names whose words are not in their line, kinds that sit oddly with the line's own words."""
    try:
        spec = json.loads(spec_text)
    except ValueError:
        spec = None
    commands = spec.get("commands") if isinstance(spec, dict) else None
    if not isinstance(commands, list) or not commands or any(not isinstance(c, dict) for c in commands):
        return {"ok": False, "wrong": ["the specification has no commands"], "commands": 0, "options": 0, "unsettled": 0,
                "conflicts": 0, "answers_ignored": 0, "names_to_review": [], "kinds_to_review": [], "spec_sha256": _sha(spec_text)}
    wrong: list[str] = []
    tool, kit_c, kit_f = _parts(parts_md)
    source = set(_brief_lines(brief_md).values())
    for label, text in list(kit_c.items()) + list(kit_f.items()):
        if text not in source:
            wrong.append(f"{label} of the kit is not a line of the brief")
    if spec.get("tool") != tool:
        wrong.append("the tool name is not the kit's")
    if [(c.get("id"), c.get("summary")) for c in commands] != list(kit_c.items()):
        wrong.append("the commands are not the C lines of the kit")
    seen: dict[str, str] = {}
    placed: set = set()
    review_names, review_kinds = [], []
    for command in commands:
        cid, name = command.get("id"), command.get("name")
        if not name:
            wrong.append(f"{cid} has no name")
        elif name == "help":
            wrong.append(f"{cid} is named help, which the help text already uses")
        elif name in seen:
            wrong.append(f"{cid} and {seen[name]} are both named {name}")
        else:
            seen[name] = cid
        if name and not _name_in_line(name, str(command.get("summary", ""))):
            review_names.append(cid)
        inside: dict[str, str] = {}
        for p in command.get("parameters") or []:
            pid, pname, about = p.get("id"), p.get("name"), str(p.get("about", ""))
            placed.add(pid)
            if kit_f.get(pid) != about:
                wrong.append(f"{pid} is not an F line of the kit")
            if not pname:
                wrong.append(f"{pid} has no name")
            elif pname == "help":
                wrong.append(f"{pid} is named help, which the help text already uses")
            elif pname in inside and inside[pname] != pid:
                wrong.append(f"{pid} and {inside[pname]} are both named {pname} in {cid}")
            else:
                inside[pname] = pid
            if p.get("kind") not in KINDS:
                wrong.append(f"{pid} has no kind (argument, value or switch)")
            elif (p["kind"] == "argument") != bool(_MUST.search(about)) and pid not in review_kinds:
                review_kinds.append(pid)
            if pname and not _name_in_line(pname, about) and pid not in review_names:
                review_names.append(pid)
        try:
            if command.get("usage") != usage_line(tool, command):
                wrong.append(f"{cid}: the usage line is not what the parameters give")
        except (KeyError, TypeError):
            wrong.append(f"{cid}: the parameters are not complete")
    unsettled = [u.get("id") for u in spec.get("unsettled") or [] if isinstance(u, dict)]
    if placed & set(unsettled):
        wrong.append("an F line is both in a command and unsettled")
    if placed | set(unsettled) != set(kit_f):
        wrong.append("the F lines of the kit are not all accounted for")
    conflicts = spec.get("conflicts") if isinstance(spec.get("conflicts"), list) else []
    wrong = list(dict.fromkeys(wrong))
    return {"ok": not wrong, "wrong": wrong, "commands": len(commands), "options": len(kit_f), "unsettled": len(unsettled),
            "unsettled_lines": unsettled, "conflicts": len(conflicts), "answers_ignored": spec.get("answers_ignored", 0),
            "names_to_review": review_names, "kinds_to_review": review_kinds, "spec_sha256": _sha(spec_text)}


# -------------------------------------------------------------------------------------------------------- Help

def _tokens(line: str):
    try:
        return shlex.split(line)
    except ValueError:
        return None  # an unmatched quote: not a command line anyone could run


def hostile(text: str) -> bool:
    """A path that climbs out of its folder (../) or a character the shell acts on. Looked for, never run."""
    return any(_SHELL.search(token) or _CLIMB.search(token) for token in text.split())


def _every(spec: dict) -> list[str]:
    return [e.get("name") for e in spec.get("every_command") or [] if isinstance(e, dict) and e.get("name") != "help"]


def example_fits(tool: str, command: dict, line: str, every: tuple = ()) -> bool:
    """Does this example use this command the way the specification declares it? Nothing is run: tokens are compared.
    Refused: a flag nobody declared, a value outside the declared choices, a missing or extra argument, a
    placeholder left in, an unmatched quote, a path that climbs (../), a character the shell acts on."""
    tokens = _tokens(line.strip())
    if tokens is None or len(tokens) < 2 or tokens[0] != tool or tokens[1] != command.get("name"):
        return False
    if any(_SHELL.search(token) or _CLIMB.search(token) for token in tokens):
        return False
    declared = {p["name"]: p for p in command.get("parameters") or []}
    arguments = [p for p in command.get("parameters") or [] if p["kind"] == "argument"]
    given, used, i = [], set(), 2
    while i < len(tokens):
        token = tokens[i]
        if token.startswith("--"):
            name, eq, value = token[2:].partition("=")
            if name in every and name not in declared:
                if eq or name in used:
                    return False
                used.add(name)
                i += 1
                continue
            p = declared.get(name)
            if p is None or p["kind"] not in ("value", "switch") or name in used:
                return False
            used.add(name)
            if p["kind"] == "switch":
                if eq:
                    return False
            else:
                if not eq:
                    i += 1
                    if i >= len(tokens) or tokens[i].startswith("-"):
                        return False
                    value = tokens[i]
                if not value or (p.get("choices") and value not in p["choices"]):
                    return False
        elif token.startswith("-") and len(token) > 1 and not re.fullmatch(r"-\d+(?:\.\d+)?", token):
            return False  # short options are not declared anywhere
        else:
            given.append(token)
        i += 1
    if len(given) != len(arguments):
        return False
    return all(not p.get("choices") or value in p["choices"] for p, value in zip(arguments, given))


def _block_rows(command: dict) -> list[tuple[str, str]]:
    rows = [(f"<{_placeholder(p)}>", "(required) " + p["about"]) for p in command["parameters"] if p["kind"] == "argument"]
    for p in command["parameters"]:
        if p["kind"] == "value":
            rows.append((f"--{p['name']} <{_placeholder(p)}>", p["about"]))
        elif p["kind"] != "argument":
            rows.append((f"--{p['name']}", p["about"]))
    return rows


def _table(rows: list[tuple[str, str]]) -> list[str]:
    pad = max([len(left) for left, _ in rows] or [0]) + 2
    return [f"  {left.ljust(pad)}{right}" for left, right in rows]


def help_text(spec: dict, examples: str) -> str:
    """The help text, written from the specification. Descriptions are the brief's own lines. For each command the
    first example that fits the specification is used; when none fits, the command has no example line."""
    tool, commands = spec["tool"], spec["commands"]
    if not commands or any(not c.get("name") or any(not p.get("name") for p in c["parameters"]) for c in commands):
        raise ValueError("the specification has a command or option without a name")
    lines = [ln.strip() for ln in examples.replace("\r\n", "\n").split("\n") if ln.strip()]
    lines = [re.sub(r"^(?:[-*+]|\d+[.)]|\$|>)\s+", "", ln).strip("`") for ln in lines]
    every = tuple(_every(spec))
    out = [tool, "", f"Usage: {tool} <command> [arguments] [options]", "", "Commands:"]
    out += _table([(c["name"], c["summary"]) for c in commands])
    for c in commands:
        out += ["", f"Command: {c['usage']}"] + _table(_block_rows(c))
        fit = next((ln for ln in lines if example_fits(tool, c, ln, every)), None)
        if fit:
            out.append(f"  Example: {fit}")
    out += ["", "Every command:"] + _table([("--" + e["name"], e["about"]) for e in spec.get("every_command") or []])
    if spec.get("unsettled"):
        out += ["", "Not settled by the brief (left out above):"]
        out += _table([(u["id"], f"{u['why']}: {u['about']}") for u in spec["unsettled"]])
    return "\n".join(out) + "\n"


def _row(line: str) -> tuple[str, str]:
    parts = re.split(r"\s{2,}", line.strip(), maxsplit=1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def read_help(text: str) -> dict:
    """The help text read back into its parts, without looking at the specification."""
    found = {"top_usage": False, "sections": [], "summaries": [], "blocks": [], "every": [], "unsettled": []}
    section, block = None, None
    for raw in text.replace("\r\n", "\n").split("\n"):
        if not raw.strip():
            continue
        if not raw.startswith("  "):
            block = None
            if raw.startswith("Usage: "):
                found["top_usage"], section = True, None
            elif raw.startswith("Command: "):
                block = {"usage": raw[9:].strip(), "rows": [], "example": None}
                found["blocks"].append(block)
                section = "block"
            elif raw.strip() == "Commands:":
                section = "summaries"
            elif raw.strip() == "Every command:":
                section = "every"
            elif raw.startswith("Not settled by the brief"):
                section = "unsettled"
            else:
                section = None
            if section and section != "block":
                found["sections"].append(section)
        elif section == "block" and block is not None:
            if raw.strip().startswith("Example: "):
                block["example"] = raw.strip()[9:].strip()
            else:
                block["rows"].append(_row(raw))
        elif section in ("summaries", "every", "unsettled"):
            found[section].append(_row(raw))
    return found


def help_gate(spec_text: str, text: str) -> dict:
    """The Help quest's gate: the help has its sections; the summaries, every row of every command (with the value a
    flag takes), the flags of every command and the unsettled list are the specification's; no row twice; each
    usage line is what the specification gives; each example fits."""
    spec = json.loads(spec_text)
    tool, wrong = spec.get("tool"), []
    commands = spec.get("commands") or []
    by_usage = {c["usage"]: c for c in commands}
    got = read_help(text)
    every = tuple(_every(spec))
    if not got["top_usage"]:
        wrong.append("the help has no Usage line")
    if got["sections"].count("summaries") != 1 or got["summaries"] != [(c["name"], c["summary"]) for c in commands]:
        wrong.append("the Commands list is not the commands of the specification with their own lines")
    if got["sections"].count("every") != 1 or got["every"] != [("--" + e["name"], e["about"]) for e in spec.get("every_command") or []]:
        wrong.append("the Every command list is not the specification's")
    if got["unsettled"] != [(u["id"], f"{u['why']}: {u['about']}") for u in spec.get("unsettled") or []]:
        wrong.append("the Not settled list is not the specification's")
    blocks = got["blocks"]
    if len(blocks) != len(by_usage) or len({b["usage"] for b in blocks}) != len(blocks):
        wrong.append("the help does not have one block for each command of the specification")
    with_example = 0
    for block in blocks:
        command = by_usage.get(block["usage"])
        if command is None:
            wrong.append(f"the help has a command the specification does not: {block['usage'][:60]}")
            continue
        name, expected = command["name"], _block_rows(command)
        lefts = [left for left, _ in block["rows"]]
        if len(set(lefts)) != len(lefts):
            wrong.append(f"{name}: a flag or argument is listed twice")
        flags = lambda rows: sorted(left for left in rows if left.startswith("--"))  # noqa: E731
        if flags(set(lefts)) != flags([left for left, _ in expected]):
            wrong.append(f"{name}: the flags in the help are not the flags in the specification")
        arguments = lambda rows: sorted(row for row in rows if row[0].startswith("<"))  # noqa: E731
        if arguments(set(block["rows"])) != arguments(expected):
            wrong.append(f"{name}: the required arguments in the help are not those in the specification")
        if sorted(set(block["rows"])) != sorted(expected) and not any(line.startswith(name + ": the ") for line in wrong):
            wrong.append(f"{name}: a row of the help is not the specification's line")
        if block["usage"] != usage_line(tool, command):
            wrong.append(f"{name}: the usage line does not name every flag and required argument")
        if block["example"] is not None:
            with_example += 1
            if not example_fits(tool, command, block["example"], every):
                wrong.append(f"{name}: the example uses something the specification does not declare")
    return {"ok": not wrong, "wrong": wrong, "commands": len(blocks), "commands_with_example": with_example,
            "commands_without_example": len(blocks) - with_example, "help_sha256": _sha(text), "spec_sha256": _sha(spec_text)}


# ------------------------------------------------------------------------------------------------------- Check

def _compose(tool: str, command: dict, args: list[str], flags: dict[str, str]) -> str:
    parts = [tool, command["name"]] + [shlex.quote(a) for a in args]
    for name, value in flags.items():
        parts += ["--" + name] + ([shlex.quote(value)] if value is not None else [])
    return " ".join(parts)


def test_plan(spec: dict, help_txt: str) -> dict:
    """A test plan for a harness, written from the specification. Nothing is run: tests_run is always false.
    Per command: its example (when the help has one), the same with --json, --help, a missing required argument,
    an unknown flag, a value outside the declared choices, a path that climbs out of its folder for every
    parameter whose line speaks of a file, folder or path, and an XML file with an external entity when the
    brief mentions XML."""
    tool = spec["tool"]
    examples = {b["usage"]: b["example"] for b in read_help(help_txt)["blocks"]}
    json_flag = "json" in _every(spec)
    cases: list[dict] = []

    def add(command: dict, kind: str, run: str, expect: str) -> None:
        cases.append({"id": f"T{len(cases) + 1}", "command": command["id"], "kind": kind, "run": run, "expect": expect})

    path_ids = []
    for c in spec["commands"]:
        arguments = [p for p in c["parameters"] if p["kind"] == "argument"]
        example = examples.get(c["usage"])
        plain = ["sample-1"] * len(arguments)
        for i, p in enumerate(arguments):
            if p.get("choices"):
                plain[i] = p["choices"][0]
        if example:
            add(c, "example", example, "succeeds")
            if json_flag:
                add(c, "json-output", example + " --json", "succeeds and prints one valid JSON value")
        add(c, "help", f"{tool} {c['name']} --help", "prints the help for this command")
        if arguments:
            add(c, "missing-argument", f"{tool} {c['name']}", "refused: a required argument is missing")
        add(c, "unknown-flag", _compose(tool, c, plain, {"no-such-flag": None}), "refused: unknown option")
        for i, p in enumerate(arguments):
            if p.get("choices"):
                add(c, "bad-choice", _compose(tool, c, plain[:i] + ["not-a-choice"] + plain[i + 1:], {}),
                    f"refused: {p['name']} must be one of {', '.join(p['choices'])}")
        for p in c["parameters"]:
            if p["kind"] == "value" and p.get("choices"):
                add(c, "bad-choice", _compose(tool, c, plain, {p["name"]: "not-a-choice"}),
                    f"refused: {p['name']} must be one of {', '.join(p['choices'])}")
        for i, p in enumerate(arguments):
            if p.get("takes_path"):
                path_ids.append(p["id"])
                add(c, "path-traversal", _compose(tool, c, plain[:i] + [OUTSIDE] + plain[i + 1:], {}),
                    "refused: the path leaves the working folder")
                if spec.get("reads_xml"):
                    add(c, "unsafe-xml", _compose(tool, c, plain[:i] + ["external-entity.xml"] + plain[i + 1:], {}),
                        "refused, or read without resolving the external entity the file declares")
        for p in c["parameters"]:
            if p["kind"] == "value" and p.get("takes_path"):
                path_ids.append(p["id"])
                add(c, "path-traversal", _compose(tool, c, plain, {p["name"]: OUTSIDE}), "refused: the path leaves the working folder")
    return {"tool": tool, "cases": cases, "test_count": len(cases), "tests_run": False,
            "path_parameters": sorted(set(path_ids)), "reads_xml": bool(spec.get("reads_xml"))}


def skill_md(spec: dict, help_txt: str) -> str:
    """SKILL.md for the designed command line, written from the specification. It says plainly that nothing was installed or run."""
    tool = spec["tool"]
    examples = {b["usage"]: b["example"] for b in read_help(help_txt)["blocks"]}
    names = ", ".join(c["name"] for c in spec["commands"])
    out = ["---", f"name: {tool}-cli",
           f"description: Command line designed for {tool} ({names}). Designed on paper from a tool brief; not installed and not run.",
           "---", "", f"# {tool} command line", "",
           "Status: designed only. This command line was not installed and no command here was run.", "", "## Commands"]
    for c in spec["commands"]:
        out += ["", f"### {tool} {c['name']}", "", c["summary"], "", f"Usage: `{c['usage']}`"]
        out += [f"- `{left}`: {right}" for left, right in _block_rows(c)]
        if examples.get(c["usage"]):
            out.append(f"Example: `{examples[c['usage']]}`")
    out += ["", "## Every command", ""] + [f"- `--{e['name']}`: {e['about']}" for e in spec.get("every_command") or []]
    if spec.get("unsettled"):
        out += ["", "## Not settled by the brief", ""] + [f"- {u['id']} ({u['why']}): {u['about']}" for u in spec["unsettled"]]
    return "\n".join(out) + "\n"


def leaks(*texts: str) -> dict:
    """Five patterns: a private key block, a cloud access key, a vendor API token, a bearer token, a password or
    key assignment. It is not a general credential detector."""
    found = [name for name, pattern in _SECRETS if any(pattern.search(text) for text in texts)]
    return {"leaks": len(found), "kinds": found, "files_scanned": len(texts)}  # kinds only: the matched text is never written out


def check_gate(spec_text: str, help_txt: str, skill: str, plan_text: str) -> dict:
    """The Check quest's gate. No credential-shaped text in the three files. The test plan covers every command and was not run; every parameter that takes a
    path has a climbing-path case; a brief that mentions XML has an external-entity case; no example line
    teaches a climbing path or a shell character; SKILL.md names every usage line and says nothing was
    installed."""
    spec = json.loads(spec_text)
    wrong: list[str] = []
    try:
        plan = json.loads(plan_text)
    except ValueError:
        plan = None
    found = leaks(help_txt, skill, plan_text)
    if found["leaks"]:
        wrong.append("credential-shaped text was found: " + ", ".join(found["kinds"]))
    commands = spec.get("commands") or []
    cases = plan.get("cases") if isinstance(plan, dict) else None
    if not isinstance(cases, list) or any(not isinstance(c, dict) for c in cases):
        cases = []
        wrong.append("the test plan has no list of cases")
    if not isinstance(plan, dict) or plan.get("tests_run") is not False:
        wrong.append("the test plan does not say that no test was run")
    if isinstance(plan, dict) and plan.get("test_count") != len(cases):
        wrong.append("test_count is not the number of cases")
    has = {(c.get("command"), c.get("kind")) for c in cases}
    examples = {b["usage"]: b["example"] for b in read_help(help_txt)["blocks"]}
    json_flag = "json" in _every(spec)
    paths = 0
    for c in commands:
        if (c["id"], "help") not in has or (c["id"], "unknown-flag") not in has:
            wrong.append(f"{c['name']}: the test plan has no help case or no unknown-flag case")
        if any(p["kind"] == "argument" for p in c["parameters"]) and (c["id"], "missing-argument") not in has:
            wrong.append(f"{c['name']}: no case for a missing required argument")
        if examples.get(c["usage"]) and json_flag and (c["id"], "json-output") not in has:
            wrong.append(f"{c['name']}: no case for --json")
        takes = [p for p in c["parameters"] if p.get("takes_path") and p["kind"] in ("argument", "value")]
        paths += len(takes)
        climbing = [x for x in cases if x.get("command") == c["id"] and x.get("kind") == "path-traversal" and hostile(str(x.get("run", "")))]
        if len(climbing) < len(takes):
            wrong.append(f"{c['name']}: a parameter takes a path and has no climbing-path case")
        if spec.get("reads_xml") and takes and (c["id"], "unsafe-xml") not in has:
            wrong.append(f"{c['name']}: the brief mentions XML and there is no external-entity case")
        if f"`{c['usage']}`" not in skill:
            wrong.append(f"{c['name']}: SKILL.md does not have its usage line")
    taught = [e for e in examples.values() if e and hostile(e)]
    taught += [str(x.get("run", "")) for x in cases if x.get("kind") in ("example", "json-output") and hostile(str(x.get("run", "")))]
    if taught:
        wrong.append("an example teaches a path that climbs out of its folder or a character the shell acts on")
    if not skill.startswith("---\nname: ") or "not installed" not in skill:
        wrong.append("SKILL.md has no front matter or does not say that nothing was installed")
    return {"ok": not wrong, "wrong": wrong, "test_count": len(cases), "tests_run": False, "path_parameters": paths,
            "hostile_cases": sum(1 for x in cases if x.get("kind") in ("path-traversal", "unsafe-xml")),
            "reads_xml": bool(spec.get("reads_xml")), "json_flag": json_flag, "skill_written": "## Commands" in skill,
            "leaks": found["leaks"], "kinds": found["kinds"], "files_scanned": found["files_scanned"], "help_sha256": _sha(help_txt), "spec_sha256": _sha(spec_text)}


# -------------------------------------------------------------------------------------------------- Level gate

def receipt(task: str, help_txt: str, parts_check: object, spec_check: object, help_check: object, check: object,
            spot: object) -> dict:
    """The level gate. `ready` is computed: every quest gate passed, the gates looked at the very files in hand
    (their hashes agree), nothing is unsettled or in conflict, every command has an example, no leaks.
    `ready: false` is a finding for the owner, listed under `findings`; it is not a fault of the run.
    The second look and the script's own marks are reported under `marks` and change nothing."""
    def get(obj: object, key: str, default: object) -> object:
        return obj.get(key, default) if isinstance(obj, dict) else default

    def labels(value: object) -> list:
        return [x for x in value if isinstance(x, str)][:32] if isinstance(value, list) else []

    gates = {"find": get(parts_check, "ok", None), "design": get(spec_check, "ok", None),
             "help": get(help_check, "ok", None), "check": get(check, "ok", None)}
    complete = all(isinstance(value, bool) for value in gates.values()) and isinstance(spot, dict)
    help_sha = _sha(help_txt)
    bound = (help_sha == get(help_check, "help_sha256", "") == get(check, "help_sha256", "")
             and get(spec_check, "spec_sha256", "-") == get(help_check, "spec_sha256", "") == get(check, "spec_sha256", ""))
    leaked = get(check, "leaks", -1)
    unsettled, conflicts = get(spec_check, "unsettled", -1), get(spec_check, "conflicts", -1)
    without = get(help_check, "commands_without_example", -1)
    findings = []
    for name, value in gates.items():
        if value is not True:
            findings.append(f"the {name} gate did not pass")
    if not bound:
        findings.append("the gates did not check the help text and specification this receipt was handed")
    not_asked = labels(get(parts_check, "not_asked", []))
    if not_asked:
        findings.append("lines of the brief had no slot and were never asked about: " + ", ".join(not_asked))
    if unsettled != 0:
        findings.append(f"{unsettled} of the things the user gives or chooses are not settled by the brief: "
                        + ", ".join(labels(get(spec_check, "unsettled_lines", []))))
    if conflicts != 0:
        findings.append(f"{conflicts} lines were given two different answers")
    if without != 0:
        findings.append(f"{without} commands have no example that fits the specification")
    if leaked != 0:
        findings.append("credential-shaped text was found")
    covers = get(spot, "covers", "")
    request = task.lower()
    stated = [tier for tier in TIERS if tier in request]
    return {"commands": get(spec_check, "commands", 0), "options": get(spec_check, "options", 0),
            "commands_with_example": get(help_check, "commands_with_example", 0), "commands_without_example": without,
            "help_lines": len([ln for ln in help_txt.split("\n") if ln.strip()]),
            "test_count": get(check, "test_count", 0), "skill_written": get(check, "skill_written", False) is True,
            "json_flag": get(check, "json_flag", False) is True, "leaks": leaked,
            "gates": gates, "bound": bound, "complete": complete, "findings": findings,
            "slot_answers": get(parts_check, "answers", {}), "slots_empty": get(parts_check, "slots_empty", 0), "not_asked": not_asked,
            "marks": {"brief_lines_named_nothing": labels(get(parts_check, "lines_none", [])),
                      "names_to_review": labels(get(spec_check, "names_to_review", [])),
                      "kinds_to_review": labels(get(spec_check, "kinds_to_review", [])),
                      "answers_ignored": get(spec_check, "answers_ignored", 0)},
            "second_look": {"covers": covers if covers in ("yes", "no") else "unreadable",
                            "actions_without_a_command": labels(get(spot, "lines", [])) if covers == "no" else []},
            "interface_choice": stated[0] if len(stated) == 1 else "not stated",
            "ready": bool(complete and not findings), "installed": False, "executed": False, "tests_run": False, "gui_used": False}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station, outputs = contract.get("station_id"), contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each cli step writes one file")

    def text(path: str) -> str:
        return (incoming / path).read_text(encoding="utf-8")

    def data(path: str) -> object:
        return json.loads(text(path))

    def dump(obj: object) -> str:
        return json.dumps(obj, indent=1) + "\n"

    def answers() -> list:
        return [data(f"out/line-{n:02d}.json") for n in range(1, SLOTS + 1)]

    slot = re.fullmatch(r"cli-slot-(\d\d)", str(station))
    if station == "cli-number-brief":
        wrote = number_brief(text("in/tool-brief.md"))
    elif slot:
        wrote = slot_file(text("out/brief.md"), int(slot.group(1)))
    elif station == "cli-collect-commands":
        wrote = dump(collect_commands(text("out/brief.md"), answers()))
    elif station == "cli-collect-options":
        wrote = dump(collect_options(text("out/brief.md"), answers()))
    elif station == "cli-parts-gate":
        wrote = dump(parts_gate(text("in/tool-brief.md"), text("out/brief.md"), answers(), data("out/command-lines.json"),
                                data("out/option-lines.json")))
    elif station == "cli-kit":
        wrote = kit(text("out/brief.md"), data("out/command-lines.json"), data("out/option-lines.json"))
    elif station == "cli-collect-kinds":
        wrote = dump(collect_kinds(text("out/brief.md"), data("out/option-lines.json"), answers()))
    elif station == "cli-spec":
        wrote = dump(build_spec(text("out/parts.md"), data("out/names.json"), data("out/kinds.json"), data("out/owners.json")))
    elif station == "cli-spec-gate":
        wrote = dump(spec_gate(text("out/brief.md"), text("out/parts.md"), text("out/spec.json")))
    elif station == "cli-help":
        wrote = help_text(data("out/spec.json"), text("out/examples.txt"))
    elif station == "cli-help-gate":
        wrote = dump(help_gate(text("out/spec.json"), text("out/help.txt")))
    elif station == "cli-test-plan":
        wrote = dump(test_plan(data("out/spec.json"), text("out/help.txt")))
    elif station == "cli-skill":
        wrote = skill_md(data("out/spec.json"), text("out/help.txt"))
    elif station == "cli-leaks":
        wrote = dump(check_gate(text("out/spec.json"), text("out/help.txt"), text("out/SKILL.md"), text("out/test-plan.json")))
    elif station == "cli-receipt":
        wrote = dump(receipt(text("in/task.txt"), text("out/help.txt"), data("out/parts-check.json"), data("out/spec-check.json"),
                             data("out/help-check.json"), data("out/leak-check.json"), data("out/spot-covers.json")))
    else:
        raise ValueError("Station contract mismatch")
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(wrote, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
