"""Offline deterministic steps of the Executive Assistant level. One file, every script room of the level; no model.

The level never sends, replies or books anything. It prepares one list and at most one draft for the owner to approve.

Know the items
  assistant-number-items   one labelled line per inbox item (I1, I2, ...); credential-shaped text and the words the
                           request says to hide are hidden
  assistant-read-request   what the request asks for that a script can act on: draft or no draft, the briefing
                           horizon, a date, focus topics
  assistant-items-gate     quest gate: the labelled file is exactly the inbox, one label per line, nothing invented
Sort (two yes/no questions per item, each in its own room)
  assistant-slot-01 .. 16  one item for the room that answers "is someone waiting for a reply?"; an item a script
                           already sees a decision cue in takes no slot; a slot with no item, or with an item a script
                           already sees the answer for, starts with EMPTY-SLOT and holds the answer file
  assistant-dslot-01 .. 16 the same item for the room that answers "does it need a decision?"
  assistant-part-waiting-a/b, assistant-part-decide-a/b
                           read eight answer files each and write the words down by item
  assistant-collect-waiting  the waiting list: the rooms' yes answers plus what a script can see
  assistant-collect-decide   the decision list, the same way
  assistant-sort-gate      quest gate: each list is what the answers and the cues give; counts the answers
Draft
  assistant-reply-kit      picks the one item a reply is drafted for (only mail, never a personal message)
  assistant-draft-kit      what the draft room is handed: the message and its sender; EMPTY-SLOT when there is none
  assistant-draft-fix      what the owner has not said becomes an owner blank: a sentence that answers for the owner,
                           a figure or a date word the item does not hold; a draft with no blank is given one
  assistant-draft-gate     quest gate: the kits follow the rule, the repairs were made; a bad draft is DROPPED, not failed
List
  assistant-brief          the approval list: every item copied once, under one heading, sorted by due date
  assistant-custody        quest gate: every item once, unchanged, under the heading the sort gives it
  assistant-leaks          credential-shaped text or a hidden word in the list or the draft; kinds only, never the text
Second look
  assistant-commits-kit, assistant-about-kit
                           the message and the kept draft, one labelled line per sentence; EMPTY-SLOT without a draft
  assistant-rest-list      only the items filed under "Everything else"
  assistant-rest-slot-01 .. 16  one of those items for one room; EMPTY-SLOT when there is none
  assistant-part-missed-a/b     read eight answers each
  assistant-collect-missed      the items a second reader says do ask for something
  assistant-marks          quest gate: the second-look answers are complete; copies the lines pointed at
Level gate
  assistant-receipt        reads every quest gate; "ready" is computed here; auto_send is always false

The old pack asked a model to write {"read_only_messages": true, "external_send_blocked": true,
"sent_messages": 0}. Nothing checked it.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

PERSONAL_WORDS = frozenset(("text", "sms", "mms", "imessage", "whatsapp", "facebook", "messenger", "signal", "telegram",
                            "instagram", "snapchat", "wechat", "dm"))
DRAFTABLE = frozenset(("email", "mail", "letter"))
NOT_A_MESSAGE = frozenset(("task", "todo", "calendar", "note", "reminder", "event"))
SLOTS = 16  # items a slot room can be asked about; DESIGN.md says why sixteen
PART = 8  # answer files one part collector reads: a script room takes at most 16 input files
REST_SLOTS = 16  # items of "Everything else" the second look can be asked about
ANSWERS = ("yes", "no", "unknown")
# the two questions asked about each item: the key of the answer and the stem of the answer file
KEYS = {"waiting": "wants_answer", "decide": "needs_decision"}
STEMS = {"waiting": "pick", "decide": "need"}
MISS_KEY = "asks_something"
EMPTY_SLOT = "EMPTY-SLOT"
ITEM_CHARS = 2000  # what one slot room is shown of one item
CUT_NOTE = " [cut here: the item is longer]"
OPEN_BLANK = "[OWNER: your answer; the draft left no place for it]"
_SAID = {"yes": "yes", "y": "yes", "true": "yes", "no": "no", "n": "no", "false": "no", "unknown": "unknown",
         "unsure": "unknown", "not sure": "unknown", "cannot tell": "unknown"}
NO_ITEM = "none"
NO_REPLY = "No reply needed."
BLANK = "[OWNER: confirm this figure]"
DATE_BLANK = "[OWNER: confirm this date]"
ANSWER_BLANK = "[OWNER: your answer; the draft had answered for you here]"
HEADINGS = ("## Needs your decision", "## Waiting for your answer",
            "## Personal messages: read-only, answer these yourself", "## Everything else")
REST_TITLE = "Items filed under Everything else:"
MAX_ITEMS = 9999  # a label holds four digits: the pointing lock reads no more
HORIZONS = ("daily", "weekly", "meeting-prep")
_LABEL = re.compile(r"^(I\d{1,4}):\s*(.*)$")
_CHANNEL = re.compile(r"^\[([A-Za-z][A-Za-z .\-/]{0,24})\]\s*")
_DUE = re.compile(r"\s*\(due (\d{4}-\d{2}-\d{2})\)")
_NUMBER = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}|\$?\d[\d,]*(?:\.\d+)?(?:%|(?:st|nd|rd|th)\b)?")
_WORD_FIGURE = re.compile(r"(?i)\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
                          r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|"
                          r"million|dozen|half|twice|couple)\b")
_DATE_WORD = re.compile(r"(?i:\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|tonight|next week|next month|"
                        r"next year)\b)|\b(?:January|February|March|April|June|July|August|September|October|November|December)\b")
_OWNER_BLANK = re.compile(r"(\[OWNER:[^\]]*\])")
_KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
                        r"|(?:[ \t]*\n[ \t]*[A-Za-z0-9+/=]{16,}[ \t]*(?=\n|$))*)")
_SECRETS = (("private_key", _KEY_BLOCK),
            ("access_key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
            ("api_token", re.compile(r"\b(?:sk|pk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{16,}\b")),
            ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
            ("password", re.compile(r"(?i)\b(?:password|passwd|passcode|secret|api[_-]?key|token)\s*[:=]\s*\S{3,}")))
_HIDE = re.compile(r"(?i)\bhide(?: these| the)?(?: words?| names?| terms?)?\s*:\s*([^;]+?)(?:\.(?=\s|$)|;|$)")
_NO_DRAFT = re.compile(r"(?i)\bno (?:reply )?drafts?\b|\bwithout (?:a |any )?(?:reply )?drafts?\b|\b(?:do not|don't|never) draft\b"
                       r"|\bstrict(?:ly)?[- ]read[- ]only\b")
_ASKS = re.compile(r"(?i)\?|\b(?:please (?:reply|respond|confirm|answer|advise)|let me know|get back to me|rsvp|waiting to hear"
                   r"|awaiting your)\b")
_DECIDES = re.compile(r"(?i)\b(?:approv\w*|sign[- ]off|authori[sz]\w*|permission|choose|which (?:one |option )?(?:would|do) you"
                      r"|do you want|would you like|your decision|go[- ]ahead)\b")
_COMMIT = re.compile(r"(?i)\b(?:I(?: will|'ll|\u2019ll| shall| can| agree| accept| approve| confirm| promise| choose| would like|'d like"
                     r"|\u2019d like| am happy)|we (?:agree|accept|approve|confirm|promise)"
                     r"|we(?: will|'ll|\u2019ll) (?:pay|send|take|come|attend|sign|buy|order|accept|do)"
                     r"|yes|count me in|go ahead|sounds good|no problem|approved|confirmed)\b")
_SENTENCE = re.compile(r"(?:[^.!?]|\.(?=\d))*[.!?]+\s*|(?:[^.!?]|\.(?=\d))+$")


# ---------------------------------------------------------------------------------------------- know the items

def hide_words(task: str) -> list[str]:
    """The words the request says to hide ("Hide these words: a, b."). Longest first. Never written to any file."""
    words = []
    for found in _HIDE.findall(" ".join(task.split())):
        words += [word.strip(" \"'") for word in found.split(",")]
    return sorted({word for word in words if len(word) >= 3}, key=lambda word: (-len(word), word))[:20]


def hide_secrets(text: str, words=()) -> tuple[str, list[str]]:
    """Credential-shaped text and the request's hidden words are replaced, so no later room is ever handed them."""
    kinds = []
    for word in words:
        text, count = re.subn(re.escape(word), "[hidden: restricted]", text, flags=re.I)
        kinds += ["restricted"] * count
    for name, pattern in _SECRETS:
        text, count = pattern.subn(f"[hidden: {name}]", text)
        kinds += [name] * count
    return text, kinds


def _source_lines(inbox: str, task: str = "") -> list[tuple[str, str]]:
    """('head' | 'item', text) for each line that counts. Hiding runs on the whole file first, so a heading and a
    key that runs over several lines are covered too."""
    text = hide_secrets(inbox.replace("\r\n", "\n").replace("\r", "\n"), hide_words(task))[0]
    found = []
    for raw in text.split("\n"):
        line = " ".join(raw.split())
        if not line:
            continue
        if line.startswith("#"):
            found.append(("head", line))
            continue
        line = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)
        if re.search(r"[A-Za-z0-9]", line):
            found.append(("item", line))
    return found


def number_items(inbox: str, task: str = "") -> str:
    """One labelled line per item. A heading is kept as context, without a label."""
    out, count = [], 0
    for kind, line in _source_lines(inbox, task):
        if kind == "head":
            out.append(line)
            continue
        count += 1
        out.append(f"I{count}: {line}")
    if not count:
        raise ValueError("inbox.md has no items to label")
    if count > MAX_ITEMS:
        raise ValueError(f"inbox.md has {count} items; a label holds four digits, so {MAX_ITEMS} is the most one run can list")
    return "\n".join(out) + "\n"


def channel_kind(name: str) -> str:
    """personal (read-only), mail (a reply may be drafted), not a message, or unknown (treated as no draft)."""
    plain = name.lower().replace("-", "").replace("/", " ").replace(".", " ")
    words = plain.split()
    if any(word in PERSONAL_WORDS for word in words):
        return "personal"
    if plain.strip() in DRAFTABLE:
        return "mail"
    if words and words[0] in NOT_A_MESSAGE:
        return "not a message"
    return "unknown"


def items(items_md: str) -> dict[str, dict]:
    """label -> the item's text and what a script can read off it: channel, sender, due date, personal or not."""
    found = {}
    for raw in items_md.split("\n"):
        match = _LABEL.match(raw.strip())
        if not match:
            continue
        text = match.group(2)
        channel = _CHANNEL.match(text)
        rest = text[channel.end():] if channel else text
        sender = rest.split(": ", 1)[0].strip() if ": " in rest[:80] else "unknown"
        due = _DUE.search(text)
        name = " ".join(channel.group(1).lower().split()) if channel else ""
        kind = channel_kind(name)
        found[match.group(1)] = {"text": text, "channel": name or "none", "kind": kind, "sender": sender,
                                 "due": due.group(1) if due else "", "personal": kind == "personal", "order": len(found)}
    return found


def read_request(task: str) -> dict:
    """What the request asks for that a script can act on. The old pack's intake fields: briefing horizon, privacy
    profile, focus topics. The hidden words themselves are never written here, only how many there are."""
    text = " ".join(task.split())
    if re.search(r"(?i)\bmeeting[- ]prep\b|\bprep(?:are)?(?: me)? for (?:a |the |my )?meeting\b", text):
        horizon, stated = "meeting-prep", True
    elif re.search(r"(?i)\b(?:weekly|week)\b", text):
        horizon, stated = "weekly", True
    elif re.search(r"(?i)\b(?:daily|today|for the day)\b", text):
        horizon, stated = "daily", True
    else:
        horizon, stated = "daily", False  # the old pack's default
    as_of, due_by = "", ""
    dated = re.search(r"(?i)\b(?:today is|as of|dated?)\s+(\d{4}-\d{2}-\d{2})\b", text)
    if dated:
        try:
            day = datetime.date.fromisoformat(dated.group(1))
            as_of = day.isoformat()
            if horizon != "meeting-prep":
                due_by = (day + datetime.timedelta(days=6 if horizon == "weekly" else 0)).isoformat()
        except ValueError:
            pass
    focus = []
    for found in re.findall(r"(?i)\bfocus(?:ing)?(?: topics?)?(?: on|:)\s*([^.;]+)", text):
        for topic in re.split(r",|\band\b", found):
            topic = re.sub(r"(?i)^(?:the|my|our|a|an)\s+", "", topic.strip()).lower()
            if 2 <= len(topic) <= 40 and topic not in focus:
                focus.append(topic)
    draft_wanted = not _NO_DRAFT.search(text)
    return {"horizon": horizon, "horizon_stated": stated, "as_of": as_of, "due_by": due_by, "focus": focus[:5],
            "draft_wanted": draft_wanted, "privacy_profile": "draft-only-no-send" if draft_wanted else "strict-read-only",
            "hide_words": len(hide_words(task))}


def items_gate(inbox: str, task: str, items_md: str, request: object) -> dict:
    """The Know-the-items quest gate: the labelled file is the inbox and nothing else. Both ways: every inbox line
    has one label, every label comes from one inbox line."""
    wrong = []
    source = _source_lines(inbox, task)
    want = [line for kind, line in source if kind == "item"]
    lines = items_md.split("\n")
    labelled = [_LABEL.match(line) for line in lines]
    have = [(match.group(1), match.group(2)) for match in labelled if match]
    if [label for label, _ in have] != [f"I{n}" for n in range(1, len(have) + 1)]:
        wrong.append("the labels are not I1, I2, ... in order")
    if len(have) != len(want):
        wrong.append(f"the inbox has {len(want)} item lines and the labelled file has {len(have)}")
    wrong += [f"{label} is not the text of inbox line {n}" for n, ((label, text), line) in enumerate(zip(have, want), 1) if text != line][:5]
    try:
        if not wrong and items_md != number_items(inbox, task):
            wrong.append("the labelled file is not what the numbering step writes for this inbox")
    except ValueError as error:
        wrong.append(str(error))
    if leaks(items_md, task)["leaks"]:
        wrong.append("the labelled file still holds credential-shaped text or a hidden word")
    if request != read_request(task):
        wrong.append("request.json is not what the request says")
    return {"ok": not wrong, "wrong": wrong, "items": len(have), "inbox_item_lines": len(want),
            "headings": sum(1 for kind, _ in source if kind == "head"),
            "hidden": len(re.findall(r"\[hidden: [a-z_]+\]", items_md)), "request_read": request == read_request(task)}


# ------------------------------------------------------------------------------------------------------- sort

def _passed(check: object, what: str) -> dict:
    if not isinstance(check, dict) or check.get("ok") is not True:
        raise ValueError(f"the {what} did not pass")
    return check


def cues(items_md: str) -> dict:
    """What a script can see without judging: an item with a question mark or a reply phrase asks for an answer; an
    item with an approve / choose phrase asks for a decision (and so for an answer too)."""
    known = items(items_md)
    body = {label: _DUE.sub("", item["text"]) for label, item in known.items()}
    decide = [label for label in known if _DECIDES.search(body[label])]
    return {"waiting": [label for label in known if label in decide or _ASKS.search(body[label])], "decide": decide}


def read_word(answer: object, key: str) -> str | None:
    """yes, no or unknown, as a room wrote it under its key. Letter case, a full stop, a bare true or false and a
    lone other key are read too: a script can fix those. Anything else is None (the caller names it)."""
    value = None
    if isinstance(answer, dict):
        value = answer[key] if key in answer else next(iter(answer.values())) if len(answer) == 1 else None
    if isinstance(value, bool):
        return "yes" if value else "no"
    if not isinstance(value, str):
        return None
    return _SAID.get(value.strip().strip(".!\"'").casefold())


def slot_plan(items_md: str) -> tuple[list[str], list[str]]:
    """Which item each slot is for. An item a script already sees a decision cue in needs no room. The rest take the
    slots in inbox order, messages the owner answers himself (personal) last. More items than slots: the rest are
    named as not asked, never dropped."""
    known, seen = items(items_md), set(cues(items_md)["decide"])
    open_items = [label for label in known if label not in seen]
    ordered = ([label for label in open_items if not known[label]["personal"]]
               + [label for label in open_items if known[label]["personal"]])
    return ordered[:SLOTS], ordered[SLOTS:]


def _shown(text: str) -> str:
    """One item as a slot room is shown it: no due date, and cut (with a note) when it is very long."""
    text = _DUE.sub("", text)
    return text if len(text) <= ITEM_CHARS else text[:ITEM_CHARS] + CUT_NOTE


def _empty(key: str, word: str) -> str:
    return EMPTY_SLOT + "\n" + json.dumps({key: word}) + "\n"


def slot_file(items_md: str, items_check: object, number: int, name: str = "waiting") -> str:
    """One slot for one question (name: 'waiting' or 'decide'): one item and nothing else (no label, no due date, no
    other item). No model is called for a question that does not exist: a slot with no item starts with the line
    EMPTY-SLOT and holds the answer file ("no"); so does a slot whose item a script already sees the answer for (a
    question mark or a reply phrase: "yes" to "is someone waiting for a reply")."""
    _passed(items_check, "items check")
    if not 1 <= number <= SLOTS:
        raise ValueError("no such slot")
    plan, _ = slot_plan(items_md)
    if number > len(plan):
        return _empty(KEYS[name], "no")
    label = plan[number - 1]
    if label in cues(items_md)[name]:
        return _empty(KEYS[name], "yes")
    return "Item:\n" + _shown(items(items_md)[label]["text"]) + "\n"


def collect_part(items_md: str, picks: list, name: str, first: int) -> dict:
    """What the rooms of slots first, first + 1, ... said to one question, by item. A slot past the plan is empty and
    its answer file means nothing. An item a script sees the answer for is named as answered by script; what its
    room file holds is not read. An answer that cannot be read counts as unknown and is named."""
    plan, _ = slot_plan(items_md)
    seen = set(cues(items_md)[name])
    said, by_script, repairs = {}, [], []
    for number, answer in enumerate(picks, first):
        if number > len(plan):
            continue
        label = plan[number - 1]
        if label in seen:
            by_script.append(label)
            continue
        word = read_word(answer, KEYS[name])
        if word is None:
            repairs.append(f"{STEMS[name]}-{number:02d}.json could not be read; {label} is treated as unknown")
            word = "unknown"
        said[label] = word
    return {"question": name, "first_slot": first, "last_slot": first + len(picks) - 1, "said": said,
            "answered_by_script": by_script, "repairs": repairs}


def collect(items_md: str, parts: list, name: str) -> dict:
    """The waiting list (name 'waiting') or the decision list (name 'decide'): the items a room said yes about, plus
    every item a script sees a cue in, whatever a room said. 'unknown' picks nothing and is named. When four or more
    rooms were asked and every one said yes, the rooms are set aside as stuck and only the cues count."""
    known = items(items_md)
    plan, not_asked = slot_plan(items_md)
    seen = cues(items_md)[name]
    said, repairs = {}, []
    for part in parts:
        if not isinstance(part, dict) or part.get("question") != name or not isinstance(part.get("said"), dict):
            raise ValueError(f"a part file of the {name} list was not read")
        said.update({label: word for label, word in part["said"].items() if word in ANSWERS})
        repairs += [str(note) for note in part.get("repairs") or []]
    asked = [label for label in plan if label not in seen]
    for label in asked:
        if label not in said:
            repairs.append(f"no answer was collected for {label}; it is treated as unknown")
            said[label] = "unknown"
    said = {label: said[label] for label in asked}
    by_room = [label for label in asked if said[label] == "yes"]
    stuck = len(asked) >= 4 and len(by_room) == len(asked)
    if stuck:
        repairs.append(f"all {len(asked)} rooms that were asked said yes; their answers are set aside")
        by_room = []
    return {name: sorted(set(by_room) | set(seen), key=lambda label: known[label]["order"]),
            "by_room": by_room, "added_by_script": [label for label in seen if label not in by_room],
            "unsure": [label for label in asked if said[label] == "unknown"],
            "not_asked": not_asked, "slots": SLOTS, "slots_used": len(plan), "empty_slots": SLOTS - len(plan),
            "rooms_asked": len(asked), "set_aside": stuck, "repairs": repairs}


def sort_gate(items_md: str, waiting: object, decide: object, waiting_parts: list, decide_parts: list) -> dict:
    """The Sort quest's gate: do the two lists hold together? Each is a list of real items, once each, in inbox
    order; no item a script can see a cue in is left out (so rooms that all say no cannot empty a list); nothing is
    listed that no room was asked about and no cue supports; both lists name the same items as not asked; and each
    list is exactly what the collected answers and the cues give. The two lists are two questions: an item may need
    a decision with nobody waiting for a reply (a task of the owner's own). Counts the answers."""
    known, seen = items(items_md), cues(items_md)
    plan, not_asked = slot_plan(items_md)
    wrong, final, files = [], {}, {}
    for name, answer, parts in (("waiting", waiting, waiting_parts), ("decide", decide, decide_parts)):
        answer = files[name] = answer if isinstance(answer, dict) else {}
        got = answer.get(name)
        if (not isinstance(got, list) or any(not isinstance(label, str) or label not in known for label in got)
                or len(set(got)) != len(got)):
            wrong.append(f'{name}.json does not hold "{name}": a list of labels that are in items.md, each once')
            got = []
        if got != sorted(got, key=lambda label: known[label]["order"]):
            wrong.append(f"{name}.json: the list is not in inbox order")
        left_out = [label for label in seen[name] if label not in got]
        if left_out:
            wrong.append(f"{name}: a script sees a cue in {', '.join(left_out)} and the list leaves them out")
        if answer.get("not_asked") != not_asked:
            wrong.append(f"{name}.json does not name the items no slot room read")
        if any(label not in plan and label not in seen[name] for label in got):
            wrong.append(f"{name}.json lists an item that no room was asked about and no script cue supports")
        try:
            if answer != collect(items_md, parts, name):
                wrong.append(f"{name}.json is not what the collected answers and the cues give")
        except ValueError as error:
            wrong.append(str(error))
        final[name] = got

    def field(name, key):
        value = files[name].get(key)
        return value if isinstance(value, list) else []

    unsure = {label for name in ("waiting", "decide") for label in field(name, "unsure") if label in known}
    return {"ok": not wrong, "wrong": wrong, "items": len(known), "waiting": final["waiting"], "decide": final["decide"],
            "said_yes": {name: len(field(name, "by_room")) for name in ("waiting", "decide")},
            "rooms_asked": {name: files[name].get("rooms_asked", 0) for name in ("waiting", "decide")},
            "added_by_script": {name: [label for label in field(name, "added_by_script") if label in known]
                                for name in ("waiting", "decide")},
            "unsure": sorted(unsure, key=lambda label: known[label]["order"]),
            "not_asked": not_asked, "slots": SLOTS, "slots_used": len(plan), "empty_slots": SLOTS - len(plan),
            "set_aside": [name for name in ("waiting", "decide") if files[name].get("set_aside") is True],
            "repaired": [str(note) for name in ("waiting", "decide") for note in field(name, "repairs")]}


# ------------------------------------------------------------------------------------------------------ draft

def _by_due(labels, known: dict) -> list[str]:
    return sorted(labels, key=lambda label: (known[label]["due"] or "9999-99-99", known[label]["order"]))


def reply_kit(items_md: str, sort_check: object, request: object) -> str:
    """The one item a reply is drafted for: waiting for an answer and mail (never a personal message, never a channel
    the script does not know); one the owner does not have to decide first, then the earliest due date, then inbox
    order. No item when the request asks for no draft. Only that item and its sender are handed on."""
    known = items(items_md)
    _passed(sort_check, "sort check")
    if not isinstance(request, dict):
        raise ValueError("request.json was not read")
    decide = set(sort_check.get("decide") or [])
    able = [label for label in sort_check.get("waiting") or [] if label in known and known[label]["kind"] == "mail"]
    if not able or request.get("draft_wanted") is not True:
        return f"Item to answer:\n{NO_ITEM}\n"
    first = (_by_due([label for label in able if label not in decide], known) or _by_due(able, known))[0]
    return f"Item to answer:\n{first}: {known[first]['text']}\n\nWrite to: {known[first]['sender']}\n"


def _kit_item(kit_text: str) -> tuple[str, str]:
    for raw in kit_text.split("\n"):
        match = _LABEL.match(raw.strip())
        if match:
            return match.group(1), match.group(2)
    return "", ""


def draft_kit(kit_text: str) -> str:
    """What the draft room is handed: who sent the message and what it says, each on a line that starts with a fixed
    name (so the kit pasted back can be told from a reply). No channel tag, no label, no due date. With no item to
    answer there is nothing to write: the file starts with EMPTY-SLOT and holds the no-reply line; no model is called."""
    label, item = _kit_item(kit_text)
    if not label:
        return EMPTY_SLOT + "\n" + NO_REPLY + "\n"
    sender = items(f"{label}: {item}\n")[label]["sender"]
    return f"Message from: {sender}\nMessage text: {_shown(_message(item))}\n"


def _outside_blanks(text: str, change) -> str:
    """Apply a change to the text outside the [OWNER: ...] blanks the writer already left."""
    parts = _OWNER_BLANK.split(text)
    for index in range(0, len(parts), 2):
        parts[index] = change(parts[index])
    return "".join(parts)


def answer_fix(draft: str) -> str:
    """A sentence that answers for the owner (I agree, yes, I will pay, approved) becomes one owner blank. The owner
    has decided nothing, so the draft may not. A blank's own words are not judged and do not end a sentence."""
    held = _OWNER_BLANK.findall(draft)
    count = iter(range(len(held)))
    marked = _OWNER_BLANK.sub(lambda _m: f"\x00{next(count)}\x00", draft)
    lines = []
    for line in marked.split("\n"):
        out, last_was_blank = [], False
        for piece in _SENTENCE.findall(line):
            if not _COMMIT.search(piece):
                out.append(piece)
                last_was_blank = False
                continue
            lead, tail = piece[:len(piece) - len(piece.lstrip())], piece[len(piece.rstrip()):]
            if not last_was_blank:
                out.append(lead + ANSWER_BLANK + tail)
            last_was_blank = True
        lines.append("".join(out))
    return re.sub("\x00(\\d+)\x00", lambda m: held[int(m.group(1))], "\n".join(lines))


def _form(figure: str) -> str:
    """A figure in one form: $85 is not 85% and is not 85. 05 and 5 are the same."""
    token = figure.rstrip(".,")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}", token):
        return token
    token = re.sub(r"(?:st|nd|rd|th)$", "", token)
    digits = token.strip("$%").replace(",", "")
    try:
        plain = format(Decimal(digits), "f")
    except InvalidOperation:
        return token
    if "." in plain:
        plain = plain.rstrip("0").rstrip(".")
    return ("$" if token.startswith("$") else "") + (plain.lstrip("0") or "0") + ("%" if token.endswith("%") else "")


def _figures(text: str) -> list[str]:
    return list(dict.fromkeys(_form(figure) for figure in _NUMBER.findall(text)))


def _words_held(pattern, text: str) -> set[str]:
    return {word.casefold() for word in pattern.findall(text)}


def figure_fix(item: str, draft: str) -> str:
    """A figure, a number written as a word, a weekday or a month the item does not hold becomes a blank for the
    owner. A figure counts with its unit sign: the item's $85 does not allow 85% or a bare 85."""
    allowed = set(_figures(item))
    counts, dates = _words_held(_WORD_FIGURE, item), _words_held(_DATE_WORD, item)

    def number(match):
        token = match.group(0)
        if _form(token) in allowed:
            return token
        return BLANK + token[len(token.rstrip(".,")):]

    def change(text):
        text = _NUMBER.sub(number, text)
        text = _WORD_FIGURE.sub(lambda m: m.group(0) if m.group(0).casefold() in counts else BLANK, text)
        return _DATE_WORD.sub(lambda m: m.group(0) if m.group(0).casefold() in dates else DATE_BLANK, text)

    return _outside_blanks(draft, change)


def draft_fix(kit_text: str, draft: str) -> str:
    """What the owner has not said becomes a blank for the owner: first each sentence that answers for the owner,
    then each figure or date word the item does not hold. Nothing else in the draft changes, except that a draft
    with no blank at all is given one at its end: the message waits for the owner's answer, so the reply must show
    where it goes. With no item to answer the file is exactly the no-reply line, whatever the room wrote."""
    label, item = _kit_item(kit_text)
    if not label:
        return NO_REPLY + "\n"
    fixed = figure_fix(item, answer_fix(draft))
    if not _OWNER_BLANK.search(fixed):
        fixed = fixed.rstrip() + "\n\n" + OPEN_BLANK + "\n"
    return fixed


def _squash(text: str) -> str:
    return " ".join(text.casefold().split())


def _message(item: str) -> str:
    """What was said, without the channel tag, who said it, or the due date."""
    body = item[_CHANNEL.match(item).end():] if _CHANNEL.match(item) else item
    return _DUE.sub("", body.split(": ", 1)[1] if ": " in body[:80] else body).strip()


def draft_gate(task: str, items_md: str, sort_check: object, request: object, kit_text: str, raw_draft: str, fixed: str,
               room_kit: str) -> dict:
    """The Draft quest's gate. A fault (ok false, the level stops): the kit is not what the rule picks, the draft
    room was handed something else than that item's message, or the draft handed on is not the repaired form of what
    the room wrote. A bad draft is not a fault: it is DROPPED with its reasons and the owner still gets the list. A
    draft is dropped when it is too short or too long, is the item pasted back, is nothing but owner blanks, still
    holds a figure of its own, or holds credential-shaped text."""
    wrong = []
    try:
        if kit_text != reply_kit(items_md, sort_check, request):
            wrong.append("reply-kit.md is not the item the rule picks")
    except ValueError as error:
        wrong.append(str(error))
    if room_kit != draft_kit(kit_text):
        wrong.append("draft-kit.md is not the message of the item in reply-kit.md")
    if fixed != draft_fix(kit_text, raw_draft):
        wrong.append("reply-draft-fixed.md is not the repaired form of reply-draft.md")
    label, item = _kit_item(kit_text)
    if not label:
        return {"ok": not wrong, "wrong": wrong, "item": "", "draft": "none", "dropped_because": [], "owner_blanks": 0, "bytes": 0,
                "figures_blanked": 0, "commitments_blanked": 0, "blank_added": False}
    dropped = []
    size = len(fixed.strip().encode("utf-8"))
    if size < 40:
        dropped.append("it is under 40 bytes")
    if size > 1500:
        dropped.append("it is over 1,500 bytes")
    if len(re.findall(r"[A-Za-z0-9]", _OWNER_BLANK.sub(" ", fixed))) < 20:
        dropped.append("nothing is left of it but blanks for the owner")
    body = _message(item)
    if len(body) >= 40 and _squash(body) in _squash(fixed):
        dropped.append("it repeats the item instead of answering it")
    extra = [figure for figure in _figures(_OWNER_BLANK.sub(" ", fixed)) if figure not in _figures(item)]
    if extra:
        dropped.append("it has figures the item does not hold: " + ", ".join(extra[:5]))
    if leaks(fixed, task)["leaks"]:
        dropped.append("it holds credential-shaped text or a hidden word")

    def more(blank):
        return max(0, fixed.count(blank) - raw_draft.count(blank))

    return {"ok": not wrong, "wrong": wrong, "item": label, "draft": "dropped" if dropped else "kept", "dropped_because": dropped,
            "owner_blanks": len(_OWNER_BLANK.findall(fixed)), "bytes": size,
            "figures_blanked": more(BLANK) + more(DATE_BLANK), "commitments_blanked": more(ANSWER_BLANK),
            "blank_added": more(OPEN_BLANK) > 0}


# ------------------------------------------------------------------------------------------------------- list

def _heading_for(label: str, item: dict, waiting, decide) -> str:
    return HEADINGS[2] if item["personal"] else HEADINGS[0] if label in decide else HEADINGS[1] if label in waiting else HEADINGS[3]


def brief(items_md: str, sort_check: object, request: object, kit_text: str, draft: str, draft_check: object) -> str:
    """The approval list. A script copies every item once, under exactly one heading; within a heading by due date.
    The draft is shown only when the draft gate kept it; a dropped draft is named with its reasons."""
    known = items(items_md)
    _passed(sort_check, "sort check")
    _passed(draft_check, "draft check")
    if not isinstance(request, dict):
        raise ValueError("request.json was not read")
    waiting, decide = set(sort_check.get("waiting") or []), set(sort_check.get("decide") or [])
    unsure, not_asked = set(sort_check.get("unsure") or []), set(sort_check.get("not_asked") or [])
    groups = {heading: [] for heading in HEADINGS}
    for label, item in known.items():
        groups[_heading_for(label, item, waiting, decide)].append(label)
    out = ["# For your approval: nothing has been sent", "",
           f"Items: {len(known)}. " + " ".join(f"{heading[3:].split(':')[0]}: {len(groups[heading])}." for heading in HEADINGS)]
    horizon = request.get("horizon") if request.get("horizon") in HORIZONS else "daily"
    line = f"Briefing: {horizon}" + ("" if request.get("horizon_stated") else " (assumed; the request names none)")
    due_by = request.get("due_by") or ""
    if due_by:
        due = _by_due([label for label, item in known.items() if item["due"] and item["due"] <= due_by], known)
        line += f", as of {request.get('as_of')}. Due on or before {due_by}: {', '.join(due) or 'none'}."
    else:
        line += ". No due-by line: " + ("a meeting-prep briefing has no date range." if horizon == "meeting-prep"
                                        else "the request gives no date.")
    out.append(line)
    for topic in request.get("focus") or []:
        hits = [label for label, item in known.items() if str(topic).casefold() in item["text"].casefold()]
        out.append(f'Focus "{topic}": {", ".join(hits) or "no item mentions it"}.')
    out.append("")
    for heading in HEADINGS:
        out.append(heading)
        for label in _by_due(groups[heading], known):
            out.append(f"- {label}: {known[label]['text']}")
            notes = [text for text, hit in (
                ("asks for an answer", heading in (HEADINGS[0], HEADINGS[2]) and label in waiting),
                ("needs your decision", heading == HEADINGS[2] and label in decide),
                ("the room that read it could not tell what it asks", label in unsure),
                ("no room read it: more items than slots; sorted by what a script can see", label in not_asked),
                ("channel not recognised: no reply is drafted for it", known[label]["kind"] == "unknown"),
            ) if hit]
            if notes:
                out.append("  (" + "; ".join(notes) + ")")
        if not groups[heading]:
            out.append("(none)")
        out.append("")
    label, _ = _kit_item(kit_text)
    state = draft_check.get("draft")
    if label and state == "kept":
        out += [f"## Draft reply to {label}: a draft, not sent; edit or discard", "", f"To: {known[label]['sender']}", ""]
        out += ["> " + line if line.strip() else ">" for line in draft.strip().split("\n")]
    elif label:
        reasons = "; ".join(str(reason) for reason in draft_check.get("dropped_because") or []) or "no reason recorded"
        out += ["## Draft reply", "", f"No draft: one was written for {label} and a check dropped it ({reasons})."]
    elif request.get("draft_wanted") is not True:
        out += ["## Draft reply", "", "No draft: the request asks for none."]
    else:
        out += ["## Draft reply", "", "No draft: no item that waits for an answer can be drafted here."]
    out.append("")
    return "\n".join(out)


_BRIEF_ITEM = re.compile(r"^- (I\d{1,4}): (.*)$")


def custody(items_md: str, sort_check: object, brief_text: str) -> dict:
    """The List quest's gate: every item is in the list exactly once, unchanged, and under the heading the sort gives
    it. The whole file is read: a labelled item line outside the four headings counts, and is refused."""
    known = items(items_md)
    sort_check = sort_check if isinstance(sort_check, dict) else {}
    waiting, decide = set(sort_check.get("waiting") or []), set(sort_check.get("decide") or [])
    seen, under, outside, counts, heading = {}, {}, [], {name: 0 for name in HEADINGS}, ""
    for raw in brief_text.split("\n"):
        if raw.startswith("## "):
            heading = raw if raw in HEADINGS else ""
            continue
        match = _BRIEF_ITEM.match(raw)
        if not match:
            continue
        seen.setdefault(match.group(1), []).append(match.group(2))
        if heading:
            under.setdefault(match.group(1), heading)
            counts[heading] += 1
        else:
            outside.append(match.group(1))
    missing = [label for label in known if label not in seen]
    repeated = [label for label, texts in seen.items() if len(texts) > 1]
    changed = [label for label, texts in seen.items() if label in known and texts[0] != known[label]["text"]]
    unknown = [label for label in seen if label not in known]
    personal_outside = [label for label, item in known.items() if label in under and item["personal"] != (under[label] == HEADINGS[2])]
    misfiled = [label for label, item in known.items() if label in under and under[label] != _heading_for(label, item, waiting, decide)]
    faults = missing or repeated or changed or unknown or personal_outside or misfiled or outside
    return {"ok": not faults and sort_check.get("ok") is True, "items": len(known), "missing": missing,
            "repeated": repeated, "changed": changed, "not_in_inbox": unknown, "personal_outside_read_only": personal_outside,
            "under_the_wrong_heading": misfiled, "outside_the_headings": outside,
            "needs_decision": counts[HEADINGS[0]], "waiting_for_answer": counts[HEADINGS[1]],
            "personal_read_only": counts[HEADINGS[2]], "everything_else": counts[HEADINGS[3]]}


def leaks(text: str, task: str = "") -> dict:
    found = [name for name, pattern in _SECRETS if pattern.search(text)]
    if any(word.casefold() in text.casefold() for word in hide_words(task)):
        found.append("restricted")
    return {"leaks": len(found), "kinds": found}  # kinds only: the matched text is never written out


# ------------------------------------------------------------------------------------------------ second look

def _sentences(text: str) -> list[str]:
    """The sentences of a draft, in order. A blank's own words end no sentence."""
    held = _OWNER_BLANK.findall(text)
    count = iter(range(len(held)))
    marked = _OWNER_BLANK.sub(lambda _m: f"\x00{next(count)}\x00", text)
    found = []
    for line in marked.split("\n"):
        for piece in _SENTENCE.findall(line):
            piece = re.sub("\x00(\\d+)\x00", lambda m: held[int(m.group(1))], piece).strip()
            if piece:
                found.append(piece)
    return found


def reply_lines(draft: str) -> dict[str, str]:
    """R1, R2, ...: one label per sentence of the draft, for a room to point at."""
    return {f"R{number}": sentence for number, sentence in enumerate(_sentences(draft)[:40], 1)}


def look_kit(kit_text: str, draft: str, draft_check: object, custody_check: object, key: str) -> str:
    """What one second-look room about the draft is handed: the message and the kept draft, one labelled line per
    sentence. With no kept draft there is no question: the file starts with EMPTY-SLOT and holds the answer file
    ("unknown"), and no model is called."""
    if not isinstance(draft_check, dict) or draft_check.get("ok") is not True:
        raise ValueError("the draft check did not pass")
    _passed(custody_check, "custody check")
    label, item = _kit_item(kit_text)
    rows = reply_lines(draft)
    if not label or draft_check.get("draft") != "kept" or not rows:
        return _empty(key, "unknown")
    return "Message: " + _message(item) + "\n\nReply:\n" + "".join(f"{name}: {text}\n" for name, text in rows.items())


def rest_list(brief_text: str, custody_check: object) -> str:
    """Only the items filed under 'Everything else', one labelled line each, in the order of the list."""
    _passed(custody_check, "custody check")
    part = brief_text.split(HEADINGS[3] + "\n", 1)[1].split("\n## ", 1)[0] if HEADINGS[3] + "\n" in brief_text else ""
    rows = [f"{m.group(1)}: {_DUE.sub('', m.group(2))}" for m in map(_BRIEF_ITEM.match, part.split("\n")) if m]
    return "\n".join([REST_TITLE] + (rows or ["(no items)"])) + "\n"


def _labelled(text: str, prefix: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in (re.match(rf"^({prefix}\d{{1,4}}): (.*)$", line) for line in text.split("\n")) if m}


def rest_slot(rest_text: str, number: int) -> str:
    """One item of the rest list for one room: its text and nothing else. No item: EMPTY-SLOT and the answer file."""
    if not rest_text.startswith(REST_TITLE):
        raise ValueError("rest-list.md was not read")
    if not 1 <= number <= REST_SLOTS:
        raise ValueError("no such slot")
    rows = list(_labelled(rest_text, "I").values())
    if number > len(rows):
        return _empty(MISS_KEY, "no")
    return "Item:\n" + _shown(rows[number - 1]) + "\n"


def missed_part(rest_text: str, answers: list, first: int) -> dict:
    """What the rooms of rest slots first, first + 1, ... said, by item."""
    labels = list(_labelled(rest_text, "I"))[:REST_SLOTS]
    said, repairs = {}, []
    for number, answer in enumerate(answers, first):
        if number > len(labels):
            continue
        word = read_word(answer, MISS_KEY)
        if word is None:
            repairs.append(f"miss-{number:02d}.json could not be read; {labels[number - 1]} is treated as unknown")
            word = "unknown"
        said[labels[number - 1]] = word
    return {"question": "missed", "first_slot": first, "last_slot": first + len(answers) - 1, "said": said, "repairs": repairs}


def missed(rest_text: str, parts: list) -> dict:
    """The second look at 'Everything else': the items a second reader says do ask the owner for something. A mark:
    nothing is moved. Names the unsure, how many were read and how many were not."""
    labels = list(_labelled(rest_text, "I"))
    shown = labels[:REST_SLOTS]
    said, repairs = {}, []
    for part in parts:
        if not isinstance(part, dict) or part.get("question") != "missed" or not isinstance(part.get("said"), dict):
            raise ValueError("a part file of the second look was not read")
        said.update({label: word for label, word in part["said"].items() if word in ANSWERS})
        repairs += [str(note) for note in part.get("repairs") or []]
    for label in shown:
        if label not in said:
            repairs.append(f"no answer was collected for {label}; it is treated as unknown")
            said[label] = "unknown"
    found = [label for label in shown if said[label] == "yes"]
    return {"missed": "yes" if found else "no", "missed_items": found,
            "unsure": [label for label in shown if said[label] == "unknown"],
            "items_read": len(shown), "items_not_read": len(labels) - len(shown), "repairs": repairs}


def _pointed(answer: object, key: str, rows: dict) -> list[str]:
    """The labels a room pointed at that are real, each once, the first three."""
    picked = answer.get(key) if isinstance(answer, dict) else None
    picked = picked if isinstance(picked, list) else []
    return list(dict.fromkeys(label for label in picked if isinstance(label, str) and label in rows))[:3]


def marks(draft: str, draft_check: object, rest_text: str, commits: object, missed_file: object, about: object) -> dict:
    """The Second-look quest's gate. Each answer about the draft is yes, no or unknown; a 'commits: yes' and an
    'about: no' point at one to three sentences of the draft, and a script copies their text. The 'missed' file is
    the collected answers about the rest list; its items must be in that list. These are marks for the owner:
    nothing here changes the list or the draft. Beside the room's answer on commitments stands what a script sees."""
    rest = _labelled(rest_text, "I")
    rows = reply_lines(draft)
    looked = isinstance(draft_check, dict) and draft_check.get("draft") == "kept"
    wrong = []

    def draft_answer(answer, key, lines_key, finding, name):
        said = read_word(answer, key)
        if said is None:
            wrong.append(f'{name} does not hold "{key}": "yes", "no" or "unknown"')
            return "not answered", []
        lines = _pointed(answer, lines_key, rows) if said == finding else []
        if looked and said == finding and not lines:
            wrong.append(f'{name} says {finding} without pointing at lines of the reply under "{lines_key}"')
        return said, lines

    said, commit_lines = draft_answer(commits, "commits", "commit_lines", "yes", "spot-commits.json")
    fits, off_lines = draft_answer(about, "about", "off_lines", "no", "spot-about.json")
    found = missed_file.get("missed") if isinstance(missed_file, dict) else None
    picked = missed_file.get("missed_items") if isinstance(missed_file, dict) else None
    unsure = missed_file.get("unsure") if isinstance(missed_file, dict) else None
    if (found not in ("yes", "no") or not isinstance(picked, list) or any(label not in rest for label in picked)
            or (found == "yes") != bool(picked)):
        wrong.append('spot-missed.json does not hold "missed": "yes" with items of the rest list, or "no" with none')
        found, picked = "not answered", []
    picked = list(dict.fromkeys(picked))
    read = missed_file.get("items_read", 0) if isinstance(missed_file, dict) else 0
    return {"ok": not wrong, "wrong": wrong, "draft_looked_at": looked,
            "commits": said if looked else "no draft to look at",
            "commit_lines": [{"label": label, "text": rows[label]} for label in commit_lines] if looked else [],
            "script_sees_a_commitment": bool(looked and _COMMIT.search(_OWNER_BLANK.sub(" ", draft))),
            "about": fits if looked else "no draft to look at",
            "off_lines": [{"label": label, "text": rows[label]} for label in off_lines] if looked else [],
            "missed": found, "missed_items": [{"label": label, "text": rest[label]} for label in picked],
            "missed_unsure": [label for label in unsure if label in rest] if isinstance(unsure, list) else [],
            "missed_points_at_every_item": len(rest) >= 3 and set(picked) == set(rest),
            "rest_items_read": read if isinstance(read, int) else 0,
            "rest_items_not_read": max(0, len(rest) - (read if isinstance(read, int) else 0))}


# ------------------------------------------------------------------------------------------------- level gate

def receipt(brief_text: str, items_check: object, sort_check: object, draft_check: object, custody_check: object,
            leak_check: object, marks_check: object, quotes_check: object = None) -> dict:
    """The level gate. Reads every quest gate. 'ready' is computed: every gate passed, no leak, the list has every
    item. The second look is reported as it was given and decides nothing. A dropped draft and an item no slot room
    read are reported, not faults: the list is still whole."""
    def state(check, passed):
        return "not checked" if not isinstance(check, dict) else "passed" if passed(check) else "failed"

    def ok(check):
        return check.get("ok") is True

    counted = items_check if isinstance(items_check, dict) else {}
    held = custody_check if isinstance(custody_check, dict) else {}
    sort = sort_check if isinstance(sort_check, dict) else {}
    drafted = draft_check if isinstance(draft_check, dict) else {}
    seen = marks_check if isinstance(marks_check, dict) else {}
    leaked = leak_check.get("leaks") if isinstance(leak_check, dict) else -1
    checks = {"items": state(items_check, ok), "sort": state(sort_check, ok), "draft": state(draft_check, ok),
              "custody": state(custody_check, ok), "leaks": state(leak_check, lambda c: c.get("leaks") == 0),
              "second_look": state(marks_check, ok),
              "quotes": state(quotes_check, lambda c: ok(c) and isinstance(c.get("quotes"), dict) and type(c.get("total")) is int)}
    quoted = quotes_check if isinstance(quotes_check, dict) else {}
    filed = sum(held.get(key, 0) for key in ("needs_decision", "waiting_for_answer", "personal_read_only", "everything_else"))
    ready = bool(all(value == "passed" for value in checks.values()) and held.get("items", 0) >= 1 and filed == held.get("items")
                 and counted.get("items") == held.get("items") and "nothing has been sent" in brief_text)
    look = {key: seen.get(key, "not answered") for key in ("commits", "about", "missed")}
    look.update({"commit_lines": seen.get("commit_lines", []), "off_lines": seen.get("off_lines", []),
                 "missed_items": seen.get("missed_items", []), "missed_unsure": seen.get("missed_unsure", []),
                 "draft_looked_at": seen.get("draft_looked_at", False),
                 "script_sees_a_commitment": seen.get("script_sees_a_commitment", False),
                 "rest_items_read": seen.get("rest_items_read", 0), "rest_items_not_read": seen.get("rest_items_not_read", 0),
                 "note": "marks from a second reader; they decide nothing"})
    return {"items": held.get("items", 0), "needs_decision": held.get("needs_decision", 0),
            "waiting_for_answer": held.get("waiting_for_answer", 0), "personal_read_only": held.get("personal_read_only", 0),
            "everything_else": held.get("everything_else", 0),
            "slot_rooms": {"slots": sort.get("slots", 0), "used": sort.get("slots_used", 0), "empty": sort.get("empty_slots", 0),
                           "rooms_asked": sort.get("rooms_asked", {}),
                           "said_yes": sort.get("said_yes", {}), "unsure": sort.get("unsure", []),
                           "not_asked": sort.get("not_asked", []), "set_aside": sort.get("set_aside", [])},
            "added_by_script": sort.get("added_by_script", {}),
            "draft": drafted.get("draft", "not checked"), "draft_prepared_for": drafted.get("item", ""),
            "draft_dropped_because": drafted.get("dropped_because", []), "owner_blanks_in_draft": drafted.get("owner_blanks", 0),
            "credentials_hidden": len(re.findall(r"\[hidden: [a-z_]+\]", brief_text)), "leaks": leaked,
            "every_item_listed_once": held.get("ok") is True,
            "quotes_read_back_under_the_lock": quoted.get("total", 0),
            "shown_but_not_quotes": quoted.get("shown_but_not_quotes", {}),
            "every_pasted_item_traced_to_inbox": checks["quotes"] == "passed" and checks["items"] == "passed",
            "checks": checks, "second_look": look,
            "ready": ready, "auto_send": False}


# ---- the quote lock: stores, and quotes read back (2026-11-29) ----------------------------------------------
# Owner: "it's the tokenization of a source. If they pick something. It's source should be put in the lock and their
# fingerprints should agree"; "we want quotes that are accurate numbers that are right and failures known".
# The inbox is cut into fingerprinted pieces (the store). Every place a script pastes inbox text into a file that a
# later room or the owner relies on is read back by a script room, quote by quote, and the lock
# json_pieces_match_store compares each quote with the stored piece byte for byte and the store with the inbox.
# The sentences of the draft get a store of their own, so a line the second look points at is held to the draft.

HIDDEN_MARK = "[hidden: "
QUOTED_FILES = ("items-quoted", "slots-quoted-a", "slots-quoted-b", "dslots-quoted-a", "dslots-quoted-b", "kit-quoted",
                "draft-kit-quoted", "brief-quoted", "look-kits-quoted", "rest-quoted", "rslots-quoted-a", "rslots-quoted-b",
                "marks-quoted")
QUOTE_KEYS = ("picks", "messages", "reply_lines")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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


def item_pieces(items_md: str) -> list[tuple[str, str]]:
    """The pieces of the inbox that scripts paste forward, by the level's own labels. For item I3: "I3" is the whole
    item as out/items.md has it; "I3.shown" the item without its due date (what a slot and the rest list show);
    "I3.sender" who sent it; "I3.message" what was said (what the draft room and the second look are shown).
    A piece that holds hidden text ([hidden: ...]) is not a quote of the inbox, on purpose, and is not stored."""
    pieces = []
    for label, item in items(items_md).items():
        text = item["text"]
        found = [(label, text)]
        if _DUE.sub("", text) != text:
            found.append((label + ".shown", _DUE.sub("", text)))
        if item["sender"] != "unknown":
            found.append((label + ".sender", item["sender"]))
        if _message(text) and _message(text) != text:
            found.append((label + ".message", _message(text)))
        pieces += [(name, piece) for name, piece in found if piece and HIDDEN_MARK not in piece]
    return pieces


def items_store(inbox: bytes, items_md: str) -> str:
    return _store_file(inbox, item_pieces(items_md), "in/inbox.md")


def reply_store(draft: bytes) -> str:
    """The draft as a store: id = the sentence label the second look is shown (R1, R2, ...), text = that sentence,
    cut out of out/reply-draft-fixed.md byte for byte."""
    return _store_file(draft, list(reply_lines(draft.decode("utf-8")).items()), "out/reply-draft-fixed.md")


def _store_rows(store: object) -> dict[str, str]:
    pieces = store.get("pieces") if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError("the store was not read")
    return {piece["id"]: piece["text"] for piece in pieces
            if isinstance(piece, dict) and isinstance(piece.get("id"), str) and isinstance(piece.get("text"), str)}


class _Reader:
    """Collects what one read-back room read. Each text is written down as it stands in the file, with the id of the
    stored piece that has exactly that text. A text that is no stored piece gets an id that is in no store, so the
    lock refuses it: the room reports what it read, the lock judges it. The same piece read twice is one pick.
    Hidden text and an item cut for length are not quotes of the inbox; they are counted apart, with the reason."""

    def __init__(self, store: object):
        self.rows = _store_rows(store)
        self.by_text: dict[str, str] = {}
        for name, text in self.rows.items():
            self.by_text.setdefault(text, name)
        self.picks, self.seen, self.unknown, self.set_aside = [], {}, 0, {"hidden text": 0, "cut for length": 0}

    def read(self, text: str, labels=()) -> None:
        """`labels`: ids the file itself gives for this text (its label, then label.shown); the first whose stored
        piece is exactly this text is used. Without one, the piece is found by its text."""
        if HIDDEN_MARK in text:
            self.set_aside["hidden text"] += 1
            return
        if text.endswith(CUT_NOTE):
            self.set_aside["cut for length"] += 1
            return
        name = next((label for label in labels if self.rows.get(label) == text), None) or self.by_text.get(text)
        if name is None:
            name = next((label for label in labels if label in self.rows), None)   # the file says this is that piece and the text differs: the lock will say so
        if name is None:
            self.unknown += 1
            name = f"NOT-IN-STORE-{self.unknown}"
        if name not in self.seen:
            self.seen[name] = text
            self.picks.append({"id": name, "text": text})
        elif self.seen[name] != text:
            # the same label shown again with other words (two kits that should show one line): written down a
            # second time, so the lock refuses the file instead of this room dropping the difference
            self.picks.append({"id": name, "text": text})


def _report(reader: _Reader, read: str, key: str = "picks", **more) -> dict:
    return {key: reader.picks, "read": read, "quotes": len(reader.picks),
            "not_quotes": {why: count for why, count in reader.set_aside.items() if count}, **more}


def _after(marker: str, text: str) -> list[str]:
    """What stands after `marker` on each line that starts with it, exactly as written (nothing is trimmed)."""
    return [raw[len(marker):] for raw in text.split("\n") if raw.startswith(marker)]


def _labelled_rows(text: str, prefix: str, lead: str = "") -> list[tuple[str, str]]:
    """(label, text) of each line "<lead><label>: <text>", exactly as written."""
    return [(m.group(1), m.group(2)) for m in (re.match(rf"^{re.escape(lead)}({prefix}\d{{1,4}}): (.*)$", raw) for raw in text.split("\n")) if m]


def items_quoted(items_md: str, store: object) -> dict:
    """out/items.md read back: every labelled item, by its own label."""
    reader = _Reader(store)
    for label, text in _labelled_rows(items_md, "I"):
        reader.read(text, (label,))
    return _report(reader, "out/items.md")


def _slot_item(slot_text: str) -> str | None:
    if slot_text.startswith(EMPTY_SLOT + "\n") or not slot_text.startswith("Item:\n"):
        return None
    return slot_text[len("Item:\n"):].split("\n", 1)[0]


def slots_quoted(slots: list, store: object, read: str) -> dict:
    """Eight slot files read back: the one item each shows. A slot with nothing to ask shows none."""
    reader = _Reader(store)
    shown = [_slot_item(slot_text) for slot_text in slots]
    for text in shown:
        if text is not None:
            reader.read(text)
    return _report(reader, read, empty_slots=sum(1 for text in shown if text is None))


def kit_quoted(kit_text: str, store: object) -> dict:
    """out/reply-kit.md read back: the item to answer, by its label, and who to write to."""
    reader = _Reader(store)
    for label, text in _labelled_rows(kit_text, "I"):
        reader.read(text, (label,))
    for sender in _after("Write to: ", kit_text):
        if sender != "unknown":   # the script's own word for "no sender read"
            reader.read(sender)
    return _report(reader, "out/reply-kit.md")


def draft_kit_quoted(draft_kit_text: str, store: object) -> dict:
    """out/draft-kit.md read back: the sender and the message the draft room is shown."""
    reader = _Reader(store)
    if not draft_kit_text.startswith(EMPTY_SLOT + "\n"):
        for text in _after("Message from: ", draft_kit_text)[:1] + _after("Message text: ", draft_kit_text)[:1]:
            if text != "unknown":
                reader.read(text)
    return _report(reader, "out/draft-kit.md")


def brief_quoted(brief_text: str, store: object) -> dict:
    """out/brief.md read back: every item of the approval list, by its label, and who the draft is addressed to."""
    reader = _Reader(store)
    for label, text in _labelled_rows(brief_text, "I", "- "):
        reader.read(text, (label,))
    for sender in _after("To: ", brief_text):
        if sender != "unknown":
            reader.read(sender)
    return _report(reader, "out/brief.md")


def look_kits_quoted(kits: list, store: object, replies: object) -> dict:
    """The two second-look kits read back: the message each shows (a piece of the inbox) and the reply lines each
    shows, by their labels (pieces of the draft). Two lists, because they come from two sources."""
    messages, lines = _Reader(store), None
    for kit_text in kits:
        if kit_text.startswith(EMPTY_SLOT + "\n"):
            continue
        lines = lines or _Reader(replies)
        for text in _after("Message: ", kit_text)[:1]:
            messages.read(text)
        for label, text in _labelled_rows(kit_text, "R"):
            lines.read(text, (label,))
    report = _report(messages, "out/commits-kit.md, out/about-kit.md", "messages")
    report["reply_lines"] = lines.picks if lines else []
    report["quotes"] += len(report["reply_lines"])
    report["kits_with_a_draft"] = sum(1 for kit_text in kits if not kit_text.startswith(EMPTY_SLOT + "\n"))
    return report


def rest_quoted(rest_text: str, store: object) -> dict:
    """out/rest-list.md read back: every item it lists, by its label (shown without its due date)."""
    reader = _Reader(store)
    for label, text in _labelled_rows(rest_text, "I"):
        reader.read(text, (label + ".shown", label))
    return _report(reader, "out/rest-list.md")


def marks_quoted(commits: object, about: object, kits: list) -> dict:
    """The reply lines the second look pointed at (a commitment, or a line about another matter), each pasted from
    the kit the room was shown, with its label. Its lock holds each to the draft byte for byte."""
    shown: dict[str, str] = {}
    for kit_text in kits:
        for label, text in _labelled_rows(kit_text, "R"):
            shown.setdefault(label, text)
    pointed = []
    for answer, key, finding, lines_key in ((commits, "commits", "yes", "commit_lines"), (about, "about", "no", "off_lines")):
        if isinstance(answer, dict) and answer.get(key) == finding and isinstance(answer.get(lines_key), list):
            pointed += [label for label in answer[lines_key] if isinstance(label, str)]
    picks = [{"id": label, "text": shown.get(label, "")} for label in dict.fromkeys(pointed)]
    return {"pointed": "yes" if picks else "no", "picks": picks, "read": "out/spot-commits.json, out/spot-about.json",
            "quotes": len(picks), "not_quotes": {}}


def quotes_gate(files: dict) -> dict:
    """Counts the quotes that were read back. Each of those files passed its own fingerprint lock before this room
    could read it; this room adds them up for the receipt, says so when a file is missing or holds a quote that is
    in no store, and counts what was shown without being a quote (hidden text, an item cut for length)."""
    wrong, counts, aside = [], {}, {}
    for name in QUOTED_FILES:
        report = files.get(name)
        if not isinstance(report, dict):
            wrong.append(f"out/{name}.json was not read")
            continue
        picks = [pick for key in QUOTE_KEYS for pick in (report.get(key) or [])]
        if any(not isinstance(pick, dict) or str(pick.get("id", "")).startswith("NOT-IN-STORE") for pick in picks):
            wrong.append(f"out/{name}.json holds a quote that is in no store")
        counts[name] = len(picks)
        for why, count in (report.get("not_quotes") or {}).items():
            aside[why] = aside.get(why, 0) + (count if type(count) is int else 0)
    return {"ok": not wrong, "wrong": wrong, "quotes": counts, "total": sum(counts.values()), "shown_but_not_quotes": aside}


def main() -> int:
    incoming = Path("/room/in")
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station, outputs = contract.get("station_id"), contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each assistant step writes one file")

    def text(path: str) -> str:
        return (incoming / path).read_text(encoding="utf-8")

    def data(path: str) -> object:
        try:
            return json.loads(text(path))
        except ValueError:
            return None  # an answer file that is not JSON: the step that reads it names it and treats it as unknown

    def dump(value: object) -> str:
        return json.dumps(value, indent=1) + "\n"

    def raw(path: str) -> bytes:
        return (incoming / path).read_bytes()

    def eight(stem: str, letter: str) -> list:
        return [text(f"out/{stem}-{number:02d}.md") for number in range(half(letter), half(letter) + PART)]

    def half(letter: str) -> int:
        return 1 if letter == "a" else PART + 1

    def answers(stem: str, letter: str) -> list:
        return [data(f"out/{stem}-{number:02d}.json") for number in range(half(letter), half(letter) + PART)]

    def parts(name: str) -> list:
        return [data(f"out/{name}-a.json"), data(f"out/{name}-b.json")]

    slot = re.fullmatch(r"assistant-(slot|dslot|rest-slot)-(\d\d)", station or "")
    part = re.fullmatch(r"assistant-part-(waiting|decide|missed)-([ab])", station or "")
    quoted = re.fullmatch(r"assistant-(slots|dslots|rslots)-quoted-([ab])", station or "")
    if station == "assistant-items-store":
        wrote = items_store(raw("in/inbox.md"), text("out/items.md"))
    elif station == "assistant-items-quoted":
        wrote = dump(items_quoted(text("out/items.md"), data("out/items-store.json")))
    elif quoted:
        stem = {"slots": "slot", "dslots": "dslot", "rslots": "rest-slot"}[quoted.group(1)]
        first = half(quoted.group(2))
        wrote = dump(slots_quoted(eight(stem, quoted.group(2)), data("out/items-store.json"),
                                  f"out/{stem}-{first:02d}.md .. out/{stem}-{first + PART - 1:02d}.md"))
    elif station == "assistant-kit-quoted":
        wrote = dump(kit_quoted(text("out/reply-kit.md"), data("out/items-store.json")))
    elif station == "assistant-draft-kit-quoted":
        wrote = dump(draft_kit_quoted(text("out/draft-kit.md"), data("out/items-store.json")))
    elif station == "assistant-brief-quoted":
        wrote = dump(brief_quoted(text("out/brief.md"), data("out/items-store.json")))
    elif station == "assistant-reply-store":
        wrote = reply_store(raw("out/reply-draft-fixed.md"))
    elif station == "assistant-look-kits-quoted":
        wrote = dump(look_kits_quoted([text("out/commits-kit.md"), text("out/about-kit.md")], data("out/items-store.json"),
                                      data("out/reply-store.json")))
    elif station == "assistant-rest-quoted":
        wrote = dump(rest_quoted(text("out/rest-list.md"), data("out/items-store.json")))
    elif station == "assistant-marks-quoted":
        wrote = dump(marks_quoted(data("out/spot-commits.json"), data("out/spot-about.json"),
                                  [text("out/commits-kit.md"), text("out/about-kit.md")]))
    elif station == "assistant-quotes-gate":
        wrote = dump(quotes_gate({name: data(f"out/{name}.json") for name in QUOTED_FILES}))
    elif station == "assistant-number-items":
        wrote = number_items(text("in/inbox.md"), text("in/task.txt"))
    elif station == "assistant-read-request":
        wrote = dump(read_request(text("in/task.txt")))
    elif station == "assistant-items-gate":
        wrote = dump(items_gate(text("in/inbox.md"), text("in/task.txt"), text("out/items.md"), data("out/request.json")))
    elif slot and slot.group(1) == "rest-slot":
        wrote = rest_slot(text("out/rest-list.md"), int(slot.group(2)))
    elif slot:
        wrote = slot_file(text("out/items.md"), data("out/items-check.json"), int(slot.group(2)),
                          "waiting" if slot.group(1) == "slot" else "decide")
    elif part and part.group(1) == "missed":
        wrote = dump(missed_part(text("out/rest-list.md"), answers("miss", part.group(2)), half(part.group(2))))
    elif part:
        name = part.group(1)
        wrote = dump(collect_part(text("out/items.md"), answers(STEMS[name], part.group(2)), name, half(part.group(2))))
    elif station == "assistant-collect-waiting":
        wrote = dump(collect(text("out/items.md"), parts("waiting"), "waiting"))
    elif station == "assistant-collect-decide":
        wrote = dump(collect(text("out/items.md"), parts("decide"), "decide"))
    elif station == "assistant-sort-gate":
        wrote = dump(sort_gate(text("out/items.md"), data("out/waiting.json"), data("out/decide.json"), parts("waiting"),
                               parts("decide")))
    elif station == "assistant-reply-kit":
        wrote = reply_kit(text("out/items.md"), data("out/sort-check.json"), data("out/request.json"))
    elif station == "assistant-draft-kit":
        wrote = draft_kit(text("out/reply-kit.md"))
    elif station == "assistant-draft-fix":
        wrote = draft_fix(text("out/reply-kit.md"), text("out/reply-draft.md"))
    elif station == "assistant-draft-gate":
        wrote = dump(draft_gate(text("in/task.txt"), text("out/items.md"), data("out/sort-check.json"), data("out/request.json"),
                                text("out/reply-kit.md"), text("out/reply-draft.md"), text("out/reply-draft-fixed.md"),
                                text("out/draft-kit.md")))
    elif station == "assistant-brief":
        wrote = brief(text("out/items.md"), data("out/sort-check.json"), data("out/request.json"), text("out/reply-kit.md"),
                      text("out/reply-draft-fixed.md"), data("out/draft-check.json"))
    elif station == "assistant-custody":
        wrote = dump(custody(text("out/items.md"), data("out/sort-check.json"), text("out/brief.md")))
    elif station == "assistant-leaks":
        wrote = dump(leaks(text("out/brief.md"), text("in/task.txt")))
    elif station in ("assistant-commits-kit", "assistant-about-kit"):
        wrote = look_kit(text("out/reply-kit.md"), text("out/reply-draft-fixed.md"), data("out/draft-check.json"),
                         data("out/custody-check.json"), "commits" if station == "assistant-commits-kit" else "about")
    elif station == "assistant-rest-list":
        wrote = rest_list(text("out/brief.md"), data("out/custody-check.json"))
    elif station == "assistant-collect-missed":
        wrote = dump(missed(text("out/rest-list.md"), parts("missed")))
    elif station == "assistant-marks":
        wrote = dump(marks(text("out/reply-draft-fixed.md"), data("out/draft-check.json"), text("out/rest-list.md"),
                           data("out/spot-commits.json"), data("out/spot-missed.json"), data("out/spot-about.json")))
    elif station == "assistant-receipt":
        wrote = dump(receipt(text("out/brief.md"), data("out/items-check.json"), data("out/sort-check.json"),
                             data("out/draft-check.json"), data("out/custody-check.json"), data("out/leak-check.json"),
                             data("out/marks.json"), data("out/quotes-check.json")))
    else:
        raise ValueError("Station contract mismatch")
    out_file = Path("/room/out") / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(wrote, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
