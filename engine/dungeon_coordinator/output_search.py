"""Searchable deliverable contracts without exposing private expected answer values."""
from __future__ import annotations

from .handoff_specs import output_shape, check_description
from .room_readiness import room_readiness


def output_artifacts(room):
    result = []
    for path in room.get('outputs', []):
        contract = (room.get('output_contracts') or {}).get(path) or {}
        shape = output_shape(room, path)
        check = next((c for c in (room.get('checks') or []) if c.get('path') == path), None)
        try:
            acceptance = check_description(check) if check else ''
        except (KeyError, TypeError):
            acceptance = ''
        result.append({'path': path, 'name': contract.get('name') or '', 'kind': contract.get('kind') or 'unspecified',
                       'format': contract.get('format') or ('JSON' if shape else path.rsplit('.', 1)[-1].upper() if '.' in path else ''),
                       'format_basis': 'declared' if contract.get('format') else 'check' if shape else 'filename' if '.' in path else 'unspecified',
                       'interaction': contract.get('interaction') or 'unspecified',
                       'interaction_details': contract.get('interaction_details') or '',
                       'opens_with': contract.get('opens_with') or '',
                       'constraints': contract.get('constraints') or '',
                       'required_libraries': contract.get('required_libraries') or [],
                       'language': contract.get('language') or '', 'language_version': contract.get('language_version') or '',
                       'checker_version': contract.get('checker_version') or '',
                       'style': contract.get('style') or '',
                       'required_state': contract.get('required_state') or 'unspecified',
                       'description': contract.get('description') or '', 'criteria': contract.get('criteria') or '',
                       'required_fields': (shape or {}).get('required') or [],
                       'required_fields_basis': 'configured_check' if shape else 'unspecified', 'acceptance': acceptance})
    return result


def output_terms(artifacts):
    return ' '.join(' '.join(str(artifact.get(key) or '') for key in
                   ('path', 'name', 'kind', 'format', 'interaction', 'interaction_details', 'opens_with', 'constraints', 'required_libraries',
                    'language', 'language_version', 'checker_version', 'style', 'required_state', 'description', 'criteria', 'required_fields', 'acceptance'))
                    for artifact in artifacts).replace('_', ' ')


def search_readiness(room):
    try:
        readiness = room_readiness(room)
        return {k: readiness[k] for k in ('state', 'capability', 'blockers')}
    except ValueError:
        return {'state': 'NEEDS_CONFIGURATION', 'capability': 'Unresolved executor', 'blockers': ['Executor binding needs review.']}
