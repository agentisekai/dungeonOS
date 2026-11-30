"""Strict provider artifact envelopes; JSON grammar is independent of task acceptance."""
from __future__ import annotations

import hashlib
import json
import re

FILE_LIMIT = 256 * 1024
TOTAL_LIMIT = 512 * 1024
RESPONSE_LIMIT = 1024 * 1024
ARTIFACT_INSTRUCTION = (
    '\nARTIFACT PROTOCOL: This specializes prior string-value instructions for JSON files. '
    'Return exactly the declared files keys. For .json artifacts, '
    'provide JSON values directly (objects, arrays, numbers, booleans, or null); '
    'they will be serialized deterministically as JSON files. When the artifact schema '
    'explicitly requires a string root, provide the string contents directly without '
    'pre-serializing or adding JSON quote characters to the contents. Only when no '
    'string root is specified, a legacy string value must contain a valid serialized '
    'JSON document. Other artifacts must be text strings. '
    'Do not provide Python repr, single-quoted JSON, markdown fences, or undeclared files.'
)


class ArtifactProtocolError(ValueError):
    """A rejected response with a content-free source diagnostic."""

    def __init__(self, message, receipt):
        super().__init__(message)
        self.artifact_response = receipt
        self.model_usage = None


def _paths(outputs):
    if not outputs or any(not isinstance(p, str) for p in outputs):
        raise ValueError('Artifact paths must be nonempty strings')
    if len({p.casefold() for p in outputs}) != len(outputs):
        raise ValueError('Artifact paths must be nonempty and unique without case collisions')
    for path in outputs:
        if not re.fullmatch(r'[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*', path) or any(p in ('.', '..') for p in path.split('/')):
            raise ValueError('Artifact paths must be safe relative file paths')


def _required_fields(fields):
    if not isinstance(fields, list) or len(fields) > 64 or any(
        not isinstance(field, str) or not 1 <= len(field) <= 160 for field in fields
    ):
        raise ValueError('Required field names must be bounded safe strings')
    if len(set(fields)) != len(fields):
        raise ValueError('Required field names must be unique')
    return list(fields)


def _shape(shape):
    if not isinstance(shape, dict) or set(shape) - {'type', 'required', 'arrays'}:
        raise ValueError('Output shape supports only type, required field names and which of them are arrays')
    kind = shape.get('type')
    if not isinstance(kind, str) or kind not in _ROOT_TYPES:
        raise ValueError('Output shape needs a supported JSON root type')
    if 'required' in shape and kind != 'object':
        raise ValueError('Only object shapes support required field names')
    result = {'type': kind, **({'required': _required_fields(shape['required'])} if 'required' in shape else {})}
    if 'arrays' in shape:
        arrays = shape['arrays']
        if (not isinstance(arrays, list) or not 1 <= len(arrays) <= 8 or len(set(arrays)) != len(arrays)
                or not set(arrays) <= set(result.get('required', []))):
            raise ValueError('Array fields must be distinct required field names')
        result['arrays'] = list(arrays)
    return result


def validate_output_shapes(outputs, output_shapes=None):
    """Only root grammar hints, never an answer-bearing or executable schema."""
    if output_shapes is None:
        return {}
    if not isinstance(output_shapes, dict) or len(output_shapes) > 128:
        raise ValueError('Output shapes must be a bounded mapping')
    result = {}
    for path, shape in output_shapes.items():
        if path not in outputs or not path.lower().endswith('.json'):
            raise ValueError('Output shapes require declared JSON artifact paths')
        result[path] = _shape(shape)
    return result


_ROOT_TYPES = {'object': (dict,), 'array': (list,), 'string': (str,), 'number': (int, float),
               'integer': (int,), 'boolean': (bool,), 'null': (type(None),)}


MAX_ARRAY_ITEMS = 64


def artifact_schema(outputs, output_shapes=None):
    _paths(outputs)
    shapes = validate_output_shapes(outputs, output_shapes)
    properties = {path: ({'type': ['object', 'array', 'string', 'number', 'boolean', 'null'], 'additionalProperties': True}
                         if path.lower().endswith('.json') else {'type': 'string', 'minLength': 1})
                  for path in outputs}
    for path, shape in shapes.items():
        properties[path] = {key: value for key, value in shape.items() if key != 'arrays'}
        if shape['type'] == 'object':
            properties[path]['additionalProperties'] = True
            # A named array is typed and bounded. Left as {} the grammar lets a model run on until its
            # response limit and return a cut-off answer (seen 2026-11-28: 6,930 bytes, never valid JSON).
            properties[path]['properties'] = {
                key: ({'type': 'array', 'items': {'type': 'object'}, 'maxItems': MAX_ARRAY_ITEMS}
                      if key in shape.get('arrays', ()) else {})
                for key in shape.get('required', [])}
    return {'type': 'object', 'properties': {
        'files': {'type': 'object', 'properties': properties,
                  'required': list(outputs), 'additionalProperties': False}},
        'required': ['files'], 'additionalProperties': False}


def _reject_constant(_value):
    raise ValueError('Nonfinite JSON numbers are prohibited')


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON object keys are prohibited')
        result[key] = value
    return result


def _load(raw):
    return json.loads(raw, parse_constant=_reject_constant, object_pairs_hook=_unique_object)


def _validate_root(value, shape):
    if shape and type(value) not in _ROOT_TYPES[shape['type']]:
        raise ValueError('JSON artifact root type does not match its shape')
    if shape and any(not isinstance(value.get(key), list) or len(value[key]) > MAX_ARRAY_ITEMS
                     for key in shape.get('arrays', ()) if isinstance(value, dict) and key in value):
        raise ValueError('JSON artifact array field is not a bounded array')
    if shape and shape.get('required') and not set(shape['required']).issubset(value):
        raise ValueError('JSON artifact is missing required root fields')


def _content(path, value, shape):
    if isinstance(value, str) and value.lstrip().startswith(('CORD_MISSING_', 'CORD_CAPACITY_HELP')):
        raise ValueError('Model reported missing context or capacity')
    if path.lower().endswith('.json'):
        if isinstance(value, str) and shape.get('type') != 'string':
            value = _load(value)
        _validate_root(value, shape)
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    if not isinstance(value, str):
        raise ValueError('Non-JSON artifacts must be text strings')
    return value


EMPTY_SLOT = 'EMPTY-SLOT'


def empty_slot_answer(inputs, outputs, output_shapes=None):
    """The answer a script left for a room whose slot is empty, as a normal answer envelope; None when the
    room has a real question. `inputs` is the room's files as (name, bytes or text)."""
    if len(outputs) != 1:
        return None
    for _name, content in inputs:
        text = content.decode('utf-8', errors='replace') if isinstance(content, (bytes, bytearray)) else str(content)
        first, _, rest = text.replace('\r\n', '\n').partition('\n')
        if first.strip() == EMPTY_SLOT:
            envelope, _receipt = normalize_artifacts(json.dumps({'files': {outputs[0]: rest}}), tuple(outputs), output_shapes)
            return envelope
    return None


def normalize_artifacts(raw, outputs, output_shapes=None):
    """Return a canonical files->string envelope and non-content diagnostic."""
    _paths(outputs)
    shapes = validate_output_shapes(outputs, output_shapes)
    if not isinstance(raw, str):
        raise ArtifactProtocolError('Artifact response must be serialized text', {'value_types': {}, 'source_response_type': type(raw).__name__})
    encoded = raw.encode('utf-8', errors='surrogatepass')
    receipt = {'source_response_sha256': hashlib.sha256(encoded).hexdigest(),
               'source_response_bytes': len(encoded), 'value_types': {}}
    try:
        if len(encoded) > RESPONSE_LIMIT:
            raise ValueError('Artifact response exceeds 1 MiB')
        data = _load(raw)
        if not isinstance(data, dict) or data.get('andon'):
            raise ValueError('Model response is not an artifact envelope or reported Andon')
        files = data.get('files')
        if not isinstance(files, dict) and outputs and all(path in data for path in outputs):
            # the declared files, without the wrapper: put it on rather than fail the room
            files = {path: data[path] for path in outputs}
            data = {'files': files}  # keys beside them that are not declared files are left out
            receipt['unwrapped'] = True
        if not isinstance(files, dict):
            receipt['top_level_keys'] = sorted(str(key)[:40] for key in data)[:8]  # names only, to tell what came back
            raise ValueError('Model must return declared files')
        receipt['value_types'] = {path: type(files[path]).__name__ for path in outputs if path in files}
        if set(data) != {'files'} or set(files) != set(outputs):
            raise ValueError('Model must return exactly the declared output files')
        normalized = {path: _content(path, files[path], shapes.get(path, {})) for path in outputs}
        sizes = [len(content.encode('utf-8')) for content in normalized.values()]
        if any(size > FILE_LIMIT for size in sizes):
            raise ValueError('Output must be text under 256 KiB')
        if sum(sizes) > TOTAL_LIMIT:
            raise ValueError('Output budget exceeded')
        return json.dumps({'files': normalized}, ensure_ascii=False, allow_nan=False), receipt
    except (ValueError, TypeError, RecursionError, UnicodeError) as exc:
        # The reason is one of this file's own fixed sentences, never model text: say it, so a rejected room
        # can be diagnosed (2026-11-28: a planner room failed three identical tries as "ValueError", nothing more).
        reason = (': ' + str(exc)) if type(exc) is ValueError and len(str(exc)) <= 120 else ''
        raise ArtifactProtocolError('Artifact protocol rejected: ' + type(exc).__name__ + reason, receipt) from None
