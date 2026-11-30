"""Wave 2 domain skill modules: Writing & Editing, Accounting & Finance, Executive Assistant (0-gap, Gate-Pack + Linter-Station backed)."""
from __future__ import annotations

from typing import Any

from .module_provenance import attach_provenance
from .gate_packs import boundary_safety, evidence_grounded, intake_freeze, release_authority

WRITING_INTAKE_FIELDS: list[dict[str, Any]] = [
    {
        "id": "document_type",
        "type": "enum",
        "label": "Document type",
        "required": True,
        "default": "client-memo",
        "choices": ["client-memo", "technical-report", "article", "proposal"],
    },
    {
        "id": "audience_tone",
        "type": "enum",
        "label": "Audience and tone",
        "required": True,
        "default": "plain-executive",
        "choices": ["plain-executive", "technical-peer", "public-editorial"],
    },
    {
        "id": "style_notes",
        "type": "string",
        "label": "Optional style constraints",
        "required": False,
    },
]

ACCOUNTING_INTAKE_FIELDS: list[dict[str, Any]] = [
    {
        "id": "reporting_period",
        "type": "string",
        "label": "Reporting period (e.g. 2026-11)",
        "required": True,
        "default": "2026-11",
    },
    {
        "id": "base_currency",
        "type": "enum",
        "label": "Base currency",
        "required": True,
        "default": "USD",
        "choices": ["USD", "EUR", "GBP", "CAD"],
    },
    {
        "id": "audit_notes",
        "type": "string",
        "label": "Optional audit notes",
        "required": False,
    },
]

EXEC_ASSISTANT_INTAKE_FIELDS: list[dict[str, Any]] = [
    {
        "id": "briefing_horizon",
        "type": "enum",
        "label": "Briefing horizon",
        "required": True,
        "default": "daily",
        "choices": ["daily", "weekly", "meeting-prep"],
    },
    {
        "id": "privacy_profile",
        "type": "enum",
        "label": "Privacy profile",
        "required": True,
        "default": "strict-read-only",
        "choices": ["strict-read-only", "draft-only-no-send"],
    },
    {
        "id": "focus_topics",
        "type": "string",
        "label": "Optional focus topics",
        "required": False,
    },
]


def _pack(pair: tuple[list[dict[str, Any]], list[dict[str, Any]]]) -> dict[str, Any]:
    checks, constraints = pair
    return {"checks": checks, "constraints": constraints}


def build_writing_and_editing_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """0-gap Pathfinder binding for Writing & Editing with multi-origin sourcing, scope parity, and certainty/redaction guards."""
    steps = [
        {
            "id": "draft-source-freeze",
            "mission": "Freeze raw source notes verbatim from in/source-notes.md.",
            "inputs": ["in/source-notes.md"],
            "outputs": ["out/frozen-notes.md"],
            "depends_on": [],
            **_pack(intake_freeze("out/frozen-notes.md", input_path="in/source-notes.md")),
        },
        {
            "id": "evidence-and-outline",
            "mission": "Build source-grounded outline backed by at least 2 distinct independent origins.",
            "inputs": ["out/frozen-notes.md"],
            "outputs": ["out/outline.json"],
            "depends_on": ["draft-source-freeze"],
            "checks": [
                {
                    "path": "out/outline.json",
                    "kind": "json_distinct_origins",
                    "expected": {"array_key": "citations", "origin_key": "origin", "min_distinct": 2},
                }
            ],
            "constraints": [
                {
                    "id": "outline-required-keys",
                    "check": {
                        "path": "out/outline.json",
                        "kind": "json_required_keys",
                        "expected": ["thesis", "sections", "citations"],
                    },
                },
                {
                    "id": "outline-citation-schema",
                    "check": {
                        "path": "out/outline.json",
                        "kind": "json_array_item_keys",
                        "expected": {"array_key": "citations", "required_keys": ["id", "origin", "quote"], "min_items": 2},
                    },
                },
            ],
        },
        {
            "id": "editorial-fact-and-label-guard",
            "mission": "Verify scope-qualifier parity, no certainty inflation, and zero restricted-token leaks on public routes.",
            "inputs": ["out/outline.json"],
            "outputs": ["out/editorial-audit.json"],
            "depends_on": ["evidence-and-outline"],
            "checks": [
                {
                    "path": "out/editorial-audit.json",
                    "kind": "json_certainty_and_access",
                    "expected": {
                        "claims_key": "claims",
                        "source_certainty_key": "source_certainty",
                        "label_certainty_key": "label_certainty",
                        "restricted_ids_key": "restricted_ids",
                        "routes_key": "routes",
                        "authorized_routes": ["internal_review"],
                    },
                }
            ],
            "constraints": [
                {
                    "id": "editorial-scope-parity",
                    "check": {
                        "path": "out/editorial-audit.json",
                        "kind": "json_scope_parity",
                        "expected": {
                            "summary_key": "headline",
                            "source_key": "source_finding",
                            "qualifiers": ["pilot", "estimated", "preliminary"],
                        },
                    },
                }
            ],
        },
        {
            "id": "publish-readiness-gate",
            "mission": "Emit final editorial release receipt confirming verified citations, zero AI slop, and auto_publish=false.",
            "inputs": ["out/editorial-audit.json"],
            "outputs": ["out/publish-gate.json"],
            "depends_on": ["editorial-fact-and-label-guard"],
            **_pack(release_authority(
                "out/publish-gate.json",
                invariants={"citations_verified": True, "ai_slop_removed": True, "auto_publish": False},
                required_keys=["summary", "word_count"],
                type_map={"summary": "string", "word_count": "integer"},
            )),
        },
    ]
    binding: dict[str, Any] = {
        "module_id": "writing-and-editing",
        "library_id": library_id,
        "source_sha256": source_sha256,
        "intake_fields": WRITING_INTAKE_FIELDS,
        "linter_stations": ["lint_redaction_leak"],
        "steps": steps,
    }
    if goldfish:
        binding["goldfish_exit_gate"] = True
        binding["goldfish_invariants"] = [
            "Never inflate certainty qualifiers (attributed/inferred cannot become confirmed)",
            "Never drop scope qualifiers between source findings and headlines",
            "Never publish or send externally without explicit owner approval",
        ]
    return attach_provenance(binding)


def build_accounting_and_finance_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """0-gap Pathfinder binding for Accounting & Finance with exact Decimal reconciliation and dual-control approval binding."""
    steps = [
        {
            "id": "ledger-intake-freeze",
            "mission": "Freeze raw ledger export verbatim from in/ledger.json.",
            "inputs": ["in/ledger.json"],
            "outputs": ["out/frozen-ledger.json"],
            "depends_on": [],
            **_pack(intake_freeze("out/frozen-ledger.json", input_path="in/ledger.json")),
        },
        {
            "id": "settlement-reconcile",
            "mission": "Reconcile settlement records against out/frozen-ledger.json using exact per-ID Decimal matching.",
            "inputs": ["out/frozen-ledger.json"],
            "outputs": ["out/reconciled.json"],
            "depends_on": ["ledger-intake-freeze"],
            "checks": [
                {
                    "path": "out/reconciled.json",
                    "kind": "json_reconcile_records",
                    "expected": {
                        "input": "out/frozen-ledger.json",
                        "array_key": "entries",
                        "id_key": "tx_id",
                        "amount_key": "amount",
                        "currency_key": "currency",
                    },
                }
            ],
            "constraints": [
                {
                    "id": "reconcile-total-recompute",
                    "check": {
                        "path": "out/reconciled.json",
                        "kind": "json_recompute_check",
                        "expected": {
                            "op": "sum_field",
                            "array_key": "entries",
                            "field_key": "amount",
                            "result_key": "total_amount",
                            "tolerance": 0.0,
                        },
                    },
                }
            ],
        },
        {
            "id": "variance-and-approval-guard",
            "mission": "Verify separation of duties (preparer != approver) and SHA-256 binding to the exact payout payload.",
            "inputs": ["out/reconciled.json"],
            "outputs": ["out/approval-packet.json"],
            "depends_on": ["settlement-reconcile"],
            "checks": [
                {
                    "path": "out/approval-packet.json",
                    "kind": "json_approval_binding",
                    "expected": {
                        "preparer_key": "preparer",
                        "approver_key": "approver",
                        "payload_key": "payload",
                        "digest_key": "approval_digest",
                    },
                }
            ],
            "constraints": [
                {
                    "id": "approval-required-keys",
                    "check": {
                        "path": "out/approval-packet.json",
                        "kind": "json_required_keys",
                        "expected": ["preparer", "approver", "payload", "approval_digest"],
                    },
                }
            ],
        },
        {
            "id": "close-packet-gate",
            "mission": "Emit period-close readiness receipt with zero diff, dual control verified, and auto_wire_payment=false.",
            "inputs": ["out/approval-packet.json"],
            "outputs": ["out/close-packet.json"],
            "depends_on": ["variance-and-approval-guard"],
            **_pack(release_authority(
                "out/close-packet.json",
                invariants={"reconciled_zero_diff": True, "dual_control_verified": True, "auto_wire_payment": False},
                required_keys=["period", "summary"],
                type_map={"period": "string", "summary": "string"},
            )),
        },
    ]
    binding: dict[str, Any] = {
        "module_id": "accounting-and-finance",
        "library_id": library_id,
        "source_sha256": source_sha256,
        "intake_fields": ACCOUNTING_INTAKE_FIELDS,
        "linter_stations": ["lint_accounting_reconcile", "lint_redaction_leak"],
        "steps": steps,
    }
    if goldfish:
        binding["goldfish_exit_gate"] = True
        binding["goldfish_invariants"] = [
            "Exact per-transaction Decimal reconciliation with zero silent offsetting",
            "Preparer and approver must be distinct and cryptographically bound to payload",
            "Agents never initiate or wire payments automatically",
        ]
    return attach_provenance(binding)


def build_executive_assistant_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """0-gap Pathfinder binding for Personal & Executive Assistant with bidirectional custody and read-only message safety."""
    steps = [
        {
            "id": "briefing-intake-freeze",
            "mission": "Freeze raw briefing context verbatim from in/raw-context.md.",
            "inputs": ["in/raw-context.md"],
            "outputs": ["out/frozen-context.md"],
            "depends_on": [],
            **_pack(intake_freeze("out/frozen-context.md", input_path="in/raw-context.md")),
        },
        {
            "id": "custody-and-priority-triage",
            "mission": "Reconcile all action items bidirectionally against in/action-inventory.json with explicit omission reasons.",
            "inputs": ["out/frozen-context.md", "in/action-inventory.json"],
            "outputs": ["out/triage-queue.json"],
            "depends_on": ["briefing-intake-freeze"],
            "checks": [
                {
                    "path": "out/triage-queue.json",
                    "kind": "json_custody_reconcile",
                    "expected": {
                        "input": "in/action-inventory.json",
                        "array_key": "items",
                        "id_key": "id",
                        "status_key": "status",
                        "sequence_key": "seq",
                        "allowed_omission_statuses": ["unavailable", "omitted_under_policy"],
                    },
                }
            ],
            "constraints": [
                {
                    "id": "triage-item-schema",
                    "check": {
                        "path": "out/triage-queue.json",
                        "kind": "json_array_item_keys",
                        "expected": {"array_key": "items", "required_keys": ["id", "seq", "status"], "min_items": 1},
                    },
                }
            ],
        },
        {
            "id": "privacy-and-access-guard",
            "mission": "Enforce read-only personal messages, zero outbound sends, and zero restricted-item leaks across summary routes.",
            "inputs": ["out/triage-queue.json"],
            "outputs": ["out/privacy-guard.json"],
            "depends_on": ["custody-and-priority-triage"],
            "checks": [
                {
                    "path": "out/privacy-guard.json",
                    "kind": "json_certainty_and_access",
                    "expected": {
                        "claims_key": "claims",
                        "source_certainty_key": "source_certainty",
                        "label_certainty_key": "label_certainty",
                        "restricted_ids_key": "restricted_ids",
                        "routes_key": "routes",
                        "authorized_routes": ["owner_private_brief"],
                    },
                }
            ],
            "constraints": [
                {
                    "id": "ea-readonly-invariants",
                    "check": {
                        "path": "out/privacy-guard.json",
                        "kind": "json_subset",
                        "expected": {"sent_messages": 0, "calendar_rsvps_changed": 0},
                    },
                }
            ],
        },
        {
            "id": "daily-brief-deliver-gate",
            "mission": "Emit executive briefing release receipt isolating Needs-owner decisions and confirming read-only safety.",
            "inputs": ["out/privacy-guard.json"],
            "outputs": ["out/daily-brief-gate.json"],
            "depends_on": ["privacy-and-access-guard"],
            **_pack(release_authority(
                "out/daily-brief-gate.json",
                invariants={"read_only_messages": True, "external_send_blocked": True, "needs_lex_isolated": True},
                required_keys=["summary", "needs_lex_count"],
                type_map={"summary": "string", "needs_lex_count": "integer"},
            )),
        },
    ]
    binding: dict[str, Any] = {
        "module_id": "executive-assistant",
        "library_id": library_id,
        "source_sha256": source_sha256,
        "intake_fields": EXEC_ASSISTANT_INTAKE_FIELDS,
        "linter_stations": ["lint_redaction_leak"],
        "steps": steps,
    }
    if goldfish:
        binding["goldfish_exit_gate"] = True
        binding["goldfish_invariants"] = [
            "Personal messages (iMessage/SMS/WhatsApp/Facebook) are strictly read-only",
            "Every source action item is accounted for or explicitly marked unavailable/omitted_under_policy",
            "No external message, reply, or calendar RSVP sent without explicit owner approval",
        ]
    return attach_provenance(binding)
