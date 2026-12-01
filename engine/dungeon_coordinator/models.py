"""Explicit local inference routes and new-plan souls, with no inherited plugins."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import time
import threading
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request

from .loopback_http import urlopen, validate_loopback_endpoint

from .artifact_protocol import ARTIFACT_INSTRUCTION, ArtifactProtocolError, artifact_schema, normalize_artifacts

PACKAGE = Path(__file__).resolve().parent
SOULS = {'fox', 'owl', 'jarvis', 'room-worker', 'room-reviewer', 'dungeon-designer', 'goldfish-reviewer'}
MODEL_OPTIONS = {'temperature': 0, 'seed': 0, 'num_ctx': 4096, 'num_predict': 2048}
MODEL_CAPACITY_WAIT_SECONDS = 180


def room_model_route(room):
    """Tier chooses capacity; the worker soul remains independent of model size."""
    alias = room.get('model', 'local-reviewer' if room.get('model_tier') == 'player_2' else 'local-worker')
    role = room.get('soul', 'room-worker')
    if not isinstance(alias, str) or not alias.strip():
        raise ValueError('Room model must name an explicit configured alias')
    if role not in ('room-worker', 'room-reviewer'):
        raise ValueError('Model rooms require a room-worker or room-reviewer soul')
    return alias, role


def route_inference_enabled(route):
    enabled = route.get('inference_enabled', route.get('provider') != 'claude_cli')
    if type(enabled) is not bool:
        raise ValueError('Model route inference_enabled must be a boolean')
    return enabled


def inference_route_status(config):
    """Describe configured permission without probing models, providers or keys."""
    routes = {alias: route for alias, route in config['models'].items() if route.get('provider') in ('hermes', 'claude_cli')}
    opted_in = config.get('host_public_workspace') is True
    enabled = sorted(alias for alias, route in routes.items() if opted_in and route.get('inference_enabled') is True)
    remote = [alias for alias in enabled
              if routes[alias].get('provider') == 'claude_cli' or urlparse(routes[alias].get('base_url', '')).hostname not in ('localhost', '127.0.0.1', '::1')]
    label = ('Hosted routes permitted · unprobed' if enabled else
             'Hosted routes configured · disabled' if routes else 'Local routes only')
    return {'configured_host_aliases': sorted(routes), 'permitted_host_aliases': enabled,
            'permitted_remote_aliases': remote, 'public_workspace': opted_in,
            'provider_readiness': 'UNPROBED' if routes else 'NOT_APPLICABLE',
            'room_public_permission_required': bool(routes), 'label': label}


def planning_options(value, role, schema, output_paths):
    if value is None:
        return dict(MODEL_OPTIONS)
    if role != 'dungeon-designer' or schema is None or output_paths:
        raise ValueError('Expanded context is available only for structured source planning')
    if not isinstance(value, dict) or set(value) != {'num_ctx', 'num_predict'}:
        raise ValueError('Planning context needs explicit context and response limits')
    context, response = value['num_ctx'], value['num_predict']
    if type(context) is not int or type(response) is not int or not 4096 <= context <= 32768 or not 128 <= response <= 4096 or response + 2048 > context:
        raise ValueError('Planning context exceeds its bounded profile')
    return {**MODEL_OPTIONS, **value}


def _route_options(route):
    """A route's own context and answer allowance, inside fixed bounds; anything else is ignored."""
    value = route.get('options')
    if not isinstance(value, dict):
        return {}
    context, answer = value.get('num_ctx'), value.get('num_predict')
    if (type(context) is not int or type(answer) is not int or not 4096 <= context <= 32768
            or not 256 <= answer <= 8192 or answer * 2 > context):
        return {}
    return {'num_ctx': context, 'num_predict': answer}


LOCAL_PROVIDERS = ('ollama', 'colibri')


def local_model_names(route):
    """Names the local server says it can serve right now."""
    if route.get('provider') == 'colibri':
        with urlopen(route['endpoint'] + '/v1/models', timeout=3) as response:
            return {m['id'] for m in json.load(response)['data']}
    with urlopen(route['endpoint'] + '/api/tags', timeout=3) as response:
        return {m['name'] for m in json.load(response)['models']}


def plain_answer(text, *, json_expected):
    """A Colibri answer without its thinking block or markdown fence. Colibri cannot force an answer shape
    for every engine, so a JSON answer is cut to its outermost object and then validated like any other."""
    cleaned = re.sub(r'(?s)<think>.*?</think>', '', str(text)).strip()
    if not json_expected:
        return cleaned
    fenced = re.search(r'(?s)```(?:json)?\s*(.*?)```', cleaned)
    if fenced:
        cleaned = fenced.group(1).strip()
    start, end = cleaned.find('{'), cleaned.rfind('}')
    return cleaned[start:end + 1] if 0 <= start < end else cleaned


_START_LOCK = threading.Lock()


def ensure_started(route):
    """Wake an overflow model that is switched off until needed (owner, 2026-11-28: start it on demand).

    Only for a route that declares start_command, which is owner configuration and is run as given, without
    a shell. The command decides whether starting is allowed (for example: not while that machine is busy with other work on that
    machine) and prints its reason; a refusal stops the step up with that reason. Returns True if it had to
    start the model.
    """
    command = route.get('start_command')
    if not command:
        return False
    with _START_LOCK:
        try:
            if route['model'] in local_model_names(route):
                return False
        except (OSError, ValueError, KeyError):
            pass
        try:
            done = subprocess.run(list(command), capture_output=True, timeout=int(route.get('start_wait_seconds', 120)), check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ValueError('Overflow model could not be started: ' + type(error).__name__) from None
        said = (done.stdout or done.stderr or b'').decode('utf-8', errors='replace').strip().splitlines()
        if done.returncode != 0:
            raise ValueError((said[-1] if said else 'Overflow model was not started')[:300])
        try:
            if route['model'] in local_model_names(route):
                return True
        except (OSError, ValueError, KeyError):
            pass
        raise ValueError('Overflow model was started but is not answering')


def _validate_local_route(route):
    if route['provider'] not in LOCAL_PROVIDERS:
        raise ValueError('This release supports only explicit loopback Ollama routes')
    command, wait = route.get('start_command'), route.get('start_wait_seconds', 120)
    if command is not None and (route['provider'] != 'colibri' or not isinstance(command, list) or not 1 <= len(command) <= 12
                                or any(not isinstance(part, str) or not part or len(part) > 400 for part in command)):
        raise ValueError('start_command must be a short list of words on a Colibri route')
    if type(wait) is not int or not 10 <= wait <= 300:
        raise ValueError('start_wait_seconds must be a whole number from 10 to 300')
    try:
        validate_loopback_endpoint(route['endpoint'])
    except ValueError:
        raise ValueError('This release supports only explicit loopback Ollama routes') from None


def load_config(path: str | Path | None = None, *, host_route_validator=None) -> dict[str, Any]:
    from .kernel_bootstrap import configure_kernel, require_fast_mount

    config_path = Path(path if path is not None else PACKAGE / 'runner_config.json').resolve()
    config = json.loads(config_path.read_text())
    from .run_privacy import settings
    settings(config)
    from .research_lookup import research_source_settings
    research_source_settings(config)
    from .queue_lanes import worker_lane_count
    config['max_concurrent_dungeons'] = worker_lane_count(config)
    if path is not None:
        config.setdefault('approved_work_roots', [])
        config.setdefault('phase_catalog_roots', [])
    paths = []
    for key in ('kernel_root', 'runtime_root', 'colima_home'):
        if key not in config and key == 'colima_home':
            continue
        value = Path(config[key])
        value = value if value.is_absolute() else config_path.parent / value
        require_fast_mount([value])
        config[key] = str(value.resolve())
        paths.append(config[key])
    for key in ('phase_catalog_roots', 'approved_work_roots'):
        if key not in config:
            continue
        if not isinstance(config[key], list) or any(not isinstance(value, str) or not value.strip() for value in config[key]):
            raise ValueError(key + ' must be a list of nonempty paths')
        roots = [Path(value) for value in config[key]]
        roots = [value if value.is_absolute() else config_path.parent / value for value in roots]
        require_fast_mount(roots)
        config[key] = [str(value.resolve()) for value in roots]
        paths.extend(config[key])
    require_fast_mount(paths)
    if not config['models'] or config['default_model'] not in config['models']:
        raise ValueError('Missing default model')
    for route in config['models'].values():
        route_inference_enabled(route)
        if route.get('provider') == 'claude_cli':
            from .model_routes import validate_cli_route
            route.setdefault('inference_enabled', False)
            validate_cli_route(route)
            continue
        if route.get('provider') == 'hermes':
            if host_route_validator is None:
                raise ValueError('Hermes model routes require the explicit --hermes-models host adapter')
            host_route_validator(route)
            continue
        _validate_local_route(route)
    escalation = config.get('room_escalation', {})
    if (not isinstance(escalation, dict) or any(
            alias not in config['models'] or not isinstance(steps, list) or not 1 <= len(steps) <= 3
            or any(not isinstance(step, str) or step not in config['models'] or step == alias for step in steps)
            or len(set(steps)) != len(steps) for alias, steps in escalation.items())):
        raise ValueError('room_escalation must map a model alias to one to three other configured aliases')
    configure_kernel(config['kernel_root'])
    return config


LEGACY_SOULS = {'jarvis': 'fox', 'owl': 'fox'}  # the front desk was Jarvis before 2026-11-26 and Owl before 2026-11-28


def front_desk_model(config) -> str:
    """The front-desk (Fox) model alias; the older jarvis_model setting still works."""
    return config.get('fox_model') or config.get('owl_model') or config.get('jarvis_model') or config['default_model']


def soul(name: str) -> str:
    if name not in SOULS:
        raise ValueError('Unknown Dungeon OS soul')
    name = LEGACY_SOULS.get(name, name)
    return (PACKAGE / 'souls' / (name + '.md')).read_text()


class LocalModels:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        at_once = config.get('model_calls_at_once', 2)
        self._slots = threading.BoundedSemaphore(at_once if type(at_once) is int and 1 <= at_once <= 8 else 2)

    def available(self) -> list[dict[str, Any]]:
        result = []
        for alias, route in self.config['models'].items():
            enabled = route_inference_enabled(route)
            if not enabled:
                result.append({'alias': alias, **route, 'inference_enabled': False, 'ready': False,
                               'error': 'Inference disabled by owner hardware policy'})
                continue
            try:
                ready = route['model'] in local_model_names(route)
                error = '' if ready else 'Configured model is not installed'
            except (OSError, ValueError, KeyError) as exc:
                ready, error = False, type(exc).__name__
            result.append({'alias': alias, **route, 'inference_enabled': enabled, 'ready': ready, 'error': error})
        return result

    def generate(self, alias: str, role: str, prompt: str, *, output_paths: tuple[str, ...] = (), response_schema: dict[str, Any] | None = None, context_options: dict[str, int] | None = None, output_shapes: dict[str, Any] | None = None) -> dict[str, Any]:
        route = self.config['models'][alias]
        if not route_inference_enabled(route):
            raise ValueError('Inference disabled by owner hardware policy: ' + alias)
        if output_paths and response_schema is not None:
            raise ValueError('Choose file output or a structured planning response')
        if output_shapes is not None and not output_paths:
            raise ValueError('Output shapes require declared artifact outputs')
        schema = response_schema
        if output_paths:
            schema = artifact_schema(output_paths, output_shapes)
            prompt += ARTIFACT_INSTRUCTION
        options = planning_options(context_options, role, response_schema, output_paths)
        if route.get('provider') == 'colibri':
            return self._generate_colibri(alias, role, route, prompt, schema, options, output_paths, output_shapes)
        payload = {'model': route['model'], 'messages': [{'role':'system', 'content':soul(role) + (ARTIFACT_INSTRUCTION if output_paths else '')}, {'role':'user', 'content':prompt}], 'stream': False,
                   'keep_alive': route.get('keep_alive') or self.config.get('model_keep_alive') or '5m', 'options': options}
        if schema:
            payload['format'] = schema
            # A thinking model otherwise spends the whole response limit on reasoning and returns an
            # empty answer (seen 2026-11-28: Ornith 9B, 2048 tokens of thinking, 0 bytes of answer).
            payload['think'] = False
        payload['options'] = {**payload['options'], **_route_options(route)}
        if route.get('think') in ('low', 'medium', 'high', True, False) and 'think' in route:
            payload['think'] = route['think']  # a reasoning model's thinking shares the answer allowance
        req = Request(route['endpoint'] + '/api/chat', data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json'}, method='POST')
        start = time.monotonic()
        if not self._slots.acquire(timeout=MODEL_CAPACITY_WAIT_SECONDS):
            raise ValueError('Local model capacity wait expired; no model request was sent')
        try:
            with urlopen(req, timeout=180) as response:
                raw = response.read(1024 * 1024 + 1)
        finally:
            self._slots.release()
        if len(raw) > 1024 * 1024:
            raise ValueError('Model response exceeds limit')
        answer = json.loads(raw)
        if not answer.get('done'):
            raise ValueError('Model did not finish its response')
        text = answer['message']['content']
        diagnostic = {}
        usage = {'input_tokens': answer.get('prompt_eval_count'), 'output_tokens': answer.get('eval_count')}
        if output_paths:
            try:
                text, receipt = normalize_artifacts(text, output_paths, output_shapes)
            except ArtifactProtocolError as error:
                error.model_usage = usage
                raise
            diagnostic['artifact_response'] = receipt
        return {'model': route['model'], 'alias': alias, 'soul': role, 'text': text,
                'latency_ms': round((time.monotonic() - start) * 1000, 1),
                **usage,
                'context_options': dict(payload['options']), **diagnostic}

    def _generate_colibri(self, alias, role, route, prompt, schema, options, output_paths, output_shapes):
        """One room or planning answer from a local Colibri server (OpenAI-style chat).

        Colibri is the overflow tier: models too big for the card. Its engines do not all accept a forced
        answer shape, so the required shape is written into the request and the answer is validated afterwards
        by the same artifact checks as any other model.
        """
        ensure_started(route)
        if schema:
            prompt += ('\nReturn exactly one JSON object and nothing else. It must match this JSON Schema:\n'
                       + json.dumps(schema, sort_keys=True))
        payload = {'model': route['model'], 'stream': False, 'temperature': options['temperature'],
                   'max_tokens': options['num_predict'],
                   'messages': [{'role': 'system', 'content': soul(role) + (ARTIFACT_INSTRUCTION if output_paths else '')},
                                {'role': 'user', 'content': prompt}]}
        req = Request(route['endpoint'] + '/v1/chat/completions', data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json'}, method='POST')
        start = time.monotonic()
        if not self._slots.acquire(timeout=MODEL_CAPACITY_WAIT_SECONDS):
            raise ValueError('Local model capacity wait expired; no model request was sent')
        try:
            with urlopen(req, timeout=int(route.get('timeout_seconds', 180))) as response:
                raw = response.read(1024 * 1024 + 1)
        finally:
            self._slots.release()
        if len(raw) > 1024 * 1024:
            raise ValueError('Model response exceeds limit')
        answer = json.loads(raw)
        choice = (answer.get('choices') or [{}])[0]
        if choice.get('finish_reason') != 'stop':
            raise ValueError('Model did not finish its response')
        text = plain_answer((choice.get('message') or {}).get('content') or '', json_expected=bool(schema))
        diagnostic = {}
        if output_paths:
            text, receipt = normalize_artifacts(text, output_paths, output_shapes)
            diagnostic['artifact_response'] = receipt
        usage = answer.get('usage') or {}
        return {'model': route['model'], 'alias': alias, 'soul': role, 'text': text,
                'latency_ms': round((time.monotonic() - start) * 1000, 1),
                'input_tokens': usage.get('prompt_tokens'), 'output_tokens': usage.get('completion_tokens'),
                'context_options': dict(options), **diagnostic}
