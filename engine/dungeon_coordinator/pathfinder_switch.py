"""Pathfinder's switch and label. Two settings; with neither set nothing changes.

"pathfinder": "off" keeps Pathfinder from starting anywhere. "pathfinder_label" is a sentence shown wherever
Pathfinder acts in the chat and a mark on the modules it saves. See join/apply_pathfinder_switch.py."""

OFF_WHY = 'Pathfinder is switched off on this install ("pathfinder": "off" in the settings)'
_OFF = ('off', 'false', 'no', '0')


def _config(service):
    return getattr(service, 'config', None) or {}


def is_on(service):
    return str(_config(service).get('pathfinder') or 'on').strip().lower() not in _OFF


def require_on(service):
    if not is_on(service):
        raise ValueError(OFF_WHY)


def label(service):
    return str(_config(service).get('pathfinder_label') or '').strip()


def labelled(service, content):
    """A chat message that mentions Pathfinder carries the label once."""
    note = label(service)
    if note and is_on(service) and isinstance(content, str) and 'Pathfinder' in content and note not in content:
        return content.rstrip() + '\n\n' + note
    return content


def label_reply(service, result):
    """The door's own immediate answer ("I have sent a Pathfinder ...") carries the label too."""
    if isinstance(result, dict) and isinstance(result.get('reply'), str):
        said = labelled(service, result['reply'])
        if said != result['reply']:
            return {**result, 'reply': said}
    return result


def made_by(service):
    return 'pathfinder-alpha' if label(service) else 'pathfinder'


def path_label(service, name):
    return ('Path (alpha) \u00b7 ' if label(service) else 'Path \u00b7 ') + name


def off_reply(service, ms=None):
    """None while Pathfinder is on. Switched off: the reply for a request no saved module does."""
    if is_on(service):
        return None
    names = []
    try:
        listed = service.dungeon_map.list_boards()
        rows = listed.get('boards') if isinstance(listed, dict) else listed
        for row in rows or []:
            name = str((row or {}).get('label') or '').strip() if isinstance(row, dict) else ''
            if name and name not in names:
                names.append(name)
    except Exception:  # noqa: BLE001  the list is a courtesy; the answer stands without it
        names = []
    have = (' Saved modules: ' + '; '.join(names[:12]) + '.') if names else ''
    return {'reply': 'No saved module does that job, and Pathfinder is switched off on this install, so nothing was started.' + have,
            'source': 'owl-front-door', 'front_door': {'fit': 'none', 'state': 'PATHFINDER_OFF', 'ms': ms}}
