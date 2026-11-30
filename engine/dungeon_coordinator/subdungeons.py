"""Doc 07 Gated Librarian & Researcher Sub-Dungeons.

Librarian (L1 -> L2 -> L3): local, zero-network knowledge lookup across promoted
notes, R9 conversion fixes/templates, CapabilityLibrary catalog, and stations.
Researcher (Q1 -> Q2 -> Q3 -> Q4): narrowed-question, fail-closed domain allowlist /
staged-source bounded discovery with mandatory source & timestamp citation.

Both log exclusively to retrieval_events so retrieval quality iterates separately
from code-room conversion metrics.
"""

from __future__ import annotations

from pathlib import Path
import re
import time
from typing import Any

from .research_lookup import collect_public_evidence, parse_question, relevant_excerpt, research_source_settings, terms
from .stations import list_stations

_STOPWORDS = frozenset({"the", "and", "for", "with", "that", "this", "from", "into", "what", "when", "how", "are", "can"})
_SHELL_METACHARS = re.compile(r"[;&|`*]|\$\(")

def _query_terms(text: str) -> set[str]:
    return {tok for tok in re.findall(r"[a-z0-9]{2,}", text.lower()) if tok not in _STOPWORDS}


def _match_text_score(terms: set[str], *fields: str) -> int:
    if not terms:
        return 0
    blob = " ".join(fields).lower()
    tokens = set(re.findall(r"[a-z0-9]{2,}", blob))
    return len(terms & tokens)


def _record_event(conversions: Any, payload: dict[str, Any]) -> dict[str, Any] | None:
    if conversions is None:
        return None
    return conversions.record_retrieval(payload)


def _gather_librarian_matches(query: str, *, library: Any, conversions: Any) -> tuple[list[str], list[str]]:
    terms = _query_terms(query)
    sections: list[str] = []
    sources: list[str] = []

    if conversions is not None:
        for note in conversions.search_librarian_notes(query, limit=4):
            src = f"librarian_note:{note['note_id']}"
            sources.append(src)
            sections.append(f"## {note['title']} ({src})\n{note['content'][:900]}")

        conv = conversions.summary(limit=30)
        for tmpl in conv.get("approved_templates", []):
            if _match_text_score(terms, tmpl.get("room_id", ""), tmpl.get("failure_mode", ""), tmpl.get("rule_summary", "")) > 0:
                src = f"approved_template:{tmpl['rule_id']}"
                sources.append(src)
                sections.append(
                    f"## Approved Gate Template ({src})\nRoom: {tmpl['room_id']}\nKind: {tmpl.get('check_kind')}\nExpected: {tmpl.get('check_expected')}\nSummary: {tmpl['rule_summary']}"
                )
        for rec in conv.get("records", [])[:15]:
            if len(sections) < 6 and _match_text_score(terms, rec.get("room_id", ""), rec.get("failure_mode", ""), rec.get("intervention", "")) > 0:
                src = f"conversion_fix:{rec['record_id']}"
                sources.append(src)
                sections.append(
                    f"## Prior Conversion Fix ({src})\nRoom: {rec['room_id']} · Mode: {rec['failure_mode']}\nIntervention: {rec['intervention'][:400]}"
                )

    if library is not None:
        for item in library.search(query, limit=3).get("items", []):
            src = f"library:{item['id']}"
            sources.append(src)
            sections.append(
                f"## Inert Catalog Skill ({src}: {item['name']})\nSource: {item['source']}\nInstalled: False · Tools Granted: []\nDescription: {str(item.get('description', ''))[:400]}"
            )

    for st in list_stations():
        if _match_text_score(terms, st["station_id"], st["label"], st["description"]) > 0:
            src = f"station:{st['station_id']}"
            sources.append(src)
            sections.append(
                f"## Offline Station ({src})\nInputs: {', '.join(st['required_inputs'])}\nOutput: {st['default_output']}\nDescription: {st['description']}"
            )
    return sections[:8], sources[:12]


def run_librarian_subdungeon(
    query: str,
    checkpoint_dir: str | Path,
    *,
    library: Any = None,
    conversions: Any = None,
    run_id: str = "standalone",
) -> tuple[bool, str, dict[str, Any]]:
    """Run L1_index_lookup -> L2_script_extract -> L3_ready_gate and write librarian_note.md."""
    clean_query = str(query or "").strip()
    if not clean_query or len(clean_query.encode("utf-8")) > 512:
        failure = "L1_QUERY_INVALID: query must contain 1-512 bytes"
        ev = _record_event(conversions, {
            "run_id": run_id, "role": "librarian", "stage": "L1_index_lookup",
            "query": clean_query[:500] or "<empty>", "gate_passed": False,
            "gate_failure": failure, "refined_query_or_gate": "Provide 1-512 byte keyword query",
        })
        return False, failure, {"stage": "L1_index_lookup", "event": ev}

    sections, sources = _gather_librarian_matches(clean_query, library=library, conversions=conversions)
    if not sections:
        failure = "L3_EMPTY_LOCAL_MATCH: no promoted note, conversion fix, station, or catalog match found locally"
        ev = _record_event(conversions, {
            "run_id": run_id, "role": "librarian", "stage": "L3_ready_gate",
            "query": clean_query, "gate_passed": False, "gate_failure": failure,
            "refined_query_or_gate": "Broaden local keywords or hand off to researcher sub-dungeon",
        })
        return False, failure, {"stage": "L3_ready_gate", "sources": [], "event": ev}

    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    body = (
        f"# Librarian Note (Local Gated Lookup)\n\n"
        f"- **Query:** {clean_query}\n"
        f"- **Generated At:** {ts}\n"
        f"- **Authority:** inert_reference_only (installed: False, tools_granted: [])\n"
        f"- **Sources ({len(sources)}):** {', '.join(sources)}\n\n"
        + "\n\n".join(sections)
    )
    encoded = body.encode("utf-8")
    if len(encoded) > 6144:
        body = encoded[:6100].decode("utf-8", errors="ignore") + "\n\n[truncated to 6 KiB gate cap]\n"

    ckpt = Path(checkpoint_dir)
    ckpt.mkdir(parents=True, exist_ok=True)
    note_path = ckpt / "librarian_note.md"
    note_path.write_text(body, encoding="utf-8")

    ev = _record_event(conversions, {
        "run_id": run_id, "role": "librarian", "stage": "L3_ready_gate",
        "query": clean_query, "gate_passed": True,
        "artifact_path": str(note_path), "sources": sources,
    })
    return True, f"Wrote librarian_note.md ({len(sources)} local sources)", {
        "stage": "L3_ready_gate", "artifact_path": str(note_path), "sources": sources, "event": ev,
    }


def _q1_validate_question(query: str) -> tuple[bool, str, str]:
    clean = str(query or "").strip()
    question, _ = parse_question(clean)
    if len(question) < 12 or len(clean.encode("utf-8")) > 1024 or len(question.encode("utf-8")) > 400:
        return False, "Q1_NARROW_QUESTION_FAILED: state the specific information needed (12–400 bytes)", "Name the information needed and what it applies to; source leads are optional."
    if _SHELL_METACHARS.search(question):
        return False, "Q1_UNSAFE_QUERY_SYNTAX: shell/wildcard characters are forbidden", "Remove shell operators/wildcards and state a plain question"
    if len(terms(question)) < 2:
        return False, "Q1_TOO_VAGUE: name the specific information needed and the subject", "State a fact, criterion, version, or decision the next room needs."
    return True, question, ""


def _read_staged_research_files(checkpoint_dir: Path, wanted: set[str], now: str) -> list[dict[str, str]]:
    sources_dir = checkpoint_dir / "research_sources"
    if sources_dir.is_symlink() or not sources_dir.is_dir():
        return []
    entries = [p for p in sorted(sources_dir.iterdir()) if not p.is_symlink() and p.is_file() and p.suffix.lower() in (".md", ".txt", ".json")]
    findings: list[dict[str, str]] = []
    for path in entries[:32]:
        with path.open('rb') as stream:
            raw = stream.read(65536).decode('utf-8', errors='replace')
        excerpt = relevant_excerpt(wanted, raw, path.name)
        if excerpt:
            findings.append({"source": f"staged:{path.name}", "retrieved_at": now, "excerpt": excerpt})
        if len(findings) >= 4:
            break
    return findings


def _evidence_section(index, item):
    excerpt = item['excerpt'].replace(chr(0), '').strip()
    fence = '`' * max(3, 1 + max(map(len, re.findall(r'`+', excerpt)), default=0))
    return f"## Source {index}: {item['source']}\n- Retrieved At: {item['retrieved_at']}\n\n{fence}\n{excerpt}\n{fence}"


def _q3_verify_evidence(findings: list[dict[str, Any]]) -> tuple[bool, str]:
    if not findings:
        return False, "Q3_EVIDENCE_MISSING: zero verified findings to cite"
    for idx, item in enumerate(findings, 1):
        source = str(item.get("source") or "").strip()
        ts = str(item.get("retrieved_at") or "").strip()
        excerpt = str(item.get("excerpt") or "").replace("\x00", "")
        if not source or not ts or len(excerpt.strip().encode("utf-8")) < 20:
            return False, f"Q3_EVIDENCE_INVALID[{idx}]: finding missing source, timestamp, or >=20B excerpt"
    return True, ""


def run_researcher_subdungeon(
    query: str,
    checkpoint_dir: str | Path,
    *,
    conversions: Any = None,
    allowed_domains: tuple[str, ...] | list[str] = (),
    source_indexes: tuple[str, ...] | list[str] = (),
    direct_leads: bool = True,
    staged_sources: list[dict[str, Any]] | None = None,
    run_id: str = "standalone",
    fetcher: Any = None,
    filter_findings=None,
) -> tuple[bool, str, dict[str, Any]]:
    """Run Q1_narrow_question -> Q2_bounded_lookup -> Q3_evidence_gate -> Q4_brief_builder."""
    ok_q1, clean_or_err, hint = _q1_validate_question(query)
    if not ok_q1:
        ev = _record_event(conversions, {
            "run_id": run_id, "role": "researcher", "stage": "Q1_narrow_question",
            "query": str(query or "")[:500] or "<empty>", "gate_passed": False,
            "gate_failure": clean_or_err, "refined_query_or_gate": hint,
        })
        return False, clean_or_err, {"stage": "Q1_narrow_question", "event": ev}

    question = clean_or_err
    _, leads = parse_question(str(query or ""))
    wanted = terms(question)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    ckpt = Path(checkpoint_dir)
    domains, indexes = research_source_settings({
        'researcher_allowed_domains': allowed_domains, 'researcher_source_indexes': source_indexes,
    })
    findings = _read_staged_research_files(ckpt, wanted, now)
    for item in (staged_sources or [])[:4 - len(findings)]:
        source = str(item.get("source") or "staged:inline")
        excerpt = relevant_excerpt(wanted, str(item.get("excerpt") or "")[:65536], source)
        if excerpt:
            findings.append({"source": source, "retrieved_at": str(item.get("retrieved_at") or now), "excerpt": excerpt})
    notices = []
    if len(findings) < 4:
        public, notices = collect_public_evidence(
            wanted, leads, domains, indexes, fetcher, direct_leads=direct_leads, limit=4 - len(findings))
        findings.extend({**finding, 'retrieved_at': now} for finding in public)

    if not findings:
        failure = notices[0] if notices else "Q2_NO_RELEVANT_SOURCE: no approved index, lead or staged source supplied relevant evidence"
        ev = _record_event(conversions, {
            "run_id": run_id, "role": "researcher", "stage": "Q2_bounded_lookup",
            "query": question, "gate_passed": False, "gate_failure": failure,
            "refined_query_or_gate": "Approve a relevant source index or stage source documents; a source URL is optional.",
        })
        return False, failure, {"stage": "Q2_bounded_lookup", "event": ev}

    try:
        if filter_findings is not None:
            findings = filter_findings(findings)
        ok_q3, err_q3 = _q3_verify_evidence(findings)
    except ValueError as error:
        ok_q3, err_q3 = False, str(error)
    if not ok_q3:
        ev = _record_event(conversions, {
            "run_id": run_id, "role": "researcher", "stage": "Q3_evidence_gate",
            "query": question, "gate_passed": False, "gate_failure": err_q3,
            "refined_query_or_gate": "Ensure every finding includes source, timestamp, and >=20B excerpt",
        })
        return False, err_q3, {"stage": "Q3_evidence_gate", "event": ev}

    brief = (
        f"# Researcher Brief (Gated Bounded Lookup)\n\n"
        f"- **Question:** {question}\n- **Collected At:** {now}\n\n"
        "These cited passages are evidence for review. Check whether they cover the full question before proceeding.\n"
    )
    sources = []
    for finding in findings:
        section = '\n' + _evidence_section(len(sources) + 1, finding) + '\n'
        if len((brief + section).encode()) <= 6144:
            sources.append(finding['source'])
            brief += section
    if not sources or (filter_findings is not None and len(sources) != len(findings)):
        failure = 'Q3_EVIDENCE_BUDGET: the research brief cannot fit its required citations'
        ev = _record_event(conversions, {
            'run_id': run_id, 'role': 'researcher', 'stage': 'Q3_evidence_gate',
            'query': question, 'gate_passed': False, 'gate_failure': failure,
        })
        return False, failure, {'stage': 'Q3_evidence_gate', 'event': ev}
    ckpt.mkdir(parents=True, exist_ok=True)
    brief_path = ckpt / "research_brief.md"
    brief_path.write_text(brief, encoding="utf-8")

    ev = _record_event(conversions, {
        "run_id": run_id, "role": "researcher", "stage": "Q4_brief_builder",
        "query": question, "gate_passed": True, "artifact_path": str(brief_path), "sources": sources,
    })
    return True, f"Wrote research_brief.md ({len(sources)} relevant sources)", {
        "stage": "Q4_brief_builder", "artifact_path": str(brief_path), "sources": sources, "event": ev,
    }
