# dungeonOS

**Status: experimental preview.** The engine, the kernel and the shipped modules are in this repository, and the
installers on the [releases page](https://github.com/agentisekai/dungeonOS/releases) carry exactly these files.
It is early: expect rough edges, and read "What is not done" before you rely on anything.

## What it is

dungeonOS runs a level as many small steps and checks every step before its result may be used.

- A **room** is where a small local model answers one small question: a label from a short list, or the ids of
  pieces of a source. It never retypes text.
- A **transformational gate** is a script that does everything that can be done without a model: cut a source
  into pieces, paste by id, count, join.
- An **adversarial gate** tries to refuse a result. It is made of locks, each a plain check.
- Each step sees only what it needs.

## What you can use today

**The preview: a plugin for Claude Code and Codex, and a command line.** One machine: Linux, Windows 11 with WSL2, or
an Apple silicon Mac, with [Ollama](https://ollama.com) and a model (tested with gpt-oss:20b on a 16 GB NVIDIA card).

- **The plugin** makes the agent send a problem through the sealed rooms and let a local model try first, instead of
  solving it itself. The agent steps in only where a room is refused, and picks the next path. Seven tools; the first
  takes any request.
- **The command line** does the same without an agent: `dungeonos run "<request>" --file <material>`. Pathfinder picks
  the route through the installed modules, the local model answers in the rooms, every gate decides, and the result
  comes back, or a plain report of the room that stopped it.
- **A level as a Python program** (new 12/1, off until you set `python_programs: true`). A level is an ordinary Python file.
  `@room` is a typed call to the model, `@transform` a typed call to a script, and plain `if` and `for` decide what
  runs next. A refused room comes back as a value, not a crash. With `python_programs_open_run: true` the program is
  admitted once and every call feeds its rooms into one run: one job, one database, one ledger. Every room still gets
  its own sandbox, its own gate and its fingerprints.

  ```python
  from dataclasses import dataclass
  from dungeon import room, lock

  @dataclass(frozen=True)
  class OneLine:  line: str
  @dataclass(frozen=True)
  class Verdict:  kind: str

  @room('number_or_not', OneLine, Verdict,
        gate=[lock('json_one_of', {'key': 'kind', 'allowed': ['number', 'no-number']}, path='out/answer.json')])
  def number_or_not(one):
      """in/input.json has one key "line" holding one sentence. Does it state a number?
      Write out/answer.json: {"kind": "number"} or {"kind": "no-number"}."""

  answers = number_or_not.map([OneLine(text) for text in lines])     # a wave: independent rooms, side by side
  ```

  Measured on one machine (16 GB NVIDIA GPU, 30 November – 1 December 2026): a 112-room Python level cleared all 112
  rooms with zero retries in **46.5 s** on `qwen3:4b` (`3.60 GB` VRAM) vs. **475.4 s** on `gpt-oss:20b` (`12.76 GB`
  VRAM). Three small models (`qwen3:4b`, `qwen2.5-coder:3b`, `gemma3:4b`) stay resident together in `8.89 GB` VRAM
  using `model_keep_alive: "30m"`. Optional opt-in settings add deterministic resume (`python_programs_resume: true`),
  cross-run `FTS5` + recursive CTE GraphRAG recall (`graphrag_recall: true`), clean module lists
  (`hide_ephemeral_run_levels: true`), and an HTML run viewer (`GET /api/programs/runs/<run_id>/view`).

Architecture, wire schema, and GraphRAG details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).  
Concept paper series, roadmap & next steps: [docs/concept-papers/README.md](docs/concept-papers/README.md).
Agent skill for writing and running Python levels: [skills/dungeon-programs/SKILL.md](skills/dungeon-programs/SKILL.md).
Which model answers, which model or agent plans, and whether anything may leave your machine are settings. How to
install, what setup fetches, the settings, and how to remove it: [docs/INSTALL.md](docs/INSTALL.md).

What is in the box: `engine/` and `kernel/` (dungeonOS itself), `modules/` (each with its level, a made-up sample, its
credits and the licence of anything it builds on), `setup.sh` and `bin/dungeonos`. Setup runs one Test of each module
on your own model and tells you which ones clear on your machine.

To check that an install runs this code: `python3 tools/verify_install.py ~/dungeonos` compares it with this
repository file by file.

**[dungeonos-gates](https://github.com/agentisekai/dungeonos-gates)** (bundled here in [`gates/`](gates/), and also its own repository): the lock library, with the quote lock by
fingerprint, as one dependency-free Python file, a small command line, and a plugin for Claude Code and Codex.
A source is cut into fingerprinted pieces; an agent points at pieces by id; a quote that differs from the source
by one character is refused.

## What was measured (29 November 2026)

One laptop with a 16 GB graphics card, an open-weight 20B model served locally, made-up samples, a test copy of
the engine. One sample per module. Nobody outside has repeated any of it.

| | |
|---|---|
| A tested 100-step module, from "run" to started | 2.5 to 3.0 seconds |
| The same module, start to finish, 100 of 100 steps cleared | 40 to 46 seconds |
| Modules cleared at full size | 11, from 44 to 200 steps |
| A quote with one character changed | refused |
| Three accounting faults planted on purpose | all three reported, sign-off refused |

What went wrong is in the write-up, and it is part of the result: a step that copied the example label from its
own instructions; a module that passed every gate while leaving out the one note that qualified its headline
figure; answers that changed when four requests ran at once.

## What is not done

- The installers are unsigned. Windows and macOS will warn about an unknown publisher; the release page gives each
  file's SHA-256 so you can check what you downloaded.
- It has been installed on a clean Ubuntu 24.04 (inside WSL2) with a 16 GB NVIDIA card and gpt-oss:20b. Other systems,
  cards and models are not proven; a smaller model may clear fewer steps.
- Pathfinder, which picks the route and drafts rooms when nothing installed fits, is unfinished. What it drafts is
  marked untested. With the local model as planner it is weaker than with a strong one; the planner is a setting, and
  planning by an agent was not run for this release.
- The engine's own test suite is not published and does not pass clean (the same 34 tests fail as before the preview
  work; over 2,100 pass). With the shipped modules' script rooms registered, the module builder's "plan with your own
  agent" export goes over its size limit; running modules is not affected.
- The engine also carries a conversation page and a level viewer. They are unfinished and not part of this release.
- No updates yet: a newer installer is run over the old one and keeps your data.
- Scripts and locks are being moved into one shared library with kept versions.

## How to help

This is early and it is one person's project, so help is welcome where it can be used well.

- **Now:** try `dungeonos-gates`, and open an issue there with anything it gets wrong: a quote it should have
  refused, or one it refused that was right.
- **Now:** open an issue here to say what you would want a module for.
- **Now:** this is built on one person's own AI subscriptions and machines. A contribution on
  [Ko-fi](https://ko-fi.com/agentisekai) pays for the model time that keeps the work going.
- **A module** is the most useful contribution: see [CONTRIBUTING.md](CONTRIBUTING.md).
- Pull requests to the engine are welcome, with a warning: the code is changing every day.

## Links

- Support the work: [ko-fi.com/agentisekai](https://ko-fi.com/agentisekai)
- Video: [youtube.com/@AgentIsekai](https://www.youtube.com/@AgentIsekai)

## Licence

Licensed under either of the MIT licence or the Apache License, Version 2.0, at your option.
Copyright (c) 2026 agentIsekai.

The finance modules wrap scripts from [alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills)
(MIT) and use [openaccountant/skills](https://github.com/openaccountant/skills) (MIT) as checklists.

Built with the help of AI coding agents and open-weight local models. See [CREDITS.md](CREDITS.md).
