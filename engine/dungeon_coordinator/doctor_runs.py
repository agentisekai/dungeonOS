"""Both doctor producers use the normal worker and the identical final evidence gate."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import uuid

from .station_scripts.doctor_report import REPORT_FIELDS, validate_report
from .stations import get_station
from .worker import checked_path

_MISSION = ('Read in/doctor-context.json as evidence. Write the single declared file out/diagnosis.json. '
            'The file CONTENT must itself be complete valid JSON, with double-quoted keys. '
            'Use this structure: {"status":"UNVERIFIED_DIAGNOSIS","expected":"COPY context.expected",'
            '"observed":"COPY context.observed","facts":[{"id":"COPY fact.id","observed":"COPY fact.observed"}],'
            '"hypotheses":[],"next_question":null,"repair_plan":[{"action":"Proposed repair grounded in facts",'
            '"evidence_ids":["SUPPLIED fact.id"]}],"verification_plan":["Reproduce with unchanged gates"]}. '
            'Replace every placeholder using the input. Copy ALL supplied facts exactly once. '
            'Copy context.next_question exactly, including null. Keep hypotheses empty unless evidence supports one. '
            'Propose repairs; never claim anything was fixed or tested. Coverage limits the available facts. '
            'Return the file through the required outer files object as a JSON-escaped string; do not return a lone brace.')
_OUTPUT = 'out/diagnosis.json'
_INPUT = 'in/doctor-context.json'


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _context(workbench, record, focus):
    snapshot = workbench.snapshot(record)
    answers = [{'id': f'A{i+1:04d}', 'observed': 'Owner statement (unverified): '+a['answer'], 'code': 'OWNER_STATEMENT', 'issue': False}
               for i, a in enumerate(record['answers'])]
    facts = sorted(snapshot['facts'], key=lambda f: not f['issue']) + answers
    if type(focus) is not int or not 0 <= focus < len(facts):
        raise ValueError('Choose a fact in the inspected scope')
    question = workbench._question(record)
    selected = [{k: f[k] for k in ('id', 'observed', 'code', 'issue')} for f in facts[focus:focus+3]]
    context = {'snapshot_id': record['snapshot_id'], 'expected': record['expected'] or 'Owner goal is not specified.',
               'observed': record['symptom'] or f"{sum(f['issue'] for f in snapshot['facts'])} configuration findings across {len(snapshot['rooms'])} rooms; task performance is not inferred.",
               'facts': selected, 'answered_ids': [a['question_id'] for a in record['answers']],
               'next_question': {k: question[k] for k in ('text', 'recommendation', 'depends_on')} if question else None,
               'coverage': {'selected': [f['id'] for f in selected], 'total_facts': len(facts), 'offset': focus}}
    raw = json.dumps(context, ensure_ascii=False, separators=(',', ':'))
    if len(raw.encode()) + len(_MISSION.encode()) > min(16384, workbench.service.config['max_input_bytes'] - 900):
        raise ValueError('This diagnostic slice exceeds the shared model/script input budget; shorten the answer or select a later fact')
    return context, raw


def start_report(workbench, record, producer, focus):
    if producer not in ('script', 'model'):
        raise ValueError('Doctor producer must be script or model')
    for run in record['runs']:
        if run['revision'] == record['revision'] and run['focus'] == focus and run['producer'] == producer and run.get('job_status') in ('QUEUED', 'RUNNING'):
            return
    context, raw = _context(workbench, record, focus)
    checks = [{'path': _OUTPUT, 'kind': 'json_required_keys', 'expected': sorted(REPORT_FIELDS)}]
    room = {'mission': _MISSION, 'inputs': [_INPUT], 'outputs': [_OUTPUT], 'depends_on': [],
            'mode': 'station' if producer == 'script' else 'model', 'checks': checks}
    if producer == 'script':
        room['station_id'] = 'doctor-report'
    with workbench.service.review_lock:
        draft = workbench.service.designer.compose_from_phases('Produce an evidence-grounded unverified diagnosis', rooms=[room], starter_files={_INPUT: raw})
        admitted = workbench.service.designer.admit(draft['draft_id'], draft['review_digest'], execution_purpose='test')
    run = {'run_id': 'report_' + uuid.uuid4().hex[:12], 'revision': record['revision'], 'focus': focus,
           'producer': producer, 'context': context, 'context_sha256': _sha(raw.encode()),
           'evidence_gate_sha256': get_station('doctor-report')['sha256'],
           'draft_id': draft['draft_id'], 'job_id': admitted['job_id'], 'workspace': admitted['workspace'],
           'job_status': 'QUEUED', 'evidence_status': 'AWAITING_REPORT',
           'contract': {'inputs': [_INPUT], 'outputs': [_OUTPUT], 'checks': checks}}
    record['runs'].append(run)


def finish_report(workbench, record, run):
    job = workbench.service.store.get_job(run['job_id'])
    run['job_status'] = job.status
    if job.status != 'CLEARED':
        if job.status not in ('QUEUED', 'RUNNING', 'PAUSE_REQUESTED', 'PAUSED'):
            run['evidence_status'] = 'HELD_BY_WORKER_GATES'
        return
    try:
        if get_station('doctor-report')['sha256'] != run['evidence_gate_sha256']:
            raise ValueError('Diagnostic evidence gate changed; run a new report')
        workspace = Path(run['workspace']).resolve()
        workspace.relative_to((workbench.service.root / 'designer' / 'workspaces').resolve())
        input_raw = checked_path(workspace, _INPUT).read_bytes()
        if _sha(input_raw) != run['context_sha256']:
            raise ValueError('Diagnostic context changed after admission')
        path = checked_path(workspace, _OUTPUT)
        if path.stat().st_size > 65536:
            raise ValueError('Doctor report exceeds the evidence gate size limit')
        raw = path.read_bytes()
        if _sha(raw) != (job.result_summary or {}).get('fingerprints', {}).get('room_01:'+_OUTPUT):
            raise ValueError('Doctor report changed after worker verification')
        report = json.loads(raw)
        validate_report(report, run['context'], run['context']['answered_ids'])
        run.update(evidence_status='EVIDENCE_CONSISTENT_UNVERIFIED_DIAGNOSIS', report=report, report_sha256=_sha(raw))
        run.pop('rejection', None)
    except (ValueError, TypeError, OSError) as exc:
        run.pop('report', None)
        run.update(evidence_status='REJECTED_BY_EVIDENCE_GATE', rejection=str(exc)[:500])
