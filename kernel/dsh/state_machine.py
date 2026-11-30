"""Deterministic 4-Phase Room Lifecycle State Machine (`dsh/state_machine.py`).

Uses `pytransitions` (`transitions.Machine`) when installed, and includes a
100% API-compatible deterministic state machine engine when running in minimal
environments so guards (`conditions`, `unless`, `before`, `after`, `send_event`)
never skip a gate.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

try:
    from transitions import Machine as _PyTransitionsMachine  # type: ignore
except ImportError:
    _PyTransitionsMachine = None


@dataclass
class EventData:
    """Event payload matching `transitions.EventData` (`send_event=True`)."""

    model: Any
    event: str
    source: str
    dest: str
    args: tuple[Any, ...] = field(default_factory=tuple)
    kwargs: dict[str, Any] = field(default_factory=dict)


class _DeterministicMachine:
    """Drop-in compatible state machine enforcing `transitions.Machine` semantics."""

    def __init__(
        self,
        model: Any,
        states: list[str],
        initial: str,
        send_event: bool = True,
    ) -> None:
        if initial not in states:
            raise ValueError(f"Initial state {initial!r} not in {states}")
        self.model = model
        self.states = list(states)
        self.send_event = send_event
        self._transitions: dict[str, list[dict[str, Any]]] = {}
        setattr(self.model, "state", initial)

    def add_transition(
        self,
        trigger: str,
        source: str | list[str],
        dest: str,
        conditions: list[str] | str | None = None,
        unless: list[str] | str | None = None,
        before: list[str] | str | None = None,
        after: list[str] | str | None = None,
    ) -> None:
        sources = [source] if isinstance(source, str) else list(source)
        cond_list = (
            [conditions]
            if isinstance(conditions, str)
            else list(conditions or [])
        )
        unless_list = (
            [unless] if isinstance(unless, str) else list(unless or [])
        )
        before_list = (
            [before] if isinstance(before, str) else list(before or [])
        )
        after_list = [after] if isinstance(after, str) else list(after or [])

        self._transitions.setdefault(trigger, []).append(
            {
                "sources": sources,
                "dest": dest,
                "conditions": cond_list,
                "unless": unless_list,
                "before": before_list,
                "after": after_list,
            }
        )

        if not hasattr(self.model, trigger):
            setattr(self.model, trigger, self._make_trigger(trigger))

    def _resolve_cb(self, name: str | Callable[..., Any]) -> Callable[..., Any]:
        if callable(name):
            return name
        return getattr(self.model, name)

    def _call_cb(
        self, cb: str | Callable[..., Any], event_data: EventData
    ) -> Any:
        fn = self._resolve_cb(cb)
        if self.send_event:
            return fn(event_data)
        return fn(*event_data.args, **event_data.kwargs)

    def _make_trigger(self, trigger_name: str) -> Callable[..., bool]:
        def _fire(*args: Any, **kwargs: Any) -> bool:
            current = getattr(self.model, "state")
            candidates = [
                t
                for t in self._transitions.get(trigger_name, [])
                if current in t["sources"] or "*" in t["sources"]
            ]
            if not candidates:
                raise RuntimeError(
                    f"Can't trigger event '{trigger_name}' from state '{current}'!"
                )

            for trans in candidates:
                ev = EventData(
                    model=self.model,
                    event=trigger_name,
                    source=current,
                    dest=trans["dest"],
                    args=args,
                    kwargs=kwargs,
                )
                if not all(
                    bool(self._call_cb(c, ev)) for c in trans["conditions"]
                ):
                    continue
                if any(bool(self._call_cb(u, ev)) for u in trans["unless"]):
                    continue

                for b in trans["before"]:
                    self._call_cb(b, ev)
                setattr(self.model, "state", trans["dest"])
                for a in trans["after"]:
                    self._call_cb(a, ev)
                return True

            return False

        return _fire


MachineClass = (
    _PyTransitionsMachine
    if _PyTransitionsMachine is not None
    else _DeterministicMachine
)


class RoomEncounter:
    """Enforces the 4-Phase Room Lifecycle (`scoping -> executing -> verifying -> promoted | halted`).

    A card can never skip a gate:
    1. `dispatch`: requires `is_slice_materialized` (`manifest_ready=True`).
    2. `submit_loot`: transitions `executing -> verifying`.
    3. `gate_pass`: runs `promote_artifacts` before transition and `teardown_room` after.
    4. `gate_fail`: returns to `scoping` if `can_retry`, else transitions to `halted` and tears down room.
    """

    states = ["scoping", "executing", "verifying", "promoted", "failed", "halted"]

    def __init__(
        self,
        room_id: str,
        max_retries: int = 2,
        room_dir: Path | None = None,
        canonical_repo_dir: Path | None = None,
    ) -> None:
        self.room_id = room_id
        self.attempts = 0
        self.max_retries = max_retries
        self.room_dir = room_dir
        self.canonical_repo_dir = canonical_repo_dir
        self.promoted_files: list[str] = []
        self.last_failure_reason: str | None = None
        self.teardown_completed: bool = False

        self.machine = MachineClass(
            model=self,
            states=RoomEncounter.states,
            initial="scoping",
            send_event=True,
        )

        self.machine.add_transition(
            trigger="dispatch",
            source="scoping",
            dest="executing",
            conditions=["is_slice_materialized"],
        )
        self.machine.add_transition(
            trigger="submit_loot",
            source="executing",
            dest="verifying",
        )
        self.machine.add_transition(
            trigger="gate_pass",
            source="verifying",
            dest="promoted",
            before="promote_artifacts",
            after="teardown_room",
        )
        self.machine.add_transition(
            trigger="gate_fail",
            source="verifying",
            dest="scoping",
            conditions=["can_retry"],
            before="increment_attempt",
        )
        self.machine.add_transition(
            trigger="gate_fail",
            source="verifying",
            dest="halted",
            unless=["can_retry"],
            before="record_halt_reason",
            after="teardown_room",
        )

    def is_slice_materialized(self, event: Any) -> bool:
        return bool(event.kwargs.get("manifest_ready", False))

    def can_retry(self, event: Any) -> bool:
        return self.attempts < self.max_retries

    def increment_attempt(self, event: Any) -> None:
        self.attempts += 1
        self.last_failure_reason = event.kwargs.get("reason")

    def record_halt_reason(self, event: Any) -> None:
        self.last_failure_reason = event.kwargs.get("reason")

    def promote_artifacts(self, event: Any) -> None:
        """Atomically promote verified artifacts from `/out` (or `artifacts` kwarg) to canonical repo."""
        artifacts: dict[str, bytes] | None = event.kwargs.get("artifacts")
        if artifacts and self.canonical_repo_dir is not None:
            self.canonical_repo_dir.mkdir(parents=True, exist_ok=True)
            for rel_path, content in sorted(artifacts.items()):
                if event.kwargs.get("acceptance_receipt") is not None:
                    component = self.canonical_repo_dir
                    for part in Path(rel_path).parts:
                        component = component / part
                        if component.is_symlink():
                            raise ValueError("Acceptance destination cannot traverse a symlink")
                target = (self.canonical_repo_dir / rel_path).resolve()
                try:
                    target.relative_to(self.canonical_repo_dir.resolve())
                except ValueError as exc:
                    raise RuntimeError(f"Refusing to promote escaped path: {rel_path}") from exc
                receipt = event.kwargs.get("acceptance_receipt")
                if receipt is not None:
                    from .contracts import validate_safe_rel_path
                    attempt = receipt["attempt_id"]
                    validate_safe_rel_path(attempt)
                    if "/" in attempt:
                        raise ValueError("Invalid acceptance attempt identity")
                    evidence_root = self.canonical_repo_dir / ".dungeon-acceptance"
                    if evidence_root.is_symlink():
                        raise ValueError("Acceptance evidence directory cannot be a symlink")
                    evidence_dir = evidence_root / attempt
                    evidence_dir.mkdir(parents=True, exist_ok=True)
                    if target.exists():
                        backup = evidence_dir / "rollback" / rel_path
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        with backup.open("xb") as handle:
                            handle.write(target.read_bytes())
                    receipt_file = evidence_dir / "receipt.json"
                    if not receipt_file.exists():
                        import json
                        with receipt_file.open("x") as handle:
                            json.dump(receipt, handle, indent=2, sort_keys=True)
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp_target = target.with_name(f".{target.name}.tmp.{self.room_id}")
                tmp_target.write_bytes(content)
                tmp_target.replace(target)
                self.promoted_files.append(rel_path)
            return

        if self.room_dir is not None and self.canonical_repo_dir is not None:
            out_dir = self.room_dir / "out"
            if out_dir.is_dir():
                self.canonical_repo_dir.mkdir(parents=True, exist_ok=True)
                for src in sorted(out_dir.rglob("*")):
                    if src.is_symlink():
                        raise RuntimeError(
                            f"Refusing to promote symlink artifact: {src}"
                        )
                    if src.is_file():
                        rel = src.relative_to(out_dir).as_posix()
                        dest = (self.canonical_repo_dir / rel).resolve()
                        try:
                            dest.relative_to(self.canonical_repo_dir.resolve())
                        except ValueError as exc:
                            raise RuntimeError(f"Refusing to promote escaped path: {rel}") from exc
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        tmp_dest = dest.with_name(f".{dest.name}.tmp.{self.room_id}")
                        shutil.copy2(src, tmp_dest)
                        tmp_dest.replace(dest)
                        self.promoted_files.append(rel)

    def teardown_room(self, event: Any) -> None:
        """Wipe ephemeral `/tmp/dungeon/room_<uuid>` directory."""
        target_dir = event.kwargs.get("room_dir") or self.room_dir
        if target_dir is not None:
            path = Path(target_dir)
            if path.exists():
                shutil.rmtree(path)
        self.teardown_completed = True
