"""Offline deterministic steps of the Website Builder level. One file, twenty-one script rooms; no model.

The level builds one small single-page site as one self-contained .html file from a short brief.

  website-number-brief  cuts the brief into lines and labels each one (B1, B2, ...)
  website-brief-gate    the first quest's gate: every labelled line is text of the brief, and no text was lost
  website-presort       places the lines a script can place for certain (an e-mail address, a clock time, a price,
                        a phone number, a link: a detail; an instruction to the builder) and lists the other
                        lines as candidates, one per slot
  website-slot-01..07   one slot file each: ONE candidate line and nothing else, or EMPTY-SLOT with the answer a
                        script gives when there is no line to ask about
  website-plan-collect  collects the seven one-line answers, the script-placed lines and the palette into the plan
  website-plan-gate     the Plan quest's gate: the plan fits the brief and holds together; counts the answers
  website-kit-top       what the "top of the page" writer is handed: its lines and nothing else
  website-kit-about     the same for the "about" writer
  website-tidy          repairs what a script can safely repair in the two written sections and lists each repair
  website-write-gate    the Write quest's gate: each kit is the plan's lines; each section has its heading, a
                        heading taken from the kit, and no number, e-mail address or link its kit does not hold
  website-assemble      builds the page: head, palette, the two sections, and the exact details copied word for
                        word from the brief lines
  website-lint          the old lint_web_ui rules on the real page, plus the parts of WCAG a script can compute
  website-build-gate    the Build quest's gate: the page holds the checked sections, every detail word for word,
                        the picked palette, a menu that reaches every section; and the lint is of this page
  website-page-text     the words a visitor sees, one labelled line each (the second look reads this, not HTML)
  website-receipt       the level gate: "ready" is computed from the four quest gates of this very page. It
                        reports the second look's mark and acts on none. auto_deploy and deployed are always false.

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

# one model room per candidate line; each answers with one of these kinds
SLOTS = 7
KINDS = ("name", "what", "offer", "detail", "builder", "none")
EMPTY_SLOT = 'EMPTY-SLOT\n{"kind": "none"}\n'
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


# ---------------------------------------------------------------- quest 1: know the brief

def _sentences(line: str) -> list[str]:
    """Cut after . ! ? when a capital or a digit follows; never after Dr. Mr. St. or a single initial."""
    out: list[str] = []
    for piece in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", line):
        if out and _ABBREVIATION.search(out[-1]):
            out[-1] += " " + piece
        else:
            out.append(piece)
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


def brief_gate(source: str, numbered: str) -> dict:
    """The first quest's gate. Is the labelled file the owner's brief, whole, and nothing else?"""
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
    return {"ok": not wrong, "wrong": wrong, "brief_sha256": _sha(source), "source_lines": len(content),
            "labelled_lines": len(labels), "headings": len(kept_headings), "lines_not_in_the_brief": strangers}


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
    placed, why, candidates = {}, {}, []
    for label, text in known.items():
        if is_builder_instruction(text):
            placed[label], why[label] = "builder", "it tells the builder how the site should look or sound"
        elif certain_detail(text):
            placed[label], why[label] = "detail", "it holds " + certain_detail(text)
        else:
            candidates.append(label)
    named = sorted({COLOUR_WORDS[word] for label, kind in placed.items() if kind == "builder"
                    for word in re.findall(r"[a-z]+", known[label].lower()) if word in COLOUR_WORDS})
    return {"brief_lines": len(known), "script_placed": placed, "why": why, "candidates": candidates,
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
    return "One line from the brief for a one-page website:\n" + known[asked[number - 1]] + "\n"


def collect(numbered: str, sorted_lines: object, answers: list, palette: object) -> dict:
    """The seven one-line answers, the script-placed lines and the palette, as one plan. Every repair is listed."""
    known = _lines(numbered)
    if not isinstance(sorted_lines, dict) or len(answers) != SLOTS:
        raise ValueError("presort.json is not an object, or an answer is missing")
    asked = [label for label in sorted_lines.get("asked") or [] if label in known]
    kinds = {label: kind for label, kind in (sorted_lines.get("script_placed") or {}).items() if label in known and kind in KINDS}
    by = {label: "script" for label in kinds}
    repairs, marks, empty = [], [], 0
    for number, answer in enumerate(answers, 1):
        kind = answer.get("kind") if isinstance(answer, dict) else None
        if number > len(asked):
            empty += 1
            if kind != "none":
                repairs.append(f"slot {number} was empty and its answer was not none; it is left out")
            continue
        label = asked[number - 1]
        if kind not in KINDS:
            repairs.append(f"{label}: the answer was not one of the kinds; it counts as none")
            kind = "none"
        if kind == "name" and "name" in kinds.values():
            first = next(l for l, k in kinds.items() if k == "name")
            repairs.append(f"{label} was also called the name line; {first} came first, so {label} counts as saying what it is")
            kind = "what"
        kinds[label], by[label] = kind, "model"
    given = [kinds[label] for label in asked]
    if len(given) >= 3 and len(set(given)) == 1:
        marks.append(f"all {len(given)} lines a model was asked about got the same answer: {given[0]}")
    order = [label for label in known if label in kinds]
    plan = {"name": [l for l in order if kinds[l] == "name"], "top": [l for l in order if kinds[l] == "what"],
            "about": [l for l in order if kinds[l] == "offer"], "details": [l for l in order if kinds[l] == "detail"]}
    colour = palette.get("palette") if isinstance(palette, dict) else None
    if colour not in PALETTES:
        repairs.append("the palette answer was not one of " + ", ".join(PALETTES) + "; plain is used")
        colour = "plain"
    named = [name for name in sorted_lines.get("colour_the_brief_names") or [] if name in PALETTES]
    if len(named) == 1 and named[0] != colour:
        repairs.append(f"the palette was {colour}; the brief names a colour of the {named[0]} palette, so {named[0]} is used")
        colour = named[0]
    return {**plan, "palette": colour, "kinds": {label: kinds[label] for label in order}, "answered_by": {label: by[label] for label in order},
            "counts": {kind: given.count(kind) for kind in KINDS}, "empty_slots": empty,
            "not_asked": [label for label in sorted_lines.get("not_asked") or [] if label in known],
            "repairs": repairs, "repair_count": len(repairs), "marks": marks}


def plan_gate(numbered: str, sorted_lines: object, plan: object) -> dict:
    """The Plan quest's gate. Says what is wrong; decides nothing else. Counts the answers."""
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
    return {"ok": not wrong, "wrong": wrong, "brief_lines": len(known), "lines": {which: len(picks) for which, picks in sets.items()},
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
    if name == "about" and copied and copied == len(_kit_lines(kit_file)):
        marks.append(f"the {name} section is its {copied} kit line(s) copied whole, not rewritten")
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


def write_gate(lines_text: str, plan: object, kit_top: str, kit_about: str, sections: object) -> dict:
    """The Write quest's gate: each kit is the plan's lines, and each section is the section asked for, made from its kit."""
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
    return {"ok": not wrong, "wrong": wrong, "kits_match_the_plan": kits_match,
            "not_in_kit": {"top": top["not_in_kit"], "about": about["not_in_kit"]},
            "words": {"top": top["words"], "about": about["words"]},
            "heading_is_in_the_kit_word_for_word": in_kit,
            "kit_lines_copied_whole": {"top": top["kit_lines_copied_whole"], "about": about["kit_lines_copied_whole"]},
            "words_not_in_kit": {"top": top["words_not_in_kit"], "about": about["words_not_in_kit"]},
            "marks": top["marks"] + about["marks"],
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
        lead = lead[:155].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    bg, fg, accent, on = PALETTES[colour]
    menu = '<a href="#about">About</a>' + ('<a href="#details">Details</a>' if picks else "")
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


def build_gate(page: str, lines_text: str, plan: object, sections: object, lint_report: object) -> dict:
    """The Build quest's gate. Does the page hold what the earlier quests settled, and is the lint of this very page?"""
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
    return {"ok": not wrong, "wrong": wrong, "page_sha256": digest, "page_bytes": len(page.encode("utf-8")),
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


# ---------------------------------------------------------------- level gate

def receipt(task: str, page: str, brief_check: object, plan_check: object, write_check: object, build_check: object,
            spot_done: object) -> dict:
    """Does the finished page follow from the four quests? The second look is reported, never acted on.
    Nothing is deployed, here or anywhere."""
    digest = _sha(page)
    gates = {"know_the_brief": brief_check, "plan": plan_check, "write": write_check, "build_and_check": build_check}
    cleared = {name: isinstance(check, dict) and check.get("ok") is True for name, check in gates.items()}
    same_page = isinstance(build_check, dict) and build_check.get("page_sha256") == digest

    def held(check: object, key: str, default: object) -> object:
        return check.get(key, default) if isinstance(check, dict) else default

    done = held(spot_done, "done", None)
    not_asked = held(plan_check, "not_asked", []) or []
    marks = [str(mark) for mark in list(held(plan_check, "marks", []) or []) + list(held(write_check, "marks", []) or [])]
    if not_asked:
        marks.append("no room was asked about these brief lines (more lines than slots); they are not on the page: " + ", ".join(map(str, not_asked)))
    if done == "no":
        marks.append("second look: the page is not about what the request asks for")
    low = task.lower()
    return {"page": "out/index.html", "page_bytes": len(page.encode("utf-8")), "page_sha256": digest,
            "quest_gates": cleared, "build_gate_is_of_this_page": same_page,
            "lint_passed": held(build_check, "lint_passed", False), "lint_findings": held(build_check, "lint_findings", -1),
            "wcag": "partial: script checks " + ("passed" if held(build_check, "wcag_script_checks_passed", False) else "did not pass")
                    + "; see out/lint.json for what was and was not checked",
            "details_on_the_page": held(build_check, "details_on_the_page", -1),
            "has_a_way_to_get_in_touch": held(build_check, "has_a_way_to_get_in_touch", False),
            "script_repairs": {"plan": held(plan_check, "repair_count", 0), "sections": held(write_check, "script_repairs", 0)},
            "brief_lines_not_used": held(plan_check, "lines_not_used", []),
            "built": dict(BUILT, routes=held(build_check, "routes", [])),
            "asked_but_not_built": [said for pattern, said in _NOT_BUILT if re.search(pattern, low)],
            "lines_no_room_was_asked_about": held(plan_check, "not_asked", []),
            "empty_slots": held(plan_check, "empty_slots", 0),
            "second_look": {"page_is_about_the_request": done, "line_pointed_at": held(spot_done, "lines", []), "acted_on": False},
            "marks": marks, "mark_count": len(marks),
            "ready": bool(all(cleared.values()) and same_page), "auto_deploy": False, "deployed": False}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station, outputs = contract.get("station_id"), contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each website step writes one file")

    def text(path: str) -> str:
        return (incoming / path).read_text(encoding="utf-8")

    def data(path: str) -> object:
        return json.loads(text(path))

    def as_json(value: object) -> str:
        return json.dumps(value, indent=1) + "\n"

    if station == "website-number-brief":
        wrote = number_brief(text("in/brief.md"))
    elif station == "website-brief-gate":
        wrote = as_json(brief_gate(text("in/brief.md"), text("out/brief.md")))
    elif station == "website-presort":
        wrote = as_json(presort(text("out/brief.md"), data("out/brief-check.json")))
    elif isinstance(station, str) and re.fullmatch(r"website-slot-0[1-7]", station):
        wrote = slot(text("out/brief.md"), data("out/presort.json"), int(station[-2:]))
    elif station == "website-plan-collect":
        wrote = as_json(collect(text("out/brief.md"), data("out/presort.json"),
                                [data("out/kind-01.json"), data("out/kind-02.json"), data("out/kind-03.json"), data("out/kind-04.json"),
                                 data("out/kind-05.json"), data("out/kind-06.json"), data("out/kind-07.json")], data("out/palette.json")))
    elif station == "website-plan-gate":
        wrote = as_json(plan_gate(text("out/brief.md"), data("out/presort.json"), data("out/plan.json")))
    elif station == "website-kit-top":
        wrote = kit(text("out/brief.md"), data("out/plan.json"), data("out/plan-check.json"), "top")
    elif station == "website-kit-about":
        wrote = kit(text("out/brief.md"), data("out/plan.json"), data("out/plan-check.json"), "about")
    elif station == "website-tidy":
        wrote = as_json(tidy(text("out/top.html"), text("out/about.html")))
    elif station == "website-write-gate":
        wrote = as_json(write_gate(text("out/brief.md"), data("out/plan.json"), text("out/kit-top.md"), text("out/kit-about.md"),
                                   data("out/sections.json")))
    elif station == "website-assemble":
        wrote = assemble(text("out/brief.md"), data("out/plan.json"), data("out/sections.json"), data("out/write-check.json"))
    elif station == "website-lint":
        wrote = as_json(lint(text("out/index.html")))
    elif station == "website-build-gate":
        wrote = as_json(build_gate(text("out/index.html"), text("out/brief.md"), data("out/plan.json"), data("out/sections.json"),
                                   data("out/lint.json")))
    elif station == "website-page-text":
        wrote = page_text(text("out/index.html"), data("out/build-check.json"))
    elif station == "website-receipt":
        wrote = as_json(receipt(text("in/task.txt"), text("out/index.html"), data("out/brief-check.json"), data("out/plan-check.json"),
                                data("out/write-check.json"), data("out/build-check.json"), data("out/spot-done.json")))
    else:
        raise ValueError("Station contract mismatch")
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(wrote, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
