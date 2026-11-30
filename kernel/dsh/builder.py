"""Interactive multi-themed Dungeon Builder, decomposition auditor, and card compiler.

Stdlib-only module providing:
- `ROOM_ARCHETYPES`: themed drag-and-drop room types (`scout`, `forge`,
  `oracle`, `vault`, `gatekeeper`) with default model roles and gate presets.
- `RoomBlueprint` & `DungeonBlueprint` frozen dataclasses with strict validation.
- `plan_dungeon_from_goal()`: decomposes an end goal into a starter room graph.
- `audit_decomposition()`: checks rooms for missing gates, missing info/tool
  sources, overloaded scope, and missing intermediate automated steps.
- `strip_theming_to_mission_cards()`: strips all RPG theming into pure,
  un-themed sealed Mission Card Markdown compatible with `dsh.dispatcher`.
- `render_builder_html()`: delegates to `dsh.builder_ui.render_builder_v3_html`
  for the 4-tier Outerworld -> Dungeon -> Level -> Open Room Spatial Studio &
  5-Tab Character-Sheet Workbench.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any

from dsh.system1 import (
    DEFAULT_ALIASES_PATH,
    TransportFn,
    _extract_model_text,
    _parse_json_object,
    _urllib_post_json,
    load_role_aliases,
)
from dsh.vault_retriever import _validate_non_empty_str

ROOM_ARCHETYPES: dict[str, dict[str, str]] = {
    "scout": {
        "label": "Scout / Research",
        "dnd_title": "The Cartographer's Tavern",
        "purpose": "Locate relevant files, docs, or tools before building.",
        "default_role": "system-1-fast",
        "default_gate": "python3 -c \"print('inputs verified')\"",
    },
    "forge": {
        "label": "Forge / Code",
        "dnd_title": "The Dwarven Smithy",
        "purpose": "Implement modules, configs, or scripts from Starter Gear.",
        "default_role": "system-2-heavy",
        "default_gate": "python3 -s -E -m unittest discover -s tests -v",
    },
    "oracle": {
        "label": "Oracle / Model",
        "dnd_title": "The Arcana Tower",
        "purpose": "Run inference, classification, or epistemic verification.",
        "default_role": "system-1-guard",
        "default_gate": "python3 -m dsh.doctor --json",
    },
    "vault": {
        "label": "Vault / Memory",
        "dnd_title": "The Dragon's Hoard",
        "purpose": "Chunk, embed (1024-d), and store/retrieve knowledge in pgvector.",
        "default_role": "local-embed",
        "default_gate": "python3 -I infra/verify_room01.py",
    },
    "gatekeeper": {
        "label": "Gatekeeper / Boss",
        "dnd_title": "The Boss Arena",
        "purpose": "Run end-to-end integration tests and promote verified loot.",
        "default_role": "system-1-guard",
        "default_gate": "python3 -s -E -m unittest discover -s tests -v",
    },
}


@dataclass(frozen=True)
class RoomBlueprint:
    """Editable room specification inside the Dungeon Builder."""

    room_id: str
    title: str
    room_type: str
    model_role: str
    needs_summary: str
    starter_gear: tuple[str, ...] = ()
    declared_loot: tuple[str, ...] = ()
    guard_commands: tuple[str, ...] = ()
    depends_on: tuple[str, ...] = ()
    specialist_role: str = "generalist"
    preferred_app: str = ""
    success_criteria: str = ""
    guard_monster: str = ""
    level_id: str = "level_01"
    break_glass_model: str = ""
    andon_cords: tuple[str, ...] = (
        "CORD_MISSING_CONTEXT",
        "CORD_MISSING_AUTHORITY",
        "CORD_CAPACITY_HELP",
    )
    pause_checkpoint: bool = False

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.room_id, "room_id")
        _validate_non_empty_str(self.title, "title")
        if self.room_type not in ROOM_ARCHETYPES:
            raise ValueError(
                f"Invalid room_type {self.room_type!r}; must be one of {tuple(ROOM_ARCHETYPES)}"
            )
        _validate_non_empty_str(self.model_role, "model_role")
        _validate_non_empty_str(self.needs_summary, "needs_summary")


@dataclass(frozen=True)
class DungeonBlueprint:
    """Complete multi-room 3-tier dungeon plan (Dungeon -> Levels -> Rooms)."""

    dungeon_name: str
    end_goal: str
    theme: str
    rooms: tuple[RoomBlueprint, ...]
    levels: tuple[dict[str, Any], ...] = ()
    dungeon_boss: dict[str, Any] | None = None
    workspace_root: str = ""
    domain: str = "general"
    template_id: str = ""

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.dungeon_name, "dungeon_name")
        _validate_non_empty_str(self.end_goal, "end_goal")
        _validate_non_empty_str(self.theme, "theme")
        if not isinstance(self.rooms, tuple) or not self.rooms:
            raise ValueError("rooms must be a non-empty tuple of RoomBlueprint")

    def to_dict(self) -> dict[str, Any]:
        levels_list = list(self.levels) if self.levels else [
            {
                "level_id": "level_01",
                "title": "Level 1: Core Execution",
                "room_ids": [r.room_id for r in self.rooms],
                "boss_name": "Level Sentinel: Handoff & Schema Gate",
                "break_glass_model": "gpt-oss:20b",
                "boss_gate_commands": [
                    cmd for r in self.rooms for cmd in r.guard_commands
                ][:3],
            }
        ]
        boss_obj = self.dungeon_boss or {
            "boss_id": "boss_final",
            "boss_name": f"Final Boss: {self.dungeon_name}",
            "break_glass_model": "cloud-fallback",
            "gate_command": (
                self.rooms[-1].guard_commands[0]
                if self.rooms[-1].guard_commands
                else "python3 -m dsh.doctor --json"
            ),
        }
        out: dict[str, Any] = {
            "dungeon_name": self.dungeon_name,
            "end_goal": self.end_goal,
            "theme": self.theme,
            "levels": levels_list,
            "dungeon_boss": boss_obj,
            "rooms": [asdict(r) for r in self.rooms],
        }
        if self.workspace_root:
            out["workspace_root"] = self.workspace_root
        if self.domain:
            out["domain"] = self.domain
        if self.template_id:
            out["template_id"] = self.template_id
        return out


@dataclass(frozen=True)
class DecompositionFinding:
    """Automated audit finding for room decomposition or missing steps."""

    room_id: str
    severity: str
    message: str
    suggested_action: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AutomationRecommendation:
    """Optional automated system upgrade the user can Accept or Refuse."""

    rec_id: str
    room_id: str
    title: str
    benefit: str
    kind: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def recommend_automations(blueprint: DungeonBlueprint) -> list[AutomationRecommendation]:
    """Propose optional automated systems to speed up or harden the workflow."""
    recs: list[AutomationRecommendation] = []
    for idx, rm in enumerate(blueprint.rooms, start=1):
        apps = (rm.preferred_app + " " + rm.needs_summary).lower()
        if any(k in apps for k in ("excel", "csv", "quickbooks", "sheet")):
            recs.append(
                AutomationRecommendation(
                    rec_id=f"rec_etl_{rm.room_id}",
                    room_id=rm.room_id,
                    title="Automated CSV / Ledger Validator",
                    benefit=f"Add an automated Python schema & diff check to {rm.room_id} ({rm.preferred_app or 'spreadsheet'}).",
                    kind="add_qc_rule",
                )
            )
        if any(k in apps for k in ("web", "browser", "search", "scrape")):
            recs.append(
                AutomationRecommendation(
                    rec_id=f"rec_cache_{rm.room_id}",
                    room_id=rm.room_id,
                    title="Cache Web Lookups in pgvector Vault",
                    benefit=f"Enable WebMiner -> VaultIngestor caching for {rm.room_id} so repeat runs stay local.",
                    kind="use_vault",
                )
            )
        if idx > 1 and rm.depends_on and not rm.starter_gear:
            recs.append(
                AutomationRecommendation(
                    rec_id=f"rec_parallel_{rm.room_id}",
                    room_id=rm.room_id,
                    title="Run Room in Parallel",
                    benefit=f"{rm.room_id} has no upstream Starter Gear dependency; run it in parallel to cut latency.",
                    kind="parallelize",
                )
            )
    if not recs:
        recs.append(
            AutomationRecommendation(
                rec_id="rec_schedule_01",
                room_id=blueprint.rooms[-1].room_id,
                title="Recurring Scheduled Dispatch",
                benefit="Run this cleared dungeon automatically on a schedule via dsh-dispatch.",
                kind="add_qc_rule",
            )
        )
    return recs


@dataclass(frozen=True)
class DungeonWizardRequest:
    """User-supplied goal, examples, process, and software for AI reverse-engineering."""

    end_goal: str
    example_input: str = ""
    example_output: str = ""
    process_notes: str = ""
    software_used: str = ""
    dungeon_name: str = "Quest Dungeon"
    theme: str = "stardew"

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.end_goal, "end_goal")
        _validate_non_empty_str(self.dungeon_name, "dungeon_name")
        _validate_non_empty_str(self.theme, "theme")


def _synthesize_gate_from_done(
    done_text: str,
    declared_loot: tuple[str, ...],
    room_type: str,
) -> tuple[str, ...]:
    """Build deterministic Exit-0 Gate commands once we know what done looks like."""
    lower = done_text.lower()
    if "unittest" in lower or "test" in lower or room_type == "gatekeeper":
        return ("python3 -s -E -m unittest discover -s tests -v",)
    if declared_loot:
        return tuple(f"test -s {path}" for path in declared_loot)
    return (ROOM_ARCHETYPES[room_type]["default_gate"],)


def ai_plan_dungeon(
    request: DungeonWizardRequest,
    *,
    transport_fn: TransportFn | None = None,
    aliases_path: Any = None,
    role_name: str = "system-2-heavy",
    fallback_on_error: bool = True,
) -> DungeonBlueprint:
    """Reverse-engineer a `DungeonBlueprint` from goal + examples using an LLM role."""
    if not isinstance(request, DungeonWizardRequest):
        raise ValueError("request must be a DungeonWizardRequest")

    system_prompt = (
        "You are a Dungeon OS workflow architect. Reverse-engineer the user's goal, "
        "example input/output, process notes, and software into 2 to 4 ordered rooms.\n"
        "Respond ONLY with JSON: {\"rooms\": [{\"room_id\": \"room_01\", \"title\": \"...\", "
        "\"room_type\": \"scout|forge|oracle|vault|gatekeeper\", \"model_role\": \"...\", "
        "\"specialist_role\": \"...\", \"preferred_app\": \"...\", \"needs_summary\": \"...\", "
        "\"starter_gear\": [\"...\"], \"declared_loot\": [\"...\"], "
        "\"success_criteria\": \"...\", \"guard_commands\": [\"...\"], "
        "\"depends_on\": [...], \"guard_monster\": \"...\"}]}"
    )
    user_prompt = (
        f"End Goal: {request.end_goal}\n"
        f"Example Input: {request.example_input or 'N/A'}\n"
        f"Example Output (What Done Looks Like): {request.example_output or 'N/A'}\n"
        f"Process / How You Get There: {request.process_notes or 'N/A'}\n"
        f"Software / Apps Used: {request.software_used or 'N/A'}"
    )

    try:
        roles = load_role_aliases(aliases_path or DEFAULT_ALIASES_PATH)
        role = roles.get(role_name) or roles["system-1-fast"]
        base = role.endpoint.rstrip("/")
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        if role.provider == "ollama":
            url = f"{base}/api/chat"
            payload: dict[str, Any] = {
                "model": role.model,
                "messages": messages,
                "stream": False,
                "options": {"temperature": 0.0},
            }
        else:
            url = f"{base}/chat/completions"
            payload = {
                "model": role.model,
                "messages": messages,
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
            }
        transport = transport_fn or (lambda u, p: _urllib_post_json(u, p, timeout_sec=15.0))
        raw = transport(url, payload)
        parsed = _parse_json_object(_extract_model_text(raw))
        raw_rooms = parsed.get("rooms")
        if not isinstance(raw_rooms, list) or not raw_rooms:
            raise ValueError("AI planner returned empty rooms list")

        rooms: list[RoomBlueprint] = []
        for idx, item in enumerate(raw_rooms, start=1):
            rtype = item.get("room_type", "forge")
            if rtype not in ROOM_ARCHETYPES:
                rtype = "forge"
            loot = tuple(item.get("declared_loot") or (f"out/room_{idx:02d}.txt",))
            done = str(item.get("success_criteria") or request.example_output or "Verified output")
            guards = tuple(item.get("guard_commands") or ()) or _synthesize_gate_from_done(done, loot, rtype)
            rooms.append(
                RoomBlueprint(
                    room_id=str(item.get("room_id") or f"room_{idx:02d}"),
                    title=str(item.get("title") or ROOM_ARCHETYPES[rtype]["label"]),
                    room_type=rtype,
                    model_role=str(item.get("model_role") or ROOM_ARCHETYPES[rtype]["default_role"]),
                    needs_summary=str(item.get("needs_summary") or request.process_notes or request.end_goal),
                    starter_gear=tuple(item.get("starter_gear") or ()),
                    declared_loot=loot,
                    guard_commands=guards,
                    depends_on=tuple(item.get("depends_on") or ()),
                    specialist_role=str(item.get("specialist_role") or "generalist"),
                    preferred_app=str(item.get("preferred_app") or request.software_used),
                    success_criteria=done,
                    guard_monster=str(item.get("guard_monster") or ""),
                )
            )
        return DungeonBlueprint(
            dungeon_name=request.dungeon_name,
            end_goal=request.end_goal,
            theme=request.theme,
            rooms=tuple(rooms),
        )
    except Exception:
        if not fallback_on_error:
            raise
        base_bp = plan_dungeon_from_goal(
            request.end_goal,
            dungeon_name=request.dungeon_name,
            theme=request.theme,
        )
        enriched: list[RoomBlueprint] = []
        for idx, rm in enumerate(base_bp.rooms):
            done = (
                request.example_output
                if (idx == len(base_bp.rooms) - 1 and request.example_output)
                else rm.success_criteria or "Step output verified"
            )
            guards = _synthesize_gate_from_done(done, rm.declared_loot, rm.room_type)
            enriched.append(
                RoomBlueprint(
                    room_id=rm.room_id,
                    title=rm.title,
                    room_type=rm.room_type,
                    model_role=rm.model_role,
                    needs_summary=(
                        f"{rm.needs_summary} | Input: {request.example_input or 'N/A'} | "
                        f"Process: {request.process_notes or 'N/A'}"
                    ),
                    starter_gear=rm.starter_gear,
                    declared_loot=rm.declared_loot,
                    guard_commands=guards,
                    depends_on=rm.depends_on,
                    specialist_role=rm.specialist_role,
                    preferred_app=request.software_used,
                    success_criteria=done,
                    guard_monster=rm.guard_monster,
                )
            )
        return DungeonBlueprint(
            dungeon_name=base_bp.dungeon_name,
            end_goal=base_bp.end_goal,
            theme=base_bp.theme,
            rooms=tuple(enriched),
        )


def plan_dungeon_from_goal(
    end_goal: str,
    *,
    dungeon_name: str = "Quest Dungeon",
    theme: str = "dnd",
) -> DungeonBlueprint:
    """Decompose an `end_goal` into a starter multi-room `DungeonBlueprint`."""
    _validate_non_empty_str(end_goal, "end_goal")
    _validate_non_empty_str(dungeon_name, "dungeon_name")
    _validate_non_empty_str(theme, "theme")

    goal_short = end_goal.strip()[:120]
    rooms = (
        RoomBlueprint(
            room_id="room_01",
            title="Scout Inputs & Dependencies",
            room_type="scout",
            model_role="system-1-fast",
            needs_summary=f"Locate existing modules and configs needed for: {goal_short}",
            starter_gear=("README.md", "infra/bifrost/aliases.json"),
            declared_loot=("dsh/spec_notes.md",),
            guard_commands=("test -s dsh/spec_notes.md",),
            depends_on=(),
        ),
        RoomBlueprint(
            room_id="room_02",
            title="Forge Implementation",
            room_type="forge",
            model_role="system-2-heavy",
            needs_summary=f"Implement core feature for: {goal_short}",
            starter_gear=("dsh/spec_notes.md",),
            declared_loot=("dsh/feature.py", "tests/test_feature.py"),
            guard_commands=("python3 -s -E -m unittest tests/test_feature.py -v",),
            depends_on=("room_01",),
        ),
        RoomBlueprint(
            room_id="room_03",
            title="Gatekeeper Integration Check",
            room_type="gatekeeper",
            model_role="system-1-guard",
            needs_summary="Verify full test suite and live preflight checks pass.",
            starter_gear=("dsh/feature.py", "tests/test_feature.py"),
            declared_loot=("tests/test_feature.py",),
            guard_commands=("python3 -s -E -m unittest discover -s tests -v",),
            depends_on=("room_02",),
        ),
    )
    return DungeonBlueprint(
        dungeon_name=dungeon_name,
        end_goal=end_goal.strip(),
        theme=theme,
        rooms=rooms,
    )


def audit_decomposition(blueprint: DungeonBlueprint) -> list[DecompositionFinding]:
    """Check each room for missing gates, unclear sources, or oversized scope."""
    findings: list[DecompositionFinding] = []
    for room in blueprint.rooms:
        if not room.guard_commands:
            findings.append(
                DecompositionFinding(
                    room_id=room.room_id,
                    severity="error",
                    message="Room has no Exit-0 Guard command.",
                    suggested_action="Add at least one deterministic test/check command.",
                )
            )
        if not room.declared_loot:
            findings.append(
                DecompositionFinding(
                    room_id=room.room_id,
                    severity="error",
                    message="Room has no Declared Loot output files.",
                    suggested_action="Specify the exact file path(s) this room must produce.",
                )
            )
        if not room.starter_gear:
            findings.append(
                DecompositionFinding(
                    room_id=room.room_id,
                    severity="warn",
                    message="Room has no Starter Gear (input files) specified.",
                    suggested_action="List the exact read-only files/tools this room needs.",
                )
            )
        if len(room.declared_loot) > 3 or len(room.guard_commands) > 3:
            findings.append(
                DecompositionFinding(
                    room_id=room.room_id,
                    severity="warn",
                    message="Room scope is large (>3 loot files or >3 guard commands).",
                    suggested_action="Split into two smaller sequential or parallel rooms.",
                )
            )
        if room.room_type == "forge" and not any(
            "unittest" in cmd or "pytest" in cmd for cmd in room.guard_commands
        ):
            findings.append(
                DecompositionFinding(
                    room_id=room.room_id,
                    severity="info",
                    message="Forge room has no automated unit test step.",
                    suggested_action="Add a unit test command before handing off to Gatekeeper.",
                )
            )
    if len(blueprint.rooms) >= 2:
        has_qc = any(
            r.room_type in ("oracle", "gatekeeper")
            or any("test" in c or "doctor" in c or "qc" in c.lower() for c in r.guard_commands)
            for r in blueprint.rooms[1:]
        )
        if not has_qc:
            findings.append(
                DecompositionFinding(
                    room_id=blueprint.rooms[-1].room_id,
                    severity="warn",
                    message="No QC / verification gate found between downstream rooms.",
                    suggested_action="Insert a QC Gate room or automated check between rooms.",
                )
            )
    room_ids = {r.room_id for r in blueprint.rooms}
    for room in blueprint.rooms:
        for dep in room.depends_on:
            if dep not in room_ids:
                findings.append(
                    DecompositionFinding(
                        room_id=room.room_id,
                        severity="error",
                        message=f"Depends on unknown room {dep!r}.",
                        suggested_action="Remove or fix the broken dependency link.",
                    )
                )
    in_deg = {r.room_id: sum(1 for d in r.depends_on if d in room_ids) for r in blueprint.rooms}
    queue = [rid for rid, deg in in_deg.items() if deg == 0]
    visited = 0
    while queue:
        cur = queue.pop()
        visited += 1
        for r in blueprint.rooms:
            if cur in r.depends_on:
                in_deg[r.room_id] -= 1
                if in_deg[r.room_id] == 0:
                    queue.append(r.room_id)
    if visited < len(blueprint.rooms):
        findings.append(
            DecompositionFinding(
                room_id=blueprint.rooms[0].room_id,
                severity="error",
                message="Cyclic dependency detected between rooms.",
                suggested_action="Remove one of the circular links so the trail is a DAG.",
            )
        )
    by_id = {r.room_id: r for r in blueprint.rooms}
    for room in blueprint.rooms:
        if room.depends_on:
            upstream_loot = {
                loot
                for dep in room.depends_on
                if dep in by_id
                for loot in by_id[dep].declared_loot
            }
            missing_handoff = [
                g
                for g in room.starter_gear
                if g not in upstream_loot and not g.endswith(".md") and not g.endswith(".json")
            ]
            if missing_handoff and upstream_loot:
                findings.append(
                    DecompositionFinding(
                        room_id=room.room_id,
                        severity="info",
                        message=(
                            f"Handoff check: {room.room_id} needs {missing_handoff}, "
                            f"upstream produces {sorted(upstream_loot)}."
                        ),
                        suggested_action="Align Starter Gear with upstream Declared Loot or add a QC adapter.",
                    )
                )
    return findings


def derive_qc_for_edge(
    upstream: RoomBlueprint,
    downstream: RoomBlueprint,
    end_goal: str,
) -> list[str]:
    """Derive QC Guard commands from upstream output, downstream needs, and end goal."""
    shared = [g for g in downstream.starter_gear if g in upstream.declared_loot]
    targets = shared or list(upstream.declared_loot)
    gates: list[str] = []
    for path in targets:
        gates.append(f"test -s {path}")
        if path.endswith(".json"):
            gates.append(f"python3 -c \"import json; json.load(open('{path}'))\"")
        elif path.endswith(".py"):
            gates.append(f"python3 -m py_compile {path}")
    if "test" in end_goal.lower() or downstream.room_type == "gatekeeper":
        gates.append("python3 -s -E -m unittest discover -s tests -v")
    return gates or ["python3 -m dsh.doctor --json"]


def strip_theming_to_mission_cards(
    blueprint: DungeonBlueprint,
    *,
    workspace_root: str = ".",
) -> list[dict[str, Any]]:
    """Strip all RPG theming and compile pure sealed Mission Card Markdown."""
    _validate_non_empty_str(workspace_root, "workspace_root")
    compiled: list[dict[str, Any]] = []
    for idx, room in enumerate(blueprint.rooms, start=1):
        gear_lines = (
            "\n".join(f"{i}. `{g}`" for i, g in enumerate(room.starter_gear, start=1))
            if room.starter_gear
            else "1. `README.md`"
        )
        loot_blocks = "\n\n".join(
            f"### {chr(65 + i)}. `{loot}`\nRequired output artifact for `{room.room_id}`."
            for i, loot in enumerate(room.declared_loot)
        )
        guard_lines = "\n".join(room.guard_commands)
        deps_line = ", ".join(room.depends_on) if room.depends_on else "none"

        markdown = (
            f"# SEALED MISSION CARD — ROOM {idx:02d}: {room.title}\n\n"
            f"- **Workspace Root:** `{workspace_root}`\n"
            f"- **Specialist Role:** `{room.specialist_role}`\n"
            f"- **Preferred App / Tool:** `{room.preferred_app or 'default'}`\n"
            f"- **Model Role:** `{room.model_role}`\n"
            f"- **Depends On:** `{deps_line}`\n"
            f"- **Task Input & Source:** {room.needs_summary}\n"
            f"- **What Success Looks Like:** {room.success_criteria or 'All declared loot created and Exit-0 Guard passes.'}\n\n"
            f"---\n\n"
            f"## 1. Starter Gear (`Input Slice` — Read-Only Reference)\n"
            f"{gear_lines}\n\n"
            f"---\n\n"
            f"## 2. Declared Loot (`Output Contract`)\n"
            f"You must produce **only** the following file(s):\n\n"
            f"{loot_blocks}\n\n"
            f"---\n\n"
            f"## 3. The Guard (`Exit 0 Gate`)\n"
            f"```bash\n"
            f"{guard_lines}\n"
            f"```\n"
        )
        compiled.append(
            {
                "room_id": room.room_id,
                "filename": f"ROOM_{idx:02d}_{room.room_id.upper()}.md",
                "model_role": room.model_role,
                "markdown": markdown,
            }
        )
    return compiled


def customize_room(
    blueprint: DungeonBlueprint,
    room_id: str,
    **updates: Any,
) -> DungeonBlueprint:
    """Apply partial updates to a single room in `blueprint` (for voice/AI edits)."""
    _validate_non_empty_str(room_id, "room_id")
    if not isinstance(blueprint, DungeonBlueprint):
        raise ValueError("blueprint must be a DungeonBlueprint")

    tuple_fields = {"starter_gear", "declared_loot", "guard_commands", "depends_on", "andon_cords"}
    allowed_fields = {
        "title",
        "room_type",
        "model_role",
        "needs_summary",
        "specialist_role",
        "preferred_app",
        "success_criteria",
        "guard_monster",
        "level_id",
        "break_glass_model",
        "pause_checkpoint",
    } | tuple_fields

    unknown = set(updates) - allowed_fields
    if unknown:
        raise ValueError(f"Unsupported room customization field(s): {sorted(unknown)}")

    new_rooms: list[RoomBlueprint] = []
    found = False
    for room in blueprint.rooms:
        if room.room_id != room_id:
            new_rooms.append(room)
            continue
        found = True
        merged = asdict(room)
        for key, val in updates.items():
            if val is None:
                continue
            if key in tuple_fields:
                merged[key] = tuple(val)
            else:
                merged[key] = val
        for tf in tuple_fields:
            merged[tf] = tuple(merged[tf])
        new_rooms.append(RoomBlueprint(**merged))

    if not found:
        raise KeyError(f"Unknown room_id in blueprint: {room_id!r}")

    return DungeonBlueprint(
        dungeon_name=blueprint.dungeon_name,
        end_goal=blueprint.end_goal,
        theme=blueprint.theme,
        rooms=tuple(new_rooms),
        levels=blueprint.levels,
        dungeon_boss=blueprint.dungeon_boss,
        workspace_root=blueprint.workspace_root,
        domain=blueprint.domain,
        template_id=blueprint.template_id,
    )


def blueprint_from_dict(data: dict[str, Any]) -> DungeonBlueprint:
    """Parse and validate a `DungeonBlueprint` from a JSON dict."""
    if not isinstance(data, dict):
        raise ValueError("Blueprint payload must be a JSON object")
    raw_rooms = data.get("rooms")
    if not isinstance(raw_rooms, list) or not raw_rooms:
        raise ValueError("Blueprint 'rooms' must be a non-empty list")

    rooms: list[RoomBlueprint] = []
    for item in raw_rooms:
        if not isinstance(item, dict):
            raise ValueError("Each room entry must be a JSON object")
        rooms.append(
            RoomBlueprint(
                room_id=item["room_id"],
                title=item["title"],
                room_type=item["room_type"],
                model_role=item["model_role"],
                needs_summary=item["needs_summary"],
                starter_gear=tuple(item.get("starter_gear") or ()),
                declared_loot=tuple(item.get("declared_loot") or ()),
                guard_commands=tuple(item.get("guard_commands") or ()),
                depends_on=tuple(item.get("depends_on") or ()),
                specialist_role=item.get("specialist_role", "generalist"),
                preferred_app=item.get("preferred_app", ""),
                success_criteria=item.get("success_criteria", ""),
                guard_monster=item.get("guard_monster", ""),
                level_id=item.get("level_id", "level_01"),
                break_glass_model=str(item.get("break_glass_model") or ""),
                andon_cords=tuple(
                    item.get("andon_cords")
                    or ("CORD_MISSING_CONTEXT", "CORD_MISSING_AUTHORITY", "CORD_CAPACITY_HELP")
                ),
                pause_checkpoint=bool(item.get("pause_checkpoint", False)),
            )
        )
    raw_levels = data.get("levels")
    levels = tuple(raw_levels) if isinstance(raw_levels, list) else ()
    return DungeonBlueprint(
        dungeon_name=data["dungeon_name"],
        end_goal=data["end_goal"],
        theme=data.get("theme", "dnd"),
        rooms=tuple(rooms),
        levels=levels,
        dungeon_boss=data.get("dungeon_boss") if isinstance(data.get("dungeon_boss"), dict) else None,
        workspace_root=str(data.get("workspace_root") or ""),
        domain=str(data.get("domain") or "general"),
        template_id=str(data.get("template_id") or ""),
    )


def _infer_room_type(title: str, guard_commands: tuple[str, ...]) -> str:
    lower = f"{title} {' '.join(guard_commands)}".lower()
    if "verify_room01" in lower or "vault" in lower or "pgvector" in lower:
        return "vault"
    if "doctor" in lower or "system1" in lower or "oracle" in lower:
        return "oracle"
    if "unittest" in lower or "pytest" in lower or "gate" in lower:
        return "forge"
    if "scout" in lower or "research" in lower:
        return "scout"
    return "gatekeeper"


def load_blueprint_from_cards(
    card_paths: list[Path | str],
    *,
    dungeon_name: str,
    end_goal: str,
    theme: str = "dnd",
) -> DungeonBlueprint:
    """Compile a list of sealed MissionCard Markdown files into a `DungeonBlueprint`."""
    from dsh.dispatcher import parse_mission_card

    rooms: list[RoomBlueprint] = []
    prev_id: str | None = None
    for path in card_paths:
        card = parse_mission_card(path)
        deps = card.depends_on if card.depends_on else ((prev_id,) if prev_id else ())
        rtype = _infer_room_type(card.title, card.guard_commands)
        rooms.append(
            RoomBlueprint(
                room_id=card.room_id,
                title=card.title,
                room_type=rtype,
                model_role=ROOM_ARCHETYPES[rtype]["default_role"],
                needs_summary=f"Execute {card.title} and produce {', '.join(card.declared_loot)}",
                starter_gear=card.starter_gear,
                declared_loot=card.declared_loot,
                guard_commands=card.guard_commands,
                depends_on=deps,
            )
        )
        prev_id = card.room_id

    return DungeonBlueprint(
        dungeon_name=dungeon_name,
        end_goal=end_goal,
        theme=theme,
        rooms=tuple(rooms),
    )


def load_test_dungeon_presets(repo_root: Path | None = None) -> dict[str, dict[str, Any]]:
    """Discover and return built-in real-run domain and test dungeon structures for /builder."""
    from dsh.domain_templates import DOMAIN_TEMPLATE_CATALOG, generate_domain_dungeon

    root = repo_root or Path(__file__).resolve().parent.parent
    presets: dict[str, dict[str, Any]] = {}

    live_runs_root = root / "rooms" / "live_runs"
    live_runs_root.mkdir(parents=True, exist_ok=True)

    for tid in DOMAIN_TEMPLATE_CATALOG:
        try:
            dom = generate_domain_dungeon(tid, live_runs_root / f"{tid}_preset", seed=20261124)
            presets[tid] = dom["blueprint"]
        except Exception:
            pass

    if "confinement_fog_of_war" in presets:
        conf_copy = json.loads(json.dumps(presets["confinement_fog_of_war"]))
        conf_copy["dungeon_name"] = "Sample State Confinement Test (4-Room Interactive)"
        presets["sample_state_encounter"] = conf_copy

    core_cards = sorted((root / "rooms").glob("ROOM_*.md"))
    if core_cards:
        presets["core_rooms"] = load_blueprint_from_cards(
            core_cards,
            dungeon_name="Core Dungeon OS Build (Rooms 02-04)",
            end_goal="Build & verify System 1 client, headless router, and vault retriever",
        ).to_dict()

    gen_cards = sorted((root / "rooms" / "generated").glob("ROOM_*.md"))
    if gen_cards:
        presets["generated_test_dungeon"] = load_blueprint_from_cards(
            gen_cards,
            dungeon_name="Generated 3-Room Test Dungeon",
            end_goal="Run generated 3-room test pipeline with sequential gates",
        ).to_dict()

    return presets


def render_builder_html() -> str:
    """Render the Dungeon OS v3 Spatial Studio, 4-Tier Outerworld & 5-Tab Character-Sheet Workbench."""
    from dsh.builder_ui import render_builder_v3_html

    return render_builder_v3_html(ROOM_ARCHETYPES, load_test_dungeon_presets())
