# SPDX-License-Identifier: MIT OR Apache-2.0
# Copyright (c) 2026 agentIsekai
"""Tests for the lock library.

Run as a plain script:   python tests/test_locks.py      (prints the count; exits non-zero on any failure)
or with unittest:        python -m unittest              (from the repository root; no pytest needed)
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

if not __package__ and (Path(__file__).resolve().parent.parent / 'dungeonos_gates' / 'cli.py').is_file():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # plain script in a checkout, not installed

from dungeonos_gates import declarative_gates as G  # noqa: E402
from dungeonos_gates import make_piece_store as MPS  # noqa: E402

RESULTS = []


def check(name, condition, detail=''):
    RESULTS.append((name, bool(condition), detail))


def as_bytes(value):
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode('utf-8')
    return json.dumps(value).encode('utf-8')


def verdict(checks, files, *, lib=G, constraints=None):
    """(opened, message). `files` maps 'in/..' and 'out/..' paths to bytes, text or JSON-ready values."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for path, data in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(as_bytes(data))
        try:
            lib.check_files(checks, root)
            if constraints is not None:
                lib.check_constraints(constraints, root)
            return True, ''
        except (ValueError, OSError) as error:
            return False, str(error)


def opens(name, checks, files, **kw):
    ok, message = verdict(checks, files, **kw)
    check(name, ok, message)


def shut(name, checks, files, *, because=None, **kw):
    ok, message = verdict(checks, files, **kw)
    check(name, not ok and (because is None or because in message), f'opened={ok} message={message!r}')


def one(path, kind, expected):
    return [{'path': path, 'kind': kind, 'expected': expected}]


def raises(name, call, because):
    try:
        call()
    except ValueError as error:
        check(name, because in str(error), str(error))
    else:
        check(name, False, 'no error raised')


# ---------------------------------------------------------------------------------------------- strict reader
def test_strict_reader():
    load = G.strict_json_loads
    check('reader: good file', load('{"a": [1, 2.5, "x", null, true], "b": {"c": -3}}') == {'a': [1, 2.5, 'x', None, True], 'b': {'c': -3}})
    check('reader: good bytes', load(b'{"a": 1}\n') == {'a': 1})
    check('reader: bom tolerated', load(b'\xef\xbb\xbf{"a": 1}') == {'a': 1})
    raises('reader: bom refused when told', lambda: load(b'\xef\xbb\xbf{"a": 1}', allow_bom=False), 'byte-order mark')
    raises('reader: duplicate key', lambda: load('{"x": 0, "x": 1}'), 'duplicate key: "x"')
    raises('reader: nested duplicate key', lambda: load('{"a": [{"k": 1, "k": 1}]}'), 'duplicate key: "k"')
    for constant in ('NaN', 'Infinity', '-Infinity'):
        raises('reader: ' + constant, lambda c=constant: load('{"n": ' + c + '}'), 'non-finite')
    raises('reader: float out of range', lambda: load('{"n": 1e999}'), 'non-finite')
    check('reader: depth 64 ok', isinstance(load('[' * 64 + ']' * 64), list))
    raises('reader: depth 65', lambda: load('[' * 65 + ']' * 65), 'nested deeper than 64')
    raises('reader: depth 65 mixed', lambda: load('{"a":' * 65 + '1' + '}' * 65), 'nested deeper than 64')
    raises('reader: depth 100000', lambda: load('[' * 100000 + ']' * 100000), 'nested deeper than 64')
    check('reader: brackets in strings do not count', load(json.dumps({'t': '[' * 500})) == {'t': '[' * 500})
    raises('reader: trailing prose', lambda: load('{"a": 1} thanks'), '')
    raises('reader: not utf-8', lambda: load(b'\xff\xfe{\x00}\x00'), 'not valid UTF-8')
    # through the locks
    shut('strict: json_equals duplicate key', one('out/a.json', 'json_equals', {'x': 1}), {'out/a.json': b'{"x":0,"x":1}'}, because='duplicate key')
    shut('strict: json_required_keys duplicate key', one('out/a.json', 'json_required_keys', ['x']), {'out/a.json': b'{"x":0,"x":1}'}, because='duplicate key')
    shut('strict: json_type_map NaN', one('out/a.json', 'json_type_map', {'n': 'number'}), {'out/a.json': b'{"n": NaN}'}, because='non-finite')
    shut('strict: input file duplicate key', one('out/a.json', 'json_counted_array_matches_input', {'input': 'in/s.json', 'array_key': 'rows', 'count_key': 'n'}),
         {'out/a.json': {'rows': [1], 'n': 1}, 'in/s.json': b'{"rows":[2],"rows":[1]}'}, because='duplicate key')
    shut('strict: deep output', one('out/a.json', 'json_required_keys', ['x']), {'out/a.json': '{"x":' + '[' * 70 + ']' * 70 + '}'}, because='nested deeper')


# ---------------------------------------------------------------------------------------------- tidy
def test_tidy():
    tidy = G.tidy_json_bytes
    body = b'{"answer": "yes"}'
    check('tidy: plain unchanged', tidy(body) == body)
    check('tidy: bom', tidy(b'\xef\xbb\xbf' + body) == body)
    check('tidy: json fence', tidy(b'```json\n' + body + b'\n```\n') == body)
    check('tidy: bare fence', tidy(b'```\n' + body + b'\n```') == body)
    check('tidy: bom + fence + crlf', tidy(b'\xef\xbb\xbf```JSON\r\n' + body + b'\r\n```\r\n') == body)
    prose = b'```json\n' + body + b'\n```\nHope that helps!'
    check('tidy: fence with trailing prose is NOT stripped', tidy(prose) == prose)
    lead = b'Here it is:\n```json\n' + body + b'\n```'
    check('tidy: fence with leading prose is NOT stripped', tidy(lead) == lead)
    two = b'```json\n{"a":1}\n```\n```json\n{"b":2}\n```'
    check('tidy: two fences are NOT stripped', tidy(two) == two)
    nested = b'```\n```json\n' + body + b'\n```\n```'
    check('tidy: only one fence, never two', tidy(nested) == nested)
    other = b'```python\n' + body + b'\n```'
    check('tidy: fence of another language is NOT stripped', tidy(other) == other)
    check('tidy: idempotent', tidy(tidy(b'\xef\xbb\xbf```json\n' + body + b'\n```')) == body)

    keys = one('out/a.json', 'json_required_keys', ['answer'])
    opens('tidy lock: bom', keys, {'out/a.json': b'\xef\xbb\xbf' + body})
    opens('tidy lock: fence', keys, {'out/a.json': b'```json\n' + body + b'\n```\n'})
    shut('tidy lock: fence with trailing prose', keys, {'out/a.json': prose})
    opens('tidy lock: fence, input-comparing lock', one('out/a.json', 'json_line_ids_in_input', {'input': 'in/l.txt', 'key': 'ids'}),
          {'out/a.json': b'```json\n{"ids": ["C1"]}\n```', 'in/l.txt': 'C1: a line\n'})

    # byte-exact locks are not tidied
    shut('no tidy: text_equals with bom', one('out/a.txt', 'text_equals', 'abc'), {'out/a.txt': b'\xef\xbb\xbfabc'})
    shut('no tidy: text_equals with fence', one('out/a.txt', 'text_equals', 'abc'), {'out/a.txt': b'```\nabc\n```'})
    opens('no tidy: text_equals exact', one('out/a.txt', 'text_equals', 'abc'), {'out/a.txt': b'abc'})
    shut('no tidy: bytes_equal_input with bom', one('out/a.json', 'bytes_equal_input', {'input': 'in/a.json'}),
         {'out/a.json': b'\xef\xbb\xbf' + body, 'in/a.json': body})
    shut('no tidy: bytes_equal_input with fence', one('out/a.json', 'bytes_equal_input', {'input': 'in/a.json'}),
         {'out/a.json': b'```json\n' + body + b'\n```', 'in/a.json': body})

    # json_one_of
    yes_no = one('out/a.json', 'json_one_of', {'key': 'answer', 'allowed': ['yes', 'no']})
    opens('one_of: exact', yes_no, {'out/a.json': {'answer': 'yes'}})
    opens('one_of: case', yes_no, {'out/a.json': {'answer': 'Yes'}})
    opens('one_of: whitespace', yes_no, {'out/a.json': {'answer': '  NO \n'}})
    shut('one_of: synonym', yes_no, {'out/a.json': {'answer': 'yep'}})
    shut('one_of: inner difference', yes_no, {'out/a.json': {'answer': 'y es'}})
    shut('one_of: not a string', yes_no, {'out/a.json': {'answer': True}})
    shut('one_of: missing', yes_no, {'out/a.json': {}})
    twins = one('out/a.json', 'json_one_of', {'key': 'answer', 'allowed': ['Yes', 'YES', 'no']})
    shut('one_of: ambiguous case mapping refused', twins, {'out/a.json': {'answer': 'yes'}})
    opens('one_of: exact still opens beside a twin', twins, {'out/a.json': {'answer': 'YES'}})
    opens('one_of: unambiguous beside twins', twins, {'out/a.json': {'answer': 'No '}})
    check('tidy_one_of: maps to the allowed spelling', G.tidy_one_of(' YES ', ['yes', 'no']) == 'yes')
    check('tidy_one_of: ambiguous is None', G.tidy_one_of('yes', ['Yes', 'YES']) is None)

    # a layered lock must not be skipped by an answer the first layer tidied
    layered = [{'id': 'quote-when-yes', 'when': {'path': 'out/a.json', 'key': 'answer', 'equals': 'yes'},
                'check': {'path': 'out/a.json', 'kind': 'json_values_in_input', 'expected': {'input': 'in/s.txt', 'key': 'quotes'}}}]
    files = {'in/s.txt': 'the stored sentence\n'}
    opens('layered: yes with real quote', yes_no, {**files, 'out/a.json': {'answer': 'yes', 'quotes': ['stored sentence']}}, constraints=layered)
    shut('layered: "Yes " cannot skip the yes layer', yes_no, {**files, 'out/a.json': {'answer': 'Yes ', 'quotes': ['made up']}}, constraints=layered, because='quote-when-yes')
    opens('layered: "No" skips the yes layer', yes_no, {**files, 'out/a.json': {'answer': 'No'}}, constraints=layered)
    opens('layered: fenced answer, condition reads past the fence', yes_no,
          {**files, 'out/a.json': b'```json\n{"answer": "yes", "quotes": ["stored sentence"]}\n```'}, constraints=layered)


# ---------------------------------------------------------------------------------------------- pieces lock
SOURCE = 'First stored line.\n\n  Second line, with "quotes" and an é.\nThird line.\n'.encode('utf-8')
STORE = MPS.make_store(SOURCE)
PIECES = {'store': 'in/store.json', 'key': 'picks', 'id_key': 'id', 'text_key': 'text', 'min': 1, 'max': 2}
PIECES_SRC = {**PIECES, 'source': 'in/source.txt'}


def pick(n, text=None):
    piece = STORE['pieces'][n - 1]
    return {'id': piece['id'], 'text': piece['text'] if text is None else text}


def pieces_files(output, store=None, source=SOURCE):
    return {'out/a.json': output, 'in/store.json': STORE if store is None else store, 'in/source.txt': source}


def test_pieces_lock():
    lock = one('out/a.json', 'json_pieces_match_store', PIECES)
    lock_src = one('out/a.json', 'json_pieces_match_store', PIECES_SRC)
    check('pieces: kind is registered everywhere', 'json_pieces_match_store' in G._GATE_KINDS
          and 'json_pieces_match_store' in G._INPUT_EVALUATORS and 'json_pieces_match_store' in G._EXPECTED_VALIDATORS
          and 'json_pieces_match_store' not in G._TIDY_JSON_KINDS)
    opens('pieces: right pick', lock, pieces_files({'picks': [pick(2)]}))
    opens('pieces: right pick with source', lock_src, pieces_files({'picks': [pick(1), pick(3)]}))
    opens('pieces: single pick as an object', lock, pieces_files({'picks': pick(1)}))
    opens('pieces: extra fields on a pick are fine', lock, pieces_files({'picks': [{**pick(1), 'why': 'relevant'}]}))
    text = STORE['pieces'][1]['text']
    shut('pieces: one character changed', lock, pieces_files({'picks': [pick(2, text[:-1] + '!')]}), because='byte for byte')
    shut('pieces: case changed', lock, pieces_files({'picks': [pick(2, text.upper())]}), because='byte for byte')
    shut('pieces: trailing space added', lock, pieces_files({'picks': [pick(2, text + ' ')]}), because='byte for byte')
    shut('pieces: text of another piece', lock, pieces_files({'picks': [pick(2, STORE['pieces'][0]['text'])]}), because='byte for byte')
    shut('pieces: text missing', lock, pieces_files({'picks': [{'id': 'N1'}]}), because='byte for byte')
    shut('pieces: id not in store', lock, pieces_files({'picks': [{'id': 'N99', 'text': text}]}), because='not in the store')
    shut('pieces: duplicate id', lock, pieces_files({'picks': [pick(1), pick(1)]}), because='used twice')
    shut('pieces: too many', lock, pieces_files({'picks': [pick(1), pick(2), pick(3)]}), because='outside 1..2')
    shut('pieces: too few', lock, pieces_files({'picks': []}), because='outside 1..2')
    shut('pieces: picks field missing', lock, pieces_files({'other': []}), because='missing')
    shut('pieces: pick is a bare string', lock, pieces_files({'picks': ['N1']}), because='not in the store')
    opens('pieces: min 0 allows none', one('out/a.json', 'json_pieces_match_store', {**PIECES, 'min': 0}), pieces_files({'picks': []}))
    shut('pieces: output is not tidied (fence)', lock, pieces_files(b'```json\n' + json.dumps({'picks': [pick(2)]}).encode() + b'\n```'))
    shut('pieces: output is not tidied (bom)', lock, pieces_files(b'\xef\xbb\xbf' + json.dumps({'picks': [pick(2)]}).encode()), because='byte-order mark')
    shut('pieces: duplicate key in output', lock, pieces_files(b'{"picks": [], "picks": [' + json.dumps(pick(1)).encode() + b']}'), because='duplicate key')

    bad_piece = json.loads(json.dumps(STORE))
    bad_piece['pieces'][1]['text'] = text + '.'
    shut('pieces: store piece sha256 does not match its text', lock, pieces_files({'picks': [pick(1)]}, store=bad_piece), because='does not match its own text')
    forged = json.loads(json.dumps(bad_piece))
    forged['pieces'][1]['sha256'] = hashlib.sha256(forged['pieces'][1]['text'].encode('utf-8')).hexdigest()
    opens('pieces: a re-fingerprinted store passes when no source is named', lock, pieces_files({'picks': [pick(1)]}, store=forged))
    shut('pieces: ...but not when the source is named (piece not in source)', lock_src, pieces_files({'picks': [pick(1)]}, store=forged), because='does not occur in the source')
    shut('pieces: source_sha256 mismatch', lock_src, pieces_files({'picks': [pick(1)]}, source=SOURCE + b'one more line\n'), because='source_sha256 differs')
    no_stamp = {'pieces': STORE['pieces']}
    shut('pieces: store without source_sha256', lock, pieces_files({'picks': [pick(1)]}, store=no_stamp), because='source_sha256')
    twice = {**STORE, 'pieces': STORE['pieces'] + [STORE['pieces'][0]]}
    shut('pieces: store repeats an id', lock, pieces_files({'picks': [pick(1)]}, store=twice), because='repeats id')
    dup_store = b'{"source_sha256": "' + STORE['source_sha256'].encode() + b'", "pieces": [], "pieces": ' + json.dumps(STORE['pieces']).encode() + b'}'
    shut('pieces: store read with the strict reader', lock, pieces_files({'picks': [pick(1)]}, store=dup_store), because='duplicate key')
    shut('pieces: empty store', lock, pieces_files({'picks': [pick(1)]}, store={**STORE, 'pieces': []}), because='no pieces')

    ids_only = one('out/a.json', 'json_pieces_match_store', {**PIECES, 'ids_only': True})
    opens('ids_only: ids without text', ids_only, pieces_files({'picks': [{'id': 'N1'}, {'id': 'N3'}]}))
    shut('ids_only: unknown id', ids_only, pieces_files({'picks': [{'id': 'N9'}]}), because='not in the store')
    shut('ids_only: duplicate id', ids_only, pieces_files({'picks': [{'id': 'N1'}, {'id': 'N1'}]}), because='used twice')
    shut('ids_only: count', ids_only, pieces_files({'picks': [{'id': 'N1'}, {'id': 'N2'}, {'id': 'N3'}]}), because='outside')
    shut('ids_only: store must still be sound', ids_only, pieces_files({'picks': [{'id': 'N1'}]}, store=bad_piece), because='does not match its own text')
    custom = one('out/a.json', 'json_pieces_match_store', {'store': 'in/store.json', 'key': 'chosen', 'id_key': 'ref', 'text_key': 'quote'})
    opens('pieces: custom key names', custom, pieces_files({'chosen': [{'ref': 'N3', 'quote': STORE['pieces'][2]['text']}]}))

    # validation of `expected`
    def invalid(name, expected, outputs=('out/a.json',), inputs=None):
        raises('pieces validate: ' + name, lambda: G.validate_checks(one('out/a.json', 'json_pieces_match_store', expected), list(outputs), inputs=inputs), '')
    invalid('store required', {'key': 'picks'})
    invalid('key required', {'store': 'in/store.json'})
    invalid('unknown setting', {**PIECES, 'trim': True})
    invalid('min above max', {**PIECES, 'min': 3, 'max': 2})
    invalid('max zero', {**PIECES, 'min': 0, 'max': 0})
    invalid('unsafe store path', {**PIECES, 'store': '../store.json'})
    invalid('ids_only not boolean', {**PIECES, 'ids_only': 'yes'})
    invalid('same id and text key', {**PIECES, 'text_key': 'id'})
    invalid('store overlaps an output', {**PIECES, 'store': 'out/a.json'})
    invalid('source same as store', {**PIECES, 'source': 'in/store.json'})
    invalid('store not a declared input', PIECES, inputs=['in/other.json'])
    invalid('source not a declared input', PIECES_SRC, inputs=['in/store.json'])
    check('pieces validate: good', G.validate_checks(one('out/a.json', 'json_pieces_match_store', PIECES_SRC), ['out/a.json'], inputs=['in/store.json', 'in/source.txt']))


def test_make_store():
    check('make_store: ids in order, empty lines skipped', [p['id'] for p in STORE['pieces']] == ['N1', 'N2', 'N3'])
    check('make_store: source fingerprint', STORE['source_sha256'] == hashlib.sha256(SOURCE).hexdigest())
    check('make_store: piece fingerprints', all(p['sha256'] == hashlib.sha256(p['text'].encode('utf-8')).hexdigest() for p in STORE['pieces']))
    check('make_store: every piece occurs in the source', all(p['text'].encode('utf-8') in SOURCE for p in STORE['pieces']))
    source = b'One. Two is here! Three?\r\n\r\nFour without an end\r\n'
    sentences = MPS.make_store(source, mode='sentences')
    check('make_store: sentences', [p['text'] for p in sentences['pieces']] == ['One.', 'Two is here!', 'Three?', 'Four without an end'])
    check('make_store: sentences occur in the source', all(p['text'].encode() in source for p in sentences['pieces']))
    raises('make_store: unknown mode', lambda: MPS.make_store(b'x', mode='words'), 'mode')
    lock = one('out/a.json', 'json_pieces_match_store', {'store': 'in/store.json', 'key': 'picks', 'source': 'in/source.txt'})
    opens('make_store: its store passes the lock with the source', lock,
          {'out/a.json': {'picks': [{'id': 'N2', 'text': 'Two is here!'}]}, 'in/store.json': sentences, 'in/source.txt': source})


# ---------------------------------------------------------------------------------------------- self-test samples
def test_samples():
    variants = {
        'default': {'store': 'in/store.json', 'key': 'picks'},
        'min3': {'store': 'in/store.json', 'key': 'picks', 'min': 3, 'max': 5},
        'min0': {'store': 'in/store.json', 'key': 'picks', 'min': 0, 'max': 1},
        'source': {'store': 'in/store.json', 'key': 'picks', 'source': 'in/source.txt'},
        'ids_only': {'store': 'in/store.json', 'key': 'picks', 'ids_only': True},
        'custom keys': {'store': 'in/store.json', 'key': 'chosen', 'id_key': 'ref', 'text_key': 'quote', 'source': 'in/source.txt'},
    }
    for name, expected in variants.items():
        lock = {'path': 'out/a.json', 'kind': 'json_pieces_match_store', 'expected': expected}
        right, wrong = G.fixture_bytes(lock), G.wrong_fixture_bytes(lock)
        inputs = G.input_fixtures(lock)
        first = G.input_fixture(lock)
        check(f'samples[{name}]: input_fixture is the store', first is not None and first[0] == 'in/store.json' and inputs['in/store.json'] == first[1])
        check(f'samples[{name}]: input_fixtures covers every input the lock reads', set(inputs) == set(G._input_refs(lock['kind'], expected)))
        opens(f'samples[{name}]: right sample opens', [lock], {**inputs, 'out/a.json': right})
        shut(f'samples[{name}]: wrong sample stays shut', [lock], {**inputs, 'out/a.json': wrong})
        shut(f'samples[{name}]: right sample on the altered store stays shut', [lock],
             {**inputs, 'in/store.json': G.wrong_input_bytes(lock, first[1]), 'out/a.json': right})
        if not expected.get('ids_only'):
            a, b = json.loads(right), json.loads(wrong)
            key, tk, ik = expected['key'], expected.get('text_key', 'text'), expected.get('id_key', 'id')
            diff = sum(x != y for x, y in zip(a[key][0][tk], b[key][0][tk]))
            check(f'samples[{name}]: wrong sample is the same id with one character changed',
                  a[key][0][ik] == b[key][0][ik] and len(a[key][0][tk]) == len(b[key][0][tk]) and diff == 1)

    # as an extra lock beside another main lock on the same list
    main = {'path': 'out/a.json', 'kind': 'json_array_item_keys', 'expected': {'array_key': 'picks', 'required_keys': ['id', 'text', 'why']}}
    extra = {'path': 'out/a.json', 'kind': 'json_pieces_match_store', 'expected': variants['source']}
    rules = [{'id': 'picks-are-stored', 'check': extra}]
    G.validate_constraints(rules, ['out/a.json'], ['in/store.json', 'in/source.txt'])
    joint = G.joint_fixture(main, rules)
    files = G.constraint_input_fixtures(rules)
    check('joint: constraint inputs include store and source', set(files) == {'in/store.json', 'in/source.txt'})
    opens('joint: joint sample opens main and extra lock', [main], {**files, 'out/a.json': joint}, constraints=rules)
    broken = G.broken_for_constraint(joint, extra)
    opens('joint: broken sample still opens the main lock', [main], {**files, 'out/a.json': broken})
    shut('joint: broken sample shuts the extra lock', [main], {**files, 'out/a.json': broken}, constraints=rules, because='picks-are-stored')
    check('joint: broken sample keeps the other fields', 'why' in json.loads(broken)['picks'][0])

    # layered: one_of main, pieces only when the answer is yes
    main = {'path': 'out/a.json', 'kind': 'json_one_of', 'expected': {'key': 'answer', 'allowed': ['yes', 'no']}}
    rules = [{'id': 'quote-when-yes', 'when': {'path': 'out/a.json', 'key': 'answer', 'equals': 'yes'}, 'check': {**extra, 'expected': variants['default']}}]
    files = G.constraint_input_fixtures(rules)
    for branch in G.answer_branches(rules):
        joint = G.joint_fixture(main, rules, branch)
        opens('layered pieces: joint sample for the yes answer opens', [main], {**files, 'out/a.json': joint}, constraints=rules)
        shut('layered pieces: broken sample stays shut', [main], {**files, 'out/a.json': G.broken_for_constraint(joint, rules[0]['check'])}, constraints=rules)
    opens('layered pieces: "no" needs no picks', [main], {**files, 'out/a.json': {'answer': 'no'}}, constraints=rules)

    # every older lock opens on its own right sample and stays shut on its wrong sample and altered input
    older = {
        'json_type_map': {'a': 'string', 'n': 'number'},
        'json_line_ids_in_input': {'input': 'in/x.txt', 'key': 'ids'},
        'csv_cells_in_input': {'input': 'in/x.txt'},
        'csv_table': {'min_rows': 2},
        'text_has_lines_of_input': {'input': 'in/x.txt'},
        'json_one_of': {'key': 'answer', 'allowed': ['yes', 'no']},
        'json_values_in_input': {'input': 'in/x.json', 'key': 'quotes'},
        'json_ref_integrity': {'array_key': 'nodes', 'id_key': 'id', 'refs_key': 'refs'},
        'json_recompute_check': {'op': 'sum_field', 'array_key': 'rows', 'field_key': 'amount', 'result_key': 'total'},
        'json_distinct_origins': {'array_key': 'sources', 'origin_key': 'origin', 'min_distinct': 2},
        'json_scope_parity': {'summary_key': 'summary', 'source_key': 'source', 'qualifiers': ['only', 'draft']},
        'json_effective_date_check': {'array_key': 'rules', 'event_date_key': 'event', 'effective_key': 'effective'},
        'json_authority_weight': {'array_key': 'authorities', 'target_forum_key': 'forum'},
        'json_reconcile_records': {'input': 'in/x.json', 'array_key': 'rows', 'id_key': 'id', 'amount_key': 'amount'},
        'json_approval_binding': {'preparer_key': 'p', 'approver_key': 'a', 'payload_key': 'payload', 'digest_key': 'digest'},
        'json_custody_reconcile': {'input': 'in/x.json', 'array_key': 'items', 'id_key': 'id', 'status_key': 'status', 'allowed_omission_statuses': ['lost']},
        'json_version_lineage': {'array_key': 'versions', 'id_key': 'id', 'work_key': 'work', 'revision_key': 'rev', 'copy_key': 'copy', 'date_key': 'date'},
        'json_certainty_and_access': {'claims_key': 'claims', 'source_certainty_key': 'sc', 'label_certainty_key': 'lc', 'restricted_ids_key': 'restricted', 'routes_key': 'routes', 'authorized_routes': ['legal']},
        'json_counted_array_matches_input': {'input': 'in/x.json', 'array_key': 'rows', 'count_key': 'n'},
        'bytes_equal_input': {'input': 'in/x.bin'},
        'json_equals': {'a': [1, 'two']},
        'contains_all': ['alpha', 'beta'],
        'not_contains': ['forbidden'],
        'regex_match': {'pattern': '^ok [0-9]+$', 'sample': 'ok 12'},
        'json_required_keys': ['a', 'b'],
        'json_forbidden_keys': ['secret'],
        'json_subset': {'a': 1},
        'non_empty': 10,
        'json_array_item_keys': {'array_key': 'findings', 'required_keys': ['issue', 'evidence', 'criterion'], 'min_items': 0},
    }
    for kind, expected in older.items():
        path = 'out/a.' + ('json' if kind.startswith('json') else 'txt')
        lock = {'path': path, 'kind': kind, 'expected': expected}
        source = G.input_fixture(lock)
        files = {source[0]: source[1]} if source else {}
        opens(f'older samples[{kind}]: right sample opens', [lock], {**files, path: G.fixture_bytes(lock)})
        shut(f'older samples[{kind}]: wrong sample stays shut', [lock], {**files, path: G.wrong_fixture_bytes(lock)})
        if source:
            shut(f'older samples[{kind}]: altered input stays shut', [lock], {source[0]: G.wrong_input_bytes(lock, source[1]), path: G.fixture_bytes(lock)})
    missing = sorted(G._GATE_KINDS - set(older) - {'json_pieces_match_store', 'text_equals', 'numeric_equals'})
    check('older samples: every kind covered here or in the regression cases', not missing, str(missing))


# ---------------------------------------------------------------------------------------------- regression
def test_regression():
    """Simple right and wrong cases for the older kinds: each gives the verdict expected."""
    cases = [
        ('text_equals', 'out/a.txt', 'hello\nworld', {}, b'hello\r\nworld', b'hello\nworld\n'),
        ('numeric_equals', 'out/a.txt', '1', {}, b' 1.0\n', b'2'),
        ('json_equals', 'out/a.json', {'a': 1, 'b': [1, 2]}, {}, b'{"b": [1, 2],\n "a": 1}', b'{"a": 1.0, "b": [1, 2]}'),
        ('contains_all', 'out/a.txt', ['alpha', 'beta'], {}, b'beta then alpha', b'alpha only'),
        ('not_contains', 'out/a.txt', ['secret'], {}, b'all clear', b'a secret'),
        ('regex_match', 'out/a.txt', {'pattern': 'total: [0-9]+', 'sample': 'total: 5'}, {}, b'the total: 42', b'no number'),
        ('json_required_keys', 'out/a.json', ['a'], {}, b'{"a": null}', b'{"b": 1}'),
        ('json_forbidden_keys', 'out/a.json', ['a'], {}, b'{"b": 1}', b'{"a": 1}'),
        ('json_subset', 'out/a.json', {'a': 1}, {}, b'{"a": 1, "z": 2}', b'{"a": 2}'),
        ('non_empty', 'out/a.txt', 5, {}, b'  12345 ', b'  1234 '),
        ('bytes_equal_input', 'out/a.bin', {'input': 'in/a.bin'}, {'in/a.bin': b'x\r\ny'}, b'x\r\ny', b'x\ny'),
        ('json_array_item_keys', 'out/a.json', {'array_key': 'f', 'required_keys': ['issue'], 'min_items': 0}, {}, b'{"f": []}', b'{"f": [{"other": 1}]}'),
        ('json_type_map', 'out/a.json', {'n': 'integer'}, {}, b'{"n": 3}', b'{"n": true}'),
        ('json_values_in_input', 'out/a.json', {'input': 'in/s.txt', 'key': 'q'}, {'in/s.txt': 'The quick brown fox.'}, b'{"q": ["quick brown"]}', b'{"q": ["Quick brown"]}'),
        ('json_line_ids_in_input', 'out/a.json', {'input': 'in/s.txt', 'key': 'ids', 'max': 2}, {'in/s.txt': 'C1: one\nC2: two\nC3: three\n'}, b'{"ids": ["C1", "C3"]}', b'{"ids": ["C1", "C1"]}'),
        ('json_counted_array_matches_input', 'out/a.json', {'input': 'in/s.json', 'array_key': 'rows', 'count_key': 'n'}, {'in/s.json': b'{"rows": [{"id": 1}, {"id": 2}]}'},
         b'{"rows": [{"id": 1}, {"id": 2}], "n": 2}', b'{"rows": [{"id": 2}, {"id": 1}], "n": 2}'),
        ('json_reconcile_records', 'out/a.json', {'input': 'in/s.json', 'array_key': 'rows', 'id_key': 'id', 'amount_key': 'amt'}, {'in/s.json': b'{"rows": [{"id": "a", "amt": "10.00"}]}'},
         b'{"rows": [{"id": "a", "amt": 10}]}', b'{"rows": [{"id": "a", "amt": 11}]}'),
        ('text_has_lines_of_input', 'out/a.txt', {'input': 'in/s.txt'}, {'in/s.txt': 'Alpha\nBeta\n'}, b'beta and ALPHA', b'alpha only'),
        ('csv_table', 'out/a.csv', {'min_rows': 1, 'filled': True}, {}, b'name,note\nA,b\n', b'name,note\nA,\n'),
        ('csv_cells_in_input', 'out/a.csv', {'input': 'in/s.txt'}, {'in/s.txt': 'Alpha is big.'}, b'name,note\nAlpha,is  BIG\n', b'name,note\nAlpha,is small\n'),
        ('json_recompute_check', 'out/a.json', {'op': 'pct_change', 'old_key': 'o', 'new_key': 'n', 'result_key': 'r'}, {}, b'{"o": 100, "n": 110, "r": 10}', b'{"o": 100, "n": 110, "r": 11}'),
        ('json_distinct_origins', 'out/a.json', {'array_key': 's', 'origin_key': 'o', 'min_distinct': 2}, {}, b'{"s": [{"o": "a"}, {"o": "b"}]}', b'{"s": [{"o": "a"}, {"o": " A "}]}'),
        ('json_one_of', 'out/a.json', {'key': 'answer', 'allowed': ['yes', 'no']}, {}, b'{"answer": "no"}', b'{"answer": "maybe"}'),
    ]
    for kind, path, expected, inputs, right, wrong in cases:
        lock = one(path, kind, expected)
        opens(f'regression[{kind}]: right case opens', lock, {**inputs, path: right})
        shut(f'regression[{kind}]: wrong case stays shut', lock, {**inputs, path: wrong})
    # an extra lock with a `when` on exact answers
    rules = [{'id': 'needs-b', 'when': {'path': 'out/a.json', 'key': 'answer', 'equals': 'yes'},
              'check': {'path': 'out/a.json', 'kind': 'json_required_keys', 'expected': ['b']}}]
    main = one('out/a.json', 'json_required_keys', ['answer'])
    check('regression[constraints]: yes without b is shut', not verdict(main, {'out/a.json': {'answer': 'yes'}}, constraints=rules)[0])
    check('regression[constraints]: yes with b opens', verdict(main, {'out/a.json': {'answer': 'yes', 'b': 1}}, constraints=rules)[0])
    check('regression[constraints]: no opens', verdict(main, {'out/a.json': {'answer': 'no'}}, constraints=rules)[0])
    # a `when` on a text answer reads it the way json_one_of does
    check('regression[constraints]: "Yes" without b is shut', not verdict(main, {'out/a.json': {'answer': 'Yes'}}, constraints=rules)[0])


# ---------------------------------------------------------------------------------------------- not in this release
def test_left_out():
    """The diagram lock needs DungeonOS engine files, so this release refuses its kind instead of crashing."""
    lock = one('out/d.html', 'archify_html_matches_spec', {'input': 'in/spec.json'})
    check('left out: the diagram lock is not a known kind', 'archify_html_matches_spec' not in G._GATE_KINDS)
    raises('left out: validate_checks refuses the diagram lock', lambda: G.validate_checks(lock, ['out/d.html']), 'Unknown output or gate kind')
    shut('left out: check_files refuses the diagram lock', lock, {'out/d.html': b'<html></html>', 'in/spec.json': b'{}'}, because='Unknown output or gate kind')


# ---------------------------------------------------------------------------------------------- as a single file
def test_guard_process():
    """python -I guards/room_01.py sealed_eval/room_01.json, with the library copied as a single file."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for folder in ('guards', 'sealed_eval', 'in', 'out'):
            (root / folder).mkdir()
        (root / 'guards' / 'room_01.py').write_bytes(Path(G.__file__).read_bytes())
        spec = one('out/a.json', 'json_one_of', {'key': 'answer', 'allowed': ['yes', 'no']})
        (root / 'sealed_eval' / 'room_01.json').write_bytes(json.dumps(spec).encode())
        rules = [{'id': 'picks-are-stored', 'when': {'path': 'out/a.json', 'key': 'answer', 'equals': 'yes'},
                  'check': {'path': 'out/a.json', 'kind': 'json_pieces_match_store', 'expected': PIECES_SRC}}]
        bundle = {'constraints': rules, 'outputs': ['out/a.json'], 'inputs': ['in/store.json', 'in/source.txt']}
        (root / 'sealed_eval' / 'room_01.constraints.json').write_bytes(json.dumps(bundle).encode())
        (root / 'in' / 'store.json').write_bytes(json.dumps(STORE).encode())
        (root / 'in' / 'source.txt').write_bytes(SOURCE)

        def run(output):
            (root / 'out' / 'a.json').write_bytes(as_bytes(output))
            return subprocess.run([sys.executable, '-I', 'guards/room_01.py', 'sealed_eval/room_01.json'], cwd=root, capture_output=True, text=True)

        done = run({'answer': 'yes', 'picks': [pick(1), pick(3)]})
        check('guard process: right answer exits 0', done.returncode == 0 and 'PASS' in done.stdout, done.stderr[-300:])
        done = run({'answer': 'yes', 'picks': [pick(1, 'First stored line!')]})
        check('guard process: changed quote exits non-zero with the reason', done.returncode != 0 and 'byte for byte' in done.stderr, done.stderr[-300:])
        done = run({'answer': 'no'})
        check('guard process: "no" exits 0', done.returncode == 0, done.stderr[-300:])
        done = run(b'{"answer": "no", "answer": "yes"}')
        check('guard process: duplicate key exits non-zero', done.returncode != 0 and 'duplicate key' in done.stderr, done.stderr[-300:])
    sample = one('out/findings.json', 'json_array_item_keys', {'array_key': 'findings', 'required_keys': ['issue', 'evidence', 'criterion'], 'min_items': 0})
    opens('guard: a findings spec opens on an empty findings list', sample, {'out/findings.json': {'findings': []}})
    opens('guard: a findings spec opens on a fenced answer', sample, {'out/findings.json': b'```json\n{"findings": []}\n```\n'})


GROUPS = (test_strict_reader, test_tidy, test_pieces_lock, test_make_store, test_samples, test_regression,
          test_left_out, test_guard_process)


def run_group(test):
    """Run one group; return its (name, detail) failures. A crash in a group is a failure, not a silent stop."""
    start = len(RESULTS)
    try:
        test()
    except Exception as error:
        import traceback
        check(test.__name__ + ': crashed', False, ''.join(traceback.format_exception(error))[-1500:])
    return [(name, detail) for name, ok, detail in RESULTS[start:] if not ok]


def main():
    RESULTS.clear()
    failed = [failure for test in GROUPS for failure in run_group(test)]
    for name, detail in failed:
        print('FAIL', name, '|', detail)
    print(f'{len(RESULTS) - len(failed)} passed, {len(failed)} failed, {len(RESULTS)} checks')
    return 1 if failed else 0


class LockChecks(unittest.TestCase):
    """The same groups for `python -m unittest`: one test per group, failing with every check that failed."""


def _as_unittest(group):
    def method(self):
        failed = run_group(group)
        self.assertEqual(failed, [], f'{len(failed)} check(s) failed in {group.__name__}')
    return method


for _group in GROUPS:
    setattr(LockChecks, _group.__name__, _as_unittest(_group))


if __name__ == '__main__':
    sys.exit(main())
