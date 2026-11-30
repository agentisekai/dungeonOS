# SPDX-License-Identifier: MIT OR Apache-2.0
# Copyright (c) 2026 agentIsekai
"""Tests for the command line: store, quotes, check, kinds; as a module, as a plain folder and as plain files.

Run: python -m unittest   (from the repository root)   or   python tests/test_cli.py
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

if not __package__ and (Path(__file__).resolve().parent.parent / 'dungeonos_gates' / 'cli.py').is_file():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # plain script in a checkout, not installed

import dungeonos_gates  # noqa: E402
from dungeonos_gates import declarative_gates as G  # noqa: E402

PACKAGE = Path(dungeonos_gates.__file__).resolve().parent
ENV = {**os.environ, 'PYTHONPATH': str(PACKAGE.parent), 'PYTHONIOENCODING': 'utf-8'}
NOTES = 'The trial ran for 6 weeks.\nIt cost $1,500 in total.\n\nNine of ten testers finished. One left early!\n'


def run(*args, cwd, module=True):
    """Run the command line in a new process; returns (exit code, stdout, stderr)."""
    command = [sys.executable, '-m', 'dungeonos_gates'] if module else [sys.executable, str(PACKAGE)]
    done = subprocess.run([*command, *map(str, args)], cwd=cwd, env=ENV, capture_output=True, text=True, encoding='utf-8')
    return done.returncode, done.stdout, done.stderr


class CommandLine(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.root = Path(self._folder.name).resolve()
        (self.root / 'notes.md').write_bytes(NOTES.encode('utf-8'))

    def tearDown(self):
        self._folder.cleanup()

    def write(self, name, value):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode('utf-8'))
        return target

    def cut(self, *extra):
        code, out, err = run('store', 'notes.md', '--out', 'store.json', *extra, cwd=self.root)
        self.assertEqual(code, 0, out + err)
        return json.loads((self.root / 'store.json').read_bytes()), out

    # ------------------------------------------------------------------ store
    def test_store_by_line(self):
        store, out = self.cut()
        self.assertEqual([piece['id'] for piece in store['pieces']], ['N1', 'N2', 'N3'])
        self.assertIn('3 pieces', out)
        self.assertEqual(store['source_sha256'], hashlib.sha256(NOTES.encode('utf-8')).hexdigest())
        for piece in store['pieces']:
            self.assertIn(piece['text'], NOTES)
            self.assertEqual(piece['sha256'], hashlib.sha256(piece['text'].encode('utf-8')).hexdigest())

    def test_store_by_sentence_and_list(self):
        store, out = self.cut('--by', 'sentence', '--list')
        self.assertEqual([piece['text'] for piece in store['pieces']][-2:], ['Nine of ten testers finished.', 'One left early!'])
        self.assertIn('N4: One left early!', out)

    def test_store_default_name(self):
        code, out, _ = run('store', 'notes.md', cwd=self.root)
        self.assertEqual(code, 0)
        self.assertTrue((self.root / 'notes.md.store.json').is_file(), out)

    def test_store_refuses_an_empty_or_missing_source(self):
        self.write('empty.md', b'\n\n')
        self.assertEqual(run('store', 'empty.md', cwd=self.root)[0], 1)
        code, out, _ = run('store', 'no-such-file.md', cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn('ERROR', out)

    def test_store_same_as_the_plain_cutter_file(self):
        self.cut()
        done = subprocess.run([sys.executable, str(PACKAGE / 'make_piece_store.py'), 'notes.md', 'plain.json'], cwd=self.root,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.root / 'plain.json').read_bytes(), (self.root / 'store.json').read_bytes())

    # ------------------------------------------------------------------ quotes
    def quotes(self, answer, *extra, store='store.json', source='notes.md', module=True):
        self.write('answer.json', answer)
        return run('quotes', 'answer.json', '--store', store, '--source', source, *extra, cwd=self.root, module=module)

    def test_quotes_pass(self):
        store, _ = self.cut()
        code, out, _ = self.quotes({'picks': [{'id': 'N2', 'text': store['pieces'][1]['text']}]})
        self.assertEqual((code, out.strip()), (0, 'PASS: 1 pick(s), each a stored piece of the source, word for word'))

    def test_quotes_refuses_a_changed_figure(self):
        self.cut()
        code, out, _ = self.quotes({'picks': [{'id': 'N2', 'text': 'It cost $1,600 in total.'}]})
        self.assertEqual((code, out.strip()), (1, 'REFUSED: Pasted text is not the stored piece, byte for byte: "N2"'))

    def test_quotes_refuses_an_unknown_id(self):
        self.cut()
        code, out, _ = self.quotes({'picks': [{'id': 'N9', 'text': 'It cost $1,500 in total.'}]})
        self.assertEqual((code, out.strip()), (1, 'REFUSED: Pick id is not in the store: "N9"'))

    def test_quotes_refuses_an_altered_store(self):
        store, _ = self.cut()
        store['pieces'][1]['text'] = 'It cost $1,600 in total.'
        self.write('altered.json', store)
        code, out, _ = self.quotes({'picks': [{'id': 'N1', 'text': 'The trial ran for 6 weeks.'}]}, store='altered.json')
        self.assertEqual(code, 1)
        self.assertIn('fingerprint does not match its own text: "N2"', out)
        store['pieces'][1]['sha256'] = hashlib.sha256(store['pieces'][1]['text'].encode('utf-8')).hexdigest()
        self.write('altered.json', store)
        code, out, _ = self.quotes({'picks': [{'id': 'N2', 'text': 'It cost $1,600 in total.'}]}, store='altered.json')
        self.assertEqual(code, 1)
        self.assertIn('Piece text does not occur in the source: "N2"', out)

    def test_quotes_refuses_an_altered_source(self):
        self.cut()
        self.write('later.md', NOTES.replace('6 weeks', '7 weeks').encode('utf-8'))
        code, out, _ = self.quotes({'picks': [{'id': 'N2', 'text': 'It cost $1,500 in total.'}]}, source='later.md')
        self.assertEqual((code, out.strip()), (1, 'REFUSED: Piece store was not made from this source: source_sha256 differs'))

    def test_quotes_options(self):
        self.cut()
        self.assertEqual(self.quotes({'picks': [{'id': 'N1'}, {'id': 'N3'}]}, '--ids-only')[0], 0)
        self.assertEqual(self.quotes({'picks': [{'id': 'N1'}]})[0], 1)  # text is required unless --ids-only
        code, out, _ = self.quotes({'picks': [{'id': 'N1'}, {'id': 'N3'}]}, '--ids-only', '--max', '1')
        self.assertEqual(code, 1)
        self.assertIn('outside 1..1', out)
        code, _, _ = self.quotes({'chosen': [{'ref': 'N1', 'quote': 'The trial ran for 6 weeks.'}]},
                                 '--key', 'chosen', '--id-key', 'ref', '--text-key', 'quote')
        self.assertEqual(code, 0)
        code, out, _ = self.quotes({'other': []})
        self.assertEqual(code, 1)
        self.assertIn('Picks field is missing', out)

    def test_quotes_refuses_bad_files(self):
        self.cut()
        code, out, _ = self.quotes(b'{"picks": [], "picks": [{"id": "N1", "text": "The trial ran for 6 weeks."}]}')
        self.assertEqual(code, 1)
        self.assertIn('duplicate key', out)
        code, out, _ = self.quotes({'picks': []}, store='no-such-store.json')
        self.assertEqual(code, 1)
        self.assertIn('File not found', out)

    def test_quotes_run_as_a_plain_folder(self):
        self.cut()
        code, out, err = self.quotes({'picks': [{'id': 'N1', 'text': 'The trial ran for 6 weeks.'}]}, module=False)
        self.assertEqual(code, 0, out + err)

    # ------------------------------------------------------------------ check
    def layout(self, answer):
        store, _ = self.cut()
        self.write('work/in/notes.md', NOTES.encode('utf-8'))
        self.write('work/in/store.json', (self.root / 'store.json').read_bytes())
        self.write('work/out/answer.json', answer)
        self.write('work/out/sum.json', {'rows': [{'n': 2}, {'n': 3}], 'total': 5})
        spec = [
            {'path': 'out/answer.json', 'kind': 'json_pieces_match_store',
             'expected': {'store': 'in/store.json', 'source': 'in/notes.md', 'key': 'picks'}},
            {'path': 'out/sum.json', 'kind': 'json_recompute_check',
             'expected': {'op': 'sum_field', 'array_key': 'rows', 'field_key': 'n', 'result_key': 'total'}},
        ]
        self.write('spec.json', spec)
        return spec

    def test_check_pass_and_refuse(self):
        self.layout({'picks': [{'id': 'N2', 'text': 'It cost $1,500 in total.'}]})
        code, out, _ = run('check', 'spec.json', '--root', 'work', cwd=self.root)
        self.assertEqual((code, out.strip()), (0, 'PASS: 2 lock(s) opened'))
        self.write('work/out/sum.json', {'rows': [{'n': 2}, {'n': 3}], 'total': 6})
        code, out, _ = run('check', 'spec.json', '--root', 'work', cwd=self.root)
        self.assertEqual((code, out.strip()), (1, 'REFUSED: Acceptance check rejected: out/sum.json'))

    def test_check_gives_the_same_verdict_as_the_library_guard(self):
        self.layout({'picks': [{'id': 'N2', 'text': 'It cost $1,600 in total.'}]})
        code, out, _ = run('check', 'spec.json', '--root', 'work', cwd=self.root)
        self.assertEqual(code, 1)
        with self.assertRaises(ValueError) as caught:
            G.run_guard(self.root / 'spec.json', self.root / 'work')
        self.assertEqual(out.strip(), 'REFUSED: ' + str(caught.exception))
        plain = subprocess.run([sys.executable, str(PACKAGE / 'declarative_gates.py'), str(self.root / 'spec.json')],
                               cwd=self.root / 'work', capture_output=True, text=True)
        self.assertNotEqual(plain.returncode, 0)
        self.assertIn(str(caught.exception), plain.stderr)

    def test_check_default_root_and_relative_root(self):
        self.layout({'picks': [{'id': 'N1', 'text': 'The trial ran for 6 weeks.'}]})
        self.assertEqual(run('check', '../spec.json', cwd=self.root / 'work')[0], 0)
        self.assertEqual(run('check', '../spec.json', '--root', '../work', cwd=self.root / 'work')[0], 0)

    def test_check_with_extra_locks(self):
        self.write('work/in/notes.md', NOTES.encode('utf-8'))
        self.write('spec.json', [{'path': 'out/a.json', 'kind': 'json_one_of', 'expected': {'key': 'answer', 'allowed': ['yes', 'no']}}])
        rule = {'id': 'quote-when-yes', 'when': {'path': 'out/a.json', 'key': 'answer', 'equals': 'yes'},
                'check': {'path': 'out/a.json', 'kind': 'json_values_in_input', 'expected': {'input': 'in/notes.md', 'key': 'quotes'}}}
        self.write('spec.constraints.json', {'constraints': [rule], 'outputs': ['out/a.json'], 'inputs': ['in/notes.md']})
        for answer, expected in (({'answer': 'no'}, 0), ({'answer': 'yes', 'quotes': ['cost $1,500']}, 0),
                                 ({'answer': 'yes', 'quotes': ['cost $1,600']}, 1)):
            self.write('work/out/a.json', answer)
            code, out, _ = run('check', 'spec.json', '--root', 'work', cwd=self.root)
            self.assertEqual(code, expected, out)
        self.assertIn('quote-when-yes', out)

    def test_check_refuses_instead_of_crashing(self):
        self.write('work/out/a.txt', b'not a number')
        cases = {
            'missing output': [{'path': 'out/none.txt', 'kind': 'non_empty', 'expected': 1}],
            'not a number': [{'path': 'out/a.txt', 'kind': 'numeric_equals', 'expected': '1'}],
            'unknown kind': [{'path': 'out/a.txt', 'kind': 'no_such_lock', 'expected': 1}],
            'diagram lock left out of this release': [{'path': 'out/a.txt', 'kind': 'archify_html_matches_spec', 'expected': {'input': 'in/x.json'}}],
            'not a list': {'path': 'out/a.txt'},
        }
        for name, spec in cases.items():
            with self.subTest(name):
                self.write('spec.json', spec)
                code, out, err = run('check', 'spec.json', '--root', 'work', cwd=self.root)
                self.assertEqual(code, 1, out + err)
                self.assertTrue(out.startswith('REFUSED: '), out)
                self.assertNotIn('Traceback', out + err)
        self.write('spec.json', b'[{"path": "out/a.txt", "path": "out/a.txt", "kind": "non_empty", "expected": 1}]')
        self.assertIn('duplicate key', run('check', 'spec.json', '--root', 'work', cwd=self.root)[1])
        self.assertIn('REFUSED', run('check', 'no-such-spec.json', '--root', 'work', cwd=self.root)[1])
        self.write('spec.json', [{'path': 'out/a.txt', 'kind': 'non_empty', 'expected': 1}])
        self.assertEqual(run('check', 'spec.json', '--root', 'work', cwd=self.root)[0], 0)
        self.assertIn('root folder does not exist', run('check', 'spec.json', '--root', 'nowhere', cwd=self.root)[1])

    # ------------------------------------------------------------------ kinds and usage
    def test_kinds(self):
        code, out, _ = run('kinds', cwd=self.root)
        self.assertEqual(code, 0)
        self.assertEqual(out.split(), sorted(G._GATE_KINDS))
        self.assertEqual(len(out.split()), 32)
        self.assertNotIn('archify_html_matches_spec', out)

    def test_usage_error_is_exit_code_2(self):
        self.assertEqual(run(cwd=self.root)[0], 2)
        self.assertEqual(run('quotes', 'answer.json', cwd=self.root)[0], 2)

    def test_readme_lists_every_lock_kind(self):
        readme = PACKAGE.parent / 'README.md'
        if not readme.is_file():
            self.skipTest('README.md is not beside the package (installed copy)')
        text = readme.read_text(encoding='utf-8')
        self.assertEqual([kind for kind in sorted(G._GATE_KINDS) if f'`{kind}`' not in text], [])


if __name__ == '__main__':
    unittest.main()
