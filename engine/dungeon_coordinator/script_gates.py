"""Script gates: which script rooms pay for a sealed gate on every run (setting `script_gates`).

Owner, 2026-11-29: "Do scripts need gated rooms?" and, shown that no gate had ever caught a script getting its
own job wrong, "Yes try it". This is an experiment beside the existing path, not a replacement for it.

Setting `script_gates` in config.json:

"every" (the default, and any other value): nothing here runs. Every room is gated in a sealed room as before.

"proofs": in a NORMAL-USE run, a PLAIN script room's locks are run by the engine's lock helper instead of in a
second sealed room. No lock is dropped. The helper may only OPEN: when it does not answer "open" (the locks
refuse, it is slow, it breaks), the room's real sealed gate runs exactly as before and gives the verdict.
Rooms that check someone else's work, rooms whose lock proves the output against a source, every room with
extra locks, and every model room are untouched. In a TEST run every gate runs as before: a test run is the
trial that qualifies a script version for normal use, and that qualification reads the real gate's receipt.

"chained": as "proofs", and plain script rooms that are ready together, or that follow one another, have their
scripts run one after another in ONE sealed room. Each room is still its own step with its own record: the
engine walks the rooms exactly as before, and when a room's turn comes it is handed what its script wrote in
the shared room, but only if the files the room is handed now are byte for byte the files its script was
handed there. Anything else (a script that failed, an input that changed) and the room runs alone as before.

A room is PLAIN when all of these hold (see `classify`):
  - it is a script room with exactly the standard gate command (and at most the standard JSON syntax check);
  - it has no extra locks;
  - every lock is in SHAPE_ONLY: it reads the room's own output and nothing else, and says something about its
    shape, not about whether somebody's work is right;
  - its lock library and syntax checker are versions this engine holds itself (the current file, or a version
    kept under <runtime>/lock-library), so the helper never runs code taken from a workspace;
  - it is not marked for an outside AI (those readers ask for the producer's real gate receipt).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent

# ---- which locks are about shape only ------------------------------------------------------------------------
# Read from declarative_gates._eval_check, one kind at a time. Each of these is a function of the output file's
# text and the lock's own settings, and of nothing else.
SHAPE_ONLY = {
    'regex_match': 'the output text matches a pattern written into the lock',
    'non_empty': 'the output holds at least N bytes of text',
    'contains_all': 'the output text holds every listed marker',
    'not_contains': 'the output text holds none of the listed markers',
    'json_required_keys': 'the output is a JSON object with the listed fields',
    'json_forbidden_keys': 'the output is a JSON object without the listed fields',
    'json_type_map': 'the listed fields of the output have the listed JSON types',
    'json_array_item_keys': 'a list in the output has items with the listed fields',
    'csv_table': 'the output is a table with a header and enough rows',
}
# A lock that compares the output with a value written into the lock. This is how a checking script's verdict
# ("ok": true) reaches the gate, so the gate is the thing that stops the run.
VERDICT = frozenset({'json_subset', 'json_equals', 'text_equals', 'numeric_equals', 'json_one_of'})
# A lock that reads an input (the library's _INPUT_EVALUATORS, as of 2026-11-29). The engine's current list is
# added to this one when a plan is made, so a lock added later is never taken for a shape lock.
READS_INPUT = frozenset({
    'csv_cells_in_input', 'text_has_lines_of_input', 'json_line_ids_in_input', 'archify_html_matches_spec',
    'bytes_equal_input', 'json_values_in_input', 'json_counted_array_matches_input', 'json_reconcile_records',
    'json_custody_reconcile', 'json_pieces_match_store'})

HELPER_SECONDS = 5.0
CHAIN_MAX_STEPS = 32
CHAIN_STEP_SECONDS = 60
CHAIN_BUDGET_SECONDS = 100
CHAIN_MAX_OUTPUT_BYTES = 4 * 1024 * 1024


def setting(config):
    value = (config or {}).get('script_gates', 'every')
    return value if value in ('proofs', 'chained') else 'every'


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


# ---- the lock library versions this engine holds itself -----------------------------------------------------
_HELD = {}
_HELD_LOCK = threading.Lock()


def held_file(path, sha):
    """`path` if that file's bytes have this fingerprint, else None. Read once per (path, size, mtime)."""
    path = Path(path)
    try:
        stat = path.stat()
    except OSError:
        return None
    if path.is_symlink() or not path.is_file():
        return None
    stamp = (str(path), stat.st_mtime_ns, stat.st_size, stat.st_ino)
    with _HELD_LOCK:
        if stamp not in _HELD:
            if len(_HELD) > 256:
                _HELD.clear()
            _HELD[stamp] = _sha(path.read_bytes())
        return str(path) if _HELD[stamp] == sha else None


def held_library(runtime_root, sha):
    """Where the engine itself holds lock library version `sha`: its current file, or a kept version."""
    if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{64}', sha):
        return None
    return (held_file(PACKAGE / 'declarative_gates.py', sha)
            or held_file(Path(runtime_root) / 'lock-library' / (sha + '.py'), sha))


def _input_kinds():
    try:
        from . import declarative_gates
        return READS_INPUT | frozenset(declarative_gates._INPUT_EVALUATORS)
    except Exception:  # noqa: BLE001 - the fixed list still applies
        return READS_INPUT


# ---- the rule -----------------------------------------------------------------------------------------------
def classify(room_id, mode, files, pinned, guard_commands, runtime_root, input_kinds=None):
    """What kind of room this is and where its gate runs.

    files: {name: bytes} of the room's own gate files, already checked against their admitted fingerprints.
    pinned: {name: sha256} of every gate file admitted for the room (its own and the shared helpers).
    Returns {'kind': 'model' | 'plain' | 'check' | 'proof', 'gate': 'sealed' | 'engine', 'why': ..., 'locks': [...]}
    and, when gate is 'engine', 'steps': what the helper is asked to run."""
    if mode != 'station':
        return {'kind': 'model', 'gate': 'sealed', 'why': 'a model room keeps its gate on every run', 'locks': []}
    input_kinds = input_kinds or _input_kinds()
    spec_name = 'sealed_eval/' + room_id + '.json'
    extra_name = 'sealed_eval/' + room_id + '.constraints.json'
    try:
        checks = json.loads(files[spec_name])
        rules = json.loads(files[extra_name])['constraints'] if extra_name in files else []
        main = [check['kind'] for check in checks]
        extra = [rule['check']['kind'] for rule in rules]
        if not main or not all(isinstance(kind, str) for kind in main + extra):
            raise ValueError('no locks')
    except (KeyError, ValueError, TypeError):
        return {'kind': 'proof', 'gate': 'sealed', 'why': 'its gate spec could not be read; the gate is kept', 'locks': []}
    locks = main + ['extra:' + kind for kind in extra]

    def kept(kind, why):
        return {'kind': kind, 'gate': 'sealed', 'why': why, 'locks': locks}

    reads = sorted({kind for kind in main + extra if kind in input_kinds})
    if reads:
        return kept('proof', 'its lock reads an input (' + ', '.join(reads) + '): the gate proves the output against a source')
    verdicts = sorted({kind for kind in main + extra if kind in VERDICT})
    if verdicts:
        return kept('check', 'its lock compares the output with a set value (' + ', '.join(verdicts) + '): the gate relays a verdict')
    if extra_name in files or extra_name in pinned:
        return kept('proof', 'it has extra locks; a room with extra locks keeps its gate')
    other = sorted({kind for kind in main if kind not in SHAPE_ONLY})
    if other:
        return kept('proof', 'its lock says something about the content (' + ', '.join(other) + '); only shape locks are plain')
    # A plain room. Can the engine's helper run exactly this gate from files the engine holds itself?
    guard_name = 'guards/' + room_id + '.py'
    pre_guard, pre_spec = 'guards/' + room_id + '-preflight.py', 'sealed_eval/' + room_id + '-preflight.json'
    accept = 'python3 -I ' + guard_name + ' ' + spec_name
    syntax = 'python3 -I ' + pre_guard + ' ' + pre_spec
    steps = []
    if tuple(guard_commands) == (syntax, accept):
        checker = held_file(PACKAGE / 'code_preflight.py', pinned.get(pre_guard) or '')
        try:
            entries = json.loads(files[pre_spec])['outputs']
            simple = all(entry.get('language') == 'json' and entry.get('lint_profile') == 'auto'
                         and not entry.get('language_version') and not entry.get('checker_version') for entry in entries)
        except (KeyError, ValueError, TypeError, AttributeError):
            simple = False
        if checker is None or not simple:
            return kept('plain', 'plain, but its syntax check is not the JSON check of this engine version; the gate is kept')
        steps.append({'what': 'preflight', 'file': pre_spec, 'code': checker, 'sha256': pinned[pre_guard]})
    elif tuple(guard_commands) != (accept,):
        return kept('plain', 'plain, but its gate command is not the standard one; the gate is kept')
    if ('sealed_eval/' + room_id + '-data-policy.json') in pinned:
        return kept('plain', 'plain, but marked for an outside AI, which asks for a real gate receipt; the gate is kept')
    guard = files.get(guard_name)
    if guard is None:
        return kept('plain', 'plain, but its gate file is missing; the gate is kept')
    library_sha = _sha(guard)
    if len(guard) <= 4096:  # a stub: bound to one library version, which must be the file admitted beside it
        try:
            from . import lock_library
            found = lock_library._STUB_SHA.search(guard.decode('utf-8', 'replace'))
        except ImportError:
            found = None
        if found is None or guard.decode('utf-8', 'replace') != lock_library.stub_text(found.group(1)):
            return kept('plain', 'plain, but its gate file is neither the standard stub nor a whole lock library; the gate is kept')
        library_sha = found.group(1)
        if pinned.get('guards/locks_' + library_sha[:16] + '.py') != library_sha:
            return kept('plain', 'plain, but the lock library beside its stub is not the one the stub names; the gate is kept')
    library = held_library(runtime_root, library_sha)
    if library is None:
        return kept('plain', 'plain, but its lock library version ' + library_sha[:16] + ' is not one this engine holds; the gate is kept')
    steps.append({'what': 'locks', 'file': spec_name, 'code': library, 'sha256': library_sha})
    return {'kind': 'plain', 'gate': 'engine', 'locks': locks, 'steps': steps, 'lock_library': library_sha,
            'why': 'plain script: shape locks only (' + ', '.join(sorted(set(main))) + '), run by the engine\'s lock helper'}


def room_gate_files(card, expected_guards):
    """(files, pinned) of one room for `classify`: its own gate files as admitted. A file that is no longer the
    admitted one is left out, which keeps the room's gate."""
    from .worker import checked_path
    workspace = Path(card.workspace_root).resolve()
    prefix = card.room_id + ':'
    pinned = {key[len(prefix):]: value for key, value in (expected_guards or {}).items() if key.startswith(prefix)}
    files = {}
    for name in (f'sealed_eval/{card.room_id}.json', f'sealed_eval/{card.room_id}.constraints.json',
                 f'sealed_eval/{card.room_id}-preflight.json', f'guards/{card.room_id}.py'):
        if name in pinned:
            try:
                raw = checked_path(workspace, name).read_bytes()
            except (OSError, ValueError):
                continue
            if _sha(raw) == pinned[name]:
                files[name] = raw
    return files, pinned


def plan_rooms(cards, modes, expected_guards, runtime_root):
    """The rule applied to every room of a level: {room_id: classify(...)}."""
    input_kinds = _input_kinds()
    plan = {}
    for card in cards:
        mode = (modes or {}).get(card.room_id, 'model')
        if mode != 'station':
            plan[card.room_id] = classify(card.room_id, mode, {}, {}, (), runtime_root, input_kinds)
            continue
        files, pinned = room_gate_files(card, expected_guards)
        plan[card.room_id] = classify(card.room_id, mode, files, pinned, card.guard_commands, runtime_root, input_kinds)
    return plan


def counts(plan):
    result = {'model': 0, 'plain': 0, 'plain_gate_kept': 0, 'check': 0, 'proof': 0}
    for room in plan.values():
        if room['kind'] == 'plain' and room['gate'] != 'engine':
            result['plain_gate_kept'] += 1
        else:
            result[room['kind']] += 1
    return result


# ---- the lock helper: the engine's own lock library in a process that can be stopped -------------------------
class LockHelpers:
    """A few standing helper processes. Each runs `script_gate_helper.py`: it loads a lock library version the
    engine holds, checks its fingerprint, and runs a room's locks on the room's gate folder. A helper that does
    not answer in time is killed. The locks are run outside the engine's own process on purpose: a pattern lock
    can take very long on an unlucky text, and inside the engine that would hold up every room."""

    def __init__(self):
        self.idle = queue.SimpleQueue()
        self.lock = threading.Lock()
        self.alive = set()
        self.closed = False
        import atexit
        atexit.register(self.close)

    def _start(self):
        helper = subprocess.Popen([sys.executable, '-I', str(PACKAGE / 'script_gate_helper.py')], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd='/', env={}, bufsize=0, close_fds=True)
        with self.lock:
            self.alive.add(helper)
        return helper

    def _stop(self, helper):
        with self.lock:
            self.alive.discard(helper)
        try:
            helper.kill()
            helper.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        for stream in (helper.stdin, helper.stdout):
            try:
                stream.close()
            except OSError:
                pass

    def _ask(self, helper, line, seconds):
        import select
        helper.stdin.write(line)
        deadline, got = time.monotonic() + seconds, b''
        while not got.endswith(b'\n'):
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([helper.stdout], [], [], left)[0]:
                raise TimeoutError('no answer in %.0f s' % seconds)
            chunk = os.read(helper.stdout.fileno(), 65536)
            if not chunk:
                raise OSError('the helper stopped')
            got += chunk
            if len(got) > 1 << 20:
                raise ValueError('answer too long')
        return json.loads(got)

    def ask(self, request, seconds=HELPER_SECONDS):
        """{'open': True} or {'open': False, 'why': ...}. Never raises."""
        if self.closed:
            return {'open': False, 'why': 'the lock helper is closed'}
        line = (json.dumps(request) + '\n').encode()
        for fresh in (False, True):
            helper = None
            try:
                if not fresh:
                    try:
                        helper = self.idle.get_nowait()
                    except queue.Empty:
                        fresh = True
                if fresh:
                    helper = self._start()
                answer = self._ask(helper, line, seconds)
                if not isinstance(answer, dict) or type(answer.get('open')) is not bool:
                    raise ValueError('not an answer')
                self.idle.put(helper)
                return answer
            except (OSError, ValueError, TimeoutError) as error:
                if helper is not None:
                    self._stop(helper)
                if fresh or isinstance(error, TimeoutError):
                    return {'open': False, 'why': 'lock helper: ' + (type(error).__name__ + ': ' + str(error))[:300]}
        return {'open': False, 'why': 'lock helper unavailable'}

    def close(self):
        self.closed = True
        with self.lock:
            helpers = list(self.alive)
        for helper in helpers:
            self._stop(helper)


_HELPERS = None
_HELPERS_LOCK = threading.Lock()


def helpers():
    global _HELPERS
    with _HELPERS_LOCK:
        if _HELPERS is None or _HELPERS.closed:
            _HELPERS = LockHelpers()
        return _HELPERS


# ---- one running job ----------------------------------------------------------------------------------------
def _states(runner):
    return runner.__dict__.setdefault('_script_gates', {})


def _fault(runner, job_id, where, error, room_id=None):
    try:
        runner.log(job_id, {'room_id': room_id, 'event': 'script_gates_error', 'where': where,
                            'error': (type(error).__name__ + ': ' + str(error))[:500]})
    except Exception:  # noqa: BLE001
        pass


def begin(runner, job, cards, modes, stations, expected_stations):
    """Before rooms start: apply the rule to every room, write it into the job, and (chained) plan the chains.
    A fault here is recorded and the job runs with every gate, as if the setting were "every"."""
    job_id = job.job_id
    states = _states(runner)
    states.pop(job_id, None)
    mode = setting(runner.config)
    if mode == 'every':
        return None
    try:
        metadata = job.payload['metadata']
        expected_guards = metadata.get('gate_fingerprints') or {}
        plan = plan_rooms(cards, modes, expected_guards, runner.root)
        purpose = metadata.get('execution_purpose')
        qualified = ((metadata.get('qualification_binding') or {}).get('card_runtime_identities') or {}) if purpose == 'use' else {}
        for room_id, room in plan.items():
            if room['gate'] != 'engine':
                continue
            if purpose != 'use':
                room.update(gate='sealed', why='plain, but this is a test run: a test run is the trial of the script version, so its gate runs')
            elif not isinstance(qualified.get(room_id), dict) or not qualified[room_id]:
                room.update(gate='sealed', why='plain, but this run does not bind the room to a qualified script version; the gate is kept')
            else:
                room['runtime'] = qualified[room_id]
        state = {'mode': mode, 'rooms': plan, 'chain_of': {}, 'memo': {}, 'lock': threading.Lock(), 'purpose': purpose,
                 'cards': {card.room_id: card for card in cards}, 'stations': dict(stations or {}),
                 'expected_stations': expected_stations or {}, 'expected_guards': expected_guards}
        chains = []
        if mode == 'chained':
            done = {r['room_id'] for r in ((job.result_summary or {}).get('results') or []) if r.get('cleared')}
            chains = plan_chains(cards, plan, done)
            for index, members in enumerate(chains):
                chain = {'id': index + 1, 'rooms': members, 'ran': False, 'lock': threading.Lock()}
                for room_id in members:
                    state['chain_of'][room_id] = chain
        if len(states) > 64:
            states.clear()
        states[job_id] = state
        record = {'event': 'script_gates_plan', 'mode': mode, 'purpose': purpose, 'counts': counts(plan),
                  'not_sealed_gated': sorted(r for r, room in plan.items() if room['gate'] == 'engine'),
                  'chains': chains,
                  'rooms': {room_id: {key: room[key] for key in ('kind', 'gate', 'why', 'locks')} for room_id, room in sorted(plan.items())}}
        folder = Path(runner.root) / 'jobs' / job_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'script-gates.json').write_text(json.dumps(record, indent=1))
        runner.log(job_id, record)
        return state
    except Exception as error:  # noqa: BLE001 - this experiment never stops a job
        states.pop(job_id, None)
        _fault(runner, job_id, 'begin', error)
        return None


class Unsealed(subprocess.CompletedProcess):
    """The lock helper's "open", shaped like a finished gate step so the engine's own next lines handle it."""


def check(runner, job_id, card, gate, gate_cmd, runtime_before):
    """Called where the sealed gate step would start. Returns an `Unsealed` result when this is a plain room and
    the lock helper opened; None in every other case, and the sealed gate then runs as before."""
    state = _states(runner).get(job_id)
    room = state and state['rooms'].get(card.room_id)
    if not room or room['gate'] != 'engine':
        return None
    try:
        if not room.get('runtime') or runtime_before != room['runtime']:
            runner.log(job_id, {'room_id': card.room_id, 'event': 'script_gate_sealed',
                                'why': 'the executor seen now is not the qualified version; the sealed gate runs'})
            return None
        started = time.perf_counter()
        answer = helpers().ask({'work': str(Path(gate) / 'work'), 'steps': room['steps']})
        spent = round((time.perf_counter() - started) * 1000, 2)
        if answer.get('open') is not True:
            runner.log(job_id, {'room_id': card.room_id, 'event': 'script_gate_sealed', 'check_ms': spent,
                                'why': 'the lock helper did not open (' + str(answer.get('why'))[:600] + '); the sealed gate runs and gives the verdict'})
            return None
        done = Unsealed(gate_cmd, 0, 'PASS independent declarative checks (engine lock helper; no sealed gate step on this run)\n', '')
        done.receipt = {
            'event': 'script_gate_checked', 'stage': 'acceptance, not sealed', 'sealed': False,
            'checked_by': 'engine lock helper', 'check_ms': spent, 'lock_library': room.get('lock_library'),
            'locks': room['locks'],
            'note': 'not gated in a sealed room on this run: plain script (' + room['why'] + '); the same locks, same '
                    'library version, were run by the engine\'s lock helper on these files and opened; the gate itself '
                    'was proven by its self-test at admission and this script version by its qualified test run',
        }
        return done
    except Exception as error:  # noqa: BLE001 - any fault here means the sealed gate runs
        _fault(runner, job_id, 'check', error, card.room_id)
        return None


# ---- chains --------------------------------------------------------------------------------------------------
def plan_chains(cards, plan, done=()):
    """Chains of plain script rooms: [[room_id, ...], ...], each in running order.

    A chain starts at the plain rooms of one wave and takes in every later plain room whose needs are all met by
    rooms finished before that wave or by rooms already in the chain. Needs are the card's `depends_on` and the
    rooms that produce its input files. A room alone is not a chain."""
    from dsh.dispatcher import plan_waves
    by_id = {card.room_id: card for card in cards}
    waves = plan_waves(cards)
    wave_of = {room_id: index for index, wave in enumerate(waves) for room_id in wave}
    for room_id in done:
        wave_of[room_id] = -1
    producer = {}
    for card in cards:
        for rel in card.declared_loot:
            producer[(str(Path(card.workspace_root).resolve()), rel)] = card.room_id
    needs = {}
    for card in cards:
        root = str(Path(card.workspace_root).resolve())
        made_by = {producer[(root, rel)] for rel in card.starter_gear if (root, rel) in producer}
        needs[card.room_id] = (set(card.depends_on) | made_by) - {card.room_id}

    def plain(room_id):
        return plan[room_id]['gate'] == 'engine' and room_id not in done and room_id not in taken

    chains, taken = [], set()
    for index, wave in enumerate(waves):
        members = [room_id for room_id in wave if plain(room_id)]
        if not members:
            continue
        inside = set(members)
        for later in waves[index + 1:]:
            for room_id in later:
                if plain(room_id) and all(need in inside or wave_of[need] < index for need in needs[room_id]):
                    members.append(room_id)
                    inside.add(room_id)
        if len(members) >= 2:
            chains.append(members)
            taken |= inside
    assert all(room_id in by_id for chain in chains for room_id in chain)
    return chains


# The program that runs inside the one sealed room. It takes every step from standard input and holds it in its
# own memory, which it first closes to other processes (PR_SET_DUMPABLE 0). For each step it empties the room's
# folders, puts in only that step's declared input files, runs the script, takes the files it wrote, and empties
# the folders again. A step is not run when a step it reads from did not finish cleanly.
DRIVER = r'''
import base64, ctypes, json, os, shutil, signal, subprocess, sys, time
if ctypes.CDLL(None).prctl(4, 0) != 0:
    sys.exit('chain: cannot close this process to others')
job = json.loads(sys.stdin.buffer.read())
ROOM = ('/room/in', '/room/out', '/room/work')
SPARE = ('/tmp', '/var/tmp', '/dev/shm')
def empty(folders):
    for folder in folders:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            path = os.path.join(folder, name)
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    for base, dirs, _files in os.walk(path):
                        for d in dirs:
                            try: os.chmod(os.path.join(base, d), 0o700)
                            except OSError: pass
                    os.chmod(path, 0o700)
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    os.unlink(path)
            except OSError:
                pass
def left(folders):
    return [os.path.join(f, n) for f in folders for n in (os.listdir(f) if os.path.isdir(f) else [])]
began, results, wrote, stuck = time.monotonic(), [], {}, False
for index, step in enumerate(job['steps']):
    result = {'room': step['room'], 'ran': False}
    results.append(result)
    if stuck or time.monotonic() - began > job['budget']:
        result['why'] = 'the room could not be emptied' if stuck else 'no time left in this room'
        continue
    files = {name: base64.b64decode(data) for name, data in step['files'].items()}
    total = sum(len(data) for name, data in files.items() if not name.startswith('station/'))
    for name, (source, local) in step['piped'].items():
        data = wrote.get(source, {}).get(local)
        if data is None:
            result['why'] = 'a step it reads from did not finish cleanly'
            break
        if len(data) > step['max_file'] or total + len(data) > step['max_total']:
            result['why'] = 'input over the size limit'
            break
        total += len(data)
        files[name] = data
    if 'why' in result:
        continue
    empty(ROOM + SPARE)
    if left(ROOM + SPARE):
        result['why'], stuck = 'the room could not be emptied', True
        continue
    for name, data in files.items():
        path = os.path.join('/room/in', name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as handle:
            handle.write(data)
        os.chmod(path, 0o444)
    result['handed'] = sorted(os.path.relpath(os.path.join(b, f), '/room/in') for b, _d, fs in os.walk('/room/in') for f in fs)
    started = time.monotonic()
    out, err = open('/room/work/.chain-o', 'w+b'), open('/room/work/.chain-e', 'w+b')
    os.unlink('/room/work/.chain-o')
    os.unlink('/room/work/.chain-e')
    child = subprocess.Popen(step['cmd'], cwd='/room/work', stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
    try:
        rc = child.wait(timeout=job['step_seconds'])
    except subprocess.TimeoutExpired:
        rc = 124
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except OSError:
        pass
    child.wait()
    result.update(ran=True, rc=rc, seconds=round(time.monotonic() - started, 4))
    printed = {}
    for key, handle in (('stdout', out), ('stderr', err)):
        handle.seek(0)
        printed[key] = handle.read(job['max_print'] + 1)
        handle.close()
    odd, got, size = [], {}, 0
    for base, dirs, names in os.walk('/room/out'):
        for name in dirs + names:
            path = os.path.join(base, name)
            rel = os.path.relpath(path, '/room/out')
            if os.path.islink(path) or not (os.path.isdir(path) or os.path.isfile(path)):
                odd.append(rel)
            elif os.path.isfile(path):
                size += os.path.getsize(path)
                if size > job['max_output']:
                    odd.append(rel)
                    break
                with open(path, 'rb') as handle:
                    got[rel] = handle.read()
    clean = rc == 0 and not odd and all(len(text) <= job['max_print'] for text in printed.values())
    result.update(clean=clean, odd=odd[:5], stdout=base64.b64encode(printed['stdout'][:job['max_print']]).decode(),
                  stderr=base64.b64encode(printed['stderr'][:job['max_print']]).decode())
    if clean:
        wrote[index] = got
        result['files'] = {rel: base64.b64encode(data).decode() for rel, data in got.items()}
empty(ROOM + SPARE)
sys.stdout.write(json.dumps({'steps': results}))
'''


def slice_key(files):
    """One fingerprint for everything a script room is handed: every file under its /room/in, by name and bytes."""
    return _sha(json.dumps(sorted((name, _sha(data)) for name, data in files.items())).encode())


def _prepare(runner, state, room_id, earlier):
    """What the engine would put into this room's /room/in right now (the same reads and checks as
    worker._execute_station), with the inputs an earlier step of the chain produces left as references."""
    from .scoped_io import read_scope_io
    from .stations import get_station, verify_station_bytes
    from .worker import checked_path
    card = state['cards'][room_id]
    station_id = state['stations'].get(room_id)
    workspace = Path(card.workspace_root).resolve()
    scope_io = read_scope_io(card, state['expected_guards'])
    get_station(station_id)
    station_rel = f'stations/{room_id}.py'
    station_raw = checked_path(workspace, station_rel).read_bytes()
    if verify_station_bytes(station_id, station_raw) != state['expected_stations'].get(room_id + ':' + station_rel):
        raise ValueError('Station authority changed: ' + station_rel)
    max_file = int(runner.config.get('station_max_input_bytes', 65536))
    files, piped, total = {}, {}, 0
    for local, name in scope_io['inputs'].items():
        if Path(local).parts[0].casefold() in ('station', 'stations'):
            raise ValueError('Starter gear cannot target reserved station directory')
        source = earlier.get((str(workspace), name))
        if source is not None:
            piped[local] = list(source)
            continue
        path = checked_path(workspace, name)
        if not path.is_file():
            raise ValueError('CORD_MISSING_CONTEXT: ' + name)
        size = path.stat().st_size
        if size > max_file or total + size > 262144:
            raise ValueError('CORD_CAPACITY_HELP: station input exceeds byte cap')
        total += size
        files[local] = path.read_bytes()
    files['station/runner.py'] = station_raw
    files['station/contract.json'] = json.dumps({'station_id': station_id, 'inputs': list(scope_io['inputs']),
                                                 'outputs': list(scope_io['outputs'])}).encode('utf-8')
    return {'room': room_id, 'files': files, 'piped': piped, 'max_file': max_file, 'max_total': 262144,
            'cmd': ['python3', '-I', '/room/in/station/runner.py'], 'outputs': dict(scope_io['outputs']),
            'workspace': str(workspace)}


def _run_chain(runner, job_id, state, chain):
    """Run the chain's scripts, in order, in one sealed room (in several, one after another, when the chain is
    longer than CHAIN_MAX_STEPS) and keep what each script was handed and what it wrote."""
    started = time.perf_counter()
    kept, left_out = 0, {}
    pending = list(chain['rooms'])
    rooms_used = 0
    while pending:
        batch, pending = pending[:CHAIN_MAX_STEPS], pending[CHAIN_MAX_STEPS:]
        steps, earlier = [], {}
        for room_id in batch:
            try:
                step = _prepare(runner, state, room_id, earlier)
            except Exception as error:  # noqa: BLE001 - this room simply runs alone
                left_out[room_id] = (type(error).__name__ + ': ' + str(error))[:200]
                continue
            for local, stored in step['outputs'].items():
                earlier[(step['workspace'], stored)] = (len(steps), local)
            steps.append(step)
        if not steps:
            continue
        payload = json.dumps({
            'steps': [{'room': s['room'], 'cmd': s['cmd'], 'piped': s['piped'], 'max_file': s['max_file'], 'max_total': s['max_total'],
                       'files': {name: base64.b64encode(data).decode() for name, data in s['files'].items()}} for s in steps],
            'step_seconds': CHAIN_STEP_SECONDS, 'budget': CHAIN_BUDGET_SECONDS, 'max_output': CHAIN_MAX_OUTPUT_BYTES,
            'max_print': runner.backend.max_output_bytes}).encode()
        done = runner.backend.chain_once(['python3', '-I', '-c', DRIVER], payload, CHAIN_BUDGET_SECONDS + CHAIN_STEP_SECONDS)
        rooms_used += 1
        if done.returncode != 0:
            for step in steps:
                left_out[step['room']] = 'the shared room failed: ' + bytes(done.stderr or b'')[-200:].decode('utf-8', 'replace')
            continue
        results = json.loads(done.stdout)['steps']
        wrote = {}
        for index, (step, result) in enumerate(zip(steps, results)):
            if result.get('room') != step['room'] or not result.get('ran') or not result.get('clean'):
                left_out[step['room']] = result.get('why') or ('script exit %s' % result.get('rc') if result.get('ran') else 'not run')
                continue
            files = dict(step['files'])
            for local, (source, source_local) in step['piped'].items():
                files[local] = wrote[source][source_local]
            if sorted(files) != result.get('handed'):
                left_out[step['room']] = 'the room did not hold exactly its own inputs'
                continue
            wrote[index] = {rel: base64.b64decode(data) for rel, data in result['files'].items()}
            held = {'key': slice_key(files), 'files': wrote[index], 'cmd': step['cmd'], 'chain': chain['id'],
                    'position': chain['rooms'].index(step['room']) + 1, 'of': len(chain['rooms']), 'seconds': result.get('seconds'),
                    'stdout': base64.b64decode(result['stdout']).decode('utf-8', 'replace'),
                    'stderr': base64.b64decode(result['stderr']).decode('utf-8', 'replace')}
            with state['lock']:
                state['memo'][step['room']] = held
            kept += 1
    runner.log(job_id, {'event': 'script_chain_run', 'chain': chain['id'], 'rooms': chain['rooms'], 'sealed_rooms_used': rooms_used,
                        'scripts_kept': kept, 'left_to_run_alone': left_out, 'seconds': round(time.perf_counter() - started, 3)})


class ChainStep:
    """Stands where the sealed room stands for ONE script room of a chain. Asked to run the room, it first makes
    sure the chain's shared room has run, then compares the files this room is handed NOW with the files its
    script was handed there. The same, byte for byte: the script's files are put in the room's out folder as if
    it had just run. Anything else: the room runs in a sealed room of its own, as before."""

    def __init__(self, runner, job_id, state, chain, room_id):
        self.runner, self.job_id, self.state, self.chain, self.room_id = runner, job_id, state, chain, room_id

    def execute(self, room_dir, worker_cmd, scoped_env, allow_net=False, timeout_sec=300):
        held = None
        try:
            with self.chain['lock']:
                if not self.chain['ran']:
                    self.chain['ran'] = True
                    _run_chain(self.runner, self.job_id, self.state, self.chain)
            with self.state['lock']:
                held = self.state['memo'].pop(self.room_id, None)
            if held is not None:
                room_dir = Path(room_dir)
                in_dir = room_dir / 'in'
                now = {path.relative_to(in_dir).as_posix(): path.read_bytes() for path in sorted(in_dir.rglob('*')) if path.is_file()}
                same = (slice_key(now) == held['key'] and list(worker_cmd) == held['cmd'] and not scoped_env and not allow_net
                        and not any(path.is_symlink() for path in in_dir.rglob('*')))
                if not same:
                    self.runner.log(self.job_id, {'room_id': self.room_id, 'event': 'script_chain_step', 'chain': held['chain'],
                                                  'used': False, 'why': 'the room is handed different files now; it runs alone'})
                    held = None
        except Exception as error:  # noqa: BLE001 - the room runs alone
            _fault(self.runner, self.job_id, 'chain', error, self.room_id)
            held = None
        if held is None:
            return self.runner.backend.execute(room_dir=room_dir, worker_cmd=worker_cmd, scoped_env=scoped_env,
                                               allow_net=allow_net, timeout_sec=timeout_sec)
        out_dir = room_dir / 'out'
        for rel, data in held['files'].items():
            target = out_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        rc, stderr = 0, held['stderr']
        from .output_sets import enforce_output_set
        try:
            enforce_output_set(room_dir)
        except ValueError as exc:
            rc, stderr = 1, str(exc)
        self.runner.log(self.job_id, {'room_id': self.room_id, 'event': 'script_chain_step', 'chain': held['chain'], 'used': True,
                                      'position': held['position'], 'of': held['of'], 'script_seconds': held['seconds'],
                                      'input_slice_sha256': held['key']})
        return subprocess.CompletedProcess(worker_cmd, rc, held['stdout'], stderr)


def room(runner, job_id, card):
    """The sealed room a script room's script runs in: a ChainStep for a room of a chain, else None (the
    engine's own sealed room)."""
    state = _states(runner).get(job_id)
    chain = state and state['chain_of'].get(card.room_id)
    if not chain or not hasattr(runner.backend, 'chain_once'):
        return None
    return ChainStep(runner, job_id, state, chain, card.room_id)
