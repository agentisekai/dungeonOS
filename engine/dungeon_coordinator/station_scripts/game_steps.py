"""Offline deterministic steps of the Videogame Builder level. One file, every script room of the level; no model.

What this level honestly makes: the design of one small grid game (parts, rules, one level) and a single
web page built from a fixed template that shows it. What a script proves: the parts and the level agree,
the level is the stated size, it has one start and one exit, and a search finds a way to win. Nothing here
runs the page in a browser, and nothing is published.

Round 4 (2026-11-29, evening). The pitch is cut into fingerprinted pieces (a store). Every model room answers
one small thing: yes / no about ONE sentence, the id of ONE stored piece, ONE square of the board, or ONE label.
A script collects each family. Every file that pastes pitch text forward is read back by a script room whose
lock (json_pieces_match_store) holds each quote to the store and the store to the pitch. Added stations:

  game-pieces, game-store, game-pieces-quoted       the pitch as labelled sentences, the store, the read-back
  game-piece-slot-NN, game-slots-quoted             one sentence per slot (EMPTY-SLOT when there is none)
  game-collect-option-K, game-collect-tell-KIND     twelve yes/no answers about one kind of thing -> one file
  game-name-cands-PART, game-name-kit-PART          words cut from the sentences that tell of a part, as pieces
  game-names, game-names-store, game-names-quoted   the picked words as names, their store, the read-back
  game-kits-quoted, game-name-kits-quoted, game-parts-quoted, game-page-quoted, game-looks-quoted,
  game-fit-slots-quoted, game-name-slots-quoted     read-backs
  game-wall, game-put-kit-NN, game-draw, game-placed  the board, one thing to place per room, the level
  game-fit-slot-NN, game-fits                       second look, blind: one label per sentence, a script compares
  game-name-slot-K, game-names-fit                  second look, blind: one label per name, a script compares
  game-quotes-gate                                  counts every quote that was read back

The stations of rounds 1 to 3 (below) keep their ids.

  Quest 1, know the pitch
  game-size          reads the level size from the pitch ("8 by 6 squares"); a default when the pitch gives none
  game-menu          the pitch as context, then the parts a game may have, the optional ones on labelled lines
  game-freeze        the pitch, byte for byte, as the record of what this build was made from
  game-asks          reads the request (in/task.txt) and the pitch for things this level does not make
  game-pitch-gate    the quest's gate: the size is in range, the menu is the menu of this pitch, the asks are listed

  Quest 2, plan
  game-option-slot-1..3  one slot each: the pitch on labelled lines and ONE optional part, for one yes/no room
  game-options       collects the three yes/no answers into options.json (no yes at all is "none")
  game-naming-kit    the kit of the room that names the parts (pitch, the eight parts; no option labels)
  game-plan-gate     the quest's gate: the two answers are usable; counts names from the pitch, invented, plain

  Quest 3, build
  game-parts         the parts list (symbol, part, name, what it does) from the two answers, repaired
  game-rules         the rules table and the size
  game-frame         an empty level of the stated size and the list of symbols to place: the drawing room's kit
  game-level-tidy    repairs what a script can repair in the drawn level (row lengths, stray symbols)
  game-states        the states of the page's fixed logic (playing, won, lost only with a hazard)
  game-count         how many squares each part has in the level; the total is the sum
  game-level-gate    the quest's gate: size, one start, one exit, every symbol defined, the level is what the tidy
                     script makes of the drawing, and a breadth-first search for a way from start to exit

  Quest 4, page
  game-page          a web page from a fixed template that shows the rules and lets the level be played
  game-lint-page     the quest's gate: structure rules (those of the old pack's lint_web_ui that apply to one
                     file), nothing from outside, the logic is the template's, the level is the checked level

  Second look and the level's gate
  game-fits-look     the kit of the room that asks whether the level has what the pitch describes
  game-names-look    the kit of the room that asks whether a name is from another world
  game-receipt       the level's gate: "ready" is computed from the four quest gates; the second look is reported

The old pack asked a model to write {"deterministic_seed_verified": true, "softlock_count": 0}. Nothing checked it.
"""

from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
from collections import deque
from pathlib import Path

DEFAULT_SIZE = (8, 6)  # columns, rows
MIN_COLS, MAX_COLS, MIN_ROWS, MAX_ROWS = 5, 12, 4, 10
MAX_PITCH_LINES, MAX_LINE_CHARS = 12, 200  # what a model room is handed stays small

# part key, symbol, plain name, what it does. The first four are in every game.
PARTS = (
    ("wall", "#", "Wall", "stops the player"),
    ("floor", ".", "Floor", "the player walks on it"),
    ("player", "S", "Player", "marks where the player starts; the level has exactly one"),
    ("exit", "E", "Exit", "reaching it wins the level; the level has exactly one"),
    ("key", "K", "Key", "picking it up lets the player pass the door"),
    ("door", "D", "Door", "stops the player until the key is picked up"),
    ("hazard", "H", "Hazard", "stepping on it loses the level"),
    ("coin", "C", "Coin", "picking it up adds one to the score"),
)
ALWAYS = ("wall", "floor", "player", "exit")
# label on the menu, the part keys it switches on, the line the room reads
OPTIONS = (
    ("O1", ("key", "door"), "key and door: the door stops the player until the key is picked up"),
    ("O2", ("hazard",), "hazard: stepping on it loses the level"),
    ("O3", ("coin",), "coin: picking it up adds one to the score"),
    ("O4", (), "none of the optional parts"),
)
NONE_LABEL = "O4"
# words in a pitch that go with an option. Used for a mark on the plan gate, never to change the room's answer.
OPTION_WORDS = {
    "O1": r"keys?|lock(?:ed|s)?|unlock\w*",
    "O2": r"avoid\w*|hazards?|traps?|spikes?|deadly|lava|los(?:e|es|ing)|ends the try|dies?|kills?",
    "O3": r"coins?|collect\w*|scor(?:e|es|ing)|points|gems?|treasures?",
}
# the example on the naming room's page (another game). A name copied from it is replaced by the plain name.
EXAMPLE_NAMES = {"wall": "Hedge", "floor": "unknown", "player": "Postman", "exit": "Garden Gate", "key": "unknown",
                 "door": "unknown", "hazard": "Wasp Nest", "coin": "Parcel"}
SYMBOL = {key: symbol for key, symbol, _, _ in PARTS}
SIZE_FROM = ("pitch", "default", "pitch, pulled into range")
_NAME = re.compile(r"[A-Za-z][A-Za-z' -]{0,29}")
_SIZE = re.compile(r"(?i)(?<![\d.])(\d{1,3})\s*(?:x|×|by)\s*(\d{1,3})(?![\d.])")
_NOT_A_LEVEL_UNIT = re.compile(r"(?i)\s*-?\s*(?:feet|foot|ft|inch(?:es)?|cm|mm|m\b|met(?:er|re)s?|px|pixels?|minutes?|seconds?|years?|kg)")
MOVES = {"U": (-1, 0), "D": (1, 0), "L": (0, -1), "R": (0, 1)}
# what this level does not make: a pattern for the word, and what the owner gets instead
NOT_MADE = (
    (r"platformers?|platform game", "no jumping or gravity; the player moves one square at a time"),
    (r"rogue-?li[kt]es?", "one fixed level; nothing is generated"),
    (r"tactics|tactical|turn-based", "one player piece; no units or turns against an opponent"),
    (r"shooters?|racing|rpg", "a grid puzzle is made instead"),
    (r"godot|three\.?js|webgl|unity|unreal|canvas", "the page is plain HTML with the board as text"),
    (r"enem(?:y|ies)|monsters?|boss(?:es)?", "nothing moves except the player"),
    (r"timers?|countdown|time limit", "there is no clock"),
    (r"multiplayer|two players|co-?op", "one player"),
    (r"sounds?|music|audio", "the page is silent"),
    (r"random\w*|procedural\w*","nothing is random; the level is the one drawn"),
    (r"pixel[- ]art|sprites?|palettes?|animat\w+", "the board is drawn with text symbols"),
    (r"(?:several|many|more|\d+) levels", "one level"),
)
_NEGATION = {"no", "not", "without", "never", "nothing", "none", "isn't", "doesn't", "neither", "nor"}
MAKES = "one small grid puzzle: walls, floor, one start, one exit, and optionally key and door, hazard, coin; one level; one web page"

# ---- round 4: slots, kinds, the things to place (spec.py holds the same numbers; a test compares them)
EMPTY_SLOT = "EMPTY-SLOT"
PIECE_SLOTS = 12   # sentences of the pitch that are asked about; the rest are named as not asked
PART_KEYS = tuple(key for key, _, _, _ in PARTS)
PLAIN = {key: plain for key, _, plain, _ in PARTS}
PART_OF_SYMBOL = {symbol: key for key, symbol, _, _ in PARTS}
TELL_KINDS = ("wall", "floor", "player", "exit")           # asked of every sentence, to find each part's name
NAME_SOURCE = {"wall": "tell-wall", "floor": "tell-floor", "player": "tell-player", "exit": "tell-exit",
               "key": "option-1", "door": "option-1", "hazard": "option-2", "coin": "option-3"}
NAME_LETTER = {"wall": "W", "floor": "F", "player": "Y", "exit": "X", "key": "K", "door": "D", "hazard": "H", "coin": "C"}
MAX_NAME_SENTENCES, MAX_NAME_CANDIDATES, MAX_NAME_KIT_CHARS = 3, 12, 700
NO_SIGNAL_FROM = 4   # this many sentences asked and every one answered yes: no signal, the answers are not used
# what a naming kit asks the words for: what the thing does first, the script's word for it last (playtest: "the wall
# of this game" got unknown with "Plant benches" on the list)
NAME_THING = {"wall": "what stops the player and cannot be walked through", "floor": "the ground the player walks on",
              "player": "who or what the player is", "exit": "the way out, where the level is won",
              "key": "what is picked up to open the locked thing", "door": "the locked thing that stops the player until it is opened",
              "hazard": "what ends the try when it is stepped on", "coin": "what is picked up for points"}
WHERE_EMPTY = '{"tells": "no-sentence"}'
NAME_EMPTY = '{"named": "unknown"}'
FIT_EMPTY = '{"meets": "no-sentence"}'
NAME_FIT_EMPTY = '{"does": "no-name"}'
# the things one room each places on the board, in order: (thing, symbol)
PUTS = (("gap", "D"), ("start", "S"), ("exit", "E"), ("key", "K"), ("hazard", "H"), ("hazard", "H"), ("hazard", "H"),
        ("coin", "C"), ("coin", "C"), ("coin", "C"), ("wall", "#"), ("wall", "#"))
PUT_REQUIRED = (1, 2, 3, 4, 5, 8)   # when the thing is in the game, a script places it if the room gives no usable square
FIT_LABELS = ("blocks", "exit", "lock", "hurts", "pickup", "other", "nothing", "unknown")
FIT_NEEDS = {"lock": ("key", "door"), "hurts": ("hazard",), "pickup": ("coin",)}
FIT_OF_OPTION = {"O1": "lock", "O2": "hurts", "O3": "pickup"}
NAME_FIT_OF_PART = {"wall": "blocks", "floor": "floor", "player": "player", "exit": "exit", "key": "key", "door": "locked",
                    "hazard": "hurts", "coin": "pickup"}
CUT_NOTE = "..."
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")
_STOP = frozenset("""a an the is are was were be been it its in on at of to and or but must can may will would should there no not up
one first this that these those with for by from as into onto when then until except nothing every each has have they he she you
your their his her who what which while so if does do did only also very just""".split())


def _norm(text: str) -> str:
    return text.replace("﻿", "").replace("\r\n", "\n").replace("\r", "\n")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- quest 1: know the pitch

def read_size(pitch: str) -> dict:
    """The level size is the first "N by M" or "NxM" that is not a measure of something else (feet, pixels, minutes).
    Columns by rows. A size outside what this level can draw is pulled into range, and what was asked is kept."""
    pitch = _norm(pitch)
    found = next((m for m in _SIZE.finditer(pitch) if not _NOT_A_LEVEL_UNIT.match(pitch, m.end())), None)
    if not found:
        return {"cols": DEFAULT_SIZE[0], "rows": DEFAULT_SIZE[1], "from": "default", "asked": ""}
    cols, rows = int(found.group(1)), int(found.group(2))
    kept_cols, kept_rows = min(max(cols, MIN_COLS), MAX_COLS), min(max(rows, MIN_ROWS), MAX_ROWS)
    return {"cols": kept_cols, "rows": kept_rows, "from": "pitch" if (cols, rows) == (kept_cols, kept_rows) else "pitch, pulled into range",
            "asked": f"{cols} by {rows}"}


def all_pitch_lines(pitch: str) -> list[str]:
    """The pitch as plain lines. A heading is a line like any other, except a title on the very first line
    when the pitch has other lines. List marks are dropped."""
    raw = [line.strip() for line in _norm(pitch).split("\n") if line.strip()]
    has_body = any(not line.startswith("#") for line in raw)
    out = []
    for index, line in enumerate(raw):
        if line.startswith("#"):
            if index == 0 and has_body and re.match(r"#(?!#)", line):
                continue
            line = line.lstrip("#").strip()
        line = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)
        if line:
            out.append(line)
    return out


def pitch_lines(pitch: str) -> list[str]:
    """What the rooms are handed: at most twelve lines, each cut at two hundred characters."""
    return [line if len(line) <= MAX_LINE_CHARS else line[:MAX_LINE_CHARS - 3] + "..." for line in all_pitch_lines(pitch)[:MAX_PITCH_LINES]]


def menu(pitch: str) -> str:
    """The pitch as context (never labelled), then the parts. Only the optional parts carry a label."""
    lines = pitch_lines(pitch)
    if not lines:
        raise ValueError("game-pitch.md has no lines")
    out = ["Pitch:"] + ["> " + line for line in lines] + ["", "Parts in every game:"]
    out += [f"- {key}: {does}" for key, _, _, does in PARTS if key in ALWAYS]
    out += ["", "Optional parts:"] + [f"{label}: {text}" for label, _, text in OPTIONS]
    return "\n".join(out) + "\n"


def menu_pitch(menu_text: str) -> list[str]:
    """The pitch lines of a menu, back out of it."""
    out = []
    for line in _norm(menu_text).split("\n"):
        if line.startswith("Parts in every game:"):
            break
        if line.startswith("> "):
            out.append(line[2:])
    return out


def freeze(pitch: str) -> str:
    return pitch


# ---- the pitch as fingerprinted pieces (the store), and quotes read back

def pitch_sentences(pitch: str) -> list[str]:
    """Every sentence of the pitch, in order, each cut out of its line unchanged (so it stands in the pitch byte for byte)."""
    out = []
    for line in all_pitch_lines(pitch):
        out += [part.strip() for part in _SENTENCE_END.split(line) if part.strip()]
    return out


def pieces_sheet(pitch: str) -> str:
    """out/pitch-lines.md: one labelled sentence per line (P1, P2, ...). Rooms are handed one of these at a time."""
    sentences = pitch_sentences(pitch)
    if not sentences:
        raise ValueError("game-pitch.md has no sentences")
    return "".join(f"P{number}: {text}\n" for number, text in enumerate(sentences, 1))


def _labelled_rows(text: str, prefix: str, lead: str = "") -> list[tuple[str, str]]:
    """(label, text) of each line "<lead><label>: <text>", exactly as written (nothing is trimmed)."""
    rows = (re.match(rf"^{re.escape(lead)}({prefix}\d{{1,4}}): (.*)$", raw) for raw in text.split("\n"))
    return [(m.group(1), m.group(2)) for m in rows if m]


def _after(marker: str, text: str) -> list[str]:
    """What stands after `marker` on each line that starts with it, exactly as written."""
    return [raw[len(marker):] for raw in text.split("\n") if raw.startswith(marker)]


def _store_json(source_sha256: str, pieces: list, **more) -> str:
    """The store file the lock reads. pieces: (id, text) or (id, text, {extra fields})."""
    if not pieces:
        raise ValueError("there is nothing to store")
    if len({piece[0] for piece in pieces}) != len(pieces):
        raise ValueError("a piece id is used twice")
    rows = []
    for piece in pieces:
        row = {"id": piece[0], "text": piece[1], "sha256": _sha(piece[1])}
        row.update(piece[2] if len(piece) > 2 else {})
        rows.append(row)
    head = json.dumps({"source_sha256": source_sha256, **more}, ensure_ascii=False)
    body = ",\n".join("  " + json.dumps(row, ensure_ascii=False) for row in rows)   # one piece per line: small, and easy to read
    return head[:-1] + ',\n "pieces": [\n' + body + "\n ]}\n"


def pitch_store(pitch: str, sheet: str) -> str:
    """out/pitch-store.json: every sentence (P1 ...) and every line the menu shows whole (L1 ...) as a piece with
    its fingerprint. A piece that is not in the pitch byte for byte stops the room, with its id."""
    source = pitch.encode("utf-8")
    pieces = _labelled_rows(sheet, "P")
    if [text for _label, text in pieces] != pitch_sentences(pitch):
        raise ValueError("out/pitch-lines.md is not the sentences of this pitch")
    pieces += [(f"L{number}", line) for number, line in enumerate(all_pitch_lines(pitch)[:MAX_PITCH_LINES], 1) if len(line) <= MAX_LINE_CHARS]
    for label, text in pieces:
        if not text or text.encode("utf-8") not in source:
            raise ValueError(f"{label} is not in in/game-pitch.md byte for byte; it cannot be quoted")
    return _store_json(hashlib.sha256(source).hexdigest(), pieces)


def _store_rows(store: object) -> dict[str, str]:
    pieces = store.get("pieces") if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError("the store was not read")
    return {piece["id"]: piece["text"] for piece in pieces
            if isinstance(piece, dict) and isinstance(piece.get("id"), str) and isinstance(piece.get("text"), str)}


def _sentence_ids(rows: dict) -> list[str]:
    """P1, P2, ... of a store, in number order."""
    return sorted((label for label in rows if re.fullmatch(r"P\d{1,4}", label)), key=lambda label: int(label[1:]))


class _Reader:
    """Collects what one read-back room read. Each text is written down as it stands in the file, with the id of the
    stored piece that has exactly that text. A text that is no stored piece gets an id that is in no store, so the
    lock refuses it: the room reports what it read, the lock judges it. The same piece read twice is one pick, but
    only when the text is the same too. A plain name and a line cut for length are not quotes of the pitch; they
    are counted apart, with the reason."""

    def __init__(self, store: object):
        self.rows = _store_rows(store)
        self.by_text: dict[str, str] = {}
        for name, text in self.rows.items():
            self.by_text.setdefault(text, name)
        self.picks, self.seen, self.unknown, self.set_aside = [], {}, 0, {"plain name": 0, "cut for length": 0}

    def read(self, text: str, labels=()) -> None:
        name = next((label for label in labels if self.rows.get(label) == text), None) or self.by_text.get(text)
        if name is None and labels and labels[0] in self.rows:
            name = labels[0]   # the file says this is that piece and the text differs: the lock will say so
        if name is None and len(text) == MAX_LINE_CHARS and text.endswith(CUT_NOTE):
            self.set_aside["cut for length"] += 1
            return
        if name is None:
            self.unknown += 1
            name = f"NOT-IN-STORE-{self.unknown}"
        if name not in self.seen:
            self.seen[name] = text
            self.picks.append({"id": name, "text": text})
        elif self.seen[name] != text:
            self.picks.append({"id": name, "text": text})   # same label, other words: the lock refuses the file

    def read_name(self, part: str, text: str) -> None:
        """A part's name as a file shows it: the stored name of that part, or the part's plain name (not a quote)."""
        label = f"NAME-{part}"
        if self.rows.get(label) == text:
            self.read(text, (label,))
        elif text == PLAIN.get(part):
            self.set_aside["plain name"] += 1
        else:
            self.read(text, (label,))

    def report(self, read: str, **more) -> dict:
        return {"picks": self.picks, "read": read, "quotes": len(self.picks),
                "not_quotes": {why: count for why, count in self.set_aside.items() if count}, **more}


def pieces_quoted(sheet: str, menu_text: str, store: object) -> dict:
    """out/pitch-lines.md and out/menu.md read back: every labelled sentence and every pitch line of the menu."""
    reader = _Reader(store)
    for label, text in _labelled_rows(sheet, "P"):
        reader.read(text, (label,))
    for number, text in enumerate(menu_pitch(menu_text), 1):
        reader.read(text, (f"L{number}",))
    return reader.report("out/pitch-lines.md, out/menu.md")


def asks(task: str, pitch: str) -> dict:
    """Words in the request or the pitch that name something this level does not make. A word after "no" or
    "without" in the same sentence is not an ask."""
    found, seen = [], set()
    for where, text in (("request", _norm(task)), ("pitch", _norm(pitch))):
        for pattern, instead in NOT_MADE:
            for hit in re.finditer(r"(?i)(?<![A-Za-z])(?:" + pattern + r")(?![A-Za-z])", text):
                before = re.split(r"[.;:!?\n]", text[:hit.start()])[-1].casefold().split()[-3:]
                word = " ".join(hit.group(0).casefold().split())
                if _NEGATION & set(before) or (where, word) in seen:
                    continue
                seen.add((where, word))
                found.append({"asked": word, "where": where, "this_level": instead})
    request = " ".join(_norm(task).split())
    return {"request": request[:300], "request_given": bool(request), "not_made": found, "makes": MAKES}


MAX_SENTENCE_CHARS = 400   # a longer sentence is not handed to a room; it is named as not asked


def asked_sentences(pairs: list) -> tuple[list[str], list[str]]:
    """Which sentences get a slot: the first PIECE_SLOTS that are short enough. The others are named, never dropped
    in silence. `pairs` is [(label, text)] in order."""
    asked = [label for label, text in pairs if len(text) <= MAX_SENTENCE_CHARS][:PIECE_SLOTS]
    return asked, [label for label, _text in pairs if label not in asked]


def pitch_gate(size: object, menu_text: str, asked: object, frozen: str, sheet: str = None, store: object = None, quoted: object = None) -> dict:
    """The Know-the-pitch quest's gate."""
    wrong = []
    pairs = _labelled_rows(sheet or "", "P")
    try:
        expected_sheet = pieces_sheet(frozen)
    except ValueError:
        expected_sheet = None
    if expected_sheet is None or sheet != expected_sheet:
        wrong.append("out/pitch-lines.md is not the sentences of this pitch, one labelled line each")
    try:
        if json.loads(pitch_store(frozen, sheet or "")) != store:
            wrong.append("the store is not the store of this pitch (a piece or a fingerprint differs)")
    except ValueError as error:
        wrong.append("the store could not be made again from this pitch: " + str(error))
    picks = quoted.get("picks") if isinstance(quoted, dict) else None
    if not isinstance(picks, list) or any(not isinstance(pick, dict) or str(pick.get("id", "")).startswith("NOT-IN-STORE") for pick in picks):
        wrong.append("the read-back of the sentences is missing or holds a quote that is in no store")
    slots_asked, slots_not_asked = asked_sentences(pairs)
    ok_size = (isinstance(size, dict) and type(size.get("cols")) is int and type(size.get("rows")) is int
               and MIN_COLS <= size["cols"] <= MAX_COLS and MIN_ROWS <= size["rows"] <= MAX_ROWS and size.get("from") in SIZE_FROM
               and isinstance(size.get("asked"), str))
    if not ok_size:
        wrong.append(f"the size is not whole numbers from {MIN_COLS} by {MIN_ROWS} to {MAX_COLS} by {MAX_ROWS} with where it came from")
    elif {key: size[key] for key in ("cols", "rows", "from", "asked")} != read_size(frozen):
        wrong.append("the size is not the size this pitch states")
    every = all_pitch_lines(frozen)
    if not every:
        wrong.append("the pitch has no lines")
    try:
        expected = menu(frozen)
    except ValueError:
        expected = None
    if expected is None or _norm(menu_text) != expected:
        wrong.append("the menu is not the menu of this pitch (its pitch lines, the four parts every game has, the four option lines)")
    not_made = asked.get("not_made") if isinstance(asked, dict) else None
    if (not isinstance(not_made, list) or not isinstance(asked.get("request"), str)
            or any(not isinstance(item, dict) or set(item) != {"asked", "where", "this_level"} for item in not_made)):
        wrong.append("the list of things asked for that this level does not make is missing or not a list")
        not_made = []
    notes = []
    if ok_size and size["from"] == "pitch, pulled into range":
        notes.append(f"the pitch asks for {size['asked']}; this level draws {size['cols']} by {size['rows']}")
    if ok_size and size["from"] == "default":
        notes.append(f"the pitch states no level size; {size['cols']} by {size['rows']} is used")
    left_out = max(0, len(every) - MAX_PITCH_LINES)
    if left_out:
        notes.append(f"{left_out} pitch lines after the first {MAX_PITCH_LINES} are not on the menu (their sentences are still asked about, slots allowing)")
    if slots_not_asked:
        notes.append(f"{len(slots_not_asked)} sentences have no slot and no room asks about them: " + ", ".join(slots_not_asked))
    return {"ok": not wrong, "wrong": wrong, "notes": notes,
            "sentences": len(pairs), "asked": slots_asked, "not_asked": slots_not_asked, "slots": PIECE_SLOTS,
            "slots_empty": PIECE_SLOTS - len(slots_asked), "quotes_read_back": len(picks) if isinstance(picks, list) else 0,
            "cols": size.get("cols") if ok_size else None, "rows": size.get("rows") if ok_size else None,
            "pitch_lines": len(every), "pitch_lines_left_out": left_out, "pitch_sha256": _sha(frozen),
            "request": asked.get("request") if isinstance(asked, dict) and isinstance(asked.get("request"), str) else "",
            "not_made": not_made}


# ---------------------------------------------------------------- quest 2: plan

def _cleared(check: object, what: str) -> dict:
    if not isinstance(check, dict) or check.get("ok") is not True:
        raise ValueError(f"{what} did not clear; nothing is made from it")
    return check


def option_slot(sheet: str, pitch_check: object, number: int) -> str:
    """The candidates of one optional part: every sentence of the pitch on its labelled line, and the part. The
    twelve yes/no rooms of this part each see ONE of these sentences (their own slot file); the collecting script
    reads this file to know which sentences there are and which have no slot."""
    _cleared(pitch_check, "the pitch gate")
    pairs = _labelled_rows(sheet, "P")
    if not pairs:
        raise ValueError("out/pitch-lines.md holds no sentences")
    _label, _keys, part = OPTIONS[number - 1]
    out = ["Pitch:"] + [f"{label}: {text}" for label, text in pairs]
    out += ["", "Already in every game, and never the part in question: walls, floor, the player's start, the exit (the way out)."]
    out += ["", "The part in question:", part]
    return "\n".join(out) + "\n"


def piece_slot(store: object, pitch_check: object, number: int, empty: str = WHERE_EMPTY) -> str:
    """One slot: ONE sentence of the pitch, pasted from the store by id. Nothing else: the question is on the
    room's page. With no such sentence the file starts with EMPTY-SLOT and carries the answer, so no model is called."""
    check = _cleared(pitch_check, "the pitch gate")
    rows, asked = _store_rows(store), check.get("asked")
    if not isinstance(asked, list) or not 1 <= number <= PIECE_SLOTS:
        raise ValueError("the pitch gate's file does not say which sentences are asked about")
    if number > len(asked):
        return EMPTY_SLOT + "\n" + empty + "\n"
    if asked[number - 1] not in rows:
        raise ValueError(f"{asked[number - 1]} is not in the store")
    return "Sentence: " + rows[asked[number - 1]] + "\n"


def _slot_sentence(slot_text: str) -> str | None:
    if slot_text.startswith(EMPTY_SLOT + "\n") or not slot_text.startswith("Sentence: "):
        return None
    return slot_text[len("Sentence: "):].split("\n", 1)[0]


def slots_quoted(slots: list, store: object, read: str) -> dict:
    """The slot files read back: the one sentence each shows. An empty slot shows none."""
    reader = _Reader(store)
    shown = [_slot_sentence(slot_text) for slot_text in slots]
    for text in shown:
        if text is not None:
            reader.read(text)
    return reader.report(read, empty_slots=sum(1 for text in shown if text is None))


def kits_quoted(option_files: list, naming_kit_text: str, store: object) -> dict:
    """The three candidate files and the naming kit read back: every labelled sentence and every pitch line shown."""
    reader = _Reader(store)
    for text in option_files:
        for label, line in _labelled_rows(text, "P"):
            reader.read(line, (label,))
    for number, line in enumerate(_after("> ", naming_kit_text), 1):
        reader.read(line, (f"L{number}",))
    return reader.report("out/option-1.md, out/option-2.md, out/option-3.md, out/naming-kit.md")


def _said(answer: object, key: str, allowed: tuple) -> str:
    value = answer.get(key) if isinstance(answer, dict) else None
    value = value.strip().casefold() if isinstance(value, str) else None
    value = "unknown" if value == "unsure" else value
    return value if value in allowed else "unreadable"


def collect_where(pairs: list, answers: list) -> dict:
    """Twelve yes/no answers about one kind of thing, one per sentence, as one result. `pairs` is the labelled
    sentences in order. Counts what was asked, said yes, said no, could not be told, was empty, was never asked.
    When four or more sentences were asked and every one got a yes, that is no signal: none of them is used, and
    it is said so (a room that says yes to everything has not read anything)."""
    asked, not_asked = asked_sentences(pairs)
    said, stray = {}, []
    for number in range(PIECE_SLOTS):
        answer = answers[number] if number < len(answers) else None
        value = _said(answer, "tells", ("yes", "no", "unknown", "no-sentence"))
        if number < len(asked):
            said[asked[number]] = "unreadable" if value == "no-sentence" else value
        elif value != "no-sentence":
            stray.append(number + 1)
    yes = [label for label in asked if said[label] == "yes"]
    no_signal = len(asked) >= NO_SIGNAL_FROM and len(yes) == len(asked)
    count = lambda word: sum(1 for value in said.values() if value == word)
    return {"lines": [] if no_signal else yes, "said_yes": yes, "said": said, "no_signal": no_signal, "not_asked": not_asked,
            "could_not_tell": [label for label in asked if said[label] in ("unknown", "unreadable")],
            "counts": {"slots": PIECE_SLOTS, "asked": len(asked), "yes": len(yes), "no": count("no"), "unknown": count("unknown"),
                       "unreadable": count("unreadable"), "empty": PIECE_SLOTS - len(asked), "not_asked": len(not_asked)},
            "empty_slots_that_answered": stray}


def option_collect_one(number: int, slot_text: str, answers: list) -> dict:
    """out/option-K.json, the file the three-answer collector always read: asked yes with the labels of the
    sentences that tell of the part (eight at most on `lines`, which a lock holds to the candidates file), or no."""
    label, _keys, part = OPTIONS[number - 1]
    result = collect_where(_labelled_rows(slot_text, "P"), answers)
    lines = result.pop("lines")
    out = {"asked": "yes" if lines else "no"}
    if lines:
        out["lines"] = lines[:8]
    return {**out, "option": label, "part": part.split(":")[0], "lines_past_eight": lines[8:], **result}


def tell_collect(kind: str, sheet: str, answers: list) -> dict:
    """out/tell-KIND.json: which sentences tell of the wall, the floor, the player or the way out."""
    return {"kind": kind, **collect_where(_labelled_rows(sheet, "P"), answers)}


def options_collect(answers: list) -> dict:
    """Collects the three option files into the one file the rest of the level reads. No yes at all is 'none'."""
    said, because, counts, no_signal, not_asked, unsure = {}, {}, {}, [], [], {}
    for (label, _keys, _text), answer in zip(OPTIONS[:3], answers):
        value = answer.get("asked") if isinstance(answer, dict) else None
        said[label] = value if value in ("yes", "no") else "unreadable"
        if value == "yes":
            lines = answer.get("lines")
            because[label] = [line for line in lines if isinstance(line, str)] if isinstance(lines, list) else []
        if isinstance(answer, dict):
            counts[label] = answer.get("counts") if isinstance(answer.get("counts"), dict) else {}
            no_signal += [label] if answer.get("no_signal") is True else []
            not_asked += [line for line in answer.get("not_asked") or [] if isinstance(line, str) and line not in not_asked]
            if answer.get("could_not_tell"):
                unsure[label] = [line for line in answer["could_not_tell"] if isinstance(line, str)]
    yes = [label for label, value in said.items() if value == "yes"]
    return {"lines": yes or [NONE_LABEL], "answers": said, "because": because, "said_yes": len(yes), "slots": 3, "slots_empty": 0,
            "unreadable": [label for label, value in said.items() if value == "unreadable"],
            "counts": counts, "no_signal": no_signal, "not_asked": not_asked, "could_not_tell": unsure}


# ---- names: words cut from the sentences that tell of a part, pointed at by id

def name_candidates(sentence: str) -> list[str]:
    """Word groups of one sentence that could be a name: one to three words that stand side by side with one space
    between them, none of them a filler word. Each is cut out of the sentence unchanged."""
    runs, run, last_end = [], [], None
    for match in _WORD.finditer(sentence):
        joined = last_end is not None and sentence[last_end:match.start()] == " "
        if match.group(0).casefold() in _STOP:
            runs, run, last_end = runs + [run], [], None
            continue
        if not joined:
            runs, run = runs + [run], []
        run.append(match)
        last_end = match.end()
    out = []
    for run in runs + [run]:
        for first in range(len(run)):
            for last in range(first, min(first + 3, len(run))):
                text = sentence[run[first].start():run[last].end()]
                if _clean_name(text) == text and text not in out:
                    out.append(text)
    return out


def name_cands(part: str, where: object, store: object) -> str:
    """out/name-cands-PART.json: a small store of its own. Pieces: the word groups cut from the (at most three)
    sentences that the yes/no rooms said tell of this part. Each is in its sentence, so in the pitch, byte for
    byte. With nothing to choose from the file says so (`none`) and holds one placeholder piece, never shown."""
    rows = _store_rows(store)
    lines = where.get("lines") if isinstance(where, dict) else None
    if isinstance(where, dict) and "asked" in where and where.get("asked") != "yes":
        lines = []
    if not isinstance(lines, list):
        raise ValueError("the file that says which sentences tell of this part was not read")
    lines = [label for label in lines if isinstance(label, str) and label in rows]
    shown, per_sentence = [], []
    for label in lines[:MAX_NAME_SENTENCES]:   # the first is always shown; a further one only while the kit stays small
        if shown and sum(len(rows[seen]) for seen in shown) + len(rows[label]) > MAX_NAME_KIT_CHARS:
            break
        shown.append(label)
    for label in shown:
        per_sentence.append([(text, label) for text in name_candidates(rows[label])])
    found, taken, plain_out = [], set(), 0
    own = {part, PLAIN[part].casefold()}
    while any(per_sentence):   # one from each sentence in turn, so no sentence is crowded out by the cut
        for group in per_sentence:
            if group:
                text, label = group.pop(0)
                if text.casefold() in own:
                    # playtest, runs 10 to 12: offered "player" beside "gardener", the room pointed at "player". The
                    # part's own plain word is what the page shows when no name is found; it is not a name to find.
                    plain_out += 1
                elif text not in taken:
                    taken.add(text)
                    found.append((text, label))
    kept, more = found[:MAX_NAME_CANDIDATES], found[MAX_NAME_CANDIDATES:]
    stamp = store.get("source_sha256")
    extra = {"part": part, "sentences": shown if kept else [], "sentences_not_shown": [label for label in lines if label not in shown],
             "candidates_left_out": len(more), "plain_word_not_offered": plain_out, "sentences_that_tell": len(lines), "none": not kept}
    if not kept:
        first = _sentence_ids(rows)[0]
        return _store_json(stamp, [(first, rows[first])], **extra)
    pieces = [(f"N{NAME_LETTER[part]}{number}", text, {"from": label}) for number, (text, label) in enumerate(kept, 1)]
    return _store_json(stamp, pieces, **extra)


def name_kit(part: str, cands: object, store: object) -> str:
    """The kit of one naming room: the sentences its candidates were cut from, pasted from the store by id, and
    the one thing to find the words for, said by what it does. EMPTY-SLOT when there is nothing to choose."""
    if part not in NAME_THING or not isinstance(cands, dict) or cands.get("part") != part:
        raise ValueError("the candidates are not about this part")
    rows = _store_rows(store)
    if cands.get("none") is True:
        return EMPTY_SLOT + "\n" + NAME_EMPTY + "\n"
    out = ["Sentences:"] + [f"{label}: {rows[label]}" for label in cands.get("sentences") or []]
    out += ["", f"The thing to find the words for: {NAME_THING[part]} (this game's {part})."]
    return "\n".join(out) + "\n"


def name_kits_quoted(kits: list, store: object) -> dict:
    """The eight naming kits read back: every sentence they show, by its label."""
    reader = _Reader(store)
    for text in kits:
        if not text.startswith(EMPTY_SLOT + "\n"):
            for label, line in _labelled_rows(text, "P"):
                reader.read(line, (label,))
    return reader.report("out/name-kit-*.md", kits_with_sentences=sum(1 for text in kits if not text.startswith(EMPTY_SLOT + "\n")))


def names_collect(answers: list, cands: list) -> dict:
    """out/names.json: for each of the eight parts the words the room pointed at, pasted from the candidates by id,
    or "unknown". A room never types a name. More than one id pointed at: the first is used and it is said."""
    names, picked, how, several = {}, {}, {}, []
    for part, answer, store in zip(PART_KEYS, answers, cands):
        pieces = store.get("pieces") if isinstance(store, dict) else None
        if not isinstance(pieces, list):
            raise ValueError(f"the candidates of the {part} were not read")
        rows = {piece.get("id"): piece for piece in pieces if isinstance(piece, dict) and isinstance(piece.get("from"), str)}
        value, names[part] = _said(answer, "named", ("yes", "unknown", "none")), "unknown"
        if store.get("none") is True:
            how[part] = "not asked: no sentence tells of it" if not store.get("sentences_not_shown") else "not asked: no words to choose from"
        elif value != "yes":
            how[part] = "the room found no name" if value in ("unknown", "none") else "the answer could not be read"
        else:
            words = answer.get("words")
            words = [words] if isinstance(words, dict) else words if isinstance(words, list) else []
            ids = [word.get("id") for word in words if isinstance(word, dict) and word.get("id") in rows]
            if not ids:
                how[part] = "the room pointed at nothing that is a candidate"
            else:
                piece = rows[ids[0]]
                names[part], how[part] = piece["text"], "words of the pitch"
                picked[part] = {"id": piece["id"], "text": piece["text"], "from": piece["from"]}
                several += [part] if len(ids) > 1 else []
    counted = lambda field: {part: store[field] for part, store in zip(PART_KEYS, cands) if type(store.get(field)) is int and store[field]}
    return {**names, "picked": picked, "how": how, "pointed_at_more_than_one": several,
            "candidates_left_out": counted("candidates_left_out"), "plain_word_not_offered": counted("plain_word_not_offered"),
            "sentences_that_tell": counted("sentences_that_tell"),
            "counts": {"slots": len(PART_KEYS), "asked": sum(1 for part in PART_KEYS if not how[part].startswith("not asked")),
                       "named": len(picked), "empty": sum(1 for part in PART_KEYS if how[part].startswith("not asked"))}}


def names_store(names: object, store: object) -> str:
    """out/names-store.json: the store of the pitch with one more piece per name in use (NAME-wall, ...), each cut
    from its sentence. Every later read-back is held to this one store."""
    rows = _store_rows(store)
    picked = names.get("picked") if isinstance(names, dict) else None
    if not isinstance(picked, dict):
        raise ValueError("out/names.json does not say what was picked")
    pieces = [(piece["id"], piece["text"]) for piece in store["pieces"] if isinstance(piece, dict) and piece.get("id") in rows]
    for part in PART_KEYS:
        pick = picked.get(part)
        if pick is None:
            continue
        if not isinstance(pick, dict) or names.get(part) != pick.get("text") or pick.get("from") not in rows or pick["text"] not in rows[pick["from"]]:
            raise ValueError(f"the name of the {part} is not words of the sentence it is said to come from")
        pieces.append((f"NAME-{part}", pick["text"], {"from": pick["from"], "part": part}))
    return _store_json(store.get("source_sha256"), pieces)


def names_quoted(names: object, store: object) -> dict:
    """out/names.json read back: each name that is not "unknown", as a quote of the pitch."""
    reader = _Reader(store)
    unknown = 0
    for part in PART_KEYS:
        text = names.get(part) if isinstance(names, dict) else None
        if text == "unknown" or not isinstance(text, str):
            unknown += 1
        else:
            reader.read(text, (f"NAME-{part}",))
    return reader.report("out/names.json", parts_without_a_name_from_the_pitch=unknown)


def states(parts_text: str) -> dict:
    """The states of the page's fixed game logic. "lost" exists only in a game with a hazard."""
    hazard = any(row["part"] == "hazard" for row in read_parts(parts_text))
    ends = ["won"] + (["lost"] if hazard else [])
    rows = [{"id": "playing", "next_states": ["playing"] + ends, "entered_by": "the page opens, or Start again is pressed"},
            {"id": "won", "next_states": ["playing"], "entered_by": "the player reaches E"}]
    if hazard:
        rows.append({"id": "lost", "next_states": ["playing"], "entered_by": "the player steps on H"})
    return {"states": rows, "end_states": ends, "turn_based": True, "fixed_timestep_ms": None}


def naming_kit(menu_text: str, pitch_check: object) -> str:
    """Only what "what does the pitch call each part" needs: the pitch and the eight parts. No option labels."""
    _cleared(pitch_check, "the pitch gate")
    lines = menu_pitch(menu_text)
    if not lines:
        raise ValueError("the menu holds no pitch lines")
    out = ["Pitch:"] + ["> " + line for line in lines] + ["", "Parts to name:"]
    out += [f"- {key}: {does.split(';')[0]}" for key, _, _, does in PARTS]
    return "\n".join(out) + "\n"


def _clean_name(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    name = " ".join(value.split())
    if not _NAME.fullmatch(name) or len(name.split(" ")) > 3:
        return None
    return name


def resolve_plan(options: object, names: object) -> dict:
    """Turns the two answers into the parts list. Repairs what is safe to repair and says so; lists what is wrong.
    A part ends with a name of the room's own or with its plain name. "unknown" is an answer, not a fault."""
    fixed, wrong = [], []
    known = {label: keys for label, keys, _ in OPTIONS}
    picked = options.get("lines") if isinstance(options, dict) else None
    if not isinstance(picked, list) or not picked or any(not isinstance(label, str) or label not in known for label in picked):
        wrong.append("the optional parts are not given as labels from the menu")
        picked = []
    if NONE_LABEL in picked and len(set(picked)) > 1:
        fixed.append("the answer pointed at 'none' and at a part; 'none' was dropped")
    used = list(ALWAYS) + [key for label in picked for key in known.get(label, ())]
    used = [key for key, _, _, _ in PARTS if key in used]  # menu order, no repeats
    given = names if isinstance(names, dict) else {}
    if not isinstance(names, dict):
        wrong.append("the names are not given as one JSON object")
    plain_of = {plain.casefold(): key for key, _, plain, _ in PARTS if key in used}
    rows, taken, said_unknown = [], set(), 0
    for key, symbol, plain, does in PARTS:
        if key not in used:
            continue
        value = given.get(key)
        flat = " ".join(value.split()).casefold() if isinstance(value, str) else None
        name, why = _clean_name(value), None
        if flat == "unknown":
            name, said_unknown = None, said_unknown + 1
        elif flat in (key, plain.casefold()):
            name = None  # the room wrote the part's own word: the plain name, nothing to repair
        elif name is None:
            why = "no usable name was given"
        elif plain_of.get(flat, key) != key:
            name, why = None, f"'{name}' is the plain name of another part"
        elif flat in taken:
            name, why = None, f"the name '{name}' was already given to another part"
        # round 4: a name can only be words a room pointed at in the store, so "the page's example, copied" can no
        # longer reach this script (an id that is not a candidate is refused by the room's lock).
        if why:
            fixed.append(f"{key}: {why}; the plain name '{plain}' is used")
        origin = "plain" if name is None else "model"
        name = plain if name is None else name
        taken.add(name.casefold())
        rows.append({"symbol": symbol, "part": key, "name": name, "does": does, "origin": origin, "replaced": bool(why)})
    return {"parts": rows, "fixed": fixed, "wrong": wrong, "picked": [label for label in known if label in picked and (label != NONE_LABEL or len(set(picked)) == 1)],
            "said_unknown": said_unknown}


def _stem(word: str) -> str:
    word = word.casefold().strip("'")
    if len(word) > 4 and word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


PLAN_QUOTED = ("names-quoted", "slots-quoted", "kits-quoted", "name-kits-quoted")


def plan_gate(options: object, names: object, menu_text: str, option_files: list = None, tell_files: list = None, quoted: dict = None) -> dict:
    """The Plan quest's gate. A repair is reported, not failed. It also counts, for the owner: names whose every
    word is in the pitch, names the room made up, plain names; and it marks where the picked options and the
    pitch's own words disagree. The marks change nothing.

    Round 4: it also adds up what the yes/no rooms were asked and said, per kind of thing (asked, yes, no, could
    not tell, empty slots, sentences never asked), names every kind whose answers gave no signal, and shuts when a
    read-back of pasted pitch text is missing or holds a quote that is in no store."""
    plan = resolve_plan(options, names)
    kinds, counts, no_signal, not_asked, unsure, lines_of = [], {}, [], [], {}, {}
    for (_label, _keys, text), answer in zip(OPTIONS[:3], option_files or []):
        kinds.append((text.split(":")[0], answer))
    kinds += list(zip(TELL_KINDS, tell_files or []))
    for kind, answer in kinds:
        if not isinstance(answer, dict) or not isinstance(answer.get("counts"), dict):
            plan["wrong"].append(f"the collected answers about the {kind} were not read")
            continue
        counts[kind] = answer["counts"]
        no_signal += [kind] if answer.get("no_signal") is True else []
        not_asked += [line for line in answer.get("not_asked") or [] if isinstance(line, str) and line not in not_asked]
        if answer.get("could_not_tell"):
            unsure[kind] = list(answer["could_not_tell"])
        lines_of[kind] = len(answer.get("said_yes") or [])
    quotes = {}
    for name in PLAN_QUOTED if quoted is not None else ():
        report = quoted.get(name)
        picks = report.get("picks") if isinstance(report, dict) else None
        if not isinstance(picks, list) or any(not isinstance(pick, dict) or str(pick.get("id", "")).startswith("NOT-IN-STORE") for pick in picks):
            plan["wrong"].append(f"out/{name}.json is missing or holds a quote that is in no store")
        else:
            quotes[name] = len(picks)
    how = names.get("how") if isinstance(names, dict) and isinstance(names.get("how"), dict) else {}
    round4 = {"counts": counts, "no_signal": no_signal, "not_asked": not_asked, "could_not_tell": unsure, "quotes_read_back": quotes,
              "names_how": how, "name_counts": names.get("counts") if isinstance(names, dict) and isinstance(names.get("counts"), dict) else {},
              "names_pointed_at_more_than_one": names.get("pointed_at_more_than_one") if isinstance(names, dict) else None,
              "sentences_that_tell_of_a_kind_but_were_not_shown_to_its_naming_room":
                  {kind: number - MAX_NAME_SENTENCES for kind, number in lines_of.items() if number > MAX_NAME_SENTENCES and kind not in no_signal}}
    core = _plan_gate_core(plan, options, menu_text)
    told = names.get("sentences_that_tell") if isinstance(names, dict) and isinstance(names.get("sentences_that_tell"), dict) else {}
    carried = lambda field: names.get(field) if isinstance(names, dict) and isinstance(names.get(field), dict) else {}
    round4["plain_name_though_a_sentence_tells_of_it"] = [row["part"] for row in core["names"] if row["origin"] == "plain" and told.get(row["part"])]
    round4["name_candidates_left_out"], round4["plain_word_not_offered"] = carried("candidates_left_out"), carried("plain_word_not_offered")
    return {**core, **round4}


def _plan_gate_core(plan: dict, options: object, menu_text: str) -> dict:
    pitch = "\n".join(menu_pitch(menu_text))
    pitch_words = {_stem(word) for word in re.findall(r"[A-Za-z']+", pitch)}
    named = []
    for row in plan["parts"]:
        origin = row["origin"]
        if origin == "model":
            origin = "pitch" if all(_stem(word) in pitch_words for word in re.findall(r"[A-Za-z']+", row["name"])) else "invented"
        named.append({"part": row["part"], "name": row["name"], "origin": origin})
    words_for = {label: sorted({hit.group(0).casefold() for hit in re.finditer(r"(?i)(?<![A-Za-z])(?:" + pattern + r")(?![A-Za-z])", pitch)})
                 for label, pattern in OPTION_WORDS.items()}
    picked = plan["picked"]
    count = lambda origin: sum(1 for row in named if row["origin"] == origin)
    unreadable = options.get("unreadable") if isinstance(options, dict) else None
    if unreadable:
        plan["wrong"].append("these option rooms gave no yes or no: " + ", ".join(map(str, unreadable)))
    return {"ok": not plan["wrong"], "wrong": plan["wrong"], "fixed_by_script": plan["fixed"],
            "options_said_yes": len([label for label in plan["picked"] if label != NONE_LABEL]), "option_slots": 3, "option_slots_empty": 0,
            "parts_in_use": [row["part"] for row in plan["parts"]], "names": named,
            "names_from_pitch": count("pitch"), "names_invented": count("invented"), "names_plain": count("plain"),
            "names_from_model": count("pitch") + count("invented"), "names_replaced": sum(1 for row in plan["parts"] if row["replaced"]),
            "names_said_unknown": plan["said_unknown"],
            "option_marks": {"picked": picked, "pitch_words": words_for,
                             "pitch_lines_pointed_at": options.get("because") if isinstance(options, dict) and isinstance(options.get("because"), dict) else {},
                             "picked_without_a_word": [label for label in picked if label in words_for and not words_for[label]],
                             "word_without_a_pick": [label for label, words in words_for.items() if words and label not in picked]}}


# ---------------------------------------------------------------- quest 3: build

def parts_csv(options: object, names: object, plan_check: object) -> str:
    """The parts list. Made only from a plan that cleared its gate, and only when this room resolves the two
    answers to the same parts and names the gate did."""
    _cleared(plan_check, "the plan gate")
    plan = resolve_plan(options, names)
    if plan["wrong"]:
        raise ValueError("; ".join(plan["wrong"]))
    if [(row["part"], row["name"]) for row in plan["parts"]] != [(row.get("part"), row.get("name")) for row in plan_check.get("names") or [] if isinstance(row, dict)]:
        raise ValueError("the plan gate's file is not about these two answers")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["symbol", "part", "name", "does"])
    for row in plan["parts"]:
        writer.writerow([row["symbol"], row["part"], row["name"], row["does"]])
    return out.getvalue()


def read_parts(parts_text: str) -> list[dict]:
    rows = list(csv.DictReader(io.StringIO(_norm(parts_text))))
    if not rows or any(set(row) != {"symbol", "part", "name", "does"} for row in rows):
        raise ValueError("parts.csv does not have the four columns symbol, part, name, does")
    if any(SYMBOL.get(row["part"]) != row["symbol"] for row in rows) or [row["part"] for row in rows[:4]] != list(ALWAYS):
        raise ValueError("parts.csv is not a parts list of this game: the four parts every game has, each with its own symbol")
    return rows


def _size(size: object) -> tuple[int, int]:
    if not isinstance(size, dict) or type(size.get("cols")) is not int or type(size.get("rows")) is not int:
        raise ValueError("size.json needs whole numbers cols and rows")
    if not (MIN_COLS <= size["cols"] <= MAX_COLS and MIN_ROWS <= size["rows"] <= MAX_ROWS):
        raise ValueError("size.json is outside what this level draws")
    return size["cols"], size["rows"]


def rules(parts_text: str, size: object) -> str:
    """The rules table: the size, each symbol with its name and what it does, and how the level is won and lost."""
    cols, rows = _size(size)
    parts = read_parts(parts_text)
    have = {row["part"] for row in parts}
    out = [f"Level size: {cols} columns by {rows} rows.", "", "Symbols:"]
    out += [f"{row['symbol']} = {row['name']} ({row['part']}): {row['does']}" for row in parts]
    out += ["", "Moves: one square up, down, left or right per turn.", "How to win: move the player to E."]
    out.append("How to lose: step on H." if "hazard" in have else "How to lose: there is no way to lose.")
    return "\n".join(out) + "\n"


def frame(size: object, parts_text: str) -> str:
    """The drawing room's kit: an empty level of the stated size to copy, and what to put on its floor squares."""
    cols, rows = _size(size)
    parts = {row["part"]: row for row in read_parts(parts_text)}
    out = [f"Empty level: {cols} columns by {rows} rows. Walls (#) round the edge, floor (.) inside.", "#" * cols]
    out += ["#" + "." * (cols - 2) + "#"] * (rows - 2) + ["#" * cols, "", "Change floor squares into these:"]
    out += [f"S once: {parts['player']['name']}, where the player starts", f"E once: {parts['exit']['name']}, the way out"]
    if "key" in parts:
        out.append(f"K once: {parts['key']['name']}, where the player can reach it before D")
    if "door" in parts:
        out.append(f"D once: {parts['door']['name']}, on a square the player has to pass to get from S to E")
    if "hazard" in parts:
        out.append(f"H one to three times: {parts['hazard']['name']}, never on a square the player has to pass")
    if "coin" in parts:
        out.append(f"C one to three times: {parts['coin']['name']}, where the player can reach it")
    out.append(f"# as often as you like: {parts['wall']['name']}, to make the way longer")
    return "\n".join(out) + "\n"


# ---- the level, one thing per room: a script draws the board and lists the squares, a room points at one square

def wall_board(size: object) -> str:
    """out/board-00.txt: an empty level of the stated size with one wall down the middle column. One square of that
    wall is opened by the first placing room (it becomes the locked door, or a plain opening), so the way from the
    start side to the exit side always leads through it. Made from the size alone, so the placing rooms can start
    as soon as the optional parts are known."""
    cols, rows = _size(size)
    mid = cols // 2
    inner = "#" + "." * (cols - 2) + "#"
    return "\n".join(["#" * cols] + [inner[:mid] + "#" + inner[mid + 1:]] * (rows - 2) + ["#" * cols]) + "\n"


def parts_in_game(options: object) -> set:
    """The parts the collected options switch on, by the same rule the parts list is made with."""
    known = {label: keys for label, keys, _ in OPTIONS}
    picked = options.get("lines") if isinstance(options, dict) else None
    if not isinstance(picked, list) or not picked or any(not isinstance(label, str) or label not in known for label in picked):
        raise ValueError("out/options.json does not say which optional parts are in the game")
    return set(ALWAYS) | {key for label in picked for key in known[label]}


def _square_label(r: int, c: int) -> str:
    return f"{chr(65 + c)}{r + 1}"


def _in_game(number: int, have: set) -> bool:
    thing = PUTS[number - 1][0]
    return thing in ("gap", "start", "exit", "wall") or thing in have


def _reachable(grid: list) -> set:
    first = _start(grid)
    return {(r, c) for r, c, _key in _walk(grid, first)} if first else set()


def _still_good(grid: list) -> bool:
    """With this square changed: the exit, the key and every coin can still be reached, and no position is a dead end."""
    if _start(grid) is None or solve(grid) is None:
        return False
    reach = _reachable(grid)
    if any(cell in "KC" and (r, c) not in reach for r, row in enumerate(grid) for c, cell in enumerate(row)):
        return False
    return softlocks(grid) == 0


def put_candidates(grid: list, number: int) -> list:
    """The squares thing `number` may go on, given the board so far. Any of them keeps the level winnable, so the
    room's choice is about the look of the level and a wrong square cannot be picked: the lock only lets these through."""
    thing, symbol = PUTS[number - 1]
    rows, cols, mid = len(grid), len(grid[0]), len(grid[0]) // 2
    inside = [(r, c) for r in range(1, rows - 1) for c in range(1, cols - 1)]
    floor = [pos for pos in inside if grid[pos[0]][pos[1]] == "."]
    if thing == "gap":
        return [(r, mid) for r in range(1, rows - 1) if grid[r][mid] == "#"]
    if thing == "start":
        return [pos for pos in floor if pos[1] < mid]
    first = _start(grid)
    # playtest: the rooms lean to the first square listed. So the list is in a useful order: farthest from the
    # start first (a far exit, a far key, hazards and pickups away from the first step).
    far_first = lambda squares: sorted(squares, key=lambda pos: (-(abs(pos[0] - first[0]) + abs(pos[1] - first[1])), pos)) if first else squares
    put = lambda r, c: [row if index != r else row[:c] + symbol + row[c + 1:] for index, row in enumerate(grid)]
    if thing == "key":
        left = [pos for pos in floor if pos[1] < mid]
        roomy = [pos for pos in left if _free_before_key(put(*pos)) > 1]   # a key the player can walk past
        return far_first(roomy or left)
    if thing == "exit":
        return far_first([pos for pos in floor if pos[1] > mid])
    if thing == "coin":
        reach = _reachable(grid)
        return far_first([pos for pos in floor if pos in reach])
    roomy = _free_before_key(grid) > 1
    out = []
    for r, c in floor:   # hazard, one more piece of wall
        trial = put(r, c)
        if _still_good(trial) and (not roomy or _free_before_key(trial) > 1):
            out.append((r, c))
    return far_first(out) if thing == "hazard" else out


def _free_before_key(grid: list) -> int:
    """How many squares the player can stand on before picking up the key (the start among them). 1 means the only
    safe first move is onto the key: it cannot be missed and there is nothing to find."""
    first = _start(grid)
    return len({(r, c) for r, c, _key in _walk(grid, first, shut="K")}) if first else 0


def placements(board: str, options: object, answers: list) -> tuple[list, list, list]:
    """Plays the placing rooms' answers onto the board, in order. Returns (grid, log, candidates of the NEXT thing
    as [(label, row, column)] or None when it is not in this game). A required thing whose room gave no usable
    square is placed by the script on the first allowed square, and the log says so."""
    have = parts_in_game(options)
    grid = [line for line in _norm(board).split("\n") if line]
    log = []
    for number in range(1, len(answers) + 2):
        thing, symbol = PUTS[number - 1] if number <= len(PUTS) else (None, None)
        if thing is None:
            return grid, log, None
        allowed = put_candidates(grid, number) if _in_game(number, have) else None
        if number == len(answers) + 1:
            return grid, log, allowed
        entry = {"slot": number, "thing": thing}
        log.append(entry)
        if allowed is None:
            entry["result"] = "not in this game"
            continue
        if not allowed:
            entry["result"] = "no room"
            continue
        answer = answers[number - 1]
        put = _said(answer, "put", ("yes", "no", "not-in-this-game", "no-room"))
        squares = answer.get("square") if isinstance(answer, dict) else None
        squares = [squares] if isinstance(squares, str) else squares if isinstance(squares, list) else []
        by_label = {_square_label(r, c): (r, c) for r, c in allowed}
        chosen = next((label for label in squares if isinstance(label, str) and label in by_label), None) if put == "yes" else None
        if chosen:
            entry["result"] = "placed by the room"
            entry["squares_pointed_at"] = len(squares)
        elif number in PUT_REQUIRED:
            chosen, entry["result"] = _square_label(*allowed[0]), "placed by script: the room gave no usable square"
        else:
            entry["result"] = "none placed: the room said no" if put == "no" else "none placed: the room gave no usable square"
            continue
        r, c = by_label[chosen]
        entry["square"] = chosen
        if thing == "gap" and "door" not in have:
            symbol = "."
        grid[r] = grid[r][:c] + symbol + grid[r][c + 1:]
    return grid, log, None


_PUT_TEXT = {
    "gap": ("the locked door (D), in the wall that runs down the middle", "The player starts left of that wall and must come through this door."),
    "start": ("the square where the player starts (S)", "It is on the left of the wall."),
    "exit": ("the way out (E)", "It is on the right of the wall."),
    "key": ("the key (K)", "The player picks it up before the door."),
    "hazard": ("a thing that ends the try when stepped on (H)", "Every square on the list still leaves a way through."),
    "coin": ("a thing that is picked up for points (C)", "Every square on the list can be reached."),
    "wall": ("one more piece of wall (#)", "Every square on the list still leaves a way through."),
}
_OPENING = ("an opening in the wall that runs down the middle", "The player starts left of that wall and must come through this opening.")


def put_kit(board: str, options: object, answers_before: list, number: int) -> str:
    """The kit of one placing room: the board so far, ONE thing to place, and the squares it may go on, each on a
    labelled line (the lock lets only these labels through). EMPTY-SLOT and the answer when the thing is not in
    this game or there is no square left for it."""
    if len(answers_before) != number - 1:
        raise ValueError("a placing kit needs the answers of every room before it")
    grid, _log, allowed = placements(board, options, answers_before)
    if allowed is None:
        return EMPTY_SLOT + '\n{"put": "not-in-this-game"}\n'
    if not allowed:
        return EMPTY_SLOT + '\n{"put": "no-room"}\n'
    thing = PUTS[number - 1][0]
    have = parts_in_game(options)
    what, hint = _OPENING if thing == "gap" and "door" not in have else _PUT_TEXT[thing]
    cols = len(grid[0])
    out = [f"Board so far. Columns A to {chr(64 + cols)} from the left, rows 1 to {len(grid)} from the top.",
           "   " + "".join(chr(65 + c) for c in range(cols))]
    out += [f"{r + 1:>2} {row}" for r, row in enumerate(grid)]
    out += ["Signs: # wall, . floor, S start, E way out, K key, D locked door, H ends the try, C picked up for points.",
            "", f"To place: {what}.", hint, "It may go on one of these squares:"]
    out += [f"{_square_label(r, c)}: column {chr(65 + c)}, row {r + 1}" for r, c in allowed]
    return "\n".join(out) + "\n"


def draw(board: str, options: object, answers: list) -> str:
    """out/level.txt: the board with every answer of the placing rooms played onto it. No model typed a row."""
    return "\n".join(placements(board, options, answers)[0]) + "\n"


def placed(board: str, options: object, answers: list) -> dict:
    """What each placing room did, and the counts: asked, placed by the room, placed by script, said no, empty."""
    grid, log, _next = placements(board, options, answers)
    count = lambda start: sum(1 for entry in log if entry["result"].startswith(start))
    empty = count("not in this game") + count("no room")
    return {"placements": log,
            "counts": {"slots": len(PUTS), "asked": len(log) - empty, "placed_by_the_room": count("placed by the room"),
                       "placed_by_script": count("placed by script"), "said_no": count("none placed: the room said no"),
                       "no_usable_square": count("none placed: the room gave"), "empty": empty,
                       "not_in_this_game": count("not in this game"), "no_room": count("no room")},
            "placed_by_script": [entry["thing"] for entry in log if entry["result"].startswith("placed by script")],
            "no_room_for": [entry["thing"] for entry in log if entry["result"] == "no room"],
            "level_sha256": _sha("\n".join(grid) + "\n")}


def _tidy(drawn: str, parts_text: str, size: object) -> tuple[list[str], dict]:
    cols, rows = _size(size)
    allowed = {row["symbol"] for row in read_parts(parts_text)}
    raw = ["".join(line.split()) for line in _norm(drawn).split("\n")]
    raw = [line for line in raw if line and not line.startswith("`")]
    grid, seen = [], set()
    report = {"rows_drawn": len(raw), "rows_left_out": max(0, len(raw) - rows), "rows_added": max(0, rows - len(raw)), "rows_padded": 0,
              "rows_cut": 0, "symbols_made_floor": 0, "second_start_or_exit_made_floor": 0, "cut_off": ""}
    lost = []
    for line in raw[:rows]:
        cells = []
        for symbol in line[:cols]:
            if symbol not in allowed:
                symbol, report["symbols_made_floor"] = ".", report["symbols_made_floor"] + 1
            elif symbol in "SE" and symbol in seen:
                symbol, report["second_start_or_exit_made_floor"] = ".", report["second_start_or_exit_made_floor"] + 1
            if symbol in "SE":
                seen.add(symbol)
            cells.append(symbol)
        report["rows_padded"] += len(line) < cols
        report["rows_cut"] += len(line) > cols
        lost += [symbol for symbol in line[cols:] if symbol != "#"]
        grid.append("".join(cells).ljust(cols, "#"))
    lost += [symbol for line in raw[rows:] for symbol in line if symbol != "#"]
    report["cut_off"] = "".join(sorted(lost))
    while len(grid) < rows:
        grid.append("#" * cols)
    return grid, report


def tidy(drawn: str, parts_text: str, size: object) -> str:
    """Repairs what a script can safely repair: spaces inside a row, a symbol that is not a part of this game
    (becomes floor), a row that is too short (walls are added) or too long (cut), too few rows (rows of wall are
    added) or too many (left out), a second start or exit (becomes floor). Cutting can take away a start, an exit
    or a way through; the quest's gate says what was cut off and shuts when the level no longer holds."""
    return "\n".join(_tidy(drawn, parts_text, size)[0]) + "\n"


def _grid(text: str) -> list[str]:
    return [line for line in _norm(text).split("\n") if line]


def _walk(grid: list[str], first: tuple, shut: str = "") -> dict:
    """Every state (row, column, key held) that can be reached from `first`, breadth first. A wall stops; a door
    stops until the key is picked up; a hazard is never stepped on; the level ends at the exit."""
    came = {first: None}
    queue = deque([first])
    while queue:
        state = queue.popleft()
        r, c, key = state
        if grid[r][c] == "E":
            continue
        for letter, (dr, dc) in MOVES.items():
            nr, nc = r + dr, c + dc
            if not (0 <= nr < len(grid) and 0 <= nc < len(grid[nr])):
                continue
            cell = grid[nr][nc]
            if cell in "#H" or cell in shut or (cell == "D" and not key):
                continue
            nxt = (nr, nc, key or cell == "K")
            if nxt not in came:
                came[nxt] = (state, letter)
                queue.append(nxt)
    return came


def _start(grid: list[str]) -> tuple | None:
    start = [(r, c) for r, row in enumerate(grid) for c, cell in enumerate(row) if cell == "S"]
    return (start[0][0], start[0][1], False) if len(start) == 1 else None


def solve(grid: list[str], shut: str = "") -> str | None:
    """The shortest way from S to E as letters (U, D, L, R), or None. `shut` names symbols that always stop."""
    first = _start(grid)
    if first is None:
        return None
    came = _walk(grid, first, shut)
    state = next((s for s in came if grid[s[0]][s[1]] == "E"), None)
    if state is None:
        return None
    moves = []
    while came[state] is not None:
        state, letter = came[state]
        moves.append(letter)
    return "".join(reversed(moves))


def softlocks(grid: list[str]) -> int:
    """Positions the player can get into (without losing) from which the exit can no longer be reached."""
    first = _start(grid)
    if first is None:
        return 0
    reached = _walk(grid, first)
    # the same count as "walk again from every position", done once: walk the steps backwards from the exit
    before: dict = {}
    for state in reached:
        r, c, key = state
        if grid[r][c] == "E":
            continue
        for dr, dc in MOVES.values():
            nr, nc = r + dr, c + dc
            if not (0 <= nr < len(grid) and 0 <= nc < len(grid[nr])):
                continue
            cell = grid[nr][nc]
            if cell in "#H" or (cell == "D" and not key):
                continue
            before.setdefault((nr, nc, key or cell == "K"), []).append(state)
    can = {state for state in reached if grid[state[0]][state[1]] == "E"}
    queue = deque(can)
    while queue:
        for state in before.get(queue.popleft(), ()):
            if state not in can:
                can.add(state)
                queue.append(state)
    return sum(1 for state in reached if state not in can)


def cells_changed(drawn: str, grid: list[str]) -> int:
    """How many squares of the checked level are not what the room drew there, plus what the room drew outside it."""
    raw = ["".join(line.split()) for line in _norm(drawn).split("\n")]
    raw = [line for line in raw if line and not line.startswith("`")]
    changed = 0
    for r, row in enumerate(grid):
        for c, cell in enumerate(row):
            if r >= len(raw) or c >= len(raw[r]) or raw[r][c] != cell:
                changed += 1
    changed += sum(max(0, len(line) - len(grid[r])) if r < len(grid) else len(line) for r, line in enumerate(raw))
    return changed


def count(grid_text: str, parts_text: str) -> dict:
    """How many squares each part has. The total is the sum of the rows, and a lock recomputes it."""
    grid = _grid(grid_text)
    parts = read_parts(parts_text)
    flat = "".join(grid)
    squares = [{"symbol": row["symbol"], "part": row["part"], "name": row["name"], "count": flat.count(row["symbol"])} for row in parts]
    known = {row["symbol"] for row in parts}
    for symbol in sorted(set(flat) - known):
        squares.append({"symbol": symbol, "part": "not in the parts list", "name": "", "count": flat.count(symbol)})
    return {"squares": squares, "total_squares": len(flat), "rows": len(grid),
            "hazards": flat.count("H") if "H" in known else 0, "coins": flat.count("C") if "C" in known else 0,
            "grid_sha256": _sha("\n".join(grid) + "\n")}


def level_gate(grid_text: str, drawn: str, parts_text: str, size: object, counts: object, placement: object = None, parts_quoted: object = None) -> dict:
    """The Build quest's gate. `wrong` shuts the gate: the level cannot be used. `findings` do not shut it: the
    level can be won, but it does not do something that was asked, and the receipt will say it is not ready."""
    cols, rows = _size(size)
    parts = read_parts(parts_text)
    allowed = {row["symbol"]: row["part"] for row in parts}
    grid = _grid(grid_text)
    used = {cell for row in grid for cell in row}
    wrong, findings = [], []
    size_ok = len(grid) == rows and all(len(row) == cols for row in grid)
    if not size_ok:
        wrong.append(f"the level is not {cols} columns by {rows} rows")
    undefined = sorted(used - set(allowed))
    if undefined:
        wrong.append("the level uses symbols that are not in the parts list: " + " ".join(undefined))
    starts, exits = sum(row.count("S") for row in grid), sum(row.count("E") for row in grid)
    made, report = _tidy(drawn, parts_text, size)
    cut = report["cut_off"]
    if starts != 1:
        wrong.append(f"the level has {starts} starts; it needs exactly one" + ("; cutting the drawing to size took the start away" if "S" in cut else ""))
    if exits != 1:
        wrong.append(f"the level has {exits} exits; it needs exactly one" + ("; cutting the drawing to size took the exit away" if "E" in cut else ""))
    if made != grid:
        wrong.append("the level is not what the tidy script makes of the drawing")
    mine = count(grid_text, parts_text)
    if not isinstance(counts, dict) or {key: counts.get(key) for key in mine} != mine:
        wrong.append("the count sheet is not a count of this level")
    changed = cells_changed(drawn, grid) if size_ok else -1
    if size_ok and changed * 4 > cols * rows:
        wrong.append(f"the script had to change {changed} of {cols * rows} squares; the drawing was not a level of the stated size")
    placing = {}
    if placement is not None or parts_quoted is not None:   # round 4: the placing rooms' record and the read-back of the names
        if not isinstance(placement, dict) or not isinstance(placement.get("counts"), dict) or placement.get("level_sha256") != _sha(_norm(drawn)):
            wrong.append("the record of the placing rooms is missing or is not about this drawing")
        else:
            placing = {"placement": placement["counts"], "placed_by_script": placement.get("placed_by_script") or [],
                       "no_room_for": placement.get("no_room_for") or []}
        picks = parts_quoted.get("picks") if isinstance(parts_quoted, dict) else None
        if not isinstance(picks, list) or any(not isinstance(pick, dict) or str(pick.get("id", "")).startswith("NOT-IN-STORE") for pick in picks):
            wrong.append("the read-back of the names in the parts list is missing or holds a name that is in no store")
        else:
            placing["names_read_back"] = len(picks)
    searchable = size_ok and starts == 1 and exits == 1 and not undefined
    moves = solve(grid) if searchable else None
    if not wrong and moves is None:
        wrong.append("no way from the start to the exit under the rules")
    not_placed = [row["part"] for row in parts if row["symbol"] not in used]
    door_needed = key_reachable = coins_out = edge_open = stuck = before_key = None
    if searchable and moves is not None:
        reached = _walk(grid, _start(grid))
        for part in not_placed:
            if part not in ("wall", "floor"):
                findings.append(f"the {part} was chosen but is not in the level")
        if "D" in used:
            door_needed = solve(grid, shut="D") is None
            if not door_needed:
                findings.append("the exit can be reached without opening the door, so the key is never needed")
        if "K" in used:
            key_reachable = any(grid[r][c] == "K" for r, c, _ in reached)
            if not key_reachable:
                findings.append("the key cannot be reached")
        if "C" in used:
            coins_out = sum(row.count("C") for row in grid) - len({(r, c) for r, c, _ in reached if grid[r][c] == "C"})
            if coins_out:
                findings.append(f"{coins_out} coins cannot be reached")
        edge = [grid[r][c] for r in range(rows) for c in range(cols) if r in (0, rows - 1) or c in (0, cols - 1)]
        edge_open = sum(1 for cell in edge if cell != "#")
        if edge_open:
            findings.append(f"{edge_open} squares on the edge are not walls")
        stuck = softlocks(grid)
        before_key = _free_before_key(grid)
        if stuck:
            findings.append(f"{stuck} positions can be reached from which the exit cannot")
    return {"ok": not wrong, "wrong": wrong, "findings": findings, "cols": cols, "rows": rows, "size_ok": size_ok, "starts": starts, "exits": exits,
            "symbols_not_in_parts": undefined, "parts_not_placed": not_placed,
            "squares_changed_by_tidy": changed, "repairs": report, "exit_reachable": moves is not None,
            "moves_to_win": len(moves) if moves is not None else None, "winning_moves": moves,
            "door_must_be_opened": door_needed, "key_reachable": key_reachable, "coins_out_of_reach": coins_out,
            "edge_squares_not_walls": edge_open, "softlock_count": stuck, "hazards": mine["hazards"], "coins": mine["coins"],
            "total_squares": mine["total_squares"], "squares_reachable_before_the_key": before_key,
            "key_cannot_be_missed": bool("K" in used and before_key == 1),
            "grid_sha256": mine["grid_sha256"], **placing}


# ---------------------------------------------------------------- quest 4: page

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="A small grid game design: its rules and one level.">
<title>Grid game design</title>
<style>
body { font-family: sans-serif; max-width: 40rem; margin: 1rem auto; padding: 0 1rem; }
pre { font-size: 1.5rem; line-height: 1.1; letter-spacing: 0.3rem; }
button { font-size: 1.2rem; min-width: 3rem; min-height: 3rem; }
</style>
</head>
<body>
<h1>Grid game design</h1>
<p>__PROOF__ This page was made from a fixed template. Nobody has played it and nothing was published.</p>
<h2>Rules</h2>
<ul>
__RULES__
</ul>
<h2>Level</h2>
<pre id="board" aria-live="polite"></pre>
<p id="status"></p>
<p>
<button type="button" data-move="U">Up</button>
<button type="button" data-move="L">Left</button>
<button type="button" data-move="D">Down</button>
<button type="button" data-move="R">Right</button>
<button type="button" id="again">Start again</button>
</p>
<script id="level-data" type="application/json">__DATA__</script>
<script>
/*LOGIC*/
var STEP = {U: [-1, 0], D: [1, 0], L: [0, -1], R: [0, 1]};
function begin(rows) {
  var s = {grid: rows.map(function (row) { return row.split(''); }), r: 0, c: 0, key: false, score: 0, over: ''};
  s.grid.forEach(function (row, r) { row.forEach(function (cell, c) { if (cell === 'S') { s.r = r; s.c = c; row[c] = '.'; } }); });
  return s;
}
function step(s, move) {
  if (s.over || !STEP[move]) { return s; }
  var r = s.r + STEP[move][0], c = s.c + STEP[move][1];
  if (r < 0 || r >= s.grid.length || c < 0 || c >= s.grid[r].length) { return s; }
  var cell = s.grid[r][c];
  if (cell === '#' || (cell === 'D' && !s.key)) { return s; }
  s.r = r; s.c = c;
  if (cell === 'K') { s.key = true; s.grid[r][c] = '.'; }
  if (cell === 'C') { s.score += 1; s.grid[r][c] = '.'; }
  if (cell === 'H') { s.over = 'lost'; }
  if (cell === 'E') { s.over = 'won'; }
  return s;
}
/*END LOGIC*/
if (typeof document !== 'undefined') {
  var data = JSON.parse(document.getElementById('level-data').textContent);
  var state = begin(data.grid);
  var show = function () {
    document.getElementById('board').textContent = state.grid.map(function (row, r) {
      return row.map(function (cell, c) { return r === state.r && c === state.c ? '@' : cell; }).join('');
    }).join('\\n');
    document.getElementById('status').textContent = (state.over ? 'You ' + state.over + '. ' : '') + 'Score ' + state.score + (state.key ? '. Key held.' : '.');
  };
  var go = function (move) { state = step(state, move); show(); };
  Array.prototype.forEach.call(document.querySelectorAll('button[data-move]'), function (button) {
    button.addEventListener('click', function () { go(button.getAttribute('data-move')); });
  });
  document.getElementById('again').addEventListener('click', function () { state = begin(data.grid); show(); });
  document.addEventListener('keydown', function (event) {
    var move = {ArrowUp: 'U', ArrowDown: 'D', ArrowLeft: 'L', ArrowRight: 'R'}[event.key];
    if (move) { event.preventDefault(); go(move); }
  });
  show();
}
</script>
</body>
</html>
"""
_SCRIPT_BLOCK = re.compile(r"<script>(.*?)</script>", re.S)
_PROOF = re.compile(r"A script searched this level and found a way to win in (\d+) moves\.")
_CONTROLS = ('id="board"', 'id="status"', 'id="again"', 'id="level-data"', 'data-move="U"', 'data-move="D"', 'data-move="L"', 'data-move="R"')
LINT_RULES = ("html_doctype", "css_no_important", "html_viewport_meta", "html_lang", "html_meta_description", "html_title", "html_duplicate_id", "html_img_alt",
              "html_inline_styles", "html_heading_hierarchy", "html_one_h1", "nothing_from_outside", "no_randomness_or_network",
              "page_has_its_controls", "logic_is_the_template", "level_is_the_checked_level", "proof_is_the_gates", "states_are_the_pages",
              "names_are_read_back")


def page(parts_text: str, grid_text: str, level_check: object) -> str:
    """One self-contained page from a fixed template: the rules, the level, and buttons to move. No model wrote any
    of it. Made only from the very level that cleared the Build gate."""
    _cleared(level_check, "the level gate")
    parts, grid = read_parts(parts_text), _grid(grid_text)
    if level_check.get("grid_sha256") != _sha("\n".join(grid) + "\n") or type(level_check.get("moves_to_win")) is not int:
        raise ValueError("the level gate's file is not about this level; no page is made from it")
    # a name is letters, spaces, ' and - only, so it stands in the page byte for byte (quote=False keeps the apostrophe)
    items = "\n".join(f"<li><code>{html.escape(row['symbol'])}</code> {html.escape(row['name'], quote=False)}: {html.escape(row['does'])}</li>" for row in parts)
    items += "\n<li><code>@</code> is where the player is now.</li>"
    data = json.dumps({"grid": grid, "names": {row["symbol"]: row["name"] for row in parts}}).replace("</", "<\\/")
    proof = f"A script searched this level and found a way to win in {level_check['moves_to_win']} moves."
    return _PAGE.replace("__PROOF__", proof).replace("__RULES__", items).replace("__DATA__", data)


def parts_quoted(parts_text: str, rules_text: str, frame_text: str, store: object) -> dict:
    """out/parts.csv, out/rules.md and out/frame.txt read back: every name they show. A name is a stored piece
    (words of the pitch, held byte for byte by the lock) or the part's plain name (counted apart, not a quote)."""
    reader = _Reader(store)
    for row in read_parts(parts_text):
        reader.read_name(row["part"], row["name"])
    for match in re.finditer(r"(?m)^(\S) = (.+) \(([a-z]+)\): ", rules_text):
        reader.read_name(match.group(3), match.group(2))
    for match in re.finditer(r"(?m)^([SEKDHC#]) [^:\n]*: ([^,\n]+), ", frame_text):
        reader.read_name(PART_OF_SYMBOL[match.group(1)], match.group(2))
    return reader.report("out/parts.csv, out/rules.md, out/frame.txt")


_PAGE_ITEM = re.compile(r"<li><code>([^<]+)</code> ([^<:]*): [^<]*</li>")


def page_quoted(page_text: str, store: object) -> dict:
    """out/game.html read back: the name on each rule line and each name in the page's data."""
    reader = _Reader(store)
    for symbol, name in _PAGE_ITEM.findall(page_text):
        symbol = html.unescape(symbol)
        if symbol in PART_OF_SYMBOL:
            reader.read_name(PART_OF_SYMBOL[symbol], name)
    embedded = re.search(r'<script id="level-data" type="application/json">(.*?)</script>', page_text, flags=re.S)
    try:
        in_data = json.loads(embedded.group(1)).get("names") if embedded else None
    except (ValueError, AttributeError):
        in_data = None
    for symbol, name in (in_data.items() if isinstance(in_data, dict) else ()):
        if symbol in PART_OF_SYMBOL and isinstance(name, str):
            reader.read_name(PART_OF_SYMBOL[symbol], name)
    return reader.report("out/game.html", names_in_data=len(in_data) if isinstance(in_data, dict) else 0)


def _quotes_sound(report: object, read: str = None) -> bool:
    """A read-back file a later script can rely on: it has its picks and none of them is marked as in no store."""
    picks = report.get("picks") if isinstance(report, dict) else None
    return (isinstance(picks, list) and (read is None or report.get("read") == read)
            and all(isinstance(pick, dict) and not str(pick.get("id", "")).startswith("NOT-IN-STORE") for pick in picks))


def lint_page(page_text: str, grid_text: str, level_check: object, machine: object, quoted: object = None) -> dict:
    """The Page quest's gate. The structure rules are those of the old pack's lint_web_ui that apply to one file;
    the others are this pack's own: nothing is loaded from outside, nothing random and no network call, the page
    has its board and buttons, its game logic is the template's untouched, and the level and the proof in the
    page are the level and the number of moves the Build gate cleared."""
    findings = []
    check = level_check if isinstance(level_check, dict) else {}

    def find(rule: str, detail: str) -> None:
        findings.append({"rule": rule, "detail": detail})

    if not page_text.lstrip().lower().startswith("<!doctype html"):
        find("html_doctype", "the page does not start with <!DOCTYPE html>")
    important = len(re.findall(r"!\s*important\b", page_text, flags=re.I))
    if important:
        find("css_no_important", f"{important} !important")
    if not re.search(r'<meta[^>]+name=["\']viewport["\']', page_text, flags=re.I):
        find("html_viewport_meta", "no viewport meta")
    if not re.search(r"<html[^>]+\blang=", page_text, flags=re.I):
        find("html_lang", "no lang on <html>")
    if not re.search(r'<meta[^>]+name=["\']description["\'][^>]*content=["\'][^"\']+', page_text, flags=re.I):
        find("html_meta_description", "no meta description")
    if not re.search(r"<title>[^<]+</title>", page_text, flags=re.I):
        find("html_title", "no title")
    ids = re.findall(r'\bid\s*=\s*["\']([^"\']+)["\']', page_text, flags=re.I)
    for ident in sorted({ident for ident in ids if ids.count(ident) > 1}):
        find("html_duplicate_id", f"id={ident} is used more than once")
    for tag in re.findall(r"<img\b[^>]*>", page_text, flags=re.I):
        if not re.search(r"\balt\s*=", tag, flags=re.I):
            find("html_img_alt", "an <img> has no alt")
    inline = len(re.findall(r'\bstyle\s*=\s*["\']', page_text, flags=re.I))
    if inline > 3:
        find("html_inline_styles", f"{inline} inline styles; at most 3")
    previous = 0
    for level in map(int, re.findall(r"<h([1-6])\b", page_text, flags=re.I)):
        if previous and level > previous + 1:
            find("html_heading_hierarchy", f"h{previous} is followed by h{level}")
            break
        previous = level
    if len(re.findall(r"<h1\b", page_text, flags=re.I)) != 1:
        find("html_one_h1", "the page does not have exactly one h1")
    outside = re.findall(r'\b(?:href|src|action|srcset|poster)\s*=\s*["\']?([^"\'\s>]+)', page_text, flags=re.I)
    outside += re.findall(r"@import\b[^;]*|url\s*\([^)]*\)|(?:https?:|wss?:|ftp:)?//[A-Za-z0-9][^\s\"'<>)]*", page_text, flags=re.I)
    if outside:
        find("nothing_from_outside", "the page refers to other files or sites: " + ", ".join(outside[:3]))
    calls = re.findall(r"Math\s*\.\s*random|new\s+Date|Date\s*\.\s*now|\bfetch\s*\(|XMLHttpRequest|WebSocket|\bimport\s*\(|sendBeacon|localStorage|\beval\s*\(",
                       page_text)
    if calls:
        find("no_randomness_or_network", "the page uses: " + ", ".join(sorted(set(calls))[:3]))
    missing = [mark for mark in _CONTROLS if page_text.count(mark) != 1]
    if missing:
        find("page_has_its_controls", "not there exactly once: " + ", ".join(missing))
    scripts = _SCRIPT_BLOCK.findall(page_text)
    if scripts != _SCRIPT_BLOCK.findall(_PAGE) or len(re.findall(r"<script\b", page_text, flags=re.I)) != 2:
        find("logic_is_the_template", "the page's script is not the template's script, or the page has another script")
    embedded = re.search(r'<script id="level-data" type="application/json">(.*?)</script>', page_text, flags=re.S)
    grid = _grid(grid_text)
    try:
        same = embedded is not None and json.loads(embedded.group(1)).get("grid") == grid
    except (ValueError, AttributeError):
        same = False
    if not same or check.get("ok") is not True or check.get("grid_sha256") != _sha("\n".join(grid) + "\n"):
        find("level_is_the_checked_level", "the level in the page is not the level that cleared its gate")
    proof = _PROOF.findall(page_text)
    if len(proof) != 1 or type(check.get("moves_to_win")) is not int or int(proof[0]) != check["moves_to_win"]:
        find("proof_is_the_gates", "the number of moves the page states is not the number the level gate found")
    declared = machine.get("end_states") if isinstance(machine, dict) else None
    in_page = set(re.findall(r"s\.over = '(\w+)'", page_text))
    if not isinstance(declared, list) or "won" not in declared or not set(declared) <= in_page or not in_page <= {"won", "lost"}:
        find("states_are_the_pages", "the declared end states are not the ones the page's logic can set")
    shown = [name for _symbol, name in _PAGE_ITEM.findall(page_text)]
    read_back = [pick["text"] for pick in quoted["picks"]] if _quotes_sound(quoted, "out/game.html") else None
    plain = set(PLAIN.values())
    if read_back is None or any(name not in read_back and name not in plain for name in shown) or any(text not in shown for text in read_back):
        find("names_are_read_back", "the read-back of the page's names is missing, is not about this page, or holds a name that is in no store")
    return {"ok": not findings, "findings": findings, "rules_checked": len(LINT_RULES), "rules": list(LINT_RULES),
            "bytes": len(page_text.encode("utf-8")), "grid_sha256": _sha("\n".join(grid) + "\n")}


# ---------------------------------------------------------------- second look: blind rooms, a script compares

def fits_look(sheet: str, counts: object, level_check: object, page_lint: object = None) -> str:
    """The second look's sheet: every sentence of the pitch on its labelled line beside what is in the level,
    counted by a script. No model room reads it whole: each blind room is handed ONE sentence cut from it."""
    _cleared(level_check, "the level gate")
    if page_lint is not None:
        _cleared(page_lint, "the page gate")
    pairs = _labelled_rows(sheet, "P")
    squares = counts.get("squares") if isinstance(counts, dict) else None
    if not pairs or not isinstance(squares, list) or counts.get("grid_sha256") != level_check.get("grid_sha256"):
        raise ValueError("the count sheet is not a count of the level that cleared its gate")
    does = {key: text.split(";")[0] for key, _, _, text in PARTS}
    out = ["Pitch:"] + [f"{label}: {text}" for label, text in pairs] + ["", "In the level:"]
    for row in squares:
        if row.get("part") in does and row.get("count"):
            out.append(f"- {row['name']} ({row['part']}: {does[row['part']]}): {row['count']} " + ("square" if row["count"] == 1 else "squares"))
    absent = [row["name"] for row in squares if row.get("part") in does and not row.get("count")]
    out.append("Chosen for this game but not in the level: " + (", ".join(absent) if absent else "nothing") + ".")
    return "\n".join(out) + "\n"


def names_look(menu_text: str, parts_text: str, plan_check: object, page_lint: object = None) -> str:
    """The pitch as context and the names on labelled lines. Each blind name room is handed ONE name cut from it."""
    _cleared(plan_check, "the plan gate")
    if page_lint is not None:
        _cleared(page_lint, "the page gate")
    lines = menu_pitch(menu_text)
    if not lines:
        raise ValueError("the menu holds no pitch lines")
    does = {key: text.split(";")[0] for key, _, _, text in PARTS}
    out = ["Pitch:"] + ["> " + line for line in lines] + ["", "Names:"]
    out += [f"N{number}: the {row['part']} ({does[row['part']]}) is called \"{row['name']}\"" for number, row in enumerate(read_parts(parts_text), 1)]
    return "\n".join(out) + "\n"


_LOOK_NAME = re.compile(r'(?m)^N\d: the ([a-z]+) \(.+\) is called "(.+)"$')
_LOOK_HELD = re.compile(r"(?m)^- (.+) \(([a-z]+): [^)\n]*\): \d+ squares?$")


def looks_quoted(fits_text: str, names_text: str, store: object) -> dict:
    """The two sheets of the second look read back: every sentence, every pitch line and every name they show."""
    reader = _Reader(store)
    for label, text in _labelled_rows(fits_text, "P"):
        reader.read(text, (label,))
    for name, part in _LOOK_HELD.findall(fits_text):
        reader.read_name(part, name)
    for number, line in enumerate(_after("> ", names_text), 1):
        reader.read(line, (f"L{number}",))
    for part, name in _LOOK_NAME.findall(names_text):
        reader.read_name(part, name)
    return reader.report("out/fits-look.md, out/names-look.md")


def fit_slot(store: object, pitch_check: object, number: int) -> str:
    """One blind slot: ONE sentence of the pitch, pasted from the store by id. The room is not shown the level: it
    says what the sentence tells of, and a script compares that with the level. Cut from the store (not from the
    second look's sheet), so these rooms need nothing of the level and can run beside the placing rooms."""
    return piece_slot(store, pitch_check, number, FIT_EMPTY)


def plan_reading(options: object, tell_wall: object, tell_exit: object, counts: object, page_lint: object) -> dict:
    """What the Plan quest's yes/no rooms said each sentence tells of, in the second look's labels: lock, hurts,
    pickup (the three optional parts), blocks (the wall) and exit (the way out). The floor and the player have no
    label in the second look. Every yes a room gave is here, also the yes of a kind that gave no signal.
    Beside it, what the level holds of each part (`held`), from the count sheet of the level whose page cleared its
    gate: the two things the blind labels are compared with, in one file."""
    _cleared(page_lint, "the page gate")
    squares = counts.get("squares") if isinstance(counts, dict) else None
    if not isinstance(squares, list) or counts.get("grid_sha256") != page_lint.get("grid_sha256"):
        raise ValueError("the count sheet is not a count of the level whose page cleared its gate")
    by_sentence: dict = {}
    if not isinstance(options, dict) or not isinstance(options.get("answers"), dict):
        raise ValueError("out/options.json was not read")
    because = options.get("because") if isinstance(options.get("because"), dict) else {}
    for option, lines in because.items():
        for label in lines if isinstance(lines, list) else []:
            by_sentence.setdefault(label, []).append(FIT_OF_OPTION.get(option))
    for name, answer in (("blocks", tell_wall), ("exit", tell_exit)):
        lines = answer.get("said_yes") if isinstance(answer, dict) else None
        if not isinstance(lines, list):
            raise ValueError("the collected answers about the wall or the way out were not read")
        for label in lines:
            by_sentence.setdefault(label, []).append(name)
    return {"by_sentence": {label: sorted(set(found)) for label, found in by_sentence.items() if isinstance(label, str)},
            "labels_compared": ["blocks", "exit", "hurts", "lock", "pickup"], "not_compared": ["floor", "player"],
            "held": {row.get("part"): row.get("count") or 0 for row in squares if isinstance(row, dict) and isinstance(row.get("part"), str)},
            "grid_sha256": counts.get("grid_sha256")}


def fits_collect(answers: list, reading: object, store: object) -> dict:
    """out/spot-fits.json, the mark the receipt always read. Each blind room gave one label for one sentence; this
    script compares the labels with what the level holds. "no" when a sentence tells of a thing the level does not
    have (a lock, a thing that hurts, a pickup that was not built, or some other thing this level does not make);
    the sentences are pasted from the store by id and a lock holds them to it. It also says where this blind
    reading and the Plan quest's yes/no rooms differ, for the optional parts, the wall and the way out. A mark only: nothing acts on it."""
    rows = _store_rows(store)
    pairs = [(label, rows[label]) for label in _sentence_ids(rows)]
    asked, not_asked = asked_sentences(pairs)
    held = reading.get("held") if isinstance(reading, dict) else None
    if not isinstance(held, dict):
        raise ValueError("out/plan-reading.json was not read")
    said, missing, why = {}, [], {}
    for number, label in enumerate(asked):
        value = _said(answers[number] if number < len(answers) else None, "meets", FIT_LABELS + ("no-sentence",))
        said[label] = "unreadable" if value == "no-sentence" else value
        if value == "other":
            why[label] = "tells of a thing this level does not make"
        elif value in FIT_NEEDS and any(not held.get(part) for part in FIT_NEEDS[value]):
            why[label] = "tells of " + {"lock": "a key or a locked thing", "hurts": "a thing that ends the try", "pickup": "a thing picked up for points"}[value] + ", and the level has none"
        if label in why:
            missing.append(label)
    plan_says = reading.get("by_sentence") if isinstance(reading, dict) and isinstance(reading.get("by_sentence"), dict) else None
    if plan_says is None:
        raise ValueError("out/plan-reading.json was not read")
    # the two readings of one sentence differ when the second look names a thing the plan rooms did not, or the
    # plan rooms said yes to a thing the second look does not name (playtest: three wrong yes answers were hidden)
    differ = []
    for label in asked:
        second, first = said[label], list(plan_says.get(label) or [])
        if second in ("unknown", "unreadable"):
            continue
        if (second in ("blocks", "exit", "lock", "hurts", "pickup") and second not in first) or any(name != second for name in first):
            differ.append({"sentence": label, "plan_rooms": first or ["none of these"], "second_look": second})
    by_label = {name: sum(1 for value in said.values() if value == name) for name in FIT_LABELS + ("unreadable",)}
    out = {"fits": "no" if missing else "yes"}
    if missing:
        out["lines"] = [{"id": label, "text": rows[label]} for label in missing]
    return {**out, "why": why, "said": said, "readings_differ": differ, "not_asked": not_asked,
            "could_not_tell": [label for label in asked if said[label] in ("unknown", "unreadable")],
            "counts": {"slots": PIECE_SLOTS, "asked": len(asked), "by_label": by_label, "empty": PIECE_SLOTS - len(asked),
                       "not_asked": len(not_asked), "missing_in_the_level": len(missing)},
            "blind": True, "acted_on": False}


def _names_in_use(names_text: str, store: object) -> dict:
    """part -> (name, the sentence it was cut from) for every part whose name on the sheet is its stored name."""
    pieces = store.get("pieces") if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError("the store was not read")
    rows = _store_rows(store)
    stored = {piece.get("part"): piece for piece in pieces if isinstance(piece, dict) and str(piece.get("id", "")).startswith("NAME-")}
    out = {}
    for part, name in _LOOK_NAME.findall(names_text):
        piece = stored.get(part)
        if piece and piece.get("text") == name and piece.get("from") in rows:
            out[part] = (name, rows[piece["from"]])
    return out


def name_slot(store: object, number: int) -> str:
    """One blind slot: ONE name and the sentence it was cut from, both from the names store. The room is not told
    which part it names; it says what the thing is, and a script compares. EMPTY-SLOT for a part with no name from
    the pitch. Needs nothing of the level, so these rooms can run beside the placing rooms."""
    pieces = store.get("pieces") if isinstance(store, dict) else None
    if not isinstance(pieces, list) or not 1 <= number <= len(PART_KEYS):
        raise ValueError("the names store was not read")
    rows = _store_rows(store)
    piece = next((piece for piece in pieces if isinstance(piece, dict) and piece.get("id") == f"NAME-{PART_KEYS[number - 1]}"), None)
    if piece is None or piece.get("from") not in rows:
        return EMPTY_SLOT + "\n" + NAME_FIT_EMPTY + "\n"
    return f"Sentence: {rows[piece['from']]}\nWords: {piece['text']}\n"


def name_slots_quoted(slots: list, store: object) -> dict:
    """The eight name slots read back: the sentence and the words each shows."""
    reader = _Reader(store)
    empty = 0
    for number, text in enumerate(slots, 1):
        if text.startswith(EMPTY_SLOT + "\n"):
            empty += 1
            continue
        for sentence in _after("Sentence: ", text)[:1]:
            reader.read(sentence)
        for words in _after("Words: ", text)[:1]:
            reader.read(words, (f"NAME-{PART_KEYS[number - 1]}",))
    return reader.report("out/name-slot-*.md", empty_slots=empty)


def names_fit_collect(answers: list, names_text: str, store: object) -> dict:
    """out/spot-names.json, the mark the receipt always read. Each blind room said what the thing behind one name
    does; this script compares that with the part the name was given to. "no" when one differs; those names are
    pasted from the store by id and a lock holds them to it. A mark only."""
    use = _names_in_use(names_text, store)
    said, differ, unsure, not_in_use = {}, [], [], []
    for part, answer in zip(PART_KEYS, answers):
        if part not in use:
            # asked (the slot is cut before the parts list exists) but the name is not on the page: a script
            # replaced it by the plain name, or the part is not in the game. Said, and not compared.
            if _said(answer, "does", tuple(NAME_FIT_OF_PART.values()) + ("unknown", "no-name")) != "no-name":
                not_in_use.append(part)
            continue
        value = _said(answer, "does", tuple(NAME_FIT_OF_PART.values()) + ("unknown", "no-name"))
        said[part] = "unreadable" if value == "no-name" else value
        if said[part] in ("unknown", "unreadable"):
            unsure.append(part)
        elif said[part] != NAME_FIT_OF_PART[part]:
            differ.append(part)
    out = {"themed": "no" if differ else "yes"}
    if differ:
        out["lines"] = [{"id": f"NAME-{part}", "text": use[part][0]} for part in differ]
    return {**out, "said": said, "expected": {part: NAME_FIT_OF_PART[part] for part in said}, "differ": differ, "could_not_tell": unsure,
            "counts": {"slots": len(PART_KEYS), "asked": len(said), "agree": len(said) - len(differ) - len(unsure), "differ": len(differ),
                       "unknown": len(unsure), "empty": len(PART_KEYS) - len(said) - len(not_in_use),
                       "asked_but_the_name_is_not_in_use": len(not_in_use)},
            "asked_but_the_name_is_not_in_use": not_in_use, "blind": True, "acted_on": False}


# ---------------------------------------------------------------- the level's gate

QUOTED_FILES = ("pieces-quoted", "slots-quoted", "kits-quoted", "name-kits-quoted", "names-quoted", "parts-quoted", "page-quoted",
                "looks-quoted", "fit-slots-quoted", "name-slots-quoted")


def quotes_gate(files: dict, spot_fits: object, spot_names: object) -> dict:
    """Counts the quotes that were read back. Each of those files passed its own fingerprint lock before this room
    could read it; this room adds them up for the receipt, says so when a file is missing or holds a quote that is
    in no store, and counts what was shown without being a quote (a plain name, a line cut for length)."""
    wrong, counts, aside = [], {}, {}
    for name in QUOTED_FILES:
        report = files.get(name)
        if not _quotes_sound(report):
            wrong.append(f"out/{name}.json is missing or holds a quote that is in no store")
            continue
        counts[name] = len(report["picks"])
        for why, number in (report.get("not_quotes") or {}).items():
            aside[why] = aside.get(why, 0) + (number if type(number) is int else 0)
    marks = {}
    for name, mark in (("spot-fits", spot_fits), ("spot-names", spot_names)):
        lines = mark.get("lines", []) if isinstance(mark, dict) else None
        if not isinstance(lines, list):
            wrong.append(f"out/{name}.json was not read")
        else:
            marks[name] = len(lines)
    return {"ok": not wrong, "wrong": wrong, "quotes": counts, "total": sum(counts.values()), "quotes_in_marks": marks,
            "shown_but_not_quotes": aside}


_GATE_FIELDS = {
    "pitch": ("ok", "wrong", "notes", "pitch_sha256", "not_made", "request", "sentences", "asked", "not_asked"),
    "plan": ("ok", "wrong", "fixed_by_script", "parts_in_use", "names_from_pitch", "names_invented", "names_plain", "option_marks",
             "counts", "no_signal", "not_asked", "could_not_tell", "names_how"),
    "level": ("ok", "wrong", "findings", "exit_reachable", "moves_to_win", "parts_not_placed", "squares_changed_by_tidy", "softlock_count", "grid_sha256",
              "placement", "placed_by_script"),
    "page": ("ok", "findings", "rules_checked", "grid_sha256"),
    "quotes": ("ok", "wrong", "quotes", "total", "shown_but_not_quotes"),
}


def _mark(answer: object, key: str) -> dict:
    if not isinstance(answer, dict) or answer.get(key) not in ("yes", "no"):
        return {"answer": "unreadable", "points_at": [], "counts": {}}
    lines = answer.get("lines") if answer[key] == "no" else []
    points = [line.get("id") if isinstance(line, dict) else line for line in lines] if isinstance(lines, list) else []
    return {"answer": answer[key], "points_at": [label for label in points if isinstance(label, str)],
            "counts": answer.get("counts") if isinstance(answer.get("counts"), dict) else {},
            "could_not_tell": answer.get("could_not_tell") if isinstance(answer.get("could_not_tell"), list) else [],
            "readings_differ": answer.get("readings_differ") if isinstance(answer.get("readings_differ"), list) else []}


def receipt(pitch_check: object, plan_check: object, level_check: object, page_lint: object, spot_fits: object, spot_names: object,
            quotes_check: object = None) -> dict:
    """The level's gate. Ready is computed from the quest gates, the quotes gate and what the gates found. No room
    grades itself; nothing is published. The second look is copied onto the receipt and changes nothing on it.

    Failures known: `gates` lists every gate, `counts` every count (asked, yes, no, empty, not asked), `marks` every
    mark of the second look, and `left_out_or_unknown` every thing that was left out, repaired or not told."""
    gates = {"pitch": pitch_check, "plan": plan_check, "level": level_check, "page": page_lint, "quotes": quotes_check}
    gates = {name: value if isinstance(value, dict) else {} for name, value in gates.items()}
    incomplete = [name for name, fields in _GATE_FIELDS.items() if any(field not in gates[name] for field in fields)]
    pitch, plan, level, lint, quotes = gates["pitch"], gates["plan"], gates["level"], gates["page"], gates["quotes"]
    why = [f"the {name} gate's file is missing or lacks its fields" for name in incomplete]
    why += [f"the {name} gate did not clear" for name in gates if name not in incomplete and gates[name].get("ok") is not True]
    if "level" not in incomplete and level.get("exit_reachable") is not True:
        why.append("no way to win was found")
    if "page" not in incomplete and lint.get("findings") != []:
        why.append("the page has findings")
    if not {"level", "page"} & set(incomplete) and level.get("grid_sha256") != lint.get("grid_sha256"):
        why.append("the page's gate and the level's gate are not about the same level")
    findings = [text for text in level.get("findings") or [] if isinstance(text, str)] if isinstance(level.get("findings"), list) else []
    why += findings
    listed = lambda value: [item for item in value if isinstance(item, str)] if isinstance(value, list) else []
    not_asked, no_signal = listed(pitch.get("not_asked")), listed(plan.get("no_signal"))
    if not_asked:
        why.append(f"{len(not_asked)} sentences of the pitch were never asked about: " + ", ".join(not_asked))
    why += [f"the answers about the {kind} gave no signal (every sentence got a yes); they were not used" for kind in no_signal]
    ready = not why
    marks = plan.get("option_marks") if isinstance(plan.get("option_marks"), dict) else {}
    moves = level.get("moves_to_win")
    summary = ("One grid level, " + ("a way to win found in %s moves" % moves if level.get("exit_reachable") is True else "no way to win found")
               + "; one page from the fixed template; " + ("ready." if ready else "not ready: " + "; ".join(why) + "."))
    fits, themed = _mark(spot_fits, "fits"), _mark(spot_names, "themed")
    # everything left out, repaired, or not told, in plain lines (none of it is silent; not all of it blocks "ready")
    known = [f"asked for and not made: {item.get('asked')} ({item.get('this_level')})" for item in pitch.get("not_made") or [] if isinstance(item, dict)]
    known += listed(pitch.get("notes"))
    unsure = plan.get("could_not_tell") if isinstance(plan.get("could_not_tell"), dict) else {}
    known += [f"could not tell whether these sentences tell of the {kind}: " + ", ".join(listed(lines)) for kind, lines in unsure.items()]
    how = plan.get("names_how") if isinstance(plan.get("names_how"), dict) else {}
    known += [f"the {part} has no name from the pitch ({reason}); its plain name is used where it is in the game"
              for part, reason in how.items() if isinstance(reason, str) and reason != "words of the pitch"]
    known += ["repaired by script in the plan: " + text for text in listed(plan.get("fixed_by_script"))]
    hidden = plan.get("sentences_that_tell_of_a_kind_but_were_not_shown_to_its_naming_room")
    known += [f"{number} more sentences tell of the {kind} than its naming room was shown" for kind, number in (hidden.items() if isinstance(hidden, dict) else ())]
    known += [f"the {part} carries its plain name although a sentence of the pitch tells of it"
              for part in listed(plan.get("plain_name_though_a_sentence_tells_of_it"))]
    cut = plan.get("name_candidates_left_out") if isinstance(plan.get("name_candidates_left_out"), dict) else {}
    known += [f"{number} word groups that could name the {part} were not offered to its room (twelve at most are)" for part, number in cut.items()]
    known += [f"the two readings differ on {row.get('sentence')}: the plan rooms said {', '.join(map(str, row.get('plan_rooms') or []))}; "
              f"the blind second look said {row.get('second_look')}" for row in fits.get("readings_differ", []) if isinstance(row, dict)]
    if level.get("key_cannot_be_missed") is True:
        known.append("the key cannot be missed: the only safe first move from the start is onto it")
    known += [f"the {thing} was placed by the script, not by its room" for thing in listed(level.get("placed_by_script"))]
    known += [f"there was no square left for a {thing}" for thing in listed(level.get("no_room_for"))]
    if level.get("squares_changed_by_tidy"):
        known.append(f"the tidy script changed {level.get('squares_changed_by_tidy')} squares of the level")
    known += [f"second look could not tell what {label} tells of" for label in fits.get("could_not_tell", [])]
    known += [f"second look could not tell what the name of the {part} names" for part in themed.get("could_not_tell", [])]
    aside = quotes.get("shown_but_not_quotes") if isinstance(quotes.get("shown_but_not_quotes"), dict) else {}
    known += [f"{number} times a {reason} was shown; it is not a quote of the pitch" for reason, number in aside.items() if number]
    known += ["nobody has played the page in a browser"]
    return {"complete": not incomplete, "ready": ready, "not_ready_because": why, "summary": summary, "tested_levels": 1 if "level" not in incomplete else 0,
            "gates": {name: (None if name in incomplete else gates[name].get("ok") is True) for name in gates},
            "counts": {"pitch": {"sentences": pitch.get("sentences"), "slots": pitch.get("slots"), "asked": len(listed(pitch.get("asked"))),
                                 "empty": pitch.get("slots_empty"), "not_asked": len(not_asked)},
                       "plan": plan.get("counts"), "names": plan.get("name_counts"), "placing": level.get("placement"),
                       "second_look_fits": fits["counts"], "second_look_names": themed["counts"],
                       "quotes_read_back": quotes.get("total"), "quotes_by_file": quotes.get("quotes")},
            "left_out_or_unknown": known,
            "request": pitch.get("request"), "pitch_sha256": pitch.get("pitch_sha256"), "asked_but_not_made": pitch.get("not_made"),
            "pitch_notes": pitch.get("notes"),
            "parts": len(plan.get("parts_in_use") or []), "names_from_pitch": plan.get("names_from_pitch"), "names_invented": plan.get("names_invented"),
            "names_plain": plan.get("names_plain"), "names_replaced_by_script": plan.get("names_replaced"),
            "plan_repairs": plan.get("fixed_by_script"),
            "level_size": [level.get("cols"), level.get("rows")], "squares_changed_by_tidy": level.get("squares_changed_by_tidy"),
            "total_squares": level.get("total_squares"), "hazards": level.get("hazards"), "coins": level.get("coins"),
            "squares_reachable_before_the_key": level.get("squares_reachable_before_the_key"), "key_cannot_be_missed": level.get("key_cannot_be_missed"),
            "level_repairs": level.get("repairs"), "parts_not_placed": level.get("parts_not_placed"), "level_findings": findings,
            "exit_reachable": level.get("exit_reachable") is True, "moves_to_win": moves, "softlock_count": level.get("softlock_count"),
            "uses_randomness": False if lint.get("ok") is True and "no_randomness_or_network" in (lint.get("rules") or []) else None,
            "page_findings": len(lint["findings"]) if isinstance(lint.get("findings"), list) else None,
            "marks": {"options_picked_without_a_pitch_word": marks.get("picked_without_a_word"),
                      "options_with_a_pitch_word_but_not_picked": marks.get("word_without_a_pick"),
                      "level_has_what_the_pitch_describes": fits,
                      "names_fit_the_pitch": themed},
            "marks_acted_on": False, "played_in_a_browser": False, "auto_publish": False}


def dispatch(station: str, text, data) -> str:
    """What one script room writes. `text(path)` and `data(path)` read the room's input files. A numbered station
    reads its number (or its part) out of its own id: that is the only difference between the copies."""

    def as_json(value: object) -> str:
        return json.dumps(value, indent=1) + "\n"

    def numbered(pattern: str, count: int, first: int = 1) -> list:
        return [pattern % number for number in range(first, first + count)]

    pitch, store, names_store_file = "in/game-pitch.md", "out/pitch-store.json", "out/names-store.json"
    tail = station.rsplit("-", 1)[-1]
    if station == "game-size":
        return as_json(read_size(text(pitch)))
    if station == "game-menu":
        return menu(text(pitch))
    if station == "game-freeze":
        return freeze(text(pitch))
    if station == "game-asks":
        return as_json(asks(text("in/task.txt"), text(pitch)))
    if station == "game-pieces":
        return pieces_sheet(text(pitch))
    if station == "game-store":
        return pitch_store(text(pitch), text("out/pitch-lines.md"))
    if station == "game-pieces-quoted":
        return as_json(pieces_quoted(text("out/pitch-lines.md"), text("out/menu.md"), data(store)))
    if station == "game-pitch-gate":
        return as_json(pitch_gate(data("out/size.json"), text("out/menu.md"), data("out/asks.json"), text("out/frozen-pitch.md"),
                                  text("out/pitch-lines.md"), data(store), data("out/pieces-quoted.json")))
    if station.startswith("game-piece-slot-"):
        return piece_slot(data(store), data("out/pitch-check.json"), int(tail))
    if station == "game-slots-quoted":
        return as_json(slots_quoted([text(path) for path in numbered("out/piece-slot-%02d.md", PIECE_SLOTS)], data(store), "out/piece-slot-*.md"))
    if station.startswith("game-option-slot-"):
        return option_slot(text("out/pitch-lines.md"), data("out/pitch-check.json"), int(tail))
    if station == "game-kits-quoted":
        return as_json(kits_quoted([text(f"out/option-{number}.md") for number in (1, 2, 3)], text("out/naming-kit.md"), data(store)))
    if station.startswith("game-collect-option-"):
        return as_json(option_collect_one(int(tail), text(f"out/option-{tail}.md"),
                                          [data(path) for path in numbered(f"out/opt-{tail}-%02d.json", PIECE_SLOTS)]))
    if station.startswith("game-collect-tell-"):
        return as_json(tell_collect(tail, text("out/pitch-lines.md"), [data(path) for path in numbered(f"out/tell-{tail}-%02d.json", PIECE_SLOTS)]))
    if station == "game-options":
        return as_json(options_collect([data(f"out/option-{number}.json") for number in (1, 2, 3)]))
    if station == "game-states":
        return as_json(states(text("out/parts.csv")))
    if station == "game-naming-kit":
        return naming_kit(text("out/menu.md"), data("out/pitch-check.json"))
    if station.startswith("game-name-cands-"):
        return name_cands(tail, data(f"out/{NAME_SOURCE[tail]}.json"), data(store))
    if station.startswith("game-name-kit-"):
        return name_kit(tail, data(f"out/name-cands-{tail}.json"), data(store))
    if station == "game-name-kits-quoted":
        return as_json(name_kits_quoted([text(f"out/name-kit-{part}.md") for part in PART_KEYS], data(store)))
    if station == "game-names":
        return as_json(names_collect([data(f"out/name-{part}.json") for part in PART_KEYS], [data(f"out/name-cands-{part}.json") for part in PART_KEYS]))
    if station == "game-names-store":
        return names_store(data("out/names.json"), data(store))
    if station == "game-names-quoted":
        return as_json(names_quoted(data("out/names.json"), data(names_store_file)))
    if station == "game-plan-gate":
        return as_json(plan_gate(data("out/options.json"), data("out/names.json"), text("out/menu.md"),
                                 [data(f"out/option-{number}.json") for number in (1, 2, 3)], [data(f"out/tell-{kind}.json") for kind in TELL_KINDS],
                                 {name: data(f"out/{name}.json") for name in PLAN_QUOTED}))
    if station == "game-parts":
        return parts_csv(data("out/options.json"), data("out/names.json"), data("out/plan-check.json"))
    if station == "game-rules":
        return rules(text("out/parts.csv"), data("out/size.json"))
    if station == "game-frame":
        return frame(data("out/size.json"), text("out/parts.csv"))
    if station == "game-parts-quoted":
        return as_json(parts_quoted(text("out/parts.csv"), text("out/rules.md"), text("out/frame.txt"), data(names_store_file)))
    if station == "game-wall":
        return wall_board(data("out/size.json"))
    if station.startswith("game-put-kit-"):
        return put_kit(text("out/board-00.txt"), data("out/options.json"), [data(path) for path in numbered("out/put-%02d.json", int(tail) - 1)], int(tail))
    if station in ("game-draw", "game-placed"):
        answers = [data(path) for path in numbered("out/put-%02d.json", len(PUTS))]
        made = (draw if station == "game-draw" else placed)(text("out/board-00.txt"), data("out/options.json"), answers)
        return made if isinstance(made, str) else as_json(made)
    if station == "game-level-tidy":
        return tidy(text("out/level.txt"), text("out/parts.csv"), data("out/size.json"))
    if station == "game-count":
        return as_json(count(text("out/level-grid.txt"), text("out/parts.csv")))
    if station == "game-level-gate":
        return as_json(level_gate(text("out/level-grid.txt"), text("out/level.txt"), text("out/parts.csv"), data("out/size.json"),
                                  data("out/level-counts.json"), data("out/placement.json"), data("out/parts-quoted.json")))
    if station == "game-page":
        return page(text("out/parts.csv"), text("out/level-grid.txt"), data("out/level-check.json"))
    if station == "game-page-quoted":
        return as_json(page_quoted(text("out/game.html"), data(names_store_file)))
    if station == "game-lint-page":
        return as_json(lint_page(text("out/game.html"), text("out/level-grid.txt"), data("out/level-check.json"),
                                 data("out/state-machine.json"), data("out/page-quoted.json")))
    if station == "game-fits-look":
        return fits_look(text("out/pitch-lines.md"), data("out/level-counts.json"), data("out/level-check.json"), data("out/page-lint.json"))
    if station == "game-names-look":
        return names_look(text("out/menu.md"), text("out/parts.csv"), data("out/plan-check.json"), data("out/page-lint.json"))
    if station == "game-looks-quoted":
        return as_json(looks_quoted(text("out/fits-look.md"), text("out/names-look.md"), data(names_store_file)))
    if station.startswith("game-fit-slot-"):
        return fit_slot(data(store), data("out/pitch-check.json"), int(tail))
    if station == "game-fit-slots-quoted":
        return as_json(slots_quoted([text(path) for path in numbered("out/fit-slot-%02d.md", PIECE_SLOTS)], data(store), "out/fit-slot-*.md"))
    if station == "game-plan-reading":
        return as_json(plan_reading(data("out/options.json"), data("out/tell-wall.json"), data("out/tell-exit.json"),
                                    data("out/level-counts.json"), data("out/page-lint.json")))
    if station == "game-fits":
        return as_json(fits_collect([data(path) for path in numbered("out/fit-%02d.json", PIECE_SLOTS)], data("out/plan-reading.json"),
                                    data(names_store_file)))
    if station.startswith("game-name-slot-"):
        return name_slot(data(names_store_file), int(tail))
    if station == "game-name-slots-quoted":
        return as_json(name_slots_quoted([text(path) for path in numbered("out/name-slot-%d.md", len(PART_KEYS))], data(names_store_file)))
    if station == "game-names-fit":
        return as_json(names_fit_collect([data(path) for path in numbered("out/name-look-%d.json", len(PART_KEYS))], text("out/names-look.md"),
                                         data(names_store_file)))
    if station == "game-quotes-gate":
        return as_json(quotes_gate({name: data(f"out/{name}.json") for name in QUOTED_FILES}, data("out/spot-fits.json"), data("out/spot-names.json")))
    if station == "game-receipt":
        return as_json(receipt(data("out/pitch-check.json"), data("out/plan-check.json"), data("out/level-check.json"), data("out/page-lint.json"),
                               data("out/spot-fits.json"), data("out/spot-names.json"), data("out/quotes-check.json")))
    raise ValueError("Station contract mismatch")


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station, outputs = contract.get("station_id"), contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each game step writes one file")

    def text(path: str) -> str:
        # bytes, not read_text: the frozen pitch must come out byte for byte, line ends included
        return (incoming / path).read_bytes().decode("utf-8")

    def data(path: str) -> object:
        try:
            return json.loads(text(path))
        except ValueError:
            return None  # a file that is not JSON is judged by the room's own checks, not by a crash here

    wrote = dispatch(station, text, data)
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_bytes(wrote.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
