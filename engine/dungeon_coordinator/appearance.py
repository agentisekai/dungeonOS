"""Room and board appearance for the Dungeon view: cosmetic only, never part of a room's behavior."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

_HEX = re.compile(r'#[0-9a-fA-F]{6}')
_DATA = re.compile(r'const DUNGEON_SPRITE_DATA=(\{.*?\});\n', re.S)


def _sprite_data() -> dict[str, Any]:
    text = (Path(__file__).resolve().parent / 'static' / 'sprites.js').read_text()
    match = _DATA.search(text)
    if not match:
        raise ValueError('Sprite data is unavailable')
    return json.loads(match.group(1))


_SPRITES = frozenset(_sprite_data()['sprites'])
_BACKGROUNDS = frozenset(_sprite_data()['backgrounds'])


def _builtin(value: Any, names: frozenset[str], what: str) -> str:
    if not isinstance(value, str) or not value.startswith('builtin:') or value[8:] not in names:
        raise ValueError(f'Unknown {what}; choose one from the built-in set')
    return value


def room_appearance(value: Any) -> dict[str, str] | None:
    """Normalize a room's appearance: {"sprite": "builtin:<name>", "tint": "#rrggbb"}, both optional."""
    if value is None or value == {}:
        return None
    if not isinstance(value, dict) or set(value) - {'sprite', 'tint'}:
        raise ValueError('Room appearance may only set sprite and tint')
    result = {}
    if value.get('sprite') is not None:
        result['sprite'] = _builtin(value['sprite'], _SPRITES, 'room sprite')
    if value.get('tint') is not None:
        if not isinstance(value['tint'], str) or not _HEX.fullmatch(value['tint']):
            raise ValueError('Room tint must be a #rrggbb color')
        result['tint'] = value['tint'].lower()
    return result or None


def board_appearance(value: Any) -> dict[str, str] | None:
    """Normalize a board's appearance: {"background": "builtin:<name>"}."""
    if value is None or value == {}:
        return None
    if not isinstance(value, dict) or set(value) - {'background'}:
        raise ValueError('Board appearance may only set background')
    if value.get('background') is None:
        return None
    return {'background': _builtin(value['background'], _BACKGROUNDS, 'board background')}
