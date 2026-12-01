# dungeonOS Verification & Held-Out Benchmark Report

**Date:** 2026-12-01  
**Baseline hardware:** 16 GB VRAM laptop GPU running local Ollama (`qwen3:4b`, `qwen2.5-coder:3b`, `gemma3:4b` co-resident under `model_keep_alive: "30m"`; `gpt-oss:20b` as `local-main`).

Results below are split strictly into **Final-Version Verification** (testing the committed repository code) and **Brand-New Held-Out Tests** (unseen prompts, adversarial inputs, and synthetic fixtures created after development finished).

---

## 1. Final-Version Verification (Committed Repository)

| Check | Scope | Result | Timing / Notes |
|---|---|---|---|
| `python -m py_compile` | All `engine/dungeon_coordinator/**/*.py` (`222` files) | **PASS** (`0` failures) | Clean syntax across all engine modules |
| `node --check` | `engine/dungeon_coordinator/static/python_viewer.js` | **PASS** (`exit 0`) | Console viewer JS valid |
| Module `level.py` parity | All `16` `modules/*/level.py` scripts | **PASS** (`16/16` exit `0`) | Structural round-trip verified |
| `benchmarks/final_suite.py` | Wire escape/round-trip, PII redact + HTML, FTS5 + 3-hop CTE, Rust stub guard, cross-run ingest + resume cache | **PASS** (`5/5` tests) | `0.063 s` |

---

## 2. Brand-New Held-Out Tests (Unseen Inputs)

| Held-Out Suite | Target / Dataset | Result | Measured Metrics |
|---|---|---|---|
| `holdout/test_holdout_wire.py` | `50` unseen adversarial blocks (literal delimiters, UTF-8/CJK, embedded PII, empty optional fields) | **PASS** (`50/50`) | `0` lint errors, `0` PII leaks, HTML valid, `7.48 ms` |
| `holdout/test_holdout_graphrag.py` | `150` unseen blocks (`10` 3-hop causal chains + `120` distractors + `2` negative queries) | **PASS** | `49.66 ms` ingest (`176.0 KB`), `1.00` recall@5, `0` negative FPs, `p50=0.341 ms`, `p95=0.378 ms` |
| `holdout/test_holdout_structured_llm.py` | `10` unseen operational events on `qwen3:4b` (`think: false`, JSON schema `format` -> `encode_wire`) | **PASS** (`10/10`) | `0` lint errors, `81.9` avg tokens, `8.59 s` (`0.86 s`/task) |
| `holdout/test_holdout_live_8091.py` (Cold-chain + Resume + GraphRAG) | Unseen 2-room cold-chain triage level on `8091` (`local-fast`) | **PASS** | Cold `7.22 s` (`alert` -> `hold_shipment`); Resume `0.57 s` (`12.7x` faster, `replayed: [true, true]`); `5` GraphRAG hits |
| `holdout/test_holdout_live_8091.py` (Financial audit bounded smoke) | `fixtures/synthetic_books.json` (2-room open-run pattern on `local-fast`) | **ENDED** (`7.76 s`) | Gate passed (`match` / `same_vendor`); note below on small-model arithmetic |
| `holdout/test_holdout_live_8091.py` (Legal citation bounded smoke) | `fixtures/synthetic_shelf.json` (2-room open-run pattern on `local-fast`) | **ENDED** (`6.66 s`) | Gate passed (`answered_50_6h` / `answered`); note below on closed-book guards |

### Honest Coverage & Observations on Financial & Legal Modules

- **Full-module scope:** `modules/audit-bookkeeping/` (`143` rooms: `110` deterministic scripts + `33` model rooms) and `modules/legal-citation-check/` (`244` rooms: `164` deterministic scripts + `80` model rooms) were verified structurally (`level.py` -> `level.json` parity) and smoke-tested via bounded 2-room open runs on `8091`, not run across all `143` / `244` rooms end-to-end.
- **Why deterministic script guards matter on 4B models:** On the bounded 2-room smoke runs using `qwen3:4b` alone without deterministic Python guards, `qwen3:4b` missed a `421.50` vs. `412.50` digit transposition in `audit_smoke` and marked an out-of-corpus question as `answered` in `legal_smoke`. In the full `audit-bookkeeping` and `legal-citation-check` modules, deterministic script rooms perform all arithmetic comparisons and closed-book quote-ID checks so small models never compute totals or invent citations.
