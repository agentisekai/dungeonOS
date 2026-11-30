"""Gates proven when a room is made, not when a run starts.

Owner, 2026-11-29: "can we just make sure the room is tested when we make it and then forget about it".

Setting `gate_proof_at`:
  "run"   (default, and what an absent setting means): nothing here is used. A run proves every room's gate at
          admission and keeps the result by key, as before.
  "build": a room's gate is proven when the room comes into being or changes (a module or dungeon is saved, a
          draft is saved, or the owner asks for everything installed to be proven once). A run then does NO
          proving: admission works out each entered room's key and looks for the stored proof with that key.

The proof itself is the designer's own self-test (DungeonDesigner._prove_now), unchanged, and the key is the
designer's own key (_proof_key), unchanged: a changed gate, lock, sample maker or sandbox makes a new key, so an
old proof is simply not found.

A room with no stored proof for the room as it is now (made before this existed, or changed by hand):
  setting `gate_proof_missing` = "prove" (default): that one room is proven there and then, stored, and the run
          record says so (proven_at "run", with the reason). Nobody is asked and the run is not stopped.
  setting `gate_proof_missing` = "refuse": admission refuses and names the rooms.

Proofs are stored where they always were, <runtime>/designer/gate-proofs/<key>.json. What was proven for which
module is written beside them, <runtime>/designer/gate-proofs-built/<module id>.json.

Prove what is installed, once (the engine must be running):
    python -m dungeon_coordinator.gate_proof_at --port 8490            every saved module
    python -m dungeon_coordinator.gate_proof_at --port 8490 <id> ...   the named ones
"""
import json
import re
import shutil
import threading
import time
import types
import uuid
from copy import deepcopy
from pathlib import Path

PLACEHOLDER = 'Placeholder starter file. Written only so a saved module can be laid out and its gates proven.\n'
OPENS = ('positive', 'positive_branch')
_FLIGHTS, _FLIGHTS_LOCK = {}, threading.Lock()
_BUSY, _BUSY_LOCK = {}, threading.Lock()


def mode(config):
    return 'build' if config.get('gate_proof_at') == 'build' else 'run'


def strict(config):
    return config.get('gate_proof_missing') == 'refuse'


# ---- the samples of one self-test, in the order the designer makes them ----------------------------------------
def probe_cases(room):
    """[(kind, target index, second input or None)] exactly as DungeonDesigner._prove_now lists them. Used only
    to NAME the sample that got the wrong verdict; a test holds this list against the designer's own records."""
    from .designer import input_fixture, input_fixtures, answer_branches
    checks = room['checks']
    cases = [('positive', None, None)] + [(kind, i, None) for i in range(len(checks)) for kind in ('wrong', 'missing')]
    cases += [(kind, i, None) for i, check in enumerate(checks) if input_fixture(check) for kind in ('input_wrong', 'input_missing')]
    for i, check in enumerate(checks):
        for name in list(input_fixtures(check))[1:]:
            cases += [(kind, i, name) for kind in ('input_wrong', 'input_missing')]
    constraints = room.get('constraints') or []
    cases += [('positive_branch', i, None) for i in range(1, len(answer_branches(constraints)))]
    cases += [('constraint_wrong', i, None) for i in range(len(constraints))]
    return cases


def _sample_words(room, kind, target, second):
    checks, constraints = room['checks'], room.get('constraints') or []
    where = checks[target]['path'] if target is not None and kind not in ('constraint_wrong', 'positive_branch') and target < len(checks) else None
    lock = checks[target].get('kind') if where else None
    if kind == 'positive':
        return 'the right sample'
    if kind == 'positive_branch':
        return 'the right sample for answer %d of the layered lock' % (target + 1)
    if kind == 'wrong':
        return 'a wrong sample of %s (lock %s)' % (where, lock)
    if kind == 'missing':
        return 'a sample with %s missing (lock %s)' % (where, lock)
    if kind == 'constraint_wrong':
        extra = constraints[target].get('check') or {}
        return 'a sample that breaks extra lock %d (%s on %s)' % (target + 1, extra.get('kind'), extra.get('path'))
    what = 'altered' if kind == 'input_wrong' else 'missing'
    return 'a right answer with its input %s %s (lock %s on %s)' % (second or 'file', what, lock, where)


def wrong_verdicts(room, codes):
    """Which samples got the wrong verdict, in words. `codes` are the probes' exit codes in order."""
    found = []
    for (kind, target, second), code in zip(probe_cases(room), codes):
        should_open = kind in OPENS
        if (code == 0) != should_open:
            found.append({'sample': kind, 'output_index': target, 'exit_code': code,
                          'said': ('the gate REFUSED ' if should_open else 'the gate OPENED for ') + _sample_words(room, kind, target, second)})
    return found


# ---- one room: found, or proven and stored -----------------------------------------------------------------------
def _stored(designer, key):
    kept = designer.root / 'gate-proofs' / (key + '.json')
    if kept.is_file():
        try:
            record = json.loads(kept.read_text())
            record['probes']
            return record
        except (ValueError, KeyError, OSError):
            return None  # an unreadable record is not a proof
    return None


def _prove_and_store(designer, workspace, room, key, note, at):
    """Run the designer's self-test once, with the exit codes kept so a failure can name its sample."""
    from .designer import DungeonDesigner
    codes, began = [], time.monotonic()
    if '_prove_now' in vars(designer):  # replaced on this one designer (tests do): use that, as _prove would
        return _store(designer, key, note, at, designer._prove_now(workspace, room), began)
    backend = designer.service.runner.backend

    class Recording:
        def __getattr__(self, name):
            return getattr(backend, name)

        def execute(self, **kwargs):
            proc = backend.execute(**kwargs)
            codes.append(proc.returncode)
            return proc

    recording = Recording()
    if getattr(backend, 'check_once', None) is not None:
        def check_once(**kwargs):
            proc = backend.check_once(**kwargs)
            codes.append(proc.returncode)
            return proc
        recording.check_once = check_once
    stand_in = types.SimpleNamespace(root=designer.root, service=types.SimpleNamespace(
        config=designer.service.config, runner=types.SimpleNamespace(backend=recording)))
    try:
        result = DungeonDesigner._prove_now(stand_in, workspace, room)
    except ValueError as error:
        error.wrong_verdicts = wrong_verdicts(room, codes) if 'self-tests' in str(error) else []
        raise
    return _store(designer, key, note, at, result, began)


def _store(designer, key, note, at, result, began):
    kept = designer.root / 'gate-proofs' / (key + '.json')
    kept.parent.mkdir(exist_ok=True)
    tmp = kept.with_name(key + '.' + uuid.uuid4().hex[:8] + '.new')
    record = {'probes': result['probes'], **note, 'proven_at': at, 'proven_when': time.strftime('%Y-%m-%dT%H:%M:%S'),
              'seconds': round(time.monotonic() - began, 2)}
    tmp.write_text(json.dumps(record))
    tmp.replace(kept)
    return record


def found_or_proven(designer, workspace, room, shared, at):
    """(record, made_now). Two callers that want the same key at the same moment prove it once."""
    from .lock_library import proof_note
    key = designer._proof_key(workspace, room, shared)
    note = proof_note(designer.service.config, workspace, room)
    record = _stored(designer, key)
    if record is not None:
        return key, note, record, False
    with _FLIGHTS_LOCK:
        flight = _FLIGHTS.get(key)
        mine = flight is None
        if mine:
            flight = _FLIGHTS[key] = threading.Event()
    if not mine:
        flight.wait(600)
        record = _stored(designer, key)
        if record is not None:
            return key, note, record, False
    try:
        return key, note, _prove_and_store(designer, workspace, room, key, note, at), True
    finally:
        if mine:
            with _FLIGHTS_LOCK:
                _FLIGHTS.pop(key, None)
            flight.set()


def check_at_run(designer, workspace, room, shared=None):
    """What DungeonDesigner._prove hands over to with the setting at "build": a look-up, not a proof."""
    from .lock_library import proof_note
    key = designer._proof_key(workspace, room, shared)
    note = proof_note(designer.service.config, workspace, room)
    record = _stored(designer, key)
    if record is not None:
        return {'room_id': room['id'], 'probes': record['probes'], **note, 'proof_key': key, 'reused': True,
                'proven_at': record.get('proven_at') or 'run', **({'proven_when': record['proven_when']} if record.get('proven_when') else {})}
    if strict(designer.service.config):
        error = ValueError('No stored gate proof for %s as it is now' % room['id'])
        error.gate_proof_missing = room['id']
        raise error
    key, note, record, _made = found_or_proven(designer, workspace, room, shared, 'run')
    return {'room_id': room['id'], 'probes': record['probes'], **note, 'proof_key': key, 'reused': False,
            'proven_at': 'run', 'proven_because': 'no stored proof matched this room as it is now, so it was proven at this run and stored',
            'seconds': record.get('seconds')}


def admission_proofs(designer, workspace, rooms, prove, names=None):
    """Every room of one admission through `prove` (the designer's own loop, side by side or not). With "refuse",
    every room with no proof is named in one refusal instead of only the first."""
    config = designer.service.config
    side = config.get('wave_workers', 1)
    side = side if type(side) is int and 1 <= side <= 16 else 1
    shared = designer._proof_shared(workspace)
    missing = []

    def one(room):
        try:
            return prove(workspace, room, shared)
        except ValueError as error:
            if getattr(error, 'gate_proof_missing', None):
                missing.append((names or {}).get(room['id']) or room['id'])
                return None
            raise
    if side > 1 and len(rooms) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=side) as pool:
            proofs = list(pool.map(one, rooms))
    else:
        proofs = [one(room) for room in rooms]
    if missing:
        raise ValueError('These rooms have no stored gate proof for the room as it is now, and gate_proof_missing is "refuse": '
                         + ', '.join(sorted(missing)) + '. Prove the module once (python -m dungeon_coordinator.gate_proof_at) '
                         'or set gate_proof_missing to "prove".')
    return proofs


def summary(proofs):
    """One line for the run record: how many rooms were looked up and which were proven at the run."""
    now = [p['room_id'] for p in proofs if p.get('proven_at') == 'run' and p.get('reused') is False]
    return {'setting': 'build', 'rooms': len(proofs), 'found': len(proofs) - len(now), 'proven_at_this_run': now}


# ---- a whole draft or saved module -------------------------------------------------------------------------------
def prove_draft(service, draft, *, names=None, keep_draft=True):
    """Prove every room of a draft as an admission would lay it out. Nothing is admitted or run. A gate that
    fails its self-test is reported, with the sample; the others are still proven."""
    from .designer import normalize_rooms
    designer = service.designer
    began = time.monotonic()
    names = names or {}
    report = {'rooms': 0, 'proven_now': 0, 'already_proven': 0, 'failed': [], 'keys': {}}
    workspace = None
    try:
        starter = draft.get('starter_files') or {'in/task.txt': draft.get('input_text', '')}
        work = dict(draft)
        work['rooms'] = normalize_rooms(deepcopy(draft['rooms']), service.config, designer.library, require_checks=True,
                                        phase_bridge=getattr(service, 'phases', None), starter_files=starter)
        workspace, _paths, _refs, _phase_refs = designer._materialize(work)
        shared = designer._proof_shared(workspace)
        rooms = work['rooms']
        report['rooms'] = len(rooms)

        def one(room):
            name = names.get(room['id']) or room['id']
            try:
                key, _note, _record, made = found_or_proven(designer, workspace, room, shared, 'build')
                return name, key, made, None
            except ValueError as error:
                return name, None, False, {'room': name, 'draft_room': room['id'], 'error': str(error)[:300],
                                           'wrong_verdicts': getattr(error, 'wrong_verdicts', [])}
        side = service.config.get('wave_workers', 1)
        side = side if type(side) is int and 1 <= side <= 16 else 1
        if side > 1 and len(rooms) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=side) as pool:
                results = list(pool.map(one, rooms))
        else:
            results = [one(room) for room in rooms]
        for name, key, made, failure in results:
            if failure:
                report['failed'].append(failure)
                continue
            report['keys'][name] = key
            report['proven_now' if made else 'already_proven'] += 1
    except (ValueError, KeyError, OSError, RuntimeError) as error:
        report['not_provable'] = (type(error).__name__ + ': ' + str(error))[:400]
    finally:
        if workspace is not None:
            shutil.rmtree(workspace, ignore_errors=True)
        if not keep_draft:
            try:
                designer.path(draft['draft_id']).unlink()
            except (OSError, ValueError, KeyError):
                pass
    report['seconds'] = round(time.monotonic() - began, 1)
    report['state'] = 'not provable' if report.get('not_provable') else 'failed' if report['failed'] else 'proven'
    return report


def _built_path(service, name):
    folder = service.root / 'designer' / 'gate-proofs-built'
    folder.mkdir(parents=True, exist_ok=True)
    return folder / (re.sub(r'[^A-Za-z0-9._-]', '_', str(name))[:120] + '.json')


def _write_built(service, name, record):
    path = _built_path(service, name)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex[:8] + '.new')
    tmp.write_text(json.dumps(record, indent=1))
    tmp.replace(path)


def prove_board(service, board, *, why='asked'):
    """Prove every room of one saved module (a dungeon file), laid out the way a full run lays it out."""
    from .level_compiler import compile_level_board
    from .level_api import input_slots
    selected = deepcopy(board)
    selected.setdefault('levels', [])
    did = board.get('dungeon_id')
    head = {'module': did, 'revision_id': board.get('revision_id'), 'why': why, 'when': time.strftime('%Y-%m-%dT%H:%M:%S')}
    try:
        starter = {slot: PLACEHOLDER for slot in sorted(input_slots(selected))}
        compiled = compile_level_board(selected, service.designer, starter_overrides=starter)
    except (ValueError, KeyError, TypeError) as error:
        report = {**head, 'state': 'not provable', 'rooms': len(board.get('rooms') or []), 'proven_now': 0, 'already_proven': 0,
                  'failed': [], 'keys': {}, 'seconds': 0, 'not_provable': (type(error).__name__ + ': ' + str(error))[:400]}
        _write_built(service, did, report)
        return report
    draft = compiled['draft']
    labels = {room.get('id'): room.get('label') for room in board.get('rooms') or []}
    report = {**head, **prove_draft(service, draft, names=draft.get('board_room_map') or {}, keep_draft=False)}
    for failure in report['failed']:
        failure['label'] = labels.get(failure['room'])
    _write_built(service, did, report)
    return report


def saved_boards(service):
    folder = service.dungeon_map.boards_dir
    return sorted(path.stem for path in folder.glob('*.json'))


def _load_board(service, board_id):
    path = service.dungeon_map.boards_dir / (re.sub(r'[^A-Za-z0-9._-]', '_', str(board_id)) + '.json')
    if not path.is_file():
        raise ValueError('No saved module named ' + str(board_id)[:120])
    return json.loads(path.read_text(encoding='utf-8'))


def prove_installed(service, modules=None):
    """Prove the named saved modules, or every saved module, once. Works with the setting at "run" too: the
    proofs it stores are the ones a run looks for either way."""
    began = time.monotonic()
    rows = []
    for board_id in (modules or saved_boards(service)):
        try:
            report = prove_board(service, _load_board(service, board_id), why='prove what is installed')
        except (ValueError, OSError) as error:
            report = {'module': board_id, 'state': 'not provable', 'not_provable': str(error)[:300], 'rooms': 0,
                      'proven_now': 0, 'already_proven': 0, 'failed': [], 'seconds': 0}
        rows.append({k: report.get(k) for k in ('module', 'state', 'rooms', 'proven_now', 'already_proven', 'seconds', 'failed', 'not_provable') if report.get(k) not in (None, [])})
    return {'gate_proof_at': mode(service.config), 'modules': rows, 'seconds': round(time.monotonic() - began, 1),
            'rooms': sum(r.get('rooms') or 0 for r in rows), 'proven_now': sum(r.get('proven_now') or 0 for r in rows),
            'already_proven': sum(r.get('already_proven') or 0 for r in rows),
            'failed_rooms': sum(len(r.get('failed') or []) for r in rows)}


def status(service):
    """Read-only: what was proven for which saved module, and whether the module has changed since."""
    rows = []
    for board_id in saved_boards(service):
        path = _built_path(service, board_id)
        try:
            built = json.loads(path.read_text()) if path.is_file() else None
        except (ValueError, OSError):
            built = None
        try:
            revision = _load_board(service, board_id).get('revision_id')
        except (ValueError, OSError):
            revision = None
        with _BUSY_LOCK:
            busy = board_id in _BUSY
        row = {'module': board_id, 'state': 'proving now' if busy else 'never proven as a module' if built is None else built.get('state')}
        if built:
            row.update(rooms=built.get('rooms'), when=built.get('when'), seconds=built.get('seconds'), why=built.get('why'),
                       failed=built.get('failed') or [], changed_since=built.get('revision_id') != revision)
            if built.get('not_provable'):
                row['not_provable'] = built['not_provable']
        rows.append(row)
    return {'gate_proof_at': mode(service.config), 'gate_proof_missing': 'refuse' if strict(service.config) else 'prove', 'modules': rows}


# ---- the moments a room is made --------------------------------------------------------------------------------
def _in_background(service, name, job):
    """One proving job per name at a time; a save that arrives while one is running is proven after it."""
    with _BUSY_LOCK:
        if name in _BUSY:
            _BUSY[name] = job  # the newest save wins; it runs when the current one ends
            return False
        _BUSY[name] = None

    def loop(current):
        while current is not None:
            try:
                current()
            except Exception as error:  # noqa: BLE001 - a proving job must never take the engine down
                try:
                    _write_built(service, name, {'module': name, 'state': 'not provable', 'not_provable': (type(error).__name__ + ': ' + str(error))[:400],
                                                 'when': time.strftime('%Y-%m-%dT%H:%M:%S')})
                except OSError:
                    pass
            with _BUSY_LOCK:
                current = _BUSY.get(name)
                if current is None:
                    _BUSY.pop(name, None)
                else:
                    _BUSY[name] = None
    threading.Thread(target=loop, args=(job,), name='gate-proof-' + str(name)[:40], daemon=True).start()
    return True


def module_saved(service, board):
    """Called after a module (dungeon file) is saved. With "build": prove its rooms now, in the background, so
    the save itself is not held up; the result is in gate-proofs-built/<module>.json and /api/gate-proofs."""
    if mode(service.config) != 'build' or not isinstance(board, dict) or not board.get('dungeon_id') or not board.get('rooms'):
        return None
    snapshot = deepcopy({k: v for k, v in board.items() if k not in ('telemetry', 'normal_use_readiness')})
    _in_background(service, snapshot['dungeon_id'], lambda: prove_board(service, snapshot, why='saved'))
    return {'state': 'proving now', 'rooms': len(snapshot['rooms'])}


def draft_saved(service, draft):
    """Called after a draft is saved. With "build": prove the rooms that have a gate, in the background."""
    if mode(service.config) != 'build' or not isinstance(draft, dict) or draft.get('state') == 'ADMITTED':
        return None
    if not draft.get('rooms') or not all(room.get('checks') for room in draft['rooms']):
        return None
    snapshot = deepcopy({k: v for k, v in draft.items() if k != 'review_digest'})
    name = snapshot['draft_id']

    def job():
        report = {'module': name, 'why': 'draft saved', 'when': time.strftime('%Y-%m-%dT%H:%M:%S'), **prove_draft(service, snapshot)}
        _write_built(service, name, report)
    _in_background(service, name, job)
    return {'state': 'proving now', 'rooms': len(snapshot['rooms'])}


def attach(service):
    """Called once when the service starts: lets the saved-module store tell this file about a save."""
    service.dungeon_map.gate_proof_saved = lambda board: module_saved(service, board)


def http_prove(service, payload):
    modules = payload.get('modules')
    if modules is not None and (not isinstance(modules, list) or not all(isinstance(m, str) for m in modules)):
        raise ValueError('modules must be a list of saved module ids')
    if payload.get('wait', True) is False:  # for callers with a short reply limit: start it and say so
        started = []
        for board_id in (modules or saved_boards(service)):
            board = _load_board(service, board_id)
            _in_background(service, board_id, lambda board=board: prove_board(service, board, why='prove what is installed'))
            started.append(board_id)
        return {'state': 'proving now', 'modules': started, 'see': '/api/gate-proofs'}
    return prove_installed(service, modules or None)


if __name__ == '__main__':
    import argparse
    import urllib.request
    parser = argparse.ArgumentParser(description='Prove the gates of what is installed, once. The engine must be running.')
    parser.add_argument('--port', type=int, default=8090)
    parser.add_argument('--status', action='store_true', help='only show what is proven; prove nothing')
    parser.add_argument('modules', nargs='*', help='saved module ids; none = every saved module')
    args = parser.parse_args()
    url = 'http://127.0.0.1:%d/api/gate-proofs' % args.port
    if args.status:
        answer = json.loads(urllib.request.urlopen(url, timeout=120).read())
    else:
        request = urllib.request.Request(url + '/prove', data=json.dumps({'modules': args.modules}).encode(),
                                         headers={'Content-Type': 'application/json', 'X-Dungeon-Request': '1'}, method='POST')
        answer = json.loads(urllib.request.urlopen(request, timeout=7200).read())
    for row in answer.get('modules') or []:
        print('%-46s %-24s rooms %-4s proven now %-4s already %-4s %ss' % (row.get('module'), row.get('state'), row.get('rooms', ''),
              row.get('proven_now', ''), row.get('already_proven', ''), row.get('seconds', '')))
        for failure in row.get('failed') or []:
            print('   FAILED %s (%s): %s' % (failure.get('label') or failure.get('room'), failure.get('room'), failure.get('error')))
            for verdict in failure.get('wrong_verdicts') or []:
                print('      ' + verdict['said'])
        if row.get('not_provable'):
            print('   not provable: ' + row['not_provable'])
    print({k: v for k, v in answer.items() if k != 'modules'})
    raise SystemExit(1 if answer.get('failed_rooms') else 0)
