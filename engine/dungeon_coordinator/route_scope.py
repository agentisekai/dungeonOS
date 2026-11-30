"""A run enters only its route.

Owner, 2026-11-29: "the whole dungeon should be every module connected together"; "thats what pathfinmding is?
its running the right route through an ever growing dungeon"; "dungeons have rooms that don't get used you know".

A route is a list of rooms of one saved dungeon. `route_scope` returns the dungeon cut down to those rooms and
the rooms they read from, for one run, Test or normal use. Every other room of the dungeon is left where it is:
not entered, not compiled, not proven, not changed. Unlike the room tester's `test_scope` it does not pull in the
rest of a level (a level is entered as far as the route goes) and it has no limit of 32 rooms.

A route is given to `requests.prepare(..., route={...})`:

    {"route":  ["<room id>", ...],                  the rooms to enter (what they depend on is added)
     "doors":  {"<entry port id>": {binding}, ...}, for this run only: where a level's starter file comes from.
                                                    {"kind": "starter", "path": "in/..."} = a file of the request;
                                                    {"kind": "room", "room_id": ..., "path": ...} = what another
                                                    level's room wrote (it leaves through that level's exit gate)
     "models": {"<room id>": "<model route>", ...}} for this run only: ask that room on another model route

The saved dungeon is never written by a run: doors and model routes live in the request's own record.
Setting: "route_runs": true (absent: prepare refuses a route, and nothing here runs).
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
from pathlib import PurePosixPath

_DROPPED = ('rooms', 'levels', 'edge_details', 'run_readiness', 'normal_use_readiness')


def check_selection(selection):
    if not isinstance(selection, dict) or set(selection) - {'route', 'doors', 'models'}:
        raise ValueError('A route is an object with "route" (room ids) and optionally "doors" and "models"')
    rooms = selection.get('route')
    if not isinstance(rooms, list) or not rooms or any(not isinstance(rid, str) or not rid for rid in rooms) or len(set(rooms)) != len(rooms):
        raise ValueError('A route names one or more distinct rooms')
    for key in ('doors', 'models'):
        if not isinstance(selection.get(key) or {}, dict):
            raise ValueError(f'A route\'s "{key}" must be an object')
    return rooms, selection.get('doors') or {}, selection.get('models') or {}


def _added_port(level_id, room_id, path, room):
    """An exit port for an output that leaves the level on this route (the level's own form, same checks)."""
    tag = hashlib.sha256(f'{room_id}:{path}'.encode()).hexdigest()[:10]
    port_id = f'{level_id}_exit_x{tag}'
    checks = deepcopy([c for c in room.get('checks') or [] if c.get('path') == path])
    return {'id': port_id, 'room_id': room_id, 'path': path,
            'export_path': f'out/levels/{level_id}/exports/{port_id}/{PurePosixPath(path).name}',
            'output_contract': deepcopy((room.get('output_contracts') or {}).get(path)),
            'checks': checks, 'check': deepcopy(checks[0]) if checks else None, 'configured': bool(checks), 'route_port': True}


def route_scope(board, selection):
    """The dungeon cut down to one route. Returns a new board; `board` is not changed."""
    from .level_modules import _exit_contract
    from .level_api import validate_level_bindings
    wanted, doors, models = check_selection(selection)
    rooms = {room['id']: room for room in board['rooms']}
    levels = {level['id']: level for level in board.get('levels') or []}
    ports = {port['id']: (level, port) for level in levels.values() for port in level.get('entry_ports') or []}
    missing = [rid for rid in wanted if rid not in rooms]
    if missing:
        raise ValueError('Unknown room on the route: ' + ', '.join(missing[:6]))
    for port_id, binding in doors.items():
        if port_id not in ports:
            raise ValueError('Unknown level entry on the route: ' + str(port_id))
        if not isinstance(binding, dict) or binding.get('kind') not in ('starter', 'room'):
            raise ValueError('A door is a starter file or another room\'s output')
    # the rooms entered: the route, what each reads from, and the rooms the doors lead from
    included, pending = set(), list(wanted)
    pending += [binding['room_id'] for binding in doors.values() if binding.get('kind') == 'room' and isinstance(binding.get('room_id'), str)]
    while pending:
        rid = pending.pop()
        if rid in included:
            continue
        if rid not in rooms:
            raise ValueError('Unknown prerequisite room: ' + str(rid))
        included.add(rid)
        pending.extend(dep.partition('.')[0] for dep in rooms[rid].get('depends_on') or [])
    result = {key: value for key, value in board.items() if key not in _DROPPED}
    result['rooms'] = [deepcopy(room) for room in board['rooms'] if room['id'] in included]
    by_id = {room['id']: room for room in result['rooms']}
    result['levels'] = []
    scoped_levels = {}
    for level in board.get('levels') or []:
        members = [rid for rid in level['room_ids'] if rid in included]
        if not members:
            continue
        cut = {key: deepcopy(value) for key, value in level.items() if key not in ('room_ids', 'entry_ports', 'exit_ports', 'exit_contract')}
        cut['room_ids'] = members
        cut['entry_ports'] = []
        for port in level.get('entry_ports') or []:
            needed = [rid for rid in port['required_by'] if rid in included]
            if needed:
                cut['entry_ports'].append({**deepcopy(port), 'required_by': needed})
        cut['exit_ports'] = [deepcopy(port) for port in level.get('exit_ports') or [] if port['room_id'] in included]
        # an output that only rooms off the route read now leaves the level: it gets an exit port of its own,
        # so the thin route's result passes an exit gate like any other
        read_here = {dep.partition('.')[2] + '@' + dep.partition('.')[0] for rid in members for dep in by_id[rid].get('depends_on') or [] if '.' in dep}
        exported = {(port['room_id'], port['path']) for port in cut['exit_ports']}
        for rid in members:
            for path in by_id[rid].get('outputs') or []:
                if f'{path}@{rid}' not in read_here and (rid, path) not in exported:
                    cut['exit_ports'].append(_added_port(level['id'], rid, path, by_id[rid]))
                    exported.add((rid, path))
        scoped_levels[level['id']] = cut
        result['levels'].append(cut)
    # doors, for this run only
    for port_id, binding in doors.items():
        level = scoped_levels.get(ports[port_id][0]['id'])
        port = next((p for p in (level or {}).get('entry_ports') or [] if p['id'] == port_id), None)
        if port is None:
            continue    # the route does not go through that entry
        if binding['kind'] == 'starter':
            port['binding'] = {'kind': 'starter', 'path': binding.get('path')}
            continue
        giver = by_id[binding['room_id']]
        giver_level = scoped_levels.get(giver.get('level_id'))
        if giver_level is not None and not any(p['room_id'] == giver['id'] and p['path'] == binding.get('path') for p in giver_level['exit_ports']):
            if binding.get('path') not in (giver.get('outputs') or []):
                raise ValueError('A door must lead from a declared output of that room')
            giver_level['exit_ports'].append(_added_port(giver_level['id'], giver['id'], binding['path'], giver))
        port['binding'] = {'kind': 'room', 'room_id': giver['id'], 'path': binding.get('path')}
        for target in port['required_by']:
            room = by_id[target]
            if giver['id'] not in room.setdefault('depends_on', []):
                room['depends_on'].append(giver['id'])
                room.setdefault('dependency_only', []).append(giver['id'])
                room.setdefault('entry_binding_controls', []).append(giver['id'])
    for level in result['levels']:
        level['exit_contract'] = _exit_contract(level['exit_ports'])
    for rid, alias in models.items():
        if rid in by_id and by_id[rid].get('model') and isinstance(alias, str) and alias:
            by_id[rid]['model'] = alias
    validate_level_bindings(result)
    result['route_scope'] = {'rooms_in_dungeon': len(board['rooms']), 'levels_in_dungeon': len(board.get('levels') or []),
                             'rooms_entered': len(result['rooms']), 'rooms_not_entered': len(board['rooms']) - len(result['rooms']),
                             'levels_entered': len(result['levels']), 'named_on_route': len(wanted)}
    return result


def not_entered(board, selection):
    """The rooms of the dungeon a route leaves alone, by level: {level label: [room ids]}."""
    scoped = {room['id'] for room in route_scope(board, selection)['rooms']}
    labels = {level['id']: level.get('label') or level['id'] for level in board.get('levels') or []}
    left = {}
    for room in board['rooms']:
        if room['id'] not in scoped:
            left.setdefault(labels.get(room.get('level_id'), '(no level)'), []).append(room['id'])
    return left
