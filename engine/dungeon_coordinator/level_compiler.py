"""Compile level boundaries into ordinary gated rooms with isolated artifact storage."""
from __future__ import annotations

from copy import deepcopy
import json

from .level_modules import validate_level_board
from .room_readiness import effective_inputs
from .declarative_gates import validate_checks, export_check


def storage_path(room_id, path):
    return f'out/scopes/{room_id}/{path.removeprefix("out/")}'


def ordered_nodes(nodes):
    result, remaining = [], dict(nodes)
    while remaining:
        ready = [rid for rid, node in remaining.items() if set(node['requires']) <= set(result)]
        if not ready:
            raise ValueError('Level dependencies contain a cycle or unresolved reference; a static run cannot execute a loop')
        result.extend(ready)
        for rid in ready:
            del remaining[rid]
    return result


def _same_checks(left, right):
    # JSON equality must distinguish booleans from numbers in expected values.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


class LevelCompiler:
    def __init__(self, board, starter):
        validate_level_board(board)
        self.board, self.starter = board, starter
        self.rooms = {r['id']: r for r in board['rooms']}
        self.levels = {l['id']: l for l in board['levels']}
        self.gates, self.exports, self.nodes = {}, {}, {}
        for level in board['levels']:
            self._boundaries(level)

    def _boundaries(self, level):
        ports = level['exit_ports']
        if not ports:
            raise ValueError(f"{level['label']}: declare the level's exit outputs before execution")
        contract = level['exit_contract']
        validate_checks(contract.get('checks') or [], contract['outputs'])
        if set(contract['outputs']) != {p['export_path'] for p in ports}:
            raise ValueError('Level exit contract differs from its exported artifact ports')
        if not _same_checks(contract['checks'], self._boundary_checks(ports)):
            raise ValueError('Level exit acceptance checks differ from the original port checks')
        self.gates[level['id']] = []
        for start in range(0, len(ports), 4):
            selected = ports[start:start+4]
            gate_id = f"GX_{level['id']}_{start//4+1:02d}"
            if gate_id in self.rooms:
                raise ValueError('Level exit identity collides with a room')
            inputs = {f'in/export_{i:02d}.bin': storage_path(p['room_id'], p['path']) for i, p in enumerate(selected)}
            outputs = {p['export_path']: p['export_path'] for p in selected}
            paths = set(outputs)
            self.nodes[gate_id] = {'kind': 'exit', 'level_id': level['id'], 'requires': list(level['room_ids']),
                'entry': {'mode': 'station', 'station_id': 'artifact-copy', 'mission': 'Export the declared level artifacts without changing their bytes.',
                    'inputs': list(inputs.values()), 'outputs': list(outputs), 'scope_io': {'inputs': inputs, 'outputs': outputs},
                    'output_contracts': {p: deepcopy(c) for p, c in (contract.get('output_contracts') or {}).items() if p in paths},
                    'checks': [deepcopy(c) for c in contract['checks'] if c['path'] in paths]}}
            self.gates[level['id']].append(gate_id)
            for port in selected:
                self.exports[port['room_id'], port['path']] = port['export_path']

    def _boundary_checks(self, ports):
        expected = []
        for index, port in enumerate(ports):
            source = self.rooms[port['room_id']]
            actual = [c for c in source.get('checks') or [] if c['path'] == port['path']]
            if not _same_checks(actual, port['checks']):
                raise ValueError('A room check changed after level insertion; review and refresh its exit contract')
            for check in port['checks']:
                expected.append(deepcopy(export_check(check, port['export_path'], f'in/export_{index % 4:02d}.bin')))
        return expected

    def _source(self, target, source_id, path):
        source = self.rooms.get(source_id)
        if source is None or path not in source['outputs']:
            raise ValueError('Level binding must name an existing declared producer output')
        source_level = source.get('level_id')
        if source_level and source_level != target.get('level_id'):
            exported = self.exports.get((source_id, path))
            if not exported:
                raise ValueError('Use a declared level exit port; internal room outputs cannot bypass its exit gates')
            return exported, self.gates[source_level]
        return storage_path(source_id, path), [source_id]

    def _entry(self, room, local):
        level = self.levels.get(room.get('level_id'))
        port = next((p for p in level['entry_ports'] if p['path'] == local and room['id'] in p['required_by']), None) if level else None
        if not port:
            if local not in self.starter:
                raise ValueError(f"{room['label']}: supply actual input {local}")
            return local, []
        binding = port.get('binding')
        if not binding:
            raise ValueError(f"{level['label']}: bind required entry {local} before execution")
        if binding['kind'] == 'starter':
            if binding['path'] not in self.starter:
                raise ValueError(f"{level['label']}: supply actual entry artifact {binding['path']}")
            return binding['path'], []
        if binding['kind'] != 'room':
            raise ValueError('Unknown level entry binding kind')
        return self._source(room, binding['room_id'], binding['path'])

    def _inputs(self, room, local_inputs):
        inputs, requires = {}, []
        edges = []
        for dep in room.get('depends_on', []):
            source, separator, path = dep.partition('.')
            if separator:
                edges.append((source, path))
            else:
                level_id = self.rooms[source].get('level_id')
                requires.extend(self.gates[level_id] if level_id and level_id != room.get('level_id') else [source])
        for local in local_inputs:
            matches = [(source, path) for source, path in edges if path == local]
            if len(matches) > 1:
                raise ValueError(f"{room['label']}: input {local} has ambiguous producers")
            canonical, deps = self._source(room, *matches[0]) if matches else self._entry(room, local)
            inputs[local] = canonical
            requires.extend(deps)
        if any(path not in local_inputs for _source, path in edges):
            raise ValueError('A connection has no matching declared local input slot')
        return inputs, list(dict.fromkeys(requires))

    def prepare(self):
        from .dungeon_map import _compile_model_room, _compile_station_room
        for index, room in enumerate(self.board['rooms'], 1):
            stripped = {**deepcopy(room), 'depends_on': []}
            if room.get('station_id'):
                entry, _output = _compile_station_room(stripped, room['station_id'])
                entry['inputs'] = list(effective_inputs(room))
            else:
                entry, _output = _compile_model_room(stripped, {room['id']: index}, {}, starter_files=self.starter)
            if not room.get('inputs'):
                for dep in room.get('depends_on', []):
                    path = dep.partition('.')[2]
                    if path and path not in entry['inputs']:
                        entry['inputs'].append(path)
            inputs, requires = self._inputs(room, entry['inputs'])
            if room.get('entered_by') is not None:  # a script decides whether this room is entered
                from .rooms_entered import compile_choice
                compile_choice(self, room, requires)
            if room.get('made_rooms') is not None:  # a pattern room: it reads the list under the slot's name
                from .made_rooms import compile_pattern
                inputs = compile_pattern(self, room, inputs)
            outputs = {p: storage_path(room['id'], p) for p in room['outputs']}
            entry.update(inputs=list(dict.fromkeys(inputs.values())), outputs=list(outputs.values()), scope_io={'inputs': inputs, 'outputs': outputs})
            self.nodes[room['id']] = {'kind': 'room', 'level_id': room.get('level_id'), 'requires': requires, 'entry': entry}
        order = ordered_nodes(self.nodes)
        from .limits import steps as _steps
        if len(order) > _steps():
            raise ValueError(f'This scoped run exceeds {_steps()} steps including level exits.')
        indexes = {rid: index for index, rid in enumerate(order, 1)}
        entries = []
        for rid in order:
            entry = self.nodes[rid]['entry']
            entry['depends_on'] = sorted({indexes[dep] for dep in self.nodes[rid]['requires']})
            if self.nodes[rid]['kind'] == 'exit':
                entry['data_classification'] = ('public' if all(
                    entries[n - 1].get('data_classification', 'local-only') == 'public'
                    for n in entry['depends_on']) else 'local-only')
            entries.append(entry)
        return entries, order


def compile_level_board(board, designer, *, starter_overrides=None):
    starter = {**deepcopy(board.get('starter_files') or {}), **(starter_overrides or {})}
    compiler = LevelCompiler(board, starter)
    rooms, order = compiler.prepare()
    entered = getattr(compiler, 'entered', None)
    if entered:
        from .rooms_entered import draft_choices
        entered = draft_choices(designer.service.config, entered, order)
    made = getattr(compiler, 'made', None)
    if made:
        from .made_rooms import draft_patterns
        made = draft_patterns(designer.service.config, made, order)
    draft = designer.compose_from_phases(f"DungeonBoard ({board['dungeon_id']}): scoped levels", rooms=rooms, starter_files=starter)
    draft['board_revision_id'] = board.get('revision_id')
    draft['board_room_map'] = {f'room_{i:02d}': rid for i, rid in enumerate(order, 1)}
    draft['board_level_map'] = {f'room_{i:02d}': {'level_id': compiler.nodes[rid]['level_id'], 'kind': compiler.nodes[rid]['kind']}
                                for i, rid in enumerate(order, 1) if compiler.nodes[rid]['level_id']}
    if made:
        draft['made_patterns'] = made
    if entered:
        draft['room_choices'] = entered
    draft = designer.write(draft)
    return {'draft': draft, 'dungeon_id': board['dungeon_id'], 'room_order': order, 'requires_operator_checks': True}
