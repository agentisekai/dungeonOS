"""The engine side of the the front-desk client bridge: one bounded packet in, a receipt out, the result fetched afterwards.

A front-desk client (a voice or screen assistant outside the engine) writes a `foxbot.dungeon-intent.v1` packet when the owner says "DungeonOS: ...".
This file takes one such packet, checks it against the limits the front-desk client built it with, and hands its request to the
same path a chat message takes: a conversation through service.chats, so a saved module is picked or Pathfinder is
sent, and what happens is posted back into that conversation. Nothing here plans, runs a room or reaches outside.

Setting "foxbot_bridge": true switches it on. Absent or false, the two addresses do not exist (404).

  POST /api/foxbot/dungeon-intent                 body: the packet itself
  GET  /api/foxbot/dungeon-intent/<request_id>    where that packet stands now, with the result once there is one

Both go through the server's own checks like every other address (who may call, the request header, the size).

The answer carries `request_id` and `receipt` {status, run_id, job_id, orchestrator}: exactly what the front-desk client's
/api/dungeon/receipt takes. The receipt is "accepted, id to follow": the run is prepared in the background and its
id only exists some seconds later, or never when a question has to be answered first. the front-desk client's receipt needs only
a status and may be recorded again, so the first receipt has run_id null and a later GET gives the ids.

Kept from the front-desk client's limits: the packet stays bounded (unknown fields are refused, texts and lists are capped as
the front-desk client caps them), the packet must say approval is required for outside effects, and only `intent.goal` is handed
on as the request. The continuity frame and the requested roles are kept in the bridge's record and never shown to
a model. The same packet sent twice starts nothing twice.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import datetime
from pathlib import Path

SCHEMA = 'foxbot.dungeon-intent.v1'
CONTINUITY_SCHEMA = 'foxbot.minimum-continuity.v1'
ANSWER_SCHEMA = 'dungeonos.foxbot-receipt.v1'
SETTING = 'foxbot_bridge'
ORCHESTRATOR = 'dungeonos-engine'
POST_PATH = '/api/foxbot/dungeon-intent'
GET_PREFIX = POST_PATH + '/'

# the front-desk client's own limits (live_capture/dungeon_bridge.py): MAX_BODY, MAX_CONTEXT_TEXT, MAX_CONTEXT_ITEMS.
MAX_BODY = 4096
MAX_CONTEXT_TEXT = 300
MAX_CONTEXT_ITEMS = 6
MAX_PACKET_BYTES = 16384

_REQUEST_ID = re.compile(r'dng_[0-9a-f]{32}')
_TOP = {'schema', 'request_id', 'created_at', 'source', 'intent', 'continuity', 'dungeon', 'egress'}
_INTENT = {'kind', 'goal', 'verbatim_text'}
_DUNGEON = {'entry_room', 'requested_roles', 'execution', 'approval_required_for_external_effects'}
_CONTEXT_TEXT = {'task_id', 'topic', 'goal', 'state', 'next_step', 'location'}
_CONTEXT_LISTS = {'refs', 'memory_ids', 'suspended_task_ids'}
_ACTIVE_TASK = {'id', 'name', 'goal', 'next_step'}

# What the front door and the runs post into a conversation, sorted into what a caller needs to know.
_FINISHED = {'CLEARED', 'SAID'}
_NEEDS_OWNER = {'NEEDS_INPUT', 'NEEDS_ANSWER'}
_STOPPED = {'HELD', 'STOPPED', 'ANDON', 'FAILED', 'DROPPED', 'max_steps_exceeded', 'no_plan', 'cannot', 'PATHFINDER_OFF'}

_LOCK = threading.Lock()


def enabled(service):
    value = (getattr(service, 'config', None) or {}).get(SETTING)
    return value is True or str(value).strip().lower() in ('true', 'on', 'yes', '1')


def _text(value, field, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or '\x00' in value:
        raise ValueError(f'{field} must be text of 1 to {limit} characters')
    return value.strip()


def _only(value, allowed, field):
    if not isinstance(value, dict):
        raise ValueError(f'{field} must be an object')
    extra = sorted(set(value) - allowed)
    if extra:
        raise ValueError(f'{field} has fields the bridge does not take: ' + ', '.join(str(key)[:40] for key in extra[:6]))
    return value


def _continuity(value):
    if value is None:
        return {'schema': CONTINUITY_SCHEMA, 'mode': 'fresh'}
    _only(value, {'schema', 'mode', 'active_task'} | _CONTEXT_TEXT | _CONTEXT_LISTS, 'continuity')
    if value.get('schema') != CONTINUITY_SCHEMA:
        raise ValueError('continuity.schema must be ' + CONTINUITY_SCHEMA)
    if value.get('mode') not in ('fresh', 'recalled'):
        raise ValueError('continuity.mode must be fresh or recalled')
    kept = {'schema': CONTINUITY_SCHEMA, 'mode': value['mode']}
    for key in sorted(_CONTEXT_TEXT & set(value)):
        kept[key] = _text(value[key], 'continuity.' + key, MAX_CONTEXT_TEXT)
    for key in sorted(_CONTEXT_LISTS & set(value)):
        items = value[key]
        if not isinstance(items, list) or len(items) > MAX_CONTEXT_ITEMS:
            raise ValueError(f'continuity.{key} must be a list of at most {MAX_CONTEXT_ITEMS} items')
        kept[key] = [_text(item, f'continuity.{key}[]', MAX_CONTEXT_TEXT) for item in items]
    if value.get('active_task') is not None:
        task = _only(value['active_task'], _ACTIVE_TASK, 'continuity.active_task')
        kept['active_task'] = {key: _text(task[key], 'continuity.active_task.' + key, MAX_CONTEXT_TEXT) for key in sorted(task)}
    return kept


def validate(packet):
    """The packet as the front-desk client builds it, or a ValueError saying what is wrong. Returns only what the bridge keeps."""
    _only(packet, _TOP, 'The packet')
    if len(json.dumps(packet, ensure_ascii=False).encode()) > MAX_PACKET_BYTES:
        raise ValueError(f'The packet must be under {MAX_PACKET_BYTES} bytes')
    if packet.get('schema') != SCHEMA:
        raise ValueError('The packet schema must be ' + SCHEMA)
    request_id = packet.get('request_id')
    if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
        raise ValueError('request_id must be dng_ and 32 hex characters')
    intent = _only(packet.get('intent'), _INTENT, 'intent')
    if intent.get('kind') != 'dungeon_handoff':
        raise ValueError('intent.kind must be dungeon_handoff')
    goal = _text(intent.get('goal'), 'intent.goal', MAX_BODY)
    if intent.get('verbatim_text') is not None:
        _text(intent['verbatim_text'], 'intent.verbatim_text', MAX_BODY)
    dungeon = _only(packet.get('dungeon'), _DUNGEON, 'dungeon')
    if dungeon.get('approval_required_for_external_effects') is not True:
        raise ValueError('dungeon.approval_required_for_external_effects must be true: the bridge widens nothing')
    if dungeon.get('execution') != 'orchestrator_decides':
        raise ValueError('dungeon.execution must be orchestrator_decides')
    roles = dungeon.get('requested_roles') or []
    if not isinstance(roles, list) or len(roles) > 8:
        raise ValueError('dungeon.requested_roles must be a list of at most 8 names')
    roles = [_text(role, 'dungeon.requested_roles[]', 40) for role in roles]
    if packet.get('egress') is not None and not isinstance(packet['egress'], dict):
        raise ValueError('egress must be an object')
    body = {key: value for key, value in packet.items() if key != 'egress'}  # egress is the front-desk client's own bookkeeping
    return {
        'request_id': request_id,
        'goal': goal,
        'source': _text(packet.get('source'), 'source', 80),
        'created_at': _text(packet.get('created_at'), 'created_at', 64),
        'continuity': _continuity(packet.get('continuity')),
        'requested_roles': roles,
        'packet_sha256': hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
    }


def _record_path(service, request_id):
    if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
        raise ValueError('request_id must be dng_ and 32 hex characters')
    return Path(service.root) / 'foxbot-bridge' / (request_id + '.json')


def _load(service, request_id):
    path = _record_path(service, request_id)
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise KeyError('No packet with that request_id was accepted here') from None


def _claim(service, kept):
    """One record per packet, written before anything is started, so a repeat finds it and starts nothing new."""
    path = _record_path(service, kept['request_id'])
    with _LOCK:
        if path.is_file():
            record = json.loads(path.read_text(encoding='utf-8'))
            if record.get('packet_sha256') != kept['packet_sha256']:
                raise ValueError('That request_id was already accepted with a different packet')
            return record, True
        record = {**kept, 'conversation_id': service.chats.start()['conversation_id'],
                  'turn_id': 'turn_' + kept['request_id'][4:], 'accepted_at': datetime.now().astimezone().isoformat()}
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.new')
        temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(path)
        return record, False


def _where_it_stands(conversation):
    """Read the conversation the way a person would: the last thing said about the request decides."""
    seen = {'engine_state': None, 'module_id': None, 'job_id': None, 'engine_request_id': None,
            'pathfinder_run_id': None, 'reply': None, 'last': None}
    for message in conversation.get('messages') or []:
        if message.get('role') != 'assistant':
            continue
        content = str(message.get('content') or '')
        if message.get('type') == 'runner_result':
            state = message.get('state')
            for ours, theirs in (('module_id', 'module_id'), ('job_id', 'job_id'), ('engine_request_id', 'request_id'),
                                 ('pathfinder_run_id', 'pathfinder_run_id')):
                if message.get(theirs):
                    seen[ours] = message[theirs]
        else:
            door = (message.get('result') or {}).get('front_door') or {}
            state = door.get('state')
            for key in ('module_id', 'job_id'):
                if door.get(key):
                    seen[key] = door[key]
            if seen['reply'] is None:
                seen['reply'] = content
        if state and state != 'NOTE':
            seen['engine_state'] = state
        seen['last'] = content
    return seen


def _answer(service, record, *, replayed=False):
    conversation = service.chats.get(record['conversation_id'])
    seen = _where_it_stands(conversation)
    state, chat_state = seen['engine_state'], conversation.get('state')
    if state in _FINISHED:
        status = 'finished'
    elif state in _NEEDS_OWNER:
        status = 'needs_owner'
    elif state in _STOPPED or chat_state in ('FAILED', 'INTERRUPTED'):
        status = 'stopped'
    elif state is None and chat_state == 'READY' and seen['reply'] is not None:
        status = 'answered'  # the assistant answered in the conversation; no dungeon was needed
    elif seen['job_id'] or seen['pathfinder_run_id']:
        status = 'started'
    else:
        status = 'accepted'
    run_id = seen['job_id'] or seen['pathfinder_run_id']
    done = status in ('finished', 'stopped', 'answered')
    job, files = seen['job_id'], seen['engine_request_id']
    return {
        'schema': ANSWER_SCHEMA,
        'request_id': record['request_id'],
        'receipt': {'status': status, 'run_id': run_id, 'job_id': seen['job_id'], 'orchestrator': ORCHESTRATOR},
        'done': done,
        'replayed': replayed,
        'conversation_id': record['conversation_id'],
        'engine_state': state or chat_state,
        'module_id': seen['module_id'],
        'pathfinder_run_id': seen['pathfinder_run_id'],
        'reply': seen['reply'],
        'question': seen['last'] if status == 'needs_owner' else None,
        'result': seen['last'] if done else None,
        'fetch': {'status': GET_PREFIX + record['request_id'],
                  'conversation': '/api/conversations/' + record['conversation_id'],
                  'job': '/api/jobs/' + job if job else None,
                  'files': f'/api/requests/{files}/results' if files else None},
    }


def accept(service, packet):
    """Take one packet: check it, give its request to the conversation path, answer with the receipt."""
    kept = validate(packet)
    service.requests._validate_prompt(kept['goal'])  # the chat's own rule (size in bytes, nothing credential-like), before anything is saved
    record, replayed = _claim(service, kept)
    # The turn id is the packet's own id, so the conversation itself refuses to run the same packet twice.
    turn = service.chats.send(record['conversation_id'], record['turn_id'], record['goal'], mode='dungeon')
    return _answer(service, record, replayed=replayed or bool(turn.get('replayed')))


def status(service, request_id):
    return _answer(service, _load(service, request_id), replayed=True)


def post_actions(service):
    """The server's POST table gains one address, and only while the setting is on."""
    return {POST_PATH: lambda payload: accept(service, payload)} if enabled(service) else {}


def get_response(service, path):
    """(status, body, content type) for a GET under the bridge's address, or None when it is not ours or switched off."""
    if not path.startswith(GET_PREFIX) or not enabled(service):
        return None
    try:
        return 200, status(service, path.removeprefix(GET_PREFIX)), 'application/json'
    except KeyError as error:
        return 404, {'error': str(error.args[0])[:500]}, 'application/json'
    except (ValueError, OSError, RuntimeError) as error:
        return 400, {'error': str(error)[:500]}, 'application/json'
