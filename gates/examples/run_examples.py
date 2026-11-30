# SPDX-License-Identifier: MIT OR Apache-2.0
# Copyright (c) 2026 agentIsekai
"""Run every example: one right answer and the wrong ones, each with the lock's own message.

    python examples/run_examples.py

Exits 0 when every case ends the way it should (right ones pass, wrong ones are refused), 1 otherwise.
The source in examples/in/pilot-notes.md is made up for this example.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
if (HERE.parent / 'dungeonos_gates' / 'cli.py').is_file():
    sys.path.insert(0, str(HERE.parent))  # run from a checkout without installing

from dungeonos_gates.cli import cut_store, run_check, run_quotes  # noqa: E402

SOURCE = HERE / 'in' / 'pilot-notes.md'
STORE = HERE / 'in' / 'store.json'
ANSWER = HERE / 'out' / 'answer.json'
WRONG = HERE / 'wrong'

# (what the case shows, answer, store, source, should it pass)
QUOTE_CASES = [
    ('the right answer, nothing changed', ANSWER, STORE, SOURCE, True),
    ('one character changed in a pasted quote ("ran for" -> "run for")', WRONG / 'quote-one-character.json', STORE, SOURCE, False),
    ('a figure changed in a pasted quote ($4,200 -> $4,300)', WRONG / 'figure-changed.json', STORE, SOURCE, False),
    ('a pick whose id is not in the store (N99)', WRONG / 'id-not-in-store.json', STORE, SOURCE, False),
    ('the store altered: text of N5 changed, fingerprint left as it was', ANSWER, WRONG / 'store-text-changed.json', SOURCE, False),
    ('the store altered and given a new fingerprint to match', ANSWER, WRONG / 'store-refingerprinted.json', SOURCE, False),
    ('the source altered after the store was cut (9 weeks -> 8 weeks)', ANSWER, STORE, WRONG / 'source-changed.md', False),
]

# (what the case shows, {file under the root: replacement}, should it pass)
CHECK_CASES = [
    ('spec.json on the right files (quote lock + a total that must add up)', {}, True),
    ('spec.json when the total does not add up (4,200 -> 4,300)', {'out/summary.json': WRONG / 'summary-total-wrong.json'}, False),
    ('spec.json when a figure in a quote is changed', {'out/answer.json': WRONG / 'figure-changed.json'}, False),
]


def main() -> int:
    surprises = 0
    results = []

    with tempfile.TemporaryDirectory() as folder:
        fresh, _ = cut_store(SOURCE, Path(folder) / 'store.json', 'line')
        same = fresh.read_bytes() == STORE.read_bytes()
    print('The store in examples/in/store.json is what the cutter makes from the source: ' + ('yes' if same else 'NO'))
    surprises += not same
    print()

    def report(number, title, passed, message, should_pass):
        nonlocal surprises
        print(f'{number}. {title}')
        print('   ' + ('PASS: ' if passed else 'REFUSED: ') + message)
        if passed != should_pass:
            surprises += 1
            print('   UNEXPECTED: this case should have ' + ('passed' if should_pass else 'been refused'))
        results.append(passed)

    print('--- quotes: is every pick a stored piece of the source, word for word?')
    number = 0
    for title, answer, store, source, should_pass in QUOTE_CASES:
        number += 1
        report(number, title, *run_quotes(answer, store, source), should_pass)

    print()
    print('--- check: every lock in examples/spec.json')
    for title, replaced, should_pass in CHECK_CASES:
        number += 1
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            shutil.copytree(HERE / 'in', root / 'in')
            shutil.copytree(HERE / 'out', root / 'out')
            for name, replacement in replaced.items():
                shutil.copyfile(replacement, root / name)
            report(number, title, *run_check(HERE / 'spec.json', root), should_pass)

    print()
    print(f'{len(results)} cases: {sum(results)} passed, {len(results) - sum(results)} refused; '
          + ('all as expected' if not surprises else f'{surprises} NOT as expected'))
    return 1 if surprises else 0


if __name__ == '__main__':
    sys.exit(main())
