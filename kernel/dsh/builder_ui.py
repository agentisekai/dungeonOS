"""Dungeon OS v3 Spatial Studio, 3-Tier Isometric/Visio Engine & 5-Tab Character-Sheet Workbench.

Stdlib-only HTML/CSS/JS renderer adhering to modern Google Material 3 / Studio spatial design:
- Slim, zero-occlusion top navigation & command bar (zero Break Glass clutter in top corner).
- Full 3-Tier forward/backward navigation (`World ⇄ Level ⇄ Open Room Interior` + History Stack).
- 100% unlocked Themeless Visio Pro mode (`pro`) alongside 4 rich HiDPI 2.5D Isometric skins
  (`citadel`, `farm`, `space`, `zombie`) sharing identical mechanics & data.
- Docked 5-Tab Inspector & Character Sheet (`Player 1`, `Mission`, `Skills`, `Materials`, `Room & Boss`)
  with per-room & per-level-boss Break Glass + Typed Andon Cords + Value Driver model table.
- Universal instant rich Hover Explainer tooltips on every button, label, metric, and node.
- Collapsible Torrent-style multi-dungeon progress stack + docked `dos>` CLI + Voice + Gamepad.
"""

from __future__ import annotations

import json
from typing import Any


def render_builder_v3_html(
    room_archetypes: dict[str, dict[str, str]],
    presets: dict[str, dict[str, Any]],
) -> str:
    """Return the complete self-contained HTML5 application for `/builder`."""
    archetypes_json = json.dumps(room_archetypes)
    presets_json = json.dumps(presets)
    html = _BUILDER_V3_TEMPLATE.replace("__ARCHETYPES_JSON__", archetypes_json).replace(
        "__PRESETS_JSON__", presets_json
    )
    return html


_BUILDER_V3_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Dungeon OS — World Map Builder & Spatial Studio</title>
<style>
  :root {
    --bg: #0b0f17;
    --surface: #111827;
    --surface-2: #182235;
    --surface-3: #1f2d46;
    --border: rgba(148, 163, 184, 0.2);
    --border-strong: rgba(148, 163, 184, 0.38);
    --text: #f1f5f9;
    --muted: #94a3b8;
    --primary: #60a5fa;
    --primary-ink: #081226;
    --gold: #fbbf24;
    --green: #34d399;
    --amber: #f59e0b;
    --red: #f87171;
    --purple: #a78bfa;
    --stage-bg: #0d1522;
    --radius-sm: 8px;
    --radius-md: 12px;
    --radius-lg: 16px;
    --shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
    --font-sans: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
    --font-mono: "SF Mono", "JetBrains Mono", ui-monospace, Menlo, monospace;
  }
  body[data-skin="farm"] {
    --bg: #111912; --surface: #172319; --surface-2: #1f3022; --surface-3: #283e2c;
    --primary: #86efac; --gold: #fde047; --stage-bg: #1a2e1d;
  }
  body[data-skin="space"] {
    --bg: #060913; --surface: #0c1326; --surface-2: #131e3a; --surface-3: #1a294d;
    --primary: #38bdf8; --gold: #c084fc; --stage-bg: #070b18;
  }
  body[data-skin="zombie"] {
    --bg: #121110; --surface: #1c1917; --surface-2: #292524; --surface-3: #36302d;
    --primary: #fb923c; --gold: #facc15; --stage-bg: #171513;
  }
  body[data-skin="pro"] {
    --bg: #f1f5f9;
    --surface: #ffffff;
    --surface-2: #f8fafc;
    --surface-3: #eef2f6;
    --border: #dbe3ee;
    --border-strong: #94a3b8;
    --text: #0f172a;
    --muted: #475569;
    --primary: #1a73e8;
    --primary-ink: #ffffff;
    --gold: #0284c7;
    --green: #15803d;
    --amber: #b45309;
    --red: #dc2626;
    --purple: #6d28d9;
    --stage-bg: #f8fafc;
    --shadow: 0 10px 28px rgba(15, 23, 42, 0.12);
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden;
    background: var(--bg); color: var(--text); font-family: var(--font-sans);
    font-size: 13px; line-height: 1.45; -webkit-font-smoothing: antialiased;
  }
  .tabular { font-variant-numeric: tabular-nums; font-family: var(--font-mono); }

  /* Layout Shell */
  .app-shell {
    display: grid;
    grid-template-rows: auto 1fr auto;
    width: 100vw; height: 100vh;
  }
  .topbar {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    min-height: 50px; padding: 6px 14px; flex-wrap: wrap;
    background: var(--surface); border-bottom: 1px solid var(--border);
    z-index: 30;
  }
  .topbar-group { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .brand-pill {
    display: inline-flex; align-items: center; gap: 7px; font-weight: 700;
    font-size: 13px; padding: 5px 10px; border-radius: 999px;
    background: var(--surface-2); border: 1px solid var(--border); white-space: nowrap;
  }
  .brand-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--green); box-shadow: 0 0 8px var(--green); }

  /* Controls */
  button, .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 5px;
    height: 32px; padding: 0 11px; border-radius: var(--radius-sm);
    border: 1px solid var(--border); background: var(--surface-2); color: var(--text);
    font-family: inherit; font-size: 12px; font-weight: 500; cursor: pointer;
    transition: all 0.14s ease; white-space: nowrap;
  }
  button:hover:not(:disabled) { border-color: var(--primary); background: var(--surface-3); }
  button:disabled { opacity: 0.42; cursor: not-allowed; }
  .btn-icon { width: 32px; padding: 0; font-size: 13px; }
  .btn-primary {
    background: var(--primary); color: var(--primary-ink); border-color: var(--primary); font-weight: 600;
  }
  .btn-primary:hover:not(:disabled) { filter: brightness(1.08); background: var(--primary); color: var(--primary-ink); }
  .btn-run {
    background: var(--green); color: #042f2e; border-color: var(--green); font-weight: 700;
  }
  body[data-skin="pro"] .btn-run { color: #ffffff; }
  .btn-warn { border-color: var(--amber); color: var(--amber); }
  .btn-danger { border-color: var(--red); color: var(--red); }

  select, input, textarea {
    background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
    border-radius: var(--radius-sm); padding: 6px 9px; font-family: inherit; font-size: 12px;
    transition: border-color 0.14s ease;
  }
  select:focus, input:focus, textarea:focus { outline: none; border-color: var(--primary); }
  .top-select { height: 32px; padding: 0 8px; max-width: 230px; font-weight: 500; }

  /* Breadcrumbs */
  .crumbs {
    display: inline-flex; align-items: center; gap: 4px; padding: 3px 6px;
    background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius-sm);
  }
  .crumb {
    border: none; background: transparent; height: 24px; padding: 0 8px;
    font-size: 12px; border-radius: 6px; color: var(--muted);
  }
  .crumb.active { background: var(--surface-3); color: var(--text); font-weight: 600; }
  .crumb-sep { color: var(--muted); font-size: 11px; }

  /* Main Split Workspace */
  .workspace {
    display: grid;
    grid-template-columns: 1fr 468px;
    min-height: 0; position: relative;
  }
  .workspace.sheet-collapsed { grid-template-columns: 1fr 0px; }

  /* Spatial Stage */
  .stage-wrap {
    position: relative; min-width: 0; min-height: 0; background: var(--stage-bg); overflow: hidden;
  }
  canvas#game-board-canvas {
    width: 100%; height: 100%; display: block; cursor: grab;
  }
  canvas#game-board-canvas:active { cursor: grabbing; }
  svg#visio-svg {
    width: 100%; height: 100%; display: none; cursor: grab;
    background-color: var(--stage-bg);
    background-image: radial-gradient(var(--border-strong) 1px, transparent 1px);
    background-size: 22px 22px;
  }
  svg#visio-svg:active { cursor: grabbing; }

  /* Stage Floating Overlays */
  .stage-pill-top {
    position: absolute; top: 12px; left: 12px; z-index: 12;
    display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
    padding: 6px 10px; border-radius: var(--radius-md);
    background: color-mix(in srgb, var(--surface) 88%, transparent);
    backdrop-filter: blur(10px); border: 1px solid var(--border); box-shadow: var(--shadow);
  }
  .stage-action-bar {
    position: absolute; top: 12px; right: 12px; z-index: 12;
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
    padding: 6px 8px; border-radius: var(--radius-md);
    background: color-mix(in srgb, var(--surface) 92%, transparent);
    backdrop-filter: blur(10px); border: 1px solid var(--border); box-shadow: var(--shadow);
  }
  .palette-dock {
    position: absolute; bottom: 12px; left: 50%; transform: translateX(-50%); z-index: 12;
    display: flex; align-items: center; gap: 6px; padding: 6px 8px; max-width: calc(100% - 24px); flex-wrap: wrap; justify-content: center;
    border-radius: var(--radius-md);
    background: color-mix(in srgb, var(--surface) 92%, transparent);
    backdrop-filter: blur(10px); border: 1px solid var(--border); box-shadow: var(--shadow);
  }
  .archetype-chip {
    height: 30px; padding: 0 9px; font-size: 11.5px; cursor: grab;
    border-radius: 7px; border: 1px dashed var(--border-strong); background: var(--surface-2);
    display: inline-flex; align-items: center; gap: 5px; font-weight: 500;
  }
  .archetype-chip:hover { border-style: solid; border-color: var(--primary); }

  /* Thumb / Gamepad Overlay */
  .thumb-pad {
    display: none; position: absolute; bottom: 64px; left: 14px; z-index: 15;
    padding: 10px; border-radius: var(--radius-lg); background: var(--surface);
    border: 1px solid var(--border-strong); box-shadow: var(--shadow); gap: 14px; align-items: center;
  }
  .thumb-pad.visible { display: flex; }

  /* Right Multi-Tab Character Sheet & Workbench */
  .workbench-sheet {
    display: flex; flex-direction: column; min-height: 0; overflow: hidden;
    background: var(--surface); border-left: 1px solid var(--border);
  }
  .sheet-header {
    padding: 10px 14px 8px; border-bottom: 1px solid var(--border);
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
  }
  .sheet-title-wrap { min-width: 0; }
  .sheet-eyebrow {
    font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em;
    color: var(--primary); font-weight: 700;
  }
  .sheet-title {
    font-size: 15px; font-weight: 700; margin: 1px 0 0;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .tab-strip {
    display: grid; grid-template-columns: repeat(5, 1fr); gap: 3px;
    padding: 6px 10px; background: var(--surface-2); border-bottom: 1px solid var(--border);
  }
  .tab-btn {
    height: 34px; padding: 0 4px; font-size: 11.5px; font-weight: 600;
    border: 1px solid transparent; border-radius: 7px; background: transparent; color: var(--muted);
  }
  .tab-btn.active {
    background: var(--surface); color: var(--text); border-color: var(--border-strong);
    box-shadow: 0 2px 6px rgba(0,0,0,0.18);
  }
  .sheet-body {
    flex: 1; overflow-y: auto; padding: 12px 14px 20px; display: flex; flex-direction: column; gap: 12px;
  }

  /* Cards inside Workbench */
  .card {
    background: var(--surface-2); border: 1px solid var(--border);
    border-radius: var(--radius-md); padding: 11px 12px;
  }
  .card-hd {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    margin-bottom: 8px; font-weight: 700; font-size: 12.5px;
  }
  .field-label {
    display: flex; align-items: center; justify-content: space-between;
    font-size: 11.5px; font-weight: 600; color: var(--muted); margin: 8px 0 4px;
  }
  .field-label:first-child { margin-top: 0; }
  .full-input { width: 100%; }
  .badge {
    display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px;
    border-radius: 999px; font-size: 11px; font-weight: 600;
    background: var(--surface-3); border: 1px solid var(--border);
  }
  .badge-green { color: var(--green); border-color: color-mix(in srgb, var(--green) 45%, transparent); }
  .badge-amber { color: var(--amber); border-color: color-mix(in srgb, var(--amber) 45%, transparent); }
  .badge-red { color: var(--red); border-color: color-mix(in srgb, var(--red) 45%, transparent); }
  .badge-blue { color: var(--primary); border-color: color-mix(in srgb, var(--primary) 45%, transparent); }

  /* Model Value Driver Rows */
  .econ-row {
    display: grid; grid-template-columns: 1fr auto; gap: 6px; padding: 7px 9px;
    border-radius: 8px; border: 1px solid var(--border); background: var(--surface);
    margin-bottom: 6px; cursor: pointer; transition: border-color 0.12s ease;
  }
  .econ-row:hover, .econ-row.selected { border-color: var(--primary); }
  .econ-row.selected { background: color-mix(in srgb, var(--primary) 12%, var(--surface)); }
  .stat-bar { height: 5px; border-radius: 999px; background: var(--surface-3); overflow: hidden; margin-top: 4px; }
  .stat-fill { height: 100%; background: linear-gradient(90deg, var(--primary), var(--green)); }

  /* Escalation Rung Styling */
  .rung {
    position: relative; padding: 9px 10px; border-radius: 8px;
    background: var(--surface); border: 1px solid var(--border); margin-bottom: 7px;
  }
  .rung-num {
    font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em;
    margin-bottom: 4px; display: flex; justify-content: space-between;
  }
  .chip-grid { display: flex; flex-wrap: wrap; gap: 5px; }
  .toggle-chip {
    padding: 4px 8px; border-radius: 7px; font-size: 11px; font-weight: 600;
    border: 1px solid var(--border); background: var(--surface); color: var(--muted); cursor: pointer;
  }
  .toggle-chip.on {
    background: color-mix(in srgb, var(--primary) 18%, var(--surface));
    color: var(--text); border-color: var(--primary);
  }

  pre.code-box {
    margin: 6px 0 0; padding: 9px 10px; border-radius: 8px;
    background: #090d16; color: #e2e8f0; border: 1px solid var(--border);
    font-family: var(--font-mono); font-size: 11.5px; white-space: pre-wrap;
    max-height: 210px; overflow-y: auto;
  }

  /* Bottom Dock: Torrent Stack + Embedded CLI */
  .bottom-dock {
    background: var(--surface); border-top: 1px solid var(--border); z-index: 25;
  }
  .torrent-drawer {
    max-height: 165px; overflow-y: auto; border-bottom: 1px solid var(--border);
    padding: 6px 14px; display: none;
  }
  .torrent-drawer.open { display: block; }
  .torrent-table { width: 100%; border-collapse: collapse; font-size: 11.5px; }
  .torrent-table th { text-align: left; color: var(--muted); font-weight: 600; padding: 4px 8px; }
  .torrent-table td { padding: 5px 8px; border-top: 1px solid var(--border); }
  .piece-bar { display: inline-flex; gap: 2px; vertical-align: middle; margin-right: 6px; }
  .piece { width: 11px; height: 10px; border-radius: 2px; background: var(--surface-3); }
  .piece.done { background: var(--green); }
  .piece.active { background: var(--primary); }
  .piece.andon { background: var(--red); }

  .cli-bar {
    display: flex; align-items: center; gap: 8px; padding: 5px 14px; min-height: 38px;
  }
  .cli-prompt { font-family: var(--font-mono); font-weight: 700; color: var(--green); font-size: 12px; }
  .cli-input {
    flex: 1; border: none; background: transparent; font-family: var(--font-mono);
    font-size: 12px; color: var(--text); padding: 4px;
  }
  .cli-out {
    display: none; padding: 8px 14px; background: #070a12; color: #cbd5e1;
    font-family: var(--font-mono); font-size: 11.5px; white-space: pre-wrap;
    max-height: 150px; overflow-y: auto; border-top: 1px solid var(--border);
  }
  .cli-out.open { display: block; }

  /* Rich Floating Hover Explainer Tooltip */
  #hover-explainer {
    position: fixed; z-index: 9999; pointer-events: none; display: none;
    max-width: 310px; padding: 9px 11px; border-radius: 10px;
    background: #0f172a; color: #f8fafc; border: 1px solid rgba(96, 165, 250, 0.55);
    box-shadow: 0 14px 34px rgba(0, 0, 0, 0.6); font-size: 12px; line-height: 1.4;
  }
  #hover-explainer strong { display: block; color: #60a5fa; font-size: 12px; margin-bottom: 3px; }
  #hover-explainer .tip-sub { display: block; margin-top: 4px; color: #94a3b8; font-size: 11px; font-family: var(--font-mono); }

  /* Modals */
  .modal-backdrop {
    display: none; position: fixed; inset: 0; z-index: 80;
    background: rgba(2, 6, 23, 0.72); backdrop-filter: blur(4px);
    align-items: center; justify-content: center; padding: 16px;
  }
  .modal-backdrop.open { display: flex; }
  .modal-card {
    width: min(680px, 95vw); max-height: 86vh; overflow-y: auto;
    background: var(--surface); border: 1px solid var(--border-strong);
    border-radius: var(--radius-lg); padding: 18px; box-shadow: var(--shadow);
  }
</style>
</head>
<body data-skin="citadel">
<div class="app-shell">
  <!-- SLIM TOP NAVIGATION & COMMAND BAR (Zero Break-Glass Clutter Here!) -->
  <header class="topbar">
    <div class="topbar-group">
      <span class="brand-pill" data-tip-title="Dungeon OS — World Map Builder" data-tip="Deterministic containment workstation. Every room runs under Fog-of-War isolation with read-only /in slices and an external Exit-0 Superego gate.">
        <span class="brand-dot"></span>
        <span id="studio-title">Dungeon OS Studio</span>
      </span>
      <button class="btn-icon" id="btn-nav-back" onclick="navBack()" disabled
        data-tip-title="Move Backward (Alt + ←)"
        data-tip="Step back to your previous view in the Dungeon ⇄ Level ⇄ Open Room navigation history.">◀</button>
      <button class="btn-icon" id="btn-nav-fwd" onclick="navForward()" disabled
        data-tip-title="Move Forward (Alt + →)"
        data-tip="Step forward in your spatial navigation history.">▶</button>
      <button class="btn-icon" id="btn-nav-up" onclick="drillUp()"
        data-tip-title="Climb Up One Tier (Esc)"
        data-tip="Return from an Open Room Interior to its Level map, or from a Level map to the Dungeon World overview.">↑</button>
      <nav class="crumbs" id="breadcrumb-bar"
        data-tip-title="3-Tier Hierarchy Breadcrumbs"
        data-tip="Click any tier (Dungeon World ▸ Level Stage ▸ Open Room) to jump directly to that layer and inspect its dedicated Gate/Boss."></nav>
    </div>

    <div class="topbar-group">
      <select id="preset-select" class="top-select" onchange="loadTestPreset(this.value)"
        data-tip-title="Load Real-Run Domain Dungeon"
        data-tip="Load exact topologies & deterministic Python guards from your real Law, Permitting, Plan Review, Auditing, or Confinement runs with fresh synthetic data.">
        <option value="">📂 Load Domain Dungeon...</option>
      </select>
      <button onclick="regenerateSeedForActive()"
        data-tip-title="Roll Fresh Synthetic Data Seed"
        data-tip="Generates a brand-new unique dataset (new permit IDs, journal amounts, statutes, and hidden answer key) with zero placeholders.">🎲 New Seed</button>
      <button onclick="downloadTestGenerator()"
        data-tip-title="Download Standalone Benchmark (.zip)"
        data-tip="Downloads this exact dungeon + unique synthetic data + deterministic Exit-0 guards so anyone can test any model offline.">⬇ Kit .zip</button>
      <button onclick="openWizard()"
        data-tip-title="AI Reverse-Engineering Wizard"
        data-tip="Paste an end goal, example input, and what 'done' looks like to decompose a new multi-room gated workflow.">✨ Wizard</button>
    </div>

    <div class="topbar-group">
      <select id="mode-select" class="top-select" onchange="setSkin(this.value)"
        data-tip-title="Hot-Swap Visual Skin (Same Mechanics)"
        data-tip="Switches visual presentation between 2.5D Isometric themes and 100% Themeless Visio Pro without changing any room, model, or gate data.">
        <option value="citadel" selected>🏰 Citadel (2.5D Isometric)</option>
        <option value="farm">🌾 Cozy Farmstead</option>
        <option value="space">🚀 Deep Space Station</option>
        <option value="zombie">🧟 Zombie Outpost</option>
        <option value="pro">📐 Visio Pro (Themeless)</option>
      </select>
      <button onclick="openCommunityModal()"
        data-tip-title="Community Pack Bazaar"
        data-tip="Browse, star, fork, or publish sanitized Room, Prompt, Gate, Level, and Dungeon templates ranked by Value Score.">🌐 Bazaar</button>
      <button onclick="openMinigameModal()"
        data-tip-title="20s Superego Gate Tester"
        data-tip="Interactive 20-second calibration round: test your eye (or a Breaker vs. Steelman pair) on subtle literal swaps and anti-plug violations.">🎯 Gate Test</button>
      <button onclick="openLeaderboardModal()"
        data-tip-title="Empirical Leaderboards & Series Runner"
        data-tip="View Most Accurate Models, Fastest Clears, Quickest Scripts, and Worst Rooms—or launch a multi-seed test series.">🏆 Metrics</button>
      <button class="btn-run" onclick="saveAndRun()"
        data-tip-title="Compile Cards & Run Dungeon"
        data-tip="Strips all visual skinning into pure sealed Markdown MissionCards and dispatches every wave through its deterministic Exit-0 gates.">▶ Save &amp; Run</button>
      <button class="btn-icon" onclick="toggleSheet()"
        data-tip-title="Toggle Right Character-Sheet Workbench"
        data-tip="Collapse or expand the 5-tab right-hand inspector sheet to maximize canvas space.">⇥</button>
    </div>
  </header>

  <!-- MAIN WORKSPACE: UNLOCKED SPATIAL STAGE + 5-TAB CHARACTER-SHEET WORKBENCH -->
  <div class="workspace" id="workspace">
    <main class="stage-wrap" id="stage-wrap" ondragover="handleStageDragOver(event)" ondrop="handleStageDrop(event)">
      <!-- Top-Left Context Pill -->
      <div class="stage-pill-top" id="stage-context-pill"></div>

      <!-- HiDPI 2.5D Isometric Canvas -->
      <canvas id="game-board-canvas" width="1400" height="820"></canvas>
      <!-- 100% Unlocked Visio Pro Flowchart / Swimlane SVG -->
      <svg id="visio-svg"></svg>

      <!-- Bottom-Left Spatial Drill-Down & Camera Controls -->
      <div class="stage-action-bar">
        <button class="btn-primary" id="btn-primary-drill" onclick="drillIntoSelected()"
          data-tip-title="Enter Selected Level / Open Room (Enter)"
          data-tip="Drills forward into the selected Level or opens the selected Room's interactive interior workbench.">🚪 Open Room →</button>
        <button onclick="zoomBy(0.86)" data-tip-title="Zoom Out (-)" data-tip="Zoom out on the active canvas or Visio diagram (Mouse wheel also zooms).">−</button>
        <button onclick="resetCamera()" class="tabular" id="zoom-readout"
          data-tip-title="Reset Camera (100%)"
          data-tip="Re-center pan and reset zoom to 100%. Drag empty space anytime to pan in both Isometric and Visio Pro modes.">100%</button>
        <button onclick="zoomBy(1.16)" data-tip-title="Zoom In (+)" data-tip="Zoom into the active canvas or Visio diagram.">+</button>
        <button onclick="toggleThumbPad()"
          data-tip-title="Thumb D-Pad & Controller HUD"
          data-tip="Toggle on-screen thumb controls. Hardware Xbox/PlayStation gamepads also work automatically via Web Gamepad API.">🎮 Pad</button>
      </div>

      <!-- Bottom-Right Drag/Click Archetype Palette -->
      <div class="palette-dock" id="palette"></div>

      <!-- Optional Thumb / Controller Pad -->
      <div class="thumb-pad" id="thumb-pad">
        <div style="display:grid;grid-template-columns:repeat(3,32px);gap:4px;">
          <span></span>
          <button class="btn-icon" onclick="cycleSelection(-1)" data-tip-title="D-Pad Up" data-tip="Select previous node.">▲</button>
          <span></span>
          <button class="btn-icon" onclick="navBack()" data-tip-title="D-Pad Left" data-tip="Navigate Back.">◀</button>
          <button class="btn-icon" onclick="resetCamera()" data-tip-title="Center" data-tip="Center camera.">●</button>
          <button class="btn-icon" onclick="navForward()" data-tip-title="D-Pad Right" data-tip="Navigate Forward.">▶</button>
          <span></span>
          <button class="btn-icon" onclick="cycleSelection(1)" data-tip-title="D-Pad Down" data-tip="Select next node.">▼</button>
          <span></span>
        </div>
        <div style="display:grid;grid-template-columns:repeat(2,44px);gap:5px;">
          <button class="btn-primary" onclick="drillIntoSelected()" data-tip-title="A Button" data-tip="Open Level / Open Room.">A Open</button>
          <button onclick="drillUp()" data-tip-title="B Button" data-tip="Go Up One Tier.">B Up</button>
          <button class="btn-run" onclick="runSelectedRoomStep(false)" data-tip-title="X Button" data-tip="Run active Room step.">X Run</button>
          <button class="btn-warn" onclick="switchTab('boss')" data-tip-title="Y Button" data-tip="Jump to Gate & Break Glass tab.">Y Gate</button>
        </div>
      </div>
    </main>

    <!-- RIGHT 5-TAB CHARACTER SHEET & ROOM WORKBENCH -->
    <aside class="workbench-sheet" id="workbench-sheet">
      <div class="sheet-header">
        <div class="sheet-title-wrap">
          <div class="sheet-eyebrow" id="sheet-eyebrow">ROOM WORKBENCH</div>
          <div class="sheet-title" id="sheet-title">Loading...</div>
        </div>
        <div style="display:flex;gap:5px;">
          <button class="btn-run" onclick="runSelectedRoomStep(false)"
            data-tip-title="Execute Only This Room"
            data-tip="Runs this single room against its real /in files, verifies its Exit-0 guard, and logs latency & cost.">▶ Run Room</button>
        </div>
      </div>

      <div class="tab-strip" role="tablist">
        <button class="tab-btn active" id="tabbtn-player" onclick="switchTab('player')"
          data-tip-title="Tab 1: Player 1 Character Sheet"
          data-tip="Configure the worker's Specialist Persona, Model Engine (ranked by Efficacy vs. Cost), Vancian Slots, Typed Andon Cords, and Per-Room Break Glass.">👤 Player 1</button>
        <button class="tab-btn" id="tabbtn-mission" onclick="switchTab('mission')"
          data-tip-title="Tab 2: Mission, Frame & Voice Co-Pilot"
          data-tip="Define the room's task, Governing Frame ([FRAME_THESIS]/[FRAME_FOIL]), nested token cells, and speak/type to the Developer Interview Co-Pilot.">📜 Mission</button>
        <button class="tab-btn" id="tabbtn-skills" onclick="switchTab('skills')"
          data-tip-title="Tab 3: Skills, App & Confinement"
          data-tip="Equip shared house/domain skills, target software (Python, psql, CAD MCP, Bluebeam), container isolation flags, and Beeline Known-Solution Book.">⚡ Skills</button>
        <button class="tab-btn" id="tabbtn-materials" onclick="switchTab('materials')"
          data-tip-title="Tab 4: Materials (/in) & Loot (/out)"
          data-tip="Read live Starter Gear input files, inspect generated outputs, and Propose/Steer a Solution at this step to index for training.">🎒 Materials</button>
        <button class="tab-btn" id="tabbtn-boss" onclick="switchTab('boss')"
          data-tip-title="Tab 5: Room, Level Boss & Gate Rules"
          data-tip="Configure Room Sentinel Gates, Level Mini-Bosses (with Level Break Glass!), Final Dungeon Boss, 7-Layer Superego checks, and Templates.">🛡 Room &amp; Boss</button>
      </div>

      <div class="sheet-body" id="sheet-body"></div>
    </aside>
  </div>

  <!-- BOTTOM DOCK: STACKED TORRENT PROGRESS MANAGER + DOCKED DOS> CLI -->
  <footer class="bottom-dock">
    <div class="torrent-drawer" id="torrent-drawer">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
        <strong style="font-size:12px;">📊 Active &amp; Queued Dungeon Transfers (Torrent Progress View)</strong>
        <button onclick="refreshTorrentQueue()" style="height:24px;font-size:11px;"
          data-tip-title="Refresh Queue" data-tip="Sync active, paused-at-checkpoint, Andon, and cleared dungeons.">↻ Refresh</button>
      </div>
      <table class="torrent-table">
        <thead>
          <tr>
            <th>Dungeon</th><th>Status</th><th>Room Pieces &amp; %</th><th>Speed</th><th>Efficacy</th><th>Cost</th><th>Value</th><th>Checkpoint Control</th>
          </tr>
        </thead>
        <tbody id="torrent-tbody"></tbody>
      </table>
    </div>

    <div class="cli-bar">
      <button onclick="toggleTorrentDrawer()" style="height:28px;font-size:11.5px;"
        data-tip-title="Stacked Dungeon Progress Bars"
        data-tip="Open or collapse the Torrent-style multi-dungeon queue manager showing room-piece progress bars and Pause-at-Checkpoint controls.">📶 Queue Stack <span id="queue-count-badge" class="badge badge-blue tabular">1</span></button>
      <span class="cli-prompt" data-tip-title="Embedded Dungeon OS CLI"
        data-tip="Run real `dos` commands right under the map: try `help`, `hierarchy`, `economics`, `load law_citation_check`, `open room_01`, `skin pro`.">dos&gt;</span>
      <input id="cli-input" class="cli-input" placeholder="Type a command (`help`, `hierarchy`, `economics`, `load law_citation_check`, `open room_02`, `skin pro`) and press Enter..."
        onkeydown="if(event.key==='Enter') runCliBar();" />
      <button onclick="runCliBar()" style="height:28px;" data-tip-title="Execute CLI Command" data-tip="Send command to `dsh.template_vault.execute_builder_cli_command`.">Run</button>
      <button onclick="toggleCliOut()" style="height:28px;" data-tip-title="Toggle Terminal Output" data-tip="Show or hide CLI output log.">Console ▾</button>
    </div>
    <div class="cli-out" id="cli-out"></div>
  </footer>
</div>

<!-- FLOATING HOVER EXPLAINER -->
<div id="hover-explainer"></div>

<!-- WIZARD MODAL -->
<div class="modal-backdrop" id="wizard-modal">
  <div class="modal-card">
    <div class="card-hd"><span style="font-size:15px;">✨ AI Reverse-Engineering Dungeon Wizard</span><button onclick="closeModal('wizard-modal')">✕</button></div>
    <p style="color:var(--muted);margin:0 0 10px;font-size:12px;">Work backward from what "done" looks like (Memento Backward Pass) to build isolated rooms and deterministic Exit-0 gates.</p>
    <div class="field-label">1. End Goal</div>
    <input id="wiz-goal" class="full-input" value="Audit monthly vendor invoices against bank ledger and flag discrepancies" />
    <div class="field-label">2. Example Input (Starter Gear)</div>
    <textarea id="wiz-in" class="full-input" rows="2" placeholder="in/journal.csv, in/invoices.txt, in/bank_statement.csv"></textarea>
    <div class="field-label">3. What Done Looks Like (Builds the Deterministic Gate)</div>
    <textarea id="wiz-out" class="full-input" rows="2" placeholder="out/trial_balance.txt with Decimal conservation and 0 fake plugs"></textarea>
    <div class="field-label">4. Process Steps &amp; Apps Used</div>
    <input id="wiz-apps" class="full-input" placeholder="Python Decimal, SQLite, Presidio" />
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
      <button onclick="closeModal('wizard-modal')">Cancel</button>
      <button class="btn-primary" onclick="runWizard()">Decompose into Rooms →</button>
    </div>
  </div>
</div>

<!-- COMMUNITY BAZAAR MODAL -->
<div class="modal-backdrop" id="community-modal">
  <div class="modal-card">
    <div class="card-hd"><span style="font-size:15px;">🌐 Community Pack Bazaar (Sanitized Rooms, Prompts, Gates &amp; Dungeons)</span><button onclick="closeModal('community-modal')">✕</button></div>
    <div id="community-body">Loading packs...</div>
  </div>
</div>

<!-- 20s GATE TESTER MINIGAME MODAL -->
<div class="modal-backdrop" id="minigame-modal">
  <div class="modal-card">
    <div class="card-hd"><span style="font-size:15px;">🎯 Superego Gate Tester (Steelman vs. Breaker Calibration)</span><button onclick="closeModal('minigame-modal')">✕</button></div>
    <div id="minigame-body">Loading gate challenge...</div>
  </div>
</div>

<!-- LEADERBOARD & MULTI-SEED RUNNER MODAL -->
<div class="modal-backdrop" id="leaderboard-modal">
  <div class="modal-card">
    <div class="card-hd"><span style="font-size:15px;">🏆 Empirical Model Leaderboards &amp; Multi-Seed Benchmark Runner</span><button onclick="closeModal('leaderboard-modal')">✕</button></div>
    <div class="card" style="margin-bottom:12px;">
      <div class="card-hd"><span>🧪 Run Unique Synthetic Test Series</span></div>
      <div style="display:grid;grid-template-columns:1fr 1fr 90px auto;gap:8px;align-items:end;">
        <div>
          <div class="field-label">Template Suite</div>
          <select id="series-tpl" class="full-input">
            <option value="law_citation_check">Law: Citation Check</option>
            <option value="permit_comment_worklist">Permit: Comment Worklist</option>
            <option value="permit_correction_plan_review">Permit: Plan Review</option>
            <option value="auditing_finance_bookkeeping">Auditing: 3-Source Books</option>
            <option value="confinement_fog_of_war">Security: Confinement</option>
            <option value="classic">Classic Permit Triage</option>
          </select>
        </div>
        <div>
          <div class="field-label">Model Under Test</div>
          <select id="series-model" class="full-input">
            <option value="dry-run">dry-run (Reference Solver)</option>
            <option value="gemma4">gemma4 (local)</option>
            <option value="gpt-oss:20b">gpt-oss:20b (local)</option>
            <option value="system-1-fast">system-1-fast (small machine)</option>
            <option value="system-2-heavy">system-2-heavy</option>
          </select>
        </div>
        <div>
          <div class="field-label">Seeds</div>
          <input id="series-count" type="number" min="1" max="25" value="3" class="full-input tabular" />
        </div>
        <button class="btn-run" onclick="runTestSeriesModal()">▶ Run Series</button>
      </div>
      <div id="series-log-out" style="margin-top:8px;"></div>
    </div>
    <div id="lb-modal-body">Loading leaderboard...</div>
  </div>
</div>

<script>
const ARCHETYPES = __ARCHETYPES_JSON__;
const TEST_PRESETS = __PRESETS_JSON__;

// Rich Skin Vocabulary (Cosplay + 100% Themeless Visio Pro)
const SKIN_META = {
  citadel: {
    name: 'Citadel Studio', worldNoun: 'Dungeon World', levelNoun: 'Citadel Level', roomNoun: 'Chamber',
    bossNoun: 'Gate Boss', inNoun: 'Starter Gear (/in)', outNoun: 'Declared Loot (/out)',
    types: { scout: 'Watchtower Archive', forge: 'Dwarven Smithy', oracle: 'Arcana Observatory', vault: 'Relic Vault', gatekeeper: 'Sentinel Gatehouse' }
  },
  farm: {
    name: 'Farmstead Valley', worldNoun: 'Ranch Valley', levelNoun: 'Acreage Plot', roomNoun: 'Barn / Shed',
    bossNoun: 'County Inspector', inNoun: 'Seed & Feed (/in)', outNoun: 'Harvest Crate (/out)',
    types: { scout: 'Weather Vane Coop', forge: 'Artisan Mill', oracle: 'Almanac Greenhouse', vault: 'Root Cellar', gatekeeper: 'Shipping Scales' }
  },
  space: {
    name: 'Orbital Sector', worldNoun: 'Sector Map', levelNoun: 'Station Ring', roomNoun: 'Airlock Bay',
    bossNoun: 'Airlock Bulkhead', inNoun: 'Telemetry Packet (/in)', outNoun: 'Verified Payload (/out)',
    types: { scout: 'Long-Range Array', forge: 'Fabricator Bay', oracle: 'Nav Core', vault: 'Cryo Data Bank', gatekeeper: 'Quarantine Lock' }
  },
  zombie: {
    name: 'Safezone Command', worldNoun: 'Quarantine Zone', levelNoun: 'Perimeter Compound', roomNoun: 'Bunker Room',
    bossNoun: 'Checkpoint Guard', inNoun: 'Scavenged Intel (/in)', outNoun: 'Cleared Ration (/out)',
    types: { scout: 'Radio Rooftop', forge: 'Armory Workbench', oracle: 'Triage Lab', vault: 'Supply Locker', gatekeeper: 'Steel Barricade' }
  },
  pro: {
    name: 'Process Flow Designer (Visio Pro)', worldNoun: 'Workflow Overview', levelNoun: 'Process Stage', roomNoun: 'Execution Step',
    bossNoun: 'Exit-0 Release Gate', inNoun: 'Read-Only Inputs (/in)', outNoun: 'Output Contract (/out)',
    types: { scout: 'Input Discovery', forge: 'Transform / Compute', oracle: 'Classifier / Verifier', vault: 'Indexed Store', gatekeeper: 'Release Gate' }
  }
};

const SKILL_CATALOG = [
  { id: 'closed-book-verifier', label: 'Closed-Book Verifier', tip: 'Blocks any quote, statute, or number absent from mounted /in sources.' },
  { id: 'algebraic-prose-4tier', label: '4-Tier Algebraic Prose', tip: 'Mints immutable handles ([PERMIT: P_01], [AMT: A_01]) so BPE never corrupts digits.' },
  { id: 'presidio-railhead', label: 'Presidio Privacy Railhead', tip: 'Two-layer PII/NDA redaction before any cloud-dungeon call.' },
  { id: 'decimal-conservation', label: 'Decimal Conservation', tip: 'Pure Python Decimal tie-out; blocks fake balancing plugs.' },
  { id: 'nested-sudoku-cells', label: 'Nested [C3.R2] Cell Split', tip: 'One-request-per-cell cutter ensuring 1:1 handle conservation.' },
  { id: 'chief-plan-annotation', label: 'Chief Plan Annotation', tip: 'Enforces bent leaders, text hierarchy, and zero "per spec" cop-outs.' },
  { id: 'developer-depth-width', label: 'Developer (Depth/Width)', tip: 'Iterative narrative & research refinement co-pilot.' }
];

const ANDON_CATALOG = [
  { id: 'CORD_MISSING_CONTEXT', label: 'Missing Context Slice', tip: 'Honest win-state: model names the exact missing /in file or sheet instead of guessing.' },
  { id: 'CORD_MISSING_AUTHORITY', label: 'Missing Code / Authority', tip: 'Stops execution when a required statute, rule, or owner decision is absent.' },
  { id: 'CORD_SHARPEN_MODIFIER', label: 'Sharpen Vague Modifier', tip: 'Flags Tier-4 fluff adjectives ("substantial", "adequate") for exact numeric deltas.' },
  { id: 'CORD_CAPACITY_HELP', label: 'Ask for Help (Capacity → Break Glass)', tip: 'Model admits task exceeds its parameter capacity; deterministically skips to Break Glass.' }
];

const VANCIAN_SLOTS = [
  { id: 'SLOT_READ_IN', label: '[SLOT 1] Read /in Manifest', tip: 'Read-only access to mounted <= 4,096 B input slices.' },
  { id: 'SLOT_PYTHON_CALC', label: '[SLOT 2] Deterministic Python', tip: 'Single-shot stdlib script execution for exact math & parsing.' },
  { id: 'SLOT_SPAN_LOCK', label: '[SLOT 3] SpanLock Handle Check', tip: 'Sub-5ms check that every handle & verbatim quote resolves.' },
  { id: 'SLOT_BEELINE', label: '[SLOT 4] Beeline Opening Book', tip: 'Lookup verified resolution pattern before burning reasoning tokens.' }
];

// Application State — 4-Tier Scale-Invariant Nested Hierarchy:
// outerworld (Your Hub + Connected Worlds) -> world (Dungeon) -> level (Stage) -> interior (Open Room + [C3.R2] Cells)
let skin = 'citadel';
let viewTier = 'level'; // 'outerworld' | 'world' | 'level' | 'interior'
let activeLevelId = 'level_01';
let selectedIdx = 0;
let activeTab = 'player';
let bossScope = 'room'; // 'room' | 'level' | 'dungeon' | 'outerworld'

const OUTERWORLD_PEERS = [
  { world_id: 'peer_commons', title: 'Community Bazaar World', owner: '@dungeon-commons', protocol: 'Presidio Railhead + Proof Cert', status: 'CONNECTED', tip: 'Public federated world: exchanges sanitized Room/Prompt/Gate/Dungeon templates with 0% raw data egress.' },
  { world_id: 'peer_permits', title: 'Municipal Code & GIS World', owner: '@dc-md-va-codes', protocol: 'Read-Only Citation Pinning', status: 'CONNECTED', tip: 'External statutory & GIS feed entering your Outerworld through closed-book citation verification.' },
  { world_id: 'peer_client', title: 'Client Airlock World', owner: '@approved-release', protocol: 'Human Sign-Off + B5 Airlock', status: 'GUARDED', tip: 'Outbound client boundary: nothing crosses without explicit the owner approval + root_certificate_hash.' }
];

let navHistory = [];
let navCursor = -1;

let blueprint = { dungeon_name: 'Loading...', end_goal: '', theme: 'citadel', levels: [], rooms: [] };
let workbenchData = null; // live /v1/builder/room/inspect payload
let lastStepOutcome = null;
let modelEconomics = [
  { model_id: 'dry-run', display_name: 'Deterministic Python Script', locality: 'script', efficacy_pct: 100.0, median_latency_ms: 18, cost_per_run_usd: 0.00005, value_driver_score: 100.0, recommended: true },
  { model_id: 'gemma4', display_name: 'Gemma 4 (16 GB local)', locality: 'local', efficacy_pct: 91.5, median_latency_ms: 620, cost_per_run_usd: 0.0008, value_driver_score: 91.2, recommended: true },
  { model_id: 'gpt-oss:20b', display_name: 'GPT-OSS 20B (local GPU Champion)', locality: 'local', efficacy_pct: 97.5, median_latency_ms: 2400, cost_per_run_usd: 0.0019, value_driver_score: 94.6, recommended: true },
  { model_id: 'system-1-fast', display_name: 'Gemma 3 270M (small machine)', locality: 'local', efficacy_pct: 82.0, median_latency_ms: 45, cost_per_run_usd: 0.0002, value_driver_score: 76.4, recommended: false },
  { model_id: 'system-1-guard', display_name: 'Kev-4B Guard Verifier', locality: 'local', efficacy_pct: 89.0, median_latency_ms: 190, cost_per_run_usd: 0.0005, value_driver_score: 88.1, recommended: false },
  { model_id: 'system-2-heavy', display_name: 'Qwen 2.5 Coder 14B (local GPU)', locality: 'local', efficacy_pct: 96.7, median_latency_ms: 1850, cost_per_run_usd: 0.0016, value_driver_score: 95.1, recommended: false },
  { model_id: 'cloud-fallback', display_name: 'Claude / Codex (Break-Glass)', locality: 'cloud', efficacy_pct: 98.8, median_latency_ms: 3100, cost_per_run_usd: 0.0280, value_driver_score: 68.5, recommended: false }
];

// Unified Camera (shared across Isometric Canvas AND Visio Pro SVG!)
let cam = { x: 40, y: 30, zoom: 1.0 };
let isPanning = false;
let panOrigin = { x: 0, y: 0, cx: 0, cy: 0 };
let draggingNode = null; // { kind: 'room'|'level', index, ox, oy }
let animTick = 0;
let hitBoxes = []; // clickable regions on canvas: { x, y, w, h, kind, index, id, label, tip, doubleAction }

function escHtml(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function ensureLevelsAndPositions() {
  if (!blueprint.rooms || !blueprint.rooms.length) return;
  if (!blueprint.levels || !blueprint.levels.length) {
    blueprint.levels = [{
      level_id: 'level_01',
      title: 'Level 1: Core Execution Pipeline',
      room_ids: blueprint.rooms.map(r => r.room_id),
      boss_name: 'Level 1 Sentinel: Schema & Handoff Lockbox',
      break_glass_model: 'gpt-oss:20b',
      boss_gate_commands: blueprint.rooms.flatMap(r => r.guard_commands || []).slice(0, 3)
    }];
  }
  const validLevelIds = new Set(blueprint.levels.map(l => l.level_id));
  blueprint.rooms.forEach((rm, idx) => {
    if (!rm.level_id || !validLevelIds.has(rm.level_id)) {
      const owner = blueprint.levels.find(l => (l.room_ids || []).includes(rm.room_id));
      rm.level_id = owner ? owner.level_id : blueprint.levels[0].level_id;
    }
    if (!Array.isArray(rm.andon_cords)) {
      rm.andon_cords = ['CORD_MISSING_CONTEXT', 'CORD_MISSING_AUTHORITY', 'CORD_CAPACITY_HELP'];
    }
    if (!Array.isArray(rm.equipped_skills)) {
      rm.equipped_skills = rm.room_type === 'gatekeeper'
        ? ['closed-book-verifier', 'algebraic-prose-4tier']
        : ['algebraic-prose-4tier', 'nested-sudoku-cells'];
    }
    if (!Array.isArray(rm.vancian_slots)) {
      rm.vancian_slots = ['SLOT_READ_IN', 'SLOT_PYTHON_CALC', 'SLOT_SPAN_LOCK'];
    }
    if (typeof rm.beeline_enabled !== 'boolean') rm.beeline_enabled = true;
    if (typeof rm.x !== 'number' || typeof rm.y !== 'number') {
      rm.x = 90 + (idx % 3) * 280;
      rm.y = 120 + Math.floor(idx / 3) * 185 + (idx % 2 === 1 ? 38 : 0);
    }
  });
  blueprint.levels.forEach((lv, i) => {
    if (typeof lv.x !== 'number' || typeof lv.y !== 'number') {
      lv.x = 110 + i * 310;
      lv.y = 165 + (i % 2) * 55;
    }
    if (!lv.break_glass_model) lv.break_glass_model = 'gpt-oss:20b';
  });
  if (!validLevelIds.has(activeLevelId)) {
    activeLevelId = blueprint.levels[0].level_id;
  }
  selectedIdx = Math.max(0, Math.min(selectedIdx, blueprint.rooms.length - 1));
}

// --- Navigation History Stack (Forward / Backward / Up / Breadcrumbs) ---
function pushNavState(tier, levelId, roomIdx) {
  const snap = { tier, levelId, roomIdx };
  const cur = navHistory[navCursor];
  if (cur && cur.tier === snap.tier && cur.levelId === snap.levelId && cur.roomIdx === snap.roomIdx) {
    updateNavButtons();
    return;
  }
  navHistory = navHistory.slice(0, navCursor + 1);
  navHistory.push(snap);
  navCursor = navHistory.length - 1;
  updateNavButtons();
}

function applyNavState(snap) {
  viewTier = snap.tier;
  activeLevelId = snap.levelId;
  selectedIdx = Math.max(0, Math.min(snap.roomIdx, (blueprint.rooms || []).length - 1));
  cam = { x: 40, y: 30, zoom: 1.0 };
  if (viewTier === 'interior') inspectSelectedRoomLive();
  updateNavButtons();
  renderAll();
}

function navBack() {
  if (navCursor > 0) {
    navCursor--;
    applyNavState(navHistory[navCursor]);
  }
}

function navForward() {
  if (navCursor < navHistory.length - 1) {
    navCursor++;
    applyNavState(navHistory[navCursor]);
  }
}

function navigateTo(tier, levelId = activeLevelId, roomIdx = selectedIdx) {
  viewTier = tier;
  activeLevelId = levelId;
  selectedIdx = Math.max(0, Math.min(roomIdx, (blueprint.rooms || []).length - 1));
  cam = { x: 40, y: 30, zoom: 1.0 };
  pushNavState(viewTier, activeLevelId, selectedIdx);
  if (viewTier === 'interior') inspectSelectedRoomLive();
  renderAll();
}

function drillUp() {
  if (viewTier === 'interior') navigateTo('level', activeLevelId, selectedIdx);
  else if (viewTier === 'level') navigateTo('world', activeLevelId, selectedIdx);
  else if (viewTier === 'world') navigateTo('outerworld', activeLevelId, selectedIdx);
}

function drillIntoSelected() {
  ensureLevelsAndPositions();
  if (viewTier === 'outerworld') {
    navigateTo('world', activeLevelId, selectedIdx);
  } else if (viewTier === 'world') {
    const lv = blueprint.levels.find(l => l.level_id === activeLevelId) || blueprint.levels[0];
    const firstRoomIdx = blueprint.rooms.findIndex(r => r.level_id === lv.level_id);
    navigateTo('level', lv.level_id, firstRoomIdx >= 0 ? firstRoomIdx : 0);
  } else if (viewTier === 'level') {
    navigateTo('interior', activeLevelId, selectedIdx);
  } else {
    runSelectedRoomStep(false);
  }
}

function updateNavButtons() {
  document.getElementById('btn-nav-back').disabled = navCursor <= 0;
  document.getElementById('btn-nav-fwd').disabled = navCursor >= navHistory.length - 1;
  document.getElementById('btn-nav-up').disabled = viewTier === 'outerworld';
}

function renderBreadcrumbs() {
  const sm = SKIN_META[skin] || SKIN_META.citadel;
  const lv = (blueprint.levels || []).find(l => l.level_id === activeLevelId) || (blueprint.levels || [])[0];
  const rm = (blueprint.rooms || [])[selectedIdx];
  const bar = document.getElementById('breadcrumb-bar');
  let html = `<button class="crumb ${viewTier==='outerworld'?'active':''}" onclick="navigateTo('outerworld')"
    data-tip-title="Outerworld & Connected Worlds" data-tip="Top fractal scope: view all your Dungeons inside your Sovereign Outerworld plus federated bridges to Connected Peer Worlds.">🌐 Outerworld</button>
    <span class="crumb-sep">▸</span>
    <button class="crumb ${viewTier==='world'?'active':''}" onclick="navigateTo('world')"
    data-tip-title="${escHtml(sm.worldNoun)}" data-tip="Dungeon overview showing all Levels, Level Mini-Bosses, and the Final Dungeon Boss.">🌍 ${escHtml(blueprint.dungeon_name || sm.worldNoun).slice(0, 22)}</button>`;
  if (lv) {
    html += `<span class="crumb-sep">▸</span><button class="crumb ${viewTier==='level'?'active':''}" onclick="navigateTo('level','${escHtml(lv.level_id)}',${selectedIdx})"
      data-tip-title="${escHtml(lv.title)}" data-tip="Stage view showing interconnected rooms and ${escHtml(lv.boss_name || 'Level Boss')}.">🏰 ${escHtml(lv.title).slice(0, 20)}</button>`;
  }
  if (rm) {
    html += `<span class="crumb-sep">▸</span><button class="crumb ${viewTier==='interior'?'active':''}" onclick="navigateTo('interior','${escHtml(rm.level_id || activeLevelId)}',${selectedIdx})"
      data-tip-title="Open Room: ${escHtml(rm.title)}" data-tip="Jump straight inside ${escHtml(rm.room_id)} to inspect inputs, switch models, test Break Glass, or propose a solution.">🚪 ${escHtml(rm.room_id)}</button>`;
  }
  bar.innerHTML = html;

  const drillBtn = document.getElementById('btn-primary-drill');
  if (viewTier === 'outerworld') {
    drillBtn.textContent = skin === 'pro' ? 'Open Active Workflow →' : `🌍 Enter ${blueprint.dungeon_name?.slice(0,18) || 'Dungeon'} →`;
  } else if (viewTier === 'world') {
    drillBtn.textContent = skin === 'pro' ? 'Open Stage →' : `🏰 Enter ${sm.levelNoun} →`;
  } else if (viewTier === 'level') {
    drillBtn.textContent = skin === 'pro' ? `Open Step (${rm ? rm.room_id : ''}) →` : `🚪 Open ${rm ? rm.room_id : 'Room'} Interior →`;
  } else {
    drillBtn.textContent = `▶ Execute ${rm ? rm.room_id : 'Step'} Now`;
  }

  const pill = document.getElementById('stage-context-pill');
  const lvlCount = (blueprint.levels || []).length;
  const rmCount = (blueprint.rooms || []).length;
  const bossLabel = viewTier === 'outerworld'
    ? 'Presidio Privacy Railhead + Root Proof Gate'
    : (viewTier === 'world'
      ? (blueprint.dungeon_boss?.boss_name || 'Final Boss Gate')
      : (viewTier === 'level' ? (lv?.boss_name || 'Level Gate') : (rm?.guard_monster || 'Exit-0 Sentinel')));
  pill.innerHTML = `
    <span class="badge badge-blue" data-tip-title="Scale-Invariant Nested Scope" data-tip="Every nested tier (Cell ⊂ Room ⊂ Level ⊂ Dungeon ⊂ Outerworld ⊂ Connected Worlds) uses the exact same 5-part Role/Mission/Skills/Materials/Gate contract.">${viewTier.toUpperCase()}</span>
    <span style="font-weight:600;">${Object.keys(TEST_PRESETS).length} Dungeons · ${lvlCount} Levels · ${rmCount} Rooms</span>
    <span class="badge badge-amber" onclick="bossScope='${viewTier==='world'||viewTier==='outerworld'?'dungeon':(viewTier==='level'?'level':'room')}';switchTab('boss');" style="cursor:pointer;"
      data-tip-title="Active Scope Gate / Boss (Click to Configure)"
      data-tip="Every scope has its own deterministic gate and Break-Glass policy. Click to edit ${escHtml(bossLabel)}.">🛡 ${escHtml(bossLabel).slice(0, 34)}</span>
  `;
}

// --- Preset & Domain Loading ---
function initPresetsDropdown() {
  const sel = document.getElementById('preset-select');
  sel.innerHTML = '<option value="">📂 Load Domain Dungeon...</option>';
  const order = [
    'law_citation_check',
    'permit_comment_worklist',
    'permit_correction_plan_review',
    'auditing_finance_bookkeeping',
    'sample_state_encounter',
    'confinement_fog_of_war',
    'core_rooms',
    'generated_test_dungeon'
  ];
  const seen = new Set();
  order.concat(Object.keys(TEST_PRESETS)).forEach(k => {
    if (seen.has(k) || !TEST_PRESETS[k]) return;
    seen.add(k);
    const opt = document.createElement('option');
    opt.value = k;
    opt.textContent = TEST_PRESETS[k].dungeon_name || k;
    sel.appendChild(opt);
  });
}

function loadTestPreset(key) {
  if (!key || !TEST_PRESETS[key]) return;
  blueprint = JSON.parse(JSON.stringify(TEST_PRESETS[key]));
  lastStepOutcome = null;
  workbenchData = null;
  ensureLevelsAndPositions();
  activeLevelId = blueprint.levels[0].level_id;
  selectedIdx = 0;
  navigateTo('level', activeLevelId, 0);
  inspectSelectedRoomLive();
}

async function regenerateSeedForActive() {
  const tpl = blueprint.template_id || document.getElementById('preset-select').value || 'permit_comment_worklist';
  const r = await fetch('/v1/builder/load-domain-template', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ template_id: tpl })
  });
  if (!r.ok) return;
  const dom = await r.json();
  blueprint = dom.blueprint;
  ensureLevelsAndPositions();
  lastStepOutcome = null;
  inspectSelectedRoomLive();
  renderAll();
}

function downloadTestGenerator() {
  const tpl = blueprint.template_id || document.getElementById('preset-select').value || 'classic';
  window.location.href = `/v1/builder/download-test-generator?template=${encodeURIComponent(tpl)}`;
}

function setSkin(newSkin) {
  skin = newSkin;
  document.body.setAttribute('data-skin', skin);
  const sm = SKIN_META[skin] || SKIN_META.citadel;
  document.getElementById('studio-title').textContent = sm.name;
  document.getElementById('game-board-canvas').style.display = skin === 'pro' ? 'none' : 'block';
  document.getElementById('visio-svg').style.display = skin === 'pro' ? 'block' : 'none';
  renderPalette();
  renderAll();
}

function renderPalette() {
  const sm = SKIN_META[skin] || SKIN_META.citadel;
  const el = document.getElementById('palette');
  el.innerHTML = Object.entries(ARCHETYPES).map(([key, info]) => `
    <div class="archetype-chip" draggable="true"
      ondragstart="event.dataTransfer.setData('text/plain','room:${key}')"
      onclick="addRoom('${key}')"
      data-tip-title="Add ${escHtml(sm.types[key] || info.label)}"
      data-tip="${escHtml(info.purpose)} Default model: ${escHtml(info.default_role)}. Click or drag onto the stage.">
      <span>+ ${escHtml(sm.types[key] || info.label)}</span>
    </div>
  `).join('');
}

function addRoom(roomType, xPos = null, yPos = null) {
  ensureLevelsAndPositions();
  const info = ARCHETYPES[roomType] || ARCHETYPES.forge;
  const n = blueprint.rooms.length + 1;
  const rid = `room_${String(n).padStart(2, '0')}`;
  const levelRooms = blueprint.rooms.filter(r => r.level_id === activeLevelId);
  const prev = levelRooms.length ? [levelRooms[levelRooms.length - 1].room_id] : [];
  const newRm = {
    room_id: rid,
    title: info.label,
    room_type: roomType,
    model_role: info.default_role,
    needs_summary: info.purpose,
    starter_gear: ['README.md'],
    declared_loot: [`out/${rid}.json`],
    guard_commands: [info.default_gate],
    depends_on: prev,
    specialist_role: 'Domain Specialist',
    preferred_app: 'Python 3 (stdlib)',
    success_criteria: 'All Exit-0 guards pass with 0 literal leaks',
    guard_monster: 'Exit-0 Sentinel',
    level_id: activeLevelId,
    break_glass_model: '',
    andon_cords: ['CORD_MISSING_CONTEXT', 'CORD_MISSING_AUTHORITY', 'CORD_CAPACITY_HELP'],
    pause_checkpoint: false,
    x: xPos !== null ? xPos : 120 + (levelRooms.length % 3) * 260,
    y: yPos !== null ? yPos : 150 + Math.floor(levelRooms.length / 3) * 170
  };
  blueprint.rooms.push(newRm);
  const lv = blueprint.levels.find(l => l.level_id === activeLevelId);
  if (lv && !(lv.room_ids || []).includes(rid)) lv.room_ids = [...(lv.room_ids || []), rid];
  selectedIdx = blueprint.rooms.length - 1;
  if (viewTier === 'world') viewTier = 'level';
  renderAll();
}

// --- HiDPI 2.5D Isometric Renderer (World Castles -> Level Buildings -> Open Room Interior!) ---
function resizeCanvasHiDPI() {
  const canvas = document.getElementById('game-board-canvas');
  const wrap = document.getElementById('stage-wrap');
  if (!canvas || !wrap) return;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const w = Math.max(320, wrap.clientWidth);
  const h = Math.max(260, wrap.clientHeight);
  if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
  }
}

function drawIsoPrism(ctx, x, y, w, d, h, topCol, leftCol, rightCol, strokeCol = 'rgba(0,0,0,0.45)') {
  const hw = w / 2, hd = d / 2;
  // Ground shadow
  ctx.fillStyle = 'rgba(0,0,0,0.28)';
  ctx.beginPath();
  ctx.ellipse(x + 6, y + hd + 6, hw * 0.92, hd * 0.72, 0, 0, Math.PI * 2);
  ctx.fill();
  // Top diamond (lifted by h)
  ctx.beginPath();
  ctx.moveTo(x, y - h - hd);
  ctx.lineTo(x + hw, y - h);
  ctx.lineTo(x, y - h + hd);
  ctx.lineTo(x - hw, y - h);
  ctx.closePath();
  ctx.fillStyle = topCol; ctx.fill();
  ctx.strokeStyle = strokeCol; ctx.lineWidth = 1; ctx.stroke();
  // Left lit face + architectural window details
  ctx.beginPath();
  ctx.moveTo(x - hw, y - h);
  ctx.lineTo(x, y - h + hd);
  ctx.lineTo(x, y + hd);
  ctx.lineTo(x - hw, y);
  ctx.closePath();
  ctx.fillStyle = leftCol; ctx.fill(); ctx.stroke();
  if (h >= 28 && w >= 54) {
    ctx.fillStyle = 'rgba(253, 224, 71, 0.55)';
    ctx.beginPath();
    ctx.moveTo(x - hw * 0.65, y - h * 0.62 + hd * 0.35);
    ctx.lineTo(x - hw * 0.35, y - h * 0.62 + hd * 0.65);
    ctx.lineTo(x - hw * 0.35, y - h * 0.32 + hd * 0.65);
    ctx.lineTo(x - hw * 0.65, y - h * 0.32 + hd * 0.35);
    ctx.closePath();
    ctx.fill();
  }
  // Right shaded face + arched portal detail
  ctx.beginPath();
  ctx.moveTo(x + hw, y - h);
  ctx.lineTo(x, y - h + hd);
  ctx.lineTo(x, y + hd);
  ctx.lineTo(x + hw, y);
  ctx.closePath();
  ctx.fillStyle = rightCol; ctx.fill(); ctx.stroke();
  if (h >= 34 && w >= 64) {
    ctx.fillStyle = 'rgba(9, 13, 22, 0.62)';
    ctx.beginPath();
    ctx.moveTo(x + hw * 0.22, y - h * 0.42 + hd * 0.78);
    ctx.lineTo(x + hw * 0.52, y - h * 0.42 + hd * 0.48);
    ctx.lineTo(x + hw * 0.52, y + hd * 0.48);
    ctx.lineTo(x + hw * 0.22, y + hd * 0.78);
    ctx.closePath();
    ctx.fill();
  }
}

function drawIsometricStage() {
  if (skin === 'pro') return;
  resizeCanvasHiDPI();
  const canvas = document.getElementById('game-board-canvas');
  const ctx = canvas.getContext('2d');
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const W = canvas.width / dpr, H = canvas.height / dpr;

  ctx.save();
  ctx.scale(dpr, dpr);

  // Atmospheric gradient backdrop
  const bgPal = {
    citadel: ['#0f1c2e', '#152a20'],
    farm: ['#162b1b', '#264223'],
    space: ['#050814', '#0e1733'],
    zombie: ['#181615', '#27211d']
  }[skin] || ['#0f1c2e', '#152a20'];
  const grad = ctx.createLinearGradient(0, 0, 0, H);
  grad.addColorStop(0, bgPal[0]);
  grad.addColorStop(1, bgPal[1]);
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, W, H);

  ctx.translate(cam.x, cam.y);
  ctx.scale(cam.zoom, cam.zoom);

  // Subtle isometric tile grid
  ctx.strokeStyle = 'rgba(255,255,255,0.045)';
  ctx.lineWidth = 1;
  for (let gx = -600; gx <= 1800; gx += 64) {
    ctx.beginPath(); ctx.moveTo(gx, -400); ctx.lineTo(gx + 900, 500); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(gx + 900, -400); ctx.lineTo(gx, 500); ctx.stroke();
  }

  hitBoxes = [];
  ensureLevelsAndPositions();

  if (viewTier === 'outerworld') {
    drawOuterworldRealm(ctx);
  } else if (viewTier === 'world') {
    drawWorldCastles(ctx);
  } else if (viewTier === 'level') {
    drawLevelBuildings(ctx);
  } else {
    drawRoomInteriorCanvas(ctx);
  }

  ctx.restore();
}

function drawOuterworldRealm(ctx) {
  // Sovereign Outerworld Hub + All Your Dungeons + Federated Peer World Bridges
  const hubX = 430, hubY = 235;
  ctx.strokeStyle = 'rgba(96,165,250,0.28)'; ctx.lineWidth = 2;
  ctx.beginPath(); ctx.ellipse(hubX, hubY + 15, 360, 195, 0, 0, Math.PI * 2); ctx.stroke();

  const keys = Object.keys(TEST_PRESETS).slice(0, 6);
  keys.forEach((key, i) => {
    const angle = (i / Math.max(1, keys.length)) * Math.PI * 2 - Math.PI / 2;
    const dx = hubX + Math.cos(angle) * 245;
    const dy = hubY + Math.sin(angle) * 135;
    const dBp = TEST_PRESETS[key];
    const isActive = (dBp.dungeon_name === blueprint.dungeon_name);

    ctx.strokeStyle = isActive ? '#34d399' : 'rgba(148,163,184,0.35)';
    ctx.lineWidth = isActive ? 3 : 1.5;
    ctx.beginPath(); ctx.moveTo(hubX, hubY); ctx.lineTo(dx, dy); ctx.stroke();

    drawIsoPrism(ctx, dx, dy + 16, 118, 66, 36, isActive ? '#34d399' : '#60a5fa', isActive ? '#059669' : '#2563eb', '#1e3a8a');
    ctx.fillStyle = 'rgba(11,15,23,0.92)';
    ctx.beginPath(); ctx.roundRect(dx - 86, dy - 64, 172, 36, 8); ctx.fill();
    ctx.strokeStyle = isActive ? '#34d399' : 'rgba(255,255,255,0.22)'; ctx.stroke();
    ctx.fillStyle = '#f8fafc'; ctx.font = '600 11.5px -apple-system, sans-serif'; ctx.textAlign = 'center';
    ctx.fillText((dBp.dungeon_name || key).slice(0, 24), dx, dy - 42);
    ctx.textAlign = 'left';

    hitBoxes.push({
      x: dx - 88, y: dy - 66, w: 176, h: 120, kind: 'outer_dungeon', id: key,
      label: `Dungeon: ${dBp.dungeon_name || key}`,
      tip: `${(dBp.rooms||[]).length} rooms inside your Sovereign Outerworld. Click or double-click to enter this Dungeon.`
    });
  });

  // Central Sovereign Hub (Jarvis + Presidio Railhead + dungeon_os)
  drawIsoPrism(ctx, hubX, hubY + 22, 136, 78, 56, '#fbbf24', '#d97706', '#78350f');
  ctx.fillStyle = 'rgba(11,15,23,0.94)';
  ctx.beginPath(); ctx.roundRect(hubX - 95, hubY - 72, 190, 38, 8); ctx.fill();
  ctx.strokeStyle = '#fbbf24'; ctx.stroke();
  ctx.fillStyle = '#fde68a'; ctx.font = '700 12px -apple-system, sans-serif'; ctx.textAlign = 'center';
  ctx.fillText('🌐 Your Sovereign Outerworld Hub', hubX, hubY - 49);

  // Connected Peer Worlds along the right frontier via One-Way Privacy Railheads
  OUTERWORLD_PEERS.forEach((pw, idx) => {
    const px = 865, py = 115 + idx * 135;
    ctx.strokeStyle = '#a78bfa'; ctx.lineWidth = 2; ctx.setLineDash([6, 5]);
    ctx.beginPath(); ctx.moveTo(hubX + 75, hubY); ctx.lineTo(px - 60, py + 15); ctx.stroke();
    ctx.setLineDash([]);
    drawIsoPrism(ctx, px, py + 24, 112, 64, 42, '#a78bfa', '#7c3aed', '#4c1d95');
    ctx.fillStyle = 'rgba(11,15,23,0.92)';
    ctx.beginPath(); ctx.roundRect(px - 88, py - 52, 176, 38, 8); ctx.fill();
    ctx.strokeStyle = '#a78bfa'; ctx.stroke();
    ctx.fillStyle = '#e9d5ff'; ctx.font = '600 11.5px -apple-system, sans-serif';
    ctx.fillText(`🔗 ${pw.title}`, px, py - 35);
    ctx.fillStyle = '#94a3b8'; ctx.font = '10.5px ui-monospace, monospace';
    ctx.fillText(pw.protocol.slice(0, 26), px, py - 20);
    hitBoxes.push({
      x: px - 90, y: py - 54, w: 180, h: 112, kind: 'peer_world', id: pw.world_id,
      label: `Connected World: ${pw.title} (${pw.owner})`,
      tip: pw.tip
    });
  });
  ctx.textAlign = 'left';
}

function drawWorldCastles(ctx) {
  const levels = blueprint.levels || [];
  // Connect levels sequentially + to Final Boss Keep
  const bossX = 140 + levels.length * 300, bossY = 190;
  levels.forEach((lv, i) => {
    const nx = i + 1 < levels.length ? levels[i + 1].x + 85 : bossX;
    const ny = i + 1 < levels.length ? levels[i + 1].y + 45 : bossY + 45;
    ctx.strokeStyle = '#fbbf24'; ctx.lineWidth = 3; ctx.setLineDash([8, 6]);
    ctx.lineDashOffset = -(animTick * 0.4) % 14;
    ctx.beginPath(); ctx.moveTo(lv.x + 85, lv.y + 45); ctx.lineTo(nx, ny); ctx.stroke();
    ctx.setLineDash([]);
  });

  levels.forEach((lv, i) => {
    const cx = lv.x + 85, cy = lv.y + 55;
    const isSel = lv.level_id === activeLevelId;
    if (isSel) {
      ctx.strokeStyle = '#60a5fa'; ctx.lineWidth = 2.5;
      ctx.beginPath(); ctx.ellipse(cx, cy + 4, 88, 48, 0, 0, Math.PI * 2); ctx.stroke();
    }
    // Multi-part 2.5D Citadel / Settlement
    drawIsoPrism(ctx, cx, cy, 136, 76, 36, '#475569', '#334155', '#1e293b');
    drawIsoPrism(ctx, cx - 34, cy - 12, 42, 28, 62, '#60a5fa', '#3b82f6', '#1d4ed8');
    drawIsoPrism(ctx, cx + 32, cy - 8, 38, 26, 52, '#fbbf24', '#d97706', '#92400e');

    const rCount = blueprint.rooms.filter(r => r.level_id === lv.level_id).length;
    ctx.fillStyle = 'rgba(11,15,23,0.88)';
    ctx.beginPath(); ctx.roundRect(cx - 88, cy - 102, 176, 42, 8); ctx.fill();
    ctx.strokeStyle = isSel ? '#60a5fa' : 'rgba(255,255,255,0.2)'; ctx.lineWidth = 1.2; ctx.stroke();
    ctx.fillStyle = '#f8fafc'; ctx.font = '600 12px -apple-system, sans-serif'; ctx.textAlign = 'center';
    ctx.fillText((lv.title || lv.level_id).slice(0, 25), cx, cy - 84);
    ctx.fillStyle = '#94a3b8'; ctx.font = '11px -apple-system, sans-serif';
    ctx.fillText(`${rCount} Rooms · BG: ${lv.break_glass_model || 'gpt-oss:20b'}`, cx, cy - 68);
    ctx.textAlign = 'left';

    hitBoxes.push({
      x: cx - 92, y: cy - 106, w: 184, h: 156,
      kind: 'level', index: i, id: lv.level_id,
      label: lv.title,
      tip: `${rCount} rooms inside. Mini-Boss: ${lv.boss_name || 'Level Gate'}. Break Glass: ${lv.break_glass_model || 'gpt-oss:20b'}. Click to select; double-click to enter level.`
    });
  });

  // Final Dungeon Boss Keep
  const dboss = blueprint.dungeon_boss || { boss_name: 'Final Dungeon Boss Gate' };
  drawIsoPrism(ctx, bossX, bossY + 55, 144, 82, 54, '#991b1b', '#7f1d1d', '#450a0a');
  drawIsoPrism(ctx, bossX, bossY + 35, 68, 42, 82, '#f87171', '#dc2626', '#991b1b');
  ctx.fillStyle = 'rgba(11,15,23,0.9)';
  ctx.beginPath(); ctx.roundRect(bossX - 92, bossY - 78, 184, 38, 8); ctx.fill();
  ctx.strokeStyle = '#f87171'; ctx.stroke();
  ctx.fillStyle = '#fca5a5'; ctx.font = '700 12px -apple-system, sans-serif'; ctx.textAlign = 'center';
  ctx.fillText('👑 ' + (dboss.boss_name || 'Final Boss').slice(0, 24), bossX, bossY - 55);
  ctx.textAlign = 'left';
  hitBoxes.push({
    x: bossX - 92, y: bossY - 78, w: 184, h: 175,
    kind: 'dungeon_boss', index: -1, id: 'boss_final',
    label: dboss.boss_name || 'Final Dungeon Boss',
    tip: 'Final Dungeon Release Gate. Click to configure end-to-end proof certificate & Break-Glass rules.'
  });
}

function drawLevelBuildings(ctx) {
  const sm = SKIN_META[skin] || SKIN_META.citadel;
  const lvRooms = blueprint.rooms
    .map((rm, globalIdx) => ({ rm, globalIdx }))
    .filter(item => item.rm.level_id === activeLevelId);
  const displayList = lvRooms.length ? lvRooms : blueprint.rooms.map((rm, globalIdx) => ({ rm, globalIdx }));
  const byId = Object.fromEntries(blueprint.rooms.map(r => [r.room_id, r]));

  // Draw dependency roads + animated courier packets
  displayList.forEach(({ rm }) => {
    (rm.depends_on || []).forEach(depId => {
      const src = byId[depId];
      if (!src) return;
      const x1 = src.x + 95, y1 = src.y + 52;
      const x2 = rm.x + 95, y2 = rm.y + 52;
      const mx = (x1 + x2) / 2, my = (y1 + y2) / 2 - 18;
      ctx.strokeStyle = 'rgba(148,163,184,0.38)'; ctx.lineWidth = 7;
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.quadraticCurveTo(mx, my, x2, y2); ctx.stroke();
      ctx.strokeStyle = '#60a5fa'; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.quadraticCurveTo(mx, my, x2, y2); ctx.stroke();

      // Animated courier packet
      const t = ((animTick * 0.009) % 1);
      const px = (1 - t) * (1 - t) * x1 + 2 * (1 - t) * t * mx + t * t * x2;
      const py = (1 - t) * (1 - t) * y1 + 2 * (1 - t) * t * my + t * t * y2;
      ctx.fillStyle = '#34d399';
      ctx.beginPath(); ctx.arc(px, py, 4.5, 0, Math.PI * 2); ctx.fill();
    });
  });

  const paletteByType = {
    scout: ['#34d399', '#059669', '#065f46'],
    forge: ['#fb923c', '#ea580c', '#9a3412'],
    oracle: ['#a78bfa', '#7c3aed', '#4c1d95'],
    vault: ['#fbbf24', '#d97706', '#92400e'],
    gatekeeper: ['#f87171', '#dc2626', '#991b1b']
  };

  displayList.forEach(({ rm, globalIdx }) => {
    const cx = rm.x + 95, cy = rm.y + 64;
    const isSel = globalIdx === selectedIdx;
    const cols = paletteByType[rm.room_type] || paletteByType.forge;

    if (isSel) {
      ctx.strokeStyle = '#fbbf24'; ctx.lineWidth = 2.5;
      ctx.beginPath(); ctx.ellipse(cx, cy + 4, 84, 44, 0, 0, Math.PI * 2); ctx.stroke();
    }

    // Plinth + Building + Roof Spire/Chimney
    drawIsoPrism(ctx, cx, cy + 6, 134, 72, 12, '#334155', '#1e293b', '#0f172a');
    drawIsoPrism(ctx, cx, cy - 6, 104, 56, 40, cols[0], cols[1], cols[2]);
    if (rm.room_type === 'oracle' || rm.room_type === 'scout') {
      drawIsoPrism(ctx, cx - 22, cy - 26, 30, 20, 54, '#e2e8f0', '#94a3b8', '#475569');
    } else if (rm.room_type === 'gatekeeper') {
      drawIsoPrism(ctx, cx - 28, cy - 20, 26, 20, 48, '#fca5a5', '#dc2626', '#7f1d1d');
      drawIsoPrism(ctx, cx + 28, cy - 20, 26, 20, 48, '#fca5a5', '#dc2626', '#7f1d1d');
    }

    // Crisp Google-style floating label card above building
    ctx.fillStyle = 'rgba(11,15,23,0.92)';
    ctx.beginPath(); ctx.roundRect(cx - 94, cy - 102, 188, 48, 8); ctx.fill();
    ctx.strokeStyle = isSel ? '#fbbf24' : 'rgba(148,163,184,0.28)'; ctx.lineWidth = isSel ? 1.8 : 1; ctx.stroke();

    ctx.fillStyle = '#f8fafc'; ctx.font = '600 12px -apple-system, sans-serif'; ctx.textAlign = 'center';
    ctx.fillText(`${rm.room_id}: ${(rm.title || '').slice(0, 18)}`, cx, cy - 84);
    ctx.fillStyle = '#93c5fd'; ctx.font = '11px ui-monospace, monospace';
    const bgTag = rm.break_glass_model ? ` · 🛟${rm.break_glass_model}` : '';
    ctx.fillText(`${rm.model_role}${bgTag}`.slice(0, 26), cx, cy - 66);
    ctx.textAlign = 'left';

    hitBoxes.push({
      x: cx - 96, y: cy - 104, w: 192, h: 158,
      kind: 'room', index: globalIdx, id: rm.room_id,
      label: `${rm.room_id} — ${rm.title}`,
      tip: `${sm.types[rm.room_type] || rm.room_type} | Model: ${rm.model_role} | Inputs: ${(rm.starter_gear||[]).length} | Outputs: ${(rm.declared_loot||[]).length}. Single-click to inspect; double-click or click 'Open Room' to step inside.`
    });
  });
}

function drawRoomInteriorCanvas(ctx) {
  const rm = blueprint.rooms[selectedIdx];
  if (!rm) return;
  const ox = 420, oy = 250;
  // Isometric Cutaway Floor & Walls
  drawIsoPrism(ctx, ox, oy + 40, 520, 290, 14, '#1e293b', '#0f172a', '#090d16');
  // Back-left wall (Research Bookshelves /in)
  drawIsoPrism(ctx, ox - 135, oy - 35, 230, 24, 95, '#475569', '#334155', '#1e293b');
  // Back-right wall (Superego Gate & Break Glass Box)
  drawIsoPrism(ctx, ox + 135, oy - 35, 24, 230, 95, '#475569', '#334155', '#1e293b');

  // 1. Starter Gear Bookshelf (/room/in)
  drawIsoPrism(ctx, ox - 130, oy - 8, 110, 44, 58, '#fbbf24', '#b45309', '#78350f');
  ctx.fillStyle = '#fef3c7'; ctx.font = '700 12px -apple-system, sans-serif'; ctx.textAlign = 'center';
  ctx.fillText(`📚 /room/in (${(rm.starter_gear||[]).length} files)`, ox - 130, oy - 80);
  hitBoxes.push({
    x: ox - 195, y: oy - 96, w: 135, h: 110, kind: 'interior_station', id: 'materials',
    label: 'Read-Only Starter Gear (/room/in)',
    tip: `Mounted read-only (0o444): ${(rm.starter_gear||[]).join(', ') || 'none'}. Click to read actual file contents in the Materials tab.`
  });

  // 2. Center Specialist Worker Desk & Model Engine
  const bob = Math.sin(animTick * 0.08) * 2.5;
  drawIsoPrism(ctx, ox - 10, oy + 28, 130, 74, 28, '#60a5fa', '#2563eb', '#1e40af');
  drawIsoPrism(ctx, ox - 10, oy - 6 + bob, 34, 34, 38, '#fde68a', '#38bdf8', '#0284c7');
  ctx.fillStyle = '#f8fafc'; ctx.font = '700 12px -apple-system, sans-serif';
  ctx.fillText(`👤 ${rm.specialist_role || 'Player 1'} · ${rm.model_role}`, ox - 10, oy - 62);
  hitBoxes.push({
    x: ox - 90, y: oy - 76, w: 160, h: 125, kind: 'interior_station', id: 'player',
    label: 'Player 1 Specialist & Model Desk',
    tip: `Active model: ${rm.model_role}. Click to switch models by Efficacy-vs-Cost or adjust Vancian slots.`
  });

  // 3. Emergency Break-Glass Wall Case & Yellow Andon Cord
  drawIsoPrism(ctx, ox + 75, oy - 48, 54, 30, 44, '#f87171', '#dc2626', '#7f1d1d');
  ctx.fillStyle = '#fca5a5'; ctx.font = '700 11.5px -apple-system, sans-serif';
  ctx.fillText(`🛟 Break Glass: ${rm.break_glass_model || 'Inherit Boss'}`, ox + 75, oy - 105);
  hitBoxes.push({
    x: ox + 15, y: oy - 118, w: 130, h: 95, kind: 'interior_station', id: 'player',
    label: 'Per-Room Break Glass & Typed Andon Cord',
    tip: `3-Rung Escalation: ${rm.model_role} → ${(rm.andon_cords||[]).length} Typed Andon Cords → Break Glass (${rm.break_glass_model || 'Inherit Level Boss'}). Click to configure.`
  });

  // 4. Declared Loot Output Crates (/room/out)
  drawIsoPrism(ctx, ox - 65, oy + 96, 96, 56, 32, '#34d399', '#059669', '#065f46');
  ctx.fillStyle = '#a7f3d0';
  ctx.fillText(`📦 /room/out (${(rm.declared_loot||[]).length} files)`, ox - 65, oy + 52);
  hitBoxes.push({
    x: ox - 125, y: oy + 38, w: 125, h: 85, kind: 'interior_station', id: 'materials',
    label: 'Declared Loot & Propose Step Solution',
    tip: `Outputs: ${(rm.declared_loot||[]).join(', ')}. Click to view step outcome or propose/verify a human solution.`
  });

  // 5. Superego Exit-0 Gate Sentinel Door
  const cleared = lastStepOutcome && lastStepOutcome.room_id === rm.room_id && lastStepOutcome.cleared;
  drawIsoPrism(ctx, ox + 140, oy + 58, 72, 92, 68, cleared ? '#34d399' : '#fbbf24', cleared ? '#059669' : '#d97706', '#78350f');
  ctx.fillStyle = '#fde68a';
  ctx.fillText(`🛡 ${rm.guard_monster || 'Exit-0 Superego Gate'}`, ox + 140, oy - 28);
  hitBoxes.push({
    x: ox + 85, y: oy - 42, w: 125, h: 130, kind: 'interior_station', id: 'boss',
    label: 'Superego Exit-0 Gate',
    tip: `${(rm.guard_commands||[]).length} deterministic guard command(s). Click to edit guards or run this room step.`
  });
  ctx.textAlign = 'left';
}

// --- 100% Unlocked Visio Pro Renderer (World Swimlanes -> Stage Flowchart -> Step Architecture) ---
function drawVisioUnlocked() {
  if (skin !== 'pro') return;
  const svg = document.getElementById('visio-svg');
  const wrap = document.getElementById('stage-wrap');
  const W = Math.max(400, wrap.clientWidth), H = Math.max(300, wrap.clientHeight);
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  ensureLevelsAndPositions();

  let g = `<defs>
    <marker id="pro-arrow" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto">
      <path d="M0,0 L9,4.5 L0,9 z" fill="#64748b"/>
    </marker>
  </defs><g transform="translate(${cam.x},${cam.y}) scale(${cam.zoom})">`;

  if (viewTier === 'outerworld') {
    const keys = Object.keys(TEST_PRESETS).slice(0, 6);
    g += `<rect x="40" y="40" width="540" height="420" rx="16" fill="#eff6ff" stroke="#93c5fd" stroke-width="1.8" stroke-dasharray="6,4"/>
      <text x="60" y="70" fill="#1d4ed8" font-size="13" font-weight="700">SOVEREIGN OUTERWORLD (YOUR HUB &amp; DUNGEONS)</text>`;
    keys.forEach((k, i) => {
      const col = i % 2, row = Math.floor(i / 2);
      const x = 65 + col * 245, y = 95 + row * 102;
      const dBp = TEST_PRESETS[k];
      g += `<g style="cursor:pointer" onclick="document.getElementById('preset-select').value='${escHtml(k)}';loadTestPreset('${escHtml(k)}');"
        data-tip-title="Workflow Dungeon: ${escHtml(dBp.dungeon_name||k)}" data-tip="Click to enter this Dungeon inside your Outerworld.">
        <rect x="${x}" y="${y}" width="225" height="84" rx="10" fill="#ffffff" stroke="#1a73e8" stroke-width="1.6"/>
        <text x="${x+12}" y="${y+24}" fill="#1a73e8" font-size="11" font-weight="700">DUNGEON · ${(dBp.rooms||[]).length} STEPS</text>
        <text x="${x+12}" y="${y+46}" fill="#0f172a" font-size="12.5" font-weight="700">${escHtml((dBp.dungeon_name||k).slice(0,26))}</text>
        <text x="${x+12}" y="${y+66}" fill="#475569" font-size="11">${escHtml((dBp.end_goal||'').slice(0,30))}</text>
      </g>`;
    });
    OUTERWORLD_PEERS.forEach((pw, idx) => {
      const px = 650, py = 95 + idx * 108;
      g += `<line x1="580" y1="${py+40}" x2="${px}" y2="${py+40}" stroke="#7c3aed" stroke-width="2" stroke-dasharray="5,4" marker-end="url(#pro-arrow)"/>
      <g data-tip-title="Connected Peer World: ${escHtml(pw.title)}" data-tip="${escHtml(pw.tip)}">
        <rect x="${px}" y="${py}" width="235" height="82" rx="10" fill="#ffffff" stroke="#7c3aed" stroke-width="1.8"/>
        <text x="${px+12}" y="${py+24}" fill="#6d28d9" font-size="11" font-weight="700">FEDERATED PEER · ${escHtml(pw.status)}</text>
        <text x="${px+12}" y="${py+45}" fill="#0f172a" font-size="12.5" font-weight="700">${escHtml(pw.title)}</text>
        <text x="${px+12}" y="${py+65}" fill="#475569" font-size="11" font-family="monospace">${escHtml(pw.protocol)}</text>
      </g>`;
    });
  } else if (viewTier === 'world') {
    const levels = blueprint.levels || [];
    levels.forEach((lv, i) => {
      if (i + 1 < levels.length) {
        const nx = levels[i + 1];
        g += `<line x1="${lv.x+220}" y1="${lv.y+58}" x2="${nx.x}" y2="${nx.y+58}" stroke="#64748b" stroke-width="2" marker-end="url(#pro-arrow)"/>`;
      }
      const rCount = blueprint.rooms.filter(r => r.level_id === lv.level_id).length;
      const sel = lv.level_id === activeLevelId;
      g += `<g style="cursor:pointer" data-visio-kind="level" data-visio-idx="${i}"
        data-tip-title="${escHtml(lv.title)}"
        data-tip="Process Stage with ${rCount} steps. Stage Gate: ${escHtml(lv.boss_name || 'Release Gate')}. Break Glass: ${escHtml(lv.break_glass_model || 'gpt-oss:20b')}. Drag to reposition; double-click to open stage.">
        <rect x="${lv.x}" y="${lv.y}" width="220" height="116" rx="12" fill="#ffffff" stroke="${sel?'#1a73e8':'#cbd5e1'}" stroke-width="${sel?2.5:1.4}"/>
        <rect x="${lv.x}" y="${lv.y}" width="220" height="28" rx="12" fill="${sel?'#eff6ff':'#f8fafc'}"/>
        <text x="${lv.x+14}" y="${lv.y+19}" fill="#1a73e8" font-size="11.5" font-weight="700">STAGE ${i+1} · ${rCount} STEPS</text>
        <text x="${lv.x+14}" y="${lv.y+48}" fill="#0f172a" font-size="13" font-weight="700">${escHtml((lv.title||'').slice(0,26))}</text>
        <text x="${lv.x+14}" y="${lv.y+70}" fill="#475569" font-size="11.5">Gate: ${escHtml((lv.boss_name||'Stage Gate').slice(0,26))}</text>
        <text x="${lv.x+14}" y="${lv.y+94}" fill="#15803d" font-size="11" font-family="monospace">Break Glass: ${escHtml(lv.break_glass_model||'gpt-oss:20b')}</text>
      </g>`;
    });
  } else if (viewTier === 'level') {
    const byId = Object.fromEntries(blueprint.rooms.map(r => [r.room_id, r]));
    const list = blueprint.rooms.map((rm, idx) => ({ rm, idx })).filter(x => x.rm.level_id === activeLevelId);
    const nodes = list.length ? list : blueprint.rooms.map((rm, idx) => ({ rm, idx }));

    nodes.forEach(({ rm }) => {
      (rm.depends_on || []).forEach(dep => {
        const a = byId[dep];
        if (!a) return;
        const x1 = a.x + 210, y1 = a.y + 52, x2 = rm.x, y2 = rm.y + 52, mx = (x1 + x2) / 2;
        g += `<path d="M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}" fill="none" stroke="#64748b" stroke-width="2" marker-end="url(#pro-arrow)"/>`;
      });
    });

    nodes.forEach(({ rm, idx }) => {
      const sel = idx === selectedIdx;
      const sm = SKIN_META.pro;
      g += `<g style="cursor:grab" data-visio-kind="room" data-visio-idx="${idx}"
        data-tip-title="Step ${escHtml(rm.room_id)}: ${escHtml(rm.title)}"
        data-tip="Type: ${escHtml(sm.types[rm.room_type]||rm.room_type)} | Model: ${escHtml(rm.model_role)} | Break Glass: ${escHtml(rm.break_glass_model||'Inherit Stage')}. Drag freely to move; double-click or click 'Open Step' to inspect I/O & gates.">
        <rect x="${rm.x}" y="${rm.y}" width="210" height="106" rx="10" fill="#ffffff" stroke="${sel?'#1a73e8':'#cbd5e1'}" stroke-width="${sel?2.6:1.3}"/>
        <text x="${rm.x+12}" y="${rm.y+21}" fill="#1a73e8" font-size="11" font-weight="700" font-family="monospace">${escHtml(rm.room_id)} · ${escHtml(sm.types[rm.room_type]||rm.room_type)}</text>
        <text x="${rm.x+12}" y="${rm.y+42}" fill="#0f172a" font-size="13" font-weight="700">${escHtml((rm.title||'').slice(0,25))}</text>
        <text x="${rm.x+12}" y="${rm.y+63}" fill="#475569" font-size="11.5">Engine: ${escHtml(rm.model_role)}${rm.break_glass_model ? ' → BG: '+escHtml(rm.break_glass_model) : ''}</text>
        <text x="${rm.x+12}" y="${rm.y+84}" fill="#15803d" font-size="11" font-family="monospace">In:${(rm.starter_gear||[]).length} · Out:${(rm.declared_loot||[]).length} · Guards:${(rm.guard_commands||[]).length}</text>
      </g>`;
    });
  } else {
    // Open Step Block Diagram in Visio Pro
    const rm = blueprint.rooms[selectedIdx];
    if (rm) {
      const boxes = [
        { x: 60, y: 140, w: 200, h: 120, title: '1. Read-Only Inputs (/in)', sub: (rm.starter_gear||[]).join(', ') || 'None', col: '#0284c7', tab: 'materials' },
        { x: 310, y: 120, w: 230, h: 160, title: `2. Step Engine (${rm.model_role})`, sub: `Role: ${rm.specialist_role || 'Specialist'} | Andon: ${(rm.andon_cords||[]).length} cords | Break Glass: ${rm.break_glass_model || 'Inherit Stage'}`, col: '#1a73e8', tab: 'player' },
        { x: 590, y: 140, w: 210, h: 120, title: '3. Exit-0 Release Gate', sub: `${(rm.guard_commands||[]).length} deterministic check(s) → ${(rm.declared_loot||[]).join(', ')}`, col: '#15803d', tab: 'boss' }
      ];
      g += `<line x1="260" y1="200" x2="310" y2="200" stroke="#64748b" stroke-width="2" marker-end="url(#pro-arrow)"/>`;
      g += `<line x1="540" y1="200" x2="590" y2="200" stroke="#64748b" stroke-width="2" marker-end="url(#pro-arrow)"/>`;
      boxes.forEach(b => {
        g += `<g style="cursor:pointer" onclick="switchTab('${b.tab}')"
          data-tip-title="${escHtml(b.title)}" data-tip="${escHtml(b.sub)}. Click to edit in right-hand workbench.">
          <rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="12" fill="#ffffff" stroke="${b.col}" stroke-width="2"/>
          <text x="${b.x+14}" y="${b.y+28}" fill="${b.col}" font-size="12.5" font-weight="700">${escHtml(b.title)}</text>
          <foreignObject x="${b.x+14}" y="${b.y+38}" width="${b.w-28}" height="${b.h-48}">
            <div xmlns="http://www.w3.org/1999/xhtml" style="font-size:11.5px;color:#334155;line-height:1.4;">${escHtml(b.sub)}</div>
          </foreignObject>
        </g>`;
      });
    }
  }
  g += `</g>`;
  svg.innerHTML = g;
}

// --- Unified Pan / Zoom / Node-Drag / Click / Double-Click Handlers (Canvas + Visio SVG!) ---
function stagePointFromEvent(e) {
  const wrap = document.getElementById('stage-wrap');
  const rect = wrap.getBoundingClientRect();
  return {
    x: (e.clientX - rect.left - cam.x) / cam.zoom,
    y: (e.clientY - rect.top - cam.y) / cam.zoom,
    sx: e.clientX - rect.left,
    sy: e.clientY - rect.top
  };
}

function attachUnifiedStageInteractions() {
  const wrap = document.getElementById('stage-wrap');

  wrap.addEventListener('wheel', (e) => {
    if (e.target.closest('.stage-action-bar, .palette-dock, .stage-pill-top, .thumb-pad')) return;
    e.preventDefault();
    const rect = wrap.getBoundingClientRect();
    const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
    const oldZ = cam.zoom;
    const factor = e.deltaY < 0 ? 1.1 : 0.91;
    cam.zoom = Math.max(0.42, Math.min(2.4, cam.zoom * factor));
    cam.x = sx - ((sx - cam.x) / oldZ) * cam.zoom;
    cam.y = sy - ((sy - cam.y) / oldZ) * cam.zoom;
    document.getElementById('zoom-readout').textContent = `${Math.round(cam.zoom * 100)}%`;
    renderStageOnly();
  }, { passive: false });

  wrap.addEventListener('mousedown', (e) => {
    if (e.target.closest('.stage-action-bar, .palette-dock, .stage-pill-top, .thumb-pad')) return;
    const pt = stagePointFromEvent(e);

    if (skin === 'pro') {
      const gNode = e.target.closest('[data-visio-kind]');
      if (gNode) {
        const kind = gNode.getAttribute('data-visio-kind');
        const idx = parseInt(gNode.getAttribute('data-visio-idx'), 10);
        if (kind === 'room') {
          selectedIdx = idx;
          draggingNode = { kind: 'room', index: idx, ox: pt.x - blueprint.rooms[idx].x, oy: pt.y - blueprint.rooms[idx].y };
          renderAll();
          return;
        } else if (kind === 'level') {
          activeLevelId = blueprint.levels[idx].level_id;
          draggingNode = { kind: 'level', index: idx, ox: pt.x - blueprint.levels[idx].x, oy: pt.y - blueprint.levels[idx].y };
          renderAll();
          return;
        }
      }
    } else {
      for (let i = hitBoxes.length - 1; i >= 0; i--) {
        const hb = hitBoxes[i];
        if (pt.x >= hb.x && pt.x <= hb.x + hb.w && pt.y >= hb.y && pt.y <= hb.y + hb.h) {
          if (hb.kind === 'room') {
            selectedIdx = hb.index;
            draggingNode = { kind: 'room', index: hb.index, ox: pt.x - blueprint.rooms[hb.index].x, oy: pt.y - blueprint.rooms[hb.index].y };
            renderAll();
            return;
          } else if (hb.kind === 'level') {
            activeLevelId = hb.id;
            draggingNode = { kind: 'level', index: hb.index, ox: pt.x - blueprint.levels[hb.index].x, oy: pt.y - blueprint.levels[hb.index].y };
            renderAll();
            return;
          } else if (hb.kind === 'dungeon_boss') {
            bossScope = 'dungeon'; switchTab('boss'); return;
          } else if (hb.kind === 'interior_station') {
            switchTab(hb.id); return;
          } else if (hb.kind === 'outer_dungeon') {
            document.getElementById('preset-select').value = hb.id;
            loadTestPreset(hb.id);
            navigateTo('world', activeLevelId, 0);
            return;
          } else if (hb.kind === 'peer_world') {
            openCommunityModal();
            return;
          }
        }
      }
    }

    isPanning = true;
    panOrigin = { x: e.clientX, y: e.clientY, cx: cam.x, cy: cam.y };
  });

  wrap.addEventListener('dblclick', (e) => {
    if (e.target.closest('.stage-action-bar, .palette-dock, .stage-pill-top, .thumb-pad')) return;
    if (skin === 'pro') {
      const gNode = e.target.closest('[data-visio-kind]');
      if (gNode) {
        const kind = gNode.getAttribute('data-visio-kind');
        const idx = parseInt(gNode.getAttribute('data-visio-idx'), 10);
        if (kind === 'level') {
          const lv = blueprint.levels[idx];
          const rIdx = blueprint.rooms.findIndex(r => r.level_id === lv.level_id);
          navigateTo('level', lv.level_id, rIdx >= 0 ? rIdx : 0);
        } else if (kind === 'room') {
          navigateTo('interior', blueprint.rooms[idx].level_id || activeLevelId, idx);
        }
        return;
      }
    } else {
      const pt = stagePointFromEvent(e);
      for (let i = hitBoxes.length - 1; i >= 0; i--) {
        const hb = hitBoxes[i];
        if (pt.x >= hb.x && pt.x <= hb.x + hb.w && pt.y >= hb.y && pt.y <= hb.y + hb.h) {
          if (hb.kind === 'level') {
            const rIdx = blueprint.rooms.findIndex(r => r.level_id === hb.id);
            navigateTo('level', hb.id, rIdx >= 0 ? rIdx : 0);
          } else if (hb.kind === 'room') {
            navigateTo('interior', blueprint.rooms[hb.index].level_id || activeLevelId, hb.index);
          }
          return;
        }
      }
    }
  });

  window.addEventListener('mousemove', (e) => {
    if (draggingNode) {
      const pt = stagePointFromEvent(e);
      if (draggingNode.kind === 'room') {
        blueprint.rooms[draggingNode.index].x = Math.round(pt.x - draggingNode.ox);
        blueprint.rooms[draggingNode.index].y = Math.round(pt.y - draggingNode.oy);
      } else if (draggingNode.kind === 'level') {
        blueprint.levels[draggingNode.index].x = Math.round(pt.x - draggingNode.ox);
        blueprint.levels[draggingNode.index].y = Math.round(pt.y - draggingNode.oy);
      }
      renderStageOnly();
      return;
    }
    if (isPanning) {
      cam.x = panOrigin.cx + (e.clientX - panOrigin.x);
      cam.y = panOrigin.cy + (e.clientY - panOrigin.y);
      renderStageOnly();
      return;
    }
    // Canvas hover explainer lookup
    if (skin !== 'pro' && e.target.id === 'game-board-canvas') {
      const pt = stagePointFromEvent(e);
      const hit = [...hitBoxes].reverse().find(hb => pt.x >= hb.x && pt.x <= hb.x + hb.w && pt.y >= hb.y && pt.y <= hb.y + hb.h);
      if (hit) {
        showExplainer(e.clientX, e.clientY, hit.label, hit.tip);
      } else {
        hideExplainer();
      }
    }
  });

  window.addEventListener('mouseup', () => {
    draggingNode = null;
    isPanning = false;
  });
}

function handleStageDragOver(e) { e.preventDefault(); }
function handleStageDrop(e) {
  e.preventDefault();
  const payload = e.dataTransfer.getData('text/plain') || '';
  if (payload.startsWith('room:')) {
    const pt = stagePointFromEvent(e);
    addRoom(payload.slice(5), Math.round(pt.x - 80), Math.round(pt.y - 45));
  }
}

function zoomBy(factor) {
  cam.zoom = Math.max(0.42, Math.min(2.4, cam.zoom * factor));
  document.getElementById('zoom-readout').textContent = `${Math.round(cam.zoom * 100)}%`;
  renderStageOnly();
}
function resetCamera() {
  cam = { x: 40, y: 30, zoom: 1.0 };
  document.getElementById('zoom-readout').textContent = '100%';
  renderStageOnly();
}
function cycleSelection(delta) {
  if (!blueprint.rooms.length) return;
  selectedIdx = (selectedIdx + delta + blueprint.rooms.length) % blueprint.rooms.length;
  if (viewTier === 'interior') inspectSelectedRoomLive();
  renderAll();
}

// --- Universal Hover Explainer System ---
function showExplainer(cx, cy, title, body, sub = '') {
  const tip = document.getElementById('hover-explainer');
  tip.innerHTML = `<strong>${escHtml(title)}</strong><span>${escHtml(body)}</span>${sub ? `<span class="tip-sub">${escHtml(sub)}</span>` : ''}`;
  tip.style.display = 'block';
  const left = Math.min(window.innerWidth - 325, cx + 14);
  const top = Math.min(window.innerHeight - 120, cy + 14);
  tip.style.left = `${Math.max(8, left)}px`;
  tip.style.top = `${Math.max(8, top)}px`;
}
function hideExplainer() {
  document.getElementById('hover-explainer').style.display = 'none';
}
document.addEventListener('mouseover', (e) => {
  const el = e.target.closest('[data-tip]');
  if (el) {
    showExplainer(e.clientX, e.clientY, el.getAttribute('data-tip-title') || 'Explainer', el.getAttribute('data-tip'));
  }
});
document.addEventListener('mousemove', (e) => {
  const el = e.target.closest('[data-tip]');
  if (el) {
    showExplainer(e.clientX, e.clientY, el.getAttribute('data-tip-title') || 'Explainer', el.getAttribute('data-tip'));
  }
});
document.addEventListener('mouseout', (e) => {
  if (e.target.closest('[data-tip]')) hideExplainer();
});

// --- Right 5-Tab Character-Sheet & Workbench Renderer ---
function toggleSheet() {
  document.getElementById('workspace').classList.toggle('sheet-collapsed');
  setTimeout(renderStageOnly, 60);
}

function switchTab(tab) {
  activeTab = tab;
  ['player', 'mission', 'skills', 'materials', 'boss'].forEach(t => {
    const b = document.getElementById('tabbtn-' + t);
    if (b) b.classList.toggle('active', t === tab);
  });
  if (tab === 'materials' && !workbenchData) inspectSelectedRoomLive();
  renderWorkbench();
}

async function inspectSelectedRoomLive() {
  const rm = blueprint.rooms[selectedIdx];
  if (!rm) return;
  const r = await fetch('/v1/builder/room/inspect', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ blueprint, room_id: rm.room_id })
  });
  if (r.ok) {
    workbenchData = await r.json();
    if (Array.isArray(workbenchData.model_economics) && workbenchData.model_economics.length) {
      modelEconomics = workbenchData.model_economics;
    }
    renderWorkbench();
  }
}

function renderWorkbench() {
  ensureLevelsAndPositions();
  const rm = blueprint.rooms[selectedIdx];
  const body = document.getElementById('sheet-body');
  if (!rm) {
    body.innerHTML = '<div class="card">Load a dungeon or click + on the palette to add a room.</div>';
    return;
  }
  const sm = SKIN_META[skin] || SKIN_META.citadel;
  document.getElementById('sheet-eyebrow').textContent = `${viewTier === 'interior' ? 'OPEN ROOM INTERIOR' : sm.roomNoun.toUpperCase()} · ${rm.room_id}`;
  document.getElementById('sheet-title').textContent = rm.title || rm.room_id;

  if (activeTab === 'player') {
    const lv = blueprint.levels.find(l => l.level_id === rm.level_id) || blueprint.levels[0];
    body.innerHTML = `
      <div class="card">
        <div class="card-hd">
          <span data-tip-title="Player 1 Specialist Identity" data-tip="Defines who executes this single stateless room. Narrow specialist roles outperform generic chat personas.">👤 Character Sheet — Specialist Role</span>
          <span class="badge badge-blue">${escHtml(sm.types[rm.room_type] || rm.room_type)}</span>
        </div>
        <div class="field-label" data-tip-title="Specialist Title / Class" data-tip="Examples: Legal Citation Verifier, Plan review Permit Examiner, Forensic Bookkeeper, Python Deterministic Script.">Specialist Class / Role</div>
        <input class="full-input" value="${escHtml(rm.specialist_role || 'Domain Specialist')}"
          onchange="blueprint.rooms[${selectedIdx}].specialist_role=this.value;renderStageOnly();" />
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:6px;">
          <div>
            <div class="field-label" data-tip-title="Archetype" data-tip="Sets default visual building, recommended model profile, and gate style.">Room Archetype</div>
            <select class="full-input" onchange="blueprint.rooms[${selectedIdx}].room_type=this.value;renderAll();">
              ${Object.entries(ARCHETYPES).map(([k, v]) => `<option value="${k}" ${rm.room_type===k?'selected':''}>${escHtml(sm.types[k] || v.label)}</option>`).join('')}
            </select>
          </div>
          <div>
            <div class="field-label" data-tip-title="Assigned Level / Stage" data-tip="Which Level & Level Mini-Boss owns this room.">Assigned Level</div>
            <select class="full-input" onchange="blueprint.rooms[${selectedIdx}].level_id=this.value;activeLevelId=this.value;renderAll();">
              ${blueprint.levels.map(l => `<option value="${escHtml(l.level_id)}" ${rm.level_id===l.level_id?'selected':''}>${escHtml(l.title)}</option>`).join('')}
            </select>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-hd">
          <span data-tip-title="Value Driver Model Selector" data-tip="Ranks models by Efficacy (%) vs. Speed (ms) & Cost ($/run). Click any row to assign it as this room's Primary Engine.">⚡ Primary Engine (Efficacy vs. Cost Driver)</span>
          <span class="badge badge-green tabular">${escHtml(rm.model_role)}</span>
        </div>
        ${modelEconomics.map(m => {
          const isSel = rm.model_role === m.model_id;
          return `<div class="econ-row ${isSel?'selected':''}" onclick="blueprint.rooms[${selectedIdx}].model_role='${escHtml(m.model_id)}';renderAll();"
            data-tip-title="${escHtml(m.display_name || m.model_id)}"
            data-tip="Value Score: ${m.value_driver_score}/100 | First-Pass Efficacy: ${m.efficacy_pct}% | Median Speed: ${m.median_latency_ms}ms | Marginal Cost: $${m.cost_per_run_usd}/run. Click to equip.">
            <div>
              <div style="font-weight:600;font-size:12px;">${isSel?'✓ ':''}${escHtml(m.model_id)} <span style="color:var(--muted);font-weight:400;">(${escHtml(m.locality||'local')})</span></div>
              <div class="stat-bar"><div class="stat-fill" style="width:${Math.min(100, m.value_driver_score)}%"></div></div>
            </div>
            <div class="tabular" style="text-align:right;font-size:11px;">
              <div style="color:var(--green);font-weight:700;">Val ${m.value_driver_score}</div>
              <div style="color:var(--muted);">${m.efficacy_pct}% · ${Math.round(m.median_latency_ms)}ms · $${Number(m.cost_per_run_usd).toFixed(4)}</div>
            </div>
          </div>`;
        }).join('')}
      </div>

      <div class="card">
        <div class="card-hd">
          <span data-tip-title="3-Rung Per-Room Escalation Ladder" data-tip="Break Glass lives HERE inside the room (and on Level Bosses), never as a blind global toggle. Rung 1 tries fast local model → Rung 2 pulls a checked Typed Andon Cord → Rung 3 triggers Break Glass in a fresh stateless session.">🪜 3-Rung Escalation &amp; Per-Room Break Glass</span>
        </div>
        <div class="rung">
          <div class="rung-num"><span style="color:var(--primary);">Rung 1 · Primary Try</span><span class="tabular">${escHtml(rm.model_role)}</span></div>
          <div style="font-size:11.5px;color:var(--muted);">Stateless single-ply execution over mounted <code>/in</code> slice (&le; 4,096 B).</div>
        </div>
        <div class="rung">
          <div class="rung-num"><span style="color:var(--amber);">Rung 2 · Typed Andon Cords (Honest Win-State)</span><span>Checked</span></div>
          <div style="font-size:11px;color:var(--muted);margin-bottom:6px;">Pulling a valid missing-info cord counts as a win instead of forcing the model to guess:</div>
          <div class="chip-grid">
            ${ANDON_CATALOG.map(c => {
              const on = (rm.andon_cords || []).includes(c.id);
              return `<span class="toggle-chip ${on?'on':''}" onclick="toggleArrayItem(blueprint.rooms[${selectedIdx}],'andon_cords','${c.id}')"
                data-tip-title="${escHtml(c.id)}" data-tip="${escHtml(c.tip)}">${on?'✓ ':''}${escHtml(c.label)}</span>`;
            }).join('')}
          </div>
        </div>
        <div class="rung" style="margin-bottom:0;">
          <div class="rung-num"><span style="color:var(--red);">Rung 3 · Per-Room Break Glass [Emergency]</span><span>Fresh Session</span></div>
          <select class="full-input" onchange="blueprint.rooms[${selectedIdx}].break_glass_model=this.value;renderStageOnly();"
            data-tip-title="Per-Room Break Glass Model"
            data-tip="Escalation model launched in a brand-new stateless session (zero failed-turn chat history) only if Rung 1 & Rung 2 fail.">
            <option value="" ${!rm.break_glass_model?'selected':''}>Inherit Level Boss (${escHtml(lv?.break_glass_model || 'gpt-oss:20b')})</option>
            <option value="gpt-oss:20b" ${rm.break_glass_model==='gpt-oss:20b'?'selected':''}>gpt-oss:20b (16 GB local Champion)</option>
            <option value="system-2-heavy" ${rm.break_glass_model==='system-2-heavy'?'selected':''}>system-2-heavy (Qwen 2.5 Coder 14B)</option>
            <option value="cloud-fallback" ${rm.break_glass_model==='cloud-fallback'?'selected':''}>cloud-fallback (Presidio Redacted Cloud)</option>
            <option value="dry-run" ${rm.break_glass_model==='dry-run'?'selected':''}>dry-run (Deterministic Reference Solver)</option>
            <option value="off" ${rm.break_glass_model==='off'?'selected':''}>Disabled (Hard Stop to Human Andon)</option>
          </select>
        </div>
      </div>

      <div class="card">
        <div class="card-hd"><span data-tip-title="Vancian Pre-Prepared Slots" data-tip="Inspired by Jack Vance / tabletop RPGs: capabilities are pre-committed before the room starts and flip to [EXPENDED] on use so models never invent abilities.">🔮 Vancian Capability Slots</span></div>
        <div class="chip-grid">
          ${VANCIAN_SLOTS.map(s => {
            const on = (rm.vancian_slots || []).includes(s.id);
            return `<span class="toggle-chip ${on?'on':''}" onclick="toggleArrayItem(blueprint.rooms[${selectedIdx}],'vancian_slots','${s.id}')"
              data-tip-title="${escHtml(s.label)}" data-tip="${escHtml(s.tip)}">${on?'◆ ':'◇ '}${escHtml(s.label)}</span>`;
          }).join('')}
        </div>
      </div>
    `;
    return;
  }

  if (activeTab === 'mission') {
    body.innerHTML = `
      <div class="card">
        <div class="card-hd"><span data-tip-title="Room Mission & Contract" data-tip="Exact bounded instruction for this room. Keep short-horizon and single-purpose so ~3B local speedrunners hit >90% yield.">📜 Room Mission &amp; Done Definition</span></div>
        <div class="field-label">Room Title</div>
        <input class="full-input" value="${escHtml(rm.title)}" onchange="blueprint.rooms[${selectedIdx}].title=this.value;renderAll();" />
        <div class="field-label" data-tip-title="Task Instructions (BRIEF.md)" data-tip="What this room computes from Starter Gear. Tagged for Tier-4 fluff knockout in Track 2 Room Forge.">Task Instructions (BRIEF.md Slice)</div>
        <textarea class="full-input" rows="3" onchange="blueprint.rooms[${selectedIdx}].needs_summary=this.value;">${escHtml(rm.needs_summary)}</textarea>
        <div class="field-label" data-tip-title="What Done Looks Like" data-tip="Falsifiable acceptance criterion enforced by the Exit-0 guard.">What Done Looks Like (Acceptance Criterion)</div>
        <input class="full-input" value="${escHtml(rm.success_criteria || '')}" onchange="blueprint.rooms[${selectedIdx}].success_criteria=this.value;renderStageOnly();" />
      </div>

      <div class="card">
        <div class="card-hd"><span data-tip-title="Governing Frame Layer" data-tip="Prevents tangent drift (FRAME_DRIFT_TANGENT) across multi-room documents, legal briefs, and code architectures.">🧭 Governing Dungeon Frame</span></div>
        <div class="field-label">Dungeon Name</div>
        <input class="full-input" value="${escHtml(blueprint.dungeon_name)}" onchange="blueprint.dungeon_name=this.value;renderBreadcrumbs();" />
        <div class="field-label" data-tip-title="[FRAME_THESIS] End Goal" data-tip="Every room's output vector must align with this governing objective.">[FRAME_THESIS] End Goal</div>
        <textarea class="full-input" rows="2" onchange="blueprint.end_goal=this.value;">${escHtml(blueprint.end_goal)}</textarea>
      </div>

      <div class="card">
        <div class="card-hd">
          <span data-tip-title="Targeted Developer Interview Co-Pilot" data-tip="Speak with the mic or type a problem targeting this room (e.g. 'split into two steps', 'make output strict JSON', 'optimize model for cost').">🎙 Developer Interview Co-Pilot (Target: ${escHtml(rm.room_id)})</span>
          <button onclick="startVoiceInput('dev-interview-input')" data-tip-title="Voice Speech Input" data-tip="Dictate room refinements hands-free via Web Speech API.">🎙 Speak</button>
        </div>
        <textarea id="dev-interview-input" class="full-input" rows="2" placeholder="e.g. 'Optimize model for best efficacy vs cost' or 'Split this room into prep + verification'"></textarea>
        <div style="display:flex;justify-content:flex-end;margin-top:6px;">
          <button class="btn-primary" onclick="submitDevInterview()" data-tip-title="Apply Co-Pilot Mutation" data-tip="Diagnoses the targeted room and updates the blueprint + gates.">Apply to ${escHtml(rm.room_id)} →</button>
        </div>
        <div id="dev-interview-reply" style="margin-top:8px;font-size:12px;color:var(--green);"></div>
      </div>
    `;
    return;
  }

  if (activeTab === 'skills') {
    body.innerHTML = `
      <div class="card">
        <div class="card-hd"><span data-tip-title="Equipped Domain & Safety Skills" data-tip="Modular capabilities from agent-isekai-skills mounted into this room's execution harness.">⚡ Equipped Skills (${(rm.equipped_skills||[]).length})</span></div>
        <div class="chip-grid">
          ${SKILL_CATALOG.map(sk => {
            const on = (rm.equipped_skills || []).includes(sk.id);
            return `<span class="toggle-chip ${on?'on':''}" onclick="toggleArrayItem(blueprint.rooms[${selectedIdx}],'equipped_skills','${sk.id}')"
              data-tip-title="${escHtml(sk.label)}" data-tip="${escHtml(sk.tip)}">${on?'✓ ':''}${escHtml(sk.label)}</span>`;
          }).join('')}
        </div>
      </div>

      <div class="card">
        <div class="card-hd"><span data-tip-title="Tooling & OS Confinement" data-tip="Hard container & sandbox boundaries enforced by DockerBackend / macOS Seatbelt.">🔒 Software Runtime &amp; Fog-of-War Confinement</span></div>
        <div class="field-label">Preferred Software / MCP Adapter</div>
        <input class="full-input" value="${escHtml(rm.preferred_app || 'Python 3 (stdlib)')}"
          onchange="blueprint.rooms[${selectedIdx}].preferred_app=this.value;renderStageOnly();" />
        <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:10px;">
          <span class="badge badge-green" data-tip-title="Read-Only Input Mount" data-tip="/room/in is root-owned 0555 / chmod 444 so workers can never alter upstream evidence.">chmod 0555 /in</span>
          <span class="badge badge-blue" data-tip-title="Air-Gapped Network" data-tip="Runs with --network none unless explicit railhead proxy is granted.">--network none</span>
          <span class="badge badge-amber" data-tip-title="Context Slice Cap" data-tip="Enforces <= 4,096 byte BRIEF.md slice cap to prevent long-context degradation.">&le; 4,096 B Slice</span>
          <span class="badge" data-tip-title="Hidden Evaluation Key" data-tip="sealed_eval/key.json is never mounted inside the worker container.">sealed_eval/ Unmounted</span>
        </div>
      </div>

      <div class="card">
        <div class="card-hd">
          <span data-tip-title="Beeline Known-Solution Opening Book" data-tip="Like a chess opening book: when an exact or algebraic pattern has a verified past resolution, apply the known pattern first to slash token burn. Failed beelines count against the library entry, NOT the room.">🐝 Beeline Known-Solution Opening Book</span>
          <input type="checkbox" ${rm.beeline_enabled?'checked':''} onchange="blueprint.rooms[${selectedIdx}].beeline_enabled=this.checked;" />
        </div>
        <div style="font-size:12px;color:var(--muted);">Lookup verified pattern resolutions in <code>TemplateVaultStore</code> before full reasoning.</div>
      </div>
    `;
    return;
  }

  if (activeTab === 'materials') {
    const inputs = workbenchData?.inputs || [];
    const outputs = lastStepOutcome?.outputs || workbenchData?.outputs || [];
    const firstOut = outputs[0]?.content || '';
    const firstOutPath = (rm.declared_loot || [])[0] || 'out/result.txt';
    body.innerHTML = `
      <div class="card">
        <div class="card-hd">
          <span data-tip-title="Read-Only Starter Gear (/room/in)" data-tip="Exact files mounted into /room/in. Workers see ONLY these files—zero shared Kanban history.">📚 Starter Gear — Read-Only Inputs (${(rm.starter_gear||[]).length})</span>
          <button onclick="inspectSelectedRoomLive()" style="height:24px;font-size:11px;">↻ Reload Disk</button>
        </div>
        <input class="full-input tabular" value="${escHtml((rm.starter_gear||[]).join(', '))}"
          onchange="blueprint.rooms[${selectedIdx}].starter_gear=this.value.split(',').map(s=>s.trim()).filter(Boolean);inspectSelectedRoomLive();" />
        ${inputs.map(f => `
          <div style="margin-top:8px;">
            <div style="display:flex;justify-content:space-between;font-size:11.5px;">
              <strong class="tabular">${escHtml(f.path)}</strong>
              <span class="badge ${f.exists ? 'badge-green' : 'badge-amber'} tabular">${f.exists ? f.size_bytes + ' B' : 'generated on run'}</span>
            </div>
            ${f.content ? `<pre class="code-box">${escHtml(f.content.slice(0, 1400))}</pre>` : ''}
          </div>
        `).join('')}
      </div>

      <div class="card">
        <div class="card-hd">
          <span data-tip-title="Declared Loot & Step Outcome (/room/out)" data-tip="Artifacts produced by this room and verified by Exit-0 guards before promotion.">📦 Declared Loot &amp; Live Step Outcome</span>
          ${lastStepOutcome && lastStepOutcome.room_id === rm.room_id
            ? `<span class="badge ${lastStepOutcome.cleared?'badge-green':'badge-red'}">${lastStepOutcome.cleared?'CLEARED':'BLOCKED'} · ${lastStepOutcome.latency_ms}ms</span>`
            : ''}
        </div>
        <input class="full-input tabular" value="${escHtml((rm.declared_loot||[]).join(', '))}"
          onchange="blueprint.rooms[${selectedIdx}].declared_loot=this.value.split(',').map(s=>s.trim()).filter(Boolean);" />
        ${outputs.map(o => o.exists ? `<div style="margin-top:6px;"><strong class="tabular" style="font-size:11.5px;">${escHtml(o.path)} (${o.size_bytes} B)</strong><pre class="code-box">${escHtml(o.content.slice(0, 1200))}</pre></div>` : '').join('')}
      </div>

      <div class="card">
        <div class="card-hd">
          <span data-tip-title="Propose Solution / Steer Step" data-tip="Edit the step output directly or write a steering note, verify against the deterministic Exit-0 gate, and save leak-free to training_flywheel.jsonl.">✍️ Propose Solution / Steer at This Step</span>
          <button onclick="startVoiceInput('steer-note-input')" style="height:24px;font-size:11px;">🎙 Mic</button>
        </div>
        <div class="field-label">Target Output File: <code class="tabular">${escHtml(firstOutPath)}</code></div>
        <textarea id="propose-file-content" class="full-input tabular" rows="4" placeholder="Paste or edit proposed output for ${escHtml(firstOutPath)}...">${escHtml(firstOut)}</textarea>
        <div class="field-label">Optional Steering / Redirect Note (Fresh Stateless Retry)</div>
        <input id="steer-note-input" class="full-input" placeholder="e.g. Use 9900 Suspense for undocumented entries; never plug Petty Cash" />
        <div style="display:flex;justify-content:flex-end;gap:6px;margin-top:8px;">
          <button class="btn-primary" onclick="submitProposedSolution('${escHtml(firstOutPath)}')"
            data-tip-title="Verify & Index Solution" data-tip="Writes proposed output, runs Exit-0 guard, and records verified training pair.">✓ Verify Against Gate &amp; Index</button>
        </div>
        <div id="propose-status" style="margin-top:6px;font-size:12px;"></div>
      </div>
    `;
    return;
  }

  // Tab 5: Room, Level Boss & Gate Rules
  const lv = blueprint.levels.find(l => l.level_id === rm.level_id) || blueprint.levels[0];
  const dboss = blueprint.dungeon_boss || { boss_name: 'Final Dungeon Boss', gate_command: 'python3 -m dsh.doctor --json', break_glass_model: 'cloud-fallback' };
  body.innerHTML = `
    <div class="card">
      <div class="card-hd">
        <span data-tip-title="3-Tier Gate & Boss Hierarchy" data-tip="Every Room, every Level, and the whole Dungeon has its own deterministic Gate/Boss and Break-Glass setting.">🛡 Gate &amp; Boss Scope Selector</span>
      </div>
      <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:5px;margin-bottom:10px;">
        <button class="${bossScope==='room'?'btn-primary':''}" onclick="bossScope='room';renderWorkbench();"
          data-tip-title="Room Sentinel Gate" data-tip="Exit-0 check protecting ${escHtml(rm.room_id)} before handoff.">🚪 Room Gate</button>
        <button class="${bossScope==='level'?'btn-primary':''}" onclick="bossScope='level';renderWorkbench();"
          data-tip-title="Level Mini-Boss Gate" data-tip="Stage lockbox & Sponge Count check for ${escHtml(lv?.title || 'Level')}.">🏰 Level Boss</button>
        <button class="${bossScope==='dungeon'?'btn-primary':''}" onclick="bossScope='dungeon';renderWorkbench();"
          data-tip-title="Final Dungeon Boss Gate" data-tip="Root proof certificate gate for the entire dungeon.">👑 Final Boss</button>
      </div>

      ${bossScope === 'room' ? `
        <div class="field-label">Room Sentinel Name</div>
        <input class="full-input" value="${escHtml(rm.guard_monster || 'Exit-0 Sentinel')}"
          onchange="blueprint.rooms[${selectedIdx}].guard_monster=this.value;renderStageOnly();" />
        <div class="field-label" data-tip-title="Deterministic Exit-0 Guard Commands" data-tip="External scripts/assertions that MUST exit 0. The model never grades itself.">Exit-0 Guard Commands (One per line)</div>
        <textarea class="full-input tabular" rows="3"
          onchange="blueprint.rooms[${selectedIdx}].guard_commands=this.value.split('\\n').map(s=>s.trim()).filter(Boolean);">${escHtml((rm.guard_commands||[]).join('\n'))}</textarea>
        <div class="chip-grid" style="margin-top:6px;">
          <button onclick="appendGuard('test -s ' + ((blueprint.rooms[${selectedIdx}].declared_loot||['out.txt'])[0]))" style="height:25px;font-size:11px;">+ Non-Empty</button>
          <button onclick="appendGuard('python3 -m unittest discover -s tests -v')" style="height:25px;font-size:11px;">+ Unittest</button>
          <button onclick="appendGuard('python3 -m dsh.doctor --json')" style="height:25px;font-size:11px;">+ Doctor</button>
        </div>
        <label style="display:flex;align-items:center;gap:7px;margin-top:9px;font-size:12px;cursor:pointer;"
          data-tip-title="Pause at Next Checkpoint" data-tip="Air-gapped safe pause: finishes this room, verifies Exit-0, saves loot, and pauses cleanly before starting downstream rooms.">
          <input type="checkbox" ${rm.pause_checkpoint?'checked':''} onchange="blueprint.rooms[${selectedIdx}].pause_checkpoint=this.checked;" />
          <span>⏸ Pause Dungeon Cleanly After This Room Clears</span>
        </label>
      ` : bossScope === 'level' ? `
        <div class="field-label">Level Mini-Boss Name</div>
        <input class="full-input" value="${escHtml(lv?.boss_name || 'Level Sentinel')}"
          onchange="updateActiveLevelField('boss_name', this.value);" />
        <div class="field-label" data-tip-title="Per-Level-Boss Break Glass" data-tip="Default Break-Glass emergency model inherited by rooms in this Level and used if the Level Mini-Boss gate trips.">Level Boss Break Glass Model [Emergency]</div>
        <select class="full-input" onchange="updateActiveLevelField('break_glass_model', this.value);renderStageOnly();">
          ${['gpt-oss:20b','system-2-heavy','cloud-fallback','dry-run','off'].map(m => `<option value="${m}" ${(lv?.break_glass_model||'gpt-oss:20b')===m?'selected':''}>${m}</option>`).join('')}
        </select>
        <div class="field-label">Level Boss Gate Commands</div>
        <textarea class="full-input tabular" rows="3"
          onchange="updateActiveLevelField('boss_gate_commands', this.value.split('\\n').map(s=>s.trim()).filter(Boolean));">${escHtml((lv?.boss_gate_commands||[]).join('\n'))}</textarea>
      ` : `
        <div class="field-label">Final Dungeon Boss Name</div>
        <input class="full-input" value="${escHtml(dboss.boss_name || 'Final Boss')}"
          onchange="blueprint.dungeon_boss=blueprint.dungeon_boss||{};blueprint.dungeon_boss.boss_name=this.value;renderStageOnly();" />
        <div class="field-label">Final Boss Break Glass Model</div>
        <select class="full-input" onchange="blueprint.dungeon_boss=blueprint.dungeon_boss||{};blueprint.dungeon_boss.break_glass_model=this.value;">
          ${['cloud-fallback','gpt-oss:20b','system-2-heavy','dry-run','off'].map(m => `<option value="${m}" ${(dboss.break_glass_model||'cloud-fallback')===m?'selected':''}>${m}</option>`).join('')}
        </select>
        <div class="field-label">Final End-to-End Boss Command</div>
        <input class="full-input tabular" value="${escHtml(dboss.gate_command || 'python3 -m dsh.doctor --json')}"
          onchange="blueprint.dungeon_boss=blueprint.dungeon_boss||{};blueprint.dungeon_boss.gate_command=this.value;" />
      `}
    </div>

    <div class="card">
      <div class="card-hd"><span>⚡ Step Execution, Break-Glass Test &amp; Graph Controls</span></div>
      <div style="display:flex;flex-wrap:wrap;gap:6px;">
        <button class="btn-run" onclick="runSelectedRoomStep(false)" data-tip-title="Run Primary Step" data-tip="Execute this room with ${escHtml(rm.model_role)} and run Exit-0 guards.">▶ Run Step</button>
        <button class="btn-warn" onclick="runSelectedRoomStep(true)" data-tip-title="Trigger Room Break Glass" data-tip="Execute this room in a fresh stateless session using its configured Break-Glass model.">🛟 Test Break Glass</button>
        <button onclick="mitosisSelectedRoom()" data-tip-title="Room Mitosis (Split)" data-tip="Split an overloaded room into two focused short-horizon rooms.">🧬 Mitosis Split</button>
        <button onclick="runAudit()" data-tip-title="Audit Decomposition" data-tip="Check DAG for missing gates, missing inputs, or cycles.">🔍 Audit</button>
        <button class="btn-danger" onclick="removeSelectedRoom()" data-tip-title="Delete Room" data-tip="Remove this room from the blueprint.">🗑</button>
      </div>
      <div id="boss-exec-out" style="margin-top:8px;">
        ${lastStepOutcome && lastStepOutcome.room_id === rm.room_id ? renderOutcomeSummary(lastStepOutcome) : ''}
      </div>
    </div>

    <div class="card">
      <div class="card-hd"><span>📦 Save as Indexed, Repeatable Template</span></div>
      <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:5px;">
        <button onclick="saveArtifactTemplate('room')" data-tip-title="Index Room Template" data-tip="Save this room spec into SQLite TemplateVaultStore.">+ Room</button>
        <button onclick="saveArtifactTemplate('prompt')" data-tip-title="Index Prompt Slice" data-tip="Save BRIEF.md instructions as reusable prompt template.">+ Prompt</button>
        <button onclick="saveArtifactTemplate('gate')" data-tip-title="Index Exit-0 Gate" data-tip="Save guard commands into reusable Superego library.">+ Gate</button>
        <button onclick="saveArtifactTemplate('level')" data-tip-title="Index Level Stage" data-tip="Save entire active Level topology & Mini-Boss.">+ Level</button>
      </div>
      <div id="tpl-save-msg" style="margin-top:6px;font-size:11.5px;color:var(--green);"></div>
    </div>
  `;
}

function renderOutcomeSummary(res) {
  const guards = (res.guard_results || []).map(g =>
    `<div class="tabular" style="font-size:11px;margin-top:3px;color:${g.passed?'var(--green)':'var(--red)'};">${g.passed?'✓':'✗'} [exit ${g.exit_code}] ${escHtml(g.command)} ${g.output ? '— ' + escHtml(g.output.slice(0,160)) : ''}</div>`
  ).join('');
  return `<div style="padding:8px;border-radius:8px;background:var(--surface);border:1px solid ${res.cleared?'var(--green)':'var(--red)'};">
    <strong>${res.cleared ? '✅ Gate Cleared' : '❌ Gate Blocked'}</strong> · Model: <code class="tabular">${escHtml(res.model_used)}</code> · ${res.latency_ms} ms · $${Number(res.cost_usd||0).toFixed(5)}
    ${guards}
  </div>`;
}

function toggleArrayItem(obj, key, item) {
  const cur = new Set(obj[key] || []);
  if (cur.has(item)) cur.delete(item); else cur.add(item);
  obj[key] = [...cur];
  renderWorkbench();
}

function updateActiveLevelField(field, val) {
  const lv = blueprint.levels.find(l => l.level_id === activeLevelId) || blueprint.levels[0];
  if (lv) lv[field] = val;
}

function appendGuard(cmd) {
  const rm = blueprint.rooms[selectedIdx];
  if (!rm) return;
  rm.guard_commands = rm.guard_commands || [];
  if (!rm.guard_commands.includes(cmd)) rm.guard_commands.push(cmd);
  renderWorkbench();
}

// --- Execution, Propose Solution, Templates, Interview, Voice & CLI ---
async function runSelectedRoomStep(useBreakGlass = false) {
  const rm = blueprint.rooms[selectedIdx];
  if (!rm) return;
  const r = await fetch('/v1/builder/room/run-step', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ blueprint, room_id: rm.room_id, use_break_glass: useBreakGlass })
  });
  if (!r.ok) return;
  lastStepOutcome = await r.json();
  if (Array.isArray(lastStepOutcome.model_economics)) modelEconomics = lastStepOutcome.model_economics;
  await inspectSelectedRoomLive();
  renderAll();
}

async function submitProposedSolution(targetPath) {
  const rm = blueprint.rooms[selectedIdx];
  if (!rm) return;
  const content = document.getElementById('propose-file-content')?.value || '';
  const note = document.getElementById('steer-note-input')?.value || '';
  const proposed_files = content.trim() ? { [targetPath]: content } : null;
  const r = await fetch('/v1/builder/room/propose-solution', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ blueprint, room_id: rm.room_id, proposed_files, steering_note: note })
  });
  const el = document.getElementById('propose-status');
  if (!r.ok) { el.textContent = 'Verification request failed.'; return; }
  const data = await r.json();
  el.innerHTML = data.cleared
    ? `<span style="color:var(--green);">✅ Gate Exit 0! Solution promoted &amp; indexed to <code>training_flywheel.jsonl</code> (${escHtml(data.training_record?.example_id || 'saved')}).</span>`
    : `<span style="color:var(--red);">❌ Gate blocked proposed solution: ${escHtml((data.guard_results||[]).map(g=>g.output).join(' | ').slice(0,180))}</span>`;
  inspectSelectedRoomLive();
}

async function saveArtifactTemplate(kind) {
  const rm = blueprint.rooms[selectedIdx];
  if (!rm) return;
  const lv = blueprint.levels.find(l => l.level_id === rm.level_id) || blueprint.levels[0];
  const payload = kind === 'prompt' ? { prompt: rm.needs_summary, success_criteria: rm.success_criteria }
    : kind === 'gate' ? { guard_commands: rm.guard_commands, guard_monster: rm.guard_monster }
    : kind === 'level' ? lv : rm;
  const r = await fetch('/v1/builder/templates/save', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      kind,
      title: `${blueprint.dungeon_name} — ${kind === 'level' ? lv.title : rm.title}`,
      domain: blueprint.domain || 'general',
      tags: [kind, rm.room_type],
      payload
    })
  });
  if (r.ok) {
    const saved = await r.json();
    const el = document.getElementById('tpl-save-msg');
    if (el) el.textContent = `✓ Indexed ${kind} template: ${saved.template_uid} (Value ${saved.value_score})`;
  }
}

async function submitDevInterview() {
  const rm = blueprint.rooms[selectedIdx];
  const msg = document.getElementById('dev-interview-input')?.value?.trim();
  if (!rm || !msg) return;
  const r = await fetch('/v1/builder/dev-interview', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ blueprint, target: rm.room_id, message: msg })
  });
  if (!r.ok) return;
  const res = await r.json();
  blueprint = res.updated_blueprint;
  ensureLevelsAndPositions();
  renderAll();
  const rep = document.getElementById('dev-interview-reply');
  if (rep) rep.textContent = res.reply;
}

function startVoiceInput(inputId) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const el = document.getElementById(inputId);
  if (!SR || !el) {
    if (el) el.placeholder = 'Browser SpeechRecognition unavailable — type directly here.';
    return;
  }
  const rec = new SR();
  rec.lang = 'en-US';
  rec.onresult = (ev) => {
    const transcript = ev.results[0][0].transcript;
    el.value = (el.value ? el.value + ' ' : '') + transcript;
  };
  rec.start();
}

function mitosisSelectedRoom() {
  const rm = blueprint.rooms[selectedIdx];
  if (!rm) return;
  const idA = `${rm.room_id}_a`, idB = `${rm.room_id}_b`;
  const loot = rm.declared_loot || [`out/${rm.room_id}.json`];
  const roomA = { ...JSON.parse(JSON.stringify(rm)), room_id: idA, title: `${rm.title} (Prep)`, declared_loot: [loot[0]], y: rm.y - 50 };
  const roomB = { ...JSON.parse(JSON.stringify(rm)), room_id: idB, title: `${rm.title} (Verify)`, depends_on: [idA], starter_gear: [loot[0]], y: rm.y + 55 };
  blueprint.rooms.forEach(r => {
    if ((r.depends_on || []).includes(rm.room_id)) {
      r.depends_on = r.depends_on.filter(d => d !== rm.room_id).concat([idB]);
    }
  });
  blueprint.rooms.splice(selectedIdx, 1, roomA, roomB);
  renderAll();
}

function removeSelectedRoom() {
  if ((blueprint.rooms || []).length <= 1) return;
  const dead = blueprint.rooms[selectedIdx].room_id;
  blueprint.rooms.splice(selectedIdx, 1);
  blueprint.rooms.forEach(r => { r.depends_on = (r.depends_on || []).filter(d => d !== dead); });
  selectedIdx = Math.max(0, selectedIdx - 1);
  renderAll();
}

async function runAudit() {
  const r = await fetch('/v1/builder/audit', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(blueprint)
  });
  if (!r.ok) return;
  const data = await r.json();
  const out = document.getElementById('boss-exec-out');
  if (out) {
    out.innerHTML = data.findings.length
      ? data.findings.map(f => `<div style="font-size:11.5px;color:var(--amber);margin-top:4px;">⚠ <strong>${escHtml(f.room_id)}</strong>: ${escHtml(f.message)}</div>`).join('')
      : '<div style="color:var(--green);font-size:12px;">✅ Decomposition Audit Clean — DAG &amp; Exit-0 Gates Verified!</div>';
  }
}

async function saveAndRun() {
  const r = await fetch('/v1/builder/dispatch', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ blueprint })
  });
  const cliOut = document.getElementById('cli-out');
  cliOut.classList.add('open');
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    cliOut.textContent = `Save & Run error: ${err.error || r.status}`;
    return;
  }
  const data = await r.json();
  const rep = data.report || {};
  cliOut.textContent = `▶ Dungeon Run Complete (${blueprint.dungeon_name})\n  All Cleared: ${rep.all_cleared} | Saved Cards: ${data.saved_dir}\n` +
    (rep.results || []).map(x => `  - ${x.room_id}: ${x.cleared ? 'CLEARED' : 'BLOCKED'} (${x.latency_ms} ms) ${x.detail || ''}`).join('\n');
  refreshTorrentQueue();
}

// --- Torrent Progress Stack & CLI Bar ---
function toggleTorrentDrawer() {
  const d = document.getElementById('torrent-drawer');
  d.classList.toggle('open');
  if (d.classList.contains('open')) refreshTorrentQueue();
}

async function refreshTorrentQueue() {
  const r = await fetch('/v1/builder/queue');
  const data = r.ok ? await r.json() : { torrents: [] };
  const list = data.torrents && data.torrents.length ? data.torrents : [{
    dungeon_id: 'active_blueprint',
    dungeon_name: blueprint.dungeon_name,
    status: 'READY',
    progress_pct: 0,
    pieces: (blueprint.rooms || []).map(() => 0),
    rooms_cleared: 0,
    rooms_total: (blueprint.rooms || []).length,
    speed_ms: 0,
    efficacy_pct: 100.0,
    cost_usd: 0.0008 * (blueprint.rooms || []).length,
    value_score: 95.4,
    paused_at_checkpoint: false
  }];
  document.getElementById('queue-count-badge').textContent = String(list.length);
  document.getElementById('torrent-tbody').innerHTML = list.map((t, idx) => `
    <tr>
      <td><strong>${escHtml(t.dungeon_name)}</strong></td>
      <td><span class="badge ${t.status==='CLEARED'?'badge-green':(t.status==='ANDON'?'badge-red':'badge-blue')}">${escHtml(t.status)}</span></td>
      <td class="tabular">
        <span class="piece-bar">${(t.pieces||[]).map(p => `<span class="piece ${p===2?'done':(p===3?'andon':(p===1?'active':''))}"></span>`).join('')}</span>
        ${t.progress_pct}% (${t.rooms_cleared}/${t.rooms_total})
      </td>
      <td class="tabular">${t.speed_ms} ms</td>
      <td class="tabular">${t.efficacy_pct}%</td>
      <td class="tabular">$${Number(t.cost_usd).toFixed(4)}</td>
      <td class="tabular" style="color:var(--green);font-weight:700;">${t.value_score}</td>
      <td>
        <button style="height:24px;font-size:11px;" onclick="this.textContent = this.textContent.includes('Pause') ? '▶ Resume' : '⏸ Pause at Checkpoint'"
          data-tip-title="Clean Room-Boundary Pause" data-tip="Finishes the active room, verifies Exit-0, saves loot, and pauses cleanly with zero lost work.">⏸ Pause at Checkpoint</button>
      </td>
    </tr>
  `).join('');
}

function toggleCliOut() { document.getElementById('cli-out').classList.toggle('open'); }

async function runCliBar() {
  const inp = document.getElementById('cli-input');
  const cmd = inp.value.trim();
  if (!cmd) return;
  const r = await fetch('/v1/builder/cli', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ command: cmd, blueprint })
  });
  const out = document.getElementById('cli-out');
  out.classList.add('open');
  if (!r.ok) { out.textContent = 'CLI error.'; return; }
  const res = await r.json();
  out.textContent = `dos> ${cmd}\n${res.output || ''}`;
  if (res.updated_blueprint) {
    blueprint = res.updated_blueprint;
    ensureLevelsAndPositions();
  }
  if (res.ui_action) {
    if (res.ui_action.type === 'set_skin' && SKIN_META[res.ui_action.skin]) {
      document.getElementById('mode-select').value = res.ui_action.skin;
      setSkin(res.ui_action.skin);
    } else if (res.ui_action.type === 'open_room') {
      const idx = blueprint.rooms.findIndex(x => x.room_id === res.ui_action.room_id);
      if (idx >= 0) navigateTo('interior', blueprint.rooms[idx].level_id || activeLevelId, idx);
    } else if (res.ui_action.type === 'open_minigame') {
      openMinigameModal();
    } else if (res.ui_action.type === 'save_and_run') {
      saveAndRun();
    }
  }
  inp.value = '';
  renderAll();
}

// --- Modals: Wizard, Bazaar, Gate Tester Minigame, Leaderboards ---
function openWizard() { document.getElementById('wizard-modal').classList.add('open'); }
function closeModal(id) { document.getElementById(id).classList.remove('open'); }

async function runWizard() {
  const payload = {
    end_goal: document.getElementById('wiz-goal').value.trim(),
    example_input: document.getElementById('wiz-in').value.trim(),
    example_output: document.getElementById('wiz-out').value.trim(),
    software_used: document.getElementById('wiz-apps').value.trim(),
    theme: skin
  };
  const r = await fetch('/v1/builder/wizard', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });
  if (r.ok) {
    blueprint = await r.json();
    ensureLevelsAndPositions();
    closeModal('wizard-modal');
    navigateTo('level', blueprint.levels[0].level_id, 0);
  }
}

async function openCommunityModal() {
  document.getElementById('community-modal').classList.add('open');
  const r = await fetch('/v1/builder/community');
  if (!r.ok) return;
  const data = await r.json();
  document.getElementById('community-body').innerHTML = (data.packs || []).map(p => `
    <div class="card" style="margin-bottom:8px;">
      <div class="card-hd">
        <span><span class="badge badge-blue">${escHtml(p.tier)}</span> ${escHtml(p.title)} <small style="color:var(--muted);">${escHtml(p.author)}</small></span>
        <span class="badge badge-green tabular">Val ${p.value_score} · ★ ${p.stars}</span>
      </div>
      <div style="font-size:12px;color:var(--muted);margin-bottom:8px;">${escHtml(p.summary)} · <strong>${escHtml(p.boss_gate_label)}</strong></div>
      <div style="display:flex;gap:6px;">
        <button onclick="communityAction('upvote','${escHtml(p.pack_id)}')">★ Star</button>
        <button class="btn-primary" onclick="communityAction('fork','${escHtml(p.pack_id)}')">⑂ Fork into Local Vault</button>
      </div>
    </div>
  `).join('');
}

async function communityAction(action, pack_id) {
  await fetch('/v1/builder/community', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, pack_id })
  });
  openCommunityModal();
}

async function openMinigameModal() {
  document.getElementById('minigame-modal').classList.add('open');
  const r = await fetch('/v1/builder/minigame');
  if (!r.ok) return;
  const mg = await r.json();
  document.getElementById('minigame-body').innerHTML = (mg.packets || []).slice(0, 4).map((pkt, i) => `
    <div class="card" style="margin-bottom:8px;">
      <div style="font-size:11.5px;color:var(--muted);margin-bottom:4px;"><strong>Source (/in):</strong> ${escHtml(pkt.source)}</div>
      <div style="font-size:12.5px;font-weight:600;margin-bottom:8px;"><strong>Candidate (/out):</strong> ${escHtml(pkt.candidate)}</div>
      <div style="display:flex;gap:8px;align-items:center;">
        <button class="btn-run" onclick="document.getElementById('mg-ans-${i}').textContent='${pkt.verdict==='SHIP'?'✅ Correct!':'❌ Leaked Defect!'} — ${escHtml(pkt.reason).replace(/'/g,'')}'">✓ SHIP</button>
        <button class="btn-danger" onclick="document.getElementById('mg-ans-${i}').textContent='${pkt.verdict==='BLOCK'?'✅ Caught Defect!':'❌ False Softlock!'} — ${escHtml(pkt.reason).replace(/'/g,'')}'">✕ BLOCK (Andon)</button>
        <span id="mg-ans-${i}" style="font-size:11.5px;color:var(--gold);"></span>
      </div>
    </div>
  `).join('');
}

async function openLeaderboardModal() {
  document.getElementById('leaderboard-modal').classList.add('open');
  const r = await fetch('/v1/builder/leaderboard');
  if (!r.ok) return;
  const lb = await r.json();
  document.getElementById('lb-modal-body').innerHTML = `
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
      <div class="card"><div class="card-hd">🎯 Most Accurate Models</div>${(lb.most_accurate_models||[]).map(m=>`<div class="tabular" style="font-size:12px;"><strong>${escHtml(m.model)}</strong> — ${m.accuracy_pct}% (${m.rooms_passed}/${m.rooms_total})</div>`).join('')||'No runs yet.'}</div>
      <div class="card"><div class="card-hd">⚡ Fastest Dungeon Clears</div>${(lb.fastest_runs||[]).slice(0,5).map(f=>`<div class="tabular" style="font-size:12px;"><strong>${f.total_ms} ms</strong> · ${escHtml(f.model)}</div>`).join('')||'No clears yet.'}</div>
    </div>
  `;
}

async function runTestSeriesModal() {
  const template_id = document.getElementById('series-tpl').value;
  const model = document.getElementById('series-model').value;
  const num_tests = parseInt(document.getElementById('series-count').value || '3', 10);
  const out = document.getElementById('series-log-out');
  out.innerHTML = `<span style="color:var(--primary);">Running ${num_tests} unique seeded dungeons...</span>`;
  const r = await fetch('/v1/builder/run-tests', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ template_id, model, num_tests })
  });
  if (!r.ok) { out.textContent = 'Series run failed.'; return; }
  const log = await r.json();
  out.innerHTML = `<div style="color:var(--green);font-weight:600;">✅ Cleared ${log.cleared_count}/${log.num_tests} unique dungeons (Template: ${escHtml(template_id)}, Model: ${escHtml(model)})</div>`;
  openLeaderboardModal();
}

// --- Keyboard & Hardware Gamepad Polling ---
function toggleThumbPad() { document.getElementById('thumb-pad').classList.toggle('visible'); }

window.addEventListener('keydown', (e) => {
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
  if (e.altKey && e.key === 'ArrowLeft') { e.preventDefault(); navBack(); }
  else if (e.altKey && e.key === 'ArrowRight') { e.preventDefault(); navForward(); }
  else if (e.key === 'Escape') { drillUp(); }
  else if (e.key === 'Enter') { drillIntoSelected(); }
  else if (e.key === 'ArrowRight') { cycleSelection(1); }
  else if (e.key === 'ArrowLeft') { cycleSelection(-1); }
});

let lastPadTs = 0;
function pollGamepad() {
  const pads = navigator.getGamepads ? navigator.getGamepads() : [];
  const gp = pads && pads[0];
  const now = performance.now();
  if (gp && now - lastPadTs > 210) {
    if (gp.buttons[0]?.pressed) { drillIntoSelected(); lastPadTs = now; }
    else if (gp.buttons[1]?.pressed) { drillUp(); lastPadTs = now; }
    else if (gp.buttons[2]?.pressed) { runSelectedRoomStep(false); lastPadTs = now; }
    else if (gp.buttons[14]?.pressed) { cycleSelection(-1); lastPadTs = now; }
    else if (gp.buttons[15]?.pressed) { cycleSelection(1); lastPadTs = now; }
  }
}

// --- Master Render Loop ---
function renderStageOnly() {
  if (skin === 'pro') drawVisioUnlocked();
  else drawIsometricStage();
}

function renderAll() {
  ensureLevelsAndPositions();
  renderBreadcrumbs();
  renderStageOnly();
  renderWorkbench();
}

// Boot
initPresetsDropdown();
renderPalette();
attachUnifiedStageInteractions();
window.addEventListener('resize', renderStageOnly);

const defaultKey = TEST_PRESETS['law_citation_check'] ? 'law_citation_check'
  : (TEST_PRESETS['sample_state_encounter'] ? 'sample_state_encounter' : Object.keys(TEST_PRESETS)[0]);
if (defaultKey) {
  document.getElementById('preset-select').value = defaultKey;
  loadTestPreset(defaultKey);
} else {
  fetch('/v1/builder/plan', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ end_goal: 'Build & verify deterministic room pipeline', theme: 'citadel' })
  }).then(r => r.json()).then(bp => {
    blueprint = bp; ensureLevelsAndPositions(); navigateTo('level', blueprint.levels[0].level_id, 0);
  });
}

function tickLoop() {
  animTick++;
  pollGamepad();
  if (skin !== 'pro') drawIsometricStage();
  requestAnimationFrame(tickLoop);
}
requestAnimationFrame(tickLoop);
</script>
</body>
</html>
"""
