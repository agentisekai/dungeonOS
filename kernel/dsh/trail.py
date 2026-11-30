"""Oregon Trail dungeon progress tracker and animated pixel-sprite UI.

Stdlib-only module providing:
- `VALID_SPRITE_STATES`: `("waiting", "thinking", "fighting", "celebrating", "fallen")`
- `TrailNode` and `TrailSnapshot` frozen dataclasses with strict validation
- `TrailStore`: thread-safe live state tracker across dungeon waves
- `render_trail_html()`: self-contained retro Oregon Trail web view with
  animated pixel-art SVG sprites for `GET /trail` on `DungeonDaemon`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import threading
from typing import Any

from dsh.dispatcher import MissionCard, plan_waves
from dsh.vault_retriever import (
    _validate_non_empty_str,
    _validate_non_negative_float,
    _validate_unit_score,
)

VALID_SPRITE_STATES: tuple[str, ...] = (
    "waiting",
    "thinking",
    "fighting",
    "celebrating",
    "fallen",
)


def _validate_sprite_state(value: Any, field_name: str = "state") -> str:
    if not isinstance(value, str) or value not in VALID_SPRITE_STATES:
        raise ValueError(
            f"Invalid {field_name} {value!r}; must be one of {VALID_SPRITE_STATES}"
        )
    return value


def compute_room_quality_score(state: str, latency_ms: float = 0.0) -> float:
    """Compute a 0-100 quality score for a single room based on state and latency."""
    _validate_sprite_state(state, "state")
    _validate_non_negative_float(latency_ms, "latency_ms")
    base_by_state = {
        "celebrating": 96.0,
        "fighting": 75.0,
        "thinking": 70.0,
        "waiting": 50.0,
        "fallen": 15.0,
    }
    base = base_by_state[state]
    # Small latency penalty only for slow (>5s) completed/fallen runs.
    penalty = min(10.0, max(0.0, (latency_ms - 5000.0) / 1000.0)) if latency_ms > 5000.0 else 0.0
    return round(max(0.0, min(100.0, base - penalty)), 1)


@dataclass(frozen=True)
class TrailNode:
    """Single room node on the Oregon Trail dungeon graph."""

    room_id: str
    title: str
    wave_index: int
    state: str = "waiting"
    detail: str = "Waiting at the gate"
    latency_ms: float = 0.0
    depends_on: tuple[str, ...] = ()
    quality_score: float | None = None

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.room_id, "room_id")
        _validate_non_empty_str(self.title, "title")
        if isinstance(self.wave_index, bool) or not isinstance(self.wave_index, int) or self.wave_index < 0:
            raise ValueError(f"wave_index must be >= 0, got {self.wave_index!r}")
        _validate_sprite_state(self.state, "state")
        _validate_non_empty_str(self.detail, "detail")
        _validate_non_negative_float(self.latency_ms, "latency_ms")
        if not isinstance(self.depends_on, tuple):
            raise ValueError("depends_on must be a tuple of room_ids")
        if self.quality_score is None:
            object.__setattr__(
                self,
                "quality_score",
                compute_room_quality_score(self.state, self.latency_ms),
            )
        elif (
            isinstance(self.quality_score, bool)
            or not isinstance(self.quality_score, (int, float))
            or self.quality_score < 0.0
            or self.quality_score > 100.0
        ):
            raise ValueError(
                f"quality_score must be in [0.0, 100.0], got {self.quality_score!r}"
            )


@dataclass(frozen=True)
class TrailSnapshot:
    """Immutable point-in-time snapshot of a dungeon run."""

    dungeon_name: str
    nodes: tuple[TrailNode, ...]
    updated_at: str

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.dungeon_name, "dungeon_name")
        if not isinstance(self.nodes, tuple):
            raise ValueError("nodes must be a tuple of TrailNode")
        _validate_non_empty_str(self.updated_at, "updated_at")

    def to_dict(self) -> dict[str, Any]:
        return {
            "dungeon_name": self.dungeon_name,
            "updated_at": self.updated_at,
            "nodes": [asdict(n) for n in self.nodes],
        }


@dataclass(frozen=True)
class ProjectSummary:
    """Aggregated pass/fail and quality metrics for one project dungeon."""

    project_id: str
    dungeon_name: str
    passed_rooms: int
    failed_rooms: int
    active_rooms: int
    waiting_rooms: int
    quality_score: float
    avg_confidence: float
    snapshot: TrailSnapshot

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.project_id, "project_id")
        _validate_non_empty_str(self.dungeon_name, "dungeon_name")
        for count_name, val in (
            ("passed_rooms", self.passed_rooms),
            ("failed_rooms", self.failed_rooms),
            ("active_rooms", self.active_rooms),
            ("waiting_rooms", self.waiting_rooms),
        ):
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                raise ValueError(f"{count_name} must be >= 0, got {val!r}")
        if (
            isinstance(self.quality_score, bool)
            or not isinstance(self.quality_score, (int, float))
            or self.quality_score < 0.0
            or self.quality_score > 100.0
        ):
            raise ValueError(
                f"quality_score must be in [0.0, 100.0], got {self.quality_score!r}"
            )
        _validate_unit_score(self.avg_confidence, "avg_confidence")


def compute_dungeon_quality_score(
    snapshot: TrailSnapshot,
    avg_confidence: float = 0.9,
) -> float:
    """Compute a 0-100 quality score from room pass/fail ratio and epistemic confidence."""
    conf = _validate_unit_score(avg_confidence, "avg_confidence")
    if not snapshot.nodes:
        return 0.0
    total = len(snapshot.nodes)
    passed = sum(1 for n in snapshot.nodes if n.state == "celebrating")
    failed = sum(1 for n in snapshot.nodes if n.state == "fallen")
    evaluated = passed + failed
    pass_rate = (passed / evaluated) if evaluated > 0 else (passed / total)
    raw = (0.7 * pass_rate + 0.3 * conf) * 100.0
    return round(max(0.0, min(100.0, raw)), 1)


def summarize_project(
    project_id: str,
    snapshot: TrailSnapshot,
    avg_confidence: float = 0.9,
) -> ProjectSummary:
    """Build a `ProjectSummary` from a `TrailSnapshot`."""
    passed = sum(1 for n in snapshot.nodes if n.state == "celebrating")
    failed = sum(1 for n in snapshot.nodes if n.state == "fallen")
    active = sum(1 for n in snapshot.nodes if n.state in ("thinking", "fighting"))
    waiting = sum(1 for n in snapshot.nodes if n.state == "waiting")
    return ProjectSummary(
        project_id=project_id,
        dungeon_name=snapshot.dungeon_name,
        passed_rooms=passed,
        failed_rooms=failed,
        active_rooms=active,
        waiting_rooms=waiting,
        quality_score=compute_dungeon_quality_score(snapshot, avg_confidence),
        avg_confidence=avg_confidence,
        snapshot=snapshot,
    )


def build_trail_from_cards(
    cards: Sequence[MissionCard],
    dungeon_name: str = "Dungeon OS Trail",
) -> TrailSnapshot:
    """Build an initial `TrailSnapshot` from `MissionCard`s using `plan_waves()`."""
    _validate_non_empty_str(dungeon_name, "dungeon_name")
    waves = plan_waves(cards)
    wave_lookup: dict[str, int] = {}
    for w_idx, wave in enumerate(waves):
        for rid in wave:
            wave_lookup[rid] = w_idx

    nodes = tuple(
        TrailNode(
            room_id=c.room_id,
            title=c.title,
            wave_index=wave_lookup[c.room_id],
            state="waiting",
            detail="Waiting at the gate",
            latency_ms=0.0,
            depends_on=c.depends_on,
        )
        for c in cards
    )
    return TrailSnapshot(
        dungeon_name=dungeon_name,
        nodes=nodes,
        updated_at=datetime.now(timezone.utc).isoformat(),
    )


class TrailStore:
    """Thread-safe live state store for multi-project Dungeon OS trails."""

    def __init__(self, initial: TrailSnapshot | None = None) -> None:
        self._lock = threading.Lock()
        default_snap = initial or TrailSnapshot(
            dungeon_name="Dungeon OS Trail",
            nodes=(
                TrailNode("room_01", "Vault & Micro-Oracle", 0, "celebrating", "CLEARED (pgvector + gemma3:270m)"),
                TrailNode("room_02", "System 1 Triage", 0, "celebrating", "CLEARED (20/20 OK)"),
                TrailNode("room_03", "Headless Router", 1, "celebrating", "CLEARED (9/9 OK)", depends_on=("room_02",)),
                TrailNode("room_04", "Vault Retriever", 1, "celebrating", "CLEARED (10/10 OK)", depends_on=("room_03",)),
                TrailNode("room_05", "Vault Ingestor", 2, "celebrating", "CLEARED (9/9 OK)", depends_on=("room_04",)),
                TrailNode("room_06", "Web-Mine Scrubber", 2, "celebrating", "CLEARED (7/7 OK)", depends_on=("room_05",)),
                TrailNode("room_07", "Unified Pipeline", 3, "celebrating", "CLEARED (12/12 OK)", depends_on=("room_04", "room_05", "room_06")),
                TrailNode("room_08", "Bifrost Daemon & MCP", 4, "celebrating", "CLEARED (88/88 OK)", depends_on=("room_07",)),
                TrailNode("room_09", "Dell WSL2 bwrap Node", 5, "waiting", "Ready for Dell WSL2 bring-up", depends_on=("room_08",)),
            ),
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        self._snapshot = default_snap
        self._projects: dict[str, tuple[TrailSnapshot, float]] = {
            "dungeon-os": (default_snap, 0.94),
        }

    def get_dashboard(self) -> dict[str, Any]:
        with self._lock:
            summaries = [
                summarize_project(pid, snap, conf)
                for pid, (snap, conf) in sorted(self._projects.items())
            ]
        return {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "total_projects": len(summaries),
            "projects": [
                {
                    "project_id": s.project_id,
                    "dungeon_name": s.dungeon_name,
                    "passed_rooms": s.passed_rooms,
                    "failed_rooms": s.failed_rooms,
                    "active_rooms": s.active_rooms,
                    "waiting_rooms": s.waiting_rooms,
                    "quality_score": s.quality_score,
                    "avg_confidence": s.avg_confidence,
                    "snapshot": s.snapshot.to_dict(),
                }
                for s in summaries
            ],
        }

    def upsert_project(
        self,
        project_id: str,
        snapshot: TrailSnapshot,
        avg_confidence: float = 0.9,
    ) -> dict[str, Any]:
        _validate_non_empty_str(project_id, "project_id")
        _validate_unit_score(avg_confidence, "avg_confidence")
        if not isinstance(snapshot, TrailSnapshot):
            raise ValueError("snapshot must be a TrailSnapshot")
        with self._lock:
            self._projects[project_id] = (snapshot, avg_confidence)
        return self.get_dashboard()

    def get_snapshot(self) -> TrailSnapshot:
        with self._lock:
            return self._snapshot

    def set_snapshot(self, snapshot: TrailSnapshot) -> None:
        if not isinstance(snapshot, TrailSnapshot):
            raise ValueError("snapshot must be a TrailSnapshot")
        with self._lock:
            self._snapshot = snapshot

    def update_node(
        self,
        room_id: str,
        *,
        state: str,
        detail: str | None = None,
        latency_ms: float | None = None,
    ) -> TrailSnapshot:
        _validate_non_empty_str(room_id, "room_id")
        _validate_sprite_state(state, "state")
        with self._lock:
            updated_nodes: list[TrailNode] = []
            found = False
            for node in self._snapshot.nodes:
                if node.room_id == room_id:
                    found = True
                    updated_nodes.append(
                        TrailNode(
                            room_id=node.room_id,
                            title=node.title,
                            wave_index=node.wave_index,
                            state=state,
                            detail=detail if detail is not None else node.detail,
                            latency_ms=latency_ms if latency_ms is not None else node.latency_ms,
                            depends_on=node.depends_on,
                        )
                    )
                else:
                    updated_nodes.append(node)
            if not found:
                raise KeyError(f"Unknown room_id in trail: {room_id!r}")
            self._snapshot = TrailSnapshot(
                dungeon_name=self._snapshot.dungeon_name,
                nodes=tuple(updated_nodes),
                updated_at=datetime.now(timezone.utc).isoformat(),
            )
            if "dungeon-os" in self._projects:
                _, conf = self._projects["dungeon-os"]
                self._projects["dungeon-os"] = (self._snapshot, conf)
            return self._snapshot


def render_trail_html(snapshot: TrailSnapshot) -> str:
    """Render a multi-themed HTML5 16-bit animated Dungeon Builder & Status Bar UI."""
    initial_json = json.dumps(snapshot.to_dict())
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{snapshot.dungeon_name} — 16-Bit Dungeon Builder</title>
<style>
  :root {{
    --bg: #0d0a12;
    --panel: #191424;
    --border: #4a3b69;
    --text: #f4efe6;
    --muted: #a69bb8;
    --gold: #f6c453;
    --green: #4ade80;
    --blue: #60a5fa;
    --red: #f87171;
    --amber: #fbbf24;
  }}
  body[data-theme="zelda"] {{
    --bg: #0b1610;
    --panel: #12261b;
    --border: #2f6b47;
    --gold: #ffe066;
  }}
  body[data-theme="golden_axe"] {{
    --bg: #170d09;
    --panel: #27150e;
    --border: #7c3f1d;
    --gold: #ffb703;
  }}
  body[data-theme="oregon"] {{
    --bg: #0f1419;
    --panel: #182028;
    --border: #2e3b48;
    --gold: #f6c453;
  }}
  body[data-theme="farmville"] {{
    --bg: #0f1f12;
    --panel: #1b3320;
    --border: #4d7c3f;
    --gold: #fde047;
  }}
  body[data-theme="zombie"] {{
    --bg: #111310;
    --panel: #1f241c;
    --border: #4d5e3a;
    --gold: #a3e635;
  }}
  body[data-theme="sports"] {{
    --bg: #091926;
    --panel: #102a40;
    --border: #2563eb;
    --gold: #facc15;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 20px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    background: var(--bg);
    color: var(--text);
    transition: background 0.25s ease;
  }}
  header {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    border: 2px solid var(--border);
    background: var(--panel);
    padding: 12px 16px;
    border-radius: 10px;
    margin-bottom: 14px;
  }}
  h1 {{ margin: 0; font-size: 17px; color: var(--gold); letter-spacing: 0.5px; }}
  .meta {{ font-size: 12px; color: var(--muted); }}
  .controls {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
  select, button {{
    background: #0c0f14;
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 10px;
    font-family: inherit;
    font-size: 12px;
    cursor: pointer;
  }}
  button:hover {{ border-color: var(--gold); color: var(--gold); }}
  .hud-wrap {{
    border: 3px solid var(--border);
    background: #07060b;
    border-radius: 10px;
    padding: 10px;
    margin-bottom: 16px;
    box-shadow: inset 0 0 24px rgba(0,0,0,0.7);
  }}
  canvas#status-canvas {{
    width: 100%;
    height: 150px;
    display: block;
    image-rendering: pixelated;
    image-rendering: crisp-edges;
    border-radius: 6px;
  }}
  .hud-bar {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-top: 8px;
    font-size: 12px;
    color: var(--muted);
    flex-wrap: wrap;
    gap: 8px;
  }}
  .trail {{
    display: flex;
    gap: 16px;
    overflow-x: auto;
    padding-bottom: 12px;
    align-items: stretch;
  }}
  .wave {{
    min-width: 230px;
    background: rgba(24, 20, 36, 0.72);
    border: 2px dashed var(--border);
    border-radius: 10px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  .wave-title {{
    font-size: 11px;
    text-transform: uppercase;
    color: var(--muted);
    letter-spacing: 1px;
  }}
  .card {{
    background: var(--panel);
    border: 2px solid var(--border);
    border-radius: 8px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .card.state-waiting {{ border-color: #475569; }}
  .card.state-thinking {{ border-color: var(--blue); box-shadow: 0 0 12px rgba(96,165,250,0.22); }}
  .card.state-fighting {{ border-color: var(--amber); box-shadow: 0 0 14px rgba(251,191,36,0.28); }}
  .card.state-celebrating {{ border-color: var(--green); box-shadow: 0 0 12px rgba(74,222,128,0.2); }}
  .card.state-fallen {{ border-color: var(--red); box-shadow: 0 0 12px rgba(248,113,113,0.22); }}
  .card-top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
  .room-id {{ font-weight: 700; font-size: 13px; color: var(--gold); }}
  .badge {{
    font-size: 10px;
    padding: 2px 7px;
    border-radius: 999px;
    text-transform: uppercase;
    font-weight: 700;
  }}
  .state-waiting .badge {{ background: #334155; color: #cbd5e1; }}
  .state-thinking .badge {{ background: rgba(96,165,250,0.2); color: var(--blue); }}
  .state-fighting .badge {{ background: rgba(251,191,36,0.2); color: var(--amber); }}
  .state-celebrating .badge {{ background: rgba(74,222,128,0.2); color: var(--green); }}
  .state-fallen .badge {{ background: rgba(248,113,113,0.2); color: var(--red); }}
  .sprite-stage {{
    height: 60px;
    background: #0c0a12;
    border: 1px solid #2b233d;
    border-radius: 6px;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .title {{ font-size: 13px; font-weight: 600; }}
  .detail {{ font-size: 11px; color: var(--muted); line-height: 1.4; }}
  .mini-actions {{ display: flex; gap: 4px; flex-wrap: wrap; margin-top: 2px; }}
  .mini-actions button {{ font-size: 10px; padding: 2px 6px; }}
  @keyframes bob {{ 0%, 100% {{ transform: translateY(0); }} 50% {{ transform: translateY(-3px); }} }}
  @keyframes clash {{ 0%, 100% {{ transform: translateX(-3px) rotate(-4deg); }} 50% {{ transform: translateX(4px) rotate(6deg); }} }}
  @keyframes hop {{ 0%, 100% {{ transform: translateY(0) scale(1); }} 50% {{ transform: translateY(-8px) scale(1.06); }} }}
  @keyframes pulse {{ 0%, 100% {{ opacity: 0.55; }} 50% {{ opacity: 1; }} }}
  .anim-waiting {{ animation: bob 2.2s ease-in-out infinite; }}
  .anim-thinking {{ animation: pulse 1.1s ease-in-out infinite; }}
  .anim-fighting {{ animation: clash 0.35s ease-in-out infinite; }}
  .anim-celebrating {{ animation: hop 0.7s ease-in-out infinite; }}
  .anim-fallen {{ opacity: 0.85; }}
</style>
</head>
<body data-theme="dnd">
  <header>
    <div>
      <h1 id="dungeon-title">{snapshot.dungeon_name}</h1>
      <div class="meta" id="updated-at">Updated: {snapshot.updated_at}</div>
    </div>
    <div class="controls">
      <button onclick="flipDungeon(-1)" title="Previous dungeon">◀</button>
      <span class="meta" id="dungeon-counter">1 / 1</span>
      <button onclick="flipDungeon(1)" title="Next dungeon">▶</button>
      <button id="expand-btn" onclick="toggleExpand()">Expand All ▾</button>
      <label class="meta" for="theme-select">Theme:</label>
      <select id="theme-select">
        <option value="dnd" selected>Classic D&amp;D</option>
        <option value="zelda">16-Bit Hyrule</option>
        <option value="golden_axe">Golden Axe</option>
        <option value="oregon">Oregon Trail</option>
        <option value="farmville">Farmville</option>
        <option value="zombie">Zombie Apocalypse</option>
        <option value="sports">Sports / Championship</option>
      </select>
      <a href="/" style="color:var(--gold);font-size:12px;margin-left:8px;">← All Projects</a>
      <a href="/builder" style="color:var(--blue);font-size:12px;margin-left:4px;">Builder Studio →</a>
    </div>
  </header>

  <section class="hud-wrap">
    <canvas id="status-canvas" width="960" height="128"></canvas>
    <div class="hud-bar">
      <span id="hud-party">PARTY STATUS: READY</span>
      <span id="hud-overall">OVERALL: 1 DUNGEON · 0.0%</span>
      <span id="hud-score">CLEARED: 0 / 0 · AVG QUALITY: 0.0/100</span>
    </div>
  </section>

  <main class="trail" id="trail" style="display:none;"></main>
<script>
const THEMES = {{
  dnd:        {{ sky: '#120d1d', stone: '#2a213d', trim: '#533f78', hero: '#e11d48', cloak: '#f59e0b', accent: '#38bdf8' }},
  zelda:      {{ sky: '#091910', stone: '#1b4332', trim: '#2d6a4f', hero: '#22c55e', cloak: '#eab308', accent: '#60a5fa' }},
  golden_axe: {{ sky: '#1a0c08', stone: '#3b1c12', trim: '#7c3f1d', hero: '#f97316', cloak: '#fde047', accent: '#f43f5e' }},
  oregon:     {{ sky: '#0d141b', stone: '#22303c', trim: '#3d5266', hero: '#94a3b8', cloak: '#f6c453', accent: '#4ade80' }},
  farmville:  {{ sky: '#0e2414', stone: '#3f6212', trim: '#84cc16', hero: '#2563eb', cloak: '#facc15', accent: '#f97316' }},
  zombie:     {{ sky: '#0f120e', stone: '#272b24', trim: '#65a30d', hero: '#cbd5e1', cloak: '#a3e635', accent: '#ef4444' }},
  sports:     {{ sky: '#081826', stone: '#14532d', trim: '#e2e8f0', hero: '#ef4444', cloak: '#facc15', accent: '#38bdf8' }}
}};

const SPRITES = {{
  waiting: `<svg class="anim-waiting" width="44" height="44" viewBox="0 0 16 16" shape-rendering="crispEdges">
    <rect x="6" y="3" width="4" height="4" fill="#fde68a"/><rect x="5" y="7" width="6" height="5" fill="#475569"/>
    <rect x="12" y="10" width="2" height="2" fill="#f97316"/><rect x="12" y="8" width="2" height="2" fill="#facc15"/>
  </svg>`,
  thinking: `<svg class="anim-thinking" width="44" height="44" viewBox="0 0 16 16" shape-rendering="crispEdges">
    <rect x="5" y="4" width="4" height="4" fill="#bfdbfe"/><rect x="4" y="8" width="6" height="5" fill="#2563eb"/>
    <rect x="11" y="2" width="3" height="3" fill="#60a5fa"/><rect x="10" y="5" width="1" height="1" fill="#93c5fd"/>
  </svg>`,
  fighting: `<svg class="anim-fighting" width="44" height="44" viewBox="0 0 16 16" shape-rendering="crispEdges">
    <rect x="4" y="4" width="4" height="4" fill="#fde047"/><rect x="3" y="8" width="6" height="5" fill="#dc2626"/>
    <rect x="10" y="2" width="2" height="7" fill="#e2e8f0"/><rect x="9" y="8" width="4" height="1" fill="#f59e0b"/>
  </svg>`,
  celebrating: `<svg class="anim-celebrating" width="44" height="44" viewBox="0 0 16 16" shape-rendering="crispEdges">
    <rect x="6" y="3" width="4" height="4" fill="#bbf7d0"/><rect x="5" y="7" width="6" height="4" fill="#16a34a"/>
    <rect x="2" y="2" width="2" height="2" fill="#facc15"/><rect x="12" y="2" width="2" height="2" fill="#f472b6"/>
    <rect x="4" y="12" width="8" height="3" fill="#eab308"/>
  </svg>`,
  fallen: `<svg class="anim-fallen" width="44" height="44" viewBox="0 0 16 16" shape-rendering="crispEdges">
    <rect x="5" y="4" width="6" height="9" fill="#64748b"/><rect x="4" y="12" width="8" height="2" fill="#334155"/>
    <rect x="7" y="6" width="2" height="4" fill="#ef4444"/><rect x="6" y="7" width="4" height="2" fill="#ef4444"/>
  </svg>`
}};

let currentSnap = {initial_json};
let allProjects = [{{ project_id: 'dungeon-os', snapshot: currentSnap }}];
let projectIdx = 0;
let expanded = false;
let currentTheme = 'dnd';
let tick = 0;

document.getElementById('theme-select').addEventListener('change', (e) => {{
  currentTheme = e.target.value;
  document.body.setAttribute('data-theme', currentTheme);
}});

function flipDungeon(delta) {{
  if (!allProjects.length) return;
  projectIdx = (projectIdx + delta + allProjects.length) % allProjects.length;
  currentSnap = allProjects[projectIdx].snapshot;
  render(currentSnap);
}}

function toggleExpand() {{
  expanded = !expanded;
  document.getElementById('trail').style.display = expanded ? 'flex' : 'none';
  document.getElementById('expand-btn').textContent = expanded ? 'Compact HUD ▴' : 'Expand All ▾';
}}

async function setRoomState(roomId, state) {{
  try {{
    const r = await fetch('/v1/trail', {{
      method: 'POST',
      headers: {{ 'Content-Type': 'application/json' }},
      body: JSON.stringify({{ room_id: roomId, state, detail: 'Manual status: ' + state }})
    }});
    if (r.ok) {{
      currentSnap = await r.json();
      render(currentSnap);
    }}
  }} catch (_e) {{}}
}}

function drawSpriteGrid(ctx, x, y, s, grid, palette) {{
  for (let r = 0; r < grid.length; r++) {{
    const row = grid[r];
    for (let c = 0; c < row.length; c++) {{
      const ch = row[c];
      if (ch === '.') continue;
      ctx.fillStyle = palette[ch] || '#fff';
      ctx.fillRect(x + c * s, y + r * s, s, s);
    }}
  }}
}}

function drawPixelHero(ctx, x, y, state, pal, frame) {{
  const s = 3;
  const bob = state === 'celebrating' ? -Math.abs(Math.sin(frame * 0.28)) * 9
            : state === 'fighting' ? Math.sin(frame * 0.55) * 3
            : Math.sin(frame * 0.14) * 1.5;
  const py = Math.round(y + bob);
  const heroMap = {{
    'O': '#0b0910', 'H': pal.hero, 'C': pal.cloak, 'S': '#fde68a',
    'D': '#d97706', 'A': '#cbd5e1', 'B': '#1e293b', 'G': '#facc15'
  }};
  if (state === 'fallen') {{
    const tomb = [
      '..OOOOOO..',
      '.OAAAAADO.',
      '.OAOOAAAO.',
      '.OAOAOAAO.',
      '.OAAAAADO.',
      '.OAAAAAOO.',
      'OOOOOOOOOO'
    ];
    drawSpriteGrid(ctx, x, y + 14, s, tomb, {{ O:'#0b0910', A:'#64748b', D:'#334155' }});
    return;
  }}
  const stepA = (state === 'thinking' || state === 'fighting') && (frame % 14 < 7);
  const knight = [
    '...OOOO...',
    '..OHHHHO..',
    '.OHGHHHHO.',
    '.OSSSSSSO.',
    'COHHHHHHCO',
    'COHAAAAHCO',
    'COHHHHHHCO',
    '.OCCCCCC0.'.replace('0','O'),
    stepA ? '..OO..OO..' : '.OO....OO.',
    stepA ? '..BB..BB..' : '.BB....BB.'
  ];
  drawSpriteGrid(ctx, x - 3, py - 2, s, knight, heroMap);

  if (state === 'fighting') {{
    const swing = frame % 10 < 5 ? -4 : 2;
    const sword = [
      '..AA',
      '.AA.',
      'GAA.',
      'OG..'
    ];
    drawSpriteGrid(ctx, x + 26, py + 4 + swing, s, sword, {{ A:'#e2e8f0', G:'#facc15', O:'#0b0910' }});
    const monster = [
      '..OOOO..',
      '.ORRRRO.',
      'ORWROWR.',
      'ORRRRRRO',
      '.OORROO.'
    ];
    drawSpriteGrid(ctx, x + 42, py + 8 - swing, s, monster, {{ O:'#0b0910', R:'#ef4444', W:'#ffffff' }});
  }} else if (state === 'thinking') {{
    const orbY = py - 12 - (frame % 12 < 6 ? 3 : 0);
    const orb = ['.OO.', 'OAAO', 'OAAO', '.OO.'];
    drawSpriteGrid(ctx, x + 6, orbY, 2, orb, {{ O:'#1d4ed8', A: pal.accent }});
  }} else if (state === 'celebrating') {{
    const chest = [
      '.OOOOOO.',
      'OGGGGGGO',
      'OGDDDDGO',
      'OGGGGGGO',
      '.OOOOOO.'
    ];
    drawSpriteGrid(ctx, x + 3, py - 16, 2, chest, {{ O:'#0b0910', G:'#facc15', D:'#b45309' }});
  }}
}}

function drawStatusCanvas() {{
  const canvas = document.getElementById('status-canvas');
  const ctx = canvas.getContext('2d');
  ctx.imageSmoothingEnabled = false;
  const pal = THEMES[currentTheme] || THEMES.dnd;
  const W = canvas.width, H = canvas.height;
  tick++;

  // Background & stone dungeon floor
  ctx.fillStyle = pal.sky;
  ctx.fillRect(0, 0, W, H);
  ctx.fillStyle = pal.stone;
  ctx.fillRect(0, 96, W, 32);
  ctx.fillStyle = pal.trim;
  for (let bx = 0; bx < W; bx += 32) ctx.fillRect(bx, 96, 28, 4);

  // Flickering wall torches
  for (let tx = 48; tx < W; tx += 140) {{
    ctx.fillStyle = '#78350f'; ctx.fillRect(tx, 38, 4, 16);
    ctx.fillStyle = (tick + tx) % 14 < 7 ? '#f97316' : '#facc15';
    ctx.fillRect(tx - 2, 30, 8, 8);
  }}

  const nodes = currentSnap.nodes || [];
  if (!nodes.length) return;
  const pad = 60;
  const span = Math.max(1, nodes.length - 1);
  let activeIdx = nodes.findIndex(n => n.state === 'fighting' || n.state === 'thinking');
  if (activeIdx < 0) activeIdx = Math.max(0, nodes.findIndex(n => n.state === 'waiting'));
  if (activeIdx < 0) activeIdx = nodes.length - 1;

  // Trail path & room checkpoints
  ctx.fillStyle = pal.trim;
  ctx.fillRect(pad, 88, W - pad * 2, 4);
  nodes.forEach((n, idx) => {{
    const nx = pad + ((W - pad * 2) * idx) / span;
    ctx.fillStyle = n.state === 'celebrating' ? '#4ade80'
                  : n.state === 'fallen' ? '#f87171'
                  : n.state === 'fighting' ? '#fbbf24'
                  : n.state === 'thinking' ? '#60a5fa' : '#64748b';
    ctx.fillRect(nx - 6, 82, 12, 12);
    ctx.fillStyle = '#cbd5e1';
    ctx.font = '10px monospace';
    ctx.fillText(n.room_id.replace('room_', 'R'), nx - 9, 118);
  }});

  // Active 16-bit hero sprite on the status bar
  const heroX = pad + ((W - pad * 2) * activeIdx) / span - 12;
  const activeNode = nodes[activeIdx];
  drawPixelHero(ctx, heroX, 46, activeNode.state, pal, tick);

  // Zelda-style Heart / Quality HUD in top-right
  const cleared = nodes.filter(n => n.state === 'celebrating').length;
  const avgQ = nodes.reduce((a, n) => a + (n.quality_score || 0), 0) / nodes.length;
  for (let h = 0; h < 5; h++) {{
    ctx.fillStyle = (cleared / nodes.length) * 5 > h ? '#ef4444' : '#334155';
    ctx.fillRect(W - 110 + h * 18, 14, 12, 10);
  }}
  document.getElementById('dungeon-counter').textContent = `${{projectIdx + 1}} / ${{allProjects.length}}`;
  document.getElementById('hud-party').textContent =
    `ACTIVE: ${{activeNode.room_id.toUpperCase()}} [${{activeNode.state.toUpperCase()}}]`;
  document.getElementById('hud-overall').textContent =
    `DUNGEONS: ${{allProjects.length}} · PASS: ${{Math.round((cleared / nodes.length) * 100)}}%`;
  document.getElementById('hud-score').textContent =
    `CLEARED: ${{cleared}} / ${{nodes.length}} · AVG QUALITY: ${{avgQ.toFixed(1)}}/100`;

  requestAnimationFrame(drawStatusCanvas);
}}

function render(snap) {{
  currentSnap = snap;
  document.getElementById('dungeon-title').textContent = snap.dungeon_name;
  document.getElementById('updated-at').textContent = 'Updated: ' + snap.updated_at;
  const byWave = new Map();
  for (const n of snap.nodes) {{
    if (!byWave.has(n.wave_index)) byWave.set(n.wave_index, []);
    byWave.get(n.wave_index).push(n);
  }}
  const root = document.getElementById('trail');
  root.innerHTML = '';
  for (const waveIdx of [...byWave.keys()].sort((a, b) => a - b)) {{
    const col = document.createElement('section');
    col.className = 'wave';
    const wt = document.createElement('div');
    wt.className = 'wave-title';
    wt.textContent = 'Stop ' + (waveIdx + 1);
    col.appendChild(wt);
    for (const n of byWave.get(waveIdx)) {{
      const card = document.createElement('article');
      card.className = 'card state-' + n.state;
      card.innerHTML = `
        <div class="card-top">
          <span class="room-id">${{n.room_id}}</span>
          <span class="badge">${{n.state}}</span>
        </div>
        <div class="sprite-stage">${{SPRITES[n.state] || SPRITES.waiting}}</div>
        <div class="title">${{n.title}}</div>
        <div class="detail">${{n.detail}}</div>
        <div class="detail" style="color:var(--gold)">Quality: ${{(n.quality_score ?? 0).toFixed(1)}}/100</div>
        <div class="mini-actions">
          <button onclick="setRoomState('${{n.room_id}}','thinking')">Think</button>
          <button onclick="setRoomState('${{n.room_id}}','fighting')">Fight</button>
          <button onclick="setRoomState('${{n.room_id}}','celebrating')">Clear</button>
          <button onclick="setRoomState('${{n.room_id}}','fallen')">Fall</button>
        </div>
      `;
      col.appendChild(card);
    }}
    root.appendChild(col);
  }}
}}

render(currentSnap);
requestAnimationFrame(drawStatusCanvas);
setInterval(async () => {{
  try {{
    const r = await fetch('/v1/dashboard');
    if (r.ok) {{
      const dash = await r.json();
      if (dash.projects && dash.projects.length) {{
        allProjects = dash.projects;
        if (projectIdx >= allProjects.length) projectIdx = 0;
        render(allProjects[projectIdx].snapshot);
      }}
    }}
  }} catch (_e) {{}}
}}, 1500);
</script>
</body>
</html>
"""


def render_dashboard_html(dashboard: dict[str, Any]) -> str:
    """Render the multi-project Dungeon OS dashboard with pass/fail & quality scores."""
    initial_json = json.dumps(dashboard)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Dungeon OS — Control Dashboard</title>
<style>
  :root {{
    --bg: #0d1117;
    --panel: #161b22;
    --border: #30363d;
    --text: #e6edf3;
    --muted: #8b949e;
    --gold: #f6c453;
    --green: #3fb950;
    --red: #f85149;
    --blue: #58a6ff;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 24px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    background: var(--bg);
    color: var(--text);
  }}
  header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 16px 20px;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    margin-bottom: 20px;
  }}
  h1 {{ margin: 0; font-size: 18px; color: var(--gold); }}
  a {{ color: var(--blue); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  .grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
    gap: 16px;
  }}
  .proj {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  .proj-top {{ display: flex; justify-content: space-between; align-items: baseline; }}
  .proj-name {{ font-size: 15px; font-weight: 700; color: var(--text); }}
  .quality {{
    font-size: 20px;
    font-weight: 700;
    color: var(--green);
  }}
  .scores {{
    display: flex;
    gap: 12px;
    font-size: 12px;
  }}
  .pass {{ color: var(--green); }}
  .fail {{ color: var(--red); }}
  .active {{ color: var(--blue); }}
  .wait {{ color: var(--muted); }}
  .bar {{
    height: 8px;
    background: #21262d;
    border-radius: 999px;
    overflow: hidden;
  }}
  .bar-fill {{
    height: 100%;
    background: linear-gradient(90deg, var(--green), var(--gold));
  }}
</style>
</head>
<body>
  <header>
    <div>
      <h1>Dungeon OS — All Projects Dashboard</h1>
      <div style="font-size:12px;color:var(--muted)" id="dash-updated">Updated: {dashboard.get("updated_at", "")}</div>
    </div>
    <div><a href="/trail">Open Oregon Trail View →</a></div>
  </header>
  <main class="grid" id="grid"></main>
<script>
function renderDash(data) {{
  document.getElementById('dash-updated').textContent = 'Updated: ' + data.updated_at;
  const grid = document.getElementById('grid');
  grid.innerHTML = '';
  for (const p of data.projects) {{
    const card = document.createElement('section');
    card.className = 'proj';
    card.innerHTML = `
      <div class="proj-top">
        <div>
          <div class="proj-name">${{p.project_id}}</div>
          <div style="font-size:11px;color:var(--muted)">${{p.dungeon_name}}</div>
        </div>
        <div class="quality">${{p.quality_score.toFixed(1)}}<span style="font-size:11px;color:var(--muted)">/100</span></div>
      </div>
      <div class="bar"><div class="bar-fill" style="width:${{p.quality_score}}%"></div></div>
      <div class="scores">
        <span class="pass">PASS ${{p.passed_rooms}}</span>
        <span class="fail">FAIL ${{p.failed_rooms}}</span>
        <span class="active">ACTIVE ${{p.active_rooms}}</span>
        <span class="wait">WAIT ${{p.waiting_rooms}}</span>
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:6px;font-size:10px">
        ${{(p.snapshot?.nodes || []).map(n => `<span style="padding:2px 6px;border:1px solid var(--border);border-radius:4px;color:var(--muted)">${{n.room_id}}: <strong style="color:var(--text)">${{(n.quality_score ?? 0).toFixed(0)}}</strong></span>`).join('')}}
      </div>
      <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--muted)">
        <span>Epistemic avg: ${{(p.avg_confidence * 100).toFixed(0)}}%</span>
        <a href="/trail">View Trail →</a>
      </div>
    `;
    grid.appendChild(card);
  }}
}}
renderDash({initial_json});
setInterval(async () => {{
  try {{
    const r = await fetch('/v1/dashboard');
    if (r.ok) renderDash(await r.json());
  }} catch (_e) {{}}
}}, 2000);
</script>
</body>
</html>
"""
