"""Rooms made by script as a level runs. Off unless the owner's setting `made_rooms` is true.

Owner, 2026-11-29: "the answers affect the next rooms based on the answers... essentially turn the script into
the room choices down the road dynamically. essentially the rooms become algorithmically filled like a script".

Until now every room of a level was declared before the run, so a module carried a fixed row of numbered copies
(fifteen "one pair" rooms): fewer items meant empty slots, more items were left out.

What a module declares instead
------------------------------
A PATTERN ROOM: one ordinary room of the level (one question, its page, its lock, its kit) with one more field,

    "made_rooms": {"list": "<the input file that lists the rooms to make>",
                   "slot": "<the name under which each made room reads its own item>",
                   "max": <optional: the most rooms this pattern may make in one run>}

and a script room before it that writes the list:

    {"rooms": [{"key": "E1", "slot": "<the text of this one room's slot>", "why": "<optional>"}, ...],
     "none_because": "<needed when the list is empty>",
     "left_out": [{"key": "...", "why": "..."}]}            optional; carried into the collected file

The script decides how many rooms there are: one per item, or none. A different pattern depending on an answer
is two pattern rooms, each with its own list: the script puts an item in one list or the other.

What the engine does at the pattern room
----------------------------------------
It makes exactly the rooms on the list and runs each one as the pattern room: the same page, the same lock, the
same kit, the same executor. Only two things differ between made rooms: the bytes each reads under the slot's
name (its own item, nothing else), and where its answer is kept. Then it writes ONE file at the pattern room's
own output path: every made room's answer, in the list's order. Rooms after the pattern read that file.

Rules, and where each one is held
---------------------------------
- One room, one thing: a made room is the pattern room with one item.
- Every made room has its own gate: each runs the pattern room's real sealed gate on its own answer and leaves
  its own gate receipt. The gate files are the pattern room's own, admitted and fingerprinted; nothing is
  copied or written, so "same lock" is literal.
- The gate is proven once per pattern, not skipped: the pattern room is admitted like any room, so its gate is
  self-tested at admission. A pattern room with no proof on record is refused (`begin`).
- A script may only make rooms from patterns already in the module: the list holds keys and slot text, nothing
  else. It cannot name a page, a lock, a model or a path.
- Each made room sees only its own slot.
- Nothing is dropped silently: a list that is not valid, has a repeated key or has more rooms than the limit
  refuses the pattern room whole (nothing is cut down to fit); an empty list must say why; what was made, from
  which list, and how each room ended is written to jobs/<job>/made-rooms.json and to the event stream.
- Unobstructed rooms: every made room runs to its end whatever the others do. One refused made room refuses
  the pattern room, and with `unobstructed_rooms` on only the rooms that read from it are held back.
- Start at the failed room: with `start_at_failed_room` on, a run that continues an earlier one takes over the
  made rooms that cleared there when the pattern room is unchanged and the slot has the same fingerprint, and
  runs only the others.

Settings (config.json): `made_rooms: true` turns it on. `made_rooms_max` (default 64, at most 256) is the most
rooms one pattern may make when the pattern does not say. With the setting off a level that has a pattern room
is refused when it is compiled, with a plain sentence; every other level runs exactly as before and this file
is not loaded.

Not built: a made room that itself makes rooms; a pattern room that is a script room; made rooms on an outside
model route (the privacy descriptor is pinned to the pattern room's own inputs).
"""
import hashlib
import json
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

SETTING, CAP_SETTING = 'made_rooms', 'made_rooms_max'
DEFAULT_CAP, HARD_CAP = 64, 256
LEDGER = 'made-rooms.json'
LIST_LIMIT = 256 * 1024
_KEY = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}')
_LOCAL = threading.local()
_LEDGER_LOCK = threading.Lock()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def on(config):
    return config.get(SETTING) is True


def cap_for(config, spec):
    wanted = spec.get('max')
    if wanted is None:
        wanted = config.get(CAP_SETTING, DEFAULT_CAP)
    if type(wanted) is not int or not 1 <= wanted <= HARD_CAP:
        raise ValueError(f'The limit on made rooms must be a whole number from 1 to {HARD_CAP}')
    return wanted


# ---- when a level is compiled -------------------------------------------------------------------------------
def compile_pattern(compiler, room, inputs):
    """level_compiler.prepare: the pattern room reads the list under the slot's name. Returns the input map."""
    from dsh.contracts import validate_safe_rel_path
    name = str(room.get('label') or room.get('id'))
    spec = room['made_rooms']
    if not isinstance(spec, dict) or not {'list', 'slot'} <= set(spec) or set(spec) - {'list', 'slot', 'max'}:
        raise ValueError(name + ': made_rooms needs "list" and "slot" (and may give "max")')
    if room.get('station_id'):
        raise ValueError(name + ': a pattern room is a model room; a script room cannot be a pattern yet')
    if len(room.get('outputs') or []) != 1:
        raise ValueError(name + ': a pattern room writes exactly one file')
    listed, slot = spec['list'], spec['slot']
    if not isinstance(listed, str) or not isinstance(slot, str):
        raise ValueError(name + ': made_rooms "list" and "slot" are file names')
    validate_safe_rel_path(slot)
    if 'max' in spec and (type(spec['max']) is not int or not 1 <= spec['max'] <= HARD_CAP):
        raise ValueError(name + f': made_rooms "max" is a whole number from 1 to {HARD_CAP}')
    if listed not in inputs:
        raise ValueError(name + ': the list of rooms to make (' + listed + ') is not one of its inputs')
    writers = [dep.partition('.')[0] for dep in room.get('depends_on') or [] if dep.partition('.')[2] == listed]
    if inputs[listed].startswith('in/') or len(writers) != 1 or not (getattr(compiler, 'rooms', {}).get(writers[0]) or {}).get('station_id'):
        raise ValueError(name + ': the list of rooms to make must be written by a script room of the level')
    if slot != listed and slot in inputs:
        raise ValueError(name + ': the slot name is already one of its inputs')
    compiler.__dict__.setdefault('made', {})[room['id']] = {'slot': slot, **({'max': spec['max']} if 'max' in spec else {})}
    return {(slot if local == listed else local): stored for local, stored in inputs.items()}


def draft_patterns(config, made, order):
    """compile_level_board: {card room id: pattern} for the job's admission record. Refused when the setting is off."""
    if not on(config):
        rooms = ', '.join(sorted(made))
        raise ValueError('This level has rooms that are made by script as it runs (' + rooms + '). '
                         'Turn on the setting made_rooms to run it.')
    for spec in made.values():
        cap_for(config, spec)
    return {f'room_{index:02d}': {**made[rid], 'board_room': rid} for index, rid in enumerate(order, 1) if rid in made}


# ---- the list a script wrote --------------------------------------------------------------------------------
def read_list(raw, cap):
    """The rooms to make, checked. Anything wrong refuses the whole list: nothing is cut down to fit."""
    if len(raw) > LIST_LIMIT:
        raise ValueError('The list of rooms to make is larger than 256 KiB')
    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise ValueError('The list of rooms to make is not JSON') from None
    if not isinstance(data, dict) or not isinstance(data.get('rooms'), list) or set(data) - {'rooms', 'none_because', 'left_out'}:
        raise ValueError('The list of rooms to make must be {"rooms": [...]} with, at most, "none_because" and "left_out"')
    rooms, seen = [], set()
    for entry in data['rooms']:
        if not isinstance(entry, dict) or set(entry) - {'key', 'slot', 'why'} or not {'key', 'slot'} <= set(entry):
            raise ValueError('Each room to make needs "key" and "slot" (and may give "why"); it can name nothing else')
        key, slot, why = entry['key'], entry['slot'], entry.get('why', '')
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise ValueError('A made room\'s key is 1 to 40 letters, digits, "-" or "_"')
        if key.casefold() in seen:
            raise ValueError('Two rooms to make have the same key: ' + key)
        if not isinstance(slot, str) or not slot.strip():
            raise ValueError('The room to make ' + key + ' has no slot text')
        if not isinstance(why, str) or len(why) > 300:
            raise ValueError('The reason for the room ' + key + ' must be text of at most 300 characters')
        seen.add(key.casefold())
        rooms.append({'key': key, 'slot': slot, 'why': why})
    if len(rooms) > cap:
        raise ValueError(f'The script listed {len(rooms)} rooms to make and the limit for this pattern is {cap}. '
                         'No room was made and none was left out: raise the limit or have the script make fewer.')
    none_because = data.get('none_because', '')
    if not isinstance(none_because, str) or len(none_because) > 600:
        raise ValueError('"none_because" must be text of at most 600 characters')
    if not rooms and not none_because.strip():
        raise ValueError('The list makes no room and does not say why ("none_because")')
    left_out = data.get('left_out', [])
    if (not isinstance(left_out, list) or len(left_out) > 1024
            or any(not isinstance(item, dict) or not isinstance(item.get('why'), str) or not item['why'].strip() for item in left_out)):
        raise ValueError('"left_out" is a list of items, each with its reason ("why")')
    return rooms, none_because, left_out


def collected(local_out, rows, none_because, left_out):
    """The one file the rooms after the pattern read: every made room's answer, in the list's order. Nothing in
    it depends on the run (no job, no time), so the same answers give the same bytes."""
    answers = []
    for row in rows:
        raw = row['answer_bytes']
        text = raw.decode('utf-8')
        answers.append({'key': row['key'], 'answer': json.loads(text) if local_out.lower().endswith('.json') else text,
                        'sha256': _sha(raw)})
    body = {'schema': 'made-rooms-answers-v1', 'rooms': len(answers), 'answers': answers}
    if not answers:
        body['none_because'] = none_because
    if left_out:
        body['left_out'] = left_out
    return (json.dumps(body, ensure_ascii=False, indent=1) + '\n').encode('utf-8')


# ---- before the rooms start ---------------------------------------------------------------------------------
def _states(runner):
    return runner.__dict__.setdefault('_made_rooms', {})


def begin(runner, job, cards, modes, stations, routes, roles, expected_stations, board_room_map):
    states = _states(runner)
    states.pop(job.job_id, None)
    metadata = job.payload.get('metadata') or {}
    admission = metadata.get('admission') or {}
    patterns = admission.get('made_patterns') or {}
    if not patterns:
        return None
    if not on(runner.config):
        raise ValueError('This job has rooms made by script and the setting made_rooms is off')
    by_id = {card.room_id: card for card in cards}
    proofs = {proof.get('room_id'): proof for proof in admission.get('gate_proofs') or [] if isinstance(proof, dict)}
    for room_id, spec in patterns.items():
        card = by_id.get(room_id)
        if card is None or len(card.declared_loot) != 1 or modes.get(room_id, 'model') != 'model':
            raise ValueError('A pattern room must be one model room of this job that writes one file: ' + str(room_id))
        probes = (proofs.get(room_id) or {}).get('probes') or []
        if not any(p.get('probe') == 'positive' and p.get('exit_code') == 0 for p in probes) or not any(
                p.get('probe') != 'positive' and p.get('probe') != 'positive_branch' and p.get('exit_code') != 0 for p in probes):
            raise ValueError('The pattern room ' + room_id + ' has no gate proof on record; a made room never runs behind an unproven gate')
        cap_for(runner.config, spec)
    state = SimpleNamespace(
        job=job, job_id=job.job_id, patterns=dict(patterns), purpose=metadata.get('execution_purpose'), proofs=proofs,
        routes=dict(routes), roles=dict(roles), stations=dict(stations), expected_stations=expected_stations,
        expected_guards=metadata.get('gate_fingerprints') or {}, board_room_map=dict(board_room_map or {}),
        cards=list(cards), expected_inputs=metadata.get('source_input_fingerprints'),
        expected_runtime=((metadata.get('qualification_binding') or {}).get('card_runtime_identities') or {})
        if metadata.get('execution_purpose') == 'use' else {})
    states[job.job_id] = state
    return SimpleNamespace(wrap=lambda execute: _wrap(runner, state, execute))


def finish(runner, job):
    _states(runner).pop(job.job_id, None)


def _wrap(runner, state, execute):
    def run(card):
        spec = state.patterns.get(card.room_id)
        if spec is None:
            return execute(card)
        try:
            from .worker import assert_own_source_inputs
            assert_own_source_inputs(state.cards, card, state.expected_inputs)
            outcome = _expand(runner, state, card, spec)
            assert_own_source_inputs(state.cards, card, state.expected_inputs)
            return outcome
        except (ValueError, OSError, KeyError, TimeoutError) as exc:
            if not (runner.root / 'jobs' / state.job_id / LEDGER).is_file() or card.room_id not in json.loads(
                    (runner.root / 'jobs' / state.job_id / LEDGER).read_text()).get('patterns', {}):
                _ledger(runner, state, card.room_id, {'board_room': spec.get('board_room'), 'made': 0, 'cleared': 0, 'taken_over': 0,
                                                      'refused': 0, 'rooms': [], 'collected': None, 'stopped_before_any_room': str(exc)[:600]})
            runner.log(state.job_id, {'room_id': card.room_id, 'event': 'blocked', 'reason': str(exc)[:1000]})
            return False, str(exc)[:1000]
    return run


# ---- hooks the runner calls while a made room runs ----------------------------------------------------------
def _context():
    return getattr(_LOCAL, 'made', None)


def inside(runner):
    return _context() is not None


def scope(runner, job_id, card, scope_io):
    ctx = _context()
    if ctx is not None and ctx['job_id'] == job_id and ctx['room_id'] == card.room_id:
        return ctx['scope_io']
    return None


def tag(runner, job_id, event):
    ctx = _context()
    if ctx is None or ctx['job_id'] != job_id or event.get('room_id') != ctx['room_id']:
        return None
    kind = event.get('event')
    if kind == 'room_attempt_started':
        ctx['attempts'].append(event.get('attempt_id'))
    elif kind == 'gate_completed':
        ctx['gates'].append({'exit_code': event.get('exit_code'), 'model': event.get('model')})
    return {**event, 'made_room': ctx['key'], 'made_index': ctx['index']}


# ---- the pattern room ---------------------------------------------------------------------------------------
def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        handle.write(data)
    Path(handle.name).replace(path)


def _earlier(runner, state, card):
    """Made rooms of this pattern that an earlier run cleared and that may be taken over: {key: row}, and the
    earlier job. Only when this run continues that one (start_at_failed_room) and the pattern room is unchanged."""
    if runner.config.get('start_at_failed_room') is not True:
        return {}, None
    restart_state = (runner.__dict__.get('_unobstructed') or {}).get(state.job_id)
    plan = getattr(restart_state, 'restart', None) or {}
    earlier = plan.get('continue_from')
    if not earlier or plan.get('refused') or plan.get('fault'):
        return {}, None
    from .unobstructed import LEDGER as ROOMS, PARTS
    try:
        old_room = (json.loads((runner.root / 'jobs' / earlier / ROOMS).read_text()).get('rooms') or {}).get(card.room_id) or {}
        ledger = json.loads((runner.root / 'jobs' / earlier / LEDGER).read_text())
    except (OSError, ValueError):
        return {}, None
    mine, old = (restart_state.identity or {}).get(card.room_id) or {}, old_room.get('identity') or {}
    if not mine or not mine.get('engine_known') or not old.get('engine_known') or any(mine.get(part) != old.get(part) for part in PARTS):
        return {}, None
    rows = ((ledger.get('patterns') or {}).get(card.room_id) or {}).get('rooms') or []
    return {row['key']: row for row in rows if isinstance(row, dict) and row.get('state') in ('cleared', 'taken_over')}, earlier


def _taken_over(runner, state, card, old, earlier, slot_sha, stored, workspace, others):
    """The kept answer of an earlier run's made room, when everything about it still matches; else None."""
    from .unobstructed import _kept_file
    from .worker import checked_path
    if old.get('slot_sha256') != slot_sha or old.get('stored') != stored or not old.get('kept_in') or old.get('other_inputs') != others:
        return None
    try:
        kept = _kept_file(runner.root, old['kept_in'], stored)
    except (ValueError, OSError):
        return None
    if kept is None or kept.stat().st_size > 1024 * 1024:
        return None
    data = kept.read_bytes()
    if _sha(data) != old.get('answer_sha256'):
        return None
    _write(checked_path(workspace, stored), data)
    return data


def _expand(runner, state, card, spec):
    from concurrent.futures import ThreadPoolExecutor
    from dsh.contracts import ArtifactBlob
    from .scoped_io import read_scope_io
    from .worker import checked_path, promote_verified
    job_id, room_id = state.job_id, card.room_id
    runner._assert_job_intent(state.job)
    workspace = Path(card.workspace_root).resolve()
    static = read_scope_io(card, state.expected_guards)
    slot_local = spec['slot']
    if slot_local not in static['inputs'] or len(static['outputs']) != 1:
        raise ValueError('The pattern room does not read its list under the slot name, or writes more than one file')
    (local_out, stored_out), = static['outputs'].items()
    list_rel = static['inputs'][slot_local]
    list_path = checked_path(workspace, list_rel)
    if not list_path.is_file():
        raise ValueError('CORD_MISSING_CONTEXT: ' + list_rel)
    list_raw = list_path.read_bytes()
    cap = cap_for(runner.config, spec)
    rooms, none_because, left_out = read_list(list_raw, cap)
    base = str(Path(stored_out).parent)
    if Path(stored_out).name == 'slot':
        raise ValueError('A pattern room cannot write a file named slot')
    others = {local: _sha(checked_path(workspace, rel).read_bytes()) for local, rel in static['inputs'].items()
              if local != slot_local and checked_path(workspace, rel).is_file()}  # what else every made room reads
    alias, role = state.routes[room_id], state.roles[room_id]
    proof = state.proofs.get(room_id) or {}
    runtime_before = runner._observe_runtime(alias, role, 'model', None)  # before the first made room
    runner.log(job_id, {'room_id': room_id, 'event': 'rooms_made', 'pattern': spec.get('board_room'), 'count': len(rooms),
                        'keys': [room['key'] for room in rooms], 'limit': cap, 'list': list_rel, 'list_sha256': _sha(list_raw),
                        'none_because': none_because, 'left_out': len(left_out), 'gate_proof_key': proof.get('proof_key')})
    before, earlier = _earlier(runner, state, card)
    rows = []
    for index, room in enumerate(rooms, 1):
        slot_raw = room['slot'].encode('utf-8')
        slot_rel = f'{base}/made/{room["key"]}/slot/{Path(slot_local).name}'
        stored = f'{base}/made/{room["key"]}/{Path(stored_out).name}'
        _write(checked_path(workspace, slot_rel), slot_raw)
        rows.append({'key': room['key'], 'index': index, 'why': room['why'], 'slot': slot_rel, 'slot_sha256': _sha(slot_raw),
                     'stored': stored, 'state': 'not_run', 'detail': '', 'attempts': [], 'gate_exit_codes': [], 'model': None,
                     'other_inputs': others})

    def one(row):
        old = before.get(row['key'])
        if old is not None:
            data = _taken_over(runner, state, card, old, earlier, row['slot_sha256'], row['stored'], workspace, others)
            if data is not None:
                row.update(state='taken_over', kept_in=old['kept_in'], answer_sha256=_sha(data), answer_bytes=data,
                           first_cleared_in=old.get('first_cleared_in') or earlier,
                           detail=f'TAKEN OVER from {earlier}: cleared there, pattern room and slot unchanged; not run again')
                runner.log(job_id, {'room_id': room_id, 'event': 'made_room_taken_over', 'made_room': row['key'], 'made_index': row['index'],
                                    'from_job': earlier, 'answer_sha256': row['answer_sha256'], 'slot_sha256': row['slot_sha256']})
                return
        ctx = {'job_id': job_id, 'room_id': room_id, 'key': row['key'], 'index': row['index'], 'attempts': [], 'gates': [],
               'scope_io': {'inputs': {local: (row['slot'] if local == slot_local else rel) for local, rel in static['inputs'].items()},
                            'outputs': {local_out: row['stored']}}}
        _LOCAL.made = ctx
        try:
            runner._assert_job_intent(state.job)
            ok, detail = runner.execute_card(
                job_id, card, alias, role, state.expected_guards, mode='model', station_id=None,
                expected_stations=state.expected_stations, board_room_id=state.board_room_map.get(room_id, room_id),
                expected_runtime=state.expected_runtime.get(room_id) if state.purpose == 'use' else None)
        except Exception as exc:  # noqa: BLE001 -- one made room's fault is that room's refusal; the others run to their end
            ok, detail = False, (type(exc).__name__ + ': ' + str(exc))[:1000]
            runner.log(job_id, {'room_id': room_id, 'event': 'blocked', 'reason': detail})
        finally:
            _LOCAL.made = None
        row.update(attempts=[a for a in ctx['attempts'] if a], gate_exit_codes=[g['exit_code'] for g in ctx['gates']],
                   model=next((g['model'] for g in reversed(ctx['gates']) if g.get('model')), None), detail=str(detail)[-600:])
        if ok:
            path = checked_path(workspace, row['stored'])
            data = path.read_bytes()
            kept = next((attempt for attempt in reversed(row['attempts'])
                         if (runner.root / 'jobs' / job_id / room_id / attempt / 'verified' / row['stored']).is_file()), None)
            row.update(state='cleared', answer_sha256=_sha(data), answer_bytes=data, first_cleared_in=job_id,
                       kept_in=str(Path('jobs') / job_id / room_id / kept / 'verified') if kept else None)
        else:
            row['state'] = 'refused'

    if rows:
        with ThreadPoolExecutor(max_workers=min(runner._wave_workers(), len(rows))) as pool:
            list(pool.map(one, rows))
    refused = [row for row in rows if row['state'] != 'cleared' and row['state'] != 'taken_over']
    block = {'board_room': spec.get('board_room'), 'slot_name': slot_local, 'list': list_rel, 'list_sha256': _sha(list_raw),
             'limit': cap, 'made': len(rows), 'cleared': sum(row['state'] == 'cleared' for row in rows),
             'taken_over': sum(row['state'] == 'taken_over' for row in rows), 'refused': len(refused),
             'none_because': none_because, 'left_out': left_out, 'continue_from': earlier,
             'gate_proof': {'proof_key': proof.get('proof_key'), 'probes': len(proof.get('probes') or []), 'reused': proof.get('reused')},
             'executor': {'model_route': alias, 'role': role},
             'rooms': [{key: value for key, value in row.items() if key != 'answer_bytes'} for row in rows]}
    if refused:
        block['collected'] = None
        _ledger(runner, state, room_id, block)
        if refused[0]['attempts']:  # the newest try of this room is the one a report about the refusal should read
            try:
                import os
                os.utime(runner.root / 'jobs' / job_id / room_id / refused[0]['attempts'][-1])
            except OSError:
                pass
        named = ', '.join(row['key'] for row in refused[:8])
        return False, (f'MADE ROOMS: {len(refused)} of {len(rows)} made rooms refused ({named}); the others ran to their end. '
                       f'First refused, {refused[0]["key"]}: {refused[0]["detail"]}')[:1000]
    data = collected(local_out, rows, none_because, left_out)
    attempt = runner.root / 'jobs' / job_id / room_id / uuid.uuid4().hex
    attempt.mkdir(parents=True)
    runtime_after = runner._observe_runtime(alias, role, 'model', None)  # after the last one
    if (runtime_before and runtime_after and runtime_before.get('schema') and runtime_after.get('schema')
            and runtime_before != runtime_after):
        raise ValueError('Runtime authority changed during room execution; retest this executor version')
    promote_verified([ArtifactBlob.from_bytes(stored_out, data)], workspace, attempt)
    block['collected'] = {'stored': stored_out, 'sha256': _sha(data), 'kept_in': str(attempt.relative_to(runner.root) / 'verified')}
    _ledger(runner, state, room_id, block)
    fresh = [row for row in rows if row['state'] == 'cleared']
    if (fresh and len(fresh) == len(rows) and all(row['gate_exit_codes'] == [0] for row in rows)
            and len({row['model'] for row in rows}) == 1):
        # The pattern room's own record for this run: every made room opened the pattern room's own sealed gate.
        # It names each of those receipts. Not written when a made room was taken over or none was made: then no
        # gate of this pattern ran in this job, and a Test does not count it as tested. The same when a made room
        # needed a second try or a bigger model: the record would name one executor for a mixed run.
        inputs = {local: _sha(checked_path(workspace, rel).read_bytes()) for local, rel in static['inputs'].items()}
        receipt = {'room_id': room_id, 'event': 'gate_completed', 'stage': 'acceptance', 'exit_code': 0,
                   'stdout': f'MADE ROOMS: the gate of this pattern opened for each of its {len(rows)} made rooms', 'stderr': '',
                   'model': fresh[-1]['model'], 'input_hashes': inputs,
                   'gate_hashes': {key: value for key, value in state.expected_guards.items() if key.startswith(room_id + ':')},
                   'artifact_hashes': {local_out: _sha(data)}, 'scope_io': static,
                   'runtime_identity_before': runtime_before, 'runtime_identity_after': runtime_after,
                   'stored_artifact_hashes': {stored_out: _sha(data)}, 'summary_of_made_rooms': True,
                   'made_rooms': [{'key': row['key'], 'attempt_id': row['attempts'][-1], 'answer_sha256': row['answer_sha256']} for row in rows]}
        (attempt / 'gate-receipt.json').write_text(json.dumps(receipt, indent=2))
        runner.log(job_id, receipt)
    runner.log(job_id, {'room_id': room_id, 'event': 'made_rooms_collected', 'count': len(rows), 'taken_over': block['taken_over'],
                        'stored': stored_out, 'sha256': _sha(data), 'attempt_id': attempt.name})
    if not rows:
        return True, 'No room was made (' + none_because.strip()[:200] + '); the collected file says so and was promoted'
    return True, f'Offline gates passed for each of {len(rows)} made rooms; their answers collected and promoted with rollback'


def _ledger(runner, state, room_id, block):
    path = runner.root / 'jobs' / state.job_id / LEDGER
    with _LEDGER_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            ledger = json.loads(path.read_text())
        except (OSError, ValueError):
            ledger = {'schema': 'made-rooms-v1', 'job_id': state.job_id, 'purpose': state.purpose, 'patterns': {}}
        ledger['patterns'][room_id] = block
        ledger['written'] = time.time()
        _write(path, json.dumps(ledger, indent=1).encode('utf-8'))
