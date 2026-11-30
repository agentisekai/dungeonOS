"""R9 Conversion Retro ledger: conversions.jsonl + run_telemetry.sqlite + candidate gate rules.

Never auto-promotes gate rules; recurring failures (>= 2) or promote_to_permanent_gate=True
queue CANDIDATE_PENDING_REVIEW rules with auto_promoted=False for human review.
Approved rules become reusable APPROVED_TEMPLATE presets while retaining auto_promoted=False.

Doc 07 addition: retrieval_events and librarian_notes live in dedicated tables so
Librarian/Researcher sub-dungeon telemetry stays isolated from code-room conversion metrics.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Iterator
import uuid

from .declarative_gates import validate_checks

_ALLOWED_OUTCOMES = frozenset({"PASSED", "CLEARED", "RESCUED", "ANDON_TRIPPED"})
_ALLOWED_REVIEW_DECISIONS = frozenset({"APPROVED", "REJECTED"})
_ALLOWED_RETRIEVAL_ROLES = frozenset({"librarian", "researcher"})


def _parse_list_expected(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return [p.strip() for p in str(raw or "").split(",") if p.strip()]


def _parse_json_expected(raw: Any) -> Any:
    if isinstance(raw, str):
        return json.loads(raw)
    return raw


_TEMPLATE_PARSERS = {
    "non_empty": lambda v: int(v) if v not in (None, "") else 10,
    "contains_all": _parse_list_expected,
    "not_contains": _parse_list_expected,
    "json_required_keys": _parse_list_expected,
    "json_forbidden_keys": _parse_list_expected,
    "regex_match": _parse_json_expected,
    "json_equals": _parse_json_expected,
    "json_subset": _parse_json_expected,
}


def _parse_template_expected(check_kind: str, check_expected: Any) -> Any:
    parser = _TEMPLATE_PARSERS.get(check_kind)
    parsed = parser(check_expected) if parser is not None else str(check_expected if check_expected is not None else "")
    validate_checks([{"path": "out/template.txt", "kind": check_kind, "expected": parsed}], ["out/template.txt"])
    return parsed


def _decode_rule_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["auto_promoted"] = bool(item.get("auto_promoted", 0))
    raw_exp = item.get("check_expected") or ""
    if raw_exp:
        try:
            item["check_expected"] = json.loads(raw_exp)
        except ValueError:
            item["check_expected"] = raw_exp
    else:
        item["check_expected"] = None
    return item


def _decode_retrieval_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["gate_passed"] = bool(item.get("gate_passed", 0))
    item["promoted_to_librarian"] = bool(item.get("promoted_to_librarian", 0))
    try:
        item["sources"] = json.loads(item.pop("sources_json", "[]") or "[]")
    except ValueError:
        item["sources"] = []
    return item


def _decode_note_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    try:
        item["sources"] = json.loads(item.pop("sources_json", "[]") or "[]")
    except ValueError:
        item["sources"] = []
    return item



def _compute_mastery_tier(
    kind: str, attempts: int, clears: int, rollbacks: int, streak: int, has_template: bool,
) -> str:
    if kind == "station":
        return "T3_HIGHWAY" if (clears >= 1 and rollbacks == 0) else "T2_GATED_PROVEN"
    rate = rollbacks / max(1, attempts)
    if clears >= 5 and streak >= 2 and rate <= 0.15:
        return "T3_HIGHWAY"
    if clears >= 2 and (has_template or rollbacks == 0):
        return "T2_GATED_PROVEN"
    if clears >= 1:
        return "T1_VERIFIED"
    return "T0_SCOUT"


def _merge_tags(existing: str, new_tags: str) -> str:
    seen: list[str] = []
    for tok in (existing + " " + new_tags).split():
        clean = tok.strip().lower()
        if clean and clean not in seen:
            seen.append(clean)
    return " ".join(seen[:16])


def _upsert_path_edge(
    conn: sqlite3.Connection,
    from_node: str,
    to_node: str,
    outcome: str,
    passed: bool,
    rolled_back: bool,
    latency_ms: float,
    tags: str,
    now: str,
) -> dict[str, Any]:
    key = f"{from_node}->{to_node}:{outcome}"
    row = conn.execute("SELECT * FROM path_edges WHERE edge_key = ?", (key,)).fetchone()
    if row is None:
        conn.execute(
            """
            INSERT INTO path_edges (edge_key, from_node, to_node, outcome, attempts, passes, rollbacks, total_latency_ms, goal_tags, updated_at)
            VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
            """,
            (key, from_node, to_node, outcome, int(passed), int(rolled_back), latency_ms, tags, now),
        )
    else:
        merged = _merge_tags(row["goal_tags"], tags)
        conn.execute(
            """
            UPDATE path_edges
            SET attempts = attempts + 1, passes = passes + ?, rollbacks = rollbacks + ?,
                total_latency_ms = total_latency_ms + ?, goal_tags = ?, updated_at = ?
            WHERE edge_key = ?
            """,
            (int(passed), int(rolled_back), latency_ms, merged, now, key),
        )
    out_row = conn.execute("SELECT * FROM path_edges WHERE edge_key = ?", (key,)).fetchone()
    return dict(out_row)


def _upsert_skill_progression(
    conn: sqlite3.Connection,
    node_id: str,
    stage: str,
    kind: str,
    cleared: bool,
    rolled_back: bool,
    run_id: str,
    now: str,
    approved_rooms: set[str],
) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM skill_progressions WHERE node_id = ?", (node_id,)).fetchone()
    attempts = (row["attempts"] if row else 0) + 1
    clears = (row["clears"] if row else 0) + (1 if cleared else 0)
    rollbacks = (row["rollbacks"] if row else 0) + (1 if rolled_back else 0)
    streak = ((row["streak"] if row else 0) + 1) if (cleared and not rolled_back) else 0
    xp = (row["xp"] if row else 0) + (10 if cleared else 2)
    final_stage = stage or (row["stage"] if row else "BUILD")
    final_kind = kind or (row["kind"] if row else "model")
    tier = _compute_mastery_tier(final_kind, attempts, clears, rollbacks, streak, node_id in approved_rooms)
    if row is None:
        conn.execute(
            """
            INSERT INTO skill_progressions (node_id, stage, kind, attempts, clears, rollbacks, streak, xp, mastery_tier, last_run_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (node_id, final_stage, final_kind, attempts, clears, rollbacks, streak, xp, tier, run_id, now),
        )
    else:
        conn.execute(
            """
            UPDATE skill_progressions
            SET stage = ?, kind = ?, attempts = ?, clears = ?, rollbacks = ?, streak = ?, xp = ?,
                mastery_tier = ?, last_run_id = ?, updated_at = ?
            WHERE node_id = ?
            """,
            (final_stage, final_kind, attempts, clears, rollbacks, streak, xp, tier, run_id, now, node_id),
        )
    out_row = conn.execute("SELECT * FROM skill_progressions WHERE node_id = ?", (node_id,)).fetchone()
    return dict(out_row)


class ConversionLedger:
    """Persistent store for R9 conversion deltas, candidate gate rules, and Doc 07 retrieval telemetry."""

    def __init__(self, runtime_root: str | Path) -> None:
        self.runtime_root = Path(runtime_root).resolve()
        self.root = self.runtime_root / "conversions"
        self.root.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = self.root / "conversions.jsonl"
        self.retrievals_jsonl_path = self.root / "retrievals.jsonl"
        self.paths_jsonl_path = self.root / "paths.jsonl"
        self.db_path = self.root / "run_telemetry.sqlite"
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Commit on success, roll back on error, and always close the connection.

        `with sqlite3.connect(...)` alone never closes it; bursts of requests then used up
        the file descriptors of the live service (Errno 24).
        """
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversion_records (
                    record_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    job_id TEXT NOT NULL,
                    room_id TEXT NOT NULL,
                    failure_mode TEXT NOT NULL,
                    root_cause TEXT NOT NULL,
                    intervention TEXT NOT NULL,
                    resulting_state TEXT NOT NULL,
                    promote_to_permanent_gate INTEGER NOT NULL,
                    candidate_gate_rule TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_conv_room_failure
                    ON conversion_records(room_id, failure_mode);
                CREATE TABLE IF NOT EXISTS candidate_gate_rules (
                    rule_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    source_record_id TEXT NOT NULL,
                    room_id TEXT NOT NULL,
                    failure_mode TEXT NOT NULL,
                    rule_summary TEXT NOT NULL,
                    recurrence_count INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    auto_promoted INTEGER NOT NULL,
                    check_kind TEXT NOT NULL DEFAULT '',
                    check_expected TEXT NOT NULL DEFAULT '',
                    reviewed_at TEXT NOT NULL DEFAULT '',
                    review_notes TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS retrieval_events (
                    event_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    query TEXT NOT NULL,
                    gate_passed INTEGER NOT NULL,
                    gate_failure TEXT NOT NULL DEFAULT '',
                    refined_query_or_gate TEXT NOT NULL DEFAULT '',
                    artifact_path TEXT NOT NULL DEFAULT '',
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    promoted_to_librarian INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_retrieval_role_pass
                    ON retrieval_events(role, gate_passed);
                CREATE TABLE IF NOT EXISTS librarian_notes (
                    note_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    title TEXT NOT NULL,
                    topic_tags TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL,
                    source_event_id TEXT NOT NULL DEFAULT '',
                    sources_json TEXT NOT NULL DEFAULT '[]'
                );
                CREATE TABLE IF NOT EXISTS skill_progressions (
                    node_id TEXT PRIMARY KEY,
                    stage TEXT NOT NULL DEFAULT 'BUILD',
                    kind TEXT NOT NULL DEFAULT 'model',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    clears INTEGER NOT NULL DEFAULT 0,
                    rollbacks INTEGER NOT NULL DEFAULT 0,
                    streak INTEGER NOT NULL DEFAULT 0,
                    xp INTEGER NOT NULL DEFAULT 0,
                    mastery_tier TEXT NOT NULL DEFAULT 'T0_SCOUT',
                    last_run_id TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS path_edges (
                    edge_key TEXT PRIMARY KEY,
                    from_node TEXT NOT NULL,
                    to_node TEXT NOT NULL,
                    outcome TEXT NOT NULL DEFAULT 'pass',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    passes INTEGER NOT NULL DEFAULT 0,
                    rollbacks INTEGER NOT NULL DEFAULT 0,
                    total_latency_ms REAL NOT NULL DEFAULT 0.0,
                    goal_tags TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_path_edges_from
                    ON path_edges(from_node, outcome);
                CREATE TABLE IF NOT EXISTS path_runs (
                    path_run_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    source_run_id TEXT NOT NULL,
                    goal TEXT NOT NULL,
                    status TEXT NOT NULL,
                    nodes_json TEXT NOT NULL,
                    rollbacks INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(candidate_gate_rules)").fetchall()}
            for col, ddl in (
                ("check_kind", "ALTER TABLE candidate_gate_rules ADD COLUMN check_kind TEXT NOT NULL DEFAULT ''"),
                ("check_expected", "ALTER TABLE candidate_gate_rules ADD COLUMN check_expected TEXT NOT NULL DEFAULT ''"),
                ("reviewed_at", "ALTER TABLE candidate_gate_rules ADD COLUMN reviewed_at TEXT NOT NULL DEFAULT ''"),
                ("review_notes", "ALTER TABLE candidate_gate_rules ADD COLUMN review_notes TEXT NOT NULL DEFAULT ''"),
            ):
                if col not in cols:
                    conn.execute(ddl)

    @staticmethod
    def _req_str(payload: dict[str, Any], field: str, *, max_len: int = 1000) -> str:
        val = payload.get(field)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"Conversion record missing non-empty {field!r}")
        cleaned = val.strip()
        if len(cleaned) > max_len:
            raise ValueError(f"Conversion field {field!r} exceeds {max_len} chars")
        return cleaned

    def record(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Validate, append, and index a Section 5 conversion_record payload."""
        if not isinstance(payload, dict):
            raise ValueError("Conversion payload must be a JSON object")
        job_id = self._req_str(payload, "job_id", max_len=120)
        room_id = self._req_str(payload, "room_id", max_len=120)
        failure_mode = self._req_str(payload, "failure_mode", max_len=400)
        root_cause = self._req_str(payload, "root_cause", max_len=800)
        intervention = self._req_str(payload, "intervention", max_len=800)
        resulting_state = self._req_str(payload, "resulting_state", max_len=40)
        if resulting_state not in _ALLOWED_OUTCOMES:
            raise ValueError(f"resulting_state must be one of {sorted(_ALLOWED_OUTCOMES)}")

        promote_requested = bool(payload.get("promote_to_permanent_gate", False))
        rule_raw = payload.get("candidate_gate_rule", "")
        candidate_rule_text = json.dumps(rule_raw) if isinstance(rule_raw, dict) else str(rule_raw or "").strip()
        if len(candidate_rule_text) > 1000:
            raise ValueError("candidate_gate_rule exceeds 1000 chars")

        record_id = str(payload.get("record_id") or f"conv_{uuid.uuid4().hex[:12]}")
        created_at = str(payload.get("timestamp") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

        queued_rule: dict[str, Any] | None = None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO conversion_records (
                    record_id, created_at, job_id, room_id, failure_mode,
                    root_cause, intervention, resulting_state,
                    promote_to_permanent_gate, candidate_gate_rule
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id, created_at, job_id, room_id, failure_mode,
                    root_cause, intervention, resulting_state,
                    int(promote_requested), candidate_rule_text,
                ),
            )
            recurrence = conn.execute(
                "SELECT COUNT(*) FROM conversion_records WHERE room_id = ? AND failure_mode = ?",
                (room_id, failure_mode),
            ).fetchone()[0]

            if promote_requested or recurrence >= 2:
                rule_id = f"cgr_{uuid.uuid4().hex[:12]}"
                summary = candidate_rule_text or f"[{room_id}] Block recurring failure_mode: {failure_mode}"
                conn.execute(
                    """
                    INSERT INTO candidate_gate_rules (
                        rule_id, created_at, source_record_id, room_id, failure_mode,
                        rule_summary, recurrence_count, status, auto_promoted
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rule_id, created_at, record_id, room_id, failure_mode,
                        summary, recurrence, "CANDIDATE_PENDING_REVIEW", 0,
                    ),
                )
                queued_rule = {
                    "rule_id": rule_id, "created_at": created_at, "source_record_id": record_id,
                    "room_id": room_id, "failure_mode": failure_mode, "rule_summary": summary,
                    "recurrence_count": recurrence, "status": "CANDIDATE_PENDING_REVIEW", "auto_promoted": False,
                }

        record_obj = {
            "record_id": record_id, "timestamp": created_at, "job_id": job_id, "room_id": room_id,
            "failure_mode": failure_mode, "root_cause": root_cause, "intervention": intervention,
            "resulting_state": resulting_state, "promote_to_permanent_gate": promote_requested,
            "candidate_gate_rule": candidate_rule_text, "queued_rule": queued_rule,
        }
        with self.jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record_obj) + "\n")
        return record_obj

    def review_rule(
        self, rule_id: str, decision: str, *, check_kind: str = "", check_expected: Any = None, notes: str = "",
    ) -> dict[str, Any]:
        """Approve or reject a candidate gate rule. Approved rules become reusable templates."""
        clean_id = str(rule_id or "").strip()
        clean_decision = str(decision or "").strip().upper()
        if clean_decision not in _ALLOWED_REVIEW_DECISIONS:
            raise ValueError(f"decision must be one of {sorted(_ALLOWED_REVIEW_DECISIONS)}")
        clean_notes = str(notes or "").strip()[:500]
        reviewed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        if clean_decision == "APPROVED":
            kind = str(check_kind or "").strip() or "non_empty"
            parsed = _parse_template_expected(kind, 10 if not str(check_kind or "").strip() else check_expected)
            encoded_expected = json.dumps(parsed)
            new_status = "APPROVED_TEMPLATE"
        else:
            kind, encoded_expected, new_status = "", "", "REJECTED"

        with self._connect() as conn:
            row = conn.execute("SELECT * FROM candidate_gate_rules WHERE rule_id = ?", (clean_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown candidate gate rule: {rule_id}")
            conn.execute(
                """
                UPDATE candidate_gate_rules
                SET status = ?, check_kind = ?, check_expected = ?, reviewed_at = ?, review_notes = ?, auto_promoted = 0
                WHERE rule_id = ?
                """,
                (new_status, kind, encoded_expected, reviewed_at, clean_notes, clean_id),
            )
            updated = conn.execute("SELECT * FROM candidate_gate_rules WHERE rule_id = ?", (clean_id,)).fetchone()

        result = _decode_rule_row(updated)
        with self.jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"event": "rule_reviewed", **result}) + "\n")
        return result

    def list_approved_templates(self, *, limit: int = 100) -> list[dict[str, Any]]:
        """Return human-approved reusable gate templates."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM candidate_gate_rules WHERE status = 'APPROVED_TEMPLATE' ORDER BY reviewed_at DESC, created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_decode_rule_row(r) for r in rows]

    def summary(self, *, limit: int = 50) -> dict[str, Any]:
        """Return recent conversion records, candidate gate rules, and approved templates."""
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM conversion_records").fetchone()[0]
            pending = conn.execute("SELECT COUNT(*) FROM candidate_gate_rules WHERE status = 'CANDIDATE_PENDING_REVIEW'").fetchone()[0]
            approved = conn.execute("SELECT COUNT(*) FROM candidate_gate_rules WHERE status = 'APPROVED_TEMPLATE'").fetchone()[0]
            rec_rows = conn.execute("SELECT * FROM conversion_records ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
            rule_rows = conn.execute("SELECT * FROM candidate_gate_rules ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
        records = [{**dict(r), "promote_to_permanent_gate": bool(r["promote_to_permanent_gate"])} for r in rec_rows]
        rules = [_decode_rule_row(r) for r in rule_rows]
        return {
            "total_records": total,
            "pending_rules": pending,
            "approved_rules": approved,
            "approved_templates": [r for r in rules if r["status"] == "APPROVED_TEMPLATE"],
            "records": records,
            "candidate_rules": rules,
            "sqlite_path": str(self.db_path),
            "jsonl_path": str(self.jsonl_path),
        }

    def record_retrieval(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Log Librarian/Researcher retrieval telemetry separately from code-room conversions."""
        if not isinstance(payload, dict):
            raise ValueError("Retrieval telemetry payload must be a JSON object")
        role = self._req_str(payload, "role", max_len=40).lower()
        if role not in _ALLOWED_RETRIEVAL_ROLES:
            raise ValueError(f"role must be one of {sorted(_ALLOWED_RETRIEVAL_ROLES)}")
        stage = self._req_str(payload, "stage", max_len=80)
        query = self._req_str(payload, "query", max_len=512)
        run_id = str(payload.get("run_id") or "standalone").strip()[:120] or "standalone"
        gate_passed = bool(payload.get("gate_passed", False))
        gate_failure = str(payload.get("gate_failure") or "").strip()[:500]
        refined = str(payload.get("refined_query_or_gate") or "").strip()[:500]
        artifact_path = str(payload.get("artifact_path") or "").strip()[:500]
        sources = [str(s)[:300] for s in (payload.get("sources") or []) if str(s).strip()][:20]
        event_id = str(payload.get("event_id") or f"ret_{uuid.uuid4().hex[:12]}")
        created_at = str(payload.get("created_at") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO retrieval_events (
                    event_id, created_at, run_id, role, stage, query,
                    gate_passed, gate_failure, refined_query_or_gate,
                    artifact_path, sources_json, promoted_to_librarian
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (event_id, created_at, run_id, role, stage, query, int(gate_passed), gate_failure, refined, artifact_path, json.dumps(sources)),
            )
            row = conn.execute("SELECT * FROM retrieval_events WHERE event_id = ?", (event_id,)).fetchone()
        decoded = _decode_retrieval_row(row)
        with self.retrievals_jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(decoded) + "\n")
        return decoded

    def promote_discovery(self, event_id: str, *, title: str = "", topic_tags: str = "", content: str = "") -> dict[str, Any]:
        """Promote a verified retrieval finding into the local Librarian notes index."""
        clean_id = str(event_id or "").strip()
        if not clean_id:
            raise ValueError("event_id is required")
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM retrieval_events WHERE event_id = ?", (clean_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown retrieval event: {event_id}")
            ev = _decode_retrieval_row(row)
            note_content = str(content or "").strip()
            if not note_content and ev.get("artifact_path"):
                try:
                    resolved = Path(ev["artifact_path"]).resolve(strict=True)
                except OSError:
                    resolved = None
                if resolved is not None and resolved.is_relative_to(self.runtime_root) and resolved.is_file():
                    note_content = resolved.read_text(encoding="utf-8", errors="replace")[:4000]
            if not note_content:
                note_content = f"Promoted finding for query: {ev['query']}\nSources: {', '.join(ev.get('sources') or []) or 'local verification'}"
            note_title = str(title or "").strip()[:180] or ev["query"][:120]
            tags = str(topic_tags or "").strip()[:240] or f"{ev['role']} {ev['stage']}"
            note_id = f"lib_{uuid.uuid4().hex[:12]}"
            created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            conn.execute(
                """
                INSERT INTO librarian_notes (note_id, created_at, title, topic_tags, content, source_event_id, sources_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (note_id, created_at, note_title, tags, note_content[:4000], clean_id, json.dumps(ev.get("sources") or [])),
            )
            conn.execute("UPDATE retrieval_events SET promoted_to_librarian = 1 WHERE event_id = ?", (clean_id,))
            note_row = conn.execute("SELECT * FROM librarian_notes WHERE note_id = ?", (note_id,)).fetchone()
        note = _decode_note_row(note_row)
        with self.retrievals_jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"event": "promoted_to_librarian", **note}) + "\n")
        return note

    def search_librarian_notes(self, query: str, *, limit: int = 8) -> list[dict[str, Any]]:
        """Score promoted Librarian notes locally by keyword overlap."""
        terms = set(re.findall(r"[a-z0-9]{2,}", str(query or "").lower()))
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM librarian_notes ORDER BY created_at DESC, rowid DESC LIMIT 200").fetchall()
        scored = []
        for row in rows:
            note = _decode_note_row(row)
            tokens = set(re.findall(r"[a-z0-9]{2,}", f"{note['title']} {note['topic_tags']} {note['content']}".lower()))
            score = len(terms & tokens) if terms else 1
            if score > 0:
                scored.append((-score, note["created_at"], note))
        scored.sort(key=lambda item: (item[0], item[1]))
        return [item[2] for item in scored[:limit]]

    def retrieval_summary(self, *, limit: int = 50) -> dict[str, Any]:
        """Return separate Librarian & Researcher telemetry and promoted notes."""
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM retrieval_events").fetchone()[0]
            lib_hits = conn.execute("SELECT COUNT(*) FROM retrieval_events WHERE role = 'librarian'").fetchone()[0]
            res_hits = conn.execute("SELECT COUNT(*) FROM retrieval_events WHERE role = 'researcher'").fetchone()[0]
            failures = conn.execute("SELECT COUNT(*) FROM retrieval_events WHERE gate_passed = 0").fetchone()[0]
            promoted = conn.execute("SELECT COUNT(*) FROM retrieval_events WHERE promoted_to_librarian = 1").fetchone()[0]
            ev_rows = conn.execute("SELECT * FROM retrieval_events ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
            note_rows = conn.execute("SELECT * FROM librarian_notes ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
        return {
            "total_retrievals": total,
            "librarian_hits": lib_hits,
            "researcher_hits": res_hits,
            "gate_failures": failures,
            "promoted_count": promoted,
            "events": [_decode_retrieval_row(r) for r in ev_rows],
            "librarian_notes": [_decode_note_row(r) for r in note_rows],
            "sqlite_path": str(self.db_path),
            "jsonl_path": str(self.retrievals_jsonl_path),
        }

    def record_path_outcome(
        self,
        *,
        source_run_id: str,
        goal: str,
        status: str,
        path: list[str],
        failed_nodes: list[str] | None = None,
        node_meta: dict[str, dict[str, str]] | None = None,
        latency_ms: float = 0.0,
    ) -> dict[str, Any]:
        """Reinforce Decision Web edges and Skill Progression mastery from a completed run."""
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        clean_path = [str(n).strip() for n in path if str(n).strip()]
        clean_fails = [str(n).strip() for n in (failed_nodes or []) if str(n).strip()]
        tags = " ".join(re.findall(r"[a-z0-9]{3,}", str(goal or "").lower())[:8])
        meta = node_meta or {}
        cleared_flag = str(status).lower() == "cleared"
        path_run_id = f"prun_{uuid.uuid4().hex[:12]}"

        approved_rooms = {t.get("room_id", "") for t in self.list_approved_templates(limit=200)}
        edges_out: list[dict[str, Any]] = []
        progs_out: list[dict[str, Any]] = []

        with self._connect() as conn:
            if cleared_flag and clean_path:
                seq = ["START", *clean_path, "FINISH"]
                per_edge_ms = round(float(latency_ms) / max(1, len(seq) - 1), 2)
                for idx in range(len(seq) - 1):
                    edges_out.append(_upsert_path_edge(conn, seq[idx], seq[idx + 1], "pass", True, False, per_edge_ms, tags, now))
                for nid in dict.fromkeys(clean_path):
                    info = meta.get(nid, {})
                    progs_out.append(
                        _upsert_skill_progression(
                            conn, nid, info.get("stage", "BUILD"), info.get("kind", "model"),
                            True, False, source_run_id, now, approved_rooms,
                        )
                    )
            for fid in dict.fromkeys(clean_fails):
                info = meta.get(fid, {})
                edges_out.append(_upsert_path_edge(conn, fid, "SUB_librarian", "fail", False, True, 0.0, tags, now))
                progs_out.append(
                    _upsert_skill_progression(
                        conn, fid, info.get("stage", "BUILD"), info.get("kind", "model"),
                        False, True, source_run_id, now, approved_rooms,
                    )
                )
            conn.execute(
                """
                INSERT INTO path_runs (path_run_id, created_at, source_run_id, goal, status, nodes_json, rollbacks)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (path_run_id, now, str(source_run_id)[:120], str(goal)[:400], str(status)[:40], json.dumps(clean_path), len(clean_fails)),
            )

        receipt = {
            "path_run_id": path_run_id,
            "created_at": now,
            "source_run_id": source_run_id,
            "status": status,
            "reinforced_edges": len(edges_out),
            "updated_progressions": progs_out,
            "edges": edges_out,
        }
        with self.paths_jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(receipt) + "\n")
        return receipt

    def path_telemetry_summary(self, *, limit: int = 100) -> dict[str, Any]:
        """Return reinforced path edges, skill progressions, and recent path runs."""
        with self._connect() as conn:
            total_runs = conn.execute("SELECT COUNT(*) FROM path_runs").fetchone()[0]
            total_edges = conn.execute("SELECT COUNT(*) FROM path_edges").fetchone()[0]
            total_prog = conn.execute("SELECT COUNT(*) FROM skill_progressions").fetchone()[0]
            edge_rows = conn.execute(
                "SELECT * FROM path_edges ORDER BY passes DESC, attempts DESC, updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            prog_rows = conn.execute(
                "SELECT * FROM skill_progressions ORDER BY xp DESC, clears DESC, updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            run_rows = conn.execute(
                "SELECT * FROM path_runs ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (min(limit, 30),),
            ).fetchall()
        runs = []
        for r in run_rows:
            item = dict(r)
            item["nodes"] = json.loads(item.pop("nodes_json", "[]") or "[]")
            runs.append(item)
        return {
            "total_path_runs": total_runs,
            "total_edges": total_edges,
            "total_progressions": total_prog,
            "edges": [dict(e) for e in edge_rows],
            "progressions": [dict(p) for p in prog_rows],
            "recent_runs": runs,
            "sqlite_path": str(self.db_path),
            "jsonl_path": str(self.paths_jsonl_path),
        }
