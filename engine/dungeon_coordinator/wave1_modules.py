"""Wave 1 domain skill modules: Website Builder & Videogame Builder (0-gap, Gate-Pack + Linter-Station backed)."""
from __future__ import annotations

from typing import Any

from .module_provenance import attach_provenance
from .gate_packs import evidence_grounded, intake_freeze, release_authority, structured_graph

WEB_SITE_INTAKE_FIELDS: list[dict[str, Any]] = [
    {
        "id": "site_archetype",
        "type": "enum",
        "label": "Website archetype",
        "required": True,
        "default": "landing-page",
        "choices": ["landing-page", "portfolio", "web-app", "documentation"],
    },
    {
        "id": "css_strategy",
        "type": "enum",
        "label": "CSS / styling approach",
        "required": True,
        "default": "vanilla-css-tokens",
        "choices": ["vanilla-css-tokens", "tailwind", "css-modules"],
    },
    {
        "id": "reference_urls",
        "type": "string",
        "label": "Optional design references",
        "description": "Optional reference URLs or local design-md paths.",
        "required": False,
    },
]

VIDEOGAME_INTAKE_FIELDS: list[dict[str, Any]] = [
    {
        "id": "game_genre",
        "type": "enum",
        "label": "Game genre",
        "required": True,
        "default": "2d-action-roguelite",
        "choices": ["2d-action-roguelite", "puzzle", "platformer", "turn-based-tactics"],
    },
    {
        "id": "target_runtime",
        "type": "enum",
        "label": "Target runtime",
        "required": True,
        "default": "html5-canvas",
        "choices": ["html5-canvas", "godot-4", "threejs-webgl"],
    },
    {
        "id": "art_direction_notes",
        "type": "string",
        "label": "Optional art direction notes",
        "description": "Optional palette, pixel-art scale, or visual reference notes.",
        "required": False,
    },
]


def _pack(pair: tuple[list[dict[str, Any]], list[dict[str, Any]]]) -> dict[str, Any]:
    checks, constraints = pair
    return {"checks": checks, "constraints": constraints}


def build_web_site_builder_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """0-gap Pathfinder binding for Wave 1 Website Builder (grounded in modern-web-design, design-md, slop-detector)."""
    steps = [
        {
            "id": "site-brief-freeze",
            "mission": "Freeze the website brief and design requirements verbatim from in/brief.md.",
            "inputs": ["in/brief.md"],
            "outputs": ["out/frozen-brief.md"],
            "depends_on": [],
            **_pack(intake_freeze("out/frozen-brief.md", input_path="in/brief.md")),
        },
        {
            "id": "architecture-and-tokens",
            "mission": "Emit structured site pages, routes, and design tokens with verified acyclic page references.",
            "inputs": ["out/frozen-brief.md"],
            "outputs": ["out/site-architecture.json"],
            "depends_on": ["site-brief-freeze"],
            **_pack(structured_graph(
                "out/site-architecture.json",
                array_key="pages",
                id_key="id",
                refs_key="depends_on",
                item_required_keys=["id", "route", "title", "depends_on"],
                acyclic=True,
            )),
        },
        {
            "id": "page-build-and-lint",
            "mission": "Run 0-token lint_web_ui station on built HTML/CSS and record zero !important / broken-ref / alt-text defects.",
            "inputs": ["out/site-architecture.json"],
            "outputs": ["out/lint-report.json"],
            "depends_on": ["architecture-and-tokens"],
            **_pack(evidence_grounded(
                "out/lint-report.json",
                input_path="out/site-architecture.json",
                array_key="checked_pages",
                value_key="route",
                invariants={"station_id": "lint_web_ui", "tokens_used": 0, "passed": True},
            )),
        },
        {
            "id": "accessibility-and-ship-gate",
            "mission": "Emit final ship readiness decision with WCAG check, zero !important hacks, and auto_deploy=false.",
            "inputs": ["out/lint-report.json"],
            "outputs": ["out/ship-decision.json"],
            "depends_on": ["page-build-and-lint"],
            **_pack(release_authority(
                "out/ship-decision.json",
                invariants={"wcag_checked": True, "zero_important_hacks": True, "auto_deploy": False},
                required_keys=["summary", "checked_page_count"],
                type_map={"summary": "string", "checked_page_count": "integer"},
            )),
        },
    ]
    binding: dict[str, Any] = {
        "module_id": "web-site-builder",
        "library_id": library_id,
        "source_sha256": source_sha256,
        "intake_fields": WEB_SITE_INTAKE_FIELDS,
        "linter_stations": ["lint_web_ui"],
        "steps": steps,
    }
    if goldfish:
        binding["goldfish_exit_gate"] = True
        binding["goldfish_invariants"] = [
            "Zero !important CSS hacks in production stylesheets",
            "Every HTML page has viewport meta, alt attributes, and valid local links",
            "No automatic external deployment without explicit operator approval",
        ]
    return attach_provenance(binding)


def build_videogame_builder_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """0-gap Pathfinder binding for Wave 1 Videogame Builder (grounded in pixel-art, canvas-design, state-machine verify)."""
    steps = [
        {
            "id": "game-design-freeze",
            "mission": "Freeze the game pitch, core loop, and target runtime verbatim from in/game-pitch.md.",
            "inputs": ["in/game-pitch.md"],
            "outputs": ["out/frozen-pitch.md"],
            "depends_on": [],
            **_pack(intake_freeze("out/frozen-pitch.md", input_path="in/game-pitch.md")),
        },
        {
            "id": "core-loop-and-state",
            "mission": "Define game state machine where every next_states transition targets a declared state ID.",
            "inputs": ["out/frozen-pitch.md"],
            "outputs": ["out/state-machine.json"],
            "depends_on": ["game-design-freeze"],
            **_pack(structured_graph(
                "out/state-machine.json",
                array_key="states",
                id_key="id",
                refs_key="next_states",
                item_required_keys=["id", "next_states", "fixed_timestep_ms"],
                acyclic=False,
            )),
        },
        {
            "id": "level-and-balance-verify",
            "mission": "Emit deterministic level enemy-budget balance table verified by recomputing total_enemy_budget = sum(levels.enemy_budget).",
            "inputs": ["out/state-machine.json"],
            "outputs": ["out/balance-sheet.json"],
            "depends_on": ["core-loop-and-state"],
            "checks": [
                {
                    "path": "out/balance-sheet.json",
                    "kind": "json_recompute_check",
                    "expected": {
                        "op": "sum_field",
                        "array_key": "levels",
                        "field_key": "enemy_budget",
                        "result_key": "total_enemy_budget",
                        "tolerance": 0.01,
                    },
                }
            ],
            "constraints": [
                {
                    "id": "balance-required-keys",
                    "check": {
                        "path": "out/balance-sheet.json",
                        "kind": "json_required_keys",
                        "expected": ["seed", "levels", "total_enemy_budget"],
                    },
                },
                {
                    "id": "balance-level-schema",
                    "check": {
                        "path": "out/balance-sheet.json",
                        "kind": "json_array_item_keys",
                        "expected": {
                            "array_key": "levels",
                            "required_keys": ["id", "enemy_budget", "loot_budget"],
                            "min_items": 1,
                        },
                    },
                },
            ],
        },
        {
            "id": "playtest-and-release-gate",
            "mission": "Emit playtest verification summary confirming deterministic seed, zero softlocks, and auto_publish=false.",
            "inputs": ["out/balance-sheet.json"],
            "outputs": ["out/release-gate.json"],
            "depends_on": ["level-and-balance-verify"],
            **_pack(release_authority(
                "out/release-gate.json",
                invariants={"deterministic_seed_verified": True, "softlock_count": 0, "auto_publish": False},
                required_keys=["summary", "tested_levels"],
                type_map={"summary": "string", "tested_levels": "integer"},
            )),
        },
    ]
    binding: dict[str, Any] = {
        "module_id": "videogame-builder",
        "library_id": library_id,
        "source_sha256": source_sha256,
        "intake_fields": VIDEOGAME_INTAKE_FIELDS,
        "linter_stations": ["lint_web_ui"],
        "steps": steps,
    }
    if goldfish:
        binding["goldfish_exit_gate"] = True
        binding["goldfish_invariants"] = [
            "Every state transition targets a declared game state",
            "All balance metrics recompute cleanly within tolerance",
            "Zero softlocks and no automatic store publishing without operator approval",
        ]
    return attach_provenance(binding)
