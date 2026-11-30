"""Measure provider-reported Pathfinder token usage within a single run."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from .artifact_protocol import ArtifactProtocolError

_ACTIVE = ContextVar('pathfinder_model_usage', default=None)


def _valid_count(value):
    return value if type(value) is int and value >= 0 else None


@dataclass
class _Counts:
    calls_attempted: int = 0
    calls_reported: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None

    def add(self, sent, received):
        self.calls_attempted += 1
        self.calls_reported += int(sent is not None and received is not None)
        if sent is not None:
            self.input_tokens = (self.input_tokens or 0) + sent
        if received is not None:
            self.output_tokens = (self.output_tokens or 0) + received

    def snapshot(self):
        return {'calls_attempted': self.calls_attempted, 'calls_reported': self.calls_reported,
                'input_tokens': self.input_tokens if self.calls_attempted else 0,
                'output_tokens': self.output_tokens if self.calls_attempted else 0}



class ModelCallLimit(Exception):
    """Raised before dispatch when this run has spent its approved model calls."""

    def __init__(self, stage, limit):
        self.stage = stage
        super().__init__(f"Model call limit reached ({limit}). The last verified checkpoint was kept.")


def frontier_model_budget(rooms, retry_calls, *, goldfish, review_exit, scripted_order=False):
    # one "which room next" call per room, unless a script orders the rooms; one call per model room
    planned = (0 if scripted_order else len(rooms)) + sum(not room.get('station_id') for room in rooms)
    if goldfish:
        planned += sum(bool(room.get('goldfish_preflight')) for room in rooms) + int(review_exit)
    return {'planned_calls': planned, 'retry_calls': retry_calls, 'call_limit': planned + retry_calls}

class RunModelUsage:
    def __init__(self, budget=None):
        self._budget = {**budget, 'exhausted': False} if budget is not None else None
        self._total = _Counts()
        self._stages = {}

    @contextmanager
    def collect(self):
        token = _ACTIVE.set(self)
        try:
            yield
        finally:
            _ACTIVE.reset(token)

    def admit(self, stage):
        if self._budget is not None and self._total.calls_attempted >= self._budget['call_limit']:
            self._budget['exhausted'] = True
            raise ModelCallLimit(stage, self._budget['call_limit'])

    def record(self, stage, result):
        result = result if isinstance(result, dict) else {}
        sent = _valid_count(result.get('input_tokens'))
        received = _valid_count(result.get('output_tokens'))
        self._total.add(sent, received)
        self._stages.setdefault(stage, _Counts()).add(sent, received)

    def snapshot(self):
        result = {**self._total.snapshot(),
                  'stages': {stage: counts.snapshot() for stage, counts in self._stages.items()}}
        if self._budget is not None:
            result['budget'] = dict(self._budget)
        return result


def measured_generate(models, stage, *args, **options):
    usage = _ACTIVE.get()
    if usage is not None:
        usage.admit(stage)
    result = None
    try:
        result = models.generate(*args, **options)
        return result
    except ArtifactProtocolError as error:
        result = error.model_usage
        raise
    finally:
        if usage is not None:
            usage.record(stage, result)
