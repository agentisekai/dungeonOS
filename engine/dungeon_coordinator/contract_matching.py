"""Compare bounded output declarations without asserting execution or task compatibility."""
from copy import deepcopy

from .handoffs import INTERACTIONS, KINDS

_TEXT_LIMITS = {'name': 160, 'query': 1000, 'format': 32, 'language': 64, 'language_version': 64,
                'checker_version': 64, 'style': 1000, 'constraints': 2000, 'criteria': 1500,
                'kind': 32, 'interaction': 32}
_LIST_LIMITS = {'required_libraries': (32, 160), 'required_fields': (32, 160), 'inputs': (16, 500)}
_REQUIRED_KEYS = set(_TEXT_LIMITS) | set(_LIST_LIMITS)
_ARTIFACT_TEXT = {'path': 1000, 'description': 1000, 'interaction_details': 1000,
                  'opens_with': 500, 'required_state': 32, 'acceptance': 8192,
                  'format_basis': 32, 'required_fields_basis': 32}
_ARTIFACT_KEYS = (_REQUIRED_KEYS - {'query', 'inputs'}) | set(_ARTIFACT_TEXT)
_CASEFOLD_FIELDS = {'format', 'language'}
_QUERY_FIELDS = {'name', 'query'}
_UNATTESTED_FIELDS = {'criteria', 'inputs'}


def _validate_text(field, value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(field + ' must be text under ' + str(limit) + ' characters')


def _validate_list(field, value, limits):
    count, length = limits
    if not isinstance(value, list) or len(value) > count:
        raise ValueError(field + ' must be a bounded list of strings')
    for item in value:
        _validate_text(field, item, length)
        if not item.strip():
            raise ValueError(field + ' entries must be nonempty strings')
    normalized = [_normalize(item, field == 'required_libraries') for item in value]
    if len(set(normalized)) != len(normalized):
        raise ValueError(field + ' must contain distinct normalized strings')


def _validate(value, *, requirement):
    if not isinstance(value, dict):
        raise ValueError('Output requirements and artifacts must be objects')
    allowed = _REQUIRED_KEYS if requirement else _ARTIFACT_KEYS
    if set(value) - allowed:
        raise ValueError('Unknown output requirement or artifact field: ' + ', '.join(map(str, set(value) - allowed)))
    for field, item in value.items():
        if field in _LIST_LIMITS:
            _validate_list(field, item, _LIST_LIMITS[field])
        else:
            _validate_text(field, item, (_TEXT_LIMITS if field in _TEXT_LIMITS else _ARTIFACT_TEXT)[field])
    for field, options in (('kind', KINDS), ('interaction', INTERACTIONS)):
        if field in value and value[field] not in options:
            raise ValueError('Unknown output ' + field)
    if requirement and not any(_specified(item) for item in value.values()):
        raise ValueError('Specify at least one nonempty output requirement')


def _specified(value):
    return bool(value) and (not isinstance(value, str) or value.strip().casefold() not in ('', 'unspecified'))


def _normalize(value, casefold=False):
    value = value.strip()
    return value.casefold() if casefold else value


def _evidence(field, required, actual, source, reason):
    return {'field': field, 'required': deepcopy(required), 'actual': deepcopy(actual),
            'source': source, 'reason': reason}


def _scalar_match(field, required, artifact):
    actual = artifact.get(field)
    source = artifact.get('format_basis', 'unspecified') if field == 'format' else 'declared'
    if not _specified(actual):
        return 'missing', _evidence(field, required, actual, 'unspecified', 'No specified output declaration is available.')
    if source not in ('declared', 'check'):
        source = 'filename' if source == 'filename' else 'unspecified'
        return 'missing', _evidence(field, required, actual, source, 'Filename guesses do not establish a declared or check-backed format.')
    same = _normalize(required, field in _CASEFOLD_FIELDS) == _normalize(actual, field in _CASEFOLD_FIELDS)
    return ('matched' if same else 'conflicts'), _evidence(field, required, actual, source,
        'Exact declaration comparison only; runtime compatibility remains untested.' if same else 'The specified declarations differ; no version or semantic solver was applied.')


def _list_match(field, required, artifact):
    actual = artifact.get(field, [])
    if field == 'required_fields':
        known = artifact.get('required_fields_basis') == 'configured_check'
        source = 'check' if known else 'unspecified'
    else:
        known, source = bool(actual), 'declared' if actual else 'unspecified'
    if not known:
        return 'missing', _evidence(field, required, actual, source, 'No configured shape or declared dependency list establishes this requirement.')
    fold = field == 'required_libraries'
    available = {_normalize(item, fold) for item in actual}
    absent = [item for item in required if _normalize(item, fold) not in available]
    bucket = 'conflicts' if absent else 'matched'
    reason = 'Required entries are absent from the known declaration: ' + ', '.join(absent) if absent else 'Required entries are a subset of the known declaration; installation and behavior are unverified.'
    return bucket, _evidence(field, required, actual, source, reason)


def match_required_output(required, artifact):
    """Match only explicitly comparable metadata; all matches remain untested.

    Name/query text guides retrieval, never semantic equality. Criteria and input
    equivalence require evidence this output metadata does not supply. Versions
    are exact strings, with no range solving or claim that a runtime is installed.
    """
    _validate(required, requirement=True)
    _validate(artifact, requirement=False)
    result = {'status': 'NEEDS_SPECIFICATION', 'matched': [], 'missing': [], 'conflicts': [],
              'verification': 'UNTESTED_DECLARATION',
              'query_text': ' '.join(required.get(field, '').strip() for field in ('name', 'query') if required.get(field))}
    for field, value in required.items():
        if field in _QUERY_FIELDS or not _specified(value):
            continue
        if field in _UNATTESTED_FIELDS:
            bucket, record = 'missing', _evidence(field, value, artifact.get(field),
                'declared' if _specified(artifact.get(field)) else 'unspecified',
                'Output metadata does not attest required input identity or task-criteria equivalence.')
        elif field in _LIST_LIMITS:
            bucket, record = _list_match(field, value, artifact)
        else:
            bucket, record = _scalar_match(field, value, artifact)
        result[bucket].append(record)
    if not any(result[bucket] for bucket in ('matched', 'missing', 'conflicts')):
        result['missing'].append(_evidence('specification', None, None, 'unspecified',
            'Query text alone does not specify an exactly comparable output contract.'))
    if result['conflicts']:
        result['status'] = 'MISMATCH'
    elif not result['missing']:
        result['status'] = 'DECLARED_MATCH'
    return result
