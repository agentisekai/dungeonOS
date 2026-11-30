# DungeonOS one-machine preview

DungeonOS runs work as small gated steps ("rooms") on a model on your own machine. You talk to **Fox**, the
assistant at the front: Fox picks a tested module for the job, runs it in sealed rooms, and reports back.

This is a **preview for testers**. It is installed by a command, it is not signed, and it does not update itself.

## What you need

| | Minimum | Notes |
|---|---|---|
| System | Ubuntu 24.04 on x86_64: plain Linux, or Ubuntu inside WSL2 on Windows 11 | Ubuntu 22.04 is accepted but not proven |
| Graphics card | NVIDIA, 16 GB | The shipped modules are proven on `gpt-oss:20b`, which uses about 14.3 GB. Nothing smaller is proven |
| Memory | 32 GB | 100 sealed rooms are kept standing; lower `standing_rooms` in the settings on a smaller machine |
| Disk | 25 GB free | The model is 13.8 GB |

On Windows: install WSL2 and Ubuntu 24.04 first (`wsl --install -d Ubuntu-24.04` in an administrator terminal, restart if
asked), and the NVIDIA driver for Windows. Systemd must be on in Ubuntu (it is by default in Ubuntu 24.04 for WSL).

## Install

Inside Ubuntu:

```sh
tar -xzf dungeonos-preview-<version>.tar.gz
cd dungeonos-preview-<version>
./setup.sh
```

Setup asks five questions (where to keep its work, where the model server is, whether to download the model, which
folder Fox may read and write, whether to connect Claude Code or Codex), prints **everything it will fetch from the
internet with source and size**, and asks before it starts. Then, with no further question, it installs, starts the
engine, installs the shipped modules and runs one Test of each on your model. `./setup.sh --yes` takes every default.

When it finishes, open the address it prints (default `http://localhost:8090`) and talk to Fox.

## Every day

```sh
~/dungeonos/dungeonos start       # start the engine
~/dungeonos/dungeonos open        # open the console and chat with Fox in the browser
~/dungeonos/dungeonos status      # engine, model, modules, disk
~/dungeonos/dungeonos stop
~/dungeonos/dungeonos logs        # what the engine last said
~/dungeonos/dungeonos modules     # install and Test the shipped modules again
~/dungeonos/dungeonos export      # everything that is yours, in one file
~/dungeonos/dungeonos uninstall   # offers the export first
```

### Windows

Windows puts Ubuntu to sleep when nothing holds it open, and the engine sleeps with it. Either keep an Ubuntu
window open, or run `windows\Start-DungeonOS.ps1` from this folder (copy it to Windows first): it holds Ubuntu awake
in the background, starts the engine and opens the console. `windows\Stop-DungeonOS.ps1` lets it sleep again.

## Settings: one file

`~/dungeonos/settings.json`. Change it, then run `~/dungeonos/dungeonos apply`. Every location is a setting and the
default is this machine. `config/settings.example.json` in this folder shows all of them.

| Setting | Default | Meaning |
|---|---|---|
| `port` | 8090 | Console and engine on this machine. It listens on 127.0.0.1 only |
| `model_server` | `http://127.0.0.1:11434` | Where the model server is. Either an address on this machine, or `machine:<name>` for an approved machine |
| `model` | `gpt-oss:20b` | The model. The shipped modules are tested on this one; another model means running their Tests again, and they may not pass |
| `model_calls_at_once` | 2 | How many requests the engine sends the model server at once. A module should be tested at the setting it is used at |
| `work_folders` | one new folder | The only folders Fox may read and write |
| `pathfinder` | `on` | See below |
| `web_lookup_domains` | none | Domains Pathfinder's researcher may read. Empty: it stays off the web |
| `machines` | none | Approved machines, for more than one machine |
| `console_hosts` | none | This machine's own private-network names the console answers to |
| `cleanup` | probes 1 day | Old proof scratch folders are removed daily. Job records are kept unless `finished_job_days` is set |

### More than one machine

One engine does both layouts. In `machines`, list each approved machine once, with what it may be:

```json
"machines": [
  {"name": "gpu-box", "address": "gpu-box.example.internal", "roles": ["model"], "via": "ssh", "ssh_user": "me",
   "model_port": 11434, "local_port": 11500, "model_digest": ""}
],
"model_server": "machine:gpu-box"
```

`dungeonos apply` then creates and watches a link from this machine to that one. The engine itself still only talks to
127.0.0.1, so the sealed-room and model rules are the same as on one machine. `via` is `ssh` (keys set up by you; the
safe choice) or `tcp` (a plain forward, only for a private network that already authenticates its machines).
`model_digest` is the model's fingerprint as `dungeonos status` prints it: when set, a different model on the far
machine is reported.

Claude Code, Codex or another assistant on a different machine reaches this engine by address: run
`bin/dungeonos-mcp` with `DUNGEONOS_URL` set. Nothing in this bundle names a machine.

Not built in this preview: pairing from the console, and a check of which machine is calling the console. The
console listens on this machine only; publish it to other machines through your private network's own tool.

## Pathfinder is an unfinished alpha

When no tested module fits a request, Fox can try **Pathfinder**: it plans a few small steps, runs them in the same
sealed rooms behind the same gates, and saves a path that worked as a new module. It is included so you can try it,
and it is not finished. It may fail, and it may build something that is not what you asked for.

- Fox says so every time Pathfinder acts.
- Anything Pathfinder saves is marked as made by the alpha and untested. It is not used as a tested module until it
  passes a Test, and it never replaces a shipped module.
- It does not reach the web unless you list domains in `web_lookup_domains`. It sends nothing to an outside model.
- To switch it off: `"pathfinder": "off"` in the settings, then `dungeonos apply`. Fox then says that no saved module
  fits and names the modules it has.

## What is in the box

- `engine/`, `kernel/`: DungeonOS itself. MIT or Apache-2.0, at your choice (`LICENSE-MIT`, `LICENSE-APACHE`, `NOTICE`).
- `modules/`: the shipped modules, each with its level, a made-up sample, and, where it builds on someone else's
  work, that work's licence in `vendor/` and a `CREDITS.md`.
- `python/`, `wheels/`: Python 3.14 and the packages the engine uses, so setup does not fetch them.
- `THIRD-PARTY-NOTICES.md`: everything here that belongs to someone else, with its licence.
- `MANIFEST.sha256`: the fingerprint of every file; setup checks it before it does anything.

## Your data

Everything that is yours is in `~/dungeonos/data` (jobs, saved modules, conversations, settings the engine
generated), `~/dungeonos/settings.json`, your work folders, and the PostgreSQL database `dungeonos` (the job queue).
`dungeonos export` writes all of it to one file. `dungeonos uninstall` offers that export first, then removes the
service, the database, the room image and the folder. It leaves PostgreSQL, Docker, Ollama and your models alone and
tells you how to remove them. On Windows, copy the export out of Ubuntu before you remove Ubuntu itself.

## When something goes wrong

`dungeonos status` first, then `dungeonos logs`. A module whose Test did not clear on your machine stays installed
and is listed as not tested, with the reason. To report a problem, send the output of those two commands and, for a
run, its folder under `~/dungeonos/data/runtime/jobs/`.
