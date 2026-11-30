"""Versioned diagnostic snapshots, dependency-ready interviews and recoverable repair forks."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import threading
import uuid

from .board_routes import board_node_id
from .doctor_evidence import collect_facts, interview_questions, diagnostic_readiness
from .doctor_runs import start_report, finish_report
from .room_readiness import room_readiness
from .source_fidelity import CREDENTIAL_PATTERN
from .skill_versions import fork_board
from .stations import get_station

_SESSION = re.compile(r'doc_[0-9a-f]{12}')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _script_version(station_id):
    try:
        return get_station(station_id)['sha256']
    except ValueError:
        return 'UNAVAILABLE'


def source_stamp(board):
    scripts = {r['station_id']: _script_version(r['station_id']) for r in board['rooms'] if r.get('station_id')}
    return digest({'board_id': board['dungeon_id'], 'rooms': [(r['id'], board_node_id(board['dungeon_id'], r), r.get('depends_on')) for r in board['rooms']],
                   'levels': board.get('levels'), 'exit_contract': board.get('exit_contract'), 'scripts': scripts})


def owner_text(value, *, optional=False, limit=500):
    if not isinstance(value, str) or len(value.encode()) > limit or any(ord(c) < 32 and c not in '\n\t' for c in value):
        raise ValueError(f'Diagnostic text must be under {limit} bytes')
    if CREDENTIAL_PATTERN.search(value):
        raise ValueError('Remove credential-like material from diagnostic answers')
    if not optional and not value.strip():
        raise ValueError('Enter an answer; an empty response does not settle a decision')
    return value.strip()


class DoctorWorkbench:
    def __init__(self, service):
        self.service = service
        self.root = service.root / 'doctor-sessions'
        (self.root / 'snapshots').mkdir(parents=True, exist_ok=True)
        (self.root / 'history').mkdir(exist_ok=True)
        self.lock = threading.RLock()

    def _read(self, session_id):
        if not isinstance(session_id, str) or not _SESSION.fullmatch(session_id):
            raise ValueError('Invalid doctor session ID')
        return json.loads((self.root / (session_id + '.json')).read_text())

    def _write(self, record):
        version = self.root / 'history' / (digest(record) + '.json')
        if not version.exists():
            version.write_text(json.dumps(record, indent=2, ensure_ascii=False))
        path = self.root / (record['session_id'] + '.json')
        temp = path.with_suffix('.new')
        temp.write_text(json.dumps(record, indent=2, ensure_ascii=False))
        temp.replace(path)
        return record

    def snapshot(self, record):
        key = record['snapshot_id']
        if not re.fullmatch('[0-9a-f]{64}', key):
            raise ValueError('Invalid diagnostic snapshot ID')
        snapshot = json.loads((self.root / 'snapshots' / (key + '.json')).read_text())
        if digest(snapshot) != key:
            raise ValueError('Diagnostic snapshot changed; create a new inspection')
        return snapshot

    def current(self, record):
        board = self.service.dungeon_map.read_board(record['board_id'])
        if record.get('mode') in ('room_build', 'module_build') and board.get('revision_id') != record.get('board_revision_id'):
            raise ValueError('Source board revision changed; start a new workshop')
        if record.get('mode') == 'room_build' and record.get('module_build_context') is not None:
            context = record['module_build_context']
            if (record['board_id'], record.get('board_revision_id')) != (context['board_id'], context['board_revision_id']):
                raise ValueError('Room workshop and builder context must name the same source board revision')
            current = self.build_interview('packet', session_id=context['session_id'],
                                          revision=context['revision'], review_digest=context['packet_id'])
            if digest(current) != digest(context):
                raise ValueError('The confirmed builder context changed; create a fresh room workshop')
        if source_stamp(board) != record['source_stamp']:
            raise ValueError('Source rooms, handoffs, exit gates or script versions changed; inspect again')
        return board

    def _question(self, record):
        answered = {a['question_id'] for a in record['answers']}
        return next((q for q in record['questions'] if q['id'] not in answered and set(q['depends_on']) <= answered), None)

    def get(self, session_id):
        with self.lock:
            record = self._read(session_id)
            if record.get('mode') == 'module_build':
                from .module_build import view
                return view(self, record)
            self.snapshot(record)
            for run in record['runs']:
                finish_report(self, record, run)
            self._write(record)
            result = deepcopy(record)
            result['snapshot'] = self.snapshot(record)
            result['next_question'] = self._question(record)
            result['source_changed'] = False
            try:
                current = self.current(record)
                if record.get('mode') in ('room_build', 'module_build') and current.get('revision_id') != record.get('board_revision_id'):
                    result['source_changed'] = True
            except (ValueError, OSError):
                result['source_changed'] = True
            return result

    @staticmethod
    def _scope_note(board, rooms, scope):
        if scope != 'level':
            return scope
        ids = {r['id'] for r in rooms}
        level = next((l for l in board.get('levels', []) if set(l['room_ids']) == ids), None)
        return 'Declared level: ' + level['label'] if level else 'Selected room group; not a declared level'

    def build_interview(self, action, **payload):
        from . import module_build, module_questioning, module_evidence, module_workflow, module_purposes
        actions = {'start': module_build.start, 'draft': module_build.save_draft, 'seed': module_build.seed, 'propose': module_build.propose, 'answer': module_build.answer,
                   'source-fact': module_build.source_fact, 'confirm': module_build.confirm,
                   'packet': module_build.packet, 'use-for-room': module_build.use_for_room,
                   'question-context': module_questioning.export_context, 'question-proposal': module_questioning.stage,
                   'accept-questions': module_questioning.accept, 'dismiss-questions': module_questioning.dismiss,
                   'evidence': module_evidence.attach, 'remove-evidence': module_evidence.remove,
                   'evidence-fact': module_evidence.check_fact,
                   'workflow-context': module_workflow.export_context, 'workflow-proposal': module_workflow.stage,
                   'workflow-apply': module_workflow.apply, 'workflow-dismiss': module_workflow.dismiss,
                   'purpose-proposal': module_purposes.stage, 'accept-purposes': module_purposes.accept,
                   'dismiss-purposes': module_purposes.dismiss, 'purpose-confirm': module_purposes.confirm,
                   'purpose-set': module_purposes.set_purpose, 'purpose-drop': module_purposes.drop}
        if action not in actions:
            raise ValueError('Unknown module-builder operation')
        with self.lock:
            return actions[action](self, **payload)

    def start_interview(self, room_id):
        from .room_interview import start
        with self.lock:
            return start(self, room_id)

    def interpret_source(self, session_id, *, revision, goal='', alias='local-worker'):
        from .source_interpreter import interpret_source
        return interpret_source(self, session_id, revision=revision, goal=goal, alias=alias)

    def revise_interview(self, session_id, question_id, value):
        from .room_interview import revise
        with self.lock:
            return revise(self, session_id, question_id, value)

    def preview_interview(self, session_id):
        from .room_interview import preview
        with self.lock:
            return preview(self, session_id)

    def apply_interview(self, session_id):
        from .room_interview import apply
        with self.lock:
            return apply(self, session_id)

    def prepare_interview_test(self, session_id, *, revision, evidence_bindings):
        from .workshop_test_inputs import prepare
        with self.lock:
            return prepare(self, session_id, revision=revision, evidence_bindings=evidence_bindings)

    def start(self, *, scope, room_ids=None, expected='', symptom='', request_id=None):
        with self.lock:
            if scope not in ('room', 'level', 'dungeon'):
                raise ValueError('Doctor scope must be room, level or dungeon')
            board = self.service.dungeon_map.load()
            rooms = self._select(board, scope, room_ids)
            expected, symptom = owner_text(expected, optional=True), owner_text(symptom, optional=True)
            staged = {}
            if request_id:
                request = self.service.requests.get(request_id)
                if (request['board_id'], request.get('board_revision_id')) != (board['dungeon_id'], board.get('revision_id')):
                    raise ValueError('The staged request belongs to a different board revision')
                staged = request['starter_files']
            snapshot = {'board_id': board['dungeon_id'], 'board_revision_id': board.get('revision_id'), 'scope': scope,
                        'scope_note': self._scope_note(board, rooms, scope),
                        'rooms': [{'id': r['id'], 'label': r.get('label') or r['id'], 'inputs': diagnostic_readiness(r)['inputs'],
                                   'outputs': r.get('outputs') or [], 'checks_digest': digest(r.get('checks'))} for r in rooms],
                        'facts': collect_facts(board, rooms, scope=scope, staged=staged)}
            key = digest(snapshot)
            target = self.root / 'snapshots' / (key + '.json')
            if not target.exists():
                target.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False))
            record = {'session_id': 'doc_' + uuid.uuid4().hex[:12], 'revision': 1, 'scope': scope,
                      'board_id': board['dungeon_id'], 'source_stamp': source_stamp(board), 'snapshot_id': key,
                      'expected': expected, 'symptom': symptom, 'answers': [], 'runs': [],
                      'questions': interview_questions(snapshot['facts'], rooms, expected=expected, symptom=symptom),
                      'repair_forks': [], 'status': 'UNVERIFIED_DIAGNOSIS'}
            self._write(record)
            return self.get(record['session_id'])

    @staticmethod
    def _select(board, scope, room_ids):
        ids = room_ids if room_ids is not None else []
        if not isinstance(ids, list) or any(not isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('Select distinct room IDs')
        rooms = board['rooms'] if scope == 'dungeon' else [r for r in board['rooms'] if r['id'] in ids]
        if not rooms or (scope != 'dungeon' and len(rooms) != len(ids)) or (scope == 'room' and len(rooms) != 1):
            raise ValueError('Select one room, a nonempty room group, or the whole dungeon')
        return rooms

    def answer(self, session_id, *, revision, question_id, answer):
        with self.lock:
            record = self._read(session_id)
            if record.get('mode') in ('room_build', 'module_build'):
                raise ValueError('Use typed room-workshop answers for this session')
            self.current(record)
            question = self._question(record)
            if revision != record['revision'] or not question or question_id != question['id']:
                raise ValueError('The interview changed; reload the next ready question')
            text = owner_text(answer)
            record['answers'].append({'question_id': question_id, 'answer': text, 'source': 'owner_statement_unverified', 'revision': revision})
            if question_id in ('goal', 'reproduction'):
                record['expected' if question_id == 'goal' else 'symptom'] = text
            record['revision'] += 1
            self._write(record)
            return self.get(session_id)

    def run(self, session_id, *, revision, producer='script', focus=0):
        with self.lock:
            record = self._read(session_id)
            if record.get('mode') in ('room_build', 'module_build'):
                raise ValueError('Room workshops create untested candidates; diagnosis report execution is separate')
            self.current(record)
            if revision != record['revision']:
                raise ValueError('The interview changed; reload before producing a report')
            start_report(self, record, producer, focus)
            self._write(record)
            return self.get(session_id)

    def repair(self, session_id, *, revision, room_id, instructions):
        with self.lock:
            record = self._read(session_id)
            if record.get('mode') in ('room_build', 'module_build'):
                raise ValueError('Use the room workshop preview and apply flow for this session')
            board = self.current(record)
            if revision != record['revision'] or self.service.dungeon_map.load()['dungeon_id'] != record['board_id']:
                raise ValueError('Open the inspected source board and reload the interview before creating a repair fork')
            selected = {r['id'] for r in self.snapshot(record)['rooms']}
            room = next((r for r in board['rooms'] if r['id'] == room_id and r['id'] in selected), None)
            if not room or room.get('station_id'):
                raise ValueError('Prompt repair requires an inspected model room; script edits need a versioned script candidate')
            text = owner_text(instructions, limit=1400)
            changed = {**room, 'mission': text, 'instructions': text}
            if room_readiness(changed)['blockers']:
                raise ValueError('Prompt editing cannot supply a missing adapter or source-procedure review')
            fork = fork_board(self.service.root, board, f"{board.get('label', 'Dungeon')} repair")
            target = next(r for r in fork['rooms'] if r['id'] == room_id)
            target.update(mission=text, instructions=text, qualification='FORK_UNTESTED')
            for item in fork['rooms']:
                item.pop('telemetry', None)
            fork.update(qualification='FORK_UNTESTED', workflow_eligible=False, doctor_session_id=session_id)
            saved = self.service.dungeon_map.save(fork)
            record['repair_forks'].append({'board_id': saved['dungeon_id'], 'revision_id': saved['revision_id'], 'status': 'UNTESTED'})
            record['revision'] += 1
            self._write(record)
            return saved
