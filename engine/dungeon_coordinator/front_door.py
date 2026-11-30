"""Fox's front door: check which module has this message, start its run at once, say which run has it.

Owner, 2026-11-28: "owl is the front door and routes the dungeon every instance he checks and starts another
dungeon run that should be quick and instantaneous." On a match the run starts at once; a module that has
never passed its tests runs as Test and Fox says so. No exact fit: "if a module is close you try to use that
and then from whatever failure point let pathfinder take over and then sure it up".

Deterministic: no model call happens here. Every decision is appended to routes.jsonl, so each test round
and a later System 1 router can learn from what was routed where and how it went.
"""
from __future__ import annotations

import datetime as _dt
import json
import time

from .prompt_router import _tokens

# A module is chosen only through its own name. On 2026-11-28 the full test set (128 of the owner's past requests)
# showed that matching on words inside rooms' instructions sent nine unrelated requests to the diff review
# module; seven of them shared no word with its name at all.
_GENERIC_NAME_WORDS = frozenset({'real', 'new', 'test', 'module', 'dungeon', 'skill', 'room', 'build',
                                 'production', 'crystallized', 'v1', 'v2', 'v3', 'copy', 'fork'})
_CLOSE_MAX_WORDS = 8


def _name_words(module_id, label):
    return _tokens(f'{module_id} {label}'.replace('_', ' ').replace('-', ' ')) - _GENERIC_NAME_WORDS


def check(service, text):
    """Which saved module has this message: an exact fit, a close one, or none. Reads only.

    Exact: the message uses two or more of the words that name the module. Close: it uses one of them and is
    a short message. Anything else is no fit, however many ordinary words it shares with the module's rooms.
    """
    words = _tokens(text)
    best = None
    for row in service.dungeon_map.list_boards().get('boards', []):
        module_id = str(row.get('board_id') or '')
        if not module_id or module_id.startswith('path_'):
            # a module Pathfinder made is named by a model, in ordinary words ("Thank you note"); it is
            # picked through its own "what it is for" line by the fit rooms, never through its name
            continue
        label = str(row.get('label') or module_id)
        hits = len(words & _name_words(module_id, label))
        if hits and (best is None or hits > best['score']):
            best = {'module_id': module_id, 'label': label, 'score': hits, 'rooms': row.get('room_count', 0)}
    if best is None:
        return {'fit': 'none', 'module': None}
    if best['score'] >= 2:
        return {'fit': 'exact', 'module': best}
    if len(words) <= _CLOSE_MAX_WORDS:
        return {'fit': 'close', 'module': best}
    return {'fit': 'none', 'module': None}


def start(service, text, module, attachments=None):
    """Start the run on that module now. The dungeon open on screen is not touched.

    Prepared once as a normal run: that preparation itself reports whether every room has passed its tests.
    Only a module that has not is prepared a second time, as a Test run.
    """
    with service.dungeon_map.viewing(module['module_id']):
        record = service.requests.prepare(text, mode='use', attachments=attachments)
        tested = (record.get('normal_use_readiness') or {}).get('state') == 'SMOKE_READY'
        if not tested:
            record = service.requests.prepare(text, mode='test', attachments=attachments)
        if record['state'] == 'PREPARED':
            record = service.requests.run(record['request_id'])
    run = {'mode': record['mode'], 'tested': tested, 'state': record['state'],
           'request_id': record['request_id'], 'job_id': record.get('job_id'),
           'missing_inputs': list(record.get('missing_inputs') or []),
           'blockers': [str(b)[:300] for b in (record.get('blockers') or [])][:6]}
    made = _file_from_request(text, run['missing_inputs']) if not attachments else None
    if made is not None:
        # The module needs one text file and none was attached: the request itself is that file. A script
        # writes it, word for word; nothing is summarised or invented. The run then starts as usual.
        again = start(service, text, module, [made])
        return {**again, 'made_from_request': [run['missing_inputs'][0]]}
    return run


_TEXT_INPUT = ('.md', '.txt')


def _file_from_request(text, missing):
    """The attachment to make when a module is missing exactly one text file and the owner attached nothing:
    his message, unchanged, under the file's name. Anything else (several files, a diff, a JSON spec) cannot
    honestly be made from a sentence, so it is still asked for."""
    import base64
    if len(missing) != 1 or not str(missing[0]).lower().endswith(_TEXT_INPUT) or len(str(text).strip()) < 40:
        return None
    name = str(missing[0]).rsplit('/', 1)[-1]
    return {'name': name, 'base64': base64.b64encode((str(text).strip() + '\n').encode('utf-8')).decode('ascii')}


def _reply(fit, module, run):
    label = module['label']
    lead = f'{label} has it' if fit == 'exact' else f'{label} is the closest module, so it has it'
    if run['state'] == 'QUEUED':
        note = '' if run['tested'] else ' It has not passed its tests yet, so this is a Test run.'
        used = (f" No file was attached, so I gave it your message as {', '.join(run['made_from_request'])}."
                if run.get('made_from_request') else '')
        return f"{lead} (run {run['job_id']}).{used}{note} If it gets stuck, Pathfinder takes over. Results will show up here."
    if run['missing_inputs']:
        return (f"{label} fits, but it needs these files before it can start: {', '.join(run['missing_inputs'])}. "
                'Attach them and I will start it.')
    if run['state'] == 'NEEDS_INPUT':
        return f'{label} fits, but it needs a few answers from you before it can start.'
    why = run['blockers'][0] if run['blockers'] else 'it is not ready'
    return f'{label} is the closest module, but it could not start: {why}'


def _log(service, row):
    try:
        folder = service.root / 'owl-front-door'
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / 'routes.jsonl').open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
    except OSError:
        pass  # the route still stands; only the learning record is missing


_FAILURE_POINTS = ('FAILED', 'ANDON')
_TELLING_KEYS = ('reasons', 'findings', 'unexpected_files', 'errors', 'missing', 'message', 'error')


def _short(value, limit=300):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _explain(check, text):
    """One check against what the room actually wrote, in plain words. Reads only; decides nothing."""
    path, kind, want = check.get('path'), check.get('kind'), check.get('expected')
    if kind in ('json_subset', 'json_required_keys', 'json_equals'):
        try:
            data = json.loads(text)
        except ValueError:
            return [f'{path} is not valid JSON.']
        if not isinstance(data, dict):
            return [f'{path} is not a JSON object.']
        lines = []
        if kind == 'json_required_keys':
            missing = [key for key in want if key not in data]
            if missing:
                lines.append(f"{path} is missing: {', '.join(missing)}.")
        elif isinstance(want, dict):
            for key, value in want.items():
                if key not in data:
                    lines.append(f'{path} has no "{key}"; the check wants {_short(value, 80)}.')
                elif data[key] != value:
                    lines.append(f'{path} says {key} = {_short(data[key], 80)}; the check wants {_short(value, 80)}.')
        told = [key for key in _TELLING_KEYS if data.get(key)] or [
            key for key, value in data.items() if isinstance(value, list) and value and key not in (want or {})]
        lines.extend(f'{key}: {_short(data[key])}' for key in told[:3])
        return lines
    if kind == 'contains_all':
        missing = [item for item in want if item not in text]
        return [f"{path} does not contain: {_short(missing)}."] if missing else []
    if kind == 'not_contains':
        present = [item for item in want if item in text]
        return [f"{path} contains what it must not: {_short(present)}."] if present else []
    if kind == 'text_equals':
        return [] if text.strip() == str(want).strip() else [f'{path} says "{_short(text.strip(), 120)}"; the check wants "{_short(want, 120)}".']
    if kind == 'non_empty':
        return [f'{path} is too short ({len(text.encode())} bytes; the check wants at least {want}).']
    return [f'{path} did not pass its {kind} check.']


_PLAIN_REASONS = (
    ('CORD_CAPACITY_HELP', 'its input files are larger than a model room may read. Split the room or have it read less; a bigger model has the same limit.'),
    ('JSONDecodeError', "the model's answer was not valid JSON."),
    ('Artifact protocol rejected', 'the model did not return the declared files in the required shape.'),
    ('authority changed', 'the model or runner behind the room changed while it ran; run the Test again.'),
    ('Overflow model', None),
)


def _plain_reason(reason):
    text = str(reason or '').strip()
    for marker, plain in _PLAIN_REASONS:
        if marker in text:
            return plain or _short(text)
    return _short(text) if text else 'no reason was recorded.'


def _stopped_before_a_gate(service, record, job_id, stopped):
    """A room that stopped before any gate ran (for example every model was refused its input): say which room,
    which models were tried and the last reason, in plain words. None when the run is not at a failure point."""
    if not stopped.get('room_id'):
        return None
    try:
        job = service.store.get_job(job_id)
    except (KeyError, ValueError, OSError):
        return None
    if job.status not in _FAILURE_POINTS:
        return None
    card = str(stopped['room_id'])
    source_id = (record.get('board_room_map') or {}).get(card, card)
    try:
        rooms = service.dungeon_map.read_board(record['board_id']).get('rooms') or []
    except (OSError, ValueError, KeyError):
        rooms = []
    label = next((r.get('label') for r in rooms if r.get('id') == source_id), None) or source_id
    tried = [str(alias) for alias in stopped.get('tried') or [] if alias]
    reason = _plain_reason(stopped.get('reason') or getattr(job, 'andon_reason', None))
    lines = [f"Tried {', then '.join(tried)}." if tried else 'No model finished.', 'Last reason: ' + reason]
    return {'room_id': source_id, 'label': label, 'lines': lines, 'summary': f'{label} stopped the run. ' + ' '.join(lines)}


def what_went_wrong(service, request_id):
    """For the person, not for the agent in the room: which room stopped the run, what its check wanted and
    what the room actually wrote (owner, 2026-11-28: "even if the agent inside doesn't get a reason i need to
    see whats wrong inside so it can be fixed cleanly and the user can help"). None when nothing failed."""
    record = service.requests.get(request_id)
    job_id = record.get('job_id')
    if not job_id:
        blockers = [str(b) for b in record.get('blockers') or []]
        return {'room_id': None, 'label': None, 'lines': blockers,
                'summary': 'It did not start: ' + ' '.join(blockers)} if blockers else None
    failed, stopped = None, {}
    try:
        with (service.root / 'jobs' / job_id / 'events.jsonl').open(encoding='utf-8') as handle:
            for line in handle:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get('event') == 'room_attempt_completed':
                    failed = event if event.get('cleared') is False else None
                    stopped = {} if event.get('cleared') else stopped
                elif event.get('event') == 'room_attempt_started':
                    stopped = {**stopped, 'room_id': event.get('room_id'), 'tried': stopped.get('tried', []) + [event.get('implementation')]}
                elif event.get('event') == 'escalation_retry':
                    stopped = {**stopped, 'reason': event.get('reason')}
    except OSError:
        return None
    if failed is None:
        return _stopped_before_a_gate(service, record, job_id, stopped)
    card = str(failed.get('room_id'))
    source_id = (record.get('board_room_map') or {}).get(card, card)
    try:
        rooms = service.dungeon_map.read_board(record['board_id']).get('rooms') or []
    except (OSError, ValueError, KeyError):
        rooms = []
    room = next((r for r in rooms if r.get('id') == source_id), {})
    label = room.get('label') or source_id
    work = service.root / 'jobs' / job_id / card / str(failed.get('attempt_id')) / 'gate' / 'work'
    lines = []
    for check in room.get('checks') or []:
        try:
            wrote = (work / str(check.get('path'))).read_text(encoding='utf-8', errors='replace')[:65536]
        except OSError:
            lines.append(f"{check.get('path')} was not written.")
            continue
        lines.extend(_explain(check, wrote))
    if not lines:
        detail = [part.strip() for part in str(failed.get('detail') or '').splitlines() if part.strip()]
        lines = [_short(detail[-1])] if detail else ['The room did not pass its gate; no report was kept.']
    return {'room_id': source_id, 'label': label, 'lines': lines, 'summary': f'{label} stopped the run. ' + ' '.join(lines)}


def takeover(service, request_id):
    """The run failed: Pathfinder takes the same request over on the same module (owner, 2026-11-28).

    Pathfinder walks the module's rooms itself, retrying with the failure in hand and asking the librarian or
    researcher when it lacks something. It re-enters from the module's first room: the scout cannot yet be
    seeded with the rooms that already cleared in the failed run.
    """
    failed = service.requests.get(request_id)
    with service.dungeon_map.viewing(failed['board_id']):
        record = service.requests.prepare(
            failed['prompt'], mode='test', privacy_mode=failed.get('privacy_mode'),
            reuse_request_id=request_id if failed.get('attachments') else None)
        if record['state'] != 'PREPARED':
            return {'state': 'HELD', 'request_id': record['request_id'], 'run_id': None, 'path': [],
                    'why': '; '.join(str(b) for b in record.get('blockers') or [])[:300] or record['state']}
        try:
            result = service.requests.run_scout(record['request_id'])
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            return {'state': 'HELD', 'request_id': record['request_id'], 'run_id': None, 'path': [], 'why': str(error)[:300]}
    return {'state': str(result.get('status') or 'RECORDED'), 'request_id': record['request_id'],
            'run_id': result.get('run_id'), 'path': list(result.get('path') or []), 'why': ''}


def keep_path(service, run_id):
    """Pathfinder found a path that works: save it as its own module, so it can be tested, measured and reused
    (owner, 2026-11-28: "making a module finding a path through the dungeon that works... then we can test and
    refine that module"). It is saved untested, so its first routed run is a Test run. The dungeon open on
    screen is put back afterwards, because saving a dungeon also opens it."""
    store = service.dungeon_map
    try:
        with store.lock:
            open_id = store.active_summary()['dungeon_id']
            try:
                made = service.pathfinder.crystallize_run(run_id, store)
            finally:
                store.load_board(open_id)
        return {'module_id': made['crystallized_board_id'], 'path': list(made['verified_path']), 'why': ''}
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        return {'module_id': None, 'path': [], 'why': str(error)[:300]}


_SECOND_LOOK = {('out/spot-done.json', 'done', 'yes'): 'The second look said this does what you asked.',
                ('out/spot-done.json', 'done', 'no'): 'The second look did not say this does what you asked.',
                ('out/spot-added.json', 'added', 'yes'): 'It also said it states things that are not in your request, so treat those as unchecked.'}


def finished_words(service, request_id):
    """What a cleared run wrote, for the chat: its last piece of text, whole, and any short yes/no answers
    after it. Read from the verified results only; nothing is marked or changed. None when there is nothing."""
    import base64
    try:
        result = service.requests._verified_results(request_id)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError):
        return None
    if not result.get('ready'):
        return None
    text, notes = '', []
    for item in result.get('files') or []:
        try:
            wrote = base64.b64decode(item.get('base64') or '').decode('utf-8', errors='replace').strip()
        except (ValueError, TypeError):
            continue
        path = str(item.get('path') or '')
        if path.lower().endswith(_TEXT_INPUT) and wrote:
            text = wrote  # the last text file in room order is the result
        elif path.lower().endswith('.json') and len(wrote) <= 200:
            try:
                answer = json.loads(wrote)
            except ValueError:
                continue
            said = [words for (file, key, value), words in _SECOND_LOOK.items()
                    if file == path and isinstance(answer, dict) and answer.get(key) == value]
            if said:
                notes.extend(said)
            elif item.get('role') == 'terminal' and not path.startswith('out/spot-'):
                notes.append(path.rsplit('/', 1)[-1] + ': ' + wrote)
    if not text and not notes:
        return None
    return '\n\n'.join(part for part in (text[:2000], ' '.join(notes)) if part)


def _say_finished(service, request_id):
    """A started run cleared: put what it wrote where Fox shows it, once. Found 2026-11-28: a run that
    finished with a verdict showed up in "what is running?" only as the line that had started it."""
    try:
        with service.requests.lock:
            record = service.requests.get(request_id)
            if record.get('finished_said'):
                return
            record['finished_said'] = True
            service.requests._write(record)
        words = finished_words(service, request_id)
        if not words:
            return
        try:
            label = str(service.dungeon_map.read_board(record['board_id']).get('label') or record['board_id'])
        except (OSError, ValueError, KeyError):
            label = str(record.get('board_id') or 'The module')
        _log(service, {'at': _dt.datetime.now(_dt.timezone.utc).isoformat(timespec='seconds'), 'orchestrated': True,
                       'finished': True, 'state': 'CLEARED', 'run_id': record.get('job_id'), 'module_id': record.get('board_id'),
                       'text': str(record.get('prompt') or '')[:2000], 'why': '',
                       'summary': f"{label} finished (run {record.get('job_id')}).\n\n{words}"})
    except Exception:  # noqa: BLE001  telling must never break the run it tells about
        return


def settle(service, request_id):
    """Look at a started run once. Still going: None. Cleared: 'CLEARED'. At a failure point: hand it to
    Pathfinder exactly once and return what happened."""
    record = service.requests.get(request_id)
    if record.get('takeover') or not record.get('job_id'):
        return record.get('takeover')
    job = service.store.get_job(record['job_id'])
    if job.status == 'CLEARED':
        _say_finished(service, request_id)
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


def takeovers(service, limit=6):
    """Latest Pathfinder takeovers, newest first, for Fox's thread list."""
    try:
        lines = (service.root / 'owl-front-door' / 'routes.jsonl').read_text(encoding='utf-8').splitlines()
    except OSError:
        return []
    rows = []
    for line in reversed(lines[-400:]):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get('takeover_of') or row.get('orchestrated'):
            rows.append(row)
            if len(rows) >= limit:
                break
    return rows


def _watch(service, request_id, *, every=2.0, hours=6):
    """Follow one started run in the background until it clears or Pathfinder has taken it over."""
    import threading

    def follow():
        stop = getattr(service, 'stop_event', None) or threading.Event()
        deadline = time.monotonic() + hours * 3600
        try:
            while time.monotonic() < deadline and not stop.wait(every):
                if settle(service, request_id) is not None:
                    return
        except Exception:  # noqa: BLE001  a watcher must never take the service down; the run itself is unaffected
            return
    threading.Thread(target=follow, name='owl-front-door-' + request_id, daemon=True).start()


ORCHESTRATOR = 'Request Processor & Orchestrator'


def _orchestrator_room(service):
    """the owner's own module for this job, from the built-in builder tools: it reads the request, the catalogue of
    available modules and what is running, and writes a plan. None when this install does not have it."""
    for tool in service.module_library.register_support_tools():
        if tool.get('name') == ORCHESTRATOR:
            rooms = service.module_library.get(tool['module_id']).get('rooms') or []
            return rooms[0] if rooms else None
    return None


def _what_it_is_for(service, board_id):
    """A saved module in one line, read off the module itself by script: what its first room is told to do,
    which files it needs handed in, and what it hands back. Owner, 2026-11-28: a module "needs to be able to
    match the way a model picks skills", and a skill is picked by its name and what it says it is for."""
    try:
        doc = json.loads((service.dungeon_map.boards_dir / f'{board_id}.json').read_text(encoding='utf-8'))
    except (OSError, ValueError, AttributeError):
        return {}
    rooms = [room for room in doc.get('rooms') or [] if isinstance(room, dict)]
    if not rooms:
        return {}
    made = {path for room in rooms for path in room.get('outputs') or []}
    needs = sorted({path for room in rooms for path in room.get('inputs') or []
                    if isinstance(path, str) and path.startswith('in/') and path not in made})[:4]
    # A room's page is written for the worker inside it ("You are an independent reviewer ..."), not for
    # someone choosing a module, and a script room has no page at all. What tells a chooser what a module
    # is for is the names of its steps and each step's own short description. Found 2026-11-28: with the
    # first room's page as the description, the pick room answered "none" to a review request every time.
    steps = [' '.join(str(room.get('label') or room.get('id') or '').split())[:60] for room in rooms][:6]
    # First choice: the module's own line, "what_for", written for whoever chooses (a skill's description
    # does the same job). Found later the same day: a converted module's rooms carry their page as their
    # "description" too, so the chooser was again reading "You are an independent reviewer ..." and said
    # "none" to a long review request three times of three. A description that is the start of the room's
    # own page is a page, not a description, and is skipped; with nothing left the name and steps stand alone.
    about = ' '.join(str(doc.get('what_for') or '').split())[:300]
    if not about:
        about = next((text[:200] for text, page in (
            (' '.join(str(room.get('description') or '').split()),
             ' '.join(str(room.get('mission') or room.get('instructions') or '').split())) for room in rooms)
            if text and not (page and page.startswith(text[:80]))), '')
    return {'does': about, 'steps': steps, 'needs': needs, 'hands_back': list(rooms[-1].get('outputs') or [])[:3]}


def _catalogue(service):
    """What the orchestrator may choose from: saved modules on this console and the builder tools."""
    # A builder tool saved as a dungeon (Dungeon Doctor, Script Finder ...) works on dungeons, not on the
    # owner's request, and a bare script is one step, not a module. Listed as ordinary modules they get
    # picked: on 2026-11-28 a request to review a code change was handed to Dungeon Doctor.
    tool_names = {str(tool.get('name')) for tool in service.module_library.register_support_tools()}
    modules = [{'module_id': str(row.get('board_id')), 'name': str(row.get('label') or row.get('board_id'))[:60],
                'rooms': row.get('room_count', 0), 'kind': 'saved module',
                **_what_it_is_for(service, str(row.get('board_id')))}
               for row in service.dungeon_map.list_boards().get('boards', [])
               if str(row.get('label')) not in tool_names and not str(row.get('label') or '').startswith('Script · ')][:60]
    tools = [{'module_id': tool['module_id'][:16], 'name': tool['name'][:48], 'kind': 'builder tool'}
             for tool in service.module_library.register_support_tools() if tool.get('name') != ORCHESTRATOR][:10]
    return {'modules': modules + tools,
            'note': 'Choose a saved module only when what it does is the job asked for. A builder tool works on '
                    'dungeons themselves, never on the request. If no saved module does the job, say so in '
                    'unresolved and name the builder tools that would make one.'}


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
                                                    # one room: there is nothing to choose, so no model is asked
                                                    # which room is next. Found 2026-11-28: that call went to a
                                                    # model switched off on this machine and the plan failed in
                                                    # a tenth of a second ("decision_failed").
                                                    'script': [{'action': 'ENTER_ROOM', 'room_id': 'orchestrate'},
                                                               {'action': 'FINISH_DUNGEON'}]})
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


def _plan_words(outcome):
    """The plan in a few plain lines for the chat."""
    plan = outcome.get('plan') or {}
    if outcome['state'] != 'cleared' or not plan:
        return 'Pathfinder could not finish a plan for that: ' + (outcome.get('why') or outcome['state']) + '.'
    chosen = [str(c.get('name') or c.get('module_id')) for c in plan.get('module_choices') or [] if isinstance(c, dict)]
    open_points = [str(u) for u in plan.get('unresolved') or []][:4]
    lines = ['Plan for: ' + str(plan.get('goal') or '')[:240]]
    lines.append('Modules it would use: ' + (', '.join(chosen) if chosen else 'none of the saved ones fit'))
    if open_points:
        lines.append('Still open: ' + ' | '.join(point[:160] for point in open_points))
    return '\n'.join(lines)


def chosen_saved_module(plan, boards):
    """The one saved module the plan chose, or None. The Request Processor names modules from the catalogue
    it was handed; only a module saved on this console can be started, and only when the plan names exactly
    one of them: two or more is a plan for several runs, which nothing here starts as one."""
    saved = {str(row.get('board_id')): row for row in boards or [] if row.get('board_id')}
    by_name = {str(row.get('label') or '').strip().lower(): key for key, row in saved.items() if row.get('label')}
    found = []
    for choice in (plan or {}).get('module_choices') or []:
        if isinstance(choice, str):
            choice = {'module_id': choice, 'name': choice}
        if not isinstance(choice, dict):
            continue
        key = str(choice.get('module_id') or '')
        key = key if key in saved else by_name.get(str(choice.get('name') or '').strip().lower())
        if key and key not in found:
            found.append(key)
    if len(found) != 1:
        return None
    row = saved[found[0]]
    return {'module_id': found[0], 'label': str(row.get('label') or found[0]), 'rooms': row.get('room_count', 0), 'score': 0}


def _start_chosen(service, text, outcome, attachments):
    """Hybrid routing (owner, 2026-11-28: "if a module is close you try to use that"): when the plan picks
    one saved module, start that module's run now, exactly as a request that named it would."""
    if outcome.get('state') != 'cleared' or not outcome.get('plan'):
        return None, ''
    boards = service.dungeon_map.list_boards().get('boards', [])
    module = chosen_saved_module(outcome['plan'], boards)
    if module is None:
        # several saved modules fit: say so and let the owner choose, instead of starting one of them blind
        labels = {str(row.get('board_id')): str(row.get('label') or row.get('board_id')) for row in boards}
        named = [labels[str(c.get('module_id'))] for c in outcome['plan'].get('module_choices') or []
                 if isinstance(c, dict) and str(c.get('module_id')) in labels]
        if len(named) >= 2:
            # Owner, 2026-11-28: "ask, but then default to the first one if no answer. we want fox to be
            # proactive". The choice is written down; a timer starts the first one when the wait runs out.
            ids = [str(c.get('module_id')) for c in outcome['plan'].get('module_choices') or []
                   if isinstance(c, dict) and str(c.get('module_id')) in labels]
            wait = _choice_wait(service)
            pending = _set_pending(service, text, [{'module_id': i, 'label': labels[i]} for i in ids[:4]], wait)
            _default_later(service, pending['id'], wait)
            return None, (' More than one module fits: ' + ' or '.join(named[:4]) + '. Say which to run. If you do not, I start '
                          + named[0] + f' in {wait} seconds.')
        return None, ''
    try:
        run = start(service, text, module, attachments) if attachments else start(service, text, module)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError) as error:
        return None, ' It picked ' + module['label'] + ' but that could not be started: ' + str(error)[:200] + '.'
    if run['job_id']:
        _watch(service, run['request_id'])  # a failure point hands the run to Pathfinder
    return {'module': module, **run}, ' ' + _reply('chosen', module, run)


# What happens when no saved module does the request. "path": Pathfinder plans a few small steps, a fresh
# worker runs each, a second look checks the result, and a path that works is saved as a module. "plan": the
# older behaviour, the Request Processor writes a plan and nothing is started.
NO_MODULE_DEFAULT = 'path'


def _orchestrate_in_background(service, text, attachments, row):
    import threading

    def work():
        began = time.monotonic()
        try:
            # One small question first: which saved module does this ask for? Only when the answer is
            # "none", or the pick could not be made, does the larger Request Processor write a plan.
            outcome = pick_module(service, text)
            said_none = outcome['state'] == 'cleared' and not outcome['plan']['module_choices']
            if said_none and str(service.config.get('front_door_no_module') or NO_MODULE_DEFAULT) == 'path':
                # Owner, 2026-11-28: "if theres no module ... it needs to launch pathfinder and use that."
                from .path_maker import make_path, path_words
                made = make_path(service, text)
                _log(service, {**row, 'orchestrated': True, 'path_made': True, 'state': made['state'],
                               'run_id': made['run_id'], 'why': made['why'], 'summary': path_words(made),
                               'plan': {'goal': text[:240], 'kind': made['kind'], 'steps': made['steps'], 'models': made['models']},
                               'second_look': {'done': made['done'], 'added': made['added']},
                               **({'module_made': made['module_made']} if made['module_made'] else {}),
                               'seconds': round(time.monotonic() - began, 1)})
                return
            if outcome['state'] != 'cleared' or said_none:
                outcome = orchestrate(service, text, attachments)
        except Exception as error:  # noqa: BLE001  a background run must never take the service down
            outcome, said_none = {'state': 'HELD', 'why': type(error).__name__, 'run_id': None, 'plan': None}, False
        try:
            # "No module does this" from the pick room stands: the plan is shown, nothing is started from
            # it. Found 2026-11-28: after such a "none" the planner named the review module for a question
            # about paint colours, and it was started.
            started, said = (None, ' No saved module does that job, so nothing was started.') if said_none                 else _start_chosen(service, text, outcome, attachments)
        except Exception as error:  # noqa: BLE001
            started, said = None, ' Starting the chosen module failed: ' + type(error).__name__ + '.'
        _log(service, {**row, 'orchestrated': True, 'state': outcome['state'], 'run_id': outcome['run_id'],
                       'why': outcome['why'], 'summary': (_plan_words(outcome) + said).strip(), 'plan': outcome['plan'],
                       **({'started': started} if started else {}),
                       'seconds': round(time.monotonic() - began, 1)})
    threading.Thread(target=work, name='owl-front-door-orchestrate', daemon=True).start()


def _front_door_unlabelled(service, text, attachments=None, *, launch_pathfinder=True):
    """Check, then start. A module that fits starts its own run; when none fits, Pathfinder starts on the
    Request Processor & Orchestrator module. None only when this install has neither."""
    if (getattr(service, 'config', None) or {}).get('front_door_pick_only') in (True, 'picker'):
        # measuring only: what the older picker and the module picker pick for this message; nothing is started
        from .module_picker import pick_only
        return pick_only(service, text, ('older', 'picker') if service.config['front_door_pick_only'] is True else ('picker',))
    if getattr(getattr(service, '_fox_turn', None), 'conversation_id', None):
        # a message from a conversation: the chat loop answers at once and reports back into the conversation
        from .fox_chat import front_door as in_conversation
        return in_conversation(service, text, attachments, launch_pathfinder=launch_pathfinder)
    began = time.monotonic()
    row = {'at': _dt.datetime.now(_dt.timezone.utc).isoformat(timespec='seconds'), 'text': text[:2000]}
    try:
        found = check(service, text)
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
            _orchestrate_in_background(service, text, attachments, row)
            return {'reply': 'No saved module is named in that, so Pathfinder has it. It is checking what each module '
                             'is for: if one fits I start it; if none does, it makes a path of a few small steps for '
                             'this and the result shows up here. Ask "what is running?" in a moment.',
                    'source': 'owl-front-door', 'front_door': {'fit': 'none', 'state': 'PATHFINDER_STARTED', 'ms': row['ms']}}
        run = start(service, text, found['module'], attachments) if attachments else start(service, text, found['module'])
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


# ---------------------------------------------------------------------------------------------------------
# Several modules fit: ask, then be proactive.

def _choice_wait(service):
    try:
        return max(0, min(3600, int(service.config.get('front_door_choice_wait_sec', 60))))
    except (TypeError, ValueError):
        return 60


def _pending_file(service):
    return service.root / 'owl-front-door' / 'pending-choice.json'


def _set_pending(service, text, choices, wait):
    import uuid
    pending = {'id': uuid.uuid4().hex[:12], 'text': text[:2000], 'choices': choices, 'answered': False,
               'asked_at': time.time(), 'default_at': time.time() + wait}
    path = _pending_file(service)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pending, ensure_ascii=False), encoding='utf-8')
    return pending


def pending_choice(service):
    """The open "which module?" question, or None once it was answered, started by default or is a day old."""
    try:
        pending = json.loads(_pending_file(service).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if pending.get('answered') or time.time() - float(pending.get('asked_at') or 0) > 86400:
        return None
    return pending


def _close_pending(service, pending, how):
    try:
        _pending_file(service).write_text(json.dumps({**pending, 'answered': True, 'closed': how}, ensure_ascii=False), encoding='utf-8')
    except OSError:
        pass


def _start_choice(service, pending, choice, how):
    module = {'module_id': choice['module_id'], 'label': choice['label'], 'rooms': 0, 'score': 0}
    _close_pending(service, pending, how)
    try:
        run = start(service, pending['text'], module)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError) as error:
        said = f"{choice['label']} could not be started: {str(error)[:200]}"
        _log(service, {'at': _dt.datetime.now(_dt.timezone.utc).isoformat(timespec='seconds'), 'text': pending['text'],
                       'orchestrated': True, 'state': 'HELD', 'run_id': None, 'why': how, 'summary': said})
        return {'reply': said, 'source': 'owl-front-door', 'front_door': {'fit': 'chosen', 'state': 'HELD'}}
    if run['job_id']:
        _watch(service, run['request_id'])
    lead = 'No answer, so I went ahead. ' if how == 'default' else ''
    said = lead + _reply('exact', module, run)
    _log(service, {'at': _dt.datetime.now(_dt.timezone.utc).isoformat(timespec='seconds'), 'text': pending['text'],
                   'orchestrated': True, 'state': run['state'], 'run_id': run.get('job_id'), 'why': how,
                   'summary': said, 'started': {'module': module, **run}})
    return {'reply': said, 'source': 'owl-front-door', 'front_door': {'fit': 'chosen', **module, **run, 'chosen_by': how}}


_ORDINALS = (('first', 0), ('1st', 0), ('one', 0), ('1', 0), ('second', 1), ('2nd', 1), ('two', 1), ('2', 1),
             ('third', 2), ('3rd', 2), ('3', 2))
_NEITHER = ('neither', 'none', 'no', 'nope', 'cancel', 'stop', 'nothing', "don't", 'dont')


def answer_choice(service, text):
    """The owner's reply to "which module?": the one he names is started with the original request. A short
    "the first" or "2" works; "neither" starts nothing. Anything that is not an answer is left alone."""
    pending = pending_choice(service)
    if pending is None:
        return None
    words = _tokens(text)
    low = ' '.join(str(text).lower().split())
    if len(words) > 12:
        return None  # a new request, not an answer
    scores = [len(words & _name_words(c['module_id'], c['label'])) for c in pending['choices']]
    best = max(scores) if scores else 0
    if best and scores.count(best) == 1:
        return _start_choice(service, pending, pending['choices'][scores.index(best)], 'owner')
    plain = low.strip(' .!')
    for word, index in _ORDINALS:
        if (plain == word or plain.endswith(' ' + word) or plain.startswith(word + ' ') or f' {word} ' in f' {plain} ') and index < len(pending['choices']):
            return _start_choice(service, pending, pending['choices'][index], 'owner')
    if plain in _NEITHER or plain.split(' ')[0] in _NEITHER:
        _close_pending(service, pending, 'declined')
        return {'reply': 'Okay, nothing started.', 'source': 'owl-front-door', 'front_door': {'fit': 'declined'}}
    return None


def default_now(service, pending_id):
    """The wait ran out with no answer: start the first module named (owner: "we want fox to be proactive")."""
    pending = pending_choice(service)
    if pending is None or pending.get('id') != pending_id or not pending.get('choices'):
        return None
    return _start_choice(service, pending, pending['choices'][0], 'default')


def _default_later(service, pending_id, wait):
    import threading
    timer = threading.Timer(wait, lambda: default_now(service, pending_id))
    timer.daemon = True
    timer.name = 'owl-front-door-default'
    timer.start()
    return timer


# ---------------------------------------------------------------------------------------------------------
# The pick room. Owner, 2026-11-28: a module "needs to be able to match the way a model picks skills". One
# question with a small answer, a layered lock, and labelled lines to point at instead of names to retype.
# Found the same evening: the Request Processor's eight-part plan was rejected every time for one wording of
# a request ("Duplicate JSON object keys are prohibited"); the front door needs only the pick.
# Tried and put back the same evening: a softer page ("go by what a module is for") picked a wrong module
# for a request no module fits, where this stricter page says "none". A wrong start is worse than no start.

PICK_MISSION = ('in/modules.json lists modules: "id", "name", its "steps" and what it "does". '
                'in/request.json holds one request. Which of the modules do the job this request asks for? Pick a '
                'module only when its own job is what is asked for. Most requests fit one module or none. Write '
                'out/pick.json as one JSON object: {"answer":"modules","picks":["<id>"]} with ids copied from the '
                'list, the best fit first, or {"answer":"none","picks":[]} when no module does that job.')


def _pick_catalogue(service):
    """The saved modules a request may be given to, each under a short label the room points at."""
    rows = [row for row in _catalogue(service)['modules'] if row.get('kind') == 'saved module'][:12]
    labelled, by_label = [], {}
    for number, row in enumerate(rows, start=1):
        label = f'M{number}'
        by_label[label] = {'module_id': row['module_id'], 'name': row['name']}
        # Need to know: the question is which job fits, not whether the run can start. Handed each module's
        # required files, the room answered "none" to every request that did not come with them.
        labelled.append({'id': label, 'name': row['name'], 'steps': row.get('steps', []), 'does': row.get('does', '')})
    return labelled, by_label


def picked_modules(pick, by_label):
    """The modules the pick room pointed at, in its order, each once. A label that is not on the list is not
    a module: it is left out, whatever the room wrote."""
    if not isinstance(pick, dict) or pick.get('answer') != 'modules':
        return []
    found = []
    for label in pick.get('picks') or []:
        module = by_label.get(label) if isinstance(label, str) else None
        if module is not None and module not in found:
            found.append(module)
    return found


def pick_module(service, text):
    """Which saved modules does this request ask for? Two ways, chosen by the setting "front_door_pick":
    "per_module" (one yes/no room for each module, counted by a script) or "one_room" (one room that reads
    the whole list). Returns the same shape as orchestrate(): state, why, run_id and a plan whose
    module_choices are the picked saved modules (possibly none)."""
    if str(service.config.get('front_door_pick') or PICK_DEFAULT) == 'one_room':
        return _pick_one_room(service, text)
    return _pick_per_module(service, text)


def _pick_one_room(service, text):
    from .gate_packs import build
    labelled, by_label = _pick_catalogue(service)
    empty = {'goal': text[:240], 'module_choices': [], 'unresolved': []}
    if not labelled:
        return {'state': 'cleared', 'why': 'no saved modules', 'run_id': None, 'plan': empty}
    alias = service.config.get('front_door_model') or service.config.get('designer_model') or service.config.get('default_model')
    gate = build('layered_answer', 'out/pick.json', layers={
        'modules': [{'kind': 'json_values_in_input', 'expected': {'input': 'in/modules.json', 'key': 'picks'}}],
        'none': [{'kind': 'json_subset', 'expected': {'picks': []}}]})
    board = {'dungeon_id': 'front_door_pick', 'label': 'Front door: pick a module', 'rooms': [{
        'id': 'pick', 'label': 'Pick a module', 'skill': 'dungeonos/front-door-pick', 'mission': PICK_MISSION,
        'inputs': ['in/request.json', 'in/modules.json'], 'outputs': ['out/pick.json'],
        'checks': gate['checks'], 'constraints': gate['constraints'],
        'model': alias, 'model_tier': 'system_1_local', 'sandbox': 'ro', 'depends_on': []}]}
    starter = {'in/request.json': json.dumps({'request': text[:1400]}, ensure_ascii=False),
               'in/modules.json': json.dumps({'modules': labelled}, ensure_ascii=False)}
    try:
        result = service.pathfinder.run_from_board({
            'board_id': 'active', 'board': board, 'goal': 'Pick the module for one request.', 'starter_files': starter,
            'max_steps': 6, 'script': [{'action': 'ENTER_ROOM', 'room_id': 'pick'}, {'action': 'FINISH_DUNGEON'}]})
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        return {'state': 'HELD', 'why': str(error)[:300], 'run_id': None, 'plan': None}
    pick = None
    try:
        from pathlib import Path as _Path
        found = _Path(str(result.get('checkpoint_dir'))) / 'out/pick.json'
        pick = json.loads(found.read_text(encoding='utf-8')) if found.is_file() else None
    except (OSError, ValueError, TypeError):
        pick = None
    if str(result.get('status')) != 'cleared' or pick is None:
        return {'state': str(result.get('status')), 'why': '', 'run_id': result.get('run_id'), 'plan': None}
    return {'state': 'cleared', 'why': '', 'run_id': result.get('run_id'), 'picked_by': 'pick room',
            'plan': {**empty, 'module_choices': picked_modules(pick, by_label)}}


# ---------------------------------------------------------------------------------------------------------
# One yes/no room per module. Found 2026-11-28: the one room that reads the whole list answered "none" to a
# review request on one console and picked the review module on another; the only difference was the order
# of the list. The owner's rule is one question per room and a yes/no per item: each room here sees one
# module and the request, nothing else, so the order of the list cannot matter. A script counts the answers.

# Measured 2026-11-28 on three modules: the one room that reads the list, 10 of 11 with the list one way and
# 6 of 11 with it reversed; one room per module, 20 of 22 over two passes (the same answers both times) and
# 10 of 12 on requests written afterwards. Its misses are a second module saying yes, never the right one
# saying no. It costs one model call per saved module.
PICK_DEFAULT = 'per_module'


def _fit_mission(label):
    return (f'in/module-{label}.json describes one module: its "name", its "steps" and what it "does". '
            'in/request.json holds one request. Is the main thing the request asks for the job this module does? '
            'A request to make something is not a request to check it, and a request to check something is not '
            'a request to make it or to look something up. '
            f'Write out/fit-{label}.json as one JSON object: {{"fit":"yes"}} when it is this module\'s job, '
            '{"fit":"no"} when the request asks for a different job.')


def fitting_modules(answers, rows):
    """The modules whose room said yes. A module that can start from the request alone (it needs no file, or
    one text file the request itself can be) comes before one that needs files the owner must attach."""
    def can_start(row):
        needs = row.get('needs') or []
        return not needs or (len(needs) == 1 and str(needs[0]).lower().endswith(_TEXT_INPUT))
    yes = [row for row in rows if isinstance(answers.get(row['id']), dict) and answers[row['id']].get('fit') == 'yes']
    return [{'module_id': row['module_id'], 'name': row['name']} for row in sorted(yes, key=lambda row: not can_start(row))]


SHORTLIST = 8
_PLAIN_WORDS = frozenset(
    'about after again also been before being both could does doing done each from have having here into just like made make makes '
    'making more most much need needs only other over please same should some such than that their them then there these they this '
    'those through under very want wants what when where which while will with within without would your yours one two three four five '
    'request requests room rooms script scripts check checks checked level module'.split())


def _telling_words(text):
    """The words of a text that say what it is about: lower case, four letters or more, a plural's s dropped."""
    import re as _re
    words = set()
    for word in _re.findall(r'[a-z][a-z-]{3,}', str(text).lower()):
        if word in _PLAIN_WORDS:
            continue
        for ending in ('ing', 'ed', 'es', 's', 'e'):  # "changed" and "change", "reconciles" and "reconcile" are one word here
            if word.endswith(ending) and len(word) - len(ending) >= 4:
                word = word[:-len(ending)]
                break
        words.add(word)
    return words


def shortlist(text, rows, keep=SHORTLIST):
    """Who is worth asking about: the modules that share a telling word with the request, best first."""
    if len(rows) <= keep:
        return list(rows)  # few enough to ask about every one, as before
    asked = _telling_words(text)
    scored = []
    for order, row in enumerate(rows):
        about = _telling_words(' '.join([str(row.get('name') or ''), str(row.get('does') or '')] + [str(step) for step in row.get('steps') or []]))
        named = _telling_words(str(row.get('name') or ''))
        shared = asked & about
        if shared:
            # a word of the module's own name counts double: "website" in "Website Builder"
            scored.append((-(len(shared) + len(asked & named)), order, row))
    return [row for _score, _order, row in sorted(scored, key=lambda item: item[:2])[:keep]]


_ASKS_FOR_INFORMATION = ('what ', 'why ', 'how ', 'when ', 'where ', 'who ', 'which ', "what's ", "how's ", 'is ', 'are ', 'does ', 'do ')


def likely_module(service, text):
    """Does this message plainly match a saved module? A script's guess, used only to decide whether the picker
    is asked at all: two telling words shared with one module, or one word of a module's name."""
    low = ' '.join(str(text).lower().split())
    if low.startswith(_ASKS_FOR_INFORMATION):
        return False
    asked = _telling_words(text)
    if not asked:
        return False
    for row in _catalogue(service)['modules']:
        if row.get('kind') != 'saved module':
            continue
        named = _telling_words(str(row.get('name') or '').split('(')[0])
        about = named | _telling_words(' '.join([str(row.get('does') or '')] + [str(step) for step in row.get('steps') or []]))
        if asked & named or len(asked & about) >= 2:
            return True
    return False


def _pick_per_module(service, text):
    from pathlib import Path as _Path
    rows = []
    for number, row in enumerate(shortlist(text, [r for r in _catalogue(service)['modules'] if r.get('kind') == 'saved module']), start=1):
        rows.append({'id': f'M{number}', 'module_id': row['module_id'], 'name': row['name'], 'steps': row.get('steps', []),
                     'does': row.get('does', ''), 'needs': row.get('needs', [])})
    empty = {'goal': text[:240], 'module_choices': [], 'unresolved': []}
    if not rows:
        return {'state': 'cleared', 'why': 'no saved modules', 'run_id': None, 'plan': empty}
    alias = service.config.get('front_door_model') or service.config.get('designer_model') or service.config.get('default_model')
    rooms, starter = [], {'in/request.json': json.dumps({'request': text[:1400]}, ensure_ascii=False)}
    for row in rows:
        label = row['id']
        # need to know: one module, and not the files it needs (the question is the job, not whether it can start)
        starter[f'in/module-{label}.json'] = json.dumps({'name': row['name'], 'steps': row['steps'], 'does': row['does']}, ensure_ascii=False)
        rooms.append({'id': f'fit-{label}', 'label': f'Does {label} fit', 'skill': 'dungeonos/front-door-fit',
                      'mission': _fit_mission(label), 'inputs': ['in/request.json', f'in/module-{label}.json'],
                      'outputs': [f'out/fit-{label}.json'],
                      'checks': [{'path': f'out/fit-{label}.json', 'kind': 'json_one_of', 'expected': {'key': 'fit', 'allowed': ['yes', 'no']}}],
                      'model': alias, 'model_tier': 'system_1_local', 'sandbox': 'ro', 'depends_on': []})
    board = {'dungeon_id': 'front_door_fit', 'label': 'Front door: does each module fit', 'rooms': rooms}
    script = [{'action': 'ENTER_ROOM', 'room_id': room['id']} for room in rooms] + [{'action': 'FINISH_DUNGEON'}]
    try:
        payload = {'board_id': 'active', 'board': board, 'goal': 'Say for each module whether one request is its job.',
                   'starter_files': starter, 'max_steps': 2 * len(rooms) + 6, 'script': script}
        # the fit rooms read nothing of one another: with fit_rooms_side_by_side they are asked as many at once as
        # the model server answers, instead of one after another (measured 2026-11-29: about 15 s for eight)
        side = service.config.get('fit_rooms_side_by_side') is True and hasattr(service.pathfinder, 'run_side_by_side')
        result = service.pathfinder.run_side_by_side(payload) if side else service.pathfinder.run_from_board(payload)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        return {'state': 'HELD', 'why': str(error)[:300], 'run_id': None, 'plan': None}
    if str(result.get('status')) != 'cleared':
        return {'state': str(result.get('status')), 'why': '', 'run_id': result.get('run_id'), 'plan': None}
    answers = {}
    for row in rows:
        try:
            answers[row['id']] = json.loads((_Path(str(result.get('checkpoint_dir'))) / f"out/fit-{row['id']}.json").read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            answers[row['id']] = None
    return {'state': 'cleared', 'why': '', 'run_id': result.get('run_id'), 'picked_by': 'one room per module',
            'plan': {**empty, 'module_choices': fitting_modules(answers, rows)}}


def front_door(service, text, attachments=None, *, launch_pathfinder=True):
    """The door, with the Pathfinder label on its own immediate reply when a label is set (pathfinder_switch)."""
    from .pathfinder_switch import label_reply
    return label_reply(service, _front_door_unlabelled(service, text, attachments, launch_pathfinder=launch_pathfinder))
