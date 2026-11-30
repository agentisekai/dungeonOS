"""Deterministic inventory station for the synthetic permitting checklist grammar.

Offline stdlib script executed inside NodeDaemon (/room/in, /room/out).
Does not parse real government regulations or certify legal compliance.
"""
from __future__ import annotations

import json
from pathlib import Path
import re


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError('Duplicate JSON key: ' + str(k))
        result[k] = v
    return result


def _no_nonfinite(token):
    raise ValueError('Nonfinite JSON value: ' + str(token))


def compute_review(source: bytes, facts_bytes: bytes, request: dict) -> dict:
    if not isinstance(source, bytes) or not isinstance(facts_bytes, bytes) or max(len(source), len(facts_bytes)) > 65536:
        raise ValueError('Bounded original source and facts bytes required')
    lines = source.decode('utf-8').splitlines()
    if len(lines) < 5 or lines[0] != 'SYNTHETIC CHECKLIST: NOT A GOVERNMENT REQUIREMENT':
        raise ValueError('Only the synthetic checklist grammar is supported')
    context = {}
    prefixes = {'jurisdiction': 'Jurisdiction: ', 'checklist_id': 'Checklist: ', 'revision': 'Revision: '}
    for line, key in zip(lines[1:4], ('jurisdiction', 'checklist_id', 'revision')):
        prefix = prefixes[key]
        if not line.startswith(prefix):
            raise ValueError('Missing or misplaced checklist context')
        context[key] = line[len(prefix):]
        if not re.fullmatch(r'[A-Z0-9-]+', context[key]):
            raise ValueError('Invalid checklist context')
    facts = json.loads(facts_bytes.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_no_nonfinite)
    if not isinstance(facts, dict) or set(facts) != {'project_id', 'jurisdiction', 'uploaded_artifacts'}:
        raise ValueError('Unknown or missing project fact fields')
    if not isinstance(request, dict) or set(request) != {'project_id', 'jurisdiction', 'checklist_id', 'revision'}:
        raise ValueError('Explicit requested project and checklist scope required')
    if any(not isinstance(v, str) or not v for v in request.values()):
        raise ValueError('Invalid requested context')
    if any(context[k] != request[k] for k in context) or any(facts[k] != request[k] for k in ('project_id', 'jurisdiction')):
        raise ValueError('Project/jurisdiction/checklist/revision mismatch')
    uploaded = facts['uploaded_artifacts']
    if not isinstance(uploaded, list) or any(not isinstance(v, str) or not re.fullmatch(r'[A-Z0-9-]+', v) for v in uploaded):
        raise ValueError('Artifact inventory must be a list of identities')
    if len(set(uploaded)) != len(uploaded):
        raise ValueError('Duplicate inventory identity')
    rules = []
    for line in lines[4:]:
        match = re.fullmatch(r'(TEST-REQ-[0-9]{2}): Require artifact ([A-Z0-9-]+)\.', line)
        if not match:
            raise ValueError('Unsupported checklist rule; no inference or silent skipping')
        rules.append(match.groups())
    if len({r[0] for r in rules}) != len(rules) or len({r[1] for r in rules}) != len(rules):
        raise ValueError('Duplicate or conflicting checklist rule identity')
    missing = [(clause, artifact) for clause, artifact in rules if artifact not in uploaded]
    return {
        **request,
        'missing_artifacts': sorted(artifact for _, artifact in missing),
        'source_clauses': sorted(clause for clause, _ in missing),
        'decision': 'request-missing-evidence' if missing else 'presence-complete-review-required',
        'station_id': 'permit-inventory',
    }


def main() -> None:
    incoming = Path('/room/in')
    contract = json.loads((incoming / 'station/contract.json').read_bytes().decode('utf-8'),
                          object_pairs_hook=_unique, parse_constant=_no_nonfinite)
    if contract.get('station_id') != 'permit-inventory':
        raise ValueError('Station contract mismatch')
    outputs = contract.get('outputs') or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError('permit-inventory requires exactly one declared output')
    req_bytes = (incoming / 'in/requested-scope.json').read_bytes()
    request = json.loads(req_bytes.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_no_nonfinite)
    result = compute_review(
        (incoming / 'in/checklist.txt').read_bytes(),
        (incoming / 'in/facts.json').read_bytes(),
        request,
    )
    out = Path('/room/out') / outputs[0]
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open('x', encoding='utf-8') as handle:
        json.dump(result, handle, sort_keys=True)


if __name__ == '__main__':
    main()
