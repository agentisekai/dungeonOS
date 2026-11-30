"""Unobstructed rooms finish; start at the failed room. Both off unless the owner's settings turn them on.

Owner, 2026-11-29: "we need to let other unobstructed runs finish so we know where the problem is. and we need
to be able to start at the failed room". Asked whether that holds for normal-use runs too: "Both carry on".

Settings (config.json; both absent = the engine behaves exactly as before, this file is not even loaded):

  unobstructed_rooms      "test"  in a Test run a refused room stops only the rooms that read from it, directly
                                  or through others; every other room runs to the end.
                          "all"   the same in Test runs and normal-use runs.
                          anything else, or absent: the run stops at the first refusal, as before.
  start_at_failed_room    true    every run leaves a ledger of its rooms (jobs/<job>/rooms-ledger.json); a new
                                  run that names an earlier one ("continue_from") takes over the rooms that
                                  cleared there and are unchanged, and runs the rest.

A run with a refused room is never cleared: the report says all_cleared false, the queue ends it as ANDON, and
the summary carries a block "unobstructed" that names each refused room, the lock, what was written, which
rooms were held back because of it and which finished (also jobs/<job>/not-cleared.json).

How a changed room is recognised (start_at_failed_room). Each room has six fingerprints:
  page      its mission card, with the run's own workspace folder taken out
  lock      every gate file admitted for it (its locks, extra locks, the lock library, its input/output map)
  script    the script it runs and that script's registered id (script rooms)
  executor  script or model, the model route, the role
  inputs    each starter file it reads that no room produces
  engine    the executor identity the engine observes for it (model version, room image, engine files)
A room is taken over only when all six equal the earlier run's, the earlier run cleared it, every room it reads
from is itself taken over, and the earlier run's kept copy of each output still has the fingerprint the ledger
(and, where the queue can be asked, the earlier job's own record) holds. Otherwise it runs, and so does
everything that reads from it.

A refused script room that checks a model's work. When the room that refused is a script and neither it nor its
inputs changed, running it again alone would refuse again: the work it refused is still there. So the model
rooms it reads from directly run again as well (and with them everything that reads from them). A caller can
also name rooms to run again ("run_again": ["room_07", ...]).

Rooms are matched by their position (room_07 with room_07): a room added in the
middle makes the rooms after it look changed, and they run again.
"""
import hashlib
import json
import re
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

FINISH, RESTART = 'unobstructed_rooms', 'start_at_failed_room'
LEDGER, NOT_CLEARED, PLAN = 'rooms-ledger.json', 'not-cleared.json', 'restart-plan.json'
PARTS = ('page', 'lock', 'script', 'executor', 'inputs', 'engine')
PART_WORDS = {'page': 'its page changed', 'lock': 'its lock changed', 'script': 'its script changed',
              'executor': 'its model, role or kind changed', 'inputs': 'a starter file it reads changed',
              'engine': 'the engine or model version it runs on changed'}
_JOB = re.compile(r'dng_[0-9A-Za-z]{1,40}')
_REQUEST = re.compile(r'[A-Za-z0-9_-]{1,80}')
_ROOM = re.compile(r'room_[0-9]{1,4}')
SHOWN = 1500  # characters of one written file shown in the report


def _sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else json.dumps(data, sort_keys=True).encode()).hexdigest()


def carries_on(config, purpose):
    value = config.get(FINISH)
    return value == 'all' or (value == 'test' and purpose == 'test')


def _states(runner):
    return runner.__dict__.setdefault('_unobstructed', {})


def needs(cards):
    """{room: the rooms it reads from}: the card's depends_on and the rooms that produce its input files."""
    producer = {}
    for card in cards:
        for rel in card.declared_loot:
            producer[(card.workspace_root, rel)] = card.room_id
    result = {}
    for card in cards:
        wanted = set(card.depends_on)
        wanted.update(producer[(card.workspace_root, rel)] for rel in card.starter_gear if (card.workspace_root, rel) in producer)
        wanted.discard(card.room_id)
        result[card.room_id] = sorted(wanted)
    return result


def room_identity(runner, card, metadata, mode, station_id, alias, role, seen):
    """The six fingerprints of one room (see the top of this file)."""
    text = Path(card.card_path).read_text()
    for folder in {card.workspace_root, str(Path(card.workspace_root).resolve())}:
        text = text.replace(folder, '<workspace>')
    prefix = card.room_id + ':'

    def own(name):
        return {key[len(prefix):]: value for key, value in (metadata.get(name) or {}).items() if key.startswith(prefix)}
    key = (alias, role, mode, station_id if mode == 'station' else None)
    if key not in seen:
        seen[key] = runner._observe_runtime(alias, role, mode, station_id)
    observed = seen[key]
    return {'page': _sha(text.encode()), 'lock': _sha(own('gate_fingerprints')),
            'script': _sha([station_id if mode == 'station' else None, own('station_fingerprints')]),
            'executor': _sha([mode, alias if mode == 'model' else None, role]), 'inputs': _sha(own('source_input_fingerprints')),
            'engine': _sha(observed), 'engine_known': isinstance(observed, dict) and observed.get('state') != 'UNAVAILABLE'}


# ---- before the rooms start ---------------------------------------------------------------------------------
def begin(runner, job, cards, modes, stations, routes, roles, done):
    states = _states(runner)
    states.pop(job.job_id, None)
    metadata = job.payload.get('metadata') or {}
    purpose = metadata.get('execution_purpose')
    state = SimpleNamespace(
        job_id=job.job_id, purpose=purpose, carry_on=carries_on(runner.config, purpose),
        restart_on=runner.config.get(RESTART) is True, cards=list(cards), needs=needs(cards),
        modes=dict(modes), stations=dict(stations), routes=dict(routes), roles=dict(roles),
        outcome={result.room_id: 'cleared' for result in done}, because={}, waits={}, identity={}, restart=None,
        taken_over={}, lock=threading.Lock())
    done = tuple(done)
    if state.restart_on:
        try:
            seen = {}
            state.identity = {card.room_id: room_identity(runner, card, metadata, modes.get(card.room_id, 'model'), stations.get(card.room_id),
                                                          routes.get(card.room_id), roles.get(card.room_id), seen) for card in cards}
            done = _take_over(runner, job, state, done)
        except Exception as error:  # noqa: BLE001 -- a fault here must not stop the run: every room simply runs
            state.restart = {'continue_from': None, 'fault': (type(error).__name__ + ': ' + str(error))[:500]}
            runner.log(job.job_id, {'event': 'restart_error', 'error': state.restart['fault']})
    states[job.job_id] = state
    return SimpleNamespace(done=done, wrap=lambda execute: _wrap(runner, state, execute))


def named_job(runner, job):
    """The earlier job this one continues, or None: `continue_from` in the job's own metadata, or the note the
    request door left for this job's request (runtime/restart/<request id>.json)."""
    metadata = job.payload.get('metadata') or {}
    named = metadata.get('continue_from')
    request_id = (metadata.get('qualification_binding') or {}).get('request_id')
    if named is None and isinstance(request_id, str) and _REQUEST.fullmatch(request_id):
        note = runner.root / 'restart' / (request_id + '.json')
        if note.is_file() and not note.is_symlink() and note.stat().st_size < 4096:
            named = json.loads(note.read_text()).get('continue_from')
    return named if isinstance(named, str) and _JOB.fullmatch(named) and named != job.job_id else None


def named_rooms(runner, job):
    """Rooms the caller asked to run again whatever the ledger says."""
    metadata = job.payload.get('metadata') or {}
    rooms = metadata.get('run_again')
    request_id = (metadata.get('qualification_binding') or {}).get('request_id')
    if rooms is None and isinstance(request_id, str) and _REQUEST.fullmatch(request_id):
        note = runner.root / 'restart' / (request_id + '.json')
        if note.is_file() and not note.is_symlink() and note.stat().st_size < 4096:
            rooms = json.loads(note.read_text()).get('run_again')
    return [room for room in rooms if isinstance(room, str) and _ROOM.fullmatch(room)] if isinstance(rooms, list) else []


def _kept_file(root, kept_in, rel):
    from .worker import checked_path
    base = checked_path(root, kept_in)
    base.resolve().relative_to((root / 'jobs').resolve())
    path = checked_path(base, rel)
    return path if path.is_file() and not path.is_symlink() else None


def _take_over(runner, job, state, done):
    from dsh.dispatcher import RoomDispatchResult, plan_waves
    from .worker import checked_path
    job_dir = runner.root / 'jobs' / job.job_id
    earlier = named_job(runner, job)
    if earlier is None:
        return done
    plan = {'continue_from': earlier, 'taken_over': [], 'runs_again': {}, 'checked_against_queue': False}
    state.restart = plan
    if (job_dir / PLAN).is_file():  # this job run again after a pause: the rooms it took over then are already done
        before_pause = json.loads((job_dir / PLAN).read_text()).get('taken_over') or []
        plan['taken_over'] = [room for room in before_pause if room in {result.room_id for result in done}]
    ledger_path = runner.root / 'jobs' / earlier / LEDGER
    if not ledger_path.is_file() or ledger_path.is_symlink():
        plan['refused'] = 'the earlier run left no room ledger (it ran with start_at_failed_room off, or did not end)'
    else:
        ledger = json.loads(ledger_path.read_text())
        if ledger.get('purpose') != state.purpose:
            plan['refused'] = f'the earlier run was a {ledger.get("purpose")} run and this is a {state.purpose} run'
    recorded = None
    get_job = getattr(runner.store, 'get_job', None)
    if 'refused' not in plan and callable(get_job):
        try:
            before = get_job(earlier)
        except KeyError:
            plan['refused'] = 'the queue does not know the earlier run'
        else:
            if before.status in ('QUEUED', 'RUNNING'):
                plan['refused'] = 'the earlier run has not ended'
            recorded = (before.result_summary or {}).get('fingerprints') or {}
            plan['checked_against_queue'] = True
    if 'refused' in plan:
        runner.log(job.job_id, {'event': 'restart_refused', 'continue_from': earlier, 'why': plan['refused']})
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / PLAN).write_text(json.dumps(plan, indent=1))
        return done
    rooms = ledger.get('rooms') or {}
    by_id = {card.room_id: card for card in state.cards}
    have = {result.room_id for result in done}
    copies = {}
    asked = {room: 'the caller asked for it to run again' for room in named_rooms(runner, job) if room in by_id}
    for room_id, old in rooms.items():  # a refused, unchanged script room: the model work it refused has to be made again
        if (room_id in by_id and old.get('state') == 'refused' and old.get('mode') == 'station' and state.modes.get(room_id) == 'station'
                and all((old.get('identity') or {}).get(part) == state.identity[room_id][part] for part in PARTS)):
            for dep in state.needs[room_id]:
                if state.modes.get(dep, 'model') == 'model':
                    asked.setdefault(dep, f'the script room {room_id} that checks its work refused it in the earlier run')
    for room_id in (room for wave in plan_waves(state.cards) for room in wave):
        if room_id in have:
            continue
        card, old, mine = by_id[room_id], rooms.get(room_id), state.identity[room_id]
        why = asked.get(room_id)
        if why:
            pass
        elif old is None:
            why = 'the earlier run had no such room'
        elif old.get('state') not in ('cleared', 'taken_over'):
            why = {'refused': 'it was refused in the earlier run', 'held_back': 'it was held back in the earlier run'}.get(
                old.get('state'), 'it did not run in the earlier run')
        else:
            changed = [part for part in PARTS if (old.get('identity') or {}).get(part) != mine[part]]
            again = [dep for dep in state.needs[room_id] if dep not in have and dep not in copies]
            if changed:
                why = 'the room is new: ' + ', '.join(PART_WORDS[part] for part in changed)
            elif not mine['engine_known'] or not (old.get('identity') or {}).get('engine_known'):
                why = 'the executor it runs on could not be identified'
            elif again:
                why = 'it reads from ' + ', '.join(again) + ', which runs again'
            elif set(old.get('outputs') or {}) != set(card.declared_loot):
                why = 'its declared outputs differ from the earlier run\'s'
            else:
                files = []
                for rel, digest in sorted(old['outputs'].items()):
                    kept = _kept_file(runner.root, old.get('kept_in') or '', rel)
                    if kept is None or kept.stat().st_size > 64 * 1024 * 1024:
                        why = 'the earlier run\'s kept copy of ' + rel + ' is gone'
                    else:
                        data = kept.read_bytes()
                        if _sha(data) != digest:
                            why = 'the earlier run\'s kept copy of ' + rel + ' no longer has its fingerprint'
                        elif recorded is not None and recorded.get(room_id + ':' + rel) != digest:
                            why = 'the earlier job\'s own record holds another fingerprint for ' + rel
                        else:
                            files.append((rel, data, digest))
                    if why:
                        break
                if not why:
                    copies[room_id] = (old, files)
        if why:
            plan['runs_again'][room_id] = why
    for room_id, (old, files) in copies.items():
        workspace = Path(by_id[room_id].workspace_root).resolve()
        for rel, data, _digest in files:
            dest = checked_path(workspace, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as handle:
                handle.write(data)
            Path(handle.name).replace(dest)
        record = {'room_id': room_id, 'event': 'room_taken_over', 'from_job': earlier, 'first_cleared_in': old.get('first_cleared_in') or earlier,
                  'kept_in': old['kept_in'], 'artifact_hashes': {rel: digest for rel, _data, digest in files},
                  'identity': {part: state.identity[room_id][part] for part in PARTS}}
        runner.log(job.job_id, record)
        state.taken_over[room_id] = record
        state.outcome[room_id] = 'cleared'
        plan['taken_over'].append(room_id)
        done += (RoomDispatchResult(room_id=room_id, cleared=True, executor_ok=True, loot_ok=True, guard_ok=True,
                                    detail=f'TAKEN OVER from {earlier}: cleared there, room and inputs unchanged, kept outputs match their fingerprints; not run again',
                                    latency_ms=0.0),)
    runner.log(job.job_id, {'event': 'restart_plan', 'continue_from': earlier, 'taken_over': plan['taken_over'],
                            'runs_again': plan['runs_again'], 'checked_against_queue': plan['checked_against_queue']})
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / PLAN).write_text(json.dumps(plan, indent=1))
    return done


# ---- while the rooms run ------------------------------------------------------------------------------------
def _wrap(runner, state, execute):
    def run(card):
        room_id = card.room_id
        blocked = [dep for dep in state.needs[room_id] if state.outcome.get(dep) in ('refused', 'held_back')]
        if blocked and state.carry_on:
            roots = sorted({root for dep in blocked for root in state.because.get(dep, [dep])})
            with state.lock:
                state.outcome[room_id], state.because[room_id], state.waits[room_id] = 'held_back', roots, blocked
            runner.log(state.job_id, {'room_id': room_id, 'event': 'room_held_back', 'reads_from': blocked, 'refused_rooms': roots})
            return False, 'HELD BACK, not run: it reads from ' + ', '.join(blocked) + ' (refused: ' + ', '.join(roots) + ')'
        ok, detail = execute(card)
        with state.lock:
            state.outcome[room_id] = 'cleared' if ok else 'refused'
            if not ok:
                state.because[room_id] = [room_id]
        return ok, detail
    return run


def dispatch(runner, job):
    state = _states(runner)[job.job_id]
    return {'fail_fast': False} if state.carry_on else None


# ---- after the rooms ----------------------------------------------------------------------------------------
def _last_attempt(root, job_id, room_id, wanted=None):
    folder = root / 'jobs' / job_id / room_id
    if not folder.is_dir():
        return None
    attempts = [path for path in folder.iterdir() if path.is_dir() and not path.is_symlink() and (wanted is None or (path / wanted).exists())]
    return max(attempts, key=lambda path: path.stat().st_mtime) if attempts else None


def _shown(path):
    try:
        if path.is_symlink() or not path.is_file():
            return None
        raw = path.read_bytes()[:SHOWN * 4]
    except OSError:
        return None
    text = raw.decode('utf-8', 'replace')
    return text[:SHOWN] + (' ... (cut)' if len(text) > SHOWN or path.stat().st_size > len(raw) else '')


def refusal(runner, job_id, card, detail):
    """What can be said about one refused room from what its last try left on disk."""
    said = {'room_id': card.room_id, 'title': card.title, 'reason': str(detail)[-600:].strip(), 'lock': None, 'refused_file': None,
            'gate_stage': None, 'wrote': {}, 'attempt_id': None}
    attempt = _last_attempt(runner.root, job_id, card.room_id)
    if attempt is None:
        said['lock'] = 'none reached: the room stopped before any try was recorded'
        return said
    said['attempt_id'] = attempt.name
    receipt_path, work = attempt / 'gate-receipt.json', attempt / 'gate' / 'work'
    if not receipt_path.is_file():
        said['lock'] = 'none reached: the room stopped before its gate'
        return said
    try:
        receipt = json.loads(receipt_path.read_text())
    except (ValueError, OSError):
        said['lock'] = 'the gate receipt could not be read'
        return said
    said['gate_stage'] = receipt.get('stage')
    message = ((receipt.get('stderr') or receipt.get('stdout') or '').strip().splitlines() or [''])[-1]
    said['gate_said'] = message[:400]
    for local in (receipt.get('scope_io') or {}).get('outputs') or {}:
        said['wrote'][local] = _shown(work / local)
        as_written = _shown(attempt / 'as-written' / local)
        if as_written is not None:
            said['wrote'][local + ' (as first written, before tidying)'] = as_written

    def spec(ending):
        try:
            return json.loads((work / 'sealed_eval' / (card.room_id + ending)).read_text())
        except (ValueError, OSError):
            return None
    checks, extra = spec('.json') or [], (spec('.constraints.json') or {}).get('constraints') or []
    if receipt.get('exit_code') == 0:
        said['lock'] = 'the gate opened; the room was stopped after it'
    elif receipt.get('stage') == 'code_preflight':
        said['lock'] = 'pre-gate syntax check'
    elif 'Skill constraint ' in message and ' rejected' in message:
        rule_id = message.split('Skill constraint ', 1)[1].split(' rejected', 1)[0]
        rule = next((rule for rule in extra if isinstance(rule, dict) and rule.get('id') == rule_id), None)
        said['lock'] = 'extra lock ' + rule_id + (' (' + str(rule['check'].get('kind')) + ')' if rule else '')
        said['refused_file'] = rule['check'].get('path') if rule else None
    elif 'Acceptance check rejected: ' in message:
        said['refused_file'] = message.split('Acceptance check rejected: ', 1)[1].strip()
        kinds = [check.get('kind') for check in checks if isinstance(check, dict) and check.get('path') == said['refused_file']]
        said['lock'] = ', '.join(str(kind) for kind in kinds) or 'main lock (kind not read)'
    else:
        kinds = sorted({str(check.get('kind')) for check in checks if isinstance(check, dict)})
        said['lock'] = 'not named by the gate; this room\'s locks: ' + (', '.join(kinds) or 'none read')
    return said


def report(runner, job, cards, attested):
    state = _states(runner).pop(job.job_id, None)
    if state is None:
        return None
    job_dir = runner.root / 'jobs' / job.job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    by_result = {result.room_id: result for result in attested.results}
    paused = bool(attested.paused_at_checkpoint)
    refused, held, finished, not_reached = [], {}, [], []
    for card in cards:
        result, outcome = by_result.get(card.room_id), state.outcome.get(card.room_id)
        if result is not None and result.cleared:
            finished.append(card.room_id)
        elif outcome == 'held_back':
            held[card.room_id] = {'reads_from': state.waits.get(card.room_id, []), 'refused_rooms': state.because.get(card.room_id, [])}
        elif result is not None:
            refused.append(refusal(runner, job.job_id, card, result.detail))
        else:
            not_reached.append(card.room_id)
    for entry in refused:
        entry['held_back_because_of_it'] = sorted(room for room, info in held.items() if entry['room_id'] in info['refused_rooms'])
    block = None
    if (refused or held or not_reached) and not paused:
        parts = [f'{len(refused)} room{"s" if len(refused) != 1 else ""} refused']
        if state.carry_on:
            parts.append(f'{len(held)} held back because of {"it" if len(refused) == 1 else "them"}')
        if not_reached:
            parts.append(f'{len(not_reached)} not reached (the run stopped at the first refusal)')
        parts.append(f'{len(finished)} of {len(cards)} finished')
        named = '; '.join(f'{entry["room_id"]} refused by {entry["lock"]}' + (f' on {entry["refused_file"]}' if entry.get('refused_file') else '')
                          for entry in refused[:6])
        block = {'schema': 'unobstructed-run-v1', 'cleared': False, 'carried_on': state.carry_on, 'purpose': state.purpose,
                 'statement': 'NOT CLEARED. ' + ', '.join(parts) + '. ' + named + ('.' if named else ''),
                 'refused': refused, 'held_back': held, 'not_reached': not_reached, 'finished': finished,
                 'taken_over': sorted(state.taken_over)}
        (job_dir / NOT_CLEARED).write_text(json.dumps(block, indent=1))
        runner.log(job.job_id, {'event': 'run_not_cleared', 'statement': block['statement'], 'refused': [entry['room_id'] for entry in refused],
                                'locks': {entry['room_id']: entry['lock'] for entry in refused},
                                'held_back': sorted(held), 'not_reached': not_reached, 'finished': len(finished)})
    if state.restart_on and state.identity:
        try:
            _write_ledger(runner, job, cards, attested, state, refused, held, job_dir)
        except Exception as error:  # noqa: BLE001 -- the ledger is for a later run; this run's verdict stands without it
            runner.log(job.job_id, {'event': 'restart_error', 'where': 'ledger', 'error': (type(error).__name__ + ': ' + str(error))[:500]})
    return Outcome(attested, block, state.restart)


def _write_ledger(runner, job, cards, attested, state, refused, held, job_dir):
    refused_ids = {entry['room_id'] for entry in refused}
    cleared = {result.room_id for result in attested.results if result.cleared}
    earlier = {}
    plan = state.restart or {}
    if plan.get('continue_from') and (runner.root / 'jobs' / plan['continue_from'] / LEDGER).is_file():
        earlier = json.loads((runner.root / 'jobs' / plan['continue_from'] / LEDGER).read_text()).get('rooms') or {}
    if not state.taken_over and (job_dir / LEDGER).is_file():  # this job run again after a pause: keep what it had taken over
        earlier = {**earlier, **{room: row for room, row in (json.loads((job_dir / LEDGER).read_text()).get('rooms') or {}).items()
                                 if row.get('state') == 'taken_over'}}
    rooms = {}
    for card in cards:
        room_id = card.room_id
        row = {'identity': state.identity[room_id], 'needs': state.needs[room_id], 'mode': state.modes.get(room_id, 'model')}
        if room_id in cleared:
            row['outputs'] = {rel: attested.fingerprints[room_id + ':' + rel] for rel in card.declared_loot}
            attempt = _last_attempt(runner.root, job.job_id, room_id, 'verified')
            if attempt is not None:
                row.update(state='cleared', kept_in=str((attempt / 'verified').relative_to(runner.root)), first_cleared_in=job.job_id)
            elif room_id in earlier and earlier[room_id].get('outputs') == row['outputs']:
                row.update(state='taken_over', kept_in=earlier[room_id]['kept_in'],
                           first_cleared_in=earlier[room_id].get('first_cleared_in') or plan.get('continue_from'))
            else:
                row.update(state='cleared_no_kept_copy')
        else:
            row['state'] = 'refused' if room_id in refused_ids else 'held_back' if room_id in held else 'not_run'
        rooms[room_id] = row
    ledger = {'schema': 'rooms-ledger-v1', 'job_id': job.job_id, 'purpose': state.purpose, 'written': time.time(),
              'all_cleared': bool(attested.all_cleared), 'continue_from': plan.get('continue_from'), 'rooms': rooms}
    (job_dir / LEDGER).write_text(json.dumps(ledger, indent=1))


class Outcome:
    """The run's report with the two blocks added. Never cleared when a room was refused, held back or not reached."""

    def __init__(self, attested, block, restart):
        self.report, self.fingerprints = attested, attested.fingerprints
        self.block, self.restart = block, restart
        self.all_cleared = bool(attested.all_cleared) and block is None
        self.paused_at_checkpoint = attested.paused_at_checkpoint
        self.results = attested.results

    def to_dict(self):
        summary = self.report.to_dict()
        summary['all_cleared'] = self.all_cleared
        if self.block is not None:
            summary['unobstructed'] = self.block
        if self.restart is not None:
            summary['restart'] = self.restart
        return summary


# ---- the request door ---------------------------------------------------------------------------------------
def note_restart(service, payload):
    """POST /api/requests/run with "continue_from": "<job id>": leave the note the runner reads when the job of
    this request starts. Refused when the setting is off, so a caller is never told a restart will happen when
    it will not."""
    request_id, earlier = payload.get('request_id'), payload.get('continue_from')
    if service.config.get(RESTART) is not True:
        raise ValueError('continue_from needs the setting start_at_failed_room to be true')
    if not isinstance(request_id, str) or not _REQUEST.fullmatch(request_id) or not isinstance(earlier, str) or not _JOB.fullmatch(earlier):
        raise ValueError('continue_from needs a request id and the id of an earlier job')
    service.store.get_job(earlier)  # KeyError for a job the queue does not know
    folder = Path(service.root) / 'restart'
    folder.mkdir(parents=True, exist_ok=True)
    again = payload.get('run_again')
    if again is not None and (not isinstance(again, list) or len(again) > 256 or not all(isinstance(room, str) and _ROOM.fullmatch(room) for room in again)):
        raise ValueError('run_again is a list of room ids such as room_07')
    (folder / (request_id + '.json')).write_text(json.dumps({'request_id': request_id, 'continue_from': earlier, 'run_again': again or [],
                                                              'noted': time.time()}))
