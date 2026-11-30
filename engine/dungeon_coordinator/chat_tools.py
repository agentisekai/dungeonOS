"""DungeonOS for a chat: a short list of tools, each with a small answer.

    python -m dungeon_coordinator.chat_tools --url http://127.0.0.1:<engine port> [--tools a,b,c | --tools all]

Speaks MCP over stdio, for a chat app on the same machine as the engine (the Claude desktop app). The same tool
list is what the https connector (chat_connector.py) serves to chat on the web and phone and to ChatGPT.

Why not the full server (mcp2_server.py, about 100 tools): a chat cannot run scripts on the machine, so the tools
that build, convert and repair modules lead nowhere there; and a chat pays for every tool description in every
conversation. Building and converting modules stays with Claude Code and Codex. What a chat can do well: see what
is installed, hand a request to Pathfinder, run a named module with pasted material, read what came out.

Everything goes through the engine's own addresses on this machine (the engine must have "chat_door": true), so
the engine's admission and gates stay the authority. This program holds no model, no key and no machine name.
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from urllib.parse import quote

from .mcp2_server import DungeonOSMCP, _BODY_LIMIT, _tool_call
from .mcp_server import MCPHold, _validate

SERVER_NAME = 'dungeon-os-chat'
SERVER_VERSION = '1.0.0'
PROTOCOLS = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
_REPLY_VIEW = 60_000  # characters of one tool answer; a chat reads all of it every time

INSTRUCTIONS = (
    'DungeonOS runs a job as many small gated rooms on the owner\'s own machine. Pathfinder is the way in: give any '
    'request, with its material under it after a blank line, to pathfinder_path. It answers at once with a path_id; '
    'Pathfinder finds the installed modules and rooms the request needs, runs them, and says so when nothing fits or '
    'something is missing. Read it with pathfinder_path_get until it has ended (a path takes from seconds to several '
    'minutes: tell the person it is running, do not call in a tight loop). Only when the person names a module, use '
    'module_list, run_start and run_read on that module. A Test run means the module has not passed its tests yet: say '
    'so with the result. Report what the gates decided as it is; never present a stopped run as done, and keep '
    'Pathfinder\'s own marks (untested, drafted) when you report. Building or changing modules is not possible from '
    'chat: that is done in Claude Code or Codex.')


def _obj(properties=None, required=()):
    return {'type': 'object', 'properties': properties or {}, 'required': list(required), 'additionalProperties': False}


def _text(limit, least=1):
    return {'type': 'string', 'minLength': least, 'maxLength': limit}


_MATERIAL = {'description': 'The pasted material. Text when the module needs one file; an object of file name to text when it needs several.',
             'anyOf': [_text(1_000_000, 0), {'type': 'object', 'additionalProperties': {'type': 'string', 'maxLength': 1_000_000}}]}

# name: (title, description, schema, reads only). The order is the order a chat is shown them: Pathfinder first.
TOOLS = {
    'pathfinder_path': ('Pathfinder: do a request', 'START HERE for any request. Give Pathfinder the request (the message, with any material under it after a blank line) and it '
                        'finds the installed modules and rooms that do it, runs them, and reports; when nothing installed fits or something is missing it says so. '
                        'Answers at once with a path_id: read it with pathfinder_path_get. plan_only true: stop after the finish line and the plan, run nothing.',
                        _obj({'request': _text(60_000), 'plan_only': {'type': 'boolean'}}, ('request',)), False),
    'pathfinder_path_get': ('Pathfinder: read a path', 'Read a path started with pathfinder_path: its log so far and, when it has ended, its result (the piece it made, the finish line, the plan, '
                            'what stopped it, what is untested). Ask again after a pause until it has ended.',
                            _obj({'path_id': _text(40)}, ('path_id',)), True),
    'pathfinder_menu': ('Pathfinder: what is installed', 'What Pathfinder picks from: every installed module with what it makes, the starter files it needs and its rooms. No model. '
                        'Use it to answer "what can DungeonOS do here".', _obj(), True),
    'module_list': ('Modules: list', 'Only when the person names a module or asks for the list: every installed module (dungeon) with its id, name, number of rooms, what it is for '
                    'and which starter files it needs. Optional query: words to narrow the list. Paths that Pathfinder kept are left out unless paths is true.',
                    _obj({'query': _text(200, 0), 'paths': {'type': 'boolean'}}), True),
    'run_start': ('Modules: run a named one', 'Second choice, for when the person names the module to run (otherwise use pathfinder_path). Starts a run on that module with the request and '
                  'the pasted material. Answers at once with a request_id (state STARTING), or NEEDS_INPUT naming the files still missing. '
                  'privacy_mode is optional (the modes dungeon_status lists); left out, the engine\'s own default applies.',
                  _obj({'module_id': _text(120), 'request': _text(4096), 'material': _MATERIAL, 'privacy_mode': _text(32)}, ('module_id', 'request')), False),
    'run_read': ('Modules: read a run', 'Read a run started with run_start: state, rooms cleared, and when it has cleared, the piece it made and the names of its result files. '
                 'When it stopped: which room stopped it and why. With file: one result file as text.',
                 _obj({'request_id': _text(40), 'file': _text(300)}, ('request_id',)), True),
    'dungeon_status': ('Engine status', 'Is the engine up, what is queued or running, and which privacy modes it offers.', _obj(), True),
    # Not served unless the owner asks for them by name (or "all"): the front assistant's own conversation.
    'fox_say': ('Say something to Fox', 'One message to Fox, the engine\'s front assistant, which picks a module, asks for what it needs and starts the run itself. '
                'Leave conversation_id out to begin a conversation; give it to continue one. Runs Fox starts post their results into the conversation: read them with fox_read.',
                _obj({'message': _text(4096), 'conversation_id': _text(200)}, ('message',)), False),
    'fox_read': ('Read the conversation with Fox', 'The last lines of a conversation with Fox, including what runs posted after they finished.',
                 _obj({'conversation_id': _text(200), 'last': {'type': 'integer', 'minimum': 1, 'maximum': 40}}, ('conversation_id',)), True),
}
# What a chat is served when the owner has not chosen, on the desktop and remotely alike: Pathfinder, then a named
# module, then status. Fox is added only by the owner (tool names in the setting or the argument, or "all").
DEFAULT_TOOLS = ('pathfinder_path', 'pathfinder_path_get', 'pathfinder_menu', 'module_list', 'run_start', 'run_read', 'dungeon_status')


def chosen(names):
    """A tool list from a setting or an argument: None or 'default', 'all', or names. Unknown names are refused."""
    if names in (None, '', 'default'):
        return list(DEFAULT_TOOLS)
    if names == 'all':
        return list(TOOLS)
    names = [n.strip() for n in names.split(',')] if isinstance(names, str) else list(names)
    unknown = [n for n in names if n not in TOOLS]
    if unknown or not names:
        raise MCPHold('Unknown chat tool: ' + ', '.join(map(str, unknown))[:200] + '. Known: ' + ', '.join(TOOLS))
    return names


def _cut(value):
    """A chat reads the whole answer every time: one that is too long is cut and says so."""
    raw = json.dumps(value, default=str)
    if len(raw) <= _REPLY_VIEW:
        return value
    return {'cut': True, 'note': f'The answer was {len(raw)} characters; the first {_REPLY_VIEW} are shown.', 'text': raw[:_REPLY_VIEW]}


class ChatTools:
    def __init__(self, url, *, audit_dir, tools=None):
        self.engine = DungeonOSMCP(url, audit_dir=audit_dir)
        self.names = chosen(tools)

    def tool_list(self):
        return [{'name': name, 'title': TOOLS[name][0], 'description': TOOLS[name][1], 'inputSchema': TOOLS[name][2],
                 'annotations': {'title': TOOLS[name][0], 'readOnlyHint': TOOLS[name][3], 'destructiveHint': False,
                                 'idempotentHint': TOOLS[name][3], 'openWorldHint': False}} for name in self.names]

    def _door(self, method, path, payload=None):
        try:
            return self.engine.http(method, path, payload)
        except MCPHold as error:
            if '(HTTP 404) Not found' in str(error) or str(error).endswith('(HTTP 404)'):
                what = 'Pathfinder paths' if '/pathfinder/' in path else 'the chat door ("chat_door": true)'
                raise MCPHold('This engine does not have ' + what + ' turned on.'
                              + (' Use module_list, run_start and run_read on a module instead.' if '/pathfinder/' in path else '')) from None
            raise

    def call(self, name, args):
        if name not in self.names:
            raise MCPHold('Unknown tool: ' + str(name)[:100])
        if not isinstance(args, dict):
            raise MCPHold('Tool arguments must be an object')
        _validate(args, TOOLS[name][2])
        if not TOOLS[name][3]:
            self.engine._audit({'time': uuid.uuid1().hex, 'tool': name, 'args_bytes': len(json.dumps(args))})
        return _cut(getattr(self, '_' + name)(**args))

    # ---- the tools
    def _dungeon_status(self):
        status = self.engine.http('GET', '/api/status')
        answer = {key: status[key] for key in ('queue', 'worker_running', 'worker_error', 'dungeon_map') if key in status}
        try:
            privacy = self.engine.http('GET', '/api/run-privacy')
            answer['privacy'] = {'default': privacy.get('default'), 'modes': [m['id'] for m in privacy.get('modes', []) if m.get('available')]}
        except MCPHold:
            pass
        try:
            answer['modules'] = self.engine.http('GET', '/api/chat-door/modules').get('count')
            answer['chat_door'] = True
        except MCPHold:
            answer['chat_door'] = False
        answer['tools'] = self.names
        return answer

    def _module_list(self, query='', paths=False):
        found = self._door('GET', '/api/chat-door/modules')
        words = [w for w in query.lower().split() if w]
        rows = [row for row in found.get('modules', [])
                if all(w in (row['module_id'] + ' ' + row['name'] + ' ' + row['what_for']).lower() for w in words)]
        kept = [row for row in rows if row.get('made_by_pathfinder')]
        if not paths:
            rows = [row for row in rows if not row.get('made_by_pathfinder')]
        return {'modules': rows, 'count': len(rows), 'of': found.get('count'),
                **({'paths_left_out': len(kept), 'note': 'Paths Pathfinder kept are left out; ask with paths true to see them.'} if kept and not paths else {})}

    def _run_start(self, module_id, request, material=None, privacy_mode=None):
        body = {'module_id': module_id, 'request': request}
        if material not in (None, '', {}):
            body['material'] = material
        if privacy_mode:
            body['privacy_mode'] = privacy_mode
        return self._door('POST', '/api/chat-door/run', body)

    def _run_read(self, request_id, file=None):
        path = '/api/chat-door/runs/' + quote(request_id, safe='')
        return self._door('GET', path + ('/file/' + quote(file, safe='/') if file else ''))

    def _pathfinder_menu(self):
        return self._door('GET', '/api/pathfinder/menu')

    def _pathfinder_path(self, request, plan_only=False):
        return self._door('POST', '/api/pathfinder/path', {'request': request, 'plan_only': bool(plan_only)})

    def _pathfinder_path_get(self, path_id):
        return self._door('GET', '/api/pathfinder/paths/' + quote(path_id, safe=''))

    def _fox_say(self, message, conversation_id=None):
        if not conversation_id:
            conversation_id = self.engine.http('POST', '/api/conversations/start', {}).get('conversation_id')
        said = self.engine.http('POST', '/api/conversations/message',
                                {'conversation_id': conversation_id, 'turn_id': 'turn_' + uuid.uuid4().hex, 'message': message})
        return {'conversation_id': conversation_id, 'reply': said.get('reply'), 'front_door': said.get('front_door')}

    def _fox_read(self, conversation_id, last=8):
        found = self.engine.http('GET', '/api/conversations/' + quote(conversation_id, safe=''))
        found = found.get('conversation') or found
        lines = [{'who': m.get('role') or m.get('type'), 'text': str(m.get('content') or m.get('text') or '')[:8000],
                  **{k: m[k] for k in ('state', 'module_id', 'request_id', 'job_id', 'timestamp') if m.get(k)}}
                 for m in (found.get('messages') or [])[-last:]]
        return {'conversation_id': conversation_id, 'lines': lines}


def dispatch(server, message):
    """One JSON-RPC message in, its reply out (None for a notification)."""
    if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
        return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid request'}}
    if 'id' not in message:
        return None
    identity, method, params = message['id'], message.get('method'), message.get('params') or {}
    if method == 'initialize':
        asked = params.get('protocolVersion') if isinstance(params, dict) else None
        result = {'protocolVersion': asked if asked in PROTOCOLS else PROTOCOLS[0],
                  'capabilities': {'tools': {'listChanged': False}},
                  'serverInfo': {'name': SERVER_NAME, 'title': 'DungeonOS', 'version': SERVER_VERSION},
                  'instructions': INSTRUCTIONS}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': server.tool_list()}
    elif method == 'tools/call':
        result = _tool_call(server, params)
    else:
        return {'jsonrpc': '2.0', 'id': identity, 'error': {'code': -32601, 'message': 'Method not found'}}
    return {'jsonrpc': '2.0', 'id': identity, 'result': result}


def serve_stdio(server, source=None, sink=None):
    source, sink = source or sys.stdin.buffer, sink or sys.stdout
    while True:
        line = source.readline(_BODY_LIMIT + 1)
        if not line:
            return
        try:
            reply = dispatch(server, json.loads(line))
        except (ValueError, UnicodeError):
            reply = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}
        if reply is not None:
            sink.write(json.dumps(reply, allow_nan=False, default=str) + '\n')
            sink.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description='DungeonOS for a chat (MCP over stdio)')
    parser.add_argument('--url', default='http://127.0.0.1:8090', help='The engine on this machine')
    parser.add_argument('--audit-dir', default='~/.dungeonos-mcp', help='Where the record of started runs goes')
    parser.add_argument('--tools', default='default', help='"default" (Pathfinder, modules, status), "all" (adds Fox), or names with commas')
    parser.add_argument('--describe-tools', action='store_true')
    args = parser.parse_args(argv)
    try:
        server = ChatTools(args.url, audit_dir=args.audit_dir, tools=args.tools)
    except MCPHold as error:
        parser.error(str(error))
    if args.describe_tools:
        print(json.dumps({'tools': server.tool_list()}, indent=1))
        return 0
    serve_stdio(server)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
