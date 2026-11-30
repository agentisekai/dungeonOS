"""Offline deterministic steps of the Understand-Anything level. One file, nineteen script rooms; no model.

Why these are scripts (owner, 2026-11-28: "script first"; "a room points at stored text, it does not retype it";
"the gates should only be testing for the premise of the question that part is answering"; "i don't want to
fail work a simple script can fix"):

  understand-redact          hides credential-shaped text in the source before any room reads it
  understand-number          labels every line with its own line number (L1, L2, ...); the text is kept exactly
  understand-functions       lists the files, their imports and the functions (name, lines, parameters, note)
  understand-calls           works out what calls what and which file imports which: the graph
  understand-graph-gate      quest gate: the numbered file is the source, the graph matches the list, every link
                             is where it says, and no call the scan can see is missing
  understand-outline         one labelled line per function (F1, F2, ...): the kit of the "whole code" room
  understand-slot-1 .. -6    the code of one function each (most connected first; a function the request names
                             goes first). An empty slot starts with EMPTY-SLOT and carries its own answer
  understand-collect         the answers in one file; script fixes; an answer that names something that is not
                             in the code, or shares no word with it, is set aside as "unknown" with the reason
  understand-explain-gate    quest gate: every kit and the outline are true to the graph, each answer points
                             into its own function; marks (same sentence twice, a note repeated) are reported
  understand-assemble        pastes the explainer together; scan facts and model readings are labelled apart
  understand-leaks           counts credential-shaped text in the explainer; kinds only, never the text
  understand-writeup-gate    quest gate: the explainer holds every function, sentence, quoted line and link
  understand-label-explainer the explainer with a label on each line (X1, X2, ...) and one line of counted facts:
                             the kit of the second look
  understand-receipt         reads the three quest gates, the leak check and the second look's marks; "ready"
                             is computed here; nothing is changed or published

The scan is regular expressions, not a parser: Python "def" and JavaScript "function". It says so in its output.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

SLOTS = 6            # one kit room and one model room per slot; the number of rooms is fixed when the level is built
KIT_BYTES = 2400     # a model room's kit stays under about 3,000 bytes: this is counted in bytes, not lines
LINE_CUT = 160       # a longer line is cut, and the cut is marked
SENTENCE_CUT = 300
METHOD = "pattern scan (regular expressions), not a parser; calls made indirectly are not seen"
EMPTY = "EMPTY-SLOT"
EMPTY_ANSWER = {"known": "no", "lines": []}
CUT_MARK = " [line cut here]"

_SEP = re.compile(r"^={3,}\s*file:\s*(.+?)\s*={3,}\s*$", re.I)
_NUM = re.compile(r"^L(\d{1,4}):(?: (.*))?$")
_PYDEF = re.compile(r"^(\s*)(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(")
_JSDEF = re.compile(r"^(\s*)(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(")
_PY_FROM = re.compile(r"^\s*from\s+([\w.]+)\s+import\s+(.+?)\s*$")
_PY_IMPORT = re.compile(r"^\s*import\s+([\w.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w.]+(?:\s+as\s+\w+)?)*)\s*$")
_JS_IMPORT = re.compile(r"""^\s*import\b(?:(.*?)\bfrom\s+)?["']([^"']+)["']""")
_JS_REQUIRE = re.compile(r"""(?:(?:const|let|var)\s+([\w$]+)\s*=\s*)?require\(\s*["']([^"']+)["']\s*\)""")

_HID = r"(?!\[hidden: )"
_SECRETS = (
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("access_key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("api_token", re.compile(r"\b(?:(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}|(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{10,}|xox[abprs]-[A-Za-z0-9-]{10,})")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,})\b")),
    # a quoted value of any length, or an unquoted one that mixes letters and digits and is not a call or a lookup
    ("password_assignment", re.compile(
        r"(?i)\b(?:password|passwd|secret|api[_-]?key|token)\b[\"']?\s*[:=]\s*(?:"
        r"[\"']" + _HID + r"[^\"'\n]+[\"']"
        r"|(?=[^\s\"'()\[\].,;]*[0-9])(?=[^\s\"'()\[\].,;]*[A-Za-z])[^\s\"'()\[\].,;]{6,}(?![\w(\[]|\.\w))")),
)
PATTERNS = [name for name, _pattern in _SECRETS]
_KEY_END = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")


# ---------------------------------------------------------------- quest 1: read the code

def _split(source: str) -> list[str]:
    return source.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _hide_value(hit) -> str:
    """Keep the name and the sign, hide the value."""
    text = hit.group(0)
    return text[:re.search(r"[:=]", text).end()] + " [hidden: password_assignment]"


def redact(source: str) -> str:
    """Credential-shaped text becomes [hidden: kind]. The number of lines does not change, so every later label
    is still the line number of the owner's file. Over-hiding is the safe direction; the kinds are listed."""
    out, in_key = [], False
    for raw in _split(source):
        if in_key:
            in_key = not _KEY_END.search(raw)
            out.append("[hidden: private_key]")
            continue
        if _SECRETS[0][1].search(raw):
            in_key = not _KEY_END.search(raw)
            out.append("[hidden: private_key]")
            continue
        for name, pattern in _SECRETS[1:]:
            if name == "password_assignment":
                raw = pattern.sub(_hide_value, raw)
            else:
                raw = pattern.sub("[hidden: %s]" % name, raw)
        out.append(raw)
    return "\n".join(out)


def hidden_count(text: str) -> int:
    return len(re.findall(r"\[hidden: (?:%s)\]" % "|".join(PATTERNS), text))


def _expected_numbering(source: str) -> list[str]:
    raw_lines = _split(source)
    while raw_lines and not raw_lines[-1].strip():
        raw_lines.pop()
    out, in_file = [], False
    for number, raw in enumerate(raw_lines, 1):
        sep = _SEP.match(raw)
        if sep:
            out.append("# file: " + sep.group(1))
            in_file = True
            continue
        if not in_file:
            out.append("# file: source")
            in_file = True
        out.append("L%d: %s" % (number, raw) if raw else "L%d:" % number)
    return out


def number_source(source: str) -> str:
    """Every line gets the label of its own line number in the file the owner supplied, and keeps its text exactly
    (tabs, trailing spaces). A separator line ("=== file: name ===") becomes an unlabelled "# file: name" line:
    context, not something to point at. Labels stop at L9999 because a label has at most four digits."""
    out = _expected_numbering(source)
    labelled = [line for line in out if not line.startswith("# file: ")]
    if labelled and int(labelled[-1][1:].split(":")[0]) > 9999:
        raise ValueError("the source has more than 9,999 lines; labels stop at L9999")
    if not any(line.split(":", 1)[1].strip() for line in labelled):
        raise ValueError("the source has no lines of code")
    return "\n".join(out) + "\n"


def _files(numbered: str) -> list[dict]:
    files: list[dict] = []
    for raw in numbered.split("\n"):
        if raw.startswith("# file: "):
            files.append({"name": raw[8:].strip(), "lines": []})
            continue
        match = _NUM.match(raw)
        if match and files:
            files[-1]["lines"].append((int(match.group(1)), match.group(2) or ""))
    return [entry for entry in files if any(text.strip() for _n, text in entry["lines"])]


def _line_text(numbered: str) -> dict[int, str]:
    return {number: text for entry in _files(numbered) for number, text in entry["lines"]}


def _indent(text: str) -> int:
    text = text.expandtabs(4)
    return len(text) - len(text.lstrip(" "))


def _style(name: str, lines: list[tuple[int, str]]) -> str:
    if re.search(r"\.(?:js|jsx|mjs|cjs|ts|tsx)$", name, re.I):
        return "js"
    if re.search(r"\.pyw?$", name, re.I):
        return "py"
    python = sum(1 for _n, text in lines if _PYDEF.match(text))
    script = sum(1 for _n, text in lines if _JSDEF.match(text))
    return "js" if script > python else "py"


def _code_only(lines: list[tuple[int, str]], style: str) -> tuple[dict[int, str], set[int]]:
    """Each line with its strings emptied and its comments removed, and the set of lines that begin inside a
    string or a comment that runs over several lines. Calls and brackets are looked for in this, not in the text."""
    long_pairs = {'"""': '"""', "'''": "'''"} if style == "py" else {"/*": "*/", "`": "`"}
    comment = "#" if style == "py" else "//"
    code_of, inside, open_end = {}, set(), None
    for number, text in lines:
        if open_end:
            inside.add(number)
        code, at = "", 0
        while at < len(text):
            if open_end:
                close = text.find(open_end, at)
                if close < 0:
                    at = len(text)
                    break
                at = close + len(open_end)
                code += '""' if open_end != "*/" else " "
                open_end = None
                continue
            opener = next((mark for mark in long_pairs if text.startswith(mark, at)), None)
            if opener:
                open_end = long_pairs[opener]
                at += len(opener)
                continue
            char = text[at]
            if char in "\"'":
                close = at + 1
                while close < len(text) and text[close] != char:
                    close += 2 if text[close] == "\\" else 1
                code += '""'
                at = close + 1
                continue
            if text.startswith(comment, at):
                break
            code += char
            at += 1
        code_of[number] = code
    return code_of, inside


def _split_top(raw: str) -> list[str]:
    pieces, depth, piece = [], 0, ""
    for char in raw:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        if char == "," and depth == 0:
            pieces.append(piece)
            piece = ""
        else:
            piece += char
    return pieces + [piece]


def _params(raw: str) -> list[str]:
    found = []
    for piece in _split_top(raw):
        name = re.match(r"\s*(?:\*{1,2}|\.\.\.)?\s*([A-Za-z_$][\w$]*)", piece)
        if name:
            found.append(name.group(1))
    return found


def _signature(lines: list[tuple[int, str]], at: int, code_of: dict[int, str]) -> tuple[int, str]:
    """Where the signature ends (index into lines) and the text between its brackets, over as many lines as it takes."""
    depth, inner, started = 0, "", False
    for index in range(at, len(lines)):
        for char in code_of[lines[index][0]]:
            if char == "(":
                depth += 1
                if depth == 1 and not started:
                    started = True
                    continue
            elif char == ")":
                depth -= 1
                if depth == 0 and started:
                    return index, inner
            if started:
                inner += char
        inner += " "
    return at, inner


def _doc(lines: list[tuple[int, str]], start: int) -> tuple[str, int]:
    """The note a function or a file opens with (a Python docstring) and the index of its last line; ("", -1) if none."""
    for index in range(start, min(start + 3, len(lines))):
        stripped = lines[index][1].strip()
        if not stripped:
            continue
        for quote in ('"""', "'''"):
            if stripped.startswith(quote):
                rest = stripped[3:]
                if quote in rest:
                    return " ".join(rest.split(quote)[0].split())[:120], index
                words, last = rest, index
                for later in range(index + 1, len(lines)):
                    last = later
                    if quote in lines[later][1]:
                        words += " " + lines[later][1].split(quote)[0]
                        break
                    words += " " + lines[later][1]
                return " ".join(words.split())[:120], last
        return "", -1
    return "", -1


def _python_end(lines: list[tuple[int, str]], body: int, indent: int, inside: set[int], fallback: int) -> int:
    last = fallback
    for number, text in lines[body:]:
        if not text.strip() or number in inside:
            if number in inside:
                last = number
            continue
        if _indent(text) <= indent:
            break
        last = number
    return last


def _braces_end(lines: list[tuple[int, str]], at: int, code_of: dict[int, str]) -> int:
    depth, opened = 0, False
    for number, _text in lines[at:]:
        code = code_of[number]
        depth += code.count("{") - code.count("}")
        opened = opened or "{" in code
        if opened and depth <= 0:
            return number
    return lines[-1][0]


def _imports(text: str, number: int, style: str) -> list[dict]:
    line = "L%d" % number
    if style == "py":
        hit = _PY_FROM.match(text.split("#")[0])
        if hit:
            names = [piece.strip().split(" as ")[0].strip(" ()") for piece in hit.group(2).split(",")]
            return [{"name": hit.group(1), "line": line, "as": "", "names": [name for name in names if name]}]
        hit = _PY_IMPORT.match(text.split("#")[0])
        if hit:
            out = []
            for piece in hit.group(1).split(","):
                parts = piece.split()
                out.append({"name": parts[0], "line": line, "as": parts[2] if len(parts) == 3 else "", "names": []})
            return out
        return []
    hit = _JS_IMPORT.match(text)
    if hit:
        return [{"name": hit.group(2), "line": line, "as": "", "names": re.findall(r"[A-Za-z_$][\w$]*", (hit.group(1) or "").replace(" as ", " "))}]
    hit = _JS_REQUIRE.search(text)
    if hit:
        return [{"name": hit.group(2), "line": line, "as": hit.group(1) or "", "names": []}]
    return []


def functions(numbered: str) -> dict:
    """The files, their imports and their functions. Found by pattern; says so."""
    modules, found = [], []
    for entry in _files(numbered):
        lines = entry["lines"]
        style = _style(entry["name"], lines)
        code_of, inside = _code_only(lines, style)
        note, _last = _doc(lines, 0) if style == "py" else ("", -1)
        module = {"id": "M%d" % (len(modules) + 1), "path": entry["name"], "first": lines[0][0], "last": lines[-1][0],
                  "style": style, "doc": note, "imports": []}
        modules.append(module)
        for at, (number, text) in enumerate(lines):
            if number in inside:
                continue
            imported = _imports(text, number, style)
            if imported:
                module["imports"] += imported
                continue
            hit = _PYDEF.match(text) if style == "py" else _JSDEF.match(text)
            if not hit:
                continue
            sig_at, inner = _signature(lines, at, code_of)
            doc, doc_at = _doc(lines, sig_at + 1) if style == "py" else ("", -1)
            if style == "py":
                last = _python_end(lines, sig_at + 1, _indent(hit.group(1)), inside, lines[sig_at][0])
            else:
                last = _braces_end(lines, at, code_of)
            found.append({"id": "F%d" % (len(found) + 1), "name": hit.group(2), "module": module["id"], "first": number, "last": last,
                          "sig_last": lines[sig_at][0], "doc_last": lines[doc_at][0] if doc_at >= 0 else lines[sig_at][0],
                          "params": _params(inner), "doc": doc})
    if not found:
        raise ValueError("no function was found (the scan knows Python def and JavaScript function)")
    return {"method": METHOD, "modules": modules, "functions": found}


def _stem(path: str) -> str:
    return re.sub(r"\.[A-Za-z0-9]+$", "", path.replace("\\", "/").rsplit("/", 1)[-1])


def _mentions(code: str, names) -> list[tuple[str, str]]:
    """(what stands before the dot or "", name) for every known name followed by an opening bracket."""
    out = []
    for hit in re.finditer(r"(?<![\w$])((?:[A-Za-z_$][\w$]*\s*\.\s*)*)([A-Za-z_$][\w$]*)\s*\(", code):
        if hit.group(2) in names:
            chain = [part.strip() for part in hit.group(1).split(".") if part.strip()]
            out.append((chain[-1] if chain else "", hit.group(2)))
    return out


def _scan_lines(numbered: str, modules: list[dict], found: list[dict]):
    """Yield (module, line number, code without strings and comments) for every line that can hold a call."""
    by_name = {entry["name"]: entry["lines"] for entry in _files(numbered)}
    for module in modules:
        lines = by_name.get(module["path"], [])
        code_of, inside = _code_only(lines, module.get("style") or _style(module["path"], lines))
        signature = {n for f in found if f["module"] == module["id"] for n in range(f["first"], f.get("sig_last", f["first"]) + 1)}
        for number, _text in lines:
            if number in inside or number in signature or not code_of[number].strip():
                continue
            yield module, number, code_of[number]


def calls(numbered: str, listed: dict) -> dict:
    """The graph: which function calls which, which file imports which. A call is a known function's name
    followed by an opening bracket, in code that is not a string or a comment. A link the scan cannot be sure
    of (a call through an object, a name two files both define) is kept and marked "sure": false."""
    modules = [dict(module) for module in listed["modules"]]
    found = [dict(function, calls=[], called_by=[], may_call=[]) for function in listed["functions"]]
    edges, seen = [], set()
    by_name: dict[str, list[dict]] = {}
    for function in found:
        by_name.setdefault(function["name"], []).append(function)
    stems = {_stem(module["path"]): module["id"] for module in modules}

    def parts_of(name: str) -> list[str]:
        return [part for part in re.split(r"[./\\]", _stem(name) if "/" in name or name.startswith(".") else name) if part]

    def target_module(name: str):
        parts = parts_of(name)
        return (stems.get(parts[-1]) or stems.get(parts[0])) if parts else None

    alias, brings = {}, {}
    for module in modules:
        alias[module["id"]], brings[module["id"]] = {}, {}
        depends, external = [], []
        for imported in module.pop("imports"):
            target = target_module(imported["name"])
            if target and target != module["id"]:
                if target not in depends:
                    depends.append(target)
                alias[module["id"]][imported.get("as") or parts_of(imported["name"])[-1]] = target
                for name in imported.get("names") or []:
                    brings[module["id"]][name] = target
                if (module["id"], target, "imports") not in seen:
                    seen.add((module["id"], target, "imports"))
                    edges.append({"from": module["id"], "to": target, "kind": "imports", "line": imported["line"], "sure": True})
            elif imported["name"] not in external:
                external.append(imported["name"])
        module["depends_on"], module["external"] = depends, external

    def link(source: str, target: str, number: int, sure: bool) -> None:
        if (source, target, "calls") not in seen:
            seen.add((source, target, "calls"))
            edges.append({"from": source, "to": target, "kind": "calls", "line": "L%d" % number, "sure": sure})

    for module, number, code in _scan_lines(numbered, modules, found):
        inside = [function for function in found if function["module"] == module["id"]]
        holders = [function for function in inside if function["first"] < number <= function["last"]]
        owner = min(holders, key=lambda function: function["last"] - function["first"])["id"] if holders else module["id"]
        for before, name in _mentions(code, by_name):
            options = by_name[name]
            same = [function for function in options if function["module"] == module["id"]]
            if before:
                via = alias[module["id"]].get(before)
                there = [function for function in options if function["module"] == via]
                if there:
                    link(owner, there[0]["id"], number, True)
                elif before in ("self", "this", "cls") and same:
                    link(owner, same[0]["id"], number, True)
                else:
                    link(owner, (same or options)[0]["id"], number, False)
                continue
            brought = [function for function in options if function["module"] == brings[module["id"]].get(name)]
            if same:
                link(owner, same[0]["id"], number, True)
            elif brought:
                link(owner, brought[0]["id"], number, True)
            else:
                link(owner, options[0]["id"], number, len(options) == 1)
    by_id = {function["id"]: function for function in found}
    for edge in edges:
        if edge["kind"] != "calls":
            continue
        if not edge["sure"]:
            if edge["from"] in by_id:
                by_id[edge["from"]]["may_call"].append(edge["to"])
            continue
        by_id[edge["to"]]["called_by"].append(edge["from"])
        if edge["from"] in by_id:
            by_id[edge["from"]]["calls"].append(edge["to"])
    return {"method": METHOD, "modules": modules, "functions": found, "edges": edges}


_SAME = ("id", "name", "module", "first", "last", "sig_last", "doc_last", "params", "doc")


def graph_gate(source: str, clean: str, numbered: str, listed: dict, graph: dict) -> dict:
    """Quest gate. Is the numbered file the owner's source (with only credential-shaped text hidden), does the
    graph hold the listed functions unchanged, is every link where it says, and is every call the scan can see there?"""
    wrong = []
    blank = {"ok": False, "modules": 0, "functions": 0, "edges": 0, "unsure_links": 0, "hidden": 0}
    raw, shown = _split(source), _split(clean)
    if len(raw) != len(shown):
        wrong.append("the cleaned source does not have the same number of lines as the source")
    elif any(a != b and "[hidden: " not in b for a, b in zip(raw, shown)):
        wrong.append("the cleaned source differs from the source on a line where nothing was hidden")
    if leaks(clean)["leaks"]:
        wrong.append("credential-shaped text is still in the cleaned source")
    if numbered.rstrip("\n").split("\n") != _expected_numbering(clean):
        wrong.append("the numbered file is not the cleaned source line for line")
    modules = graph.get("modules") if isinstance(graph, dict) else None
    found = graph.get("functions") if isinstance(graph, dict) else None
    edges = graph.get("edges") if isinstance(graph, dict) else None
    if not isinstance(modules, list) or not isinstance(found, list) or not isinstance(edges, list) or not found or not modules:
        return dict(blank, wrong=wrong + ["the graph has no modules, functions or edges list"])
    text_of = _line_text(numbered)
    ids = [item.get("id") for item in modules + found]
    if len(set(ids)) != len(ids):
        wrong.append("an id is used twice")
    known, module_of = set(ids), {module["id"]: module for module in modules}
    listed_functions = listed.get("functions") or [] if isinstance(listed, dict) else []
    if [[f.get(key) for key in _SAME] for f in found] != [[f.get(key) for key in _SAME] for f in listed_functions]:
        wrong.append("the graph does not hold the same functions (name, lines, parameters, note) as the function list")
    if [(m.get("id"), m.get("path"), m.get("first"), m.get("last")) for m in modules] != \
            [(m.get("id"), m.get("path"), m.get("first"), m.get("last")) for m in (listed.get("modules") or [])]:
        wrong.append("the graph does not hold the same files as the function list")
    by_id = {}
    for function in found:
        home = module_of.get(function.get("module"))
        first, last = function.get("first"), function.get("last")
        if not home or not isinstance(first, int) or not isinstance(last, int) or not home["first"] <= first <= last <= home["last"]:
            wrong.append("%s does not lie inside its file" % function.get("id"))
            continue
        by_id[function["id"]] = function
        if not re.search(r"\b(?:def|function)\b[\s*]*" + re.escape(str(function.get("name"))) + r"\s*\(", text_of.get(first, "")):
            wrong.append("%s does not start at line L%d" % (function["id"], first))
        for other in function.get("calls", []) + function.get("called_by", []) + function.get("may_call", []):
            if other not in known:
                wrong.append("%s names %s, which is not declared" % (function["id"], other))
    for module in modules:
        for other in module.get("depends_on", []):
            if other not in module_of:
                wrong.append("%s depends on %s, which is not declared" % (module["id"], other))
    names = {function["id"]: function.get("name") for function in found}

    def holds(owner: str, number: int) -> bool:
        if owner in by_id:
            return by_id[owner]["first"] < number <= by_id[owner]["last"]
        return owner in module_of and module_of[owner]["first"] <= number <= module_of[owner]["last"]

    for edge in edges:
        if not isinstance(edge, dict) or edge.get("from") not in known or edge.get("to") not in known:
            wrong.append("a link ends at something that is not declared: %s" % json.dumps(edge)[:80])
            continue
        number = int(edge["line"][1:]) if re.fullmatch(r"L\d+", str(edge.get("line"))) else -1
        line = text_of.get(number)
        if line is None:
            wrong.append("a link points at a line that is not in the source: %s" % edge.get("line"))
        elif not holds(edge["from"], number):
            wrong.append("the link at %s is not inside %s" % (edge["line"], edge["from"]))
        elif edge.get("kind") == "calls":
            if edge["to"] not in names or not re.search(r"(?<![\w$])" + re.escape(names[edge["to"]]) + r"\s*\(", line):
                wrong.append("line %s does not call %s" % (edge["line"], names.get(edge["to"])))
        elif edge.get("kind") == "imports":
            if edge["to"] not in module_of or not re.search(r"\b(?:import|require)\b", line) or _stem(module_of[edge["to"]]["path"]) not in line:
                wrong.append("line %s does not import %s" % (edge["line"], edge["to"]))
        else:
            wrong.append("a link has no known kind: %s" % edge.get("kind"))
    # completeness: every call the scan can see has a link from the function (or file) that holds the line
    have = {(edge.get("from"), names.get(edge.get("to"))) for edge in edges if isinstance(edge, dict) and edge.get("kind") == "calls"}
    known_names = set(names.values())
    for module, number, code in _scan_lines(numbered, modules, list(by_id.values())):
        holders = [f for f in by_id.values() if f["module"] == module["id"] and f["first"] < number <= f["last"]]
        owner = min(holders, key=lambda f: f["last"] - f["first"])["id"] if holders else module["id"]
        for _before, name in _mentions(code, known_names):
            if (owner, name) not in have:
                wrong.append("line L%d calls %s and the graph has no link for it" % (number, name))
    for function in found:
        sure = [e["to"] for e in edges if isinstance(e, dict) and e.get("kind") == "calls" and e.get("sure") and e.get("from") == function.get("id")]
        back = [e["from"] for e in edges if isinstance(e, dict) and e.get("kind") == "calls" and e.get("sure") and e.get("to") == function.get("id")]
        if sorted(function.get("calls", [])) != sorted(sure) or sorted(function.get("called_by", [])) != sorted(back):
            wrong.append("%s lists calls that its links do not show" % function.get("id"))
    return {"ok": not wrong, "wrong": wrong[:20], "modules": len(modules), "functions": len(found), "edges": len(edges),
            "unsure_links": sum(1 for edge in edges if isinstance(edge, dict) and edge.get("sure") is False),
            "hidden": hidden_count(clean)}


def _passed(check: object, name: str) -> None:
    """A quest's first rooms read the gate of the quest before; they do not start on a gate that did not pass."""
    if not isinstance(check, dict) or check.get("ok") is not True:
        raise ValueError("the %s quest gate did not pass; this room does not start" % name)


# ---------------------------------------------------------------- quest 2: explain

def _names(graph: dict) -> dict[str, str]:
    names = {module["id"]: module["path"] for module in graph["modules"]}
    names.update({function["id"]: function["name"] for function in graph["functions"]})
    return names


def _listed(ids: list[str], names: dict[str, str]) -> str:
    return ", ".join(dict.fromkeys(names.get(item, item) for item in ids)) or "none"


def _outline_line(function: dict, names: dict[str, str]) -> str:
    says = ' Its own note says: "%s".' % function["doc"] if function["doc"] else ""
    return "%s: %s(%s), L%d to L%d.%s Calls: %s. Called by: %s." % (
        function["id"], function["name"], ", ".join(function["params"]), function["first"], function["last"], says,
        _listed(function["calls"], names), _listed(function["called_by"], names))


def outline(graph: dict) -> str:
    """One labelled line per function. Only the function lines carry labels; file lines are context."""
    names = _names(graph)
    out = ["Outline of some code. Found by a pattern scan."]
    for module in graph["modules"]:
        says = ' Its own note says: "%s".' % module["doc"] if module.get("doc") else ""
        out.append("# file: %s, lines L%d to L%d.%s Imports: %s." % (
            module["path"], module["first"], module["last"], says,
            ", ".join(module["external"] + [names[m] for m in module["depends_on"]]) or "none"))
        out += [_outline_line(function, names) for function in graph["functions"] if function["module"] == module["id"]]
    return "\n".join(out) + "\n"


def _focus(graph: dict, request: str) -> set[str]:
    """Functions the request names, or that live in a file the request names."""
    words = {word.rstrip(".") for word in re.findall(r"[A-Za-z_$][\w$.]*", request or "")}
    files = {module["id"] for module in graph["modules"] if module["path"] in words or module["path"].rsplit("/", 1)[-1] in words}
    return {function["id"] for function in graph["functions"] if function["name"] in words or function["module"] in files}


def ranked(graph: dict, request: str = "") -> list[dict]:
    """A function the request names first; then most connected first; the order in the file settles a tie."""
    order = {function["id"]: at for at, function in enumerate(graph["functions"])}
    focus = _focus(graph, request)
    return sorted(graph["functions"], key=lambda f: (f["id"] not in focus, -(len(set(f["calls"])) + len(set(f["called_by"]))), order[f["id"]]))


def _body(function: dict, text_of: dict[int, str]) -> list[int]:
    """The lines a purpose room may point at: the body, after the signature and the function's own note.
    A function with nothing after its signature has its signature lines instead."""
    after = [n for n in range(function.get("doc_last", function["first"]) + 1, function["last"] + 1) if text_of.get(n, "").strip()]
    return after or [n for n in range(function["first"], function.get("sig_last", function["first"]) + 1) if text_of.get(n, "").strip()]


def _kit_line(number: int, text: str) -> str:
    return "L%d: %s" % (number, text if len(text) <= LINE_CUT else text[:LINE_CUT] + CUT_MARK)


def slot(numbered: str, graph: dict, which: int, request: str = "") -> str:
    """The code of one function. Only its body lines carry labels. An empty slot is answered by this script."""
    picks = ranked(graph, request)
    if which > len(picks):
        return EMPTY + "\n" + json.dumps(EMPTY_ANSWER) + "\n"
    function, names, text_of = picks[which - 1], _names(graph), _line_text(numbered)
    by_id = {f["id"]: f for f in graph["functions"]}
    callees = []
    for other in dict.fromkeys(function["calls"]):
        callee = by_id[other]
        callees.append("%s(%s)%s" % (callee["name"], ", ".join(callee["params"]), ' - its note: "%s"' % callee["doc"] if callee["doc"] else ""))
    signature = " ".join(text_of.get(n, "").strip() for n in range(function["first"], function.get("sig_last", function["first"]) + 1))
    body = _body(function, text_of)
    head = ["One function from some code. Only the lines of its body carry labels.",
            "Function: %s (%s) in %s" % (function["name"], function["id"], names[function["module"]]),
            "Signature: %s" % signature[:LINE_CUT],
            "Its own note: %s" % (function["doc"] or "(none)"),
            "It calls: %s" % ("; ".join(callees) or "none"),
            "It is called by: %s" % _listed(function["called_by"], names)]
    shown, size = [], sum(len(line.encode()) + 1 for line in head) + 40
    for number in body:
        line = _kit_line(number, text_of[number])
        if shown and size + len(line.encode()) + 1 > KIT_BYTES:
            break
        shown.append(line)
        size += len(line.encode()) + 1
    more = " The rest is not shown." if len(shown) < len(body) else ""
    return "\n".join(head + ["Shown: %d of %d body lines.%s" % (len(shown), len(body), more)] + shown) + "\n"


_SLOT_HEAD = re.compile(r"(?m)^Function: (\S+) \((F\d+)\) in ")
_SHOWN = re.compile(r"(?m)^Shown: (\d+) of (\d+) body lines\.")
_KIT_LABELLED = re.compile(r"(?m)^(L\d{1,4}): (.*)$")
_BACKTICK = re.compile(r"`([^`\n]{1,80})`")
_CALLED = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s?\(")
_SNAKE = re.compile(r"(?<![\w$])([A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)(?![\w$])")
_DOTTED = re.compile(r"(?<![\w$.])([A-Za-z_]\w+(?:\.[A-Za-z_]\w+)+)(?![\w$])")
_ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|cf|approx|incl|no)\.)$", re.I)
_STOP = set("""a an the it its this that these those and or but of to for from in on at by with into onto over under as is are was be been
being then than them their they there here each every all any some one two three which what when where who how will would can could
should may might does do did done not no so such if else while using used use uses via also only just very more most other another
function functions code program script method thing things something given whether out up off about between through per yes""".split())


def not_in_code(sentence: str, code: str) -> list[str]:
    """Things a sentence names the way code is named (in backticks, with a bracket, with an underscore, or
    dotted) that do not appear anywhere in the code."""
    named = [match.strip().rstrip("()").strip() for match in _BACKTICK.findall(sentence)]
    named += _CALLED.findall(sentence) + _SNAKE.findall(sentence) + _DOTTED.findall(sentence)
    return list(dict.fromkeys(name for name in named if name and name not in code))


def _words(text: str) -> set[str]:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return {word.lower() for word in re.findall(r"[A-Za-z]{3,}", spaced)} - _STOP


def shared_words(sentence: str, code: str) -> list[str]:
    """Words of the sentence that the code also has, counting a shared stem (reads / read, rows / row).
    None at all means the sentence could have been written without looking at the code."""
    have = _words(code)
    out = []
    for word in sorted(_words(sentence)):
        for other in have:
            need = min(4, len(word), len(other))
            if word[:need] == other[:need] and (word.startswith(other[:need])):
                out.append(word)
                break
    return out


def _sentence(value: object) -> tuple[str, list[str]]:
    """One sentence, tidied; and what the tidying did, so nothing is cut without saying so."""
    text = " ".join(value.split()) if isinstance(value, str) else ""
    notes, first = [], text
    for hit in re.finditer(r"(?<=[.!?])\s+(?=[A-Z])", text):
        if _ABBREVIATION.search(text[:hit.start()]):
            continue
        first = text[:hit.start()]
        notes.append("a second sentence was dropped")
        break
    if len(first) > SENTENCE_CUT:
        first = first[:SENTENCE_CUT].rsplit(" ", 1)[0] + " ..."
        notes.append("cut at %d characters" % SENTENCE_CUT)
    return first, notes


def _clean(answer: object, key: str, about: str, code: str) -> dict:
    """One answer, checked. `about` is the text the sentence must share a word with; `code` is all the code."""
    answer = answer if isinstance(answer, dict) else {}
    original = " ".join(answer[key].split()) if isinstance(answer.get(key), str) else ""
    lines = [label for label in (answer.get("lines") or []) if isinstance(label, str)] if isinstance(answer.get("lines"), list) else []
    said, notes = _sentence(original)
    out = {"sentence": "unknown", "lines": [], "changed": "", "tidied": notes, "original": ""}
    if answer.get("known") == "no" or not said or said.strip(". ").lower() == "unknown":
        return dict(out, tidied=[])
    reason = ""
    if leaks(said)["leaks"]:
        reason, original = "the answer held credential-shaped text", "(not kept)"
    elif not_in_code(said, code):
        reason = "the answer named something that is not in the code: " + ", ".join(not_in_code(said, code)[:5])
    elif not shared_words(said, about):
        reason = "no word of the answer is in the code it is about"
    if reason:
        return dict(out, changed=reason, original=original, tidied=notes)
    return {"sentence": said, "lines": lines, "changed": "", "tidied": notes, "original": original if notes else ""}


def _same_text(left: str, right: str) -> bool:
    squash = lambda text: re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    return bool(squash(left)) and squash(left) == squash(right)


def collect(numbered: str, kits: list[str], overview: object, purposes: list[object]) -> dict:
    """The answers in one file. Script fixes: spare spaces, a second sentence, a sentence over 300 characters
    (each reported, with the original kept). An answer that holds credential-shaped text, names something that
    is not in the code, or shares no word with the code it is about is set aside as "unknown", reason kept.
    An empty slot has no answer and is listed as empty. Each kit is compared with the numbered source."""
    text_of = _line_text(numbered)
    code = "\n".join(text_of.values())
    whole = _clean(overview, "summary", code, code)
    out, empty = [], []
    for at, (kit, answer) in enumerate(zip(kits, purposes), 1):
        if kit.startswith(EMPTY + "\n") or kit.strip() == EMPTY:
            empty.append(at)
            continue
        head, shown = _SLOT_HEAD.search(kit), _SHOWN.search(kit)
        labelled = _KIT_LABELLED.findall(kit)
        true = bool(head and shown and labelled) and all(
            text == _kit_line(int(label[1:]), text_of.get(int(label[1:]), "\x00"))[len(label) + 2:] for label, text in labelled)
        about = "\n".join(line for line in kit.split("\n") if line.startswith(("Signature: ", "Its own note: ")) or _KIT_LABELLED.match(line))
        item = _clean(answer, "purpose", about, code)
        note = (re.search(r"(?m)^Its own note: (.*)$", kit) or [None, ""])[1]
        item.update(slot=at, function=head.group(2) if head else "", name=head.group(1) if head else "",
                    kit_lines=[label for label, _text in labelled], kit_true=true,
                    shown=int(shown.group(1)) if shown else 0, of=int(shown.group(2)) if shown else 0,
                    repeats_note=item["sentence"] != "unknown" and _same_text(item["sentence"], note))
        out.append(item)
    everything = [whole] + out
    return {"overview": whole, "purposes": out, "empty_slots": empty,
            "unknown": sum(1 for item in everything if item["sentence"] == "unknown"),
            "replaced_by_unknown": sum(1 for item in everything if item["changed"]),
            "tidied": sum(1 for item in everything if item["tidied"])}


def explain_gate(answers: dict, graph: dict, outline_text: str, request: str = "") -> dict:
    """Quest gate. The outline and every kit are true to the graph, the kits are the right functions in the
    right order, and each answer points into its own function. What only a reader could judge is reported as a
    mark and does not stop anything: the same sentence given to two functions, a sentence that repeats the
    function's own note, a summary that points at every function, every answer unknown."""
    wrong = []
    answers = answers if isinstance(answers, dict) else {}
    found = {function["id"]: function for function in graph.get("functions", [])}
    names = _names(graph)
    lines = [line for line in outline_text.split("\n") if re.match(r"F\d+: ", line)]
    if lines != [_outline_line(function, names) for function in graph["functions"]]:
        wrong.append("the outline's function lines are not the functions of the graph")
    whole, purposes = answers.get("overview") or {}, answers.get("purposes") or []
    if whole.get("sentence") not in (None, "", "unknown") and (not whole.get("lines") or any(label not in found for label in whole["lines"])):
        wrong.append("the summary does not point at functions that are in the graph")
    want = [function["id"] for function in ranked(graph, request)[:SLOTS]]
    if [item.get("function") for item in purposes] != want:
        wrong.append("the kits are not the %d functions that should be asked about, in order" % len(want))
    if answers.get("empty_slots") != list(range(len(want) + 1, SLOTS + 1)):
        wrong.append("the empty slots are not the slots after the last function")
    for item in purposes:
        function = found.get(item.get("function"))
        if not function:
            continue
        if item.get("name") != function["name"] or not item.get("kit_true"):
            wrong.append("the kit of %s is not that function's code as the numbered source has it" % function["name"])
        inside = {"L%d" % number for number in range(function["first"], function["last"] + 1)}
        if not set(item.get("kit_lines") or []) <= inside:
            wrong.append("the kit of %s holds lines of something else" % function["name"])
        if item.get("sentence") != "unknown" and (not item.get("lines") or not set(item["lines"]) <= set(item.get("kit_lines") or [])):
            wrong.append("the purpose of %s does not point at lines of its own kit" % function["name"])
    said: dict[str, list[str]] = {}
    for item in purposes:
        if item.get("sentence") not in (None, "", "unknown"):
            said.setdefault(re.sub(r"[^a-z0-9]+", " ", item["sentence"].lower()).strip(), []).append(item.get("name"))
    everything = [whole] + purposes
    explained = sum(1 for item in everything if item.get("sentence") not in (None, "", "unknown"))
    asked = {item.get("function") for item in purposes}
    return {"ok": not wrong, "wrong": wrong, "explained": explained, "unknown": len(everything) - explained,
            "replaced_by_unknown": int(answers.get("replaced_by_unknown") or 0), "tidied": int(answers.get("tidied") or 0),
            "asked": len(purposes), "empty_slots": len(answers.get("empty_slots") or []),
            "not_asked": [function["name"] for function in graph["functions"] if function["id"] not in asked],
            "marks": {"same_purpose": [group for group in said.values() if len(group) > 1],
                      "repeats_own_note": [item.get("name") for item in purposes if item.get("repeats_note")],
                      "summary_points_at_every_function": len(found) > 1 and set(whole.get("lines") or []) == set(found),
                      "partly_shown": [item.get("name") for item in purposes if item.get("shown", 0) < item.get("of", 0)],
                      "nothing_explained": explained == 0}}


# ---------------------------------------------------------------- quest 3: write it up

def _function_line(function: dict, names: dict[str, str]) -> str:
    says = ' Its own note says: "%s".' % function["doc"] if function["doc"] else ""
    may = " May call (not certain): %s." % _listed(function.get("may_call") or [], names) if function.get("may_call") else ""
    return "- %s(%s) in %s, lines %d to %d.%s Calls: %s. Called by: %s.%s" % (
        function["name"], ", ".join(function["params"]), names[function["module"]], function["first"], function["last"], says,
        _listed(function["calls"], names), _listed(function["called_by"], names), may)


def _edge_line(edge: dict, names: dict[str, str]) -> str:
    verb = "imports" if edge["kind"] == "imports" else "calls" if edge.get("sure", True) else "may call (not certain)"
    return "- %s %s %s (%s)" % (names[edge["from"]], verb, names[edge["to"]], edge["line"])


def _quoted(label: str, text_of: dict[int, str]) -> str:
    return "      %s: %s" % (label, text_of.get(int(label[1:]), "").strip()[:LINE_CUT])


def assemble(numbered: str, graph: dict, answers: dict) -> str:
    """The explainer, pasted together. What the scan found and what a model read into it are labelled apart."""
    names, text_of = _names(graph), _line_text(numbered)
    whole = answers["overview"]
    purpose = {item["function"]: item for item in answers["purposes"]}
    out = ["# What this code is for", ""]
    if whole["sentence"] == "unknown":
        out.append("Unknown." + (" (A model's sentence was set aside: %s.)" % whole["changed"] if whole.get("changed") else ""))
    else:
        out.append(whole["sentence"] + " (A model's reading of the outline, pointing at: %s. Inferred, not confirmed.)" % _listed(whole["lines"], names))
    out += ["", "## Files (found by the scan)", ""]
    for module in graph["modules"]:
        says = ' Its own note says: "%s".' % module["doc"] if module.get("doc") else ""
        out.append("- %s: lines %d to %d.%s Imports from outside: %s. Depends on: %s." % (
            module["path"], module["first"], module["last"], says, ", ".join(module["external"]) or "none", _listed(module["depends_on"], names)))
    out += ["", "## Functions (found by the scan)", ""]
    for function in graph["functions"]:
        out.append(_function_line(function, names))
        item = purpose.get(function["id"])
        if not item:
            out.append("  - Purpose: not asked.")
        elif item["sentence"] == "unknown":
            out.append("  - Purpose: unknown." + (" (A model's sentence was set aside: %s.)" % item["changed"] if item.get("changed") else ""))
        else:
            partly = " (The model saw %d of its %d body lines.)" % (item["shown"], item["of"]) if item.get("shown", 0) < item.get("of", 0) else ""
            out.append("  - Purpose (inferred by a model): " + item["sentence"] + partly)
            out += [_quoted(label, text_of) for label in dict.fromkeys(item["lines"])]
    out += ["", "## What calls what (found by the scan)", ""]
    out += [_edge_line(edge, names) for edge in graph["edges"]] or ["- nothing calls anything"]
    hidden = hidden_count("\n".join(text_of.values()))
    asked = len(answers["purposes"])
    out += ["", "## How this was made", "",
            "- Files, functions and links: " + METHOD + ".",
            "- Purposes: a model read %d of the %d functions, one each (at most %d; a function the request names first, then the most connected), "
            "and pointed at the lines shown." % (asked, len(graph["functions"]), SLOTS),
            "- Hidden before any room read the source: %d piece(s) of credential-shaped text, shown as [hidden: kind]." % hidden,
            "- Nothing in the source was changed. Nothing was run."]
    return "\n".join(out) + "\n"


def leaks(text: str) -> dict:
    """How many pieces of credential-shaped text, and of which kinds. The matched text is never written out."""
    counts = {name: len(pattern.findall(text)) for name, pattern in _SECRETS}
    return {"leaks": sum(counts.values()), "kinds": [name for name, count in counts.items() if count], "patterns": PATTERNS}


def writeup_gate(numbered: str, graph: dict, answers: dict, explainer: str, leak_check: object) -> dict:
    """Quest gate. Does the explainer follow from the graph and the answers: every function, every sentence
    under its own function, every quoted line as the source has it, every link, and nothing credential-shaped?"""
    wrong, names, text_of = [], _names(graph), _line_text(numbered)
    lines = explainer.split("\n")
    for heading in ("# What this code is for", "## Files (found by the scan)", "## Functions (found by the scan)",
                    "## What calls what (found by the scan)", "## How this was made"):
        if lines.count(heading) != 1:
            wrong.append("the part '%s' is not there exactly once" % heading)
    purpose = {item["function"]: item for item in answers.get("purposes") or []}
    for function in graph["functions"]:
        row = _function_line(function, names)
        if lines.count(row) != 1:
            wrong.append("the line of %s is not there exactly once" % function["name"])
            continue
        after = lines[lines.index(row) + 1] if lines.index(row) + 1 < len(lines) else ""
        item = purpose.get(function["id"])
        if not item:
            good = after == "  - Purpose: not asked."
        elif item["sentence"] == "unknown":
            good = after.startswith("  - Purpose: unknown.")
        else:
            good = after.startswith("  - Purpose (inferred by a model): " + item["sentence"])
            at = lines.index(row) + 2
            for label in dict.fromkeys(item["lines"]):
                if at >= len(lines) or lines[at] != _quoted(label, text_of):
                    wrong.append("a line quoted under %s is not the source's line %s" % (function["name"], label))
                at += 1
        if not good:
            wrong.append("what stands under %s is not its answer" % function["name"])
    if sum(1 for line in lines if line.startswith("  - Purpose")) != len(graph["functions"]):
        wrong.append("there is not exactly one purpose line per function")
    whole = (answers.get("overview") or {}).get("sentence")
    if whole and whole != "unknown" and not any(line.startswith(whole + " (A model's reading") for line in lines):
        wrong.append("the summary sentence is not in the explainer")
    for edge in graph["edges"]:
        if _edge_line(edge, names) not in lines:
            wrong.append("a link is missing: %s" % _edge_line(edge, names)[2:])
    leaked = leak_check.get("leaks") if isinstance(leak_check, dict) else None
    if leaked != 0 or leaks(explainer)["leaks"]:
        wrong.append("credential-shaped text is in the explainer, or the leak check did not report")
    return {"ok": not wrong, "wrong": wrong[:20], "functions": len(graph["functions"]),
            "with_purpose": sum(1 for line in lines if line.startswith("  - Purpose (inferred by a model): ")),
            "purpose_unknown": sum(1 for line in lines if line.startswith("  - Purpose: unknown.")),
            "not_asked": lines.count("  - Purpose: not asked."), "links": len(graph["edges"]),
            "words": len(re.findall(r"[A-Za-z0-9_'%$-]+", explainer))}


def label_explainer(explainer: str, check: dict) -> str:
    """The second look's kit: the explainer with a label on every line that says something, without the part on
    how it was made, and one labelled line of counted facts so that a gap is something a room can point at."""
    _passed(check, "write-up")
    body = explainer.split("\n## How this was made")[0].rstrip("\n").split("\n")
    out, at = [], 0
    for line in body:
        if not line.strip() or line.startswith("#"):
            out.append(line)
            continue
        at += 1
        out.append("X%d: %s" % (at, line))
    out += ["", "## Counted by a script",
            "X%d: Functions listed: %d. With a purpose sentence: %d. Purpose unknown: %d. Purpose not asked: %d." % (
                at + 1, check.get("functions", 0), check.get("with_purpose", 0), check.get("purpose_unknown", 0), check.get("not_asked", 0))]
    return "\n".join(out) + "\n"


def _mark(answer: object, key: str) -> dict:
    answer = answer if isinstance(answer, dict) else {}
    lines = answer.get("lines") if isinstance(answer.get("lines"), list) else []
    return {"answer": answer.get(key) if answer.get(key) in ("yes", "no") else "missing", "pointed_at": [str(label) for label in lines][:8]}


def receipt(graph_check: object, explain_check: object, writeup_check: object, leak_check: object,
            does_the_job: object = None, purposes_fit: object = None) -> dict:
    """The level gate. Reads every quest gate. "ready" is computed. The second look's two marks are copied in for
    the owner and change nothing."""
    graph_check = graph_check if isinstance(graph_check, dict) else {}
    explain_check = explain_check if isinstance(explain_check, dict) else {}
    writeup_check = writeup_check if isinstance(writeup_check, dict) else {}
    leaked = leak_check.get("leaks") if isinstance(leak_check, dict) and isinstance(leak_check.get("leaks"), int) else -1
    explained = int(explain_check.get("explained") or 0)
    gates = {"read": graph_check.get("ok") is True, "explain": explain_check.get("ok") is True, "write_up": writeup_check.get("ok") is True}
    follows = (int(graph_check.get("functions") or 0) == int(writeup_check.get("functions") or -1)
               and int(writeup_check.get("with_purpose") or 0) + int(writeup_check.get("purpose_unknown") or 0) == int(explain_check.get("asked") or 0)
               and int(graph_check.get("edges") or 0) == int(writeup_check.get("links") if writeup_check.get("links") is not None else -1))
    ready = bool(all(gates.values()) and leaked == 0 and follows and explained >= 1)
    reasons = [name + " quest gate did not pass" for name, good in gates.items() if not good]
    reasons += ["credential-shaped text was found or the leak check is missing"] if leaked != 0 else []
    reasons += ["the explainer's counts do not match the quests' counts"] if not follows else []
    reasons += ["every answer is unknown: nothing was explained"] if explained < 1 else []
    return {"module_count": int(graph_check.get("modules") or 0), "function_count": int(graph_check.get("functions") or 0),
            "link_count": int(graph_check.get("edges") or 0), "unsure_links": int(graph_check.get("unsure_links") or 0),
            "hidden_in_source": int(graph_check.get("hidden") or 0),
            "asked": int(explain_check.get("asked") or 0), "not_asked": list(explain_check.get("not_asked") or []),
            "empty_slots": int(explain_check.get("empty_slots") or 0),
            "explained": explained, "unknown": int(explain_check.get("unknown") or 0),
            "replaced_by_unknown": int(explain_check.get("replaced_by_unknown") or 0),
            "marks": explain_check.get("marks") if isinstance(explain_check.get("marks"), dict) else {},
            "leaks": leaked, "word_count": int(writeup_check.get("words") or 0), "gates": gates,
            "ready": ready, "not_ready_because": reasons,
            "second_look": {"does_the_job": _mark(does_the_job, "done"), "unfitting_purpose": _mark(purposes_fit, "answer"),
                            "note": "marks for the owner; ready does not depend on them"},
            "auto_modify_repo": False, "published": False}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station, outputs = contract.get("station_id"), contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each understand step writes one file")

    def text(path: str) -> str:
        return (incoming / path).read_bytes().decode("utf-8")

    def data(path: str) -> object:
        return json.loads(text(path))

    def dump(value: object) -> str:
        return json.dumps(value, indent=1) + "\n"

    kits = ["out/fn-%d.md" % n for n in range(1, SLOTS + 1)]
    if station == "understand-redact":
        wrote = redact(text("in/source.txt"))
    elif station == "understand-number":
        wrote = number_source(text("out/source-clean.txt"))
    elif station == "understand-functions":
        wrote = dump(functions(text("out/numbered.md")))
    elif station == "understand-calls":
        wrote = dump(calls(text("out/numbered.md"), data("out/functions.json")))
    elif station == "understand-graph-gate":
        wrote = dump(graph_gate(text("in/source.txt"), text("out/source-clean.txt"), text("out/numbered.md"),
                                data("out/functions.json"), data("out/graph.json")))
    elif station == "understand-outline":
        _passed(data("out/graph-check.json"), "read")
        wrote = outline(data("out/graph.json"))
    elif station in ["understand-slot-%d" % n for n in range(1, SLOTS + 1)]:
        _passed(data("out/graph-check.json"), "read")
        wrote = slot(text("out/numbered.md"), data("out/graph.json"), int(station.rsplit("-", 1)[1]), text("in/task.txt"))
    elif station == "understand-collect":
        wrote = dump(collect(text("out/numbered.md"), [text(kit) for kit in kits], data("out/overview.json"),
                             [data("out/purpose-%d.json" % n) for n in range(1, SLOTS + 1)]))
    elif station == "understand-explain-gate":
        wrote = dump(explain_gate(data("out/answers.json"), data("out/graph.json"), text("out/outline.md"), text("in/task.txt")))
    elif station == "understand-assemble":
        _passed(data("out/explain-check.json"), "explain")
        wrote = assemble(text("out/numbered.md"), data("out/graph.json"), data("out/answers.json"))
    elif station == "understand-leaks":
        wrote = dump(leaks(text("out/explainer.md")))
    elif station == "understand-writeup-gate":
        wrote = dump(writeup_gate(text("out/numbered.md"), data("out/graph.json"), data("out/answers.json"),
                                  text("out/explainer.md"), data("out/leak-check.json")))
    elif station == "understand-label-explainer":
        wrote = label_explainer(text("out/explainer.md"), data("out/writeup-check.json"))
    elif station == "understand-receipt":
        wrote = dump(receipt(data("out/graph-check.json"), data("out/explain-check.json"), data("out/writeup-check.json"),
                             data("out/leak-check.json"), data("out/spot-done.json"), data("out/spot-fit.json")))
    else:
        raise ValueError("Station contract mismatch")
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_bytes(wrote.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
