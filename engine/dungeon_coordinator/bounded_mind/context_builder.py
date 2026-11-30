"""Bounded TurnPacket assembly with elapsed time, staleness, dispatch outcomes, and byte budgets."""
from __future__ import annotations

from copy import deepcopy
import json
import re
from typing import Any

from .clock import elapsed_seconds
from .contracts import BudgetSpec, PACKET_SCHEMA, PolicySpec, StateRecord, canonical_json, sha256_canonical
from .state_store import StateStore

_PRIORITY_KINDS = {"preference": 3, "quantity": 3, "date": 3, "unknown": 2, "open_item": 2, "fact": 1}


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _fact_entry(record: StateRecord, trusted_utc_now: str) -> dict[str, Any]:
    elapsed = elapsed_seconds(record.valid_at_utc, trusted_utc_now)
    stale = record.shelf_life_seconds is not None and elapsed > record.shelf_life_seconds
    return {
        "record_id": record.record_id,
        "key": record.key,
        "kind": record.kind,
        "value": deepcopy(record.value),
        "status": record.status,
        "source": record.source,
        "state_version": record.state_version,
        "valid_at_utc": record.valid_at_utc,
        "learned_at_utc": record.learned_at_utc,
        "elapsed_seconds": elapsed,
        "shelf_life_seconds": record.shelf_life_seconds,
        "is_stale": stale,
    }


def _score_fact(entry: dict[str, Any], query_terms: set[str]) -> tuple[int, int, int, str]:
    key_terms = _tokens(entry["key"].replace("_", " "))
    val_terms = _tokens(str(entry["value"]))
    overlap = 4 * len(query_terms & key_terms) + len(query_terms & val_terms)
    kind_boost = _PRIORITY_KINDS.get(entry["kind"], 1)
    return (-overlap, -kind_boost, -entry["state_version"], entry["key"])


def _dispatch_summaries(store: StateStore, limit: int) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for item in store.list_dispatches()[:limit]:
        summaries.append({
            "request_id": item["request_id"],
            "target_runner": item["target_runner"],
            "action": item["action"],
            "status": item["status"],
            "created_at_utc": item["created_at_utc"],
            "completed_at_utc": item["completed_at_utc"],
            "artifacts": deepcopy(item.get("artifacts", [])),
        })
    return summaries


def _trim_packet_to_budget(packet: dict[str, Any], max_bytes: int) -> int:
    def _measure() -> int:
        packet["packet_bytes"] = 0
        packet["packet_hash"] = ""
        return max(
            len(canonical_json(packet).encode("utf-8")),
            len(json.dumps(packet, ensure_ascii=False).encode("utf-8")),
        ) + 84

    trim_targets = (
        packet["reentry_brief"]["recent_changes"],
        packet["open_items"],
        packet["dispatch_status"],
        packet["scoped_facts"],
        packet["retrieved_evidence"],
        packet["unresolved_facts"],
    )
    dropped = 0
    while _measure() > max_bytes:
        target = next((bucket for bucket in trim_targets if bucket), None)
        if target is None:
            break
        target.pop()
        dropped += 1
    return dropped


class ContextBuilder:
    """Builds a frozen, budget-checked TurnPacket without raw transcripts or execution trails."""

    def build_packet(
        self,
        *,
        session_id: str,
        turn_id: str,
        user_request: str,
        store: StateStore,
        retrieval_result: dict[str, Any],
        policy: PolicySpec,
        budgets: BudgetSpec,
        trusted_utc_now: str,
        project_scope: str,
        owner_scope: str,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        omissions: list[dict[str, Any]] = list(retrieval_result.get("omissions", []))
        scope_filtered = {"other_project": 0, "other_owner": 0, "privacy_restricted": 0}
        eligible_entries: list[dict[str, Any]] = []

        for rec in store.all_active():
            if rec.project_scope != project_scope:
                scope_filtered["other_project"] += 1
                continue
            if rec.owner_scope != owner_scope:
                scope_filtered["other_owner"] += 1
                continue
            if rec.privacy not in policy.allowed_privacy:
                scope_filtered["privacy_restricted"] += 1
                continue
            eligible_entries.append(_fact_entry(rec, trusted_utc_now))

        for reason, count in scope_filtered.items():
            if count:
                omissions.append({"category": "state_policy_filtered", "reason": reason, "count": count})

        q_terms = _tokens(user_request)
        open_items = [e for e in eligible_entries if e["kind"] == "open_item" and e["status"] == "active"]
        unresolved_facts = [
            e
            for e in eligible_entries
            if e not in open_items and (e["status"] in ("unknown", "conflicting") or e["is_stale"])
        ]
        scoped_pool = [
            e
            for e in eligible_entries
            if e not in open_items and e not in unresolved_facts
        ]

        scoped_pool.sort(key=lambda e: _score_fact(e, q_terms))
        open_items.sort(key=lambda e: _score_fact(e, q_terms))
        unresolved_facts.sort(key=lambda e: _score_fact(e, q_terms))

        scoped_facts = scoped_pool[: budgets.max_facts]
        trimmed_facts = max(0, len(scoped_pool) - len(scoped_facts))
        kept_open = open_items[: budgets.max_open_items]
        trimmed_open = max(0, len(open_items) - len(kept_open))
        evidence = list(retrieval_result.get("items", []))[: budgets.max_evidence_items]
        dispatch_status = _dispatch_summaries(store, budgets.max_open_items)
        elapsed_last = elapsed_seconds(store.last_turn_utc, trusted_utc_now) if store.last_turn_utc else 0

        recent_changes = store.recent_changes_since(
            store.last_turn_utc,
            project_scope=project_scope,
            owner_scope=owner_scope,
            allowed_privacy=policy.allowed_privacy,
        )

        packet: dict[str, Any] = {
            "schema": PACKET_SCHEMA,
            "session_id": session_id,
            "turn_id": turn_id,
            "state_version": store.state_version,
            "state_hash": store.state_hash,
            "policy_version": policy.policy_version,
            "project_scope": project_scope,
            "owner_scope": owner_scope,
            "privacy_policy": {
                "egress_policy": policy.egress_policy,
                "allowed_privacy": list(policy.allowed_privacy),
            },
            "allowed_actions": list(policy.allowed_actions),
            "allowed_dispatch_actions": list(policy.allowed_dispatch_actions),
            "trusted_utc_now": trusted_utc_now,
            "last_turn_utc": store.last_turn_utc,
            "elapsed_since_last_turn_seconds": elapsed_last,
            "reentry_brief": {
                "elapsed_seconds": elapsed_last,
                "stale_count": sum(1 for e in unresolved_facts if e["is_stale"]),
                "unknown_or_conflicting_count": sum(
                    1 for e in unresolved_facts if e["status"] in ("unknown", "conflicting")
                ),
                "open_item_count": len(kept_open),
                "recent_changes": recent_changes,
            },
            "user_request": user_request,
            "attachments": list(attachments or []),
            "scoped_facts": scoped_facts,
            "unresolved_facts": unresolved_facts,
            "open_items": kept_open,
            "dispatch_status": dispatch_status,
            "retrieved_evidence": evidence,
            "omissions": omissions,
            "budgets": budgets.to_dict(),
            "packet_bytes": 0,
            "packet_hash": "",
        }

        budget_dropped = _trim_packet_to_budget(packet, budgets.max_packet_bytes)
        if trimmed_facts or trimmed_open or budget_dropped:
            packet["omissions"].append({
                "category": "context_budget_trimmed",
                "reason": "max_facts_or_byte_budget",
                "count": trimmed_facts + trimmed_open + budget_dropped,
            })
            _trim_packet_to_budget(packet, budgets.max_packet_bytes)

        packet["packet_bytes"] = 0
        packet["packet_hash"] = ""
        packet["packet_hash"] = sha256_canonical(packet)
        packet["packet_bytes"] = len(json.dumps(packet, ensure_ascii=False).encode("utf-8"))
        return packet
