"""Single-admission prepared Scout tasks and atomic real execution progress receipts."""
from copy import deepcopy
from contextvars import copy_context
import json
from pathlib import Path
import threading
import time


def write_run_receipt(path, record):
    path = Path(path)
    temporary = path.with_suffix('.new')
    temporary.write_text(json.dumps(record, indent=2), encoding='utf-8')
    temporary.replace(path)
    from .shared_archive import mirror_run
    mirror_run(path, record)


def _tasks(service):
    # All creation and access occurs under the existing request custody lock.
    if not hasattr(service, '_prepared_scout_tasks'):
        service._prepared_scout_tasks = {}
    return service._prepared_scout_tasks


def register_scout_execution(service, request_id):
    with service.requests.lock:
        _tasks(service)[request_id] = threading.current_thread()


def release_scout_execution(service, request_id):
    with service.requests.lock:
        if _tasks(service).get(request_id) is threading.current_thread():
            _tasks(service).pop(request_id)


def prepared_scout_status(service, request_id):
    with service.requests.lock:
        record = service.requests.get(request_id)
        state, run = record.get('scout_state'), None
        task = _tasks(service).get(request_id)
        active = bool(state in ('STARTING', 'RUNNING') and task and task.is_alive())
        if state in ('STARTING', 'RUNNING') and not active:
            state = 'INTERRUPTED'
        if record.get('scout_run_id'):
            try:
                run = service.pathfinder.get_run(record['scout_run_id'])
            except (ValueError, OSError):
                run = None
        if run is not None:
            provenance = run.get('prepared_request') or {}
            if (run.get('run_id') != record['scout_run_id'] or run.get('board_id') != record['board_id']
                or provenance.get('source_request_id') != request_id
                or provenance.get('board_revision_id') != record.get('board_revision_id')
                or run.get('execution_purpose') != 'test' or run.get('qualification') != 'SCOUT_TEST_ONLY'
                or run.get('workflow_eligible') is not False):
                raise ValueError('Scout progress does not match its prepared request custody')
        return {'request_id': request_id, 'board_id': record['board_id'],
                'board_revision_id': record.get('board_revision_id'), 'scout_state': state,
                'active': active, 'run_id': record.get('scout_run_id'), 'run': deepcopy(run),
                'error': record.get('scout_error')}


def _execute(service, request_id, reservation):
    from .prepared_scout import execute_prepared_reservation
    try:
        execute_prepared_reservation(service, request_id, reservation)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        # The shared custody executor already persisted its held receipt; never auto-retry.
        return


def start_prepared_scout(service, request_id, *, max_steps=12):
    from .prepared_scout import reserve_prepared_scout
    if type(max_steps) is not int or not 1 <= max_steps <= 24:
        raise ValueError('Scout max_steps must be an integer from 1 to 24')
    stopping = getattr(service, 'stop_event', None)
    if stopping is not None and stopping.is_set():
        raise ValueError('Scout service is stopping; no new attempt was admitted')
    with service.requests.lock:
        existing = service.requests.get(request_id)
        if existing.get('scout_state'):
            return prepared_scout_status(service, request_id)
        record, reservation = reserve_prepared_scout(service, request_id, max_steps=max_steps)
        if reservation is None:
            return prepared_scout_status(service, request_id)
        ctx = copy_context()
        task = threading.Thread(target=ctx.run, args=(_execute, service, request_id, reservation),
                                name='prepared-scout-' + record['scout_attempt_id'], daemon=True)
        _tasks(service)[request_id] = task
        try:
            task.start()
        except RuntimeError as error:
            from .prepared_scout import _finish
            _finish(service, request_id, record['scout_attempt_id'], error=error)
            _tasks(service).pop(request_id, None)
            raise
        return prepared_scout_status(service, request_id)


def wait_for_scouts(service, timeout=0):
    """Lifecycle helper: wait a bounded time, never restart or cancel an active executor."""
    deadline = time.monotonic() + max(0, timeout)
    with service.requests.lock:
        tasks = list(_tasks(service).values())
    for task in tasks:
        if task is not threading.current_thread():
            task.join(max(0, deadline - time.monotonic()))
    return not any(task.is_alive() for task in tasks)
