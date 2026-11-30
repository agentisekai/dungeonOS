"""The open run of a Python program (setting python_programs_open_run: true; absent: nothing here runs and a
program's calls go the per-call way: every call its own saved level, request and job).

Owner, 2026-11-30: a program is admitted ONCE and that opens ONE run; each call feeds its rooms into that open
run as Python goes. "i asked for the sandboxed environment, the database, the fingerprinting"; "All the database
calls stay"; "the mapping and graphing are all still important".

What one open run is
--------------------
One request, one job in the queue, one job folder, one event record (events.jsonl), one level store database,
one ledger. It is opened at the program's first call:

  the opening room   a one-room level is saved, prepared and admitted on the engine's normal path (the request,
                     the permit, the gate's self-test, the queue). Its room is a transform (the byte-copy script)
                     that takes the program's identity (name, fingerprint of the file, of the library, of each
                     starter file) into the run behind a gate that holds the copy to the handed bytes. This is the
                     one admission a program pays for.
  the runner         takes the job as any job, checks what it checks for any job, runs the opening room, and then
                     HOLDS THE JOB OPEN instead of ending it.
  a call             one room, a wave of independent rooms, or rooms that belong together (a quest, a level, a
                     module). The rooms are numbered on from the run's last room (room_02, room_03, ...), made
                     into cards and sealed gate files by the designer's own materialize step in the run's ONE
                     workspace, each gate self-tested (a proof the engine already remembers is reused, as at any
                     admission), fingerprinted, declared in the level store, and run by the runner's own
                     execute_card: its sandbox from the hot rooms, the sealed gate step, the ladder (second ask
                     with what the check said, then player 2), the events with input and output fingerprints.
                     Rooms of one call run side by side in waves on the run's wave workers; a refused room holds
                     back only the rooms that read from it, and the call hands back what cleared plus the refusal.
  the end            when the program ends the run is drained, the store sealed and checked, the ledger and the
                     report written, and the job ends in the queue: CLEARED when every room cleared, ANDON when
                     any was refused. The engine stays up.

What a fed room reads
---------------------
Every file a call hands in is matched by its fingerprint. Bytes an earlier room of this run wrote and its gate
verified are read from that room's own verified output: the reading room is named a reader of that cell, and no
copy room stands in between. Bytes the program made itself become a starter cell written by "program" (the
same bytes handed again are the same cell, with one more reader). in/task.txt, when not handed, is the request.
Inside its sandbox a room still sees the file names it declares (in/input.json, out/answer.json): the engine's
scoped input and output map keeps each room's files apart, so rooms of a wave need no renamed files and rooms
with the same gate share one gate proof.

The level store in an open run
------------------------------
A level store is sealed before its first room when the level is known in advance. An open run cannot know its
rooms in advance, so its store takes declarations as rooms arrive and is sealed when the run closes. What it
holds to is unchanged: one writer per cell, a cell is written once and never changed, an output is written only
with the receipt of a gate that opened, a room reads only a cell it is named a reader of, nothing is deleted.
What differs is only when the list of cells and readers becomes final: at the close, not at the start. A reader
added to a cell is recorded as its own event ("reader_added"). After the seal nothing can be added.

Settings
--------
python_programs_open_run  true: on. Absent: off.
open_run_queue            the most unfinished rooms an open run holds; a call that would go over waits (absent:
                          256). Rooms run at most wave_workers at a time, as in any run.
An open run always runs every gate in its sealed step, whatever script_gates says.

Not built: continuing an open run after the engine stopped (start the program again); taking rooms over from an
earlier run (start_at_failed_room); rooms made by script and rooms entered by script inside an open run (the
program's own `for` and `if` do that work); normal-use runs (an open run is a Test run, as every call is today).
"""
import base64
import dataclasses
import hashlib
import json
import re
import sqlite3
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

SETTING, QUEUE = 'python_programs_open_run', 'open_run_queue'
MARK = 'open-run.json'
PROGRAM = 'program'
_EXPECTED, _RUNS, _LOCK = {}, {}, threading.Lock()
_NOT_ROOM = ('depends_on', '_after', 'input_type', 'output_type', 'quest')
_OWN = re.compile(r'(room_\d+)[-.]')

_OPEN_TABLES = """
CREATE TABLE IF NOT EXISTS event_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,
    action TEXT NOT NULL CHECK (action IN (
        'declare', 'seal', 'write', 'read', 'read_refused',
        'failed_attempt', 'reader_added'
    )),
    cell TEXT,
    who TEXT,
    sha256 TEXT
);
CREATE TABLE IF NOT EXISTS open_run (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    opened_at REAL NOT NULL
);
"""
# The plain store refuses to write an output before the seal. In an open run the seal comes last, so that one
# clause is left out; every other clause of the guard is kept word for word.
_OPEN_GUARD = """
DROP TRIGGER IF EXISTS cells_update_guard;
CREATE TRIGGER cells_update_guard
BEFORE UPDATE ON cells
WHEN OLD.sha256 IS NOT NULL
     OR NEW.name IS NOT OLD.name
     OR NEW.writer IS NOT OLD.writer
     OR NEW.kind IS NOT OLD.kind
     OR NEW.sha256 IS NULL
BEGIN SELECT RAISE(ABORT, 'cell cannot be changed'); END;
INSERT OR IGNORE INTO open_run VALUES (1, strftime('%s', 'now'));
"""


def _sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else str(data).encode('utf-8')).hexdigest()


def on(config):
    return config.get(SETTING) is True


# ---------------------------------------------------------------------------------------------------------
# the level store of an open run

_STORE_CLASS = []


def _store_class():
    if _STORE_CLASS:
        return _STORE_CLASS[0]
    from .level_store import LevelStore, _digest, _now

    class OpenLevelStore(LevelStore):
        """A level store that takes declarations as rooms arrive and is sealed when its run closes."""

        def add_reader(self, cell, reader):
            """Name one more reader of a declared cell. Recorded as its own event. Refused after the seal."""
            if not isinstance(reader, str) or not reader:
                raise ValueError('reader must be a nonempty string')

            def add():
                row = self.connection.execute('SELECT writer FROM cells WHERE name = ?', (cell,)).fetchone()
                if row is None:
                    raise ValueError('cell is not declared')
                if row['writer'] == reader:
                    raise ValueError('writer cannot be a reader')
                if self.connection.execute('SELECT 1 FROM readers WHERE cell = ? AND reader = ?', (cell, reader)).fetchone():
                    return False
                self.connection.execute('INSERT INTO readers(cell, reader) VALUES (?, ?)', (cell, reader))
                self._event('reader_added', cell, reader)
                return True
            return self._transaction(add)

        def write_cell(self, cell, writer, data, *, gate_receipt=None, pieces=None):
            """LevelStore.write_cell for a store that is sealed last: the same rules (declared cell, its one
            writer, written once, an output only with the receipt of a gate that opened), without the rule that
            the store must already be sealed."""
            if not isinstance(data, bytes):
                raise TypeError('data must be bytes')
            if pieces:
                raise ValueError('pieces are not written by an open run')
            if gate_receipt is not None and not isinstance(gate_receipt, dict):
                raise TypeError('gate_receipt must be a dict')
            receipt = None if gate_receipt is None else json.dumps(gate_receipt, allow_nan=False, sort_keys=True)
            fingerprint = _digest(data)

            def write():
                row = self.connection.execute('SELECT writer, kind, sha256 FROM cells WHERE name = ?', (cell,)).fetchone()
                if row is None:
                    raise ValueError('cell is not declared')
                if row['writer'] != writer:
                    raise ValueError('wrong writer')
                if row['sha256'] is not None:
                    raise ValueError('cell is already written')
                if row['kind'] == 'output' and (gate_receipt is None or type(gate_receipt.get('exit_code')) is not int
                                                or gate_receipt['exit_code'] != 0):
                    raise ValueError('output needs a successful gate receipt')
                self.connection.execute('INSERT OR IGNORE INTO blobs(sha256, data) VALUES (?, ?)', (fingerprint, data))
                if self.connection.execute('SELECT data FROM blobs WHERE sha256 = ?', (fingerprint,)).fetchone()[0] != data:
                    raise ValueError('fingerprint collision or corrupted blob')
                self.connection.execute('UPDATE cells SET sha256 = ?, size = ?, written_at = ?, receipt = ? WHERE name = ?',
                                        (fingerprint, len(data), _now(), receipt, cell))
                self._event('write', cell, writer, fingerprint)
                return fingerprint
            return self._transaction(write)

    _STORE_CLASS.append(OpenLevelStore)
    return OpenLevelStore


def open_store(path):
    """Open (or make) the level store of an open run."""
    path = Path(path)
    if not path.exists():
        first = sqlite3.connect(str(path), isolation_level=None)
        try:
            first.executescript(_OPEN_TABLES)
        finally:
            first.close()
    store = _store_class()(path)
    if store.connection.execute('SELECT count(*) FROM open_run').fetchone()[0] == 0:
        if store.connection.execute('SELECT sealed FROM settings WHERE id = 1').fetchone()[0]:
            raise ValueError('this level store is already sealed')
        store.connection.executescript(_OPEN_GUARD)
    return store


# ---------------------------------------------------------------------------------------------------------
# what the runner asks at the top of every job

def claim(runner, job):
    """The open run this job is, or None for any other job."""
    request_id = ((job.payload.get('metadata') or {}).get('qualification_binding') or {}).get('request_id')
    with _LOCK:
        run = _EXPECTED.pop(request_id, None) if isinstance(request_id, str) else None
    if run is None and (runner.root / 'jobs' / job.job_id / MARK).is_file():
        raise ValueError('This job was the open run of a Python program, and that program ended with the engine. Start the program again.')
    return run


def of(record):
    return _RUNS.get(record.get('run_id'))


class Report:
    """What the queue is handed when an open run ends."""
    paused_at_checkpoint = False

    def __init__(self, summary, results, fingerprints):
        self.summary, self.results, self.fingerprints = summary, tuple(results), fingerprints
        self.all_cleared = bool(summary['all_cleared'])

    def to_dict(self):
        return self.summary


class Run:
    def __init__(self, service, record):
        self.service, self.record, self.run_id = service, record, record['run_id']
        self.config = service.config
        self.runner = self.job = self.job_id = self.request_id = self.workspace = None
        self.state, self.why = 'WAITING', ''
        self.opened, self.closing, self.finished = threading.Event(), threading.Event(), threading.Event()
        self.admit, self.cond, self.keep = threading.RLock(), threading.Condition(), threading.Lock()
        self.in_flight = 0
        self.entries, self.order, self.cards = [], [], {}
        self.names, self.call_of, self.spec_of, self.name_count = {}, {}, {}, {}
        self.modes, self.stations, self.routes, self.roles = {}, {}, {}, {}
        self.guards, self.station_marks, self.source = {}, {}, {}
        self.identity, self.needs, self.seen = {}, {}, {}
        self.outcome, self.because, self.waits, self.results = {}, {}, {}, {}
        self.fingerprints, self.proofs = {}, {}
        self.used = set()
        self.cell_writer, self.starter_by_sha, self.out_by_sha, self.scope = {}, {}, {}, {}
        self.groups, self.feeds = [], 0
        self.pool = None
        self.shadow = None
        self.cp_due, self.cp_stop, self.cp_thread, self.pause_asked = threading.Event(), False, None, False
        self.began = time.time()
        self.spent = {'admit': 0.0, 'run': 0.0, 'wait': 0.0}
        self.closed = {}

    # ---- the lane thread: open, hold, close -----------------------------------------------------------------
    def hold(self, runner, job):
        self.runner, self.job, self.job_id = runner, job, job.job_id
        try:
            ok = self._begin()
        except BaseException as error:
            self.state, self.why = 'FAILED', f'{type(error).__name__}: {error}'[:600]
            self._close_store()
            self.opened.set()
            self.finished.set()
            raise
        if not ok:
            self.state = 'REFUSED'
            self.opened.set()
            report = self._finish()
            self.finished.set()
            return report
        self.state = 'OPEN'
        with _LOCK:
            _RUNS[self.run_id] = self
        self.cp_thread = threading.Thread(target=self._checkpoints, name=self.job_id + '-checkpoints', daemon=True)
        self.cp_thread.start()
        self.opened.set()
        try:
            while not self.closing.wait(0.5):
                if self.service.stop_event.is_set() or self.pause_asked:
                    with self.admit:
                        self.state, self.why = 'CLOSING', ('the engine is stopping' if self.service.stop_event.is_set()
                                                           else 'the run was paused from the queue; an open run cannot wait, so it closes')
                    break
            return self._finish()
        finally:
            with _LOCK:
                _RUNS.pop(self.run_id, None)
            self.state = 'CLOSED'
            self.finished.set()

    def _begin(self):
        from dsh.dispatcher import MissionDispatcher, parse_mission_card
        from .worker import assert_source_inputs, gate_fingerprints, station_fingerprints
        runner, job = self.runner, self.job
        meta = job.payload['metadata']
        if meta.get('execution_purpose') != 'test':
            raise ValueError('An open run is a Test run')
        if (job.result_summary or {}).get('results'):
            raise ValueError('An open run cannot be continued; start the program again')
        cards = [parse_mission_card(path) for path in job.payload['card_paths']]
        if len(cards) != 1:
            raise ValueError('An open run starts from its one opening room')
        expected_inputs = meta.get('source_input_fingerprints')
        assert_source_inputs(cards, expected_inputs)
        if meta.get('gate_fingerprints') != gate_fingerprints(cards):
            raise ValueError('Gate authority changed after enqueue; submit a fresh job')
        modes, stations = meta.get('room_modes', {}), meta.get('room_stations', {})
        expected_stations = meta.get('station_fingerprints', {})
        if expected_stations != station_fingerprints(cards, modes, stations):
            raise ValueError('Station authority changed after enqueue; submit a fresh job')
        card = cards[0]
        self.workspace = Path(card.workspace_root).resolve()
        draft = self.service.designer.get((meta.get('admission') or {}).get('draft_id'))
        if len(draft['rooms']) != 1 or draft['rooms'][0]['id'] != card.room_id:
            raise ValueError('The opening draft is not the one opening room')
        job_dir = runner.root / 'jobs' / job.job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / MARK).write_text(json.dumps({'schema': 'open-run-v1', 'run_id': self.run_id, 'program': self.record.get('name'),
                                                 'program_sha256': self.record.get('program_sha256'), 'request_id': self.request_id,
                                                 'opened': time.time()}, indent=1))
        workers = runner._wave_workers()
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=job.job_id + '-room')
        self.dispatcher = MissionDispatcher(executor_fn=self._executor, guard_fn=lambda _cmd, _cwd: (True, 'offline gate receipt'), max_workers=1)
        runner.log(job.job_id, {'event': 'open_run_opened', 'run_id': self.run_id, 'program': self.record.get('name'),
                                'program_sha256': self.record.get('program_sha256'), 'wave_workers': workers, 'queue': self._bound()})
        self._open_store()
        entry = draft['rooms'][0]
        proofs = {proof.get('room_id'): proof for proof in (meta.get('admission') or {}).get('gate_proofs') or [] if isinstance(proof, dict)}
        task = self.workspace / 'in' / 'task.txt'
        if task.is_file():
            self.starter_by_sha.setdefault(_sha(task.read_bytes()), 'in/task.txt')
        group = {'call': 0, 'name': 'the program as admitted', 'cards': cards, 'expected': expected_inputs or {}, 'rooms': [card.room_id], 'grouped': True}
        self._register(card, entry, 'program', 0, {'id': 'program', 'station_id': entry.get('station_id'), 'inputs': ['in/program.json'],
                                                    'outputs': ['out/program.json']},
                       dict(meta.get('gate_fingerprints') or {}), dict(expected_stations), group, proofs.get(card.room_id))
        self.used.update(path.casefold() for path in entry['outputs'])
        self.entries.append(entry)
        self.groups.append(group)
        self._declare(cards)
        with self.cond:
            self.in_flight += 1
        result = self._run_room(card.room_id)
        return bool(result.cleared)

    def _bound(self):
        value = self.config.get(QUEUE, 256)
        return value if type(value) is int and 1 <= value <= 4096 else 256

    # ---- the level store ------------------------------------------------------------------------------------
    def _open_store(self):
        from . import level_store_shadow as shadow
        if shadow.setting(self.config) != 'shadow':
            return
        try:
            path = shadow.store_path(self.runner.root, self.job_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            with shadow._OPEN_LOCK:
                store = open_store(path)
                store.connection.execute('PRAGMA synchronous = NORMAL')
                self.shadow = shadow.Shadow(store, self.job_id, self.runner.log, {}, lambda _card, rel: rel)
                shadow._shadows(self.runner)[self.job_id] = self.shadow
            self.runner.log(self.job_id, {'event': 'level_store_opened', 'mode': 'shadow', 'open_run': True, 'resumed': False,
                                          'cells': 0, 'starter_cells': 0, 'written': 0, 'problems': []})
        except Exception as error:  # noqa: BLE001 -- shadow mode: a store fault is recorded and the run carries on
            self.shadow = None
            self.runner.log(self.job_id, {'event': 'level_store_error', 'where': 'open', 'error': f'{type(error).__name__}: {error}'[:500]})

    def _declare(self, cards, writers=None):
        """One cell per output of each new room (its one writer), the room named a reader of every cell it reads;
        a file no room writes becomes a starter cell, written now."""
        writers = writers or {}
        for card in cards:
            for rel in card.declared_loot:
                self.cell_writer[rel] = card.room_id
        if self.shadow is None:
            for card in cards:
                for rel in card.starter_gear:
                    self.cell_writer.setdefault(rel, writers.get(rel, 'owner'))
            return
        store, started = self.shadow.store, time.perf_counter()
        try:
            for card in cards:
                for rel in card.declared_loot:
                    store.declare_cell(rel, card.room_id, [], kind='output')
            for card in cards:
                for rel in card.starter_gear:
                    writer = self.cell_writer.get(rel)
                    if writer is None:
                        writer = self.cell_writer[rel] = writers.get(rel, 'owner')
                        store.declare_cell(rel, writer, [card.room_id], kind='starter')
                        store.write_cell(rel, writer, (self.workspace / rel).read_bytes())
                    elif writer != card.room_id:
                        store.add_reader(rel, card.room_id)
        except Exception as error:  # noqa: BLE001
            self.shadow.error('declare', error)
        self.shadow.spent(started)

    def _close_store(self):
        if self.shadow is None:
            return None
        from . import level_store_shadow as shadow
        try:
            self.shadow.store.seal()
        except Exception as error:  # noqa: BLE001
            self.shadow.error('seal', error)
        summary = shadow.finish(self.runner, self.job_id)
        self.shadow = None
        return summary

    # ---- one room -------------------------------------------------------------------------------------------
    def _register(self, card, entry, name, call, spec, guards, station_marks, group, proof):
        rid = card.room_id
        self.cards[rid], self.names[rid], self.call_of[rid], self.spec_of[rid] = card, name, call, spec
        self.order.append(rid)
        self.modes[rid] = entry.get('mode', 'model')
        self.stations[rid] = entry.get('station_id') if self.modes[rid] == 'station' else None
        self.routes[rid], self.roles[rid] = entry['model'], entry['soul']
        prefix = rid + ':'
        self.guards[rid] = {key: value for key, value in guards.items() if key.startswith(prefix)}
        self.station_marks[rid] = {key: value for key, value in station_marks.items() if key.startswith(prefix)}
        self.source[rid] = group
        self.proofs[rid] = proof
        self.scope[rid] = entry.get('scope_io') or {'inputs': {path: path for path in card.starter_gear},
                                                    'outputs': {path: path for path in card.declared_loot}}
        by_writer = sorted({self.cell_writer[rel] for rel in card.starter_gear if str(self.cell_writer.get(rel, '')).startswith('room_')}
                           | set(card.depends_on))
        self.needs[rid] = [dep for dep in by_writer if dep != rid]

    def _identify(self, cards, group):
        from .unobstructed import room_identity
        meta = {'gate_fingerprints': {key: value for card in cards for key, value in self.guards[card.room_id].items()},
                'station_fingerprints': {key: value for card in cards for key, value in self.station_marks[card.room_id].items()},
                'source_input_fingerprints': group['expected']}
        for card in cards:
            rid = card.room_id
            try:
                self.identity[rid] = room_identity(self.runner, card, meta, self.modes[rid], self.stations[rid], self.routes[rid],
                                                   self.roles[rid], self.seen)
            except Exception as error:  # noqa: BLE001 -- the identity is for the ledger; the room runs without it
                self.identity[rid] = {'fault': f'{type(error).__name__}: {error}'[:300]}

    def _executor(self, card):
        """What the runner's own `execute` does for one room of any job."""
        from .worker import assert_own_source_inputs
        rid, group = card.room_id, self.source[card.room_id]
        try:
            self.runner._assert_job_intent(self.job)
            assert_own_source_inputs(group['cards'], card, group['expected'])
            outcome = self.runner.execute_card(self.job_id, card, self.routes[rid], self.roles[rid], self.guards[rid],
                                               mode=self.modes[rid], station_id=self.stations[rid],
                                               expected_stations=self.station_marks[rid], board_room_id=self.names[rid])
            assert_own_source_inputs(group['cards'], card, group['expected'])
            return outcome
        except (ValueError, OSError, KeyError, TimeoutError) as exc:
            self.runner.log(self.job_id, {'room_id': rid, 'event': 'blocked', 'reason': str(exc)[:1000]})
            return False, str(exc)[:1000]
        except Exception as exc:  # noqa: BLE001 -- one room's fault is that room's refusal; the run stays open
            said = f'{type(exc).__name__}: {exc}'[:1000]
            self.runner.log(self.job_id, {'room_id': rid, 'event': 'blocked', 'reason': said})
            return False, said

    def _run_room(self, rid):
        from dsh.dispatcher import RoomDispatchResult
        card = self.cards[rid]
        try:
            blocked = [dep for dep in self.needs[rid] if self.outcome.get(dep) in ('refused', 'held_back')]
            if blocked:
                roots = sorted({root for dep in blocked for root in self.because.get(dep, [dep])})
                self.runner.log(self.job_id, {'room_id': rid, 'event': 'room_held_back', 'reads_from': blocked, 'refused_rooms': roots})
                result = RoomDispatchResult(room_id=rid, cleared=False, executor_ok=False, loot_ok=False, guard_ok=False,
                                            detail='Executor failed: HELD BACK, not run: it reads from ' + ', '.join(blocked)
                                                   + ' (refused: ' + ', '.join(roots) + ')', latency_ms=0.0)
                with self.keep:
                    self.outcome[rid], self.because[rid], self.waits[rid], self.results[rid] = 'held_back', roots, blocked, result
                return result
            try:
                result = self.dispatcher._run_card(card)
            except Exception as error:  # noqa: BLE001 -- nothing a room does may end the run or leave it counted as running
                said = f'{type(error).__name__}: {error}'[:1000]
                self.runner.log(self.job_id, {'room_id': rid, 'event': 'blocked', 'reason': said})
                result = RoomDispatchResult(room_id=rid, cleared=False, executor_ok=False, loot_ok=False, guard_ok=False,
                                            detail='Executor failed: ' + said, latency_ms=0.0)
            marks = self._marks(card, result.cleared)
            with self.keep:
                self.results[rid] = result
                self.outcome[rid] = 'cleared' if result.cleared else 'refused'
                if not result.cleared:
                    self.because[rid] = [rid]
                self.fingerprints.update(marks)
                if result.cleared:
                    for local, stored in self.scope[rid]['outputs'].items():
                        self.out_by_sha.setdefault(marks[rid + ':' + stored], []).append((rid, stored, local))
            return result
        finally:
            with self.cond:
                self.in_flight -= 1
                self.cond.notify_all()

    def _marks(self, card, cleared):
        """This room's part of the run's fingerprints: what the runner's own `fingerprints` records for it."""
        from .worker import checked_path
        marks, rid = {}, card.room_id
        try:
            for name in card.starter_gear:
                source = checked_path(self.workspace, name)
                if source.is_file():
                    marks['input:' + rid + ':' + name] = _sha(source.read_bytes())
            marks['card:' + rid] = _sha(Path(card.card_path).read_bytes())
            if cleared:
                for name in card.declared_loot:
                    marks[rid + ':' + name] = _sha(checked_path(self.workspace, name).read_bytes())
        except (OSError, ValueError) as error:
            self.runner.log(self.job_id, {'room_id': rid, 'event': 'open_run_error', 'where': 'fingerprints', 'error': str(error)[:300]})
        return marks

    # ---- a call: admit its rooms into the open run ----------------------------------------------------------
    def feed(self, number, members, *, grouped, name):
        """Run the rooms of one call inside this open run. `members`: [{'spec': room as Module writes it,
        'files': {the path the room reads: text}}]; grouped: the rooms belong together (they share the files and
        read each other's outputs), else they are independent (one room, or a wave)."""
        began = time.monotonic()
        offset = self._events_size()
        with self.admit:
            if self.state != 'OPEN':
                return {'state': 'HELD', 'job_id': self.job_id, 'request_id': self.request_id, 'files': {},
                        'said': 'the open run of this program takes no more rooms: ' + (self.why or self.state.lower())}
            waited = self._wait_for_space(len(members))
            try:
                group = self._admit(number, members, grouped, name)
            except (ValueError, OSError, KeyError, TypeError) as error:
                self.runner.log(self.job_id, {'event': 'rooms_not_admitted', 'call': number, 'name': name, 'why': f'{type(error).__name__}: {error}'[:600]})
                return {'state': 'HELD', 'job_id': self.job_id, 'request_id': self.request_id, 'files': {},
                        'said': f'not admitted: {error}'[:600], 'admit_seconds': round(time.monotonic() - began, 2)}
        admitted = time.monotonic()
        self._run_group(group)
        ended = time.monotonic()
        with self.keep:
            self.feeds += 1
            self.spent['admit'] += admitted - began - waited
            self.spent['wait'] += waited
            self.spent['run'] += ended - admitted
        self.cp_due.set()
        answer = self._answer(group, offset)
        answer.update(admit_seconds=round(admitted - began, 2), run_seconds=round(ended - admitted, 2), waited_seconds=round(waited, 2))
        return answer

    def _wait_for_space(self, wanted):
        bound, began = self._bound(), time.monotonic()
        with self.cond:
            while self.in_flight and self.in_flight + wanted > bound:
                self.cond.wait(0.5)
        return time.monotonic() - began

    def _events_size(self):
        try:
            return (self.runner.root / 'jobs' / self.job_id / 'events.jsonl').stat().st_size
        except OSError:
            return 0

    def _unique(self, wanted):
        count = self.name_count[wanted] = self.name_count.get(wanted, 0) + 1
        return wanted if count == 1 else f'{wanted}__{count}'

    def _admit(self, number, members, grouped, name):
        from dsh.dispatcher import parse_mission_card
        from .designer import _normalize_room
        from .dungeon_map import _compile_model_room, _compile_station_room, _validate_room_fields
        from .room_readiness import effective_inputs
        from .worker import gate_fingerprints, source_input_fingerprints, station_fingerprints
        designer, config = self.service.designer, self.config
        if grouped:
            members = self._in_order(members)
        base = len(self.entries)
        inside = {}
        if grouped:
            for at, member in enumerate(members):
                for path in member['spec']['outputs']:
                    if path in inside:
                        raise ValueError(f"{member['spec']['id']} and {members[inside[path]]['spec']['id']} both write {path}")
                    inside[path] = at
        ids = {member['spec']['id']: at for at, member in enumerate(members)} if grouped else {}
        new, plans, starters, writers, used, names = [], [], {}, {}, set(self.used), []
        counts = dict(self.name_count)
        try:
            for at, member in enumerate(members):
                spec, files = member['spec'], member['files']
                index = base + at + 1
                unique = self._unique(str(spec['id']))
                names.append(unique)
                room = {key: value for key, value in spec.items() if key not in _NOT_ROOM and value is not None}
                if grouped and spec.get('quest'):
                    room['quest'] = spec['quest']
                if not room.get('station_id'):
                    room.setdefault('model', config['default_model'])
                room.update(inputs=list(spec['inputs']), depends_on=[])
                room = _validate_room_fields(room, None)
                stripped = {**deepcopy(room), 'depends_on': []}
                made = {}
                if room.get('station_id'):
                    entry, _out = _compile_station_room(stripped, room['station_id'])
                    entry['inputs'] = list(effective_inputs(room))
                else:
                    entry, _out = _compile_model_room(stripped, {room['id']: index}, {}, starter_files=made)
                folder = 'out/c%04d/%s' % (number, re.sub(r'[^A-Za-z0-9_-]', '_', unique)[:60] or 'room')
                outputs = {local: folder + '/' + local.removeprefix('out/') for local in entry['outputs']}
                inputs, deps, doors = {}, [], []
                for dep in spec.get('depends_on') or []:  # a door the program declared without a file ("after")
                    source = str(dep).partition('.')[0]
                    if source in ids and ids[source] != at and base + ids[source] + 1 not in deps:
                        deps.append(base + ids[source] + 1)
                for local in entry['inputs']:
                    if local in made:
                        stored, text = local, made[local]
                        self._starter(stored, text, starters, writers, 'owner')
                    elif local in inside and inside[local] != at:
                        writer = inside[local]
                        stored = plans[writer]['outputs'][local] if writer < at else None
                        if stored is None:
                            raise ValueError(f"{spec['id']} reads {local} before the room that writes it")
                        if base + writer + 1 not in deps:
                            deps.append(base + writer + 1)
                        doors.append((names[writer], local, local))
                    elif local in files:
                        stored, source = self._handed(local, files[local], starters, writers, set(inputs.values()))
                        if source is not None:
                            if int(source[0].rpartition('_')[2]) not in deps:
                                deps.append(int(source[0].rpartition('_')[2]))
                            doors.append((self.names[source[0]], source[2], local))
                    elif local == 'in/task.txt':
                        stored = 'in/task.txt'
                        starters[stored] = (self.workspace / stored).read_text(encoding='utf-8')
                    else:
                        raise ValueError(f"the call did not hand in {local}, which {spec['id']} reads")
                    inputs[local] = stored
                entry.update(inputs=list(dict.fromkeys(inputs.values())), outputs=list(outputs.values()), depends_on=sorted(deps),
                             scope_io={'inputs': inputs, 'outputs': outputs})
                entry = _normalize_room(index, entry, config, designer.library, require_checks=True,
                                        phase_bridge=getattr(self.service, 'phases', None), starter_files=starters,
                                        result=self.entries + new, used=used)
                new.append(entry)
                plans.append({'spec': spec, 'name': unique, 'outputs': outputs, 'inputs': inputs, 'doors': doors,
                              'came_from': {str(k): str(v) for k, v in (member.get('came_from') or {}).items()}
                              if isinstance(member.get('came_from'), dict) else {}})
            self._write_starters(starters)
            self._quiet_for_new_helpers(new)
            _workspace, paths, _refs, _phase = designer._materialize(
                {'rooms': self.entries + new, 'starter_files': starters}, into=self.workspace, only=new)
            cards = [parse_mission_card(path) for path in paths]
            shared = designer._proof_shared(self.workspace)
            workers = self.runner._wave_workers()
            if workers > 1 and len(new) > 1:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    proofs = list(pool.map(lambda entry: designer._prove(self.workspace, entry, shared), new))
            else:
                proofs = [designer._prove(self.workspace, entry, shared) for entry in new]
            modes = {entry['id']: entry.get('mode', 'model') for entry in new}
            stations = {entry['id']: entry['station_id'] for entry in new if entry.get('mode', 'model') == 'station'}
            guards = gate_fingerprints(cards)
            station_marks = station_fingerprints(cards, modes, stations)
            expected = source_input_fingerprints(cards)
        except BaseException:
            self.name_count = counts
            self._forget(base + 1, base + len(members))
            raise
        group = {'call': number, 'name': name, 'cards': cards, 'expected': expected, 'rooms': [card.room_id for card in cards],
                 'grouped': grouped, 'plans': plans, 'proofs_reused': sum(1 for proof in proofs if proof.get('reused')),
                 'proofs_made': sum(1 for proof in proofs if not proof.get('reused'))}
        for card, entry, plan, proof in zip(cards, new, plans, proofs):
            self._register(card, entry, plan['name'], number, plan['spec'], guards, station_marks, group, proof)
            plan['room'] = card.room_id
        self.entries.extend(new)
        self.used = used
        self.groups.append(group)
        self._declare(cards, writers)
        self._identify(cards, group)
        with self.cond:
            self.in_flight += len(cards)
        self.runner.log(self.job_id, {'event': 'rooms_fed', 'call': number, 'name': name, 'grouped': grouped, 'rooms': group['rooms'],
                                      'names': [plan['name'] for plan in plans], 'gate_proofs_reused': group['proofs_reused'],
                                      'gate_proofs_made': group['proofs_made'],
                                      'reads': {plan['room']: plan['inputs'] for plan in plans},
                                      'starter_files': {path: _sha(text.encode('utf-8')) for path, text in starters.items()}})
        return group

    @staticmethod
    def _in_order(members):
        """Rooms that belong together, each after the rooms it reads from."""
        writer = {path: member['spec']['id'] for member in members for path in member['spec']['outputs']}
        by_id = {member['spec']['id']: member for member in members}
        if len(by_id) != len(members):
            raise ValueError('two rooms of the group have one id')
        waits = {}
        for member in members:
            spec = member['spec']
            reads = {writer[path] for path in spec['inputs'] if path in writer}
            reads |= {str(dep).partition('.')[0] for dep in spec.get('depends_on') or [] if str(dep).partition('.')[0] in by_id}
            waits[spec['id']] = reads - {spec['id']}
        done, ordered = set(), []
        while len(ordered) < len(members):
            ready = [member for member in members if member['spec']['id'] not in done and waits[member['spec']['id']] <= done]
            if not ready:
                raise ValueError('the rooms of the group read from each other in a circle')
            for member in ready:
                ordered.append(member)
            done.update(member['spec']['id'] for member in ready)
        return ordered

    def _starter(self, stored, text, starters, writers, writer):
        data = text.encode('utf-8')
        if len(data) > 16384:  # the engine's limit on one starter file, as for any level
            raise ValueError(f'a file the program made itself is larger than 16 KiB ({stored.rsplit("/", 1)[-1]}, {len(data)} bytes)')
        path = self.workspace / stored
        if path.is_file() and path.read_bytes() != data:
            raise ValueError('a starter file of this run would change: ' + stored)
        starters[stored] = text
        if stored not in self.cell_writer:
            writers[stored] = 'owner' if stored == 'in/task.txt' else writer  # the request is the owner's, whoever hands it on
        self.starter_by_sha.setdefault(_sha(data), stored)

    def _handed(self, local, text, starters, writers, taken):
        """Where a room reads a handed file from: an earlier room's verified output with these exact bytes (the
        one written under the same name first), else a starter cell holding them. Returns (stored path, the
        earlier output as (room, stored, local) or None)."""
        if not isinstance(text, str):
            raise ValueError(f'{local} must be handed as text')
        mark = _sha(text.encode('utf-8'))
        with self.keep:
            earlier = list(self.out_by_sha.get(mark) or [])
        earlier = [one for one in earlier if one[1] not in taken]
        if earlier:
            source = next((one for one in earlier if one[2] == local), earlier[0])
            return source[1], source
        stored = self.starter_by_sha.get(mark)
        if stored is None or stored in taken:
            name = re.sub(r'[^A-Za-z0-9_.-]', '_', local.rsplit('/', 1)[-1])[:80].lstrip('.') or 'file'
            stored = f'in/p/{mark[:16]}/{name}'
            if stored in taken:
                stored = f'in/p/{mark[:16]}/{len(taken)}/{name}'
        self._starter(stored, text, starters, writers, PROGRAM)
        return stored, None

    def _write_starters(self, starters):
        for stored, text in starters.items():
            path = self.workspace / stored
            if path.is_file():
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                handle.write(text.encode('utf-8'))
            Path(handle.name).replace(path)

    def _quiet_for_new_helpers(self, new):
        """A lock helper file that is new to the run's gate folder is part of every room's gate files. Rooms
        already running were fingerprinted without it, so they finish first."""
        from . import lock_library
        try:
            sha = lock_library.current_library()[1]
            wanted = {name for entry in new for name in lock_library._helper_files(sha, entry['checks'])}
            wanted.add('locks_' + sha[:16] + '.py')
        except Exception:  # noqa: BLE001 -- when it cannot be told, wait
            wanted = None
        guards = self.workspace / 'guards'
        if wanted is not None and all((guards / name).is_file() for name in wanted if self.config.get('shared_lock_library') is True
                                      or not name.startswith('locks_')):
            return
        with self.cond:
            while self.in_flight:
                self.cond.wait(0.5)

    def _forget(self, first, last):
        """Take away what a refused admission wrote for its room numbers, so the numbers can be given again."""
        wanted = {f'room_{index:02d}' for index in range(first, last + 1)}
        for folder in ('guards', 'sealed_eval', 'stations'):
            base = self.workspace / folder
            if base.is_dir():
                for path in base.iterdir():
                    match = _OWN.match(path.name) or re.fullmatch(r'(room_\d+)\.py', path.name)
                    if match and match.group(1) in wanted and path.is_file():
                        path.unlink()
        for room_id in wanted:
            (self.workspace / (room_id.upper() + '.md')).unlink(missing_ok=True)

    def _run_group(self, group):
        from dsh.dispatcher import plan_waves
        ids = set(group['rooms'])
        try:
            waves = plan_waves([dataclasses.replace(card, depends_on=tuple(dep for dep in card.depends_on if dep in ids)) for card in group['cards']])
            group['waves'] = [list(wave) for wave in waves]
            for wave in waves:
                list(self.pool.map(self._run_room, wave))
        finally:
            left = [rid for rid in group['rooms'] if rid not in self.results]
            if left:  # a fault before these rooms were reached: they are not left counted as running
                from dsh.dispatcher import RoomDispatchResult
                with self.keep:
                    for rid in left:
                        self.outcome[rid] = 'refused'
                        self.because[rid] = [rid]
                        self.results[rid] = RoomDispatchResult(room_id=rid, cleared=False, executor_ok=False, loot_ok=False, guard_ok=False,
                                                               detail='Executor failed: the room was not reached', latency_ms=0.0)
                with self.cond:
                    self.in_flight -= len(left)
                    self.cond.notify_all()

    def _tries(self, offset, rooms):
        tries, last = {rid: [] for rid in rooms}, {}
        try:
            with (self.runner.root / 'jobs' / self.job_id / 'events.jsonl').open('rb') as handle:
                handle.seek(offset)
                for line in handle:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    rid, kind = event.get('room_id'), event.get('event')
                    if rid not in tries:
                        continue
                    if kind == 'room_attempt_started':
                        tries[rid].append({'room': rid, 'by': event.get('implementation'), 'mode': event.get('mode')})
                    elif kind == 'escalation_retry' and tries[rid]:
                        tries[rid][-1]['handed_on_to'] = event.get('to_model')
                    elif kind == 'room_attempt_completed' and tries[rid]:
                        tries[rid][-1].update(cleared=bool(event.get('cleared')), said=str(event.get('detail') or '')[-600:])
                    elif kind == 'blocked':
                        last[rid] = str(event.get('reason') or '')[-600:]
                        if tries[rid] and 'cleared' not in tries[rid][-1]:
                            tries[rid][-1].update(cleared=False, said=last[rid])
        except OSError:
            pass
        return tries, last

    def _answer(self, group, offset):
        tries, last = self._tries(offset, group['rooms'])
        rooms, files, marks, wrote = [], {}, {}, {}
        for plan in group['plans']:
            rid = plan['room']
            state = self.outcome.get(rid, 'refused')
            row = {'id': plan['spec']['id'], 'name': plan['name'], 'room': rid, 'state': 'CLEARED' if state == 'cleared' else state.upper(),
                   'files': {}, 'sha256': {}, 'tries': tries.get(rid) or [],
                   'doors': [f'{writer}.{path}' if path == local else writer for writer, path, local in plan['doors']],
                   'reads': {local: self.fingerprints.get('input:' + rid + ':' + stored) for local, stored in plan['inputs'].items()}}
            if state == 'cleared':
                for local, stored in plan['outputs'].items():
                    data = (self.workspace / stored).read_bytes()
                    row['files'][local] = data.decode('utf-8', 'replace')
                    row['sha256'][local] = self.fingerprints.get(rid + ':' + stored) or _sha(data)
                if group['grouped']:
                    files.update(row['files'])
                    marks.update(row['sha256'])
                    wrote.update({local: plan['spec']['id'] for local in row['files']})
            else:
                detail = self.results[rid].detail if rid in self.results else ''
                row['said'] = (next((one.get('said') for one in reversed(row['tries']) if one.get('cleared') is False and one.get('said')), None)
                               or last.get(rid) or detail.removeprefix('Executor failed: '))[-600:]
            rooms.append(row)
        refused = [row for row in rooms if row['state'] == 'REFUSED']
        held = [row for row in rooms if row['state'] == 'HELD_BACK']
        answer = {'job_id': self.job_id, 'request_id': self.request_id, 'rooms': rooms, 'files': files, 'sha256': marks, 'wrote': wrote,
                  'gate_proofs_reused': group['proofs_reused'], 'gate_proofs_made': group['proofs_made']}
        if not refused and not held:
            answer.update(state='CLEARED', said='')
            if not group['grouped'] and len(rooms) == 1:
                answer.update(files=rooms[0]['files'], sha256=rooms[0]['sha256'], wrote={local: rooms[0]['id'] for local in rooms[0]['files']})
        else:
            first = (refused or held)[0]
            answer.update(state='ANDON', refused_rooms=[row['name'] for row in refused], held_back_rooms=[row['name'] for row in held],
                          said=f"{first['name']}: {first.get('said') or 'refused'}"[:700])
        flat = [one for row in rooms for one in row['tries']]
        answer['tries'] = flat if len(flat) <= 40 else [one for one in flat if one.get('cleared') is False][:40]
        return answer

    # ---- the queue's checkpoint: after every call, without the program waiting for it ------------------------
    def _summary(self, final=False):
        from dataclasses import asdict
        with self.keep:
            results = [self.results[rid] for rid in self.order if rid in self.results]
            fingerprints = dict(self.fingerprints)
            waves = [wave for group in self.groups for wave in group.get('waves') or [group['rooms']]]
        cleared = len(results) == len(self.order) and all(result.cleared for result in results)
        return {'all_cleared': bool(cleared and final), 'waves': waves, 'results': [asdict(result) for result in results],
                'total_latency_ms': (time.time() - self.began) * 1000.0, 'paused_at_checkpoint': False, 'fingerprints': fingerprints,
                'open_run': {'run_id': self.run_id, 'program': self.record.get('name'), 'state': 'closed' if final else 'open',
                             'calls': self.feeds, 'rooms': len(self.order)}}, results

    def _checkpoints(self):
        while True:
            self.cp_due.wait()
            if self.cp_stop:
                return
            self.cp_due.clear()
            try:
                summary, _results = self._summary()
                if self.runner.store.save_checkpoint(self.job_id, summary):
                    self.pause_asked = True
            except Exception as error:  # noqa: BLE001 -- the next checkpoint, or the end of the run, carries the results
                self.runner.log(self.job_id, {'event': 'open_run_error', 'where': 'checkpoint', 'error': f'{type(error).__name__}: {error}'[:300]})

    # ---- the end --------------------------------------------------------------------------------------------
    def close(self, why=''):
        """The program has ended: take no more rooms, let the runner drain and close the run, and say how it ended."""
        with self.admit:
            if self.state == 'OPEN':
                self.state, self.why = 'CLOSING', why or 'the program has ended'
        self.closing.set()
        self.finished.wait(600)
        return dict(self.closed)

    def _finish(self):
        from . import unobstructed
        runner, job_id = self.runner, self.job_id
        with self.cond:
            while self.in_flight > 0:
                self.cond.wait(0.5)
        if self.pool is not None:
            self.pool.shutdown(wait=True)
        self.cp_stop = True
        self.cp_due.set()
        if self.cp_thread is not None:
            self.cp_thread.join(30)
        cards = [self.cards[rid] for rid in self.order]
        summary, results = self._summary(final=True)
        try:
            whole = runner.fingerprints(cards, results)
            if whole != summary['fingerprints']:
                changed = sorted(key for key in set(whole) | set(summary['fingerprints']) if whole.get(key) != summary['fingerprints'].get(key))
                runner.log(job_id, {'event': 'open_run_error', 'where': 'fingerprints at the close', 'changed': changed[:20]})
                summary['open_run']['fingerprints_changed_since_recorded'] = changed[:50]
            summary['fingerprints'] = whole
        except (OSError, ValueError) as error:
            runner.log(job_id, {'event': 'open_run_error', 'where': 'fingerprints at the close', 'error': str(error)[:300]})
        store = self._close_store()
        job_dir = runner.root / 'jobs' / job_id
        by_result = {result.room_id: result for result in results}
        refused, held, finished = [], {}, []
        for card in cards:
            result, outcome = by_result.get(card.room_id), self.outcome.get(card.room_id)
            if result is not None and result.cleared:
                finished.append(card.room_id)
            elif outcome == 'held_back':
                held[card.room_id] = {'reads_from': self.waits.get(card.room_id, []), 'refused_rooms': self.because.get(card.room_id, [])}
            elif result is not None:
                said = unobstructed.refusal(runner, job_id, card, result.detail)
                said['name'], said['call'] = self.names[card.room_id], self.call_of[card.room_id]
                refused.append(said)
        for entry in refused:
            entry['held_back_because_of_it'] = sorted(room for room, info in held.items() if entry['room_id'] in info['refused_rooms'])
        stopped = self.why if self.why and self.why != 'the program has ended' else ''
        block = None
        if refused or held or stopped or self.state == 'REFUSED':
            parts = [f'{len(refused)} room{"s" if len(refused) != 1 else ""} refused', f'{len(held)} held back',
                     f'{len(finished)} of {len(cards)} finished']
            named = '; '.join(f'{entry["room_id"]} ({entry["name"]}) refused by {entry["lock"]}' for entry in refused[:6])
            block = {'schema': 'unobstructed-run-v1', 'cleared': False, 'carried_on': True, 'purpose': 'test', 'open_run': True,
                     'statement': 'NOT CLEARED. ' + ', '.join(parts) + '. ' + named + ('.' if named else '') + (' Stopped: ' + stopped + '.' if stopped else ''),
                     'refused': refused, 'held_back': held, 'not_reached': [], 'finished': finished, 'taken_over': []}
            (job_dir / unobstructed.NOT_CLEARED).write_text(json.dumps(block, indent=1))
            runner.log(job_id, {'event': 'run_not_cleared', 'statement': block['statement'], 'refused': [entry['room_id'] for entry in refused],
                                'locks': {entry['room_id']: entry['lock'] for entry in refused}, 'held_back': sorted(held), 'not_reached': [],
                                'finished': len(finished)})
            summary['unobstructed'] = block
            summary['all_cleared'] = False
        try:
            self._ledger(job_dir, summary, refused, held)
        except Exception as error:  # noqa: BLE001 -- the ledger is a record; the run's verdict stands without it
            runner.log(job_id, {'event': 'open_run_error', 'where': 'ledger', 'error': f'{type(error).__name__}: {error}'[:300]})
        with self.keep:
            spent = {key: round(value, 2) for key, value in self.spent.items()}
        self.closed = {'job_id': job_id, 'request_id': self.request_id, 'rooms': len(cards), 'cleared': len(finished), 'refused': len(refused),
                       'held_back': len(held), 'calls': self.feeds, 'all_cleared': bool(summary['all_cleared']),
                       'seconds_open': round(time.time() - self.began, 1), 'seconds': spent, 'level_store': store,
                       'gate_proofs_reused': sum(group.get('proofs_reused', 0) for group in self.groups),
                       'gate_proofs_made': sum(group.get('proofs_made', 0) for group in self.groups), 'stopped': stopped or None}
        summary['open_run'].update({key: self.closed[key] for key in ('cleared', 'refused', 'held_back', 'seconds', 'gate_proofs_reused', 'gate_proofs_made')})
        runner.log(job_id, {'event': 'open_run_closed', 'run_id': self.run_id, **{key: value for key, value in self.closed.items() if key != 'level_store'}})
        return Report(summary, results, summary['fingerprints'])

    def _ledger(self, job_dir, summary, refused, held):
        from . import unobstructed
        refused_ids, rooms = {entry['room_id'] for entry in refused}, {}
        for rid in self.order:
            card = self.cards[rid]
            row = {'name': self.names[rid], 'call': self.call_of[rid], 'identity': self.identity.get(rid) or {}, 'needs': self.needs[rid],
                   'mode': self.modes[rid]}
            if rid not in self.identity:
                self._identify([card], self.source[rid])
                row['identity'] = self.identity.get(rid) or {}
            if self.outcome.get(rid) == 'cleared':
                row['outputs'] = {rel: summary['fingerprints'].get(rid + ':' + rel) for rel in card.declared_loot}
                attempt = unobstructed._last_attempt(self.runner.root, self.job_id, rid, 'verified')
                if attempt is not None:
                    row.update(state='cleared', kept_in=str((attempt / 'verified').relative_to(self.runner.root)), first_cleared_in=self.job_id)
                else:
                    row['state'] = 'cleared_no_kept_copy'
            else:
                row['state'] = 'refused' if rid in refused_ids else 'held_back' if rid in held else 'not_run'
            rooms[rid] = row
        ledger = {'schema': 'rooms-ledger-v1', 'job_id': self.job_id, 'purpose': 'test', 'written': time.time(), 'open_run': self.run_id,
                  'all_cleared': bool(summary['all_cleared']), 'continue_from': None, 'rooms': rooms}
        (job_dir / unobstructed.LEDGER).write_text(json.dumps(ledger, indent=1))

    # ---- the map of what ran --------------------------------------------------------------------------------
    def map_rooms(self):
        """Every room this run was fed, in order, as the map draws it: its declared fields, the doors (which
        room's verified output it read, from the run's own record of who read what), its call, how it ended."""
        rooms, first = [], {}
        for group in self.groups[1:]:
            first.setdefault(group['call'], group['plans'][0]['name'])
        for group in self.groups[1:]:
            for plan in group['plans']:
                rid = plan['room']
                state = self.outcome.get(rid, 'refused')
                doors = {f'{writer}.{path}' if path == local else writer for writer, path, local in plan['doors']}
                for source in plan['came_from'].values():  # a typed value an earlier call handed back to the program
                    earlier = source.partition(':')[0]
                    name = first.get(int(earlier)) if earlier.isdigit() else None
                    if name and name != plan['name'] and not any(door == name or door.startswith(name + '.') for door in doors):
                        doors.add(name)
                doors = sorted(doors)
                rooms.append({**{key: value for key, value in plan['spec'].items() if key not in ('_after',) and value is not None},
                              'id': plan['name'], 'depends_on': doors, 'call': group['call'], 'room': rid,
                              'state': 'CLEARED' if state == 'cleared' else state.upper(), 'job_id': self.job_id})
        return rooms


# ---------------------------------------------------------------------------------------------------------
# opening a run (asked by program_runs at a program's first call)

def open_for(service, record):
    """Admit the program once and wait until its run is open. Returns the Run."""
    from .program_runs import _STEP_LOCK, _save_closed
    run = Run(service, record)
    identity = json.dumps({'schema': 'program-identity-v1', 'run_id': record['run_id'], 'name': record.get('name'),
                           'program_sha256': record.get('program_sha256'), 'program_bytes': record.get('program_bytes'),
                           'library_sha256': record.get('library_sha256'), 'starter_files': record.get('starter_files') or {}},
                          indent=1, sort_keys=True, ensure_ascii=False) + '\n'
    board = {'dungeon_id': record['run_id'] + '_open', 'label': f"{record.get('name')}: the open run of this program",
             'what_for': 'The one admission of a Python program. Its rooms are fed into the run this level opens.',
             'rooms': [{'id': 'program', 'label': 'The program as admitted (script)', 'station_id': 'artifact-copy',
                        'inputs': ['in/program.json'], 'outputs': ['out/program.json'], 'depends_on': [],
                        'checks': [{'path': 'out/program.json', 'kind': 'bytes_equal_input', 'expected': {'input': 'in/program.json'}}]}]}
    began = time.monotonic()
    with _STEP_LOCK:
        saved = _save_closed(service, board)
        with service.dungeon_map.viewing(saved['dungeon_id']):
            level = service.dungeon_map.load()
            prepared = service.requests.prepare(
                record['request'], mode='test',
                attachments=[{'name': 'program.json', 'base64': base64.b64encode(identity.encode('utf-8')).decode('ascii')}],
                attachment_bindings={'program.json': 'in/program.json'}, board_id=level['dungeon_id'], board_revision_id=level.get('revision_id'))
            if prepared.get('state') != 'PREPARED':
                raise ValueError('the program was not admitted: ' + ('; '.join(str(b)[:300] for b in (prepared.get('blockers') or [])[:4])
                                                                       or 'missing: ' + ', '.join(prepared.get('missing_inputs') or [])))
            run.request_id = prepared['request_id']
            with _LOCK:
                _EXPECTED[run.request_id] = run
            try:
                started = service.requests.run(prepared['request_id'])
            except BaseException:
                with _LOCK:
                    _EXPECTED.pop(run.request_id, None)
                raise
    if not started.get('job_id'):
        with _LOCK:
            _EXPECTED.pop(run.request_id, None)
        raise ValueError('the program was not admitted: ' + '; '.join(str(b)[:300] for b in (started.get('blockers') or [])[:4]))
    run.admit_seconds = round(time.monotonic() - began, 2)
    if not run.opened.wait(900):
        with _LOCK:
            _EXPECTED.pop(run.request_id, None)
        raise ValueError('no lane of the engine took the open run within 15 minutes')
    if run.state != 'OPEN':
        raise ValueError('the run did not open: ' + (run.why or 'the opening room was refused'))
    run.open_seconds = round(time.monotonic() - began, 2)
    return run
