"""Offline deterministic steps of the Tax Prep (Schedule C sorting) level. One file, all its script rooms; no model.

Converted 2026-11-29 from openaccountant/skills, shared/tax-prep (MIT; see CREDITS.md). That skill has no script: it
describes a spreadsheet with a column "Schedule C Line" and a pivot table. Everything it computes is a script room here.

Owner (2026-11-29): "we want quotes that are accurate numbers that are right and failures known".
  numbers right     every row gets exactly one fate and the fates add up to the file; the fates gate derives each
                    row's fate again from the file by other code; the totals per line are computed twice by different
                    code (tx-tally from the fates, tx-tie from the exported CSV) and compared
  quotes accurate   every line of the report is a line of the figures sheet pasted by id under the quote lock
  failures known    a row no category places is looked at twice by a model (the lines shown a few at a time; the second look blind to the first);
                    when each look names one line, the same, the row is "suggested, not confirmed" and shown apart from the line's
                    total; anything else is "unmapped". Both are known failures until a person gives the row a category.

NOT TAX ADVICE (the skill's own statement). No room decides deductibility: the deductible share of a line and the
business share of a row are figures of the starter file. The table of lines is a file of the input too. This level
knows the table it verified on irs.gov on 2026-11-29 for 2025 (form and instructions) and 2026 (form only) and names
every difference between the file's table and that one. See TAX-FACTS.md.

Script rooms ("GENERAL" = nothing about taxes in it):
  tx-check-input           is the starter file usable (private rules)
  tx-table                 the table of lines in use, and its differences from the verified one (private)
  tx-kit-a1..a3, -b1..b3   the lines a few at a time, each after a label of its place in the kit (K1..): three kits in
                           the order of the form, and three dealt from the reversed list (GENERAL: kits of a list)
  tx-*-store               labelled lines as fingerprinted pieces (GENERAL)
  tx-sort                  every row: a fate by the file's own map, or "needs a look" (private rules)
  tx-rows, tx-words        the rows that need a look, and the bookkeeper's word for each (GENERAL)
  tx-row-slot-NN, tx-blind-slot-NN   slot k of n (GENERAL)
  tx-slots-quoted, tx-blinds-quoted  read the slots back as quotes (GENERAL)
  tx-ask-a-NN, tx-ask-b-NN the slot again for the kit rooms, or EMPTY-SLOT when the look's first room said the row tells
                           nothing (GENERAL: a slot passed on only on a yes)
  tx-final-a-NN, -b-NN     the row and the lines the kit rooms named, each after the label of its part (GENERAL)
  tx-asks-*-quoted, tx-finals-*-quoted   read those back as quotes (GENERAL)
  tx-says-a|b, tx-picks-a1..b3, tx-best-a|b   collect what the rooms said (GENERAL collect)
  tx-looks                 compare the two looks; only when each names one line, the same, is there a suggestion
                           (GENERAL: two blind picks compared)
  tx-fates                 the final fate of every row (private)
  tx-fates-gate            every row once, the fates add up, and each fate follows from the file by other code (GENERAL shape)
  tx-tally                 totals per line: confirmed, deductible, suggested apart (private)
  tx-export, tx-summary    the sorted rows and the totals per line as CSV (GENERAL)
  tx-tie                   the totals again from the CSV alone, by other code; must agree (GENERAL: tie two tallies)
  tx-fig-*                 one figure per labelled line (private wording)
  tx-figures-sheet, -store, -quoted, -gate; tx-report-*; tx-quotes-gate; tx-receipt   (GENERAL frames)
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

SLOTS = 7                      # rows a model is asked about; the same number as in spec.py
KITS = 3                       # the lines are shown a few at a time: a room's inputs must stay small
KIT_LINES = 9                  # at most this many lines in a kit, so at most KITS * KIT_LINES lines in a table
NAME_CAP, COVERS_CAP, PAYEE_CAP, MEMO_CAP, WORD_CAP = 60, 60, 80, 160, 60   # what a room is shown, in characters
EMPTY_SLOT = 'EMPTY-SLOT'
CHECKED_ON = '2026-11-29'
SPECIAL = ('not-business', 'income', 'asset')
ENTITIES_SCHEDULE_C = ('sole proprietor', 'single-member llc')
ENTITIES = ENTITIES_SCHEDULE_C + ('partnership', 's corporation', 'c corporation', 'unknown')
FATES = ('on-line', 'suggested', 'unmapped', 'not-business', 'outside-year', 'needs-split', 'asset', 'duplicate', 'income')
LEFT_OUT = ('unmapped', 'not-business', 'outside-year', 'needs-split', 'asset', 'duplicate', 'income')

# The tables this level verified on irs.gov on 2026-11-29 (TAX-FACTS.md): (id, name on the form, deductible share).
_COMMON_HEAD = (('L8', 'Advertising', '1'), ('L9', 'Car and truck expenses', '1'), ('L10', 'Commissions and fees', '1'),
                ('L11', 'Contract labor', '1'), ('L12', 'Depletion', '1'),
                ('L13', 'Depreciation and section 179 expense deduction', '1'),
                ('L14', 'Employee benefit programs (other than on line 19)', '1'), ('L15', 'Insurance (other than health)', '1'),
                ('L16a', 'Interest: mortgage (paid to banks, etc.)', '1'))
_COMMON_TAIL = (('L17', 'Legal and professional services', '1'), ('L18', 'Office expense', '1'),
                ('L19', 'Pension and profit-sharing plans', '1'), ('L20a', 'Rent or lease: vehicles, machinery, and equipment', '1'),
                ('L20b', 'Rent or lease: other business property', '1'), ('L21', 'Repairs and maintenance', '1'), ('L22', 'Supplies', '1'),
                ('L23', 'Taxes and licenses', '1'), ('L24a', 'Travel', '1'), ('L24b', 'Deductible meals', '0.5'), ('L25', 'Utilities', '1'),
                ('L26', 'Wages (less employment credits)', '1'),
                ('L27a', 'Energy efficient commercial buildings deduction', '1'), ('L27b', 'Other expenses (from line 48)', '1'))
VERIFIED = {2025: _COMMON_HEAD + (('L16b', 'Interest: other', '1'),) + _COMMON_TAIL,
            2026: _COMMON_HEAD + (('L16b', 'Interest: vehicle loan', '1'), ('L16c', 'Interest: other', '1')) + _COMMON_TAIL}
VERIFIED_HOW = {2025: 'the form and its instructions for 2025',
                2026: 'the form for 2026 only; its instructions were not yet published on the day of the check'}
OTHER_EXPENSES = 'L27b'
# numbers that stand in the fixed sentences of the report (line numbers, form numbers, the date of the check)
FIXED_NUMBERS = [1040, 2025, 2026, 463, 5, 50, 75, 10, 12, 13, 14, 16, 18, 21, 23, 24, 26, 27, 30, 48]


# ---- general parts (as in contractor_steps.py and financial_steps.py; money here is Decimal and whole cents) ------

def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def money(amount_cents: int) -> str:
    sign = '-' if amount_cents < 0 else ''
    whole, part = divmod(abs(amount_cents), 100)
    return '%s$%s.%02d' % (sign, format(whole, ','), part)


def labelled(prefix: str, texts: list) -> str:
    lines = ['%s%02d: %s' % (prefix, n, ' '.join(str(text).split())) for n, text in enumerate(texts, 1)]
    return '\n'.join(lines) + '\n' if lines else ''


def read_labelled(text: str) -> list:
    return re.findall(r'(?m)^([A-Z]{1,4}\d{1,4}[a-z]?): (.*)$', text)


def make_store(source: bytes, pieces: list, what: str) -> str:
    if not pieces:
        raise ValueError('there is nothing to store')
    if len({label for label, _text in pieces}) != len(pieces):
        raise ValueError('a label is used twice')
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


def quoted(texts: list, store: object) -> list:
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
            label = f'NOT-IN-STORE-{unknown}'
        picks.append({'id': label, 'text': text})
    return picks


def after(marker: str, text: str) -> list:
    return [line[len(marker):] for line in text.split('\n') if line.startswith(marker)]


def pick_ids(value: object) -> list:
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    return [item['id'] for item in value if isinstance(item, dict) and isinstance(item.get('id'), str)]


# a number is not read out of a word such as L24b or out of the later parts of a date
_NUMBER = re.compile(r'(?<![A-Za-z\d-])[-+]?\$?\d[\d,]*(?:\.\d+)?%?')


def _tokens(text: str) -> list:
    """Every number written in a text, as an exact Decimal."""
    found = []
    for raw in _NUMBER.findall(text):
        body = raw.rstrip('%').replace('$', '').replace(',', '')
        try:
            found.append(Decimal(body))
        except InvalidOperation:
            continue
    return found


def _source_numbers(value: object, into: set) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, Decimal)):
        into.add(Decimal(value))
    elif isinstance(value, str):
        into.update(_tokens(value))
    elif isinstance(value, dict):
        into.add(Decimal(len(value)))
        for key, inner in value.items():
            _source_numbers(key, into)
            _source_numbers(inner, into)
    elif isinstance(value, (list, tuple)):
        into.add(Decimal(len(value)))
        for inner in value:
            _source_numbers(inner, into)


def figures_gate(sheet: str, sources: list, counts: dict) -> dict:
    """No figure without a source: every number written on the sheet is, exactly, a number of one of the source files
    (amounts are kept there as whole cents and as written dollars). And one line per thing."""
    numbers: set = set()
    for source in sources:
        _source_numbers(source, numbers)
    unsourced, checked = [], 0
    for label, text in read_labelled(sheet):
        for value in _tokens(text):
            checked += 1
            if value not in numbers:
                unsourced.append({'line': label, 'number': str(value)})
    labels = [label for label, _text in read_labelled(sheet)]
    have = {prefix: sum(1 for label in labels if re.fullmatch(prefix + r'\d+', label)) for prefix in counts}
    wrong_counts = {prefix: {'expected': counts[prefix], 'on_sheet': have[prefix]} for prefix in counts if counts[prefix] != have[prefix]}
    return {'ok': not unsourced and not wrong_counts, 'numbers_checked': checked, 'unsourced': unsourced, 'wrong_counts': wrong_counts,
            'lines': len(labels)}


def slot_of(number: int, store: object, placeholder: str, marker: str, empty_answer: str) -> str:
    """Slot k of n: piece number k of a store pasted after a marker, or EMPTY-SLOT and the answer when there is none."""
    pieces = store_pieces(store)
    labels = [label for label in pieces if label != placeholder]
    if number > len(labels):
        return EMPTY_SLOT + '\n' + empty_answer + '\n'
    return marker + pieces[labels[number - 1]] + '\n'


# ---- the starter file -------------------------------------------------------------------------------------------

def _no_constants(name: str):
    raise ValueError('%s is not a number' % name)


def load(raw: bytes) -> tuple:
    """The starter file with every number that has a decimal point read as an exact Decimal, never a binary float."""
    try:
        data = json.loads(raw.decode('utf-8'), parse_float=Decimal, parse_constant=_no_constants)
    except (ValueError, UnicodeDecodeError) as error:
        return None, 'the starter file is not JSON: %s' % str(error)[:120]
    if not isinstance(data, dict):
        return None, 'the starter file is not one JSON object'
    return data, ''


def is_number(value: object) -> bool:
    return isinstance(value, (int, Decimal)) and not isinstance(value, bool) and Decimal(value).is_finite()


def to_cents(value: object):
    """Whole cents of an amount, or None when it has a fraction of a cent."""
    scaled = Decimal(value) * 100
    return int(scaled) if scaled == scaled.to_integral_value() else None


def norm(name: object) -> str:
    """A word or name for matching: lower case, letters and digits only, single spaces."""
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', str(name).lower()).split())


def flat(text: object) -> str:
    return ' '.join(str(text).split())


def pct(share: Decimal) -> str:
    return format((share * 100).normalize(), 'f') + '%'


def part_of(amount_cents: int, share: Decimal) -> int:
    """The business part of an amount, to the cent, half up (away from zero for a refund)."""
    sign = -1 if amount_cents < 0 else 1
    return sign * int((Decimal(abs(amount_cents)) * share).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def row_share(row: dict):
    share = row.get('business_share')
    return Decimal(share) if is_number(share) else None


def file_lines(data: dict):
    """The table of lines the file states: [(id, name, share, covers)], or None when it states none that can be read."""
    stated = data.get('lines')
    if not isinstance(stated, list) or not stated:
        return None
    lines = []
    for entry in stated:
        if not isinstance(entry, dict) or not isinstance(entry.get('id'), str) or not re.fullmatch(r'L\d{1,2}[a-z]?', entry['id']):
            return None
        if not isinstance(entry.get('name'), str) or not entry['name'].strip() or len(flat(entry['name'])) > NAME_CAP:
            return None
        share = entry.get('share', 1)
        if not is_number(share) or not 0 < Decimal(share) <= 1:
            return None
        lines.append((entry['id'], flat(entry['name']), Decimal(share), flat(entry.get('covers') or '')))
    if len({line[0] for line in lines}) != len(lines) or len(lines) > KITS * KIT_LINES:
        return None
    return lines


def lines_in_use(data: dict) -> tuple:
    """(lines, origin): the file's own table when it states one; else the verified table of the year; else nothing."""
    stated = file_lines(data)
    if stated is not None:
        return stated, 'file'
    year = data.get('tax_year')
    if 'lines' not in data and year in VERIFIED:
        return [(label, name, Decimal(share), '') for label, name, share in VERIFIED[year]], 'verified'
    return None, 'none'


def check_input(raw: bytes) -> dict:
    data, error = load(raw)
    problems: list = []

    def problem(where: str, kind: str, detail: str) -> None:
        problems.append({'where': where, 'kind': kind, 'detail': detail})
    if data is None:
        problem('file', 'unreadable', error)
        return {'readable': False, 'usable': False, 'problems': problems, 'problem_count': 1}
    usable = True
    year = data.get('tax_year')
    if not isinstance(year, int) or isinstance(year, bool) or not 2000 <= year <= 2100:
        usable = False
        problem('tax_year', 'missing', 'the tax year must be a year such as 2025')
    lines, origin = lines_in_use(data)
    if lines is None:
        usable = False
        if 'lines' in data:
            problem('lines', 'not-read', 'the table of lines must be a list of lines, each with an id such as L8, a name of at most %d characters and a share above 0 and at most 1, no id twice, at most %d lines'
                                         % (NAME_CAP, KITS * KIT_LINES))
        else:
            problem('lines', 'missing', 'this level has no verified table of lines for %s and the file states none: nothing is sorted' % year)
    for label, _name, _share, covers in lines or []:
        if len(covers) > COVERS_CAP:
            problem('lines', 'too-long', 'the words under "covers" of line %s are longer than %d characters; the look rooms are shown the '
                                         'name of that line only' % (label[1:], COVERS_CAP))
    entity = data.get('entity', 'unknown')
    if entity not in ENTITIES:
        problem('entity', 'not-known', 'entity %s is not one of: %s; read as unknown' % (json.dumps(entity), ', '.join(ENTITIES)))
    mapping = data.get('category_map', {})
    if not isinstance(mapping, dict) or not all(isinstance(word, str) and isinstance(target, str) for word, target in mapping.items()):
        usable = False
        problem('category_map', 'not-read', 'the category map must give one line id (or not-business, income, asset) per category word')
        mapping = {}
    ids = {line[0] for line in lines or []}
    seen_words: dict = {}
    for word, target in mapping.items():
        if norm(word) in seen_words:
            usable = False
            problem('category_map', 'duplicate', 'the category %s is in the map twice (also as %s)' % (json.dumps(word), json.dumps(seen_words[norm(word)])))
        seen_words[norm(word)] = word
        if lines is not None and target not in ids and target not in SPECIAL:
            problem('category_map', 'no-such-line', 'the category %s is sent to %s, which is no line of the table; rows of that category are '
                                                    'treated as having no category' % (json.dumps(word), json.dumps(target)))
    mixed = data.get('mixed_use_categories', [])
    if not isinstance(mixed, list) or not all(isinstance(word, str) for word in mixed):
        usable = False
        problem('mixed_use_categories', 'not-read', 'mixed_use_categories must be a list of category words')
    review = data.get('review_amounts_from')
    if review is not None and (not is_number(review) or review <= 0 or to_cents(review) is None):
        problem('review_amounts_from', 'not-read', 'review_amounts_from is not an amount above 0; no single amount is flagged for review')
    rows = data.get('rows')
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        usable = False
        problem('rows', 'missing', 'rows must be a list with at least one expense row')
        rows = []
    for number, row in enumerate(rows, 1):
        where = 'rows[%d]' % number
        if not isinstance(row.get('payee'), str) or not row['payee'].strip():
            usable = False
            problem(where, 'missing', 'the row has no payee')
        if not is_number(row.get('amount')):
            usable = False
            problem(where, 'not-a-number', 'the amount is not a number')
        elif to_cents(row['amount']) is None:
            usable = False
            problem(where, 'fraction-of-a-cent', 'the amount has a fraction of a cent; this level does not round an amount')
        elif row['amount'] == 0:
            problem(where, 'zero', 'the amount is 0')
        date = row.get('date')
        if not isinstance(date, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])', date):
            usable = False
            problem(where, 'bad-date', 'the date must be written YYYY-MM-DD')
        if 'category' in row and not isinstance(row['category'], str):
            usable = False
            problem(where, 'not-read', 'the category must be text')
        if 'memo' in row and not isinstance(row['memo'], str):
            usable = False
            problem(where, 'not-read', 'the memo must be text')
        if 'business_share' in row and (not is_number(row['business_share']) or not 0 <= Decimal(row['business_share']) <= 1):
            usable = False
            problem(where, 'bad-share', 'business_share must be a number from 0 to 1')
    return {'readable': True, 'usable': usable, 'problems': problems, 'problem_count': len(problems), 'rows': len(rows),
            'lines_from': origin}


# ---- the table of lines ---------------------------------------------------------------------------------------------

def table(raw: bytes, input_check: object) -> dict:
    """The table in use, the file's map with every target that is a line of it, and every difference between the
    file's table and the one this level verified for the year."""
    data, _error = load(raw)
    if not isinstance(input_check, dict) or not input_check.get('usable') or data is None:
        return {'ran': 'no', 'lines': [], 'differences': [], 'map': {}, 'bad_targets': []}
    year = data['tax_year']
    lines, origin = lines_in_use(data)
    verified = VERIFIED.get(year)
    differences = []
    if origin == 'file' and verified:
        mine = {line[0]: line for line in lines}
        theirs = {label: (name, Decimal(share)) for label, name, share in verified}
        for label, (name, share) in theirs.items():
            if label not in mine:
                differences.append('Line %s (%s) of the verified form is not in the file\'s table: no row can be placed on it.' % (label[1:], name))
            else:
                if norm(mine[label][1]) != norm(name):
                    differences.append('The file calls line %s "%s"; the verified form calls it "%s".' % (label[1:], mine[label][1], name))
                if mine[label][2] != share:
                    differences.append('The file gives line %s a deductible share of %s; the verified table has %s.'
                                       % (label[1:], pct(mine[label][2]), pct(share)))
        for label in mine:
            if label not in theirs:
                differences.append('The file has a line %s ("%s") that is not on the verified form.' % (label[1:], mine[label][1]))
    ids = {line[0] for line in lines}
    mapping, bad = {}, []
    for word, target in (data.get('category_map') or {}).items():
        if target in ids or target in SPECIAL:
            mapping[norm(word)] = target
        else:
            bad.append({'word': word, 'target': target})
    entity = data.get('entity', 'unknown') if data.get('entity', 'unknown') in ENTITIES else 'unknown'
    per_kit = -(-len(lines) // KITS)
    review = data.get('review_amounts_from')
    review_cents = to_cents(review) if is_number(review) and review > 0 else None
    return {'ran': 'yes', 'tax_year': year, 'business': flat(data.get('business') or ''), 'entity': entity, 'origin': origin,
            'verified_for_year': bool(verified), 'verified_how': VERIFIED_HOW.get(year, ''), 'checked_on': CHECKED_ON,
            'lines': [{'id': label, 'line': label[1:], 'name': name, 'share': format(share.normalize(), 'f'), 'share_percent': pct(share),
                       'covers': covers if len(covers) <= COVERS_CAP else '', 'kit_a': at // per_kit + 1,
                       'kit_b': (len(lines) - 1 - at) % KITS + 1}
                      for at, (label, name, share, covers) in enumerate(lines)],
            'differences': differences, 'difference_count': len(differences), 'map': mapping, 'bad_targets': bad,
            'mixed': sorted({norm(word) for word in data.get('mixed_use_categories') or []}),
            'review_cents': review_cents, 'review': money(review_cents) if review_cents else ''}


def line_text(entry: dict) -> str:
    return entry['name'] + (': ' + entry['covers'] if entry['covers'] else '')


def kit_lines(tabled: object, look: str, number: int) -> list:
    """The lines of one kit, in the order the kit shows them.
    Look "a": kit 1, 2, 3 are the first, second and last third of the form.
    Look "b": the lines in reverse order, dealt out one by one into three kits, so that no kit of the second look holds
    the same neighbours as a kit of the first."""
    entries = (tabled or {}).get('lines') or []
    if look == 'a':
        return [entry for entry in entries if entry['kit_a'] == number]
    return [entry for entry in reversed(entries) if entry['kit_b'] == number]


def kit_md(tabled: object, look: str, number: int) -> str:
    """A few lines of the table, small enough for one room, each after a label that says only where it stands in the
    kit (K1, K2, ...). A room answers with that label: one flat word, not the line's name and not a nested id."""
    text = ''.join('K%d: %s\n' % (place, line_text(entry)) for place, entry in enumerate(kit_lines(tabled, look, number), 1))
    return text or 'K1: (no line in this part)\n'


# ---- sorting by the file's own map --------------------------------------------------------------------------------

def sort_rows(raw: bytes, input_check: object, tabled: object) -> dict:
    """One fate per row by the file's own words, in this order: dated outside the tax year; the same date, payee and
    amount as an earlier row (a duplicate candidate); a category the map sends to income, asset or not-business; a
    business share of 0; a mixed-use category with no business share (needs a split); a category the map sends to a
    line. Anything else needs a look."""
    data, _error = load(raw)
    if not isinstance(tabled, dict) or tabled.get('ran') != 'yes' or data is None:
        return {'ran': 'no', 'rows': [], 'why': 'the starter file is not usable'}
    year, mapping, mixed = tabled['tax_year'], tabled['map'], set(tabled['mixed'])
    seen: dict = {}
    rows = []
    for number, row in enumerate(data['rows'], 1):
        amount = to_cents(row['amount'])
        word = norm(row.get('category') or '')
        target = mapping.get(word) if word else None
        share = row_share(row)
        key = (row['date'], norm(row['payee']), amount)
        fate, line, twin, would = 'look', '', 0, ''
        if int(row['date'][:4]) != year:
            fate = 'outside-year'
        elif key in seen:
            fate, twin = 'duplicate', seen[key]
        else:
            seen[key] = number
            if target == 'income':
                fate = 'income'
            elif target == 'asset':
                fate = 'asset'
            elif target == 'not-business' or share == 0:
                fate = 'not-business'
            elif word in mixed and share is None:
                fate, would = 'needs-split', target or ''
            elif target:
                fate, line = 'on-line', target
        business = personal = 0
        if fate in ('on-line', 'look'):
            business = part_of(amount, share) if share is not None else amount
            personal = amount - business
        rows.append({'row': number, 'date': row['date'], 'payee': flat(row['payee']), 'memo': flat(row.get('memo') or ''),
                     'category': flat(row.get('category') or ''), 'amount_cents': amount, 'amount': money(amount),
                     'share': format(share.normalize(), 'f') if share is not None else '', 'share_percent': pct(share) if share is not None else '',
                     'fate': fate, 'line': line, 'would_be_line': would, 'twin': twin, 'business_cents': business, 'business': money(business),
                     'personal_cents': personal, 'personal': money(personal)})
    return {'ran': 'yes', 'rows': rows, 'tax_year': year, 'need_a_look': sum(1 for row in rows if row['fate'] == 'look')}


def look_rows(sorted_: object) -> list:
    return [row for row in (sorted_ or {}).get('rows') or [] if row['fate'] == 'look']


def _cap(text: str, most: int) -> str:
    """A text cut to what a room is shown; the cut is marked."""
    return text if len(text) <= most else text[:most].rstrip() + ' ...'


def rows_md(sorted_: object) -> str:
    """RW: each row that needs a look: who was paid and the memo. No amount: the amount says nothing about the line."""
    return labelled('RW', ['%s | %s' % (_cap(row['payee'], PAYEE_CAP), _cap(row['memo'], MEMO_CAP) or '(no memo)')
                           for row in look_rows(sorted_)]) or 'RW00: (no row needs a look)\n'


def words_md(sorted_: object) -> str:
    """BW: the bookkeeper's own word for each of those rows, when the map did not know it."""
    return labelled('BW', [_cap(row['category'], WORD_CAP) or '(none)' for row in look_rows(sorted_)]) or 'BW00: (no row needs a look)\n'


# One look at one row is three small questions, each its own room:
#   1. do the words of the row say what kind of thing was bought?          (yes / no)
#   2. is the line of this expense among these few lines?  (one room per kit: an id of the kit, or none)
#   3. only when two or three kits named a line: which of those is it?     (a label "part k", or none)
# Look "a" sees the bookkeeper's word; look "b" does not, and is shown the other cut of the lines.
LOOK = {'a': {'says': 'says', 'yes': 'line', 'best': 'best'}, 'b': {'says': 'tells', 'yes': 'fits', 'best': 'nearest'}}
KIT_LABELS = tuple('K%d' % place for place in range(1, KIT_LINES + 1))


def row_slot(number: int, rows: object, words: object) -> str:
    text = slot_of(number, rows, 'RW00', 'Row: ', '{"says": "no-such-row"}')
    if text.startswith(EMPTY_SLOT):
        return text
    labels = [label for label in store_pieces(words) if label != 'BW00']
    word = store_pieces(words)[labels[number - 1]]
    # no line at all when the bookkeeper wrote no word: a line saying "(none)" was read by the model as "this row says nothing"
    return text + ('' if word == '(none)' else 'Bookkeeper\'s word: ' + word + '\n')


def blind_slot(number: int, rows: object) -> str:
    return slot_of(number, rows, 'RW00', 'Row: ', '{"tells": "no-such-row"}')


def ask_slot(look: str, slot: str, said: object) -> str:
    """The slot again for the kit rooms of one look, only when that look's first room said the words of the row tell
    what was bought. Otherwise EMPTY-SLOT and the answer: no kit room is asked about a row that says nothing."""
    key = LOOK[look]['yes']
    if slot.startswith(EMPTY_SLOT):
        return EMPTY_SLOT + '\n{"%s": "no-such-row"}\n' % key
    if not isinstance(said, dict) or said.get(LOOK[look]['says']) != 'yes':
        return EMPTY_SLOT + '\n{"%s": "none"}\n' % key
    return slot


def kit_pick(look: str, answer: object, store: object) -> str:
    """The text of the line a kit room picked, or '' (none, no answer, or a label the kit does not hold)."""
    pieces = store_pieces(store)
    label = answer.get(LOOK[look]['yes']) if isinstance(answer, dict) else None
    text = pieces.get(label, '') if isinstance(label, str) else ''
    return '' if text.startswith('(no line') else text


def final_slot(look: str, asked: str, answers: list, stores: list) -> str:
    """For the deciding room of one look: the row and the lines its kit rooms named, each after the label of its
    part, pasted from the kit stores. EMPTY-SLOT when fewer than two kits named a line: then nothing is left to decide."""
    empty = EMPTY_SLOT + '\n{"%s": "no-need"}\n' % LOOK[look]['best']
    if asked.startswith(EMPTY_SLOT):
        return empty
    texts = [kit_pick(look, answer, store) for answer, store in zip(answers, stores)]
    if sum(1 for text in texts if text) < 2:
        return empty
    return asked + ''.join('Part %d: %s\n' % (part, text) for part, text in enumerate(texts, 1) if text)


def slots_quoted(slots: list, rows: object, words: object) -> dict:
    picks = quoted([text for slot in slots for text in after('Row: ', slot)], rows)
    said = quoted([text for slot in slots for text in after('Bookkeeper\'s word: ', slot)], words)
    return {'rows': picks, 'words': said, 'quotes': len(picks) + len(said), 'empty_slots': sum(1 for slot in slots if slot.startswith(EMPTY_SLOT))}


def finals_quoted(slots: list, rows: object, words: object, stores: list) -> dict:
    """What the deciding rooms were shown, as quotes: the row, the bookkeeper's word, and each line under its part."""
    out = {'rows': quoted([text for slot in slots for text in after('Row: ', slot)], rows),
           'words': quoted([text for slot in slots for text in after('Bookkeeper\'s word: ', slot)], words) if words is not None else []}
    for part, store in enumerate(stores, 1):
        out['part%d' % part] = quoted([text for slot in slots for text in after('Part %d: ' % part, slot)], store)
    out['quotes'] = sum(len(value) for value in out.values())
    out['empty_slots'] = sum(1 for slot in slots if slot.startswith(EMPTY_SLOT))
    return out


def blinds_quoted(slots: list, rows: object) -> dict:
    picks = quoted([text for slot in slots for text in after('Row: ', slot)], rows)
    return {'rows': picks, 'quotes': len(picks), 'empty_slots': sum(1 for slot in slots if slot.startswith(EMPTY_SLOT))}


def _row_labels(rows: object) -> list:
    return [label for label in store_pieces(rows) if label != 'RW00']


def collect_says(answers: list, rows: object, look: str) -> dict:
    """What the first room of one look said about each row: do its words say what was bought."""
    labels = _row_labels(rows)
    out = []
    for slot, label in enumerate(labels[:SLOTS], 1):
        answer = answers[slot - 1] if slot <= len(answers) else None
        said = answer.get(LOOK[look]['says']) if isinstance(answer, dict) else None
        out.append({'slot': slot, 'row_label': label, 'said': said if said in ('yes', 'no') else 'no-answer'})
    return {'look': look, 'rows': out, 'asked': len(out), 'not_asked': labels[SLOTS:]}


def collect_picks(answers: list, rows: object, tabled: object, look: str, number: int) -> dict:
    """What the rooms of one kit said, one per row: the line it picked (as the line's own id), or none. An id that is
    not a line of this kit counts as no answer."""
    known = {'K%d' % place: entry['id'] for place, entry in enumerate(kit_lines(tabled, look, number), 1)}
    yes_key = LOOK[look]['yes']
    labels = _row_labels(rows)
    out = []
    for slot, label in enumerate(labels[:SLOTS], 1):
        answer = answers[slot - 1] if slot <= len(answers) else None
        said = answer.get(yes_key) if isinstance(answer, dict) else None
        if isinstance(said, str) and said in known:
            out.append({'slot': slot, 'row_label': label, 'said': said, 'line': known[said]})
        else:
            out.append({'slot': slot, 'row_label': label, 'said': 'none' if said == 'none' else 'no-answer', 'line': ''})
    return {'look': look, 'kit': number, 'rows': out, 'asked': len(out), 'not_asked': labels[SLOTS:]}


def collect_best(answers: list, rows: object, look: str) -> dict:
    """What the deciding room of one look said about each row: the number of a part, or 0."""
    labels = _row_labels(rows)
    out = []
    for slot, label in enumerate(labels[:SLOTS], 1):
        answer = answers[slot - 1] if slot <= len(answers) else None
        said = answer.get(LOOK[look]['best']) if isinstance(answer, dict) else None
        part = int(said[-1]) if said in ('part 1', 'part 2', 'part 3') else 0
        out.append({'slot': slot, 'row_label': label, 'said': said if isinstance(said, str) else 'no-answer', 'part': part})
    return {'look': look, 'rows': out, 'asked': len(out), 'not_asked': labels[SLOTS:]}


def one_look(slot: int, says: object, kits: list, best: object, order: list) -> dict:
    """One look at one row put together: did its words say what was bought; the lines its kit rooms named (in the
    order of the form); and its one pick: the only line named, or the one the deciding room chose among several."""
    def of(collected: object) -> dict:
        return next((entry for entry in (collected or {}).get('rows') or [] if entry['slot'] == slot), {})
    said = of(says).get('said', 'no-answer')
    by_part = {part: of(kit).get('line') or '' for part, kit in enumerate(kits, 1)} if said == 'yes' else {}
    lines = [label for label in order if label in set(by_part.values())]
    pick = ''
    if len(lines) == 1:
        pick = lines[0]
    elif len(lines) > 1:
        pick = by_part.get(of(best).get('part', 0), '')
    return {'says': said, 'named': lines, 'pick': pick}


def looks(first: dict, second: dict, sorted_: object, tabled: object) -> dict:
    """Two looks at one row, the second blind to the first. `first` and `second` hold what was collected for each:
    {'says': ..., 'kits': [three], 'best': ...}. Only when both looks end with a pick and it is the same line is the
    row suggested for that line. A suggestion is never a confirmation."""
    waiting = look_rows(sorted_)
    order = [entry['id'] for entry in (tabled or {}).get('lines') or []]
    rows = []
    for slot, row in enumerate(waiting[:SLOTS], 1):
        one = one_look(slot, first['says'], first['kits'], first['best'], order)
        two = one_look(slot, second['says'], second['kits'], second['best'], order)
        if one['pick'] and one['pick'] == two['pick']:
            outcome = 'agree'
        elif one['pick'] and two['pick']:
            outcome = 'disagree'
        elif one['pick']:
            outcome = 'first-only'
        elif two['pick']:
            outcome = 'second-only'
        else:
            outcome = 'none'
        rows.append({'row': row['row'], 'slot': slot, 'first': one, 'second': two, 'outcome': outcome, 'line': one['pick'] if outcome == 'agree' else ''})
    return {'rows': rows, 'asked': len(rows), 'not_asked': [row['row'] for row in waiting[SLOTS:]],
            'agree': sum(1 for row in rows if row['outcome'] == 'agree'), 'disagree': sum(1 for row in rows if row['outcome'] == 'disagree')}


def fates(sorted_: object, looked: object) -> dict:
    """The final fate of every row: what the file's map said, and for a row that needed a look, 'suggested' when the
    two looks agree and 'unmapped' otherwise."""
    if not isinstance(sorted_, dict) or sorted_.get('ran') != 'yes':
        return {'ran': 'no', 'rows': []}
    seen = {entry['row']: entry for entry in (looked or {}).get('rows') or []}
    rows = []
    for row in sorted_['rows']:
        row = dict(row)
        row['why'] = ''
        if row['fate'] == 'look':
            entry = seen.get(row['row'])
            if entry and entry['outcome'] == 'agree':
                row['fate'], row['line'] = 'suggested', entry['line']
            else:
                row['fate'] = 'unmapped'
                row['why'] = {None: 'it was not asked about: more rows need a look than this level asks about', 'none': 'neither look ended on a line',
                              'disagree': 'the two looks do not end on the same line', 'first-only': 'only the first look ended on a line',
                              'second-only': 'only the second look ended on a line'}[entry['outcome'] if entry else None]
                row['business_cents'] = row['personal_cents'] = 0
                row['business'] = row['personal'] = money(0)
        rows.append(row)
    return {'ran': 'yes', 'rows': rows, 'tax_year': sorted_['tax_year']}


# ---- the fates gate: every row once, the amounts add up, and each fate follows from the file by other code ----------

def _file_cents(value: object) -> int:
    scaled = Fraction(str(value)) * 100
    if scaled.denominator != 1:
        raise ValueError('a fraction of a cent')
    return scaled.numerator


def _business_part(amount_cents: int, share: Fraction) -> int:
    whole = (2 * abs(amount_cents) * share.numerator + share.denominator) // (2 * share.denominator)
    return -whole if amount_cents < 0 else whole


def _final_pick(slot: int, look: dict) -> str:
    """The one line a look ended on for a row, worked out apart from one_look(): as a table of part -> line."""
    def answer(collected: object, field: str, default: object) -> object:
        for entry in (collected or {}).get('rows') or []:
            if entry.get('slot') == slot:
                return entry.get(field, default)
        return default
    if answer(look.get('says'), 'said', '') != 'yes':
        return ''
    table_ = [(part, answer(kit, 'line', '')) for part, kit in enumerate(look.get('kits') or [], 1)]
    table_ = [(part, line) for part, line in table_ if line]
    if len(table_) == 1:
        return table_[0][1]
    chosen = answer(look.get('best'), 'part', 0)
    return dict(table_).get(chosen, '') if len(table_) > 1 else ''


def fates_gate(raw: bytes, tabled: object, fated: object, first: dict = None, second: dict = None) -> dict:
    """Every row of the file has exactly one row and one fate here; the fates add up to the file to the cent; and what
    each row's fate must be is worked out again from the file, as sets and with fractions, and compared."""
    data, _error = load(raw)
    empty = {fate: {'rows': 0, 'cents': 0, 'amount': money(0)} for fate in FATES}
    if not isinstance(fated, dict) or fated.get('ran') != 'yes' or not isinstance(tabled, dict) or tabled.get('ran') != 'yes':
        return {'ok': True, 'ran': 'no', 'wrong': [], 'rows': 0, 'by_fate': empty, 'file_total_cents': 0, 'file_total': money(0),
                'business_cents': 0, 'business': money(0), 'personal_cents': 0, 'personal': money(0)}
    rows, source = fated['rows'], data['rows']
    wrong = []
    if [row['row'] for row in rows] != list(range(1, len(source) + 1)):
        wrong.append('the rows are not the rows of the file, each once, in order')
        return {'ok': False, 'ran': 'yes', 'wrong': wrong, 'rows': len(source), 'by_fate': empty, 'file_total_cents': 0, 'file_total': money(0),
                'business_cents': 0, 'business': money(0), 'personal_cents': 0, 'personal': money(0)}
    year = data['tax_year']
    amounts = [_file_cents(item['amount']) for item in source]
    outside = {n for n, item in enumerate(source, 1) if item['date'].split('-')[0] != str(year)}
    groups: dict = {}
    for n, item in enumerate(source, 1):
        if n not in outside:
            groups.setdefault((item['date'], norm(item['payee']), amounts[n - 1]), []).append(n)
    first_of = {n: group[0] for group in groups.values() for n in group[1:]}
    ids = {entry['id'] for entry in tabled['lines']}
    mapping = {norm(word): target for word, target in (data.get('category_map') or {}).items() if target in ids or target in SPECIAL}
    mixed = {norm(word) for word in data.get('mixed_use_categories') or []}
    looked_at = 0
    for n, (item, row) in enumerate(zip(source, rows), 1):
        amount = amounts[n - 1]
        word = norm(item.get('category') or '')
        target = mapping.get(word) if word else None
        share = Fraction(str(item['business_share'])) if 'business_share' in item else None
        if n in outside:
            must = {'outside-year'}
        elif n in first_of:
            must = {'duplicate'}
        else:
            verdicts = (('income', target == 'income'), ('asset', target == 'asset'), ('not-business', target == 'not-business' or share == 0),
                        ('needs-split', word in mixed and share is None), ('on-line', target in ids))
            must = {next((name for name, holds in verdicts if holds), 'look')}
            if must == {'look'}:
                looked_at += 1
                ends = (_final_pick(looked_at, first or {}), _final_pick(looked_at, second or {})) if looked_at <= SLOTS else ('', '')
                agreed = ends[0] if ends[0] and ends[0] == ends[1] else ''
                must = {'suggested'} if agreed else {'unmapped'}
                if agreed and row['fate'] == 'suggested' and row['line'] != agreed:
                    wrong.append('row %d: it is suggested for %s, but the two looks agreed on %s' % (n, row['line'], agreed))
        where = 'row %d' % n
        if row['amount_cents'] != amount:
            wrong.append('%s: its amount is not the amount in the file' % where)
        if row['fate'] not in must:
            wrong.append('%s: its fate is %s, but by the file it must be %s' % (where, row['fate'], ' or '.join(sorted(must))))
            continue
        if row['fate'] == 'on-line' and row['line'] != target:
            wrong.append('%s: it is on line %s, but the file\'s map sends its category to %s' % (where, row['line'], target))
        if row['fate'] == 'suggested' and row['line'] not in ids:
            wrong.append('%s: it is suggested for a line that is not in the table' % where)
        if row['fate'] == 'duplicate' and row['twin'] != first_of[n]:
            wrong.append('%s: it is not a duplicate of row %s' % (where, row['twin']))
        if row['fate'] in ('on-line', 'suggested'):
            business = _business_part(amount, share) if share is not None else amount
            if row['business_cents'] != business or row['personal_cents'] != amount - business:
                wrong.append('%s: its business part is not its amount times its business share' % where)
        elif row['business_cents'] or row['personal_cents']:
            wrong.append('%s: a row that is on no line has a business part' % where)
    file_total = sum(amounts)
    by_fate = {}
    for fate in FATES:
        chosen = [row for row in rows if row['fate'] == fate]
        total = sum(row['amount_cents'] for row in chosen)
        by_fate[fate] = {'rows': len(chosen), 'cents': total, 'amount': money(total)}
    if sum(entry['cents'] for entry in by_fate.values()) != file_total or sum(entry['rows'] for entry in by_fate.values()) != len(source):
        wrong.append('the fates do not add up to the file')
    business = sum(row['business_cents'] for row in rows if row['fate'] == 'on-line')
    personal = sum(row['personal_cents'] for row in rows if row['fate'] == 'on-line')
    if business + personal != by_fate['on-line']['cents']:
        wrong.append('the business and personal parts of the rows on a line do not add up to those rows')
    return {'ok': not wrong, 'ran': 'yes', 'wrong': wrong[:40], 'rows': len(source), 'by_fate': by_fate, 'file_total_cents': file_total,
            'file_total': money(file_total), 'business_cents': business, 'business': money(business), 'personal_cents': personal,
            'personal': money(personal)}


# ---- the tally: totals per line ------------------------------------------------------------------------------------

# Readings of the skill that this level compared with the instructions it read (TAX-FACTS.md). A doubt is named when
# the file's map does what the skill does and the instructions say something else, or say nothing.
def placement_doubts(tabled: dict, rows: list) -> list:
    doubts = []
    year = tabled['tax_year']
    used: dict = {}
    for row in rows:
        if row['fate'] == 'on-line':
            used.setdefault((norm(row['category']), row['line']), []).append(row['row'])
    for (word, line), numbers in sorted(used.items()):
        words = set(word.split())
        count = '%d row%s' % (len(numbers), '' if len(numbers) == 1 else 's')
        if words & {'software', 'subscription', 'subscriptions', 'saas'} and line != OTHER_EXPENSES and year in VERIFIED:
            doubts.append('The file\'s map sends the category "%s" (%s) to line %s. The 2025 instructions list technology and software tools under '
                          'other expenses (line 27b) and describe line 18 as office supplies and postage. The file\'s map was used.'
                          % (word, count, line[1:]))
        if words & {'processing', 'merchant', 'stripe', 'paypal'}:
            doubts.append('The file\'s map sends the category "%s" (%s) to line %s. The skill puts payment processing fees on line 10; the 2025 '
                          'instructions read for this level do not name them under any line. The file\'s map was used.' % (word, count, line[1:]))
        if words & {'payroll'} and words & {'tax', 'taxes'} and line != 'L23' and year in VERIFIED:
            doubts.append('The file\'s map sends the category "%s" (%s) to line %s. The 2025 instructions put the employer\'s share of payroll '
                          'taxes on line 23. The file\'s map was used.' % (word, count, line[1:]))
    return doubts


def tally(tabled: object, fated: object) -> dict:
    """Per line of the table: the rows the file's map put there (in full, and what is deductible by the line's stated
    share), and apart from that the rows two looks suggested. Nothing suggested is in a confirmed total."""
    if not isinstance(fated, dict) or fated.get('ran') != 'yes' or not isinstance(tabled, dict) or tabled.get('ran') != 'yes':
        return {'ran': 'no', 'lines': [], 'known': {}}
    rows = fated['rows']
    lines = []
    for entry in tabled['lines']:
        share = Decimal(entry['share'])
        mine = [row for row in rows if row['fate'] == 'on-line' and row['line'] == entry['id']]
        theirs = [row for row in rows if row['fate'] == 'suggested' and row['line'] == entry['id']]
        full, hinted = sum(row['business_cents'] for row in mine), sum(row['business_cents'] for row in theirs)
        deductible = part_of(full, share)
        lines.append({'id': entry['id'], 'line': entry['line'], 'name': entry['name'], 'share': entry['share'], 'share_percent': entry['share_percent'],
                      'rows': len(mine), 'full_cents': full, 'full': money(full), 'deductible_cents': deductible, 'deductible': money(deductible),
                      'suggested_rows': len(theirs), 'suggested_cents': hinted, 'suggested': money(hinted),
                      'with_suggested_cents': full + hinted, 'with_suggested': money(full + hinted)})
    on_line = [row for row in rows if row['fate'] == 'on-line']
    suggested = [row for row in rows if row['fate'] == 'suggested']
    totals = {'rows_on_lines': len(on_line), 'full_cents': sum(line['full_cents'] for line in lines),
              'deductible_cents': sum(line['deductible_cents'] for line in lines), 'suggested_rows': len(suggested),
              'suggested_cents': sum(line['suggested_cents'] for line in lines)}
    totals.update(full=money(totals['full_cents']), deductible=money(totals['deductible_cents']), suggested=money(totals['suggested_cents']))
    splits = [row['row'] for row in on_line + suggested if row['personal_cents']]
    by_payee: dict = {}
    for row in on_line:
        by_payee.setdefault(norm(row['payee']), {'name': row['payee'], 'lines': []})
        if row['line'] not in by_payee[norm(row['payee'])]['lines']:
            by_payee[norm(row['payee'])]['lines'].append(row['line'])
    order = [entry['id'] for entry in tabled['lines']]
    two_lines = [{'payee': entry['name'], 'lines': sorted(entry['lines'], key=order.index)} for entry in by_payee.values() if len(entry['lines']) > 1]
    refunds = [row['row'] for row in on_line + suggested if row['amount_cents'] < 0]
    review = tabled.get('review_cents')
    large = [row['row'] for row in on_line + suggested if review and row['amount_cents'] >= review]
    count = {fate: sum(1 for row in rows if row['fate'] == fate) for fate in FATES}
    known = {'suggested_not_confirmed': count['suggested'], 'unmapped': count['unmapped'], 'needs_split': count['needs-split'],
             'duplicate_candidates': count['duplicate'], 'flagged_assets': count['asset'], 'income_rows_in_the_file': count['income'],
             'table_differences': tabled['difference_count'], 'table_not_verified': 0 if tabled['verified_for_year'] else 1,
             'map_targets_that_are_no_line': len(tabled['bad_targets']),
             'business_is_not_a_schedule_c_filer_by_the_file': 0 if tabled['entity'] in ENTITIES_SCHEDULE_C else 1}
    return {'ran': 'yes', 'lines': lines, 'totals': totals, 'splits': splits, 'payees_on_two_lines': two_lines, 'refund_rows': refunds,
            'large_rows': large, 'placement_doubts': placement_doubts(tabled, rows), 'known': known}


def export(fated: object) -> str:
    """Every row of the file with its fate, its line and its business part: the sorted breakdown the skill asks for."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['row', 'date', 'payee', 'amount', 'category', 'fate', 'line', 'business_share', 'business_part', 'personal_part', 'memo'])
    rows = (fated or {}).get('rows') or []
    for row in rows:
        writer.writerow([row['row'], row['date'], row['payee'], _plain(row['amount_cents']), row['category'], row['fate'], row['line'], row['share'],
                         _plain(row['business_cents']), _plain(row['personal_cents']), row['memo']])
    if not rows:
        writer.writerow(['0', '-', 'nothing was sorted', '0.00', '-', '-', '-', '', '0.00', '0.00', '-'])
    return out.getvalue()


def _plain(amount_cents: int) -> str:
    return ('-' if amount_cents < 0 else '') + '%d.%02d' % divmod(abs(amount_cents), 100)


def summary(tallied: object) -> str:
    """The totals per line as a CSV: what the skill calls the Schedule C-ready summary. Confirmed and suggested apart."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['line', 'name', 'rows', 'full', 'deductible_share', 'deductible', 'suggested_rows_not_confirmed', 'suggested_not_confirmed'])
    lines = (tallied or {}).get('lines') or []
    for line in lines:
        writer.writerow([line['line'], line['name'], line['rows'], _plain(line['full_cents']), line['share'], _plain(line['deductible_cents']),
                         line['suggested_rows'], _plain(line['suggested_cents'])])
    if not lines:
        writer.writerow(['-', 'nothing was sorted', '0', '0.00', '1', '0.00', '0', '0.00'])
    return out.getvalue()


def tie(tabled: object, tallied: object, exported: str, summarised: str) -> dict:
    """The totals per line again, from the exported rows alone and by other code (grouped in a dictionary, added as
    decimals, the shares applied as fractions). They must equal the tally and the summary file to the cent."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return {'ok': True, 'ran': 'no', 'checked': 0, 'mismatches': []}
    sums: dict = {}
    mismatches, checked = [], 0
    for row in csv.DictReader(io.StringIO(exported)):
        amount, business, personal = Decimal(row['amount']), Decimal(row['business_part']), Decimal(row['personal_part'])
        if row['fate'] in ('on-line', 'suggested'):
            sums[(row['fate'], row['line'])] = sums.get((row['fate'], row['line']), Decimal(0)) + business
            expected = amount
            if row['business_share']:
                share = Fraction(row['business_share'])
                expected = Decimal(_business_part(int(amount * 100), share)) / 100
            checked += 1
            if business != expected or business + personal != amount:
                mismatches.append({'row': row['row'], 'business_part': str(business), 'by_the_share': str(expected)})
    in_summary = {row['line']: row for row in csv.DictReader(io.StringIO(summarised))}
    for line, entry in zip(tallied['lines'], tabled['lines']):
        checked += 1
        full = sums.pop(('on-line', line['id']), Decimal(0))
        hinted = sums.pop(('suggested', line['id']), Decimal(0))
        share = Fraction(entry['share'])
        deductible = _business_part(int(full * 100), share)
        other = in_summary.get(line['line'], {})
        if (int(full * 100), deductible, int(hinted * 100)) != (line['full_cents'], line['deductible_cents'], line['suggested_cents']):
            mismatches.append({'line': line['id'], 'from_export': [str(full), deductible, str(hinted)],
                               'tally': [line['full_cents'], line['deductible_cents'], line['suggested_cents']]})
        if (other.get('full'), other.get('deductible'), other.get('suggested_not_confirmed')) != (str(full.quantize(Decimal('0.01'))),
                                                                                                 _plain(deductible), str(hinted.quantize(Decimal('0.01')))):
            mismatches.append({'line': line['id'], 'summary_file': [other.get('full'), other.get('deductible'), other.get('suggested_not_confirmed')]})
    for key in sums:
        mismatches.append({'line': key[1], 'from_export': str(sums[key]), 'tally': 'absent'})
    totals = tallied['totals']
    checked += 1
    if (sum(line['full_cents'] for line in tallied['lines']), sum(line['deductible_cents'] for line in tallied['lines'])) != (
            totals['full_cents'], totals['deductible_cents']):
        mismatches.append({'line': 'all', 'tally': 'the totals are not the sum of the lines'})
    return {'ok': not mismatches, 'ran': 'yes', 'checked': checked, 'mismatches': mismatches[:40]}


# ---- figures: one labelled line each ---------------------------------------------------------------------------

def _n(count: int, word: str) -> str:
    return '%d %s%s' % (count, word, '' if count == 1 else 's')


def _names(tabled: dict) -> dict:
    return {entry['id']: 'line %s, %s' % (entry['line'], entry['name']) for entry in tabled['lines']}


def _who(row: dict) -> str:
    return 'Row %d, %s, %s, %s' % (row['row'], row['date'], row['payee'], row['amount'])


def fig_totals(tabled: object, fates_check: object, tallied: object) -> str:
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return 'TT01: Nothing was sorted: the starter file is not usable.\n'
    by, totals = fates_check['by_fate'], tallied['totals']
    if tabled['origin'] == 'verified':
        source = ('The file states no table of lines; the table this level verified on irs.gov on %s for %d was used (%s).'
                  % (tabled['checked_on'], tabled['tax_year'], tabled['verified_how']))
    elif not tabled['verified_for_year']:
        source = ('The table of lines is the one stated in the file. This level has no verified table for %d: THE TABLE WAS NOT VERIFIED.'
                  % tabled['tax_year'])
    elif tabled['difference_count']:
        source = ('The table of lines is the one stated in the file. It differs in %s from the table this level verified on irs.gov on %s '
                  'for %d (%s); each difference is listed under the doubts.'
                  % (_n(tabled['difference_count'], 'place'), tabled['checked_on'], tabled['tax_year'], tabled['verified_how']))
    else:
        source = ('The table of lines is the one stated in the file. It equals the table this level verified on irs.gov on %s for %d (%s).'
                  % (tabled['checked_on'], tabled['tax_year'], tabled['verified_how']))
    lines = ['%s, tax year %d. The file says the business is: %s.' % (tabled['business'] or 'Business not named', tabled['tax_year'], tabled['entity']),
             source,
             'Every row of the file, %d of them, %s: on a line by the file\'s own categories %d (%s, of which %s is business and %s is the '
             'personal part of split rows); suggested by two looks and not confirmed %d (%s); unmapped %d (%s); not business %d (%s); outside '
             'the tax year %d (%s); needs a split %d (%s); flagged as an asset %d (%s); duplicate candidate %d (%s); income, not an expense %d (%s).'
             % (fates_check['rows'], fates_check['file_total'], by['on-line']['rows'], by['on-line']['amount'], fates_check['business'],
                fates_check['personal'], by['suggested']['rows'], by['suggested']['amount'], by['unmapped']['rows'], by['unmapped']['amount'],
                by['not-business']['rows'], by['not-business']['amount'], by['outside-year']['rows'], by['outside-year']['amount'],
                by['needs-split']['rows'], by['needs-split']['amount'], by['asset']['rows'], by['asset']['amount'], by['duplicate']['rows'],
                by['duplicate']['amount'], by['income']['rows'], by['income']['amount']),
             'Confirmed on the lines: %s, %s in full; %s deductible by the shares the table states.'
             % (_n(totals['rows_on_lines'], 'row'), totals['full'], totals['deductible']),
             'Suggested and not confirmed: %s, %s business part; in no total above.' % (_n(totals['suggested_rows'], 'row'), totals['suggested'])]
    return labelled('TT', lines)


def fig_lines(tallied: object) -> str:
    """LN: one line per line of the table, with or without rows."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return 'LN01: Nothing was sorted: the starter file is not usable.\n'
    lines = []
    for line in tallied['lines']:
        text = 'Line %s, %s: %s, %s' % (line['line'], line['name'], _n(line['rows'], 'row'), line['full'])
        text += '.' if line['share'] == '1' else ' in full; deductible at %s: %s.' % (line['share_percent'], line['deductible'])
        if line['suggested_rows']:
            text += (' Suggested and not confirmed, shown apart: %s, %s; with it the line would be %s%s.'
                     % (_n(line['suggested_rows'], 'row'), line['suggested'], line['with_suggested'], '' if line['share'] == '1' else ' in full'))
        lines.append(text)
    return labelled('LN', lines)


def fig_suggested(tabled: object, fated: object) -> str:
    """SG: each row two looks suggested a line for. Not confirmed."""
    if not isinstance(fated, dict) or fated.get('ran') != 'yes':
        return 'SG01: No row was looked at: the starter file is not usable.\n'
    names = _names(tabled)
    lines = []
    for row in fated['rows']:
        if row['fate'] == 'suggested':
            text = '%s ("%s"): two looks suggest %s. NOT CONFIRMED and in no total of that line' % (_who(row), row['memo'] or 'no memo', names[row['line']])
            if row['personal_cents']:
                text += '; at its business share of %s, %s would go there and %s is personal' % (row['share_percent'], row['business'], row['personal'])
            lines.append(text + '. To confirm it, give the row a category the file\'s map knows.')
    return labelled('SG', lines) or 'SG01: No row is suggested for a line.\n'


WHY = {'not-business': 'not business by the file\'s own word', 'outside-year': 'dated outside the tax year',
       'asset': 'flagged as an asset by the file\'s own word: not expensed on a line here; see line 13 of the form',
       'income': 'income by the file\'s own word, not an expense: it belongs in another file'}


def fig_rows(tabled: object, fated: object) -> str:
    """XR: each row that is on no line, and why. SP: each row split by its stated business share."""
    if not isinstance(fated, dict) or fated.get('ran') != 'yes':
        return 'XR01: No row was sorted: the starter file is not usable.\nSP01: No row was split.\n'
    names = _names(tabled)
    left, split = [], []
    for row in fated['rows']:
        if row['fate'] in WHY:
            left.append('%s: left out; %s.' % (_who(row), WHY[row['fate']]))
        elif row['fate'] == 'duplicate':
            left.append('%s: left out; a duplicate candidate: the same date, payee and amount as row %d.' % (_who(row), row['twin']))
        elif row['fate'] == 'needs-split':
            where = ' It would go on %s.' % names[row['would_be_line']] if row['would_be_line'] else ''
            left.append('%s: left out; its category "%s" is mixed use and the row states no business share: it needs a split.%s'
                        % (_who(row), row['category'], where))
        elif row['fate'] == 'unmapped':
            left.append('%s ("%s"): left out; UNMAPPED: the file\'s map does not place it and %s.' % (_who(row), row['memo'] or 'no memo', row['why']))
        if row['fate'] == 'on-line' and row['personal_cents']:
            split.append('%s at a business share of %s: %s on %s, %s personal.'
                         % (_who(row), row['share_percent'], row['business'], names[row['line']], row['personal']))
    return (labelled('XR', left) or 'XR01: No row was left out.\n') + (labelled('SP', split) or 'SP01: No row on a line was split.\n')


def fig_marks(tabled: object, sorted_: object, looked: object) -> str:
    """MK: what the two looks said about each row the map could not place."""
    if not isinstance(sorted_, dict) or sorted_.get('ran') != 'yes':
        return 'MK01: No room was asked anything: the starter file is not usable.\n'
    names = _names(tabled)
    by_row = {row['row']: row for row in sorted_['rows']}

    def said(look: dict) -> str:
        several = ' and '.join(names[label] for label in look['named'])
        if look['says'] != 'yes':
            return 'the words do not say what was bought' if look['says'] == 'no' else 'no answer'
        if len(look['named']) > 1:
            return '%s, chosen from %s' % (names[look['pick']], several) if look['pick'] else 'none of %s' % several
        return several or 'no line'
    outcome = {'agree': 'they agree; the row is suggested, not confirmed', 'disagree': 'THEY DO NOT END ON THE SAME LINE; the row is unmapped',
               'first-only': 'only the first ended on a line; the row is unmapped', 'second-only': 'only the second ended on a line; the row is unmapped',
               'none': 'neither ended on a line; the row is unmapped'}
    lines = []
    for entry in (looked or {}).get('rows') or []:
        row = by_row[entry['row']]
        lines.append('Row %d (%s | %s): first look, %s; second look, blind to the first, %s: %s.'
                     % (row['row'], row['payee'], row['memo'] or 'no memo', said(entry['first']), said(entry['second']), outcome[entry['outcome']]))
    for number in (looked or {}).get('not_asked') or []:
        lines.append('Row %d (%s) was not asked about: more rows need a look than this level asks about.' % (number, by_row[number]['payee']))
    return labelled('MK', lines) or 'MK01: The file\'s map placed every row; no room was asked anything.\n'


RULES = (
    'Schedule C (Form 1040) is the form of a sole proprietor, and of a single-member LLC that has not chosen to be taxed as a corporation. '
    'A partnership or a corporation does not file it: if this business is one, this sorting is a bookkeeping aid and not its return.',
    'The skill this level was made from says, and this level repeats: this is not tax advice; consult a CPA or tax professional for filing '
    'decisions. This level files nothing and decides nothing about what is deductible: rows go where the file\'s own categories send them, '
    'by the shares the file states.',
    'Meals: line 24b of the form is named "Deductible meals" and holds the deductible amount, in most cases 50% of the cost (instructions '
    'for 2025). Both amounts are shown above, by the share the table states.',
    'The skill lists line 27a as "Other expenses". On the forms for 2025 and 2026, line 27a is the energy efficient commercial buildings '
    'deduction and other expenses are line 27b (from line 48). The skill\'s table has no line 12, 14, 21, 26 or 27b. On the form for 2026, '
    'line 16b is vehicle loan interest and other interest is line 16c.',
    'The skill puts software subscriptions under office expense (line 18). The 2025 instructions describe line 18 as office supplies and '
    'postage and list technology and software tools under other expenses (Part V, line 48). The skill puts payment processing fees on '
    'line 10; the instructions read do not name them. The skill puts employer payroll taxes on line 23, and so do the instructions.',
    'Receipts: the skill says to keep them for any single expense over $75 and any lodging. IRS Publication 463 (2025), chapter 5, says '
    'documentary evidence is not needed for an expense, other than lodging, of less than $75; that rule is written for travel, gift, car '
    'and meal expenses. This level does not track receipts.',
    'Not in this level: depreciation (line 13; an asset is only flagged), the business use of a home (line 30), car mileage, cost of goods '
    'sold, the income side, and the total of the form. Tables of lines this level verified on irs.gov on 2026-11-29: 2025 (form and '
    'instructions) and 2026 (form only).')


def fig_known(input_check: object, tabled: object, fated: object, tallied: object) -> str:
    """KP input problems, KD doubts about this file, KM the rules and where they come from."""
    problems = ['Input problem, %s: %s.' % (entry['where'], entry['detail'].rstrip('.')) for entry in (input_check or {}).get('problems') or []]
    doubts = []
    if isinstance(tallied, dict) and tallied.get('ran') == 'yes':
        names = _names(tabled)
        by_row = {row['row']: row for row in fated['rows']}
        if not tabled['verified_for_year']:
            doubts.append('This level has no verified table of lines for tax year %d. The table stated in the file was used and was not verified.'
                          % tabled['tax_year'])
        doubts.extend(tabled['differences'])
        if tabled['origin'] == 'file' and tabled['verified_for_year'] and tabled['difference_count']:
            doubts.append('The file\'s own table was used for every figure, with those differences.')
        if tabled['entity'] not in ENTITIES_SCHEDULE_C:
            doubts.append('The file says the business is: %s. By the rule below this sorting is then a bookkeeping aid and not its return.'
                          % tabled['entity'])
        doubts.extend(tallied['placement_doubts'])
        for entry in tallied['payees_on_two_lines']:
            doubts.append('The payee "%s" is on more than one line (%s), by the categories the bookkeeper gave.'
                          % (entry['payee'], ', '.join(label[1:] for label in entry['lines'])))
        for number in tallied['refund_rows']:
            row = by_row[number]
            doubts.append('%s is money back: it was taken off %s%s.' % (_who(row), names[row['line']],
                                                                        '' if row['fate'] == 'on-line' else ' (suggested)'))
        for number in tallied['large_rows']:
            row = by_row[number]
            doubts.append('%s on %s is a single amount at or above the file\'s review figure of %s: check that it is not an asset.'
                          % (_who(row), names[row['line']], tabled['review']))
    notes = list(RULES) if isinstance(tabled, dict) and tabled.get('ran') == 'yes' else list(RULES[:2])
    return labelled('KP', problems) + labelled('KD', doubts) + labelled('KM', notes)


def figures_sheet(parts: list) -> str:
    sheet = ''.join(part if part.endswith('\n') or not part else part + '\n' for part in parts)
    labels = [label for label, _text in read_labelled(sheet)]
    if len(set(labels)) != len(labels):
        raise ValueError('a label is used twice on the figures sheet')
    return sheet


def expected_counts(input_check: object, tabled: object, fated: object, looked: object) -> dict:
    """How many lines of each kind the sheet must hold, counted from the files and not from the sheet."""
    ran = isinstance(fated, dict) and fated.get('ran') == 'yes'
    rows = fated['rows'] if ran else []
    marks = len((looked or {}).get('rows') or []) + len((looked or {}).get('not_asked') or [])
    return {'TT': 5 if ran else 1, 'LN': len(tabled['lines']) if ran else 1,
            'SG': sum(1 for row in rows if row['fate'] == 'suggested') or 1,
            'XR': sum(1 for row in rows if row['fate'] in LEFT_OUT) or 1,
            'SP': sum(1 for row in rows if row['fate'] == 'on-line' and row['personal_cents']) or 1,
            'MK': marks or 1, 'KP': len((input_check or {}).get('problems') or []), 'KM': len(RULES) if ran else 2}


# ---- the report -------------------------------------------------------------------------------------------------

def _take(store: object, prefix: str) -> list:
    return [text for label, text in store_pieces(store).items() if re.fullmatch(prefix + r'\d+', label)]


def _bullets(texts: list) -> str:
    return ''.join('- %s\n' % text for text in texts)


def report_main(store: object) -> str:
    return ('## Summary\n\n' + _bullets(_take(store, 'TT')) + '\n## By Schedule C line\n\n' + _bullets(_take(store, 'LN'))
            + '\n## Rows split by a stated business share\n\n' + _bullets(_take(store, 'SP')))


KNOWN_PARTS = (('Suggested lines, not confirmed', 'SG'), ('Rows on no line', 'XR'), ('What the two looks said', 'MK'),
               ('Problems in the starter file', 'KP'), ('Doubts about this file', 'KD'), ('The rules, and where they come from', 'KM'))


def report_known(store: object) -> str:
    text = '## Known failures and doubts\n'
    for title, prefix in KNOWN_PARTS:
        lines = _take(store, prefix)
        text += '\n### %s\n\n%s' % (title, _bullets(lines) if lines else 'None.\n')
    return text


def report_join(main: str, known: str) -> str:
    head = ('# Business expenses sorted by Schedule C line\n\nEvery line that starts with "- " is a line of the figures sheet, pasted whole. '
            'A sorting made by scripts from the file\'s own categories; not tax advice; nothing is filed.\n')
    return '\n'.join(part.rstrip('\n') + '\n' for part in (head, main, known))


def report_quoted(report: str, store: object) -> dict:
    lines = quoted(after('- ', report), store)
    return {'figures': lines, 'quotes': len(lines)}


def report_gate(report: str, store: object) -> dict:
    """The report is the sheet and nothing else: no digit outside a pasted line; every line of the sheet is in it; and
    every failure and doubt stands under the known failures."""
    pieces = store_pieces(store)
    wrong = []
    pasted = after('- ', report)
    outside = [line for line in report.split('\n') if not line.startswith('- ')]
    with_digit = [line for line in outside if re.search(r'\d', line)]
    if with_digit:
        wrong.append('a figure stands outside a pasted line: ' + with_digit[0][:80])
    if [line for line in pasted if line not in set(pieces.values())]:
        wrong.append('a line marked as pasted is not a line of the figures sheet')
    left_out = [label for label, text in pieces.items() if text not in pasted]
    if left_out:
        wrong.append('lines of the figures sheet are not in the report: ' + ', '.join(left_out[:12]))
    tail = report[report.find('## Known failures and doubts'):] if '## Known failures and doubts' in report else ''
    for label, text in pieces.items():
        if label[:2] in ('SG', 'XR', 'MK', 'KP', 'KD', 'KM') and '- ' + text + '\n' not in tail:
            wrong.append('%s is not under the known failures' % label)
    return {'ok': not wrong, 'wrong': wrong[:20], 'figure_lines_pasted': len(pasted), 'sheet_lines': len(pieces)}


def quotes_gate(files: dict) -> dict:
    total, wrong = 0, []
    for name, data in files.items():
        if not isinstance(data, dict):
            wrong.append(name + ' was not read')
            continue
        for key in ('picks', 'figures', 'rows', 'words', 'part1', 'part2', 'part3'):
            for pick in data.get(key) or []:
                total += 1
                if not isinstance(pick, dict) or str(pick.get('id', '')).startswith('NOT-IN-STORE'):
                    wrong.append('%s holds a quote that is in no store' % name)
    return {'ok': not wrong, 'wrong': wrong, 'quotes': total, 'files': len(files)}


def receipt(report: str, input_check: object, fates_check: object, tallied: object, tied: object, looked: object, figures_check: object,
            report_check: object, quotes_check: object) -> dict:
    """`ready` is computed from the gates. `totals_can_be_relied_on` is "no" while anything is still a person's to
    settle: a suggested or unmapped row, a row that needs a split, a duplicate candidate, a table that differs from the
    verified one or was not verified, a problem in the file, a business that by the file does not file Schedule C."""
    def ok(value: object) -> bool:
        return isinstance(value, dict) and value.get('ok') is True
    ran = isinstance(tallied, dict) and tallied.get('ran') == 'yes'
    gates = {'fates': ok(fates_check), 'tie': ok(tied), 'figures': ok(figures_check), 'report': ok(report_check), 'quotes': ok(quotes_check)}
    known = {'input_problems': (input_check or {}).get('problem_count', 0)}
    known.update(tallied['known'] if ran else {})
    known.update(looks_that_disagree=(looked or {}).get('disagree', 0), rows_not_asked_about=len((looked or {}).get('not_asked') or []),
                 file_not_usable=0 if ran else 1)
    informational = ('flagged_assets', 'income_rows_in_the_file', 'looks_that_disagree', 'rows_not_asked_about')
    blocked = [name for name, count in known.items() if count and name not in informational]
    totals = tallied['totals'] if ran else {}
    return {'ready': all(gates.values()), 'auto_file': False, 'gates': gates, 'totals_can_be_relied_on': 'no' if blocked or not ran else 'yes',
            'blocked_by': blocked, 'rows_in_file': (fates_check or {}).get('rows', 0), 'rows_on_lines': totals.get('rows_on_lines', 0),
            'confirmed_full': totals.get('full', money(0)), 'confirmed_deductible': totals.get('deductible', money(0)),
            'quotes_held_to_a_store': (quotes_check or {}).get('quotes', 0), 'known_failures': known,
            'known_failure_count': sum(known.values()), 'word_count': len(report.split()),
            'summary': 'Expenses sorted by Schedule C line; totals can be relied on: %s. Not tax advice; nothing is filed.'
                       % ('no' if blocked or not ran else 'yes')}


# ---- dispatch ------------------------------------------------------------------------------------------------

STARTER = 'in/expenses.json'
FIG_FILES = ['out/fig-totals.md', 'out/fig-lines.md', 'out/fig-suggested.md', 'out/fig-rows.md', 'out/fig-marks.md', 'out/fig-known.md']
KIT_NUMBERS = range(1, KITS + 1)


def run(station: str, root) -> str:
    root = Path(root)
    station = station or ''

    def text(path: str) -> str:
        return (root / path).read_text(encoding='utf-8')

    def raw(path: str) -> bytes:
        return (root / path).read_bytes()

    def data(path: str) -> object:
        try:
            return json.loads(text(path))
        except ValueError:
            return None

    def dump(value: dict) -> str:
        return json.dumps(value, indent=1, ensure_ascii=False) + '\n'

    def numbered(pattern: str) -> list:
        return [pattern % number for number in range(1, SLOTS + 1)]

    def collected(look: str) -> dict:
        return {'says': data('out/said-%s.json' % look), 'kits': [data('out/picks-%s%d.json' % (look, kit)) for kit in KIT_NUMBERS],
                'best': data('out/chose-%s.json' % look)}

    if station == 'tx-check-input':
        return dump(check_input(raw(STARTER)))
    if station == 'tx-table':
        return dump(table(raw(STARTER), data('out/input-check.json')))
    if re.fullmatch(r'tx-kit-[ab][1-3]', station):
        return kit_md(data('out/table.json'), station[-2], int(station[-1]))
    if station == 'tx-sort':
        return dump(sort_rows(raw(STARTER), data('out/input-check.json'), data('out/table.json')))
    if station == 'tx-rows':
        return rows_md(data('out/sorted.json'))
    if station == 'tx-words':
        return words_md(data('out/sorted.json'))
    if re.fullmatch(r'tx-(kit-[ab][1-3]|rows|words|figures)-store', station):
        name = station[3:-6]
        return make_store(raw('out/%s.md' % name), read_labelled(text('out/%s.md' % name)), 'out/%s.md' % name)
    if re.fullmatch(r'tx-row-slot-\d\d', station):
        return row_slot(int(station[-2:]), data('out/rows-store.json'), data('out/words-store.json'))
    if re.fullmatch(r'tx-blind-slot-\d\d', station):
        return blind_slot(int(station[-2:]), data('out/rows-store.json'))
    if re.fullmatch(r'tx-ask-[ab]-\d\d', station):
        look, slot = station[7], station[-2:]
        return ask_slot(look, text('out/%s-slot-%s.md' % ('row' if look == 'a' else 'blind', slot)), data('out/says-%s-%s.json' % (look, slot)))
    if re.fullmatch(r'tx-final-[ab]-\d\d', station):
        look, slot = station[9], station[-2:]
        return final_slot(look, text('out/ask-%s-%s.md' % (look, slot)), [data('out/pick-%s%d-%s.json' % (look, kit, slot)) for kit in KIT_NUMBERS],
                          [data('out/kit-%s%d-store.json' % (look, kit)) for kit in KIT_NUMBERS])
    if station == 'tx-asks-a-quoted':
        return dump(slots_quoted([text(path) for path in numbered('out/ask-a-%02d.md')], data('out/rows-store.json'), data('out/words-store.json')))
    if station == 'tx-asks-b-quoted':
        return dump(blinds_quoted([text(path) for path in numbered('out/ask-b-%02d.md')], data('out/rows-store.json')))
    if re.fullmatch(r'tx-finals-[ab]-quoted', station):
        look = station[10]
        return dump(finals_quoted([text(path) for path in numbered('out/final-' + look + '-%02d.md')], data('out/rows-store.json'),
                                  data('out/words-store.json') if look == 'a' else None,
                                  [data('out/kit-%s%d-store.json' % (look, kit)) for kit in KIT_NUMBERS]))
    if re.fullmatch(r'tx-(says|best)-[ab]', station):
        kind, look = station[3:7], station[-1]
        answers = [data(path) for path in numbered('out/' + kind + '-' + look + '-%02d.json')]
        return dump((collect_says if kind == 'says' else collect_best)(answers, data('out/rows-store.json'), look))
    if station == 'tx-slots-quoted':
        return dump(slots_quoted([text(path) for path in numbered('out/row-slot-%02d.md')], data('out/rows-store.json'), data('out/words-store.json')))
    if station == 'tx-blinds-quoted':
        return dump(blinds_quoted([text(path) for path in numbered('out/blind-slot-%02d.md')], data('out/rows-store.json')))
    if re.fullmatch(r'tx-picks-[ab][1-3]', station):
        kit = station[-2:]
        return dump(collect_picks([data(path) for path in numbered('out/pick-' + kit + '-%02d.json')], data('out/rows-store.json'),
                                  data('out/table.json'), kit[0], int(kit[1])))
    if station == 'tx-looks':
        return dump(looks(collected('a'), collected('b'), data('out/sorted.json'), data('out/table.json')))
    if station == 'tx-fates':
        return dump(fates(data('out/sorted.json'), data('out/looks.json')))
    if station == 'tx-fates-gate':
        return dump(fates_gate(raw(STARTER), data('out/table.json'), data('out/fates.json'), collected('a'), collected('b')))
    if station == 'tx-tally':
        return dump(tally(data('out/table.json'), data('out/fates.json')))
    if station == 'tx-export':
        return export(data('out/fates.json'))
    if station == 'tx-summary':
        return summary(data('out/tally.json'))
    if station == 'tx-tie':
        return dump(tie(data('out/table.json'), data('out/tally.json'), text('out/expenses-sorted.csv'), text('out/schedule-c-summary.csv')))
    if station == 'tx-fig-totals':
        return fig_totals(data('out/table.json'), data('out/fates-check.json'), data('out/tally.json'))
    if station == 'tx-fig-lines':
        return fig_lines(data('out/tally.json'))
    if station == 'tx-fig-suggested':
        return fig_suggested(data('out/table.json'), data('out/fates.json'))
    if station == 'tx-fig-rows':
        return fig_rows(data('out/table.json'), data('out/fates.json'))
    if station == 'tx-fig-marks':
        return fig_marks(data('out/table.json'), data('out/sorted.json'), data('out/looks.json'))
    if station == 'tx-fig-known':
        return fig_known(data('out/input-check.json'), data('out/table.json'), data('out/fates.json'), data('out/tally.json'))
    if station == 'tx-figures-sheet':
        return figures_sheet([text(path) for path in FIG_FILES])
    if station == 'tx-figures-quoted':
        picks = [{'id': label, 'text': line} for label, line in read_labelled(text('out/figures.md'))]
        return dump({'picks': picks, 'quotes': len(picks)})
    if station == 'tx-figures-gate':
        bundle, _error = load(raw(STARTER))
        check, tabled, fated, looked = data('out/input-check.json'), data('out/table.json'), data('out/fates.json'), data('out/looks.json')
        return dump(figures_gate(text('out/figures.md'), [bundle, check, tabled, fated, data('out/fates-check.json'), data('out/tally.json'),
                                                          looked, FIXED_NUMBERS],
                                 expected_counts(check, tabled, fated, looked)))
    if station == 'tx-report-main':
        return report_main(data('out/figures-store.json'))
    if station == 'tx-report-known':
        return report_known(data('out/figures-store.json'))
    if station == 'tx-report-join':
        return report_join(text('out/report-main.md'), text('out/report-known.md'))
    if station == 'tx-report-quoted':
        return dump(report_quoted(text('out/report.md'), data('out/figures-store.json')))
    if station == 'tx-report-gate':
        return dump(report_gate(text('out/report.md'), data('out/figures-store.json')))
    if station == 'tx-quotes-gate':
        return dump(quotes_gate({name: data('out/%s.json' % name) for name in (
            'figures-quoted', 'slots-quoted', 'blinds-quoted', 'asks-a-quoted', 'asks-b-quoted', 'finals-a-quoted', 'finals-b-quoted', 'report-quoted')}))
    if station == 'tx-receipt':
        return dump(receipt(text('out/report.md'), data('out/input-check.json'), data('out/fates-check.json'), data('out/tally.json'),
                            data('out/tie.json'), data('out/looks.json'), data('out/figures-check.json'), data('out/report-check.json'),
                            data('out/quotes-check.json')))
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
    out_file.write_text(wrote, encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
