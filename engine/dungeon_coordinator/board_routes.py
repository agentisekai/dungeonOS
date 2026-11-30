"""Versioned room-instance identities and AND dependencies for saved playground maps."""
import hashlib
import json

from .room_categories import room_purpose
from .output_search import output_artifacts, search_readiness


def board_node_id(board_id, room):
    contract = {k: room.get(k) for k in ('purpose', 'mission', 'instructions', 'inputs', 'outputs', 'checks', 'output_contracts', 'exit_gate', 'model_tier', 'sandbox', 'station_id', 'implementation_sha256', 'implementation_state', 'gate_station_id', 'part_source')}
    digest = hashlib.sha256(json.dumps(contract, sort_keys=True).encode()).hexdigest()[:12]
    return f"board:{board_id}:{room['id']}:{digest}"


def collect_board_routes(root):
    nodes, successors = {}, {}
    for path in sorted((root / 'boards').glob('*.json')):
        board = json.loads(path.read_text())
        board_id = board.get('dungeon_id') or path.stem
        local = {}
        for room in board.get('rooms', []):
            node_id = board_node_id(board_id, room)
            local[room['id']] = node_id
            nodes[node_id] = {**room_purpose(room), 'output_artifacts': output_artifacts(room), 'readiness': search_readiness(room), 'executor': 'unbound' if room.get('mode') == 'unbound' or room.get('implementation_state') == 'UNBOUND' else 'script' if room.get('station_id') else 'model', 'node_id': node_id, 'board_id': board_id, 'board_room_id': room['id'],
                              'module_id': room.get('module_id'), 'room_id': room.get('module_room_id'),
                              'label': room.get('label') or room['id'], 'purpose': room.get('purpose') or room.get('mission') or room.get('exit_gate') or '',
                              'module_label': board.get('label') or board_id,
                              'qualification': room.get('qualification') or 'BOARD_DRAFT'}
        by_id = {r['id']: r for r in board.get('rooms', [])}
        for room in board.get('rooms', []):
            for dep in room.get('depends_on', []):
                source = dep.split('.', 1)[0]
                if source in local:
                    artifact = dep.partition('.')[2]
                    if artifact and artifact not in by_id[source].get('outputs', []):
                        nodes[local[source]].setdefault('binding_issues', []).append({'target': local[room['id']], 'artifact': artifact})
                        continue
                    successors.setdefault(local[source], []).append(local[room['id']])
                    if not artifact and source in (room.get('dependency_only') or []):
                        nodes[local[room['id']]].setdefault('control_predecessors', []).append(local[source])
    return nodes, successors
