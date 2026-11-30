"""Durable versioned operating state, cross-process CAS lock, and non-destructive tail quarantine."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import threading
from typing import Any
import uuid

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows host fallback
    fcntl = None  # type: ignore[assignment]

from .contracts import (
    FACT_KINDS,
    PRIVACY_LEVELS,
    StateDeltaProposal,
    StateRecord,
    canonical_json,
    sha256_canonical,
)

_OP_STATUS: dict[str, str] = {
    "upsert": "active",
    "supersede": "active",
    "mark_unknown": "unknown",
    "resolve_open_item": "resolved",
}

_LOCK_REGISTRY_GUARD = threading.Lock()
_LOCK_REGISTRY: dict[str, CrossProcessFileLock] = {}


class VersionConflictError(ValueError):
    """Raised when a state delta targets a stale state version."""


class IdempotencyConflictError(ValueError):
    """Raised when a turn_id or dispatch key is reused with conflicting input."""


class CrossProcessFileLock:
    """Re-entrant per-thread and cross-process exclusive file lock."""

    def __init__(self, lock_path: Path):
        self.lock_path = lock_path
        self._tlock = threading.RLock()
        self._depth = 0
        self._fh: Any = None

    @contextmanager
    def acquire(self) -> Iterator[None]:
        with self._tlock:
            if self._depth == 0:
                self.lock_path.parent.mkdir(parents=True, exist_ok=True)
                self._fh = self.lock_path.open("a+", encoding="utf-8")
                if fcntl is not None:
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX)
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
                if self._depth == 0 and self._fh is not None:
                    try:
                        if fcntl is not None:
                            fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
                    finally:
                        self._fh.close()
                        self._fh = None


def get_file_lock(lock_path: Path) -> CrossProcessFileLock:
    """Return shared process lock wrapper for a canonical lock file path."""
    key = str(lock_path.resolve())
    with _LOCK_REGISTRY_GUARD:
        existing = _LOCK_REGISTRY.get(key)
        if existing is None:
            existing = CrossProcessFileLock(lock_path)
            _LOCK_REGISTRY[key] = existing
        return existing


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    tmp = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
    with tmp.open("wb") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(target)


def _parse_valid_jsonl_line(raw_line: bytes) -> dict[str, Any] | None:
    if not raw_line.endswith(b"\n"):
        return None
    try:
        text = raw_line.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not text.strip():
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


class StateStore:
    """Append-only JSONL operating-memory store with cross-process CAS and tail quarantine."""

    def __init__(
        self,
        root: Path | str,
        session_id: str,
        *,
        project_scope: str = "proj_alpha",
        owner_scope: str = "owner",
    ):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.session_id = session_id
        self.default_project_scope = project_scope
        self.default_owner_scope = owner_scope
        self.log_path = self.root / f"{session_id}.state_events.jsonl"
        self.quarantine_path = self.root / f"{session_id}.damaged_tails.jsonl"
        self.lock_path = self.root / f"{session_id}.state.lock"
        self._file_lock = get_file_lock(self.lock_path)
        self.state_version: int = 0
        self.last_turn_utc: str | None = None
        self.records: dict[str, StateRecord] = {}
        self.active_by_key: dict[str, StateRecord] = {}
        self.turn_receipts: dict[str, dict[str, Any]] = {}
        self.committed_turns: dict[str, dict[str, Any]] = {}
        self.dispatch_records: dict[str, dict[str, Any]] = {}
        self.quarantined_tails: list[dict[str, Any]] = []
        self.rebuild_from_log()

    def _reset_memory_unlocked(self) -> None:
        self.state_version = 0
        self.last_turn_utc = None
        self.records = {}
        self.active_by_key = {}
        self.turn_receipts = {}
        self.committed_turns = {}
        self.dispatch_records = {}

    def _compute_hash_unlocked(self) -> str:
        active_snapshot = [
            rec.to_dict()
            for _, rec in sorted(self.active_by_key.items(), key=lambda kv: kv[0])
        ]
        all_ids = sorted(self.records.keys())
        return sha256_canonical({
            "session_id": self.session_id,
            "state_version": self.state_version,
            "last_turn_utc": self.last_turn_utc,
            "active": active_snapshot,
            "record_ids": all_ids,
        })

    @property
    def state_hash(self) -> str:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            return self._compute_hash_unlocked()

    def _quarantine_bytes_unlocked(self, *, offset: int, raw_bytes: bytes, reason: str) -> dict[str, Any]:
        entry = {
            "session_id": self.session_id,
            "quarantined_at_byte_offset": offset,
            "reason": reason,
            "last_clean_state_version": self.state_version,
            "raw_utf8_lossy": raw_bytes.decode("utf-8", errors="replace"),
            "raw_hex": raw_bytes.hex(),
        }
        with self.quarantine_path.open("a", encoding="utf-8") as qfh:
            qfh.write(canonical_json(entry) + "\n")
            qfh.flush()
            os.fsync(qfh.fileno())
        self.quarantined_tails.append(entry)
        return entry

    def _append_event_unlocked(self, event: dict[str, Any]) -> None:
        line = (canonical_json(event) + "\n").encode("utf-8")
        with self.log_path.open("ab") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())

    def _handle_state_delta(self, event: dict[str, Any]) -> None:
        self.state_version = int(event["state_version"])
        self.last_turn_utc = event["learned_at_utc"]
        turn_id = event.get("turn_id")
        if isinstance(turn_id, str) and turn_id:
            self.committed_turns[turn_id] = {
                "turn_id": turn_id,
                "state_version": self.state_version,
                "learned_at_utc": event["learned_at_utc"],
                "user_request": event.get("user_request"),
            }
        for item in event["records"]:
            rec = StateRecord(**item)
            if rec.supersedes_id and rec.supersedes_id in self.records:
                prior = self.records[rec.supersedes_id]
                prior.status = "superseded"
                prior.superseded_by_id = rec.record_id
            self.records[rec.record_id] = rec
            if rec.status == "superseded":
                self.active_by_key.pop(rec.key, None)
            else:
                self.active_by_key[rec.key] = rec

    def _handle_turn_meta(self, event: dict[str, Any]) -> None:
        self.last_turn_utc = event["timestamp_utc"]
        turn_id = event.get("turn_id")
        if isinstance(turn_id, str) and turn_id:
            self.committed_turns.setdefault(
                turn_id,
                {
                    "turn_id": turn_id,
                    "state_version": self.state_version,
                    "learned_at_utc": event["timestamp_utc"],
                    "user_request": event.get("user_request"),
                },
            )

    def _handle_turn_receipt(self, event: dict[str, Any]) -> None:
        receipt = deepcopy(event["receipt"])
        self.turn_receipts[receipt["turn_id"]] = receipt

    def _handle_dispatch_accepted(self, event: dict[str, Any]) -> None:
        rec = deepcopy(event["dispatch"])
        self.dispatch_records[rec["request_id"]] = rec
        turn_id = rec.get("turn_id")
        if isinstance(turn_id, str) and turn_id:
            self.committed_turns.setdefault(
                turn_id,
                {
                    "turn_id": turn_id,
                    "state_version": self.state_version,
                    "learned_at_utc": rec.get("created_at_utc"),
                    "user_request": event.get("user_request"),
                },
            )

    def _handle_dispatch_artifact_bound(self, event: dict[str, Any]) -> None:
        req_id = event["request_id"]
        if req_id not in self.dispatch_records:
            return
        target = self.dispatch_records[req_id]
        target["status"] = event["status"]
        target["completed_at_utc"] = event["completed_at_utc"]
        artifacts = target.setdefault("artifacts", [])
        incoming = event["artifact"]
        dup = any(
            a.get("artifact_id") == incoming.get("artifact_id") and a.get("sha256") == incoming.get("sha256")
            for a in artifacts
        )
        if not dup:
            artifacts.append(deepcopy(incoming))

    def _apply_event(self, event: dict[str, Any]) -> None:
        handler = _EVENT_HANDLERS.get(str(event.get("event_type") or ""))
        if handler is not None:
            handler(self, event)

    def _sync_from_disk_unlocked(self) -> None:
        self._reset_memory_unlocked()
        if not self.log_path.exists():
            return
        raw_bytes = self.log_path.read_bytes()
        if not raw_bytes:
            return
        clean_chunks: list[bytes] = []
        offset = 0
        had_damage = False
        for raw_line in raw_bytes.splitlines(keepends=True):
            parsed = None if had_damage else _parse_valid_jsonl_line(raw_line)
            if parsed is None:
                self._quarantine_bytes_unlocked(
                    offset=offset,
                    raw_bytes=raw_line,
                    reason="after_damaged_line" if had_damage else "torn_or_corrupt_jsonl_line",
                )
                had_damage = True
            else:
                clean_chunks.append(raw_line)
                if parsed:
                    self._apply_event(parsed)
            offset += len(raw_line)
        if had_damage:
            _atomic_write_bytes(self.log_path, b"".join(clean_chunks))

    def rebuild_from_log(self) -> None:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()

    def _build_staged_record(
        self,
        *,
        idx: int,
        delta: StateDeltaProposal,
        expected_state_version: int,
        new_version: int,
        turn_id: str,
        learned_at_utc: str,
        proj: str,
        owner: str,
        batch_active: dict[str, StateRecord],
    ) -> StateRecord:
        if delta.expected_state_version != expected_state_version:
            raise VersionConflictError(
                f"Delta {idx} expected version {delta.expected_state_version}, current {self.state_version}"
            )
        if delta.kind not in FACT_KINDS:
            raise ValueError(f"Unsupported fact kind: {delta.kind}")
        if delta.privacy not in PRIVACY_LEVELS:
            raise ValueError(f"Unsupported privacy level: {delta.privacy}")
        status = _OP_STATUS.get(delta.op)
        if status is None:
            raise ValueError(f"Unsupported delta op: {delta.op}")
        prior = batch_active.get(delta.key)
        supersedes_id = prior.record_id if prior is not None else None
        rec_id = "rec_" + uuid.uuid5(
            uuid.NAMESPACE_URL, f"{self.session_id}:{turn_id}:{new_version}:{idx}:{delta.key}"
        ).hex[:16]
        return StateRecord(
            record_id=rec_id,
            key=delta.key,
            kind=delta.kind,
            value=deepcopy(delta.value),
            project_scope=delta.project_scope or proj,
            owner_scope=delta.owner_scope or owner,
            privacy=delta.privacy,
            source=delta.source,
            source_turn_id=turn_id,
            valid_at_utc=delta.valid_at_utc or learned_at_utc,
            learned_at_utc=learned_at_utc,
            state_version=new_version,
            status=status,
            shelf_life_seconds=delta.shelf_life_seconds,
            supersedes_id=supersedes_id,
            confidence=1.0,
        )

    def commit_deltas(
        self,
        deltas: list[StateDeltaProposal],
        *,
        expected_state_version: int,
        turn_id: str,
        learned_at_utc: str,
        default_project_scope: str | None = None,
        default_owner_scope: str | None = None,
        user_request: str | None = None,
    ) -> dict[str, Any]:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            if expected_state_version != self.state_version:
                raise VersionConflictError(
                    f"State version conflict: expected {expected_state_version}, current {self.state_version}"
                )
            if not deltas:
                return {"version": self.state_version, "hash": self._compute_hash_unlocked(), "applied": []}

            proj = default_project_scope or self.default_project_scope
            owner = default_owner_scope or self.default_owner_scope
            new_version = self.state_version + 1
            staged_records: list[dict[str, Any]] = []
            batch_active: dict[str, StateRecord] = dict(self.active_by_key)

            for idx, delta in enumerate(deltas):
                rec = self._build_staged_record(
                    idx=idx,
                    delta=delta,
                    expected_state_version=expected_state_version,
                    new_version=new_version,
                    turn_id=turn_id,
                    learned_at_utc=learned_at_utc,
                    proj=proj,
                    owner=owner,
                    batch_active=batch_active,
                )
                staged_records.append(rec.to_dict())
                batch_active[delta.key] = rec

            event: dict[str, Any] = {
                "event_type": "state_delta",
                "state_version": new_version,
                "prev_state_version": self.state_version,
                "turn_id": turn_id,
                "learned_at_utc": learned_at_utc,
                "records": staged_records,
            }
            if user_request is not None:
                event["user_request"] = user_request
            self._append_event_unlocked(event)
            self._handle_state_delta(event)
            return {
                "version": self.state_version,
                "hash": self._compute_hash_unlocked(),
                "applied": [r["record_id"] for r in staged_records],
            }

    def touch_turn_time(
        self,
        timestamp_utc: str,
        *,
        turn_id: str | None = None,
        user_request: str | None = None,
    ) -> None:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            event: dict[str, Any] = {"event_type": "turn_meta", "timestamp_utc": timestamp_utc}
            if turn_id is not None:
                event["turn_id"] = turn_id
            if user_request is not None:
                event["user_request"] = user_request
            self._append_event_unlocked(event)
            self._handle_turn_meta(event)

    def save_turn_receipt(self, receipt: dict[str, Any]) -> None:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            copied = deepcopy(receipt)
            self._append_event_unlocked({"event_type": "turn_receipt", "receipt": copied})
            self.turn_receipts[copied["turn_id"]] = copied

    def get_turn_receipt(self, turn_id: str) -> dict[str, Any] | None:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            rec = self.turn_receipts.get(turn_id)
            return deepcopy(rec) if rec is not None else None

    def get_committed_turn(self, turn_id: str) -> dict[str, Any] | None:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            info = self.committed_turns.get(turn_id)
            return deepcopy(info) if info is not None else None

    def save_dispatch_accepted(self, dispatch_record: dict[str, Any]) -> None:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            copied = deepcopy(dispatch_record)
            self._append_event_unlocked({"event_type": "dispatch_accepted", "dispatch": copied})
            self._handle_dispatch_accepted({"dispatch": copied})

    def save_dispatch_artifact(
        self,
        *,
        request_id: str,
        artifact: dict[str, Any],
        status: str,
        completed_at_utc: str,
    ) -> dict[str, Any]:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            if request_id not in self.dispatch_records:
                raise KeyError(f"Unknown dispatch request_id: {request_id}")
            existing_artifacts = self.dispatch_records[request_id].get("artifacts", [])
            for bound in existing_artifacts:
                if bound.get("artifact_id") == artifact.get("artifact_id"):
                    if bound.get("sha256") != artifact.get("sha256"):
                        raise IdempotencyConflictError(
                            f"Artifact {artifact.get('artifact_id')} rebound with conflicting sha256"
                        )
                    return deepcopy(self.dispatch_records[request_id])
            event = {
                "event_type": "dispatch_artifact_bound",
                "request_id": request_id,
                "artifact": deepcopy(artifact),
                "status": status,
                "completed_at_utc": completed_at_utc,
            }
            self._append_event_unlocked(event)
            self._handle_dispatch_artifact_bound(event)
            return deepcopy(self.dispatch_records[request_id])

    def get_dispatch(self, request_id: str) -> dict[str, Any] | None:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            rec = self.dispatch_records.get(request_id)
            return deepcopy(rec) if rec is not None else None

    def get_dispatch_for_turn(self, turn_id: str) -> dict[str, Any] | None:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            for rec in self.dispatch_records.values():
                if rec.get("turn_id") == turn_id:
                    return deepcopy(rec)
            return None

    def list_dispatches(self) -> list[dict[str, Any]]:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            items = [deepcopy(d) for d in self.dispatch_records.values()]
            items.sort(key=lambda d: (str(d.get("created_at_utc") or ""), str(d.get("request_id") or "")), reverse=True)
            return items

    def history_for_key(self, key: str) -> list[StateRecord]:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            matches = [deepcopy(r) for r in self.records.values() if r.key == key]
            matches.sort(key=lambda r: (r.state_version, r.learned_at_utc, r.record_id))
            return matches

    def all_active(self) -> list[StateRecord]:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            return [deepcopy(r) for r in self.active_by_key.values()]

    def recent_changes_since(
        self,
        since_utc: str | None,
        *,
        project_scope: str | None = None,
        owner_scope: str | None = None,
        allowed_privacy: tuple[str, ...] = ("public", "project"),
    ) -> list[dict[str, Any]]:
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            if not since_utc:
                return []
            proj = project_scope or self.default_project_scope
            owner = owner_scope or self.default_owner_scope
            items = [
                {"key": r.key, "kind": r.kind, "state_version": r.state_version, "status": r.status}
                for r in self.records.values()
                if r.learned_at_utc >= since_utc
                and r.project_scope == proj
                and r.owner_scope == owner
                and r.privacy in allowed_privacy
            ]
            items.sort(key=lambda item: (item["state_version"], item["key"]))
            return items

    def clean_restart_points(self) -> list[dict[str, Any]]:
        """List clean acknowledged turn boundaries (default restart = last question)."""
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            points = [
                {
                    "turn_id": rec["turn_id"],
                    "user_request": rec.get("user_request"),
                    "state_version": rec["state_after"]["version"],
                    "trusted_utc_now": rec.get("trusted_utc_now"),
                }
                for rec in self.turn_receipts.values()
            ]
            points.sort(key=lambda p: (p["state_version"], str(p["trusted_utc_now"] or ""), p["turn_id"]))
            return points

    def restart_from_clean_point(self, target_turn_id: str | None = None) -> dict[str, Any]:
        """Restart session from a chosen turn boundary (default: last complete user question), setting tail aside."""
        with self._file_lock.acquire():
            self._sync_from_disk_unlocked()
            points = self.clean_restart_points()
            if not points:
                return {"restarted_to_turn_id": None, "state_version": self.state_version}
            chosen = points[-1]["turn_id"] if target_turn_id is None else target_turn_id
            known_ids = {p["turn_id"] for p in points}
            if chosen not in known_ids:
                raise KeyError(f"Unknown clean restart turn_id: {chosen}")
            raw_lines = self.log_path.read_bytes().splitlines(keepends=True) if self.log_path.exists() else []
            keep_until = -1
            for idx, raw_line in enumerate(raw_lines):
                parsed = _parse_valid_jsonl_line(raw_line)
                if parsed and parsed.get("event_type") == "turn_receipt" and parsed["receipt"]["turn_id"] == chosen:
                    keep_until = idx
            if keep_until >= 0 and keep_until + 1 < len(raw_lines):
                tail_bytes = b"".join(raw_lines[keep_until + 1 :])
                offset = sum(len(x) for x in raw_lines[: keep_until + 1])
                self._quarantine_bytes_unlocked(offset=offset, raw_bytes=tail_bytes, reason=f"restart_from_{chosen}")
                _atomic_write_bytes(self.log_path, b"".join(raw_lines[: keep_until + 1]))
                self._sync_from_disk_unlocked()
            return {"restarted_to_turn_id": chosen, "state_version": self.state_version}


_EVENT_HANDLERS: dict[str, Callable[[StateStore, dict[str, Any]], None]] = {
    "state_delta": StateStore._handle_state_delta,
    "turn_meta": StateStore._handle_turn_meta,
    "turn_receipt": StateStore._handle_turn_receipt,
    "dispatch_accepted": StateStore._handle_dispatch_accepted,
    "dispatch_artifact_bound": StateStore._handle_dispatch_artifact_bound,
}


class EpisodeSink:
    """Offline storage for experimental saves; strictly isolated from runtime StateStore."""

    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "experimental_episodes.jsonl"
        self._file_lock = get_file_lock(self.root / "experimental_episodes.lock")

    def append(self, episode: dict[str, Any]) -> dict[str, Any]:
        payload = deepcopy(episode)
        payload["runtime_memory_eligible"] = False
        payload.setdefault("training_consent", "NOT_GRANTED")
        with self._file_lock.acquire():
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(canonical_json(payload) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        return payload

    def read_all(self) -> list[dict[str, Any]]:
        with self._file_lock.acquire():
            if not self.path.exists():
                return []
            return [
                json.loads(line)
                for line in self.path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
