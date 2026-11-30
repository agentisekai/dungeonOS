"""Converted DungeonOS modules for Archify (interactive HTML diagrams) and Understand-Anything (codebase knowledge graph)."""
from __future__ import annotations

from typing import Any

from .module_provenance import attach_provenance
from .gate_packs import intake_freeze, release_authority, structured_graph

ARCHIFY_INTAKE_FIELDS: list[dict[str, Any]] = [
    {
        "id": "diagram_type",
        "type": "enum",
        "label": "Archify diagram type",
        "required": True,
        "default": "architecture",
        "choices": ["architecture", "workflow", "sequence", "dataflow", "lifecycle"],
    },
    {
        "id": "theme",
        "type": "enum",
        "label": "Visual theme",
        "required": True,
        "default": "dark",
        "choices": ["dark", "light", "auto"],
    },
    {
        "id": "focus_scope",
        "type": "string",
        "label": "Optional subsystem or workflow focus",
        "required": False,
    },
]

UNDERSTAND_INTAKE_FIELDS: list[dict[str, Any]] = [
    {
        "id": "audience_level",
        "type": "enum",
        "label": "Target explanation audience",
        "required": True,
        "default": "staff-architect",
        "choices": ["new-contributor", "staff-architect", "executive-overview"],
    },
    {
        "id": "max_depth",
        "type": "enum",
        "label": "Knowledge graph depth",
        "required": True,
        "default": "file-and-symbol-graph",
        "choices": ["top-level-modules", "file-and-symbol-graph"],
    },
    {
        "id": "focus_subsystem",
        "type": "string",
        "label": "Optional focus subsystem",
        "required": False,
    },
]


def _pack(pair: tuple[list[dict[str, Any]], list[dict[str, Any]]]) -> dict[str, Any]:
    checks, constraints = pair
    return {"checks": checks, "constraints": constraints}


def build_archify_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """0-gap Pathfinder binding for Archify (typed JSON diagram spec -> validated interactive HTML diagram)."""
    steps = [
        {
            "id": "diagram-brief-freeze",
            "mission": "Copy the exact bytes of in/diagram-brief.md into out/frozen-brief.md verbatim with zero added headings or commentary.",
            "inputs": ["in/diagram-brief.md"],
            "outputs": ["out/frozen-brief.md"],
            "depends_on": [],
            **_pack(intake_freeze("out/frozen-brief.md", input_path="in/diagram-brief.md")),
        },
        {
            "id": "diagram-json-spec",
            "mission": "Emit typed Archify JSON spec in out/diagram-spec.json with nodes (array of {id, label, group, edges}) where every edge references a declared node id. Include the requested diagram_type and theme if specified.",
            "inputs": ["out/frozen-brief.md"],
            "outputs": ["out/diagram-spec.json"],
            "depends_on": ["diagram-brief-freeze"],
            **_pack(structured_graph(
                "out/diagram-spec.json",
                array_key="nodes",
                id_key="id",
                refs_key="edges",
                item_required_keys=["id", "label", "group", "edges"],
                acyclic=False,
            )),
        },
        {
            "id": "html-render-and-lint",
            "mission": "Render and verify the accepted JSON graph as a standalone HTML diagram.",
            "station_id": "archify-render",
            "inputs": ["out/diagram-spec.json"],
            "outputs": ["out/diagram.html"],
            "depends_on": ["diagram-json-spec"],
            "checks": [{"path": "out/diagram.html", "kind": "archify_html_matches_spec",
                        "expected": {"input": "out/diagram-spec.json"}}],
            "constraints": [],
        },
    ]
    binding: dict[str, Any] = {
        "module_id": "archify",
        "library_id": library_id,
        "source_sha256": source_sha256,
        "intake_fields": ARCHIFY_INTAKE_FIELDS,
        "linter_stations": ["lint_web_ui"],
        "steps": steps,
    }
    if goldfish:
        binding["goldfish_exit_gate"] = True
        binding["goldfish_invariants"] = [
            "Every diagram edge target exists in the declared nodes list",
            "Rendered HTML passes 0-token lint_web_ui with Front-End Checklist enabled",
            "No automatic external publishing without owner approval",
        ]
    return attach_provenance(binding)


def build_understand_anything_binding(library_id: str, source_sha256: str, *, goldfish: bool = True) -> dict[str, Any]:
    """0-gap Pathfinder binding for Understand-Anything (codebase knowledge graph & grounded explainer)."""
    steps = [
        {
            "id": "repo-inventory-freeze",
            "mission": "Copy the exact bytes of in/repo-inventory.md into out/frozen-inventory.md verbatim with zero added headings or commentary.",
            "inputs": ["in/repo-inventory.md"],
            "outputs": ["out/frozen-inventory.md"],
            "depends_on": [],
            **_pack(intake_freeze("out/frozen-inventory.md", input_path="in/repo-inventory.md")),
        },
        {
            "id": "knowledge-graph-build",
            "mission": "Emit codebase knowledge graph in out/knowledge-graph.json with modules (array of {id, path, role, depends_on}) where every depends_on targets a declared module id.",
            "inputs": ["out/frozen-inventory.md"],
            "outputs": ["out/knowledge-graph.json"],
            "depends_on": ["repo-inventory-freeze"],
            **_pack(structured_graph(
                "out/knowledge-graph.json",
                array_key="modules",
                id_key="id",
                refs_key="depends_on",
                item_required_keys=["id", "path", "role", "depends_on"],
                acyclic=False,
            )),
        },
        {
            "id": "claim-grounding-guard",
            "mission": "Emit JSON in out/grounded-claims.json with cited_files (array of {path} appearing verbatim in out/frozen-inventory.md), claims (array of {id, source_certainty, label_certainty}), restricted_ids (array), and routes (object where restricted_ids appear only in owner_internal).",
            "inputs": ["out/frozen-inventory.md", "out/knowledge-graph.json"],
            "outputs": ["out/grounded-claims.json"],
            "depends_on": ["knowledge-graph-build"],
            "checks": [
                {
                    "path": "out/grounded-claims.json",
                    "kind": "json_values_in_input",
                    "expected": {
                        "input": "out/frozen-inventory.md",
                        "array_key": "cited_files",
                        "value_key": "path",
                    },
                }
            ],
            "constraints": [
                {
                    "id": "understand-certainty-and-nda",
                    "check": {
                        "path": "out/grounded-claims.json",
                        "kind": "json_certainty_and_access",
                        "expected": {
                            "claims_key": "claims",
                            "source_certainty_key": "source_certainty",
                            "label_certainty_key": "label_certainty",
                            "restricted_ids_key": "restricted_ids",
                            "routes_key": "routes",
                            "authorized_routes": ["owner_internal"],
                        },
                    },
                }
            ],
        },
        {
            "id": "explainer-deliver-gate",
            "mission": "Emit JSON in out/explainer-gate.json with all_claims_grounded=true, unknowns_disclosed=true, auto_modify_repo=false, summary (string), and module_count (integer).",
            "inputs": ["out/grounded-claims.json"],
            "outputs": ["out/explainer-gate.json"],
            "depends_on": ["claim-grounding-guard"],
            **_pack(release_authority(
                "out/explainer-gate.json",
                invariants={"all_claims_grounded": True, "unknowns_disclosed": True, "auto_modify_repo": False},
                required_keys=["summary", "module_count"],
                type_map={"summary": "string", "module_count": "integer"},
            )),
        },
    ]
    binding: dict[str, Any] = {
        "module_id": "understand-anything",
        "library_id": library_id,
        "source_sha256": source_sha256,
        "intake_fields": UNDERSTAND_INTAKE_FIELDS,
        "linter_stations": ["lint_redaction_leak"],
        "steps": steps,
    }
    if goldfish:
        binding["goldfish_exit_gate"] = True
        binding["goldfish_invariants"] = [
            "Every cited file path must appear verbatim in the frozen repository inventory",
            "Never inflate inferred behavior to observed/confirmed fact",
            "Read-only codebase exploration: never modify repository files",
        ]
    return attach_provenance(binding)
