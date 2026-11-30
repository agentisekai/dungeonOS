"""Atomic authored modules use the same isolated level graph on creation and reopen."""
from copy import deepcopy
import re
from uuid import uuid4

from .doctor_sessions import owner_text
from .handoffs import validate_input_contracts, validate_output_contracts
from .level_modules import insert_module_level, _source_prerequisites, _artifact_sources, _ancestors
from .room_blueprints import adapt_room
from .declarative_gates import validate_checks
from .room_readiness import room_readiness

ROOM_FIELDS = {'room_id', 'label', 'purpose', 'purpose_category', 'instructions', 'inputs', 'outputs',
               'input_contracts', 'output_contracts', 'checks', 'executor', 'depends_on', 'evidence_ids',
               'purpose_id', 'needs', 'provides'}
_ONE_ROOM = 'Propose exactly one room per confirmed purpose, with no room for a dropped or unconfirmed purpose: '


def _contracts(value, paths, *, inputs=False):
    if not isinstance(value, dict) or set(value) != set(paths):
        raise ValueError('Describe every declared input and output artifact')
    for contract in value.values():
        if not isinstance(contract, dict):
            raise ValueError('Artifact contracts must be objects')
        from .handoffs import _INPUT_FIELDS
        if set(contract) - (_INPUT_FIELDS | {'lint_profile'}):
            raise ValueError('Artifact contracts contain descriptive fields only, never execution grants')
        for key in ('name', 'kind', 'format', 'interaction', 'required_state', 'criteria'):
            text = contract.get(key)
            if not isinstance(text, str) or not text.strip() or text == 'unspecified':
                raise ValueError('Specify artifact name, kind, format, interaction, required state and criteria')
    (validate_input_contracts if inputs else validate_output_contracts)(value, paths)


def _executor(value, aliases):
    if not isinstance(value, dict) or not isinstance(value.get('mode'), str):
        raise ValueError('Select a registered script version or configured model alias')
    fields = {'mode', 'station_id', 'sha256'} if value['mode'] == 'station' else {'mode', 'model'}
    if set(value) != fields or any(not isinstance(v, str) for v in value.values()):
        raise ValueError('Executor fields must name only a pinned script or configured model alias')
    if value['mode'] == 'model' and value['model'] not in aliases:
        raise ValueError('Choose a configured model alias; this does not enable inference')
    return value


def _binding(room, key):
    """`needs` and `provides` map each name the purpose declares to one path the room declares."""
    value = room[key]
    if (not isinstance(value, dict)
            or any(not isinstance(name, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', name)
                   or not isinstance(path, str) for name, path in value.items())):
        raise ValueError(f"Room {room['room_id']}: {key} maps each name the purpose declares to one path")


def _room(value, evidence, aliases):
    if not isinstance(value, dict) or set(value) != ROOM_FIELDS:
        raise ValueError('A workflow room requires exact job, artifact, executor, dependency, purpose and evidence fields')
    rid = value['room_id']
    if not isinstance(rid, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', rid):
        raise ValueError('Use distinct stable room IDs without dots')
    if not isinstance(value['purpose_id'], str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', value['purpose_id']):
        raise ValueError(f'Room {rid}: name the confirmed purpose it carries')
    _binding(value, 'needs')
    _binding(value, 'provides')
    refs, deps = value['evidence_ids'], value['depends_on']
    if not isinstance(refs, list) or not 1 <= len(refs) <= 4 or any(not isinstance(r, str) or r not in evidence for r in refs) or len(set(refs)) != len(refs):
        raise ValueError('Each room must reference one to four distinct supplied evidence IDs')
    if not isinstance(deps, list) or len(deps) > 16 or any(not isinstance(d, str) for d in deps) or len(set(deps)) != len(deps):
        raise ValueError('Declare distinct prerequisite source room IDs')
    for key in ('label', 'purpose', 'instructions'):
        owner_text(value[key], limit={'label': 120, 'purpose': 1000, 'instructions': 32768}[key])
    for key in ('inputs', 'outputs'):
        paths = value[key]
        if not isinstance(paths, list) or any(not isinstance(p, str) for p in paths):
            raise ValueError('Declare input and output artifact paths')
        if key == 'inputs' and any(not p.startswith(('in/', 'out/')) for p in paths):
            raise ValueError('Inputs must be supplied in/ files or declared upstream out/ artifacts')
    checks = value['checks']
    if not isinstance(checks, list) or any(not isinstance(c, dict) or not isinstance(c.get('path'), str) or not isinstance(c.get('kind'), str) for c in checks):
        raise ValueError('Declare independent output checks with string path and kind')
    validate_checks(checks, value['outputs'], inputs=value['inputs'])
    _contracts(value['input_contracts'], value['inputs'], inputs=True)
    _contracts(value['output_contracts'], value['outputs'])
    room = adapt_room({}, **{k: value[k] for k in ('label', 'purpose', 'instructions', 'inputs', 'outputs',
        'checks', 'input_contracts', 'output_contracts', 'purpose_category')}, executor=_executor(value['executor'], aliases))
    room.update(room_id=rid, depends_on=deepcopy(deps), evidence_ids=deepcopy(refs),
                purpose_id=value['purpose_id'], needs=deepcopy(value['needs']), provides=deepcopy(value['provides']))
    blockers = room_readiness(room)['blockers']
    if blockers:
        raise ValueError(' '.join(blockers))
    return room


def _agreed(giver, taker, path):
    """A wire carries one type: the producer's output contract and the consumer's input contract must agree."""
    given, taken = giver['output_contracts'].get(path) or {}, taker['input_contracts'].get(path) or {}
    if ((given.get('kind'), str(given.get('format')).strip().casefold())
            != (taken.get('kind'), str(taken.get('format')).strip().casefold())):
        raise ValueError(f'A wired artifact must have the same kind and format at both ends: {path} is '
                         f'{given.get("kind")}/{given.get("format")} from {giver["room_id"]} and '
                         f'{taken.get("kind")}/{taken.get("format")} for {taker["room_id"]}')


def _bound(room, purpose):
    needs, provides = room['needs'], room['provides']
    return (sorted(needs) == sorted(n['name'] for n in purpose['needs'])
            and sorted(provides) == sorted(o['name'] for o in purpose['outputs'])
            and sorted(set(needs.values())) == sorted(room['inputs'])
            and sorted(provides.values()) == sorted(room['outputs']))


def _takes(room, need, giver):
    return giver['room_id'] in room['depends_on'] and giver['provides'][need['output']] == room['needs'][need['name']]


def bind_purposes(rooms, purposes, settings_output):
    """Exactly one room per confirmed purpose, its needs and outputs bound to the paths it declares."""
    confirmed = {p['id']: p for p in purposes}
    givers, seen = {}, set()
    for room in rooms:
        pid = room['purpose_id']
        if pid not in confirmed or pid in seen:
            raise ValueError(_ONE_ROOM + pid)
        seen.add(pid)
        givers[pid] = room
    if seen != set(confirmed):
        raise ValueError(_ONE_ROOM + 'missing ' + ', '.join(sorted(set(confirmed) - seen)))
    for pid, purpose in confirmed.items():
        room = givers[pid]
        if (room['purpose'], room['purpose_category']) != (purpose['statement'], purpose['category']):
            raise ValueError(f'{pid}: a room carries the statement and category of its confirmed purpose')
        if not _bound(room, purpose):
            raise ValueError(f'{pid}: bind each need and each output of the purpose to exactly one path the room declares')
        for need in purpose['needs']:
            if need['source'] == 'purpose' and not _takes(room, need, givers[need['purpose']]):
                raise ValueError(f"{pid}: need {need['name']} must take the output {need['output']} of the room "
                                 f"for {need['purpose']}")
            if need['source'] == 'setting' and room['needs'][need['name']] != settings_output:
                raise ValueError(f'{pid}: setting {need["name"]} must read the run settings file, {settings_output}')


def authored_rooms(values, evidence, aliases):
    if not isinstance(values, list) or not 1 <= len(values) <= 16:
        raise ValueError('Propose one to sixteen atomic rooms')
    clean = [_room(value, evidence, aliases) for value in values]
    rooms = {r['room_id']: r for r in clean}
    if len(rooms) != len(clean):
        raise ValueError('Workflow room IDs must be unique')
    graph = _source_prerequisites(rooms)
    sources = _artifact_sources(rooms, graph)
    for rid, room in rooms.items():
        ancestors = _ancestors(rid, graph)
        for path in room['inputs']:
            source = sources.get((rid, path))
            if path.startswith('out/') and (source is None or source not in ancestors):
                raise ValueError('Every upstream output input needs an unambiguous declared prerequisite producer')
            if path.startswith('in/') and source is not None:
                raise ValueError('Supplied input paths cannot be produced by another room')
            if source is not None:
                _agreed(rooms[source], room, path)
    return clean


def authored_board(module):
    """One reusable level, with explicit starter entries and native checked exports."""
    board = {'dungeon_id': 'module_' + module['module_id'][:20] + '_' + uuid4().hex[:12], 'label': module['name'],
             'module_id': module['module_id'], 'source_skill_id': module.get('library_id'),
             'source_skill_name': module['name'], 'source_author': module['source_author'],
             'source_sha256': module['source_sha256'], 'source_version': module['source_version'],
             'source_markdown': module['source_markdown'], 'rooms': [], 'levels': [],
             'qualification': 'WORKFLOW_UNTESTED', 'workflow_eligible': False,
             'module_design_packet_id': module['module_design_packet_id']}
    result = insert_module_level(board, module, label=module['name'])
    level = result['levels'][0]
    if not level['exit_ports']:
        raise ValueError('A workflow must export a finished artifact')
    for port in level['entry_ports']:
        if not port['path'].startswith('in/'):
            raise ValueError('Workflow entries require explicit supplied input paths under in/')
        port['binding'] = {'kind': 'starter', 'path': port['path']}
    if module.get('intake_fields'):
        result.update(intake_fields=deepcopy(module['intake_fields']), intake_output=module['intake_output'])
        from .request_parameters import validate_parameter_binding
        validate_parameter_binding(result)
    from .level_api import validate_level_bindings, input_slots
    from .level_compiler import LevelCompiler
    validate_level_bindings(result)
    # Structural compile only: blank input placeholders are never staged or executed.
    LevelCompiler(result, {path: '' for path in input_slots(result)}).prepare()
    return result
