---
name: dungeon-programs
description: Write a DungeonOS level as a Python program and run it through the dungeon-os MCP - typed rooms and transforms, waves, quests and modules called from plain Python, one open run per program, deterministic resume, GraphRAG recall, and reading the run's records. Use when asked to write, run or check a Python program for DungeonOS, to call rooms from code, or to turn a module into a program.
---

# A level as a Python program

The engine runs Python programs when its setting `python_programs` is true. With `python_programs_open_run` true as
well, a program is admitted once and every call feeds its rooms into ONE run (one job, one level store, one ledger).
Every room keeps its sandbox, its gate, its fingerprints and its records either way. If a tool answers "Python
programs are not switched on here", say so and stop: the owner turns settings on.

## The words

- `room`: a model answers one closed question. Always gated.
- `transform`: a script does one exact thing, called by its name in the script library. Not a gate.
- `gate=[lock(...)]`: the check on what a step wrote. Locks are the kinds of check.
- A refused room comes back as `Refused`: false in an `if`, with `.said` and `.tries`. It is a result, not a crash.

## Write it

```python
from dataclasses import dataclass
from dungeon import room, transform, lock, starter, request_text

@dataclass(frozen=True)
class Notes:    text: str
@dataclass(frozen=True)
class Numbered: lines: str
@dataclass(frozen=True)
class OneLine:  line: str
@dataclass(frozen=True)
class Verdict:  kind: str

@transform('number_notes', Notes, Numbered, 'writing-number-notes',
           reads={'text': 'in/source-notes.md'}, writes={'lines': 'out/notes.md'},
           gate=[lock('regex_match', {'pattern': r'(?m)^N1: \S', 'sample': 'N1: A note.\n'})])
def number_notes(notes): ...

@room('number_or_not', OneLine, Verdict, model='<a model name the engine has>',
      gate=[lock('json_one_of', {'key': 'kind', 'allowed': ['number', 'no-number']}, path='out/answer.json')])
def number_or_not(one):
    """in/input.json has one key "line" holding one sentence. Does it state a number?
    Write out/answer.json: {"kind": "number"} or {"kind": "no-number"}."""

numbered = number_notes(Notes(starter('in/source-notes.md')))      # runs now, in its sandbox, behind its gate
if not numbered:
    print('stopped:', numbered.said)
else:
    lines = numbered.lines.splitlines()
    print(number_or_not.map([OneLine(line) for line in lines]))    # a wave: independent rooms, side by side
```

Rules that hold a program together:

1. Inputs and outputs are frozen dataclasses; fields are str, int, float, bool, list or dict.
2. One room, one question. The docstring (or `question=`) is the whole page: name the files, show the answer's shape,
   show both answers of a yes/no. Say in the page what the check will refuse.
3. Every room has a gate. Pick the lock first (`gates_catalogue`, `gates_suggest`), then write the question.
4. Anything a script can do is a `transform`, not a room.
5. A room reads at most 16 files. A value the program makes itself is at most 16 KiB.
6. `run_quest(m, quest, files)`, `run_module(m, files)` and `walk(m, files, by='quest'|'room'|'module')` run a
   declared `Module` from a program. In an open run a refused room holds back only the rooms that read from it.
7. A room may be made while the program runs: `room(name, In, Out, question=..., gate=[...])(lambda v: None)`.

## Run it and read it

1. `program_run` with `program` (the file's text), `name`, `request`, `files` (`{"in/<name>": text}`). It answers at
   once with a `run_id`.
2. `program_get` with that `run_id` until `state` is no longer `RUNNING`. Read: `state`, each call (room, state, what
   it said), `open_run` (rooms, cleared, refused, the one `job_id`), `map`, and `records` (sandboxed attempts, gates
   run, level store rows, ledger rows).
3. `program_runs` lists the runs the engine holds.
4. `GET /api/programs/runs/<run_id>/view` renders the run's `program.py`, `map.json`, and calls in HTML.
5. With `python_programs_resume: true`, pass `resume_from: "<run_id>"` to `POST /api/programs/run` to replay cleared rooms by `(room_name, input_hashes)`.
6. With `graphrag_recall: true`, cleared calls auto-ingest into `cross_run.sqlite` and can be queried via `POST /api/graphrag/query`.
7. A refusal: read `.said` and the tries. Fix the room's page or its lock before blaming the model; check that the
   page and the check ask for the same thing.

## Report plainly

Say how many rooms ran, how many cleared, how many were refused and by which lock, and how many engine runs it took.
A run that stopped early is not a faster run: never compare its time with a run that finished.
