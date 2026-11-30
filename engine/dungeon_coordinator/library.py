"""Retrieve inert library sources; retrieval never installs or grants capability."""
from __future__ import annotations
from .install_defaults import is_shared_skill
import hashlib
import json
from pathlib import Path
import re


def project_source_allowed(item):
    """Historical retrieval is separate from DungeonOS candidate admission."""
    if item.get('project_scope') == 'excluded':
        return False
    identity = str(item.get('name', '')) + ' ' + str(item.get('source', ''))
    return not re.search(r'(?:^|[/\\ _-])kanban(?:$|[/\\ _.-])', identity, re.IGNORECASE)


def require_project_source(item):
    if not project_source_allowed(item):
        raise ValueError('Source is outside DungeonOS project scope; historical retrieval remains available')


class CapabilityLibrary:
    def __init__(self, runtime_root):
        self.root = Path(runtime_root) / 'triage'

    def entries(self):
        path = self.root / 'catalog.json'
        return json.loads(path.read_text())['items'] if path.exists() else []

    def get(self, item_id):
        if not isinstance(item_id, str) or not re.fullmatch(r'[a-f0-9]{16}', item_id):
            raise ValueError('Invalid library source ID')
        item = next((v for v in self.entries() if v['id'] == item_id), None)
        if item is None:
            raise ValueError('Unknown library source')
        return item

    def search(self, query, *, kind=None, limit=8):
        if not isinstance(query, str) or len(query.encode()) > 512:
            raise ValueError('Library query must be under 512 bytes')
        if kind not in (None, 'skill', 'plugin') or not isinstance(limit, int) or not 1 <= limit <= 20:
            raise ValueError('Invalid library search options')
        terms = set(re.findall(r'[a-z0-9]+', query.lower()))
        ranked = []
        for item in self.entries():
            if kind and item['kind'] != kind:
                continue
            name_terms = set(re.findall(r'[a-z0-9]+', item['name'].lower()))
            body_terms = set(re.findall(r'[a-z0-9]+', item.get('description', '').lower()))
            score = 8 * len(terms & name_terms) + len(terms & body_terms)
            if query.strip().lower() == item['name'].lower():
                score += 100
            if terms and not score:
                continue
            shared = is_shared_skill(item['source'])
            ranked.append((-score, not shared, item['source'], item))
        seen, results = set(), []
        for _score, _shared, _source, item in sorted(ranked, key=lambda row: row[:3]):
            key = (item['kind'], item['name'])
            if key in seen:
                continue
            seen.add(key)
            results.append({k: item.get(k) for k in ('id', 'name', 'kind', 'description', 'source', 'sha256', 'pros', 'cons', 'project_scope')})
            if len(results) == limit:
                break
        return {'query': query, 'items': results, 'installed': False, 'tools_granted': []}

    def snapshot(self, item_id, *, budget=512):
        if not isinstance(budget, int) or not 64 <= budget <= 1024:
            raise ValueError('Invalid reference byte budget')
        item = self.get(item_id)
        require_project_source(item)
        if item['kind'] != 'skill':
            raise ValueError('Plugin code needs a registered scoped adapter; retrieval cannot activate it')
        decisions_path = self.root / 'decisions.json'
        decisions = json.loads(decisions_path.read_text()) if decisions_path.exists() else {}
        if decisions.get(item_id, {}).get('disposition') in ('retire', 'replace'):
            raise ValueError('This source is retired or awaiting replacement')
        source = Path(item['source'])
        if not source.is_file() or source.stat().st_size > 1024 * 1024:
            raise ValueError('Library source missing or exceeds byte limit')
        raw = source.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != item['sha256']:
            raise ValueError('Library source changed; refresh and review the catalog before admission')
        body = raw.decode('utf-8')
        if body.startswith('---\n') and '\n---' in body[4:]:
            body = body[4:].partition('\n---')[2].lstrip('\r\n')
        excerpt = body.encode()[:budget].decode('utf-8', errors='ignore')
        if re.search(r'BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|\b(?:sk-[A-Za-z0-9_-]{24,}|ghp_[A-Za-z0-9]{30,}|AKIA[A-Z0-9]{16})\b', excerpt):
            raise ValueError('Credential-like material in source excerpt; quarantine before room use')
        return {'id': item_id, 'name': item['name'], 'source': str(source), 'sha256': digest,
                'excerpt': excerpt, 'excerpt_sha256': hashlib.sha256(excerpt.encode()).hexdigest(),
                'scope': 'room-reference-only', 'tools_granted': [], 'installed': False}
