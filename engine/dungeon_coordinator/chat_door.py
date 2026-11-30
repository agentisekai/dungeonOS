"""The chat door (setting chat_door): the few things a chat needs from the engine, as small answers.

A chat (Claude, ChatGPT) reaches the engine through a connector. It cannot run scripts, cannot wait minutes inside
one tool call and cannot read a reply of several megabytes. The addresses the console uses assume all three. This
file adds four addresses that do not:

  GET  /api/chat-door/modules                      every installed module: what it is for and which files it needs
  POST /api/chat-door/run                          start a run on a named module with pasted material; answers at once
  GET  /api/chat-door/runs/<request_id>            where that run stands; when it has cleared, the piece it made
  GET  /api/chat-door/runs/<request_id>/file/<path>   one checked result file as text

One setting, absent by default, and with it absent nothing changes (the addresses answer 404):

  "chat_door": true

What a run is and what passes is not decided here. A run is prepared and started by the same calls the front
assistant uses (prepared as a normal run; only a module that has not passed its tests is prepared as a Test run),
the dungeon open on screen is not touched, and results are read through the checked results route, so a file that
changed after its gate is never shown. Who may call is not decided here either: the addresses sit in the server's
own tables behind the same checks as every other address. No machine, network name or port appears in this file.
Privacy is the caller's option: `privacy_mode` is handed to the request as given, and when it is left out the
engine's own default for the module applies.
"""
import base64
import json
import re
import threading

_MODULE = re.compile(r'[A-Za-z0-9_.-]{1,120}\Z')
_REQUEST = re.compile(r'req_[a-f0-9]{12}\Z')
_MATERIAL_LIMIT = 1024 * 1024          # all pasted material of one run, in bytes
_FILE_VIEW = 200_000                   # characters of one result file shown at a time
_ENDED = ('CLEARED', 'ANDON', 'FAILED')
_start_errors = {}                     # request_id -> why its start did not go through (this process only)


def on(service):
    return (getattr(service, 'config', None) or {}).get('chat_door') is True


def post_actions(service):
    """For http_server._build_post_actions: {} unless the setting is on."""
    return {'/api/chat-door/run': lambda payload: start(service, payload)} if on(service) else {}


def get_response(service, path):
    """For http_server._get_prefix_response: None (so: not found) unless the setting is on."""
    if not on(service):
        return None
    rest = path.removeprefix('/api/chat-door/')
    try:
        if rest == 'modules':
            return 200, modules(service), 'application/json'
        if rest.startswith('runs/'):
            request_id, mark, file_path = rest.removeprefix('runs/').partition('/file/')
            if mark:
                return 200, result_file(service, request_id, file_path), 'application/json'
            return 200, read(service, request_id), 'application/json'
    except (ValueError, OSError, KeyError, RuntimeError) as error:
        return 404, {'error': str(error)[:500]}, 'application/json'
    return None


def _needs(service, module_id):
    from .fox_chat import _needs as needs
    return needs(service, module_id)


def modules(service):
    """Every installed module in a few words. Reads only, no model."""
    from .front_door import _what_it_is_for
    rows = []
    for row in service.dungeon_map.list_boards().get('boards', []):
        module_id = str(row.get('board_id') or '')
        if not module_id:
            continue
        about = _what_it_is_for(service, module_id) or {}
        try:
            saved = service.dungeon_map.read_board(module_id)
        except (OSError, ValueError, KeyError):
            saved = {}
        rows.append({'module_id': module_id, 'name': str(row.get('label') or module_id)[:200], 'rooms': row.get('room_count', 0),
                     'what_for': str(about.get('does') or '')[:300], 'needs': _needs(service, module_id),
                     'hands_back': [str(p) for p in about.get('hands_back') or []][:3],
                     # a path Pathfinder kept is listed, and marked: it is not an installed, tested module
                     'made_by_pathfinder': saved.get('made_by') == 'pathfinder' or bool(saved.get('crystallized_from_run_id'))})
    return {'modules': rows, 'count': len(rows)}


def _given(needs, material):
    """Which pasted text is which starter file. Returns (files by path, still missing, why not)."""
    if material in (None, '', {}):
        return {}, list(needs), ''
    if isinstance(material, str):
        if not needs:
            return {}, [], 'This module takes no file. Put what it needs in the request itself.'
        if len(needs) > 1:
            return {}, list(needs), 'This module needs more than one file. Give material as an object: file name to text.'
        return {needs[0]: material}, [], ''
    if not isinstance(material, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in material.items()):
        raise ValueError('material is text, or an object of file name to text')
    by_name = {path.rsplit('/', 1)[-1]: path for path in needs}
    files = {}
    for name, body in material.items():
        path = name if name in needs else by_name.get(name.rsplit('/', 1)[-1])
        if path is None:
            return {}, list(needs), 'This module has no starter file called ' + name[:80] + '.'
        files[path] = body
    return files, [path for path in needs if path not in files], ''


def start(service, payload):
    """Start a run on one named module. Answers as soon as the request is prepared; the gates are proven and
    the rooms run after that, and `read` says where it stands."""
    if not isinstance(payload, dict) or not {'module_id', 'request'} <= set(payload) <= {'module_id', 'request', 'material', 'privacy_mode'}:
        raise ValueError('A run takes module_id, request and, when the module needs files, material; privacy_mode is optional')
    module_id, text, privacy = payload['module_id'], payload['request'], payload.get('privacy_mode')
    if not isinstance(module_id, str) or not _MODULE.fullmatch(module_id):
        raise ValueError('Unknown module')
    if privacy is not None and (not isinstance(privacy, str) or not 0 < len(privacy) <= 32):
        raise ValueError('privacy_mode is one of the modes the engine lists')
    needs = _needs(service, module_id)
    files, missing, why = _given(needs, payload.get('material'))
    if why or missing:
        return {'state': 'NEEDS_INPUT', 'module_id': module_id, 'needs': needs, 'missing': missing,
                'why': why or 'Paste the text for: ' + ', '.join(path.rsplit('/', 1)[-1] for path in missing)}
    if sum(len(body.encode('utf-8')) for body in files.values()) > _MATERIAL_LIMIT:
        raise ValueError('Pasted material is over 1 MB')
    attachments, bindings = [], {}
    for path, body in files.items():
        name = path.rsplit('/', 1)[-1]
        attachments.append({'name': name, 'base64': base64.b64encode(body.encode('utf-8')).decode('ascii')})
        bindings[name] = path
    with service.dungeon_map.viewing(module_id):
        extra = {}
        if bindings:
            level = service.dungeon_map.load()
            extra = {'attachment_bindings': bindings, 'board_id': level['dungeon_id'], 'board_revision_id': level.get('revision_id')}
        if privacy:
            extra['privacy_mode'] = privacy
        record = service.requests.prepare(text, mode='use', attachments=attachments or None, **extra)
        tested = (record.get('normal_use_readiness') or {}).get('state') == 'SMOKE_READY'
        if not tested:
            record = service.requests.prepare(text, mode='test', attachments=attachments or None, **extra)
    answer = {'request_id': record['request_id'], 'module_id': module_id, 'mode': record['mode'], 'tested': tested,
              'privacy_mode': record.get('privacy_mode'), 'state': record['state']}
    if record['state'] != 'PREPARED':
        answer.update(missing=list(record.get('missing_inputs') or []), blockers=[str(b)[:300] for b in record.get('blockers') or []][:6])
        return answer

    def go():
        try:
            with service.dungeon_map.viewing(module_id):
                service.requests.run(record['request_id'])
        except Exception as error:  # noqa: BLE001  whatever stopped the start is said when the run is read
            _start_errors[record['request_id']] = str(error)[:500]

    threading.Thread(target=go, name='chat-door-start', daemon=True).start()
    answer.update(state='STARTING', note='Started. Read it again in a little while with its request_id.'
                  + ('' if tested else ' This module has not passed its tests yet, so this is a Test run.'))
    return answer


def _progress(service, job_id):
    cleared, last = set(), None
    try:
        with (service.root / 'jobs' / job_id / 'events.jsonl').open(encoding='utf-8') as handle:
            for line in handle:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get('event') == 'room_attempt_completed' and event.get('cleared'):
                    cleared.add(event.get('room_id'))
                if event.get('room_id'):
                    last = event.get('room_id')
    except OSError:
        pass
    return len(cleared), last


def read(service, request_id):
    """Where one run stands, in a small answer. When it has cleared: the piece it made and the names of its files."""
    if not isinstance(request_id, str) or not _REQUEST.fullmatch(request_id):
        raise ValueError('Unknown run')
    record = service.requests.get(request_id)
    answer = {'request_id': request_id, 'module_id': record.get('board_id'), 'mode': record.get('mode'),
              'privacy_mode': record.get('privacy_mode'), 'state': record.get('state')}
    job_id = record.get('job_id')
    if not job_id:
        if request_id in _start_errors:
            answer.update(state='NOT_STARTED', why=_start_errors[request_id])
        elif record.get('blockers'):
            answer.update(blockers=[str(b)[:300] for b in record['blockers']][:6])
        elif record.get('state') == 'PREPARED':
            answer.update(state='STARTING', note='Its gates are being proven; the rooms start after that.')
        return answer
    job = service.store.get_job(job_id)
    done, last = _progress(service, job_id)
    answer.update(state=job.status, job_id=job_id, rooms=len(record.get('board_room_map') or {}), rooms_cleared=done, ended=job.status in _ENDED)
    if job.status == 'CLEARED':
        from .fox_chat import _result_words
        result = service.requests._verified_results(request_id)
        answer['result'] = _result_words(service, request_id) or ''
        answer['files'] = [{'path': item.get('path'), 'bytes': item.get('bytes')} for item in result.get('files') or []
                           if str(item.get('path', '')).startswith('out/')][-60:]
    elif job.status in _ENDED:
        from .front_door import what_went_wrong
        wrong = what_went_wrong(service, request_id) or {}
        answer.update(stopped_at=wrong.get('label') or last, why=str(wrong.get('summary') or 'The run stopped; no report was kept.')[:2000])
    else:
        answer['last_room'] = last
    return answer


def result_file(service, request_id, path):
    """One result file of a cleared run, as text, read through the checked results route."""
    if not isinstance(request_id, str) or not _REQUEST.fullmatch(request_id):
        raise ValueError('Unknown run')
    result = service.requests._verified_results(request_id)
    if not result.get('ready'):
        raise ValueError('That run has no checked results (state ' + str(result.get('state')) + ')')
    for item in result.get('files') or []:
        if item.get('path') == path:
            body = base64.b64decode(item.get('base64') or '').decode('utf-8', errors='replace')
            return {'request_id': request_id, 'path': path, 'bytes': item.get('bytes'), 'sha256': item.get('sha256'),
                    'text': body[:_FILE_VIEW], 'cut': len(body) > _FILE_VIEW}
    raise ValueError('That run has no result file called ' + str(path)[:120])
