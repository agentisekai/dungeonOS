"""Pure, lossless module insertion; bindings and execution belong to the caller."""
from __future__ import annotations

from copy import deepcopy

from .library import require_project_source
from pathlib import PurePosixPath
from uuid import uuid4

from dsh.contracts import validate_safe_rel_path


def _identity(value, name):
    if not isinstance(value, str) or not value.strip() or '.' in value:
        raise ValueError(f'{name} must be a nonempty ID without dots')
    return value


def _unique_rows(rows, key, name):
    if not isinstance(rows, list):
        raise ValueError(f'{name} must be a list')
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f'{name} entries must be objects')
        identity = _identity(row.get(key), f'{name} {key}')
        if identity in result:
            raise ValueError(f'Duplicate {name} ID: {identity}')
        result[identity] = row
    return result


def _acyclic(prerequisites):
    remaining = {rid: set(deps) for rid, deps in prerequisites.items()}
    while remaining:
        ready = {rid for rid, deps in remaining.items() if not deps}
        if not ready:
            raise ValueError('Room dependencies contain a cycle')
        remaining = {rid: deps - ready for rid, deps in remaining.items() if rid not in ready}


def validate_level_board(board):
    """Reject broken room references, cycles and inconsistent level membership."""
    if not isinstance(board, dict):
        raise ValueError('Board must be an object')
    rooms = _unique_rows(board.get('rooms', []), 'id', 'board rooms')
    levels = _unique_rows(board.get('levels', []), 'id', 'levels')
    prerequisites = {}
    for rid, room in rooms.items():
        deps = room.get('depends_on', [])
        if not isinstance(deps, list):
            raise ValueError(f'Room {rid} depends_on must be a list')
        sources = set()
        for dep in deps:
            if not isinstance(dep, str) or not dep:
                raise ValueError(f'Invalid dependency reference on {rid}')
            source, separator, path = dep.partition('.')
            if source not in rooms:
                raise ValueError(f'Unknown dependency {source!r} on {rid}')
            explicit_inputs = room.get('inputs')
            incompatible_input = isinstance(explicit_inputs, list) and path not in explicit_inputs
            if separator and (path not in rooms[source].get('outputs', []) or incompatible_input):
                raise ValueError(f'Undeclared artifact dependency {dep!r} on {rid}')
            sources.add(source)
        control = room.get('dependency_only', [])
        if not isinstance(control, list) or any(not isinstance(dep, str) or dep not in deps or dep not in rooms for dep in control):
            raise ValueError(f'Invalid dependency_only references on {rid}')
        prerequisites[rid] = sources
    _acyclic(prerequisites)
    memberships = {}
    for lid, level in levels.items():
        members = level.get('room_ids')
        if not isinstance(members, list) or any(not isinstance(r, str) for r in members) or len(members) != len(set(members)):
            raise ValueError(f'Invalid room membership for level {lid}')
        for rid in members:
            if rid not in rooms or rid in memberships or rooms[rid].get('level_id') != lid:
                raise ValueError(f'Inconsistent level membership for room {rid}')
            memberships[rid] = lid
        _validate_ports(level, rooms)
    for rid, room in rooms.items():
        if room.get('level_id') and memberships.get(rid) != room['level_id']:
            raise ValueError(f'Room {rid} has an unknown or inconsistent level membership')


def _validate_ports(level, rooms):
    port_ids = set()
    members = set(level['room_ids'])
    for kind in ('entry_ports', 'exit_ports'):
        ports = _unique_rows(level.get(kind, []), 'id', kind)
        if port_ids.intersection(ports):
            raise ValueError(f"Duplicate port ID in level {level['id']}")
        port_ids.update(ports)
        for port in ports.values():
            path = port.get('path')
            if kind == 'entry_ports':
                targets = port.get('required_by')
                if not isinstance(targets, list) or not targets or any(
                    not isinstance(rid, str) or rid not in members or path not in rooms[rid].get('inputs', [])
                    for rid in targets
                ):
                    raise ValueError(f"Invalid entry port membership in level {level['id']}")
            else:
                rid = port.get('room_id')
                if not isinstance(rid, str) or rid not in members or path not in rooms[rid].get('outputs', []):
                    raise ValueError(f"Invalid exit port membership in level {level['id']}")
                validate_safe_rel_path(port.get('export_path', ''))


def _source_rooms(module):
    if not isinstance(module, dict):
        raise ValueError('Module must be an object')
    _identity(module.get('module_id'), 'module_id')
    rooms = _unique_rows(module.get('rooms'), 'room_id', 'source rooms')
    if not rooms:
        raise ValueError('Module requires at least one room')
    for rid, room in rooms.items():
        for field in ('inputs', 'outputs'):
            paths = room.get(field, [])
            if not isinstance(paths, list) or any(not isinstance(p, str) for p in paths) or len(set(paths)) != len(paths):
                raise ValueError(f'Room {rid} {field} must contain distinct paths')
            for path in paths:
                validate_safe_rel_path(path)
        checks = room.get('checks', [])
        if not isinstance(checks, list) or any(not isinstance(c, dict) for c in checks):
            raise ValueError(f'Room {rid} checks must be a list of objects')
        if any(c.get('path') not in room.get('outputs', []) for c in checks):
            raise ValueError(f'Room {rid} checks must name declared outputs')
        contracts = room.get('output_contracts', {})
        if not isinstance(contracts, dict) or set(contracts) - set(room.get('outputs', [])):
            raise ValueError(f'Room {rid} output contracts must name declared outputs')
        if any(not isinstance(c, dict) for c in contracts.values()):
            raise ValueError(f'Room {rid} output contracts must be objects')
    return rooms


def _source_prerequisites(rooms):
    ids = list(rooms)
    graph = {}
    for rid, room in rooms.items():
        refs = room.get('depends_on', [])
        if not isinstance(refs, list):
            raise ValueError(f'Room {rid} depends_on must be a list')
        deps = []
        for ref in refs:
            if type(ref) is int and 1 <= ref <= len(ids):
                source = ids[ref - 1]
            elif isinstance(ref, str) and ref in rooms:
                source = ref
            else:
                raise ValueError(f'Invalid source dependency {ref!r} on {rid}')
            if source not in deps:
                deps.append(source)
        graph[rid] = deps
    _acyclic(graph)
    return graph


def _ancestors(rid, graph):
    result, pending = set(), list(graph[rid])
    while pending:
        source = pending.pop()
        if source not in result:
            result.add(source)
            pending.extend(graph[source])
    return result


def _artifact_sources(rooms, graph):
    producers = {}
    for rid, room in rooms.items():
        for path in room.get('outputs', []):
            producers.setdefault(path, []).append(rid)
    sources = {}
    for rid, room in rooms.items():
        ancestors = _ancestors(rid, graph)
        for path in room.get('inputs', []):
            candidates = [p for p in producers.get(path, []) if p != rid]
            upstream = [p for p in candidates if p in ancestors]
            candidates = upstream or candidates
            if len(candidates) > 1:
                raise ValueError(f'Ambiguous upstream producers for {path!r} on {rid}')
            if candidates:
                sources[rid, path] = candidates[0]
    combined = {rid: set(deps) for rid, deps in graph.items()}
    for (rid, _path), source in sources.items():
        combined[rid].add(source)
    _acyclic(combined)
    return sources


def _ports(level_id, rooms, copied_ids, sources):
    entries, exits = {}, []
    consumed = {(source, path) for (_rid, path), source in sources.items()}
    for rid, room in rooms.items():
        for path in room.get('inputs', []):
            if (rid, path) not in sources:
                if path not in entries:
                    entries[path] = {'id': f'{level_id}_entry_{len(entries) + 1:02d}', 'path': path,
                                     'required_by': [], 'binding': None}
                entries[path]['required_by'].append(copied_ids[rid])
        for path in room.get('outputs', []):
            if (rid, path) in consumed:
                continue
            port_id = f'{level_id}_exit_{len(exits) + 1:02d}'
            export = f'out/levels/{level_id}/exports/{port_id}/{PurePosixPath(path).name}'
            checks = deepcopy([c for c in room.get('checks', []) if c.get('path') == path])
            exits.append({'id': port_id, 'room_id': copied_ids[rid], 'path': path, 'export_path': export,
                          'output_contract': deepcopy(room.get('output_contracts', {}).get(path)),
                          'checks': checks, 'check': deepcopy(checks[0]) if checks else None, 'configured': bool(checks)})
    return list(entries.values()), exits


def _exit_contract(exits):
    from .declarative_gates import export_check
    contract = {'outputs': [], 'checks': [], 'output_contracts': {}}
    for index, port in enumerate(exits):
        export = port['export_path']
        contract['outputs'].append(export)
        for original in port['checks']:
            contract['checks'].append(deepcopy(export_check(original, export, f'in/export_{index % 4:02d}.bin')))
        if port['output_contract'] is not None:
            output = deepcopy(port['output_contract'])
            if 'path' in output:
                output['path'] = export
            contract['output_contracts'][export] = output
    return contract


def insert_module_level(board, module, *, label=None):
    """Return a deep copy with one uniquely identified, unbound module level.

    Original room contracts and qualifications are untouched. Explicit control
    prerequisites stay ID-only; inferred artifact edges require exact path matches.
    No source installation, adapter selection or acceptance checks are invented.
    """
    require_project_source(module)
    validate_level_board(board)
    rooms = _source_rooms(module)
    graph = _source_prerequisites(rooms)
    sources = _artifact_sources(rooms, graph)
    result = deepcopy(board)
    used = {r['id'] for r in result.get('rooms', [])} | {l['id'] for l in result.get('levels', [])}
    level_id = 'L' + uuid4().hex
    while level_id in used:
        level_id = 'L' + uuid4().hex
    copied_ids = {rid: f'{level_id}_R{index:03d}' for index, rid in enumerate(rooms, 1)}
    if used.intersection(copied_ids.values()):
        raise ValueError('Generated room ID collision')
    x = max((r.get('ui', {}).get('x', 0) for r in result.get('rooms', [])), default=-340) + 400
    new_rooms = []
    for index, (rid, source) in enumerate(rooms.items()):
        room = deepcopy(source)
        artifact_producers = {sources[rid, path] for path in source.get('inputs', []) if (rid, path) in sources}
        controls = [copied_ids[dep] for dep in graph[rid] if dep not in artifact_producers]
        artifacts = [f'{copied_ids[sources[rid, path]]}.{path}' for path in source.get('inputs', []) if (rid, path) in sources]
        room.update(id=copied_ids[rid], level_id=level_id, module_id=module['module_id'], module_room_id=rid,
                    depends_on=controls + artifacts, dependency_only=controls,
                    ui={'x': x + (index % 3) * 320, 'y': 60 + (index // 3) * 240})
        new_rooms.append(room)
    entries, exits = _ports(level_id, rooms, copied_ids, sources)
    level = {'id': level_id, 'label': label if label is not None else module.get('name', module['module_id']),
             'module_id': module['module_id'], 'room_ids': list(copied_ids.values()),
             'entry_ports': entries, 'exit_ports': exits, 'exit_contract': _exit_contract(exits)}
    if not isinstance(level['label'], str) or not level['label'].strip():
        raise ValueError('Level label must be nonempty text')
    result.setdefault('rooms', []).extend(new_rooms)
    result.setdefault('levels', []).append(level)
    validate_level_board(result)
    return result
