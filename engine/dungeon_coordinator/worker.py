"""Bounded local model & deterministic station rooms with offline Docker gates and recoverable promotion."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace
import shlex
import shutil
import tempfile
import time
import uuid

from dsh.contracts import ArtifactBlob, RoomContract, RoomManifest, validate_safe_rel_path
from dsh.dispatcher import MissionDispatcher, RoomDispatchResult, parse_mission_card
from dsh.node_runner import NodeDaemon
from .sandbox import HardenedDockerBackend

from .dsh_sandbox import preflight_check
from .model_routes import configured_models
from .stations import get_station, verify_station_bytes
from .scoped_io import read_scope_io, promoted_blobs
from .runtime_identity import execution_runtime_identity

WRITER = '''import json, pathlib
files=json.loads(pathlib.Path('/room/in/response.json').read_text())
for name, content in files.items():
 p=pathlib.Path('/room/out')/name
 p.parent.mkdir(parents=True, exist_ok=True)
 p.write_text(content)
'''


def checked_path(root: Path, rel: str) -> Path:
    validate_safe_rel_path(rel)
    current = root
    for part in Path(rel).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError('Symlink prohibited: ' + rel)
    current.resolve().relative_to(root.resolve())
    return current


def decode_files(raw: str, outputs: tuple[str, ...]) -> dict[str, str]:
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError('Model output must be a JSON object')
    if len({p.casefold() for p in outputs}) != len(outputs):
        raise ValueError('Case-colliding output paths are prohibited')
    if data.get('andon'):
        raise ValueError(str(data['andon']) + ': ' + str(data.get('reason', 'missing explanation')))
    files = data.get('files')
    if not isinstance(files, dict) or set(files) != set(outputs):
        raise ValueError('Model must return exactly the declared output files')
    for name, content in files.items():
        validate_safe_rel_path(name)
        if not isinstance(content, str) or len(content.encode()) > 256 * 1024:
            raise ValueError('Output must be text under 256 KiB')
        if content.lstrip().startswith(('CORD_MISSING_', 'CORD_CAPACITY_HELP')):
            raise ValueError(content[:1000])
    if sum(len(v.encode()) for v in files.values()) > 512 * 1024:
        raise ValueError('Output budget exceeded')
    return files


_TIDY_SPACE = b' \t\n\r\x0b\x0c'
# Never rewritten before the gate: these locks are about the exact bytes of the file.
_NEVER_TIDIED = frozenset({'bytes_equal_input', 'text_equals'})
# The pieces lock is byte-exact about the pasted TEXTS and the lock itself stays that strict. A byte-order mark
# or a code fence around the whole answer file is not one of those texts, so the engine may take it off first.
_TIDY_BEFORE_GATE_ALSO = frozenset({'json_pieces_match_store'})


def tidy_fenced(raw):
    """The same result as declarative_gates.tidy_json_bytes (a byte-order mark and ONE outer code fence are taken
    off when the whole file is that fence; nothing else), in one pass over the bytes. The library's pattern can
    take minutes on a long run of spaces; that is bounded inside the sandbox but must not stall the engine."""
    if raw.startswith(b'\xef\xbb\xbf'):
        raw = raw[3:]
    body = raw.lstrip(_TIDY_SPACE)
    if not body.startswith(b'```'):
        return raw
    at = 3
    if body[at:at + 4].lower() == b'json':
        at += 4
    while body[at:at + 1] in (b' ', b'\t'):
        at += 1
    if body[at:at + 1] == b'\r':
        at += 1
    if body[at:at + 1] != b'\n':
        return raw
    at += 1
    end = body.rstrip(_TIDY_SPACE)
    if not end.endswith(b'```') or len(end) - 3 < at:
        return raw
    inner = end[at:len(end) - 3].rstrip(b' \t')
    if inner.endswith(b'\n'):
        inner = inner[:-1]
    if inner.endswith(b'\r'):
        inner = inner[:-1]
    return raw if b'```' in inner else inner


def _has_float(value):
    if isinstance(value, float):
        return True
    if isinstance(value, dict):
        return any(_has_float(item) for item in value.values())
    return isinstance(value, list) and any(_has_float(item) for item in value)


def tidy_answer(raw, main, extras):
    """The bytes to gate and promote for one answer file. `main` is the file's main lock, `extras` its extra
    locks as (when, check). What a script can fix is fixed here, by the library's own rules:
      - a byte-order mark and one outer code fence are taken off (tidy_fenced);
      - an answer the lock json_one_of reads as an allowed answer (" Yes" for "yes") is written as that answer.
    Anything else comes back unchanged: a file whose main lock is not a JSON lock, a file with a byte-exact lock
    on it, a file that does not parse, an answer that is not allowed, a file holding a decimal number (writing
    it again could change how the number is spelled)."""
    from . import declarative_gates as gates
    kinds = {main['kind']} | {check['kind'] for _when, check in extras}
    if main['kind'] not in (getattr(gates, '_TIDY_JSON_KINDS', frozenset()) | _TIDY_BEFORE_GATE_ALSO) or kinds & _NEVER_TIDIED:
        return raw
    tidied = tidy_fenced(raw)
    one_of = [(when, check['expected']) for when, check in [(None, main)] + list(extras) if check['kind'] == 'json_one_of']
    if not one_of:
        return tidied
    try:
        obj = gates.strict_json_loads(tidied)
        if not isinstance(obj, dict) or _has_float(obj):
            return tidied
        changed = False
        for when, expected in sorted(one_of, key=lambda rule: rule[0] is not None):  # the answer first, then its layers
            if when is not None and (when.get('path') != main['path'] or when.get('key') not in obj
                                     or not gates._condition_met(obj[when['key']], when['equals'])):
                continue
            value = obj.get(expected['key'])
            answer = gates.tidy_one_of(value, expected['allowed'])
            if answer is not None and answer != value:
                obj[expected['key']] = answer
                changed = True
        return json.dumps(obj, ensure_ascii=False).encode('utf-8') if changed else tidied
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return tidied


def own_gate_file(name, room_id):
    """True for a gate file this room's gate reads: its own (room_NN.py, room_NN-preflight.py, room_NN.json,
    room_NN-io.json, room_NN.constraints.json) or a shared helper. Another room's files are not its business."""
    import re
    match = re.match(r'(room_\d+)[-.]', Path(name).name)
    return match is None or match.group(1) == room_id


_GATE_LISTINGS = {}


def _gate_listing(workspace, source):
    """Names under one gate folder, reused until the folder changes. Names only: files are read fresh each time."""
    stamp = (source.stat().st_mtime_ns, source.stat().st_ino)
    kept = _GATE_LISTINGS.get(str(source))
    if kept is not None and kept[0] == stamp:
        return kept[1]
    names = tuple(sorted(path.relative_to(workspace).as_posix() for path in source.rglob('*')))
    if len(_GATE_LISTINGS) > 64:
        _GATE_LISTINGS.clear()
    _GATE_LISTINGS[str(source)] = (stamp, names)
    return names


_GATE_BY_ROOM = {}


def _own_gate_names(workspace, source, room_id):
    """The gate files under one folder that this room's gate reads: its own and the shared helpers. Same rule as
    own_gate_file, answered from an index built once per listing of the folder."""
    import re
    names = _gate_listing(workspace, source)
    kept = _GATE_BY_ROOM.get(str(source))
    if kept is None or kept[0] is not names:
        by_room, helpers = {}, []
        for rel in names:
            match = re.match(r'(room_\d+)[-.]', rel.rpartition('/')[2])
            (helpers if match is None else by_room.setdefault(match.group(1), [])).append(rel)
        if len(_GATE_BY_ROOM) > 64:
            _GATE_BY_ROOM.clear()
        kept = _GATE_BY_ROOM[str(source)] = (names, by_room, helpers)
    return kept[2] + kept[1].get(room_id, [])


def gate_inputs(card):
    workspace = Path(card.workspace_root).resolve()
    names, sized = set(), set()
    for folder in ('guards', 'sealed_eval'):
        source = checked_path(workspace, folder)
        if source.exists():
            for rel in _own_gate_names(workspace, source, card.room_id):  # another room's files: that room checks them
                path = checked_path(workspace, rel)
                if path.is_file():
                    if path.stat().st_size > 1024 * 1024:
                        raise ValueError('Gate input file exceeds limit')
                    names.add(rel)
                    sized.add(rel)
    for command in card.guard_commands:
        names.update(word for word in shlex.split(command) if word.endswith('.py') and not word.startswith('/'))
    if len(names) > 8192:
        raise ValueError('Gate input file limit exceeded')
    if {p.casefold() for p in card.declared_loot} & {p.casefold() for p in names} or any(
        Path(p).parts[0].casefold() in ('guards', 'sealed_eval', 'stations') for p in card.declared_loot
    ):
        raise ValueError('Worker outputs may not overwrite gate authority')
    for name in names - sized:
        if checked_path(workspace, name).stat().st_size > 1024 * 1024:
            raise ValueError('Gate input file exceeds limit')
    return sorted(names)


def gate_fingerprints(cards):
    seen = {}  # one read per file per call: a level's shared lock library is listed under every room

    def digest(root, name):
        if (root, name) not in seen:
            seen[(root, name)] = hashlib.sha256(checked_path(Path(root), name).read_bytes()).hexdigest()
        return seen[(root, name)]
    return {card.room_id + ':' + name: digest(card.workspace_root, name) for card in cards for name in gate_inputs(card)}


def source_input_fingerprints(cards):
    roots = {root: str(Path(root).resolve()) for root in {c.workspace_root for c in cards}}  # each folder once
    produced = {(roots[c.workspace_root], p) for c in cards for p in c.declared_loot}
    result = {}
    for card in cards:
        workspace = Path(roots[card.workspace_root])
        for name in card.starter_gear:
            if (str(workspace), name) not in produced:
                path = checked_path(workspace, name)
                if not path.is_file():
                    raise ValueError('CORD_MISSING_CONTEXT: ' + name)
                result[card.room_id+':'+name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def assert_source_inputs(cards, expected):
    if expected is not None and source_input_fingerprints(cards) != expected:
        raise ValueError('Source input authority changed after enqueue; prepare a fresh run')


def assert_own_source_inputs(cards, card, expected):
    """The starter files this one room reads still match what was queued. Other rooms check their own."""
    if expected is None:
        return
    roots = {root: str(Path(root).resolve()) for root in {c.workspace_root for c in cards}}  # each folder once
    produced = {(roots[c.workspace_root], p) for c in cards for p in c.declared_loot}
    workspace = Path(roots[card.workspace_root])
    prefix = card.room_id + ':'
    current = {}
    for name in card.starter_gear:
        if (str(workspace), name) not in produced:
            path = checked_path(workspace, name)
            if not path.is_file():
                raise ValueError('CORD_MISSING_CONTEXT: ' + name)
            current[prefix + name] = hashlib.sha256(path.read_bytes()).hexdigest()
    if current != {key: value for key, value in expected.items() if key.startswith(prefix)}:
        raise ValueError('Source input authority changed after enqueue; prepare a fresh run')


def station_fingerprints(cards, room_modes=None, room_stations=None):
    room_modes = room_modes or {}
    room_stations = room_stations or {}
    hashes = {}
    for card in cards:
        mode = room_modes.get(card.room_id, 'model')
        if mode == 'station':
            station_id = room_stations.get(card.room_id)
            get_station(station_id)
            rel = f'stations/{card.room_id}.py'
            raw = checked_path(Path(card.workspace_root), rel).read_bytes()
            hashes[card.room_id + ':' + rel] = verify_station_bytes(station_id, raw)
    return hashes


def promote_verified(blobs, workspace, attempt):
    destinations = [(blob, checked_path(workspace, blob.rel_path)) for blob in blobs]
    staged, committed = [], []
    try:
        for blob, dest in destinations:
            artifact = attempt / 'verified' / blob.rel_path
            artifact.parent.mkdir(parents=True, exist_ok=True)
            artifact.write_bytes(blob.decode_bytes())
            backup = attempt / 'rollback' / blob.rel_path
            if dest.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, backup)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as handle:
                handle.write(blob.decode_bytes())
                temp = Path(handle.name)
            staged.append((temp, dest, backup if backup.exists() else None))
        for temp, dest, backup in staged:
            temp.replace(dest)
            committed.append((dest, backup))
    except Exception:
        for dest, backup in reversed(committed):
            if backup is None:
                dest.unlink()
            else:
                shutil.copy2(backup, dest)
        raise
    finally:
        for temp, _dest, _backup in staged:
            temp.unlink(missing_ok=True)


def _level_store(step, runner, job_id, *args):
    """The level store (setting level_store; default off). In shadow mode it keeps a database of the run beside
    the files and compares the two; it never changes what a room is handed and never fails a room."""
    if step == 'begin':
        if runner.config.get('level_store', 'off') != 'shadow':
            return
    elif job_id not in runner.__dict__.get('_level_stores', ()):
        return
    if step in ('handed', 'gated') and _made_rooms('inside', runner):
        return  # a made room: the shadow store has no cell for it
    try:
        from . import level_store_shadow
        getattr(level_store_shadow, step)(runner, job_id, *args)
    except Exception as exc:  # shadow mode: a store fault is recorded and the run carries on
        try:
            runner.log(job_id, {'event': 'level_store_error', 'where': step, 'error': (type(exc).__name__ + ': ' + str(exc))[:500]})
        except Exception:
            pass


def _script_gates(step, runner, *args):
    """Script gates (setting script_gates; default "every": nothing here runs). See script_gates.py."""
    if step == 'begin':
        if runner.config.get('script_gates', 'every') not in ('proofs', 'chained'):
            runner.__dict__.get('_script_gates', {}).pop(args[0].job_id, None)
            return None
    elif not runner.__dict__.get('_script_gates'):
        return None
    from . import script_gates
    return getattr(script_gates, step)(runner, *args)


def _unobstructed(step, runner, job, *args):
    """Unobstructed rooms finish; start at the failed room (settings unobstructed_rooms, start_at_failed_room;
    both absent: nothing here runs). See unobstructed.py."""
    if step == 'begin':
        if runner.config.get('unobstructed_rooms') not in ('test', 'all') and runner.config.get('start_at_failed_room') is not True:
            runner.__dict__.get('_unobstructed', {}).pop(job.job_id, None)
            return None
    elif job.job_id not in runner.__dict__.get('_unobstructed', ()):
        return None
    from . import unobstructed
    return getattr(unobstructed, step)(runner, job, *args)


def _made_rooms(step, runner, *args):
    """Rooms made by script as a level runs (setting made_rooms; a job with no pattern room: nothing here
    runs). See made_rooms.py."""
    if step == 'begin':
        if not ((args[0].payload.get('metadata') or {}).get('admission') or {}).get('made_patterns'):
            runner.__dict__.get('_made_rooms', {}).pop(args[0].job_id, None)
            return None
    elif not runner.__dict__.get('_made_rooms'):
        return None
    from . import made_rooms
    return getattr(made_rooms, step)(runner, *args)


def _rooms_entered(step, runner, job, *args):
    """Answers choose which rooms are entered (setting rooms_entered_by_script; a job with no chosen room:
    nothing here runs). See rooms_entered.py."""
    if step == 'begin':
        if not ((job.payload.get('metadata') or {}).get('admission') or {}).get('room_choices'):
            runner.__dict__.get('_rooms_entered', {}).pop(job.job_id, None)
            return None
    elif not runner.__dict__.get('_rooms_entered'):
        return None
    from . import rooms_entered
    return getattr(rooms_entered, step)(runner, job, *args)


def _open_run(runner, job):
    """The open run of a Python program (setting python_programs_open_run; absent: nothing here runs but one look
    for the mark an open run leaves in its job folder). See open_run.py."""
    if runner.config.get('python_programs_open_run') is not True and not (runner.root / 'jobs' / job.job_id / 'open-run.json').is_file():
        return None
    from . import open_run
    return open_run.claim(runner, job)


class ModelRoomRunner:
    def __init__(self, config, store, *, models=None, conversions=None):
        self.config, self.store = config, store
        self.root = Path(config['runtime_root'])
        self.models = configured_models(config, models)
        self.conversions = conversions
        self.backend = HardenedDockerBackend(image=config['docker_image'])
        standing = config.get('hot_rooms', 0)
        if type(standing) is int and 1 <= standing <= 1000:
            from .sandbox import HotRooms
            self.backend.hot_rooms = HotRooms(self.backend, standing,
                                              tag=hashlib.sha256(str(self.root.resolve()).encode()).hexdigest()[:8])
        self.runtime_identity = None
        self.validate_normal_use = None
        self.privacy_context = None

    def _assert_job_intent(self, job):
        purpose = job.payload.get('metadata', {}).get('execution_purpose')
        if purpose not in ('use', 'test'):
            raise ValueError('Legacy job has no verified execution purpose; submit an explicit test or qualified use request')
        if purpose == 'use':
            if self.validate_normal_use is None:
                raise ValueError('Normal use requires trusted version-specific smoke reports')
            ttl = self.config.get('runtime_identity_ttl_seconds', 0)
            lock = self.__dict__.setdefault('_use_check_lock', __import__('threading').Lock())
            with lock:  # one validation at a time; rooms arriving meanwhile wait for it
                seen = getattr(self, '_use_checked', None)
                if (type(ttl) in (int, float) and 0 < ttl <= 60 and seen is not None
                        and seen[0] == job.job_id and time.monotonic() - seen[1] < ttl):
                    return
                self.validate_normal_use(job)
                self._use_checked = (job.job_id, time.monotonic())

    def _observe_runtime(self, alias, role, mode, station_id):
        room = {'model': alias, 'soul': role, 'station_id': station_id if mode == 'station' else None}
        try:
            if self.runtime_identity is not None:
                return self.runtime_identity(room)
            return execution_runtime_identity(SimpleNamespace(config=self.config, runner=self), room)
        except (ValueError, OSError, KeyError, TypeError) as error:
            return {'state': 'UNAVAILABLE', 'reason': str(error)[:300]}

    def log(self, job_id, event):
        event = _made_rooms('tag', self, job_id, event) or event
        path = self.root / 'jobs' / job_id / 'events.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a') as handle:
            handle.write(json.dumps({'timestamp': time.time(), **event}) + '\n')

    def fingerprints(self, cards, results):
        cleared = {r.room_id for r in results if r.cleared}
        hashes = {}
        for card in cards:
            for name in card.starter_gear:
                source = checked_path(Path(card.workspace_root), name)
                if source.is_file():
                    hashes['input:'+card.room_id+':'+name] = hashlib.sha256(source.read_bytes()).hexdigest()
            hashes['card:' + card.room_id] = hashlib.sha256(Path(card.card_path).read_bytes()).hexdigest()
            if card.room_id in cleared:
                for name in card.declared_loot:
                    src = checked_path(Path(card.workspace_root), name)
                    hashes[card.room_id + ':' + name] = hashlib.sha256(src.read_bytes()).hexdigest()
        return hashes

    def __call__(self, job):
        if job.payload.get('backend') != 'docker-local-model':
            raise ValueError('This runner accepts only docker-local-model jobs')
        self._assert_job_intent(job)
        opened = _open_run(self, job)
        if opened is not None:
            return opened.hold(self, job)
        cards = [parse_mission_card(p) for p in job.payload['card_paths']]
        expected_inputs = job.payload['metadata'].get('source_input_fingerprints')
        assert_source_inputs(cards, expected_inputs)
        if job.payload['metadata'].get('gate_fingerprints') != gate_fingerprints(cards):
            raise ValueError('Gate authority changed after enqueue; submit a fresh job')
        modes = job.payload['metadata'].get('room_modes', {})
        stations = job.payload['metadata'].get('room_stations', {})
        expected_stations = job.payload['metadata'].get('station_fingerprints', {})
        if expected_stations or any(m == 'station' for m in modes.values()):
            if expected_stations != station_fingerprints(cards, modes, stations):
                raise ValueError('Station authority changed after enqueue; submit a fresh job')
        saved = job.result_summary or {}
        done = tuple(RoomDispatchResult(**r) for r in saved.get('results', []) if r['cleared'])
        if done and saved.get('fingerprints') != self.fingerprints(cards, done):
            raise ValueError('Checkpoint artifact or mission changed; enqueue a fresh job for re-verification')
        routes = job.payload['metadata']['room_models']
        roles = job.payload['metadata']['room_souls']
        board_room_map = (job.payload['metadata'].get('admission') or {}).get('board_room_map') or {}

        def checkpoint(report):
            summary = report.to_dict()
            summary['fingerprints'] = self.fingerprints(cards, report.results)
            return self.store.save_checkpoint(job.job_id, summary)

        def execute(card):
            try:
                self._assert_job_intent(job)
                assert_own_source_inputs(cards, card, expected_inputs)
                outcome = self.execute_card(
                    job.job_id,
                    card,
                    routes[card.room_id],
                    roles[card.room_id],
                    job.payload['metadata']['gate_fingerprints'],
                    mode=modes.get(card.room_id, 'model'),
                    station_id=stations.get(card.room_id),
                    expected_stations=expected_stations,
                    board_room_id=board_room_map.get(card.room_id, card.room_id),
                    expected_runtime=((job.payload['metadata'].get('qualification_binding') or {}).get('card_runtime_identities') or {}).get(card.room_id)
                        if job.payload['metadata']['execution_purpose'] == 'use' else None,
                )
                assert_own_source_inputs(cards, card, expected_inputs)
                return outcome
            except (ValueError, OSError, KeyError, TimeoutError) as exc:
                self.log(job.job_id, {'room_id': card.room_id, 'event': 'blocked', 'reason': str(exc)[:1000]})
                return False, str(exc)[:1000]

        _level_store('begin', self, job.job_id, job, cards)
        _script_gates('begin', self, job, cards, modes, stations, expected_stations)
        made = _made_rooms('begin', self, job, cards, modes, stations, routes, roles, expected_stations, board_room_map)
        if made is not None:
            execute = made.wrap(execute)
        chosen = _rooms_entered('begin', self, job, cards)
        if chosen is not None:
            execute = chosen.wrap(execute)
        unobstructed = _unobstructed('begin', self, job, cards, modes, stations, routes, roles, done)
        if unobstructed is not None:
            done, execute = unobstructed.done, unobstructed.wrap(execute)
        dispatcher = MissionDispatcher(executor_fn=execute, guard_fn=lambda _cmd, _cwd: (True, 'offline gate receipt'),
                                       max_workers=self._wave_workers())
        try:
            report = dispatcher.dispatch(cards, completed_results=done, checkpoint_fn=checkpoint,
                                         **(_unobstructed('dispatch', self, job) or {}))
        finally:
            _level_store('finish', self, job.job_id)
            _rooms_entered('finish', self, job)
            _made_rooms('finish', self, job)
        attested = AttestedReport(report, self.fingerprints(cards, report.results))
        return _unobstructed('report', self, job, cards, attested) or attested

    def _wave_workers(self):
        """How many rooms of one wave run at once. One unless the owner's settings say otherwise."""
        value = self.config.get('wave_workers', 1)
        return value if type(value) is int and 1 <= value <= 16 else 1

    def _execute_station(self, job_id, card, workspace, attempt, station_id, expected_stations, scope_io):
        get_station(station_id)
        station_rel = f'stations/{card.room_id}.py'
        station_path = checked_path(workspace, station_rel)
        if not station_path.is_file():
            raise ValueError('Missing station script: ' + station_rel)
        station_raw = station_path.read_bytes()
        digest = verify_station_bytes(station_id, station_raw)
        if digest != (expected_stations or {}).get(card.room_id + ':' + station_rel):
            raise ValueError('Station authority changed during execution: ' + station_rel)
        max_file = int(self.config.get('station_max_input_bytes', 65536))
        inputs, total_bytes = [], 0
        for local, name in scope_io['inputs'].items():
            if Path(local).parts[0].casefold() in ('station', 'stations'):
                raise ValueError('Starter gear cannot target reserved station directory')
            path = checked_path(workspace, name)
            if not path.is_file():
                raise ValueError('CORD_MISSING_CONTEXT: ' + name)
            size = path.stat().st_size
            if size > max_file or total_bytes + size > 262144:
                raise ValueError('CORD_CAPACITY_HELP: station input exceeds byte cap')
            total_bytes += size
            inputs.append((local, path.read_bytes()))
        _level_store('handed', self, job_id, card, scope_io, inputs)
        attempt.mkdir(parents=True)
        contract_bytes = json.dumps({
            'station_id': station_id,
            'inputs': [n for n, _ in inputs],
            'outputs': list(scope_io['outputs']),
        }).encode('utf-8')
        input_slice = [ArtifactBlob.from_bytes(n, b) for n, b in inputs] + [
            ArtifactBlob.from_bytes('station/runner.py', station_raw),
            ArtifactBlob.from_bytes('station/contract.json', contract_bytes),
        ]
        start = time.monotonic()
        daemon = NodeDaemon('hermes-local', staging_root=attempt / 'materializer',
                            backend=_script_gates('room', self, job_id, card) or self.backend)
        envelope = daemon.execute_manifest(RoomManifest(
            room_id=card.room_id,
            card_id=Path(card.card_path).name,
            party_member='station:' + station_id,
            worker_cmd=['python3', '-I', '/room/in/station/runner.py'],
            input_slice=input_slice,
            contract=RoomContract(room_id=card.room_id, required_files=list(scope_io['outputs'])),
            timeout_sec=60,
            allow_egress=False,
        ))
        event_model = 'station:' + station_id
        self.log(job_id, {
            'room_id': card.room_id,
            'event': 'station_completed',
            'station_id': station_id,
            'station_sha256': digest,
            'model': event_model,
            'latency_ms': round((time.monotonic() - start) * 1000, 1),
            'input_hashes': {n: hashlib.sha256(b).hexdigest() for n, b in inputs},
        })
        return inputs, envelope, event_model

    def _execute_model(self, job_id, card, workspace, attempt, alias, role, scope_io, *, retry_feedback='', expected_guards=None):
        if role not in ('room-worker', 'room-reviewer'):
            raise ValueError('Only new-plan room souls are permitted')
        public_route = getattr(self.models, 'requires_public_classification', lambda _alias: False)(alias)
        from .run_privacy import external_destination
        external = external_destination(self.config['models'][alias])
        if external and self.config['models'][alias].get('provider') not in ('claude_cli', 'hermes'):
            raise ValueError('External AI provider requires an integrated run privacy boundary')
        if external and not public_route:
            raise ValueError('External AI route lacks its trusted provider adapter')
        if external and not getattr(self.models, 'requires_privacy_context', lambda _alias: False)(alias):
            raise ValueError('External AI adapter lacks the run privacy boundary')
        if public_route and retry_feedback:
            retry_feedback = 'Previous attempt failed configured checks. Re-evaluate the mission and public inputs.'
        inputs = []
        for local, name in scope_io['inputs'].items():
            path = checked_path(workspace, name)
            if not path.is_file():
                raise ValueError('CORD_MISSING_CONTEXT: ' + name)
            if path.stat().st_size > self.config['max_input_bytes']:
                raise ValueError('CORD_CAPACITY_HELP: input file exceeds byte cap')
            inputs.append((local, path.read_bytes()))
        _level_store('handed', self, job_id, card, scope_io, inputs)
        mission = Path(card.card_path).read_text()
        mission_match = re.search(r'## Mission\s*\n(.*?)(?=\n## |\Z)', mission, re.DOTALL)
        mission = mission_match.group(1).strip() if mission_match else mission.split('## 3. The Guard')[0]
        from .model_message import room_message_parts, render_room_message
        user_parts = room_message_parts(mission, inputs, scope_io['outputs'], retry_feedback, decode_json=external)
        prompt = render_room_message(user_parts)
        if len(prompt.encode()) > self.config['max_input_bytes']:
            raise ValueError('CORD_CAPACITY_HELP: input slice exceeds configured byte cap')
        from .artifact_shapes import pinned_output_shapes
        options = {'output_paths': tuple(scope_io['outputs'])}
        if public_route:
            from .data_policy import pinned_data_classification, producer_artifact_receipts
            receipts = producer_artifact_receipts(self.root, job_id)
            classification = pinned_data_classification(card, expected_guards, inputs, scope_io, producer_receipts=receipts)
            options['data_classification'] = classification
            if external or getattr(self.models, 'requires_room_identity', lambda _alias: False)(alias):
                options['room_id'] = card.room_id
            if external:
                if self.privacy_context is None:
                    raise ValueError('External AI requires a trusted run privacy issuer')
                options['privacy_context'] = self.privacy_context(job_id, card, alias, attempt, classification, user_parts)
        from .artifact_shapes import forced_answers_on
        forced = forced_answers_on(self.config, alias)
        shapes = pinned_output_shapes(card, expected_guards, scope_io, forced_inputs=dict(inputs) if forced else None)
        from .artifact_shapes import script_fixable_on, with_bare_answer
        if script_fixable_on(self.config):
            shapes = with_bare_answer(shapes, scope_io['outputs'])
        if shapes:
            options['output_shapes'] = shapes
        from .artifact_protocol import empty_slot_answer
        slot = empty_slot_answer(inputs, tuple(scope_io['outputs']), options.get('output_shapes'))
        if slot is not None:
            # an empty slot: a script already gave the answer, so no model is asked
            event = {'model': 'script:empty-slot', 'alias': alias, 'soul': role, 'text': slot, 'latency_ms': 0.0}
        else:
            event = self.models.generate(alias, role, prompt, **options)
        if forced:
            from .artifact_shapes import outside_forced, ask_again_times
            asked_again = 0
            while slot is None and asked_again < ask_again_times(self.config):
                why = outside_forced(event.get('text'), shapes)
                if not why:
                    break
                asked_again += 1
                self.log(job_id, {'room_id': card.room_id, 'event': 'forced_answer_asked_again', 'time': asked_again, 'why': why[:300],
                                  'latency_ms': event.get('latency_ms')})
                again = render_room_message(room_message_parts(mission, inputs, scope_io['outputs'], why, decode_json=external))
                if len(again.encode()) > self.config['max_input_bytes']:
                    break
                event = self.models.generate(alias, role, again, **options)
            event['forced_answers'] = sorted({k for s in (shapes or {}).values() for k in ('one_of', 'id_arrays', 'closed') if k in s})
            if asked_again:
                event['forced_asked_again'] = asked_again
                event['forced_still_outside'] = bool(outside_forced(event.get('text'), shapes))
        files = decode_files(event.pop('text'), tuple(scope_io['outputs']))
        event_model = event['model']
        self.log(job_id, {'room_id': card.room_id, 'event': 'model_completed', 'input_hashes': {n: hashlib.sha256(b).hexdigest() for n, b in inputs}, **event})
        attempt.mkdir(parents=True)
        daemon = NodeDaemon('hermes-local', staging_root=attempt / 'materializer', backend=self.backend)
        envelope = daemon.execute_manifest(RoomManifest(
            room_id=card.room_id,
            card_id=Path(card.card_path).name,
            party_member=alias,
            worker_cmd=['python3', '-I', '-c', WRITER],
            input_slice=[ArtifactBlob.from_bytes('response.json', json.dumps(files).encode())],
            contract=RoomContract(room_id=card.room_id, required_files=list(scope_io['outputs'])),
            timeout_sec=60,
            allow_egress=False,
        ))
        return inputs, envelope, event_model

    def _run_offline_gate(self, job_id, card, workspace, attempt, inputs, envelope, expected_guards, event_model, scope_io, runtime_before=None, runtime_after=None, runtime_observer=None):
        gate = attempt / 'gate'
        work = gate / 'work'
        work.mkdir(parents=True)
        for name, content in inputs:
            dest = checked_path(work, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        current_guards = gate_fingerprints([card])
        if current_guards != {k: v for k, v in expected_guards.items() if k.startswith(card.room_id+':')}:
            raise ValueError('Gate authority changed during inference')
        for name in gate_inputs(card):
            src = checked_path(workspace, name)
            if src.stat().st_size > 1024 * 1024:
                raise ValueError('Gate input file exceeds limit')
            dest = checked_path(work, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            guard_bytes = src.read_bytes()
            if hashlib.sha256(guard_bytes).hexdigest() != expected_guards.get(card.room_id + ':' + name):
                raise ValueError('Gate authority changed during inference: ' + name)
            dest.write_bytes(guard_bytes)
        loot = self._tidy_before_gate(job_id, card, workspace, attempt, envelope.output_loot, expected_guards)
        for blob in loot:
            dest = checked_path(work, blob.rel_path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob.decode_bytes())
        for path in sorted(work.rglob('*'), key=lambda p: len(p.parts), reverse=True):
            path.chmod(0o555 if path.is_dir() else 0o444)
        for guard_cmd in card.guard_commands:
            if violation := preflight_check(guard_cmd):
                raise ValueError(violation)
        gate_cmd = ['/bin/sh', '-eu', '-c', '\n'.join(card.guard_commands)]
        once = getattr(self.backend, 'check_once', None) if self.config.get('fast_gates') is True else None
        unsealed = _script_gates('check', self, job_id, card, gate, gate_cmd, runtime_before)
        if unsealed is not None:
            proc = unsealed
        elif once is not None:
            proc = once(room_dir=gate, worker_cmd=gate_cmd, timeout_sec=60)
        else:
            proc = self.backend.execute(
                room_dir=gate,
                worker_cmd=gate_cmd,
                scoped_env={},
                allow_net=False,
                timeout_sec=60,
            )
        if runtime_observer is not None:
            runtime_after = runtime_observer()
        receipt = {
            'room_id': card.room_id,
            'event': 'gate_completed',
            'stage': 'code_preflight' if 'PRE-GATE HOLD' in proc.stdout else 'acceptance',
            'exit_code': proc.returncode,
            'stdout': proc.stdout[-4000:],
            'stderr': proc.stderr[-4000:],
            'model': event_model,
            'input_hashes': {name: hashlib.sha256(content).hexdigest() for name, content in inputs},
            'gate_hashes': {key: value for key, value in expected_guards.items() if key.startswith(card.room_id + ':')},
            'artifact_hashes': {b.rel_path: b.sha256 for b in loot},
            'scope_io': scope_io,
            'runtime_identity_before': runtime_before,
            'runtime_identity_after': runtime_after,
            'stored_artifact_hashes': {b.rel_path: b.sha256 for b in promoted_blobs(loot, scope_io)},
        }
        if unsealed is not None:
            receipt.update(unsealed.receipt)
        (attempt / 'gate-receipt.json').write_text(json.dumps(receipt, indent=2))
        self.log(job_id, receipt)
        if proc.returncode:
            return False, 'Offline gate rejected outputs: ' + (proc.stderr or proc.stdout)[-1000:]
        if runtime_before and runtime_after and runtime_before.get('schema') and runtime_after.get('schema') and runtime_before != runtime_after:
            raise ValueError('Runtime authority changed during room execution; retest this executor version')
        promote_verified(promoted_blobs(loot, scope_io), workspace, attempt)
        if unsealed is not None:
            return True, 'Plain script: locks opened in the engine lock helper, no sealed gate step; declared artifacts promoted with rollback'
        return True, 'Offline gates passed; declared artifacts promoted with rollback'

    def _tidy_before_gate(self, job_id, card, workspace, attempt, loot, expected_guards):
        """The room's answer files with what a script can fix already fixed (see tidy_answer). The gate then
        judges these bytes and these bytes are promoted. Which files are JSON answers is read from the room's
        own sealed spec, checked against its admitted fingerprint. The file as written is kept and logged."""
        if self.config.get('tidy_outputs', True) is False:
            return list(loot)
        sealed = {}
        for part, ending in (('spec', '.json'), ('extra', '.constraints.json')):
            name = 'sealed_eval/' + card.room_id + ending
            pinned = (expected_guards or {}).get(card.room_id + ':' + name)
            if pinned is None:
                continue
            raw = checked_path(workspace, name).read_bytes()
            if hashlib.sha256(raw).hexdigest() != pinned:
                raise ValueError('Gate authority changed during inference: ' + name)
            sealed[part] = raw
        try:
            checks = json.loads(sealed['spec']) if 'spec' in sealed else []
            rules = json.loads(sealed['extra'])['constraints'] if 'extra' in sealed else []
            main = {check['path']: check for check in checks}
            result = []
            for blob in loot:
                if blob.rel_path not in main:
                    result.append(blob)
                    continue
                written = blob.decode_bytes()
                extras = [(rule.get('when'), rule['check']) for rule in rules if rule['check']['path'] == blob.rel_path]
                tidied = tidy_answer(written, main[blob.rel_path], extras)
                if tidied == written:
                    result.append(blob)
                    continue
                kept = attempt / 'as-written' / blob.rel_path
                kept.parent.mkdir(parents=True, exist_ok=True)
                kept.write_bytes(written)
                fresh = ArtifactBlob.from_bytes(blob.rel_path, tidied)
                self.log(job_id, {'room_id': card.room_id, 'event': 'output_tidied', 'path': blob.rel_path,
                                  'as_written_sha256': blob.sha256, 'tidied_sha256': fresh.sha256,
                                  'as_written_bytes': len(written), 'tidied_bytes': len(tidied)})
                result.append(fresh)
            return result
        except (ValueError, KeyError, TypeError, AttributeError):
            return list(loot)  # a spec this step cannot read: the gate judges the files as written

    @staticmethod
    def _classify_failure(detail: str) -> str:
        if 'PRE-GATE HOLD' in detail:
            return 'CODE_PREFLIGHT_REJECTED'
        if 'Offline gate rejected' in detail:
            return 'GATE_REJECTED'
        if 'PREFLIGHT_BLOCKED' in detail or 'authority changed' in detail:
            return 'PREFLIGHT_OR_AUTHORITY'
        if 'Invalid' in detail or 'JSON' in detail or 'declared' in detail or 'empty' in detail:
            return 'MODEL_OUTPUT_INVALID'
        return 'ROOM_EXECUTION_ERROR'

    @staticmethod
    def _is_non_retryable(detail: str) -> bool:
        return any(
            tok in detail
            for tok in ('authority changed', 'Station script', 'CORD_MISSING_CONTEXT', 'CORD_CAPACITY_HELP', 'Legacy souls',
                        'Host input exceeds', 'Host inference requires', 'Host workspace needs',
                        'Owner-disabled host', 'Public provider input', 'Public input differs', 'Room data policy')
        )

    def _record_conversion(self, job_id: str, room_id: str, initial_error: str, intervention: str, resulting_state: str) -> None:
        if self.conversions is None:
            return
        try:
            self.conversions.record(
                {
                    'job_id': job_id,
                    'room_id': room_id,
                    'failure_mode': self._classify_failure(initial_error),
                    'root_cause': initial_error[:600],
                    'intervention': intervention[:600],
                    'resulting_state': resulting_state,
                    'promote_to_permanent_gate': False,
                }
            )
        except (ValueError, OSError, RuntimeError, TypeError) as exc:
            self.log(job_id, {'room_id': room_id, 'event': 'conversion_log_failed', 'error': str(exc)[:300]})

    def _run_attempt(self, job_id, card, alias, role, expected_guards, *, mode='model', station_id=None, expected_stations=None, retry_feedback='', expected_runtime=None):
        workspace = Path(card.workspace_root).resolve()
        scope_io = read_scope_io(card, expected_guards)
        scope_io = _made_rooms('scope', self, job_id, card, scope_io) or scope_io  # a made room: its own slot, its own place
        attempt = self.root / 'jobs' / job_id / card.room_id / uuid.uuid4().hex
        runtime_before = self._observe_runtime(alias, role, mode, station_id)
        if expected_runtime is not None and runtime_before != expected_runtime:
            raise ValueError('Runtime authority changed: this executor has no matching qualified smoke report')
        self.log(job_id, {'room_id': card.room_id, 'event': 'room_attempt_started', 'mode': mode,
                          'implementation': station_id if mode == 'station' else alias, 'attempt_id': attempt.name})
        if mode == 'station':
            inputs, envelope, event_model = self._execute_station(job_id, card, workspace, attempt, station_id, expected_stations, scope_io)
        elif mode == 'model':
            inputs, envelope, event_model = self._execute_model(
                job_id, card, workspace, attempt, alias, role, scope_io, retry_feedback=retry_feedback,
                expected_guards=expected_guards,
            )
        else:
            raise ValueError('Unsupported room execution mode: ' + repr(mode))
        if not envelope.gate_passed:
            _level_store('gated', self, job_id, card, attempt, envelope, scope_io, False, envelope.gate_report)
            return False, envelope.gate_report
        ok, detail = self._run_offline_gate(job_id, card, workspace, attempt, inputs, envelope, expected_guards, event_model, scope_io,
                                            runtime_before, runtime_observer=lambda: self._observe_runtime(alias, role, mode, station_id))
        _level_store('gated', self, job_id, card, attempt, envelope, scope_io, ok, detail)
        self.log(job_id, {'room_id': card.room_id, 'event': 'room_attempt_completed', 'cleared': ok,
                          'attempt_id': attempt.name, 'detail': detail})
        return ok, detail

    def execute_card(
        self,
        job_id,
        card,
        alias,
        role,
        expected_guards,
        *,
        mode='model',
        station_id=None,
        expected_stations=None,
        board_room_id=None,
        max_retries=None,
        expected_runtime=None,
    ):
        target_room = board_room_id or card.room_id
        if mode == 'station':
            ok, detail = self._run_attempt(
                job_id, card, alias, role, expected_guards, mode='station',
                station_id=station_id, expected_stations=expected_stations,
                expected_runtime=expected_runtime,
            )
            if not ok:
                self._record_conversion(job_id, target_room, detail, f'station:{station_id} rejected', 'ANDON_TRIPPED')
            return ok, detail

        models_cfg = self.config.get('models') or {}
        requires_public = getattr(self.models, 'requires_public_classification', lambda _alias: False)
        host_fallback = ('local-reviewer' in models_cfg and requires_public('local-reviewer'))
        if requires_public(alias) or host_fallback:
            retries = 0
        elif max_retries is None:
            retries = len(self._step_up(alias, models_cfg, requires_public))
        else:
            retries = max(0, int(max_retries))

        try:
            ok1, detail1 = self._run_attempt(job_id, card, alias, role, expected_guards, mode='model', expected_runtime=expected_runtime)
        except (ValueError, OSError, KeyError, TimeoutError) as exc:
            detail1 = str(exc)[:1000]
            ok1 = False
            if self._is_non_retryable(detail1):
                raise

        if ok1:
            return True, detail1
        if retries < 1 or self._is_non_retryable(detail1):
            self._record_conversion(job_id, target_room, detail1, f'model:{alias} no_retry', 'ANDON_TRIPPED')
            return False, detail1

        # Break glass (owner, 2026-11-22): after a failed try a bigger model takes the room as a stopgap, and the
        # rescue is recorded because it means the room or its context needs work.
        steps = self._step_up(alias, models_cfg, requires_public)[:retries] or [alias]
        detail, tried = detail1, alias
        for next_alias in steps:
            self.log(job_id, {
                'room_id': card.room_id,
                'event': 'escalation_retry',
                'from_model': tried,
                'to_model': next_alias,
                'reason': detail[:300],
            })
            try:
                from .models import ensure_started
                if ensure_started(models_cfg[next_alias]):
                    self.log(job_id, {'room_id': card.room_id, 'event': 'overflow_model_started', 'model': next_alias})
                ok2, detail2 = self._run_attempt(
                    job_id, card, next_alias, role, expected_guards, mode='model', retry_feedback=__import__('dungeon_coordinator.model_message', fromlist=['second_ask_line']).second_ask_line(detail), expected_runtime=expected_runtime
                )
            except (ValueError, OSError, KeyError, TimeoutError) as exc:
                detail2 = str(exc)[:1000]
                ok2 = False
            if ok2:
                self._record_conversion(
                    job_id, target_room, detail1, f'auto_escalated:{alias}->{next_alias}', 'RESCUED'
                )
                return True, f'Rescued via {next_alias}: {detail2}'
            detail, tried = detail2, next_alias
            if self._is_non_retryable(detail2):
                break  # a bigger model cannot fix this kind of failure
        self._record_conversion(
            job_id, target_room, detail, f'escalated:{alias}->{tried} still_failed', 'ANDON_TRIPPED'
        )
        return False, detail

    def _step_up(self, alias, models_cfg, requires_public):
        """The bigger models a failed room may step up to, in order. Owner-configured in room_escalation;
        without it, the older single step to local-reviewer. Never steps up to an outside (public) route."""
        configured = (self.config.get('room_escalation') or {}).get(alias)
        if configured is None:
            configured = ['local-reviewer'] if alias != 'local-reviewer' else []
        return [step for step in configured if step in models_cfg and step != alias and not requires_public(step)]


class AttestedReport:
    def __init__(self, report, fingerprints):
        self.report, self.fingerprints = report, fingerprints
        self.all_cleared = report.all_cleared
        self.paused_at_checkpoint = report.paused_at_checkpoint
        self.results = report.results

    def to_dict(self):
        return {**self.report.to_dict(), 'fingerprints': self.fingerprints}
