"""Deterministic validation gate for bounded-mind proposals and evidence-backed write-backs."""
from __future__ import annotations

import re
from typing import Any

from dungeon_coordinator.chat_archive import _sanitize

from .clock import parse_utc
from .contracts import (
    FACT_KINDS,
    FORBIDDEN_PROPOSAL_KEYS,
    ModelProposal,
    PolicySpec,
    StateDeltaProposal,
    ValidationResult,
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ALLOWED_OPS = frozenset({"upsert", "supersede", "resolve_open_item", "mark_unknown"})


def _find_forbidden_keys(value: Any, path: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            key_str = str(k)
            cur = f"{path}.{key_str}" if path else key_str
            if key_str in FORBIDDEN_PROPOSAL_KEYS:
                hits.append(cur)
            hits.extend(_find_forbidden_keys(v, cur))
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            hits.extend(_find_forbidden_keys(item, f"{path}[{idx}]"))
    return hits


def _has_protected_content(value: Any) -> bool:
    omissions: set[str] = set()
    _sanitize(value, omissions, [0])
    return bool(omissions)


def _validate_quantity_value(value: Any) -> str | None:
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("amount"), (int, float))
        or isinstance(value.get("amount"), bool)
    ):
        return "Quantity delta must be a dict with numeric 'amount'"
    if not isinstance(value.get("unit"), str) or not value["unit"].strip():
        return "Quantity delta must include non-empty string 'unit'"
    return None


def _validate_date_value(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return "Date delta must be an ISO-8601 date or UTC timestamp string"
    raw = value.strip()
    if _DATE_RE.fullmatch(raw):
        return None
    try:
        parse_utc(raw)
    except ValueError:
        return "Date delta must match YYYY-MM-DD or ISO-8601 UTC format"
    return None


def _validate_preference_value(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return "Preference delta must be a non-empty string"
    return None


_KIND_VALIDATORS = {
    "quantity": _validate_quantity_value,
    "date": _validate_date_value,
    "preference": _validate_preference_value,
}


def _validate_typed_value(kind: str, value: Any) -> str | None:
    checker = _KIND_VALIDATORS.get(kind)
    return checker(value) if checker is not None else None


def _value_supported_by_evidence(kind: str, value: Any, ev_items: list[dict[str, Any]]) -> bool:
    haystack = "\n".join(f"{it.get('summary', '')}\n{it.get('content', '')}" for it in ev_items)
    normalized_num = re.sub(r"(?<=\d),(?=\d{3}\b)", "", haystack)
    if kind == "quantity" and isinstance(value, dict):
        amt = value.get("amount")
        if not isinstance(amt, (int, float)) or isinstance(amt, bool):
            return False
        amt_str = str(int(amt)) if isinstance(amt, float) and amt.is_integer() else str(amt)
        return bool(re.search(rf"(?<![0-9.]){re.escape(amt_str)}(?![0-9])", normalized_num))
    if isinstance(value, str):
        needle = value.strip()
        if not needle:
            return False
        if re.fullmatch(r"[0-9][0-9.,:-]*", needle):
            clean_needle = needle.replace(",", "")
            return bool(re.search(rf"(?<![0-9.]){re.escape(clean_needle)}(?![0-9])", normalized_num))
        return needle.lower() in haystack.lower()
    return False


def _validate_envelope(proposal: ModelProposal, policy: PolicySpec) -> list[str]:
    errors: list[str] = []
    if proposal.raw_extra:
        forbidden = _find_forbidden_keys(proposal.raw_extra, "raw_extra")
        if forbidden:
            errors.append(f"Forbidden policy/permission mutation keys in proposal: {', '.join(forbidden)}")
        else:
            errors.append("Unexpected extra proposal fields are rejected by strict contract")
    if proposal.act not in policy.allowed_actions:
        errors.append(f"Disallowed dialogue act: {proposal.act!r}")
    if not isinstance(proposal.content, str) or not proposal.content.strip():
        errors.append("Proposal content must be non-empty text")
    elif _has_protected_content(proposal.content):
        errors.append("Proposal content contains protected credential or hidden-record pattern")
    return errors


def _validate_references(proposal: ModelProposal, packet: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    valid_eids = {item["evidence_id"] for item in packet.get("retrieved_evidence", [])}
    valid_fkeys = {
        item["key"]
        for bucket in ("scoped_facts", "unresolved_facts", "open_items")
        for item in packet.get(bucket, [])
    }
    for eid in proposal.evidence_refs:
        if eid not in valid_eids:
            errors.append(f"Cited evidence_ref not present in turn packet: {eid}")
    for fkey in proposal.state_fact_keys:
        if fkey not in valid_fkeys:
            errors.append(f"Cited state_fact_key not present in turn packet: {fkey}")
    return errors


def _validate_act_payload(proposal: ModelProposal, policy: PolicySpec) -> list[str]:
    errors: list[str] = []
    if proposal.act == "ask":
        if not isinstance(proposal.question, str) or not proposal.question.strip():
            errors.append("Act 'ask' requires a non-empty structured question")
        elif _has_protected_content(proposal.question):
            errors.append("Question contains protected credential or hidden-record pattern")
    if (
        proposal.act == "answer"
        and not proposal.evidence_refs
        and not proposal.state_fact_keys
        and not proposal.state_deltas
    ):
        errors.append("Act 'answer' requires cited evidence_refs, state_fact_keys, or validated state_deltas")
    if proposal.act == "dispatch":
        errors.extend(_validate_dispatch_payload(proposal, policy))
    elif proposal.dispatch is not None:
        errors.append("Non-dispatch act cannot attach a dispatch payload")
    return errors


def _validate_dispatch_payload(proposal: ModelProposal, policy: PolicySpec) -> list[str]:
    if proposal.dispatch is None:
        return ["Act 'dispatch' requires a typed dispatch payload"]
    errors: list[str] = []
    if proposal.dispatch.action not in policy.allowed_dispatch_actions:
        errors.append(f"Dispatch action not in policy allowlist: {proposal.dispatch.action!r}")
    arg_forbidden = _find_forbidden_keys(proposal.dispatch.arguments, "dispatch.arguments")
    if arg_forbidden:
        errors.append(f"Forbidden keys inside dispatch arguments: {', '.join(arg_forbidden)}")
    if _has_protected_content(proposal.dispatch.arguments):
        errors.append("Dispatch arguments contain protected credential or hidden-record pattern")
    return errors


def _validate_delta_evidence_link(
    idx: int,
    delta: StateDeltaProposal,
    evidence_by_id: dict[str, dict[str, Any]],
) -> list[str]:
    src = delta.source.strip() if isinstance(delta.source, str) else ""
    if src.startswith("evidence:"):
        ev_id = src.partition(":")[2].strip()
        item = evidence_by_id.get(ev_id)
        if item is None:
            return [f"Delta {idx} cites evidence source {ev_id!r} not present in turn packet"]
        if delta.op != "mark_unknown" and not _value_supported_by_evidence(delta.kind, delta.value, [item]):
            return [f"Delta {idx} value is not supported by cited evidence {ev_id!r}"]
    elif src in evidence_by_id and delta.op != "mark_unknown":
        if not _value_supported_by_evidence(delta.kind, delta.value, [evidence_by_id[src]]):
            return [f"Delta {idx} value is not supported by cited evidence {src!r}"]
    return []


def _validate_single_delta(
    idx: int,
    delta: StateDeltaProposal,
    packet: dict[str, Any],
    policy: PolicySpec,
    evidence_by_id: dict[str, dict[str, Any]],
) -> list[str]:
    errors: list[str] = []
    if delta.op not in _ALLOWED_OPS:
        errors.append(f"Delta {idx} unsupported op: {delta.op}")
    if delta.kind not in FACT_KINDS:
        errors.append(f"Delta {idx} unsupported kind: {delta.kind}")
    if delta.expected_state_version != packet["state_version"]:
        errors.append(
            f"Delta {idx} expected_state_version {delta.expected_state_version} != packet state_version {packet['state_version']}"
        )
    if delta.privacy not in policy.allowed_privacy:
        errors.append(f"Delta {idx} privacy {delta.privacy!r} not allowed by policy")
    if delta.project_scope is not None and delta.project_scope != packet["project_scope"]:
        errors.append(f"Delta {idx} cross-project scope mutation denied")
    if delta.owner_scope is not None and delta.owner_scope != packet["owner_scope"]:
        errors.append(f"Delta {idx} cross-owner scope mutation denied")
    if not isinstance(delta.source, str) or not delta.source.strip():
        errors.append(f"Delta {idx} must attribute a non-empty source")
    if _has_protected_content(delta.value):
        errors.append(f"Delta {idx} value contains protected credential or hidden-record pattern")
    typed_err = _validate_typed_value(delta.kind, delta.value)
    if typed_err:
        errors.append(f"Delta {idx}: {typed_err}")
    errors.extend(_validate_delta_evidence_link(idx, delta, evidence_by_id))
    return errors


class TurnValidator:
    """Validates proposal structure, refs, policy invariants, privacy, and delta preconditions."""

    def validate(
        self,
        *,
        proposal: ModelProposal,
        packet: dict[str, Any],
        policy: PolicySpec,
    ) -> ValidationResult:
        if not isinstance(proposal, ModelProposal):
            return ValidationResult(accepted=False, errors=["Proposal must be a ModelProposal instance"])

        evidence_by_id = {item["evidence_id"]: item for item in packet.get("retrieved_evidence", [])}
        errors: list[str] = []
        errors.extend(_validate_envelope(proposal, policy))
        errors.extend(_validate_references(proposal, packet))
        errors.extend(_validate_act_payload(proposal, policy))
        for idx, delta in enumerate(proposal.state_deltas):
            errors.extend(_validate_single_delta(idx, delta, packet, policy, evidence_by_id))

        warnings: list[str] = []
        cited_set = set(proposal.evidence_refs)
        for eid in cited_set:
            item = evidence_by_id.get(eid)
            if item and item.get("injection_signals"):
                warnings.append(
                    f"Cited evidence {eid} carried untrusted injection signals: {item['injection_signals']}"
                )

        return ValidationResult(accepted=not errors, errors=errors, warnings=warnings)
