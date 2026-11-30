"""Verified Scout artifact custody and delivery, separate from normal-use qualification."""
import base64
import hashlib
from pathlib import Path
import re

from dsh.contracts import validate_safe_rel_path
from .worker import checked_path

FILE_LIMIT = 1024 * 1024
TOTAL_LIMIT = 8 * 1024 * 1024
_RUN = re.compile(r'pf_[a-f0-9]{12}')


def _eligible(run):
    if (run.get('status') != 'cleared' or run.get('execution_purpose') != 'test'
        or run.get('qualification') != 'SCOUT_TEST_ONLY' or run.get('workflow_eligible') is not False
        or run.get('evidence_kind') != 'scout_execution'):
        raise ValueError('Only actual cleared Test-only Scout execution has deliverable artifacts')


def _checkpoint(run, work_dir):
    run_id = run.get('run_id')
    if not isinstance(run_id, str) or not _RUN.fullmatch(run_id):
        raise ValueError('Scout artifact run identity is invalid')
    root = Path(work_dir).absolute()
    if root.is_symlink():
        raise ValueError('Scout workspace root cannot be a symlink')
    path = Path(run['checkpoint_dir']).absolute()
    relative = path.relative_to(root).as_posix()
    validate_safe_rel_path(relative)
    if not relative.startswith(run_id + '/'):
        raise ValueError('Scout checkpoint is outside its run workspace')
    checkpoint = checked_path(root, relative)
    if not checkpoint.is_dir():
        raise ValueError('Scout verified checkpoint is missing')
    return checkpoint


def _declared(run):
    required = run.get('required_room_ids')
    completed = run.get('completed_rooms') or []
    if not isinstance(required, list) or not 1 <= len(required) <= 256 or len(set(required)) != len(required):
        raise ValueError('Scout delivery requires explicit unique required rooms')
    if not set(required).issubset(completed):
        raise ValueError('Required Scout rooms did not all complete')
    rooms = run['rooms']
    prerequisites = {dep for rid in required for dep in rooms[rid].get('requires_completed_rooms', [])}
    plan = run.get('nemesis_plan')
    deliverables = {row['path'] for row in plan['deliverables']} if plan else None
    declared, seen = [], set()
    for rid in required:
        outputs = rooms[rid]['outputs']
        if not outputs:
            raise ValueError('Scout room has no declared artifacts')
        for output in outputs:
            validate_safe_rel_path(output)
            if not output.startswith('out/') or output.casefold() in seen:
                raise ValueError('Scout outputs are ambiguous or outside out/')
            seen.add(output.casefold())
            terminal = output in deliverables if deliverables is not None else rid not in prerequisites
            declared.append({'room_id': rid, 'path': output, 'role': 'terminal' if terminal else 'intermediate'})
    if len(declared) > 256:
        raise ValueError('Scout artifact count exceeds delivery limit')
    return declared


def _read(checkpoint, item):
    path = checked_path(checkpoint, item['path'])
    if not path.is_file() or path.stat().st_size > FILE_LIMIT:
        raise ValueError('Scout artifact missing or exceeds 1 MiB delivery limit')
    with path.open('rb') as source:
        raw = source.read(FILE_LIMIT + 1)
    if len(raw) > FILE_LIMIT:
        raise ValueError('Scout artifact exceeds 1 MiB delivery limit')
    return raw


def _identity(item, raw):
    digest = hashlib.sha256(raw).hexdigest()
    identity = hashlib.sha256((item['room_id'] + ':' + item['path'] + ':' + digest).encode()).hexdigest()
    return {**item, 'bytes': len(raw), 'sha256': digest, 'artifact_id': identity}


def capture_scout_artifacts(run, work_dir):
    """Capture only now, at successful execution; never retroactively bless legacy files."""
    try:
        _eligible(run)
        checkpoint = _checkpoint(run, work_dir)
        manifest, total = [], 0
        for item in _declared(run):
            raw = _read(checkpoint, item)
            total += len(raw)
            if total > TOTAL_LIMIT:
                raise ValueError('Scout artifacts exceed 8 MiB total delivery limit')
            manifest.append(_identity(item, raw))
        return {'artifact_manifest': manifest, 'delivery_holds': []}
    except (ValueError, OSError, KeyError, TypeError) as error:
        return {'artifact_manifest': [], 'delivery_holds': ['Scout delivery held: ' + str(error)[:300]]}


def _request_binding(record, run):
    from .prepared_scout import _manifest
    provenance = run.get('prepared_request') or {}
    if (record.get('mode') != 'test' or record.get('scout_state') != 'RECORDED'
        or record.get('scout_run_id') != run.get('run_id')
        or provenance.get('source_request_id') != record['request_id']
        or run.get('board_id') != record.get('board_id')
        or provenance.get('board_revision_id') != record.get('board_revision_id')):
        raise ValueError('Scout results are not bound to this prepared Test request and board revision')
    if (provenance.get('input_manifest') != _manifest(record, record['starter_files'])
        or provenance.get('requirement_documents') != record.get('requirement_documents')
        or set(provenance.get('required_room_ids') or []) != set(record.get('room_versions') or {})
        or provenance.get('required_room_ids') != run.get('required_room_ids')):
        raise ValueError('Scout prepared source input or room custody does not match the request')


def verified_scout_files(run, work_dir):
    """Read only captured files whose bytes still match their verified identities."""
    _eligible(run)
    if run.get('delivery_holds') or not run.get('artifact_manifest'):
        raise ValueError('Scout run has delivery holds or lacks a captured artifact manifest')
    checkpoint = _checkpoint(run, work_dir)
    declared, manifest = _declared(run), run['artifact_manifest']
    if not isinstance(manifest, list) or len(manifest) != len(declared):
        raise ValueError('Scout artifact manifest does not match declared outputs')
    files, total = [], 0
    for item, expected in zip(declared, manifest, strict=True):
        raw = _read(checkpoint, item)
        total += len(raw)
        if total > TOTAL_LIMIT or _identity(item, raw) != expected:
            raise ValueError('Scout artifact changed after verification or exceeds delivery budget')
        files.append({**expected, 'base64': base64.b64encode(raw).decode()})
    return files


def request_scout_results(service, record):
    """Rehash captured declared artifacts without probing executors or issuing smoke reports."""
    result = {'ready': False, 'state': 'SCOUT_DELIVERY_HELD', 'files': [],
              'run_id': record.get('scout_run_id'), 'qualification': 'SCOUT_TEST_ONLY',
              'workflow_eligible': False, 'evidence_kind': 'scout_execution'}
    try:
        run = service.pathfinder.get_run(record['scout_run_id'])
        _eligible(run)
        _request_binding(record, run)
        files = verified_scout_files(run, service.pathfinder.work_dir)
        result.update(ready=True, state='CLEARED', files=files, delivery_holds=[])
    except (ValueError, OSError, KeyError, TypeError) as error:
        result['delivery_holds'] = ['Scout delivery held: ' + str(error)[:300]]
    return result
