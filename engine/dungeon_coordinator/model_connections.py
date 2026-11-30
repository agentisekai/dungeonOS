"""Nonsecret configured engine choices; never probes providers or resolves credentials."""
import json
import re

from .loopback_http import urlopen, validate_loopback_endpoint
from .models import MODEL_OPTIONS, route_inference_enabled


def model_connections(config):
    defaults = {role: config.get(key, config['default_model']) for role, key in
                (('Worker', 'default_model'), ('Designer', 'designer_model'))}
    defaults['Front desk'] = config.get('fox_model') or config.get('owl_model') or config.get('jarvis_model') or config['default_model']
    connections = []
    for alias, route in sorted(config['models'].items(), key=lambda item: item[0].casefold()):
        enabled = route_inference_enabled(route)
        hosted = route.get('provider') in ('hermes', 'claude_cli')
        workspace = not hosted or config.get('host_public_workspace') is True
        state = 'Disabled' if not enabled else 'Workspace permission required' if not workspace else 'Permitted · unverified'
        connections.append({'alias': alias, 'model': route['model'], 'provider': route['provider'],
                            'inference_enabled': enabled, 'state': state, 'probed': False,
                            'default_for': [role for role, selected in defaults.items() if selected == alias],
                            'public_room_required': hosted,
                            'provider_label': 'Claude CLI · public text only' if route['provider'] == 'claude_cli' else route['provider']})
    return {'connections': connections, 'defaults': defaults, 'probed': False}


_CATALOGUE_LIMIT = 1024 * 1024
_DIGEST = re.compile(r'[0-9a-f]{64}')


def _ollama_models(endpoint, path):
    with urlopen(endpoint + path, timeout=3) as response:
        raw = response.read(_CATALOGUE_LIMIT + 1)
    if len(raw) > _CATALOGUE_LIMIT:
        raise ValueError('Ollama model list exceeds its size limit')
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get('models'), list):
        raise ValueError('Ollama did not return a model list')
    return [model for model in data['models'] if isinstance(model, dict)]


def _model_key(model):
    name, digest = model.get('name'), model.get('digest')
    if not isinstance(name, str) or not 0 < len(name) <= 256 or not isinstance(digest, str):
        return None
    digest = digest.removeprefix('sha256:')
    if not _DIGEST.fullmatch(digest):
        return None
    return name, digest


def _local_tag(model):
    name = model.get('name')
    size = model.get('size')
    return (isinstance(name, str) and 0 < len(name) <= 256 and type(size) is int and size > 0
            and not (model.get('remote_host') or model.get('remote_model'))
            and not name.casefold().endswith((':cloud', '-cloud')))


def _candidate(model, running, aliases, room_context):
    name, size = model['name'], model['size']
    context = running.get(_model_key(model))
    configured = aliases.get(name, {})
    return {
        'name': name,
        'bytes_on_disk': size,
        'loaded_context_tokens': context,
        'fits_room_context': context is not None and context >= room_context,
        'configured_aliases': sorted(configured, key=str.casefold),
        'enabled_aliases': sorted((alias for alias, enabled in configured.items() if enabled), key=str.casefold),
    }


def local_model_preflight(config, payload):
    """Inspect installed and loaded Ollama models without loading one or changing routes."""
    if set(payload) != {'alias'} or not isinstance(payload['alias'], str):
        raise ValueError('Choose a configured Ollama connection')
    route = config['models'].get(payload['alias'], {})
    if route.get('provider') != 'ollama':
        raise ValueError('Choose a configured Ollama connection')
    endpoint = validate_loopback_endpoint(route['endpoint'])
    try:
        installed = _ollama_models(endpoint, '/api/tags')
    except (OSError, ValueError):
        raise ValueError('Could not read installed models from the configured Ollama connection') from None
    try:
        active = _ollama_models(endpoint, '/api/ps')
        resident_check_available = True
    except (OSError, ValueError):
        active, resident_check_available = [], False

    running = {}
    for model in active:
        key, context = _model_key(model), model.get('context_length')
        if key is not None and type(context) is int and context > 0:
            running[key] = context
    aliases = {}
    for alias, other in config['models'].items():
        if other.get('provider') == 'ollama' and other.get('endpoint') == endpoint:
            aliases.setdefault(other['model'], {})[alias] = route_inference_enabled(other)
    room_context = MODEL_OPTIONS['num_ctx']
    choices = [_candidate(model, running, aliases, room_context) for model in installed if _local_tag(model)]
    choices.sort(key=lambda row: (not row['fits_room_context'], row['loaded_context_tokens'] is None,
                                  row['bytes_on_disk'], row['name'].casefold()))
    return {'room_context_tokens': room_context, 'resident_check_available': resident_check_available,
            'models': choices}
