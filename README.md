# dungeonOS

**Status: experimental preview.** The engine, the kernel, the 16 shipped modules, and the reproducible verification suite are in this repository, and the installers on the [releases page](https://github.com/agentisekai/dungeonOS/releases) carry these engine, kernel, and module files. Read **What is not done** before you rely on anything.

---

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
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Open-run state machine, 13-symbol wire schema, SQLite GraphRAG, deterministic resume, and viewer endpoints |
| [docs/INSTALL.md](docs/INSTALL.md) | Linux / WSL2 / Mac VM setup, `settings.json`, `model_keep_alive`, and 3-model + Codex config |
| [skills/dungeon-programs/SKILL.md](skills/dungeon-programs/SKILL.md) | Authoring and running `@room` / `@transform` Python levels |
| [benchmarks/README.md](benchmarks/README.md) | How to run the final-version & held-out verification suites (CPU-only, Ollama, live server) |
| [benchmarks/REPORT.md](benchmarks/REPORT.md) | Full 2026-12-01 final-version + unseen held-out benchmark results and honest scope notes |
| [dungeonos-gates](https://github.com/agentisekai/dungeonos-gates) | Bundled in [`gates/`](gates/) — standalone SHA-256 quote-lock library and CLI |

Verify that an install matches this repository file for file (`439` files across `engine/`, `kernel/`, `modules/`):

```bash
python3 tools/verify_install.py ~/dungeonos
```

---

## What was measured

**Hardware:** Single `16 GB` NVIDIA laptop GPU running local Ollama. **All 2026-12-01 suites are reproducible directly from [`benchmarks/`](benchmarks/).**

| Benchmark / Suite | Scope | Measured Result |
|---|---|---|
| **112-room `writing-and-editing` A/B** | Full `112/112` rooms live (`0` retries) | **`46.5 s`** on `local-fast` (`qwen3:4b`) vs. **`475.4 s`** on `local-main` (`gpt-oss:20b`) (**10.2x faster**) |
| **Repo Integrity & `level.py` Parity** | `222` `.py` files, viewer JS, `16` `modules/*/level.py`, `439` manifest files | **`0`** syntax errors, **`16/16`** `level.py` clean, `SAME ENGINE` (`c5309d44b44f`) |
| **Final-Version Core Suite (`final_suite.py`)** | `emoji_bridge`, `graphrag_store`, `cross_run_recall` | **`5/5` pass** in `0.063 s` |
| **Held-Out Wire Stress (`test_holdout_wire.py`)** | `50` unseen adversarial blocks (delimiters, UTF-8/CJK, embedded PII) | **`50/50` pass** (`0` lint errors, `0` PII leaks, `7.48 ms`) |
| **Held-Out GraphRAG (`test_holdout_graphrag.py`)** | `150` unseen blocks (`10` 3-hop chains + `120` distractors + `2` negative queries) | **`1.00` recall@5**, `0` negative FPs, **`0.341 ms` p50** / `0.378 ms` p95 |
| **Held-Out Structured LLM (`test_holdout_structured_llm.py`)** | `10` unseen operational tasks on `qwen3:4b` (`format` -> `encode_wire`) | **`10/10`** (`0` lint errors, `81.9` avg tokens, `8.59 s`) |
| **Held-Out Live Open-Run + Resume (`test_holdout_live_8091.py`)** | Unseen 2-room cold-chain triage + GraphRAG + replay | Cold **`7.22 s`** -> Resume **`0.57 s`** (**12.7x faster**, `replayed: [true, true]`), `5` GraphRAG hits |
| **20B Baseline Modules (29 Nov 2026)** | `11` modules (`44`–`200` steps) on `gpt-oss:20b` | `100/100` steps in `40–46 s`; planted accounting faults flagged and sign-off refused |

---

## What is not done

- **Installers & OS support:** Installers are unsigned (`SHA-256` checksums provided on releases). Native Linux and Windows 11 (WSL2) share one `setup.sh` package; macOS runs via Linux VM (`--model-link` to Metal Ollama). Native one-click `.exe`/`.dmg` wrappers are not yet built.
- **Full live module coverage:** Only `writing-and-editing` (`112/112` rooms) has been run end-to-end live on the new Python engine. `audit-bookkeeping` (`143` rooms) and `legal-citation-check` (`244` rooms) are structurally verified (`level.py` parity) and bounded smoke-tested on synthetic fixtures, not run full end-to-end live yet.
- **Pathfinder is in beta:** Route picking and `not_covered` refusal are active, while full multi-run crystallization and concurrency coverage are still in testing.
- **JavaScript pre-gate:** Python and Bash coding rooms clear end-to-end; `.js` rooms hold in pre-gate until `node` is baked into the `dungeon-runtime-v1` Docker image.
- **Fox fallback routing:** Deterministic reflexes and `BoundedMindHarness` gating run on every turn, while non-reflex fallback turns still target `local-main` (`gpt-oss:20b`) by default.
- **Legacy engine test suite:** The pre-existing legacy suite is not published (`34` pre-existing failures; `2,100+` pass).

---

## How to help

This is early and built on one person's own AI subscriptions and local machines—help is welcome where it can be used well:
- Try [`dungeonos-gates`](https://github.com/agentisekai/dungeonos-gates) and open an issue on any quote it misses or wrongly refuses.
- Run [`benchmarks/`](benchmarks/) on your own GPU/CPU and report numbers or failures.
- Contribute a module (see [CONTRIBUTING.md](CONTRIBUTING.md)) or support compute time on [Ko-fi](https://ko-fi.com/agentisekai).

## Links

- Support the work: [ko-fi.com/agentisekai](https://ko-fi.com/agentisekai)
- Video: [youtube.com/@AgentIsekai](https://www.youtube.com/@AgentIsekai)

## Licence

Licensed under either the MIT licence or the Apache License, Version 2.0, at your option.  
Copyright (c) 2026 agentIsekai.

The finance modules wrap scripts from [alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills) (MIT) and use [openaccountant/skills](https://github.com/openaccountant/skills) (MIT) as checklists.

Built with the help of AI coding agents and open-weight local models. See [CREDITS.md](CREDITS.md).
