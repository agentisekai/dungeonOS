"""Lossless, inert recovery of legacy mission-card dungeons into modules."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from .room_blueprints import validate_artifacts


def _field(text, name):
    match = re.search(r'^- \*\*' + re.escape(name) + r':\*\*\s*(.+)$', text, re.MULTILINE)
    if not match:
        raise ValueError('Missing mission-card field: ' + name)
    return match.group(1).strip().strip('`')


def read_legacy_dungeon(root, *, name):
    root = Path(root).resolve(strict=True)
    cards = sorted((root / 'rooms').glob('ROOM_*.md'))
    if not cards:
        raise ValueError('No legacy mission cards found')
    rooms, sources = [], {}
    for index, path in enumerate(cards, 1):
        if path.is_symlink():
            raise ValueError('Symlinked mission card')
        text = path.read_text()
        sources[str(path.relative_to(root))] = text
        sections = text.split('## ')
        inputs = re.findall(r'`((?:in|out)/[^`]+)`', next(s for s in sections if s.startswith('1. Starter Gear')))
        outputs = re.findall(r'^### [A-Z]\. `([^`]+)`', text, re.MULTILINE)
        if not inputs or not outputs:
            raise ValueError('Missing mission-card artifact contract')
        validate_artifacts(inputs, outputs, [])
        title = text.splitlines()[0].partition(': ')[2]
        deps = re.findall(r'room_\d+', _field(text, 'Depends On'))
        rooms.append({'room_id': f'room_{index:02d}', 'label': title,
            'purpose': _field(text, 'Task Input & Source'),
            'instructions': _field(text, 'Task Input & Source'),
            'mission': _field(text, 'Task Input & Source'), 'mode': 'model',
            'inputs': inputs, 'outputs': outputs, 'legacy_dependencies': deps,
            'depends_on': [int(d.split('_')[1]) for d in deps],
            'exit_gate': _field(text, 'What Success Looks Like'), 'checks': [],
            'required_adapter': _field(text, 'Preferred App / Tool'),
            'source_card': str(path), 'source_card_sha256': hashlib.sha256(text.encode()).hexdigest(),
            'output_contracts': {p: {'name': Path(p).name, 'kind': 'structured_data' if p.endswith('.json') else 'text',
                'required_state': 'validated', 'criteria': _field(text, 'What Success Looks Like')} for p in outputs}})
    for path in sorted((root / 'guards').glob('*.py')):
        if path.is_symlink():
            raise ValueError('Symlinked legacy guard')
        sources[str(path.relative_to(root))] = path.read_text()
    source = json.dumps(sources, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(source.encode()).hexdigest()
    return {'name': name, 'description': 'Recovered test dungeon; original missions and guards retained. Runner adapters and gates require review.',
        'module_type': 'dungeon', 'rooms': rooms, 'source': str(root),
        'source_key': hashlib.sha256(str(root).encode()).hexdigest(),
        'source_author': 'Unspecified (original mission cards retained)', 'source_version': digest,
        'source_sha256': digest, 'source_markdown': source, 'source_assets': sources,
        'library_id': '', 'qualification': 'RECOVERED_REQUIRES_ADAPTER_REVIEW',
        'test_evidence': [], 'historical_run_root': str(root),
        'excluded_from_import': ['sealed_eval', 'generated outputs', 'task datasets'],
        'workflow_eligible': False, 'installed': False, 'tools_granted': []}
