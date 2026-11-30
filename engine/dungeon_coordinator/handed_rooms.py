"""A refused room handed to the agent in the session (player 2), read and answered through the plugin.

Owner, 2026-11-29: "player 2 is claude or codex btw they just clear that room with brute force and then pick the
next path"; "the plugin just forces claude to use the sandboxed rooms to solve problems and let a local ai try
first".

The ladder for a refused room is the engine's own `room_escalation`: first try on the local model, a second ask
that carries what the check said, then the route `player2`. That route is the agent bridge
(agent_model_bridge.py), where the room waits. This file is the engine's side of it, three calls:

    listed(service)             the rooms waiting for an answer, each with the run and room it belongs to, the
                                routes already tried and the failed check
    one(service, question_id)   one waiting room in full: its page, the files it was handed, the files to write,
                                the failed check, the shape an answer must have
    answer(service, payload)    {"question_id", "files": {path: content}}: hands the answer to the bridge, which
                                gives it to the engine as that room's answer. The room's OWN GATE judges it like
                                any player's answer; the run goes on from that room. Nothing here passes a gate.

The bridge's address is the endpoint of the model route `player2` in this install's settings. No model is called
here. The agent answers the one room; it does not edit the module, the page or the gate."""
import json
import time
import urllib.error
import urllib.request
from pathlib import Path


def _endpoint(service):
    route = ((service.config.get('models') or {}).get('player2') or {})
    endpoint = str(route.get('endpoint') or '').rstrip('/')
    if not endpoint.startswith(('http://127.0.0.1:', 'http://localhost:')):
        raise ValueError('no player 2 route on this machine is set (models.player2 with a 127.0.0.1 endpoint)')
    return endpoint


def _call(service, path, body=None, timeout=20):
    request = urllib.request.Request(_endpoint(service) + path, data=None if body is None else json.dumps(body).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'}, method='GET' if body is None else 'POST')
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        try:
            return json.loads(error.read())
        except ValueError:
            return {'error': f'the bridge answered {error.code}'}
    except (urllib.error.URLError, OSError) as error:
        raise ValueError(f'the player 2 bridge is not answering at {_endpoint(service)}: {error}'[:300])


def open_attempts(root, routes, within_seconds=3600, now=None):
    """Rooms that were stepped up to a player 2 route and have no verdict yet, read from the runs' own event logs.
    Script only. `routes`: the model route names that are player 2."""
    now = now or time.time()
    found = []
    jobs = Path(root) / 'jobs'
    if not jobs.is_dir():
        return found
    for log in jobs.glob('*/events.jsonl'):
        try:
            if now - log.stat().st_mtime > within_seconds:
                continue
            events = [json.loads(line) for line in log.read_text(encoding='utf-8', errors='replace').splitlines() if line.strip()]
        except (OSError, ValueError):
            continue
        rooms = {}
        for event in events:
            room = event.get('room_id')
            if not room:
                continue
            state = rooms.setdefault(room, {'tried': [], 'checks': [], 'open': None})
            kind = event.get('event')
            if kind == 'room_attempt_started' and event.get('mode') == 'model':
                state['tried'].append(event.get('implementation'))
                state['open'] = event.get('implementation'), event.get('timestamp')
            elif kind == 'room_attempt_completed':
                if not event.get('cleared'):
                    state['checks'].append(str(event.get('detail') or '')[-600:])
                state['open'] = None
        for room, state in rooms.items():
            if state['open'] and state['open'][0] in routes:
                found.append({'job_id': log.parent.name, 'room_id': room, 'routes_tried_before': state['tried'][:-1],
                              'failed_checks': state['checks'], 'handed_seconds_ago': round(now - float(state['open'][1] or now), 1)})
    return found


def pair_runs(waiting, attempts, within_seconds=60):
    """Say which run each waiting room belongs to: the open attempt that was handed over at the same moment the
    room started waiting (within a minute), each attempt used once. A run that died leaves an open attempt behind;
    pairing oldest with oldest gave its job id to a live room, and an agent then left its own room alone as
    "an older job" (found 30 Nov in a test with Codex). A room with no attempt that close gets no run."""
    left = list(attempts)
    for row in sorted(waiting, key=lambda w: float(w.get('waiting_seconds') or 0)):
        age = float(row.get('waiting_seconds') or 0)
        near = [a for a in left if abs(float(a['handed_seconds_ago']) - age) <= within_seconds]
        if near:
            best = min(near, key=lambda a: abs(float(a['handed_seconds_ago']) - age))
            row['run'] = best
            left.remove(best)
    return waiting


def _player2_routes(service):
    endpoint = _endpoint(service)
    return {name for name, route in (service.config.get('models') or {}).items()
            if isinstance(route, dict) and str(route.get('endpoint') or '').rstrip('/') == endpoint}


def listed(service):
    got = _call(service, '/handed')
    waiting = list(got.get('handed') or [])
    attempts = open_attempts(service.root, _player2_routes(service))
    pair_runs(waiting, attempts)
    return {'player2': got.get('player2'), 'session_answers': got.get('session_answers'), 'handed': waiting,
            'what_to_do': ('Nothing is waiting.' if not waiting else
                           'For each: room_handed_get, answer that one room with room_answer, then read the run. '
                           'Its own gate judges your answer. Do not edit the module, the page or the gate.')}


def one(service, question_id):
    question_id = str(question_id)
    got = _call(service, '/handed/' + question_id)
    if got.get('error'):
        raise KeyError(got['error'])
    for row in listed(service)['handed']:
        if row.get('question_id') == question_id and row.get('run'):
            got['run'] = row['run']
    return got


def answer(service, payload):
    if isinstance(payload, dict) and isinstance(payload.get('files'), str):
        # a client that was given no shape for `files` sends the object as JSON text; that is still an answer
        try:
            payload = {**payload, 'files': json.loads(payload['files'])}
        except ValueError:
            pass
    if not isinstance(payload, dict) or not payload.get('question_id') or not isinstance(payload.get('files'), dict):
        raise ValueError('give question_id and files: {"<each file to write>": <its complete content>}')
    got = _call(service, '/answer', {'question_id': str(payload['question_id']), 'files': payload['files']})
    if not got.get('accepted'):
        raise ValueError(str(got.get('error') or 'the bridge did not take the answer')[:300])
    return got
