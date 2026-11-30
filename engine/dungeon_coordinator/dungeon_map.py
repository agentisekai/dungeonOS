"""Persistent dungeon_map.json store, multi-board registry, SQLite telemetry sync, and compiler."""

from __future__ import annotations

from .install_defaults import is_shared_skill
from collections import defaultdict, deque
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import re
import time
import threading
from typing import Any

from .models import room_model_route
from .declarative_gates import validate_checks
from .skill_compiler import decompose_library_skill
from .skill_versions import archive_revision, fork_board
from .handoffs import expected_handoff, validate_input_contracts, validate_output_contracts
from .board_routes import board_node_id
from .room_readiness import room_readiness, GATE_STATIONS, directory_output_requirements
from .room_categories import room_purpose
from .output_search import output_artifacts
from .board_readiness import summarize_readiness
from .station_bindings import bind_gate_inputs
from .room_blueprints import module_board, adapt_room, validate_artifacts, slot_output_path, apply_executor
import uuid
from .stations import STATIONS, get_station
from .scoped_io import normalize_scope_io
from .topologies import ECC_ROOM_CATALOG, reconfigure_topology

_GRID = 40
_CANVAS_W = 1480
_CANVAS_H = 720
_MIN_X = -50000
_MIN_Y = -50000
_MAX_X = 50000
_MAX_Y = 50000

_KNOWN_DELIVERABLES = {
    'constraints.json': 'Task constraints', 'spec.md': 'Written specification',
    'spec.json': 'Structured specification', 'tests/': 'Test files bundle (runner adapter required)',
    'room.diff': 'Proposed code patch', 'verification_report.json': 'Verification report',
    'conversion_record.json': 'Revision and learning record',
    'out/scope-audit.json': 'Scope-check result', 'out/security-audit.json': 'Security-check result',
}

_ALLOWED_TIERS = frozenset({"system_1_local", "player_2"})
_ALLOWED_SANDBOXES = frozenset({"ro", "apfs_rw", "research_net"})
_HEX16_RE = re.compile(r"^[a-f0-9]{16}$")

_ROOM_DEFAULTS: dict[str, dict[str, Any]] = {
    "R1_intake_grill": {"skill": "mattpocock/grill-me", "sandbox": "ro", "model_tier": "system_1_local"},
    "R2_research_scout": {"skill": "research/scout", "sandbox": "research_net", "model_tier": "system_1_local"},
    "R3_spec_lock": {"skill": "mattpocock/to-spec", "sandbox": "ro", "model_tier": "system_1_local"},
    "R4_tdd_red": {"skill": "obra/tdd-red", "sandbox": "apfs_rw", "model_tier": "system_1_local"},
    "R5_code_surgeon": {"skill": "ecc/coder", "sandbox": "apfs_rw", "model_tier": "player_2"},
    "R6_scope_guard": {
        "skill": "ecc/scope-guard",
        "sandbox": "ro",
        "model_tier": "system_1_local",
        "station_id": "scope-guard",
    },
    "R7_security_shield": {
        "skill": "ecc/security-shield",
        "sandbox": "ro",
        "model_tier": "system_1_local",
        "station_id": "security-shield",
    },
    "R8_verify_green": {"skill": "ecc/verify-green", "sandbox": "apfs_rw", "model_tier": "system_1_local"},
    "R9_conversion_retro": {"skill": "ecc/conversion-retro", "sandbox": "ro", "model_tier": "system_1_local"},
}


def _infer_author_from_source(source: str) -> str:
    return "Unspecified (source retained)"


def _load_catalog_indexes(runtime_root: Path) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    cat_file = runtime_root / "triage" / "catalog.json"
    if not cat_file.is_file():
        return {}, {}
    try:
        items = json.loads(cat_file.read_text(encoding="utf-8")).get("items") or []
    except (OSError, ValueError):
        return {}, {}
    by_id = {str(i.get("id")): i for i in items if i.get("id")}
    by_name: dict[str, dict[str, Any]] = {}
    for item in items:
        name = str(item.get("name") or "").strip().lower()
        if not name:
            continue
        prev = by_name.get(name)
        if prev is None or is_shared_skill(item.get("source") or ""):
            by_name[name] = item
    return by_id, by_name


def _resolve_room_citation(
    room: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
    by_name: dict[str, dict[str, Any]],
) -> dict[str, str]:
    rid = str(room.get("id") or "")
    skill_ref = str(room.get("skill") or "custom/room")
    lib_id = str(room.get("library_id") or room.get("catalog_id") or "")
    cat_item = by_id.get(lib_id)
    if cat_item is None:
        base_name = skill_ref.removeprefix("skill:").split("/", 1)[0].strip().lower()
        cat_item = by_name.get(base_name) or by_name.get(skill_ref.lower())

    default_skill, default_author, default_path = skill_ref, "Custom / Operator", ""
    default_desc = str(room.get("mission") or room.get("exit_gate") or "")
    sid = room.get("station_id")
    ecc = ECC_ROOM_CATALOG.get(rid)
    if cat_item is not None:
        default_skill = str(cat_item.get("name") or skill_ref)
        default_path = str(cat_item.get("source") or "")
        default_author = _infer_author_from_source(default_path)
        default_desc = str(cat_item.get("description") or default_desc)
    elif sid and str(sid) in STATIONS:
        st = STATIONS[str(sid)]
        default_skill, default_author, default_path = str(sid), "Agent Isekai (Offline Station)", str(st.get("script_file") or "")
        default_desc = str(st.get("description") or default_desc)
    elif ecc is not None:
        caps = ", ".join(ecc.get("source_capabilities") or [])
        default_skill = f"{skill_ref} ({caps})" if caps else skill_ref
        default_author = "Hermes Dungeon OS (ECC Catalog)"
        default_desc = str(ecc.get("purpose") or default_desc)
    elif rid.startswith("SUB_"):
        default_author = "Hermes Dungeon OS (Doc 07 Sub-Dungeon)"
    elif "/" in skill_ref and not skill_ref.startswith("custom/"):
        owner = skill_ref.split("/", 1)[0].strip()
        default_author = {"mattpocock": "Matt Pocock", "obra": "obra", "ecc": "Everything Claude Code (ECC)"}.get(owner, owner)

    return {
        "source_skill": str(room.get("source_skill") or default_skill)[:160],
        "source_author": str(room.get("source_author") or default_author)[:120],
        "source_path": str(room.get("source_path") or default_path)[:400],
        "description": str(room.get("description") or default_desc)[:1000],
    }


def _classify_wire_role(src_room: dict[str, Any], dst_room: dict[str, Any]) -> tuple[str, str, str]:
    dst_low = f"{dst_room['id']} {dst_room.get('label', '')} {dst_room.get('skill', '')}".lower()
    src_low = f"{src_room['id']} {src_room.get('label', '')} {src_room.get('skill', '')}".lower()
    if dst_room.get("station_id") or any(k in dst_low for k in ("guard", "shield", "security", "audit", "permit", "exit")):
        return "gate_verification", "GUARD", "feeds deterministic verification gate"
    if any(k in dst_low for k in ("review", "retro", "deliver", "merge", "memo")):
        return "review_synthesis", "REVIEW", "synthesizes output for review/delivery"
    if any(k in src_low for k in ("intake", "research", "sub_", "librarian", "grill", "spec")):
        return "context_feed", "CTX", "supplies grounded spec/context to"
    return "artifact_handoff", "DATA", "passes produced artifact to"


def _infer_wire_purpose(
    src_room: dict[str, Any],
    dst_room: dict[str, Any],
    dep_spec: str,
    edge_stats: dict[str, Any] | None,
    saved_meta: dict[str, Any] | None,
) -> dict[str, Any]:
    src_id, dst_id = src_room["id"], dst_room["id"]
    if '.' not in dep_spec and src_id in (dst_room.get('dependency_only') or []):
        entry = src_id in (dst_room.get('entry_binding_controls') or [])
        return {'edge_key': f'{src_id}->{dst_id}', 'from_id': src_id, 'to_id': dst_id,
                'dep_spec': dep_spec, 'artifact': None, 'connection_type': 'level_entry' if entry else 'control',
                'purpose_kind': 'completion_prerequisite', 'pill_label': 'Level entry binding' if entry else 'Prerequisite complete',
                'explanation': 'Data is bound through the level entry port.' if entry else 'Wait for completion; this connection transfers no file.',
                'state': 'idle', 'fanout': 'all_recipients', 'handoff': None}
    artifact = dep_spec.split(".", 1)[1].strip() if "." in dep_spec else ((src_room.get("outputs") or ["artifact"])[0])
    purpose_kind, prefix, verb = _classify_wire_role(src_room, dst_room)
    src_st = (src_room.get("telemetry") or {}).get("status", "idle")
    dst_st = (dst_room.get("telemetry") or {}).get("status", "idle")
    attempts = int((edge_stats or {}).get("attempts", 0))
    passes = int((edge_stats or {}).get("passes", 0))
    rollbacks = int((edge_stats or {}).get("rollbacks", 0))

    if src_st == "fail" or dst_st == "fail" or (rollbacks > 0 and passes == 0):
        state, prefix = "fail", "FAIL"
    elif passes > 0 and rollbacks == 0:
        state = "pass"
    elif purpose_kind == "gate_verification":
        state = "gate"
    else:
        state = "data"

    meta = saved_meta or {}
    default_expl = f"{src_room.get('label', src_id)} -> {dst_room.get('label', dst_id)} via `{artifact}`: {verb} ({dst_room.get('exit_gate') or 'verified gate'})."
    failure_hint = ""
    if state == "fail":
        failure_hint = (dst_room.get("telemetry") or {}).get("failure_reason") or (src_room.get("telemetry") or {}).get("failure_reason") or "Failure detected on this connection."

    return {
        "edge_key": f"{src_id}->{dst_id}",
        "from_id": src_id,
        "to_id": dst_id,
        "dep_spec": dep_spec,
        "artifact": artifact,
        "purpose_kind": purpose_kind,
        "pill_label": str(meta.get("purpose") or f"{prefix}: {artifact.rsplit('/', 1)[-1][:16]}")[:40],
        "explanation": str(meta.get("explanation") or default_expl)[:500],
        "state": state,
        "attempts": attempts,
        "passes": passes,
        "rollbacks": rollbacks,
        "failure_hint": str(failure_hint)[:300],
        "connection_type": "artifact",
        "fanout": "all_recipients",
        "handoff": expected_handoff(src_room, artifact),
    }


def _apply_room_telemetry(
    room: dict[str, Any],
    recs: list[dict[str, Any]] | None,
    prog: dict[str, Any] | None,
) -> dict[str, Any]:
    tel = dict(room.get("telemetry") or {})
    if recs:
        passed = sum(1 for r in recs if r.get("resulting_state") in ("PASSED", "CLEARED"))
        latest = recs[0]
        st_val = latest.get("resulting_state")
        tel["conversion_count"] = len(recs)
        tel["last_turns"] = max(int(tel.get("last_turns") or 0), len(recs))
        tel["andon"] = latest.get("failure_mode")
        tel["failure_reason"] = latest.get("root_cause", "")
        tel["last_intervention"] = latest.get("intervention", "")
        tel["pass_rate"] = round(passed / len(recs), 2)
        tel["status"] = "pass" if st_val in ("PASSED", "CLEARED") else ("fail" if st_val == "ANDON_TRIPPED" else "warn")
    else:
        tel.setdefault("conversion_count", 0)
    if prog:
        tel["mastery_tier"] = prog.get("mastery_tier", "T0_SCOUT")
        tel["xp"] = prog.get("xp", 0)
        tel["rollbacks"] = prog.get("rollbacks", 0)
        if not recs and prog.get("rollbacks", 0) > 0 and prog.get("clears", 0) == 0:
            tel["status"] = "fail"
            tel["andon"] = "PATHFINDER_ROLLBACK"
    return tel


def _clip_utf8(text: str, max_bytes: int) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    return raw[: max(1, max_bytes - 3)].decode("utf-8", errors="ignore").rstrip() + "..."


def _safe_board_id(raw: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(raw or "").strip()).strip("_").lower()
    if not slug or len(slug) > 80:
        raise ValueError("Board ID must contain 1–80 [a-zA-Z0-9_-] characters")
    return slug


def _snap(value: Any, lo: int, hi: int) -> int:
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = float(lo)
    snapped = int(round(num / _GRID) * _GRID)
    return max(lo, min(hi, snapped))


def _dep_source_id(dep: str) -> str:
    return dep.split(".", 1)[0].strip()


def _topo_waves(rooms: list[dict[str, Any]]) -> tuple[list[list[str]], list[dict[str, Any]]]:
    from .limits import rooms as _room_limit
    if not isinstance(rooms, list) or not 1 <= len(rooms) <= _room_limit():
        raise ValueError(f"DungeonBoard requires 1–{_room_limit()} rooms.")
    by_id: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for room in rooms:
        if not isinstance(room, dict):
            raise ValueError("Each room must be a JSON object.")
        rid = str(room.get("id") or "").strip()
        if not rid:
            raise ValueError("Each room requires a non-empty id.")
        if rid in by_id:
            raise ValueError(f"Duplicate room id: {rid}")
        by_id[rid] = room
        order.append(rid)

    adj: dict[str, list[str]] = {rid: [] for rid in order}
    indeg: dict[str, int] = {rid: 0 for rid in order}
    for rid in order:
        deps = by_id[rid].get("depends_on") or []
        if not isinstance(deps, list):
            raise ValueError(f"Room {rid} depends_on must be a list.")
        seen_src: set[str] = set()
        for raw_dep in deps:
            if not isinstance(raw_dep, str) or not raw_dep.strip():
                raise ValueError(f"Invalid depends_on entry on {rid}")
            src = _dep_source_id(raw_dep)
            if src == rid:
                raise ValueError(f"Self-loop rejected on {rid}")
            if src not in by_id:
                raise ValueError(f"Room {rid} depends on unknown upstream room {src!r}")
            if src in seen_src:
                continue
            seen_src.add(src)
            adj[src].append(rid)
            indeg[rid] += 1

    queue = deque([rid for rid in order if indeg[rid] == 0])
    waves: list[list[str]] = []
    ordered_ids: list[str] = []
    while queue:
        wave = list(queue)
        queue.clear()
        waves.append(wave)
        for u in wave:
            ordered_ids.append(u)
            for v in adj[u]:
                indeg[v] -= 1
                if indeg[v] == 0:
                    queue.append(v)
    if len(ordered_ids) != len(order):
        raise ValueError("Cycle detected in dungeon_map dependencies.")
    return waves, [by_id[rid] for rid in ordered_ids]


def _preset_output_path(path: str) -> str:
    # Preserve directory meaning; a manifest is not the original artifact bundle.
    return 'out/' + path.rstrip('/') if path.endswith('/') else slot_output_path(path)


def _preset_inputs(cat: dict[str, Any], deps: list[str], station_id: str | None) -> list[str]:
    artifacts = [dep.partition('.')[2] for dep in deps if '.' in dep]
    if station_id:
        result = []
        for required in STATIONS[station_id]['required_inputs']:
            matches = [path for path in artifacts if Path(path).name == Path(required).name]
            result.append(matches[0] if len(matches) == 1 else required)
        return result
    result = []
    for slot in cat.get('input_slots', {}).values():
        output = _preset_output_path(slot['artifact'])
        reference = f"{slot.get('default_from')}.{output}"
        if reference in deps:
            result.append(output)
        elif slot.get('required'):
            result.append('in/' + slot['artifact'].rstrip('/'))
    return result or ['in/task.txt']


def _default_room_entry(room_id: str, deps: list[str], x: int, y: int) -> dict[str, Any]:
    cat = ECC_ROOM_CATALOG.get(room_id, {})
    defaults = _ROOM_DEFAULTS.get(room_id, {})
    entry: dict[str, Any] = {
        "id": room_id,
        "label": cat.get("title", room_id),
        "skill": defaults.get("skill", f"custom/{room_id.lower()}"),
        "model_tier": defaults.get("model_tier", "system_1_local"),
        "sandbox": defaults.get("sandbox", "ro"),
        "depends_on": deps,
        "dependency_only": [dep for dep in deps if '.' not in dep],
        "purpose": cat.get("purpose", ""),
        "description": cat.get("purpose", ""),
        "mission": cat.get("instructions") or cat.get("purpose", ""),
        "instructions": cat.get("instructions") or cat.get("purpose", ""),
        "inputs": _preset_inputs(cat, deps, defaults.get('station_id')),
        "outputs": [_preset_output_path(o) for o in (cat.get("outputs") or [f"out/{room_id.lower()}.json"])],
        "exit_gate": cat.get("exit_gate", "exit 0"),
        "ui": {"x": _snap(x, _GRID, _MAX_X), "y": _snap(y, _GRID, _MAX_Y)},
        "telemetry": {
            "status": "idle",
            "pass_rate": 1.0,
            "last_turns": 0,
            "andon": None,
            "conversion_count": 0,
        },
    }
    entry['output_contracts'] = {_preset_output_path(output): {
        'name': _KNOWN_DELIVERABLES[output], 'kind': 'other' if output.endswith('/') else 'document' if output.endswith('.md') else 'structured_data',
        'required_state': 'complete', 'criteria': 'Acceptance checks must be defined for the task.'}
        for output in cat.get('outputs', []) if output in _KNOWN_DELIVERABLES}
    directories = [output for output in cat.get('outputs', []) if output.endswith('/')]
    for original in directories:
        entry['output_contracts'][_preset_output_path(original)].update(
            format='directory', required_state='unspecified',
            description=f'Original artifact bundle: {original}. This means actual files, not a manifest or a text substitute.',
            criteria=cat.get('exit_gate', 'Define independent acceptance checks.'))
    entry['source_directory_outputs'] = directory_output_requirements(entry)
    if not defaults.get('station_id'):
        entry['required_adapter'] = ('Review and bind an executable implementation for this preset procedure; '
                                     'the work description alone does not configure tools or independent checks.')
        if directories:
            entry['required_adapter'] += ' Original artifact bundle ' + ', '.join(directories) + ' requires a repository/files adapter; no manifest is substituted.'
    if defaults.get("station_id"):
        entry["station_id"] = defaults["station_id"]
        entry['checks'] = [{'path': entry['outputs'][0], 'kind': 'json_subset', 'expected': {'passed': True}}]
    return entry


_ROOM_PIN_TOP, _ROOM_PIN_ROW, _ROOM_MIN_H, _LANE_GAP = 74, 22, 104, 76


def room_height(room: dict[str, Any]) -> int:
    """Drawn height of a room: one pin row per input or output file (matches static/graph_wires.js)."""
    if room.get('gate_station_id') or room.get('station_id') in GATE_STATIONS:
        return _ROOM_MIN_H
    inputs = list(room.get('inputs') or [])
    for dep in room.get('depends_on') or []:
        source = str(dep).split('.', 1)[0]
        path = str(dep)[len(source) + 1:] if len(str(dep)) > len(source) else ''
        if path and path not in inputs:
            inputs.append(path)
    rows = max(1, len(inputs), len(room.get('outputs') or []))
    return max(_ROOM_MIN_H, _ROOM_PIN_TOP + rows * _ROOM_PIN_ROW + 8)


def _assign_wave_positions(rooms: list[dict[str, Any]]) -> None:
    waves, _ = _topo_waves(rooms)
    by_id = {room['id']: room for room in rooms}
    pos_by_id: dict[str, dict[str, int]] = {}
    max_lanes = max(len(wave) for wave in waves)
    # Each lane is as tall as its tallest room, so rooms with many pins never overlap.
    lane_h = [180] * max_lanes
    for wave in waves:
        for l_idx, rid in enumerate(wave):
            lane_h[l_idx] = max(lane_h[l_idx], room_height(by_id[rid]) + _LANE_GAP)
    block_h = sum(lane_h)
    for w_idx, wave in enumerate(waves):
        column = w_idx % 5 if (w_idx // 5) % 2 == 0 else 4 - w_idx % 5
        x = _snap(40 + column * 320, _MIN_X, _MAX_X)
        for l_idx, rid in enumerate(wave):
            y = 40 + (w_idx // 5) * block_h + sum(lane_h[:l_idx])
            pos_by_id[rid] = {"x": x, "y": _snap(y, _MIN_Y, _MAX_Y)}
    center_x = (min(p['x'] for p in pos_by_id.values()) + max(p['x'] for p in pos_by_id.values()) + 240) / 2
    center_y = (min(p['y'] for p in pos_by_id.values()) + max(p['y'] for p in pos_by_id.values()) + 104) / 2
    for room in rooms:
        pos = pos_by_id[room['id']]
        room['ui'] = {'x': _snap(pos['x'] - center_x, _MIN_X, _MAX_X),
                      'y': _snap(pos['y'] - center_y, _MIN_Y, _MAX_Y)}


def build_map_from_profile(profile_id: str = "ecc_strict_tdd_v1") -> dict[str, Any]:
    """Generate a Slay-the-Spire wave-aligned dungeon_map dict from a topology profile."""
    topo = reconfigure_topology(profile_id)
    upstream_by_node: dict[str, list[str]] = defaultdict(list)
    for src, dst in topo["edges"]:
        source_outputs = ECC_ROOM_CATALOG.get(src, {}).get('outputs') or ['artifact']
        slots = ECC_ROOM_CATALOG.get(dst, {}).get('input_slots', {}).values()
        expected = [slot['artifact'] for slot in slots if slot.get('default_from') == src and slot.get('artifact') in source_outputs]
        edge_refs = [f"{src}.{_preset_output_path(path)}" for path in expected] or [src]
        for edge_ref in edge_refs:
            if edge_ref not in upstream_by_node[dst]:
                upstream_by_node[dst].append(edge_ref)

    rooms: list[dict[str, Any]] = []
    for w_idx, wave in enumerate(topo["waves"]):
        x = _snap(40 + w_idx * 280, _GRID, _MAX_X)
        for l_idx, room_id in enumerate(wave):
            rooms.append(_default_room_entry(room_id, upstream_by_node[room_id], x, _snap(40 + l_idx * 140, _GRID, _MAX_Y)))

    _assign_wave_positions(rooms)
    return {
        "dungeon_id": profile_id,
        "profile_id": profile_id,
        "label": topo["label"],
        "canvas": {"width": _CANVAS_W, "height": _CANVAS_H, "grid": _GRID},
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "rooms": rooms,
    }


def _validate_room_input_guidance(room, declared_inputs):
    contracts, inputs = room.get('input_contracts', {}), room.get('inputs')
    if contracts and not inputs:
        raise ValueError('Input contracts require explicit room inputs')
    validate_input_contracts(contracts, declared_inputs)


def _validate_room_artifact_contracts(room):
    inputs, outputs = room.get('inputs') or ['in/task.txt'], room['outputs']
    validate_artifacts(inputs, outputs, [])
    if room.get('scope_io') is not None:
        if not room.get('inputs'):
            raise ValueError('Scoped I/O requires explicit input paths')
        scope = normalize_scope_io(room['scope_io'], inputs, outputs)
        room['scope_io'] = deepcopy(scope)
        inputs, outputs = list(scope['inputs']), list(scope['outputs'])
    validate_artifacts(inputs, outputs, room.get('checks') or [])
    _validate_room_input_guidance(room, inputs)
    validate_output_contracts(room.get('output_contracts') or {}, outputs)


def _validate_room_fields(raw: dict[str, Any], existing_room: dict[str, Any] | None) -> dict[str, Any]:
    rid = str(raw.get("id") or "").strip()
    tier = str(raw.get("model_tier") or (existing_room or {}).get("model_tier") or "system_1_local")
    sandbox = str(raw.get("sandbox") or (existing_room or {}).get("sandbox") or "ro")
    if tier not in _ALLOWED_TIERS:
        raise ValueError(f"Room {rid} model_tier must be system_1_local or player_2")
    if sandbox not in _ALLOWED_SANDBOXES:
        raise ValueError(f"Room {rid} sandbox must be ro, apfs_rw, or research_net")

    outputs_raw = raw.get("outputs")
    if outputs_raw is None and existing_room is not None:
        outputs_raw = existing_room.get("outputs")
    if not isinstance(outputs_raw, list) or not outputs_raw or any(not isinstance(o, str) or not o.strip() for o in outputs_raw):
        raise ValueError(f"Room {rid} outputs must be a non-empty list of strings")

    ui_raw = raw.get("ui") if isinstance(raw.get("ui"), dict) else (existing_room or {}).get("ui") or {}
    merged: dict[str, Any] = deepcopy(existing_room) if isinstance(existing_room, dict) else {}
    for k, v in raw.items():
        if k not in ("ui", "telemetry", "outputs"):
            merged[k] = deepcopy(v)
    merged["id"] = rid
    merged["label"] = str(raw.get("label") or merged.get("label") or rid).strip()[:120]
    merged["skill"] = str(raw.get("skill") or merged.get("skill") or "custom/gate").strip()[:160]
    for opt_key, max_c in (("description", 1000), ("source_skill", 160), ("source_author", 120), ("source_path", 400)):
        if opt_key in raw:
            merged[opt_key] = str(raw.get(opt_key) or "").strip()[:max_c]
        elif opt_key in merged and merged[opt_key] is not None:
            merged[opt_key] = str(merged[opt_key])[:max_c]
    merged.update(room_purpose(merged))
    merged["model_tier"] = tier
    merged["sandbox"] = sandbox
    from .data_policy import classification
    merged['data_classification'] = classification(merged)
    merged["depends_on"] = [str(d).strip() for d in (raw.get("depends_on") or [])]
    merged["outputs"] = [o.strip() for o in outputs_raw]
    protected = (existing_room or {}).get('gate_station_id') or ((existing_room or {}).get('station_id') if (existing_room or {}).get('station_id') in GATE_STATIONS else None)
    protected = protected or (merged.get('station_id') if merged.get('station_id') in GATE_STATIONS else None)
    if protected:
        merged['gate_station_id'] = protected
    if 'executor' in raw:
        apply_executor(merged, raw['executor'], previous=existing_room)
    if merged.get('station_id') and merged['station_id'] not in STATIONS:
        raise ValueError('Unknown registered script implementation')
    _validate_room_artifact_contracts(merged)
    merged["exit_gate"] = str(raw.get("exit_gate") if "exit_gate" in raw else merged.get("exit_gate") or "exit 0")
    merged["ui"] = {"x": _snap(ui_raw.get("x", 0), _MIN_X, _MAX_X), "y": _snap(ui_raw.get("y", 0), _MIN_Y, _MAX_Y)}
    from .appearance import room_appearance
    appearance = room_appearance(merged.pop("appearance", None))
    if appearance:
        merged["appearance"] = appearance

    base_tel = deepcopy(existing_room.get("telemetry")) if isinstance(existing_room, dict) and isinstance(existing_room.get("telemetry"), dict) else {}
    inc_tel = raw.get("telemetry") if isinstance(raw.get("telemetry"), dict) else {}
    merged["telemetry"] = {
        "status": "idle",
        "pass_rate": 1.0,
        "last_turns": 0,
        "andon": None,
        "conversion_count": 0,
        **base_tel,
        **inc_tel,
    }
    merged['source_directory_outputs'] = directory_output_requirements(merged, existing_room)
    return merged


def _compile_station_room(room: dict[str, Any], station_id: str) -> tuple[dict[str, Any], str]:
    if room.get('implementation_state') == 'UNBOUND':
        raise ValueError('Choose a compatible implementation for this unbound slot')
    if room.get('gate_station_id') and station_id != room['gate_station_id']:
        raise ValueError('The required offline evidence checker cannot be replaced')
    if station_id not in STATIONS:
        raise ValueError('Unknown registered script implementation')
    if station_id != 'artifact-copy' and len(room.get('outputs') or []) != 1:
        raise ValueError('This script requires exactly one declared output')
    meta = get_station(station_id)
    if room.get('implementation_sha256') and room['implementation_sha256'] != meta['sha256']:
        raise ValueError('The selected script version is unavailable; review its replacement before running.')
    blockers = room_readiness({**room, 'station_id': station_id})['blockers']
    if blockers:
        raise ValueError(' '.join(blockers))
    out_path = room['outputs'][0]
    return {'mode': 'station', 'station_id': station_id,
            'data_classification': room.get('data_classification', 'local-only'),
            'mission': meta['description'],
            'inputs': list(room.get('inputs') or meta['required_inputs']),
            'input_contracts': deepcopy(room.get('input_contracts') or {}),
            'source_directory_outputs': directory_output_requirements(room),
            'outputs': list(room['outputs']), 'depends_on': [], 'library_ids': [], 'phase_refs': [],
            'checks': deepcopy(room.get('checks') or []), 'constraints': deepcopy(room.get('constraints') or []),
            'output_contracts': deepcopy(room.get('output_contracts') or {})}, out_path


def _compile_model_room(
    room: dict[str, Any],
    idx_by_id: dict[str, int],
    primary_out_by_id: dict[str, str],
    *, starter_files: dict[str, str] | None = None,
    upstream_outputs: dict[str, list[str]] | None = None,
) -> tuple[dict[str, Any], str]:
    if room.get('station_id'):
        raise ValueError('This station requires its native station adapter; it cannot execute as a model room.')
    rid = room["id"]
    safe_out = _safe_board_id(rid)
    outputs = room.get("outputs") or [f"out/{safe_out}.txt"]
    out_path = outputs[0]
    deps_idx: list[int] = []
    room_inputs = list(room.get("inputs") or ["in/task.txt"])
    for raw_dep in room.get("depends_on") or []:
        src_id = _dep_source_id(raw_dep)
        src_idx = idx_by_id[src_id]
        if src_idx not in deps_idx:
            deps_idx.append(src_idx)
        if '.' not in raw_dep and raw_dep in (room.get('dependency_only') or []):
            continue
        up_out = raw_dep.partition('.')[2] or primary_out_by_id.get(src_id)
        if upstream_outputs is not None and up_out not in upstream_outputs.get(src_id, []):
            raise ValueError(f'Connection expects an undeclared output from {src_id}: {up_out}')
        if up_out and up_out not in room_inputs:
            room_inputs.append(up_out)
    lib_id = str(room.get("library_id") or "")
    lib_refs = [lib_id] if _HEX16_RE.fullmatch(lib_id) else []
    readiness = room_readiness(room)
    if readiness['blockers']:
        raise ValueError(f"{rid}: " + ' '.join(readiness['blockers']))
    instructions = readiness['mission']
    if room.get('output_contracts'):
        instructions += '\nExpected deliverables: ' + json.dumps(room['output_contracts'], ensure_ascii=False)
    purpose = str(room.get('purpose') or room.get('label') or rid)
    raw_mission = f"[{purpose}] {instructions} Write the declared outputs: {', '.join(outputs)}."
    if len(raw_mission.encode()) > 1350:
        if starter_files is None:
            raise ValueError('Room instructions need an attached input file; compile this room with starter inputs')
        path = f"in/instructions_{idx_by_id[rid]:02d}.md"
        if path in starter_files and starter_files[path] != instructions:
            raise ValueError('Input path conflicts with a generated instruction artifact: ' + path)
        starter_files[path] = instructions
        room_inputs.append(path)
        raw_mission = f"[{purpose}] Follow the full room instructions in {path}. Write: {', '.join(outputs)}."
    if len(room_inputs) > 16:
        raise ValueError('Room requires more than 16 input artifacts; split it or add an explicit input adapter.')
    model, role = room_model_route(room)
    return {
        "mode": "model",
        "data_classification": room.get('data_classification', 'local-only'),
        "mission": _clip_utf8(raw_mission, 1350),
        "inputs": room_inputs,
        "input_contracts": deepcopy(room.get("input_contracts") or {}),
        "source_directory_outputs": directory_output_requirements(room),
        "outputs": outputs,
        "depends_on": deps_idx,
        "library_ids": lib_refs,
        "phase_refs": [],
        "checks": deepcopy(room.get("checks") or []),
        "constraints": deepcopy(room.get("constraints") or []),
        "output_contracts": deepcopy(room.get('output_contracts') or {}),
        "model": model,
        "soul": role,
    }, out_path


class DungeonMapStore:
    """Non-destructive manager for <runtime_root>/dungeon_map.json + boards/*.json + SQLite sync."""

    def __init__(self, runtime_root: str | Path, *, conversions: Any = None, store: Any = None) -> None:
        self.lock = threading.RLock()
        self.root = Path(runtime_root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.boards_dir = self.root / "boards"
        self.boards_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "dungeon_map.json"
        self.conversions = conversions
        self.store = store
        self.normal_use_summary = None
        self._view = threading.local()

    def _read_disk(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        board = json.loads(self.path.read_text(encoding="utf-8"))
        migrations = {}
        for room in board.get('rooms', []):
            if room.get('id') not in ECC_ROOM_CATALOG:
                continue
            old = room.get('outputs') or []
            if any(not o.startswith('out/') for o in old):
                room['legacy_output_slots'] = old
                room['outputs'] = [_preset_output_path(o) for o in old]
                migrations.update({f"{room['id']}.{o}": f"{room['id']}.{_preset_output_path(o)}" for o in old})
                room['source_directory_outputs'] = {
                    **room.get('source_directory_outputs', {}),
                    **{_preset_output_path(path): path for path in old if path.endswith('/')},
                }
        for room in board.get('rooms', []):
            room['depends_on'] = [migrations.get(d, d) for d in room.get('depends_on', [])]
        return board

    def _write_disk(self, data: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            return self._write_disk_unlocked(data)

    def _write_disk_unlocked(self, data: dict[str, Any]) -> dict[str, Any]:
        data = {k: v for k, v in data.items() if k not in ('run_readiness', 'normal_use_readiness')}
        previous = self._read_disk()
        if previous is not None:
            archive_revision(self.root, previous)
        data = archive_revision(self.root, data)
        payload_bytes = (json.dumps(data, indent=2) + "\n").encode("utf-8")
        tmp = self.path.with_suffix(".new")
        tmp.write_bytes(payload_bytes)
        tmp.replace(self.path)

        bid = _safe_board_id(str(data.get("dungeon_id") or "default"))
        board_file = self.boards_dir / f"{bid}.json"
        board_tmp = board_file.with_suffix(".new")
        board_tmp.write_bytes(payload_bytes)
        board_tmp.replace(board_file)
        from .shared_archive import mirror_board
        mirror_board(board_file, payload_bytes)
        return data

    def _enrich_telemetry(self, data: dict[str, Any]) -> dict[str, Any]:
        enriched = deepcopy(data)
        by_id, by_name = _load_catalog_indexes(self.root)
        by_room: dict[str, list[dict[str, Any]]] = defaultdict(list)
        prog_by_room: dict[str, dict[str, Any]] = {}
        edge_stats_map: dict[tuple[str, str], dict[str, Any]] = {}
        if self.conversions is not None:
            summary = self.conversions.summary(limit=200)
            for rec in summary.get("records") or []:
                by_room[str(rec.get("room_id") or "")].append(rec)
            if hasattr(self.conversions, "path_telemetry_summary"):
                path_tel = self.conversions.path_telemetry_summary(limit=200)
                prog_by_room = {p["node_id"]: p for p in path_tel.get("progressions", [])}
                edge_stats_map = {(e["from_node"], e["to_node"]): e for e in path_tel.get("edges", []) if e.get("outcome") == "pass"}

        rooms = enriched.get("rooms") or []
        for room in rooms:
            rid = room["id"]
            room.update(room_purpose(room))
            room["decision_node_id"] = board_node_id(enriched["dungeon_id"], room)
            room.update(_resolve_room_citation(room, by_id, by_name))
            room["telemetry"] = _apply_room_telemetry(room, by_room.get(rid), prog_by_room.get(rid))

        room_map = {r["id"]: r for r in rooms}
        saved_meta = enriched.get("edge_meta") if isinstance(enriched.get("edge_meta"), dict) else {}
        edge_details = [
            _infer_wire_purpose(room_map[_dep_source_id(str(dep))], dst_room, str(dep), edge_stats_map.get((_dep_source_id(str(dep)), dst_room["id"])), saved_meta.get(f"{_dep_source_id(str(dep))}->{dst_room['id']}"))
            for dst_room in rooms
            for dep in (dst_room.get("depends_on") or [])
            if _dep_source_id(str(dep)) in room_map
        ]
        enriched["edge_details"] = edge_details
        enriched['run_readiness'] = summarize_readiness(enriched)
        if self.normal_use_summary is not None:
            enriched['normal_use_readiness'] = self.normal_use_summary(enriched)
        return enriched

    def load(self) -> dict[str, Any]:
        """Load active dungeon_map.json (initializing default strict-TDD board if missing) with SQLite telemetry."""
        viewed = getattr(self._view, 'board_id', None)
        if viewed is not None:
            return self._enrich_telemetry(self.read_board(viewed))
        data = self._read_disk()
        if data is None:
            data = self._write_disk(build_map_from_profile("ecc_strict_tdd_v1"))
        return self._enrich_telemetry(data)

    @contextmanager
    def viewing(self, board_id: str):
        """Within this thread only, load() reads this saved dungeon as the run source.

        The dungeon open on screen (dungeon_map.json) is never written, so Fox can start a run on any
        saved module while another one stays open.
        """
        bid = _safe_board_id(board_id)
        if not (self.boards_dir / f"{bid}.json").is_file():
            raise ValueError(f"Unknown saved board: {board_id}")
        previous = getattr(self._view, 'board_id', None)
        self._view.board_id = bid
        try:
            yield
        finally:
            self._view.board_id = previous

    def active_summary(self) -> dict[str, Any]:
        """Active dungeon id and room count, without telemetry or qualification work."""
        data = self._read_disk()
        if data is None:
            data = self.load()
        return {'dungeon_id': data['dungeon_id'], 'room_count': len(data.get('rooms') or [])}

    def list_boards(self) -> dict[str, Any]:
        """List all saved boards under <runtime_root>/boards/."""
        active = self.load()
        if not list(self.boards_dir.glob("*.json")):
            self._write_disk(active)
        boards: list[dict[str, Any]] = []
        for path in sorted(self.boards_dir.glob("*.json")):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            boards.append(
                {
                    "board_id": path.stem,
                    "dungeon_id": doc.get("dungeon_id", path.stem),
                    "label": doc.get("label", doc.get("dungeon_id", path.stem)),
                    "room_count": len(doc.get("rooms") or []),
                    "output_artifacts": [artifact for r in doc.get("rooms", []) for artifact in output_artifacts(r)],
                    "source_skill_id": doc.get("source_skill_id"),
                    "updated_at": doc.get("updated_at", ""),
                }
            )
        boards.sort(key=lambda b: b.get("updated_at", ""), reverse=True)
        return {"active_dungeon_id": active.get("dungeon_id"), "boards": boards}

    def fork(self, label: str = '', board_override: dict[str, Any] | None = None) -> dict[str, Any]:
        original = self._read_disk() or self.load()
        fork = fork_board(self.root, original, label)
        if board_override is not None:
            for key, value in board_override.items():
                if key not in ('dungeon_id', 'revision_id', 'parent_revision_id', 'label'):
                    fork[key] = deepcopy(value)
            if label:
                fork['label'] = label
        return self.save(fork)

    def read_board(self, board_id: str) -> dict[str, Any]:
        bid = _safe_board_id(board_id)
        return json.loads((self.boards_dir / f"{bid}.json").read_text(encoding="utf-8"))

    def load_board(self, board_id: str) -> dict[str, Any]:
        """Activate a saved board from <runtime_root>/boards/<board_id>.json."""
        with self.lock:
            return self._load_board(board_id)

    def _load_board(self, board_id: str) -> dict[str, Any]:
        bid = _safe_board_id(board_id)
        board_file = self.boards_dir / f"{bid}.json"
        if not board_file.is_file():
            raise ValueError(f"Unknown saved board: {board_id}")
        data = json.loads(board_file.read_text(encoding="utf-8"))
        self._write_disk(data)
        return self._enrich_telemetry(data)

    def save(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Validate DAG/grid/fields and non-destructively save dungeon_map.json and boards/<id>.json."""
        with self.lock:
            return self._save(payload)

    def create_candidate(self, payload, *, board_id, board_revision_id):
        """Compare and replace the active map under the same lock as ordinary saves."""
        with self.lock:
            active = self.load()
            if (active['dungeon_id'], active['revision_id']) != (board_id, board_revision_id):
                raise ValueError('The active board changed; retain the proposal and review before applying it')
            if (self.boards_dir / (_safe_board_id(payload['dungeon_id']) + '.json')).exists():
                raise ValueError('Candidate board identity already exists; preserve it and create a fresh candidate')
            return self.save(payload)

    def _save(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("dungeon_map payload must be a JSON object")
        did = str(payload.get("dungeon_id") or "").strip()
        if not did or len(did) > 120:
            raise ValueError("dungeon_id must be 1–120 characters")
        raw_rooms = payload.get("rooms")
        _topo_waves(raw_rooms)

        existing = self._read_disk() or {}
        existing_rooms = {r["id"]: r for r in (existing.get("rooms") or []) if isinstance(r, dict) and "id" in r} if existing.get('dungeon_id') == did else {}
        merged_rooms = [_validate_room_fields(r, existing_rooms.get(str(r.get("id") or "").strip())) for r in raw_rooms]

        merged_root = deepcopy(existing) if existing.get("dungeon_id") == did else {}
        for k, v in payload.items():
            if k != "rooms":
                merged_root[k] = deepcopy(v)
        merged_root["dungeon_id"] = did
        if not merged_root.get('what_for'):
            # the module's own line saying what it is for is written beside the level, for whoever chooses a
            # module; a rebuild that does not carry it must not wipe it (found 2026-11-29: every line was gone)
            try:
                kept = json.loads((self.boards_dir / f"{_safe_board_id(did)}.json").read_text(encoding="utf-8")).get('what_for')
            except (OSError, ValueError):
                kept = None
            if isinstance(kept, str) and kept.strip():
                merged_root['what_for'] = kept
        for key in ("private", "air_gapped"):
            if key in merged_root and type(merged_root[key]) is not bool:
                raise ValueError(f"{key} must be true or false")
        if "private" in payload:
            merged_root.pop("air_gapped", None)  # privacy mode replaces the older air-gap key
        merged_root["canvas"] = {"width": _CANVAS_W, "height": _CANVAS_H, "grid": _GRID}
        merged_root["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        merged_root["rooms"] = merged_rooms
        from .appearance import board_appearance
        board_look = board_appearance(merged_root.pop("appearance", None))
        if board_look:
            merged_root["appearance"] = board_look
        from .request_parameters import validate_parameter_binding
        validate_parameter_binding(merged_root)
        if merged_root.get('levels'):
            from .level_api import validate_level_bindings
            validate_level_bindings(merged_root)
        merged_root = self._write_disk(merged_root)
        gate_proof_saved = getattr(self, 'gate_proof_saved', None)  # set by gate_proof_at.attach; None in tests without a service
        if gate_proof_saved is not None:
            gate_proof_saved(merged_root)
        return self._enrich_telemetry(merged_root)

    def apply_preset(self, profile_id: str) -> dict[str, Any]:
        """Switch board layout to a validated topology preset while preserving matching room telemetry."""
        fresh = build_map_from_profile(profile_id)
        existing = self._read_disk() or {}
        old_tel = {
            r["id"]: r.get("telemetry")
            for r in (existing.get("rooms") or [])
            if isinstance(r, dict) and "id" in r and isinstance(r.get("telemetry"), dict)
        }
        for room in fresh["rooms"]:
            if room["id"] in old_tel:
                room["telemetry"] = deepcopy(old_tel[room["id"]])
        self._write_disk(fresh)
        return self._enrich_telemetry(fresh)

    def center(self) -> dict[str, Any]:
        board = self.load()
        rooms = board['rooms']
        cx = (min(r['ui']['x'] for r in rooms) + max(r['ui']['x'] for r in rooms) + 240) / 2
        cy = (min(r['ui']['y'] for r in rooms) + max(r['ui']['y'] for r in rooms) + 104) / 2
        dx, dy = round(cx / 40) * 40, round(cy / 40) * 40
        for room in rooms:
            room['ui'] = {'x': room['ui']['x'] - dx, 'y': room['ui']['y'] - dy}
        return self.save(board)

    def auto_layout(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Recompute Slay-the-Spire wave lane coordinates for all rooms and save cleanly."""
        current = self.save(payload) if payload is not None else self.load()
        _assign_wave_positions(current["rooms"])
        return self.save(current)

    def from_skill(self, library: Any, item_id: str, *, attach_gates: bool = False) -> dict[str, Any]:
        """Make one source-anchored board room per workflow step, with optional guards."""
        res = decompose_library_skill(library, item_id)
        comp = res["compiled"]
        skill_name = comp["skill_name"]
        board_id = f"skill_{_safe_board_id(skill_name)[:60]}_{comp['source_sha256'][:12]}"
        rooms = []
        for index, step in enumerate(comp['rooms'], 1):
            rid = f"S{comp['source_sha256'][:8]}_{index:02d}"
            prior = rooms[-1] if rooms else None
            rooms.append({
                'id': rid,
                'label': step['label'],
                'skill': f"{skill_name}/step-{index:02d}",
                'library_id': item_id,
                'source_skill': skill_name,
                'source_author': comp['source_author'],
                'source_path': comp['source'],
                'source_sha256': comp['source_sha256'],
                'source_line_start': step['source_line_start'],
                'source_line_end': step['source_line_end'],
                'instructions': step['instructions'],
                'description': step['instructions'],
                'model_tier': 'system_1_local',
                'sandbox': 'ro',
                'depends_on': [f"{prior['id']}.{prior['outputs'][0]}"] if prior else [],
                'outputs': step['outputs'],
                'exit_gate': _clip_utf8(step['instructions'], 700),
                'ui': {'x': 40, 'y': 40},
                'telemetry': {'status': 'idle', 'last_turns': 0, 'andon': None, 'conversion_count': 0},
            })
        if attach_gates:
            last = rooms[-1]
            for gate_id in ('R6_scope_guard', 'R7_security_shield'):
                rooms.append(_default_room_entry(gate_id, [f"{last['id']}.{last['outputs'][0]}"], 40, 40))
        _assign_wave_positions(rooms)

        board = {
            "dungeon_id": board_id,
            "label": f"Skill · {skill_name}",
            "source_skill_id": item_id,
            "source_skill_name": skill_name,
            "source_sha256": comp["source_sha256"],
            "source_author": comp["source_author"],
            "source_version": comp["source_version"],
            "source_markdown": comp["source_markdown"],
            "compiler_version": comp["compiler_version"],
            "decomposition_status": comp["decomposition_status"],
            "canvas": {"width": _CANVAS_W, "height": _CANVAS_H, "grid": _GRID},
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "rooms": rooms,
        }
        board = self._write_disk(board)
        return self._enrich_telemetry(board)

    def from_module(self, library: Any, module_id: str, *, room_id: str | None = None) -> dict[str, Any]:
        module = library.candidate(module_id)
        board = module_board(module, room_id=room_id)
        if (self.boards_dir / f"{board['dungeon_id']}.json").is_file():
            return self.load_board(board['dungeon_id'])
        _assign_wave_positions(board['rooms'])
        return self.save(board)

    def add_module_room(self, library: Any, module_id: str, *, room_id: str | None = None, after_room_id: str | None = None) -> dict[str, Any]:
        module = library.candidate(module_id)
        blueprint = module_board(module, room_id=room_id)
        if len(blueprint['rooms']) != 1:
            raise ValueError('Choose a single room to place on the current map')
        board = self._read_disk() or self.load()
        added = blueprint['rooms'][0]
        if any(r['id'] == added['id'] for r in board['rooms']):
            added['id'] += '_' + uuid.uuid4().hex[:6]
        anchor = next((r for r in board['rooms'] if r['id'] == after_room_id), None)
        added['ui'] = {'x': (anchor or {}).get('ui', {}).get('x', 40),
                       'y': (anchor or {}).get('ui', {}).get('y', 40) + 160}
        while any(abs(r['ui']['x'] - added['ui']['x']) < 240 and abs(r['ui']['y'] - added['ui']['y']) < 140 for r in board['rooms']):
            added['ui']['y'] += 160
        board['rooms'].append(added)
        return self.save(board)

    def fork_room(self, room_id: str, **changes) -> dict[str, Any]:
        board = self._read_disk() or self.load()
        original = next((r for r in board['rooms'] if r['id'] == room_id), None)
        if original is None:
            raise ValueError('Unknown room on active board')
        adapted = adapt_room(original, **changes)
        adapted['parent_room_id'] = room_id
        adapted['id'] = f"fork_{uuid.uuid4().hex[:12]}"
        adapted['ui'] = {'x': 40, 'y': 40}
        fork = {k: deepcopy(v) for k, v in board.items() if k not in ('rooms', 'revision_id', 'edge_details', 'edge_meta')}
        fork.update({'dungeon_id': f"room_{adapted['id']}", 'label': changes['label'], 'rooms': [adapted],
                     'parent_board_id': board['dungeon_id'], 'parent_revision_id': board.get('revision_id'),
                     'qualification': 'FORK_UNTESTED', 'workflow_eligible': False})
        return self.save(fork)

    def compile_to_draft(self, designer: Any, *, map_override: dict[str, Any] | None = None, starter_overrides: dict[str, str] | None = None) -> dict[str, Any]:
        """Compile the current dungeon_map DAG into an unapproved DungeonDesigner DRAFT."""
        data = self.save(map_override) if map_override is not None else self.load()
        if data.get('levels'):
            from .level_compiler import compile_level_board
            return compile_level_board(data, designer, starter_overrides=starter_overrides)
        _, ordered = _topo_waves(data["rooms"])
        if any(room.get('entered_by') is not None for room in data['rooms']):
            raise ValueError('This module has rooms a script decides whether to enter. Run it as a request (Test or normal use); a plain draft cannot hold it.')
        if any(room.get('made_rooms') is not None for room in data['rooms']):
            raise ValueError('This module has a room whose copies are made by script as it runs. Run it as a request (Test or normal use); a plain draft cannot hold it.')
        if len(ordered) > 256:
            raise ValueError('This module has more than 256 rooms. Open a single room from the library or split it into levels before execution.')
        idx_by_id = {room["id"]: idx for idx, room in enumerate(ordered, start=1)}

        starter_files: dict[str, str] = {
            "in/task.txt": (
                f"DungeonBoard execution target: {data['dungeon_id']}\n"
                f"Rooms: {', '.join(r['id'] for r in ordered)}\n"
                "Supply task inputs and independent acceptance checks before admission.\n"
            )
        }
        starter_files.update(deepcopy(data.get("starter_files") or {}))
        for path, text in (starter_overrides or {}).items():
            if not isinstance(path, str) or not path.startswith('in/') or not isinstance(text, str):
                raise ValueError('Request inputs must be named text artifacts under in/')
            starter_files[path] = text
        draft_rooms: list[dict[str, Any]] = []
        primary_out_by_id: dict[str, str] = {}
        for room in ordered:
            sid = room.get("station_id")
            if sid:
                entry, out_path = _compile_station_room(room, sid)
                controls = [dep for dep in room.get('depends_on', []) if '.' not in dep and dep in (room.get('dependency_only') or [])]
                artifact_room = {**room, 'depends_on': [dep for dep in room.get('depends_on', []) if dep not in controls]}
                entry['inputs'], entry['depends_on'] = bind_gate_inputs(artifact_room, sid, idx_by_id, {r['id']: r['outputs'] for r in ordered}, starter_files)
                entry['depends_on'] = sorted(set(entry['depends_on']) | {idx_by_id[dep] for dep in controls})
            else:
                entry, out_path = _compile_model_room(room, idx_by_id, primary_out_by_id, starter_files=starter_files, upstream_outputs={r['id']: r['outputs'] for r in ordered})
            primary_out_by_id[room["id"]] = out_path
            draft_rooms.append(entry)

        draft = designer.compose_from_phases(
            f"DungeonBoard ({data['dungeon_id']}): {len(ordered)} rooms",
            rooms=draft_rooms,
            starter_files=starter_files,
        )
        draft["board_revision_id"] = data.get("revision_id")
        draft["board_room_map"] = {f"room_{i:02d}": r["id"] for i, r in enumerate(ordered, start=1)}
        draft = designer.write(draft)
        return {
            "draft": draft,
            "dungeon_id": data["dungeon_id"],
            "room_order": [r["id"] for r in ordered],
            "requires_operator_checks": True,
        }

    def test_single_room(
        self, designer, room_id, *, task_input='', check_kind='non_empty',
        check_expected=None, board_override=None,
    ):
        """Compatibility entry: run the preserved contract through the real tester."""
        if board_override is not None or check_expected is not None or check_kind != 'non_empty':
            raise ValueError('Room Tester preserves the original gates. Edit a versioned room contract before testing; one-off gate overrides are unsupported.')
        record = designer.service.requests.prepare(task_input, mode='test', test_room_ids=[room_id])
        return designer.service.requests.run(record['request_id'])

    def save_edge_meta(self, edge_key: str, *, purpose: str = "", explanation: str = "") -> dict[str, Any]:
        """Persist custom purpose pill and connection explanation for a board wire."""
        clean_key = str(edge_key or "").strip()
        if "->" not in clean_key or len(clean_key) > 160:
            raise ValueError("edge_key must be formatted as FROM_ID->TO_ID")
        board = self._read_disk() or build_map_from_profile("ecc_strict_tdd_v1")
        meta = dict(board.get("edge_meta") or {})
        meta[clean_key] = {
            "purpose": str(purpose or "").strip()[:40],
            "explanation": str(explanation or "").strip()[:500],
        }
        board["edge_meta"] = meta
        board = self._write_disk(board)
        return self._enrich_telemetry(board)

    def _read_job_events_for_room(self, room_id: str) -> list[dict[str, Any]]:
        job_events: list[dict[str, Any]] = []
        jobs_dir = self.root / "jobs"
        if not jobs_dir.is_dir():
            return job_events
        for jdir in sorted(jobs_dir.glob("dng_*"), key=lambda p: p.stat().st_mtime, reverse=True)[:10]:
            ev_file = jdir / "events.jsonl"
            if not ev_file.is_file():
                continue
            for line in ev_file.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if item.get("room_id") == room_id:
                    job_events.append({"job_id": jdir.name, **item})
        return job_events[-15:]

    def _read_pf_steps_for_room(self, room_id: str) -> list[dict[str, Any]]:
        pf_steps: list[dict[str, Any]] = []
        runs_dir = self.root / "pathfinder" / "runs"
        if not runs_dir.is_dir():
            return pf_steps
        for pfile in sorted(runs_dir.glob("pf_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:10]:
            try:
                doc = json.loads(pfile.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for step in doc.get("trace") or []:
                if step.get("room_id") == room_id or step.get("reverted_to") == room_id:
                    pf_steps.append({"run_id": doc.get("run_id", pfile.stem), **step})
        return pf_steps[-15:]

    def inspect_room(self, room_id: str) -> dict[str, Any]:
        """Return full drill-down room internals, citations, wire purposes, and failure details."""
        clean_id = str(room_id or "").strip()
        board = self.load()
        room = next((r for r in board.get("rooms") or [] if r.get("id") == clean_id), None)
        if room is None:
            raise ValueError(f"Unknown room on active board: {room_id}")

        edge_details = board.get("edge_details") or []
        incoming = [e for e in edge_details if e.get("to_id") == clean_id]
        outgoing = [e for e in edge_details if e.get("from_id") == clean_id]

        conv = self.conversions.summary(limit=100) if self.conversions else {"records": [], "candidate_rules": []}
        records = [r for r in conv.get("records", []) if r.get("room_id") == clean_id][:15]
        rules = [r for r in conv.get("candidate_rules", []) if r.get("room_id") == clean_id][:15]
        path_tel = self.conversions.path_telemetry_summary(limit=100) if (self.conversions and hasattr(self.conversions, "path_telemetry_summary")) else {"progressions": []}
        progression = next((p for p in path_tel.get("progressions", []) if p.get("node_id") == clean_id), None)
        job_events = self._read_job_events_for_room(clean_id)
        pf_steps = self._read_pf_steps_for_room(clean_id)

        tel = room.get("telemetry") or {}
        has_failure = bool(
            tel.get("status") in ("fail", "warn")
            or any(r.get("resulting_state") == "ANDON_TRIPPED" for r in records[:3])
            or any(s.get("rolled_back") for s in pf_steps[-5:])
        )
        failure_summary = str(tel.get("failure_reason") or tel.get("andon") or "")
        if not failure_summary:
            rb = next((s for s in reversed(pf_steps) if s.get("rolled_back")), None)
            if rb:
                failure_summary = str(rb.get("message") or "Pathfinder rolled back this room.")

        return {
            "dungeon_id": board.get("dungeon_id"),
            "room": {**room, **room_purpose(room)},
            "readiness": room_readiness(room),
            "incoming_edges": incoming,
            "outgoing_edges": outgoing,
            "conversion_records": records,
            "candidate_rules": rules,
            "progression": progression,
            "job_events": job_events,
            "pathfinder_steps": pf_steps,
            "has_failure": has_failure,
            "failure_summary": failure_summary,
        }
