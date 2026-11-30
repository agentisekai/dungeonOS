"""Inspect a bounded room test without changing its contracts or inventing run evidence."""
from copy import deepcopy
import json
from pathlib import Path
import re

from .doctor_evidence import collect_facts, diagnostic_readiness
from .level_modules import validate_level_board
from .output_search import output_artifacts


def _selection(room_ids, rooms):
    if not isinstance(room_ids, list) or not 1 <= len(room_ids) <= 32:
        raise ValueError('Select 1–32 distinct room IDs')
    if any(not isinstance(rid, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', rid) for rid in room_ids):
        raise ValueError('Room IDs must contain letters, numbers, underscores or hyphens')
    if len(set(room_ids)) != len(room_ids):
        raise ValueError('Room test selection contains duplicate IDs')
    missing = [rid for rid in room_ids if rid not in rooms]
    if missing:
        raise ValueError('Unknown test room: ' + ', '.join(missing))


def _level_sources(level):
    return [port['binding']['room_id'] for port in level.get('entry_ports', [])
            if isinstance(port.get('binding'), dict) and port['binding'].get('kind') == 'room'
            and isinstance(port['binding'].get('room_id'), str)]


def test_scope(board, room_ids):
    """Copy selected rooms, transitive prerequisites and complete referenced levels."""
    validate_level_board(board)
    rooms = {room['id']: room for room in board['rooms']}
    levels = {level['id']: level for level in board.get('levels', [])}
    _selection(room_ids, rooms)
    included, pending = set(), list(room_ids)
    while pending:
        rid = pending.pop()
        if rid in included:
            continue
        if rid not in rooms:
            raise ValueError('Unknown prerequisite room: ' + rid)
        included.add(rid)
        room = rooms[rid]
        pending.extend(dep.partition('.')[0] for dep in room.get('depends_on', []))
        level = levels.get(room.get('level_id'))
        if level:
            pending.extend(level['room_ids'])
            pending.extend(_level_sources(level))
    result = deepcopy(board)
    result['rooms'] = [room for room in result['rooms'] if room['id'] in included]
    if 'levels' in result:
        result['levels'] = [level for level in result['levels'] if set(level['room_ids']) <= included
                            and any(rid in included for rid in level['room_ids'])]
    return result


# Avoid pytest collecting the public helper when callers import it in test modules.
test_scope.__test__ = False


def _links(board):
    rooms = {room['id']: room for room in board['rooms']}
    edges = {}
    def add(source, target, reason):
        edges.setdefault((source, target), []).append(reason)
    for target, room in rooms.items():
        for dep in room.get('depends_on', []):
            source, separator, path = dep.partition('.')
            reason = 'Declared artifact connection: ' + path if separator else 'Declared control prerequisite'
            add(source, target, reason)
    for level in board.get('levels', []):
        for port in level.get('entry_ports', []):
            binding = port.get('binding')
            if not isinstance(binding, dict) or binding.get('kind') != 'room':
                continue
            for target in port.get('required_by', []):
                if binding.get('room_id') in rooms and target in rooms:
                    add(binding['room_id'], target, 'Explicit level entry: ' + str(binding.get('path')) + ' → ' + str(port.get('path')))
    return edges


def _neighbors(rid, edges, *, upstream):
    return [{'room_id': source if upstream else target, 'reasons': deepcopy(reasons)}
            for (source, target), reasons in edges.items() if (target if upstream else source) == rid]


def _proposals(board, selected, included, edges):
    result = {'before': [], 'after': [], 'merge': []}
    rooms = {r['id']: r for r in board['rooms']}
    for target in selected:
        room = rooms[target]
        for candidate_id, candidate in rooms.items():
            if candidate_id == target:
                continue
            before = sorted(set(candidate.get('outputs', [])) & set(room.get('inputs', [])))
            after = sorted(set(room.get('outputs', [])) & set(candidate.get('inputs', [])))
            _proposal(result['before'], candidate_id, target, before, edges.get((candidate_id, target)), included)
            _proposal(result['after'], candidate_id, target, after, edges.get((target, candidate_id)), included)
            if after and (target, candidate_id) in edges:
                pair = [target, candidate_id]
                if not any(set(p['room_ids']) == set(pair) for p in result['merge']):
                    result['merge'].append({'room_ids': pair, 'status': 'PROPOSAL',
                        'reasons': ['Existing connected artifact path: ' + ', '.join(after),
                                    'Consider grouping only; preserve both rooms’ original gates and artifact contracts. No merge is applied.']})
    return result


def _proposal(target, candidate_id, room_id, matches, existing, included):
    reasons = list(existing or [])
    if matches:
        reasons.append('Exact declared output/input path match: ' + ', '.join(matches))
    if reasons:
        target.append({'room_id': candidate_id, 'target_room_id': room_id, 'status': 'PROPOSAL',
                       'included': candidate_id in included, 'reasons': reasons})


def _events(service, job_id):
    if not re.fullmatch(r'dng_[A-Za-z0-9]+', job_id):
        raise ValueError('Invalid room test job ID')
    detail = getattr(service, 'job_detail', None)
    if callable(detail):
        return deepcopy(detail(job_id).get('events') or [])
    path = Path(service.root) / 'jobs' / job_id / 'events.jsonl'
    if not path.exists():
        return []
    with path.open('rb') as handle:
        size = path.stat().st_size
        start = max(0, size - 262144)
        handle.seek(start)
        if start:
            handle.readline()
        lines = handle.read(262144).decode('utf-8').splitlines()
    return [json.loads(line) for line in lines[-200:] if line.strip()]


def _run_evidence(service, board, selected, request_id):
    result = {'request_id': request_id, 'job_id': None, 'events': [], 'results': None, 'state': 'UNTESTED',
              'evidence_note': 'No actual run is attached. Configuration facts do not establish behavior or failure.'}
    if request_id is None:
        return result, {}
    request = service.requests.get(request_id)
    if (request.get('board_id'), request.get('board_revision_id')) != (board['dungeon_id'], board.get('revision_id')):
        raise ValueError('The room test request belongs to a different board or revision')
    if request.get('test_room_ids') is None or set(request['test_room_ids']) != set(selected):
        raise ValueError('The room test request belongs to a different room selection')
    result['evidence_note'] = 'Prepared inputs are attached; no completed behavior is established.'
    result['request_blockers'] = deepcopy(request.get('blockers') or [])
    job_id = request.get('job_id')
    if not job_id:
        if request.get('blockers') or request.get('state') == 'NEEDS_CONFIGURATION':
            result['state'] = 'HELD'
        return result, request.get('starter_files') or {}
    result.update(job_id=job_id, events=_events(service, job_id))
    job = service.store.get_job(job_id)
    result.update(_job_evidence(service, request_id, job.status))
    return result, request.get('starter_files') or {}


def _job_evidence(service, request_id, status):
    if status in ('QUEUED', 'RUNNING'):
        return {'state': 'RUNNING', 'evidence_note': 'Actual job is queued or running; no passed outputs are claimed.'}
    if status != 'CLEARED':
        return {'state': 'HELD', 'evidence_note': 'The actual run is held. Its events report observations, not a proven root cause.'}
    try:
        results = service.requests.results(request_id)
    except (ValueError, OSError) as error:
        return {'state': 'HELD', 'evidence_note': 'Verified result delivery is held: ' + str(error)}
    if not results.get('ready') or results.get('state') != 'CLEARED':
        return {'state': 'HELD', 'evidence_note': 'Verified result delivery is unavailable; no output success is claimed.'}
    return {'state': 'CHECKS_PASSED_BEHAVIOR_REQUIRES_REVIEW', 'results': deepcopy(results),
            'evidence_note': 'Configured checks passed and delivery hashes were verified. Review actual behavior against the intended task.'}


def _gate_plan(rooms, facts, board_id):
    plans = []
    for room in rooms:
        checks = room.get('checks') or []
        structural = [c for c in checks if c.get('kind') in ('non_empty', 'json_required_keys', 'json_forbidden_keys')]
        strength = 'UNCONFIGURED' if not checks else 'STRUCTURAL_ONLY' if len(structural) == len(checks) else 'TASK_BEHAVIOR_UNVERIFIED'
        if structural:
            facts.append({'id': 'F' + str(len(facts) + 1).zfill(4), 'room_id': room['id'],
                          'code': 'STRUCTURAL_GATE_ONLY' if strength == 'STRUCTURAL_ONLY' else 'STRUCTURAL_GATE_PRESENT',
                          'observed': 'Presence/shape checks are configured. Output bytes or required keys do not establish a useful task result.',
                          'source': 'board:' + board_id + '/rooms/' + room['id'] + '/checks',
                          'issue': strength == 'STRUCTURAL_ONLY'})
        plans.append({'room_id': room['id'], 'status': 'PROPOSAL', 'gate_strength': strength,
                      'independent_oracle': 'UNRESOLVED',
                      'configured_checks': [{'path': c.get('path'), 'kind': c.get('kind')} for c in checks],
                      'cases': [
                          {'kind': 'positive', 'proposal': 'Supply a representative actual input and independently establish its task-correct output.'},
                          {'kind': 'negative', 'proposal': 'Choose a task-derived wrong output that the independent oracle must reject.'},
                          {'kind': 'input_change', 'proposal': 'Change an input fact and independently establish the required output change or invariant.'}],
                      'note': 'No new expected values or checks are invented or applied. Verify the oracle and run cases before judging task behavior.'})
    return plans


def inspect_room_test(service, room_ids, request_id=None):
    """Return source-backed configuration, proposals and verified run evidence only."""
    board = service.dungeon_map.load()
    scoped = test_scope(board, room_ids)
    evidence, staged = _run_evidence(service, board, room_ids, request_id)
    facts = collect_facts(board, scoped['rooms'], scope='room', staged=staged)
    for room in scoped['rooms']:
        if not room.get('outputs'):
            facts.append({'id': 'F' + str(len(facts) + 1).zfill(4), 'room_id': room['id'], 'code': 'OUTPUTS_UNDECLARED',
                          'observed': 'No output artifact is declared; this configuration does not define an observable deliverable.',
                          'source': 'board:' + board['dungeon_id'] + '/rooms/' + room['id'] + '/outputs', 'issue': True})
    gate_plan = _gate_plan(scoped['rooms'], facts, board['dungeon_id'])
    blockers = [fact['observed'] for fact in facts if fact['issue']] + evidence.pop('request_blockers', [])
    included = [r['id'] for r in scoped['rooms']]
    edges = _links(board)
    rows = [{'id': r['id'], 'label': r.get('label') or r['id'], 'selected': r['id'] in room_ids,
             'readiness': diagnostic_readiness(r), 'outputs': output_artifacts(r),
             'predecessors': _neighbors(r['id'], edges, upstream=True),
             'successors': _neighbors(r['id'], edges, upstream=False)} for r in scoped['rooms']]
    return {'board_id': board['dungeon_id'], 'board_revision_id': board.get('revision_id'),
            'selected_room_ids': list(room_ids), 'included_room_ids': included, 'rooms': rows,
            'facts': facts, 'blockers': blockers, 'gate_plan': gate_plan, 'proposals': _proposals(board, room_ids, set(included), edges), **evidence}
