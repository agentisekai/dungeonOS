"""Script rooms of the To Tickets level (Matt Pocock's to-tickets skill, MIT; see CREDITS.md).

One file, standard library only, dispatching on contract["station_id"]. Every script is a general part: the slot
number is the only difference between slot rooms. Scripts cut, number, paste, count and assemble; no script
decides what a line means (model rooms do, one small question each) and no script or model deletes a line: every
line of the brief ends in a ticket or in `left_out` with its reason.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

SLOTS = 12
EMPTY = 'EMPTY-SLOT'
DECISIONS = re.compile(r'^#{1,6}\s*Approved Grill Me Decisions\s*$', re.I)
HEADING = re.compile(r'^(#{1,6})\s+(.*\S)\s*$')
ITEM = re.compile(r'^\s*(?:\d{1,3}[.)]|[-*+])\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$')


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, indent=1) + '\n'


# --- quest 1: the store ----------------------------------------------------------------------------------------

def make_store(plan):
    """One piece per non-blank line of the brief. The text kept is the line without its list marker, so it
    occurs in the brief byte for byte (the quote lock with `source` proves that)."""
    pieces, section, heading = [], 'plan', ''
    for line in plan.splitlines():
        if not line.strip():
            continue
        m = HEADING.match(line)
        if m:
            kind, text = 'heading', m.group(2)
            if DECISIONS.match(line.strip()):
                section = 'decisions'
            heading = text
        else:
            m = ITEM.match(line)
            kind, text = ('item', m.group(1)) if m else ('text', line.strip())
        pieces.append({'id': 'L%d' % (len(pieces) + 1), 'text': text, 'sha256': sha(text), 'kind': kind,
                       'section': section, 'under_heading': heading if kind != 'heading' else ''})
    return {'source_sha256': sha(plan), 'pieces': pieces}


def candidates(store):
    """Which lines get a slot: every line of the plan part that is not a heading, in order, first SLOTS of them.
    More is reported as not_asked, never dropped."""
    lines = [p for p in store['pieces'] if p['section'] == 'plan' and p['kind'] != 'heading']
    return {'n_slots': SLOTS,
            'slots': [{'slot': k + 1, 'line_id': p['id']} for k, p in enumerate(lines[:SLOTS])],
            'not_asked': [p['id'] for p in lines[SLOTS:]],
            'headings': [p['id'] for p in store['pieces'] if p['kind'] == 'heading'],
            'decisions': [p['id'] for p in store['pieces'] if p['section'] == 'decisions' and p['kind'] != 'heading']}


def slot_of(cands, k):
    return next((s for s in cands['slots'] if s['slot'] == k), None)


def piece(store, line_id):
    return next(p for p in store['pieces'] if p['id'] == line_id)


def slot_file(store, cands, k):
    s = slot_of(cands, k)
    if s is None:
        return EMPTY + '\n' + json.dumps({'work_item_label': 'context'}) + '\n'
    p = piece(store, s['line_id'])
    return json.dumps({'line_id': p['id'], 'line': p['text'], 'under_heading': p['under_heading']},
                      ensure_ascii=False) + '\n'


# --- quest 2: what each line is --------------------------------------------------------------------------------

def label_of(answer):
    if not isinstance(answer, dict):
        return None
    value = answer.get('work_item_label')
    return value.strip().casefold() if isinstance(value, str) else None


def collect_labels(cands, answers):
    labels, empty, odd = {}, [], []
    for k in range(1, SLOTS + 1):
        s = slot_of(cands, k)
        if s is None:
            empty.append(k)
            continue
        value = label_of(answers.get(k))
        if value not in ('deliver', 'context'):
            odd.append(k)          # the gate refuses this; kept visible if it ever gets through
            value = 'context'
        labels[s['line_id']] = value
    deliver = [i for i, v in labels.items() if v == 'deliver']
    return {'labels': labels, 'deliver': deliver, 'counts': {'asked': len(labels), 'deliver': len(deliver),
            'context': len(labels) - len(deliver), 'empty_slots': len(empty), 'not_asked': len(cands['not_asked'])},
            'empty_slots': empty, 'unreadable_slots': odd}


# --- quest 3: what blocks each work item -----------------------------------------------------------------------

def kit_file(store, cands, labels, k):
    s = slot_of(cands, k)
    deliver = labels['deliver']
    if s is None or s['line_id'] not in deliver or len(deliver) < 2:
        return EMPTY + '\n' + json.dumps({'has_blocker': 'no'}) + '\n'
    item = piece(store, s['line_id'])
    others = [piece(store, i) for i in deliver if i != s['line_id']]
    return json.dumps({'source_sha256': store['source_sha256'],
                       'item': {'id': item['id'], 'text': item['text']},
                       'pieces': [{'id': p['id'], 'text': p['text'], 'sha256': p['sha256']} for p in others]},
                      ensure_ascii=False) + '\n'


def collect_blockers(cands, labels, answers):
    deliver = set(labels['deliver'])
    blocked_by, refused, counts = {}, [], {'asked': 0, 'yes': 0, 'no': 0, 'empty': 0}
    for k in range(1, SLOTS + 1):
        s = slot_of(cands, k)
        if s is None or s['line_id'] not in deliver or len(deliver) < 2:
            counts['empty'] += 1
            continue
        counts['asked'] += 1
        ans = answers.get(k) if isinstance(answers.get(k), dict) else {}
        said = str(ans.get('has_blocker', '')).strip().casefold()
        refs = []
        if said == 'yes':
            counts['yes'] += 1
            picks = ans.get('blockers')
            picks = [picks] if isinstance(picks, dict) else picks if isinstance(picks, list) else []
            for p in picks:
                ref = p.get('id') if isinstance(p, dict) else None
                if ref in deliver and ref != s['line_id'] and ref not in refs:
                    refs.append(ref)
                else:
                    refused.append({'slot': k, 'pick': ref})
        else:
            counts['no'] += 1
        blocked_by[s['line_id']] = refs
    return {'blocked_by': blocked_by, 'counts': counts, 'refused_picks': refused}


# --- quest 4: the draft and the receipt ------------------------------------------------------------------------

def slug(text, words=6):
    s = re.sub(r'[^a-z0-9]+', '-', text.casefold()).strip('-')
    return '-'.join(s.split('-')[:words]) or 'ticket'


def title_of(text):
    """A short name made by a script from the line itself: the first sentence, leading 'Deliver a/an/the' taken
    off, at most eight words. Not written by a model."""
    first = re.split(r'(?<=[.!?])\s', text.strip(), maxsplit=1)[0].rstrip('.!?')
    first = re.sub(r'^(deliver|build|add|create|make)\s+(a|an|the)\s+', lambda m: m.group(1) + ' ', first, flags=re.I)
    words = first.split()
    title = ' '.join(words[:8]) + (' ...' if len(words) > 8 else '')
    return title[:1].upper() + title[1:]


def dependency_order(ids, blocked_by):
    """Blockers first; among the free ones, plan order. Returns (order, cycle_free)."""
    done, order, left = set(), [], list(ids)
    while left:
        free = [i for i in left if all(b in done for b in blocked_by.get(i, []))]
        if not free:
            return order + left, False
        order.append(free[0])
        done.add(free[0])
        left.remove(free[0])
    return order, True


def draft(plan, store, cands, labels, edges):
    deliver = labels['deliver']
    order, cycle_free = dependency_order(deliver, edges['blocked_by'])
    number = {line_id: '%02d' % (n + 1) for n, line_id in enumerate(order)}
    title_piece = next((p for p in store['pieces'] if p['kind'] == 'heading'), None)
    feature = slug(title_piece['text']) if title_piece else 'plan'
    tickets = []
    for line_id in order:
        p = piece(store, line_id)
        nn, title = number[line_id], title_of(p['text'])
        blockers = sorted(number[b] for b in edges['blocked_by'].get(line_id, []))
        blocked_text = ', '.join('%s (%s)' % (b, title_of(piece(store, order[int(b) - 1])['text'])) for b in blockers) \
            or 'None (can start immediately)'
        markdown = ('# %s: %s\n\n**What to build:** %s\n\n**Blocked by:** %s\n\n**Status:** ready-for-agent\n\n'
                    '- [ ] Acceptance criteria: not written by this module; add them at review\n'
                    % (nn, title, p['text'], blocked_text))
        tickets.append({'id': nn, 'title': title, 'line_id': line_id, 'what_to_build': p['text'],
                        'blocked_by': blockers, 'file': '.scratch/%s/issues/%s-%s.md' % (feature, nn, slug(title)),
                        'markdown': markdown})
    left_out = []
    for p in store['pieces']:
        if p['id'] in number:
            continue
        if p['kind'] == 'heading':
            reason = 'heading'
        elif p['section'] == 'decisions':
            reason = 'Grill Me decision: kept as context, not a ticket'
        elif p['id'] in cands['not_asked']:
            reason = 'not asked: more lines than the %d slots' % SLOTS
        else:
            reason = 'labelled context (background, reason, rule or decision; nothing to build)'
        left_out.append({'line_id': p['id'], 'text': p['text'], 'reason': reason})
    accounted = len(tickets) + len(left_out) == len(store['pieces'])
    ordered = all(all(b < t['id'] for b in t['blocked_by']) for t in tickets) and \
        [t['id'] for t in tickets] == ['%02d' % (n + 1) for n in range(len(tickets))]
    unknown = ['acceptance criteria are not written by this module',
               'not published to a tracker; the markdown is the local-file form',
               'whether each ticket is a vertical slice is not judged (a review job)',
               'wide refactors are not sequenced expand-contract']
    if edges['refused_picks']:
        unknown.append('%d blocker picks were refused (not a work item, or the item itself)' % len(edges['refused_picks']))
    return {'format': 'to-tickets local files', 'feature_slug': feature, 'source_sha256': store['source_sha256'],
            'tickets': tickets, 'left_out': left_out,
            'counts': {'lines': len(store['pieces']), 'tickets': len(tickets), 'left_out': len(left_out),
                       'labels': labels['counts'], 'blockers': edges['counts']},
            'cycle_free': cycle_free, 'every_line_accounted': accounted, 'ids_in_dependency_order': ordered,
            'not_done': unknown,
            'ready': bool(tickets) and cycle_free and accounted and ordered and not cands['not_asked']}


# --- dispatch --------------------------------------------------------------------------------------------------

def run(station, root):
    root = Path(root)

    def text(path):
        return (root / path).read_text(encoding='utf-8')

    def data(path):
        raw = text(path)
        if raw.startswith(EMPTY):
            raw = raw.split('\n', 1)[1]
        try:
            return json.loads(raw)
        except ValueError:
            return None

    if station == 'tt-store':
        return dumps(make_store(text('in/plan.md')))
    if station == 'tt-candidates':
        return dumps(candidates(data('out/store.json')))
    m = re.fullmatch(r'tt-slot-(\d\d)', station or '')
    if m:
        return slot_file(data('out/store.json'), data('out/candidates.json'), int(m.group(1)))
    if station == 'tt-collect-labels':
        return dumps(collect_labels(data('out/candidates.json'),
                                    {k: data('out/label-%02d.json' % k) for k in range(1, SLOTS + 1)}))
    m = re.fullmatch(r'tt-kit-(\d\d)', station or '')
    if m:
        return kit_file(data('out/store.json'), data('out/candidates.json'), data('out/labels.json'), int(m.group(1)))
    if station == 'tt-collect-blockers':
        return dumps(collect_blockers(data('out/candidates.json'), data('out/labels.json'),
                                      {k: data('out/block-%02d.json' % k) for k in range(1, SLOTS + 1)}))
    if station == 'tt-draft':
        return dumps(draft(text('in/plan.md'), data('out/store.json'), data('out/candidates.json'),
                           data('out/labels.json'), data('out/edges.json')))
    raise ValueError('unknown station ' + repr(station))


def main():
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
