"""Local, versioned skill modules. Importing sources grants no execution capability."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import re
import time
import threading
from pathlib import Path

from .library import project_source_allowed, require_project_source
from .skill_compiler import decompose_library_skill, decompose_skill_markdown
from .room_blueprints import adapt_room
from .module_catalogue import ModuleCatalogue
from .room_categories import room_purpose, PURPOSE_CATEGORIES
from .output_search import output_artifacts, search_readiness


class ModuleLibrary:
    def __init__(self, root, capability_library):
        self.root = root / 'module-library'
        self.modules = self.root / 'versions'
        self.modules.mkdir(parents=True, exist_ok=True)
        self.index_path = self.root / 'index.json'
        self.library = capability_library
        self.lock = threading.RLock()

    def _index(self):
        if not self.index_path.exists():
            return {'sources': {}, 'forks': [], 'issues': []}
        return json.loads(self.index_path.read_text())

    def _write_index(self, index):
        temp = self.index_path.with_suffix('.new')
        temp.write_text(json.dumps(index, indent=2))
        temp.replace(self.index_path)

    def _retain(self, module):
        encoded = json.dumps(module, sort_keys=True, ensure_ascii=False).encode()
        module_id = hashlib.sha256(encoded).hexdigest()
        record = {**module, 'module_id': module_id}
        try:
            with (self.modules / f'{module_id}.json').open('x') as stream:
                json.dump(record, stream, indent=2, ensure_ascii=False)
        except FileExistsError:
            pass
        return record

    def get(self, module_id):
        if not isinstance(module_id, str) or not re.fullmatch(r'[a-f0-9]{64}', module_id):
            raise ValueError('Invalid module version ID')
        record = json.loads((self.modules / f'{module_id}.json').read_text())
        content = {k: v for k, v in record.items() if k != 'module_id'}
        digest = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if digest != module_id or record.get('module_id') != module_id:
            raise ValueError('Module version checksum mismatch')
        return record

    def candidate(self, module_id):
        """Resolve active use against current scope without changing historical versions."""
        module = self.get(module_id)
        require_project_source(module)
        if module.get('library_id'):
            if self.library is None:
                raise ValueError('A source catalog is required to admit this external module')
            require_project_source(self.library.get(module['library_id']))
        return module

    def describe(self, module_id):
        module = self.get(module_id)
        presentation = ModuleCatalogue(self.root).presentation(module)
        rooms = []
        for original in module['rooms']:
            room = {**original, 'label': original.get('label') or original.get('checkpoint') or
                    (presentation['display_name'] if original['room_id'] == 'original_skill' else original['room_id'])}
            rooms.append({**room, **room_purpose(room), 'output_artifacts': output_artifacts(room),
                          'readiness': search_readiness(room)})
        return {**module, **presentation, 'purpose_categories': list(PURPOSE_CATEGORIES), 'rooms': rooms}

    def _snapshot(self, item):
        try:
            return decompose_library_skill(self.library, item['id'], max_skill_bytes=1024 * 1024)['compiled']
        except ValueError as exc:
            if not str(exc).startswith('Library source changed;'):
                raise
        # Drift may be archived as inert, unreviewed source. It cannot be admitted via
        # CapabilityLibrary or inherit the old source's qualification/checksum.
        source = Path(item['source'])
        raw = source.read_bytes()
        if len(raw) > 1024 * 1024:
            raise ValueError('Library source exceeds one MiB')
        return decompose_skill_markdown(raw.decode('utf-8'), skill_name=item['name'],
                                        source_ref=str(source), library_ids=[item['id']],
                                        max_skill_bytes=1024 * 1024)['compiled']

    def refresh(self):
        with self.lock:
            return self._refresh()

    def _retain_source(self, index, item, comp):
        """Retain canonical inert source metadata and advance only this history."""
        source_key = hashlib.sha256(item['source'].encode()).hexdigest()
        module = self._retain({
            'name': comp['skill_name'], 'description': comp['description'],
            'source_key': source_key, 'library_id': item['id'], 'source': comp['source'],
            'source_sha256': comp['source_sha256'], 'source_author': comp['source_author'],
            'source_version': comp['source_version'], 'source_markdown': comp['source_markdown'],
            'compiler_version': comp['compiler_version'], 'rooms': comp['rooms'],
            'decomposition_status': comp['decomposition_status'],
            'dependency_status': 'SOURCE_REFERENCES_RETAINED_NOT_CLOSURE_VERIFIED',
            'qualification': ('IMPORTED_SOURCE_CHANGED' if comp['source_sha256'] != item['sha256'] else 'IMPORTED_UNTESTED'),
            'catalog_sha256': item['sha256'], 'test_evidence': [],
            'installed': False, 'tools_granted': [], 'workflow_eligible': False,
        })
        history = list(index['sources'].get(source_key, {}).get('versions', []))
        if module['module_id'] not in history:
            history.append(module['module_id'])
        index['sources'][source_key] = {'current': module['module_id'], 'versions': history}
        return module

    def _refresh(self):
        """Snapshot each accessible reviewed catalog source, without running skill instructions."""
        index = self._index()
        issues = []
        for item in self.library.entries():
            if item.get('kind') != 'skill' or not project_source_allowed(item):
                continue
            try:
                comp = self._snapshot(item)
            except (ValueError, OSError, UnicodeError) as exc:
                issues.append({'library_id': item['id'], 'name': item.get('name'),
                               'source': item['source'], 'status': 'IMPORT_HOLD', 'reason': str(exc)[:300]})
                continue
            self._retain_source(index, item, comp)
        index['issues'] = issues
        index['refreshed_at'] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self._write_index(index)
        return self.summary()

    def fork(self, module_id, *, label, room_edits):
        with self.lock:
            return self._fork(module_id, label=label, room_edits=room_edits)

    def _fork(self, module_id, *, label, room_edits):
        """Retain upstream bytes/author and fork only the requested room adaptations."""
        if not isinstance(label, str) or not label.strip() or not isinstance(room_edits, dict):
            raise ValueError('A fork label and room_edits object are required')
        original = self.get(module_id)
        fork = deepcopy(original)
        fork.pop('module_id')
        fork['parent_module_id'] = module_id
        fork['fork_label'] = label.strip()[:160]
        fork['qualification'] = 'FORK_UNTESTED'
        fork['test_evidence'] = []
        fork['workflow_eligible'] = False
        by_id = {r['room_id']: r for r in fork['rooms']}
        for room in fork['rooms']:
            room['data_classification'] = 'local-only'
        if not room_edits or set(room_edits) - set(by_id):
            raise ValueError('room_edits must name existing source rooms')
        for rid, text in room_edits.items():
            if not isinstance(text, str) or not text.strip() or len(text.encode()) > 32768:
                raise ValueError('Room adaptation must be nonempty text under 32 KiB')
            by_id[rid]['instructions'] = text
            by_id[rid]['adapted'] = True
            # Mission is a bounded view; full adaptation remains in instructions.
            by_id[rid]['mission'] = f"[{fork['name']} :: {rid}] {text}".encode()[:1350].decode(errors='ignore')
        record = self._retain(fork)
        index = self._index()
        if record['module_id'] not in index['forks']:
            index['forks'].append(record['module_id'])
        self._write_index(index)
        return record

    def summary(self):
        index = self._index()
        catalogue = ModuleCatalogue(self.root)
        presentation_index = catalogue._read()
        ids = [v['current'] for v in index['sources'].values()] + index['forks']
        items = []
        sources = {item['id']: item for item in self.library.entries()} if self.library is not None else {}
        for module_id in ids:
            module = self.get(module_id)
            if not project_source_allowed(module):
                continue
            source_id = module.get('library_id')
            if source_id and (source_id not in sources or not project_source_allowed(sources[source_id])):
                continue
            items.append({k: module.get(k) for k in (
                'module_id', 'source_baseline', 'builtin_tool', 'doctor_scope', 'name', 'description', 'source', 'source_key', 'source_author', 'source_sha256',
                'source_version', 'parent_module_id', 'fork_label', 'qualification', 'workflow_eligible',
            )} | {'room_count': len(module['rooms']), 'output_artifacts': [artifact for r in module['rooms'] for artifact in output_artifacts(r)], 'room_purposes': sorted({room_purpose(r)['purpose_category'] for r in module['rooms']}), **catalogue.presentation(module, index=presentation_index)})
        return {'items': items, 'purpose_categories': list(PURPOSE_CATEGORIES), 'categories': sorted({i['category'] for i in items}), 'source_count': len(index['sources']),
                'version_count': sum(len(s['versions']) for s in index['sources'].values()) + len(index['forks']),
                'room_count': sum(i['room_count'] for i in items), 'issues': index['issues'],
                'refreshed_at': index.get('refreshed_at'), 'source_versions': index['sources'], 'installed': False, 'tools_granted': []}

    def update_presentation(self, module_id, **fields):
        with self.lock:
            return ModuleCatalogue(self.root).update(self.get(module_id), **fields)

    def import_dungeon(self, root, *, name):
        from .dungeon_import import read_legacy_dungeon
        with self.lock:
            record = self._retain(read_legacy_dungeon(root, name=name))
            index = self._index()
            if record['module_id'] not in index['forks']:
                index['forks'].append(record['module_id'])
            self._write_index(index)
            return record

    def register_support_tools(self):
        from .support_modules import support_blueprints, script_blueprints
        with self.lock:
            index, result = self._index(), []
            previous = deepcopy(index)
            for blueprint in support_blueprints() + script_blueprints():
                record = self._retain(blueprint)
                key = record['source_key']
                history = list(index['sources'].get(key, {}).get('versions', []))
                if record['module_id'] not in history:
                    history.append(record['module_id'])
                index['sources'][key] = {'current': record['module_id'], 'versions': history}
                result.append(record)
            if index != previous:
                self._write_index(index)
            return result

    def fork_room(self, module_id, *, room_id, **changes):
        with self.lock:
            original = self.get(module_id)
            room = next((r for r in original['rooms'] if r['room_id'] == room_id), None)
            if room is None:
                raise ValueError('Unknown source room')
            adapted = adapt_room(room, **changes)
            fork = {k: deepcopy(v) for k, v in original.items() if k != 'module_id'}
            fork.update({'parent_module_id': module_id, 'parent_room_id': room_id,
                         'fork_label': changes['label'], 'module_type': 'room', 'rooms': [adapted],
                         'qualification': 'FORK_UNTESTED', 'test_evidence': [], 'workflow_eligible': False})
            record = self._retain(fork)
            index = self._index()
            if record['module_id'] not in index['forks']:
                index['forks'].append(record['module_id'])
            self._write_index(index)
            return record

    def import_markdown(self, markdown, *, source_ref='inline'):
        from .module_source_import import import_markdown
        return import_markdown(self, markdown, source_ref=source_ref)

    def convert_skill(self, item_id):
        with self.lock:
            item = self.library.get(item_id)
            compiled = self._snapshot(item)
            key = hashlib.sha256(item['source'].encode()).hexdigest()
            index = self._index()
            current = index['sources'].get(key, {}).get('current')
            if current:
                module = self.get(current)
                if (module['source_sha256'] == compiled['source_sha256']
                        and module.get('compiler_version') == compiled['compiler_version']):
                    return module
            module = self._retain_source(index, item, compiled)
            self._write_index(index)
            return module

    def room_from_board(self, board, *, room_id, **changes):
        with self.lock:
            room = next((r for r in board['rooms'] if r['id'] == room_id), None)
            if room is None:
                raise ValueError('Unknown room on the active board')
            if room.get('module_id') and room.get('module_room_id'):
                return self.fork_room(room['module_id'], room_id=room['module_room_id'], **changes)
            adapted = adapt_room(room, **changes)
            adapted['room_id'] = 'room_01'
            source_text = board.get('source_markdown') or json.dumps(room.get('origin_room') or room, sort_keys=True)
            digest = hashlib.sha256(source_text.encode()).hexdigest()
            record = self._retain({'name': changes['label'], 'fork_label': changes['label'],
                'description': changes['purpose'], 'module_type': 'room',
                'source_key': hashlib.sha256(f"{board['dungeon_id']}:{room_id}".encode()).hexdigest(),
                'source': room.get('source_path') or str(self.root.parent / 'boards' / f"{board['dungeon_id']}.json"),
                'source_sha256': digest, 'source_version': board.get('revision_id') or digest,
                'source_author': room.get('source_author') or 'Unspecified (original blueprint retained)',
                'source_markdown': source_text, 'library_id': board.get('source_skill_id') or '',
                'parent_board_id': board['dungeon_id'], 'parent_room_id': room_id,
                'rooms': [adapted], 'qualification': 'FORK_UNTESTED', 'workflow_eligible': False,
                'test_evidence': [], 'installed': False, 'tools_granted': []})
            index = self._index()
            if record['module_id'] not in index['forks']:
                index['forks'].append(record['module_id'])
            self._write_index(index)
            return record
