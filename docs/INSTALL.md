# dungeonOS preview: install and use

dungeonOS runs work as small gated steps ("rooms") and checks every step before its result may be used. You talk to
**Fox**, the assistant at the front: Fox picks a tested module for the job, runs it in sealed rooms on the model you
chose, and reports back. It also registers as a plugin for Claude Code and Codex, so an agent you already use can run
the modules.

Which model answers, which model or agent plans, and whether anything may leave your machine are **your settings**.
The defaults keep everything on your own machine with your own Ollama model; that is a default, not a rule.

This is an **experimental preview**. It is not signed and it does not update itself.

## What you need

| | Minimum | Notes |
|---|---|---|
| System | Ubuntu 24.04: plain Linux, or Ubuntu inside WSL2 on Windows 11 (the Windows and Mac installers set up their own Linux) | Ubuntu 22.04 is accepted but not proven |
| Model | [Ollama](https://ollama.com) with a model | The modules were tested with `gpt-oss:20b`. Another model may clear fewer steps; setup runs one Test of each module on yours and shows the result |
| Graphics card | NVIDIA, 16 GB, for that model on Linux and Windows | Nothing smaller is proven |
| Memory | 32 GB | 100 sealed rooms are kept ready; `--standing-rooms 20` on a smaller machine |
| Disk | 8 GB free, plus the model if you have none | |

## Install (Linux)

```sh
bash dungeonOS-preview-linux-x86_64.sh
```

Setup asks where to keep its work, where your Ollama is, **which of its models to use**, and which folder Fox may read
and write. If no Ollama answers it says so and offers to install it, then asks which model to fetch and shows the
size; it never installs or fetches without a yes. It **prints everything it will fetch from the internet with source
and size, and asks before it starts**. Then it installs, starts the engine, installs the modules and runs one Test of
each on your model. `--yes` takes every default without asking (and then installs no Ollama and fetches no model);
`--help` lists every option.

When it finishes, open the address it prints (default `http://localhost:8090`): the chat with Fox on the left, the
level map and the Modules menu beside it.

## Every day

```sh
~/dungeonos/dungeonos start       # start the engine
~/dungeonos/dungeonos open        # the console and chat with Fox in the browser
~/dungeonos/dungeonos status      # engine, model, modules, disk
~/dungeonos/dungeonos check       # two chat messages to Fox, to see that it answers
~/dungeonos/dungeonos stop
~/dungeonos/dungeonos logs        # what the engine last said
~/dungeonos/dungeonos modules     # install and Test the shipped modules again
~/dungeonos/dungeonos connect     # register with Claude Code and Codex on this machine
~/dungeonos/dungeonos export      # everything that is yours, in one file
~/dungeonos/dungeonos uninstall   # offers the export first
```

## Settings: one file

`~/dungeonos/settings.json`. Change it, then run `~/dungeonos/dungeonos apply`. After the first `apply` the file itself
lists every setting with its default.

| Setting | Default | Meaning |
|---|---|---|
| `model_server`, `model` | your Ollama, the model you picked | The model called `local-main` |
| `room_model` | `local-main` | Which model answers in rooms: `local-main`, or a name from `extra_models` |
| `pathfinder_planner_model` | empty (the room model) | Which model or agent plans for Pathfinder. Pathfinder was designed to be planned by a strong model; the local model is the fallback |
| `reask_models` | none | Models a failed step may be re-asked on, in order |
| `extra_models` | none | More model routes by name: another Ollama model, or an agent you are signed in to (see below) |
| `privacy_mode` | `off` | `on`: nothing may leave this machine, whatever a module or a route says |
| `planner_may_see` | `request` | What the planner is shown. Not wired in this preview: the planner sees the request text only |
| `pathfinder`, `pathfinder_offer` | `on`, `true` | Pathfinder is offered when no module fits, says it is unfinished, and starts only on your yes. `pathfinder: off` removes it; `pathfinder_offer: false` lets it start by itself |
| `front_door_picker`, `fox_small_just_answer`, `picker_kept_paths`, `front_door_choice_wait_sec` | `module`, `true`, `false`, 5 | How Fox picks a module, whether it answers a small question itself, whether paths Pathfinder kept are offered, and how long it waits for your choice |
| `unobstructed_rooms`, `start_at_failed_room` | `all`, `true` | A refused room holds back only the rooms that depend on it, and a run can be continued from the room that failed |
| `model_calls_at_once`, `standing_rooms`, `rooms_in_motion` | 2, 100, 4 | Speed settings. A module should be tested at the setting it is used at |
| `work_folders` | one new folder | The only folders Fox may read and write |
| `web_lookup_domains` | none | Domains Pathfinder's researcher may read. Empty: it stays off the web |
| `machines`, `console_hosts` | none | More than one machine (below) |
| `port` | 8090 | The console listens on this machine only |
| `cleanup` | scratch 1 day | Old proof scratch folders are removed daily. Job records are kept unless `finished_job_days` is set |

### Another model or an agent

`extra_models` takes routes in the engine's own form. Two examples (the second uses the Claude Code you are signed in
to on this machine; only what a room is allowed to send goes to it, and nothing does while `privacy_mode` is `on`):

```json
"extra_models": {
  "small-local": {"provider": "ollama", "model": "qwen3:4b", "endpoint": "http://127.0.0.1:11434", "inference_enabled": true},
  "my-agent": {"provider": "claude_cli", "model": "sonnet", "inference_enabled": true, "data_policy": "public_only"}
},
"pathfinder_planner_model": "my-agent"
```

Not finished: only the local Ollama route is proven in this preview. The agent route exists in the engine and was not
run for this release; a room sends content to an outside model only when its module marks that content public.

### More than one machine

One engine does both layouts. In `machines`, list each approved machine once, with what it may be:

```json
"machines": [
  {"name": "gpu-box", "address": "gpu-box.example.internal", "roles": ["model"], "via": "ssh", "ssh_user": "me",
   "model_port": 11434, "local_port": 11500, "model_digest": ""}
],
"model_server": "machine:gpu-box"
```

`dungeonos apply` then creates and watches a link from this machine to that one. `via` is `ssh` (keys set up by you) or
`tcp` (a plain forward, for a private network that already authenticates its machines). Claude Code, Codex or another
assistant on a different machine reaches this engine by address: run `bin/dungeonos-mcp` with `DUNGEONOS_URL` set.

Not built in this preview: pairing from the console, and a check of which machine is calling the console.

## Pathfinder is unfinished

When no tested module fits a request, Fox offers **Pathfinder**: it plans a few small steps, runs them in the same
sealed rooms behind the same gates, and saves a path that worked as a new module. It may fail, and it may build
something that is not what you asked for.

- Fox says it is unfinished whenever Pathfinder is offered or acts, and it starts only on your yes.
- Anything Pathfinder saves is marked as made by it and untested. It is not used as a tested module until it passes a
  Test, and it never replaces a shipped module.
- It does not reach the web unless you list domains in `web_lookup_domains`.
- With the local model as planner it is weak. A stronger planner is a setting (`pathfinder_planner_model`); that
  combination was not run for this release.

## Not finished

- Unsigned; no updates (run a newer installer over the old one; it keeps your settings and data).
- Proven with `gpt-oss:20b` on a 16 GB NVIDIA card. Other models, cards and plain Linux without WSL are not proven.
- Installing Ollama and fetching a model from the installer has not been run end to end.
- Three finance modules are picked by Fox only when you name them; a small answer from Fox does not see earlier turns.
- `planner_may_see`, an outside planner for Pathfinder, pairing machines from the console: settings or designs, not proven.
- Making pictures is not part of this preview.
- Grill Me (a question session that settles a plan) and its module To Tickets are a preview: To Tickets works on made-up
  plans, its blockers are not always right on larger plans, and a reply can get stuck.
- Continuing a refused normal-use run from the failed room is proven in tests only.

## What is in the box

- `engine/`, `kernel/`: dungeonOS itself. MIT or Apache-2.0, at your choice (`LICENSE-MIT`, `LICENSE-APACHE`, `NOTICE`).
- `modules/`: the shipped modules, each with its level, a made-up sample, its `CREDITS.md`, and, where it builds on
  someone else's work, that work's licence in `vendor/`.
- `python/`, `wheels/`: Python 3.14 and the packages the engine uses, so setup does not fetch them.
- `THIRD-PARTY-NOTICES.md`: everything here that belongs to someone else, with its licence.
- `MANIFEST.sha256`: the fingerprint of every file; setup checks it before it does anything.

## Your data

Everything that is yours is in `~/dungeonos/data` (jobs, saved modules, conversations), `~/dungeonos/settings.json`,
your work folders, and the PostgreSQL database `dungeonos`. `dungeonos export` writes all of it to one file.
`dungeonos uninstall` offers that export first, then removes the service, the database, the room image and the
folder. It leaves PostgreSQL, Docker, Ollama and your models alone and tells you how to remove them.

## When something goes wrong

`dungeonos status` first, then `dungeonos logs`. A module whose Test did not clear on your machine stays installed and
is listed as not tested. To report a problem, send the output of those two commands and, for a run, its folder under
`~/dungeonos/data/runtime/jobs/`. Use made-up data in anything you post.
