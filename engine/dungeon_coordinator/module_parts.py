"""Replaceable implementations retain the slot's contracts, gates and graph identity."""
from __future__ import annotations

from copy import deepcopy

from .library import require_project_source
import re

from .room_categories import room_purpose
from .room_readiness import GATE_STATIONS

WORKFLOW_ROLES = ('intake', 'retrieve', 'plan', 'produce', 'verify', 'guard', 'review', 'route', 'deliver', 'retro', 'unspecified')
_PURPOSE_ROLES = {
    'Intake & Clarification': 'intake', 'Research & Retrieval': 'retrieve',
    'Planning': 'plan', 'Build': 'produce', 'Transform': 'produce', 'Validation & Testing': 'verify',
    'Review & Audit': 'review', 'Security & Scope': 'guard', 'Delivery & Packaging': 'deliver',
    'Diagnosis & Repair': 'review', 'Routing & Orchestration': 'route',
    'Learning & Retrospective': 'retro', 'Unclassified': 'unspecified',
}
_IMPLEMENTATION_FIELDS = frozenset({
    'mission', 'instructions', 'model_instructions', 'station_id', 'mode', 'digest',
    'implementation_sha256', 'implementation_version', 'executor', 'model', 'model_tier', 'soul',
    'source_draft', 'required_adapter', 'requires_adapter', 'adapter_required', 'adapter_id',
    'adapter_review', 'source_review', 'source_review_required', 'source_line_start', 'source_line_end',
    'source_skill', 'source_author', 'source_path', 'source_sha256', 'source_version',
    'source_card', 'source_card_sha256', 'adapted',
})
_MODULE_SOURCE_FIELDS = {'name': 'source_skill', 'source_author': 'source_author',
                         'source': 'source_path', 'source_sha256': 'source_sha256',
                         'source_version': 'source_version'}


def workflow_role(room):
    """Suggest a workflow role independently of qualification or executor availability."""
    if not isinstance(room, dict):
        raise ValueError('Room must be an object')
    if room.get('station_id') in GATE_STATIONS:
        return 'guard'
    return _PURPOSE_ROLES[room_purpose(room)['purpose_category']]


def _reference(value, name):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise ValueError(f'{name} must be a nonempty ID containing letters, numbers, underscores or hyphens')
    return value


def _slot(board, room_id):
    _reference(room_id, 'room_id')
    if not isinstance(board, dict) or not isinstance(board.get('rooms'), list):
        raise ValueError('Board requires a rooms list')
    found, seen = None, set()
    for room in board['rooms']:
        if not isinstance(room, dict):
            raise ValueError('Board rooms must be objects')
        rid = _reference(room.get('id'), 'Board room id')
        if rid in seen:
            raise ValueError(f'Duplicate board room id: {rid}')
        seen.add(rid)
        if rid == room_id:
            found = room
    if found is None:
        raise ValueError(f'Unknown slot room: {room_id}')
    return found


def _suggest_role(room):
    if not room.get('workflow_role'):
        room['workflow_role'] = workflow_role(room)
        room['workflow_role_origin'] = 'suggested'


def clear_part(board, room_id):
    """Retain the complete recoverable room while explicitly unbinding execution."""
    _slot(board, room_id)
    result = deepcopy(board)
    room = next(r for r in result['rooms'] if r['id'] == room_id)
    room['implementation_state'] = 'UNBOUND'
    room['qualification'] = 'UNBOUND'
    room['workflow_eligible'] = False
    _suggest_role(room)
    return result


def _candidate(module, source_room_id):
    _reference(source_room_id, 'source_room_id')
    if not isinstance(module, dict):
        raise ValueError('Source module must be an object')
    _reference(module.get('module_id'), 'module_id')
    if not isinstance(module.get('rooms'), list):
        raise ValueError('Source module requires a rooms list')
    found, seen = None, set()
    for room in module['rooms']:
        if not isinstance(room, dict):
            raise ValueError('Source rooms must be objects')
        rid = _reference(room.get('room_id'), 'Source room id')
        if rid in seen:
            raise ValueError(f'Duplicate source room id: {rid}')
        seen.add(rid)
        if rid == source_room_id:
            found = room
    if found is None:
        raise ValueError(f'Unknown source room: {source_room_id}')
    return found


def _match_contract(slot, candidate):
    for field in ('inputs', 'outputs'):
        actual, expected = candidate.get(field), slot.get(field)
        if not isinstance(actual, list) or not isinstance(expected, list):
            raise ValueError(f'Slot and candidate require explicit declared {field} lists')
        if any(not isinstance(p, str) or not p for p in actual + expected):
            raise ValueError(f'Declared {field} must contain nonempty paths')
        if actual != expected:
            raise ValueError(f'Candidate {field} must exactly match the slot, including order; an explicit adapter is required')


def bind_part(board, room_id, module, source_room_id):
    """Bind a pinned implementation as an untested fork without changing slot gates."""
    require_project_source(module)
    slot = _slot(board, room_id)
    candidate = _candidate(module, source_room_id)
    if candidate is slot or candidate.get('id') == room_id:
        raise ValueError('A room cannot be bound directly to itself')
    _match_contract(slot, candidate)
    required_gate = slot.get('gate_station_id') or (slot.get('station_id') if slot.get('station_id') in GATE_STATIONS else None)
    if required_gate and candidate.get('station_id') != required_gate:
        raise ValueError('The slot requires its offline evidence verifier; replacing it would weaken the safety harness')
    mode = candidate.get('mode') or ('station' if candidate.get('station_id') else 'model')
    if mode not in ('model', 'station'):
        raise ValueError('Candidate mode must be model or station')
    if mode == 'station' and not candidate.get('station_id'):
        raise ValueError('Station candidates require a station_id')
    if mode == 'model' and candidate.get('station_id'):
        raise ValueError('Model candidates cannot select a station_id')
    result = deepcopy(board)
    bound = next(r for r in result['rooms'] if r['id'] == room_id)
    # Capture the slot's suggested role before installing a differently classified executor.
    _suggest_role(bound)
    for key in _IMPLEMENTATION_FIELDS:
        bound.pop(key, None)
    for key in _IMPLEMENTATION_FIELDS.intersection(candidate):
        bound[key] = deepcopy(candidate[key])
    for key, target in _MODULE_SOURCE_FIELDS.items():
        if target not in candidate and key in module:
            bound[target] = deepcopy(module[key])
    bound.update(mode=mode, implementation_state='BOUND', qualification='FORK_UNTESTED',
                 workflow_eligible=False,
                 part_source={'module_id': module['module_id'], 'room_id': source_room_id})
    return result
