# Swarm Diffusion and Pathfinder Routing: High-Concurrency Search with Compact Local Scouts

**Author:** Lex Fox  
**Date:** December 2026  
**Status:** Concept Paper 3 of 4 / Architectural RFC  

> **Disclosure & Intent:**  
> This concept paper was compiled and refined through iterative conversations with AI models, grounded in working local prototypes, tested deterministic gates, and internal test runs. It is published online to put these architectural ideas into public circulation and see how engineers, researchers, and builders react, critique, or fork them.  
> **Note on Public Scope:** While working prototypes and internal test datasets exist locally, this online write-up intentionally omits raw datasets, private logs, and formal benchmark tables—some components are tested in local runs, while broader cross-stack evaluations remain proposed next steps.

---

## Abstract

When an agentic system is asked to research an unmapped codebase, audit multi-modal architectural drawings, or verify facts across dozens of web sources, standard practice is to retrieve large chunks and stuff them into a frontier model's context window. This approach is expensive, slow, and prone to attention dilution and syndication echo chambers. This paper proposes **Swarm Diffusion → Pathfinder → Gate**, a three-stage search and discovery topology designed to pair with bounded execution kernels such as **DungeonOS**. Instead of a single large model reading massive documents, compact local scouts (`0.5B–4B` text and tile-based vision models) fan out concurrently across deterministic `<= 4 KB` slices, treating misses as cheap pruning telemetry before a deterministic **Pathfinder** menu-picker (with honest `not_covered` refusal) and a zero-dependency SQLite **GraphRAG** layer (`FTS5` + recursive CTEs) commit to a verified synthesis route.

---

## 1. Problem Statement: Why Giant Context Windows Fail at Discovery

Long-context models (`128K–2M` tokens) solve *capacity*, not *precision* or *provenance*. When raw web dumps, PDFs, or repository trees are concatenated into one prompt:

1. **Attention Dilution & Lost-in-the-Middle:** Relevant spans buried inside 50 KB of boilerplate HTML or repetitive logs are frequently skipped or misattributed.
2. **Prohibitive Cost & Latency for Exploratory Misses:** Paying frontier-model token rates to discover that 80% of retrieved pages are dead ends wastes both budget and wall-clock time.
3. **Syndication Echo Chambers:** Standard RAG pipelines treat five articles quoting the same upstream press release as five independent confirmations, inflating confidence in potentially wrong claims.
4. **Multimodal Token Explosion:** Passing high-resolution architectural sheets, UI screenshots, or scanned tables directly into large VLMs burns thousands of visual tokens per page, making broad visual sweeps impractical on local hardware.

**Swarm Diffusion + Pathfinder** inverts this pattern: treat unmapped corpora as **Fog of War** to be scouted cheaply. Compact `0.5B–4B` scouts fan out in parallel across tiny `<= 4 KB` slices and downscaled visual tiles to lift the fog, and **Pathfinder** only routes synthesis across spans that scouts have actually revealed and verified.

---

## 2. Core Architecture: Swarm Diffusion → Pathfinder → Gate

```mermaid
flowchart TD
    Q["Research / Discovery Goal"] --> F["Tiered Fetch Ladder\n(HTTP -> Local FTS -> Headless Browser)"]
    F --> S["Deterministic Slicer\n(<= 4 KB Text Slices / Downscaled Visual Tiles)"]
    S --> D["Phase I: Swarm Diffusion\n(Continuous-Batched 0.5B-1.7B Text + 0.8B-4B VLM Scouts)"]
    D -- "MISS (Cheap Telemetry)" --> L["Conversion Telemetry Log\n(Prune Dead Branch)"]
    D -- "HIT (Verified Span / Tile Coords)" --> C["Full-Res Crop / Span Lock"]
    C --> P["Phase II: Pathfinder Menu-Picker + SQLite GraphRAG\n(FTS5 + Recursive CTEs + not_covered Refusal)"]
    P --> G["Phase III: Deterministic Synthesis Gate\n(Strict Schema + Character Offsets)"]
```

| Stage | Primary Actor | Input Unit | Output Artifact | Failure Behavior |
|---|---|---|---|---|
| **Fetch & Slice** | Deterministic fetcher | URL, PDF, repo, or image sheet | `<= 4 KB` text slices or downscaled tiles | Escalate fetch tier (HTTP → FTS → headless) |
| **Phase I: Swarm Diffusion** | `0.5B–1.7B` text / `0.8B–4B` VLM scouts | Single slice or tile + single target query | `HIT` (exact span/coords) or `MISS` | Miss logged as pruning telemetry; raw dump discarded |
| **Phase II: Pathfinder & GraphRAG** | Menu-picker router + SQLite `FTS5`/CTE scorer | Verified hits + tested room menu | Dependency-ordered synthesis DAG or `not_covered` | Refuses unverified paths; penalizes echo domains |
| **Phase III: Exit Gate** | `span_lock.py` + JSON Schema | Candidate synthesis delta (`Δ`) | Committed `SQLite` state or `ANDON` halt | Freeze room state for Player Two inspection |

---

## 3. Concrete Mechanics

### 3.1 Tiered Fetch Ladder & `<= 4 KB` Deterministic Slicing

Retrieval follows a strict cost-escalating ladder:
1. **Fast HTTP + Local Full-Text Search (FTS):** Static pages, APIs, and local repositories are fetched and indexed without browser overhead.
2. **Lightweight Headless Browser (Fallback Only):** Invoked *only* when a page is JavaScript-gated or requires DOM rendering.
3. **Deterministic Slicing:** Before any model sees a single token, payloads are chunked into `<= 4 KB` slices with stable byte/character offsets. Models never receive raw 100 KB page dumps.

### 3.2 Continuous Batching on `16 GB` Local Hardware

Running 16 independent worker processes each loading its own model is impossible on consumer hardware. Instead, **Swarm Diffusion** serves a **single shared `0.5B–1.7B` text model** via continuous batching on a `16 GB` unified-memory or local GPU hub. Concurrent scout slots share the same weights in memory, turning multi-branch discovery into high-throughput batched inference with zero per-worker load overhead.

### 3.3 Multimodal Tile Scouting

For large visual artifacts—architectural plans, dense UI captures, or scanned engineering tables—passing full-resolution images to a frontier VLM is prohibitively slow. Swarm Diffusion applies a two-step visual funnel:

1. **Tile & Downscale:** Large sheets are split into overlapping tiles and downscaled to fit strict visual token budgets.
2. **Compact VLM Sweep (`0.8B–4B`):** Lightweight multimodal scouts (such as `SmolVLM`, `Qwen2.5-VL-3B`, `Qwen3.5` small multimodal variants, or `Gemma 3n`) scan each tile for a **single visual target** (e.g., *"locate the egress window schedule"* or *"find the error modal"*).
3. **Full-Resolution Crop on Hit:** Only tiles returning a verified hit trigger a full-resolution crop for downstream extraction.

### 3.4 Expected Failure as Signal

In traditional agent loops, a model returning "not found" feels like wasted work. In Swarm Diffusion, **scout misses are expected, cheap telemetry**:
* Dead branches are pruned immediately without storing raw page dumps.
* Repeated misses or formatting failures are recorded as structured conversion telemetry (`initial_error -> intervention -> passing_state`), informing better slicing heuristics or pre-gates.

### 3.5 Pathfinder Menu-Picker & Zero-Dependency SQLite GraphRAG

Once diffusion surfaces verified spans and visual coordinates, **Pathfinder** plans and picks—it does not do the work itself:
* **Menu Picker with Honest `not_covered` Refusal:** Pathfinder selects only from a **MENU of verified results** backed by tested rooms. If no tested room in the install can produce what was requested, Pathfinder explicitly returns `not_covered` with a reason rather than improvising an unverified pipeline.
* **DAG Firing:** Downstream synthesis rooms fire *immediately* as their specific preconditions clear, rather than waiting for an entire corpus sweep to finish.

At the same time, **Cross-Run GraphRAG** runs with zero external graph-database dependencies on plain **SQLite** (`research_blocks`, `research_concepts`, `edges`, and a trigger-synced `FTS5` virtual table `research_fts`):
* **Retrieval:** Seed blocks via `FTS5` BM25 ranking, then expand `1..4` hops via recursive SQLite CTEs behind a swappable `GraphRAGAdapter` interface (allowing drop-in Rust acceleration later).
* **Shared-Source Anchors vs. Independent Corroboration:** If five secondary blogs cite the exact same upstream press release or single GitHub issue, GraphRAG collapses them to a single provenance anchor rather than counting five independent confirmations.
* **Bridge-Term Minting & Domain Unreliability:** When two verified subgraphs fail to connect due to terminology drift, GraphRAG mints explicit bridge terms; domains that repeatedly produce contradicted claims accumulate higher unreliability weights over time.

---

## 4. Where This Could Break (Open Questions & Invitation to Critique)

1. **Cross-Slice Context Loss (`<= 4 KB` Boundary Blindness):** What happens when the answer to a query spans a `4 KB` slice boundary—for example, a table header in slice 3 and the matching row in slice 4? Overlapping windows help, but increase scout volume.
2. **Tiny-Model Recall Ceiling:** Can `0.5B–1.7B` scouts reliably recognize *implicit* relevance (where keywords don't match literally) without generating an unmanageable false-negative rate?
3. **Tile-Boundary Artifacts in Visual Scouting:** Downscaling dense CAD drawings or small-font schematics to fit `0.8B–4B` VLM token budgets may blur critical symbols below legibility, causing scouts to miss real hits before full-res cropping ever triggers.
4. **GraphRAG Provenance Gaming:** Detecting shared-source syndication works well when URLs or quotes match, but paraphrased AI-rewritten articles ("slop laundering") can look superficially independent unless semantic fingerprinting is strong.

Feedback, failure cases, and benchmark designs from local-LLM and GraphRAG builders are warmly invited.

---

## 5. Inspirations & Attribution

* **Diffusion & Parallel Search Metaphors:** Borrowing the intuition of exploring many noisy local hypotheses concurrently before collapsing onto a coherent trajectory.
* **GraphRAG & SQLite `FTS5` Simplicity:** Extending graph-based retrieval with source-independence grading on plain SQLite rather than requiring heavyweight graph clusters.
* **Continuous Batching & Compact VLMs:** Built around the practical capabilities of modern `0.5B–4B` open-weight text and vision-language models running on `16 GB` unified-memory hardware.
