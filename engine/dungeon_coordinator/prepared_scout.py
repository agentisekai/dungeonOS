"""Request-bound Scout input custody; exploration never grants normal-use qualification."""
from copy import deepcopy
import hashlib
import json
import re
import uuid

from .declarative_gates import validate_checks
from .level_api import input_slots
from .level_modules import validate_level_board
from .room_qualification import capture_room_versions
from .room_readiness import room_readiness

_ISSUER = object()
_RUN_ID = re.compile(r'pf_[a-f0-9]{12}')


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _same(left, right):
    return _digest(left) == _digest(right)


def _ready_record(service, request_id):
    record = service.requests.get(request_id)
    if record.get('mode') == 'test' and record.get('missing_inputs'):
        raise ValueError('Supply actual Scout inputs before exploration: ' + ', '.join(record['missing_inputs']))
    if record.get('mode') != 'test' or record.get('state') != 'PREPARED' or record.get('blockers') or record.get('job_id'):
        raise ValueError('Scout needs an unblocked PREPARED Test request; prepare its actual inputs first')
    service.requests._validate_prompt(record.get('prompt'))
    if len(record['prompt'].encode()) > 1400:
        raise ValueError('Scout goals are limited to 1400 bytes; prepare a shorter explicit goal without truncation')
    return record


def _source_board(service, record):
    from .request_intake import _test_board
    full = service.dungeon_map.load()
    if (full['dungeon_id'], full.get('revision_id')) != (record.get('board_id'), record.get('board_revision_id')):
        raise ValueError('The prepared Scout source board revision changed; prepare again')
    board = deepcopy(_test_board(full, record.get('test_room_ids'), 'test'))
    if board.get('levels') or any(room.get('level_id') or room.get('scope_io') is not None for room in board['rooms']):
        raise ValueError('Prepared Scout does not yet support level boundaries or scoped artifact aliases; use the canonical room Test runner')
    validate_level_board(board)
    for room in board['rooms']:
        blockers = room_readiness(room)['blockers']
        if blockers:
            raise ValueError('; '.join(blockers))
        validate_checks(room.get('checks') or [], room.get('outputs') or [], inputs=room.get('inputs') or ['in/task.txt'])
    versions = capture_room_versions(service, board)
    if any(info['runtime_identity'] is None for info in versions.values()):
        raise ValueError('Prepared Scout requires a resolved actual runtime identity for every source room')
    if not _same({rid: info['version_id'] for rid, info in versions.items()}, record.get('room_versions')):
        raise ValueError('Prepared Scout room behavior or actual runtime changed; prepare again')
    if not _same({rid: info['runtime_identity'] for rid, info in versions.items()}, record.get('room_runtime_identities')):
        raise ValueError('Prepared Scout executor identity differs from the captured request')
    return full, board


def _rebuild_inputs(service, record, full, board):
    intake = service.requests
    attachments = intake._reuse_attachments(record['request_id'], [])
    bindings = intake._attachment_bindings(full, board, attachments, record.get('attachment_bindings'),
        record, record['board_id'], record['board_revision_id'])
    prepared = intake._prepare_attachments(attachments, board, bindings)
    starter, documents, files, blockers = intake._input_documents(prepared, record['prompt'].strip(), bindings)
    from .request_parameters import stage_parameters
    parameters = stage_parameters(board, (record.get('input_parameters') or {}).get('owner_values'), starter, documents)
    if not _same(record.get('input_parameters'), parameters):
        raise ValueError('Prepared Scout parameter inputs no longer match their retained values')
    starter = intake._validate_sources(starter)
    if blockers or record.get('symbol_table'):
        raise ValueError('Prepared Scout inputs still require attachment, privacy or rehydration adapters')
    documents = intake._tokenize_documents(starter, documents)
    for field, rebuilt in (('starter_files', starter), ('attachments', files), ('requirement_documents', documents)):
        if not _same(record.get(field), rebuilt):
            raise ValueError('Prepared Scout ' + field + ' no longer matches its retained source inputs')
    from .research_inputs import planned_research_inputs
    planned = record.get('research_inputs', {})
    if 'research_inputs' in record and not _same(planned, planned_research_inputs(board, starter)):
        raise ValueError('Declared research inputs changed; prepare the current board again')
    missing = sorted(input_slots(board) - starter.keys() - planned.keys())
    if missing:
        raise ValueError('Supply actual Scout inputs before exploration: ' + ', '.join(missing))
    if len(starter) > 16 or sum(len(text.encode()) for text in starter.values()) > 2 * 1024 * 1024:
        raise ValueError('Prepared Scout inputs exceed the named-input or byte budget')
    return starter


def _manifest(record, starter):
    sources = {file['input_path']: file for file in record['attachments']}
    result = []
    for path, text in starter.items():
        raw, source = text.encode(), sources.get(path)
        result.append({'path': path, 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw),
            'attachment_name': source['name'] if source else None,
            'attachment_sha256': source['sha256'] if source else None,
            'binding_source': source.get('binding_source') if source else 'owner_prompt'})
    return result


def _build(service, request_id, max_steps):
    record = _ready_record(service, request_id)
    full, board = _source_board(service, record)
    from .run_privacy import request_privacy_holds, external_destination, privacy_mode
    holds = request_privacy_holds(service.config, board['rooms'], record.get('privacy_mode'))
    alias = service.config.get('designer_model', 'local-reviewer')
    if (any(not room.get('station_id') for room in board['rooms'])
            and external_destination(service.config['models'].get(alias, {}))):
        holds.append('Prepared Pathfinder needs an internal Scout until its structured privacy boundary is integrated.')
    if holds:
        raise ValueError('; '.join(holds))
    starter = _rebuild_inputs(service, record, full, board)
    room_ids = [room['id'] for room in board['rooms']]
    provenance = {'source_request_id': request_id, 'board_revision_id': record['board_revision_id'],
                  'privacy_mode': privacy_mode(record.get('privacy_mode')),
                  'input_manifest': _manifest(record, starter),
                  'requirement_documents': deepcopy(record['requirement_documents']),
                  'frontier_validation': 'NOT_PERFORMED', 'room_ids': room_ids,
                  'required_room_ids': list(room_ids)}
    if record.get('research_inputs'):
        provenance['research_inputs'] = deepcopy(record['research_inputs'])
    if (board.get('module_spec') or {}).get('nemesis') is not None:
        from .nemesis import build_plan
        provenance['nemesis_plan'] = build_plan(board['module_spec'], record['prompt'].strip(),
            service.pathfinder._build_rooms_index(board, {}))
    payload = {'board_id': 'active', 'board': board, 'goal': record['prompt'],
               'starter_files': starter, 'max_steps': max_steps, 'required_rooms': room_ids}
    return record, payload, provenance


class _PreparedScoutContext:
    def __init__(self, service, request_id, attempt_id, payload, provenance):
        self.issuer, self.service = _ISSUER, service
        self.request_id, self.attempt_id = request_id, attempt_id
        self.payload_digest = _digest(payload)
        self.provenance = deepcopy(provenance)


def validate_prepared_scout_context(service, context, payload):
    """Runner seam: reject JSON impostors and recheck custody before staging or inference."""
    if not isinstance(context, _PreparedScoutContext) or context.issuer is not _ISSUER or context.service is not service:
        raise ValueError('Prepared Scout requires a trusted service-bound request context')
    if _digest(payload) != context.payload_digest:
        raise ValueError('Prepared Scout payload changed after request verification')
    record, expected, provenance = _build(service, context.request_id, payload['max_steps'])
    if record.get('scout_attempt_id') != context.attempt_id or record.get('scout_state') != 'STARTING':
        raise ValueError('Prepared Scout reservation changed or was already consumed')
    # Telemetry/layout enrichment can vary independently of the pinned semantic revision.
    if not _same(expected['starter_files'], payload['starter_files']) or not _same(provenance, context.provenance):
        raise ValueError('Prepared Scout source custody changed before execution')
    return deepcopy(context.provenance)


def _checked_result(result, provenance):
    if not isinstance(result, dict) or not isinstance(result.get('run_id'), str) or not _RUN_ID.fullmatch(result['run_id']):
        raise ValueError('Scout did not return a retained run identity')
    if result.get('execution_purpose') != 'test' or result.get('qualification') != 'SCOUT_TEST_ONLY' or result.get('workflow_eligible') is not False:
        raise ValueError('A prepared request cannot promote Scout exploration to normal use')
    if not _same(result.get('prepared_request'), provenance):
        raise ValueError('Scout receipt does not retain the verified request provenance')
    return result


def _finish(service, request_id, attempt_id, *, result=None, error=None):
    with service.requests.lock:
        record = service.requests.get(request_id)
        if record.get('scout_attempt_id') != attempt_id:
            raise ValueError('Scout reservation changed before its receipt was recorded')
        record['scout_state'] = 'RECORDED' if result is not None else 'HELD'
        if result is not None:
            record['scout_run_id'] = result['run_id']
        else:
            record['scout_error'] = type(error).__name__
        service.requests._write(record)


def reserve_prepared_scout(service, request_id, *, max_steps=12):
    """Reserve custody synchronously before any background thread can be admitted."""
    if type(max_steps) is not int or not 1 <= max_steps <= 24:
        raise ValueError('Scout max_steps must be an integer from 1 to 24')
    with service.requests.lock:
        record, payload, provenance = _build(service, request_id, max_steps)
        if record.get('scout_run_id') and record.get('scout_state') == 'RECORDED':
            return _checked_result(service.pathfinder.get_run(record['scout_run_id']), provenance), None
        if record.get('scout_state'):
            raise ValueError('This request already reserved a Scout attempt; inspect its receipt or prepare a new explicit request')
        attempt_id = uuid.uuid4().hex
        context = _PreparedScoutContext(service, request_id, attempt_id, payload, provenance)
        record.update(scout_attempt_id=attempt_id, scout_state='STARTING')
        service.requests._write(record)
    return record, (payload, provenance, attempt_id, context)


def execute_prepared_reservation(service, request_id, reservation):
    from .scout_progress import register_scout_execution, release_scout_execution
    payload, provenance, attempt_id, context = reservation
    register_scout_execution(service, request_id)
    try:
        try:
            result = service.pathfinder.run_from_board(payload, prepared_request=context)
            _checked_result(result, provenance)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            _finish(service, request_id, attempt_id, error=error)
            raise
        _finish(service, request_id, attempt_id, result=result)
        return result
    finally:
        release_scout_execution(service, request_id)


def bind_prepared_run(service, context, run_id):
    """Bind the actual runner ID only after the opaque context has been validated."""
    if not isinstance(context, _PreparedScoutContext) or context.issuer is not _ISSUER or context.service is not service:
        raise ValueError('Scout run binding requires its trusted prepared context')
    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        raise ValueError('Scout run identity is invalid')
    with service.requests.lock:
        record = service.requests.get(context.request_id)
        if record.get('scout_attempt_id') != context.attempt_id or record.get('scout_state') != 'STARTING':
            raise ValueError('Scout reservation already consumed or changed')
        record.update(scout_run_id=run_id, scout_state='RUNNING')
        service.requests._write(record)


def run_prepared_scout(service, request_id, *, max_steps=12):
    """Synchronous compatibility path shares exactly the same single reservation."""
    record, reservation = reserve_prepared_scout(service, request_id, max_steps=max_steps)
    if reservation is None:
        return record
    return execute_prepared_reservation(service, request_id, reservation)
