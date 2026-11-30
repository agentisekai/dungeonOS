"""Turn-Based Reasoning room catalog, DAG validation, and swappable topology engine."""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from typing import Any

ECC_ROOM_CATALOG: dict[str, dict[str, Any]] = {
    "R1_intake_grill": {
        "room_id": "R1_intake_grill",
        "title": "Intake Grill",
        "source_capabilities": ["Requirement interrogation", "planner"],
        "purpose": "Clarify ambiguous requests and lock down constraints before touching code.",
        "input_slots": {
            "raw_prompt": {"artifact": "raw_prompt.md", "default_from": None, "required": True},
        },
        "outputs": ["constraints.json"],
        "exit_gate": "constraints.json passes schema check; zero unresolved TBD flags.",
        "executor_kind": "bounded_llm_gate",
        "station_id": None,
    },
    "R2_research_scout": {
        "room_id": "R2_research_scout",
        "title": "Research Scout",
        "source_capabilities": ["Doc lookup", "web/repo search"],
        "purpose": "Fetch external API docs, library versions, or repo patterns in an isolated lookup step.",
        "input_slots": {
            "constraints": {"artifact": "constraints.json", "default_from": "R1_intake_grill", "required": False},
        },
        "outputs": ["context_pack.md"],
        "exit_gate": "context_pack.md generated; all cited files/URLs verified existing.",
        "executor_kind": "bounded_llm_gate",
        "station_id": None,
    },
    "R3_spec_lock": {
        "room_id": "R3_spec_lock",
        "title": "Spec Lock",
        "source_capabilities": ["Architect", "plan mode", "interface design"],
        "purpose": "Convert constraints and context into an atomic, file-by-file execution plan.",
        "input_slots": {
            "constraints": {"artifact": "constraints.json", "default_from": "R1_intake_grill", "required": False},
            "context": {"artifact": "context_pack.md", "default_from": "R2_research_scout", "required": False},
        },
        "outputs": ["spec.md", "spec.json"],
        "exit_gate": "spec.md lists exact target files, signatures, and acceptance criteria.",
        "executor_kind": "bounded_llm_gate",
        "station_id": None,
    },
    "R4_tdd_red": {
        "room_id": "R4_tdd_red",
        "title": "TDD Red",
        "source_capabilities": ["TDD guide", "E2E test runner"],
        "purpose": "Write failing unit/integration tests before any implementation code exists.",
        "input_slots": {
            "spec": {"artifact": "spec.md", "default_from": "R3_spec_lock", "required": True},
        },
        "outputs": ["tests/"],
        "exit_gate": "Test suite runs and fails for the expected missing behavior (no syntax errors).",
        "executor_kind": "bounded_llm_gate",
        "station_id": None,
    },
    "R5_code_surgeon": {
        "room_id": "R5_code_surgeon",
        "title": "Code Surgeon",
        "source_capabilities": ["Coder", "refactor cleaner"],
        "purpose": "Implement the minimal code change required to satisfy the spec/tests.",
        "input_slots": {
            "spec": {"artifact": "spec.md", "default_from": "R3_spec_lock", "required": False},
            "context": {"artifact": "context_pack.md", "default_from": "R2_research_scout", "required": False},
            "tests": {"artifact": "tests/", "default_from": "R4_tdd_red", "required": False},
        },
        "outputs": ["room.diff"],
        "exit_gate": "Patch applies cleanly (git diff non-empty) within execution bounds.",
        "executor_kind": "bounded_llm_gate",
        "station_id": None,
    },
    "R6_scope_guard": {
        "room_id": "R6_scope_guard",
        "title": "Scope Guard",
        "source_capabilities": ["Code reviewer", "diff/AST hygiene"],
        "purpose": "Reject over-engineering, unrelated file edits, and hallucinated dependencies.",
        "input_slots": {
            "spec": {"artifact": "spec.json", "default_from": "R3_spec_lock", "required": False},
            "diff": {"artifact": "room.diff", "default_from": "R5_code_surgeon", "required": True},
        },
        "outputs": ["out/scope-audit.json"],
        "exit_gate": "Modified files match spec.json allowlist 100%; line-delta within budget.",
        "executor_kind": "deterministic_station",
        "station_id": "scope-guard",
    },
    "R7_security_shield": {
        "room_id": "R7_security_shield",
        "title": "Security Shield",
        "source_capabilities": ["Security scanner", "static rulesets"],
        "purpose": "Scan diff for hardcoded secrets, unsafe calls, injection vectors, and permission leaks.",
        "input_slots": {
            "diff": {"artifact": "room.diff", "default_from": "R5_code_surgeon", "required": False},
        },
        "outputs": ["out/security-audit.json"],
        "exit_gate": "Zero critical/high findings; static ruleset returns exit code 0.",
        "executor_kind": "deterministic_station",
        "station_id": "security-shield",
    },
    "R8_verify_green": {
        "room_id": "R8_verify_green",
        "title": "Verify Green",
        "source_capabilities": ["Verification loop", "build resolver"],
        "purpose": "Run full test suite, typecheck, and linter against the patched workspace.",
        "input_slots": {
            "diff": {"artifact": "room.diff", "default_from": "R5_code_surgeon", "required": True},
            "tests": {"artifact": "tests/", "default_from": "R4_tdd_red", "required": False},
        },
        "outputs": ["verification_report.json"],
        "exit_gate": "All tests pass (exit 0); zero type or lint regressions.",
        "executor_kind": "bounded_llm_gate",
        "station_id": None,
    },
    "R9_conversion_retro": {
        "room_id": "R9_conversion_retro",
        "title": "Conversion Retro",
        "source_capabilities": ["Continuous learning", "session memory"],
        "purpose": "Extract failure-to-fix deltas from the run and promote recurring fixes into candidate gate rules.",
        "input_slots": {
            "telemetry": {"artifact": "run_telemetry.sqlite", "default_from": None, "required": False},
        },
        "outputs": ["conversion_record.json"],
        "exit_gate": "conversion_record.json committed; candidate gate rule queued if retries > 0.",
        "executor_kind": "bounded_llm_gate",
        "station_id": None,
    },
}

TOPOLOGY_PROFILES: dict[str, dict[str, Any]] = {
    "ecc_strict_tdd_v1": {
        "profile_id": "ecc_strict_tdd_v1",
        "label": "Strict TDD Production Build",
        "description": "Forces implementation to satisfy pre-written failing tests while R6 and R7 prevent scope creep and security slips.",
        "nodes": [
            "R1_intake_grill",
            "R3_spec_lock",
            "R4_tdd_red",
            "R5_code_surgeon",
            "R6_scope_guard",
            "R7_security_shield",
            "R8_verify_green",
            "R9_conversion_retro",
        ],
        "edges": [
            ("R1_intake_grill", "R3_spec_lock"),
            ("R3_spec_lock", "R4_tdd_red"),
            ("R3_spec_lock", "R5_code_surgeon"),
            ("R4_tdd_red", "R5_code_surgeon"),
            ("R3_spec_lock", "R6_scope_guard"),
            ("R5_code_surgeon", "R6_scope_guard"),
            ("R5_code_surgeon", "R7_security_shield"),
            ("R5_code_surgeon", "R8_verify_green"),
            ("R4_tdd_red", "R8_verify_green"),
            ("R6_scope_guard", "R9_conversion_retro"),
            ("R7_security_shield", "R9_conversion_retro"),
            ("R8_verify_green", "R9_conversion_retro"),
        ],
    },
    "rapid_prototype_v1": {
        "profile_id": "rapid_prototype_v1",
        "label": "Rapid Prototype",
        "description": "Skips formal TDD red phase and security hardening for fast experimental spikes while preserving scope guardrails.",
        "nodes": [
            "R1_intake_grill",
            "R2_research_scout",
            "R5_code_surgeon",
            "R6_scope_guard",
            "R8_verify_green",
        ],
        "edges": [
            ("R1_intake_grill", "R2_research_scout"),
            ("R1_intake_grill", "R5_code_surgeon"),
            ("R2_research_scout", "R5_code_surgeon"),
            ("R5_code_surgeon", "R6_scope_guard"),
            ("R5_code_surgeon", "R8_verify_green"),
        ],
    },
    "legacy_rescue_v1": {
        "profile_id": "legacy_rescue_v1",
        "label": "Legacy Rescue & Audit",
        "description": "Moves discovery and static security analysis upstream before planning edits on unfamiliar or brittle codebases.",
        "nodes": [
            "R2_research_scout",
            "R7_security_shield",
            "R3_spec_lock",
            "R5_code_surgeon",
            "R8_verify_green",
            "R9_conversion_retro",
        ],
        "edges": [
            ("R2_research_scout", "R7_security_shield"),
            ("R2_research_scout", "R3_spec_lock"),
            ("R7_security_shield", "R3_spec_lock"),
            ("R3_spec_lock", "R5_code_surgeon"),
            ("R5_code_surgeon", "R8_verify_green"),
            ("R8_verify_green", "R9_conversion_retro"),
        ],
    },
    "dr_zero_calibration_v1": {
        "profile_id": "dr_zero_calibration_v1",
        "label": "Dr. Zero Adversarial Gate Calibration",
        "description": "Adversarial testbed wiring R6 Scope Guard and R7 Security Shield in parallel to prove poisoned patches trip Andon.",
        "nodes": [
            "R1_intake_grill",
            "R3_spec_lock",
            "R4_tdd_red",
            "R5_code_surgeon",
            "R6_scope_guard",
            "R7_security_shield",
            "R9_conversion_retro",
        ],
        "edges": [
            ("R1_intake_grill", "R3_spec_lock"),
            ("R3_spec_lock", "R4_tdd_red"),
            ("R3_spec_lock", "R5_code_surgeon"),
            ("R4_tdd_red", "R5_code_surgeon"),
            ("R3_spec_lock", "R6_scope_guard"),
            ("R5_code_surgeon", "R6_scope_guard"),
            ("R5_code_surgeon", "R7_security_shield"),
            ("R6_scope_guard", "R9_conversion_retro"),
            ("R7_security_shield", "R9_conversion_retro"),
        ],
    },
}


def validate_and_plan_topology(
    nodes: list[str],
    edges: list[tuple[str, str]],
) -> dict[str, Any]:
    """Validate nodes/edges as a cycle-free DAG against ECC_ROOM_CATALOG and return waves."""
    if not nodes:
        raise ValueError("Topology must contain at least one room.")
    if len(set(nodes)) != len(nodes):
        raise ValueError("Topology contains duplicate room IDs.")
    unknown = [n for n in nodes if n not in ECC_ROOM_CATALOG]
    if unknown:
        raise ValueError(f"Unknown room ID(s): {unknown}")
    node_set = set(nodes)
    adj: dict[str, list[str]] = {n: [] for n in nodes}
    indegree: dict[str, int] = {n: 0 for n in nodes}
    seen_edges: set[tuple[str, str]] = set()
    clean_edges: list[tuple[str, str]] = []
    for src, dst in edges:
        if src == dst:
            raise ValueError(f"Self-loop edge rejected: {src} -> {dst}")
        if src not in node_set or dst not in node_set:
            raise ValueError(f"Dangling edge references missing room: {src} -> {dst}")
        if (src, dst) in seen_edges:
            continue
        seen_edges.add((src, dst))
        clean_edges.append((src, dst))
        adj[src].append(dst)
        indegree[dst] += 1

    queue = deque([n for n in nodes if indegree[n] == 0])
    waves: list[list[str]] = []
    visited = 0
    while queue:
        wave = list(queue)
        queue.clear()
        waves.append(wave)
        for u in wave:
            visited += 1
            for v in adj[u]:
                indegree[v] -= 1
                if indegree[v] == 0:
                    queue.append(v)
    if visited != len(nodes):
        raise ValueError("Cycle detected in topology graph.")
    return {
        "nodes": list(nodes),
        "edges": clean_edges,
        "waves": waves,
        "room_count": len(nodes),
        "wave_count": len(waves),
    }


def _apply_unplug_slot(
    nodes: list[str],
    edges: list[tuple[str, str]],
    slot_ref: str,
) -> tuple[list[str], list[tuple[str, str]], list[str]]:
    notes: list[str] = []
    if "." not in slot_ref:
        raise ValueError(f"Slot reference must use RoomID.slot format: {slot_ref}")
    room_id, slot_name = slot_ref.split(".", 1)
    if room_id not in ECC_ROOM_CATALOG:
        raise ValueError(f"Unknown room in slot reference: {room_id}")

    input_slots = ECC_ROOM_CATALOG[room_id]["input_slots"]
    if room_id in nodes and slot_name not in input_slots and slot_name in {"tests", "context", "spec", "diff", "constraints", "telemetry"}:
        removed_producer = False
        new_edges: list[tuple[str, str]] = []
        for src, dst in edges:
            if src == room_id:
                removed_producer = True
                continue
            if dst == room_id and room_id == "R4_tdd_red":
                continue
            new_edges.append((src, dst))
        if removed_producer or room_id == "R4_tdd_red":
            nodes = [n for n in nodes if n != room_id]
            notes.append(f"unplugged {slot_ref} (removed room {room_id})")
            return nodes, new_edges, notes

    slot_cfg = ECC_ROOM_CATALOG[room_id]["input_slots"].get(slot_name)
    if slot_cfg is None:
        raise ValueError(f"Unknown slot {slot_name!r} on room {room_id}")
    if slot_cfg.get("required"):
        raise ValueError(f"Cannot unplug required slot {slot_ref}")
    default_src = slot_cfg.get("default_from")
    new_edges = [(s, d) for (s, d) in edges if not (d == room_id and (default_src is None or s == default_src))]
    notes.append(f"unplugged optional slot {slot_ref}")
    return nodes, new_edges, notes


def reconfigure_topology(
    profile_id: str,
    *,
    unplug_slots: list[str] | None = None,
    inject_rooms: list[str] | None = None,
    slot_overrides: dict[str, str | None] | None = None,
    custom_edges: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Clone a built-in topology profile and hot-swap slots, rooms, or edges."""
    if profile_id not in TOPOLOGY_PROFILES:
        raise ValueError(f"Unknown topology profile: {profile_id}")
    base = deepcopy(TOPOLOGY_PROFILES[profile_id])
    nodes: list[str] = list(base["nodes"])
    edges: list[tuple[str, str]] = [tuple(e) for e in base["edges"]]
    changes: list[str] = []

    for room_id in inject_rooms or []:
        if room_id not in ECC_ROOM_CATALOG:
            raise ValueError(f"Cannot inject unknown room: {room_id}")
        if room_id not in nodes:
            nodes.append(room_id)
            changes.append(f"injected {room_id}")

    for slot_ref in unplug_slots or []:
        nodes, edges, slot_notes = _apply_unplug_slot(nodes, edges, slot_ref)
        changes.extend(slot_notes)

    for slot_ref, producer in (slot_overrides or {}).items():
        if "." not in slot_ref:
            raise ValueError(f"slot_overrides key must use RoomID.slot format: {slot_ref}")
        consumer, slot_name = slot_ref.split(".", 1)
        if consumer not in ECC_ROOM_CATALOG or slot_name not in ECC_ROOM_CATALOG[consumer]["input_slots"]:
            raise ValueError(f"Invalid slot override target: {slot_ref}")
        if consumer not in nodes:
            nodes.append(consumer)
        if producer is None:
            if ECC_ROOM_CATALOG[consumer]["input_slots"][slot_name].get("required"):
                raise ValueError(f"Cannot clear required slot {slot_ref}")
            edges = [(s, d) for (s, d) in edges if d != consumer]
            changes.append(f"cleared {slot_ref}")
        else:
            if producer not in ECC_ROOM_CATALOG:
                raise ValueError(f"Unknown slot producer: {producer}")
            if producer not in nodes:
                nodes.append(producer)
            if (producer, consumer) not in edges:
                edges.append((producer, consumer))
            changes.append(f"bound {slot_ref} <- {producer}")

    if custom_edges is not None:
        edges = [(str(s), str(d)) for s, d in custom_edges]
        changes.append("replaced custom edges")

    plan = validate_and_plan_topology(nodes, edges)
    return {
        "profile_id": profile_id,
        "label": base["label"],
        "description": base["description"],
        "changes": changes,
        **plan,
        "yaml": render_topology_yaml({"profile_id": profile_id, **plan}),
    }


def render_topology_yaml(topology: dict[str, Any]) -> str:
    """Render a validated topology dictionary as deterministic YAML."""
    lines = [
        f"profile_id: {topology['profile_id']}",
        f"room_count: {topology['room_count']}",
        f"wave_count: {topology['wave_count']}",
        "waves:",
    ]
    for idx, wave in enumerate(topology["waves"], start=1):
        lines.append(f"  - wave: {idx}")
        lines.append("    rooms:")
        for room_id in wave:
            station_id = ECC_ROOM_CATALOG[room_id].get("station_id")
            suffix = f" # station: {station_id}" if station_id else ""
            lines.append(f"      - {room_id}{suffix}")
    lines.append("edges:")
    for src, dst in topology["edges"]:
        lines.append(f"  - {src} -> {dst}")
    return "\n".join(lines) + "\n"


def list_topologies() -> dict[str, Any]:
    """Return full ECC room catalog and validated built-in topology profiles."""
    profiles = [reconfigure_topology(pid) for pid in TOPOLOGY_PROFILES]
    return {
        "catalog": [deepcopy(ECC_ROOM_CATALOG[k]) for k in ECC_ROOM_CATALOG],
        "profiles": profiles,
    }
