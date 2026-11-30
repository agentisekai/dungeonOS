"""One lock library per level, with every version kept (setting shared_lock_library; default off).

Owner, 2026-11-29: "Scripts all move to a library, but could be bundled in and then called by any level";
"We keep old script versions. But run a check and test to try new versions."

What is here:

1. materialize_shared: a level's guards folder gets ONE copy of the lock library, named by its fingerprint
   (guards/locks_<first 16 hex of sha256>.py), and each room's guards/room_NN.py is a few-line stub that loads
   exactly that file, refuses it if one byte differs, and runs the room's locks as before.
2. keep: every library version a level was ever built with is kept under <runtime>/lock-library/<sha256>.py.
   A kept version is never overwritten and never deleted by the engine.
3. narrow_proof_shared: the part of a gate's proof key that is the same for every room of an admission, built
   from what a self-test really depends on instead of four whole engine files.
4. versions: read-only answer to "which library versions exist, and what was proven or run with which".
5. trial_lock_library: run an old and a new library over the files finished gates really judged, and the
   self-tests under the new library. No model, no service.

    python -m dungeon_coordinator.lock_library versions --runtime <runtime root> [--jobs]
    python -m dungeon_coordinator.lock_library trial <new library.py> --runtime <runtime root> --latest 5
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import types
import uuid

PACKAGE = Path(__file__).resolve().parent
# Raise this by hand when the way a probe is built or run changes in a way the code fingerprint below cannot
# see (for example a change in the kernel's sandbox command). Every kept proof is then made again.
PROBE_PROTOCOL = 'lock-probe-1'
LIBRARY_NAME = re.compile(r'locks_([0-9a-f]{16})\.py')
_ROOM_FILE = re.compile(r'(room_\d+)[-.]')  # same rule as worker.own_gate_file
_STUB_SHA = re.compile(r"^SHA256 = '([0-9a-f]{64})'$", re.MULTILINE)

_STUB = '''"""Gate stub. This level's one lock library sits beside this file under a name that carries its fingerprint.
The stub loads exactly that file, refuses it if one byte differs, and runs this room's locks."""
import hashlib
import sys
from pathlib import Path

LIBRARY = 'locks_{short}.py'
SHA256 = '{sha}'

path = Path(__file__).resolve().parent / LIBRARY
if path.is_symlink() or not path.is_file():
    sys.exit('GATE HOLD: lock library missing: ' + LIBRARY)
raw = path.read_bytes()
if hashlib.sha256(raw).hexdigest() != SHA256:
    sys.exit('GATE HOLD: lock library fingerprint mismatch: ' + LIBRARY)
locks = {{'__name__': 'lock_library', '__file__': str(path), '__package__': None}}
exec(compile(raw, str(path), 'exec'), locks)
locks['run_guard'](sys.argv[1], Path.cwd())
print('PASS independent declarative checks')
'''


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def stub_text(sha):
    if not re.fullmatch(r'[0-9a-f]{64}', sha):
        raise ValueError('Lock library fingerprint must be a full sha256')
    return _STUB.format(short=sha[:16], sha=sha)


def stub_fingerprint(guard_path):
    """The library fingerprint a stub is bound to; None when the file is not a stub (a full-copy guard)."""
    path = Path(guard_path)
    if not path.is_file() or path.stat().st_size > 4096:
        return None
    found = _STUB_SHA.search(path.read_text(encoding='utf-8', errors='replace'))
    return found.group(1) if found else None


# ---- the library in use and the kept versions --------------------------------------------------------------
_CURRENT = {}
_KEPT = set()
_HELPERS = {}


def current_library():
    """(bytes, sha256) of the engine's lock library file as it is on disk now."""
    source = PACKAGE / 'declarative_gates.py'
    stat = source.stat()
    stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
    if _CURRENT.get('stamp') != stamp:
        raw = source.read_bytes()
        _CURRENT.update(stamp=stamp, raw=raw, sha=_sha(raw))
    return _CURRENT['raw'], _CURRENT['sha']


def keep(runtime_root, raw):
    """Keep this library version under <runtime>/lock-library/<sha256>.py. Never overwrites: the file is put
    in place with a hard link, which fails if the name is taken."""
    sha = _sha(raw)
    folder = Path(runtime_root) / 'lock-library'
    target = folder / (sha + '.py')
    if (str(folder), sha) in _KEPT and target.is_file():
        return sha
    folder.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        fresh = folder / (sha + '.' + uuid.uuid4().hex + '.new')
        fresh.write_bytes(raw)
        fresh.chmod(0o444)
        try:
            os.link(fresh, target)
        except FileExistsError:
            pass  # another admission kept the same version first
        finally:
            fresh.unlink()
    if target.is_symlink() or target.stat().st_size != len(raw):
        raise ValueError('Kept lock library version is damaged: ' + sha)
    _KEPT.add((str(folder), sha))
    return sha


def _helper_files(sha, checks):
    """The files a lock needs beside the library (the diagram lock's renderer and linter), found by asking the
    library's own materialize_guard, so the list cannot drift from it. Asked once per set of lock kinds."""
    from . import declarative_gates
    key = (sha, frozenset(check['kind'] for check in checks))
    if key not in _HELPERS:
        with tempfile.TemporaryDirectory(prefix='lock-helpers-') as folder:
            target = Path(folder) / 'room_00.py'
            declarative_gates.materialize_guard(target, checks)
            _HELPERS[key] = {p.name: p.read_bytes() for p in sorted(Path(folder).iterdir()) if p != target}
        if len(_HELPERS) > 256:
            _HELPERS.pop(next(iter(_HELPERS)))
    return _HELPERS[key]


def materialize_shared(target, checks, runtime_root):
    """What declarative_gates.materialize_guard does for one room, with the library written once per level."""
    raw, sha = current_library()
    keep(runtime_root, raw)
    target = Path(target)
    library = target.with_name('locks_' + sha[:16] + '.py')
    if not library.exists():
        library.write_bytes(raw)
    elif library.is_symlink() or library.stat().st_size != len(raw):
        raise ValueError('Level lock library differs from the engine library: ' + library.name)
    target.write_text(stub_text(sha), encoding='utf-8')
    for name, data in _helper_files(sha, checks).items():
        target.with_name(name).write_bytes(data)
    return sha


def proof_note(config, workspace, room):
    """What a proof record and an admission's gate proof say about the library: {} with the setting off."""
    if config.get('shared_lock_library') is not True:
        return {}
    sha = stub_fingerprint(Path(workspace) / 'guards' / (room['id'] + '.py'))
    return {'lock_library': sha, 'probe_protocol': PROBE_PROTOCOL} if sha else {}


# ---- the proof key: what a self-test really depends on ------------------------------------------------------
def _module_names(tree):
    names = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[node.name] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name):
                        names[sub.id] = node
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            names[node.target.id] = node
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names[alias.asname or alias.name.split('.')[0]] = node
    return names


def _closure(module, wanted, found, files):
    """Add to `found` the definitions `wanted` names in one engine module, and everything those definitions
    use that is defined in the engine: other functions and constants of the module, methods reached through
    `self`, and names imported from other engine modules (followed into those modules). The lock library is
    not followed: it is in the key whole."""
    path = PACKAGE / (module.replace('.', '/') + '.py')
    if not path.is_file():
        found[(module, '<missing>')] = ''
        return
    files.add(path)
    tree = ast.parse(path.read_text(encoding='utf-8'))
    names = _module_names(tree)
    queue = list(wanted)

    def imported(node, name):
        if not isinstance(node, ast.ImportFrom) or node.level != 1 or not node.module:
            return  # the kernel or the standard library: outside the engine package
        if node.module == 'declarative_gates':
            return
        for alias in node.names:
            if (alias.asname or alias.name) == name:
                _closure(node.module, [alias.name], found, files)

    while queue:
        name = queue.pop()
        if (module, name) in found:
            continue
        owner, _, method = name.partition('.')
        node = names.get(owner)
        if method:
            node = next((item for item in getattr(node, 'body', []) if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                         and item.name == method), None) if isinstance(node, ast.ClassDef) else None
        if node is None:
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            found[(module, name)] = 'import'
            imported(node, name)
            continue
        found[(module, name)] = ast.dump(node)
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name):
                queue.append(sub.id)
            elif isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and sub.value.id == 'self' and method:
                queue.append(owner + '.' + sub.attr)
            elif isinstance(sub, ast.ImportFrom):  # an import inside the function body
                for alias in sub.names:
                    imported(sub, alias.asname or alias.name)


_PROBE_CODE = {}


def _stamps(paths):
    return tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) if p.is_file() else (str(p), 0, 0) for p in paths)


def probe_code_fingerprint():
    """Fingerprint of ONLY the engine code that builds and runs a gate self-test.

    - designer.py: DungeonDesigner._prove_now and what it uses (found by reading the code, see _closure);
    - worker.py: own_gate_file (which files a probe is handed), reached through that same reading;
    - sandbox.py whole, the engine modules it imports whole, and the kernel file that builds the docker
      command: the way a probe is run cannot be split safely by name (it is reached through an object).
    Functions are compared as syntax, so a comment or a blank line is not a change. An edit anywhere else in
    designer.py or worker.py does not change this fingerprint."""
    kept = _PROBE_CODE.get('paths')
    if kept is not None and _stamps(kept) == _PROBE_CODE['stamps']:
        return _PROBE_CODE['value']
    whole = [PACKAGE / 'sandbox.py']
    for node in ast.walk(ast.parse(whole[0].read_text(encoding='utf-8'))):
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
            extra = PACKAGE / (node.module.replace('.', '/') + '.py')
            if extra not in whole:
                whole.append(extra)
    try:
        import dsh.node_runner as node_runner
        whole.append(Path(node_runner.__file__))
    except ImportError:
        pass
    found, files = {}, set()
    _closure('designer', ['DungeonDesigner._prove_now'], found, files)
    if ('designer', 'DungeonDesigner._prove_now') not in found:
        raise ValueError('The gate self-test code was not found; the proof key cannot be built')
    digest = hashlib.sha256(PROBE_PROTOCOL.encode())
    for (module, name), dump in sorted(found.items()):
        digest.update(b'\0def:' + module.encode() + b':' + name.encode() + b'\0' + dump.encode())
    for path in whole:
        digest.update(b'\0file:' + path.name.encode() + b'\0' + (path.read_bytes() if path.is_file() else b'<absent>'))
    paths = sorted(set(whole) | files)
    _PROBE_CODE.update(paths=paths, stamps=_stamps(paths), value=digest.hexdigest(),
                       parts=sorted(module + ':' + name for module, name in found), files=[p.name for p in whole])
    return _PROBE_CODE['value']


def shared_helpers(workspace):
    """The files in a level's guards folder that every gate of the level is handed: not named for one room."""
    return sorted(p for p in (Path(workspace) / 'guards').iterdir() if p.is_file() and _ROOM_FILE.match(p.name) is None)


def narrow_proof_shared(designer, workspace):
    """The part of a proof key shared by every room of one admission, with the shared library on.

    The level's library and any helper beside it (by content), the engine library that makes the samples, the
    probe code fingerprint, how the probe is run (one command or five, the sandbox limits) and the sandbox
    image by its id. The room's own stub, spec and extra locks are added per room by _proof_key."""
    from . import runtime_identity
    config = designer.service.config
    digest = hashlib.sha256(b'narrow\0' + PROBE_PROTOCOL.encode())
    for path in shared_helpers(workspace):
        digest.update(b'\0helper:' + path.name.encode() + b'\0' + path.read_bytes())
    digest.update(b'\0sample-maker\0' + current_library()[1].encode())
    digest.update(b'\0probe-code\0' + probe_code_fingerprint().encode())
    backend = getattr(getattr(designer.service, 'runner', None), 'backend', None)
    how = {'fast_gates': config.get('fast_gates') is True, 'standing_rooms': getattr(backend, 'hot_rooms', None) is not None,
           **{name: str(getattr(backend, name, None)) for name in ('memory_max', 'cpus', 'pids_limit', 'max_output_bytes')}}
    digest.update(b'\0run\0' + json.dumps(how, sort_keys=True).encode())
    seen = getattr(designer, '_sandbox_seen', None)
    if seen is None or time.monotonic() - seen[0] > 20:
        seen = designer._sandbox_seen = (time.monotonic(), json.dumps(runtime_identity.docker_identity(config), sort_keys=True).encode())
    digest.update(b'\0sandbox\0' + seen[1])
    return digest.digest()


# ---- which versions exist, and what was proven or run with which --------------------------------------------
def _library_of(gate_hashes):
    """(sha256, layout) of the lock library behind one room's admitted gate files."""
    for key, value in (gate_hashes or {}).items():
        if LIBRARY_NAME.fullmatch(key.rpartition('/')[2]):
            return value, 'shared'
    for key, value in (gate_hashes or {}).items():
        room, _, name = key.partition(':')
        if name == 'guards/' + room + '.py':
            return value, 'copy per room'  # before the shared library a room's guard WAS the library, whole
    return None, None


_READ_ONCE = {}


def versions(runtime_root, *, jobs=False):
    """Read-only. Which lock library versions exist, and which saved rooms' test reports, kept gate proofs and
    (with jobs=True) finished runs were made with which. Reads files only; changes nothing."""
    root = Path(runtime_root)
    current = current_library()[1]
    rows = {}

    def row(sha):
        return rows.setdefault(sha, {'sha256': sha, 'kept': False, 'current': sha == current, 'kept_proofs': 0,
                                     'tested_rooms': 0, 'levels': {}, 'layouts': []})

    row(current)
    for path in sorted((root / 'lock-library').glob('*.py')) if (root / 'lock-library').is_dir() else []:
        if re.fullmatch(r'[0-9a-f]{64}', path.stem):
            row(path.stem).update(kept=True, bytes=path.stat().st_size,
                                  kept_since=time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(path.stat().st_mtime)))
    unrecorded = 0
    proofs = root / 'designer' / 'gate-proofs'
    for path in proofs.glob('*.json') if proofs.is_dir() else []:
        sha = _READ_ONCE.get(str(path), 0)
        if sha == 0:
            try:
                sha = _READ_ONCE[str(path)] = json.loads(path.read_text()).get('lock_library')
            except (ValueError, OSError):
                continue
        if sha:
            row(sha)['kept_proofs'] += 1
        else:
            unrecorded += 1
    reports = 0
    for path in (root / 'requests').glob('req_*/room-reports/*.json') if (root / 'requests').is_dir() else []:
        seen = _READ_ONCE.get(str(path))  # a saved report never changes: read it once per process
        if seen is None:
            try:
                report = json.loads(path.read_text())
            except (ValueError, OSError):
                continue
            seen = _READ_ONCE[str(path)] = (*_library_of(report.get('gate_hashes')),
                                            {key: report.get(key) for key in ('board_id', 'room_id', 'version_id', 'report_id', 'job_id')})
        sha, layout, report = seen
        if not sha:
            continue
        reports += 1
        entry = row(sha)
        entry['tested_rooms'] += 1
        if layout not in entry['layouts']:
            entry['layouts'].append(layout)
        rooms = entry['levels'].setdefault(str(report.get('board_id')), {})
        rooms[str(report.get('room_id'))] = {'version_id': report.get('version_id'), 'report_id': report.get('report_id'),
                                             'job_id': report.get('job_id')}
    result = {'runtime_root': str(root), 'current': current, 'versions': sorted(rows.values(), key=lambda r: (not r['current'], r['sha256'])),
              'test_reports_read': reports, 'kept_proofs_without_a_library_record': unrecorded}
    if jobs:
        runs = {}
        for job in sorted((root / 'jobs').iterdir()) if (root / 'jobs').is_dir() else []:
            receipt = next(iter(sorted(job.glob('room_*/*/gate-receipt.json'))), None)  # one level, one library
            if receipt is None:
                continue
            try:
                sha, layout = _library_of(json.loads(receipt.read_text()).get('gate_hashes'))
            except (ValueError, OSError):
                continue
            if sha:
                runs.setdefault(sha, []).append(job.name)
                row(sha)
        result['runs'] = runs
        result['versions'] = sorted(rows.values(), key=lambda r: (not r['current'], r['sha256']))
    return result


# ---- trial of a new library version ------------------------------------------------------------------------
class _TimedOut(BaseException):
    pass


def load_library(path):
    """A lock library file as a module of its own, beside the engine's (never instead of it)."""
    raw = Path(path).read_bytes()
    sha = _sha(raw)
    module = types.ModuleType('dungeon_coordinator._locks_' + sha[:16])
    module.__file__ = str(path)
    module.__package__ = 'dungeon_coordinator'  # the sample makers import the diagram renderer from the engine
    exec(compile(raw, str(path), 'exec'), module.__dict__)
    module.LOCK_LIBRARY_SHA256 = sha
    return module


def _timed(seconds, call):
    import signal
    import threading
    if threading.current_thread() is not threading.main_thread() or not hasattr(signal, 'setitimer'):
        return call()

    def stop(_signum, _frame):
        raise _TimedOut()
    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        return call()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def judge(library, work, spec):
    """One gate's verdict under one library, on the files in `work`: (open?, message). What the sealed guard
    does, called directly: any error keeps the gate shut, as a non-zero exit does in the sealed room."""
    def run():
        if hasattr(library, 'run_guard'):
            library.run_guard(str(spec), Path(work))
        else:  # a library from before extra locks
            checks = json.loads(Path(spec).read_text())
            library.check_files(library.validate_checks(checks, [c['path'] for c in checks]), Path(work))
    try:
        _timed(10, run)
        return True, ''
    except _TimedOut:
        return False, 'timed out after 10 s'
    except Exception as error:  # noqa: BLE001 - every error is a shut gate
        return False, (type(error).__name__ + ': ' + str(error))[:300]


def which_lock(library, work, spec):
    """The first lock that refuses, tried one at a time: {'lock', 'kind', 'path', 'message'}; None if none does."""
    try:
        checks = json.loads(Path(spec).read_text())
    except (ValueError, OSError) as error:
        return {'lock': 'spec', 'message': str(error)[:300]}
    for index, check in enumerate(checks):
        try:
            _timed(10, lambda: library.check_files([check], Path(work)))
        except _TimedOut:
            return {'lock': f'main lock {index}', 'kind': check.get('kind'), 'path': check.get('path'), 'message': 'timed out'}
        except Exception as error:  # noqa: BLE001
            return {'lock': f'main lock {index}', 'kind': check.get('kind'), 'path': check.get('path'), 'message': str(error)[:300]}
    extra = Path(str(spec)[:-len('.json')] + '.constraints.json')
    if extra.is_file() and hasattr(library, 'check_constraints'):
        try:
            rules = json.loads(extra.read_text())['constraints']
        except (ValueError, KeyError, OSError) as error:
            return {'lock': 'extra locks file', 'message': str(error)[:300]}
        for rule in rules:
            try:
                _timed(10, lambda: library.check_constraints([rule], Path(work)))
            except _TimedOut:
                return {'lock': 'extra lock ' + str(rule.get('id')), 'kind': rule.get('check', {}).get('kind'), 'message': 'timed out'}
            except Exception as error:  # noqa: BLE001
                return {'lock': 'extra lock ' + str(rule.get('id')), 'kind': rule.get('check', {}).get('kind'),
                        'path': rule.get('check', {}).get('path'), 'message': str(error)[:300]}
    return None


def recorded_gates(runtime_root, jobs=None, latest=None):
    """Every gate step finished jobs kept: the folder the gate judged, the room's spec and the receipt."""
    folder = Path(runtime_root) / 'jobs'
    names = list(jobs) if jobs else sorted((p.name for p in folder.iterdir() if p.is_dir()),
                                           key=lambda n: (folder / n).stat().st_mtime, reverse=True)
    if latest and not jobs:
        names = names[:latest]
    for job in names:
        for work in sorted((folder / job).glob('room_*/*/gate/work')):
            attempt = work.parent.parent
            room = attempt.parent.name
            spec = work / 'sealed_eval' / (room + '.json')
            receipt = attempt / 'gate-receipt.json'
            if spec.is_file() and receipt.is_file():
                yield {'job': job, 'room': room, 'attempt': attempt.name, 'work': work, 'spec': spec, 'receipt': receipt}


def _recorded_library(work, room):
    """The library file that judged a recorded gate: the level's shared library, or the room's full-copy guard."""
    shared = sorted(p for p in (work / 'guards').glob('locks_*.py') if LIBRARY_NAME.fullmatch(p.name))
    if shared:
        return shared[0]
    guard = work / 'guards' / (room + '.py')
    return guard if guard.is_file() and stub_fingerprint(guard) is None else None


def _copy_files(source, dest, keep_file):
    for path in sorted(source.rglob('*')):
        rel = path.relative_to(source)
        if path.is_file() and not path.is_symlink() and keep_file(rel):
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            (dest / rel).write_bytes(path.read_bytes())


def _docker_verdict(backend, gate, library_raw, recorded):
    """One recorded gate in a fresh sealed room. recorded=True: its own guard files as kept. Otherwise a stub
    and `library_raw` take their place (helper files are kept as recorded)."""
    with tempfile.TemporaryDirectory(prefix='lock-trial-') as cage:
        work = Path(cage) / 'work'
        room = gate['room']
        own = lambda rel: _ROOM_FILE.match(rel.name) is None or _ROOM_FILE.match(rel.name).group(1) == room
        if recorded:
            _copy_files(gate['work'], work, lambda rel: rel.parts[0] not in ('guards', 'sealed_eval') or own(rel))
        else:
            _copy_files(gate['work'], work, lambda rel: (rel.parts[0] != 'guards' or (_ROOM_FILE.match(rel.name) is None
                        and not LIBRARY_NAME.fullmatch(rel.name))) and (rel.parts[0] != 'sealed_eval' or own(rel)))
            sha = _sha(library_raw)
            (work / 'guards').mkdir(parents=True, exist_ok=True)
            (work / 'guards' / ('locks_' + sha[:16] + '.py')).write_bytes(library_raw)
            (work / 'guards' / (room + '.py')).write_text(stub_text(sha))
        proc = backend.check_once(room_dir=Path(cage), worker_cmd=['python3', '-I', 'guards/' + room + '.py', 'sealed_eval/' + room + '.json'], timeout_sec=30)
        return proc.returncode == 0, ((proc.stderr or proc.stdout).strip().splitlines() or [''])[-1][:300]


def _probes(library, checks, constraints_bundle, *, backend=None):
    """The designer's real self-test (DungeonDesigner._prove_now) for one gate instruction, with the samples
    made by `library` and the guard being `library`. Returns {'pass': bool, 'detail': ..., 'exit_codes': [...]}.
    backend None: the guard is called directly; otherwise each probe runs in a sealed room through `backend`."""
    from . import designer as designer_module
    codes = []
    with tempfile.TemporaryDirectory(prefix='lock-trial-probe-') as tmp:
        tmp = Path(tmp)
        workspace = tmp / 'ws'
        (workspace / 'guards').mkdir(parents=True)
        (workspace / 'sealed_eval').mkdir()
        (workspace / 'sealed_eval' / 'room_01.json').write_text(json.dumps(checks))
        if constraints_bundle is not None:
            (workspace / 'sealed_eval' / 'room_01.constraints.json').write_text(json.dumps(constraints_bundle))
        if backend is None:
            class Direct:
                @staticmethod
                def check_once(room_dir, worker_cmd, timeout_sec=15):
                    opened, message = judge(library, Path(room_dir) / 'work', Path(room_dir) / 'work' / worker_cmd[-1])
                    codes.append(0 if opened else 1)
                    return subprocess.CompletedProcess(worker_cmd, 0 if opened else 1, '', message)
            runner = Direct
        else:
            raw = Path(library.__file__).read_bytes()
            (workspace / 'guards' / ('locks_' + _sha(raw)[:16] + '.py')).write_bytes(raw)
            (workspace / 'guards' / 'room_01.py').write_text(stub_text(_sha(raw)))
            for name, data in _helper_files_of(library, checks).items():
                (workspace / 'guards' / name).write_bytes(data)

            class Sealed:
                @staticmethod
                def check_once(room_dir, worker_cmd, timeout_sec=15):
                    proc = backend.check_once(room_dir=room_dir, worker_cmd=worker_cmd, timeout_sec=timeout_sec)
                    codes.append(proc.returncode)
                    return proc
            runner = Sealed
        room = {'id': 'room_01', 'checks': checks, 'constraints': (constraints_bundle or {}).get('constraints')}
        fake = types.SimpleNamespace(root=tmp / 'rt', service=types.SimpleNamespace(
            config={'fast_gates': True}, runner=types.SimpleNamespace(backend=runner)))
        # the samples come from the functions designer.py took from the engine library: lend it this library's
        swapped = {name: value for name, value in vars(designer_module).items()
                   if callable(value) and getattr(value, '__module__', None) == 'dungeon_coordinator.declarative_gates'}
        missing = [name for name in swapped if not hasattr(library, name)]
        if missing:
            return {'pass': None, 'detail': 'this library has no ' + ', '.join(sorted(missing)) + '; the self-test cannot be built', 'exit_codes': []}
        try:
            for name in swapped:
                setattr(designer_module, name, getattr(library, name))
            records = designer_module.DungeonDesigner._prove_now(fake, workspace, room)['probes']
            return {'pass': True, 'detail': ' '.join(f"{r['probe']}={r['exit_code']}" for r in records), 'exit_codes': codes}
        except Exception as error:  # noqa: BLE001 - a self-test that cannot be built or does not hold
            return {'pass': False, 'detail': (type(error).__name__ + ': ' + str(error))[:300], 'exit_codes': codes}
        finally:
            for name, value in swapped.items():
                setattr(designer_module, name, value)


def _helper_files_of(library, checks):
    with tempfile.TemporaryDirectory(prefix='lock-helpers-') as folder:
        target = Path(folder) / 'room_00.py'
        if not any(c.get('kind') == 'archify_html_matches_spec' for c in checks):
            return {}
        from . import declarative_gates
        declarative_gates.materialize_guard(target, checks)
        return {p.name: p.read_bytes() for p in Path(folder).iterdir() if p != target}


def trial_lock_library(new_library_path, runtime_root=None, *, jobs=None, latest=None, workspaces=(), docker=False,
                       image=None, probes=True, limit=None):
    """Try a new lock library version against what finished gates really judged. No model, no service.

    For every gate step of the chosen finished jobs (the spec, the inputs and the outputs each gate judged are
    kept under <runtime>/jobs/<job>/room_NN/<attempt>/gate/work/) the library that judged it then and the NEW
    library are run on the same files: same verdict, or changed (which lock, what it said). For every distinct
    gate instruction (also those of `workspaces`: admitted level folders, which have specs but no outputs) the
    designer's self-test is run under the new library.

    By default the libraries are called directly, in this process, reading the recorded folders in place:
    nothing is copied and nothing is written under the runtime. docker=True runs every verdict and probe in a
    fresh sealed room instead (slow; the faithful path, and the only one that uses a diagram lock's recorded
    helper files). Returns a summary dict; render() makes it readable. File contents are not in the summary."""
    new_path = Path(new_library_path)
    new_raw = new_path.read_bytes()
    new = load_library(new_path)
    backend = None
    if docker:
        from .sandbox import HardenedDockerBackend
        backend = HardenedDockerBackend(image=image or 'dungeon-os-room:local')
    old_libraries, counts = {}, {'same': 0, 'changed': 0, 'no_old_library': 0, 'replay_differs_from_record': 0}
    changed, differs, instructions, used = [], [], {}, {}
    started = time.perf_counter()
    gates = 0
    for gate in (recorded_gates(runtime_root, jobs, latest) if runtime_root else []):
        if limit and gates >= limit:
            break
        gates += 1
        spec_raw = gate['spec'].read_bytes()
        extra_path = Path(str(gate['spec'])[:-len('.json')] + '.constraints.json')
        extra_raw = extra_path.read_bytes() if extra_path.is_file() else None
        mark = _sha(spec_raw + b'\0' + (extra_raw or b'<none>'))
        instructions.setdefault(mark, {'spec': spec_raw, 'extra': extra_raw, 'seen': 0,
                                       'example': f"{gate['job']}/{gate['room']}/{gate['attempt']}"})['seen'] += 1
        source = _recorded_library(gate['work'], gate['room'])
        if source is None:
            counts['no_old_library'] += 1
            continue
        old_sha = _sha(source.read_bytes())
        if old_sha not in old_libraries:
            try:
                old_libraries[old_sha] = load_library(source)
            except Exception as error:  # noqa: BLE001 - a guard from an older engine that is not a lock library
                old_libraries[old_sha] = (type(error).__name__ + ': ' + str(error))[:200]
        old = old_libraries[old_sha]
        used[old_sha] = used.get(old_sha, 0) + 1
        if isinstance(old, str):
            counts['no_old_library'] += 1
            continue
        if docker:
            was = _docker_verdict(backend, gate, None, True)
            now = _docker_verdict(backend, gate, new_raw, False)
        else:
            was, now = judge(old, gate['work'], gate['spec']), judge(new, gate['work'], gate['spec'])
        try:
            receipt = json.loads(gate['receipt'].read_text())
        except (ValueError, OSError):
            receipt = {}
        handle = {'job': gate['job'], 'room': gate['room'], 'attempt': gate['attempt'], 'files': str(gate['work'])}
        held_before = 'PRE-GATE HOLD' in (receipt.get('stdout') or '')
        if type(receipt.get('exit_code')) is int and not held_before and (receipt['exit_code'] == 0) != was[0]:
            counts['replay_differs_from_record'] += 1
            differs.append({**handle, 'recorded_exit_code': receipt['exit_code'], 'replayed_open': was[0], 'message': was[1]})
        if was[0] == now[0]:
            counts['same'] += 1
            continue
        counts['changed'] += 1
        entry = {**handle, 'change': 'was open, now shut' if was[0] else 'was shut, NOW OPEN',
                 'recorded_exit_code': receipt.get('exit_code'), 'old_library': old_sha,
                 'spec': json.loads(spec_raw), 'extra_locks': json.loads(extra_raw)['constraints'] if extra_raw else None,
                 'old': {'open': was[0], 'message': was[1]}, 'new': {'open': now[0], 'message': now[1]}}
        if not docker:
            entry['old']['refused_by'] = which_lock(old, gate['work'], gate['spec'])
            entry['new']['refused_by'] = which_lock(new, gate['work'], gate['spec'])
        changed.append(entry)
    verdict_seconds = time.perf_counter() - started
    for workspace in workspaces:
        workspace = Path(workspace)
        for spec in sorted((workspace / 'sealed_eval').glob('room_*.json')):
            if not re.fullmatch(r'room_\d+\.json', spec.name):
                continue
            extra_path = spec.with_name(spec.name[:-len('.json')] + '.constraints.json')
            extra_raw = extra_path.read_bytes() if extra_path.is_file() else None
            mark = _sha(spec.read_bytes() + b'\0' + (extra_raw or b'<none>'))
            instructions.setdefault(mark, {'spec': spec.read_bytes(), 'extra': extra_raw, 'seen': 0,
                                           'example': str(workspace) + '/' + spec.stem})['seen'] += 1
    probe_counts = {'hold': 0, 'fail': 0, 'cannot_build': 0}
    probe_failures = []
    started = time.perf_counter()
    if probes:
        for mark, item in sorted(instructions.items()):
            checks = json.loads(item['spec'])
            bundle = json.loads(item['extra']) if item['extra'] else None
            result = _probes(new, checks, bundle, backend=backend)
            key = 'hold' if result['pass'] else 'cannot_build' if result['pass'] is None else 'fail'
            probe_counts[key] += 1
            if not result['pass']:
                probe_failures.append({'instruction': mark[:16], 'gates_using_it': item['seen'], 'example': item['example'],
                                       'spec': checks, 'extra_locks': bundle['constraints'] if bundle else None,
                                       'detail': result['detail'], 'exit_codes_in_probe_order': result['exit_codes']})
    probe_seconds = time.perf_counter() - started
    return {'new_library': {'path': str(new_path), 'sha256': _sha(new_raw)},
            'old_libraries': {sha: {'gates': count, 'readable': not isinstance(old_libraries[sha], str),
                                    **({'problem': old_libraries[sha]} if isinstance(old_libraries[sha], str) else {})}
                              for sha, count in sorted(used.items())},
            'how': 'each gate in a fresh sealed room (docker)' if docker else 'libraries called directly on the recorded folders (no docker)',
            'gates': gates, 'verdicts': counts, 'verdict_seconds': round(verdict_seconds, 3),
            'gates_per_second': round(gates / verdict_seconds, 1) if gates and verdict_seconds > 0 else None,
            'distinct_gate_instructions': len(instructions), 'self_tests_under_new_library': probe_counts if probes else 'not run',
            'self_test_seconds': round(probe_seconds, 3), 'changed_verdicts': changed, 'self_test_failures': probe_failures,
            'replay_differs_from_record': differs[:50]}


def render(summary):
    """The trial summary as plain text for a reviewer."""
    v = summary['verdicts']
    lines = ['Lock library trial',
             'new library: ' + summary['new_library']['sha256'] + '  (' + summary['new_library']['path'] + ')',
             'how: ' + summary['how'],
             f"gates replayed: {summary['gates']} in {summary['verdict_seconds']} s ({summary['gates_per_second']} gates a second)",
             f"  same verdict: {v['same']}   changed: {v['changed']}   no readable old library: {v['no_old_library']}"
             f"   old library replay differs from the recorded verdict: {v['replay_differs_from_record']}",
             f"distinct gate instructions: {summary['distinct_gate_instructions']}; self-tests under the new library: "
             f"{summary['self_tests_under_new_library']} in {summary['self_test_seconds']} s"]
    for sha, info in summary['old_libraries'].items():
        lines.append(f"  old library {sha[:16]}: {info['gates']} gates" + ('' if info['readable'] else '  NOT READABLE: ' + info.get('problem', '')))
    for item in summary['changed_verdicts']:
        lines.append('')
        lines.append(f"CHANGED ({item['change']}): {item['job']} {item['room']} attempt {item['attempt']}")
        lines.append('  files: ' + item['files'])
        lines.append('  spec: ' + json.dumps(item['spec'])[:600])
        if item['extra_locks']:
            lines.append('  extra locks: ' + json.dumps(item['extra_locks'])[:600])
        for side in ('old', 'new'):
            by = item[side].get('refused_by')
            lines.append(f"  {side}: {'open' if item[side]['open'] else 'shut'}"
                         + (f" by {by['lock']} ({by.get('kind')}): {by.get('message')}" if by else (' ' + item[side]['message'] if item[side]['message'] else '')))
    for item in summary['self_test_failures']:
        lines.append('')
        lines.append(f"SELF-TEST DOES NOT HOLD under the new library: instruction {item['instruction']} (used by {item['gates_using_it']} gates; e.g. {item['example']})")
        lines.append('  spec: ' + json.dumps(item['spec'])[:600])
        lines.append('  ' + str(item['detail']) + '  exit codes in probe order: ' + str(item['exit_codes_in_probe_order']))
    return '\n'.join(lines)


def _main(argv):
    import argparse
    parser = argparse.ArgumentParser(prog='python -m dungeon_coordinator.lock_library')
    sub = parser.add_subparsers(dest='what', required=True)
    listing = sub.add_parser('versions', help='which lock library versions exist and what was made with which')
    listing.add_argument('--runtime', required=True)
    listing.add_argument('--jobs', action='store_true', help='also say which finished runs used which version')
    trial = sub.add_parser('trial', help='try a new lock library on what finished gates really judged')
    trial.add_argument('library')
    trial.add_argument('--runtime')
    trial.add_argument('--job', action='append', help='a finished job id (repeatable)')
    trial.add_argument('--latest', type=int, help='the N most recent finished jobs')
    trial.add_argument('--workspace', action='append', default=[], help='an admitted level folder (self-tests only)')
    trial.add_argument('--docker', action='store_true', help='every verdict and probe in a fresh sealed room')
    trial.add_argument('--image')
    trial.add_argument('--limit', type=int)
    trial.add_argument('--no-probes', action='store_true')
    trial.add_argument('--json', help='also write the full summary to this file')
    args = parser.parse_args(argv)
    if args.what == 'versions':
        print(json.dumps(versions(args.runtime, jobs=args.jobs), indent=1))
        return 0
    summary = trial_lock_library(args.library, args.runtime, jobs=args.job, latest=args.latest, workspaces=args.workspace,
                                 docker=args.docker, image=args.image, probes=not args.no_probes, limit=args.limit)
    if args.json:
        Path(args.json).write_text(json.dumps(summary, indent=1))
    print(render(summary))
    return 1 if summary['verdicts']['changed'] or summary['self_test_failures'] else 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))
