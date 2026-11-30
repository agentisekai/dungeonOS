"""Bridge verified Dungeon Maker v3 phase catalogs and dependency impact into Hermes."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any
from dsh.phase_library import affected_dependencies, read_json, validate_catalog, write_catalog

from .install_defaults import approved_roots, phase_catalog_roots

_ALLOWED_CATALOG_ROOTS = approved_roots()
_CATALOG_ID_RE = re.compile(r'^cat_[a-f0-9]{64}$')
_OCC_VERSION_RE = re.compile(r'^ov_[a-f0-9]{64}$')


def _truncate_utf8(text: str, budget: int) -> tuple[str, bool]:
    encoded = text.encode('utf-8')
    if len(encoded) <= budget:
        return text, False
    return encoded[:budget].decode('utf-8', errors='ignore'), True


class PhaseLibraryBridge:
    """Discovers, validates, snapshots, and analyzes Dungeon Maker v3 phase catalogs."""

    def __init__(
        self,
        runtime_root: Path | str,
        catalog_roots: list[Path | str] | None = None,
        *,
        designer_root: Path | str | None = None,
        store: Any = None,
        approved_roots: list[Path | str] | tuple[Path, ...] | None = None,
    ) -> None:
        self.runtime_root = Path(runtime_root)
        self.local_catalogs_dir = self.runtime_root / 'phase-catalogs'
        if self.local_catalogs_dir.is_symlink():
            raise ValueError('Owned phase-catalogs directory cannot be a symlink')
        self.local_catalogs_dir.mkdir(parents=True, exist_ok=True)
        default_roots = [
            self.local_catalogs_dir,
            *phase_catalog_roots(),
        ]
        sources = [Path(p) for p in catalog_roots] if catalog_roots is not None else default_roots
        self.catalog_roots = list(dict.fromkeys([self.local_catalogs_dir, *sources]))
        self.designer_root = Path(designer_root) if designer_root is not None else (self.runtime_root / 'designer')
        self.store = store
        roots = _ALLOWED_CATALOG_ROOTS if approved_roots is None else approved_roots
        self.approved_roots = tuple(Path(path).resolve() for path in (self.runtime_root, *roots, *self.catalog_roots))

    def _scan_files(self) -> list[Path]:
        files: list[Path] = []
        seen_paths: set[Path] = set()
        for root in self.catalog_roots:
            if not root.is_dir():
                continue
            for pattern in ('*/catalog.json', 'catalog.json'):
                for candidate in sorted(root.glob(pattern)):
                    resolved = candidate.resolve()
                    if resolved.is_relative_to(root.resolve()) and resolved not in seen_paths and candidate.is_file() and not candidate.is_symlink():
                        seen_paths.add(resolved)
                        files.append(candidate)
        return files

    def _load_validated(self) -> tuple[dict[str, tuple[Path, dict[str, Any]]], list[dict[str, str]]]:
        valid: dict[str, tuple[Path, dict[str, Any]]] = {}
        invalid: list[dict[str, str]] = []
        for path in self._scan_files():
            try:
                data = read_json(path)
                validate_catalog(data)
            except (ValueError, OSError, TypeError, KeyError, json.JSONDecodeError) as exc:
                invalid.append({'path': str(path), 'error': str(exc)[:300]})
                continue
            cid = data['catalog_id']
            if cid not in valid:
                valid[cid] = (path, data)
        return valid, invalid

    @staticmethod
    def _summary(path: Path, data: dict[str, Any]) -> dict[str, Any]:
        return {
            'catalog_id': data['catalog_id'],
            'path': str(path),
            'grounding_valid': True,
            'semantic_qualification': False,
            'status': data['status'],
            'derivation': data['derivation'],
            'source_count': len(data['sources']),
            'occurrence_count': len(data['occurrences']),
            'match_proposal_count': len(data['match_proposals']),
            'credits': data['credits'],
        }

    def list_catalogs(self) -> dict[str, Any]:
        valid, invalid = self._load_validated()
        return {
            'catalogs': [self._summary(path, data) for _cid, (path, data) in sorted(valid.items())],
            'invalid': invalid,
            'semantic_qualification': False,
        }

    def register_catalog(self, source_catalog_path: str) -> dict[str, Any]:
        if not isinstance(source_catalog_path, str) or not source_catalog_path.strip():
            raise ValueError('Catalog path is required')
        candidate = Path(source_catalog_path)
        src = candidate.resolve(strict=True)
        if not any(src.is_relative_to(root) for root in self.approved_roots):
            raise ValueError('Catalog source must reside under approved work or catalog roots')
        if not src.is_file() or candidate.is_symlink():
            raise ValueError('Catalog source must be a regular file')
        data = read_json(src)
        validate_catalog(data)
        dest = write_catalog(self.local_catalogs_dir, data)
        return self._summary(dest / 'catalog.json', data)

    def search(
        self,
        query: str = '',
        *,
        operation: str | None = None,
        catalog_id: str | None = None,
        limit: int = 12,
    ) -> dict[str, Any]:
        if not isinstance(query, str) or len(query.encode('utf-8')) > 512:
            raise ValueError('Phase query must be under 512 bytes')
        if not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError('Invalid phase search limit')
        if catalog_id is not None and not _CATALOG_ID_RE.fullmatch(catalog_id):
            raise ValueError('Invalid catalog_id')
        if operation is not None and (not isinstance(operation, str) or not operation.strip()):
            raise ValueError('Invalid operation filter')

        valid, _invalid = self._load_validated()
        terms = set(re.findall(r'[a-z0-9]+', query.lower()))
        ranked: list[tuple[int, str, str, dict[str, Any]]] = []
        for cid, (_path, data) in valid.items():
            if catalog_id and cid != catalog_id:
                continue
            sources_by_ver = {s['source_version']: s for s in data['sources']}
            for occ in data['occurrences']:
                if operation and occ['operation'] != operation:
                    continue
                src = sources_by_ver[occ['source_version']]
                haystack = ' '.join([
                    occ['operation'],
                    occ['input_type'],
                    occ['output_type'],
                    occ['scope'],
                    ' '.join(occ['constraints']),
                    occ['proposed_check'],
                    occ['quote'][:512],
                    src['path'],
                    src['author'],
                    src['repository'],
                ]).lower()
                hay_terms = set(re.findall(r'[a-z0-9]+', haystack))
                op_terms = set(re.findall(r'[a-z0-9]+', occ['operation'].lower()))
                score = 8 * len(terms & op_terms) + len(terms & hay_terms)
                if query.strip().lower() == occ['operation'].lower():
                    score += 50
                if terms and not score:
                    continue
                quote_preview, truncated = _truncate_utf8(occ['quote'], 1024)
                entry = {
                    'catalog_id': cid,
                    'occurrence_id': occ['occurrence_id'],
                    'occurrence_version': occ['occurrence_version'],
                    'source_id': src['source_id'],
                    'source_version': src['source_version'],
                    'operation': occ['operation'],
                    'input_type': occ['input_type'],
                    'output_type': occ['output_type'],
                    'scope': occ['scope'],
                    'constraints': list(occ['constraints']),
                    'proposed_check': occ['proposed_check'],
                    'unresolved': list(occ['unresolved']),
                    'status': occ['status'],
                    'start_line': occ['start_line'],
                    'end_line': occ['end_line'],
                    'quote': quote_preview,
                    'quote_truncated': truncated,
                    'author': src['author'],
                    'repository': src['repository'],
                    'path': src['path'],
                    'revision': src['revision'],
                    'license_id': src['license_id'],
                }
                ranked.append((-score, cid, occ['occurrence_version'], entry))

        ranked.sort(key=lambda row: row[:3])
        items = [row[3] for row in ranked[:limit]]
        return {
            'query': query,
            'items': items,
            'grounding_valid': True,
            'semantic_qualification': False,
            'installed': False,
            'tools_granted': [],
        }

    def snapshot_occurrence(self, catalog_id: str, occurrence_version: str, *, budget: int = 1024) -> dict[str, Any]:
        if not isinstance(catalog_id, str) or not _CATALOG_ID_RE.fullmatch(catalog_id):
            raise ValueError('Invalid catalog_id')
        if not isinstance(occurrence_version, str) or not _OCC_VERSION_RE.fullmatch(occurrence_version):
            raise ValueError('Invalid occurrence_version')
        if not isinstance(budget, int) or not 64 <= budget <= 8192:
            raise ValueError('Invalid snapshot budget')

        valid, _invalid = self._load_validated()
        if catalog_id not in valid:
            raise ValueError('Unknown or invalid phase catalog: ' + catalog_id)
        _path, data = valid[catalog_id]
        occ = next((o for o in data['occurrences'] if o['occurrence_version'] == occurrence_version), None)
        if occ is None:
            raise ValueError('Unknown occurrence_version in catalog: ' + occurrence_version)
        src = next(s for s in data['sources'] if s['source_version'] == occ['source_version'])
        quote, truncated = _truncate_utf8(occ['quote'], budget)
        return {
            'catalog_id': catalog_id,
            'occurrence_id': occ['occurrence_id'],
            'occurrence_version': occ['occurrence_version'],
            'source_id': src['source_id'],
            'source_version': src['source_version'],
            'source_text_sha256': src['text_sha256'],
            'operation': occ['operation'],
            'input_type': occ['input_type'],
            'output_type': occ['output_type'],
            'scope': occ['scope'],
            'constraints': list(occ['constraints']),
            'proposed_check': occ['proposed_check'],
            'status': occ['status'],
            'grounding_valid': True,
            'semantic_qualification': False,
            'installed': False,
            'tools_granted': [],
            'credit': {
                'author': src['author'],
                'repository': src['repository'],
                'path': src['path'],
                'revision': src['revision'],
                'license_id': src['license_id'],
            },
            'quote': quote,
            'truncated': truncated,
        }

    def _add_draft_edges(self, graph: dict[str, list[str]]) -> set[str]:
        draft_ids: set[str] = set()
        if not self.designer_root.is_dir():
            return draft_ids
        for draft_file in sorted(self.designer_root.glob('draft_*.json')):
            try:
                draft = json.loads(draft_file.read_text(encoding='utf-8'))
            except (OSError, json.JSONDecodeError):
                continue
            did = draft.get('draft_id')
            if not isinstance(did, str):
                continue
            occ_deps = {
                ref['occurrence_version']
                for room in draft.get('rooms', [])
                for ref in (room.get('phase_refs') or [])
                if isinstance(ref.get('occurrence_version'), str) and ref['occurrence_version']
            }
            if occ_deps:
                for ov in occ_deps:
                    graph.setdefault(ov, [])
                graph[did] = sorted(occ_deps)
                draft_ids.add(did)
        return draft_ids

    def _add_job_edges(self, graph: dict[str, list[str]], draft_ids: set[str]) -> None:
        if self.store is None or not hasattr(self.store, 'list_jobs'):
            return
        for job in self.store.list_jobs():
            jid = job.get('job_id')
            admission = ((job.get('payload') or {}).get('metadata') or {}).get('admission')
            if not isinstance(jid, str) or not isinstance(admission, dict):
                continue
            deps: set[str] = set()
            did = admission.get('draft_id')
            if isinstance(did, str) and did in draft_ids:
                deps.add(did)
            for snaps in (admission.get('room_phase_references') or {}).values():
                for snap in snaps or []:
                    ov, sv = snap.get('occurrence_version'), snap.get('source_version')
                    if isinstance(sv, str) and sv:
                        graph.setdefault(sv, [])
                    if isinstance(ov, str) and ov:
                        ov_deps = graph.setdefault(ov, [])
                        if isinstance(sv, str) and sv and sv not in ov_deps:
                            ov_deps.append(sv)
                            ov_deps.sort()
                        if not deps:
                            deps.add(ov)
            if deps:
                graph[jid] = sorted(deps)

    def dependency_graph(self) -> dict[str, list[str]]:
        valid, _invalid = self._load_validated()
        graph: dict[str, list[str]] = {}
        for _cid, (_path, data) in valid.items():
            for src in data['sources']:
                graph.setdefault(src['source_version'], [])
            for occ in data['occurrences']:
                graph.setdefault(occ['source_version'], [])
                deps = graph.setdefault(occ['occurrence_version'], [])
                if occ['source_version'] not in deps:
                    deps.append(occ['source_version'])
                    deps.sort()
        draft_ids = self._add_draft_edges(graph)
        self._add_job_edges(graph, draft_ids)
        return graph

    def impact(self, changed: list[str]) -> dict[str, Any]:
        if not isinstance(changed, list) or not 1 <= len(changed) <= 32 or any(not isinstance(c, str) or not c.strip() for c in changed):
            raise ValueError('Provide 1–32 changed node identifiers')
        graph = self.dependency_graph()
        report = affected_dependencies(graph, [c.strip() for c in changed])
        affected = report['affected']
        return {
            **report,
            'affected_sources': [n for n in affected if n.startswith('sv_')],
            'affected_occurrences': [n for n in affected if n.startswith('ov_')],
            'affected_drafts': [n for n in affected if n.startswith('draft_')],
            'affected_jobs': [n for n in affected if n.startswith('dng_')],
        }
