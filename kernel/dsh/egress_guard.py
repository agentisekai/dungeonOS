"""Host-owned default-local egress and reversible local PII custody (stdlib only)."""
from collections.abc import Mapping
from dataclasses import dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat

MAX_INPUT_BYTES = 128 * 1024
MAX_OUTPUT_BYTES = 256 * 1024
MAX_SPANS = 256
MAX_EDITS = 1024
MAX_VAULT_BYTES = 256 * 1024
PREFIX = '[[DPII'
_HANDLE = re.compile(r'\[\[DPII:([a-f0-9]{32}):([1-9][0-9]{0,2})\]\]')
_SECRET = re.compile(r'BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|\b(?:sk-[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{24,}|AKIA[A-Z0-9]{16}|xox[baprs]-[A-Za-z0-9-]{16,})\b|(?i:authorization\s*:\s*bearer\s+\S{16,})')


class EgressError(ValueError):
    """Content-free error codes; never include source text or detector errors."""
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class EgressPolicy:
    deployment: bool = False
    workspace: bool = False
    module: bool = False
    run: bool = False

    def external_allowed(self):
        values = (self.deployment, self.workspace, self.module, self.run)
        if any(type(value) is not bool for value in values):
            raise EgressError('INVALID_POLICY')
        return all(values)


@dataclass(frozen=True)
class VaultReceipt:
    vault_id: str
    sha256: str
    scope_sha256: str
    root_sha256: str


@dataclass(frozen=True)
class PreparedEgress:
    payload: object = field(repr=False)
    receipt: object = None


def _size(text):
    failed = False
    try:
        size = len(text.encode())
    except UnicodeError:
        failed = True
    if failed:
        raise EgressError('INVALID_TEXT')
    return size


def _scope(scope_id):
    if not isinstance(scope_id, str) or not scope_id or _size(scope_id) > 1024:
        raise EgressError('INVALID_SCOPE')
    return hashlib.sha256(scope_id.encode()).hexdigest()


def _payload(value, maximum, *, tokens=False):
    if isinstance(value, str):
        texts = [value]
    elif isinstance(value, Mapping) and len(value) <= 64:
        if any(not isinstance(k, str) or not k or _size(k) > 1024 or not isinstance(v, str) for k, v in value.items()):
            raise EgressError('INVALID_PAYLOAD')
        value = dict(value)
        texts = [text for pair in value.items() for text in pair]
    else:
        raise EgressError('INVALID_PAYLOAD')
    if sum(_size(text) for text in texts) > maximum:
        raise EgressError('PAYLOAD_LIMIT')
    if any(_SECRET.search(text) for text in texts):
        raise EgressError('SECRET_BLOCKED')
    if not tokens and any(PREFIX.casefold() in text.casefold() for text in texts):
        raise EgressError('FORGED_HANDLE')
    return value


def _transform(value, operation):
    if isinstance(value, str):
        return operation(value)
    result = {}
    for key, text in value.items():
        transformed = operation(key)
        if transformed in result:
            raise EgressError('KEY_COLLISION')
        result[transformed] = operation(text)
    return result


def _spans(text, detector, budget):
    failed = False
    try:
        spans = detector(text)
    except Exception:
        failed = True
    if failed:
        raise EgressError('DETECTOR_FAILED')
    if not isinstance(spans, (list, tuple)) or len(spans) > budget[0]:
        raise EgressError('SPAN_LIMIT')
    budget[0] -= len(spans)
    checked = []
    for span in spans:
        if not isinstance(span, dict) or set(span) - {'start', 'end', 'entity_type', 'priority', 'score'}:
            raise EgressError('INVALID_SPAN')
        start, end, kind = span.get('start'), span.get('end'), span.get('entity_type')
        priority, score = span.get('priority', 0), span.get('score', 0)
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text)
                or _size(text[start:end]) > 16384 or not isinstance(kind, str)
                or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', kind)
                or type(priority) is not int or not 0 <= priority <= 1000
                or type(score) not in (int, float) or not 0 <= score <= 1 or not math.isfinite(score)):
            raise EgressError('INVALID_SPAN')
        checked.append((start, end, kind, priority, score))
    selected = []
    for candidate in sorted(checked, key=lambda s: (-s[3], -s[4], -(s[1] - s[0]), s[0], s[2], s[1])):
        if not any(candidate[0] < row[1] and row[0] < candidate[1] for row in selected):
            selected.append(candidate)
    return sorted(selected)


def _directory(path, *, create=False, private=False):
    if not all(hasattr(os, flag) for flag in ('O_DIRECTORY', 'O_NOFOLLOW')):
        raise EgressError('VAULT_PLATFORM_UNSUPPORTED')
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts or len(path.parts) < 2:
        raise EgressError('INVALID_VAULT_PATH')
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    identities = []
    try:
        identities.append((os.fstat(fd).st_dev, os.fstat(fd).st_ino))
        for index, part in enumerate(path.parts[1:]):
            if create and index == len(path.parts) - 2:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            following = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = following
            info = os.fstat(fd)
            if not info.st_ino:
                raise EgressError('VAULT_UNAVAILABLE')
            identities.append((info.st_dev, info.st_ino))
        if private and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise EgressError('VAULT_PERMISSIONS')
        return fd, identities
    except BaseException:
        os.close(fd)
        raise


def _vault_root(vault_root, worker_root, *, create=False):
    root, worker = None, None
    failed = False
    try:
        root, chain = _directory(vault_root, create=create, private=True)
        worker, worker_chain = _directory(worker_root)
        if chain[-1] in worker_chain or worker_chain[-1] in chain:
            raise EgressError('VAULT_WORKSPACE_OVERLAP')
        identity = hashlib.sha256(json.dumps(chain[-1]).encode()).hexdigest()
    except OSError:
        failed = True
    except BaseException:
        if root is not None:
            os.close(root)
        raise
    finally:
        if worker is not None:
            os.close(worker)
    if failed:
        if root is not None:
            os.close(root)
        raise EgressError('VAULT_UNAVAILABLE')
    return root, identity


def _write(root, vault_id, raw):
    temporary = '.' + vault_id + '.pending'
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=root)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        # Atomic, exclusive publication; never overwrite another receipt.
        os.link(temporary, vault_id + '.json', src_dir_fd=root, dst_dir_fd=root, follow_symlinks=False)
    finally:
        os.unlink(temporary, dir_fd=root)
    os.fsync(root)


def _save(entities, scope, vault_root, worker_root, call_id):
    root, identity = _vault_root(vault_root, worker_root, create=True)
    failed = False
    try:
        raw = json.dumps({'schema': 'dsh-egress-v1', 'call_id': call_id, 'scope_sha256': scope,
                          'root_sha256': identity, 'entities': entities}, ensure_ascii=False).encode()
        if len(raw) > MAX_VAULT_BYTES:
            raise EgressError('VAULT_LIMIT')
        try:
            _write(root, call_id, raw)
        except OSError:
            failed = True
    finally:
        os.close(root)
    if failed:
        raise EgressError('VAULT_WRITE_FAILED')
    return VaultReceipt(call_id, hashlib.sha256(raw).hexdigest(), scope, identity)


def prepare_egress(payload, *, destination, policy, scope_id, vault_root, worker_root, detector=None):
    """Host determines destination/policy; never accept those from model text."""
    if not isinstance(policy, EgressPolicy) or destination not in ('internal', 'external'):
        raise EgressError('INVALID_POLICY')
    allowed = policy.external_allowed()
    if destination == 'external' and not allowed:
        raise EgressError('EXTERNAL_DENIED')
    payload = _payload(payload, MAX_INPUT_BYTES)
    scope = _scope(scope_id)
    if destination == 'internal':
        return PreparedEgress(payload)
    failed = False
    try:
        callback = getattr(detector, 'detect', detector)
        ready = getattr(detector, 'ready', False) is True and callable(callback)
    except Exception:
        failed = True
    if failed or not ready:
        raise EgressError('DETECTOR_NOT_READY')
    call_id, entities, literals, budget = secrets.token_hex(16), {}, {}, [MAX_SPANS]
    texts = [payload] if isinstance(payload, str) else [text for pair in payload.items() for text in pair]
    for text in texts:
        for start, end, _kind, _priority, _score in _spans(text, callback, budget):
            literal = text[start:end]
            if literal not in literals:
                handle = '[[DPII:' + call_id + ':' + str(len(literals) + 1) + ']]'
                literals[literal] = handle
                entities[handle] = literal
    # Detection can vary with context. Once identified, the same literal must
    # never escape through another field; replace in one pass, longest first.
    pattern = re.compile('|'.join(re.escape(text) for text in sorted(literals, key=lambda text: (-len(text), text)))) if literals else None
    edits = [MAX_EDITS]
    def replacement(match):
        edits[0] -= 1
        if edits[0] < 0:
            raise EgressError('EDIT_LIMIT')
        return literals[match[0]]
    def redact(text):
        return pattern.sub(replacement, text) if pattern is not None else text
    redacted = _transform(payload, redact)
    _payload(redacted, MAX_OUTPUT_BYTES, tokens=True)
    receipt = _save(entities, scope, vault_root, worker_root, call_id)
    return PreparedEgress(redacted, receipt)


def _read(root, receipt):
    failed = False
    try:
        fd = os.open(receipt.vault_id + '.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > MAX_VAULT_BYTES):
                raise EgressError('VAULT_INVALID')
            raw = stream.read(MAX_VAULT_BYTES + 1)
    except OSError:
        failed = True
    if failed:
        raise EgressError('VAULT_UNAVAILABLE')
    if len(raw) > MAX_VAULT_BYTES or hashlib.sha256(raw).hexdigest() != receipt.sha256:
        raise EgressError('VAULT_TAMPERED')
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        failed = True
    if failed:
        raise EgressError('VAULT_INVALID')
    if (not isinstance(value, dict) or set(value) != {'schema', 'call_id', 'scope_sha256', 'root_sha256', 'entities'}
            or value['schema'] != 'dsh-egress-v1' or value['call_id'] != receipt.vault_id
            or value['scope_sha256'] != receipt.scope_sha256 or value['root_sha256'] != receipt.root_sha256):
        raise EgressError('VAULT_INVALID')
    entities = value['entities']
    if not isinstance(entities, dict) or len(entities) > MAX_SPANS:
        raise EgressError('VAULT_INVALID')
    for handle, literal in entities.items():
        match = _HANDLE.fullmatch(handle)
        if not match or match[1] != receipt.vault_id or not isinstance(literal, str) or not literal or _size(literal) > 16384:
            raise EgressError('VAULT_INVALID')
        _payload(literal, 16384)
    return entities


def rehydrate_egress(output, *, receipt, scope_id, vault_root, worker_root):
    """Locally restore known handles before existing artifact checks; subsets allowed."""
    output = _payload(output, MAX_OUTPUT_BYTES, tokens=True)
    if (not isinstance(receipt, VaultReceipt) or not isinstance(receipt.vault_id, str) or not re.fullmatch(r'[a-f0-9]{32}', receipt.vault_id)
            or any(not isinstance(x, str) or not re.fullmatch(r'[a-f0-9]{64}', x)
                   for x in (receipt.sha256, receipt.scope_sha256, receipt.root_sha256))):
        raise EgressError('INVALID_RECEIPT')
    if _scope(scope_id) != receipt.scope_sha256:
        raise EgressError('SCOPE_MISMATCH')
    root, identity = _vault_root(vault_root, worker_root)
    try:
        if identity != receipt.root_sha256:
            raise EgressError('VAULT_ROOT_MISMATCH')
        entities = _read(root, receipt)
    finally:
        os.close(root)
    budget = [MAX_EDITS, MAX_OUTPUT_BYTES]
    def restore(text):
        if PREFIX.casefold() in _HANDLE.sub('', text).casefold():
            raise EgressError('MALFORMED_HANDLE')
        pieces, cursor, size = [], 0, 0
        for match in _HANDLE.finditer(text):
            budget[0] -= 1
            if budget[0] < 0:
                raise EgressError('EDIT_LIMIT')
            if match[0] not in entities:
                raise EgressError('UNKNOWN_HANDLE')
            part, literal = text[cursor:match.start()], entities[match[0]]
            size += _size(part) + _size(literal)
            if size > budget[1]:
                raise EgressError('OUTPUT_LIMIT')
            pieces.extend((part, literal))
            cursor = match.end()
        tail = text[cursor:]
        size += _size(tail)
        if size > budget[1]:
            raise EgressError('OUTPUT_LIMIT')
        budget[1] -= size
        return ''.join((*pieces, tail))
    return _transform(output, restore)
