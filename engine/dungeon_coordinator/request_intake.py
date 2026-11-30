"""Local request custody and nested requirement accounting for the Pathfinder front desk."""
from __future__ import annotations

import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import uuid
import threading

from dsh.scoped_engine import split_nested_tokens, verify_sudoku_handle_balance, propagate_statement_changes

from .room_readiness import room_readiness, effective_inputs
from .source_fidelity import CREDENTIAL_PATTERN
from .worker import checked_path
from .level_api import input_slots, level_issues


_REQUEST = re.compile(r'req_[a-f0-9]{12}')
_CLIENT_KEY = re.compile(r'[A-Za-z0-9._:-]{1,160}')
_SYMBOL = re.compile(r'\[[A-Z]+:\s*[A-Z]_\d{2,}\]')


def _test_board(board, selected, mode, route=None):
    if route is not None:
        # a run enters only its route (route_scope.py); Test or normal use
        from .route_scope import route_scope
        return route_scope(board, route)
    if selected is None:
        return board
    if mode != 'test':
        raise ValueError('A focused room selection requires test mode')
    from .room_tester import test_scope
    scoped = test_scope(board, selected)
    if scoped.get('intake_fields') and scoped.get('intake_output') not in input_slots(scoped):
        scoped.pop('intake_fields', None)
        scoped.pop('intake_output', None)
    return scoped


def _compile_request(service, board, record):
    from .level_compiler import compile_level_board
    selected = deepcopy(_test_board(board, record.get('test_room_ids'), record['mode'], record.get('route')))
    selected.setdefault('levels', [])
    return compile_level_board(selected, service.designer, starter_overrides=record['starter_files'])


class RequestIntake:
    def __init__(self, service):
        self.service = service
        self.root = service.root / 'requests'
        self.root.mkdir(exist_ok=True)
        self.lock = threading.RLock()

    def _by_client_key(self, client_key):
        """The request an earlier call created with this client key, if any."""
        for path in sorted(self.root.glob('req_*/request.json')):
            try:
                record = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if record.get('client_key') == client_key:
                return record
        return None

    def get(self, request_id):
        if not isinstance(request_id, str) or not _REQUEST.fullmatch(request_id):
            raise ValueError('Invalid request ID')
        return json.loads((self.root / request_id / 'request.json').read_text())

    def _write(self, record):
        path = self.root / record['request_id'] / 'request.json'
        tmp = path.with_suffix('.new')
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2))
        tmp.replace(path)

    def prepare(self, prompt, *, attachments=None, mode='use', reuse_request_id=None, test_room_ids=None,
                attachment_bindings=None, board_id=None, board_revision_id=None, input_values=None,
                privacy_mode=None, pathfinder=False, client_key=None, route=None):
        self._validate_prompt(prompt)
        if route is not None:
            if self.service.config.get('route_runs') is not True:
                raise ValueError('Route runs are not switched on here (setting route_runs: true)')
            if test_room_ids is not None:
                raise ValueError('Give a route or a room test selection, not both')
            from .route_scope import check_selection
            check_selection(route)
        if client_key is not None:
            if not isinstance(client_key, str) or not _CLIENT_KEY.fullmatch(client_key):
                raise ValueError('Client key must be 1-160 letters, digits, dot, dash, underscore or colon')
            existing = self._by_client_key(client_key)
            if existing is not None:
                return existing
        if type(pathfinder) is not bool or (pathfinder and mode != 'test'):
            raise ValueError('Research gathering requires a Pathfinder Test request')
        return self._prepare(prompt, attachments=attachments, mode=mode, reuse_request_id=reuse_request_id,
            test_room_ids=test_room_ids, attachment_bindings=attachment_bindings,
            board_id=board_id, board_revision_id=board_revision_id, input_values=input_values,
            privacy_mode=privacy_mode, pathfinder=pathfinder, client_key=client_key, route=route)

    @staticmethod
    def _validate_prompt(prompt):
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt.encode()) > 4096:
            raise ValueError('Enter a request of 1–4096 bytes')
        if CREDENTIAL_PATTERN.search(prompt):
            raise ValueError('Credential-like material must be removed from the request')

    def _prepare(self, prompt, *, attachments, mode, reuse_request_id, test_room_ids,
                 attachment_bindings, board_id, board_revision_id, input_values, privacy_mode, pathfinder,
                 client_key=None, route=None):
        if mode not in ('use', 'test'):
            raise ValueError('Request mode must be use or test')
        attachments = attachments or []
        previous = self.get(reuse_request_id) if reuse_request_id else None
        from .run_privacy import privacy_mode as select_privacy, request_privacy_holds, default_privacy_mode
        privacy_mode = select_privacy(privacy_mode, previous=previous,
                                      default=default_privacy_mode(self.service.config, self.service.dungeon_map.load()))
        if reuse_request_id:
            attachments = self._reuse_attachments(reuse_request_id, attachments)
        most = self.service.config.get('request_attachments', 12)
        most = most if type(most) is int and 12 <= most <= 256 else 12
        if not isinstance(attachments, list) or len(attachments) > most:
            raise ValueError(f'Attach at most {most} files')
        full_board = self.service.dungeon_map.load()
        board = _test_board(full_board, test_room_ids, mode, route)
        bindings = self._attachment_bindings(full_board, board, attachments, attachment_bindings, previous,
                                             board_id, board_revision_id)
        prepared_attachments = self._prepare_attachments(attachments, board, bindings)
        request_id = 'req_' + uuid.uuid4().hex[:12]
        folder = self.root / request_id
        folder.mkdir()
        (folder / 'attachments').mkdir()
        starter, documents, files, blockers = self._stage_attachments(folder, prepared_attachments, prompt.strip(), bindings)
        from .request_parameters import stage_parameters
        parameters = stage_parameters(board, input_values, starter, documents, previous=previous)
        starter = self._validate_sources(starter)
        tokens = self._tokenize_documents(starter, documents)
        slots = input_slots(board)
        from .research_inputs import planned_research_inputs
        planned = planned_research_inputs(board, starter) if pathfinder else {}
        missing = sorted(slots - starter.keys() - planned.keys())
        if missing:
            blockers.append('Supply required input files: ' + ', '.join(missing))
        blockers.extend(level_issues(board))
        blockers.extend(request_privacy_holds(self.service.config, board['rooms'], privacy_mode, full_board))
        from .data_policy import host_room_blockers
        for room in board['rooms']:
            blockers.extend(f"{room.get('label') or room['id']}: {b}" for b in room_readiness(room)['blockers'])
            blockers.extend(f"{room.get('label') or room['id']}: {b}" for b in host_room_blockers(self.service.config, room))
        from .room_qualification import capture_room_versions, board_qualification
        versions = capture_room_versions(self.service, board)
        qualification = board_qualification(self.service, board, versions=versions) if mode == 'use' else None
        if qualification:
            blockers.extend(qualification['holds'])
        state = ('NEEDS_INPUT' if parameters and parameters['state'] == 'NEEDS_INPUT'
                 else 'NEEDS_CONFIGURATION' if blockers else 'PREPARED')
        record = {'request_id': request_id, 'mode': mode, 'state': state, 'privacy_mode': privacy_mode,
                  'prompt': prompt, 'board_id': board['dungeon_id'], 'board_revision_id': board.get('revision_id'),
                  'attachments': files, 'starter_files': starter, 'requirement_documents': tokens,
                  'attachment_bindings': bindings, 'input_slots': sorted(slots), 'missing_inputs': missing,
                  'symbol_table': {}, 'blockers': blockers,
                  'test_room_ids': test_room_ids,
                  **({'route': route, 'route_scope': board.get('route_scope')} if route is not None else {}),
                  'room_versions': {rid: info['version_id'] for rid, info in versions.items()},
                  'room_runtime_identities': {rid: info['runtime_identity'] for rid, info in versions.items()},
                  'normal_use_readiness': qualification,
                  'control_plane': 'deterministic', 'routing_mode': 'selected_dungeon',
                  'front_desk_integration': 'CAPTURE_ONLY_PATHFINDER_PENDING', 'assignments': []}
        if pathfinder:
            record['research_inputs'] = planned
        if parameters is not None:
            record['input_parameters'] = parameters
        if reuse_request_id:
            record['input_reuse_request_id'] = reuse_request_id
        if client_key is not None:
            record['client_key'] = client_key
        self._write(record)
        return record

    @staticmethod
    def _tokenize_documents(starter, documents):
        tokens = []
        for index, document in enumerate(documents, 1):
            cut = split_nested_tokens(starter[document['input_path']])
            if cut['cell_count'] > 2048:
                raise ValueError('This document needs a bounded extraction or splitting step before routing')
            tokens.append({'document_id': f'D{index:02d}', 'name': document['name'], **cut})
        return tokens

    @staticmethod
    def _binding_context(full_board, bindings, previous, board_id, revision):
        identity = (full_board['dungeon_id'], full_board.get('revision_id'))
        if (board_id is not None or revision is not None) and (board_id, revision) != identity:
            raise ValueError('The dungeon changed; review attachment inputs against its current revision')
        if bindings is None:
            bindings = (previous or {}).get('attachment_bindings') or {}
            board_id, revision = (previous or {}).get('board_id'), (previous or {}).get('board_revision_id')
        if bindings and ((board_id, revision) != identity or not revision):
            raise ValueError('Explicit attachment bindings require the exact current board and revision')
        return bindings

    @staticmethod
    def _attachment_bindings(full_board, board, attachments, bindings, previous, board_id, revision):
        bindings = RequestIntake._binding_context(full_board, bindings, previous, board_id, revision)
        if not isinstance(bindings, dict) or len(bindings) > max(12, len(attachments)):
            raise ValueError('Attachment bindings must map up to 12 file names to declared input paths')
        names = {attachment.get('name') for attachment in attachments if isinstance(attachment, dict)
                 and isinstance(attachment.get('name'), str)}
        slots = input_slots(board) - {'in/task.txt'}
        if any(not isinstance(name, str) or name not in names or not isinstance(path, str) or path not in slots
               for name, path in bindings.items()):
            raise ValueError('Choose a declared external input for each bound attachment; the task prompt input is reserved')
        if len({path.casefold() for path in bindings.values()}) != len(bindings):
            raise ValueError('Attachments cannot bind to the same input path')
        return dict(bindings)

    def _validate_sources(self, starter):
        # Keep local custody/source hashes exact. External substitution belongs at
        # the final provider boundary, not in every internal room's saved inputs.
        for text in starter.values():
            if _SYMBOL.search(text):
                raise ValueError('Source contains literal token-like text; bind an explicit literal-handle adapter')
            if CREDENTIAL_PATTERN.search(text):
                raise ValueError('Credential-like material must be removed from request inputs')
        return dict(starter)

    def _reuse_attachments(self, request_id, attachments):
        if not isinstance(attachments, list):
            raise ValueError('Attachments must be a list')
        previous = self.get(request_id)
        replacements = {a.get('name') for a in attachments if isinstance(a, dict)}
        reused = []
        for file in previous['attachments']:
            if file['name'] in replacements:
                continue
            path = checked_path(self.root / request_id, 'attachments/' + file['name'])
            if path.stat().st_size > 1024 * 1024:
                raise ValueError('Stored attachment exceeds size limit')
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != file['sha256']:
                raise ValueError('Stored attachment changed; attach its current version explicitly')
            reused.append({'name': file['name'], 'base64': base64.b64encode(raw).decode()})
        return reused + attachments

    def _prepare_attachments(self, attachments, board, bindings):
        slot_names = input_slots(board)
        prepared, names, targets, total = [], set(), {'in/task.txt'}, 0
        for attachment in attachments:
            name, raw = self._decode_attachment(attachment)
            total += len(raw)
            if name in names or total > 2 * 1024 * 1024:
                raise ValueError('Attachment names must be unique; total attachments must be under 2 MiB')
            names.add(name)
            text, target, issues = self._bind_attachment(name, raw, slot_names, bindings.get(name))
            if text is not None:
                if target.casefold() in targets:
                    raise ValueError('Attachment would overwrite another request input: ' + target)
                targets.add(target.casefold())
            prepared.append((name, raw, text, target, issues))
        return prepared

    def _stage_attachments(self, folder, prepared, initial, bindings):
        for name, raw, _text, _target, _issues in prepared:
            (folder / 'attachments' / name).write_bytes(raw)
        return self._input_documents(prepared, initial, bindings)

    @staticmethod
    def _input_documents(prepared, initial, bindings):
        starter = {'in/task.txt': initial}
        documents = [{'name': 'request', 'input_path': 'in/task.txt'}]
        files, blockers = [], []
        for name, raw, text, target, issues in prepared:
            file = {'name': name, 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
            blockers.extend(issues)
            if text is None:
                file['state'] = 'NEEDS_READER_ADAPTER'
            else:
                starter[target] = text
                file.update(state='TEXT_STAGED', input_path=target,
                            binding_source='explicit' if name in bindings else 'filename')
                documents.append({'name': name, 'input_path': target})
            files.append(file)
        return starter, documents, files, blockers

    @staticmethod
    def _decode_attachment(attachment):
        if not isinstance(attachment, dict):
            raise ValueError('Each attachment must be a JSON object')
        name = attachment.get('name')
        if not isinstance(name, str) or name != Path(name).name or not re.fullmatch(r'[\w .()-]{1,120}', name) or len(name.encode()) > 200:
            raise ValueError('Attachment names must be simple file names')
        try:
            raw = base64.b64decode(attachment.get('base64', ''), validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError('Invalid attachment encoding') from exc
        if not raw or len(raw) > 1024 * 1024:
            raise ValueError('Each attachment must contain 1–1048576 bytes')
        if CREDENTIAL_PATTERN.search(raw.decode('utf-8', errors='ignore')):
            raise ValueError('Credential-like material must be removed from the attachment')
        return name, raw

    def _bind_attachment(self, name, raw, slot_names, explicit=None):
        try:
            text = raw.decode('utf-8')
            if '\x00' in text or Path(name).suffix.lower() not in {'.txt', '.md', '.json', '.csv', '.diff', '.py'}:
                raise UnicodeError('Not a supported text artifact')
        except UnicodeError:
            return None, None, [f'{name}: bind a reader/extraction script before a model can use this attachment.']
        if explicit is not None:
            return text, explicit, []
        matches = [p for p in slot_names if Path(p).name == name]
        issues = []
        if len(matches) > 1:
            issues.append(f'{name}: more than one input slot matches; choose an explicit binding.')
        if not matches:
            issues.append(f'{name}: bind this attachment to a room input before running.')
        target = matches[0] if len(matches) == 1 else 'in/attachments/' + name
        return text, target, issues

    def validate_frontier(self, request_id, assignments, *, allowed_nodes):
        record = self.get(request_id)
        if not isinstance(assignments, list) or len(assignments) > 256:
            raise ValueError('Provide at most 256 requirement assignments')
        known = {f"{d['document_id']}:{h}" for d in record['requirement_documents'] for h in d['expected_handles']}
        assigned = []
        for assignment in assignments:
            if assignment.get('node_id') not in allowed_nodes or not isinstance(assignment.get('handles'), list):
                raise ValueError('Assignments must target an eligible, versioned node')
            for handle in assignment['handles']:
                if handle not in known:
                    raise ValueError('Invented requirement handle')
                assigned.append(handle)
        checks = {}
        for document in record['requirement_documents']:
            prefix = document['document_id'] + ':'
            completed = [h[len(prefix):] for h in assigned if h.startswith(prefix)]
            checks[document['document_id']] = verify_sudoku_handle_balance(document['expected_handles'], completed)
        return {'balanced': all(c['balanced'] for c in checks.values()), 'documents': checks}

    @staticmethod
    def affected_statements(statements, updated_values):
        return propagate_statement_changes(deepcopy(statements), updated_values)

    def run(self, request_id):
        with self.lock:
            return self._run(request_id)

    def run_scout(self, request_id, *, max_steps=12):
        from .prepared_scout import run_prepared_scout
        return run_prepared_scout(self.service, request_id, max_steps=max_steps)

    def _run(self, request_id):
        record = self.get(request_id)
        if record.get('job_id'):
            return record
        if record['blockers'] or record.get('state') == 'NEEDS_INPUT':
            return record
        if record.get('research_inputs'):
            raise ValueError('Use Pathfinder to gather the declared research inputs or supply those files for a canonical Test')
        board = self.service.dungeon_map.load()
        if (board['dungeon_id'], board.get('revision_id')) != (record['board_id'], record.get('board_revision_id')):
            raise ValueError('The dungeon changed after request preparation; prepare again against its current contracts')
        try:
            from .room_qualification import mint_request_permit
            compiled = _compile_request(self.service, board, record)
            draft = compiled['draft']
            permit = mint_request_permit(self.service, record, draft)
            admitted = self.service.designer.admit(draft['draft_id'], draft['review_digest'],
                                                    execution_purpose=record['mode'], qualification_context=permit)
        except ValueError as exc:
            record.update(state='NEEDS_CONFIGURATION', blockers=[str(exc)])
        else:
            record = self.get(request_id)
            record.update(state='QUEUED', job_id=admitted['job_id'], draft_id=admitted['draft_id'],
                          board_room_map=draft['board_room_map'], board_level_map=draft.get('board_level_map') or {}, workspace=admitted.get('workspace'))
        self._write(record)
        return record

    def results(self, request_id):
        record = self.get(request_id)
        if record.get('scout_run_id') and not record.get('job_id'):
            from .scout_results import request_scout_results
            return request_scout_results(self.service, record)
        result = self._verified_results(request_id)
        if record.get('mode') == 'test' and result.get('ready'):
            from .room_qualification import record_smoke_reports
            try:
                result['room_reports'] = record_smoke_reports(self.service, record, result)
            except (ValueError, OSError, KeyError, TypeError) as error:
                result.update(room_reports=[], room_report_holds=[str(error)[:500]])
        return result

    def _verified_results(self, request_id):
        record = self.get(request_id)
        if not record.get('job_id'):
            return {'ready': False, 'state': record['state'], 'files': []}
        job = self.service.store.get_job(record['job_id'])
        if job.status != 'CLEARED':
            return {'ready': False, 'state': job.status, 'files': []}
        workspace = Path(record['workspace']).resolve(strict=True)
        allowed = (self.service.root / 'designer' / 'workspaces').resolve()
        if not workspace.is_relative_to(allowed):
            raise ValueError('Result workspace is outside this runner')
        draft = self.service.designer.get(record['draft_id'])
        fingerprints = (job.result_summary or {}).get('fingerprints') or {}
        prerequisites = {number for room in draft['rooms'] for number in room['depends_on']}
        files = []
        for number, room in enumerate(draft['rooms'], 1):
            for output in room['outputs']:
                path = checked_path(workspace, output)
                if path.stat().st_size > 1024 * 1024:
                    raise ValueError('Result artifact exceeds delivery size limit')
                raw = path.read_bytes()
                digest = hashlib.sha256(raw).hexdigest()
                if digest != fingerprints.get(room['id'] + ':' + output):
                    raise ValueError('Result artifact changed after verification; delivery held')
                files.append({'room_id': record['board_room_map'].get(room['id'], room['id']),
                              'role': 'intermediate' if number in prerequisites else 'terminal',
                              'path': output, 'bytes': len(raw), 'sha256': digest,
                              'base64': base64.b64encode(raw).decode()})
        return {'ready': True, 'state': job.status, 'files': files}
