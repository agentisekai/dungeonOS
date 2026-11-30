"""Explicit adapter to an existing Chronicler archive; creates no stores or schema."""
from __future__ import annotations

from .install_defaults import archive_schema
import base64
import hashlib
import json
import math
from pathlib import Path
import re
import socket
import subprocess
import uuid

EVENT = 'CHAT_VISIBLE_RECORD_ARCHIVED'
SCHEMA = archive_schema()
MAX_EVENTS = 1024
MAX_BYTES = 8 * 1024 * 1024
_HIDDEN = {'thinking', 'reasoning', 'reasoning_content', 'reasoning_details',
           'encrypted_content', 'encryptedreasoning', 'system_prompt', 'developer_prompt',
           'internal_chat_message_metadata_passthrough'}
_SECRET = re.compile(r'(?i)^(password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token|authorization|secret|client[_-]?secret)$')
_PATTERNS = (
    r'(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+',
    r'\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AIza[A-Za-z0-9_-]{25,})\b',
    r'(?s)-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----.*?-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
    r'''(?i)(?:password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret)["']?\s*[=:]\s*["']?[A-Za-z0-9._~+/=-]+''',
)


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _digest(value):
    return hashlib.sha256(_canonical(value).encode('utf-8')).hexdigest()


def _identifier(value, prefix):
    if not isinstance(value, str) or not re.fullmatch(prefix + r'[0-9a-f]{32}', value):
        raise ValueError('Invalid chat archive identifier')
    return value


def _sanitize_mapping(value, omissions, budget, depth):
    if any(not isinstance(key, str) for key in value):
        raise ValueError('Chat record keys must be strings')
    if (value.get('role') in ('system', 'developer') or value.get('channel') == 'analysis'
            or value.get('phase') == 'analysis'
            or value.get('type') in ('reasoning', 'thinking', 'systemMessage', 'developerMessage', 'SYSTEM_MESSAGE')):
        omissions.add('hidden_record')
        return {'type': 'omitted', 'reason': 'hidden record excluded'}
    result = {}
    for key, item in value.items():
        if key.lower() in _HIDDEN:
            omissions.add('hidden_field')
        elif _SECRET.fullmatch(key):
            omissions.add('credential_field')
            result[key] = '[CREDENTIAL OMITTED]'
        else:
            result[key] = _sanitize(item, omissions, budget, depth + 1)
    return result


def _sanitize_text(value, omissions, budget, depth):
    if len(value.encode()) > MAX_BYTES:
        raise ValueError('Chat record string exceeds archive byte limit')
    if value.lstrip().startswith(('{', '[')):
        try:
            parsed = json.loads(value)
        except ValueError:
            pass
        except RecursionError:
            raise ValueError('Embedded chat data exceeds structural budget') from None
        else:
            cleaned = _sanitize(parsed, omissions, budget, depth + 1)
            if cleaned != parsed:
                value = _canonical(cleaned)
    if re.search(r'"(?:type|channel)"\s*:\s*"(?:reasoning|analysis)"', value):
        omissions.add('embedded_hidden_record')
        return '[PAYLOAD OMITTED: hidden record]'
    for pattern in _PATTERNS:
        value, count = re.subn(pattern, '[CREDENTIAL OMITTED]', value)
        if count:
            omissions.add('credential_pattern')
    if '\x00' in value:
        omissions.add('nul_character')
        value = value.replace('\x00', '')
    return value


def _sanitize(value, omissions, budget, depth=0):
    budget[0] += 1
    if depth > 32 or budget[0] > 16384:
        raise ValueError('Chat record exceeds its structural budget')
    if isinstance(value, dict):
        return _sanitize_mapping(value, omissions, budget, depth)
    if isinstance(value, list):
        return [_sanitize(item, omissions, budget, depth + 1) for item in value]
    if isinstance(value, str):
        return _sanitize_text(value, omissions, budget, depth)
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError('Chat records require finite numbers')
        # JSONB renders integral floats as integers; normalize before hashing.
        return int(value) if value.is_integer() else value
    if value is None or type(value) in (bool, int):
        return value
    raise ValueError('Chat records must contain JSON values')


def _payload_sql(payload):
    encoded = base64.b64encode(_canonical(payload).encode()).decode('ascii')
    return "SELECT convert_from(decode('" + encoded + "','base64'),'UTF8')::jsonb AS body"


def _instance_scope_sql():
    return ("event_type='CHAT_VISIBLE_RECORD_ARCHIVED' AND "
            "gate_verdict->>'schema'='" + SCHEMA.replace("'", "''") + "' AND "
            "gate_verdict->>'program'='dungeon_os' AND gate_verdict->>'project'='DungeonOS' AND "
            "gate_verdict->>'instance_id'=p.body->>'instance_id'")


def _contains_sql(**scope):
    """The scope once more, as one containment test against a constant. A linked (foreign) archive table can
    run this where the rows live; the ->> tests beside it are only compared here, after every archived chat
    line has been fetched. Measured 2026-11-29: one conversation read 1,170 ms without it, 100 ms with it."""
    wanted = {'schema': SCHEMA, 'program': 'dungeon_os', 'project': 'DungeonOS', **scope}
    return "gate_verdict @> '" + json.dumps(wanted, sort_keys=True).replace("'", "''") + "'::jsonb"


def _scope_sql(payload):
    return (_instance_scope_sql() + " AND gate_verdict->>'conversation_id'=p.body->>'conversation_id' AND "
            + _contains_sql(instance_id=payload['instance_id'], conversation_id=payload['conversation_id']))


def _append_sql(payload):
    # A separate statement after the lock gets a fresh READ COMMITTED snapshot.
    lock = int(hashlib.sha256((payload['instance_id'] + '/' + payload['conversation_id']).encode()).hexdigest()[:15], 16)
    return f"""BEGIN;
SELECT pg_advisory_xact_lock({lock});
WITH p AS ({_payload_sql(payload)}),
existing AS (SELECT event_id, output_hash, gate_verdict FROM public.provenance_events, p
 WHERE {_scope_sql(payload)} AND gate_verdict->>'record_id'=p.body->'envelope'->>'record_id'),
stats AS (SELECT count(*) AS n, coalesce(max((gate_verdict->>'sequence')::bigint),0) AS last,
 coalesce(sum(octet_length(gate_verdict::text)),0) AS bytes FROM public.provenance_events, p WHERE {_scope_sql(payload)}),
inserted AS (INSERT INTO public.provenance_events
 (correlation_id,actor_node,subsystem,event_type,subject_ref,output_hash,gate_verdict)
 SELECT (p.body->>'correlation_id')::uuid,p.body->>'actor_node','dungeon_os_chronicler',
 'CHAT_VISIBLE_RECORD_ARCHIVED',p.body->>'subject_ref',p.body->>'sha256',
 (p.body->'envelope') || jsonb_build_object('sequence',stats.last+1)
 FROM p,stats WHERE NOT EXISTS(SELECT 1 FROM existing) AND stats.n<1024 AND stats.last<1024
 AND stats.bytes+octet_length(((p.body->'envelope') || jsonb_build_object('sequence',stats.last+1))::text)<=8388608
 RETURNING event_id,output_hash,gate_verdict)
SELECT json_build_object('rows',coalesce((SELECT json_agg(row_to_json(t)) FROM
 (SELECT *,false AS created FROM existing UNION ALL SELECT *,true AS created FROM inserted) t),'[]'::json));
COMMIT;"""


def _read_sql(payload):
    return f"""WITH p AS ({_payload_sql(payload)}), rows AS (SELECT event_id,output_hash,gate_verdict
 FROM public.provenance_events,p WHERE {_scope_sql(payload)} ORDER BY (gate_verdict->>'sequence')::bigint LIMIT 1025),
stats AS (SELECT count(*) AS n,coalesce(sum(octet_length(gate_verdict::text)),0) AS bytes FROM rows)
SELECT json_build_object('overflow',stats.n>1024 OR stats.bytes>8388608,'rows',
 CASE WHEN stats.n<=1024 AND stats.bytes<=8388608 THEN coalesce((SELECT json_agg(row_to_json(t)
 ORDER BY (t.gate_verdict->>'sequence')::bigint) FROM rows t),'[]'::json) ELSE '[]'::json END) FROM stats;
"""


def _list_sql(payload):
    return f"""WITH p AS ({_payload_sql(payload)}), headers AS (SELECT event_id,output_hash,gate_verdict,created_at
 FROM public.provenance_events,p WHERE {_instance_scope_sql()} AND gate_verdict->'record'->>'type'='conversation'
 AND gate_verdict->>'sequence'='1'
 AND {_contains_sql(instance_id=payload['instance_id'], sequence=1, record={'type': 'conversation'})}
 ORDER BY created_at DESC,event_id DESC LIMIT {payload['limit']}),
stats AS (SELECT coalesce(sum(octet_length(gate_verdict::text)),0) AS bytes FROM headers)
SELECT json_build_object('overflow',stats.bytes>8388608,'rows',CASE WHEN stats.bytes<=8388608
 THEN coalesce((SELECT json_agg(row_to_json(t) ORDER BY t.created_at DESC,t.event_id DESC)
 FROM headers t),'[]'::json) ELSE '[]'::json END) FROM stats;
"""


def _source_metadata(envelope):
    fields = ('source_node', 'source_record_id', 'timestamp', 'turn_id', 'source_path', 'coverage_notes')
    source = {key: envelope.get(key) for key in fields}
    if not any(key in envelope for key in fields):
        source['coverage_notes'] = ['Legacy record lacks explicit machine/source coverage metadata; original hashed envelope is unchanged.']
    else:
        if not all(key in envelope for key in fields):
            raise ValueError('Incomplete archived source metadata')
        if (not isinstance(source['source_node'], str) or not source['source_node']
                or source['source_record_id'] != envelope['record_id']
                or source['source_path'] != 'dungeon-os://' + envelope['instance_id'] + '/' + envelope['conversation_id']):
            raise ValueError('Invalid archived source identity')
        if any(source[key] != envelope['record'].get(key) for key in ('timestamp', 'turn_id')):
            raise ValueError('Archived source timestamp or turn mismatch')
        notes = source['coverage_notes']
        if not isinstance(notes, list) or not notes or any(not isinstance(note, str) for note in notes):
            raise ValueError('Invalid archived source coverage')
    source.update({key: envelope[key] for key in ('schema', 'program', 'project', 'instance_id', 'conversation_id')})
    return source


class ProvenanceChatArchive:
    """One configured existing archive. ``query(sql)`` returns psql's JSON text."""

    def __init__(self, config, *, query=None):
        settings = config.get('chronicler')
        if settings is None:
            settings = {}
        if not isinstance(settings, dict) or set(settings) - {'backend', 'enabled', 'database', 'instance_id'}:
            raise ValueError('Invalid chronicler configuration')
        self.enabled = settings.get('enabled', bool(settings))
        if type(self.enabled) is not bool:
            raise ValueError('chronicler enabled must be a boolean')
        if settings and settings.get('backend') != 'provenance':
            raise ValueError('Only the existing provenance archive backend is supported')
        self.database = settings.get('database', config.get('database'))
        if self.enabled and (not isinstance(self.database, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,62}', self.database)):
            raise ValueError('Archive needs a plain configured database name')
        instance = settings.get('instance_id')
        if instance is None and self.enabled:
            root = config.get('runtime_root')
            if not isinstance(root, (str, Path)) or not str(root):
                raise ValueError('Archive needs an instance_id or explicit runtime_root')
            instance = 'runtime_' + hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()
        if instance is not None and (not isinstance(instance, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', instance)):
            raise ValueError('Invalid archive instance_id')
        self.instance_id = instance
        self._query = query or self._psql

    def status(self):
        return {'enabled': self.enabled, 'backend': 'provenance' if self.enabled else None,
                'instance_id': self.instance_id, 'state': 'CONFIGURED' if self.enabled else 'NOT_CONFIGURED'}

    def _psql(self, sql):
        try:
            result = subprocess.run(['psql', '-X', '-qAt', '-v', 'ON_ERROR_STOP=1', '-d', self.database],
                                    input=sql, text=True, capture_output=True, timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError('Chat archive unavailable; no record receipt') from None
        if result.returncode:
            raise RuntimeError('Chat archive unavailable; no record receipt')
        return result.stdout

    def _execute(self, sql):
        if not self.enabled:
            raise RuntimeError('Chat archive is not configured')
        try:
            result = json.loads(self._query(sql))
        except (OSError, ValueError, TypeError, RuntimeError):
            raise RuntimeError('Chat archive query failed; no record receipt') from None
        if not isinstance(result, dict) or not isinstance(result.get('rows'), list):
            raise ValueError('Invalid chat archive response')
        return result

    def _verified(self, row, conversation_id):
        if not isinstance(row, dict) or not isinstance(row.get('gate_verdict'), dict):
            raise ValueError('Invalid archived event')
        envelope = dict(row['gate_verdict'])
        sequence = envelope.pop('sequence', None)
        if type(sequence) is not int or not 1 <= sequence <= MAX_EVENTS:
            raise ValueError('Invalid chat archive sequence')
        expected = {'schema': SCHEMA, 'program': 'dungeon_os', 'project': 'DungeonOS',
                    'instance_id': self.instance_id, 'conversation_id': conversation_id}
        if any(envelope.get(key) != value for key, value in expected.items()):
            raise ValueError('Archived event scope mismatch')
        record_id = _identifier(envelope.get('record_id'), 'evt_')
        if not isinstance(envelope.get('record'), dict) or not isinstance(envelope.get('omissions'), list):
            raise ValueError('Invalid archived record')
        digest = _digest(envelope)
        if row.get('output_hash') != digest:
            raise ValueError('Archived event hash mismatch')
        try:
            event_id = str(uuid.UUID(row['event_id']))
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ValueError('Invalid archive event receipt') from None
        return {'record': envelope['record'], 'receipt': {'archived': True, 'event_id': event_id,
                'record_id': record_id, 'sequence': sequence, 'sha256': digest,
                'created': row.get('created') is True}, 'omissions': envelope['omissions'], 'source': _source_metadata(envelope)}

    def append(self, conversation_id, record_id, record):
        if not self.enabled:
            raise RuntimeError('Chat archive is not configured')
        _identifier(conversation_id, 'chat_')
        _identifier(record_id, 'evt_')
        if not isinstance(record, dict):
            raise ValueError('Chat record must be an object')
        omissions = set()
        sanitized = _sanitize(record, omissions, [0])
        subject = 'dungeon-os://' + str(self.instance_id) + '/' + conversation_id
        node = socket.gethostname().lower()
        envelope = {'schema': SCHEMA, 'program': 'dungeon_os', 'project': 'DungeonOS',
                    'instance_id': self.instance_id, 'conversation_id': conversation_id,
                    'record_id': record_id, 'record': sanitized, 'omissions': sorted(omissions),
                    'source_node': node, 'source_record_id': record_id,
                    'timestamp': sanitized.get('timestamp'), 'turn_id': sanitized.get('turn_id'),
                    'source_path': subject, 'coverage_notes': [
                        'Visible caller messages and returned API results only; hidden reasoning excluded.',
                        'Linked room/request/run records and attachments are references, not copied artifact bytes.']}
        if len(_canonical(envelope).encode()) + 32 > MAX_BYTES:
            raise ValueError('Chat record exceeds archive byte limit')
        digest = _digest(envelope)
        payload = {'instance_id': self.instance_id, 'conversation_id': conversation_id, 'actor_node': node,
                   'subject_ref': subject, 'correlation_id': str(uuid.uuid5(uuid.NAMESPACE_URL, subject + '#' + record_id)),
                   'sha256': digest, 'envelope': envelope}
        result = self._execute(_append_sql(payload))
        if len(result['rows']) != 1:
            raise ValueError('Chat archive overflow or duplicate record identity')
        if not isinstance(result['rows'][0], dict) or type(result['rows'][0].get('created')) is not bool:
            raise ValueError('Invalid chat archive insertion receipt')
        verified = self._verified(result['rows'][0], conversation_id)
        if (verified['receipt']['record_id'] != record_id or _canonical(verified['record']) != _canonical(sanitized)
                or verified['omissions'] != sorted(omissions)
                or (verified['receipt']['created'] and verified['receipt']['sha256'] != digest)):
            raise ValueError('Chat archive record identity conflicts with existing content')
        return verified['receipt']

    def read(self, conversation_id):
        _identifier(conversation_id, 'chat_')
        result = self._execute(_read_sql({'instance_id': self.instance_id, 'conversation_id': conversation_id}))
        if result.get('overflow') is not False or len(result['rows']) > MAX_EVENTS:
            raise ValueError('Chat archive conversation exceeds read limit')
        if sum(len(_canonical(row.get('gate_verdict')).encode()) for row in result['rows'] if isinstance(row, dict)) > MAX_BYTES:
            raise ValueError('Chat archive conversation exceeds read byte limit')
        events = [self._verified(row, conversation_id) for row in result['rows']]
        sequences = [event['receipt']['sequence'] for event in events]
        if sequences != list(range(1, len(events) + 1)):
            raise ValueError('Chat archive sequence is incomplete or unordered')
        ids = [event['receipt']['record_id'] for event in events]
        if len(set(ids)) != len(ids):
            raise ValueError('Duplicate archived record identity')
        return {'conversation_id': conversation_id, 'events': events}

    def list_conversations(self, limit=20):
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError('Conversation list limit must be between 1 and 50')
        result = self._execute(_list_sql({'instance_id': self.instance_id, 'limit': limit}))
        if result.get('overflow') is not False or len(result['rows']) > limit:
            raise ValueError('Chat archive header list exceeds limit')
        if sum(len(_canonical(row).encode()) for row in result['rows']) > MAX_BYTES:
            raise ValueError('Chat archive header list exceeds byte limit')
        conversations = []
        for row in result['rows']:
            envelope = row.get('gate_verdict', {}) if isinstance(row, dict) else {}
            conversation_id = _identifier(envelope.get('conversation_id'), 'chat_')
            event = self._verified(row, conversation_id)
            if event['receipt']['sequence'] != 1 or event['record'].get('type') != 'conversation':
                raise ValueError('Invalid archived conversation header')
            record = event['record']
            timestamp = record.get('timestamp', row.get('created_at'))
            if not isinstance(timestamp, str) or not 1 <= len(timestamp) <= 128:
                raise ValueError('Invalid conversation header timestamp')
            board_id = record.get('board_id')
            if board_id is not None and (not isinstance(board_id, str) or len(board_id) > 256):
                raise ValueError('Invalid conversation header board reference')
            conversations.append({'conversation_id': conversation_id, 'timestamp': timestamp, 'board_id': board_id})
        if len({item['conversation_id'] for item in conversations}) != len(conversations):
            raise ValueError('Duplicate archived conversation header')
        return {'conversations': conversations}
