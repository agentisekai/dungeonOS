"""Contracts for repurposed rooms; origin and adaptation are separate records."""
from __future__ import annotations

from copy import deepcopy

from dsh.contracts import validate_safe_rel_path
from .library import require_project_source
from .declarative_gates import validate_checks
from .handoffs import validate_input_contracts, validate_output_contracts
from .stations import get_station
from .room_categories import room_purpose, validate_purpose


def slot_output_path(slot):
    if slot.startswith('out/'):
        return slot
    if slot.endswith('/'):
        return 'out/' + slot.rstrip('/') + '-manifest.json'
    return 'out/' + slot


def apply_executor(room, executor, *, previous=None):
    if not isinstance(executor, dict) or executor.get('mode') not in ('model', 'station'):
        raise ValueError('Executor must be model or a registered script')
    if executor['mode'] == 'model' and 'model' in executor:
        alias = executor['model']
        if not isinstance(alias, str) or not alias.strip() or len(alias) > 160:
            raise ValueError('Select a nonempty configured model alias under 161 characters')
        room['model'] = alias
    room.pop('executor', None)
    room['mode'] = executor['mode']
    if executor['mode'] == 'model':
        room.pop('station_id', None)
        room.pop('implementation_sha256', None)
    else:
        meta = get_station(executor.get('station_id'))
        if executor.get('sha256') != meta['sha256']:
            raise ValueError('Selected script version changed; reload its current version')
        if previous and not previous.get('station_id'):
            room['model_instructions'] = room.get('model_instructions', previous.get('mission') or previous.get('instructions') or '')
        room.update(station_id=meta['station_id'], implementation_sha256=meta['sha256'],
                    mission=meta['description'], instructions=meta['description'])
    return room


def adapt_room(original, *, label, purpose, instructions, inputs, outputs, checks, output_contracts=None, input_contracts=None, executor=None, purpose_category=None, purpose_category_origin=None, data_classification='local-only'):
    from .data_policy import classification
    for key, value, limit in (('label', label, 120), ('purpose', purpose, 1000), ('instructions', instructions, 32768)):
        if not isinstance(value, str) or not value.strip() or len(value.encode()) > limit:
            raise ValueError(f'{key} must be nonempty text under {limit} bytes')
    validate_artifacts(inputs, outputs, checks)
    contracts = output_contracts if output_contracts is not None else {k: v for k, v in (original.get('output_contracts') or {}).items() if k in outputs}
    validate_output_contracts(contracts, outputs)
    adapted = deepcopy(original)
    adapted.update({'label': label.strip(), 'purpose': purpose.strip(), 'instructions': instructions.strip(),
                    'mission': instructions.strip(), 'description': purpose.strip(), 'inputs': inputs, 'outputs': outputs, 'checks': checks,
                    'output_contracts': contracts, 'depends_on': [], 'adapted': True, 'qualification': 'FORK_UNTESTED',
                    'data_classification': classification({'data_classification': data_classification})})
    retain_input_guidance(adapted)
    if input_contracts is not None:
        adapted['input_contracts'] = deepcopy(input_contracts)
    validate_input_contracts(adapted.get('input_contracts', {}), inputs)
    if purpose_category is not None:
        adapted.update(purpose_category=validate_purpose(purpose_category), purpose_category_origin='operator')
    adapted['origin_room'] = deepcopy(original.get('origin_room') or original)
    # This is a new room with a new purpose; the original board retains its mandatory verifier.
    adapted.pop('gate_station_id', None)
    adapted.pop('implementation_state', None)
    adapted.pop('telemetry', None)
    adapted.pop('station_id', None)
    adapted.pop('library_id', None)
    adapted['mode'] = 'model'
    if executor is not None:
        apply_executor(adapted, executor, previous=original)
    return adapted


def retain_input_guidance(room):
    """Discard guidance for removed paths, without inferring contracts for new paths."""
    if 'input_contracts' in room:
        room['input_contracts'] = {path: deepcopy(contract) for path, contract in room['input_contracts'].items()
                                   if path in room.get('inputs', [])}


def validate_artifacts(inputs, outputs, checks):
    for label, paths, maximum in (('inputs', inputs, 16), ('outputs', outputs, 4)):
        if not isinstance(paths, list) or not 1 <= len(paths) <= maximum:
            raise ValueError(f'{label} must contain 1–{maximum} artifact paths')
        if len({p.casefold() for p in paths if isinstance(p, str)}) != len(paths):
            raise ValueError(f'{label} must contain distinct string paths')
        for path in paths:
            validate_safe_rel_path(path)
            if label == 'outputs' and not path.startswith('out/'):
                raise ValueError('Room outputs must be under out/')
    if not isinstance(checks, list):
        raise ValueError('Room checks must be a list')
    if checks:
        validate_checks(checks, outputs, inputs=inputs)


def module_board(module, *, room_id=None):
    require_project_source(module)
    if module.get('workflow_schema') == 'authored-workflow-v1' and room_id is None:
        from .workflow_blueprints import authored_board
        return authored_board(module)
    steps = module['rooms']
    if room_id:
        steps = [r for r in steps if r['room_id'] == room_id]
    if not steps:
        raise ValueError('Unknown room in module')
    rooms = []
    for index, step in enumerate(steps, 1):
        rid = f"M{module['module_id'][:10]}_{index:02d}"
        prior = rooms[-1] if rooms else None
        # A single-room import detaches prerequisites, not its declared data ABI.
        inputs = deepcopy(step.get('inputs') or ['in/task.txt'])
        rooms.append({**deepcopy(step), **room_purpose(step), 'id': rid, 'module_room_id': step['room_id'],
                      'module_id': module['module_id'], 'skill': module['name'], 'data_classification': 'local-only',
                      'source_skill': module['name'], 'source_author': module['source_author'],
                      'source_path': module['source'], 'source_sha256': module['source_sha256'],
                      'source_line_start': step.get('source_line_start'), 'source_line_end': step.get('source_line_end'),
                      'inputs': inputs, 'mission': step.get('instructions') or step.get('mission'), 'model_tier': 'system_1_local', 'sandbox': 'ro',
                      'depends_on': [f"{prior['id']}.{prior['outputs'][0]}"] if prior else [],
                      'exit_gate': step.get('exit_gate') or 'Independent acceptance checks required',
                      'ui': {'x': 40, 'y': 40}, 'telemetry': {'status': 'idle'}})
    if module.get('module_type') == 'dungeon':
        producers = {output: r['id'] for r in rooms for output in r['outputs']}
        for room in rooms:
            room['depends_on'] = [f"{producers[p]}.{p}" for p in room['inputs']
                                  if p in producers and producers[p] != room['id']]
    return {'dungeon_id': f"module_{module['module_id'][:20]}" + (f"_{room_id}" if room_id else ''),
            'label': module.get('fork_label') or module['name'], 'module_id': module['module_id'],
            'source_skill_id': module['library_id'], 'source_skill_name': module['name'],
            'source_author': module['source_author'], 'source_sha256': module['source_sha256'],
            'source_markdown': module['source_markdown'], 'source_version': module['source_version'],
            'qualification': module['qualification'], 'workflow_eligible': False, 'rooms': rooms}
