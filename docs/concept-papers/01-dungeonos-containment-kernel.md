# Bounded Execution for Unreliable AI Models: The DungeonOS Containment Kernel

**Author:** Lex Fox  
**Date:** December 2026  
**Status:** Concept Paper 1 of 4 / Architectural RFC  

> **Disclosure & Intent:**  
> This concept paper was compiled and refined through iterative conversations with AI models, grounded in working local prototypes, tested deterministic gates, and internal test runs. It is published online to put these architectural ideas into public circulation and see how engineers, researchers, and builders react, critique, or fork them.  
> **Note on Public Scope:** While working prototypes and internal test datasets exist locally, this online write-up intentionally omits raw datasets, private logs, and formal benchmark tables—some components are tested in local runs, while broader cross-stack evaluations remain proposed next steps.

---

## Abstract

Modern autonomous systems routinely fail when unconstrained large language models (LLMs) are granted open-ended control over mutable workspaces, unredacted data, and multi-step execution loops. Rather than relying on ever-larger models or fragile prompt guardrails, this paper formalizes **DungeonOS** (`dsh.py`)—a zero-dependency **Python 3 + SQLite** bounded-context execution kernel that treats language models as untrusted, stateless **Bounded Model Functions (BMFs)**. By enforcing OS-level network isolation (`sandbox-exec`, making the stack fully **air-gappable** for offline runs), engine-level PII redaction on import (**Microsoft Presidio**), immutable reference mounts (`chmod 444`), deterministic verification gates (`span_lock.py`, `layers.py`), **Andon** line-stop circuit breakers, and **Player Two** human/specialist tag-in escalation, DungeonOS shifts reliability from probabilistic model compliance to deterministic kernel enforcement.

---

## 1. Problem Statement: Why Prompt Guardrails and Open Loops Fail

This architecture did not start as a whitepaper. It started after I tried—and failed—**three separate times** to rebuild a Kanban board that my Hermes agents would actually use reliably. Every time I gave agents visibility into the full board, they skipped columns, drifted into unrelated cards, marked work complete prematurely, or lost state across turns. The third rebuild forced a simpler realization: **the fix wasn't a better Kanban board—it was never letting the agent see the whole board in the first place.**

In other words, agents need an **Execution Fog of War**. Most agentic frameworks today do the exact opposite: they conflate the **execution runtime**, the **agent cognitive model**, the **search topology**, and the **host application** into a single undifferentiated loop, handing a model a mutable filesystem, network access, and a growing conversation history while asking it—via system prompt—to "be careful," "not leak data," and "verify its own work."

This fails predictably for four reasons:

1. **Prompt instructions are advisory, not enforceable.** Any sufficiently complex input—or subtle prompt injection inside retrieved data—can override behavioral instructions.
2. **Mutable baselines destroy auditability.** When an agent edits files in place across a long loop, distinguishing verified progress from silent corruption requires re-reading the entire workspace.
3. **Privacy leaks happen at ingestion, not just egress.** Once unredacted personally identifiable information (PII) enters a model's context window, no downstream instruction can reliably guarantee it will not be echoed, logged, or exfiltrated.
4. **Silent failure propagation.** Without hard circuit breakers, a small hallucination in step 2 compounds into plausible-looking garbage by step 12, burning tokens and compute until a human manually notices.

DungeonOS addresses these failures by separating concerns across a four-layer stack and making **Layer 1 (Containment & Execution)** strictly deterministic.

| Layer | System Name | Core Responsibility | Primary Mechanism |
|---|---|---|---|
| **Layer 1: Containment & Execution Kernel** | **DungeonOS** (`dsh.py`) | Isolation, privacy redaction, state transitions, deterministic verification, line stops, and escalation. | Python 3 + SQLite, `sandbox-exec`, `chmod 444`, Presidio import gate, `span_lock.py`, Andon switches, Player Two tag-in. |
| **Layer 2: Cognitive & Incentive Dynamics** | **Bounded Mind** | Internal drives, situated perception, memory salience compression, and predictive modeling. | Isolated local models, competing System 1 incentives, exponential temporal decay, `<= 2 KB` episodic digests. |
| **Layer 3: Search & Discovery Topology** | **Swarm Diffusion + Pathfinder** | Parallel hypothesis exploration, evidence corroboration, and dependency-driven route selection. | `0.5B–4B` BMF scouts on `<= 4 KB` slices/tiles, GraphRAG provenance grading, DAG pathfinding. |
| **Layer 4: Host Runtimes & Interfaces** | **Spatial Editors, CAD, Open-Source Games** | Sub-millisecond spatial triggers, non-destructive delta application, and external MCP orchestration. | Rust vectoring triggers, corrective envelopes, MCP bridges, engine movement triggers. |

---

## 2. Core Architecture: The Room → Level → Dungeon Hierarchy

DungeonOS is designed as a zero-dependency **Python 3 + SQLite** kernel (`dsh.py`) targeting local unified-memory hardware (such as a `16 GB` Apple Silicon workstation) as well as isolated cloud sandboxes. Drawing conceptual inspiration from **tabletop role-playing games (TTRPGs)**, **RPG dungeon crawls**, and **Isekai anime and manga**—where a character is dropped into a strange, rule-bound world and must clear one gated room at a time under strict constraints and win/fail conditions—execution is organized into three strict tiers:

![DungeonOS Containment Kernel Architecture](./assets/paper1-dungeonos-architecture.png)

* **Room:** The atomic unit of isolated execution—and the kernel's **Execution Fog of War** boundary. A room receives only an immutable input slice, a declarative manifest contract, a strict token/time/hop budget, and an isolated scratch workspace. An agent sees only the room it is currently standing in, never the rest of the board, the repository, or prior rooms beyond what is explicitly passed in its manifest.
* **Level:** A dependency-ordered stage (Directed Acyclic Graph) of rooms sharing verified intermediate artifacts. Downstream rooms only unlock once upstream exit gates pass. Levels can be authored as plain Python ("Python-as-Quest") using typed frozen dataclasses, `@room` (a bounded model question behind a gate), `@transform` (a deterministic script), and `wave([...])` / `.map(...)` for concurrency—executed by a pure-code state machine (`EXEC -> STAGE -> multi-gate VERIFY -> DECIDE`) with `verified_cache.json` replaying cleared rooms in `0.0s` when `(room_name, input_hashes)` match.
* **Dungeon:** A complete workflow composed of swappable **dungeon modules** and schema-validated `SKILL.md` packs. Any Kanban board or dashboard attached to the dungeon is strictly a **read-only projection** of `SQLite` state—never the control plane.

> **Designing Rooms Like Puzzles ("Game Design for AI"):**  
> Good room design borrows directly from puzzle design: **teach through tight constraints instead of walls of prompt text**, **defend the contract against "cheese"** (a model will always reward-hack if you let it—gates and `sealed_eval/` separate valid solutions from illegal shortcuts), and **read failures like a playtester** (when agents repeatedly trip on a room, diagnose the room's missing constraint via conversion telemetry rather than blaming the model).

---

## 3. Concrete Mechanics

### 3.1 Engine-Level Privacy on Import (Microsoft Presidio)

Privacy enforcement in DungeonOS is **structural**, not conversational. It lives in the import pipeline rather than an optional tool:

1. Before any external document, email, or record is sliced or mounted into a room, **Microsoft Presidio** (`AnalyzerEngine` + `AnonymizerEngine`) scans and scrubs PII (names, addresses, parcel/permit identifiers, financial records, credentials).
2. Raw unredacted artifacts remain outside the sandbox mount; rooms only ever see deterministic, tokenized, or redacted slices.
3. Any outbound egress boundary runs a secondary verification pass to guarantee zero unredacted PII escapes local confinement.

### 3.2 Network-Isolated & Air-Gappable Reference Mounts (`sandbox-exec` + `chmod 444`)

* **Network-Isolated Rooms & Air-Gappable Stack:** Rooms execute inside OS-level confinement (such as macOS `sandbox-exec` profiles or restricted filesystem namespaces) with **zero default network access**. Network retrieval occurs only in dedicated fetch stages explicitly declared in a preflight-validated manifest. Because the kernel is zero-dependency Python 3 + SQLite and runs on local `0.5B–4B` models, the entire stack is **air-gappable**—capable of running completely offline on a physically disconnected machine when required.
* **Read-Only Reference Slices:** Source repositories, specifications, and baseline assets are mounted read-only (`chmod 444`). Models cannot overwrite ground truth; every proposed modification must be emitted as a candidate **delta (`Δ`)** inside an isolated scratch volume.

### 3.3 Bounded Model Functions (BMF) & Differential State (`Δ`)

An agent is an open-ended loop you hope behaves. A **Bounded Model Function (BMF)** is a stateless, typed call over a read-only slice that can only return a verifiable delta (`Δ`), a cheap `MISS`, or an `ANDON` halt:

$$\text{BMF}: (S_{\text{ro}}, M_{\text{contract}}, \tau) \rightarrow \Delta_{\text{candidate}} \cup \{\text{MISS}, \text{ANDON}\}$$

where $S_{\text{ro}}$ is the immutable read-only slice, $M_{\text{contract}}$ is the declarative schema and capability contract, and $\tau$ is the hard token/time/hop budget. Models never mutate ground truth; they emit candidate deltas (`Δ`) inside an isolated scratch workspace, and nothing commits to `SQLite` until it passes a deterministic exit gate. To prevent variation-selector drift (`U+FE0F`) and XML/HTML bracket collisions (`<`, `>`, `&`) when passing bounded context between rooms or rendering run viewers, cross-run frames can be serialized using a **13-symbol single-codepoint Unicode wire protocol** (`len(ch) == 1` in Python 3, e.g., `📦`/`📭` block delimiters, `🔒` redacted state, `📤` evidence, `🟢/🟡/🔴` gate status).

### 3.4 Gates & Locks: Types, Origin, Placement, and Limits

In DungeonOS, every room's output must pass a **gate** composed of one or more zero-dependency deterministic **locks** before any downstream room can see it. Rather than asking a second LLM to "review" the first LLM's work, locks check hard invariants using pure Python and SHA-256 fingerprints.

#### The Three Families of Locks

| Lock Family | What It Checks | Representative Locks |
|---|---|---|
| **1. Source & Grounding Locks** | Compares agent output (`out/`) against immutable inputs (`in/`) or fingerprinted piece stores. | `json_pieces_match_store` (strict quote lock checking piece IDs, `sha256` per piece, and `source_sha256`), `span_lock.py` (exact character-offset provenance), `json_values_in_input`, `json_reconcile_records`, `json_custody_reconcile`. |
| **2. Arithmetic & Structural Form Locks** | Verifies math, types, and schema shape so the model is never trusted on arithmetic or formatting. | `json_recompute_check` (recomputes sums and percentages deterministically), strict JSON Schema (`additionalProperties: false`), `json_required_keys`, `json_forbidden_keys`, `json_type_map`, `json_one_of`, `csv_table`. |
| **3. Self-Consistency & Domain-Invariant Locks** | Verifies internal logic and policy rules without needing an external source file. | `json_ref_integrity` (unique IDs, valid refs, no cycles), `json_distinct_origins` (anti-echo-chamber source diversity), `json_scope_parity` (preserves qualifiers like `only` or `draft`), `json_effective_date_check` (active vs. superseded rules), `json_approval_binding` (preparer != approver + payload digest), `json_certainty_and_access`, and `layers.py` (architectural import boundaries). |

#### Where Gates Come From
Gates originate from three sources:
1. **Reusable Declarative Lock Specs (`SPEC.json`):** A declarative list of locks—plus conditional `when` rules (`SPEC.constraints.json`) that activate extra checks only when a specific answer branch is taken.
2. **Domain & Architectural Rules (`layers.py`):** Project-specific structural boundaries (e.g., preventing a UI module from importing kernel internals or a room from touching forbidden paths).
3. **Conversion Telemetry (`initial_error -> intervention -> passing_state`) & Blind Evaluation (`sealed_eval/`):** If a builder model sees raw `pytest` tracebacks or expected test assertions, it reward-hacks the test instead of fixing the underlying bug. Evaluation therefore runs inside a sealed directory (`sealed_eval/`) the builder never sees. A tiny sub-billion redactor (e.g., a `Gemma 3 270M` LoRA + deterministic regex leak guard) strips assertions and provenance IDs, writing only a **blind `FEEDBACK.md`** behavioral delta for the retry room. Meanwhile, the **System 1 two-way split** routes the unredacted failure and newly discovered edge cases sideways into training tables—turning recurring failures into permanent locks and future micro-model auditors.

#### When, Where, and How Gates Are Used
* **Preflight / Admission (Before Room Entry):** Validates the room manifest, capability whitelist, and input `source_sha256` before any model runs.
* **Import & Egress Boundaries:** Microsoft Presidio scrubs PII on import, and a secondary pass verifies outbound egress so unredacted data never crosses the sandbox boundary.
* **Room Exit (After Every BMF Call, Before `SQLite` Commit):** The kernel runs the room's lock spec against `out/` and `in/`. Exit code `0` (`PASS`) commits the delta and lifts the fog of war for the next room in the DAG; exit code `1` (`REFUSED`) blocks propagation and increments the retry counter toward an Andon halt.

#### What a Gate Does *Not* Prove
Being honest about lock boundaries is essential:
* A **quote lock** proves that every selected piece came verbatim from the given source file (`source_sha256` match)—it does **not** prove the source file itself is true, nor that unquoted summary prose around the picks is sound.
* **Form and arithmetic locks** prove shape, totals, and internal consistency—a well-formed fabrication can still pass a schema check if no source lock is paired with it.

### 3.5 Andon Switches & Player Two Tag-In

* **Andon Circuit Breakers:** Modeled on lean manufacturing line-stop controls (*Jidoka*), an **Andon switch** is a hard kernel halt in `dsh.py`. It triggers automatically upon repeated gate failure, zero net-new graph delta, boundary violations, or budget exhaustion—freezing the room state cleanly before corrupt outputs propagate.
* **Player Two Tag-In & SMED Batched Break-Glass:** When an Andon cord pulls—or when a task exceeds the capability envelope of a local `0.5B–3B` model—**Player Two** (either the human operator or an escalated frontier/larger specialist) tags directly into the **exact frozen room state**, inspects a compact failure packet, and supplies a corrective delta (`Δ`). On single-GPU local hardware where a small model and a large model cannot stay resident simultaneously, swapping in the larger model on every failed room destroys throughput. Borrowing **SMED** (*Single-Minute Exchange of Die*) from lean manufacturing, DungeonOS moves the model swap *outside* the per-item loop: the small model runs the entire level, items that fail twice drop into a **break-glass queue**, and Player Two loads **once** at the end of the level to clear the queue in a single batch.

---

## 4. Where This Could Break (Open Questions & Invitation to Critique)

Because this is a conceptual architecture without published benchmark runs yet, several failure modes deserve scrutiny from systems and AI-infra engineers:

1. **Gate Authoring Overhead:** Deterministic gates (`span_lock.py`, `layers.py`, strict schemas) eliminate silent hallucinations, but someone has to write and maintain them. At what point does gate-writing friction outweigh the cost of a human reviewing raw model output?
2. **Over-Sensitive Andon Trips:** If exit gates are too rigid or local `0.5B–3B` models miss formatting nuances, the system could pull the Andon cord constantly, turning "autonomous execution" into a tedious human-in-the-loop babysitting queue.
3. **Presidio False Negatives / Over-Redaction:** Automated PII scrubbers can miss domain-specific identifiers or accidentally redact technical tokens needed for reasoning (e.g., mistaking a variable name or street-like identifier for a real person/address).
4. **Cross-Platform Sandbox Parity:** `sandbox-exec` is macOS-specific (and deprecated in Apple's official docs, even if still widely used). Achieving identical zero-overhead network isolation on Linux namespaces/seccomp and Windows AppContainers without breaking zero-dependency simplicity is an open engineering challenge.

Critique, counterexamples, and alternative containment primitives are explicitly invited.

---

## 5. Inspirations & Attribution

This design synthesizes ideas from several distinct traditions:
* **Lean Manufacturing (`Andon`, `Jidoka`):** Toyota Production System's principle of stopping the line immediately at the first defect rather than passing defects downstream.
* **Tabletop Role-Playing Games, RPG Dungeons & Isekai Fiction:** Framing an untrusted model as an adventurer dropped into a rule-bound room with explicit inventory, constraints, and exit conditions—where progression is earned room by room rather than granted upfront.
* **Hermes Kanban Board Failures:** Watching agents repeatedly ignore, skip, or misuse an advisory Kanban board in Hermes—moving cards prematurely or dropping state—directly motivated replacing prompt-based workflow discipline with kernel-enforced state transitions, deterministic exit gates, and hard Andon line-stops.
* **Context Engineering & Deterministic Verification:** Open-source research showing that small, stateless, schema-bound contexts outperform sprawling multi-turn agent loops.
