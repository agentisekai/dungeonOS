# dungeonOS preview: install and use

dungeonOS runs a level as many small gated steps ("rooms"): a local model tries each room first, and a gate checks every
room before its result may be used. Pathfinder picks the route through the installed modules for each request.

You use it from **Claude Code or Codex, through the plugin**, or from **the command line**. The plugin makes the agent
send the problem through the sealed rooms and let the local model try first, instead of solving it itself; the agent
steps in only where a room is refused, and picks the next path.

Which model answers in rooms, which model or agent plans, and whether anything may leave your machine are **your
settings**. The defaults keep everything on your own machine with your own Ollama model; that is a default, not a rule.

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

Setup asks where to keep its work, where your Ollama is, **which of its models to use**, which folder the engine may
read and write, and whether to register the plugin with Claude Code and Codex. If no Ollama answers it says so and
offers to install it, then asks which model to fetch and shows the size; it never installs or fetches without a yes.
It **prints everything it will fetch from the internet with source and size, and asks before it starts**. Then it
installs, starts the engine, installs the modules and runs one Test of each on your model. `--yes` takes every default
without asking (and then installs no Ollama and fetches no model); `--help` lists every option.

## Use it

**From Claude Code or Codex.** Setup registers the plugin as `dungeon-os-local` (or run `~/dungeonos/dungeonos connect`).
It serves seven tools; the first, `pathfinder_path`, takes any request. Ask the agent for the job in plain words and
give it the material; it sends the request through the rooms and reports what the gates decided.
`~/dungeonos/dungeonos connect --full` registers every engine tool instead (building, testing and repairing modules).
The plugin talks to the engine on this machine only.

**From the command line.**

```sh
~/dungeonos/dungeonos run "Total what we paid each contractor this year and tell me who needs a 1099-NEC" --file payments.json
~/dungeonos/dungeonos run --read <id>          # read a run again, or one started with --no-wait
~/dungeonos/dungeonos run "..." --plan-only    # the plan and the finish line, nothing run
~/dungeonos/dungeonos run "..." --module <id> --file notes.md    # run one named module
~/dungeonos/dungeonos modules --list           # what is installed
```

`run` prints the route Pathfinder chose, each step as it happens, the result, and where the record is. A run that
does not clear is reported as **not cleared**, with the room and the check that stopped it. A refused room holds back
only the rooms that depend on it; the others finish.

**Everything else.**

```sh
~/dungeonos/dungeonos status      # engine, model, modules, disk
~/dungeonos/dungeonos start | stop | logs
~/dungeonos/dungeonos modules     # install and Test the shipped modules again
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
| `pathfinder_planner`, `pathfinder_planners` | `rooms`, none | Who plans for Pathfinder: `rooms` (small rooms on the local model), or a planner you define: a command (for example the command line of an agent you are signed in to) or a model route. Pathfinder was designed to be planned by a strong model; the local rooms are the fallback |
| `pathfinder_planner_sees` | `request+menu` | What the planner is shown: `request`, `request+menu` or `request+menu+documents` |
| `reask_models` | none | Models a refused room may be re-asked on, in order |
| `extra_models` | none | More model routes by name: another Ollama model, or an agent you are signed in to (see below) |
| `privacy_mode` | `off` | `on`: nothing may leave this machine, whatever a module or a route says |
| `plugin_tools` | `default` | What the plugin serves: `default` (Pathfinder, modules, status) or `full` (every engine tool) |
| `pathfinder` | `on` | `off` removes Pathfinder: only named modules run |
| `unobstructed_rooms`, `start_at_failed_room` | `all`, `true` | A refused room holds back only the rooms that depend on it, and a run can be continued from the room that failed |
| `script_fixable_replies` | `true` | A reply a script can put right is put right instead of refused |
| `model_calls_at_once`, `standing_rooms`, `rooms_in_motion` | 2, 100, 4 | Speed settings. A module should be tested at the setting it is used at |
| `work_folders` | one new folder | The only folders the engine may read and write |
| `web_lookup_domains` | none | Domains Pathfinder's researcher may read. Empty: it stays off the web |
| `machines` | none | More than one machine (below) |
| `port` | 8090 | The engine listens on this machine only |
| `cleanup` | scratch 1 day | Old proof scratch folders are removed daily. Run records are kept unless `finished_job_days` is set |
| `python_programs` | `false` | `true` enables Python level execution (`POST /api/programs/run`) |
| `python_programs_open_run` | `false` | `true` admits a Python level once and feeds all rooms into one open run |
| `python_programs_resume` | `false` | `true` enables deterministic replay via `resume_from: "prun_..."` |
| `graphrag_recall` | `false` | `true` auto-ingests cleared calls into SQLite `FTS5` + CTE GraphRAG and enables `/api/graphrag/*` |
| `hide_ephemeral_run_levels` | `false` | `true` keeps `prun_*` and `path_*` ephemeral levels out of `/api/dungeon-map/boards` |
| `model_keep_alive` | `"5m"` | Default Ollama `keep_alive` duration (e.g. `"30m"` to keep resident models warm) |

### Another model or an agent

`extra_models` (or `models`) takes routes in the engine's own form; `pathfinder_planners` names who may plan. A 3-model always-resident local stack (~8.9 GB VRAM total) plus Codex CLI planner:

```json
"model_keep_alive": "30m",
"models": {
  "local-fast": {"provider": "ollama", "model": "qwen3:4b", "endpoint": "http://127.0.0.1:11434", "inference_enabled": true, "think": false, "options": {"num_ctx": 4096, "num_predict": 256}},
  "local-code": {"provider": "ollama", "model": "qwen2.5-coder:3b", "endpoint": "http://127.0.0.1:11434", "inference_enabled": true, "think": false, "options": {"num_ctx": 4096, "num_predict": 512}},
  "local-vision": {"provider": "ollama", "model": "gemma3:4b", "endpoint": "http://127.0.0.1:11434", "inference_enabled": true, "think": false, "options": {"num_ctx": 4096, "num_predict": 512}}
},
"pathfinder_planners": {
  "codex": {"kind": "command", "argv": ["codex", "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral", "-"], "prompt": "stdin", "answer": "stdout", "timeout_seconds": 180}
},
"pathfinder_planner": "codex"
```

Not finished: only the local Ollama route and the local planner are proven in this preview. Planning by an agent's
command line exists in the engine and was not run for this release.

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
`tcp` (a plain forward, for a private network that already authenticates its machines). An agent on a different
machine reaches this engine by address: run `bin/dungeonos-mcp` with `DUNGEONOS_URL` set.

## Pathfinder is unfinished

Pathfinder reads a request, picks from the installed modules and rooms, states a finish line, tries the thinnest route
first and then fills in, and keeps a path that cleared as a new module. It may fail, and it may build something that
is not what you asked for.

- Its result says so: what it made that is untested or drafted is marked.
- A module it keeps is not used as a tested module until it passes a Test, and it never replaces a shipped module.
- It does not reach the web unless you list domains in `web_lookup_domains`.
- With the local rooms as planner it is weaker than with a strong planner; which planner is a setting.

## Not finished

- Unsigned; no updates (run a newer installer over the old one; it keeps your settings and data).
- Proven with `gpt-oss:20b` on a 16 GB NVIDIA card. Other models, cards and plain Linux without WSL are not proven.
- Installing Ollama and fetching a model from the installer has not been run end to end.
- An outside planner for Pathfinder, re-asking a refused room on another model, and pairing machines are settings or
  designs that were not run for this release.
- Grill Me (a question session that settles a plan) and its module To Tickets are a preview: To Tickets works on made-up
  plans, its blockers are not always right on larger plans, and a reply can get stuck.
- Continuing a refused normal-use run from the failed room is proven in tests only.
- The engine also serves a web page with a conversation view and a level map. They are unfinished and are not part of
  this release.

## What is in the box

- `engine/`, `kernel/`: dungeonOS itself. MIT or Apache-2.0, at your choice (`LICENSE-MIT`, `LICENSE-APACHE`, `NOTICE`).
- `modules/`: the shipped modules, each with its level, a made-up sample, its `CREDITS.md`, and, where it builds on
  someone else's work, that work's licence in `vendor/`.
- `python/`, `wheels/`: Python 3.14 and the packages the engine uses, so setup does not fetch them.
- `THIRD-PARTY-NOTICES.md`: everything here that belongs to someone else, with its licence.
- `MANIFEST.sha256`: the fingerprint of every file; setup checks it before it does anything.

## Your data

Everything that is yours is in `~/dungeonos/data` (jobs, saved modules, Pathfinder's paths), `~/dungeonos/settings.json`,
your work folders, and the PostgreSQL database `dungeonos`. `dungeonos export` writes all of it to one file.
`dungeonos uninstall` offers that export first, then removes the service, the database, the room image and the
folder. It leaves PostgreSQL, Docker, Ollama and your models alone and tells you how to remove them.

## When something goes wrong

`dungeonos status` first, then `dungeonos logs`. A module whose Test did not clear on your machine stays installed and
is listed as not tested. To report a problem, send the output of those two commands and, for a run, its folder under
`~/dungeonos/data/runtime/jobs/`. Use made-up data in anything you post.
