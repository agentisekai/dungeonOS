"""Bind declared module parameters to existing request input custody."""
from copy import deepcopy
import json

from .level_api import input_slots
from .module_intake import evaluate_module_intake, validate_intake_fields
from .source_fidelity import CREDENTIAL_PATTERN


def validate_parameter_binding(board):
    fields = board.get('intake_fields', [])
    validate_intake_fields(fields)
    if CREDENTIAL_PATTERN.search(json.dumps(fields, ensure_ascii=False, allow_nan=False)):
        raise ValueError('Credential-like material must be removed from module input definitions')
    if fields:
        target = board.get('intake_output')
        if (not isinstance(target, str) or not target.startswith('in/') or target == 'in/task.txt'
                or target not in input_slots(board)):
            raise ValueError('Module parameters need an explicitly declared external in/ input path')
    return fields


def stage_parameters(board, input_values, starter, documents, *, previous=None):
    """Stage only active values; asking a question never queues a worker."""
    fields = validate_parameter_binding(board)
    if not fields:
        if input_values not in (None, {}):
            raise ValueError('This dungeon has no declared parameter fields')
        return None
    if input_values is None:
        same = previous and (previous.get('board_id'), previous.get('board_revision_id')) == (
            board['dungeon_id'], board.get('revision_id'))
        input_values = deepcopy((previous.get('input_parameters') or {}).get('owner_values', {})) if same else {}
    state = evaluate_module_intake(board, input_values)
    raw = json.dumps(state['values'], ensure_ascii=False, allow_nan=False)
    if CREDENTIAL_PATTERN.search(raw):
        raise ValueError('Credential-like material must be removed from module inputs')
    target = board.get('intake_output')
    if target in starter:
        raise ValueError('Module parameters cannot overwrite an attached input: ' + target)
    state.update(owner_values=deepcopy(input_values), output_path=target)
    if state['state'] == 'READY':
        active = {key: value for key, value in state['values'].items() if key in state['active_fields']}
        starter[target] = json.dumps(active, ensure_ascii=False, sort_keys=True, allow_nan=False)
        documents.append({'name': 'module parameters', 'input_path': target})
    return state
