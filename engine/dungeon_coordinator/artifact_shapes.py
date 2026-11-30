"""Value-free output shapes from pinned acceptance contracts, never answer values."""
import hashlib
import json
from pathlib import Path
import re

_JSON_TYPES = {dict: 'object', list: 'array', str: 'string', int: 'integer',
               float: 'number', bool: 'boolean', type(None): 'null'}


_LINE_ID = re.compile(r'(?m)^([A-Za-z]{1,4}[0-9]{1,4}):')  # the same labels json_line_ids_in_input accepts


def forced_answers_on(config, alias):
    """Is this route to be held to what the room's lock allows? Setting `forced_answers`, default off; a route
    may opt out with "forced_answers": false. Only ollama routes are forced unless a route opts in itself."""
    if not isinstance(config, dict) or config.get('forced_answers') is not True:
        return False
    route = (config.get('models') or {}).get(alias) or {}
    if 'forced_answers' in route:
        return route['forced_answers'] is True
    return route.get('provider', 'ollama') == 'ollama'


def _labels(content):
    if content is None:
        return []
    text = content.decode('utf-8', errors='replace') if isinstance(content, (bytes, bytearray)) else str(content)
    seen = []
    for label in _LINE_ID.findall(text):
        if label not in seen:
            seen.append(label)
    return seen if len(seen) <= 512 else []


def _force(shape, check, path, forced):
    """Add to one file's shape what its own locks allow: the labels of a json_one_of, the line labels a
    json_line_ids_in_input may point at. `forced` holds the room's inputs and, when admitted, its extra locks."""
    if shape.get('type') != 'object':
        return
    inputs = forced.get('inputs') or {}
    kind, expected = check.get('kind'), check.get('expected')
    understood = True
    if kind == 'json_one_of' and isinstance(expected, dict):
        allowed = [a for a in expected.get('allowed', []) if isinstance(a, str)]
        if allowed and len(allowed) == len(expected.get('allowed', [])):
            shape['one_of'] = {expected['key']: allowed}
    elif kind == 'json_line_ids_in_input' and isinstance(expected, dict):
        ids = _labels(inputs.get(expected['input']))
        if ids:
            shape['id_arrays'] = {expected['key']: {'ids': ids, 'max': expected.get('max', 8)}}
        else:
            understood = False
    else:
        understood = False
    for rule in forced.get('constraints') or []:
        extra = rule.get('check') if isinstance(rule, dict) else None
        if not isinstance(extra, dict) or extra.get('path') != path:
            continue
        spec = extra.get('expected')
        taken = set(shape.get('one_of', {})) | set(shape.get('id_arrays', {}))
        if extra.get('kind') == 'json_line_ids_in_input' and isinstance(spec, dict) and spec.get('key') not in taken:
            ids = _labels(inputs.get(spec['input']))
            if ids:
                shape.setdefault('id_arrays', {})[spec['key']] = {'ids': ids, 'max': spec.get('max', 8), **({'min': 0} if rule.get('when') else {})}
                continue
        elif extra.get('kind') == 'json_one_of' and isinstance(spec, dict) and spec.get('key') not in taken:
            allowed = [a for a in spec.get('allowed', []) if isinstance(a, str)]
            if allowed and len(allowed) == len(spec.get('allowed', [])):
                shape.setdefault('one_of', {})[spec['key']] = allowed
                continue
        understood = False  # a lock this does not read: leave the file open to other fields
    if understood and (shape.get('one_of') or shape.get('id_arrays')):
        shape['closed'] = True


def outside_forced(text, shapes):
    """'' when the reply keeps to what its room's locks allow; otherwise one line for the room saying what was
    outside and what is allowed. `text` is the reply as the engine keeps it: {"files": {path: file text}}."""
    try:
        files = json.loads(text)['files']
    except (ValueError, KeyError, TypeError):
        return ''
    for path, shape in (shapes or {}).items():
        try:
            value = json.loads(files[path]) if isinstance(files.get(path), str) else files.get(path)
        except ValueError:
            continue
        if not isinstance(value, dict):
            continue
        for key, allowed in shape.get('one_of', {}).items():
            got = value.get(key)
            if key in value and (not isinstance(got, str) or got.strip().casefold() not in {a.strip().casefold() for a in allowed}):
                return f'The answer in "{key}" was not one of the allowed answers. Allowed: ' + ', '.join(allowed)[:240] + '. Answer again with exactly one of them.'
        for key, spec in shape.get('id_arrays', {}).items():
            got = value.get(key)
            if key in value and (not isinstance(got, list) or any(item not in spec['ids'] for item in got)):
                return f'The labels in "{key}" must be labels that start a line of the input, such as ' + ', '.join(spec['ids'][:12])[:200] + '. Answer again with real labels only.'
        if shape.get('closed'):
            extra = sorted(set(value) - set(shape.get('one_of', {})) - set(shape.get('id_arrays', {})) - set(shape.get('required', [])))
            if extra:
                return 'The answer had a field that was not asked for: ' + ', '.join(extra)[:120] + '. Answer again with only the fields asked for.'
    return ''


def ask_again_times(config):
    value = config.get('forced_answers_ask_again', 1) if isinstance(config, dict) else 1
    return value if type(value) is int and 0 <= value <= 3 else 1


def output_shapes(checks, outputs, forced=None):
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
        if forced is not None:
            _force(shape, check, path, forced)
        shapes[path] = shape
    return shapes


def pinned_output_shapes(card, expected_guards, mapping, forced_inputs=None):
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
    if forced_inputs is None:
        return output_shapes(checks, list(mapping['outputs']))
    # forced answers: the room's extra locks too, when they were admitted with it (fingerprint checked)
    rules = []
    extra_name = 'sealed_eval/' + card.room_id + '.constraints.json'
    pinned = expected_guards.get(card.room_id + ':' + extra_name)
    if pinned is not None:
        extra_raw = checked_path(Path(card.workspace_root), extra_name).read_bytes()
        if len(extra_raw) > 1024 * 1024 or hashlib.sha256(extra_raw).hexdigest() != pinned:
            raise ValueError('Artifact shape authority changed after admission')
        loaded = json.loads(extra_raw)
        rules = loaded.get('constraints', []) if isinstance(loaded, dict) else []
    return output_shapes(checks, list(mapping['outputs']), forced={'inputs': dict(forced_inputs), 'constraints': rules})


# --- script-fixable replies (setting `script_fixable_replies`, default off) ------------------------------------

def script_fixable_on(config):
    """Owner: "i don't want to fail work a simple script can fix". Off unless the setting is exactly true."""
    return isinstance(config, dict) and config.get('script_fixable_replies') is True


def with_bare_answer(shapes, outputs):
    """Mark a single JSON object output so a reply that is that object without the files wrapper is taken as the
    file. Only when the room declares one .json output and its shape is already an object."""
    outputs = tuple(outputs)
    if len(outputs) != 1 or not outputs[0].lower().endswith('.json'):
        return shapes
    shape = (shapes or {}).get(outputs[0])
    if not isinstance(shape, dict) or shape.get('type') != 'object':
        return shapes
    return {**shapes, outputs[0]: {**shape, 'bare_ok': True}}
