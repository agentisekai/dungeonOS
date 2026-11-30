"""Ever-Branching Decision Web, Skill Progressions & System 1 Goal Directions.

Recategorizes ECC rooms, deterministic offline stations, gated sub-dungeons, saved
boards, and CapabilityLibrary skills into 7 typed stages with forward transition
resolution (`next_logical_rooms`), Laplace-smoothed traffic weights, and constrained
"Google Maps" route finding (`find_goal_directions`).
"""

from __future__ import annotations

import hashlib
import heapq
import json
import math
import re
from typing import Any

from .library import project_source_allowed
from .stations import list_stations
from .topologies import ECC_ROOM_CATALOG

STAGES: tuple[str, ...] = ("INTAKE", "RETRIEVE", "PLAN", "BUILD", "GUARD", "DELIVER", "RETRO")
_STAGE_INDEX: dict[str, int] = {s: idx for idx, s in enumerate(STAGES)}

_STAGE_CONTRACTS: dict[str, tuple[str, str]] = {
    "INTAKE": ("raw_prompt", "scoped_spec"),
    "RETRIEVE": ("knowledge_gap", "verified_brief"),
    "PLAN": ("scoped_spec", "execution_plan"),
    "BUILD": ("execution_plan", "artifact_delta"),
    "GUARD": ("artifact_delta", "verified_guard"),
    "DELIVER": ("verified_guard", "release_report"),
    "RETRO": ("release_report", "gate_template"),
}

_MASTERY_BONUS: dict[str, float] = {
    "T3_HIGHWAY": -0.35,
    "T2_GATED_PROVEN": -0.20,
    "T1_VERIFIED": -0.10,
    "T0_SCOUT": 0.0,
}

_KIND_PRIORS: dict[str, tuple[float, float]] = {
    "station": (4.0, 0.5),
    "subdungeon": (3.0, 1.0),
    "model": (2.0, 1.5),
    "skill": (1.8, 1.8),
}

RERANK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "selected_route_id": {"type": "string"},
        "rationale": {"type": "string"},
    },
    "required": ["selected_route_id", "rationale"],
    "additionalProperties": False,
}

_STAGE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("INTAKE", ("intake", "triage", "scope", "classify", "grill", "onboarding")),
    ("RETRIEVE", ("research", "librarian", "search", "lookup", "chronicler", "memory", "library")),
    ("PLAN", ("plan", "architect", "design", "spec", "decompose", "topo")),
    ("GUARD", ("guard", "security", "audit", "verify", "test", "shield", "permit", "diff")),
    ("DELIVER", ("review", "report", "memo", "summarize", "merge", "deliver")),
    ("RETRO", ("retro", "learn", "conversion", "postmortem", "crystallize")),
)

_ECC_STAGE_MAP: dict[str, str] = {
    "R1": "INTAKE",
    "R2": "RETRIEVE",
    "R3": "PLAN",
    "R4": "BUILD",
    "R5": "BUILD",
    "R6": "GUARD",
    "R7": "GUARD",
    "R8": "DELIVER",
    "R9": "RETRO",
}

_STATION_STAGE_MAP: dict[str, tuple[str, str, str]] = {
    "scope-guard": ("GUARD", "artifact_delta", "verified_guard"),
    "security-shield": ("GUARD", "artifact_delta", "verified_guard"),
    "json-filter-sort": ("BUILD", "scoped_spec", "artifact_delta"),
}

from importlib.util import find_spec as _find_spec

if _find_spec(__package__ + '.private_stations') is not None:
    from .private_stations import PRIVATE_DECISION_ROLES
    _STATION_STAGE_MAP.update(PRIVATE_DECISION_ROLES)


def _terms(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{2,}", str(text or "").lower()) if t not in {"the", "and", "for", "with"}}


def _classify_stage(text: str, default: str = "BUILD") -> str:
    low = str(text or "").lower()
    for stage, kws in _STAGE_KEYWORDS:
        if any(k in low for k in kws):
            return stage
    return default


def _prog_index(service: Any) -> dict[str, dict[str, Any]]:
    telemetry = service.conversions.path_telemetry_summary(limit=200)
    return {p["node_id"]: p for p in telemetry.get("progressions", [])}


def _edge_index(service: Any) -> dict[tuple[str, str, str], dict[str, Any]]:
    telemetry = service.conversions.path_telemetry_summary(limit=300)
    out: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in telemetry.get("edges", []):
        out[(row["from_node"], row["to_node"], row["outcome"])] = row
    return out


def _attach_progression(node: dict[str, Any], prog_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    prog = prog_map.get(node["node_id"])
    default_tier = "T2_GATED_PROVEN" if node["kind"] == "station" else "T0_SCOUT"
    node["mastery_tier"] = prog["mastery_tier"] if prog else default_tier
    node["xp"] = prog["xp"] if prog else 0
    node["clears"] = prog["clears"] if prog else 0
    node["attempts"] = prog["attempts"] if prog else 0
    node["rollbacks"] = prog["rollbacks"] if prog else 0
    node["streak"] = prog["streak"] if prog else 0
    return node


def _collect_nodes(service: Any, *, max_catalog_skills: int = 60) -> dict[str, dict[str, Any]]:
    prog_map = _prog_index(service)
    nodes: dict[str, dict[str, Any]] = {}

    for rid, cfg in ECC_ROOM_CATALOG.items():
        prefix = rid.split("_", 1)[0]
        stage = _ECC_STAGE_MAP.get(prefix, _classify_stage(f"{rid} {cfg.get('purpose', '')}"))
        consumes, produces = _STAGE_CONTRACTS[stage]
        nodes[rid] = _attach_progression({
            "node_id": rid,
            "label": str(cfg.get("title") or rid),
            "stage": stage,
            "kind": "station" if cfg.get("station_id") else "model",
            "station_id": cfg.get("station_id"),
            "consumes_state": consumes,
            "produces_state": produces,
            "outputs": [o if str(o).startswith("out/") else f"out/{str(o).lstrip('/')}" for o in (cfg.get("outputs") or [f"out/{rid.lower()}.txt"])],
            "mission": str(cfg.get("purpose") or rid),
            "exit_gate": str(cfg.get("exit_gate") or "declarative gate"),
            "installed": False,
            "tools_granted": [],
        }, prog_map)

    for st in list_stations():
        sid = st["station_id"]
        nid = f"station:{sid}"
        stage, consumes, produces = _STATION_STAGE_MAP.get(sid, ("GUARD", "artifact_delta", "verified_guard"))
        nodes[nid] = _attach_progression({
            "node_id": nid,
            "label": st["label"],
            "stage": stage,
            "kind": "station",
            "station_id": sid,
            "consumes_state": consumes,
            "produces_state": produces,
            "outputs": [st["default_output"]],
            "mission": st["description"],
            "exit_gate": f"Offline deterministic station {sid}",
            "installed": False,
            "tools_granted": [],
        }, prog_map)

    for nid, label, consumes, produces, mission in (
        ("SUB_librarian", "Librarian Sub-Dungeon (Local)", "knowledge_gap", "local_reference", "Run L1->L3 local lookup across notes, fixes, stations, and catalog."),
        ("SUB_researcher", "Researcher Sub-Dungeon (Gated)", "knowledge_gap", "external_brief", "Run Q1->Q4 allowlisted bounded external/staged lookup."),
    ):
        nodes[nid] = _attach_progression({
            "node_id": nid,
            "label": label,
            "stage": "RETRIEVE",
            "kind": "subdungeon",
            "station_id": None,
            "consumes_state": consumes,
            "produces_state": produces,
            "outputs": ["out/brief.md"],
            "mission": mission,
            "exit_gate": "Writes cited markdown brief into checkpoint_dir",
            "installed": False,
            "tools_granted": [],
        }, prog_map)

    for bmeta in service.dungeon_map.list_boards().get("boards", [])[:12]:
        try:
            board = service.dungeon_map.read_board(bmeta["board_id"])
        except (ValueError, OSError):
            continue
        for room in board.get("rooms") or []:
            rid = str(room.get("id") or "").strip()
            if not rid or rid in nodes:
                continue
            stage = _classify_stage(f"{rid} {room.get('label', '')} {room.get('skill', '')}")
            consumes, produces = _STAGE_CONTRACTS[stage]
            nodes[rid] = _attach_progression({
                "node_id": rid,
                "label": str(room.get("label") or rid),
                "stage": stage,
                "kind": "station" if room.get("station_id") else "model",
                "station_id": room.get("station_id"),
                "consumes_state": consumes,
                "produces_state": produces,
                "outputs": [str(o) for o in (room.get("outputs") or [f"out/{rid.lower()}.txt"])],
                "mission": str(room.get("mission") or room.get("exit_gate") or rid),
                "exit_gate": str(room.get("exit_gate") or "declarative gate"),
                "installed": False,
                "tools_granted": [],
            }, prog_map)

    added_skills = 0
    for item in service.library.entries():
        if item.get("kind") != "skill" or not project_source_allowed(item):
            continue
        if max_catalog_skills and added_skills >= max_catalog_skills:
            break
        nid = f"skill:{item['name']}"
        if nid in nodes:
            continue
        stage = _classify_stage(f"{item['name']} {item.get('description', '')}")
        consumes, produces = _STAGE_CONTRACTS[stage]
        nodes[nid] = _attach_progression({
            "node_id": nid,
            "label": item["name"],
            "stage": stage,
            "kind": "skill",
            "station_id": None,
            "catalog_id": item["id"],
            "consumes_state": consumes,
            "produces_state": produces,
            "outputs": [f"out/{re.sub(r'[^a-z0-9]+', '_', item['name'].lower()).strip('_') or 'skill'}.md"],
            "mission": str(item.get("description") or item["name"])[:240],
            "exit_gate": "Inert skill reference (human checks required before admission)",
            "installed": False,
            "tools_granted": [],
        }, prog_map)
        added_skills += 1
    return nodes


def _score_edge(
    from_id: str,
    target_node: dict[str, Any],
    edge_stats: dict[str, Any] | None,
    goal_terms: set[str],
    source_tag: str,
) -> dict[str, Any]:
    alpha, beta = _KIND_PRIORS.get(target_node["kind"], (2.0, 1.5))
    attempts = int((edge_stats or {}).get("attempts", 0))
    passes = int((edge_stats or {}).get("passes", 0))
    rollbacks = int((edge_stats or {}).get("rollbacks", 0))
    p_pass = max(0.05, min(0.99, (passes + alpha) / (attempts + alpha + beta)))

    overlap = len(goal_terms & _terms(f"{target_node['node_id']} {target_node['label']} {target_node['mission']} {(edge_stats or {}).get('goal_tags', '')}"))
    mastery_adj = _MASTERY_BONUS.get(target_node.get("mastery_tier", "T0_SCOUT"), 0.0)
    rollback_pen = 0.65 * (rollbacks / max(1, attempts)) if attempts else 0.0
    relevance_adj = -0.18 * min(4, overlap)
    cost = round(max(0.05, -math.log(p_pass) + rollback_pen + mastery_adj + relevance_adj), 4)

    return {
        "from_node": from_id,
        "to_node": target_node["node_id"],
        "to_label": target_node["label"],
        "to_stage": target_node["stage"],
        "to_kind": target_node["kind"],
        "mastery_tier": target_node["mastery_tier"],
        "source": source_tag,
        "attempts": attempts,
        "passes": passes,
        "rollbacks": rollbacks,
        "p_pass": round(p_pass, 4),
        "cost": cost,
        "goal_overlap": overlap,
    }


def _collect_static_board_edges(service: Any) -> list[tuple[str, str]]:
    edges: list[tuple[str, str]] = []
    for bmeta in service.dungeon_map.list_boards().get("boards", [])[:12]:
        try:
            board = service.dungeon_map.read_board(bmeta["board_id"])
        except (ValueError, OSError):
            continue
        for room in board.get("rooms") or []:
            rid = str(room.get("id") or "").strip()
            for dep in room.get("depends_on") or []:
                src = str(dep).split(".", 1)[0].strip()
                if src and rid and src != rid:
                    edges.append((src, rid))
    return edges


def _core_pass_edges(
    node_id: str,
    nodes: dict[str, dict[str, Any]],
    edge_stats_map: dict[tuple[str, str, str], dict[str, Any]],
    board_edges: list[tuple[str, str]],
    goal_terms: set[str],
    *,
    include_skills: bool = True,
) -> list[dict[str, Any]]:
    candidates: dict[str, str] = {}

    if node_id == "START":
        for nid, cfg in nodes.items():
            if cfg["stage"] in ("INTAKE", "RETRIEVE", "PLAN") and (include_skills or cfg["kind"] != "skill"):
                candidates[nid] = "entry_stage"
        for (src, dst, outcome), _row in edge_stats_map.items():
            if src == "START" and outcome == "pass" and dst in nodes:
                candidates[dst] = "reinforced_edge"
    else:
        src_node = nodes.get(node_id)
        if src_node is not None:
            src_idx = _STAGE_INDEX[src_node["stage"]]
            for (src, dst, outcome), _row in edge_stats_map.items():
                if src == node_id and outcome == "pass" and dst in nodes:
                    candidates[dst] = "reinforced_edge"
            for src, dst in board_edges:
                if src == node_id and dst in nodes:
                    candidates.setdefault(dst, "board_topology")
            for rid, cfg in ECC_ROOM_CATALOG.items():
                for slot in cfg.get("input_slots", {}).values():
                    if slot.get("default_from") == node_id and rid in nodes:
                        candidates.setdefault(rid, "ecc_contract")
            for nid, cfg in nodes.items():
                if nid == node_id or (not include_skills and cfg["kind"] == "skill"):
                    continue
                dst_idx = _STAGE_INDEX[cfg["stage"]]
                if src_node["produces_state"] == cfg["consumes_state"] or dst_idx in (src_idx + 1, src_idx + 2):
                    candidates.setdefault(nid, "typed_stage_flow")

    scored = [
        _score_edge(node_id, nodes[dst], edge_stats_map.get((node_id, dst, "pass")), goal_terms, tag)
        for dst, tag in candidates.items()
    ]
    scored.sort(key=lambda e: (e["cost"], -e["p_pass"], e["to_node"]))
    return scored


def build_decision_web(service: Any) -> dict[str, Any]:
    """Return the typed 7-stage Decision Web graph enriched with live traffic & mastery."""
    nodes = _collect_nodes(service, max_catalog_skills=60)
    edge_stats = _edge_index(service)
    board_edges = _collect_static_board_edges(service)
    telemetry = service.conversions.path_telemetry_summary(limit=100)

    all_edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for nid in ["START", *nodes.keys()]:
        for edge in _core_pass_edges(nid, nodes, edge_stats, board_edges, set(), include_skills=False)[:6]:
            pair = (edge["from_node"], edge["to_node"])
            if pair not in seen:
                seen.add(pair)
                all_edges.append(edge)

    stage_counts: dict[str, int] = {s: 0 for s in STAGES}
    for cfg in nodes.values():
        stage_counts[cfg["stage"]] = stage_counts.get(cfg["stage"], 0) + 1

    return {
        "stages": list(STAGES),
        "stage_counts": stage_counts,
        "node_count": len(nodes),
        "edge_count": len(all_edges),
        "nodes": list(nodes.values()),
        "edges": all_edges,
        "progressions": telemetry.get("progressions", []),
        "total_path_runs": telemetry.get("total_path_runs", 0),
        "total_reinforced_edges": telemetry.get("total_edges", 0),
    }


def next_logical_rooms(
    service: Any,
    node_id: str,
    *,
    outcome: str = "pass",
    goal: str = "",
    limit: int = 8,
) -> dict[str, Any]:
    """Return the next logical branching rooms from node_id given pass or fail outcome."""
    clean_outcome = str(outcome or "pass").strip().lower()
    if clean_outcome not in ("pass", "fail"):
        raise ValueError("outcome must be 'pass' or 'fail'")
    clean_limit = max(1, min(int(limit), 20))
    nodes = _collect_nodes(service, max_catalog_skills=60)
    edge_stats = _edge_index(service)
    goal_terms = _terms(goal)

    if clean_outcome == "fail":
        recovery_ids = ["SUB_librarian", "SUB_researcher", "R6_scope_guard", "R7_security_shield"]
        for (src, dst, out), _row in edge_stats.items():
            if src == node_id and out == "fail" and dst in nodes and dst not in recovery_ids:
                recovery_ids.append(dst)
        branches = [
            _score_edge(node_id, nodes[rid], edge_stats.get((node_id, rid, "fail")), goal_terms, "rollback_recovery")
            for rid in recovery_ids
            if rid in nodes
        ]
        branches.sort(key=lambda e: (e["cost"], -e["p_pass"]))
        return {"from_node": node_id, "outcome": "fail", "branches": branches[:clean_limit]}

    board_edges = _collect_static_board_edges(service)
    branches = _core_pass_edges(node_id, nodes, edge_stats, board_edges, goal_terms, include_skills=True)
    return {"from_node": node_id, "outcome": "pass", "branches": branches[:clean_limit]}


def _dijkstra_route(
    start_node: str,
    nodes: dict[str, dict[str, Any]],
    edge_stats: dict[tuple[str, str, str], dict[str, Any]],
    board_edges: list[tuple[str, str]],
    goal_terms: set[str],
    *,
    require_guard: bool = False,
) -> tuple[list[str], list[dict[str, Any]], float] | None:
    # State = (node_id, has_guard)
    pq: list[tuple[float, str, bool, list[str], list[dict[str, Any]]]] = [(0.0, start_node, False, [], [])]
    best: dict[tuple[str, bool], float] = {(start_node, False): 0.0}

    while pq:
        cost, cur, has_guard, path_nodes, path_edges = heapq.heappop(pq)
        if cur != start_node and cur in nodes:
            stage = nodes[cur]["stage"]
            done_guard = has_guard or (stage == "GUARD")
            if stage in ("DELIVER", "RETRO") and (not require_guard or done_guard):
                return path_nodes, path_edges, round(cost, 4)
            if len(path_nodes) >= 5:
                continue

        neighbors = _core_pass_edges(cur, nodes, edge_stats, board_edges, goal_terms, include_skills=False)
        for edge in neighbors[:8]:
            nxt = edge["to_node"]
            if nxt in path_nodes:
                continue
            nxt_guard = has_guard or (nodes[nxt]["stage"] == "GUARD")
            new_cost = cost + edge["cost"]
            key = (nxt, nxt_guard)
            if new_cost < best.get(key, 1e9):
                best[key] = new_cost
                heapq.heappush(pq, (new_cost, nxt, nxt_guard, [*path_nodes, nxt], [*path_edges, edge]))
    return None


def _summarize_route(
    route_id: str,
    label: str,
    path_nodes: list[str],
    edges: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
    recommended_runner: str,
) -> dict[str, Any]:
    total_cost = round(sum(e["cost"] for e in edges), 4)
    p_pass = 1.0
    for e in edges:
        p_pass *= e["p_pass"]
    reinforced = sum(1 for e in edges if e["attempts"] > 0)
    return {
        "route_id": route_id,
        "label": label,
        "recommended_runner": recommended_runner,
        "nodes": path_nodes,
        "steps": [
            {
                "node_id": nid,
                "label": nodes[nid]["label"],
                "stage": nodes[nid]["stage"],
                "kind": nodes[nid]["kind"],
                "mastery_tier": nodes[nid]["mastery_tier"],
            }
            for nid in path_nodes
        ],
        "edges": edges,
        "total_cost": total_cost,
        "estimated_pass_prob": round(p_pass, 4),
        "reinforced_edge_count": reinforced,
    }


def _build_scout_route(
    start_node: str,
    nodes: dict[str, dict[str, Any]],
    edge_stats: dict[tuple[str, str, str], dict[str, Any]],
    goal_terms: set[str],
) -> dict[str, Any]:
    skill_candidates = [
        cfg for cfg in nodes.values() if cfg["kind"] in ("skill", "model") and cfg["stage"] in ("PLAN", "BUILD")
    ]
    skill_candidates.sort(
        key=lambda c: (-len(goal_terms & _terms(f"{c['label']} {c['mission']}")), c["node_id"])
    )
    mid_id = skill_candidates[0]["node_id"] if skill_candidates else "R5_code_surgeon"
    guard_id = "station:scope-guard" if "station:scope-guard" in nodes else "R6_scope_guard"
    end_id = "R8_diff_review" if "R8_diff_review" in nodes else next(
        (nid for nid, c in nodes.items() if c["stage"] == "DELIVER"), guard_id
    )
    seq = [nid for nid in dict.fromkeys(["SUB_librarian", mid_id, guard_id, end_id]) if nid in nodes]
    edges: list[dict[str, Any]] = []
    prev = start_node
    for nid in seq:
        edges.append(_score_edge(prev, nodes[nid], edge_stats.get((prev, nid, "pass")), goal_terms, "scout_discovery"))
        prev = nid
    return _summarize_route("scout_novel", "Scout / Novel Discovery Route (Pathfinder)", seq, edges, nodes, "pathfinder")


def _rerank_with_system1(service: Any, goal: str, routes: list[dict[str, Any]]) -> tuple[str, str, str]:
    valid_ids = {r["route_id"] for r in routes}
    alias = service.config.get("designer_model", service.config.get("default_model", "local-reviewer"))
    compact = [
        {
            "route_id": r["route_id"],
            "label": r["label"],
            "nodes": r["nodes"],
            "total_cost": r["total_cost"],
            "estimated_pass_prob": r["estimated_pass_prob"],
            "reinforced_edge_count": r["reinforced_edge_count"],
        }
        for r in routes
    ]
    prompt = json.dumps({"role": "system1_route_reranker", "goal": goal[:800], "candidate_routes": compact})
    try:
        ev = service.models.generate(alias, "room-reviewer", prompt, response_schema=RERANK_SCHEMA)
        parsed = json.loads(str(ev.get("text") or "{}"))
        picked = str(parsed.get("selected_route_id") or "").strip()
        if picked in valid_ids:
            return picked, "system1_local", str(parsed.get("rationale") or "Selected by System 1 reranker.")[:300]
    except (ValueError, KeyError, OSError, RuntimeError, TypeError):
        pass
    return routes[0]["route_id"], "deterministic_fallback", "System 1 returned no valid override; kept lowest-cost deterministic route."


def find_goal_directions(
    service: Any,
    goal: str,
    *,
    start_node: str = "START",
    use_system1_rerank: bool = False,
) -> dict[str, Any]:
    """Compute probabilistic 'Google Maps' candidate routes from start_node toward goal."""
    clean_goal = str(goal or "").strip()
    if not clean_goal or len(clean_goal.encode("utf-8")) > 4096:
        raise ValueError("Goal must contain 1-4096 bytes")

    nodes = _collect_nodes(service, max_catalog_skills=60)
    edge_stats = _edge_index(service)
    board_edges = _collect_static_board_edges(service)
    goal_terms = _terms(clean_goal)

    routes: list[dict[str, Any]] = []
    fast = _dijkstra_route(start_node, nodes, edge_stats, board_edges, goal_terms, require_guard=False)
    if fast is not None:
        routes.append(_summarize_route("fastest_proven", "Lowest Estimated Cost", fast[0], fast[1], nodes, "static_dungeon"))
    guarded = _dijkstra_route(start_node, nodes, edge_stats, board_edges, goal_terms, require_guard=True)
    if guarded is not None:
        routes.append(_summarize_route("high_guard", "High-Guard Verified Route", guarded[0], guarded[1], nodes, "static_dungeon"))
    routes.append(_build_scout_route(start_node, nodes, edge_stats, goal_terms))

    selected_id = routes[0]["route_id"]
    reranked_by = "deterministic_dijkstra"
    rationale = "Lowest probabilistic cost across reinforced traffic edges and skill mastery tiers."
    if use_system1_rerank:
        selected_id, reranked_by, rationale = _rerank_with_system1(service, clean_goal, routes)

    return {
        "goal": clean_goal,
        "start_node": start_node,
        "selected_route_id": selected_id,
        "reranked_by": reranked_by,
        "rerank_rationale": rationale,
        "routes": routes,
    }


def materialize_route_to_board(
    service: Any,
    *,
    route_nodes: list[str],
    goal: str = "",
    board_id: str = "",
) -> dict[str, Any]:
    """Turn a chosen Decision Web route into a saved visual DungeonBoard."""
    clean_ids = [str(n).strip() for n in (route_nodes or []) if str(n).strip() not in ("", "START", "FINISH")]
    if not 1 <= len(clean_ids) <= 12:
        raise ValueError("Provide 1-12 valid route node IDs")

    nodes = _collect_nodes(service, max_catalog_skills=100)
    board_rooms: list[dict[str, Any]] = []
    for idx, raw_nid in enumerate(clean_ids):
        if raw_nid not in nodes:
            raise ValueError(f"Unknown Decision Web node: {raw_nid}")
        cfg = nodes[raw_nid]
        safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_nid).strip("_")[:48] or f"R{idx + 1}"
        deps = [board_rooms[-1]["id"]] if board_rooms else []
        board_rooms.append({
            "id": safe_id,
            "label": cfg["label"][:64],
            "skill": raw_nid,
            "source_skill": cfg.get("label", raw_nid)[:160],
            "source_author": "Hermes Decision Web (" + cfg["kind"] + ")",
            "description": cfg.get("mission", "")[:600],
            "stage": cfg["stage"],
            "mastery_tier": cfg["mastery_tier"],
            "mission": cfg["mission"][:400],
            "model_tier": "player_2" if cfg["stage"] in ("GUARD", "DELIVER") else "system_1_local",
            "sandbox": "ro",
            "station_id": cfg.get("station_id"),
            "depends_on": deps,
            "outputs": cfg["outputs"],
            "exit_gate": cfg["exit_gate"][:200],
            "ui": {"x": 80 + idx * 280, "y": 160},
        })

    slug = re.sub(r"[^a-z0-9_-]+", "_", str(board_id or "").lower()).strip("_") or f"web_route_{hashlib.sha256(':'.join(clean_ids).encode('utf-8')).hexdigest()[:8]}"
    saved = service.dungeon_map.save({
        "dungeon_id": slug[:64],
        "label": f"Route · {str(goal or 'Decision Web')[:72]}",
        "profile_id": "decision_web_route_v1",
        "notes": f"Materialized from Decision Web: {' -> '.join(clean_ids)}",
        "rooms": board_rooms,
    })
    return {"board_id": saved["dungeon_id"], "route_nodes": clean_ids, "board": saved}
