"""Hands-off mission card auto-distributor and parallel/sequential dungeon runner.

Stdlib-only module (`concurrent.futures`, `subprocess`, `dataclasses`) that:
- Parses sealed mission card Markdown files (`MissionCard`) extracting
  workspace root, starter gear, declared loot, and exit-0 guard commands.
- Schedules rooms in dependency-aware waves: independent rooms run in
  parallel (`max_workers`), while dependent rooms run sequentially.
- Executes each room via an injectable `executor_fn` (or default command
  runner), verifies declared loot exists on disk, and runs all Guard
  commands to enforce exit-0 clearance.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
import uuid
from typing import Any

from dsh.contracts import ArtifactBlob, RoomContract, RoomManifest
from dsh.node_runner import NodeDaemon, RoomExecutionBackend
from dsh.vault_retriever import (
    _validate_non_empty_str,
    _validate_non_negative_float,
    _validate_positive_int,
)

ExecutorFn = Callable[["MissionCard"], tuple[bool, str]]


@dataclass(frozen=True)
class MissionCard:
    """Parsed sealed mission card ready for automated dispatch."""

    room_id: str
    title: str
    card_path: str
    workspace_root: str
    declared_loot: tuple[str, ...]
    guard_commands: tuple[str, ...]
    depends_on: tuple[str, ...] = ()
    starter_gear: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.room_id, "room_id")
        _validate_non_empty_str(self.title, "title")
        _validate_non_empty_str(self.card_path, "card_path")
        _validate_non_empty_str(self.workspace_root, "workspace_root")
        if not isinstance(self.declared_loot, tuple) or not self.declared_loot:
            raise ValueError("declared_loot must be a non-empty tuple of paths")
        if not isinstance(self.guard_commands, tuple) or not self.guard_commands:
            raise ValueError("guard_commands must be a non-empty tuple of commands")
        if not isinstance(self.depends_on, tuple):
            raise ValueError("depends_on must be a tuple of room_ids")


@dataclass(frozen=True)
class RoomDispatchResult:
    """Immutable outcome of executing and guarding a single MissionCard."""

    room_id: str
    cleared: bool
    executor_ok: bool
    loot_ok: bool
    guard_ok: bool
    detail: str
    latency_ms: float

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.room_id, "room_id")
        for flag_name, flag_val in (
            ("cleared", self.cleared),
            ("executor_ok", self.executor_ok),
            ("loot_ok", self.loot_ok),
            ("guard_ok", self.guard_ok),
        ):
            if not isinstance(flag_val, bool):
                raise ValueError(f"{flag_name} must be a bool, got {flag_val!r}")
        _validate_non_empty_str(self.detail, "detail")
        _validate_non_negative_float(self.latency_ms, "latency_ms")


@dataclass(frozen=True)
class DispatchReport:
    """Aggregated outcome across all dispatched mission cards."""

    all_cleared: bool
    waves: tuple[tuple[str, ...], ...]
    results: tuple[RoomDispatchResult, ...]
    total_latency_ms: float
    paused_at_checkpoint: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation."""
        return {
            "all_cleared": self.all_cleared,
            "waves": [list(w) for w in self.waves],
            "results": [asdict(r) for r in self.results],
            "total_latency_ms": self.total_latency_ms,
            "paused_at_checkpoint": self.paused_at_checkpoint,
        }


def parse_mission_card(
    card_path: Path | str,
    *,
    depends_on: tuple[str, ...] | None = None,
) -> MissionCard:
    """Parse a sealed mission card Markdown file into a validated `MissionCard`."""
    path = Path(card_path)
    text = path.read_text(encoding="utf-8")

    title_match = re.search(r"^#\s+(.+)$", text, flags=re.MULTILINE)
    title = title_match.group(1).strip() if title_match else path.stem

    room_match = re.search(r"ROOM[_\s-]?(\d+)", title, flags=re.IGNORECASE)
    if room_match is None:
        room_match = re.search(r"ROOM[_\s-]?(\d+)", path.stem, flags=re.IGNORECASE)
    room_id = f"room_{room_match.group(1).zfill(2)}" if room_match else path.stem

    ws_match = re.search(
        r"\*\*Workspace Root:\*\*\s*`([^`]+)`", text
    )
    workspace_root = (
        ws_match.group(1).strip()
        if ws_match
        else str(path.resolve().parent.parent)
    )

    loot_matches = re.findall(
        r"^###\s+[A-Z]\.\s+`([^`]+)`", text, flags=re.MULTILINE
    )
    declared_loot = tuple(m.strip() for m in loot_matches if m.strip())

    gear_section_match = re.search(
        r"##\s+1\.\s+Starter Gear.*?(?=^##\s+|\Z)",
        text,
        flags=re.DOTALL | re.MULTILINE | re.IGNORECASE,
    )
    starter_gear: tuple[str, ...] = ()
    if gear_section_match:
        gear_matches = re.findall(
            r"^\s*\d+\.\s+`([^`]+)`",
            gear_section_match.group(0),
            flags=re.MULTILINE,
        )
        starter_gear = tuple(m.strip() for m in gear_matches if m.strip())

    guard_section_match = re.search(
        r"##\s+3\.\s+The Guard.*?```(?:bash|sh|zsh)?\n(.*?)```",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    guard_commands: tuple[str, ...] = ()
    if guard_section_match:
        lines = [
            ln.strip()
            for ln in guard_section_match.group(1).splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        guard_commands = tuple(lines)

    if depends_on is None:
        dep_match = re.search(r"\*\*Depends On:\*\*\s*`([^`]+)`", text)
        raw_deps = dep_match.group(1).strip() if dep_match else "none"
        depends_on = tuple(d.strip() for d in raw_deps.split(",") if d.strip())
        if raw_deps.lower() == "none":
            depends_on = ()

    return MissionCard(
        room_id=room_id,
        title=title,
        card_path=str(path),
        workspace_root=workspace_root,
        declared_loot=declared_loot,
        guard_commands=guard_commands,
        depends_on=depends_on,
        starter_gear=starter_gear,
    )


def plan_waves(cards: Sequence[MissionCard]) -> tuple[tuple[str, ...], ...]:
    """Compute dependency-ordered execution waves (parallel within each wave)."""
    by_id: dict[str, MissionCard] = {}
    for card in cards:
        if card.room_id in by_id:
            raise ValueError(f"Duplicate room_id in dispatch batch: {card.room_id!r}")
        by_id[card.room_id] = card

    for card in cards:
        for dep in card.depends_on:
            if dep not in by_id:
                raise ValueError(
                    f"Room {card.room_id!r} depends on unknown room {dep!r}"
                )

    remaining = set(by_id.keys())
    completed: set[str] = set()
    waves: list[tuple[str, ...]] = []

    while remaining:
        ready = sorted(
            rid
            for rid in remaining
            if all(dep in completed for dep in by_id[rid].depends_on)
        )
        if not ready:
            raise ValueError(
                f"Cyclic dependency detected among rooms: {sorted(remaining)}"
            )
        waves.append(tuple(ready))
        completed.update(ready)
        remaining.difference_update(ready)

    return tuple(waves)


def make_subprocess_executor(cmd_template: str) -> ExecutorFn:
    """Build an `ExecutorFn` that invokes an external command template per card.

    Supports `{card_path}`, `{room_id}`, `{workspace_root}`, and `{title}`
    placeholders (automatically shell-quoted with `shlex.quote`).
    """
    _validate_non_empty_str(cmd_template, "cmd_template")

    def _exec(card: MissionCard) -> tuple[bool, str]:
        rendered = cmd_template.format(
            card_path=shlex.quote(card.card_path),
            room_id=shlex.quote(card.room_id),
            workspace_root=shlex.quote(card.workspace_root),
            title=shlex.quote(card.title),
        )
        proc = subprocess.run(
            rendered,
            cwd=card.workspace_root,
            shell=True,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            return True, f"exit 0: {rendered}"
        err = (proc.stderr or proc.stdout).strip()
        return False, f"exit {proc.returncode}: {err[:300]}"

    return _exec


def make_confined_executor(
    worker_cmd: list[str] | str,
    *,
    node_name: str = "hub",
    party_member: str = "worker",
    backend: RoomExecutionBackend | None = None,
    staging_root: Path | None = None,
    promote_loot: bool = True,
    record_flywheel: bool = False,
    acceptance_contracts: dict[str, RoomContract] | None = None,
    flywheel_hook: Callable[[dict[str, Any]], Any] | None = None,
) -> ExecutorFn:
    """Build an `ExecutorFn` that runs each `MissionCard` inside a confined `NodeDaemon` room.

    Packs `card.starter_gear` into `/room/in/` (read-only), enforces
    `RoomContract(required_files=card.declared_loot)`, runs `worker_cmd`
    inside the ephemeral room, and promotes verified `output_loot` back to
    `card.workspace_root` only when `gate_passed` is True.
    """
    if isinstance(worker_cmd, str):
        _validate_non_empty_str(worker_cmd, "worker_cmd")
        cmd_template_list = shlex.split(worker_cmd)
    elif isinstance(worker_cmd, list) and worker_cmd:
        cmd_template_list = [str(c) for c in worker_cmd]
    else:
        raise ValueError("worker_cmd must be a non-empty string or list of strings")

    daemon = NodeDaemon(
        node_name=node_name,
        staging_root=staging_root,
        backend=backend,
    )

    def _exec(card: MissionCard) -> tuple[bool, str]:
        ws = Path(card.workspace_root)
        input_slice: list[ArtifactBlob] = []
        for rel in card.starter_gear:
            src = ws / rel
            if src.is_file():
                input_slice.append(ArtifactBlob.from_file(rel, src))

        card_file = Path(card.card_path)
        if card_file.is_file():
            input_slice.append(
                ArtifactBlob.from_file(f"_card_{card_file.name}", card_file)
            )

        rendered_cmd = [
            part.format(
                card_path=f"/room/in/_card_{card_file.name}",
                room_id=card.room_id,
                workspace_root="/room/work",
                title=card.title,
            )
            for part in cmd_template_list
        ]

        acceptance_contract = None
        if acceptance_contracts is not None:
            acceptance_contract = acceptance_contracts.get(card.room_id)
            if (acceptance_contract is None or acceptance_contract.acceptance is None
                    or acceptance_contract.room_id != card.room_id
                    or set(acceptance_contract.required_files) != set(card.declared_loot)):
                raise ValueError("A matching qualified acceptance contract is required for every room")
        manifest = RoomManifest(
            room_id=card.room_id,
            card_id=card_file.name,
            party_member=party_member,
            worker_cmd=rendered_cmd,
            input_slice=input_slice,
            contract=acceptance_contract or RoomContract(
                room_id=card.room_id,
                required_files=list(card.declared_loot),
                forbid_symlinks=True,
            ),
        )
        dispatch_id = uuid.uuid4().hex
        envelope = daemon.execute_manifest(manifest, envelope_id=dispatch_id)
        if not envelope.gate_passed:
            raw_qc = {
                "room_id": card.room_id,
                "card_id": card_file.name,
                "node_name": node_name,
                "worker_exit_code": envelope.worker_exit_code,
                "gate_report": envelope.gate_report,
                "graveyard_files": [b.rel_path for b in envelope.graveyard_loot],
            }
            if flywheel_hook is not None:
                flywheel_hook(raw_qc)
            elif record_flywheel:
                from .flywheel import record_training_pair, sanitize_qc_payload
                sanitized, leak_free = sanitize_qc_payload(raw_qc)
                record_training_pair(raw_qc, sanitized, verified_leak_free=leak_free)
            return False, envelope.gate_report

        if acceptance_contract is not None:
            import hashlib
            from .acceptance import verify_receipt
            verify_receipt(
                envelope.acceptance_receipt, acceptance_contract.acceptance,
                acceptance_contract.qualification, envelope.output_loot, manifest.input_slice,
                manifest_sha256=hashlib.sha256(manifest.to_json().encode()).hexdigest(),
                dispatch_id=dispatch_id,
            )
        if promote_loot:
            ws_resolved = ws.resolve()
            for blob in envelope.output_loot:
                if acceptance_contract is not None:
                    component = ws_resolved
                    for part in Path(blob.rel_path).parts:
                        component = component / part
                        if component.is_symlink():
                            raise ValueError("Acceptance destination cannot traverse a symlink")
                dest = (ws_resolved / blob.rel_path).resolve()
                dest.relative_to(ws_resolved)
                if acceptance_contract is not None and dest.exists():
                    import shutil
                    backup = daemon.staging_root / "acceptance_evidence" / envelope.acceptance_receipt["attempt_id"] / "rollback" / blob.rel_path
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dest, backup)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(blob.decode_bytes())
                if blob.executable:
                    dest.chmod(0o755)

        return True, envelope.gate_report

    return _exec


def _default_guard_runner(cmd: str, cwd: str) -> tuple[bool, str]:
    """Run a single Guard command in `cwd` and return `(ok, detail)`."""
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        shell=True,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        return True, f"exit 0: {cmd}"
    err = (proc.stderr or proc.stdout).strip()
    return False, f"exit {proc.returncode} on `{cmd}`: {err[:300]}"


class MissionDispatcher:
    """Auto-distributor executing MissionCards sequentially or in parallel waves."""

    def __init__(
        self,
        *,
        executor_fn: ExecutorFn | None = None,
        guard_fn: Callable[[str, str], tuple[bool, str]] | None = None,
        max_workers: int = 4,
    ) -> None:
        if executor_fn is not None and not callable(executor_fn):
            raise ValueError("executor_fn must be callable")
        if guard_fn is not None and not callable(guard_fn):
            raise ValueError("guard_fn must be callable")
        self.max_workers = _validate_positive_int(max_workers, "max_workers")
        self._executor_fn = executor_fn
        self._guard_fn = guard_fn if guard_fn is not None else _default_guard_runner

    def _run_card(self, card: MissionCard) -> RoomDispatchResult:
        t0 = time.perf_counter()

        if self._executor_fn is not None:
            exec_ok, exec_detail = self._executor_fn(card)
        else:
            # Verify-only mode when no external agent executor is supplied.
            exec_ok, exec_detail = True, "verify-only"

        if not exec_ok:
            return RoomDispatchResult(
                room_id=card.room_id,
                cleared=False,
                executor_ok=False,
                loot_ok=False,
                guard_ok=False,
                detail=f"Executor failed: {exec_detail}",
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )

        ws = Path(card.workspace_root)
        missing_loot = [
            rel for rel in card.declared_loot if not (ws / rel).exists()
        ]
        if missing_loot:
            return RoomDispatchResult(
                room_id=card.room_id,
                cleared=False,
                executor_ok=True,
                loot_ok=False,
                guard_ok=False,
                detail=f"Missing declared loot: {missing_loot}",
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )

        for cmd in card.guard_commands:
            ok, guard_detail = self._guard_fn(cmd, card.workspace_root)
            if not ok:
                return RoomDispatchResult(
                    room_id=card.room_id,
                    cleared=False,
                    executor_ok=True,
                    loot_ok=True,
                    guard_ok=False,
                    detail=f"Guard failed: {guard_detail}",
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                )

        return RoomDispatchResult(
            room_id=card.room_id,
            cleared=True,
            executor_ok=True,
            loot_ok=True,
            guard_ok=True,
            detail=f"CLEARED ({len(card.guard_commands)} guard command(s) passed)",
            latency_ms=(time.perf_counter() - t0) * 1000.0,
        )

    def dispatch(
        self,
        cards: Sequence[MissionCard],
        *,
        fail_fast: bool = True,
        completed_results: Sequence[RoomDispatchResult] = (),
        checkpoint_fn: Callable[[DispatchReport], bool] | None = None,
    ) -> DispatchReport:
        """Finish and verify each active wave before honoring a durable pause request."""
        t0 = time.perf_counter()
        waves = plan_waves(cards)
        by_id = {c.room_id: c for c in cards}
        results_by_id: dict[str, RoomDispatchResult] = {}
        for result in completed_results:
            if result.room_id not in by_id or not result.cleared or result.room_id in results_by_id:
                raise ValueError("Invalid verified checkpoint room: " + result.room_id)
            results_by_id[result.room_id] = result

        def report(paused: bool = False) -> DispatchReport:
            ordered = tuple(results_by_id[c.room_id] for c in cards if c.room_id in results_by_id)
            return DispatchReport(
                all_cleared=len(ordered) == len(cards) and all(r.cleared for r in ordered),
                waves=waves,
                results=ordered,
                total_latency_ms=(time.perf_counter() - t0) * 1000.0,
                paused_at_checkpoint=paused,
            )

        for wave in waves:
            pending = [rid for rid in wave if rid not in results_by_id]
            if not pending:
                continue
            if len(pending) == 1 or self.max_workers == 1:
                for rid in pending:
                    res = self._run_card(by_id[rid])
                    results_by_id[rid] = res
                    if fail_fast and not res.cleared:
                        return report()
            else:
                with ThreadPoolExecutor(max_workers=min(self.max_workers, len(pending))) as pool:
                    futures = [pool.submit(self._run_card, by_id[rid]) for rid in pending]
                    for fut in as_completed(futures):
                        res = fut.result()
                        results_by_id[res.room_id] = res
            if fail_fast and any(not results_by_id[rid].cleared for rid in wave):
                return report()
            snapshot = report()
            if checkpoint_fn is not None and checkpoint_fn(snapshot) and not snapshot.all_cleared:
                return report(paused=True)
        return report()


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for dispatching/verifying sealed mission cards."""
    parser = argparse.ArgumentParser(
        prog="dsh.dispatcher",
        description="Auto-distribute and verify Dungeon OS sealed mission cards.",
    )
    parser.add_argument(
        "cards",
        nargs="+",
        help="Paths to sealed mission card Markdown files.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Max parallel workers per independent wave.",
    )
    parser.add_argument(
        "--sequential",
        action="store_true",
        help="Chain cards sequentially in CLI order.",
    )
    parser.add_argument(
        "--executor-cmd",
        default=None,
        help=(
            "Optional shell command template to execute each card "
            "(supports {card_path}, {room_id}, {workspace_root}, {title})."
        ),
    )
    parser.add_argument(
        "--confined",
        action="store_true",
        help="Execute --executor-cmd inside an isolated NodeDaemon room.",
    )
    parser.add_argument(
        "--acceptance-contracts", type=Path, default=None,
        help="Controller-owned JSON list of qualified RoomContracts; requires confined execution.",
    )
    parser.add_argument(
        "--staging-root", type=Path, default=None,
        help="Local staging and retained acceptance evidence directory.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print DispatchReport as JSON.",
    )

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1

    try:
        parsed_cards: list[MissionCard] = []
        for idx, card_path in enumerate(args.cards):
            deps = (
                (parsed_cards[idx - 1].room_id,)
                if args.sequential and idx > 0
                else (() if args.sequential else None)
            )
            parsed_cards.append(parse_mission_card(card_path, depends_on=deps))

        acceptance_contracts = None
        if args.acceptance_contracts is not None:
            if not args.confined or not args.executor_cmd:
                raise ValueError("Acceptance requires --confined and --executor-cmd")
            if args.staging_root is None:
                raise ValueError("Acceptance requires an explicit durable --staging-root")
            contracts = [RoomContract.from_dict(c) for c in json.loads(args.acceptance_contracts.read_text())]
            acceptance_contracts = {c.room_id: c for c in contracts}
            if len(acceptance_contracts) != len(contracts) or set(acceptance_contracts) != {c.room_id for c in parsed_cards}:
                raise ValueError("Supply exactly one acceptance contract for every dispatched room")
        if args.executor_cmd is not None:
            executor_fn = (
                make_confined_executor(args.executor_cmd, acceptance_contracts=acceptance_contracts,
                                       staging_root=args.staging_root)
                if args.confined
                else make_subprocess_executor(args.executor_cmd)
            )
        else:
            executor_fn = None
        dispatcher = MissionDispatcher(
            executor_fn=executor_fn,
            max_workers=args.workers,
        )
        report = dispatcher.dispatch(parsed_cards)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        for res in report.results:
            tag = "CLEARED" if res.cleared else "FAILED"
            print(f"[{tag}] {res.room_id}: {res.detail} ({res.latency_ms:.1f}ms)")

    return 0 if report.all_cleared else 1


if __name__ == "__main__":
    raise SystemExit(main())
