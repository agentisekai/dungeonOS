"""Pathfinder, built to the owner's scout-run paper (version 3, 2026-11-28) and his statements.

Owner: "Pathfinding is a way of building a module or level when a request doesn't have a module yet. This
hopefully will make a reusable process for the future"; "Pathfinder plans it. Scout runs it. And eventually we
end up with a working module"; "The new module should be made up of rooms quests and modules if possible remixed
to the test"; "first taking known rooms and paths until something new is needed". His paper: the pathfinder must
pick from a menu; the ghost module is the thinnest end-to-end route whose gates all pass; a scout run goes over
a stand-in with known answers before the real task; every room is fenced (a cut is a deferral with its reason).

What happens for one request, in this order. Scripts do everything a script can; a model answers one label.

  cut        (script)  the message as pieces with ids: the request, each block of pasted material
  menu       (script)  what is installed: every module's result, the files it starts from, its rooms by what
                       they do (one job, inputs, outputs, lock, script family), its quests
  shortlist  (script)  exact matching first: the menu rows that share telling words with the request or whose
                       starter file is in the message. Nothing by meaning
  wanted     (rooms)   one room per shortlisted result, side by side: is this result all / part / none of
                       what the request asks for. One label
  sources    (script, then one room per file only when a script cannot tell) where each wanted result's
                       starter file comes from: a pasted block, or another wanted result. One label
  FINISH LINE          stated and recorded before any room is chosen: which results must exist and pass their
                       own exit checks, what each starts from, and (when the person gave a before-and-after
                       example) that the example's "after" is reproduced. No check, no path: it asks
  plan       (script)  the path as the wanted modules' own rooms, joined with the engine's level insertion
                       (entry and exit ports, nothing rewritten); what one hands the next is an exported result
  ghost      (script)  the thinnest route from the inputs to the wanted results: the rooms each result depends
                       on. Every other room is DEFERRED to the backlog with its reason; none is deleted
  predict    (script)  before any run, for every room: will its gate clear, and on what basis. Compared with
                       the gate's verdict afterwards
  tracer     (engine)  the ghost route run on a stand-in with known answers (the person's "before", or the
                       module's own sample), scored by script against the known answers
  ghost run  (engine)  the ghost route on the real request
  fill       (engine)  the deferred rooms put back, the whole path run, the finish line checked by script
  step back  (script)  reads the record and decides by a fixed table: go on, pivot to another route, stop
  keep       (script)  the path that cleared is saved as a module made of the reused rooms, with its example,
                       its finish line and its backlog
  stop report          when it stops: the exact room and check, how many tries, and another route. It never
                       loops: one retry on a bigger model when one is set, then the report

A request one tested installed module does whole is run on that module as it is: nothing is built, and the
module's own Test runs are its scout run. Nothing on the menu wanted: the older writing path may draft rooms,
and what it makes is marked DRAFTED and untested. A script the path would need and the library lacks is written
down as a proposal for review; this file never writes a script.

Settings (all absent by default; with `pathfinder_design` absent nothing here runs):
  pathfinder_design: "scout_run"   path_maker.make_path hands the request to this file
  pathfinder_shortlist: 6          how many menu rows the wanted rooms are asked about
  pathfinder_tracer: true          run the tracer shot when a stand-in exists (false: skip, and say so)
  pathfinder_ghost: true           run the ghost route before filling in (false: one run of the whole path)
  pathfinder_whole_module: "use"   "use": a tested module wanted whole is run as it is; "build": go through
                                   the whole procedure anyway (for measuring)
  pathfinder_run_budget: 5         engine runs one path may spend (tracer, ghost, fill, one retry, one spare)
  pathfinder_drafts: true          nothing on the menu fits: let the older writing path draft, marked drafted

Who plans (owner, 2026-11-29: "pathfinder was specifically engineered to be powered by a frontier model";
"configurable and routable to any agent i or it chooses"; "privacy is an option not a requirement"):
  pathfinder_planner: "rooms"      who reads the request and picks from the menu. "rooms" (the default): the small
                                   one-question rooms on the local model, as above. Any other value names an entry
                                   of pathfinder_planners, or a model route of this install
  pathfinder_planners: {name: route}   the planners that can be chosen. A route is one of
        {"kind": "command", "argv": [...], "prompt": "stdin" | "arg", "answer": "stdout" | "json:<field>" |
         "file:<name>", "cwd": "...", "env": {...}, "timeout_seconds": 180}
                                   any program that takes the planning question and answers with JSON: a signed-in
                                   agent CLI (Claude Code, Codex), an API client, a local runner. In argv, "{prompt}"
                                   is replaced by the question when prompt is "arg"
        {"kind": "route", "alias": "<a model route of this install>"}
  pathfinder_planner_sees: "request+menu"   what the planner is shown: "request" (the request only; it names the
                                   steps and the local rooms do the picking), "request+menu" (the request, the menu
                                   of installed results, and for each pasted block only its size and first lines),
                                   "request+menu+documents" (the pasted blocks in full as well)
  pathfinder_planner_peek_chars: 300    how much of each pasted block "request+menu" shows (0: none)
  pathfinder_planner_privacy_filter: false   true: what is sent to the planner goes through this install's privacy
                                   filter first and is put back in the answer; when the filter is not set up,
                                   nothing is sent and the local rooms plan instead
Another route for a refused room (owner, 2026-11-29: "the different route for a failed step would be
particularly useful for pathfinding"). A refused room does not end the path. The failed check and what was
written are recorded, then another route to the same result is tried, each with why it was chosen and how it
ended, inside a budget:
  1. the same room on another model route. Inside a run this is the engine's own rule: room_escalation
     {"route": ["other route", ...]} steps a refused room up, one try each, and the path reads that from the run
     and records it. When the run still stopped, the path asks the room again on the next route of
     pathfinder_step_routes (a list of model routes; default: none) by running the path again with that one room
     moved to that route.
  2. a different installed room that makes the same output behind the same lock: looked for on the menu by
     exact match and recorded; today the installed modules have none in common, so this is a look, not a swap.
  3. the path without that step, when the wanted results do not depend on it (the room is off the ghost route):
     the room and what depends on it are deferred with the failed check, and everything else finishes.
  pathfinder_routes_per_step: 3    routes one refused room may have, the planned one included
  pathfinder_step_routes: []       model routes a refused room may be asked again on, in order
The route that worked is what the kept module is made of; the routes that failed stay in its record
(routes_tried) and its backlog, never deleted. A room the wanted results depend on, with no route left, ends
the path with a stop report that lists every route tried.
  pathfinder_test_plant: {"room": "<module room id>", "route": "<model route>"}   FOR TESTS ONLY: on the planned
     route that one room is asked on the named route (one that answers wrongly), so the rule above can be watched.

The goal is a place (owner, 2026-11-29: "the whole dungeon should be every module connected together";
"dungeons have rooms that don't get used"; "the goal could be anywhere in the dungeon at the end of a level or
module"; "its running the right route through an ever growing dungeon"):
  pathfinder_goal: "module"        "module" (today's default): the goal is the end product of the last wanted module,
                                   and after the thin route cleared the rest of each module is put back and run
                                   ("fill"). "gate": the goal is ONE GATE: the gate at the end of a quest the
                                   planner names, or with none named the gate at the end of the last wanted module
                                   (its exit files and its piece). The finish line names that gate. The route is
                                   the rooms that gate depends on, back to the start, through the door from one
                                   module into the next. The run ends when that gate passes. Every other room is
                                   NOT ENTERED: listed with its reason, never deleted, never run. There is no fill.
                                   What is kept is the route: the rooms entered, in order, with the goal.
NOT BUILT HERE: one standing dungeon. This file still joins the wanted modules into a board per request (compose)
and keeps a cleared path as its own board. The owner's design is one dungeon that every module is a level of,
with a kept path stored as a route through it. In "gate" mode the kept path already carries that route as a list
(`route`: module:room in the order entered, `goal`, `not_entered`), which is what a standing dungeon would store.

The planner only plans. Its answer is checked by script (every result on the menu, every starter file given one
source that exists, no step feeding itself) before anything is built; an answer that fails goes back to "rooms".
Rooms are still run by scouts on each room's own model route. Another route for a refused room is the engine's
own setting room_escalation ({"route": ["other route", ...]}, one to three, tried in order).

The first block is plain Python with no engine imports, so its tests run anywhere.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

# ---------------------------------------------------------------------------------------------------------
# Scripts (no model, no engine)

TEXT_FILES = ('.md', '.txt', '.html', '.csv')
_BLOCK_LINE = re.compile(r'(?m)^\s*-{3,}\s*$')


def _sha(text):
    return hashlib.sha256(str(text).encode('utf-8')).hexdigest()


def shape_of(text):
    body = str(text).strip()
    if not body:
        return 'empty'
    if body[:1] in '{[':
        try:
            json.loads(body)
            return 'json'
        except ValueError:
            pass
    lines = [line for line in body.splitlines() if line.strip()]
    if len(lines) >= 2 and all(line.count(',') >= 1 for line in lines[:6]) and len({line.count(',') for line in lines[:6]}) == 1:
        return 'csv'
    if sum(1 for line in lines if re.match(r'\s*(?:[-*]|\d+[.)])\s+\S', line)) * 2 >= len(lines):
        return 'list'
    if sum(1 for line in lines if re.search(r'[{};]\s*$|^\s*(?:def|class|import|function|#include)\b', line)) * 3 >= len(lines):
        return 'code'
    return 'prose'


def cut_request(text):
    """The message as pieces with ids and fingerprints. R1: the request (what comes before the first blank
    line). M1, M2, ...: the material pasted under it; a line of three or more dashes starts a new block.
    W1: the whole message. EX-before / EX-after: a block that starts "BEFORE:" or "AFTER:" is the person's
    example, not material for the job."""
    whole = str(text).replace('\r\n', '\n').strip()
    request, _gap, rest = whole.partition('\n\n')
    pieces = [{'id': 'R1', 'kind': 'request', 'text': request.strip()}, {'id': 'W1', 'kind': 'whole', 'text': whole + '\n'}]
    number = 0
    for block in _BLOCK_LINE.split(rest):
        body = block.strip()
        if not body:
            continue
        head = body.split('\n', 1)[0].strip().lower()
        if head.startswith(('before:', 'after:')):
            which = 'before' if head.startswith('before:') else 'after'
            body = body.split(':', 1)[1].strip()
            pieces.append({'id': 'EX-' + which, 'kind': 'example-' + which, 'text': body + '\n', 'shape': shape_of(body)})
            continue
        if len([line for line in body.splitlines() if line.strip()]) < 2 and shape_of(body) != 'json':
            continue
        number += 1
        pieces.append({'id': f'M{number}', 'kind': 'material', 'text': body + '\n', 'shape': shape_of(body),
                       'lines': len([line for line in body.splitlines() if line.strip()])})
    for piece in pieces:
        piece['sha256'] = _sha(piece['text'])
    return pieces


_FAMILIES = (  # the script families the survey of 2026-11-29 found in every pack, told by a script's own name
    ('fill slot k of n', r'slot'),
    ('read-back for the quote lock', r'read-?back|readback'),
    ('cut a source into fingerprinted pieces', r'store|pieces'),
    ('collect the answers of numbered rooms', r'collect|tally'),
    ('build a receipt from the gates', r'receipt'),
    ('a check that writes ok and what is wrong', r'gate|check|verify|audit'),
    ('paste lines of the inputs into a kit', r'kit|paste'),
    ('join numbered files or parts', r'join|assemble|merge'),
    ('cut a source into labelled lines', r'label|number|lines|cut'),
)


def family_of(station_id, label=''):
    """Which recurring script job this is, by its name; '' for a module's private script."""
    name = (str(station_id or '') + ' ' + str(label or '')).lower()
    for family, pattern in _FAMILIES:
        if re.search(pattern, name):
            return family
    return ''


def _source_of(dep):
    return str(dep).partition('.')[0]


def room_rows(module_id, doc):
    """Every room of one module by what it does: its one job, what it reads and writes, its lock, whether a
    script or a model answers, the script family, its quest. Read off the module itself."""
    rows = []
    for room in doc.get('rooms') or []:
        if not isinstance(room, dict) or not room.get('id'):
            continue
        script = bool(room.get('station_id'))
        rows.append({'module_id': module_id, 'room_id': str(room['id']), 'job': str(room.get('label') or room.get('purpose') or '')[:200],
                     'kind': 'script' if script else 'model', 'family': family_of(room.get('station_id'), room.get('label')) if script else '',
                     'inputs': list(room.get('inputs') or []), 'outputs': list(room.get('outputs') or []),
                     'locks': sorted({str(check.get('kind')) for check in room.get('checks') or [] if isinstance(check, dict)}
                                     | {str((rule.get('check') or {}).get('kind')) for rule in room.get('constraints') or [] if isinstance(rule, dict)}),
                     'quest': str(room.get('quest') or ''), 'needs': [_source_of(dep) for dep in room.get('depends_on') or []]})
    return rows


def product_of(doc):
    """The piece a module hands the person: the first text file its last room reads; with none, the last text
    file any room writes. The front door's own rule (fox_chat._result_words), by script."""
    rooms = [room for room in doc.get('rooms') or [] if isinstance(room, dict)]
    if not rooms:
        return None
    made = {path: room['id'] for room in rooms for path in room.get('outputs') or []}
    named = (doc.get('card') or {}).get('piece') if isinstance(doc.get('card'), dict) else None
    if named in made:
        return {'path': named, 'room_id': made[named], 'by': 'the module names it'}
    for path in rooms[-1].get('inputs') or []:
        if path in made and str(path).lower().endswith(TEXT_FILES):
            return {'path': path, 'room_id': made[path]}
    for room in reversed(rooms):
        for path in room.get('outputs') or []:
            if str(path).lower().endswith(TEXT_FILES):
                return {'path': path, 'room_id': room['id']}
    return None


def menu_item(module_id, doc):
    """One module as a row of the menu."""
    rows = room_rows(module_id, doc)
    made = {path for row in rows for path in row['outputs']}
    read = {path for row in rows for path in row['inputs']}
    starters = sorted(path for path in read if path.startswith('in/') and path not in made)
    exits = [{'path': path, 'room_id': row['room_id']} for row in rows for path in row['outputs'] if path not in read]
    quests = {}
    for row in rows:
        quest = quests.setdefault(row['quest'] or '(no quest)', {'rooms': 0, 'model_rooms': 0, 'scripts': 0})
        quest['rooms'] += 1
        quest['model_rooms' if row['kind'] == 'model' else 'scripts'] += 1
    families = {}
    for row in rows:
        if row['family']:
            families[row['family']] = families.get(row['family'], 0) + 1
    return {'module_id': str(module_id), 'label': str(doc.get('label') or module_id),
            'what_for': ' '.join(str(doc.get('what_for') or '').split())[:400], 'starters': starters, 'exits': exits,
            'product': product_of(doc), 'rooms': len(rows), 'model_rooms': sum(1 for row in rows if row['kind'] == 'model'),
            'scripts': sum(1 for row in rows if row['kind'] == 'script'), 'quests': quests, 'gates': quest_order(rows), 'families': families,
            'made_by': str(doc.get('made_by') or ''), 'drafted': bool(doc.get('drafted'))}


def find_rooms(rows, *, family=None, writes=None, lock=None, kind=None):
    """Menu rooms by what they do. Exact matching only."""
    found = []
    for row in rows:
        if family and row['family'] != family:
            continue
        if kind and row['kind'] != kind:
            continue
        if lock and lock not in row['locks']:
            continue
        if writes and not any(str(path).lower().endswith(writes) for path in row['outputs']):
            continue
        found.append(row)
    return found


def ancestors(rows, targets):
    """The rooms the target rooms depend on, and the targets themselves."""
    by_id = {row['room_id']: row for row in rows}
    kept, pending = set(), [room_id for room_id in targets if room_id in by_id]
    while pending:
        room_id = pending.pop()
        if room_id in kept:
            continue
        kept.add(room_id)
        pending.extend(dep for dep in by_id[room_id]['needs'] if dep in by_id)
    return kept


def ghost_split(rows, targets, put_back=True):
    """The thinnest route to the target rooms, and everything else deferred with its reason (the fence rule:
    a cut is a deferral, never a deletion). `targets` are the rooms that write what the finish line needs.
    put_back False (the goal is a gate): the other rooms are not entered at all, and the reason says so."""
    kept = ancestors(rows, targets)
    by_id = {row['room_id']: row for row in rows}
    names = ', '.join(sorted(path for room_id in targets if room_id in by_id for path in by_id[room_id]['outputs'])[:4])
    after = 'put back when the route clears' if put_back else 'not entered: the goal does not depend on it'
    deferred = [{'module_id': row['module_id'], 'room_id': row['room_id'], 'job': row['job'], 'quest': row['quest'],
                 'reason': f'not on the route from the inputs to {names}; {after}'}
                for row in rows if row['room_id'] not in kept]
    return kept, deferred


def quest_order(rows):
    """A module's quests in the order their first room appears. Each quest ends in a gate a goal can be."""
    seen = []
    for row in rows:
        if row['quest'] and row['quest'] not in seen:
            seen.append(row['quest'])
    return seen


def gate_rooms(rows, quest):
    """The gate at the end of a quest: the quest's rooms that no other room of the same quest reads from."""
    inside = [row for row in rows if row['quest'] == quest]
    read_inside = {dep for row in inside for dep in row['needs']}
    return {row['room_id'] for row in inside if row['room_id'] not in read_inside}


def goal_place(module_id, label, rows, product, exits, quest=None):
    """The goal of a request as a place in the dungeon: one gate, and the rooms that make it up."""
    short = str(label).split('(')[0].strip()
    if quest and quest in quest_order(rows):
        return {'module_id': module_id, 'quest': quest, 'place': f'the gate at the end of the quest "{quest}" of {short}',
                'rooms': sorted(gate_rooms(rows, quest)), 'named_by': 'the planner'}
    rooms = {port['room_id'] for port in exits} | ({product['room_id']} if product else set())
    return {'module_id': module_id, 'quest': None, 'place': f'the gate at the end of {short}', 'rooms': sorted(rooms),
            'named_by': 'default: the end of the last wanted module'}


def goal_finish(finish, goal, keep, items):
    """The finish line when the goal is a gate: it names the gate, and keeps only the checks of rooms on the
    route to it. A check of a room that is not entered is not a check of this request."""
    by_id = {item['module_id']: item for item in items}
    checks = []
    for check in finish['checks']:
        kind, _sep, rest = check['id'].partition(':')
        module_id = rest.partition(':')[0]
        item, on_route = by_id.get(module_id), keep.get(module_id, set())
        if kind == 'exit' and not any(port['room_id'] in on_route for port in item['exits'] if port['path'] == rest.partition(':')[2]):
            continue
        if kind == 'product' and not (item['product'] and item['product']['room_id'] in on_route):
            continue
        if kind == 'ready' and not any(port['room_id'] in on_route and port['path'].endswith('.json') for port in item['exits']):
            continue
        checks.append(check)
    checks.append({'id': f"goal:{goal['module_id']}:{goal['quest'] or 'end'}",
                   'what': f"the goal: {goal['place']} passes (its rooms: {', '.join(goal['rooms'][:6])}); the run ends there"})
    return {**finish, 'checks': checks, 'goal': goal}


def as_module(module_id, doc, keep=None):
    """A saved module in the form the engine's level insertion reads. `keep`: only these rooms (the ghost)."""
    rooms = []
    for room in doc.get('rooms') or []:
        if keep is not None and room.get('id') not in keep:
            continue
        copy = {key: value for key, value in room.items() if key not in ('ui', 'telemetry', 'id')}
        copy['room_id'] = room['id']
        copy['depends_on'] = list(dict.fromkeys(_source_of(dep) for dep in room.get('depends_on') or []
                                                if keep is None or _source_of(dep) in keep))
        rooms.append(copy)
    return {'module_id': str(module_id), 'name': str(doc.get('label') or module_id), 'rooms': rooms}


def order_wanted(wanted, sources):
    """The wanted modules in the order they must run: one that feeds another comes first. None on a cycle."""
    feeds = {module_id: set() for module_id in wanted}
    for (module_id, _path), source in sources.items():
        if isinstance(source, dict) and source.get('kind') == 'result' and source.get('module_id') in feeds and module_id in feeds:
            feeds[module_id].add(source['module_id'])
    ordered = []
    while feeds:
        ready = [module_id for module_id in wanted if module_id in feeds and not feeds[module_id] - set(ordered)]
        if not ready:
            return None
        ordered.extend(ready)
        for module_id in ready:
            feeds.pop(module_id)
    return ordered


def finish_line(pieces, wanted, sources, items, example):
    """The check for the whole request, stated before any room is chosen. Returns the statement and the
    reasons it cannot be stated ('' when it can)."""
    by_id = {item['module_id']: item for item in items}
    checks, missing = [], []
    for module_id in wanted:
        item = by_id[module_id]
        for port in item['exits']:
            checks.append({'id': f'exit:{module_id}:{port["path"]}', 'what': f"{item['label']}: {port['path']} exists and passes its own exit checks"})
        if item['product']:
            checks.append({'id': f'product:{module_id}', 'what': f"{item['label']}: its piece {item['product']['path']} is not empty"})
        checks.append({'id': f'ready:{module_id}', 'what': f"{item['label']}: its receipt does not say \"not ready\""})
        for path in item['starters']:
            if path == 'in/task.txt':
                continue
            source = sources.get((module_id, path))
            if source is None:
                missing.append({'module_id': module_id, 'label': item['label'], 'file': path})
            else:
                checks.append({'id': f'starts:{module_id}:{path}', 'what': f"{item['label']} starts from {_source_words(source, by_id)} as {path}", 'source': source})
    if example:
        checks.append({'id': 'example', 'what': 'run on the example\'s "before", the piece reproduces the example\'s "after" (compared by script, line by line)'})
    return {'stated_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'request_sha256': next(p['sha256'] for p in pieces if p['id'] == 'R1'),
            'results': list(wanted), 'checks': checks, 'missing': missing}


def _source_words(source, by_id):
    if source.get('kind') == 'piece':
        return 'the pasted block ' + str(source.get('piece')) if source.get('piece') != 'W1' else 'the request itself'
    return 'the piece ' + str((by_id.get(source.get('module_id')) or {}).get('label') or source.get('module_id')) + ' makes'


def _lines(text):
    return [' '.join(line.split()) for line in str(text).splitlines() if line.strip()]


def score_against_known(known, got):
    """A tracer shot's score, by script: for each file with a known answer, the share of its lines that the
    run's file has too (spaces squeezed, order ignored). 1.0 is every known line reproduced."""
    files, total, hit = [], 0, 0
    for path, text in sorted((known or {}).items()):
        want, have = _lines(text), set(_lines((got or {}).get(path, '')))
        same = sum(1 for line in want if line in have)
        total += len(want)
        hit += same
        files.append({'path': path, 'known_lines': len(want), 'reproduced': same, 'present': path in (got or {})})
    return {'files': files, 'known_lines': total, 'reproduced': hit, 'score': round(hit / total, 3) if total else None}


def predictions(rows, history):
    """Before a run, for every room: will its gate clear, and on what basis. `history` maps a module room to
    (cleared, runs) from recorded runs of its module. Written down before the run; compared afterwards."""
    said = []
    for row in rows:
        cleared, runs = (history or {}).get((row['module_id'], row['room_id']), (0, 0))
        if row.get('drafted'):
            said.append({**_key(row), 'predicted': 'unknown', 'basis': 'drafted room: no history'})
        elif runs:
            said.append({**_key(row), 'predicted': 'clear' if cleared == runs else 'may refuse',
                         'basis': f'cleared {cleared} of {runs} recorded runs of its module'})
        else:
            said.append({**_key(row), 'predicted': 'clear', 'basis': 'a room of an installed module; no run of it recorded here'})
    return said


def _key(row):
    return {'module_id': row['module_id'], 'room_id': row['room_id']}


def compare_predictions(said, verdicts):
    """`verdicts` maps (module_id, room_id) to True (cleared), False (refused) or None (never reached)."""
    surprises, right = [], 0
    for item in said:
        verdict = verdicts.get((item['module_id'], item['room_id']))
        expected = {'clear': True, 'may refuse': None, 'unknown': None}[item['predicted']]
        if verdict is None:
            continue
        if expected is None or expected == verdict:
            right += 1
        else:
            surprises.append({**item, 'verdict': 'cleared' if verdict else 'refused'})
    return {'compared': right + len(surprises), 'as_predicted': right, 'surprises': surprises}


# The outer step: reads the record of one run and decides. A fixed table, no model.
def step_back(stage, ran, finish, tracer, budget_left, other_route):
    if ran.get('state') != 'CLEARED':
        # a refused room ends the path with a stop report; another route is named, never taken silently
        return {'direction': 'STOP', 'why': f'{stage}: a room was refused' + (f'; another route: {other_route}' if other_route else '; no other route is known')
                + ('' if budget_left > 0 else '; the run budget is spent')}
    if stage == 'tracer':
        if tracer and tracer.get('must_match') and tracer.get('score') is not None and tracer['score'] < 0.8:
            return {'direction': 'STOP', 'why': f"tracer: the route cleared its gates on your example's before but reproduced only {tracer['score']:.0%} of its after"}
        return {'direction': 'GO ON', 'why': 'tracer: gates cleared on the stand-in' + (f"; {tracer['score']:.0%} of the recorded lines came out the same (a piece a model writes is not expected to repeat line for line)" if tracer and tracer.get('score') is not None else '')}
    if stage == 'ghost':
        return {'direction': 'GO ON', 'why': 'ghost: every gate on the thinnest route cleared on the real request; the deferred rooms go back in'}
    if finish and not finish.get('passed'):
        return {'direction': 'STOP', 'why': f'{stage}: every gate cleared but the finish line did not pass: ' + '; '.join(c['what'] for c in finish['checks'] if not c['ok'])[:300]}
    return {'direction': 'CONCLUDE', 'why': f'{stage}: every gate cleared and the finish line passed'}


def stop_report(stage, wrong, tries, other_routes):
    """What the person is told when a path stops: the exact room and check, the tries, another route."""
    return {'stage': stage, 'room': (wrong or {}).get('label') or (wrong or {}).get('room_id'), 'check': (wrong or {}).get('summary') or 'no reason was recorded',
            'tries': tries, 'other_routes': list(other_routes)}


PLANNER_SEES = ('request', 'request+menu', 'request+menu+documents')


def planner_packet(pieces, items, sees, peek=300, gates=False):
    """What the planner is shown, by the owner's setting. Nothing else of the message or the install goes."""
    request = next(p['text'] for p in pieces if p['id'] == 'R1')
    packet = {'request': request}
    if sees == 'request':
        return packet
    packet['menu'] = [{'id': item['module_id'], 'makes': item['what_for'] or item['label'],
                       'starts_from': [path.rsplit('/', 1)[-1] for path in item['starters'] if path != 'in/task.txt'],
                       **({'gates_on_the_way': item.get('gates') or []} if gates else {})}
                      for item in items if item['what_for'] and item['made_by'] != 'pathfinder' and not item['module_id'].startswith(('path_', 'made_'))]
    blocks = []
    for piece in pieces:
        if piece['kind'] != 'material':
            continue
        block = {'id': piece['id'], 'lines': piece['lines'], 'shape': piece['shape']}
        if sees == 'request+menu+documents':
            block['text'] = piece['text']
        elif peek:
            block['it_starts'] = piece['text'][:int(peek)]
        blocks.append(block)
    packet['pasted_with_the_request'] = blocks
    packet['example_given'] = any(p['kind'] == 'example-before' for p in pieces) and any(p['kind'] == 'example-after' for p in pieces)
    return packet


def planner_prompt(packet):
    if 'menu' not in packet:
        return ('You are the pathfinder of a DungeonOS install: you plan, you do not do the work. Below is one request. '
                'Name the separate steps it asks for, in the order they must be done, each as a short phrase saying what the '
                'step makes. Answer with one JSON object and nothing else: {"steps": [{"makes": "...", "works_from": '
                '"pasted material" | "the step before" | "the request itself"}]}.\n\n' + json.dumps(packet, ensure_ascii=False, indent=1))
    return ('You are the pathfinder of a DungeonOS install: you plan and pick, you do not do the work. Below are one request, '
            'the MENU of results this install can already make (each made by tested rooms), and what was pasted with the '
            'request. Pick from the menu only. Rules: pick a result only when the request asks for a thing of that kind, as '
            'its end result or as a step on the way; pick as few as do the request; never invent an id; if nothing on the '
            'menu is asked for, pick none. For every picked result, say where each of its starter files comes from: a '
            'pasted block by its id, another picked result ("result:<id>") when the request says to work from what that '
            'step makes, "request" only when the request text itself IS that file (never as a stand-in for a file the '
            'person did not paste), or "missing" when nothing on hand is that file. If the request asks for something no '
            'menu result is, say what in not_covered. '
            + ('THE GOAL: each menu result lists gates_on_the_way, the stages it passes in order on the way to its end. '
               'When the request asks only for what one of those stages makes and says not to go further (for example '
               'only a plan, not the finished piece), name that gate in "goal" with the id of the LAST picked result; the '
               'run then stops at that gate. Otherwise leave goal null: the goal is the end of the last picked result. '
               if any('gates_on_the_way' in row for row in packet.get('menu') or []) else '')
            + 'Answer with one JSON object and nothing else:\n'
            '{"wanted": ["<menu id>", ...], "starts_from": [{"result": "<menu id>", "file": "<file name>", "from": "<block id>" | '
            '"result:<menu id>" | "request" | "missing"}], '
            + ('"goal": null | {"result": "<menu id>", "gate": "<one of its gates_on_the_way>"}, '
               if any('gates_on_the_way' in row for row in packet.get('menu') or []) else '')
            + '"not_covered": "" , "why": "<one line>"}\n\n'
            + json.dumps(packet, ensure_ascii=False, indent=1))


def read_json_answer(text):
    """The outermost JSON object in a planner's answer, or None."""
    text = str(text or '')
    start, end = text.find('{'), text.rfind('}')
    if not 0 <= start < end:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def check_plan(answer, pieces, items):
    """The script's gate on a planner's answer. Returns (plan, reasons). plan is None when the answer cannot be
    used: a result that is not on the menu, a starter file with no source or two, a source that does not exist,
    a step that feeds itself."""
    by_id = {item['module_id']: item for item in items}
    blocks = {p['id'] for p in pieces if p['kind'] == 'material'}
    reasons = []
    if not isinstance(answer, dict) or not isinstance(answer.get('wanted'), list):
        return None, ['the answer has no list of wanted results']
    wanted = list(dict.fromkeys(str(m) for m in answer['wanted']))
    for module_id in wanted:
        if module_id not in by_id:
            reasons.append(f'{module_id} is not on the menu')
    if reasons:
        return None, reasons
    sources = {}
    for row in answer.get('starts_from') or []:
        if not isinstance(row, dict):
            continue
        module_id, name, origin = str(row.get('result')), str(row.get('file') or '').rsplit('/', 1)[-1], str(row.get('from') or '')
        if module_id not in wanted:
            continue
        path = next((p for p in by_id[module_id]['starters'] if p.rsplit('/', 1)[-1] == name and p != 'in/task.txt'), None)
        if path is None:
            reasons.append(f'{name} is not a starter file of {module_id}')
        elif (module_id, path) in sources:
            reasons.append(f'{name} of {module_id} was given two sources')
        elif origin in blocks:
            sources[(module_id, path)] = {'kind': 'piece', 'piece': origin, 'by': 'planner'}
        elif origin == 'missing':
            continue  # no source: the finish line will name the file as missing
        elif origin == 'request':
            # the request can only be a text file's content, and only when nothing was pasted that could be it
            if path.lower().endswith(('.md', '.txt')) and (path == 'in/request.md' or not blocks):
                sources[(module_id, path)] = {'kind': 'piece', 'piece': 'W1', 'by': 'planner'}
        elif origin.startswith('result:') and origin[7:] in wanted and origin[7:] != module_id and by_id[origin[7:]]['product']:
            sources[(module_id, path)] = {'kind': 'result', 'module_id': origin[7:], 'by': 'planner'}
        else:
            reasons.append(f'{name} of {module_id} was given a source that does not exist: {origin[:60]}')
    if reasons:
        return None, reasons
    if wanted and order_wanted(wanted, sources) is None:
        return None, ['the picked results would each have to start from the other']
    goal, goal_dropped = None, ''
    named = answer.get('goal')
    if isinstance(named, dict) and wanted:
        last = (order_wanted(wanted, sources) or wanted)[-1]
        module_id, gate = str(named.get('result')), str(named.get('gate') or '')
        if module_id != last:
            goal_dropped = f'the goal names {module_id}, which is not the last picked result ({last})'
        elif gate not in (by_id[module_id].get('gates') or []):
            goal_dropped = f'{gate[:60]} is not a gate of {module_id}'
        else:
            goal = {'module_id': module_id, 'quest': gate}
    return {'wanted': wanted, 'sources': sources, 'more': 'yes' if str(answer.get('not_covered') or '').strip() else 'no',
            'goal': goal, 'goal_dropped': goal_dropped,
            'not_covered': str(answer.get('not_covered') or '').strip()[:300], 'why': str(answer.get('why') or '').strip()[:300]}, []


# ---------------------------------------------------------------------------------------------------------
# Rooms (a model answers one label)

ASKED_MISSION = (
    'in/request.json holds one request. {offer} describes one result that a saved module can make. One question: '
    'does doing the request involve making a thing of that kind, either as what is handed over at the end or as a '
    'step on the way to it? Read the description only for WHAT KIND OF THING the module makes, such as a memo, a '
    'diagram, an explanation of code or a reconciliation. The answer is yes when the request asks for a thing of '
    'that kind, even when the description says it is made from material the request does not mention: the '
    'material may come from another step of the same request. Answer with one label, never a sentence. "yes": '
    'the request asks for a thing of that kind. "no": it does not. Write {out} as one JSON object with the one '
    'key "{key}", for example {{"{key}": "yes"}} or {{"{key}": "no"}}.')

FITS_MISSION = (
    'in/request.json holds one request. {need} names one file that one job of that request starts from and says '
    'what the job is. {thing} shows the start of some material that was pasted with the request. One question: is '
    'this pasted material what that job is to work from? The file name is only a name; what counts is what the '
    'request says and what the material is. Answer with one label, never a sentence. "yes": this job works from '
    'this material. "no": this material is for some other job, or is not what this job works from. Write {out} '
    'as one JSON object with the one key "{key}", for example {{"{key}": "yes"}} or {{"{key}": "no"}}.')

FOLLOWS_MISSION = (
    'in/request.json holds one request that has more than one step. {steps} names two of its steps, FIRST and '
    'SECOND, by what each makes. One question: does the request say that the SECOND step is to be done from what '
    'the FIRST step makes (words such as "then", "from that", "based on it", "of the result")? Answer with one '
    'label, never a sentence. "yes": the SECOND step works from what the FIRST step makes. "no": the SECOND step '
    'works from something else, such as material pasted with the request. Write {out} as one JSON object with '
    'the one key "{key}", for example {{"{key}": "yes"}} or {{"{key}": "no"}}.')

SAME_MISSION = (
    'in/request.json holds one request. {pair} describes two results, A and B, that saved modules can make from the '
    'same material. One question: do A and B do two different parts of the request, or the same part? Answer with '
    'one label, never a sentence. "both": the request has one part that A does and a different part that B does. '
    '"one": A and B would each do the same part of the request, so only one of them is needed. Write {out} as one '
    'JSON object with the one key "{key}", for example {{"{key}": "both"}} or {{"{key}": "one"}}.')

MORE_MISSION = (
    'in/request.json holds one request. in/covered.json lists the results that will be made for it. One question: '
    'does the request ask for anything that none of those results is? Answer with one label, never a sentence. '
    '"no": the listed results are everything the request asks for. "yes": the request also asks for something '
    'that is not on the list. Write out/more.json as one JSON object with the one key "more", for example '
    '{"more": "no"} or {"more": "yes"}.')


def _one_label_room(room_id, label, mission, inputs, out, key, allowed, alias):
    return {'id': room_id, 'label': label, 'skill': 'dungeonos/pathfinder-scout-run', 'mission': mission, 'inputs': list(inputs),
            'outputs': [out], 'checks': [{'path': out, 'kind': 'json_one_of', 'expected': {'key': key, 'allowed': list(allowed)}}],
            'model': alias, 'model_tier': 'system_1_local', 'sandbox': 'ro', 'depends_on': []}


def asked_room(number, alias):
    offer, out = f'in/offer-{number:02d}.json', f'out/asked-{number:02d}.json'
    return _one_label_room(f'asked-{number:02d}', 'One result: yes or no', ASKED_MISSION.format(offer=offer, out=out, key='asked'),
                           ['in/request.json', offer], out, 'asked', ['yes', 'no'], alias)


def fits_room(number, alias):
    need, thing, out = f'in/need-{number:02d}.json', f'in/thing-{number:02d}.json', f'out/fits-{number:02d}.json'
    return _one_label_room(f'fits-{number:02d}', 'One file, one thing: yes or no', FITS_MISSION.format(need=need, thing=thing, out=out, key='fits'),
                           ['in/request.json', need, thing], out, 'fits', ['yes', 'no'], alias)


def follows_room(number, alias):
    steps, out = f'in/steps-{number:02d}.json', f'out/follows-{number:02d}.json'
    return _one_label_room(f'follows-{number:02d}', 'Two steps: does the second work from the first', FOLLOWS_MISSION.format(steps=steps, out=out, key='follows'),
                           ['in/request.json', steps], out, 'follows', ['yes', 'no'], alias)


def first_mentioned(request, shared):
    """Which result the request speaks of first, by script: `shared` maps a result to the telling words it
    shares with the request (word stems); the result whose earliest such word comes first. None on a tie."""
    low = str(request).lower()
    where = {}
    for name, words in shared.items():
        spots = [low.find(word) for word in words if low.find(word) >= 0]
        where[name] = min(spots) if spots else len(low) + 1
    ordered = sorted(where, key=where.get)
    return ordered[0] if len(ordered) > 1 and where[ordered[0]] < where[ordered[1]] else (ordered[0] if len(ordered) == 1 else None)


def near_the_leader(rows, limit):
    """The script's shortlist: results that share telling words with the request and are not far behind the one
    that shares most (at least half its score, rounded up). The rest are recorded as not asked about."""
    scored = [row for row in rows if row['score'] > 0]
    if not scored:
        return [], []
    bar = (max(row['score'] for row in scored) + 1) // 2
    return [row for row in scored if row['score'] >= bar][:limit], [row for row in scored if row['score'] < bar]


def same_room(number, alias):
    pair, out = f'in/pair-{number:02d}.json', f'out/same-{number:02d}.json'
    return _one_label_room(f'same-{number:02d}', 'Two results: both or one', SAME_MISSION.format(pair=pair, out=out, key='same'),
                           ['in/request.json', pair], out, 'same', ['both', 'one'], alias)


def more_room(alias):
    return _one_label_room('more', 'Anything else asked: yes or no', MORE_MISSION, ['in/request.json', 'in/covered.json'],
                           'out/more.json', 'more', ['no', 'yes'], alias)


def settle_sources(files, things, answers, wanted):
    """What each starter file starts from, by script, from the yes/no answers. `files`: [(module_id, path)].
    `things`: {thing id: source}. `answers`: {(module_id, path, thing id): 'yes'/'no'/None}. A pasted block is
    step said to feed this file is taken before a pasted block; two of either both answered yes is left open."""
    sources, open_files = {}, []
    for module_id, path in files:
        said_yes = [thing for thing in things if answers.get((module_id, path, thing)) == 'yes']
        blocks = [thing for thing in said_yes if things[thing]['kind'] == 'piece']
        results = [thing for thing in said_yes if things[thing]['kind'] == 'result' and things[thing]['module_id'] != module_id
                   and things[thing]['module_id'] in wanted]
        if len(results) == 1:
            sources[(module_id, path)] = {**things[results[0]], 'by': 'room: this step works from what that step makes'}
        elif not results and len(blocks) == 1:
            sources[(module_id, path)] = {**things[blocks[0]], 'by': 'room: this pasted block is this file'}
        else:
            open_files.append({'module_id': module_id, 'file': path, 'said_yes': said_yes})
    return sources, open_files


# ---------------------------------------------------------------------------------------------------------
# Engine

_HELD = (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError)
_ENDED = ('CLEARED', 'ANDON', 'FAILED')


def _setting(service, key, default=None):
    value = (getattr(service, 'config', None) or {}).get(key)
    return default if value is None else value


def on(service):
    return _setting(service, 'pathfinder_design') == 'scout_run'


def _alias(service):
    config = service.config
    return (config.get('path_planner_model') or config.get('front_door_model') or config.get('designer_model') or config.get('default_model'))


def planner_route(service):
    """The planner the owner chose, or None for the small local question rooms."""
    name = _setting(service, 'pathfinder_planner', 'rooms')
    if name in (None, '', 'rooms'):
        return None
    routes = _setting(service, 'pathfinder_planners', {}) or {}
    route = routes.get(name) if isinstance(routes, dict) else None
    if route is None and name in (service.config.get('models') or {}):
        route = {'kind': 'route', 'alias': name}
    if not isinstance(route, dict) or route.get('kind') not in ('command', 'route'):
        raise ValueError(f'pathfinder_planner names "{name}", which is neither an entry of pathfinder_planners nor a model route')
    sees = _setting(service, 'pathfinder_planner_sees', 'request+menu')
    if sees not in PLANNER_SEES:
        raise ValueError('pathfinder_planner_sees must be one of: ' + ', '.join(PLANNER_SEES))
    return {'name': str(name), 'sees': sees, 'privacy_filter': _setting(service, 'pathfinder_planner_privacy_filter', False) is True,
            'peek': _setting(service, 'pathfinder_planner_peek_chars', 300), **route}


def _run_planner_command(route, prompt, folder):
    """One planning question to any program the owner configured. The program's own sign-in is its own; this
    passes no key, token or password and reads none."""
    import os
    import subprocess
    from pathlib import Path
    argv = [str(part) for part in route.get('argv') or []]
    if not argv:
        raise ValueError('the planner command has no argv')
    by_arg = route.get('prompt', 'stdin') == 'arg'
    if by_arg:
        if not any('{prompt}' in part for part in argv):
            raise ValueError('a planner command that takes the question as an argument needs "{prompt}" in its argv')
        argv = [part.replace('{prompt}', prompt) for part in argv]
    cwd = Path(str(route.get('cwd') or folder))
    cwd.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, **{str(k): str(v) for k, v in (route.get('env') or {}).items()}}
    if argv[0].lower().endswith('.exe') and 'WSL_INTEROP' not in env:
        # a Windows program started from a Linux service inside WSL: point at a live interop socket
        sockets = sorted(Path('/run/WSL').glob('*_interop'), key=lambda p: p.stat().st_mtime, reverse=True) if Path('/run/WSL').is_dir() else []
        if sockets:
            env['WSL_INTEROP'] = str(sockets[0])
    answer_file = None
    how = str(route.get('answer') or 'stdout')
    if how.startswith('file:'):
        answer_file = cwd / how[5:]
        if answer_file.exists():
            answer_file.unlink()
    done = subprocess.run(argv, input=None if by_arg else prompt.encode('utf-8'), stdin=subprocess.DEVNULL if by_arg else None,
                          capture_output=True, cwd=str(cwd), env=env, timeout=int(route.get('timeout_seconds') or 180))
    out = done.stdout.decode('utf-8', errors='replace')
    if answer_file is not None:
        return answer_file.read_text(encoding='utf-8', errors='replace') if answer_file.is_file() else ''
    if how.startswith('json:'):
        try:
            return str(json.loads(out).get(how[5:]) or '')
        except (ValueError, AttributeError):
            return out
    return out


def _ask_planner(service, route, pieces, items, record):
    """The planner's plan, checked by script. None (with the reason logged) when it gave nothing usable."""
    began = time.monotonic()
    packet = planner_packet(pieces, items, route['sees'], route.get('peek') or 0, gates=_setting(service, 'pathfinder_goal', 'module') == 'gate')
    prompt = planner_prompt(packet)
    said = {'route': route['name'], 'kind': route['kind'], 'sees': route['sees'], 'privacy_filter': route['privacy_filter'],
            'sent_bytes': len(prompt.encode('utf-8')), 'sent_sha256': _sha(prompt)}
    receipt = None
    try:
        if route['privacy_filter']:
            from .privacy_filter import CloudFilter
            cloud = CloudFilter(service)
            prompt, receipt = cloud.sanitize(prompt, scope_id=record.path_id, worker_root=str(record.folder))
        if route['kind'] == 'command':
            raw = _run_planner_command(route, prompt, record.folder / 'planner')
        else:
            event = service.models.generate(route['alias'], 'dungeon-designer', prompt, response_schema={'type': 'object'})
            raw = event.get('text') or ''
        if receipt is not None:
            raw = cloud.restore(raw, receipt, scope_id=record.path_id, worker_root=str(record.folder))
    except Exception as error:  # noqa: BLE001  whatever the planner route did, the local rooms can still plan
        record.log('planner gave nothing', **said, why=f'{type(error).__name__}: {error}'[:300], seconds=round(time.monotonic() - began, 1))
        return None, {**said, 'why': f'{type(error).__name__}: {error}'[:200]}
    answer = read_json_answer(raw)
    record.write('planner-answer.json', {'asked': said, 'answer': answer, 'raw_bytes': len(str(raw).encode('utf-8'))})
    said['seconds'] = round(time.monotonic() - began, 1)
    if answer is not None and 'menu' not in packet:
        steps = [str(s.get('makes') or '')[:200] for s in answer.get('steps') or [] if isinstance(s, dict)]
        record.log('planner named the steps', **said, steps=steps)
        return ({'steps': steps} if steps else None), said
    plan, reasons = check_plan(answer, pieces, items)
    if plan is None:
        record.log('planner answer refused by script', **said, reasons=reasons[:6])
        return None, {**said, 'why': '; '.join(reasons)[:200]}
    record.log('planned by the planner', **said, wanted=plan['wanted'], not_covered=plan['not_covered'], why=plan['why'],
               sources={f'{m}:{p}': s for (m, p), s in plan['sources'].items()})
    return plan, said


def _docs(service):
    """Every saved module's own file, the builder tools left out (the module picker's rule)."""
    from . import module_picker
    kept = {}
    for card in module_picker.cards(service):
        try:
            kept[card['module_id']] = (card, json.loads((service.dungeon_map.boards_dir / (card['module_id'] + '.json')).read_text(encoding='utf-8')))
        except (OSError, ValueError):
            continue
    return kept


def menu(service):
    """The menu: every installed module as a row, and every room by what it does."""
    docs = _docs(service)
    items = [menu_item(module_id, doc) for module_id, (_card, doc) in docs.items()]
    rows = [row for module_id, (_card, doc) in docs.items() for row in room_rows(module_id, doc)]
    return {'items': items, 'rooms': rows, 'docs': docs}


class Record:
    """A path's record: state kept in files, an append-only log. The rooms never read it."""

    def __init__(self, service, path_id):
        from pathlib import Path
        self.folder = Path(service.root) / 'pathfinder' / 'paths' / path_id
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path_id = path_id
        self.began = time.monotonic()

    def log(self, event, **more):
        line = {'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 't': round(time.monotonic() - self.began, 2), 'event': event, **more}
        with (self.folder / 'log.jsonl').open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(line, ensure_ascii=False, default=str) + '\n')
        return line

    def write(self, name, value):
        (self.folder / name).write_text(json.dumps(value, ensure_ascii=False, indent=1, default=str), encoding='utf-8')


def _ask_rooms(service, rooms, starter, goal):
    """Rooms that read nothing of one another, side by side. Returns {room id: what it wrote or None}, the run."""
    from pathlib import Path
    board = {'dungeon_id': 'pathfinder_scout_run', 'label': 'Pathfinder: what is asked', 'rooms': rooms}
    payload = {'board_id': 'active', 'board': board, 'goal': goal, 'starter_files': starter, 'max_steps': 2 * len(rooms) + 4,
               'script': [{'action': 'ENTER_ROOM', 'room_id': room['id']} for room in rooms] + [{'action': 'FINISH_DUNGEON'}]}
    side = len(rooms) > 1 and hasattr(service.pathfinder, 'run_side_by_side')
    result = service.pathfinder.run_side_by_side(payload) if side else service.pathfinder.run_from_board(payload)
    wrote = {}
    for room in rooms:
        try:
            wrote[room['id']] = json.loads((Path(str(result.get('checkpoint_dir'))) / room['outputs'][0]).read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            wrote[room['id']] = None
    return wrote, result.get('run_id')


def _what_is_wanted(service, pieces, items, record):
    """Shortlist by script, then one yes/no room per shortlisted result. Returns {module_id: 'yes'/'no'/None},
    the shortlist rows (with the script's scores) and the run."""
    from . import module_picker
    cards = [card for card, _doc in _docs(service).values()]
    picker_pieces = module_picker.cut_message(next(p['text'] for p in pieces if p['id'] == 'W1'))
    rows = [row for row in module_picker.score(picker_pieces, cards) if row['offered'] and row['kind'] != 'kept path']
    limit = int(_setting(service, 'pathfinder_shortlist', 6))
    short, behind = near_the_leader(rows, limit)
    record.log('shortlist', by='script: telling words shared with the request; at least half the leader\'s score', of=len(rows),
               rows=[{'module_id': row['module_id'], 'score': row['score'], 'shared': row['shared']} for row in short],
               not_asked_about=[{'module_id': row['module_id'], 'score': row['score']} for row in behind])
    if not short:
        return {}, [], None
    by_id = {item['module_id']: item for item in items}
    request = next(p['text'] for p in pieces if p['id'] == 'R1')
    starter = {'in/request.json': json.dumps({'request': request[:1400]}, ensure_ascii=False)}
    rooms = []
    for number, row in enumerate(short, 1):
        item = by_id[row['module_id']]
        starter[f'in/offer-{number:02d}.json'] = json.dumps({'result': item['what_for'] or item['label']}, ensure_ascii=False)
        rooms.append(asked_room(number, _alias(service)))
    wrote, run_id = _ask_rooms(service, rooms, starter, 'Say whether one result is asked for.')
    answers = {}
    for number, row in enumerate(short, 1):
        said = wrote.get(f'asked-{number:02d}')
        answers[row['module_id']] = said.get('asked') if isinstance(said, dict) else None
    record.log('asked', answers=answers, run_id=run_id)
    return answers, short, run_id


def _find_sources(service, pieces, wanted, items, record, short=()):
    """Where each wanted result's starter file comes from: one yes/no room per (file, thing on hand), side by
    side; a script settles it from the answers. Returns the sources and the files left open."""
    by_id = {item['module_id']: item for item in items}
    material = [p for p in pieces if p['kind'] == 'material']
    sources, files = {}, []
    for module_id in wanted:
        for path in by_id[module_id]['starters']:
            if path == 'in/task.txt':
                continue
            if path == 'in/request.md':
                sources[(module_id, path)] = {'kind': 'piece', 'piece': 'W1', 'by': 'script: the file is the request itself'}
            else:
                files.append((module_id, path))
    if not files:
        return sources, []
    request_file = json.dumps({'request': next(p['text'] for p in pieces if p['id'] == 'R1')[:1400]}, ensure_ascii=False)
    things, answers, runs = {}, {}, []
    # 1. does one step work from what another step makes? one yes/no per ordered pair of wanted results
    givers = [m for m in wanted if by_id[m]['product']]
    pairs = [(first, second) for second in dict.fromkeys(m for m, _p in files) for first in givers if first != second]
    said_follows = {}
    if pairs:
        rooms, starter = [], {'in/request.json': request_file}
        for number, (first, second) in enumerate(pairs, 1):
            starter[f'in/steps-{number:02d}.json'] = json.dumps({'FIRST': by_id[first]['what_for'] or by_id[first]['label'],
                                                                 'SECOND': by_id[second]['what_for'] or by_id[second]['label']}, ensure_ascii=False)
            rooms.append(follows_room(number, _alias(service)))
        wrote, run_id = _ask_rooms(service, rooms, starter, 'Say whether one step works from another.')
        runs.append(run_id)
        for number, pair in enumerate(pairs, 1):
            said = wrote.get(f'follows-{number:02d}')
            said_follows[pair] = said.get('follows') if isinstance(said, dict) else None
        # both directions said yes: a script settles it by which result the request speaks of first
        shared = {row['module_id']: row.get('shared') or [] for row in short}
        request_text = next(p['text'] for p in pieces if p['id'] == 'R1')
        for (first, second), label in list(said_follows.items()):
            if label == 'yes' and said_follows.get((second, first)) == 'yes':
                leader = first_mentioned(request_text, {first: shared.get(first, []), second: shared.get(second, [])})
                if leader in (first, second):
                    loser_pair = (second, first) if leader == first else (first, second)
                    said_follows[loser_pair] = 'no'
                    record.log('step order settled by script', pair=[first, second], first=leader, rule='the result the request speaks of first is the first step')
        for (first, second), label in said_follows.items():
            key = 'S:' + first
            things[key] = {'kind': 'result', 'module_id': first}
            for module_id, path in files:
                if module_id == second:
                    answers[(module_id, path, key)] = label
    fed = {(m, p) for (m, p, k), label in answers.items() if label == 'yes'}
    # 2. a pasted block, for each file no step feeds: one yes/no per (file, block)
    rooms, starter, asked = [], {'in/request.json': request_file}, []
    for piece in material:
        things[piece['id']] = {'kind': 'piece', 'piece': piece['id']}
    for module_id, path in files:
        if (module_id, path) in fed:
            continue
        for piece in material:
            number = len(asked) + 1
            starter[f'in/need-{number:02d}.json'] = json.dumps({'file': path.rsplit('/', 1)[-1], 'the_job': by_id[module_id]['what_for'] or by_id[module_id]['label']}, ensure_ascii=False)
            starter[f'in/thing-{number:02d}.json'] = json.dumps({'pasted_material_lines': piece['lines'], 'it_starts': piece['text'][:400]}, ensure_ascii=False)
            rooms.append(fits_room(number, _alias(service)))
            asked.append((module_id, path, piece['id']))
    if rooms:
        wrote, run_id = _ask_rooms(service, rooms, starter, 'Say whether one pasted block is one file.')
        runs.append(run_id)
        for number, triple in enumerate(asked, 1):
            said = wrote.get(f'fits-{number:02d}')
            answers[triple] = said.get('fits') if isinstance(said, dict) else None
    found, open_files = settle_sources(files, things, answers, wanted)
    # a step cannot both feed and be fed by the same step: a pair answered yes both ways is left open
    for (module_id, path), source in list(found.items()):
        if source.get('kind') == 'result' and any(m == source['module_id'] and s.get('kind') == 'result' and s.get('module_id') == module_id
                                                  for (m, _p), s in found.items()):
            found.pop((module_id, path))
            open_files.append({'module_id': module_id, 'file': path, 'said_yes': ['each step was said to work from the other']})
    sources.update(found)
    record.log('sources', runs=runs, answers={f'{m}:{p}:{k}': v for (m, p, k), v in answers.items()},
               settled={f'{m}:{p}': s for (m, p), s in found.items()}, open=open_files)
    return sources, open_files


def _same_part(service, pieces, wanted, sources, short, items, record):
    """Two wanted results that start from the same pasted block and neither feeds the other: does the request
    ask for both, or are they two ways of doing one thing? One room per such pair. "one": the result the script
    scored higher stays, the other is recorded as another route."""
    by_id = {item['module_id']: item for item in items}
    score = {row['module_id']: row['score'] for row in short}
    block_of = {}
    for (module_id, _path), source in sources.items():
        if source.get('kind') == 'piece':
            block_of.setdefault(source['piece'], [])
            if module_id not in block_of[source['piece']]:
                block_of[source['piece']].append(module_id)
    pairs = [(a, b) for mods in block_of.values() for i, a in enumerate(mods) for b in mods[i + 1:]]
    if not pairs:
        return list(wanted), []
    request = next(p['text'] for p in pieces if p['id'] == 'R1')
    starter = {'in/request.json': json.dumps({'request': request[:1400]}, ensure_ascii=False)}
    rooms = []
    for number, (a, b) in enumerate(pairs, 1):
        starter[f'in/pair-{number:02d}.json'] = json.dumps({'A': by_id[a]['what_for'] or by_id[a]['label'], 'B': by_id[b]['what_for'] or by_id[b]['label']}, ensure_ascii=False)
        rooms.append(same_room(number, _alias(service)))
    wrote, run_id = _ask_rooms(service, rooms, starter, 'Say whether two results are one thing or two.')
    dropped, said_all = [], {}
    for number, (a, b) in enumerate(pairs, 1):
        said = wrote.get(f'same-{number:02d}')
        label = said.get('same') if isinstance(said, dict) else None
        said_all[f'{a}+{b}'] = label
        if label == 'one':
            loser = b if score.get(a, 0) >= score.get(b, 0) else a
            if loser not in dropped:
                dropped.append(loser)
    record.log('same part', run_id=run_id, answers=said_all, set_aside=dropped, rule='the result the script scored higher stays')
    return [m for m in wanted if m not in dropped], dropped


def _anything_else(service, pieces, wanted, items, record):
    """One room: does the request ask for anything none of the wanted results is?"""
    by_id = {item['module_id']: item for item in items}
    request = next(p['text'] for p in pieces if p['id'] == 'R1')
    starter = {'in/request.json': json.dumps({'request': request[:1400]}, ensure_ascii=False),
               'in/covered.json': json.dumps({'results': [by_id[m]['what_for'] or by_id[m]['label'] for m in wanted]}, ensure_ascii=False)}
    wrote, run_id = _ask_rooms(service, [more_room(_alias(service))], starter, 'Say whether the request asks for anything else.')
    said = wrote.get('more')
    label = said.get('more') if isinstance(said, dict) else None
    record.log('anything else', run_id=run_id, answer=label)
    return label


def compose(service, plan, docs, keep=None):
    """The path as one board: each wanted module put in as a level by the engine's own insertion, entries
    bound to the starter files or to the result another level exports. `keep` {module_id: room ids} cuts a
    level down to its ghost. Nothing in a room is rewritten."""
    from .level_modules import insert_module_level, _exit_contract
    from .level_api import validate_level_bindings
    board = {'dungeon_id': plan['board_id'], 'label': plan['label'], 'rooms': [], 'levels': []}
    for module_id in plan['order']:
        doc = docs[module_id][1]
        only = (keep or {}).get(module_id)
        board = insert_module_level(board, as_module(module_id, doc, only), label=str(doc.get('label') or module_id))
    # each insertion returns a fresh copy of the board, so the levels are read off the last one
    level_of = {module_id: board['levels'][index] for index, module_id in enumerate(plan['order'])}
    copied = {module_id: {room['module_room_id']: room['id'] for room in board['rooms'] if room.get('level_id') == level['id']}
              for module_id, level in level_of.items()}
    by_room = {room['id']: room for room in board['rooms']}
    for module_id in plan['order']:
        level = level_of[module_id]
        for port in level['entry_ports']:
            path = port['path']
            source = plan['sources'].get(f'{module_id}:{path}')
            if path == 'in/task.txt' or source is None or source.get('kind') == 'piece':
                port['binding'] = {'kind': 'starter', 'path': plan['starter_names'].get(f'{module_id}:{path}', path)}
                continue
            giver = source['module_id']
            product = plan['products'][giver]
            room_id = copied[giver][product['room_id']]
            giver_level = level_of[giver]
            if not any(p['room_id'] == room_id and p['path'] == product['path'] for p in giver_level['exit_ports']):
                number = len(giver_level['exit_ports']) + 1
                checks = [dict(check) for check in by_room[room_id].get('checks', []) if check.get('path') == product['path']]
                giver_level['exit_ports'].append({
                    'id': f"{giver_level['id']}_exit_{number:02d}", 'room_id': room_id, 'path': product['path'],
                    'export_path': f"out/levels/{giver_level['id']}/exports/{giver_level['id']}_exit_{number:02d}/{product['path'].rsplit('/', 1)[-1]}",
                    'output_contract': None, 'checks': checks, 'check': checks[0] if checks else None, 'configured': bool(checks)})
                giver_level['exit_contract'] = _exit_contract(giver_level['exit_ports'])
            port['binding'] = {'kind': 'room', 'room_id': room_id, 'path': product['path']}
            for target in port['required_by']:
                room = by_room[target]
                if room_id not in room['depends_on']:
                    room['depends_on'].append(room_id)
                    room.setdefault('dependency_only', []).append(room_id)
                    room.setdefault('entry_binding_controls', []).append(room_id)
    validate_level_bindings(board)
    board.update(made_by='pathfinder', what_for=plan['what_for'], made_of=[{'module_id': m, 'rooms': len(copied[m])} for m in plan['order']])
    return board, copied


def _save_closed(service, board):
    """Save a board as its own file without leaving it open on screen."""
    store = service.dungeon_map
    with store.lock:
        open_id = store.active_summary()['dungeon_id']
        try:
            saved = store.save(board)
        finally:
            if open_id != board['dungeon_id']:
                store.load_board(open_id)
    return saved


def _run_board(service, board_id, text, files, *, wait=1500, record=None, stage='', continue_from=None):
    """One Test run of a saved board on the normal engine: prepared, run, followed to its end. `files`
    {starter path: text}. Returns state, ids, seconds, verified files {path: text}, and what went wrong."""
    import base64
    began = time.monotonic()
    attachments, names = [], {}
    for index, (path, text_in) in enumerate(sorted(files.items()), 1):
        name = f'f{index:02d}-' + path.rsplit('/', 1)[-1]
        attachments.append({'name': name, 'base64': base64.b64encode(str(text_in).encode('utf-8')).decode('ascii')})
        names[name] = path
    out = {'state': 'HELD', 'request_id': None, 'job_id': None, 'why': '', 'files': {}, 'wrong': None, 'wait_seconds': None, 'run_seconds': None}
    try:
        with service.dungeon_map.viewing(board_id):
            level = service.dungeon_map.load()
            prepared = service.requests.prepare(text, mode='test', attachments=attachments or None,
                                                **({'attachment_bindings': names, 'board_id': level['dungeon_id'],
                                                    'board_revision_id': level.get('revision_id')} if names else {}))
            out['request_id'] = prepared.get('request_id')
            if prepared.get('state') != 'PREPARED':
                out.update(state='NOT PREPARED', why='; '.join(str(b)[:200] for b in (prepared.get('blockers') or [])[:4])
                           or 'missing: ' + ', '.join(prepared.get('missing_inputs') or []))
                return out
            if continue_from and _setting(service, 'start_at_failed_room') is True:
                # the engine's own rule: take over the rooms that cleared unchanged in the run before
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
            result = service.requests._verified_results(out['request_id'])
            for item in result.get('files') or []:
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
    except _HELD as error:
        out.update(state='HELD', why=f'{type(error).__name__}: {error}'[:400])
    if record is not None:
        record.log('run', stage=stage, board_id=board_id, continued_from=out.get('continued_from'), continue_refused=out.get('continue_refused'),
                   **{k: out[k] for k in ('state', 'request_id', 'job_id', 'why', 'wait_seconds', 'run_seconds')},
                   files=len(out['files']))
    return out


def _verdicts(service, job_id, room_map):
    """What each room's gate said in one job: {board room id: True/False}; and tries per room."""
    verdicts, tries = {}, {}
    try:
        with (service.root / 'jobs' / job_id / 'events.jsonl').open(encoding='utf-8') as handle:
            for line in handle:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                room = room_map.get(str(event.get('room_id')), str(event.get('room_id')))
                if event.get('event') == 'room_attempt_started':
                    tries[room] = tries.get(room, 0) + 1
                elif event.get('event') == 'room_attempt_completed':
                    verdicts[room] = bool(event.get('cleared'))
    except OSError:
        pass
    return verdicts, tries


DRAFTED_FINISH = {'results': [], 'missing': [], 'checks': [
    {'id': 'spot:done', 'what': 'a fresh second look, shown only the request and the result, says the result does what was asked'},
    {'id': 'spot:added', 'what': 'a fresh second look says the result states no name, number, date, price or rule that is not in the request'}],
    'note': 'a drafted path has no installed result to check against: its finish line is the two second looks, and it is kept only when the first says yes'}


def _run_module(service, module_id, label, text, files, *, wait=1500):
    """One run of an installed module as it is (normal use when it is tested, a Test when not), followed to
    its end. `files` {starter path: text}. Returns state, ids, tested, seconds, verified files, what went wrong."""
    import base64
    from . import fox_chat
    began = time.monotonic()
    attachments, names = [], {}
    for path, body in files.items():
        name = path.rsplit('/', 1)[-1]
        attachments.append({'name': name, 'base64': base64.b64encode(str(body).encode('utf-8')).decode('ascii')})
        names[name] = path
    out = {'state': 'HELD', 'request_id': None, 'job_id': None, 'tested': None, 'why': '', 'files': {}, 'wrong': None, 'seconds': None}
    try:
        started = fox_chat.start(service, text, {'module_id': module_id, 'label': label}, attachments or None, names or None)
    except _HELD as error:
        return {**out, 'why': f'{label} did not start: {error}'[:300]}
    out.update(request_id=started.get('request_id'), job_id=started.get('job_id'), tested=started.get('tested'), mode=started.get('mode'))
    status = None
    while started.get('job_id') and time.monotonic() - began < wait:
        status = service.store.get_job(started['job_id']).status
        if status in _ENDED:
            break
        time.sleep(1.0)
    out.update(state=str(status or started.get('state')), seconds=round(time.monotonic() - began, 1))
    if status == 'CLEARED':
        try:
            for item in service.requests._verified_results(started['request_id']).get('files') or []:
                out['files'][str(item.get('path'))] = base64.b64decode(item.get('base64') or '').decode('utf-8', errors='replace')
        except _HELD:
            pass
    else:
        try:
            from .front_door import what_went_wrong
            out['wrong'] = what_went_wrong(service, started['request_id'])
        except _HELD:
            pass
        reason = ''
        try:
            reason = ' '.join(str(getattr(service.store.get_job(started['job_id']), 'andon_reason', '') or '').split())
        except _HELD:
            pass
        found = re.search(r'Acceptance check rejected: \S+', reason)
        out['why'] = str((out['wrong'] or {}).get('summary') or (found.group(0) if found else reason[-240:]) or '; '.join(started.get('blockers') or []) or 'it did not clear')[:300]
        if out['wrong'] is None:
            out['wrong'] = {'label': label, 'summary': out['why']}
    return out


def _piece_of(files, product):
    """A module's piece out of a run's verified files, by the file's own name."""
    if not product:
        return ''
    tail = product['path'].rsplit('/', 1)[-1]
    same = [text for path, text in files.items() if path.rsplit('/', 1)[-1] == tail]
    return same[0] if len(same) == 1 else next((text for path, text in files.items() if path.rsplit('/', 1)[-1] == tail and product['room_id'] in path), '')


def _room_story(service, job_id, room_map, back):
    """What happened to each room inside one run, from the run's own record: the model routes it was asked on,
    in order, and how it ended. {(module_id, room_id): {'asked_on': [...], 'cleared': bool, 'stepped_up': [...]}}"""
    story = {}
    try:
        with (service.root / 'jobs' / job_id / 'events.jsonl').open(encoding='utf-8') as handle:
            for line in handle:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                room = room_map.get(str(event.get('room_id')), str(event.get('room_id')))
                if room not in back:
                    continue
                row = story.setdefault(back[room], {'asked_on': [], 'cleared': None, 'stepped_up': [], 'reason': ''})
                kind = event.get('event')
                if kind == 'room_attempt_started' and event.get('implementation'):
                    row['asked_on'].append(str(event['implementation']))
                elif kind == 'escalation_retry':
                    row['stepped_up'].append({'from': event.get('from_model'), 'to': event.get('to_model'), 'reason': str(event.get('reason') or '')[-200:]})
                elif kind == 'room_attempt_completed':
                    row['cleared'] = bool(event.get('cleared'))
                    if not event.get('cleared'):
                        row['reason'] = ' '.join(str(event.get('detail') or '').split())[-240:]
    except OSError:
        pass
    return story


def same_output_rooms(rows, row):
    """Installed rooms of OTHER modules that make the same output file behind the same locks: the menu's other
    routes to one room's result, by exact match."""
    names = sorted(path.rsplit('/', 1)[-1] for path in row['outputs'])
    return [other for other in rows if other['module_id'] != row['module_id'] and other['kind'] == row['kind']
            and sorted(path.rsplit('/', 1)[-1] for path in other['outputs']) == names and other['locks'] == row['locks']]


def dependents(rows, room_id):
    """The rooms of one module that read, directly or through others, what a room writes."""
    found, grew = {room_id}, True
    while grew:
        grew = False
        for row in rows:
            if row['room_id'] not in found and any(dep in found for dep in row['needs']):
                found.add(row['room_id'])
                grew = True
    return found - {room_id}


def writers_of(rows, room_id):
    """The nearest model rooms a room reads from, looking back through scripts: who wrote what a script check
    judged. Level by level; the first level that has a model room is the answer."""
    by_id = {row['room_id']: row for row in rows}
    seen, level = {room_id}, list(by_id.get(room_id, {}).get('needs', []))
    while level:
        level = [rid for rid in dict.fromkeys(level) if rid in by_id and rid not in seen]
        seen.update(level)
        models = [rid for rid in level if by_id[rid]['kind'] == 'model']
        if models:
            return models
        level = [dep for rid in level for dep in by_id[rid]['needs']]
    return []


def next_players(models_cfg, escalation, step_routes, alias):
    """The routes a writer may be asked again on when a later script check refused its work: the steps of its
    ladder that are a DIFFERENT player (the same model again, with nothing new to read, would write the same),
    then pathfinder_step_routes."""
    mine = models_cfg.get(alias) or {}
    same = lambda other: (other.get('model'), other.get('endpoint')) == (mine.get('model'), mine.get('endpoint'))  # noqa: E731
    routes = [r for r in list((escalation or {}).get(alias) or []) + list(step_routes or []) if r in models_cfg and r != alias and not same(models_cfg[r])]
    return list(dict.fromkeys(routes))


def _stand_in(service, module_id):
    """A module's own made-up sample with known answers, when one was registered for it."""
    try:
        return json.loads((service.root / 'pathfinder' / 'stand-ins' / (module_id + '.json')).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _history(service, module_id):
    """(cleared, runs) per room of a module, from its stand-in record when it has one."""
    known = _stand_in(service, module_id) or {}
    return {(module_id, room_id): tuple(pair) for room_id, pair in (known.get('room_history') or {}).items()}


def check_finish(finish, ran, items, products_text):
    """The finish line, checked by script after the whole path ran."""
    by_id = {item['module_id']: item for item in items}
    checks = []
    for check in finish['checks']:
        kind, _sep, rest = check['id'].partition(':')
        ok, detail = True, ''
        if kind == 'exit':
            ok = ran.get('state') == 'CLEARED'
            detail = 'the run cleared, so every exit check passed' if ok else 'the run did not clear'
        elif kind == 'product':
            text = products_text.get(rest, '')
            ok = bool(text.strip())
            detail = f'{len(text.encode("utf-8"))} bytes'
        elif kind == 'ready':
            receipt = products_text.get('receipt:' + rest)
            ok = not (isinstance(receipt, dict) and receipt.get('ready') is False)
            detail = 'receipt says ready' if isinstance(receipt, dict) and receipt.get('ready') is True else ('receipt says NOT ready' if not ok else 'no ready field')
        elif kind == 'goal':
            ok = ran.get('state') == 'CLEARED'
            detail = 'the gate passed and the run ended there' if ok else 'the gate did not pass'
        elif kind == 'starts':
            ok, detail = True, 'bound when the path was joined'
        elif kind == 'example':
            score = products_text.get('example_score')
            ok = bool(score and score.get('score') is not None and score['score'] >= 0.8)
            detail = f"reproduced {score['reproduced']} of {score['known_lines']} lines" if score else 'no example run'
        checks.append({**{k: check[k] for k in ('id', 'what')}, 'ok': ok, 'detail': detail})
    return {'passed': all(check['ok'] for check in checks), 'checks': checks}


def _products(ran_files, board, copied, plan, items):
    """Each wanted module's piece and receipt, read out of the run's verified files."""
    by_id = {item['module_id']: item for item in items}
    found = {}
    for module_id in plan['order']:
        item = by_id[module_id]
        product = plan['products'].get(module_id)
        if product:
            tail = product['path'].rsplit('/', 1)[-1]
            for path, text in ran_files.items():
                if path.rsplit('/', 1)[-1] == tail and (len(plan['order']) == 1 or copied[module_id].get(product['room_id'], '') in path or _level_of(board, module_id) in path):
                    found[module_id] = text
                    break
            else:
                same = [text for path, text in ran_files.items() if path.rsplit('/', 1)[-1] == tail]
                if len(same) == 1:
                    found[module_id] = same[0]
        for port in item['exits']:
            tail = port['path'].rsplit('/', 1)[-1]
            if not tail.endswith('.json'):
                continue
            for path, text in ran_files.items():
                if path.rsplit('/', 1)[-1] == tail and (len(plan['order']) == 1 or _level_of(board, module_id) in path):
                    try:
                        found['receipt:' + module_id] = json.loads(text)
                    except ValueError:
                        pass
    return found


def _level_of(board, module_id):
    return next((level['id'] for level in board.get('levels') or [] if level.get('module_id') == module_id), '\x00')


def _starter_files(plan, pieces, text, stand_in=None):
    """The starter files of a run: the request as in/task.txt, each bound piece under its starter name. With a
    stand-in, the stand-in's files replace the pasted pieces."""
    by_id = {piece['id']: piece for piece in pieces}
    files = {}
    for key, source in plan['sources'].items():
        module_id, path = key.split(':', 1)
        if source.get('kind') != 'piece':
            continue
        name = plan['starter_names'].get(key, path)
        if stand_in is not None:
            if path in (stand_in.get('starter') or {}) and stand_in.get('module_id') == module_id:
                files[name] = stand_in['starter'][path]
            elif 'EX-before' in by_id and stand_in.get('module_id') is None:
                files[name] = by_id['EX-before']['text']
        else:
            files[name] = by_id[source['piece']]['text']
    return files


def make_path(service, text, *, path_id=None, plan_only=False):
    """One request, to the scout-run paper. Returns what path_maker.make_path returns, and more. What it
    returns is also written to the path's record (result.json), however it ends."""
    path_id = path_id or new_path_id(text)
    try:
        made = _make_path(service, text, path_id, plan_only)
    except Exception as error:  # noqa: BLE001  whatever went wrong is said, never lost
        made = {'state': 'HELD', 'why': f'{type(error).__name__}: {error}'[:400], 'design': 'scout_run', 'path_id': path_id,
                'run_id': None, 'needs': '', 'kind': '', 'steps': [], 'result': None, 'done': None, 'added': None, 'module_made': None}
    try:
        Record(service, path_id).write('result.json', made)
    except OSError:
        pass
    return made


def new_path_id(text):
    return 'path_' + hashlib.sha256((str(text) + str(time.time())).encode('utf-8')).hexdigest()[:12]


def _make_path(service, text, path_id, plan_only):
    record = Record(service, path_id)
    out = {'state': 'HELD', 'why': '', 'run_id': None, 'needs': '', 'kind': '', 'steps': [], 'result': None, 'done': None, 'added': None,
           'module_made': None, 'design': 'scout_run', 'path_id': path_id, 'record': str(record.folder), 'stages': [], 'drafted': False,
           'finish_line': None, 'deferred': 0, 'tracer': None, 'predictions': None, 'stop_report': None, 'direction': None,
           'made_of': [], 'untested': [], 'planner': None, 'routes_tried': []}
    budget = int(_setting(service, 'pathfinder_run_budget', 5))
    spent = 0

    def stage(name, began, **more):
        out['stages'].append({'stage': name, 'seconds': round(time.monotonic() - began, 1), **more})

    # cut, menu
    began = time.monotonic()
    pieces = cut_request(text)
    record.write('pieces.json', [{k: v for k, v in piece.items() if k != 'text'} for piece in pieces])
    found = menu(service)
    items, docs = found['items'], found['docs']
    record.write('menu.json', {'modules': [{k: item[k] for k in ('module_id', 'label', 'what_for', 'starters', 'rooms', 'model_rooms', 'scripts', 'families')} for item in items],
                               'rooms': len(found['rooms'])})
    record.log('menu', modules=len(items), rooms=len(found['rooms']))
    stage('cut and menu', began, modules=len(items), rooms_on_the_menu=len(found['rooms']))

    # what is asked for: one yes/no per shortlisted result
    began = time.monotonic()
    planned, steps_named = None, None
    try:
        route = planner_route(service)
    except ValueError as error:
        return {**out, 'state': 'no_plan', 'why': str(error)[:300]}
    out['planner'] = {'route': 'rooms', 'note': 'the small one-question rooms on the local model'}
    if route is not None:
        planned, said_by = _ask_planner(service, route, pieces, items, record)
        if planned is not None and 'steps' in planned:
            steps_named, planned = planned['steps'], None
            out['planner'] = {**said_by, 'note': 'the planner named the steps from the request alone; the local rooms did the picking'}
        elif planned is not None:
            out['planner'] = said_by
        else:
            out['planner'] = {**said_by, 'note': 'this planner gave no usable plan, so the small local question rooms planned instead'}
            out['untested'].append(f"the planner route {route['name']} gave no usable plan ({said_by.get('why') or 'no reason'}); the local question rooms planned instead")
    try:
        if planned is not None:
            answers, short, wanted_run = {m: 'yes' for m in planned['wanted']}, [], None
        else:
            asked_pieces = pieces
            if steps_named:
                # the planner saw the request only: its steps, one line each, are what the local rooms pick for
                asked_pieces = [dict(p, text=p['text'] + '\nSteps: ' + '; '.join(steps_named)) if p['id'] == 'R1' else p for p in pieces]
            answers, short, wanted_run = _what_is_wanted(service, asked_pieces, items, record)
    except _HELD as error:
        return {**out, 'why': f'the question rooms did not run: {error}'[:300]}
    out['run_id'] = wanted_run
    wanted = [module_id for module_id, said in answers.items() if said == 'yes']
    stage('what is asked for', began, asked=len(answers), wanted=list(wanted), answers=answers)

    if not wanted:
        record.log('nothing on the menu is asked for')
        rows = find_rooms(found['rooms'], kind='model', writes=TEXT_FILES)
        looked = f'{len(found["rooms"])} installed rooms looked at; {len(rows)} of them write a text file, each from its own module\'s files, none from a bare request'
        if plan_only:
            return {**out, 'state': 'planned', 'drafted': True, 'steps': ['nothing installed is asked for: rooms would be drafted (untested)'], 'why': looked}
        if _setting(service, 'pathfinder_drafts', True) is False:
            return {**out, 'state': 'no_plan', 'why': 'nothing installed makes what this asks for, and drafting is switched off'}
        from . import path_maker
        began = time.monotonic()
        record.write('finish-line.json', DRAFTED_FINISH)
        record.log('finish line stated', checks=len(DRAFTED_FINISH['checks']), drafted=True)
        drafted = path_maker.make_path_drafted(service, text)
        stage('drafted route', began, state=drafted.get('state'))
        record.log('drafted', state=drafted.get('state'), looked_on_menu=looked)
        checked = {'passed': drafted.get('done') == 'yes' and drafted.get('added') != 'yes', 'checks': [
            {**DRAFTED_FINISH['checks'][0], 'ok': drafted.get('done') == 'yes', 'detail': 'second look said ' + str(drafted.get('done'))},
            {**DRAFTED_FINISH['checks'][1], 'ok': drafted.get('added') != 'yes', 'detail': 'second look said added: ' + str(drafted.get('added'))}]}
        return {**out, **{k: drafted.get(k) for k in ('state', 'why', 'run_id', 'needs', 'kind', 'steps', 'result', 'done', 'added', 'module_made')},
                'drafted': True, 'finish_line': {**DRAFTED_FINISH, 'checked': checked if drafted.get('state') == 'cleared' else None},
                'untested': ['every room of this path was drafted, not picked from the menu', looked]}

    # sources, then the finish line: stated before any room is chosen
    began = time.monotonic()
    by_id = {item['module_id']: item for item in items}
    try:
        if planned is not None:
            sources, open_files, set_aside, more = dict(planned['sources']), [], [], planned['more']
        else:
            sources, open_files = _find_sources(service, pieces, wanted, items, record, short)
            wanted, set_aside = _same_part(service, pieces, wanted, sources, short, items, record)
            sources = {key: value for key, value in sources.items() if key[0] in wanted
                       and not (value.get('kind') == 'result' and value.get('module_id') not in wanted)}
            more = _anything_else(service, pieces, wanted, items, record) if wanted else None
    except _HELD as error:
        return {**out, 'why': f'the question rooms did not run: {error}'[:300]}
    example = {piece['id']: piece for piece in pieces if piece['kind'].startswith('example-')}
    has_example = 'EX-before' in example and 'EX-after' in example
    finish = finish_line(pieces, wanted, sources, items, has_example)
    cannot_start = []
    while finish['missing'] and len(wanted) > 1:
        lacking = {m['module_id'] for m in finish['missing']}
        can_start = [m for m in wanted if m not in lacking]
        if not can_start:
            break
        cannot_start += [m for m in finish['missing'] if m not in cannot_start]
        wanted = can_start
        sources = {key: value for key, value in sources.items() if key[0] in wanted}
        # a file that was to come from a result now set aside has no source any more
        sources = {key: value for key, value in sources.items() if not (value.get('kind') == 'result' and value.get('module_id') not in wanted)}
        finish = finish_line(pieces, wanted, sources, items, has_example)
    if cannot_start:
        record.log('set aside: cannot start', results=cannot_start)
        try:
            more = _anything_else(service, pieces, wanted, items, record)
        except _HELD:
            pass
    finish['cannot_start'] = cannot_start
    finish['not_covered'] = more == 'yes'
    finish['set_aside'] = [{'module_id': m, 'label': by_id[m]['label'], 'why': 'another wanted result does the same part of the request'} for m in set_aside]
    out['finish_line'] = finish
    record.write('finish-line.json', finish)
    record.log('finish line stated', checks=len(finish['checks']), missing=finish['missing'], not_covered=finish['not_covered'])
    stage('sources and finish line', began, checks=len(finish['checks']), missing=len(finish['missing']), wanted=list(wanted), set_aside=set_aside)
    if finish['missing']:
        needs = '; or '.join(f"{m['file'].rsplit('/', 1)[-1]} for {m['label'].split('(')[0].strip()}" for m in finish['missing'][:3])
        cannot = {**out, 'state': 'cannot', 'needs': needs, 'why': 'the finish line cannot be reached from what was given',
                  'made_of': [{'module_id': m, 'label': by_id[m]['label'], 'rooms': by_id[m]['rooms']} for m in wanted]}
        if plan_only or any(p['kind'] == 'material' for p in pieces) or _setting(service, 'pathfinder_drafts', True) is False:
            return cannot
        # nothing was pasted, so the drafted route is tried: its first room says whether writing alone can do the
        # request. When it cannot, the answer stays "cannot be done from what was given", with what is missing.
        from . import path_maker
        began = time.monotonic()
        drafted = path_maker.make_path_drafted(service, text)
        stage('drafted route', began, state=drafted.get('state'))
        record.log('drafted', state=drafted.get('state'), because='an installed result was asked for but has nothing to start from, and nothing was pasted')
        if drafted.get('state') == 'cannot':
            return {**cannot, 'needs': needs + (' (' + str(drafted.get('needs')) + ')' if drafted.get('needs') else '')}
        return {**out, **{k: drafted.get(k) for k in ('state', 'why', 'run_id', 'needs', 'kind', 'steps', 'result', 'done', 'added', 'module_made')},
                'drafted': True, 'untested': ['every room of this path was drafted, not picked from the menu']}
    if more == 'yes':
        out['untested'].append('the request asks for something none of the results made here is; that part has no check and was not done')
    for item in cannot_start:
        out['untested'].append(f"{item['label'].split('(')[0].strip()} was also asked for but has nothing to start from ({item['file'].rsplit('/', 1)[-1]}); it was set aside, not run")
    for module_id in set_aside:
        out['untested'].append(f"{by_id[module_id]['label'].split('(')[0].strip()} would do the same part of the request another way; it was set aside as another route, not run")
    order = order_wanted(wanted, sources)
    if order is None:
        return {**out, 'state': 'no_plan', 'why': 'the wanted results would each have to start from the other'}
    goal_mode = _setting(service, 'pathfinder_goal', 'module') == 'gate'
    named_goal = (planned or {}).get('goal') if goal_mode else None
    if goal_mode and planned is not None and planned.get('goal_dropped'):
        record.log('goal named by the planner was not used', why=planned['goal_dropped'])
    # a goal partway through a module is never "the module as it is": the rooms beyond the gate are not entered
    whole_fit = len(order) == 1 and more != 'yes' and not named_goal

    out['made_of'] = [{'module_id': m, 'label': by_id[m]['label'], 'rooms': by_id[m]['rooms']} for m in order]
    out['kind'] = ' then '.join(by_id[m]['label'].split('(')[0].strip() for m in order)

    whole_refused = None
    # a tested installed module wanted whole: run it as it is
    if whole_fit and _setting(service, 'pathfinder_whole_module', 'use') == 'use':
        module_id = order[0]
        if plan_only:
            return {**out, 'state': 'planned', 'steps': [f"{by_id[module_id]['label']} as it is ({by_id[module_id]['rooms']} rooms; a tested module wanted whole is run, not rebuilt)"]}
        from . import fox_chat
        label = by_id[module_id]['label']
        piece_by_id = {piece['id']: piece for piece in pieces}
        real = {path: piece_by_id[source['piece']]['text'] for (_mod, path), source in sources.items()}
        steps = [f"{label} as it is ({by_id[module_id]['rooms']} rooms; its own Test runs are its scout run)"]
        if has_example and real:
            # the person's example is the stand-in: run on its "before", compare the piece with its "after"
            began = time.monotonic()
            shot = _run_module(service, module_id, label, text, {path: example['EX-before']['text'] for path in real})
            score = score_against_known({'example': example['EX-after']['text']}, {'example': _piece_of(shot['files'], by_id[module_id]['product'])}) if shot['state'] == 'CLEARED' else None
            out['tracer'] = {'state': shot['state'], 'stand_in': 'the example you gave', 'score': score}
            record.write('tracer.json', out['tracer'])
            decision = step_back('tracer', {'state': shot['state']}, None, score if score and score.get('score') is not None and score['score'] < 0.8 else None, budget - 1, '')
            if score and score.get('score') is not None and score['score'] < 0.8:
                decision = {'direction': 'STOP', 'why': f"tracer: run on the example's before, the module reproduced {score['reproduced']} of {score['known_lines']} lines of the example's after"}
            record.log('step back', **decision)
            out['direction'] = decision
            stage('tracer on the example', began, state=shot['state'], score=(score or {}).get('score'))
            if decision['direction'] != 'GO ON':
                report = stop_report('tracer', shot.get('wrong') or {'label': label, 'summary': decision['why']}, 1, ['give an example this module can reproduce, or ask for a drafted route (untested)'])
                return {**out, 'state': 'stopped' if shot['state'] == 'CLEARED' else shot['state'], 'steps': steps, 'stop_report': report, 'why': decision['why']}
        began = time.monotonic()
        ran = _run_module(service, module_id, label, text, real)
        record.log('whole module', module_id=module_id, **{k: ran.get(k) for k in ('state', 'request_id', 'job_id', 'tested', 'mode', 'seconds', 'why')})
        stage('ran the installed module whole', began, module_id=module_id, tested=ran.get('tested'), state=ran['state'], mode=ran.get('mode'))
        if ran['state'] != 'CLEARED' and ran.get('job_id') and _setting(service, 'pathfinder_take_over', True) is not False:
            # owner, 2026-11-28: "if a module is close you try to use that and then from whatever failure point let
            # pathfinder take over and then sure it up". The module as it is was refused at a room: the path is now
            # built from that module's rooms, where a refused room has other routes.
            whole_refused = {'stage': 'whole module', 'room': module_id, 'route': 'the installed module as it is', 'ended': 'refused', 'check': ran['why']}
            record.log('the installed module was refused; Pathfinder takes over from its rooms', check=ran['why'], job_id=ran.get('job_id'))
            out['untested'].append(f"{label.split('(')[0].strip()} as it is was refused ({ran['why'][:160]}); Pathfinder took over and built the path from its rooms")
        elif ran['state'] != 'CLEARED':
            report = stop_report('whole module', ran.get('wrong'), 1, [f"paste the file again or name another module ({len(items) - 1} others installed)"])
            return {**out, 'state': ran['state'], 'steps': steps, 'stop_report': report, 'why': ran['why']}
        else:
            whole_refused = None
        if whole_refused is None:
          result_words = fox_chat._result_words(service, ran['request_id'])
          receipt_ok = True
          for port in by_id[module_id]['exits']:
              for path, body in ran['files'].items():
                  if path.rsplit('/', 1)[-1] == port['path'].rsplit('/', 1)[-1] and path.endswith('.json'):
                      try:
                          receipt_ok = receipt_ok and json.loads(body).get('ready') is not False
                      except (ValueError, AttributeError):
                          pass
          checked = {'passed': receipt_ok, 'checks': [{'id': c['id'], 'what': c['what'], 'ok': receipt_ok if c['id'].startswith('ready:') else True,
                                                       'detail': 'the run cleared' if not c['id'].startswith('ready:') else ('receipt does not say not ready' if receipt_ok else 'receipt says NOT ready')}
                                                      for c in finish['checks']]}
          return {**out, 'state': 'cleared', 'steps': steps, 'result': result_words or '(the run cleared; its files are in the run)',
                  'done': 'yes' if receipt_ok else 'no', 'added': None, 'request_id': ran['request_id'], 'job_id': ran['job_id'],
                  'finish_line': {**finish, 'checked': checked},
                  'direction': {'direction': 'CONCLUDE', 'why': 'one tested installed module does the whole request; nothing new to keep'},
                  'untested': out['untested'] + ([] if ran.get('tested') else ['this module had not passed its tests at this engine version, so it ran as a Test'])}

    # plan: the wanted modules' own rooms, joined
    began = time.monotonic()
    products = {m: by_id[m]['product'] for m in order}
    plan = {'board_id': path_id, 'label': 'Path · ' + out['kind'], 'order': order,
            'sources': {f'{m}:{p}': s for (m, p), s in sources.items()}, 'products': products,
            'starter_names': {}, 'what_for': 'Made by Pathfinder from installed rooms: ' + '; then '.join((by_id[m]['what_for'] or by_id[m]['label'])[:160] for m in order)}
    # two modules may name their starter file alike: each bound piece gets its own starter name
    taken = {}
    for key, source in plan['sources'].items():
        module_id, path = key.split(':', 1)
        if source.get('kind') == 'piece':
            name = path if path not in taken.values() else path.rsplit('.', 1)[0] + '-' + str(len(taken) + 1) + '.' + path.rsplit('.', 1)[-1]
            taken[key] = name
            plan['starter_names'][key] = name
    rows_of = {m: room_rows(m, docs[m][1]) for m in order}
    targets = {}
    for m in order:
        feeds_another = any(isinstance(s, dict) and s.get('kind') == 'result' and s.get('module_id') == m for s in sources.values())
        last_wanted = m == order[-1] or not feeds_another
        rooms = set()
        if products[m]:
            rooms.add(products[m]['room_id'])
        if not products[m] or (last_wanted and not products[m]):
            rooms.update(port['room_id'] for port in by_id[m]['exits'])
        targets[m] = rooms
    goal = None
    if goal_mode:
        last = order[-1]
        goal = goal_place(last, by_id[last]['label'], rows_of[last], products[last], by_id[last]['exits'],
                          named_goal['quest'] if named_goal and named_goal['module_id'] == last else None)
        targets[last] = set(goal['rooms'])
    keep, backlog = {}, []
    for m in order:
        kept, deferred = ghost_split(rows_of[m], targets[m], put_back=not goal_mode)
        keep[m] = kept
        backlog.extend(deferred)
    out['deferred'] = len(backlog)
    record.write('backlog.json', backlog)
    if goal_mode:
        finish = goal_finish(finish, goal, keep, items)
        out['finish_line'] = finish
        out['goal'] = goal
        out['route'] = [f"{m}:{row['room_id']}" for m in order for row in rows_of[m] if row['room_id'] in keep[m]]
        out['not_entered'] = len(backlog)
        record.write('finish-line.json', finish)
        record.write('route.json', {'goal': goal, 'route': out['route'], 'not_entered': backlog})
        record.log('finish line names the goal', goal=goal['place'], rooms_on_the_route=len(out['route']), not_entered=len(backlog))
    try:
        if goal_mode:
            # the route to the goal is the whole path: nothing beyond it is joined in, so nothing beyond it can run
            full_board, full_copied = compose(service, plan, docs, keep if backlog else None)
            ghost_board, ghost_copied = None, None
        else:
            full_board, full_copied = compose(service, plan, docs)
        ghost_plan = {**plan, 'board_id': path_id + '_ghost', 'label': plan['label'] + ' (ghost)'}
        if not goal_mode:
            ghost_board, ghost_copied = compose(service, ghost_plan, docs, keep) if backlog else (None, None)
    except _HELD as error:
        record.log('could not join', why=str(error)[:400])
        return {**out, 'state': 'no_plan', 'why': f'the wanted modules could not be joined into one path: {error}'[:300]}
    record.write('plan.json', {**plan, 'ghost_rooms': {m: len(keep[m]) for m in order}, 'all_rooms': {m: len(rows_of[m]) for m in order}})
    record.log('plan', order=order, ghost_rooms=sum(len(keep[m]) for m in order), deferred=len(backlog))
    out['steps'] = [f"{by_id[m]['label'].split('(')[0].strip()} ({len(rows_of[m])} installed rooms, {len(keep[m])} on the {'route to the goal' if goal_mode else 'ghost route'})" for m in order]
    stage('plan and ghost split', began, rooms=sum(len(rows_of[m]) for m in order), ghost_rooms=sum(len(keep[m]) for m in order), deferred=len(backlog))

    # predictions, written before any run
    history = {}
    for m in order:
        history.update(_history(service, m))
    said = predictions([row for m in order for row in rows_of[m]], history)
    record.write('predictions.json', said)
    record.log('predictions written', rooms=len(said), predicted_clear=sum(1 for item in said if item['predicted'] == 'clear'))
    if plan_only:
        return {**out, 'state': 'planned', 'backlog': backlog[:400],
                'predictions': {'rooms': len(said), 'predicted_clear': sum(1 for item in said if item['predicted'] == 'clear'),
                                'may_refuse': [item for item in said if item['predicted'] != 'clear'][:40]},
                'stand_in': ('the example in the request' if has_example else
                             ('the first module\'s own sample' if _stand_in(service, order[0]) else 'none registered: the tracer shot would not run'))}

    def run_stage(name, board, copied, files, run_text, continue_from=None):
        nonlocal spent
        spent += 1
        began_stage = time.monotonic()
        _save_closed(service, board)
        ran = _run_board(service, board['dungeon_id'], run_text, files, record=record, stage=name, continue_from=continue_from)
        back = {new: (module_id, old) for module_id, rooms in copied.items() for old, new in rooms.items()}
        verdicts, tries = ({}, {})
        if ran.get('job_id'):
            try:
                room_map = service.requests.get(ran['request_id']).get('board_room_map') or {}
            except _HELD:
                room_map = {}
            raw, tries_raw = _verdicts(service, ran['job_id'], room_map)
            verdicts = {back[room]: ok for room, ok in raw.items() if room in back}
            tries = {back[room]: n for room, n in tries_raw.items() if room in back}
        compared = compare_predictions(said, verdicts)
        record.log('predictions compared', stage=name, **{k: compared[k] for k in ('compared', 'as_predicted')}, surprises=compared['surprises'][:8])
        stage(name, began_stage, state=ran['state'], wait_seconds=ran['wait_seconds'], run_seconds=ran['run_seconds'],
              rooms=len(board['rooms']), gates_cleared=sum(1 for ok in verdicts.values() if ok), as_predicted=compared['as_predicted'], surprises=len(compared['surprises']))
        return ran, compared, tries

    routes_tried = [whole_refused] if whole_refused else []
    route_budget = int(_setting(service, 'pathfinder_routes_per_step', 3))
    step_routes = [r for r in (_setting(service, 'pathfinder_step_routes', []) or []) if r in (service.config.get('models') or {})]
    plant = _setting(service, 'pathfinder_test_plant', None)
    all_rows = {(row['module_id'], row['room_id']): row for m in order for row in rows_of[m]}

    def run_routes(name, board, copied, files, run_text, kept_rooms=None):
        """One stage, with another route for a refused room. Returns the last run, its comparison and tries,
        the board and room names it ran on, and the rooms left out (deferred with their failed check)."""
        back = {new: (module_id, old) for module_id, rooms in copied.items() for old, new in rooms.items()}
        by_board = {room['id']: room for room in board['rooms']}
        if isinstance(plant, dict) and plant.get('route') in (service.config.get('models') or {}):
            for (module_id, room_id), _row in all_rows.items():
                target = copied.get(module_id, {}).get(room_id)
                if room_id == plant.get('room') and target in by_board and by_board[target].get('model'):
                    by_board[target]['model_before_plant'] = by_board[target]['model']
                    by_board[target]['model'] = plant['route']
                    record.log('TEST: planted', stage=name, room=room_id, asked_on=plant['route'])
        left_out, asked_again_on, routes_of_room = [], {}, {}
        number, job_before = 0, None
        while True:
            number += 1
            ran, compared, tries = run_stage(name if number == 1 else f'{name} (route {number})', board, copied, files, run_text, continue_from=job_before)
            job_before = ran.get('job_id') or job_before
            story = {}
            if ran.get('job_id'):
                try:
                    room_map = service.requests.get(ran['request_id']).get('board_room_map') or {}
                except _HELD:
                    room_map = {}
                story = _room_story(service, ran['job_id'], room_map, back)
            for key, row in story.items():
                if row['stepped_up']:
                    # the engine's own rule stepped this room up inside the run
                    routes_tried.append({'stage': name, 'room': f'{key[0]}:{key[1]}', 'route': 'the same room on another model route, inside the run (room_escalation)',
                                         'asked_on': row['asked_on'], 'ended': 'cleared' if row['cleared'] else 'refused', 'check': row['stepped_up'][0]['reason']})
            if ran['state'] == 'CLEARED':
                return ran, compared, tries, board, copied, left_out
            refused = [key for key, row in story.items() if row['cleared'] is False]
            if not refused:
                # asked, and the run stopped before its gate gave a verdict: the answer never reached its gate
                unfinished = [key for key, row in story.items() if row['cleared'] is None and row['asked_on']]
                for key in unfinished[-1:]:
                    story[key]['reason'] = 'its answer never reached its gate: ' + str(ran.get('why') or '')[-200:]
                    refused = [key]
            if not refused:
                return ran, compared, tries, board, copied, left_out   # it did not start, or stopped outside a room
            for key in refused:
                routes_tried.append({'stage': name, 'room': f'{key[0]}:{key[1]}', 'job': (all_rows.get(key) or {}).get('job'),
                                     'route': 'as planned' if number == 1 else 'the route before this one',
                                     'asked_on': story[key]['asked_on'], 'ended': 'refused', 'check': story[key]['reason'] or ran.get('why')})
            for key in refused:
                routes_of_room[key] = routes_of_room.get(key, 0) + 1   # the budget is per room: each refused room has its own routes
            over = [key for key in refused if routes_of_room[key] >= route_budget]
            if over or spent >= budget:
                routes_tried.append({'stage': name, 'room': ', '.join(f'{k[0]}:{k[1]}' for k in (over or refused)), 'route': 'none taken',
                                     'ended': 'the budget of routes for this room is spent' if over else 'the run budget of the path is spent'})
                return ran, compared, tries, board, copied, left_out
            moved, dropped = False, set()
            for key in refused:
                row, menu_row = story[key], all_rows.get(key)
                board_room = by_board.get(copied.get(key[0], {}).get(key[1]))
                # route: a different installed room with the same output and locks (a look on the menu, exact match)
                others_same = [o for o in (same_output_rooms(found['rooms'], menu_row) if menu_row else [])
                               if not o['module_id'].startswith('path_')]
                record.log('another route: looked on the menu', room=f'{key[0]}:{key[1]}', same_output_and_locks=[f"{o['module_id']}:{o['room_id']}" for o in others_same][:6],
                           note='a room of another module reads that module\'s own files, so none is swapped in')
                # route: the same room on another model route
                tried_on = set(row['asked_on']) | set(asked_again_on.get(key, []))
                next_route = next((r for r in step_routes if r not in tried_on), None) if board_room is not None and board_room.get('model') else None
                if next_route:
                    asked_again_on.setdefault(key, []).append(next_route)
                    board_room['model'] = next_route
                    routes_tried.append({'stage': name, 'room': f'{key[0]}:{key[1]}', 'route': f'the same room on the model route {next_route}',
                                         'why': 'the next route of pathfinder_step_routes it has not been asked on', 'ended': 'tried next'})
                    record.log('another route: same room, another model', room=f'{key[0]}:{key[1]}', route=next_route, was_asked_on=sorted(tried_on))
                    moved = True
                    continue
                # route: a script check refused what an earlier model room wrote and passed. The ladder inside the run
                # cannot reach that: the writer cleared its own gate. So the writer is asked again by the next player.
                if board_room is not None and not board_room.get('model') and key[0] in rows_of:
                    asked_up = []
                    for writer in writers_of(rows_of[key[0]], key[1]):
                        target = by_board.get(copied.get(key[0], {}).get(writer))
                        if target is None or not target.get('model'):
                            continue
                        was = asked_again_on.setdefault((key[0], writer), [])
                        nxt = next((r for r in next_players(service.config.get('models') or {}, service.config.get('room_escalation') or {}, step_routes, target['model'])
                                    if r not in was), None)
                        if nxt:
                            was.append(nxt)
                            target['model'] = nxt
                            asked_up.append(f'{writer} on {nxt}')
                    if asked_up:
                        routes_tried.append({'stage': name, 'room': f'{key[0]}:{key[1]}', 'route': 'the room that wrote what this script check refused, asked again by the next player: ' + ', '.join(asked_up),
                                             'why': 'a script check has no other player; the work it refused was written by that room, which had passed its own gate', 'ended': 'tried next'})
                        record.log('another route: the writer of what a script check refused', room=f'{key[0]}:{key[1]}', asked=asked_up)
                        moved = True
                        continue
                # route: the path without that step, when the wanted results do not depend on it
                if kept_rooms is not None and key[1] not in kept_rooms.get(key[0], set()):
                    gone = {key[1]} | dependents(rows_of[key[0]], key[1])
                    for room_id in sorted(gone):
                        if not any(item['module_id'] == key[0] and item['room_id'] == room_id for item in left_out):
                            left_out.append({'module_id': key[0], 'room_id': room_id, 'job': all_rows[(key[0], room_id)]['job'],
                                             'reason': ('refused: ' + (row['reason'] or ran.get('why') or ''))[:300] if room_id == key[1]
                                             else f'reads what {key[1]} writes, which was refused'})
                    dropped.add(key)
                    routes_tried.append({'stage': name, 'room': f'{key[0]}:{key[1]}', 'route': f'the path without that step ({len(gone)} rooms deferred)',
                                         'why': 'no other model route is left for it, and the wanted results do not depend on it', 'ended': 'tried next'})
                    record.log('another route: without that step', room=f'{key[0]}:{key[1]}', deferred=sorted(gone))
                    moved = True
                    continue
                routes_tried.append({'stage': name, 'room': f'{key[0]}:{key[1]}', 'route': 'none left', 'ended': 'the wanted results depend on this room and it has no other route'})
                return ran, compared, tries, board, copied, left_out
            if dropped:
                models_now = {back[room['id']]: room.get('model') for room in board['rooms'] if room['id'] in back and room.get('model')}
                keep_now = {m: {r['room_id'] for r in rows_of[m]} - {item['room_id'] for item in left_out if item['module_id'] == m} for m in order}
                board, copied = compose(service, plan, docs, keep_now)
                back = {new: (module_id, old) for module_id, rooms in copied.items() for old, new in rooms.items()}
                by_board = {room['id']: room for room in board['rooms']}
                for room in board['rooms']:   # a room already moved to another model route stays there
                    if room['id'] in back and models_now.get(back[room['id']]) and room.get('model'):
                        room['model'] = models_now[back[room['id']]]
            if not moved:
                return ran, compared, tries, board, copied, left_out

    def stopped(name, ran, tries, other):
        report = stop_report(name, ran.get('wrong'), max(tries.values()) if tries else 1, other)
        report['routes_tried'] = routes_tried
        record.write('routes.json', routes_tried)
        record.write('stop-report.json', report)
        record.log('stop report', **report)
        return {**out, 'state': str(ran.get('state')), 'why': ran.get('why') or 'a room was refused', 'stop_report': report, 'routes_tried': routes_tried}

    others = [f"{by_id[m]['label'].split('(')[0].strip()} on its own" for m in order] if len(order) > 1 else []
    others.append('a drafted route (untested)')
    predicted_summary = {'rooms': len(said), 'compared': 0, 'as_predicted': 0, 'surprises': []}

    # tracer shot: the ghost route on a stand-in with known answers
    first = order[0]
    stand_in = _stand_in(service, first)
    if has_example:
        stand_in = {'module_id': None, 'starter': {}, 'known': {'example': example['EX-after']['text']}, 'request': text}
    route_board, route_copied = (ghost_board, ghost_copied) if ghost_board is not None and _setting(service, 'pathfinder_ghost', True) is not False else (full_board, full_copied)
    if _setting(service, 'pathfinder_tracer', True) is False:
        out['untested'].append('the tracer shot was switched off')
    elif stand_in is None:
        out['untested'].append(f"no stand-in with known answers is registered for {by_id[first]['label'].split('(')[0].strip()}, and no before-and-after example was given: the tracer shot was not run")
        record.log('tracer skipped', why='no stand-in and no example')
    else:
        files = _starter_files(plan, pieces, text, stand_in)
        ran, compared, tries, route_board, route_copied, _left = run_routes('tracer', route_board, route_copied, files, stand_in.get('request') or text)
        found_products = _products(ran['files'], route_board, route_copied, plan, items) if ran['state'] == 'CLEARED' else {}
        if has_example:
            got = {'example': found_products.get(order[-1], '')}
        else:
            got = {path: next((value for name, value in ran['files'].items() if name.rsplit('/', 1)[-1] == path.rsplit('/', 1)[-1]), '')
                   for path in (stand_in.get('known') or {})}
        score = score_against_known(stand_in.get('known') or {}, got) if ran['state'] == 'CLEARED' else None
        if score is not None:
            score['must_match'] = bool(has_example)
            score['files_made'] = sum(1 for path, text in got.items() if str(text).strip())
        out['tracer'] = {'state': ran['state'], 'stand_in': 'the example you gave' if has_example else f"{by_id[first]['label'].split('(')[0].strip()}'s own sample", 'score': score}
        record.write('tracer.json', out['tracer'])
        decision = step_back('tracer', ran, None, score, budget - spent, others[0] if others else '')
        record.log('step back', **decision)
        out['direction'] = decision
        predicted_summary = {'rooms': len(said), **{k: compared[k] for k in ('compared', 'as_predicted')}, 'surprises': compared['surprises'][:8]}
        if decision['direction'] != 'GO ON':
            out['predictions'] = predicted_summary
            return stopped('tracer', ran, tries, others) if ran['state'] != 'CLEARED' else {**out, 'state': 'stopped', 'why': decision['why']}
        if not has_example and len(order) > 1:
            out['untested'].append(f"the tracer's known answers cover only {by_id[first]['label'].split('(')[0].strip()}; the later part was checked by its gates alone")

    real_files = _starter_files(plan, pieces, text)
    # ghost run: the thinnest route on the real request
    if ghost_board is not None and _setting(service, 'pathfinder_ghost', True) is not False:
        ran, compared, tries, ghost_board, ghost_copied, _left = run_routes('ghost', ghost_board, ghost_copied, real_files, text)
        decision = step_back('ghost', ran, None, None, budget - spent, others[0] if others else '')
        record.log('step back', **decision)
        out['direction'] = decision
        predicted_summary = {'rooms': len(said), **{k: compared[k] for k in ('compared', 'as_predicted')}, 'surprises': compared['surprises'][:8]}
        if decision['direction'] != 'GO ON':
            out['predictions'] = predicted_summary
            return stopped('ghost', ran, tries, others)
    elif ghost_board is None and not goal_mode:
        record.log('ghost is the whole path', why='every room is on the route to the wanted results; nothing to defer')

    # fill: the deferred rooms go back, the whole path runs, the finish line is checked
    # (the goal is a gate: this is the one run on the real request, the route to that gate, and there is no fill)
    ran, compared, tries, full_board, full_copied, left_out = run_routes('route to the goal' if goal_mode else 'fill', full_board, full_copied, real_files, text, None if goal_mode else keep)
    predicted_summary = {'rooms': len(said), **{k: compared[k] for k in ('compared', 'as_predicted')}, 'surprises': compared['surprises'][:8]}
    out['predictions'] = predicted_summary
    out['routes_tried'] = routes_tried
    record.write('routes.json', routes_tried)
    if ran['state'] != 'CLEARED':
        decision = step_back('route to the goal' if goal_mode else 'fill', ran, None, None, 0, others[0] if others else '')
        record.log('step back', **decision)
        out['direction'] = decision
        return stopped('route to the goal' if goal_mode else 'fill', ran, tries, others)
    if left_out:
        record.write('backlog.json', left_out)
        out['deferred_after_refusal'] = left_out
        out['untested'].append(f"{len(left_out)} rooms were left out after a room was refused (\"{left_out[0]['job']}\"): the result was made without that step; it is deferred with its failed check, not deleted")
    found_products = _products(ran['files'], full_board, full_copied, plan, items)
    if has_example and out['tracer'] and out['tracer'].get('score'):
        found_products['example_score'] = out['tracer']['score']
    checked = check_finish(finish, ran, items, found_products)
    record.write('finish-line-checked.json', checked)
    out['finish_line'] = {**finish, 'checked': checked}
    decision = step_back('route to the goal' if goal_mode else 'fill', ran, checked, None, budget - spent, '')
    record.log('step back', **decision)
    out['direction'] = decision
    piece = found_products.get(order[-1]) or ''
    if goal_mode and not piece.strip():
        # the goal is before the module's piece: what the gate's own rooms wrote is the result
        wrote = [path.rsplit('/', 1)[-1] for row in rows_of[order[-1]] if row['room_id'] in goal['rooms'] for path in row['outputs']]
        piece = chr(10).join(f'{tail}:{chr(10)}{body.strip()}' for tail in wrote for path, body in sorted(ran['files'].items())
                             if path.rsplit('/', 1)[-1] == tail and str(body).strip())[:6000]
    out.update(result=piece.strip() or '(the path cleared; its files are in the run)', request_id=ran['request_id'], job_id=ran['job_id'],
               done='yes' if checked['passed'] else 'no', state='cleared')
    if decision['direction'] != 'CONCLUDE':
        return {**out, 'why': decision['why']}

    # keep: the path that cleared, as a module made of the reused rooms
    began = time.monotonic()
    try:
        store = service.dungeon_map
        saved = store.boards_dir / f'{path_id}.json'
        doc = json.loads(saved.read_text(encoding='utf-8'))
        doc.update(label=plan['label'], what_for=plan['what_for'], made_by='pathfinder', exit_gate=finish,
                   example={'request': text[:1400], 'starter': {k: v[:20000] for k, v in real_files.items()}, 'job_id': ran['job_id']},
                   backlog=left_out, routes_tried=routes_tried, ghost={'rooms': {m: sorted(keep[m]) for m in order}, 'deferred_then_put_back': 0 if goal_mode else len(backlog)},
                   **({'goal': goal, 'route': out['route'], 'not_entered': backlog} if goal_mode else {}),
                   made_of=[{'module_id': m, 'label': by_id[m]['label'], 'rooms': len(rows_of[m])} for m in order])
        try:
            from . import pathfinder_switch
            doc = pathfinder_switch.mark(service, doc) if hasattr(pathfinder_switch, 'mark') else doc
        except ImportError:
            pass
        saved.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
        out['module_made'] = {'module_id': path_id, 'label': doc.get('label') or plan['label'], 'what_for': plan['what_for'], 'why': ''}
        if ghost_board is not None:
            try:
                (store.boards_dir / f'{path_id}_ghost.json').unlink()  # the ghost was a stage of this path, not a module to offer
            except OSError:
                pass
    except _HELD as error:
        out['module_made'] = {'module_id': None, 'label': None, 'what_for': plan['what_for'], 'why': str(error)[:300]}
    stage('kept as a module', began, module_id=(out['module_made'] or {}).get('module_id'))
    record.write('result.json', {k: v for k, v in out.items() if k != 'result'})
    return out


def path_words(made):
    """What Fox says about a path made this way, in plain words. Untested parts are said plainly."""
    state = made.get('state')
    lines = []
    if made.get('drafted'):
        from . import path_maker
        lines.append(path_maker.path_words_drafted(made))
        lines.append('')
        lines.append('Nothing installed makes this, so these rooms were drafted, not picked from tested rooms. Treat it as untested.')
        return '\n'.join(lines)
    if state == 'cannot':
        return ('This cannot be done from what was given: it needs ' + (made.get('needs') or 'something that is not in your message')
                + '. Paste it and ask again. Nothing was started.')
    if state == 'no_plan':
        return 'Pathfinder could not plan a path for this: ' + (made.get('why') or 'no reason recorded') + '. Nothing was started.'
    made_of = ', then '.join(made.get('steps') or [])
    if state != 'cleared':
        report = made.get('stop_report') or {}
        lines.append('Pathfinder built a path from installed rooms (' + made_of + ') and it stopped.')
        if report:
            lines.append(f"Where: {report.get('stage')}, room \"{report.get('room')}\". The check that refused it: {report.get('check')}. Tries: {report.get('tries')}.")
            for row in report.get('routes_tried') or []:
                lines.append(f"Route tried for \"{row.get('room')}\": {row.get('route')}; it ended: {row.get('ended')}" + (f"; check: {str(row.get('check'))[:160]}" if row.get('check') else '') + '.')
            if report.get('other_routes'):
                lines.append('Another route: ' + '; or '.join(report['other_routes']) + '.')
        else:
            lines.append('Why: ' + (made.get('why') or str(state)) + '.')
        return '\n'.join(lines)
    lines.append('Pathfinder built this from installed rooms: ' + made_of + '.')
    planner = made.get('planner') or {}
    if planner.get('route') and planner['route'] != 'rooms':
        lines.append(f"Planned by the route \"{planner['route']}\" (shown: {planner.get('sees')}; privacy filter {'on' if planner.get('privacy_filter') else 'off'}).")
    finish = made.get('finish_line') or {}
    if finish.get('checks'):
        lines.append(f"Finish line, stated first: {len(finish['checks'])} checks" + (', all passed.' if (finish.get('checked') or {}).get('passed') else
                                                                                   (' (not all passed).' if finish.get('checked') else '.')))
    tracer = made.get('tracer')
    if tracer:
        score = (tracer.get('score') or {}).get('score')
        lines.append(f"Tracer shot on {tracer.get('stand_in')}: {tracer.get('state')}" + (f', {score:.0%} of the known lines reproduced.' if score is not None else '.'))
    if made.get('deferred'):
        lines.append(f"Ghost route first: {made['deferred']} rooms were deferred, then put back and the whole path run.")
    lines += ['', str(made.get('result') or ''), '']
    kept = made.get('module_made') or {}
    if kept.get('module_id'):
        lines.append(f"Saved as the module \"{kept['label']}\", made of the reused rooms, with this request as its example.")
    for row in made.get('routes_tried') or []:
        if row.get('route') not in (None, 'as planned', 'see the route before'):
            lines.append(f"Another route for \"{row.get('room')}\": {row.get('route')} ({row.get('ended')}).")
    for note in made.get('untested') or []:
        lines.append('Not tested: ' + note + '.')
    return '\n'.join(lines)


# ---------------------------------------------------------------------------------------------------------
# For agents (the dungeon-os tools pathfinder_menu, pathfinder_path, pathfinder_path_get)

def menu_summary(service):
    """The menu as an agent reads it: every installed module's result, starter files, piece, rooms and script
    families, and the count of rooms by what they do. No model."""
    found = menu(service)
    families, locks = {}, {}
    for row in found['rooms']:
        if row['kind'] == 'script':
            families[row['family'] or '(the module\'s own script)'] = families.get(row['family'] or '(the module\'s own script)', 0) + 1
        for lock in row['locks']:
            locks[lock] = locks.get(lock, 0) + 1
    return {'modules': [{k: item[k] for k in ('module_id', 'label', 'what_for', 'starters', 'product', 'exits', 'rooms', 'model_rooms', 'scripts',
                                              'quests', 'gates', 'families', 'made_by')} | {'stand_in': _stand_in(service, item['module_id']) is not None}
                        for item in found['items']],
            'rooms_on_the_menu': len(found['rooms']), 'model_rooms': sum(1 for row in found['rooms'] if row['kind'] == 'model'),
            'script_rooms_by_family': families, 'locks_in_use': locks, 'design_on': on(service)}


def start(service, payload):
    """Begin one path in the background and answer at once with its id. payload: request (the message, with
    any material under it after a blank line, blocks parted by a line of dashes, an example as BEFORE: and
    AFTER: blocks), plan_only (true: stop after the finish line, the plan, the ghost split and the predictions;
    nothing runs on the engine but the small "what is asked" rooms)."""
    import threading
    if not on(service):
        raise ValueError('Pathfinder\'s scout-run design is not switched on here (setting pathfinder_design: "scout_run")')
    try:
        from . import pathfinder_switch
        pathfinder_switch.require_on(service)
    except ImportError:
        pass
    text = payload.get('request') if isinstance(payload, dict) else None
    if not isinstance(text, str) or not text.strip() or len(text.encode('utf-8')) > 65536:
        raise ValueError('request must be text of 1 to 65,536 bytes')
    plan_only = payload.get('plan_only') is True
    path_id = new_path_id(text)
    record = Record(service, path_id)
    record.log('asked for', plan_only=plan_only, bytes=len(text.encode('utf-8')))
    threading.Thread(target=make_path, args=(service, text), kwargs={'path_id': path_id, 'plan_only': plan_only},
                     name='pathfinder-' + path_id, daemon=True).start()
    return {'path_id': path_id, 'state': 'STARTED', 'plan_only': plan_only, 'read_with': 'pathfinder_path_get'}


def get(service, path_id):
    """One path's record: its result when it has ended, and its log so far either way."""
    from pathlib import Path
    if not isinstance(path_id, str) or not re.fullmatch(r'path_[0-9a-f]{12}', path_id):
        raise ValueError('Unknown path')
    folder = Path(service.root) / 'pathfinder' / 'paths' / path_id
    if not folder.is_dir():
        raise ValueError('Unknown path')
    log = []
    try:
        log = [json.loads(line) for line in (folder / 'log.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    except (OSError, ValueError):
        pass
    out = {'path_id': path_id, 'state': 'RUNNING', 'log': log[-60:], 'files': sorted(p.name for p in folder.iterdir())}
    try:
        made = json.loads((folder / 'result.json').read_text(encoding='utf-8'))
        out.update(state=str(made.get('state')), result=made, words=path_words(made) if made.get('design') == 'scout_run' else '')
    except (OSError, ValueError):
        pass
    return out
