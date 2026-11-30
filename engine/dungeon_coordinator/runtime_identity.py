"""Read-only identity of the actual executor behind mutable local model/image tags."""
from copy import deepcopy
import hashlib
import json
import re
import subprocess
from .loopback_http import urlopen, validate_loopback_endpoint

from .models import MODEL_OPTIONS, PACKAGE, soul, route_inference_enabled, room_model_route
from .stations import get_station
from .kernel_identity import kernel_execution_identity

_SHA = re.compile(r'[a-f0-9]{64}')


def _digest(value):
    text = str(value or '').removeprefix('sha256:')
    if not _SHA.fullmatch(text):
        raise ValueError('Executor did not expose a complete SHA256 identity')
    return text


def _docker_value(args):
    try:
        proc = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=3, check=False)
    except subprocess.TimeoutExpired as error:
        raise ValueError('Docker runtime identity lookup timed out') from error
    if proc.returncode:
        raise ValueError('Docker runtime identity unavailable')
    return proc.stdout.strip()


def docker_identity(config):
    context = _docker_value(['context', 'show'])
    if config.get('docker_context') and context != config['docker_context']:
        raise ValueError('Active Docker context differs from the configured runner')
    image = config['docker_image']
    digest = _digest(_docker_value(['image', 'inspect', image, '--format', '{{.Id}}']))
    return {'docker_context': context, 'docker_image_id': 'sha256:' + digest}


def _colibri_identity(route, alias, role):
    """What a Colibri server reports about the model it serves. It exposes no weight digest, so this pins the
    served description (not its start time) and says plainly that the weights themselves are not verified."""
    validate_loopback_endpoint(route['endpoint'])
    with urlopen(route['endpoint'] + '/v1/models', timeout=3) as response:
        raw = response.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError('Model identity catalogue exceeds its limit')
    matches = [item for item in json.loads(raw)['data'] if item.get('id') == route['model']]
    if len(matches) != 1:
        raise ValueError('Configured model version is unavailable or ambiguous')
    described = {key: matches[0].get(key) for key in ('id', 'owned_by', 'context_length', 'max_model_len',
                                                      'capabilities', 'input_modalities')}
    return {'kind': 'model', 'alias': alias, 'provider': 'colibri', 'model': route['model'],
            'digest': hashlib.sha256(json.dumps(described, sort_keys=True).encode()).hexdigest(),
            'weights_verified': False, 'soul_sha256': hashlib.sha256(soul(role).encode()).hexdigest(),
            'options': dict(MODEL_OPTIONS)}


def model_identity(config, alias, role):
    route = config['models'][alias]
    if not route_inference_enabled(route):
        raise ValueError('Inference disabled by owner hardware policy: ' + alias)
    if route['provider'] == 'colibri':
        return _colibri_identity(route, alias, role)
    if route['provider'] != 'ollama':
        raise ValueError('Model identity requires an explicit loopback Ollama route')
    validate_loopback_endpoint(route['endpoint'])
    with urlopen(route['endpoint'] + '/api/tags', timeout=3) as response:
        raw = response.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError('Model identity catalogue exceeds its limit')
    models = json.loads(raw)['models']
    matches = [item for item in models if item.get('name') == route['model']]
    if len(matches) != 1:
        raise ValueError('Configured model version is unavailable or ambiguous')
    return {'kind': 'model', 'alias': alias, 'provider': 'ollama', 'model': route['model'],
            'digest': _digest(matches[0].get('digest')), 'soul_sha256': hashlib.sha256(soul(role).encode()).hexdigest(),
            'options': dict(MODEL_OPTIONS)}


_REGISTRY_START = b"\nSTATIONS: dict[str, dict[str, Any]] = {\n"
_REGISTRY_END = b"\n}\n"


def stations_code_only(raw):
    """stations.py without the entries of its registry of script rooms. Each script room's own fingerprint
    already holds its script's bytes and its files, so another module's entries say nothing about this one.
    When the registry cannot be found exactly once, the whole file is returned: strict is the fallback."""
    if raw.count(_REGISTRY_START) != 1:
        return raw
    start = raw.index(_REGISTRY_START) + len(_REGISTRY_START)
    end = raw.find(_REGISTRY_END, start - 1)
    if end < 0:
        return raw
    return raw[:start] + raw[end + 1:]


def _harness_bytes(service, name):
    raw = (PACKAGE / name).read_bytes()
    if name == 'stations.py' and (getattr(service, 'config', None) or {}).get('harness_identity') == 'stations_code_only':
        return stations_code_only(raw)
    return raw


def _board_runtime(service):
    code = {name: hashlib.sha256(_harness_bytes(service, name)).hexdigest()
            for name in ('models.py', 'worker.py', 'sandbox.py', 'scoped_io.py', 'dungeon_map.py',
                         'level_compiler.py', 'designer.py', 'stations.py', 'declarative_gates.py', 'lock_library.py', 'room_readiness.py', 'code_preflight.py',
                         'runtime_identity.py', 'kernel_identity.py', 'linter_stations.py', 'station_scripts/archify_render.py', 'loopback_http.py', 'model_routes.py', 'native_cli_models.py', 'artifact_protocol.py', 'artifact_shapes.py', 'data_policy.py', 'run_privacy.py', 'model_message.py', 'provider_privacy.py')}
    code['level_exit_artifact_copy'] = get_station('artifact-copy')['sha256']
    config = dict(service.config)
    backend = getattr(getattr(service, 'runner', None), 'backend', None)
    config['docker_image'] = getattr(backend, 'image', config['docker_image'])
    from .run_privacy import binding_identity
    return {'schema': 'dungeon-runtime-v1', **docker_identity(config), 'harness': code,
            'privacy': binding_identity(config),
            'kernel': kernel_execution_identity(config['kernel_root'])}


_RECENT_BOARD = {}
_RECENT_LOCK = __import__('threading').Lock()


def _board_runtime_recent(service):
    """The board-wide identity, reused for runtime_identity_ttl_seconds when the owner has set that."""
    import time
    ttl = service.config.get('runtime_identity_ttl_seconds', 0)
    if type(ttl) not in (int, float) or not 0 < ttl <= 60:
        return _board_runtime(service)
    key = str(service.config.get('runtime_root'))
    with _RECENT_LOCK:
        kept = _RECENT_BOARD.get(key)
        if kept is not None and time.monotonic() - kept[0] < ttl:
            return deepcopy(kept[1])
        value = _board_runtime(service)
        _RECENT_BOARD[key] = (time.monotonic(), value)
        return deepcopy(value)


def _executor_identity(service, room):
    """What would run this one room: its script, or its model and role."""
    station = room.get('station_id')
    if station:
        executor = {'kind': 'station', 'station_id': station, 'sha256': get_station(station)['sha256']}
    else:
        alias, role = room_model_route(room)
        kind = service.config['models'].get(alias, {}).get('provider')
        host_route = kind in ('hermes', 'claude_cli')
        admission = getattr(getattr(service, 'models', None), 'requires_public_classification', lambda _alias: False)
        if bool(admission(alias)) != host_route:
            raise ValueError('Configured model route differs from the active host adapter; restart with matching configuration')
        if host_route:
            provider = getattr(service.models, 'identity', None)
            if not callable(provider):
                raise ValueError('Public model identity requires the explicit owning adapter')
            executor = provider(alias, role)
            if not isinstance(executor, dict) or executor.get('kind') != ('cli_model' if kind == 'claude_cli' else 'host_model'):
                raise ValueError('Public executor identity is unavailable')
        else:
            executor = model_identity(service.config, alias, role)
    return executor


def execution_runtime_identity(service, room, shared=None):
    """Identity of what would run this room. ``shared`` lets one board capture compute the
    board-wide part (Docker, harness code, privacy, kernel) once instead of once per room."""
    provider = getattr(service, 'runtime_identity', None)
    if provider is not None:
        return deepcopy(provider(room))
    if shared is None:
        executor = _executor_identity(service, room)
    else:  # one capture of a level: rooms run by the same script, or the same model and role, share one answer
        station = room.get('station_id')
        same = json.dumps(['station', station] if station else ['model', *room_model_route(room)], default=str)
        kept = shared.setdefault('executors', {})
        if same not in kept:
            kept[same] = _executor_identity(service, room)
        executor = deepcopy(kept[same])
    if shared is None:
        board = _board_runtime_recent(service)
    elif 'error' in shared:
        raise shared['error']
    elif 'value' in shared:
        board = shared['value']
    else:
        try:
            board = shared['value'] = _board_runtime(service)
        except (ValueError, OSError, KeyError, TypeError) as error:
            shared['error'] = error
            raise
    return {**deepcopy(board), 'executor': executor}
