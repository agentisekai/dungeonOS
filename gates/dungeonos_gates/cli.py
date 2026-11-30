# SPDX-License-Identifier: MIT OR Apache-2.0
# Copyright (c) 2026 agentIsekai
"""Command line around the lock library. It adds no lock logic: every verdict comes from declarative_gates.

    dungeonos-gates store SOURCE [--by line|sentence] [--out STORE] [--list]
    dungeonos-gates quotes ANSWER.json --store STORE.json --source SOURCE
    dungeonos-gates check SPEC.json --root FOLDER
    dungeonos-gates kinds

Exit code 0 = PASS, 1 = REFUSED (the reason is printed), 2 = the command itself was wrong.
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from . import declarative_gates as gates
from .make_piece_store import make_store

LOCK_KINDS = tuple(sorted(gates._GATE_KINDS))
_MODES = {'line': 'lines', 'sentence': 'sentences'}


def _reason(error) -> str:
    """The lock's own message; for anything that is not a lock refusal, the error type in front."""
    text = str(error) or type(error).__name__
    return text if type(error) is ValueError else f'{type(error).__name__}: {text}'


def cut_store(source, out=None, by='line'):
    """Cut SOURCE into pieces and write the store. Returns (store path, store)."""
    source = Path(source)
    store = make_store(source.read_bytes(), mode=_MODES[by])
    if not store['pieces']:
        raise ValueError('The source has no text to cut into pieces')
    out = Path(out) if out else source.with_name(source.name + '.store.json')
    out.write_bytes(json.dumps(store, ensure_ascii=False, indent=1).encode('utf-8'))
    return out, store


def run_check(spec, root):
    """Run every lock in SPEC.json against the files under ROOT. Returns (passed, message).

    The same steps as the library's run_guard, except that the spec is read as UTF-8 with the strict reader
    and every error (not only a lock's own) comes back as a refusal with its reason."""
    try:
        spec = Path(spec)
        if spec.suffix != '.json':
            raise ValueError('The spec file name must end in .json')
        checks = gates.strict_json_loads(spec.read_bytes())
        if not isinstance(checks, list) or any(not isinstance(check, dict) for check in checks):
            raise ValueError('The spec must be a JSON list of {path, kind, expected} objects')
        root = Path(os.path.abspath(root))
        if not root.is_dir():
            raise ValueError('The root folder does not exist: ' + str(root))
        gates.check_files(gates.validate_checks(checks, [check.get('path') for check in checks]), root)
        extra = Path(gates.constraints_path(spec))
        if extra.is_file():
            bundle = gates.strict_json_loads(extra.read_bytes())
            if not isinstance(bundle, dict) or not {'constraints', 'outputs', 'inputs'} <= set(bundle):
                raise ValueError('The constraints file must be a JSON object with constraints, outputs and inputs')
            gates.validate_constraints(bundle['constraints'], bundle['outputs'], bundle['inputs'])
            gates.check_constraints(bundle['constraints'], root)
    except Exception as error:  # any error is a refusal, never a silent pass
        return False, _reason(error)
    return True, f'{len(checks)} lock(s) opened'


def run_quotes(answer, store, source, *, key='picks', id_key='id', text_key='text', lowest=1, highest=1000,
               ids_only=False):
    """One-shot quote check with the lock json_pieces_match_store. Returns (passed, message).

    The three files may be anywhere. They are copied into a temporary folder laid out the way the lock reads
    files (out/ for the answer, in/ for the store and the source) and the library's check_files gives the verdict."""
    try:
        files = {'out/answer.json': Path(answer), 'in/store.json': Path(store), 'in/source': Path(source)}
        for path in files.values():
            if not path.is_file():
                raise ValueError('File not found: ' + str(path))
        expected = {'store': 'in/store.json', 'source': 'in/source', 'key': key, 'id_key': id_key,
                    'text_key': text_key, 'min': lowest, 'max': highest, 'ids_only': ids_only}
        lock = [{'path': 'out/answer.json', 'kind': 'json_pieces_match_store', 'expected': expected}]
        with tempfile.TemporaryDirectory(prefix='dungeonos-gates-') as folder:
            root = Path(folder).resolve()
            for name, path in files.items():
                target = root / name
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(path.read_bytes())
            gates.check_files(lock, root)
        picks = gates.strict_json_loads(files['out/answer.json'].read_bytes(), allow_bom=False)[key]
        count = 1 if isinstance(picks, dict) else len(picks)
    except Exception as error:  # any error is a refusal, never a silent pass
        return False, _reason(error)
    what = 'an id in the store' if ids_only else 'a stored piece of the source, word for word'
    return True, f'{count} pick(s), each {what}'


def _parser():
    parser = argparse.ArgumentParser(prog='dungeonos-gates', description='Check an answer file with the DungeonOS locks. '
                                     'Exit code 0 = PASS, 1 = REFUSED with the reason.')
    commands = parser.add_subparsers(dest='command', required=True)

    store = commands.add_parser('store', help='cut a source file into pieces and write the store')
    store.add_argument('source', help='the source file (UTF-8 text)')
    store.add_argument('--by', choices=sorted(_MODES), default='line', help='one piece per line (default) or per sentence')
    store.add_argument('--out', '-o', help='where to write the store (default: SOURCE.store.json beside the source)')
    store.add_argument('--list', action='store_true', help='also print every piece as "id: text"')

    quotes = commands.add_parser('quotes', help='check that every pick in an answer is a stored piece of the source')
    quotes.add_argument('answer', help='the answer file, e.g. {"picks": [{"id": "N3", "text": "..."}]}')
    quotes.add_argument('--store', required=True, help='the store made by the store command')
    quotes.add_argument('--source', required=True, help='the source the store was cut from')
    quotes.add_argument('--key', default='picks', help='field of the answer that holds the picks (default: picks)')
    quotes.add_argument('--id-key', default='id', help='field of a pick that holds the id (default: id)')
    quotes.add_argument('--text-key', default='text', help='field of a pick that holds the pasted text (default: text)')
    quotes.add_argument('--min', type=int, default=1, dest='lowest', help='fewest picks allowed (default: 1)')
    quotes.add_argument('--max', type=int, default=1000, dest='highest', help='most picks allowed (default: 1000)')
    quotes.add_argument('--ids-only', action='store_true', help='picks carry ids only; no pasted text to compare')

    check = commands.add_parser('check', help='run every lock in a spec against the files under a folder')
    check.add_argument('spec', help='JSON list of {"path": "out/...", "kind": ..., "expected": ...}')
    check.add_argument('--root', default='.', help='folder that holds in/ and out/ (default: the current folder)')

    commands.add_parser('kinds', help='list the lock kinds this release knows')
    return parser


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    args = _parser().parse_args(argv)
    if args.command == 'kinds':
        print('\n'.join(LOCK_KINDS))
        return 0
    if args.command == 'store':
        try:
            out, store = cut_store(args.source, args.out, args.by)
        except Exception as error:
            print('ERROR: ' + _reason(error))
            return 1
        print(f"{len(store['pieces'])} pieces -> {out}")
        if args.list:
            for piece in store['pieces']:
                print(f"{piece['id']}: {piece['text']}")
        return 0
    if args.command == 'quotes':
        passed, message = run_quotes(args.answer, args.store, args.source, key=args.key, id_key=args.id_key,
                                     text_key=args.text_key, lowest=args.lowest, highest=args.highest,
                                     ids_only=args.ids_only)
    else:
        passed, message = run_check(args.spec, args.root)
    print(('PASS: ' if passed else 'REFUSED: ') + message)
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
