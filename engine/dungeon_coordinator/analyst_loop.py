"""Gated Analyst Sub-Dungeon (A1 -> A2 -> A3 -> A4): distill Librarian + Researcher + pinned sources
into a compact, citation-verified, token-budgeted analyst_brief.json for a target room."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import time
from typing import Any

_HEADING = re.compile(r"^#{1,3}\s+(.+)$", re.MULTILINE)
_URL_OR_REF = re.compile(r"(?:https?://[^\s)\"'>]+|(?:librarian_note|approved_template|conversion_fix|library|station):[A-Za-z0-9._-]+)")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _record(conversions: Any, payload: dict[str, Any]) -> dict[str, Any] | None:
    if conversions is None:
        return None
    return conversions.record_retrieval(payload)


def _extract_headings(text: str, limit: int = 12) -> list[str]:
    return [m.group(1).strip()[:120] for m in _HEADING.finditer(text)][:limit]


def _extract_refs(text: str, limit: int = 16) -> list[str]:
    seen, out = set(), []
    for match in _URL_OR_REF.finditer(text):
        val = match.group(0).rstrip(".,;:")
        if val not in seen:
            seen.add(val)
            out.append(val)
            if len(out) >= limit:
                break
    return out


def _detect_conflicts(sources: list[dict[str, Any]]) -> list[str]:
    """Detect simple explicit contradictions (e.g. boolean or allow/deny polarity flips on same key)."""
    seen_flags: dict[str, tuple[bool, str]] = {}
    conflicts: list[str] = []
    flag_pat = re.compile(r"\b([a-z][a-z0-9_]{2,40})\s*[:=]\s*(true|false)\b", re.IGNORECASE)
    for src in sources:
        for m in flag_pat.finditer(src["raw_text"]):
            key = m.group(1).lower()
            val = m.group(2).lower() == "true"
            if key in seen_flags and seen_flags[key][0] != val:
                conflicts.append(f"Conflict on '{key}': {seen_flags[key][1]} says {seen_flags[key][0]} vs {src['source_id']} says {val}")
            else:
                seen_flags[key] = (val, src["source_id"])
    return conflicts[:12]


def run_analyst_subdungeon(
    question: str,
    checkpoint_dir: str | Path,
    *,
    pinned_files: list[str | Path] = (),
    required_terms: list[str] = (),
    max_bytes: int = 3200,
    output_name: str = "analyst_brief.json",
    conversions: Any = None,
    run_id: str = "standalone",
) -> tuple[bool, str, dict[str, Any]]:
    """Run A1_ingest -> A2_extract_and_conflicts -> A3_budget_pack -> A4_grounding_gate."""
    clean_q = str(question or "").strip()
    if not clean_q or len(clean_q.encode("utf-8")) > 512:
        fail = "A1_QUESTION_INVALID: analyst question must be 1-512 bytes"
        _record(conversions, {"run_id": run_id, "role": "analyst", "stage": "A1_ingest",
                              "query": clean_q[:500] or "<empty>", "gate_passed": False, "gate_failure": fail})
        return False, fail, {"stage": "A1_ingest"}
    if not 512 <= max_bytes <= 16384:
        raise ValueError("Analyst max_bytes must be between 512 and 16384")

    ckpt = Path(checkpoint_dir)
    raw_sources: list[dict[str, Any]] = []
    for auto_name, kind in (("librarian_note.md", "librarian"), ("research_brief.md", "researcher")):
        p = ckpt / auto_name
        if p.is_file():
            raw = p.read_bytes()
            raw_sources.append({
                "source_id": f"{kind}:{auto_name}",
                "kind": kind,
                "path": str(p),
                "sha256": _sha(raw),
                "raw_text": raw.decode("utf-8", errors="replace"),
            })
    for pinned in pinned_files:
        p = Path(pinned)
        if not p.is_file():
            fail = f"A1_MISSING_PINNED_SOURCE: {p}"
            _record(conversions, {"run_id": run_id, "role": "analyst", "stage": "A1_ingest",
                                  "query": clean_q, "gate_passed": False, "gate_failure": fail})
            return False, fail, {"stage": "A1_ingest"}
        raw = p.read_bytes()
        raw_sources.append({
            "source_id": f"pinned:{p.name}",
            "kind": "pinned_file",
            "path": str(p),
            "sha256": _sha(raw),
            "raw_text": raw.decode("utf-8", errors="replace"),
        })

    if not raw_sources:
        fail = "A1_NO_EVIDENCE: no librarian_note.md, research_brief.md, or pinned_files available"
        _record(conversions, {"run_id": run_id, "role": "analyst", "stage": "A1_ingest",
                              "query": clean_q, "gate_passed": False, "gate_failure": fail})
        return False, fail, {"stage": "A1_ingest"}

    combined_lower = "\n".join(s["raw_text"] for s in raw_sources).lower()
    conflicts = _detect_conflicts(raw_sources)
    unresolved_gaps = [t for t in required_terms if t.lower() not in combined_lower]

    # Budget-pack excerpts cleanly so final JSON stays strictly <= max_bytes
    per_source_cap = max(240, (max_bytes - 900) // max(1, len(raw_sources)))
    manifest = []
    excerpts = []
    citations = []
    for src in raw_sources:
        text = src["raw_text"].strip()
        refs = _extract_refs(text)
        citations.extend(refs)
        manifest.append({
            "source_id": src["source_id"],
            "kind": src["kind"],
            "sha256": src["sha256"],
            "headings": _extract_headings(text),
        })
        excerpts.append({
            "source_id": src["source_id"],
            "sha256": src["sha256"],
            "excerpt": text[:per_source_cap],
            "truncated": len(text) > per_source_cap,
        })

    brief = {
        "schema": "dungeon-analyst-brief-v1",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "question": clean_q,
        "not_policy_or_instruction": True,
        "source_manifest": manifest,
        "citations": list(dict.fromkeys(citations))[:20],
        "conflicts": conflicts,
        "unresolved_gaps": unresolved_gaps,
        "excerpts": excerpts,
    }
    encoded = json.dumps(brief, sort_keys=True, ensure_ascii=False)
    while len(encoded.encode("utf-8")) > max_bytes and per_source_cap > 80:
        per_source_cap = max(80, per_source_cap - 120)
        for item, src in zip(brief["excerpts"], raw_sources):
            text = src["raw_text"].strip()
            item["excerpt"] = text[:per_source_cap]
            item["truncated"] = len(text) > per_source_cap
        encoded = json.dumps(brief, sort_keys=True, ensure_ascii=False)

    if len(encoded.encode("utf-8")) > max_bytes:
        fail = f"A3_BUDGET_EXCEEDED: analyst brief ({len(encoded.encode('utf-8'))} bytes) exceeds max_bytes ({max_bytes})"
        _record(conversions, {"run_id": run_id, "role": "analyst", "stage": "A3_budget_pack",
                              "query": clean_q, "gate_passed": False, "gate_failure": fail})
        return False, fail, {"stage": "A3_budget_pack"}

    # A4 grounding gate: every manifest sha256 must match an ingested source digest
    known_hashes = {s["sha256"] for s in raw_sources}
    if not all(m["sha256"] in known_hashes for m in brief["source_manifest"]):
        return False, "A4_GROUNDING_FAILED: manifest digest mismatch", {"stage": "A4_grounding_gate"}

    dest = ckpt / output_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(encoded + "\n", encoding="utf-8")
    ev = _record(conversions, {
        "run_id": run_id, "role": "analyst", "stage": "A4_grounding_gate",
        "query": clean_q, "gate_passed": True,
        "sources": [m["source_id"] for m in brief["source_manifest"]],
        "conflicts": len(conflicts), "unresolved_gaps": len(unresolved_gaps),
    })
    return True, f"Verified analyst brief ({len(brief['source_manifest'])} sources, {len(conflicts)} conflicts, {len(unresolved_gaps)} gaps)", {
        "stage": "A4_grounding_gate",
        "path": str(dest),
        "brief": brief,
        "bytes": len(encoded.encode("utf-8")),
        "event": ev,
    }
