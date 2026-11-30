"""Model semantics become a deterministic staged draft, never execution authority."""
from copy import deepcopy
from pathlib import PurePosixPath
import re

from .module_parts import workflow_role
from .room_categories import PURPOSE_CATEGORIES
from .room_readiness import effective_inputs
from .source_references import evidence_catalog, resolve_evidence
from .source_interpreter import (_object, _string, _array, _exact, _text, _path, _paths,
                                 interpretation_schema, validate_interpretation)

_FIELDS = {'source_sha256', 'name', 'description', 'purpose', 'classification', 'execution_kind',
           'inputs', 'outputs', 'preparations', 'final_action', 'unknowns'}
_ACTION = {'name', 'description', 'action', 'evidence_ids'}
_DESCRIPTOR = {'name', 'kind', 'format', 'interaction', 'required_state', 'description'}
_EXTENSIONS = {'text': '.txt', 'plain': '.txt', 'plain text': '.txt', 'txt': '.txt',
               'markdown': '.md', 'md': '.md', 'json': '.json', 'csv': '.csv', 'svg': '.svg',
               'html': '.html', 'xml': '.xml', 'pdf': '.pdf', 'png': '.png', 'jpeg': '.jpg',
               'jpg': '.jpg', 'docx': '.docx', 'xlsx': '.xlsx', 'python': '.py', 'javascript': '.js'}
_BINARY = {'.pdf', '.png', '.jpg', '.docx', '.xlsx', '.zip'}


def classifications():
    result = {}
    for category in PURPOSE_CATEGORIES:
        role = workflow_role({'purpose_category': category})
        for kind in (('work', 'gate') if role in ('verify', 'guard', 'review') else ('work',)):
            result[category + ' / ' + kind] = {'purpose_category': category, 'workflow_role': role, 'node_kind': kind}
    return result


def current_abi(source):
    room = source['original_room']
    inputs = effective_inputs(room)
    if not room.get('inputs'):
        for dependency in room.get('depends_on', []):
            path = dependency.partition('.')[2]
            if path and path not in inputs:
                inputs.append(path)
    outputs = list(room.get('outputs') or [])
    for paths, maximum, output in ((inputs, 16, False), (outputs, 4, True)):
        _paths(paths, maximum=maximum, output=output, typed=False)
    return {'inputs': inputs, 'outputs': outputs}


def generation_schema(source):
    """No model-controlled IDs, predecessor references or artifact relationships."""
    advanced = interpretation_schema(source['source_sha256'], start_line=source['start_line'], end_line=source['end_line'])
    properties = advanced['properties']
    artifact = properties['required_inputs']['items']['properties']
    descriptor = _object({k: v for k, v in artifact.items() if k != 'path'})
    action = {k: deepcopy(properties['steps']['items']['properties'][k]) for k in ('name', 'description', 'action')}
    choices = list(evidence_catalog(source))
    if not choices:
        raise ValueError('Selected source has no nonblank evidence lines')
    action['evidence_ids'] = _array(_string(16, choices=choices), 4, 1)
    action['action']['minLength'] = 20
    abi = current_abi(source)
    return _object({**{k: properties[k] for k in ('source_sha256', 'name', 'description', 'purpose', 'execution_kind')},
        'classification': _string(100, choices=list(classifications())),
        'inputs': _object({path: descriptor for path in abi['inputs']}),
        'outputs': _object({path: descriptor for path in abi['outputs']}),
        'preparations': _array(_object({**action, 'handoff': descriptor}), 2),
        'final_action': _object(action), 'unknowns': _array(_string(500), 6)})


def _descriptors(value, paths):
    _exact(value, set(paths), 'Pinned artifact descriptors')
    rows = []
    for path in paths:
        _exact(value[path], _DESCRIPTOR, 'Artifact descriptor')
        rows.append({'path': path, **deepcopy(value[path])})
    return rows


def _action(value, *, preparation=False):
    _exact(value, _ACTION | ({'handoff'} if preparation else set()), 'Semantic action')
    for key, limit in (('name', 120), ('description', 500), ('action', 1400)):
        _text(value[key], limit)
    if len(value['action']) < 20 or re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', value['action'].strip().rstrip('.')):
        raise ValueError('Describe observable work; a bare verb or tool name is not an action')
    if preparation:
        _exact(value['handoff'], _DESCRIPTOR, 'Preparation handoff')


def _slot(index, descriptor, reserved):
    _paths([{'path': 'out/placeholder.artifact', **descriptor}], maximum=1, output=True)
    extension = _EXTENSIONS.get(descriptor['format'].strip().casefold(), '.artifact')
    stem = 'out/_source_parts/part_' + str(index).zfill(2)
    candidates = [stem + (('_' + str(i)) if i else '') + extension for i in range(len(reserved) + 1)]
    path = next(candidate for candidate in candidates if candidate.casefold() not in reserved)
    _path(path, output=True)
    reserved.add(path.casefold())
    return {'path': path, **deepcopy(descriptor)}


def _format_gaps(artifacts, execution_kind):
    gaps = []
    for row in artifacts:
        desired = _EXTENSIONS.get(row['format'].strip().casefold())
        actual = PurePosixPath(row['path']).suffix.casefold()
        if desired is None:
            gaps.append('Unresolved format for ' + row['path'] + ': ' + row['format'] + '; its artifact slot is not a conversion.')
        elif actual != desired:
            gaps.append('Requested ' + row['format'] + ' conflicts with pinned path ' + row['path'] + '; map the output and original gates explicitly.')
        if row['required_state'] == 'unspecified':
            gaps.append('Required completion state for ' + row['path'] + ' remains unspecified; review its original acceptance boundary.')
        if execution_kind == 'model' and desired in _BINARY:
            gaps.append('Binary output ' + row['path'] + ' needs an explicit reviewed adapter; the model adapter emits text only.')
    return gaps


def normalize_generation(value, source):
    """Normalize the explicitly proposed ordered preparations, preserving their meaning."""
    _exact(value, _FIELDS, 'Semantic interpretation')
    if not isinstance(value['classification'], str) or value['classification'] not in classifications():
        raise ValueError('Choose a canonical purpose and work/gate classification')
    abi = current_abi(source)
    inputs = _descriptors(value['inputs'], abi['inputs'])
    outputs = _descriptors(value['outputs'], abi['outputs'])
    _paths(inputs, maximum=16)
    _paths(outputs, maximum=4, output=True)
    preparations = value['preparations']
    if not isinstance(preparations, list) or len(preparations) > 2:
        raise ValueError('Propose zero–two meaningful ordered preparations and one final action')
    _action(value['final_action'])
    reserved = {path.casefold() for path in abi['inputs'] + abi['outputs']}
    steps, intermediates, evidence = [], [], []
    for index, preparation in enumerate(preparations, 1):
        _action(preparation, preparation=True)
        handoff = _slot(index, preparation['handoff'], reserved)
        step, references = _stage(preparation, index, abi['inputs'], intermediates, [handoff], source)
        steps.append(step)
        evidence.append({'step_id': step['id'], 'references': references})
        intermediates.append(handoff)
    final, references = _stage(value['final_action'], len(steps) + 1, abi['inputs'], intermediates, outputs, source)
    steps.append(final)
    evidence.append({'step_id': final['id'], 'references': references})
    unknowns = value['unknowns']
    if not isinstance(unknowns, list) or len(unknowns) > 6:
        raise ValueError('List up to six model interpretation unknowns')
    gaps = _format_gaps(outputs + intermediates, value['execution_kind'])
    result = {k: deepcopy(value[k]) for k in ('source_sha256', 'name', 'description', 'purpose', 'execution_kind')}
    result.update(classifications()[value['classification']], required_inputs=inputs, produced_outputs=outputs,
                  steps=steps, unknowns=list(unknowns) + (['Review the generated artifact contract gaps before structural application.'] if gaps else []))
    normalized = validate_interpretation(result, source)
    return normalized, {'schema': 'source-semantic-stages-v2', 'current_abi': abi,
                        'intermediate_slots': [row['path'] for row in intermediates], 'contract_gaps': gaps,
                        'graph_contract': 'model-proposed ordered preparations followed by final action',
                        'semantic_types_status': 'MODEL_INFERRED_UNVERIFIED',
                        'evidence_origin': 'DERIVED_SOURCE_REFERENCE', 'semantic_grounding': 'UNVERIFIED',
                        'source_evidence': evidence}


def _stage(action, index, external, intermediates, outputs, source):
    previous = intermediates[-1]['path'] if intermediates else None
    anchors, references = resolve_evidence(action['evidence_ids'], source)
    return {**{k: deepcopy(action[k]) for k in ('name', 'description', 'action')}, 'anchors': anchors, 'id': 'S' + str(index),
            'inputs': list(external) + ([previous] if previous else []), 'outputs': outputs,
            'requires': ['S' + str(index - 1)] if previous else []}, references
