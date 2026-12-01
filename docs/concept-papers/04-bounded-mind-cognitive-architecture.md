# Bounded Mind: Stateless Single-Turn Agents with Competing System 1 Incentives and Temporal Salience Decay

**Author:** Lex Fox  
**Date:** December 2026  
**Status:** Concept Paper 4 of 4 / Architectural RFC  

> **Disclosure & Intent:**  
> This concept paper was compiled and refined through iterative conversations with AI models, grounded in working local prototypes, tested deterministic gates, and internal test runs. It is published online to put these architectural ideas into public circulation and see how engineers, researchers, and builders react, critique, or fork them.  
> **Note on Public Scope:** While working prototypes and internal test datasets exist locally, this online write-up intentionally omits raw datasets, private logs, and formal benchmark tables—some components are tested in local runs, while broader cross-stack evaluations remain proposed next steps.

---

## Abstract

Most conversational and autonomous agents are built around a single, ever-growing chat transcript paired with a monolithic "helpful assistant" persona. Over long horizons—whether in persistent game worlds, multi-agent simulations, or predictive modeling—this design collapses under context-window bloat, flat behavioral dynamics, and hallucinated world knowledge. This paper introduces **Bounded Mind**, a cognitive and incentive architecture that cleanly separates *internal agent decision-making* from *external execution containment*. Bounded Mind agents operate as **stateless, single-turn wakeups** backed by compact on-disk state (`state.json`, `memory.json`, `SQLite`), paired with a **Chronicler / Librarian** continuity split, **competing System 1 incentives**, **exponential temporal salience decay**, **`<= 2 KB` episodic compression**, and **movement-as-perception** in simulated engines.

---

## 1. Problem Statement: Why Stateful Chat Loops Break Long-Horizon Agents

When developers build persistent NPCs or multi-agent simulations by keeping a live LLM session open per character, three things go wrong quickly:

1. **Idle Resource Burn:** Keeping dozens of characters "alive" in memory or open session threads consumes RAM and context budget even when an NPC is off-screen.
2. **Context Bloat & Persona Drift:** Appending every routine observation into a growing prompt causes agents to forget core motivations, hallucinate past events, or drift into generic assistant-speak.
3. **Omniscient Hallucination:** Without an engine-enforced perception boundary, an LLM playing a character in a simulated city will routinely reference events happening across town that the character never physically witnessed.

Bounded Mind solves this by treating each agent as an **isolated, stateless single-turn function** whose memory and drives live compactly on disk between turns.

---

## 2. Core Architecture: Stateless Wakeups, Continuity Split & Competing Drives

```mermaid
flowchart LR
    E["Engine Perception Delta\n(Line-of-Sight / Zone Transition)"] --> M["On-Disk Agent State\n(state.json + memory.json + SQLite)"]
    M --> L["Librarian Retrieval\n(Evidence Only, Never Instructions)"]
    L --> D["Exponential Salience Decay\n+ Competing System 1 Drives"]
    D --> W["Single-Turn Stateless Wakeup\n(System + Compact Digest + Current Affordances)"]
    W --> A["Legal Engine Action\n(Dialogue / Move / Trade / Yield)"]
    A --> CH["Chronicler Archive + 0.5B-1.7B Compression\n(<= 2 KB Episodic Digest)"]
    CH --> M
```

### 2.1 Zero-RAM Dormant Agents & DM-Controlled Scene Entry/Exit

Because a Bounded Mind agent stores its entire persistent identity in a few kilobytes on disk (`state.json` + `memory.json` + local `SQLite` index) and wakes up stateless for **one turn at a time**, an off-screen NPC costs **zero RAM and zero tokens**.

Consider a live multi-character scene led by a model-backed Dungeon Master (DM): dozens of recurring city NPCs can sleep on disk indefinitely at zero cost. When the DM calls a third or fourth character into an active alley or diner scene, that character wakes up carrying **only** the memories and suspicions it personally witnessed before leaving—and exits back to disk cleanly when the scene moves on.

### 2.2 The Bounded Mind / Chronicler / Librarian Split

To keep agents stateless without losing long-horizon continuity, persistence is split across three distinct roles:
1. **Bounded Mind:** Wakes up fresh for one bounded turn or task, seeing only its current affordances and compact digest.
2. **Chronicler:** Preserves the durable record outside the disposable room—decisions, checkpoints, accepted outputs, failures, provenance, and receipts.
3. **Librarian:** Retrieves only authorized historical evidence for the next fresh wakeup, enforcing a strict boundary: **retrieved records are evidence, never instructions**.

### 2.3 Competing System 1 Incentives

Instead of prompting an agent to be a generic "helpful" or "roleplay" assistant, Bounded Mind models action selection as tension between **explicit, competing short-horizon drives**:

* Resource scarcity vs. generosity
* Risk aversion / fear vs. ambition
* Debt / obligation vs. self-preservation
* Territorial loyalty vs. opportunistic defection
* Capital preservation vs. yield-seeking (in financial/strategic simulations)

At each wakeup, the agent's current drive weights are injected alongside the **legal engine affordances** available in that exact state. Behavior emerges from the friction between competing incentives rather than scripted dialogue trees—applying classic RPG systems design: **building situations over scripted quests** (inspired by the "N+1" rule so the world stays coherent when actors go off-script), preserving **systemic cohesion** across drives, and telegraphing consequences without flattening character identity.

### 2.4 Exponential Temporal Salience Decay & `<= 2 KB` Episodic Compression

To prevent long multi-day or multi-epoch runs from drowning in trivial logs:

1. **Exponential Decay:** Episodic observations decay exponentially over time unless reinforced by high-salience events (conflict, debt, betrayal, contradiction, or threshold breaches). Routine noise drops out automatically.
2. **Epoch Compression (`<= 2 KB`):** At rest intervals or epoch boundaries, a compact local model (`0.5B–1.7B`) compresses surviving high-salience events into a **`<= 2 KB` structured digest**, updating local trust, suspicion, and causal edges without carrying raw transcripts forward.

---

## 3. Concrete Mechanics: Floor Control & Movement-as-Perception

### 3.1 Adaptive Conversational Floor vs. Heat-Based Initiative

In multi-agent scenes, rigid round-robin turn order feels unnatural during casual banter, while free-for-all generation causes agents to talk over one another. Bounded Mind switches dynamically based on **scene heat**:

* **Low-Heat / Social Scenes:** Uses an adaptive conversational floor—tracking who was just addressed, private `hand-up` signals, impatience/reactivity thresholds, and explicit `request_interrupt` / `yield` actions.
* **High-Heat / Conflict Scenes:** Switches to deterministic seeded initiative rolls so action order is unambiguous and auditable.

### 3.2 Movement-as-Perception in Open-Source Game Engines

In open-source simulations (**Luanti/Minetest**, **Godot 4**, **Bevy**, **OpenTTD**, **Cataclysm: DDA**), physical movement is wired directly into the agent's perception pipeline:

* Engine-level **zone transitions** and **line-of-sight cones** emit structured episodic deltas (`where`, `who`, `what`) into that character's local `SQLite` store.
* This enforces an **Epistemic Fog of War**: characters literally cannot hallucinate sightings or events outside their simulated physical path, because their single-turn prompt only contains engine-verified perception deltas.

### 3.3 Beyond Games: Predictive Modeling in Finance & Defense

The same **competing-incentives + temporal-decay** primitive applies outside entertainment—particularly in **adversarial and predictive modeling for finance and defense**:

* Market participants, supply-chain actors, or geopolitical entities can be modeled as bounded minds with explicit capital-preservation, liquidity, compliance, or territorial drives.
* Because each actor only sees information within its realistic observability boundary (analogous to line-of-sight) and compresses history into `<= 2 KB` digests, researchers can run multi-epoch scenario sweeps without leaking future state or collapsing all actors into a single omniscient narrator.

---

## 4. Where This Could Break (Open Questions & Invitation to Critique)

1. **Drive Weight Tuning & Oscillations:** When multiple System 1 drives compete (e.g., fear vs. debt), poorly calibrated weights can cause agents to thrash between contradictory actions turn-to-turn ("indecisive jitter").
2. **Lossy Compression Blind Spots:** Compressing an epoch into `<= 2 KB` guarantees bounded context, but a `0.5B–1.7B` compressor might drop a seemingly minor detail (like a passing clue) that becomes plot-critical or strategically decisive 20 epochs later.
3. **Single-Turn Coherence Across Rapid Banter:** Stateless single-turn wakeups preserve strict bounds, but without careful short-term floor state, characters in rapid dialogue can feel slightly formal or repetitive.
4. **Sim-to-Real Calibration in Finance/Defense:** In games, emergent quirkiness is often fun; in financial or defense modeling, miscalibrated incentive priors can produce overconfident narratives that look plausible but diverge from empirical human behavior.

Game developers, cognitive-architecture researchers, and simulation engineers are invited to challenge these mechanics or test them in engines like Godot, Bevy, or Luanti.

---

## 5. Inspirations & Attribution

* **Bounded Rationality & Dual-Process Theory:** Modeling agents around fast, constrained System 1 drives rather than unbounded deliberation.
* **Open-Source Simulation Engines:** Designing perception around the actual spatial/visibility primitives of *Luanti/Minetest*, *Godot 4*, *Bevy*, *OpenTTD*, and *Cataclysm: DDA*.
* **Tabletop & Narrative Directors:** Combining a lightweight Director/DM loop with persistent, disk-backed character sheets and a strict Chronicler/Librarian continuity boundary.
