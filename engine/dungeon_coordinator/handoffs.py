"""Declared deliverables distinguish artifacts from routing signals; unknown meaning stays unknown."""
from __future__ import annotations

from copy import deepcopy
import json
import math

KINDS = {'document', 'filled_form', 'test_receipt', 'structured_data', 'text', 'other', 'unspecified'}
STATES = {'present', 'complete', 'filled', 'checks_passed', 'validated', 'reviewed', 'unspecified'}
INTERACTIONS = {'unspecified', 'static', 'interactive', 'editable'}
_INPUT_FIELDS = {'name', 'kind', 'format', 'interaction', 'required_state', 'description', 'criteria',
                 'interaction_details', 'opens_with', 'constraints', 'language', 'language_version',
                 'checker_version', 'style', 'required_libraries', 'example', 'research_question', 'question'}


def validate_output_contracts(contracts, outputs):
    if not isinstance(contracts, dict) or set(contracts) - set(outputs):
        raise ValueError('Handoff contracts must name declared room outputs')
    for path, contract in contracts.items():
        if not isinstance(contract, dict) or contract.get('kind', 'unspecified') not in KINDS:
            raise ValueError(f'Unknown deliverable kind for {path}')
        if contract.get('required_state', 'unspecified') not in STATES:
            raise ValueError(f'Unknown completion state for {path}')
        if contract.get('interaction', 'unspecified') not in INTERACTIONS:
            raise ValueError(f'Unknown interaction mode for {path}')
        if contract.get('lint_profile', 'auto') not in ('auto', 'ruff', 'node_check', 'tsc'):
            raise ValueError(f'Unknown pre-gate lint profile for {path}')
        libraries = contract.get('required_libraries', [])
        if not isinstance(libraries, list) or len(libraries) > 32 or any(not isinstance(v, str) or not v.strip() or len(v) > 160 for v in libraries):
            raise ValueError('Required output libraries must be up to 32 nonempty package/version descriptions')
        for key, limit in (('name', 160), ('format', 32), ('description', 1000), ('criteria', 1500),
                           ('interaction_details', 1000), ('opens_with', 500), ('constraints', 2000),
                           ('language', 64), ('language_version', 64), ('checker_version', 64), ('style', 1000), ('question', 300)):
            value = contract.get(key, '')
            if not isinstance(value, str) or len(value) > limit:
                raise ValueError(f'Handoff {key} must be text under {limit} characters')


def _validate_input_example(value):
    pending, visited = [(value, 0)], 0
    while pending:
        item, depth = pending.pop()
        visited += 1
        if depth > 16 or visited > 512:
            raise ValueError('Input example exceeds depth or item budget')
        if type(item) in (dict, list) and len(item) > 512:
            raise ValueError('Input example exceeds item budget')
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ValueError('Input example object keys must be strings')
            pending.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            pending.extend((child, depth + 1) for child in item)
        elif type(item) not in (str, int, float, bool, type(None)):
            raise ValueError('Input example must contain only JSON values')
        if type(item) is float and not math.isfinite(item):
            raise ValueError('Input example must contain finite JSON values')
    if len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()) > 4096:
        raise ValueError('Input example must be under 4096 bytes')


def validate_input_contracts(contracts, declared_inputs):
    """Validate descriptive guidance; examples are neither staged input nor evidence."""
    if not isinstance(contracts, dict) or set(contracts) - set(declared_inputs):
        raise ValueError('Input contracts must name declared room inputs')
    for path, contract in contracts.items():
        if not isinstance(contract, dict) or set(contract) - _INPUT_FIELDS:
            raise ValueError('Input contract contains unknown descriptive fields')
        if 'example' in contract:
            _validate_input_example(contract['example'])
        if 'research_question' in contract:
            from .research_inputs import validate_research_question
            validate_research_question(path, contract['research_question'])
    validate_output_contracts(contracts, declared_inputs)


def expected_handoff(room, output_path):
    contract = deepcopy((room.get('output_contracts') or {}).get(output_path) or {})
    contract.setdefault('kind', 'unspecified')
    contract.setdefault('name', 'Deliverable not specified')
    contract.setdefault('required_state', 'unspecified')
    contract['path'] = output_path
    contract['format'] = contract.get('format') or (output_path.rsplit('.', 1)[-1].upper() if '.' in output_path else 'Unspecified')
    contract['interaction'] = contract.get('interaction') or 'unspecified'
    contract['declared'] = output_path in (room.get('outputs') or [])
    contract['checks'] = [c for c in (room.get('checks') or []) if c.get('path') == output_path]
    from .handoff_specs import output_shape
    contract['shape'] = output_shape(room, output_path)
    contract['verification'] = 'Checks configured; no pass result implied' if contract['checks'] else 'Acceptance checks not configured'
    return contract


def incomplete_outputs(room):
    contracts = room.get('output_contracts') or {}
    return [path for path in room.get('outputs', []) if not contracts.get(path) or
            any(not contracts[path].get(key) or contracts[path][key] == 'unspecified' for key in ('name', 'kind', 'required_state', 'criteria'))]
