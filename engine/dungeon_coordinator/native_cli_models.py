"""Optional text-only Claude CLI primitive; native OAuth never leaves the CLI.

The trusted host supplies authorize(), bound to its workspace and pinned room
policy. No HTTP/request payload can install this callback or grant public scope.
"""
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import tempfile
import time

from .artifact_protocol import ARTIFACT_INSTRUCTION, artifact_schema, normalize_artifacts
from . import provider_privacy

_LIMIT = 1024 * 1024
_SETTINGS = {'disableAllHooks': True, 'enabledPlugins': {}}


def _bounded_integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('Invalid bounded Claude CLI ' + name)
    return value


def _environment(config_dir, tokens):
    # Allowlist preserves native login/keychain access without inherited provider,
    # API-key, tracing, loader, proxy, plugin or credential-helper overrides.
    result = {key: os.environ[key] for key in ('HOME', 'USER', 'LOGNAME', 'PATH', 'LANG', 'LC_ALL',
              'TMPDIR', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS') if key in os.environ}
    # Explicitly setting even the default path selects a different native OAuth
    # namespace. Preserve default-login discovery; pin the returned path later.
    default_dir = (Path(result.get('HOME', str(Path.home()))) / '.claude').resolve()
    if Path(config_dir).resolve() != default_dir:
        result['CLAUDE_CONFIG_DIR'] = str(config_dir)
    result.update(CLAUDE_CODE_SAFE_MODE='1',
                  CLAUDE_CODE_MAX_OUTPUT_TOKENS=str(tokens), CLAUDE_CODE_MAX_TURNS='1',
                  CLAUDE_CODE_MAX_RETRIES='0', MAX_STRUCTURED_OUTPUT_RETRIES='1',
                  CLAUDE_CODE_SKIP_PROMPT_HISTORY='1', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1')
    return result


def _exchange(process, payload, timeout, limit):
    buffers = {'stdout': bytearray(), 'stderr': bytearray()}
    remaining = memoryview(payload)
    deadline = time.monotonic() + timeout
    with selectors.DefaultSelector() as selector:
        for stream, label in ((process.stdout, 'stdout'), (process.stderr, 'stderr')):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ, label)
        os.set_blocking(process.stdin.fileno(), False)
        if remaining:
            selector.register(process.stdin, selectors.EVENT_WRITE, 'stdin')
        else:
            process.stdin.close()
        while selector.get_map():
            left = deadline - time.monotonic()
            if left <= 0:
                raise ValueError('Claude CLI timed out')
            for key, _events in selector.select(min(left, 0.25)):
                stream, label = key.fileobj, key.data
                if label == 'stdin':
                    try:
                        remaining = remaining[os.write(stream.fileno(), remaining[:65536]):]
                    except BrokenPipeError:
                        remaining = memoryview(b'')
                    if not remaining:
                        selector.unregister(stream)
                        stream.close()
                else:
                    chunk = os.read(stream.fileno(), 65536)
                    if not chunk:
                        selector.unregister(stream)
                    buffers[label].extend(chunk)
                    if len(buffers[label]) > limit:
                        raise ValueError('Claude CLI ' + label + ' exceeded its byte limit')
        return buffers, max(0.001, deadline - time.monotonic())


def _finish_child(process):
    # A byte-cap failure can race a normal exit. Reap it before signalling a
    # dying Darwin process group (which can report EPERM instead of ESRCH).
    try:
        process.wait(timeout=0.05)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        try:
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            raise RuntimeError('Claude CLI cleanup could not terminate its live child') from None
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return
        except PermissionError:
            raise RuntimeError('Claude CLI cleanup could not verify its process group exited') from None
        raise RuntimeError('Claude CLI cleanup could not verify its process group exited') from None
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        raise RuntimeError('Claude CLI cleanup could not reap its child') from None


def _run(argv, payload, *, cwd, env, timeout, limit=_LIMIT):
    process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               cwd=cwd, env=env, start_new_session=True, shell=False)
    try:
        buffers, left = _exchange(process, payload, timeout, limit)
        code = process.wait(timeout=left)
        if code:
            raise ValueError('Claude CLI exited unsuccessfully; response content withheld')
        return json.loads(buffers['stdout']) if '--version' not in argv else buffers['stdout'].decode().strip()
    except subprocess.TimeoutExpired:
        raise ValueError('Claude CLI timed out') from None
    finally:
        try:
            _finish_child(process)
        finally:
            for stream in (process.stdin, process.stdout, process.stderr):
                stream.close()


class ClaudeCLITextModel:
    """Explicit optional backend; only public artifact-producing room calls."""
    def __init__(self, route, *, authorize):
        self.route = deepcopy(route)
        self.authorize = authorize
        self.executable = Path(route['executable'])
        if not self.executable.is_absolute() or self.executable != self.executable.resolve(strict=True):
            raise ValueError('Pin the resolved absolute Claude executable, not a mutable alias')
        self.config_dir = Path(route['config_dir']).resolve(strict=True)
        self.scratch_root = Path(route['scratch_root']).resolve(strict=True)
        if not self.config_dir.is_dir() or not self.scratch_root.is_dir():
            raise ValueError('Claude CLI needs existing native profile and scratch directories')
        if not re.fullmatch(r'[a-f0-9]{64}', route['sha256']) or not re.fullmatch(r'\d+\.\d+\.\d+', route['version']):
            raise ValueError('Claude CLI needs an exact binary SHA256 and version')
        self.tokens = _bounded_integer(route.get('max_output_tokens', 2048), 128, 8192, 'output tokens')
        self.timeout = _bounded_integer(route.get('timeout_seconds', 180), 1, 240, 'timeout')
        self.budget = route.get('max_budget_usd', 0.25)
        if type(self.budget) not in (int, float) or not math.isfinite(self.budget) or not 0 < self.budget <= 2:
            raise ValueError('Claude CLI needs a bounded positive cost estimate cap')
        if not re.fullmatch(r'[A-Za-z0-9._-]{1,160}', route.get('model', '')):
            raise ValueError('Claude CLI needs an explicit model selector (default is allowed)')

    def _admission(self, room_id, data_classification):
        if not isinstance(room_id, str) or not room_id or data_classification != 'public':
            raise ValueError('Claude CLI requires a pinned public room identity')
        value = self.authorize(room_id=room_id, data_classification=data_classification)
        if (not isinstance(value, dict) or value.get('workspace_public_opt_in') is not True
                or value.get('data_classification') != 'public'
                or value.get('room_id') != room_id
                or not isinstance(value.get('owner_profile_id'), str) or not value['owner_profile_id']):
            raise ValueError('Claude CLI requires trusted public room/workspace and native owner admission')
        return value

    def _pin(self):
        info = self.executable.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or info.st_uid not in (0, os.getuid())
                or not os.access(self.executable, os.X_OK) or info.st_size > 512 * _LIMIT):
            raise ValueError('Claude CLI executable ownership or permissions are not trusted')
        with self.executable.open('rb') as stream:
            hasher = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                hasher.update(chunk)
            digest = hasher.hexdigest()
        if digest != self.route['sha256']:
            raise ValueError('Claude CLI executable changed')

    def _base(self):
        return [str(self.executable), '--safe-mode', '--setting-sources', '',
                '--settings', json.dumps(_SETTINGS), '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}']

    def _execution_identity(self, workdir, env, admission, role):
        identity = self.identity(role)
        version = _run([str(self.executable), '--version'], b'', cwd=workdir, env=env, timeout=10, limit=16384)
        if version != self.route['version'] + ' (Claude Code)':
            raise ValueError('Claude CLI version differs from its exact pin')
        auth = _run([str(self.executable), 'auth', 'status', '--json'], b'', cwd=workdir, env=env, timeout=10, limit=16384)
        if (not isinstance(auth, dict) or auth.get('loggedIn') is not True or auth.get('authMethod') != 'claude.ai'
                or not isinstance(auth.get('configDirectory'), str)
                or Path(auth['configDirectory']).resolve() != self.config_dir):
            raise ValueError('Claude CLI native OAuth profile is unavailable or differs')
        auth_identity = {key: auth.get(key) for key in ('authMethod', 'configDirectory', 'email', 'orgId', 'orgName')}
        observed = {'owner_profile_id': admission['owner_profile_id'],
                    'native_auth_identity_sha256': hashlib.sha256(json.dumps(auth_identity, sort_keys=True).encode()).hexdigest()}
        return identity, observed

    def identity(self, role='room-worker'):
        if role not in ('room-worker', 'room-reviewer'):
            raise ValueError('Claude CLI supports only canonical room worker/reviewer souls')
        self._pin()
        from .models import soul
        return {'kind': 'cli_model', 'provider': 'claude_cli', 'executable_sha256': self.route['sha256'],
                'cli_version': self.route['version'], 'model_selector': self.route['model'],
                'os_owner_uid': os.getuid(),
                'profile_path_sha256': hashlib.sha256(str(self.config_dir).encode()).hexdigest(),
                'soul': role, 'soul_sha256': hashlib.sha256(soul(role).encode()).hexdigest(),
                'privacy_kernel': provider_privacy.code_identity(),
                'managed_policy': 'NATIVE_MANAGED_POLICY_STILL_APPLIES',
                'auth_status': 'UNPROBED', 'weights_identity': 'NOT_EXPOSED_BY_NATIVE_CLI'}

    def generate(self, alias, role, prompt, *, output_paths, output_shapes=None, room_id=None, data_classification='local-only', privacy_context=None):
        from .models import soul
        if role not in ('room-worker', 'room-reviewer') or not isinstance(prompt, str):
            raise ValueError('Claude CLI supports text-only canonical room souls')
        schema = artifact_schema(output_paths, output_shapes)
        if len(json.dumps(schema).encode()) > 32768:
            raise ValueError('Claude CLI output schema exceeds its byte limit')
        body = (prompt + ARTIFACT_INSTRUCTION).encode()
        if not body or len(body) > 128 * 1024:
            raise ValueError('Claude CLI prompt exceeds its input budget')
        if getattr(privacy_context, 'open_project', False) is True:
            # Project not in privacy mode: no public-room pin is needed. Presidio still filters the exchange
            # below, and credentials are still held.
            admission = {'owner_profile_id': 'native-os-owner:' + str(os.getuid()), 'mode': 'open'}
        else:
            admission = self._admission(room_id, data_classification)
        from .data_policy import assert_public_content
        assert_public_content(prompt)
        exchange = provider_privacy.prepare_exchange(privacy_context, room_id, soul(role) + ARTIFACT_INSTRUCTION,
                                     prompt + ARTIFACT_INSTRUCTION, schema, user_suffix=ARTIFACT_INSTRUCTION)
        body = exchange.user.encode()
        schema = exchange.schema
        if len(body) > 128 * 1024 or len(json.dumps(schema).encode()) > 32768:
            raise ValueError('Protected Claude CLI content exceeds its input budget')
        env = _environment(self.config_dir, self.tokens)
        start = time.monotonic()
        with tempfile.TemporaryDirectory(prefix='claude-text-', dir=self.scratch_root) as workdir:
            identity, observed_auth = self._execution_identity(workdir, env, admission, role)
            argv = self._base() + ['--print', '--output-format', 'json', '--tools', '', '--disable-slash-commands',
                   '--no-session-persistence', '--no-chrome', '--permission-mode', 'dontAsk',
                   '--permission-prompts', 'none', '--max-turns', '1', '--max-budget-usd', str(self.budget),
                   '--system-prompt', exchange.system,
                   '--json-schema', json.dumps(schema)]
            if self.route['model'] != 'default':
                argv.extend(['--model', self.route['model']])
            answer = _run(argv, body, cwd=workdir, env=env, timeout=self.timeout)
            self._pin()
        if not isinstance(answer, dict) or answer.get('is_error') is not False or answer.get('subtype') != 'success' or answer.get('permission_denials'):
            raise ValueError('Claude CLI did not return a successful structured result')
        models = answer.get('modelUsage')
        if not isinstance(models, dict) or not models or any(not isinstance(name, str) or len(name) > 160 for name in models):
            raise ValueError('Claude CLI did not identify the actual observed model')
        raw = json.dumps(answer['structured_output'], allow_nan=False) if 'structured_output' in answer else answer.get('result')
        raw = exchange.restore(raw)
        text, receipt = normalize_artifacts(raw, output_paths, output_shapes)
        reported_usage = answer.get('usage')
        usage = {}
        if isinstance(reported_usage, dict):
            keys = ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')
            usage = {key: value for key, value in reported_usage.items()
                     if key in keys and type(value) is int and value >= 0}
        return {'text': text, 'usage': usage, 'alias': alias, 'soul': role, 'model': ','.join(sorted(models)),
                'latency_ms': round((time.monotonic() - start) * 1000, 1), 'artifact_response': receipt,
                'cli_identity': identity, 'observed_auth': observed_auth, 'observed_models': sorted(models),
                'privacy_receipt': exchange.identity,
                'execution_mode': 'NATIVE_CLI_PRINT_TEXT_ONLY', 'cost_cap_kind': 'NATIVE_ESTIMATE_NOT_BILLING_GUARANTEE'}
