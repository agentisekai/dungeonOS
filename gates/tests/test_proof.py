# SPDX-License-Identifier: MIT OR Apache-2.0
# Copyright (c) 2026 agentIsekai
"""The proof cases for the quote lock, with their exact messages, and the shipped examples.

An unchanged answer passes. One character changed in a pasted quote is refused. A pick that is not in the
store is refused. A changed store is refused. A changed source is refused.

Run: python -m unittest   (from the repository root)   or   python tests/test_proof.py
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

from dungeonos_gates import make_store, run_quotes  # noqa: E402

SOURCE = ('Notes for a made-up trial.\n'
          'The trial ran for 9 weeks.\n'
          'The equipment cost $4,200 before any discount.\n'
          'Use fell by about 18% across the trial sites.\n').encode('utf-8')
EXAMPLES = Path(__file__).resolve().parent.parent / 'examples'


class Proof(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.root = Path(self._folder.name)
        self.store = make_store(SOURCE)
        self.texts = {piece['id']: piece['text'] for piece in self.store['pieces']}
        self.answer = {'picks': [{'id': 'N3', 'text': self.texts['N3']}, {'id': 'N4', 'text': self.texts['N4']}]}

    def tearDown(self):
        self._folder.cleanup()

    def verdict(self, answer=None, store=None, source=SOURCE):
        files = {'answer.json': self.answer if answer is None else answer, 'store.json': self.store if store is None else store}
        for name, value in files.items():
            (self.root / name).write_bytes(json.dumps(value, ensure_ascii=False).encode('utf-8'))
        (self.root / 'source.md').write_bytes(source)
        return run_quotes(self.root / 'answer.json', self.root / 'store.json', self.root / 'source.md')

    def test_1_unchanged_passes(self):
        self.assertEqual(self.verdict(), (True, '2 pick(s), each a stored piece of the source, word for word'))

    def test_2_one_character_of_a_quote_changed(self):
        self.assertIn('$4,200', self.texts['N3'])
        changed = json.loads(json.dumps(self.answer))
        changed['picks'][0]['text'] = self.texts['N3'].replace('$4,200', '$4,300')
        self.assertEqual(sum(a != b for a, b in zip(changed['picks'][0]['text'], self.texts['N3'])), 1)
        self.assertEqual(self.verdict(answer=changed), (False, 'Pasted text is not the stored piece, byte for byte: "N3"'))

    def test_2b_any_single_character_change_is_refused(self):
        text = self.texts['N4']
        for position in range(len(text)):
            changed = text[:position] + ('x' if text[position] != 'x' else 'y') + text[position + 1:]
            passed, message = self.verdict(answer={'picks': [{'id': 'N4', 'text': changed}]})
            self.assertFalse(passed, f'position {position}: {changed!r}')
            self.assertIn('byte for byte', message)
        for changed in (text + ' ', ' ' + text, text[:-1], text.upper(), text.replace(' ', ' ', 1)):
            self.assertFalse(self.verdict(answer={'picks': [{'id': 'N4', 'text': changed}]})[0], repr(changed))

    def test_3_a_pick_that_is_not_in_the_store(self):
        made_up = {'picks': [{'id': 'NOT-IN-STORE-1', 'text': 'Use fell by about 19% across the trial sites.'}]}
        self.assertEqual(self.verdict(answer=made_up), (False, 'Pick id is not in the store: "NOT-IN-STORE-1"'))

    def test_4_the_store_changed(self):
        store = json.loads(json.dumps(self.store))
        store['pieces'][2]['text'] = store['pieces'][2]['text'].replace('$4,200', '$4,300')
        self.assertEqual(self.verdict(store=store), (False, 'Piece store fingerprint does not match its own text: "N3"'))
        # ...and a store that was also given a new fingerprint is caught by the source
        store['pieces'][2]['sha256'] = hashlib.sha256(store['pieces'][2]['text'].encode('utf-8')).hexdigest()
        forged_answer = {'picks': [{'id': 'N3', 'text': store['pieces'][2]['text']}]}
        self.assertEqual(self.verdict(answer=forged_answer, store=store), (False, 'Piece text does not occur in the source: "N3"'))

    def test_5_the_source_changed(self):
        later = SOURCE.replace(b'9 weeks', b'8 weeks')
        self.assertEqual(self.verdict(source=later), (False, 'Piece store was not made from this source: source_sha256 differs'))

    def test_6_what_it_does_not_prove(self):
        """A real piece that does not answer the question still passes: the lock checks the quote, not the choice."""
        beside_the_point = {'picks': [{'id': 'N1', 'text': self.texts['N1']}]}
        self.assertTrue(self.verdict(answer=beside_the_point)[0])


@unittest.skipUnless((EXAMPLES / 'run_examples.py').is_file(), 'the examples folder is not beside the tests')
class Examples(unittest.TestCase):
    def test_run_examples(self):
        done = subprocess.run([sys.executable, str(EXAMPLES / 'run_examples.py')], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        out = done.stdout
        self.assertIn('what the cutter makes from the source: yes', out)
        self.assertIn('10 cases: 2 passed, 8 refused; all as expected', out)
        for message in ('Pasted text is not the stored piece, byte for byte: "N3"',
                        'Pasted text is not the stored piece, byte for byte: "N5"',
                        'Pick id is not in the store: "N99"',
                        'Piece store fingerprint does not match its own text: "N5"',
                        'Piece text does not occur in the source: "N5"',
                        'Piece store was not made from this source: source_sha256 differs',
                        'Acceptance check rejected: out/summary.json'):
            self.assertIn('REFUSED: ' + message, out)

    def test_wrong_files_differ_from_the_right_ones_as_described(self):
        right = (EXAMPLES / 'out' / 'answer.json').read_text(encoding='utf-8')
        one_character = (EXAMPLES / 'wrong' / 'quote-one-character.json').read_text(encoding='utf-8')
        figure = (EXAMPLES / 'wrong' / 'figure-changed.json').read_text(encoding='utf-8')
        for wrong in (one_character, figure):
            self.assertEqual(len(wrong), len(right))
            self.assertEqual(sum(a != b for a, b in zip(wrong, right)), 1)
        source = (EXAMPLES / 'in' / 'pilot-notes.md').read_bytes()
        changed = (EXAMPLES / 'wrong' / 'source-changed.md').read_bytes()
        self.assertEqual(sum(a != b for a, b in zip(source, changed)), 1)


if __name__ == '__main__':
    unittest.main()
