"""Offline deterministic steps of the Contractor 1099 Tracking level. One file, all its script rooms; no model.

Converted 2026-11-29 from openaccountant/skills, business/contractor-tracking (MIT; see CREDITS.md). That skill has
no script: it describes a spreadsheet. Everything it computes is a script room here. A model is asked one small
question per payee that is not in the vendor list ("which vendor of the list is this, if any?"), and its answer is
only ever a mark: nothing is merged on a model's word.

Owner (2026-11-29): "we want quotes that are accurate numbers that are right and failures known".
  numbers right     every payment gets exactly one fate and the fates add up to the file; the totals per vendor are
                    computed twice by different code (con-tally from the payments, con-tie from the export) and compared
  quotes accurate   every line of the report is a line of the figures sheet pasted by id under the quote lock
  failures known    payees not in the vendor list, a missing W-9, an unknown business type, a duplicate, a payment of
                    unknown kind, a threshold that is not the one this level knows for the year: each is a line at the end

NOT TAX ADVICE. The rules are the skill's, stated as the skill states them, plus one correction of fact that is named
in every report: the skill says 600 dollars; for payments made in 2026 the threshold is 2,000 (IRS, Form 1099-NEC FAQ
and Publication 15 for 2026; Public Law 119-21). After 2026 it is indexed and this level does not know it.

Script rooms ("GENERAL" = nothing about contractors in it):
  con-check-input        is the starter file usable (private rules)
  con-vendors, con-vendors-store     the vendor list as labelled lines V01.. and as pieces (GENERAL)
  con-fates              every payment: one fate, and whose it is (private rules)
  con-fates-gate         every row exactly once; the fates add up to the file (GENERAL: every row one fate)
  con-tally              totals and status per vendor and per unlisted payee (private thresholds, GENERAL shape)
  con-export             the counted payments as a CSV (GENERAL)
  con-tie                the same totals recomputed from the export alone; must agree (GENERAL: tie two tallies)
  con-payees, con-payees-store       unlisted payee names as labelled lines P01.. and as pieces (GENERAL)
  con-payee-slot-01..08  slot k of n (GENERAL)
  con-payee-slots-quoted read the slots back as quotes (GENERAL)
  con-suggestions        collect the picks; a pick is only a mark; what the totals would be if it were right (GENERAL
                         collect; the preview is private)
  con-fig-vendors|excluded|totals|marks|known     one figure per labelled line (private wording)
  con-figures-sheet, con-figures-store, con-figures-quoted, con-figures-gate   as in the financial-analyst pack (GENERAL)
  con-report-main, con-report-known, con-report-join, con-report-quoted, con-report-gate   paste by id, read back (GENERAL)
  con-quotes-gate, con-receipt     (GENERAL frames)
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

PAYEE_SLOTS = 8
EMPTY_SLOT = 'EMPTY-SLOT'
NO_PAYEE = '{"same": "no-such-payee"}'
# What this level knows. Source: IRS Form 1099-NEC FAQ and Publication 15 (2026); Public Law 119-21.
KNOWN_THRESHOLDS = {2023: 600, 2024: 600, 2025: 600, 2026: 2000}
PROCESSOR_METHODS = ('card', 'credit card', 'debit card', 'paypal', 'stripe', 'square', 'venmo')
CORPORATIONS = ('s corporation', 'c corporation', 'corporation')
ENTITIES = ('individual', 'sole proprietor', 'partnership', 'llc') + CORPORATIONS + ('unknown',)
KINDS = ('services', 'goods', 'legal', 'unknown')
GENERIC_WORDS = {'llc', 'inc', 'co', 'corp', 'company', 'the', 'and', 'services', 'service', 'llp', 'ltd', 'of'}


# ---- general parts (the same as in financial_steps.py) -------------------------------------------------------------

def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _is_num(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def cents(value: object) -> int:
    """An amount as whole cents, half up. Totals are added in cents, never in floats."""
    return int((Decimal(repr(float(value))) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def money(amount_cents: int) -> str:
    sign = '-' if amount_cents < 0 else ''
    whole, part = divmod(abs(amount_cents), 100)
    return '%s$%s.%02d' % (sign, format(whole, ','), part)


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


# a number is not read out of a word such as W-9 or out of the later parts of a date
_NUMBER = re.compile(r'(?<![A-Za-z\d-])[-+]?\$?\d[\d,]*(?:\.\d+)?%?')


def _tokens(text: str) -> list:
    found = []
    for raw in _NUMBER.findall(text):
        percent = raw.endswith('%')
        body = raw.rstrip('%').replace('$', '').replace(',', '')
        if body in ('', '+', '-'):
            continue
        found.append((float(body), len(body.partition('.')[2]), percent))
    return found


def _source_numbers(value: object, into: list) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        if math.isfinite(value):
            into.append(float(value))
    elif isinstance(value, str):
        into.extend(number for number, _places, _percent in _tokens(value))
    elif isinstance(value, dict):
        into.append(float(len(value)))
        for key, inner in value.items():
            _source_numbers(key, into)
            _source_numbers(inner, into)
    elif isinstance(value, list):
        into.append(float(len(value)))
        for inner in value:
            _source_numbers(inner, into)


def figures_gate(sheet: str, sources: list, counts: dict) -> dict:
    """No figure without a source: every number written on the sheet is, at the precision it is written, a number of
    one of the source files (amounts are kept there in cents and in dollars). And one line per thing."""
    import bisect
    numbers: list = []
    for source in sources:
        _source_numbers(source, numbers)
    numbers = sorted(set(numbers))

    def has(value: float, slack: float) -> bool:
        at = bisect.bisect_left(numbers, value - slack)
        return at < len(numbers) and numbers[at] <= value + slack
    unsourced, checked = [], 0
    for label, text in read_labelled(sheet):
        for value, places, _percent in _tokens(text):
            checked += 1
            slack = 0.5 * 10 ** -places + 1e-6 * max(1.0, abs(value))
            if not has(value, slack):
                unsourced.append({'line': label, 'number': value})
    labels = [label for label, _text in read_labelled(sheet)]
    have = {prefix: sum(1 for label in labels if re.fullmatch(prefix + r'\d+', label)) for prefix in counts}
    wrong_counts = {prefix: {'expected': counts[prefix], 'on_sheet': have[prefix]} for prefix in counts if counts[prefix] != have[prefix]}
    return {'ok': not unsourced and not wrong_counts, 'numbers_checked': checked, 'unsourced': unsourced, 'wrong_counts': wrong_counts,
            'lines': len(labels)}


# ---- the starter file -------------------------------------------------------------------------------------------

def load(raw: bytes) -> tuple:
    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError) as error:
        return None, 'the starter file is not JSON: %s' % str(error)[:120]
    if not isinstance(data, dict):
        return None, 'the starter file is not one JSON object'
    return data, ''


def norm(name: object) -> str:
    """A name for matching: lower case, letters and digits only, single spaces."""
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', str(name).lower()).split())


def thresholds(data: dict) -> dict:
    """What counts as reportable and as approaching, and where the figures come from."""
    year = data.get('tax_year')
    known = KNOWN_THRESHOLDS.get(year) if isinstance(year, int) else None
    stated = data.get('thresholds') if isinstance(data.get('thresholds'), dict) else {}
    reportable = stated.get('reportable') if _is_num(stated.get('reportable')) and stated.get('reportable') > 0 else None
    origin = 'stated in the file' if reportable is not None else ('the figure this level knows for the year' if known else 'unknown')
    if reportable is None:
        reportable = known
    approaching = stated.get('approaching') if _is_num(stated.get('approaching')) else None
    approaching_origin = 'stated in the file'
    if reportable is not None and (approaching is None or not 0 < approaching < reportable):
        approaching, approaching_origin = round(reportable * 2 / 3, 2), 'two thirds of the threshold, as 400 is of 600 in the skill'
    return {'year': year, 'reportable': reportable, 'approaching': approaching, 'origin': origin, 'approaching_origin': approaching_origin,
            'known_for_year': known}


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
        problem('tax_year', 'missing', 'the tax year must be a year such as 2026')
    vendors, payments = data.get('vendors'), data.get('payments')
    if not isinstance(vendors, list) or not all(isinstance(vendor, dict) and isinstance(vendor.get('name'), str) and vendor['name'].strip() for vendor in vendors):
        usable = False
        problem('vendors', 'missing', 'vendors must be a list, each with a name')
        vendors = []
    if not isinstance(payments, list) or not payments or not all(isinstance(payment, dict) for payment in payments):
        usable = False
        problem('payments', 'missing', 'payments must be a list with at least one payment')
        payments = []
    seen: dict = {}
    for number, vendor in enumerate(vendors, 1):
        where = 'vendors[%d] %s' % (number, vendor['name'])
        for name in [vendor['name']] + [alias for alias in vendor.get('aliases') or [] if isinstance(alias, str)]:
            if norm(name) in seen and seen[norm(name)] != number:
                usable = False
                problem(where, 'duplicate', 'the name %s is also used by vendor %d; a payment could not be told apart' % (json.dumps(name), seen[norm(name)]))
            seen[norm(name)] = number
        if vendor.get('entity', 'unknown') not in ENTITIES:
            problem(where, 'not-known', 'business type %s is not one of: %s; read as unknown' % (json.dumps(vendor.get('entity')), ', '.join(ENTITIES)))
        if not isinstance(vendor.get('w9_on_file'), bool):
            problem(where, 'missing', 'w9_on_file is not true or false; read as no W-9 on file')
        if vendor.get('pays_for', 'services') not in KINDS:
            problem(where, 'not-known', 'pays_for %s is not one of: %s; read as services' % (json.dumps(vendor.get('pays_for')), ', '.join(KINDS)))
    for number, payment in enumerate(payments, 1):
        where = 'payments[%d]' % number
        if not isinstance(payment.get('payee'), str) or not payment['payee'].strip():
            usable = False
            problem(where, 'missing', 'the payment has no payee')
        if not _is_num(payment.get('amount')):
            usable = False
            problem(where, 'not-a-number', 'the amount is not a number')
        elif payment['amount'] == 0:
            problem(where, 'zero', 'the amount is 0')
        if not isinstance(payment.get('date'), str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', payment.get('date') or ''):
            usable = False
            problem(where, 'bad-date', 'the date must be written YYYY-MM-DD')
        if not isinstance(payment.get('method'), str) or not payment['method'].strip():
            problem(where, 'missing', 'no payment method; read as not a card or processor, so the payment counts')
        if payment.get('kind', 'unknown') not in KINDS:
            problem(where, 'not-known', 'kind %s is not one of: %s; read as unknown' % (json.dumps(payment.get('kind')), ', '.join(KINDS)))
    limits = thresholds(data)
    if usable and limits['reportable'] is None:
        usable = False
        problem('thresholds', 'missing', 'this level does not know the reporting threshold for %s (it is indexed after 2026); state '
                                       'thresholds.reportable in the file' % year)
    return {'readable': True, 'usable': usable, 'problems': problems, 'problem_count': len(problems), 'vendors': len(vendors),
            'payments': len(payments)}


# ---- vendors and payees as pieces --------------------------------------------------------------------------------

def vendor_lines(raw: bytes) -> str:
    data, _error = load(raw)
    names = [vendor['name'] for vendor in (data or {}).get('vendors') or [] if isinstance(vendor, dict) and isinstance(vendor.get('name'), str)]
    return labelled('V', names) or 'V00: (no vendors are listed)\n'


def vendor_index(data: dict) -> dict:
    """{normalised name or alias: vendor label}."""
    index: dict = {}
    for number, vendor in enumerate(data.get('vendors') or [], 1):
        for name in [vendor.get('name')] + list(vendor.get('aliases') or []):
            if isinstance(name, str) and name.strip():
                index.setdefault(norm(name), 'V%02d' % number)
    return index


# ---- fates: every payment exactly one ------------------------------------------------------------------------------

FATES = ('counts', 'processor', 'goods', 'outside-year', 'refund')


def fates(raw: bytes, input_check: object) -> dict:
    """One fate per payment, by the skill's rules, in this order: outside the tax year; money that came back (a
    refund, kept apart and taken off the total); paid by card or through a payment processor (the processor reports
    it); goods (not services); otherwise it counts. A payment of unknown kind counts, and is named."""
    data, _error = load(raw)
    if not isinstance(input_check, dict) or not input_check.get('usable') or data is None:
        return {'ran': 'no', 'rows': [], 'why': 'the starter file is not usable'}
    index, year = vendor_index(data), data['tax_year']
    kinds = {'V%02d' % number: vendor.get('pays_for', 'services') if vendor.get('pays_for') in KINDS else 'services'
             for number, vendor in enumerate(data['vendors'], 1)}
    rows = []
    for number, payment in enumerate(data['payments'], 1):
        vendor = index.get(norm(payment['payee']))
        kind = payment.get('kind') if payment.get('kind') in KINDS else 'unknown'
        if kind == 'unknown' and vendor and kinds[vendor] in ('goods', 'legal'):
            kind = kinds[vendor]
        method = norm(payment.get('method') or '')
        amount = cents(payment['amount'])
        if int(payment['date'][:4]) != year:
            fate = 'outside-year'
        elif amount < 0:
            fate = 'refund'
        elif method in PROCESSOR_METHODS:
            fate = 'processor'
        elif kind == 'goods':
            fate = 'goods'
        else:
            fate = 'counts'
        rows.append({'row': number, 'date': payment['date'], 'payee': payment['payee'], 'owner': vendor or 'UNLISTED:' + norm(payment['payee']),
                     'listed': bool(vendor), 'amount_cents': amount, 'amount': amount / 100, 'method': payment.get('method') or '',
                     'kind': kind, 'fate': fate, 'memo': str(payment.get('memo') or '')})
    return {'ran': 'yes', 'rows': rows, 'tax_year': year}


def fates_gate(raw: bytes, fated: object) -> dict:
    """Every payment of the file has exactly one row and one fate, and the fates add up to the file, to the cent."""
    data, _error = load(raw)
    if not isinstance(fated, dict) or fated.get('ran') != 'yes':
        return {'ok': True, 'ran': 'no', 'wrong': [], 'payments': 0, 'by_fate': {}, 'file_total_cents': 0, 'file_total': 0.0}
    rows, payments = fated['rows'], data['payments']
    wrong = []
    if [row['row'] for row in rows] != list(range(1, len(payments) + 1)):
        wrong.append('the rows are not the payments of the file, each once, in order')
    if any(row['fate'] not in FATES for row in rows):
        wrong.append('a row has no fate')
    file_total = sum(cents(payment['amount']) for payment in payments)
    by_fate = {fate: {'payments': sum(1 for row in rows if row['fate'] == fate), 'cents': sum(row['amount_cents'] for row in rows if row['fate'] == fate)}
               for fate in FATES}
    for entry in by_fate.values():
        entry['amount'] = entry['cents'] / 100
    if sum(entry['cents'] for entry in by_fate.values()) != file_total or sum(entry['payments'] for entry in by_fate.values()) != len(payments):
        wrong.append('the fates do not add up to the file')
    return {'ok': not wrong, 'ran': 'yes', 'wrong': wrong, 'payments': len(payments), 'by_fate': by_fate, 'file_total_cents': file_total,
            'file_total': file_total / 100}


def status_of(total_cents: int, limits: dict) -> str:
    if total_cents >= cents(limits['reportable']):
        return 'REPORTABLE'
    if total_cents >= cents(limits['approaching']):
        return 'APPROACHING'
    return 'under the threshold'


def tally(raw: bytes, fated: object) -> dict:
    """Per vendor and per unlisted payee: what counts (payments that count, less refunds), what was left out and why,
    the status against the threshold, and what stands in the way of filing."""
    data, _error = load(raw)
    if not isinstance(fated, dict) or fated.get('ran') != 'yes':
        return {'ran': 'no', 'owners': [], 'limits': {}}
    limits = thresholds(data)
    vendors = {'V%02d' % number: vendor for number, vendor in enumerate(data['vendors'], 1)}
    order: list = []
    for row in fated['rows']:
        if row['owner'] not in order:
            order.append(row['owner'])
    order = [label for label in vendors if label in order] + [owner for owner in order if owner not in vendors]
    owners = []
    for owner in order:
        rows = [row for row in fated['rows'] if row['owner'] == owner]

        def part(fate: str) -> dict:
            chosen = [row for row in rows if row['fate'] == fate]
            total = sum(row['amount_cents'] for row in chosen)
            return {'payments': len(chosen), 'cents': total, 'amount': total / 100}
        counted, refunds = part('counts'), part('refund')
        net = counted['cents'] + refunds['cents']
        vendor = vendors.get(owner)
        entity = vendor.get('entity', 'unknown') if vendor and vendor.get('entity') in ENTITIES else 'unknown'
        pays_for = vendor.get('pays_for', 'services') if vendor and vendor.get('pays_for') in KINDS else 'services'
        legal = pays_for == 'legal' or any(row['kind'] == 'legal' for row in rows if row['fate'] == 'counts')
        status = status_of(net, limits)
        exempt = entity in CORPORATIONS and not legal
        flags = []
        if net > 0:
            if vendor is None:
                flags.append('not in the vendor list: no W-9, no business type')
            else:
                if vendor.get('w9_on_file') is not True:
                    flags.append('no W-9 on file')
                if entity == 'unknown':
                    flags.append('business type unknown')
                if entity == 'llc':
                    flags.append('an LLC can be taxed as a corporation: check its W-9')
            if any(row['kind'] == 'unknown' for row in rows if row['fate'] == 'counts'):
                flags.append('holds a payment of unknown kind, counted as services')
        pairs = [(row['date'], row['amount_cents'], row['method']) for row in rows if row['fate'] == 'counts']
        duplicates = sorted({pair for pair in pairs if pairs.count(pair) > 1})
        if duplicates:
            flags.append('the same date, amount and method more than once')
        owners.append({'owner': owner, 'name': vendor['name'] if vendor else rows[0]['payee'], 'listed': vendor is not None, 'entity': entity,
                       'pays_for': pays_for, 'w9_on_file': bool(vendor and vendor.get('w9_on_file') is True), 'counted': counted,
                       'refunds': refunds, 'net_cents': net, 'net': net / 100, 'processor': part('processor'), 'goods': part('goods'),
                       'outside_year': part('outside-year'), 'status': status, 'exempt_corporation': exempt, 'legal': legal, 'flags': flags,
                       'duplicate_groups': len(duplicates),
                       'files_a_form': status == 'REPORTABLE' and not exempt})
    filers = [entry for entry in owners if entry['files_a_form']]
    blockers = [entry['owner'] for entry in filers if not entry['listed'] or not entry['w9_on_file'] or entry['entity'] == 'unknown']
    totals = {'owners_with_payments': len(owners), 'reportable': len(filers),
              'approaching': sum(1 for entry in owners if entry['status'] == 'APPROACHING' and not entry['exempt_corporation']),
              'exempt_corporations_over_threshold': sum(1 for entry in owners if entry['status'] == 'REPORTABLE' and entry['exempt_corporation']),
              'counted_cents': sum(entry['net_cents'] for entry in owners), 'unlisted_payees': sum(1 for entry in owners if not entry['listed']),
              'reportable_cents': sum(entry['net_cents'] for entry in filers)}
    totals['counted'], totals['reportable_amount'] = totals['counted_cents'] / 100, totals['reportable_cents'] / 100
    return {'ran': 'yes', 'tax_year': data['tax_year'], 'payer': str(data.get('payer') or ''), 'limits': limits, 'owners': owners, 'totals': totals,
            'filing_blocked_by': blockers}


def export(fated: object, tallied: object) -> str:
    """The payments that count and the refunds taken off them, one row each, for whoever prepares the forms."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['row', 'vendor', 'name', 'date', 'amount', 'method', 'kind', 'fate', 'memo'])
    names = {entry['owner']: entry['name'] for entry in (tallied or {}).get('owners') or []}
    rows = [row for row in (fated or {}).get('rows') or [] if row['fate'] in ('counts', 'refund')]
    for row in rows:
        writer.writerow([row['row'], row['owner'], names.get(row['owner'], row['payee']), row['date'], '%.2f' % (row['amount_cents'] / 100),
                         row['method'], row['kind'], row['fate'], row['memo']])
    if not rows:
        writer.writerow(['0', '-', 'no payment counts', '-', '0.00', '-', '-', '-', '-'])
    return out.getvalue()


def tie(tallied: object, exported: str) -> dict:
    """The totals again, from the export alone and by other code: grouped by the vendor column, added as decimals.
    They must equal the tally to the cent."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return {'ok': True, 'ran': 'no', 'checked': 0, 'mismatches': []}
    sums: dict = {}
    for row in list(csv.DictReader(io.StringIO(exported))):
        if row['vendor'] != '-':
            sums[row['vendor']] = sums.get(row['vendor'], Decimal(0)) + Decimal(row['amount'])
    mismatches, checked = [], 0
    for entry in tallied['owners']:
        checked += 1
        mine = int(sums.pop(entry['owner'], Decimal(0)) * 100)
        if mine != entry['net_cents']:
            mismatches.append({'owner': entry['owner'], 'from_export': mine, 'tally': entry['net_cents']})
    for owner in sums:
        mismatches.append({'owner': owner, 'from_export': int(sums[owner] * 100), 'tally': 'absent'})
    grand = sum(entry['net_cents'] for entry in tallied['owners'])
    if grand != tallied['totals']['counted_cents']:
        mismatches.append({'owner': 'all', 'from_export': grand, 'tally': tallied['totals']['counted_cents']})
    return {'ok': not mismatches, 'ran': 'yes', 'checked': checked + 1, 'mismatches': mismatches}


# ---- unlisted payees: a model may point at a vendor; that is a mark ---------------------------------------------

def payee_lines(tallied: object) -> str:
    names = [entry['name'] for entry in (tallied or {}).get('owners') or [] if not entry['listed']]
    return labelled('P', names) or 'P00: (every payee is in the vendor list)\n'


def payee_slot(number: int, payees: object, vendors: object) -> str:
    labels = [label for label in store_pieces(payees) if label != 'P00']
    if number > len(labels):
        return EMPTY_SLOT + '\n' + NO_PAYEE + '\n'
    if not [label for label in store_pieces(vendors) if label != 'V00']:
        return EMPTY_SLOT + '\n{"same": "none"}\n'
    return 'Payee: ' + store_pieces(payees)[labels[number - 1]] + '\n'


def slots_quoted(slots: list, payees: object) -> dict:
    picks = quoted([text for slot in slots for text in after('Payee: ', slot)], payees)
    return {'picks': picks, 'quotes': len(picks), 'empty_slots': sum(1 for slot in slots if slot.startswith(EMPTY_SLOT))}


def _words(name: str) -> set:
    return {word for word in norm(name).split() if len(word) >= 3 and word not in GENERIC_WORDS}


def suggestions(tallied: object, payees: object, vendors: object, answers: list) -> dict:
    """What each room said about one unlisted payee. A pick is only a mark. For each pick: do the two names share a
    word (a plain script check), and what the vendor's total and status would be if the two were one. Nothing is merged."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return {'rows': [], 'not_asked': [], 'asked': 0, 'would_change_status': 0}
    known, names = store_pieces(vendors), store_pieces(payees)
    labels = [label for label in names if label != 'P00']
    by_name = {entry['name']: entry for entry in tallied['owners'] if not entry['listed']}
    by_owner = {entry['owner']: entry for entry in tallied['owners']}
    rows = []
    for number, label in enumerate(labels[:PAYEE_SLOTS], 1):
        answer = answers[number - 1] if number <= len(answers) else None
        said = answer.get('same') if isinstance(answer, dict) else None
        ids = [vendor for vendor in pick_ids(answer.get('vendor') if isinstance(answer, dict) else None) if vendor in known and vendor != 'V00']
        payee = by_name[names[label]]
        row = {'payee': label, 'name': names[label], 'said': said if said in ('yes', 'none') else 'no-answer', 'vendor': '', 'vendor_name': '',
               'shares_a_word': 'no', 'own_cents': payee['net_cents'], 'own': payee['net'], 'own_status': payee['status']}
        if said == 'yes' and ids:
            vendor = by_owner.get(ids[0])
            base = vendor['net_cents'] if vendor else 0
            merged = base + payee['net_cents']
            row.update(vendor=ids[0], vendor_name=known[ids[0]], shares_a_word='yes' if _words(names[label]) & _words(known[ids[0]]) else 'no',
                       vendor_cents=base, vendor_amount=base / 100, merged_cents=merged, merged=merged / 100,
                       vendor_status=vendor['status'] if vendor else 'under the threshold', merged_status=status_of(merged, tallied['limits']))
            row['changes_status'] = 'yes' if row['merged_status'] != row['vendor_status'] else 'no'
        rows.append(row)
    return {'rows': rows, 'not_asked': labels[PAYEE_SLOTS:], 'asked': len(rows),
            'would_change_status': sum(1 for row in rows if row.get('changes_status') == 'yes')}


# ---- figures: one labelled line each ---------------------------------------------------------------------------

def _n(count: int, word: str) -> str:
    return '%d %s%s' % (count, word, '' if count == 1 else 's')


def fig_vendors(tallied: object) -> str:
    """VN: one line per vendor or unlisted payee that has a payment in the file."""
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return 'VN01: Nothing was totalled: the starter file is not usable.\n'
    lines = []
    for entry in tallied['owners']:
        who = '%s (%s)' % (entry['name'], entry['entity'] if entry['listed'] else 'NOT IN THE VENDOR LIST')
        status = entry['status']
        if entry['status'] == 'REPORTABLE' and entry['exempt_corporation']:
            status = 'over the threshold, but a corporation: generally exempt by the skill\'s rule, no form counted'
        elif entry['status'] == 'REPORTABLE' and entry['legal'] and entry['entity'] in CORPORATIONS:
            status = 'REPORTABLE (legal services are reportable even for a corporation)'
        text = '%s: %s counted, %s' % (who, _n(entry['counted']['payments'], 'payment'), money(entry['counted']['cents']))
        if entry['refunds']['payments']:
            text += ', and %s of %s' % (_n(entry['refunds']['payments'], 'refund'), money(entry['refunds']['cents']))
        text += '; total %s; %s.' % (money(entry['net_cents']), status)
        if entry['listed'] and entry['net_cents'] > 0:
            text += ' W-9 on file: %s.' % ('yes' if entry['w9_on_file'] else 'NO')
        if entry['flags']:
            text += ' Flags: %s.' % '; '.join(entry['flags'])
        lines.append(text)
    return labelled('VN', lines)


def fig_excluded(tallied: object) -> str:
    """XC: what was left out of a vendor's total, and why."""
    lines = []
    for entry in (tallied or {}).get('owners') or []:
        for key, why in (('processor', 'paid by card or through a payment processor; the processor reports these, not the payer'),
                         ('goods', 'for goods, not services'), ('outside_year', 'dated outside the tax year')):
            if entry[key]['payments']:
                lines.append('%s: %s of %s left out (%s).' % (entry['name'], _n(entry[key]['payments'], 'payment'), money(entry[key]['cents']), why))
    return labelled('XC', lines) or 'XC01: No payment was left out of a total.\n'


def fig_totals(tallied: object, fates_check: object) -> str:
    if not isinstance(tallied, dict) or tallied.get('ran') != 'yes':
        return 'TT01: No totals: the starter file is not usable.\n'
    limits, totals, by_fate = tallied['limits'], tallied['totals'], fates_check['by_fate']
    lines = ['%s, tax year %d.' % (tallied['payer'] or 'Payer not named', tallied['tax_year']),
             'Reportable at %s or more (%s); approaching from %s (%s).'
             % (money(cents(limits['reportable'])), limits['origin'], money(cents(limits['approaching'])), limits['approaching_origin']),
             'Vendors and payees with a payment in the file: %d. Reportable, a form to file: %d, together %s. Approaching: %d. '
             'Corporations over the threshold, no form counted: %d. Payees not in the vendor list: %d.'
             % (totals['owners_with_payments'], totals['reportable'], money(totals['reportable_cents']), totals['approaching'],
                totals['exempt_corporations_over_threshold'], totals['unlisted_payees']),
             'Total counted for all of them: %s.' % money(totals['counted_cents']),
             'Every payment in the file, %d of them, %s: counted %s (%d), refunds %s (%d), card or processor %s (%d), goods %s (%d), '
             'outside the year %s (%d).'
             % (fates_check['payments'], money(fates_check['file_total_cents']), money(by_fate['counts']['cents']), by_fate['counts']['payments'],
                money(by_fate['refund']['cents']), by_fate['refund']['payments'], money(by_fate['processor']['cents']), by_fate['processor']['payments'],
                money(by_fate['goods']['cents']), by_fate['goods']['payments'], money(by_fate['outside-year']['cents']),
                by_fate['outside-year']['payments'])]
    return labelled('TT', lines)


def fig_marks(suggested: object) -> str:
    """MK: what a model suggested about a payee that is not in the vendor list. Marks: nothing was merged."""
    lines = []
    for row in (suggested or {}).get('rows') or []:
        if row['said'] == 'yes' and row['vendor']:
            text = ('A model suggested that the payee "%s" (%s) is the vendor "%s" (%s). The two names %s. Nothing was merged. If they are one, '
                    'the total is %s: %s.' % (row['name'], money(row['own_cents']), row['vendor_name'], money(row['vendor_cents']),
                                             'share a word' if row['shares_a_word'] == 'yes' else 'share no word', money(row['merged_cents']),
                                             row['merged_status']))
            if row['changes_status'] == 'yes':
                text += ' THAT WOULD CHANGE THE STATUS of the vendor (now %s).' % row['vendor_status']
            lines.append(text)
        else:
            lines.append('No vendor of the list was suggested for the payee "%s" (%s).' % (row['name'], money(row['own_cents'])))
    for label in (suggested or {}).get('not_asked') or []:
        lines.append('The payee %s was not asked about: more unlisted payees than this level asks about.' % label)
    return labelled('MK', lines) or 'MK01: Every payee is in the vendor list; no room was asked anything.\n'


def fig_known(input_check: object, tallied: object) -> str:
    """KP input problems, KD doubts about this file, KM what the rules are and where they come from."""
    problems = ['Input problem, %s: %s.' % (entry['where'], entry['detail'].rstrip('.')) for entry in (input_check or {}).get('problems') or []]
    doubts, notes = [], []
    if isinstance(tallied, dict) and tallied.get('ran') == 'yes':
        limits = tallied['limits']
        if limits['known_for_year'] is not None and cents(limits['reportable']) != cents(limits['known_for_year']):
            doubts.append('The file states a threshold of %s, but for tax year %d this level knows %s. The file\'s figure was used.'
                          % (money(cents(limits['reportable'])), limits['year'], money(cents(limits['known_for_year']))))
        if limits['known_for_year'] is None:
            doubts.append('This level does not know the threshold for tax year %d (it is indexed after 2026); the figure stated in the file was used unchecked.'
                          % limits['year'])
        for entry in tallied['owners']:
            for flag in entry['flags']:
                doubts.append('%s: %s.' % (entry['name'], flag))
            if entry['files_a_form'] and entry['owner'] in tallied['filing_blocked_by']:
                doubts.append('%s is reportable and a form cannot be prepared yet: its W-9 or its business type is missing.' % entry['name'])
        notes = ['The skill this level was made from says 600 dollars. That is the threshold for payments made through 2025; for payments made '
                 'in 2026 it is 2,000 (IRS, Form 1099-NEC questions and answers; Publication 15 for 2026), and it is indexed after that.',
                 'Rules applied, as the skill states them: payments for services count and goods do not; a corporation is generally exempt '
                 'unless the payment is for legal services; a payment by card or through a payment processor is reported by the processor.',
                 'The skill also says: get a W-9 before the first payment (without one, backup withholding of 24 percent applies), and file by '
                 'January 31 of the following year. This level checks the W-9 flag only.',
                 'This is a tally, not tax advice. A payment of unknown kind is counted as services so that nothing is missed.']
    return labelled('KP', problems) + labelled('KD', doubts) + labelled('KM', notes) or 'KP01: Nothing could be read.\n'


def figures_sheet(parts: list) -> str:
    sheet = ''.join(part if part.endswith('\n') or not part else part + '\n' for part in parts)
    labels = [label for label, _text in read_labelled(sheet)]
    if len(set(labels)) != len(labels):
        raise ValueError('a label is used twice on the figures sheet')
    return sheet


def expected_counts(input_check: object, tallied: object, suggested: object) -> dict:
    ran = isinstance(tallied, dict) and tallied.get('ran') == 'yes'
    owners = tallied['owners'] if ran else []
    left_out = sum(1 for entry in owners for key in ('processor', 'goods', 'outside_year') if entry[key]['payments'])
    marks = len((suggested or {}).get('rows') or []) + len((suggested or {}).get('not_asked') or [])
    return {'VN': len(owners) if ran else 1, 'XC': left_out or 1, 'TT': 5 if ran else 1, 'MK': marks or 1,
            'KP': len((input_check or {}).get('problems') or []) if ran or (input_check or {}).get('problems') else 1}


# ---- the report -------------------------------------------------------------------------------------------------

def _take(store: object, prefix: str) -> list:
    return [text for label, text in store_pieces(store).items() if re.fullmatch(prefix + r'\d+', label)]


def _bullets(texts: list) -> str:
    return ''.join('- %s\n' % text for text in texts)


def report_main(store: object) -> str:
    return ('## Summary\n\n' + _bullets(_take(store, 'TT')) + '\n## By vendor\n\n' + _bullets(_take(store, 'VN'))
            + '\n## Left out of the totals\n\n' + _bullets(_take(store, 'XC')))


def report_known(store: object) -> str:
    text = '## Known failures and doubts\n\n### Payees that are not in the vendor list\n\n' + _bullets(_take(store, 'MK'))
    for title, prefix in (('Problems in the starter file', 'KP'), ('Doubts about this file', 'KD'), ('The rules, and where they come from', 'KM')):
        lines = _take(store, prefix)
        text += '\n### %s\n\n%s' % (title, _bullets(lines) if lines else 'None.\n')
    return text


def report_join(main: str, known: str) -> str:
    head = ('# Contractor payments and Form 1099-NEC\n\nEvery line that starts with "- " is a line of the figures sheet, pasted whole. '
            'A tally made by scripts; not tax advice; nothing is filed.\n')
    return '\n'.join(part.rstrip('\n') + '\n' for part in (head, main, known))


def report_quoted(report: str, store: object) -> dict:
    lines = quoted(after('- ', report), store)
    return {'figures': lines, 'quotes': len(lines)}


def report_gate(report: str, store: object) -> dict:
    """The report is the sheet and nothing else: no digit outside a pasted line; every line of the sheet is in it."""
    pieces = store_pieces(store)
    wrong = []
    pasted = after('- ', report)
    outside = [line for line in report.split('\n') if not line.startswith('- ')]
    with_digit = [line for line in outside if re.search(r'\d', line.replace('1099-NEC', ''))]
    if with_digit:
        wrong.append('a figure stands outside a pasted line: ' + with_digit[0][:80])
    if [line for line in pasted if line not in set(pieces.values())]:
        wrong.append('a line marked as pasted is not a line of the figures sheet')
    left_out = [label for label, text in pieces.items() if text not in pasted]
    if left_out:
        wrong.append('lines of the figures sheet are not in the report: ' + ', '.join(left_out[:12]))
    tail = report[report.find('## Known failures and doubts'):] if '## Known failures and doubts' in report else ''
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


def receipt(report: str, input_check: object, fates_check: object, tallied: object, tied: object, suggested: object, figures_check: object,
            report_check: object, quotes_check: object) -> dict:
    """`ready` is computed from the gates. `forms_can_be_prepared` is "no" while a reportable vendor lacks a W-9 or a
    business type, a payee is not in the vendor list, or the file had a problem: those are the owner's to settle."""
    def ok(value: object) -> bool:
        return isinstance(value, dict) and value.get('ok') is True
    ran = isinstance(tallied, dict) and tallied.get('ran') == 'yes'
    gates = {'fates': ok(fates_check), 'tie': ok(tied), 'figures': ok(figures_check), 'report': ok(report_check), 'quotes': ok(quotes_check)}
    totals = tallied['totals'] if ran else {}
    flags = sum(len(entry['flags']) for entry in tallied['owners']) if ran else 0
    known = {'input_problems': (input_check or {}).get('problem_count', 0), 'flags_on_vendors': flags,
             'unlisted_payees': totals.get('unlisted_payees', 0), 'reportable_but_blocked': len(tallied['filing_blocked_by']) if ran else 0,
             'suggestions_that_would_change_a_status': (suggested or {}).get('would_change_status', 0),
             'payees_not_asked_about': len((suggested or {}).get('not_asked') or []), 'file_not_usable': 0 if ran else 1}
    blocked = [name for name, count in known.items() if count and name != 'flags_on_vendors']
    return {'ready': all(gates.values()), 'auto_file': False, 'gates': gates, 'forms_can_be_prepared': 'no' if blocked or not ran else 'yes',
            'blocked_by': blocked, 'reportable_vendors': totals.get('reportable', 0), 'approaching_vendors': totals.get('approaching', 0),
            'payments_in_file': (fates_check or {}).get('payments', 0), 'quotes_held_to_a_store': (quotes_check or {}).get('quotes', 0),
            'known_failures': known, 'known_failure_count': sum(known.values()), 'word_count': len(report.split()),
            'summary': 'Contractor payment tally; forms can be prepared: %s.' % ('no' if blocked or not ran else 'yes')}


# ---- dispatch ------------------------------------------------------------------------------------------------

STARTER = 'in/contractor-payments.json'
FIG_FILES = ['out/fig-totals.md', 'out/fig-vendors.md', 'out/fig-excluded.md', 'out/fig-marks.md', 'out/fig-known.md']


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
        return [pattern % number for number in range(1, PAYEE_SLOTS + 1)]

    if station == 'con-check-input':
        return dump(check_input(raw(STARTER)))
    if station == 'con-vendors':
        return vendor_lines(raw(STARTER))
    if station == 'con-vendors-store':
        return make_store(raw('out/vendors.md'), read_labelled(text('out/vendors.md')), 'out/vendors.md')
    if station == 'con-fates':
        return dump(fates(raw(STARTER), data('out/input-check.json')))
    if station == 'con-fates-gate':
        return dump(fates_gate(raw(STARTER), data('out/fates.json')))
    if station == 'con-tally':
        return dump(tally(raw(STARTER), data('out/fates.json')))
    if station == 'con-export':
        return export(data('out/fates.json'), data('out/tally.json'))
    if station == 'con-tie':
        return dump(tie(data('out/tally.json'), text('out/contractor-payments.csv')))
    if station == 'con-payees':
        return payee_lines(data('out/tally.json'))
    if station == 'con-payees-store':
        return make_store(raw('out/payees.md'), read_labelled(text('out/payees.md')), 'out/payees.md')
    if re.fullmatch(r'con-payee-slot-\d\d', station):
        return payee_slot(int(station[-2:]), data('out/payees-store.json'), data('out/vendors-store.json'))
    if station == 'con-payee-slots-quoted':
        return dump(slots_quoted([text(path) for path in numbered('out/payee-slot-%02d.md')], data('out/payees-store.json')))
    if station == 'con-suggestions':
        return dump(suggestions(data('out/tally.json'), data('out/payees-store.json'), data('out/vendors-store.json'),
                                [data(path) for path in numbered('out/same-%02d.json')]))
    if station == 'con-fig-vendors':
        return fig_vendors(data('out/tally.json'))
    if station == 'con-fig-excluded':
        return fig_excluded(data('out/tally.json'))
    if station == 'con-fig-totals':
        return fig_totals(data('out/tally.json'), data('out/fates-check.json'))
    if station == 'con-fig-marks':
        return fig_marks(data('out/suggestions.json'))
    if station == 'con-fig-known':
        return fig_known(data('out/input-check.json'), data('out/tally.json'))
    if station == 'con-figures-sheet':
        return figures_sheet([text(path) for path in FIG_FILES])
    if station == 'con-figures-store':
        return make_store(raw('out/figures.md'), read_labelled(text('out/figures.md')), 'out/figures.md')
    if station == 'con-figures-quoted':
        picks = [{'id': label, 'text': line} for label, line in read_labelled(text('out/figures.md'))]
        return dump({'picks': picks, 'quotes': len(picks)})
    if station == 'con-figures-gate':
        bundle, _error = load(raw(STARTER))
        check, tallied, suggested = data('out/input-check.json'), data('out/tally.json'), data('out/suggestions.json')
        return dump(figures_gate(text('out/figures.md'), [bundle, check, tallied, data('out/fates-check.json'), suggested, KNOWN_THRESHOLDS,
                                                          [600, 2000, 2025, 2026, 24, 31, 1099, 15, 400]],
                                 expected_counts(check, tallied, suggested)))
    if station == 'con-report-main':
        return report_main(data('out/figures-store.json'))
    if station == 'con-report-known':
        return report_known(data('out/figures-store.json'))
    if station == 'con-report-join':
        return report_join(text('out/report-main.md'), text('out/report-known.md'))
    if station == 'con-report-quoted':
        return dump(report_quoted(text('out/report.md'), data('out/figures-store.json')))
    if station == 'con-report-gate':
        return dump(report_gate(text('out/report.md'), data('out/figures-store.json')))
    if station == 'con-quotes-gate':
        return dump(quotes_gate({name: data('out/%s.json' % name) for name in ('figures-quoted', 'payee-slots-quoted', 'report-quoted')}))
    if station == 'con-receipt':
        return dump(receipt(text('out/report.md'), data('out/input-check.json'), data('out/fates-check.json'), data('out/tally.json'),
                            data('out/tie.json'), data('out/suggestions.json'), data('out/figures-check.json'), data('out/report-check.json'),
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
