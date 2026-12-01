"""Single-Codepoint Emoji Wire Protocol codec, single-pass linter, PII boundary, and HTML/CSS renderer."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Tuple

# 13 strictly single-codepoint Unicode symbols (len(ch) == 1 in Python 3, no U+FE0F)
OPEN_FRAME = "\U0001F4E6"    # 📦
CLOSE_FRAME = "\U0001F4ED"   # 📭
ESCAPE = "\U0001F9F1"        # 🧱

ROUTE = "\U0001F9ED"         # 🧭
STATE = "\U0001F512"         # 🔒
CMD = "\U0001F528"           # 🔨
OUT = "\U0001F4E4"           # 📤

OK = "\U0001F7E2"            # 🟢
WARN = "\U0001F7E1"          # 🟡
ERR = "\U0001F534"           # 🔴
NOTE = "\U0001F4A1"          # 💡
REF = "\U0001F517"           # 🔗

CONCEPT_SPLIT = "\u2702"     # ✂

ALL_PROTOCOL_SYMBOLS = (
    OPEN_FRAME, CLOSE_FRAME, ESCAPE,
    ROUTE, STATE, CMD, OUT,
    OK, WARN, ERR, NOTE, REF,
    CONCEPT_SPLIT,
)
FIELD_MARKERS = (ROUTE, STATE, CMD, OUT, OK, WARN, ERR, NOTE, REF)
STATUS_SYMBOLS = (OK, WARN, ERR)

for _sym in ALL_PROTOCOL_SYMBOLS:
    assert len(_sym) == 1, f"Protocol symbol {_sym!r} must be single-codepoint"

# Deterministic regex PII fallback when presidio_analyzer is absent (e.g. Windows host)
_PII_PATTERNS = (
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "<EMAIL_ADDRESS>"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "<US_SSN>"),
    (re.compile(r"\b(?:\+1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b"), "<PHONE_NUMBER>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<IP_ADDRESS>"),
    (re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"), "<CREDIT_CARD>"),
)

_PRESIDIO_ANALYZER = None
_PRESIDIO_TRIED = False


def _get_presidio():
    global _PRESIDIO_ANALYZER, _PRESIDIO_TRIED
    if not _PRESIDIO_TRIED:
        _PRESIDIO_TRIED = True
        try:
            from presidio_analyzer import AnalyzerEngine  # type: ignore
            _PRESIDIO_ANALYZER = AnalyzerEngine()
        except Exception:
            _PRESIDIO_ANALYZER = None
    return _PRESIDIO_ANALYZER


def redact_pii(text: str, use_presidio: bool = True) -> Tuple[str, str]:
    """Redact PII before wire encoding or DB ingestion. Returns (redacted_text, engine_used)."""
    if not text:
        return text, "none"
    if use_presidio:
        analyzer = _get_presidio()
        if analyzer is not None:
            try:
                results = analyzer.analyze(
                    text=text,
                    language="en",
                    entities=["EMAIL_ADDRESS", "PHONE_NUMBER", "US_SSN", "IP_ADDRESS", "CREDIT_CARD", "PERSON"],
                )
                out = text
                for res in sorted(results, key=lambda r: r.start, reverse=True):
                    out = out[: res.start] + f"<{res.entity_type}>" + out[res.end :]
                # Apply regex pass as belt-and-suspenders for patterns Presidio might skip
                for pat, repl in _PII_PATTERNS:
                    out = pat.sub(repl, out)
                return out, "presidio+regex"
            except Exception:
                pass
    out = text
    for pat, repl in _PII_PATTERNS:
        out = pat.sub(repl, out)
    return out, "regex_fallback"


def escape_payload(text: str, escape_concept_split: bool = True) -> str:
    """Escape protocol symbols using 🧱. Escape 🧱 itself first."""
    out = text.replace(ESCAPE, ESCAPE + ESCAPE)
    targets = ALL_PROTOCOL_SYMBOLS if escape_concept_split else tuple(s for s in ALL_PROTOCOL_SYMBOLS if s != CONCEPT_SPLIT)
    for sym in targets:
        if sym != ESCAPE:
            out = out.replace(sym, ESCAPE + sym)
    return out


def unescape_payload(text: str) -> str:
    """Single-pass decode of 🧱-escaped protocol symbols."""
    out: List[str] = []
    i = 0
    n = len(text)
    sym_set = set(ALL_PROTOCOL_SYMBOLS)
    while i < n:
        ch = text[i]
        if ch == ESCAPE:
            if i + 1 >= n:
                raise ValueError("Dangling escape symbol at end of payload")
            nxt = text[i + 1]
            if nxt not in sym_set:
                raise ValueError(f"Invalid escape target {nxt!r}")
            out.append(nxt)
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


@dataclass(frozen=True)
class Block:
    dungeon: str
    level: str
    room: str
    route: str = ""
    state: str = ""
    cmd: str = ""
    out: str = ""
    status: str = OK
    status_text: str = ""
    notes: Tuple[str, ...] = field(default_factory=tuple)
    refs: Tuple[str, ...] = field(default_factory=tuple)
    concepts: Tuple[str, ...] = field(default_factory=tuple)


def _encode_multiline_field(marker: str, value: str) -> List[str]:
    if value == "":
        return []
    lines = value.split("\n")
    out = [f"{marker} {escape_payload(lines[0])}"]
    for extra in lines[1:]:
        out.append(f"  {escape_payload(extra)}")
    return out


def encode_wire(block: Block, *, redact: bool = False) -> Tuple[str, str]:
    """Encode a Block into the 12-emoji single-codepoint wire format."""
    engine = "none"
    def _clean(s: str) -> str:
        nonlocal engine
        if not redact:
            return s
        red, eng = redact_pii(s)
        engine = eng
        return red

    header = (
        f"{OPEN_FRAME} dungeon={escape_payload(_clean(block.dungeon))} "
        f"level={escape_payload(_clean(block.level))} "
        f"room={escape_payload(_clean(block.room))}"
    )
    lines = [header]
    lines.extend(_encode_multiline_field(ROUTE, _clean(block.route)))
    lines.extend(_encode_multiline_field(STATE, _clean(block.state)))
    lines.extend(_encode_multiline_field(CMD, _clean(block.cmd)))
    lines.extend(_encode_multiline_field(OUT, _clean(block.out)))
    if block.status not in STATUS_SYMBOLS:
        raise ValueError(f"Invalid status symbol: {block.status!r}")
    if block.status_text or block.status != OK:
        lines.extend(_encode_multiline_field(block.status, _clean(block.status_text)))
    else:
        lines.append(f"{block.status} ok")
    for note in block.notes:
        lines.extend(_encode_multiline_field(NOTE, _clean(note)))
    for ref in block.refs:
        lines.extend(_encode_multiline_field(REF, _clean(ref)))
    if block.concepts:
        joined = CONCEPT_SPLIT.join(escape_payload(_clean(c)) for c in block.concepts)
        lines.append(f"{NOTE} concepts:{joined}")
    lines.append(CLOSE_FRAME)
    return "\n".join(lines), engine


def lint_wire(text: str) -> List[str]:
    """Single-pass codepoint linter: checks balanced 📦/📭, U+FE0F absence, valid escapes, and line markers."""
    errors: List[str] = []
    if "\uFE0F" in text:
        errors.append("Found stray variation selector U+FE0F")
    sym_set = set(ALL_PROTOCOL_SYMBOLS)
    in_frame = False
    frame_count = 0
    lines = text.split("\n")
    for lineno, line in enumerate(lines, 1):
        # Validate escapes on this line
        i = 0
        n = len(line)
        while i < n:
            ch = line[i]
            if ch == ESCAPE:
                if i + 1 >= n:
                    errors.append(f"Line {lineno}: dangling escape {ESCAPE}")
                    break
                if line[i + 1] not in sym_set:
                    errors.append(f"Line {lineno}: invalid escape target {line[i + 1]!r}")
                i += 2
                continue
            if ch == OPEN_FRAME and i > 0:
                errors.append(f"Line {lineno}: unescaped {OPEN_FRAME} inside payload")
            if ch == CLOSE_FRAME and i > 0:
                errors.append(f"Line {lineno}: unescaped {CLOSE_FRAME} inside payload")
            i += 1

        if line.startswith(OPEN_FRAME):
            if in_frame:
                errors.append(f"Line {lineno}: nested {OPEN_FRAME} before {CLOSE_FRAME}")
            in_frame = True
            frame_count += 1
        elif line.startswith(CLOSE_FRAME):
            if not in_frame:
                errors.append(f"Line {lineno}: unmatched {CLOSE_FRAME}")
            in_frame = False
        elif in_frame:
            if line.startswith("  "):
                continue
            if not line or line[0] not in FIELD_MARKERS:
                errors.append(f"Line {lineno}: invalid line-start marker {line[:2]!r}")
    if in_frame:
        errors.append(f"Unclosed frame: missing {CLOSE_FRAME}")
    if frame_count == 0 and text.strip():
        errors.append(f"No {OPEN_FRAME} frame found")
    return errors


def _parse_header_kv(header_rest: str) -> Tuple[str, str, str]:
    vals = {}
    for part in header_rest.strip().split():
        if "=" in part:
            k, v = part.split("=", 1)
            vals[k] = unescape_payload(v)
    return vals.get("dungeon", ""), vals.get("level", ""), vals.get("room", "")


def decode_wire(text: str) -> List[Block]:
    """Decode one or more 📦 ... 📭 frames into Block objects."""
    errs = lint_wire(text)
    if errs:
        raise ValueError("Wire lint failed: " + "; ".join(errs[:5]))

    blocks: List[Block] = []
    cur: Optional[dict] = None
    active_key: Optional[str] = None
    active_buf: List[str] = []

    def _flush_field():
        nonlocal active_key, active_buf
        if cur is None or active_key is None:
            return
        val = "\n".join(active_buf)
        if active_key == "note_concepts":
            pass  # already parsed inline
        elif active_key in ("notes", "refs"):
            cur[active_key].append(val)
        elif active_key in ("status",):
            cur["status_text"] = val
        else:
            cur[active_key] = val
        active_key = None
        active_buf = []

    for line in text.split("\n"):
        if line.startswith(OPEN_FRAME):
            d, lv, rm = _parse_header_kv(line[1:])
            cur = {
                "dungeon": d, "level": lv, "room": rm,
                "route": "", "state": "", "cmd": "", "out": "",
                "status": OK, "status_text": "",
                "notes": [], "refs": [], "concepts": [],
            }
            active_key = None
            active_buf = []
        elif line.startswith(CLOSE_FRAME):
            _flush_field()
            if cur is not None:
                blocks.append(Block(
                    dungeon=cur["dungeon"],
                    level=cur["level"],
                    room=cur["room"],
                    route=cur["route"],
                    state=cur["state"],
                    cmd=cur["cmd"],
                    out=cur["out"],
                    status=cur["status"],
                    status_text=cur["status_text"],
                    notes=tuple(cur["notes"]),
                    refs=tuple(cur["refs"]),
                    concepts=tuple(cur["concepts"]),
                ))
            cur = None
        elif cur is not None:
            if line.startswith("  ") and active_key is not None:
                active_buf.append(unescape_payload(line[2:]))
            else:
                _flush_field()
                marker = line[0]
                rest = line[2:] if len(line) > 1 and line[1] == " " else line[1:]
                if marker == ROUTE:
                    active_key, active_buf = "route", [unescape_payload(rest)]
                elif marker == STATE:
                    active_key, active_buf = "state", [unescape_payload(rest)]
                elif marker == CMD:
                    active_key, active_buf = "cmd", [unescape_payload(rest)]
                elif marker == OUT:
                    active_key, active_buf = "out", [unescape_payload(rest)]
                elif marker in STATUS_SYMBOLS:
                    cur["status"] = marker
                    if marker == OK and rest == "ok":
                        cur["status_text"] = "ok"
                        active_key, active_buf = None, []
                    else:
                        active_key, active_buf = "status", [unescape_payload(rest)]
                elif marker == NOTE:
                    if rest.startswith("concepts:"):
                        raw_concepts = rest[len("concepts:"):]
                        cur["concepts"].extend(unescape_payload(c) for c in raw_concepts.split(CONCEPT_SPLIT) if c)
                        active_key, active_buf = "note_concepts", []
                    else:
                        active_key, active_buf = "notes", [unescape_payload(rest)]
                elif marker == REF:
                    active_key, active_buf = "refs", [unescape_payload(rest)]
    return blocks


_STATUS_ATTR = {OK: "ok", WARN: "warn", ERR: "err"}

_VIEWER_CSS = """
:root[data-theme="midcentury"] {
  --bg: #f6f2ea; --card: #fffdf8; --ink: #1e1c18; --muted: #6c655a;
  --accent: #b83a2d; --border: #dfd6c7; --ok: #2f7d4d; --warn: #b67d1b; --err: #b83a2d;
  --code-bg: #efe9dd; --font: "IBM Plex Sans", system-ui, sans-serif;
}
:root[data-theme="terminal"] {
  --bg: #0c1015; --card: #121820; --ink: #d8e2ec; --muted: #7e8d9c;
  --accent: #4dd0a8; --border: #222d3a; --ok: #4dd0a8; --warn: #f0b44c; --err: #f26d6d;
  --code-bg: #080b0f; --font: "Source Code Pro", ui-monospace, monospace;
}
body { background: var(--bg); color: var(--ink); font-family: var(--font); margin: 0; padding: 24px; }
header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
button { background: var(--accent); color: #fff; border: 0; padding: 8px 14px; border-radius: 6px; cursor: pointer; }
.dsh-frame { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; margin-bottom: 14px; }
.dsh-frame[data-status="ok"] { border-left: 5px solid var(--ok); }
.dsh-frame[data-status="warn"] { border-left: 5px solid var(--warn); }
.dsh-frame[data-status="err"] { border-left: 5px solid var(--err); }
.dsh-route { color: var(--muted); font-size: 0.85rem; margin-bottom: 6px; }
.dsh-state { font-size: 0.9rem; margin: 6px 0; }
.dsh-cmd, .dsh-out { background: var(--code-bg); padding: 10px; border-radius: 6px; overflow-x: auto; font-family: ui-monospace, monospace; font-size: 0.85rem; white-space: pre-wrap; }
.dsh-note { margin-top: 6px; font-size: 0.9rem; }
.dsh-ref { color: var(--accent); text-decoration: none; margin-right: 10px; font-size: 0.85rem; }
"""


def render_html(blocks: Iterable[Block], theme: str = "midcentury") -> str:
    """Render decoded Block structures via html.escape() into CSS-tokenized semantic HTML."""
    sections: List[str] = []
    for b in blocks:
        st = _STATUS_ATTR.get(b.status, "ok")
        title = html.escape(f"{b.dungeon} / {b.level} / {b.room}")
        parts = [f'<section class="dsh-frame" data-status="{st}">', f"<h3>{title}</h3>"]
        if b.route:
            parts.append(f'<nav class="dsh-route">{html.escape(b.route)}</nav>')
        if b.state:
            parts.append(f'<aside class="dsh-state">{html.escape(b.state)}</aside>')
        if b.cmd:
            parts.append(f'<pre class="dsh-cmd">{html.escape(b.cmd)}</pre>')
        if b.out:
            parts.append(f'<output class="dsh-out">{html.escape(b.out)}</output>')
        for n in b.notes:
            parts.append(f'<div class="dsh-note">{html.escape(n)}</div>')
        if b.concepts:
            parts.append(f'<div class="dsh-note">Concepts: {html.escape(" | ".join(b.concepts))}</div>')
        for r in b.refs:
            esc_r = html.escape(r)
            parts.append(f'<a class="dsh-ref" href="#{esc_r}">{esc_r}</a>')
        parts.append("</section>")
        sections.append("\n".join(parts))

    body = "\n".join(sections)
    safe_theme = "terminal" if theme == "terminal" else "midcentury"
    return (
        f'<!doctype html>\n<html lang="en" data-theme="{safe_theme}">\n<head>\n<meta charset="utf-8">\n'
        f"<title>dungeonOS Wire Viewer</title>\n<style>{_VIEWER_CSS}</style>\n</head>\n<body>\n"
        f'<header><h1>dungeonOS Wire Viewer</h1><button onclick="document.documentElement.dataset.theme = '
        f'document.documentElement.dataset.theme === \'midcentury\' ? \'terminal\' : \'midcentury\'">'
        f"Toggle Theme</button></header>\n{body}\n</body>\n</html>\n"
    )
