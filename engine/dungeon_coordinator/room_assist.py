"""Fox helps shape one room: it proposes changes to a few safe fields, and the person accepts or undoes them.

Fox never changes what runs (the registered script) or the gate command; those stay in All settings.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import uuid
from typing import Any

from .handoffs import KINDS
from .models import front_desk_model

_PATH = re.compile(r'[A-Za-z0-9._/-]{1,200}')
_SCHEMA = {
    'type': 'object',
    'properties': {
        'reply': {'type': 'string'},
        'changes': {
            'type': 'object',
            'properties': {
                'label': {'type': 'string'},
                'purpose': {'type': 'string'},
                'mission': {'type': 'string'},
                'inputs': {'type': 'array', 'items': {'type': 'string'}},
                'outputs': {'type': 'array', 'items': {'type': 'string'}},
                'input_contracts': {'type': 'object'},
                'output_contracts': {'type': 'object'},
                'checks': {'type': 'array', 'items': {'type': 'object'}},
            },
        },
    },
    'required': ['reply', 'changes'],
}
NO_MODEL = ("Fox has no model connected yet, so it can't suggest changes. "
            "Turn on a front-desk model in Model connections, or edit the room in All settings.")


def _path(value: Any) -> str:
    if not isinstance(value, str) or not _PATH.fullmatch(value) or value.startswith('/') or '..' in value.split('/'):
        raise ValueError(f'Unsafe file path: {value!r}')
    return value


def _paths(value: Any) -> list[str]:
    if not isinstance(value, list) or not 0 < len(value) <= 12:
        raise ValueError('Expected 1-12 file paths')
    return list(dict.fromkeys(_path(item) for item in value))


def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Expected text')
    return value.strip()[:limit]


def _mission(value, room, _changes):
    if room.get('station_id'):
        raise ValueError('A script room runs fixed code; change its script in All settings')
    return _text(value, 8000)


def _port_contracts(value, room, changes, direction):
    if not isinstance(value, dict):
        raise ValueError(f'Expected one description per {direction} file')
    ports = direction + 's'
    existing = room.get(direction + '_contracts') or {}
    allowed = changes.get(ports) or room.get(ports) or []
    output = direction == 'output'
    fields = (('format', 32), ('description', 1000)) if output else (
        ('question', 300), ('name', 160), ('description', 1000))
    contracts = {}
    for path, contract in value.items():
        if path not in allowed or not isinstance(contract, dict):
            continue
        item = {}
        if output:
            item['name'] = _text(contract.get('name') or path.split('/')[-1], 160)
            if contract.get('kind') in KINDS:
                item['kind'] = contract['kind']
        for field, limit in fields:
            text = contract.get(field)
            if isinstance(text, str) and text.strip():
                item[field] = text.strip()[:limit]
        if item:
            contracts[path] = {**(existing.get(path) or {}), **item}
    return contracts or None


def _checks(value, room, changes):
    from .declarative_gates import validate_checks

    if not isinstance(value, list):
        raise ValueError('Expected a list of checks')
    return validate_checks(value, changes.get('outputs') or room.get('outputs') or [])


_CHANGE_HANDLERS = {
    'label': lambda value, _room, _changes: _text(value, 120),
    'purpose': lambda value, _room, _changes: _text(value, 600),
    'mission': _mission,
    'inputs': lambda value, _room, _changes: _paths(value),
    'outputs': lambda value, _room, _changes: _paths(value),
    'input_contracts': lambda value, room, changes: _port_contracts(value, room, changes, 'input'),
    'output_contracts': lambda value, room, changes: _port_contracts(value, room, changes, 'output'),
    'checks': _checks,
}
ASSIST_FIELDS = tuple(_CHANGE_HANDLERS)


def clean_changes(raw: Any, room: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Validate proposed ports before their descriptions and checks."""
    changes: dict[str, Any] = {}
    if not isinstance(raw, dict):
        return changes, ['Fox returned no usable changes']
    rejected = {key: 'Fox can only change the name, job, files, descriptions and checks'
                for key in raw if key not in _CHANGE_HANDLERS}
    for key, apply in _CHANGE_HANDLERS.items():
        if key not in raw:
            continue
        try:
            value = apply(raw[key], room, changes)
            if value is not None:
                changes[key] = value
        except (ValueError, TypeError, KeyError) as error:
            rejected[key] = str(error)
    return changes, [f'{key}: {rejected[key]}' for key in raw if key in rejected]


def _room_brief(board: dict[str, Any], room: dict[str, Any]) -> dict[str, Any]:
    labels = {r['id']: r.get('label') or r['id'] for r in board['rooms']}
    receives = sorted({labels.get(str(dep).split('.', 1)[0], '?') for dep in room.get('depends_on') or []})
    feeds = sorted({labels[r['id']] for r in board['rooms']
                    if any(str(dep).split('.', 1)[0] == room['id'] for dep in r.get('depends_on') or [])})
    brief = {key: room.get(key) for key in ('label', 'purpose', 'purpose_category', 'mission', 'inputs', 'outputs',
                                            'output_contracts', 'checks', 'station_id')}
    return {**brief, 'receives_from': receives, 'feeds': feeds}


def room_assist(service, room_id: Any, message: Any, history: Any = None) -> dict[str, Any]:
    if not isinstance(message, str) or not 0 < len(message.strip()) <= 2000:
        raise ValueError('Tell Fox what this room should do (up to 2000 characters)')
    board = service.dungeon_map.load()
    room = next((r for r in board['rooms'] if r['id'] == room_id), None)
    if room is None:
        raise ValueError('Unknown room on the active board')
    turns = [{'role': t.get('role'), 'text': str(t.get('text', ''))[:1500]} for t in (history or [])[-8:]
             if isinstance(t, dict) and t.get('role') in ('person', 'owl')]
    prompt = json.dumps({
        'task': ('Help the person shape this dungeon room through conversation. Ask one short question when '
                 'something important is unclear. When you can improve the room, propose changes. Explain in '
                 'plain words, without jargon.'),
        'room': _room_brief(board, room),
        'you_may_change': list(ASSIST_FIELDS),
        'about_inputs': ('For each input the person provides themselves, input_contracts[path].question is the plain '
                         'question shown to them, such as "What kind of picture do you want?" or "What app should we test?".'),
        'rules': ['Input and output values are relative file paths such as in/notes.md or out/report.json.',
                  'Each check is {"path", "kind", "expected"} with kind one of text_equals, numeric_equals, '
                  'json_equals, contains_all, not_contains, regex_match, json_required_keys, json_subset, non_empty.',
                  'Give exactly one check per output file.',
                  'For non_empty, expected is the minimum size in bytes (an integer, at least 1).',
                  'Leave changes empty when you are only asking a question.'],
        'conversation': turns,
        'message': message.strip(),
    })
    try:
        event = service.models.generate(front_desk_model(service.config), 'owl', prompt, response_schema=_SCHEMA)
    except (KeyError, ValueError) as error:
        if isinstance(error, KeyError) or 'Inference disabled' in str(error):
            return {'reply': NO_MODEL, 'changes': {}, 'skipped': [], 'model_connected': False}
        raise
    try:
        parsed = json.loads(event.get('text') or '{}')
    except ValueError:
        parsed = {'reply': str(event.get('text') or '')[:2000], 'changes': {}}
    changes, skipped = clean_changes(parsed.get('changes'), room)
    return {'reply': str(parsed.get('reply') or '')[:2000], 'changes': changes, 'skipped': skipped,
            'model_connected': True}


def station_source(station_id: str) -> dict[str, Any]:
    """Read-only source of a registered script, for the Under the hood view."""
    from .stations import get_station
    station = get_station(station_id)
    script = Path(station['script_file']).resolve()
    scripts_dir = (Path(__file__).resolve().parent / 'station_scripts').resolve()
    if script.parent != scripts_dir or not script.is_file():
        raise ValueError('Script source is unavailable')
    return {'station_id': station['station_id'], 'label': station['label'], 'sha256': station['sha256'],
            'description': station['description'], 'source': script.read_text()[:200_000]}


def _first_sentence(text: str, limit: int) -> str:
    first = re.split(r'(?<=[.!?])\s', text.strip(), maxsplit=1)[0]
    return first[:limit]


_NAME_STOP = {'from', 'into', 'for', 'with', 'using', 'of', 'by', 'to', 'and', 'so', 'that'}


def _name_from(text: str) -> str:
    """A short room name from the start of the description, ending before a joining word."""
    words = []
    for word in re.findall(r"[A-Za-z0-9'-]+", text):
        if (words and word.lower() in _NAME_STOP) or len(words) == 5:
            break
        words.append(word)
    name = (' '.join(words) or 'New room')[:60]
    return name[0].upper() + name[1:]


_GENERIC_NAMES = {'new room', 'room', 'untitled', 'untitled room', 'my room', 'new', 'test room'}

_DRAFT_EXAMPLE = {
    'reply': 'I drafted the room. Should the bullets keep the order of the note?',
    'changes': {
        'label': 'Note summarizer',
        'purpose': 'Summarize a note into three short bullet points.',
        'mission': 'Read in/note.md and write exactly three bullet points that capture its main ideas to out/summary.md.',
        'inputs': ['in/note.md'],
        'outputs': ['out/summary.md'],
        'input_contracts': {'in/note.md': {'question': 'Which note should be summarized?'}},
        'checks': [{'path': 'out/summary.md', 'kind': 'non_empty', 'expected': 1}],
    },
}


def draft_prompt(description: str, anchor: dict[str, Any] | None = None) -> str:
    """The request Fox gets for a new room: the person's words first, then one worked example."""
    receives = None
    if anchor:
        receives = {'room': anchor.get('label') or anchor['id'], 'file': (anchor.get('outputs') or [None])[0]}
    return json.dumps({
        'what_the_room_should_do': description,
        'task': ('Design this room now from what_the_room_should_do. Fill every field in changes: a short label, '
                 'a one-line purpose, clear mission instructions, input files, output files, a plain question '
                 'for each input the person provides, and exactly one check per output file. Do not ask what '
                 'the room should do; it is given above. In reply, say what you drafted and ask at most one '
                 'short question about a detail.'),
        'receives_from_another_room': receives,
        'file_paths': 'relative, such as in/brief.md or out/flyer.pdf; keep the received file as an input',
        'check_kinds': ['text_equals', 'numeric_equals', 'json_equals', 'contains_all', 'not_contains',
                        'regex_match', 'json_required_keys', 'json_subset',
                        'non_empty (expected = minimum size in bytes, an integer of at least 1)'],
        'example_for_a_different_room': _DRAFT_EXAMPLE,
    })


def new_room_from_description(service, description: Any, after_room_id: Any = None) -> dict[str, Any]:
    """Make a room from what the person says it should do; Fox drafts the details when a model is connected."""
    if not isinstance(description, str) or not 0 < len(description.strip()) <= 2000:
        raise ValueError('Say what this room should do (up to 2000 characters)')
    description = description.strip()
    store = service.dungeon_map
    board = store.load()
    anchor = next((r for r in board['rooms'] if r['id'] == after_room_id), None) if after_room_id else None
    if after_room_id and anchor is None:
        raise ValueError('The room to connect after is no longer on this board')
    rid = 'room_' + uuid.uuid4().hex[:8]
    handoff = (anchor.get('outputs') or [None])[0] if anchor else None
    room = {
        'id': rid, 'label': _name_from(description), 'skill': 'custom/room',
        'model_tier': 'system_1_local', 'sandbox': 'ro', 'exit_gate': 'exit 0',
        'purpose': _first_sentence(description, 600), 'mission': description,
        'inputs': [handoff] if handoff else [], 'outputs': ['out/result.md'],
        'depends_on': [f"{anchor['id']}.{handoff}"] if handoff else [],
    }
    owl = {'reply': '', 'model_connected': False, 'skipped': []}
    prompt = draft_prompt(description, anchor)
    try:
        event = service.models.generate(front_desk_model(service.config), 'owl', prompt, response_schema=_SCHEMA)
        parsed = json.loads(event.get('text') or '{}')
        changes, skipped = clean_changes(parsed.get('changes'), room)
        if changes.get('label', '').strip().lower() in _GENERIC_NAMES:
            changes.pop('label')
        if handoff and 'inputs' in changes and handoff not in changes['inputs']:
            changes['inputs'] = [handoff, *changes['inputs']][:12]
        room.update(changes)
        owl = {'reply': str(parsed.get('reply') or '')[:2000], 'model_connected': True, 'skipped': skipped}
    except (KeyError, ValueError) as error:
        if not (isinstance(error, KeyError) or 'Inference disabled' in str(error)):
            raise
        owl['reply'] = ('I made the room from your description. ' + NO_MODEL)
    x = (anchor or {}).get('ui', {}).get('x', 40) + (320 if anchor else 0)
    y = (anchor or {}).get('ui', {}).get('y', 40)
    while any(abs(r['ui']['x'] - x) < 260 and abs(r['ui']['y'] - y) < 160 for r in board['rooms']):
        y += 180
    room['ui'] = {'x': x, 'y': y}
    board['rooms'].append(room)
    saved = store.save(board)
    return {'room_id': rid, 'board': saved, 'owl': owl}
