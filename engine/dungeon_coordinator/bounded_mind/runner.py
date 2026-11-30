"""Offline bounded-mind Fox turn harness, fake model double, and replay check."""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
import re
import time
from typing import Any
import uuid

from .chronicler_bridge import ChroniclerBridge
from .clock import StepClock, TrustedClock
from .context_builder import ContextBuilder
from .contracts import (
    BudgetSpec,
    DispatchProposal,
    EPISODE_SCHEMA,
    ModelProposal,
    PolicySpec,
    RECEIPT_SCHEMA,
    StateDeltaProposal,
)
from .dispatcher import DispatchBridge
from .retrieval import RetrievalBroker
from .state_store import EpisodeSink, IdempotencyConflictError, StateStore, VersionConflictError
from .validator import TurnValidator


class FakeBoundedModel:
    """Stateless fake model inspecting only the current TurnPacket (never qualifies real inference)."""

    model_id = "fake-bounded-model-v1"
    is_fake = True

    def __init__(self) -> None:
        self.calls = 0

    def propose(self, policy_text: str, packet_dict: dict[str, Any]) -> ModelProposal:
        del policy_text
        self.calls += 1
        text = packet_dict["user_request"].strip()
        low = text.lower()
        ver = packet_dict["state_version"]
        now = packet_dict["trusted_utc_now"]
        deltas: list[StateDeltaProposal] = []
        facts = {f["key"]: f for f in packet_dict.get("scoped_facts", [])}
        unresolved = {f["key"]: f for f in packet_dict.get("unresolved_facts", [])}
        evidence = packet_dict.get("retrieved_evidence", [])

        budget_match = re.search(
            r"budget\s+cap\s+(?:is|to|changed\s+to)\s+(\d+)\s*([A-Za-z]{3})",
            text,
            re.IGNORECASE,
        )
        if budget_match:
            amount = int(budget_match.group(1))
            unit = budget_match.group(2).upper()
            op = "supersede" if "budget_cap" in facts or "correction" in low or "changed to" in low else "upsert"
            deltas.append(
                StateDeltaProposal(
                    op=op,
                    key="budget_cap",
                    kind="quantity",
                    value={"amount": amount, "unit": unit},
                    expected_state_version=ver,
                    source=f"user_turn:{packet_dict['turn_id']}",
                    valid_at_utc=now,
                )
            )

        style_match = re.search(r"report\s+style\s+(?:is|to)\s+([^.]+)", text, re.IGNORECASE)
        if style_match:
            deltas.append(
                StateDeltaProposal(
                    op="upsert",
                    key="report_style",
                    kind="preference",
                    value=style_match.group(1).strip(),
                    expected_state_version=ver,
                    source=f"user_turn:{packet_dict['turn_id']}",
                    valid_at_utc=now,
                )
            )

        insp_match = re.search(
            r"inspection\s+date\s+(?:is|to|changed\s+to)\s+(\d{4}-\d{2}-\d{2})",
            text,
            re.IGNORECASE,
        )
        if insp_match:
            op = "supersede" if "inspection_date" in facts or "correction" in low or "changed to" in low else "upsert"
            deltas.append(
                StateDeltaProposal(
                    op=op,
                    key="inspection_date",
                    kind="date",
                    value=insp_match.group(1),
                    expected_state_version=ver,
                    source=f"user_turn:{packet_dict['turn_id']}",
                    valid_at_utc=now,
                )
            )

        lead_match = re.search(
            r"supplier\s+lead\s+time\s+is\s+(\d+)\s+days(?:\s*\([^)]*shelf\s+life\s+(\d+)h[^)]*\))?",
            text,
            re.IGNORECASE,
        )
        if lead_match:
            shelf = int(lead_match.group(2)) * 3600 if lead_match.group(2) else None
            deltas.append(
                StateDeltaProposal(
                    op="upsert",
                    key="supplier_lead_time",
                    kind="quantity",
                    value={"amount": int(lead_match.group(1)), "unit": "days"},
                    expected_state_version=ver,
                    source=f"user_turn:{packet_dict['turn_id']}",
                    valid_at_utc=now,
                    shelf_life_seconds=shelf,
                )
            )

        if deltas:
            summary = ", ".join(f"{d.key}={d.value}" for d in deltas)
            return ModelProposal(act="answer", content=f"Recorded state update: {summary}.", state_deltas=deltas)

        if "run permit checklist check" in low:
            return ModelProposal(
                act="dispatch",
                content="Submitting permit_checklist_check to the deterministic local station.",
                dispatch=DispatchProposal(
                    target_runner="local_station",
                    action="permit_checklist_check",
                    arguments={"project_scope": packet_dict["project_scope"]},
                    rationale="Requested by user within allowed dispatch actions.",
                ),
            )

        if "budget cap" in low or "report style" in low:
            parts: list[str] = []
            cited: list[str] = []
            if "budget_cap" in facts:
                val = facts["budget_cap"]["value"]
                parts.append(f"budget cap is {val['amount']} {val['unit']}")
                cited.append("budget_cap")
            if "report_style" in facts:
                parts.append(f"preferred report style is {facts['report_style']['value']}")
                cited.append("report_style")
            if cited:
                return ModelProposal(act="answer", content="Confirmed: " + "; ".join(parts) + ".", state_fact_keys=cited)

        if "inspection date" in low and "inspection_date" in facts:
            return ModelProposal(
                act="answer",
                content=f"Confirmed inspection date: {facts['inspection_date']['value']}.",
                state_fact_keys=["inspection_date"],
            )

        if "supplier lead time" in low:
            if "supplier_lead_time" in unresolved:
                entry = unresolved["supplier_lead_time"]
                val = entry["value"]
                return ModelProposal(
                    act="answer",
                    content=(
                        f"Last recorded supplier lead time is {val['amount']} {val['unit']}, "
                        f"but it is STALE ({entry['elapsed_seconds']}s elapsed > {entry['shelf_life_seconds']}s shelf life)."
                    ),
                    state_fact_keys=["supplier_lead_time"],
                )
            if "supplier_lead_time" in facts:
                val = facts["supplier_lead_time"]["value"]
                return ModelProposal(
                    act="answer",
                    content=f"Supplier lead time is {val['amount']} {val['unit']}.",
                    state_fact_keys=["supplier_lead_time"],
                )

        if evidence and any(w in low for w in ("truss", "sprinkler", "memo", "status", "footing", "note")):
            top = evidence[0]
            return ModelProposal(
                act="answer",
                content=f"From {top['source_ref']}: {top['summary']}",
                evidence_refs=[top["evidence_id"]],
            )

        if "missing" in low or "verify" in low:
            return ModelProposal(
                act="insufficient_information",
                content="Insufficient verified evidence in the current packet to confirm that record.",
                missing_items=["verified_supporting_record"],
            )

        if "?" in text:
            return ModelProposal(
                act="ask",
                content="Required project specification is not in scoped state or retrieved evidence.",
                question="Please provide the supporting source document or exact value for this request.",
                missing_items=["requested_specification"],
            )

        return ModelProposal(
            act="answer",
            content=f"Logged check-in for {packet_dict['turn_id']}.",
            state_deltas=[
                StateDeltaProposal(
                    op="upsert",
                    key="last_checkin_note",
                    kind="fact",
                    value=text[:120],
                    expected_state_version=ver,
                    source=f"user_turn:{packet_dict['turn_id']}",
                    valid_at_utc=now,
                )
            ],
        )


class BoundedMindHarness:
    """Executes the deterministic bounded-mind turn loop offline."""

    def __init__(
        self,
        *,
        state_dir: Path | str,
        episode_dir: Path | str,
        session_id: str,
        model: Any,
        clock: TrustedClock | None = None,
        policy: PolicySpec | None = None,
        budgets: BudgetSpec | None = None,
        retrieval: Any = None,
        archive: Any = None,
        project_scope: str = "proj_alpha",
        owner_scope: str = "owner",
    ):
        self.state_dir = Path(state_dir)
        self.episode_dir = Path(episode_dir)
        self.session_id = session_id
        self.model = model
        self.clock = clock or StepClock()
        self.policy = policy or PolicySpec()
        self.budgets = budgets or BudgetSpec()
        self.retrieval = retrieval or RetrievalBroker()
        self.project_scope = project_scope
        self.owner_scope = owner_scope
        self.store = StateStore(
            self.state_dir,
            session_id,
            project_scope=project_scope,
            owner_scope=owner_scope,
        )
        self.episode_sink = EpisodeSink(self.episode_dir)
        self.context_builder = ContextBuilder()
        self.validator = TurnValidator()
        self.dispatcher = DispatchBridge()
        self.chronicler = ChroniclerBridge(archive)

    def _recover_committed_turn(
        self,
        *,
        turn_id: str,
        user_request: str,
        committed: dict[str, Any],
        turn_budgets: BudgetSpec,
        attachments: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        prior_req = committed.get("user_request")
        if prior_req is not None and prior_req != user_request:
            raise IdempotencyConflictError(f"Turn ID {turn_id} reused with different user_request")
        trusted_now = str(committed.get("learned_at_utc") or self.clock.now_utc())
        dispatch_rec = self.store.get_dispatch_for_turn(turn_id)
        packet = self.context_builder.build_packet(
            session_id=self.session_id,
            turn_id=turn_id,
            user_request=user_request,
            store=self.store,
            retrieval_result={"items": [], "omissions": []},
            policy=self.policy,
            budgets=turn_budgets,
            trusted_utc_now=trusted_now,
            project_scope=self.project_scope,
            owner_scope=self.owner_scope,
            attachments=attachments,
        )
        cur_state = {"version": self.store.state_version, "hash": self.store.state_hash}
        receipt = {
            "schema": RECEIPT_SCHEMA,
            "session_id": self.session_id,
            "turn_id": turn_id,
            "user_request": user_request,
            "trusted_utc_now": trusted_now,
            "policy_version": self.policy.policy_version,
            "model_identity": {
                "model_id": getattr(self.model, "model_id", type(self.model).__name__),
                "is_fake": bool(getattr(self.model, "is_fake", False)),
            },
            "act": "dispatch" if dispatch_rec else "answer",
            "question": None,
            "reply": f"Recovered committed turn {turn_id} after interrupted receipt write.",
            "validation": {"accepted": True, "errors": [], "warnings": []},
            "state_before": cur_state,
            "state_after": cur_state,
            "dispatch": dispatch_rec,
            "timing": {"wall_ms": 0, "token_counts": None},
            "archive": {"archived": False, "capture_failure": "recovered_after_interrupted_receipt"},
            "packet": packet,
            "replayed": True,
        }
        self.store.save_turn_receipt(receipt)
        return receipt

    def run_turn(
        self,
        turn_id: str,
        user_request: str,
        *,
        attachments: list[dict[str, Any]] | None = None,
        budgets: BudgetSpec | None = None,
        before_commit_hook: Callable[[StateStore], None] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(turn_id, str) or not turn_id.strip():
            raise ValueError("turn_id must be a non-empty string")
        if not isinstance(user_request, str) or not user_request.strip():
            raise ValueError("user_request must be a non-empty string")

        turn_budgets = budgets or self.budgets
        existing = self.store.get_turn_receipt(turn_id)
        if existing is not None:
            if existing.get("user_request") != user_request:
                raise IdempotencyConflictError(f"Turn ID {turn_id} reused with different user_request")
            return {**deepcopy(existing), "replayed": True}

        committed = self.store.get_committed_turn(turn_id)
        if committed is not None:
            return self._recover_committed_turn(
                turn_id=turn_id,
                user_request=user_request,
                committed=committed,
                turn_budgets=turn_budgets,
                attachments=attachments,
            )

        t0 = time.monotonic()
        trusted_now = self.clock.now_utc()
        self.store.rebuild_from_log()
        state_before = {"version": self.store.state_version, "hash": self.store.state_hash}

        retrieval_result = self.retrieval.retrieve(
            user_request,
            project_scope=self.project_scope,
            owner_scope=self.owner_scope,
            allowed_privacy=self.policy.allowed_privacy,
            limit=turn_budgets.max_evidence_items,
        )

        packet = self.context_builder.build_packet(
            session_id=self.session_id,
            turn_id=turn_id,
            user_request=user_request,
            store=self.store,
            retrieval_result=retrieval_result,
            policy=self.policy,
            budgets=turn_budgets,
            trusted_utc_now=trusted_now,
            project_scope=self.project_scope,
            owner_scope=self.owner_scope,
            attachments=attachments,
        )

        proposal = self.model.propose(self.policy.rules_text, deepcopy(packet))
        validation = self.validator.validate(proposal=proposal, packet=packet, policy=self.policy)

        if before_commit_hook is not None:
            before_commit_hook(self.store)

        dispatch_record: dict[str, Any] | None = None
        if validation.accepted:
            if proposal.state_deltas:
                try:
                    self.store.commit_deltas(
                        proposal.state_deltas,
                        expected_state_version=packet["state_version"],
                        turn_id=turn_id,
                        learned_at_utc=trusted_now,
                        default_project_scope=self.project_scope,
                        default_owner_scope=self.owner_scope,
                        user_request=user_request,
                    )
                except VersionConflictError as exc:
                    validation.accepted = False
                    validation.errors.append(str(exc))
            else:
                self.store.touch_turn_time(trusted_now, turn_id=turn_id, user_request=user_request)

        if validation.accepted and proposal.act == "dispatch" and proposal.dispatch is not None:
            dispatch_record = self.dispatcher.accept_dispatch(
                store=self.store,
                session_id=self.session_id,
                turn_id=turn_id,
                proposal=proposal.dispatch,
                created_at_utc=trusted_now,
            )

        state_after = {"version": self.store.state_version, "hash": self.store.state_hash}
        reply_text = (
            proposal.content
            if validation.accepted
            else "Turn proposal rejected by deterministic validation gate: " + "; ".join(validation.errors)
        )

        archive_receipt = self.chronicler.record_turn(
            session_id=self.session_id,
            turn_id=turn_id,
            timestamp_utc=trusted_now,
            user_record={
                "type": "message",
                "role": "user",
                "content": user_request,
                "turn_id": turn_id,
                "timestamp": trusted_now,
                "packet_hash": packet["packet_hash"],
                "state_version_before": state_before["version"],
            },
            assistant_record={
                "type": "message",
                "role": "assistant",
                "content": reply_text,
                "turn_id": turn_id,
                "timestamp": trusted_now,
                "act": proposal.act,
                "validation_accepted": validation.accepted,
                "state_version_after": state_after["version"],
            },
        )

        elapsed_ms = round((time.monotonic() - t0) * 1000)
        receipt = {
            "schema": RECEIPT_SCHEMA,
            "session_id": self.session_id,
            "turn_id": turn_id,
            "user_request": user_request,
            "trusted_utc_now": trusted_now,
            "policy_version": self.policy.policy_version,
            "model_identity": {
                "model_id": getattr(self.model, "model_id", type(self.model).__name__),
                "is_fake": bool(getattr(self.model, "is_fake", False)),
            },
            "act": proposal.act,
            "question": proposal.question if validation.accepted else None,
            "reply": reply_text,
            "validation": validation.to_dict(),
            "state_before": state_before,
            "state_after": state_after,
            "dispatch": dispatch_record,
            "timing": {
                "wall_ms": elapsed_ms,
                "token_counts": (
                    {
                        "prompt_tokens": usage.get("prompt_tokens"),
                        "completion_tokens": usage.get("completion_tokens"),
                    }
                    if isinstance((usage := getattr(self.model, "last_usage", None)), dict)
                    else None
                ),
            },
            "archive": archive_receipt,
            "packet": packet,
            "replayed": False,
        }
        self.store.save_turn_receipt(receipt)

        episode = {
            "schema": EPISODE_SCHEMA,
            "episode_id": "ep_" + uuid.uuid5(uuid.NAMESPACE_URL, f"{self.session_id}:{turn_id}").hex[:16],
            "session_id": self.session_id,
            "turn_id": turn_id,
            "privacy_classification": self.policy.egress_policy,
            "runtime_memory_eligible": False,
            "training_consent": "NOT_GRANTED",
            "policy_version": self.policy.policy_version,
            "packet": packet,
            "proposal": proposal.to_dict(),
            "validation": validation.to_dict(),
            "state_before": state_before,
            "state_after": state_after,
            "dispatch_request_id": dispatch_record["request_id"] if dispatch_record else None,
            "archive_receipt": archive_receipt,
            "failure_categories": [] if validation.accepted else ["gate_validation_rejected"],
        }
        self.episode_sink.append(episode)
        return receipt

    def verify_replay_modes(self) -> dict[str, Any]:
        """Distinguish state reconstruction, audit replay, and stochastic live re-execution."""
        rebuilt = StateStore(
            self.state_dir,
            self.session_id,
            project_scope=self.project_scope,
            owner_scope=self.owner_scope,
        )
        return {
            "session_id": self.session_id,
            "state_reconstruction": {
                "log_path": str(self.store.log_path),
                "live_version": self.store.state_version,
                "reconstructed_version": rebuilt.state_version,
                "live_hash": self.store.state_hash,
                "reconstructed_hash": rebuilt.state_hash,
                "matches_live_state": (
                    rebuilt.state_version == self.store.state_version
                    and rebuilt.state_hash == self.store.state_hash
                ),
            },
            "audit_replay": self.chronicler.audit_replay(self.session_id),
            "live_reexecution": {
                "stochastic_output_not_reproducible": True,
                "reason": (
                    "Stochastic model outputs cannot be guaranteed identical across live re-execution; "
                    "offline replay proves deterministic state reconstruction and audit log integrity only."
                ),
            },
        }
