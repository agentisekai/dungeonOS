"""Offline deterministic steps of the Accounting & Finance level. One file, twenty-three script rooms; no model.

Why these are scripts (owner, 2026-11-28: "script first"; "the gates should only be testing for the premise of the
question that part is answering"; "i don't want to fail work a simple script can fix"): every sum, match and
reconciliation is arithmetic, and a script does arithmetic exactly. A model is asked only which category a line
belongs to, from a fixed list, and it never sees a total.

  accounting-base-currency     the base currency the request names (USD, EUR, GBP or CAD), else USD
  accounting-read-ledger       reads in/ledger.csv (books rows and bank rows in one table), repairs what is safe to
                               repair ($ signs, thousands commas, (84.50) negatives, US dates), masks a card number
                               or credential in a description, labels the rows L1.. and S1.. and lists every row
                               it could not use or had to assume something about, with the reason
  accounting-ledger-gate       the Know-the-ledger quest's gate: reads the starter file again and checks that every
                               row of it is accounted for in out/ledger.json
  accounting-match             per transaction id, books against bank, exact Decimal: missing on one side, amount
                               differs, currency differs (the logic of the old linter lint_accounting_reconcile)
  accounting-totals            the total of each side per currency, and the difference
  accounting-period            which one month the request names (or, when it names none, the month most rows fall
                               in) and which rows fall outside it; a request that names two months is "unknown"
  accounting-reconcile-gate    the Reconcile quest's gate: works the match, the totals and the period out again
                               from the ledger and compares; the listed differences add up to the difference of
                               the totals
  accounting-ask               places the books lines a keyword table can place; the (at most three) largest groups
                               it cannot place become the questions Q1..Q3
  accounting-question-1/2/3    one question each, cut out of out/ask.md, with what the nine categories mean: the
                               whole kit of one model room
  accounting-apply-categories  one row per books line with its category and who placed it; repairs a misplaced
                               "none"
  accounting-category-gate     the Categorise quest's gate: applies the answers again and compares; every books
                               line once; the category totals add back up to the books total
  accounting-readiness         can the month be closed, and what holds it back: computed
  accounting-summary           the plain-text close summary, copied from the computed files
  accounting-leak-check        the old pack's redaction linter as a room: no card number or credential in the two
                               files a person will read
  accounting-report-gate       the Report quest's gate: the summary and the readiness follow from their inputs
  accounting-fit-slot-1..4     one categorised entry each for the second look (the entries a model placed); slot 4
                               is a planted misfit
  accounting-marks             collects the second look's answers into one file; nothing acts on them
  accounting-close-receipt     the level's gate: reads every quest gate, computes ready_to_close, reports the
                               second look's marks without acting on them; approved and payment_sent always false

The old pack asked a model to write {"reconciled_zero_diff": true, "dual_control_verified": true}. Nothing checked it.
"""

from __future__ import annotations

import csv
import datetime
import hashlib
import io
import json
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

CATEGORIES = ("income", "materials", "subcontractors", "software", "office-supplies", "travel", "rent-utilities",
              "bank-fees", "other")
ANSWERS = CATEGORIES + ("unknown", "none")
SLOTS = 3
NO_ENTRY = "(no entry)"
EMPTY_SLOT = "EMPTY-SLOT"
FIT_SLOTS = 4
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
    ("bank-fees", "charges made by the bank"),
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


def ledger_gate(table: str, base: object, ledger: object) -> dict:
    """The Know-the-ledger quest's gate. It reads the starter file again, on its own, and asks whether
    out/ledger.json accounts for every row of it: kept or dropped with a reason, nothing else."""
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
        counts = Counter(problem["rule"] for problem in ledger["problems"])
        base_code = ledger["base_currency"]
        other = sum(1 for row in kept if row["currency"] != base_code)
    except (KeyError, TypeError, IndexError, AttributeError) as error:
        wrong.append("out/ledger.json could not be read: " + type(error).__name__)
        ledger, base_code, other = {}, "USD", 0
    return {"ok": not wrong, "wrong": wrong[:12],
            "checked": ["every row of in/ledger.csv is kept or dropped with a reason", "the labels run in order", "no tx_id twice on a side",
                        "each kept row is on the row it names", "no card number or credential in a description",
                        "reading in/ledger.csv again gives the same file"],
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
    return {"matched": matched, "discrepancy_count": len(found), "discrepancies": found, "input_problems": len(ledger["problems"])}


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


def by_rule(description: str) -> str:
    low = description.lower()
    for category, words in RULES:
        if any(re.search(r"\b" + re.escape(word) + r"\b", low) for word in words):
            return category
    return ""


def _groups(ledger: dict) -> list[list[dict]]:
    """The books lines the keyword table cannot place, grouped: lines with the same words, currency and sign are
    one question (a monthly item asked once). Largest group first. A line with no description is in no group: no
    one can tell what it was for, so no slot is spent on it."""
    groups: dict[tuple, list[dict]] = {}
    for row in ledger["books"]:
        if row["description"] and not by_rule(row["description"]):
            groups.setdefault((row["description"].casefold(), row["currency"], _dec(row["amount"]) < 0), []).append(row)
    return sorted(groups.values(), key=lambda rows: (-sum(abs(_dec(row["amount"])) for row in rows), int(rows[0]["line"][1:])))


def ask(ledger: dict) -> str:
    """The questions: one labelled line each (what it was for, the amount, the books lines it stands for), then
    the count of lines that could not be placed and were not asked about. No totals."""
    groups = _groups(ledger)
    lines = []
    for slot in range(SLOTS):
        if slot < len(groups):
            first = groups[slot][0]
            lines.append(f"Q{slot + 1}: {first['description']} | {first['amount']} {first['currency']} | " + " ".join(row["line"] for row in groups[slot]))
        else:
            lines.append(f"Q{slot + 1}: {NO_ENTRY}")
    asked = {row["line"] for rows in groups[:SLOTS] for row in rows}
    left = [row["line"] for row in ledger["books"] if not by_rule(row["description"]) and row["line"] not in asked]
    lines.append(f"Not asked: {len(left)} more lines the keyword table could not place" + (": " + " ".join(left[:20]) if left else ""))
    return "\n".join(lines) + "\n"


def question(asked: str, slot: int) -> str:
    """The whole kit of one category room: its one entry, and what the nine categories mean. Not the other
    questions, not which books line it is, no total. An empty slot is answered here, by the script: the file
    starts with the line EMPTY-SLOT and then holds the answer, and no model is called for it."""
    line = next((line for line in asked.splitlines() if line.startswith(f"Q{slot}: ")), None)
    if line is None:
        raise ValueError(f"out/ask.md has no line Q{slot}")
    body = line[len(f"Q{slot}: "):]
    if body == NO_ENTRY:
        return EMPTY_SLOT + '\n{"category": "none"}\n'
    return "Entry: " + " | ".join(body.rsplit(" | ", 2)[:2]) + "\n\nCategories:\n" + "".join(f"{name}: {meaning}\n" for name, meaning in MEANINGS)


def _note(category: str, amount: str) -> str:
    if category in ("unknown", "other"):
        return "-"
    return "unusual-sign" if (_dec(amount) < 0) == (category == "income") and _dec(amount) != 0 else "-"


def apply_categories(ledger: dict, asked: str, answers: list[object]) -> str:
    """One row per books line: its category and who placed it. A script repairs what it safely can: an answer of
    "none" on a real line, or anything outside the list, becomes "unknown"; an answer on an empty slot is ignored.
    An answer to a grouped question goes to every line of the group."""
    groups = _groups(ledger)[:SLOTS]
    if asked != ask(ledger):
        raise ValueError("out/ask.md is not the questions this ledger gives")
    chosen = {}
    for slot, rows in enumerate(groups):
        answer = answers[slot].get("category") if slot < len(answers) and isinstance(answers[slot], dict) else None
        for row in rows:
            chosen[row["line"]] = answer if answer in CATEGORIES else "unknown"
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(TABLE_HEAD)
    for row in ledger["books"]:
        rule = by_rule(row["description"])
        if rule:
            category, who = rule, "rule"
        elif row["line"] in chosen:
            category, who = chosen[row["line"]], ("model" if chosen[row["line"]] != "unknown" else "nobody")
        else:
            category, who = "unknown", "nobody"
        writer.writerow([row["line"], row["tx_id"], row["description"] or "(no description)", row["amount"], row["currency"], category, who,
                         _note(category, row["amount"])])
    return out.getvalue()


def category_gate(ledger: dict, asked: str, answers: list[object], table: str, total: dict) -> dict:
    """The Categorise quest's gate: applies the answers again and compares; every books line is there once with
    its own id, words, amount and currency; every category is from the list and agrees with who placed it; and
    the category totals add back up to the books total."""
    wrong = []
    rows = list(csv.DictReader(io.StringIO(table)))
    sums: dict[str, dict[str, Decimal]] = {}
    placed = Counter()
    used = []
    try:
        if (rows[0].keys() if rows else TABLE_HEAD) and table.splitlines()[:1] != [",".join(TABLE_HEAD)]:
            wrong.append("the table does not have the columns " + ", ".join(TABLE_HEAD))
        known = {row["line"]: row for row in ledger["books"]}
        if sorted((row.get("line") for row in rows), key=str) != sorted(known, key=str):
            wrong.append("the table does not hold every books line exactly once")
        try:
            if table != apply_categories(ledger, asked, answers):
                wrong.append("the table is not what applying the answers to the ledger gives")
        except ValueError as error:
            wrong.append(str(error))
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
            placed["unknown" if category == "unknown" else who] += 1
            placed["unusual"] += row.get("note") == "unusual-sign"
            per = sums.setdefault(source["currency"], {})
            per[category] = per.get(category, Decimal(0)) + _dec(source["amount"])
        for cur in sorted(set(sums) | set(total.get("books_total", {}))):
            if sum(sums.get(cur, {}).values(), Decimal(0)) != _dec(total.get("books_total", {}).get(cur, "0")):
                wrong.append(f"the category totals in {cur} do not add up to the books total")
        groups = _groups(ledger)
        for slot in range(SLOTS):
            given = answers[slot].get("category") if slot < len(answers) and isinstance(answers[slot], dict) else None
            if slot >= len(groups):
                what = "ignored: the slot was empty"
            elif given in CATEGORIES:
                what = "applied"
            else:
                what = "repaired to unknown"
            used.append({"slot": slot + 1, "answer": given if isinstance(given, str) else None, "what": what})
        not_asked = sum(1 for row in ledger["books"] if not by_rule(row["description"])) - sum(len(rows_) for rows_ in groups[:SLOTS])
    except (KeyError, TypeError, AttributeError, IndexError, InvalidOperation) as error:
        wrong.append("a file of this quest could not be read: " + type(error).__name__)
        not_asked = 0
    return {"ok": not wrong, "wrong": wrong[:12],
            "checked": ["the answers, applied again", "every books line once", "id, words, amount and currency as read",
                        "category and who placed it agree", "the category totals add up to the books total"],
            "lines": len(rows), "placed_by_rule": placed["rule"], "placed_by_model": placed["model"], "without_category": placed["unknown"],
            "unusual_sign": placed["unusual"], "not_asked": not_asked, "answers": used,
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
    if categories.get("unusual_sign"):
        notes.append(f"{categories['unusual_sign']} categorised lines carry an unusual sign (money in on a cost, or money out on income)")
    if categories.get("not_asked"):
        notes.append(f"{categories['not_asked']} lines the keyword table could not place were not asked about")
    return {"ready_to_close": not holding, "holding_back": holding, "notes": notes,
            "reconciled_zero_diff": bool(reconciled.get("ok") is True and reconciled.get("reconciles") is True), "base_currency": base}


def summary(when: dict, matched: dict, total: dict, categories: dict, ready: dict) -> str:
    """The close summary. Every figure, and the yes or no on closing, is copied from a computed file; nothing is
    worded by a model."""
    lines = [f"Period: {when['period']} (taken from the {when['period_source']})",
             "Can the month be closed: " + ("yes" if ready["ready_to_close"] else "no") + " (computed; a person decides)"]
    lines += ["Held back by: " + reason for reason in ready["holding_back"]]
    base = ready.get("base_currency", "USD")
    for cur in sorted(total["difference"], key=lambda code: (code != base, code)):
        lines += ["", f"Books total {cur}: {total['books_total'][cur]}", f"Bank total {cur}: {total['bank_total'][cur]}",
                  f"Books minus bank {cur}: {total['difference'][cur]}"]
    lines += ["", f"Transactions that agree: {matched['matched']}", f"Differences found: {matched['discrepancy_count']}"]
    for entry in matched["discrepancies"][:12]:
        lines.append(f"- {entry['label']} {entry['tx_id']} {entry['rule'].replace('_', ' ')}: {entry['detail']}")
    if matched["discrepancy_count"] > 12:
        lines.append(f"- and {matched['discrepancy_count'] - 12} more, in out/match.json")
    lines += [f"Rows dated outside the period: {when['outside_count']}", f"Rows without a usable date: {when['undated_count']}",
              "", "By category:"]
    for cur, per in categories["category_totals"].items():
        lines += [f"- {name}: {value} {cur}" for name, value in per.items()]
    lines += [f"Books lines without a category: {categories['without_category']}"]
    if ready["notes"]:
        lines += ["", "Notes:"] + ["- " + note for note in ready["notes"]]
    lines += ["", "Nothing was approved, paid or sent. A person decides whether the month is closed."]
    return "\n".join(lines) + "\n"


def leak_check(text: str, table: str) -> dict:
    """The old pack's redaction linter as a room: the two files a person will read hold no card number and no credential."""
    findings = [{"file": name, "rule": rule} for name, body in (("out/close-summary.md", text), ("out/categorised.csv", table))
                for rule in find_leaks(body)]
    return {"ok": not findings, "files_scanned": 2, "findings": findings}


def report_gate(when: dict, matched: dict, total: dict, categories: dict, ledger_check: dict, reconciled: dict, ready: dict,
                text: str, leak: object) -> dict:
    """The Report quest's gate: the readiness is what the three quest gates give, the summary is what its inputs
    give (so every figure and the yes or no in it are the computed ones), and the leak check found nothing."""
    wrong = []
    try:
        if ready != readiness(ledger_check, reconciled, categories):
            wrong.append("out/readiness.json is not what the quest gates give")
        if text != summary(when, matched, total, categories, ready):
            wrong.append("out/close-summary.md is not what its inputs give")
        if not (isinstance(leak, dict) and leak.get("ok") is True and leak.get("files_scanned") == 2 and leak.get("findings") == []):
            wrong.append("the leak check did not come back clean")
        if find_leaks(text):
            wrong.append("a card number or credential is in the summary")
    except (KeyError, TypeError, AttributeError, InvalidOperation) as error:
        wrong.append("a file of this quest could not be read: " + type(error).__name__)
    return {"ok": not wrong, "wrong": wrong[:12],
            "checked": ["the readiness, computed again", "the summary, written again from its inputs", "the leak check is clean"],
            "summary_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "ready_to_close": bool(isinstance(ready, dict) and ready.get("ready_to_close") is True)}


def _fit_entry(asked: str, table: str, slot: int) -> tuple[str, str] | None:
    """The entry of question `slot` and the category a model gave it; None when the slot was empty or the answer
    was not a category. Slot FIT_SLOTS is never a real entry: it is the planted misfit."""
    rows = list(csv.DictReader(io.StringIO(table)))
    if slot == FIT_SLOTS:
        words = {(row.get("description") or "").casefold() for row in rows}
        free = [pair for pair in CONTROLS if pair[0].casefold() not in words]
        seed = int(hashlib.sha256(table.encode("utf-8")).hexdigest(), 16)
        text, category = free[seed % len(free)]
        return text + " | -40.00 USD", category
    line = next((line for line in asked.splitlines() if line.startswith(f"Q{slot}: ")), None)
    if line is None:
        raise ValueError(f"out/ask.md has no line Q{slot}")
    body = line[len(f"Q{slot}: "):]
    if body == NO_ENTRY:
        return None
    parts = body.rsplit(" | ", 2)
    first = parts[2].split()[0]
    row = next((row for row in rows if row.get("line") == first), None)
    if row is None or row.get("placed_by") != "model" or row.get("category") not in CATEGORIES:
        return None
    return " | ".join(parts[:2]), row["category"]


def fit_slot(asked: str, table: str, slot: int) -> str:
    """The whole kit of one second-look room: one entry, the category it was given, and what that one category
    means. Slots 1 to 3 are the entries a model placed; the last slot is a planted misfit, so a second look that
    answers yes to everything shows itself. A slot with nothing to judge is answered here (EMPTY-SLOT)."""
    entry = _fit_entry(asked, table, slot)
    if entry is None:
        return EMPTY_SLOT + '\n{"fits": "empty"}\n'
    return f"Entry: {entry[0]}\nCategory given: {entry[1]}\n\nWhat {entry[1]} means: {dict(MEANINGS)[entry[1]]}\n"


def marks(spot_answers: object, slots: list[str], spots: list[object]) -> dict:
    """The second look, collected. One mark on the summary, one yes or no per categorised entry a model placed,
    and whether the planted misfit was caught. Reported for the owner; nothing acts on it."""
    given = spot_answers.get("answers") if isinstance(spot_answers, dict) else None
    answers = {"answer": given if given in ("yes", "no") else "unreadable"}
    answers["note"] = {"yes": "says the summary gives what the request asks for",
                       "no": "says the summary does not give what the request asks for; for the owner to read",
                       "unreadable": "gave no usable answer"}[answers["answer"]]
    entries, empty = [], 0
    for at, (kit, spot) in enumerate(zip(slots, spots), start=1):
        said = spot.get("fits") if isinstance(spot, dict) else None
        if kit.startswith(EMPTY_SLOT):
            empty += 1
            continue
        entry = re.search(r"(?m)^Entry: (.*)$", kit)
        category = re.search(r"(?m)^Category given: (.*)$", kit)
        entries.append({"slot": at, "entry": entry.group(1) if entry else "", "category": category.group(1) if category else "",
                        "fits": said if said in ("yes", "no") else "unreadable", "planted": at == FIT_SLOTS})
    planted = next((entry for entry in entries if entry["planted"]), None)
    real = [entry for entry in entries if not entry["planted"]]
    caught = bool(planted and planted["fits"] == "no")
    doubted = [entry for entry in real if entry["fits"] == "no"]
    if not caught:
        note = "said the planted misfit fits; its answers on the real entries carry no weight"
    elif doubted:
        note = f"caught the planted misfit and says {len(doubted)} of {len(real)} entries do not fit their category; for the owner to read"
    else:
        note = f"caught the planted misfit and says all {len(real)} entries a model placed fit their category"
    return {"answers_request": answers,
            "categories_fit": {"entries": real, "asked": len(real), "said_no": len(doubted), "empty_slots": empty,
                               "planted_misfit_caught": caught, "note": note},
            "acted_on": False}


def close_receipt(text: str, ledger_check: object, reconciled: object, categories: object, report: object, ready: object,
                  second_look: object = None, task: str = "") -> dict:
    """The level's gate. It reads every quest gate and the summary, computes the readiness again and compares, and
    reports the second look's marks without acting on them. Approval and payment are a person's acts, so approved
    and payment_sent are always false. payload_sha256 is what an approver would sign against: it covers the
    starter file's own digest, every figure and the summary, so a change to any of them changes it."""
    ledger_check, reconciled, categories, report, ready = (
        value if isinstance(value, dict) else {} for value in (ledger_check, reconciled, categories, report, ready))
    gates = {"know_the_ledger": ledger_check, "reconcile": reconciled, "categorise": categories, "report": report}
    failed = [name for name, gate in gates.items() if gate.get("ok") is not True or not (isinstance(gate.get("checked"), list) and gate["checked"])]
    summary_digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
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
    checks_hold = not failed
    holding = ([] if checks_hold else ["a check of this level did not hold"]) + [
        reason for reason in ready.get("holding_back") or [] if reason != "a check of this level did not hold"]
    payload = {"source_sha256": ledger_check.get("source_sha256"), "base_currency": ledger_check.get("base_currency"),
               "period": reconciled.get("period"), "period_source": reconciled.get("period_source"),
               "rows_in_file": ledger_check.get("rows_in_file"), "rows_dropped": ledger_check.get("rows_dropped"),
               "currency_assumed": ledger_check.get("currency_assumed"), "other_currency": ledger_check.get("other_currency"),
               "books_total": reconciled.get("books_total"), "bank_total": reconciled.get("bank_total"), "difference": reconciled.get("difference"),
               "matched": reconciled.get("matched"), "discrepancy_count": reconciled.get("discrepancy_count"),
               "outside_count": reconciled.get("outside_count"), "undated_count": reconciled.get("undated_count"),
               "category_totals": categories.get("category_totals"), "without_category": categories.get("without_category"),
               "ready_to_close": bool(checks_hold and ready.get("ready_to_close") is True), "holding_back": holding,
               "summary_sha256": summary_digest, "request_sha256": hashlib.sha256(task.encode("utf-8")).hexdigest()}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return {"period": str(reconciled.get("period") or "unknown"), "request": task.strip(), "summary": text,
            "checks_hold": checks_hold, "checks_failed": failed,
            "gates": {name: gate.get("ok") is True for name, gate in gates.items()},
            "reconciled_zero_diff": bool(checks_hold and ready.get("reconciled_zero_diff") is True),
            "ready_to_close": payload["ready_to_close"], "holding_back": holding, "notes": ready.get("notes") or [],
            "payload": payload, "payload_sha256": digest,
            "second_look": second_look if isinstance(second_look, dict) else {}, "marks_acted_on": False,
            "preparer": "script rooms of this level", "approver": "", "approved": False,
            "payment_sent": False, "auto_wire_payment": False}


def _json(value: object) -> str:
    return json.dumps(value, indent=1) + "\n"


def _cleared(gate: object, name: str) -> None:
    """A room that opens a quest reads the gate of the quest before it."""
    if not isinstance(gate, dict) or gate.get("ok") is not True:
        raise ValueError(name + " did not clear")


def run_room(incoming: Path, outgoing: Path) -> int:
    contract = json.loads((incoming / "station/contract.json").read_bytes().decode("utf-8"))
    station, outputs = contract.get("station_id"), contract.get("outputs") or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError("each accounting step writes one file")

    def text(path: str) -> str:
        return (incoming / path).read_bytes().decode("utf-8").replace("\r\n", "\n")

    def data(path: str) -> object:
        return json.loads(text(path))

    def answer(path: str) -> object:
        try:
            return data(path)
        except ValueError:
            return None

    def answers() -> list[object]:
        return [answer(f"out/category-{slot}.json") for slot in range(1, SLOTS + 1)]

    if station == "accounting-base-currency":
        wrote = _json(base_currency(text("in/task.txt")))
    elif station == "accounting-read-ledger":
        wrote = _json(read_ledger(text("in/ledger.csv"), data("out/base-currency.json")))
    elif station == "accounting-ledger-gate":
        wrote = _json(ledger_gate(text("in/ledger.csv"), data("out/base-currency.json"), answer("out/ledger.json")))
    elif station == "accounting-match":
        _cleared(data("out/ledger-check.json"), "the Know-the-ledger gate")
        wrote = _json(match(data("out/ledger.json")))
    elif station == "accounting-totals":
        _cleared(data("out/ledger-check.json"), "the Know-the-ledger gate")
        wrote = _json(totals(data("out/ledger.json")))
    elif station == "accounting-period":
        _cleared(data("out/ledger-check.json"), "the Know-the-ledger gate")
        wrote = _json(period(text("in/task.txt"), data("out/ledger.json")))
    elif station == "accounting-reconcile-gate":
        wrote = _json(reconcile_gate(text("in/task.txt"), data("out/ledger.json"), answer("out/match.json"), answer("out/totals.json"),
                                     answer("out/period.json")))
    elif station == "accounting-ask":
        _cleared(data("out/reconcile-check.json"), "the Reconcile gate")
        wrote = ask(data("out/ledger.json"))
    elif station in ("accounting-question-1", "accounting-question-2", "accounting-question-3"):
        wrote = question(text("out/ask.md"), int(station[-1]))
    elif station == "accounting-apply-categories":
        wrote = apply_categories(data("out/ledger.json"), text("out/ask.md"), answers())
    elif station == "accounting-category-gate":
        wrote = _json(category_gate(data("out/ledger.json"), text("out/ask.md"), answers(), text("out/categorised.csv"), data("out/totals.json")))
    elif station == "accounting-readiness":
        wrote = _json(readiness(data("out/ledger-check.json"), data("out/reconcile-check.json"), data("out/category-check.json")))
    elif station == "accounting-summary":
        wrote = summary(data("out/period.json"), data("out/match.json"), data("out/totals.json"), data("out/category-check.json"),
                        data("out/readiness.json"))
    elif station == "accounting-leak-check":
        wrote = _json(leak_check(text("out/close-summary.md"), text("out/categorised.csv")))
    elif station == "accounting-report-gate":
        wrote = _json(report_gate(data("out/period.json"), data("out/match.json"), data("out/totals.json"), data("out/category-check.json"),
                                  data("out/ledger-check.json"), data("out/reconcile-check.json"), answer("out/readiness.json"),
                                  text("out/close-summary.md"), answer("out/leak-check.json")))
    elif station in ("accounting-fit-slot-1", "accounting-fit-slot-2", "accounting-fit-slot-3", "accounting-fit-slot-4"):
        _cleared(data("out/category-check.json"), "the Categorise gate")
        wrote = fit_slot(text("out/ask.md"), text("out/categorised.csv"), int(station[-1]))
    elif station == "accounting-marks":
        wrote = _json(marks(answer("out/spot-answers.json"), [text(f"out/fit-slot-{slot}.md") for slot in range(1, FIT_SLOTS + 1)],
                            [answer(f"out/spot-fit-{slot}.json") for slot in range(1, FIT_SLOTS + 1)]))
    elif station == "accounting-close-receipt":
        wrote = _json(close_receipt(text("out/close-summary.md"), data("out/ledger-check.json"), data("out/reconcile-check.json"),
                                    data("out/category-check.json"), data("out/report-check.json"), data("out/readiness.json"),
                                    answer("out/second-look.json"), text("in/task.txt")))
    else:
        raise ValueError("Station contract mismatch")
    out_file = outgoing / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_bytes(wrote.encode("utf-8"))
    return 0


def main() -> int:
    return run_room(Path("/room/in"), Path("/room/out"))


if __name__ == "__main__":
    raise SystemExit(main())
