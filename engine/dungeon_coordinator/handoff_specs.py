"""Derive proposed handoff descriptions from existing checks; never invent acceptance evidence."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json

from .declarative_gates import validate_checks
from .handoffs import validate_output_contracts
from .stations import get_station

_SCRIPT_OUTPUTS = {
    'artifact-copy': ('Copied artifact', 'other', 'BINARY OR TEXT', 'Byte-for-byte copy of the explicitly bound source; the independent output checks decide acceptance.'),
    'scope-guard': ('Scope boundary audit', 'test_receipt', 'JSON', 'Modified-file allowlist, line budget, violations and passed flag.'),
    'security-shield': ('Security scan receipt', 'test_receipt', 'JSON', 'Static findings, severity counts and passed flag. It is not a runtime security proof.'),
    'json-filter-sort': ('Filtered and sorted records', 'structured_data', 'JSON', 'An object containing count, records and station_id; query rules define the selected records and ordering.'),
    'doctor-report': ('Evidence-grounded diagnosis', 'structured_data', 'JSON', 'An unverified diagnosis with exact source facts, hypotheses, a dependency-ready question and a verification plan.'),
}

from importlib.util import find_spec as _find_spec

if _find_spec(__package__ + '.private_stations') is not None:
    from .private_stations import PRIVATE_HANDOFF_SPECS
    _SCRIPT_OUTPUTS.update(PRIVATE_HANDOFF_SPECS)


def check_description(check):
    kind, expected = check['kind'], check['expected']
    if kind == 'json_required_keys':
        return 'JSON object with required fields: ' + ', '.join(expected) + '.'
    if kind == 'json_forbidden_keys':
        return 'JSON object excluding these fields: ' + ', '.join(expected) + '.'
    if kind == 'json_subset':
        return 'JSON object matching configured expected values for: ' + ', '.join(expected) + '.'
    return {
        'json_equals': 'Exact JSON equality with the task-defined independent expected data.',
        'text_equals': 'Exact text equality with the configured independent expected text.',
        'numeric_equals': 'A finite numeric value equal to the independently specified result.',
        'contains_all': 'Text containing every configured required phrase.',
        'not_contains': 'Nonempty text excluding every configured prohibited phrase.',
        'regex_match': 'Text matching the configured acceptance pattern.',
        'non_empty': f'Artifact containing at least {expected} bytes; this alone does not establish task correctness.',
    }[kind]


def output_shape(room, path):
    checks = [c for c in (room.get('checks') or []) if c.get('path') == path]
    if len(checks) != 1:
        return None
    check = checks[0]
    if check['kind'] == 'json_required_keys':
        return {'type': 'object', 'required': list(check['expected']), 'evidence': 'configured acceptance check'}
    if check['kind'] == 'json_forbidden_keys':
        return {'type': 'object', 'evidence': 'configured acceptance check'}
    if check['kind'] == 'json_subset':
        return {'type': 'object', 'required': list(check['expected']), 'evidence': 'configured acceptance check'}
    if check['kind'] == 'json_equals':
        value = check['expected']
        shape = {'type': 'object', 'required': list(value)} if isinstance(value, dict) else {'type': 'array' if isinstance(value, list) else 'scalar'}
        return {**shape, 'evidence': 'configured exact JSON acceptance check'}
    return None


def propose_handoffs(board, *, room_id=None):
    if room_id is not None and not any(r['id'] == room_id for r in board['rooms']):
        raise ValueError('Unknown room for handoff specification')
    rows = []
    for room in board['rooms']:
        if room_id is not None and room['id'] != room_id:
            continue
        valid = True
        try:
            validate_checks(room.get('checks') or [], room['outputs'])
        except (ValueError, TypeError):
            valid = False
        for path in room['outputs']:
            rows.append(_suggest(board, room, path, valid))
    identity = {'board_id': board['dungeon_id'], 'room_id': room_id, 'rows': rows,
                'contracts': [(r['id'], r.get('checks'), r.get('outputs'), r.get('output_contracts'), r.get('depends_on')) for r in board['rooms']]}
    proposal = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return {'proposal_id': proposal, 'board_id': board['dungeon_id'], 'room_id': room_id, 'outputs': rows,
            'method': 'Descriptions derived from existing checks and pinned script specifications. No outputs, gates or connections are changed.'}


def _suggest(board, room, path, checks_valid):
    current = deepcopy((room.get('output_contracts') or {}).get(path) or {})
    check = next((c for c in (room.get('checks') or []) if c.get('path') == path), None) if checks_valid else None
    native = _SCRIPT_OUTPUTS.get(room.get('station_id'))
    evidence, additions, unresolved = [], {}, []
    if native and room.get('implementation_sha256') and room['implementation_sha256'] != get_station(room['station_id'])['sha256']:
        native = None
        unresolved.append('The pinned script version is unavailable; current-script descriptions cannot qualify that version.')
    if native:
        name, kind, format_name, description = native
        additions.update(name=name, kind=kind, format=format_name, description=description)
        evidence.append({'source': 'registered_script', 'station_id': room['station_id'], 'sha256': get_station(room['station_id'])['sha256']})
    elif check and check['kind'] != 'non_empty':
        format_name = 'JSON' if check['kind'].startswith('json_') else 'TEXT'
        additions.update(name=f"{room.get('label') or room['id']} result"[:160], kind='structured_data' if format_name == 'JSON' else 'text',
                         description='Structure is specified by the existing acceptance check. Review the room mission for task meaning.')
    else:
        format_name = path.rsplit('.', 1)[-1].upper() if '.' in path else 'Unspecified'
        unresolved.append('Describe the artifact contents and bind a meaningful independent check; its filename is insufficient.')
    if check:
        additions.update(format=format_name, required_state='checks_passed', criteria=check_description(check))
        evidence.append({'source': 'configured_check', 'path': path, 'kind': check['kind']})
    else:
        unresolved.append('Every declared output needs one valid independent acceptance check for this room.')
    proposed = {**current}
    changes = {}
    for key, value in additions.items():
        if not current.get(key) or current[key] == 'unspecified' or current[key] == 'Deliverable not specified':
            proposed[key] = value
            changes[key] = value
    if not proposed.get('name') or proposed.get('kind', 'unspecified') == 'unspecified':
        unresolved.append('Choose a clear deliverable name and purpose.')
    validate_output_contracts({path: proposed}, room['outputs'])
    targets = [r.get('label') or r['id'] for r in board['rooms'] if f"{room['id']}.{path}" in r.get('depends_on', [])]
    return {'room_id': room['id'], 'room_label': room.get('label') or room['id'], 'path': path,
            'format': format_name, 'shape': output_shape(room, path) if checks_valid else None,
            'contract': proposed, 'changes': changes, 'evidence': evidence, 'unresolved': unresolved,
            'recipients': targets, 'terminal': not targets}


def apply_handoff_proposal(store, *, proposal_id, room_id=None):
    board = store.load()
    proposal = propose_handoffs(board, room_id=room_id)
    if proposal_id != proposal['proposal_id']:
        raise ValueError('Room outputs or checks changed; review fresh handoff suggestions')
    by_id = {r['id']: r for r in board['rooms']}
    for row in proposal['outputs']:
        if row['changes']:
            by_id[row['room_id']].setdefault('output_contracts', {})[row['path']] = row['contract']
    return {'board': store.save(board), 'unresolved': [r for r in proposal['outputs'] if r['unresolved']]}
