"""Human module names, edition credits and purpose categories; executable snapshots stay immutable."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import time

from .source_fidelity import CREDENTIAL_PATTERN


_VERSION = re.compile(r'v?(\d+\.\d+(?:\.\d+)?(?:-[A-Za-z0-9.-]+)?)')
CATEGORIES = ('General', 'Audit & Finance', 'Legal & Citations', 'Code & Security',
              'Architecture & Permits', 'Design & Review', 'Research', 'Documents & Content',
              'Diagnostics', 'Scripts & Data', 'Workflow & Orchestration', 'Marketing & Sales')


def suggested_category(module):
    if module.get('module_type') == 'script':
        return 'Scripts & Data'
    text = f"{module.get('name', '')} {module.get('description', '')} {module.get('source', '')}".lower()
    rules = (
        ('Diagnostics', ('room doctor', 'level doctor', 'dungeon doctor', 'room tester')),
        ('Legal & Citations', ('legal', 'citation', 'law_citation')),
        ('Audit & Finance', ('bookkeeping', 'finance', 'financial', 'banking', 'model-audit-tieout')),
        ('Scripts & Data', ('script finder', 'script builder', 'model-to-script', 'json-filter')),
        ('Workflow & Orchestration', ('orchestrator', 'request processor', 'pathfinder')),
        ('Architecture & Permits', ('chief', 'permit', 'bluebeam', 'architectural', 'plan-review')),
        ('Code & Security', ('security', 'code-review', 'code review', 'tdd', 'pytest', 'swiftui', 'git-workflow')),
        ('Design & Review', ('product-design', 'figma', 'interior-', 'design audit')),
        ('Marketing & Sales', ('sales', 'seo-', 'lead', 'marketing')),
        ('Research', ('research', 'librarian', 'retrieval')),
        ('Documents & Content', ('document', 'template', 'presentation', 'pdf', 'docx', 'writing')),
    )
    return next((category for category, terms in rules if any(term in text for term in terms)), 'General')


class ModuleCatalogue:
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / 'catalogue.json'

    def _read(self):
        return json.loads(self.path.read_text()) if self.path.exists() else {'editions': {}, 'lineages': {}}

    def presentation(self, module, *, index=None):
        index = self._read() if index is None else index
        explicit = index['editions'].get(module['module_id']) or {}
        source_version = str(module.get('source_version') or '')
        matched = _VERSION.fullmatch(source_version)
        author = str(module.get('source_author') or '')
        if author.startswith('Unspecified') or module.get('qualification') == 'FORK_UNTESTED':
            author = ''
        default = {'display_name': module.get('fork_label') or module['name'],
                   'display_version': matched.group(1) if matched else '', 'display_author': author,
                   'category': index['lineages'].get(module.get('source_key'), {}).get('category') or suggested_category(module),
                   'category_origin': 'operator' if module.get('source_key') in index['lineages'] else 'suggested', 'metadata_revision': None}
        return {**default, **explicit}

    def update(self, module, *, name, version, author, category):
        fields = {'display_name': _text(name, 120), 'display_version': _text(version, 32, optional=True),
                  'display_author': _text(author, 160, optional=True), 'category': _text(category, 80),
                  'category_origin': 'operator'}
        if fields['display_version']:
            matched = _VERSION.fullmatch(fields['display_version'])
            if not matched:
                raise ValueError('Use a version such as 1.1 or 1.1.0; the implementation ID remains unchanged')
            fields['display_version'] = matched.group(1)
        index = self._read()
        previous = index['editions'].get(module['module_id']) or {}
        event = {'module_id': module['module_id'], 'source_key': module.get('source_key'),
                 'previous_revision': previous.get('metadata_revision'), 'fields': fields,
                 'recorded_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'source': 'operator'}
        digest = hashlib.sha256(json.dumps(event, sort_keys=True).encode()).hexdigest()
        history = self.root / 'catalogue-history'
        history.mkdir(exist_ok=True)
        target = history / (digest + '.json')
        if not target.exists():
            target.write_text(json.dumps(event, indent=2))
        index['editions'][module['module_id']] = {**fields, 'metadata_revision': digest}
        if module.get('source_key'):
            index['lineages'][module['source_key']] = {'category': fields['category']}
        tmp = self.path.with_suffix('.new')
        tmp.write_text(json.dumps(index, indent=2))
        tmp.replace(self.path)
        return self.presentation(module, index=index)


def _text(value, limit, *, optional=False):
    if not isinstance(value, str) or len(value.encode()) > limit or any(ord(c) < 32 for c in value):
        raise ValueError('Invalid catalogue text field')
    if CREDENTIAL_PATTERN.search(value):
        raise ValueError('Remove credential-like material from catalogue text')
    value = value.strip()
    if not value and not optional:
        raise ValueError('Name and category must be nonempty')
    return value
