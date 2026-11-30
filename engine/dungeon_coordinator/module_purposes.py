"""The purposes a skill serves, calibrated by the owner before any room exists.

A purpose is one sentence of what a room is for, the named needs it takes and the typed outputs it
produces. Nothing here executes, grants or installs. A purpose becomes a room only through the
reviewed workflow proposal, one room per confirmed purpose.
"""
from copy import deepcopy
import json
import re

from .doctor_sessions import digest, owner_text
from .handoffs import KINDS
from .module_build import _current, _editable, view
from .module_intake import validate_intake_fields
from .module_questioning import context
from .room_categories import validate_purpose

_ID = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,63}\Z')
_FIELDS = {'id', 'statement', 'category', 'quotes', 'needs', 'outputs'}
_NEED_FIELDS = {'name', 'artifact', 'format', 'required', 'source'}
_SOURCE_FIELDS = {'supplied': set(), 'operator': set(), 'purpose': {'purpose', 'output'}}
_SETTING_KEYS = {'name', 'source', 'required', 'label', 'type'}
MAX_PURPOSES = 16


def _name(value, label):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f'Give each {label} a distinct short ID of letters, numbers and underscores')
    return value


def _typed(row, label):
    """The kind and format say what the data is; an artifact may not be 'unspecified'."""
    if row['artifact'] not in KINDS - {'unspecified'}:
        raise ValueError(f'Be specific: choose the artifact kind of {label}')
    if (not isinstance(row['format'], str) or not row['format'].strip() or len(row['format']) > 32
            or row['format'].strip().casefold() == 'unspecified'):
        raise ValueError(f'Be specific: give {label} a format')


def _output(value):
    if not isinstance(value, dict) or set(value) != {'name', 'artifact', 'format'}:
        raise ValueError('An output requires exact fields: name, artifact and format')
    _name(value['name'], 'output')
    _typed(value, 'output ' + value['name'])
    return deepcopy(value)


def _setting(value):
    """A need the owner answers each run: one typed declaration, checked by the intake validators."""
    if (not _SETTING_KEYS <= set(value) or set(value) - _SETTING_KEYS - {'choices', 'default'}
            or value.get('type') not in ('string', 'boolean', 'integer', 'enum')):
        raise ValueError('A run setting requires exact fields: name, source, required, label and type '
                         '(string, boolean, integer or enum), with choices for an enum and an optional default')
    _name(value['name'], 'setting')
    field = {key: deepcopy(value[key]) for key in ('type', 'label', 'required', 'choices', 'default') if key in value}
    validate_intake_fields([{'id': value['name'], **field}])
    return deepcopy(value)


def _need(value):
    if isinstance(value, dict) and value.get('source') == 'setting':
        return _setting(value)
    if not isinstance(value, dict) or not _NEED_FIELDS <= set(value) or set(value) - _NEED_FIELDS - {'purpose', 'output'}:
        raise ValueError('A need requires exact fields: name, artifact, format, required and source')
    if value['source'] not in _SOURCE_FIELDS or set(value) != _NEED_FIELDS | _SOURCE_FIELDS[value['source']]:
        raise ValueError("A need is 'supplied', 'operator' or 'purpose'; a purpose need also names the purpose and its output; "
                         "a need the owner answers each run is 'setting'")
    _name(value['name'], 'need')
    _typed(value, 'need ' + value['name'])
    if type(value['required']) is not bool:
        raise ValueError('Say whether each need is required')
    if value['source'] != 'purpose' and not value['required']:
        raise ValueError('Optional needs are only supported when another purpose supplies them')
    return deepcopy(value)


def _purpose(value, sources):
    """Validate one purpose definition; a quote must be exact text of a pinned source."""
    if not isinstance(value, dict) or set(value) != _FIELDS:
        raise ValueError('A purpose requires exact fields: id, statement, category, quotes, needs and outputs')
    pid = _name(value['id'], 'purpose')
    statement = owner_text(value['statement'], limit=400)
    if re.search(r'\band\b|&', statement, re.IGNORECASE):
        raise ValueError(f'{pid}: a purpose statement must not join two jobs with "and"; split it into two purposes')
    category = validate_purpose(value['category'])
    if not isinstance(value['quotes'], list) or len(value['quotes']) > 4:
        raise ValueError('Quote up to four exact lines of the source for each purpose')
    quotes = []
    for quote in value['quotes']:
        text = owner_text(quote, limit=400)
        source = next((item for item in sources if text in item['source_markdown']), None)
        if source is None:
            raise ValueError(f'{pid}: each quote must be an exact quote from a pinned source')
        quotes.append({'module_id': source['module_id'], 'quote': text})
    needs, outputs = value['needs'], value['outputs']
    if (not isinstance(needs, list) or len(needs) > 16 or not isinstance(outputs, list)
            or not 1 <= len(outputs) <= 4):
        raise ValueError('A purpose takes up to 16 needs and declares one to four outputs')
    clean = {'id': pid, 'statement': statement, 'category': category, 'quotes': quotes,
             'needs': [_need(need) for need in needs], 'outputs': [_output(output) for output in outputs]}
    if len({need['name'] for need in clean['needs']}) != len(clean['needs']) or len({o['name'] for o in clean['outputs']}) != len(clean['outputs']):
        raise ValueError('Need and output names must be unique within a purpose')
    return clean


def _wiring(purposes):
    """A need taken from another purpose names one of its real outputs, of the same kind and format."""
    outputs = {p['id']: {o['name']: o for o in p['outputs']} for p in purposes}
    edges = {p['id']: set() for p in purposes}
    for purpose in purposes:
        for need in purpose['needs']:
            if need['source'] != 'purpose':
                continue
            giver = outputs.get(need['purpose'])
            if need['purpose'] == purpose['id']:
                raise ValueError('A purpose cannot take a need from itself; name another purpose')
            if giver is None or need['output'] not in giver:
                raise ValueError(f"Need {need['name']} of {purpose['id']} must name a declared output of another purpose")
            if (need['artifact'], need['format'].casefold()) != (giver[need['output']]['artifact'], giver[need['output']]['format'].casefold()):
                raise ValueError(f"Need {need['name']} and output {need['output']} must have the same kind and format")
            edges[purpose['id']].add(need['purpose'])
    remaining = edges
    while remaining:
        ready = {pid for pid, deps in remaining.items() if not deps}
        if not ready:
            raise ValueError('The purposes contain a cycle of needs')
        remaining = {pid: deps - ready for pid, deps in remaining.items() if pid not in ready}


def _set(values, snapshot):
    """Validate a whole set of purpose definitions as one consistent wiring."""
    if not isinstance(values, list) or len(values) > MAX_PURPOSES:
        raise ValueError(f'Declare at most {MAX_PURPOSES} purposes')
    clean = [_purpose(value, snapshot['sources']) for value in values]
    if len({p['id'] for p in clean}) != len(clean):
        raise ValueError('Purpose IDs must be unique')
    if len(json.dumps(clean, ensure_ascii=False).encode()) > 65536:
        raise ValueError('The purposes exceed their total byte budget')
    _one_declaration(clean)
    _wiring(clean)
    return clean


def _one_declaration(purposes):
    """Two purposes may ask the same run setting only as the same declaration."""
    seen = {}
    for purpose in purposes:
        for need in purpose['needs']:
            if need['source'] == 'setting':
                if need['name'] in seen and seen[need['name']] != need:
                    raise ValueError(f'Setting needs with one name must be one declaration: {need["name"]}')
                seen[need['name']] = need


def setting_fields(purposes):
    """The run settings of a set of purposes as intake fields, in declaration order, one per name."""
    fields, seen = [], set()
    for purpose in purposes:
        for need in purpose['needs']:
            if need['source'] == 'setting' and need['name'] not in seen:
                seen.add(need['name'])
                fields.append({'id': need['name'], **{key: deepcopy(need[key]) for key in ('type', 'label', 'required', 'choices', 'default')
                                                      if key in need}})
    return fields


def definition(purpose):
    return {key: purpose[key] for key in _FIELDS}


def _declared(purpose):
    """A stored purpose back in the shape a proposal uses, so one validation covers both."""
    return {**definition(purpose), 'quotes': [q['quote'] for q in purpose['quotes']]}


def _live(record):
    return [p for p in record.get('purposes', []) if p['status'] != 'dropped']


def stage(workbench, session_id, *, revision, proposal):
    """Hold an agent's purposes for review. Confirmed and dropped purposes are the owner's to change."""
    record, snapshot = _current(workbench, session_id, revision)
    packet = context(workbench, session_id, revision=revision)
    if (not isinstance(proposal, dict) or set(proposal) != {'context_id', 'purposes'}
            or proposal['context_id'] != packet['context_id']):
        raise ValueError('Purpose proposal must match the exact current planning packet')
    if record.get('question_contexts', {}).get(packet['context_id']) != {'revision': revision, 'snapshot_id': record['snapshot_id']}:
        raise ValueError('Export this planning revision before importing its purpose proposal')
    clean = _set(proposal['purposes'], snapshot)
    proposed = {p['id']: p for p in clean}
    for current in _live(record):
        if current['status'] == 'confirmed' and proposed.get(current['id']) != definition(current):
            raise ValueError(f'A proposal cannot silently change or remove the confirmed purpose {current["id"]}')
    dropped = sorted(proposed.keys() & {p['id'] for p in record.get('purposes', []) if p['status'] == 'dropped'})
    if dropped:
        raise ValueError('A proposal cannot bring back a purpose the owner dropped: ' + ', '.join(dropped))
    pending = {'schema': 'module-purpose-proposal-v1', 'context_id': packet['context_id'], 'revision': revision,
               'purposes': [{**p, 'status': 'proposed', 'origin': 'AGENT_PROPOSAL'} for p in clean],
               'source': 'host_agent_proposal_unverified', 'semantic_coverage': 'UNVERIFIED_DECLARED_PURPOSES',
               'verified': False, 'installed': False, 'tools_granted': []}
    pending['proposal_id'] = digest(pending)
    record.setdefault('purpose_proposal_history', []).append(
        {'proposal_id': pending['proposal_id'], 'previous_record_digest': digest(record)})
    record['purpose_proposal'] = pending
    workbench._write(record)
    return view(workbench, record)


def accept(workbench, session_id, *, revision, proposal_id):
    """Apply the reviewed proposal. Confirmed and dropped purposes stay; proposed ones are replaced."""
    record, _snapshot = _current(workbench, session_id, revision)
    pending = record.get('purpose_proposal') or {}
    if (not pending or pending['proposal_id'] != proposal_id
            or digest({k: v for k, v in pending.items() if k != 'proposal_id'}) != proposal_id
            or pending['revision'] != revision):
        raise ValueError('Review the purpose proposal for this exact current planning revision')
    retained = [p for p in record.get('purposes', []) if p['status'] != 'proposed']
    retained_ids = {p['id'] for p in retained}
    purposes = retained + deepcopy([p for p in pending['purposes'] if p['id'] not in retained_ids])
    record['accepted_purpose_proposal'] = {'proposal_id': proposal_id, 'context_id': pending['context_id'], 'revision': revision}
    return _commit(workbench, record, revision, 'PURPOSES_ACCEPTED', purposes)


def dismiss(workbench, session_id, *, revision, proposal_id):
    record, _snapshot = _current(workbench, session_id, revision)
    if (record.get('purpose_proposal') or {}).get('proposal_id') != proposal_id:
        raise ValueError('Select the current proposed purposes')
    record.setdefault('purpose_proposal_dismissals', []).append({'proposal_id': proposal_id, 'revision': revision})
    del record['purpose_proposal']
    workbench._write(record)
    return view(workbench, record)


def _commit(workbench, record, revision, event, purposes):
    """Record an accepted proposal or an owner edit: the live set is revalidated and the design unconfirmed."""
    _set([_declared(p) for p in purposes if p['status'] != 'dropped'], workbench.snapshot(record))
    record['history'].append({'revision': revision, 'event': event, 'previous_record_digest': digest(record)})
    record.update(purposes=purposes, confirmation=None, revision=revision + 1,
                  status='DESIGN_UNCONFIRMED' if record['nodes'] else record['status'])
    workbench._write(record)
    return view(workbench, record)


def confirm(workbench, session_id, *, revision, purpose_id):
    record, _snapshot = _editable(workbench, session_id, revision)
    if not any(p['id'] == purpose_id and p['status'] == 'proposed' for p in record.get('purposes', [])):
        raise ValueError('Confirm a purpose that is still proposed')
    return _commit(workbench, record, revision, 'PURPOSE_CONFIRMED',
                   [{**p, 'status': 'confirmed'} if p['id'] == purpose_id else p for p in record['purposes']])


def set_purpose(workbench, session_id, *, revision, purpose):
    """The owner states a purpose as they want it: a revision, one half of a split, or a new one."""
    record, snapshot = _editable(workbench, session_id, revision)
    clean = _purpose(purpose, snapshot['sources'])
    purposes = [p for p in record.get('purposes', []) if p['id'] != clean['id']] + [{**clean, 'status': 'confirmed', 'origin': 'OWNER'}]
    return _commit(workbench, record, revision, 'PURPOSE_SET', purposes)


def drop(workbench, session_id, *, revision, purpose_id, reason):
    record, _snapshot = _editable(workbench, session_id, revision)
    purposes = record.get('purposes', [])
    if not any(p['id'] == purpose_id and p['status'] != 'dropped' for p in purposes):
        raise ValueError('Select a purpose that is not already dropped')
    takers = sorted(p['id'] for p in purposes if p['status'] != 'dropped' for need in p['needs']
                    if need['source'] == 'purpose' and need['purpose'] == purpose_id)
    if takers:
        raise ValueError(f'{purpose_id} is needed by {", ".join(takers)}; re-point that need before dropping it')
    reason = owner_text(reason, limit=1000)
    purposes = [{**p, 'status': 'dropped', 'dropped_reason': reason} if p['id'] == purpose_id else p for p in purposes]
    return _commit(workbench, record, revision, 'PURPOSE_DROPPED', purposes)
