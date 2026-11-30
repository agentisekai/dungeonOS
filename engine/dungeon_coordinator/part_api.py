"""Swap module implementations without transferring ownership of slot gates."""
from copy import deepcopy

from .module_parts import bind_part, clear_part, WORKFLOW_ROLES
from .level_api import _revision
from .room_readiness import GATE_STATIONS


def change_part(service, *, room_id, action, board_revision_id=None, module_id=None, source_room_id=None, role=None):
    board = service.dungeon_map.load()
    _revision(board, board_revision_id)
    if action == 'clear':
        changed = clear_part(board, room_id)
    elif action == 'bind':
        changed = bind_part(board, room_id, service.module_library.candidate(module_id), source_room_id)
    else:
        changed = deepcopy(board)
        room = next((r for r in changed['rooms'] if r['id'] == room_id), None)
        if room is None:
            raise ValueError('Unknown module part')
        if action == 'restore':
            if room.get('implementation_state') != 'UNBOUND':
                raise ValueError('Only an unbound part has a saved implementation to restore')
            room.update(implementation_state='BOUND', qualification='FORK_UNTESTED', workflow_eligible=False)
        elif action == 'role' and role in WORKFLOW_ROLES:
            room.update(workflow_role=role, workflow_role_origin='operator')
        else:
            raise ValueError('Choose a supported part action and workflow role')
    return service.dungeon_map.save(changed)


def part_candidates(service, *, room_id, query=''):
    board = service.dungeon_map.load()
    slot = next((r for r in board['rooms'] if r['id'] == room_id), None)
    if slot is None:
        raise ValueError('Unknown module part')
    required_gate = slot.get('gate_station_id') or (slot.get('station_id') if slot.get('station_id') in GATE_STATIONS else None)
    modules, matches = {}, []
    for node in service.room_web.search(query)['rooms']:
        if node['node_id'].startswith('board:'):
            continue
        module_id = node['module_id']
        if module_id not in modules:
            modules[module_id] = service.module_library.get(module_id)
        candidate = next(r for r in modules[module_id]['rooms'] if r['room_id'] == node['room_id'])
        if any(candidate.get(k) != slot.get(k) for k in ('inputs', 'outputs')):
            continue
        if required_gate and candidate.get('station_id') != required_gate:
            continue
        matches.append({'module_id': module_id, 'room_id': candidate['room_id'], 'label': node['label'],
                        'module_label': node['module_label'], 'executor': node['executor'], 'readiness': node['readiness']})
    return {'candidates': matches, 'rule': 'Exact ordered input/output match; the slot retains its original gates. Each replacement is untested.'}
