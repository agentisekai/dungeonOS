"""Resumable design-tree interviews in DoctorWorkbench custody, without execution grants."""
from copy import deepcopy
import hashlib
import json
import re
import uuid

from .doctor_sessions import digest, owner_text, source_stamp

_NODE_KEYS = {'id', 'kind', 'question', 'recommendation', 'reason', 'requires'}
_ID = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,63}\Z')


def _source(workbench, module_id, expected_name, *, method=True):
    module = workbench.service.module_library.candidate(module_id)
    text = module.get('source_markdown')
    if module.get('name') != expected_name or not isinstance(text, str) or not 0 < len(text.encode()) <= 65536:
        raise ValueError('Select the complete named source module: ' + expected_name)
    if hashlib.sha256(text.encode()).hexdigest() != module.get('source_sha256'):
        raise ValueError('Module source differs from its pinned digest')
    owner_text(text, limit=65536)
    from .source_fidelity import frontmatter
    if method and frontmatter(text)[0].get('name') != expected_name:
        raise ValueError('The source declaration must match the selected named skill')
    if module.get('library_id'):
        current = workbench.service.library.snapshot(module['library_id'], budget=64)
        if current['sha256'] != module['source_sha256']:
            raise ValueError('The catalog source changed; retain this version for review and select a current source')
    return {key: deepcopy(module[key]) for key in ('module_id', 'name', 'source_markdown', 'source_sha256',
                                                   'source', 'source_author', 'source_version')}


def _current(workbench, session_id, revision=None):
    record = workbench._read(session_id)
    if record.get('mode') != 'module_build' or (revision is not None and type(revision) is not int):
        raise ValueError('Select a module-building interview and its current revision')
    if revision is not None and revision != record['revision']:
        raise ValueError('The builder interview changed; reload before continuing')
    workbench.current(record)
    snapshot = workbench.snapshot(record)
    for index, pinned in enumerate(snapshot['sources']):
        if _source(workbench, pinned['module_id'], pinned['name'], method=index < 2) != pinned:
            raise ValueError('Pinned builder source changed; start a fresh interview')
    from .module_evidence import files
    files(workbench, record)
    return record, snapshot


def _editable(workbench, session_id, revision):
    record, snapshot = _current(workbench, session_id, revision)
    if record['revision'] >= 128:
        raise ValueError('This bounded interview reached its revision limit; retain it and start a new session')
    return record, snapshot


def _node(value):
    if not isinstance(value, dict) or (set(value) - (_NODE_KEYS | {'source_requirement', 'artifact_requirement'}) or _NODE_KEYS - set(value)) or not isinstance(value['id'], str) or not _ID.fullmatch(value['id']):
        raise ValueError('A decision requires exact bounded fields and a stable ID')
    if value['kind'] not in ('decision', 'fact'):
        raise ValueError('Separate owner decisions from factual prerequisites')
    for key, maximum in (('question', 2000), ('recommendation', 2000), ('reason', 2000)):
        owner_text(value[key], optional=key != 'question', limit=maximum)
    deps = value['requires']
    if not isinstance(deps, list) or len(deps) > 16 or any(not isinstance(x, str) or not _ID.fullmatch(x) for x in deps) or len(set(deps)) != len(deps):
        raise ValueError('Decision prerequisites must be distinct bounded IDs')
    requirement = value.get('source_requirement')
    if requirement is not None:
        if value['kind'] != 'fact' or not isinstance(requirement, dict) or set(requirement) != {'module_id', 'quote'}:
            raise ValueError('Only factual prerequisites can declare a source-contains predicate')
        if not isinstance(requirement['module_id'], str) or not re.fullmatch(r'[a-f0-9]{64}', requirement['module_id']):
            raise ValueError('A source predicate requires an exact module ID')
        owner_text(requirement['quote'], limit=4000)
    clean = {**deepcopy(value), 'source_requirement': deepcopy(requirement)}
    for field in ('question', 'recommendation', 'reason'):
        clean[field] = value[field].strip()
    if requirement is not None:
        clean['source_requirement']['quote'] = requirement['quote'].strip()
    artifact = clean.pop('artifact_requirement', None)
    if artifact is not None:
        if value['kind'] != 'fact' or requirement is not None:
            raise ValueError('Only facts may declare one supplied-text or pinned-source predicate')
        from .module_evidence import requirement as evidence_requirement
        clean['artifact_requirement'] = evidence_requirement(artifact)
    return clean


def _graph(nodes):
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 32:
        raise ValueError('Propose one to 32 explicit design decisions or facts')
    clean = [_node(value) for value in nodes]
    by_id = {value['id']: value for value in clean}
    if len(by_id) != len(clean):
        raise ValueError('Decision IDs must be unique')
    if any(not set(node['requires']) <= by_id.keys() for node in clean):
        raise ValueError('Every prerequisite must name a declared decision or fact')
    settled = set()
    while len(settled) < len(clean):
        ready = {node['id'] for node in clean if set(node['requires']) <= settled} - settled
        if not ready:
            raise ValueError('Design decisions contain a dependency cycle')
        settled.update(ready)
    if len(json.dumps(clean, ensure_ascii=False).encode()) > 65536:
        raise ValueError('The design tree exceeds its total byte budget')
    return clean


def _ready(record):
    resolved = set(record['resolutions'])
    return [node for node in record['nodes'] if node['id'] not in resolved and set(node['requires']) <= resolved]


def _review(record, snapshot):
    result = {'schema': 'module-design-packet-v1', 'profile': 'grill-me-design-tree-v1',
            'session_id': record['session_id'], 'revision': record['revision'],
            'board_id': record['board_id'], 'board_revision_id': record['board_revision_id'],
            'source_pins': [{key: source[key] for key in ('module_id', 'name', 'source_sha256', 'source_author', 'source_version')}
                            for source in snapshot['sources']],
            'target_module_id': snapshot.get('target_module_id'),
            'objective': snapshot['objective'], 'supplied_context': snapshot['supplied_context'],
            'nodes': deepcopy(record['nodes']), 'resolutions': deepcopy(record['resolutions']),
            'purposes': deepcopy([p for p in record.get('purposes', []) if p['status'] == 'confirmed']),
            'qualification': 'DESIGN_UNTESTED', 'semantic_coverage': 'DECLARED_TREE_ONLY',
            'permissions': {'tools': [], 'network': False, 'installed': False}}
    if record.get('evidence_files'):
        result['evidence_files'] = deepcopy(list(record['evidence_files'].values()))
    return result


def view(workbench, record):
    """Read stale sessions without claiming their old confirmation is still usable."""
    snapshot = workbench.snapshot(record)
    result = deepcopy(record)
    try:
        _current(workbench, record['session_id'])
        result['source_changed'] = False
    except (ValueError, OSError, KeyError):
        result['source_changed'] = True
    ready = _ready(record)
    result.update(frontier=[n for n in ready if n['kind'] == 'decision'],
                  fact_frontier=[n for n in ready if n['kind'] == 'fact'],
                  unresolved_count=len(record['nodes']) - len(record['resolutions']),
                  objective=snapshot['objective'], board_label=snapshot['board'].get('label', record['board_id']), board_rooms=[{'id': r['id'], 'label': r['label']} for r in snapshot['board']['rooms']])
    review = _review(record, snapshot)
    result['review_digest'] = digest(review)
    result['review'] = review
    purposes = record.get('purposes', [])
    result['purposes_settled'] = not snapshot.get('target_module_id') or (
        any(p['status'] == 'confirmed' for p in purposes) and not any(p['status'] == 'proposed' for p in purposes))
    result['can_confirm'] = (bool(record['nodes']) and result['unresolved_count'] == 0 and not result['source_changed']
                             and result['purposes_settled'])
    result['confirmed'] = result['can_confirm'] and record.get('confirmation') == {'revision': record['revision'], 'review_digest': result['review_digest']}
    return result


def start(workbench, *, module_id, dependency_module_id, objective, supplied_context='', target_module_id=None):
    objective = owner_text(objective, limit=1400)
    context = owner_text(supplied_context, optional=True, limit=8192)
    sources = [_source(workbench, module_id, 'grill-me'), _source(workbench, dependency_module_id, 'grilling')]
    if target_module_id is not None:
        target = workbench.service.module_library.candidate(target_module_id)
        sources.append(_source(workbench, target_module_id, target['name'], method=False))
    board = workbench.service.dungeon_map.load()
    snapshot = {'mode': 'module_build', 'board': deepcopy(board), 'sources': sources,
                'objective': objective, 'supplied_context': context, 'target_module_id': target_module_id}
    if len(json.dumps(snapshot, ensure_ascii=False).encode()) > 524288:
        raise ValueError('The complete pinned builder snapshot exceeds its byte budget')
    key = digest(snapshot)
    target = workbench.root / 'snapshots' / (key + '.json')
    if not target.exists():
        with target.open('x') as stream:
            json.dump(snapshot, stream, ensure_ascii=False, indent=2)
    record = {'session_id': 'doc_' + uuid.uuid4().hex[:12], 'mode': 'module_build', 'revision': 1,
              'board_id': board['dungeon_id'], 'board_revision_id': board['revision_id'], 'source_stamp': source_stamp(board),
              'snapshot_id': key, 'nodes': [], 'resolutions': {}, 'purposes': [], 'confirmation': None, 'history': [],
              'status': 'AWAITING_DESIGN_QUESTIONS', 'consumer_sessions': []}
    workbench._write(record)
    return view(workbench, record)


def validate_references(clean, snapshot, record):
    pins = {source['module_id'] for source in snapshot['sources']}
    if any(node['source_requirement'] and node['source_requirement']['module_id'] not in pins for node in clean):
        raise ValueError('Source predicates must select one of this interview’s pinned sources')
    artifacts = {item['artifact_id'] for item in record.get('evidence_files', {}).values()}
    if any(node.get('artifact_requirement') and node['artifact_requirement']['artifact_id'] not in artifacts for node in clean):
        raise ValueError('Evidence predicates must select an active supplied artifact version')


def propose(workbench, session_id, *, revision, nodes):
    record, snapshot = _editable(workbench, session_id, revision)
    clean = _graph(nodes)
    validate_references(clean, snapshot, record)
    by_id = {node['id']: node for node in clean}
    old = {node['id']: node for node in record['nodes']}
    if any(by_id.get(key) != old[key] for key in record['resolutions']):
        raise ValueError('A proposal cannot silently change or remove a settled decision')
    record['history'].append({'revision': revision, 'event': 'QUESTION_PROPOSAL', 'previous_record_digest': digest(record)})
    record.update(nodes=clean, confirmation=None, revision=revision + 1, status='DESIGN_UNCONFIRMED')
    workbench._write(record)
    return view(workbench, record)


def _invalidate(record, node_id):
    affected = {node_id}
    while True:
        descendants = {node['id'] for node in record['nodes'] if set(node['requires']) & affected}
        if descendants <= affected:
            break
        affected.update(descendants)
    previous = digest(record)
    removed = [key for key in record['resolutions'] if key in affected]
    record['resolutions'] = {key: value for key, value in record['resolutions'].items() if key not in affected}
    record['history'].append({'revision': record['revision'], 'event': 'REVISED_PREREQUISITE',
                              'invalidated_ids': removed, 'previous_record_digest': previous})
    record['confirmation'] = None
    return affected


def rebase_draft(record, previous_revision, affected):
    draft = record.get('draft') or {}
    if draft.get('revision') != previous_revision:
        return
    editing = draft.get('editing_id')
    editing = editing if editing in record['resolutions'] and editing not in affected else None
    allowed = {editing} if editing else {n['id'] for n in _ready(record) if n['kind'] == 'decision'} - affected
    record['draft'] = {'revision': record['revision'], 'editing_id': editing,
                       'answers': {key: value for key, value in draft['answers'].items() if key in allowed}}


def answer(workbench, session_id, *, revision, decision_id, answer):
    record, _snapshot = _editable(workbench, session_id, revision)
    node = next((n for n in record['nodes'] if n['id'] == decision_id), None)
    if not node or node['kind'] != 'decision' or not set(node['requires']) <= record['resolutions'].keys():
        raise ValueError('Answer an owner decision whose prerequisites are settled')
    text = owner_text(answer, limit=4000)
    if text.casefold() == 'yes':
        if not node['recommendation']:
            raise ValueError('This question has no recommendation; supply an explicit answer')
        text = node['recommendation']
    affected = _invalidate(record, decision_id)
    record['resolutions'][decision_id] = {'answer': text, 'owner_reply': answer, 'origin': 'OWNER_DECISION', 'revision': revision}
    record.update(revision=revision + 1, status='DESIGN_UNCONFIRMED')
    rebase_draft(record, revision, affected)
    workbench._write(record)
    return view(workbench, record)


def source_fact(workbench, session_id, *, revision, fact_id, module_id, quote):
    record, snapshot = _editable(workbench, session_id, revision)
    node = next((n for n in record['nodes'] if n['id'] == fact_id), None)
    if not node or node['kind'] != 'fact' or not set(node['requires']) <= record['resolutions'].keys():
        raise ValueError('Select a ready factual prerequisite')
    text = owner_text(quote, limit=4000)
    source = next((s for s in snapshot['sources'] if s['module_id'] == module_id), None)
    if node['source_requirement'] != {'module_id': module_id, 'quote': text} or not source or text not in source['source_markdown']:
        raise ValueError('Source facts require an exact quote from a pinned source; other facts need a retrieval adapter')
    affected = _invalidate(record, fact_id)
    record['resolutions'][fact_id] = {'answer': text, 'origin': 'PINNED_SOURCE_CONTAINS_PREDICATE', 'module_id': module_id,
                                    'source_sha256': source['source_sha256'], 'revision': revision}
    record.update(revision=revision + 1, status='DESIGN_UNCONFIRMED')
    rebase_draft(record, revision, affected)
    workbench._write(record)
    return view(workbench, record)


def confirm(workbench, session_id, *, revision, review_digest):
    record, _snapshot = _current(workbench, session_id, revision)
    current = view(workbench, record)
    if not current['can_confirm'] or review_digest != current['review_digest']:
        raise ValueError('Resolve the declared tree, settle every purpose and explicitly confirm its current review digest')
    record['confirmation'] = {'revision': revision, 'review_digest': review_digest}
    record['status'] = 'DESIGN_CONFIRMED_UNTESTED'
    workbench._write(record)
    return view(workbench, record)


def packet(workbench, session_id, *, revision, review_digest):
    record, _snapshot = _current(workbench, session_id, revision)
    current = view(workbench, record)
    if not current['confirmed'] or review_digest != current['review_digest']:
        raise ValueError('Only the exact owner-confirmed design revision can be consumed')
    return {**current['review'], 'packet_id': review_digest}


def use_for_room(workbench, session_id, *, revision, review_digest, room_id):
    design = packet(workbench, session_id, revision=revision, review_digest=review_digest)
    active = workbench.service.dungeon_map.load()
    if (active['dungeon_id'], active['revision_id']) != (design['board_id'], design['board_revision_id']):
        raise ValueError('Open the exact planned board revision before refining a room')
    builder = workbench._read(session_id)
    prior = next((row for row in builder['consumer_sessions'] if row['room_id'] == room_id and row['packet_id'] == review_digest), None)
    if prior:
        return workbench.get(prior['session_id'])
    from .room_interview import start as start_room
    workshop = start_room(workbench, room_id, board=active)
    if (workshop['board_id'], workshop['board_revision_id']) != (design['board_id'], design['board_revision_id']) or workshop['source_changed']:
        raise ValueError('The planned board changed while opening its room workshop')
    record = workbench._read(workshop['session_id'])
    record['module_build_context'] = deepcopy(design)
    action = next(q for q in record['questions'] if q['id'] == 'action')
    action['seed']['mission'] = design['objective']
    action['explanation'] += ' The confirmed builder objective is a starting point; narrow it to this room before saving.'
    workbench._write(record)
    builder = workbench._read(session_id)
    builder['consumer_sessions'].append({'room_id': room_id, 'session_id': record['session_id'], 'packet_id': review_digest})
    workbench._write(builder)
    return workbench.get(record['session_id'])


def seed(workbench, session_id, *, revision):
    record, _snapshot = _editable(workbench, session_id, revision)
    if record['nodes']:
        raise ValueError('Basic questions are only available before a design tree has been proposed')
    def decision(identity, question, recommendation='', requires=()):
        return {'id': identity, 'kind': 'decision', 'question': question, 'recommendation': recommendation,
                'reason': 'Hermes basic starter; source-inspired control flow, not AI-generated questioning.',
                'requires': list(requires), 'source_requirement': None}
    return propose(workbench, session_id, revision=revision, nodes=[
        decision('deliverable', 'What should someone receive when this module finishes?'),
        decision('inputs', 'What information or files will you provide each time?',
                 'Use only the prompt and files I explicitly supply.'),
        decision('boundaries', 'Which boundaries must the work keep?',
                 'Work locally, keep independent checks, and leave styling to a later step.'),
        decision('acceptance', 'What observable result will show that the deliverable worked?', requires=('deliverable',)),
        decision('clarification', 'What should the module ask you before running?',
                 'Ask about missing required inputs instead of guessing.', requires=('inputs',))])


def save_draft(workbench, session_id, *, revision, answers, editing_id=None):
    record, _snapshot = _current(workbench, session_id, revision)
    allowed = {node['id'] for node in _ready(record) if node['kind'] == 'decision'}
    if editing_id is not None:
        selected = next((n for n in record['nodes'] if n['id'] == editing_id and n['kind'] == 'decision'), None)
        if selected is None or editing_id not in record['resolutions']:
            raise ValueError('Select an answered owner decision to save its draft revision')
        allowed = {editing_id}
    if not isinstance(answers, dict) or not set(answers) <= allowed:
        raise ValueError('Drafts may contain only currently shown owner decisions')
    for value in answers.values():
        owner_text(value, optional=True, limit=4000)
    if len(json.dumps(answers, ensure_ascii=False).encode()) > 65536:
        raise ValueError('The unfinished answer draft exceeds its byte budget')
    record['draft'] = {'revision': revision, 'answers': deepcopy(answers), 'editing_id': editing_id}
    workbench._write(record)
    return view(workbench, record)
