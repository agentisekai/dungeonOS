"""One explicitly approved, proposal-only subscription turn for a held Pathfinder run."""
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re

from .artifact_protocol import normalize_artifacts
from .declarative_gates import _GATE_KINDS
from .run_privacy import configuration_holds, issue_external_artifact_context, settings
from .scout_progress import write_run_receipt
from .scout_results import _checkpoint

_OUTPUT = 'out/next-path.json'
_SHAPE = {_OUTPUT: {'type': 'object', 'required': ['strategy', 'reason']}}
_PROPOSAL_ROOM = 'pathfinder-andon-proposal'


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _held_room(run):
    if (run.get('status') != 'held' or run.get('execution_purpose') != 'test'
            or run.get('qualification') != 'SCOUT_TEST_ONLY' or run.get('evidence_kind') != 'scout_execution'
            or run.get('workflow_eligible') is not False):
        raise ValueError('A subscription proposal requires a held Pathfinder Test')
    trace = run.get('trace') or []
    event = trace[-1] if trace else {}
    rid = event.get('room_id')
    room = (run.get('rooms') or {}).get(rid)
    if (event.get('action') != 'ANDON' or event.get('ok') is not False or not room or not run.get('last_checkpoint')
            or event.get('checkpoint_room_id') != run['last_checkpoint']):
        raise ValueError('A subscription proposal requires an ANDON at the retained checkpoint')
    return room


def _structure(room):
    inputs, outputs, checks = room['inputs'], room['outputs'], room['checks']
    modes = ['split-room', 'review-locally']
    if len(inputs) == len(outputs) == 1 and any(
        check['kind'] == 'bytes_equal_input' and check['path'] == outputs[0]
        and check.get('expected') == {'input': inputs[0]} for check in checks
    ):
        modes.insert(0, 'artifact-copy')
    return {'executor': 'registered station' if room.get('mode') == 'station' else 'model',
            'input_count': len(inputs), 'output_count': len(outputs),
            'gate_types': sorted({check['kind'] for check in checks if check['kind'] in _GATE_KINDS}),
            'allowed_strategies': modes}


def _packet(structure):
    return (
        'A Pathfinder Test stopped at an ANDON. Recommend one next path for human review. '
        'Preserve the current checkpoint, every existing gate and the required outputs. '
        'Choose exactly one allowed strategy. artifact-copy means use the registered byte-preserving '
        'copy station. split-room means separate smaller local rooms with independent checks. '
        'review-locally means ask the owner to inspect the gate against the retained checkpoint. '
        'Give a short reason without asking for task contents, and return only strategy and reason '
        'in the declared proposal file.\nRoom structure: ' + json.dumps(structure, sort_keys=True)
    )


def _receipt(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except json.JSONDecodeError:
        # A concurrent reserver may have created the file but not finished its write.
        return {'state': 'reserved'}


def _review(service, run_id):
    if not isinstance(run_id, str) or not re.fullmatch(r'pf_[a-f0-9]{12}', run_id):
        raise ValueError('Select a Pathfinder run')
    run = service.pathfinder.get_run(run_id)
    if run.get('run_id') != run_id:
        raise ValueError('The saved Pathfinder receipt belongs to another run')
    structure = _structure(_held_room(run))
    _checkpoint(run, service.pathfinder.work_dir)
    packet = _packet(structure)
    holds = configuration_holds(service.config)
    routes = {alias: route for alias, route in service.config['models'].items()
              if route.get('provider') == 'claude_cli' and route.get('inference_enabled') is True}
    if not routes:
        holds.append('No enabled native Claude subscription route is configured.')
    path = service.pathfinder.runs_dir / ('andon_' + run_id + '.json')
    preview = {'run_id': run_id, 'packet': packet, 'holds': holds,
               'routes': [{'alias': alias, 'model': route['model']} for alias, route in sorted(routes.items())],
               'preview_sha256': _digest({'run_sha256': _digest(run), 'packet': packet,
                                          'routes': routes, 'privacy': settings(service.config), 'holds': holds}),
               'receipt': _receipt(path)}
    return preview, path, structure['allowed_strategies']


def preview_andon(service, payload):
    if set(payload) != {'run_id'}:
        raise ValueError('A subscription preview accepts only the Pathfinder run ID')
    return _review(service, payload['run_id'])[0]


def _reserve(path, receipt):
    if path.parent.is_symlink():
        raise ValueError('The ANDON receipt directory cannot be a symlink')
    try:
        with path.open('x', encoding='utf-8') as stream:
            json.dump(receipt, stream)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        return False
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return True


def _approved_turn(service, preview, alias, path, strategies):
    privacy_context = issue_external_artifact_context(
        service, room_id=_PROPOSAL_ROOM, scope_id='pathfinder-andon/' + preview['run_id'],
        worker_root=path.parent,
    )
    result = service.models.generate(
        alias, 'room-reviewer', preview['packet'], output_paths=(_OUTPUT,),
        output_shapes=_SHAPE, room_id=_PROPOSAL_ROOM, data_classification='public',
        privacy_context=privacy_context,
    )
    canonical, _ = normalize_artifacts(result['text'], (_OUTPUT,), _SHAPE)
    proposal = json.loads(json.loads(canonical)['files'][_OUTPUT])
    reason = proposal['reason']
    if (set(proposal) != {'strategy', 'reason'} or proposal['strategy'] not in strategies
            or not isinstance(reason, str) or not 0 < len(reason.strip()) <= 600):
        raise ValueError('The subscription response did not match the reviewed proposal contract')
    return {'state': 'proposal_ready', 'proposal': proposal, 'usage': result.get('usage') or {}}


def request_andon(service, payload):
    if set(payload) != {'run_id', 'alias', 'preview_sha256'}:
        raise ValueError('Review the exact subscription preview and select a route')
    preview, path, strategies = _review(service, payload['run_id'])
    alias, digest = payload['alias'], payload['preview_sha256']
    if not isinstance(digest, str) or not digest.isascii() or not compare_digest(digest, preview['preview_sha256']):
        raise ValueError('The held run or subscription configuration changed. Review the preview again.')
    if preview['holds']:
        raise ValueError(' '.join(preview['holds']))
    if not any(route['alias'] == alias for route in preview['routes']):
        raise ValueError('Select a configured subscription route')
    receipt = {'run_id': preview['run_id'], 'alias': alias, 'preview_sha256': digest, 'state': 'reserved'}
    if not _reserve(path, receipt):
        return _receipt(path) or receipt
    try:
        receipt.update(_approved_turn(service, preview, alias, path, strategies))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        # The reservation is retained even if the provider outcome is uncertain.
        receipt['state'] = 'proposal_failed'
    write_run_receipt(path, receipt)
    return receipt
