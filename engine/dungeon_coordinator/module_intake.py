"""Pure, deterministic run intake; never infer values or admit worker execution."""
from copy import deepcopy
import json
import re

MAX_FIELDS = 32
MAX_VALUE_BYTES = 65536
_FIELD_KEYS = {'id', 'type', 'label', 'description', 'required', 'default', 'choices',
               'depends_on', 'when', 'max_bytes', 'minimum', 'maximum'}
_TYPES = {'string': str, 'boolean': bool, 'integer': int, 'enum': str}


def _text(value, maximum, label):
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > maximum:
        raise ValueError('Intake ' + label + ' must be bounded nonempty text')


def _value(field, value):
    kind = field['type']
    if type(value) is not _TYPES[kind]:
        raise ValueError('Invalid intake value type for ' + field['id'])
    if kind == 'string':
        _text(value, field.get('max_bytes', 4096), 'value for ' + field['id'])
    if kind == 'integer' and not field.get('minimum', -(2 ** 53 - 1)) <= value <= field.get('maximum', 2 ** 53 - 1):
        raise ValueError('Intake integer is outside its bounds: ' + field['id'])
    if kind == 'enum' and value not in field['choices']:
        raise ValueError('Unknown intake choice for ' + field['id'])


def _typed_constraints(field):
    kind = field['type']
    if kind == 'enum':
        choices = field.get('choices')
        if not isinstance(choices, list) or not 1 <= len(choices) <= 32:
            raise ValueError('Intake enum requires 1–32 explicit choices')
        for choice in choices:
            _text(choice, 160, 'enum choice')
        if len(set(choices)) != len(choices):
            raise ValueError('Intake enum choices must be unique')
    elif 'choices' in field:
        raise ValueError('Only enum intake fields have choices')
    if 'max_bytes' in field:
        bound = field['max_bytes']
        if kind != 'string' or type(bound) is not int or not 1 <= bound <= 16384:
            raise ValueError('Invalid intake string byte bound')
    for key in ('minimum', 'maximum'):
        if key in field and (kind != 'integer' or type(field[key]) is not int or abs(field[key]) > 2 ** 53 - 1):
            raise ValueError('Invalid intake integer bound')
    if field.get('minimum', -(2 ** 53 - 1)) > field.get('maximum', 2 ** 53 - 1):
        raise ValueError('Intake minimum exceeds maximum')


def _field(field):
    if not isinstance(field, dict) or set(field) - _FIELD_KEYS:
        raise ValueError('Intake field has unknown declaration keys')
    if not isinstance(field.get('id'), str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', field['id']):
        raise ValueError('Intake field requires a safe unique id')
    if not isinstance(field.get('type'), str) or field['type'] not in _TYPES or type(field.get('required', True)) is not bool:
        raise ValueError('Intake field requires a supported type and boolean required flag')
    for key, maximum in (('label', 160), ('description', 1000)):
        if key in field:
            _text(field[key], maximum, key)
    dependencies = field.get('depends_on', [])
    if not isinstance(dependencies, list) or any(not isinstance(x, str) for x in dependencies) or len(set(dependencies)) != len(dependencies):
        raise ValueError('Intake dependencies must be unique field IDs')
    if not isinstance(field.get('when', {}), dict):
        raise ValueError('Intake when must map field IDs to explicit equal values')
    _typed_constraints(field)
    if 'default' in field:
        _value(field, field['default'])


def _dependencies(field):
    return set(field.get('depends_on', [])) | set(field.get('when', {}))


def _ordered(fields):
    by_id = {field['id']: field for field in fields}
    pending = list(by_id)
    order = []
    while pending:
        frontier = [name for name in pending if _dependencies(by_id[name]).issubset(order)]
        if not frontier:
            raise ValueError('Intake field dependency cycle')
        order.extend(frontier)
        pending = [name for name in pending if name not in frontier]
    return order


def validate_intake_fields(fields):
    """Validate and detach bounded declarations; no schema guesses or mutations."""
    if not isinstance(fields, list) or len(fields) > MAX_FIELDS:
        raise ValueError('Intake requires a list of at most 32 fields')
    for field in fields:
        _field(field)
    by_id = {field['id']: field for field in fields}
    if len(by_id) != len(fields):
        raise ValueError('Duplicate intake field IDs')
    for field in fields:
        if not _dependencies(field).issubset(by_id):
            raise ValueError('Intake dependency references an unknown field')
        for name, expected in field.get('when', {}).items():
            _value(by_id[name], expected)
    _ordered(fields)
    if len(json.dumps(fields, ensure_ascii=False, allow_nan=False).encode()) > 32768:
        raise ValueError('Intake schema exceeds its byte bound')
    return deepcopy(fields)


def _active(field, values, states):
    dependencies = _dependencies(field)
    if any(states[name] is False for name in dependencies):
        return False
    if any(name in values and values[name] != expected for name, expected in field.get('when', {}).items()):
        return False
    if any(name not in values or states[name] is None for name in dependencies):
        return None
    return True


def _needed(fields, states):
    by_id = {field['id']: field for field in fields}
    needed = {field['id'] for field in fields if field.get('required', True) and states[field['id']] is not False}
    pending = list(needed)
    while pending:
        name = pending.pop()
        for dependency in _dependencies(by_id[name]):
            if dependency not in needed and states[dependency] is not False:
                needed.add(dependency)
                pending.append(dependency)
    return needed


def evaluate_module_intake(module_spec, owner_values=None):
    """Return READY or NEEDS_INPUT, exact values/provenance and frontier questions.

    Only explicit module_spec['intake_fields'] is interpreted. Other module data,
    including intake_output, stays the caller's contract and custody obligation.
    """
    if not isinstance(module_spec, dict):
        raise ValueError('Module intake requires a module/board object')
    fields = validate_intake_fields(module_spec.get('intake_fields', []))
    owner_values = {} if owner_values is None else owner_values
    if not isinstance(owner_values, dict):
        raise ValueError('Owner intake values must be an object')
    by_id = {field['id']: field for field in fields}
    if owner_values.keys() - by_id.keys():
        raise ValueError('Owner intake values contain unknown fields')
    for name, value in owner_values.items():
        _value(by_id[name], value)
    if len(json.dumps(owner_values, ensure_ascii=False, allow_nan=False).encode()) > MAX_VALUE_BYTES:
        raise ValueError('Owner intake values exceed their total byte bound')
    values = deepcopy(owner_values)
    provenance = {name: 'OWNER' for name in owner_values}
    states = {}
    for name in _ordered(fields):
        field = by_id[name]
        states[name] = _active(field, values, states)
        if states[name] is True and name not in values and 'default' in field:
            values[name] = deepcopy(field['default'])
            provenance[name] = 'DEFAULT'
    if len(json.dumps(values, ensure_ascii=False, allow_nan=False).encode()) > MAX_VALUE_BYTES:
        raise ValueError('Resolved intake values exceed their total byte bound')
    needed = _needed(fields, states)
    questions = [deepcopy(field) for field in fields if field['id'] in needed
                 and states[field['id']] is True and field['id'] not in values]
    waiting = [{'field': field['id'], 'dependencies': sorted(name for name in _dependencies(field)
                if name not in values or states[name] is None)}
               for field in fields if field['id'] in needed and states[field['id']] is None]
    return {'state': 'NEEDS_INPUT' if questions or waiting else 'READY',
            'values': values, 'provenance': provenance, 'questions': questions, 'waiting_on': waiting,
            'active_fields': [field['id'] for field in fields if states[field['id']] is True],
            'inactive_fields': [field['id'] for field in fields if states[field['id']] is False]}
