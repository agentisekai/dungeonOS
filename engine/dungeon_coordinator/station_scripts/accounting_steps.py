"""Offline deterministic steps of the Accounting & Finance level (round 4, 2026-11-29). One file; no model.

Why these are scripts (owner: "script first"; "the gates should only be testing for the premise of the question that
part is answering"; "i don't want to fail work a simple script can fix"; "quotes that are accurate, numbers that are
right, and failures known"): every sum, match and reconciliation is arithmetic, and a script does arithmetic exactly.
A model is asked which one category an entry belongs to, whether one entry fits one category, and whether the first
lines of the summary answer the request. It never types a figure or a ledger line: those are pasted by id.

  Know the ledger   base-currency, read-ledger; rows (every row of the file as one labelled line), rows-store,
                    rows-quoted; ledger-gate (reads the starter file again)
  Reconcile         match, totals, period; reconcile-gate (works all three out again)
  Categorise        ask (one line per entry the keyword table cannot place), ask-store, question-1..14 (one kit per
                    room, pasted by id), questions-quoted; category-answers (what became of each answer),
                    apply-categories, category-gate
  Figures           readiness; fig-period / totals / differences / categories / ready / known (one labelled line per
                    figure); figures-sheet, figures-store, figures-quoted; figures-gate (no number without a source,
                    one line per thing, the sheet written again)
  Report            part-answer / period / totals / differences / categories / known (sheet lines and the ledger
                    rows they name, pasted by id); summary (joins them); summary-quoted, summary-rows-quoted;
                    leak-check; report-gate
  Second look       answer-kit, answer-store, answer-kit-quoted; fit-slot-1..16 (slot 4 a planted misfit, slot 16 a
                    planted fit), fit-quoted, fit-marks-a/b; marks
  Level gate        quotes-gate; close-receipt (ready_to_close computed; every known failure counted; approved and
                    payment_sent always false)

General parts, written to move to the shared library with the slot number as the only setting: label lines, piece
store, read-back, slot k of n with EMPTY-SLOT, collect numbered answers, paste by id, no figure without a source,
no digit outside a pasted line, count quotes. They are the same families as in contractor_steps.py and
financial_steps.py, copied here because a script room is one file.

The old pack asked a model to write {"reconciled_zero_diff": true, "dual_control_verified": true}. Nothing checked it.
"""

from __future__ import annotations

import bisect
import csv
import datetime
import hashlib
import io
import json
import math
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

CATEGORIES = ("income", "materials", "subcontractors", "software", "office-supplies", "travel", "rent-utilities",
              "bank-fees", "other")
ANSWERS = CATEGORIES + ("unknown", "none")
SLOTS = 14            # category rooms: one entry each (the same number as in spec.py)
NO_ENTRY = "(no entry)"
EMPTY_SLOT = "EMPTY-SLOT"
FIT_SLOTS = 18        # second-look rooms: one per category room, plus four planted entries
PLANTED_MISFIT = 4    # fit slot 4 has always been the planted misfit
PLANTED_FIT = 16      # a planted fit
PLANTED_NEAR = 17     # a planted near miss: the label is close and wrong, and the right one is also on the list
PLANTED_MISFIT_2 = 18  # a second planted misfit, of another kind: its words share nothing with any label shown
ENTRY_LIMIT = 300     # bytes; a longer entry is not shown to a model (it would not fit the room's small kit)
ANSWER_BUDGET = 2000  # bytes of the summary's first lines shown to the room that reads the request
LEAK_FILES = 4        # the files the leak check reads
BASE_CHOICES = ("USD", "EUR", "GBP", "CAD")
TABLE_HEAD = ["line", "tx_id", "description", "amount", "currency", "category", "placed_by", "note"]

# What each category means. Handed to every room that has to judge a category, so "other" and "unknown" are not
# left to the model's own idea of them.
MEANINGS = (
    ("income", "money the firm received for its own work"),
    ("materials", "goods that go into a job, and refunds of such goods"),
    ("subcontractors", "other trades or people paid to do part of a job"),
    ("software", "programs, subscriptions, licences, online services"),
    ("office-supplies", "paper, ink and small things used up in the office"),
    ("travel", "getting people to a place: mileage, fuel, parking, fares, tolls"),
    ("rent-utilities", "rent, power, water, phone, internet"),
    ("bank-fees", "a charge the bank itself makes for running the account (monthly fee, overdraft, wire fee); not a payment or transfer that merely went through the bank"),
    ("other", "a business cost or receipt that is understood and fits none of the eight above (for example meals, postage, insurance)"),
)

# The keyword table. First match wins; a line no keyword matches goes to a model room, or stays "unknown".
# A refund keeps the category of what was refunded (it lowers that category's total); the table marks it
# "unusual-sign" so a person can see it. That is the intended treatment, not an accident of the keyword.
RULES = (
    ("bank-fees", ("bank fee", "service charge", "wire fee", "overdraft", "monthly fee")),
    ("income", ("client payment", "invoice paid", "deposit received", "retainer received", "customer payment")),
    ("subcontractors", ("subcontract", "electrician", "plumber", "framing crew", "painter", "surveyor")),
    ("materials", ("lumber", "drywall", "plywood", "concrete", "fasteners", "paint supply", "tile order")),
    ("software", ("software", "subscription", "licence renewal", "license renewal", "cloud storage")),
    ("rent-utilities", ("rent", "electric bill", "water bill", "internet", "phone bill", "gas bill")),
    ("travel", ("mileage", "parking", "fuel", "train fare", "toll", "taxi")),
    ("office-supplies", ("printer paper", "toner", "stationery", "pens", "envelopes", "office supplies")),
)

# Planted misfits for the second look. One is added to the lines it is shown; a second look that does not point
# at it was not looking, and its "no" is reported as carrying no weight.
CONTROLS = (
    ("Monthly bank service charge", "travel"),
    ("Train fare to a client meeting", "materials"),
    ("Plywood sheets for a job", "software"),
    ("Rent for the studio", "income"),
)
# Planted fits: an entry that plainly belongs to its category. A second look that says no to it was not looking either.
FIT_CONTROLS = (
    ("Monthly bank service charge", "bank-fees"),
    ("Train fare to a client meeting", "travel"),
    ("Plywood sheets for a job", "materials"),
    ("Rent for the studio", "rent-utilities"),
)
# Planted near misses: (entry, a label that sounds close and is wrong, the right label). Both labels are shown.
NEAR_CONTROLS = (
    ("Parking permit for the site van", "rent-utilities", "travel"),
    ("Ink cartridges for the plan printer", "software", "office-supplies"),
    ("Mason hired for the garden wall", "materials", "subcontractors"),
    ("Monthly charge for the drawing program", "bank-fees", "software"),
)
SPECIFIC = CATEGORIES[:-1]   # the eight named categories, without "other"
UNKNOWN_MEANING = "the words do not say what the entry was for (a code, a reference, a bare transfer or payment)"
FIT_OTHER_MEANING = ("a business cost or receipt that is understood and is none of: income, materials, subcontractors, software, "
                     "office supplies, travel, rent and utilities, bank charges (for example meals, postage, insurance)")
NONE_FITS = "none-of-these"
# In a second-look kit the three answers that could read alike get one plain line each, and they do not refer to
# one another: other is a kind of cost, unknown is about the words, none-of-these is about the list.
FIT_MEANINGS = {"other": "a plain business cost that has no label of its own: meals, postage, insurance, upkeep",
                "unknown": "you cannot tell from the words what was bought or paid for",
                NONE_FITS: "you can tell what it was, and the label for it is not on this list"}
# Second planted misfits: plain things whose words sit near no label at all. The right label (other) is never shown.
MISFIT2_CONTROLS = (
    ("Donation to the village fete", "software"),
    ("Fine for a late tax form", "travel"),
    ("Wedding gift for a colleague", "materials"),
    ("Raffle prize for the open day", "rent-utilities"),
)
# The room before a category room: do the words of the entry say what the money was for?
SAYS = ("says-what-for", "does-not-say", "cannot-tell")
SAYS_MEANINGS = (
    ("says-what-for", "the words name a thing, a service, a person paid or a purpose"),
    ("does-not-say", "the words are only a code, a reference or a word for moving money, such as transfer or payment"),
    ("cannot-tell", "you cannot decide between the two"),
)
# Words that say money moved or point at a record, and nothing about what it was for.
BARE_WORDS = ("transfer", "transfers", "payment", "payments", "paid", "ref", "reference", "trf", "tfr", "pmt", "txn", "transaction",
              "no", "id", "code", "to", "from", "of", "for", "the", "a", "misc", "sundry", "debit", "credit", "withdrawal", "deposit")
BANK_MARK = "Bank's words for it: "
# A charge by the bank is named as one in the bank's own words. Used to check a model's bank-fees label.
FEE_WORDS = ("fee", "fees", "charge", "charges", "interest", "overdraft", "commission")

_SIDES = {"books": "books", "book": "books", "ledger": "books", "gl": "books",
          "bank": "bank", "statement": "bank", "settlement": "bank"}
_COLUMNS = {"source": "source", "side": "source", "tx_id": "tx_id", "id": "tx_id", "reference": "tx_id", "ref": "tx_id",
            "date": "date", "description": "description", "memo": "description", "details": "description",
            "amount": "amount", "currency": "currency"}
_MONTHS = {name: number for number, names in enumerate(
    (("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
     ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
     ("december", "dec")), start=1) for name in names}
_PERIOD = re.compile(r"^20\d\d-(0[1-9]|1[0-2])$")
_PERIOD_SOURCES = ("request", "data", "none", "ambiguous", "unsupported")
_NOT_A_MONTH = re.compile(r"(?i)\b(q[1-4]|quarter|quarterly|annual|year[- ]end|full year|year to date|ytd|through|thru)\b")

# The old pack's redaction linter (lint_redaction_leak) looked for these; a card number is added because a
# ledger memo is where one turns up.
_SECRETS = (
    ("api_key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("password", re.compile(r"(?i)\b(?:password|passwd|pwd)\s*[:=]\s*\S+")),
)
_CARD = re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")


def _dec(value: object) -> Decimal:
    return Decimal(str(value))


def _money(value: Decimal) -> str:
    return format(value + Decimal("0"), "f") if value != 0 else format(abs(value), "f")


def _amount(raw: str) -> Decimal:
    """'$1,250.00' and '(84.50)' are repaired. Refused: a sign inside brackets ('(-10.00)' could mean either), a
    comma that is not a thousands comma ('1,2'), and anything else that is not a plain number."""
    text = raw.strip().replace(" ", "")
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
        if text[:1] in "+-" or text[:2] in ("$-", "$+"):
            raise InvalidOperation
    text = re.sub(r"^([+-]?)\$", r"\1", text) if not text.startswith("$") else text[1:]
    if not re.fullmatch(r"[+-]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?", text):
        raise InvalidOperation
    value = Decimal(text.replace(",", ""))
    return -value if negative else value


def _date(raw: str) -> str:
    """A real calendar date as YYYY-MM-DD, or '' (2026-02-31 is not a date)."""
    text = raw.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        year, month, day = map(int, text.split("-"))
    elif re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", text):
        month, day, year = map(int, text.split("/"))
    else:
        return ""
    try:
        return datetime.date(year, month, day).isoformat()
    except ValueError:
        return ""


def _luhn(digits: str) -> bool:
    total = 0
    for at, char in enumerate(reversed(digits)):
        number = int(char)
        if at % 2:
            number = number * 2 - 9 if number > 4 else number * 2
        total += number
    return total % 10 == 0


def find_leaks(text: str) -> list[str]:
    """The names of the credential shapes found in a text; a 13 to 19 digit number that passes the card checksum counts."""
    found = [name for name, pattern in _SECRETS if pattern.search(text)]
    if any(13 <= len(digits) <= 19 and _luhn(digits) for digits in (re.sub(r"\D", "", hit.group(0)) for hit in _CARD.finditer(text))):
        found.append("card_number")
    return found


def mask(text: str) -> tuple[str, int]:
    """A description with any card number or credential replaced by a marker. Returns the text and how many were replaced."""
    count = 0

    def card(hit: re.Match) -> str:
        nonlocal count
        digits = re.sub(r"\D", "", hit.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            count += 1
            return "[card number removed]"
        return hit.group(0)

    text = _CARD.sub(card, text)
    for name, pattern in _SECRETS:
        text, hits = pattern.subn("[" + name.replace("_", " ") + " removed]", text)
        count += hits
    return text, count


def base_currency(task: str) -> dict:
    """The base currency: the one code the request names, else USD. The old pack asked for it as an intake field."""
    named = list(dict.fromkeys(re.findall(r"\b(USD|EUR|GBP|CAD)\b", task)))
    if len(named) == 1:
        return {"base_currency": named[0], "source": "request", "named": named}
    return {"base_currency": "USD", "source": "ambiguous" if named else "default", "named": named}


def _rows(table: str) -> list[list[str]]:
    return [row for row in csv.reader(io.StringIO(table.lstrip("﻿").replace("\r\n", "\n"))) if any(cell.strip() for cell in row)]


def read_ledger(table: str, base: object = "USD") -> dict:
    """The starter table as exact, labelled rows. A row that cannot be used is listed with the reason, never
    dropped silently; a row that is kept with something missing (a date, a currency) is listed too."""
    base_code = base.get("base_currency") if isinstance(base, dict) else base
    base_code = base_code if base_code in BASE_CHOICES else "USD"
    digest = hashlib.sha256(table.encode("utf-8")).hexdigest()
    rows = _rows(table)
    head = [_COLUMNS.get(cell.strip().lower().replace(" ", "_"), "") for cell in rows[0]] if rows else []
    missing = [name for name in ("source", "tx_id", "amount") if name not in head]
    out = {"readable": False, "source_sha256": digest, "base_currency": base_code, "currency_column": "currency" in head,
           "books": [], "bank": [], "problems": [], "dropped": 0, "repaired": 0, "masked": 0}
    if missing:
        out["reason"] = "ledger.csv needs the columns source, tx_id and amount; missing: " + ", ".join(missing)
        return out

    def flag(number: int, rule: str, detail: str, kept: bool = False, **more: object) -> None:
        out["problems"].append({"row": number, "rule": rule, "kept": kept, **more, "detail": detail})
        out["dropped"] += 0 if kept else 1

    seen = {"books": set(), "bank": set()}
    for number, cells in enumerate(rows[1:], start=2):
        row = {name: (cells[at].strip() if at < len(cells) else "") for at, name in enumerate(head) if name}
        side = _SIDES.get(row["source"].lower())
        tx_id = row["tx_id"]
        if side is None:
            flag(number, "unknown_source", "source is neither books nor bank: " + row["source"][:40])
            continue
        if not tx_id:
            flag(number, "missing_id", "no tx_id", side=side)
            continue
        if tx_id in seen[side]:
            flag(number, "duplicate_id", "tx_id used twice on this side; the first is kept", side=side, tx_id=tx_id)
            continue
        try:
            amount = _amount(row["amount"])
        except InvalidOperation:
            flag(number, "invalid_amount", "not a number: " + row["amount"][:40], side=side, tx_id=tx_id)
            continue
        currency = row.get("currency", "").upper()
        if currency and not re.fullmatch(r"[A-Z]{3}", currency):
            flag(number, "invalid_currency", "not a three-letter currency code: " + currency[:12], side=side, tx_id=tx_id)
            continue
        seen[side].add(tx_id)
        if not currency:
            currency = base_code
            if out["currency_column"]:
                flag(number, "currency_assumed", "no currency on this row; " + base_code + " was assumed", kept=True, side=side, tx_id=tx_id)
        when = _date(row.get("date", ""))
        if row.get("date") and not when:
            flag(number, "invalid_date", "date not understood; the row is kept without one", kept=True, side=side, tx_id=tx_id)
        elif not when:
            flag(number, "missing_date", "no date; the row is kept without one", kept=True, side=side, tx_id=tx_id)
        if _money(amount) != row["amount"] or when != row.get("date", ""):
            out["repaired"] += 1
        description, hidden = mask(" ".join(row.get("description", "").split()))
        out["masked"] += 1 if hidden else 0
        out[side].append({"line": ("L" if side == "books" else "S") + str(len(out[side]) + 1), "row": number, "tx_id": tx_id,
                          "date": when, "description": description, "amount": _money(amount), "currency": currency})
    if not out["books"] or not out["bank"]:
        out["reason"] = "ledger.csv needs at least one usable books row and one usable bank row"
        return out
    out["readable"] = True
    return out


def ledger_gate(table: str, base: object, ledger: object, rows_text: object = None, rows_store: object = None) -> dict:
    """The Know-the-ledger quest's gate. It reads the starter file again, on its own, and asks whether
    out/ledger.json accounts for every row of it: kept or dropped with a reason, nothing else. Then whether the
    labelled rows (out/rows.md) and their store hold every one of those rows once."""
    wrong, counts = [], Counter()
    rows = _rows(table)
    data_rows = max(len(rows) - 1, 0)
    kept: list = []
    try:
        if not isinstance(ledger, dict) or ledger.get("readable") is not True:
            raise KeyError("readable")
        kept = ledger["books"] + ledger["bank"]
        if ledger["source_sha256"] != hashlib.sha256(table.encode("utf-8")).hexdigest():
            wrong.append("out/ledger.json was not read from this in/ledger.csv")
        dropped = [problem for problem in ledger["problems"] if not problem["kept"]]
        if len(kept) + len(dropped) != data_rows or ledger["dropped"] != len(dropped):
            wrong.append(f"in/ledger.csv has {data_rows} rows; out/ledger.json keeps {len(kept)} and drops {len(dropped)}")
        if len({(row["line"][0], row["row"]) for row in kept} | {("x", problem["row"]) for problem in dropped}) != len(kept) + len(dropped) \
                or len({row["row"] for row in kept} | {problem["row"] for problem in dropped}) != len(kept) + len(dropped):
            wrong.append("a row of in/ledger.csv is accounted for twice")
        for side, letter in (("books", "L"), ("bank", "S")):
            if [row["line"] for row in ledger[side]] != [letter + str(n) for n in range(1, len(ledger[side]) + 1)]:
                wrong.append(f"the {side} rows are not labelled {letter}1, {letter}2, ... in order")
            if len({row["tx_id"] for row in ledger[side]}) != len(ledger[side]):
                wrong.append(f"a tx_id is used twice on the {side} side")
        for row in kept:
            cells = rows[row["row"] - 1] if 2 <= row["row"] <= len(rows) else []
            if row["tx_id"] not in [cell.strip() for cell in cells]:
                wrong.append(f"{row['line']}: its tx_id is not on row {row['row']} of in/ledger.csv")
            if find_leaks(row["description"]):
                wrong.append(f"{row['line']}: a card number or credential was left in the description")
        if ledger != read_ledger(table, base):
            wrong.append("out/ledger.json is not what reading in/ledger.csv gives")
        if rows_text is not None:
            labels = [row["line"] for row in kept] + [f"X{n}" for n in range(1, len(dropped) + 1)]
            if rows_text != row_lines(table, ledger):
                wrong.append("out/rows.md is not the rows of out/ledger.json")
            if [label for label, _line in read_labelled(rows_text)] != labels or list(store_pieces(rows_store)) != labels:
                wrong.append("out/rows.md or its store does not hold every row of in/ledger.csv once")
            if find_leaks(rows_text):
                wrong.append("a card number or credential was left in out/rows.md")
        counts = Counter(problem["rule"] for problem in ledger["problems"])
        base_code = ledger["base_currency"]
        other = sum(1 for row in kept if row["currency"] != base_code)
    except (KeyError, TypeError, IndexError, AttributeError, ValueError) as error:
        wrong.append("out/ledger.json could not be read: " + type(error).__name__)
        ledger, base_code, other = {}, "USD", 0
    return {"ok": not wrong, "wrong": wrong[:12],
            "checked": ["every row of in/ledger.csv is kept or dropped with a reason", "the labels run in order", "no tx_id twice on a side",
                        "each kept row is on the row it names", "no card number or credential in a description",
                        "reading in/ledger.csv again gives the same file", "every row is one labelled line and one piece of the store"],
            "source_sha256": hashlib.sha256(table.encode("utf-8")).hexdigest(),
            "base_currency": base_code, "base_source": base.get("source", "default") if isinstance(base, dict) else "default",
            "currency_column": bool(ledger.get("currency_column")),
            "rows_in_file": data_rows, "rows_kept": len(kept), "rows_dropped": int(ledger.get("dropped") or 0),
            "undated": counts["invalid_date"] + counts["missing_date"], "currency_assumed": counts["currency_assumed"],
            "other_currency": other, "masked": int(ledger.get("masked") or 0), "repaired": int(ledger.get("repaired") or 0)}


def match(ledger: dict) -> dict:
    """Books against bank, per tx_id, exact. One entry per transaction that does not agree."""
    books = {row["tx_id"]: row for row in ledger["books"]}
    bank = {row["tx_id"]: row for row in ledger["bank"]}
    found, matched = [], 0
    for tx_id in sorted(set(books) | set(bank)):
        ours, theirs = books.get(tx_id), bank.get(tx_id)
        entry = {"tx_id": tx_id,
                 "books_amount": ours and ours["amount"], "books_currency": ours and ours["currency"],
                 "bank_amount": theirs and theirs["amount"], "bank_currency": theirs and theirs["currency"]}
        if theirs is None:
            entry.update(rule="missing_in_bank", detail=f"in the books ({ours['amount']} {ours['currency']}), not on the bank side")
        elif ours is None:
            entry.update(rule="missing_in_books", detail=f"on the bank side ({theirs['amount']} {theirs['currency']}), not in the books")
        elif ours["currency"] != theirs["currency"]:
            entry.update(rule="currency_mismatch", detail=f"books {ours['amount']} {ours['currency']}, bank {theirs['amount']} {theirs['currency']}")
        elif _dec(ours["amount"]) != _dec(theirs["amount"]):
            entry.update(rule="amount_mismatch", difference=_money(_dec(ours["amount"]) - _dec(theirs["amount"])),
                         detail=f"books {ours['amount']}, bank {theirs['amount']} {ours['currency']}")
        else:
            matched += 1
            continue
        entry["label"] = "D" + str(len(found) + 1)
        found.append(entry)
    explained: dict[str, Decimal] = {}
    for entry in found:
        if entry["books_amount"] is not None:
            explained[entry["books_currency"]] = explained.get(entry["books_currency"], Decimal("0.00")) + _dec(entry["books_amount"])
        if entry["bank_amount"] is not None:
            explained[entry["bank_currency"]] = explained.get(entry["bank_currency"], Decimal("0.00")) - _dec(entry["bank_amount"])
    return {"matched": matched, "discrepancy_count": len(found), "discrepancies": found, "input_problems": len(ledger["problems"]),
            "difference_sum": {cur: _money(value) for cur, value in sorted(explained.items())}}


def totals(ledger: dict) -> dict:
    """The total of each side per currency, and books minus bank."""
    sums = {"books": {}, "bank": {}}
    for side in sums:
        for row in ledger[side]:
            sums[side][row["currency"]] = sums[side].get(row["currency"], Decimal(0)) + _dec(row["amount"])
    currencies = sorted(set(sums["books"]) | set(sums["bank"]))
    return {"books_rows": len(ledger["books"]), "bank_rows": len(ledger["bank"]),
            "books_total": {cur: _money(sums["books"].get(cur, Decimal(0))) for cur in currencies},
            "bank_total": {cur: _money(sums["bank"].get(cur, Decimal(0))) for cur in currencies},
            "difference": {cur: _money(sums["books"].get(cur, Decimal(0)) - sums["bank"].get(cur, Decimal(0))) for cur in currencies}}


def _months_named(task: str) -> list[tuple[int | None, int]]:
    """Every month the request names, as (year or None, month). A month word without a year counts only when it
    is capitalised and is not 'May' (the verb)."""
    found: list[tuple[int | None, int]] = []
    for hit in re.finditer(r"\b(20\d\d)-(0[1-9]|1[0-2])\b", task):
        found.append((int(hit.group(1)), int(hit.group(2))))
    for hit in re.finditer(r"(?<![\d/])(0?[1-9]|1[0-2])/(20\d\d)\b", task):
        found.append((int(hit.group(2)), int(hit.group(1))))
    for hit in re.finditer(r"\b([A-Za-z]{3,9})\b\.?(?:,?\s+(20\d\d)\b)?", task):
        word, year = hit.group(1), hit.group(2)
        if word.lower() not in _MONTHS:
            continue
        if year:
            found.append((int(year), _MONTHS[word.lower()]))
        elif word[0].isupper() and word.lower() != "may":
            found.append((None, _MONTHS[word.lower()]))
    return found


def period(task: str, ledger: dict) -> dict:
    """The one month the request names; when it names none, the month most books rows fall in. Then the rows
    outside it. A request that names two months, a range, a quarter or a year is not guessed at: the period is
    'unknown' and the reason is given."""
    named = _months_named(task)
    months = sorted({month for _year, month in named})
    years = sorted({year for year, _month in named if year})
    found, source = "unknown", "none"
    if len(months) > 1 or len(years) > 1:
        source = "ambiguous"
    elif months and years:
        found, source = f"{years[0]}-{months[0]:02d}", "request"
    elif months:
        in_data = sorted({row["date"][:4] for side in ("books", "bank") for row in ledger[side] if row["date"][5:7] == f"{months[0]:02d}"})
        found, source = (f"{in_data[0]}-{months[0]:02d}", "request") if len(in_data) == 1 else ("unknown", "ambiguous")
    elif _NOT_A_MONTH.search(task):
        source = "unsupported"
    else:
        counted = Counter(row["date"][:7] for row in ledger["books"] if row["date"])
        if counted:
            found, source = sorted(counted.items(), key=lambda item: (-item[1], item[0]))[0][0], "data"
    outside, undated = [], 0
    for side in ("books", "bank"):
        for row in ledger[side]:
            if not row["date"]:
                undated += 1
            elif found != "unknown" and row["date"][:7] != found:
                outside.append({"side": side, "line": row["line"], "tx_id": row["tx_id"], "date": row["date"]})
    return {"period": found, "period_source": source,
            "named": [(f"{year}-{month:02d}" if year else f"month {month:02d}") for year, month in dict.fromkeys(named)],
            "outside_count": len(outside), "outside": outside, "undated_count": undated}


def reconcile_gate(task: str, ledger: dict, matched: dict, total: dict, when: dict) -> dict:
    """The Reconcile quest's gate. It does not ask whether the books agree with the bank (that is a finding, not a
    fault). It asks whether the quest's own results hold: it works the match, the totals and the period out again
    from the ledger and compares each, and it checks that the listed differences add up to exactly the difference
    of the totals, per currency."""
    wrong = []
    explained: dict[str, Decimal] = {}
    try:
        if matched != match(ledger):
            wrong.append("out/match.json is not what matching the ledger per transaction gives")
        if total != totals(ledger):
            wrong.append("out/totals.json is not what adding up the ledger gives")
        if when != period(task, ledger):
            wrong.append("out/period.json is not the period this request and ledger give")
        for entry in matched["discrepancies"]:
            if entry["books_amount"] is not None:
                explained[entry["books_currency"]] = explained.get(entry["books_currency"], Decimal(0)) + _dec(entry["books_amount"])
            if entry["bank_amount"] is not None:
                explained[entry["bank_currency"]] = explained.get(entry["bank_currency"], Decimal(0)) - _dec(entry["bank_amount"])
        for cur in sorted(set(explained) | set(total["difference"])):
            if explained.get(cur, Decimal(0)) != _dec(total["difference"].get(cur, "0")):
                wrong.append(f"the listed differences add up to {_money(explained.get(cur, Decimal(0)))} {cur}, the totals differ by {total['difference'].get(cur, '0')} {cur}")
        if matched["discrepancy_count"] != len(matched["discrepancies"]):
            wrong.append("the count of differences is not the number listed")
        if when["period"] != "unknown" and not _PERIOD.match(str(when["period"])):
            wrong.append("the period is not a month")
        if when["period_source"] not in _PERIOD_SOURCES:
            wrong.append("the period does not say where it was taken from")
        if when["outside_count"] != len(when["outside"]):
            wrong.append("the count of rows outside the period is not the number listed")
    except (KeyError, TypeError, AttributeError, InvalidOperation) as error:
        wrong.append("a result of this quest could not be read: " + type(error).__name__)
        matched, total, when = (value if isinstance(value, dict) else {} for value in (matched, total, when))
    return {"ok": not wrong, "wrong": wrong[:12],
            "checked": ["the match, worked out again", "the totals, added up again", "the period, taken again",
                        "the listed differences add up to the difference of the totals"],
            "reconciles": bool(not wrong and matched.get("discrepancy_count") == 0 and matched.get("input_problems") == 0),
            "matched": matched.get("matched"), "discrepancy_count": matched.get("discrepancy_count"), "input_problems": matched.get("input_problems"),
            "books_total": total.get("books_total"), "bank_total": total.get("bank_total"), "difference": total.get("difference"),
            "period": when.get("period"), "period_source": when.get("period_source"),
            "outside_count": when.get("outside_count"), "undated_count": when.get("undated_count")}


def rule_word(description: str) -> tuple:
    """(category, the keyword that placed it) by the keyword table, or ("", "")."""
    low = description.lower()
    for category, words in RULES:
        for word in words:
            if re.search(r"\b" + re.escape(word) + r"\b", low):
                return category, word
    return "", ""


def by_rule(description: str) -> str:
    return rule_word(description)[0]


def _groups(ledger: dict) -> list[list[dict]]:
    """The books lines the keyword table cannot place, grouped: lines with the same words, currency and sign are
    one question (a monthly item asked once). Largest group first. A line with no description is in no group: no
    one can tell what it was for, so no slot is spent on it."""
    groups: dict[tuple, list[dict]] = {}
    for row in ledger["books"]:
        if row["description"] and not by_rule(row["description"]):
            groups.setdefault((row["description"].casefold(), row["currency"], _dec(row["amount"]) < 0), []).append(row)
    return sorted(groups.values(), key=lambda rows: (-sum(abs(_dec(row["amount"])) for row in rows), int(rows[0]["line"][1:])))


# ---- general parts: the same families as contractor_steps.py and financial_steps.py (label lines, piece store, ----
# ---- read-back, paste by id, no figure without a source, count quotes). Copied: a script room is one file.     ----

def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def labelled(prefix: str, texts: list) -> str:
    """One labelled line per text: PE01: ..., PE02: ... White space inside a text is squashed to single spaces."""
    lines = ["%s%02d: %s" % (prefix, number, " ".join(str(text).split())) for number, text in enumerate(texts, 1)]
    return "\n".join(lines) + "\n" if lines else ""


def read_labelled(text: str) -> list:
    return re.findall(r"(?m)^([A-Z]{1,4}\d{1,4}): (.*)$", text)


def make_store(source: bytes, pieces: list, what: str) -> str:
    """The labelled lines of a file as fingerprinted pieces. Each piece must be in the file byte for byte."""
    if not pieces:
        raise ValueError("there is nothing to store")
    if len({label for label, _text in pieces}) != len(pieces):
        raise ValueError("a label is used twice")
    rows = []
    for label, text in pieces:
        if not text or text.encode("utf-8") not in source:
            raise ValueError(f"{label} is not in {what} byte for byte; it cannot be quoted")
        rows.append("  " + json.dumps({"id": label, "text": text, "sha256": _sha(text)}, ensure_ascii=False))
    return '{"source_sha256": "%s",\n "pieces": [\n%s\n ]}\n' % (hashlib.sha256(source).hexdigest(), ",\n".join(rows))


def store_pieces(store: object) -> dict:
    pieces = store.get("pieces") if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError("the store was not read")
    return {piece["id"]: piece["text"] for piece in pieces if isinstance(piece, dict)}


def quoted(texts: list, store: object) -> list:
    """Each pasted text with the id of the stored piece it claims to be. A text that is in no store gets an id that
    is in no store, so the lock on the read-back file refuses it."""
    known: dict = {}
    for label, text in store_pieces(store).items():
        known.setdefault(text, label)
    picks, seen, unknown = [], set(), 0
    for text in texts:
        if text in seen:
            continue
        seen.add(text)
        label = known.get(text)
        if label is None:
            unknown += 1
            label = f"NOT-IN-STORE-{unknown}"
        picks.append({"id": label, "text": text})
    return picks


def after(marker: str, text: str) -> list:
    return [line[len(marker):] for line in text.split("\n") if line.startswith(marker)]


def pick_ids(value: object) -> list:
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    return [item["id"] for item in value if isinstance(item, dict) and isinstance(item.get("id"), str)]


# a number is not read out of a label such as L7 or D1, an id such as T-1007, or the later parts of a date
_NUMBER = re.compile(r"(?<![A-Za-z\d-])[-+]?\$?\d[\d,]*(?:\.\d+)?%?")


def _tokens(text: str) -> list:
    found = []
    for raw in _NUMBER.findall(text):
        body = raw.rstrip("%").replace("$", "").replace(",", "")
        if body in ("", "+", "-"):
            continue
        found.append((float(body), len(body.partition(".")[2])))
    return found


def _source_numbers(value: object, into: list) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        if math.isfinite(value):
            into.append(float(value))
    elif isinstance(value, str):
        into.extend(number for number, _places in _tokens(value))
    elif isinstance(value, dict):
        into.append(float(len(value)))
        for key, inner in value.items():
            _source_numbers(key, into)
            _source_numbers(inner, into)
    elif isinstance(value, list):
        into.append(float(len(value)))
        for inner in value:
            _source_numbers(inner, into)


def unsourced_numbers(sheet: str, sources: list) -> tuple:
    """No figure without a source: every number written on the sheet is, at the precision it is written, a number
    held by one of the source files. Returns (the numbers that are not, how many were checked)."""
    numbers: list = []
    for source in sources:
        _source_numbers(source, numbers)
    numbers = sorted(set(numbers))

    def has(value: float, slack: float) -> bool:
        at = bisect.bisect_left(numbers, value - slack)
        return at < len(numbers) and numbers[at] <= value + slack

    unsourced, checked = [], 0
    for label, text in read_labelled(sheet):
        for value, places in _tokens(text):
            checked += 1
            if not has(value, 0.5 * 10 ** -places + 1e-6 * max(1.0, abs(value))):
                unsourced.append({"line": label, "number": value})
    return unsourced, checked


def quotes_gate(files: dict) -> dict:
    """Counts the quotes that were read back. The lock on each read-back file is what holds a quote to its store;
    this gate refuses a read-back file that is missing or holds a quote that is in no store."""
    total, wrong, per = 0, [], {}
    for name, data in files.items():
        if not isinstance(data, dict) or not isinstance(data.get("picks"), list):
            wrong.append(name + " was not read")
            continue
        per[name] = len(data["picks"])
        for pick in data["picks"]:
            total += 1
            if not isinstance(pick, dict) or str(pick.get("id", "")).startswith("NOT-IN-STORE"):
                wrong.append("%s holds a quote that is in no store" % name)
    return {"ok": not wrong, "wrong": wrong[:12], "quotes": total, "files": len(files), "per_file": per}


# ---- Know the ledger: every row of the file as one piece -----------------------------------------------------

def row_lines(table: str, ledger: dict) -> str:
    """Every row of the starter file as one labelled line: the kept rows under the labels they were read with (L1..
    books, S1.. bank), then each row that could not be used (X1..), its cells joined and any card number or
    credential masked. This is the file every ledger line in the summary is quoted from."""
    lines = []
    for side in ("books", "bank"):
        for row in ledger[side]:
            lines.append(f"{row['line']}: {side} | {row['tx_id']} | {row['date'] or 'no date'} | "
                         f"{row['description'] or '(no description)'} | {row['amount']} {row['currency']}")
    raw = _rows(table)
    number = 0
    for problem in ledger["problems"]:
        if problem["kept"]:
            continue
        number += 1
        cells = raw[problem["row"] - 1] if 1 <= problem["row"] <= len(raw) else []
        text, _hidden = mask(" | ".join(" ".join(cell.split()) for cell in cells))
        lines.append(f"X{number}: file row {problem['row']} | {text or '(empty row)'}")
    return "\n".join(lines) + "\n"


# ---- Categorise ------------------------------------------------------------------------------------------------

def _askable(body: str) -> bool:
    return body != NO_ENTRY and len(body.encode("utf-8")) <= ENTRY_LIMIT


def ask(ledger: dict) -> str:
    """The questions: one labelled line each (what it was for, then the amount). Every entry the keyword table
    cannot place gets a line, also those past the last slot, so that an entry that is not asked about can still
    be named. Then the count of books lines that were not asked about. No totals."""
    groups = _groups(ledger)
    lines = []
    for at in range(max(SLOTS, len(groups))):
        if at < len(groups):
            first = groups[at][0]
            lines.append(f"Q{at + 1}: {first['description']} | {first['amount']} {first['currency']}")
        else:
            lines.append(f"Q{at + 1}: {NO_ENTRY}")
    bank = {row["tx_id"]: row["description"] for row in ledger["bank"]}
    for at, group in enumerate(groups, start=1):
        words = next((bank[row["tx_id"]] for row in group if bank.get(row["tx_id"])), "")
        if words and len(words.encode("utf-8")) <= ENTRY_LIMIT:
            lines.append(f"B{at}: {words}")
    asked = {row["line"] for rows in groups[:SLOTS] for row in rows}
    left = [row["line"] for row in ledger["books"] if not by_rule(row["description"]) and row["line"] not in asked]
    lines.append(f"Not asked: {len(left)} more lines the keyword table could not place" + (": " + " ".join(left[:40]) if left else ""))
    return "\n".join(lines) + "\n"


def _kit_head(entries: dict, label: str) -> str:
    """The entry of a kit, pasted by id, and under it the bank's own words for the same transaction where the bank
    side has it (also a stored piece)."""
    words = entries.get("B" + label[1:])
    return "Entry: " + entries[label] + "\n" + (BANK_MARK + words + "\n" if words else "")


def says_kit(store: object, slot: int) -> str:
    """The whole kit of one "do the words say what the money was for" room: its one entry, pasted by id, the bank's
    own words where the bank side has the transaction, and the three answers with what each means. An empty slot is
    answered here."""
    entries = store_pieces(store)
    body = entries.get(f"Q{slot}", NO_ENTRY)
    if body == NO_ENTRY:
        return EMPTY_SLOT + '\n{"says": "no-entry"}\n'
    if not _askable(body):
        return EMPTY_SLOT + '\n{"says": "cannot-tell"}\n'
    return _kit_head(entries, f"Q{slot}") + "\nAnswers:\n" + "".join(f"{name}: {meaning}\n" for name, meaning in SAYS_MEANINGS)


def collect_says(asked: str, answers: list) -> dict:
    """What each "do the words say" room answered. Anything that is not one of the three labels on a real entry
    becomes cannot-tell (the entry then stays without a category and a person sees it)."""
    entries = dict(read_labelled(asked))
    rows = []
    for slot in range(1, SLOTS + 1):
        body = entries.get(f"Q{slot}", NO_ENTRY)
        said = _said(answers[slot - 1] if slot <= len(answers) else None, "says")
        if body == NO_ENTRY:
            what, verdict = "empty slot", None
        elif not _askable(body):
            what, verdict = "too long to ask", None
        elif said in SAYS:
            what, verdict = "answered", said
        else:
            what, verdict = "repaired to cannot-tell", "cannot-tell"
        rows.append({"slot": slot, "question": f"Q{slot}", "answer": said, "says": verdict, "what": what})
    verdicts = Counter(row["says"] for row in rows)
    whats = Counter(row["what"] for row in rows)
    return {"answers": rows, "slots": SLOTS, "asked": whats["answered"] + whats["repaired to cannot-tell"],
            "says_what_for": verdicts["says-what-for"], "does_not_say": verdicts["does-not-say"], "cannot_tell": verdicts["cannot-tell"],
            "repaired": whats["repaired to cannot-tell"], "empty": whats["empty slot"], "too_long": whats["too long to ask"]}


def question(store: object, slot: int, says: object = None) -> str:
    """The whole kit of one category room: its one entry, pasted by id from the store, and what the nine categories
    mean. Not the other entries, not which books line it is, no total. The room is called only for an entry whose
    words say what the money was for: when the room before it answered anything else, or there is no entry, the file
    starts with the line EMPTY-SLOT and holds the answer, and no model is called."""
    entries = store_pieces(store)
    body = entries.get(f"Q{slot}", NO_ENTRY)
    if body == NO_ENTRY:
        return EMPTY_SLOT + '\n{"category": "none"}\n'
    if not _askable(body) or (says is not None and _said(says, "says") != "says-what-for"):
        return EMPTY_SLOT + '\n{"category": "unknown"}\n'
    return _kit_head(entries, f"Q{slot}") + "\nCategories:\n" + "".join(f"{name}: {meaning}\n" for name, meaning in MEANINGS)


def kits_quoted(kits: list, store: object) -> dict:
    """Read-back: the entry each kit shows, as a quote of the store. Its lock holds each to the store byte for byte."""
    picks = quoted([text for kit in kits if not kit.startswith(EMPTY_SLOT) for marker in ("Entry: ", BANK_MARK) for text in after(marker, kit)],
                   store)
    return {"picks": picks, "quotes": len(picks), "empty_slots": sum(1 for kit in kits if kit.startswith(EMPTY_SLOT))}


def _said(answer: object, key: str) -> object:
    """The word a room gave, read the way the lock reads it (surrounding spaces and letter case ignored)."""
    value = answer.get(key) if isinstance(answer, dict) else None
    return value.strip().casefold() if isinstance(value, str) else None


def collect_categories(asked: str, answers: list, says: object = None) -> dict:
    """What became of each entry. An entry whose words do not say what the money was for (the room before said so,
    or could not tell) is set to unknown by this script and its category room was never called. For the others a
    script repairs what it safely can: "none" on a real entry, or anything outside the list, becomes "unknown"; an
    answer on an empty slot is ignored. Entries past the last slot are named as not asked. Nothing is dropped
    without a line here."""
    entries = dict(read_labelled(asked))
    rows, by_label = [], Counter()
    for slot in range(1, SLOTS + 1):
        body = entries.get(f"Q{slot}", NO_ENTRY)
        given = _said(answers[slot - 1] if slot <= len(answers) else None, "category")
        verdict = "says-what-for" if says is None else (says[slot - 1].get("says") if slot <= len(says) and isinstance(says[slot - 1], dict) else None)
        if body == NO_ENTRY:
            what, category, verdict = "empty slot", None, None
        elif not _askable(body):
            what, category, verdict = "too long to ask", "unknown", None
        elif verdict == "does-not-say":
            what, category = "its words do not say what the money was for", "unknown"
        elif verdict != "says-what-for":
            what, category, verdict = "a room could not tell whether its words say what the money was for", "unknown", "cannot-tell"
        elif given in CATEGORIES:
            what, category = "applied", given
        elif given == "unknown":
            what, category = "said unknown", "unknown"
        else:
            what, category = "repaired to unknown", "unknown"
        if what in ("applied", "said unknown"):
            by_label[given] += 1
        rows.append({"slot": slot, "question": f"Q{slot}", "says": verdict, "answer": given, "category": category, "what": what})
    whats = Counter(row["what"] for row in rows)
    not_understood = sum(1 for row in rows if row["says"] in ("does-not-say", "cannot-tell"))
    not_asked = [label for label, body in entries.items() if label.startswith("Q") and int(label[1:]) > SLOTS and body != NO_ENTRY]
    return {"answers": rows, "slots": SLOTS, "asked": whats["applied"] + whats["said unknown"] + whats["repaired to unknown"],
            "applied": whats["applied"], "said_unknown": whats["said unknown"], "repaired": whats["repaired to unknown"],
            "empty": whats["empty slot"], "too_long": whats["too long to ask"], "not_understood": not_understood,
            "not_asked": not_asked, "by_label": dict(sorted(by_label.items()))}


def _note(category: str, amount: str) -> str:
    if category in ("unknown", "other"):
        return "-"
    return "unusual-sign" if (_dec(amount) < 0) == (category == "income") and _dec(amount) != 0 else "-"


def _chosen(ledger: dict, collected: dict) -> tuple:
    """Per books line: the category its question got, and why a line has none."""
    groups = _groups(ledger)
    by_slot = {row["slot"]: row for row in collected["answers"]}
    chosen, why = {}, {}
    for at, rows in enumerate(groups, start=1):
        entry = by_slot.get(at)
        for row in rows:
            if entry is None:
                why[row["line"]] = "not asked: more entries than rooms"
            elif entry["category"] in CATEGORIES:
                chosen[row["line"]] = entry["category"]
            else:
                why[row["line"]] = {"said unknown": "the room answered unknown", "too long to ask": "the entry is too long to ask about",
                                    "repaired to unknown": "the room's answer was not a category"}.get(entry["what"], entry["what"])
    for row in ledger["books"]:
        if not row["description"]:
            why[row["line"]] = "the row has no description"
    return chosen, why


def apply_categories(ledger: dict, asked: str, collected: dict) -> str:
    """One row per books line: its category and who placed it. An answer to a grouped question goes to every line
    of the group."""
    if asked != ask(ledger):
        raise ValueError("out/ask.md is not the questions this ledger gives")
    chosen, _why = _chosen(ledger, collected)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(TABLE_HEAD)
    for row in ledger["books"]:
        rule = by_rule(row["description"])
        if rule:
            category, who = rule, "rule"
        elif row["line"] in chosen:
            category, who = chosen[row["line"]], "model"
        else:
            category, who = "unknown", "nobody"
        writer.writerow([row["line"], row["tx_id"], row["description"] or "(no description)", row["amount"], row["currency"], category, who,
                         _note(category, row["amount"])])
    return out.getvalue()


def _bare(description: str) -> bool:
    """Are the words only a reference, a code or a word for a movement of money? Every word must be one of: a
    movement or reference word, something with a digit in it, or one to three capital letters."""
    words = re.findall(r"[A-Za-z0-9]+", description)
    return bool(words) and all(word.lower() in BARE_WORDS or any(ch.isdigit() for ch in word) or (word.isupper() and len(word) <= 3)
                               for word in words)


def label_check(ledger: dict, asked: str, collected: dict) -> dict:
    """Script checks on every label a model gave. Two rules, each a mark with its reason, never a repair:
      bare-words  any label on an entry whose words are only a reference, a code or a movement word (transfer,
                  payment): such words cannot carry a category, whatever the label.
      bank-fees   a bank-fees label when the transaction is not on the bank side, or the bank's own words for it
                  hold no word for a charge.
    Why a mark and not a repair: neither rule is one a script can be sure of (a firm may use a short code it
    understands; a bank may name a charge in other words), so the label stays and a person is told. `checked` is
    how many labels were looked at; zero is said as plainly as any other number."""
    if asked != ask(ledger):
        raise ValueError("out/ask.md is not the questions this ledger gives")
    bank = {row["tx_id"]: row for row in ledger["bank"]}
    doubts, checked, fees = [], 0, 0
    for at, group in enumerate(_groups(ledger)[:SLOTS], start=1):
        entry = collected["answers"][at - 1]
        if entry["category"] not in CATEGORIES:
            continue
        checked += 1
        theirs = [bank[row["tx_id"]] for row in group if row["tx_id"] in bank]
        rows = [row["line"] for row in group] + [row["line"] for row in theirs]
        if _bare(group[0]["description"]):
            doubts.append({"question": entry["question"], "category": entry["category"], "rule": "bare-words",
                           "why": "its words are only a reference, a code or a word for a movement of money", "rows": rows})
        if entry["category"] == "bank-fees":
            fees += 1
            if not theirs:
                why = "the transaction is not on the bank side, where a charge by the bank would stand"
            elif not any(re.search(r"\b(?:" + "|".join(FEE_WORDS) + r")\b", row["description"].lower()) for row in theirs):
                why = "the bank's own words for it name no charge"
            else:
                continue
            doubts.append({"question": entry["question"], "category": "bank-fees", "rule": "bank-fees", "why": why, "rows": rows})
    return {"label": "bank-fees", "rules": ["bare-words", "bank-fees"], "checked": checked, "bank_fees_checked": fees,
            "doubt_count": len(doubts), "doubts": doubts, "repaired": 0, "what": "a mark with its reason; nothing is repaired"}


def category_gate(ledger: dict, asked: str, collected: object, table: str, total: dict, labels: object = None, says: object = None) -> dict:
    """The Categorise quest's gate: the collected answers follow from what each room said; applying them again gives
    the same table; every books line is there once with its own id, words, amount and currency; every category is
    from the list and agrees with who placed it; the category totals add back up to the books total; and the script
    checks on the labels, run again, give the same marks."""
    wrong = []
    rows = list(csv.DictReader(io.StringIO(table)))
    sums: dict[str, dict[str, Decimal]] = {}
    placed = Counter()
    by_model, by_table, without, unusual, doubts, not_asked, looked_at = [], [], [], [], [], 0, 0
    try:
        if not isinstance(collected, dict) or collected != collect_categories(
                asked, [{"category": row.get("answer")} for row in collected["answers"]], [{"says": row.get("says")} for row in collected["answers"]]):
            wrong.append("out/category-answers.json does not follow from the answers it records")
        if says is not None:
            first = {row.get("slot"): row.get("says") for row in (says.get("answers") if isinstance(says, dict) else None) or []}
            if says != collect_says(asked, [{"says": row.get("answer")} for row in (says.get("answers") if isinstance(says, dict) else None) or []]) \
                    or any(row["says"] != first.get(row["slot"]) for row in collected["answers"] if row["what"] != "too long to ask"):
                wrong.append("the collected answers do not carry what the rooms before them said")
        if table.splitlines()[:1] != [",".join(TABLE_HEAD)]:
            wrong.append("the table does not have the columns " + ", ".join(TABLE_HEAD))
        known = {row["line"]: row for row in ledger["books"]}
        if sorted((row.get("line") for row in rows), key=str) != sorted(known, key=str):
            wrong.append("the table does not hold every books line exactly once")
        try:
            if table != apply_categories(ledger, asked, collected):
                wrong.append("the table is not what applying the answers to the ledger gives")
        except ValueError as error:
            wrong.append(str(error))
        chosen, why = _chosen(ledger, collected)
        for row in rows:
            source = known.get(row.get("line"))
            category, who = row.get("category"), row.get("placed_by")
            if category not in CATEGORIES and category != "unknown":
                wrong.append(f"{row.get('line')}: {category} is not a category")
                continue
            if source is None or source["amount"] != row.get("amount") or source["currency"] != row.get("currency"):
                wrong.append(f"{row.get('line')}: the amount or currency is not the one that was read")
                continue
            if source["tx_id"] != row.get("tx_id") or (source["description"] or "(no description)") != row.get("description"):
                wrong.append(f"{row.get('line')}: the tx_id or description is not the one that was read")
            if who not in ("rule", "model", "nobody") or (category == "unknown") != (who == "nobody"):
                wrong.append(f"{row.get('line')}: {category} placed by {who} cannot be")
            elif who == "rule" and by_rule(source["description"]) != category:
                wrong.append(f"{row.get('line')}: the keyword table does not give {category}")
            elif who == "rule":
                by_table.append({"line": source["line"], "tx_id": source["tx_id"], "category": category,
                                 "keyword": rule_word(source["description"])[1]})
            placed["unknown" if category == "unknown" else who] += 1
            placed["unusual"] += row.get("note") == "unusual-sign"
            if row.get("note") == "unusual-sign":
                unusual.append({"line": source["line"], "tx_id": source["tx_id"], "category": category,
                                "why": "money out on income" if category == "income" else "money in on a cost category"})
            if category == "unknown":
                without.append({"line": source["line"], "tx_id": source["tx_id"], "why": why.get(source["line"], "no answer")})
            per = sums.setdefault(source["currency"], {})
            per[category] = per.get(category, Decimal(0)) + _dec(source["amount"])
        for cur in sorted(set(sums) | set(total.get("books_total", {}))):
            if sum(sums.get(cur, {}).values(), Decimal(0)) != _dec(total.get("books_total", {}).get(cur, "0")):
                wrong.append(f"the category totals in {cur} do not add up to the books total")
        groups = _groups(ledger)
        for at, group in enumerate(groups[:SLOTS], start=1):
            entry = collected["answers"][at - 1]
            if entry["category"] in CATEGORIES:
                by_model.append({"question": entry["question"], "category": entry["category"], "lines": [row["line"] for row in group]})
        not_asked = sum(1 for row in ledger["books"] if not by_rule(row["description"])) - sum(len(group) for group in groups[:SLOTS])
        if collected["not_asked"] != [f"Q{at}" for at in range(SLOTS + 1, len(groups) + 1)]:
            wrong.append("the entries named as not asked are not the ones past the last room")
        again = label_check(ledger, asked, collected)
        doubts, looked_at = again["doubts"], again["checked"]
        if labels is not None and labels != again:
            wrong.append("out/label-check.json is not what checking the labels again gives")
    except (KeyError, TypeError, AttributeError, IndexError, InvalidOperation) as error:
        wrong.append("a file of this quest could not be read: " + type(error).__name__)
        collected = collected if isinstance(collected, dict) else {}
    understood = {key: says.get(key) for key in ("slots", "asked", "says_what_for", "does_not_say", "cannot_tell", "repaired", "empty")} \
        if isinstance(says, dict) else {}
    return {"ok": not wrong, "wrong": wrong[:12],
            "checked": ["the collected answers follow from what each room said", "the answers, applied again", "every books line once",
                        "id, words, amount and currency as read", "category and who placed it agree",
                        "the category totals add up to the books total", "the script checks on the labels, run again"],
            "lines": len(rows), "placed_by_rule": placed["rule"], "placed_by_model": placed["model"], "without_category": placed["unknown"],
            "unusual_sign": placed["unusual"], "not_asked": not_asked, "answers": collected.get("answers") or [],
            "rooms": {key: collected.get(key) for key in ("slots", "asked", "applied", "said_unknown", "repaired", "empty", "too_long",
                                                         "not_understood")},
            "understood": understood,
            "by_label": collected.get("by_label") or {}, "not_asked_questions": collected.get("not_asked") or [],
            "by_model": by_model, "by_table": by_table, "without": without, "unusual": unusual, "label_doubts": doubts,
            "labels_checked": looked_at,
            "category_totals": {cur: {name: _money(value) for name, value in sorted(per.items())} for cur, per in sorted(sums.items())}}


def readiness(ledger_check: object, reconciled: object, categories: object) -> dict:
    """Can the month be closed? Computed from the three quest gates. Each thing that holds it back is one line;
    a note is something a person should know that does not hold it back."""
    ledger_check, reconciled, categories = (value if isinstance(value, dict) else {} for value in (ledger_check, reconciled, categories))
    base = ledger_check.get("base_currency", "USD")
    holding, notes = [], []
    if not (ledger_check.get("ok") is True and reconciled.get("ok") is True and categories.get("ok") is True):
        holding.append("a check of this level did not hold")
    if ledger_check.get("rows_dropped") != 0:
        holding.append(f"{ledger_check.get('rows_dropped')} rows could not be used")
    if reconciled.get("discrepancy_count") != 0:
        holding.append(f"{reconciled.get('discrepancy_count')} differences between books and bank")
    if reconciled.get("period", "unknown") == "unknown":
        why = {"ambiguous": "the request names more than one month", "unsupported": "the request asks for something other than one month",
               "none": "the request names no month and no row has a date"}.get(reconciled.get("period_source"), "")
        holding.append("the period is unknown" + (": " + why if why else ""))
    if reconciled.get("outside_count") != 0:
        holding.append(f"{reconciled.get('outside_count')} rows dated outside the period")
    if reconciled.get("undated_count") != 0:
        holding.append(f"{reconciled.get('undated_count')} rows have no usable date")
    if ledger_check.get("currency_assumed") != 0:
        holding.append(f"{ledger_check.get('currency_assumed')} rows had no currency; {base} was assumed")
    if ledger_check.get("other_currency") != 0:
        holding.append(f"{ledger_check.get('other_currency')} rows are in a currency other than {base}; nothing was converted")
    if categories.get("without_category") != 0:
        holding.append(f"{categories.get('without_category')} books lines without a category")
    if ledger_check.get("currency_column") is False:
        notes.append(f"the ledger has no currency column; every row was taken as {base}")
    if ledger_check.get("base_source") == "ambiguous":
        notes.append(f"the request names more than one currency; {base} was taken as the base")
    if ledger_check.get("masked"):
        notes.append(f"{ledger_check['masked']} descriptions had a card number or credential removed")
    if ledger_check.get("repaired"):
        notes.append(f"{ledger_check['repaired']} rows had a number or date format repaired")
    if categories.get("label_doubts"):
        holding.append(f"{len(categories['label_doubts'])} labels given by a model that a script check doubts")
    if categories.get("not_asked"):
        notes.append(f"{categories['not_asked']} lines the keyword table could not place were not asked about")
    return {"ready_to_close": not holding, "holding_back": holding, "notes": notes,
            "reconciled_zero_diff": bool(reconciled.get("ok") is True and reconciled.get("reconciles") is True), "base_currency": base}


# ---- Figures: one labelled line per figure, written by rule ---------------------------------------------------

_PERIOD_WORDS = {"request": "taken from the request", "data": "taken from the dates of the books rows",
                 "none": "the request names no month and no row has a date", "ambiguous": "the request names more than one month",
                 "unsupported": "the request asks for something other than one month"}
METHOD_NOTES = (
    "Books and bank are matched by transaction id only; the same payment under two ids shows as two differences.",
    "Nothing is converted between currencies; totals stay per currency.",
    "A category comes from a keyword table and, where the table has no word, from one label a model picked; no lock proves that label right.",
    "The second look on a category is a mark by the same model; nothing acts on it.",
)


def _refs(labels: list) -> str:
    return (" (row " if len(labels) == 1 else " (rows ") + ", ".join(labels) + ")" if labels else ""


def fig_period(when: dict, ledger: dict) -> str:
    """PE: the period and two counts. PO: one line per row dated outside it. PU: one line per row with no date."""
    lines = labelled("PE", [f"Period: {when['period']} ({_PERIOD_WORDS.get(when['period_source'], 'unknown')})",
                            f"Rows dated outside the period: {when['outside_count']}",
                            f"Rows without a usable date: {when['undated_count']}"])
    lines += labelled("PO", [f"{row['tx_id']} on the {row['side']} side is dated {row['date']}, outside the period" + _refs([row["line"]])
                             for row in when["outside"]])
    lines += labelled("PU", [f"{row['tx_id']} on the {side} side has no usable date" + _refs([row["line"]])
                             for side in ("books", "bank") for row in ledger[side] if not row["date"]])
    return lines


def fig_totals(total: dict, matched: dict) -> str:
    """TT: per currency the two totals, their difference and the sum of the listed differences; then the rows read and the two counts of the match."""
    texts = []
    for cur in sorted(total["difference"]):
        texts += [f"Books total {cur}: {total['books_total'][cur]}", f"Bank total {cur}: {total['bank_total'][cur]}",
                  f"Books minus bank {cur}: {total['difference'][cur]}",
                  f"Sum of the listed differences {cur}: {matched['difference_sum'].get(cur, '0.00')}"]
    texts += [f"Rows read: books {total['books_rows']}, bank {total['bank_rows']}", f"Transactions that agree: {matched['matched']}",
              f"Differences found: {matched['discrepancy_count']}"]
    return labelled("TT", texts)


def fig_differences(matched: dict, ledger: dict) -> str:
    """DF: one line per difference, naming the ledger rows it stands on."""
    line_of = {side: {row["tx_id"]: row["line"] for row in ledger[side]} for side in ("books", "bank")}
    texts = []
    for entry in matched["discrepancies"]:
        rows = [line_of[side][entry["tx_id"]] for side in ("books", "bank") if entry["tx_id"] in line_of[side]]
        texts.append(f"{entry['label']} {entry['tx_id']} {entry['rule'].replace('_', ' ')}: {entry['detail']}"
                     + (f", difference {entry['difference']}" if "difference" in entry else "") + _refs(rows))
    return labelled("DF", texts or ["No difference between books and bank was found."])


def fig_categories(categories: dict) -> str:
    """CT: the total of each category per currency. CC: the counts. CR: one line per books line the keyword table
    placed, with the keyword. CM: one line per entry a model placed. CK: how many model labels the script checks
    looked at. CD: one line per doubt of a script check. CS: one line per unusual sign. CU: one line per books line
    that has no category, with the reason."""
    lines = labelled("CT", [f"{name}: {value} {cur}" for cur, per in categories["category_totals"].items() for name, value in per.items()])
    lines += labelled("CC", [f"Books lines: {categories['lines']}; placed by the keyword table: {categories['placed_by_rule']}; placed by "
                             f"a model: {categories['placed_by_model']}; without a category: {categories['without_category']}; with an "
                             f"unusual sign: {categories['unusual_sign']}"])
    lines += labelled("CR", [f"{item['tx_id']} was placed in {item['category']} by the keyword table, on the keyword \"{item['keyword']}\""
                             + _refs([item["line"]]) for item in categories["by_table"]])
    lines += labelled("CM", [f"Entry {item['question']} was placed in {item['category']} by a model; books lines it stands for: "
                             f"{len(item['lines'])}" + _refs(item["lines"]) for item in categories["by_model"]])
    lines += labelled("CK", [f"Labels given by a model that the script checks looked at: {categories['labels_checked']}; doubted: "
                             f"{len(categories['label_doubts'])}"])
    lines += labelled("CD", [f"Entry {item['question']} was labelled {item['category']} by a model and a script check doubts it: {item['why']}"
                             + _refs(item["rows"]) for item in categories["label_doubts"]])
    lines += labelled("CS", [f"{item['tx_id']} is in {item['category']} with an unusual sign: {item['why']}" + _refs([item["line"]])
                             for item in categories["unusual"]])
    lines += labelled("CU", [f"{item['tx_id']} has no category: {item['why']}" + _refs([item["line"]]) for item in categories["without"]])
    return lines


def fig_ready(ready: dict) -> str:
    """RD: the yes or no on closing. RH: one line per thing that holds it back."""
    return (labelled("RD", ["Can the month be closed: " + ("yes" if ready["ready_to_close"] else "no") + " (computed; a person decides)"])
            + labelled("RH", ["Held back by: " + reason for reason in ready["holding_back"]]))


def fig_known(ledger: dict, ready: dict) -> str:
    """KP: one line per row of the file that was not used. KA: one per row kept with something assumed. KN: the
    notes. KM: how the level works, where that limits what the figures mean."""
    line_of = {row["row"]: row["line"] for side in ("books", "bank") for row in ledger[side]}
    dropped, assumed = [], []
    for problem in ledger["problems"]:
        detail = mask(str(problem["detail"]))[0]
        if problem["kept"]:
            assumed.append(f"File row {problem['row']} was kept with something assumed: {detail}" + _refs([line_of[problem["row"]]]))
        else:
            dropped.append(f"File row {problem['row']} was not used: {problem['rule'].replace('_', ' ')} - {detail}"
                           + _refs([f"X{len(dropped) + 1}"]))
    return labelled("KP", dropped) + labelled("KA", assumed) + labelled("KN", ready["notes"]) + labelled("KM", METHOD_NOTES)


FIG_PARTS = ("period", "totals", "differences", "categories", "ready", "known")


def fig_part(name: str, files: dict) -> str:
    """One kind of figure lines from the computed files. The figures gate calls the same function again."""
    if name == "period":
        return fig_period(files["period"], files["ledger"])
    if name == "totals":
        return fig_totals(files["totals"], files["match"])
    if name == "differences":
        return fig_differences(files["match"], files["ledger"])
    if name == "categories":
        return fig_categories(files["categories"])
    if name == "ready":
        return fig_ready(files["ready"])
    if name == "known":
        return fig_known(files["ledger"], files["ready"])
    raise ValueError("no such kind of figure line: " + name)


def figures_sheet(parts: list) -> str:
    sheet = "".join(part if part.endswith("\n") or not part else part + "\n" for part in parts)
    labels = [label for label, _text in read_labelled(sheet)]
    if len(set(labels)) != len(labels):
        raise ValueError("a label is used twice on the figures sheet")
    return sheet


def expected_counts(files: dict) -> dict:
    """How many lines of each kind the sheet must have, counted from the computed files and not from the sheet."""
    ledger, when, matched, total, categories, ready = (files[name] for name in ("ledger", "period", "match", "totals", "categories", "ready"))
    return {"PE": 3, "PO": when["outside_count"], "PU": when["undated_count"], "TT": 4 * len(total["difference"]) + 3,
            "DF": max(1, matched["discrepancy_count"]), "CT": sum(len(per) for per in categories["category_totals"].values()), "CC": 1,
            "CR": categories["placed_by_rule"], "CM": len(categories["by_model"]), "CK": 1, "CD": len(categories["label_doubts"]),
            "CS": categories["unusual_sign"], "CU": categories["without_category"], "RD": 1, "RH": len(ready["holding_back"]),
            "KP": ledger["dropped"], "KA": sum(1 for problem in ledger["problems"] if problem["kept"]), "KN": len(ready["notes"]),
            "KM": len(METHOD_NOTES)}


def figures_gate(sheet: str, files: dict) -> dict:
    """The Figures quest's gate. Three checks that do not lean on each other: every number on the sheet is a number
    of a computed file; the sheet has as many lines of each kind as the computed files hold things; and writing
    the sheet again from the computed files gives the same sheet."""
    wrong, unsourced, checked, wrong_counts = [], [], 0, {}
    labels = [label for label, _text in read_labelled(sheet)]
    try:
        unsourced, checked = unsourced_numbers(sheet, [files[name] for name in ("ledger", "ledger_check", "period", "match", "totals",
                                                                               "categories", "ready")])
        counts = expected_counts(files)
        have = Counter(label[:2] for label in labels)
        wrong_counts = {prefix: {"expected": counts.get(prefix, 0), "on_sheet": have.get(prefix, 0)}
                        for prefix in sorted(set(counts) | set(have)) if counts.get(prefix, 0) != have.get(prefix, 0)}
        if sheet != figures_sheet([fig_part(name, files) for name in FIG_PARTS]):
            wrong.append("out/figures.md is not what the computed files give")
        if len(read_labelled(sheet)) != len([line for line in sheet.split("\n") if line]):
            wrong.append("a line of the sheet has no label")
    except (KeyError, TypeError, AttributeError, IndexError, ValueError, InvalidOperation) as error:
        wrong.append("a file of this quest could not be read: " + type(error).__name__)
    if unsourced:
        wrong.append("a number on the sheet is in no computed file")
    if wrong_counts:
        wrong.append("the sheet does not have one line per thing")
    return {"ok": not wrong, "wrong": wrong[:12], "unsourced": unsourced[:20], "wrong_counts": wrong_counts,
            "checked": ["every number on the sheet is a number of a computed file", "one line per thing, counted from the computed files",
                        "the sheet, written again from the computed files"],
            "numbers_checked": checked, "lines": len(labels)}


# ---- Report: sheet lines and ledger rows pasted by id ---------------------------------------------------------

SECTIONS = {"answer": ("Can the month be closed", ("RD", "RH")),
            "period": ("Period", ("PE", "PO", "PU")),
            "totals": ("Totals", ("TT",)),
            "differences": ("Differences between books and bank", ("DF",)),
            "categories": ("By category:", ("CT", "CC", "CR", "CM", "CK", "CD", "CS", "CU")),
            "known": ("Known failures and limits", ("KP", "KA", "KN", "KM"))}
SECTION_ORDER = ("answer", "period", "totals", "differences", "categories", "known")
FIGURE_MARK, ROW_MARK = "- ", "  = "
_ROW_REF = re.compile(r"\(rows? ([A-Z]\d+(?:, [A-Z]\d+)*)\)$")
HEAD = ('# Close summary\n\nEvery line that starts with "- " is a line of the figures sheet, and every line that starts with "= " is a '
        "row of the ledger named by the line above it. Both are pasted whole, by id; every figure was computed by a script.\n")
TAIL = "Nothing was approved, paid or sent. A person decides whether the month is closed.\n"


def row_refs(text: str) -> list:
    hit = _ROW_REF.search(text)
    return hit.group(1).split(", ") if hit else []


def paste_part(name: str, figures: object, rows: object) -> str:
    """One section of the summary: the lines of the sheet that belong to it, pasted whole by id, each followed by
    the ledger rows it names, pasted whole by id. No figure and no word of a row is typed here."""
    title, prefixes = SECTIONS[name]
    sheet, ledger_rows = store_pieces(figures), store_pieces(rows)
    out = ["## " + title, ""]
    for prefix in prefixes:
        for label, text in sheet.items():
            if re.fullmatch(prefix + r"\d+", label):
                out.append(FIGURE_MARK + text)
                for ref in row_refs(text):
                    if ref not in ledger_rows:
                        raise ValueError(f"{label} names row {ref}, which is not in the store of rows")
                    out.append(ROW_MARK + ledger_rows[ref])
    return "\n".join(out) + "\n"


def join_summary(parts: list) -> str:
    return "\n".join(part.rstrip("\n") + "\n" for part in [HEAD] + list(parts) + [TAIL])


def summary_quoted(text: str, store: object, marker: str) -> dict:
    """Read-back: every line of the summary pasted under this marker, as a quote of its store."""
    picks = quoted(after(marker, text), store)
    return {"picks": picks, "quotes": len(picks)}


def leak_check(files: dict) -> dict:
    """The old pack's redaction linter as a room: the files a person will read hold no card number and no credential."""
    findings = [{"file": name, "rule": rule} for name, body in files.items() for rule in find_leaks(body)]
    return {"ok": not findings, "files_scanned": len(files), "findings": findings}


def report_gate(text: str, figures: object, rows: object, ledger_check: object, reconciled: object, categories: object, ready: object,
                leak: object, figures_check: object) -> dict:
    """The Report quest's gate. The summary is the sheet and the rows it names and nothing else: no digit stands
    outside a pasted line; every pasted line is a stored piece; every line of the sheet is in it; every row a line
    names follows that line; the known failures are under their heading; pasting again gives the same summary; the
    readiness is what the quest gates give; the leak check is clean."""
    wrong = []
    pasted_rows = 0
    try:
        sheet, ledger_rows = store_pieces(figures), store_pieces(rows)
        lines = text.split("\n")
        outside = [line for line in lines if not line.startswith(FIGURE_MARK) and not line.startswith(ROW_MARK)]
        with_digit = [line for line in outside if re.search(r"\d", line)]
        if with_digit:
            wrong.append("a figure stands outside a pasted line: " + with_digit[0][:80])
        pasted = after(FIGURE_MARK, text)
        if [line for line in pasted if line not in set(sheet.values())]:
            wrong.append("a line marked as a line of the sheet is not one")
        if [line for line in after(ROW_MARK, text) if line not in set(ledger_rows.values())]:
            wrong.append("a line marked as a row of the ledger is not one")
        left_out = [label for label, piece in sheet.items() if piece not in pasted]
        if left_out:
            wrong.append("lines of the figures sheet are not in the summary: " + ", ".join(left_out[:12]))
        if len(pasted) != len(sheet):
            wrong.append("a line of the figures sheet is in the summary more than once")
        for at, line in enumerate(lines):
            if not line.startswith(FIGURE_MARK):
                continue
            named = [ledger_rows.get(ref) for ref in row_refs(line[len(FIGURE_MARK):])]
            follow = []
            for later in lines[at + 1:]:
                if not later.startswith(ROW_MARK):
                    break
                follow.append(later[len(ROW_MARK):])
            pasted_rows += len(follow)
            if follow != named:
                wrong.append("the rows under a line are not the rows it names: " + line[:60])
        title = "## " + SECTIONS["known"][0]
        tail = text[text.find(title):] if title in text else ""
        for label, piece in sheet.items():
            if label[:2] in SECTIONS["known"][1] and FIGURE_MARK + piece + "\n" not in tail:
                wrong.append(f"{label} is not under the known failures")
        if text != join_summary([paste_part(name, figures, rows) for name in SECTION_ORDER]):
            wrong.append("out/close-summary.md is not what pasting the stores gives")
        if ready != readiness(ledger_check, reconciled, categories):
            wrong.append("out/readiness.json is not what the quest gates give")
        if not (isinstance(figures_check, dict) and figures_check.get("ok") is True):
            wrong.append("the Figures gate did not clear")
        if not (isinstance(leak, dict) and leak.get("ok") is True and leak.get("files_scanned") == LEAK_FILES and leak.get("findings") == []):
            wrong.append("the leak check did not come back clean")
        if find_leaks(text):
            wrong.append("a card number or credential is in the summary")
    except (KeyError, TypeError, AttributeError, ValueError, InvalidOperation) as error:
        wrong.append("a file of this quest could not be read: " + type(error).__name__)
    return {"ok": not wrong, "wrong": wrong[:12],
            "checked": ["no digit outside a pasted line", "every pasted line is a stored piece", "every line of the sheet is in the summary once",
                        "every row a line names follows it", "the known failures are under their heading",
                        "the summary, pasted again from the stores", "the readiness, computed again", "the leak check is clean"],
            "summary_sha256": _sha(text), "figure_lines": len(after(FIGURE_MARK, text)), "ledger_rows": pasted_rows,
            "ready_to_close": bool(isinstance(ready, dict) and ready.get("ready_to_close") is True)}


# ---- Second look ---------------------------------------------------------------------------------------------

ANSWER_PREFIXES = ("RD", "RH", "PE", "TT", "CC")


def answer_kit(figures: object) -> str:
    """The lines of the sheet a reader looks at first (the yes or no, what holds it back, the period, the totals,
    the counts), pasted by id under labels H01.., as many as fit the room's small budget. The rest are counted."""
    sheet = store_pieces(figures)
    texts, size, skipped = [], 0, 0
    for prefix in ANSWER_PREFIXES:
        for label, text in sheet.items():
            if not re.fullmatch(prefix + r"\d+", label) or (prefix == "PE" and label != "PE01"):
                continue
            cost = len(text.encode("utf-8")) + 100
            if size + cost > ANSWER_BUDGET:
                skipped += 1
                continue
            size += cost
            texts.append(text)
    return labelled("H", texts) + f"Not shown: {skipped} more lines of this kind\n"


PLANTED_KINDS = {PLANTED_MISFIT: "misfit", PLANTED_FIT: "fit", PLANTED_NEAR: "near-miss", PLANTED_MISFIT_2: "misfit-2"}


def _fit_question(slot: int) -> int | None:
    """Fit slots 4, 16, 17 and 18 are planted; the others stand for questions 1..14 in order."""
    if slot in PLANTED_KINDS:
        return None
    return slot if slot < PLANTED_MISFIT else slot - 1


def _decoys(entry: str, given: str, avoid: tuple = ()) -> list:
    """Two other named categories, picked by the entry's own fingerprint so that a kit is the same in every run."""
    pool = [name for name in SPECIFIC if name != given and name not in avoid]
    return sorted(pool, key=lambda name: _sha(entry + "|" + name))[:2]


def fit_case(store: object, categories: dict, slot: int) -> dict | None:
    """What one second-look room is asked, and what a script knows about it that the room is not told: the label
    the entry was given (`given`) and, for a planted entry, the right answer (`right`). None: nothing to judge.

    The room is blind. It is shown the entry and a short list of labels with their meanings (the given one and two
    others, in an order fixed by the entry's fingerprint, `other` always third when it is one of them; then unknown
    and none-of-these) and picks one itself. Planted entries: slot 4 a misfit whose words sit near a label on the
    list; slot 18 a second misfit whose words share nothing with any label (for both, the right label is not on the
    list, so the right answer is none-of-these); slot 16 a fit; slot 17 a near miss (the given label is close and
    wrong, and the right one is also on the list)."""
    entries = store_pieces(store)
    planted = PLANTED_KINDS.get(slot, "")
    if planted:
        words = [text.casefold() for label, text in entries.items() if label.startswith("Q")]
        pairs = {"misfit": CONTROLS, "fit": FIT_CONTROLS, "near-miss": NEAR_CONTROLS, "misfit-2": MISFIT2_CONTROLS}[planted]
        free = [pair for pair in pairs if not any(pair[0].casefold() in text for text in words)] or list(pairs)
        seed = int(_sha(json.dumps(categories.get("category_totals"), sort_keys=True)), 16)
        pick = free[seed % len(free)]
        entry, given = pick[0] + " | -40.00 USD", pick[1]
        head = "Entry: " + entry + "\n"
        if planted == "misfit":
            right, names = NONE_FITS, [given] + _decoys(entry, given, (dict(FIT_CONTROLS)[pick[0]],))
        elif planted == "misfit-2":
            right, names = NONE_FITS, [given] + _decoys(entry, given)
        elif planted == "fit":
            right, names = given, [given] + _decoys(entry, given)
        else:
            right, names = pick[2], [given, pick[2]] + _decoys(entry, given, (pick[2],))[:1]
        question = ""
    else:
        question = f"Q{_fit_question(slot)}"
        placed = {item["question"]: item["category"] for item in categories.get("by_model") or []}
        if question not in placed or question not in entries:
            return None
        entry, given, right = entries[question], placed[question], ""
        head = _kit_head(entries, question)
        names = [given] + _decoys(entry, given)
    names = sorted(names, key=lambda name: (name == "other", _sha(entry + "/" + name)))
    return {"slot": slot, "question": question, "planted": planted, "given": given, "right": right, "head": head,
            "choices": names + ["unknown", NONE_FITS]}


def fit_slot(store: object, categories: dict, slot: int) -> str:
    """The whole kit of one second-look room: one entry (pasted by id, with the bank's own words where the bank side
    has the same transaction), a short list of labels with one line of meaning each, and the answers it may give.
    The label the entry was given is on the list and is not marked. A slot with nothing to judge is answered here."""
    case = fit_case(store, categories, slot)
    if case is None:
        return EMPTY_SLOT + '\n{"fits": "empty"}\n'
    meaning = dict(MEANINGS, **FIT_MEANINGS)
    return (case["head"] + "\nChoices:\n" + "".join(f"{name}: {meaning[name]}\n" for name in case["choices"])
            + "\nAnswer with one of: " + ", ".join(case["choices"]) + "\n")


def fit_marks(first_slot: int, kits: list, spots: list, store: object, categories: dict) -> dict:
    """What the second-look rooms of these slots picked, compared by this script with the label each entry was
    given (the rooms were not told it). One row per slot that held an entry. For a planted entry two things are
    recorded apart: whether the pick is the right answer, and whether the room turned down the label that was
    planted (it can turn it down and still pick another wrong one)."""
    entries, empty = [], 0
    for slot, (kit, spot) in enumerate(zip(kits, spots), start=first_slot):
        case = fit_case(store, categories, slot)
        if case is None or kit.startswith(EMPTY_SLOT):
            empty += 1
            continue
        picked = _said(spot, "fits")
        readable = picked in case["choices"]
        if kit != fit_slot(store, categories, slot):
            verdict = "kit changed"
        elif not readable:
            verdict = "unreadable"
        elif case["planted"]:
            verdict = "right" if picked == case["right"] else "wrong"
        else:
            verdict = "agrees" if picked == case["given"] else "disagrees"
        row = {"slot": slot, "question": case["question"], "given": case["given"], "picked": picked if isinstance(picked, str) else None,
               "verdict": verdict, "planted": case["planted"]}
        if case["planted"]:
            row.update(right_answer=case["right"], turned_down_planted_label=bool(readable and picked != case["given"]))
        entries.append(row)
    return {"entries": entries, "empty_slots": empty, "slots": len(kits)}


def marks(spot_answers: object, answer_store: object, parts: list) -> dict:
    """The second look, collected. One mark on the summary (with the ids of the lines it pointed at), one blind pick
    per entry a model placed, compared with the label it was given, and for each planted entry whether it was judged
    right and whether the planted label was turned down. Reported; nothing acts on it."""
    given = _said(spot_answers, "answers")
    known = store_pieces(answer_store) if isinstance(answer_store, dict) else {}
    where = [label for label in pick_ids(spot_answers.get("where") if isinstance(spot_answers, dict) else None) if label in known]
    answers = {"answer": given if given in ("yes", "no") else "unreadable", "where": where if given == "yes" else [],
               "lines_shown": len(known)}
    answers["note"] = {"yes": "says the lines shown give what the request asks for",
                       "no": "says the lines shown do not give what the request asks for; for the owner to read",
                       "unreadable": "gave no usable answer"}[answers["answer"]]
    entries = [entry for part in parts for entry in (part.get("entries") if isinstance(part, dict) else None) or []]
    empty = sum((part.get("empty_slots") or 0) if isinstance(part, dict) else 0 for part in parts)
    real = [entry for entry in entries if not entry["planted"]]
    seen = {entry["planted"]: entry for entry in entries if entry["planted"]}
    planted = {}
    for kind in PLANTED_KINDS.values():
        entry = seen.get(kind)
        planted[kind] = {"judged_right": bool(entry and entry["verdict"] == "right"), "picked": entry["picked"] if entry else None,
                         "right_answer": entry["right_answer"] if entry else None, "planted_label": entry["given"] if entry else None,
                         "turned_down_planted_label": bool(entry and entry["turned_down_planted_label"])}
    doubted = [entry for entry in real if entry["verdict"] == "disagrees"]
    unreadable = [entry for entry in real if entry["verdict"] not in ("agrees", "disagrees")]
    missed = [kind for kind, item in planted.items() if not item["judged_right"]]
    if missed:
        note = "judged the planted " + ", ".join(missed) + " wrong; its picks on the real entries carry little weight"
    elif doubted:
        note = f"judged all four planted entries right and picked another label for {len(doubted)} of {len(real)} entries; for the owner to read"
    else:
        note = f"judged all four planted entries right and picked the same label as the first room for all {len(real)} entries a model placed"
    return {"answers_request": answers,
            "categories_fit": {"entries": real, "slots": FIT_SLOTS, "asked": len(real), "agreed": len(real) - len(doubted) - len(unreadable),
                               "disagreed": len(doubted), "unreadable": len(unreadable), "empty_slots": empty,
                               "doubted": [entry["question"] for entry in doubted], "planted": planted,
                               "planted_misfit_caught": planted["misfit"]["judged_right"], "planted_fit_accepted": planted["fit"]["judged_right"],
                               "planted_near_miss_caught": planted["near-miss"]["judged_right"],
                               "planted_second_misfit_caught": planted["misfit-2"]["judged_right"], "note": note},
            "acted_on": False}


DOUBT_MARK = "* "
DOUBTS_TITLE = "## Second look (marks only; nothing acted on them)"


def doubts_text(second_look: object, categories: dict, rows: object) -> str:
    """The second look in words a person reads, written after it ran: its mark on the request, one line per planted
    entry (judged right or wrong, and whether the planted label was turned down), and one line per entry where its
    blind pick was not the label the first room gave, with the ledger rows of that entry pasted whole, by id."""
    look = second_look if isinstance(second_look, dict) else {}
    fit, asked = look.get("categories_fit") or {}, look.get("answers_request") or {}
    ledger_rows = store_pieces(rows)
    lines_of = {item["question"]: item["lines"] for item in categories.get("by_model") or []}
    out = [DOUBTS_TITLE, "", DOUBT_MARK + "On the request: the second look " + str(asked.get("note", "gave no usable answer")) + ".",
           DOUBT_MARK + "On the categories: the second look " + str(fit.get("note", "gave no usable answer")) + "."]
    for kind, item in (fit.get("planted") or {}).items():
        if item["judged_right"]:
            how = "judged right"
        elif item["picked"] is None:
            how = "no usable answer"
        elif kind == "fit":
            how = "judged wrong: it turned down the right label"
        elif item["turned_down_planted_label"]:
            how = "judged wrong: it turned down the planted label and picked another wrong answer"
        else:
            how = "judged wrong: it took the planted label"
        out.append(f"{DOUBT_MARK}Planted {kind}: {how}.")
    listed = 0
    for entry in fit.get("entries") or []:
        if entry["verdict"] == "agrees":
            continue
        listed += 1
        what = "picked " + str(entry["picked"]) if entry["verdict"] == "disagrees" else "gave no usable answer"
        refs = lines_of.get(entry["question"], [])
        out.append(f"{DOUBT_MARK}Entry {entry['question']}: a model labelled it {entry['given']}; the second look, not shown that label, "
                   f"{what}" + _refs(refs))
        for ref in refs:
            if ref not in ledger_rows:
                raise ValueError(f"row {ref} is not in the store of rows")
            out.append(ROW_MARK + ledger_rows[ref])
    if not listed:
        out.append(DOUBT_MARK + "No entry a model placed was doubted.")
    return "\n".join(out) + "\n"


def join_report(summary_text: str, doubts: str) -> str:
    """The file a person reads last: the close summary, whole, then the second look."""
    return summary_text.rstrip("\n") + "\n\n" + doubts


# ---- Level gate --------------------------------------------------------------------------------------------------

def close_receipt(text: str, ledger_check: object, reconciled: object, categories: object, report: object, ready: object,
                  second_look: object = None, task: str = "", figures_check: object = None, quotes_check: object = None,
                  doubts: str = "", full_report: str = "", rows: object = None) -> dict:
    """The level's gate. It reads every quest gate and the summary, computes the readiness again and compares, and
    reports the second look's marks without acting on them. It lists every known failure: what was left out, not
    asked, unknown, doubted or held back, each with a count. Approval and payment are a person's acts, so approved
    and payment_sent are always false. payload_sha256 is what an approver would sign against: it covers the starter
    file's own digest, every figure and the summary, so a change to any of them changes it."""
    ledger_check, reconciled, categories, report, ready, figures_check, quotes_check = (
        value if isinstance(value, dict) else {} for value in (ledger_check, reconciled, categories, report, ready, figures_check, quotes_check))
    second_look = second_look if isinstance(second_look, dict) else {}
    gates = {"know_the_ledger": ledger_check, "reconcile": reconciled, "categorise": categories, "figures": figures_check, "report": report,
             "quotes": quotes_check}
    failed = [name for name, gate in gates.items() if gate.get("ok") is not True
              or (name != "quotes" and not (isinstance(gate.get("checked"), list) and gate["checked"]))]
    summary_digest = _sha(text)
    if not text.strip() or report.get("summary_sha256") != summary_digest:
        failed.append("the summary is not the one the Report gate checked")
    if ready != readiness(ledger_check, reconciled, categories) or report.get("ready_to_close") is not ready.get("ready_to_close"):
        failed.append("the readiness is not what the quest gates give")
    try:
        for cur, per in (categories.get("category_totals") or {}).items():
            if sum((_dec(value) for value in per.values()), Decimal(0)) != _dec((reconciled.get("books_total") or {}).get(cur, "0")):
                failed.append(f"the category totals in {cur} are not the books total the Reconcile gate holds")
    except (TypeError, AttributeError, InvalidOperation):
        failed.append("the category totals could not be read")
    try:
        if doubts != doubts_text(second_look, categories, rows):
            failed.append("the second look as written is not what the second look said")
        if full_report != join_report(text, doubts):
            failed.append("the report is not the summary followed by the second look")
    except (KeyError, TypeError, AttributeError, ValueError):
        failed.append("the second look as written could not be checked")
    checks_hold = not failed
    holding = ([] if checks_hold else ["a check of this level did not hold"]) + [
        reason for reason in ready.get("holding_back") or [] if reason != "a check of this level did not hold"]
    rooms = categories.get("rooms") or {}
    fit = second_look.get("categories_fit") or {}
    asked_about = second_look.get("answers_request") or {}
    counts = {"category_rooms": {"slots": rooms.get("slots"), "asked": rooms.get("asked"), "applied": rooms.get("applied"),
                                 "said_unknown": rooms.get("said_unknown"), "repaired_to_unknown": rooms.get("repaired"),
                                 "empty": rooms.get("empty"), "too_long_to_ask": rooms.get("too_long"),
                                 "entries_not_asked": len(categories.get("not_asked_questions") or []), "by_label": categories.get("by_label") or {}},
              "says_what_for_rooms": categories.get("understood") or {},
              "labels_checked_by_a_script": categories.get("labels_checked"),
              "second_look_rooms": {"slots": fit.get("slots"), "asked": fit.get("asked"), "agreed": fit.get("agreed"),
                                    "disagreed": fit.get("disagreed"), "unreadable": fit.get("unreadable"), "empty": fit.get("empty_slots")},
              "quotes_held_to_a_store": quotes_check.get("quotes"), "quote_files": quotes_check.get("per_file") or {},
              "figure_lines": figures_check.get("lines"), "numbers_checked_against_a_source": figures_check.get("numbers_checked")}
    known = {"rows_not_used": ledger_check.get("rows_dropped") or 0,
             "rows_without_a_date": reconciled.get("undated_count") or 0,
             "rows_with_an_assumed_currency": ledger_check.get("currency_assumed") or 0,
             "rows_in_another_currency": ledger_check.get("other_currency") or 0,
             "differences": reconciled.get("discrepancy_count") or 0,
             "period_unknown": 1 if reconciled.get("period", "unknown") == "unknown" else 0,
             "rows_outside_the_period": reconciled.get("outside_count") or 0,
             "books_lines_without_a_category": categories.get("without_category") or 0,
             "books_lines_not_asked_about": categories.get("not_asked") or 0,
             "answers_repaired_to_unknown": rooms.get("repaired") or 0,
             "entries_whose_words_do_not_say_what_for": rooms.get("not_understood") or 0,
             "labels_doubted_by_a_script_check": len(categories.get("label_doubts") or []),
             "second_look_picked_another_label": fit.get("disagreed") or 0,
             "second_look_unreadable": fit.get("unreadable") or 0,
             "second_look_planted_entries_misjudged": sum(
                 0 if ((fit.get("planted") or {}).get(kind) or {}).get("judged_right") is True else 1 for kind in PLANTED_KINDS.values()),
             "second_look_says_the_request_is_not_answered": 0 if asked_about.get("answer") == "yes" else 1,
             "checks_failed": len(failed)}
    payload = {"source_sha256": ledger_check.get("source_sha256"), "base_currency": ledger_check.get("base_currency"),
               "period": reconciled.get("period"), "period_source": reconciled.get("period_source"),
               "rows_in_file": ledger_check.get("rows_in_file"), "rows_dropped": ledger_check.get("rows_dropped"),
               "currency_assumed": ledger_check.get("currency_assumed"), "other_currency": ledger_check.get("other_currency"),
               "books_total": reconciled.get("books_total"), "bank_total": reconciled.get("bank_total"), "difference": reconciled.get("difference"),
               "matched": reconciled.get("matched"), "discrepancy_count": reconciled.get("discrepancy_count"),
               "outside_count": reconciled.get("outside_count"), "undated_count": reconciled.get("undated_count"),
               "category_totals": categories.get("category_totals"), "without_category": categories.get("without_category"),
               "ready_to_close": bool(checks_hold and ready.get("ready_to_close") is True), "holding_back": holding,
               "summary_sha256": summary_digest, "request_sha256": _sha(task)}
    digest = _sha(json.dumps(payload, sort_keys=True, separators=(",", ":")))
    return {"period": str(reconciled.get("period") or "unknown"), "request": task.strip(), "summary": text, "report": full_report,
            "checks_hold": checks_hold, "checks_failed": failed,
            "gates": {name: gate.get("ok") is True for name, gate in gates.items()},
            "reconciled_zero_diff": bool(checks_hold and ready.get("reconciled_zero_diff") is True),
            "ready_to_close": payload["ready_to_close"], "holding_back": holding, "notes": ready.get("notes") or [],
            "counts": counts, "known_failures": known, "known_failure_count": sum(known.values()),
            "left_out": [item for item in categories.get("without") or []],
            "not_asked": categories.get("not_asked_questions") or [],
            "doubted_by_a_script_check": list(dict.fromkeys(item["question"] for item in categories.get("label_doubts") or [])),
            "planted_entries": fit.get("planted") or {},
            "doubted_by_the_second_look": fit.get("doubted") or [],
            "payload": payload, "payload_sha256": digest,
            "second_look": second_look, "marks_acted_on": False,
            "preparer": "script rooms of this level", "approver": "", "approved": False,
            "payment_sent": False, "auto_wire_payment": False}


# ---- dispatch ----------------------------------------------------------------------------------------------------

def _json(value: object) -> str:
    return json.dumps(value, indent=1, ensure_ascii=False) + "\n"


def _cleared(gate: object, name: str) -> None:
    """A room that opens a quest reads the gate of the quest before it."""
    if not isinstance(gate, dict) or gate.get("ok") is not True:
        raise ValueError(name + " did not clear")


QUESTION_KITS = ["out/question-%d.md" % slot for slot in range(1, SLOTS + 1)]
SAYS_KITS = ["out/says-kit-%d.md" % slot for slot in range(1, SLOTS + 1)]
SAYS_ANSWERS = ["out/says-%d.json" % slot for slot in range(1, SLOTS + 1)]
CATEGORY_ANSWERS = ["out/category-%d.json" % slot for slot in range(1, SLOTS + 1)]
FIT_KITS = ["out/fit-slot-%d.md" % slot for slot in range(1, FIT_SLOTS + 1)]
FIT_ANSWERS = ["out/spot-fit-%d.json" % slot for slot in range(1, FIT_SLOTS + 1)]
FIT_PARTS = {"a": (1, 7), "b": (8, 14), "c": (15, FIT_SLOTS)}   # a collector reads at most 16 files
FIG_FILES = ["out/fig-%s.md" % name for name in FIG_PARTS]
PART_FILES = ["out/part-%s.md" % name for name in SECTION_ORDER]
QUOTE_FILES = ["rows-quoted", "questions-quoted", "figures-quoted", "summary-quoted", "summary-rows-quoted", "answer-kit-quoted", "fit-quoted",
               "doubts-quoted", "says-quoted"]
LEAK_READ = ["out/close-summary.md", "out/categorised.csv", "out/rows.md", "out/figures.md"]
FIG_SOURCES = {"ledger": "out/ledger.json", "ledger_check": "out/ledger-check.json", "period": "out/period.json", "match": "out/match.json",
               "totals": "out/totals.json", "categories": "out/category-check.json", "ready": "out/readiness.json"}
FIG_NEEDS = {"period": ("period", "ledger"), "totals": ("totals", "match"), "differences": ("match", "ledger"), "categories": ("categories",),
             "ready": ("ready",), "known": ("ledger", "ready")}


def run(station: str, root) -> str:
    """What the script room `station` writes, from the files under `root`."""
    root = Path(root)
    station = station or ""

    def raw(path: str) -> bytes:
        return (root / path).read_bytes()

    def text(path: str) -> str:
        return raw(path).decode("utf-8").replace("\r\n", "\n")

    def data(path: str) -> object:
        return json.loads(text(path))

    def answer(path: str) -> object:
        try:
            return data(path)
        except (ValueError, OSError):
            return None

    def store_of(path: str) -> str:
        return make_store(raw(path), read_labelled(text(path)), path)

    def all_lines(path: str) -> str:
        picks = [{"id": label, "text": line} for label, line in read_labelled(text(path))]
        return _json({"picks": picks, "quotes": len(picks)})

    def number() -> int:
        return int(station.rsplit("-", 1)[1])

    if station == "accounting-base-currency":
        return _json(base_currency(text("in/task.txt")))
    if station == "accounting-read-ledger":
        return _json(read_ledger(text("in/ledger.csv"), data("out/base-currency.json")))
    if station == "accounting-rows":
        return row_lines(text("in/ledger.csv"), data("out/ledger.json"))
    if station == "accounting-rows-store":
        return store_of("out/rows.md")
    if station == "accounting-rows-quoted":
        return all_lines("out/rows.md")
    if station == "accounting-ledger-gate":
        return _json(ledger_gate(text("in/ledger.csv"), data("out/base-currency.json"), answer("out/ledger.json"), text("out/rows.md"),
                                 answer("out/rows-store.json")))
    if station == "accounting-match":
        _cleared(data("out/ledger-check.json"), "the Know-the-ledger gate")
        return _json(match(data("out/ledger.json")))
    if station == "accounting-totals":
        _cleared(data("out/ledger-check.json"), "the Know-the-ledger gate")
        return _json(totals(data("out/ledger.json")))
    if station == "accounting-period":
        _cleared(data("out/ledger-check.json"), "the Know-the-ledger gate")
        return _json(period(text("in/task.txt"), data("out/ledger.json")))
    if station == "accounting-reconcile-gate":
        return _json(reconcile_gate(text("in/task.txt"), data("out/ledger.json"), answer("out/match.json"), answer("out/totals.json"),
                                    answer("out/period.json")))
    if station == "accounting-ask":
        _cleared(data("out/reconcile-check.json"), "the Reconcile gate")
        return ask(data("out/ledger.json"))
    if station == "accounting-ask-store":
        return store_of("out/ask.md")
    if re.fullmatch(r"accounting-says-kit-\d+", station):
        return says_kit(data("out/ask-store.json"), number())
    if station == "accounting-says-quoted":
        return _json(kits_quoted([text(path) for path in SAYS_KITS], data("out/ask-store.json")))
    if station == "accounting-says-collected":
        return _json(collect_says(text("out/ask.md"), [answer(path) for path in SAYS_ANSWERS]))
    if re.fullmatch(r"accounting-question-\d+", station):
        return question(data("out/ask-store.json"), number(), answer("out/says-%d.json" % number()) or {})
    if station == "accounting-questions-quoted":
        return _json(kits_quoted([text(path) for path in QUESTION_KITS], data("out/ask-store.json")))
    if station == "accounting-category-answers":
        return _json(collect_categories(text("out/ask.md"), [answer(path) for path in CATEGORY_ANSWERS], data("out/says.json")["answers"]))
    if station == "accounting-label-check":
        return _json(label_check(data("out/ledger.json"), text("out/ask.md"), data("out/category-answers.json")))
    if station == "accounting-apply-categories":
        return apply_categories(data("out/ledger.json"), text("out/ask.md"), data("out/category-answers.json"))
    if station == "accounting-category-gate":
        return _json(category_gate(data("out/ledger.json"), text("out/ask.md"), answer("out/category-answers.json"), text("out/categorised.csv"),
                                   data("out/totals.json"), answer("out/label-check.json") or {},
                                   answer("out/says.json") or {}))
    if station == "accounting-readiness":
        return _json(readiness(data("out/ledger-check.json"), data("out/reconcile-check.json"), data("out/category-check.json")))
    if station.startswith("accounting-fig-") and station[len("accounting-fig-"):] in FIG_PARTS:
        name = station[len("accounting-fig-"):]
        return fig_part(name, {key: data(FIG_SOURCES[key]) for key in FIG_NEEDS[name]})
    if station == "accounting-figures-sheet":
        return figures_sheet([text(path) for path in FIG_FILES])
    if station == "accounting-figures-store":
        return store_of("out/figures.md")
    if station == "accounting-figures-quoted":
        return all_lines("out/figures.md")
    if station == "accounting-figures-gate":
        return _json(figures_gate(text("out/figures.md"), {key: answer(path) for key, path in FIG_SOURCES.items()}))
    if station.startswith("accounting-part-") and station[len("accounting-part-"):] in SECTIONS:
        _cleared(data("out/figures-check.json"), "the Figures gate")
        return paste_part(station[len("accounting-part-"):], data("out/figures-store.json"), data("out/rows-store.json"))
    if station == "accounting-summary":
        return join_summary([text(path) for path in PART_FILES])
    if station == "accounting-summary-quoted":
        return _json(summary_quoted(text("out/close-summary.md"), data("out/figures-store.json"), FIGURE_MARK))
    if station == "accounting-summary-rows-quoted":
        return _json(summary_quoted(text("out/close-summary.md"), data("out/rows-store.json"), ROW_MARK))
    if station == "accounting-leak-check":
        return _json(leak_check({path: text(path) for path in LEAK_READ}))
    if station == "accounting-report-gate":
        return _json(report_gate(text("out/close-summary.md"), answer("out/figures-store.json"), answer("out/rows-store.json"),
                                 data("out/ledger-check.json"), data("out/reconcile-check.json"), data("out/category-check.json"),
                                 answer("out/readiness.json"), answer("out/leak-check.json"), answer("out/figures-check.json")))
    if station == "accounting-answer-kit":
        _cleared(data("out/report-check.json"), "the Report gate")
        return answer_kit(data("out/figures-store.json"))
    if station == "accounting-answer-store":
        return store_of("out/answer-kit.md")
    if station == "accounting-answer-kit-quoted":
        picks = quoted([line for _label, line in read_labelled(text("out/answer-kit.md"))], data("out/figures-store.json"))
        return _json({"picks": picks, "quotes": len(picks)})
    if re.fullmatch(r"accounting-fit-slot-\d+", station):
        _cleared(data("out/category-check.json"), "the Categorise gate")
        return fit_slot(data("out/ask-store.json"), data("out/category-check.json"), number())
    if station == "accounting-fit-quoted":
        real = [path for slot, path in enumerate(FIT_KITS, start=1) if slot not in PLANTED_KINDS]
        return _json(kits_quoted([text(path) for path in real], data("out/ask-store.json")))
    if station.startswith("accounting-fit-marks-") and station[-1] in FIT_PARTS:
        low, high = FIT_PARTS[station[-1]]
        return _json(fit_marks(low, [text(path) for path in FIT_KITS[low - 1:high]], [answer(path) for path in FIT_ANSWERS[low - 1:high]],
                               data("out/ask-store.json"), data("out/category-check.json")))
    if station == "accounting-marks":
        return _json(marks(answer("out/spot-answers.json"), answer("out/answer-store.json"),
                           [answer("out/fit-marks-%s.json" % letter) for letter in FIT_PARTS]))
    if station == "accounting-doubts":
        return doubts_text(data("out/second-look.json"), data("out/category-check.json"), data("out/rows-store.json"))
    if station == "accounting-doubts-quoted":
        return _json(summary_quoted(text("out/second-look.md"), data("out/rows-store.json"), ROW_MARK))
    if station == "accounting-close-report":
        return join_report(text("out/close-summary.md"), text("out/second-look.md"))
    if station == "accounting-quotes-gate":
        return _json(quotes_gate({name: answer("out/%s.json" % name) for name in QUOTE_FILES}))
    if station == "accounting-close-receipt":
        return _json(close_receipt(text("out/close-summary.md"), data("out/ledger-check.json"), data("out/reconcile-check.json"),
                                   data("out/category-check.json"), data("out/report-check.json"), data("out/readiness.json"),
                                   answer("out/second-look.json"), text("in/task.txt"), answer("out/figures-check.json"),
                                   answer("out/quotes-check.json"), text("out/second-look.md"), text("out/close-report.md"),
                                   answer("out/rows-store.json")))
    raise ValueError("Station contract mismatch")


def run_room(incoming: Path, outgoing: Path) -> int:
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    outputs = contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each accounting step writes one file")
    wrote = run(contract.get("station_id"), incoming)
    out_file = outgoing / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_bytes(wrote.encode("utf-8"))
    return 0


def main() -> int:
    return run_room(Path("/room/in"), Path("/room/out"))


if __name__ == "__main__":
    raise SystemExit(main())
