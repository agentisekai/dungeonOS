# DungeonOS, Bounded Mind, and Swarm Execution: A Concept Paper Series

**Author:** Lex Fox  
**Date:** December 2026  
**Status:** Concept Paper Series / Architectural RFC  

> **Disclosure & Intent:**  
> These concept papers were compiled and refined through iterative conversations with AI models, grounded in working local prototypes, tested deterministic gates, and internal test runs. They are published online as architectural RFCs to put the ideas into public circulation and see how systems engineers, creative-tool builders, local-model practitioners, and researchers react, critique, or fork them.  
> **Note on Public Scope:** While working prototypes and internal test datasets exist locally, this online series intentionally omits raw datasets, private logs, and formal benchmark tables—some components are tested in local runs, while broader cross-stack evaluations remain proposed next steps.

---

## Series Breakdown (4 Papers)

Rather than publishing a single monolithic specification—which mixes four distinct engineering disciplines and encourages TL;DR bounce—the architecture is broken into **four self-contained concept papers**, ordered so the containment kernel and the **embedded-BMF-inside-the-app** thesis go out first:

| # | Title | Core Thesis | Primary Audience | File |
|---|---|---|---|---|
| **1** | **Bounded Execution for Unreliable AI Models: The DungeonOS Containment Kernel** | Reliability comes from Execution Fog of War, OS-level network isolation (air-gappable), immutable baselines, PII import redaction, deterministic lock families, SMED Player-Two batching, and Andon circuit breakers—not bigger prompts. | Systems engineers, AI infrastructure, security & dev-tooling | [01-dungeonos-containment-kernel.md](./01-dungeonos-containment-kernel.md) |
| **2** | **BMFs Inside the App: Can Embedded AI Subprocesses Make Up the Missing Toolsets of Photoshop?** | Creative suites don't lose to Photoshop on rendering—they lose on micro-tools. Embedding `0.5B–3B` BMFs *inside* the app as subprocesses (with Shaper Origin corrective envelopes and Andon auto-retract) plus MCP orchestration and BYOK/BME production economics reframes AI's role. | Creative-tool/CAD builders (Rust/Tauri), Photoshop-alternative devs, MCP authors | [02-bmfs-inside-the-app-creative-subprocesses.md](./02-bmfs-inside-the-app-creative-subprocesses.md) |
| **3** | **Swarm Diffusion and Pathfinder Routing: High-Concurrency Search with Compact Local Scouts** | Compact `0.5B–4B` local text and tile-vision scouts over `<= 4 KB` slices lift the Fog of War cheaply, feeding a Pathfinder menu-picker (`not_covered` refusal) and zero-dependency SQLite GraphRAG (`FTS5` + recursive CTEs). | Local LLM builders (`r/LocalLLaMA`), RAG/GraphRAG, search & research infra | [03-swarm-diffusion-pathfinder.md](./03-swarm-diffusion-pathfinder.md) |
| **4** | **Bounded Mind: Stateless Single-Turn Agents with Competing System 1 Incentives and Temporal Salience Decay** | Separating internal cognitive drives from external containment enables zero-RAM dormant NPCs, a Chronicler/Librarian continuity split, Epistemic Fog of War (movement-as-perception), and long-horizon simulation without context bloat. | Game devs (Godot, Bevy, Luanti/Minetest), multi-agent researchers, simulation & defense/finance modeling | [04-bounded-mind-cognitive-architecture.md](./04-bounded-mind-cognitive-architecture.md) |

---

## Accelerated Release Schedule (Priority on Papers 1 & 2)

1. **Week 1 (Day 1) — Paper 1: *The DungeonOS Containment Kernel***
   - **Why first:** Establishes the foundational thesis (3× Hermes Kanban failure -> Execution Fog of War -> BMFs + deterministic locks). Sets up the "BMF" vocabulary that Paper 2 builds on.
2. **Week 2 (Days 7–10 — PRIORITY RELEASE) — Paper 2: *BMFs Inside the App (Photoshop Missing Toolsets)***
   - **Why second (moved up):** Puts the high-signal **"AI as an embedded subprocess inside creative apps, not a sidebar chatbot"** thesis into public circulation right away while interest in local micro-models and Rust/Tauri creative tools is hot.
3. **Week 4 (+24 days) — Paper 3: *Swarm Diffusion & Pathfinder Routing***
   - **Why third:** Answers how `<= 4 KB` bounded rooms search large corpora and visual sheets on local `16 GB` hardware, backed by honest `not_covered` routing and plain SQLite GraphRAG.
4. **Week 6 (+38 days) — Paper 4: *Bounded Mind Cognitive Architecture***
   - **Why fourth:** Widens the series to game developers, interactive narrative directors, and predictive-modeling researchers.

---

## Pre-Release Tweeting Playbook

Yes—start tweeting **now** with short, punchy, single-idea hooks rather than waiting for all four papers to be polished. Tweeting early builds curiosity, timestamps the ideas publicly under **Lex Fox**, and gives you real-world signal on which framing resonates before each paper drops:

* **Days 1–3 (Before/With Paper 1):** Tweet the 3× Hermes Kanban war story (*"I rebuilt a Kanban board three times trying to get agents to use it reliably before realizing the fix wasn't a better board—it was never letting the agent see the whole board in the first place. Execution Fog of War."*)
* **Days 4–6 (Teasing Paper 2):** Tweet the Photoshop hook (*"Open-source creative apps don't lose to Photoshop on canvas rendering—they lose on 30 years of micro-tools. What if `0.5B–3B` BMFs embedded *inside* the app as subprocesses (with Shaper Origin corrective envelopes) can close that gap?"*)
* **Keep tweets strictly clean:** Never name NDA/client projects, internal hostnames, or private paths in threads or screenshots.

---

## Next Steps & What Needs Testing

These papers are published as **architectural RFCs**, not finished benchmark reports. The following experiments are the next concrete milestones—and external contributors are welcome to test, falsify, or open GitHub Issues on any of them:

1. **Embedded BMF Latency (`120 Hz` Stylus Budget — Paper 2):** Measure whether deterministic Rust vectoring heuristics can hold the `<= 8 ms` inner loop while `0.5B–3B` BMF subprocesses evaluate micro-regions asynchronously without making **Andon auto-retract** feel jittery.
2. **Compact Scout Recall Ceilings (`<= 4 KB` Slices — Paper 3):** Benchmark `0.5B–1.7B` text scouts and `0.8B–4B` tile-vision scouts on implicit relevance and small-symbol CAD/table legibility before triggering full-resolution crops.
3. **Controlled Containment Ablations (Papers 1 & 3):** Systematically disable `span_lock.py`, `chmod 444` read-only mounts, Presidio import redaction, and GraphRAG domain unreliability deltas to quantify hallucination escape rates and context growth.
4. **Polyglot & Multi-Library Stress Runs (Papers 1 & 2):** Run identical room manifests and lock specs across disparate languages and toolchains, tracking first-pass gate rates and conversion telemetry (`initial_error -> intervention -> passing_state`).
5. **Long-Horizon Incentive & Compression Stability (Paper 4):** Stress-test `<= 2 KB` epoch digests and competing System 1 drive weights over 50–200+ turn simulations for thrashing or critical-detail loss.

---

## Pre-Publish Privacy & NDA Checklist

Before releasing any of these files publicly, the following sanitization rules were applied:
- **Zero NDA / Proprietary References:** Internal client-sync tooling, proprietary AEC internal names, private network addresses, internal machine hostnames, and local workstation paths have been omitted.
- **Generalized Engineering Examples:** High-stakes CAD/AEC patterns in Paper 2 are framed strictly as general architectural principles (read-only snapshots, serialized execution leases, non-destructive deltas).
- **Explicit Experimental Scope:** All evaluation matrices and ablations are clearly labeled as proposed validation protocols rather than completed benchmark runs.
