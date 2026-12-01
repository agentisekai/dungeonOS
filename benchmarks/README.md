# dungeonOS Benchmarks & Held-Out Verification

This directory contains **final-version verification** tests and **brand-new held-out (unseen) tests** for the `dungeonOS` Python engine, Single-Codepoint Emoji Wire Protocol (`emoji_bridge.py`), Modular SQLite GraphRAG (`graphrag_store.py`), and Cross-Run Recall / Deterministic Resume (`cross_run_recall.py`).

Development and intermediate tuning scripts are intentionally excluded. All tests import directly from `../engine/dungeon_coordinator/`.

## 1. CPU-Only Tests (No GPU or Server Required)

Run from the repository root:

```bash
python3 benchmarks/final_suite.py
python3 benchmarks/holdout/test_holdout_wire.py
python3 benchmarks/holdout/test_holdout_graphrag.py
```

## 2. Local Ollama Held-Out Structured LLM Test

Requires a running local Ollama instance (default `http://127.0.0.1:11434`) with `qwen3:4b` pulled (override via `OLLAMA_URL` and `OLLAMA_FAST_MODEL`):

```bash
python3 benchmarks/holdout/test_holdout_structured_llm.py
```

## 3. Live `dungeonOS` Server Held-Out Suite

Requires a running `dungeonOS` server with `python_programs`, `python_programs_open_run`, `graphrag_recall`, and `python_programs_resume` enabled (default `http://127.0.0.1:8091`, override via `DUNGEONOS_URL`):

```bash
python3 benchmarks/holdout/test_holdout_live_8091.py
```

## Fixtures

All fixtures under `benchmarks/fixtures/` (`synthetic_books.json`, `synthetic_shelf.json`) are 100% synthetic data created for independent verification.
