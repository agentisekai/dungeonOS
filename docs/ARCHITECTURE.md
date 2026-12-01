# dungeonOS Architecture & Wire Schemas

## 1. Python-Driven Open-Run Engine (`python_programs` + `python_programs_open_run`)

A level is an ordinary Python file using typed frozen dataclasses, `@room` (bounded model question behind a gate), `@transform` (deterministic script), and `wave([...])` / `.map(...)` for concurrent execution.

- **Single open run:** When `python_programs_open_run: true`, a program is admitted once (`room_01`) and all subsequent calls feed into the same job, event log, `level-store.sqlite`, and `rooms-ledger.json`.
- **Deterministic resume (`python_programs_resume: true`):** Passing `"resume_from": "prun_<id>"` to `POST /api/programs/run` replays cleared single-room calls whose `(room_name, input_hashes)` match `<resume_from>/verified_cache.json` (`replayed: true`, `run_seconds: 0.0`).
- **Clean module list & HTML viewer (`hide_ephemeral_run_levels: true`):** Ephemeral `prun_*` and `path_*` levels are separated out of `GET /api/dungeon-map/boards` into `ephemeral_boards`. Any run can be inspected in a CSS-tokenized HTML viewer at `GET /api/programs/runs/<run_id>/view`.

## 2. Single-Codepoint Wire Protocol (`engine/dungeon_coordinator/emoji_bridge.py`)

To avoid variation-selector drift (`U+FE0F`) and XML/HTML bracket collisions (`<`, `>`, `&`), cross-run context and viewer payloads use 13 strictly single-codepoint Unicode symbols (`len(ch) == 1` in Python 3):

| Symbol | Codepoint | Role | HTML Class / Attr |
|---|---|---|---|
| `📦` | `U+1F4E6` | Open bounded block (`dungeon=`, `level=`, `room=`) | `<section class="dsh-frame">` |
| `📭` | `U+1F4ED` | Close bounded block | `</section>` |
| `🧱` | `U+1F9F1` | Escape prefix for literal protocol symbols | Decoded literal |
| `🧭` | `U+1F9ED` | Route / traversal breadcrumb | `<nav class="dsh-route">` |
| `🔒` | `U+1F512` | Room state / PII-redacted context | `<aside class="dsh-state">` |
| `🔨` | `U+1F528` | Command / tool invocation | `<pre class="dsh-cmd">` |
| `📤` | `U+1F4E4` | Output / retrieved evidence | `<output class="dsh-out">` |
| `🟢` / `🟡` / `🔴` | `U+1F7E2` / `U+1F7E1` / `U+1F534` | Verified / Pending / Error | `data-status="ok\|warn\|err"` |
| `💡` | `U+1F4A1` | Synthesis note / `concepts:...` line | `<div class="dsh-note">` |
| `🔗` | `U+1F517` | Source reference / Entity ID | `<a class="dsh-ref">` |
| `✂` | `U+2702` | Inline concept separator | Normalized SQLite rows |

All payloads pass through `redact_pii()` (Microsoft Presidio + deterministic regex fallback) prior to wire encoding or database ingestion, and `render_html()` escapes all text via `html.escape()` with `:root[data-theme="midcentury"|"terminal"]` CSS custom properties.

## 3. Modular Cross-Run GraphRAG (`graphrag_recall: true`)

Implemented behind the swappable `GraphRAGAdapter` interface in `engine/dungeon_coordinator/graphrag_store.py` and `cross_run_recall.py`:

- **Tables in `<runtime>/graphrag/cross_run.sqlite`:**
  - `research_blocks` (`block_id`, `dungeon`, `level`, `room`, `created_at`, `raw_wire`)
  - `research_concepts` (`concept`, `block_id`, `source_ref`, `status`)
  - `edges` (`from_concept`, `to_concept`, `relation`, `block_id`)
  - `research_fts` (`FTS5` virtual table synced via triggers for BM25 ranking)
- **Retrieval:** Seed blocks via `FTS5` BM25, then expand `1..4` hops via recursive SQLite CTEs and return compact `📦…📭` wire blocks.
- **HTTP Endpoints:**
  - `GET /api/graphrag/status` — returns `{enabled, blocks, concepts, edges, db_bytes}`.
  - `POST /api/graphrag/query` — accepts `{"query": "...", "hops": 2, "limit": 5}` and returns `{query, hops, count, query_ms, blocks}`.
- **Swappable Rust backend:** `RustGraphRAGStubAdapter` defines the drop-in contract for an embedded Rust GraphRAG engine (`graphrag-rs`, `EdgeQuake`, or `OverGraph`).
