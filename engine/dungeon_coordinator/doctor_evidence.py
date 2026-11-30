"""Deterministic diagnostic facts and the shared evidence gate for doctor producers."""
from __future__ import annotations

from .declarative_gates import validate_checks
from .handoffs import validate_output_contracts, incomplete_outputs

from .room_readiness import room_readiness


def collect_facts(board, rooms, *, scope, staged=None):
    facts = []
    staged = staged or {}
    by_id = {room['id']: room for room in board['rooms']}
    levels = {level['id']: level for level in board.get('levels', []) if isinstance(level, dict) and 'id' in level}
    for room in rooms:
        readiness = diagnostic_readiness(room)
        def add(code, message, field, issue=True):
            facts.append({
            'id': f'F{len(facts)+1:04d}', 'room_id': room['id'], 'code': code,
            'observed': message, 'source': f"board:{board['dungeon_id']}@{board.get('revision_id')}/rooms/{room['id']}/{field}",
            'issue': issue})
        add('EXECUTOR', readiness['capability'], 'station_id', False)
        for blocker in readiness['blockers']:
            code = 'MISSION_MISSING' if blocker.startswith('Define the work instructions;') else 'EXECUTION_UNBOUND'
            add(code, blocker, 'mission' if code == 'MISSION_MISSING' else 'executor')
        if not room.get('checks'):
            add('CHECKS_MISSING', 'No independent executable acceptance checks are configured.', 'checks')
        elif room.get('checks'):
            try:
                validate_checks(room['checks'], room.get('outputs') or [])
            except (ValueError, TypeError):
                add('CHECKS_INVALID', 'Acceptance checks do not cover every declared output with a valid independent condition.', 'checks')
        if (room.get('telemetry') or {}).get('status') in ('fail', 'warn'):
            add('RECORDED_FAILURE', 'Recorded telemetry indicates a failure or review hold; this is an outcome, not a root cause.', 'telemetry/status')
        if incomplete_outputs(room):
            add('DELIVERABLE_UNSPECIFIED', 'The output paths do not describe their contents and required completion state.', 'output_contracts')
        _handoff_facts(room, by_id, readiness['inputs'], staged, add, levels=levels)
    if scope != 'room' and not _exit_present(board, rooms, scope):
        facts.append({'id': f'F{len(facts)+1:04d}', 'room_id': None, 'code': 'EXIT_UNSPECIFIED',
                      'observed': 'This scope has no explicit final deliverable and independent exit checks.',
                      'source': f"board:{board['dungeon_id']}@{board.get('revision_id')}/exit_contract", 'issue': True})
    return facts


def _handoff_facts(room, by_id, inputs, staged, add, *, levels=None):
    connected = set()
    controls = room.get('dependency_only') or []
    for dep in room.get('depends_on', []):
        if not isinstance(dep, str):
            add('HANDOFF_UNDECLARED', 'A dependency has an invalid producer reference.', 'depends_on')
            continue
        source, separator, artifact = dep.partition('.')
        if not separator and dep in controls and source in by_id:
            continue
        if source not in by_id or artifact not in by_id[source].get('outputs', []):
            add('HANDOFF_UNDECLARED', f'Connection {dep} expects an undeclared producer output.', 'depends_on')
        else:
            connected.add(artifact)
    for path in inputs:
        if _entry_facts(room, path, by_id, levels or {}, staged, add):
            continue
        if path in connected:
            continue
        if path.startswith('out/'):
            add('INPUT_UNBOUND', f'{path} is not supplied by a declared upstream connection.', 'inputs')
        if path.startswith('in/') and path not in staged:
            add('INPUT_NOT_STAGED', f'No task artifact is staged for {path}.', 'inputs')


def _entry_facts(room, path, by_id, levels, staged, add):
    level_id = room.get('level_id')
    if not level_id:
        return False
    level = levels.get(level_id)
    if level is None or room['id'] not in level.get('room_ids', []):
        add('INPUT_UNBOUND', f'{path} belongs to an unknown or inconsistent level.', 'level_id')
        return True
    ports = [p for p in level.get('entry_ports', []) if isinstance(p, dict)
             and p.get('path') == path and room['id'] in (p.get('required_by') or [])]
    if not ports:
        return False
    if len(ports) != 1 or not ports[0].get('binding'):
        add('INPUT_UNBOUND', f'{path} has no single bound level entry source.', 'level_id/entry_ports')
        return True
    binding = ports[0]['binding']
    error = _binding_error(binding, level, by_id, levels)
    if error:
        add('INPUT_UNBOUND', f'{path} has an invalid level entry source: {error}', 'level_id/entry_ports')
    elif binding['kind'] == 'starter' and binding['path'] not in staged:
        add('INPUT_NOT_STAGED', f"No task artifact is staged for {binding['path']} (level input {path}).", 'inputs')
    return True


def _binding_error(binding, level, by_id, levels):
    from .level_api import validate_binding
    try:
        validate_binding(binding, level, by_id, levels)
        if binding['kind'] == 'room':
            source = by_id[binding['room_id']]
            owner_id = source.get('level_id')
            if owner_id and (owner_id not in levels or source['id'] not in levels[owner_id].get('room_ids', [])):
                return 'Producer level membership is inconsistent.'
    except (ValueError, TypeError, KeyError) as error:
        return str(error)
    return None


def _exit_present(board, rooms, scope):
    target = board
    if scope == 'level':
        ids = {r['id'] for r in rooms}
        levels = board.get('levels') if isinstance(board.get('levels'), list) else []
        target = next((level for level in levels if isinstance(level, dict) and isinstance(level.get('room_ids'), list) and set(level['room_ids']) == ids), {})
    exit_contract = target.get('exit_contract') or {}
    if not isinstance(exit_contract, dict) or not isinstance(exit_contract.get('outputs'), list) or not exit_contract['outputs']:
        return False
    try:
        validate_checks(exit_contract.get('checks'), exit_contract['outputs'])
        validate_output_contracts(exit_contract.get('output_contracts') or {}, exit_contract['outputs'])
    except (ValueError, TypeError):
        return False
    return set(exit_contract.get('output_contracts') or {}) == set(exit_contract['outputs'])


def interview_questions(facts, rooms, *, expected, symptom):
    questions = []
    if not expected:
        questions.append({'id': 'goal', 'text': 'What finished result should this scope produce?',
                          'recommendation': 'Name the deliverable and the observable evidence that makes it acceptable.', 'depends_on': []})
    if not symptom and not any(f['issue'] for f in facts):
        questions.append({'id': 'reproduction', 'text': 'Which action fails, and what happens instead?',
                          'recommendation': 'Give one reproducible input and the observed result.', 'depends_on': []})
    for room in rooms:
        codes = {f['code'] for f in facts if f['room_id'] == room['id']}
        prefix = room['id'] + ':'
        if 'MISSION_MISSING' in codes and 'EXECUTION_UNBOUND' not in codes:
            questions.append({'id': prefix+'action', 'text': f"What exact action should {room.get('label') or room['id']} perform?",
                              'recommendation': 'State the operation, supplied input and deliverable; keep the pass criterion separate.', 'depends_on': []})
        if 'CHECKS_MISSING' in codes:
            questions.append({'id': prefix+'acceptance', 'text': f"What independently observable result makes {room.get('label') or room['id']} pass?",
                              'recommendation': 'Use a task-derived value, schema or invariant. Do not use the model output as its own answer key.', 'depends_on': ['goal'] if not expected else []})
    return questions




def diagnostic_readiness(room):
    try:
        return room_readiness(room)
    except ValueError:
        return {'capability': 'Unknown or unavailable executor binding.', 'inputs': room.get('inputs') or ['in/task.txt'],
                'blockers': ['Executor binding cannot be resolved.']}
