"""Complete artifact-model content boundary; restore parsed JSON before gates."""
from dataclasses import dataclass, field
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from .egress_guard import EgressError, MAX_OUTPUT_BYTES, prepare_egress, rehydrate_egress


def source_identity():
    """Code identity only; does not initialize or claim detector readiness."""
    root = Path(__file__).resolve().parent
    return {'schema': 'artifact-egress-code-v1', 'state': 'AVAILABLE',
            'sources': {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                        for name in ('egress_guard.py', 'presidio_runtime.py', 'provider_egress.py')},
            'detector_readiness': 'UNPROBED', 'stable_private_logging_required': True}


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise EgressError('DUPLICATE_JSON_KEY')
        result[key] = value
    return result


def _constant(_value):
    raise EgressError('NONFINITE_JSON')


def _json(text):
    failed = False
    try:
        value = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except EgressError:
        raise
    except (ValueError, TypeError, RecursionError):
        failed = True
    if failed:
        raise EgressError('INVALID_PROVIDER_JSON')
    return value


def _pack_json(value, strings, *, inspect_numbers=False):
    nodes = [0]

    def slot(text, kind='text'):
        if len(strings) >= 64:
            raise EgressError('PROVIDER_STRING_LIMIT')
        key = str(len(strings))
        strings[key] = text
        return (kind, key)

    def pack(item, depth=0):
        nodes[0] += 1
        if nodes[0] > 1024 or depth > 24:
            raise EgressError('PROVIDER_JSON_LIMIT')
        if isinstance(item, str):
            return slot(item)
        if isinstance(item, list):
            return ('list', [pack(child, depth + 1) for child in item])
        if isinstance(item, dict):
            if any(not isinstance(key, str) for key in item):
                raise EgressError('INVALID_PROVIDER_SCHEMA')
            return ('dict', [(pack(key, depth + 1), pack(child, depth + 1)) for key, child in item.items()])
        if item is None or type(item) is bool:
            return ('scalar', item)
        if type(item) in (int, float):
            failed = False
            try:
                text = json.dumps(item, allow_nan=False)
            except ValueError:
                failed = True
            if failed:
                raise EgressError('NONFINITE_OR_OVERSIZED_NUMBER')
            return slot(text, 'number') if inspect_numbers else ('scalar', item)
        raise EgressError('INVALID_PROVIDER_SCHEMA')

    return pack(value)


def _unpack_json(recipe, restored):
    def unpack(item):
        kind, child = item
        if kind == 'text':
            return restored[child]
        if kind == 'number':
            # PII found in a numeric enum cannot become a transport/schema token.
            # Hold rather than send the original number or change its declared type.
            number = _json(restored[child])
            if type(number) not in (int, float):
                raise EgressError('INVALID_PROVIDER_SCHEMA_NUMBER')
            return number
        if kind == 'list':
            return [unpack(entry) for entry in child]
        if kind == 'dict':
            result = {}
            for key, entry in child:
                key = unpack(key)
                if key in result:
                    raise EgressError('KEY_COLLISION')
                result[key] = unpack(entry)
            return result
        return child

    return unpack(recipe)


def _restore_json(text, receipt, custody):
    failed = False
    try:
        valid = isinstance(text, str) and len(text.encode()) <= MAX_OUTPUT_BYTES
    except UnicodeError:
        failed = True
    if failed or not valid:
        raise EgressError('PROVIDER_OUTPUT_LIMIT')
    strings = {}
    recipe = _pack_json(_json(text), strings)
    # One custody/read/edit budget covers every JSON key and string value.
    restored = rehydrate_egress(strings, receipt=receipt, **custody)
    output = json.dumps(_unpack_json(recipe, restored), ensure_ascii=False, allow_nan=False)
    if len(output.encode()) > MAX_OUTPUT_BYTES:
        raise EgressError('PROVIDER_OUTPUT_LIMIT')
    return output


@dataclass(frozen=True)
class PreparedArtifactExchange:
    system: str = field(repr=False)
    user: str = field(repr=False)
    schema: dict = field(repr=False)
    _receipt: object = field(repr=False)
    _custody: dict = field(repr=False)
    _identity: dict = field(repr=False)

    @property
    def identity(self):
        return deepcopy(self._identity)

    def restore(self, text):
        if self._receipt is None:
            return text
        return _restore_json(text, self._receipt, self._custody)


class ArtifactEgress:
    """Host-created per-room authority, never constructed from model declarations.

    Route owners supply destination/policy and a run/attempt-specific scope.
    They must keep vendor logging stable and all provider content inside prepare.
    This object grants no network capability and never invokes the provider.
    """

    def __init__(self, *, room_id, destination, policy, scope_id, vault_root, worker_root, detector=None,
                 user_parts=None, render_user=None):
        if not isinstance(room_id, str) or not room_id or len(room_id) > 256:
            raise EgressError('INVALID_ROOM_SCOPE')
        self._room_id, self._destination, self._policy = room_id, destination, policy
        self._custody = {'scope_id': scope_id, 'vault_root': vault_root, 'worker_root': worker_root}
        self._detector = detector
        if (user_parts is None) != (render_user is None) or (render_user is not None and not callable(render_user)):
            raise EgressError('INVALID_USER_RECIPE')
        self._user_parts, self._render_user = deepcopy(user_parts), render_user

    def prepare(self, *, room_id, system, user, schema, destination=None, user_suffix=''):
        if room_id != self._room_id:
            raise EgressError('ROOM_SCOPE_MISMATCH')
        if destination is not None and destination != self._destination:
            raise EgressError('DESTINATION_SCOPE_MISMATCH')
        if not isinstance(system, str) or not isinstance(user, str) or not isinstance(schema, dict) or not isinstance(user_suffix, str):
            raise EgressError('INVALID_PROVIDER_CONTENT')
        strings = {'0': system, '1': user_suffix if self._render_user else user}
        user_recipe = None
        if self._render_user:
            if user != self._render_user(deepcopy(self._user_parts)) + user_suffix:
                raise EgressError('USER_RECIPE_SCOPE_MISMATCH')
            user_recipe = _pack_json(self._user_parts, strings, inspect_numbers=True)
        recipe = _pack_json(schema, strings, inspect_numbers=True)
        prepared = prepare_egress(strings,
            destination=self._destination, policy=self._policy, detector=self._detector, **self._custody)
        if set(prepared.payload) != set(strings):
            raise EgressError('INVALID_PROVIDER_STRING_INDEX')
        schema = _unpack_json(recipe, prepared.payload)
        user = (self._render_user(_unpack_json(user_recipe, prepared.payload)) + prepared.payload['1']
                if user_recipe is not None else prepared.payload['1'])
        identity = {'schema': 'artifact-egress-receipt-v1', 'code': source_identity(),
                    'destination': self._destination,
                    'detector': deepcopy(getattr(self._detector, 'identity', None)) if prepared.receipt else None,
                    'scope_sha256': prepared.receipt.scope_sha256 if prepared.receipt else None,
                    'vault_id': prepared.receipt.vault_id if prepared.receipt else None,
                    'vault_sha256': prepared.receipt.sha256 if prepared.receipt else None}
        return PreparedArtifactExchange(prepared.payload['0'], user, schema,
                                        prepared.receipt, dict(self._custody), identity)
