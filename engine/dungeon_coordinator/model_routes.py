"""Explicit optional native CLI dispatch alongside existing local/host adapters."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import threading

from .native_cli_models import ClaudeCLITextModel

_CLI_KEYS = {'provider', 'inference_enabled', 'executable', 'sha256', 'version', 'config_dir',
             'scratch_root', 'model', 'timeout_seconds', 'max_output_tokens', 'max_budget_usd'}


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def validate_cli_route(route):
    required = {'provider', 'executable', 'sha256', 'version', 'config_dir', 'scratch_root', 'model'}
    if (not isinstance(route, dict) or set(route) - _CLI_KEYS or not required.issubset(route)
            or route.get('provider') != 'claude_cli'):
        raise ValueError('Claude CLI route has unsupported configuration fields')
    if type(route.get('inference_enabled', False)) is not bool:
        raise ValueError('Claude CLI inference_enabled must be a boolean')
    if any(not isinstance(route[key], str) or not Path(route[key]).is_absolute() for key in ('executable', 'config_dir', 'scratch_root')):
        raise ValueError('Claude CLI paths must be explicit absolute paths')
    model = ClaudeCLITextModel(route, authorize=lambda **_context: None)
    model.identity()


def configured_models(config, models=None):
    if isinstance(models, ConfiguredModels):
        return models
    cli = {alias: route for alias, route in config['models'].items() if route.get('provider') == 'claude_cli'}
    if not cli:
        if models is not None:
            return models
        from .models import LocalModels
        return LocalModels(config)
    return ConfiguredModels(config, cli, models)


class ConfiguredModels:
    def __init__(self, config, cli, delegate=None):
        self.config = deepcopy(config)
        self.cli = {}
        self.slots = threading.BoundedSemaphore(2)
        for alias, route in cli.items():
            validate_cli_route(route)
            self.cli[alias] = ClaudeCLITextModel(route, authorize=self._authorize)
        others = {alias: route for alias, route in config['models'].items() if alias not in cli}
        if delegate is None and others:
            if any(route.get('provider') not in ('ollama', 'colibri') for route in others.values()):
                raise ValueError('Nonlocal model routes require their explicit owning host adapter')
            from .models import LocalModels
            delegate = LocalModels({**config, 'models': others})
        self.delegate = delegate

    def _authorize(self, *, room_id, data_classification):
        if self.config.get('host_public_workspace') is not True or data_classification != 'public':
            raise ValueError('Claude CLI requires owner public-workspace opt-in and a pinned public room')
        return {'workspace_public_opt_in': True, 'data_classification': 'public', 'room_id': room_id,
                'owner_profile_id': 'native-os-owner:' + str(os.getuid())}

    def requires_public_classification(self, alias):
        if alias in self.cli:
            return True
        if alias not in self.config['models']:
            raise ValueError('Unknown configured model alias')
        return bool(getattr(self.delegate, 'requires_public_classification', lambda _alias: False)(alias))

    def requires_room_identity(self, alias):
        return alias in self.cli

    def requires_privacy_context(self, alias):
        return alias in self.cli or bool(getattr(self.delegate, 'requires_privacy_context', lambda _alias: False)(alias))

    def identity(self, alias, role='room-worker'):
        if alias not in self.cli:
            return self.delegate.identity(alias, role)
        route = self.config['models'][alias]
        if route.get('inference_enabled') is not True:
            raise ValueError('Claude CLI inference is disabled')
        value = self.cli[alias].identity(role)
        value.update(schema='dungeon-cli-route-v1', alias=alias, inference_enabled=True,
                     host_public_workspace=self.config.get('host_public_workspace') is True,
                     data_policy='public_only', immutable_weights=False,
                     adapter_sha256=hashlib.sha256(Path(__file__).with_name('native_cli_models.py').read_bytes()).hexdigest(),
                     routing_adapter_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                     route_policy_sha256=_hash({'route': route, 'public_workspace': self.config.get('host_public_workspace') is True}))
        return value

    def available(self):
        rows = self.delegate.available() if self.delegate is not None else []
        for alias in sorted(self.cli):
            route = self.config['models'][alias]
            permitted = route.get('inference_enabled') is True and self.config.get('host_public_workspace') is True
            rows.append({'alias': alias, 'provider': 'claude_cli', 'model': route['model'],
                         'inference_enabled': route.get('inference_enabled', False), 'ready': False,
                         'permitted': permitted, 'probed': False,
                         'error': 'Native CLI metadata only; room test required' if permitted else 'Claude CLI disabled or workspace opt-in absent'})
        return rows

    def generate(self, alias, role, prompt, *, output_paths=(), response_schema=None,
                 context_options=None, output_shapes=None, data_classification=None, room_id=None, privacy_context=None):
        if alias not in self.cli:
            if self.delegate is None or alias not in self.config['models']:
                raise ValueError('Unknown configured model alias')
            options = {'output_paths': output_paths}
            for key, value in (('response_schema', response_schema), ('context_options', context_options), ('output_shapes', output_shapes)):
                if value is not None:
                    options[key] = value
            if self.requires_public_classification(alias):
                options['data_classification'] = data_classification
                if privacy_context is not None:
                    options['privacy_context'] = privacy_context
                if room_id is not None:
                    options['room_id'] = room_id
            return self.delegate.generate(alias, role, prompt, **options)
        if self.config['models'][alias].get('inference_enabled') is not True:
            raise ValueError('Claude CLI inference is disabled')
        if not output_paths or role not in ('room-worker', 'room-reviewer') or response_schema is not None or context_options is not None:
            raise ValueError('Claude CLI supports only sealed artifact model rooms; chat, Scout and planning are unsupported')
        from .models import MODEL_CAPACITY_WAIT_SECONDS
        if not self.slots.acquire(timeout=MODEL_CAPACITY_WAIT_SECONDS):
            raise ValueError('Claude CLI capacity wait expired; no model child was started')
        try:
            return self.cli[alias].generate(alias, role, prompt, output_paths=output_paths, output_shapes=output_shapes,
                                            room_id=room_id, data_classification=data_classification, privacy_context=privacy_context)
        finally:
            self.slots.release()
