# dungeonOS

**Status: experimental preview.** The engine, the kernel, the 16 shipped modules, and the reproducible verification suite are in this repository, and the installers on the [releases page](https://github.com/agentisekai/dungeonOS/releases) carry these engine, kernel, and module files. Read **What is not done** before you rely on anything.

---

## What it is

`dungeonOS` runs a **level** as many small, airgapped **rooms** and checks every room with deterministic **gates** before its output can be used downstream (**Execution Fog of War**):

- **Room:** A stateless local-model or script step that sees only its own read-only input slice and schema contract (`@room` or `@transform`). Models answer one bounded question (a label from a list, or piece IDs) and never retype source quotes or compute totals.
- **Transformational gate (`@transform`):** Deterministic Python/Bash script that slices inputs, computes exact arithmetic, pastes verified quotes by ID, and joins results without a model.
- **Adversarial gate (locks):** Pure-Python checks (JSON schema, value/type maps, exact SHA-256 quote provenance) that refuse bad outputs before anything commits to SQLite.
- **Bounded Mind (`owl_mind.py`):** Fox chat runs per-turn statelessly through `BoundedMindHarness`—fast reflexes enter the same deterministic gate as model turns, and anything learned goes back to the library rather than rolling chat bloat.

---

## What's new (1 December 2026) & what you can use today

### 1. Python-as-Quest (`level.py` & Open-Run Engine)
All **16** shipped modules under `modules/` now include round-trip verified `level.py` Python programs (`2,296` rooms total). With `python_programs: true` and `python_programs_open_run: true`, a level is authored in plain Python and admitted once—one level, one database, one ledger—while every room still runs in its own sandbox behind its own gate:

```python
from dataclasses import dataclass
from dungeon import room, lock

@dataclass(frozen=True)
class OneLine:
    line: str

@dataclass(frozen=True)
class Verdict:
    kind: str

@room(
    "number_or_not",
    OneLine,
    Verdict,
    model="local-fast",
    gate=[lock("json_one_of", {"key": "kind", "allowed": ["number", "no-number"]}, path="out/answer.json")],
)
def number_or_not(one):
    """in/input.json has key "line". Does it state a number? Write out/answer.json."""

answers = number_or_not.map([OneLine(t) for t in lines])  # concurrent wave of gated rooms
```

### 2. 3-Model Resident Local Stack (`model_keep_alive: "30m"`)
`models.py` honors per-route or config `model_keep_alive` (`"30m"` recommended), keeping three specialist models simultaneously resident in **`8.89 GB` VRAM** on a single `16 GB` GPU:
- `local-fast` (`qwen3:4b`, `3.60 GB`, `think: false`) — routing, tagging, structured classification
- `local-code` (`qwen2.5-coder:3b`, `2.24 GB`, `think: false`) — Python/Bash synthesis
- `local-vision` (`gemma3:4b`, `3.05 GB`, `think: false`) — tile/blueprint inspection

### 3. Single-Codepoint Emoji Wire Protocol & SQLite GraphRAG (`graphrag_recall: true`)
Cleared calls can be serialized into a **13-symbol single-codepoint Unicode wire protocol** (`📦 📭 🧱 🧭 🔒 🔨 📤 🟢 🟡 🔴 💡 🔗 ✂`, `len(ch) == 1` in Python 3), scrubbed on ingest by `redact_pii()` (Microsoft Presidio with deterministic regex fallback), and indexed into zero-dependency **SQLite `FTS5` + recursive CTEs** (`graphrag_store.py`):
- **-23.0% fewer tokens than XML** on `qwen3:4b` (`2,011` vs. `2,612` tokens across 100 blocks).
- **`0.341 ms` p50** (`0.378 ms` p95) 3-hop retrieval across `150` unseen blocks (`1.00` recall@5, `0` negative false positives).

### 4. Deterministic Resume, Clean Boards & Python Runs Viewer
- **Deterministic Resume (`python_programs_resume: true`):** Caches verified `(room_name, input_hashes)` in `verified_cache.json` so resumed runs replay cleared rooms in **`0.0 s`** (`0.57 s` total vs. `7.22 s` cold = **12.7x faster**).
- **Clean Module Boards (`hide_ephemeral_run_levels: true`):** Hides ephemeral `prun_*` / `path_*` runs from the module list while keeping them inspectable in the built-in **Python Runs & Room Inspector** (`/python_viewer.js` and `GET /api/programs/runs/<run_id>/view`).

### 5. Plugin, CLI, MCP & Subscription Connectors
- **Plugins & CLI:** Stdio MCP (`bin/dungeonos-mcp`) for Claude Code and Codex, plus `dungeonos run "<request>" --file <material>`.
- **Remote & Web Chat MCP (`chat_connector.py`):** Streamable HTTP `/mcp` with OAuth 2.1 PKCE + local pairing codes (`sign_in_hosts` configurable).
- **Subscription & OpenAI-Compatible Routes:** CLI command routes (`codex`, `claude-code`) for Pathfinder planning / Player Two escalation, plus `/v1/chat/completions`.

---

## Documentation & Reproducible Verification

| Resource | What It Covers |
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
