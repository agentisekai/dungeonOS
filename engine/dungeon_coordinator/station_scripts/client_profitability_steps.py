"""Offline deterministic steps of the Client Profitability level. One file, all its script rooms; no model.
Converted 2026-11-29 from openaccountant/skills, business/client-profitability (MIT; see CREDITS.md). That skill has
no script: it describes a spreadsheet. Everything it computes is a script room here. A model is asked one small
question per name that is not in the client list ("which client of the list is this, if any?"), and its answer is
only ever a mark: nothing is merged on a model's word. No model ranks, judges or advises.
Owner (2026-11-29): "we want quotes that are accurate numbers that are right and failures known".
  numbers right     every income, cost and hours row gets exactly one fate and the fates add up to the file; every
                    figure per client is computed twice by different code (cp-tally, cp-overhead, cp-rank and
                    cp-low-margin from the fated rows in whole cents; cp-tie from the export alone in fractions)
  quotes accurate   every line of the report is a line of the figures sheet pasted by id under the quote lock
  failures known    rows with no client, names that are not in the list, overhead that could not be allocated, a
                    margin that cannot be computed, hours with no rate, a duplicate: each is a line at the end
Money is decimal, in whole cents (integers); hours in hundredths of an hour. No binary float anywhere.
NOT ADVICE. The level ranks by a stated rule and marks clients below a stated margin. It does not say which client to
drop, where to raise a price or where to sell.
Script rooms ("GENERAL" = nothing about clients in it):
  cp-check-input         is the starter file usable (private rules)
  cp-clients, cp-clients-store       the client list as labelled lines C01.. and as pieces (GENERAL)
  cp-fates               every row: one fate, and whose it is (private rules)
  cp-fates-gate          every row exactly once; the fates add up to the file, per kind of row (GENERAL)
  cp-tally               income, direct costs, direct profit, margin, hours per client (private)
  cp-overhead            overhead allocated by the basis the file states, cents by largest remainder (GENERAL part:
                         allocate(); the rule when no basis is stated is private)
  cp-rank                order by margin, highest first (GENERAL: rank by a ratio)
  cp-low-margin          who is below the mark (GENERAL: below a stated mark)
  cp-export              the counted and overhead rows as a CSV (GENERAL)
  cp-tie                 every figure again from the export alone, by other code; must agree (GENERAL idea)
  cp-table, cp-table-gate   the skill's table as a CSV; every cell held to the tally by other code
  cp-names, cp-names-store  names that are not in the list as labelled lines N01.. and as pieces (GENERAL)
  cp-name-slot-01..06    slot k of n (GENERAL)
  cp-name-slots-quoted   read the slots back as quotes (GENERAL)
  cp-suggestions         collect the picks; a pick is only a mark; what the figures would be if it were right
  cp-fig-*               one labelled line per figure (private wording)
  cp-figures-sheet, cp-figures-store, cp-figures-quoted, cp-figures-gate   (GENERAL; the gate compares decimals exactly)
  cp-report-main, cp-report-known, cp-report-join, cp-report-quoted, cp-report-gate   paste by id, read back (GENERAL)
  cp-quotes-gate, cp-receipt     (GENERAL frames)
"""

from __future__ import annotations

import csv
import datetime
import hashlib
import io
import json
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

NAME_SLOTS = 6
EMPTY_SLOT = 'EMPTY-SLOT'
NO_NAME = '{"same": "no-such-name"}'
OVERHEAD_TAGS = ('general', 'overhead')
BASES = ('revenue share', 'none')
SKILL_LOW_MARGIN = 20          # the skill: "Flag clients with margins below 20%"
FATES = ('counted', 'overhead', 'unassigned', 'outside-period', 'excluded')
KINDS = (('income', 'income', 'amount'), ('cost', 'costs', 'amount'), ('hours', 'hours', 'hours'))
GENERIC_WORDS = {'llc', 'inc', 'co', 'corp', 'company', 'the', 'and', 'of', 'ltd', 'llp', 'job', 'project', 'house', 'residence'}
LIMIT = Decimal(10) ** 10      # an amount or a number of hours beyond this is not believed



# ---- general parts (as in contractor_steps.py, copied because a script room is one file) -----------------------------


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()



def money(amount_cents: int) -> str:
    sign = '-' if amount_cents < 0 else ''
    whole, part = divmod(abs(amount_cents), 100)
    return '%s$%s.%02d' % (sign, format(whole, ','), part)



def plain(units: int) -> str:
    """Hundredths as a plain decimal text: 1234 -> 12.34. For hours, and for money kept as text in a JSON file."""
    sign = '-' if units < 0 else ''
    whole, part = divmod(abs(units), 100)
    return '%s%d.%02d' % (sign, whole, part)



def labelled(prefix: str, texts: list) -> str:
    lines = ['%s%02d: %s' % (prefix, n, ' '.join(str(text).split())) for n, text in enumerate(texts, 1)]
    return '\n'.join(lines) + '\n' if lines else ''



def read_labelled(text: str) -> list:
    return re.findall(r'(?m)^([A-Z]{1,4}\d{1,4}): (.*)$', text)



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



def norm(name: object) -> str:
    """A name for matching: lower case, letters and digits only, single spaces."""
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', str(name).lower()).split())



def _words(name: str) -> set:
    return {word for word in norm(name).split() if len(word) >= 3 and word not in GENERIC_WORDS}



def _n(count: int, word: str) -> str:
    return '%d %s%s' % (count, word, '' if count == 1 else 's')



# ---- general parts written for this level (candidates for the library) ---------------------------------------------


def is_num(value: object) -> bool:
    """A JSON number read as an int or a Decimal (never a float), finite and of a believable size."""
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        return False
    return not (isinstance(value, Decimal) and not value.is_finite()) and abs(Decimal(value)) < LIMIT



def to_units(value: object) -> tuple:
    """(hundredths as an integer, half up; whether the value was exact to two places)."""
    scaled = Decimal(value) * 100
    whole = scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return int(whole), whole == scaled



def percent_tenths(part: int, whole: int) -> int:
    """part / whole as a percentage in tenths of a percent, halves away from zero. The one rounding rule for a margin."""
    return int((Decimal(part) * 1000 / Decimal(whole)).quantize(Decimal(1), rounding=ROUND_HALF_UP))



def tenths_text(tenths: int) -> str:
    return '%s%d.%d' % ('-' if tenths < 0 else '', abs(tenths) // 10, abs(tenths) % 10)



def ratio_cents(part_cents: int, hundredths: int) -> int:
    """Cents per one whole unit (per hour), half up."""
    return int((Decimal(part_cents) * 100 / Decimal(hundredths)).quantize(Decimal(1), rounding=ROUND_HALF_UP))



def allocate(total: int, weights: list) -> list:
    """Split `total` (whole cents) in proportion to non-negative integer weights so the parts add up to the total
    exactly: each part is rounded down, then the cents left over go one each to the largest remainders (ties: the
    earlier one). Integers only."""
    base = sum(weights)
    if base <= 0 or any(weight < 0 for weight in weights):
        raise ValueError('nothing to allocate by')
    sign, amount = (-1 if total < 0 else 1), abs(total)
    parts = [amount * weight // base for weight in weights]
    remainders = [amount * weight % base for weight in weights]
    for index in sorted(range(len(weights)), key=lambda at: (-remainders[at], at))[:amount - sum(parts)]:
        parts[index] += 1
    return [sign * part for part in parts]



_NUMBER = re.compile(r'(?<![A-Za-z\d-])[-+]?\$?\d[\d,]*(?:\.\d+)?%?')



def _tokens(text: str) -> list:
    """Every number written in a text, as an exact Decimal. Not read out of a word, nor out of the later parts of a date."""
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
        if not (isinstance(value, Decimal) and not value.is_finite()):
            into.add(Decimal(value))
    elif isinstance(value, str):
        into.update(_tokens(value))
    elif isinstance(value, dict):
        into.add(Decimal(len(value)))
        for key, inner in value.items():
            _source_numbers(key, into)
            _source_numbers(inner, into)
    elif isinstance(value, list):
        into.add(Decimal(len(value)))
        for inner in value:
            _source_numbers(inner, into)



def figures_gate(sheet: str, sources: list, counts: dict) -> dict:
    """No figure without a source: every number written on the sheet equals, exactly, a number held by one of the
    source files (amounts are kept there as decimal texts). And the sheet has one line per thing. Decimals, no slack."""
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



# ---- the starter file -------------------------------------------------------------------------------------------


def load(raw: bytes) -> tuple:
    try:
        data = json.loads(raw.decode('utf-8'), parse_float=Decimal, parse_constant=lambda name: name)
    except (ValueError, UnicodeDecodeError, InvalidOperation) as error:
        return None, 'the starter file is not JSON: %s' % str(error)[:120]
    if not isinstance(data, dict):
        return None, 'the starter file is not one JSON object'
    return data, ''



def _date(value: object):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        return None



def _name(value: object) -> str:
    return ' '.join(value.split()) if isinstance(value, str) else ''



def settings(data: dict) -> dict:
    """The two settings of the file: the basis overhead is allocated by, and the margin below which a client is marked."""
    given = data.get('settings') if isinstance(data.get('settings'), dict) else {}
    stated = given.get('overhead_allocation')
    if stated is None:
        basis, origin = 'none', 'the file states no allocation basis'
    elif isinstance(stated, str) and norm(stated) in BASES:
        basis, origin = norm(stated), 'stated in the file'
    else:
        basis, origin = 'none', 'the file states a basis this level does not know'
    mark = given.get('low_margin_percent')
    if is_num(mark) and 0 < Decimal(mark) < 100:
        mark_text, mark_origin = format(Decimal(mark).normalize(), 'f'), 'stated in the file'
    else:
        mark_text, mark_origin = str(SKILL_LOW_MARGIN), "the skill's figure"
    return {'basis': basis, 'basis_origin': origin, 'low_margin': mark_text, 'low_margin_origin': mark_origin}



def client_index(data: dict) -> dict:
    """{normalised name or alias: client label}."""
    index: dict = {}
    for number, client in enumerate(data.get('clients') or [], 1):
        for name in [client.get('name')] + list(client.get('aliases') or []):
            if isinstance(name, str) and norm(name):
                index.setdefault(norm(name), 'C%02d' % number)
    return index



def check_input(raw: bytes) -> dict:
    data, error = load(raw)
    problems: list = []
    def problem(where: str, kind: str, detail: str) -> None:
        problems.append({'where': where, 'kind': kind, 'detail': detail})
    if data is None:
        problem('file', 'unreadable', error)
        return {'readable': False, 'usable': False, 'problems': problems, 'problem_count': 1}
    usable = True
    period = data.get('period') if isinstance(data.get('period'), dict) else {}
    start, end = _date(period.get('from')), _date(period.get('to'))
    if start is None or end is None or start > end:
        usable = False
        problem('period', 'missing', 'the period needs a from and a to, written YYYY-MM-DD, the from not after the to')
    clients = data.get('clients')
    if not isinstance(clients, list) or not all(isinstance(client, dict) and isinstance(client.get('name'), str) and norm(client['name'])
                                                for client in clients):
        usable = False
        problem('clients', 'missing', 'clients must be a list, each with a name')
        clients = []
    seen: dict = {}
    for number, client in enumerate(clients, 1):
        where = 'clients[%d] %s' % (number, _name(client['name']))
        for name in [client['name']] + [alias for alias in client.get('aliases') or [] if isinstance(alias, str)]:
            if norm(name) in OVERHEAD_TAGS:
                usable = False
                problem(where, 'reserved', 'the name %s is the tag for overhead and cannot be a client' % json.dumps(name))
            if norm(name) in seen and seen[norm(name)] != number:
                usable = False
                problem(where, 'duplicate', 'the name %s is also used by client %d; a row could not be told apart' % (json.dumps(name), seen[norm(name)]))
            if norm(name):
                seen[norm(name)] = number
    rows = 0
    for kind, key, field in KINDS:
        entries = data.get(key)
        if entries is None and kind == 'hours':
            continue
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            usable = False
            problem(key, 'missing', '%s must be a list of rows' % key)
            continue
        rows += len(entries) if kind != 'hours' else 0
        for number, entry in enumerate(entries, 1):
            where = '%s[%d]' % (key, number)
            if _date(entry.get('date')) is None:
                usable = False
                problem(where, 'bad-date', 'the date must be a real date written YYYY-MM-DD')
            if not is_num(entry.get(field)):
                usable = False
                problem(where, 'not-a-number', 'the %s is not a number' % field)
            else:
                units, exact = to_units(entry[field])
                if not exact:
                    problem(where, 'rounded', 'the %s %s has more than two decimal places; rounded half up to %s' % (field, entry[field], plain(units)))
                if units == 0:
                    problem(where, 'zero', 'the %s is 0' % field)
                if kind == 'hours' and units < 0:
                    usable = False
                    problem(where, 'negative', 'hours cannot be negative')
            if entry.get('client') is not None and not isinstance(entry.get('client'), str):
                usable = False
                problem(where, 'bad-client', 'the client must be a text')
            if kind == 'hours' and entry.get('rate') is not None:
                if not is_num(entry['rate']) or entry['rate'] < 0:
                    usable = False
                    problem(where, 'not-a-number', 'the rate is not a number of zero or more')
                elif not to_units(entry['rate'])[1]:
                    problem(where, 'rounded', 'the rate %s has more than two decimal places; rounded half up' % entry['rate'])
            if entry.get('exclude') is not None and not (isinstance(entry['exclude'], str) and entry['exclude'].strip()):
                problem(where, 'bad-exclude', 'exclude must be the reason, as a text; the row was NOT excluded')
    if usable and rows == 0:
        usable = False
        problem('income and costs', 'missing', 'the file holds no income row and no cost row')
    given = data.get('settings') if isinstance(data.get('settings'), dict) else {}
    chosen = settings(data)
    if given.get('overhead_allocation') is not None and chosen['basis_origin'] != 'stated in the file':
        problem('settings.overhead_allocation', 'not-known', 'the allocation basis %s is not one of: %s; overhead is left unallocated'
                % (json.dumps(given.get('overhead_allocation'), default=str), ', '.join(BASES)))
    if given.get('low_margin_percent') is not None and chosen['low_margin_origin'] != 'stated in the file':
        problem('settings.low_margin_percent', 'not-known', "the low-margin mark must be a number between 0 and 100; the skill's figure is used")
    return {'readable': True, 'usable': usable, 'problems': problems, 'problem_count': len(problems), 'clients': len(clients)}



# ---- clients as pieces -------------------------------------------------------------------------------------------


def client_lines(raw: bytes) -> str:
    data, _error = load(raw)
    names = [client['name'] for client in (data or {}).get('clients') or [] if isinstance(client, dict) and isinstance(client.get('name'), str)]
    return labelled('C', names) or 'C00: (no clients are listed)\n'



# ---- fates: every row exactly one --------------------------------------------------------------------------------


def fates(raw: bytes, input_check: object) -> dict:
    """One fate per income, cost and hours row, by these rules in this order: the file excludes it and says why;
    dated outside the period; a cost or hours row tagged General or Overhead, or with no client (the skill: what cannot
    be tied to a client is overhead); the client is on the list (by name or alias; case and punctuation ignored):
    counted; anything else is unassigned and stays in no client's figures."""
    data, _error = load(raw)
    if not isinstance(input_check, dict) or not input_check.get('usable') or data is None:
        return {'ran': 'no', 'rows': [], 'why': 'the starter file is not usable'}
    index = client_index(data)
    start, end = data['period']['from'], data['period']['to']
    rows = []
    for kind, key, field in KINDS:
        for number, entry in enumerate(data.get(key) or [], 1):
            named, units = _name(entry.get('client')), to_units(entry[field])[0]
            key_name, owner, reason = norm(named), '', ''
            if isinstance(entry.get('exclude'), str) and entry['exclude'].strip():
                fate, reason = 'excluded', ' '.join(entry['exclude'].split())
            elif not start <= entry['date'] <= end:
                fate = 'outside-period'
            elif kind != 'income' and (not key_name or key_name in OVERHEAD_TAGS):
                fate, owner, reason = 'overhead', 'OVERHEAD', 'tagged' if key_name else 'no client named'
            elif key_name in index:
                fate, owner = 'counted', index[key_name]
            elif key_name and key_name not in OVERHEAD_TAGS:
                fate, owner, reason = 'unassigned', 'UNLISTED:' + key_name, 'not in the client list'
            else:
                fate, owner, reason = 'unassigned', 'NONAME', 'income tagged as overhead' if key_name else 'no client named'
            row = {'kind': kind, 'row': number, 'date': entry['date'], 'named': named, 'owner': owner, 'fate': fate, 'units': units,
                   'text': plain(units), 'reason': reason}
            if kind == 'hours':
                rated = entry.get('rate') is not None
                rate = to_units(entry['rate'])[0] if rated else 0
                labour = int((Decimal(units) * rate / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)) if rated else 0
                row.update(rated='yes' if rated else 'no', rate_cents=rate, rate=plain(rate), labour_cents=labour)
            rows.append(row)
    return {'ran': 'yes', 'rows': rows}



def fates_gate(raw: bytes, fated: object) -> dict:
    """Every row of the file has exactly one row and one fate here, and the fates add up to the file: income and costs to
    the cent, hours to the hundredth. The file is totalled here again, from the file."""
    data, _error = load(raw)
    if not isinstance(fated, dict) or fated.get('ran') != 'yes':
        return {'ok': True, 'ran': 'no', 'wrong': [], 'kinds': {}}
    wrong, kinds = [], {}
    clients = len(data.get('clients') or [])
    for kind, key, field in KINDS:
        entries = data.get(key) or []
        rows = [row for row in fated['rows'] if row.get('kind') == kind]
        if [row.get('row') for row in rows] != list(range(1, len(entries) + 1)):
            wrong.append('%s: the rows are not the rows of the file, each once, in order' % key)
        total = Decimal(0)
        for entry in entries:
            total += (Decimal(entry[field]) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        by_fate = {}
        for fate in FATES:
            chosen = [row for row in rows if row.get('fate') == fate]
            units = sum(row['units'] for row in chosen)
            by_fate[fate] = {'rows': len(chosen), 'units': units, 'text': plain(units)}
        if sum(part['rows'] for part in by_fate.values()) != len(entries) or sum(part['units'] for part in by_fate.values()) != int(total):
            wrong.append('%s: the fates do not add up to the file' % key)
        if kind == 'income' and by_fate['overhead']['rows']:
            wrong.append('income cannot be overhead')
        for row in rows:
            if row.get('fate') == 'counted' and not (re.fullmatch(r'C\d{2,}', str(row.get('owner'))) and 1 <= int(row['owner'][1:]) <= clients):
                wrong.append('%s row %s is counted for a client that is not on the list' % (key, row.get('row')))
            if row.get('fate') == 'excluded' and not row.get('reason'):
                wrong.append('%s row %s is excluded without a reason' % (key, row.get('row')))
        kinds[kind] = {'rows': len(entries), 'units': int(total), 'text': plain(int(total)), 'by_fate': by_fate}
    return {'ok': not wrong, 'ran': 'yes', 'wrong': wrong, 'kinds': kinds}



# ---- the tally: direct figures per client ------------------------------------------------------------------------


def _margin(profit: int, income: int) -> tuple:
    """(text or '', why it is not computable or ''). A margin exists only on income above zero; it is never 0% by default."""
    if income > 0:
        return tenths_text(percent_tenths(profit, income)), ''
    return '', 'no income' if income == 0 else 'income is negative'



def tally(raw: bytes, fated: object) -> dict:
    """Per client on the list: income, direct costs, direct profit, direct margin, hours, labour at the file's rates.
    And what stayed outside every client: overhead, unassigned rows by name, rows outside the period, excluded rows."""
    data, _error = load(raw)
    if not isinstance(fated, dict) or fated.get('ran') != 'yes':
        return {'ran': 'no', 'clients': []}
    rows = fated['rows']
    def part(chosen: list) -> dict:
        units = sum(row['units'] for row in chosen)
        return {'rows': len(chosen), 'units': units, 'text': plain(units)}
    clients = []
    for number, client in enumerate(data['clients'], 1):
        label = 'C%02d' % number
        mine = [row for row in rows if row['fate'] == 'counted' and row['owner'] == label]
        income, costs, hours = ([row for row in mine if row['kind'] == kind] for kind in ('income', 'cost', 'hours'))
        income_cents, cost_cents = sum(row['units'] for row in income), sum(row['units'] for row in costs)
        hundredths = sum(row['units'] for row in hours)
        profit = income_cents - cost_cents
        margin, why = _margin(profit, income_cents)
        rated = [row for row in hours if row['rated'] == 'yes']
        labour = sum(row['labour_cents'] for row in rated)
        unrated = hundredths - sum(row['units'] for row in rated)
        flags = []
        if not mine:
            flags.append('no row in the period')
        elif income_cents == 0 and cost_cents:
            flags.append('costs and no income in the period: the margin cannot be computed')
        elif income_cents <= 0:
            flags.append('income is zero or negative: the margin cannot be computed')
        if unrated:
            flags.append('%s hours have no rate and are not costed' % plain(unrated))
        for kind_rows, word in ((income, 'income'), (costs, 'cost')):
            pairs = [(row['date'], row['units']) for row in kind_rows]
            if any(pairs.count(pair) > 1 for pair in pairs):
                flags.append('the same date and amount more than once among its %s rows' % word)
        entry = {'id': label, 'name': _name(client['name']), 'income_rows': len(income), 'income_cents': income_cents, 'income': plain(income_cents),
                 'refunds': part([row for row in income if row['units'] < 0]), 'cost_rows': len(costs), 'cost_cents': cost_cents,
                 'costs': plain(cost_cents), 'credits': part([row for row in costs if row['units'] < 0]),
                 'direct_profit_cents': profit, 'direct_profit': plain(profit), 'direct_margin': margin, 'margin_not_computable': why,
                 'hours_rows': len(hours), 'hundredths': hundredths, 'hours': plain(hundredths), 'rated_hundredths': hundredths - unrated,
                 'rated_hours': plain(hundredths - unrated), 'unrated_hundredths': unrated, 'unrated_hours': plain(unrated),
                 'labour_cents': labour, 'labour': plain(labour), 'after_labour_cents': profit - labour, 'after_labour': plain(profit - labour),
                 'flags': flags}
        if hundredths > 0:
            entry['per_hour_cents'] = ratio_cents(profit, hundredths)
            entry['per_hour'] = plain(entry['per_hour_cents'])
        clients.append(entry)
    income_all, cost_all = sum(entry['income_cents'] for entry in clients), sum(entry['cost_cents'] for entry in clients)
    margin, why = _margin(income_all - cost_all, income_all)
    unlisted: list = []
    for row in rows:
        if row['fate'] == 'unassigned' and row['owner'].startswith('UNLISTED:'):
            found = [entry for entry in unlisted if entry['key'] == row['owner']]
            if not found:
                found = [{'key': row['owner'], 'name': row['named'], 'income': part([]), 'cost': part([]), 'hours': part([])}]
                unlisted.append(found[0])
            slot = found[0][row['kind']]
            slot.update(rows=slot['rows'] + 1, units=slot['units'] + row['units'])
            slot['text'] = plain(slot['units'])
    overhead_rows = [row for row in rows if row['fate'] == 'overhead']
    totals = {'clients': len(clients), 'income_cents': income_all, 'income': plain(income_all), 'cost_cents': cost_all, 'costs': plain(cost_all),
              'income_rows': sum(entry['income_rows'] for entry in clients), 'cost_rows': sum(entry['cost_rows'] for entry in clients),
              'refunds': part([row for row in rows if row['fate'] == 'counted' and row['kind'] == 'income' and row['units'] < 0]),
              'credits': part([row for row in rows if row['fate'] == 'counted' and row['kind'] == 'cost' and row['units'] < 0]),
              'direct_profit_cents': income_all - cost_all, 'direct_profit': plain(income_all - cost_all), 'direct_margin': margin,
              'margin_not_computable': why, 'hundredths': sum(entry['hundredths'] for entry in clients),
              'hours': plain(sum(entry['hundredths'] for entry in clients)),
              'unrated_hours_rows': sum(1 for row in rows if row['fate'] == 'counted' and row['kind'] == 'hours' and row['rated'] == 'no')}
    return {'ran': 'yes', 'business': _name(data.get('business')), 'period': {'from': data['period']['from'], 'to': data['period']['to']},
            'settings': settings(data), 'clients': clients, 'totals': totals, 'unlisted': unlisted,
            'noname': [{'kind': row['kind'], 'row': row['row'], 'units': row['units'], 'text': row['text'], 'reason': row['reason']}
                       for row in rows if row['fate'] == 'unassigned' and row['owner'] == 'NONAME'],
            'overhead': {'cost': part([row for row in overhead_rows if row['kind'] == 'cost']),
                         'hours': part([row for row in overhead_rows if row['kind'] == 'hours']),
                         'cost_rows_with_no_client': sum(1 for row in overhead_rows if row['kind'] == 'cost' and row['reason'] == 'no client named')},
            'outside': {kind: part([row for row in rows if row['fate'] == 'outside-period' and row['kind'] == kind]) for kind, _k, _f in KINDS},
            'excluded': [{'kind': row['kind'], 'row': row['row'], 'units': row['units'], 'text': row['text'], 'reason': row['reason']}
                         for row in rows if row['fate'] == 'excluded']}



def overhead(tallied: object) -> dict:
    """The skill: Client Overhead = Total Overhead * (Client Revenue / Total Revenue). Done only when the file states
    that basis ("revenue share"). The base is the income counted for clients with income above zero; cents by largest
    remainder so the parts add up to the overhead. Otherwise overhead stays unallocated and nothing after it is given."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return {'ran': 'no', 'allocated': 'no', 'rows': []}
    total = tallied['overhead']['cost']['units']
    chosen = tallied['settings']
    weights = [max(entry['income_cents'], 0) for entry in tallied['clients']]
    out = {'ran': 'yes', 'basis': chosen['basis'], 'basis_origin': chosen['basis_origin'], 'overhead_cents': total, 'overhead': plain(total),
           'overhead_rows': tallied['overhead']['cost']['rows'], 'base_cents': sum(weights), 'base': plain(sum(weights)), 'rows': []}
    if chosen['basis'] != 'revenue share':
        return dict(out, allocated='no', why_not=chosen['basis_origin'] if chosen['basis_origin'] != 'stated in the file' else 'the file says the basis is none')
    if sum(weights) <= 0:
        return dict(out, allocated='no', why_not='no client has income to share by')
    parts = allocate(total, weights)
    for entry, share in zip(tallied['clients'], parts):
        profit = entry['direct_profit_cents'] - share
        margin, why = _margin(profit, entry['income_cents'])
        row = {'id': entry['id'], 'name': entry['name'], 'allocated_cents': share, 'allocated': plain(share), 'profit_cents': profit,
               'profit': plain(profit), 'margin': margin, 'margin_not_computable': why}
        if entry['hundredths'] > 0:
            row['per_hour_cents'] = ratio_cents(profit, entry['hundredths'])
            row['per_hour'] = plain(row['per_hour_cents'])
        out['rows'].append(row)
    profit_all = tallied['totals']['direct_profit_cents'] - total
    margin, why = _margin(profit_all, tallied['totals']['income_cents'])
    return dict(out, allocated='yes', allocated_cents=sum(parts), allocated_total=plain(sum(parts)), profit_cents=profit_all,
                profit=plain(profit_all), margin=margin, margin_not_computable=why)



def _basis_rows(tallied: dict, shared: dict) -> tuple:
    """(what the margin is on, [(id, name, profit cents, income cents, margin text, why not)]): after overhead when it
    was allocated, the direct margin when it was not."""
    if isinstance(shared, dict) and shared.get('allocated') == 'yes':
        after = {row['id']: row for row in shared['rows']}
        return 'margin after overhead', [(entry['id'], entry['name'], after[entry['id']]['profit_cents'], entry['income_cents'],
                                          after[entry['id']]['margin'], after[entry['id']]['margin_not_computable']) for entry in tallied['clients']]
    return 'direct margin', [(entry['id'], entry['name'], entry['direct_profit_cents'], entry['income_cents'], entry['direct_margin'],
                              entry['margin_not_computable']) for entry in tallied['clients']]



def rank(tallied: object, shared: object) -> dict:
    """The skill: "Rank clients by profit margin, not just revenue." Highest margin first, on the exact ratio (not the
    rounded text); equal margins: the larger profit first, then the order of the client list. A client with no
    computable margin is not ranked."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return {'ran': 'no', 'ranked': [], 'unranked': []}
    on, rows = _basis_rows(tallied, shared)
    able = [row for row in rows if row[3] > 0]
    able.sort(key=lambda row: (-Fraction(row[2], row[3]), -row[2], row[0]))
    return {'ran': 'yes', 'on': on,
            'ranked': [{'rank': place, 'id': row[0], 'name': row[1], 'margin': row[4]} for place, row in enumerate(able, 1)],
            'unranked': [{'id': row[0], 'name': row[1], 'why': row[5]} for row in rows if row[3] <= 0]}



def low_margin(tallied: object, shared: object) -> dict:
    """The skill: "Flag clients with margins below 20% as candidates for price renegotiation or scope reduction." The
    mark is the file's when it states one, else the skill's 20. Below means the exact margin is under the mark."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return {'ran': 'no', 'rows': [], 'below': []}
    on, rows = _basis_rows(tallied, shared)
    mark = Decimal(tallied['settings']['low_margin'])
    out = []
    for label, _name_, profit, income, _margin_, _why in rows:
        out.append({'id': label, 'below': 'not computable' if income <= 0 else ('yes' if Decimal(profit) * 100 < mark * income else 'no')})
    return {'ran': 'yes', 'on': on, 'mark': tallied['settings']['low_margin'], 'mark_origin': tallied['settings']['low_margin_origin'],
            'rows': out, 'below': [row['id'] for row in out if row['below'] == 'yes'],
            'below_count': sum(1 for row in out if row['below'] == 'yes'),
            'computable': sum(1 for row in out if row['below'] != 'not computable'),
            'not_computable': sum(1 for row in out if row['below'] == 'not computable')}



def export(fated: object) -> str:
    """Every row that is in some figure: counted for a client, or overhead. One row each, amounts as decimal texts."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['kind', 'row', 'client', 'date', 'amount', 'hours', 'rate', 'fate'])
    rows = [row for row in (fated or {}).get('rows') or [] if row['fate'] in ('counted', 'overhead')]
    for row in rows:
        hours = row['kind'] == 'hours'
        writer.writerow([row['kind'], row['row'], row['owner'], row['date'], '' if hours else row['text'], row['text'] if hours else '',
                         row['rate'] if hours and row['rated'] == 'yes' else '', row['fate']])
    if not rows:
        writer.writerow(['none', '0', '-', '-', '', '', '', '-'])
    return out.getvalue()



def _half_away(value: Fraction) -> int:
    """A fraction to the nearest whole number, halves away from zero. The tie-out's own rounding (no Decimal here)."""
    sign = -1 if value < 0 else 1
    doubled = abs(value) * 2
    return sign * ((doubled.numerator // doubled.denominator + 1) // 2)



def tie(tallied: object, shared: object, ranked: object, low: object, exported: str) -> dict:
    """Every figure again, from the export alone and by other code: grouped by the client column, added as fractions,
    rounded by the tie-out's own rounding, overhead shared by sorting on the fractional parts, the order found by
    comparing each pair. They must equal the tally, the overhead, the rank and the low-margin files exactly."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return {'ok': True, 'ran': 'no', 'checked': 0, 'mismatches': []}
    sums: dict = {}
    for row in csv.DictReader(io.StringIO(exported)):
        if row['kind'] == 'none':
            continue
        mine = sums.setdefault(row['client'], {'income': Fraction(0), 'cost': Fraction(0), 'hours': Fraction(0), 'labour': Fraction(0)})
        if row['kind'] == 'hours':
            mine['hours'] += Fraction(row['hours'])
            if row['rate'] != '':
                mine['labour'] += Fraction(_half_away(Fraction(row['hours']) * Fraction(row['rate']) * 100), 100)
        else:
            mine[row['kind']] += Fraction(row['amount'])
    mismatches, checked = [], 0
    def same(who: str, what: str, mine: object, theirs: object) -> None:
        nonlocal checked
        checked += 1
        if mine != theirs:
            mismatches.append({'who': who, 'figure': what, 'from_export': str(mine), 'level': str(theirs)})
    def pct(profit: Fraction, income: Fraction) -> str:
        if income <= 0:
            return ''
        tenths = _half_away(profit / income * 1000)
        return ('-' if tenths < 0 else '') + '%d.%d' % divmod(abs(tenths), 10)
    zero = {'income': Fraction(0), 'cost': Fraction(0), 'hours': Fraction(0), 'labour': Fraction(0)}
    figures = {}
    for entry in tallied['clients']:
        mine = sums.pop(entry['id'], zero)
        profit = mine['income'] - mine['cost']
        figures[entry['id']] = (mine, profit)
        same(entry['id'], 'income', mine['income'] * 100, entry['income_cents'])
        same(entry['id'], 'direct costs', mine['cost'] * 100, entry['cost_cents'])
        same(entry['id'], 'direct profit', profit * 100, entry['direct_profit_cents'])
        same(entry['id'], 'direct margin', pct(profit, mine['income']), entry['direct_margin'])
        same(entry['id'], 'hours', mine['hours'] * 100, entry['hundredths'])
        same(entry['id'], 'labour', mine['labour'] * 100, entry['labour_cents'])
        same(entry['id'], 'direct profit per hour', _half_away(profit * 100 / mine['hours']) if mine['hours'] > 0 else None, entry.get('per_hour_cents'))
    over = sums.pop('OVERHEAD', zero)
    same('overhead', 'total', over['cost'] * 100, tallied['overhead']['cost']['units'])
    same('overhead', 'hours', over['hours'] * 100, tallied['overhead']['hours']['units'])
    for client in sums:
        mismatches.append({'who': client, 'figure': 'rows in the export for nobody on the list', 'from_export': 'present', 'level': 'absent'})
    income_all = sum(mine['income'] for mine, _profit in figures.values())
    profit_all = sum(profit for _mine, profit in figures.values())
    same('all clients', 'income', income_all * 100, tallied['totals']['income_cents'])
    same('all clients', 'direct profit', profit_all * 100, tallied['totals']['direct_profit_cents'])
    same('all clients', 'direct margin', pct(profit_all, income_all), tallied['totals']['direct_margin'])
    final = {label: (profit, mine['income']) for label, (mine, profit) in figures.items()}
    allocated = isinstance(shared, dict) and shared.get('allocated') == 'yes'
    if allocated:
        base = sum(max(mine['income'], Fraction(0)) for mine, _profit in figures.values())
        exact = {label: over['cost'] * 100 * max(mine['income'], Fraction(0)) / base for label, (mine, _profit) in figures.items()}
        floors = {label: value.numerator // value.denominator for label, value in exact.items()}
        left = int(over['cost'] * 100) - sum(floors.values())
        order = sorted(exact, key=lambda label: (-(exact[label] - floors[label]), label))
        for label in order[:left]:
            floors[label] += 1
        theirs = {row['id']: row for row in shared['rows']}
        for label, (mine, profit) in figures.items():
            after = profit - Fraction(floors[label], 100)
            final[label] = (after, mine['income'])
            same(label, 'allocated overhead', floors[label], theirs[label]['allocated_cents'])
            same(label, 'profit after overhead', after * 100, theirs[label]['profit_cents'])
            same(label, 'margin after overhead', pct(after, mine['income']), theirs[label]['margin'])
            same(label, 'profit after overhead per hour', _half_away(after * 100 / mine['hours']) if mine['hours'] > 0 else None,
                 theirs[label].get('per_hour_cents'))
        same('all clients', 'overhead allocated', sum(floors.values()), shared['allocated_cents'])
        same('all clients', 'profit after overhead', (profit_all - over['cost']) * 100, shared['profit_cents'])
        same('all clients', 'margin after overhead', pct(profit_all - over['cost'], income_all), shared['margin'])
    # the order: nobody ranked lower has a higher margin; everybody with income is ranked once
    places = [row['id'] for row in (ranked or {}).get('ranked') or []]
    same('rank', 'who is ranked', sorted(places), sorted(label for label, (_profit, income) in final.items() if income > 0))
    same('rank', 'the margins shown', [row['margin'] for row in (ranked or {}).get('ranked') or []], [pct(*final[label]) for label in places if label in final])
    for upper, lower in zip(places, places[1:]):
        if upper in final and lower in final:
            same('rank', '%s is not below %s' % (upper, lower), final[upper][0] * final[lower][1] >= final[lower][0] * final[upper][1], True)
    mark = Fraction((low or {}).get('mark') or '0')
    below = sorted(label for label, (profit, income) in final.items() if income > 0 and profit * 100 < mark * income)
    same('low margin', 'who is below the mark', below, sorted((low or {}).get('below') or []))
    same('low margin', 'what the margin is on', (low or {}).get('on'), 'margin after overhead' if allocated else 'direct margin')
    same('rank', 'what the margin is on', (ranked or {}).get('on'), 'margin after overhead' if allocated else 'direct margin')
    return {'ok': not mismatches, 'ran': 'yes', 'checked': checked, 'mismatches': mismatches}



# ---- the skill's table, as a CSV, and its gate ---------------------------------------------------------------------


TABLE_HEAD = ['client', 'income', 'direct_costs', 'overhead_allocated', 'profit', 'margin_percent', 'rank', 'below_mark', 'hours', 'profit_per_hour']



def table(tallied: object, shared: object, ranked: object, low: object) -> str:
    """The table the skill draws (client, revenue, direct costs, overhead allocated, profit, margin) with a TOTAL row,
    as a CSV. Empty cells where a figure does not exist: overhead not allocated, a margin not computable, no hours."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(TABLE_HEAD)
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        writer.writerow(['NOT COMPUTED: the starter file is not usable'] + [''] * (len(TABLE_HEAD) - 1))
        return out.getvalue()
    allocated = shared.get('allocated') == 'yes'
    after = {row['id']: row for row in shared['rows']}
    places = {row['id']: row['rank'] for row in ranked['ranked']}
    below = {row['id']: row['below'] for row in low['rows']}
    for entry in tallied['clients']:
        mine = after.get(entry['id'])
        writer.writerow([entry['name'], entry['income'], entry['costs'], mine['allocated'] if allocated else '',
                         mine['profit'] if allocated else entry['direct_profit'], mine['margin'] if allocated else entry['direct_margin'],
                         places.get(entry['id'], ''), below[entry['id']], entry['hours'],
                         (mine.get('per_hour', '') if allocated else entry.get('per_hour', ''))])
    totals = tallied['totals']
    writer.writerow(['TOTAL', totals['income'], totals['costs'], shared['allocated_total'] if allocated else '',
                     shared['profit'] if allocated else totals['direct_profit'], shared['margin'] if allocated else totals['direct_margin'],
                     '', '', totals['hours'], ''])
    return out.getvalue()



def table_gate(written: str, tallied: object, shared: object, exported: str) -> dict:
    """The table holds one row per client and a TOTAL; in every row profit = income - direct costs - overhead; the
    columns add up to the TOTAL row; and income and direct costs per client equal the export's, added here again."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return {'ok': True, 'ran': 'no', 'wrong': [], 'rows': 0}
    rows = list(csv.DictReader(io.StringIO(written)))
    wrong = []
    if [row['client'] for row in rows] != [entry['name'] for entry in tallied['clients']] + ['TOTAL']:
        wrong.append('the rows are not the clients of the list, in order, and a TOTAL')
        return {'ok': False, 'ran': 'yes', 'wrong': wrong, 'rows': len(rows)}
    sums: dict = {}
    for row in csv.DictReader(io.StringIO(exported)):
        if row['kind'] in ('income', 'cost'):
            sums[(row['client'], row['kind'])] = sums.get((row['client'], row['kind']), Decimal(0)) + Decimal(row['amount'])
    columns = {'income': Decimal(0), 'direct_costs': Decimal(0), 'overhead_allocated': Decimal(0), 'profit': Decimal(0)}
    for entry, row in zip(tallied['clients'], rows):
        share = Decimal(row['overhead_allocated'] or '0')
        if Decimal(row['income']) - Decimal(row['direct_costs']) - share != Decimal(row['profit']):
            wrong.append('%s: profit is not income less direct costs less overhead' % row['client'])
        if Decimal(row['income']) != sums.get((entry['id'], 'income'), Decimal(0)) or Decimal(row['direct_costs']) != sums.get((entry['id'], 'cost'), Decimal(0)):
            wrong.append('%s: income or direct costs differ from the export' % row['client'])
        if (row['margin_percent'] == '') != (Decimal(row['income']) <= 0):
            wrong.append('%s: a margin is given without income, or missing with income' % row['client'])
        for column in columns:
            columns[column] += Decimal(row[column] or '0')
    last = rows[-1]
    for column, total in columns.items():
        if Decimal(last[column] or '0') != total:
            wrong.append('the %s column does not add up to the TOTAL row' % column)
    if (last['overhead_allocated'] == '') != (shared.get('allocated') != 'yes'):
        wrong.append('overhead is shown allocated when it was not, or the other way round')
    return {'ok': not wrong, 'ran': 'yes', 'wrong': wrong, 'rows': len(rows)}



# ---- names not in the list: a model may point at a client; that is a mark ---------------------------------------


def name_lines(tallied: object) -> str:
    names = [entry['name'] for entry in (tallied or {}).get('unlisted') or []]
    return labelled('N', names) or 'N00: (every name in the rows is in the client list)\n'



def name_slot(number: int, names: object, clients: object) -> str:
    labels = [label for label in store_pieces(names) if label != 'N00']
    if number > len(labels):
        return EMPTY_SLOT + '\n' + NO_NAME + '\n'
    if not [label for label in store_pieces(clients) if label != 'C00']:
        return EMPTY_SLOT + '\n{"same": "none"}\n'
    return 'Name: ' + store_pieces(names)[labels[number - 1]] + '\n'



def slots_quoted(slots: list, names: object) -> dict:
    picks = quoted([text for slot in slots for text in after('Name: ', slot)], names)
    return {'picks': picks, 'quotes': len(picks), 'empty_slots': sum(1 for slot in slots if slot.startswith(EMPTY_SLOT))}



def suggestions(tallied: object, names: object, clients: object, answers: list) -> dict:
    """What each room said about one name that is not in the client list. A pick is only a mark. For each pick: do the
    two names share a word (a plain script check), and what that client's direct figures would be if the two were one.
    Nothing is merged; overhead shares and ranks are not recomputed."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return {'rows': [], 'not_asked': [], 'asked': 0, 'suggested': 0}
    known, texts = store_pieces(clients), store_pieces(names)
    labels = [label for label in texts if label != 'N00']
    by_name = {entry['name']: entry for entry in tallied['unlisted']}
    by_id = {entry['id']: entry for entry in tallied['clients']}
    rows = []
    for number, label in enumerate(labels[:NAME_SLOTS], 1):
        answer = answers[number - 1] if number <= len(answers) else None
        said = answer.get('same') if isinstance(answer, dict) else None
        ids = [client for client in pick_ids(answer.get('client') if isinstance(answer, dict) else None) if client in by_id]
        own = by_name[texts[label]]
        row = {'label': label, 'name': texts[label], 'said': said if said in ('yes', 'none') else 'no-answer', 'client': '', 'client_name': '',
               'shares_a_word': 'no', 'own_income': own['income']['text'], 'own_costs': own['cost']['text'], 'own_hours': own['hours']['text'],
               'own_income_cents': own['income']['units'], 'own_cost_cents': own['cost']['units'], 'own_hundredths': own['hours']['units']}
        if said == 'yes' and ids:
            client = by_id[ids[0]]
            income, costs = client['income_cents'] + own['income']['units'], client['cost_cents'] + own['cost']['units']
            margin, why = _margin(income - costs, income)
            row.update(client=ids[0], client_name=known[ids[0]], shares_a_word='yes' if _words(texts[label]) & _words(known[ids[0]]) else 'no',
                       merged_income_cents=income, merged_income=plain(income), merged_cost_cents=costs, merged_costs=plain(costs),
                       merged_profit_cents=income - costs, merged_profit=plain(income - costs), merged_margin=margin,
                       merged_margin_not_computable=why, merged_hours=plain(client['hundredths'] + own['hours']['units']),
                       merged_hundredths=client['hundredths'] + own['hours']['units'], now_margin=client['direct_margin'],
                       now_margin_not_computable=client['margin_not_computable'])
        rows.append(row)
    return {'rows': rows, 'not_asked': labels[NAME_SLOTS:], 'asked': len(rows), 'suggested': sum(1 for row in rows if row['client'])}



# ---- figures: one labelled line each ---------------------------------------------------------------------------


def _hours(units: int) -> str:
    return plain(units)



def _pct(text: str, why: str) -> str:
    return text + '%' if text else 'NOT COMPUTABLE (%s)' % why



def fig_totals(tallied: object, shared: object, low: object, fates_check: object) -> str:
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return 'TT01: No totals: the starter file is not usable.\n'
    totals, kinds = tallied['totals'], fates_check['kinds']
    def of_these(part: dict, word: str) -> str:
        return ' (of these, %s of %s)' % (_n(part['rows'], word), money(part['units'])) if part['rows'] else ''
    lines = ['%s, %s to %s.' % (tallied['business'] or 'Business not named', tallied['period']['from'], tallied['period']['to']),
             'Income counted for clients: %s in %s%s. Direct costs counted for clients: %s in %s%s. Direct profit: %s; direct margin %s.'
             % (money(totals['income_cents']), _n(totals['income_rows'], 'row'), of_these(totals['refunds'], 'refund'), money(totals['cost_cents']),
                _n(totals['cost_rows'], 'row'), of_these(totals['credits'], 'credit'), money(totals['direct_profit_cents']),
                _pct(totals['direct_margin'], totals['margin_not_computable']))]
    if shared['allocated'] == 'yes':
        lines.append('Overhead: %s in %s. Allocated to clients: %s. Profit after overhead: %s; margin after overhead %s.'
                     % (money(shared['overhead_cents']), _n(shared['overhead_rows'], 'row'), money(shared['allocated_cents']),
                        money(shared['profit_cents']), _pct(shared['margin'], shared['margin_not_computable'])))
    else:
        lines.append('Overhead: %s in %s, NOT ALLOCATED to any client (%s). No profit after overhead is given for any client.'
                     % (money(shared['overhead_cents']), _n(shared['overhead_rows'], 'row'), shared['why_not']))
    for kind, title in (('income', 'income'), ('cost', 'cost')):
        mine = kinds[kind]
        text = 'Every %s row in the file, %d of them, %s: counted for a client %s (%d), ' % (
            title, mine['rows'], money(mine['units']), money(mine['by_fate']['counted']['units']), mine['by_fate']['counted']['rows'])
        if kind == 'cost':
            text += 'overhead %s (%d), ' % (money(mine['by_fate']['overhead']['units']), mine['by_fate']['overhead']['rows'])
        text += 'unassigned %s (%d), outside the period %s (%d), excluded %s (%d).' % (
            money(mine['by_fate']['unassigned']['units']), mine['by_fate']['unassigned']['rows'], money(mine['by_fate']['outside-period']['units']),
            mine['by_fate']['outside-period']['rows'], money(mine['by_fate']['excluded']['units']), mine['by_fate']['excluded']['rows'])
        lines.append(text)
    mine = kinds['hours']
    lines.append('Every hours row in the file, %d of them, %s hours: counted for a client %s (%d), overhead %s (%d), unassigned %s (%d), '
                 'outside the period %s (%d), excluded %s (%d).'
                 % (mine['rows'], _hours(mine['units']), _hours(mine['by_fate']['counted']['units']), mine['by_fate']['counted']['rows'],
                    _hours(mine['by_fate']['overhead']['units']), mine['by_fate']['overhead']['rows'], _hours(mine['by_fate']['unassigned']['units']),
                    mine['by_fate']['unassigned']['rows'], _hours(mine['by_fate']['outside-period']['units']), mine['by_fate']['outside-period']['rows'],
                    _hours(mine['by_fate']['excluded']['units']), mine['by_fate']['excluded']['rows']))
    lines.append('Clients on file: %d. With a %s: %d. Margin not computable: %d. Below the mark of %s%% (%s): %d.'
                 % (totals['clients'], low['on'], low['computable'], low['not_computable'], low['mark'], low['mark_origin'], low['below_count']))
    return labelled('TT', lines)



def fig_clients(tallied: object) -> str:
    """CL: one line per client on the list: income, direct costs, direct profit, direct margin."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return 'CL01: Nothing was totalled: the starter file is not usable.\n'
    lines = []
    for entry in tallied['clients']:
        text = '%s: income %s in %s' % (entry['name'], money(entry['income_cents']), _n(entry['income_rows'], 'row'))
        if entry['refunds']['rows']:
            text += ' (%s of %s)' % (_n(entry['refunds']['rows'], 'refund'), money(entry['refunds']['units']))
        text += '; direct costs %s in %s' % (money(entry['cost_cents']), _n(entry['cost_rows'], 'row'))
        if entry['credits']['rows']:
            text += ' (%s of %s)' % (_n(entry['credits']['rows'], 'credit'), money(entry['credits']['units']))
        text += '; direct profit %s; direct margin %s.' % (money(entry['direct_profit_cents']), _pct(entry['direct_margin'], entry['margin_not_computable']))
        if entry['flags']:
            text += ' Flags: %s.' % '; '.join(entry['flags'])
        lines.append(text)
    return labelled('CL', lines) or 'CL01: No clients are listed.\n'



def fig_hours(tallied: object) -> str:
    """HR: one line per client: hours, direct profit per hour, labour at the rates the file states."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return 'HR01: No hours were totalled: the starter file is not usable.\n'
    lines = []
    for entry in tallied['clients']:
        if not entry['hundredths']:
            lines.append('%s: %s hours in %s; profit per hour NOT COMPUTABLE (no hours).' % (entry['name'], _hours(0), _n(entry['hours_rows'], 'row')))
            continue
        text = '%s: %s hours in %s; direct profit per hour %s. Labour at the file\'s rates: %s for %s of %s hours' % (
            entry['name'], _hours(entry['hundredths']), _n(entry['hours_rows'], 'row'), money(entry['per_hour_cents']), money(entry['labour_cents']),
            _hours(entry['rated_hundredths']), _hours(entry['hundredths']))
        if entry['unrated_hundredths']:
            text += '; %s hours have NO RATE and are not costed' % _hours(entry['unrated_hundredths'])
        text += '; direct profit less that labour %s%s.' % (money(entry['after_labour_cents']), ' (incomplete)' if entry['unrated_hundredths'] else '')
        lines.append(text)
    return labelled('HR', lines) or 'HR01: No clients are listed.\n'



def fig_overhead(tallied: object, shared: object) -> str:
    """OH: how overhead was allocated, then one line per client with the allocated figures, apart from the direct ones."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return 'OH01: No overhead was totalled: the starter file is not usable.\n'
    blank = tallied['overhead']['cost_rows_with_no_client']
    note = ' Of the overhead rows, %s no client at all; by the skill\'s rule a cost tied to no client is overhead.' % (
        '%d name' % blank if blank != 1 else '%d names' % blank) if blank else ''
    if shared['allocated'] != 'yes':
        return labelled('OH', ['Overhead of %s is NOT ALLOCATED: %s. It is in no client\'s figures. The skill allocates by income share; '
                               'this level does so only when the file says so.%s' % (money(shared['overhead_cents']), shared['why_not'], note)])
    lines = ['Overhead of %s is allocated by income share, the basis stated in the file (the skill\'s formula: overhead times the client\'s income '
             'over the income of all clients, here %s). Cents are settled by largest remainder so that the parts add up to the whole.%s'
             % (money(shared['overhead_cents']), money(shared['base_cents']), note)]
    incomes = {entry['id']: entry['income_cents'] for entry in tallied['clients']}
    for row in shared['rows']:
        text = '%s: allocated overhead %s%s; profit after overhead %s; margin after overhead %s' % (
            row['name'], money(row['allocated_cents']), '' if incomes[row['id']] > 0 else ' (no income to share by)', money(row['profit_cents']),
            _pct(row['margin'], row['margin_not_computable']))
        text += '; profit after overhead per hour %s.' % money(row['per_hour_cents']) if 'per_hour_cents' in row else '.'
        lines.append(text)
    return labelled('OH', lines)



def fig_rank(ranked: object, low: object) -> str:
    """RK: the rule, then one line per client in order; who is below the mark is said on the client's line."""
    if not isinstance(ranked, dict) or ranked.get('ran') != 'yes':
        return 'RK01: No ranking: the starter file is not usable.\n'
    below = {row['id']: row['below'] for row in low['rows']}
    lines = ['Ranked by %s, highest first (the skill: rank by margin, not by income). Equal margins: the larger profit first. The mark for a low '
             'margin is %s%% (%s); a margin is compared before it is rounded.%s'
             % (ranked['on'], low['mark'], low['mark_origin'],
                '' if ranked['on'] == 'margin after overhead' else ' Overhead is not allocated, so the mark is held against the direct margin: '
                'a client above it here can fall below it once overhead is shared.')]
    for row in ranked['ranked']:
        text = 'Rank %d: %s, %s %s%%.' % (row['rank'], row['name'], ranked['on'], row['margin'])
        if below[row['id']] == 'yes':
            text += ' BELOW THE MARK of %s%%: by the skill, a candidate for price renegotiation or scope reduction.' % low['mark']
        lines.append(text)
    for row in ranked['unranked']:
        lines.append('Not ranked: %s (margin not computable: %s).' % (row['name'], row['why']))
    return labelled('RK', lines)



def fig_excluded(tallied: object) -> str:
    """XC: every row that is in no client's figures, and why."""
    lines = []
    if isinstance(tallied, dict) and tallied.get('ran') == 'yes':
        word = {'income': 'Income', 'cost': 'Cost', 'hours': 'Hours'}
        def amount(kind: str, units: int) -> str:
            return _hours(units) + ' hours' if kind == 'hours' else money(units)
        for entry in tallied['unlisted']:
            lines.append('UNASSIGNED, in no client\'s figures: "%s" is not in the client list: income %s in %s, costs %s in %s, %s hours in %s.'
                         % (entry['name'], money(entry['income']['units']), _n(entry['income']['rows'], 'row'), money(entry['cost']['units']),
                            _n(entry['cost']['rows'], 'row'), _hours(entry['hours']['units']), _n(entry['hours']['rows'], 'row')))
        for row in tallied['noname']:
            lines.append('UNASSIGNED, in no client\'s figures: %s row %d of %s (%s).' % (word[row['kind']].lower(), row['row'], amount(row['kind'], row['units']), row['reason']))
        for kind, _key, _field in KINDS:
            part = tallied['outside'][kind]
            if part['rows']:
                lines.append('%s: %s of %s dated outside the period.' % (word[kind], _n(part['rows'], 'row'), amount(kind, part['units'])))
        for row in tallied['excluded']:
            lines.append('%s row %d of %s excluded by the file: %s.' % (word[row['kind']], row['row'], amount(row['kind'], row['units']), row['reason'].rstrip('.')))
        if tallied['overhead']['hours']['rows']:
            lines.append('Hours: %s of %s hours tagged as overhead; in no client\'s hours.' % (_n(tallied['overhead']['hours']['rows'], 'row'),
                                                                                                 _hours(tallied['overhead']['hours']['units'])))
    return labelled('XC', lines) or 'XC01: No row was left out of the clients\' figures.\n'



def excluded_count(tallied: object) -> int:
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return 1
    return (len(tallied['unlisted']) + len(tallied['noname']) + sum(1 for kind, _k, _f in KINDS if tallied['outside'][kind]['rows'])
            + len(tallied['excluded']) + (1 if tallied['overhead']['hours']['rows'] else 0)) or 1



def fig_marks(suggested: object) -> str:
    """MK: what a model suggested about a name that is not in the client list. Marks: nothing was merged."""
    lines = []
    for row in (suggested or {}).get('rows') or []:
        own = 'income %s, costs %s, %s hours' % (money(row['own_income_cents']), money(row['own_cost_cents']), _hours(row['own_hundredths']))
        if row['said'] == 'yes' and row['client']:
            lines.append('A model suggested that "%s" (%s) is the client "%s". The two names %s. Nothing was merged. If they are one, that client '
                         'has income %s, direct costs %s, direct profit %s, direct margin %s (now %s) and %s hours; overhead shares and ranks '
                         'would change too and were not recomputed.'
                         % (row['name'], own, row['client_name'], 'share a word' if row['shares_a_word'] == 'yes' else 'share no word',
                            money(row['merged_income_cents']), money(row['merged_cost_cents']), money(row['merged_profit_cents']),
                            _pct(row['merged_margin'], row['merged_margin_not_computable']), _pct(row['now_margin'], row['now_margin_not_computable']),
                            _hours(row['merged_hundredths'])))
        else:
            lines.append('No client of the list was suggested for "%s" (%s).' % (row['name'], own))
    for label in (suggested or {}).get('not_asked') or []:
        lines.append('The name %s was not asked about: more names outside the list than this level asks about.' % label)
    return labelled('MK', lines) or 'MK01: Every name in the rows is in the client list; no room was asked anything.\n'



def fig_known(input_check: object, tallied: object, shared: object) -> str:
    """KP input problems, KD doubts about this file, KM what the rules are and where they come from."""
    problems = ['Input problem, %s: %s.' % (entry['where'], entry['detail'].rstrip('.')) for entry in (input_check or {}).get('problems') or []]
    doubts, notes = [], []
    if isinstance(tallied, dict) and tallied.get('ran') == 'yes':
        if shared['allocated'] != 'yes' and shared['overhead_cents']:
            doubts.append('Overhead of %s is not allocated (%s): every profit and margin here is before overhead.' % (money(shared['overhead_cents']), shared['why_not']))
        for entry in tallied['unlisted']:
            doubts.append('"%s" is not in the client list: its rows are in no client\'s figures.' % entry['name'])
        if tallied['noname']:
            count = len(tallied['noname'])
            doubts.append('%s no client name to go by and %s unassigned.' % ('%d row has' % count if count == 1 else '%d rows have' % count,
                                                                             'is' if count == 1 else 'are'))
        for entry in tallied['clients']:
            for flag in entry['flags']:
                doubts.append('%s: %s.' % (entry['name'], flag))
        notes = ['A margin is profit over income as a percentage, to one decimal place, halves away from zero. It is given only when income is above '
                 'zero; otherwise it is NOT COMPUTABLE, never zero.',
                 'Each row has one fate, tried in this order: excluded by the file with a reason; dated outside the period; a cost or hours row '
                 'tagged General or Overhead or naming no client is overhead (the skill: what cannot be tied to a client goes into overhead); a '
                 'name on the client list is counted; any other row is unassigned and is in no client\'s figures.',
                 'Labour at the file\'s rates is shown beside the direct profit and is not part of any margin or rank: the skill counts hours '
                 'only for a profit per hour.',
                 'The skill says of its own method: allocating overhead by income share is simple but imperfect; a client with a large share of '
                 'income and little of the work is given too much overhead.',
                 'This level ranks and marks. It does not say which client to drop, where to raise a price or where to put sales effort: the '
                 'skill names those decisions and gives no rule for them. Not advice.']
    return labelled('KP', problems) + labelled('KD', doubts) + labelled('KM', notes) or 'KP01: Nothing could be read.\n'



def figures_sheet(parts: list) -> str:
    sheet = ''.join(part if part.endswith('\n') or not part else part + '\n' for part in parts)
    labels = [label for label, _text in read_labelled(sheet)]
    if len(set(labels)) != len(labels):
        raise ValueError('a label is used twice on the figures sheet')
    return sheet



def expected_counts(input_check: object, tallied: object, shared: object, ranked: object, suggested: object) -> dict:
    ran = isinstance(tallied, dict) and tallied.get('ran') == 'yes'
    clients = len(tallied['clients']) if ran else 0
    marks = len((suggested or {}).get('rows') or []) + len((suggested or {}).get('not_asked') or [])
    return {'TT': 7 if ran else 1, 'CL': clients or 1, 'HR': clients or 1,
            'OH': (1 + clients if shared.get('allocated') == 'yes' else 1) if ran else 1,
            'RK': 1 + len(ranked['ranked']) + len(ranked['unranked']) if ran else 1, 'XC': excluded_count(tallied), 'MK': marks or 1,
            'KP': len((input_check or {}).get('problems') or []) if ran or (input_check or {}).get('problems') else 1}



# ---- the report -------------------------------------------------------------------------------------------------


def _take(store: object, prefix: str) -> list:
    return [text for label, text in store_pieces(store).items() if re.fullmatch(prefix + r'\d+', label)]



def _bullets(texts: list) -> str:
    return ''.join('- %s\n' % text for text in texts)



MAIN_SECTIONS = (('## Summary', 'TT'), ('## By client: income, direct costs, direct profit', 'CL'), ('## Hours', 'HR'),
                 ('## Overhead, shown apart from the direct figures', 'OH'), ('## Ranking', 'RK'), ('## In no client\'s figures', 'XC'))
KNOWN_HEAD = '## Known failures and doubts'
KNOWN_SECTIONS = (('Names that are not in the client list', 'MK'), ('Problems in the starter file', 'KP'), ('Doubts about this file', 'KD'),
                  ('The rules, and where they come from', 'KM'))



def report_main(store: object) -> str:
    return '\n'.join('%s\n\n%s' % (title, _bullets(_take(store, prefix))) for title, prefix in MAIN_SECTIONS)



def report_known(store: object) -> str:
    text = KNOWN_HEAD + '\n'
    for title, prefix in KNOWN_SECTIONS:
        lines = _take(store, prefix)
        text += '\n### %s\n\n%s' % (title, _bullets(lines) if lines else 'None.\n')
    return text



def report_join(main: str, known: str) -> str:
    head = ('# Client profitability\n\nEvery line that starts with "- " is a line of the figures sheet, pasted whole. '
            'Figures made by scripts; a ranking by a stated rule; not advice.\n')
    return '\n'.join(part.rstrip('\n') + '\n' for part in (head, main, known))



def report_quoted(report: str, store: object) -> dict:
    lines = quoted(after('- ', report), store)
    return {'figures': lines, 'quotes': len(lines)}



def report_gate(report: str, store: object) -> dict:
    """The report is the sheet and nothing else: no digit outside a pasted line; every line of the sheet is in it;
    every mark, problem, doubt and rule stands under the known failures."""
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
    tail = report[report.find(KNOWN_HEAD):] if KNOWN_HEAD in report else ''
    for label, text in pieces.items():
        if label[:2] in ('KP', 'KD', 'KM', 'MK') and '- ' + text + '\n' not in tail:
            wrong.append('%s is not under the known failures' % label)
    return {'ok': not wrong, 'wrong': wrong, 'figure_lines_pasted': len(pasted), 'sheet_lines': len(pieces)}



def quotes_gate(files: dict) -> dict:
    total, wrong = 0, []
    for name, data in files.items():
        if not isinstance(data, dict):
            wrong.append(name + ' was not read')
            continue
        for key in ('picks', 'figures'):
            for pick in data.get(key) or []:
                total += 1
                if not isinstance(pick, dict) or str(pick.get('id', '')).startswith('NOT-IN-STORE'):
                    wrong.append('%s holds a quote that is in no store' % name)
    return {'ok': not wrong, 'wrong': wrong, 'quotes': total, 'files': len(files)}



def receipt(report: str, input_check: object, fates_check: object, tallied: object, shared: object, low: object, tied: object,
            table_check: object, suggested: object, figures_check: object, report_check: object, quotes_check: object) -> dict:
    """`ready` is computed from the gates. `figures_complete` is "no" while a row is unassigned, overhead is not
    allocated, a name was not asked about or the file had a problem: those are the owner's to settle. No advice."""
    def ok(value: object) -> bool:
        return isinstance(value, dict) and value.get('ok') is True
    ran = isinstance(tallied, dict) and tallied.get('ran') == 'yes'
    gates = {'fates': ok(fates_check), 'tie': ok(tied), 'table': ok(table_check), 'figures': ok(figures_check), 'report': ok(report_check),
             'quotes': ok(quotes_check)}
    kinds = (fates_check or {}).get('kinds') or {}
    def unassigned(kind: str) -> int:
        return ((kinds.get(kind) or {}).get('by_fate') or {}).get('unassigned', {}).get('rows', 0)
    known = {'input_problems': (input_check or {}).get('problem_count', 0),
             'unassigned_income_rows': unassigned('income'), 'unassigned_cost_rows': unassigned('cost'), 'unassigned_hours_rows': unassigned('hours'),
             'overhead_not_allocated': 1 if ran and shared.get('allocated') != 'yes' and shared.get('overhead_cents') else 0,
             'clients_with_no_computable_margin': sum(1 for row in (low or {}).get('rows') or [] if row['below'] == 'not computable'),
             'hours_rows_with_no_rate': tallied['totals']['unrated_hours_rows'] if ran else 0,
             'duplicate_flags': sum(1 for entry in tallied['clients'] for flag in entry['flags'] if flag.startswith('the same date')) if ran else 0,
             'names_not_asked_about': len((suggested or {}).get('not_asked') or []),
             'suggestions_not_merged': (suggested or {}).get('suggested', 0), 'file_not_usable': 0 if ran else 1}
    blocking = ('input_problems', 'unassigned_income_rows', 'unassigned_cost_rows', 'unassigned_hours_rows', 'overhead_not_allocated',
                'names_not_asked_about', 'file_not_usable')
    blocked = [name for name in blocking if known[name]]
    return {'ready': all(gates.values()), 'advice_given': False, 'gates': gates, 'figures_complete': 'no' if blocked else 'yes',
            'blocked_by': blocked, 'clients': len(tallied['clients']) if ran else 0, 'clients_below_the_mark': (low or {}).get('below_count', 0),
            'figures_tied_out': (tied or {}).get('checked', 0), 'quotes_held_to_a_store': (quotes_check or {}).get('quotes', 0),
            'known_failures': known, 'known_failure_count': sum(known.values()), 'word_count': len(report.split()),
            'summary': 'Client profitability; figures complete: %s.' % ('no' if blocked else 'yes')}



# ---- dispatch ------------------------------------------------------------------------------------------------


STARTER = 'in/client-jobs.json'
FIG_NAMES = ('totals', 'clients', 'hours', 'overhead', 'rank', 'excluded', 'marks', 'known')
FIG_FILES = ['out/fig-%s.md' % name for name in FIG_NAMES]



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
        return [pattern % number for number in range(1, NAME_SLOTS + 1)]
    if station == 'cp-check-input':
        return dump(check_input(raw(STARTER)))
    if station == 'cp-clients':
        return client_lines(raw(STARTER))
    if station == 'cp-clients-store':
        return make_store(raw('out/clients.md'), read_labelled(text('out/clients.md')), 'out/clients.md')
    if station == 'cp-fates':
        return dump(fates(raw(STARTER), data('out/input-check.json')))
    if station == 'cp-fates-gate':
        return dump(fates_gate(raw(STARTER), data('out/fates.json')))
    if station == 'cp-tally':
        return dump(tally(raw(STARTER), data('out/fates.json')))
    if station == 'cp-overhead':
        return dump(overhead(data('out/tally.json')))
    if station == 'cp-rank':
        return dump(rank(data('out/tally.json'), data('out/overhead.json')))
    if station == 'cp-low-margin':
        return dump(low_margin(data('out/tally.json'), data('out/overhead.json')))
    if station == 'cp-export':
        return export(data('out/fates.json'))
    if station == 'cp-tie':
        return dump(tie(data('out/tally.json'), data('out/overhead.json'), data('out/rank.json'), data('out/low-margin.json'),
                        text('out/client-rows.csv')))
    if station == 'cp-table':
        return table(data('out/tally.json'), data('out/overhead.json'), data('out/rank.json'), data('out/low-margin.json'))
    if station == 'cp-table-gate':
        return dump(table_gate(text('out/client-profitability.csv'), data('out/tally.json'), data('out/overhead.json'), text('out/client-rows.csv')))
    if station == 'cp-names':
        return name_lines(data('out/tally.json'))
    if station == 'cp-names-store':
        return make_store(raw('out/names.md'), read_labelled(text('out/names.md')), 'out/names.md')
    if re.fullmatch(r'cp-name-slot-\d\d', station):
        return name_slot(int(station[-2:]), data('out/names-store.json'), data('out/clients-store.json'))
    if station == 'cp-name-slots-quoted':
        return dump(slots_quoted([text(path) for path in numbered('out/name-slot-%02d.md')], data('out/names-store.json')))
    if station == 'cp-suggestions':
        return dump(suggestions(data('out/tally.json'), data('out/names-store.json'), data('out/clients-store.json'),
                                [data(path) for path in numbered('out/same-%02d.json')]))
    if station == 'cp-fig-totals':
        return fig_totals(data('out/tally.json'), data('out/overhead.json'), data('out/low-margin.json'), data('out/fates-check.json'))
    if station == 'cp-fig-clients':
        return fig_clients(data('out/tally.json'))
    if station == 'cp-fig-hours':
        return fig_hours(data('out/tally.json'))
    if station == 'cp-fig-overhead':
        return fig_overhead(data('out/tally.json'), data('out/overhead.json'))
    if station == 'cp-fig-rank':
        return fig_rank(data('out/rank.json'), data('out/low-margin.json'))
    if station == 'cp-fig-excluded':
        return fig_excluded(data('out/tally.json'))
    if station == 'cp-fig-marks':
        return fig_marks(data('out/suggestions.json'))
    if station == 'cp-fig-known':
        return fig_known(data('out/input-check.json'), data('out/tally.json'), data('out/overhead.json'))
    if station == 'cp-figures-sheet':
        return figures_sheet([text(path) for path in FIG_FILES])
    if station == 'cp-figures-store':
        return make_store(raw('out/figures.md'), read_labelled(text('out/figures.md')), 'out/figures.md')
    if station == 'cp-figures-quoted':
        picks = [{'id': label, 'text': line} for label, line in read_labelled(text('out/figures.md'))]
        return dump({'picks': picks, 'quotes': len(picks)})
    if station == 'cp-figures-gate':
        bundle, _error = load(raw(STARTER))
        check, tallied, shared, ranked, suggested = (data('out/%s.json' % name) for name in ('input-check', 'tally', 'overhead', 'rank', 'suggestions'))
        return dump(figures_gate(text('out/figures.md'), [bundle, check, tallied, shared, ranked, data('out/low-margin.json'),
                                                          data('out/fates-check.json'), suggested, [SKILL_LOW_MARGIN]],
                                 expected_counts(check, tallied, shared or {}, ranked or {}, suggested)))
    if station == 'cp-report-main':
        return report_main(data('out/figures-store.json'))
    if station == 'cp-report-known':
        return report_known(data('out/figures-store.json'))
    if station == 'cp-report-join':
        return report_join(text('out/report-main.md'), text('out/report-known.md'))
    if station == 'cp-report-quoted':
        return dump(report_quoted(text('out/report.md'), data('out/figures-store.json')))
    if station == 'cp-report-gate':
        return dump(report_gate(text('out/report.md'), data('out/figures-store.json')))
    if station == 'cp-quotes-gate':
        return dump(quotes_gate({name: data('out/%s.json' % name) for name in ('figures-quoted', 'name-slots-quoted', 'report-quoted')}))
    if station == 'cp-receipt':
        return dump(receipt(text('out/report.md'), *(data('out/%s.json' % name) for name in (
            'input-check', 'fates-check', 'tally', 'overhead', 'low-margin', 'tie', 'table-check', 'suggestions', 'figures-check', 'report-check',
            'quotes-check'))))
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
