"""Explicit level entry bindings; incomplete design stays visible without authorizing execution."""
from __future__ import annotations

from copy import deepcopy

from dsh.contracts import validate_safe_rel_path
from .declarative_gates import validate_checks
from .level_modules import insert_module_level, validate_level_board
from .level_compiler import ordered_nodes
from .room_readiness import effective_inputs


def validate_level_bindings(board):
    validate_level_board(board)
    rooms = {r['id']: r for r in board['rooms']}
    levels = {l['id']: l for l in board.get('levels', [])}
    if set(rooms).intersection(levels):
        raise ValueError('Level and room identities must be distinct')
    for level in levels.values():
        for port in level['entry_ports']:
            if port.get('binding') is not None:
                validate_binding(port['binding'], level, rooms, levels)
    nodes = {r.get('level_id') or r['id']: {'requires': set()} for r in rooms.values()}
    for room in rooms.values():
        target = room.get('level_id') or room['id']
        for dep in room.get('depends_on', []):
            source = rooms[dep.partition('.')[0]]
            origin = source.get('level_id') or source['id']
            if origin != target:
                nodes[target]['requires'].add(origin)
    ordered_nodes(nodes)


def validate_binding(binding, level, rooms, levels):
    if not isinstance(binding, dict) or binding.get('kind') not in ('starter', 'room'):
        raise ValueError('Choose a starter artifact or a declared producer output')
    keys = {'kind', 'path'} if binding['kind'] == 'starter' else {'kind', 'path', 'room_id'}
    if set(binding) != keys:
        raise ValueError('Level entry binding contains unknown or missing fields')
    validate_safe_rel_path(binding['path'])
    if binding['kind'] == 'starter':
        if not binding['path'].startswith('in/'):
            raise ValueError('Starter bindings must name an input under in/')
        return
    source = rooms.get(binding['room_id'])
    if source is None or source['id'] in level['room_ids'] or binding['path'] not in source['outputs']:
        raise ValueError('Choose an external room and its declared output')
    source_level = levels.get(source.get('level_id'))
    if source_level and not any(p['room_id'] == source['id'] and p['path'] == binding['path'] for p in source_level['exit_ports']):
        raise ValueError('Use an exported level output; internal outputs cannot bypass level exit gates')


def _revision(board, expected):
    if expected is not None and board.get('revision_id') != expected:
        raise ValueError('The board changed; reload before changing level bindings')


def add_module_level(store, library, module_id, *, label=None, board_revision_id=None):
    board = store.load()
    _revision(board, board_revision_id)
    module = library.candidate(module_id)
    if label is None:
        label = library.describe(module_id)['display_name']
    inserted = insert_module_level(board, module, label=label)
    result = store.save(inserted)
    return {'board': result, 'level_id': result['levels'][-1]['id']}


def bind_entry(store, *, level_id, port_id, binding, board_revision_id=None):
    board = store.load()
    _revision(board, board_revision_id)
    levels = {l['id']: l for l in board.get('levels', [])}
    level = levels.get(level_id)
    if level is None:
        raise ValueError('Unknown level')
    port = next((p for p in level['entry_ports'] if p['id'] == port_id), None)
    if port is None:
        raise ValueError('Unknown level entry port')
    rooms = {r['id']: r for r in board['rooms']}
    if binding is not None:
        validate_binding(binding, level, rooms, levels)
    port['binding'] = deepcopy(binding)
    for rid in level['room_ids']:
        room = rooms[rid]
        old = set(room.get('entry_binding_controls') or [])
        room['depends_on'] = [d for d in room.get('depends_on', []) if d not in old]
        room['dependency_only'] = [d for d in room.get('dependency_only', []) if d not in old]
        introduced = []
        for entry in level['entry_ports']:
            source = entry.get('binding') or {}
            if rid in entry['required_by'] and source.get('kind') == 'room' and source['room_id'] not in room['depends_on']:
                introduced.append(source['room_id'])
                room['depends_on'].append(source['room_id'])
                room['dependency_only'].append(source['room_id'])
        room['entry_binding_controls'] = introduced
    validate_level_bindings(board)
    return store.save(board)


def input_slots(board):
    if not board.get('levels'):
        return {p for r in board['rooms'] for p in effective_inputs(r) if p.startswith('in/')}
    result = {p for r in board['rooms'] if not r.get('level_id') for p in effective_inputs(r) if p.startswith('in/')}
    for level in board['levels']:
        for port in level['entry_ports']:
            binding = port.get('binding') or {}
            if binding.get('kind') == 'starter':
                result.add(binding['path'])
    return result


def level_issues(board):
    issues = []
    for level in board.get('levels', []):
        for port in level['entry_ports']:
            if not port.get('binding'):
                issues.append(f"{level['label']}: bind required level entry {port['path']}.")
        try:
            validate_checks(level['exit_contract'].get('checks') or [], level['exit_contract']['outputs'])
        except (ValueError, TypeError):
            issues.append(f"{level['label']}: independent checks are missing or invalid for the declared level exits.")
    return issues
