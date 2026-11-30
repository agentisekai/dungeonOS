"""Doc 07 Pathfinder / Scout Runner, APFS Checkpoint Rollbacks, and Crystallizer.

Constrains agent autonomy at each turn to discrete, dependency-eligible rooms,
non-failure Librarian/Researcher knowledge handoffs, or FINISH_DUNGEON exit checks.
Uses APFS copy-on-write (`cp -cR`) checkpoints on macOS with `shutil.copytree` fallback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Callable
import uuid

from dsh.contracts import ArtifactBlob, RoomContract, RoomManifest, validate_safe_rel_path
from dsh.node_runner import NodeDaemon

from .declarative_gates import check_constraints, check_files, validate_checks, validate_constraints
from .sandbox import HardenedDockerBackend
from .stations import get_station
from .room_readiness import effective_inputs, room_readiness
from .worker import checked_path, decode_files
from .artifact_protocol import ArtifactProtocolError
from .pathfinder_usage import ModelCallLimit, measured_generate, RunModelUsage
from .subdungeons import run_librarian_subdungeon, run_researcher_subdungeon

SCOUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["ENTER_ROOM", "REQUEST_INFO", "FINISH_DUNGEON"]},
        "room_id": {"type": "string"},
        "role": {"type": "string", "enum": ["librarian", "researcher"]},
        "query": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["action"],
    "additionalProperties": False,
}

_SAFE_RUN_ID = re.compile(r"pf_[a-f0-9]{12}")


def _scout_path(raw: str, prefix: str) -> str:
    validate_safe_rel_path(raw)
    if not raw.startswith(prefix):
        raise ValueError("Scout artifact must be under " + prefix)
    return raw


def _scout_model_route(config, room_cfg):
    from .models import room_model_route
    if 'source_room' in room_cfg:
        return room_model_route(room_cfg['source_room'])
    # Legacy direct callers have no board contract; retain their injected route defaults.
    alias = config.get('default_model', 'local-worker')
    if room_cfg.get('model_tier') == 'player_2' and 'local-reviewer' in config.get('models', {}):
        alias = 'local-reviewer'
    return alias, 'room-reviewer' if alias == 'local-reviewer' else 'room-worker'


def _room_worker(config, room_cfg):
    """Which worker a model room is played by: alias, model and endpoint as configured when the run started."""
    alias, _role = _scout_model_route(config, room_cfg)
    route = (config.get('models') or {}).get(alias) or {}
    return {'alias': alias, 'model': route.get('model'), 'endpoint': route.get('endpoint')}


def _source_checks(room, outputs, overrides):
    checks = deepcopy(room.get('checks') or [])
    validate_checks(checks, outputs, inputs=_scout_contract_inputs(room))
    if room['id'] in overrides and overrides[room['id']] != checks:
        raise ValueError('Scout cannot override original room acceptance checks')
    return checks


def _source_constraints(room, outputs):
    """The room's extra locks, as saved with it. Pathfinder enforces them exactly as a normal run does."""
    constraints = deepcopy(room.get('constraints') or [])
    if constraints:
        validate_constraints(constraints, outputs, _scout_contract_inputs(room))
    return constraints


def _scout_contract_inputs(room):
    inputs = list(effective_inputs(room))
    if not room.get('inputs'):
        inputs.extend(str(dep).partition('.')[2] for dep in room.get('depends_on', []) if '.' in str(dep))
    return list(dict.fromkeys(inputs))


def _stage_scout_inputs(base, payload, goal, intake=None):
    from .source_fidelity import CREDENTIAL_PATTERN
    files = payload.get('starter_files') or {}
    if not isinstance(files, dict) or len(files) > 16:
        raise ValueError('Declare at most 16 named Scout starter files')
    staged = {'in/task.txt': str(payload.get('task_input') or goal)}
    for rel, content in files.items():
        staged[_scout_path(rel, 'in/')] = str(content)
    if any(CREDENTIAL_PATTERN.search(text) for text in [goal, *staged.values()]):
        raise ValueError('Credential-like material must be removed before Scout testing')
    if intake is not None:
        intake._validate_sources({'goal': goal, **staged})
    if sum(len(text.encode('utf-8')) for text in staged.values()) > 2 * 1024 * 1024:
        raise ValueError('Scout inputs exceed two MiB')
    for rel, text in staged.items():
        target = base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode('utf-8'))


def _crystallized_room(src, rid, index):
    original = src.get('source_room')
    if not isinstance(original, dict) or original.get('id') != rid:
        raise ValueError('Legacy Scout run lacks its complete room contract; retest before crystallizing')
    room = deepcopy(original)
    room.update(qualification='CRYSTALLIZED_UNTESTED', workflow_eligible=False,
                ui={'x': 80 + index * 280, 'y': 160})
    return room


def _scout_blobs(room_cfg, attempt_dir, limit):
    result = []
    if not isinstance(room_cfg.get('inputs'), list) or len(room_cfg['inputs']) > 16:
        raise ValueError('Declare at most 16 named Scout room inputs')
    for rel in room_cfg['inputs']:
        _scout_path(rel, 'in/' if rel.startswith('in/') else 'out/')
        path = checked_path(attempt_dir, rel)
        if not path.is_file():
            raise ValueError('CORD_MISSING_CONTEXT: ' + rel)
        if path.stat().st_size > limit:
            raise ValueError('CORD_CAPACITY_HELP: split or extract the declared Scout input')
        result.append((rel, path.read_bytes()))
    if sum(len(raw) for _name, raw in result) > limit:
        raise ValueError('CORD_CAPACITY_HELP: split the declared Scout inputs')
    return result


def _scout_context(room_cfg, attempt_dir, limit):
    return {name: raw.decode('utf-8') for name, raw in _scout_blobs(room_cfg, attempt_dir, limit)}


def _stage_research_sources(base, sources, intake):
    from .source_fidelity import CREDENTIAL_PATTERN
    if not isinstance(sources, list) or len(sources) > 32:
        raise ValueError('Stage at most 32 named research sources')
    staged = {}
    for index, source in enumerate(sources, 1):
        if not isinstance(source, dict):
            raise ValueError('Research source must contain a name and text')
        raw_name = str(source.get('name') or f'source_{index}.md')
        name = _safe_segment(raw_name)
        if not name.endswith(('.md', '.txt', '.json')):
            name += '.md'
        text = str(source.get('content') or '')
        rel = 'research_sources/' + name
        if rel in staged or len(text.encode()) > 256 * 1024 or CREDENTIAL_PATTERN.search(text + '\n' + raw_name):
            raise ValueError('Research sources need distinct names, bounded text and no credential-like material')
        staged[rel] = text
    if sum(len(text.encode()) for text in staged.values()) > 2 * 1024 * 1024:
        raise ValueError('Staged research sources exceed two MiB')
    intake._validate_sources(staged)
    for rel, text in staged.items():
        target = checked_path(base, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')


@dataclass
class PathfinderState:
    checkpoint_room_id: str | None = None
    checkpoint_dir: Path | None = None
    completed_rooms: list[str] = field(default_factory=list)
    step_count: int = 0
    last_information: dict[str, Any] | None = None
    max_steps: int = 12


def clone_checkpoint(src: Path, dst: Path) -> tuple[Path, str]:
    """Create a clean isolated workspace checkpoint using APFS CoW when available."""
    src_path = Path(src).resolve(strict=True)
    if not src_path.is_dir():
        raise ValueError(f"Checkpoint source is not a directory: {src}")
    dst_path = Path(dst)
    if dst_path.exists():
        shutil.rmtree(dst_path)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["cp", "-cR", str(src_path), str(dst_path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode == 0 and dst_path.is_dir():
        return dst_path, "apfs_cow"
    if dst_path.exists():
        shutil.rmtree(dst_path)
    shutil.copytree(src_path, dst_path, symlinks=False)
    return dst_path, "copytree"


def clone_checkpoint_path(src: Path, dst: Path) -> Path:
    """Doc 07 convenience wrapper returning only the cloned checkpoint Path."""
    path, _method = clone_checkpoint(src, dst)
    return path


def _safe_segment(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(raw or "item")).strip("._-")
    return cleaned[:48] or "room"


def _handle_info_handoff(
    decision: dict[str, Any],
    state: PathfinderState,
    run_librarian: Callable[[str, Path], tuple[bool, str]],
    run_researcher: Callable[[str, Path], tuple[bool, str]],
) -> tuple[str | None, dict[str, Any]]:
    target = str(decision.get("role") or "librarian").strip().lower()
    query = str(decision.get("query") or "").strip()
    if target not in ("librarian", "researcher"):
        target = "librarian"
    research_input = decision.get('research_input') if target == 'researcher' else None
    if target == 'librarian':
        ok, msg = run_librarian(query, state.checkpoint_dir)
    elif research_input:
        ok, msg = run_researcher(query, state.checkpoint_dir, research_input=research_input)
    else:
        ok, msg = run_researcher(query, state.checkpoint_dir)
    input_receipt = {'research_input': research_input} if research_input else {}
    if ok and research_input:
        staged = checked_path(state.checkpoint_dir, research_input)
        input_receipt['research_input_sha256'] = hashlib.sha256(staged.read_bytes()).hexdigest()
    next_failure = None if ok else f"INFO_SUBDUNGEON_INCOMPLETE[{target}]: {msg}"
    return next_failure, {
        "step": state.step_count,
        "action": "REQUEST_INFO",
        "role": target,
        "query": query,
        **input_receipt,
        "ok": bool(ok),
        "message": str(msg)[:400],
        "checkpoint_room_id": state.checkpoint_room_id,
    }


def _required_room_ids(required, rooms):
    if not isinstance(required, (list, tuple)) or any(not isinstance(rid, str) or rid not in rooms for rid in required):
        raise ValueError('Required Scout rooms must name declared room IDs')
    return tuple(dict.fromkeys(required))


def _finish_check(state, run_exit_test, required_rooms):
    missing = sorted(set(required_rooms) - set(state.completed_rooms))
    if missing:
        return False, 'Required rooms have not passed: ' + ', '.join(missing)
    return run_exit_test(state.checkpoint_dir)


def _handle_finish(
    dungeon_id: str,
    state: PathfinderState,
    run_exit_test: Callable[[Path], tuple[bool, str]],
    log_conversion: Callable[[str, str, str, str], None],
    required_rooms: tuple[str, ...] = (),
) -> tuple[bool, str | None, dict[str, Any]]:
    level_ok, level_msg = _finish_check(state, run_exit_test, required_rooms)
    ev = {
        "step": state.step_count,
        "action": "FINISH_DUNGEON",
        "ok": bool(level_ok),
        "message": str(level_msg)[:400],
        "checkpoint_room_id": state.checkpoint_room_id,
    }
    if level_ok:
        return True, None, ev
    err = f"LEVEL_TEST_FAILED: {level_msg}"
    log_conversion(dungeon_id, "LEVEL_EXIT", err, "re-enter_pathfinder_from_checkpoint")
    return False, err, ev


def _handle_enter_room(
    dungeon_id: str,
    choice: str,
    eligible: list[str],
    state: PathfinderState,
    ckpt_root: Path,
    run_room: Callable[[str, Path], tuple[bool, str]],
    log_conversion: Callable[[str, str, str, str], None],
) -> tuple[str | None, str | None, dict[str, Any]]:
    if choice not in eligible:
        err = f"INVALID_ROOM_CHOICE: '{choice}' not eligible from {state.completed_rooms}"
        return err, None, {
            "step": state.step_count,
            "action": "ENTER_ROOM",
            "room_id": choice,
            "ok": False,
            "rolled_back": False,
            "message": err,
            "checkpoint_room_id": state.checkpoint_room_id,
        }
    attempt_target = ckpt_root / f"{_safe_segment(dungeon_id)}_step_{state.step_count}_{_safe_segment(choice)}"
    began = time.monotonic()
    attempt_dir, clone_method = clone_checkpoint(state.checkpoint_dir, attempt_target)
    cloned = time.monotonic()
    room_ok, room_msg = run_room(choice, attempt_dir)
    # where the time went: copying the checkpoint, the whole room, and inside it the work and the gate
    seconds = {'clone': round(cloned - began, 3), 'room': round(time.monotonic() - cloned, 3),
               **(getattr(run_room, 'timings', {}).get(choice) or {})}
    if room_ok:
        state.checkpoint_room_id = choice
        state.checkpoint_dir = attempt_dir
        if choice not in state.completed_rooms:
            state.completed_rooms.append(choice)
        return None, clone_method, {
            "step": state.step_count,
            "action": "ENTER_ROOM",
            "room_id": choice,
            "ok": True,
            "rolled_back": False,
            "clone_method": clone_method,
            "seconds": seconds,
            "checkpoint_dir": str(attempt_dir),
            "message": str(room_msg)[:400],
            "checkpoint_room_id": choice,
        }
    err = f"ROOM_TEST_FAILED[{choice}]: {room_msg}"
    log_conversion(dungeon_id, choice, err, f"reset_to:{state.checkpoint_room_id}")
    reply = _refused_reply_sha(attempt_dir)
    return err, clone_method, {**({"reply_sha256": reply} if reply else {}),
        "step": state.step_count,
        "action": "ENTER_ROOM",
        "room_id": choice,
        "ok": False,
        "rolled_back": True,
        "clone_method": clone_method,
        "seconds": seconds,
        "reverted_to": state.checkpoint_room_id,
        "message": str(room_msg)[:400],
        "checkpoint_room_id": state.checkpoint_room_id,
    }


def _refused_reply_sha(attempt_dir):
    """Fingerprint of the model reply a refused room gave (setting script_fixable_replies); None for scripts."""
    try:
        receipt = json.loads((Path(attempt_dir) / ".model-response-receipt.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    source = receipt.get("source_response") if isinstance(receipt, dict) else None
    sha = (source or {}).get("source_response_sha256") if isinstance(source, dict) else None
    sha = sha or (receipt.get("sha256") if isinstance(receipt, dict) else None)
    return sha if isinstance(sha, str) else None


def _script_fixable(config):
    from .artifact_shapes import script_fixable_on
    return script_fixable_on(config)


def _eligible_rooms(rooms, completed):
    return [rid for rid, cfg in rooms.items()
            if all(req in completed for req in cfg.get('requires_completed_rooms', ()))]


def _review_decision(callback, decision, rooms, eligible, state, policy, root):
    from .pathfinder_preflight import preflight, review_target
    if decision['action'] == 'ENTER_ROOM' and decision.get('room_id') not in eligible:
        return True, decision, None, None  # Existing room handler records ineligible choices.
    try:
        stage, target, enabled = review_target(decision, rooms, state.completed_rooms, policy)
    except ValueError as error:
        failure = 'INVALID_PATHFINDER_ACTION: ' + str(error)
        return False, decision, failure, {'step': state.step_count, 'action': 'INVALID_ACTION',
                                         'ok': False, 'message': failure}
    if not callback or not enabled:
        return True, decision, None, None
    destination = root / '.goldfish' / ('step_' + str(state.step_count))
    approved, note, rewritten, event = preflight(callback, stage, state.checkpoint_dir,
                                                target, destination, state.step_count)
    if not approved:
        return False, decision, 'GOLDFISH_' + stage + '_REJECTED: ' + note, event
    if rewritten:
        decision = {**decision, 'query': rewritten['query']}
    return True, decision, None, event


def _goldfish_summary(trace, configured):
    reviews = [event for event in trace if event['action'] == 'GOLDFISH_PREFLIGHT']
    return {'configured': configured, 'reviews': len(reviews),
            'rejected': sum(not event['ok'] for event in reviews), 'gate_authority': False}


def _publish_progress(callback, state, trace, phase, decision=None):
    if callback is not None:
        callback({'progress_phase': phase, 'active_room_id': (decision or {}).get('room_id') if phase == 'running_room' else None,
                  'steps': state.step_count, 'completed_rooms': list(state.completed_rooms),
                  'checkpoint_room_id': state.checkpoint_room_id, 'checkpoint_dir': str(state.checkpoint_dir),
                  'trace': deepcopy(trace)})


def _frontier_gate_hold(event, rejected, blocked):
    if event['ok']:
        rejected.clear()
        blocked.clear()
        return False
    message = event['message']
    if not event['rolled_back'] or not message.startswith(('Acceptance check rejected:', 'Skill constraint ')):
        return False
    room_id = event['room_id']
    previous = rejected.get(room_id)
    rejected[room_id] = message
    if previous != message:
        return False
    blocked.add(room_id)
    return True


def _scout_outcome_status(action, frontier_only, research_held, stop_on_failure, last_failure):
    if frontier_only and action == 'FINISH_DUNGEON':
        return 'exit_failed'
    if action == 'SCOUT_ERROR':
        return 'decision_failed'
    if action in ('ANDON', 'MODEL_BUDGET') or research_held or (stop_on_failure and last_failure):
        return 'held'
    return 'max_steps_exceeded'


def run_pathfinder_dungeon(
    dungeon_id: str,
    base_repo: Path,
    rooms_by_id: dict[str, dict[str, Any]],
    choose_next_room: Callable[[PathfinderState, list[str], str | None], dict[str, Any]],
    run_room_and_test: Callable[[str, Path], tuple[bool, str]],
    run_librarian_subdungeon_fn: Callable[[str, Path], tuple[bool, str]],
    run_researcher_subdungeon_fn: Callable[[str, Path], tuple[bool, str]],
    run_dungeon_exit_test: Callable[[Path], tuple[bool, str]],
    clone_fn: Callable[[Path, Path], Any] = clone_checkpoint,
    log_conversion: Callable[[str, str, str, str], None] = lambda *_a: None,
    *,
    max_steps: int = 12,
    checkpoint_root: Path | None = None,
    required_rooms: tuple[str, ...] = (),
    module_spec: dict | None = None,
    run_goldfish_preflight: Callable[[str, Path, dict], tuple[bool, str, dict | None]] | None = None,
    progress_callback: Callable[[dict], None] | None = None,
    stop_on_failure: bool = False,
    frontier_only: bool = False,
    stop_repeated_reply: bool = False,
) -> dict[str, Any]:
    """Execute a checkpointed Pathfinder Scout run with rollbacks and gated sub-dungeons."""
    required_rooms = _required_room_ids(required_rooms, rooms_by_id)
    from .pathfinder_preflight import module_policy
    policy = module_policy(module_spec)
    ckpt_root = Path(checkpoint_root or Path(base_repo).parent)
    start_dst = ckpt_root / f"{_safe_segment(dungeon_id)}_ckpt_start"
    start_res = clone_fn(Path(base_repo), start_dst)
    start_dir, init_method = start_res if isinstance(start_res, tuple) else (Path(start_res), "custom")

    state = PathfinderState(checkpoint_room_id="START", checkpoint_dir=start_dir, max_steps=max(1, min(int(max_steps), 513)))
    last_failure: str | None = None
    trace: list[dict[str, Any]] = []
    passed_path: list[str] = []
    clone_methods: list[str] = [str(init_method)]
    rollbacks = 0
    info_handoffs = 0
    exit_attempts = 0

    research_held = False
    rejected, blocked = {}, set()
    refused_replies = {}  # room id -> fingerprint of its last refused reply (stop_repeated_reply)
    try:
        while state.step_count < state.max_steps and not (stop_on_failure and last_failure):
            state.step_count += 1
            eligible = _eligible_rooms(rooms_by_id, state.completed_rooms)
            if frontier_only:
                eligible = [rid for rid in eligible if rid not in state.completed_rooms and rid not in blocked]
                trace.append({'step': state.step_count, 'action': 'FRONTIER', 'eligible_room_ids': eligible,
                              'checkpoint_room_id': state.checkpoint_room_id})
            _publish_progress(progress_callback, state, trace, 'choosing_next_step')
            decision = ({'action': 'FINISH_DUNGEON'} if frontier_only and not eligible else
                        _checked_decision(choose_next_room, state, eligible, last_failure))
            action = str(decision.get("action") or ("ENTER_ROOM" if decision.get("room_id") else "")).strip().upper()
            decision = {**decision, 'action': action}

            if action == 'SCOUT_ERROR':
                last_failure = decision['reason']
                trace.append(decision)
                break

            if frontier_only and eligible and action != 'ENTER_ROOM':
                last_failure = 'INVALID_PATHFINDER_ACTION: select a room on the current frontier'
                trace.append({'step': state.step_count, 'action': 'INVALID_ACTION', 'ok': False,
                              'message': last_failure})
                continue

            _publish_progress(progress_callback, state, trace, 'reviewing_proposal', decision)
            approved, decision, failure, review_event = _review_decision(
                run_goldfish_preflight, decision, rooms_by_id, eligible, state, policy, ckpt_root)
            if review_event:
                trace.append(review_event)
            if not approved:
                last_failure = failure
                _publish_progress(progress_callback, state, trace, 'proposal_held', decision)
                continue

            if action == "REQUEST_INFO":
                info_handoffs += 1
                _publish_progress(progress_callback, state, trace, 'retrieving_context', decision)
                last_failure, ev = _handle_info_handoff(decision, state, run_librarian_subdungeon_fn, run_researcher_subdungeon_fn)
                trace.append(ev)
                state.last_information = ev
                if last_failure and decision.get('research_input'):
                    research_held = True
                    break
                continue

            if action == "FINISH_DUNGEON":
                exit_attempts += 1
                _publish_progress(progress_callback, state, trace, 'checking_exit', decision)
                cleared, last_failure, ev = _handle_finish(dungeon_id, state, run_dungeon_exit_test, log_conversion, required_rooms)
                trace.append(ev)
                if cleared:
                    return {
                        "status": "cleared",
                        "path": passed_path,
                        "completed_rooms": list(state.completed_rooms),
                        "steps": state.step_count,
                        "checkpoint_room_id": state.checkpoint_room_id,
                        "checkpoint_dir": str(state.checkpoint_dir),
                        "rollbacks": rollbacks,
                        "info_handoffs": info_handoffs,
                        "exit_attempts": exit_attempts,
                        "clone_methods": sorted(set(clone_methods)),
                        "trace": trace,
                        'goldfish': _goldfish_summary(trace, run_goldfish_preflight is not None),
                    }
                if frontier_only:
                    break
                continue

            choice = str(decision.get("room_id") or "").strip()
            phase = 'running_room' if choice in eligible else 'proposal_held'
            _publish_progress(progress_callback, state, trace, phase, decision)
            last_failure, method, ev = _handle_enter_room(
                dungeon_id, choice, eligible, state, ckpt_root, run_room_and_test, log_conversion
            )
            if method:
                clone_methods.append(method)
            if ev.get("ok"):
                passed_path.append(choice)
            elif ev.get("rolled_back"):
                rollbacks += 1
            trace.append(ev)
            if frontier_only and _frontier_gate_hold(ev, rejected, blocked) and len(eligible) == 1:
                action = 'ANDON'
                trace.append({'step': state.step_count, 'action': action, 'room_id': choice, 'ok': False,
                              'message': 'Same gate rejected twice at the current checkpoint: ' + ev['message'],
                              'checkpoint_room_id': state.checkpoint_room_id})
                break
            if stop_repeated_reply and not ev.get('ok') and ev.get('reply_sha256'):
                if refused_replies.get(choice) == ev['reply_sha256']:
                    action = 'ANDON'
                    last_failure = ('SAME_REPLY_REFUSED_TWICE[' + choice + ']: the model gave byte for byte the reply '
                                    'it gave on its last refused try; not asked the same way again. ' + ev['message'])
                    trace.append({'step': state.step_count, 'action': action, 'room_id': choice, 'ok': False,
                                  'message': last_failure[:600], 'checkpoint_room_id': state.checkpoint_room_id})
                    break
                refused_replies[choice] = ev['reply_sha256']
    except ModelCallLimit as error:
        action = 'MODEL_BUDGET'
        last_failure = str(error)
        trace.append({'step': state.step_count, 'action': action, 'stage': error.stage, 'ok': False,
                      'message': last_failure, 'checkpoint_room_id': state.checkpoint_room_id})

    return {
        "status": _scout_outcome_status(action, frontier_only, research_held, stop_on_failure, last_failure),
        "path": passed_path,
        "completed_rooms": list(state.completed_rooms),
        "last_checkpoint": state.checkpoint_room_id,
        "checkpoint_dir": str(state.checkpoint_dir),
        "steps": state.step_count,
        "last_error": last_failure,
        "rollbacks": rollbacks,
        "info_handoffs": info_handoffs,
        "exit_attempts": exit_attempts,
        "clone_methods": sorted(set(clone_methods)),
        "trace": trace,
        'goldfish': _goldfish_summary(trace, run_goldfish_preflight is not None),
    }


def _checked_decision(decider, state, eligible, last_failure):
    try:
        decision = decider(state, eligible, last_failure)
        if not isinstance(decision, dict):
            raise ValueError('Scout decision must be an object')
        return decision
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        return {'action': 'SCOUT_ERROR', 'ok': False,
                'reason': 'Scout decision unavailable: ' + type(error).__name__}


def make_deterministic_script_decider(
    script: list[dict[str, Any]], *, room_scope: set[str] | None = None,
) -> Callable[[PathfinderState, list[str], str | None], dict[str, Any]]:
    """Replay a deterministic sequence of Scout decisions, ending with FINISH_DUNGEON."""
    idx = {"pos": 0}

    def _choose(_state: PathfinderState, eligible: list[str], _last_failure: str | None) -> dict[str, Any]:
        pos = idx["pos"]
        idx["pos"] = pos + 1
        if pos < len(script):
            return dict(script[pos])
        for rid in eligible:
            if rid not in _state.completed_rooms and (room_scope is None or rid in room_scope):
                return {"action": "ENTER_ROOM", "room_id": rid}
        return {"action": "FINISH_DUNGEON"}

    return _choose


def _native_room_scope(rooms, required_rooms):
    scope = set(required_rooms)
    pending = list(required_rooms)
    while pending:
        for dependency in rooms[pending.pop()]['requires_completed_rooms']:
            if dependency not in rooms:
                raise ValueError('Native Pathfinder room has an undeclared prerequisite: ' + dependency)
            if dependency not in scope:
                scope.add(dependency)
                pending.append(dependency)
    return scope


def _research_before_room(decide, rooms, research_inputs):
    def choose(state, eligible, last_failure):
        decision = decide(state, eligible, last_failure)
        action = str(decision.get('action') or '').strip().upper()
        if action == 'ENTER_ROOM' and decision.get('room_id') in eligible:
            for path in rooms[decision['room_id']]['inputs']:
                if path in research_inputs and not checked_path(state.checkpoint_dir, path).is_file():
                    return {'action': 'REQUEST_INFO', 'role': 'researcher',
                            'query': research_inputs[path], 'research_input': path}
        return decision
    return choose


def _decision_policy(config, models, goal, rooms, script, scripted_outputs, required_rooms):
    if isinstance(script, list) and script:
        return 'scripted', required_rooms, make_deterministic_script_decider(script)
    if not scripted_outputs and all(room['mode'] == 'station' for room in rooms.values()):
        required = _required_room_ids(required_rooms or list(rooms), rooms)
        return 'native_station', required, make_deterministic_script_decider(
            [], room_scope=_native_room_scope(rooms, required))
    return 'ollama_scout', required_rooms, make_ollama_scout_decider(
        models, config.get('designer_model', 'local-reviewer'), goal, rooms)


def make_ollama_scout_decider(
    models: Any,
    alias: str,
    goal: str,
    rooms_by_id: dict[str, dict[str, Any]],
    *,
    frontier_only: bool = False,
) -> Callable[[PathfinderState, list[str], str | None], dict[str, Any]]:
    """Build a constrained Scout decider backed by a local Ollama model with response_schema."""
    def _choose(state: PathfinderState, eligible: list[str], last_failure: str | None) -> dict[str, Any]:
        menu = [
            {
                "room_id": rid,
                "label": rooms_by_id[rid].get("label", rid),
                "mission": str(rooms_by_id[rid].get("mission", ""))[:220],
                "completed": rid in state.completed_rooms,
            }
            for rid in eligible
        ]
        remaining = [m["room_id"] for m in menu if not m["completed"]]
        next_hint = (
            "Choose one eligible unfinished room based on the goal and previous result."
            if remaining
            else "All eligible rooms are completed. Emit action='FINISH_DUNGEON' now."
        )
        actions = ["ENTER_ROOM", "REQUEST_INFO"] if remaining else ["FINISH_DUNGEON", "REQUEST_INFO"]
        schema = SCOUT_SCHEMA
        if frontier_only:
            actions = ['ENTER_ROOM']
            schema = {'type': 'object', 'additionalProperties': False, 'required': ['action', 'room_id'],
                      'properties': {'action': {'type': 'string', 'enum': actions},
                                     'room_id': {'type': 'string', 'enum': remaining}}}
            for item in menu:
                cfg = rooms_by_id[item['room_id']]
                item.update(inputs=cfg['inputs'], outputs=cfg['outputs'])
        prompt = json.dumps({
            "role": "pathfinder_scout",
            "next_step_guidance": next_hint,
            "goal": goal[:800],
            "step": state.step_count,
            "max_steps": state.max_steps,
            "last_completed_room": state.checkpoint_room_id,
            "completed_rooms": state.completed_rooms,
            "last_failure": last_failure,
            "last_information": state.last_information,
            "information_guidance": (
                "For REQUEST_INFO, state the exact fact, requirement, value or decision needed by the next step. "
                "A source URL is an optional lead. The researcher finds the evidence. "
                "Use the retained brief when a handoff succeeds; ask a narrower follow-up only for unresolved information."
            ),
            "remaining_room_ids": remaining,
            "eligible_rooms": menu,
            "allowed_actions": actions,
        })
        ev = measured_generate(models, "planner", alias, "room-reviewer", prompt, response_schema=schema)
        raw = str(ev.get("text") or "{}")
        return json.loads(raw)

    return _choose


def _collect_artifact_files(root: Path, prefixes: tuple[str, ...] = ("in", "out")) -> list[tuple[str, bytes]]:
    items: list[tuple[str, bytes]] = []
    for top in prefixes:
        folder = root / top
        if not folder.is_dir():
            continue
        for file in sorted(folder.rglob("*")):
            if file.is_file() and not file.is_symlink():
                rel = file.relative_to(root).as_posix()
                items.append((rel, file.read_bytes()))
    return items


def _prepared_request_provenance(service, context, payload):
    if context is None:
        return None
    from .prepared_scout import validate_prepared_scout_context
    return validate_prepared_scout_context(service, context, payload)


def _model_response_receipt(raw, outputs):
    receipt = {'sha256': hashlib.sha256(raw.encode()).hexdigest(), 'bytes': len(raw.encode())}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {**receipt, 'envelope_type': 'invalid_json'}
    files = parsed.get('files') if isinstance(parsed, dict) else None
    return {**receipt, 'envelope_type': type(parsed).__name__,
            'declared_file_types': {path: type(files.get(path)).__name__ for path in outputs}
            if isinstance(files, dict) else {}}


def _execute_with_receipt(path, pending, execute, *, usage=None):
    from .scout_progress import write_run_receipt
    usage = usage if usage is not None else RunModelUsage()
    write_run_receipt(path, pending)
    try:
        with usage.collect():
            return execute()
    except Exception as error:
        pending.update(status='execution_interrupted', last_error=type(error).__name__, model_usage=usage.snapshot(),
                       trace_coverage='Terminal trace unavailable; inspect retained checkpoint artifacts.')
        write_run_receipt(path, pending)
        raise


class PathfinderOrchestrator:
    """Service-level coordinator for Doc 07 Pathfinder runs, checkpoints, and board crystallization."""

    def __init__(self, service: Any, *, run_goldfish_preflight=None) -> None:
        self.service = service
        from .pathfinder_preflight import model_preflight
        alias = service.config.get('goldfish_model')
        if alias is not None and (not isinstance(alias, str) or alias not in service.config.get('models', {})):
            raise ValueError('goldfish_model must name an explicitly configured inference route')
        self.goldfish_preflight = run_goldfish_preflight
        if self.goldfish_preflight is None and alias is not None:
            self.goldfish_preflight = model_preflight(service.models, alias)
        self.root = Path(service.root) / "pathfinder"
        self.runs_dir = self.root / "runs"
        self.work_dir = self.root / "workspaces"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)

    def _run_path(self, run_id: str) -> Path:
        clean = str(run_id or "").strip()
        if not _SAFE_RUN_ID.fullmatch(clean):
            raise ValueError(f"Invalid pathfinder run ID: {run_id}")
        return self.runs_dir / f"{clean}.json"

    def _build_rooms_index(self, board: dict[str, Any], room_checks_map: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
        rooms_by_id: dict[str, dict[str, Any]] = {}
        for room in board.get("rooms") or []:
            rid = str(room.get("id") or "").strip()
            if not rid:
                continue
            outputs = [_scout_path(o, 'out/') for o in room.get('outputs') or []]
            if not outputs:
                raise ValueError('Declare every Scout room output before testing')
            checks = _source_checks(room, outputs, room_checks_map)
            readiness = room_readiness(room)
            deps = [str(d).split(".", 1)[0] for d in (room.get("depends_on") or []) if str(d).strip()]
            rooms_by_id[rid] = {
                "room_id": rid,
                "label": str(room.get("label") or rid),
                "skill": str(room.get("skill") or "custom/room"),
                "mission": readiness['mission'],
                "inputs": _scout_contract_inputs(room),
                "requires_completed_rooms": deps,
                "outputs": outputs,
                "checks": checks,
                "constraints": _source_constraints(room, outputs),
                "station_id": room.get("station_id"),
                "mode": "station" if room.get("station_id") else "model",
                "sandbox": str(room.get("sandbox") or "ro"),
                "model_tier": str(room.get("model_tier") or "system_1_local"),
                "exit_gate": str(room.get("exit_gate") or ""),
                "source_room": deepcopy(room),
                'goldfish_preflight': room.get('goldfish_preflight', False),
            }
        if not rooms_by_id:
            raise ValueError("Board contains no valid rooms for Pathfinder execution")
        return rooms_by_id

    def _execute_station_in_docker(self, room_cfg: dict[str, Any], attempt_dir: Path) -> None:
        sid = str(room_cfg["station_id"])
        meta = get_station(sid)
        station_bytes = Path(meta["script_file"]).read_bytes()
        inputs = _scout_blobs(room_cfg, attempt_dir, int(self.service.config.get('station_max_input_bytes', 65536)))
        contract = json.dumps({
            "station_id": sid,
            "inputs": [n for n, _ in inputs],
            "outputs": room_cfg["outputs"],
        }).encode("utf-8")
        blobs = [ArtifactBlob.from_bytes(n, b) for n, b in inputs] + [
            ArtifactBlob.from_bytes("station/runner.py", station_bytes),
            ArtifactBlob.from_bytes("station/contract.json", contract),
        ]
        backend = HardenedDockerBackend(image=self.service.config.get("docker_image", "dungeon-os-room:latest"))
        staging = attempt_dir / ".materializer"
        daemon = NodeDaemon("hermes-local", staging_root=staging, backend=backend)
        envelope = daemon.execute_manifest(RoomManifest(
            room_id=room_cfg["room_id"],
            card_id=f"{room_cfg['room_id']}.md",
            party_member="station:" + sid,
            worker_cmd=["python3", "-I", "/room/in/station/runner.py"],
            input_slice=blobs,
            contract=RoomContract(room_id=room_cfg["room_id"], required_files=list(room_cfg["outputs"])),
            timeout_sec=60,
            allow_egress=False,
        ))
        if not envelope.gate_passed:
            raise ValueError('Station kernel gate rejected: ' + str(envelope.gate_report)[:300])
        if {blob.rel_path for blob in envelope.output_loot} != set(room_cfg['outputs']):
            raise ValueError('Station returned a different output set than its declared contract')
        for blob in envelope.output_loot:
            dest = checked_path(attempt_dir, _scout_path(blob.rel_path, 'out/'))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob.decode_bytes())

    def _execute_model_room(self, room_cfg: dict[str, Any], attempt_dir: Path, goal: str, *, nemesis=None) -> None:
        alias, role = _scout_model_route(self.service.config, room_cfg)
        limit = int(self.service.config['max_input_bytes'])
        ctx_files = _scout_context(room_cfg, attempt_dir, limit)
        references = ('librarian_note.md', 'research_brief.md', 'analyst_brief.json') if nemesis is None else ('librarian_note.md', 'analyst_brief.json')
        for ref_name in references:
            ref_path = attempt_dir / ref_name
            if ref_path.is_file():
                if ref_path.stat().st_size > limit:
                    raise ValueError('CORD_CAPACITY_HELP: retrieval brief exceeds the Scout input budget')
                ctx_files[ref_name] = ref_path.read_text(encoding='utf-8')
        prompt = (
            f"Goal: {goal}\nRoom {room_cfg['room_id']} ({room_cfg['label']}): {room_cfg['mission']}\n"
            f"INPUTS: {json.dumps(ctx_files, ensure_ascii=False)}\nOUTPUTS: {json.dumps(room_cfg['outputs'])}"
        )
        if nemesis is not None:
            prompt += '\nNEMESIS: ' + json.dumps(nemesis.model_context(room_cfg['room_id']), ensure_ascii=False)
        if len(prompt.encode('utf-8')) > limit:
            raise ValueError('CORD_CAPACITY_HELP: split the Scout step instead of truncating its context')
        try:
            from .artifact_shapes import output_shapes
            options = {'output_paths': tuple(room_cfg['outputs'])}
            from .artifact_shapes import forced_answers_on
            shapes = output_shapes(room_cfg.get('checks') or [], room_cfg['outputs'],
                                   forced=({'inputs': dict(ctx_files), 'constraints': room_cfg.get('constraints') or []}
                                           if forced_answers_on(self.service.config, alias) else None))
            from .artifact_shapes import script_fixable_on, with_bare_answer
            if script_fixable_on(self.service.config):
                shapes = with_bare_answer(shapes, room_cfg['outputs'])
            if shapes:
                options['output_shapes'] = shapes
            from .artifact_protocol import empty_slot_answer
            slot = empty_slot_answer(ctx_files.items(), tuple(room_cfg['outputs']), options.get('output_shapes'))
            if slot is not None:
                ev = {'model': 'script:empty-slot', 'text': slot}  # a script already gave the answer
            else:
                ev = measured_generate(self.service.models, "room", alias, role, prompt, **options)
        except ArtifactProtocolError as error:
            (attempt_dir / '.model-response-receipt.json').write_text(
                json.dumps({'source_response': error.artifact_response, 'accepted_envelope': False}), encoding='utf-8')
            raise
        receipt = _model_response_receipt(ev['text'], room_cfg['outputs'])
        if 'artifact_response' in ev:
            receipt['source_response'] = ev['artifact_response']
        (attempt_dir / '.model-response-receipt.json').write_text(json.dumps(receipt), encoding='utf-8')
        files = decode_files(ev['text'], tuple(room_cfg['outputs']))
        for rel in room_cfg["outputs"]:
            dest = attempt_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(files[rel], encoding="utf-8")

    def _make_room_runner(
        self,
        rooms_by_id: dict[str, dict[str, Any]],
        goal: str,
        scripted_outputs: list[dict[str, Any]] | dict[str, dict[str, str]],
        nemesis=None,
    ) -> Callable[[str, Path], tuple[bool, str]]:
        calls: dict[str, int] = {}
        timings: dict[str, dict[str, float]] = {}

        def _run(room_id: str, attempt_dir: Path) -> tuple[bool, str]:
            cfg = rooms_by_id[room_id]
            attempt_no = calls.get(room_id, 0) + 1
            calls[room_id] = attempt_no
            began = time.monotonic()
            timings.pop(room_id, None)
            try:
                override = None
                if isinstance(scripted_outputs, list):
                    for entry in scripted_outputs:
                        if entry.get("room_id") == room_id and int(entry.get("attempt", attempt_no)) == attempt_no:
                            override = entry.get("files") or {}
                            break
                elif isinstance(scripted_outputs, dict) and room_id in scripted_outputs:
                    override = scripted_outputs[room_id]

                if override is not None:
                    if not isinstance(override, dict) or set(override) != set(cfg['outputs']):
                        raise ValueError('Fixture must provide exactly the declared room outputs')
                    for rel, text in override.items():
                        dest = attempt_dir / _scout_path(rel, 'out/')
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_text(str(text), encoding="utf-8")
                else:
                    blockers = room_readiness(cfg['source_room'])['blockers']
                    if blockers:
                        raise ValueError('; '.join(blockers))
                    if cfg['mode'] == 'station':
                        self._execute_station_in_docker(cfg, attempt_dir)
                    else:
                        self._execute_model_room(cfg, attempt_dir, goal, nemesis=nemesis)

                worked = time.monotonic()
                timings[room_id] = {'work': round(worked - began, 3)}
                check_constraints(cfg.get('constraints', []), attempt_dir)
                check_files(cfg["checks"], attempt_dir)
                check_constraints(cfg.get("constraints") or [], attempt_dir)
                timings[room_id]['gate'] = round(time.monotonic() - worked, 3)
                if nemesis is not None:
                    nemesis.verify_room(room_id, attempt_dir)
                    return True, f"Nemesis verified work and handoffs: {', '.join(cfg['outputs'])}"
                return True, f"Verified outputs: {', '.join(cfg['outputs'])}"
            except (ValueError, OSError, KeyError, RuntimeError) as exc:
                return False, str(exc)[:400]

        _run.timings = timings
        return _run

    def run_from_board(self, payload: dict[str, Any], *, prepared_request=None, skill_execution=None) -> dict[str, Any]:
        """Run a board in Doc 07 Pathfinder Scout mode with APFS checkpoints and telemetry."""
        if not isinstance(payload, dict):
            raise ValueError("Pathfinder run payload must be a JSON object")
        from .pathfinder_switch import require_on
        require_on(self.service)  # "pathfinder": "off" in the settings: no run starts
        if "original_skill" in payload:
            if prepared_request is not None or skill_execution is not None:
                raise ValueError("Original skill selection must be a direct Pathfinder request")
            from .pathfinder_original_skill import run_original_skill
            return run_original_skill(self, payload)
        prepared_provenance = _prepared_request_provenance(self.service, prepared_request, payload)
        board_id = str(payload.get("board_id") or "").strip()
        board = payload.get("board")
        if not isinstance(board, dict):
            board = self.service.dungeon_map.load_board(board_id) if (board_id and board_id != "active") else self.service.dungeon_map.load()

        goal = str(payload.get("goal") or f"Pathfinder run for {board.get('dungeon_id', 'board')}").strip()
        if not goal or len(goal.encode("utf-8")) > 1400:
            raise ValueError("Goal must contain 1-1400 bytes")

        run_id = f"pf_{uuid.uuid4().hex[:12]}"
        max_steps = max(1, min(int(payload.get("max_steps", 12)),
                               513 if (skill_execution or {}).get("route") == "skill_frontier" else 24))
        room_checks_map = payload.get("room_checks") if isinstance(payload.get("room_checks"), dict) else {}
        rooms_by_id = self._build_rooms_index(board, room_checks_map)
        from .nemesis import Nemesis, build_plan
        plan = build_plan(board.get('module_spec'), goal, rooms_by_id)
        nemesis = Nemesis(plan, rooms_by_id) if plan else None
        if prepared_provenance and prepared_provenance.get('nemesis_plan') != plan:
            raise ValueError('The pinned Nemesis locks changed; prepare the request again')
        frontier_only = (skill_execution or {}).get('route') == 'skill_frontier'
        if frontier_only:
            for cfg in rooms_by_id.values():
                cfg['constraints'] = cfg['source_room']['constraints']

        base_repo = self.work_dir / run_id / "base"
        (base_repo / "in").mkdir(parents=True, exist_ok=True)
        (base_repo / "out").mkdir(parents=True, exist_ok=True)
        _stage_scout_inputs(base_repo, payload, goal, self.service.requests)
        _stage_research_sources(base_repo, payload.get('staged_sources') or [], self.service.requests)

        exit_checks = payload.get("exit_checks") or []
        if exit_checks:
            declared = {path for cfg in rooms_by_id.values() for path in cfg['inputs'] + cfg['outputs']}
            validate_checks(exit_checks, [c["path"] for c in exit_checks], inputs=declared)
        required_rooms = [str(r) for r in (payload.get("required_rooms") or [])]
        if plan:
            if required_rooms and set(required_rooms) != set(plan['room_ids']):
                raise ValueError('Prepare a matching Nemesis plan for the selected rooms')
            required_rooms = plan['room_ids']

        scripted_outputs = payload.get("room_outputs") or {}
        mode, required_rooms, decider = _decision_policy(
            self.service.config, self.service.models, goal, rooms_by_id, payload.get('script'),
            scripted_outputs, required_rooms)
        if frontier_only and skill_execution.get('room_order') == 'script':
            # nothing to decide: enter the first room the dependencies allow; no model is shown the map
            mode, decider = 'scripted_order', make_deterministic_script_decider([])
        elif frontier_only:
            decider = make_ollama_scout_decider(
                self.service.models, skill_execution['planner'], goal, rooms_by_id,
                frontier_only=True)
        from .research_inputs import planned_research_inputs, stage_research_input
        starter = payload.get('starter_files') or {}
        planned = (prepared_provenance.get('research_inputs', {}) if prepared_provenance is not None
                   else planned_research_inputs(board, starter)) if mode != 'scripted' else {}
        if planned:
            decider = _research_before_room(decider, rooms_by_id, planned)
        run_room = self._make_room_runner(rooms_by_id, goal, scripted_outputs, nemesis)

        def _run_lib(query: str, ckpt_dir: Path) -> tuple[bool, str]:
            ok, msg, _ = run_librarian_subdungeon(
                query, ckpt_dir, library=self.service.library, conversions=self.service.conversions, run_id=run_id
            )
            return ok, msg

        def _run_res(query: str, ckpt_dir: Path, *, research_input=None) -> tuple[bool, str]:
            research_filter = None
            if nemesis is not None:
                try:
                    research_rule = nemesis.research_rule(research_input, query)
                except ValueError as error:
                    return False, str(error)
                def research_filter(findings):
                    self.service.requests._validate_sources({
                        str(index): finding['excerpt'] for index, finding in enumerate(findings)})
                    return nemesis.filter_research(research_rule, findings)
            if research_input is not None:
                # A model or replay cannot grant permission to populate a room input.
                if not isinstance(research_input, str) or research_input not in planned or checked_path(ckpt_dir, research_input).exists():
                    return False, 'Research cannot write to an undeclared or already supplied input'
            ok, msg, _ = run_researcher_subdungeon(
                query, ckpt_dir, conversions=self.service.conversions, run_id=run_id,
                allowed_domains=self.service.config.get('researcher_allowed_domains', ()),
                source_indexes=self.service.config.get('researcher_source_indexes', ()),
                direct_leads=prepared_request is None and research_input is None,
                filter_findings=research_filter,
                staged_sources=[{'source': 'request:' + path, 'excerpt': str(content)}
                                for path, content in starter.items() if path != 'in/task.txt']
                if research_input else None,
            )
            if ok and research_input:
                stage_research_input(ckpt_dir, research_input)
            return ok, msg

        def _exit_test(ckpt_dir: Path) -> tuple[bool, str]:
            try:
                if frontier_only:
                    for cfg in rooms_by_id.values():
                        check_constraints(cfg['constraints'], ckpt_dir)
                        check_files(cfg['checks'], ckpt_dir)
                if exit_checks:
                    check_files(exit_checks, ckpt_dir)
                    message = f"Verified {len(exit_checks)} exit check(s)"
                elif required_rooms:
                    for rid in required_rooms:
                        check_files(rooms_by_id[rid]["checks"], ckpt_dir)
                        check_constraints(rooms_by_id[rid].get("constraints") or [], ckpt_dir)
                    message = f"Verified required rooms: {', '.join(required_rooms)}"
                else:
                    outs = [p for p in (ckpt_dir / "out").rglob("*") if p.is_file() and p.stat().st_size > 0]
                    if not outs:
                        return False, "No non-empty outputs in out/"
                    message = f"Verified {len(outs)} output artifact(s)"
                if nemesis is not None:
                    nemesis.verify_exit(ckpt_dir)
                    message += '; Nemesis verified the goal deliverables'
                return True, message
            except (ValueError, OSError, KeyError) as exc:
                return False, str(exc)[:400]

        def _log_conv(dungeon_id: str, room_id: str, failure: str, intervention: str) -> None:
            mode = failure.split(":", 1)[0][:120]
            self.service.conversions.record({
                "job_id": run_id,
                "room_id": room_id,
                "failure_mode": mode or "PATHFINDER_ROLLBACK",
                "root_cause": failure[:800],
                "intervention": f"{dungeon_id}: {intervention}"[:800],
                "resulting_state": "RESCUED",
                "promote_to_permanent_gate": False,
            })

        usage = RunModelUsage((skill_execution or {}).get('model_budget'))
        pending = {'run_id': run_id, 'board_id': str(board.get('dungeon_id') or board_id),
                   'created_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                   'goal': goal, 'status': 'execution_pending', 'execution_purpose': 'test', 'mode': mode,
                   'qualification': 'SCOUT_TEST_ONLY', 'workflow_eligible': False,
                   'prepared_request': prepared_provenance, 'rooms': rooms_by_id,
                   'path': [], 'trace': [], 'model_usage': usage.snapshot(), 'pending_note': 'Started; no terminal success receipt exists yet.'}
        if plan:
            pending['nemesis_plan'] = plan
            pending['nemesis_reviews'] = nemesis.reviews
        if skill_execution is not None:
            pending['skill_execution'] = skill_execution
        from .scout_progress import write_run_receipt
        def progress(update):
            pending.update(update, status='execution_pending', model_usage=usage.snapshot())
            write_run_receipt(self._run_path(run_id), pending)
            stopping = getattr(self.service, 'stop_event', None)
            if stopping is not None and stopping.is_set():
                raise ValueError('Scout interrupted at checkpoint by service shutdown')
        if prepared_request is not None:
            from .prepared_scout import bind_prepared_run
            bind_prepared_run(self.service, prepared_request, run_id)
        outcome = _execute_with_receipt(self._run_path(run_id), pending, lambda: run_pathfinder_dungeon(
            str(board.get("dungeon_id") or "board"),
            base_repo,
            rooms_by_id,
            decider,
            run_room,
            _run_lib,
            _run_res,
            _exit_test,
            clone_checkpoint,
            _log_conv,
            max_steps=max_steps,
            checkpoint_root=self.work_dir / run_id,
            required_rooms=required_rooms,
            module_spec=board.get('module_spec'),
            run_goldfish_preflight=self.goldfish_preflight,
            progress_callback=progress,
            stop_on_failure=mode == 'native_station',
            frontier_only=frontier_only,
            stop_repeated_reply=_script_fixable(self.service.config),
        ), usage=usage)

        failed_nodes = [
            str(t.get("room_id"))
            for t in outcome.get("trace", [])
            if t.get("rolled_back") and t.get("room_id")
        ]
        node_meta = {
            rid: {"stage": "GUARD" if cfg.get("station_id") else "BUILD", "kind": cfg.get("mode", "model")}
            for rid, cfg in rooms_by_id.items()
        }
        reinforcement = self.service.conversions.record_path_outcome(
            source_run_id=run_id,
            goal=goal,
            status='synthetic_fixture' if scripted_outputs else 'skill_execution' if skill_execution else outcome.get("status", ""),
            path=list(outcome.get("path") or []),
            failed_nodes=[] if scripted_outputs else failed_nodes,
            node_meta=node_meta,
        )
        record = {
            "run_id": run_id,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "board_id": str(board.get("dungeon_id") or board_id or "active"),
            "goal": goal,
            "mode": mode,
            "execution_purpose": "test",
            "qualification": "SCOUT_TEST_ONLY",
            "prepared_request": prepared_provenance,
            "workflow_eligible": False,
            "evidence_kind": "synthetic_fixture" if scripted_outputs else "scout_execution",
            "required_room_ids": list(required_rooms),
            "rooms": rooms_by_id,
            "reinforcement": reinforcement,
            "model_usage": usage.snapshot(),
            # a fixture run has no workers; a script room has none either
            "room_workers": {} if scripted_outputs else {
                rid: _room_worker(self.service.config, cfg)
                for rid, cfg in rooms_by_id.items() if cfg.get('mode') != 'station'},
            **outcome,
        }
        if plan:
            record['nemesis_plan'] = plan
            record['nemesis_reviews'] = nemesis.reviews
        from .scout_results import capture_scout_artifacts
        record.update(capture_scout_artifacts(record, self.work_dir))
        if skill_execution is not None:
            record['skill_execution'] = skill_execution
            record['artifacts_url'] = f'/api/pathfinder/runs/{run_id}/artifacts' if record['artifact_manifest'] else None
        write_run_receipt(self._run_path(run_id), record)
        return record

    def run_side_by_side(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Rooms that read nothing of one another, each from the same starting files, as many at once as the
        model server answers (model_calls_at_once). For a board where nothing is to be chosen and no room hands
        anything on: the front door's fit rooms, one yes/no room per module. Same rooms, same gates and one run
        record, as when a script walks them one after another; only the order of the work differs.
        Measured 2026-11-29: eight fit rooms one after another took about 15 s of every request."""
        from concurrent.futures import ThreadPoolExecutor
        from .scout_progress import write_run_receipt
        board = payload.get('board') if isinstance(payload, dict) else None
        if not isinstance(board, dict):
            raise ValueError('Side-by-side rooms need the board itself')
        goal = str(payload.get('goal') or '').strip()
        if not goal or len(goal.encode('utf-8')) > 1400:
            raise ValueError('Goal must contain 1-1400 bytes')
        rooms_by_id = self._build_rooms_index(board, {})
        if any(cfg['requires_completed_rooms'] or any(not str(path).startswith('in/') for path in cfg['inputs'])
               for cfg in rooms_by_id.values()):
            raise ValueError('Side-by-side rooms may not read one another')
        run_id = f"pf_{uuid.uuid4().hex[:12]}"
        base = self.work_dir / run_id / 'base'
        (base / 'in').mkdir(parents=True, exist_ok=True)
        (base / 'out').mkdir(parents=True, exist_ok=True)
        _stage_scout_inputs(base, payload, goal, self.service.requests)
        run_room = self._make_room_runner(rooms_by_id, goal, {})
        usage = RunModelUsage()
        dungeon_id = str(board.get('dungeon_id') or 'board')
        at_once = self.service.config.get('model_calls_at_once', 2)
        at_once = at_once if type(at_once) is int and 1 <= at_once <= 8 else 2
        began = time.monotonic()

        def one(room_id):
            started = time.monotonic()
            attempt_dir, _method = clone_checkpoint(base, self.work_dir / run_id / f"{_safe_segment(dungeon_id)}_side_{_safe_segment(room_id)}")
            with usage.collect():
                ok, message = run_room(room_id, attempt_dir)
            return room_id, ok, message, attempt_dir, {'room': round(time.monotonic() - started, 3),
                                                       **(getattr(run_room, 'timings', {}).get(room_id) or {})}

        with ThreadPoolExecutor(max_workers=at_once, thread_name_prefix='pathfinder-side') as pool:
            done = list(pool.map(one, list(rooms_by_id)))
        final, _method = clone_checkpoint(base, self.work_dir / run_id / f"{_safe_segment(dungeon_id)}_side_all")
        trace, passed = [], []
        for step, (room_id, ok, message, attempt_dir, seconds) in enumerate(done, 1):
            trace.append({'step': step, 'action': 'ENTER_ROOM', 'room_id': room_id, 'ok': bool(ok), 'rolled_back': not ok,
                          'message': str(message)[:400], 'seconds': seconds, 'checkpoint_dir': str(attempt_dir)})
            if ok:
                passed.append(room_id)
                for rel in rooms_by_id[room_id]['outputs']:
                    target = checked_path(final, rel)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(checked_path(attempt_dir, rel), target)
        record = {'run_id': run_id, 'created_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'board_id': dungeon_id,
                  'goal': goal, 'mode': 'side_by_side', 'execution_purpose': 'test', 'qualification': 'SCOUT_TEST_ONLY',
                  'workflow_eligible': False, 'evidence_kind': 'scout_execution', 'status': 'cleared' if passed else 'held',
                  'path': passed, 'completed_rooms': list(passed), 'steps': len(done), 'checkpoint_dir': str(final),
                  'rollbacks': len(done) - len(passed), 'info_handoffs': 0, 'exit_attempts': 0, 'clone_methods': [],
                  'at_once': at_once, 'seconds': round(time.monotonic() - began, 3), 'rooms': rooms_by_id, 'trace': trace,
                  'model_usage': usage.snapshot()}
        write_run_receipt(self._run_path(run_id), record)
        return record

    def list_runs(self, *, limit: int = 30) -> dict[str, Any]:
        runs: list[dict[str, Any]] = []
        for path in sorted(self.runs_dir.glob("pf_*.json")):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            runs.append({
                "run_id": doc.get("run_id", path.stem),
                "created_at": doc.get("created_at", ""),
                "board_id": doc.get("board_id", ""),
                "goal": doc.get("goal", ""),
                "status": doc.get("status", ""),
                "path": doc.get("path", []),
                "steps": doc.get("steps", 0),
                "rollbacks": doc.get("rollbacks", 0),
                "info_handoffs": doc.get("info_handoffs", 0),
                "exit_attempts": doc.get("exit_attempts", 0),
                "clone_methods": doc.get("clone_methods", []),
            })
        runs.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return {"runs": runs[:limit]}

    def get_run(self, run_id: str) -> dict[str, Any]:
        path = self._run_path(run_id)
        if not path.is_file():
            raise ValueError(f"Unknown pathfinder run: {run_id}")
        return json.loads(path.read_text(encoding="utf-8"))

    def skill_artifacts(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        if not run.get('skill_execution'):
            raise ValueError('Only a reviewed skill run uses this artifact route')
        from .scout_results import verified_scout_files
        return {'run_id': run_id, 'skill_execution': run['skill_execution'], 'files': verified_scout_files(run, self.work_dir)}

    def crystallize_run(self, run_id: str, dungeon_map: Any, *, board_id: str = "") -> dict[str, Any]:
        """Convert a cleared Pathfinder run's verified path into a reusable static DungeonBoard."""
        run = self.get_run(run_id)
        if (run.get('skill_execution') or {}).get('route') in {'original_skill', 'skill_frontier'}:
            raise ValueError('Convert the original skill through the module builder to create a reusable board')
        if run.get("status") != "cleared" or not run.get("path"):
            raise ValueError("Only cleared Pathfinder runs with verified rooms can be crystallized")
        verified_path: list[str] = []
        for rid in run["path"]:
            if rid not in verified_path:
                verified_path.append(rid)

        rooms_src = run.get("rooms") or {}
        board_rooms: list[dict[str, Any]] = []
        for idx, rid in enumerate(verified_path):
            src = rooms_src.get(rid) or {}
            room = _crystallized_room(src, rid, idx)
            if any(str(dep).split('.', 1)[0] not in verified_path for dep in room.get('depends_on', [])):
                raise ValueError('Crystallized path omits a required original dependency')
            board_rooms.append(room)

        target_id = _safe_segment(board_id) if board_id.strip() else f"crystallized_{run_id}"
        saved = dungeon_map.save({
            "dungeon_id": target_id,
            "label": f"Crystallized · {run.get('goal', target_id)[:80]}",
            "profile_id": "crystallized_pathfinder_v1",
            "crystallized_from_run_id": run_id,
            "qualification": "CRYSTALLIZED_UNTESTED",
            "workflow_eligible": False,
            "source_evidence_kind": run.get('evidence_kind', 'legacy_unclassified'),
            "notes": f"Static DAG crystallized from cleared Pathfinder run {run_id}: {' -> '.join(verified_path)}",
            "rooms": board_rooms,
        })
        return {"crystallized_board_id": saved["dungeon_id"], "verified_path": verified_path, "board": saved}
