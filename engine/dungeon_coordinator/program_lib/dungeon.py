"""A module written as a Python program. Rooms are calls; calling them builds THE MAP, and the map is what runs.

Owner, 2026-11-30: "Just the idea of a programming language defining this whole thing. You have the hot rooms and
the gates and everything else. The current pathfinding logic. I think it all still works"; "the mapping and
graphing are all still important"; "I wanted this engine to run python programs next".

    from dungeon import Module, lock

    m = Module('memo', label='Memo from notes', what_for='Writes a memo from your notes.')
    with m.quest('Know the notes'):
        m.script('A_number', 'writing-number-notes', reads=['in/source-notes.md'], writes='out/notes.md',
                 gate=[lock('regex_match', {'pattern': r'(?m)^N1: \\S'})])
        m.decide('B_main_point', 'Which one piece says the main thing?', reads=['in/task.txt', 'out/notes-store.json'],
                 writes='out/thesis.json', gate=[lock('json_pieces_match_store', {...})], model='local')
    with m.quest('Plan'):
        for n in range(1, 15):                      # fourteen rooms are one loop
            m.script(f'B_slot_{n:02d}', f'writing-slot-{n:02d}', reads=[...], writes=f'out/slot-{n:02d}.md', gate=[...])

    m.module()      -> the module file the engine reads (rooms, doors, quests, gates): the map
    m.check()       -> the reasons this program is refused, in plain sentences (empty when it is sound)

What the program does NOT say: where a room waits (the doors are worked out from who writes what each room reads),
and nothing about how it is run. Rules held by check(), each a sentence:
  - a decision with no gate; a gate on a file the room does not write
  - a room reading a file that nothing before it writes and that is not a start (in/...)
  - two rooms writing the same file; two rooms with one id
  - a quest whose last room has no gate
This file has no engine import: a program can be written, checked and turned into a map anywhere."""
from contextlib import contextmanager


def lock(kind, expected, path=None):
    """One lock of a gate. `path` defaults to the file the room writes."""
    return {'kind': kind, 'expected': expected, **({'path': path} if path else {})}


class Module:
    def __init__(self, module_id, label='', what_for='', **top):
        self.module_id, self.label, self.what_for, self.top = module_id, label, what_for, dict(top)
        self.rooms, self._quest = [], ''

    @contextmanager
    def quest(self, name):
        before, self._quest = self._quest, name
        try:
            yield self
        finally:
            self._quest = before

    def _room(self, room_id, reads, writes, gate, after, extra, **fields):
        writes = [writes] if isinstance(writes, str) else list(writes or [])
        checks = [{'path': one.get('path') or (writes[0] if writes else ''), 'kind': one['kind'], 'expected': one['expected']} for one in gate or []]
        room = {'id': room_id, 'inputs': list(reads or []), 'outputs': writes, **({} if gate is None else {'checks': checks}),
                **({'quest': self._quest} if self._quest else {}), **fields}
        room['_after'] = None if after is None else list(after)
        room.update(extra or {})
        self.rooms.append(room)
        return room_id

    def script(self, room_id, station, reads=(), writes=(), gate=(), after=None, **extra):
        """A script room: exact, no model. `station` is the script's name in the script library."""
        return self._room(room_id, reads, writes, gate, after, extra, station_id=station)

    def decide(self, room_id, question, reads=(), writes=(), gate=(), model=None, after=None, **extra):
        """A decision room: a model answers one closed question. Always gated."""
        return self._room(room_id, reads, writes, gate, after, extra, mission=question, **({'model': model} if model else {}))

    # ---- the map
    def doors(self):
        """Which room each room waits for, worked out from who writes what it reads: {room id: ["writer.path"]}."""
        writer = {}
        for room in self.rooms:
            for path in room['outputs']:
                writer.setdefault(path, room['id'])
        found = {}
        for room in self.rooms:
            if room['_after'] is not None:
                found[room['id']] = list(room['_after'])
            else:
                found[room['id']] = [f'{writer[path]}.{path}' for path in room['inputs'] if path in writer and writer[path] != room['id']]
        return found

    def module(self):
        """The module file the engine reads."""
        doors = self.doors()
        rooms = []
        for room in self.rooms:
            out = {key: value for key, value in room.items() if key != '_after'}
            out['depends_on'] = doors[room['id']]
            rooms.append(out)
        return {'dungeon_id': self.module_id, 'label': self.label, **({} if self.what_for is None else {'what_for': self.what_for}), **self.top, 'rooms': rooms}

    def check(self):
        """Why this program is refused; an empty list when it is sound."""
        said, seen, written = [], set(), {}
        for room in self.rooms:
            name = room['id']
            if name in seen:
                said.append(f'two rooms are called {name}')
            seen.add(name)
            if not room.get('station_id') and not room.get('checks'):
                said.append(f'{name} is a decision with no gate')
            for check in room.get('checks') or []:
                if check['path'] not in room['outputs']:
                    said.append(f"{name} has a lock on {check['path']}, which it does not write")
            for path in room['inputs']:
                if path not in written and not path.startswith('in/'):
                    said.append(f'{name} reads {path}, which no room before it writes')
            for path in room['outputs']:
                if path in written:
                    said.append(f'{name} and {written[path]} both write {path}')
                written[path] = name
        last = {}
        for room in self.rooms:
            if room.get('quest'):
                last[room['quest']] = room
        for quest, room in last.items():
            if not room.get('checks'):
                said.append(f'the quest "{quest}" ends in {room["id"]}, which has no gate')
        return said


# =============================================================================================================
# The calling form (added 2026-11-30). Owner's sketch: `@room(name, input_type, output_type)`; calling the
# function hands the room ONLY its explicit input, crosses the sandbox boundary, and builds a strict typed output.
#
#     from dataclasses import dataclass
#     from dungeon import room, lock, starter
#
#     @dataclass(frozen=True)
#     class Notes:   text: str
#     @dataclass(frozen=True)
#     class Numbered: lines: str
#
#     @room('number_notes', Notes, Numbered, script='writing-number-notes',
#           reads={'text': 'in/source-notes.md'}, writes={'lines': 'out/notes.md'},
#           gate=[lock('regex_match', {'pattern': r'(?m)^N1: \S'})])
#     def number_notes(notes): ...
#
#     numbered = number_notes(Notes(starter('in/source-notes.md')))   # the room runs HERE, in its sandbox
#     if not numbered:                                               # a refused room is a result, not a crash
#         print('refused:', numbered.said)
#
# Each call is one room run by the engine on its normal path: its own sandbox, its own gate, the level store,
# the ledger and the fingerprints. Python's own `if` and `for` choose what runs next. The program is handed to
# the engine (door POST /api/programs/run, tool program_run); the engine starts it and answers its calls.
# This part still has no engine import: a call is one HTTP request to the engine that started the program.
import dataclasses as _dc
import hashlib as _hashlib
import json as _json
import os as _os
import typing as _typing

_JSON_NAME = {str: 'string', bool: 'boolean', int: 'integer', float: 'number', list: 'array', dict: 'object'}
ROOMS = {}          # every room this program declared with @room, by name
_SEEN = {}          # fingerprint of a value a room handed back -> "call number:room.field" (so doors can be drawn)


class Refused:
    """What a call hands back when the room was refused. It is false in an `if`.
    .room  the room;  .said  what the check said;  .tries  what each try on the ladder said (first ask,
    second ask with what the check said, player 2);  .job_id  the engine run that holds the records."""

    def __init__(self, room_name, said, job_id=None, tries=(), by='gate'):
        self.room, self.said, self.job_id, self.tries, self.by = room_name, said, job_id, list(tries), by

    def __bool__(self):
        return False

    def __repr__(self):
        return f'Refused({self.room!r}, by {self.by}: {self.said[:160]!r})'


def _fields(kind):
    if not (_dc.is_dataclass(kind) and isinstance(kind, type) and kind.__dataclass_params__.frozen):
        raise TypeError(f'{getattr(kind, "__name__", kind)!r} must be a frozen dataclass (@dataclass(frozen=True))')
    hints = _typing.get_type_hints(kind)
    found = {}
    for field in _dc.fields(kind):
        base = _typing.get_origin(hints[field.name]) or hints[field.name]
        if base not in _JSON_NAME:
            raise TypeError(f'{kind.__name__}.{field.name}: a field is str, int, float, bool, list or dict')
        found[field.name] = base
    return found


def _fits(value, base):
    if base is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if base is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, base)


def _as_text(value):
    return value if isinstance(value, str) else _json.dumps(value, ensure_ascii=False, sort_keys=True)


def _mark(value):
    return _hashlib.sha256(_as_text(value).encode('utf-8')).hexdigest()


def starter(path):
    """A file the program was started with (the `files` given to the door), as text."""
    folder = _os.environ.get('DUNGEON_FILES')
    if not folder:
        raise RuntimeError('this program reads starter files: hand it to the engine (door /api/programs/run, tool program_run)')
    with open(_os.path.join(folder, path), encoding='utf-8') as handle:
        return handle.read()


def starters():
    """Every file the program was started with: {path: text}."""
    folder = _os.environ.get('DUNGEON_FILES')
    found = {}
    if folder:
        for base, _dirs, names in _os.walk(folder):
            for name in names:
                full = _os.path.join(base, name)
                with open(full, encoding='utf-8') as handle:
                    found[_os.path.relpath(full, folder).replace(_os.sep, '/')] = handle.read()
    return found


def request_text():
    """The request the program was started with."""
    return _os.environ.get('DUNGEON_REQUEST', '')


def call_room(spec, files, came_from=None, timeout=3600, name=None):
    """Run one room now. `spec` is a room as Module writes it; `files` {the room's input path: text}.
    Returns the engine's answer: {'state': 'CLEARED', 'files': {...}, 'job_id': ...} or a refusal."""
    what = {'rooms': spec, 'name': name or 'group'} if isinstance(spec, list) else {'room': spec}
    return _ask({**what, 'files': files, 'came_from': came_from or {}}, timeout)


def open_run():
    """True when the engine runs this program as ONE open run (its setting python_programs_open_run): every call
    feeds its rooms into the same run, a wave is separate calls sent together, and a refused room of a wave or a
    group is that room's refusal only."""
    return _os.environ.get('DUNGEON_OPEN_RUN') == '1'


def _ask(what, timeout=3600):
    import urllib.error
    import urllib.request
    engine, run = _os.environ.get('DUNGEON_ENGINE'), _os.environ.get('DUNGEON_RUN')
    if not engine or not run:
        raise RuntimeError('this program runs rooms: hand it to the engine (door /api/programs/run, tool program_run)')
    body = _json.dumps({'run_id': run, 'token': _os.environ.get('DUNGEON_TOKEN', ''), **what}).encode('utf-8')
    asked = urllib.request.Request(engine + '/api/programs/call', data=body, method='POST',
                                   headers={'Content-Type': 'application/json', 'X-Dungeon-Request': '1'})
    try:
        with urllib.request.urlopen(asked, timeout=timeout) as answer:
            return _json.loads(answer.read())
    except urllib.error.HTTPError as error:
        try:
            said = _json.loads(error.read()).get('error')
        except ValueError:
            said = f'the engine answered {error.code}'
        return {'state': 'HELD', 'said': str(said), 'files': {}}


def room(name, input_type, output_type, *, script=None, question=None, reads=None, writes=None, gate=(), model=None, **extra):
    """A room as a typed call. One of `script` (a script in the script library) or `question` (one closed
    question a model answers; the decorated function's docstring when not given).
    reads  {input field: the file the room reads it from}; left out, the whole input is one file in/input.json.
    writes {output field: the file the room writes it to}; left out, the room writes out/answer.json whose
           keys are the output fields, and the gate checks their types inside the sandbox.
    The call returns an `output_type`, or a Refused."""
    takes, gives = _fields(input_type), _fields(output_type)
    if reads is not None and set(reads) != set(takes):
        raise TypeError(f'{name}: reads must name every field of {input_type.__name__} and nothing else')
    if writes is not None and set(writes) != set(gives):
        raise TypeError(f'{name}: writes must name every field of {output_type.__name__} and nothing else')

    def wrap(function):
        asks = question or (function.__doc__ or '').strip()
        if bool(script) == bool(asks):
            raise TypeError(f'{name}: give a script or a question (not both, not neither)')
        if not script and not gate and writes is not None:
            raise TypeError(f'{name} is a decision with no gate')
        ins = sorted(set(reads.values())) if reads is not None else ['in/input.json']
        outs = list(writes.values()) if writes is not None else ['out/answer.json']
        checks = [{'path': one.get('path') or outs[0], 'kind': one['kind'], 'expected': one['expected']} for one in gate]
        if writes is None:
            checks.append({'path': 'out/answer.json', 'kind': 'json_type_map',
                              'expected': {field: _JSON_NAME[base] for field, base in gives.items()}})
        # the engine takes one check per file as the room's gate; further locks on the same file go beside it
        first, more = {}, []
        for one in checks:
            if one['path'] in first:
                more.append({'id': f"{name.replace('_', '-').lower()}-lock-{len(more) + 2}", 'check': one})
            else:
                first[one['path']] = one
        checks = list(first.values())
        if more:
            extra.setdefault('constraints', []).extend(more)
        spec = {'id': name, 'inputs': ins, 'outputs': outs, 'checks': checks, 'depends_on': [],
                'input_type': input_type.__name__, 'output_type': output_type.__name__,
                **({'station_id': script} if script else {'mission': asks}), **({'model': model} if model else {}), **extra}

        def hand(value):
            if not isinstance(value, input_type):
                raise TypeError(f'{name} takes a {input_type.__name__}, not a {type(value).__name__}')
            for field, base in takes.items():
                if not _fits(getattr(value, field), base):
                    raise TypeError(f'{name}: {input_type.__name__}.{field} must be {base.__name__}')
            if reads is not None:
                files = {reads[field]: _as_text(getattr(value, field)) for field in takes}
            else:
                files = {'in/input.json': _json.dumps(_dc.asdict(value), ensure_ascii=False, sort_keys=True)}
            came = {field: _SEEN[_mark(getattr(value, field))] for field in takes if _mark(getattr(value, field)) in _SEEN}
            return files, came

        def build(wrote, job_id, number, names=None):
            names = names or {}
            try:
                if writes is not None:
                    raw = {field: wrote[names.get(path, path)] for field, path in writes.items()}
                    built = {field: (text if gives[field] is str else _json.loads(text)) for field, text in raw.items()}
                else:
                    built = _json.loads(wrote[names.get('out/answer.json', 'out/answer.json')])
                    if not isinstance(built, dict) or set(built) != set(gives):
                        raise ValueError(f'the answer has the keys {sorted(built) if isinstance(built, dict) else type(built).__name__}, {output_type.__name__} has {sorted(gives)}')
                for field, base in gives.items():
                    if not _fits(built[field], base):
                        raise ValueError(f'{output_type.__name__}.{field} must be {base.__name__}')
                result = output_type(**built)
            except (KeyError, ValueError, TypeError) as error:
                return Refused(name, f'the output does not fit {output_type.__name__}: {error}', job_id, by='the typed boundary')
            for field in gives:
                _SEEN.setdefault(_mark(getattr(result, field)), f'{number}:{name}.{field}')
            return result

        def call(value):
            files, came = hand(value)
            answer = call_room(spec, files, came)
            if answer.get('state') != 'CLEARED':
                return Refused(name, str(answer.get('said') or answer.get('state')), answer.get('job_id'), answer.get('tries') or ())
            return build(answer['files'], answer.get('job_id'), answer.get('n'))

        def later(value):
            """This call, not run yet: for wave([...])."""
            files, came = hand(value)
            return _Later(name, spec, files, build, came)

        call.later = later
        call.map = lambda values: wave([later(value) for value in values])
        call.room, call.__name__, call.__doc__ = spec, name, function.__doc__
        ROOMS[name] = spec
        return call
    return wrap


class _Later:
    """One room call that has not run yet (made by room_function.later(value))."""

    def __init__(self, name, spec, files, build, came=None):
        self.name, self.spec, self.files, self.build, self.came = name, spec, files, build, came or {}


def wave(calls):
    """Several independent room calls sent together and run side by side, each room in its own sandbox with its
    own gate and records. `calls` is a list of room_function.later(value). Returns the results in the same order
    (each the room's output type, or a Refused).
    In an open run (see open_run()) every room keeps its own file names and its own files, a transform may be in
    a wave any number of times, and a refused room is that room's refusal only: the others hand back their results.
    Without the open run a wave is ONE engine run that is all or nothing, each room reads and writes renamed files
    (in/w03-input.json, out/w03-answer.json), and transforms go in a wave only when they are different scripts."""
    calls = list(calls)
    if not calls:
        return []
    if open_run():
        answer = _ask({'wave': [{'room': later.spec, 'files': later.files, 'came_from': later.came} for later in calls],
                       'name': f'wave of {len(calls)}'})
        results = list(answer.get('results') or [])
        results += [{'state': answer.get('state'), 'said': answer.get('said')}] * (len(calls) - len(results))
        return [later.build(one.get('files') or {}, answer.get('job_id'), answer.get('n')) if one.get('state') == 'CLEARED'
                else Refused(later.name, str(one.get('said') or answer.get('said') or one.get('state')), answer.get('job_id'), one.get('tries') or ())
                for later, one in zip(calls, results)]
    specs, files, renamed = [], {}, []
    for index, later in enumerate(calls, 1):
        tag = f'w{index:02d}'
        spec = dict(later.spec)
        if spec.get('station_id'):
            names = {}
        else:
            names = {path: f"{path.split('/', 1)[0]}/{tag}-{path.split('/', 1)[1].replace('/', '-')}" for path in list(spec['inputs']) + list(spec['outputs'])
                     if path != 'in/task.txt'}
            text = _json.dumps({key: spec[key] for key in ('mission', 'checks', 'constraints', 'instructions') if key in spec})
            for old, new in names.items():
                text = text.replace(old, new)
            spec.update(_json.loads(text))
        spec.update(id=f"{later.name}__{tag}", inputs=[names.get(path, path) for path in spec['inputs']], outputs=[names.get(path, path) for path in spec['outputs']])
        for path, body in later.files.items():
            target = names.get(path, path)
            if target in files and files[target] != body:
                raise TypeError(f'{later.name}: two rooms of one wave read {target} with different contents; a transform reads fixed file names, so call it on its own')
            files[target] = body
        specs.append(spec)
        renamed.append(names)
    answer = call_room(specs, files, name=f'wave of {len(specs)}')
    if answer.get('state') != 'CLEARED':
        rooms = ', '.join(answer.get('refused_rooms') or [])
        said = str(answer.get('said') or answer.get('state')) + (f' (refused: {rooms})' if rooms else '')
        return [Refused(later.name, said, answer.get('job_id'), answer.get('tries') or ()) for later in calls]
    return [later.build(answer['files'], answer.get('job_id'), answer.get('n'), names) for later, names in zip(calls, renamed)]


def run_rooms(name, specs, files):
    """Rooms that belong together (a quest, a level, a known module) as ONE engine run: one admission, the rooms
    side by side in waves as in any module, every room in its sandbox with its gate, one database and one ledger
    for the group. `files` holds what the group reads and does not write itself.
    Returns ({path: text} the group wrote, None) or (what cleared, the Refused). In an open run a refused room
    holds back only the rooms that read from it, so "what cleared" is every other room's output; without the open
    run a refused group hands back nothing."""
    writes = {path for spec in specs for path in spec['outputs']}
    needs = {path for spec in specs for path in spec['inputs'] if path not in writes}
    answer = call_room(list(specs), {path: files[path] for path in needs if path in files}, name=name)
    if answer.get('state') != 'CLEARED':
        rooms = ', '.join(answer.get('refused_rooms') or [])
        said = str(answer.get('said') or answer.get('state')) + (f' (refused: {rooms})' if rooms else '')
        return dict(answer.get('files') or {}), Refused(name, said, answer.get('job_id'), answer.get('tries') or ())
    return answer['files'], None


def quests_of(module):
    """The quests of a declared Module in order: [(quest name, [rooms])]. A room in no quest stands alone."""
    found = []
    for spec in module.module()['rooms']:
        name = spec.get('quest') or spec['id']
        if found and found[-1][0] == name and spec.get('quest'):
            found[-1][1].append(spec)
        else:
            found.append((name, [spec]))
    return found


def run_quest(module, quest, files):
    """One quest of a declared Module as one engine run."""
    specs = [spec for name, group in quests_of(module) if name == quest for spec in group]
    if not specs:
        raise KeyError(f'{module.module_id} has no quest called {quest!r}')
    return run_rooms(quest, specs, files)


def run_module(module, files):
    """A whole declared Module (a known module or level) as one engine run."""
    return run_rooms(module.label or module.module_id, module.module()['rooms'], files)


def _call_again(spec, files, writers, asks):
    """One room as its own call. When a transform that checks a model's work refuses it, the model rooms it reads
    are called again (a fresh answer) and the transform is called again on what they wrote, up to `asks` times.
    Every try is its own room in the run, with its own gate and records; the refused tries stay on record.
    `writers`: [(model room spec, its files)] for the files this room reads. Returns (answer, {path: text} rewritten)."""
    answer, fresh = call_room(spec, files), {}
    while answer.get('state') != 'CLEARED' and asks > 0 and spec.get('station_id') and writers:
        asks -= 1
        for other, theirs in writers:
            again = call_room(other, theirs)
            if again.get('state') == 'CLEARED':
                fresh.update(again.get('files') or {})
        if not fresh:
            break
        answer = call_room(spec, {**files, **{path: text for path, text in fresh.items() if path in files}})
    return answer, (fresh if answer.get('state') == 'CLEARED' else {})


def _model_writers(spec, specs, have):
    """The model rooms that wrote what this room reads, each with the files it reads."""
    by_output = {path: other for other in specs for path in other['outputs']}
    found = []
    for path in spec['inputs']:
        other = by_output.get(path)
        if other is not None and not other.get('station_id') and other is not spec and all(other is not seen for seen, _f in found):
            found.append((other, {name: have[name] for name in other['inputs'] if name in have}))
    return found


def walk(module, files, by='quest', stop_at_refusal=True, side_by_side=None, second_asks=2):
    """A declared Module run from a program, handed only what each part reads.
    by='quest' (the usual way): each quest is one call; between quests the program holds the files and may decide
    anything. by='room': every room its own call. by='module': the whole module in one call.
    side_by_side (by='room' only): how many rooms may be called at the same time. Left out: in an open run, every
    room whose inputs are there is called at once (as many as the engine says it takes), else one after another.
    1: always one after another, in the module's order.
    second_asks (by='room' only): when a transform that checks a model's work refuses it, how many times the model
    rooms it reads are asked again before the refusal stands (2; 0: never).
    Returns ({path: text} of everything written, None) or (what was written so far, the first Refused)."""
    have = dict(files)
    if by == 'room':
        if side_by_side is None:
            side_by_side = int(_os.environ.get('DUNGEON_SIDE_BY_SIDE') or 1) if open_run() else 1
        if side_by_side > 1:
            return _walk_side_by_side(module.module()['rooms'], have, stop_at_refusal, side_by_side, second_asks)
    if by == 'module':
        groups = [(module.label or module.module_id, module.module()['rooms'])]
    elif by == 'room':
        groups = [(spec['id'], [spec]) for spec in module.module()['rooms']]
    else:
        groups = quests_of(module)
    first = None
    for name, specs in groups:
        if by == 'room':
            if not all(path in have for path in specs[0]['inputs'] if path.startswith('out/')):
                continue  # it reads from a room that was refused: held back
            answer, fresh = _call_again(specs[0], {path: have[path] for path in specs[0]['inputs'] if path in have},
                                        _model_writers(specs[0], module.module()['rooms'], have), second_asks)
            wrote = {**fresh, **(answer.get('files') or {})}
            refused = None if answer.get('state') == 'CLEARED' else Refused(name, str(answer.get('said') or answer.get('state')), answer.get('job_id'), answer.get('tries') or ())
        else:
            wrote, refused = run_rooms(name, specs, have)
        if refused is not None:
            have.update(wrote if by != 'room' else {})
            if stop_at_refusal:
                return have, refused
            first = first or refused
            continue
        have.update(wrote)
    return have, first


def _walk_side_by_side(specs, have, stop_at_refusal, most, second_asks=2):
    """Every room its own call; a room is called as soon as everything it reads is there. A refused room holds
    back the rooms that read from it; the others run to their end."""
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    writer = {path: spec['id'] for spec in specs for path in spec['outputs']}
    waiting, running, stopped, first = list(specs), {}, set(), None
    with ThreadPoolExecutor(max_workers=most) as pool:
        while waiting or running:
            for spec in list(waiting):
                reads = [path for path in spec['inputs'] if path in writer and writer[path] != spec['id']]
                if any(writer[path] in stopped for path in reads) or (first is not None and stop_at_refusal):
                    waiting.remove(spec)
                    stopped.add(spec['id'])
                elif all(path in have for path in reads):
                    waiting.remove(spec)
                    running[pool.submit(_call_again, spec, {path: have[path] for path in spec['inputs'] if path in have},
                                        _model_writers(spec, specs, have), second_asks)] = spec
            if not running:
                break
            done, _still = wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                spec = running.pop(future)
                answer, fresh = future.result()
                if answer.get('state') == 'CLEARED':
                    have.update(fresh)
                    have.update(answer.get('files') or {})
                else:
                    stopped.add(spec['id'])
                    first = first or Refused(spec['id'], str(answer.get('said') or answer.get('state')), answer.get('job_id'), answer.get('tries') or ())
    return have, first


def transform(name, input_type, output_type, script, **more):
    """A script called as a typed step (owner, 2026-11-30: "i think its good to be able to call scripts"). It changes
    something exactly, with no model; it is not a gate. Same call, sandbox, gate and records as any room."""
    return room(name, input_type, output_type, script=script, **more)
