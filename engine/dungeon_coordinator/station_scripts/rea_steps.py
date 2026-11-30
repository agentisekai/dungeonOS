"""Offline deterministic steps of the REA Investigation level (round 4, 2026-11-29). One file; no model, no network.

REA is the Reverse Engineering Assistant pack: one focused question about a program, answered only from evidence
the owner supplies, with every statement labelled Observation, Inference or Unknown and never above what its
evidence can carry ("static declarations never prove runtime behavior").

Owner's rules these scripts carry: "script first"; "a room points at stored text, it does not retype it"; "the
gates should only be testing for the premise of the question that part is answering"; "i don't want to fail work a
simple script can fix"; "No room should have a checklist. Each item on a checklist should be a room."; "it's the
tokenization of a source. If they pick something. It's source should be put in the lock and their fingerprints
should agree"; "quotes that are accurate numbers that are right and failures known".

  Know the evidence
    rea-redact              restricted words and credential-shaped text out, before any room reads
    rea-question            the request as one scrubbed line (the only copy of it a model room is shown)
    rea-label-evidence      one labelled line per line of evidence: R = recorded in a run, S = read from the files
    rea-evidence-store      the labelled evidence cut into fingerprinted pieces (lines, source headings, target)
    rea-evidence-quoted     every piece read back from the labelled evidence (quote lock)
    rea-ledger              one ledger row per line: ids, fingerprints, what was not recorded
    rea-evidence-gate       quest gate: everything above worked out again from the owner's file
  Read the evidence
    rea-kit-runtime / rea-kit-static      only the lines of one kind
    rea-kits-quoted                       both kits read back (quote lock)
    rea-slot-r1..12 / rea-slot-s1..12     ONE line each, with the question; EMPTY-SLOT and the answer when none
    rea-slots-quoted-r / -s               the slot files read back (quote lock)
    rea-collect-seen / -not-seen / -built the slot rooms' answers collected per claim
    rea-read-check-r / -s                 the collected answers worked out again from the slot answers
    rea-gap-kit, rea-gap-kit-quoted       the lines the level counts, for the gap rooms; read back (quote lock)
    rea-gap-slot                          the kit for the one-sentence room, or EMPTY-SLOT when nothing is missing
    rea-gap-check                         the sentence checked: no pasted kit line, no figure of its own
    rea-collect-gap                       the two gap rooms collected into the file the old gap room wrote
    rea-ground                            what each claim rests on; the certainty label computed
    rea-guard                             the claims with source and label certainty (the old pack's lock is on it)
    rea-read-gate                         quest gate
  Report
    rea-findings, rea-findings-quoted (quote lock), rea-leak-check, rea-report-gate
  Second look (blind: each room sees one line and the question, never the first answer)
    rea-about-slot-r1..12 / -s1..12, rea-about-slots-quoted-r / -s, rea-collect-about-r / -s,
    rea-collect-misfiled (kept, but the blind room says it is about something else),
    rea-collect-dropped  (set aside, but the blind room says it is about the very thing)
    rea-collect-unjudged (first room could not tell; what the blind room says of it)
    rea-named-together   (set aside, yet it names the same code or quoted name as a counted line: a word match)
    rea-findings-marked, rea-findings-marked-quoted (the findings with the second look's marks: the deliverable)
  Level gate
    rea-quotes-gate, rea-receipt

Every function below is a general part; the slot number is the only difference between numbered rooms.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SLOTS = 12            # slot rooms per kind of line (see DESIGN.md for why twelve)
LINE_BYTES = 1200     # one line of evidence; a slot file holds one line and must fit one room
HEAD_BYTES = 300      # a source heading, the Target line, the question
KIT_BYTES = 2400      # the gap kit
EMPTY = "EMPTY-SLOT"
NO_LINE = "no-such-line"
# What a room may answer, and the word the scripts count it as. Names say what the line IS.
R_WORDS = {"happening": "happening", "without": "without", "neither": "neither", "unrelated": "neither",
           "unknown": "unknown", "unsure": "unknown"}
# File lines (changed after the real runs of 29 Nov: "means" was read as "anything that lets it send", and the
# answers slid along means / general / unrelated). The old words are refused now.
S_WORDS = {"does-it": "does-it", "allows-it": "allows-it", "unrelated": "unrelated", "unknown": "unknown", "unsure": "unknown"}
A_WORDS = {"same-thing": "same-thing", "other-thing": "other-thing", "unknown": "unknown", "unsure": "unknown"}
G_WORDS = {"missing": "yes", "complete": "no", "unknown": "unknown", "unsure": "unknown"}
EMPTY_R, EMPTY_S, EMPTY_A = '{"records": "no-such-line"}', '{"shows": "no-such-line"}', '{"about": "no-such-line"}'
NOTHING_TO_NAME = "(nothing to name)"
GAP_EXAMPLE = "Whether the bolt was ever seen to move is not recorded."

_SECRETS = (("openai_or_anthropic_key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
            ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
            ("github_token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})\b")),
            ("private_key_block", re.compile(r"-----(?:BEGIN|END) (?:[A-Z]+ )?PRIVATE KEY-----")),
            ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{16,}=*")),
            ("basic_auth", re.compile(r"\b[Bb]asic\s+(?=[A-Za-z0-9+/]*(?:[a-z][A-Z]|[0-9+/]))[A-Za-z0-9+/]{8,}={0,2}")),
            ("authorization_value", re.compile(r"(?i)\bAuthorization\s*[:=]\s*\S+(?:[ \t]+[A-Za-z0-9._~+/=-]{8,})?")),
            ("password_assignment", re.compile(r"(?i)\b(?:password|passwd|secret|api[_-]?key|token)\s*[:=]\s*\S{6,}")))
_KEY_BLOCK = re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----.*?(?:-----END (?:[A-Z]+ )?PRIVATE KEY-----|\Z)", re.S)
_LABEL = re.compile(r"^([RS][1-9]\d{0,3}):\s*(.*)$")
_BULLET = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
MARK, CRED = "[redacted]", "[redacted-credential]"

# The three claims. Each is a fixed sentence; a slot room only picks one word about one line.
CLAIMS = (("seen", "seen", "R", "Observation", "Seen happening"),
          ("not_seen", "not_seen", "R", "Observation", "Seen not happening"),
          ("built", "built", "S", "Inference", "Built to be able to"))
TITLES = {cid: title for cid, _key, _kind, _label, title in CLAIMS}
ALLOWED = {"seen": ("Observation", "Unknown", "none"), "not_seen": ("Observation", "Unknown", "none"),
           "built": ("Inference", "Unknown", "none"), "gap": ("Unknown", "none")}
RESULTS = ("observed both ways", "observed happening", "not observed", "inferred only", "unknown")
_STOP = frozenset("does that this with from have what when which there their about program into than then them they "
                  "will would could should been being were also only some such each ever over under your yours "
                  "anything something nothing".split())


def _dump(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _word(value: object) -> str | None:
    """An answer word the way the lock json_one_of reads it: surrounding spaces and letter case do not count."""
    return value.strip().casefold() if isinstance(value, str) else None


def _order(labels) -> list[str]:
    return sorted(set(labels), key=lambda item: (item[:1], int(item[1:]) if item[1:].isdigit() else 0))


# ---- Know the evidence -----------------------------------------------------------------------------------------

def _parse(source: str) -> tuple[list[str], list[str], list[str]]:
    """(scope lines, restricted lines, evidence stream). The evidence stream holds source headings ('## title')
    and lines, in the order supplied. A top heading that is not Scope, Restricted or Evidence is kept as a
    source of evidence under its own name, so nothing the owner wrote is silently dropped."""
    scope, restricted, evidence = [], [], []
    where = ""
    for raw in source.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("# "):
            name = line[2:].strip()
            low = name.lower()
            where = low if low in ("scope", "restricted", "evidence") else "evidence"
            if low not in ("scope", "restricted", "evidence"):
                evidence.append("## " + name)
            continue
        if where == "scope":
            scope.append(line)
        elif where == "restricted":
            restricted.append(line)
        elif where == "evidence":
            evidence.append("## " + line.lstrip("#").strip() if line.startswith("#") else line)
    return scope, restricted, evidence


def restricted_words(source: str) -> list[str]:
    words = [_BULLET.sub("", line).strip() for line in _parse(source)[1] if not line.startswith("#")]
    return sorted({word for word in words if len(word) >= 3}, key=lambda word: (-len(word), word))


def _scrub(text: str, words: list[str]) -> str:
    for word in words:
        text = re.sub(re.escape(word), MARK, text, flags=re.I)
    for _name, pattern in _SECRETS:
        text = pattern.sub(CRED, text)
    return text


def _leaks(text: str, words: list[str]) -> dict:
    bare = text.replace(CRED, " ").replace(MARK, " ")  # the two marks themselves are never a leak
    kinds = [name for name, pattern in _SECRETS if pattern.search(bare)]
    hits = sum(1 for word in words if word.lower() in bare.lower())
    return {"leaks": len(kinds) + hits, "credential_kinds": kinds, "restricted_words_found": hits}  # never the text


def redact(source: str) -> str:
    """The evidence file without its Restricted section, with restricted words and credential-shaped text
    replaced. A private key is replaced whole, from its BEGIN line to its END line."""
    words = restricted_words(source)
    scope, _restricted, evidence = _parse(_KEY_BLOCK.sub(CRED, source))
    if not any(not line.startswith("#") for line in evidence):
        raise ValueError("rea-evidence.md needs a '# Evidence' section with at least one line")
    out = []
    if scope:
        out += ["# Scope", *(_scrub(line, words) for line in scope), ""]
    out += ["# Evidence", *(_scrub(line, words) for line in evidence)]
    clean = "\n".join(out) + "\n"
    if _leaks(clean, words)["leaks"]:
        raise ValueError("redaction left restricted or credential-shaped text behind; nothing is handed on")
    return clean


def _one_line(value: object, limit: int = 300) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, str) else ""


def question(source: str, task: str) -> str:
    """The request as one line, with restricted words and credential-shaped text replaced. This file, not
    in/task.txt, is what the slot files carry to the model rooms."""
    asked = _one_line(_scrub(_KEY_BLOCK.sub(CRED, task), restricted_words(source)), HEAD_BYTES) or "(no question was given)"
    if _leaks(asked, restricted_words(source))["leaks"]:
        raise ValueError("the request still holds restricted or credential-shaped text after scrubbing")
    return "The question: " + asked + "\n"


def _evidence_rows(stream: list[str]) -> list[tuple[str, str, str]]:
    """(kind, source heading, line) for every line of evidence. A source not marked 'runtime:' is static: the
    lower certainty, so nothing is ever raised to an observation by default. The text after the list mark is
    kept as written (spaces inside it are not touched), because later rooms promise word-for-word copies."""
    kind, heading, rows = "S", "## static (not marked runtime): unnamed source", []
    for line in stream:
        if line.startswith("#"):
            title = line.lstrip("#").strip()
            low = title.lower()
            if low.startswith("runtime:"):
                kind, heading = "R", ("## runtime: " + title[8:].strip()).rstrip()
            elif low.startswith("static:"):
                kind, heading = "S", ("## static: " + title[7:].strip()).rstrip()
            else:
                kind, heading = "S", "## static (not marked runtime): " + title
            continue
        line = _BULLET.sub("", line).strip()
        if line:
            rows.append((kind, heading, line))
    return rows


def label_evidence(clean: str) -> str:
    scope, _restricted, stream = _parse(clean)
    rows = _evidence_rows(stream)
    if not rows:
        raise ValueError("the evidence has no lines to label")
    out = ["Scope - " + _BULLET.sub("", line) for line in scope if not line.startswith("#")]
    counts, last = {"R": 0, "S": 0}, None
    for kind, heading, line in rows:
        if heading != last:
            out.append(heading)
            last = heading
        counts[kind] += 1
        if counts[kind] > 9999:
            raise ValueError("more than 9999 lines of one kind: split the evidence into smaller files")
        out.append(f"{kind}{counts[kind]}: {line}")
    return "\n".join(out) + "\n"


def _labels(text: str, kind: str = "RS") -> dict[str, str]:
    found = {}
    for raw in text.split("\n"):
        match = _LABEL.match(raw.strip())
        if match and match.group(1)[0] in kind:
            found[match.group(1)] = match.group(2)
    return found


def _labelled_in_order(evidence: str) -> list[tuple[str, str, str]]:
    """(label, text, kind of the source heading above it) for each labelled line of out/evidence.md."""
    under, rows = "S", []
    for raw in evidence.split("\n"):
        line = raw.strip()
        if line.startswith("## "):
            under = "R" if line.lower().startswith("## runtime:") else "S"
            continue
        match = _LABEL.match(line)
        if match:
            rows.append((match.group(1), match.group(2), under))
    return rows


def _not_asked(labels) -> list[str]:
    """Labels that have no slot room: line thirteen and later of each kind."""
    return [label for label in labels if int(label[1:]) > SLOTS]


def _target(evidence: str) -> str:
    """The Scope 'Target' line of the labelled evidence (the first one), which names the program."""
    for raw in evidence.split("\n"):
        line = raw.strip()
        if line.lower().startswith("scope - target:"):
            return line.split(":", 1)[1].strip()
    return ""


# ---- The store, and quotes read back (the quote lock) ----------------------------------------------------------

def store_pieces(evidence: str) -> list[tuple[str, str]]:
    """The pieces of out/evidence.md that scripts paste forward: T1 the program under study, H1.. each source
    heading, and every labelled line under its own label (R1.., S1..). Each is in the file byte for byte."""
    pieces, headings = [], 0
    target = _target(evidence)
    if target:
        pieces.append(("T1", target))
    for raw in evidence.split("\n"):
        line = raw.strip()
        if line.startswith("## ") and line[3:].strip():
            headings += 1
            pieces.append((f"H{headings}", line[3:]))
            continue
        match = _LABEL.match(line)
        if match and match.group(2):
            pieces.append((match.group(1), match.group(2)))
    return pieces


def _store_file(source_text: str, pieces: list, what: str) -> str:
    """The store file the lock reads, one piece per line of the file. Every piece is in the source byte for byte:
    one that is not stops the room, with its id, so the failure is known here."""
    source = source_text.encode("utf-8")
    if not pieces:
        raise ValueError(f"there is nothing of {what} to store")
    if len({label for label, _text in pieces}) != len(pieces):
        raise ValueError("a label is used twice")
    rows = []
    for label, text in pieces:
        if not text or text.encode("utf-8") not in source:
            raise ValueError(f"{label} is not in {what} byte for byte (a changed character or space); it cannot be quoted")
        rows.append("  " + json.dumps({"id": label, "text": text, "sha256": _sha(text)}, ensure_ascii=False))
    return '{"source_sha256": "%s",\n "pieces": [\n%s\n ]}\n' % (hashlib.sha256(source).hexdigest(), ",\n".join(rows))


def evidence_store(evidence: str) -> str:
    return _store_file(evidence, store_pieces(evidence), "out/evidence.md")


def _store_rows(store: object) -> dict[str, str]:
    pieces = store.get("pieces") if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError("the store was not read")
    return {piece["id"]: piece["text"] for piece in pieces
            if isinstance(piece, dict) and isinstance(piece.get("id"), str) and isinstance(piece.get("text"), str)}


class _Reader:
    """Collects what one read-back room read. Each text is written down as it stands in the file, with the id of the
    stored piece that has exactly that text. A text that is no stored piece gets an id that is in no store, so the
    lock refuses it: the room reports what it read, the lock judges it. The same piece read twice is one pick,
    but only when the text is the same too."""

    def __init__(self, store: object):
        self.rows = _store_rows(store)
        self.by_text: dict[str, str] = {}
        for name, text in self.rows.items():
            self.by_text.setdefault(text, name)
        self.picks, self.seen, self.unknown = [], {}, 0

    def read(self, text: str, labels=()) -> None:
        """`labels`: ids the file itself gives for this text; the first whose stored piece is exactly this text is
        used. Without one, the piece is found by its text."""
        name = next((label for label in labels if self.rows.get(label) == text), None) or self.by_text.get(text)
        if name is None and labels and labels[0] in self.rows:
            name = labels[0]   # the file says this is that piece and the text differs: the lock will say so
        if name is None:
            self.unknown += 1
            name = f"NOT-IN-STORE-{self.unknown}"
        if name not in self.seen:
            self.seen[name] = text
            self.picks.append({"id": name, "text": text})
        elif self.seen[name] != text:
            self.picks.append({"id": name, "text": text})   # same label, other words: the lock refuses the file


def _report(reader: _Reader, read: str, **more) -> dict:
    return {"picks": reader.picks, "read": read, "quotes": len(reader.picks), "not_in_store": reader.unknown, **more}


def _after(marker: str, text: str) -> list[str]:
    """What stands after `marker` on each line that starts with it, exactly as written (nothing is trimmed)."""
    return [raw[len(marker):] for raw in text.split("\n") if raw.startswith(marker)]


def _rows_as_written(text: str) -> list[tuple[str, str]]:
    """(label, text) of each line "<label>: <text>", exactly as written."""
    return [(m.group(1), m.group(2)) for m in (re.match(r"^([RS][1-9]\d{0,3}): (.*)$", raw) for raw in text.split("\n")) if m]


def evidence_quoted(evidence: str, store: object) -> dict:
    """out/evidence.md read back: the target, every source heading and every labelled line."""
    reader = _Reader(store)
    for label, text in store_pieces(evidence):
        reader.read(text, (label,))
    return _report(reader, "out/evidence.md")


def kits_quoted(kit_runtime: str, kit_static: str, store: object) -> dict:
    """Both kits read back: the program line, each source heading, each labelled line by its own label."""
    reader = _Reader(store)
    for kit_text in (kit_runtime, kit_static):
        for text in _after("Program under study: ", kit_text):
            reader.read(text, ("T1",))
        for text in _after("## ", kit_text):
            reader.read(text)
        for label, text in _rows_as_written(kit_text):
            reader.read(text, (label,))
    return _report(reader, "out/kit-runtime.md, out/kit-static.md")


def slots_quoted(slots: list, store: object, question_md: str, kind: str, what: str) -> dict:
    """Twelve slot files read back: the program line, the source and the one line each shows. An empty slot shows
    none. The question each slot carries is not a quote of the evidence; it is compared with out/question.md."""
    reader, empty, same = _Reader(store), 0, True
    asked = question_md.rstrip("\n")
    for number, slot_text in enumerate(slots, 1):
        if slot_text.startswith(EMPTY + "\n"):
            empty += 1
            continue
        same = same and slot_text.split("\n", 1)[0] == asked
        for text in _after("Program under study: ", slot_text)[:1]:
            reader.read(text, ("T1",))
        for text in _after("Its source: ", slot_text)[:1]:
            reader.read(text)
        for text in _after("The line: ", slot_text)[:1]:
            reader.read(text, (f"{kind}{number}",))
    return _report(reader, what, empty_slots=empty, question_same=same)


def _read_sourced(reader: _Reader, text_block: str) -> None:
    """Every "From source: ..." heading and every labelled line of a file, as written."""
    for text in _after("From source: ", text_block):
        reader.read(text)
    for label, text in _rows_as_written(text_block):
        reader.read(text, (label,))


def gap_kit_quoted(gap_kit_text: str, store: object) -> dict:
    reader = _Reader(store)
    for text in _after("Program under study: ", gap_kit_text)[:1]:
        reader.read(text, ("T1",))
    _read_sourced(reader, gap_kit_text)
    return _report(reader, "out/gap-kit.md")


def findings_quoted(report: str, store: object) -> dict:
    """out/findings.md read back: every source it names and every quoted line, by its label."""
    reader = _Reader(store)
    _read_sourced(reader, report)
    return _report(reader, "out/findings.md")


# ---- The ledger ----------------------------------------------------------------------------------------------

def ledger(source: str, evidence: str) -> dict:
    """One row per line of evidence, with the fields the old pack asked a model to make up. What can be computed
    is computed (ids, fingerprints, the kind of source); what nobody recorded says so."""
    work = hashlib.sha256(source.encode("utf-8")).hexdigest()
    rows = []
    for label, text, under in _labelled_in_order(evidence):
        rows.append({"record_id": "L-" + label, "question_id": "Q1", "work_id": work, "revision_id": "as-supplied",
                     "copy_hash": _sha(f"{label}: {text}"), "text_sha256": _sha(text), "date": "not recorded",
                     "tool_used": "not recorded", "evidence_id": label,
                     "label": "recorded in a run" if under == "R" else "read from the files",
                     "source_certainty": "observation" if under == "R" else "inference", "supersedes": None})
    return {"ledger_rows": rows, "rows": len(rows), "not_recorded": ["date", "tool_used"],
            "note": "Nothing is captured by this level. A row describes a line the owner typed; whether it was really recorded in a run is the owner's word."}


def evidence_gate(source: str, clean: str, evidence: str, store: object, ledger_file: object, quoted: object) -> dict:
    """Quest gate of 'Know the evidence'. Works everything out again from the owner's file: the redacted copy,
    the labels, the store, the ledger. Says which lines have no slot, which are too long for one room, and
    which are no longer word for word the owner's line because a restricted word was replaced."""
    wrong = []
    try:
        if clean != redact(source):
            wrong.append("the redacted copy is not what redacting the owner's file gives")
    except ValueError as error:
        wrong.append(str(error))
    try:
        if evidence != label_evidence(clean):
            wrong.append("the labelled evidence is not what labelling the redacted copy gives")
    except ValueError as error:
        wrong.append(str(error))
    want = _evidence_rows(_parse(clean)[2])
    got = _labelled_in_order(evidence)
    supplied = len(_evidence_rows(_parse(_KEY_BLOCK.sub(CRED, source))[2]))
    leak = _leaks(evidence, restricted_words(source))
    counts = {"R": 0, "S": 0}
    if supplied < 1 or len(got) != supplied or len(want) != supplied:
        wrong.append(f"{supplied} lines of evidence were supplied, {len(want)} are in the redacted copy and {len(got)} carry a label")
    for index, (label, text, under) in enumerate(got):
        if index >= len(want):
            break
        kind, _heading, line = want[index]
        counts[kind] += 1
        if label != f"{kind}{counts[kind]}" or under != kind:
            wrong.append(f"line {index + 1} is labelled {label}; its source makes it {kind}{counts[kind]}")
        elif text != line:
            wrong.append(f"{label} is not word for word the line it labels")
    if len(set(label for label, _text, _under in got)) != len(got):
        wrong.append("a label is used twice")
    if leak["leaks"]:
        wrong.append("restricted or credential-shaped text is still in the labelled evidence")
    too_long = [label for label, text, _under in got if len(text.encode("utf-8")) > LINE_BYTES]
    too_long += [name for name, text in store_pieces(evidence) if name[0] in "TH" and len(text.encode("utf-8")) > HEAD_BYTES]
    if too_long:
        wrong.append("too long for one room to read (split the line, or shorten the heading): " + ", ".join(too_long))
    pieces = 0
    try:
        expected = json.loads(evidence_store(evidence))
        pieces = len(expected["pieces"])
        if _dump(store) != _dump(expected):
            wrong.append("the store is not the pieces of the labelled evidence")
    except ValueError as error:
        wrong.append(str(error))
    if _dump(ledger_file) != _dump(ledger(source, evidence)):
        wrong.append("the ledger is not what the owner's file and the labelled evidence give")
    read_back = len(quoted.get("picks") or []) if isinstance(quoted, dict) and isinstance(quoted.get("picks"), list) else -1
    if read_back != pieces:
        wrong.append(f"{pieces} pieces are stored and {read_back} were read back")
    plain = source.replace("\r\n", "\n").replace("\r", "\n")
    changed = [label for label, text, _under in got if text not in plain]
    changed_heads = [f"{name} ({text})" for name, text in store_pieces(evidence) if name[0] == "H" and text not in plain
                     and not text.startswith("static (not marked runtime): ")]
    runtime, static = len(_labels(evidence, "R")), len(_labels(evidence, "S"))
    return {"ok": not wrong, "wrong": wrong[:12], "lines_supplied": supplied, "lines_labelled": len(got),
            "runtime_lines": runtime, "static_lines": static, "leaks": leak["leaks"],
            "slots_per_kind": SLOTS, "slots_filled": min(runtime, SLOTS) + min(static, SLOTS),
            "slots_empty": 2 * SLOTS - min(runtime, SLOTS) - min(static, SLOTS),
            "not_asked": _not_asked([label for label, _text, _under in got]),
            "too_long": too_long, "pieces_stored": pieces, "pieces_read_back": read_back, "ledger_rows": len(got),
            "lines_changed_by_redaction": changed, "headings_changed_by_redaction": changed_heads, "restricted_words_supplied": len(restricted_words(source))}


# ---- Read the evidence -----------------------------------------------------------------------------------------

def _kit_rows(kit_text: str) -> tuple[str, list[tuple[str, str, str]]]:
    """(the 'Program under study' line or '', [(label, text, source heading)]) of a kit."""
    about, heading, rows = "", "", []
    for raw in kit_text.split("\n"):
        line = raw.strip()
        if line.startswith("Program under study:"):
            about = about or line
        elif line.startswith("## "):
            heading = line[3:]
        else:
            match = _LABEL.match(line)
            if match:
                rows.append((match.group(1), match.group(2), heading))
    return about, rows


def kit(evidence: str, kind: str) -> str:
    """Only the lines of one kind, each under the heading of the source it came from, after one line that names
    the program (the Scope 'Target' line), which the question refers to and the lines do not."""
    head = ("Lines recorded while the program ran." if kind == "R" else "Lines read from the program's files without running it.")
    out, heading, pending = [head], None, None
    if _target(evidence):
        out.append("Program under study: " + _target(evidence))
    for raw in evidence.split("\n"):
        line = raw.strip()
        if line.startswith("## "):
            pending = line
            continue
        match = _LABEL.match(line)
        if match and match.group(1)[0] == kind:
            if pending and pending != heading:
                out.append(pending)
                heading = pending
            out.append(line)
    if heading is None:
        out.append("(No lines of this kind were supplied.)")
    return "\n".join(out) + "\n"


def _kit_row(kit_text: str, kind: str, number: int):
    about, rows = _kit_rows(kit_text)
    return about, next((row for row in rows if row[0] == f"{kind}{number}"), None)


def slot(kit_text: str, question_md: str, kind: str, number: int) -> str:
    """One slot file: the question, and ONE line of evidence with only what a question about that one line needs
    (the program's name, how the line was obtained, its source, the line). No label: the room points at nothing.
    When the kit has no such line the file starts with EMPTY-SLOT and the answer, and no model is called."""
    about, row = _kit_row(kit_text, kind, number)
    if row is None:
        return EMPTY + "\n" + (EMPTY_R if kind == "R" else EMPTY_S) + "\n"
    how = "recorded while the program ran" if kind == "R" else "read from the program's files without running it"
    return "\n".join(filter(None, [question_md.rstrip("\n"), about, "How this line was obtained: " + how + ".",
                                   "Its source: " + (row[2] or "unnamed"), "The line: " + row[1]])) + "\n"


def collect(kit_text: str, kind: str, key: str, pick: str, answers: list) -> dict:
    """Collects the slot rooms' answers about one claim into the file the old pick-many room wrote. Slot n
    holds line n of the kit; an answer for a line the kit does not have is not counted. The yes/no of the claim
    is computed: yes when any line was picked, unknown when none was and a room could not tell (or a line had
    no slot), otherwise no."""
    _about, rows = _kit_rows(kit_text)
    labels = [label for label, _text, _heading in rows]
    field, words = ("records", R_WORDS) if kind == "R" else ("shows", S_WORDS)
    lines, unknown, unanswered, general, no_line, extra, said = [], [], [], [], [], [], {}
    for number in range(1, SLOTS + 1):
        label = f"{kind}{number}"
        if label not in labels:
            continue
        obj = answers[number - 1] if number - 1 < len(answers) and isinstance(answers[number - 1], dict) else {}
        raw = _word(obj.get(field))
        word = words.get(raw)
        if raw == NO_LINE:      # the empty-slot answer given for a line that is there: counted as "could not tell"
            word = "unknown"
            no_line.append(label)
        if word is None:
            unanswered.append(label)
            continue
        if set(obj) - {field}:
            extra.append(label)  # the lock lets other keys through; nothing reads them, and it is reported
        said[label] = word
        if word == pick:
            lines.append(label)
        elif word == "unknown":
            unknown.append(label)
        elif word == "allows-it":
            general.append(label)
    left = _not_asked(labels)
    answer = "yes" if lines else ("unknown" if unknown or left or unanswered else "no")
    return {key: answer, "lines": lines, "unknown_lines": unknown, "unanswered": unanswered, "not_asked": left,
            "asked": min(len(labels), SLOTS), "empty_slots": SLOTS - min(len(labels), SLOTS), "said": said,
            "allows_lines": general, "said_no_line_for_a_line": no_line, "answers_with_extra_keys": extra}


def read_check(kit_text: str, kind: str, answers: list, collected: dict) -> dict:
    """Half of the read gate (a script room reads at most sixteen files): the collected files of one kind of line
    worked out again from the twelve slot answers, and the count of each answer."""
    claims = (("seen", "happening"), ("not_seen", "without")) if kind == "R" else (("built", "does-it"),)
    want = {key: collect(kit_text, kind, key, pick, answers) for key, pick in claims}
    wrong = [f"the collected answer '{key}' is not what the slot rooms said" for key in want
             if not isinstance(collected.get(key), dict) or _dump(collected[key]) != _dump(want[key])]
    first = want[claims[0][0]]
    if first["unanswered"]:
        wrong.append("a slot room did not pick one of its allowed answers: " + ", ".join(first["unanswered"]))
    words = sorted(set((R_WORDS if kind == "R" else S_WORDS).values()))
    counts = {word: sum(1 for said in first["said"].values() if said == word) for word in words}
    return {"ok": not wrong, "wrong": wrong, "kind": kind, "asked": first["asked"], "empty_slots": first["empty_slots"],
            "not_asked": first["not_asked"], "unanswered": first["unanswered"], "counts": counts, "said": first["said"],
            "said_no_line_for_a_line": first["said_no_line_for_a_line"], "answers_with_extra_keys": first["answers_with_extra_keys"]}


def gap_kit(question_md: str, kit_runtime: str, kit_static: str, seen: object, not_seen: object, built: object) -> str:
    """What the two gap rooms read: the question, the program, and the lines the level counts under each claim,
    each under the source it came from, pasted by label. Kept under KIT_BYTES: lines that do not fit are counted on the last line, never dropped
    in silence."""
    texts = {**_sources(kit_runtime), **_sources(kit_static)}
    about = _kit_rows(kit_runtime)[0] or _kit_rows(kit_static)[0]
    out = list(filter(None, [question_md.rstrip("\n"), about, "The lines of evidence the level counts:"]))
    size, hidden = sum(len(row.encode("utf-8")) + 1 for row in out), 0
    for cid, obj in (("seen", seen), ("not_seen", not_seen), ("built", built)):
        out.append(TITLES[cid] + ":")
        picked = [item for item in (obj.get("lines") or []) if isinstance(item, str) and item in texts] if isinstance(obj, dict) and isinstance(obj.get("lines"), list) else []
        shown, last = 0, None
        for item in picked:
            text, heading = texts[item]
            rows = ([FROM + heading] if heading and heading != last else []) + [f"{item}: {text}"]
            cost = sum(len(row.encode("utf-8")) + 1 for row in rows)
            if size + cost > KIT_BYTES:
                hidden += 1
                continue
            out += rows
            size, last = size + cost, heading
            shown += 1
        if not shown:
            out.append("- none" if not picked else "- (lines not shown here)")
    if hidden:
        out.append(f"({hidden} more counted lines are not shown here for length.)")
    return "\n".join(out) + "\n"


def gap_slot(gap_kit_text: str, gap_any: object) -> str:
    """The kit of the one-sentence room. Only when the label room said a needed fact is missing; otherwise
    EMPTY-SLOT and the exact text the room would write, so no model is called."""
    state = G_WORDS.get(_word(gap_any.get("gap_state")) if isinstance(gap_any, dict) else None)
    return gap_kit_text if state == "yes" else EMPTY + "\n" + NOTHING_TO_NAME + "\n"


def _squash(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split())


def gap_check(source: str, gap_slot_text: str, sentence: str) -> dict:
    """The check right after the one room that writes. Repairs what a script can (more than one sentence is cut to
    the first, a restricted word is replaced, over 200 characters is cut). Refuses, with the reason: nothing
    named, the page's example handed back, a line of the kit pasted, a figure the kit does not have. A refused
    sentence is not used; the findings then say a fact is missing and that the room did not name it."""
    if gap_slot_text.startswith(EMPTY + "\n"):
        return {"asked": "no", "accepted": "not-asked", "sentence": "", "reasons": [], "repairs": []}
    words = restricted_words(source)
    repairs, reasons = [], []
    raw = _one_line(sentence, 2000).strip(" \"'`")
    first = re.split(r"(?<=[.!?])\s+", raw, maxsplit=1)[0] if raw else ""
    if first != raw:
        repairs.append("cut to its first sentence")
    clean = _scrub(first, words)
    if clean != first:
        repairs.append("restricted or credential-shaped text replaced")
    if len(clean) > 200:
        clean = clean[:200].rstrip()
        repairs.append("cut to 200 characters")
    bare = _squash(clean)
    kit_lines = [text for _label, text in _rows_as_written(gap_slot_text)] + _after("The question: ", gap_slot_text)
    if not bare or bare in ("unknown", _squash(NOTHING_TO_NAME), "none", "nothing"):
        reasons.append("it names nothing")
    if bare == _squash(GAP_EXAMPLE):
        reasons.append("it is the example of the page, handed back")
    if any(_squash(line) and (_squash(line) in bare or (len(bare) >= 20 and bare in _squash(line))) for line in kit_lines):
        reasons.append("it is a line of the kit, pasted")
    if _LABEL.match(clean) or any(clean.startswith(TITLES[cid] + ":") for cid in TITLES):
        reasons.append("it is a line of the kit, pasted")
    own = sorted(set(re.findall(r"\d+", clean)) - set(re.findall(r"\d+", gap_slot_text)))
    if own:
        reasons.append("it holds a figure the kit does not have: " + ", ".join(own))
    reasons = list(dict.fromkeys(reasons))
    return {"asked": "yes", "accepted": "no" if reasons else "yes", "sentence": "" if reasons else clean,
            "reasons": reasons, "repairs": repairs}


def collect_gap(gap_any: object, check: object) -> dict:
    """The two gap rooms collected into the file the old gap room wrote: is a needed fact missing (yes, no,
    unknown), and the one sentence that names it when a room wrote one and the check accepted it."""
    state = G_WORDS.get(_word(gap_any.get("gap_state")) if isinstance(gap_any, dict) else None, "unanswered")
    check = check if isinstance(check, dict) else {}
    accepted = check.get("accepted") if check.get("accepted") in ("yes", "no", "not-asked") else "not-asked"
    sentence = check.get("sentence") if state == "yes" and accepted == "yes" and isinstance(check.get("sentence"), str) else ""
    return {"gap": state, "missing": sentence,
            "sentence": {"yes": "accepted", "no": "refused"}.get(accepted, "not-asked") if state == "yes" else "not-asked",
            "refused_because": [str(item) for item in check.get("reasons") or []] if state == "yes" and accepted == "no" else [],
            "repairs": [str(item) for item in check.get("repairs") or []] if state == "yes" else []}


def ground(kit_runtime: str, kit_static: str, seen: object, not_seen: object, built: object, gap: object) -> dict:
    """What does each claim rest on? Repairs instead of failing: a label that is not in the kit of its kind is
    dropped, a line claimed both ways is dropped from both, and a yes left with no line is labelled Unknown. An
    answer of "unknown" is accepted and labelled Unknown. The certainty label comes from the kind of line."""
    known = {"R": _labels(kit_runtime, "R"), "S": _labels(kit_static, "S")}
    answers = {"seen": seen, "not_seen": not_seen, "built": built}
    claims, left, could_not = [], [], []
    for cid, key, kind, label, _title in CLAIMS:
        obj = answers[cid] if isinstance(answers[cid], dict) else {}
        answer = obj.get(key) if obj.get(key) in ("yes", "no", "unknown") else "unanswered"
        picked = [str(item) for item in obj.get("lines") or [] if isinstance(item, (str, int))] if isinstance(obj.get("lines"), list) else []
        picked = list(dict.fromkeys(picked))
        valid = [item for item in picked if item in known[kind]][:SLOTS] if answer == "yes" else []
        dropped = [item for item in picked if item not in valid] if answer == "yes" else []
        left += [str(item) for item in obj.get("not_asked") or []] if isinstance(obj.get("not_asked"), list) else []
        could_not += [str(item) for item in obj.get("unknown_lines") or [] if str(item) in known[kind]] if isinstance(obj.get("unknown_lines"), list) else []
        claims.append({"id": cid, "answer": answer, "lines": valid, "dropped": dropped, "label": label})
    by_id = {claim["id"]: claim for claim in claims}
    contested = [item for item in by_id["seen"]["lines"] if item in by_id["not_seen"]["lines"]]
    for cid in ("seen", "not_seen"):
        by_id[cid]["lines"] = [item for item in by_id[cid]["lines"] if item not in contested]
    for claim in claims:
        if claim["answer"] == "unknown" or (claim["answer"] == "yes" and not claim["lines"]):
            claim["label"] = "Unknown"
        elif claim["answer"] != "yes":
            claim["label"] = "none"
    gap_obj = gap if isinstance(gap, dict) else {}
    gap_answer = gap_obj.get("gap") if gap_obj.get("gap") in ("yes", "no", "unknown") else "unanswered"
    claims.append({"id": "gap", "answer": gap_answer, "lines": [], "dropped": [],
                   "label": "Unknown" if gap_answer in ("yes", "unknown") else "none"})
    built_obj = built if isinstance(built, dict) else {}
    general = [str(item) for item in built_obj.get("allows_lines") or [] if str(item) in known["S"]] if isinstance(built_obj.get("allows_lines"), list) else []
    return {"claims": claims, "contested": contested, "not_asked": _order(left),
            "unknown_lines": _order(could_not), "allows_lines": _order(general),
            "yes_count": sum(1 for claim in claims if claim["answer"] == "yes"),
            "unknown_count": sum(1 for claim in claims if claim["label"] == "Unknown"),
            "cited_lines": len({item for claim in claims for item in claim["lines"]})}


def _claims(grounded: object) -> dict:
    rows = grounded.get("claims") if isinstance(grounded, dict) and isinstance(grounded.get("claims"), list) else []
    return {claim.get("id"): claim for claim in rows if isinstance(claim, dict)}


def guard(grounded: object) -> dict:
    """The claims with the certainty their lines can carry (source) and the certainty they are given (label), in
    the shape the old pack's lock json_certainty_and_access reads. The lock refuses a label above its source.
    The restricted words are never copied out of the owner's file, so the list here is empty by design; the
    leak check reads the words from the owner's file itself."""
    rows = []
    for cid, claim in _claims(grounded).items():
        lines = [str(item) for item in claim.get("lines") or []]
        kinds = {item[:1] for item in lines}
        source = "unknown" if not lines else ("observation" if kinds == {"R"} else "inference")
        label = {"Observation": "observation", "Inference": "inference"}.get(claim.get("label"), "unknown")
        rows.append({"id": cid, "source_certainty": source, "label_certainty": label, "lines": lines})
    return {"claims": rows, "restricted_ids": [], "routes": {"findings": "out/findings.md"},
            "claims_checked": len(rows),
            "note": "restricted_ids is empty on purpose: the restricted words stay in the owner's file. See out/leak-check.json."}


def read_gate(evidence: str, kit_runtime: str, kit_static: str, check_r: object, check_s: object, seen: object,
              not_seen: object, built: object, gap_any: object, gap_checked: object, gap: object, grounded: object,
              guard_file: object) -> dict:
    """Quest gate of 'Read the evidence'. Trusts nothing: the kits are compared with the labelled evidence, the two
    halves that worked the collected files out again must be ok, the gap file and the settled answers are
    worked out again here, and each claim may only carry a label its own kind of line allows."""
    known = {"R": _labels(evidence, "R"), "S": _labels(evidence, "S")}
    claims = _claims(grounded)
    wrong, raised = [], 0
    if kit_runtime != kit(evidence, "R") or kit_static != kit(evidence, "S"):
        wrong.append("a kit is not exactly the lines of its kind in the labelled evidence")
    halves = {"R": check_r if isinstance(check_r, dict) else {}, "S": check_s if isinstance(check_s, dict) else {}}
    for kind, half in halves.items():
        if half.get("ok") is not True or half.get("kind") != kind:
            wrong.append("the collected answers about the " + ("recorded" if kind == "R" else "file") + " lines are not what the slot rooms said")
    if not isinstance(gap, dict) or _dump(gap) != _dump(collect_gap(gap_any, gap_checked)):
        wrong.append("the gap answer is not what the two gap rooms and the check give")
    if not isinstance(grounded, dict) or _dump(grounded) != _dump(ground(kit_runtime, kit_static, seen, not_seen, built, gap)):
        wrong.append("the settled answers are not what the collected answers and the kits give")
    if not isinstance(guard_file, dict) or _dump(guard_file) != _dump(guard(grounded)):
        wrong.append("the certainty file is not what the settled answers give")
    rows = grounded.get("claims") if isinstance(grounded, dict) and isinstance(grounded.get("claims"), list) else []
    if [claim.get("id") if isinstance(claim, dict) else None for claim in rows] != ["seen", "not_seen", "built", "gap"]:
        wrong.append("the settled answers do not hold exactly the four claims, once each")
    for cid in ("seen", "not_seen", "built", "gap"):
        claim = claims.get(cid)
        if not claim or claim.get("answer") not in ("yes", "no", "unknown"):
            wrong.append(f"the room '{cid}' did not answer")
            continue
        lines, label, answer = claim.get("lines") or [], claim.get("label"), claim.get("answer")
        if label not in ALLOWED[cid]:
            raised += label == "Observation"
            wrong.append(f"'{cid}' may not carry the label {label}")
            continue
        if label in ("Observation", "Inference"):
            kind = "R" if label == "Observation" else "S"
            raised += label == "Observation" and any(not str(item).startswith("R") for item in lines)
            if answer != "yes" or not lines or any(item not in known[kind] for item in lines):
                wrong.append(f"'{cid}' is labelled {label} without a yes that rests only on lines of its own kind")
        else:
            if lines:
                wrong.append(f"'{cid}' is labelled {label} but still points at lines")
            if (label == "none") != (answer == "no"):
                wrong.append(f"'{cid}' has an answer and a label that do not fit")
    if "seen" in claims and "not_seen" in claims and set(claims["seen"].get("lines") or []) & set(claims["not_seen"].get("lines") or []):
        wrong.append("one line is counted as both happening and not happening")
    answered = [claim for claim in claims.values() if claim.get("answer") in ("yes", "no", "unknown")]
    count = lambda kind, word: (halves[kind].get("counts") or {}).get(word, 0) if isinstance(halves[kind].get("counts"), dict) else 0  # noqa: E731
    number = lambda kind, key: halves[kind].get(key) if type(halves[kind].get(key)) is int else 0  # noqa: E731
    listed = lambda kind, key: [str(item) for item in halves[kind].get(key) or []] if isinstance(halves[kind].get(key), list) else []  # noqa: E731
    gap_obj = gap if isinstance(gap, dict) else {}
    return {"ok": not wrong, "wrong": wrong, "rooms_answered": len(answered),
            "yes_count": sum(1 for claim in answered if claim["answer"] == "yes"),
            "slot_rooms_asked": number("R", "asked") + number("S", "asked"),
            "slots_empty": number("R", "empty_slots") + number("S", "empty_slots"),
            "lines_said_happening": count("R", "happening"), "lines_said_without": count("R", "without"),
            "lines_said_neither": count("R", "neither"), "lines_said_does_it": count("S", "does-it"),
            "lines_said_allows_it": count("S", "allows-it"), "lines_said_unrelated": count("S", "unrelated"),
            "lines_said_unknown": count("R", "unknown") + count("S", "unknown"),
            "not_asked": listed("R", "not_asked") + listed("S", "not_asked"),
            "said_no_line_for_a_line": listed("R", "said_no_line_for_a_line") + listed("S", "said_no_line_for_a_line"),
            "answers_with_extra_keys": listed("R", "answers_with_extra_keys") + listed("S", "answers_with_extra_keys"),
            "said": {**(halves["R"].get("said") if isinstance(halves["R"].get("said"), dict) else {}),
                     **(halves["S"].get("said") if isinstance(halves["S"].get("said"), dict) else {})},
            "gap": gap_obj.get("gap", "unanswered"), "gap_sentence": gap_obj.get("sentence", "not-asked"),
            "gap_sentence_refused_because": gap_obj.get("refused_because") if isinstance(gap_obj.get("refused_because"), list) else [],
            "static_claimed_as_runtime": int(raised)}


# ---- Report ----------------------------------------------------------------------------------------------------

def result_line(grounded: object) -> str:
    """One of five. Each says only what the picked lines carry: 'not observed' speaks of the run a line records,
    never of all runs, and 'inferred only' says no line of a run was picked, not that no run shows it."""
    label = {cid: claim.get("label") for cid, claim in _claims(grounded).items()}
    seen, not_seen, built = label.get("seen") == "Observation", label.get("not_seen") == "Observation", label.get("built") == "Inference"
    if seen and not_seen:
        return "RESULT: observed both ways - a recorded line shows it happening and another shows a run without it"
    if seen:
        return "RESULT: observed happening - a recorded line shows it; no line was picked that shows a run without it"
    if not_seen:
        return ("RESULT: not observed - a recorded line shows a run without it; no line was picked that shows it happening"
                + ("; the files show the ability, which is an inference and not proof" if built else ""))
    if built:
        return "RESULT: inferred only - the files show the ability; no line recorded in a run was picked either way"
    return "RESULT: unknown - the evidence supplied does not settle the question"


FROM = "From source: "


def _sources(text: str) -> dict[str, tuple[str, str]]:
    """{label: (the line, the source heading above it)} of a kit or of the labelled evidence."""
    return {label: (line, heading) for label, line, heading in _kit_rows(text)[1]}


def _sourced_rows(items: list, rows: dict) -> list[str]:
    """The picked lines, each run of lines under one line that names the source they came from. Both the source
    heading and the line are stored pieces, pasted as they stand, so the read-back can hold both."""
    out, last = [], None
    for item in items:
        if item not in rows:
            continue
        text, heading = rows[item]
        if heading and heading != last:
            out.append(FROM + heading)
        last = heading
        out.append(f"{item}: {text}")
    return out


def _blocks(rows: dict, grounded: object) -> dict[str, list[str]]:
    """The exact lines that belong under each claim's title: each source, then its lines copied by label; or
    '- none'. `rows` is _sources() of the kits or of the evidence."""
    claims = _claims(grounded)
    out = {}
    for cid, _key, _kind, label, _title in CLAIMS:
        claim = claims.get(cid) or {}
        made = _sourced_rows([str(item) for item in claim.get("lines") or []], rows) if claim.get("label") == label else []
        out[cid] = made or ["- none"]
    return out


def _general_note(grounded: object) -> str:
    """One line under Inference that names (by label only) the lines read from the files that only allow the
    thing (a permission, an address, a switch). They are not counted as the ability."""
    general = [str(item) for item in grounded.get("allows_lines") or []] if isinstance(grounded, dict) and isinstance(grounded.get("allows_lines"), list) else []
    return ("Note: these lines were said only to allow it and are not counted as the ability: " + ", ".join(general) + ".") if general else ""


def safe_text(source: str, task: str, gap: object) -> dict:
    """The only free text that reaches the findings, made safe: the question, and the gap room's one sentence.
    A restricted word or credential-shaped text in either is replaced rather than stopping the level."""
    words = restricted_words(source)
    asked = _one_line(_scrub(_KEY_BLOCK.sub(CRED, task), words), HEAD_BYTES) or "(no question was given)"
    gap_obj = gap if isinstance(gap, dict) else {}
    missing = _one_line(_scrub(gap_obj.get("missing"), words), 200) if gap_obj.get("gap") == "yes" and isinstance(gap_obj.get("missing"), str) else ""
    if missing.strip(" .\"'").lower() in ("", "unknown"):
        missing = ""
    return {"question": asked, "missing": missing}


def findings(source: str, task: str, kit_runtime: str, kit_static: str, gap: object, grounded: object) -> str:
    """The findings file. Every quoted line is copied from a kit by its label; no sentence here is a model's,
    except the one 'Missing:' line, which is marked as such."""
    if not isinstance(grounded, dict) or not isinstance(grounded.get("claims"), list):
        raise ValueError("grounded.json has no claims")
    safe = safe_text(source, task, gap)
    rows = {**_sources(kit_runtime), **_sources(kit_static)}
    claims, blocks = _claims(grounded), _blocks(rows, grounded)
    unknown = []
    held = {cid: {rows[item][1] for item in (claims.get(cid) or {}).get("lines") or [] if item in rows} for cid in ("seen", "not_seen")}
    if held["seen"] and held["not_seen"] and not held["seen"] & held["not_seen"]:
        unknown.append("- The lines under \"Seen happening\" and \"Seen not happening\" come from different sources, each named above its lines. "
                       "What differs between those sources may be why; the level does not judge that.")
    for cid in ("seen", "not_seen", "built"):
        claim = claims.get(cid) or {}
        if claim.get("label") == "Unknown" and claim.get("answer") == "unknown":
            unknown.append(f"- Unknown whether \"{TITLES[cid].lower()}\" holds: no line was picked for it, and at least one line could not be judged or was not asked about.")
        elif claim.get("label") == "Unknown":
            unknown.append(f"- Unknown whether \"{TITLES[cid].lower()}\" holds: it was answered yes with no line of its kit left to rest on.")
    for item in grounded.get("contested") or []:
        unknown.append(f"- {item} was picked as both happening and not happening; it is counted for neither.")
    for item in grounded.get("unknown_lines") or []:
        unknown.append(f"- {item}: its room could not tell what this line shows; it is counted for nothing.")
    for item in grounded.get("not_asked") or []:
        unknown.append(f"- {item} was supplied but no room was asked about it (the level asks about the first {SLOTS} lines of each kind).")
    gap_claim = claims.get("gap") or {}
    gap_obj = gap if isinstance(gap, dict) else {}
    line = result_line(grounded)
    if gap_claim.get("answer") == "yes":
        refused = "; ".join(str(item) for item in gap_obj.get("refused_because") or []) if isinstance(gap_obj.get("refused_because"), list) else ""
        if safe["missing"]:
            unknown.append("- Missing: " + safe["missing"] + " (named by a model room; this line is not evidence)")
        else:
            unknown.append("- Missing: a needed fact, which the room did not name" + (f" (its sentence was set aside: {_one_line(refused, 160)})" if refused else "")
                           + " (said by a model room; this line is not evidence)")
    elif gap_claim.get("answer") == "unknown":
        unknown.append("- Whether a needed fact is missing could not be told by the room that was asked.")
    elif line.startswith(("RESULT: unknown", "RESULT: inferred only")):
        unknown.append("- The evidence did not settle the question, and the room asked what is missing named nothing.")
    if not _labels(kit_runtime, "R"):
        unknown.append("- No line recorded in a run was supplied, so nothing could be observed.")
    out = ["# Investigation findings", "", "Question: " + safe["question"], line, "",
           "## Observation (recorded while the program ran)", TITLES["seen"] + ":", *blocks["seen"],
           TITLES["not_seen"] + ":", *blocks["not_seen"], "",
           "## Inference (read from the files; does not prove what happens in a run)", TITLES["built"] + ":", *blocks["built"],
           *filter(None, [_general_note(grounded)]), "",
           "## Unknown", *(unknown or ["- none recorded"]), "",
           "Made only from the evidence supplied. Nothing was run, contacted or changed."]
    return "\n".join(out) + "\n"


def leak_check(source: str, report: str) -> dict:
    """lint_redaction_leak as a room: restricted words and credential-shaped text in the findings."""
    return _leaks(report, restricted_words(source))


def _report_parts(report: str) -> tuple[dict[str, list[str]], list[str], list[str]]:
    """(the lines under each claim title, every other line found inside the Observation and Inference parts,
    the 'Note:' lines)."""
    titles = {title + ":": cid for cid, title in TITLES.items()}
    under, stray, notes, section, current = {}, [], [], "", None
    for line in report.split("\n"):
        if line.startswith("## "):
            section, current = line[3:].split(" ")[0], None
            continue
        if section not in ("Observation", "Inference") or not line.strip():
            continue
        if line.startswith("Note: "):
            notes.append(line)
        elif line in titles:
            current = titles[line]
            if current in under:
                stray.append(line)
            under.setdefault(current, [])
        elif current is None:
            stray.append(line)
        else:
            under[current].append(line)
    return under, stray, notes


def _words(text: str) -> set[str]:
    found = set()
    for word in re.findall(r"[a-z]{4,}", text.lower()):
        word = word[:-1] if word.endswith("s") and len(word) > 4 else word
        if word not in _STOP:
            found.add(word)
    return found


def no_shared_word(report: str) -> list[str]:
    """A crude script mark, never a gate: quoted lines that share no word with the question. It cannot tell
    whether a line is relevant; it can tell that a line does not even mention what was asked about."""
    asked = next((row[10:] for row in report.split("\n") if row.startswith("Question: ")), "")
    words = _words(asked)
    quotes = [match for match in (_LABEL.match(line) for line in report.split("\n")) if match]
    return [match.group(1) for match in quotes if not any(word in match.group(2).lower() for word in words)] if words else []


def report_gate(evidence: str, report: str, leak: object, grounded: object, quoted: object = None) -> dict:
    """Quest gate of 'Report': the findings hold exactly the lines the settled answers rest on, word for word
    and under the right heading, and the RESULT line is the computed one. Recomputes; trusts nothing."""
    known = _labels(evidence)
    quotes = [match for match in (_LABEL.match(line) for line in report.split("\n")) if match]
    changed = [match.group(1) for match in quotes if known.get(match.group(1)) != match.group(2)]
    misfiled, section = [], ""
    for line in report.split("\n"):
        if line.startswith("## "):
            section = line[3:].split(" ")[0]
        match = _LABEL.match(line)
        if match and ((section == "Observation") != (match.group(1)[0] == "R") or section not in ("Observation", "Inference")):
            misfiled.append(match.group(1))
    has_result = bool(re.search(r"(?m)^RESULT: (?:" + "|".join(RESULTS) + ")", report))
    headings = all(("## " + name) in report for name in ("Observation", "Inference", "Unknown"))
    leaks = leak.get("leaks") if isinstance(leak, dict) and type(leak.get("leaks")) is int else -1
    wrong = []
    if changed:
        wrong.append("a quoted line is not word for word a line of the evidence")
    if misfiled:
        wrong.append("a line read from the files is quoted as an observation, or the other way round")
    if not has_result or not headings:
        wrong.append("the RESULT line or one of the three headings is missing")
    if leaks != 0:
        wrong.append("the leak count is not zero")
    claims = _claims(grounded)
    if sorted(claims, key=str) != ["built", "gap", "not_seen", "seen"]:
        wrong.append("the settled answers do not hold the four claims")
    else:
        want = _blocks(_sources(evidence), grounded)
        under, stray, notes = _report_parts(report)
        if stray or any(under.get(cid) != want[cid] for cid in want):
            wrong.append("the lines under a claim are not exactly the lines the settled answers rest on")
        if notes != list(filter(None, [_general_note(grounded)])):
            wrong.append("the note about lines that only allow it is not the computed one")
        if [row for row in report.split("\n") if row.startswith("RESULT: ")] != [result_line(grounded)]:
            wrong.append("the RESULT line is not the one the settled answers give")
    unknown_part = report.split("## Unknown", 1)[1] if "## Unknown" in report else ""
    if not any(row.startswith("- ") for row in unknown_part.split("\n")):
        wrong.append("the Unknown part lists nothing, not even 'none recorded'")
    read_back = len(quoted.get("picks") or []) if isinstance(quoted, dict) and isinstance(quoted.get("picks"), list) else -1
    shown = len({match.group(1) for match in quotes}) + len(set(_after(FROM, report)))
    if read_back != shown:
        wrong.append(f"{shown} lines and sources are quoted and {read_back} were read back")
    return {"ok": not wrong, "wrong": wrong, "quotes": len(quotes), "quotes_read_back": read_back, "quotes_not_in_evidence": changed,
            "quotes_under_the_wrong_heading": misfiled, "has_result_line": has_result, "leaks": leaks,
            "quotes_sharing_no_word_with_the_question": no_shared_word(report)}


# ---- Second look: blind, one line per room ---------------------------------------------------------------------

def about_slot(kit_text: str, question_md: str, kind: str, number: int) -> str:
    """One slot of the second look: the question, the program and ONE line. Nothing about what the first room
    said of it, which claim it sits under or how it was obtained: the room judges blind and a script compares."""
    about, row = _kit_row(kit_text, kind, number)
    if row is None:
        return EMPTY + "\n" + EMPTY_A + "\n"
    return "\n".join(filter(None, [question_md.rstrip("\n"), about, "The line: " + row[1]])) + "\n"


def collect_about(kit_text: str, kind: str, answers: list) -> dict:
    """The twelve blind answers about one kind of line, by label."""
    _about, rows = _kit_rows(kit_text)
    labels = [label for label, _text, _heading in rows]
    said, unanswered, extra = {}, [], []
    for number in range(1, SLOTS + 1):
        label = f"{kind}{number}"
        if label not in labels:
            continue
        obj = answers[number - 1] if number - 1 < len(answers) and isinstance(answers[number - 1], dict) else {}
        raw = _word(obj.get("about"))
        word = "unknown" if raw == NO_LINE else A_WORDS.get(raw)
        if word is None:
            unanswered.append(label)
            continue
        if set(obj) - {"about"}:
            extra.append(label)
        said[label] = word
    counts = {word: sum(1 for value in said.values() if value == word) for word in ("same-thing", "other-thing", "unknown")}
    return {"kind": kind, "said": said, "asked": min(len(labels), SLOTS), "empty_slots": SLOTS - min(len(labels), SLOTS),
            "counts": counts, "unanswered": unanswered, "not_asked": _not_asked(labels), "answers_with_extra_keys": extra}


def _said(obj: object) -> dict:
    return {str(key): value for key, value in obj.get("said").items()} if isinstance(obj, dict) and isinstance(obj.get("said"), dict) else {}


def _pasted(labels: list, store: object) -> list[dict]:
    rows = _store_rows(store)
    return [{"id": label, "text": rows.get(label, "")} for label in labels]


def misfiled(grounded: object, about_r: object, about_s: object, store: object) -> dict:
    """The mark the old second-look room wrote, now computed: a line the findings quote under a claim, which the
    blind room says is about something else. Each such line is pasted from the store, and the lock holds it."""
    said = {**_said(about_r), **_said(about_s)}
    kept = list(dict.fromkeys(str(item) for cid in ("seen", "not_seen", "built") for item in (_claims(grounded).get(cid) or {}).get("lines") or []))
    off = [label for label in kept if said.get(label) == "other-thing"]
    unsure = [label for label in kept if said.get(label) not in ("same-thing", "other-thing")]
    return {"misfiled": "yes" if off else ("unknown" if unsure else "no"), "lines": _pasted(off, store), "could_not_tell": unsure,
            "checked": len(kept), "agreed": sum(1 for label in kept if said.get(label) == "same-thing")}


SET_ASIDE = ("neither", "unrelated", "allows-it")   # every first answer that keeps a line out of the claims


def dropped(seen: object, built: object, about_r: object, about_s: object, store: object) -> dict:
    """The check a "no" gets: a line its first room set aside (neither, unrelated, or allows-it: all three keep it
    out of the claims), which the blind room says is about the very thing asked. Marked, never put back by this
    level. (In the run of 29 Nov the one line that shows the ability was said "general" and nothing looked.)"""
    first = {**_said(seen), **_said(built)}
    second = {**_said(about_r), **_said(about_s)}
    aside = _order(label for label, word in first.items() if word in SET_ASIDE)
    back = [label for label in aside if second.get(label) == "same-thing"]
    unsure = [label for label in aside if second.get(label) not in ("same-thing", "other-thing")]
    return {"dropped_but_about": "yes" if back else ("unknown" if unsure else "no"), "lines": _pasted(back, store),
            "could_not_tell": unsure, "checked": len(aside), "agreed": sum(1 for label in aside if second.get(label) == "other-thing")}


def unjudged(seen: object, built: object, about_r: object, about_s: object, store: object) -> dict:
    """A first room's "could not tell" compared with the blind room: lines not judged that the blind room says are
    about the very thing asked (pasted from the store), and lines not judged that it says are about something
    else. A mark for the owner; the level counts such a line for nothing either way."""
    first = {**_said(seen), **_said(built)}
    second = {**_said(about_r), **_said(about_s)}
    open_lines = _order(label for label, word in first.items() if word == "unknown")
    about = [label for label in open_lines if second.get(label) == "same-thing"]
    other = [label for label in open_lines if second.get(label) == "other-thing"]
    unsure = [label for label in open_lines if label not in about and label not in other]
    return {"unjudged_but_about": "yes" if about else ("unknown" if unsure else "no"), "lines": _pasted(about, store),
            "about_something_else": other, "could_not_tell": unsure, "checked": len(open_lines)}


_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*[A-Za-z0-9_]")
_QUOTED = re.compile(r'"([^"]{3,80})"')


def code_names(text: str) -> set[str]:
    """The names in a line that a script can recognise without judging: a word with a capital inside it
    (uploadNote), a dot between letters (sync.enabled, a host name) or an underscore inside it, and anything the
    line itself puts in double quotes. The redaction marks are not names."""
    found = set()
    for word in _NAME.findall(text):
        if re.search(r"[a-z0-9][A-Z]", word) or re.search(r"[A-Za-z]\.[A-Za-z]", word) or "_" in word.strip("_"):
            found.add(word)
    found |= {name.strip() for name in _QUOTED.findall(text) if MARK not in name and CRED not in name}
    return {name for name in found if name}


def named_together(grounded: object, seen: object, built: object, store: object) -> dict:
    """A check beside the blind rooms, which can be wrong the same way as the first room: a line that was set
    aside, yet names the same code or quoted name as a line the level counts. A word match, not a judgement.
    Each such line is pasted from the store; the pairs say which counted line and which name."""
    rows = _store_rows(store)
    first = {**_said(seen), **_said(built)}
    counted = list(dict.fromkeys(str(item) for cid in ("seen", "not_seen", "built") for item in (_claims(grounded).get(cid) or {}).get("lines") or []))
    aside = _order(label for label, word in first.items() if word in SET_ASIDE and label not in counted)
    names = {label: code_names(rows.get(label, "")) for label in aside + counted}
    pairs = []
    for label in aside:
        shared = {other: sorted(names[label] & names[other]) for other in counted if names[label] & names[other]}
        if shared:
            pairs.append({"line": label, "answered": first[label], "with": sorted(shared, key=lambda item: (item[:1], int(item[1:]) if item[1:].isdigit() else 0)),
                          "names": sorted({name for found in shared.values() for name in found})})
    return {"named_together": "yes" if pairs else "no", "lines": _pasted([pair["line"] for pair in pairs], store), "pairs": pairs,
            "checked": len(aside), "counted_lines": len(counted), "how": "a script's word match on code names and quoted names, not a judgement"}


def _pair_words(together: object) -> list[str]:
    pairs = together.get("pairs") if isinstance(together, dict) and isinstance(together.get("pairs"), list) else []
    return ["%s (with %s: %s)" % (pair.get("line"), ", ".join(map(str, pair.get("with") or [])), ", ".join(map(str, pair.get("names") or [])))
            for pair in pairs if isinstance(pair, dict)]


# ---- fix 4: the marks of the second look, written into the file the reader gets ---------------------------------

DOUBT = "  ^ doubted by the second look: its blind room says this line is about something else"
LOOK_HEAD = "## Second look (one blind room per line; marks only, nothing above was changed)"


def _picks(obj: object, key: str) -> list[tuple[str, str]]:
    """(id, text) of the lines a second-look file pasted, when it said yes."""
    if not isinstance(obj, dict) or obj.get(key) != "yes" or not isinstance(obj.get("lines"), list):
        return []
    return [(str(pick.get("id")), str(pick.get("text"))) for pick in obj["lines"] if isinstance(pick, dict)]


NOT_QUOTED = '- Not quoted above; its room answered "%s":'
NOT_ASKED = "- Not quoted above; no room was asked about it:"


def findings_marked(report: str, misfiled_file: object, dropped_file: object, unjudged_file: object, together: object = None,
                    seen: object = None, built: object = None, store: object = None) -> str:
    """The findings as the reader gets them: the findings file as it stands, a mark under each quoted line the
    second look doubts, and a last part that pastes the lines the second look would bring back. Nothing of the
    findings is changed or removed; the read-back room proves that."""
    doubted = [label for label, _text in _picks(misfiled_file, "misfiled")]
    out = []
    for row in report.rstrip("\n").split("\n"):
        out.append(row)
        match = _LABEL.match(row)
        if match and match.group(1) in doubted:
            out.append(DOUBT)
    listed = lambda obj, key: [str(item) for item in obj.get(key) or []] if isinstance(obj, dict) and isinstance(obj.get(key), list) else []  # noqa: E731
    part = []
    if doubted:
        part.append("- Quoted above, but its blind room says the line is about something else: " + ", ".join(doubted) + ".")
    back = _picks(dropped_file, "dropped_but_about")
    if back:
        part.append("- Set aside by its first room, but its blind room says the line is about the very thing asked:")
        part += [f"{label}: {text}" for label, text in back]
    about = _picks(unjudged_file, "unjudged_but_about")
    if about:
        part.append("- Not judged by its first room, and its blind room says the line is about the very thing asked:")
        part += [f"{label}: {text}" for label, text in about]
    if listed(unjudged_file, "about_something_else"):
        part.append("- Not judged by its first room; its blind room says the line is about something else: " + ", ".join(listed(unjudged_file, "about_something_else")) + ".")
    unsure = _order(listed(misfiled_file, "could_not_tell") + listed(dropped_file, "could_not_tell") + listed(unjudged_file, "could_not_tell"))
    if unsure:
        part.append("- The second look could not tell about: " + ", ".join(unsure) + ".")
    if _pair_words(together):
        part.append("- Set aside, but it names the same code or quoted name as a counted line (a script's word match, not a judgement): "
                    + "; ".join(_pair_words(together)) + ".")
    if any(not isinstance(obj, dict) for obj in (misfiled_file, dropped_file, unjudged_file, together)):
        part.append("- A file of the second look was not read; its marks are missing here.")
    part = part or ["- nothing to mark"]
    # every line of the evidence is either quoted above or listed here with the label its first room gave
    rows = _store_rows(store) if isinstance(store, dict) else {}
    first = {**_said(seen), **_said(built)}
    quoted = set(_labels(report))
    left = [label for label in _order(label for label in rows if _LABEL.match(label + ": x")) if label not in quoted]
    for word in ("neither", "unrelated", "allows-it", "unknown", "happening", "without", "does-it"):
        group = [label for label in left if first.get(label) == word]
        if group:
            part.append(NOT_QUOTED % word)
            part += [f"{label}: {rows[label]}" for label in group]
    rest = [label for label in left if label not in first]
    if rest:
        part.append(NOT_ASKED)
        part += [f"{label}: {rows[label]}" for label in rest]
    if not isinstance(store, dict):
        part.append("- The store was not read; the lines that are not quoted above are not listed here.")
    return "\n".join(out + ["", LOOK_HEAD, *part]) + "\n"


def findings_marked_quoted(marked: str, report: str, store: object) -> dict:
    """out/findings-marked.md read back: every source and every quoted line (the pasted second-look lines too),
    held to the store; and `body_same`: with the marks and the last part taken away it is out/findings.md."""
    reader = _Reader(store)
    _read_sourced(reader, marked)
    body = marked.split("\n\n" + LOOK_HEAD, 1)[0] + "\n"
    body = "\n".join(row for row in body.split("\n") if row != DOUBT)
    return _report(reader, "out/findings-marked.md", body_same=body == report and LOOK_HEAD in marked,
                   doubt_marks=marked.split("\n").count(DOUBT))


# ---- Level gate ------------------------------------------------------------------------------------------------

QUOTED_FILES = (("evidence-quoted", "picks"), ("kits-quoted", "picks"), ("slots-r-quoted", "picks"), ("slots-s-quoted", "picks"),
                ("gap-kit-quoted", "picks"), ("findings-quoted", "picks"), ("about-slots-r-quoted", "picks"),
                ("about-slots-s-quoted", "picks"), ("spot-misfiled", "lines"), ("spot-dropped", "lines"),
                ("spot-unjudged", "lines"), ("findings-marked-quoted", "picks"), ("spot-named-together", "lines"))


def quotes_gate(files: dict) -> dict:
    """Counts the quotes that were read back. Each of those files passed its own fingerprint lock before this room
    could read it; this room adds them up for the receipt and says so when a file is missing, holds a quote
    that is in no store, or carries a question that is not the scrubbed one."""
    wrong, counts = [], {}
    for name, key in QUOTED_FILES:
        report = files.get(name)
        if not isinstance(report, dict) or not isinstance(report.get(key), list):
            wrong.append(f"out/{name}.json was not read")
            continue
        picks = report[key]
        if any(not isinstance(pick, dict) or not pick.get("text") or str(pick.get("id", "")).startswith("NOT-IN-STORE") for pick in picks):
            wrong.append(f"out/{name}.json holds a quote that is in no store")
        if report.get("body_same") is False:
            wrong.append(f"out/{name}.json read a marked findings file that is not the findings plus marks")
        if report.get("question_same") is False:
            wrong.append(f"out/{name}.json read a slot whose question is not the one in out/question.md")
        counts[name] = len(picks)
    return {"ok": not wrong, "wrong": wrong, "quotes": counts, "total": sum(counts.values()), "files": len(counts)}


def receipt(report: str, grounded: object, evidence_check: object, read_check_file: object, report_check: object,
            misfiled_file: object, dropped_file: object, quotes_check: object, about_r: object, about_s: object,
            unjudged_file: object = None, together: object = None) -> dict:
    """Level gate. 'ready' is computed from the four gates and from working the RESULT line out again. An honest
    'unknown' result is a ready investigation. Every count, every mark of the second look and everything left
    out or unknown is listed; nothing here is a model's word."""
    lines = [row for row in report.split("\n") if row.startswith("RESULT: ")]
    line = lines[0] if lines else ""
    rows = grounded.get("claims") if isinstance(grounded, dict) and isinstance(grounded.get("claims"), list) else []
    four = [claim.get("id") if isinstance(claim, dict) else None for claim in rows] == ["seen", "not_seen", "built", "gap"]
    count = lambda label: sum(1 for claim in rows if isinstance(claim, dict) and claim.get("label") == label)  # noqa: E731
    ok = lambda gate: isinstance(gate, dict) and gate.get("ok") is True  # noqa: E731
    get = lambda obj, key, kind, default: obj.get(key) if isinstance(obj, dict) and type(obj.get(key)) is kind else default  # noqa: E731
    names = lambda obj, key: [str(item) for item in get(obj, key, list, [])]  # noqa: E731
    ids = lambda obj: [str(pick.get("id")) for pick in get(obj, "lines", list, []) if isinstance(pick, dict)]  # noqa: E731
    raised = get(read_check_file, "static_claimed_as_runtime", int, -1)
    computed = four and len(lines) == 1 and line == result_line(grounded)
    look = get(misfiled_file, "misfiled", str, "unanswered")
    look = look if look in ("yes", "no", "unknown") else "unanswered"
    back = get(dropped_file, "dropped_but_about", str, "unanswered")
    back = back if back in ("yes", "no", "unknown") else "unanswered"
    open_about = get(unjudged_file, "unjudged_but_about", str, "unanswered")
    first_said = get(read_check_file, "said", dict, {})
    aside = {word: _order(str(label) for label, said in first_said.items() if said == word) for word in SET_ASIDE}
    quoted = set(_labels(report))
    every = _order(list(map(str, first_said)) + names(grounded, "not_asked"))
    unknown_part = report.split("## Unknown", 1)[1] if "## Unknown" in report else ""
    entries = [row for row in unknown_part.split("\n") if row.startswith("- ") and row != "- none recorded"]
    second = {word: sum(get(get(half, "counts", dict, {}), word, int, 0) for half in (about_r, about_s)) for word in ("same-thing", "other-thing", "unknown")}
    known = {
        "lines_no_room_was_asked_about": names(grounded, "not_asked"),
        "lines_too_long_for_a_room": names(evidence_check, "too_long"),
        "lines_a_room_could_not_judge": names(grounded, "unknown_lines"),
        "lines_picked_both_ways": names(grounded, "contested"),
        "lines_not_word_for_word_the_owners_because_redacted": names(evidence_check, "lines_changed_by_redaction"),
        "source_headings_changed_by_redaction": names(evidence_check, "headings_changed_by_redaction"),
        "first_answers_that_were_the_empty_slot_answer": names(read_check_file, "said_no_line_for_a_line"),
        "answers_with_extra_keys": names(read_check_file, "answers_with_extra_keys") + names(about_r, "answers_with_extra_keys") + names(about_s, "answers_with_extra_keys"),
        "gap_sentence_refused_because": names(read_check_file, "gap_sentence_refused_because"),
        "gap_could_not_be_told": ["gap"] if get(read_check_file, "gap", str, "") == "unknown" else [],
        "second_look_kept_but_about_something_else": ids(misfiled_file) if look == "yes" else [],
        "second_look_set_aside_but_about_the_thing": ids(dropped_file) if back == "yes" else [],
        "second_look_not_judged_but_about_the_thing": ids(unjudged_file) if open_about == "yes" else [],
        "second_look_not_judged_and_about_something_else": names(unjudged_file, "about_something_else"),
        "set_aside_but_names_the_same_code_as_a_counted_line": _pair_words(together),
        "second_look_could_not_tell": _order(names(misfiled_file, "could_not_tell") + names(dropped_file, "could_not_tell") + names(unjudged_file, "could_not_tell")),
        "quoted_lines_sharing_no_word_with_the_question": names(report_check, "quotes_sharing_no_word_with_the_question"),
        "ledger_fields_nobody_recorded": ["date", "tool_used"],
    }
    marks = []
    if known["second_look_kept_but_about_something_else"]:
        marks.append("A blind second look says these quoted lines are about something other than the question: " + ", ".join(known["second_look_kept_but_about_something_else"]) + ".")
    if known["second_look_set_aside_but_about_the_thing"]:
        marks.append("A blind second look says these lines, set aside by their first room, are about the very thing asked: " + ", ".join(known["second_look_set_aside_but_about_the_thing"]) + ".")
    if known["second_look_not_judged_but_about_the_thing"]:
        marks.append("Not judged by their first room, and a blind second look says they are about the very thing asked: " + ", ".join(known["second_look_not_judged_but_about_the_thing"]) + ".")
    if known["second_look_not_judged_and_about_something_else"]:
        marks.append("Not judged by their first room; a blind second look says they are about something else: " + ", ".join(known["second_look_not_judged_and_about_something_else"]) + ".")
    if known["set_aside_but_names_the_same_code_as_a_counted_line"]:
        marks.append("Set aside, but names the same code or quoted name as a counted line (a script's word match, not a judgement): "
                     + "; ".join(known["set_aside_but_names_the_same_code_as_a_counted_line"]) + ".")
    if known["second_look_could_not_tell"] or "unanswered" in (look, back, open_about):
        marks.append("The second look could not tell about: " + (", ".join(known["second_look_could_not_tell"]) or "(its file was not read)") + ".")
    if known["quoted_lines_sharing_no_word_with_the_question"]:
        marks.append("These quoted lines share no word with the question (a script's word match, not a judgement): " + ", ".join(known["quoted_lines_sharing_no_word_with_the_question"]) + ".")
    if known["lines_no_room_was_asked_about"]:
        marks.append("No room was asked about these lines of evidence: " + ", ".join(known["lines_no_room_was_asked_about"]) + ".")
    if known["lines_a_room_could_not_judge"]:
        marks.append("Their rooms could not tell what these lines show: " + ", ".join(known["lines_a_room_could_not_judge"]) + ".")
    if known["gap_sentence_refused_because"]:
        marks.append("The sentence naming the missing fact was set aside: " + "; ".join(known["gap_sentence_refused_because"]) + ".")
    gates = {"evidence": ok(evidence_check), "read": ok(read_check_file), "report": ok(report_check), "quotes": ok(quotes_check)}
    return {"result_line": line, "result_line_recomputed": bool(computed),
            "retained_evidence_count": get(grounded, "cited_lines", int, 0),
            "deliverable": "out/findings-marked.md",
            "claims_labelled_observation": count("Observation"), "claims_labelled_inference": count("Inference"),
            "claims_labelled_unknown": count("Unknown"), "claims_note": "These three count the four claims (seen, not seen, built, gap), not lines of evidence.",
            "entries_in_the_findings_unknown_part": len(entries),
            "lines_set_aside": aside, "lines_set_aside_count": sum(len(value) for value in aside.values()),
            "lines_the_findings_do_not_quote": [label for label in every if label not in quoted],
            "the_findings_leave_out": ["the text of every line they do not quote (ids are in lines_the_findings_do_not_quote; the text is in out/findings-marked.md)",
                                       "the Scope lines of the owner's file (target and mode)",
                                       "what the source headings mean for the result: they are printed, not judged",
                                       "the marks of the second look and the text of the lines not quoted: those are in out/findings-marked.md, not in out/findings.md"],
            "named_together_checked": get(together, "checked", int, -1),
            "static_claimed_as_runtime": raised, "leaks": get(report_check, "leaks", int, -1),
            "gates": gates, "ready": bool(computed and all(gates.values()) and raised == 0),
            "counts": {"lines_supplied": get(evidence_check, "lines_supplied", int, -1),
                       "first_read": {"asked": get(read_check_file, "slot_rooms_asked", int, -1), "empty_slots": get(read_check_file, "slots_empty", int, -1),
                                      "not_asked": len(known["lines_no_room_was_asked_about"]),
                                      "happening": get(read_check_file, "lines_said_happening", int, -1), "without": get(read_check_file, "lines_said_without", int, -1),
                                      "neither": get(read_check_file, "lines_said_neither", int, -1), "does-it": get(read_check_file, "lines_said_does_it", int, -1),
                                      "allows-it": get(read_check_file, "lines_said_allows_it", int, -1), "unrelated": get(read_check_file, "lines_said_unrelated", int, -1),
                                      "unknown": get(read_check_file, "lines_said_unknown", int, -1)},
                       "gap": {"answer": get(read_check_file, "gap", str, "unanswered"), "sentence": get(read_check_file, "gap_sentence", str, "not-asked")},
                       "second_look": {"asked": get(about_r, "asked", int, -1) + get(about_s, "asked", int, -1),
                                       "empty_slots": get(about_r, "empty_slots", int, -1) + get(about_s, "empty_slots", int, -1), **second,
                                       "kept_lines_checked": get(misfiled_file, "checked", int, -1), "set_aside_lines_checked": get(dropped_file, "checked", int, -1),
                                       "not_judged_lines_checked": get(unjudged_file, "checked", int, -1)},
                       "quotes_read_back": get(quotes_check, "total", int, -1), "ledger_rows": get(evidence_check, "ledger_rows", int, -1)},
            "known_failures": known, "known_failure_count": sum(len(value) for value in known.values()),
            "not_asked": known["lines_no_room_was_asked_about"], "second_look": look, "second_look_lines": known["second_look_kept_but_about_something_else"],
            "second_look_dropped": back, "second_look_not_judged": open_about, "marks": marks, "mark_count": len(marks),
            "program_run_or_changed": False, "sent_anywhere": False,
            "scope_note": "No room of this level can run, contact, send or change anything. The two false values state that scope; they were not observed."}


# ---- Dispatch --------------------------------------------------------------------------------------------------

def _numbered(pattern: str) -> list[str]:
    return [pattern % number for number in range(1, SLOTS + 1)]


R_ANSWERS, S_ANSWERS = _numbered("out/a-r%d.json"), _numbered("out/a-s%d.json")
R_SLOTS, S_SLOTS = _numbered("out/slot-r%d.md"), _numbered("out/slot-s%d.md")
R_ABOUT, S_ABOUT = _numbered("out/about-r%d.json"), _numbered("out/about-s%d.json")
R_ABOUT_SLOTS, S_ABOUT_SLOTS = _numbered("out/about-slot-r%d.md"), _numbered("out/about-slot-s%d.md")
KIT = {"R": "out/kit-runtime.md", "S": "out/kit-static.md"}
SOURCE, STORE, QUESTION = "in/rea-evidence.md", "out/evidence-store.json", "out/question.md"


def step(station: str, text, data) -> str:
    """What one script room writes. text(path) and data(path) read the room's input files."""

    def dump(value: dict) -> str:
        return json.dumps(value, indent=1) + "\n"

    numbered = re.fullmatch(r"rea-(slot|about-slot)-([rs])(\d{1,2})", station or "")
    if numbered and 1 <= int(numbered.group(3)) <= SLOTS:
        kind, number = numbered.group(2).upper(), int(numbered.group(3))
        make = slot if numbered.group(1) == "slot" else about_slot
        return make(text(KIT[kind]), text(QUESTION), kind, number)
    if station == "rea-redact":
        return redact(text(SOURCE))
    if station == "rea-question":
        return question(text(SOURCE), text("in/task.txt"))
    if station == "rea-label-evidence":
        return label_evidence(text("out/evidence-clean.md"))
    if station == "rea-evidence-store":
        return evidence_store(text("out/evidence.md"))
    if station == "rea-evidence-quoted":
        return dump(evidence_quoted(text("out/evidence.md"), data(STORE)))
    if station == "rea-ledger":
        return dump(ledger(text(SOURCE), text("out/evidence.md")))
    if station == "rea-evidence-gate":
        return dump(evidence_gate(text(SOURCE), text("out/evidence-clean.md"), text("out/evidence.md"), data(STORE),
                                  data("out/evidence-ledger.json"), data("out/evidence-quoted.json")))
    if station == "rea-kit-runtime":
        return kit(text("out/evidence.md"), "R")
    if station == "rea-kit-static":
        return kit(text("out/evidence.md"), "S")
    if station == "rea-kits-quoted":
        return dump(kits_quoted(text(KIT["R"]), text(KIT["S"]), data(STORE)))
    if station in ("rea-slots-quoted-r", "rea-slots-quoted-s"):
        kind = station[-1].upper()
        files = R_SLOTS if kind == "R" else S_SLOTS
        return dump(slots_quoted([text(path) for path in files], data(STORE), text(QUESTION), kind, f"{files[0]} .. {files[-1]}"))
    if station in ("rea-about-slots-quoted-r", "rea-about-slots-quoted-s"):
        kind = station[-1].upper()
        files = R_ABOUT_SLOTS if kind == "R" else S_ABOUT_SLOTS
        return dump(slots_quoted([text(path) for path in files], data(STORE), text(QUESTION), kind, f"{files[0]} .. {files[-1]}"))
    if station == "rea-collect-seen":
        return dump(collect(text(KIT["R"]), "R", "seen", "happening", [data(path) for path in R_ANSWERS]))
    if station == "rea-collect-not-seen":
        return dump(collect(text(KIT["R"]), "R", "not_seen", "without", [data(path) for path in R_ANSWERS]))
    if station == "rea-collect-built":
        return dump(collect(text(KIT["S"]), "S", "built", "does-it", [data(path) for path in S_ANSWERS]))
    if station == "rea-read-check-r":
        return dump(read_check(text(KIT["R"]), "R", [data(path) for path in R_ANSWERS],
                               {"seen": data("out/a-seen.json"), "not_seen": data("out/a-not-seen.json")}))
    if station == "rea-read-check-s":
        return dump(read_check(text(KIT["S"]), "S", [data(path) for path in S_ANSWERS], {"built": data("out/a-built.json")}))
    if station == "rea-gap-kit":
        return gap_kit(text(QUESTION), text(KIT["R"]), text(KIT["S"]), data("out/a-seen.json"), data("out/a-not-seen.json"), data("out/a-built.json"))
    if station == "rea-gap-kit-quoted":
        return dump(gap_kit_quoted(text("out/gap-kit.md"), data(STORE)))
    if station == "rea-gap-slot":
        return gap_slot(text("out/gap-kit.md"), data("out/a-gap-any.json"))
    if station == "rea-gap-check":
        return dump(gap_check(text(SOURCE), text("out/gap-slot.md"), text("out/gap-missing.md")))
    if station == "rea-collect-gap":
        return dump(collect_gap(data("out/a-gap-any.json"), data("out/gap-check.json")))
    if station == "rea-ground":
        return dump(ground(text(KIT["R"]), text(KIT["S"]), data("out/a-seen.json"),
                           data("out/a-not-seen.json"), data("out/a-built.json"), data("out/a-gap.json")))
    if station == "rea-guard":
        return dump(guard(data("out/grounded.json")))
    if station == "rea-read-gate":
        return dump(read_gate(text("out/evidence.md"), text(KIT["R"]), text(KIT["S"]), data("out/read-check-r.json"),
                              data("out/read-check-s.json"), data("out/a-seen.json"), data("out/a-not-seen.json"),
                              data("out/a-built.json"), data("out/a-gap-any.json"), data("out/gap-check.json"),
                              data("out/a-gap.json"), data("out/grounded.json"), data("out/rea-guard.json")))
    if station == "rea-findings":
        return findings(text(SOURCE), text("in/task.txt"), text(KIT["R"]), text(KIT["S"]),
                        data("out/a-gap.json"), data("out/grounded.json"))
    if station == "rea-findings-quoted":
        return dump(findings_quoted(text("out/findings.md"), data(STORE)))
    if station == "rea-leak-check":
        return dump(leak_check(text(SOURCE), text("out/findings.md")))
    if station == "rea-report-gate":
        return dump(report_gate(text("out/evidence.md"), text("out/findings.md"), data("out/leak-check.json"),
                                data("out/grounded.json"), data("out/findings-quoted.json")))
    if station == "rea-collect-about-r":
        return dump(collect_about(text(KIT["R"]), "R", [data(path) for path in R_ABOUT]))
    if station == "rea-collect-about-s":
        return dump(collect_about(text(KIT["S"]), "S", [data(path) for path in S_ABOUT]))
    if station == "rea-collect-misfiled":
        return dump(misfiled(data("out/grounded.json"), data("out/about-r.json"), data("out/about-s.json"), data(STORE)))
    if station == "rea-collect-dropped":
        return dump(dropped(data("out/a-seen.json"), data("out/a-built.json"), data("out/about-r.json"), data("out/about-s.json"), data(STORE)))
    if station == "rea-collect-unjudged":
        return dump(unjudged(data("out/a-seen.json"), data("out/a-built.json"), data("out/about-r.json"), data("out/about-s.json"), data(STORE)))
    if station == "rea-findings-marked":
        return findings_marked(text("out/findings.md"), data("out/spot-misfiled.json"), data("out/spot-dropped.json"), data("out/spot-unjudged.json"),
                               data("out/spot-named-together.json"), data("out/a-seen.json"), data("out/a-built.json"), data(STORE))
    if station == "rea-named-together":
        return dump(named_together(data("out/grounded.json"), data("out/a-seen.json"), data("out/a-built.json"), data(STORE)))
    if station == "rea-findings-marked-quoted":
        return dump(findings_marked_quoted(text("out/findings-marked.md"), text("out/findings.md"), data(STORE)))
    if station == "rea-quotes-gate":
        return dump(quotes_gate({name: data(f"out/{name}.json") for name, _key in QUOTED_FILES}))
    if station == "rea-receipt":
        return dump(receipt(text("out/findings.md"), data("out/grounded.json"), data("out/evidence-check.json"),
                            data("out/read-check.json"), data("out/report-check.json"), data("out/spot-misfiled.json"),
                            data("out/spot-dropped.json"), data("out/quotes-check.json"), data("out/about-r.json"), data("out/about-s.json"),
                            data("out/spot-unjudged.json"), data("out/spot-named-together.json")))
    raise ValueError("Station contract mismatch")


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station, outputs = contract.get("station_id"), contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each REA step writes one file")

    def text(path: str) -> str:
        return (incoming / path).read_bytes().decode("utf-8")   # bytes, so a fingerprint is of the file as it is

    def data(path: str) -> object:
        try:
            return json.loads(text(path))
        except ValueError:
            return None  # a file that is not JSON is an answer that was not given; the gates say so

    wrote = step(station, text, data)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_bytes(wrote.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
