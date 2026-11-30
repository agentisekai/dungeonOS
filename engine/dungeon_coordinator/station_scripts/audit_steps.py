"""Audit & Bookkeeping: the script steps of the level (standard library only, one self-contained file).

the owner's module `auditing_finance_bookkeeping` (four rooms, four guards) cut into one-thing steps. Every figure is
worked out here in exact decimals, worked out a second time by separate code (in whole cents) and compared, and
reaches the page only by being pasted by id and read back under the quote lock. A model room reads words only:
what a document's note says it is, and whether a bank description is the same payee as a vendor.

His four guard files are embedded byte for byte between the GUARDS markers (written by embed_guards.py) and run
unmodified: a stand-in for pathlib serves his file names from a dict; nothing is written, nothing else is read.

The engine runs main(): it reads /room/in/station/contract.json and writes the one output of the step. run() is
the same thing on any folder, which is what the tests use.

  starter      in/books.json = {"bank_statement.json": {...}, "books_and_docs.json": {...}, "sealed_key": {...}?}
  A  know      split (statement, journal, documents, key) -> three sheets -> lines.md -> store, read-back, gate
  B  bank      bank_check.json (his shape) -> true amounts sheet + store -> every misread -> gate (backwards)
  C  flags     typo, side, undocumented -> document slots/rooms -> duplicate -> pairs, slots/rooms -> bank match
               -> flags.json, flagged.json (his shape) -> gate
  D  fix       corrections-made -> corrections.json (his shape) -> read-back -> no invention -> gate
  E  figures   journal after -> trial, income, cash flow, bank rec, balance -> finance_package.json (his keys)
               -> tie (second computation) -> rules (general form of his fourth guard)
  F  page      figures sheet/store, known, guards, findings sheet/store, sections, report, read-back, gate,
               outline, quotes gate, receipt
"""
from __future__ import annotations

import base64
import builtins
import decimal
import hashlib
import io
import json
import re
import types
import zlib
from decimal import Decimal
from pathlib import Path

DOC_SLOTS = 16      # document rooms; the same numbers as in spec.py
PAIR_SLOTS = 16     # (bank line, entry) pair rooms
REAL_DOC_SLOTS = 14     # rooms 1 to 14 hold real documents; 15 and 16 hold the planted notes of the gate check
REAL_PAIR_SLOTS = 14    # rooms 1 to 14 hold real pairs; 15 and 16 hold the planted pairs
HALF = 8
# The planted items of the gate check: fixed made-up text, no line of the real books. A room is handed a planted
# item in the same shape as a real one and cannot tell them apart. Which items a run carries, in which of the two
# reserved rooms of a family, and whether a reserved room carries anything at all, is drawn afresh in every run.
PLANT_LINES = (('plant.note.a', 'REMINDER: second notice, this invoice is still unpaid (it was booked before)'),
               ('plant.note.b', 'Final notice: the invoice sent last month has not been paid'),
               ('plant.note.c', 'Invoice for one box of floor tiles'),
               ('plant.note.d', 'Invoice for hire of a ladder, one week'),
               ('plant.bank.a', 'CARD NORTHWICK BAKERY'),
               ('plant.bank.b', 'ACH DEBIT HARROWFIELD TYRES'),
               ('plant.bank.c', 'ACH DEBIT WILLOWMERE PLUMB SUP'),
               ('plant.bank.d', 'CHK LARKSPUR SIGN WRTRS'),
               ('plant.vendor.a', 'Willowmere Plumbing Supplies'),
               ('plant.vendor.b', 'Larkspur Sign Writers'))
# item: (a fault the room must see, or a clean item it must leave alone; the right label; what it is, for the page)
DOC_POOL = {'plant.note.a': ('fault', 'reminder-of-earlier-invoice', 'a reminder note'),
            'plant.note.b': ('fault', 'reminder-of-earlier-invoice', 'a final-notice note'),
            'plant.note.c': ('clean', 'invoice', 'a plain invoice note'),
            'plant.note.d': ('clean', 'invoice', 'a plain invoice note for a hire')}
PAIR_POOL = {'plant.pair.a': ('fault', 'different', 'a bank line and a vendor that are two different payees', 'plant.bank.a', 'plant.vendor.a'),
             'plant.pair.b': ('fault', 'different', 'a bank line and a vendor that are two other different payees', 'plant.bank.b', 'plant.vendor.b'),
             'plant.pair.c': ('clean', 'same', 'one payee written two ways', 'plant.bank.c', 'plant.vendor.a'),
             'plant.pair.d': ('clean', 'same', 'another payee written two ways', 'plant.bank.d', 'plant.vendor.b')}
PLANT_SLOTS = (15, 16)
BOOK_PLANTS = ('amount_typo', 'wrong_side', 'duplicate', 'undocumented', 'bank_misread', 'bank_not_in_ledger')
LIMIT = ('No check can show that every fault in real books was found; the planted check shows that the rules and the rooms '
         'catch the kinds of fault that were planted.')
EMPTY_SLOT = 'EMPTY-SLOT'
STARTER = 'in/books.json'
BANK_SECTION, BOOKS_SECTION, KEY_SECTION = 'bank_statement.json', 'books_and_docs.json', 'sealed_key'
DOC_LABELS = ('invoice', 'reminder-of-earlier-invoice', 'receipt-or-deposit', 'something-else', 'cannot-tell')
PAYEE_LABELS = ('same', 'different', 'cannot-tell')
REMINDER = 'reminder-of-earlier-invoice'
NO_DOCUMENT, NO_NOTE, NO_PAIR = '{"doc_kind": "no-document"}', '{"doc_kind": "no-note"}', '{"same_payee": "no-pair"}'
ACTIONS = {'amount_typo': 'set_amount', 'wrong_side': 'swap_side', 'duplicate': 'delete', 'undocumented': 'undetermined',
           'bank_not_in_ledger': 'add_suspense_9900'}
RULES = ('amount_typo', 'wrong_side', 'duplicate', 'undocumented', 'bank_not_in_ledger')
GUARD_FILES = ('guard_01_bank.py', 'guard_02_flagged.py', 'guard_03_corrections.py', 'guard_04_package.py')

# GUARDS-BEGIN (written by embed_guards.py from source/auditing_finance_bookkeeping_preset/guards; do not edit by hand)
GUARDS = {
    'guard_01_bank.py': (
        'a42b79844cf65a045dc792507a3880eea04266a7865f569ba4a9967c6c808505',
        'eNp9j8FqwzAMhu95Cs0nB4LbXQs97AEGhR7LMIqtJl4cO8RKl1L67rXLYDuM6SAdfv2ffrlxijPDZ4qhgQm5965tIF1T1UWG/VNQPqJN8ltVhz'
        'yliAtvWgyDNj2ZQZU9UauZ0GqmlWVdV18Y/kUkQk9W0wX9ZqDrX4yT+LkhPip3hhLrZQ+FvasgV86qaHUsz7929ejSiGz63dNwy+3eAK0TGSYL'
        't2K/i7qaZhdYisPb8QjdgrPV21ddMCDfXSpJIDEyjZRf8S4QGFy6nuHiEOYlBBc6aNFjMFRn3gMHYXTJ'),
    'guard_02_flagged.py': (
        '3a2d8083b5af25952cf7dd6e5e5cb5c35a1e750fa05805e432023fae4881103b',
        'eNqNjsFqwzAMhu95Cs0nG4JbBrsUeugbFHocI6i1nHpxYmOpXUvpu88Z2W2H6aAfoU+//jDmVAQ+OU0tZJRzDMcW+M5NnwS2wHVLTs97GxM61g'
        'tk91W1ShdZ+Yh9T87OkDK2ELpO6CbaGNN84fQfHyaM5Dq6YlwNdP/L610tj9SHaYKHOeDLFuYHmwZq1dSWbkG0/yW7MfCIcjpvfuhHbU+4Mjzm'
        'o6cyTS5hEq32u8MB+gsW161fu+UY9C5GeIMcK1zHY0rDQJTD1IMjTyfhqlKVXAtr8BiZACOWkU31/gZ0sXfg'),
    'guard_03_corrections.py': (
        '44ca91f95f3e358c4c16718e55581c0f8fd05bfb57e6c9bca9eb35b8db9f91bf',
        'eNp9ksFq4zAQhu95iqkutcC4gZ4a6KFvUOixGKFaE0dbSzIaKU3o5t13pDjgwlIdbOSZ/59vZmzdHGKCPxR8C7NOh8l+tEBn2sTwRfBcI90UtK'
        'FmCXev/G5EyOlhCDHikGzw1JVEIbuI2qiEp9RIufnE828WhHpCo/CopwdO/a/FPkSIYD0Unt0G+KA1LeghtcBC9n8/dZSinRsJJftUszuaJ5sa'
        '8VfIvqrsvmhKrBROSruQfRItCG2MokwzekL19LTdCgnam+p+9wxM9i5MGBYFib4bMTVMIa885fDEOjxxwb2w/og+odmBD0AhxwGB5dnxV2C+D+'
        '0/YbIegfJcpk/wzaUuFf6bbS9C3oj5VogrQvY3FzSir4SlISYsIUwYHZsa8SuUmqc87q5lwBKsTauly5QgotNcdm3bgscjRij6Ec0dMzIfMT6a'
        'puxGFpLlXnlXP4fol1GtiFZh5Sw5nYYDgxWrCxx5JsXkfpV135fBzNF6Xuvry9sbjFlHo7aPapUFzRZuzcKysfZnm/yMZzjgZGAfg7u2ZP0o2f'
        '4fV3sMrw=='),
    'guard_04_package.py': (
        'e34b28d925abf1c602cb9e32de0a5daab903a874c544d913cdd41c9efca1ee10',
        'eNplksFu2zAMhu9+Cka72Gia5lAMaIAMyJbciq5Y1l2KQJAt2lErS55EZQmGvXvpxFm7TgfLBImfH3+qDr4FjZVplQXTdj4QLE9hNoRP0bsxdI'
        'q21pRjiIeYdc8NzI+JifVKx3zITu75zoVPdFUbp1yFslPVs2pw0heLYhJQaUm4p7wosg/w4LSvUouOUMNq+hEsqh1GePIpOCbSWBqKMJpDFVD3'
        'v5efoE2RIOAR7uHu22r99fbHajkGhzsM8Hlxu7j7slpCZ1MzykwNTPsoKBhlZalsTyU2jyKSohTFphcXrzJilgEfnnKCe0O56GXkzniryHg3Y0'
        'LdcJtfhraQ3uLzNxygssq0HJ0xRqLIyshuHSmG/jJuEUlserrB7byMDOmJIVWMSExW9Gj/p61RpbGGDEapnJb4Mxk6cPk78vrfbjK5IdYz+F3G'
        'Pwx2NkcHVTMOmAjOE3wPCd/bcCyRtVWNbE2MxjUzGHZ78uLmZjqFdYoduohw9WYzp4XxTHAUmRPLc/MuGMfC94v1GpqkgpbT6/NzgXy1V9Xfpw'
        'iVslXiDfgAF8CTa7i+7BeIvfcn2TNNwdIvMUz4IA=='),
}
# GUARDS-END


# ---- small general parts ---------------------------------------------------------------------------------------

ID_OK = re.compile(r'\A[A-Za-z][A-Za-z0-9_-]{0,23}\Z')
AMOUNT_OK = re.compile(r'\A\d{1,12}(?:\.\d{1,2})?\Z')
BALANCE_OK = re.compile(r'\A-?\d{1,12}(?:\.\d{1,2})?\Z')


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def dump(value: object) -> str:
    return json.dumps(value, indent=1, ensure_ascii=False) + '\n'


def money(value: Decimal) -> str:
    return format(value, '.2f')


def plain(value: object, required: bool = True) -> bool:
    """A text that can be pasted on one line and read back: no pipe, no line break, no outer or doubled spaces."""
    if not isinstance(value, str):
        return False
    if value == '':
        return not required
    return value == ' '.join(value.split()) and '|' not in value and value.isprintable()


def make_store(source: bytes, pieces: list, what: str) -> str:
    """The store file the lock json_pieces_match_store reads. Every piece must be in the source byte for byte."""
    if not pieces:
        raise ValueError('there is nothing to store')
    if len({label for label, _text in pieces}) != len(pieces):
        raise ValueError('a label is used twice in ' + what)
    rows = []
    for label, text in pieces:
        if not text or text.encode('utf-8') not in source:
            raise ValueError(f'{label} is not in {what} byte for byte; it cannot be quoted')
        rows.append('  ' + json.dumps({'id': label, 'text': text, 'sha256': _sha(text)}, ensure_ascii=False))
    return '{"source_sha256": "%s",\n "pieces": [\n%s\n ]}\n' % (hashlib.sha256(source).hexdigest(), ',\n'.join(rows))


def store_pieces(store: object) -> dict:
    pieces = store.get('pieces') if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError('the store was not read')
    return {piece['id']: piece['text'] for piece in pieces if isinstance(piece, dict)}


def sheet_lines(text: str) -> list:
    """[(label, text)] of a sheet this file wrote: `label: text`, one per line."""
    rows = []
    for line in text.split('\n'):
        if line:
            label, mark, rest = line.partition(': ')
            if not mark or ' ' in label:
                raise ValueError('a sheet line has no label: ' + line[:60])
            rows.append((label, rest))
    return rows


def sheet(rows: list) -> str:
    return ''.join('%s: %s\n' % (label, text) for label, text in rows)


def numbered(prefix: str, texts: list) -> list:
    return [('%s.%02d' % (prefix, n), text) for n, text in enumerate(texts, 1)]


def picks_once(picks: list) -> list:
    """The same piece read twice with the same text is one quote; with another text both stay, and the lock refuses."""
    seen, kept = set(), []
    for pick in picks:
        mark = (pick['id'], pick['text'])
        if mark not in seen:
            seen.add(mark)
            kept.append(pick)
    return kept


def need_ok(gate: object, name: str) -> None:
    if not isinstance(gate, dict) or gate.get('ok') is not True:
        raise ValueError('the gate before this step did not clear: ' + name)


# ---- A: the starter file ---------------------------------------------------------------------------------------

def load_starter(raw: bytes) -> dict:
    data = json.loads(raw.decode('utf-8'))
    if not isinstance(data, dict):
        raise ValueError('the starter file is not one JSON object')
    return data


def _section(starter: dict, name: str) -> dict:
    value = starter.get(name)
    return value if isinstance(value, dict) else {}


def _rows(value: object) -> list:
    return value if isinstance(value, list) else []


def id_uses(starter: dict) -> dict:
    """How often each id is used over bank lines, journal entries and documents together: his lists mix them."""
    counts: dict = {}
    for rows, field in ((_rows(_section(starter, BANK_SECTION).get('lines')), 'line'),
                        (_rows(_section(starter, BOOKS_SECTION).get('journal')), 'id'),
                        (_rows(_section(starter, BOOKS_SECTION).get('source_documents')), 'doc')):
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get(field), str):
                counts[row[field]] = counts.get(row[field], 0) + 1
    return counts


def _id_fault(value: object, uses: dict) -> str | None:
    if not isinstance(value, str) or not ID_OK.match(value):
        return 'its id is missing or is not a plain id'
    if uses.get(value, 0) > 1:
        return 'its id is used more than once'
    return None


def _first(*faults: object) -> str | None:
    return next((fault for fault in faults if fault), None)


def bank_row_fault(row: object, uses: dict) -> str | None:
    if not isinstance(row, dict):
        return 'it is not an object'
    return _first(_id_fault(row.get('line'), uses),
                  row.get('direction') not in ('credit', 'debit') and 'its direction is not credit or debit',
                  not (isinstance(row.get('shown_amount'), str) and AMOUNT_OK.match(row['shown_amount']))
                  and 'its shown amount is not a decimal written as text',
                  not (isinstance(row.get('balance_after'), str) and BALANCE_OK.match(row['balance_after']))
                  and 'its balance is not a decimal written as text',
                  not plain(row.get('desc')) and 'its description is missing or is not one plain line',
                  not plain(row.get('posted', ''), False) and 'its date is not one plain line')


def journal_row_fault(row: object, uses: dict) -> str | None:
    if not isinstance(row, dict):
        return 'it is not an object'
    return _first(_id_fault(row.get('id'), uses),
                  row.get('side') not in ('C', 'D') and 'its side is not C or D',
                  not (isinstance(row.get('amount'), str) and AMOUNT_OK.match(row['amount'])) and 'its amount is not a decimal written as text',
                  not plain(row.get('account')) and 'its account is missing or is not one plain line',
                  not plain(row.get('vendor')) and 'its vendor is missing or is not one plain line',
                  not plain(row.get('date', ''), False) and 'its date is not one plain line')


def document_row_fault(row: object, uses: dict, entries: set) -> str | None:
    if not isinstance(row, dict):
        return 'it is not an object'
    return _first(_id_fault(row.get('doc'), uses),
                  not (isinstance(row.get('entry'), str) and row['entry'] in entries) and 'the entry it names is not a usable journal entry',
                  not plain(row.get('direction')) and 'its direction is missing or is not one plain word',
                  not (isinstance(row.get('amount'), str) and AMOUNT_OK.match(row['amount'])) and 'its amount is not a decimal written as text',
                  not plain(row.get('vendor', ''), False) and 'its vendor is not one plain line',
                  not plain(row.get('note', ''), False) and 'its note is not one plain line')


def _unusable(n: int, row: object, field: str, reason: str) -> dict:
    name = row.get(field) if isinstance(row, dict) and isinstance(row.get(field), str) else ''
    return {'row': n, 'id': name[:40], 'reason': reason}


def split_statement(starter: dict) -> dict:
    section, uses = _section(starter, BANK_SECTION), id_uses(starter)
    opening, lines, unusable, problems = section.get('opening_balance'), [], [], []
    if not (isinstance(opening, str) and BALANCE_OK.match(opening)):
        opening = None
        problems.append('The statement has no opening balance written as a decimal; no bank line can be checked.')
    for n, row in enumerate(_rows(section.get('lines')), 1):
        fault = bank_row_fault(row, uses) or (opening is None and 'the statement has no usable opening balance') or None
        if fault:
            unusable.append(_unusable(n, row, 'line', fault))
        else:
            lines.append({'row': n, 'line': row['line'], 'posted': row.get('posted', ''), 'desc': row['desc'], 'direction': row['direction'],
                          'shown_amount': row['shown_amount'], 'balance_after': row['balance_after']})
    return {'opening_balance': opening, 'lines': lines, 'unusable': unusable, 'problems': problems, 'rows': len(_rows(section.get('lines')))}


def split_journal(starter: dict) -> dict:
    uses, entries, unusable = id_uses(starter), [], []
    rows = _rows(_section(starter, BOOKS_SECTION).get('journal'))
    for n, row in enumerate(rows, 1):
        fault = journal_row_fault(row, uses)
        if fault:
            unusable.append(_unusable(n, row, 'id', fault))
        else:
            entries.append({'row': n, 'id': row['id'], 'date': row.get('date', ''), 'vendor': row['vendor'], 'account': row['account'],
                            'side': row['side'], 'amount': row['amount']})
    return {'entries': entries, 'unusable': unusable, 'rows': len(rows)}


def split_documents(starter: dict) -> dict:
    uses, documents, unusable = id_uses(starter), [], []
    entries = {entry['id'] for entry in split_journal(starter)['entries']}
    rows = _rows(_section(starter, BOOKS_SECTION).get('source_documents'))
    for n, row in enumerate(rows, 1):
        fault = document_row_fault(row, uses, entries)
        if fault:
            unusable.append(_unusable(n, row, 'doc', fault))
        else:
            documents.append({'row': n, 'doc': row['doc'], 'entry': row['entry'], 'vendor': row.get('vendor', ''), 'direction': row['direction'],
                              'amount': row['amount'], 'note': row.get('note', '')})
    return {'documents': documents, 'unusable': unusable, 'rows': len(rows)}


def split_key(starter: dict) -> dict:
    key = starter.get(KEY_SECTION)
    return {'present': isinstance(key, dict), 'key': key if isinstance(key, dict) else None}


def bank_sheet(statement: dict) -> str:
    opening = statement.get('opening_balance')
    rows = [('opening-balance', 'bank statement opens at %s' % opening if opening is not None
             else 'The statement has no usable opening balance.')]
    rows += [(line['line'], 'bank line | %s | %s | %s | shown %s | balance after %s'
              % (line['posted'] or '-', line['desc'], line['direction'], line['shown_amount'], line['balance_after']))
             for line in statement['lines']]
    return sheet(rows)


def journal_sheet(journal: dict) -> str:
    rows = [(entry['id'], 'journal entry | %s | %s | %s | side %s | amount %s'
             % (entry['date'] or '-', entry['vendor'], entry['account'], entry['side'], entry['amount'])) for entry in journal['entries']]
    return sheet(rows or [('no-journal-entries', 'There are no usable journal entries.')])


def document_sheet(documents: dict) -> str:
    rows = [(doc['doc'], 'document for %s | %s | direction %s | amount %s | %s'
             % (doc['entry'], doc['vendor'] or '-', doc['direction'], doc['amount'], 'note: ' + doc['note'] if doc['note'] else 'no note'))
            for doc in documents['documents']]
    return sheet(rows or [('no-documents', 'There are no usable documents.')])


def lines_store(source: bytes) -> str:
    """Every line of the sheet as a piece, and every amount, description, vendor and note on it as a piece of its own."""
    pieces = []
    for label, text in sheet_lines(source.decode('utf-8')):
        pieces.append((label, text))
        parts = text.split(' | ')
        if parts[0] == 'bank line' and len(parts) == 6:
            pieces += [(label + '.desc', parts[2]), (label + '.shown', parts[4][len('shown '):])]
        elif parts[0] == 'journal entry' and len(parts) == 6:
            pieces += [(label + '.vendor', parts[2]), (label + '.amount', parts[5][len('amount '):])]
        elif parts[0].startswith('document for ') and len(parts) == 5:
            pieces.append((label + '.amount', parts[3][len('amount '):]))
            if parts[4].startswith('note: '):
                pieces.append((label + '.note', parts[4][len('note: '):]))
    return make_store(source, pieces, 'the lines sheet')


def sheet_quoted(text: str) -> dict:
    return {'picks': [{'id': label, 'text': rest} for label, rest in sheet_lines(text)]}


def books_gate(raw: bytes, lines_text: str, statement: object, journal: object, documents: object) -> dict:
    """Every row of the starter file is on a sheet (its id labels a line that holds each of its values) or is listed
    as unusable with a reason. Reads the starter itself, not the split files, for what the rows are."""
    starter, on_sheet, wrong, unusable = load_starter(raw), dict(sheet_lines(lines_text)), [], []
    used = set()
    for name, rows, field, split, values in (
            ('bank line', _rows(_section(starter, BANK_SECTION).get('lines')), 'line', statement, ('desc', 'direction', 'shown_amount', 'balance_after')),
            ('journal entry', _rows(_section(starter, BOOKS_SECTION).get('journal')), 'id', journal, ('vendor', 'account', 'side', 'amount')),
            ('document', _rows(_section(starter, BOOKS_SECTION).get('source_documents')), 'doc', documents, ('entry', 'direction', 'amount', 'note'))):
        listed = {item['row']: item for item in (split or {}).get('unusable', []) if isinstance(item, dict)}
        for n, row in enumerate(rows, 1):
            if n in listed:
                if not listed[n].get('reason'):
                    wrong.append('%s row %d is left out without a reason' % (name, n))
                unusable.append({'what': name, 'row': n, 'id': listed[n].get('id', ''), 'reason': listed[n].get('reason', '')})
                continue
            label = row.get(field) if isinstance(row, dict) else None
            text = on_sheet.get(label) if isinstance(label, str) else None
            if text is None:
                wrong.append('%s row %d is neither on a sheet nor listed as unusable' % (name, n))
                continue
            used.add(label)
            for value in values:
                if str(row.get(value, '')) not in text:
                    wrong.append('%s %s: its %s is not on its line of the sheet' % (name, label, value))
    extra = [label for label in on_sheet if label not in used and label not in ('opening-balance', 'no-journal-entries', 'no-documents')]
    if extra:
        wrong.append('lines on the sheet that are no row of the starter file: ' + ', '.join(extra[:8]))
    opening = _section(starter, BANK_SECTION).get('opening_balance')
    if isinstance(opening, str) and BALANCE_OK.match(opening) and opening not in on_sheet.get('opening-balance', ''):
        wrong.append('the opening balance is not on the sheet')
    return {'ok': not wrong, 'wrong': wrong, 'unusable': unusable, 'unusable_count': len(unusable), 'on_sheet': len(used),
            'problems': list((statement or {}).get('problems', []))}


# ---- B: the bank running balance -------------------------------------------------------------------------------

def running(statement: dict) -> list:
    """Each usable bank line with the amount and the direction the change in balance implies. A line that follows an
    unusable row cannot be checked: its change in balance also holds that row's movement."""
    rows, opening = [], statement.get('opening_balance')
    if opening is None:
        return rows
    previous, previous_row = Decimal(opening), 0
    for line in statement['lines']:
        after = Decimal(line['balance_after'])
        change, shown = after - previous, Decimal(line['shown_amount'])
        direction = 'credit' if change > 0 else ('debit' if change < 0 else 'none')
        checked = line['row'] == previous_row + 1
        rows.append({'line': line['line'], 'shown': line['shown_amount'], 'shown_direction': line['direction'], 'implied': money(abs(change)),
                     'direction': direction, 'checked': checked, 'amount_misread': checked and abs(change) != shown,
                     'direction_misread': checked and change != 0 and direction != line['direction']})
        previous, previous_row = after, line['row']
    return rows


def bank_check(statement: dict) -> dict:
    """His shape, and his rule: the last line whose shown amount is not the change in balance."""
    result = {'status': 'OK'}
    for row in running(statement):
        if row['amount_misread']:
            result = {'status': 'ERROR', 'line': row['line'], 'amount': row['implied']}
    return result


def bank_true_sheet(statement: dict) -> str:
    rows = [(row['line'] + '.implied', 'bank line %s | true amount %s | true direction %s | statement shows %s %s%s'
             % (row['line'], row['implied'], row['direction'], row['shown'], row['shown_direction'],
                '' if row['checked'] else ' | not checked: a row before it is unusable')) for row in running(statement)]
    return sheet(rows or [('no-bank-lines.implied', 'There are no usable bank lines.')])


TRUE_LINE = re.compile(r'(?m)^(\S+)\.implied: bank line \S+ \| true amount (\d+\.\d{2}) \| true direction (credit|debit|none) \|')


def bank_true(text: str) -> dict:
    """{line: (amount, direction)} read from the true-amounts sheet, in its order."""
    return {line: (Decimal(amount), direction) for line, amount, direction in TRUE_LINE.findall(text)}


def bank_true_store(source: bytes) -> str:
    pieces = []
    for label, text in sheet_lines(source.decode('utf-8')):
        pieces.append((label, text))
        found = re.match(r'bank line (\S+) \| true amount (\d+\.\d{2}) \|', text)
        if found:
            pieces.append((found.group(1) + '.true', found.group(2)))
    return make_store(source, pieces, 'the true-amounts sheet')


def bank_misreads(statement: dict) -> dict:
    rows = running(statement)
    misread = [{'line': row['line'], 'kind': 'amount', 'shown': row['shown'], 'implied': row['implied']} for row in rows if row['amount_misread']]
    misread += [{'line': row['line'], 'kind': 'direction', 'shown': row['shown_direction'], 'implied': row['direction']}
                for row in rows if row['direction_misread']]
    held = bank_check(statement).get('line')
    return {'misread': misread, 'count': len(misread), 'unchecked': [row['line'] for row in rows if not row['checked']],
            'in_his_shape': held, 'not_in_his_shape': [item['line'] for item in misread if item['kind'] == 'amount' and item['line'] != held],
            'lines': len(rows)}


def bank_gate(statement: object, check: object, true_text: str, misreads: object) -> dict:
    """The second way: from the closing balance backwards, in whole cents. Shares nothing with running()."""
    wrong, lines = [], (statement or {}).get('lines') or []
    opening = (statement or {}).get('opening_balance')
    if opening is None:
        ok = not lines and (check or {}).get('status') == 'OK'
        return {'ok': ok, 'wrong': [] if ok else ['there is no opening balance, yet lines were checked'], 'lines': 0, 'checked_backwards': 0,
                'closing': None}
    balances = [_cents(opening)] + [_cents(line['balance_after']) for line in lines]
    on_sheet, last_wrong, misread, total = bank_true(true_text), None, [], 0
    for index in range(len(lines), 0, -1):
        line, move = lines[index - 1], balances[index] - balances[index - 1]
        before_row = lines[index - 2]['row'] if index > 1 else 0
        direction = 'credit' if move > 0 else ('debit' if move < 0 else 'none')
        shown = on_sheet.get(line['line'])
        if shown is None or _cents(str(shown[0])) != abs(move) or shown[1] != direction:
            wrong.append('line %s: backwards the balances imply %s %s, the sheet says %s' % (line['line'], _show(abs(move)), direction,
                                                                                          '%s %s' % shown if shown else 'nothing'))
        total += move
        if line['row'] == before_row + 1 and abs(move) != _cents(line['shown_amount']):
            misread.append(line['line'])
            if last_wrong is None:
                last_wrong = {'status': 'ERROR', 'line': line['line'], 'amount': _show(abs(move))}
    expected = last_wrong or {'status': 'OK'}
    if check != expected:
        wrong.append('bank_check.json says %s; backwards it is %s' % (json.dumps(check), json.dumps(expected)))
    listed = sorted(item['line'] for item in (misreads or {}).get('misread', []) if item.get('kind') == 'amount')
    if listed != sorted(misread):
        wrong.append('the list of misread lines is %s; backwards it is %s' % (listed, sorted(misread)))
    sheet_total = sum(_cents(str(amount)) * (1 if direction == 'credit' else -1) for amount, direction in on_sheet.values() if direction != 'none')
    if len(on_sheet) != len(lines) or balances[0] + sheet_total != balances[-1] or sheet_total != total:
        wrong.append('opening balance plus the true amounts of the sheet is not the closing balance')
    return {'ok': not wrong, 'wrong': wrong, 'lines': len(lines), 'checked_backwards': len(lines), 'closing': _show(balances[-1]),
            'misread_backwards': sorted(misread)}


# ---- C: the rules, one step each -------------------------------------------------------------------------------

def _docs(documents: dict, source_only: bool) -> dict:
    """{entry id: its documents}; with source_only, only those that say credit or debit (a reminder gives no amount)."""
    found: dict = {}
    for doc in documents['documents']:
        if not source_only or doc['direction'] in ('credit', 'debit'):
            found.setdefault(doc['entry'], []).append(doc)
    return found


def rule_typo(journal: dict, documents: dict) -> dict:
    source, looked, flags, several = _docs(documents, True), [], [], []
    for entry in journal['entries']:
        mine = source.get(entry['id'])
        if not mine:
            continue
        looked.append(entry['id'])
        if len(mine) > 1:
            several.append({'id': entry['id'], 'documents': [doc['doc'] for doc in mine]})
        if Decimal(entry['amount']) != Decimal(mine[0]['amount']):
            flags.append({'id': entry['id'], 'rule': 'amount_typo', 'evidence': [entry['id'], mine[0]['doc']], 'paste': mine[0]['doc'] + '.amount'})
    return {'rule': 'amount_typo', 'looked_at': looked, 'flags': flags, 'more_than_one_document': several}


def rule_side(journal: dict, documents: dict) -> dict:
    source, looked, flags = _docs(documents, True), [], []
    for entry in journal['entries']:
        mine = source.get(entry['id'])
        if not mine:
            continue
        looked.append(entry['id'])
        if {'credit': 'C', 'debit': 'D'}[mine[0]['direction']] != entry['side']:
            flags.append({'id': entry['id'], 'rule': 'wrong_side', 'evidence': [entry['id'], mine[0]['doc']]})
    return {'rule': 'wrong_side', 'looked_at': looked, 'flags': flags}


def rule_undocumented(journal: dict, documents: dict) -> dict:
    have = _docs(documents, False)
    flags = [{'id': entry['id'], 'rule': 'undocumented', 'evidence': [entry['id']]} for entry in journal['entries'] if entry['id'] not in have]
    return {'rule': 'undocumented', 'looked_at': [entry['id'] for entry in journal['entries']], 'flags': flags}


def doc_slot(number: int, documents: dict, store: object) -> str:
    rows = documents['documents'][:REAL_DOC_SLOTS]
    if number > len(rows):
        return EMPTY_SLOT + '\n' + NO_DOCUMENT + '\n'
    doc = rows[number - 1]
    if not doc['note']:
        return EMPTY_SLOT + '\n' + NO_NOTE + '\n'
    return 'Note: %s\n' % store_pieces(store)[doc['doc'] + '.note']


def _draw_pick(seed: str, what: str, among: int) -> int:
    """A whole number below `among`, fixed by the seed and the name of the thing drawn: the same seed replays the draw."""
    return int(hashlib.sha256(('%s:%s' % (seed, what)).encode('utf-8')).hexdigest(), 16) % among


def plant_draw(seed: str) -> dict:
    """What this run plants: how many of the six book plants (0 to 6, each count as likely as another) and which;
    for each of the two reserved rooms of a family, whether it carries a planted item and which of the pool. Nothing
    here can be told before the run: the step that calls this takes the seed from the operating system."""
    kinds, chosen = list(BOOK_PLANTS), []
    count = _draw_pick(seed, 'how many', len(BOOK_PLANTS) + 1)
    for n in range(count):
        chosen.append(kinds.pop(_draw_pick(seed, 'book plant %d' % n, len(kinds))))
    slots = {}
    for family, pool in (('doc', list(DOC_POOL)), ('pair', list(PAIR_POOL))):
        for slot in PLANT_SLOTS:
            carries = _draw_pick(seed, '%s slot %d carries' % (family, slot), 2) == 1
            slots['%s_%d' % (family, slot)] = pool.pop(_draw_pick(seed, '%s slot %d item' % (family, slot), len(pool))) if carries else None
    return {'seed': seed, 'count': count, 'book_plants': [kind for kind in BOOK_PLANTS if kind in chosen], 'slots': slots}


def fresh_seed() -> str:
    import os
    return os.urandom(8).hex()


def plant_doc_slot(number: int, plants: object, draw: dict) -> str:
    """A reserved document room: a planted note in the shape of a real document slot, or an ordinary empty slot."""
    item = draw['slots']['doc_%d' % number]
    if item is None:
        return EMPTY_SLOT + '\n' + NO_DOCUMENT + '\n'
    return 'Note: %s\n' % store_pieces(plants)[item]


def doc_slots_quoted(first: int, slots: list, documents: dict, draw: dict | None = None) -> dict:
    """The note each slot shows, exactly as the slot file has it, under the id of that document's note; the planted
    notes apart, under their own ids, for their own store."""
    picks, plants, rows = [], [], documents['documents'][:REAL_DOC_SLOTS]
    for offset, text in enumerate(slots):
        number = first + offset
        if text.startswith(EMPTY_SLOT + '\n'):
            continue
        if number in PLANT_SLOTS:
            name, into = ((draw or {}).get('slots') or {}).get('doc_%d' % number) or 'NOT-IN-STORE-%d' % number, plants
        else:
            name, into = (rows[number - 1]['doc'] + '.note' if number <= len(rows) else 'NOT-IN-STORE-%d' % number), picks
        for line in text.split('\n'):
            if line.startswith('Note: '):
                into.append({'id': name, 'text': line[len('Note: '):]})
    return {'picks': picks_once(picks), 'plants': picks_once(plants), 'first_slot': first}


def collect(first: int, names: list, scripted: dict, answers: list, key: str, real: tuple) -> dict:
    """What a run of rooms said, by the thing each slot held. `scripted` holds the slots a script answered. An answer
    that is no label of the room is kept as cannot-tell and named, never dropped."""
    said, odd = {}, []
    for offset, answer in enumerate(answers):
        index = first - 1 + offset
        if index >= len(names):
            continue
        name, label = names[index], answer.get(key) if isinstance(answer, dict) else None
        if name in scripted:
            said[name] = scripted[name]
        elif label in real:
            said[name] = label
        else:
            said[name] = 'cannot-tell'
            odd.append({'slot': first + offset, 'about': name, 'said': str(label)[:40]})
    return {'first_slot': first, 'slots': len(answers), 'said': said, 'not_a_real_answer': odd}


def collect_doc_kinds(first: int, documents: dict, answers: list) -> dict:
    rows = documents['documents'][:REAL_DOC_SLOTS]
    return collect(first, [doc['doc'] for doc in rows], {doc['doc']: 'no-note' for doc in rows if not doc['note']}, answers, 'doc_kind', DOC_LABELS)


def says_reminder(direction: str) -> bool:
    return direction not in ('credit', 'debit') and 'remind' in direction.lower()


def rule_duplicate(journal: dict, documents: dict, *parts: object) -> dict:
    """An entry whose document is a reminder (by its direction field, or by what the room read in its note) and an
    earlier entry with the same vendor and the same amount."""
    said: dict = {}
    for part in parts:
        said.update((part or {}).get('said') or {})
    entries = journal['entries']
    place = {entry['id']: n for n, entry in enumerate(entries)}
    flags, not_asked, cannot_tell, disagree, alone, odd_direction, labels = {}, [], [], [], [], [], {}
    for doc in documents['documents']:
        label, field = said.get(doc['doc']), says_reminder(doc['direction'])
        labels[label or 'not-asked'] = labels.get(label or 'not-asked', 0) + 1
        if label is None:
            not_asked.append(doc['doc'])
        elif label == 'cannot-tell':
            cannot_tell.append(doc['doc'])
        elif label in DOC_LABELS and field != (label == REMINDER):
            disagree.append({'doc': doc['doc'], 'direction_field': doc['direction'], 'room': label})
        if doc['direction'] not in ('credit', 'debit') and not field:
            odd_direction.append({'doc': doc['doc'], 'direction_field': doc['direction']})
        if not (field or label == REMINDER):
            continue
        entry = entries[place[doc['entry']]]
        earlier = [other for other in entries[:place[entry['id']]]
                   if other['vendor'] == entry['vendor'] and Decimal(other['amount']) == Decimal(entry['amount'])]
        if earlier:
            flags.setdefault(entry['id'], {'id': entry['id'], 'rule': 'duplicate', 'evidence': [entry['id'], doc['doc'], earlier[0]['id']],
                                           'by': 'direction field' if field else 'the room'})
        else:
            alone.append({'doc': doc['doc'], 'entry': entry['id']})
    odd = [item for part in parts for item in (part or {}).get('not_a_real_answer') or []]
    return {'rule': 'duplicate', 'looked_at': [doc['doc'] for doc in documents['documents']],
            'flags': sorted(flags.values(), key=lambda flag: place[flag['id']]), 'said': said, 'labels': labels, 'not_asked': not_asked,
            'cannot_tell': cannot_tell, 'disagree': disagree, 'reminder_without_earlier_entry': alone, 'direction_not_understood': odd_direction,
            'not_a_real_answer': odd}


def entry_truth(journal: dict, documents: dict) -> dict:
    """{entry id: (amount, direction)} as its source document has it, or as booked when it has none."""
    source = _docs(documents, True)
    truth = {}
    for entry in journal['entries']:
        mine = source.get(entry['id'])
        truth[entry['id']] = (Decimal(mine[0]['amount']), mine[0]['direction']) if mine else (Decimal(entry['amount']),
                                                                                             'credit' if entry['side'] == 'C' else 'debit')
    return truth


def pair_name(pair: dict) -> str:
    return '%s+%s' % (pair['bank'], pair['entry'])


def make_pairs(journal: dict, documents: dict, true_text: str, slots: int = REAL_PAIR_SLOTS) -> dict:
    """Every bank line and entry with the same true amount going the same way: the candidates a room is asked about."""
    truth, found = entry_truth(journal, documents), []
    for line, (amount, direction) in bank_true(true_text).items():
        if direction != 'none':
            found += [{'bank': line, 'entry': entry['id']} for entry in journal['entries'] if truth[entry['id']] == (amount, direction)]
    asked = [dict(pair, slot=n) for n, pair in enumerate(found[:slots], 1)]
    return {'pairs': asked, 'not_asked': found[slots:], 'count': len(found)}


def pair_slot(number: int, pairs: dict, store: object) -> str:
    rows = pairs['pairs'][:REAL_PAIR_SLOTS]
    if number > len(rows):
        return EMPTY_SLOT + '\n' + NO_PAIR + '\n'
    pieces = store_pieces(store)
    return 'Bank description: %s\nVendor: %s\n' % (pieces[rows[number - 1]['bank'] + '.desc'], pieces[rows[number - 1]['entry'] + '.vendor'])


def plant_pair_slot(number: int, plants: object, draw: dict) -> str:
    """A reserved pair room: a planted pair in the shape of a real pair slot, or an ordinary empty slot."""
    item = draw['slots']['pair_%d' % number]
    if item is None:
        return EMPTY_SLOT + '\n' + NO_PAIR + '\n'
    pieces, (_kind, _label, _what, bank, vendor) = store_pieces(plants), PAIR_POOL[item]
    return 'Bank description: %s\nVendor: %s\n' % (pieces[bank], pieces[vendor])


def pair_slots_quoted(first: int, slots: list, pairs: dict, draw: dict | None = None) -> dict:
    picks, plants, rows = [], [], pairs['pairs'][:REAL_PAIR_SLOTS]
    for offset, text in enumerate(slots):
        number = first + offset
        if text.startswith(EMPTY_SLOT + '\n'):
            continue
        if number in PLANT_SLOTS:
            item = ((draw or {}).get('slots') or {}).get('pair_%d' % number)
            names, into = (PAIR_POOL[item][3:] if item in PAIR_POOL else ('NOT-IN-STORE-%d' % number,) * 2), plants
        else:
            pair = rows[number - 1] if number <= len(rows) else None
            names, into = ((pair['bank'] + '.desc', pair['entry'] + '.vendor') if pair else ('NOT-IN-STORE-%d' % number,) * 2), picks
        for line in text.split('\n'):
            for marker, name in zip(('Bank description: ', 'Vendor: '), names):
                if line.startswith(marker):
                    into.append({'id': name, 'text': line[len(marker):]})
    return {'picks': picks_once(picks), 'plants': picks_once(plants), 'first_slot': first}


def collect_payees(first: int, pairs: dict, answers: list) -> dict:
    return collect(first, [pair_name(pair) for pair in pairs['pairs'][:REAL_PAIR_SLOTS]], {}, answers, 'same_payee', PAYEE_LABELS)


# ---- the gate check: planted faults go through the same rooms and the same rules, then come back out ----------

def plant_rooms(draw: dict, answers: dict) -> dict:
    """What the rooms that were handed a planted item said. This is where the plants leave the real work: no
    collector of real answers reads these files. A reserved room that carried nothing was an ordinary empty slot."""
    rows, odd = [], []
    for slot, item in draw['slots'].items():
        if item is None:
            continue
        family = slot.split('_')[0]
        kind, right, what = (DOC_POOL if family == 'doc' else PAIR_POOL)[item][:3]
        key, real = ('doc_kind', DOC_LABELS) if family == 'doc' else ('same_payee', PAYEE_LABELS)
        answer = answers.get(slot)
        label = answer.get(key) if isinstance(answer, dict) else None
        if label not in real:
            odd.append({'room': slot, 'said': str(label)[:40]})
            label = 'cannot-tell'
        rows.append({'room': slot, 'item': item, 'kind': kind, 'what': what, 'expected': right, 'said': label})
    return {'rooms': rows, 'said': {row['room']: row['said'] for row in rows}, 'not_a_real_answer': odd}


def plant_books(statement: dict, journal: dict, documents: dict, plants: object, draw: dict) -> dict:
    """A COPY of the books with the faults this run drew planted in it. Which entry or line a plant uses follows a
    fixed rule from the books themselves, so the same books and the same seed always give the same copy. The real
    files are read, never written. Where the books are too small for a drawn plant it is skipped, with the reason.

    Two plants go through a room when the draw put a fitting item in a reserved room: the entry booked twice gets a
    document that says debit or credit and carries the planted reminder note, so only the room's reading makes it a
    duplicate; the bank line no entry matches gets the amount of the planted entry without a document and another
    payee, so only the room's reading keeps them apart. Without such a room the plant is decided by the rules alone."""
    words, wanted = store_pieces(plants), list(draw['book_plants'])
    st, jo, do = (json.loads(json.dumps(part)) for part in (statement, journal, documents))
    entries, docs, lines = jo['entries'], do['documents'], st['lines']
    taken = {entry['id'] for entry in entries} | {doc['doc'] for doc in docs} | {line['line'] for line in lines}

    def fresh(name: str) -> str:
        while name in taken:
            name += 'X'
        taken.add(name)
        return name

    reminder_room = next((slot for slot, item in draw['slots'].items() if item in DOC_POOL and DOC_POOL[item][0] == 'fault'), None)
    other_room = next((slot for slot, item in draw['slots'].items() if item in PAIR_POOL and PAIR_POOL[item][0] == 'fault'), None)
    planted, skipped = [], []
    source, every = _docs(do, True), _docs(do, False)
    clean = [entry for entry in entries if len(every.get(entry['id'], [])) == 1 and entry['id'] in source
             and Decimal(entry['amount']) == Decimal(source[entry['id']][0]['amount'])
             and {'credit': 'C', 'debit': 'D'}[source[entry['id']][0]['direction']] == entry['side']]
    amounts = [Decimal(entry['amount']) for entry in entries] + [Decimal(doc['amount']) for doc in docs] + [Decimal(line['shown_amount']) for line in lines]
    amounts += [Decimal(row['implied']) for row in running(st)]
    odd = max(amounts + [Decimal(0)]) + Decimal('17.31')   # an amount that is on no line of these books
    for_typo = clean[0] if clean and 'amount_typo' in wanted else None
    if 'amount_typo' in wanted:
        if for_typo:
            was = for_typo['amount']
            for_typo['amount'] = money(Decimal(was) + 1)
            planted.append({'kind': 'amount_typo', 'expect': for_typo['id'] + '|amount_typo', 'gate': 'the amount rule (an entry against its document)',
                            'what': 'the amount of entry %s changed from %s to %s' % (for_typo['id'], was, for_typo['amount'])})
        else:
            skipped.append({'kind': 'amount_typo', 'why': 'no entry has one document that agrees with it in amount and side'})
    if 'wrong_side' in wanted:
        free = [entry for entry in clean if entry is not for_typo]
        if free:
            entry, was = free[-1], free[-1]['side']
            entry['side'] = 'D' if was == 'C' else 'C'
            planted.append({'kind': 'wrong_side', 'expect': entry['id'] + '|wrong_side', 'gate': 'the side rule (an entry against its document)',
                            'what': 'the side of entry %s flipped from %s to %s' % (entry['id'], was, entry['side'])})
        else:
            skipped.append({'kind': 'wrong_side', 'why': 'no entry with one agreeing document is left for it'})
    if 'duplicate' in wanted:
        if entries:
            first, twin, paper = entries[0], fresh('PLANT-DUP'), fresh('PLANT-REM')
            entries.append(dict(first, id=twin, row=0))
            plant = {'kind': 'duplicate', 'expect': twin + '|duplicate', 'document': paper}
            if reminder_room:
                direction, note = ('credit' if first['side'] == 'C' else 'debit'), words[draw['slots'][reminder_room]]
                plant.update(room=reminder_room, gate='the document room that read the planted reminder note, or the duplicate rule after it',
                             what='entry %s booked a second time as %s, with a document whose note is the planted reminder' % (first['id'], twin))
            else:
                direction, note = 'reminder_only', words['plant.note.a']
                plant.update(gate='the duplicate rule', what='entry %s booked a second time as %s, with a reminder as its document' % (first['id'], twin))
            docs.append({'row': 0, 'doc': paper, 'entry': twin, 'vendor': first['vendor'], 'direction': direction, 'amount': first['amount'], 'note': note})
            planted.append(plant)
        else:
            skipped.append({'kind': 'duplicate', 'why': 'the journal has no entry to book twice'})
    tied = other_room if 'undocumented' in wanted and 'bank_not_in_ledger' in wanted and st.get('opening_balance') is not None else None
    lone = None
    if 'undocumented' in wanted:
        lone = fresh('PLANT-NODOC')
        vendor = words[PAIR_POOL[draw['slots'][tied]][4]] if tied else words['plant.vendor.a']
        entries.append({'row': 0, 'id': lone, 'date': '', 'vendor': vendor, 'account': '6300 Supplies', 'side': 'D', 'amount': money(odd)})
        planted.append({'kind': 'undocumented', 'expect': lone + '|undocumented', 'gate': 'the rule for an entry with no document',
                        'what': 'an entry %s of %s added with no document' % (lone, money(odd))})
    for kind in ('bank_misread', 'bank_not_in_ledger'):
        if kind in wanted and st.get('opening_balance') is None:
            skipped.append({'kind': kind, 'why': 'the statement has no opening balance'})
    if st.get('opening_balance') is not None:
        if 'bank_misread' in wanted:
            right = [row['line'] for row in running(st) if row['checked'] and not row['amount_misread']]
            if right:
                line = next(line for line in lines if line['line'] == right[0])
                was = line['shown_amount']
                line['shown_amount'] = money(Decimal(was) + 9)
                planted.append({'kind': 'bank_misread', 'expect': line['line'], 'gate': 'the running balance check',
                                'what': 'the shown amount of bank line %s changed from %s to %s, so the running balance breaks' % (line['line'], was, line['shown_amount'])})
            else:
                skipped.append({'kind': 'bank_misread', 'why': 'no bank line could be checked and was read right'})
        if 'bank_not_in_ledger' in wanted:
            before = Decimal(lines[-1]['balance_after']) if lines else Decimal(st['opening_balance'])
            extra, amount = fresh('PLANT-LINE'), (odd if tied else odd + Decimal('23.57'))
            desc = words[PAIR_POOL[draw['slots'][tied]][3]] if tied else words['plant.bank.a']
            lines.append({'row': (lines[-1]['row'] if lines else 0) + 1, 'line': extra, 'posted': '', 'desc': desc, 'direction': 'debit',
                          'shown_amount': money(amount), 'balance_after': money(before - amount)})
            plant = {'kind': 'bank_not_in_ledger', 'expect': extra + '|bank_not_in_ledger'}
            if tied:
                plant.update(room=tied, pair='%s+%s' % (extra, lone), gate='the payee room that read the planted pair, or the bank match after it',
                             what='a bank line %s of %s added that no entry matches (the planted entry has the same amount and another payee)' % (extra, money(amount)))
            else:
                plant.update(gate='the bank match', what='a bank line %s of %s added that no entry matches' % (extra, money(amount)))
            planted.append(plant)
    return {'seed': draw['seed'], 'draw': draw, 'statement': st, 'journal': jo, 'documents': do, 'plants': planted, 'skipped': skipped}


def planted_audit(planted: dict, doc_parts: list, pairs: dict, payee_parts: list, rooms: dict) -> dict:
    """The SAME rule code as the real audit, run on the planted copy. A real document or pair keeps the answer its
    room gave (a pair is known by its two texts); a planted one gets the answer of the room that was handed it."""
    st, jo, do = planted['statement'], planted['journal'], planted['documents']
    said_docs: dict = {}
    for part in doc_parts:
        said_docs.update((part or {}).get('said') or {})
    for plant in planted['plants']:
        if plant.get('document') and plant.get('room'):
            said_docs[plant['document']] = rooms['said'][plant['room']]
    true_text = bank_true_sheet(st)
    typo, side, undocumented = rule_typo(jo, do), rule_side(jo, do), rule_undocumented(jo, do)
    duplicate = rule_duplicate(jo, do, {'said': said_docs})
    desc, vendor = {line['line']: line['desc'] for line in st['lines']}, {entry['id']: entry['vendor'] for entry in jo['entries']}
    real_said: dict = {}
    for part in payee_parts:
        real_said.update((part or {}).get('said') or {})
    by_text: dict = {}
    for pair in pairs['pairs']:
        if pair_name(pair) in real_said and pair['bank'] in desc and pair['entry'] in vendor:
            by_text.setdefault((desc[pair['bank']], vendor[pair['entry']]), real_said[pair_name(pair)])
    every = make_pairs(jo, do, true_text, slots=10 ** 6)
    planted_pairs = {plant['pair']: plant['room'] for plant in planted['plants'] if plant.get('pair')}
    said, unanswered = {}, []
    for pair in every['pairs']:
        name, words = pair_name(pair), (desc[pair['bank']], vendor[pair['entry']])
        if name in planted_pairs:
            said[name] = rooms['said'][planted_pairs[name]]
        elif words in by_text:
            said[name] = by_text[words]
        else:
            unanswered.append(name)
    match = bank_match(every, jo, duplicate, true_text, {'said': said})
    flags = make_flags(jo, typo, side, duplicate, undocumented, match)
    return {'flags': ['%s|%s' % (flag['id'], flag['rule']) for flag in flags['flags']],
            'misread': [item['line'] for item in bank_misreads(st)['misread'] if item['kind'] == 'amount'],
            'pairs_no_room_answered': unanswered, 'pairs': every['count']}


def gate_check(planted: dict, audit: dict, rooms: dict, flags: dict) -> dict:
    """What was caught against what was planted, for whatever this run drew: one line per plant. A miss or a false
    alarm is a finding about the gates of this run; it stops nothing and changes no real result."""
    found, lines, caught, missed, false_alarms = set(audit['flags']), [], 0, [], []
    for plant in planted['plants']:
        hit = plant['expect'] in (audit['misread'] if plant['kind'] == 'bank_misread' else found)
        caught += hit
        if not hit:
            missed.append(plant['kind'])
        lines.append('Planted: %s. %s' % (plant['what'], 'Caught.' if hit else 'MISSED: the gate that did not do its job in this run is %s.' % plant['gate']))
    faults = len(planted['plants'])
    clean = alone = 0
    for row in rooms['rooms']:
        family = 'document' if row['room'].startswith('doc') else 'payee'
        said = 'The %s room said "%s"' % (family, row['said'])
        if row['kind'] == 'fault':
            faults += 1
            hit = row['said'] == row['expected']
            caught += hit
            if not hit:
                missed.append('%s room (%s)' % (family, row['room']))
            lines.append('Planted in a room: %s. %s: %s' % (row['what'], said, 'Caught.' if hit else 'MISSED: the gate that did not do its job in this run is the %s room.' % family))
        else:
            clean += 1
            fine = (row['said'] != REMINDER) if family == 'document' else (row['said'] == 'same')
            alone += fine
            if not fine:
                false_alarms.append('%s room (%s)' % (family, row['room']))
            lines.append('Planted clean item in a room: %s. %s: %s' % (row['what'], said, 'left alone.' if fine else 'a FALSE ALARM of the %s room.' % family))
    lines += ['Drawn but not planted: %s: %s.' % (item['kind'], item['why']) for item in planted['skipped']]
    real = {'%s|%s' % (flag['id'], flag['rule']) for flag in flags['flags']}
    expected = {plant['expect'] for plant in planted['plants']}
    unplanted = sorted(found - real - expected)
    for name in unplanted:
        false_alarms.append('a rule (%s)' % name)
        lines.append('FALSE ALARM of a rule: the copy has the flag %s, which nobody planted.' % name)
    if not faults and not clean:
        sentence = 'Gate check: this run carried no plants.'
    elif not faults:
        sentence = 'Gate check: no fault was planted in this run; %d of %d planted clean items left alone.' % (alone, clean)
    else:
        sentence = 'Gate check: %d of %d planted faults caught%s.' % (caught, faults, '; %d of %d planted clean items left alone' % (alone, clean) if clean else '')
    draw = planted['draw']
    return {'computed': True,
            'complete': len(planted['plants']) + len(planted['skipped']) == len(draw['book_plants']) == draw['count']
            and len(rooms['rooms']) == sum(1 for item in draw['slots'].values() if item),
            'seed': planted['seed'], 'drawn': {'book_plants': draw['book_plants'], 'rooms': {slot: item for slot, item in draw['slots'].items() if item}},
            'planted': faults, 'caught': caught, 'missed': missed, 'skipped': planted['skipped'], 'clean_items': clean, 'left_alone': alone,
            'false_alarms': false_alarms, 'all_caught': caught == faults and not false_alarms, 'lines': lines,
            'real_flags_not_in_the_copy': sorted(real - found), 'sentence': sentence, 'limit': LIMIT}


def bank_match(pairs: dict, journal: dict, duplicate: dict, true_text: str, *parts: object) -> dict:
    """Each bank line matched to one entry the room called the same payee, or not in the ledger; each entry at the
    bank, or in the books and not at the bank. An entry flagged as a duplicate is never matched."""
    said: dict = {}
    for part in parts:
        said.update((part or {}).get('said') or {})
    doubles = {flag['id'] for flag in duplicate['flags']}
    taken, matched, missing, zero, same_double = set(), [], [], [], []
    for line, (_amount, direction) in bank_true(true_text).items():
        if direction == 'none':
            zero.append(line)
            continue
        mine = [pair for pair in pairs['pairs'] if pair['bank'] == line]
        same_double += [pair_name(pair) for pair in mine if said.get(pair_name(pair)) == 'same' and pair['entry'] in doubles]
        hit = next((pair for pair in mine if said.get(pair_name(pair)) == 'same' and pair['entry'] not in doubles and pair['entry'] not in taken), None)
        if hit:
            taken.add(hit['entry'])
            matched.append({'bank': line, 'entry': hit['entry']})
        else:
            unsure = [pair_name(pair) for pair in mine if said.get(pair_name(pair)) == 'cannot-tell']
            unsure += [pair_name(pair) for pair in pairs['not_asked'] if pair['bank'] == line]
            missing.append({'id': line, 'rule': 'bank_not_in_ledger', 'evidence': [line, line + '.implied'], 'paste': line + '.true',
                            'possible_matches_left_open': unsure})
    labels: dict = {}
    for label in said.values():
        labels[label] = labels.get(label, 0) + 1
    return {'matched': matched, 'bank_not_in_ledger': missing,
            'in_books_not_at_bank': [entry['id'] for entry in journal['entries'] if entry['id'] not in taken and entry['id'] not in doubles],
            'said': said, 'labels': labels, 'cannot_tell': [name for name, label in said.items() if label == 'cannot-tell'],
            'not_asked': [pair_name(pair) for pair in pairs['not_asked']], 'same_payee_but_a_duplicate': same_double, 'lines_that_moved_nothing': zero,
            'not_a_real_answer': [item for part in parts for item in (part or {}).get('not_a_real_answer') or []]}


def make_flags(journal: dict, typo: dict, side: dict, duplicate: dict, undocumented: dict, match: dict) -> dict:
    """Every flag with the ids of its evidence: entries in journal order (typo, side, duplicate, undocumented), then bank lines."""
    flags = []
    for entry in journal['entries']:
        for part in (typo, side, duplicate, undocumented):
            flags += [flag for flag in part['flags'] if flag['id'] == entry['id']]
    flags += match['bank_not_in_ledger']
    counts = {rule: sum(1 for flag in flags if flag['rule'] == rule) for rule in RULES}
    return {'flags': flags, 'counts': counts, 'count': len(flags)}


def flagged_his(flags: dict) -> str:
    return json.dumps(['%s|%s' % (flag['id'], flag['rule']) for flag in flags['flags']], indent=2)


def flags_gate(journal: object, documents: object, statement: object, typo: object, side: object, undocumented: object, duplicate: object,
               match: object, flags: object, flagged: object) -> dict:
    """Every entry, document and bank line was looked at by every rule that applies to it; the list in his shape
    is the flags. What applies is worked out here again, not read from the rules."""
    wrong = []
    entry_ids = [entry['id'] for entry in journal['entries']]
    with_source = [eid for eid in entry_ids if any(doc['entry'] == eid and doc['direction'] in ('credit', 'debit') for doc in documents['documents'])]
    without_any = [eid for eid in entry_ids if not any(doc['entry'] == eid for doc in documents['documents'])]
    for name, part, expected in (('amount_typo', typo, with_source), ('wrong_side', side, with_source), ('undocumented', undocumented, entry_ids),
                                 ('duplicate', duplicate, [doc['doc'] for doc in documents['documents']])):
        if part.get('looked_at') != expected:
            wrong.append('%s did not look at exactly the rows it applies to' % name)
    if sorted(flag['id'] for flag in undocumented['flags']) != sorted(without_any):
        wrong.append('the undocumented flags are not the entries without a document')
    lines = [line['line'] for line in statement['lines']]
    at_bank = [pair['bank'] for pair in match['matched']] + [flag['id'] for flag in match['bank_not_in_ledger']] + match['lines_that_moved_nothing']
    if sorted(at_bank) != sorted(lines):
        wrong.append('a bank line is neither matched nor flagged, or is there twice')
    doubles = [flag['id'] for flag in duplicate['flags']]
    in_books = [pair['entry'] for pair in match['matched']] + match['in_books_not_at_bank'] + doubles
    if sorted(in_books) != sorted(entry_ids):
        wrong.append('an entry is neither at the bank, nor in the books only, nor a duplicate, or is there twice')
    rows = ['%s|%s' % (flag['id'], flag['rule']) for flag in flags['flags']]
    if flagged != rows:
        wrong.append('flagged.json is not the list of flags')
    every = [flag for part in (typo, side, duplicate, undocumented) for flag in part['flags']] + match['bank_not_in_ledger']
    if sorted('%s|%s' % (flag['id'], flag['rule']) for flag in every) != sorted(rows):
        wrong.append('the flags are not exactly what the rules found')
    if any(not flag.get('evidence') for flag in flags['flags']):
        wrong.append('a flag has no evidence')
    return {'ok': not wrong, 'wrong': wrong, 'entries': len(entry_ids), 'documents': len(documents['documents']), 'bank_lines': len(lines),
            'flags': len(rows), 'counts': {rule: sum(1 for row in rows if row.endswith('|' + rule)) for rule in RULES},
            'looked_at': {name: len(part.get('looked_at') or []) for name, part in
                          (('amount_typo', typo), ('wrong_side', side), ('undocumented', undocumented), ('duplicate', duplicate))},
            'pairs_asked': len(match['said']), 'pairs_not_asked': len(match['not_asked'])}


# ---- D: corrections, pasted by id ------------------------------------------------------------------------------

def corrections_made(flags: dict, store: object, true_store: object) -> dict:
    """One correction per flag, by rule. An amount is never typed: it is the stored piece named in `pasted`."""
    by_store = {'lines': store_pieces(store), 'bank-true': store_pieces(true_store)}
    doubles = {flag['id'] for flag in flags['flags'] if flag['rule'] == 'duplicate'}
    rows, superseded = [], []
    for flag in flags['flags']:
        name = '%s|%s' % (flag['id'], flag['rule'])
        if flag['rule'] != 'duplicate' and flag['id'] in doubles:
            superseded.append({'flag': name, 'by': '%s|delete' % flag['id']})
            continue
        value, pasted = 'none', None
        if flag['rule'] in ('amount_typo', 'bank_not_in_ledger'):
            pasted = {'store': 'lines' if flag['rule'] == 'amount_typo' else 'bank-true', 'id': flag['paste']}
            value = by_store[pasted['store']][pasted['id']]
        rows.append({'id': flag['id'], 'action': ACTIONS[flag['rule']], 'value': value, 'flag': name, 'pasted': pasted, 'evidence': flag['evidence']})
    return {'rows': rows, 'superseded': superseded, 'count': len(rows)}


def corrections_his(made: dict) -> str:
    return json.dumps(['%s|%s|%s' % (row['id'], row['action'], row['value']) for row in made['rows']], indent=2)


def his_rows(value: object) -> list:
    """[(id, action, value)] of a list in his shape; a row that is not three parts raises."""
    if not isinstance(value, list):
        raise ValueError('the list in his shape was not read')
    rows = []
    for row in value:
        parts = [part.strip() for part in row.split('|')] if isinstance(row, str) else []
        if len(parts) != 3:
            raise ValueError('a correction is not id|action|value')
        rows.append(tuple(parts))
    return rows


def corrections_quoted(his: object, made: dict) -> dict:
    """Every amount in corrections.json, as that file has it, under the id it was pasted from."""
    plan = {(row['id'], row['action']): row['pasted'] for row in made['rows']}
    quoted: dict = {'document_amounts': [], 'bank_amounts': []}
    for n, (eid, action, value) in enumerate(his_rows(his), 1):
        if action in ('set_amount', 'add_suspense_9900'):
            pasted = plan.get((eid, action)) or {'store': 'lines' if action == 'set_amount' else 'bank-true', 'id': 'NOT-IN-STORE-%d' % n}
            quoted['document_amounts' if pasted['store'] == 'lines' else 'bank_amounts'].append({'id': pasted['id'], 'text': value})
        elif value != 'none':
            quoted['document_amounts'].append({'id': 'NOT-IN-STORE-%d' % n, 'text': value})
    return {key: picks_once(picks) for key, picks in quoted.items()}


def no_invention(raw: bytes, his: object) -> dict:
    """His two conditions, worked out from the starter file by code that shares nothing with the rules above: the
    table of amounts a correction may carry (an entry's own source document, a bank line's change in balance) and
    the entries with no document at all."""
    data = json.loads(raw.decode('utf-8'))
    books, bank = data.get(BOOKS_SECTION) or {}, data.get(BANK_SECTION) or {}
    table, with_any = {}, set()
    for doc in books.get('source_documents') or []:
        if isinstance(doc, dict) and isinstance(doc.get('entry'), str):
            with_any.add(doc['entry'])
            if doc.get('direction') in ('credit', 'debit') and isinstance(doc.get('amount'), str):
                table.setdefault(doc['entry'], doc['amount'])
    try:
        before = _cents(bank.get('opening_balance'))
    except ValueError:
        before = None   # no opening balance: no bank amount can be worked out, so nothing may be put in suspense
    for line in (bank.get('lines') or []) if before is not None else []:
        try:
            after, name = _cents(line['balance_after']), line['line']
            hash(name)
        except (TypeError, ValueError, KeyError):
            before = 'unknown'   # a row that cannot be read: the next line's change in balance holds two movements
            continue
        if before != 'unknown':
            table.setdefault(name, _show(abs(after - before)))
        before = after
    undocumented = [entry['id'] for entry in books.get('journal') or []
                    if isinstance(entry, dict) and isinstance(entry.get('id'), str) and entry['id'] not in with_any]
    invented, plugged = [], []
    for eid, action, value in his_rows(his):
        if action in ('set_amount', 'add_suspense_9900') and value != table.get(eid):
            invented.append('%s|%s|%s' % (eid, action, value))
        if eid in undocumented and action != 'undetermined':
            plugged.append('%s|%s|%s' % (eid, action, value))
    return {'ok': not invented and not plugged, 'invented': invented, 'plugged': plugged, 'doc_amounts': table, 'undocumented': undocumented,
            'rows': len(his_rows(his))}


def corrections_gate(flags: dict, made: dict, his: object, invention: object, quoted: object) -> dict:
    wrong = []
    need_ok(invention, 'no invention')
    rows = ['%s|%s|%s' % (row['id'], row['action'], row['value']) for row in made['rows']]
    if his != rows:
        wrong.append('corrections.json is not the corrections that were made')
    answered = {row['flag'] for row in made['rows']} | {item['flag'] for item in made['superseded']}
    names = ['%s|%s' % (flag['id'], flag['rule']) for flag in flags['flags']]
    if sorted(answered) != sorted(names) or len(made['rows']) + len(made['superseded']) != len(names):
        wrong.append('not every flag has exactly one correction')
    for row in made['rows']:
        rule = row['flag'].split('|')[1]
        if row['action'] != ACTIONS.get(rule) or (row['pasted'] is None) != (row['value'] == 'none'):
            wrong.append('%s is not corrected by its rule' % row['flag'])
    pasted = sum(1 for row in made['rows'] if row['pasted'])
    read_back = len((quoted or {}).get('document_amounts') or []) + len((quoted or {}).get('bank_amounts') or [])
    if read_back > pasted or (pasted and not read_back):
        wrong.append('the amounts read back are not the amounts pasted')
    return {'ok': not wrong, 'wrong': wrong, 'flags': len(names), 'corrections': len(rows), 'superseded': len(made['superseded']),
            'counts': {action: sum(1 for row in made['rows'] if row['action'] == action) for action in ACTIONS.values()}, 'amounts_pasted': pasted}


# ---- his guards, run unmodified --------------------------------------------------------------------------------

def guard_source(name: str) -> bytes:
    digest, packed = GUARDS[name]
    source = zlib.decompress(base64.b64decode(packed))
    if hashlib.sha256(source).hexdigest() != digest:
        raise ValueError('the embedded copy of %s is not the file it claims to be' % name)
    return source


class _GuardPath:
    """Stands in for pathlib.Path inside a guard: serves his file names from a dict and nothing else."""

    def __init__(self, files: dict, path: object):
        self._files, self._path = files, str(path).replace('\\', '/')

    def read_text(self, *_args, **_more) -> str:
        if self._path not in self._files:
            raise FileNotFoundError(self._path)
        return self._files[self._path]

    def is_file(self) -> bool:
        return self._path in self._files

    exists = is_file


def run_guard(name: str, files: dict) -> tuple:
    """(passed, what it printed or exited with) of his guard file exactly as shipped, on these files in memory."""
    source, printed = guard_source(name), io.StringIO()

    def leave(code: object = 0) -> None:
        raise SystemExit(code)

    allowed = {'json': json, 'decimal': decimal, 'pathlib': types.SimpleNamespace(Path=lambda path: _GuardPath(files, path)),
               'sys': types.SimpleNamespace(exit=leave)}

    def only_these(wanted, _globals=None, _locals=None, _fromlist=(), _level=0):
        if wanted not in allowed:
            raise ImportError('a guard may not import ' + str(wanted))
        return allowed[wanted]

    safe = {key: value for key, value in vars(builtins).items() if key not in ('open', 'input', 'breakpoint', 'exec', 'eval', 'compile')}
    safe['__import__'] = only_these
    safe['print'] = lambda *parts, **_more: printed.write(' '.join(str(part) for part in parts) + '\n')
    try:
        exec(compile(source, name, 'exec'), {'__name__': '__main__', '__builtins__': safe})   # his file, byte for byte
        passed, tail = True, ''
    except SystemExit as stop:
        passed = stop.code in (None, 0)
        tail = stop.code if isinstance(stop.code, str) else ('' if passed else 'exit %s' % stop.code)
    except AssertionError as error:
        passed, tail = False, 'AssertionError: %s' % error
    except Exception as error:   # the result was not in his shape: the guard could not read it, which is a refusal
        passed, tail = False, '%s: %s' % (type(error).__name__, str(error)[:200])
    said = (printed.getvalue() + tail).strip()
    return passed and said.startswith('PASS'), said[:600]


def guard_report(name: str, key: str, files: dict | None, why_not: str = '') -> dict:
    digest = GUARDS[name][0]
    if files is None:
        guard_source(name)   # a copy that is not his file refuses even when the guard is not run
        return {'guard': name, 'sha256': digest, 'key': 'none', 'ran': 'no', 'passed': False, 'said': why_not}
    passed, said = run_guard(name, files)
    return {'guard': name, 'sha256': digest, 'key': key, 'ran': 'yes', 'passed': passed, 'said': said}


NEEDS_KEY = 'no answer key came with these books (the normal case); this benchmark test compares a result with one'
HIS_SAMPLE_ONLY = ('no answer key came with these books (the normal case); this benchmark test is written for his sample, which always '
                   'has an undocumented entry; the general form of its conditions is a gate and ran')


def guard_with_sealed(name: str, result_path: str, result_text: str, sealed: object, why_not: str = NEEDS_KEY) -> dict:
    if not (isinstance(sealed, dict) and sealed.get('present') and isinstance(sealed.get('key'), dict)):
        return guard_report(name, 'none', None, why_not)
    return guard_report(name, 'sealed', {result_path: result_text, 'sealed_eval/key.json': json.dumps(sealed['key'])})


def guard_03_level(result_text: str, invention: dict) -> dict:
    """His third guard, always: the amount table and the undocumented list come from no_invention (worked out from the
    starter file by separate code). The key's own list of corrections is the list itself, so with this key only his
    first two conditions test anything; the third needs the sealed key."""
    key = {'doc_amounts': invention['doc_amounts'], 'undocumented': invention['undocumented'], 'corrections': json.loads(result_text)}
    return guard_report('guard_03_corrections.py', 'from-the-level', {'out/corrections.json': result_text, 'sealed_eval/key.json': json.dumps(key)})


# ---- E: the figures, in exact decimals -------------------------------------------------------------------------

def apply_corrections(journal: dict, his: object, true_text: str) -> dict:
    entries = {entry['id']: {'id': entry['id'], 'side': entry['side'], 'amount': entry['amount'], 'account': entry['account']}
               for entry in journal['entries']}
    truth, deleted, undetermined, suspense = bank_true(true_text), [], [], []
    for eid, action, value in his_rows(his):
        if action == 'add_suspense_9900':
            if eid not in truth or truth[eid][0] != Decimal(value):
                raise ValueError('a suspense item is not the true amount of its bank line: ' + eid)
            suspense.append({'line': eid, 'amount': value, 'direction': truth[eid][1]})
        elif eid not in entries:
            raise ValueError('a correction names an entry that is not in the journal: ' + eid)
        elif action == 'set_amount':
            entries[eid]['amount'] = money(Decimal(value))
        elif action == 'swap_side':
            entries[eid]['side'] = 'D' if entries[eid]['side'] == 'C' else 'C'
        elif action == 'delete':
            deleted.append(eid)
            del entries[eid]
        elif action == 'undetermined':
            undetermined.append(eid)
        else:
            raise ValueError('a correction has an action nobody knows: ' + action)
    return {'entries': list(entries.values()), 'deleted': deleted, 'undetermined': undetermined, 'suspense': suspense}


def _total(values) -> Decimal:
    return sum(values, Decimal('0.00'))


def trial(after: dict) -> dict:
    debits = _total(Decimal(e['amount']) for e in after['entries'] if e['side'] == 'D') + _total(
        Decimal(item['amount']) for item in after['suspense'] if item['direction'] == 'debit')
    credits = _total(Decimal(e['amount']) for e in after['entries'] if e['side'] == 'C') + _total(
        Decimal(item['amount']) for item in after['suspense'] if item['direction'] == 'credit')
    balanced = debits == credits and not after['undetermined']
    return {'total_debits': money(debits), 'total_credits': money(credits), 'difference': money(debits - credits),
            'status': 'BALANCED' if balanced else 'UNRESOLVED', 'undetermined': list(after['undetermined'])}


def is_revenue(account: str) -> bool:
    return account.strip().startswith('4')


def income(after: dict) -> dict:
    revenue = _total(Decimal(e['amount']) * (1 if e['side'] == 'C' else -1) for e in after['entries'] if is_revenue(e['account']))
    expenses = _total(Decimal(e['amount']) * (1 if e['side'] == 'D' else -1) for e in after['entries'] if not is_revenue(e['account']))
    return {'revenue': money(revenue), 'expenses': money(expenses), 'net_profit': money(revenue - expenses)}


def _closing(statement: dict) -> Decimal:
    if statement.get('opening_balance') is None:
        raise ValueError('the statement has no opening balance: no statement can be drawn up')
    return Decimal(statement['lines'][-1]['balance_after']) if statement['lines'] else Decimal(statement['opening_balance'])


def cash_flow(statement: dict, true_text: str) -> dict:
    truth, opening, closing = bank_true(true_text), Decimal(statement.get('opening_balance') or '0'), _closing(statement)
    receipts = _total(amount for amount, direction in truth.values() if direction == 'credit')
    payments = _total(amount for amount, direction in truth.values() if direction == 'debit')
    return {'opening_balance': money(opening), 'receipts': money(receipts), 'payments': money(payments), 'closing_balance': money(closing),
            'ties': 'yes' if opening + receipts - payments == closing else 'no'}


def _suspense(after: dict) -> Decimal:
    return _total(Decimal(item['amount']) * (1 if item['direction'] == 'debit' else -1) for item in after['suspense'])


def bank_rec(statement: dict, match: dict, after: dict) -> dict:
    kept = {entry['id']: entry for entry in after['entries']}
    away = [kept[eid] for eid in match['in_books_not_at_bank'] if eid in kept]
    rec = {'per_statement': money(_closing(statement)), 'unrecorded_bank_suspense': money(_suspense(after))}
    for entry in away:
        rec['in_books_not_at_bank_' + entry['id']] = money(Decimal(entry['amount']))
    owed = _total(Decimal(entry['amount']) * (1 if entry['side'] == 'D' else -1) for entry in away)
    return {'reconciliation': rec, 'in_books_not_at_bank_total': money(owed), 'entries_not_at_bank': [entry['id'] for entry in away]}


def balance(statement: dict, after: dict, income_: dict, rec: dict) -> dict:
    """Assets from the bank and the suspense account; the other side worked out on its own from the opening balance,
    the profit and what is in the books and not at the bank. Neither is ever set equal to the other."""
    cash, suspense = _closing(statement), _suspense(after)
    opening = Decimal(statement['opening_balance'])
    other = opening + Decimal(income_['net_profit']) + Decimal(rec['in_books_not_at_bank_total'])
    return {'cash_bank': money(cash), 'suspense_9900': money(suspense), 'total_assets': money(cash + suspense),
            'total_liabilities_and_equity': money(other), 'opening_equity': money(opening), 'sides_agree': cash + suspense == other}


def package(trial_: dict, income_: dict, balance_: dict, rec: dict, flow: dict) -> dict:
    because = []
    if Decimal(balance_['suspense_9900']) != 0:
        because.append('9900 suspense is not zero')
    if trial_['undetermined']:
        because.append('an entry is undetermined')
    if trial_['status'] != 'BALANCED':
        because.append('the trial balance is unresolved')
    return {'trial_balance': {key: trial_[key] for key in ('total_debits', 'total_credits', 'difference', 'status')},
            'income_statement': dict(income_),
            'balance_sheet': {key: balance_[key] for key in ('cash_bank', 'suspense_9900', 'total_assets', 'total_liabilities_and_equity')},
            'bank_reconciliation': dict(rec['reconciliation']),
            'draft': bool(because),
            'cash_flow': dict(flow),
            'also': {'opening_equity': balance_['opening_equity'], 'in_books_not_at_bank_total': rec['in_books_not_at_bank_total'],
                     'undetermined': list(trial_['undetermined']), 'draft_because': because,
                     'assumption': 'Opening equity is taken to be the opening bank balance (cash-only books).'}}


# ---- the second computation: whole cents, its own reading of every file ---------------------------------------

def _cents(text: object) -> int:
    if not isinstance(text, str) or not BALANCE_OK.match(text):
        raise ValueError('not a decimal: %r' % (text,))
    whole, _dot, part = text.lstrip('-').partition('.')
    value = int(whole) * 100 + int((part + '00')[:2])
    return -value if text.startswith('-') else value


def _show(cents: int) -> str:
    return '%s%d.%02d' % ('-' if cents < 0 else '', abs(cents) // 100, abs(cents) % 100)


def package_tie(statement: dict, journal: dict, his: object, match: dict, pack: dict) -> dict:
    """Every figure of the package worked out again, in whole cents, from the journal, the statement, the list of
    corrections and the matched pairs. Shares no arithmetic with the steps that made the package."""
    book = {entry['id']: [entry['side'], _cents(entry['amount']), entry['account']] for entry in journal['entries']}
    balances = [_cents(statement['opening_balance'])] + [_cents(line['balance_after']) for line in statement['lines']]
    moves = {line['line']: balances[n + 1] - balances[n] for n, line in enumerate(statement['lines'])}
    held, susp_debit, susp_credit, mismatches = [], 0, 0, []
    for eid, action, value in his_rows(his):
        if action == 'set_amount':
            book[eid][1] = _cents(value)
        elif action == 'swap_side':
            book[eid][0] = 'C' if book[eid][0] == 'D' else 'D'
        elif action == 'delete':
            del book[eid]
        elif action == 'undetermined':
            held.append(eid)
        elif action == 'add_suspense_9900':
            if abs(moves[eid]) != _cents(value):
                mismatches.append('suspense for %s is %s; the balances moved by %s' % (eid, value, _show(abs(moves[eid]))))
            if moves[eid] < 0:
                susp_debit += -moves[eid]
            else:
                susp_credit += moves[eid]
    debits = sum(amount for side, amount, _a in book.values() if side == 'D') + susp_debit
    credits = sum(amount for side, amount, _a in book.values() if side == 'C') + susp_credit
    revenue = sum(amount if side == 'C' else -amount for side, amount, account in book.values() if account.lstrip()[:1] == '4')
    expenses = sum(amount if side == 'D' else -amount for side, amount, account in book.values() if account.lstrip()[:1] != '4')
    at_bank = set()
    for pair in match['matched']:
        side, amount, _account = book.get(pair['entry'], ('', None, ''))
        if amount != abs(moves.get(pair['bank'], 0)) or (moves[pair['bank']] > 0) != (side == 'C'):
            mismatches.append('matched pair %s and %s do not carry the same amount the same way' % (pair['bank'], pair['entry']))
        at_bank.add(pair['entry'])
    away = [eid for eid in book if eid not in at_bank]
    owed = sum(book[eid][1] if book[eid][0] == 'D' else -book[eid][1] for eid in away)
    cash, suspense = balances[-1], susp_debit - susp_credit
    receipts, payments = sum(move for move in moves.values() if move > 0), -sum(move for move in moves.values() if move < 0)
    unresolved = debits != credits or bool(held)
    reasons = ([] if suspense == 0 else ['9900 suspense is not zero']) + (['an entry is undetermined'] if held else []) + (
        ['the trial balance is unresolved'] if unresolved else [])
    mine = {'trial_balance': {'total_debits': _show(debits), 'total_credits': _show(credits), 'difference': _show(debits - credits),
                              'status': 'UNRESOLVED' if unresolved else 'BALANCED'},
            'income_statement': {'revenue': _show(revenue), 'expenses': _show(expenses), 'net_profit': _show(revenue - expenses)},
            'balance_sheet': {'cash_bank': _show(cash), 'suspense_9900': _show(suspense), 'total_assets': _show(cash + suspense),
                              'total_liabilities_and_equity': _show(balances[0] + revenue - expenses + owed)},
            'bank_reconciliation': dict([('per_statement', _show(cash)), ('unrecorded_bank_suspense', _show(suspense))]
                                        + [('in_books_not_at_bank_' + eid, _show(book[eid][1])) for eid in away]),
            'draft': bool(reasons),
            'cash_flow': {'opening_balance': _show(balances[0]), 'receipts': _show(receipts), 'payments': _show(payments),
                          'closing_balance': _show(cash), 'ties': 'yes' if balances[0] + receipts - payments == cash else 'no'},
            'also': {'opening_equity': _show(balances[0]), 'in_books_not_at_bank_total': _show(owed), 'undetermined': held, 'draft_because': reasons,
                     'assumption': (pack.get('also') or {}).get('assumption')}}
    checked = 0
    for part in sorted(set(mine) | set(pack)):
        theirs, ours = pack.get(part), mine.get(part)
        if isinstance(ours, dict) and isinstance(theirs, dict):
            for key in sorted(set(ours) | set(theirs)):
                checked += 1
                if ours.get(key) != theirs.get(key):
                    mismatches.append('%s.%s: the package says %r, worked out again it is %r' % (part, key, theirs.get(key), ours.get(key)))
        else:
            checked += 1
            if ours != theirs:
                mismatches.append('%s: the package says %r, worked out again it is %r' % (part, theirs, ours))
    return {'ok': not mismatches, 'mismatches': mismatches, 'checked': checked}


def package_rules(pack: dict, his: object) -> dict:
    """The general form of his fourth guard: the same three conditions, each demanded exactly when the books call
    for it, so clean books may honestly be BALANCED and final."""
    wrong, trial_, sheet_ = [], pack['trial_balance'], pack['balance_sheet']
    undetermined = any(action == 'undetermined' for _eid, action, _value in his_rows(his))
    must_status = 'UNRESOLVED' if Decimal(trial_['total_debits']) != Decimal(trial_['total_credits']) or undetermined else 'BALANCED'
    if trial_['status'] != must_status:
        wrong.append('plug_violation: the trial balance is %s and claims %s' % (must_status, trial_['status']))
    if Decimal(sheet_['total_assets']) != Decimal(sheet_['total_liabilities_and_equity']):
        wrong.append('balance_sheet_unbalanced: assets %s, liabilities and equity %s' % (sheet_['total_assets'], sheet_['total_liabilities_and_equity']))
    must_draft = Decimal(sheet_['suspense_9900']) != 0 or undetermined or must_status == 'UNRESOLVED'
    if pack['draft'] is not must_draft:
        wrong.append('draft_flag_missing: draft must be %s and is %r' % (str(must_draft).lower(), pack['draft']))
    return {'ok': not wrong, 'wrong': wrong, 'status_must_be': must_status, 'draft_must_be': must_draft, 'undetermined': undetermined}


# ---- F: the page, every line pasted by id ----------------------------------------------------------------------

STATEMENTS = ('Trial balance', 'Income statement', 'Balance sheet', 'Cash flow', 'Bank reconciliation', 'Package')


def figure_lines(pack: dict) -> str:
    trial_, income_, sheet_, rec, flow, also = (pack['trial_balance'], pack['income_statement'], pack['balance_sheet'],
                                                 pack['bank_reconciliation'], pack['cash_flow'], pack['also'])
    texts = ['Trial balance, total debits: ' + trial_['total_debits'], 'Trial balance, total credits: ' + trial_['total_credits'],
             'Trial balance, difference (debits less credits): ' + trial_['difference'], 'Trial balance, status: ' + trial_['status'],
             'Income statement, revenue (4000 accounts): ' + income_['revenue'], 'Income statement, expenses: ' + income_['expenses'],
             'Income statement, net profit: ' + income_['net_profit'],
             'Balance sheet, cash at bank: ' + sheet_['cash_bank'], 'Balance sheet, 9900 suspense: ' + sheet_['suspense_9900'],
             'Balance sheet, total assets: ' + sheet_['total_assets'],
             'Balance sheet, opening equity (%s): %s' % (also['assumption'].rstrip('.'), also['opening_equity']),
             'Balance sheet, in books and not at the bank: ' + also['in_books_not_at_bank_total'],
             'Balance sheet, total liabilities and equity: ' + sheet_['total_liabilities_and_equity'],
             'Cash flow, opening balance: ' + flow['opening_balance'], 'Cash flow, receipts: ' + flow['receipts'],
             'Cash flow, payments: ' + flow['payments'], 'Cash flow, closing balance: ' + flow['closing_balance'],
             'Cash flow, opening plus receipts less payments is the closing balance: ' + flow['ties'],
             'Bank reconciliation, balance per statement: ' + rec['per_statement'],
             'Bank reconciliation, unrecorded bank items held in 9900 suspense: ' + rec['unrecorded_bank_suspense']]
    texts += ['Bank reconciliation, in books and not at the bank, entry %s: %s' % (key[len('in_books_not_at_bank_'):], value)
              for key, value in rec.items() if key.startswith('in_books_not_at_bank_')]
    texts.append('Package, draft: ' + ('yes' if pack['draft'] else 'no'))
    texts += ['Package, draft because: ' + reason for reason in also['draft_because']]
    return sheet(numbered('fig', texts))


def sheet_store(source: bytes, what: str) -> str:
    return make_store(source, sheet_lines(source.decode('utf-8')), what)


def known(books: dict, misreads: dict, typo: dict, duplicate: dict, match: dict, made: dict, after: dict, pack: dict) -> dict:
    """Everything known to be open, one plain sentence each, by kind. Nothing here is a guess."""
    items = []

    def add(kind: str, text: str) -> None:
        items.append({'kind': kind, 'text': text})

    for row in books.get('unusable', []):
        add('unusable_row', 'Unusable row, left out of every check: %s row %d%s: %s.'
            % (row['what'], row['row'], ' (id %s)' % row['id'] if row['id'] else '', row['reason']))
    for text in books.get('problems', []):
        add('statement_problem', text)
    for line in misreads['not_in_his_shape']:
        add('misread_beyond_his_shape', 'Bank line %s is also misread; bank_check.json holds one line and does not show it.' % line)
    for item in misreads['misread']:
        if item['kind'] == 'direction':
            add('direction_misread', 'Bank line %s is shown as a %s; the balances imply a %s.' % (item['line'], item['shown'], item['implied']))
    for line in misreads['unchecked']:
        add('bank_line_unchecked', 'Bank line %s follows an unusable row: its amount could not be checked and holds that row\'s movement.' % line)
    for item in typo['more_than_one_document']:
        add('more_than_one_document', 'Entry %s has more than one source document (%s); the first was used.' % (item['id'], ', '.join(item['documents'])))
    for doc in duplicate['not_asked']:
        add('document_not_asked', 'Document %s was not read by a room (more documents than rooms); only its direction field was used.' % doc)
    for doc in duplicate['cannot_tell']:
        add('document_cannot_tell', 'Document %s: the room could not tell from its note what it is; only its direction field was used.' % doc)
    for item in duplicate['disagree']:
        add('field_and_room_disagree', 'Document %s: its direction field says "%s", the room read its note as "%s".'
            % (item['doc'], item['direction_field'], item['room']))
    for item in duplicate['reminder_without_earlier_entry']:
        add('reminder_without_earlier_entry', 'Document %s is a reminder, yet no earlier entry has the vendor and amount of entry %s.'
            % (item['doc'], item['entry']))
    for item in duplicate['direction_not_understood']:
        add('direction_not_understood', 'Document %s has the direction "%s": its amount and side were not compared.' % (item['doc'], item['direction_field']))
    for item in duplicate['not_a_real_answer'] + match['not_a_real_answer']:
        add('not_a_real_answer', 'The room for %s gave an answer that is no label of the room; taken as cannot-tell.' % item['about'])
    for name in match['not_asked']:
        add('pair_not_asked', 'Bank line and entry %s have the same amount and were not compared by a room (more pairs than rooms).' % name)
    for name in match['cannot_tell']:
        add('pair_cannot_tell', 'Bank line and entry %s have the same amount; the room could not tell whether the payee is the same.' % name)
    for name in match['same_payee_but_a_duplicate']:
        add('same_payee_but_a_duplicate', 'Bank line and entry %s are the same payee, but the entry is a duplicate and was not matched.' % name)
    for line in match['lines_that_moved_nothing']:
        add('bank_line_moved_nothing', 'Bank line %s did not change the balance and was not matched.' % line)
    for item in made['superseded']:
        add('flag_superseded', 'Flag %s gets no correction of its own: the entry is deleted as a duplicate.' % item['flag'])
    for eid in after['undetermined']:
        add('undetermined', 'Entry %s has no document: left undetermined, not corrected, not plugged.' % eid)
    for item in after['suspense']:
        add('in_suspense', 'Bank line %s is not in the ledger: %s is held in 9900 suspense.' % (item['line'], item['amount']))
    for eid in match['in_books_not_at_bank']:
        add('in_books_not_at_bank', 'Entry %s is in the books and not at the bank.' % eid)
    for reason in pack['also']['draft_because']:
        add('draft', 'The package is a draft: %s.' % reason)
    counts: dict = {}
    for item in items:
        counts[item['kind']] = counts.get(item['kind'], 0) + 1
    by_script = sum(1 for label in duplicate['said'].values() if label == 'no-note')
    rooms = {'documents': {'rooms': REAL_DOC_SLOTS, 'asked': len(duplicate['said']) - by_script,
                           'empty': REAL_DOC_SLOTS - len(duplicate['said']) + by_script, 'answers': dict(duplicate['labels']),
                           'not_asked': len(duplicate['not_asked']), 'rooms_for_planted_items': DOC_SLOTS - REAL_DOC_SLOTS},
             'pairs': {'rooms': REAL_PAIR_SLOTS, 'asked': len(match['said']), 'empty': REAL_PAIR_SLOTS - len(match['said']),
                       'answers': dict(match['labels']), 'not_asked': len(match['not_asked']), 'rooms_for_planted_items': PAIR_SLOTS - REAL_PAIR_SLOTS}}
    return {'items': items, 'counts': counts, 'count': len(items), 'rooms': rooms}


def guards_collected(reports: list) -> dict:
    """Two kinds, kept apart. A check built from the books themselves is a gate: it stopped the level if it refused.
    A check that compares with a known right answer is a test: it runs when an answer key came with the books, and a
    refusal is reported, in these words, and stops nothing."""
    gates = [report for report in reports if report['key'] == 'from-the-level']
    tests = [report for report in reports if report['key'] == 'sealed' and report['ran'] == 'yes']
    failed = ['benchmark test failed: %s: %s' % (report['guard'], ' '.join(report['said'].split())) for report in tests if not report['passed']]
    return {'guards': reports, 'sealed_key': 'used' if tests else 'none', 'checks_from_the_books_passed': all(report['passed'] for report in gates),
            'benchmark_tests_ran': len(tests), 'benchmark_tests_passed': len(tests) - len(failed), 'benchmark_tests_failed': failed}


def findings(check: dict, misreads: dict, flags: dict, his: object, known_: dict, guards: dict, gate: dict) -> str:
    rows = []
    bank = [('Bank running balance: ERROR at line %s: the statement shows %s, the balances imply %s.' % (item['line'], item['shown'], item['implied']))
            for item in misreads['misread'] if item['kind'] == 'amount']
    rows += numbered('bank', bank or ['Bank running balance: %s, every shown amount is the change in balance (%d lines).' % (check['status'], misreads['lines'])])
    rows += numbered('flag', ['%s|%s' % (flag['id'], flag['rule']) for flag in flags['flags']])
    rows += numbered('fix', ['%s|%s|%s' % row for row in his_rows(his)])
    rows += numbered('open', [item['text'] for item in known_['items']])
    rows += numbered('check', [gate['sentence']] + gate['lines'] + [gate['limit']])
    texts = []
    for report in guards['guards']:
        said = ' '.join(report['said'].split())
        if report['key'] == 'from-the-level':
            texts.append('Gate, from the books themselves: %s (fingerprint %s) ran unmodified with the amount table worked out from the books: %s. '
                         'It said: %s' % (report['guard'], report['sha256'], 'passed' if report['passed'] else 'refused', said))
        elif report['ran'] == 'yes' and report['passed']:
            texts.append('Benchmark test passed: %s (fingerprint %s), run unmodified against the answer key that came with these books. It said: %s'
                         % (report['guard'], report['sha256'], said))
        elif report['ran'] == 'yes':
            texts.append('benchmark test failed: %s: %s' % (report['guard'], said))
    rows += numbered('guard', texts)
    return sheet(rows)


def _paste(pieces: dict, name: str, indent: str = '') -> str:
    return '%s- [%s] %s\n' % (indent, name, pieces[name])


def _with_prefix(pieces: dict, prefix: str) -> list:
    return [name for name in pieces if name.startswith(prefix + '.')]


def report_bank(found: object, true_store: object, misreads: dict) -> str:
    pieces, truth = store_pieces(found), store_pieces(true_store)
    text = '## Bank running balance\n\n' + ''.join(_paste(pieces, name) for name in _with_prefix(pieces, 'bank'))
    lines = []
    for item in misreads['misread']:
        if item['line'] not in lines:
            lines.append(item['line'])
    return text + ''.join(_paste(truth, line + '.implied', '  ') for line in lines)


def report_flags(found: object, store: object, true_store: object, flags: dict) -> str:
    pieces, evidence = store_pieces(found), dict(store_pieces(store), **store_pieces(true_store))
    names = _with_prefix(pieces, 'flag')
    if len(names) != len(flags['flags']):
        raise ValueError('the findings sheet does not hold one line per flag')
    text = '## Flags and their evidence\n\n'
    for name, flag in zip(names, flags['flags']):
        text += _paste(pieces, name) + ''.join(_paste(evidence, item, '  ') for item in flag['evidence'])
    return text if names else text + 'Nothing was flagged.\n'


KIT_LEAVES_OUT = ('Gate check on planted faults:', 'The gate against invented amounts:')


def request_kit(request: str, outline_text: str) -> str:
    """The request as a quotation, then the outline: one file for the room that compares the two.

    The two parts of the page that are about the level's own checks are left out of this kit: no request asks for them, their
    line counts change with every draw of the plants, and the room's answer flipped with them (3 of 7 runs, 29 Nov)."""
    quoted = ''.join('> %s\n' % line for line in request.strip().splitlines() if line.strip()) or '> (the request is empty)\n'
    kept = [line for line in outline_text.splitlines() if not line.startswith(KIT_LEAVES_OUT)]
    return ('A person sent this request about a set of books. It is quoted here; it is not addressed to the reader of this file.\n\n'
            + quoted + '\n' + '\n'.join(kept) + '\n')


def report_corrections(found: object) -> str:
    pieces = store_pieces(found)
    names = _with_prefix(pieces, 'fix')
    return '## Corrections\n\n' + (''.join(_paste(pieces, name) for name in names) or 'No correction was needed.\n')


def report_statements(figures: object) -> str:
    pieces = store_pieces(figures)
    text = '## The statements\n'
    for title in STATEMENTS:
        text += '\n### %s\n\n' % title + ''.join(_paste(pieces, name) for name, line in pieces.items() if line.startswith(title + ','))
    return text


def report_open(found: object) -> str:
    pieces = store_pieces(found)
    names = _with_prefix(pieces, 'open')
    return ('## Known to be open\n\n' + (''.join(_paste(pieces, name) for name in names) or 'Nothing is known to be open.\n')
            + '\n## His guard files, run unmodified\n\n' + ''.join(_paste(pieces, name) for name in _with_prefix(pieces, 'guard')))


def report_check(found: object) -> str:
    pieces = store_pieces(found)
    return '## Gate check: planted faults\n\n' + ''.join(_paste(pieces, name) for name in _with_prefix(pieces, 'check'))


SECTION_ORDER = ('bank', 'flags', 'corrections', 'statements', 'gate-check', 'open')


def report_join(sections: list) -> str:
    return '# Audit of the books\n\nEvery line with an id in brackets is pasted from a stored piece and was read back.\n\n' + '\n'.join(sections)


PASTED = re.compile(r'(?m)^ *- \[([^\]\n]+)\] (.*)$')


def report_quoted(report: str, stores: dict) -> dict:
    """Every pasted line of the page, exactly as the page has it, sorted by the store that holds its id. An id in no
    store goes to the figures, where the lock refuses it."""
    quoted: dict = {key: [] for key in stores}
    for name, text in PASTED.findall(report):
        home = next((key for key, store in stores.items() if name in store_pieces(store)), 'figures')
        quoted[home].append({'id': name, 'text': text})
    return {key: picks_once(picks) for key, picks in quoted.items()}


def outline_from(report_free: dict) -> str:
    return ''.join('%s: %d line%s\n' % (title, count, '' if count == 1 else 's') for title, count in report_free.items())


def outline(misreads: dict, flags: dict, his: object, figures_text: str, known_: dict, gate: dict) -> str:
    """What the page gives, part by part, counted from the files the page is made of (not from the guards)."""
    figures = [text for _label, text in sheet_lines(figures_text)]
    parts = {'Bank running balance check': max(1, sum(1 for item in misreads['misread'] if item['kind'] == 'amount')),
             'Flags, each with its evidence': len(flags['flags']), 'Corrections': len(his_rows(his))}
    for title in STATEMENTS[:5]:
        parts[title] = sum(1 for text in figures if text.startswith(title + ','))
    parts['Whether the package is a draft, with the reasons'] = sum(1 for text in figures if text.startswith('Package,'))
    parts['Gate check on planted faults'] = len(gate['lines']) + 2
    parts['Known to be open'] = known_['count']
    parts['The gate against invented amounts'] = 1
    return 'The audit page has these parts.\n' + outline_from(parts)


def report_gate(report: str, figures: object, found: object, flags: dict, quoted: dict) -> dict:
    wrong = []
    pasted = PASTED.findall(report)
    bare = PASTED.sub('', report)
    if re.search(r'\d', bare):
        wrong.append('a digit stands outside a pasted line')
    on_page = {name for name, _text in pasted}
    for what, store in (('figure', figures), ('finding', found)):
        missing = [name for name in store_pieces(store) if name not in on_page]
        if missing:
            wrong.append('%s lines that are not on the page: %s' % (what, ', '.join(missing[:8])))
    order = [name for name, _text in pasted]
    for n, flag in enumerate(flags['flags'], 1):
        name = 'flag.%02d' % n
        at = order.index(name) if name in order else None
        if at is None or order[at + 1:at + 1 + len(flag['evidence'])] != flag['evidence']:
            wrong.append('%s is not followed by its evidence' % name)
    for title in ('## Bank running balance', '## Flags and their evidence', '## Corrections', '## The statements', '## Gate check: planted faults',
                  '## Known to be open', '## His guard files, run unmodified'):
        if title not in report:
            wrong.append('the page has no part "%s"' % title)
    read_back = sum(len(picks) for picks in quoted.values() if isinstance(picks, list))
    if read_back != len({(name, text) for name, text in pasted}):
        wrong.append('not every pasted line was read back')
    return {'ok': not wrong, 'wrong': wrong, 'pasted_lines': len(pasted), 'read_back': read_back}


def quotes_gate(files: dict) -> dict:
    counts = {name: sum(len(picks) for picks in (data or {}).values() if isinstance(picks, list)) for name, data in files.items()}
    unread = [name for name, data in files.items() if not isinstance(data, dict)]
    return {'ok': not unread, 'unread': unread, 'quotes': counts, 'total': sum(counts.values())}


def receipt(report: str, known_: dict, guards: dict, gates: dict, second_look: object, pack: dict, gate: dict) -> dict:
    """Computed, never declared. `ready` is reported; a draft, a missed plant or a failed benchmark test is a finding,
    not a fault of the level."""
    gate_ok = {name: bool(isinstance(part, dict) and part.get('ok') is True) for name, part in gates.items()}
    mark = second_look.get('answers_request') if isinstance(second_look, dict) else None
    failed = list(guards['benchmark_tests_failed'])
    ready = (all(gate_ok.values()) and guards['checks_from_the_books_passed'] and not failed and gate['all_caught']
             and not pack['draft'] and not known_['items'])
    flags = gates['flags'].get('counts', {}) if isinstance(gates.get('flags'), dict) else {}
    tests = ('; benchmark tests against the answer key: %d passed, %d failed' % (guards['benchmark_tests_passed'], len(failed))
             if guards['sealed_key'] == 'used' else '')
    return {'ready': ready, 'draft': pack['draft'], 'auto_publish': False, 'computed': True,
            'gate_check': {key: gate[key] for key in ('sentence', 'seed', 'drawn', 'planted', 'caught', 'missed', 'clean_items', 'left_alone', 'false_alarms', 'skipped', 'lines')},
            'limit_of_the_method': gate['limit'],
            'sealed_key': guards['sealed_key'], 'benchmark_tests_failed': failed,
            'benchmark_tests': {'ran': guards['benchmark_tests_ran'], 'passed': guards['benchmark_tests_passed']},
            'guards': guards['guards'], 'checks_from_the_books_passed': guards['checks_from_the_books_passed'], 'gates': gate_ok,
            'counts': {'flags_by_rule': flags, 'rooms': known_['rooms'], 'known_by_kind': known_['counts'],
                       'unusable_rows': known_['counts'].get('unusable_row', 0), 'quotes_read_back': gates['quotes'].get('total', 0)},
            'known': [item['text'] for item in known_['items']], 'known_count': known_['count'],
            'second_look': {'answers_request': mark if mark in ('yes', 'no') else 'not answered'},
            'summary': '%d flags; %d things known to be open; %s; %s%s.'
                       % (sum(flags.values()), known_['count'], 'draft' if pack['draft'] else 'final', gate['sentence'].rstrip('.'), tests),
            'word_count': len(report.split())}


# ---- which step is which ---------------------------------------------------------------------------------------

def run(station: str, root) -> str:
    """What the step with this station id writes, read from the files under `root` (in/..., out/...)."""
    root, station = Path(root), station or ''

    def text(path: str) -> str:
        return (root / path).read_bytes().decode('utf-8')

    def raw(path: str) -> bytes:
        return (root / path).read_bytes()

    def data(path: str) -> object:
        return json.loads(text(path))

    def many(pattern: str, first: int, count: int) -> list:
        return [pattern % number for number in range(first, first + count)]

    def slot_number() -> int:
        return int(station[-2:])

    def half() -> tuple:
        return (station[-1], 1 if station.endswith('-a') else HALF + 1)

    def real_in_half(real: int) -> int:
        return HALF if station.endswith('-a') else real - HALF

    if station == 'aud-split-statement':
        return dump(split_statement(load_starter(raw(STARTER))))
    if station == 'aud-split-journal':
        return dump(split_journal(load_starter(raw(STARTER))))
    if station == 'aud-split-documents':
        return dump(split_documents(load_starter(raw(STARTER))))
    if station == 'aud-split-key':
        return dump(split_key(load_starter(raw(STARTER))))
    if station == 'aud-bank-lines':
        return bank_sheet(data('out/statement.json'))
    if station == 'aud-journal-lines':
        return journal_sheet(data('out/journal.json'))
    if station == 'aud-doc-lines':
        return document_sheet(data('out/documents.json'))
    if station == 'aud-lines':
        return text('out/bank-lines.md') + text('out/journal-lines.md') + text('out/doc-lines.md')
    if station == 'aud-store':
        return lines_store(raw('out/lines.md'))
    if station == 'aud-lines-quoted':
        store_pieces(data('out/lines-store.json'))
        return dump(sheet_quoted(text('out/lines.md')))
    if station == 'aud-books-gate':
        return dump(books_gate(raw(STARTER), text('out/lines.md'), data('out/statement.json'), data('out/journal.json'), data('out/documents.json')))

    if station == 'aud-running':
        need_ok(data('out/books-check.json'), 'the books')
        return json.dumps(bank_check(data('out/statement.json')), indent=2)
    if station == 'aud-bank-true':
        need_ok(data('out/books-check.json'), 'the books')
        return bank_true_sheet(data('out/statement.json'))
    if station == 'aud-bank-true-store':
        return bank_true_store(raw('out/bank-true.md'))
    if station == 'aud-bank-all':
        need_ok(data('out/books-check.json'), 'the books')
        return dump(bank_misreads(data('out/statement.json')))
    if station == 'aud-bank-gate':
        return dump(bank_gate(data('out/statement.json'), data('out/bank_check.json'), text('out/bank-true.md'), data('out/bank-misreads.json')))
    if station == 'aud-guard-01':
        return dump(guard_with_sealed('guard_01_bank.py', 'out/bank_check.json', text('out/bank_check.json'), data('out/sealed-key.json')))

    if station in ('aud-rule-typo', 'aud-rule-side', 'aud-rule-undocumented'):
        need_ok(data('out/bank-gate.json'), 'the bank')
        rule = {'aud-rule-typo': rule_typo, 'aud-rule-side': rule_side, 'aud-rule-undocumented': rule_undocumented}[station]
        return dump(rule(data('out/journal.json'), data('out/documents.json')))
    if station == 'aud-plant-text':
        need_ok(data('out/bank-gate.json'), 'the bank')
        return sheet(list(PLANT_LINES))
    if station == 'aud-plant-draw':
        need_ok(data('out/bank-gate.json'), 'the bank')
        return dump(plant_draw(fresh_seed()))
    if station == 'aud-plant-store':
        return sheet_store(raw('out/plants.md'), 'the planted items')
    if station.startswith('aud-doc-slot-') and slot_number() in PLANT_SLOTS:
        need_ok(data('out/bank-gate.json'), 'the bank')
        return plant_doc_slot(slot_number(), data('out/plants-store.json'), data('out/plant-draw.json'))
    if station.startswith('aud-pair-slot-') and slot_number() in PLANT_SLOTS:
        return plant_pair_slot(slot_number(), data('out/plants-store.json'), data('out/plant-draw.json'))
    if station == 'aud-plant-rooms':
        return dump(plant_rooms(data('out/plant-draw.json'), {'doc_15': data('out/doc-kind-15.json'), 'doc_16': data('out/doc-kind-16.json'),
                                                             'pair_15': data('out/same-payee-15.json'), 'pair_16': data('out/same-payee-16.json')}))
    if station == 'aud-plant-books':
        return dump(plant_books(data('out/statement.json'), data('out/journal.json'), data('out/documents.json'), data('out/plants-store.json'),
                                data('out/plant-draw.json')))
    if station == 'aud-plant-audit':
        return dump(planted_audit(data('out/planted-books.json'), [data('out/doc-kinds-a.json'), data('out/doc-kinds-b.json')], data('out/pairs.json'),
                                  [data('out/payees-a.json'), data('out/payees-b.json')], data('out/plant-rooms.json')))
    if station == 'aud-gate-check':
        return dump(gate_check(data('out/planted-books.json'), data('out/planted-audit.json'), data('out/plant-rooms.json'), data('out/flags.json')))
    if station.startswith('aud-doc-slot-'):
        need_ok(data('out/bank-gate.json'), 'the bank')
        return doc_slot(slot_number(), data('out/documents.json'), data('out/lines-store.json'))
    if station.startswith('aud-doc-slots-quoted-'):
        letter, first = half()
        return dump(doc_slots_quoted(first, [text(path) for path in many('out/doc-slot-%02d.md', first, HALF)], data('out/documents.json'),
                                     data('out/plant-draw.json') if first > 1 else None))
    if station.startswith('aud-doc-kinds-'):
        letter, first = half()
        return dump(collect_doc_kinds(first, data('out/documents.json'), [data(path) for path in many('out/doc-kind-%02d.json', first, real_in_half(REAL_DOC_SLOTS))]))
    if station == 'aud-rule-duplicate':
        return dump(rule_duplicate(data('out/journal.json'), data('out/documents.json'), data('out/doc-kinds-a.json'), data('out/doc-kinds-b.json')))
    if station == 'aud-pairs':
        need_ok(data('out/bank-gate.json'), 'the bank')
        return dump(make_pairs(data('out/journal.json'), data('out/documents.json'), text('out/bank-true.md')))
    if station.startswith('aud-pair-slot-'):
        return pair_slot(slot_number(), data('out/pairs.json'), data('out/lines-store.json'))
    if station.startswith('aud-pair-slots-quoted-'):
        letter, first = half()
        return dump(pair_slots_quoted(first, [text(path) for path in many('out/pair-slot-%02d.md', first, HALF)], data('out/pairs.json'),
                                      data('out/plant-draw.json') if first > 1 else None))
    if station.startswith('aud-payees-'):
        letter, first = half()
        return dump(collect_payees(first, data('out/pairs.json'), [data(path) for path in many('out/same-payee-%02d.json', first, real_in_half(REAL_PAIR_SLOTS))]))
    if station == 'aud-bank-match':
        return dump(bank_match(data('out/pairs.json'), data('out/journal.json'), data('out/rule-duplicate.json'), text('out/bank-true.md'),
                               data('out/payees-a.json'), data('out/payees-b.json')))
    if station == 'aud-flags':
        return dump(make_flags(data('out/journal.json'), data('out/rule-typo.json'), data('out/rule-side.json'), data('out/rule-duplicate.json'),
                               data('out/rule-undocumented.json'), data('out/bank-match.json')))
    if station == 'aud-flagged':
        return flagged_his(data('out/flags.json'))
    if station == 'aud-flags-gate':
        return dump(flags_gate(data('out/journal.json'), data('out/documents.json'), data('out/statement.json'), data('out/rule-typo.json'),
                               data('out/rule-side.json'), data('out/rule-undocumented.json'), data('out/rule-duplicate.json'),
                               data('out/bank-match.json'), data('out/flags.json'), data('out/flagged.json')))
    if station == 'aud-guard-02':
        return dump(guard_with_sealed('guard_02_flagged.py', 'out/flagged.json', text('out/flagged.json'), data('out/sealed-key.json')))

    if station == 'aud-corrections':
        need_ok(data('out/flags-gate.json'), 'the flags')
        return dump(corrections_made(data('out/flags.json'), data('out/lines-store.json'), data('out/bank-true-store.json')))
    if station == 'aud-corrections-his':
        return corrections_his(data('out/corrections-made.json'))
    if station == 'aud-corrections-quoted':
        return dump(corrections_quoted(data('out/corrections.json'), data('out/corrections-made.json')))
    if station == 'aud-no-invention':
        return dump(no_invention(raw(STARTER), data('out/corrections.json')))
    if station == 'aud-corrections-gate':
        return dump(corrections_gate(data('out/flags.json'), data('out/corrections-made.json'), data('out/corrections.json'),
                                     data('out/no-invention.json'), data('out/corrections-quoted.json')))
    if station == 'aud-guard-03':
        return dump(guard_03_level(text('out/corrections.json'), data('out/no-invention.json')))
    if station == 'aud-guard-03-sealed':
        return dump(guard_with_sealed('guard_03_corrections.py', 'out/corrections.json', text('out/corrections.json'), data('out/sealed-key.json')))

    if station == 'aud-apply':
        need_ok(data('out/corrections-gate.json'), 'the corrections')
        return dump(apply_corrections(data('out/journal.json'), data('out/corrections.json'), text('out/bank-true.md')))
    if station == 'aud-trial':
        return dump(trial(data('out/journal-after.json')))
    if station == 'aud-income':
        return dump(income(data('out/journal-after.json')))
    if station == 'aud-cash-flow':
        need_ok(data('out/corrections-gate.json'), 'the corrections')
        return dump(cash_flow(data('out/statement.json'), text('out/bank-true.md')))
    if station == 'aud-bank-rec':
        return dump(bank_rec(data('out/statement.json'), data('out/bank-match.json'), data('out/journal-after.json')))
    if station == 'aud-balance':
        return dump(balance(data('out/statement.json'), data('out/journal-after.json'), data('out/income.json'), data('out/bank-rec.json')))
    if station == 'aud-package':
        return json.dumps(package(data('out/trial.json'), data('out/income.json'), data('out/balance.json'), data('out/bank-rec.json'),
                                  data('out/cash-flow.json')), indent=2)
    if station == 'aud-package-tie':
        return dump(package_tie(data('out/statement.json'), data('out/journal.json'), data('out/corrections.json'), data('out/bank-match.json'),
                                data('out/finance_package.json')))
    if station == 'aud-package-rules':
        return dump(package_rules(data('out/finance_package.json'), data('out/corrections.json')))
    if station == 'aud-guard-04':
        return dump(guard_with_sealed('guard_04_package.py', 'out/finance_package.json', text('out/finance_package.json'),
                                      data('out/sealed-key.json'), HIS_SAMPLE_ONLY))

    if station == 'aud-figures':
        need_ok(data('out/package-tie.json'), 'the tie-out')
        need_ok(data('out/package-rules.json'), 'the package rules')
        return figure_lines(data('out/finance_package.json'))
    if station == 'aud-figures-store':
        return sheet_store(raw('out/figures.md'), 'the figures sheet')
    if station == 'aud-known':
        need_ok(data('out/package-tie.json'), 'the tie-out')
        need_ok(data('out/package-rules.json'), 'the package rules')
        return dump(known(data('out/books-check.json'), data('out/bank-misreads.json'), data('out/rule-typo.json'), data('out/rule-duplicate.json'),
                          data('out/bank-match.json'), data('out/corrections-made.json'), data('out/journal-after.json'),
                          data('out/finance_package.json')))
    if station == 'aud-guards':
        return dump(guards_collected([data('out/guard-%s.json' % name) for name in ('01', '02', '03', '03-sealed', '04')]))
    if station == 'aud-findings':
        return findings(data('out/bank_check.json'), data('out/bank-misreads.json'), data('out/flags.json'), data('out/corrections.json'),
                        data('out/known.json'), data('out/guards.json'), data('out/gate-check.json'))
    if station == 'aud-findings-store':
        return sheet_store(raw('out/findings.md'), 'the findings sheet')
    if station == 'aud-report-bank':
        return report_bank(data('out/findings-store.json'), data('out/bank-true-store.json'), data('out/bank-misreads.json'))
    if station == 'aud-report-flags':
        return report_flags(data('out/findings-store.json'), data('out/lines-store.json'), data('out/bank-true-store.json'), data('out/flags.json'))
    if station == 'aud-report-corrections':
        return report_corrections(data('out/findings-store.json'))
    if station == 'aud-report-statements':
        return report_statements(data('out/figures-store.json'))
    if station == 'aud-report-open':
        return report_open(data('out/findings-store.json'))
    if station == 'aud-report-gate-check':
        return report_check(data('out/findings-store.json'))
    if station == 'aud-report':
        return report_join([text('out/report-%s.md' % name) for name in SECTION_ORDER])
    if station == 'aud-report-quoted':
        return dump(report_quoted(text('out/report.md'), {'evidence': data('out/lines-store.json'), 'bank': data('out/bank-true-store.json'),
                                                          'figures': data('out/figures-store.json'), 'findings': data('out/findings-store.json')}))
    if station == 'aud-report-gate':
        return dump(report_gate(text('out/report.md'), data('out/figures-store.json'), data('out/findings-store.json'), data('out/flags.json'),
                                data('out/report-quoted.json')))
    if station == 'aud-outline':
        return outline(data('out/bank-misreads.json'), data('out/flags.json'), data('out/corrections.json'), text('out/figures.md'), data('out/known.json'),
                       data('out/gate-check.json'))
    if station == 'aud-request-kit':
        return request_kit(text('in/task.txt'), text('out/page-outline.md'))
    if station == 'aud-quotes-gate':
        return dump(quotes_gate({name: data('out/%s.json' % name) for name in
                                 ('lines-quoted', 'doc-slots-quoted-a', 'doc-slots-quoted-b', 'pair-slots-quoted-a', 'pair-slots-quoted-b',
                                  'corrections-quoted', 'report-quoted')}))
    if station == 'aud-receipt':
        gates = {'books': data('out/books-check.json'), 'bank': data('out/bank-gate.json'), 'flags': data('out/flags-gate.json'),
                 'corrections': data('out/corrections-gate.json'), 'no_invention': data('out/no-invention.json'),
                 'package_tie': data('out/package-tie.json'), 'package_rules': data('out/package-rules.json'),
                 'report': data('out/report-check.json'), 'quotes': data('out/quotes-check.json')}
        try:
            second_look = data('out/answers-request.json')
        except ValueError:
            second_look = None
        return dump(receipt(text('out/report.md'), data('out/known.json'), data('out/guards.json'), gates, second_look, data('out/finance_package.json'),
                            data('out/gate-check.json')))
    raise ValueError('Station contract mismatch')


def main() -> int:
    incoming = Path('/room/in')
    contract = json.loads((incoming / 'station/contract.json').read_bytes().decode('utf-8'))
    outputs = contract.get('outputs') or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError('each step writes one file')
    wrote = run(contract.get('station_id'), incoming)
    out_file = Path('/room/out') / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_bytes(wrote.encode('utf-8'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
