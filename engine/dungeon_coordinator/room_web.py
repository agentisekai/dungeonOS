"""Outcome transitions over frozen library rooms. Cycles are bounded, never executed implicitly."""
from __future__ import annotations

import json
import hashlib
import threading
import re
import unicodedata
from .board_routes import collect_board_routes
from .output_search import output_terms

_OUTCOMES = ('pass', 'fail', 'missing_info')


class RoomWeb:
    def __init__(self, module_library):
        self.library = module_library
        self.path = module_library.root / 'room-transitions.json'
        self.lock = threading.RLock()
        self.stamp = None
        self.nodes = {}
        self.successors = {}
        self.module_stamp = None
        self.module_nodes = {}
        self.module_successors = {}

    def _load(self):
        module_stamp = tuple(path.stat().st_mtime_ns if path.exists() else None for path in (self.library.index_path, self.library.root / 'catalogue.json'))
        files = sorted((self.library.root.parent / 'boards').glob('*.json'))
        stamp = (module_stamp, tuple((p.name, p.stat().st_mtime_ns) for p in files))
        if stamp == self.stamp and self.nodes:
            return
        if module_stamp != self.module_stamp or not self.module_nodes:
            self.module_nodes, self.module_successors = self._module_routes()
            self.module_stamp = module_stamp
        board_nodes, board_successors = collect_board_routes(self.library.root.parent)
        self.nodes = {**self.module_nodes, **board_nodes}
        self.successors = {**self.module_successors, **board_successors}
        self.stamp = stamp

    def _module_routes(self):
        index = self.library._index()
        ids = [s['current'] for s in index['sources'].values()] + index['forks']
        nodes, successors = {}, {}
        for module_id in ids:
            module = self.library.describe(module_id)
            previous = None
            for room in module['rooms']:
                node_id = f"{module_id}:{room['room_id']}"
                nodes[node_id] = {'node_id': node_id, 'module_id': module_id, 'room_id': room['room_id'],
                                  'output_artifacts': room['output_artifacts'], 'readiness': room['readiness'],
                                  'label': room['label'], 'purpose_category': room['purpose_category'],
                                  'executor': 'unbound' if room.get('mode') == 'unbound' or room.get('implementation_state') == 'UNBOUND' else 'script' if room.get('station_id') else 'model', 'purpose': room.get('purpose') or room['instructions'][:240],
                                  'module_label': module['display_name'],
                                  'qualification': module['qualification']}
                if previous:
                    successors[previous] = [node_id]
                previous = node_id
        return nodes, successors

    def summary(self):
        with self.lock:
            self._load()
            return {'room_count': len(self.nodes), 'module_count': len({n['module_id'] for n in self.module_nodes.values()}),
                    'board_room_count': len(self.nodes) - len(self.module_nodes), 'outcomes': list(_OUTCOMES), 'loops_supported': True, 'auto_execute': False}

    def search(self, query):
        with self.lock:
            self._load()
            if not isinstance(query, str) or len(query) > 512:
                raise ValueError('Room search must be under 512 characters')
            words = _search_text(query).split()
            matches = [n for n in self.nodes.values() if all(w in _search_text(
                f"{n['label']} {n['module_label']} {n['purpose']} {n['purpose_category']} {n['executor']} {output_terms(n['output_artifacts'])}") for w in words)]
            return {'rooms': sorted(matches, key=lambda n: (_search_text(n['label']), _search_text(n['module_label']), n['node_id']))}

    def _saved(self):
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def set_transition(self, *, from_node, to_node, outcome, max_visits=2, condition=''):
        with self.lock:
            self._load()
            if from_node not in self.nodes or to_node not in self.nodes:
                raise ValueError('Transitions must name existing library rooms')
            if outcome not in _OUTCOMES or type(max_visits) is not int or not 1 <= max_visits <= 12:
                raise ValueError('Choose pass/fail/missing_info and a visit limit from 1 to 12')
            if not isinstance(condition, str) or len(condition) > 1000:
                raise ValueError('Transition condition must be under 1000 characters')
            saved = self._saved()
            branch = {'to_node': to_node, 'max_visits': max_visits, 'condition': condition,
                      'origin': 'operator_defined', 'connection_type': 'outcome', 'requires_condition_review': bool(condition)}
            options = saved.setdefault(from_node, {}).setdefault(outcome, [])
            options = [o for o in options if o['to_node'] != to_node] + [branch]
            saved[from_node][outcome] = options
            if self.path.exists():
                previous = self.path.read_bytes()
                history = self.path.parent / 'transition-history'
                history.mkdir(exist_ok=True)
                version = history / (hashlib.sha256(previous).hexdigest() + '.json')
                if not version.exists():
                    version.write_bytes(previous)
            temp = self.path.with_suffix('.new')
            temp.write_text(json.dumps(saved, indent=2));temp.replace(self.path)
            return self.resolve(from_node, outcome=outcome)

    def resolve(self, node_id, *, outcome='pass', visits=None):
        with self.lock:
            self._load()
            if node_id not in self.nodes or outcome not in _OUTCOMES:
                raise ValueError('Unknown room or outcome')
            visits = visits or {}
            if not isinstance(visits, dict) or len(visits) > 256 or any(type(v) is not int or not 0 <= v <= 1000 for v in visits.values()):
                raise ValueError('Visit counts must be bounded nonnegative integers')
            saved = self._saved().get(node_id, {}).get(outcome, [])
            default = []
            if outcome == 'pass' and node_id in self.successors:
                default = [{'to_node': target, 'max_visits': 1, 'condition': 'Declared output is required by this room',
                            'origin': 'board_dependency' if node_id.startswith('board:') else 'source_workflow',
                            'connection_type': 'artifact', 'fanout': 'all_recipients'} for target in self.successors[node_id]]
            elif outcome == 'fail':
                default = [{'to_node': node_id, 'max_visits': 2,
                            'condition': 'Repair the cause and restore the last verified checkpoint before retry',
                            'origin': 'bounded_retry', 'connection_type': 'outcome'}]
            for edge in default:
                if node_id in self.nodes[edge['to_node']].get('control_predecessors', []):
                    edge.update(condition='Prerequisite must complete; artifact bindings are separate', connection_type='control')
            options, blocked = [], []
            targets = {edge['to_node'] for edge in saved}
            edges = saved + [edge for edge in default if edge['to_node'] not in targets]
            for edge in edges:
                target = self.nodes.get(edge['to_node'])
                if target is None:
                    continue
                option = {**target, **edge, 'loop_back': edge['to_node'] == node_id or visits.get(edge['to_node'], 0) > 0}
                (blocked if visits.get(edge['to_node'], 0) >= edge['max_visits'] else options).append(option)
            terminal = None
            if not options:
                terminal = {'pass': 'WORKFLOW_EXIT_REQUIRES_ACCEPTANCE', 'fail': 'HOLD_FOR_REPAIR',
                            'missing_info': 'REQUEST_EVIDENCE_BEFORE_CONTINUING'}[outcome]
            if outcome == 'pass' and self.nodes[node_id].get('binding_issues'):
                terminal = 'HOLD_FOR_DATA_CONTRACT'
            return {'room': self.nodes[node_id], 'outcome': outcome, 'options': options,
                    'blocked_by_visit_limit': blocked, 'terminal': terminal, 'auto_execute': False,
                    'note': 'Transitions are planning choices; they do not prove a room passed or authorize execution.'}


def _search_text(value):
    decomposed = unicodedata.normalize('NFKD', value).casefold()
    return re.sub(r'[\W_]+', ' ', ''.join(c for c in decomposed if not unicodedata.combining(c)))
