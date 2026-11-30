"""Persistent bounded native queue lanes; real stores own claims and checkpoints."""
from contextvars import copy_context
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import stat
import threading


def worker_lane_count(config):
    value = config.get('max_concurrent_dungeons', 2)
    if type(value) is not int or not 1 <= value <= 4:
        raise ValueError('max_concurrent_dungeons must be an integer between 1 and 4')
    return value


class _PausedBeforeExecution:
    paused_at_checkpoint = True
    all_cleared = False
    results = ()

    def __init__(self, job):
        self.saved = deepcopy(job.result_summary or {})

    def to_dict(self):
        return {**self.saved, 'all_cleared': False, 'paused_at_checkpoint': True}


@dataclass(frozen=True)
class _Workspace:
    path: Path
    identity: tuple
    ancestors: frozenset


def _workspace(path):
    path = Path(path).resolve(strict=True)
    identities = []
    for directory in (path, *path.parents):
        info = directory.stat()
        if not stat.S_ISDIR(info.st_mode) or not info.st_ino:
            raise ValueError('Workspace directory identity is unavailable')
        identities.append((info.st_dev, info.st_ino))
    return _Workspace(path, identities[0], frozenset(identities))


def _overlap(left, right):
    return any(a.path == b.path or a.path.is_relative_to(b.path) or b.path.is_relative_to(a.path)
               or a.identity in b.ancestors or b.identity in a.ancestors for a in left for b in right)


class _ClaimGate:
    """Native claims fenced against service shutdown; no replacement queue state."""
    def __init__(self, owner, lane):
        self.owner, self.lane = owner, lane
        self.context = copy_context()

    def claim_next(self, worker_id):
        with self.owner.admission_lock:
            if self.owner.stop.is_set():
                return None
            job = self.owner.store.claim_next(worker_id)
            if job is not None:
                self.owner._state(self.lane, 'CLAIMED', job.job_id)
            return job

    def complete(self, *args, **kwargs):
        return self.context.copy().run(self.owner.store.complete, *args, **kwargs)


class QueueLanes:
    def __init__(self, store, runner, *, count, stop, wake, admission_lock, error_changed):
        self.store, self.runner, self.count = store, runner, count
        self.stop, self.wake, self.admission_lock = stop, wake, admission_lock
        self.error_changed = error_changed
        self.condition = threading.Condition()
        self.states = {n: {'state': 'STOPPED', 'job_id': None, 'error': None, 'error_job_id': None} for n in range(count)}
        self.active_roots, self.waiters = {}, []

    def snapshot(self):
        with self.condition:
            return {'configured': self.count, 'lanes': [dict(lane=n, **v) for n, v in self.states.items()]}

    def _state(self, lane, state, job_id=None, *, clear_error=False, error=None):
        with self.condition:
            row = self.states[lane]
            affected = row['job_id']
            row.update(state=state, job_id=job_id)
            if clear_error or error is not None:
                row['error'] = error
                row['error_job_id'] = affected if error is not None else None
            self.error_changed(next((v['error'] for v in self.states.values() if v['error']), None))
            self.condition.notify_all()

    def _workspace_turn(self, lane, job, roots):
        with self.condition:
            self.waiters.append((lane, roots))
        try:
            while True:
                # Match close/claim lock order; shutdown and runner admission are atomic.
                with self.admission_lock:
                    with self.condition:
                        if self.stop.is_set() or self.store.get_job(job.job_id).payload.get('pause_at_checkpoint'):
                            return False
                        earlier = [r for n, r in self.waiters[:next(i for i, w in enumerate(self.waiters) if w[0] == lane)]]
                        if not any(_overlap(roots, r) for r in [*self.active_roots.values(), *earlier]):
                            self.active_roots[lane] = roots
                            self._state(lane, 'RUNNING', job.job_id)
                            return True
                        self._state(lane, 'WAITING_WORKSPACE', job.job_id)
                with self.condition:
                    self.condition.wait(timeout=0.5)
        finally:
            with self.condition:
                self.waiters = [w for w in self.waiters if w[0] != lane]

    def _execute(self, lane, job):
        from dsh.dispatcher import parse_mission_card
        roots = tuple({_workspace(parse_mission_card(p).workspace_root) for p in job.payload['card_paths']})
        if not self._workspace_turn(lane, job, roots):
            return _PausedBeforeExecution(job)
        try:
            return self.runner(job)
        finally:
            with self.condition:
                self.active_roots.pop(lane, None)
                self.condition.notify_all()

    def _lane(self, lane):
        try:
            from dsh.queue import QueueWorkerPool
            context = copy_context()
            pool = QueueWorkerPool(_ClaimGate(self, lane), max_concurrent_dungeons=1,
                                   runner_fn=lambda job: context.run(self._execute, lane, job))
            while not self.stop.is_set():
                context = copy_context()
                self._state(lane, 'IDLE')
                try:
                    outcomes = pool.drain(max_jobs=1)
                    if outcomes:
                        self._state(lane, 'IDLE', clear_error=True)
                except Exception as exc:  # health: allow BLE001 -- Native queue/store extension errors stay visible per lane; unrelated lanes must continue without exposing exception text.
                    self._state(lane, 'ERROR', error=type(exc).__name__)
                    outcomes = []
                if not outcomes:
                    self.wake.wait(1)
                    self.wake.clear()
        except Exception as exc:  # health: allow BLE001 -- A failed lane startup must stop admissions and expose its error rather than silently lose bounded capacity.
            self._state(lane, 'ERROR', error=type(exc).__name__)
            with self.admission_lock:
                self.stop.set()
                self.wake.set()
        finally:
            self._state(lane, 'STOPPED')

    def run(self):
        threads = []
        try:
            for lane in range(self.count):
                context = copy_context()
                thread = threading.Thread(target=context.run, args=(self._lane, lane),
                                          daemon=True, name=f'dungeon-lane-{lane + 1}')
                thread.start()
                threads.append(thread)
        except BaseException:
            with self.admission_lock:
                self.stop.set()
                self.wake.set()
            raise
        finally:
            for thread in threads:
                thread.join()
