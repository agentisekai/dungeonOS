"""Explicit, operator-bound original skill execution through Pathfinder Scout."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re

from dsh.contracts import validate_safe_rel_path

from .declarative_gates import validate_checks
from .loopback_http import validate_loopback_endpoint
from .models import room_model_route, route_inference_enabled
from .room_qualification import board_qualification
from .room_readiness import effective_inputs, room_readiness
from .skill_compiler import baseline_library_skill
from .source_fidelity import read_owned_file


_SKILL_ID = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')
_SHA = re.compile(r'[a-f0-9]{64}')
_BASE = 'in/.original-skill/'
_SKILL_FILE = _BASE + 'SKILL.md'
_BINDING_KEYS = {'library_id', 'source_sha256', 'mission', 'model', 'inputs', 'outputs', 'checks', 'resources'}


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _valid_id(value):
    return isinstance(value, str) and bool(_SKILL_ID.fullmatch(value))


def _paths(paths, prefix):
    if not 1 <= len(paths) <= 16 or len({path.casefold() for path in paths if isinstance(path, str)}) != len(paths):
        raise ValueError('Approved skill artifact paths must be distinct names')
    for path in paths:
        validate_safe_rel_path(path)
        if not path.startswith(prefix) or path.casefold() == _BASE.rstrip('/') or path.casefold().startswith(_BASE):
            raise ValueError('Approved skill artifact path is outside its declared input or output scope')


def _digest_map(pins, *, allow_unpinned=False):
    if not isinstance(pins, dict) or any(
        not isinstance(key, str) or (
            not (allow_unpinned and value is None)
            and (not isinstance(value, str) or not _SHA.fullmatch(value))
        )
        for key, value in pins.items()
    ):
        raise ValueError('Approved skill pins must map paths to SHA256 digests')
    return pins


def original_skill_binding(config, name):
    registry = config.get('pathfinder_original_skills', {})
    if not _valid_id(name) or not isinstance(registry, dict) or name not in registry:
        raise ValueError('Original skill is not approved in Pathfinder configuration')
    binding = deepcopy(registry[name])
    if not isinstance(binding, dict) or set(binding) - {'replacement', 'steps', 'planner', 'goldfish_exit_gate', 'goldfish_invariants', 'model_retry_calls', 'source_sections', 'room_order'} != _BINDING_KEYS:
        raise ValueError('Invalid approved original skill binding fields')
    if 'steps' in binding and 'replacement' in binding:
        raise ValueError('A skill frontier uses reviewed steps or a single-room replacement')
    if 'planner' in binding and 'steps' not in binding:
        raise ValueError('A skill planner requires reviewed frontier steps')
    if 'model_retry_calls' in binding:
        retries = binding['model_retry_calls']
        if 'steps' not in binding or type(retries) is not int or retries < 0:
            raise ValueError('Approved frontier model retry calls must be a nonnegative integer')
    source_hash = binding['source_sha256']
    if not isinstance(source_hash, str) or not _SHA.fullmatch(source_hash):
        raise ValueError('Approved original skill requires an exact source pin')
    mission = binding['mission']
    if not isinstance(mission, str) or not mission.strip() or len(mission.encode('utf-8')) > 1200:
        raise ValueError('Approved original skill requires a bounded mission')
    inputs, outputs = _digest_map(binding['inputs'], allow_unpinned=True), binding['outputs']
    if not isinstance(outputs, list):
        raise ValueError('Approved skill outputs must be an artifact path list')
    _paths(inputs, 'in/')
    _paths(outputs, 'out/')
    validate_checks(binding['checks'], outputs, inputs=inputs)
    resources = _digest_map(binding['resources'])
    if len(inputs) + len(resources) + 1 > 16:
        raise ValueError('Approved original skill exceeds the Pathfinder input file limit')
    return binding


def validate_original_skill_inputs(binding, supplied):
    pins = binding['inputs']
    if not isinstance(supplied, dict) or set(supplied) != set(pins) or any(
        not isinstance(text, str) or not text.strip() for text in supplied.values()
    ):
        raise ValueError('Supply exactly the declared inputs as nonempty text')
    if any(pin is not None and _sha(supplied[path].encode('utf-8')) != pin for path, pin in pins.items()):
        raise ValueError('An original skill input differs from its reviewed input pin')
    return supplied


def _local_model(config, room):
    alias, _role = room_model_route(room)
    route = config.get('models', {}).get(alias)
    if not isinstance(route, dict) or route.get('provider') != 'ollama':
        raise ValueError('Original skill execution requires a configured local text model')
    validate_loopback_endpoint(route['endpoint'])
    if not route_inference_enabled(route):
        raise ValueError('The approved original skill model is disabled by owner configuration')


def _reviewed_resources(compiled, pins):
    inventory = compiled['resource_requirements']
    if {row['path'] for row in inventory} != set(pins) or any(
        row['status'] != 'PRESENT_UNREVIEWED' or row.get('sha256') != pins[row['path']] for row in inventory
    ):
        raise ValueError('Original skill resource inventory is missing or differs from its approved resource pins')
    root = Path(compiled['source']).parent
    staged = {}
    for relative, pin in pins.items():
        raw = read_owned_file(root, relative)
        if _sha(raw) != pin:
            raise ValueError('Original skill resource changed during capture')
        staged[_BASE + relative] = raw.decode('utf-8')
    if len({path.casefold() for path in (*staged, _SKILL_FILE)}) != len(staged) + 1:
        raise ValueError('Original skill resource paths collide with the protected source bundle')
    return staged


def _capture_source(service, binding):
    compiled = baseline_library_skill(service.library, binding['library_id'])['compiled']
    if compiled['source_sha256'] != binding['source_sha256']:
        raise ValueError('Original skill differs from its reviewed source pin')
    if compiled['metadata_status']['status'] == 'UNPARSED' or compiled['requirements']:
        raise ValueError('Original skill declares requirements that need a separate executor binding')
    return compiled, _reviewed_resources(compiled, binding['resources'])


def _original_room(name, binding, compiled, resources):
    staged = {_SKILL_FILE: compiled['source_markdown'], **resources}
    room = {
        'id': 'original_skill', 'label': name,
        'mission': binding['mission'] + (
            '\nFollow the pinned original skill in ' + _SKILL_FILE + ' for this task within the approved mission. '
            'Use the declared task inputs and produce only the declared output files. Do not publish or call tools.'
        ),
        'model': binding['model'], 'data_classification': 'local-only',
        'inputs': [*binding['inputs'], *staged], 'outputs': binding['outputs'],
        'checks': binding['checks'],
    }
    return {'dungeon_id': 'original-skill-' + name, 'rooms': [room]}, room, staged


def _qualified_replacement(service, binding):
    reference = binding.get('replacement')
    if reference is None:
        return None
    if not isinstance(reference, dict) or set(reference) != {'board_id', 'revision_id'} or any(
        not isinstance(value, str) or not value for value in reference.values()
    ):
        raise ValueError('Replacement needs a saved Pathfinder board and revision')
    try:
        board = service.dungeon_map.read_board(reference['board_id'])
    except (FileNotFoundError, KeyError):
        return None
    rooms = board.get('rooms') or []
    if board.get('revision_id') != reference['revision_id'] or len(rooms) != 1:
        return None
    room, = rooms
    if room.get('source_sha256') != binding['source_sha256'] or (
        set(effective_inputs(room)) != set(binding['inputs']) or room.get('outputs') != binding['outputs']
    ):
        return None
    qualification = board_qualification(service, board)
    if qualification['state'] != 'SMOKE_READY' or not qualification['rooms']:
        return None
    return board, room


def _run_payload(board, room, files, binding):
    return {
        'board': board, 'goal': binding['mission'], 'starter_files': files,
        'script': [{'action': 'ENTER_ROOM', 'room_id': room['id']}, {'action': 'FINISH_DUNGEON'}],
        'required_rooms': [room['id']], 'exit_checks': binding['checks'], 'max_steps': 2,
    }


def _run_frontier(orchestrator, name, binding, supplied, evidence):
    from .pathfinder_skill_plan import compile_frontier
    service = orchestrator.service
    planner = binding.get('planner', service.config.get('designer_model', 'local-reviewer'))
    _local_model(service.config, {'model': planner})
    _local_model(service.config, {'model': binding['model']})
    source, resources = _capture_source(service, binding)
    rooms, staged, sections = compile_frontier(binding, supplied, resources, source['source_markdown'])
    # Which room is entered next. "model" (the default): a model is shown the goal and the rooms that can be
    # entered and chooses. "script": the declared dependencies already say which rooms can be entered and
    # every one of them must run, so there is nothing to decide; the first one in the module's order is
    # entered and no model sees the map. For built modules (owner, 2026-11-28: fog of war; script first).
    order = binding.get('room_order', 'model')
    if order not in ('model', 'script'):
        raise ValueError('room_order is "model" or "script"')
    evidence.update(route='skill_frontier', planner=planner, sections=sections, room_order=order,
                    source_bundle_sha256=source['source_identity']['bundle_sha256'],
                    resources=dict(binding['resources']))
    if 'model_retry_calls' in binding:
        from .pathfinder_usage import frontier_model_budget
        evidence['model_budget'] = frontier_model_budget(
            rooms, binding['model_retry_calls'], goldfish=orchestrator.goldfish_preflight is not None,
            review_exit=bool(binding.get('goldfish_exit_gate', False)), scripted_order=order == 'script',
        )
    return orchestrator.run_from_board({
        'board': {'dungeon_id': 'skill-frontier-' + name, 'rooms': rooms,
                  'module_spec': {'goldfish_exit_gate': bool(binding.get('goldfish_exit_gate', False)), 'invariants': list(binding.get('goldfish_invariants', []))}},
        'goal': binding['mission'], 'starter_files': {**supplied, **staged},
        'required_rooms': [room['id'] for room in rooms], 'exit_checks': binding['checks'],
        'max_steps': 2 * len(rooms) + 1,
    }, skill_execution=evidence)


def run_original_skill(orchestrator, payload):
    if set(payload) != {'original_skill', 'inputs'}:
        raise ValueError('Original skill request only accepts original_skill and inputs')
    service = orchestrator.service
    name = payload['original_skill']
    binding = original_skill_binding(service.config, name)
    supplied = validate_original_skill_inputs(binding, payload['inputs'])
    evidence = {
        'name': name, 'library_id': binding['library_id'], 'source_sha256': binding['source_sha256'],
        'binding_sha256': _sha(json.dumps(binding, sort_keys=True, allow_nan=False).encode('utf-8')),
        'inputs': {path: _sha(text.encode('utf-8')) for path, text in supplied.items()},
    }
    if 'steps' in binding:
        return _run_frontier(orchestrator, name, binding, supplied, evidence)
    replacement = _qualified_replacement(service, binding)
    if replacement:
        board, room = replacement
        evidence.update(route='qualified_module', board_revision_id=board['revision_id'])
        staged = {}
    else:
        compiled, resources = _capture_source(service, binding)
        board, room, staged = _original_room(name, binding, compiled, resources)
        evidence.update(route='original_skill', source_bundle_sha256=compiled['source_identity']['bundle_sha256'],
                        resources=dict(binding['resources']))
    if not room.get('station_id'):
        _local_model(service.config, room)
    blockers = room_readiness(room)['blockers']
    if blockers:
        raise ValueError(' '.join(blockers))
    return orchestrator.run_from_board(_run_payload(board, room, {**supplied, **staged}, binding),
                                       skill_execution=evidence)
