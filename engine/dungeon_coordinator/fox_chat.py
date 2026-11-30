"""Fox in a conversation: the chat loop.

The front door (front_door.py) hands a message to this file when it comes from a conversation. What is here:
answer at once, use what was said, ask one thing at a time, look named things up, make a dungeon when
none fits, and bring every stage and the result back into the conversation. Picking a saved module and the
writing path are the front door's and path_maker's; this file calls them first (see _theirs_first).

Older text of this file, from when it was the front door itself:

Fox's front door: check which module has this message, start its run at once, say which run has it.

Owner, 2026-11-28: "owl is the front door and routes the dungeon every instance he checks and starts another
dungeon run that should be quick and instantaneous." On a match the run starts at once; a module that has
never passed its tests runs as Test and Fox says so. No exact fit: "if a module is close you try to use that
and then from whatever failure point let pathfinder take over and then sure it up".

Deterministic: no model call happens here. Every decision is appended to routes.jsonl, so each test round
and a later System 1 router can learn from what was routed where and how it went.
"""
from __future__ import annotations

import base64
import datetime as _dt
import json
import re
import time
import uuid

from .prompt_router import _tokens
# One copy of what both files need: these are the front door's own, not copies of them.
from .front_door import (  # noqa: F401
    ORCHESTRATOR, _CLOSE_MAX_WORDS, _FAILURE_POINTS, _GENERIC_NAME_WORDS, _PLAIN_REASONS, _TELLING_KEYS,
    _TEXT_INPUT, _explain, _log, _orchestrator_room, _plain_reason, _short, _stopped_before_a_gate, takeover,
    takeovers, what_went_wrong,
)

# A module is chosen only through its own name. On 2026-11-28 the full test set (128 of the owner's past requests)
# showed that matching on words inside rooms' instructions sent nine unrelated requests to the diff review
# module; seven of them shared no word with its name at all.
# Small words that say nothing about which level is meant. On 2026-11-28 "Make a spreadsheet comparing three
# mini PCs" was sent to a review level because its label read "(three quests, each room sees its own slice)".
_COMMON_WORDS = frozenset({'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'each', 'own', 'its', 'for', 'the', 'and', 'with',
                           'from', 'into', 'then', 'than', 'this', 'that', 'all', 'any', 'more', 'most', 'make', 'made', 'run',
                           'use', 'see', 'look', 'get', 'set', 'ask', 'asked', 'second', 'first', 'last', 'next', 'by', 'on',
                           'in', 'of', 'to', 'a', 'an', 'is', 'it', 'at', 'as', 'or', 'be', 'do', 'my', 'me', 'we', 'you'})
_ENOUGH_WORDS = 12
_DROP_WORDS = frozenset({'skip', 'cancel', 'never mind', 'nevermind', 'stop', 'forget it'})


def _fixes(service):
    """The conversation fixes of 2026-11-29 (setting fox_chat_fixes; default off). Found by talking to Fox
    through the conversation endpoints on the test copy; each is described where it is used."""
    return (getattr(service, 'config', None) or {}).get('fox_chat_fixes') is True


def _pasted(text):
    """The material a message carries under its request: what follows the first blank line, when that is two
    lines or more. A request with nothing under it carries none."""
    _request, _gap, rest = str(text).strip().partition('\n\n')
    return rest.strip() + '\n' if len([line for line in rest.splitlines() if line.strip()]) >= 2 else ''


def _said_already(service, text, needs):
    """The one text file a level needs, when the owner's message already holds it. Until 2026-11-29 any message
    of twelve words counted: "Run the month-end close checks on my close pack: reconcile ..." was handed to
    Month-End Close as the close pack itself and its first script stopped on it."""
    if len(needs) != 1 or needs[0] == _ITEMS or not needs[0].lower().endswith(_TEXT_INPUT):
        return ''
    if _fixes(service):
        if needs[0] == 'in/request.md':
            return text.strip() + '\n'  # a path Pathfinder kept reads one file: the request itself is that file
        return _pasted(text)
    return text if len(text.split()) >= _ENOUGH_WORDS else ''


def _later(seconds, work, name):
    import threading
    timer = threading.Timer(seconds, work)
    timer.daemon = True
    timer.name = name
    timer.start()
    return timer


def _wait_seconds(service):
    from .front_door import _choice_wait
    return _choice_wait(service)


_RESULT_TEXT = ('.md', '.txt', '.csv')
_RECEIPT_MARKS = re.compile(r'^(?:marks_for_|blockers$|not_ready_because$|to_check$|findings$)')


def _result_words(service, request_id):
    """What a finished run made, for the person who asked: the piece itself, then what the level marked for
    them. Until 2026-11-29 Fox posted the last file of the last room, so a memo request ended with
    'adds-12.json: {"adds":"no"}'; the memo was never shown, and neither was the receipt's list of marks.

    A script picks the piece, no model: a level's last room writes its receipt, and the piece is the first
    text file that room reads; with none, the last text file of 200 bytes or more in room order. Everything
    is read through the checked results route, so a file that changed after its gate is never shown."""
    try:
        result = service.requests._verified_results(request_id)
        rooms = service.designer.get(service.requests.get(request_id)['draft_id']).get('rooms') or []
    except Exception:  # noqa: BLE001  nothing to show this way; the older line still gets posted
        return None
    if not result.get('ready') or not rooms:
        return None
    wrote = {}
    for item in result.get('files') or []:
        try:
            wrote[str(item.get('path'))] = base64.b64decode(item.get('base64') or '').decode('utf-8', errors='replace')
        except (ValueError, TypeError):
            continue

    def is_text(path):
        return isinstance(path, str) and path.startswith('out/') and path.lower().endswith(_RESULT_TEXT) and bool(wrote.get(path, '').strip())

    last = rooms[-1]
    piece = next((path for path in last.get('inputs') or [] if is_text(path)), None)
    if piece is None:
        long_ones = [path for path in wrote if is_text(path) and len(wrote[path].encode()) >= 200]
        piece = long_ones[-1] if long_ones else None
    parts = []
    if piece:
        body = wrote[piece].strip()
        parts.append(piece.rsplit('/', 1)[-1] + ':\n' + body[:6000] + ('\n(cut here; the whole file is in the run)' if len(body) > 6000 else ''))
    for path in last.get('outputs') or []:
        if not str(path).lower().endswith('.json'):
            continue
        try:
            receipt = json.loads(wrote.get(path) or '')
        except ValueError:
            continue
        if not isinstance(receipt, dict):
            continue
        marks = [mark.strip() for key, value in receipt.items() if _RECEIPT_MARKS.match(str(key)) and isinstance(value, list)
                 for mark in value if isinstance(mark, str) and mark.strip()]
        if marks:
            parts.append('Marked for you by the level:\n' + '\n'.join('- ' + mark[:400] for mark in marks[:12])
                         + (f'\n- and {len(marks) - 12} more in {str(path).rsplit("/", 1)[-1]}' if len(marks) > 12 else ''))
        if receipt.get('ready') is False:
            parts.append('The level says this is not ready.')
    return '\n\n'.join(parts) or None


_NO_FILE_WORDS = frozenset({'no notes', 'none', 'no file', 'no files', 'without', 'i have none', 'there are none', 'nothing', 'no'})


def _without_module(service, conversation_id, waiting):
    """A picked module asked for a file and none came: a Pathfinder tries the request without that module,
    from the request alone. When that cannot be done (it needs material only the owner has), nothing is made
    up: Fox says what is missing, and the module keeps waiting for its file."""
    module, text, needs = waiting['found']['module'], waiting['text'], waiting['needs']
    name = needs[0].rsplit('/', 1)[-1]
    try:
        from .path_maker import make_path, path_words
        made = make_path(service, text)
    except Exception as error:  # noqa: BLE001  a background run must never take the service down
        made = {'state': 'cannot', 'needs': type(error).__name__}
    _log(service, {**(waiting.get('row') or {}), 'without_module': module['module_id'], 'state': made.get('state'),
                   'run_id': made.get('run_id')})
    if made.get('state') == 'cannot':
        still = {**{key: value for key, value in waiting.items() if key != 'asked'}, 'tried': True}
        _pending(service)[conversation_id] = still
        _say(service, conversation_id, 'That cannot be done from the request alone' + (' (it needs ' + str(made.get('needs')) + ')' if made.get('needs') else '')
             + f". {module['label']} is still waiting for {name}: paste it when you have it and I will start it.",
             state='NEEDS_INPUT', kind='question', module_id=module['module_id'])
        return
    _say(service, conversation_id, path_words(made), state='SAID', kind='path',
         module_id=(made.get('module_made') or {}).get('module_id'), pathfinder_run_id=made.get('run_id'))


def _file_wait(service, conversation_id):
    """Fox asked for a file for a module the fit rooms picked: when the wait runs out with nothing pasted, go
    ahead without that module (owner, 2026-11-28: "ask, but then default to the first one if no answer")."""
    waiting = _pending(service).get(conversation_id) or {}
    if 'found' not in waiting:
        return
    token = waiting['asked'] = uuid.uuid4().hex

    def go():
        current = _pending(service).pop(conversation_id, None)
        if not current or current.get('asked') != token:
            if current is not None:
                _pending(service)[conversation_id] = current
            return
        _say(service, conversation_id, f"Nothing was pasted, so I am trying it without {current['found']['module']['label']}: "
             'a Pathfinder writes it from your request alone, if that can be done.', state='MAKING', kind='make')
        _without_module(service, conversation_id, current)
    _later(_wait_seconds(service), go, 'owl-front-door-file-wait')


def _take_module(service, conversation_id, text, module, attachments, row):
    """One saved module has the request: use what the owner already pasted, ask for the file it needs, or
    start it. Every line goes into the conversation."""
    found = {'fit': 'picked', 'module': module}
    needs = [path for path in _needs(service, module['module_id']) if path != _EVIDENCE]
    said = _said_already(service, text, needs) if _fixes(service) and not attachments else ''
    if _fixes(service) and not attachments and needs == ['in/request.md']:
        # a path Pathfinder kept was made from a request and reads one: this request is that file
        item, name = _as_file(needs[0], text.strip() + '\n')
        _say(service, conversation_id, f"{module['label']} does that (a path kept from an earlier request), so I am starting it.",
             state='STARTING', module_id=module['module_id'])
        _start_in_background(service, conversation_id, text, found, [item], {name: needs[0]}, row)
    elif said:
        item, name = _as_file(needs[0], said)
        _say(service, conversation_id, f"{module['label']} does that, so I am starting it. I used what you pasted under "
             f"your request as {name}.", state='STARTING', module_id=module['module_id'])
        _start_in_background(service, conversation_id, text, found, [item], {name: needs[0]}, row)
    elif needs:
        _pending(service)[conversation_id] = {'found': found, 'given': {}, 'needs': needs, 'text': text, 'row': row}
        waits = _fixes(service) and not (_made_levels(service).get(module['module_id']) or {})
        _say(service, conversation_id, _ask_for(module, needs[0], service)
             + (f' If you have none, say "no notes". With nothing in {_wait_seconds(service)} seconds I go ahead without this module: '
                'a Pathfinder writes it from your request alone, if that can be done.' if waits else ''),
             state='NEEDS_INPUT', kind='question', module_id=module['module_id'])
        if waits:
            _file_wait(service, conversation_id)
    else:
        _say(service, conversation_id, f"{module['label']} does that, so I am starting it.", state='STARTING',
             module_id=module['module_id'])
        _start_in_background(service, conversation_id, text, found, attachments, None, row)


def _ask_which(service, conversation_id, text, modules, attachments, row):
    """Several modules fit: ask, say what happens without an answer, and do that when the wait runs out."""
    wait = _wait_seconds(service)
    token = uuid.uuid4().hex
    _pending(service)[conversation_id] = {'choice': {'text': text, 'modules': modules, 'attachments': attachments, 'row': row, 'asked': token}}
    _say(service, conversation_id, 'More than one module fits: ' + ' or '.join(m['label'] for m in modules) + '. Say which to run. '
         f"If you do not, I start {modules[0]['label']} in {wait} seconds.", state='NEEDS_ANSWER', kind='question')

    def default():
        waiting = _pending(service).pop(conversation_id, None)
        if not waiting or (waiting.get('choice') or {}).get('asked') != token:
            if waiting is not None:
                _pending(service)[conversation_id] = waiting  # something newer is open: leave it alone
            return
        _say(service, conversation_id, f"No answer, so I went ahead with {modules[0]['label']}.", state='STARTING', module_id=modules[0]['module_id'])
        _take_module(service, conversation_id, text, modules[0], attachments, row)
    _later(wait, default, 'owl-front-door-default')


def _answer_which(service, conversation_id, choice, text, row, began):
    """The owner's reply to "which module?". None when it is not an answer but a new request."""
    from .front_door import _NEITHER, _ORDINALS
    modules = choice['modules']
    plain = ' '.join(text.lower().split()).strip(' .!')
    words = _tokens(text)
    scores = [len(words & _name_words(m['module_id'], m['label'])) for m in modules]
    index = scores.index(max(scores)) if max(scores) and scores.count(max(scores)) == 1 else None
    if index is None:
        for word, number in _ORDINALS:
            if (plain == word or plain.endswith(' ' + word) or plain.startswith(word + ' ') or f' {word} ' in f' {plain} ') and number < len(modules):
                index = number
                break
    row['ms'] = round((time.monotonic() - began) * 1000)
    if index is None:
        if plain in _NEITHER or plain.split(' ')[0] in _NEITHER or plain in _DROP_WORDS:
            _log(service, {**row, 'fit': 'dropped'})
            return {'reply': 'Okay, nothing started.', 'source': 'owl-front-door', 'front_door': {'fit': 'dropped', 'state': 'DROPPED', 'ms': row['ms']}}
        if len(words) > 12:
            return None
        _pending(service)[conversation_id] = {'choice': choice}
        return {'reply': 'Say which one: ' + ' or '.join(m['label'] for m in modules) + ', or neither.', 'source': 'owl-front-door',
                'front_door': {'fit': 'several', 'state': 'NEEDS_ANSWER', 'ms': row['ms']}}
    module = modules[index]
    _log(service, {**row, 'fit': 'chosen', 'module': module})
    _take_module(service, conversation_id, choice['text'], module, choice.get('attachments'), choice['row'])
    return {'reply': f"{module['label']}, then.", 'source': 'owl-front-door',
            'front_door': {'fit': 'chosen', **module, 'state': 'CHOSEN', 'ms': row['ms']}}


def _go_ahead_later(service, conversation_id):
    """A question before making is open: when the wait runs out with no answer, go ahead and let the room
    choose (owner, 2026-11-28: "ask, but then default to the first one if no answer. we want fox to be proactive")."""
    waiting = (_pending(service).get(conversation_id) or {}).get('make')
    if waiting is None:
        return
    token = waiting['asked'] = uuid.uuid4().hex

    def go():
        current = _pending(service).pop(conversation_id, None)
        make = (current or {}).get('make')
        if not make or make.get('asked') != token:
            if current is not None:
                _pending(service)[conversation_id] = current
            return
        answers = list(make['answers']) + [(question, None) for question in make['questions'][len(make['answers']):]]
        _say(service, conversation_id, 'No answer, so I am going ahead. Where you did not say, the room chooses, and I will say so in the result.',
             state='MAKING', kind='make')
        _make_now(service, make['text'], make['plan'], make['row'], conversation_id, answers)
    _later(_wait_seconds(service), go, 'owl-front-door-go-ahead')


def _name_words(module_id, label):
    """The words that name a level: its label up to the first bracket, or its id when it has no label.
    What comes in brackets after a name describes the level; it does not name it."""
    core = str(label or '').split('(')[0].strip() or str(module_id)
    return _tokens(core.replace('_', ' ').replace('-', ' ')) - _GENERIC_NAME_WORDS - _COMMON_WORDS


def _needs(service, module_id):
    """Files a level must be handed before it can start: inputs that no room in it produces, other than the
    request text itself. Read from the saved level, so it is known at once, without preparing a run."""
    try:
        rooms = service.dungeon_map.read_board(module_id).get('rooms') or []
    except (OSError, ValueError, KeyError):
        return []
    produced = {path for room in rooms for path in room.get('outputs') or []}
    needs = []
    for room in rooms:
        for path in room.get('inputs') or []:
            if isinstance(path, str) and path.startswith('in/') and path != 'in/task.txt' and path not in produced and path not in needs:
                needs.append(path)
    return needs


def _as_file(path, text):
    name = path.rsplit('/', 1)[-1]
    return {'name': name, 'base64': base64.b64encode(text.encode('utf-8')).decode('ascii')}, name


def _conversation(service):
    """The conversation this turn belongs to, when Fox is being talked to; None for a direct call."""
    return getattr(getattr(service, '_fox_turn', None), 'conversation_id', None)


_PATHFINDER_KINDS = ('path', 'made', 'make', 'plan', 'lookup')


def _say(service, conversation_id, content, **refs):
    """Post into the conversation later, without being asked: a run started, finished, or a plan is ready."""
    if not conversation_id:
        return
    if refs.get('kind') in _PATHFINDER_KINDS and (getattr(service, 'config', None) or {}).get('pathfinder_offer') is True:
        # Pathfinder is offered as an unfinished experiment: nothing it says or makes is presented as tested
        content = 'Pathfinder experiment (unfinished; nothing below is tested):\n' + str(content)
    try:
        from .pathfinder_switch import labelled
        content = labelled(service, content)
        service.chats.post(conversation_id, content, **refs)
    except Exception:  # noqa: BLE001  the work itself stands; only the note in the chat is missing
        pass


def check(service, text):
    """Which saved module has this message: an exact fit, a close one, or none. Reads only.

    Exact: the message uses two or more of the words that name the module. Close: it uses one of them and is
    a short message. Anything else is no fit, however many ordinary words it shares with the module's rooms.
    """
    words = _tokens(text)
    best = None
    for row in service.dungeon_map.list_boards().get('boards', []):
        module_id = str(row.get('board_id') or '')
        if not module_id:
            continue
        label = str(row.get('label') or module_id)
        hits = len(words & _name_words(module_id, label))
        newer = best is not None and hits == best['score'] and str(row.get('updated_at') or '') > best['updated_at']
        if hits and (best is None or hits > best['score'] or newer):
            # the same name on several saved levels: the one saved last is the current one
            best = {'module_id': module_id, 'label': label, 'score': hits, 'rooms': row.get('room_count', 0),
                    'updated_at': str(row.get('updated_at') or '')}
    if best is None:
        return {'fit': 'none', 'module': None}
    best.pop('updated_at', None)
    if best['score'] >= 2:
        return {'fit': 'exact', 'module': best}
    if len(words) <= _CLOSE_MAX_WORDS:
        return {'fit': 'close', 'module': best}
    return {'fit': 'none', 'module': None}


def start(service, text, module, attachments=None, bindings=None):
    """Start the run on that module now. The dungeon open on screen is not touched.

    Prepared once as a normal run: that preparation itself reports whether every room has passed its tests.
    Only a module that has not is prepared a second time, as a Test run.
    """
    with service.dungeon_map.viewing(module['module_id']):
        extra = {}
        if bindings:
            # naming which file is which is only accepted for the exact level and revision it was read from
            level = service.dungeon_map.load()
            extra = {'attachment_bindings': bindings, 'board_id': level['dungeon_id'], 'board_revision_id': level.get('revision_id')}
        record = service.requests.prepare(text, mode='use', attachments=attachments, **extra)
        tested = (record.get('normal_use_readiness') or {}).get('state') == 'SMOKE_READY'
        if not tested:
            record = service.requests.prepare(text, mode='test', attachments=attachments, **extra)
        if record['state'] == 'PREPARED':
            record = service.requests.run(record['request_id'])
    return {'mode': record['mode'], 'tested': tested, 'state': record['state'],
            'request_id': record['request_id'], 'job_id': record.get('job_id'),
            'missing_inputs': list(record.get('missing_inputs') or []),
            'blockers': [str(b)[:300] for b in (record.get('blockers') or [])][:6]}


def _reply(fit, module, run):
    label = module['label']
    lead = f'{label} has it' if fit == 'exact' else f'{label} is the closest module, so it has it'
    if run['state'] == 'QUEUED':
        note = '' if run['tested'] else ' It has not passed its tests yet, so this is a Test run.'
        return f"{lead} (run {run['job_id']}).{note} If it gets stuck, Pathfinder takes over. Results will show up here."
    if run['missing_inputs']:
        return (f"{label} fits, but it needs these files before it can start: {', '.join(run['missing_inputs'])}. "
                'Attach them and I will start it.')
    if run['state'] == 'NEEDS_INPUT':
        return f'{label} fits, but it needs a few answers from you before it can start.'
    why = run['blockers'][0] if run['blockers'] else 'it is not ready'
    return f'{label} is the closest module, but it could not start: {why}'


def keep_path(service, run_id, board_id=''):
    """Pathfinder found a path that works: save it as its own module, so it can be tested, measured and reused
    (owner, 2026-11-28: "making a module finding a path through the dungeon that works... then we can test and
    refine that module"). It is saved untested, so its first routed run is a Test run. The dungeon open on
    screen is put back afterwards, because saving a dungeon also opens it."""
    store = service.dungeon_map
    try:
        with store.lock:
            open_id = store.active_summary()['dungeon_id']
            try:
                made = service.pathfinder.crystallize_run(run_id, store, board_id=board_id)
            finally:
                store.load_board(open_id)
        return {'module_id': made['crystallized_board_id'], 'path': list(made['verified_path']), 'why': ''}
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        return {'module_id': None, 'path': [], 'why': str(error)[:300]}


def settle(service, request_id):
    """Look at a started run once. Still going: None. Cleared: 'CLEARED'. At a failure point: hand it to
    Pathfinder exactly once and return what happened."""
    record = service.requests.get(request_id)
    if record.get('takeover') or not record.get('job_id'):
        return record.get('takeover')
    job = service.store.get_job(record['job_id'])
    if job.status == 'CLEARED':
        return 'CLEARED'
    if job.status not in _FAILURE_POINTS:
        return None
    with service.requests.lock:
        record = service.requests.get(request_id)
        if record.get('takeover'):
            return record['takeover']
        record['takeover'] = {'state': 'STARTING', 'failed_status': job.status}
        service.requests._write(record)
    try:
        wrong = what_went_wrong(service, request_id)
    except (OSError, ValueError, KeyError, TypeError):
        wrong = None
    outcome = {'failed_status': job.status, 'failed_job_id': record['job_id'],
               'failure': (wrong or {}).get('summary') or str(
                   getattr(job, 'andon_reason', None) or (job.result_summary or {}).get('error') or '')[:300],
               'failed_room': (wrong or {}).get('room_id'),
               **takeover(service, request_id)}
    if outcome['state'].lower() == 'cleared' and outcome['run_id']:
        outcome['module_made'] = keep_path(service, outcome['run_id'])
    with service.requests.lock:
        record = service.requests.get(request_id)
        record['takeover'] = outcome
        service.requests._write(record)
    _log(service, {'at': _dt.datetime.now(_dt.timezone.utc).isoformat(timespec='seconds'), 'takeover_of': request_id,
                   'module_id': record['board_id'], 'text': str(record.get('prompt') or '')[:2000], **outcome})
    return outcome


def _watch(service, request_id, *, every=2.0, hours=6, conversation_id=None):
    """Follow one started run in the background until it clears or Pathfinder has taken it over."""
    import threading

    def follow():
        stop = getattr(service, 'stop_event', None) or threading.Event()
        deadline = time.monotonic() + hours * 3600
        try:
            while time.monotonic() < deadline and not stop.wait(every):
                outcome = settle(service, request_id)
                if outcome is not None:
                    _report(service, conversation_id, request_id, outcome)
                    return
        except Exception:  # noqa: BLE001  a watcher must never take the service down; the run itself is unaffected
            return
    threading.Thread(target=follow, name='owl-front-door-' + request_id, daemon=True).start()


def _last_output(service, job_id):
    """What the last room of a finished run wrote, for the chat: (file name, first part of the text)."""
    try:
        rooms = sorted(p for p in (service.root / 'jobs' / job_id).iterdir() if p.is_dir() and p.name.startswith('room_'))
    except OSError:
        return None
    for room in reversed(rooms):
        # verified outputs sit under the room's own scope folder; fall back to what the gate saw
        files = sorted(p for p in room.glob('*/verified/out/**/*') if p.is_file()) or sorted(room.glob('*/gate/work/out/*'))
        for path in files:
            if path.is_file():
                try:
                    return path.name, path.read_text(encoding='utf-8', errors='replace')[:1800]
                except OSError:
                    continue
    return None


def _report(service, conversation_id, request_id, outcome):
    """Bring the end of a run back into the conversation it came from, with the level and run it belongs to."""
    if not conversation_id:
        return
    try:
        record = service.requests.get(request_id)
        label = service.dungeon_map.read_board(record['board_id']).get('label') or record['board_id']
    except (OSError, ValueError, KeyError):
        record, label = {'board_id': None, 'job_id': None}, 'The run'
    refs = {'module_id': record.get('board_id'), 'request_id': request_id, 'job_id': record.get('job_id')}
    if outcome == 'CLEARED':
        body = f"{label} finished (run {record.get('job_id')})."
        if (str(record.get('board_id') or '').startswith(('path_', 'made_'))
                and (getattr(service, 'config', None) or {}).get('pathfinder_offer') is True):
            body += ' It is a path Pathfinder kept: an experiment, not a tested module.'
        made = (_result_words(service, request_id)
                if _fixes(service) and str(record.get('board_id')) not in _made_levels(service) else None)
        if made:
            _say(service, conversation_id, body + '\n\n' + made, state='CLEARED', **refs)
            return
        wrote = _last_output(service, record['job_id']) if record.get('job_id') else None
        if wrote:
            if wrote[0].lower().endswith('.csv') and (_made_levels(service).get(str(record.get('board_id'))) or {}).get('looked_up'):
                from .fox_lookup import unknown_note
                body += '\n' + unknown_note(wrote[1])
            body += f"\n\n{wrote[0]}:\n{wrote[1]}"
        _say(service, conversation_id, body, state='CLEARED', **refs)
        return
    if not isinstance(outcome, dict):
        return
    lines = [f"{label} stopped: {outcome.get('failure') or outcome.get('failed_status') or 'no reason recorded'}"]
    state = str(outcome.get('state') or '')
    if state.lower() == 'cleared':
        made = (outcome.get('module_made') or {}).get('module_id')
        lines.append('Pathfinder took it over and found a path that works.' + (f' I kept that path as a new level: {made}.' if made else ''))
    elif state == 'HELD':
        lines.append('Pathfinder could not take it over: ' + str(outcome.get('why') or 'no reason recorded') + '.')
    else:
        lines.append('Pathfinder took it over; state: ' + state + '.')
    _say(service, conversation_id, '\n'.join(lines), state=state or 'STOPPED', pathfinder_run_id=outcome.get('run_id'), **refs)


def _catalogue(service):
    """What the orchestrator may choose from: saved modules on this console and the builder tools."""
    modules = [{'module_id': str(row.get('board_id')), 'name': str(row.get('label') or row.get('board_id'))[:60],
                'rooms': row.get('room_count', 0), 'kind': 'saved module'}
               for row in service.dungeon_map.list_boards().get('boards', [])][:10]
    tools = [{'module_id': tool['module_id'][:16], 'name': tool['name'][:48], 'kind': 'builder tool'}
             for tool in service.module_library.register_support_tools() if tool.get('name') != ORCHESTRATOR][:10]
    return {'modules': modules + tools,
            'note': ('If no saved module does the job, say so in unresolved and name the builder tools that would make one. '
                     'If the result depends on something only the owner can tell you (for example which items to compare), '
                     'add it to unresolved as one short question ending in a question mark. Never invent that detail.')}


def orchestrate(service, text, attachments=None):
    """No saved module has this message: launch Pathfinder on the Request Processor & Orchestrator module
    (owner, 2026-11-28: "they should launch into pathfinder"). Runs to the end and returns the plan it wrote."""
    room = _orchestrator_room(service)
    if room is None:
        return {'state': 'UNAVAILABLE', 'why': 'This install has no ' + ORCHESTRATOR + ' module.', 'run_id': None, 'plan': None}
    alias = service.config.get('front_door_model') or service.config.get('designer_model') or service.config.get('default_model')
    board = {'dungeon_id': 'request_processor_orchestrator', 'label': ORCHESTRATOR, 'rooms': [{
        'id': 'orchestrate', 'label': ORCHESTRATOR, 'skill': 'dungeonos/request-processor', 'mission': room['mission'],
        'inputs': list(room['inputs']), 'outputs': list(room['outputs']), 'checks': list(room.get('checks') or []),
        'model': alias, 'model_tier': 'system_1_local', 'sandbox': 'ro', 'depends_on': []}]}
    running = [{'thread': t.get('thread'), 'who': t.get('who'), 'state': t.get('state')} for t in service._owl_threads(limit=4)
               if t.get('state') in ('RUNNING', 'QUEUED')][:4]
    names = [str(item.get('name')) for item in (attachments or []) if isinstance(item, dict)][:12]
    starter = {'in/request.json': json.dumps({'request': text[:1400], 'attachments': names}, ensure_ascii=False),
               'in/module-catalogue.json': json.dumps(_catalogue(service), ensure_ascii=False),
               'in/routing-state.json': json.dumps({'running': running}, ensure_ascii=False)}
    try:
        result = service.pathfinder.run_from_board({'board_id': 'active', 'board': board, 'goal': text[:1400],
                                                    'starter_files': starter, 'max_steps': 4,
                                                    **({'script': [{'action': 'ENTER_ROOM', 'room_id': 'orchestrate'},
                                                                   {'action': 'FINISH_DUNGEON'}]} if _fixes(service) else {})})
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        return {'state': 'HELD', 'why': str(error)[:300], 'run_id': None, 'plan': None}
    plan = None
    try:
        from pathlib import Path as _Path
        found = _Path(str(result.get('checkpoint_dir'))) / room['outputs'][0]
        plan = json.loads(found.read_text(encoding='utf-8')) if found.is_file() else None
    except (OSError, ValueError, TypeError):
        plan = None
    return {'state': str(result.get('status')), 'why': '', 'run_id': result.get('run_id'), 'plan': plan}


def _open_points(plan):
    """What the plan still needs settled. The planner writes one sentence or a list; both are accepted."""
    raw = (plan or {}).get('unresolved') or []
    if isinstance(raw, str):
        raw = [raw]
    return [str(point)[:300] for point in raw if str(point).strip()][:4]


def _owner_questions(plan):
    """The open points that are questions for the owner. A point that is a statement stays in the plan as it is."""
    asked = []
    for point in _open_points(plan):
        if point.rstrip().endswith('?'):
            # a statement may come first ("No saved module can do this. Which three?"): ask the question only
            asked.append(re.split(r'(?<=[.!])\s+', point.strip())[-1])
    return asked[:3]


def _plan_words(outcome):
    """The plan in a few plain lines for the chat."""
    plan = outcome.get('plan') or {}
    if outcome['state'] != 'cleared' or not plan:
        return 'Pathfinder could not finish a plan for that: ' + (outcome.get('why') or outcome['state']) + '.'
    chosen = [str(c.get('name') or c.get('module_id')) for c in plan.get('module_choices') or [] if isinstance(c, dict)]
    open_points = _open_points(plan)
    lines = ['Plan for: ' + str(plan.get('goal') or '')[:240]]
    lines.append('Modules it would use: ' + (', '.join(chosen) if chosen else 'none of the saved ones fit'))
    if open_points:
        lines.append('Still open: ' + ' | '.join(point[:160] for point in open_points))
    return '\n'.join(lines)


def _known_rooms(service, plan):
    """The menu, from what already exists: the rooms of each saved level the plan chose (owner, 2026-11-25:
    "first taking known rooms and paths until something new is needed"). Rooms keep their own gates."""
    saved = {str(row.get('board_id')) for row in service.dungeon_map.list_boards().get('boards', [])}
    rooms, used = [], []
    for choice in (plan or {}).get('module_choices') or []:
        module_id = str(choice.get('module_id') or '') if isinstance(choice, dict) else ''
        if module_id not in saved or module_id in used:
            continue
        try:
            level = service.dungeon_map.read_board(module_id)
        except (OSError, ValueError, KeyError):
            continue
        prefix = re.sub(r'[^A-Za-z0-9]+', '_', module_id)[:24]
        own = {str(room.get('id')) for room in level.get('rooms') or []}
        for room in level.get('rooms') or []:
            copy = json.loads(json.dumps(room))
            copy['id'] = f"{prefix}__{room.get('id')}"
            copy['depends_on'] = [f'{prefix}__{dep}' if str(dep).split('.', 1)[0] in own else dep for dep in room.get('depends_on') or []]
            copy['from_level'] = module_id
            rooms.append(copy)
        used.append(module_id)
    return rooms, used


_DRAFT_RULE = ('\n\n(Rules for the rooms, not part of the request: a room writes text files only, .csv .md .json or .txt, never '
               'a spreadsheet or other binary file; a table is a .csv. A room writes the finished content from what it knows, never an empty template or blank cells.)')
_NAMES_RULE = ('\n(The owner was asked: "{question}" The answer is handed to the last room as a file named items.txt, one per line, '
               'each time it runs. The result is about exactly those: in a table each of them is one row, and the columns are what '
               'is compared. Refer to them as "the items in items.txt"; never name them and never use placeholders.)')


_ITEMS = 'in/items.txt'
_EVIDENCE = 'in/evidence.md'
_DRAFT_TABLE, _TABLE_OUT = 'out/draft-table.csv', 'out/table.csv'
_EVIDENCE_RULE = (' Take every value from evidence.md, copied exactly as it is written there, a few words at most per cell; '
                  'where evidence.md does not give a value, write unknown.')
_JSON = {'pattern': r'\A\s*[\[{][\s\S]*[\]}]\s*\Z', 'sample': '{"a": 1}'}


_CSV_RULE = (' In a .csv file never put a comma or a double quote inside a cell; one row per line; fill every cell, and '
             'write unknown where you do not know the value instead of guessing.')
_ASK_SCHEMA = {'type': 'object', 'properties': {'questions': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 2}},
               'required': ['questions'], 'additionalProperties': False}


def _what_to_ask(service, text, alias):
    """One small question to a model, on its own: what does the result depend on that only the owner can say?
    The planner is asked to choose modules; whether it also thinks of this varies from run to run."""
    prompt = json.dumps({
        'request': text[:1200],
        'question': 'Which details does the result depend on that only the person asking can decide and that the request does not state?',
        'rules': 'At most two short questions, each ending in a question mark. Ask which specific items, people, places, dates or '
                 'amounts are meant when the request leaves them open (for example which products to compare). Do not ask about '
                 'file format, layout or wording. If the request already states everything needed, return an empty list.'})
    try:
        event = service.models.generate(alias, 'dungeon-designer', prompt, response_schema=_ASK_SCHEMA)
        raw = json.loads(event['text']).get('questions') or []
    except Exception:  # noqa: BLE001  no question is a valid outcome; the room then makes its own choice and Fox says so
        return []
    return [q.strip()[:300] for q in raw if isinstance(q, str) and q.strip().endswith('?')][:2]


_FACTS_SCHEMA = {'type': 'object', 'properties': {'facts': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 5}},
                 'required': ['facts'], 'additionalProperties': False}


def _what_facts(service, text, alias):
    """One small question to a model, on its own: which facts about each item does the request need?
    The answer is the search words for the lookup and the columns of the table. Three to five short names."""
    prompt = json.dumps({
        'request': text[:1200],
        'question': 'Which three to five facts about each item should be looked up to do this well?',
        'rules': 'Each fact is a short column name of one to three words, such as CPU, RAM, Storage, Price. No sentences.'})
    try:
        event = service.models.generate(alias, 'dungeon-designer', prompt, response_schema=_FACTS_SCHEMA)
        raw = json.loads(event['text']).get('facts') or []
    except Exception:  # noqa: BLE001  no list is a valid outcome; the lookup then uses the words of the request
        return []
    facts = [' '.join(str(fact).split()) for fact in raw if isinstance(fact, str)]
    return [fact for fact in dict.fromkeys(facts) if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 /'-]{0,23}", fact)][:5]


def _items(answer):
    """The names in an answer, when the answer is a list of two or more short names; otherwise nothing."""
    parts = [part.strip(' \t.;:-*"\'') for part in re.split(r',|;|\n|\band\b|\bvs\b', str(answer or ''))]
    parts = [part for part in parts if part]
    if (2 <= len(parts) <= 20 and all(len(part) <= 48 and len(part.split()) <= 6 for part in parts)
            and len({part.casefold() for part in parts}) == len(parts)):
        return parts
    return []


def _shape(path):
    """The lock that fits the kind of file, chosen by its ending, and what it checks in plain words."""
    if path.lower().endswith('.csv'):
        return ({'path': path, 'kind': 'csv_table', 'expected': {'min_rows': 1, 'filled': True}},
                'it reads as a table: a header row, at least one row, every row with the same number of cells and no cell left empty')
    if path.lower().endswith('.json'):
        return {'path': path, 'kind': 'regex_match', 'expected': dict(_JSON)}, 'it starts and ends like JSON'
    return {'path': path, 'kind': 'non_empty', 'expected': 80}, 'it is more than a line of text'


def _gate(path, names, looked_up=False):
    """A made room's gate, built from what the room is for: the kind of file it writes and, when the owner
    named the things it is about, those names. Returns the main lock, the extra locks and the plain words."""
    shape, shape_words = _shape(path)
    if not names:
        return shape, [], shape_words
    main = {'path': path, 'kind': 'text_has_lines_of_input', 'expected': {'input': _ITEMS}}
    extra = [] if path.lower().endswith('.json') else [{'id': 'shape', 'check': shape}]
    words = 'every name you gave is in it' + (', and ' + shape_words if extra else '')
    if path == _DRAFT_TABLE:
        return main, extra, words  # the draft is checked as a table; the script room after it deals with the values
    if looked_up and path.lower().endswith('.csv'):
        extra.append({'id': 'evidence', 'check': {'path': path, 'kind': 'csv_cells_in_input', 'expected': {'input': _EVIDENCE}}})
        words += ', and every value is either text from the looked-up pages or the word unknown'
    return main, extra, words


def _drafted_rooms(service, text, alias, last_failure='', names=None, asked='', looked_up=False, facts=None):
    """Nothing known fits, so something new is needed: the designer drafts the rooms (one to four). They are
    new and untested. Each gets a gate chosen by script from the kind of file it writes; the room that writes
    the result also has to use every name the owner gave. What the gate does not check is said out loud.
    A second draft is told the plain reason the first one could not be walked."""
    note = (_DRAFT_RULE + (_NAMES_RULE.replace('{question}', asked[:200]) if names else '')
            + ('\n(Facts about those items were looked up and are handed to the same room as evidence.md.)' if names and looked_up else '')
            + ('\n(The last draft could not be run: ' + last_failure[:240] + ')' if last_failure else ''))
    # the library is searched with the request alone; the owner's answers and the rules are for the designer
    draft = service.designer.create(text[:1400 - len(note.encode())] + note, query=text.split('\n\nThe owner answered:')[0].encode()[:480].decode('utf-8', 'ignore'))
    rooms = []
    last = len(draft['rooms'])
    for number, room in enumerate(draft['rooms'], 1):
        outputs = list(room['outputs'])
        deps = [f"new_{dep}.{draft['rooms'][dep - 1]['outputs'][0]}" for dep in room.get('depends_on') or []]
        named = bool(names) and number == last
        # a looked-up table: the model drafts it, then a script keeps only the values that are in the evidence
        cleaned = named and looked_up and outputs[0].lower().endswith('.csv')
        page = str(room['mission'])
        if cleaned:
            # one file name in the page: the designer's own name for the table gives way to the draft's
            page = (page.replace(outputs[0], '\x00').replace(outputs[0].rsplit('/', 1)[-1], _DRAFT_TABLE.rsplit('/', 1)[-1])
                    .replace('\x00', _DRAFT_TABLE))
            outputs[0] = _DRAFT_TABLE
        checks, constraints, words = [], [], []
        for index, path in enumerate(outputs):
            main, extra, said = _gate(path, names if named and index == 0 else None, looked_up)
            checks.append(main)
            constraints += [{**rule, 'id': f"{rule['id']}-{index + 1}"} for rule in extra]
            words.append(said)
        made = {'id': f'new_{number}', 'label': ' '.join(str(room['mission']).split()[:7]), 'skill': 'fox/made-room',
                'purpose': ' '.join(str(room['mission']).split()[:12]),
                'mission': page + (' Use every name in items.txt, spelled exactly as it is there.' if named else '')
                + (_CSV_RULE if any(path.lower().endswith('.csv') for path in outputs) else '')
                + (_EVIDENCE_RULE if named and looked_up else '')
                + (' The header row is exactly: Item,' + ','.join(facts) + '.' if named and facts and outputs[0].lower().endswith('.csv') else '')
                + (' The one file to write is out/draft-table.csv.' if cleaned else ''),
                'inputs': ['in/task.txt'] + ([_ITEMS] if named else []) + ([_EVIDENCE] if named and looked_up else [])
                + [dep.split('.', 1)[1] for dep in deps],
                'outputs': outputs, 'depends_on': deps, 'checks': checks,
                'model': alias, 'model_tier': 'system_1_local', 'sandbox': 'ro',
                'gate_note': 'gate: ' + '; '.join(words) + ('. Whether the pages themselves are right is not checked.'
                                                            if named and looked_up else '. Facts in it are not checked.')}
        if constraints:
            made['constraints'] = constraints
        rooms.append(made)
        if cleaned:
            main, extra, said = _gate(_TABLE_OUT, names, True)
            rooms.append({'id': f'new_{number + 1}', 'label': 'Keep only values found in the evidence (script)',
                          'skill': 'fox/table-keep-evidenced', 'station_id': 'table-keep-evidenced',
                          'purpose': 'A value that is not in the looked-up evidence becomes unknown',
                          'description': 'Deterministic. No model.', 'inputs': [_DRAFT_TABLE, _EVIDENCE, _ITEMS],
                          'depends_on': [f'new_{number}.{_DRAFT_TABLE}'], 'outputs': [_TABLE_OUT], 'checks': [main],
                          'constraints': [{**rule, 'id': rule['id'] + '-1'} for rule in extra],
                          'model_tier': 'system_1_local', 'sandbox': 'ro',
                          'gate_note': 'gate: ' + said + '. Whether the pages themselves are right is not checked.'})
    return rooms, draft.get('draft_id')


def _made_levels(service):
    """What Fox asked before it made each kept level, so the same question is asked when the level is reused."""
    try:
        return json.loads((service.root / 'owl-front-door' / 'made-levels.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _remember_made(service, module_id, facts):
    try:
        folder = service.root / 'owl-front-door'
        folder.mkdir(parents=True, exist_ok=True)
        known = _made_levels(service)
        known[module_id] = facts
        (folder / 'made-levels.json').write_text(json.dumps(known, ensure_ascii=False, indent=1, sort_keys=True), encoding='utf-8')
    except OSError:
        pass  # the level still stands; on reuse Fox asks for the file by its name instead of by the question


def _made_output(result):
    """What the last room on the path wrote, for the chat."""
    try:
        from pathlib import Path as _Path
        out = _Path(str(result.get('checkpoint_dir'))) / 'out'
        files = sorted((p for p in out.rglob('*') if p.is_file()), key=lambda p: p.stat().st_mtime)
        if files:
            return files[-1].name, files[-1].read_text(encoding='utf-8', errors='replace')[:1800]
    except (OSError, TypeError, ValueError):
        pass
    return None


def make(service, text, plan=None, conversation_id=None, answers=None):
    """No dungeon has this yet, so make one (owner, 2026-11-28: "Pathfinding is a way of building a module or
    level when a request doesn't have a module yet", "Pathfinder plans it. Scout runs it. And eventually we end
    up with a working module").

    The menu is the rooms of the saved levels the plan chose; when it chose none, the designer drafts new rooms.
    Pathfinder then walks the menu: it picks a room, a fresh scout runs it behind its gate, and it may ask for
    information before the next step. A path whose gates all pass is kept as a level under the words of the
    request, so the same request is a reuse next time.

    `answers` is what the owner said to the plan's open questions, as (question, answer or None for skipped).
    An answer that is a list of names becomes the room's items file, and the gate then requires those names."""
    alias = service.config.get('front_door_model') or service.config.get('designer_model') or service.config.get('default_model')
    answered = [(q, a) for q, a in answers or [] if a]
    names, names_question = [], ''
    for question, answer in answered:
        names = _items(answer)
        if names:
            names_question = question
            break
    brief = text + ('\n\nThe owner answered:\n' + '\n'.join(f'- {q} -> {a}' for q, a in answered) if answered else '')
    other = [(q, a) for q, a in answered if q != names_question]
    design = text + ('\n\nThe owner answered:\n' + '\n'.join(f'- {q} -> {a}' for q, a in other) if other else '')
    rooms, used = _known_rooms(service, plan)
    drafted = None
    looked, facts = None, []
    if not rooms and names:
        # the owner named what this is about: look those up, so the room copies facts instead of guessing them
        from .fox_lookup import lookup, lookup_words
        _say(service, conversation_id, f'Looking up {len(names)} items on the web first.', state='MAKING', kind='lookup')
        facts = _what_facts(service, design, alias)
        try:
            looked = lookup(service, names, design, facts)
        except Exception as error:  # noqa: BLE001  no lookup means unknown cells, not a stopped request
            from .fox_lookup import NOTHING
            looked = {'evidence': NOTHING + '\n', 'found': {}, 'held': {name: type(error).__name__ for name in names}}
        _say(service, conversation_id, lookup_words(looked, names), state='MAKING', kind='lookup',
             sources=[url for urls in looked['found'].values() for url in urls])
    if not rooms:
        rooms, drafted = _drafted_rooms(service, design, alias, names=names, asked=names_question, looked_up=looked is not None, facts=facts)
    if used:
        _say(service, conversation_id, f"Menu: {len(rooms)} rooms from {', '.join(used)}. Pathfinder is walking them now.", state='MAKING', kind='make')
    else:
        _say(service, conversation_id, f"Nothing saved fits, so the designer drafted {len(rooms)} new room{'s' if len(rooms) != 1 else ''}: "
             + '; '.join(room['label'] for room in rooms) + '. They are untested. The result has to pass this ' + rooms[-1]['gate_note']
             + ' Pathfinder is walking them now.', state='MAKING', kind='make')
    words = [w for w in re.findall(r'[a-z0-9]+', text.lower()) if w not in _COMMON_WORDS][:6]
    module_id = ('made_' + '_'.join(words))[:48].rstrip('_') + '_' + uuid.uuid4().hex[:6]
    starter = {'in/task.txt': brief[:1800]}
    if names and drafted:
        starter[_ITEMS] = '\n'.join(names) + '\n'
    if looked is not None:
        starter[_EVIDENCE] = looked['evidence']

    def walk(menu):
        board = {'dungeon_id': module_id, 'label': ' '.join(text.split())[:70], 'rooms': menu}
        found = service.pathfinder.run_from_board({'board_id': 'active', 'board': board, 'goal': text[:1400],
                                                   'starter_files': starter, 'max_steps': min(24, len(menu) + 2),
                                                   # drafted rooms come in the order they depend on each other: nothing to choose,
                                                   # so a script walks them; a menu of known rooms is still the model's to pick from
                                                   **({'script': [{'action': 'ENTER_ROOM', 'room_id': menu[0]['id']}]} if drafted else {})})
        said = [str(step.get('message')) for step in found.get('trace') or [] if isinstance(step, dict) and step.get('ok') is False and step.get('message')]
        why = said[-1] if said else str(found.get('pending_note') or '')
        if 'constraint evidence' in why:
            why = ('The table was rejected by its gate: a value was not text from evidence.md. Copy values exactly, or write unknown.')
        if 'constraint shape' in why:
            # say what the table lock wants, so the next draft and the owner both know
            why = ('The table was rejected by its gate: every row needs exactly as many cells as the header, no cell may be '
                   'empty, and no cell may contain a comma.')
        return found, why[:300]

    result, why = walk(rooms)
    state = str(result.get('status'))
    if state != 'cleared' and drafted and why:
        # the level ended for a stated reason: draft again with that reason in hand, and walk it once more
        _say(service, conversation_id, 'That draft could not be walked: ' + why + ' Drafting it again with that in mind.', state='MAKING', kind='make')
        rooms, drafted = _drafted_rooms(service, design, alias, why, names=names, asked=names_question, looked_up=looked is not None, facts=facts)
        result, why = walk(rooms)
        state = str(result.get('status'))
    kept = keep_path(service, result['run_id'], module_id) if state == 'cleared' and result.get('run_id') else {'module_id': None, 'path': [], 'why': ''}
    if kept['module_id'] and answers:
        _remember_made(service, kept['module_id'], {'questions': [q for q, _a in answers], 'names_question': names_question,
                                                    'looked_up': looked is not None, 'facts': facts})
    skipped = [q for q, a in answers or [] if not a]
    return {'state': state, 'run_id': result.get('run_id'), 'path': list(result.get('path') or []), 'from_levels': used,
            'drafted': drafted, 'rooms': len(rooms), 'module_id': kept['module_id'], 'kept_why': kept['why'],
            'failure': '' if state == 'cleared' else why, 'wrote': _made_output(result),
            'gate': rooms[-1].get('gate_note', '') if drafted else '', 'names': names, 'skipped': skipped,
            'looked_up': looked is not None, 'sources': looked['found'] if looked else {}}


def _make_words(outcome):
    if outcome['state'] != 'cleared':
        return ('Pathfinder could not finish a path for that (' + outcome['state'] + ').'
                + (' ' + outcome['failure'] if outcome.get('failure') else '') + ' Nothing was kept.')
    lines = [f"Pathfinder found a path through {len(outcome['path'])} room{'s' if len(outcome['path']) != 1 else ''} and every gate passed."]
    if outcome.get('module_id'):
        lines.append(f"I kept it as a level: {outcome['module_id']}. It is untested, so its next run is a Test run; ask again and I will reuse it.")
    elif outcome.get('kept_why'):
        lines.append('I could not keep the path: ' + outcome['kept_why'])
    if outcome.get('gate'):
        lines.append('The ' + outcome['gate'])
    if outcome.get('skipped'):
        lines.append('You skipped: ' + ' | '.join(q[:120] for q in outcome['skipped']) + ' The room made its own choice there.')
    if outcome.get('wrote'):
        if outcome.get('looked_up') and outcome['wrote'][0].lower().endswith('.csv'):
            from .fox_lookup import unknown_note
            lines.append(unknown_note(outcome['wrote'][1]))
        lines.append(f"\n{outcome['wrote'][0]}:\n{outcome['wrote'][1]}")
    return '\n'.join(lines)


def _theirs_first(service, text, skip_pick=False):
    """What the front door's own parts make of a request no module is named in.

    ('module', module)  its yes/no rooms picked exactly one saved module
    ('said', words)     it asked which of several modules, or its writing path finished (or failed) and said so
    ('cannot', needs)   no module does it and writing alone cannot: it needs a look-up, facts or a file
    ('none', '')        those parts are not on this build, or could not answer
    """
    try:
        from . import front_door as door
        from .path_maker import make_path, path_words
    except ImportError:
        return 'none', ''
    try:
        # skip_pick: the module picker already said no module does it, so the yes/no rooms are not asked again
        picked = ({'state': 'cleared', 'plan': {'goal': text[:240], 'module_choices': [], 'unresolved': []}} if skip_pick
                  else door.pick_module(service, text))
        choices = (picked.get('plan') or {}).get('module_choices') or [] if picked.get('state') == 'cleared' else None
        if choices:
            boards = service.dungeon_map.list_boards().get('boards', [])
            module = door.chosen_saved_module(picked['plan'], boards)
            if module is not None:
                return 'module', module
            if _fixes(service):
                saved = {str(row.get('board_id')): row for row in boards}
                several = []
                for choice in choices:
                    key = str(choice.get('module_id') or '') if isinstance(choice, dict) else ''
                    if key in saved and key not in [m['module_id'] for m in several]:
                        several.append({'module_id': key, 'label': str(saved[key].get('label') or key),
                                        'rooms': saved[key].get('room_count', 0), 'score': 0})
                if len(several) >= 2:
                    return 'several', several[:4]
            started, said = door._start_chosen(service, text, picked, None)  # several fit: it asks and sets its timer
            return 'said', (said or 'More than one module fits; say which to run.').strip()
        if choices is None:
            return 'none', ''
        made = make_path(service, text)
        if made['state'] == 'cannot':
            return 'cannot', str(made.get('needs') or '')
        if _fixes(service):
            return 'path', made
        return 'said', path_words(made)
    except Exception:  # noqa: BLE001  their parts failing must not stop the request; the route below still runs
        return 'none', ''


def _orchestrate_in_background(service, text, attachments, row, conversation_id=None, skip_pick=False):
    import threading

    def work():
        began = time.monotonic()
        what = ''
        if conversation_id:
            # called the way it always was unless the picker already said none (other code and tests replace it)
            what, value = _theirs_first(service, text, True) if skip_pick else _theirs_first(service, text)
            _log(service, {**row, 'theirs_first': what, 'seconds': round(time.monotonic() - began, 1)})
            if what == 'path':
                from .path_maker import path_words
                _say(service, conversation_id, path_words(value), state='SAID', kind='path',
                     module_id=(value.get('module_made') or {}).get('module_id'), pathfinder_run_id=value.get('run_id'))
                return
            if what == 'said':
                _say(service, conversation_id, value, state='SAID', kind='path')
                return
            if what == 'several':
                _ask_which(service, conversation_id, text, value, attachments, row)
                return
            if what == 'module':
                _take_module(service, conversation_id, text, value, attachments, row)
                return
            if what == 'cannot':
                _say(service, conversation_id, 'No saved module does that, and writing alone cannot do it'
                     + (' (it needs ' + value + ')' if value else '') + '. I am making a dungeon for it instead.', state='MAKING', kind='make')
        no_plan = bool(conversation_id) and _fixes(service) and what == 'cannot'
        try:
            outcome = ({'state': 'skipped', 'why': 'the fit rooms already said no saved module does it', 'run_id': None,
                        'plan': {'goal': text[:240], 'module_choices': [], 'unresolved': []}} if no_plan
                       else orchestrate(service, text, attachments))
        except Exception as error:  # noqa: BLE001  a background run must never take the service down
            outcome = {'state': 'HELD', 'why': type(error).__name__, 'run_id': None, 'plan': None}
        _log(service, {**row, 'orchestrated': True, 'state': outcome['state'], 'run_id': outcome['run_id'],
                       'why': outcome['why'], 'summary': _plan_words(outcome), 'plan': outcome['plan'],
                       'seconds': round(time.monotonic() - began, 1)})
        plan = outcome.get('plan') or {}
        questions = _owner_questions(plan)
        if conversation_id and not questions and not _known_rooms(service, plan)[0]:
            alias = service.config.get('front_door_model') or service.config.get('designer_model') or service.config.get('default_model')
            questions = _what_to_ask(service, text, alias)
        if not no_plan:
            _say(service, conversation_id, _plan_words(outcome), state=str(outcome['state']), kind='plan',
                 pathfinder_run_id=outcome.get('run_id'), questions=questions)
        if not conversation_id:
            return  # a direct call gets the plan, as before; making is for a conversation
        if questions:
            # the plan needs something only the owner knows: ask before making, one question at a time
            _pending(service)[conversation_id] = {'make': {'text': text, 'plan': plan, 'questions': questions, 'answers': [], 'row': row}}
            _say(service, conversation_id, _ask_make(questions, 0, _wait_seconds(service) if _fixes(service) else None),
                 state='NEEDS_ANSWER', kind='question', question=questions[0], number=1, of=len(questions))
            if _fixes(service):
                _go_ahead_later(service, conversation_id)
            return
        _make_now(service, text, plan, row, conversation_id, None)
    threading.Thread(target=work, name='owl-front-door-orchestrate', daemon=True).start()


def _ask_make(questions, index, wait=None):
    count = f'Question {index + 1} of {len(questions)}. ' if len(questions) > 1 else 'One question before I make it. '
    if wait:
        return (count + questions[index] + f' (Say skip to let the room choose, or cancel to drop this. With no answer in {wait} '
                'seconds I go ahead and let the room choose.)')
    return count + questions[index] + ' (Say skip to let the room choose, or cancel to drop this.)'


def _make_now(service, text, plan, row, conversation_id, answers):
    """Act on the plan: make the dungeon it describes, and say in the conversation how it went."""
    began = time.monotonic()
    try:
        made = make(service, text, plan, conversation_id, answers)
    except Exception as error:  # noqa: BLE001  a background run must never take the service down
        made = {'state': 'HELD', 'run_id': None, 'path': [], 'from_levels': [], 'drafted': None, 'rooms': 0, 'module_id': None,
                'kept_why': '', 'failure': f'{type(error).__name__}: {str(error)[:240]}', 'wrote': None}
    _log(service, {**row, 'made': True, **{k: v for k, v in made.items() if k != 'wrote'}, 'seconds': round(time.monotonic() - began, 1)})
    _say(service, conversation_id, _make_words(made), state='CLEARED' if made['state'] == 'cleared' else str(made['state']),
         kind='made', module_id=made.get('module_id'), pathfinder_run_id=made.get('run_id'))


def _answer_make(service, conversation_id, waiting, text, row, began):
    """This message answers a question Fox asked before making. Take it, ask the next one, or start making."""
    import threading
    said = text.strip().lower().rstrip('.!')
    questions, answers = waiting['questions'], waiting['answers']
    if said in _DROP_WORDS - {'skip'}:
        row.update(fit='dropped', ms=round((time.monotonic() - began) * 1000))
        _log(service, row)
        return {'reply': 'Dropped. Nothing was made.', 'source': 'owl-front-door', 'front_door': {'fit': 'dropped', 'state': 'DROPPED', 'ms': row['ms']}}
    answers.append((questions[len(answers)], None if said == 'skip' else text.strip()[:600]))
    row.update(fit='none', answered=len(answers), of=len(questions), ms=round((time.monotonic() - began) * 1000))
    _log(service, row)
    if len(answers) < len(questions):
        _pending(service)[conversation_id] = {'make': waiting}
        if _fixes(service):
            _go_ahead_later(service, conversation_id)
        return {'reply': _ask_make(questions, len(answers), _wait_seconds(service) if _fixes(service) else None), 'source': 'owl-front-door',
                'front_door': {'fit': 'none', 'state': 'NEEDS_ANSWER', 'question': questions[len(answers)],
                               'number': len(answers) + 1, 'of': len(questions), 'ms': row['ms']}}
    threading.Thread(target=_make_now, args=(service, waiting['text'], waiting['plan'], waiting['row'], conversation_id, answers),
                     name='owl-front-door-make', daemon=True).start()
    return {'reply': 'That is everything I needed. Pathfinder is making it now; the result will show up here.',
            'source': 'owl-front-door', 'action': 'making_in_background',
            'front_door': {'fit': 'none', 'state': 'MAKING', 'ms': row['ms']}}


def _start_in_background(service, conversation_id, text, found, attachments, bindings, row):
    """Fox has already answered. Get the run ready, start it, and say so in the conversation."""
    import threading

    def work():
        began = time.monotonic()
        files, named = attachments, bindings
        try:
            if bindings and _ITEMS in bindings.values() and _EVIDENCE in _needs(service, found['module']['module_id']):
                # a level Fox made with a lookup: look the new names up before it runs
                from .fox_lookup import lookup, lookup_words
                listed = next(name for name, path in bindings.items() if path == _ITEMS)
                names = [line.strip() for line in base64.b64decode(next(a['base64'] for a in attachments if a['name'] == listed)).decode().splitlines() if line.strip()]
                _say(service, conversation_id, f'Looking up {len(names)} items on the web first.', state='STARTING', kind='lookup')
                looked = lookup(service, names, text, (_made_levels(service).get(found['module']['module_id']) or {}).get('facts'))
                _say(service, conversation_id, lookup_words(looked, names), state='STARTING', kind='lookup',
                     sources=[url for urls in looked['found'].values() for url in urls])
                item, name = _as_file(_EVIDENCE, looked['evidence'])
                files, named = list(attachments) + [item], {**bindings, name: _EVIDENCE}
            run = start(service, text, found['module'], files, named)
        except Exception as error:  # noqa: BLE001  a background start must never take the service down
            run = {'mode': 'use', 'tested': False, 'state': 'HELD', 'request_id': None, 'job_id': None,
                   'missing_inputs': [], 'blockers': [str(error)[:300]]}
        _log(service, {**row, 'run': run, 'seconds': round(time.monotonic() - began, 1)})
        _say(service, conversation_id, _reply(found['fit'], found['module'], run), state=run['state'],
             module_id=found['module']['module_id'], request_id=run['request_id'], job_id=run['job_id'])
        if run['job_id']:
            _watch(service, run['request_id'], conversation_id=conversation_id)
    threading.Thread(target=work, name='owl-front-door-start', daemon=True).start()


def _pending(service):
    if not hasattr(service, '_fox_pending'):
        service._fox_pending = {}
    return service._fox_pending


def _ask_for(module, path, service=None):
    asked = (_made_levels(service).get(module['module_id']) or {}).get('names_question') if service is not None and path == _ITEMS else ''
    if asked:
        # a level Fox made: ask what it asked the first time
        return f"{module['label']} fits; I made it before. {asked} (Or say skip to drop this.)"
    return (f"{module['label']} fits. It needs {path.rsplit('/', 1)[-1]} to start. Paste what goes in it and I will use it, "
            'or say skip.')


def _front_door_unlabelled(service, text, attachments=None, *, launch_pathfinder=True):
    """Check, then start. A module that fits starts its own run; when none fits, Pathfinder starts on the
    Request Processor & Orchestrator module. None only when this install has neither.

    In a conversation Fox answers at once and the run is prepared in the background; what it needs from the
    owner it takes from what was said, or asks for one thing at a time."""
    began = time.monotonic()
    conversation_id = _conversation(service)
    row = {'at': _dt.datetime.now(_dt.timezone.utc).isoformat(timespec='seconds'), 'text': text[:2000]}
    if conversation_id:
        row['conversation_id'] = conversation_id
    try:
        waiting = _pending(service).pop(conversation_id, None) if conversation_id else None
        if waiting is not None and 'choice' in waiting:
            answered = _answer_which(service, conversation_id, waiting['choice'], text, row, began)
            if answered is not None:
                return answered
            waiting = None  # not an answer: a new request
        if waiting is not None and ('pickask' in waiting or 'offer' in waiting):
            # the module picker asked for a module's file, or offered Pathfinder: this message answers it
            from . import module_picker
            answered = module_picker.answer_pending(service, conversation_id, waiting, text, row, began)
            if answered is not None:
                return answered
            waiting = None  # not an answer: a new request
        if waiting is not None and 'make' in waiting:
            return _answer_make(service, conversation_id, waiting['make'], text, row, began)
        if (waiting is not None and _fixes(service) and 'found' in waiting and (waiting.get('asked') or waiting.get('tried'))
                and text.strip().lower().rstrip('.!') in _NO_FILE_WORDS):
            if waiting.get('tried'):
                # already tried without the file and it could not be done: the file is still what is needed
                _pending(service)[conversation_id] = waiting
                return {'reply': 'It cannot be done without ' + waiting['needs'][0].rsplit('/', 1)[-1] + '. Paste it when you have it, or say skip to drop this.',
                        'source': 'owl-front-door', 'front_door': {'fit': 'picked', 'state': 'NEEDS_INPUT', 'ms': round((time.monotonic() - began) * 1000)}}
            import threading
            threading.Thread(target=_without_module, args=(service, conversation_id, waiting), name='owl-front-door-without', daemon=True).start()
            row.update(fit='without', module=waiting['found']['module'], ms=round((time.monotonic() - began) * 1000))
            _log(service, row)
            return {'reply': 'Then a Pathfinder writes it from your request alone, if that can be done. What it makes shows up here.',
                    'source': 'owl-front-door', 'action': 'making_in_background',
                    'front_door': {'fit': 'without', 'state': 'MAKING', 'ms': row['ms']}}
        if waiting is not None and text.strip().lower().rstrip('.!') in _DROP_WORDS:
            row.update(fit='dropped', module=waiting['found']['module'], ms=round((time.monotonic() - began) * 1000))
            _log(service, row)
            return {'reply': 'Dropped. Nothing was started.', 'source': 'owl-front-door', 'front_door': {'fit': 'dropped', 'state': 'DROPPED', 'ms': row['ms']}}
        if waiting is not None:
            # this message is the answer to what Fox asked for
            found, given, request_text = waiting['found'], waiting['given'], waiting['text']
            # names for a level Fox made go in one per line, the way the room and its gate read them
            given[waiting['needs'][0]] = ('\n'.join(_items(text)) + '\n') if waiting['needs'][0] == _ITEMS and _items(text) else text
            remaining = waiting['needs'][1:]
        else:
            if conversation_id:
                from . import module_picker
                if module_picker.on(service):
                    # setting front_door_picker: "module". Scripts first, one room for the ambiguous case, a gate.
                    picked = module_picker.in_conversation(service, conversation_id, text, attachments, row, began)
                    if picked is not None:
                        return picked
            found = check(service, text)
            given, request_text, remaining = {}, text, []
            if found['module'] is not None and not attachments:
                # evidence is Fox's to fetch, never the owner's to paste
                needs = [path for path in _needs(service, found['module']['module_id']) if path != _EVIDENCE]
                said = _said_already(service, text, needs)
                if said:
                    given[needs[0]] = said  # the owner already said it
                else:
                    remaining = needs
        row.update(fit=found['fit'], module=found['module'])
        if found['module'] is None:
            row['ms'] = round((time.monotonic() - began) * 1000)
            from .pathfinder_switch import off_reply
            switched_off = off_reply(service, row.get('ms'))
            if switched_off is not None:
                _log(service, row)
                return switched_off
            if not launch_pathfinder or _orchestrator_room(service) is None:
                _log(service, row)
                return None
            if conversation_id:
                _orchestrate_in_background(service, text, attachments, row, conversation_id)
            else:
                _orchestrate_in_background(service, text, attachments, row)
            return {'reply': ('No module is named in that, so I am checking which one does it. If none does, a Pathfinder '
                              'makes a dungeon for it. What I find shows up here.') if conversation_id and _fixes(service) else
                             ('No saved dungeon has that yet, so I have sent a Pathfinder to make one. The plan, then the '
                              'result, will show up here.') if conversation_id else
                             ('No saved module has that yet, so Pathfinder has it: it is working out a plan with the '
                              'Request Processor. The plan will show up here.'),
                    'source': 'owl-front-door', 'front_door': {'fit': 'none', 'state': 'PATHFINDER_STARTED', 'ms': row['ms']}}
        if remaining and conversation_id:
            _pending(service)[conversation_id] = {'found': found, 'given': given, 'needs': remaining, 'text': request_text}
            row.update(asked_for=remaining[0], ms=round((time.monotonic() - began) * 1000))
            _log(service, row)
            return {'reply': _ask_for(found['module'], remaining[0], service), 'source': 'owl-front-door',
                    'front_door': {'fit': found['fit'], **found['module'], 'state': 'NEEDS_INPUT', 'asked_for': remaining[0],
                                   'still_needed': remaining, 'ms': row['ms']}}
        bindings = None
        if given:
            files = [_as_file(path, content) for path, content in given.items()]
            attachments = [item for item, _name in files]
            bindings = {name: path for (_item, name), path in zip(files, given)}
        if conversation_id:
            row['ms'] = round((time.monotonic() - began) * 1000)
            _start_in_background(service, conversation_id, request_text, found, attachments, bindings, row)
            used = ' I used what you wrote as ' + ', '.join(p.rsplit('/', 1)[-1] for p in given) + '.' if given else ''
            return {'reply': f"{found['module']['label']} fits, so I am starting it.{used} I will post here when it is running and again when it is done.",
                    'source': 'owl-front-door', 'action': 'starting_in_background',
                    'front_door': {'fit': found['fit'], **found['module'], 'state': 'STARTING', 'used_message_as': list(given), 'ms': row['ms']}}
        run = (start(service, request_text, found['module'], attachments, bindings) if bindings
               else start(service, request_text, found['module'], attachments) if attachments
               else start(service, request_text, found['module']))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError) as error:
        row.update(error=str(error)[:300], ms=round((time.monotonic() - began) * 1000))
        _log(service, row)
        return None
    ms = round((time.monotonic() - began) * 1000)
    row.update(run=run, ms=ms)
    _log(service, row)
    if run['job_id']:
        _watch(service, run['request_id'])  # a failure point hands the run to Pathfinder
    return {'reply': _reply(found['fit'], found['module'], run), 'source': 'owl-front-door',
            'front_door': {'fit': found['fit'], **found['module'], **run, 'ms': ms}}


def front_door(service, text, attachments=None, *, launch_pathfinder=True):
    """The door, with the Pathfinder label on its own immediate reply when a label is set (pathfinder_switch)."""
    from .pathfinder_switch import label_reply
    return label_reply(service, _front_door_unlabelled(service, text, attachments, launch_pathfinder=launch_pathfinder))
