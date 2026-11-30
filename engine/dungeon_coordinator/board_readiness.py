"""Read-only execution setup summary; configuration is not task-performance evidence."""
from __future__ import annotations

from .declarative_gates import validate_checks
from .level_api import input_slots, level_issues
from .room_readiness import room_readiness, effective_inputs

_NOTE = ('Configuration summary only. Actual inputs may still need staging, and admission '
         'and execution gates must still pass. Task behavior remains unverified.')


def _room_blockers(room):
    try:
        blockers = list(room_readiness(room)['blockers'])
    except ValueError as error:
        blockers = [str(error)]
    outputs = room.get('outputs') or []
    if not outputs:
        blockers.append('Declare at least one output artifact before execution.')
    try:
        validate_checks(room.get('checks') or [], outputs, inputs=effective_inputs(room))
    except (ValueError, TypeError) as error:
        blockers.append('Acceptance checks: ' + str(error))
    return blockers


def _level_blockers(board, level):
    blockers = level_issues({**board, 'levels': [level]})
    if not level.get('exit_ports') or not level.get('exit_contract', {}).get('outputs'):
        blockers.append('Declare the level\'s exported exit outputs before execution.')
    return blockers


def summarize_readiness(board):
    """Report existing setup holds without changing contracts, inputs or qualification."""
    rooms = board.get('rooms') or []
    issues = []
    for room in rooms:
        blockers = _room_blockers(room)
        if blockers:
            issues.append({'room_id': room['id'], 'label': room.get('label') or room['id'],
                           'blockers': blockers})
    rooms_with_issues = len(issues)
    for level in board.get('levels') or []:
        blockers = _level_blockers(board, level)
        if blockers:
            issues.append({'level_id': level['id'], 'label': level.get('label') or level['id'],
                           'blockers': blockers})
    if not rooms:
        issues.append({'label': 'Dungeon', 'blockers': ['Add at least one room before execution.']})
    return {'state': 'NEEDS_CONFIGURATION' if issues else 'READY_FOR_INPUTS',
            'rooms_with_issues': rooms_with_issues, 'total_rooms': len(rooms), 'issues': issues,
            'input_slots': sorted(input_slots(board)), 'note': _NOTE}
