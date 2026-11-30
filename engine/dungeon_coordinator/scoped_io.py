"""Pinned aliases keep local room contracts unchanged while isolating stored artifacts."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from dsh.contracts import ArtifactBlob, validate_safe_rel_path

_RESERVED = {'guards', 'sealed_eval', 'station', 'stations'}


def _paths_overlap(left, right):
    left, right = left.casefold(), right.casefold()
    return left == right or left.startswith(right + '/') or right.startswith(left + '/')


def normalize_scope_io(value, inputs, outputs):
    for path in outputs:
        validate_safe_rel_path(path)
    if len({path.casefold() for path in outputs}) != len(outputs):
        raise ValueError('Declared output paths collide')
    identity = value is None
    if identity:
        value = {'inputs': {p: p for p in inputs}, 'outputs': {p: p for p in outputs}}
    if not isinstance(value, dict) or set(value) != {'inputs', 'outputs'}:
        raise ValueError('Scoped I/O needs exact input and output maps')
    for kind, declared in (('inputs', inputs), ('outputs', outputs)):
        mapping = value[kind]
        if not isinstance(mapping, dict) or (not identity and (not mapping or len(mapping) > (16 if kind == 'inputs' else 4))):
            raise ValueError('Scoped I/O map exceeds the room contract limits')
        if any(not isinstance(p, str) for p in mapping.values()) or set(mapping.values()) != set(declared):
            raise ValueError('Scoped I/O must bind exactly the declared artifacts')
        if len({p.casefold() for p in mapping}) != len(mapping):
            raise ValueError('Scoped I/O local paths collide')
        if kind == 'outputs' and len({path.casefold() for path in mapping.values()}) != len(mapping):
            raise ValueError('Scoped outputs must have distinct storage paths')
        for local, stored in mapping.items():
            validate_safe_rel_path(local)
            validate_safe_rel_path(stored)
            if any(Path(path).parts[0].casefold() in _RESERVED for path in (local, stored)):
                raise ValueError('Scoped I/O cannot expose execution authority')
            if kind == 'outputs' and (not local.startswith('out/') or not stored.startswith('out/')):
                raise ValueError('Scoped outputs must remain under out/')
    if any(_paths_overlap(source, target) for source in value['inputs'] for target in value['outputs']):
        raise ValueError('Scoped I/O local input and output paths overlap')
    if len(json.dumps(value).encode()) > 16384:
        raise ValueError('Scoped I/O descriptor exceeds size limit')
    return value


def descriptor_path(room_id):
    return f'sealed_eval/{room_id}-io.json'


def write_scope_io(workspace, room, inputs):
    if not room.get('scope_io'):
        return
    original = room['scope_io']
    # Reference artifacts are trusted additions to starter gear, not tool grants.
    local_inputs = dict(original['inputs'])
    bound = set(local_inputs.values())
    for path in inputs:
        if path in bound:
            continue
        if any(path.casefold() == local.casefold() for local in local_inputs):
            raise ValueError('Reference input collides with an existing local input binding')
        local_inputs[path] = path
        bound.add(path)
    mapping = {**original, 'inputs': local_inputs}
    normalized = normalize_scope_io(mapping, inputs, room['outputs'])
    # Preserve local input order: fixed native ABIs can give slots positional meaning.
    (workspace / descriptor_path(room['id'])).write_text(json.dumps(normalized))


def read_scope_io(card, expected_guards):
    from .worker import checked_path
    rel = descriptor_path(card.room_id)
    path = checked_path(Path(card.workspace_root), rel)
    if not path.exists():
        if card.room_id+':'+rel in expected_guards:
            raise ValueError('Scoped I/O authority disappeared after admission')
        return protect_authority(normalize_scope_io(None, card.starter_gear, card.declared_loot), card, expected_guards)
    raw = path.read_bytes()
    if len(raw) > 16384 or hashlib.sha256(raw).hexdigest() != expected_guards.get(card.room_id+':'+rel):
        raise ValueError('Scoped I/O authority changed after admission')
    return protect_authority(normalize_scope_io(json.loads(raw), card.starter_gear, card.declared_loot), card, expected_guards)


def promoted_blobs(blobs, mapping):
    if {blob.rel_path for blob in blobs} != set(mapping['outputs']):
        raise ValueError('Materialized output set differs from the pinned local contract')
    return [ArtifactBlob.from_bytes(mapping['outputs'][blob.rel_path], blob.decode_bytes()) for blob in blobs]


def protect_authority(mapping, card, expected_guards):
    prefix = card.room_id + ':'
    protected = {key[len(prefix):].casefold() for key in expected_guards if key.startswith(prefix)}
    for kind in ('inputs', 'outputs'):
        for local, stored in mapping[kind].items():
            for path in (local.casefold(), stored.casefold()):
                if any(path == guard or path.startswith(guard+'/') or guard.startswith(path+'/') for guard in protected):
                    raise ValueError('Scoped I/O cannot expose or overwrite gate authority')
    return mapping
