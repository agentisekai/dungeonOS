"""Offline syntax/lint checks precede acceptance; they do not establish correctness.

This file is also copied verbatim into the gate sandbox. Keep it Python 3.9+
compatible and standard-library-only. Generated artifacts are parsed, never run.
"""
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys

_MAX_FILE_BYTES = 256 * 1024
_EXTENSIONS = {'.py': 'python', '.json': 'json', '.js': 'javascript', '.mjs': 'javascript',
               '.cjs': 'javascript', '.ts': 'typescript', '.tsx': 'tsx', '.jsx': 'jsx'}
_LANGUAGES = {'py': 'python', 'python': 'python', 'python3': 'python', 'python2': 'python2',
              'json': 'json', 'js': 'javascript', 'javascript': 'javascript', 'node': 'javascript',
              'nodejs': 'javascript', 'ts': 'typescript', 'typescript': 'typescript', 'jsx': 'jsx', 'tsx': 'tsx'}
_PROFILES = {'auto', 'ruff', 'node_check', 'tsc'}


def _safe_path(root, value):
    if not isinstance(value, str) or not value.startswith('out/') or '\\' in value:
        raise ValueError('Preflight requires a declared local output path under out/')
    parts = value.split('/')
    if any(part in ('', '.', '..') for part in parts):
        raise ValueError('Unsafe preflight artifact path')
    base = Path(root).resolve()
    target = base
    for part in parts:
        target = target / part
        if target.is_symlink():
            raise ValueError('Symlinked preflight artifacts are prohibited')
    target.resolve().relative_to(base)
    return target


def _language(path, contract):
    suffix = _EXTENSIONS.get(PurePosixPath(path).suffix.lower())
    declared = contract.get('language', '').strip().lower()
    language = _LANGUAGES.get(declared, declared) if declared else suffix
    compatible = {('typescript', 'tsx'), ('javascript', 'jsx')}
    if suffix and language and language != suffix and (language, suffix) not in compatible:
        raise ValueError('Declared code language conflicts with its output extension: ' + path)
    return suffix or language


def build_policy(room):
    scoped = room.get('scope_io')
    if scoped and (not isinstance(scoped, dict) or not isinstance(scoped.get('outputs'), dict)):
        raise ValueError('Scoped preflight requires a declared local output map')
    outputs = list(scoped['outputs']) if scoped else room.get('outputs', [])
    contracts = room.get('output_contracts') or {}
    entries = []
    for path in outputs:
        _safe_path(Path.cwd(), path)
        contract = contracts.get(path) or {}
        language = _language(path, contract)
        profile = contract.get('lint_profile') or 'auto'
        if profile not in _PROFILES:
            raise ValueError('Unknown code lint profile: ' + str(profile))
        if not language and profile == 'auto':
            continue
        entries.append({'path': path, 'language': language or 'unspecified',
                        'language_version': contract.get('language_version') or '', 'lint_profile': profile})
        if contract.get('checker_version'):
            entries[-1]['checker_version'] = contract['checker_version']
    return {'outputs': entries}


def write_preflight(workspace, room):
    """Write pinned checker/policy files and return pre-acceptance guard commands."""
    room_id = room.get('id')
    if not isinstance(room_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', room_id):
        raise ValueError('Invalid preflight room ID')
    policy = build_policy(room)
    if not policy['outputs']:
        return []
    workspace = Path(workspace)
    script = 'guards/' + room_id + '-preflight.py'
    descriptor = 'sealed_eval/' + room_id + '-preflight.json'
    for folder in ('guards', 'sealed_eval'):
        (workspace / folder).mkdir(parents=True, exist_ok=True)
    (workspace / script).write_bytes(Path(__file__).read_bytes())
    (workspace / descriptor).write_text(json.dumps(policy), encoding='utf-8')
    return ['python3 -I ' + script + ' ' + descriptor]


def _python_version(required):
    if not required:
        return
    match = re.fullmatch(r'3\.(\d+)(?:\.(\d+))?', required)
    if not match:
        raise ValueError('Python requires an exact Python 3 version: 3.minor or 3.minor.patch; Python 2 is unsupported')
    expected = (3, int(match[1]))
    if tuple(sys.version_info[:2]) != expected:
        raise ValueError('Target Python ' + required + ' is unavailable; sandbox runtime is ' + '.'.join(map(str, sys.version_info[:3])))
    if match[2] is not None and sys.version_info[2] != int(match[2]):
        raise ValueError('Target Python patch version ' + required + ' is unavailable')


def _run_checker(tool, args, *, source=None):
    executable = shutil.which(tool)
    if not executable:
        raise ValueError('Missing deterministic checker: ' + tool + '; no installation attempted')
    env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8'}
    try:
        result = subprocess.run([executable] + args, capture_output=True, text=True, timeout=20, env=env, input=source, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError('Deterministic checker timed out: ' + tool) from None
    except OSError as error:
        raise ValueError('Deterministic checker unavailable: ' + tool + ': ' + str(error)) from error
    if result.stdout:
        print('PRE-GATE ' + tool + ' stdout:\n' + result.stdout[-8192:])
    if result.stderr:
        print('PRE-GATE ' + tool + ' stderr:\n' + result.stderr[-8192:])
    if result.returncode:
        raise ValueError('Deterministic checker rejected artifact: ' + tool)
    return result.stdout


def _reject_constant(value):
    raise ValueError('Nonstandard JSON constant: ' + value)


def _tool_version(tool, required):
    if not required:
        return
    if not re.fullmatch(r'\d+(?:\.\d+){0,2}', required):
        raise ValueError('Unsupported target version expression: ' + required)
    observed = _run_checker(tool, ['--version']).strip()
    match = re.fullmatch(r'(?:v|Version\s+|ruff\s+)?(\d+(?:\.\d+){1,2})', observed)
    if not match:
        raise ValueError('Cannot establish deterministic checker version: ' + tool)
    expected = tuple(int(p) for p in required.split('.'))
    actual = tuple(int(p) for p in match[1].split('.'))
    if actual[:len(expected)] != expected:
        raise ValueError('Target ' + tool + ' ' + required + ' is unavailable; installed version is ' + match[1])


def _python_syntax(path, raw, version):
    print('PRE-GATE Python runtime: ' + '.'.join(map(str, sys.version_info[:3])))
    _python_version(version)
    compile(raw, str(path), 'exec', dont_inherit=True)


def _json_syntax(path, raw, version):
    if version:
        raise ValueError('JSON version validation is unavailable; specify schema acceptance separately')
    json.loads(raw, parse_constant=_reject_constant)


def _javascript_syntax(path, raw, version):
    _tool_version('node', version)
    mode = 'commonjs' if path.suffix.lower() == '.cjs' else 'module'
    _run_checker('node', ['--check', '--input-type=' + mode], source=raw.decode('utf-8'))


def _typescript_syntax(path, raw, version):
    _tool_version('tsc', version)
    _tsc(path)


def _tsc(path):
    _run_checker('tsc', ['--noEmit', '--noResolve', '--skipLibCheck', '--jsx', 'preserve',
                         '--allowJs', '--checkJs', str(path)])


_SYNTAX_HANDLERS = {'python': _python_syntax, 'json': _json_syntax,
                    'javascript': _javascript_syntax, 'typescript': _typescript_syntax,
                    'tsx': _typescript_syntax, 'jsx': _typescript_syntax}


def _syntax(path, raw, language, version):
    handler = _SYNTAX_HANDLERS.get(language)
    if handler is None:
        raise ValueError('Missing deterministic language checker: ' + language)
    handler(path, raw, version)


def _checker_version(language, profile, required):
    if not required:
        return
    if profile == 'ruff':
        return _tool_version('ruff', required)
    if language == 'python':
        return _python_version(required)
    tool = {'javascript': 'node', 'typescript': 'tsc', 'tsx': 'tsc', 'jsx': 'tsc'}.get(language)
    if tool is None:
        raise ValueError('No external checker version can be established for ' + language)
    return _tool_version(tool, required)


def check_policy(policy, root):
    if not isinstance(policy, dict) or set(policy) != {'outputs'} or not isinstance(policy['outputs'], list):
        raise ValueError('Invalid preflight policy')
    for entry in policy['outputs']:
        path = _safe_path(root, entry['path'])
        if not path.is_file() or path.stat().st_size > _MAX_FILE_BYTES:
            raise ValueError('Missing artifact or artifact exceeds 256 KiB: ' + entry['path'])
        raw = path.read_bytes()
        if len(raw) > _MAX_FILE_BYTES:
            raise ValueError('Artifact exceeds 256 KiB: ' + entry['path'])
        language, profile = entry['language'], entry['lint_profile']
        if profile not in _PROFILES:
            raise ValueError('Unknown preflight lint profile')
        _syntax(path, raw, language, entry.get('language_version', ''))
        _checker_version(language, profile, entry.get('checker_version', ''))
        if profile == 'ruff':
            if language != 'python':
                raise ValueError('Ruff profile requires Python source')
            _run_checker('ruff', ['check', '--isolated', '--no-cache', '--output-format', 'concise', '--', str(path)])
        elif profile == 'node_check' and language != 'javascript':
            raise ValueError('node_check profile requires JavaScript source')
        elif profile == 'tsc' and language not in ('typescript', 'tsx', 'jsx'):
            raise ValueError('tsc profile requires TypeScript or JSX source')
        print('PRE-GATE PASS syntax/lint: ' + entry['path'])
    print('PRE-GATE Syntax/lint only; task correctness and dependency verification remain separate acceptance checks. JavaScript imports are parsed, not resolved.')


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    try:
        if len(args) != 1:
            raise ValueError('Expected one pinned preflight policy path')
        policy = Path(args[0])
        if policy.stat().st_size > 16384:
            raise ValueError('Preflight policy exceeds byte limit')
        check_policy(json.loads(policy.read_text(encoding='utf-8')), Path.cwd())
    except (ValueError, SyntaxError, OSError, KeyError, TypeError) as error:
        print('PRE-GATE HOLD: ' + str(error))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
