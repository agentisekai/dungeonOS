"""Reusable diagnostic procedures and script tools, with explicit artifact contracts."""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from .stations import list_stations, station_bytes
from .doctor_runs import _MISSION as DOCTOR_MISSION
from .station_scripts.doctor_report import REPORT_FIELDS
from .handoffs import validate_output_contracts


_DOCTOR_SCOPES = {
    'Room Doctor': 'one room: its action, supplied inputs, executor capability, output contract and evidence gate',
    'Level Doctor': 'a selected group of rooms: exact artifact handoffs, prerequisites, branches, retries and exit conditions',
    'Dungeon Doctor': 'the whole goal workflow: goal coverage, level boundaries, entry inputs, final deliverable and acceptance',
}



def support_blueprints():
    records = []
    for name, scope in _DOCTOR_SCOPES.items():
        instructions = f'Diagnose {scope}. ' + DOCTOR_MISSION
        record = _tool(name, instructions, ['in/doctor-context.json'], ['out/diagnosis.json'],
            [{'path': 'out/diagnosis.json', 'kind': 'json_required_keys', 'expected': sorted(REPORT_FIELDS)}])
        record.update(builtin_tool='doctor', doctor_scope=name.split()[0].lower())
        records.append(record)
    tester = _tool('Room Tester',
        'Review the supplied exact room contract, real input manifest and worker receipts. Identify what action '
        'actually ran and what artifacts were produced. Separate configured checks from observed gate results and '
        'task usefulness. Identify missing producers, consumers, adapters and gates; propose test-together or merge '
        'candidates grounded in exact handoffs. Do not invent test results or weaken gates. A merge remains an untested '
        'proposal until a versioned arrangement passes the same independent checks. Return observations, coverage_limits, '
        'missing_pieces, proposed_arrangements and gate_plan. This analysis procedure does not itself execute a room.',
        ['in/room-contract.json', 'in/test-receipts.json'], ['out/room-test-review.json'],
        [{'path': 'out/room-test-review.json', 'kind': 'json_required_keys',
          'expected': ['observations', 'coverage_limits', 'missing_pieces', 'proposed_arrangements', 'gate_plan']}])
    tester.update(builtin_tool='room_tester')
    records.append(tester)
    records.append(_tool('Script Finder',
        'Read the requested room contract and supplied script catalogue. Rank existing script versions by exact '
        'input/output compatibility and operation, then list mismatches and required adapters. Prefer reuse. '
        'Do not call keyword similarity proof of equivalence. Return JSON with candidates, gaps and verification_plan.',
        ['in/room-contract.json', 'in/script-catalogue.json'], ['out/script-matches.json'],
        [{'path': 'out/script-matches.json', 'kind': 'json_required_keys', 'expected': ['candidates', 'gaps', 'verification_plan']}]))
    records.append(_tool('Script Builder',
        'Implement the supplied room behavior as a deterministic Python script candidate. Preserve exactly its '
        'input and output contract and existing gates. Use the supplied runtime ABI and standard library only; '
        'reject unsupported operations explicitly. Produce candidate.py, test_candidate.py with positive, negative '
        'and boundary cases from the independent specification, and a verification plan describing the unchanged gates. '
        'Do not run the script, install packages or claim it passed. Do not read answer keys or use model outputs as the oracle.',
        ['in/room-contract.json', 'in/script-runtime.json', 'in/test-cases.json'],
        ['out/candidate.py', 'out/test_candidate.py', 'out/verification-plan.md'],
        [{'path': p, 'kind': 'non_empty', 'expected': 1} for p in ['out/candidate.py', 'out/test_candidate.py', 'out/verification-plan.md']]))
    records.append(_tool('Model-to-Script Optimizer',
        'Inspect all supplied model-driven rooms. Find computations, validation, extraction, lookup and formatting '
        'that can be replaced by existing scripts, new scripts, or a smaller model/script split. Maximize deterministic '
        'coverage while preserving the goal. For each candidate name the exact room and implementation versions, '
        'reusable script version, unchanged input/output contracts and gate version, missing specifications, and '
        'positive/negative/boundary comparison cases. Separate proposals from experimentally verified replacements. '
        'No candidate is promoted without receipts showing both implementations faced identical inputs and gates. '
        'Return JSON with candidates, unresolved_behavior, comparison_plan and promotion_holds.',
        ['in/dungeon-snapshot.json', 'in/script-catalogue.json', 'in/comparison-evidence.json'],
        ['out/script-optimization.json'], [{'path': 'out/script-optimization.json', 'kind': 'json_required_keys',
            'expected': ['candidates', 'unresolved_behavior', 'comparison_plan', 'promotion_holds']}]))
    records.append(_tool('Request Processor & Orchestrator',
        'Read the user request, attachment manifest, exact available module versions and current routing state. '
        'Resolve the requested finished product and its acceptance evidence first. Propose an execution plan using '
        'only supplied module IDs. Identify room-to-level, level-to-dungeon and dungeon-to-dungeon boundaries. '
        'Declare the typed input/output handoff and exit gates at each boundary, fan-out vs conditional choice, '
        'bounded retries, missing-evidence holds and final delivery to the user. Prefer proven script implementations '
        'that meet the unchanged contracts and gates. Ask only unresolved human decisions. '
        'Do not launch work or invent adapters. Write JSON with status="PROPOSAL", goal, module_choices, '
        'entry_inputs, boundaries, final_deliverables, acceptance_checks and unresolved.',
        ['in/request.json', 'in/module-catalogue.json', 'in/routing-state.json'],
        ['out/orchestration-plan.json'], [{'path': 'out/orchestration-plan.json', 'kind': 'json_required_keys',
            'expected': ['status', 'goal', 'module_choices', 'entry_inputs', 'boundaries', 'final_deliverables', 'acceptance_checks', 'unresolved']}]))
    return records


def _tool(name, instructions, inputs, outputs, checks):
    room = {'room_id': 'room_01', 'label': name, 'purpose': instructions.split('. ')[0],
            'instructions': instructions, 'mission': instructions, 'mode': 'model',
            'inputs': inputs, 'outputs': outputs, 'checks': checks, 'depends_on': [],
            'exit_gate': 'Output structure is checked; proposed diagnoses or implementations still require independent behavioral verification.'}
    return _record(name, [room], 'support_tool', json.dumps(room, sort_keys=True))


def _record(name, rooms, kind, source):
    digest = hashlib.sha256(source.encode()).hexdigest()
    return {'name': name, 'description': rooms[0]['purpose'], 'module_type': kind,
        'rooms': rooms, 'source': str(Path(__file__).resolve()), 'source_markdown': source,
        'source_key': hashlib.sha256(('dungeon-os-tool:' + name).encode()).hexdigest(),
        'source_sha256': digest, 'source_version': digest, 'library_id': '',
        'source_author': 'Agent Isekai — original Dungeon OS support procedures',
        'method_references': ['Grill Me: facts before questions; dependency-aware design tree (Rafael Zendron, Matt Pocock, Hermes)',
                              'Interview Me: coverage and decision records (Saurabh Kumar; https://github.com/Sorbh/interview-me)'],
        'qualification': 'TOOL_BLUEPRINT_UNTESTED', 'workflow_eligible': False,
        'test_evidence': [], 'installed': False, 'tools_granted': []}


def script_blueprints():
    records = []
    for script in list_stations():
        output = script['default_output']
        checks = [{'path': output, 'kind': 'json_subset', 'expected': {'passed': True}}] if script['station_id'] in {'scope-guard', 'security-shield'} else []
        if script['station_id'] == 'doctor-report':
            checks = [{'path': output, 'kind': 'json_required_keys', 'expected': sorted(REPORT_FIELDS)}]
        room = {'room_id': 'room_01', 'label': script['label'], 'purpose': script['description'],
            'mission': script['description'], 'mode': 'station', 'station_id': script['station_id'],
            'inputs': script['required_inputs'], 'outputs': [output], 'checks': checks, 'depends_on': [],
            'implementation_sha256': script['sha256'],
            'exit_gate': 'The task acceptance checks apply identically to script and model implementations.'}
        room.update(_script_contracts(script))
        record = _record('Script · ' + script['station_id'], [room], 'script', station_bytes(script['station_id']).decode())
        record.update(source=str(Path(__file__).parent / 'station_scripts'), qualification='SCRIPT_REQUIRES_TASK_CHECKS',
                      source_author='Unspecified (original registered station source retained)')
        records.append(record)
    return records


_JSON_RESULT_GUIDANCE = {
    'doctor-report': 'Diagnostic object with fields: ' + ', '.join(sorted(REPORT_FIELDS)) + '. Status is UNVERIFIED_DIAGNOSIS, not a repair certificate.',
    'scope-guard': 'Audit object with passed, allowed_files, modified_files, unexpected_files, added_lines, removed_lines, line_delta, max_line_delta, within_budget and reasons. It reports only the configured diff scope check.',
    'security-shield': 'Static diff audit object with passed, finding_count, critical_count, high_count and findings. It does not establish general security.',
    'json-filter-sort': 'JSON object: count is the number of retained records (integer); records is the filtered, optionally sorted array of original objects; station_id is json-filter-sort. No independent task-correctness result is implied.',
}

from importlib.util import find_spec as _find_spec

if _find_spec(__package__ + '.private_stations') is not None:
    from .private_stations import PRIVATE_JSON_GUIDANCE
    _JSON_RESULT_GUIDANCE.update(PRIVATE_JSON_GUIDANCE)
_FILTER_EXAMPLE = {'records': [{'name': 'Birch', 'active': True, 'score': 2},
                               {'name': 'Alder', 'active': True, 'score': 1},
                               {'name': 'Cedar', 'active': False, 'score': 3}],
                   'filter': {'active': True}, 'sort_by': 'score', 'reverse': False}


def _script_contracts(script):
    """Describe reviewed native source, without supplying task acceptance or evidence."""
    station_id, output = script['station_id'], script['default_output']
    inputs = {path: {'name': path.rsplit('/', 1)[-1], 'kind': 'unspecified', 'format': '',
                     'interaction': 'unspecified', 'required_state': 'unspecified',
                     'description': 'Input content and structure are not documented here; inspect the pinned station source before supplying this artifact.'}
              for path in script['required_inputs']}
    result = {'name': script['label'] + ' result', 'kind': 'unspecified', 'format': '',
              'interaction': 'unspecified', 'required_state': 'unspecified',
              'description': 'Result semantics are not documented here; task acceptance remains unspecified.'}
    if station_id in _JSON_RESULT_GUIDANCE:
        result.update(kind='structured_data', format='JSON', interaction='static',
                      description=script['description'], constraints=_JSON_RESULT_GUIDANCE[station_id])
    if station_id == 'artifact-copy':
        guidance = 'Opaque bytes, at most one MiB per artifact. Explicit input/output pairs are copied in order without conversion; content format and task acceptance remain unspecified.'
        for contract in [*inputs.values(), result]:
            contract.update(kind='other', format='bytes', interaction='static', description=guidance)
    if station_id == 'json-filter-sort' and list(script['required_inputs']) == ['in/task.json']:
        inputs['in/task.json'].update(name='Records and filter/sort request', kind='structured_data',
            format='JSON', interaction='static',
            description='JSON object with records (array of objects). Optional filter maps field names to exact equality values; optional sort_by names a field present in every retained record with mutually sortable values. Optional reverse controls descending order.',
            constraints='Duplicate JSON keys and nonfinite numbers are rejected. Filtering uses Python equality, not a query language. Missing filter means no filtering; missing sort_by preserves record order. reverse uses Python truthiness; a JSON boolean is recommended. The illustrative example is guidance only, never automatically staged or used as an acceptance oracle.',
            example=deepcopy(_FILTER_EXAMPLE))
    validate_output_contracts(inputs, script['required_inputs'])
    validate_output_contracts({output: result}, [output])
    return {'input_contracts': inputs, 'output_contracts': {output: result}}
