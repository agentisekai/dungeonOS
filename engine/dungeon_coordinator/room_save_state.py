"""Verified room save states over existing per-job attempt artifacts; no summary store."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile

_MAX_STATE = 131072
_MAX_FILE = 524288
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\Z')
_SHA = re.compile(r'[a-f0-9]{64}\Z')


class SaveStateError(ValueError):
    """The existing verified evidence cannot support this state transition."""


class MergeConflict(SaveStateError):
    """Two predecessor heads supply different versions for the same artifact."""


@dataclass(frozen=True)
class StateRef:
    branch_id: str
    room_id: str
    state_id: str

    def as_dict(self):
        return dict(branch_id=self.branch_id, room_id=self.room_id, state_id=self.state_id)


@dataclass(frozen=True)
class SelectedInput:
    local_path: str
    stored_path: str
    sha256: str
    content: bytes
    producer: StateRef | None


def _id(value):
    if not isinstance(value, str) or not _ID.fullmatch(value) or value in ('.', '..'):
        raise SaveStateError('Invalid save-state identity')
    return value


def _sha(value):
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise SaveStateError('Invalid evidence digest')
    return value


def _rel(value):
    if (not isinstance(value, str) or not value or len(value.encode()) > 512
            or '\\' in value or ':' in value or '\x00' in value
            or PurePosixPath(value).is_absolute() or any(p in ('', '.', '..') for p in value.split('/'))):
        raise SaveStateError('Invalid artifact path')
    return value


def _root(root):
    path = Path(root)
    if path.is_symlink() or not path.is_dir() or path.resolve() != path:
        raise SaveStateError('Job root must be an existing resolved nonsymlink directory')
    return path


def _path(root, relative):
    path = root
    for part in _rel(relative).split('/'):
        path = path / part
        if path.is_symlink():
            raise SaveStateError('Symlinked evidence is prohibited')
    return path


def _read(path, limit=_MAX_STATE):
    if not path.is_file() or path.stat().st_size > limit:
        raise SaveStateError('Evidence is missing or exceeds its byte limit')
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise SaveStateError('Evidence exceeds its byte limit')
    return raw


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SaveStateError('Duplicate evidence field')
        result[key] = value
    return result


def _json(raw):
    try:
        return json.loads(raw, object_pairs_hook=_unique)
    except (ValueError, TypeError) as exc:
        raise SaveStateError('Invalid evidence JSON') from exc


def _receipt_path(root, ref):
    return _path(root, 'save-states/' + _id(ref.branch_id) + '/' + _id(ref.room_id) + '/' + _sha(ref.state_id) + '.json')


def load_state(job_root, ref):
    """Verify the immutable receipt identity; artifact bytes are verified when selected."""
    root = _root(job_root)
    value = _json(_read(_receipt_path(root, ref)))
    if (not isinstance(value, dict) or value.get('schema') != 'dungeon-room-save-v1'
            or value.get('job_id') != root.name or value.get('branch_id') != ref.branch_id
            or value.get('room_id') != ref.room_id or value.get('state_id') != ref.state_id):
        raise SaveStateError('Save state belongs to another execution')
    body = {k: v for k, v in value.items() if k != 'state_id'}
    if _digest(_canonical(body)) != ref.state_id:
        raise SaveStateError('Save-state receipt changed')
    if _digest(_read(_path(root, value['gate_receipt']))) != value['gate_receipt_sha256']:
        raise SaveStateError('Saved gate evidence changed')
    return value


def _artifact_items(state, required):
    items = state['artifacts'].items()
    return items if required is None else ((path, artifact) for path, artifact in items if path in required)


def _heads(root, branch_id, refs, merge_resolutions, required=None):
    if any(not isinstance(ref, StateRef) for ref in refs):
        raise SaveStateError('Predecessors must be explicit save-state references')
    if len(refs) > 64 or len(set(refs)) != len(refs):
        raise SaveStateError('Predecessor references exceed the bounded distinct head set')
    if merge_resolutions is None and any(ref.branch_id != branch_id for ref in refs):
        raise SaveStateError('Cross-branch input requires an explicit fork or merge')
    choices, conflicts, spellings = {}, set(), {}
    for ref in refs:
        state = load_state(root, ref)
        for path, artifact in _artifact_items(state, required):
            _rel(path)
            folded = path.casefold()
            if folded in spellings and spellings[folded] != path:
                raise MergeConflict('Artifact path spellings collide across predecessor states')
            spellings[folded] = path
            source = StateRef(**artifact['producer_state']) if 'producer_state' in artifact else ref
            candidates = choices.setdefault(path, {})
            candidates[ref.state_id] = (artifact, source)
            if len({v[0]['sha256'] for v in candidates.values()}) > 1:
                conflicts.add(path)
    resolutions = {} if merge_resolutions is None else merge_resolutions
    if not isinstance(resolutions, dict) or set(resolutions) != conflicts:
        raise MergeConflict('Artifact versions conflict; resolve exactly these paths: ' + ', '.join(sorted(conflicts)))
    result = {}
    for path, candidates in choices.items():
        selected = resolutions.get(path, next(iter(candidates)))
        if selected not in candidates:
            raise MergeConflict('Merge resolution does not name a producing state: ' + path)
        result[path] = candidates[selected]
    return result


def _publish(root, path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.save-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o444)
        try:
            os.link(temporary, path)
        except FileExistsError:
            if _read(path) != raw:
                raise SaveStateError('Existing immutable receipt differs') from None
        directory = path.parent
        while True:
            handle = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(handle)
            finally:
                os.close(handle)
            if directory == root:
                break
            directory = directory.parent
    finally:
        Path(temporary).unlink()


def _gate_success(gate, room_id):
    if (not isinstance(gate, dict) or gate.get('room_id') != room_id or gate.get('event') != 'gate_completed'
            or gate.get('stage') != 'acceptance' or type(gate.get('exit_code')) is not int or gate['exit_code'] != 0):
        raise SaveStateError('Only successful acceptance gates can create a save state')
    before, after = gate.get('runtime_identity_before'), gate.get('runtime_identity_after')
    if before and after and before != after:
        raise SaveStateError('Runtime changed during gate verification')
    guards = gate.get('gate_hashes')
    if not isinstance(guards, dict) or not guards:
        raise SaveStateError('Save state requires pinned gate evidence')
    for key, digest in guards.items():
        if not isinstance(key, str) or not key.startswith(room_id + ':'):
            raise SaveStateError('Gate evidence belongs to another room')
        _rel(key[len(room_id) + 1:]); _sha(digest)
    return before, after, guards


def _gate_inputs(gate):
    mapping = gate.get('scope_io')
    input_map = mapping.get('inputs') if isinstance(mapping, dict) else None
    input_hashes = gate.get('input_hashes')
    if (not isinstance(input_map, dict) or len(input_map) > 64
            or not isinstance(input_hashes, dict) or set(input_hashes) != set(input_map)):
        raise SaveStateError('Executed input evidence differs from the declared input slice')
    for local_input, stored_input in input_map.items():
        _rel(local_input); _rel(stored_input); _sha(input_hashes[local_input])
    return mapping, input_hashes


def _gate_outputs(gate, mapping):
    outputs = mapping.get('outputs') if isinstance(mapping, dict) else None
    stored, local = gate.get('stored_artifact_hashes'), gate.get('artifact_hashes')
    if (not isinstance(outputs, dict) or not outputs or len(outputs) > 16
            or any(not isinstance(p, str) for p in (*outputs, *outputs.values()))
            or not isinstance(stored, dict) or set(stored) != set(outputs.values())
            or not isinstance(local, dict) or set(local) != set(outputs)
            or len({p.casefold() for p in outputs.values()}) != len(outputs)):
        raise SaveStateError('Gate artifact inventory differs from the declared output contract')
    return outputs, stored, local


def record_room_state(job_root, *, branch_id, room_id, attempt, workspace, mission_sha256,
                      next_room_ids=(), predecessors=(), merge_resolutions=None):
    """Call only after existing gate verification and successful recoverable promotion."""
    root, branch_id, room_id = _root(job_root), _id(branch_id), _id(room_id)
    _sha(mission_sha256)
    if len(next_room_ids) > 64 or len(set(next_room_ids)) != len(next_room_ids):
        raise SaveStateError('Resume position must contain distinct bounded room identities')
    for identity in next_room_ids:
        _id(identity)
    attempt = Path(attempt)
    try:
        relative = attempt.relative_to(root).as_posix()
    except ValueError:
        raise SaveStateError('Attempt evidence must remain in its job workspace') from None
    attempt = _path(root, relative)
    raw = _read(_path(attempt, 'gate-receipt.json'))
    gate = _json(raw)
    before, after, guards = _gate_success(gate, room_id)
    mapping, input_hashes = _gate_inputs(gate)
    outputs, stored, local = _gate_outputs(gate, mapping)
    artifacts = {p: {**a, 'producer_state': source.as_dict()}
                 for p, (a, source) in _heads(root, branch_id, predecessors, merge_resolutions).items()}
    for local_input, stored_input in mapping['inputs'].items():
        if stored_input in artifacts and input_hashes[local_input] != artifacts[stored_input]['sha256']:
            raise SaveStateError('Executed input differs from its selected predecessor version')
    workspace = _root(workspace)
    for local_path, stored_path in outputs.items():
        _rel(local_path); _rel(stored_path)
        if not local_path.startswith('out/') or not stored_path.startswith('out/'):
            raise SaveStateError('Verified outputs must remain under their declared out paths')
        if any(p.casefold() == stored_path.casefold() and p != stored_path for p in artifacts):
            raise MergeConflict('New output spelling collides with a predecessor artifact')
        digest = _sha(stored[stored_path])
        if local[local_path] != digest:
            raise SaveStateError('Local and stored artifact evidence disagree')
        snapshot = relative + '/verified/' + stored_path
        archived = _read(_path(root, snapshot), _MAX_FILE)
        promoted = _read(_path(workspace, stored_path), _MAX_FILE)
        if _digest(archived) != digest or _digest(promoted) != digest:
            raise SaveStateError('Verified output was not successfully promoted or changed')
        artifacts[stored_path] = {'sha256': digest, 'bytes': len(archived), 'version': 'sha256:' + digest,
                                  'snapshot': snapshot, 'producer_branch': branch_id, 'producer_room': room_id}
    if len(artifacts) > 256:
        raise SaveStateError('Save-state artifact inventory exceeds limit')
    body = {'schema': 'dungeon-room-save-v1', 'job_id': root.name, 'branch_id': branch_id, 'room_id': room_id,
            'mission_sha256': mission_sha256, 'gate_receipt': relative + '/gate-receipt.json',
            'gate_receipt_sha256': _digest(raw), 'gate_hashes': guards,
            'input_hashes': input_hashes, 'scope_io': mapping,
            'runtime_identity_before': before, 'runtime_identity_after': after, 'artifacts': artifacts,
            'predecessors': [ref.as_dict() for ref in predecessors], 'merge_resolutions': merge_resolutions,
            'resume_position': {'completed_room': room_id, 'next_room_ids': list(next_room_ids)}}
    identity = _digest(_canonical(body))
    ref = StateRef(branch_id, room_id, identity)
    encoded = _canonical({**body, 'state_id': identity})
    if len(encoded) > _MAX_STATE:
        raise SaveStateError('Save-state receipt exceeds limit')
    _publish(root, _receipt_path(root, ref), encoded)
    return ref


def _select_source(root, stored, available, starter_inputs):
    if stored in available:
        if stored in starter_inputs:
            raise SaveStateError('Starter bytes cannot shadow a verified producer')
        artifact, producer = available[stored]
        load_state(root, producer)
        content = _read(_path(root, artifact['snapshot']), _MAX_FILE)
        digest = artifact['sha256']
        if len(content) != artifact['bytes'] or _digest(content) != digest:
            raise SaveStateError('Saved artifact version changed')
    else:
        try:
            content, digest = starter_inputs[stored]
        except (KeyError, TypeError, ValueError):
            raise SaveStateError('Declared next-room input has no pinned source: ' + stored) from None
        if not isinstance(content, bytes) or len(content) > _MAX_FILE or _digest(content) != _sha(digest):
            raise SaveStateError('Starter input differs from its admission-pinned digest')
        producer = None
    return content, digest, producer


def select_next_inputs(job_root, *, branch_id, bindings, states, starter_inputs=None, merge_resolutions=None):
    """Return only declared exact bytes and provenance, never a summary or directory scan.

    Supplying merge_resolutions explicitly permits cross-branch fork/merge; each conflicting
    stored path must name the chosen predecessor state_id. Starter values must be bytes plus
    their admission-pinned digest, and cannot shadow produced artifacts.
    """
    root, branch_id = _root(job_root), _id(branch_id)
    if (not isinstance(bindings, dict) or len(bindings) > 64
            or any(not isinstance(p, str) for p in (*bindings, *bindings.values()))):
        raise SaveStateError('Next room requires a bounded exact input map')
    if len({p.casefold() for p in bindings}) != len(bindings):
        raise SaveStateError('Next-room local paths collide')
    available = _heads(root, branch_id, states, merge_resolutions, required=set(bindings.values()))
    starter_inputs = {} if starter_inputs is None else starter_inputs
    if not isinstance(starter_inputs, dict):
        raise SaveStateError('Starter inputs must be explicitly pinned byte values')
    selected, total = [], 0
    for local, stored in bindings.items():
        _rel(local); _rel(stored)
        content, digest, producer = _select_source(root, stored, available, starter_inputs)
        total += len(content)
        if total > 1048576:
            raise SaveStateError('Next-room input slice exceeds limit')
        selected.append(SelectedInput(local, stored, digest, content, producer))
    return tuple(selected)
