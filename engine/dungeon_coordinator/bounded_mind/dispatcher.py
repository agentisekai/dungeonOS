"""Idempotent work-dispatch bridge separating acceptance from execution completion."""
from __future__ import annotations

from copy import deepcopy
from typing import Any
import uuid

from .contracts import DispatchProposal, canonical_json
from .state_store import IdempotencyConflictError, StateStore


class DispatchBridge:
    """Tracks typed dispatch request IDs and artifact bindings across restarts."""

    @staticmethod
    def request_id_for(session_id: str, turn_id: str, target_runner: str, action: str) -> str:
        raw = f"{session_id}:{turn_id}:{target_runner}:{action}"
        return "dreq_" + uuid.uuid5(uuid.NAMESPACE_URL, raw).hex[:24]

    def accept_dispatch(
        self,
        *,
        store: StateStore,
        session_id: str,
        turn_id: str,
        proposal: DispatchProposal,
        created_at_utc: str,
    ) -> dict[str, Any]:
        req_id = self.request_id_for(session_id, turn_id, proposal.target_runner, proposal.action)
        existing = store.get_dispatch(req_id)
        if existing is not None:
            if canonical_json(existing["arguments"]) != canonical_json(proposal.arguments):
                raise IdempotencyConflictError(f"Dispatch {req_id} already exists with different arguments")
            return {**existing, "idempotent_replay": True}

        record = {
            "request_id": req_id,
            "session_id": session_id,
            "turn_id": turn_id,
            "target_runner": proposal.target_runner,
            "action": proposal.action,
            "arguments": deepcopy(proposal.arguments),
            "rationale": proposal.rationale,
            "status": "ACCEPTED_PENDING_EXECUTION",
            "created_at_utc": created_at_utc,
            "completed_at_utc": None,
            "artifacts": [],
        }
        store.save_dispatch_accepted(record)
        return {**record, "idempotent_replay": False}

    def bind_artifact(
        self,
        *,
        store: StateStore,
        request_id: str,
        artifact_id: str,
        artifact_sha256: str,
        artifact_kind: str,
        completed_at_utc: str,
    ) -> dict[str, Any]:
        artifact = {
            "artifact_id": artifact_id,
            "sha256": artifact_sha256,
            "kind": artifact_kind,
            "bound_at_utc": completed_at_utc,
        }
        return store.save_dispatch_artifact(
            request_id=request_id,
            artifact=artifact,
            status="COMPLETED",
            completed_at_utc=completed_at_utc,
        )
