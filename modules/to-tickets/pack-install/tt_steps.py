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


# --- quest 3: what must exist before what (one question per ordered pair) ------------------------------------

PAIR_SLOTS = 56          # all ordered pairs of up to 8 work items; above that the pairs sharing most words first
GROUP = 14               # answers per collecting script (a script room takes at most 15 inputs)
STOP = set("""the a an and or of to for from with without into onto on in at by as is are be it its this that these
those each every can will must may should all any one two new existing their them they who which when where than
then also only own out up down page list let make add show send from use using used about after before day week""".split())


def words(text):
    return {w for w in re.findall(r'[a-z]+', text.casefold()) if len(w) >= 4 and w not in STOP}


def pairs(store, labels):
    """Every ordered pair (build B, must A exist first) of work items, in plan order. More than PAIR_SLOTS: the
    pairs whose two lines share the most content words are asked; the rest are listed as not asked."""
    items = [piece(store, i) for i in labels['deliver']]
    every = [(b, a) for b in items for a in items if a['id'] != b['id']]
    if len(every) > PAIR_SLOTS:
        ranked = sorted(range(len(every)), key=lambda n: (-len(words(every[n][0]['text']) & words(every[n][1]['text'])), n))
        keep = sorted(ranked[:PAIR_SLOTS])
    else:
        keep = list(range(len(every)))
    asked = [every[n] for n in keep]
    return {'cap': PAIR_SLOTS, 'rule': 'all ordered pairs; above the cap, the pairs sharing most content words',
            'pairs': [{'slot': k + 1, 'build': b['id'], 'build_text': b['text'], 'must_exist': a['id'],
                       'must_exist_text': a['text']} for k, (b, a) in enumerate(asked)],
            'not_asked': [{'build': b['id'], 'must_exist': a['id']} for n, (b, a) in enumerate(every) if n not in keep]}


def pair_file(prs, k):
    p = next((x for x in prs['pairs'] if x['slot'] == k), None)
    if p is None:
        return EMPTY + '\n' + json.dumps({'needs_first': 'no'}) + '\n'
    return json.dumps({'build': p['build_text'], 'must_exist': p['must_exist_text']}, ensure_ascii=False) + '\n'


def collect_needs(prs, group, answers):
    out = {}
    for k in range(group * GROUP - GROUP + 1, group * GROUP + 1):
        if any(x['slot'] == k for x in prs['pairs']):
            ans = answers.get(k)
            said = ans.get('needs_first') if isinstance(ans, dict) else None
            out[str(k)] = said.strip().casefold() if isinstance(said, str) else None
    return {'group': group, 'answers': out}


def reachable(graph, start, skip_edge=None):
    seen, todo = set(), [start]
    while todo:
        node = todo.pop()
        for nxt in graph.get(node, []):
            if (node, nxt) == skip_edge or nxt in seen:
                continue
            seen.add(nxt)
            todo.append(nxt)
    return seen


TIE_SLOTS = 8


def yes_edges(labels, prs, groups):
    answers = {}
    for g in groups:
        answers.update(g.get('answers', {}) if isinstance(g, dict) else {})
    needs = {i: [] for i in labels['deliver']}
    counts = {'pairs_asked': len(prs['pairs']), 'yes': 0, 'no': 0, 'unreadable': 0, 'pairs_not_asked': len(prs['not_asked'])}
    for p in prs['pairs']:
        said = answers.get(str(p['slot']))
        if said == 'yes':
            counts['yes'] += 1
            needs[p['build']].append(p['must_exist'])
        elif said == 'no':
            counts['no'] += 1
        else:
            counts['unreadable'] += 1
    return needs, counts


def ties(store, labels, prs, groups):
    """Pairs answered yes in both directions (each seemed to need the other): a contradiction a script can see.
    Each goes to one small tie question; more than TIE_SLOTS are listed as not asked."""
    needs, _ = yes_edges(labels, prs, groups)
    order = labels['deliver']
    found = [(a, b) for i, a in enumerate(order) for b in order[i + 1:] if b in needs[a] and a in needs[b]]
    return {'cap': TIE_SLOTS,
            'ties': [{'slot': k + 1, 'a': a, 'a_text': piece(store, a)['text'], 'b': b, 'b_text': piece(store, b)['text']}
                     for k, (a, b) in enumerate(found[:TIE_SLOTS])],
            'not_asked': [{'a': a, 'b': b} for a, b in found[TIE_SLOTS:]]}


def tie_file(tie_list, k):
    t = next((x for x in tie_list['ties'] if x['slot'] == k), None)
    if t is None:
        return EMPTY + '\n' + json.dumps({'comes_first': 'neither'}) + '\n'
    return json.dumps({'A': t['a_text'], 'B': t['b_text']}, ensure_ascii=False) + '\n'


def collect_blockers(labels, prs, groups, tie_list=None, orders=None):
    """Assemble the graph from the yes answers; a pair that said yes both ways keeps only the direction its tie
    question chose (none for "neither" or a tie not asked, both listed); then drop implied blockers (transitive
    reduction, script). A cycle left after that is kept as it is: the draft's lock refuses it."""
    needs, counts = yes_edges(labels, prs, groups)
    tie_list, orders = tie_list or {'ties': [], 'not_asked': []}, orders or {}
    settled = []
    for t in tie_list['ties'] + tie_list['not_asked']:
        a, b = t['a'], t['b']
        if a in needs[b]:
            needs[b].remove(a)
        if b in needs[a]:
            needs[a].remove(b)
        said = orders.get(t.get('slot')) if 'slot' in t else None
        said = said.get('comes_first') if isinstance(said, dict) else None
        said = said.strip().casefold() if isinstance(said, str) else None
        if said == 'a':
            needs[b].append(a)
        elif said == 'b':
            needs[a].append(b)
        settled.append({'a': a, 'b': b, 'tie_answer': said if 'slot' in t else 'not asked (over the cap)'})
    counts['ties'] = len(settled)
    cyclic = any(node in reachable(needs, node) for node in needs)
    implied = []
    if not cyclic:
        for b in needs:
            for a in list(needs[b]):
                if a in reachable(needs, b, skip_edge=(b, a)):
                    needs[b].remove(a)
                    implied.append({'build': b, 'must_exist': a})
    counts['implied_removed'] = len(implied)
    return {'blocked_by': needs, 'implied_removed': implied, 'cycle': cyclic, 'counts': counts, 'ties': settled,
            'pairs_not_asked': prs['not_asked'] + [{'tie_not_asked': t} for t in tie_list['not_asked']],
            'refused_picks': []}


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
    if edges.get('pairs_not_asked'):
        unknown.append('%d ordered pairs were not asked (over the %d-pair cap); a blocker among them is unknown'
                       % (len(edges['pairs_not_asked']), PAIR_SLOTS))
    return {'format': 'to-tickets local files', 'feature_slug': feature, 'source_sha256': store['source_sha256'],
            'tickets': tickets, 'left_out': left_out,
            'counts': {'lines': len(store['pieces']), 'tickets': len(tickets), 'left_out': len(left_out),
                       'labels': labels['counts'], 'blockers': edges['counts']},
            'cycle_free': cycle_free, 'every_line_accounted': accounted, 'ids_in_dependency_order': ordered,
            'not_done': unknown,
            'implied_blockers_removed': edges.get('implied_removed', []),
            'ready': bool(tickets) and cycle_free and accounted and ordered and not cands['not_asked']
            and not edges.get('pairs_not_asked')}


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
    if station == 'tt-pairs':
        return dumps(pairs(data('out/store.json'), data('out/labels.json')))
    m = re.fullmatch(r'tt-pair-(\d\d)', station or '')
    if m:
        return pair_file(data('out/pairs.json'), int(m.group(1)))
    m = re.fullmatch(r'tt-collect-needs-(\d)', station or '')
    if m:
        g = int(m.group(1))
        return dumps(collect_needs(data('out/pairs.json'), g,
                                   {k: data('out/need-%02d.json' % k) for k in range(g * GROUP - GROUP + 1, g * GROUP + 1)}))
    groups = lambda: [data('out/needs-%d.json' % g) for g in range(1, PAIR_SLOTS // GROUP + 1)]  # noqa: E731
    if station == 'tt-ties':
        return dumps(ties(data('out/store.json'), data('out/labels.json'), data('out/pairs.json'), groups()))
    m = re.fullmatch(r'tt-tie-(\d\d)', station or '')
    if m:
        return tie_file(data('out/ties.json'), int(m.group(1)))
    if station == 'tt-collect-blockers':
        return dumps(collect_blockers(data('out/labels.json'), data('out/pairs.json'), groups(), data('out/ties.json'),
                                      {k: data('out/order-%02d.json' % k) for k in range(1, TIE_SLOTS + 1)}))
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
