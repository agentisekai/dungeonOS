# dungeonOS

<!-- DRAFT: every line below is a draft for the owner to change before publishing. -->

**Status: experimental preview.** The engine, the kernel and the shipped modules are in this repository, and the
installers on the [releases page](https://github.com/agentisekai/dungeonOS/releases) carry exactly these files.
It is early: expect rough edges, and read "What is not done" before you rely on anything.

## What it is

dungeonOS runs a job as many small steps and checks every step before its result may be used.

- A **room** is where a small local model answers one small question: a label from a short list, or the ids of
  pieces of a source. It never retypes text.
- A **transformational gate** is a script that does everything that can be done without a model: cut a source
  into pieces, paste by id, count, join.
- An **adversarial gate** tries to refuse a result. It is made of locks, each a plain check.
- Each step sees only what it needs.

## What you can use today

**The preview.** One machine: Linux, or Windows 11 with WSL2, with an NVIDIA card (16 GB is what it was tested on)
and [Ollama](https://ollama.com) with a model. You talk to **Fox**, the assistant at the front; Fox picks a tested
module for the job, runs it in sealed rooms on your own model, and reports back. It also registers as a plugin for
Claude Code and Codex, so an agent you already use can run the modules. How to install, what setup fetches, the one
settings file, and how to remove it: [docs/INSTALL.md](docs/INSTALL.md).

What is in the box: `engine/` and `kernel/` (dungeonOS itself), `modules/` (each with its level, a made-up sample, its
credits and the licence of anything it builds on), `setup.sh` and `bin/dungeonos` (install, start, stop, status,
export, uninstall). The modules were tested with gpt-oss:20b; setup runs one Test of each module on your own model and
tells you which ones clear on your machine.

To check that an install runs this code: `python3 tools/verify_install.py ~/dungeonos` compares it with this
repository file by file.

**[dungeonos-gates](https://github.com/agentisekai/dungeonos-gates)**: the lock library, with the quote lock by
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
- Pathfinder, which builds a new path when no saved module fits, is unfinished. It is included, switched off by
  default, and says so whenever it acts.
- The engine's own test suite is not published and does not pass clean (2,062 passed, 34 failed on 29 November). With
  the shipped modules' script rooms registered, the module builder's "plan with your own agent" export goes over its
  size limit; running modules and chat are not affected.
- No updates yet: a newer installer is run over the old one and keeps your data.
- Scripts and locks are being moved into one shared library with kept versions.

## How to help

This is early and it is one person's project, so help is welcome where it can be used well.

- **Now:** try `dungeonos-gates`, and open an issue there with anything it gets wrong: a quote it should have
  refused, or one it refused that was right.
- **Now:** open an issue here to say what you would want a module for.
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
