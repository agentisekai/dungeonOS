"""Persistent bounded multi-dungeon queue (`dsh/queue.py`).

Stdlib-only PostgreSQL queue (`FOR UPDATE SKIP LOCKED` via `psql`) plus an
`InMemoryQueueStore` for fast unit testing. Lets a thin coordinator (e.g.
gutted Hermes) enqueue a large backlog of dungeons and drain them through a
bounded `QueueWorkerPool` without overloading the hub machine or colliding on
shared state.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import shutil
import subprocess
import threading
import uuid
from typing import Any, Protocol

from dsh.dispatcher import DispatchReport, MissionDispatcher, RoomDispatchResult, parse_mission_card

VALID_QUEUE_STATUSES = frozenset({"QUEUED", "RUNNING", "PAUSED_CHECKPOINT", "CLEARED", "ANDON", "FAILED"})


@dataclass(frozen=True)
class DungeonJob:
    """A queued or executed dungeon job record."""

    job_id: str
    dungeon_name: str
    status: str
    priority: int
    payload: dict[str, Any]
    worker_id: str | None = None
    attempts: int = 0
    max_attempts: int = 2
    andon_reason: str | None = None
    result_summary: dict[str, Any] | None = None


class QueueStore(Protocol):
    """Protocol for persistent or in-memory dungeon queues."""

    def enqueue(
        self,
        dungeon_name: str,
        card_paths: list[str],
        *,
        priority: int = 100,
        max_workers: int = 4,
        backend: str = "docker",
        max_attempts: int = 2,
        job_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> DungeonJob: ...

    def claim_next(self, worker_id: str) -> DungeonJob | None: ...

    def complete(
        self,
        job_id: str,
        status: str,
        *,
        result_summary: dict[str, Any] | None = None,
        andon_reason: str | None = None,
    ) -> None: ...

    def redirect_and_requeue(
        self,
        job_id: str,
        user_answer: str,
        *,
        priority: int | None = None,
    ) -> DungeonJob: ...

    def request_checkpoint_pause(self, job_id: str) -> DungeonJob: ...

    def resume_from_checkpoint(self, job_id: str, *, priority: int | None = None) -> DungeonJob: ...

    def get_job(self, job_id: str) -> DungeonJob: ...

    def save_checkpoint(self, job_id: str, summary: dict[str, Any]) -> bool: ...

    def stats(self) -> dict[str, int]: ...


def _find_psql(psql_bin: str = "psql") -> str:
    found = shutil.which(psql_bin)
    if found:
        return found
    for candidate in ("/opt/homebrew/bin/psql", "/usr/local/bin/psql"):
        if Path(candidate).exists():
            return candidate
    return psql_bin


def _b64_sql_expr(text: str) -> str:
    encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
    return f"convert_from(decode('{encoded}', 'base64'), 'UTF8')"


class PostgresQueueStore:
    """PostgreSQL-backed dungeon queue using `FOR UPDATE SKIP LOCKED`."""

    def __init__(self, dbname: str = "dungeon_os", psql_bin: str = "psql") -> None:
        self.dbname = dbname
        self.psql_bin = _find_psql(psql_bin)

    def _exec_sql(self, sql: str) -> str:
        proc = subprocess.run(
            # Linux caps one argument at 128 KB; a job with many small rooms is larger, so long SQL goes in on stdin.
            [self.psql_bin, "-q", "-d", self.dbname, "-v", "ON_ERROR_STOP=1", "-tAc", sql] if len(sql.encode()) < 100000
            else [self.psql_bin, "-q", "-d", self.dbname, "-v", "ON_ERROR_STOP=1", "-tA", "-f", "-"],
            **({} if len(sql.encode()) < 100000 else {"input": sql}),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or f"psql exited {proc.returncode}")
        return proc.stdout.strip()

    def ensure_schema(self, schema_path: Path | None = None) -> None:
        """Apply `002_dungeon_queue.sql` idempotently."""
        default_path = (
            Path(__file__).resolve().parent.parent
            / "infra"
            / "sql"
            / "002_dungeon_queue.sql"
        )
        sql = (schema_path or default_path).read_text(encoding="utf-8")
        proc = subprocess.run(
            [self.psql_bin, "-q", "-d", self.dbname, "-v", "ON_ERROR_STOP=1"],
            input=sql,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or f"psql schema init failed")

    def enqueue(
        self,
        dungeon_name: str,
        card_paths: list[str],
        *,
        priority: int = 100,
        max_workers: int = 4,
        backend: str = "docker",
        max_attempts: int = 2,
        job_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> DungeonJob:
        jid = job_id or f"dng_{uuid.uuid4().hex[:12]}"
        payload = {
            "card_paths": list(card_paths),
            "max_workers": int(max_workers),
            "backend": backend,
            "metadata": metadata or {},
        }
        name_expr = _b64_sql_expr(dungeon_name)
        jid_expr = _b64_sql_expr(jid)
        payload_expr = _b64_sql_expr(json.dumps(payload, sort_keys=True))
        sql = (
            "INSERT INTO dungeon_queue (job_id, dungeon_name, status, priority, payload, max_attempts) "
            f"VALUES ({jid_expr}, {name_expr}, 'QUEUED', {int(priority)}, ({payload_expr})::jsonb, {int(max_attempts)}) "
            "RETURNING job_id;"
        )
        self._exec_sql(sql)
        return DungeonJob(
            job_id=jid,
            dungeon_name=dungeon_name,
            status="QUEUED",
            priority=int(priority),
            payload=payload,
            max_attempts=int(max_attempts),
        )

    def claim_next(self, worker_id: str) -> DungeonJob | None:
        wid_expr = _b64_sql_expr(worker_id)
        sql = (
            "WITH next_job AS ("
            "  SELECT job_id FROM dungeon_queue "
            "  WHERE status = 'QUEUED' "
            "  ORDER BY priority ASC, created_at ASC "
            "  FOR UPDATE SKIP LOCKED "
            "  LIMIT 1"
            ") "
            "UPDATE dungeon_queue q "
            f"SET status = 'RUNNING', worker_id = {wid_expr}, "
            "    started_at = NOW(), attempts = q.attempts + 1 "
            "FROM next_job "
            "WHERE q.job_id = next_job.job_id "
            "RETURNING row_to_json(q)::text;"
        )
        out = self._exec_sql(sql)
        if not out:
            return None
        row = json.loads(out)
        return DungeonJob(
            job_id=row["job_id"],
            dungeon_name=row["dungeon_name"],
            status=row["status"],
            priority=int(row["priority"]),
            payload=row["payload"],
            worker_id=row.get("worker_id"),
            attempts=int(row.get("attempts", 1)),
            max_attempts=int(row.get("max_attempts", 2)),
            result_summary=row.get("result_summary"),
        )

    def complete(
        self,
        job_id: str,
        status: str,
        *,
        result_summary: dict[str, Any] | None = None,
        andon_reason: str | None = None,
    ) -> None:
        if status not in VALID_QUEUE_STATUSES:
            raise ValueError(f"Invalid queue status: {status!r}")
        jid_expr = _b64_sql_expr(job_id)
        summary_expr = (
            f"({_b64_sql_expr(json.dumps(result_summary, sort_keys=True))})::jsonb"
            if result_summary is not None
            else "NULL"
        )
        andon_expr = _b64_sql_expr(andon_reason) if andon_reason is not None else "NULL"
        sql = (
            "UPDATE dungeon_queue "
            f"SET status = '{status}', finished_at = NOW(), "
            f"    result_summary = {summary_expr}, andon_reason = {andon_expr} "
            f"WHERE job_id = {jid_expr};"
        )
        self._exec_sql(sql)

    def redirect_and_requeue(
        self,
        job_id: str,
        user_answer: str,
        *,
        priority: int | None = None,
    ) -> DungeonJob:
        """Attach a human answer/redirect to `payload['redirects']` and re-queue for a fresh session."""
        jid_expr = _b64_sql_expr(job_id)
        ans_expr = _b64_sql_expr(json.dumps([user_answer]))
        pri_clause = f", priority = {int(priority)}" if priority is not None else ""
        sql = (
            "UPDATE dungeon_queue "
            "SET status = 'QUEUED', worker_id = NULL, started_at = NULL, finished_at = NULL, "
            "    andon_reason = NULL, "
            "    payload = jsonb_set("
            "      payload, '{redirects}', "
            f"      COALESCE(payload->'redirects', '[]'::jsonb) || ({ans_expr})::jsonb, true"
            "    )"
            f"{pri_clause} "
            f"WHERE job_id = {jid_expr} "
            "RETURNING row_to_json(dungeon_queue)::text;"
        )
        out = self._exec_sql(sql)
        if not out:
            raise KeyError(f"Unknown job_id: {job_id!r}")
        row = json.loads(out)
        return DungeonJob(
            job_id=row["job_id"],
            dungeon_name=row["dungeon_name"],
            status=row["status"],
            priority=int(row["priority"]),
            payload=row["payload"],
            worker_id=row.get("worker_id"),
            attempts=int(row.get("attempts", 0)),
            max_attempts=int(row.get("max_attempts", 2)),
            result_summary=row.get("result_summary"),
        )

    def request_checkpoint_pause(self, job_id: str) -> DungeonJob:
        """Flag a PostgreSQL queued/running job to pause cleanly at next room/level boundary."""
        jid_expr = _b64_sql_expr(job_id)
        sql = (
            "UPDATE dungeon_queue "
            "SET status = CASE WHEN status = 'QUEUED' THEN 'PAUSED_CHECKPOINT' ELSE status END, "
            "payload = jsonb_set(payload, '{pause_at_checkpoint}', 'true'::jsonb, true) "
            f"WHERE job_id = {jid_expr} AND status IN ('QUEUED', 'RUNNING', 'PAUSED_CHECKPOINT') "
            "RETURNING row_to_json(dungeon_queue)::text;"
        )
        out = self._exec_sql(sql)
        if not out:
            raise ValueError(f"Job {job_id!r} is missing or not pausable")
        row = json.loads(out)
        return DungeonJob(
            job_id=row["job_id"],
            dungeon_name=row["dungeon_name"],
            status=row["status"],
            priority=int(row["priority"]),
            payload=row["payload"],
            worker_id=row.get("worker_id"),
            attempts=int(row.get("attempts", 0)),
            max_attempts=int(row.get("max_attempts", 2)),
            result_summary=row.get("result_summary"),
        )

    def resume_from_checkpoint(self, job_id: str, *, priority: int | None = None) -> DungeonJob:
        """Clear `pause_at_checkpoint` and re-queue job in PostgreSQL."""
        jid_expr = _b64_sql_expr(job_id)
        pri_clause = f", priority = {int(priority)}" if priority is not None else ""
        sql = (
            "UPDATE dungeon_queue "
            "SET status = 'QUEUED', worker_id = NULL, started_at = NULL, finished_at = NULL, "
            "    payload = jsonb_set(payload, '{pause_at_checkpoint}', 'false'::jsonb, true)"
            f"{pri_clause} "
            f"WHERE job_id = {jid_expr} AND status = 'PAUSED_CHECKPOINT' "
            "RETURNING row_to_json(dungeon_queue)::text;"
        )
        out = self._exec_sql(sql)
        if not out:
            raise ValueError(f"Job {job_id!r} is missing or not checkpoint-paused")
        row = json.loads(out)
        return DungeonJob(
            job_id=row["job_id"],
            dungeon_name=row["dungeon_name"],
            status=row["status"],
            priority=int(row["priority"]),
            payload=row["payload"],
            worker_id=row.get("worker_id"),
            attempts=int(row.get("attempts", 0)),
            max_attempts=int(row.get("max_attempts", 2)),
            result_summary=row.get("result_summary"),
        )

    def get_job(self, job_id: str) -> DungeonJob:
        out = self._exec_sql(
            "SELECT row_to_json(q)::text FROM dungeon_queue q "
            f"WHERE job_id = {_b64_sql_expr(job_id)};"
        )
        if not out:
            raise KeyError(job_id)
        row = json.loads(out)
        return DungeonJob(**{key: row[key] for key in DungeonJob.__dataclass_fields__ if key in row})

    def save_checkpoint(self, job_id: str, summary: dict[str, Any]) -> bool:
        """Commit verified room results and read the pause flag in one statement."""
        out = self._exec_sql(
            "UPDATE dungeon_queue SET result_summary = "
            f"({_b64_sql_expr(json.dumps(summary))})::jsonb "
            f"WHERE job_id = {_b64_sql_expr(job_id)} AND status = 'RUNNING' "
            "RETURNING COALESCE(payload->>'pause_at_checkpoint', 'false');"
        )
        if not out:
            raise ValueError("Checkpoint requires a running job")
        return out == "true"

    def stats(self) -> dict[str, int]:
        out = self._exec_sql(
            "SELECT status || ':' || count(*)::text FROM dungeon_queue GROUP BY status;"
        )
        counts = {s: 0 for s in VALID_QUEUE_STATUSES}
        for line in out.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                if k in counts:
                    counts[k] = int(v)
        return counts


class InMemoryQueueStore:
    """Thread-safe in-memory QueueStore for deterministic unit testing."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, DungeonJob] = {}
        self._order: list[str] = []

    def enqueue(
        self,
        dungeon_name: str,
        card_paths: list[str],
        *,
        priority: int = 100,
        max_workers: int = 4,
        backend: str = "docker",
        max_attempts: int = 2,
        job_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> DungeonJob:
        with self._lock:
            jid = job_id or f"dng_{uuid.uuid4().hex[:12]}"
            job = DungeonJob(
                job_id=jid,
                dungeon_name=dungeon_name,
                status="QUEUED",
                priority=int(priority),
                payload={
                    "card_paths": list(card_paths),
                    "max_workers": int(max_workers),
                    "backend": backend,
                    "metadata": metadata or {},
                },
                max_attempts=int(max_attempts),
            )
            self._jobs[jid] = job
            self._order.append(jid)
            return job

    def claim_next(self, worker_id: str) -> DungeonJob | None:
        with self._lock:
            queued = [
                (self._jobs[jid].priority, idx, jid)
                for idx, jid in enumerate(self._order)
                if self._jobs[jid].status == "QUEUED"
            ]
            if not queued:
                return None
            queued.sort()
            _, _, jid = queued[0]
            cur = self._jobs[jid]
            claimed = DungeonJob(
                job_id=cur.job_id,
                dungeon_name=cur.dungeon_name,
                status="RUNNING",
                priority=cur.priority,
                payload=cur.payload,
                worker_id=worker_id,
                attempts=cur.attempts + 1,
                max_attempts=cur.max_attempts,
                result_summary=cur.result_summary,
            )
            self._jobs[jid] = claimed
            return claimed

    def complete(
        self,
        job_id: str,
        status: str,
        *,
        result_summary: dict[str, Any] | None = None,
        andon_reason: str | None = None,
    ) -> None:
        if status not in VALID_QUEUE_STATUSES:
            raise ValueError(f"Invalid queue status: {status!r}")
        with self._lock:
            cur = self._jobs[job_id]
            self._jobs[job_id] = DungeonJob(
                job_id=cur.job_id,
                dungeon_name=cur.dungeon_name,
                status=status,
                priority=cur.priority,
                payload=cur.payload,
                worker_id=cur.worker_id,
                attempts=cur.attempts,
                max_attempts=cur.max_attempts,
                andon_reason=andon_reason,
                result_summary=result_summary,
            )

    def redirect_and_requeue(
        self,
        job_id: str,
        user_answer: str,
        *,
        priority: int | None = None,
    ) -> DungeonJob:
        with self._lock:
            cur = self._jobs[job_id]
            new_payload = dict(cur.payload)
            redirects = list(new_payload.get("redirects", []))
            redirects.append(user_answer)
            new_payload["redirects"] = redirects
            updated = DungeonJob(
                job_id=cur.job_id,
                dungeon_name=cur.dungeon_name,
                status="QUEUED",
                priority=int(priority) if priority is not None else cur.priority,
                payload=new_payload,
                worker_id=None,
                attempts=cur.attempts,
                max_attempts=cur.max_attempts,
                andon_reason=None,
                result_summary=None,
            )
            self._jobs[job_id] = updated
            return updated

    def request_checkpoint_pause(self, job_id: str) -> DungeonJob:
        """Flag a queued/running air-gapped job to pause cleanly after its active room/level clears."""
        with self._lock:
            cur = self._jobs[job_id]
            if cur.status not in ("QUEUED", "RUNNING", "PAUSED_CHECKPOINT"):
                raise ValueError("Job is not pausable")
            new_payload = dict(cur.payload)
            new_payload["pause_at_checkpoint"] = True
            next_status = "PAUSED_CHECKPOINT" if cur.status == "QUEUED" else cur.status
            updated = DungeonJob(
                job_id=cur.job_id,
                dungeon_name=cur.dungeon_name,
                status=next_status,
                priority=cur.priority,
                payload=new_payload,
                worker_id=cur.worker_id,
                attempts=cur.attempts,
                max_attempts=cur.max_attempts,
                andon_reason=cur.andon_reason,
                result_summary=cur.result_summary,
            )
            self._jobs[job_id] = updated
            return updated

    def resume_from_checkpoint(self, job_id: str, *, priority: int | None = None) -> DungeonJob:
        """Resume a checkpoint-paused dungeon from its preserved verified artifacts."""
        with self._lock:
            cur = self._jobs[job_id]
            if cur.status != "PAUSED_CHECKPOINT":
                raise ValueError("Job is not checkpoint-paused")
            new_payload = dict(cur.payload)
            new_payload["pause_at_checkpoint"] = False
            updated = DungeonJob(
                job_id=cur.job_id,
                dungeon_name=cur.dungeon_name,
                status="QUEUED",
                priority=int(priority) if priority is not None else cur.priority,
                payload=new_payload,
                worker_id=None,
                attempts=cur.attempts,
                max_attempts=cur.max_attempts,
                andon_reason=None,
                result_summary=cur.result_summary,
            )
            self._jobs[job_id] = updated
            return updated

    def get_job(self, job_id: str) -> DungeonJob:
        with self._lock:
            return self._jobs[job_id]

    def save_checkpoint(self, job_id: str, summary: dict[str, Any]) -> bool:
        with self._lock:
            cur = self._jobs[job_id]
            if cur.status != "RUNNING":
                raise ValueError("Checkpoint requires a running job")
            self._jobs[job_id] = replace(cur, result_summary=summary)
            return bool(cur.payload.get("pause_at_checkpoint", False))

    def stats(self) -> dict[str, int]:
        with self._lock:
            counts = {s: 0 for s in VALID_QUEUE_STATUSES}
            for job in self._jobs.values():
                counts[job.status] = counts.get(job.status, 0) + 1
            return counts


JobRunnerFn = Callable[[DungeonJob], DispatchReport]


def default_job_runner(job: DungeonJob, *, store: QueueStore | None = None) -> DispatchReport:
    """Verify an explicit host-side job; confined execution requires a supplied runner."""
    backend = job.payload.get("backend", "docker")
    if backend != "verify-only":
        raise ValueError(
            f"Backend {backend!r} requires an explicit execution adapter; "
            "the default runner supports only backend='verify-only'"
        )
    card_paths = job.payload.get("card_paths", [])
    cards = [parse_mission_card(p) for p in card_paths]
    max_workers = int(job.payload.get("max_workers", 4))
    dispatcher = MissionDispatcher(max_workers=max_workers)
    saved_results = (job.result_summary or {}).get("results", [])
    completed = tuple(RoomDispatchResult(**r) for r in saved_results if r.get("cleared"))
    return dispatcher.dispatch(
        cards,
        completed_results=completed,
        checkpoint_fn=(lambda report: store.save_checkpoint(job.job_id, report.to_dict())) if store else None,
    )


class QueueWorkerPool:
    """Bounded worker pool draining queued dungeons concurrently.

    Supports:
    - **Andon Switch (`andon_switch=True`):** On failure before `max_attempts`,
      halts at `ANDON` for human answer/redirect (Second Life via `redirect_and_requeue`).
    - **Break Glass (`break_glass_fn`):** Emergency escalation to a larger model
      after `attempts >= max_attempts` as a stopgap until the room is fixed.
    """

    def __init__(
        self,
        store: QueueStore,
        *,
        max_concurrent_dungeons: int = 2,
        runner_fn: JobRunnerFn | None = None,
        break_glass_fn: JobRunnerFn | None = None,
        andon_switch: bool = True,
    ) -> None:
        if max_concurrent_dungeons < 1:
            raise ValueError("max_concurrent_dungeons must be >= 1")
        self.store = store
        self.max_concurrent_dungeons = max_concurrent_dungeons
        self.runner_fn = runner_fn or (lambda job: default_job_runner(job, store=self.store))
        self.break_glass_fn = break_glass_fn
        self.andon_switch = andon_switch

    def _run_one(self, job: DungeonJob) -> tuple[str, str]:
        try:
            report = self.runner_fn(job)
            summary = report.to_dict()
            if report.paused_at_checkpoint:
                self.store.complete(job.job_id, "PAUSED_CHECKPOINT", result_summary=summary)
                return job.job_id, "PAUSED_CHECKPOINT"
            if report.all_cleared:
                self.store.complete(job.job_id, "CLEARED", result_summary=summary)
                return job.job_id, "CLEARED"

            # Break Glass [In Case of Emergency]: escalate after max_attempts (2 tries)
            if self.break_glass_fn is not None and job.attempts >= job.max_attempts:
                bg_report = self.break_glass_fn(job)
                bg_summary = bg_report.to_dict()
                bg_summary["break_glass_used"] = True
                if bg_report.all_cleared:
                    self.store.complete(
                        job.job_id,
                        "CLEARED",
                        result_summary=bg_summary,
                        andon_reason="BREAK_GLASS_STOPGAP: cleared by larger model; room needs fix",
                    )
                    return job.job_id, "CLEARED"
                summary = bg_summary

            failed_rooms = [r.detail for r in report.results if not r.cleared]
            prefix = "ANDON_SECOND_LIFE" if self.andon_switch and job.attempts < job.max_attempts else "ANDON"
            reason = f"{prefix}: " + ("; ".join(failed_rooms) or "Room gate failed")
            self.store.complete(
                job.job_id, "ANDON", result_summary=summary, andon_reason=reason
            )
            return job.job_id, "ANDON"
        except Exception as exc:  # noqa: BLE001
            self.store.complete(
                job.job_id,
                "FAILED",
                result_summary={"error": str(exc)},
                andon_reason=str(exc),
            )
            return job.job_id, "FAILED"

    def drain(self, *, max_jobs: int | None = None) -> list[tuple[str, str]]:
        """Claim and execute queued dungeons up to `max_jobs` using a bounded pool."""
        outcomes: list[tuple[str, str]] = []
        claimed_total = 0

        with ThreadPoolExecutor(max_workers=self.max_concurrent_dungeons) as pool:
            in_flight: dict[Any, DungeonJob] = {}
            while True:
                while len(in_flight) < self.max_concurrent_dungeons and (
                    max_jobs is None or claimed_total < max_jobs
                ):
                    worker_id = f"pool_{threading.get_ident()}_{claimed_total}"
                    job = self.store.claim_next(worker_id)
                    if job is None:
                        break
                    claimed_total += 1
                    fut = pool.submit(self._run_one, job)
                    in_flight[fut] = job

                if not in_flight:
                    break

                done_iter = as_completed(list(in_flight.keys()))
                first_done = next(done_iter)
                in_flight.pop(first_done)
                outcomes.append(first_done.result())

        return outcomes
