"""Immutable supplied text and literal-presence predicates in existing builder custody."""
import base64
import binascii
from copy import deepcopy
import hashlib
import json
from pathlib import PurePosixPath
import re

from .doctor_sessions import digest, owner_text

_ARTIFACT = re.compile(r'art_[a-f0-9]{64}\Z')
_META = {'artifact_id', 'name', 'sha256', 'bytes', 'encoding'}
_EXTENSIONS = {'.txt', '.md', '.json', '.csv', '.diff', '.py', '.js', '.html', '.svg', '.xml'}


def _text(value, limit):
    if not isinstance(value, str) or len(value.encode()) > limit:
        raise ValueError('Evidence text exceeds its byte budget')
    # Validate Windows newlines without changing the retained bytes or quotation.
    owner_text(value.replace('\r\n', '\n'), limit=limit)


def _name(value):
    if (not isinstance(value, str) or not 0 < len(value.encode()) <= 120 or value.startswith('.')
            or any(ord(c) < 32 for c in value) or '/' in value or '\\' in value
            or PurePosixPath(value).suffix.casefold() not in _EXTENSIONS):
        raise ValueError('Choose a named UTF-8 text, Markdown, JSON, CSV, diff or source file; extract binary documents first')
    owner_text(value, limit=120)
    return value


def _identity(name, sha):
    return 'art_' + digest({'name': name, 'sha256': sha})


def _metadata(value):
    if not isinstance(value, dict) or set(value) != _META:
        raise ValueError('Supplied evidence metadata is invalid')
    name = _name(value['name'])
    if (not isinstance(value['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', value['sha256'])
            or type(value['bytes']) is not int or not 0 < value['bytes'] <= 32768
            or value['encoding'] != 'utf-8' or value['artifact_id'] != _identity(name, value['sha256'])):
        raise ValueError('Supplied evidence identity, size or encoding is invalid')
    return value


def read_artifact(workbench, metadata):
    _metadata(metadata)
    folder = workbench.root / 'evidence'
    path = folder / (metadata['artifact_id'] + '.json')
    if folder.is_symlink() or path.is_symlink() or path.stat().st_size > 262144:
        raise ValueError('Supplied evidence storage is not an immutable bounded file')
    value = json.loads(path.read_text())
    if not isinstance(value, dict) or set(value) != _META | {'text'} or {k: value[k] for k in _META} != metadata:
        raise ValueError('Supplied evidence metadata changed')
    text = value['text']
    _text(text, 32768)
    raw = text.encode()
    if len(raw) != metadata['bytes'] or hashlib.sha256(raw).hexdigest() != metadata['sha256']:
        raise ValueError('Supplied evidence bytes differ from their retained SHA256')
    return value


def files(workbench, record):
    active = record.get('evidence_files', {})
    if not isinstance(active, dict) or len(active) > 8:
        raise ValueError('A plan may retain at most eight active evidence files')
    result = []
    for key, metadata in active.items():
        _metadata(metadata)
        if key != metadata['name'].casefold():
            raise ValueError('Supplied evidence name differs from its active binding')
        result.append(read_artifact(workbench, metadata))
    if sum(item['bytes'] for item in result) > 65536:
        raise ValueError('Active evidence exceeds its 64 KiB budget')
    return result


def requirement(value):
    if (not isinstance(value, dict) or set(value) != {'kind', 'artifact_id', 'quote'}
            or value['kind'] != 'text_contains' or not isinstance(value['artifact_id'], str)
            or not _ARTIFACT.fullmatch(value['artifact_id'])):
        raise ValueError('Evidence facts require a text_contains predicate and an exact supplied artifact ID')
    _text(value['quote'], 4000)
    return deepcopy(value)


def _decode(item):
    if not isinstance(item, dict) or set(item) != {'name', 'base64'}:
        raise ValueError('Evidence upload requires only a filename and encoded bytes')
    name = _name(item['name'])
    if not isinstance(item['base64'], str) or len(item['base64']) > 43692:
        raise ValueError('Each evidence file must be at most 32 KiB')
    try:
        raw = base64.b64decode(item['base64'], validate=True)
        text = raw.decode('utf-8')
    except (ValueError, binascii.Error, UnicodeError):
        raise ValueError('Evidence must be valid UTF-8 text with intact encoded bytes') from None
    _text(text, 32768)
    sha = hashlib.sha256(raw).hexdigest()
    return {'artifact_id': _identity(name, sha), 'name': name, 'sha256': sha, 'bytes': len(raw), 'encoding': 'utf-8', 'text': text}


def _store(workbench, item):
    folder = workbench.root / 'evidence'
    if folder.is_symlink():
        raise ValueError('Evidence storage cannot be a symlink')
    folder.mkdir(exist_ok=True)
    path = folder / (item['artifact_id'] + '.json')
    if not path.exists():
        with path.open('x') as stream:
            json.dump(item, stream, ensure_ascii=False, indent=2)
    read_artifact(workbench, {k: item[k] for k in _META})


def _commit(workbench, record, active, versions):
    from .module_build import rebase_draft, view
    old = record.get('evidence_files', {})
    if active == old:
        return view(workbench, record)
    removed = {m['artifact_id'] for key, m in old.items() if active.get(key) != m}
    affected = {n['id'] for n in record['nodes'] if (n.get('artifact_requirement') or {}).get('artifact_id') in removed}
    while True:
        descendants = {n['id'] for n in record['nodes'] if set(n['requires']) & affected}
        if descendants <= affected:
            break
        affected.update(descendants)
    previous = digest(record)
    invalidated = sorted(set(record['resolutions']) & affected)
    record['resolutions'] = {key: value for key, value in record['resolutions'].items() if key not in affected}
    revision = record['revision']
    record.update(evidence_files=active, evidence_versions=versions, confirmation=None, revision=revision + 1,
                  status='DESIGN_UNCONFIRMED' if record['nodes'] else 'AWAITING_DESIGN_QUESTIONS')
    record['history'].append({'revision': revision, 'event': 'SUPPLIED_EVIDENCE_CHANGED', 'invalidated_ids': invalidated,
                              'previous_record_digest': previous})
    rebase_draft(record, revision, affected)
    workbench._write(record)
    return view(workbench, record)


def attach(workbench, session_id, *, revision, attachments):
    from .module_build import _editable
    record, _snapshot = _editable(workbench, session_id, revision)
    if not isinstance(attachments, list) or not 1 <= len(attachments) <= 4:
        raise ValueError('Choose one to four evidence text files')
    decoded = [_decode(item) for item in attachments]
    names = [item['name'].casefold() for item in decoded]
    if len(set(names)) != len(names):
        raise ValueError('Each upload must have a distinct filename, ignoring case')
    active, versions = deepcopy(record.get('evidence_files', {})), deepcopy(record.get('evidence_versions', {}))
    for item in decoded:
        metadata = {k: item[k] for k in _META}
        active[item['name'].casefold()] = metadata
        versions[item['artifact_id']] = metadata
    if len(active) > 8 or sum(m['bytes'] for m in active.values()) > 65536:
        raise ValueError('Keep at most eight active files totaling 64 KiB')
    if len(versions) > 32 or sum(m['bytes'] for m in versions.values()) > 262144:
        raise ValueError('This plan reached its retained evidence-version budget; keep its history and start a new plan')
    for item in decoded:
        _store(workbench, item)
    return _commit(workbench, record, active, versions)


def remove(workbench, session_id, *, revision, name):
    from .module_build import _editable
    record, _snapshot = _editable(workbench, session_id, revision)
    key = _name(name).casefold()
    active = deepcopy(record.get('evidence_files', {}))
    if key not in active:
        raise ValueError('Select an active supplied evidence file')
    del active[key]
    return _commit(workbench, record, active, deepcopy(record['evidence_versions']))


def check_fact(workbench, session_id, *, revision, fact_id):
    from .module_build import _editable, _invalidate, rebase_draft, view
    record, _snapshot = _editable(workbench, session_id, revision)
    node = next((n for n in record['nodes'] if n['id'] == fact_id), None)
    if not node or node['kind'] != 'fact' or not set(node['requires']) <= record['resolutions'].keys() or not node.get('artifact_requirement'):
        raise ValueError('Select a ready fact with an explicit supplied-text predicate')
    predicate = requirement(node['artifact_requirement'])
    artifact = next((item for item in files(workbench, record) if item['artifact_id'] == predicate['artifact_id']), None)
    if not artifact or predicate['quote'] not in artifact['text']:
        raise ValueError('The declared quotation is not present in the active pinned evidence file')
    affected = _invalidate(record, fact_id)
    record['resolutions'][fact_id] = {'answer': predicate['quote'], 'origin': 'SUPPLIED_ARTIFACT_CONTAINS_PREDICATE',
        'artifact_id': artifact['artifact_id'], 'name': artifact['name'], 'sha256': artifact['sha256'],
        'verification_scope': 'TEXT_PRESENCE_ONLY', 'revision': revision}
    record.update(revision=revision + 1, status='DESIGN_UNCONFIRMED')
    rebase_draft(record, revision, affected)
    workbench._write(record)
    return view(workbench, record)
