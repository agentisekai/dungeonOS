"""Durable visible chat through the configured archive; history grants no authority."""
from copy import deepcopy
from datetime import datetime
import inspect
import json
import re
import threading
import uuid

from .chat_context import conversation_history

_CHAT = re.compile(r'chat_[a-f0-9]{32}')
_TURN = re.compile(r'turn_[a-f0-9]{32}')


def _now():
    return datetime.now().astimezone().isoformat()


def _event_id(conversation_id, turn_id, kind):
    return 'evt_' + uuid.uuid5(uuid.NAMESPACE_URL, conversation_id + ':' + turn_id + ':' + kind).hex


def _messages(events, *, include_runners=False):
    kinds = ('message', 'runner_result') if include_runners else ('message',)
    return [deepcopy(event['record']) for event in events
            if event['record'].get('type') in kinds
            and event['record'].get('role') in ('user', 'assistant')]


def _history(events):
    history = [{'role': message['role'], 'content': message['content']} for message in _messages(events)]
    while len(history) > 12 or len(json.dumps(history, ensure_ascii=False).encode()) > 8192:
        del history[:2]
    return conversation_history(history)


def _failure_message(error):
    if isinstance(error, ValueError) and str(error).startswith('Inference disabled by owner hardware policy'):
        return 'Fox compute is disabled. Your message is saved; an approved compute route is needed to answer it.'
    return 'Fox could not complete this turn. Your message is saved.'


class ChatSessions:
    def __init__(self, service, archive):
        self.service = service
        self.archive = archive
        self._lock = threading.RLock()
        self._conversations = {}
        self._unsaved = {}
        self._active = set()
        self._idle = threading.Condition(self._lock)

    def wait_for_idle(self, timeout=240):
        with self._idle:
            return self._idle.wait_for(lambda: not self._active, timeout=timeout)

    def status(self):
        return self.archive.status()

    def _ensure_accepting(self):
        stopping = getattr(self.service, 'stop_event', None)
        if stopping is not None and stopping.is_set():
            raise ValueError('Chat is stopping; no new turn was submitted')

    def list_conversations(self):
        return self.archive.list_conversations()

    def _conversation_lock(self, conversation_id):
        if not isinstance(conversation_id, str) or not _CHAT.fullmatch(conversation_id):
            raise ValueError('Invalid conversation ID')
        with self._lock:
            return self._conversations.setdefault(conversation_id, threading.RLock())

    def start(self):
        if not self.archive.enabled:
            raise ValueError('Conversation saving needs a configured Chronicler archive')
        conversation_id = 'chat_' + uuid.uuid4().hex
        board = self.service.dungeon_map.load()
        record = {'type': 'conversation', 'timestamp': _now(), 'application': 'Dungeon OS',
                  'board_id': board['dungeon_id'], 'board_revision_id': board.get('revision_id')}
        receipt = self.archive.append(conversation_id, 'evt_' + uuid.uuid4().hex, record)
        return {'conversation_id': conversation_id, 'archive': receipt, 'messages': []}

    def get(self, conversation_id):
        self._conversation_lock(conversation_id)
        result = self.archive.read(conversation_id)
        if not result['events'] or result['events'][0]['record'].get('type') != 'conversation':
            raise ValueError('Conversation not found in this archive scope')
        messages = _messages(result['events'])
        return {**result, 'messages': _messages(result['events'], include_runners=True), 'archive': self.archive.status(),
                'levels': self._levels(result['events']),
                **self._state(conversation_id, messages, result['events'])}

    def post(self, conversation_id, content, **refs):
        """Fox says something in the conversation without being asked: a run started or finished, a plan is
        ready. Saved like any other visible line, with the level and run it is about."""
        self._conversation_lock(conversation_id)
        record = {'type': 'runner_result', 'role': 'assistant', 'content': str(content)[:20000], 'kind': str(refs.pop('kind', 'front_door')),
                  'state': str(refs.pop('state', 'NOTE')), 'timestamp': _now(),
                  **{key: value for key, value in refs.items() if value is not None}}
        return self.archive.append(conversation_id, 'evt_' + uuid.uuid4().hex, record)

    @staticmethod
    def _levels(events):
        """The levels this conversation ran, oldest first, each with its runs: what the owner opens to look back."""
        levels = {}
        for event in events:
            record = event['record']
            module_id = record.get('module_id')
            if record.get('type') != 'runner_result' or not module_id:
                continue
            level = levels.setdefault(module_id, {'module_id': module_id, 'runs': []})
            job_id = record.get('job_id')
            run = next((r for r in level['runs'] if job_id and r['job_id'] == job_id), None)
            if run is None:
                run = {'job_id': job_id, 'request_id': record.get('request_id'), 'first_seen': record.get('timestamp')}
                level['runs'].append(run)
            run.update(state=record.get('state'), last_seen=record.get('timestamp'))
            if record.get('pathfinder_run_id'):
                run['pathfinder_run_id'] = record['pathfinder_run_id']
        return list(levels.values())

    def record_runner_result(self, conversation_id, run):
        """Save a runner's result into the conversation's memory so it comes back after a reload."""
        if run['state'] == 'DONE':
            content = run.get('answer') or 'Done.'
        else:
            content = 'The runner could not finish: ' + str(run.get('error') or 'unknown error')
        record = {'type': 'runner_result', 'role': 'assistant', 'content': content[:20000], 'run_id': run['run_id'],
                  'kind': run['kind'], 'state': run['state'], 'files': run.get('files', []),
                  'sent': run.get('sent'), 'board_id': run.get('board_id'), 'timestamp': _now(),
                  'engine': (run.get('options') or {}).get('engine')}
        return self.archive.append(conversation_id, 'evt_' + uuid.uuid5(uuid.NAMESPACE_URL, run['run_id']).hex, record)

    def _state(self, conversation_id, messages, events):
        if not messages or messages[-1]['role'] == 'assistant':
            return {'state': 'READY'}
        last = messages[-1]
        key = (conversation_id, last['turn_id'])
        failed = next((event['record'] for event in events if event['record'].get('type') == 'turn_error'
                       and event['record'].get('turn_id') == last['turn_id']), None)
        with self._lock:
            state = 'RUNNING' if key in self._active else 'UNSAVED_REPLY' if key in self._unsaved else 'FAILED' if failed else 'INTERRUPTED'
        return {'state': state, 'pending_turn_id': last['turn_id'], 'pending_message': last['content'],
                'error': failed.get('message') if failed else None}

    def _finish(self, conversation_id, turn_id, record):
        receipt = self.archive.append(conversation_id, _event_id(conversation_id, turn_id, 'assistant'), record)
        return {**deepcopy(record['result']), 'conversation_id': conversation_id, 'turn_id': turn_id,
                'state': 'COMPLETED', 'archive': receipt}

    def _pending_reply(self, conversation_id, turn_id, record):
        key = (conversation_id, turn_id)
        try:
            result = self._finish(conversation_id, turn_id, record)
        except (OSError, ValueError, RuntimeError) as error:
            with self._lock:
                self._unsaved[key] = record
            return {**deepcopy(record['result']), 'conversation_id': conversation_id, 'turn_id': turn_id,
                    'state': 'UNSAVED_REPLY', 'archive': {'archived': False, 'error_type': type(error).__name__,
                        'message': 'Reply is visible but not saved. Retry saving before leaving this conversation.'}}
        with self._lock:
            self._unsaved.pop(key, None)
        return result

    def _existing(self, conversation_id, turn_id, message, events):
        with self._lock:
            unsaved = self._unsaved.get((conversation_id, turn_id))
        if unsaved is not None:
            if unsaved['input_content'] != message:
                raise ValueError('A turn ID cannot be reused for different text')
            return self._pending_reply(conversation_id, turn_id, unsaved)
        same_turn = [event for event in events if event['record'].get('turn_id') == turn_id]
        if not same_turn:
            return None
        user = next((event for event in same_turn if event['record'].get('role') == 'user'), None)
        if user is None or user['record']['content'] != message:
            raise ValueError('A turn ID cannot be reused for different text')
        assistant = next((event for event in same_turn if event['record'].get('role') == 'assistant'), None)
        if assistant is not None:
            return {**deepcopy(assistant['record']['result']), 'conversation_id': conversation_id,
                    'turn_id': turn_id, 'state': 'COMPLETED', 'archive': assistant['receipt'], 'replayed': True}
        return {'conversation_id': conversation_id, 'turn_id': turn_id, 'state': 'INTERRUPTED',
                'archive': user['receipt'], 'error': 'This turn was already submitted and has no saved reply. It was not run again.'}

    def send(self, conversation_id, turn_id, message, *, unverified_context=None, mode='dungeon', room_id=None):
        self._ensure_accepting()
        self.service.requests._validate_prompt(message)
        if not isinstance(turn_id, str) or not _TURN.fullmatch(turn_id):
            raise ValueError('Invalid chat turn ID')
        with self._conversation_lock(conversation_id):
            self._ensure_accepting()
            saved = self.get(conversation_id)
            existing = self._existing(conversation_id, turn_id, message, saved['events'])
            if existing is not None:
                return existing
            with self._lock:
                if len(self._unsaved) >= 16:
                    raise ValueError('Save the pending replies before sending another message')
            board = self.service.dungeon_map.load()
            source_refs = {'board_id': board['dungeon_id'], 'board_revision_id': board.get('revision_id')}
            user = {'type': 'message', 'role': 'user', 'content': message, 'turn_id': turn_id, 'timestamp': _now(), 'mode': mode}
            if room_id:
                user['room_id'] = room_id
            user.update(source_refs)
            if unverified_context:
                user['unverified_client_context'] = conversation_history(unverified_context)
            key = (conversation_id, turn_id)
            with self._lock:
                self._ensure_accepting()
                self._active.add(key)
            try:
                receipt = self.archive.append(conversation_id, _event_id(conversation_id, turn_id, 'user'), user)
                if not receipt.get('created', True):
                    raise ValueError('This turn was already submitted; reload its archived conversation')
                timeline = [{'role': m['role'], 'content': str(m['content'])[:600], 'at': m.get('timestamp')}
                            for m in _messages(saved['events'])][-30:]
                return self._reply(conversation_id, turn_id, message,
                                   unverified_context or _history(saved['events']), source_refs, mode=mode, room_id=room_id,
                                   timeline=timeline)
            finally:
                with self._lock:
                    self._active.discard(key)
                    self._idle.notify_all()

    def _reply(self, conversation_id, turn_id, message, history, source_refs, mode='dungeon', room_id=None, timeline=None):
        extra = {'chat_only': True} if mode == 'chat' else {}
        if room_id:
            extra['room_id'] = room_id
        if getattr(self.service, 'owl_mind', None) is not None and 'session_id' in inspect.signature(self.service._chat_reply).parameters:
            extra.update(session_id=conversation_id, turn_id=turn_id, timeline=timeline or [])  # Fox's bounded mind keys its state by these
        if not hasattr(self.service, '_fox_turn'):
            self.service._fox_turn = threading.local()
        self.service._fox_turn.conversation_id = conversation_id  # the front door posts later results here
        try:
            result = self.service._chat_reply(message, history=history, **extra)
            honest = getattr(self.service, '_honest_about_runs', None)
            if honest is not None:
                result = honest(result)  # never "it is running" when nothing was started
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            record = {'type': 'turn_error', 'turn_id': turn_id, 'timestamp': _now(),
                      'error_type': type(error).__name__, 'message': _failure_message(error), **source_refs}
            receipt = self.archive.append(conversation_id, _event_id(conversation_id, turn_id, 'error'), record)
            return {'conversation_id': conversation_id, 'turn_id': turn_id, 'state': 'FAILED', 'archive': receipt,
                    'error': record['message'], 'error_type': type(error).__name__}
        record = {'type': 'message', 'role': 'assistant', 'content': result['reply'], 'result': result,
                  'input_content': message, 'turn_id': turn_id, 'timestamp': _now(), **source_refs}
        return self._pending_reply(conversation_id, turn_id, record)

    def legacy(self, message, history=None):
        history = conversation_history(history)
        if not self.archive.enabled:
            return {**self.service._chat_reply(message, history=history),
                    'archive': {'archived': False, 'message': 'Chronicler is not configured for this legacy chat call.'}}
        conversation_id = self.start()['conversation_id']
        return self.send(conversation_id, 'turn_' + uuid.uuid4().hex, message, unverified_context=history)
