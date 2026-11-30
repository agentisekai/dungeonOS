"""Value-free output shapes from pinned acceptance contracts, never answer values."""
import hashlib
import json
from pathlib import Path
import re

_JSON_TYPES = {dict: 'object', list: 'array', str: 'string', int: 'integer',
               float: 'number', bool: 'boolean', type(None): 'null'}


def output_shapes(checks, outputs):
    shapes = {}
    for path in outputs:
        selected = [check for check in checks if check.get('path') == path]
        if not path.lower().endswith('.json') or len(selected) != 1:
            continue
        check = selected[0]
        expected = check.get('expected')
        kind = check.get('kind')
        if kind == 'json_equals':
            shape = {'type': _JSON_TYPES[type(expected)]}
            fields = None  # Object keys can themselves be independent expected answers.
        elif kind == 'json_required_keys':
            shape, fields = {'type': 'object'}, list(expected)
        elif kind in ('json_subset', 'json_forbidden_keys'):
            shape, fields = {'type': 'object'}, None
        elif kind == 'json_one_of' and isinstance(expected, dict) and isinstance(expected.get('key'), str):
            # A layered lock: the file is an object holding the answer field. Without this hint a small
            # model returned the whole file as a quoted string (seen 2026-11-28, Ornith 9B, 19 tries).
            shape, fields = {'type': 'object'}, [expected['key']]
        elif kind == 'json_type_map' and isinstance(expected, dict):
            shape, fields = {'type': 'object'}, list(expected)
        elif kind.startswith('json_') and isinstance(expected, dict) and isinstance(expected.get('array_key'), str):
            # Locks that walk a named array (graph, evidence, counted-array locks) imply an object root
            # holding that array; say so, or a small model returns the file as a quoted string.
            shape, fields = {'type': 'object', 'arrays': [expected['array_key']]}, [expected['array_key']]
        elif isinstance(kind, str) and kind.startswith('json_') and isinstance(expected, dict):
            # Any other lock that reads named fields implies an object root; name the field that must
            # be there when the lock says which one it is.
            named = next((expected[k] for k in ('key', 'claims_key') if isinstance(expected.get(k), str)), None)
            shape, fields = {'type': 'object'}, [named] if named else None
        else:
            continue
        if fields and len(fields) <= 32 and all(isinstance(key, str) and 0 < len(key) <= 160 for key in fields):
            shape['required'] = sorted(fields)
        shapes[path] = shape
    return shapes


def pinned_output_shapes(card, expected_guards, mapping):
    """Read only the already admitted gate descriptor and expose root types/key names."""
    if not expected_guards:
        return {}
    if not re.fullmatch(r'[A-Za-z0-9_-]+', card.room_id):
        raise ValueError('Invalid artifact shape room ID')
    relative = 'sealed_eval/' + card.room_id + '.json'
    expected = expected_guards.get(card.room_id + ':' + relative)
    if expected is None:
        return {}  # Legacy cards have no declarative artifact shape descriptor.
    from .worker import checked_path
    path = checked_path(Path(card.workspace_root), relative)
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError('Pinned artifact shape descriptor missing or too large')
    raw = path.read_bytes()
    if len(raw) > 1024 * 1024 or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('Artifact shape authority changed after admission')
    checks = json.loads(raw)
    from .declarative_gates import validate_checks
    validate_checks(checks, list(mapping['outputs']), inputs=list(mapping['inputs']))
    return output_shapes(checks, list(mapping['outputs']))
