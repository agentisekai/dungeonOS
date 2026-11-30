"""The remote chat connector: DungeonOS for chat on the web and phone (Claude) and for ChatGPT.

    python -m dungeon_coordinator.chat_connector --config <engine config.json> serve
    python -m dungeon_coordinator.chat_connector --config <engine config.json> codes       pairing codes waiting now
    python -m dungeon_coordinator.chat_connector --config <engine config.json> clients     which chat apps are signed in
    python -m dungeon_coordinator.chat_connector --config <engine config.json> sign-out [client id]
    python -m dungeon_coordinator.chat_connector --config <engine config.json> check       the settings as read

One small server. It speaks MCP (Streamable HTTP, JSON answers) at /mcp in front of the engine's own addresses on
the same machine, serves the short tool list of chat_tools.py, and asks for sign-in (OAuth 2.1, PKCE S256).

Settings: the block "chat_connector" in the engine's config. Every one has a default; nothing names a machine.

  "chat_connector": {
    "engine_url":  "http://127.0.0.1:8090",   the engine on this machine
    "port":        8793,                      this server listens on 127.0.0.1:<port>
    "outside":     false,                     false: only this machine can reach it. true: also answer requests
                                              that arrive for public_url (through the forwarder the owner runs)
    "public_url":  "",                        the https address a chat vendor is given, e.g. https://name.example
    "tools":       "default",                 "default", "all", or a list of tool names (chat_tools.TOOLS)
    "sign_in_hosts": ["claude.ai", "chatgpt.com"],   where a sign-in may hand the person back to, and whose
                                              published client documents are accepted
    "token_minutes": 60, "refresh_days": 30,
    "tls_cert": "", "tls_key": "", "listen": "127.0.0.1"   only for an owner who serves https from this
                                              program itself instead of through a forwarder
  }

Sign-in is a pairing code, not a password. When a chat app asks to connect, the page it opens asks for a code.
The code is shown only on the engine's machine, by the `codes` command above (it reads a file in the engine's
runtime folder; it is never served over the network). So only someone who can also reach the machine can let a
chat app in, and no password is kept anywhere. Tokens are kept as fingerprints, never as themselves.

What passes through whom: with this connector the request, the pasted material and the results travel through
the chat vendor (Anthropic or OpenAI), because their chat is what reads and writes them. The rooms still run on
this machine's own models. Whether that is acceptable for a given job is the owner's choice per run
(`privacy_mode`) and per install (`outside`); this program does not decide it.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import html
import json
import secrets
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from .chat_tools import ChatTools, dispatch
from .mcp_server import MCPHold

DEFAULTS = {'engine_url': 'http://127.0.0.1:8090', 'port': 8793, 'outside': False, 'public_url': '', 'tools': 'default',
            'sign_in_hosts': ['claude.ai', 'chatgpt.com'], 'token_minutes': 60, 'refresh_days': 30,
            'tls_cert': '', 'tls_key': '', 'listen': '127.0.0.1'}
SCOPE = 'dungeonos'
_BODY = 4 * 1024 * 1024
_CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
_PAIR_MINUTES, _PAIR_TRIES, _MAX_CLIENTS, _MAX_PENDING = 10, 5, 200, 50


def settings(config):
    block = (config or {}).get('chat_connector') or {}
    if not isinstance(block, dict) or set(block) - set(DEFAULTS):
        raise ValueError('Unknown chat_connector setting: ' + ', '.join(sorted(set(block) - set(DEFAULTS))))
    found = {**DEFAULTS, **block}
    public = found['public_url'].rstrip('/')
    if public:
        parts = urlsplit(public)
        if parts.scheme != 'https' or not parts.hostname or parts.path not in ('', '/') or parts.query or parts.username:
            raise ValueError('public_url is an https address with no path, for example https://name.example')
    if found['outside'] and not public:
        raise ValueError('outside is true but public_url is empty: give the https address the chat vendor will call')
    if found['listen'] not in ('127.0.0.1', '::1', 'localhost') and not (found['outside'] and found['tls_cert'] and found['tls_key']):
        raise ValueError('listen may leave this machine only with outside true and tls_cert and tls_key set')
    found['public_url'] = public
    return found


def _fingerprint(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


class State:
    """Clients, waiting sign-ins and token fingerprints, in one folder under the engine's runtime folder."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    def load(self, name):
        try:
            return json.loads((self.folder / (name + '.json')).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def save(self, name, value):
        path = self.folder / (name + '.json')
        tmp = path.with_suffix('.new')
        tmp.write_text(json.dumps(value, indent=1), encoding='utf-8')
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
        tmp.replace(path)

    def record(self, row):
        with self.lock, (self.folder / 'audit.jsonl').open('a', encoding='utf-8') as handle:
            handle.write(json.dumps({'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **row}, default=str) + '\n')


class Hold(Exception):
    def __init__(self, error, description, status=400):
        super().__init__(description)
        self.error, self.description, self.status = error, description, status


class Connector:
    def __init__(self, config, *, state_dir=None, fetch=None):
        self.set = settings(config)
        root = Path(str((config or {}).get('runtime_root') or '.')).expanduser()
        self.state = State(state_dir or root / 'chat-connector')
        self.tools = ChatTools(self.set['engine_url'], audit_dir=str(self.state.folder), tools=self.set['tools'])
        self.fetch = fetch or self._fetch
        self.hosts_local = {f"127.0.0.1:{self.set['port']}", f"localhost:{self.set['port']}"}
        self.host_public = urlsplit(self.set['public_url']).netloc.lower() if self.set['outside'] else ''

    # ---- who is calling, and under which address
    def base(self, host):
        host = (host or '').strip().lower()
        if host in self.hosts_local:
            return ('https://' if self.set['tls_cert'] else 'http://') + host
        if self.host_public and host == self.host_public:
            return self.set['public_url']
        return None

    def resource_metadata(self, base):
        return {'resource': base + '/mcp', 'authorization_servers': [base], 'bearer_methods_supported': ['header'],
                'scopes_supported': [SCOPE], 'resource_name': 'DungeonOS'}

    def server_metadata(self, base):
        return {'issuer': base, 'authorization_endpoint': base + '/authorize', 'token_endpoint': base + '/token',
                'registration_endpoint': base + '/register', 'response_types_supported': ['code'],
                'grant_types_supported': ['authorization_code', 'refresh_token'], 'code_challenge_methods_supported': ['S256'],
                'token_endpoint_auth_methods_supported': ['none', 'client_secret_post', 'client_secret_basic'],
                'scopes_supported': [SCOPE, 'offline_access'], 'client_id_metadata_document_supported': True,
                'authorization_response_iss_parameter_supported': True}

    # ---- clients
    def _redirect_ok(self, uri):
        parts = urlsplit(uri)
        if parts.fragment:
            return False
        if parts.scheme == 'https' and (parts.hostname or '').lower() in self.set['sign_in_hosts']:
            return True
        return parts.scheme == 'http' and parts.hostname in ('127.0.0.1', 'localhost', '::1')

    def _fetch(self, url):
        with build_opener(ProxyHandler({})).open(Request(url, headers={'Accept': 'application/json'}), timeout=10) as reply:
            return json.loads(reply.read(65536))

    def register(self, body):
        uris = body.get('redirect_uris')
        if not isinstance(uris, list) or not uris or not all(isinstance(u, str) and self._redirect_ok(u) for u in uris):
            raise Hold('invalid_redirect_uri', 'Every redirect address must be https on a host this install accepts '
                       '(setting sign_in_hosts: ' + ', '.join(self.set['sign_in_hosts']) + ') or this machine itself')
        method = body.get('token_endpoint_auth_method') or 'none'
        if method not in ('none', 'client_secret_post', 'client_secret_basic'):
            raise Hold('invalid_client_metadata', 'Unsupported token_endpoint_auth_method')
        with self.state.lock:
            clients = self.state.load('clients')
            if len(clients) >= _MAX_CLIENTS:
                raise Hold('invalid_client_metadata', 'Too many registered chat apps; sign some out on the engine\'s machine', 429)
            client_id, secret = 'dos_' + secrets.token_urlsafe(18), None
            row = {'name': str(body.get('client_name') or 'chat app')[:80], 'redirect_uris': uris[:8], 'method': method, 'made': int(time.time())}
            if method != 'none':
                secret = secrets.token_urlsafe(32)
                row['secret'] = _fingerprint(secret)
            clients[client_id] = row
            self.state.save('clients', clients)
        answer = {'client_id': client_id, 'client_name': row['name'], 'redirect_uris': row['redirect_uris'], 'token_endpoint_auth_method': method,
                  'grant_types': ['authorization_code', 'refresh_token'], 'response_types': ['code'], 'client_id_issued_at': row['made']}
        if secret:
            answer.update(client_secret=secret, client_secret_expires_at=0)
        return answer

    def client(self, client_id):
        """A registered client, or one that publishes its own document at an https address (its client_id)."""
        if not isinstance(client_id, str) or not client_id:
            raise Hold('invalid_client', 'client_id is missing', 401)
        row = self.state.load('clients').get(client_id)
        if row:
            return row
        parts = urlsplit(client_id)
        if parts.scheme == 'https' and (parts.hostname or '').lower() in self.set['sign_in_hosts'] and parts.path not in ('', '/'):
            try:
                document = self.fetch(client_id)
            except Exception:  # noqa: BLE001  whatever stopped the fetch, the client is unknown
                raise Hold('invalid_client', 'The client document could not be read', 401) from None
            uris = document.get('redirect_uris') if isinstance(document, dict) else None
            if document.get('client_id') != client_id or not isinstance(uris, list) or not all(isinstance(u, str) and self._redirect_ok(u) for u in uris):
                raise Hold('invalid_client', 'The client document does not describe this client', 401)
            return {'name': str(document.get('client_name') or parts.hostname)[:80], 'redirect_uris': uris[:8], 'method': 'none', 'published': True}
        raise Hold('invalid_client', 'Unknown client', 401)

    # ---- sign-in: the page, the pairing code
    def begin(self, query, base):
        client_id, redirect = query.get('client_id', ''), query.get('redirect_uri', '')
        row = self.client(client_id)
        if redirect not in row['redirect_uris']:
            raise Hold('invalid_request', 'redirect_uri is not one this client registered')
        if query.get('response_type') != 'code' or query.get('code_challenge_method') != 'S256' or not 43 <= len(query.get('code_challenge', '')) <= 128:
            raise Hold('invalid_request', 'A sign-in needs response_type=code and a PKCE S256 challenge')
        if query.get('resource') and query['resource'].rstrip('/') not in (base + '/mcp', base):
            raise Hold('invalid_target', 'resource is not this connector')
        with self.state.lock:
            now = time.time()
            pending = {k: v for k, v in self.state.load('pending').items() if v['until'] > now}
            if len(pending) >= _MAX_PENDING:
                raise Hold('temporarily_unavailable', 'Too many sign-ins are waiting; try again in a few minutes', 429)
            ticket = secrets.token_urlsafe(24)
            pending[ticket] = {'client_id': client_id, 'client_name': row['name'], 'redirect_uri': redirect, 'state': query.get('state', ''),
                               'challenge': query['code_challenge'], 'resource': base + '/mcp', 'base': base,
                               'code': ''.join(secrets.choice(_CODE_ALPHABET) for _ in range(8)), 'tries': 0, 'until': now + _PAIR_MINUTES * 60}
            self.state.save('pending', pending)
        return ticket, row['name'], urlsplit(redirect).hostname

    def confirm(self, ticket, typed):
        """The person typed a pairing code. Returns the address to send them back to, or raises."""
        typed = ''.join(ch for ch in str(typed).upper() if ch.isalnum())
        with self.state.lock:
            pending = self.state.load('pending')
            row = pending.get(ticket)
            if not row or row['until'] < time.time():
                pending.pop(ticket, None)
                self.state.save('pending', pending)
                raise Hold('access_denied', 'This sign-in has run out. Start again from the chat app.')
            if not hmac.compare_digest(typed, row['code']):
                row['tries'] += 1
                if row['tries'] >= _PAIR_TRIES:
                    pending.pop(ticket)
                self.state.save('pending', pending)
                raise Hold('access_denied', 'That is not the code.' + (' This sign-in is closed; start again from the chat app.' if row['tries'] >= _PAIR_TRIES else ''), 403)
            pending.pop(ticket)
            self.state.save('pending', pending)
            code = secrets.token_urlsafe(32)
            grants = {k: v for k, v in self.state.load('grants').items() if v['until'] > time.time()}
            grants[_fingerprint(code)] = {**{k: row[k] for k in ('client_id', 'client_name', 'redirect_uri', 'challenge', 'resource', 'base')}, 'until': time.time() + 300}
            self.state.save('grants', grants)
        self.state.record({'what': 'paired', 'client': row['client_id'], 'name': row['client_name']})
        extra = {'code': code, 'iss': row['base']}
        if row['state']:
            extra['state'] = row['state']
        return row['redirect_uri'] + ('&' if '?' in row['redirect_uri'] else '?') + urlencode(extra)

    def waiting(self):
        now = time.time()
        return [{'code': v['code'][:4] + '-' + v['code'][4:], 'for': v['client_name'], 'back_to': urlsplit(v['redirect_uri']).hostname,
                 'minutes_left': max(0, round((v['until'] - now) / 60))} for v in self.state.load('pending').values() if v['until'] > now]

    # ---- tokens
    def _check_client(self, form, basic):
        client_id, secret = form.get('client_id', ''), form.get('client_secret')
        if basic:
            try:
                client_id, _, secret = base64.b64decode(basic).decode().partition(':')
            except (ValueError, UnicodeError):
                raise Hold('invalid_client', 'Bad client credentials', 401) from None
        row = self.client(client_id)
        if row.get('secret') and not (secret and hmac.compare_digest(_fingerprint(secret), row['secret'])):
            raise Hold('invalid_client', 'Bad client credentials', 401)
        return client_id

    def _issue(self, grant):
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = time.time()
        kept = {k: grant[k] for k in ('client_id', 'client_name', 'resource')}
        with self.state.lock:
            tokens = {k: v for k, v in self.state.load('tokens').items() if v['until'] > now}
            tokens[_fingerprint(access)] = {**kept, 'kind': 'access', 'until': now + self.set['token_minutes'] * 60}
            tokens[_fingerprint(refresh)] = {**kept, 'kind': 'refresh', 'until': now + self.set['refresh_days'] * 86400}
            self.state.save('tokens', tokens)
        return {'access_token': access, 'token_type': 'Bearer', 'expires_in': self.set['token_minutes'] * 60, 'refresh_token': refresh, 'scope': SCOPE}

    def token(self, form, basic=None):
        client_id = self._check_client(form, basic)
        kind = form.get('grant_type')
        with self.state.lock:
            if kind == 'authorization_code':
                grants = self.state.load('grants')
                grant = grants.pop(_fingerprint(form.get('code', '')), None)
                self.state.save('grants', grants)
                verifier = form.get('code_verifier', '')
                if (not grant or grant['until'] < time.time() or grant['client_id'] != client_id or grant['redirect_uri'] != form.get('redirect_uri')
                        or not hmac.compare_digest(_b64(hashlib.sha256(verifier.encode()).digest()), grant['challenge'])):
                    raise Hold('invalid_grant', 'The code is unknown, used, run out, or does not match this client')
                return self._issue(grant)
            if kind == 'refresh_token':
                tokens = self.state.load('tokens')
                old = tokens.pop(_fingerprint(form.get('refresh_token', '')), None)
                if not old or old['kind'] != 'refresh' or old['until'] < time.time() or old['client_id'] != client_id:
                    raise Hold('invalid_grant', 'The refresh token is unknown, used or run out')
                self.state.save('tokens', tokens)   # a refresh token works once
                return self._issue(old)
        raise Hold('unsupported_grant_type', 'Only authorization_code and refresh_token')

    def bearer(self, header, base):
        if not header or not header.lower().startswith('bearer '):
            return None
        row = self.state.load('tokens').get(_fingerprint(header[7:].strip()))
        if not row or row['kind'] != 'access' or row['until'] < time.time() or row['resource'] != base + '/mcp':
            return None
        return row

    def sign_out(self, client_id=None):
        with self.state.lock:
            tokens = self.state.load('tokens')
            kept = {k: v for k, v in tokens.items() if client_id and v['client_id'] != client_id}
            self.state.save('tokens', kept)
            if client_id:
                clients = self.state.load('clients')
                clients.pop(client_id, None)
                self.state.save('clients', clients)
        return len(tokens) - len(kept)

    def signed_in(self):
        now, rows = time.time(), {}
        for token in self.state.load('tokens').values():
            if token['until'] > now:
                row = rows.setdefault(token['client_id'], {'client_id': token['client_id'], 'name': token['client_name'], 'tokens': 0})
                row['tokens'] += 1
        return list(rows.values())

    # ---- MCP
    def mcp(self, message, who):
        if isinstance(message, dict) and message.get('method') == 'tools/call':
            name = (message.get('params') or {}).get('name')
            self.state.record({'what': 'tool', 'tool': str(name)[:80], 'client': who['client_id']})
        return dispatch(self.tools, message)


_PAGE = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DungeonOS: let a chat app in</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:34rem;margin:3rem auto;padding:0 1rem;color:#1b1b1b;background:#fafaf7}}
input{{font:1.4rem ui-monospace,monospace;letter-spacing:.15em;padding:.5rem;width:12ch;text-transform:uppercase}}
button{{font:inherit;padding:.6rem 1.1rem;margin-left:.5rem}}.no{{color:#a11}}small{{color:#555}}
@media(prefers-color-scheme:dark){{body{{background:#161616;color:#eee}}small{{color:#aaa}}}}</style>
<h1>Let a chat app use DungeonOS?</h1>
<p><b>{name}</b> (it will send you back to <b>{host}</b>) is asking to use DungeonOS on the machine it runs on:
see what is installed, start runs with what you paste, and read the results.</p>
<p>To allow it, type the pairing code. The code is shown only on that machine, by the command <code>chat_connector codes</code>.</p>
{wrong}<form method="post" action="/authorize"><input type="hidden" name="ticket" value="{ticket}">
<label>Pairing code <input name="code" autocomplete="off" autofocus maxlength="9" required></label><button>Allow</button></form>
<p><small>What you send and what comes back passes through the chat app's maker. Close this page to refuse.</small></p></html>'''


def handler_for(connector):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'DungeonOSChat'
        protocol_version = 'HTTP/1.1'

        def log_message(self, *args):
            pass

        def out(self, status, value, kind='application/json', headers=()):
            data = value if isinstance(value, bytes) else (json.dumps(value) if kind == 'application/json' else value).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            for key, val in headers:
                self.send_header(key, val)
            self.end_headers()
            self.wfile.write(data)

        def body(self):
            length = int(self.headers.get('Content-Length') or 0)
            if not 0 <= length <= _BODY:
                raise Hold('invalid_request', 'Request too large', 413)
            return self.rfile.read(length)

        def page(self, ticket, name, host, wrong='', status=200):
            self.out(status, _PAGE.format(name=html.escape(name), host=html.escape(host or ''), ticket=html.escape(ticket),
                                          wrong=f'<p class="no">{html.escape(wrong)}</p>' if wrong else ''), 'text/html; charset=utf-8',
                     [('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"),
                      ('Referrer-Policy', 'no-referrer')])

        def do_GET(self):
            base = connector.base(self.headers.get('Host'))
            if base is None:
                return self.out(403, {'error': 'This address is not turned on for this connector'})
            parts = urlsplit(self.path)
            path = parts.path.rstrip('/') or '/'
            try:
                if path in ('/.well-known/oauth-protected-resource', '/.well-known/oauth-protected-resource/mcp'):
                    return self.out(200, connector.resource_metadata(base))
                if path in ('/.well-known/oauth-authorization-server', '/.well-known/oauth-authorization-server/mcp', '/.well-known/openid-configuration'):
                    return self.out(200, connector.server_metadata(base))
                if path == '/authorize':
                    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
                    ticket, name, host = connector.begin(query, base)
                    return self.page(ticket, name, host)
                if path == '/mcp':
                    return self.out(405, {'error': 'This connector answers POST only'}, headers=[('Allow', 'POST')])
            except Hold as hold:
                return self.out(hold.status, {'error': hold.error, 'error_description': hold.description})
            return self.out(404, {'error': 'Not found'})

        def do_POST(self):
            base = connector.base(self.headers.get('Host'))
            if base is None:
                return self.out(403, {'error': 'This address is not turned on for this connector'})
            path = urlsplit(self.path).path.rstrip('/')
            try:
                raw = self.body()
                if path == '/mcp':
                    return self.mcp(base, raw)
                if path == '/register':
                    return self.out(201, connector.register(json.loads(raw)))
                form = {k: v[0] for k, v in parse_qs(raw.decode('utf-8', 'replace')).items()}
                if path == '/token':
                    basic = self.headers.get('Authorization', '')
                    return self.out(200, connector.token(form, basic[6:] if basic.lower().startswith('basic ') else None), headers=[('Pragma', 'no-cache')])
                if path == '/authorize':
                    try:
                        return self.out(303, b'', 'text/plain', [('Location', connector.confirm(form.get('ticket', ''), form.get('code', '')))])
                    except Hold as hold:
                        waiting = connector.state.load('pending').get(form.get('ticket', ''))
                        if hold.status == 403 and waiting:
                            return self.page(form['ticket'], waiting['client_name'], urlsplit(waiting['redirect_uri']).hostname, hold.description, 403)
                        return self.out(400, f'<p>{html.escape(hold.description)}</p>', 'text/html; charset=utf-8')
            except Hold as hold:
                return self.out(hold.status, {'error': hold.error, 'error_description': hold.description})
            except (ValueError, UnicodeError):
                return self.out(400, {'error': 'invalid_request', 'error_description': 'The request could not be read'})
            return self.out(404, {'error': 'Not found'})

        def mcp(self, base, raw):
            who = connector.bearer(self.headers.get('Authorization'), base)
            if who is None:
                return self.out(401, {'error': 'invalid_token', 'error_description': 'Sign in to use this connector'},
                                headers=[('WWW-Authenticate', f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource/mcp", scope="{SCOPE}"')])
            try:
                message = json.loads(raw)
            except (ValueError, UnicodeError):
                return self.out(400, {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}})
            if isinstance(message, list):
                replies = [r for r in (connector.mcp(m, who) for m in message[:50]) if r is not None]
                return self.out(200, replies) if replies else self.out(202, b'')
            reply = connector.mcp(message, who)
            return self.out(202, b'') if reply is None else self.out(200, reply)

        def do_DELETE(self):
            self.out(405, {'error': 'Not supported'}, headers=[('Allow', 'POST')])

    return Handler


def serve(connector):
    server = ThreadingHTTPServer((connector.set['listen'], connector.set['port']), handler_for(connector))
    server.daemon_threads = True
    if connector.set['tls_cert'] and connector.set['tls_key']:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(connector.set['tls_cert'], connector.set['tls_key'])
        server.socket = context.wrap_socket(server.socket, server_side=True)
    where = 'this machine only' if not connector.set['outside'] else 'this machine, and ' + connector.set['public_url'] + ' through your forwarder'
    print(f"DungeonOS chat connector: 127.0.0.1:{connector.set['port']}/mcp ({where}); tools: {', '.join(connector.tools.names)}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


def main(argv=None):
    parser = argparse.ArgumentParser(description='DungeonOS remote chat connector')
    parser.add_argument('--config', required=True, help="The engine's config.json (block chat_connector)")
    parser.add_argument('command', choices=['serve', 'codes', 'clients', 'sign-out', 'check'])
    parser.add_argument('client_id', nargs='?')
    args = parser.parse_args(argv)
    try:
        connector = Connector(json.loads(Path(args.config).read_text(encoding='utf-8')))
    except (OSError, ValueError, MCPHold) as error:
        parser.error(str(error))
    if args.command == 'serve':
        serve(connector)
    elif args.command == 'codes':
        rows = connector.waiting()
        print('\n'.join(f"{r['code']}   for {r['for']} (back to {r['back_to']}), {r['minutes_left']} min left" for r in rows) or 'No sign-in is waiting.')
    elif args.command == 'clients':
        print(json.dumps(connector.signed_in(), indent=1))
    elif args.command == 'sign-out':
        print(f'{connector.sign_out(args.client_id)} tokens removed')
    else:
        print(json.dumps({**connector.set, 'state_folder': str(connector.state.folder)}, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
