"""Answers choose which rooms are entered. Off unless the owner's setting `rooms_entered_by_script` is true.

Owner, 2026-11-29: "dungeons have rooms that don't get used you know." "the answers affect the next rooms based
on the answers... essentially turn the script into the room choices down the road dynamically. essentially the
rooms become algorithmically filled like a script". 25 Nov: "an ever branching decision web where after every
room there is a next logical room". Same evening: "you understand that the whole dungeon should be every module
connected together right?"

A dungeon holds more rooms than any one run enters. Until now the engine entered every room: a numbered room
with no item still ran (a script wrote an answer for it, a sealed step and a gate ran on that answer).

What a module declares
----------------------
A CHOOSING SCRIPT: an ordinary script room that reads the answers so far and writes a choice file

    {"enter":       [{"room": "<room id>", "why": "<reason>"}, ...],
     "not_entered": [{"room": "<room id>", "why": "<reason>"}, ...],
     "no_room_for": [...]}                 optional: items the module has no room for; carried into the record

and, on every room whose entry that script decides, the field

    "entered_by": {"room": "<the choosing script's room id>", "file": "<its choice file>"}

plus that script among the room's depends_on, so it runs first. The rooms stay in the module exactly as they
are: same page, same lock, same kit. Room ids are the dungeon's own, so a choice can reach rooms of any level
of the same dungeon.

What the engine does
--------------------
A chosen room is entered and runs as it always did. A room the script does not choose is NOT ENTERED: no model
is asked, no script runs, no sealed step and no gate. The engine writes a marker at each of its output paths
(first line NOT-ENTERED, then the reason), so a later script can tell "not entered" from an answer, and the run
goes on. Nothing is removed from the module.

Rules, and where each one is held
---------------------------------
- A script chooses only among rooms that exist and that name it: a room it does not govern, an unknown room, a
  room listed twice or in both lists, a governed room it does not mention, a missing reason: the choice is not
  valid and every room it governs is refused (nothing is entered on a guess, nothing is left out silently).
- Recorded: jobs/<job>/rooms-entered.json holds each choice (which rooms were entered, which were not, each
  with its reason, and what there was no room for); every room gets an event (room_entered, room_not_entered).
- An entered room keeps its own gate, untouched. A room that was not entered has no answer, so nothing claims
  a gate for it: a Test does not write a report for it (room_qualification), and normal use still needs a
  report for every room, so a room no Test has entered keeps the module from normal use until one has.
- Unobstructed rooms and start at the failed room: unchanged. A not-entered room counts as done for the run;
  its marker is kept like any output, so a continued run takes it over.

Not built: a choice that hands a room its text directly (today what a room is handed is what the module's own
script rooms write, and the choice decides which of those are entered); a room entered more than once when
there are more items than rooms (see made_rooms.py: built, the owner's decision pending); a whole level left
unentered (its exit rooms would find markers; not tried).
"""
import hashlib
import json
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

SETTING = 'rooms_entered_by_script'
LEDGER = 'rooms-entered.json'
MARKER = 'NOT-ENTERED'
_LEDGER_LOCK = threading.Lock()


def on(config):
    return config.get(SETTING) is True


# ---- when a level is compiled -------------------------------------------------------------------------------
def compile_choice(compiler, room, requires):
    """level_compiler.prepare: note which script decides this room's entry."""
    from .level_compiler import storage_path
    name = str(room.get('label') or room.get('id'))
    spec = room['entered_by']
    if not isinstance(spec, dict) or set(spec) != {'room', 'file'} or not all(isinstance(spec[key], str) for key in spec):
        raise ValueError(name + ': entered_by needs "room" (the choosing script) and "file" (its choice file)')
    chooser = compiler.rooms.get(spec['room'])
    if chooser is None or not chooser.get('station_id') or spec['file'] not in (chooser.get('outputs') or []):
        raise ValueError(name + ': entered_by must name a script room of this dungeon and a file it writes')
    if chooser.get('entered_by') is not None:
        raise ValueError(name + ': the script that chooses rooms cannot itself be a room that is chosen')
    if spec['room'] not in requires:
        raise ValueError(name + ': list the choosing script (' + spec['room'] + ') in depends_on so it runs first')
    compiler.__dict__.setdefault('entered', {})[room['id']] = {'chooser': spec['room'], 'choice': storage_path(spec['room'], spec['file'])}


def draft_choices(config, entered, order):
    """compile_level_board: {card room id: its choosing script and choice file}. Refused when the setting is off."""
    if not on(config):
        raise ValueError('This level has rooms that a script decides whether to enter (' + ', '.join(sorted(entered)[:6])
                         + (', ...' if len(entered) > 6 else '') + '). Turn on the setting rooms_entered_by_script to run it.')
    return {f'room_{index:02d}': {**entered[rid], 'board_room': rid} for index, rid in enumerate(order, 1) if rid in entered}


# ---- the choice a script wrote ------------------------------------------------------------------------------
def read_choice(raw, governed):
    """{room: (entered?, why)} for exactly the governed rooms, and what there was no room for. Anything wrong
    refuses the whole choice."""
    if len(raw) > 256 * 1024:
        raise ValueError('The choice of rooms is larger than 256 KiB')
    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise ValueError('The choice of rooms is not JSON') from None
    if (not isinstance(data, dict) or set(data) - {'enter', 'not_entered', 'no_room_for'} or not {'enter', 'not_entered'} <= set(data)
            or not isinstance(data['enter'], list) or not isinstance(data['not_entered'], list)):
        raise ValueError('The choice of rooms must be {"enter": [...], "not_entered": [...]} with, at most, "no_room_for"')
    decided = {}
    for entered, rows in ((True, data['enter']), (False, data['not_entered'])):
        for row in rows:
            if not isinstance(row, dict) or set(row) != {'room', 'why'} or not isinstance(row['room'], str):
                raise ValueError('Each chosen room is {"room": ..., "why": ...} and can name nothing else')
            if not isinstance(row['why'], str) or not row['why'].strip() or len(row['why']) > 400:
                raise ValueError('The room ' + row['room'][:60] + ' is listed without a reason of 1 to 400 characters')
            if row['room'] not in governed:
                raise ValueError('The choice names a room this script does not decide: ' + row['room'][:60])
            if row['room'] in decided:
                raise ValueError('The choice lists a room twice: ' + row['room'])
            decided[row['room']] = (entered, row['why'].strip())
    missing = sorted(set(governed) - set(decided))
    if missing:
        raise ValueError('The choice says nothing about ' + ', '.join(missing[:8]) + ': every room is entered or not entered, with its reason')
    no_room_for = data.get('no_room_for', [])
    if not isinstance(no_room_for, list) or len(no_room_for) > 1024:
        raise ValueError('"no_room_for" is a list')
    return decided, no_room_for


# ---- before the rooms start ---------------------------------------------------------------------------------
def _states(runner):
    return runner.__dict__.setdefault('_rooms_entered', {})


def begin(runner, job, cards):
    states = _states(runner)
    states.pop(job.job_id, None)
    metadata = job.payload.get('metadata') or {}
    choices = (metadata.get('admission') or {}).get('room_choices') or {}
    if not choices:
        return None
    if not on(runner.config):
        raise ValueError('This job has rooms a script decides whether to enter and the setting rooms_entered_by_script is off')
    known = {card.room_id for card in cards}
    if set(choices) - known:
        raise ValueError('A chosen room is not a room of this job')
    state = SimpleNamespace(job_id=job.job_id, choices=dict(choices), purpose=metadata.get('execution_purpose'), read={},
                            lock=threading.Lock(), by_id={card.room_id: card for card in cards})
    states[job.job_id] = state
    return SimpleNamespace(wrap=lambda execute: _wrap(runner, state, execute))


def finish(runner, job):
    _states(runner).pop(job.job_id, None)


def _decision(runner, state, card, spec):
    from .worker import checked_path
    with state.lock:
        kept = state.read.get(spec['choice'])
        if kept is None:
            governed = {other['board_room']: room_id for room_id, other in state.choices.items() if other['choice'] == spec['choice']}
            try:
                path = checked_path(Path(card.workspace_root).resolve(), spec['choice'])
                if not path.is_file():
                    raise ValueError('CORD_MISSING_CONTEXT: ' + spec['choice'])
                raw = path.read_bytes()
                if raw.startswith(MARKER.encode()):
                    raise ValueError('The script that chooses these rooms was itself not entered')
                decided, no_room_for = read_choice(raw, governed)
                kept = {'decided': decided, 'error': None}
                _ledger(runner, state, spec, {
                    'chooser': spec['chooser'], 'choice_sha256': hashlib.sha256(raw).hexdigest(),
                    'entered': [{'room': room, 'card': governed[room], 'why': why} for room, (entered, why) in decided.items() if entered],
                    'not_entered': [{'room': room, 'card': governed[room], 'why': why} for room, (entered, why) in decided.items() if not entered],
                    'no_room_for': no_room_for})
                runner.log(state.job_id, {'event': 'rooms_chosen', 'chooser': spec['chooser'], 'choice': spec['choice'],
                                          'entered': sum(1 for entered, _why in decided.values() if entered),
                                          'not_entered': sum(1 for entered, _why in decided.values() if not entered),
                                          'no_room_for': len(no_room_for)})
            except (ValueError, OSError) as error:
                kept = {'decided': None, 'error': str(error)[:600]}
            state.read[spec['choice']] = kept
    if kept['error']:
        raise ValueError('The choice of rooms by ' + spec['chooser'] + ' is not valid, so no room it decides is entered: ' + kept['error'])
    return kept['decided'][spec['board_room']]


def _wrap(runner, state, execute):
    def run(card):
        spec = state.choices.get(card.room_id)
        if spec is None:
            return execute(card)
        try:
            entered, why = _decision(runner, state, card, spec)
            if not entered:
                return _not_entered(runner, state, card, spec, why)
        except (ValueError, OSError, KeyError) as exc:
            runner.log(state.job_id, {'room_id': card.room_id, 'event': 'blocked', 'reason': str(exc)[:1000]})
            return False, str(exc)[:1000]
        runner.log(state.job_id, {'room_id': card.room_id, 'event': 'room_entered', 'chooser': spec['chooser'], 'why': why})
        return execute(card)
    return run


def _not_entered(runner, state, card, spec, why):
    """No model, no script, no sealed step, no gate. A marker at each output path says so and is kept like an output."""
    from dsh.contracts import ArtifactBlob
    from .worker import promote_verified
    data = (MARKER + '\n' + why + '\n').encode('utf-8')
    attempt = runner.root / 'jobs' / state.job_id / card.room_id / uuid.uuid4().hex
    attempt.mkdir(parents=True)
    blobs = [ArtifactBlob.from_bytes(path, data) for path in card.declared_loot]
    promote_verified(blobs, Path(card.workspace_root).resolve(), attempt)
    runner.log(state.job_id, {'room_id': card.room_id, 'event': 'room_not_entered', 'chooser': spec['chooser'], 'why': why,
                              'marker_sha256': hashlib.sha256(data).hexdigest(), 'paths': list(card.declared_loot), 'attempt_id': attempt.name})
    return True, 'NOT ENTERED (no model, no script, no gate): ' + why


def _ledger(runner, state, spec, block):
    path = runner.root / 'jobs' / state.job_id / LEDGER
    with _LEDGER_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            ledger = json.loads(path.read_text())
        except (OSError, ValueError):
            ledger = {'schema': 'rooms-entered-v1', 'job_id': state.job_id, 'purpose': state.purpose, 'choices': {}}
        ledger['choices'][spec['choice']] = block
        ledger['written'] = time.time()
        temp = path.with_suffix('.new')
        temp.write_text(json.dumps(ledger, indent=1))
        temp.replace(path)
