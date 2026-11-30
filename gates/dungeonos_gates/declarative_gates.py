# SPDX-License-Identifier: MIT OR Apache-2.0
# Copyright (c) 2026 agentIsekai
"""Trusted declarative artifact checks; expected values are operator data, never code."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from graphlib import CycleError, TopologicalSorter
import hashlib
import json
from pathlib import Path
import re
import sys

_GATE_KINDS = frozenset({
    'text_equals',
    'numeric_equals',
    'json_equals',
    'contains_all',
    'not_contains',
    'regex_match',
    'json_required_keys',
    'json_forbidden_keys',
    'json_subset',
    'non_empty',
    'bytes_equal_input',
    # 'archify_html_matches_spec',  # NOT IN THIS RELEASE: needs DungeonOS engine files; refused as an unknown kind
    'json_array_item_keys',
    'json_ref_integrity',
    'json_type_map',
    'json_values_in_input',
    'json_counted_array_matches_input',
    'json_distinct_origins',
    'json_scope_parity',
    'json_recompute_check',
    'json_effective_date_check',
    'json_authority_weight',
    'json_reconcile_records',
    'json_approval_binding',
    'json_custody_reconcile',
    'json_version_lineage',
    'json_certainty_and_access',
    'json_one_of',
    'json_line_ids_in_input',
    'text_has_lines_of_input',
    'csv_table',
    'csv_cells_in_input',
    'json_pieces_match_store',
})


_JSON_TYPES = {
    'string': (str,), 'integer': (int,), 'number': (int, float),
    'boolean': (bool,), 'array': (list,), 'object': (dict,),
}


# --- One strict JSON reader for every lock -------------------------------------------------------------------
# Owner's bar (2026-11-28): "quotes that are accurate numbers that are right and failures known". Python's own
# reader keeps the last of two equal keys, reads NaN and Infinity, and crashes on very deep nesting; each lock
# then behaved differently. Every lock that reads an output or an input as JSON goes through this one reader.

_MAX_JSON_DEPTH = 64
_JSON_STRING = re.compile(r'"(?:[^"\\]|\\.)*"', re.S)
_UTF8_BOM = b'\xef\xbb\xbf'
_DEPTH_ERROR = f'JSON is nested deeper than {_MAX_JSON_DEPTH} levels'
_NON_FINITE_ERROR = 'JSON has a non-finite number (NaN, Infinity or out of range)'


def _json_no_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('JSON has a duplicate key: ' + json.dumps(key))
        obj[key] = value
    return obj


def _json_no_constant(_name):
    raise ValueError(_NON_FINITE_ERROR)


def _json_finite_float(text):
    value = float(text)
    if value != value or value in (float('inf'), float('-inf')):
        raise ValueError(_NON_FINITE_ERROR)
    return value


def _json_depth(text):
    if text.count('[') + text.count('{') <= _MAX_JSON_DEPTH:
        return 0
    depth = deepest = 0
    for mark in re.findall(r'[\[\]{}]', _JSON_STRING.sub('', text)):
        if mark in '[{':
            depth += 1
            deepest = max(deepest, depth)
        else:
            depth -= 1
    return deepest


def strict_json_loads(data, *, allow_bom=True):
    """Parse JSON text or UTF-8 bytes. Refuses duplicate keys, NaN/Infinity and nesting deeper than 64."""
    if isinstance(data, (bytes, bytearray)):
        try:
            data = bytes(data).decode('utf-8')
        except UnicodeDecodeError:
            raise ValueError('JSON file is not valid UTF-8') from None
    if data.startswith('﻿'):
        if not allow_bom:
            raise ValueError('JSON starts with a byte-order mark')
        data = data[1:]
    if _json_depth(data) > _MAX_JSON_DEPTH:
        raise ValueError(_DEPTH_ERROR)
    try:
        return json.loads(data, object_pairs_hook=_json_no_duplicate_keys, parse_constant=_json_no_constant,
                          parse_float=_json_finite_float)
    except RecursionError:
        raise ValueError(_DEPTH_ERROR) from None


# --- Tidy before the lock -----------------------------------------------------------------------------------
# Owner (2026-11-28): "i don't want to fail work a simple script can fix". A byte-order mark and one outer
# Markdown code fence are never the premise of a JSON lock, so the lock reads past them. The engine promotes the
# room's ORIGINAL file, so a script room or the engine should also write tidy_json_bytes(raw) back before a later
# room reads it. Byte-exact locks (bytes_equal_input, text_equals, json_pieces_match_store) are never tidied.

_OUTER_FENCE = re.compile(rb'\A\s*```(?:[Jj][Ss][Oo][Nn])?[ \t]*\r?\n(.*?)\r?\n?[ \t]*```\s*\Z', re.S)


def tidy_json_bytes(raw: bytes) -> bytes:
    """Strip a UTF-8 byte-order mark and ONE outer code fence when the whole file is that fence. Nothing else."""
    if raw.startswith(_UTF8_BOM):
        raw = raw[len(_UTF8_BOM):]
    fenced = _OUTER_FENCE.match(raw)
    if fenced and b'```' not in fenced.group(1):
        return fenced.group(1)
    return raw


def tidy_one_of(value, allowed):
    """The allowed answer this value stands for, or None. Exact first; else surrounding spaces and letter case
    are ignored, but only when that points at exactly one allowed answer."""
    if not isinstance(value, str):
        return None
    if value in allowed:
        return value
    folded = value.strip().casefold()
    matches = {answer for answer in allowed if answer.strip().casefold() == folded}
    return matches.pop() if len(matches) == 1 else None


def _artifact_path(value):
    if (not isinstance(value, str) or len(value) > 500 or not re.fullmatch(r'(?:in|out)/[A-Za-z0-9._/-]+', value)
            or any(p in ('', '.', '..') or len(p) > 255 for p in value.split('/'))):
        raise ValueError('Input-relative checks require a safe local in/ or out/ artifact path')
    return value


def _overlap(left, right):
    left, right = left.casefold(), right.casefold()
    return left == right or left.startswith(right + '/') or right.startswith(left + '/')


def _validate_str_list(value, *, max_items: int) -> None:
    if not isinstance(value, list) or not 1 <= len(value) <= max_items:
        raise ValueError(f'Expected a list of 1–{max_items} non-empty strings')
    if any(not isinstance(item, str) or not item for item in value):
        raise ValueError('Every list entry must be a non-empty string')


def _input_reference(value):
    if not isinstance(value, dict) or set(value) != {'input'}:
        raise ValueError('Input check expected value must be exactly {input}')
    return _artifact_path(value['input'])


def _validate_expected(kind: str, value) -> None:
    if kind in ('bytes_equal_input', 'archify_html_matches_spec'):
        _input_reference(value)
        return
    if kind in ('text_equals', 'numeric_equals'):
        if not isinstance(value, str):
            raise ValueError('Text and numeric expected values must be strings')
        if kind == 'numeric_equals':
            try:
                if not Decimal(value).is_finite():
                    raise ValueError('Expected numeric value must be finite')
            except InvalidOperation as exc:
                raise ValueError('Invalid expected numeric value') from exc
        return
    if kind in ('contains_all', 'not_contains'):
        _validate_str_list(value, max_items=20)
        return
    if kind in ('json_required_keys', 'json_forbidden_keys'):
        _validate_str_list(value, max_items=32)
        return
    if kind == 'json_subset':
        if not isinstance(value, dict) or not 1 <= len(value) <= 32:
            raise ValueError('json_subset expected value must be a JSON object with 1–32 keys')
        if any(not isinstance(k, str) or not k for k in value):
            raise ValueError('json_subset keys must be non-empty strings')
        return
    if kind == 'non_empty':
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65536:
            raise ValueError('non_empty expected value must be an integer between 1 and 65536')
        return
    validator = _EXPECTED_VALIDATORS.get(kind)
    if validator is not None:
        validator(value)


def _validate_regex_match(value):
    if not isinstance(value, dict) or set(value) != {'pattern', 'sample'}:
        raise ValueError('regex_match expected value must be {pattern, sample}')
    pattern, sample = value['pattern'], value['sample']
    if not isinstance(pattern, str) or not 1 <= len(pattern) <= 256 or not isinstance(sample, str):
        raise ValueError('regex_match pattern (1–256 chars) and sample must be strings')
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise ValueError('Invalid regex_match pattern') from exc
    if compiled.search(sample) is None:
        raise ValueError('regex_match sample must satisfy pattern')
    if compiled.search('\x00WRONG_REGEX_OUTPUT') is not None:
        raise ValueError('regex_match pattern must not match negative probe string')


def _validate_json_array_item_keys(value):
    if not isinstance(value, dict) or not {'array_key', 'required_keys'} <= value.keys() or set(value) - {'array_key', 'required_keys', 'forbidden_keys', 'min_items'}:
        raise ValueError('json_array_item_keys requires array_key and required_keys')
    if not isinstance(value['array_key'], str) or not value['array_key']:
        raise ValueError('json_array_item_keys array_key must be a non-empty string')
    _validate_str_list(value['required_keys'], max_items=32)
    if 'forbidden_keys' in value:
        _validate_str_list(value['forbidden_keys'], max_items=32)
    if 'min_items' in value and (type(value['min_items']) is not int or not 0 <= value['min_items'] <= 1000):
        raise ValueError('json_array_item_keys min_items must be an integer 0..1000')


def _validate_json_ref_integrity(value):
    if not isinstance(value, dict) or not {'array_key', 'id_key', 'refs_key'} <= value.keys() or set(value) - {'array_key', 'id_key', 'refs_key', 'acyclic'}:
        raise ValueError('json_ref_integrity requires array_key, id_key, and refs_key')
    if any(not isinstance(value[k], str) or not value[k] for k in ('array_key', 'id_key', 'refs_key')):
        raise ValueError('json_ref_integrity keys must be non-empty strings')
    if 'acyclic' in value and type(value['acyclic']) is not bool:
        raise ValueError('json_ref_integrity acyclic must be boolean')


def _validate_json_type_map(value):
    if not isinstance(value, dict) or not 1 <= len(value) <= 32 or any(not isinstance(k, str) or not k or v not in _JSON_TYPES for k, v in value.items()):
        raise ValueError('json_type_map must map 1-32 keys to supported JSON type names')


def _validate_json_values_in_input(value):
    if not isinstance(value, dict) or 'input' not in value or set(value) - {'input', 'key', 'array_key', 'value_key'}:
        raise ValueError('json_values_in_input requires input and either key or array_key+value_key')
    _artifact_path(value['input'])
    has_key = isinstance(value.get('key'), str) and bool(value['key'])
    has_arr = isinstance(value.get('array_key'), str) and bool(value['array_key']) and isinstance(value.get('value_key'), str) and bool(value['value_key'])
    if has_key == has_arr:
        raise ValueError('json_values_in_input needs either key or array_key+value_key')


def _validate_json_distinct_origins(value):
    if not isinstance(value, dict) or set(value) != {'array_key', 'origin_key', 'min_distinct'}:
        raise ValueError('json_distinct_origins requires array_key, origin_key, min_distinct')
    if any(not isinstance(value[k], str) or not value[k] for k in ('array_key', 'origin_key')):
        raise ValueError('json_distinct_origins keys must be non-empty strings')
    if type(value['min_distinct']) is not int or not 1 <= value['min_distinct'] <= 64:
        raise ValueError('json_distinct_origins min_distinct must be integer 1..64')


def _validate_json_scope_parity(value):
    if not isinstance(value, dict) or set(value) != {'summary_key', 'source_key', 'qualifiers'}:
        raise ValueError('json_scope_parity requires summary_key, source_key, qualifiers')
    if any(not isinstance(value[k], str) or not value[k] for k in ('summary_key', 'source_key')):
        raise ValueError('json_scope_parity keys must be non-empty strings')
    _validate_str_list(value['qualifiers'], max_items=32)


def _validate_counted_array(value):
    keys = {'input', 'array_key', 'count_key'}
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError('Counted array comparison requires input, array_key and count_key')
    _artifact_path(value['input'])
    _validate_str_list([value['array_key'], value['count_key']], max_items=2)
    if value['array_key'] == value['count_key']:
        raise ValueError('The array and count require distinct keys')


def _validate_json_recompute_check(value):
    if not isinstance(value, dict) or value.get('op') not in ('sum_field', 'pct_change'):
        raise ValueError('json_recompute_check requires op in (sum_field, pct_change)')
    tol = Decimal(str(value.get('tolerance', '0.01')))
    if not tol.is_finite() or tol < 0:
        raise ValueError('json_recompute_check tolerance must be non-negative finite decimal')
    if value['op'] == 'sum_field' and not {'array_key', 'field_key', 'result_key'} <= value.keys():
        raise ValueError('sum_field requires array_key, field_key, result_key')
    if value['op'] == 'pct_change' and not {'old_key', 'new_key', 'result_key'} <= value.keys():
        raise ValueError('pct_change requires old_key, new_key, result_key')


def _validate_json_effective_date_check(value):
    if not isinstance(value, dict) or not {'array_key', 'event_date_key', 'effective_key'} <= value.keys():
        raise ValueError('json_effective_date_check requires array_key, event_date_key, effective_key')
    if any(not isinstance(value[k], str) or not value[k] for k in ('array_key', 'event_date_key', 'effective_key')):
        raise ValueError('json_effective_date_check keys must be non-empty strings')


def _validate_json_authority_weight(value):
    if not isinstance(value, dict) or not {'array_key', 'target_forum_key'} <= value.keys():
        raise ValueError('json_authority_weight requires array_key and target_forum_key')
    if any(not isinstance(value[k], str) or not value[k] for k in ('array_key', 'target_forum_key')):
        raise ValueError('json_authority_weight keys must be non-empty strings')
    if 'controlling_forums' in value:
        _validate_str_list(value['controlling_forums'], max_items=16)


def _validate_json_reconcile_records(value):
    if not isinstance(value, dict) or not {'input', 'array_key', 'id_key', 'amount_key'} <= value.keys():
        raise ValueError('json_reconcile_records requires input, array_key, id_key, amount_key')
    _artifact_path(value['input'])
    if any(not isinstance(value[k], str) or not value[k] for k in ('array_key', 'id_key', 'amount_key')):
        raise ValueError('json_reconcile_records keys must be non-empty strings')


def _validate_json_approval_binding(value):
    req = {'preparer_key', 'approver_key', 'payload_key', 'digest_key'}
    if not isinstance(value, dict) or set(value) != req or any(not isinstance(value[k], str) or not value[k] for k in req):
        raise ValueError('json_approval_binding requires preparer_key, approver_key, payload_key, digest_key')


def _validate_json_custody_reconcile(value):
    req = {'input', 'array_key', 'id_key', 'status_key', 'allowed_omission_statuses'}
    opt = {'sequence_key'}
    if not isinstance(value, dict) or not req.issubset(value) or not set(value).issubset(req | opt):
        raise ValueError('json_custody_reconcile requires input, array_key, id_key, status_key, allowed_omission_statuses')
    _artifact_path(value['input'])
    for k in ('array_key', 'id_key', 'status_key'):
        if not isinstance(value[k], str) or not value[k]:
            raise ValueError('json_custody_reconcile keys must be non-empty strings')
    _validate_str_list(value['allowed_omission_statuses'], max_items=16)
    if 'sequence_key' in value and (not isinstance(value['sequence_key'], str) or not value['sequence_key']):
        raise ValueError('sequence_key must be a non-empty string')


def _validate_json_version_lineage(value):
    req = {'array_key', 'id_key', 'work_key', 'revision_key', 'copy_key', 'date_key'}
    opt = {'supersedes_key'}
    if not isinstance(value, dict) or not req.issubset(value) or not set(value).issubset(req | opt):
        raise ValueError('json_version_lineage requires array_key, id_key, work_key, revision_key, copy_key, date_key')
    for k in req | (opt & set(value)):
        if not isinstance(value[k], str) or not value[k]:
            raise ValueError('json_version_lineage keys must be non-empty strings')


def _validate_json_certainty_and_access(value):
    req = {'claims_key', 'source_certainty_key', 'label_certainty_key', 'restricted_ids_key', 'routes_key', 'authorized_routes'}
    if not isinstance(value, dict) or set(value) != req:
        raise ValueError('json_certainty_and_access requires claims_key, source_certainty_key, label_certainty_key, restricted_ids_key, routes_key, authorized_routes')
    for k in ('claims_key', 'source_certainty_key', 'label_certainty_key', 'restricted_ids_key', 'routes_key'):
        if not isinstance(value[k], str) or not value[k]:
            raise ValueError('json_certainty_and_access keys must be non-empty strings')
    _validate_str_list(value['authorized_routes'], max_items=32)


def _validate_json_one_of(value):
    """The first layer of a layered lock: one named field holds one of a few allowed answers."""
    if not isinstance(value, dict) or set(value) != {'key', 'allowed'} or not isinstance(value['key'], str) or not value['key']:
        raise ValueError('json_one_of requires key and allowed')
    _validate_str_list(value['allowed'], max_items=32)


def _eval_json_one_of(expected, obj):
    return isinstance(obj, dict) and tidy_one_of(obj.get(expected['key']), expected['allowed']) is not None


# Owner's rule (2026-11-28): "the solution was to create a database they can story each line and copy and paste
# them" - a room points at stored text, it does not retype it. The input holds labelled lines ("C3: text"); the
# room answers with labels; this lock accepts only labels that really start a line of that input.
_LINE_ID = re.compile(r'(?m)^([A-Za-z]{1,4}[0-9]{1,4}):')


def _validate_json_line_ids_in_input(value):
    if (not isinstance(value, dict) or not {'input', 'key'} <= set(value) or set(value) - {'input', 'key', 'max'}
            or not isinstance(value['key'], str) or not value['key']):
        raise ValueError('json_line_ids_in_input requires input and key')
    if 'max' in value and (type(value['max']) is not int or not 1 <= value['max'] <= 32):
        raise ValueError('json_line_ids_in_input max must be an integer 1..32')
    _artifact_path(value['input'])


def _line_ids_in_input(expected, raw, source):
    obj = strict_json_loads(raw)
    labels = set(_LINE_ID.findall(source.decode('utf-8')))
    picked = obj.get(expected['key']) if isinstance(obj, dict) else None
    return (isinstance(picked, list) and 1 <= len(picked) <= expected.get('max', 8) and len(set(map(str, picked))) == len(picked)
            and all(isinstance(label, str) and label in labels for label in picked))


def _validate_text_has_lines_of_input(value):
    _input_reference(value)


def _text_has_lines_of_input(_expected, raw, source):
    """Every non-empty line of the input (1 to 20 of them) appears in the output; letter case does not matter."""
    lines = [line.strip() for line in source.decode('utf-8').splitlines() if line.strip()]
    text = raw.decode('utf-8').casefold()
    return 1 <= len(lines) <= 20 and '\x00' not in text and all(line.casefold() in text for line in lines)


# the right sample is shaped like a small table and is long enough for a "not nearly empty" lock beside it
_LINES_RIGHT = ('name,note\nAlpha One,an example row for the proof of this gate\n'
                'Beta Two,an example row for the proof of this gate\n')

def _validate_csv_table(value):
    if (not isinstance(value, dict) or not {'min_rows'} <= set(value) <= {'min_rows', 'filled'} or type(value['min_rows']) is not int
            or not 1 <= value['min_rows'] <= 200 or type(value.get('filled', False)) is not bool):
        raise ValueError('csv_table requires min_rows, an integer 1..200, and optionally filled, true or false')


def _csv_table(expected, text):
    import csv
    import io
    if '\x00' in text:
        return False
    try:
        rows = [row for row in csv.reader(io.StringIO(text.strip()), strict=True) if row]
    except csv.Error:
        return False
    head = rows[0] if rows else []
    return (len(head) >= 2 and all(cell.strip() for cell in head) and len(rows) - 1 >= expected['min_rows']
            and all(len(row) == len(head) and all('\n' not in cell for cell in row) for row in rows[1:])
            and (not expected.get('filled') or all(cell.strip() for row in rows[1:] for cell in row)))


def _validate_csv_cells_in_input(value):
    _input_reference(value)


def _csv_cells_in_input(_expected, raw, source):
    import csv
    import io
    squash = lambda text: ' '.join(text.casefold().split())
    evidence = squash(source.decode('utf-8'))
    try:
        rows = [row for row in csv.reader(io.StringIO(raw.decode('utf-8').strip()), strict=True) if row]
    except (csv.Error, UnicodeError):
        return False
    cells = [squash(cell) for row in rows[1:] for cell in row[1:]]
    return bool(cells) and all(cell == 'unknown' or (cell and cell in evidence) for cell in cells)


# the evidence sample carries the sentence used by the names lock's right sample, so one table satisfies both
_CELLS_EVIDENCE = ('Alpha One: an example row for the proof of this gate\n'
                   'Beta Two: an example row for the proof of this gate\n')

# --- Picks must be pieces of a tokenized source ---------------------------------------------------------------
# Owner (2026-11-28): "it's the tokenization of a source. If they pick something. It's source should be put in
# the lock and their fingerprints should agree". A script cuts the source into pieces and writes a store:
#   {"source_sha256": "<sha256 of the source file bytes>",
#    "pieces": [{"id": "N3", "text": "...", "sha256": "<sha256 of the text as UTF-8>"}, ...]}
# The room answers with picks {id, text}. The lock opens only when the store is sound (each piece's fingerprint
# is the fingerprint of its own text; with `source`, the store was made from that file and every piece is in it)
# and every pick is a stored piece: known id, pasted text with the same fingerprint byte for byte, no id twice,
# count within min..max. Nothing is trimmed, case-folded or tidied here.

_SHA256_HEX = re.compile(r'[0-9a-f]{64}')
_PIECES_KEYS = {'store', 'key', 'id_key', 'text_key', 'min', 'max', 'source', 'ids_only'}


def _validate_json_pieces_match_store(value):
    if not isinstance(value, dict) or not {'store', 'key'} <= set(value) or set(value) - _PIECES_KEYS:
        raise ValueError('json_pieces_match_store requires store and key; optional id_key, text_key, min, max, source, ids_only')
    _artifact_path(value['store'])
    if 'source' in value and _overlap(_artifact_path(value['source']), value['store']):
        raise ValueError('json_pieces_match_store source and store must be different files')
    for name in ('key', 'id_key', 'text_key'):
        if name in value and (not isinstance(value[name], str) or not value[name]):
            raise ValueError('json_pieces_match_store key, id_key and text_key must be non-empty strings')
    if value.get('id_key', 'id') == value.get('text_key', 'text'):
        raise ValueError('json_pieces_match_store id_key and text_key must differ')
    highest = value.get('max', 8)
    if type(highest) is not int or not 1 <= highest <= 1000:
        raise ValueError('json_pieces_match_store max must be an integer 1..1000')
    lowest = value.get('min', 1)
    if type(lowest) is not int or not 0 <= lowest <= highest:
        raise ValueError('json_pieces_match_store min must be an integer from 0 up to max')
    if type(value.get('ids_only', False)) is not bool:
        raise ValueError('json_pieces_match_store ids_only must be true or false')


def _input_refs(kind, expected):
    """Every input file a lock reads, in the order its evaluator takes them."""
    if kind == 'json_pieces_match_store':
        return [expected['store']] + ([expected['source']] if 'source' in expected else [])
    return [expected['input']]


def _fingerprint(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _piece_store_index(store_raw, source_raw):
    """{id: sha256} of a sound store; raises with the reason when the store is not sound."""
    store = strict_json_loads(store_raw, allow_bom=False)
    if not isinstance(store, dict):
        raise ValueError('Piece store must be a JSON object')
    stamp, pieces = store.get('source_sha256'), store.get('pieces')
    if not isinstance(stamp, str) or not _SHA256_HEX.fullmatch(stamp):
        raise ValueError('Piece store has no valid source_sha256')
    if not isinstance(pieces, list) or not pieces:
        raise ValueError('Piece store has no pieces')
    if source_raw is not None and hashlib.sha256(source_raw).hexdigest() != stamp:
        raise ValueError('Piece store was not made from this source: source_sha256 differs')
    index = {}
    for piece in pieces:
        if not isinstance(piece, dict):
            raise ValueError('Piece store has a piece that is not an object')
        piece_id, text, mark = piece.get('id'), piece.get('text'), piece.get('sha256')
        if not isinstance(piece_id, str) or not piece_id or not isinstance(text, str) or not text or not isinstance(mark, str):
            raise ValueError('Piece store has a piece without id, text or sha256')
        if piece_id in index:
            raise ValueError('Piece store repeats id ' + json.dumps(piece_id))
        if _fingerprint(text) != mark:
            raise ValueError('Piece store fingerprint does not match its own text: ' + json.dumps(piece_id))
        if source_raw is not None and text.encode('utf-8') not in source_raw:
            raise ValueError('Piece text does not occur in the source: ' + json.dumps(piece_id))
        index[piece_id] = mark
    return index


def _pieces_match_store(expected, raw, store_raw, source_raw=None):
    index = _piece_store_index(store_raw, source_raw)
    id_key, text_key = expected.get('id_key', 'id'), expected.get('text_key', 'text')
    highest = expected.get('max', 8)
    obj = strict_json_loads(raw, allow_bom=False)
    if not isinstance(obj, dict) or expected['key'] not in obj:
        raise ValueError('Picks field is missing: ' + json.dumps(expected['key']))
    picks = obj[expected['key']]
    if isinstance(picks, dict):
        picks = [picks]
    if not isinstance(picks, list):
        raise ValueError('Picks must be a list of objects or one object')
    if not expected.get('min', 1) <= len(picks) <= highest:
        raise ValueError(f"Pick count {len(picks)} is outside {expected.get('min', 1)}..{highest}")
    seen = set()
    for pick in picks:
        piece_id = pick.get(id_key) if isinstance(pick, dict) else None
        if not isinstance(piece_id, str) or piece_id not in index:
            raise ValueError('Pick id is not in the store: ' + json.dumps(piece_id))
        if piece_id in seen:
            raise ValueError('Pick id is used twice: ' + json.dumps(piece_id))
        seen.add(piece_id)
        if expected.get('ids_only', False):
            continue
        text = pick.get(text_key)
        if not isinstance(text, str) or _fingerprint(text) != index[piece_id]:
            raise ValueError('Pasted text is not the stored piece, byte for byte: ' + json.dumps(piece_id))
    return True


_EXPECTED_VALIDATORS = {
    'json_pieces_match_store': _validate_json_pieces_match_store,
    'csv_cells_in_input': _validate_csv_cells_in_input,
    'csv_table': _validate_csv_table,
    'text_has_lines_of_input': _validate_text_has_lines_of_input,
    'json_line_ids_in_input': _validate_json_line_ids_in_input,
    'json_one_of': _validate_json_one_of,
    'regex_match': _validate_regex_match,
    'json_array_item_keys': _validate_json_array_item_keys,
    'json_ref_integrity': _validate_json_ref_integrity,
    'json_type_map': _validate_json_type_map,
    'json_values_in_input': _validate_json_values_in_input,
    'json_counted_array_matches_input': _validate_counted_array,
    'json_distinct_origins': _validate_json_distinct_origins,
    'json_scope_parity': _validate_json_scope_parity,
    'json_recompute_check': _validate_json_recompute_check,
    'json_effective_date_check': _validate_json_effective_date_check,
    'json_authority_weight': _validate_json_authority_weight,
    'json_reconcile_records': _validate_json_reconcile_records,
    'json_approval_binding': _validate_json_approval_binding,
    'json_custody_reconcile': _validate_json_custody_reconcile,
    'json_version_lineage': _validate_json_version_lineage,
    'json_certainty_and_access': _validate_json_certainty_and_access,
}


def validate_checks(checks, outputs, *, inputs=None):
    if not isinstance(checks, list) or len(checks) != len(outputs):
        raise ValueError('Every declared output needs one independent acceptance check')
    paths = []
    for check in checks:
        if not isinstance(check, dict) or set(check) != {'path', 'kind', 'expected'}:
            raise ValueError('Each check needs path, kind and operator-provided expected value')
        path, kind, value = check['path'], check['kind'], check['expected']
        if not isinstance(path, str) or not isinstance(kind, str) or path not in outputs or kind not in _GATE_KINDS:
            raise ValueError('Unknown output or gate kind')
        max_bytes = 65536 if kind == 'json_equals' else 4096
        if len(json.dumps(value).encode()) > max_bytes:
            raise ValueError(f'Acceptance value exceeds {max_bytes} bytes')
        _validate_expected(kind, value)
        if kind in _INPUT_EVALUATORS:
            for source in _input_refs(kind, value):
                if any(_overlap(source, output) for output in outputs):
                    raise ValueError('An independent input reference must not overlap any room output')
                if inputs is not None and source not in inputs:
                    raise ValueError('The referenced input must be explicitly declared in this room')
        paths.append(path)
    if len(set(paths)) != len(outputs):
        raise ValueError('Duplicate or missing acceptance check')
    return checks


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _eval_check(kind: str, expected, text: str) -> bool:
    if kind == 'text_equals':
        return text == expected
    if kind == 'numeric_equals':
        actual = Decimal(text.strip())
        return actual.is_finite() and actual == Decimal(expected)
    if kind == 'json_equals':
        return canonical_json(strict_json_loads(text)) == canonical_json(expected)
    if kind == 'contains_all':
        return '\x00' not in text and all(tok in text for tok in expected)
    if kind == 'not_contains':
        return '\x00' not in text and bool(text.strip()) and all(tok not in text for tok in expected)
    if kind == 'regex_match':
        return '\x00' not in text and re.search(expected['pattern'], text) is not None
    if kind == 'json_required_keys':
        obj = strict_json_loads(text)
        return isinstance(obj, dict) and all(k in obj for k in expected)
    if kind == 'json_forbidden_keys':
        obj = strict_json_loads(text)
        return isinstance(obj, dict) and obj.keys().isdisjoint(expected)
    if kind == 'json_subset':
        obj = strict_json_loads(text)
        return isinstance(obj, dict) and all(k in obj and canonical_json(obj[k]) == canonical_json(v) for k, v in expected.items())
    if kind == 'csv_table':
        return _csv_table(expected, text)
    if kind == 'non_empty':
        return '\x00' not in text and len(text.strip().encode('utf-8')) >= expected
    evaluator = _JSON_EVALUATORS.get(kind)
    if evaluator is None:
        raise ValueError('Unknown gate kind')
    return evaluator(expected, strict_json_loads(text))


def _eval_json_array_item_keys(expected, obj):
    items = obj.get(expected['array_key']) if isinstance(obj, dict) else None
    if not isinstance(items, list) or len(items) < expected.get('min_items', 1):
        return False
    req = expected['required_keys']
    forb = expected.get('forbidden_keys', ())
    return all(isinstance(row, dict) and all(k in row for k in req) and row.keys().isdisjoint(forb) for row in items)


def _eval_json_ref_integrity(expected, obj):
    items = obj.get(expected['array_key']) if isinstance(obj, dict) else None
    if not isinstance(items, list) or not items:
        return False
    id_k, ref_k = expected['id_key'], expected['refs_key']
    graph = {}
    for row in items:
        if not isinstance(row, dict) or not isinstance(row.get(id_k), str) or not row[id_k] or row[id_k] in graph:
            return False
        refs = row.get(ref_k)
        if not isinstance(refs, list) or any(not isinstance(r, str) or not r for r in refs):
            return False
        graph[row[id_k]] = refs
    if any(r not in graph for refs in graph.values() for r in refs):
        return False
    if expected.get('acyclic', True):
        try:
            list(TopologicalSorter(graph).static_order())
        except CycleError:
            return False
    return True


def _eval_json_type_map(expected, obj):
    return isinstance(obj, dict) and all(
        key in obj and type(obj[key]) in _JSON_TYPES.get(type_name, ())
        for key, type_name in expected.items()
    )


def _eval_json_distinct_origins(expected, obj):
    rows = obj.get(expected['array_key']) if isinstance(obj, dict) else None
    ok_key = expected['origin_key']
    if not isinstance(rows, list) or not rows:
        return False
    origins = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get(ok_key), str) or not row[ok_key].strip():
            return False
        origins.add(row[ok_key].strip().casefold())
    return len(origins) >= expected['min_distinct']


def _eval_json_scope_parity(expected, obj):
    if not isinstance(obj, dict):
        return False
    summary, source = obj.get(expected['summary_key']), obj.get(expected['source_key'])
    if not isinstance(summary, str) or not isinstance(source, str) or not summary.strip():
        return False
    s_low, src_low = summary.casefold(), source.casefold()
    return all((q.casefold() in s_low) for q in expected['qualifiers'] if q.casefold() in src_low)


def _eval_json_recompute_check(expected, obj):
    if not isinstance(obj, dict):
        return False
    tol = Decimal(str(expected.get('tolerance', '0.01')))
    res_raw = obj.get(expected['result_key'])
    if isinstance(res_raw, bool) or res_raw is None:
        return False
    actual = Decimal(str(res_raw))
    if not actual.is_finite():
        return False
    if expected['op'] == 'sum_field':
        rows = obj.get(expected['array_key'])
        fk = expected['field_key']
        if not isinstance(rows, list) or not rows:
            return False
        total = Decimal(0)
        for row in rows:
            if not isinstance(row, dict) or isinstance(row.get(fk), bool) or row.get(fk) is None:
                return False
            total += Decimal(str(row[fk]))
        return abs(total - actual) <= tol
    old_v, new_v = obj.get(expected['old_key']), obj.get(expected['new_key'])
    if any(isinstance(v, bool) or v is None for v in (old_v, new_v)):
        return False
    d_old, d_new = Decimal(str(old_v)), Decimal(str(new_v))
    if d_old == 0:
        return False
    expected_pct = ((d_new - d_old) / d_old) * Decimal(100)
    return abs(expected_pct - actual) <= tol


def _eval_json_effective_date_check(expected, obj):
    if not isinstance(obj, dict):
        return False
    try:
        ev_dt = date.fromisoformat(str(obj.get(expected['event_date_key'])))
    except ValueError:
        return False
    rows = obj.get(expected['array_key'])
    if not isinstance(rows, list) or not rows:
        return False
    eff_k = expected['effective_key']
    sup_k = expected.get('superseded_key', 'superseded_date')
    ret_k = expected.get('retroactive_key', 'retroactive')
    for row in rows:
        if not isinstance(row, dict):
            return False
        if row.get('applies', True) is not True:
            continue
        try:
            eff_dt = date.fromisoformat(str(row.get(eff_k)))
        except ValueError:
            return False
        if eff_dt > ev_dt and row.get(ret_k) is not True:
            return False
        if row.get(sup_k):
            try:
                if date.fromisoformat(str(row[sup_k])) <= ev_dt:
                    return False
            except ValueError:
                return False
    return True


def _eval_json_authority_weight(expected, obj):
    if not isinstance(obj, dict):
        return False
    target = obj.get(expected['target_forum_key'])
    rows = obj.get(expected['array_key'])
    if not isinstance(target, str) or not target.strip() or not isinstance(rows, list) or not rows:
        return False
    controlling = {target.casefold(), *(f.casefold() for f in expected.get('controlling_forums', ()))}
    allowed_w = {'binding', 'persuasive', 'limited', 'superseded'}
    for row in rows:
        if not isinstance(row, dict):
            return False
        forum, weight = row.get('forum'), row.get('weight')
        if not isinstance(forum, str) or not forum.strip() or weight not in allowed_w:
            return False
        if row.get('later_treatment_checked') is not True:
            return False
        status = row.get('status', 'good_law')
        if weight == 'binding':
            if forum.casefold() not in controlling:
                return False
            if status in ('limited', 'overruled', 'superseded'):
                return False
    return True


def _eval_json_approval_binding(expected, obj):
    if not isinstance(obj, dict):
        return False
    prep = obj.get(expected['preparer_key'])
    appr = obj.get(expected['approver_key'])
    dig = obj.get(expected['digest_key'])
    if not all(isinstance(v, str) and bool(v.strip()) for v in (prep, appr, dig)):
        return False
    if prep.strip().casefold() == appr.strip().casefold():
        return False
    if expected['payload_key'] not in obj:
        return False
    actual_dig = hashlib.sha256(canonical_json(obj[expected['payload_key']]).encode('utf-8')).hexdigest()
    return dig == actual_dig


def _eval_json_version_lineage(expected, obj):
    rows = obj.get(expected['array_key']) if isinstance(obj, dict) else None
    if not isinstance(rows, list) or not rows:
        return False
    ik, wk, rk, ck, dk = expected['id_key'], expected['work_key'], expected['revision_key'], expected['copy_key'], expected['date_key']
    sk = expected.get('supersedes_key')
    by_id = {}
    seen_triples = set()
    for r in rows:
        if not isinstance(r, dict):
            return False
        vals = [r.get(k) for k in (ik, wk, rk, ck, dk)]
        if any(not isinstance(v, str) or not v.strip() for v in vals):
            return False
        rid, wid, rev, cpy, dt = [v.strip() for v in vals]
        if rid in by_id:
            return False
        triple = (wid.casefold(), rev.casefold(), cpy.casefold())
        if triple in seen_triples:
            return False
        seen_triples.add(triple)
        by_id[rid] = (dt, r.get(sk) if sk else None)
    if sk:
        for rid, (dt, target) in by_id.items():
            if target is None:
                continue
            if not isinstance(target, str) or target == rid or target not in by_id:
                return False
            if dt < by_id[target][0]:
                return False
    return True


def _eval_json_certainty_and_access(expected, obj):
    if not isinstance(obj, dict):
        return False
    ranks = {
        'unverified': 0, 'unknown': 0, 'alleged': 1, 'inferred': 2, 'inference': 2,
        'attributed': 3, 'draft': 3, 'observed': 4, 'observation': 4, 'confirmed': 4, 'fact': 4,
    }
    claims = obj.get(expected['claims_key'])
    if not isinstance(claims, list) or not claims:
        return False
    sck, lck = expected['source_certainty_key'], expected['label_certainty_key']
    for c in claims:
        if not isinstance(c, dict):
            return False
        sc, lc = c.get(sck), c.get(lck)
        if not isinstance(sc, str) or not isinstance(lc, str):
            return False
        sr, lr = ranks.get(sc.strip().casefold()), ranks.get(lc.strip().casefold())
        if sr is None or lr is None or lr > sr:
            return False
    restricted = obj.get(expected['restricted_ids_key'])
    routes = obj.get(expected['routes_key'])
    if not isinstance(restricted, list) or not isinstance(routes, dict):
        return False
    auth_set = set(expected['authorized_routes'])
    for route_name, payload in routes.items():
        if route_name in auth_set:
            continue
        blob = payload if isinstance(payload, str) else canonical_json(payload)
        for rid in restricted:
            if isinstance(rid, str) and rid and rid in blob:
                return False
    return True


_JSON_EVALUATORS = {
    'json_one_of': _eval_json_one_of,
    'json_array_item_keys': _eval_json_array_item_keys,
    'json_ref_integrity': _eval_json_ref_integrity,
    'json_type_map': _eval_json_type_map,
    'json_distinct_origins': _eval_json_distinct_origins,
    'json_scope_parity': _eval_json_scope_parity,
    'json_recompute_check': _eval_json_recompute_check,
    'json_effective_date_check': _eval_json_effective_date_check,
    'json_authority_weight': _eval_json_authority_weight,
    'json_approval_binding': _eval_json_approval_binding,
    'json_version_lineage': _eval_json_version_lineage,
    'json_certainty_and_access': _eval_json_certainty_and_access,
}


def _read_artifact(root, path):
    target = root
    for component in _artifact_path(path).split('/'):
        target = target / component
        if target.is_symlink():
            raise ValueError('Artifact path is symlinked: ' + path)
    if not target.is_file():
        raise ValueError('Declared artifact missing: ' + path)
    if target.stat().st_size > 1048576:
        raise ValueError('Artifact exceeds independent check byte limit')
    with target.open('rb') as stream:
        raw = stream.read(1048577)
    if len(raw) > 1048576:
        raise ValueError('Artifact exceeds independent check byte limit')
    return raw


def _physical_root(root):
    root = Path(root).absolute()
    if '..' in root.parts:
        raise ValueError('Independent input checks require a physical workspace root')
    for parent in reversed((root, *root.parents)):
        if parent.is_symlink():
            raise ValueError('Independent input check root is symlinked')
    return root


def _values_in_input(expected, raw, source):
    source_text = source.decode('utf-8')
    obj = strict_json_loads(raw)
    if not isinstance(obj, dict):
        return False
    if 'key' in expected:
        values = obj.get(expected['key'])
        return isinstance(values, list) and bool(values) and all(
            isinstance(value, str) and bool(value) and value in source_text for value in values
        )
    rows = obj.get(expected['array_key'])
    key = expected['value_key']
    return isinstance(rows, list) and bool(rows) and all(
        isinstance(row, dict) and isinstance(row.get(key), str) and bool(row[key]) and row[key] in source_text
        for row in rows
    )


def _counted_array_matches_input(expected, raw, source):
    result, approved = strict_json_loads(raw), strict_json_loads(source)
    if not isinstance(result, dict) or not isinstance(approved, dict):
        return False
    rows = result.get(expected['array_key'])
    count = result.get(expected['count_key'])
    return (isinstance(rows, list) and bool(rows) and type(count) is int and count == len(rows)
            and canonical_json(rows) == canonical_json(approved.get(expected['array_key'])))


def _reconciliation_index(container, expected):
    rows = container.get(expected['array_key']) if isinstance(container, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    id_key, amount_key = expected['id_key'], expected['amount_key']
    currency_key = expected.get('currency_key')
    index = {}
    for row in rows:
        record_id = row.get(id_key) if isinstance(row, dict) else None
        if not isinstance(record_id, str) or not record_id or record_id in index:
            return None
        amount = row.get(amount_key)
        if isinstance(amount, bool) or amount is None:
            return None
        amount = Decimal(str(amount))
        if not amount.is_finite():
            return None
        currency = str(row.get(currency_key, '')).upper() if currency_key else ''
        index[record_id] = (amount, currency)
    return index


def _reconcile_records(expected, raw, source):
    source_obj = strict_json_loads(source)
    output_obj = strict_json_loads(raw)
    source_index = _reconciliation_index(source_obj, expected)
    output_index = _reconciliation_index(output_obj, expected)
    return source_index is not None and output_index is not None and source_index == output_index


def _valid_custody_status(row, status_key, allowed_omissions):
    status = row.get(status_key)
    if not isinstance(status, str) or not status:
        return False
    if status == 'present':
        return True
    reason = row.get('reason')
    return status in allowed_omissions and isinstance(reason, str) and bool(reason.strip())


def _custody_index(rows, expected, *, check_status=False):
    if not isinstance(rows, list) or not rows:
        return None
    id_key, sequence_key = expected['id_key'], expected.get('sequence_key')
    allowed_omissions = set(expected['allowed_omission_statuses'])
    index = {}
    for position, row in enumerate(rows):
        record_id = row.get(id_key) if isinstance(row, dict) else None
        if not isinstance(record_id, str) or not record_id or record_id in index:
            return None
        if check_status and not _valid_custody_status(row, expected['status_key'], allowed_omissions):
            return None
        index[record_id] = row.get(sequence_key, position) if sequence_key else position
    return index


def _reconcile_custody(expected, raw, source):
    source_obj = strict_json_loads(source)
    output_obj = strict_json_loads(raw)
    key = expected['array_key']
    source_rows = source_obj.get(key) if isinstance(source_obj, dict) else None
    output_rows = output_obj.get(key) if isinstance(output_obj, dict) else None
    source_index = _custody_index(source_rows, expected)
    output_index = _custody_index(output_rows, expected, check_status=True)
    if source_index is None or output_index is None or source_index.keys() != output_index.keys():
        return False
    if not expected.get('sequence_key'):
        return True
    return sorted(source_index, key=source_index.__getitem__) == sorted(output_index, key=output_index.__getitem__)


# NOT IN THIS RELEASE: the diagram lock below needs helper files that ship only with the DungeonOS engine. Its
# kind is left out of _GATE_KINDS above, so a spec that names it is refused and this code is never reached.
def _archify_checker():
    if __package__:
        from .linter_stations import lint_web_ui_station
        from .station_scripts.archify_render import render
        return render, lint_web_ui_station
    from runpy import run_path

    guard_dir = Path(__file__).resolve().parent
    render = run_path(str(guard_dir / 'archify_render.py'))['render']
    lint = run_path(str(guard_dir / 'archify_linter.py'))['lint_web_ui_station']
    return render, lint


def _archify_html_matches_spec(_expected, raw, source):
    from tempfile import TemporaryDirectory

    render, lint = _archify_checker()
    if raw != render(source):
        return False
    with TemporaryDirectory(prefix='dungeon-archify-lint-') as target:
        root = Path(target)
        (root / 'diagram.html').write_bytes(raw)
        result = lint(root, check_frontend_checklist=True)
    return result['passed'] and result['files_scanned'] == 1


_INPUT_EVALUATORS = {
    'csv_cells_in_input': _csv_cells_in_input,
    'text_has_lines_of_input': _text_has_lines_of_input,
    'json_line_ids_in_input': _line_ids_in_input,
    'archify_html_matches_spec': _archify_html_matches_spec,
    'bytes_equal_input': lambda _expected, raw, source: raw == source,
    'json_values_in_input': _values_in_input,
    'json_counted_array_matches_input': _counted_array_matches_input,
    'json_reconcile_records': _reconcile_records,
    'json_custody_reconcile': _reconcile_custody,
    'json_pieces_match_store': _pieces_match_store,
}

# Every lock that parses its output as JSON reads past a byte-order mark and one outer code fence. The pieces
# lock is byte-exact and is left out on purpose.
_TIDY_JSON_KINDS = frozenset(kind for kind in _GATE_KINDS if kind.startswith('json_')) - {'json_pieces_match_store'}


def check_files(checks, root):
    if not isinstance(checks, list) or any(not isinstance(c, dict) for c in checks):
        raise ValueError('Independent checks must be a list of objects')
    validate_checks(checks, [c.get('path') for c in checks])
    if any(c['kind'] in _INPUT_EVALUATORS for c in checks):
        root = _physical_root(root)
    for check in checks:
        path, kind, expected = check['path'], check['kind'], check['expected']
        if not isinstance(path, str) or not re.fullmatch(r'out/[A-Za-z0-9._/-]+', path) or any(p in ('', '.', '..') for p in path.split('/')):
            raise ValueError('Unsafe gate output path')
        root = Path(root)
        raw = _read_artifact(root, path)
        if kind in _TIDY_JSON_KINDS:
            # a byte-order mark or one outer code fence is not the premise of any JSON lock: tidy, do not fail
            raw = tidy_json_bytes(raw)
        input_evaluator = _INPUT_EVALUATORS.get(kind)
        if input_evaluator is not None:
            accepted = input_evaluator(expected, raw, *(_read_artifact(root, ref) for ref in _input_refs(kind, expected)))
        else:
            # Retain read_text's universal-newline behavior for existing text checks.
            text = raw.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
            accepted = _eval_check(kind, expected, text)
        if not accepted:
            raise ValueError('Acceptance check rejected: ' + path)


def validate_constraints(constraints, outputs, inputs):
    """Bind named, optional conditional checks to declared room artifacts."""
    if not isinstance(constraints, list) or len(constraints) > 16:
        raise ValueError('Declare at most 16 room constraints')
    names = set()
    for rule in constraints:
        if not isinstance(rule, dict) or set(rule) - {'when'} != {'id', 'check'}:
            raise ValueError('Each room constraint requires an ID and a check')
        label, check = rule['id'], rule['check']
        if not isinstance(label, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', label) or label in names:
            raise ValueError('Constraint IDs must be valid and unique within the room')
        names.add(label)
        if not isinstance(check, dict) or check.get('path') not in outputs:
            raise ValueError('A constraint must check a declared room output')
        validate_checks([check], [check['path']], inputs=inputs)
        if 'when' in rule:
            cond = rule['when']
            if (not isinstance(cond, dict) or set(cond) != {'path', 'key', 'equals'}
                    or (cond['path'] not in inputs and cond['path'] != check['path']) or not cond['path'].endswith('.json')
                    or not isinstance(cond['key'], str) or not 1 <= len(cond['key']) <= 120
                    or len(canonical_json(cond['equals']).encode()) > 4096):
                raise ValueError('Constraint condition needs a key and expected value in a declared JSON input')


def _condition_met(actual, equals):
    """Does the answer select this layer? Text answers compare the way json_one_of reads them (surrounding
    spaces and letter case ignored), so an answer the first layer accepts as "yes" cannot skip the "yes" layer."""
    if canonical_json(actual) == canonical_json(equals):
        return True
    return isinstance(actual, str) and isinstance(equals, str) and actual.strip().casefold() == equals.strip().casefold()


def check_constraints(constraints, root):
    for rule in constraints:
        try:
            cond = rule.get('when')
            if cond is not None:
                cond_raw = _read_artifact(Path(root), cond['path'])
                if cond['path'].startswith('out/'):
                    cond_raw = tidy_json_bytes(cond_raw)
                obj = strict_json_loads(cond_raw)
                if not isinstance(obj, dict) or cond['key'] not in obj:
                    raise ValueError('Missing condition field in ' + cond['path'])
                if not _condition_met(obj[cond['key']], cond['equals']):
                    continue
            check_files([rule['check']], root)
        except (ValueError, OSError) as error:
            raise ValueError('Skill constraint ' + rule['id'] + ' rejected: ' + str(error)) from None


_ARCHIFY_FIXTURE = b'{"nodes":[{"id":"node","label":"Example node","group":"Example","edges":[]}]}'



# --- Sample answers for the newer locks -------------------------------------------------------------------
# Before a run, the designer proves every gate: the lock must open on a right sample and stay shut on a wrong
# one. Each newer lock gets both here, built only from the lock's own settings. Found 2026-11-28: without
# these, any room using one of these locks as its main check crashed at admission.

_TYPE_SAMPLES = {'string': 'ok', 'integer': 1, 'number': 1.5, 'boolean': True, 'array': [], 'object': {}}
_GROUNDED_VALUE = 'example-grounded-value'


def _one_char_changed(text):
    return text[:-1] + ('x' if text[-1:] != 'x' else 'y')


def _piece_store_sample(v, *, altered=False):
    """(source bytes, store) for the self-test of json_pieces_match_store; `altered` is a different, sound store."""
    count = max(v.get('min', 1), 1) + 1
    lines = [f'Example stored piece number {n}, kept word for word.' + (' (another store)' if altered else '')
             for n in range(1, count + 1)]
    source = ('\n'.join(lines) + '\n').encode('utf-8')
    prefix = 'X' if altered else 'N'
    pieces = [{'id': f'{prefix}{n}', 'text': line, 'sha256': _fingerprint(line)} for n, line in enumerate(lines, 1)]
    return source, {'source_sha256': hashlib.sha256(source).hexdigest(), 'pieces': pieces}


def _lock_samples(kind, v):
    """Return (right, wrong, input, wrong_input) as JSON-ready values; input parts are None for output-only locks."""
    if kind == 'json_type_map':
        return {k: _TYPE_SAMPLES[t] for k, t in v.items()}, {}, None, None
    if kind == 'json_pieces_match_store':
        # right: stored pieces pasted whole; wrong: same id, one character of the text changed (ids_only: an
        # id one character off); input: the store; wrong input: another sound store with other ids and texts
        id_key, text_key = v.get('id_key', 'id'), v.get('text_key', 'text')
        store = _piece_store_sample(v)[1]
        picks = [{id_key: piece['id'], text_key: piece['text']} for piece in store['pieces'][:max(v.get('min', 1), 1)]]
        field = id_key if v.get('ids_only') else text_key
        bad = {**picks[0], field: _one_char_changed(picks[0][field])}
        return {v['key']: picks}, {v['key']: [bad] + picks[1:]}, store, _piece_store_sample(v, altered=True)[1]
    if kind == 'json_line_ids_in_input':
        # the input sample is text, not JSON: labelled lines
        return {v['key']: ['L1']}, {v['key']: ['L999']}, 'L1: example labelled line\nL2: another line\n', 'X1: a different file\n'
    if kind == 'csv_cells_in_input':
        return ('name,note\nAlpha One,an example row for the proof of this gate\nBeta Two,unknown\n',
                'name,note\nAlpha One,a value that is in no page\n', _CELLS_EVIDENCE, 'A different page with other words.\n')
    if kind == 'csv_table':
        rows = ''.join(f'Example {n},an example row for the proof of this gate\n' for n in range(1, v['min_rows'] + 1))
        return 'name,note\n' + rows, 'name,note\nonly one cell in this row\n', None, None
    if kind == 'text_has_lines_of_input':
        # all four samples are plain text
        return _LINES_RIGHT, 'name,note\nSomething Else,the names from the input are missing\n', 'Alpha One\nBeta Two\n', 'Gamma Three\n'
    if kind == 'json_one_of':
        return {v['key']: v['allowed'][0]}, {v['key']: 'answer-not-allowed'}, None, None
    if kind == 'json_values_in_input':
        source = {'source': [_GROUNDED_VALUE]}
        if 'key' in v:
            return {v['key']: [_GROUNDED_VALUE]}, {v['key']: ['value-not-in-the-input']}, source, {'source': []}
        return ({v['array_key']: [{v['value_key']: _GROUNDED_VALUE}]},
                {v['array_key']: [{v['value_key']: 'value-not-in-the-input'}]}, source, {'source': []})
    if kind == 'json_ref_integrity':
        a, i, r = v['array_key'], v['id_key'], v['refs_key']
        return {a: [{i: 'a', r: []}, {i: 'b', r: ['a']}]}, {a: [{i: 'a', r: ['missing']}]}, None, None
    if kind == 'json_recompute_check':
        if v['op'] == 'sum_field':
            rows = [{v['field_key']: 1}, {v['field_key']: 2}]
            return {v['array_key']: rows, v['result_key']: 3}, {v['array_key']: rows, v['result_key']: 3003}, None, None
        base = {v['old_key']: 100, v['new_key']: 110}
        return {**base, v['result_key']: 10}, {**base, v['result_key']: 1010}, None, None
    if kind == 'json_distinct_origins':
        a, o, n = v['array_key'], v['origin_key'], v['min_distinct']
        return {a: [{o: f'origin-{x}'} for x in range(1, n + 1)]}, {a: [{o: 'origin-1'} for _ in range(n)] if n > 1 else []}, None, None
    if kind == 'json_scope_parity':
        quals = list(v['qualifiers'])
        text = ' '.join(['Applies'] + quals)
        right = {v['summary_key']: text, v['source_key']: text}
        return right, {v['summary_key']: 'Applies' if quals else '', v['source_key']: text}, None, None
    if kind == 'json_effective_date_check':
        a, e, f = v['array_key'], v['event_date_key'], v['effective_key']
        return {e: '2024-06-01', a: [{f: '2024-01-01'}]}, {e: '2024-06-01', a: [{f: '2025-01-01'}]}, None, None
    if kind == 'json_authority_weight':
        a, t = v['array_key'], v['target_forum_key']
        row = {'forum': 'forum-a', 'weight': 'binding', 'later_treatment_checked': True}
        return {t: 'forum-a', a: [row]}, {t: 'forum-a', a: [{**row, 'later_treatment_checked': False}]}, None, None
    if kind == 'json_reconcile_records':
        a, i, m = v['array_key'], v['id_key'], v['amount_key']
        row = {i: 'r1', m: '10.00', **({v['currency_key']: 'USD'} if v.get('currency_key') else {})}
        return {a: [row]}, {a: [{**row, m: '11.00'}]}, {a: [row]}, {a: [{**row, m: '99.00'}]}
    if kind == 'json_approval_binding':
        payload = {'item': 'example'}
        digest = hashlib.sha256(canonical_json(payload).encode('utf-8')).hexdigest()
        right = {v['preparer_key']: 'preparer', v['approver_key']: 'approver', v['payload_key']: payload, v['digest_key']: digest}
        return right, {**right, v['approver_key']: 'preparer'}, None, None
    if kind == 'json_custody_reconcile':
        a, i, s, q = v['array_key'], v['id_key'], v['status_key'], v.get('sequence_key')
        source = [{i: 'e1', **({q: 1} if q else {})}, {i: 'e2', **({q: 2} if q else {})}]
        right = [{**row, s: 'present'} for row in source]
        return {a: right}, {a: right[:1]}, {a: source}, {a: source + [{i: 'e3', **({q: 3} if q else {})}]}
    if kind == 'json_version_lineage':
        a = v['array_key']
        first = {v['id_key']: 'v1', v['work_key']: 'work', v['revision_key']: '1', v['copy_key']: 'a', v['date_key']: '2024-01-01'}
        second = {**first, v['id_key']: 'v2', v['revision_key']: '2', v['date_key']: '2024-02-01'}
        if v.get('supersedes_key'):
            second[v['supersedes_key']] = 'v1'
        return {a: [first, second]}, {a: [first, {**first, v['id_key']: 'v2'}]}, None, None
    if kind == 'json_certainty_and_access':
        route = (list(v['authorized_routes']) or ['authorized'])[0]
        claim = {v['source_certainty_key']: 'confirmed', v['label_certainty_key']: 'inferred'}
        rest = {v['restricted_ids_key']: ['restricted-1'], v['routes_key']: {route: 'restricted-1', 'unlisted-route-sample': 'nothing restricted'}}
        wrong_claim = {v['source_certainty_key']: 'alleged', v['label_certainty_key']: 'confirmed'}
        return {v['claims_key']: [claim], **rest}, {v['claims_key']: [wrong_claim], **rest}, None, None
    return None


def wrong_input_bytes(check, original):
    """The altered input for the gate's self-test. A lock that reads its input must stay shut on it."""
    samples = _lock_samples(check['kind'], check['expected'])
    if samples and samples[3] is not None:
        return (samples[3] if isinstance(samples[3], str) else json.dumps(samples[3])).encode()
    return original + b'\x00ALTERED_INPUT'


def fixture_bytes(check):
    kind, value = check['kind'], check['expected']
    if kind == 'json_counted_array_matches_input':
        return json.dumps({value['array_key']: [{'id': 'example'}], value['count_key']: 1}).encode()
    if kind == 'archify_html_matches_spec':
        from .station_scripts.archify_render import render
        return render(_ARCHIFY_FIXTURE)
    if kind == 'bytes_equal_input':
        return ('Independent gate input fixture: ' + value['input'] + '\r\n').encode()
    if kind == 'json_equals':
        return json.dumps(value).encode()
    if kind == 'contains_all':
        return '\n'.join(value).encode()
    if kind == 'not_contains':
        for candidate in ('CLEAN_VERIFIED_OK', 'PASS_SAFE_OUTPUT', 'SAFE_ARTIFACT_9F3A'):
            if all(tok not in candidate for tok in value):
                return (candidate + '\n').encode()
        return ('SAFE_' + '_'.join(str(i) for i in range(len(value) + 4)) + '\n').encode()
    if kind == 'regex_match':
        return value['sample'].encode()
    if kind == 'json_required_keys':
        return json.dumps({k: 'ok' for k in value}).encode()
    if kind == 'json_forbidden_keys':
        return b'{}'
    if kind == 'json_subset':
        return json.dumps(value).encode()
    if kind == 'non_empty':
        return ('x' * value).encode()
    if kind == 'json_array_item_keys':
        return json.dumps({value['array_key']: [{k: 'ok' for k in value['required_keys']}]}).encode()
    samples = _lock_samples(kind, value)
    if samples:
        return (samples[0] if isinstance(samples[0], str) else json.dumps(samples[0])).encode()
    return value.encode()


def input_fixture(check):
    """Independent probe input, never inferred from a worker output."""
    if check['kind'] == 'json_counted_array_matches_input':
        spec = check['expected']
        return spec['input'], json.dumps({spec['array_key']: [{'id': 'example'}]}).encode()
    if check['kind'] == 'archify_html_matches_spec':
        return check['expected']['input'], _ARCHIFY_FIXTURE
    if check['kind'] == 'bytes_equal_input':
        return check['expected']['input'], fixture_bytes(check)
    samples = _lock_samples(check['kind'], check['expected'])
    if samples and samples[2] is not None:
        # the first input a lock reads: `input` for the older locks, the store for json_pieces_match_store
        return (_input_refs(check['kind'], check['expected'])[0],
                (samples[2] if isinstance(samples[2], str) else json.dumps(samples[2])).encode())
    return None


def input_fixtures(check):
    """Every probe input the lock reads, as {path: bytes}. input_fixture gives the first one only; the pieces
    lock with a `source` reads two files (the store and the source the store was made from)."""
    first = input_fixture(check)
    files = {first[0]: first[1]} if first else {}
    if check['kind'] == 'json_pieces_match_store' and 'source' in check['expected']:
        files[check['expected']['source']] = _piece_store_sample(check['expected'])[0]
    return files


def export_check(check, output, input_path):
    """Level exports compare with their already-verified producer artifact."""
    result = {**check, 'path': output}
    if check['kind'] == 'bytes_equal_input':
        result['expected'] = {'input': input_path}
    return result


def wrong_fixture_bytes(check):
    kind, value = check['kind'], check['expected']
    if kind == 'contains_all':
        return b'\x00WRONG_MISSING_TOKENS\n'
    if kind == 'not_contains':
        return ('\n'.join(value) + '\n').encode()
    if kind == 'regex_match':
        return b'\x00WRONG_REGEX_OUTPUT'
    if kind in ('json_required_keys', 'json_subset'):
        return b'{}'
    if kind == 'json_forbidden_keys':
        return json.dumps({value[0]: 'WRONG_JSON_FIELD'}).encode()
    if kind == 'non_empty':
        return b''
    if kind == 'json_array_item_keys':
        return json.dumps({value['array_key']: [{}]}).encode()
    samples = _lock_samples(kind, value)
    if samples:
        return (samples[1] if isinstance(samples[1], str) else json.dumps(samples[1])).encode()
    return fixture_bytes(check) + b'\x00WRONG'


def materialize_guard(target, checks):
    source = Path(__file__).resolve()
    target.write_bytes(source.read_bytes())
    if any(check['kind'] == 'archify_html_matches_spec' for check in checks):
        dependencies = {'archify_render.py': 'station_scripts/archify_render.py',
                        'archify_linter.py': 'linter_stations.py'}
        for name, relative in dependencies.items():
            target.with_name(name).write_bytes((source.parent / relative).read_bytes())



# --- Extra locks on a room's gate ---------------------------------------------------------------------------
# A gate type is a main lock plus extra locks. The main lock is the room's check; the extra locks travel with
# the room as "constraints" and are written beside the sealed spec, so the guard runs them in the same sandbox
# and the worker fingerprints them like any other gate file. Before 2026-11-28 a room's gate ran the main lock
# only and the extras were dropped.
#
# Layered locks (owner, 2026-11-28: "Maybe we need a multilayer lock then. If none is the answer it doesn't need
# to be checked right?"): an extra lock may carry a `when` that reads the room's own answer (the same file the
# lock checks). The first layer settles what kind of answer it is; later layers apply only to that kind. A room
# that answers "no" is not asked to prove a quote it never gave.

def constraints_path(spec_path):
    """sealed_eval/room_01.json -> sealed_eval/room_01.constraints.json"""
    text = str(spec_path)
    return text[:-len('.json')] + '.constraints.json'


def _own_answer_condition(rule):
    """The rule's condition when it reads the very file the lock checks; None for an input condition or no condition."""
    cond = rule.get('when')
    return cond if cond and cond['path'] == rule['check']['path'] else None


def answer_branches(constraints):
    """The distinct answers the layered locks branch on, in first-seen order: [(path, key, equals), ...]."""
    seen, result = set(), []
    for rule in constraints or []:
        cond = _own_answer_condition(rule)
        if cond:
            mark = (cond['path'], cond['key'], canonical_json(cond['equals']))
            if mark not in seen:
                seen.add(mark)
                result.append((cond['path'], cond['key'], cond['equals']))
    return result


def _in_branch(rule, branch):
    cond = _own_answer_condition(rule)
    if cond is None:
        return True
    return branch is not None and (cond['path'], cond['key'], canonical_json(cond['equals'])) == (branch[0], branch[1], canonical_json(branch[2]))


def branch_of(rule):
    cond = _own_answer_condition(rule)
    return (cond['path'], cond['key'], cond['equals']) if cond else None


def _joint_text(raw, rules):
    """The main lock's sample for a text file, with what the extra locks on the same file ask for added to it."""
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        return raw
    for rule in rules:
        extra = rule['check']
        kind, expected = extra.get('kind'), extra.get('expected')
        if kind == 'contains_all':
            missing = [token for token in expected if token not in text]
            if missing:
                text = text.rstrip('\n') + '\n' + '\n'.join(missing) + '\n'
        elif kind == 'regex_match' and re.search(expected['pattern'], text) is None:
            text = text.rstrip('\n') + '\n' + expected['sample']
        elif kind == 'non_empty' and len(text.strip().encode('utf-8')) < expected:
            text = text.rstrip('\n') + '\n' + 'sample text ' * (expected // 12 + 1) + '\n'
    return text.encode('utf-8')


def _seat_picks(obj, v):
    """Make the joint sample's picks the stored ones, keeping any other fields another lock put on the items."""
    sample = _lock_samples('json_pieces_match_store', v)[0][v['key']]
    have = obj.get(v['key'])
    if not isinstance(have, list):
        have = obj[v['key']] = []
    del have[len(sample):]
    for position, pick in enumerate(sample):
        if position == len(have):
            have.append({})
        if not isinstance(have[position], dict):
            have[position] = {}
        have[position].update(pick)


def joint_fixture(check, constraints, branch=None):
    """A right sample for the main lock that also satisfies the extra locks on the same output.

    With layered locks there is one joint sample per answer: `branch` names the answer, and only the extra
    locks that apply to that answer are satisfied."""
    raw = fixture_bytes(check)
    rules = [rule for rule in constraints or [] if rule['check']['path'] == check['path'] and _in_branch(rule, branch)]
    if not rules and not (branch and branch[0] == check['path']):
        return raw
    try:
        obj = json.loads(raw)
    except ValueError:
        return _joint_text(raw, rules)
    if not isinstance(obj, dict):
        return _joint_text(raw, rules)
    if branch and branch[0] == check['path']:
        obj[branch[1]] = json.loads(json.dumps(branch[2]))
    mine = [rule['check'] for rule in rules]
    for extra in mine:
        if extra['kind'] == 'json_subset':
            obj.update(json.loads(json.dumps(extra['expected'])))
    for extra in mine:
        if extra['kind'] in ('json_subset', 'json_forbidden_keys', 'not_contains', 'contains_all', 'regex_match',
                             'non_empty', 'text_equals', 'numeric_equals', 'bytes_equal_input'):
            continue
        try:
            sample = json.loads(fixture_bytes(extra))
        except ValueError:
            continue
        if isinstance(sample, dict):
            for key, value in sample.items():
                have = obj.setdefault(key, value)
                # two locks on the same list of items: each item must carry the fields both ask for
                if have is not value and isinstance(have, list) and isinstance(value, list) and value and isinstance(value[0], dict):
                    if not have:
                        have.extend(json.loads(json.dumps(value)))
                    for item in have:
                        if isinstance(item, dict):
                            for field, filler in value[0].items():
                                item.setdefault(field, filler)
    for extra in ([check] if check['kind'] == 'json_pieces_match_store' else []) + mine:
        if extra['kind'] == 'json_pieces_match_store':
            _seat_picks(obj, extra['expected'])
    return json.dumps(obj).encode()


def broken_for_constraint(joint_raw, extra):
    """The joint sample, changed so that this one extra lock must stay shut."""
    kind, value = extra['kind'], extra['expected']
    try:
        obj = json.loads(joint_raw)
    except ValueError:
        obj = None
    if isinstance(obj, dict):
        if kind == 'json_required_keys':
            for key in value:
                obj.pop(key, None)
        elif kind == 'json_forbidden_keys':
            obj[value[0]] = 'WRONG_JSON_FIELD'
        elif kind == 'json_subset':
            for key in value:
                obj[key] = {'wrong': 'value'}
        elif kind == 'json_type_map':
            for key in value:
                obj[key] = None
        elif kind == 'not_contains':
            obj['gate_probe'] = value[0]
        elif kind == 'json_array_item_keys':
            obj[value['array_key']] = [{}]
        elif kind == 'json_line_ids_in_input':
            obj[value['key']] = ['L999']
        elif kind == 'json_pieces_match_store':
            # keep the answer and every other field; one pasted text (ids_only: one id) is off by one character
            picks = obj.get(value['key'])
            picks = [picks] if isinstance(picks, dict) else picks
            if not isinstance(picks, list) or not picks or not isinstance(picks[0], dict):
                return wrong_fixture_bytes(extra)
            field = value.get('id_key', 'id') if value.get('ids_only') else value.get('text_key', 'text')
            obj[value['key']] = [{**picks[0], field: _one_char_changed(str(picks[0].get(field, '')))}] + picks[1:]
        elif kind == 'json_values_in_input':
            # keep the answer and every other field; only the quoted value stops being in the input
            if 'key' in value:
                obj[value['key']] = ['value-not-in-the-input']
            else:
                rows = obj.get(value['array_key'])
                rows = rows if isinstance(rows, list) and rows else [{}]
                obj[value['array_key']] = [{**(row if isinstance(row, dict) else {}), value['value_key']: 'value-not-in-the-input'} for row in rows]
        else:
            return wrong_fixture_bytes(extra)
        return json.dumps(obj).encode()
    if kind == 'not_contains':
        return joint_raw + ('\n' + value[0] + '\n').encode()
    return wrong_fixture_bytes(extra)


def constraint_input_fixtures(constraints):
    """Inputs the extra locks need in the probe: a condition file for each input `when`, and any input a lock reads."""
    files = {}
    for rule in constraints or []:
        cond = rule.get('when')
        if cond and _own_answer_condition(rule) is None:
            current = json.loads(files.get(cond['path'], b'{}'))
            current[cond['key']] = cond['equals']
            files[cond['path']] = json.dumps(current).encode()
        for path, data in input_fixtures(rule['check']).items():
            files.setdefault(path, data)
    return files


def run_guard(spec_path, root):
    """What the sealed guard does: the main locks, then the extra locks if the room has any."""
    checks = json.loads(Path(spec_path).read_text())
    check_files(validate_checks(checks, [c['path'] for c in checks]), root)
    extra = Path(constraints_path(spec_path))
    if extra.is_file():
        bundle = json.loads(extra.read_text())
        validate_constraints(bundle['constraints'], bundle['outputs'], bundle['inputs'])
        check_constraints(bundle['constraints'], root)


if __name__ == '__main__':
    run_guard(sys.argv[1], Path.cwd())
    print('PASS independent declarative checks')
