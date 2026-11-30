"""Source-backed inventory and preliminary disposition proposals, never auto-installing."""
from __future__ import annotations
from .install_defaults import plugin_roots, skill_roots
import hashlib
import json
from pathlib import Path
import re

from .library import project_source_allowed

GROUPS = [
 ('chief', ('chief', 'bluebeam', 'architectural', 'polycam'), 'CAD and permit artifact adapters', 'Keeps drafting and plan evidence in bounded domain rooms.'),
 ('research', ('research', 'crawl', 'search', 'librar', 'read-docs', 'news', 'transcript'), 'Source retrieval and evidence intake', 'Supplies citations and selected evidence before an offline worker starts.'),
 ('documents', ('pdf', 'docx', 'documents', 'xlsx', 'spreadsheet', 'sheets', 'pptx', 'presentation', 'slides', 'docs'), 'Document artifact adapters', 'Produces and checks client-facing artifacts with format-aware gates.'),
 ('execution', ('agent', 'harness', 'orchestrat', 'autonom', 'coordina', 'security', 'verification', 'tdd', 'test'), 'Execution and external gates', 'Can supply deterministic admission, confinement or artifact checks.'),
 ('continuity', ('handoff', 'memory', 'context', 'chronic', 'status'), 'Continuity and receipts', 'Preserves progress and helps resume from verified source records.'),
 ('connected', ('google', 'notion', 'mail', 'calendar', 'airtable', 'slack', 'zoom', 'pages'), 'Connected front-desk adapters', 'Can prepare bounded connected assistant tasks outside strict worker rooms.'),
 ('creative', ('image', 'design', 'art', 'figma', 'creative', 'theme', 'visual', 'motion', 'animation'), 'Creative and frontend artifact rooms', 'Can create project visuals or apps under explicit source and output contracts.'),
]


def describe(text, fallback):
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        if line.startswith('description:'):
            value = line.partition(':')[2].strip()
            if value in ('>', '>-', '|', '|-'):
                block = []
                for following in lines[idx+1:]:
                    if following and not following[0].isspace():
                        break
                    block.append(following.strip())
                value = ' '.join(block)
            return value.strip('"').strip("'")[:700]
    return next((line.strip('# ') for line in lines if line.strip() and not line.startswith('---')), fallback)[:700]


def screen(name, text, kind):
    low = (name + ' ' + describe(text, name)).lower()
    name_low = name.lower()
    def matches(value, words):
        return any(re.search(r'(?:^|[-_ :])' + re.escape(w) + r'(?:$|[-_ :])', value) for w in words)
    exact = next(((g, f, b) for g, words, f, b in GROUPS if matches(name_low, words)), None)
    group, family, benefit = exact or next(((g, f, b) for g, words, f, b in GROUPS if matches(low, words)), ('other', 'Specialist optional rooms', 'May serve a specific bounded task; demand should justify including it.'))
    pros = [benefit]
    cons = []
    if any(word in text.lower() for word in ('kanban', 'state.db', 'help-desk', 'lane-alarm')):
        cons.append('Contains legacy board/workflow assumptions that need removal for Dungeon OS.')
    if any(word in text.lower() for word in ('api key', 'credential', 'login', 'oauth', 'password')):
        cons.append('Requires a credential or login boundary; keep provider access in the front-desk broker.')
    if any(word in text.lower() for word in ('browser', 'mouse', 'screenshot', 'computer use')):
        cons.append('UI dependence adds focus, timing and visual-verification cost.')
    if any(word in text.lower() for word in ('cloud', 'upload', 'external', 'send', 'publish')):
        cons.append('Potential egress or external action; restrict to an explicitly admitted adapter.')
    if not cons:
        cons.append('Prompt guidance alone is not an executable gate; needs an input/output contract and a measured test.')
    if kind == 'plugin':
        cons.append('Broad plugin toolsets are excluded from strict workers; expose only a task-scoped broker action.')
    proposal = 'combine' if group in ('research', 'documents', 'continuity') else 'keep-as-room-adapter'
    if not project_source_allowed({'name': name}):
        proposal = 'exclude'
    return {'family': family, 'category': group, 'pros': pros, 'cons': cons, 'proposal': proposal,
            'dungeon_fit': ('Historical reference only; excluded from DungeonOS.' if proposal == 'exclude' else 'Convert useful capability into a room recipe or front-desk adapter; never load it globally.'),
            'review_status': 'preliminary source screening; owner discussion pending'}


def build_catalog(output_root):
    output_root = Path(output_root); output_root.mkdir(parents=True, exist_ok=True)
    paths = []
    for root in skill_roots():
        if root.exists():
            paths += list(root.rglob('SKILL.md'))
    items = []
    for path in sorted(set(paths)):
        if path.is_symlink() and not path.exists():
            continue
        text = path.read_text(errors='replace')
        name_match = re.search(r'^name:\s*(.+)$', text, re.MULTILINE)
        name = name_match.group(1).strip('"\'') if name_match else path.parent.name
        digest = hashlib.sha256(text.encode()).hexdigest()
        items.append({'id': hashlib.sha256(str(path).encode()).hexdigest()[:16], 'kind': 'skill', 'name': name,
                      'description': describe(text, name), 'source': str(path), 'sha256': digest,
                      'bytes': path.stat().st_size, **screen(name, text, 'skill')})
    for path in sorted(p for root in plugin_roots() if root.exists() for p in root.rglob('plugin.json')):
        if path.parent.name != '.codex-plugin':
            continue
        raw = json.loads(path.read_text())
        name = raw.get('name', path.parent.parent.name)
        description = str(raw.get('description', ''))
        items.append({'id': hashlib.sha256(str(path).encode()).hexdigest()[:16], 'kind': 'plugin', 'name': name,
                      'description': description, 'source': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                      'bytes': path.stat().st_size, **screen(name, description, 'plugin')})
    for plugin_root in (root for root in plugin_roots() if root.exists()):
        for folder in sorted(plugin_root.iterdir()):
            path = folder / 'plugin.yaml'
            if not path.is_file():
                continue
            text = path.read_text(errors='replace')
            match = re.search(r'^name:\s*(.+)$', text, re.MULTILINE)
            name = match.group(1).strip('"') if match else folder.name
            items.append({'id': hashlib.sha256(str(path).encode()).hexdigest()[:16], 'kind': 'plugin', 'name': name,
                          'description': describe(text, name), 'source': str(path), 'sha256': hashlib.sha256(text.encode()).hexdigest(),
                          'bytes': path.stat().st_size, **screen(name, text, 'plugin')})
    hashes = {}
    for item in items:
        hashes.setdefault(item['sha256'], []).append(item['id'])
    for item in items:
        item['duplicates'] = [i for i in hashes[item['sha256']] if i != item['id']]
        if item['duplicates']:
            item['cons'].append('Exact duplicate source content exists; consolidate to one canonical version.')
            if item['proposal'] != 'exclude':
                item['proposal'] = 'combine'
    catalog = {'scope': 'Shared skills, cached Codex skills/plugin manifests, and root Hermes skill/plugin files. Profile-specific overrides and remote-machine installs are not exhaustively covered; manifest presence is not enabled-state evidence.',
               'active_in_new_runner': [], 'decisions_applied': False, 'items': items}
    (output_root / 'catalog.json').write_text(json.dumps(catalog, indent=2))
    lines = ['# Skills and plugins: Dungeon OS triage', '',
             'All items below are excluded from the new runner by default. These are preliminary source-backed proposals, not completed semantic audits or final owner decisions. No originals were deleted or uninstalled. Source content was read to extract metadata, hash duplicates and flag integration concerns; no capability was executed by this inventory.', '',
             'Review together in the console. Keep means a candidate bounded room adapter, never a globally inherited skill. Plugin manifests can be cached without currently being enabled; this inventory does not prove installed/connected status.', '',
             '| Item | Type | Proposed | Benefit / fit | Costs / concerns | Source |', '|---|---|---|---|---|---|']
    for item in items:
        clean = lambda v: str(v).replace('|', '\\|').replace('\n', ' ')
        lines.append('| ' + ' | '.join([clean(item['name']), item['kind'], item['proposal'], clean(' '.join(item['pros'])), clean(' '.join(item['cons'])), f"[source](<{item['source']}>)"]) + ' |')
    (output_root / 'TRIAGE.md').write_text('\n'.join(lines)+'\n')
    return {'skills': sum(i['kind']=='skill' for i in items), 'plugins': sum(i['kind']=='plugin' for i in items), 'report': str(output_root/'TRIAGE.md')}
