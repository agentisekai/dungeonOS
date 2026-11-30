"""Read-only lookup of declared room outputs and real placed-level exports."""
from copy import deepcopy
import json
from pathlib import Path

from .board_routes import board_node_id
from .contract_matching import match_required_output
from .level_compiler import LevelCompiler
from .output_search import output_artifacts, output_terms, search_readiness

_MAX_BOARDS = 128
_MAX_BOARD_BYTES = 2 * 1024 * 1024
_MAX_DOCUMENT_CHARS = 262144


def _diagnostic(diagnostics, source, message):
    if len(diagnostics) < 30:
        diagnostics.append({'source': str(source)[:200], 'message': str(message)[:500]})


def _boards(service, diagnostics):
    result = {}
    folder = Path(service.root) / 'boards'
    paths = sorted(folder.glob('*.json'))
    if len(paths) > _MAX_BOARDS:
        _diagnostic(diagnostics, 'saved_boards', 'Saved-board scan limit reached; coverage is incomplete.')
    for path in paths[:_MAX_BOARDS]:
        try:
            if path.is_symlink() or path.stat().st_size > _MAX_BOARD_BYTES:
                raise ValueError('Symlinked or oversized saved board skipped')
            board = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(board, dict) or not isinstance(board.get('rooms'), list) or len(board['rooms']) > 256:
                raise ValueError('Invalid or oversized saved-board room list')
            levels = board.get('levels', [])
            if not isinstance(levels, list) or len(levels) > 256 or any(not isinstance(level, dict) for level in levels):
                raise ValueError('Invalid or oversized saved-board levels')
            bid = board.get('dungeon_id')
            if not isinstance(bid, str) or not bid or len(bid) > 160 or bid in result:
                raise ValueError('Missing, duplicate or oversized saved-board ID')
            result[bid] = board
        except (ValueError, OSError, TypeError) as error:
            _diagnostic(diagnostics, path.name, error)
    return result


def _text_match(text, query):
    return all(word in text.casefold() for word in query.casefold().split())


def _fresh_board_nodes(boards, diagnostics):
    nodes = []
    for board in boards.values():
        for room in board['rooms']:
            try:
                nodes.append({'node_id': board_node_id(board['dungeon_id'], room),
                    'board_id': board['dungeon_id'], 'board_room_id': room['id'],
                    'module_id': room.get('module_id'), 'room_id': room.get('module_room_id'),
                    'label': room.get('label') or room['id'], 'purpose': room.get('purpose') or room.get('mission') or '',
                    'module_label': board.get('label') or board['dungeon_id'],
                    'qualification': room.get('qualification'), 'readiness': search_readiness(room),
                    'output_artifacts': output_artifacts(room)})
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                _diagnostic(diagnostics, board['dungeon_id'] + ':room', error)
    return nodes


def _room_nodes(service, query, diagnostics, boards):
    try:
        return service.room_web.search(query)['rooms']
    except (ValueError, OSError, TypeError, KeyError) as error:
        _diagnostic(diagnostics, 'room_web', 'Catalogue lookup incomplete; using existing cache and fresh saved-board metadata: ' + str(error))
        cached = {**getattr(service.room_web, 'module_nodes', {}), **getattr(service.room_web, 'nodes', {})}
        nodes = [node for node in cached.values() if not node.get('board_id')]
        nodes.extend(_fresh_board_nodes(boards, diagnostics))
        return [node for node in nodes if _text_match(str(node.get('label', '')) + ' ' +
                str(node.get('module_label', '')) + ' ' + str(node.get('purpose', '')) + ' ' +
                output_terms(node.get('output_artifacts') or []), query)]


def _source_room(service, node, boards, modules):
    if node.get('board_id'):
        board = boards.get(node['board_id'])
        if board is None:
            raise ValueError('Saved board could not be read within the trusted scan')
        room = next((r for r in board['rooms'] if r.get('id') == node.get('board_room_id')), None)
    else:
        mid = node.get('module_id')
        if mid not in modules:
            modules[mid] = service.module_library.get(mid)
        room = next((r for r in modules[mid]['rooms'] if r.get('room_id') == node.get('room_id')), None)
    if room is None:
        raise ValueError('Source room is unavailable')
    return room


def _checks(room):
    return [{'path': c.get('path'), 'kind': c.get('kind'), 'configured': True}
            for c in room.get('checks', []) if isinstance(c, dict)]


def _room_piece(node, room, artifact, evidence):
    board_id = node.get('board_id')
    source_kind = 'board_room' if board_id else 'module_room'
    rid = room['id'] if board_id else room['room_id']
    return {'kind': 'room', 'source_kind': source_kind,
            'node_id': board_node_id(board_id, room) if board_id else node['node_id'],
            'board_id': board_id, 'module_id': room.get('module_id') if board_id else node.get('module_id'), 'room_id': rid,
            'source_room_id': node.get('room_id'), 'level_id': room.get('level_id'),
            'label': str((room.get('label') if board_id else node.get('label')) or rid)[:160], 'module_label': str(node.get('module_label') or '')[:160],
            'output': deepcopy(artifact), 'status': evidence['status'], 'match': evidence,
            'required_inputs': deepcopy(room.get('inputs') or []), 'inputs_specified': isinstance(room.get('inputs'), list),
            'declared_inputs': deepcopy(room.get('inputs')), 'declared_outputs': deepcopy(room.get('outputs')),
            'gates': _checks(room), 'qualification': room.get('qualification', node.get('qualification')),
            'workflow_qualification': room.get('qualification', node.get('qualification')),
            'module_qualification': node.get('qualification') if not board_id else None, 'workflow_eligible': room.get('workflow_eligible'),
            'readiness': search_readiness(room) if board_id else deepcopy(node.get('readiness') or {}), 'holds': [], 'verified_proposal': False}


def _room_pieces(service, nodes, required, boards, diagnostics):
    result, modules = [], {}
    for node in nodes:
        try:
            # Saved rooms may have fresher declarations than a fallback catalogue.
            # Immutable module versions can still use the cached metadata shortcut.
            if not node.get('board_id') and not any(match_required_output(required, a)['status'] != 'MISMATCH' for a in node.get('output_artifacts', [])):
                continue
            room = _source_room(service, node, boards, modules)
            for artifact in output_artifacts(room):
                evidence = match_required_output(required, artifact)
                if evidence['status'] != 'MISMATCH':
                    result.append(_room_piece(node, room, artifact, evidence))
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as error:
            _diagnostic(diagnostics, node.get('node_id', 'room'), error)
    return result


def _boundary_hold(board):
    try:
        LevelCompiler(board, {})
        paths = [p['export_path'] for level in board.get('levels', []) for p in level['exit_ports']]
        if len(paths) != len(set(paths)):
            raise ValueError('Level export storage paths collide')
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        return str(error)[:500]
    return None


def _level_artifacts(level, hold):
    contract = level.get('exit_contract') or {}
    exported = {p.get('export_path') for p in level.get('exit_ports', []) if isinstance(p, dict)}
    outputs = [p for p in contract.get('outputs', []) if p in exported]
    room = {'outputs': outputs, 'checks': contract.get('checks') or [],
            'output_contracts': contract.get('output_contracts') or {}}
    artifacts = output_artifacts(room)
    if hold:
        for artifact in artifacts:
            artifact.update(required_fields_basis='unspecified', acceptance='')
            if artifact['format_basis'] == 'check':
                artifact['format_basis'] = 'unspecified'
    return artifacts


def _level_piece(board, level, artifact, evidence, hold):
    if hold:
        evidence = deepcopy(evidence)
        evidence['status'] = 'NEEDS_SPECIFICATION'
        evidence['missing'].append({'field': 'level_exit_validation', 'required': 'Unchanged translated source checks',
                                    'actual': None, 'source': 'unspecified', 'reason': hold})
    entries = level.get('entry_ports') or []
    holds = [hold] if hold else []
    holds.extend('Bind required entry ' + str(p.get('path')) for p in entries if not p.get('binding'))
    member_readiness = [{'room_id': room['id'], **search_readiness(room)} for room in board['rooms']
                        if room['id'] in level.get('room_ids', [])]
    holds.extend(member['room_id'] + ': ' + blocker for member in member_readiness for blocker in member['blockers'])
    return {'kind': 'level', 'source_kind': 'placed_level', 'node_id': 'level:' + board['dungeon_id'] + ':' + level['id'],
            'board_id': board['dungeon_id'], 'board_revision_id': board.get('revision_id'),
            'module_id': level.get('module_id'), 'room_id': None, 'level_id': level['id'],
            'label': str(level.get('label') or level['id'])[:160], 'module_label': str(board.get('label') or board['dungeon_id'])[:160],
            'output': deepcopy(artifact), 'status': evidence['status'], 'match': evidence,
            'required_inputs': [p.get('path') for p in entries], 'inputs_specified': True,
            'entry_bindings': [{'path': p.get('path'), 'binding': deepcopy(p.get('binding'))} for p in entries],
            'declared_inputs': [p.get('path') for p in entries],
            'declared_outputs': deepcopy((level.get('exit_contract') or {}).get('outputs') or []),
            'gates': _checks({'checks': (level.get('exit_contract') or {}).get('checks') or []}),
            'qualification': level.get('qualification'), 'workflow_qualification': level.get('qualification'),
            'workflow_eligible': level.get('workflow_eligible'), 'verified_proposal': False, 'holds': holds,
            'readiness': {'state': 'NEEDS_CONFIGURATION' if holds else 'DECLARATION_ONLY_REQUIRES_EXECUTION',
                          'blockers': holds, 'members': member_readiness, 'inputs_available': 'UNTESTED'}}


def _level_pieces(boards, required, query, diagnostics):
    result = []
    for board in boards.values():
        hold = _boundary_hold(board) if board.get('levels') else None
        for level in board.get('levels', []):
            try:
                for artifact in _level_artifacts(level, hold):
                    text = str(level.get('label', '')) + ' ' + str(board.get('label', '')) + ' ' + output_terms([artifact])
                    if not _text_match(text, query):
                        continue
                    evidence = match_required_output(required, artifact)
                    if evidence['status'] != 'MISMATCH':
                        result.append(_level_piece(board, level, artifact, evidence, hold))
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                _diagnostic(diagnostics, board['dungeon_id'] + ':level', error)
    return result


def _group_modules(pieces):
    groups = {}
    for piece in pieces:
        if piece['source_kind'] != 'module_room':
            continue
        mid = piece['module_id']
        group = groups.setdefault(mid, {'module_id': mid, 'label': piece['module_label'],
                    'relationship': 'contains_matching_room', 'room_ids': [],
                    'workflow_qualification': piece.get('module_qualification'), 'verified_proposal': False})
        if piece['room_id'] not in group['room_ids']:
            group['room_ids'].append(piece['room_id'])
    return list(groups.values())


def find_contract_pieces(service, required, query='', limit=30):
    """Find declarations, never install, bind, execute or qualify a workflow."""
    match_required_output(required, {})
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('Contract search limit must be 1–50')
    if not isinstance(query, str) or len(query) > 512:
        raise ValueError('Contract search query must be at most 512 characters')
    query = query.strip() or required.get('query', '').strip() or required.get('name', '').strip()
    if len(query) > 512:
        raise ValueError('Contract search query must be at most 512 characters')
    diagnostics = []
    boards = _boards(service, diagnostics)
    nodes = _room_nodes(service, query, diagnostics, boards)
    if len(nodes) > 10000:
        _diagnostic(diagnostics, 'room_web', 'Room catalogue scan limit reached; coverage is incomplete.')
        nodes = nodes[:10000]
    candidates = _room_pieces(service, nodes, required, boards, diagnostics) + _level_pieces(boards, required, query, diagnostics)
    candidates.sort(key=lambda p: (p['status'] != 'DECLARED_MATCH', p['kind'], p['label'].casefold(), p['node_id'], p['output']['path']))
    pieces, chars = [], 0
    for candidate in candidates[:limit]:
        length = len(json.dumps(candidate, ensure_ascii=False))
        if chars + length > _MAX_DOCUMENT_CHARS:
            _diagnostic(diagnostics, 'result', 'Result document size limit reached; narrow the query.')
            break
        chars += length
        pieces.append(candidate)
    declared = sum(p['status'] == 'DECLARED_MATCH' for p in pieces)
    return {'required': deepcopy(required), 'query': query, 'pieces': pieces, 'module_groups': _group_modules(pieces),
            'matched_declarations': declared, 'total_candidates': len(candidates), 'truncated': len(pieces) < len(candidates),
            'missing_capability': None if declared else 'No declared output match was found in the searched metadata; unspecified candidates need review. Coverage may be incomplete.',
            'diagnostics': diagnostics, 'verified_proposal': False,
            'verification': 'UNTESTED_DECLARATION', 'note': 'Inputs are named requirements, not available resources. A module containing a matching room is not a qualified workflow or a declared module export.'}
