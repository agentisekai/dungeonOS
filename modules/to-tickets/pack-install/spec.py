"""One table of the To Tickets level, read by install.py and test_steps.py, so the binding and the registered
script rooms can never differ. Matt Pocock's to-tickets skill (MIT), pinned; see CREDITS.md and DESIGN.md."""
SLOTS = 12
PIN = '56ec23c5b2782785d4e65bff9e315b6d3aeb4ef977c174a219e99489fada1995'
SCRIPT = 'tt_steps.py'
PLAN = 'in/plan.md'
GATHER, SLICE, PUBLISH = '1. Gather context', '3. Draft vertical slices', '5. Publish the tickets to the configured tracker'
NN = ['%02d' % k for k in range(1, SLOTS + 1)]

STEPS = []     # binding steps, in level order
SCRIPTS = []   # (station id, label, what it does, inputs, output)
_producer = {}


def _add(rid, heading, mission, inputs, out, checks, constraints=(), station=None, label=None):
    step = {'id': rid, 'source_heading': heading, 'mission': mission, 'inputs': list(inputs),
            'depends_on': sorted({_producer[i] for i in inputs if i in _producer}), 'outputs': [out],
            'checks': checks}
    if constraints:
        step['constraints'] = list(constraints)
    if station:
        step['station_id'] = station
        assert len(inputs) <= 16, rid
        SCRIPTS.append((station, label, mission, tuple(inputs), out))
    STEPS.append(step)
    _producer[out] = rid


def _script(rid, heading, label, purpose, inputs, out, checks, constraints=()):
    _add(rid, heading, 'Script room, no model: ' + purpose, inputs, out, checks, constraints, station='tt-' + rid,
         label=label)


def keys(path, *names):
    return [{'path': path, 'kind': 'json_required_keys', 'expected': list(names)}]


def regex(path, pattern, sample):
    return [{'path': path, 'kind': 'regex_match', 'expected': {'pattern': pattern, 'sample': sample}}]


LABEL_PAGE = (
    'Question: does this one line of a plan ask for a piece of work to be built, changed or shipped? '
    'Read the field line in {slot}. Answer with the label, not the line. '
    'deliver = the line names something to build, change, fix or ship. '
    'context = background, how things are done today, a reason, a rule, a limit or a decision: nothing to build. '
    'Write {out} as {{"work_item_label": "deliver"}} or {{"work_item_label": "context"}}. '
    'Example, another subject: "Paint the garden fence green." -> {{"work_item_label": "deliver"}}; '
    '"We paint it by hand today." -> {{"work_item_label": "context"}}.')

NEED_PAGE = (
    'Question: to build the first work item, must the second one already exist? '
    'In {pair}, build is the work item to build and must_exist is another work item. '
    'Say yes only when build cannot be made or used without what must_exist makes. '
    'Answer with the label. Write {out} as {{"needs_first": "yes"}} or {{"needs_first": "no"}}. '
    'Example, another subject: build "Hang the curtains on the new rail.", must_exist "Fit a curtain rail." '
    '-> {{"needs_first": "yes"}}; build "Fit a curtain rail.", must_exist "Hang the curtains on the new rail." '
    '-> {{"needs_first": "no"}}; build "Buy a rug.", must_exist "Fit a curtain rail." -> {{"needs_first": "no"}}.')
PAIR_SLOTS, GROUP, TIE_SLOTS = 56, 14, 8
PP = ['%02d' % k for k in range(1, PAIR_SLOTS + 1)]
TT = ['%02d' % k for k in range(1, TIE_SLOTS + 1)]
TIE_PAGE = (
    'Question: these two work items each seemed to need the other. Which one must exist first so the other can be '
    'built? In {tie}, A and B are the two work items. Answer with the label: A, B, or neither (neither needs the other). '
    'Write {out} as {{"comes_first": "A"}}, {{"comes_first": "B"}} or {{"comes_first": "neither"}}. '
    'Example, another subject: A "Hang the curtains on the new rail.", B "Fit a curtain rail." -> {{"comes_first": "B"}}; '
    'A "Fit a curtain rail.", B "Hang the curtains on the new rail." -> {{"comes_first": "A"}}; '
    'A "Buy a rug.", B "Fit a curtain rail." -> {{"comes_first": "neither"}}.')

# quest 1: the store (scripts)
_script('store', GATHER, 'Cut the brief into fingerprinted lines',
        'cut in/plan.md into one fingerprinted piece per non-blank line (the store); headings and the Grill Me '
        'decisions section are marked, nothing is dropped.', [PLAN], 'out/store.json',
        keys('out/store.json', 'source_sha256', 'pieces'))
_script('candidates', GATHER, 'Give each plan line a slot',
        'give each non-heading line of the plan part a slot (%d slots); lines beyond them are listed as not_asked.'
        % SLOTS, ['out/store.json'], 'out/candidates.json', keys('out/candidates.json', 'slots', 'not_asked'))
for k in NN:
    _script('slot-' + k, GATHER, 'Cut slot %s' % k, 'write the line of slot %s, or EMPTY-SLOT with its answer.' % k,
            ['out/store.json', 'out/candidates.json'], 'out/slot-%s.txt' % k,
            regex('out/slot-%s.txt' % k, r'\A(EMPTY-SLOT\n\{"work_item_label": "context"\}|\{"line_id": "L[0-9]+")',
                  '{"line_id": "L1"'))

# quest 2: what each line is (one model room per slot, then a counting script)
for k in NN:
    slot, out = 'out/slot-%s.txt' % k, 'out/label-%s.json' % k
    _add('label-' + k, SLICE, LABEL_PAGE.format(slot=slot, out=out), [slot], out,
         [{'path': out, 'kind': 'json_one_of', 'expected': {'key': 'work_item_label', 'allowed': ['deliver', 'context']}}])
_script('collect-labels', SLICE, 'Count the labels',
        'collect the %d labels into one map; count asked, deliver, context, empty and not asked.' % SLOTS,
        ['out/candidates.json'] + ['out/label-%s.json' % k for k in NN], 'out/labels.json',
        keys('out/labels.json', 'labels', 'deliver', 'counts'))

# quest 3: what must exist before what: one small question per ordered pair of work items (enumerated by a
# script; all pairs of up to 8 work items, above that the pairs sharing most content words, the rest reported),
# then scripts assemble the graph and remove implied blockers (transitive reduction)
_script('pairs', SLICE, 'List the ordered pairs of work items',
        'list every ordered pair (build, must exist first) of work items, at most %d; above that the pairs whose '
        'lines share most content words, the rest listed as not asked.' % PAIR_SLOTS,
        ['out/store.json', 'out/labels.json'], 'out/pairs.json', keys('out/pairs.json', 'pairs', 'not_asked'))
for k in PP:
    _script('pair-' + k, SLICE, 'Cut pair %s' % k, 'write the two lines of pair %s, or EMPTY-SLOT with its answer.' % k,
            ['out/pairs.json'], 'out/pair-%s.txt' % k,
            regex('out/pair-%s.txt' % k, r'\A(EMPTY-SLOT\n\{"needs_first": "no"\}|\{"build": ")', '{"build": "'))
for k in PP:
    pair, out = 'out/pair-%s.txt' % k, 'out/need-%s.json' % k
    _add('need-' + k, SLICE, NEED_PAGE.format(pair=pair, out=out), [pair], out,
         [{'path': out, 'kind': 'json_one_of', 'expected': {'key': 'needs_first', 'allowed': ['yes', 'no']}}])
for g in range(1, PAIR_SLOTS // GROUP + 1):
    _script('collect-needs-%d' % g, SLICE, 'Collect pair answers, group %d' % g,
            'collect the answers of pairs %d to %d.' % (g * GROUP - GROUP + 1, g * GROUP),
            ['out/pairs.json'] + ['out/need-%02d.json' % k for k in range(g * GROUP - GROUP + 1, g * GROUP + 1)],
            'out/needs-%d.json' % g, keys('out/needs-%d.json' % g, 'answers'))
NEEDS = ['out/needs-%d.json' % g for g in range(1, PAIR_SLOTS // GROUP + 1)]
_script('ties', SLICE, 'Find pairs that said yes both ways',
        'list the pairs whose two work items each seemed to need the other (at most %d; the rest listed as not asked).'
        % TIE_SLOTS, ['out/store.json', 'out/labels.json', 'out/pairs.json'] + NEEDS, 'out/ties.json',
        keys('out/ties.json', 'ties', 'not_asked'))
for k in TT:
    _script('tie-' + k, SLICE, 'Cut tie %s' % k, 'write the two lines of tie %s, or EMPTY-SLOT with its answer.' % k,
            ['out/ties.json'], 'out/tie-%s.txt' % k,
            regex('out/tie-%s.txt' % k, r'\A(EMPTY-SLOT\n\{"comes_first": "neither"\}|\{"A": ")', '{"A": "'))
for k in TT:
    tie, out = 'out/tie-%s.txt' % k, 'out/order-%s.json' % k
    _add('order-' + k, SLICE, TIE_PAGE.format(tie=tie, out=out), [tie], out,
         [{'path': out, 'kind': 'json_one_of', 'expected': {'key': 'comes_first', 'allowed': ['A', 'B', 'neither']}}])
_script('collect-blockers', SLICE, 'Assemble the blocker graph',
        'make the blocker map from the yes answers, keep the tie answer\'s direction for a pair that said yes both ways, '
        'remove implied blockers (transitive reduction), mark a cycle; count asked, yes, no, unreadable, ties, not asked.',
        ['out/labels.json', 'out/pairs.json'] + NEEDS + ['out/ties.json'] + ['out/order-%s.json' % k for k in TT],
        'out/edges.json', keys('out/edges.json', 'blocked_by', 'counts'))

# quest 4: the draft and its receipt (script, read back by the quote lock against the brief)
DRAFT = 'out/ticket-plan.json'
DRAFT_CHECKS = [
    {'path': DRAFT, 'kind': 'json_ref_integrity',
     'expected': {'array_key': 'tickets', 'id_key': 'id', 'refs_key': 'blocked_by', 'acyclic': True}},
]
DRAFT_LOCKS = [
    {'id': 'quotes-are-brief-lines', 'check': {'path': DRAFT, 'kind': 'json_pieces_match_store',
     'expected': {'store': 'out/store.json', 'source': PLAN, 'key': 'tickets', 'id_key': 'line_id',
                  'text_key': 'what_to_build', 'min': 1, 'max': SLOTS}}},
    {'id': 'ticket-fields', 'check': {'path': DRAFT, 'kind': 'json_array_item_keys',
     'expected': {'array_key': 'tickets', 'min_items': 1,
                  'required_keys': ['id', 'title', 'line_id', 'what_to_build', 'blocked_by', 'file', 'markdown']}}},
    {'id': 'receipt-computed', 'check': {'path': DRAFT, 'kind': 'json_subset',
     'expected': {'format': 'to-tickets local files', 'every_line_accounted': True, 'ids_in_dependency_order': True}}},
]
_script('draft', PUBLISH, 'Number, assemble and receipt the tickets',
        'number the work items 01.. blockers first, paste each work item line as What to build, make the local '
        'ticket files, list every other line in left_out with its reason, count everything, compute ready.',
        [PLAN, 'out/store.json', 'out/candidates.json', 'out/labels.json', 'out/edges.json'], DRAFT, DRAFT_CHECKS,
        DRAFT_LOCKS)
LEVEL_CHECKS = list(DRAFT_CHECKS)


def binding(worker, planner):
    return {
        'library_id': PIN[:16], 'source_sha256': PIN,
        'mission': 'Break the approved plan into to-tickets local ticket files: one ticket per work item line, '
                   'blockers named, every other line accounted for.',
        'model': worker, 'planner': planner,
        'inputs': {PLAN: None}, 'outputs': [DRAFT], 'checks': LEVEL_CHECKS, 'resources': {},
        'room_order': 'script', 'source_sections': 'record',
        'steps': STEPS,
    }
