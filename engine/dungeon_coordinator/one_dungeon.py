"""One standing dungeon; Pathfinder runs a route through it.

Owner, 2026-11-29: "you understand that the whole dungeon should be every module connected together right?";
"thats what pathfinmding is? its running the right route through an ever growing dungeon"; "dungeons have rooms
that don't get used you know".

What this file does
  build      one saved dungeon holding every installed module, each put in ONCE as a level by the engine's own
             level insertion (level_modules.insert_module_level; entry and exit ports are the doors). Run again,
             it adds only what is new: a module installed since becomes one more level and nothing else is
             touched. A module whose rooms changed gets a new level; the old one is marked superseded and
             stays (nothing is deleted).
  a route    a list of rooms of that dungeon, plus the doors for this run (a level's starter file from the
             request's pasted material, or from another level's exit). A run enters the rooms on its route and
             what they read from; every other room is left unentered (route_scope.py). The saved dungeon is
             not written by a run.
  Pathfinder (scout_run.py) plans as before: finish line first, the wanted levels, the ghost split, the tracer
             shot, the fill. With "pathfinder_dungeon": "one" it no longer copies modules into a new dungeon
             for each request: every stage is a route through the standing dungeon. A path that clears is KEPT
             AS A ROUTE (room ids, doors, finish line, example, routes tried), and a later request that asks
             for the same thing runs that route first, without planning again.
  links      every route run starts at START and leaves a trail in the engine's own link counters
             (path_edges): one attempt per link entered, one pass only where the room's gate passed.

Settings (all absent by default; with "pathfinder_dungeon" absent nothing here runs for a request)
  pathfinder_dungeon: "one"        Pathfinder runs routes through the standing dungeon (absent: a copy per request)
  route_runs: true                 the request door accepts a route (needed by the line above)
  one_dungeon_id: "one_dungeon"    the saved dungeon's id
  one_dungeon_modules: "tested"    which installed modules become levels when it is built: "tested" (every room
                                   has passed its tests at this engine version) or "all". A module Pathfinder
                                   wants that is not yet a level is added when it is wanted, either way
  dungeon_room_limit: 256          how many rooms a saved dungeon may hold (limits.py); the standing dungeon
                                   needs thousands
  pathfinder_route_reuse: "plan"   how a kept route is found for a new request (the default is "plan").
                                   "words": only when the request's telling words are nearly the same as one of
                                   the kept route's examples (the same request again, with other material).
                                   "plan": that, and otherwise plan once without running; when the plan is a kept
                                   route (same results in the same order, same starting places), run that route
                                   with no tracer, ghost or fill. "off": always plan and prove again
  pathfinder_route_match: 0.9      how much of the telling words must be shared for "words" (0 to 1). Measured
                                   2026-11-29: at 0.5 a request for a memo alone matched the kept memo-then-review
                                   route (0.7 shared) and the review ran unasked, so words alone decide only
                                   near-identical requests
  A path that clears on the same rooms and doors as a kept route is not kept twice: it becomes one more example
  of that route.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

_HELD = (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError)
_ENDED = ('CLEARED', 'ANDON', 'FAILED')
_VIEWS = {}
_CTX = threading.local()
_BUILD = threading.Lock()


def _setting(service, key, default=None):
    value = (getattr(service, 'config', None) or {}).get(key)
    return default if value is None else value


def on(service):
    return _setting(service, 'pathfinder_dungeon') == 'one'


def dungeon_id(service):
    return str(_setting(service, 'one_dungeon_id', 'one_dungeon'))


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode('utf-8')).hexdigest()


def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


# ---------------------------------------------------------------------------------------------------------
# The dungeon

def read(service):
    """The standing dungeon as it is saved, or None."""
    try:
        return json.loads((service.dungeon_map.boards_dir / (dungeon_id(service) + '.json')).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def installed(service):
    """The installed modules that can be levels: every saved module but builder tools, kept paths, drafted
    dungeons, dungeons that are themselves made of levels, and the standing dungeon itself."""
    from . import module_picker
    one, found = dungeon_id(service), {}
    tool_names = module_picker._tool_names(service)
    for path in sorted(service.dungeon_map.boards_dir.glob('*.json')):
        try:
            doc = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        card = module_picker.card_of(path.stem, doc)
        if (path.stem == one or card['kind'] == 'kept path' or not card['rooms'] or card['label'] in tool_names
                or card['label'].startswith('Script · ') or doc.get('levels') or doc.get('drafted')
                or doc.get('made_by') in ('pathfinder', 'one_dungeon')):
            continue
        found[path.stem] = doc
    return found


def as_module(module_id, doc):
    """A saved module in the form the engine's level insertion reads (the same form scout_run.as_module makes)."""
    rooms = []
    for room in doc.get('rooms') or []:
        copy = {key: value for key, value in room.items() if key not in ('ui', 'telemetry', 'id')}
        copy['room_id'] = room['id']
        copy['depends_on'] = list(dict.fromkeys(str(dep).partition('.')[0] for dep in room.get('depends_on') or []))
        rooms.append(copy)
    return {'module_id': str(module_id), 'name': str(doc.get('label') or module_id), 'rooms': rooms}


def tested(service, doc):
    """Has every room of this module passed its tests at this engine version."""
    try:
        from .room_qualification import board_qualification
        return board_qualification(service, doc).get('state') == 'SMOKE_READY'
    except _HELD:
        return False


def _save(service, board):
    """Save the dungeon as its own file; the dungeon open on screen is put back."""
    store = service.dungeon_map
    plain = {key: value for key, value in board.items() if key not in ('edge_details', 'run_readiness', 'normal_use_readiness')}
    with store.lock:
        open_id = store.active_summary()['dungeon_id']
        try:
            saved = store.save(plain)
        finally:
            if open_id != board['dungeon_id']:
                store.load_board(open_id)
    return saved


def build(service, *, only=None, which=None):
    """Build the standing dungeon, or grow it: each installed module not yet in it becomes one level. Returns
    what was added, what was already there, what was left out and why, and the seconds each part took."""
    from .level_modules import insert_module_level
    with _BUILD:
        began = time.monotonic()
        which = which or _setting(service, 'one_dungeon_modules', 'tested')
        one = dungeon_id(service)
        board = read(service)
        first = board is None
        if first:
            board = {'dungeon_id': one, 'label': 'The dungeon', 'made_by': 'one_dungeon', 'rooms': [], 'levels': [],
                     'what_for': 'Every installed module, each one level, connected by its doors. A run enters only the rooms on its route.',
                     'one_dungeon': {'modules': {}, 'history': []}}
        report = {'dungeon_id': one, 'first_build': first, 'added': [], 'replaced': [], 'unchanged': [], 'left_out': [],
                  'rooms_before': len(board['rooms']), 'levels_before': len(board.get('levels') or [])}
        modules = installed(service)
        report['seconds_reading_modules'] = round(time.monotonic() - began, 2)
        inserting = time.monotonic()
        for module_id, doc in modules.items():
            if only and module_id not in only:
                continue
            form = as_module(module_id, doc)
            sha = _sha(form)
            had = board['one_dungeon']['modules'].get(module_id)
            if had and had.get('sha256') == sha:
                report['unchanged'].append(module_id)
                continue
            is_tested = tested(service, doc)
            if which == 'tested' and not is_tested and not (only and module_id in only):
                report['left_out'].append({'module_id': module_id, 'why': 'not every room has passed its tests at this engine version'})
                continue
            try:
                board = insert_module_level(board, form, label=str(doc.get('label') or module_id))
            except _HELD as error:
                report['left_out'].append({'module_id': module_id, 'why': f'could not be put in as a level: {error}'[:300]})
                continue
            level = board['levels'][-1]
            for port in level['entry_ports']:
                path = port['path']
                port['binding'] = {'kind': 'starter', 'path': path if path == 'in/task.txt' else f"in/{module_id}/{path.removeprefix('in/')}"}
            level.update(module_sha256=sha, added_at=_now(), tested_when_added=is_tested,
                         what_for=' '.join(str(doc.get('what_for') or '').split())[:400])
            if had:
                for old in board['levels']:
                    if old['id'] == had['level_id']:
                        old['superseded_by'] = level['id']
                report['replaced'].append(module_id)
            else:
                report['added'].append(module_id)
            board['one_dungeon']['modules'][module_id] = {'level_id': level['id'], 'sha256': sha, 'rooms': len(level['room_ids']),
                                                         'tested_when_added': is_tested, 'added_at': level['added_at'], 'label': level['label']}
        report['seconds_inserting'] = round(time.monotonic() - inserting, 2)
        if report['added'] or report['replaced']:
            board['one_dungeon']['history'].append({'at': _now(), 'added': report['added'], 'replaced': report['replaced'],
                                                    'rooms': len(board['rooms']), 'levels': len(board['levels'])})
            saving = time.monotonic()
            saved = _save(service, board)
            report['seconds_saving'] = round(time.monotonic() - saving, 2)
            report['revision_id'] = saved.get('revision_id')
        report.update(rooms=len(board['rooms']), levels=len(board.get('levels') or []), seconds=round(time.monotonic() - began, 2),
                      modules_installed=len(modules), room_limit=__import__('dungeon_coordinator.limits', fromlist=['rooms']).rooms())
        try:
            folder = Path(service.root) / 'pathfinder'
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / 'one-dungeon-builds.jsonl').open('a', encoding='utf-8') as handle:
                handle.write(json.dumps({'at': _now(), **report}, ensure_ascii=False) + '\n')
        except OSError:
            pass
        return report


def summary(service):
    """The standing dungeon in a few lines: its levels, rooms, kept routes and link counters."""
    board = read(service)
    if board is None:
        return {'dungeon_id': dungeon_id(service), 'built': False, 'pathfinder_dungeon': _setting(service, 'pathfinder_dungeon')}
    rooms = {room['id']: room for room in board['rooms']}
    levels = [{'level_id': level['id'], 'module_id': level.get('module_id'), 'label': level.get('label'), 'rooms': len(level['room_ids']),
               'model_rooms': sum(1 for rid in level['room_ids'] if not rooms[rid].get('station_id')),
               'entries': [{'path': port['path'], 'starter': (port.get('binding') or {}).get('path')} for port in level['entry_ports']],
               'exits': len(level['exit_ports']), 'added_at': level.get('added_at'), 'tested_when_added': level.get('tested_when_added'),
               'superseded_by': level.get('superseded_by')} for level in board.get('levels') or []]
    return {'dungeon_id': board['dungeon_id'], 'built': True, 'revision_id': board.get('revision_id'), 'rooms': len(rooms), 'levels': len(levels),
            'level_list': levels, 'history': (board.get('one_dungeon') or {}).get('history') or [],
            'kept_routes': [{k: route.get(k) for k in ('route_id', 'label', 'results', 'rooms', 'kept_at')} | {'uses': len(route.get('uses') or [])}
                            for route in kept_routes(service)],
            'links': link_counts(service), 'pathfinder_dungeon': _setting(service, 'pathfinder_dungeon')}


def _ensure(service, module_ids):
    """The dungeon with these modules in it as levels (ever growing: a wanted module that is not a level yet is added)."""
    board = read(service)
    known = ((board or {}).get('one_dungeon') or {}).get('modules') or {}
    if board is None or any(module_id not in known for module_id in module_ids):
        build(service, only=list(module_ids))
        board = read(service)
    if board is None:
        raise ValueError('the standing dungeon could not be built')
    missing = [m for m in module_ids if m not in board['one_dungeon']['modules']]
    if missing:
        raise ValueError('not a level of the dungeon and could not be added: ' + ', '.join(missing))
    return board


def _level_rooms(board, module_id, only=None):
    """{module room id: dungeon room id} for one module's level, in the level's own order."""
    level_id = board['one_dungeon']['modules'][module_id]['level_id']
    level = next(level for level in board['levels'] if level['id'] == level_id)
    rooms = {room['id']: room for room in board['rooms']}
    return level, {rooms[rid]['module_room_id']: rid for rid in level['room_ids'] if only is None or rooms[rid]['module_room_id'] in only}


# ---------------------------------------------------------------------------------------------------------
# Running a route

def run_route(service, text, files, selection, *, mode='test', wait=1500, continue_from=None):
    """One run of a route through the standing dungeon, followed to its end. `files` {starter path: text}.
    mode: "test", "use", or "auto" (normal use when every room on the route has passed its tests, a Test
    when not). Returns state, ids, mode, seconds, verified files {path: text}, what went wrong, and how many
    rooms were entered and how many were not."""
    import base64
    began = time.monotonic()
    attachments, names = [], {}
    for index, (path, body) in enumerate(sorted(files.items()), 1):
        name = f'f{index:02d}-' + path.rsplit('/', 1)[-1]
        attachments.append({'name': name, 'base64': base64.b64encode(str(body).encode('utf-8')).decode('ascii')})
        names[name] = path
    out = {'state': 'HELD', 'request_id': None, 'job_id': None, 'why': '', 'files': {}, 'wrong': None, 'wait_seconds': None,
           'run_seconds': None, 'mode': None, 'tested': None, 'route': None, 'links': None}
    one = dungeon_id(service)
    try:
        with service.dungeon_map.viewing(one):
            level = service.dungeon_map.load()
            extra = {'route': selection}
            if names:
                extra.update(attachment_bindings=names, board_id=level['dungeon_id'], board_revision_id=level.get('revision_id'))
            prepared = None
            if mode in ('use', 'auto'):
                prepared = service.requests.prepare(text, mode='use', attachments=attachments or None, **extra)
                out['tested'] = (prepared.get('normal_use_readiness') or {}).get('state') == 'SMOKE_READY'
                if mode == 'auto' and not out['tested']:
                    prepared = None
            if prepared is None:
                prepared = service.requests.prepare(text, mode='test', attachments=attachments or None, **extra)
            out.update(request_id=prepared.get('request_id'), mode=prepared.get('mode'), route=prepared.get('route_scope'))
            if prepared.get('state') != 'PREPARED':
                out.update(state='NOT PREPARED', why='; '.join(str(b)[:200] for b in (prepared.get('blockers') or [])[:4])
                           or 'missing: ' + ', '.join(prepared.get('missing_inputs') or []))
                return out
            if continue_from and _setting(service, 'start_at_failed_room') is True:
                try:
                    from .unobstructed import note_restart
                    note_restart(service, {'request_id': prepared['request_id'], 'continue_from': continue_from})
                    out['continued_from'] = continue_from
                except (ImportError, ValueError, KeyError, TypeError, OSError) as error:
                    out['continue_refused'] = str(error)[:200]
            started = service.requests.run(prepared['request_id'])
        out.update(job_id=started.get('job_id'), wait_seconds=round(time.monotonic() - began, 1))
        if not out['job_id']:
            out.update(state='NOT STARTED', why='; '.join(str(b)[:200] for b in (started.get('blockers') or [])[:4]))
            return out
        running = time.monotonic()
        status = None
        while time.monotonic() - running < wait:
            status = service.store.get_job(out['job_id']).status
            if status in _ENDED:
                break
            time.sleep(1.0)
        out.update(state=str(status), run_seconds=round(time.monotonic() - running, 1))
        if status == 'CLEARED':
            for item in service.requests._verified_results(out['request_id']).get('files') or []:
                try:
                    out['files'][str(item.get('path'))] = base64.b64decode(item.get('base64') or '').decode('utf-8', errors='replace')
                except (ValueError, TypeError):
                    continue
        else:
            try:
                from .front_door import what_went_wrong
                out['wrong'] = what_went_wrong(service, out['request_id'])
            except _HELD:
                out['wrong'] = None
            job = service.store.get_job(out['job_id'])
            out['why'] = str((out['wrong'] or {}).get('summary') or getattr(job, 'andon_reason', None) or '')[:400]
        try:
            out['links'] = feed_links(service, out['request_id'], goal=text)
        except Exception as error:  # noqa: BLE001  the trail is a record; it never changes how a run ended
            out['links'] = {'error': f'{type(error).__name__}: {error}'[:200]}
    except _HELD as error:
        out.update(state='HELD', why=f'{type(error).__name__}: {error}'[:400])
    return out


def _events(service, job_id):
    try:
        with (Path(service.root) / 'jobs' / job_id / 'events.jsonl').open(encoding='utf-8') as handle:
            for line in handle:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
    except OSError:
        return


def feed_links(service, request_id, *, goal=''):
    """The trail of one route run, written into the engine's link counters (path_edges). Every run starts at
    START. A link is the step from a room to a room that reads from it; a room that reads from none hangs off
    START. Each link whose room was entered counts one attempt; it counts a pass only when that room's gate
    passed. A cleared run's last rooms link to FINISH."""
    import re
    import uuid
    from .conversions import _upsert_path_edge
    from .route_scope import route_scope
    record = service.requests.get(request_id)
    if not record.get('job_id') or not record.get('route'):
        return None
    room_map = record.get('board_room_map') or {}
    entered, verdict = set(), {}
    for event in _events(service, record['job_id']):
        room = room_map.get(str(event.get('room_id')))
        if room is None:
            continue
        if event.get('event') == 'room_attempt_started':
            entered.add(room)
        elif event.get('event') == 'room_attempt_completed':
            entered.add(room)
            verdict[room] = bool(event.get('cleared'))
        elif event.get('event') == 'room_taken_over':
            verdict.setdefault(room, True)   # cleared unchanged in the run this one continued from
    board = json.loads((service.dungeon_map.boards_dir / (record['board_id'] + '.json')).read_text(encoding='utf-8'))
    scoped = route_scope(board, record['route'])
    rooms = {room['id']: room for room in scoped['rooms']}
    cleared = service.store.get_job(record['job_id']).status == 'CLEARED'
    read_by = {}
    for room in rooms.values():
        for dep in room.get('depends_on') or []:
            read_by.setdefault(dep.partition('.')[0], set()).add(room['id'])
    now = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    tags = ' '.join(re.findall(r'[a-z0-9]{3,}', str(goal).partition('\n')[0].lower())[:8])
    links = passes = 0
    with service.conversions._connect() as conn:
        for rid, room in rooms.items():
            if rid not in verdict:
                continue      # never reached its gate: no attempt is counted against the link
            sources = list(dict.fromkeys(dep.partition('.')[0] for dep in room.get('depends_on') or [])) or ['START']
            for source in sources:
                _upsert_path_edge(conn, source, rid, 'pass', verdict[rid], not verdict[rid], 0.0, tags, now)
                links += 1
                passes += int(verdict[rid])
            if cleared and verdict[rid] and not read_by.get(rid):
                _upsert_path_edge(conn, rid, 'FINISH', 'pass', True, False, 0.0, tags, now)
                links += 1
                passes += 1
        conn.execute('INSERT INTO path_runs (path_run_id, created_at, source_run_id, goal, status, nodes_json, rollbacks) VALUES (?, ?, ?, ?, ?, ?, ?)',
                     ('prun_' + uuid.uuid4().hex[:12], now, str(record['job_id'])[:120], str(goal)[:400], 'cleared' if cleared else 'stopped',
                      json.dumps(sorted(verdict)), sum(1 for ok in verdict.values() if not ok)))
    return {'links_counted': links, 'passes_counted': passes, 'rooms_with_a_verdict': len(verdict), 'rooms_refused': sum(1 for ok in verdict.values() if not ok)}


def link_counts(service, room_ids=None):
    """The link counters as they stand: how many links, attempts and passes; for a route when room ids are given."""
    import sqlite3
    path = Path(service.root) / 'conversions' / 'run_telemetry.sqlite'
    if not path.is_file():
        return {'links': 0, 'attempts': 0, 'passes': 0, 'from_start': 0}
    conn = sqlite3.connect(str(path))
    try:
        rows = conn.execute('SELECT from_node, to_node, attempts, passes FROM path_edges WHERE outcome = ?', ('pass',)).fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        conn.close()
    if room_ids is not None:
        wanted = set(room_ids)
        rows = [row for row in rows if row[1] in wanted or (row[0] in wanted and row[1] == 'FINISH')]
    return {'links': len(rows), 'attempts': sum(row[2] for row in rows), 'passes': sum(row[3] for row in rows),
            'from_start': sum(1 for row in rows if row[0] == 'START')}


def strength(service, route):
    """How well-trodden a kept route is, from the link counters, scored by the engine's own decision_web rule
    (cost falls as passes over attempts rise). Lower cost is stronger. Used to order kept routes that match."""
    counts = link_counts(service, (route.get('selection') or {}).get('route') or [])
    cost = None
    try:
        from .decision_web import _score_edge
        node = {'node_id': route.get('route_id', ''), 'label': route.get('label', ''), 'mission': '', 'kind': 'model', 'stage': 'BUILD', 'mastery_tier': 'T0_SCOUT'}
        cost = _score_edge('START', node, {'attempts': counts['attempts'], 'passes': counts['passes'], 'rollbacks': counts['attempts'] - counts['passes']}, set(), 'kept_route')['cost']
    except Exception:  # noqa: BLE001  ordering only
        pass
    return {**counts, 'cost': cost}


# ---------------------------------------------------------------------------------------------------------
# Pathfinder's stages as routes (called from scout_run when pathfinder_dungeon is "one")

def compose(service, plan, docs, keep=None):
    """What scout_run.compose returns, without building anything: the route through the standing dungeon for
    this plan (`keep` cuts each level down to its ghost) and {module_id: {module room id: dungeon room id}}."""
    from .route_scope import route_scope
    board = _ensure(service, plan['order'])
    saved = {room['id']: room for room in board['rooms']}
    copied, levels, route, doors = {}, {}, [], {}
    for module_id in plan['order']:
        levels[module_id], copied[module_id] = _level_rooms(board, module_id, (keep or {}).get(module_id))
        route.extend(copied[module_id].values())
    for module_id in plan['order']:
        for port in levels[module_id]['entry_ports']:
            path = port['path']
            if path == 'in/task.txt':
                continue
            key = f'{module_id}:{path}'
            source = plan['sources'].get(key)
            if source is None or source.get('kind') == 'piece':
                doors[port['id']] = {'kind': 'starter', 'path': plan['starter_names'].get(key, path)}
            else:
                product = plan['products'][source['module_id']]
                doors[port['id']] = {'kind': 'room', 'room_id': copied[source['module_id']][product['room_id']], 'path': product['path']}
    selection = {'route': route, 'doors': doors}
    scoped = route_scope(board, selection)
    view = {'dungeon_id': plan['board_id'], 'label': plan['label'], 'rooms': scoped['rooms'], 'levels': scoped['levels'],
            '_one': {'dungeon_id': board['dungeon_id'], 'selection': selection, 'plan': plan, 'copied': copied,
                     'keep': {m: sorted(rooms) for m, rooms in (keep or {}).items()}, 'scope': scoped['route_scope'],
                     'saved_models': {rid: saved[rid].get('model') for rid in route}}}
    return view, copied


def note_view(view):
    """scout_run saved a stage's dungeon here; a route has nothing to save. It is remembered for the run."""
    _VIEWS[view['dungeon_id']] = view


def _selection_of(view):
    selection = dict(view['_one']['selection'])
    moved = {room['id']: room['model'] for room in view['rooms']
             if room.get('model') and room['model'] != view['_one']['saved_models'].get(room['id'])}
    if moved:
        selection['models'] = moved      # a refused room asked again on another model route, for this run only
    return selection


def run_view(service, view_id, text, files, *, wait=1500, record=None, stage='', continue_from=None):
    """What scout_run._run_board returns, for a stage that is a route."""
    view = _VIEWS[view_id]
    out = run_route(service, text, files, _selection_of(view), mode='test', wait=wait, continue_from=continue_from)
    _note_run(stage, out)
    if record is not None:
        record.log('run', stage=stage, board_id=view['_one']['dungeon_id'], route=out.get('route'), links=out.get('links'),
                   continued_from=out.get('continued_from'), continue_refused=out.get('continue_refused'),
                   **{k: out[k] for k in ('state', 'request_id', 'job_id', 'why', 'wait_seconds', 'run_seconds', 'mode')}, files=len(out['files']))
    return out


def _note_run(stage, out):
    runs = getattr(_CTX, 'runs', None)
    if runs is not None:
        runs.append({'stage': stage, 'state': out.get('state'), 'mode': out.get('mode'), 'request_id': out.get('request_id'), 'job_id': out.get('job_id'),
                     'wait_seconds': out.get('wait_seconds'), 'run_seconds': out.get('run_seconds'), **(out.get('route') or {}), 'links': out.get('links')})


def run_module(service, module_id, label, text, files, *, wait=1500):
    """What scout_run._run_module returns: a module wanted whole is its level in the dungeon, run as a route
    (normal use when its rooms there have passed their tests, a Test when not)."""
    began = time.monotonic()
    out = {'state': 'HELD', 'request_id': None, 'job_id': None, 'tested': None, 'why': '', 'files': {}, 'wrong': None, 'seconds': None}
    try:
        board = _ensure(service, [module_id])
        level, rooms = _level_rooms(board, module_id)
        doors = {port['id']: {'kind': 'starter', 'path': port['path']} for port in level['entry_ports'] if port['path'] in files}
        ran = run_route(service, text, files, {'route': list(rooms.values()), 'doors': doors}, mode='auto', wait=wait)
    except _HELD as error:
        return {**out, 'why': f'{label} did not start: {error}'[:300]}
    _note_run('whole level', ran)
    _CTX.whole = {'module_id': module_id, 'files': ran['files']}
    why = ran['why']
    if ran['state'] != 'CLEARED' and ran.get('wrong') is None:
        ran['wrong'] = {'label': label, 'summary': why or 'it did not clear'}
    return {**out, **{k: ran[k] for k in ('state', 'request_id', 'job_id', 'tested', 'files', 'wrong', 'mode')},
            'why': str(why or ('' if ran['state'] == 'CLEARED' else 'it did not clear'))[:300], 'seconds': round(time.monotonic() - began, 1)}


# ---------------------------------------------------------------------------------------------------------
# Kept routes

def _routes_dir(service):
    folder = Path(service.root) / 'pathfinder' / 'routes'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def kept_routes(service):
    routes = []
    for path in sorted(_routes_dir(service).glob('route_*.json')):
        try:
            routes.append(json.loads(path.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            continue
    return routes


def _write_route(service, route):
    (_routes_dir(service) / (route['route_id'] + '.json')).write_text(json.dumps(route, ensure_ascii=False, indent=1, default=str), encoding='utf-8')


def _words(text):
    from .module_picker import telling_words
    return telling_words(text)


def keep_route(service, path_id, text, made):
    """A path that cleared, kept as a route through the standing dungeon: its rooms and doors, its finish line,
    its example, the routes tried. Nothing is copied; the rooms stay where they are."""
    from . import scout_run
    view = _VIEWS.get(path_id)
    if view is None:
        return None
    plan, pieces = view['_one']['plan'], scout_run.cut_request(text)
    finish = {k: v for k, v in (made.get('finish_line') or {}).items() if k != 'checked'}
    route = {'route_id': 'route_' + path_id.removeprefix('path_'), 'path_id': path_id, 'kept_at': _now(), 'dungeon_id': view['_one']['dungeon_id'],
             'label': str(plan['label']).removeprefix('Path · '), 'what_for': plan.get('what_for'), 'results': list(plan['order']),
             'sources': plan['sources'], 'products': plan['products'], 'starter_names': plan['starter_names'],
             'selection': _selection_of(view), 'rooms': len(view['rooms']), 'scope': view['_one']['scope'],
             'module_rooms': view['_one']['copied'], 'ghost': view['_one']['keep'] or getattr(_CTX, 'ghost', None) or {},
             'finish_line': finish, 'made_of': made.get('made_of') or [], 'routes_tried': made.get('routes_tried') or [],
             'backlog': made.get('deferred_after_refusal') or [],
             'example': {'request': text[:1400], 'request_words': sorted(_words(next(p['text'] for p in pieces if p['id'] == 'R1'))),
                         'materials': [{'id': p['id'], 'shape': p.get('shape')} for p in pieces if p['kind'] == 'material'],
                         'request_id': made.get('request_id'), 'job_id': made.get('job_id')},
             'uses': []}
    # the same rooms and doors as a route already kept: one route, one more example (a request worded another
    # way now matches it too); nothing is kept twice
    for known in kept_routes(service):
        if (known.get('dungeon_id') == route['dungeon_id'] and sorted((known.get('selection') or {}).get('route') or []) == sorted(route['selection']['route'])
                and (known.get('selection') or {}).get('doors') == route['selection'].get('doors')):
            known.setdefault('more_examples', []).append({**route['example'], 'path_id': path_id, 'at': route['kept_at']})
            _write_route(service, known)
            return {**known, 'joined': True}
    _write_route(service, route)
    return route


def _examples(route):
    return [route.get('example') or {}] + list(route.get('more_examples') or [])


def match(service, text):
    """Kept routes a new request can run on, best first, by script: the request's telling words overlap the
    kept one's enough, every piece the route starts from is in the new message, and the route's rooms are still
    in the dungeon. Ties go to the route the link counters say is stronger."""
    from . import scout_run
    if _setting(service, 'pathfinder_route_reuse', 'plan') == 'off':
        return [], None
    pieces = scout_run.cut_request(text)
    if any(piece['kind'].startswith('example-') for piece in pieces):
        return [], pieces
    by_id = {piece['id']: piece for piece in pieces}
    words = _words(by_id['R1']['text'])
    materials = [piece for piece in pieces if piece['kind'] == 'material']
    need = float(_setting(service, 'pathfinder_route_match', 0.9))
    board = read(service)
    there = {room['id'] for room in (board or {}).get('rooms') or []}
    found = []
    for route in kept_routes(service):
        if route.get('dungeon_id') != dungeon_id(service) or not set((route.get('selection') or {}).get('route') or []) <= there:
            continue
        from_pieces = sorted({source['piece'] for source in (route.get('sources') or {}).values() if source.get('kind') == 'piece'})
        if any(piece_id not in by_id for piece_id in from_pieces) or len(materials) != len((route.get('example') or {}).get('materials') or []):
            continue
        shared = max(len(words & set(example.get('request_words') or [])) / max(1, len(words | set(example.get('request_words') or [])))
                     for example in _examples(route))
        if shared >= need:
            found.append((route, round(shared, 3), strength(service, route)))
    found.sort(key=lambda item: (-item[1], item[2]['cost'] if item[2]['cost'] is not None else 9.0))
    return found, pieces


def run_kept(service, text, path_id, record):
    """Try the best matching kept route. Returns the path result when it cleared its finish line, else None
    (the request is then planned as usual; what happened stays in the record)."""
    found, pieces = match(service, text)
    if not found:
        return None
    route, shared, strong = found[0]
    record.log('kept route matched', by='words', route_id=route['route_id'], shared_words=shared, strength=strong, others=[r['route_id'] for r, _s, _c in found[1:4]])
    return _run_kept_route(service, text, path_id, record, route, pieces, shared, strong, 'the words of the request')


def match_plan(service, planned):
    """A kept route for the same plan: the same results in the same order, each starting from the same place."""
    order = [m.get('module_id') for m in planned.get('made_of') or []]
    sources = {check['id'].removeprefix('starts:'): check.get('source') for check in (planned.get('finish_line') or {}).get('checks') or []
               if check['id'].startswith('starts:')}
    board = read(service)
    there = {room['id'] for room in (board or {}).get('rooms') or []}
    same = [route for route in kept_routes(service)
            if route.get('dungeon_id') == dungeon_id(service) and route.get('results') == order and len(order) > 1
            and {k: v for k, v in (route.get('sources') or {}).items()} == sources
            and set((route.get('selection') or {}).get('route') or []) <= there]
    same.sort(key=lambda route: strength(service, route)['cost'] or 9.0)
    return same


def _run_kept_route(service, text, path_id, record, route, pieces, shared, strong, how):
    from . import scout_run
    began = time.monotonic()
    by_id = {piece['id']: piece for piece in pieces}
    files = {route['starter_names'].get(key, key.split(':', 1)[1]): by_id[source['piece']]['text']
             for key, source in route['sources'].items() if source.get('kind') == 'piece'}
    ran = run_route(service, text, files, route['selection'], mode='auto')
    _note_run('kept route', ran)
    record.log('run', stage='kept route', **{k: ran.get(k) for k in ('state', 'request_id', 'job_id', 'why', 'wait_seconds', 'run_seconds', 'mode', 'tested')},
               route=ran.get('route'), links=ran.get('links'))
    use = {'at': _now(), 'path_id': path_id, 'state': ran['state'], 'mode': ran.get('mode'), 'request_id': ran.get('request_id'), 'job_id': ran.get('job_id'),
           'seconds': round(time.monotonic() - began, 1), 'shared_words': shared}
    checked, piece = None, ''
    if ran['state'] == 'CLEARED':
        items = scout_run.menu(service)['items']
        plan = {'order': route['results'], 'products': route['products']}
        scoped_levels = [{'id': level_id, 'module_id': module_id} for module_id, level_id in _levels_of(service, route['results']).items()]
        products = scout_run._products(ran['files'], {'levels': scoped_levels}, route['module_rooms'], plan, items)
        finish = {**route['finish_line'], 'checks': [c for c in route['finish_line'].get('checks') or [] if c['id'] != 'example']}
        checked = scout_run.check_finish(finish, ran, items, products)
        piece = products.get(route['results'][-1]) or ''
        use['finish_line_passed'] = checked['passed']
    route.setdefault('uses', []).append(use)
    _write_route(service, route)
    if ran['state'] != 'CLEARED' or not checked['passed']:
        record.log('kept route did not clear; planning as usual', state=ran['state'], why=ran.get('why'))
        _CTX.kept_failed = {'route_id': route['route_id'], 'state': ran['state'], 'why': ran.get('why')}
        return None
    seconds = round(time.monotonic() - began, 1)
    return {'state': 'cleared', 'why': '', 'run_id': None, 'needs': '', 'kind': route['label'], 'design': 'scout_run', 'path_id': path_id,
            'record': str(record.folder), 'drafted': False, 'module_made': None, 'added': None, 'done': 'yes',
            'steps': [f"{m.get('label', m.get('module_id'))} ({m.get('rooms')} rooms)" for m in route.get('made_of') or []],
            'stages': [{'stage': 'kept route matched by ' + how, 'seconds': round(seconds - (ran.get('wait_seconds') or 0) - (ran.get('run_seconds') or 0), 1), 'shared_words': shared},
                       {'stage': 'kept route', 'seconds': round((ran.get('wait_seconds') or 0) + (ran.get('run_seconds') or 0), 1), 'state': ran['state'], 'mode': ran.get('mode'),
                        'wait_seconds': ran.get('wait_seconds'), 'run_seconds': ran.get('run_seconds'), 'rooms': (ran.get('route') or {}).get('rooms_entered')}],
            'result': piece.strip() or '(the route cleared; its files are in the run)', 'request_id': ran['request_id'], 'job_id': ran['job_id'],
            'finish_line': {**finish, 'checked': checked}, 'made_of': route.get('made_of') or [], 'deferred': 0, 'tracer': None, 'predictions': None,
            'stop_report': None, 'routes_tried': [], 'untested': [] if ran.get('mode') == 'use' else ['the rooms on this route had not all passed their tests at this engine version, so it ran as a Test'],
            'planner': ({'route': 'none', 'note': 'a kept route was reused; nothing was planned'} if how.startswith('the words') else
                        {'route': 'plan only', 'note': 'planned once; the plan is a kept route, so no tracer, ghost or fill was run'}),
            'direction': {'direction': 'CONCLUDE', 'why': 'a kept route does this request and cleared its finish line'},
            'reused_route': {'route_id': route['route_id'], 'label': route['label'], 'kept_at': route['kept_at'], 'shared_words': shared, 'strength': strong,
                             'uses': len(route['uses'])}}


def _levels_of(service, module_ids):
    board = read(service) or {}
    known = (board.get('one_dungeon') or {}).get('modules') or {}
    return {module_id: known[module_id]['level_id'] for module_id in module_ids if module_id in known}


def make_path(service, text, *, path_id=None, plan_only=False):
    """scout_run.make_path with the standing dungeon: a kept route first; then the usual procedure, every stage a
    route; a path that clears is kept as a route."""
    from . import scout_run
    path_id = path_id or scout_run.new_path_id(text)
    record = scout_run.Record(service, path_id)
    _CTX.runs, _CTX.whole, _CTX.kept_failed, _CTX.ghost = [], None, None, None
    made = None
    try:
        if not plan_only:
            try:
                made = run_kept(service, text, path_id, record)
            except Exception as error:  # noqa: BLE001  a kept route that cannot be tried never blocks planning
                record.log('kept routes could not be tried', why=f'{type(error).__name__}: {error}'[:300])
        if made is None and not plan_only and _setting(service, 'pathfinder_route_reuse', 'plan') == 'plan' and not getattr(_CTX, 'kept_failed', None) and kept_routes(service):
            # worded another way: plan once (no run), and when the plan is a kept route, run that route
            try:
                planning = time.monotonic()
                planning_id = scout_run.new_path_id(text + ' plan')   # its own record: this path's result is written once, at its end
                planned = scout_run.make_path_copies(service, text, path_id=planning_id, plan_only=True)
                record.log('planned once to look for a kept route', planning_path_id=planning_id, state=planned.get('state'))
                same = match_plan(service, planned) if planned.get('state') == 'planned' and not planned.get('drafted') else []
                if same:
                    record.log('kept route matched', by='plan', route_id=same[0]['route_id'], seconds_planning=round(time.monotonic() - planning, 1))
                    made = _run_kept_route(service, text, path_id, record, same[0], scout_run.cut_request(text), None, strength(service, same[0]), 'its plan')
                    if made is not None:
                        made['stages'][0]['seconds'] = round(time.monotonic() - planning - made['stages'][1]['seconds'], 1)
                        made['planner'] = {**(planned.get('planner') or {}), 'note': made['planner']['note']}
            except Exception as error:  # noqa: BLE001
                record.log('kept routes could not be tried by plan', why=f'{type(error).__name__}: {error}'[:300])
        if made is None:
            made = scout_run.make_path_copies(service, text, path_id=path_id, plan_only=plan_only)
            view = _VIEWS.get(path_id)
            if made.get('state') == 'cleared' and not made.get('drafted'):
                whole = getattr(_CTX, 'whole', None)
                if whole and view is None:
                    # a module wanted whole ran as its level: show its piece, read by the menu's own rule
                    item = next((i for i in scout_run.menu(service)['items'] if i['module_id'] == whole['module_id']), None)
                    piece = scout_run._piece_of(whole['files'], (item or {}).get('product'))
                    if piece.strip():
                        made['result'] = piece.strip()
                if view is not None:
                    ghost_view = _VIEWS.get(path_id + '_ghost')
                    _CTX.ghost = (ghost_view or {}).get('_one', {}).get('keep')
                    kept = keep_route(service, path_id, text, made)
                    if kept is not None:
                        made['route_kept'] = {**{k: kept[k] for k in ('route_id', 'label', 'rooms', 'results', 'kept_at')},
                                              'joined_a_kept_route': bool(kept.get('joined')), 'examples': len(_examples(kept))}
                        made['module_made'] = None
                        made['stages'] = [s for s in made.get('stages') or [] if s.get('stage') != 'kept as a module'] + [{'stage': 'kept as a route', 'seconds': 0.0, 'route_id': kept['route_id']}]
                        record.log('kept as a route', route_id=kept['route_id'], rooms=kept['rooms'])
            if getattr(_CTX, 'kept_failed', None):
                made.setdefault('untested', []).append(f"a kept route ({_CTX.kept_failed['route_id']}) matched this request and did not clear ({_CTX.kept_failed['state']}); the request was planned again")
        board = read(service)
        made['dungeon'] = {'dungeon_id': dungeon_id(service), 'rooms': len((board or {}).get('rooms') or []), 'levels': len((board or {}).get('levels') or []),
                           'runs': list(_CTX.runs)}
        try:
            record.write('result.json', made)
        except OSError:
            pass
        return made
    finally:
        _VIEWS.pop(path_id, None)
        _VIEWS.pop(path_id + '_ghost', None)
        _CTX.runs = None


def words(made, said):
    """What Fox says, with the standing dungeon's part added."""
    lines = [said] if said else []
    reused = made.get('reused_route')
    dungeon = made.get('dungeon') or {}
    runs = dungeon.get('runs') or []
    if reused:
        last = runs[-1] if runs else {}
        lines = [f"This ran on the kept route \"{reused['label']}\" (kept {reused['kept_at']}, used {reused['uses']} times); nothing was planned again.",
                 f"It entered {last.get('rooms_entered')} of the dungeon's {dungeon.get('rooms')} rooms.", '', str(made.get('result') or ''), '']
        for note in made.get('untested') or []:
            lines.append('Not tested: ' + note + '.')
    kept = made.get('route_kept')
    if kept:
        lines.append(f"Kept as the route \"{kept['label']}\" through the dungeon ({kept['rooms']} of its {dungeon.get('rooms')} rooms), with this request as its example.")
    elif runs and not reused:
        last = runs[-1]
        lines.append(f"The run entered {last.get('rooms_entered')} of the dungeon's {dungeon.get('rooms')} rooms.")
    return '\n'.join(lines)


# ---------------------------------------------------------------------------------------------------------
# For agents and scripts: run a level or a kept route of the standing dungeon directly

def _runs_dir(service):
    folder = Path(service.root) / 'pathfinder' / 'route-runs'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def start_run(service, payload):
    """Begin one route run in the background and answer at once with its id. payload: request (text), and one of
    module_id (that module's whole level), route_id (a kept route), route (a route object, see route_scope.py);
    files {starter path: text}; mode "test" | "use" | "auto" (default "auto")."""
    import uuid
    if _setting(service, 'route_runs') is not True:
        raise ValueError('Route runs are not switched on here (setting route_runs: true)')
    text = payload.get('request') if isinstance(payload, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise ValueError('request must be text')
    files = payload.get('files') or {}
    mode = payload.get('mode') or 'auto'
    if mode not in ('test', 'use', 'auto') or not isinstance(files, dict):
        raise ValueError('mode is test, use or auto; files is an object of starter path to text')
    if payload.get('module_id'):
        board = _ensure(service, [payload['module_id']])
        level, rooms = _level_rooms(board, payload['module_id'])
        selection = {'route': list(rooms.values()),
                     'doors': {port['id']: {'kind': 'starter', 'path': port['path']} for port in level['entry_ports'] if port['path'] in files}}
        what = {'module_id': payload['module_id']}
    elif payload.get('route_id'):
        route = next((r for r in kept_routes(service) if r['route_id'] == payload['route_id']), None)
        if route is None:
            raise ValueError('Unknown kept route')
        selection, what = route['selection'], {'route_id': route['route_id']}
    else:
        selection, what = payload.get('route'), {'route': 'given'}
    from .route_scope import check_selection
    check_selection(selection)
    run_id = 'rrun_' + uuid.uuid4().hex[:12]
    target = _runs_dir(service) / (run_id + '.json')
    target.write_text(json.dumps({'run_id': run_id, 'state': 'RUNNING', **what}), encoding='utf-8')

    def go():
        began = time.monotonic()
        try:
            ran = run_route(service, text, files, selection, mode=mode)
        except Exception as error:  # noqa: BLE001  whatever went wrong is said
            ran = {'state': 'HELD', 'why': f'{type(error).__name__}: {error}'[:400], 'files': {}}
        ran = {**ran, 'run_id': run_id, **what, 'seconds': round(time.monotonic() - began, 1),
               'files': {path: body[:20000] for path, body in (ran.get('files') or {}).items()}}
        target.write_text(json.dumps(ran, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    threading.Thread(target=go, name='route-' + run_id, daemon=True).start()
    return {'run_id': run_id, 'state': 'RUNNING', 'read_with': '/api/one-dungeon/runs/' + run_id}


def get_run(service, run_id):
    import re
    if not isinstance(run_id, str) or not re.fullmatch(r'rrun_[0-9a-f]{12}', run_id):
        raise ValueError('Unknown route run')
    return json.loads((_runs_dir(service) / (run_id + '.json')).read_text(encoding='utf-8'))
