"""The engine runs Python programs (setting python_programs: true; absent: every door here says it is off).

Owner, 2026-11-30: "I wanted this engine to run python programs next"; "i asked for the sandboxed environment,
the database, the fingerprinting"; "All the database calls stay"; "the mapping and graphing are all still
important". Asked which form a program takes, he chose both.

A program is a Python file that uses the `dungeon` library (program_lib/dungeon.py). It is handed to
POST /api/programs/run (tool program_run). The engine starts it as its own process and then:

  the calling form   every time the program calls a room, the library asks POST /api/programs/call. That ONE room
                     is saved as a one-room level, prepared and run as a Test on the engine's normal path: admitted,
                     run in its sandbox, judged by its own gate, written to the level store, the ledger and the
                     event record with its fingerprints, exactly like a room of any module. The verified files come
                     back to the program, which builds its typed result; a refused room comes back as a refusal
                     carrying what every try on the ladder said. Python's own `if` and `for` choose what runs next.
  the declared form  a program that prints a map (Module.module()) and calls nothing: the map is saved as a level
                     and run whole on the same path.

Nothing here runs a room itself: there is no second runner. What this file adds is the run record of a program
(runtime/programs/<run>/run.json: the program's fingerprint, every call with the fingerprints of what went in and
what came out and the engine run that holds its records) and, for the calling form, the map of what ran, with the
doors found from those fingerprints.

Setting python_programs_redact (absent or false: off). True: every file a call hands a room first goes through the
engine's privacy filter, and what comes back has the hidden details put back before the program sees it.

The program file itself is ordinary Python run as a process of the engine's account (python3 -I, a bare
environment, its own folder). It is the part that says which rooms run; the rooms are what runs sandboxed."""
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

SETTING, REDACT = 'python_programs', 'python_programs_redact'
OPEN = 'python_programs_open_run'  # true: a program is admitted once and its calls feed ONE open run (open_run.py)
_OPENED, _NOT_SAVED = {}, ('token', 'lock', 'open_lock', 'resume_cache')
_ENDED = ('CLEARED', 'ANDON', 'FAILED')
_RUN = re.compile(r'prun_[0-9a-f]{12}\Z')
_PATH = re.compile(r'(in|out)/[A-Za-z0-9_./-]{1,150}\Z')
_RUNS, _RUNS_LOCK, _STEP_LOCK = {}, threading.Lock(), threading.RLock()
_BOOT = ("import sys, runpy\nprogram, lib = sys.argv[1], sys.argv[2]\nsys.path.insert(0, lib)\nsys.argv = [program]\n"
         "runpy.run_path(program, run_name='__main__')\n")
_NOT_ROOM = ('depends_on', '_after', 'input_type', 'output_type', 'quest')


def _on(service):
    if service.config.get(SETTING) is not True:
        raise ValueError('Python programs are not switched on here (setting python_programs: true)')


def _sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else str(data).encode('utf-8')).hexdigest()


def _folder(service, run_id):
    if not isinstance(run_id, str) or not _RUN.fullmatch(run_id):
        raise ValueError('a program run id looks like prun_ and twelve letters or digits')
    return Path(service.root) / 'programs' / run_id


def _write(service, record):
    path = _folder(service, record['run_id']) / 'run.json'
    fresh = path.with_suffix('.new')
    fresh.write_text(json.dumps({k: v for k, v in record.items() if k not in _NOT_SAVED}, indent=1, ensure_ascii=False), encoding='utf-8')
    fresh.replace(path)


def _engine_address(service):
    port = getattr(service, 'http_port', None) or os.environ.get('DOS_PORT')
    if not port:
        raise ValueError('this engine does not know its own port (start it through its normal serve path)')
    return f'http://127.0.0.1:{int(port)}'


# ---------------------------------------------------------------------------------------------------------
# starting a program

def start(service, payload):
    """POST /api/programs/run. Body: program (the text of a Python file) or program_path (a file under one of the
    engine's approved work folders); name; request (text, the room input in/task.txt); files {starter path: text};
    mode ("test", the default, or "auto": normal use when every room has passed its tests) for the declared form.
    Answers at once with a run_id; read it with GET /api/programs/runs/<run_id>."""
    _on(service)
    text = payload.get('program')
    if text is None and payload.get('program_path'):
        chosen = Path(str(payload['program_path'])).resolve()
        roots = [Path(root).resolve() for root in service.config.get('approved_work_roots') or []]
        if not any(chosen.is_relative_to(root) for root in roots) or not chosen.is_file():
            raise ValueError('program_path must be a file under one of the approved work folders: ' + ', '.join(map(str, roots)))
        text = chosen.read_text(encoding='utf-8')
    if not isinstance(text, str) or not text.strip() or len(text.encode('utf-8')) > 2 * 1024 * 1024:
        raise ValueError('give the program as text (program) or as a file (program_path), up to 2 MB')
    files = payload.get('files') or {}
    if not isinstance(files, dict) or len(files) > 64 or any(not isinstance(p, str) or not _PATH.fullmatch(p) or '..' in p or not p.startswith('in/')
                                                              or not isinstance(body, str) for p, body in files.items()):
        raise ValueError('files is up to 12 starter files: {"in/<name>": text}')
    request = str(payload.get('request') or 'Run this program.')
    mode = payload.get('mode') or 'test'
    if mode not in ('test', 'auto'):
        raise ValueError('mode is "test" or "auto"')
    _engine_address(service)
    run_id = 'prun_' + secrets.token_hex(6)
    folder = _folder(service, run_id)
    (folder / 'files').mkdir(parents=True)
    (folder / 'lib').mkdir()
    (folder / 'cwd').mkdir()
    (folder / 'program.py').write_text(text, encoding='utf-8')
    shutil.copy2(Path(__file__).resolve().parent / 'program_lib' / 'dungeon.py', folder / 'lib' / 'dungeon.py')
    for path, body in files.items():
        target = folder / 'files' / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding='utf-8')
    record = {'run_id': run_id, 'name': str(payload.get('name') or 'program')[:120], 'state': 'RUNNING', 'form': None, 'mode': mode,
              'request': request, 'began': time.time(), 'program_sha256': _sha(text), 'program_bytes': len(text.encode('utf-8')),
              'library_sha256': _sha((folder / 'lib' / 'dungeon.py').read_bytes()),
              'starter_files': {path: _sha(body) for path, body in files.items()}, 'redaction': service.config.get(REDACT) is True,
              'calls': [], 'token': secrets.token_hex(16), 'lock': threading.Lock(), 'open_lock': threading.Lock(),
              'resume_from': str(payload.get('resume_from') or '') if service.config.get('python_programs_resume') is True else '',
              'resume_cache': (__import__('dungeon_coordinator.cross_run_recall', fromlist=['load_resume_cache']).load_resume_cache(service, payload.get('resume_from')) if service.config.get('python_programs_resume') is True and payload.get('resume_from') else {})}
    with _RUNS_LOCK:
        _RUNS[run_id] = record
    _write(service, record)
    threading.Thread(target=_drive, args=(service, record), name=run_id, daemon=True).start()
    return {'run_id': run_id, 'state': 'RUNNING', 'read': f'/api/programs/runs/{run_id}'}


def _drive(service, record):
    folder = _folder(service, record['run_id'])
    env = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'PYTHONIOENCODING': 'utf-8', 'DUNGEON_ENGINE': _engine_address(service),
           'DUNGEON_RUN': record['run_id'], 'DUNGEON_TOKEN': record['token'], 'DUNGEON_FILES': str(folder / 'files'),
           'DUNGEON_REQUEST': record['request']}
    if service.config.get(OPEN) is True:  # the library sends a wave as separate calls and may call ready rooms side by side
        workers = service.config.get('wave_workers', 1)
        env.update(DUNGEON_OPEN_RUN='1', DUNGEON_SIDE_BY_SIDE=str(2 * workers if type(workers) is int and 1 <= workers <= 16 else 2))
    began = time.monotonic()
    try:
        done = subprocess.run([sys.executable, '-I', '-c', _BOOT, str(folder / 'program.py'), str(folder / 'lib')], cwd=folder / 'cwd', env=env,
                              capture_output=True, timeout=int(service.config.get('python_program_seconds', 3600)))
        out, err, code = done.stdout[:8 * 1024 * 1024].decode('utf-8', 'replace'), done.stderr[-6000:].decode('utf-8', 'replace'), done.returncode
    except subprocess.TimeoutExpired:
        out, err, code = '', 'the program did not end in time', -1
    record.update(program_seconds=round(time.monotonic() - began, 1), exit_code=code, stderr=err[-3000:])
    (folder / 'stdout.txt').write_text(out, encoding='utf-8')
    declared = None
    try:
        parsed = json.loads(out) if out.lstrip().startswith('{') else None
        if isinstance(parsed, dict) and isinstance(parsed.get('rooms'), list) and parsed.get('dungeon_id'):
            declared = parsed
    except ValueError:
        declared = None
    calls = record['calls']
    record['form'] = 'calls and a declared map' if calls and declared else 'calls' if calls else 'declared map' if declared else 'nothing ran'
    if declared is None:
        record['said'] = out[-4000:]
    run = _OPENED.pop(record['run_id'], None)
    run = run if hasattr(run, 'feed') else None
    try:
        if run is not None and declared is not None and code == 0 and record['mode'] == 'test':
            # a program that called rooms and also printed a map: the map runs inside the same open run
            record['declared'] = _feed_declared(service, record, run, declared)
        if run is not None:
            record['open_run'] = {**(record.get('open_run') or {}), **run.close()}
            waited = time.monotonic()
            while time.monotonic() - waited < 30 and service.store.get_job(run.job_id).status not in _ENDED:
                time.sleep(0.1)
            record['open_run']['job_state'] = str(service.store.get_job(run.job_id).status)
            record['map'] = _save_map(service, record, run.map_rooms())
        elif calls:
            record['map'] = _map_of_calls(service, record)
        if code != 0:
            record['state'] = 'FAILED'
        elif declared is not None:
            if 'declared' not in record:
                record['declared'] = _run_declared(service, record, declared)
            record['state'] = record['declared']['state']
        elif calls:
            refused = [row['n'] for row in calls if row['state'] != 'CLEARED']
            record['state'] = 'ENDED'
            record['rooms_cleared'], record['rooms_refused'] = len(calls) - len(refused), refused
        else:
            record['state'] = 'NOTHING RAN'
    except Exception as error:  # noqa: BLE001 -- the run record must say what happened
        record.update(state='HELD', why=f'{type(error).__name__}: {error}'[:500])
        if run is not None and not run.finished.is_set():
            run.close('the program run was held: ' + record['why'][:200])
    try:
        if service.config.get('graphrag_recall') is True:
            record['graphrag'] = __import__('dungeon_coordinator.cross_run_recall', fromlist=['ingest_program_run']).ingest_program_run(service, record)
    except Exception as _ge:
        record['graphrag_error'] = str(_ge)[:200]
    record['ended'] = time.time()
    record['seconds'] = round(record['ended'] - record['began'], 1)
    _write(service, record)


# ---------------------------------------------------------------------------------------------------------
# one level on the engine's normal path

def _save_closed(service, board):
    store = service.dungeon_map
    with store.lock:
        open_id = store.active_summary()['dungeon_id']
        try:
            return store.save(board)
        finally:
            if open_id != board['dungeon_id']:
                store.load_board(open_id)


def _run_level(service, board, request, files, bindings, *, mode='test', wait=3000):
    """Save, prepare, run and follow one level. `files` {attachment name: text}, `bindings` {name: starter path}."""
    began = time.monotonic()
    out = {'state': 'HELD', 'request_id': None, 'job_id': None, 'said': '', 'files': {}, 'sha256': {}, 'mode': mode}
    attachments = [{'name': name, 'base64': base64.b64encode(body.encode('utf-8')).decode('ascii')} for name, body in files.items()]
    with _STEP_LOCK:
        saved = _save_closed(service, board)
        out['save_seconds'] = round(time.monotonic() - began, 2)
        with service.dungeon_map.viewing(saved['dungeon_id']):
            level = service.dungeon_map.load()
            extra = {'attachment_bindings': bindings, 'board_id': level['dungeon_id'], 'board_revision_id': level.get('revision_id')} if bindings else {}
            prepared = None
            if mode == 'auto':
                prepared = service.requests.prepare(request, mode='use', attachments=attachments or None, **extra)
                out['mode'] = 'use'
                if (prepared.get('normal_use_readiness') or {}).get('state') != 'SMOKE_READY':
                    prepared = None
            if prepared is None:
                prepared = service.requests.prepare(request, mode='test', attachments=attachments or None, **extra)
                out['mode'] = 'test'
            out['request_id'] = prepared.get('request_id')
            out['prepare_seconds'] = round(time.monotonic() - began - out['save_seconds'], 2)
            if prepared.get('state') != 'PREPARED':
                out.update(state='NOT PREPARED', said='; '.join(str(b)[:300] for b in (prepared.get('blockers') or [])[:4])
                           or 'missing: ' + ', '.join(prepared.get('missing_inputs') or []))
                return out
            before_start = time.monotonic()
            started = service.requests.run(prepared['request_id'])
            out['start_seconds'] = round(time.monotonic() - before_start, 2)
    out.update(job_id=started.get('job_id'), admit_seconds=round(time.monotonic() - began, 2))
    if not out['job_id']:
        out.update(state='NOT STARTED', said='; '.join(str(b)[:300] for b in (started.get('blockers') or [])[:4]))
        return out
    running, status, started_at = time.monotonic(), None, time.time()
    while time.monotonic() - running < wait:
        status = service.store.get_job(out['job_id']).status
        if status in _ENDED:
            break
        time.sleep(0.1)
    out.update(state=str(status), run_seconds=round(time.monotonic() - running, 2))
    if status == 'CLEARED':
        for item in service.requests._verified_results(out['request_id']).get('files') or []:
            out['files'][str(item['path'])] = base64.b64decode(item.get('base64') or '').decode('utf-8', 'replace')
            out['sha256'][str(item['path'])] = item.get('sha256')
    out['tries'], last = _tries(service, out['job_id'])
    try:  # how long the admitted run waited before its first room started
        first = json.loads((Path(service.root) / 'jobs' / out['job_id'] / 'events.jsonl').read_text(encoding='utf-8').splitlines()[0])
        out['picked_up_after_seconds'] = round(first['timestamp'] - started_at, 2)
    except (OSError, ValueError, KeyError, IndexError):
        pass
    if status != 'CLEARED':
        out['said'] = last or str(getattr(service.store.get_job(out['job_id']), 'andon_reason', None) or status)
    return out


def _tries(service, job_id):
    """What each try said, read from the engine's own event record of that run."""
    tries, last = [], ''
    try:
        with (Path(service.root) / 'jobs' / job_id / 'events.jsonl').open(encoding='utf-8') as handle:
            for line in handle:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get('event')
                if kind == 'room_attempt_started':
                    tries.append({'room': event.get('room_id'), 'by': event.get('implementation'), 'mode': event.get('mode')})
                elif kind == 'escalation_retry' and tries:
                    tries[-1]['handed_on_to'] = event.get('to_model')
                elif kind == 'room_attempt_completed' and tries:
                    for one in reversed(tries):  # the try this verdict belongs to (rooms of a group run side by side)
                        if one['room'] == event.get('room_id') and 'cleared' not in one:
                            one.update(cleared=bool(event.get('cleared')), said=str(event.get('detail') or '')[-600:])
                            if not one['cleared']:
                                last = f"{one['room']}: {one['said']}"
                            break
                elif kind == 'blocked':
                    last = str(event.get('reason') or '')[-600:]
                    if tries and 'cleared' not in tries[-1]:
                        tries[-1].update(cleared=False, said=last)
    except OSError:
        pass
    return tries, last


def records_of(service, job_id):
    """The records one engine run left: sandboxed attempts, gates, fingerprints, the level store, the ledger."""
    root = Path(service.root) / 'jobs' / str(job_id)
    found = {'job_id': job_id}
    kinds, marked = {}, 0
    try:
        for line in (root / 'events.jsonl').read_text(encoding='utf-8').splitlines():
            event = json.loads(line)
            kinds[event.get('event')] = kinds.get(event.get('event'), 0) + 1
            marked += 1 if event.get('input_hashes') else 0
    except (OSError, ValueError):
        pass
    found.update(sandboxed_attempts=kinds.get('room_attempt_completed', 0), gates_run=kinds.get('gate_completed', 0), events=sum(kinds.values()),
                 events_with_input_fingerprints=marked)
    store = root / 'level-store.sqlite'
    if store.is_file():
        try:
            database = sqlite3.connect(store.resolve().as_uri() + '?mode=ro', uri=True)
            try:
                found['level_store'] = {name: database.execute(f'select count(*) from {name}').fetchone()[0]
                                        for (name,) in database.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")}
            finally:
                database.close()
        except sqlite3.Error as error:
            found['level_store'] = {'error': str(error)[:200]}
    ledger = root / 'rooms-ledger.json'
    if ledger.is_file():
        try:
            rooms = json.loads(ledger.read_text()).get('rooms') or {}
            found['ledger'] = {'rooms': len(rooms), 'with_identity_fingerprints': sum(1 for row in rooms.values() if row.get('identity')),
                               'with_output_fingerprints': sum(1 for row in rooms.values() if row.get('outputs'))}
        except (OSError, ValueError):
            pass
    return found


# ---------------------------------------------------------------------------------------------------------
# the calling form: one call is one engine run, of one room or of a whole quest, level or module

def call(service, payload):
    """POST /api/programs/call (asked by the library inside a running program). Body: run_id, token, files
    {input path: text}, came_from {input field: "call:room.field"}, and either
      room   one room as Module writes it, or
      rooms  a list of rooms that belong together (a quest, a level, a known module) and name (what it is called).
    A group is ONE engine run: one admission, its rooms run in waves side by side as in any module, every room in
    its sandbox with its gate, one level store and one ledger for the group. (Owner, 2026-11-30: "we need to fix
    each room being its own call when running a quest or known module and level".)"""
    _on(service)
    record = _RUNS.get(payload.get('run_id'))
    if record is None or not secrets.compare_digest(str(payload.get('token') or ''), record['token']) or record['state'] != 'RUNNING':
        raise ValueError('no running program has that run id and token')
    if service.config.get(OPEN) is True:
        return _call_open(service, record, payload)
    if payload.get('wave') is not None:
        raise ValueError('a wave of separate calls needs the open run (setting python_programs_open_run: true)')
    one = payload.get('room')
    specs = [one] if one is not None else payload.get('rooms')
    files = payload.get('files') or {}
    if not isinstance(specs, list) or not specs or len(specs) > 4000 or any(
            not isinstance(spec, dict) or not isinstance(spec.get('id'), str) or not isinstance(spec.get('inputs'), list)
            or not isinstance(spec.get('outputs'), list) for spec in specs):
        raise ValueError('give room (one room) or rooms (a list); each needs an id, inputs and outputs')
    if not isinstance(files, dict) or any(not isinstance(p, str) or not _PATH.fullmatch(p) or '..' in p or not isinstance(b, str) for p, b in files.items()):
        raise ValueError('files is {input path: text}')
    name = specs[0]['id'] if one is not None else str(payload.get('name') or 'group')[:100]
    writer = {}
    for spec in specs:
        for path in spec['outputs']:
            if path in writer:
                raise ValueError(f"{spec['id']} and {writer[path]} both write {path}")
            writer[path] = spec['id']
    outside = list(dict.fromkeys(path for spec in specs for path in spec['inputs'] if path not in writer and path != 'in/task.txt'))
    missing = [path for path in outside if path not in files]
    with record['lock']:
        number = len(record['calls']) + 1
        row = {'n': number, 'room': name, 'rooms': len(specs),
               'kind': ('script' if specs[0].get('station_id') else 'decision') if one is not None else 'group', 'state': 'RUNNING', 'began': time.time(),
               'input_type': specs[0].get('input_type') if one is not None else None, 'output_type': specs[0].get('output_type') if one is not None else None,
               'inputs': {path: _sha(files[path]) for path in outside if path in files},
               'came_from': {str(k): str(v) for k, v in (payload.get('came_from') or {}).items()}, 'specs': specs}
        record['calls'].append(row)
    began = time.monotonic()
    answer = {'n': number, 'state': 'HELD', 'files': {}, 'said': ''}
    try:
        if missing:
            raise ValueError('the call did not hand in these inputs: ' + ', '.join(missing))
        handed, receipts = {path: files[path] for path in outside}, {}
        if 'in/task.txt' in files:
            handed['in/task.txt'] = files['in/task.txt']
        if service.config.get(REDACT) is True:
            for path in list(handed):
                handed[path], receipts[path], hidden = service.cloud_filter.sanitize(handed[path], scope_id=f"{record['run_id']}-{number}",
                                                                                      worker_root=_folder(service, record['run_id']))
                row.setdefault('redacted', {})[path] = {'hidden_details': hidden, 'sha256_as_handed': _sha(handed[path])}
        # A file read under in/ is a starter file of this level. A file read under out/ that no room of the group
        # writes (in a module, an earlier quest's output) cannot be a starter: the engine does not rename files for
        # a room. It is handed in by a copy room in front (the engine's own byte-copy script, its gate holding the
        # copy to the handed bytes), so the rooms read it under the name they expect.
        attach, bind, hands, door = {}, {}, [], {}
        for index, local in enumerate(outside, 1):
            file_name = f'h{index:02d}-' + re.sub(r'[^A-Za-z0-9_.-]', '_', local.rsplit('/', 1)[-1])[:80]
            attach[file_name] = handed[local]
            if local.startswith('in/'):
                bind[file_name] = local
                continue
            bind[file_name] = 'in/' + file_name
            hands.append({'id': f'hand_{index:02d}', 'label': f'Hand in {local} (script)', 'station_id': 'artifact-copy', 'inputs': ['in/' + file_name],
                          'outputs': [local], 'depends_on': [],
                          'checks': [{'path': local, 'kind': 'bytes_equal_input', 'expected': {'input': 'in/' + file_name}}]})
            door[local] = f'hand_{index:02d}.{local}'
        rooms = []
        for spec in specs:
            room = {key: value for key, value in spec.items() if key not in _NOT_ROOM and value is not None}
            if one is None and spec.get('quest'):
                room['quest'] = spec['quest']
            declared = [dep for dep in spec.get('depends_on') or [] if dep.partition('.')[0] in writer.values()]
            found = [f'{writer[path]}.{path}' for path in spec['inputs'] if path in writer and writer[path] != spec['id']]
            room.update(inputs=list(spec['inputs']),
                        depends_on=list(dict.fromkeys(declared + found + [door[path] for path in spec['inputs'] if path in door])))
            rooms.append(room)
        row['handed_in_by_copy_rooms'] = len(hands)
        board = {'dungeon_id': record['run_id'] + '_step', 'label': f"{record['name']}: call {number}, {name}",
                 'what_for': 'What one call of a Python program runs. Written again at every call; the run of each call keeps its own copy.',
                 'rooms': hands + rooms}
        ran = _run_level(service, board, handed.get('in/task.txt') or record['request'], attach, bind)
        answer.update({key: ran.get(key) for key in ('state', 'job_id', 'request_id', 'said', 'tries', 'admit_seconds', 'run_seconds', 'save_seconds', 'prepare_seconds', 'start_seconds', 'picked_up_after_seconds')})
        if ran['state'] == 'CLEARED':
            outputs, marks, wrote = {}, {}, {}
            for spec in specs:
                for path in spec['outputs']:
                    # the engine keeps each room's outputs under the room's own folder (out/scopes/<room>/...)
                    kept = path if path in ran['files'] else f"out/scopes/{spec['id']}/{path.removeprefix('out/')}"
                    outputs[path] = ran['files'][kept]
                    marks[path] = ran['sha256'].get(kept) or _sha(outputs[path])
                    wrote[path] = spec['id']
            row['outputs'], row['wrote'] = marks, wrote
            if receipts:
                merged = [receipt for receipt in receipts.values() if receipt]
                for path in outputs:
                    for receipt in merged:
                        outputs[path] = service.cloud_filter.restore(outputs[path], receipt, scope_id=f"{record['run_id']}-{number}",
                                                                     worker_root=_folder(service, record['run_id']))
            answer['files'] = outputs
        elif one is None:
            answer['refused_rooms'] = sorted({str(t.get('room')) for t in ran.get('tries') or [] if t.get('cleared') is False})
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, AttributeError) as error:
        answer.update(state='HELD', said=f'{type(error).__name__}: {error}'[:600])
    if one is None and len(answer.get('tries') or []) > 40:
        answer['tries'] = [t for t in answer['tries'] if t.get('cleared') is False][:40]
    row.update({key: answer.get(key) for key in ('state', 'job_id', 'request_id', 'said', 'tries', 'admit_seconds', 'run_seconds', 'save_seconds', 'prepare_seconds', 'start_seconds', 'picked_up_after_seconds')})
    row['seconds'] = round(time.monotonic() - began, 2)
    with record['lock']:
        _write(service, record)
    return answer


def _map_of_calls(service, record):
    """The map of what a calling program ran: every room of every call, and a door wherever a room was handed
    exactly what an earlier room wrote (same fingerprint), a typed value an earlier room handed back, or, inside
    a group, what another room of the group wrote."""
    wrote, used, rooms, first_of_call = {}, {}, [], {}
    for row in record['calls']:
        names = {}
        for spec in row['specs']:
            used[spec['id']] = used.get(spec['id'], 0) + 1
            names[spec['id']] = spec['id'] if used[spec['id']] == 1 else f"{spec['id']}__{used[spec['id']]}"
        first_of_call[row['n']] = names[row['specs'][0]['id']]
        inside = {path: names[spec['id']] for spec in row['specs'] for path in spec['outputs']}
        for spec in row['specs']:
            doors = []
            for path in spec['inputs']:
                if path in inside and inside[path] != names[spec['id']]:
                    doors.append(f'{inside[path]}.{path}')
                elif row['inputs'].get(path) in wrote:
                    earlier = wrote[row['inputs'][path]]
                    doors.append(f'{earlier[0]}.{earlier[1]}')
            if len(row['specs']) == 1:
                for source in row['came_from'].values():
                    earlier = source.partition(':')[0]
                    if earlier.isdigit() and int(earlier) in first_of_call and not any(d.startswith(first_of_call[int(earlier)] + '.') for d in doors):
                        doors.append(first_of_call[int(earlier)])
            rooms.append({**{key: value for key, value in spec.items() if key not in ('_after',) and value is not None}, 'id': names[spec['id']],
                          'depends_on': sorted(set(doors)), 'call': row['n'], 'state': row['state'], 'job_id': row.get('job_id')})
        for path, mark in (row.get('outputs') or {}).items():
            wrote.setdefault(mark, (names[(row.get('wrote') or {}).get(path, row['specs'][0]['id'])], path))
    return _save_map(service, record, rooms)


def _save_map(service, record, rooms):
    """Write the map of what ran (map.json) and, when the engine accepts it, save it as a level."""
    made = {'dungeon_id': record['run_id'] + '_map', 'label': f"{record['name']}: the map of what ran",
            'what_for': 'The rooms a Python program ran, in order, with the doors found from the fingerprints of what each was handed.',
            'rooms': rooms}
    folder = _folder(service, record['run_id'])
    (folder / 'map.json').write_text(json.dumps(made, indent=1, ensure_ascii=False), encoding='utf-8')
    summary = {'rooms': len(rooms), 'doors': sum(len(room['depends_on']) for room in rooms), 'file': str(folder / 'map.json')}
    # Owner, 2026-11-30: "runs and modules should be two different things". The map of a run is part of the run's
    # record (map.json). It is put among the modules only when the setting python_programs_map_as_level is true.
    if service.config.get('python_programs_map_as_level') is not True:
        summary['kept_with_the_run'] = True
        return summary
    try:
        cleared = [room for room in rooms if room['state'] == 'CLEARED']
        if not cleared:
            raise ValueError('no room cleared, so there is no map to save')
        kept = {room['id'] for room in cleared}
        board = {**made, 'rooms': [{**{key: value for key, value in room.items() if key not in ('call', 'state', 'job_id', 'input_type', 'output_type', 'room')},
                                    'depends_on': [door for door in room['depends_on'] if door.partition('.')[0] in kept]}
                                   for room in cleared]}
        saved = _save_closed(service, board)
        summary.update(saved_as=saved['dungeon_id'], revision_id=saved.get('revision_id'))
    except (ValueError, KeyError, TypeError, OSError) as error:
        summary['not_saved_as_a_level'] = str(error)[:300]
    return summary


# ---------------------------------------------------------------------------------------------------------
# the open run (setting python_programs_open_run): a program is admitted once; every call feeds its rooms into
# that one run. What a room gets is what it gets on the per-call way; what goes is the saved level, the request,
# the job and the store and ledger of every single call.

def _spec_ok(spec):
    return (isinstance(spec, dict) and isinstance(spec.get('id'), str) and spec['id'] and isinstance(spec.get('inputs'), list)
            and isinstance(spec.get('outputs'), list) and all(isinstance(path, str) for path in spec['inputs'] + spec['outputs']))


def _files_ok(files):
    return isinstance(files, dict) and all(isinstance(p, str) and _PATH.fullmatch(p) and '..' not in p and isinstance(b, str) for p, b in files.items())


def _opened(service, record):
    """The open run of this program, opened at its first call."""
    from . import open_run
    with record['open_lock']:
        run = _OPENED.get(record['run_id'])
        if run is None:
            try:
                run = open_run.open_for(service, record)
                record['open_run'] = {'job_id': run.job_id, 'request_id': run.request_id, 'admit_seconds': run.admit_seconds,
                                      'open_seconds': run.open_seconds}
            except Exception as error:  # noqa: BLE001 -- every call of the program is told why there is no run
                run = f'{type(error).__name__}: {error}'[:600]
                record['open_run'] = {'state': 'NOT OPENED', 'why': run}
            _OPENED[record['run_id']] = run
    if isinstance(run, str):
        raise ValueError('the open run of this program did not open: ' + run)
    return run


def _hidden(service, record, number, files, row):
    """Setting python_programs_redact: every handed file goes through the privacy filter first."""
    receipts = {}
    if service.config.get(REDACT) is True:
        files = dict(files)
        for path in list(files):
            files[path], receipts[path], hidden = service.cloud_filter.sanitize(files[path], scope_id=f"{record['run_id']}-{number}",
                                                                                 worker_root=_folder(service, record['run_id']))
            row.setdefault('redacted', {})[path] = {'hidden_details': hidden, 'sha256_as_handed': _sha(files[path])}
    return files, [receipt for receipt in receipts.values() if receipt]


def _shown(service, record, number, files, receipts):
    for path in files:
        for receipt in receipts:
            files[path] = service.cloud_filter.restore(files[path], receipt, scope_id=f"{record['run_id']}-{number}",
                                                       worker_root=_folder(service, record['run_id']))
    return files


def _call_open(service, record, payload):
    """One call of a program whose run is open. Body: room (one room), or rooms + name (rooms that belong
    together: a quest, a level, a module) with files {input path: text}, or wave: [{room, files, came_from}]
    (independent rooms, each with its own files). Rooms of a group or a wave run side by side; a refused room
    holds back only the rooms that read from it, and what cleared comes back with the refusal."""
    one, wave = payload.get('room'), payload.get('wave')
    if wave is not None:
        if (not isinstance(wave, list) or not wave or len(wave) > 4000
                or any(not isinstance(m, dict) or not _spec_ok(m.get('room')) or not _files_ok(m.get('files') or {}) for m in wave)):
            raise ValueError('wave is a list of {room, files}; each room needs an id, inputs and outputs')
        members = [{'spec': m['room'], 'files': m.get('files') or {}, 'came_from': m.get('came_from')} for m in wave]
        kind, grouped, name = 'wave', False, str(payload.get('name') or f'wave of {len(wave)}')[:100]
    else:
        specs, files = [one] if one is not None else payload.get('rooms'), payload.get('files') or {}
        if not isinstance(specs, list) or not specs or len(specs) > 4000 or any(not _spec_ok(spec) for spec in specs):
            raise ValueError('give room (one room), rooms (a list) or wave; each room needs an id, inputs and outputs')
        if not _files_ok(files):
            raise ValueError('files is {input path: text}')
        members = [{'spec': spec, 'files': files, 'came_from': payload.get('came_from') if one is not None else None} for spec in specs]
        grouped = one is None
        kind = 'group' if grouped else 'script' if one.get('station_id') else 'decision'
        name = str(payload.get('name') or 'group')[:100] if grouped else one['id']
    first = members[0]['spec']
    with record['lock']:
        number = len(record['calls']) + 1
        row = {'n': number, 'room': name, 'rooms': len(members), 'kind': kind, 'state': 'RUNNING', 'began': time.time(), 'open_run': True,
               'input_type': first.get('input_type') if kind in ('script', 'decision') else None,
               'output_type': first.get('output_type') if kind in ('script', 'decision') else None,
               'came_from': {str(k): str(v) for k, v in (payload.get('came_from') or {}).items()}}
        record['calls'].append(row)
    began = time.monotonic()
    answer = {'n': number, 'state': 'HELD', 'files': {}, 'said': ''}
    _crr = __import__('dungeon_coordinator.cross_run_recall', fromlist=['resume_key', 'save_verified_call'])
    _rkey = _crr.resume_key(name, members[0]['files']) if (one is not None and wave is None and not grouped) else None
    if _rkey and _rkey in (record.get('resume_cache') or {}):
        _hit = record['resume_cache'][_rkey]
        answer.update(state='CLEARED', files=dict(_hit.get('files') or {}), said='replayed from verified run', replayed=True,
                      job_id=_hit.get('job_id'), request_id=_hit.get('request_id'), admit_seconds=0.0, run_seconds=0.0, waited_seconds=0.0, tries=[])
        row.update(state='CLEARED', replayed=True, specs=[one], inputs={p: _sha(b) for p, b in members[0]['files'].items()}, outputs=dict(_hit.get('sha256') or {}), job_id=_hit.get('job_id'), request_id=_hit.get('request_id'),
                   said='replayed from verified run', admit_seconds=0.0, run_seconds=0.0, waited_seconds=0.0, seconds=0.0)
        with record['lock']:
            _write(service, record)
        return answer
    try:
        run = _opened(service, record)
        receipts = []
        if grouped or wave is None:
            shared, receipts = _hidden(service, record, number, members[0]['files'], row)
            for member in members:
                member['files'] = shared
        else:
            for member in members:
                member['files'], more = _hidden(service, record, number, member['files'], row)
                receipts.extend(more)
        fed = run.feed(number, members, grouped=grouped, name=name)
        answer.update({key: fed.get(key) for key in ('state', 'job_id', 'request_id', 'said', 'tries', 'admit_seconds', 'run_seconds', 'waited_seconds')})
        rooms = fed.get('rooms') or []
        for one_room in rooms:
            _shown(service, record, number, one_room['files'], receipts)
        answer['files'] = _shown(service, record, number, dict(fed.get('files') or {}), receipts)
        if wave is not None:
            answer['results'] = [{key: one_room.get(key) for key in ('state', 'files', 'said', 'tries')} for one_room in rooms] or [
                {'state': fed.get('state'), 'files': {}, 'said': fed.get('said'), 'tries': []} for _ in members]
        elif grouped:
            answer['rooms'] = [{'id': one_room['id'], 'state': one_room['state'], 'said': one_room.get('said')} for one_room in rooms]
            answer['refused_rooms'] = fed.get('refused_rooms') or []
            answer['held_back_rooms'] = fed.get('held_back_rooms') or []
        row.update(outputs=fed.get('sha256') or {}, wrote=fed.get('wrote') or {},
                   room_states={one_room['name']: one_room['state'] for one_room in rooms},
                   engine_rooms={one_room['name']: one_room['room'] for one_room in rooms},
                   reads={one_room['name']: one_room['reads'] for one_room in rooms} if len(rooms) <= 16 else None,
                   gate_proofs_reused=fed.get('gate_proofs_reused'), gate_proofs_made=fed.get('gate_proofs_made'))
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, AttributeError) as error:
        answer.update(state='HELD', said=f'{type(error).__name__}: {error}'[:600])
    if len(answer.get('tries') or []) > 40:
        answer['tries'] = [t for t in answer['tries'] if t.get('cleared') is False][:40]
    if _rkey and answer.get('state') == 'CLEARED' and answer.get('files'):
        try:
            _crr.save_verified_call(service, record['run_id'], _rkey, {'room': name, 'files': answer['files'], 'sha256': row.get('outputs') or {}, 'job_id': answer.get('job_id'), 'request_id': answer.get('request_id')})
        except Exception:
            pass
    row.update({key: answer.get(key) for key in ('state', 'job_id', 'request_id', 'said', 'tries', 'admit_seconds', 'run_seconds', 'waited_seconds')})
    row['seconds'] = round(time.monotonic() - began, 2)
    with record['lock']:
        _write(service, record)
    return answer


def _feed_declared(service, record, run, module):
    """A map printed by a program whose run is open: its rooms are fed into that run as one group."""
    folder = _folder(service, record['run_id'])
    files = {path: (folder / 'files' / path).read_text(encoding='utf-8') for path in record['starter_files']}
    rooms = [{key: value for key, value in room.items() if value is not None} for room in module['rooms']]
    with record['lock']:
        number = len(record['calls']) + 1
        row = {'n': number, 'room': str(module.get('label') or module['dungeon_id'])[:100], 'rooms': len(rooms), 'kind': 'declared map',
               'state': 'RUNNING', 'began': time.time(), 'open_run': True, 'came_from': {}}
        record['calls'].append(row)
    fed = run.feed(number, [{'spec': room, 'files': files} for room in rooms], grouped=True, name=row['room'])
    row.update({key: fed.get(key) for key in ('state', 'job_id', 'request_id', 'said', 'admit_seconds', 'run_seconds')})
    row.update(outputs=fed.get('sha256') or {}, wrote=fed.get('wrote') or {}, room_states={one['name']: one['state'] for one in fed.get('rooms') or []})
    return {'level': 'fed into the open run', 'rooms': len(rooms), 'map_sha256': _sha(json.dumps(module, sort_keys=True)), 'mode': 'test',
            **{key: fed.get(key) for key in ('state', 'job_id', 'request_id', 'said', 'admit_seconds', 'run_seconds')},
            'tries': len(fed.get('tries') or []), 'refused_tries': [t for t in fed.get('tries') or [] if t.get('cleared') is False][:20],
            'files': fed.get('files') or {}, 'sha256': fed.get('sha256') or {}}


# ---------------------------------------------------------------------------------------------------------
# the declared form: the program printed a map; the engine runs it

def _run_declared(service, record, module):
    board = {key: value for key, value in module.items() if key not in ('revision_id', 'updated_at')}
    board['dungeon_id'] = ('program_' + re.sub(r'[^A-Za-z0-9_]', '_', str(module['dungeon_id'])))[:110]
    board['label'] = str(module.get('label') or module['dungeon_id'])[:150] + ' (from its Python program)'
    board['rooms'] = [{key: value for key, value in room.items() if value is not None and key not in ('_after',)} for room in module['rooms']]
    folder = _folder(service, record['run_id'])
    attach, bind = {}, {}
    for index, path in enumerate(sorted(record['starter_files']), 1):
        if path == 'in/task.txt':
            continue
        name = f'f{index:02d}-' + path.rsplit('/', 1)[-1]
        attach[name], bind[name] = (folder / 'files' / path).read_text(encoding='utf-8'), path
    request = (folder / 'files' / 'in/task.txt').read_text(encoding='utf-8') if 'in/task.txt' in record['starter_files'] else record['request']
    ran = _run_level(service, board, request, attach, bind, mode=record['mode'])
    return {'level': board['dungeon_id'], 'rooms': len(board['rooms']), 'map_sha256': _sha(json.dumps(module, sort_keys=True)),
            **{key: ran.get(key) for key in ('state', 'mode', 'job_id', 'request_id', 'said', 'admit_seconds', 'run_seconds')},
            'tries': len(ran.get('tries') or []), 'refused_tries': [t for t in ran.get('tries') or [] if t.get('cleared') is False][:20],
            'files': ran.get('files') or {}, 'sha256': ran.get('sha256') or {}}


# ---------------------------------------------------------------------------------------------------------
# reading

def get(service, run_id):
    """GET /api/programs/runs/<run_id>: the run record; ?records is not needed, the records of every engine run
    the program caused are summed up under "records"."""
    _on(service)
    live = _RUNS.get(run_id)
    if live is not None:
        with live['lock']:
            record = json.loads(json.dumps({k: v for k, v in live.items() if k not in _NOT_SAVED}))
    else:
        record = json.loads((_folder(service, run_id) / 'run.json').read_text(encoding='utf-8'))
    jobs = [row['job_id'] for row in record.get('calls') or [] if row.get('job_id')]
    if (record.get('declared') or {}).get('job_id'):
        jobs.append(record['declared']['job_id'])
    jobs = list(dict.fromkeys(jobs))  # the calls of an open run all name its one job
    if record.get('state') != 'RUNNING':
        each = [records_of(service, job) for job in jobs]
        total = {'engine_runs': len(each)}
        for key in ('sandboxed_attempts', 'gates_run', 'events', 'events_with_input_fingerprints'):
            total[key] = sum(one.get(key, 0) for one in each)
        total['level_store_rows'] = {}
        for one in each:
            for table, rows in (one.get('level_store') or {}).items():
                if isinstance(rows, int):
                    total['level_store_rows'][table] = total['level_store_rows'].get(table, 0) + rows
        total['level_store_databases'] = sum(1 for one in each if isinstance((one.get('level_store') or {}).get('cells'), int))
        total['ledgers'] = sum(1 for one in each if one.get('ledger'))
        total['ledger_rooms_with_identity_fingerprints'] = sum((one.get('ledger') or {}).get('with_identity_fingerprints', 0) for one in each)
        total['ledger_rooms_with_output_fingerprints'] = sum((one.get('ledger') or {}).get('with_output_fingerprints', 0) for one in each)
        record['records'] = total
    for row in record.get('calls') or []:
        row.pop('specs', None)
    return record


def listed(service):
    """GET /api/programs/runs: the program runs this engine holds, newest first."""
    _on(service)
    rows = []
    for path in sorted((Path(service.root) / 'programs').glob('prun_*/run.json'), key=lambda p: p.stat().st_mtime, reverse=True)[:100]:
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        rows.append({key: record.get(key) for key in ('run_id', 'name', 'state', 'form', 'seconds', 'began')} | {'calls': len(record.get('calls') or [])})
    return {'runs': rows}
