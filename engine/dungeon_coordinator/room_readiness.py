"""Describe executable capabilities without treating gate prose as work instructions."""
from __future__ import annotations

from .topologies import ECC_ROOM_CATALOG
from .stations import STATIONS, get_station
from pathlib import PurePosixPath
from dsh.contracts import validate_safe_rel_path


GATE_STATIONS = {'scope-guard', 'security-shield'}
_BUNDLE_FORMATS = {'directory', 'folder', 'artifact_bundle'}


def _directory_format(contract):
    return str((contract or {}).get('format', '')).strip().casefold().replace(' ', '_') in _BUNDLE_FORMATS


def _validated_directory_requirements(value):
    if not isinstance(value, dict) or len(value) > 64:
        raise ValueError('Source directory outputs must be a mapping of at most 64 paths')
    for path, original in value.items():
        if not isinstance(path, str) or not path.startswith('out/') or len(path) > 500:
            raise ValueError('Source directory output keys must be local paths under out/')
        validate_safe_rel_path(path)
        if not isinstance(original, str) or not original.endswith('/') or len(original) > 500:
            raise ValueError('Original directory outputs must name a relative directory ending in /')
        validate_safe_rel_path(original.rstrip('/'))
    return dict(value)


def directory_output_requirements(room, previous=None):
    """Retain source bundle meaning independently of editable output descriptions.

    Requirements apply only when the same local output path is still selected.
    A custom fork can deliberately choose new file outputs without erasing its origin.
    """
    result = {}
    for initial in (previous, room):
        ancestor, depth = initial, 0
        while ancestor:
            if not isinstance(ancestor, dict) or depth >= 16:
                raise ValueError('Source room ancestry must be an object chain under 16 levels')
            result.update(_validated_directory_requirements(ancestor.get('source_directory_outputs', {})))
            for path in ECC_ROOM_CATALOG.get(ancestor.get('id'), {}).get('outputs', []):
                if path.endswith('/'):
                    result['out/' + path.rstrip('/')] = path
            outputs = (ancestor.get('scope_io') or {}).get('outputs') or ancestor.get('outputs', [])
            contracts = ancestor.get('output_contracts') or {}
            for path in outputs:
                if str(path).endswith('/') or _directory_format(contracts.get(path)):
                    result.setdefault(str(path).rstrip('/'), str(path).rstrip('/') + '/')
            ancestor = ancestor.get('origin_room')
            depth += 1
    return _validated_directory_requirements(result)


def effective_inputs(room):
    if room.get('inputs'):
        return list(room['inputs'])
    station = room.get('station_id')
    if station not in STATIONS:
        return ['in/task.txt']
    required = list(STATIONS[station]['required_inputs'])
    if station not in GATE_STATIONS:
        return required
    artifacts = [dep.partition('.')[2] for dep in room.get('depends_on', [])]
    result = []
    for slot in required:
        matches = [p for p in artifacts if PurePosixPath(p).name == PurePosixPath(slot).name]
        result.append(matches[0] if len(matches) == 1 else slot)
    return result



def _file_output_blockers(room):
    contracts = room.get('output_contracts') or {}
    outputs = (room.get('scope_io') or {}).get('outputs') or room.get('outputs', [])
    source = directory_output_requirements(room)
    bundles = [path for path in outputs
               if str(path).endswith('/') or _directory_format(contracts.get(path)) or path in source]
    if bundles:
        return ['Directory/artifact-bundle outputs need an artifact-bundle adapter; current model and native station adapters deliver files only: ' + ', '.join(bundles)]
    return []


def validate_file_output_capability(rooms):
    """Hold unsupported bundles at execution boundaries, while allowing draft edits."""
    blockers = [blocker for room in rooms for blocker in _file_output_blockers(room)]
    if blockers:
        raise ValueError(' '.join(blockers))


def _station_readiness(room, station, mission, purpose):
    meta = get_station(station)
    stale = room.get('implementation_sha256') and room['implementation_sha256'] != meta['sha256']
    blockers = _file_output_blockers(room)
    if stale:
        blockers.append('Selected script version is unavailable; review its replacement.')
    return {'kind': 'gate' if station in GATE_STATIONS else 'station',
            'mission': mission if stale else meta['description'], 'purpose': purpose,
            'inputs': effective_inputs(room), 'capability': f'Offline station: {station}',
            'blockers': blockers,
            'state': 'NEEDS_CONFIGURATION' if blockers else 'STATION_AVAILABLE_REQUIRES_INPUTS'}


def room_readiness(room):
    station = room.get('station_id')
    if room.get('implementation_state') == 'UNBOUND':
        return {'kind': 'slot', 'mission': '', 'purpose': room.get('purpose') or room.get('label') or '',
                'inputs': effective_inputs(room), 'capability': 'Unbound implementation slot',
                'blockers': ['Choose a compatible room implementation for this slot; its original gates are retained.'], 'state': 'NEEDS_CONFIGURATION'}
    if room.get('gate_station_id') and station != room['gate_station_id']:
        return {'kind': 'gate', 'mission': '', 'purpose': room.get('purpose') or room.get('label') or '',
                'inputs': effective_inputs(room), 'capability': 'Required offline verifier: '+room['gate_station_id'],
                'blockers': ['This evidence gate requires its offline verifier; a model cannot replace the checker.'], 'state': 'NEEDS_CONFIGURATION'}
    mission = str((room.get('instructions') if room.get('source_line_start') else room.get('mission')) or room.get('instructions') or '').strip()
    if mission == str(room.get('exit_gate') or '').strip():
        mission = ''
    purpose = room.get('purpose') or ECC_ROOM_CATALOG.get(room.get('id'), {}).get('purpose') or room.get('label') or ''
    if station:
        return _station_readiness(room, station, mission, purpose)
    blockers = _file_output_blockers(room)
    if not mission:
        blockers.append('Define the work instructions; an exit criterion is not a mission.')
    if not room.get('adapted') and (room.get('source_line_start') or room.get('required_adapter')):
        blockers.append('Source draft: review the complete procedure, bind its inputs and execution adapter, and define independent checks before running.')
    if any(str(path).lower().endswith(('.pdf', '.png', '.jpg', '.docx', '.xlsx', '.zip')) for path in room.get('outputs', [])):
        blockers.append('This output needs a binary-document script adapter; the model room emits text files only.')
    # These legacy templates promise execution that the text-file adapter cannot perform.
    if room.get('id') in {'R4_tdd_red', 'R8_verify_green'} and not room.get('adapted'):
        blockers.append('Bind a sandboxed test-runner adapter, repository snapshot, feature spec and runner command. The current model adapter cannot run tests.')
    return {'kind': 'room', 'mission': mission, 'purpose': purpose, 'inputs': effective_inputs(room),
            'capability': 'Local model → text files. No shell, test runner, network or binary document editor.',
            'blockers': blockers, 'state': 'NEEDS_CONFIGURATION' if blockers else 'DRAFT_REQUIRES_ACCEPTANCE'}
