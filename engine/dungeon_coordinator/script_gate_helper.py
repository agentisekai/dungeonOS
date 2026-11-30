"""The lock helper: the engine's own lock library, run in a process of its own that the engine can stop.

Started by script_gates.LockHelpers as `python -I script_gate_helper.py` with an empty environment. It reads one
request per line and writes one answer per line:

    {"work": "<a room's gate folder>", "steps": [{"what": "preflight" | "locks", "file": "sealed_eval/room_NN.json",
                                                  "code": "<file the engine holds>", "sha256": "<its fingerprint>"}]}
    -> {"open": true}   or   {"open": false, "why": "..."}

For each step it loads the named file (the lock library, or the JSON syntax checker), refuses it unless its
bytes have exactly the fingerprint asked for, and calls what the sealed gate command calls: `run_guard(spec,
folder)` for the locks, `check_policy(policy, folder)` for the syntax check. Any error at all is "not open".
It only ever answers; the engine decides. An answer other than "open" sends the room to its real sealed gate.
"""
import hashlib
import json
import os
import sys
from pathlib import Path


def load(path, sha, loaded):
    if sha not in loaded:
        raw = Path(path).read_bytes()
        if hashlib.sha256(raw).hexdigest() != sha:
            raise ValueError('not the version asked for: ' + str(path))
        scope = {'__name__': 'script_gate_library', '__file__': str(path), '__package__': None}
        exec(compile(raw, str(path), 'exec'), scope)
        loaded[sha] = scope
    return loaded[sha]


def judge(ask, loaded):
    root = Path(ask['work'])
    for step in ask['steps']:
        code = load(step['code'], step['sha256'], loaded)
        target = root / step['file']
        if step['what'] == 'preflight':
            if target.stat().st_size > 16384:
                raise ValueError('Preflight policy exceeds byte limit')
            code['check_policy'](json.loads(target.read_text(encoding='utf-8')), root)
        elif step['what'] == 'locks':
            code['run_guard'](str(target), root)
        else:
            raise ValueError('unknown step')


def main():
    answers = os.fdopen(os.dup(1), 'w')
    quiet = os.open(os.devnull, os.O_WRONLY)
    os.dup2(quiet, 1)  # what the checkers print goes nowhere; only answers go back
    os.dup2(quiet, 2)
    sys.stdout = sys.stderr = open(os.devnull, 'w')
    loaded = {}
    for line in sys.stdin:
        try:
            judge(json.loads(line), loaded)
            answer = {'open': True}
        except BaseException as error:  # noqa: BLE001 - every error is "not open"
            if isinstance(error, KeyboardInterrupt):
                raise
            answer = {'open': False, 'why': (type(error).__name__ + ': ' + str(error))[:500]}
        answers.write(json.dumps(answer) + '\n')
        answers.flush()


if __name__ == '__main__':
    main()
