"""Owner-declared room data custody; generated content cannot grant provider access."""
import hashlib
import json
from pathlib import Path


def classification(room):
    value = room.get('data_classification', 'local-only')
    if value not in ('public', 'local-only') or not isinstance(value, str):
        raise ValueError('Room data_classification must be public or local-only')
    return value


def assert_public_content(value):
    """Hold known credential/hidden-record patterns; never silently rewrite a task."""
    from .chat_archive import _sanitize
    omissions = set()
    _sanitize(value, omissions, [0])
    if omissions:
        raise ValueError('Public provider input contains protected content; review it locally before sending')


def validate_public_rooms(rooms):
    """Conservatively include control dependencies; references are unclassified."""
    for index, room in enumerate(rooms, 1):
        if classification(room) != 'public':
            continue
        if room.get('library_ids') or room.get('phase_refs'):
            raise ValueError('Public rooms cannot include unclassified library or phase references')
        for dependency in room.get('depends_on', []):
            if type(dependency) is not int or not 1 <= dependency < index:
                raise ValueError('Public room dependency must identify a preceding producer')
            if classification(rooms[dependency - 1]) != 'public':
                raise ValueError('Public room depends on local-only data; review the producer classification first')


def host_room_blockers(config, room):
    from .models import room_model_route
    if room.get('station_id'):
        return []
    alias, _role = room_model_route(room)
    route = config['models'].get(alias, {})
    if route.get('provider') not in ('hermes', 'claude_cli'):
        return []
    blockers = []
    if config.get('host_public_workspace') is not True:
        blockers.append('This workspace needs owner opt-in before hosted model inference.')
    if classification(room) != 'public':
        blockers.append('Provider data permission is local-only. Review this room in Contract before selecting Public.')
    if route.get('inference_enabled') is not True:
        blockers.append('The configured host model route is disabled.')
    return blockers


def descriptor_path(room_id):
    return f'sealed_eval/{room_id}-data-policy.json'


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write_data_policy(workspace, room, inputs, card, rooms):
    """Pin the actual mission, declared artifacts, and available source bytes."""
    if classification(room) != 'public':
        return
    value = {'schema': 'room-data-policy-v1', 'room_id': room['id'],
             'classification': classification(room), 'card_sha256': _digest(card.read_bytes()),
             'inputs': list(inputs), 'outputs': list(room['outputs']),
             'source_hashes': {name: _digest((workspace / name).read_bytes())
                               for name in inputs if (workspace / name).is_file()},
             'producers': {rooms[n - 1]['id']: classification(rooms[n - 1])
                           for n in room.get('depends_on', [])},
             'producer_outputs': {rooms[n - 1]['id']: list(rooms[n - 1]['outputs'])
                                  for n in room.get('depends_on', [])}}
    raw = json.dumps(value, sort_keys=True)
    if len(raw.encode()) > 16384:
        raise ValueError('Public room data policy exceeds the bounded descriptor size')
    (workspace / descriptor_path(room['id'])).write_text(raw)


def pinned_data_classification(card, expected_guards, inputs, scope_io, *, producer_receipts=None):
    """Only a sealed, admission-pinned descriptor can authorize a public send."""
    from .worker import checked_path
    root = Path(card.workspace_root)
    rel = descriptor_path(card.room_id)
    path = checked_path(root, rel)
    expected = (expected_guards or {}).get(card.room_id + ':' + rel)
    if not path.exists():
        if expected is not None:
            raise ValueError('Room data policy disappeared after admission')
        return 'local-only'
    raw = path.read_bytes()
    if len(raw) > 16384 or expected != _digest(raw):
        raise ValueError('Room data policy changed after admission')
    value = json.loads(raw)
    fields = {'schema', 'room_id', 'classification', 'card_sha256', 'inputs', 'outputs', 'source_hashes', 'producers', 'producer_outputs'}
    if (not isinstance(value, dict) or set(value) != fields
            or value['schema'] != 'room-data-policy-v1' or value['room_id'] != card.room_id
            or value['card_sha256'] != _digest(Path(card.card_path).read_bytes())
            or value['inputs'] != list(card.starter_gear) or value['outputs'] != list(card.declared_loot)):
        raise ValueError('Room data policy differs from its admitted mission/artifacts')
    if not isinstance(value['source_hashes'], dict) or not isinstance(value['producers'], dict):
        raise ValueError('Invalid room data policy provenance')
    actual = {scope_io['inputs'][local]: _digest(content) for local, content in inputs}
    if set(actual) != set(card.starter_gear):
        raise ValueError('Room data policy does not cover the actual model input slice')
    for name, digest in value['source_hashes'].items():
        if name not in card.starter_gear or actual.get(name) != digest:
            raise ValueError('Public source data changed after admission')
    result = classification({'data_classification': value['classification']})
    if result == 'public' and any(v != 'public' for v in value['producers'].values()):
        raise ValueError('Public room has an unclassified producer')
    if result == 'public':
        _verify_produced_inputs(value, actual, producer_receipts or {})
        assert_public_content({'mission': Path(card.card_path).read_text(),
                               'inputs': [content.decode('utf-8') for _, content in inputs]})
    return result


def _verify_produced_inputs(policy, actual, receipts):
    outputs = policy['producer_outputs']
    if not isinstance(outputs, dict) or set(outputs) != set(policy['producers']):
        raise ValueError('Public producer artifact provenance is incomplete')
    for name, digest in actual.items():
        if name in policy['source_hashes']:
            continue
        owners = [producer for producer, paths in outputs.items() if name in paths]
        if len(owners) != 1 or receipts.get(owners[0], {}).get(name) != digest:
            raise ValueError('Public input differs from the verified producer artifact')


def producer_artifact_receipts(root, job_id):
    """Read local gate hashes only; gate diagnostics never become provider context."""
    from .worker import checked_path
    path = checked_path(root, 'jobs/' + job_id + '/events.jsonl')
    if not path.exists():
        return {}
    if path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError('Producer receipt stream exceeds the public custody reader limit')
    result = {}
    for line in path.read_text().splitlines():
        event = json.loads(line)
        if event.get('event') == 'gate_completed' and type(event.get('exit_code')) is int and event['exit_code'] == 0:
            result[event['room_id']] = event.get('stored_artifact_hashes') or {}
    return result
