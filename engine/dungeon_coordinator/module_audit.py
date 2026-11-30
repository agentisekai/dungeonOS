"""Inventory-wide contract checks; these do not certify task performance."""
from __future__ import annotations

from collections import Counter
import json

from .room_readiness import room_readiness
from .handoffs import incomplete_outputs


def audit_room(room):
    try:
        readiness = room_readiness(room)
    except ValueError as error:
        # Imported source can describe a capability the current executor cannot
        # bind. Keep that diagnosis on this room so the library remains auditable.
        readiness = {'kind': 'unresolved', 'capability': 'Source contract needs repair',
                     'blockers': [str(error)]}
    findings = list(readiness['blockers'])
    if not room.get('inputs'):
        findings.append('Declare the required task inputs.')
    if not room.get('outputs'):
        findings.append('Declare the deliverable files.')
    if not room.get('checks'):
        findings.append('No independent executable acceptance checks are configured.')
    if incomplete_outputs(room):
        findings.append('Describe what each deliverable contains and its required completion state.')
    return {'room_id': room.get('room_id') or room.get('id'), 'label': room.get('label'),
            'kind': readiness['kind'], 'capability': readiness['capability'],
            'status': 'NEEDS_REVIEW' if findings else 'CONTRACT_PRESENT_NOT_TASK_TESTED',
            'findings': findings, 'task_performance_tested': False}


def audit_library(library, board_store):
    modules = []
    for item in library.summary()['items']:
        module = library.get(item['module_id'])
        rooms = [audit_room(r) for r in module['rooms']]
        modules.append({'module_id': module['module_id'], 'name': module.get('fork_label') or module['name'],
                        'rooms': rooms})
    boards = []
    for path in sorted(board_store.boards_dir.glob('*.json')):
        board = json.loads(path.read_text())
        boards.append({'board_id': board['dungeon_id'], 'rooms': [audit_room(r) for r in board['rooms']]})
    rows = [r for m in modules + boards for r in m['rooms']]
    return {'scope': 'All current module versions and saved boards; historical module versions excluded.',
            'method': 'Contract completeness and adapter compatibility checks; semantic review and task execution still required.',
            'module_count': len(modules), 'module_room_count': sum(len(m['rooms']) for m in modules),
            'board_count': len(boards), 'statuses': dict(Counter(r['status'] for r in rows)),
            'modules': modules, 'boards': boards}
