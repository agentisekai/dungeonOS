# Contributing

dungeonOS is experimental and one person's project. Help is welcome where it can be used well.

## The most useful contribution: a module

A module is a level: small rooms where a local model answers one small question, scripts that do everything a script
can do, and a gate after every step. If you have a skill, a checklist or a script that does real work, turning it into
a module is worth more than a change to the engine.

What a module needs before it can ship:

- one job per room; a room points at stored text by id and never retypes it;
- a script wherever a script can do the step;
- a gate on every room that tests the room's own premise;
- a made-up sample and the request a person would type;
- a `CREDITS.md`, and the licence of anything it builds on in a `vendor/` folder;
- it clears a Test on a clean install, on the model it says it was tested with.

Look at `modules/contractor-1099/` for a small one and `modules/financial-analyst/` for one that wraps third-party
scripts unmodified. Open an issue first to say what you want to build.

## Engine pull requests

Welcome, with a warning: the code moves fast and a pull request may be overtaken. Small and specific is best: a
failing case, the fix, and what you ran. The engine's own test suite is not published yet.

## Reports

`dungeonos status` and `dungeonos logs` first. For a run, its folder under `~/dungeonos/data/runtime/jobs/`. Use made-up
data in anything you post: an issue is public.

## What is in this repository

`engine/`, `kernel/` and `modules/` are exactly what the installers carry. `python3 tools/verify_install.py ~/dungeonos`
compares an install with this repository file by file. `tools/make_bundle.sh` makes an installable bundle from it.

## Licence of contributions

By contributing you agree that your contribution is offered under the MIT licence or the Apache License 2.0, at the
user's choice, like the rest of the project.
