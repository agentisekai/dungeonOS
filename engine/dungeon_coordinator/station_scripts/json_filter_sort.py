"""Deterministic JSON record filter and sorter station.

Offline stdlib script executed inside NodeDaemon (/room/in, /room/out).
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


def _safe_rel(rel: str) -> Path:
    if not isinstance(rel, str) or not re.fullmatch(r'[A-Za-z0-9._/-]+', rel):
        raise ValueError('Invalid relative input path: ' + repr(rel))
    parts = rel.split('/')
    if any(p in ('', '.', '..') for p in parts):
        raise ValueError('Unsafe relative input path: ' + repr(rel))
    return Path(*parts)


def filter_and_sort(payload: dict) -> dict:
    if not isinstance(payload, dict) or 'records' not in payload:
        raise ValueError('Input must be a JSON object with a records list')
    records = payload['records']
    if not isinstance(records, list) or any(not isinstance(r, dict) for r in records):
        raise ValueError('records must be a list of JSON objects')
    filt = payload.get('filter') or {}
    if not isinstance(filt, dict):
        raise ValueError('filter must be a JSON object')
    filtered = [r for r in records if all(k in r and r[k] == v for k, v in filt.items())]
    sort_by = payload.get('sort_by')
    reverse = bool(payload.get('reverse', False))
    if sort_by is not None:
        if not isinstance(sort_by, str) or not sort_by:
            raise ValueError('sort_by must be a non-empty string')
        if any(sort_by not in r for r in filtered):
            raise ValueError('sort_by field missing from filtered record')
        filtered = sorted(filtered, key=lambda r: r[sort_by], reverse=reverse)
    return {'count': len(filtered), 'records': filtered, 'station_id': 'json-filter-sort'}


def _load_chained_payload(incoming: Path, contract_inputs: list[str]) -> dict:
    query_candidates = [p for p in contract_inputs if p in ('in/query.json', 'in/action-query.json')]
    data_candidates = [p for p in contract_inputs if p not in query_candidates]
    if len(query_candidates) != 1 or len(data_candidates) != 1:
        raise ValueError('Chained json-filter-sort needs one data input and one query input')
    query_path = incoming / _safe_rel(query_candidates[0])
    data_path = incoming / _safe_rel(data_candidates[0])
    query = json.loads(query_path.read_bytes().decode('utf-8'), object_pairs_hook=_unique, parse_constant=_no_nonfinite)
    data = json.loads(data_path.read_bytes().decode('utf-8'), object_pairs_hook=_unique, parse_constant=_no_nonfinite)
    if not isinstance(query, dict) or not isinstance(data, dict):
        raise ValueError('Chained query and data inputs must be JSON objects')
    records_key = query.get('records_key', 'records')
    if not isinstance(records_key, str) or records_key not in data:
        raise ValueError('Missing records_key in chained data input')
    return {
        'records': data[records_key],
        'filter': query.get('filter') or {},
        'sort_by': query.get('sort_by'),
        'reverse': query.get('reverse', False),
    }


def main() -> None:
    incoming = Path('/room/in')
    contract = json.loads((incoming / 'station/contract.json').read_bytes().decode('utf-8'),
                          object_pairs_hook=_unique, parse_constant=_no_nonfinite)
    if contract.get('station_id') != 'json-filter-sort':
        raise ValueError('Station contract mismatch')
    outputs = contract.get('outputs') or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError('json-filter-sort requires exactly one declared output')
    src = incoming / 'in/task.json'
    if not src.is_file():
        src = incoming / 'in/task.txt'
    if src.is_file():
        payload = json.loads(src.read_bytes().decode('utf-8'), object_pairs_hook=_unique, parse_constant=_no_nonfinite)
    else:
        payload = _load_chained_payload(incoming, list(contract.get('inputs') or []))
    result = filter_and_sort(payload)
    out = Path('/room/out') / outputs[0]
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open('x', encoding='utf-8') as handle:
        json.dump(result, handle, sort_keys=True)


if __name__ == '__main__':
    main()
