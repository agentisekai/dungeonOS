"""Small stdlib MCP transport to the current coordinator API, without execution bypasses.

Initial mutation qualification is synthetic QA station boards only. This is not
production/all-worker readiness or a replacement for the coordinator's gates.
"""
import argparse
import base64
import binascii
import hashlib
from http.client import HTTPException
import json
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

_LIMIT = 524288
_SHA = re.compile(r'[a-f0-9]{64}\Z')


class MCPHold(ValueError):
    """Bounded, content-free transport or permission hold."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise MCPHold('Coordinator redirects are prohibited')


def _object(properties=None, required=()):
    return {'type':'object', 'properties':properties or {}, 'required':list(required), 'additionalProperties':False}


def _text(limit=4096):
    return {'type':'string', 'minLength':1, 'maxLength':limit}


TOOLS = {
    'dungeon_capabilities': ('Actual methods, qualification limits and missing builder capabilities.', _object(), False),
    'dungeon_status': ('Current coordinator queue/worker metadata. Does not start work.', _object(), False),
    'dungeon_stations': ('Deterministic station metadata; no script contents.', _object(), False),
    'dungeon_modules': ('Only explicitly allowlisted public/synthetic module metadata; no raw source.', _object(), False),
    'dungeon_prepare': ('Prepare Test or Use on the pinned QA board through original admission. Does not run it.',
        _object({'prompt':_text(), 'mode':{'type':'string','enum':['test','use']},
                 'attachments':{'type':'array','maxItems':4,'items':_object({'name':_text(120),'base64':_text(45000)},('name','base64'))},
                 'attachment_bindings':{'type':'object','maxProperties':4,'additionalProperties':_text(512)},
                 'test_room_ids':{'type':'array','maxItems':32,'items':_text(96)},
                 'input_values':{'type':'object','maxProperties':32,'additionalProperties':{'anyOf':[
                     _text(16384), {'type':'boolean'},
                     {'type':'integer','minimum':-(2**53-1),'maximum':2**53-1}]}}}, ('prompt','mode')), True),
    'dungeon_run': ('Run an adapter-owned prepared request. Existing gates/admission remain authoritative.',
        _object({'request_id':_text(96)},('request_id',)), True),
    'dungeon_request': ('Read only an adapter-owned request receipt; excludes prompt/source/attachment bodies.',
        _object({'request_id':_text(96)},('request_id',)), False),
    'dungeon_job': ('Read only an adapter-owned job status and original room results.',
        _object({'job_id':_text(96)},('job_id',)), False),
    'dungeon_results': ('Read adapter-owned verified artifacts. May persist original Test qualification reports.',
        _object({'request_id':_text(96),'include_content':{'type':'boolean'}},('request_id',)), True),
}


def _validate(value, schema):
    if 'anyOf' in schema:
        for choice in schema['anyOf']:
            try:
                _validate(value, choice)
            except MCPHold:
                continue
            return
        raise MCPHold('Module input must be bounded text, a boolean or an integer')
    kind = schema.get('type')
    if kind == 'object':
        if not isinstance(value, dict) or len(value) > schema.get('maxProperties', 64):
            raise MCPHold('Tool arguments require a bounded object')
        properties = schema.get('properties', {})
        if set(schema.get('required', ())) - set(value):
            raise MCPHold('Required tool arguments are missing')
        additional = schema.get('additionalProperties', False)
        for key, item in value.items():
            if not isinstance(key, str) or len(key.encode()) > 512:
                raise MCPHold('Invalid tool argument key')
            child = properties.get(key, additional)
            if child is False:
                raise MCPHold('Unknown tool argument')
            _validate(item, child)
    elif kind == 'array':
        if not isinstance(value, list) or len(value) > schema.get('maxItems', 32):
            raise MCPHold('Tool list exceeds its bounded schema')
        for item in value:
            _validate(item, schema['items'])
    elif kind == 'string':
        if not isinstance(value, str) or not schema.get('minLength', 0) <= len(value.encode()) <= schema.get('maxLength', 4096):
            raise MCPHold('Tool text is missing or exceeds its byte limit')
    elif kind == 'integer':
        if type(value) is not int or not schema['minimum'] <= value <= schema['maximum']:
            raise MCPHold('Tool integer is outside its bounds')
    elif kind == 'boolean' and type(value) is not bool:
        raise MCPHold('Tool value must be a boolean')
    if 'enum' in schema and value not in schema['enum']:
        raise MCPHold('Tool argument is outside the supported choices')


def _identity(value, prefix):
    if not isinstance(value, str) or not re.fullmatch(re.escape(prefix) + r'[A-Za-z0-9_]{1,80}', value):
        raise MCPHold('Invalid coordinator receipt identity')
    return value


def _subset(value, keys):
    if not isinstance(value, dict):
        raise MCPHold('Coordinator returned an invalid receipt')
    return {key:value[key] for key in keys if key in value}


class CoordinatorMCP:
    def __init__(self, url, *, allow_mutations=False, expected_pid=None, board_id=None, board_revision=None, module_ids=()):
        parsed = urlsplit(url)
        try:
            port = parsed.port
        except ValueError:
            raise MCPHold('Explicit HTTP loopback coordinator URL required') from None
        if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1','::1') or not port
                or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/')):
            raise MCPHold('Explicit HTTP literal-loopback coordinator URL required')
        if len(module_ids) > 64 or any(not isinstance(item, str) or not _SHA.fullmatch(item) for item in module_ids):
            raise MCPHold('Module allowlist requires exact public/synthetic module hashes')
        if allow_mutations and (port == 8090 or type(expected_pid) is not int or expected_pid <= 0
                               or not board_id or not board_revision):
            raise MCPHold('QA mutations need a nonprimary port, expected server PID and pinned board/revision')
        self.url, self.port = url.rstrip('/'), port
        self.allow_mutations, self.expected_pid = allow_mutations, expected_pid
        self.board_id, self.board_revision = board_id, board_revision
        self.module_ids = frozenset(module_ids)
        self.requests, self.jobs = set(), set()
        self.opener = build_opener(ProxyHandler({}), _NoRedirect())

    def _http(self, path, payload=None):
        raw = None if payload is None else json.dumps(payload, allow_nan=False).encode()
        if raw is not None and len(raw) > 131072:
            raise MCPHold('Coordinator input exceeds adapter limit')
        headers = {'Content-Type':'application/json'}
        if raw is not None:
            headers['X-Dungeon-Request'] = '1'
        request = Request(self.url + path, data=raw, headers=headers,
                          method='GET' if raw is None else 'POST')
        try:
            with self.opener.open(request, timeout=20) as response:
                if not str(response.headers.get('Content-Type','')).startswith('application/json'):
                    raise MCPHold('Coordinator response is not JSON')
                content = response.read(_LIMIT + 1)
        except HTTPError as error:
            status = error.code
            error.close()
            raise MCPHold('Coordinator refused operation (HTTP ' + str(status) + ')') from None
        except (URLError, OSError, TimeoutError, HTTPException):
            raise MCPHold('Coordinator transport is unavailable') from None
        if len(content) > _LIMIT:
            raise MCPHold('Coordinator response exceeds adapter limit')
        try:
            value = json.loads(content)
        except (ValueError, UnicodeError):
            raise MCPHold('Coordinator response is invalid JSON') from None
        if not isinstance(value, dict):
            raise MCPHold('Coordinator response must be an object')
        return value

    def _qa(self):
        if not self.allow_mutations:
            raise MCPHold('Mutations require explicit QA opt-in')
        status = self._http('/api/status')
        if type(status.get('pid')) is not int or status['pid'] != self.expected_pid:
            raise MCPHold('QA server identity changed')
        board = self._http('/api/dungeon-map')
        if (board.get('dungeon_id'), board.get('revision_id')) != (self.board_id, self.board_revision):
            raise MCPHold('Pinned QA board or revision changed')
        rooms = board.get('rooms')
        if not isinstance(rooms, list) or not rooms or any(not isinstance(room, dict) or room.get('mode') != 'station' for room in rooms):
            raise MCPHold('Initial MCP mutation qualification permits deterministic station boards only')

    def capabilities(self):
        return {'transport':'Current coordinator HTTP API over stdio MCP', 'tools':list(TOOLS),
                'mutations_opted_in':self.allow_mutations, 'module_content_available':False,
                'module_allowlist_count':len(self.module_ids), 'owned_requests':sorted(self.requests),
                'owned_jobs':sorted(self.jobs), 'scope':'Synthetic pinned QA station boards; primary port 8090 refused for mutation',
                'unavailable':['raw cards','shell','board writes','module/source builder','Scout','chat','provider activation'],
                'holds':['Builder needs explicit public source/module contracts and unchanged acceptance gates.',
                         'MCP availability does not establish production/all-worker qualification.',
                         'URL/PID/board pins are current API evidence, not a runtime-root or process-birth attestation.']}

    def _owned(self, value, kind):
        identity = _identity(value, 'req_' if kind == 'request' else 'dng_')
        if identity not in (self.requests if kind == 'request' else self.jobs):
            raise MCPHold('Receipt is not owned by this adapter session')
        return identity

    def _request_receipt(self, value):
        if (value.get('board_id'), value.get('board_revision_id')) != (self.board_id, self.board_revision):
            raise MCPHold('Request receipt differs from its pinned QA board')
        receipt = _subset(value, ('request_id','mode','state','board_id','board_revision_id','job_id','blockers',
                                  'input_slots','room_versions','normal_use_readiness','control_plane','routing_mode'))
        if isinstance(value.get('input_parameters'), dict):
            receipt['input_parameters'] = _subset(value['input_parameters'], ('state','questions','waiting_on'))
        return receipt

    def _prepare(self, args):
        if len(json.dumps(args.get('input_values', {}), ensure_ascii=False, allow_nan=False).encode()) > 65536:
            raise MCPHold('Module inputs exceed their total byte limit')
        self._qa()
        total = 0
        for attachment in args.get('attachments', ()):
            try:
                raw = base64.b64decode(attachment['base64'], validate=True)
            except (ValueError, binascii.Error):
                raise MCPHold('Synthetic attachment has invalid base64') from None
            total += len(raw)
            if not raw or len(raw) > 32768 or total > 65536:
                raise MCPHold('Synthetic attachments exceed the bounded QA slice')
        value = self._http('/api/requests/prepare', {**args, 'board_id':self.board_id,
                                                   'board_revision_id':self.board_revision})
        if (value.get('board_id'), value.get('board_revision_id')) != (self.board_id, self.board_revision):
            raise MCPHold('Prepared request did not retain the pinned QA board')
        self.requests.add(_identity(value.get('request_id'), 'req_'))
        return self._request_receipt(value)

    def _run(self, args):
        request_id = self._owned(args['request_id'], 'request')
        self._qa()
        value = self._http('/api/requests/run', {'request_id':request_id})
        if value.get('request_id') != request_id:
            raise MCPHold('Run returned another request identity')
        if value.get('job_id'):
            self.jobs.add(_identity(value['job_id'], 'dng_'))
        return self._request_receipt(value)

    def _results(self, args):
        request_id = self._owned(args['request_id'], 'request')
        self._qa()  # GET results may persist the coordinator's original Test reports.
        value = self._http('/api/requests/' + request_id + '/results')
        result = _subset(value, ('ready','state','room_reports','room_report_holds'))
        if value.get('ready') is not True:
            return {**result, 'files':[]}
        if value.get('state') != 'CLEARED':
            raise MCPHold('Artifact readiness lacks a cleared coordinator job')
        files = []
        for item in value.get('files', ()):
            row = _subset(item, ('room_id','role','path','bytes','sha256'))
            if args.get('include_content'):
                try:
                    raw = base64.b64decode(item['base64'], validate=True)
                except (KeyError, ValueError, binascii.Error):
                    raise MCPHold('Verified artifact response has invalid content encoding') from None
                if len(raw) != item.get('bytes') or hashlib.sha256(raw).hexdigest() != item.get('sha256'):
                    raise MCPHold('Verified artifact response content differs from its digest')
                if len(raw) > 32768:
                    row['content_hold'] = 'Artifact exceeds the bounded inline content limit'
                else:
                    row['base64'] = item['base64']
            files.append(row)
        return {**result, 'files':files}

    def call(self, name, args):
        if name not in TOOLS:
            raise MCPHold('Unknown coordinator tool')
        _validate(args, TOOLS[name][1])
        handlers = {'dungeon_capabilities':lambda: self.capabilities(),
                    'dungeon_status':lambda: _subset(self._http('/api/status'), ('queue','worker_running','worker_error','stations','pid','inherited_skills','inherited_plugins')),
                    'dungeon_stations':lambda: {'stations':[_subset(row, ('station_id','label','required_inputs','default_output','sha256'))
                                                         for row in self._http('/api/stations').get('stations', ())]},
                    'dungeon_modules':self._modules, 'dungeon_prepare':lambda: self._prepare(args),
                    'dungeon_run':lambda: self._run(args),
                    'dungeon_request':lambda: self._request_receipt(self._http('/api/requests/' + self._owned(args['request_id'], 'request'))),
                    'dungeon_job':lambda: self._job(args),
                    'dungeon_results':lambda: self._results(args)}
        result = handlers[name]()
        if len(json.dumps(result, allow_nan=False).encode()) > _LIMIT:
            raise MCPHold('Tool result exceeds its byte limit')
        return result

    def _job(self, args):
        identity = self._owned(args['job_id'], 'job')
        value = self._http('/api/jobs/' + identity)
        if value.get('job_id') != identity:
            raise MCPHold('Job receipt returned another identity')
        return _subset(value, ('job_id','status','summary'))

    def _modules(self):
        if not self.module_ids:
            return {'items':[], 'hold':'No public/synthetic module IDs were explicitly allowlisted; raw source unavailable.'}
        items = self._http('/api/module-library').get('items', ())
        return {'items':[_subset(row, ('module_id','name','category','room_count','workflow_eligible'))
                         for row in items if row.get('module_id') in self.module_ids], 'source_content':False}


def tool_descriptions():
    return [{'name':name,'description':description,'inputSchema':schema,
             'annotations':{'readOnlyHint':not mutates,'destructiveHint':False,'openWorldHint':False}}
            for name, (description, schema, mutates) in TOOLS.items()]


def _tool_call(adapter, params):
    try:
        if not isinstance(params, dict) or set(params) - {'name','arguments'}:
            raise MCPHold('Invalid tool call envelope')
        value = adapter.call(params.get('name'), params.get('arguments', {}))
        return {'content':[{'type':'text','text':json.dumps(value, allow_nan=False)}]}
    except MCPHold as error:
        return {'isError':True,'content':[{'type':'text','text':str(error)}]}
    except (KeyError, TypeError, UnicodeError, AttributeError):
        return {'isError':True,'content':[{'type':'text','text':'Coordinator tool held; receipt or API evidence is invalid.'}]}


def dispatch(adapter, message):
    if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
        return {'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Invalid request'}}
    if 'id' not in message:
        return None
    identity, method = message['id'], message.get('method')
    handlers = {
        'initialize': lambda: {'protocolVersion':'2024-11-05','capabilities':{'tools':{'listChanged':False}},
                              'serverInfo':{'name':'dungeon-os-current-coordinator','version':'0.1.0'}},
        'ping': dict,
        'tools/list': lambda: {'tools':tool_descriptions()},
        'tools/call': lambda: _tool_call(adapter, message.get('params', {})),
    }
    handler = handlers.get(method) if isinstance(method, str) else None
    if handler is None:
        return {'jsonrpc':'2.0','id':identity,'error':{'code':-32601,'message':'Method not found'}}
    return {'jsonrpc':'2.0','id':identity,'result':handler()}


def serve_stdio(adapter, source=None, sink=None):
    source, sink = source or sys.stdin.buffer, sink or sys.stdout
    while True:
        line = source.readline(_LIMIT + 1)
        if not line:
            return
        if len(line) > _LIMIT:
            return
        try:
            message = json.loads(line)
        except (ValueError, UnicodeError):
            reply = {'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
        else:
            reply = dispatch(adapter, message)
        if reply is not None:
            sink.write(json.dumps(reply, allow_nan=False) + '\n')
            sink.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', help='Explicit HTTP literal-loopback coordinator URL; no default')
    parser.add_argument('--allow-mutations', action='store_true')
    parser.add_argument('--expected-pid', type=int)
    parser.add_argument('--board-id')
    parser.add_argument('--board-revision')
    parser.add_argument('--module-id', action='append', default=[])
    parser.add_argument('--describe-tools', action='store_true')
    args = parser.parse_args(argv)
    if args.describe_tools:
        print(json.dumps({'tools':tool_descriptions(),'unavailable':['board/source creation','raw cards','shell','Scout','provider activation']}))
        return 0
    if not args.url:
        parser.error('--url is required; no coordinator endpoint is inferred')
    try:
        adapter = CoordinatorMCP(args.url, allow_mutations=args.allow_mutations, expected_pid=args.expected_pid,
                                 board_id=args.board_id, board_revision=args.board_revision, module_ids=args.module_id)
    except MCPHold as error:
        parser.error(str(error))
    serve_stdio(adapter)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
