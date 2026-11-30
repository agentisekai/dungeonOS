"""Agent bridge: player 2 for a refused room. The agent in the session answers it, or a signed-in agent program.

Owner: "after two tries the gate triggers a bigger model to fix the problem as a stopgap till the room can be
fixed" (22 Nov); "after one try we introduce essential andon cords ... And then if it doesn't do those break
glass bigger model" (24 Nov); "routable to any agent i or it chooses"; "player 2 is claude or codex btw they just
clear that room with brute force and then pick the next path"; "the plugin just forces claude to use the
sandboxed rooms to solve problems and let a local ai try first" (29 Nov).

It listens on this machine only and speaks just enough of the Ollama interface for the engine to use it as a
model route (GET /api/tags, /api/version, POST /api/show, /api/chat). The engine steps a refused room up to this
route with `room_escalation`; nothing in the engine knows who answers.

    python3 agent_model_bridge.py <engine config.json> <who> [port, default 18470]

<who> says who player 2 is:
    session                 the agent the person is working with in Claude Code or Codex. The room WAITS here; the agent
                            reads it (GET /handed, GET /handed/<id>) and answers it (POST /answer); the answer goes
                            back to the engine as the room's answer, the room's own gate judges it like any other,
                            and the run goes on from that room. Through the plugin these are the tools
                            room_handed, room_handed_get and room_answer.
    <entry>                 one entry of the config's `pathfinder_planners` (claude-code, codex, any command): the
                            room is handed to that program straight away. For an engine nobody is sitting at.
    session+<entry>         the session's agent when one is listening (it asked /handed within the last
                            `listening_within_seconds`), otherwise, or when it has not answered within
                            `session_wait_seconds`, the program.
Settings (optional, in the engine config under "player2_bridge"): session_wait_seconds (default 600),
listening_within_seconds (default 180).

No key, token or password is read or passed: a program's own sign-in is its own.
GET /asked lists how many rooms it answered, who answered each and how long each took.

SAID ONCE: the engine sees this route as a local one, so what a stepped-up room is shown (its page, its input
files, the failed check) goes to whoever player 2 is. Whether to put a privacy filter in front is a setting for
the owner; none is built here."""
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONFIG, WHO = Path(sys.argv[1]), sys.argv[2]
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 18470
SESSION = WHO == 'session' or WHO.startswith('session+')
ENTRY = None if WHO == 'session' else WHO.split('+', 1)[-1]
ASKED, LOCK = [], threading.Lock()
SLOTS = threading.BoundedSemaphore(4)
WAITING = {}          # question id -> {'asked': {...}, 'event': Event, 'answer': text or None, 'began': t}
LISTENED = [0.0]      # when a session's agent last asked what is handed to it


def settings():
    try:
        return dict(json.loads(CONFIG.read_text()).get('player2_bridge') or {})
    except (OSError, ValueError):
        return {}


def route(entry=None):
    return json.loads(CONFIG.read_text())['pathfinder_planners'][entry or ENTRY]


def who_for(asked_model):
    """Who answers this question, by the model name the engine asked for. An entry of pathfinder_planners: that
    program, at once (the scout). "session": the session's agent only. Anything else: this bridge's default."""
    name = str(asked_model or '')
    try:
        entries = json.loads(CONFIG.read_text()).get('pathfinder_planners') or {}
    except (OSError, ValueError):
        entries = {}
    if name in entries:
        return False, name
    if name == 'session':
        return True, None
    return SESSION, ENTRY


def run_command(prompt, entry=None):
    r = route(entry)
    argv = [str(part) for part in r['argv']]
    by_arg = r.get('prompt', 'stdin') == 'arg'
    if by_arg:
        argv = [part.replace('{prompt}', prompt) for part in argv]
    cwd = Path(str(r.get('cwd') or '.'))
    env = {**os.environ, **{str(k): str(v) for k, v in (r.get('env') or {}).items()}}
    if argv[0].lower().endswith('.exe') and 'WSL_INTEROP' not in env and Path('/run/WSL').is_dir():
        sockets = sorted(Path('/run/WSL').glob('*_interop'), key=lambda p: p.stat().st_mtime, reverse=True)
        if sockets:
            env['WSL_INTEROP'] = str(sockets[0])
    how = str(r.get('answer') or 'stdout')
    answer_file = None
    if how.startswith('file:'):
        # one file per call, so two questions at once do not read each other's answer
        name = f'bridge-{threading.get_ident()}-{time.monotonic_ns()}.txt'
        argv = [part.replace(how[5:], name) for part in argv]
        answer_file = cwd / name
    done = subprocess.run(argv, input=None if by_arg else prompt.encode('utf-8'), stdin=subprocess.DEVNULL if by_arg else None,
                          capture_output=True, cwd=str(cwd), env=env, timeout=int(r.get('timeout_seconds') or 180))
    out = done.stdout.decode('utf-8', errors='replace')
    if answer_file is not None:
        text = answer_file.read_text(encoding='utf-8', errors='replace') if answer_file.is_file() else ''
        try:
            answer_file.unlink()
        except OSError:
            pass
        return text
    if how.startswith('json:'):
        try:
            return str(json.loads(out).get(how[5:]) or '')
        except (ValueError, AttributeError):
            return out
    return out


def outer_json(text):
    start, end = text.find('{'), text.rfind('}')
    return text[start:end + 1] if 0 <= start < end else text


def room_parts(asked):
    """A handed room as the agent reads it: the page, the files it was handed, the files to write, the failed
    check. Cut out of the one message the engine sends every player (model_message.render_room_message)."""
    messages = [m for m in asked.get('messages') or [] if isinstance(m, dict)]
    text = '\n\n'.join(str(m.get('content') or '') for m in messages if m.get('role') != 'system')
    role = '\n\n'.join(str(m.get('content') or '') for m in messages if m.get('role') == 'system')
    page, _a, rest = text.partition('\nREAD-ONLY INPUTS:\n')
    inputs_text, _b, rest2 = rest.partition('\nOUTPUT FILES: ')
    outputs_text, _c, feedback = rest2.partition('\nRETRY FEEDBACK (fix this gate error): ')
    try:
        inputs = json.loads(inputs_text)
    except ValueError:
        inputs = {'(as sent)': inputs_text}
    try:
        outputs = json.loads(outputs_text.strip())
    except ValueError:
        outputs = re.findall(r'"([^"]+)"', outputs_text)
    return {'page': page.strip(), 'role': role.strip()[:2000], 'files_handed': inputs, 'files_to_write': outputs,
            'failed_check': feedback.strip() or None,
            'answer_shape': asked.get('format') if isinstance(asked.get('format'), dict) else None}


def wait_for_session(asked):
    """Hold the room until the session's agent answers it. Returns its answer text, or None when nobody did."""
    conf = settings()
    wait = int(conf.get('session_wait_seconds') or 600)
    if ENTRY and time.time() - LISTENED[0] > int(conf.get('listening_within_seconds') or 180):
        return None                                 # nobody is in a session: the program takes the room at once
    qid = 'room_' + uuid.uuid4().hex[:10]
    item = {'asked': asked, 'event': threading.Event(), 'answer': None, 'began': time.time()}
    with LOCK:
        WAITING[qid] = item
    item['event'].wait(wait)
    with LOCK:
        WAITING.pop(qid, None)
    return item['answer']


class Handler(BaseHTTPRequestHandler):
    def _send(self, value, status=200):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/api/tags':
            try:
                entries = list(json.loads(CONFIG.read_text()).get('pathfinder_planners') or {})
            except (OSError, ValueError):
                entries = []
            names = list(dict.fromkeys([WHO, ENTRY or 'session', 'session', 'player2'] + entries))
            self._send({'models': [{'name': n, 'model': n, 'digest': 'agent-bridge:' + n, 'details': {}} for n in names]})
        elif self.path == '/api/version':
            self._send({'version': 'agent-bridge-2'})
        elif self.path == '/asked':
            with LOCK:
                self._send({'player2': WHO, 'asked': len(ASKED), 'answers': ASKED[-50:], 'seconds': [a['seconds'] for a in ASKED[-50:]],
                            'waiting_now': len(WAITING)})
        elif self.path.split('?')[0] == '/handed':
            LISTENED[0] = time.time()
            with LOCK:
                rows = [{'question_id': qid, 'waiting_seconds': round(time.time() - item['began'], 1),
                         'files_to_write': room_parts(item['asked'])['files_to_write'],
                         'failed_check': room_parts(item['asked'])['failed_check']} for qid, item in WAITING.items()]
            self._send({'player2': WHO, 'session_answers': SESSION, 'handed': rows})
        elif self.path.startswith('/handed/'):
            LISTENED[0] = time.time()
            with LOCK:
                item = WAITING.get(self.path.rsplit('/', 1)[-1])
            if item is None:
                self._send({'error': 'no such room is waiting (it was answered, or its wait ran out)'}, 404)
            else:
                self._send({'question_id': self.path.rsplit('/', 1)[-1], 'waiting_seconds': round(time.time() - item['began'], 1),
                            **room_parts(item['asked']),
                            'how_to_answer': 'POST /answer {"question_id": ..., "files": {"<each file to write>": <its complete content>}}; '
                                             'a .json file may be given as an object. Answer this one room only; its own gate judges it.'})
        else:
            self._send({})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        try:
            asked = json.loads(raw)
        except ValueError:
            asked = {}
        if self.path == '/api/show':
            self._send({'details': {'family': 'agent-bridge'}, 'model_info': {}, 'modelfile': '', 'parameters': '', 'template': ''})
            return
        if self.path == '/answer':
            LISTENED[0] = time.time()
            files = asked.get('files')
            with LOCK:
                item = WAITING.get(str(asked.get('question_id')))
            if item is None:
                self._send({'accepted': False, 'error': 'no such room is waiting (it was answered, or its wait ran out)'}, 404)
            elif not isinstance(files, dict) or not files:
                self._send({'accepted': False, 'error': 'files must be an object: each file to write mapped to its complete content'}, 400)
            else:
                want = room_parts(item['asked'])['files_to_write']
                missing = [path for path in want if path not in files] if isinstance(want, list) else []
                if missing:
                    self._send({'accepted': False, 'error': 'these files to write are missing from the answer: ' + ', '.join(missing)}, 400)
                    return
                item['answer'] = json.dumps({'files': files}, ensure_ascii=False)
                item['event'].set()
                self._send({'accepted': True, 'note': "handed to the room's own gate; read the run to see its verdict"})
            return
        if self.path != '/api/chat':
            self._send({})
            return
        began, by, text = time.monotonic(), None, None
        session, entry = who_for(asked.get('model'))
        if session:
            text = wait_for_session(asked)
            by = 'the session' if text is not None else None
        if text is None and entry:
            parts = [str(m.get('content') or '') for m in asked.get('messages') or [] if isinstance(m, dict)]
            prompt = '\n\n'.join(parts)
            if isinstance(asked.get('format'), dict):
                prompt += ('\n\nAnswer with exactly one JSON object and nothing else. It must match this JSON Schema:\n'
                           + json.dumps(asked['format'], sort_keys=True))
            try:
                with SLOTS:
                    text = outer_json(run_command(prompt, entry))
                by = entry
            except Exception as error:  # noqa: BLE001  the engine treats a failed call as a failed try
                self._send({'error': f'{type(error).__name__}: {error}'[:300]}, 502)
                return
        if text is None:
            self._send({'error': 'timed out: the room was handed to the session and no answer came'}, 504)
            return
        with LOCK:
            ASKED.append({'by': by, 'seconds': round(time.monotonic() - began, 1)})
        self._send({'model': WHO, 'message': {'role': 'assistant', 'content': text}, 'done': True, 'prompt_eval_count': 0, 'eval_count': 0})

    def log_message(self, *_args):
        pass


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
