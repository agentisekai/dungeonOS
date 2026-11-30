"""Bind fixed offline gate slots to explicit board artifacts, never demo fixtures."""
from pathlib import PurePosixPath

from .stations import STATIONS


def bind_gate_inputs(room, station_id, idx_by_id, upstream_outputs, starter_files):
    if station_id not in {'scope-guard', 'security-shield'}:
        return _bind_fixed_station(room, station_id, idx_by_id, upstream_outputs, starter_files)
    required = ['spec.json', 'room.diff'] if station_id == 'scope-guard' else ['room.diff']
    edges = []
    for dep in room.get('depends_on', []):
        source, _, artifact = dep.partition('.')
        if artifact not in upstream_outputs.get(source, []):
            raise ValueError(f'{room["id"]}: undeclared upstream artifact {dep}')
        edges.append((source, artifact))
    inputs, dependencies = [], []
    for slot in required:
        matches = [(source, path) for source, path in edges if PurePosixPath(path).name == slot]
        if len(matches) > 1:
            raise ValueError(f'{room["id"]}: ambiguous gate input {slot}')
        if matches:
            source, path = matches[0]
            dependencies.append(idx_by_id[source])
        else:
            path = 'in/' + slot
            if path not in starter_files:
                raise ValueError(f'{room["id"]}: bind actual {slot} evidence; sample data is not substituted')
        inputs.append(path)
    if any(path not in inputs for _, path in edges):
        raise ValueError('A connected artifact has no matching script input slot; fix the handoff binding.')
    if room.get('inputs') and set(room['inputs']) != set(inputs):
        raise ValueError('Declared inputs do not match this script binding; update the input contract explicitly.')
    return inputs, sorted(set(dependencies))


def _bind_fixed_station(room, station_id, idx_by_id, upstream_outputs, starter_files):
    inputs = list(room.get('inputs') or STATIONS[station_id]['required_inputs'])
    deps = []
    for dep in room.get('depends_on', []):
        source, _, artifact = dep.partition('.')
        if artifact not in upstream_outputs.get(source, []):
            raise ValueError('Undeclared script input: ' + dep)
        if artifact not in inputs:
            inputs.append(artifact)
        deps.append(idx_by_id[source])
    produced = {p for paths in upstream_outputs.values() for p in paths}
    for path in inputs:
        if path not in starter_files and path not in produced:
            raise ValueError('Bind actual script input: ' + path)
    if station_id not in {'json-filter-sort', 'artifact-copy'} and set(inputs) != set(STATIONS[station_id]['required_inputs']):
        raise ValueError('This script requires its named input slots; connect through an explicit input adapter.')
    return inputs, sorted(set(deps))
