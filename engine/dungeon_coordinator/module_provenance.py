"""Canonical provenance, ownership, and modification registry for DungeonOS modules and core concepts."""
from __future__ import annotations

from typing import Any

CONCEPT_PROVENANCE: dict[str, dict[str, Any]] = {
    "dr-zero": {
        "display_credit": "Dr. Zero by Meta Superintelligence Labs & UIUC (arXiv:2601.07055) — adapted & versioned by agentIsekai",
        "origin_name": "Dr. Zero: Self-Evolving Search Agents without Training Data",
        "origin_author": "Meta Superintelligence Labs & University of Illinois Urbana-Champaign (Zhenrui Yue et al.)",
        "origin_url": "https://arxiv.org/abs/2601.07055",
        "license": "Research Paper (clean-room architectural adaptation)",
        "modified_by_agentisekai": True,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Adapted proposer-solver-verifier co-evolution pattern into DungeonOS room gating, Nemesis/Goldfish review, and module_distill.",
    },
    "grill-me": {
        "display_credit": "Grill Me & To-Tickets by Matt Pocock — adapted & versioned by agentIsekai",
        "origin_name": "grill-me / to-tickets",
        "origin_author": "Matt Pocock (mattpocock/skills)",
        "origin_url": "https://github.com/mattpocock/skills",
        "license": "Upstream skill (see pinned source snapshot)",
        "modified_by_agentisekai": True,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Extended with restart-safe GrillSessions, owner/delegated/evidence authority gating, and Pathfinder frontier integration.",
    },
    "elephant-goldfish": {
        "display_credit": "Elephant-Goldfish Model (EGM) by Google (google/elephant-goldfish-model, Apache-2.0) — adapted as Pathfinder pathfinding & testing mode by agentIsekai (v1.0-agentIsekai)",
        "origin_name": "Elephant-Goldfish Model (EGM) — Elephants, Goldfish and the New Golden Age of Software Engineering (April 2026)",
        "origin_author": "Google",
        "origin_url": "https://github.com/google/elephant-goldfish-model",
        "license": "Open-source (Google / elephant-goldfish-model)",
        "modified_by_agentisekai": True,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Used as a Pathfinder pathfinding mode and stateless testing/review mode; discovered during parallel research and integrated into DungeonOS Pathfinder.",
    },
    "bounded-mind": {
        "display_credit": "Bounded Mind (Sandboxed Single-Instance States), Front Desk Owl & Dungeon Crawlers by agentIsekai (Original, v1.0-agentIsekai)",
        "origin_name": "Bounded Mind / Front Desk Owl / Dungeon Crawlers",
        "origin_author": "agentIsekai",
        "origin_url": "internal:dungeon-os",
        "license": "agentIsekai / Repository License",
        "modified_by_agentisekai": False,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Original agentIsekai architecture for sandboxed single-instance room states (Bounded Mind) and Front Desk Owl + Dungeon Crawlers coordination.",
    },
    "pull-only-ui": {
        "display_credit": "Pull-Only / Bounded-Attention UI by agentIsekai (Original)",
        "origin_name": "Pull-Only Workspace (/pull)",
        "origin_author": "agentIsekai",
        "origin_url": "internal:dungeon-os",
        "license": "agentIsekai / Repository License",
        "modified_by_agentisekai": False,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Original agentIsekai chat-first interface with progressive disclosure Process Drawer and on-demand room Visual Editors.",
    },
}

MODULE_PROVENANCE: dict[str, dict[str, Any]] = {
    "cli-anything": {
        "display_credit": "CLI-Anything by HKUDS — adapted & versioned by agentIsekai (v1.0-agentIsekai)",
        "origin_name": "CLI-Anything",
        "origin_author": "HKUDS",
        "origin_url": "https://github.com/HKUDS/CLI-Anything",
        "license": "Upstream open-source (HKUDS/CLI-Anything)",
        "modified_by_agentisekai": True,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Converted into a 4-room 0-gap DungeonOS module with interface-tier triage, acyclic command graph, path-injection/XML safety gates, and Goldfish review.",
    },
    "rea-investigation": {
        "display_credit": "REA (rea-agents@6.7.0) + agentIsekai — adapted & versioned by agentIsekai (v1.0-agentIsekai)",
        "origin_name": "REA (Reverse Engineering Assistant)",
        "origin_author": "REA upstream (rea-agents@6.7.0) & agentIsekai",
        "origin_url": "internal:agent-isekai-skills/rea-evidence-method",
        "license": "Upstream rea-agents + agentIsekai skill methodology",
        "modified_by_agentisekai": True,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Unified rea-evidence-method, rea-web-browser, rea-electron-javascript, and rea-android-apk into a 4-room gated DungeonOS module with certainty preservation.",
    },
    "craft-anything": {
        "display_credit": "Craft Anything by ArtCraft / Storyteller — fused with REA & versioned by agentIsekai (v1.0-agentIsekai)",
        "origin_name": "Craft Anything",
        "origin_author": "ArtCraft / Storyteller (getartcraft.com)",
        "origin_url": "https://getartcraft.com/",
        "license": "Open-source (Craft Anything)",
        "modified_by_agentisekai": True,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Fused 4-stage Study->Build->Check->Ready parity loop with agentIsekai clean-room, no-surprise-capture, and task-branch gates.",
    },
    "archify": {
        "display_credit": "Archify by tt-a1i (MIT, v2.17.0) — adapted & versioned by agentIsekai (v1.0-agentIsekai)",
        "origin_name": "Archify",
        "origin_author": "tt-a1i",
        "origin_url": "https://github.com/tt-a1i/archify",
        "license": "MIT",
        "modified_by_agentisekai": True,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Wrapped typed JSON diagram workflow with json_ref_integrity node/edge validation and 0-token lint_web_ui + Front-End Checklist verification.",
    },
    "understand-anything": {
        "display_credit": "Understand-Anything by Egonex-AI / Lum1104 (MIT) — adapted & versioned by agentIsekai (v1.0-agentIsekai)",
        "origin_name": "Understand-Anything",
        "origin_author": "Egonex-AI / Lum1104",
        "origin_url": "https://github.com/Egonex-AI/Understand-Anything",
        "license": "MIT",
        "modified_by_agentisekai": True,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Adapted codebase knowledge-graph workflow into a read-only 4-room DungeonOS module with verbatim inventory grounding and NDA/certainty guards.",
    },
    "web-site-builder": {
        "display_credit": "Web Site Builder (incorporating Impeccable by Paul Bakaus, Apache-2.0) — versioned by agentIsekai (v1.0-agentIsekai)",
        "origin_name": "web-site-builder (with Impeccable v4.1.2 & Slop Detector)",
        "origin_author": "agentIsekai; upstream Impeccable by Paul Bakaus (pbakaus)",
        "origin_url": "https://github.com/pbakaus/impeccable",
        "license": "agentIsekai + Apache-2.0 (Impeccable)",
        "modified_by_agentisekai": True,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Built 4-room website module with 0-token lint_web_ui anti-slop + Front-End Checklist station and auto_deploy=false release gate.",
    },
    "videogame-builder": {
        "display_credit": "Videogame Builder by agentIsekai (Original, v1.0-agentIsekai)",
        "origin_name": "videogame-builder",
        "origin_author": "agentIsekai",
        "origin_url": "internal:dungeon-os",
        "license": "agentIsekai / Repository License",
        "modified_by_agentisekai": False,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Original agentIsekai 4-room game design module with state-machine reference integrity and deterministic balance recomputation.",
    },
    "writing-and-editing": {
        "display_credit": "Writing & Editing by agentIsekai (informed by ProPublica, Reuters & AAM standards, v1.0-agentIsekai)",
        "origin_name": "writing-and-editing",
        "origin_author": "agentIsekai",
        "origin_url": "internal:dungeon-os",
        "license": "agentIsekai / Repository License",
        "modified_by_agentisekai": False,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Original agentIsekai 4-room editorial module enforcing multi-origin sourcing, scope parity, and certainty preservation.",
    },
    "accounting-and-finance": {
        "display_credit": "Accounting & Finance by agentIsekai (informed by PCAOB AS 2201, OCC & Basel controls, v1.0-agentIsekai)",
        "origin_name": "accounting-and-finance",
        "origin_author": "agentIsekai",
        "origin_url": "internal:dungeon-os",
        "license": "agentIsekai / Repository License",
        "modified_by_agentisekai": False,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Original agentIsekai 4-room finance module with exact Decimal per-ID reconciliation and cryptographic dual-control approval binding.",
    },
    "executive-assistant": {
        "display_credit": "Executive Assistant by agentIsekai (informed by SAA DACS & NARA custody controls, v1.0-agentIsekai)",
        "origin_name": "executive-assistant",
        "origin_author": "agentIsekai",
        "origin_url": "internal:dungeon-os",
        "license": "agentIsekai / Repository License",
        "modified_by_agentisekai": False,
        "agentisekai_version": "v1.0-agentIsekai",
        "modification_summary": "Original agentIsekai 4-room assistant module enforcing bidirectional item custody and strict read-only personal messaging.",
    },
}


def get_module_provenance(module_id: str) -> dict[str, Any]:
    if module_id not in MODULE_PROVENANCE:
        raise KeyError(f"Missing provenance entry for module: {module_id}")
    return dict(MODULE_PROVENANCE[module_id])


def attach_provenance(binding: dict[str, Any]) -> dict[str, Any]:
    mid = binding.get("module_id")
    if isinstance(mid, str) and mid in MODULE_PROVENANCE:
        binding["provenance"] = get_module_provenance(mid)
    return binding
