# BMFs Inside the App: Can Embedded AI Subprocesses Make Up the Missing Toolsets of Photoshop?

**Author:** Lex Fox  
**Date:** December 2026  
**Status:** Concept Paper 2 of 4 / Architectural RFC  

> **Disclosure & Intent:**  
> This concept paper was compiled and refined through iterative conversations with AI models, building on working local prototypes of the underlying BMF, gating, and MCP primitives. It is published online to put these architectural ideas into public circulation and see how engineers, researchers, and builders react, critique, or fork them.  
> **Note on Public Scope:** While the underlying BMF, gating, and MCP primitives are prototyped and tested locally, the embedded creative-editor subprocess integration itself is a proposed concept, and this online write-up intentionally omits raw datasets, private logs, and formal benchmark tables.

---

## Abstract

Open-source creative suites—such as Rust/Tauri studios like **ArtCraft**—do not lose to Adobe Photoshop on basic canvas rendering. They lose on thirty years of specialized micro-tools: edge-aware healing, smart selection, perspective/warp assist, stroke cleanup, and contextual fill. Today, most "AI in creative apps" takes one of two flawed forms: a disconnected chat sidebar or a destructive "regenerate the whole image" button. This paper asks a different question: **can embedding compact `0.5B–3B` Bounded Model Functions (BMFs) directly *inside* the application as deterministic subprocesses make up the missing toolsets of Photoshop?** We propose framing AI across **three distinct roles in one program**—(1) *inside* as a sub-millisecond **subprocess** bounded by a **Shaper Origin–inspired corrective envelope** and **Andon auto-retract**, (2) *outside* as an **orchestration layer** over headless MCP, and (3) *across* as a **production layer** with declarative manifests, high-stakes CAD gating, and **Burn-and-Mint Equilibrium (BME) + BYOK** hosting economics.

---

## 1. Problem Statement: Why Chat Sidebars and Whole-Image Prompts Don't Replace Tools

When creative or engineering software adds AI, it usually bolts it onto the outside of the program:

1. **The Missing-Toolset Gap:** Building a fast Rust/GPU canvas is a solved problem compared to re-implementing three decades of Photoshop's bespoke selection, retouching, and vector-cleanup tools by hand.
2. **Foreground Hijacking & Destructive Edits:** Letting an external agent take over the mouse or overwrite raw pixels destroys the artist's muscle memory and breaks trust the first time it ruins a layer.
3. **Disconnected Chat Sidebars:** Asking an LLM in a side panel to "fix the shadow on the left edge" ignores pointer velocity, stroke curvature, hover dwell, and local edge geometry—forcing the user into tedious prompt-engineering instead of drawing.
4. **Token Arbitrage in Hosted Studios:** Cloud-hosted creative/CAD pipelines often bundle compute and storage with opaque per-token markups, penalizing heavy local-or-BYOK workflows.

Instead of treating AI as a chatbot sitting *beside* the app, we treat **BMFs as an internal subprocess**—and expose the exact same non-destructive primitives to external orchestrators.

---

## 2. Core Architecture: AI as Subprocess, Orchestration, and Production Layer

```mermaid
flowchart LR
    U["Human Pointer Input\n(Velocity / Curvature / Dwell / Proximity)"] --> T["1. Inside: Rust Vectoring Triggers\n(Local Corrective Envelope; Rest Read-Only)"]
    T --> R["1. Inside: BMF Subprocess (0.5B-3B)\nSynthesizes Missing Tool on Non-Destructive Layer"]
    R -- "Ambiguous Fork" --> C["2-4 Bounded Visual Diff Cards"]
    R -- "Cursor Spike / Low Confidence" --> AR["Andon Auto-Retract\n(Restore Raw Manual Stroke)"]
    M["2. Outside: External Orchestrator"] --> H["Headless MCP Server\n(Same Gated Non-Destructive Primitives)"]
    H --> L["3. Across: Production Layer\n(Non-Destructive Delta Store + BME/BYOK)"]
    R --> L
```

| Role of AI | Where It Lives | Core Mechanism | Safety / Agency Guarantee |
|---|---|---|---|
| **1. Subprocess (Tool Synthesis)** | **Inside** the app (native Rust/Tauri loop) | Vectoring triggers define a local **corrective envelope**; `0.5B–3B` BMF maps gesture + intent to native primitives | Rest of canvas stays read-only; **Andon auto-retract** restores manual stroke on cursor spike or low confidence |
| **2. Orchestration Layer** | **Outside** the app (Headless MCP) | External agents invoke the exact same gated, non-destructive primitives over **Model Context Protocol** | Zero raw pixel-mutation or direct file-overwrite privileges; preflight schema + lease checks |
| **3. Production Layer** | **Across** workflows & cloud sandboxes | Declarative `SKILL.md` / JSON manifests, high-stakes CAD gating, and **BME + BYOK** hosted compute | Preflight whitelists cannot disable sandbox/gates; zero inference token markup |

---

## 3. Concrete Mechanics

### 3.1 Inside the Program: Shaper Origin Corrective Envelopes & BMF Subprocesses

In a deterministic Rust creative studio (2D compositing, 3D mannequin posing, Gaussian splats, and vector/raster tools), an embedded BMF acts like a power-assisted micro-tool rather than an autonomous painter:

1. **Rust Vectoring Triggers:** Pointer velocity, curvature, hover dwell, and edge proximity act as sub-millisecond triggers defining a local **corrective envelope**—modeled on a **Shaper Origin** handheld CNC router, which corrects micro-drift within a physical window while leaving the operator in complete control of the toolpath. Everything outside that local envelope remains strictly read-only.
2. **BMF Subprocess (`0.5B–3B`):** High-confidence gestures paired with short natural-language cues map directly to native Rust primitives on non-destructive layers—synthesizing missing Photoshop-grade operations (smart edge snapping, localized heal/inpaint masks, stroke smoothing, perspective alignment) on demand.
3. **Bounded Diff Cards & Andon Auto-Retract:** Ambiguous forks fan out **2–4 bounded variations** as compact visual diff cards. If cursor velocity spikes (indicating the user is pulling away) or confidence drops, an **Andon auto-retract** immediately restores the raw manual stroke.

### 3.2 Outside the Program: Headless MCP Orchestration

External orchestrators (such as a **DungeonOS** level or CLI pipeline) drive the exact same gated, non-destructive primitives over a **headless MCP server**. Because the external layer shares the identical primitive surface—with zero raw pixel-mutation privileges—automation never bypasses layer isolation or undo history.

### 3.3 Across the Stack: High-Stakes CAD Gating & Declarative Packs

The same pattern extends from creative studios to architectural, structural, and mechanical CAD workflows where silent file corruption is unacceptable:

* **Snapshot & Copy Isolation:** Automation runs only against read-only baselines or explicit Save-As copies—never on a file currently open by the drafter or holding unsaved edits.
* **Serialized Lease Brokers:** External MCP calls pass through a single-writer lease broker with human-activity detection, backing off whenever local keyboard/mouse input is recent.
* **Privacy-First Local Scrubbing:** Client names, addresses, and project identifiers are redacted locally before any cloud escalation.
* **Declarative Customization:** Workflows are customized exclusively via `JSON`/`YAML` manifests and swappable `SKILL.md` packs; preflight gates enforce capability whitelisting and forbid any flag from weakening sandbox confinement or exit locks.

### 3.4 Production Economics: Burn-and-Mint Equilibrium (BME) + BYOK

For teams running heavy deterministic sandboxes or asset pipelines in the cloud:

* **Bring-Your-Own-Key (BYOK):** Users supply their own inference keys (or point to local endpoints), ensuring **zero markup on model tokens**.
* **Burn-and-Mint Equilibrium (BME):** Deterministic sandbox compute, ephemeral container isolation, and persistent storage are priced transparently via a burn-and-mint credit mechanism—aligning infrastructure revenue strictly with verifiable compute and storage rather than token arbitrage.

---

## 4. Proposed Cross-Stack Validation Protocol

> *Note: The following matrix is a **proposed experimental protocol**, not a report of completed runs.*

To test whether embedded BMF subprocesses genuinely close the missing-toolset gap without sacrificing user agency:

1. **Polyglot & Multi-Library Stress Runs:** Execute identical room manifests and verification gates across disparate languages, type systems, and creative/CAD toolchains—measuring first-pass gate rates, conversion telemetry (`initial_error -> intervention -> passing_state`), and wall-clock latency against monolithic baselines.
2. **Controlled Ablations:** Systematically disable vectoring-envelope bounds, `Andon auto-retract`, `chmod 444` read-only baselines, and Presidio import redaction to measure unintended canvas mutation rates, stylus-flow disruption, and privacy leakage.

---

## 5. Where This Could Break (Open Questions & Invitation to Critique)

1. **`120 Hz` Stylus Latency Budget:** If a `0.5B–3B` local BMF subprocess takes `80–150 ms` to evaluate an intent, will **Andon auto-retract** feel jittery to a fast illustrator? Can deterministic Rust heuristics handle the `<= 8 ms` inner loop while BMFs run asynchronously on micro-regions?
2. **Model Footprint Inside Desktop Binaries:** Shipping or sidecar-loading `0.5B–3B` weights inside a lightweight Tauri app creates packaging, VRAM-sharing, and cold-start challenges on `8–16 GB` user machines.
3. **CAD Modal & State Fragility:** Desktop CAD suites frequently spawn blocking modal dialogs or undocumented locks that resist clean headless MCP wrapping.
4. **BME Tokenomics Friction:** Does a Burn-and-Mint Equilibrium model add unnecessary complexity for developers who just want straightforward metered billing alongside BYOK?

Creative-tool builders, Rust/Tauri developers, and Photoshop-alternative maintainers are especially invited to weigh in on whether embedded BMF subprocesses are a viable path to toolset parity.

---

## 6. Inspirations & Attribution

* **Spatial CNC Tooling (*Shaper Origin*):** Inspiring the bounded corrective envelope that assists fine motion without overriding human intent.
* **Open-Source Creative Suites (*ArtCraft* / Rust + Tauri):** Demonstrating native, local-first creative primitives controllable via MCP.
* **Lean Manufacturing (`Andon`):** Adapted here as real-time **Andon auto-retract** whenever user motion or model confidence diverges.
* **Infrastructure Economics (*Burn-and-Mint Equilibrium* + *BYOK*):** Separating deterministic compute/storage pricing from model-token arbitrage.
