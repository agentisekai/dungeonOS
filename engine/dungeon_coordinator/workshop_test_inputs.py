"""Owner-selected planner files become ordinary, unqueued representative Test inputs."""
import base64
from copy import deepcopy
import re

from .doctor_sessions import digest
from .level_api import input_slots
from .module_evidence import files
from .room_tester import test_scope


def binding_slots(board, room_id):
    scoped = test_scope(board, [room_id])
    reserved = {'in/task.txt'}
    if scoped.get('intake_fields'):
        reserved.add(scoped.get('intake_output'))
    return sorted(path for path in input_slots(scoped) if path.startswith('in/') and path not in reserved)


def _applied(workbench, session_id, revision):
    from .room_interview import _record
    record, _source = _record(workbench, session_id)
    applied = record.get('applied') or {}
    if type(revision) is not int or record['revision'] != revision or applied.get('session_revision') != revision:
        raise ValueError('Create the candidate from this current workshop revision before selecting its test inputs')
    board = workbench.service.dungeon_map.load()
    if (board['dungeon_id'], board.get('revision_id')) != (applied['board_id'], applied['revision_id']):
        raise ValueError('Open the exact applied candidate before preparing its representative inputs')
    if not record.get('module_build_context'):
        raise ValueError('This workshop has no confirmed module-plan evidence; attach test files in Room Tester')
    return record, board


def _selection(bindings, slots, artifacts):
    if not isinstance(bindings, dict) or not 1 <= len(bindings) <= 8:
        raise ValueError('Select one to eight supplied files for explicit external input slots')
    by_id = {item['artifact_id']: item for item in artifacts}
    if any(not isinstance(path, str) or path not in slots or not isinstance(identity, str) or identity not in by_id
           for path, identity in bindings.items()):
        raise ValueError('Select a current confirmed artifact and a declared external input; prompt, upstream and generated inputs cannot be overwritten')
    if len(set(bindings.values())) != len(bindings):
        raise ValueError('Use each supplied artifact once; duplicate input copies need an explicit room or script')
    return [(path, by_id[identity]) for path, identity in sorted(bindings.items())]


def _usable_name(name):
    return bool(re.fullmatch(r'[\w .()-]{1,120}\.(?:txt|md|json|csv|diff|py)', name, re.IGNORECASE))


def _payloads(selected):
    reserved = {item['name'].casefold() for _path, item in selected if _usable_name(item['name'])}
    used, attachments, bindings, origins = set(), [], {}, []
    for index, (path, item) in enumerate(selected, 1):
        name = item['name']
        if not _usable_name(name):
            name = next('evidence_' + str(number).zfill(2) + '.txt' for number in range(index, index + len(selected) + 1)
                        if ('evidence_' + str(number).zfill(2) + '.txt').casefold() not in reserved | used)
        used.add(name.casefold())
        attachments.append({'name': name, 'base64': base64.b64encode(item['text'].encode()).decode()})
        bindings[name] = path
        origins.append({'input_path': path, 'attachment_name': name, **{key: item[key] for key in ('artifact_id', 'name', 'sha256', 'bytes', 'encoding')}})
    return attachments, bindings, origins


def _request(workbench, record, board, selected):
    session_id, revision = record['session_id'], record['revision']
    context = record['module_build_context']
    attachments, bindings, origins = _payloads(selected)
    requests = workbench.service.requests
    # A concurrently admitted request must not be overwritten by its origin annotation.
    with requests.lock:
        request = requests.prepare(record['applied']['test_prompt'], attachments=attachments,
            attachment_bindings=bindings, board_id=board['dungeon_id'], board_revision_id=board['revision_id'],
            mode='test', test_room_ids=[record['room_id']], privacy_mode='local-only')
        for path, item in selected:
            if request['starter_files'].get(path, '').encode() != item['text'].encode():
                raise ValueError('Prepared input differs from the exact selected evidence bytes; no test was started')
        # The ordinary preparer may do I/O while another editor changes the active map.
        _applied(workbench, session_id, revision)
        origin = {'schema': 'workshop-evidence-inputs-v1', 'scope': 'INPUT_ORIGIN_ONLY',
                  'workshop_session_id': session_id, 'workshop_revision': revision, 'module_packet_id': context['packet_id'],
                  'board_id': board['dungeon_id'], 'board_revision_id': board['revision_id'], 'bindings': origins}
        request['input_origin'] = origin
        requests._write(request)
    return request, origin


def prepare(workbench, session_id, *, revision, evidence_bindings):
    record, board = _applied(workbench, session_id, revision)
    context = record['module_build_context']
    parent = workbench._read(context['session_id'])
    selected = _selection(evidence_bindings, binding_slots(board, record['room_id']), files(workbench, parent))
    request, origin = _request(workbench, record, board, selected)
    record['test_input_selection'] = {'workshop_revision': revision, 'board_id': board['dungeon_id'],
        'board_revision_id': board['revision_id'], 'evidence_bindings': deepcopy(evidence_bindings), 'request_id': request['request_id'],
        'input_origin_digest': digest(origin)}
    workbench._write(record)
    return {'request_id': request['request_id'], 'state': request['state'], 'board_id': board['dungeon_id'],
            'board_revision_id': board['revision_id'], 'input_origin': origin, 'queued': False,
            'qualification': 'UNTESTED_INPUTS', 'blockers': request['blockers'],
            'selection': deepcopy(record['test_input_selection'])}
