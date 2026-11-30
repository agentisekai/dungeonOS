"""Bounded conversational context; prior chat never grants execution authority."""
from copy import deepcopy
import json


def conversation_history(value):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 12:
        raise ValueError('Conversation context must contain at most 12 prior messages')
    for turn in value:
        if (not isinstance(turn, dict) or set(turn) != {'role', 'content'}
                or turn['role'] not in ('user', 'assistant')
                or not isinstance(turn['content'], str) or not turn['content'].strip()):
            raise ValueError('Conversation context accepts only user and assistant text')
    if len(json.dumps(value, ensure_ascii=False).encode()) > 8192:
        raise ValueError('Conversation context is too long; start a fresh conversation')
    return deepcopy(value)


def _room_facts(room):
    keep = ('id', 'label', 'mode', 'station_id', 'model', 'inputs', 'outputs', 'checks', 'depends_on', 'purpose_category')
    facts = {key: room[key] for key in keep if room.get(key) not in (None, '', [])}
    mission = room.get('instructions') or room.get('mission') or ''
    if mission:
        facts['mission'] = str(mission)[:1200]
    return facts


def owl_facts(service, room_id=None):
    """Small, read-only facts Fox may quote: the active board, the room open on the page, the latest jobs."""
    facts = {}
    try:
        board = service.dungeon_map.load()
        facts['active_board'] = {
            'board_id': board.get('dungeon_id'), 'label': board.get('label') or board.get('dungeon_id'),
            'rooms': [str(room.get('label') or room.get('id'))[:80] for room in (board.get('rooms') or [])][:16]}
        if room_id:
            room = next((r for r in board.get('rooms') or [] if r.get('id') == room_id), None)
            if room is not None:
                facts['open_room'] = _room_facts(room)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError):
        facts['active_board'] = None
    try:
        jobs = service.store.list_jobs()[:5]
        facts['latest_jobs'] = [{'job_id': job.get('job_id'), 'dungeon': job.get('dungeon_name'), 'status': job.get('status'),
                                 'created_at': job.get('created_at'), 'note': (job.get('andon_reason') or '')[:160]}
                                for job in jobs]
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError):
        facts['latest_jobs'] = []
    return facts


def chat_payload(service, message, history, records, room_id=None):
    state = service.queue_status()
    return json.dumps({'queue_facts': {key: state[key] for key in ('queue', 'worker_running', 'worker_error')},
                       **owl_facts(service, room_id),
                       'capability_screening_records': records, 'conversation': history,
                       'user_message': message}, default=str)
