"""Owner run privacy, durable job custody and isolated provider authority."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path


MODES = ('local-only', 'sanitized-external', 'open')


def private_project(config, board=None):
    """Privacy mode is a per-project choice (owner, 2026-11-27): off unless the board, or the whole install, turns it on.
    In privacy mode a project's data stays on the owner's machines; the machines stay online.
    Boards saved with the older 'air_gapped' key are still honored."""
    if config.get('private_all') is True or config.get('air_gap_all') is True:
        return True
    if not isinstance(board, dict):
        return False
    if 'private' in board:
        return board.get('private') is True
    return board.get('air_gapped') is True


air_gapped = private_project  # older name


def default_privacy_mode(config, board=None):
    return 'local-only' if private_project(config, board) else 'open'


def privacy_mode(value=None, *, previous=None, default='local-only'):
    if value is None:
        value = (previous or {}).get('privacy_mode', default)
    if not isinstance(value, str) or value not in MODES:
        raise ValueError('Run privacy must be local-only, sanitized-external or open')
    return value


def cloud_filter_configured(config):
    value = settings(config)
    return bool(value.get('vault_root') and value.get('detector'))


def settings(config):
    value = config.get('privacy', {})
    allowed = {'deployment_external', 'workspace_external', 'vault_root', 'detector'}
    if not isinstance(value, dict) or set(value) - allowed:
        raise ValueError('Unsupported run privacy configuration')
    for key in ('deployment_external', 'workspace_external'):
        if type(value.get(key, False)) is not bool:
            raise ValueError('Run privacy permissions must be explicit booleans')
    if 'vault_root' in value and (not isinstance(value['vault_root'], str) or not Path(value['vault_root']).is_absolute()):
        raise ValueError('Privacy vault needs an explicit absolute path')
    detector = value.get('detector')
    if detector is not None and (not isinstance(detector, dict) or set(detector) - {'model_path', 'model_sha256', 'score_threshold'}):
        raise ValueError('Unsupported private detector configuration')
    return deepcopy(value)


def external_destination(route):
    from urllib.parse import urlsplit
    if route.get('provider') in ('ollama', 'colibri'):
        from .loopback_http import validate_loopback_endpoint
        validate_loopback_endpoint(route.get('endpoint'))
        return False
    if route.get('provider') == 'claude_cli':
        return True
    return urlsplit(route.get('base_url', '')).hostname not in ('localhost', '127.0.0.1', '::1')


def configuration_holds(config):
    value = settings(config)
    holds = []
    if value.get('deployment_external') is not True:
        holds.append('Deployment policy does not allow external AI.')
    if value.get('workspace_external') is not True or config.get('host_public_workspace') is not True:
        holds.append('Workspace policy does not allow external AI.')
    if not value.get('vault_root') or not value.get('detector'):
        holds.append('External AI needs a private local vault and pinned local detector.')
    return holds


def run_privacy_status(config, board=None):
    holds = configuration_holds(config)
    gapped = private_project(config, board)
    return {'default': default_privacy_mode(config, board), 'private': gapped, 'air_gapped': gapped, 'modes': [
        {'id': 'open', 'label': 'Outside AI allowed', 'available': not gapped},
        {'id': 'local-only', 'label': 'Local only (privacy mode)', 'available': True},
        {'id': 'sanitized-external', 'label': 'Sanitized external AI', 'available': not holds and not gapped}],
        'note': ('Privacy mode is on: this project\'s data stays on your machines.' if gapped else
                 'Outside AI is allowed for this project; every cloud call goes through Presidio first.'
                 if cloud_filter_configured(config) else
                 'Outside AI is allowed for this project, but Presidio is not set up, so cloud calls are held.'),
        'cloud_filter': 'presidio' if cloud_filter_configured(config) else None,
        'detector_readiness': 'UNPROBED'}


def request_privacy_holds(config, rooms, mode, board=None):
    from .models import room_model_route
    mode = privacy_mode(mode)
    if mode == 'open':
        if private_project(config, board):
            return ['This project is in privacy mode: choose Local only, or turn privacy mode off for it.']
        if cloud_filter_configured(config):
            return []
        cloud = [room for room in rooms if not room.get('station_id')
                 and external_destination(config['models'].get(room_model_route(room)[0], {}))]
        return [f"{room.get('label') or room['id']}: Presidio is not set up, so this cloud room is held." for room in cloud]
    holds = []
    for room in rooms:
        if room.get('station_id'):
            continue
        alias, _role = room_model_route(room)
        route = config['models'].get(alias, {})
        if not external_destination(route):
            continue
        label = room.get('label') or room['id']
        if mode == 'local-only':
            holds.append(f'{label}: this run is local only; choose an internal route or explicitly allow sanitized external AI.')
        else:
            holds.extend(f'{label}: {message}' for message in configuration_holds(config))
    return holds


def binding_identity(config):
    value = settings(config)
    identity = {'schema': 'run-privacy-binding-v1', 'default': 'local-only',
                'configuration_sha256': hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()}
    if value.get('detector'):
        failed = False
        try:
            from dsh.presidio_runtime import detector_status
        except ImportError:
            failed = True
        identity['detector'] = {'ready': False, 'code': 'PRIVACY_KERNEL_UNAVAILABLE'} if failed else detector_status(value['detector'])
    return identity


def bind_request_job(service, context, job_id):
    if not context:
        return
    record = service.requests.get(context['request_id'])
    if record.get('job_id') not in (None, job_id):
        raise ValueError('Request privacy authority already belongs to another job')
    if record.get('qualification_binding') != context:
        raise ValueError('Request privacy binding changed before queue admission')
    record['job_id'] = job_id
    service.requests._write(record)


def _bound_record(service, job_id, card, alias):
    from .room_qualification import _materialization, _assignments, _DRAFT_FIELDS, _digest
    job = service.store.get_job(job_id)
    metadata = job.payload.get('metadata') or {}
    context = metadata.get('qualification_binding') or {}
    if context.get('schema') != 'request-smoke-context-v1':
        raise ValueError('External AI requires trusted request privacy custody')
    record = service.requests.get(context.get('request_id'))
    if (record.get('job_id') != job_id or record.get('qualification_binding') != context
            or privacy_mode(record.get('privacy_mode')) != privacy_mode(context.get('privacy_mode'))):
        raise ValueError('External AI request/job privacy binding differs')
    if record.get('mode') != metadata.get('execution_purpose') or context.get('purpose') != record.get('mode'):
        raise ValueError('External AI execution purpose differs from its request')
    paths = job.payload['card_paths']
    if str(Path(card.card_path).resolve()) not in [str(Path(path).resolve()) for path in paths]:
        raise ValueError('External AI room belongs to another job')
    if (metadata.get('room_models') or {}).get(card.room_id) != alias:
        raise ValueError('External AI route differs from its admitted assignment')
    draft = service.designer.get(context['draft_id'])
    if _digest({field: draft.get(field) for field in _DRAFT_FIELDS}) != context.get('draft_fingerprint'):
        raise ValueError('External AI source draft changed after admission')
    assignments = _assignments(metadata.get('room_models'), metadata.get('room_souls'), metadata.get('room_modes'), metadata.get('room_stations'))
    if _materialization(paths, assignments) != context.get('materialization'):
        raise ValueError('External AI materialization changed after admission')
    return record


class _SerialDetector:
    def __init__(self, detector, lock):
        self.detector, self.lock = detector, lock

    @property
    def ready(self):
        return self.detector.ready

    @property
    def identity(self):
        return self.detector.identity

    def detect(self, text):
        with self.lock:
            return self.detector.detect(text)


def issue_worker_context(service, job_id, card, alias, attempt, classification, user_parts=None):
    """Read the particular job each call; never keep mutable current-run consent."""
    record = _bound_record(service, job_id, card, alias)
    if privacy_mode(record.get('privacy_mode')) == 'open':
        board = service.dungeon_map.read_board(record['board_id']) if record.get('board_id') else None
        if private_project(service.config, board):
            raise ValueError('EXTERNAL_DENIED: this project is in privacy mode')
        from dsh.egress_guard import EgressPolicy
        from dsh.provider_egress import ArtifactEgress
        from .model_message import render_room_message
        detector = service.cloud_filter.detector()  # raises when Presidio is not ready: nothing is sent
        egress = ArtifactEgress(room_id=card.room_id, destination='external', policy=EgressPolicy(True, True, True, True),
            scope_id=f'{record["request_id"]}/{job_id}/{card.room_id}/{Path(attempt).name}',
            vault_root=service.cloud_filter.vault_root(), worker_root=Path(card.workspace_root), detector=detector,
            user_parts=user_parts, render_user=render_room_message if user_parts is not None else None)
        egress.open_project = True
        return egress
    if privacy_mode(record.get('privacy_mode')) != 'sanitized-external':
        raise ValueError('EXTERNAL_DENIED: this run is local only')
    holds = configuration_holds(service.config)
    if holds:
        raise ValueError(' '.join(holds))
    if classification != 'public':
        raise ValueError('External AI requires the pinned room permission')
    if service.config['models'][alias].get('provider') not in ('claude_cli', 'hermes'):
        raise ValueError('This provider has no integrated run privacy boundary')
    from .data_policy import descriptor_path
    descriptor = Path(card.workspace_root) / descriptor_path(card.room_id)
    # The materialization above pins this sealed descriptor; workers separately
    # verify the exact source/producer bytes before asking for authority.
    if not descriptor.is_file() or json.loads(descriptor.read_text()).get('classification') != 'public':
        raise ValueError('External AI requires an admitted public room descriptor')
    return issue_external_artifact_context(service, room_id=card.room_id,
        scope_id=f'{record["request_id"]}/{job_id}/{card.room_id}/{Path(attempt).name}',
        worker_root=Path(card.workspace_root), user_parts=user_parts)


def issue_external_artifact_context(service, *, room_id, scope_id, worker_root, user_parts=None):
    """Shared kernel adapter after a caller independently admits its public artifact turn."""
    holds = configuration_holds(service.config)
    if holds:
        raise ValueError(' '.join(holds))
    from .model_message import render_room_message
    value = settings(service.config)
    failed = False
    try:
        from dsh.egress_guard import EgressPolicy
        from dsh.presidio_runtime import create_detector
        from dsh.provider_egress import ArtifactEgress
    except ImportError:
        failed = True
    if failed:
        raise ValueError('PRIVACY_KERNEL_UNAVAILABLE')
    fingerprint = json.dumps(binding_identity(service.config), sort_keys=True)
    with service._privacy_lock:
        detector = service._privacy_detectors.get(fingerprint)
        if detector is None or not detector.ready:
            detector = _SerialDetector(create_detector(value['detector']), service._privacy_lock)
            service._privacy_detectors = {fingerprint: detector}
    return ArtifactEgress(room_id=room_id, destination='external', policy=EgressPolicy(True, True, True, True),
        scope_id=scope_id, vault_root=Path(value['vault_root']), worker_root=worker_root,
        detector=detector, user_parts=user_parts, render_user=render_room_message if user_parts is not None else None)
