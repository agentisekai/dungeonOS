"""Explicit board authority for a gathered Markdown brief to become a Scout input."""

from .research_lookup import parse_question, terms
from .source_fidelity import CREDENTIAL_PATTERN


def validate_research_question(path, question):
    if not path.startswith('in/') or not path.lower().endswith('.md'):
        raise ValueError('A research question can supply a declared Markdown input under in/')
    if not isinstance(question, str) or not 12 <= len(question.encode()) <= 400 or CREDENTIAL_PATTERN.search(question):
        raise ValueError('Declare a concrete research question of 12–400 bytes without credential-like material')
    need, _ = parse_question(question)
    if len(need) < 12 or len(terms(need)) < 2:
        raise ValueError('A research question must state the information needed; source leads are optional')


def planned_research_inputs(board, starter):
    rooms = board['rooms']
    if board.get('levels') or any(room.get('level_id') or room.get('scope_io') is not None for room in rooms):
        return {}
    nemesis = (board.get('module_spec') or {}).get('nemesis')
    if nemesis is None and any(not room.get('station_id') for room in rooms):
        return {}
    entries = nemesis.get('research', []) if isinstance(nemesis, dict) else []
    if not isinstance(entries, list):
        raise ValueError('Nemesis needs a bounded research list')
    locks = {(row['input'], row['room_id']) for row in entries if isinstance(row, dict)
             and isinstance(row.get('input'), str) and isinstance(row.get('room_id'), str)}
    result = {}
    for room in rooms:
        declared = set(room.get('inputs') or [])
        for path, contract in (room.get('input_contracts') or {}).items():
            if path not in declared or path in starter or 'research_question' not in contract:
                continue
            if nemesis is not None and (path, room['id']) not in locks:
                continue
            question = contract['research_question']
            validate_research_question(path, question)
            if path in result and result[path] != question:
                raise ValueError('Rooms must agree on the research question for ' + path)
            result[path] = question
    return result


def stage_research_input(checkpoint, path):
    from .worker import checked_path

    brief = checked_path(checkpoint, 'research_brief.md')
    target = checked_path(checkpoint, path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('xb') as stream:
        stream.write(brief.read_bytes())
