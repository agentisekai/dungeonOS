"""No saved module does the request: Pathfinder makes a path for it, and a path that works becomes a module.

Owner, 2026-11-28: "if theres no module ... it needs to launch pathfinder and use that"; "Pathfinding is a way
of building a module or level when a request doesn't have a module yet. This hopefully will make a reusable
process for the future"; "Pathfinder plans it. Scout runs it. And eventually we end up with a working module".
His paper (scout run, version 3): the pathfinder must pick from a menu of rooms; it does not write rooms.

What happens, in order, each in its own room with a fresh worker that sees only that room's files:
  1. can     one yes/no: can this be finished by writing text from the request alone? "no" names what it needs,
             and nothing is started (pictures, look-ups and actions are not something these rooms can do).
  2. kind    what kind of writing is asked for, in a few words ("thank-you note").
  3. several one yes/no: does the request list several things to cover or set limits? That answer picks the
             route from the menu below: "no" is the one room that writes; "yes" puts a room in front of it that
             lists the points and limits first.
  4. the route's rooms, made by a script from the menu, run in order.
  5. spot-*  a fresh second look, one yes/no per room: does the result do what was asked; does it state things
             that are not in the request. A "no" marks the result. It never deletes or rewrites it.
  6. Only when the second look said yes, a script names the module after the kind, writes its one-line "what
     it is for" from the kind, and saves the path as an untested module. The front door can then pick it for
     the next request of that kind.

Found 2026-11-28, on real requests, and why it is built this way:
  - A planner that wrote its own steps copied the request into them ("Rewrite the paragraph so it is shorter:
    the homeowner has requested ..."): the saved module would have rewritten that one paragraph for ever.
  - Shown only the kind, it wrote general steps, but split a three-line note into opening, body and closing;
    each worker saw only the part before it and the note lost who it was for.
  - A room that wrote the module's name and line copied its example word for word.
So no room here writes a page, a step or a description. Every page is fixed text with the kind dropped in.

Mine, not the owner's, and open in his notes (who makes the rooms on offer): the menu below. The writing rooms'
own lock only checks that something was written; the judgement is the second look. Research requests and
reuse of rooms from other saved modules are not built here.
"""
from __future__ import annotations

import json
from pathlib import Path

_HELD = (OSError, ValueError, KeyError, TypeError, RuntimeError)
RESULT = 'out/result.md'

CAN_MISSION = (
    'in/request.json holds one request. A worker here can do one kind of work: read the request and write text. '
    'Can the request be finished that way, using only what the request itself says and ordinary know-how? '
    'It cannot when it needs something else: a picture, sound or video; a file, page, drawing or record that is '
    'not in the request; a fact that has to be looked up to be right, such as a price, a rule, a code section, a '
    'date or the news; or an action, such as sending, buying, reminding, saving somewhere or changing a program. '
    'Write out/can.json as one JSON object: {"can":"yes"} when writing alone finishes it, or '
    '{"can":"no","needs":"<the one thing it needs, in a few words>"} when it does not.')

KIND_MISSION = (
    'in/request.json holds one request for a piece of writing. What kind of writing does it ask for? Answer in '
    'two to four words, the way a folder of such pieces would be labelled, such as "cover letter", "product '
    'description", "shorter rewrite" or "short summary": the kind only, with no name, day, place or other detail '
    'from the request. Write out/kind.json as one JSON object: {"kind":"<the kind of writing>"}.')

SEVERAL_MISSION = (
    'in/request.json holds one request for a piece of writing. Does the request itself list two or more separate '
    'things the piece must say, or set a limit on it such as a length or a number of lines or paragraphs? '
    'Write out/several.json as one JSON object: {"several":"yes"} when it does, {"several":"no"} when it asks '
    'for one simple thing with no limit.')

# The menu. A route is the rooms it uses, in order; the last one writes the result.
_RULES = ('Add no name, number, date, price or rule that is not in the request. Where the request leaves a detail '
          'out, such as who is writing, leave it out too, and do not write square brackets. ')
MENU = {
    'points': {
        'label': 'List the points and limits', 'inputs': ['in/request.md'], 'output': 'out/points.md',
        'page': ('in/request.md holds one request for this kind of writing: {kind}. List what the request says '
                 'the piece must say, and every limit it sets (length, number of lines or paragraphs, tone), one '
                 'per line, in the words of the request. Add nothing that is not in the request. Write out/points.md.')},
    'write': {
        'label': 'Write it', 'inputs': ['in/request.md'], 'output': RESULT,
        'page': ('in/request.md holds one request for this kind of writing: {kind}. Write it, doing everything '
                 'the request asks and keeping every limit it sets. ' + _RULES +
                 'Write out/result.md: only the finished piece, as it is handed to the person who asked.')},
    'write_from_points': {
        'label': 'Write it from the points', 'inputs': ['in/request.md', 'out/points.md'], 'output': RESULT,
        'page': ('in/request.md holds one request for this kind of writing: {kind}. out/points.md lists what the '
                 'piece must say and the limits it must keep. Write the piece: say every point, keep every limit. '
                 + _RULES + 'Write out/result.md: only the finished piece, as it is handed to the person who asked.')},
}
ROUTES = {'no': ['write'], 'yes': ['points', 'write_from_points']}

DONE_MISSION = (
    'in/request.md holds one request. out/result.md is what was written for it. Does it do what the request asks, '
    'including any limit the request sets, such as a length or a number of lines or paragraphs? '
    'Write out/spot-done.json as one JSON object: {"done":"yes"} when it does, {"done":"no"} when it does a '
    'different job, leaves out something asked for, or breaks a limit.')

ADDED_MISSION = (
    'in/request.md holds one request. out/result.md is what was written for it. Does it state as fact a name, '
    'number, date, price or rule that is not in the request? Write out/spot-added.json as one JSON object: '
    '{"added":"yes"} when it states at least one, {"added":"no"} when everything it states as fact is in the request.')


def _alias(service, key):
    config = service.config
    return config.get(key) or config.get('front_door_model') or config.get('designer_model') or config.get('default_model')


def _room(room_id, label, mission, inputs, outputs, checks, alias, *, depends_on=(), constraints=()):
    room = {'id': room_id, 'label': label, 'skill': 'dungeonos/path-maker', 'mission': mission,
            'inputs': list(inputs), 'outputs': list(outputs), 'checks': list(checks), 'model': alias,
            'model_tier': 'system_1_local', 'sandbox': 'ro', 'depends_on': list(depends_on)}
    if constraints:
        room['constraints'] = list(constraints)
    return room


def _yes_no(path, key):
    return [{'path': path, 'kind': 'json_one_of', 'expected': {'key': key, 'allowed': ['yes', 'no']}}]


def can_room(alias):
    from .gate_packs import build
    gate = build('layered_answer', 'out/can.json', answer_key='can',
                 layers={'yes': [], 'no': [{'kind': 'json_required_keys', 'expected': ['needs']}]})
    return _room('can', 'Can writing finish it', CAN_MISSION, ['in/request.json'], ['out/can.json'],
                 gate['checks'], alias, constraints=gate['constraints'])


def kind_room(alias):
    lock = [{'path': 'out/kind.json', 'kind': 'json_required_keys', 'expected': ['kind']}]
    return _room('kind', 'What kind of writing', KIND_MISSION, ['in/request.json'], ['out/kind.json'], lock, alias)


def several_room(alias):
    return _room('several', 'Several points or limits', SEVERAL_MISSION, ['in/request.json'], ['out/several.json'],
                 _yes_no('out/several.json', 'several'), alias)


def clean_kind(wrote):
    """The script's check on the kind: one to five plain words. Anything else is no kind."""
    kind = ' '.join(str(wrote.get('kind') or '').split()).strip(' ."\'').lower() if isinstance(wrote, dict) else ''
    plain = all(ch.isalpha() or ch in ' -' for ch in kind)  # it is dropped into every page, so letters only
    return kind if plain and 3 <= len(kind) <= 48 and len(kind.split()) <= 5 else ''


def path_board(kind, route, worker, spot):
    """The path as rooms, made by a script from the menu. A writing room sees the request (and the points when
    the route has them); the two second-look rooms see the request and the result, nothing else."""
    rooms, before = [], []
    for name in route:
        item = MENU[name]
        rooms.append(_room(name.replace('_', '-'), item['label'], item['page'].format(kind=kind), item['inputs'], [item['output']],
                           [{'path': item['output'], 'kind': 'non_empty', 'expected': 20}], worker, depends_on=before))
        # "room.file": the form a saved module needs to hand a file on. Found 2026-11-28 on the preview: with
        # the room's name alone the path ran, but the module saved from it would not start ("supply actual
        # input out/result.md").
        before = [f"{rooms[-1]['id']}.{item['output']}"]
    rooms.append(_room('spot-done', 'Second look: does it do what was asked', DONE_MISSION,
                       ['in/request.md', RESULT], ['out/spot-done.json'], _yes_no('out/spot-done.json', 'done'), spot, depends_on=before))
    rooms.append(_room('spot-added', 'Second look: does it state things not in the request', ADDED_MISSION,
                       ['in/request.md', RESULT], ['out/spot-added.json'], _yes_no('out/spot-added.json', 'added'), spot, depends_on=before))
    return {'dungeon_id': 'path_draft', 'label': 'Path', 'rooms': rooms}


def _run(service, board, starter, goal):
    script = [{'action': 'ENTER_ROOM', 'room_id': room['id']} for room in board['rooms']] + [{'action': 'FINISH_DUNGEON'}]
    try:
        # the rooms run in the order the route gives: there is nothing to choose, so no model is shown the map
        result = service.pathfinder.run_from_board({
            'board_id': 'active', 'board': board, 'goal': goal, 'starter_files': starter,
            'max_steps': 2 * len(board['rooms']) + 6, 'script': script})
    except _HELD as error:
        return {'state': 'HELD', 'why': str(error)[:300], 'run_id': None, 'folder': None, 'trace': []}
    return {'state': str(result.get('status')), 'why': '', 'run_id': result.get('run_id'),
            'folder': result.get('checkpoint_dir'), 'trace': list(result.get('trace') or [])}


def _wrote(ran, path, *, as_json=True):
    try:
        text = (Path(str(ran['folder'])) / path).read_text(encoding='utf-8')
        return json.loads(text) if as_json else text
    except (OSError, ValueError, TypeError):
        return None


def _ask(service, room, starter, goal):
    """One room, one fresh worker, one small answer."""
    ran = _run(service, {'dungeon_id': 'path_maker_' + room['id'], 'label': room['label'], 'rooms': [room]}, starter, goal)
    wrote = _wrote(ran, room['outputs'][0]) if ran['state'] == 'cleared' else None
    return {**ran, 'state': 'unreadable' if ran['state'] == 'cleared' and not isinstance(wrote, dict) else ran['state'], 'wrote': wrote}


def _stopped_at(ran):
    """The room a path run stopped in and the reason the gate gave, for the person."""
    for event in reversed(ran.get('trace') or []):
        if isinstance(event, dict) and event.get('room_id') and (event.get('rolled_back') or event.get('ok') is False):
            return str(event['room_id']), ' '.join(str(event.get('message') or event.get('detail') or '').split())[:240]
    return '', ''


def keep(service, run_id, name, what_for):
    """Save the cleared path as its own module, named and described, untested. The dungeon open on screen is
    put back afterwards, because saving a dungeon also opens it."""
    store = service.dungeon_map
    module_id = 'path_' + str(run_id)[3:]
    try:
        with store.lock:
            open_id = store.active_summary()['dungeon_id']
            try:
                made = service.pathfinder.crystallize_run(run_id, store, board_id=module_id)
            finally:
                store.load_board(open_id)
            module_id = made['crystallized_board_id']
            from .pathfinder_switch import made_by as _made_by, path_label
            label = path_label(service, name)
            # the module's own line is what the front door reads when it picks a module for a request
            saved = store.boards_dir / f'{module_id}.json'
            doc = json.loads(saved.read_text(encoding='utf-8'))
            doc.update(label=label, what_for=what_for, made_by=_made_by(service))
            saved.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
        return {'module_id': module_id, 'label': label, 'what_for': what_for, 'why': ''}
    except _HELD + (AttributeError,) as error:
        return {'module_id': None, 'label': None, 'what_for': what_for, 'why': str(error)[:300]}


def _line(value, limit):
    return ' '.join(str(value or '').split())[:limit].strip()


def make_path_drafted(service, text):
    """Pick a path for one request, run it, look at it a second time, and keep it when it does the job."""
    from .pathfinder_switch import OFF_WHY, is_on
    if not is_on(service):
        return {'state': 'no_plan', 'why': OFF_WHY, 'run_id': None, 'needs': '', 'kind': '', 'steps': [], 'result': None,
                'done': None, 'added': None, 'module_made': None, 'models': {}}
    planner, worker, spot = _alias(service, 'path_planner_model'), _alias(service, 'path_worker_model'), _alias(service, 'path_spot_model')
    out = {'state': 'HELD', 'why': '', 'run_id': None, 'needs': '', 'kind': '', 'steps': [], 'result': None, 'done': None,
           'added': None, 'module_made': None, 'models': {'planner': planner, 'worker': worker, 'spot': spot}}
    request = {'in/request.json': json.dumps({'request': text[:1400]}, ensure_ascii=False)}

    can = _ask(service, can_room(planner), request, 'Say whether one request can be finished by writing.')
    if can['state'] != 'cleared':
        return {**out, 'state': can['state'], 'why': can['why'] or 'the first question got no usable answer', 'run_id': can['run_id']}
    if can['wrote'].get('can') != 'yes':
        return {**out, 'state': 'cannot', 'needs': _line(can['wrote'].get('needs'), 160), 'run_id': can['run_id']}

    asked = _ask(service, kind_room(planner), request, 'Name the kind of writing one request asks for.')
    kind = clean_kind(asked['wrote']) if asked['state'] == 'cleared' else ''
    if not kind:
        return {**out, 'state': 'no_plan', 'run_id': asked['run_id'],
                'why': asked['why'] or 'it could not say in a few words what kind of writing this is'}
    # which route: a setting can fix it ("write" or "points"); otherwise one yes/no room picks from the menu
    fixed = {'write': 'no', 'points': 'yes'}.get(str(service.config.get('path_route') or ''))
    if fixed is None:
        asked = _ask(service, several_room(planner), request, 'Say whether one request lists several points or limits.')
        fixed = asked['wrote'].get('several') if asked['state'] == 'cleared' else None
    route = ROUTES.get(fixed) or ROUTES['no']  # no answer: the thinnest route, the one room that writes
    steps = [MENU[name]['label'] for name in route]

    ran = _run(service, path_board(kind, route, worker, spot), {'in/request.md': text.strip() + '\n'},
               'Do the one step this room is given.')
    out = {**out, 'run_id': ran['run_id'], 'kind': kind, 'steps': steps}
    result = _wrote(ran, RESULT, as_json=False)
    if ran['state'] != 'cleared' or not result:
        room, reason = _stopped_at(ran)
        return {**out, 'state': ran['state'] if ran['state'] != 'cleared' else 'no_result', 'result': result,
                'why': ran['why'] or (f'{room} did not pass its gate: {reason}' if room else 'the path did not finish')}
    done, added = (_wrote(ran, 'out/spot-done.json') or {}).get('done'), (_wrote(ran, 'out/spot-added.json') or {}).get('added')
    out = {**out, 'state': 'cleared', 'result': result.strip(), 'done': done, 'added': added}
    if done != 'yes':
        return out  # marked, not kept: a path that did not do the job is not a module
    # the name and the line the front door reads are the kind, put into a fixed sentence by a script
    what_for = f'Writes one piece of this kind from a plain request: {kind}. Only for a request that asks for that kind of writing.'
    return {**out, 'module_made': keep(service, ran['run_id'], kind[:1].upper() + kind[1:], what_for)}


def path_words_drafted(made):
    """What Fox says about it, in plain words."""
    state = made['state']
    if state == 'cannot':
        return ('No saved module does that job, and a path of writing steps cannot do it either: it needs '
                + (made['needs'] or 'something these rooms do not have') + '. Nothing was started.')
    if state == 'no_plan':
        return 'No saved module does that job, and Pathfinder could not plan a path for it: ' + made['why'] + '. Nothing was started.'
    if state != 'cleared':
        tried = (' Its path was: ' + ', then '.join(made['steps']) + '.') if made['steps'] else ''
        return 'No saved module does that job. Pathfinder tried to make a path and it did not finish: ' + (made['why'] or state) + '.' + tried
    lines = [f"No saved module does that job, so Pathfinder made a path for a {made['kind']}: "
             + ', then '.join(made['steps']) + ', then a second look.', '', made['result'], '']
    if made['done'] == 'yes':
        look = 'The second look said this does what you asked'
        look += ('. It also said it states things that are not in your request, so treat those as unchecked.'
                 if made['added'] == 'yes' else '.')
        lines.append(look)
        kept = made.get('module_made') or {}
        lines.append(f"Saved as the module \"{kept['label']}\" (untested), so a request like this reuses it."
                     if kept.get('module_id') else 'The path could not be saved as a module: ' + str(kept.get('why') or 'no reason given') + '.')
    else:
        lines.append('The second look did not say this does what you asked, so the path was not saved as a module.')
    return '\n'.join(lines)


def _scout_run_on(service):
    """Setting pathfinder_design: "scout_run" (absent by default), and Pathfinder not switched off."""
    if (getattr(service, 'config', None) or {}).get('pathfinder_design') != 'scout_run':
        return False
    try:
        from . import pathfinder_switch
        return pathfinder_switch.is_on(service)
    except ImportError:
        return True


def make_path(service, text):
    """One request with no module. With pathfinder_design "scout_run": built to the owner's scout-run paper
    from installed rooms (scout_run.py). Otherwise: today's writing path (make_path_drafted)."""
    if _scout_run_on(service):
        from . import scout_run
        return scout_run.make_path(service, text)
    return make_path_drafted(service, text)


def path_words(made):
    if isinstance(made, dict) and made.get('design') == 'scout_run':
        from . import scout_run
        return scout_run.path_words(made)
    return path_words_drafted(made)
