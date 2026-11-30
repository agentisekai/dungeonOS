"""Offline deterministic steps of the Website Builder level (round 4, 2026-11-29). One file, standard library only;
no model. The list of rooms, their files and their locks is in spec.py.

The level builds one small single-page site as one self-contained .html file from a short brief. Every sentence a
visitor reads on that page is a line of the brief, pasted by id from a store of fingerprinted pieces and read back
under the quote lock (json_pieces_match_store). No model writes a word of the page: the model rooms say what kind
of line a line is, which stored piece is the name, which of four headings and four palettes fits.

GENERAL parts (the slot number is the only difference between the numbered copies):
  website-number-brief       cut a source into labelled lines (B1, B2, ...)
  website-brief-store        cut a source into fingerprinted pieces (the store), by the level's own labels
  website-*-quoted           read-back for the quote lock: every pasted line of a file as {"id", "text"}
  website-slot-NN            slot k of n: ONE candidate line, or EMPTY-SLOT and the answer when there is none
  website-drop-slot-NN       slot k of n, only when the first answer about that line would leave it out
  website-kinds, -drops      collect the answers of numbered rooms
  website-quotes-gate        count the quotes that were read back
PRIVATE parts (they know the subject):
  website-presort            places the lines a script can place for certain (a detail, a builder instruction)
  website-palette-kit        what the brief says about look or sound; answers itself when a script can
  website-plan-collect, website-plan-gate, website-kit-top, website-kit-about, website-heading-kit
  website-name-store, website-name-slot, website-says-slot, website-name-check
  website-write-top, website-write-about   paste the planned lines by id (these two were model rooms)
  website-tidy, website-write-gate, website-assemble, website-lint, website-build-gate
  website-page-text, website-page-store, website-name-kit, website-receipt

The old pack asked a model to write {"station_id": "lint_web_ui", "passed": true} and
{"wcag_checked": true, "zero_important_hacks": true}. No page existed and nothing ran the linter.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

_LABEL = re.compile(r"^(B\d{1,4}):\s*(.*)$")
_NUMBER = re.compile(r"\$?\d[\d,]*(?:\.\d+)?%?")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"')]+", re.I)
_ABBREVIATION = re.compile(r"(?:\b(?:Dr|Mr|Mrs|Ms|Prof|St|Mt|No|vs|Jr|Sr|e\.g|i\.e)|\b[A-Z])\.$")

# name: page background, text, accent (header band and links), text on the accent
PALETTES = {
    "plain": ("#ffffff", "#1a1a1a", "#1f3a5f", "#ffffff"),
    "warm": ("#fff8ee", "#2b2118", "#8a3b12", "#ffffff"),
    "cool": ("#f5f9fc", "#14212b", "#0b4f6c", "#ffffff"),
    "green": ("#f6faf4", "#1b2a1e", "#1f6b3a", "#ffffff"),
}
_TOKENS = ("bg", "fg", "accent", "on-accent")
MIN_CONTRAST = 4.5

# a colour the brief names outright, and the palette that has it
COLOUR_WORDS = {"green": "green", "blue": "cool", "teal": "cool", "turquoise": "cool", "orange": "warm", "red": "warm",
                "rust": "warm", "brown": "warm", "cream": "warm", "terracotta": "warm", "white": "plain", "navy": "plain",
                "black": "plain", "grey": "plain", "gray": "plain"}
_STYLE_NOUNS = r"tone|voice|colou?rs?|fonts?|typeface|style|look|sound|palette|layout|design|wording"
_INSTRUCTION = re.compile(
    r"^(?:please\s+)?(?:(?:keep|use|make|avoid|do not|don't|no|write|prefer|choose|pick)\b.*\b(?:" + _STYLE_NOUNS + r")\b"
    r"|use\s+(?:a\s+|the\s+)?(?:" + "|".join(COLOUR_WORDS) + r")(?:\s+(?:if|throughout|where|as|for the (?:page|site))\b|\s*[.!]?$))", re.I)

# one model room per candidate line; each answers with one of these kinds ("unsure" is read as "unknown")
SLOTS = 14
KINDS = ("name", "what", "offer", "detail", "builder", "none", "unknown")
EMPTY_SLOT = 'EMPTY-SLOT\n{"kind": "none"}\n'
SLOT_TITLE = "One line from the brief for a one-page website:"
# an answer that would leave a line off the page is checked a second time, blind, by another room
SECOND_CHECK = ("builder", "none", "unknown")
READERS = ("visitor", "builder", "neither", "unknown")
LEAVES_OUT = ("builder", "neither")
EMPTY_DROP = 'EMPTY-SLOT\n{"reader": "not-asked"}\n'
NOTE_SLOTS = 4            # builder notes a script set aside by its pattern, each shown to a blind room
EMPTY_NOTE = 'EMPTY-SLOT\n{"written_for": "not-asked"}\n'
PALETTE_KIT_TITLE = "What the brief says about the look or sound of the site:"
HEADING_KIT_TITLE = "Lines one section of a web page will show:"
NAME_SLOT_TITLE = "From the brief for a one-page website:"
NAME_KIT_TITLE = "The main heading of a web page:"
NAME_IN_IT = "The name in it: "
KIT_BYTES = 1200          # the most a kit shows a model room; what is not shown is counted in the kit
NAME_MAX = 6              # the most pieces the name room is offered
LOOK_LINES, LOOK_BYTES = 8, 700   # what the second look is shown of the page: its first lines
# the words on the page that are not the brief: the section headings a room may choose from (by label), and the menu
HEADINGS = {"do": "What you can do here", "offer": "What we offer", "how": "How it works", "about": "About"}
FIXED_WORDS = tuple(dict.fromkeys(list(HEADINGS.values()) + ["About", "Details", "Back to top"]))
SITE_TYPES = ("landing-page", "portfolio", "web-app", "documentation", "unknown")
QUOTED_FILES = ("brief-quoted", "slots-quoted", "drop-slots-quoted", "note-slots-quoted", "palette-kit-quoted", "kits-quoted",
                "sections-quoted", "page-quoted", "look-quoted")
QUOTE_KEYS = ("picks", "name")
# what a script can place for certain: a line that holds one of these is a detail a visitor must get exactly
_CERTAIN_DETAIL = (
    ("an e-mail address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("a link", re.compile(r"(?:https?://|www\.)\S+", re.I)),
    ("a clock time", re.compile(r"\b\d{1,2}(?::\d{2})?\s?(?:am|pm|a\.m\.|p\.m\.)(?!\w)|\b\d{1,2}:\d{2}\b", re.I)),
    ("a price", re.compile(r"[$£€]\s?\d|\b\d[\d,.]*\s?(?:dollars?|euros?|pounds?|usd|eur|gbp)\b", re.I)),
    ("a phone number", re.compile(r"(?<![\w.])\+?\d[\d ()-]{6,}\d(?![\w.])")),
)
# the examples the two writer pages show (another subject). A section that is the example is refused.
WRITE_EXAMPLES = {"top": "Harbour Kite Club A club for people who fly kites on the east pier.",
                  "about": "What the club does We meet on the pier and lend kites to anyone who wants to try."}
_GENERIC_HEADINGS = ("welcome", "about", "about us", "introduction", "intro", "overview", "info", "information", "heading")

_ALLOWED = ("h1", "h2", "h3", "p", "ul", "ol", "li", "strong", "em", "b", "i", "a", "br")
_BLOCKS = ("h1", "h2", "h3", "p", "ul", "ol")
_TEXT_BLOCKS = ("h1", "h2", "h3", "p", "li")
_NO_BLOCK_INSIDE = ("h1", "h2", "h3", "p")
_DROP_WITH_TEXT = ("script", "style", "title", "iframe", "object", "svg", "form")
_VOID = ("meta", "link", "br", "img", "hr", "input", "source", "area", "base", "col", "embed", "track", "wbr")
_GOOD_HREF = re.compile(r"^(?:mailto:|tel:|https?://|#)", re.I)

KIT_TOP_TITLE = "What the top of the page may say:"
KIT_ABOUT_TITLE = "What the section may say:"

# what this level builds, whatever is asked; and words in a request that name something it does not build
BUILT = {"pages": 1, "site_archetype": "landing-page", "css_strategy": "vanilla-css-tokens"}
_NOT_BUILT = (
    (r"\btailwind\b", "Tailwind was named: the page uses plain CSS variables instead"),
    (r"\bcss[- ]modules?\b", "CSS modules were named: the page uses plain CSS variables instead"),
    (r"\bportfolio\b", "a portfolio was named: one landing page is built"),
    (r"\b(?:documentation|docs)\b", "a documentation site was named: one landing page is built"),
    (r"\bweb[- ]app(?:lication)?\b", "a web app was named: one static page is built, with no behaviour"),
    (r"\b(?:multi-?page|several pages|(?:\d+|two|three|four|five|six|seven|eight|nine|ten)[- ]pages?|pages|routes)\b", "more than one page was named: one page is built; its routes are in-page links"),
    (r"\b(?:deploy\w*|publish\w*|go live|host(?:ed|ing)?)\b", "deploying was named: nothing is deployed, published or sent"),
    (r"\b(?:images?|photos?|pictures?|logo)\b", "images were named: the page has none"),
    (r"\bforms?\b", "a form was named: the page has none; an e-mail address becomes a mailto link"),
    (r"https?://", "a link was given as a reference: nothing was fetched (no network)"),
)


def _squash(text: str) -> str:
    return " ".join(text.split())


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _label(answer: object, key: str) -> object:
    """A room's one-word answer, read the way the json_one_of lock reads it: spaces around it and letter case do
    not count (the lock lets " Yes" through; a script must not then read it as something else)."""
    value = answer.get(key) if isinstance(answer, dict) else None
    return value.strip().lower() if isinstance(value, str) else value


def _ids(value: object) -> list:
    """The ids of a pointing answer: a list of {"id": ...}, or one such object (the lock accepts both)."""
    value = [value] if isinstance(value, dict) else (value if isinstance(value, list) else [])
    return list(dict.fromkeys(item["id"] for item in value if isinstance(item, dict) and isinstance(item.get("id"), str)))


# ---------------------------------------------------------------- the quote lock: stores, and quotes read back
# Owner: "it's the tokenization of a source. If they pick something. It's source should be put in the lock and their
# fingerprints should agree"; "we want quotes that are accurate numbers that are right and failures known".
# The brief is cut into fingerprinted pieces (the store). Every place a script pastes brief text into a file that a
# later room, the page or the owner relies on is read back by a script room, quote by quote, and the lock
# json_pieces_match_store compares each quote with the stored piece byte for byte and the store with the brief.

def _store_file(source: bytes, pieces: list, what: str) -> str:
    """The store file the lock reads, one piece per line of the file. Every piece is in the source byte for byte:
    one that is not stops the room, with its id, so the failure is known here."""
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


def _store_rows(store: object) -> dict[str, str]:
    pieces = store.get("pieces") if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError("the store was not read")
    return {piece["id"]: piece["text"] for piece in pieces
            if isinstance(piece, dict) and isinstance(piece.get("id"), str) and isinstance(piece.get("text"), str)}


class _Reader:
    """Collects what one read-back room read. Each text is written down as it stands in the file, with the id of the
    stored piece that has exactly that text. A text that is no stored piece gets an id that is in no store, so the
    lock refuses it: the room reports what it read, the lock judges it. The same piece read twice is one pick; the
    same id read again with other words is written down a second time, so the lock refuses the file."""

    def __init__(self, store: object):
        self.rows = _store_rows(store)
        self.by_text: dict[str, str] = {}
        for name, text in self.rows.items():
            self.by_text.setdefault(text, name)
        self.picks, self.seen, self.unknown = [], {}, 0

    def read(self, text: str, labels=()) -> str:
        """`labels`: ids the file itself gives for this text; the first whose stored piece is exactly this text is
        used. Without one, the piece is found by its text. Returns the id the text was written down under."""
        name = next((label for label in labels if self.rows.get(label) == text), None) or self.by_text.get(text)
        if name is None and labels and labels[0] in self.rows:
            name = labels[0]   # the file says this is that piece and the text differs: the lock will say so
        if name is None:
            name = next((known for known, said in self.seen.items() if said == text and known.startswith("NOT-IN-STORE-")), None)
        if name is None:
            self.unknown += 1
            name = f"NOT-IN-STORE-{self.unknown}"
        if name not in self.seen:
            self.seen[name] = text
            self.picks.append({"id": name, "text": text})
        elif self.seen[name] != text:
            self.picks.append({"id": name, "text": text})
        return name


def _report(reader: _Reader, read: str, **more) -> dict:
    return {"picks": reader.picks, "read": read, "quotes": len(reader.picks), "not_in_store": reader.unknown, **more}


def _labelled_rows(text: str, prefix: str) -> list[tuple[str, str]]:
    """(label, text) of each line "<label>: <text>", exactly as written."""
    return [(m.group(1), m.group(2)) for m in (re.match(rf"^({prefix}\d{{1,4}}): (.*)$", raw) for raw in text.split("\n")) if m]


def _dash_rows(text: str) -> list[str]:
    """What stands after "- " on each line that starts with it, exactly as written (nothing is trimmed)."""
    return [raw[2:] for raw in text.split("\n") if raw.startswith("- ")]


def _slot_line(slot_text: str) -> str | None:
    """The one line a slot file shows, exactly as written; None for a slot with nothing to ask."""
    if slot_text.startswith("EMPTY-SLOT\n") or not slot_text.startswith(SLOT_TITLE + "\n"):
        return None
    return slot_text[len(SLOT_TITLE) + 1:].split("\n", 1)[0]


def brief_store(source: bytes, numbered: str) -> str:
    """The brief as a store: id = the level's own label (B1, B2, ...), text = that line, cut out of in/brief.md."""
    return _store_file(source, _labelled_rows(numbered, "B"), "in/brief.md")


def brief_quoted(numbered: str, store: object) -> dict:
    """out/brief.md read back: every labelled line, by its own label."""
    reader = _Reader(store)
    for label, text in _labelled_rows(numbered, "B"):
        reader.read(text, (label,))
    return _report(reader, "out/brief.md")


def slots_quoted(slots: list, store: object, read: str) -> dict:
    """The slot files read back: the one line each shows. A slot with nothing to ask shows none."""
    reader = _Reader(store)
    shown = [_slot_line(slot_text) for slot_text in slots]
    for text in shown:
        if text is not None:
            reader.read(text)
    return _report(reader, read, files_with_a_line=sum(1 for text in shown if text is not None),
                   empty_slots=sum(1 for text in shown if text is None))


def kits_quoted(kits: dict, store: object, name_store_: object = None) -> dict:
    """Kit files read back. A kit of "- " lines: each line. A slot (one line under its title): that line. The name
    slot: every line between its title and the list of ids. A kit that answered itself (EMPTY-SLOT) shows none.
    With the name store: a line "The name in it: ..." is read back as a quote of the name store, under "name"."""
    reader, lines, answered = _Reader(store), {}, []
    names = _Reader(name_store_) if name_store_ is not None else None
    for name, text in kits.items():
        if names is not None and not text.startswith("EMPTY-SLOT\n"):
            for raw in text.split("\n"):
                if raw.startswith(NAME_IN_IT):
                    names.read(raw[len(NAME_IN_IT):])
        if text.startswith("EMPTY-SLOT\n"):
            answered.append(name)
            lines[name] = 0
            continue
        if text.startswith(SLOT_TITLE + "\n"):
            found = [_slot_line(text)]
        elif text.startswith(NAME_SLOT_TITLE + "\n"):
            found = [raw for raw in text.split("\n")[1:] if raw and not raw.startswith("Ids you may answer with: ")]
        else:
            found = _dash_rows(text)
        lines[name] = len(found)
        for row in found:
            reader.read(row)
    report = _report(reader, ", ".join(kits), lines=lines, answered_by_a_script=answered)
    if names is not None:
        report["name"] = names.picks
        report["quotes"] += len(names.picks)
        report["not_in_store"] += names.unknown
    return report


# ---------------------------------------------------------------- quest 1: know the brief

def _sentences(line: str) -> list[str]:
    """Cut after . ! ? when a capital or a digit follows; never after Dr. Mr. St. or a single initial."""
    # every piece is cut out of the line as it stands (nothing is joined again), so it is in the brief byte for byte
    out, start = [], 0
    for cut in re.finditer(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", line):
        if _ABBREVIATION.search(line[start:cut.start()]):
            continue
        out.append(line[start:cut.start()])
        start = cut.end()
    out.append(line[start:])
    return [piece.strip() for piece in out if piece.strip()]


def _content_lines(brief: str) -> tuple[list[str], list[str]]:
    """(headings, lines with their bullet removed) of the brief as the owner wrote it."""
    headings, content = [], []
    for raw in brief.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            headings.append(line)
        else:
            content.append(re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line))
    return headings, content


def number_brief(brief: str) -> str:
    """One labelled line per sentence or bullet. A heading is kept as context, without a label."""
    out, count = [], 0
    for raw in brief.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            out.append(line)
            continue
        line = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)
        for piece in _sentences(line):
            count += 1
            out.append(f"B{count}: {piece}")
    if not count:
        raise ValueError("brief.md has no lines to label")
    if count > 9999:
        raise ValueError("brief.md has more than 9999 lines to label")
    return "\n".join(out) + "\n"


def _lines(text: str) -> dict[str, str]:
    """label -> text for every labelled line."""
    found = {}
    for raw in text.split("\n"):
        match = _LABEL.match(raw.strip())
        if match:
            found[match.group(1)] = match.group(2)
    return found


def brief_gate(source: str, numbered: str, quoted: object = None) -> dict:
    """The first quest's gate. Is the labelled file the owner's brief, whole, and nothing else? With `quoted` (the
    read-back of the labelled lines): was every labelled line read back as a quote of a stored piece?"""
    headings, content = _content_lines(source)
    wrong, labels, texts, kept_headings = [], [], [], []
    for raw in numbered.split("\n"):
        line = raw.strip()
        if not line:
            continue
        match = re.match(r"^(B\d+):\s*(.*)$", line)
        if match:
            labels.append(match.group(1))
            texts.append(match.group(2))
        elif line.startswith("#"):
            kept_headings.append(line)
        else:
            wrong.append("a line is neither a heading nor a labelled line: " + line[:60])
    if labels != [f"B{n}" for n in range(1, len(labels) + 1)]:
        wrong.append("the labels are not B1, B2, ... in order, each once")
    if len(labels) != len(_lines(numbered)):
        wrong.append("a label cannot be looked up again (more than four digits)")
    whole = _squash(" ".join(content))
    strangers = [label for label, text in zip(labels, texts) if _squash(text) not in whole]
    if strangers:
        wrong.append("these lines are not text of the brief: " + ", ".join(strangers[:8]))
    if "".join("".join(texts).split()) != "".join("".join(content).split()):
        wrong.append("the labelled lines together are not the whole text of the brief")
    if kept_headings != headings:
        wrong.append("the headings are not the brief's headings")
    quotes = -1
    if quoted is not None:
        wrong += _quotes_wrong(quoted, "out/brief-quoted.json")
        quotes = len(quoted.get("picks") or []) if isinstance(quoted, dict) else 0
        if quotes != len(labels):
            wrong.append(f"{len(labels)} lines are labelled and {quotes} were read back as quotes")
    return {"ok": not wrong, "wrong": wrong, "brief_sha256": _sha(source), "source_lines": len(content),
            "labelled_lines": len(labels), "headings": len(kept_headings), "heading_lines": kept_headings,
            "lines_not_in_the_brief": strangers, "quotes_read_back": quotes}


def _quotes_wrong(report: object, name: str) -> list[str]:
    """What is wrong with a read-back file, as far as a script reads it (its own lock compares the fingerprints)."""
    if not isinstance(report, dict):
        return [f"{name} was not read"]
    picks = [pick for key in QUOTE_KEYS for pick in (report.get(key) or [])]
    if any(not isinstance(pick, dict) or str(pick.get("id", "")).startswith("NOT-IN-STORE") for pick in picks):
        return [f"{name} holds text that is in no store"]
    return []


# ---------------------------------------------------------------- quest 2: plan

def is_builder_instruction(text: str) -> bool:
    """A line that tells the builder how the site should look or sound. It is not something to show a visitor."""
    return bool(_INSTRUCTION.search(text.strip()))


def certain_detail(text: str) -> str:
    """What makes this line a detail for certain ("a clock time"), or "" when a script cannot say."""
    return next((what for what, pattern in _CERTAIN_DETAIL if pattern.search(text)), "")


def presort(numbered: str, brief_check: object) -> dict:
    """Script first: the lines a script can place for certain are placed; the rest are candidates, one per slot."""
    if not isinstance(brief_check, dict) or brief_check.get("ok") is not True:
        raise ValueError("the brief gate did not clear")
    known = _lines(numbered)
    placed, why, candidates, first_with, same_as = {}, {}, [], {}, {}
    for label, text in known.items():
        if text in first_with:
            same_as[label] = first_with[text]   # the same line again: it is shown once, under its first label
            continue
        first_with[text] = label
        if is_builder_instruction(text):
            placed[label], why[label] = "builder", "it tells the builder how the site should look or sound"
        elif certain_detail(text):
            placed[label], why[label] = "detail", "it holds " + certain_detail(text)
        else:
            candidates.append(label)
    named = sorted({COLOUR_WORDS[word] for label, kind in placed.items() if kind == "builder"
                    for word in re.findall(r"[a-z]+", known[label].lower()) if word in COLOUR_WORDS})
    notes = [label for label, kind in placed.items() if kind == "builder"]
    return {"brief_lines": len(known), "script_placed": placed, "why": why, "candidates": candidates, "same_as": same_as,
            "builder_notes": {"slots": NOTE_SLOTS, "asked": notes[:NOTE_SLOTS], "not_asked": notes[NOTE_SLOTS:]},
            "slots": SLOTS, "asked": candidates[:SLOTS], "not_asked": candidates[SLOTS:],
            "empty_slots": max(0, SLOTS - len(candidates)), "colour_the_brief_names": named}


def slot(numbered: str, sorted_lines: object, number: int) -> str:
    """One candidate line and nothing else. With no candidate left: EMPTY-SLOT and the answer a script gives."""
    asked = sorted_lines.get("asked") if isinstance(sorted_lines, dict) else None
    if not isinstance(asked, list) or not 1 <= number <= SLOTS:
        raise ValueError("presort.json does not list what to ask")
    if number > len(asked):
        return EMPTY_SLOT
    known = _lines(numbered)
    if asked[number - 1] not in known:
        raise ValueError("presort.json names a line that is not in brief.md")
    return SLOT_TITLE + "\n" + known[asked[number - 1]] + "\n"


def kinds_collect(sorted_lines: object, answers: list) -> dict:
    """The answers of the line rooms, by the label of the line each was asked about. An answer that is not on the
    list counts as unknown and is checked a second time; nothing is dropped here."""
    if not isinstance(sorted_lines, dict) or not isinstance(sorted_lines.get("asked"), list) or len(answers) != SLOTS:
        raise ValueError("presort.json does not list what was asked, or an answer is missing")
    asked = [str(label) for label in sorted_lines["asked"]][:SLOTS]
    rows, repairs, empty = {}, [], 0
    for number, answer in enumerate(answers, 1):
        kind = _label(answer, "kind")
        if number > len(asked):
            empty += 1
            if kind != "none":
                repairs.append(f"slot {number} was empty and its answer was not none; it is left out")
            continue
        label = asked[number - 1]
        if kind == "unsure":
            kind = "unknown"
        if kind not in KINDS:
            repairs.append(f"{label}: the answer was not one of the kinds; it counts as unknown and is checked a second time")
            kind = "unknown"
        rows[label] = kind
    given = list(rows.values())
    return {"asked": asked, "kinds": rows, "counts": {kind: given.count(kind) for kind in KINDS}, "empty_slots": empty,
            "second_check": [label for label in asked if rows[label] in SECOND_CHECK],
            "repairs": repairs, "repair_count": len(repairs)}


def drop_slot(slot_text: str, answer: object) -> str:
    """Slot k again, for the blind second check: every line a line room was asked about (since the first real
    runs: a line a room KEEPS is checked too, because a builder note kept as "what" reached the page unseen).
    The first answer is not shown and does not decide what is shown. An empty slot: EMPTY-SLOT and the answer."""
    line = _slot_line(slot_text)
    if line is None:
        return EMPTY_DROP
    return SLOT_TITLE + "\n" + line + "\n"


def drops_collect(kinds_report: object, answers: list) -> dict:
    """The second check, blind, on every asked line. A line the first room would leave out is left off the page
    only when the second room also says it is not for a visitor (builder, neither); anything else keeps it, with
    a mark. A line the first room KEPT is never dropped here: when the second room reads it as a note to the
    builder or as for nobody, that is a mark ("doubted") and the line stays on the page."""
    if not isinstance(kinds_report, dict) or not isinstance(kinds_report.get("asked"), list) or len(answers) != SLOTS:
        raise ValueError("kinds.json does not list what was asked, or an answer is missing")
    asked, rows = kinds_report["asked"], kinds_report.get("kinds") or {}
    need = set(kinds_report.get("second_check") or [])
    readers, kept, dropped, doubted, repairs, marks = {}, [], [], [], [], []
    for number, answer in enumerate(answers, 1):
        reader = _label(answer, "reader")
        if number > len(asked):
            if reader != "not-asked":
                repairs.append(f"slot {number} had nothing to check a second time and its answer was not not-asked; it is ignored")
            continue
        label = asked[number - 1]
        if reader == "unsure":
            reader = "unknown"
        if reader not in READERS:
            repairs.append(f"{label}: the second answer was not one of the readers; it counts as unknown")
            reader = "unknown"
        readers[label] = reader
        if label in need:
            (dropped if reader in LEAVES_OUT else kept).append(label)
            if reader not in LEAVES_OUT:
                marks.append(f"{label}: the first room said {rows.get(label)}, the second said {reader}; the line is kept and shown in the about section")
        elif reader in LEAVES_OUT:
            doubted.append(label)
            marks.append(f"{label}: the first room said {rows.get(label)} and the line is on the page; a second room, which did not see "
                         f"that answer, reads it as " + ("a note to the builder" if reader == "builder" else "a line for neither a visitor nor the builder"))
    given = list(readers.values())
    return {"asked": list(readers), "readers": readers, "kept": kept, "dropped": dropped, "doubted": doubted,
            "counts": {reader: given.count(reader) for reader in READERS}, "slots_not_asked": SLOTS - len(readers),
            "repairs": repairs, "repair_count": len(repairs), "marks": marks}


def note_slot(numbered: str, sorted_lines: object, number: int) -> str:
    """Slot k of the builder notes a script set aside by its pattern, for a blind second look (a "no" that drops
    something gets its own check). None left: EMPTY-SLOT and the answer."""
    notes = sorted_lines.get("builder_notes") if isinstance(sorted_lines, dict) else None
    asked = notes.get("asked") if isinstance(notes, dict) else None
    if not isinstance(asked, list) or not 1 <= number <= NOTE_SLOTS:
        raise ValueError("presort.json does not list the builder notes")
    if number > len(asked):
        return EMPTY_NOTE
    known = _lines(numbered)
    if asked[number - 1] not in known:
        raise ValueError("presort.json names a line that is not in brief.md")
    return SLOT_TITLE + "\n" + known[asked[number - 1]] + "\n"


def notes_collect(sorted_lines: object, answers: list) -> dict:
    """The blind second look at the pattern's builder notes. It marks only: the line stays off the page either
    way, and a room that reads it as a line for visitors (or cannot tell) is a doubt the receipt shows."""
    notes = sorted_lines.get("builder_notes") if isinstance(sorted_lines, dict) else None
    if not isinstance(notes, dict) or not isinstance(notes.get("asked"), list) or len(answers) != NOTE_SLOTS:
        raise ValueError("presort.json does not list the builder notes, or an answer is missing")
    asked, readers, repairs, marks, doubted = [str(label) for label in notes["asked"]][:NOTE_SLOTS], {}, [], [], []
    for number, answer in enumerate(answers, 1):
        reader = _label(answer, "written_for")
        if number > len(asked):
            if reader != "not-asked":
                repairs.append(f"note slot {number} was empty and its answer was not not-asked; it is ignored")
            continue
        label = asked[number - 1]
        if reader == "unsure":
            reader = "unknown"
        if reader not in READERS:
            repairs.append(f"{label}: the answer was not one of the readers; it counts as unknown")
            reader = "unknown"
        readers[label] = reader
        if reader != "builder":
            doubted.append(label)
            marks.append(f"{label}: a script set it aside as a note to the builder and it is not on the page; a second room reads it as "
                         + {"visitor": "a line for visitors", "neither": "a line for neither a visitor nor the builder"}.get(reader, "unknown"))
    not_asked = [str(label) for label in notes.get("not_asked") or []]
    if not_asked:
        marks.append("these builder notes were set aside by a script and no room looked at them (more notes than slots): " + ", ".join(not_asked))
    given = list(readers.values())
    return {"asked": asked, "readers": readers, "agreed": [label for label in asked if readers[label] == "builder"], "doubted": doubted,
            "not_asked": not_asked, "counts": {reader: given.count(reader) for reader in READERS},
            "repairs": repairs, "repair_count": len(repairs), "marks": marks}


def _named_palettes(texts: list) -> list[str]:
    return sorted({COLOUR_WORDS[word] for text in texts for word in re.findall(r"[a-z]+", text.lower()) if word in COLOUR_WORDS})


def palette_kit(numbered: str, sorted_lines: object, kinds_report: object) -> str:
    """Only the lines that tell the builder how the site should look or sound. Script first: with no such line the
    answer is plain; when they name the colour of exactly one palette the answer is that palette; no model runs."""
    if not isinstance(sorted_lines, dict) or not isinstance(kinds_report, dict):
        raise ValueError("presort.json and kinds.json must be objects")
    known, placed, rows = _lines(numbered), sorted_lines.get("script_placed") or {}, kinds_report.get("kinds") or {}
    labels = [label for label in known if placed.get(label) == "builder" or rows.get(label) == "builder"]
    if not labels:
        return 'EMPTY-SLOT\n{"palette": "plain"}\n'
    named = _named_palettes([known[label] for label in labels])
    if len(named) == 1:
        return 'EMPTY-SLOT\n{"palette": "%s"}\n' % named[0]
    return _capped_kit(PALETTE_KIT_TITLE, [known[label] for label in labels])


def _capped_kit(title: str, rows: list) -> str:
    """A kit of "- " lines that stays small enough for a model room. What does not fit is counted, not hidden."""
    text, shown = title + "\n", 0
    for row in rows:
        line = f"- {row}\n"
        if shown and len((text + line).encode("utf-8")) > KIT_BYTES:
            break
        text, shown = text + line, shown + 1
    if shown < len(rows):
        text += f"(and {len(rows) - shown} more line(s) that are not shown here)\n"
    return text


def collect(numbered: str, sorted_lines: object, kinds_report: object, drops_report: object, palette: object,
            notes_report: object = None) -> dict:
    """The answers of the line rooms and of the second check, the script-placed lines and the palette, as one plan.
    Every repair is listed. A line is left out only for a reason that is written down beside it."""
    known = _lines(numbered)
    if not isinstance(sorted_lines, dict) or not isinstance(kinds_report, dict) or not isinstance(drops_report, dict):
        raise ValueError("presort.json, kinds.json and drops.json must be objects")
    asked = [label for label in sorted_lines.get("asked") or [] if label in known]
    kinds = {label: kind for label, kind in (sorted_lines.get("script_placed") or {}).items() if label in known and kind in KINDS}
    by = {label: "script" for label in kinds}
    answered, readers = kinds_report.get("kinds") or {}, drops_report.get("readers") or {}
    repairs = list(kinds_report.get("repairs") or []) + list(drops_report.get("repairs") or [])
    marks = list(drops_report.get("marks") or [])
    note_readers = {}
    if isinstance(notes_report, dict):
        note_readers = notes_report.get("readers") or {}
        repairs += list(notes_report.get("repairs") or [])
        marks += list(notes_report.get("marks") or [])
    for label in asked:
        kind = answered.get(label)
        if kind not in KINDS:
            repairs.append(f"{label}: no answer was collected for it; it counts as unknown")
            kind = "unknown"
        if kind == "name" and "name" in kinds.values():
            first = next(l for l, k in kinds.items() if k == "name")
            repairs.append(f"{label} was also called the name line; {first} came first, so {label} counts as saying what it is")
            kind = "what"
        kinds[label], by[label] = kind, "model"
    given = [kinds[label] for label in asked]
    if len(given) >= 3 and len(set(given)) == 1:
        marks.append(f"all {len(given)} lines a model was asked about got the same answer: {given[0]}")
    order = [label for label in known if label in kinds]
    placed, left_out, unknown = {}, {}, []
    for label in order:
        kind = kinds[label]
        if kind in ("name", "what", "offer", "detail"):
            placed[label] = {"name": "name", "what": "top", "offer": "about", "detail": "details"}[kind]
        elif by[label] == "script":
            placed[label] = "left out"
            left_out[label] = {"first": "builder: " + str((sorted_lines.get("why") or {}).get(label, "")),
                               "second": note_readers.get(label, "not asked"), "by": "a script; the second look only marks"}
        else:
            reader = readers.get(label)
            if kind == "unknown" or reader == "unknown":
                unknown.append(label)
            if reader in LEAVES_OUT:
                placed[label] = "left out"
                left_out[label] = {"first": kind, "second": reader, "by": "two rooms"}
            else:
                if reader not in READERS:
                    repairs.append(f"{label}: it was to be checked a second time and no answer was collected; the line is kept")
                placed[label] = "about"
    for label, first in (sorted_lines.get("same_as") or {}).items():
        if label in known and label not in kinds:
            left_out[label] = {"first": f"the same line as {first}; it is shown once", "second": "not asked", "by": "a script"}
    plan = {"name": [l for l in order if placed[l] == "name"], "top": [l for l in order if placed[l] == "top"],
            "about": [l for l in order if placed[l] == "about"], "details": [l for l in order if placed[l] == "details"]}
    colour = _label(palette, "palette")
    if colour not in PALETTES:
        repairs.append("the palette answer was not one of " + ", ".join(PALETTES) + "; plain is used")
        colour = "plain"
    named = [name for name in sorted_lines.get("colour_the_brief_names") or [] if name in PALETTES]
    if len(named) == 1 and named[0] != colour:
        repairs.append(f"the palette was {colour}; the brief names a colour of the {named[0]} palette, so {named[0]} is used")
        colour = named[0]
    # which lines about look or sound were acted on, and which by nothing (the only thing this level can act on is colour)
    notes = [label for label in order if kinds[label] == "builder"]
    naming = [label for label in notes if colour in _named_palettes([known[label]])]
    if not notes:
        source = "no line of the brief is about look or sound: plain is used"
    elif naming:
        source = "named by " + ", ".join(naming)
    else:
        source = "chosen by the palette room from " + ", ".join(notes)
    acted_on = naming or (notes if notes and len(_named_palettes([known[label] for label in notes])) != 1 else [])
    return {**plan, "palette": colour, "kinds": {label: kinds[label] for label in order}, "answered_by": {label: by[label] for label in order},
            "placed": placed, "left_out": left_out, "unknown": unknown,
            "palette_source": source, "builder_lines_acted_on": acted_on,
            "builder_lines_not_acted_on": [label for label in notes if label not in acted_on],
            "doubted_by_second_check": [label for label in drops_report.get("doubted") or [] if label in known],
            "builder_notes_check": {"asked": len(note_readers), "agreed": len((notes_report or {}).get("agreed") or []) if isinstance(notes_report, dict) else 0,
                                    "doubted": list((notes_report or {}).get("doubted") or []) if isinstance(notes_report, dict) else [],
                                    "not_asked": list((notes_report or {}).get("not_asked") or []) if isinstance(notes_report, dict) else []},
            "kept_by_second_check": [l for l in order if placed[l] == "about" and by[l] == "model" and kinds[l] in SECOND_CHECK],
            "counts": {kind: given.count(kind) for kind in KINDS},
            "second_check": {"asked": len(readers), "kept": len(drops_report.get("kept") or []),
                             "left_out": len(drops_report.get("dropped") or []), "doubted": len(drops_report.get("doubted") or []),
                             "answers": {reader: list(readers.values()).count(reader) for reader in READERS}},
            "empty_slots": kinds_report.get("empty_slots", 0),
            "not_asked": [label for label in sorted_lines.get("not_asked") or [] if label in known],
            "repairs": repairs, "repair_count": len(repairs), "marks": marks}


def _script_may_leave_out(known: dict, sorted_lines: dict, label: str) -> bool:
    """Recomputed, not believed: a script leaves a line out only when it is a builder instruction by the pattern,
    or the same text as an earlier line."""
    if label not in known:
        return False
    earlier = [text for other, text in known.items() if other != label][:list(known).index(label)]
    return is_builder_instruction(known[label]) or known[label] in earlier


def plan_gate(numbered: str, sorted_lines: object, plan: object, slots_read: object = None, drop_slots_read: object = None,
              palette_kit_read: object = None, note_slots_read: object = None) -> dict:
    """The Plan quest's gate. Says what is wrong; decides nothing else. Counts the answers. With the
    read-back files: every line a room was shown was read back as a quote of the brief."""
    known = _lines(numbered)
    if not isinstance(plan, dict) or not isinstance(sorted_lines, dict):
        raise ValueError("plan.json and presort.json must be objects")
    wrong, sets = [], {}
    for which in ("name", "top", "about", "details"):
        picks = plan.get(which)
        if not isinstance(picks, list) or len(set(map(str, picks))) != len(picks) or any(label not in known for label in picks):
            wrong.append(f"the {which} lines are not different lines of the brief")
            picks = []
        sets[which] = list(picks)
    if plan.get("palette") not in PALETTES:
        wrong.append("the palette is not one of: " + ", ".join(PALETTES))
    if not wrong:
        if len(sets["name"]) > 1:
            wrong.append("more than one line is the name line: " + ", ".join(sets["name"]))
        if not sets["name"] and not sets["top"]:
            wrong.append("no line of the brief says what the site is about (apart from details and instructions to the builder)")
        if not sets["about"]:
            wrong.append("no line of the brief says what a visitor can do or get: there is nothing for the about section")
        everything = sets["name"] + sets["top"] + sets["about"] + sets["details"]
        twice = sorted({label for label in everything if everything.count(label) > 1})
        if twice:
            wrong.append("a line is in two parts of the plan: " + ", ".join(twice))
        if any(is_builder_instruction(known[label]) for label in everything):
            wrong.append("a planned line only tells the builder how the site should look or sound")
        lost = [label for label, kind in (sorted_lines.get("script_placed") or {}).items() if kind == "detail" and label not in sets["details"]]
        if lost:
            wrong.append("a line a script placed as a detail is not in the details: " + ", ".join(lost))
        kinds = plan.get("kinds") if isinstance(plan.get("kinds"), dict) else {}
        unanswered = [label for label in sorted_lines.get("asked") or [] if kinds.get(label) not in KINDS]
        if unanswered:
            wrong.append("a line that was asked about has no answer: " + ", ".join(unanswered))
    used = set().union(*map(set, sets.values()))
    left_out = plan.get("left_out") if isinstance(plan.get("left_out"), dict) else {}
    second = plan.get("second_check") if isinstance(plan.get("second_check"), dict) else {}
    # a line is off the page only for a reason that is written down: every line is used, left out with both
    # answers beside it, or listed as never asked
    silent = [label for label in known if label not in used and label not in left_out and label not in (sorted_lines.get("not_asked") or [])]
    if silent:
        wrong.append("a line is neither on the page nor listed as left out or not asked: " + ", ".join(silent))
    unjudged = [label for label, why in left_out.items()
                if not isinstance(why, dict) or (why.get("second") not in LEAVES_OUT and not _script_may_leave_out(known, sorted_lines, label))]
    if unjudged:
        wrong.append("a line was left out without a second answer that says so: " + ", ".join(unjudged))
    quotes = {}
    for name, report, expected in (("slots-quoted", slots_read, len(sorted_lines.get("asked") or [])),
                                   ("drop-slots-quoted", drop_slots_read, second.get("asked", 0)),
                                   ("note-slots-quoted", note_slots_read,
                                    len(((sorted_lines.get("builder_notes") or {}).get("asked")) or [])),
                                   ("palette-kit-quoted", palette_kit_read, None)):
        if report is None:
            continue
        wrong += _quotes_wrong(report, f"out/{name}.json")
        if isinstance(report, dict):
            quotes[name] = len(report.get("picks") or [])
            if expected is not None and report.get("files_with_a_line") != expected:
                wrong.append(f"out/{name}.json read {report.get('files_with_a_line')} slot(s) with a line; {expected} were to be asked")
    palette_asked = bool(isinstance(palette_kit_read, dict) and not palette_kit_read.get("answered_by_a_script"))
    return {"ok": not wrong, "wrong": wrong, "brief_lines": len(known), "lines": {which: len(picks) for which, picks in sets.items()},
            "left_out": left_out, "unknown": list(plan.get("unknown") or []),
            "kept_by_second_check": list(plan.get("kept_by_second_check") or []),
            "second_check": second, "quotes_read_back": quotes, "palette_asked_a_model": palette_asked,
            "doubted_by_second_check": list(plan.get("doubted_by_second_check") or []),
            "builder_notes_check": plan.get("builder_notes_check") if isinstance(plan.get("builder_notes_check"), dict) else {},
            "palette_source": plan.get("palette_source"), "builder_lines_acted_on": list(plan.get("builder_lines_acted_on") or []),
            "builder_lines_not_acted_on": list(plan.get("builder_lines_not_acted_on") or []),
            "answers": plan.get("counts") if isinstance(plan.get("counts"), dict) else {},
            "placed_by_script": len(sorted_lines.get("script_placed") or {}), "asked": len(sorted_lines.get("asked") or []),
            "empty_slots": plan.get("empty_slots", 0), "not_asked": list(sorted_lines.get("not_asked") or []),
            "lines_used": len(used), "lines_not_used": [label for label in known if label not in used],
            "palette": plan.get("palette") if plan.get("palette") in PALETTES else None,
            "repairs": list(plan.get("repairs") or []), "repair_count": len(plan.get("repairs") or []),
            "marks": list(plan.get("marks") or [])}


# ---------------------------------------------------------------- quest 3: write

def kit_text(known: dict[str, str], plan: dict, which: str) -> str:
    """Only the text of the chosen lines, in the chosen order. No labels: the writer has nothing to point at."""
    if which == "top":
        name = [label for label in plan.get("name") or [] if label in known]
        what = [label for label in plan.get("top") or [] if label in known and label not in name]
        if not name and not what:
            raise ValueError("the plan has no line for the top of the page")
        text = KIT_TOP_TITLE + "\n"
        if name:
            text += "Name line:\n" + "".join(f"- {known[label]}\n" for label in name)
        if what:
            text += "What it is:\n" + "".join(f"- {known[label]}\n" for label in what)
        return text
    picks = [label for label in plan.get("about") or [] if label in known]
    if not picks:
        raise ValueError("the plan has no line for the about section")
    return KIT_ABOUT_TITLE + "\n" + "".join(f"- {known[label]}\n" for label in picks)


def kit(lines_text: str, plan: object, plan_check: object, which: str) -> str:
    if not isinstance(plan_check, dict) or plan_check.get("ok") is not True:
        raise ValueError("the plan gate did not clear")
    if not isinstance(plan, dict):
        raise ValueError("plan.json is not an object")
    return kit_text(_lines(lines_text), plan, which)


def heading_kit(kit_about: str) -> str:
    """What the heading room is shown: the lines of the about section, as many as stay small."""
    rows = _dash_rows(kit_about)
    if not kit_about.startswith(KIT_ABOUT_TITLE + "\n") or not rows:
        raise ValueError("kit-about.md holds no lines")
    return _capped_kit(HEADING_KIT_TITLE, rows)


# ---- the name: pieces cut out of the brief, one of them picked by id --------------------------------------------

_JOINERS = r"(?:of|the|and|for|in|on|at|de|la|&)"
_NAME_RUN = re.compile(r"[A-Z][\w'’-]*(?:\s+(?:" + _JOINERS + r"\s+)*[A-Z][\w'’-]*)*")
_IN_QUOTES = re.compile(r"[\"“]([^\"“”]{2,80})[\"”]")
_LEAD_WORDS = ("the", "this", "that", "these", "it", "its", "our", "we", "welcome", "a", "an", "here", "my", "your")
_NAME_FILLER = ("site", "website", "page", "this", "that", "about", "called", "named", "welcome", "here", "home", "name")


def name_candidates(line: str) -> list[str]:
    """Pieces of one line that could be a name: what stands in quotation marks, and each run of capitalised words.
    A run that opens the sentence with a word such as The or It is offered without that word (and, for The, with
    it too). Each piece is cut out of the line as it stands. With none, the whole line without its full stop."""
    found = [match.group(1).strip() for match in _IN_QUOTES.finditer(line)]
    for match in _NAME_RUN.finditer(line):
        run = match.group(0)
        first = run.split()[0]
        if match.start() == 0 and first.lower() in _LEAD_WORDS:
            rest = re.sub(r"^(?:" + _JOINERS + r"\s+)+", "", run[len(first):].lstrip())
            if rest:
                found.append(rest)
                if first.lower() == "the":
                    found.append(run)
            continue
        found.append(run)
    found = list(dict.fromkeys(piece for piece in found if piece))
    return found or [line.rstrip(" .!?")]


def _name_lines(known: dict, plan: dict) -> list[str]:
    """The labels a name is taken from: the name line; without one, the lines that say what the thing is."""
    return [l for l in plan.get("name") or [] if l in known][:1] or [l for l in plan.get("top") or [] if l in known]


def _all_name_candidates(known: dict, plan: dict) -> list[str]:
    return list(dict.fromkeys(piece for label in _name_lines(known, plan) for piece in name_candidates(known[label]) if piece))


def name_store(source: bytes, numbered: str, plan: object, plan_check: object) -> str:
    """The pieces that may be the name (M1, M2, ...), as a store cut out of in/brief.md. At most NAME_MAX."""
    if not isinstance(plan_check, dict) or plan_check.get("ok") is not True:
        raise ValueError("the plan gate did not clear")
    if not isinstance(plan, dict):
        raise ValueError("plan.json is not an object")
    found = _all_name_candidates(_lines(numbered), plan)
    if not found:
        raise ValueError("the plan has no line to take a name from")
    return _store_file(source, [(f"M{number}", piece) for number, piece in enumerate(found[:NAME_MAX], 1)], "in/brief.md")


def name_slot(numbered: str, plan: object, store: object) -> str:
    """What the name room reads beside the store: the line(s) the pieces were cut from, and the ids it may answer
    with. One piece only: a script answers (EMPTY-SLOT) and no model runs."""
    rows = _store_rows(store)
    if not rows or not isinstance(plan, dict):
        raise ValueError("the name store holds no piece")
    if len(rows) == 1:
        return 'EMPTY-SLOT\n{"name": [{"id": "%s"}]}\n' % next(iter(rows))
    known = _lines(numbered)
    return (NAME_SLOT_TITLE + "\n" + "".join(known[label] + "\n" for label in _name_lines(known, plan))
            + "Ids you may answer with: " + ", ".join(rows) + "\n")


def says_slot(numbered: str, plan: object, plan_check: object, store: object = None, pick: object = None) -> str:
    """The name line, and under it the name that was picked from it, for the question "do the words outside the
    name say anything?" (the first real runs: without being told which words are the name, the room counted the
    name's own words as "says what it is"). No name line: a script answers."""
    if not isinstance(plan_check, dict) or plan_check.get("ok") is not True:
        raise ValueError("the plan gate did not clear")
    known = _lines(numbered)
    names = [l for l in (plan.get("name") if isinstance(plan, dict) else None) or [] if l in known]
    if not names:
        return 'EMPTY-SLOT\n{"says": "no-name-line"}\n'
    text = SLOT_TITLE + "\n" + known[names[0]] + "\n"
    if store is not None:
        rows = _store_rows(store)
        picked = [name for name in _ids(pick.get("name") if isinstance(pick, dict) else None) if name in rows]
        if not picked:
            raise ValueError("name-pick.json names no piece of the name store")
        text += NAME_IN_IT + rows[picked[0]] + "\n"
    return text


def name_check(numbered: str, plan: object, store: object, pick: object, says: object) -> dict:
    """What the two name answers come to. The first piece pointed at is the name. The name line is shown as a
    sentence unless its room said it gives the name only; a script then looks at the words of that line outside
    the name and marks it when something is left unsaid (the own check of a "no" that drops something)."""
    if not isinstance(plan, dict):
        raise ValueError("plan.json is not an object")
    known, rows = _lines(numbered), _store_rows(store)
    picked = [name for name in _ids(pick.get("name") if isinstance(pick, dict) else None) if name in rows]
    if not picked:
        raise ValueError("name-pick.json names no piece of the name store")
    marks, repairs = [], []
    if len(picked) > 1:
        marks.append(f"the name room pointed at {len(picked)} pieces; the first is used: " + ", ".join(picked))
    name = rows[picked[0]]
    names = [l for l in plan.get("name") or [] if l in known]
    answer = _label(says, "says")
    answer = "unknown" if answer == "unsure" else answer
    shown, outside = False, []
    if names:
        if answer not in ("name-only", "says-more", "unknown"):
            repairs.append("the answer about the name line was not one of its labels; it counts as unknown")
            answer = "unknown"
        shown = answer != "name-only"
        outside = [word for word in re.findall(r"[A-Za-z][A-Za-z'’-]{3,}", known[names[0]].replace(name, " "))
                   if word.lower() not in _NAME_FILLER]
        if not shown and outside:
            marks.append("the name line is shown as the heading only, and it holds more words than the name: " + ", ".join(outside[:8]))
        if answer == "unknown":
            marks.append("the room could not tell whether the name line says more than the name; the line is shown as a sentence")
        if answer == "says-more" and not outside:
            marks.append("the name line is shown as a sentence, and outside the name it holds no word a visitor needs: " + names[0])
    else:
        if answer != "no-name-line":
            repairs.append("there is no name line and the answer about it was not no-name-line; it is ignored")
        answer = "no-name-line"
        marks.append("no line of the brief was called the name line; the name was taken from the lines that say what the thing is")
    not_offered = max(0, len(_all_name_candidates(known, plan)) - NAME_MAX)
    if not_offered:
        marks.append(f"{not_offered} possible name(s) were not offered to the name room (more than {NAME_MAX})")
    return {"name_id": picked[0], "name": name, "picked": picked, "candidates": len(rows), "asked_a_model": len(rows) > 1,
            "candidates_not_offered": not_offered, "name_line": names[0] if names else "", "says": answer,
            "shown_as_sentence": shown, "words_outside_the_name": outside, "repairs": repairs, "marks": marks}


def write_top(store: object, names: object, plan: object, check: object) -> str:
    """The top of the page, pasted by id: the picked name as the <h1>, then one <p> per line that says what the
    thing is (the name line first when it says more than the name). Nothing is typed here but the tags.
    With no such line: <p>unknown</p>, which the tidy room removes and lists."""
    rows, name_rows = _store_rows(store), _store_rows(names)
    if not isinstance(plan, dict) or not isinstance(check, dict) or check.get("name_id") not in name_rows:
        raise ValueError("the name that was picked is not in the name store")
    first = [check["name_line"]] if check.get("shown_as_sentence") and check.get("name_line") else []
    lead = first + [label for label in plan.get("top") or [] if label not in first]
    if any(label not in rows for label in lead):
        raise ValueError("a planned line is not in the store of the brief")
    body = "".join(f"<p>{html.escape(rows[label], quote=False)}</p>\n" for label in lead) or "<p>unknown</p>\n"
    return f"<h1>{html.escape(name_rows[check['name_id']], quote=False)}</h1>\n" + body


def write_about(store: object, plan: object, heading: object) -> str:
    """The about section, pasted by id: the heading the room chose by label (a fixed heading held here, About
    when the room could not tell), then one <p> per planned line, word for word."""
    rows = _store_rows(store)
    lines = [label for label in (plan.get("about") if isinstance(plan, dict) else None) or []]
    if not lines or any(label not in rows for label in lines):
        raise ValueError("the plan has no line for the about section, or one that is not in the store of the brief")
    title = HEADINGS.get(_label(heading, "heading"), HEADINGS["about"])
    return f"<h2>{title}</h2>\n" + "".join(f"<p>{html.escape(rows[line], quote=False)}</p>\n" for line in lines)


def _html_quotes(markup: str, reader: _Reader, names: _Reader, fixed: list, allow: tuple = ()) -> list[str]:
    """Reads every piece of text a visitor would see in the markup. The <h1> is held to the name store; a
    paragraph or list item to the store of the brief; a section heading and any text outside a block must be one
    of the fixed words. Text that is none of these is written down as a quote all the same, under an id that is in
    no store, so the lock refuses the file. Returns the ids of the paragraphs and list items, in page order."""
    scan, ids = _scan(markup), []
    for tag, text in scan.blocks:
        if not text.strip():
            continue
        if tag == "h1":
            names.read(text)
        elif tag in ("h2", "h3"):
            fixed.append(text) if text in FIXED_WORDS else reader.read(text)
        elif text in allow:
            fixed.append(text)
        else:
            ids.append(reader.read(text))
    for text in scan.loose:
        fixed.append(text) if text in FIXED_WORDS else reader.read(text)
    return ids


def sections_quoted(top_html: str, about_html: str, sections: object, store: object, name_store_: object) -> dict:
    """The two sections read back, as written and as tidied: every paragraph is a line of the brief, the <h1> is
    a piece of the name store, the <h2> is a fixed heading. Says which lines each tidied section shows, in order."""
    if not isinstance(sections, dict) or not isinstance(sections.get("top"), str) or not isinstance(sections.get("about"), str):
        raise ValueError("sections.json needs top and about")
    reader, names, fixed = _Reader(store), _Reader(name_store_), []
    _html_quotes(top_html, reader, names, fixed, allow=("unknown",))
    _html_quotes(about_html, reader, names, fixed)
    shown = {"top": _html_quotes(sections["top"], reader, names, fixed), "about": _html_quotes(sections["about"], reader, names, fixed)}
    report = _report(reader, "out/top.html, out/about.html, out/sections.json", name=names.picks,
                     fixed_words=sorted(set(fixed)), sections=shown)
    report["quotes"] += len(names.picks)
    report["not_in_store"] += names.unknown
    return report


def page_quoted(page: str, store: object, name_store_: object) -> dict:
    """The finished page read back: the title and the <h1> (the name), the description, every paragraph and list
    item (lines of the brief), and every other word a visitor sees (fixed words). Nothing else may be on it."""
    reader, names, fixed = _Reader(store), _Reader(name_store_), []
    scan = _scan(page)
    names.read("".join(scan.inside["title"]))
    described = scan.metas.get("description", "")
    description = (names if described in names.by_text else reader).read(described)
    shown = _html_quotes(page, reader, names, fixed)
    report = _report(reader, "out/index.html", name=names.picks, fixed_words=sorted(set(fixed)), lines_on_the_page=shown,
                     description=description, description_is_also_a_paragraph=description in shown)
    report["quotes"] += len(names.picks)
    report["not_in_store"] += names.unknown
    return report


class _Tidy(HTMLParser):
    """Writes the fragment again with only the allowed tags, every tag closed, text escaped."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.fixed: list[str] = []
        self.skip = 0

    def _pop_to(self, tag: str, why: str | None = None) -> None:
        while self.stack:
            top = self.stack.pop()
            self.out.append(f"</{top}>")
            if top == tag:
                return
            if why:
                self.fixed.append(why.format(top))

    def _open(self, tag: str, attrs: str = "") -> None:
        self.out.append(f"<{tag}{attrs}>")
        self.stack.append(tag)

    def handle_starttag(self, tag, attrs):
        if tag in _DROP_WITH_TEXT:
            self.skip += 1
            self.fixed.append(f"removed <{tag}> and what was inside it")
            return
        if self.skip:
            return
        if tag not in _ALLOWED:
            self.fixed.append(f"removed the <{tag}> tag")
            return
        if tag == "br":
            self.out.append("<br>")
            return
        if tag in _BLOCKS:
            for open_tag in reversed(self.stack):
                if open_tag in _NO_BLOCK_INSIDE:
                    self.fixed.append(f"closed <{open_tag}> before <{tag}>")
                    self._pop_to(open_tag)
                    break
        if tag == "li":
            if not any(t in ("ul", "ol") for t in self.stack):
                self.fixed.append("put a list around a loose <li>")
                self._open("ul")
            else:
                for open_tag in reversed(self.stack):
                    if open_tag in ("ul", "ol"):
                        break
                    if open_tag == "li":
                        self._pop_to("li")
                        break
        kept = ""
        for name, value in attrs:
            if tag == "a" and name == "href" and value and _GOOD_HREF.match(value.strip()):
                kept = f' href="{html.escape(value.strip(), quote=True)}"'
            else:
                self.fixed.append(f"removed the {name} attribute of <{tag}>")
        if tag == "a" and not kept:
            self.fixed.append("removed a link that leads nowhere; its words are kept")
            return
        self._open(tag, kept)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in self.stack and tag != "br" and self.stack[-1] == tag:
            self._pop_to(tag)

    def handle_endtag(self, tag):
        if tag in _DROP_WITH_TEXT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in self.stack:
            return
        self._pop_to(tag, "closed <{}> that was left open")

    def handle_data(self, data):
        if self.skip:
            return
        if data.strip() and not self.stack:
            self.fixed.append("put loose text in a <p>")
            self._open("p")
        self.out.append(html.escape(data, quote=False))


def tidy_fragment(fragment: str, heading: str | None = None) -> tuple[str, list[str]]:
    """The fragment, repaired. Every repair is listed, each time it was made (two removed <div> tags are two repairs)."""
    fixed = []
    lines = fragment.replace("\r\n", "\n").split("\n")
    fences = sum(1 for line in lines if line.strip().startswith("```"))
    if fences:
        fixed.extend(["removed a code fence line"] * fences)
        lines = [line for line in lines if not line.strip().startswith("```")]
    fixed.extend(["removed !important (with the styling it was in)"] * len(re.findall(r"!\s*important\b", fragment, re.I)))
    parser = _Tidy()
    parser.feed("\n".join(lines))
    parser.close()
    while parser.stack:
        tag = parser.stack.pop()
        parser.out.append(f"</{tag}>")
        parser.fixed.append(f"closed <{tag}> that was left open")
    fixed += parser.fixed
    text = re.sub(r"\n\s*\n+", "\n", "".join(parser.out)).strip()
    if heading and 0 < text.find(f"<{heading}>"):
        before = text[:text.find(f"<{heading}>")]
        words = len(re.sub(r"<[^>]+>", " ", before).split())
        fixed.append(f"removed what came before the <{heading}>: {words} word(s)")
        text = text[len(before):]
    text, unknowns = re.subn(r"(?i)<p>\s*unknown\.?\s*</p>\n?", "", text)
    fixed.extend(["removed a paragraph that only said unknown"] * unknowns)
    return text.strip() + "\n", fixed


def tidy(top_html: str, about_html: str) -> dict:
    """Don't fail what a script can fix: the two sections, repaired, and the list of repairs."""
    top, top_fixed = tidy_fragment(top_html, "h1")
    about, about_fixed = tidy_fragment(about_html, "h2")
    return {"top": top, "about": about, "fixed": {"top": top_fixed, "about": about_fixed},
            "fix_count": len(top_fixed) + len(about_fixed)}


class _Scan(HTMLParser):
    """Reads real HTML and counts what the gates ask about."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.count: dict[str, int] = {}
        self.headings: list[int] = []
        self.ids: list[str] = []
        self.refs: list[tuple[str, str, str]] = []
        self.img_without_alt = 0
        self.styles: list[str] = []
        self.unbalanced: list[str] = []
        self.text: list[str] = []
        self.inside: dict[str, list[str]] = {"h1": [], "p": [], "title": [], "style": []}
        self.p_texts: list[str] = []
        self.blocks: list[list[str]] = []      # [tag, words] for each h1, h2, h3, p, li, in page order
        self.open_blocks: list[int] = []
        self.links: list[list[str]] = []       # [href, words] for each <a href>
        self.loose: list[str] = []             # words a visitor sees that stand in no heading, paragraph or list item
        self.lang = ""
        self.metas: dict[str, str] = {}

    @property
    def style_attrs(self) -> int:
        return len(self.styles)

    def handle_starttag(self, tag, attrs):
        got = {name: (value or "") for name, value in attrs}
        self.count[tag] = self.count.get(tag, 0) + 1
        if re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))
        if "id" in got:
            self.ids.append(got["id"])
        if "style" in got:
            self.styles.append(got["style"])
        for name in ("href", "src"):
            if name in got:
                self.refs.append((tag, name, got[name]))
        if tag == "a" and "href" in got:
            self.links.append([got["href"], ""])
        if tag == "img" and "alt" not in got:
            self.img_without_alt += 1
        if tag == "html":
            self.lang = got.get("lang", "").strip()
        if tag == "meta" and got.get("name"):
            self.metas[got["name"].lower()] = got.get("content", "")
        if tag == "p":
            self.p_texts.append("")
        if tag in _TEXT_BLOCKS:
            self.blocks.append([tag, ""])
            self.open_blocks.append(len(self.blocks) - 1)
        if tag not in _VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID and self.stack and self.stack[-1] == tag:
            self._closed(self.stack.pop())

    def _closed(self, tag):
        if tag in _TEXT_BLOCKS:
            for at in range(len(self.open_blocks) - 1, -1, -1):
                if self.blocks[self.open_blocks[at]][0] == tag:
                    del self.open_blocks[at:]
                    break

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        if self.stack and self.stack[-1] == tag:
            self._closed(self.stack.pop())
        elif tag in self.stack:
            while self.stack and self.stack[-1] != tag:
                self.unbalanced.append(self.stack[-1])
                self._closed(self.stack.pop())
            self._closed(self.stack.pop())
        else:
            self.unbalanced.append("/" + tag)

    def handle_data(self, data):
        for tag in self.inside:
            if tag in self.stack:
                self.inside[tag].append(data)
        if "p" in self.stack and self.p_texts:
            self.p_texts[-1] += data
        if self.open_blocks:
            self.blocks[self.open_blocks[-1]][1] += data
        elif data.strip() and not any(tag in self.stack for tag in ("style", "script", "title")):
            self.loose.append(data.strip())
        if "a" in self.stack and self.links:
            self.links[-1][1] += data
        if not any(tag in self.stack for tag in ("style", "script", "title")):
            self.text.append(data)


def _scan(markup: str) -> _Scan:
    scan = _Scan()
    scan.feed(markup)
    scan.close()
    scan.unbalanced.extend(scan.stack)
    return scan


def _figures(text: str) -> list[str]:
    return list(dict.fromkeys(figure.rstrip(".,") for figure in _NUMBER.findall(text) if figure.strip("$%,.")))


def _stated(text: str) -> tuple[list[str], list[str], list[str]]:
    """The things a script can compare exactly: e-mail addresses, links, figures (in that order)."""
    emails = list(dict.fromkeys(match.lower() for match in _EMAIL.findall(text)))
    rest = _EMAIL.sub(" ", text)
    urls = list(dict.fromkeys(match.rstrip(".,").lower() for match in _URL.findall(rest)))
    return emails, urls, _figures(_URL.sub(" ", rest))


def _kit_lines(kit_file: str, under: str | None = None) -> list[str]:
    """The "- " lines of a kit; with `under`, only those below that sub-title."""
    found, inside = [], under is None
    for raw in kit_file.split("\n"):
        if raw.startswith("- "):
            if inside:
                found.append(raw[2:].strip())
        elif under is not None:
            inside = raw.strip() == under
    return found


def _stem(word: str) -> str:
    for ending in ("ing", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[:-len(ending)]
    return word


def _content_words(text: str) -> list[str]:
    return list(dict.fromkeys(_stem(word) for word in re.findall(r"[a-z]{4,}", text.lower())))


def _section_check(name: str, fragment: str, kit_file: str, heading: str, needs_paragraph: bool) -> dict:
    scan = _scan(fragment)
    words = _squash(" ".join(text for _, text in scan.blocks)) if scan.blocks else _squash("".join(scan.text))
    other = [f"h{level}" for level in sorted(set(scan.headings)) if f"h{level}" != heading]
    wrong, marks = [], []
    if scan.count.get(heading, 0) != 1:
        wrong.append(f"the {name} section needs exactly one <{heading}> and has {scan.count.get(heading, 0)}")
    if other:
        wrong.append(f"the {name} section has a heading it should not have: " + ", ".join(other))
    has_paragraph = any(_squash(text) for text in scan.p_texts)
    if needs_paragraph and not has_paragraph and not (name == "about" and scan.count.get("li")):
        wrong.append(f"the {name} section has no paragraph" + (" or list" if name == "about" else ""))
    if words.casefold() == WRITE_EXAMPLES[name].casefold():
        wrong.append(f"the {name} section is the example shown on the writer's page, not the subject of the kit")
    said = words + " " + " ".join(value.replace("mailto:", " ").replace("tel:", " ") for _, _, value in scan.refs)
    kit_body = "\n".join(_kit_lines(kit_file))
    kit_emails, kit_urls, kit_figures = _stated(kit_body)
    emails, urls, figures = _stated(said)
    added = ([e for e in emails if e not in kit_emails] + [u for u in urls if u not in kit_urls]
             + [f for f in figures if f not in kit_figures])
    if added:
        wrong.append(f"the {name} section states something its kit does not hold: " + ", ".join(added[:8]))
    # marks: what a script can count but not judge
    title = _squash(next((text for tag, text in scan.blocks if tag == heading), ""))
    if name == "about" and title.casefold().strip(" .!:") in _GENERIC_HEADINGS:
        marks.append(f"the {name} heading says nothing about the section: {title}")
    low = words.casefold()
    copied = sum(1 for line in _kit_lines(kit_file) if _squash(line).casefold().rstrip(".") in low)
    # round 4: the sections are pasted by id, so "copied whole" is the job and no longer a mark; the count is kept
    dropped = [f for f in kit_figures if f not in figures] if name == "about" else []
    if dropped:
        marks.append(f"the {name} section leaves out a figure its kit holds: " + ", ".join(dropped[:8]))
    kit_words = set(_content_words(kit_body))
    new_words = [word for word in _content_words(words) if word not in kit_words]
    said_words = _content_words(words)
    if len(said_words) >= 8 and len(new_words) > 0.6 * len(said_words):
        wrong.append(f"most of the {name} section is not from its kit: {len(new_words)} of its {len(said_words)} longer words are in no kit line"
                     " (" + ", ".join(new_words[:8]) + ")")
    elif len(new_words) > 6:
        marks.append(f"the {name} section uses {len(new_words)} words that are not in its kit: " + ", ".join(new_words[:12]))
    return {"wrong": wrong, "marks": marks, "not_in_kit": added, "words": len(words.split()), "heading": title,
            "kit_lines_copied_whole": copied, "words_not_in_kit": new_words[:20]}


def write_gate(lines_text: str, plan: object, kit_top: str, kit_about: str, sections: object, kits_read: object = None,
               sections_read: object = None, named: object = None, heading: object = None) -> dict:
    """The Write quest's gate: each kit is the plan's lines, and each section is the section asked for, made from its kit.
    With the read-back files and the name check: each section shows exactly the planned lines, in order, as quotes;
    the <h1> is the picked piece of the name store; the heading is the one the room chose."""
    if not isinstance(sections, dict) or not isinstance(sections.get("top"), str) or not isinstance(sections.get("about"), str):
        raise ValueError("sections.json needs top and about")
    if not isinstance(plan, dict):
        raise ValueError("plan.json is not an object")
    known = _lines(lines_text)
    wrong = []
    kits_match = True
    for which, given in (("top", kit_top), ("about", kit_about)):
        try:
            same = kit_text(known, plan, which) == given.replace("\r\n", "\n")
        except ValueError:
            same = False
        if not same:
            kits_match = False
            wrong.append(f"the {which} kit is not the lines the plan picked for it")
    has_what = bool(_kit_lines(kit_top, "What it is:"))
    top = _section_check("top", sections["top"], kit_top, "h1", needs_paragraph=has_what)
    about = _section_check("about", sections["about"], kit_about, "h2", needs_paragraph=True)
    name = top["heading"]
    name_source = " ".join(_kit_lines(kit_top, "Name line:") or _kit_lines(kit_top))
    in_kit = bool(name) and name.casefold().strip(" .!") in _squash(name_source).casefold()
    if name and not in_kit:
        wrong.append("the <h1> is not words of the " + ("Name line" if _kit_lines(kit_top, "Name line:") else "kit")
                     + ", word for word: " + name[:80])
    if name and in_kit and len(name.split()) > 12:
        wrong.append("the <h1> is a whole sentence of the kit, not a name: " + name[:80])
    wrong = wrong + top["wrong"] + about["wrong"]
    repairs = sections.get("fixed") if isinstance(sections.get("fixed"), dict) else {}
    marks, pasted = [], {}
    if kits_read is not None:
        wrong += _quotes_wrong(kits_read, "out/kits-quoted.json")
    if isinstance(named, dict):
        marks += [str(mark) for mark in named.get("marks") or []]
        if top["heading"] != _squash(str(named.get("name", ""))):
            wrong.append("the <h1> is not the piece the name room pointed at")
    if sections_read is not None:
        wrong += _quotes_wrong(sections_read, "out/sections-quoted.json")
        shown = sections_read.get("sections") if isinstance(sections_read, dict) and isinstance(sections_read.get("sections"), dict) else {}
        first = [named["name_line"]] if isinstance(named, dict) and named.get("shown_as_sentence") and named.get("name_line") else []
        wanted = {"top": first + [label for label in plan.get("top") or [] if label not in first], "about": list(plan.get("about") or [])}
        for which in ("top", "about"):
            pasted[which] = list(shown.get(which) or [])
            if pasted[which] != wanted[which]:
                wrong.append(f"the {which} section does not show the planned lines, each once and in order: it shows "
                             + (", ".join(pasted[which]) or "none") + "; planned " + (", ".join(wanted[which]) or "none"))
    chosen = _label(heading, "heading")
    if heading is not None:
        if chosen in ("unknown", "unsure") or chosen not in HEADINGS:
            marks.append("the heading room could not tell which heading fits; About is used")
        if about["heading"] != HEADINGS.get(chosen, HEADINGS["about"]):
            wrong.append("the <h2> is not the heading the room chose")
    return {"ok": not wrong, "wrong": wrong, "kits_match_the_plan": kits_match,
            "lines_pasted": pasted, "name": {key: named.get(key) for key in ("name_id", "name", "picked", "candidates", "asked_a_model",
                                                                            "candidates_not_offered", "name_line", "says",
                                                                            "shown_as_sentence", "words_outside_the_name", "repairs")}
            if isinstance(named, dict) else {},
            "heading": {"chosen": chosen, "shown": about["heading"]},
            "not_in_kit": {"top": top["not_in_kit"], "about": about["not_in_kit"]},
            "words": {"top": top["words"], "about": about["words"]},
            "heading_is_in_the_kit_word_for_word": in_kit,
            "kit_lines_copied_whole": {"top": top["kit_lines_copied_whole"], "about": about["kit_lines_copied_whole"]},
            "words_not_in_kit": {"top": top["words_not_in_kit"], "about": about["words_not_in_kit"]},
            "marks": top["marks"] + about["marks"] + marks,
            "script_repairs": sum(len(v) for v in repairs.values() if isinstance(v, list)),
            "sections_sha256": _sha(sections["top"] + "\n" + sections["about"])}


# ---------------------------------------------------------------- quest 4: build and check

_CSS = (":root{{--bg:{bg};--fg:{fg};--accent:{accent};--on-accent:{on}}}\n"
        "body{{margin:0;font:1.05rem/1.6 system-ui,sans-serif;background:var(--bg);color:var(--fg)}}\n"
        "header{{background:var(--accent);color:var(--on-accent);padding:2rem 1.25rem}}\n"
        "header a{{color:var(--on-accent);margin-right:1rem}}\n"
        "header>*,main,footer{{max-width:40rem;margin-left:auto;margin-right:auto}}\n"
        "main,footer{{padding:1rem 1.25rem}}\n"
        "h1{{font-size:2rem;line-height:1.2;margin:0 0 .5rem}}\n"
        "h2{{color:var(--accent)}}\n"
        "main a,footer a{{color:var(--accent)}}\n")

_DETAIL_LINK = re.compile(r"(?P<mail>[A-Za-z0-9._%+&'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})|(?P<url>https?://[^\s<>\"')]+)")


def _linked(text: str) -> str:
    """The line, escaped, with an e-mail address or a web address made a link. Matched on the text as written,
    then each part is escaped on its own, so an & in an address stays part of the address."""
    out, at = [], 0
    for match in _DETAIL_LINK.finditer(text):
        target = match.group(0).rstrip(".,;:!?")
        out.append(html.escape(text[at:match.start()], quote=False))
        href = ("mailto:" if match.group("mail") else "") + target
        out.append(f'<a href="{html.escape(href, quote=True)}">{html.escape(target, quote=False)}</a>')
        at = match.start() + len(target)
    out.append(html.escape(text[at:], quote=False))
    return "".join(out)


def assemble(lines_text: str, plan: object, sections: object, write_check: object) -> str:
    """The page. The details are copied word for word from the brief; no model retypes a time, a price or an address."""
    if not isinstance(write_check, dict) or write_check.get("ok") is not True:
        raise ValueError("the write gate did not clear")
    if not isinstance(plan, dict) or not isinstance(sections, dict):
        raise ValueError("plan.json and sections.json must be objects")
    if write_check.get("sections_sha256") != _sha(str(sections.get("top")) + "\n" + str(sections.get("about"))):
        raise ValueError("the write gate checked other sections than these")
    known, picks, colour = _lines(lines_text), plan.get("details"), plan.get("palette")
    if not isinstance(picks, list) or any(label not in known for label in picks) or colour not in PALETTES:
        raise ValueError("plan.json does not fit the brief")
    scan = _scan(sections["top"])
    title = _squash("".join(scan.inside["h1"]))
    lead = next((_squash(text) for text in scan.p_texts if _squash(text)), title)
    if not title:
        raise ValueError("the top section has no heading text")
    if len(lead) > 155:
        lead = title   # a line of the brief is never cut short: a first line too long for a description gives way to the name
    bg, fg, accent, on = PALETTES[colour]
    # the menu word is the section's own heading (a fixed word a room chose by label), so the link says where it leads
    about_title = _squash(next((text for tag, text in _scan(sections["about"]).blocks if tag == "h2"), "")) or "About"
    menu = f'<a href="#about">{html.escape(about_title, quote=False)}</a>' + ('<a href="#details">Details</a>' if picks else "")
    details = ""
    if picks:
        details = ("<section id=\"details\">\n<h2>Details</h2>\n<ul>\n"
                   + "\n".join(f"<li>{_linked(known[label])}</li>" for label in dict.fromkeys(picks)) + "\n</ul>\n</section>\n")
    return ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"<title>{html.escape(title, quote=False)}</title>\n"
            f"<meta name=\"description\" content=\"{html.escape(lead, quote=True)}\">\n"
            "<style>\n" + _CSS.format(bg=bg, fg=fg, accent=accent, on=on) + "</style>\n</head>\n<body>\n"
            "<header id=\"top\">\n" + sections["top"].strip() + "\n"
            "<nav>" + menu + "</nav>\n</header>\n<main>\n"
            "<section id=\"about\">\n" + sections["about"].strip() + "\n</section>\n"
            + details + "</main>\n"
            "<footer><a href=\"#top\">Back to top</a></footer>\n</body>\n</html>\n")


def _luminance(colour: str) -> float:
    colour = colour.lstrip("#")
    if len(colour) == 3:
        colour = "".join(ch * 2 for ch in colour)
    parts = [int(colour[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one: str, two: str) -> float:
    light, dark = sorted((_luminance(one), _luminance(two)), reverse=True)
    return round((light + 0.05) / (dark + 0.05), 2)


def _page_tokens(css: str) -> dict[str, str]:
    return dict(re.findall(r"--([a-z-]+)\s*:\s*(#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?)\b", css))


_COLOUR_DECLARATION = re.compile(r"(?:^|[;{\s])(color|background(?:-color)?)\s*:\s*([^;}]+)", re.I)
_WCAG = (
    ("1.1.1", "Non-text content: every image has alt text", ("html_img_alt",)),
    ("1.3.1", "Info and relationships: one h1, no skipped heading level, one <main>", ("html_single_h1", "html_heading_hierarchy", "html_main_landmark")),
    ("1.4.3", "Contrast (minimum): 4.5 to 1 for every text colour the CSS sets, on the background it sits on", ("css_contrast", "css_colour_outside_tokens")),
    ("1.4.4", "Resize text: the viewport does not block zoom", ("wcag_zoom_blocked",)),
    ("2.4.2", "Page titled", ("html_title_tag",)),
    ("2.4.4", "Link purpose: every link has words (a script cannot say whether the words make sense)", ("html_link_without_text",)),
    ("3.1.1", "Language of page", ("html_lang_attr",)),
    ("4.1.1", "Parsing: tags close in order, ids are unique", ("html_unbalanced_tags", "html_duplicate_id")),
)
_WCAG_NOT_CHECKED = ["keyboard use (2.1.1)", "focus order and a visible focus (2.4.3, 2.4.7)", "reflow at 320 px (1.4.10)",
                     "text spacing (1.4.12)", "whether link words and headings make sense (2.4.4, 2.4.6)",
                     "reading order with a screen reader (1.3.2)", "everything else in WCAG 2.2"]


def lint(page: str) -> dict:
    """lint_web_ui for a one-file site, on the real page, plus the parts of WCAG a script can compute.
    Nothing here is told to the script; it reads the HTML and the CSS inside it."""
    scan = _scan(page)
    findings = []

    def find(rule: str, detail: str) -> None:
        findings.append({"file": "out/index.html", "rule": rule, "severity": "error", "detail": detail})

    important = len(re.findall(r"!\s*important\b", page, flags=re.I))
    if important:
        find("css_no_important", f"{important} !important occurrence(s)")
    viewport = scan.metas.get("viewport")
    if viewport is None:
        find("html_viewport_meta", "Missing <meta name=\"viewport\">")
    elif "width=" not in viewport.replace(" ", "").lower():
        find("html_viewport_meta", "<meta name=\"viewport\"> sets no width")
    else:
        scale = re.search(r"maximum-scale\s*=\s*([0-9.]+)", viewport, re.I)
        if re.search(r"user-scalable\s*=\s*(?:no|0)\b", viewport, re.I) or (scale and float(scale.group(1)) < 2):
            find("wcag_zoom_blocked", "The viewport stops a visitor from zooming in")
    if not re.fullmatch(r"[A-Za-z0-9-]+", scan.lang):
        find("html_lang_attr", "Missing lang attribute on <html>")
    if not _squash("".join(scan.inside["title"])):
        find("html_title_tag", "Missing or empty <title>")
    if not scan.metas.get("description", "").strip():
        find("html_meta_description", "Missing <meta name=\"description\">")
    if scan.headings.count(1) != 1:
        find("html_single_h1", f"{scan.headings.count(1)} <h1> tags; a page has one")
    for before, after in zip(scan.headings, scan.headings[1:]):
        if after > before + 1:
            find("html_heading_hierarchy", f"Skipped heading level h{before} -> h{after}")
            break
    if scan.count.get("main", 0) != 1:
        find("html_main_landmark", f"{scan.count.get('main', 0)} <main> elements; a page has one")
    for _ in range(scan.img_without_alt):
        find("html_img_alt", "<img> missing alt attribute")
    seen, duplicate_ids = set(), 0
    for ident in scan.ids:
        if ident in seen:
            duplicate_ids += 1
            find("html_duplicate_id", f"Duplicate id={ident}")
        seen.add(ident)
    broken = outside = 0
    for tag, name, ref in scan.refs:
        ref = ref.strip()
        low = ref.lower()
        if low.startswith(("http://", "https://", "//")):
            if not (tag == "a" and name == "href"):
                outside += 1
                find("html_external_resource", f"<{tag}> loads {ref[:80]}: the page is not self-contained")
            continue
        if low.startswith(("mailto:", "tel:", "data:")):
            continue
        if ref.startswith("#"):
            if ref[1:] and ref[1:] not in seen:
                broken += 1
                find("html_broken_local_ref", f"Missing local ref: {ref}")
            continue
        broken += 1  # the site is one file: there is nothing beside it for a local path to reach
        find("html_broken_local_ref", f"Missing local ref: {ref[:80] or '(empty)'}")
    empty_links = sum(1 for _, words in scan.links if not words.strip())
    if empty_links:
        find("html_link_without_text", f"{empty_links} link(s) have no words")
    if scan.style_attrs > 3:
        find("html_inline_style_budget", f"{scan.style_attrs} inline style attributes exceed budget 3")
    if scan.unbalanced:
        find("html_unbalanced_tags", "Tags not closed in order: " + ", ".join(scan.unbalanced[:6]))

    # the CSS inside the page: nothing is fetched, and every colour is one of the page's own named colours
    css = "".join(scan.inside["style"])
    everything = css + " " + " ".join(scan.styles)
    if re.search(r"@import\b", everything, re.I):
        outside += 1
        find("html_external_resource", "The CSS uses @import: the page is not self-contained")
    for target in re.findall(r"url\(\s*['\"]?([^'\")\s]*)", everything, re.I):
        if not target.lower().startswith("data:"):
            outside += 1
            find("html_external_resource", f"The CSS loads {target[:80] or '(empty)'}: the page is not self-contained")
    tokens = _page_tokens(css)
    pairs, rules = [], []
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        selector = _squash(selector)
        if selector == ":root":
            continue
        got = {}
        for prop, value in _COLOUR_DECLARATION.findall(body):
            named = re.fullmatch(r"var\(--([a-z-]+)\)", value.strip())
            if not named:
                find("css_colour_outside_tokens", f"{selector} sets {prop.lower()} to {value.strip()[:40]}: not one of the page's named colours, so its contrast is not known")
            else:
                got["color" if prop.lower() == "color" else "background"] = named.group(1)
        rules.append((selector, got))
    for style in scan.styles:
        if _COLOUR_DECLARATION.search(style):
            find("css_colour_outside_tokens", "A style attribute sets a colour: its contrast is not known")
    grounds = {selector: got["background"] for selector, got in rules if "background" in got}
    if "body" not in grounds or "color" not in dict(rules).get("body", {}):
        find("css_contrast", "body does not set both its text colour and its background from the page's named colours")
    for selector, got in rules:
        if "color" in got:
            ground = got.get("background") or (grounds.get("header") if selector.startswith("header") else None) or grounds.get("body")
            if ground and (got["color"], ground) not in pairs:
                pairs.append((got["color"], ground))
    ratios = {}
    for one, two in pairs:
        label = f"{one}_on_{two}"
        if one not in tokens or two not in tokens:
            find("css_contrast", f"Cannot compute {label}: --{one} or --{two} is not set as a hex colour")
            continue
        ratios[label] = contrast(tokens[one], tokens[two])
        if ratios[label] < MIN_CONTRAST:
            find("css_contrast", f"{label} contrast {ratios[label]} is under {MIN_CONTRAST}")
    hit = {finding["rule"] for finding in findings}
    checked = [{"criterion": number, "what": what, "passed": not hit.intersection(rules_)} for number, what, rules_ in _WCAG]
    return {"station_id": "website-lint", "tokens_used": 0, "passed": not findings,
            "page_sha256": _sha(page), "page_bytes": len(page.encode("utf-8")),
            "metrics": {"important_count": important, "inline_style_count": scan.style_attrs,
                        "missing_alt_count": scan.img_without_alt, "duplicate_id_count": duplicate_ids,
                        "broken_ref_count": broken, "external_resource_count": outside,
                        "unbalanced_tag_count": len(scan.unbalanced), "contrast": ratios},
            "wcag": {"scope": "only what a script can compute from the file; this is not a WCAG audit",
                     "script_checks_passed": all(row["passed"] for row in checked), "checked": checked,
                     "not_checked": _WCAG_NOT_CHECKED},
            "findings": findings}


def build_gate(page: str, lines_text: str, plan: object, sections: object, lint_report: object, page_read: object = None) -> dict:
    """The Build quest's gate. Does the page hold what the earlier quests settled, and is the lint of this very page?
    With the read-back of the page: every planned line is on it as a quote, and it shows no line the plan did not place."""
    if not isinstance(plan, dict) or not isinstance(sections, dict):
        raise ValueError("plan.json and sections.json must be objects")
    known, digest, scan, wrong = _lines(lines_text), _sha(page), _scan(page), []
    lint_ok = isinstance(lint_report, dict) and lint_report.get("passed") is True
    same_page = isinstance(lint_report, dict) and lint_report.get("page_sha256") == digest
    if not lint_ok:
        wrong.append("the lint did not pass")
    if not same_page:
        wrong.append("the lint report is not of this page (other sha256)")
    holds = all(isinstance(sections.get(k), str) and sections[k].strip() and sections[k].strip() in page for k in ("top", "about"))
    if not holds:
        wrong.append("the page does not hold the two checked sections as they were checked")
    picks = [label for label in plan.get("details") or [] if label in known]
    wanted = [_squash(known[label]) for label in picks]
    block = re.search(r'<section id="details">(.*?)</section>', page, re.S)
    shown = [_squash(text) for tag, text in _scan(block.group(1)).blocks if tag == "li"] if block else []
    missing = [label for label, text in zip(picks, wanted) if text not in shown]
    if shown != wanted:
        wrong.append("the Details list is not the picked brief lines, word for word and in order"
                     + (": missing " + ", ".join(missing) if missing else ""))
    colour = plan.get("palette")
    applied = colour in PALETTES and tuple(_page_tokens("".join(scan.inside["style"])).get(t) for t in _TOKENS) == PALETTES[colour]
    if not applied:
        wrong.append("the page's colours are not the picked palette")
    routes = ["#" + ident for ident in scan.ids]
    menu = {href for href, _ in scan.links if href.startswith("#")}
    unreachable = [route for route in routes if route not in menu]
    if unreachable or "#about" not in routes or (picks and "#details" not in routes):
        wrong.append("the menu does not reach every section: " + ", ".join(unreachable or ["a section is missing"]))
    quotes, fixed_words, on_page = -1, [], []
    if page_read is not None:
        wrong += _quotes_wrong(page_read, "out/page-quoted.json")
        if isinstance(page_read, dict):
            quotes = len(page_read.get("picks") or []) + len(page_read.get("name") or [])
            fixed_words = [str(word) for word in page_read.get("fixed_words") or []]
            on_page = [str(label) for label in page_read.get("lines_on_the_page") or []]
            planned = [label for which in ("top", "about", "details") for label in plan.get(which) or []]
            allowed = set(planned) | set(plan.get("name") or [])
            absent = [label for label in planned if label not in on_page]
            strangers = [label for label in on_page if label not in allowed]
            twice = sorted({label for label in on_page if on_page.count(label) > 1})
            if absent:
                wrong.append("a planned line is not on the page as a quote: " + ", ".join(absent))
            if strangers:
                wrong.append("the page shows a line the plan did not place: " + ", ".join(strangers))
            if twice:
                wrong.append("the page shows a line twice: " + ", ".join(twice))
            if any(word not in FIXED_WORDS for word in fixed_words):
                wrong.append("the page shows words that are neither the brief nor one of the fixed words")
    return {"ok": not wrong, "wrong": wrong, "page_sha256": digest, "page_bytes": len(page.encode("utf-8")),
            "description": {"line": page_read.get("description"), "also_a_paragraph_on_the_page": bool(page_read.get("description_is_also_a_paragraph"))}
            if isinstance(page_read, dict) else {},
            "quotes_on_the_page": quotes, "lines_on_the_page": on_page, "fixed_words_on_the_page": fixed_words,
            "lint_passed": lint_ok, "lint_is_of_this_page": same_page,
            "lint_findings": len(lint_report.get("findings") or []) if isinstance(lint_report, dict) else -1,
            "wcag_script_checks_passed": bool(isinstance(lint_report, dict) and (lint_report.get("wcag") or {}).get("script_checks_passed")),
            "page_holds_the_checked_sections": holds, "details_picked": len(picks), "details_on_the_page": len(shown),
            "details_missing": missing, "palette": colour, "palette_applied": applied, "routes": routes,
            "menu_reaches_every_section": not unreachable,
            "has_a_way_to_get_in_touch": any(href.lower().startswith(("mailto:", "tel:", "http")) for href, _ in scan.links)}


# ---------------------------------------------------------------- second look: what the two rooms are handed

def page_text(page: str, build_check: object) -> str:
    """The words a visitor sees, top to bottom, one labelled line each. No markup, no CSS."""
    if not isinstance(build_check, dict) or build_check.get("ok") is not True:
        raise ValueError("the build gate did not clear")
    if build_check.get("page_sha256") != _sha(page):
        raise ValueError("the build gate checked another page")
    scan = _scan(page)
    out = ["Words a visitor sees on the page, top to bottom:"]
    for count, (tag, text) in enumerate(((t, _squash(x)) for t, x in scan.blocks if _squash(x)), 1):
        out.append(f"V{count}: {text}")
    if len(out) == 1:
        raise ValueError("the page shows a visitor no words")
    reach = [href for href, _ in scan.links if not href.startswith("#")]
    out.append("Links a visitor can follow: " + (", ".join(reach) if reach else "none"))
    return "\n".join(out) + "\n"


def page_store(page_text_file: bytes) -> str:
    """The first lines a visitor sees, as a store cut out of out/page-text.md (ids V1, V2, ...), so the second look
    points at a line by id and the line it pointed at can be held to the page text. Only the top of the page is
    stored (LOOK_LINES lines, LOOK_BYTES bytes): what a page is about stands there, and the room stays small."""
    pieces, size = [], 0
    for label, text in _labelled_rows(page_text_file.decode("utf-8"), "V"):
        size += len(text.encode("utf-8"))
        if len(pieces) >= LOOK_LINES or (pieces and size > LOOK_BYTES):
            break
        pieces.append((label, text))
    return _store_file(page_text_file, pieces, "out/page-text.md")


def look_ids(store: object) -> str:
    """The ids the second look may answer with, printed from the store's own labels (an example id on a page gets
    copied: in the first real runs the room pointed at the page's example id four times out of four)."""
    rows = _store_rows(store)
    if not rows:
        raise ValueError("the page store holds no piece")
    return "Ids you may answer with: " + ", ".join(rows) + "\n"


def name_kit(named: object, build_check: object) -> str:
    """The page's main heading and nothing else, for the blind question "is this a name?"."""
    if not isinstance(build_check, dict) or build_check.get("ok") is not True:
        raise ValueError("the build gate did not clear")
    name = named.get("name") if isinstance(named, dict) else None
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name-check.json holds no name")
    return NAME_KIT_TITLE + "\n" + name + "\n"


def look_quoted(name_kit_text: str, name_store_: object, page_text_file: str, store: object, spot_done: object) -> dict:
    """What the second look was shown and what it pointed at, as quotes. "name": the heading the blind room saw,
    held to the name store. "picks": each line a yes pointed at, pasted from out/page-text.md by its label and
    held to the store of the page text."""
    names = _Reader(name_store_)
    if name_kit_text.startswith(NAME_KIT_TITLE + "\n"):
        names.read(name_kit_text[len(NAME_KIT_TITLE) + 1:].split("\n", 1)[0])
    rows = dict(_labelled_rows(page_text_file, "V"))
    _store_rows(store)
    pointed = _ids(spot_done.get("lines")) if isinstance(spot_done, dict) and _label(spot_done, "done") == "yes" else []
    picks = [{"id": label, "text": rows.get(label, "")} for label in pointed]
    return {"name": names.picks, "picks": picks, "pointed": "yes" if picks else "no",
            "read": "out/name-kit.md, out/spot-done.json", "quotes": len(names.picks) + len(picks), "not_in_store": names.unknown}


def quotes_gate(files: dict) -> dict:
    """Counts the quotes that were read back. Each of those files passed its own fingerprint lock before this room
    could read it; this room adds them up for the receipt and says so when a file is missing or holds text that is
    in no store."""
    wrong, counts = [], {}
    for name in QUOTED_FILES:
        report = files.get(name)
        wrong += _quotes_wrong(report, f"out/{name}.json")
        if isinstance(report, dict):
            counts[name] = sum(len(report.get(key) or []) for key in QUOTE_KEYS)
    return {"ok": not wrong, "wrong": wrong, "quotes": counts, "total": sum(counts.values()), "files": len(counts)}


# ---------------------------------------------------------------- level gate

def receipt(task: str, page: str, brief_check: object, plan_check: object, write_check: object, build_check: object,
            spot_done: object, quotes_check: object = None, spot_name: object = None, site_type: object = None,
            look_read: object = None) -> dict:
    """Does the finished page follow from the four quests? The second look is reported, never acted on.
    Nothing is deployed, here or anywhere. Every count, every mark, everything left out or unknown is listed."""
    digest = _sha(page)
    gates = {"know_the_brief": brief_check, "plan": plan_check, "write": write_check, "build_and_check": build_check}
    cleared = {name: isinstance(check, dict) and check.get("ok") is True for name, check in gates.items()}
    if quotes_check is not None:
        cleared["quotes"] = isinstance(quotes_check, dict) and quotes_check.get("ok") is True
    same_page = isinstance(build_check, dict) and build_check.get("page_sha256") == digest

    def held(check: object, key: str, default: object) -> object:
        return check.get(key, default) if isinstance(check, dict) else default

    done = _label(spot_done, "done")
    not_asked = held(plan_check, "not_asked", []) or []
    marks = [str(mark) for mark in list(held(plan_check, "marks", []) or []) + list(held(write_check, "marks", []) or [])]
    if not_asked:
        marks.append("no room was asked about these brief lines (more lines than slots); they are not on the page: " + ", ".join(map(str, not_asked)))
    if done == "no":
        marks.append("second look: the page is not about what the request asks for")
    low = task.lower()
    # ---- round 4: counts, the second look's marks, what was left out, what is unknown
    named = held(write_check, "name", {}) or {}
    heading = held(write_check, "heading", {}) or {}
    answers = held(plan_check, "answers", {}) or {}
    second = held(plan_check, "second_check", {}) or {}
    pointed = _ids(held(spot_done, "lines", [])) if done == "yes" else []
    if len(pointed) > 1:
        marks.append(f"second look: the room pointed at {len(pointed)} lines; the first is reported")
    quoted = {pick.get("id"): pick.get("text") for pick in held(look_read, "picks", []) or [] if isinstance(pick, dict)}
    heading_is = _label(spot_name, "heading_is")
    heading_is = "unknown" if heading_is == "unsure" else heading_is
    if heading_is == "sentence":
        marks.append("second look: the main heading reads as a sentence, not a name: " + str(named.get("name", "")))
    asked_type = _label(site_type, "site_type")
    asked_type = asked_type if asked_type in SITE_TYPES else "unknown"
    not_built = [said for pattern, said in _NOT_BUILT if re.search(pattern, low)]
    if asked_type not in ("landing-page", "unknown"):
        said = f"the request reads as asking for a {asked_type} (a room's answer): one landing page is built"
        marks.append(said)
        not_built.append(said)
    left_out = dict(held(plan_check, "left_out", {}) or {})
    if named.get("name_line") and named.get("shown_as_sentence") is False:
        left_out[str(named["name_line"])] = {"first": "name line: only its name is shown, as the heading", "second": str(named.get("says")), "by": "a room, and a script looked at the words left over"}
    unknown = [f"{label}: what kind of line it is, or who it is for" for label in held(plan_check, "unknown", []) or []]
    if named.get("says") == "unknown":
        unknown.append("whether the name line says more than the name")
    if heading.get("chosen") in ("unknown", "unsure", None) and heading:
        unknown.append("which heading fits the about section")
    if asked_type == "unknown":
        unknown.append("which kind of site the request asks for")
    if heading_is in ("unknown", None) and spot_name is not None:
        unknown.append("second look: whether the main heading is a name")
    notes_check = held(plan_check, "builder_notes_check", {}) or {}
    headings = [str(line) for line in held(brief_check, "heading_lines", []) or []]
    not_acted_on = [str(label) for label in held(plan_check, "builder_lines_not_acted_on", []) or []]
    described = held(build_check, "description", {}) or {}
    model_rooms = {"line rooms": [held(plan_check, "asked", 0), SLOTS], "second-check rooms": [second.get("asked", 0), SLOTS],
                   "builder-note rooms": [notes_check.get("asked", 0), NOTE_SLOTS],
                   "palette room": [1 if held(plan_check, "palette_asked_a_model", False) else 0, 1],
                   "name room": [1 if named.get("asked_a_model") else 0, 1],
                   "name-line room": [1 if named.get("name_line") else 0, 1], "heading room": [1, 1], "site-type room": [1, 1],
                   "second look": [2, 2]}
    counts = {"brief_lines": held(plan_check, "brief_lines", 0), "placed_by_a_script": held(plan_check, "placed_by_script", 0),
              "line_rooms": {"asked": held(plan_check, "asked", 0), "answers": answers, "empty": held(plan_check, "empty_slots", 0),
                             "not_asked": len(not_asked)},
              "second_check_rooms": {"asked": second.get("asked", 0), "answers": second.get("answers", {}),
                                     "kept": second.get("kept", 0), "left_out": second.get("left_out", 0),
                                     "doubted": second.get("doubted", 0), "empty": SLOTS - int(second.get("asked", 0) or 0)},
              "builder_note_rooms": {"asked": notes_check.get("asked", 0), "agreed": notes_check.get("agreed", 0),
                                     "doubted": len(notes_check.get("doubted") or []), "not_asked": len(notes_check.get("not_asked") or []),
                                     "empty": NOTE_SLOTS - int(notes_check.get("asked", 0) or 0)},
              "name_room": {"pieces_offered": named.get("candidates", 0), "not_offered": named.get("candidates_not_offered", 0),
                            "asked_a_model": bool(named.get("asked_a_model"))},
              "lines_on_the_page": len(held(build_check, "lines_on_the_page", []) or []),
              "lines_left_out": len(left_out), "lines_not_asked": len(not_asked),
              "quotes_read_back": held(quotes_check, "quotes", {}), "quotes_total": held(quotes_check, "total", 0),
              "model_rooms_that_asked_a_model": sum(pair[0] for pair in model_rooms.values()),
              "model_rooms_answered_by_a_script": sum(pair[1] - pair[0] for pair in model_rooms.values()),
              "model_rooms": {name: {"asked": pair[0], "of": pair[1]} for name, pair in model_rooms.items()}}
    produced = ("One file, out/index.html: a one-page site. Every sentence on it is a line of the brief, word for word; the "
                "heading is a piece of the brief; the other words are the fixed words listed here. No model wrote any of it. "
                "It was not opened in a browser, not deployed, not published and not sent.")
    extra = {"what_this_level_produced": produced, "counts": counts, "left_out": left_out, "unknown": unknown,
             "fixed_words_on_the_page": held(build_check, "fixed_words_on_the_page", []),
             "name": {"shown": named.get("name"), "piece": named.get("name_id"), "name_line": named.get("name_line"),
                      "name_line_shown_as_a_sentence": named.get("shown_as_sentence")},
             "site_type": {"asked_for": asked_type, "built": BUILT["site_archetype"]},
             "palette": {"used": held(plan_check, "palette", None), "how": held(plan_check, "palette_source", None)},
             "builder_lines_acted_on": held(plan_check, "builder_lines_acted_on", []),
             "builder_lines_not_acted_on": {"lines": not_acted_on,
                                            "why": "this level can act on colour only; no model writes, so tone and wording are acted on by nothing"},
             "lines_a_second_room_doubts": {"on_the_page": held(plan_check, "doubted_by_second_check", []),
                                            "set_aside_by_a_script": notes_check.get("doubted", []),
                                            "builder_notes_no_room_looked_at": notes_check.get("not_asked", [])},
             "brief_headings_not_on_the_page": headings,
             "description": {"line": described.get("line"), "also_a_paragraph_on_the_page": described.get("also_a_paragraph_on_the_page"),
                             "note": "the description is not seen on the page; a search engine may show it under the title"},
             "known_failure_count": len(marks) + len(left_out) + len(not_asked) + len(unknown) + len(headings)}
    return {**extra, "page": "out/index.html", "page_bytes": len(page.encode("utf-8")), "page_sha256": digest,
            "quest_gates": cleared, "build_gate_is_of_this_page": same_page,
            "lint_passed": held(build_check, "lint_passed", False), "lint_findings": held(build_check, "lint_findings", -1),
            "wcag": "partial: script checks " + ("passed" if held(build_check, "wcag_script_checks_passed", False) else "did not pass")
                    + "; see out/lint.json for what was and was not checked",
            "details_on_the_page": held(build_check, "details_on_the_page", -1),
            "has_a_way_to_get_in_touch": held(build_check, "has_a_way_to_get_in_touch", False),
            "script_repairs": {"plan": held(plan_check, "repair_count", 0), "sections": held(write_check, "script_repairs", 0)},
            "brief_lines_not_used": held(plan_check, "lines_not_used", []),
            "built": dict(BUILT, routes=held(build_check, "routes", [])),
            "asked_but_not_built": not_built,
            "lines_no_room_was_asked_about": held(plan_check, "not_asked", []),
            "empty_slots": held(plan_check, "empty_slots", 0),
            "second_look": {"page_is_about_the_request": done, "line_pointed_at": pointed[:1],
                            "line_pointed_at_reads": quoted.get(pointed[0]) if pointed else None,
                            "main_heading_is": heading_is, "acted_on": False},
            "marks": marks, "mark_count": len(marks),
            "ready": bool(all(cleared.values()) and same_page), "auto_deploy": False, "deployed": False}


def _numbered(pattern: str, count: int = SLOTS) -> list[str]:
    return [pattern % number for number in range(1, count + 1)]


def run(incoming: Path, outgoing: Path) -> str:
    """One script room: reads its contract and its files under `incoming`, writes its one file under `outgoing`.
    Each branch reads exactly the files its room is registered with (spec.py), in that order."""
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station, outputs = contract.get("station_id"), contract.get("outputs") or []
    if not isinstance(station, str) or not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each website step writes one file")

    def raw(path: str) -> bytes:
        return (incoming / path).read_bytes()

    def text(path: str) -> str:
        return raw(path).decode("utf-8")

    def data(path: str) -> object:
        return json.loads(text(path))

    def as_json(value: object) -> str:
        return json.dumps(value, indent=1, ensure_ascii=False) + "\n"

    numbered_slot = re.fullmatch(r"website-(slot|drop-slot|note-slot)-(\d\d)", station)
    if numbered_slot and not 1 <= int(numbered_slot.group(2)) <= (NOTE_SLOTS if numbered_slot.group(1) == "note-slot" else SLOTS):
        raise ValueError("Station contract mismatch")
    if station == "website-number-brief":
        wrote = number_brief(text("in/brief.md"))
    elif station == "website-brief-store":
        wrote = brief_store(raw("in/brief.md"), text("out/brief.md"))
    elif station == "website-brief-quoted":
        raw("in/brief.md")
        wrote = as_json(brief_quoted(text("out/brief.md"), data("out/brief-store.json")))
    elif station == "website-brief-gate":
        wrote = as_json(brief_gate(text("in/brief.md"), text("out/brief.md"), data("out/brief-quoted.json")))
    elif station == "website-presort":
        wrote = as_json(presort(text("out/brief.md"), data("out/brief-check.json")))
    elif numbered_slot and numbered_slot.group(1) == "slot":
        wrote = slot(text("out/brief.md"), data("out/presort.json"), int(numbered_slot.group(2)))
    elif station == "website-slots-quoted":
        raw("in/brief.md")
        wrote = as_json(slots_quoted([text(path) for path in _numbered("out/slot-%02d.md")], data("out/brief-store.json"),
                                     "out/slot-01.md .. out/slot-%02d.md" % SLOTS))
    elif station == "website-kinds":
        wrote = as_json(kinds_collect(data("out/presort.json"), [data(path) for path in _numbered("out/kind-%02d.json")]))
    elif numbered_slot and numbered_slot.group(1) == "drop-slot":
        number = numbered_slot.group(2)
        wrote = drop_slot(text("out/slot-%s.md" % number), data("out/kind-%s.json" % number))
    elif station == "website-drop-slots-quoted":
        raw("in/brief.md")
        wrote = as_json(slots_quoted([text(path) for path in _numbered("out/drop-slot-%02d.md")], data("out/brief-store.json"),
                                     "out/drop-slot-01.md .. out/drop-slot-%02d.md" % SLOTS))
    elif station == "website-drops":
        wrote = as_json(drops_collect(data("out/kinds.json"), [data(path) for path in _numbered("out/drop-%02d.json")]))
    elif numbered_slot and numbered_slot.group(1) == "note-slot":
        wrote = note_slot(text("out/brief.md"), data("out/presort.json"), int(numbered_slot.group(2)))
    elif station == "website-note-slots-quoted":
        raw("in/brief.md")
        wrote = as_json(slots_quoted([text(path) for path in _numbered("out/note-slot-%02d.md", NOTE_SLOTS)], data("out/brief-store.json"),
                                     "out/note-slot-01.md .. out/note-slot-%02d.md" % NOTE_SLOTS))
    elif station == "website-notes":
        wrote = as_json(notes_collect(data("out/presort.json"), [data(path) for path in _numbered("out/note-%02d.json", NOTE_SLOTS)]))
    elif station == "website-look-ids":
        wrote = look_ids(data("out/page-store.json"))
    elif station == "website-palette-kit":
        wrote = palette_kit(text("out/brief.md"), data("out/presort.json"), data("out/kinds.json"))
    elif station == "website-palette-kit-quoted":
        raw("in/brief.md")
        wrote = as_json(kits_quoted({"out/palette-kit.md": text("out/palette-kit.md")}, data("out/brief-store.json")))
    elif station == "website-plan-collect":
        wrote = as_json(collect(text("out/brief.md"), data("out/presort.json"), data("out/kinds.json"), data("out/drops.json"),
                                data("out/palette.json"), data("out/notes.json")))
    elif station == "website-plan-gate":
        wrote = as_json(plan_gate(text("out/brief.md"), data("out/presort.json"), data("out/plan.json"), data("out/slots-quoted.json"),
                                  data("out/drop-slots-quoted.json"), data("out/palette-kit-quoted.json"),
                                  data("out/note-slots-quoted.json")))
    elif station == "website-kit-top":
        wrote = kit(text("out/brief.md"), data("out/plan.json"), data("out/plan-check.json"), "top")
    elif station == "website-kit-about":
        wrote = kit(text("out/brief.md"), data("out/plan.json"), data("out/plan-check.json"), "about")
    elif station == "website-heading-kit":
        wrote = heading_kit(text("out/kit-about.md"))
    elif station == "website-name-store":
        wrote = name_store(raw("in/brief.md"), text("out/brief.md"), data("out/plan.json"), data("out/plan-check.json"))
    elif station == "website-name-slot":
        wrote = name_slot(text("out/brief.md"), data("out/plan.json"), data("out/name-store.json"))
    elif station == "website-says-slot":
        wrote = says_slot(text("out/brief.md"), data("out/plan.json"), data("out/plan-check.json"), data("out/name-store.json"),
                          data("out/name-pick.json"))
    elif station == "website-kits-quoted":
        raw("in/brief.md")
        wrote = as_json(kits_quoted({path: text(path) for path in ("out/kit-top.md", "out/kit-about.md", "out/heading-kit.md",
                                                                   "out/name-slot.md", "out/says-slot.md")},
                                    data("out/brief-store.json"), data("out/name-store.json")))
    elif station == "website-name-check":
        wrote = as_json(name_check(text("out/brief.md"), data("out/plan.json"), data("out/name-store.json"), data("out/name-pick.json"),
                                   data("out/says.json")))
    elif station == "website-write-top":
        wrote = write_top(data("out/brief-store.json"), data("out/name-store.json"), data("out/plan.json"), data("out/name-check.json"))
    elif station == "website-write-about":
        wrote = write_about(data("out/brief-store.json"), data("out/plan.json"), data("out/heading.json"))
    elif station == "website-tidy":
        wrote = as_json(tidy(text("out/top.html"), text("out/about.html")))
    elif station == "website-sections-quoted":
        raw("in/brief.md")
        wrote = as_json(sections_quoted(text("out/top.html"), text("out/about.html"), data("out/sections.json"),
                                        data("out/brief-store.json"), data("out/name-store.json")))
    elif station == "website-write-gate":
        wrote = as_json(write_gate(text("out/brief.md"), data("out/plan.json"), text("out/kit-top.md"), text("out/kit-about.md"),
                                   data("out/sections.json"), data("out/kits-quoted.json"), data("out/sections-quoted.json"),
                                   data("out/name-check.json"), data("out/heading.json")))
    elif station == "website-assemble":
        wrote = assemble(text("out/brief.md"), data("out/plan.json"), data("out/sections.json"), data("out/write-check.json"))
    elif station == "website-lint":
        wrote = as_json(lint(text("out/index.html")))
    elif station == "website-page-quoted":
        raw("in/brief.md")
        wrote = as_json(page_quoted(text("out/index.html"), data("out/brief-store.json"), data("out/name-store.json")))
    elif station == "website-build-gate":
        wrote = as_json(build_gate(text("out/index.html"), text("out/brief.md"), data("out/plan.json"), data("out/sections.json"),
                                   data("out/lint.json"), data("out/page-quoted.json")))
    elif station == "website-page-text":
        wrote = page_text(text("out/index.html"), data("out/build-check.json"))
    elif station == "website-page-store":
        wrote = page_store(raw("out/page-text.md"))
    elif station == "website-name-kit":
        wrote = name_kit(data("out/name-check.json"), data("out/build-check.json"))
    elif station == "website-look-quoted":
        raw("in/brief.md")
        wrote = as_json(look_quoted(text("out/name-kit.md"), data("out/name-store.json"), text("out/page-text.md"),
                                    data("out/page-store.json"), data("out/spot-done.json")))
    elif station == "website-quotes-gate":
        wrote = as_json(quotes_gate({name: data("out/%s.json" % name) for name in QUOTED_FILES}))
    elif station == "website-receipt":
        wrote = as_json(receipt(text("in/task.txt"), text("out/index.html"), data("out/brief-check.json"), data("out/plan-check.json"),
                                data("out/write-check.json"), data("out/build-check.json"), data("out/spot-done.json"),
                                data("out/quotes-check.json"), data("out/spot-name.json"), data("out/site-type.json"),
                                data("out/look-quoted.json")))
    else:
        raise ValueError("Station contract mismatch")
    out_file = outgoing / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_bytes(wrote.encode("utf-8"))
    return outputs[0]


def main() -> int:
    run(Path("/room/in"), Path("/room/out"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
