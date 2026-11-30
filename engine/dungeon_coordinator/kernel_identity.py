"""Bounded source identity for the configured kernel, with hot-process drift holds."""
import ast
import hashlib
from itertools import islice
import json
import marshal
from pathlib import Path
import sys
import threading
from types import CodeType, FunctionType, ModuleType

_REQUIRED = ('__init__.py', 'contracts.py', 'dispatcher.py', 'node_runner.py', 'gatekeeper.py', 'queue.py')
_SNAPSHOTS = {}
_LOCK = threading.RLock()
_MAX_FILES = 512
_MAX_BYTES = 8 * 1024 * 1024
_UNKNOWN = object()


def _trusted_path(path, package):
    if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(package):
        raise ValueError('Kernel source missing or outside configured package: ' + str(path))
    for ancestor in path.parents:
        if ancestor == package:
            break
        if ancestor.is_symlink():
            raise ValueError('Symlinked kernel source package is not trusted')
    return path.resolve()


def _sources(package):
    if package.is_symlink() or not package.is_dir():
        raise ValueError('Configured dsh source package is missing or symlinked')
    for name in _REQUIRED:
        _trusted_path(package / name, package)
    entries = list(islice(package.rglob('*'), 4097))
    if len(entries) > 4096 or any(path.is_symlink() for path in entries):
        raise ValueError('Kernel package is symlinked or exceeds its entry budget')
    paths = sorted(path for path in entries if path.suffix == '.py')
    if not 1 <= len(paths) <= _MAX_FILES:
        raise ValueError('Kernel source exceeds its file-count budget')
    sources, total = {}, 0
    for path in paths:
        path = _trusted_path(path, package)
        if path.stat().st_size > _MAX_BYTES:
            raise ValueError('Kernel source exceeds its byte budget')
        raw = path.read_bytes()
        total += len(raw)
        if total > _MAX_BYTES:
            raise ValueError('Kernel source exceeds its byte budget')
        sources[path.relative_to(package).as_posix()] = raw
    return sources


def _normalized(code):
    return code.replace(co_filename='', co_consts=tuple(_normalized(value) if isinstance(value, CodeType) else value
                                                       for value in code.co_consts))


def _code_tree(code):
    result = {_normalized(code)}
    for value in code.co_consts:
        if isinstance(value, CodeType):
            result.update(_code_tree(value))
    return result


def _functions(value):
    if isinstance(value, FunctionType):
        yield value
        wrapped = vars(value).get('__wrapped__')
        if isinstance(wrapped, FunctionType):
            yield wrapped
    if isinstance(value, (staticmethod, classmethod)):
        yield value.__func__
    if isinstance(value, property):
        yield from (function for function in (value.fget, value.fset, value.fdel) if function is not None)


def _literal(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError):
        return _UNKNOWN


def _literal_state(module, raw):
    tree, defaults = ast.parse(raw), {}
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            expected = _literal(statement.value)
            for target in statement.targets:
                if isinstance(target, ast.Name) and target.id.isupper() and expected is not _UNKNOWN:
                    actual = vars(module).get(target.id, _UNKNOWN)
                    if type(actual) is not type(expected) or actual != expected:
                        raise ValueError('Loaded kernel constant differs from source; restart the service')
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            values = tuple(_literal(value) for value in node.args.defaults)
            keywords = {arg.arg: _literal(value) for arg, value in zip(node.args.kwonlyargs, node.args.kw_defaults) if value is not None}
            if all(value is not _UNKNOWN for value in (*values, *keywords.values())):
                line = min([node.lineno, *[decorator.lineno for decorator in node.decorator_list]])
                defaults[node.name, line] = values, keywords
    return defaults


def _validate_function(function, path, expected, defaults):
    code = function.__code__
    if Path(code.co_filename).resolve() != path:
        return
    if _normalized(code) not in expected:
        raise ValueError('Loaded kernel code differs from source; restart the service')
    key = code.co_name, code.co_firstlineno
    if key in defaults and ((function.__defaults__ or ()), (function.__kwdefaults__ or {})) != defaults[key]:
        raise ValueError('Loaded kernel defaults differ from source; restart the service')


def _loaded_code(module, path, raw):
    try:
        compiled = compile(raw, str(path), 'exec', dont_inherit=True, optimize=sys.flags.optimize)
        defaults = _literal_state(module, raw)
    except (SyntaxError, RecursionError) as error:
        raise ValueError('Kernel source cannot be validated; restart with valid source') from error
    expected = _code_tree(compiled)
    values = list(vars(module).values())
    for value in tuple(values):
        if isinstance(value, type) and value.__module__ == module.__name__:
            values.extend(vars(value).values())
    for value in values:
        for function in _functions(value):
            _validate_function(function, path, expected, defaults)
    # A stale timestamp-valid pyc can contain old module-level defaults/constants.
    cached = getattr(module, '__cached__', None)
    if cached and Path(cached).is_file():
        if Path(cached).stat().st_size > _MAX_BYTES:
            raise ValueError('Kernel bytecode exceeds its bounded reader')
        try:
            cached_code = marshal.loads(Path(cached).read_bytes()[16:])
        except (EOFError, ValueError, TypeError) as error:
            raise ValueError('Kernel bytecode is invalid; restart with fresh bytecode') from error
        if not isinstance(cached_code, CodeType) or _normalized(cached_code) != _normalized(compiled):
            raise ValueError('Kernel bytecode differs from source; restart with fresh bytecode: ' + module.__name__)


def _loaded_origins(package, sources):
    loaded = [(name, module) for name, module in tuple(sys.modules.items()) if name == 'dsh' or name.startswith('dsh.')]
    if not loaded:
        raise ValueError('Kernel execution modules must be loaded from the configured source')
    for name, module in loaded:
        if not isinstance(module, ModuleType) or not getattr(module, '__file__', None):
            raise ValueError('Kernel module has no trusted source origin: ' + name)
        path = _trusted_path(Path(module.__file__), package)
        if path.suffix != '.py' or path.relative_to(package).as_posix() not in sources:
            raise ValueError('Kernel execution requires retained Python source: ' + name)
        for search in getattr(module, '__path__', []):
            if not Path(search).resolve().is_relative_to(package) or Path(search).is_symlink():
                raise ValueError('Kernel package search path escapes the configured source')
        _loaded_code(module, path, sources[path.relative_to(package).as_posix()])


def kernel_execution_identity(root):
    """Hash a conservative complete Python-source closure; never import/execute kernel code."""
    package = Path(root).resolve() / 'dsh'
    with _LOCK:
        sources = _sources(package)
        hashes = {name: hashlib.sha256(raw).hexdigest() for name, raw in sources.items()}
        previous = _SNAPSHOTS.get(str(package))
        if previous is not None and previous != hashes:
            raise ValueError('Kernel source changed in this process; restart the service before testing or use')
        _loaded_origins(package, sources)
        # Check a second read so edits during identity collection cannot be blessed.
        current = {name: hashlib.sha256(raw).hexdigest() for name, raw in _sources(package).items()}
        if current != hashes:
            raise ValueError('Kernel source changed during identity capture; restart the service')
        _SNAPSHOTS[str(package)] = hashes
        body = {'schema': 'dsh-source-v1', 'python': list(sys.version_info[:3]),
                'implementation': sys.implementation.name, 'cache_tag': sys.implementation.cache_tag,
                'optimization': sys.flags.optimize, 'sources': hashes}
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        return {**body, 'sha256': digest}
