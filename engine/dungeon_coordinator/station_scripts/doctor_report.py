"""Bounded diagnostic report producer and evidence consistency gate; never a repair certificate."""
from __future__ import annotations

import json
from pathlib import Path

REPORT_FIELDS = {'status', 'expected', 'observed', 'facts', 'hypotheses', 'next_question', 'repair_plan', 'verification_plan'}


def script_report(context):
    facts = context['facts']
    return {'status': 'UNVERIFIED_DIAGNOSIS', 'expected': context['expected'],
            'observed': context['observed'],
            'facts': [{'id': f['id'], 'observed': f['observed']} for f in facts], 'hypotheses': [],
            'next_question': context['next_question'],
            'repair_plan': [{'action': _repair_action(f['code']), 'evidence_ids': [f['id']]} for f in facts if f['issue']],
            'verification_plan': ['Reproduce the original task on a fork.', 'Run the unchanged independent gates, including negative cases.',
                                  'Compare the new result with the original evidence before calling the repair verified.']}


def _repair_action(code):
    return {
        'MISSION_MISSING': 'Define work instructions separately from acceptance, then create an untested repair fork.',
        'EXECUTION_UNBOUND': 'Bind a compatible execution adapter; changing the prompt alone cannot provide missing tools.',
        'CHECKS_INVALID': 'Repair the incomplete or invalid acceptance-check binding without substituting the room output as its oracle.',
        'RECORDED_FAILURE': 'Reproduce the recorded failure using the original task and unchanged gates before proposing a cause.',
        'CHECKS_MISSING': 'Define task-derived independent checks before running either a script or model implementation.',
        'DELIVERABLE_UNSPECIFIED': 'Describe the content and completion state of each declared output.',
        'HANDOFF_UNDECLARED': 'Select an output the producer actually declares, without silently renaming or discarding artifacts.',
        'INPUT_UNBOUND': 'Connect the actual producer artifact to this declared input.',
        'INPUT_NOT_STAGED': 'Supply the named input artifact; do not substitute canned sample data.',
        'EXIT_UNSPECIFIED': 'Declare the scope’s final product and its independent exit checks.',
    }[code]


def validate_report(report, context, answered_ids=()):
    if not isinstance(report, dict) or set(report) != REPORT_FIELDS or report.get('status') != 'UNVERIFIED_DIAGNOSIS':
        raise ValueError('Doctor output must be an unverified diagnosis with the declared fields')
    if len(json.dumps(report).encode()) > 65536:
        raise ValueError('Doctor report exceeds the evidence gate size limit')
    _text(report['expected'])
    _text(report['observed'])
    known = {f['id']: f['observed'] for f in context['facts']}
    if not isinstance(report['facts'], list) or not report['facts']:
        raise ValueError('Doctor report must cite observed facts')
    for fact in report['facts']:
        if not isinstance(fact, dict) or set(fact) != {'id', 'observed'} or not isinstance(fact.get('id'), str) or fact['id'] not in known or fact['observed'] != known[fact['id']]:
            raise ValueError('Doctor report invented or altered source evidence')
    if len(report['facts']) != len(known) or {f['id'] for f in report['facts']} != set(known):
        raise ValueError('Doctor must account for every supplied fact exactly once')
    if report['expected'] != context['expected'] or report['observed'] != context['observed']:
        raise ValueError('Doctor altered the declared expectation or observed context')
    if report['next_question'] != context['next_question']:
        raise ValueError('Doctor changed the dependency-ready question')
    _claims(report['hypotheses'], 'statement', known)
    _claims(report['repair_plan'], 'action', known)
    if not isinstance(report['verification_plan'], list) or not report['verification_plan']:
        raise ValueError('Doctor report needs a verification plan')
    for item in report['verification_plan']:
        _text(item)
    _question(report['next_question'], answered_ids)
    return report


def _text(value):
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > 4096:
        raise ValueError('Diagnostic text must contain 1–4096 bytes')


def _claims(claims, field, known):
    if not isinstance(claims, list) or len(claims) > 32:
        raise ValueError('Diagnostic claims must be a bounded list')
    for claim in claims:
        if not isinstance(claim, dict) or set(claim) != {field, 'evidence_ids'}:
            raise ValueError('Every diagnostic claim needs evidence references')
        _text(claim[field])
        refs = claim['evidence_ids']
        if not isinstance(refs, list) or not refs or any(not isinstance(ref, str) or ref not in known for ref in refs):
            raise ValueError('Diagnostic claim cites unknown evidence')


def _question(question, answered_ids):
    if question is None:
        return
    if not isinstance(question, dict) or set(question) != {'text', 'recommendation', 'depends_on'}:
        raise ValueError('Invalid follow-up question')
    _text(question['text'])
    _text(question['recommendation'])
    if not isinstance(question['depends_on'], list) or any(not isinstance(q, str) or q not in answered_ids for q in question['depends_on']):
        raise ValueError('Question depends on an unresolved decision')


def main():
    incoming = Path('/room/in')
    contract = json.loads((incoming / 'station/contract.json').read_text())
    if contract.get('station_id') != 'doctor-report' or contract.get('inputs') != ['in/doctor-context.json']:
        raise ValueError('Doctor script requires its exact input contract')
    outputs = contract.get('outputs')
    if outputs != ['out/diagnosis.json']:
        raise ValueError('Doctor script requires its exact output contract')
    context = json.loads((incoming / 'in/doctor-context.json').read_text())
    report = script_report(context)
    validate_report(report, context, context['answered_ids'])
    output = Path('/room/out') / outputs[0]
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x') as stream:
        json.dump(report, stream, sort_keys=True)


if __name__ == '__main__':
    main()
