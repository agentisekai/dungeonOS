"""Receipt-backed smoke evidence and private request-bound admission capabilities.

A smoke pass describes one observed input under unchanged gates. It is not a
general behavior benchmark, an independent oracle, or a board eligibility flag.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re

from dsh.dispatcher import parse_mission_card, RoomDispatchResult

from .room_readiness import effective_inputs, room_readiness
from .worker import checked_path, gate_fingerprints, station_fingerprints, source_input_fingerprints

_HEX = re.compile(r'[a-f0-9]{64}')
_REQUEST = re.compile(r'req_[a-f0-9]{12}')
_ISSUER = object()
_BEHAVIOR = ('mission', 'instructions', 'model_instructions', 'inputs', 'outputs', 'checks', 'output_contracts',
             'exit_gate', 'model_tier', 'model', 'soul', 'sandbox', 'station_id', 'mode',
             'implementation_sha256', 'implementation_state', 'gate_station_id', 'part_source',
             'adapted', 'required_adapter', 'source_sha256', 'source_version', 'source_card_sha256',
             'module_id', 'module_room_id', 'research_context', 'dependency_only',
             'library_id', 'library_ids', 'phase_refs', 'input_contracts', 'source_directory_outputs', 'data_classification')
_DRAFT_FIELDS = ('draft_id', 'goal', 'rooms', 'starter_files', 'board_room_map', 'board_level_map', 'board_revision_id')
_LIMITATIONS = [
    'Smoke only: one observed input passed the configured unchanged gates.',
    'Passing syntax, presence or schema checks does not prove useful task behavior or a general capability.',
    'New input correctness still depends on the normal gates; this report does not invent an independent oracle.',
]


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _same(left, right):
    return _digest(left) == _digest(right)


def _purpose(value):
    if not isinstance(value, str) or value not in ('use', 'test'):
        raise ValueError('Execution purpose must be exactly use or test')


def _complete_runtime(value):
    if not isinstance(value, dict) or value.get('schema') != 'dungeon-runtime-v1':
        return False
    image = value.get('docker_image_id', '')
    executor = value.get('executor') or {}
    if not isinstance(image, str) or not image.startswith('sha256:') or not _HEX.fullmatch(image[7:]):
        return False
    if not isinstance(executor, dict):
        return False
    if executor.get('kind') == 'station':
        return bool(executor.get('station_id')) and bool(_HEX.fullmatch(str(executor.get('sha256', ''))))
    if executor.get('kind') == 'cli_model':
        return _complete_cli_executor(executor)
    if executor.get('kind') == 'host_model':
        return _complete_host_executor(executor)
    return (executor.get('kind') == 'model' and bool(executor.get('alias'))
            and bool(_HEX.fullmatch(str(executor.get('digest', ''))))
            and bool(_HEX.fullmatch(str(executor.get('soul_sha256', '')))))


def _complete_cli_executor(executor):
    hashes = ('executable_sha256', 'profile_path_sha256', 'soul_sha256', 'adapter_sha256',
              'routing_adapter_sha256', 'route_policy_sha256')
    return (executor.get('schema') == 'dungeon-cli-route-v1' and executor.get('provider') == 'claude_cli'
            and executor.get('inference_enabled') is True and executor.get('host_public_workspace') is True
            and executor.get('data_policy') == 'public_only' and executor.get('immutable_weights') is False
            and 'digest' not in executor and executor.get('auth_status') == 'UNPROBED'
            and executor.get('weights_identity') == 'NOT_EXPOSED_BY_NATIVE_CLI'
            and type(executor.get('os_owner_uid')) is int and bool(executor.get('cli_version'))
            and bool(executor.get('model_selector')) and bool(executor.get('alias'))
            and all(_HEX.fullmatch(str(executor.get(field, ''))) for field in hashes))


def _complete_host_executor(executor):
    """A host route identity is configuration evidence, never a weights digest."""
    hashes = ('route_sha256', 'soul_sha256', 'adapter_sha256', 'sdk_manifest_sha256',
              'host_policy_sha256', 'profile_context_sha256', 'routing_adapter_sha256',
              'native_code_sha256', 'native_identity_adapter_sha256')
    return (executor.get('schema') == 'dungeon-hermes-route-v1'
            and executor.get('provider') == 'hermes' and executor.get('data_policy') == 'public_only'
            and executor.get('inference_enabled') is True and executor.get('host_public_workspace') is True
            and executor.get('immutable_weights') is False and 'digest' not in executor
            and executor.get('native_code_schema') == 'dungeon-native-code-v1'
            and bool(executor.get('alias')) and bool(executor.get('model')) and bool(executor.get('profile_id'))
            and bool(executor.get('sdk_version'))
            and all(_HEX.fullmatch(str(executor.get(field, ''))) for field in hashes))


def _runtime(service, room, shared=None):
    from .runtime_identity import execution_runtime_identity
    try:
        identity = execution_runtime_identity(service, room, shared=shared)
        if not _complete_runtime(identity):
            raise ValueError('Actual executor and container identity are unavailable')
        return identity, ''
    except (ValueError, OSError, KeyError, TypeError) as error:
        return None, str(error)[:500]


def capture_room_versions(service, board):
    """Hash executable/source contracts, excluding presentation layout and telemetry."""
    versions, shared = {}, {}
    for room in board['rooms']:
        runtime, error = _runtime(service, room, shared)
        behavior = {field: deepcopy(room.get(field)) for field in _BEHAVIOR}
        behavior['inputs'] = effective_inputs(room)
        if not room.get('inputs'):
            for dependency in room.get('depends_on', []):
                path = dependency.partition('.')[2]
                if path and path not in behavior['inputs']:
                    behavior['inputs'].append(path)
        behavior['effective_mission'] = room_readiness(room)['mission']
        behavior['effective_purpose'] = room.get('purpose') or room.get('label') or room['id']
        if room.get('entered_by') is not None:  # which script decides its entry is part of what was tested
            behavior['entered_by'] = deepcopy(room['entered_by'])
        if room.get('made_rooms') is not None:  # a pattern room: what it makes rooms from is part of what was tested
            behavior['made_rooms'] = deepcopy(room['made_rooms'])
        payload = {'schema': 'room-smoke-version-v1', 'behavior': behavior,
                   'runtime_identity': runtime}
        versions[room['id']] = {'version_id': _digest(payload), 'runtime_identity': runtime,
                                'label': room.get('label') or room['id'], 'reason': error}
    return versions


class _RequestPermit:
    def __init__(self, service, record, draft, versions, reports):
        self.issuer, self.service = _ISSUER, service
        self.request_id, self.purpose = record['request_id'], record['mode']
        from .run_privacy import privacy_mode
        self.privacy_mode = privacy_mode(record.get('privacy_mode'))
        self.draft_id, self.review_digest = draft['draft_id'], draft.get('review_digest')
        self.draft_fingerprint = _digest({field: draft.get(field) for field in _DRAFT_FIELDS})
        self.board_id, self.board_revision_id = record['board_id'], record.get('board_revision_id')
        self.versions, self.reports = deepcopy(versions), deepcopy(reports)
        self.board_room_map = deepcopy(draft.get('board_room_map') or {})
        self.board_level_map = deepcopy(draft.get('board_level_map') or {})
        self.bound = None


def _permit(service, value, purpose):
    _purpose(purpose)
    if value is None and purpose == 'test':
        return None
    if not isinstance(value, _RequestPermit) or value.issuer is not _ISSUER or value.service is not service:
        raise ValueError('Normal use needs a trusted request-bound smoke qualification; run Test first')
    if value.purpose != purpose:
        raise ValueError('A test admission cannot be relabeled as normal use')
    return value


def mint_request_permit(service, record, draft):
    """Only the source-compiling request path mints this non-JSON capability."""
    _purpose(record['mode'])
    board = service.dungeon_map.load()
    if (board['dungeon_id'], board.get('revision_id')) != (record['board_id'], record.get('board_revision_id')):
        raise ValueError('The source board changed before smoke-qualified admission')
    if record.get('route') is not None:
        from .route_scope import route_scope
        board = route_scope(board, record['route'])
    elif record.get('test_room_ids') is not None:
        from .room_tester import test_scope
        board = test_scope(board, record['test_room_ids'])
    versions = capture_room_versions(service, board)
    expected = {rid: info['version_id'] for rid, info in versions.items()}
    if expected != record.get('room_versions'):
        raise ValueError('Room behavior or actual executor changed after request preparation; prepare again')
    reports = {}
    if record['mode'] == 'use':
        status = board_qualification(service, board, versions=versions)
        if status['holds']:
            raise ValueError('; '.join(status['holds']))
        reports = {row['room_id']: row['report']['report_id'] for row in status['rooms']}
    return _RequestPermit(service, record, draft, versions, reports)


def validate_draft_permit(service, permit, draft, purpose):
    token = _permit(service, permit, purpose)
    if token is None:
        return
    actual = _digest({field: draft.get(field) for field in _DRAFT_FIELDS})
    if draft.get('draft_id') != token.draft_id or actual != token.draft_fingerprint:
        raise ValueError('Qualification is bound to a different compiled source draft')


def _assignments(room_models, room_souls, room_modes, room_stations):
    return {'models': room_models or {}, 'souls': room_souls or {},
            'modes': room_modes or {}, 'stations': room_stations or {}}


def _materialization(paths, assignments):
    cards = [parse_mission_card(path) for path in paths]
    return {'card_hashes': [hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in paths],
            'workspace_roots': [str(Path(card.workspace_root).resolve()) for card in cards],
            'gate_hashes': gate_fingerprints(cards),
            'station_hashes': station_fingerprints(cards, assignments['modes'], assignments['stations']),
            'input_hashes': source_input_fingerprints(cards), 'assignments': deepcopy(assignments)}


def bind_submission_permit(service, permit, draft, paths, *, room_models, room_souls, room_modes, room_stations):
    if permit is None:
        return None
    validate_draft_permit(service, permit, draft, permit.purpose)
    assignments = _assignments(room_models, room_souls, room_modes, room_stations)
    binding = {}  # this one binding: the board-wide identity and each distinct executor are looked up once
    runtimes = {room['id']: _runtime(service, room, binding)[0] for room in draft['rooms']}
    for card_id, source_id in permit.board_room_map.items():
        if source_id in permit.versions and not _same(runtimes.get(card_id), permit.versions[source_id]['runtime_identity']):
            raise ValueError('Actual executor changed between source preparation and card binding')
    if permit.purpose == 'use' and not all(runtimes.values()):
        raise ValueError('Actual execution runtime is unavailable for normal use')
    permit.card_runtime_identities = runtimes
    permit.bound_paths = [str(Path(path).resolve()) for path in paths]
    permit.bound = _materialization(paths, assignments)
    record = service.requests.get(permit.request_id)
    record.update(draft_id=permit.draft_id, qualification_binding=public_permit_context(permit))
    service.requests._write(record)
    return permit


def _recheck_reports(service, token):
    if token.purpose != 'use':
        return
    with _REPORT_MEMO:
        for rid, report_id in token.reports.items():
            report = _bound_report(service, token.versions[rid]['version_id'], report_id)
            if report is None:
                raise ValueError('Trusted smoke report changed before normal-use submission')


def validate_submission_permit(service, permit, paths, *, execution_purpose, room_models, room_souls,
                               room_modes, room_stations, frozen_paths=None, admission=None):
    token = _permit(service, permit, execution_purpose)
    if token is None:
        return
    from .run_privacy import privacy_mode
    if privacy_mode(service.requests.get(token.request_id).get('privacy_mode')) != token.privacy_mode:
        raise ValueError('Request privacy changed after materialization')
    if token.bound is None or [str(Path(path).resolve()) for path in paths] != token.bound_paths:
        raise ValueError('Qualification does not authorize these materialized mission cards')
    metadata = admission or {}
    actual_maps = {'draft_id': metadata.get('draft_id'), 'board_room_map': metadata.get('board_room_map') or {},
                   'board_level_map': metadata.get('board_level_map') or {}}
    expected_maps = {'draft_id': token.draft_id, 'board_room_map': token.board_room_map, 'board_level_map': token.board_level_map}
    if not _same(actual_maps, expected_maps):
        raise ValueError('Qualification does not authorize altered source-room attribution')
    assignments = _assignments(room_models, room_souls, room_modes, room_stations)
    if not _same(_materialization(paths, assignments), token.bound):
        raise ValueError('Qualified cards, guards, inputs or executor assignments changed')
    if frozen_paths is not None and not _same(_materialization(frozen_paths, assignments), token.bound):
        raise ValueError('Frozen mission cards differ from the qualified materialization')
    _recheck_reports(service, token)


def public_permit_context(permit):
    if permit is None:
        return None
    if not isinstance(permit, _RequestPermit) or permit.issuer is not _ISSUER:
        raise ValueError('Invalid request qualification context')
    return {'schema': 'request-smoke-context-v1', 'request_id': permit.request_id, 'purpose': permit.purpose,
            'privacy_mode': permit.privacy_mode,
            'draft_id': permit.draft_id, 'draft_fingerprint': permit.draft_fingerprint,
            'board_id': permit.board_id, 'board_revision_id': permit.board_revision_id,
            'room_versions': {rid: info['version_id'] for rid, info in permit.versions.items()},
            'room_labels': {rid: info['label'] for rid, info in permit.versions.items()},
            'room_runtime_identities': {rid: info['runtime_identity'] for rid, info in permit.versions.items()},
            'card_runtime_identities': deepcopy(getattr(permit, 'card_runtime_identities', {})),
            'materialization': deepcopy(permit.bound), 'reports': deepcopy(permit.reports),
            'board_room_map': deepcopy(permit.board_room_map), 'board_level_map': deepcopy(permit.board_level_map)}


def validate_worker_job(service, job):
    """Recheck durable custody before use, including after a process restart."""
    metadata = job.payload.get('metadata') or {}
    purpose = metadata.get('execution_purpose')
    _purpose(purpose)
    if purpose == 'test':
        return
    context = metadata.get('qualification_binding') or {}
    if context.get('schema') != 'request-smoke-context-v1' or context.get('purpose') != 'use':
        raise ValueError('Normal-use job lacks trusted request qualification custody')
    request_id = context.get('request_id')
    if not isinstance(request_id, str) or not _REQUEST.fullmatch(request_id):
        raise ValueError('Invalid normal-use request identity')
    record = service.requests.get(request_id)
    if record.get('mode') != 'use' or not _same(record.get('qualification_binding'), context):
        raise ValueError('Normal-use binding differs from its persisted request')
    if record.get('job_id') and record['job_id'] != job.job_id:
        raise ValueError('Normal-use request belongs to another job')
    _validate_worker_source(service, context, metadata)
    draft = service.designer.get(context['draft_id'])
    if _digest({field: draft.get(field) for field in _DRAFT_FIELDS}) != context.get('draft_fingerprint'):
        raise ValueError('Normal-use source draft changed after admission')
    same_executor = {}  # for this one validation only: rooms run by the same model and role, or the same script
    for room in draft['rooms']:
        key = json.dumps([room.get('model'), room.get('soul'), room.get('station_id'), room.get('mode')], sort_keys=True)
        if key not in same_executor:
            same_executor[key] = _runtime(service, room)
        runtime, error = same_executor[key]
        if runtime is None or not _same(runtime, context['card_runtime_identities'].get(room['id'])):
            raise ValueError(error or 'Actual runtime changed since normal-use admission')
    assignments = _assignments(metadata.get('room_models'), metadata.get('room_souls'), metadata.get('room_modes'), metadata.get('room_stations'))
    if not _same(_materialization(job.payload['card_paths'], assignments), context.get('materialization')):
        raise ValueError('Queued cards, inputs, gates or scripts changed before normal use')


def _bound_source_board(service, context):
    from .dungeon_map import _safe_board_id
    board_id = context.get('board_id')
    if not isinstance(board_id, str) or not board_id.strip():
        raise ValueError('Normal-use binding lacks its source board identity')
    board = service.dungeon_map.load()
    if board.get('dungeon_id') != board_id:
        path = checked_path(service.dungeon_map.boards_dir, _safe_board_id(board_id) + '.json')
        board = _read_json(path)
    if not isinstance(board, dict) or board.get('dungeon_id') != board_id:
        raise ValueError('Saved source board identity differs from the admitted board')
    return board


def _validate_worker_source(service, context, metadata):
    admission = metadata.get('admission') or {}
    for field in ('draft_id', 'board_room_map', 'board_level_map'):
        if not _same(admission.get(field) or ({} if field.endswith('_map') else None), context.get(field)):
            raise ValueError('Queued source-room attribution changed')
    board = _bound_source_board(service, context)
    try:
        route = service.requests.get(context.get('request_id')).get('route')
    except (ValueError, OSError, KeyError, TypeError):
        route = None
    if route is not None:
        from .route_scope import route_scope
        board = route_scope(board, route)   # the rooms this run enters, with its doors
    current = capture_room_versions(service, board)
    with _REPORT_MEMO:
        _validate_worker_rooms(service, context, current)


def _validate_worker_rooms(service, context, current):
    for rid, version in context.get('room_versions', {}).items():
        if rid not in current or current[rid]['version_id'] != version:
            raise ValueError('Current source behavior or executor differs from the tested version')
        runtime = context.get('room_runtime_identities', {}).get(rid)
        if not _same(current[rid]['runtime_identity'], runtime):
            raise ValueError('Qualified source executor changed')
        report = _bound_report(service, version, context.get('reports', {}).get(rid))
        if report is None:
            raise ValueError('Normal-use smoke report is missing or no longer valid')
        card_ids = [card_id for card_id, source in context['board_room_map'].items() if source == rid]
        if len(card_ids) != 1 or not _same(context['card_runtime_identities'].get(card_ids[0]), runtime):
            raise ValueError('Queued executor does not match the qualified source executor')


def _read_json(path, limit=64 * 1024 * 1024):
    if path.is_symlink() or path.stat().st_size > limit:
        raise ValueError('Smoke evidence is symlinked or exceeds its bounded size')
    return json.loads(path.read_text())


def _context(service, request_id):
    record = service.requests.get(request_id)
    if record.get('mode') != 'test' or not record.get('job_id'):
        raise ValueError('Only a real request explicitly run in test mode can produce a smoke report')
    job = service.store.get_job(record['job_id'])
    if job.status != 'CLEARED':
        raise ValueError('The actual test run did not clear; no passed smoke report exists')
    context = (job.payload.get('metadata') or {}).get('qualification_binding') or {}
    if (context.get('schema'), context.get('request_id'), context.get('purpose')) != ('request-smoke-context-v1', request_id, 'test'):
        raise ValueError('The cleared job lacks trusted request-bound test admission evidence')
    if context.get('room_versions') != record.get('room_versions') or context.get('draft_id') != record.get('draft_id'):
        raise ValueError('Stored request identity differs from the admitted test')
    if not _same(record.get('qualification_binding'), context):
        raise ValueError('Test binding differs from its pre-enqueue request custody')
    draft = service.designer.get(record['draft_id'])
    if _digest({field: draft.get(field) for field in _DRAFT_FIELDS}) != context.get('draft_fingerprint'):
        raise ValueError('The tested draft changed after trusted admission')
    return record, job, draft, context


def _attested_cards(service, job):
    metadata = job.payload.get('metadata') or {}
    cards = [parse_mission_card(path) for path in job.payload['card_paths']]
    results = [RoomDispatchResult(**row) for row in (job.result_summary or {}).get('results', [])]
    if not results or {r.room_id for r in results if r.cleared} != {card.room_id for card in cards}:
        raise ValueError('Not every actual test step has a cleared result')
    if service.runner.fingerprints(cards, results) != (job.result_summary or {}).get('fingerprints'):
        raise ValueError('Test cards, inputs or outputs changed after execution')
    if gate_fingerprints(cards) != metadata.get('gate_fingerprints'):
        raise ValueError('Test gates changed after execution')
    if station_fingerprints(cards, metadata.get('room_modes'), metadata.get('room_stations')) != metadata.get('station_fingerprints', {}):
        raise ValueError('Test script implementation changed after execution')
    return cards


def _gate_events(service, job, cards, context):
    path = checked_path(service.root, 'jobs/' + job.job_id + '/events.jsonl')
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError('Test receipt stream exceeds the bounded report reader')
    raw = path.read_bytes()
    events = [json.loads(line) for line in raw.decode().splitlines() if line.strip()]
    gates = {}
    for event in events:
        if event.get('event') == 'gate_completed' and type(event.get('exit_code')) is int and event['exit_code'] == 0:
            gates[event['room_id']] = event
    not_entered = {event.get('room_id') for event in events if event.get('event') == 'room_not_entered'}
    gates['#not_entered'] = not_entered  # no answer, no gate: no report is written for these rooms
    for card in cards:
        if card.room_id in not_entered and card.room_id not in gates:
            continue
        gate = gates.get(card.room_id)
        runtime = (context.get('card_runtime_identities') or {}).get(card.room_id)
        if gate is None or not _complete_runtime(runtime):
            raise ValueError('A real successful gate and complete executor identity are required for each tested step')
        if not _same(gate.get('runtime_identity_before'), runtime) or not _same(gate.get('runtime_identity_after'), runtime):
            raise ValueError('Observed execution runtime differs from the pinned smoke-test runtime')
        expected = {key: value for key, value in job.payload['metadata']['gate_fingerprints'].items() if key.startswith(card.room_id + ':')}
        if gate.get('gate_hashes') != expected:
            raise ValueError('Actual gate receipt does not match the unchanged admitted gates')
    return gates, hashlib.sha256(raw).hexdigest()


def _report_rows(record, job, context, cards, gates, events_hash, delivered):
    file_hashes = {file['path']: file['sha256'] for file in delivered['files']}
    fingerprints = job.result_summary['fingerprints']
    mapped = context['board_room_map']
    reports = []
    for card in cards:
        rid = mapped.get(card.room_id)
        if rid not in context['room_versions']:
            continue
        if card.room_id in gates.get('#not_entered', ()) and card.room_id not in gates:
            continue  # not entered in this Test: it stays untested
        gate = gates[card.room_id]
        runtime = context['room_runtime_identities'].get(rid)
        if not _complete_runtime(runtime) or not _same(runtime, gate['runtime_identity_before']):
            raise ValueError('The actual producer did not test the source room executor version')
        output_hashes = gate.get('stored_artifact_hashes') or gate.get('artifact_hashes') or {}
        if set(output_hashes) != set(card.declared_loot) or any(file_hashes.get(path) != digest for path, digest in output_hashes.items()):
            raise ValueError('Smoke output hashes differ from verified delivered artifacts')
        bindings = (gate.get('scope_io') or {}).get('inputs') or {path: path for path in card.starter_gear}
        input_hashes = gate.get('input_hashes') or {}
        if set(input_hashes) != set(bindings) or any(fingerprints.get('input:' + card.room_id + ':' + path) != input_hashes[local] for local, path in bindings.items()):
            raise ValueError('Smoke input hashes differ from the executed source artifacts')
        body = {'schema': 'room-smoke-report-v1', 'status': 'SMOKE_PASSED',
                'request_id': record['request_id'], 'job_id': job.job_id, 'draft_id': record['draft_id'],
                'board_id': context['board_id'], 'board_revision_id': context['board_revision_id'],
                'room_id': rid, 'compiled_room_id': card.room_id, 'label': context['room_labels'].get(rid, rid),
                'version_id': context['room_versions'][rid], 'executor': {**deepcopy(runtime['executor']), 'observed_models': [gate.get('model')]},
                'runtime_identity': deepcopy(runtime), 'input_hashes': deepcopy(input_hashes),
                'input_bindings': deepcopy(bindings), 'output_hashes': deepcopy(output_hashes),
                'gate_hashes': deepcopy(gate['gate_hashes']), 'gate_exit_code': 0,
                'receipt_stream_sha256': events_hash, 'limitations': list(_LIMITATIONS)}
        reports.append({**body, 'report_id': _digest(body)})
    untested = {mapped.get(card_id) for card_id in gates.get('#not_entered', ()) if card_id not in gates}
    if {row['room_id'] for row in reports} != set(context['room_versions']) - untested or len(reports) != len(set(context['room_versions']) - untested):
        raise ValueError('Smoke reports do not cover each admitted source room exactly once')
    return reports


class _ReportMemo:
    """Results of _build_reports for the length of one question (see board_qualification, _recheck_reports)."""

    def __init__(self):
        import threading
        self.local = threading.local()

    def __enter__(self):
        depth = getattr(self.local, 'depth', 0)
        if depth == 0:
            self.local.rows = {}
        self.local.depth = depth + 1
        return self

    def __exit__(self, *_exc):
        self.local.depth -= 1
        if self.local.depth == 0:
            self.local.rows = None
        return False

    def rows(self):
        return getattr(self.local, 'rows', None)


_REPORT_MEMO = _ReportMemo()


def _build_reports(service, request_id, delivered=None):
    kept = _REPORT_MEMO.rows() if delivered is None else None
    if kept is not None and request_id in kept:
        outcome = kept[request_id]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    try:
        rows = _build_reports_now(service, request_id, delivered)
    except (ValueError, OSError, KeyError, TypeError) as error:
        if kept is not None:
            kept[request_id] = error
        raise
    if kept is not None:
        kept[request_id] = rows
    return rows


def _build_reports_now(service, request_id, delivered=None):
    record, job, _draft, context = _context(service, request_id)
    verified = delivered if delivered is not None else service.requests._verified_results(request_id)
    if not verified.get('ready') or verified.get('state') != 'CLEARED':
        raise ValueError('Hash-verified test delivery is required before a smoke report')
    cards = _attested_cards(service, job)
    gates, events_hash = _gate_events(service, job, cards, context)
    return _report_rows(record, job, context, cards, gates, events_hash, verified)


def record_smoke_reports(service, record, delivered):
    """Automatically persist immutable reports after real verified test delivery."""
    if record.get('mode') != 'test':
        return []
    reports = _build_reports(service, record['request_id'], delivered)
    index = service.root / 'requests' / 'room-reports'
    index.mkdir(exist_ok=True)
    folder = service.root / 'requests' / record['request_id'] / 'room-reports'
    folder.mkdir(exist_ok=True)
    for report in reports:
        path = checked_path(folder, report['report_id'] + '.json')
        if path.exists():
            if not _same(_read_json(path), report):
                raise ValueError('A retained smoke report changed; run a new explicit test')
        else:
            with path.open('x') as stream:
                json.dump(report, stream, indent=2)
        reference = {'request_id': report['request_id'], 'report_id': report['report_id'], 'version_id': report['version_id']}
        target = checked_path(index, report['version_id'] + '.json')
        temporary = target.with_suffix('.new')
        temporary.write_text(json.dumps(reference))
        temporary.replace(target)
    return reports


def _report_for_version(service, version):
    if not isinstance(version, str) or not _HEX.fullmatch(version):
        raise ValueError('Invalid room smoke version')
    root = service.root / 'requests'
    index = checked_path(root, 'room-reports/' + version + '.json')
    if not index.exists():
        return None
    reference = _read_json(index, 4096)
    return _report_from_reference(service, version, reference)


def _bound_report(service, version, report_id):
    """Resolve immutable custody independently of the latest-version discovery index.

    Existing bindings store report IDs, so locating their original request keeps
    already queued jobs compatible without trusting a new mutable locator.
    """
    if not isinstance(version, str) or not _HEX.fullmatch(version):
        raise ValueError('Invalid room smoke version')
    if not isinstance(report_id, str) or not _HEX.fullmatch(report_id):
        raise ValueError('Invalid bound smoke report identity')
    root = service.root / 'requests'
    matches = root.glob('req_*/room-reports/' + report_id + '.json')
    path = next(matches, None)
    if path is None:
        return None
    if next(matches, None) is not None:
        raise ValueError('Bound smoke report has ambiguous request custody')
    reference = {'request_id': path.parent.parent.name, 'report_id': report_id, 'version_id': version}
    return _report_from_reference(service, version, reference)


def _report_from_reference(service, version, reference):
    root = service.root / 'requests'
    request_id, report_id = reference.get('request_id'), reference.get('report_id')
    if not isinstance(request_id, str) or not _REQUEST.fullmatch(request_id) or not isinstance(report_id, str) or not _HEX.fullmatch(report_id):
        raise ValueError('Invalid smoke report reference')
    saved = _read_json(checked_path(root, request_id + '/room-reports/' + report_id + '.json'))
    if reference.get('version_id') != version or saved.get('version_id') != version:
        raise ValueError('Smoke report is for a different room version')
    rebuilt = next((row for row in _build_reports(service, request_id) if row['report_id'] == report_id), None)
    if rebuilt is None or not _same(saved, rebuilt):
        raise ValueError('Smoke report no longer matches its actual test receipts')
    return saved


def _finalize_matching_tests(service, wanted):
    """API users need not manually fetch results before a cleared test is reported."""
    root = service.root / 'requests'
    paths = sorted(root.glob('req_*/request.json'), key=lambda path: path.stat().st_mtime_ns, reverse=True)[:100]
    for path in paths:
        try:
            record = _read_json(path)
            if record.get('mode') != 'test' or not record.get('job_id') or not wanted.intersection((record.get('room_versions') or {}).values()):
                continue
            delivered = service.requests._verified_results(record['request_id'])
            if delivered.get('ready'):
                record_smoke_reports(service, record, delivered)
        except (ValueError, OSError, KeyError, TypeError):
            # Unfinished, failed and invalid retained tests are never qualification.
            continue


def board_qualification(service, board, *, versions=None):
    """Read trusted report evidence only; never read or alter the active board."""
    versions = versions if versions is not None else capture_room_versions(service, board)
    absent = {info['version_id'] for info in versions.values()
              if not (service.root / 'requests' / 'room-reports' / (info['version_id'] + '.json')).exists()}
    if absent:
        _finalize_matching_tests(service, absent)
    with _REPORT_MEMO:
        return _board_qualification_rows(service, versions)


def _board_qualification_rows(service, versions):
    rows, holds = [], []
    for rid, info in versions.items():
        report, state, reason = None, 'UNTESTED', info['reason']
        try:
            if info['runtime_identity'] is None:
                raise ValueError(reason or 'Actual executor version is unavailable')
            report = _report_for_version(service, info['version_id'])
            if report is not None:
                state, reason = 'SMOKE_PASSED', ''
            else:
                reason = 'No trusted smoke report matches this room version; run Test first.'
        except (ValueError, OSError, KeyError, TypeError) as error:
            state, reason = 'REPORT_INVALID', str(error)[:500]
        rows.append({'room_id': rid, 'label': info['label'], 'version_id': info['version_id'],
                     'state': state, 'report': report, 'reason': reason, 'runtime_identity': info['runtime_identity']})
        if state != 'SMOKE_PASSED':
            holds.append(info['label'] + ': ' + reason)
    return {'state': 'SMOKE_READY' if not holds else 'SMOKE_REQUIRED', 'rooms': rows,
            'holds': holds, 'limitations': list(_LIMITATIONS)}
