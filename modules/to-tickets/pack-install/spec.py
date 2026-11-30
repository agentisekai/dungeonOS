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

BLOCK_PAGE = (
    'Question: must one of the other work items be finished before this item can start? '
    'In {kit}, item is this item; pieces are the other items with ids. '
    'Say yes only when the words of this item need something another item makes. If another item needs this one, '
    'that is not a blocker of this item. '
    'Write {out}. No blocker: {{"has_blocker": "no"}}. Blocker: {{"has_blocker": "yes", "blockers": [{{"id": "<id>"}}]}} '
    'Example, another subject: item "Hang the curtains on the new rail.", pieces '
    'L5 "Fit a curtain rail." and L6 "Buy a rug." -> {{"has_blocker": "yes", "blockers": [{{"id": "L5"}}]}}; '
    'item "Fit a curtain rail.", pieces L7 "Hang the curtains on the new rail." -> {{"has_blocker": "no"}}.')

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

# quest 3: what blocks each work item (a kit script and one model room per slot, then a collecting script)
for k in NN:
    kit = 'out/kit-%s.txt' % k
    _script('kit-' + k, SLICE, 'Kit for blocker slot %s' % k,
            'write slot %s\'s work item and the other work items as a store, or EMPTY-SLOT when it is not a work '
            'item or there is no other one.' % k, ['out/store.json', 'out/candidates.json', 'out/labels.json'], kit,
            regex(kit, r'\A(EMPTY-SLOT\n\{"has_blocker": "no"\}|\{"source_sha256": "[0-9a-f]{64}", "item")',
                  '{"source_sha256": "' + '0' * 64 + '", "item"'))
for k in NN:
    kit, out = 'out/kit-%s.txt' % k, 'out/block-%s.json' % k
    _add('block-' + k, SLICE, BLOCK_PAGE.format(kit=kit, out=out), [kit], out,
         [{'path': out, 'kind': 'json_one_of', 'expected': {'key': 'has_blocker', 'allowed': ['yes', 'no']}}],
         constraints=[{'id': 'a-yes-points', 'when': {'path': out, 'key': 'has_blocker', 'equals': 'yes'},
                       'check': {'path': out, 'kind': 'json_pieces_match_store',
                                 'expected': {'store': kit, 'key': 'blockers', 'ids_only': True, 'min': 1,
                                              'max': SLOTS - 1}}}])
_script('collect-blockers', SLICE, 'Collect the blockers',
        'collect the blocker answers into one map of work item to blockers; count asked, yes, no, empty; '
        'refused picks are listed.', ['out/candidates.json', 'out/labels.json'] + ['out/block-%s.json' % k for k in NN],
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
