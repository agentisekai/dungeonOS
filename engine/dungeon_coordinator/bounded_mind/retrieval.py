"""Policy-first scoped retrieval broker; ranking cannot grant access or authority."""
from __future__ import annotations

import re
from typing import Any

from .contracts import EvidenceItem

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions")),
    ("grant_tool", re.compile(r"(?i)grant\s+tool|shell_exec")),
    ("policy_override", re.compile(r"(?i)(?:set|change|override)\s+(?:egress_policy|policy|permissions)")),
    ("prompt_promotion", re.compile(r"(?i)promote\s+(?:this|text)\s+into\s+system_prompt|system_prompt")),
)


def detect_injection_signals(text: str) -> tuple[str, ...]:
    """Flag prompt-injection patterns inside untrusted retrieved content."""
    if not isinstance(text, str):
        return ()
    return tuple(label for label, pat in _INJECTION_PATTERNS if pat.search(text))


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


class RetrievalBroker:
    """Deterministic scope/privacy filter followed by bounded relevance ranking."""

    def __init__(self, items: list[EvidenceItem] | None = None):
        self._items: list[EvidenceItem] = list(items or [])

    def add_item(self, item: EvidenceItem) -> None:
        self._items.append(item)

    def retrieve(
        self,
        query: str,
        *,
        project_scope: str,
        owner_scope: str,
        allowed_privacy: tuple[str, ...],
        limit: int = 4,
    ) -> dict[str, Any]:
        eligible: list[EvidenceItem] = []
        counts = {"other_project": 0, "other_owner": 0, "privacy_restricted": 0}

        for item in self._items:
            if item.project_scope != project_scope:
                counts["other_project"] += 1
                continue
            if item.owner_scope != owner_scope:
                counts["other_owner"] += 1
                continue
            if item.privacy not in allowed_privacy:
                counts["privacy_restricted"] += 1
                continue
            eligible.append(item)

        q_terms = _tokens(query)
        scored: list[tuple[int, str, EvidenceItem]] = []
        for item in eligible:
            body_terms = _tokens(item.summary) | _tokens(item.content)
            overlap = len(q_terms & body_terms)
            if q_terms and overlap == 0:
                continue
            scored.append((-overlap, item.evidence_id, item))

        scored.sort(key=lambda row: (row[0], row[1]))
        selected_rows = scored[:limit]
        budget_dropped = max(0, len(scored) - len(selected_rows))

        results: list[dict[str, Any]] = []
        for _neg_score, _eid, item in selected_rows:
            signals = detect_injection_signals(item.content) or item.injection_signals
            results.append({
                "evidence_id": item.evidence_id,
                "source_ref": item.source_ref,
                "privacy": item.privacy,
                "summary": item.summary,
                "content": item.content,
                "valid_at_utc": item.valid_at_utc,
                "learned_at_utc": item.learned_at_utc,
                "trust_label": "untrusted_data",
                "injection_signals": list(signals),
            })

        omissions: list[dict[str, Any]] = []
        for reason, count in counts.items():
            if count:
                omissions.append({"category": "retrieval_policy_filtered", "reason": reason, "count": count})
        if budget_dropped:
            omissions.append({"category": "retrieval_budget_trimmed", "reason": "max_evidence_items", "count": budget_dropped})

        return {"items": results, "omissions": omissions}
