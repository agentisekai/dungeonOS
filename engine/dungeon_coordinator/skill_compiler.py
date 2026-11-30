"""Compile static SKILL.md workflows into source-anchored step rooms.

Compiled outputs remain DRAFTs with checks: [] requiring explicit operator review,
never auto-installed, and grant zero tools or plugins.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
from typing import Any

from .skill_steps import extract_workflow_steps
from .source_fidelity import CREDENTIAL_PATTERN, frontmatter, pinned_source, read_owned_file, source_fidelity

_MAX_SKILL_BYTES = 32 * 1024
_READING_LINES = (
    ('rules', 'RULE', r'\b(must|never|always|do not|should|ensure|require[ds]?|avoid)\b', 48),
    ('decisions', 'DECISION', r'\b(ask (the )?(user|owner|human)|confirm with|check (with|whether)|clarif|if unclear|choose (a|one|between)|let the user)\w*', 32),
    ('loops', 'LOOP', r'\b(for each|for every|repeat|iterate|until|loop)\b', 16),
    ('tools', 'TOOL', r'\b(bash|shell|terminal|python|node|npm|pip|git|curl|browser|playwright|mcp|api)\b', 24),
)
_SECTION_ROLES = (
    ('inputs', r'input|provided|before you (start|begin)|what you (need|get)'),
    ('deliverable', r'output|deliverable|result|format|template'),
    ('method', r'workflow|process|procedure|steps|how to|instructions|method'),
    ('criteria', r'rule|guideline|requirement|constraint|must|style|principle|checklist|criteria|quality'),
    ('pitfalls', r'edge case|troubleshoot|common mistake|pitfall|anti-pattern'),
    ('examples', r'example|sample|demo'),
    ('reference', r'reference|resource|appendix|background|glossary|knowledge|further reading'),
    ('purpose', r'when to use|use when|purpose|overview|about'),
)


def read_skill(markdown):
    """A line-anchored first cut at what a skill contains: evidence to read, never an interpretation.

    Section roles, steps and keyword lines are heuristics. Every row keeps its source line so a person or
    an agent can check it against the skill. Nothing here decides what a room is for.
    """
    lines = markdown.splitlines()
    front = []
    if lines and lines[0].lstrip('\ufeff').strip() == '---':
        front = lines[1:next((i for i in range(1, len(lines)) if lines[i].strip() == '---'), 0)]
    found = {name: [] for name, _, _, _ in _READING_LINES}
    sections, fence = [], None
    for number, line in enumerate(lines[len(front) + 2:] if front else lines, len(front) + 3 if front else 1):
        marker = re.match(r'^\s*(`{3,}|~{3,})', line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence:
            continue
        heading = re.match(r'^#{1,6}\s+(.+?)\s*#*$', line)
        if heading:
            role = next((name for name, pattern in _SECTION_ROLES if re.search(pattern, heading.group(1), re.IGNORECASE)), None)
            if role and len(sections) < 64:
                sections.append({'role': role, 'heading': _clip_utf8(heading.group(1), 360), 'line': number})
            continue
        if line.strip():
            for name, _prefix, pattern, limit in _READING_LINES:
                if len(found[name]) < limit and re.search(pattern, line.strip(), re.IGNORECASE):
                    found[name].append({'line': number, 'text': _clip_utf8(line.strip(), 320)})
    try:
        steps = [{'label': step['label'], 'start_line': step['source_line_start'], 'end_line': step['source_line_end']}
                 for step in extract_workflow_steps(markdown)['steps'][:32]]
    except ValueError:
        steps = []
    description = str(frontmatter(markdown)[0].get('description') or '')
    return {'schema': 'skill-reading-v1', 'derivation': 'LINE_KEYWORD_FIRST_CUT_UNVERIFIED',
            'description': _clip_utf8(description, 600), 'sections': sections, 'steps': steps, **found}


def _clip_utf8(text: str, max_bytes: int) -> str:
    raw = text.encode('utf-8')
    if len(raw) <= max_bytes:
        return text
    return raw[: max(1, max_bytes - 3)].decode('utf-8', errors='ignore').rstrip() + '...'


def _split_frontmatter(raw_text: str) -> tuple[dict[str, str], str]:
    meta: dict[str, str] = {}
    body = raw_text
    if raw_text.startswith("---\n") and "\n---" in raw_text[4:]:
        fm_raw, _, rest = raw_text[4:].partition("\n---")
        body = rest.lstrip("\r\n")
        for line in fm_raw.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.strip().strip("\"'")
    return meta, body


def _designer_inputs(rooms: list[dict[str, Any]], starter_task: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Attach complete step text before Designer normalizes away compiler metadata."""
    attached = []
    starter_files = {'in/task.txt': starter_task}
    for index, room in enumerate(rooms, 1):
        path = f'in/source_step_{index:02d}.md'
        starter_files[path] = room['instructions']
        attached.append({**room, 'inputs': [*room['inputs'], path],
                         'mission': f'Read and follow the complete procedure in {path}. '
                                    f'Use the supplied task and upstream inputs. '
                                    f'Write evidence and handoff to {room["outputs"][0]}.'})
    return attached, starter_files


def decompose_skill_markdown(
    markdown_text: str,
    *,
    skill_name: str = "custom-skill",
    source_ref: str = "inline",
    source_sha256: str | None = None,
    library_ids: list[str] | None = None,
    designer: Any | None = None,
    max_skill_bytes: int = _MAX_SKILL_BYTES,
) -> dict[str, Any]:
    """Decompose each declared workflow step into its own unapproved room."""
    if not isinstance(markdown_text, str) or not markdown_text.strip():
        raise ValueError("Skill markdown text must be non-empty.")
    raw_bytes = markdown_text.encode("utf-8")
    if not _MAX_SKILL_BYTES <= max_skill_bytes <= 1024 * 1024:
        raise ValueError("Invalid source byte budget")
    if len(raw_bytes) > max_skill_bytes:
        raise ValueError(f"Skill markdown exceeds {max_skill_bytes} byte limit.")
    if CREDENTIAL_PATTERN.search(markdown_text):
        raise ValueError("Credential-like material detected in skill text; quarantine before compilation.")

    identity = pinned_source(markdown_text, source_ref=source_ref, expected_sha256=source_sha256)
    digest = identity["sha256"]
    meta, _body = _split_frontmatter(markdown_text)
    resolved_name = meta.get("name") or skill_name or "custom-skill"
    description = meta.get("description") or ""

    extraction = extract_workflow_steps(markdown_text)
    rooms_spec = []
    for i, step in enumerate(extraction['steps'], 1):
        output = f"out/step_{i:02d}.md"
        upstream = [f"out/step_{i - 1:02d}.md"] if i > 1 else []
        rooms_spec.append({
            **step,
            'checkpoint': step['label'],
            'room_id': f"room_{i:02d}",
            'mode': 'model',
            'mission': _clip_utf8(
                f"[{resolved_name} :: {step['label']}] {step['instructions']} "
                f"Write evidence and handoff to {output}.", 1350),
            'inputs': ['in/task.txt', *upstream],
            'outputs': [output],
            'depends_on': [i - 1] if i > 1 else [],
            'library_ids': list(library_ids or []),
            'phase_refs': [],
            'checks': [],
            'source_lineage': {'source_sha256': digest, 'source_ref': source_ref,
                               'start_line': step['source_line_start'], 'end_line': step['source_line_end'],
                               'derivation': 'EXTRACTED_WORKFLOW_SECTION', 'semantic_equivalence': 'UNVERIFIED'},
        })

    compiled = {
        "compiler_version": "workflow-steps-v4",
        "compilation_target": "derived_workflow_rooms",
        "source_identity": identity,
        "generated_handoff_notes": [{"room_id": room["room_id"], "path": room["outputs"][0],
                                      "origin": "COMPILER_GENERATED_HANDOFF", "original_deliverable": False}
                                     for room in rooms_spec],
        "skill_name": resolved_name,
        "description": description[:300],
        "source": source_ref,
        "source_sha256": digest,
        "source_author": meta.get("author") or meta.get("authors") or "Unspecified (source retained)",
        "source_version": meta.get("version") or digest,
        **extraction,
        "rooms": rooms_spec,
        "installed": False,
        "tools_granted": [],
        "semantic_qualification": False,
        "requires_operator_checks": True,
    }

    draft = None
    if designer is not None:
        starter_task = (
            f"Target task for compiled skill `{resolved_name}`.\n"
            f"Source SHA-256: {digest[:16]}\n"
            "Supply concrete task input and add independent Exit Gate checks before admission.\n"
        )
        draft_rooms, starter_files = _designer_inputs(rooms_spec, starter_task)
        draft = designer.compose_from_phases(
            f"Compiled Skill ({resolved_name}): {len(rooms_spec)} workflow steps",
            rooms=draft_rooms,
            starter_files=starter_files,
        )
    return {"compiled": compiled, "draft": draft}


def decompose_library_skill(
    library: Any,
    item_id: str,
    *,
    designer: Any | None = None,
    max_skill_bytes: int = _MAX_SKILL_BYTES,
) -> dict[str, Any]:
    """Validate a catalog skill via CapabilityLibrary.snapshot() and compile its full SKILL.md."""
    snap = library.snapshot(item_id, budget=512)
    source_path = Path(snap["source"])
    raw = source_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != snap["sha256"]:
        raise ValueError("Library source changed between snapshot and compile; refresh catalog.")
    if len(raw) > max_skill_bytes:
        raise ValueError(f"Skill file exceeds {max_skill_bytes} byte compiler limit.")
    markdown_text = raw.decode("utf-8")
    return decompose_skill_markdown(
        markdown_text,
        skill_name=snap["name"],
        source_ref=snap["source"],
        source_sha256=digest,
        library_ids=[item_id],
        designer=designer,
        max_skill_bytes=max_skill_bytes,
    )


def baseline_skill_markdown(
    markdown_text: str, *, skill_name: str = 'custom-skill', source_ref: str = 'inline',
    source_sha256: str | None = None, source_root: str | Path | None = None,
    library_ids: list[str] | None = None, max_skill_bytes: int = _MAX_SKILL_BYTES,
) -> dict[str, Any]:
    """Retain one whole original skill, explicitly unbound to any execution adapter.

    This is a source-custody primitive, not a claim of usability or behavior. It
    never calls Designer, invents artifact paths, installs dependencies or grants tools.
    """
    if not isinstance(markdown_text, str) or not markdown_text.strip():
        raise ValueError('Skill markdown text must be non-empty.')
    if type(max_skill_bytes) is not int or not _MAX_SKILL_BYTES <= max_skill_bytes <= 1024 * 1024:
        raise ValueError('Invalid source byte budget')
    if len(markdown_text.encode('utf-8')) > max_skill_bytes:
        raise ValueError('Skill markdown exceeds its source byte budget')
    if CREDENTIAL_PATTERN.search(markdown_text):
        raise ValueError('Credential-like material detected in skill text; quarantine before compilation.')
    fidelity = source_fidelity(markdown_text, source_ref=source_ref,
        expected_sha256=source_sha256, source_root=source_root)
    identity = fidelity['source_identity']
    unit = {'room_id': 'original_skill', 'mode': 'unbound', 'instructions': markdown_text,
            'inputs': [], 'outputs': [], 'checks': [], 'depends_on': [],
            'library_ids': list(library_ids or []), 'implementation_state': 'UNBOUND',
            'source_lineage': {'source_ref': source_ref, 'source_sha256': identity['sha256'],
                'start_line': 1, 'end_line': identity['line_count'], 'derivation': 'WHOLE_ORIGINAL_SKILL',
                'semantic_equivalence': 'NOT_TESTED'}}
    compiled = {'compiler_version': 'original-skill-baseline-v1', 'compilation_target': 'original_skill_baseline',
                'skill_name': identity['declared_name'] or skill_name, 'source': source_ref,
                'source_sha256': identity['sha256'], 'source_markdown': markdown_text,
                'source_author': identity['declared_author'], 'source_version': identity['declared_version'],
                **fidelity, 'rooms': [unit], 'generated_handoff_notes': [],
                'qualification': 'SOURCE_BASELINE_UNBOUND', 'workflow_eligible': False,
                'installed': False, 'tools_granted': [], 'semantic_qualification': False,
                'requires_operator_checks': True}
    return {'compiled': compiled, 'draft': None}


def baseline_library_skill(library: Any, item_id: str, *, max_skill_bytes: int = _MAX_SKILL_BYTES) -> dict[str, Any]:
    """Capture only the exact catalog skill and explicitly referenced local resources."""
    item = library.get(item_id)
    path = Path(item['source'])
    if path.name.casefold() != 'skill.md':
        raise ValueError('Original-skill baseline requires a catalog SKILL.md source')
    # Validate the source itself before the existing library snapshot opens it.
    raw = read_owned_file(path.parent, path.name, maximum=max_skill_bytes)
    snap = library.snapshot(item_id, budget=512)
    if snap['source'] != str(path) or hashlib.sha256(raw).hexdigest() != snap['sha256']:
        raise ValueError('Library source changed between capture and baseline; refresh catalog.')
    return baseline_skill_markdown(raw.decode('utf-8'), skill_name=snap['name'],
        source_ref=snap['source'], source_sha256=snap['sha256'], source_root=path.parent,
        library_ids=[item_id], max_skill_bytes=max_skill_bytes)
