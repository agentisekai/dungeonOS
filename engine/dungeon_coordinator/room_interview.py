"""Typed, deterministic room building inside existing DoctorWorkbench custody."""
from copy import deepcopy
import json
import re
import uuid
from pathlib import PurePosixPath

from dsh.contracts import validate_safe_rel_path
from .declarative_gates import validate_checks
from .doctor_evidence import collect_facts, diagnostic_readiness
from .handoffs import validate_input_contracts, validate_output_contracts, incomplete_outputs
from .room_blueprints import retain_input_guidance, validate_artifacts
from .room_readiness import GATE_STATIONS
from .skill_versions import fork_board
from .stations import get_station, list_stations, station_paths_compatible
from .room_categories import PURPOSE_CATEGORIES
from .module_parts import WORKFLOW_ROLES

_SPEC_FIELDS = {'name', 'kind', 'format', 'interaction', 'language', 'language_version', 'checker_version',
                'style', 'constraints', 'description', 'criteria', 'opens_with', 'interaction_details',
                'required_libraries', 'required_state', 'lint_profile'}
_EXTERNAL_TASK = re.compile(r'\b(browse|crawl|scrape|download|upload|internet|network|web search|search the web|run tests|execute code|send email|open browser)\b', re.IGNORECASE)
_NEGATED_CAPABILITY = re.compile(r'\b(?:do not|does not|must not|should not|never|without|avoid|no)\s+(?:[a-z]+\s+){0,2}$', re.IGNORECASE)
_FORMAT_EXTENSIONS = {'json': {'json'}, 'svg': {'svg'}, 'pdf': {'pdf'}, 'html': {'html', 'htm'},
                      'python': {'py'}, 'javascript': {'js', 'mjs', 'cjs'}, 'typescript': {'ts', 'tsx'},
                      'png': {'png'}, 'jpeg': {'jpg', 'jpeg'}, 'docx': {'docx'}, 'xlsx': {'xlsx'},
                      'markdown': {'md', 'markdown'}, 'md': {'md', 'markdown'},
                      'text': {'txt', 'md', 'markdown'}, 'txt': {'txt'}, 'csv': {'csv'}}


def _same(left, right):
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


def _text(value, limit=1400, optional=False):
    from .doctor_sessions import owner_text
    return owner_text(value, optional=optional, limit=limit)


def _object(value, keys):
    if not isinstance(value, dict) or set(value) - set(keys):
        raise ValueError('Answer contains unknown fields or is not an object')
    return value


def _inputs(value, question):
    value = _object(value, {'paths'})
    paths = value.get('paths')
    if not isinstance(paths, list) or not 1 <= len(paths) <= 16:
        raise ValueError('Declare 1–16 named input paths')
    for path in paths:
        _text(path, 500)
        validate_safe_rel_path(path)
        if not path.startswith(('in/', 'out/')):
            raise ValueError('Inputs must be declared under in/ or out/')
    if len({p.casefold() for p in paths}) != len(paths):
        raise ValueError('Input paths must be distinct')
    return {'paths': deepcopy(paths)}


def _action(value, question):
    value = _object(value, {'mission', 'label', 'name', 'description', 'purpose', 'purpose_category', 'workflow_role'})
    result = {'mission': _text(value.get('mission'))}
    names = {_text(value[key], 120) for key in ('label', 'name') if key in value}
    if len(names) > 1:
        raise ValueError('Room name and label must agree when both are supplied')
    if names:
        result['label'] = names.pop()
    if 'description' in value:
        result['description'] = _text(value['description'], 1000, optional=True)
    if 'purpose' in value:
        result['purpose'] = _text(value['purpose'], 1000)
    for field, choices in (('purpose_category', PURPOSE_CATEGORIES), ('workflow_role', WORKFLOW_ROLES)):
        if field in value:
            if value[field] not in choices:
                raise ValueError('Choose a canonical ' + field)
            result[field] = value[field]
    return result


def _outputs(value, question):
    rows = _object(value, {'outputs'}).get('outputs')
    paths = question['paths']
    if not isinstance(rows, list) or len(rows) != len(paths) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('Describe every original output in its original order')
    if [row.get('path') for row in rows] != paths:
        raise ValueError('Original output paths are fixed in this workshop; no implicit renaming or format conversion')
    result = []
    for row in rows:
        _object(row, _SPEC_FIELDS | {'path', 'original_path', 'path_editable'})
        fields = {k: deepcopy(v) for k, v in row.items() if k in _SPEC_FIELDS}
        fields['name'] = _text(fields.get('name'), 160)
        fields['format'] = _text(fields.get('format'), 32)
        if fields.get('interaction') not in ('static', 'interactive', 'editable'):
            raise ValueError('Choose static, interactive or editable output interaction')
        validate_output_contracts({row['path']: fields}, [row['path']])
        result.append({'path': row['path'], **fields})
    return {'outputs': result}


def _executor(value, question):
    value = _object(value, {'mode', 'station_id', 'sha256', 'implementation_gap'})
    mode = value.get('mode')
    if mode not in ('model', 'station', 'unsupported'):
        raise ValueError('Choose supplied-text model work, a registered script, or an implementation gap')
    gap = _text(value.get('implementation_gap', ''), 1000, optional=mode != 'unsupported')
    result = {'mode': mode, 'implementation_gap': gap}
    mandatory = question.get('mandatory_station_id')
    if mandatory and mode == 'model':
        raise ValueError('This room must retain its mandatory native evidence verifier')
    if mode == 'station':
        meta = get_station(value.get('station_id'))
        if value.get('sha256') != meta['sha256']:
            raise ValueError('Script version changed; select its pinned current version')
        if mandatory and meta['station_id'] != mandatory:
            raise ValueError('This room must retain its mandatory native evidence verifier')
        result.update(station_id=meta['station_id'], sha256=meta['sha256'])
    return result


def _gates(value, question):
    checks = _object(value, {'checks'}).get('checks')
    validate_checks(checks, question['paths'], inputs=question.get('input_paths'))
    if [check['path'] for check in checks] != question['paths']:
        raise ValueError('Specify one independent check for each missing output, in original order')
    return {'checks': deepcopy(checks)}


def _test_prompt(value, question):
    value = _object(value, {'prompt'})
    return {'prompt': _text(value.get('prompt'), 4096)}


_SOURCE_TYPES = {'officialdocs': 'Official documentation', 'primaryresearch': 'Primary research',
                 'supplieddocuments': 'Supplied documents', 'reputablecoverage': 'Reputable coverage', 'other': 'Other'}


def _research_context(value, question):
    value = _object(value, {'source_types', 'exclusions', 'timeframe', 'jurisdiction'})
    types = value.get('source_types')
    if not isinstance(types, list) or not 1 <= len(types) <= len(_SOURCE_TYPES):
        raise ValueError('Choose one or more source preferences')
    if any(not isinstance(v, str) or v not in _SOURCE_TYPES for v in types) or len(set(types)) != len(types):
        raise ValueError('Choose distinct supported source preferences')
    return {'source_types': list(types), 'exclusions': _text(value.get('exclusions', ''), 1000, optional=True),
            'timeframe': _text(value.get('timeframe', ''), 160, optional=True),
            'jurisdiction': _text(value.get('jurisdiction', ''), 160, optional=True)}


def _is_research(room, board=None):
    text = ' '.join(str(room.get(k) or '') for k in ('label', 'purpose', 'source_skill', 'source_path', 'skill'))
    text += ' ' + ' '.join(str((board or {}).get(k) or '') for k in ('label', 'source_skill_name', 'source_skill', 'source_path'))
    return 'research' in text.casefold()


def _question_fields(question):
    fields = {'action': [{'id': 'mission', 'type': 'text', 'required': True, 'max_bytes': 1400},
                         {'id': 'label', 'label': 'Room name', 'type': 'text', 'required': False, 'max_bytes': 120},
                         {'id': 'description', 'label': 'Description', 'type': 'text', 'required': False, 'max_bytes': 1000},
                         {'id': 'purpose', 'type': 'text', 'required': False, 'max_bytes': 1000},
                         {'id': 'purpose_category', 'type': 'select', 'required': False, 'options': list(PURPOSE_CATEGORIES)},
                         {'id': 'workflow_role', 'type': 'select', 'required': False, 'options': list(WORKFLOW_ROLES)}],
              'inputs': [{'id': 'paths', 'type': 'text_list', 'required': True, 'max_items': 16}],
              'outputs': [{'id': 'outputs', 'type': 'output_specs', 'required': True}],
              'executor': [{'id': 'mode', 'type': 'select', 'required': True,
                            'options': list(dict.fromkeys(o['mode'] for o in question.get('options', []) if 'mode' in o))} ,
                           {'id': 'station_id', 'type': 'select', 'required': False},
                           {'id': 'implementation_gap', 'type': 'text', 'required': False, 'max_bytes': 1000}],
              'gates': [{'id': 'checks', 'type': 'independent_checks', 'required': True}],
              'test_prompt': [{'id': 'prompt', 'type': 'text', 'required': True, 'max_bytes': 4096}],
              'research_context': [{'id': 'source_types', 'type': 'multi_select', 'required': True, 'options': list(_SOURCE_TYPES)},
                                   {'id': 'exclusions', 'type': 'text', 'required': False, 'max_bytes': 1000},
                                   {'id': 'timeframe', 'type': 'text', 'required': False, 'max_bytes': 160},
                                   {'id': 'jurisdiction', 'type': 'text', 'required': False, 'max_bytes': 160}]}
    return fields[question['type']]


_VALIDATORS = {'action': _action, 'inputs': _inputs, 'outputs': _outputs,
               'executor': _executor, 'gates': _gates, 'test_prompt': _test_prompt, 'research_context': _research_context}


def _executor_options(room):
    mandatory = room.get('gate_station_id') or (room.get('station_id') if room.get('station_id') in GATE_STATIONS else None)
    options = [] if mandatory else [{'mode': 'model', 'label': 'Write/analyze supplied text with local model'}]
    for station in list_stations():
        if mandatory and station['station_id'] != mandatory:
            continue
        options.append({'mode': 'station', **station, 'outputs': [station['default_output']],
                        'compatible': station_paths_compatible(station['station_id'], room.get('inputs'), room.get('outputs'))})
    options.append({'mode': 'unsupported', 'label': 'Needs web/tools/tests/binary/human interaction'})
    return mandatory, options


def questions_for(room, board=None):
    validate_input_contracts(room.get('input_contracts', {}), room.get('inputs') or [])
    research = _is_research(room, board)
    mandatory, options = _executor_options(room)
    outputs = room.get('outputs') or []
    specs = [{'path': path, 'original_path': path, 'path_editable': False,
              **{k: deepcopy(v) for k, v in (room.get('output_contracts') or {}).get(path, {}).items() if k in _SPEC_FIELDS}}
             for path in outputs]
    missing = [path for path in outputs if not any(c.get('path') == path for c in room.get('checks') or [])]
    questions = [
        {'id': 'action', 'type': 'action', 'text': 'What should this room actually do?',
         'explanation': 'Write your concrete task. A source procedure is retained as reference, not enabled as a tool.',
         'seed': {'mission': room.get('mission') or room.get('instructions') or '',
                  'label': room.get('label') or room['id'], 'description': room.get('description') or '',
                  **{key: room[key] for key in ('purpose', 'purpose_category', 'workflow_role') if room.get(key)}}},
        {'id': 'inputs', 'type': 'inputs', 'text': 'Which named inputs must this room receive?',
         'explanation': 'Preserve upstream connections. Naming an artifact does not stage its contents.',
         'seed': {'paths': deepcopy(room.get('inputs') or []),
                  'input_contracts': deepcopy(room.get('input_contracts', {}))}},
        {'id': 'outputs', 'type': 'outputs', 'text': 'What should each declared output be?', 'paths': outputs,
         'explanation': 'Name its human purpose, format and interaction. Existing output paths and gates stay fixed.',
         'seed': {'outputs': specs}},
        {'id': 'executor', 'type': 'executor', 'text': 'Which supported operation can perform this task?',
         'explanation': 'A local model writes supplied text only. Native scripts must accept the declared input/output paths; other capabilities remain gaps.',
         'mandatory_station_id': mandatory, 'options': options, 'seed': {}},
    ]
    if research:
        questions.insert(1, {'id': 'research_context', 'type': 'research_context',
            'text': 'Which source preferences should this research task follow?',
            'explanation': 'These are request preferences, not evidence that retrieval or web access is available.',
            'options': [{'value': key, 'label': label} for key, label in _SOURCE_TYPES.items()],
            'seed': deepcopy(room.get('research_context') or (board or {}).get('research_context') or {'source_types': [], 'exclusions': '', 'timeframe': '', 'jurisdiction': ''})})
    if missing:
        questions.append({'id': 'gates', 'type': 'gates', 'text': 'What independent check makes each unguarded output acceptable?',
                          'explanation': 'Provide a task-derived condition and independent expected value. No existing check is replaced.',
                          'paths': missing, 'input_paths': deepcopy(room.get('inputs') or []),
                          'seed': {'checks': [{'path': path, 'kind': '', 'expected': ''} for path in missing]}})
    questions.append({'id': 'test_prompt', 'type': 'test_prompt', 'text': 'What real representative input should the next room test use?',
                      'explanation': 'This records your test prompt. It does not run a test or manufacture a passing fixture.', 'seed': {'prompt': ''}})
    return _decorate_questions(questions, research)


def _decorate_questions(questions, research):
    components = {'action': 'purpose', 'inputs': 'inputs', 'outputs': 'output', 'research_context': 'sources',
                  'executor': 'executor', 'gates': 'gates', 'test_prompt': 'test'}
    for index, question in enumerate(questions):
        question['depends_on'] = [questions[index - 1]['id']] if index else []
        if question['id'] == 'research_context':
            question['depends_on'] = []
        if question['id'] == 'inputs' and research:
            question['depends_on'] = ['action', 'research_context']
        question['ui_component'] = components[question['type']]
        question['fields'] = _question_fields(question)
    return questions


def start(workbench, room_id, *, board=None):
    from .doctor_sessions import digest, source_stamp
    board = workbench.service.dungeon_map.load() if board is None else board
    room, = workbench._select(board, 'room', [room_id])
    snapshot = {'board_id': board['dungeon_id'], 'board_revision_id': board.get('revision_id'), 'scope': 'room',
                'scope_note': 'Guided room building; no behavior qualification', 'original_room': deepcopy(room),
                'rooms': [{'id': room['id'], 'label': room.get('label') or room['id']}],
                'facts': collect_facts(board, [room], scope='room')}
    key = digest(snapshot)
    target = workbench.root / 'snapshots' / (key + '.json')
    if not target.exists():
        target.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2))
    record = {'session_id': 'doc_' + uuid.uuid4().hex[:12], 'mode': 'room_build', 'scope': 'room', 'room_id': room_id,
              'revision': 1, 'board_id': board['dungeon_id'], 'board_revision_id': board.get('revision_id'),
              'source_stamp': source_stamp(board), 'snapshot_id': key, 'expected': '', 'symptom': '',
              'questions': questions_for(room, board), 'answers': [], 'runs': [], 'repair_forks': [],
              'invalidated_answers': [], 'invalidated_runs': [], 'status': 'UNTESTED_ROOM_BUILD'}
    inherited_context = room.get('research_context') or board.get('research_context')
    if _is_research(room, board) and inherited_context:
        inherited = _research_context(inherited_context, {})
        record['answers'].append({'question_id': 'research_context', 'value': inherited,
                                  'source': 'inherited_request_preferences_unverified', 'revision': 1})
    workbench._write(record)
    return workbench.get(record['session_id'])


def _record(workbench, session_id):
    record = workbench._read(session_id)
    if record.get('mode') != 'room_build':
        raise ValueError('This session is not a typed room workshop')
    board = workbench.current(record)
    if board.get('revision_id') != record.get('board_revision_id'):
        raise ValueError('Source board revision changed; start a new workshop')
    return record, board


def revise(workbench, session_id, question_id, value):
    record, _board = _record(workbench, session_id)
    questions = {q['id']: q for q in record['questions']}
    question = questions.get(question_id)
    if question is None or not set(question['depends_on']) <= {a['question_id'] for a in record['answers']}:
        raise ValueError('Answer the next ready workshop question or revise an earlier answer')
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
    _text(raw, 20000)
    answer = _VALIDATORS[question['type']](value, question)
    invalidated = {question_id}
    for next_question in record['questions']:
        if set(next_question['depends_on']) & invalidated:
            invalidated.add(next_question['id'])
    old = [a for a in record['answers'] if a['question_id'] in invalidated]
    record['invalidated_answers'].append({'revision': record['revision'], 'answers': old})
    record['answers'] = [a for a in record['answers'] if a['question_id'] not in invalidated]
    record['invalidated_runs'].extend(deepcopy(record['runs']))
    record['runs'] = []
    record['answers'].append({'question_id': question_id, 'value': answer, 'source': 'owner_statement_unverified', 'revision': record['revision']})
    if question_id == 'inputs':
        current = deepcopy(workbench.snapshot(record)['original_room'])
        current['inputs'] = deepcopy(answer['paths'])
        mandatory, options = _executor_options(current)
        questions['executor'].update(mandatory_station_id=mandatory, options=options)
        if 'gates' in questions:
            questions['gates']['input_paths'] = deepcopy(answer['paths'])
    record['revision'] += 1
    workbench._write(record)
    return workbench.get(session_id)


def _external_mention(mission):
    for match in _EXTERNAL_TASK.finditer(mission):
        preceding = re.split(r'[.;,:!?]', mission[max(0, match.start() - 100):match.start()])[-1]
        if not _NEGATED_CAPABILITY.search(preceding):
            return True
    return False


def _model_implementation(candidate, original, mission, gaps):
    candidate.update(mode='model', mission=mission, instructions=mission)
    for key in ('station_id', 'implementation_sha256', 'executor', 'model_instructions'):
        candidate.pop(key, None)
    if _external_mention(mission):
        gaps.append('The task mentions web/tools/tests or external interaction; clarify its supplied-text scope or bind an actual adapter. This keyword signal does not establish a skill failure.')
    source_draft = original.get('source_line_start') or original.get('required_adapter')
    rewritten = mission.strip() not in {str(original.get('mission') or '').strip(), str(original.get('instructions') or '').strip()}
    if source_draft and not rewritten and not original.get('adapted'):
        gaps.append('Rewrite the imported procedure as your concrete supplied-text task, or select its actual execution adapter.')
    candidate['adapted'] = bool((rewritten or original.get('adapted')) and not gaps)


def _station_implementation(candidate, original, answer, gaps):
    meta = get_station(answer['station_id'])
    if meta['sha256'] != answer['sha256']:
        raise ValueError('Selected native script changed; revise the executor answer')
    if not station_paths_compatible(meta['station_id'], candidate.get('inputs'), candidate.get('outputs')):
        gaps.append('Selected native script does not match the complete original output and declared input ABI; an explicit adapter is required.')
    candidate.update(mode='station', station_id=meta['station_id'], implementation_sha256=meta['sha256'],
                     mission=meta['description'], instructions=meta['description'], adapted=not gaps)


def _implementation(candidate, original, answers, gaps):
    answer = answers.get('executor')
    if not answer:
        gaps.append('Choose a supported executor or record the missing capability.')
        return
    if answer.get('implementation_gap'):
        gaps.append(answer['implementation_gap'])
    handlers = {'model': lambda: _model_implementation(candidate, original, answers['action']['mission'], gaps),
                'station': lambda: _station_implementation(candidate, original, answer, gaps),
                'unsupported': lambda: gaps.append('Required capability is not bound; no tools, network or application access is granted.')}
    handlers[answer['mode']]()


def _format_gaps(candidate):
    gaps = []
    for path, contract in (candidate.get('output_contracts') or {}).items():
        required = _FORMAT_EXTENSIONS.get(str(contract.get('format') or '').casefold())
        extension = PurePosixPath(path).suffix.lstrip('.').casefold()
        if required and extension not in required:
            gaps.append('Declared format conflicts with fixed output path ' + path + '; no format conversion or rename is performed.')
    return gaps


def _translated(ports):
    return [{**deepcopy(check), 'path': port['export_path']} for port in ports for check in port.get('checks') or []]


def _refresh_boundaries(board, original, candidate, gaps):
    for level in board.get('levels') or []:
        ports = level.get('exit_ports') or []
        prior = deepcopy(ports)
        for port in ports:
            if port['room_id'] != original['id']:
                continue
            old = [c for c in original.get('checks') or [] if c['path'] == port['path']]
            if not _same(old, port.get('checks') or []):
                gaps.append('Existing level exit metadata differs from its source checks; review the boundary explicitly.')
                continue
            port['checks'] = [deepcopy(c) for c in candidate.get('checks') or [] if c['path'] == port['path']]
            port['check'] = deepcopy(port['checks'][0]) if port['checks'] else None
            contract = deepcopy((candidate.get('output_contracts') or {}).get(port['path']))
            port['output_contract'] = contract
            if contract is not None:
                exported = deepcopy(contract)
                if 'path' in exported:
                    exported['path'] = port['export_path']
                level['exit_contract'].setdefault('output_contracts', {})[port['export_path']] = exported
        if not _same(prior, ports):
            existing = level['exit_contract'].get('checks') or []
            if _same(existing, _translated(prior)):
                level['exit_contract']['checks'] = _translated(ports)
            else:
                gaps.append('Existing boundary acceptance differs from source checks; no original exit check is replaced.')


def _candidate(workbench, record, board):
    original = workbench.snapshot(record)['original_room']
    candidate = deepcopy(original)
    answers = {a['question_id']: a['value'] for a in record['answers']}
    if 'action' in answers:
        candidate.update(mission=answers['action']['mission'], instructions=answers['action']['mission'])
        for field in ('label', 'description', 'purpose', 'purpose_category', 'workflow_role'):
            if field in answers['action']:
                candidate[field] = answers['action'][field]
    if 'inputs' in answers:
        candidate['inputs'] = deepcopy(answers['inputs']['paths'])
        retain_input_guidance(candidate)
    for row in answers.get('outputs', {}).get('outputs', []):
        candidate.setdefault('output_contracts', {}).setdefault(row['path'], {}).update({k: deepcopy(v) for k, v in row.items() if k in _SPEC_FIELDS})
    candidate['checks'] = deepcopy(original.get('checks') or []) + deepcopy(answers.get('gates', {}).get('checks', []))
    gaps = _format_gaps(candidate)
    if 'action' in answers:
        _implementation(candidate, original, answers, gaps)
    else:
        gaps.append('Specify your actual room task before choosing implementation.')
    context = answers.get('research_context') or original.get('research_context')
    if context:
        candidate['research_context'] = deepcopy(context)
        candidate['instructions'] = str(candidate.get('instructions') or candidate.get('mission') or '') + '\nREQUEST PREFERENCES (not tool grants): ' + json.dumps(context, ensure_ascii=False)
    candidate['workshop_session_id'] = record['session_id']
    changed = deepcopy(board)
    if context:
        changed['research_context'] = deepcopy(context)
    changed['rooms'] = [candidate if r['id'] == original['id'] else r for r in changed['rooms']]
    _refresh_boundaries(changed, original, candidate, gaps)
    if gaps:
        candidate.update(implementation_state='UNBOUND', adapted=False,
                         required_adapter=original.get('required_adapter') or '; '.join(gaps)[:1000])
    else:
        candidate['implementation_state'] = 'BOUND'
    candidate.update(qualification='FORK_UNTESTED', workflow_eligible=False)
    candidate['origin_room'] = deepcopy(original.get('origin_room') or original)
    candidate.pop('telemetry', None)
    return candidate, changed, list(dict.fromkeys(gaps)), answers


def _connection_blockers(candidate, board):
    inputs = candidate.get('inputs') or []
    artifacts = [dep.partition('.')[2] for dep in candidate.get('depends_on') or [] if isinstance(dep, str) and '.' in dep]
    errors = ['Existing artifact connection still requires input ' + path + '; restore that input or explicitly review the connection. No edge is silently removed.'
              for path in artifacts if path not in inputs]
    level = next((item for item in board.get('levels') or [] if item['id'] == candidate.get('level_id')), {})
    bound = {p['path'] for p in level.get('entry_ports') or []
             if candidate['id'] in p.get('required_by', []) and p.get('binding')}
    for path in inputs:
        if path.startswith('out/') and path not in artifacts and path not in bound:
            errors.append('Input ' + path + ' has no declared producer connection or bound level entry; specify its source before testing.')
        if artifacts.count(path) > 1:
            errors.append('Input ' + path + ' has ambiguous producer connections; choose its explicit source before testing.')
    return errors


def _structural_blockers(candidate, board):
    connections = _connection_blockers(candidate, board)
    if connections:
        return connections
    try:
        validate_artifacts(candidate.get('inputs'), candidate.get('outputs'), candidate.get('checks'))
        validate_output_contracts(candidate.get('output_contracts') or {}, candidate['outputs'])
        from .level_modules import validate_level_board
        validate_level_board(board)
        if board.get('levels'):
            from .level_api import validate_level_bindings
            validate_level_bindings(board)
    except (ValueError, TypeError, KeyError) as error:
        return [str(error)]
    return []


def _test_readiness(board, room_id):
    from .board_readiness import summarize_readiness
    from .room_tester import test_scope
    try:
        scoped = test_scope(board, [room_id])
        return summarize_readiness(scoped)
    except (ValueError, KeyError, TypeError) as error:
        return {'state': 'NEEDS_CONFIGURATION', 'issues': [{'room_id': room_id, 'blockers': [str(error)]}],
                'note': 'Actual selected-room inputs, admission and execution remain unverified.'}


def _preview(workbench, record, board):
    original = workbench.snapshot(record)['original_room']
    candidate, changed, gaps, answers = _candidate(workbench, record, board)
    remaining = [q['id'] for q in record['questions'] if q['id'] not in answers]
    structural = _structural_blockers(candidate, changed)
    readiness = diagnostic_readiness(candidate)
    test_readiness = _test_readiness(changed, candidate['id'])
    scope_blockers = [str(issue.get('label') or issue.get('room_id') or issue.get('level_id') or 'Test scope') + ': ' + blocker
                      for issue in test_readiness['issues'] for blocker in issue['blockers']]
    blockers = structural + list(readiness['blockers']) + scope_blockers
    if incomplete_outputs(candidate):
        blockers.append('Some output purpose, completion state or acceptance criteria remain unspecified.')
    if not candidate.get('checks'):
        blockers.append('No independent output acceptance checks are configured.')
    changes = [{'field': key, 'before': deepcopy(original.get(key)), 'after': deepcopy(candidate.get(key))}
               for key in sorted(set(original) | set(candidate)) if not _same(original.get(key), candidate.get(key))]
    level_changes = [{'field': 'levels', 'before': deepcopy(board.get('levels')), 'after': deepcopy(changed.get('levels'))}] if not _same(board.get('levels'), changed.get('levels')) else []
    result = {'session_id': record['session_id'], 'revision': record['revision'], 'candidate': deepcopy(candidate),
              'changes': changes, 'board_changes': [{'field': 'rooms/' + original['id'], 'changes': changes}] + level_changes,
              'blockers': list(dict.fromkeys(blockers)), 'implementation_gaps': gaps, 'readiness': readiness, 'test_readiness': test_readiness,
              'complete': not remaining, 'remaining_questions': remaining,
              'can_apply': not remaining and not structural, 'ready_for_test': not remaining and not blockers and not gaps,
              'test_prompt': answers.get('test_prompt', {}).get('prompt', ''),
              'qualification': 'FORK_UNTESTED', 'verified': False,
              'limitations': ['Output paths are fixed in this workshop; explicit graph-aware renaming is not implemented.']}
    if record.get('module_build_context') and not structural:
        from .workshop_test_inputs import binding_slots
        result['test_input_slots'] = binding_slots(changed, candidate['id'])
    return result, changed


def preview(workbench, session_id):
    record, board = _record(workbench, session_id)
    result, _changed = _preview(workbench, record, board)
    return result


def apply(workbench, session_id):
    record, board = _record(workbench, session_id)
    existing = record.get('applied') or {}
    if existing.get('session_revision') == record['revision']:
        saved = workbench.service.dungeon_map.read_board(existing['board_id'])
        active = workbench.service.dungeon_map.load()
        if saved.get('revision_id') != existing['revision_id'] or (active['dungeon_id'], active.get('revision_id')) != (saved['dungeon_id'], saved.get('revision_id')):
            raise ValueError('The applied candidate changed or is no longer active; open its pinned revision or start a new workshop')
        return {'board': saved, 'room_id': record['room_id'], 'session_id': session_id,
                'test_prompt': existing['test_prompt'], 'implementation_gaps': existing['implementation_gaps'],
                'can_apply': True, 'ready_for_test': existing['ready_for_test'], 'qualification': 'FORK_UNTESTED'}
    active = workbench.service.dungeon_map.load()
    if (active['dungeon_id'], active.get('revision_id')) != (board['dungeon_id'], board.get('revision_id')):
        raise ValueError('Open the pinned source board revision before creating its candidate fork')
    result, changed = _preview(workbench, record, board)
    if not result['can_apply']:
        raise ValueError('Complete the room questions and resolve structural contract or connection errors before creating a candidate')
    fork = fork_board(workbench.service.root, board, str(board.get('label') or 'Dungeon') + ' workshop')
    fork.update(rooms=changed['rooms'], qualification='FORK_UNTESTED', workflow_eligible=False, doctor_session_id=session_id)
    if 'levels' in changed:
        fork['levels'] = changed['levels']
    if 'research_context' in changed:
        fork['research_context'] = changed['research_context']
    for room in fork['rooms']:
        room.pop('telemetry', None)
    saved = workbench.service.dungeon_map.save(fork)
    record['applied'] = {'board_id': saved['dungeon_id'], 'room_id': record['room_id'], 'revision_id': saved['revision_id'],
                         'session_revision': record['revision'], 'status': 'FORK_UNTESTED',
                         'test_prompt': result['test_prompt'], 'implementation_gaps': result['implementation_gaps'],
                         'can_apply': True, 'ready_for_test': result['ready_for_test']}
    workbench._write(record)
    return {'board': saved, 'room_id': record['room_id'], 'session_id': session_id,
            'test_prompt': result['test_prompt'], 'implementation_gaps': result['implementation_gaps'],
            'can_apply': True, 'ready_for_test': result['ready_for_test'], 'qualification': 'FORK_UNTESTED'}
