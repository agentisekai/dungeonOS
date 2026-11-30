"""Dungeon Planner: inspect available rooms/modules and order a gated, acyclic graph to solve a task."""
from __future__ import annotations

from graphlib import CycleError, TopologicalSorter
import logging
import re
from typing import Any

from .decision_web import STAGES, _STAGE_INDEX
from .gate_packs import boundary_safety, evidence_grounded, intake_freeze, release_authority, structured_graph
from .linter_stations import LINTER_STATIONS
from .stations import list_stations

logger = logging.getLogger(__name__)

DUNGEON_PLANNER_INTAKE_FIELDS = [
    {
        "id": "planning_strategy",
        "type": "enum",
        "label": "Planning strategy",
        "description": "Prioritizes 0-token stations first, balanced SLM+frontier rooms, or red-team hardened graphs.",
        "required": True,
        "default": "station-first-minimal",
        "choices": ["station-first-minimal", "balanced-gated", "redteam-hardened"],
    },
    {
        "id": "max_rooms",
        "type": "integer",
        "label": "Maximum rooms in plan",
        "required": True,
        "default": 5,
        "minimum": 2,
        "maximum": 8,
    },
    {
        "id": "excluded_rooms",
        "type": "string",
        "label": "Optional excluded room IDs",
        "description": "Optional comma-separated room IDs to exclude from planning.",
        "required": False,
        "max_bytes": 400,
    },
]

DUNGEON_PLANNER_SKILL_MD = """---
name: dungeon-planner
disable-model-invocation: true
---
# Dungeon Planner

## 1. Task Intake
Freeze the user task, required stages, and constraints without inventing missing capabilities.

## 2. Catalog Match
Select candidate room_ids strictly from in/room-catalog.json and list any missing_capabilities explicitly.

## 3. Order Graph
Order selected rooms into an acyclic dependency graph respecting stage order and artifact producer->consumer edges.

## 4. Verify Plan
Emit the final executable plan with auto_execute_plan=false, zero_hallucinated_rooms=true, and deterministic gate packs.
"""

_STAGE_KEYWORDS = {
    "INTAKE": ("intake", "freeze", "scope", "parse", "capture", "copy", "gather"),
    "RETRIEVE": ("research", "crawl", "scrape", "librarian", "scout", "search", "analyst", "find"),
    "PLAN": ("plan", "design", "architect", "ticket", "slice", "blocker", "route", "map"),
    "BUILD": ("build", "write", "draft", "css", "html", "code", "patch", "game", "site", "spec"),
    "GUARD": ("audit", "verify", "security", "slop", "lint", "safety", "check", "vet", "review", "test"),
    "DELIVER": ("report", "brief", "deliver", "resume", "handoff", "summary", "verdict", "blueprint"),
}


def _infer_stage(room_id: str, text: str) -> str:
    blob = f"{room_id} {text}".lower()
    for stage, words in _STAGE_KEYWORDS.items():
        if any(w in blob for w in words):
            return stage
    return "BUILD"


def _default_gate_pack(stage: str) -> str:
    return {
        "INTAKE": "intake_freeze",
        "RETRIEVE": "evidence_grounded",
        "PLAN": "structured_graph",
        "BUILD": "boundary_safety",
        "GUARD": "boundary_safety",
        "DELIVER": "release_authority",
        "RETRO": "release_authority",
    }.get(stage, "boundary_safety")


def catalog_available_rooms(service: Any = None, *, extra_rooms: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """Collect a deduplicated, bounded catalog of real rooms from stations, configured modules, and extra specs."""
    by_id: dict[str, dict[str, Any]] = {}
    for st in list_stations():
        # Need to know: a script room bound to one module's own files is no use to a plan for other work.
        # Listing them also pushed this list over the size the planner's reviewer can read (2026-11-28).
        if st.get("internal_to"):
            continue
        rid = st["station_id"]
        stage = _infer_stage(rid, st.get("description", ""))
        by_id[rid] = {
            "room_id": rid,
            "source": "station",
            "cost_tier": "station",
            "stage": stage,
            "description": str(st.get("description", ""))[:200],
            "inputs": list(st.get("required_inputs") or []),
            "outputs": [st["default_output"]] if st.get("default_output") else [],
            "gate_pack": _default_gate_pack(stage),
        }
    if service is not None:
        for mod_name, binding in (service.config.get("pathfinder_original_skills") or {}).items():
            for step in binding.get("steps") or []:
                rid = f"{mod_name}/{step['id']}"
                stage = _infer_stage(step["id"], step.get("mission", ""))
                by_id[rid] = {
                    "room_id": rid,
                    "source": f"module:{mod_name}",
                    "cost_tier": "slm",
                    "stage": stage,
                    "description": str(step.get("mission", ""))[:200],
                    "inputs": list(step.get("inputs") or []),
                    "outputs": list(step.get("outputs") or []),
                    "gate_pack": _default_gate_pack(stage),
                }
    for row in extra_rooms:
        rid = row["room_id"]
        stage = row.get("stage") if row.get("stage") in _STAGE_INDEX else _infer_stage(rid, row.get("description", ""))
        by_id[rid] = {
            "room_id": rid,
            "source": row.get("source", "catalog"),
            "cost_tier": row.get("cost_tier", "slm"),
            "stage": stage,
            "description": str(row.get("description", ""))[:200],
            "inputs": list(row.get("inputs") or []),
            "outputs": list(row.get("outputs") or []),
            "gate_pack": row.get("gate_pack") or _default_gate_pack(stage),
        }
    for station_id, meta in LINTER_STATIONS.items():
        if station_id not in by_id:
            by_id[station_id] = {
                "room_id": station_id,
                "source": "linter_station",
                "cost_tier": "station",
                "stage": meta["stage"],
                "description": meta["description"],
                "inputs": [],
                "outputs": [f"out/{station_id}.json"],
                "gate_pack": "evidence_grounded",
            }
    return sorted(by_id.values(), key=lambda r: (_STAGE_INDEX.get(r["stage"], 9), r["room_id"]))


def _call_reranker(reranker, task, candidates):
    try:
        return reranker(task, [dict(row) for row in candidates]), None
    except Exception as exc:
        logger.warning("System 1 reranker failed; using deterministic order", exc_info=True)
        return None, f"reranker_error:{type(exc).__name__}"


def _valid_proposed_ids(proposal, candidates):
    return list(dict.fromkeys(room_id for room_id in proposal if room_id in candidates))


def rerank_ready_frontier(
    goal: str,
    ready_steps: list[dict[str, Any]],
    *,
    reranker_fn: Any = None,
    mode: str = "shadow",
) -> dict[str, Any]:
    """Order already-dependency-satisfied Pathfinder frontier steps with optional System 1 reranking.

    Hard invariants:
    - Never bypasses unsatisfied dependencies (operates strictly on ready_steps).
    - Never injects unknown step IDs; invalid/failing reranker falls back deterministically.
    """
    if mode not in ("shadow", "active"):
        raise ValueError("mode must be 'shadow' or 'active'")
    det_ids = [str(s["id"]) for s in ready_steps]
    by_id = {str(s["id"]): s for s in ready_steps}
    if not ready_steps or reranker_fn is None:
        return {
            "mode": mode,
            "active_source": "deterministic",
            "ordered_ids": det_ids,
            "ordered_steps": list(ready_steps),
            "system1_proposed_ids": None,
            "shadow_agreement": None,
            "fallback_reason": "no_reranker" if reranker_fn is None else "empty_frontier",
        }
    raw, fallback_reason = _call_reranker(reranker_fn, goal, ready_steps)
    proposed = None
    if fallback_reason is None:
        if isinstance(raw, list) and raw and all(isinstance(room_id, str) for room_id in raw):
            valid = _valid_proposed_ids(raw, by_id)
            proposed = list(dict.fromkeys([*valid, *det_ids]))
        else:
            fallback_reason = "invalid_reranker_output"

    agreement = (proposed == det_ids) if proposed is not None else False
    use_s1 = mode == "active" and proposed is not None
    final_ids = proposed if use_s1 else det_ids
    return {
        "mode": mode,
        "active_source": "system1_local" if use_s1 else "deterministic_fallback" if fallback_reason else "deterministic_shadow",
        "ordered_ids": final_ids,
        "ordered_steps": [by_id[i] for i in final_ids],
        "system1_proposed_ids": proposed,
        "shadow_agreement": agreement,
        "fallback_reason": fallback_reason,
    }


def _keep_plan_guards(proposed, deterministic, cap):
    guards = [room["room_id"] for room in deterministic if room.get("stage") == "GUARD"]
    for guard in guards:
        if guard in proposed:
            continue
        if len(proposed) < cap:
            proposed.append(guard)
            continue
        # Replace the last optional room so an earlier guard stays selected.
        replace_at = next(index for index in reversed(range(cap)) if proposed[index] not in guards)
        proposed[replace_at] = guard


def _rerank_plan(task, deterministic, pool, reranker, mode, cap, preserve_guards):
    telemetry = {
        "mode": mode,
        "active_source": "deterministic",
        "system1_proposed_ids": None,
        "shadow_agreement": None,
        "guard_preserved": True,
        "fallback_reason": None,
    }
    if reranker is None or not pool:
        return deterministic, telemetry

    raw, reason = _call_reranker(reranker, task, pool)
    pool_by_id = {room["room_id"]: room for room in pool}
    if reason is None:
        if isinstance(raw, list) and all(isinstance(room_id, str) for room_id in raw):
            proposed = _valid_proposed_ids(raw, pool_by_id)[:cap]
            if not proposed:
                reason = "no_valid_candidate_ids"
        else:
            reason = "invalid_reranker_output"
    if reason is not None:
        telemetry.update(active_source="deterministic_fallback", fallback_reason=reason)
        return deterministic, telemetry

    if preserve_guards:
        _keep_plan_guards(proposed, deterministic, cap)
    telemetry.update(
        system1_proposed_ids=proposed,
        shadow_agreement=set(proposed) == {room["room_id"] for room in deterministic},
    )
    if mode == "active":
        telemetry["active_source"] = "system1_local"
        return [pool_by_id[room_id] for room_id in proposed], telemetry
    telemetry["active_source"] = "deterministic_shadow"
    return deterministic, telemetry


def plan_dungeon_for_task(
    task: str,
    catalog: list[dict[str, Any]],
    *,
    max_rooms: int = 5,
    prefer_stations: bool = True,
    excluded_ids: set[str] | None = None,
    system1_reranker: Any = None,
    rerank_mode: str = "shadow",
    preserve_guards: bool = True,
) -> dict[str, Any]:
    """Select and topologically order rooms from catalog to solve task; flag missing capabilities honestly."""
    terms = set(re.findall(r"[a-z0-9_-]{3,}", task.lower()))
    if not terms:
        raise ValueError("Task description must contain meaningful keywords")
    excluded = excluded_ids or set()
    scored = []
    for entry in catalog:
        rid = entry["room_id"]
        if rid in excluded:
            continue
        blob = f"{rid} {entry.get('description', '')} {entry.get('stage', '')}".lower()
        hits = sum(2 for t in terms if t in rid.lower()) + sum(1 for t in terms if t in blob)
        if hits <= 0:
            continue
        station_bonus = 1 if (prefer_stations and entry.get("cost_tier") == "station") else 0
        scored.append((hits + station_bonus, _STAGE_INDEX.get(entry["stage"], 3), entry))

    if rerank_mode not in ("shadow", "active"):
        raise ValueError("rerank_mode must be 'shadow' or 'active'")
    cap = max(1, min(max_rooms, 8))
    scored.sort(key=lambda item: (-item[0], item[1], item[2]["room_id"]))
    det_chosen = [item[2] for item in scored[:cap]]
    pool = [item[2] for item in scored[: max(cap * 2, cap)]]
    chosen, s1_telemetry = _rerank_plan(
        task, det_chosen, pool, system1_reranker, rerank_mode, cap, preserve_guards,
    )

    chosen.sort(key=lambda r: (_STAGE_INDEX.get(r["stage"], 3), r["room_id"]))

    # Chain dependencies strictly forward by stage so graph is guaranteed acyclic
    ordered_rooms = []
    prev_id = None
    graph = {}
    for entry in chosen:
        deps = [prev_id] if prev_id is not None else []
        ordered_rooms.append({
            "id": entry["room_id"],
            "stage": entry["stage"],
            "cost_tier": entry["cost_tier"],
            "depends_on": deps,
            "outputs": entry["outputs"] or [f"out/{entry['room_id'].replace('/', '-')}.json"],
            "gate_pack": entry["gate_pack"],
        })
        graph[entry["room_id"]] = deps
        prev_id = entry["room_id"]

    # Verify acyclicity explicitly
    try:
        topo_order = list(TopologicalSorter(graph).static_order())
    except CycleError:
        raise ValueError("Planned room graph has a dependency cycle") from None

    covered_stages = {r["stage"] for r in ordered_rooms}
    missing = []
    if not ordered_rooms:
        missing.append("No matching rooms in catalog; run find-and-convert-skill for this domain")
    else:
        for must in ("INTAKE", "GUARD", "DELIVER"):
            if must not in covered_stages:
                missing.append(f"Missing {must} stage room for this task")

    return {
        "task": task,
        "room_count": len(ordered_rooms),
        "execution_order": topo_order,
        "rooms": ordered_rooms,
        "missing_capabilities": missing,
        "zero_hallucinated_rooms": True,
        "auto_execute_plan": False,
        "system1_rerank": s1_telemetry,
    }


def build_dungeon_planner_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """Return a zero-gap, Gate-Pack-backed Pathfinder frontier binding for the dungeon-planner module."""
    in_chk, in_con = intake_freeze(
        "out/task-intake.json",
        required_keys=["task", "required_stages", "constraints"],
        forbidden_keys=["invented_rooms", "auto_execute"],
    )
    mt_chk, mt_con = evidence_grounded(
        "out/catalog-match.json",
        input_path="in/room-catalog.json",
        array_key="selected_rooms", value_key="room_id",
        invariants={"zero_hallucinated_rooms": True},
    )
    og_chk, og_con = structured_graph(
        "out/ordered-graph.json",
        array_key="rooms", id_key="id", refs_key="depends_on",
        item_required_keys=["id", "stage", "depends_on", "gate_pack"],
        item_forbidden_keys=["unapproved_tool"],
        min_items=2, acyclic=True,
    )
    vp_chk, vp_con = release_authority(
        "out/dungeon-plan.json",
        invariants={"auto_execute_plan": False, "zero_hallucinated_rooms": True},
        required_keys=["task", "room_count", "rooms", "missing_capabilities", "auto_execute_plan", "zero_hallucinated_rooms"],
        type_map={"room_count": "integer", "auto_execute_plan": "boolean", "zero_hallucinated_rooms": "boolean"},
    )
    return {
        "library_id": library_id,
        "source_sha256": source_sha256,
        "mission": "Inspect the available room catalog and order a gated, acyclic dungeon plan for the submitted task without auto-executing.",
        "model": "local-worker",
        "planner": "local-reviewer",
        "goldfish_exit_gate": goldfish,
        "goldfish_invariants": ["Select only rooms present in in/room-catalog.json; never auto-execute the planned dungeon."],
        "inputs": {"in/task-brief.md": None, "in/room-catalog.json": None, "in/planner-options.json": None},
        "outputs": ["out/dungeon-plan.json"],
        "checks": vp_chk,
        "resources": {},
        "steps": [
            {"id": "task-intake", "source_heading": "1. Task Intake",
             "mission": "Freeze in/task-brief.md into out/task-intake.json with keys task, required_stages, constraints.",
             "inputs": ["in/task-brief.md"], "depends_on": [], "outputs": ["out/task-intake.json"],
             "checks": in_chk, "constraints": in_con},
            {"id": "catalog-match", "source_heading": "2. Catalog Match",
             "mission": "Match rooms strictly from in/room-catalog.json into out/catalog-match.json with selected_rooms ([{room_id, stage}]), missing_capabilities, and zero_hallucinated_rooms=true.",
             "inputs": ["in/room-catalog.json", "out/task-intake.json", "in/planner-options.json"], "depends_on": ["task-intake"],
             "outputs": ["out/catalog-match.json"], "checks": mt_chk, "constraints": mt_con},
            {"id": "order-graph", "source_heading": "3. Order Graph",
             "mission": "Order selected rooms into an acyclic graph in out/ordered-graph.json with key rooms ([{id, stage, depends_on, gate_pack}]).",
             "inputs": ["out/catalog-match.json", "in/planner-options.json"], "depends_on": ["catalog-match"],
             "outputs": ["out/ordered-graph.json"], "checks": og_chk, "constraints": og_con},
            {"id": "verify-plan", "source_heading": "4. Verify Plan",
             "mission": "Emit out/dungeon-plan.json with task, room_count (integer), rooms, missing_capabilities, auto_execute_plan=false, zero_hallucinated_rooms=true.",
             "inputs": ["out/task-intake.json", "out/catalog-match.json", "out/ordered-graph.json"], "depends_on": ["order-graph"],
             "outputs": ["out/dungeon-plan.json"], "checks": vp_chk, "constraints": vp_con,
             "goldfish_preflight": goldfish},
        ],
    }
