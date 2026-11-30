"""Content-addressed skill board history. Saving a candidate never promotes it."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import uuid


def archive_revision(root: Path, board: dict) -> dict:
    stable = deepcopy(board)
    for key in ('revision_id', 'updated_at', 'edge_details', 'run_readiness', 'normal_use_readiness'):
        stable.pop(key, None)
    for room in stable.get('rooms', []):
        room.pop('telemetry', None)
        room.pop('ui', None)
        room.pop('decision_node_id', None)
    revision = hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()
    path = root / 'skill-versions' / f'{revision}.json'
    path.parent.mkdir(exist_ok=True)
    result = {**deepcopy(board), 'revision_id': revision}
    # Exclusive creation retains the exact first snapshot for each semantic revision.
    try:
        with path.open('x', encoding='utf-8') as stream:
            json.dump(result, stream, indent=2)
    except FileExistsError:
        pass
    return result


def read_revision(root: Path, revision: str) -> dict:
    if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{64}', revision):
        raise ValueError('Invalid skill revision ID')
    return json.loads((root / 'skill-versions' / f'{revision}.json').read_text())


def fork_board(root: Path, board: dict, label: str = '') -> dict:
    original = archive_revision(root, board)
    fork = deepcopy(original)
    fork['parent_revision_id'] = original['revision_id']
    fork['dungeon_id'] = f"{board['dungeon_id'][:80]}_fork_{uuid.uuid4().hex[:12]}"
    fork['label'] = str(label or f"{board.get('label', 'Skill')} fork")[:160]
    return fork
