"""Lossless skill custody and inert, explicit capability/resource requirements."""
from __future__ import annotations

import errno
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat

from .source_references import selected_fragments

CREDENTIAL_PATTERN = re.compile(
    r'BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|\b(?:sk-[A-Za-z0-9_-]{24,}|ghp_[A-Za-z0-9]{30,}|AKIA[A-Z0-9]{16})\b'
    r'|(?i:\bBearer\s+[A-Za-z0-9._~+/=-]{16,})')
_LOCAL = re.compile(r'(?<![\w/\\$])(?:SKILL_DIR/|\./)?(?:scripts|resources|references|assets)/[^\s`<>"\'()\[\]{},;]+')
_LINK = re.compile(r'!?\[[^\]]*\]\(([^\s)]+)(?:\s+[^)]*)?\)')
_REQUIREMENTS = {'dependencies', 'allowed-tools', 'allowed_tools', 'requires', 'requirements'}
_DELIVERABLES = {'inputs', 'outputs', 'deliverables'}
_MAX_REFERENCES = 64
_MAX_RESOURCE_BYTES = 256 * 1024


def pinned_source(markdown, *, source_ref='inline', expected_sha256=None):
    if not isinstance(markdown, str) or not markdown.strip():
        raise ValueError('Pinned skill source must be nonempty text')
    if not isinstance(source_ref, str) or not source_ref.strip() or len(source_ref.encode()) > 4096:
        raise ValueError('Pinned skill source requires a bounded source reference')
    raw = markdown.encode('utf-8')
    actual = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and expected_sha256 != actual:
        raise ValueError('Skill source differs from the supplied immutable SHA256')
    lines = markdown.splitlines(keepends=True)
    selected_fragments({'source_markdown': markdown, 'source_sha256': actual,
                       'start_line': 1, 'end_line': len(lines)})
    return {'schema': 'skill-source-v1', 'source_ref': source_ref, 'sha256': actual,
            'encoding': 'utf-8', 'bytes': len(raw), 'line_count': len(lines)}



def _bounded_metadata(value, depth=0, remaining=None):
    remaining = [512, 65536] if remaining is None else remaining
    remaining[0] -= 1
    if depth > 12 or remaining[0] < 0:
        raise ValueError('Metadata nesting or item bound exceeded')
    if isinstance(value, str):
        remaining[1] -= len(value.encode())
        if remaining[1] < 0:
            raise ValueError('Metadata string byte bound exceeded')
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError('Metadata keys must be strings')
            _bounded_metadata(key, depth + 1, remaining)
            _bounded_metadata(item, depth + 1, remaining)
    elif isinstance(value, list):
        for item in value:
            _bounded_metadata(item, depth + 1, remaining)
    elif type(value) not in (int, bool, type(None)) and not (type(value) is float and math.isfinite(value)):
        raise ValueError('Metadata must use finite JSON-compatible declarations')

def frontmatter(markdown):
    """Parse declarations only; never expand environment references or apply config."""
    lines = markdown.splitlines(keepends=True)
    if not lines or lines[0].lstrip('\ufeff').strip() != '---':
        return {}, {'status': 'NOT_DECLARED', 'start_line': None, 'end_line': None}
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == '---'), None)
    if end is None:
        return {}, {'status': 'UNPARSED', 'reason': 'Unterminated frontmatter'}
    from ruamel.yaml import YAML
    from ruamel.yaml.error import YAMLError
    try:
        parser = YAML(typ='safe', pure=True)
        parser.version = (1, 1)
        value = parser.load(''.join(lines[1:end])) or {}
        _bounded_metadata(value)
    except (YAMLError, ValueError, TypeError, RecursionError) as exc:
        return {}, {'status': 'UNPARSED', 'reason': type(exc).__name__, 'start_line': 1, 'end_line': end + 1}
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        return {}, {'status': 'UNPARSED', 'reason': 'Frontmatter must be a string-keyed mapping', 'start_line': 1, 'end_line': end + 1}
    return value, {'status': 'DECLARED', 'start_line': 1, 'end_line': end + 1}


def declarations(metadata):
    requirements, artifacts = [], []
    def visit(value, location=()):
        if not isinstance(value, dict):
            return
        if len(location) > 12:
            raise ValueError('Skill declaration nesting exceeds its inventory bound')
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError('Skill declarations require string keys')
            path = (*location, key)
            if key in _REQUIREMENTS | _DELIVERABLES:
                row = {'declaration_path': list(path), 'value': item, 'origin': 'ORIGINAL_FRONTMATTER'}
                if key in _REQUIREMENTS:
                    requirements.append({**row, 'status': 'UNVERIFIED_REQUIREMENT', 'granted': False})
                else:
                    artifacts.append(row)
            visit(item, path)
    visit(metadata)
    if len(requirements) + len(artifacts) > _MAX_REFERENCES:
        raise ValueError('Skill declarations exceed their inventory bound')
    return requirements, artifacts


def literal_references(markdown):
    """Literal references are evidence, not inferred artifact paths or tool grants."""
    refs = {}
    for number, line in enumerate(markdown.splitlines(), 1):
        targets = [m.group(0) for m in _LOCAL.finditer(line)]
        targets.extend(m.group(1) for m in _LINK.finditer(line))
        for target in targets:
            if target.startswith(('#', 'https://', 'http://', 'mailto:')):
                continue
            row = refs.setdefault(target, {'reference': target, 'source_lines': [], 'origin': 'ORIGINAL_LITERAL_REFERENCE'})
            if number not in row['source_lines']:
                row['source_lines'].append(number)
            if len(refs) > _MAX_REFERENCES:
                raise ValueError('Skill references exceed their inventory bound; none were silently truncated')
    return list(refs.values())


def read_owned_file(root, relative, *, maximum=_MAX_RESOURCE_BYTES):
    """Open only exact regular files through no-follow directory descriptors."""
    root, relative = Path(root), PurePosixPath(relative)
    if not root.is_absolute() or relative.is_absolute() or not relative.parts or any(p in ('.', '..') for p in relative.parts):
        raise ValueError('Source file must stay under its explicit absolute skill root')
    if not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_DIRECTORY'):
        raise ValueError('This host cannot provide no-follow source custody')
    descriptor = os.open(root.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in (*root.parts[1:], *relative.parts[:-1]):
            following = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = following
        file = os.open(relative.parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
        with os.fdopen(file, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise ValueError('Referenced source must be a regular file')
            raw = stream.read(maximum + 1)
            after = os.fstat(stream.fileno())
        if len(raw) > maximum:
            raise ValueError('Referenced source exceeds its byte bound')
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError('Referenced source changed during capture')
        return raw
    finally:
        os.close(descriptor)


def resource_requirement(reference, root):
    target = reference['reference']
    local = target.removeprefix('SKILL_DIR/').removeprefix('./')
    path = PurePosixPath(local)
    row = {**reference, 'path': local, 'granted': False}
    if path.is_absolute() or '..' in path.parts or '\\' in local or '$' in local or ':' in local:
        return {**row, 'status': 'UNRESOLVED_UNSAFE_OR_DYNAMIC_REFERENCE'}
    if path.name.casefold() in {'.env', 'auth.json', 'credentials.json'} or path.suffix.casefold() in {'.pem', '.key'}:
        return {**row, 'status': 'CREDENTIAL_REFERENCE_REFUSED'}
    if root is None:
        return {**row, 'status': 'SOURCE_ROOT_REQUIRED'}
    try:
        raw = read_owned_file(root, local)
    except FileNotFoundError:
        return {**row, 'status': 'MISSING'}
    except OSError as exc:
        status = 'SYMLINK_OR_NON_DIRECTORY_REFUSED' if exc.errno in (errno.ELOOP, errno.ENOTDIR) else 'UNREADABLE'
        return {**row, 'status': status}
    except ValueError as exc:
        return {**row, 'status': 'UNRESOLVED', 'reason': str(exc)}
    if CREDENTIAL_PATTERN.search(raw.decode('utf-8', errors='ignore')):
        return {**row, 'status': 'CONTENT_QUARANTINE_REQUIRED'}
    return {**row, 'status': 'PRESENT_UNREVIEWED', 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}


def source_fidelity(markdown, *, source_ref='inline', expected_sha256=None, source_root=None):
    identity = pinned_source(markdown, source_ref=source_ref, expected_sha256=expected_sha256)
    metadata, metadata_status = frontmatter(markdown)
    requirements, artifacts = declarations(metadata)
    resources = [resource_requirement(row, source_root) for row in literal_references(markdown)]
    identity.update(declared_name=metadata.get('name'), declared_version=metadata.get('version'),
                    declared_author=metadata.get('author', metadata.get('authors')), declared_license=metadata.get('license'))
    bundle = {'skill': identity, 'resources': resources}
    identity['bundle_sha256'] = hashlib.sha256(json.dumps(bundle, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {'source_identity': identity, 'source_metadata': metadata, 'metadata_status': metadata_status,
            'requirements': requirements, 'resource_requirements': resources,
            'original_artifact_declarations': artifacts,
            'adapter': {'status': 'UNBOUND', 'capabilities_granted': [], 'execution_verified': False,
                        'reason': 'No reviewed original-skill executor, resource staging or independent task checks are bound.'}}
