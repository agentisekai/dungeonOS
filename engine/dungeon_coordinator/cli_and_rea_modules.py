"""Converted DungeonOS modules for CLI-Anything and REA (Reverse Engineering Assistant), 0-gap & Goldfish-gated."""
from __future__ import annotations

from typing import Any

from .module_provenance import attach_provenance
from .gate_packs import boundary_safety, intake_freeze, release_authority, structured_graph

CLI_ANYTHING_INTAKE_FIELDS: list[dict[str, Any]] = [
    {
        "id": "interface_choice",
        "type": "enum",
        "label": "Chosen interface tier (cheapest first)",
        "description": "Decide first: plain script > existing CLI-Hub harness > generated 7-phase harness > MCP > GUI last resort.",
        "required": True,
        "default": "cli-hub-existing",
        "choices": [
            "plain-script",
            "cli-hub-existing",
            "generate-7-phase-harness",
            "mcp-server",
            "gui-last-resort",
        ],
    },
    {
        "id": "target_software",
        "type": "string",
        "label": "Target software or internal tool",
        "required": True,
        "default": "libreoffice",
    },
    {
        "id": "source_or_hub_ref",
        "type": "string",
        "label": "Optional repo path, URL, or CLI-Hub harness name",
        "required": False,
    },
]

REA_INTAKE_FIELDS: list[dict[str, Any]] = [
    {
        "id": "rea_route",
        "type": "enum",
        "label": "REA investigation route",
        "description": "Select the specialized REA route; all routes inherit rea-evidence-method discipline.",
        "required": True,
        "default": "rea-web-browser",
        "choices": [
            "rea-web-browser",
            "rea-electron-javascript",
            "rea-android-apk",
            "rea-evidence-method",
        ],
    },
    {
        "id": "execution_mode",
        "type": "enum",
        "label": "Execution & contact policy",
        "required": True,
        "default": "offline-read-only",
        "choices": ["offline-read-only", "authorized-bounded-scenario"],
    },
    {
        "id": "target_sha256_or_url",
        "type": "string",
        "label": "Exact artifact SHA-256 or authorized target URL",
        "required": True,
        "default": "sha256:pending-intake",
    },
    {
        "id": "focused_question",
        "type": "string",
        "label": "One focused investigation question",
        "required": True,
        "default": "Inventory supplied artifact without runtime execution.",
    },
]


def _pack(pair: tuple[list[dict[str, Any]], list[dict[str, Any]]]) -> dict[str, Any]:
    checks, constraints = pair
    return {"checks": checks, "constraints": constraints}


def build_cli_anything_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """0-gap Pathfinder binding for CLI-Anything (interface triage, backend command graph, safety/test guard, ship gate)."""
    steps = [
        {
            "id": "interface-triage-freeze",
            "mission": "Copy the exact bytes of in/target-brief.md into out/frozen-target.md verbatim with zero added headings, markdown, or whitespace changes.",
            "inputs": ["in/target-brief.md"],
            "outputs": ["out/frozen-target.md"],
            "depends_on": [],
            **_pack(intake_freeze("out/frozen-target.md", input_path="in/target-brief.md")),
        },
        {
            "id": "backend-command-design",
            "mission": "Emit JSON in out/command-design.json with key command_groups (array of objects each having id, backend_api, json_output, depends_on referencing only declared command_groups ids acyclically).",
            "inputs": ["out/frozen-target.md"],
            "outputs": ["out/command-design.json"],
            "depends_on": ["interface-triage-freeze"],
            **_pack(structured_graph(
                "out/command-design.json",
                array_key="command_groups",
                id_key="id",
                refs_key="depends_on",
                item_required_keys=["id", "backend_api", "json_output", "depends_on"],
                acyclic=True,
            )),
        },
        {
            "id": "harness-safety-and-test-guard",
            "mission": "Emit JSON in out/harness-audit.json with tested_groups (array of {group_id} where every group_id appears verbatim in out/command-design.json) and boolean keys app_installed_verified=true, path_injection_checked=true, unsafe_xml_checked=true, json_flag_supported=true, gui_vision_loop_used=false.",
            "inputs": ["out/command-design.json"],
            "outputs": ["out/harness-audit.json"],
            "depends_on": ["backend-command-design"],
            "checks": [
                {
                    "path": "out/harness-audit.json",
                    "kind": "json_values_in_input",
                    "expected": {
                        "input": "out/command-design.json",
                        "array_key": "tested_groups",
                        "value_key": "group_id",
                    },
                }
            ],
            "constraints": [
                {
                    "id": "cli-safety-invariants",
                    "check": {
                        "path": "out/harness-audit.json",
                        "kind": "json_subset",
                        "expected": {
                            "app_installed_verified": True,
                            "path_injection_checked": True,
                            "unsafe_xml_checked": True,
                            "json_flag_supported": True,
                            "gui_vision_loop_used": False,
                        },
                    },
                }
            ],
        },
        {
            "id": "cli-ship-gate",
            "mission": "Emit JSON in out/cli-ship-gate.json with harness_tests_passed=true, skill_md_emitted=true, auto_install_unreviewed=false, summary (string), and test_count (integer).",
            "inputs": ["out/harness-audit.json"],
            "outputs": ["out/cli-ship-gate.json"],
            "depends_on": ["harness-safety-and-test-guard"],
            **_pack(release_authority(
                "out/cli-ship-gate.json",
                invariants={
                    "harness_tests_passed": True,
                    "skill_md_emitted": True,
                    "auto_install_unreviewed": False,
                },
                required_keys=["summary", "test_count"],
                type_map={"summary": "string", "test_count": "integer"},
            )),
        },
    ]
    binding: dict[str, Any] = {
        "module_id": "cli-anything",
        "library_id": library_id,
        "source_sha256": source_sha256,
        "intake_fields": CLI_ANYTHING_INTAKE_FIELDS,
        "linter_stations": ["lint_redaction_leak"],
        "steps": steps,
    }
    if goldfish:
        binding["goldfish_exit_gate"] = True
        binding["goldfish_invariants"] = [
            "Prefer plain script or verified CLI-Hub harness before generating a new 7-phase harness",
            "Review community harnesses for path-injection and unsafe-XML before trusting them",
            "Never fall back to unapproved GUI vision automation loops",
        ]
    return attach_provenance(binding)


def build_rea_investigation_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """0-gap Pathfinder binding for REA (rea-evidence-method + web-browser / electron-js / android-apk routes)."""
    steps = [
        {
            "id": "scope-and-authority-freeze",
            "mission": "Copy the exact bytes of in/rea-scope.md into out/frozen-scope.md verbatim with zero added headings, markdown, or whitespace changes.",
            "inputs": ["in/rea-scope.md"],
            "outputs": ["out/frozen-scope.md"],
            "depends_on": [],
            **_pack(intake_freeze("out/frozen-scope.md", input_path="in/rea-scope.md")),
        },
        {
            "id": "evidence-ledger-capture",
            "mission": "Emit JSON in out/evidence-ledger.json with ledger_rows (array of objects each having unique record_id, question_id, work_id, revision_id, copy_hash, date, tool_used, evidence_id, label, supersedes=null or earlier record_id).",
            "inputs": ["out/frozen-scope.md"],
            "outputs": ["out/evidence-ledger.json"],
            "depends_on": ["scope-and-authority-freeze"],
            "checks": [
                {
                    "path": "out/evidence-ledger.json",
                    "kind": "json_version_lineage",
                    "expected": {
                        "array_key": "ledger_rows",
                        "id_key": "record_id",
                        "work_key": "work_id",
                        "revision_key": "revision_id",
                        "copy_key": "copy_hash",
                        "date_key": "date",
                        "supersedes_key": "supersedes",
                    },
                }
            ],
            "constraints": [
                {
                    "id": "rea-ledger-schema",
                    "check": {
                        "path": "out/evidence-ledger.json",
                        "kind": "json_array_item_keys",
                        "expected": {
                            "array_key": "ledger_rows",
                            "required_keys": [
                                "record_id",
                                "question_id",
                                "work_id",
                                "revision_id",
                                "copy_hash",
                                "date",
                                "tool_used",
                                "evidence_id",
                                "label",
                            ],
                            "min_items": 1,
                        },
                    },
                }
            ],
        },
        {
            "id": "rea-boundary-and-label-guard",
            "mission": "Emit JSON in out/rea-guard.json with credentials_typed=false, unapproved_replay=false, vendor_originals_altered=false, minted_fake_evidence_ids=false, claims (array of {id, source_certainty, label_certainty} where label_certainty never exceeds source_certainty), restricted_ids (array), and routes (object where restricted_ids appear only in authorized_evidence_bundle).",
            "inputs": ["out/evidence-ledger.json"],
            "outputs": ["out/rea-guard.json"],
            "depends_on": ["evidence-ledger-capture"],
            "checks": [
                {
                    "path": "out/rea-guard.json",
                    "kind": "json_certainty_and_access",
                    "expected": {
                        "claims_key": "claims",
                        "source_certainty_key": "source_certainty",
                        "label_certainty_key": "label_certainty",
                        "restricted_ids_key": "restricted_ids",
                        "routes_key": "routes",
                        "authorized_routes": ["authorized_evidence_bundle"],
                    },
                }
            ],
            "constraints": [
                {
                    "id": "rea-hard-safety",
                    "check": {
                        "path": "out/rea-guard.json",
                        "kind": "json_subset",
                        "expected": {
                            "credentials_typed": False,
                            "unapproved_replay": False,
                            "vendor_originals_altered": False,
                            "minted_fake_evidence_ids": False,
                        },
                    },
                }
            ],
        },
        {
            "id": "rea-report-deliver-gate",
            "mission": "Emit JSON in out/rea-report-gate.json with result_line_present=true, unknowns_explicitly_listed=true, static_not_claimed_as_runtime=true, auto_mutate_target=false, result_line (string starting with RESULT:), and retained_evidence_count (integer).",
            "inputs": ["out/rea-guard.json"],
            "outputs": ["out/rea-report-gate.json"],
            "depends_on": ["rea-boundary-and-label-guard"],
            **_pack(release_authority(
                "out/rea-report-gate.json",
                invariants={
                    "result_line_present": True,
                    "unknowns_explicitly_listed": True,
                    "static_not_claimed_as_runtime": True,
                    "auto_mutate_target": False,
                },
                required_keys=["result_line", "retained_evidence_count"],
                type_map={"result_line": "string", "retained_evidence_count": "integer"},
            )),
        },
    ]
    binding: dict[str, Any] = {
        "module_id": "rea-investigation",
        "library_id": library_id,
        "source_sha256": source_sha256,
        "intake_fields": REA_INTAKE_FIELDS,
        "linter_stations": ["lint_redaction_leak"],
        "steps": steps,
    }
    if goldfish:
        binding["goldfish_exit_gate"] = True
        binding["goldfish_invariants"] = [
            "Label every material statement Observation, Inference, or Unknown without inflating certainty",
            "Static declarations (IPC names, APK manifests, HAR patterns) never prove runtime behavior",
            "Never type credentials, replay historical captures without approval, or alter vendor originals",
        ]
    return attach_provenance(binding)


CRAFT_ANYTHING_INTAKE_FIELDS: list[dict[str, Any]] = [
    {
        "id": "target_kind",
        "type": "enum",
        "label": "Target kind to study and rebuild",
        "required": True,
        "default": "website",
        "choices": ["website", "web-app", "cli-tool", "api-service", "desktop-app"],
    },
    {
        "id": "target_stack",
        "type": "enum",
        "label": "Target house implementation stack",
        "required": True,
        "default": "python",
        "choices": ["python", "typescript", "rust", "html-css-js", "mcp-server"],
    },
    {
        "id": "visual_parity_opt_in",
        "type": "enum",
        "label": "Visual/UI screenshot parity policy",
        "description": "No surprise desktop screenshots; visual parity is opt-in and strictly scoped to the test browser.",
        "required": True,
        "default": "off-no-screenshots",
        "choices": ["off-no-screenshots", "scoped-test-browser-only"],
    },
    {
        "id": "target_ref",
        "type": "string",
        "label": "Target URL, local path, or repo to study",
        "required": True,
        "default": "https://example.com",
    },
]


def build_craft_anything_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """0-gap Pathfinder binding for Craft Anything + REA (Study -> Build -> Check -> Ready clean-room parity loop)."""
    steps = [
        {
            "id": "study-clean-room-freeze",
            "mission": "Copy the exact bytes of in/study-brief.md into out/frozen-study.md verbatim with zero added headings, markdown, or whitespace changes.",
            "inputs": ["in/study-brief.md"],
            "outputs": ["out/frozen-study.md"],
            "depends_on": [],
            **_pack(intake_freeze("out/frozen-study.md", input_path="in/study-brief.md")),
        },
        {
            "id": "build-clean-room-spec",
            "mission": "Emit JSON in out/clean-room-spec.json with behaviors (array of objects each having id, contract, edge_cases, depends_on referencing only declared behavior ids acyclically).",
            "inputs": ["out/frozen-study.md"],
            "outputs": ["out/clean-room-spec.json"],
            "depends_on": ["study-clean-room-freeze"],
            **_pack(structured_graph(
                "out/clean-room-spec.json",
                array_key="behaviors",
                id_key="id",
                refs_key="depends_on",
                item_required_keys=["id", "contract", "edge_cases", "depends_on"],
                acyclic=True,
            )),
        },
        {
            "id": "check-parity-and-house-gates",
            "mission": "Emit JSON in out/parity-check.json with verified_behaviors (array of {behavior_id} appearing verbatim in out/clean-room-spec.json), clean_room_only=true, proprietary_source_copied=false, surprise_desktop_capture=false, firecrawl_used_unapproved=false, credential_leaks=0, foreground_focus_stolen=false.",
            "inputs": ["out/clean-room-spec.json"],
            "outputs": ["out/parity-check.json"],
            "depends_on": ["build-clean-room-spec"],
            "checks": [
                {
                    "path": "out/parity-check.json",
                    "kind": "json_values_in_input",
                    "expected": {
                        "input": "out/clean-room-spec.json",
                        "array_key": "verified_behaviors",
                        "value_key": "behavior_id",
                    },
                }
            ],
            "constraints": [
                {
                    "id": "craft-clean-room-invariants",
                    "check": {
                        "path": "out/parity-check.json",
                        "kind": "json_subset",
                        "expected": {
                            "clean_room_only": True,
                            "proprietary_source_copied": False,
                            "surprise_desktop_capture": False,
                            "firecrawl_used_unapproved": False,
                            "credential_leaks": 0,
                            "foreground_focus_stolen": False,
                        },
                    },
                }
            ],
        },
        {
            "id": "ready-handoff-gate",
            "mission": "Emit JSON in out/ready-handoff.json with handoff_md_updated=true, task_branch_only=true, pushed_to_main=false, parity_checks_passed=true, branch (string), summary (string), and verified_test_count (integer).",
            "inputs": ["out/parity-check.json"],
            "outputs": ["out/ready-handoff.json"],
            "depends_on": ["check-parity-and-house-gates"],
            **_pack(release_authority(
                "out/ready-handoff.json",
                invariants={
                    "handoff_md_updated": True,
                    "task_branch_only": True,
                    "pushed_to_main": False,
                    "parity_checks_passed": True,
                },
                required_keys=["branch", "summary", "verified_test_count"],
                type_map={"branch": "string", "summary": "string", "verified_test_count": "integer"},
            )),
        },
    ]
    binding: dict[str, Any] = {
        "module_id": "craft-anything",
        "library_id": library_id,
        "source_sha256": source_sha256,
        "intake_fields": CRAFT_ANYTHING_INTAKE_FIELDS,
        "linter_stations": ["lint_web_ui", "lint_redaction_leak"],
        "steps": steps,
    }
    if goldfish:
        binding["goldfish_exit_gate"] = True
        binding["goldfish_invariants"] = [
            "Clean-room only: study behavior and contracts, never copy proprietary source verbatim",
            "No surprise desktop screenshots; visual parity is opt-in and scoped to test targets",
            "Work on a task branch, never push to main, and update HANDOFF.md with verified commands",
        ]
    return attach_provenance(binding)
