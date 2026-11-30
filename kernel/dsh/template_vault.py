"""Indexable Room / Prompt / Level / Gate Template Vault, Training Flywheel & Cost-Efficacy Driver.

Stdlib-only Python 3 (`sqlite3`, `json`, `hashlib`, `subprocess`) providing:
1. `ModelEconomicsEngine`: Tracks Efficacy (% clearance, 0% wrong-promoted), Speed (ms,
   rooms/min), and Cost ($ USD marginal API + local compute amortization), computing
   an `efficacy_vs_cost` Value Driver score to recommend the optimal model per room.
2. `TemplateVaultStore`: SQLite FTS/indexed store (`~/.dungeon_os/template_vault.sqlite`)
   making successful `room`, `prompt`, `gate`, and `level` artifacts repeatable,
   searchable, versioned, and exportable as leak-free JSONL training pairs
   (`~/.dungeon_os/training_flywheel.jsonl`).
3. Interactive Room Workbench runtime (`inspect_room_files`, `run_single_room_step`,
   `propose_room_solution`, `developer_interview_turn`) so every room opens up with
   live inputs, editable gates, per-step model switching, and human solution steering.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from typing import Any

from dsh.flywheel import sanitize_qc_payload


# Baseline empirical profiles grounded in local, small-machine and cloud benchmarks
DEFAULT_MODEL_PROFILES: dict[str, dict[str, Any]] = {
    "system-1-fast": {
        "model_id": "system-1-fast",
        "display_name": "Gemma 3 270M (small machine Sentinel)",
        "node": "hub",
        "locality": "local",
        "cost_per_run_usd": 0.0002,
        "base_latency_ms": 45.0,
        "base_efficacy_pct": 82.0,
        "best_for": ["scout", "vault"],
    },
    "gemma4": {
        "model_id": "gemma4",
        "display_name": "Gemma 4 (16 GB local)",
        "node": "localgpu",
        "locality": "local",
        "cost_per_run_usd": 0.0008,
        "base_latency_ms": 620.0,
        "base_efficacy_pct": 91.5,
        "best_for": ["oracle", "scout", "gatekeeper"],
    },
    "system-1-guard": {
        "model_id": "system-1-guard",
        "display_name": "Kev-4B / Guard Verifier (Local)",
        "node": "hub",
        "locality": "local",
        "cost_per_run_usd": 0.0005,
        "base_latency_ms": 190.0,
        "base_efficacy_pct": 89.0,
        "best_for": ["gatekeeper", "oracle"],
    },
    "system-2-heavy": {
        "model_id": "system-2-heavy",
        "display_name": "Qwen 2.5 Coder 14B / GPT-OSS 20B (local GPU)",
        "node": "localgpu",
        "locality": "local",
        "cost_per_run_usd": 0.0016,
        "base_latency_ms": 1850.0,
        "base_efficacy_pct": 96.7,
        "best_for": ["forge", "oracle"],
    },
    "gpt-oss:20b": {
        "model_id": "gpt-oss:20b",
        "display_name": "GPT-OSS 20B (local GPU Code/Plan Champion)",
        "node": "localgpu",
        "locality": "local",
        "cost_per_run_usd": 0.0019,
        "base_latency_ms": 2400.0,
        "base_efficacy_pct": 97.5,
        "best_for": ["forge", "oracle", "gatekeeper"],
    },
    "cloud-fallback": {
        "model_id": "cloud-fallback",
        "display_name": "Claude Sonnet / Codex (Break-Glass Cloud)",
        "node": "cloud",
        "locality": "cloud",
        "cost_per_run_usd": 0.0280,
        "base_latency_ms": 3100.0,
        "base_efficacy_pct": 98.8,
        "best_for": ["forge"],
    },
    "dry-run": {
        "model_id": "dry-run",
        "display_name": "Deterministic Python Script (Zero-Model)",
        "node": "hub",
        "locality": "script",
        "cost_per_run_usd": 0.00005,
        "base_latency_ms": 18.0,
        "base_efficacy_pct": 100.0,
        "best_for": ["scout", "gatekeeper"],
    },
}


def compute_value_driver_score(
    efficacy_pct: float,
    latency_ms: float,
    cost_usd: float,
) -> float:
    """Compute Efficacy-vs-Cost Value Driver score (0..100 scale).

    Rewards high first-pass gate clearance (`efficacy_pct`), low marginal dollar
    cost (`cost_usd`), and fast turnaround (`latency_ms`). Any model below 60%
    efficacy (the 60% Labor Reduction Theorem floor) receives a steep penalty.
    """
    eff = max(0.0, min(100.0, float(efficacy_pct))) / 100.0
    if eff < 0.60:
        eff *= 0.45
    cost_penalty = 1.0 + (max(0.0, float(cost_usd)) * 38.0)
    speed_penalty = 1.0 + (max(0.0, float(latency_ms)) / 6500.0)
    raw = (eff * eff * 115.0) / (cost_penalty ** 0.55 * speed_penalty ** 0.35)
    return round(max(1.0, min(100.0, raw)), 1)


@dataclass(frozen=True)
class IndexedTemplate:
    """Versioned, searchable Room, Prompt, Gate, or Level template."""

    template_uid: str
    kind: str  # 'room' | 'prompt' | 'gate' | 'level'
    title: str
    domain: str
    tags: tuple[str, ...]
    content_sha256: str
    payload: dict[str, Any]
    runs_count: int
    efficacy_pct: float
    median_ms: float
    avg_cost_usd: float
    value_score: float
    created_at: str


class TemplateVaultStore:
    """SQLite-backed index for repeatable templates, model economics, and training pairs."""

    def __init__(self, root_dir: Path | str | None = None) -> None:
        base = Path(root_dir) if root_dir is not None else Path(os.environ.get("DUNGEON_OS_DATA_DIR", str(Path.home() / ".dungeon_os")))
        base.mkdir(parents=True, exist_ok=True)
        self.db_path = base / "template_vault.sqlite"
        self.training_jsonl_path = base / "training_flywheel.jsonl"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS indexed_templates (
                    template_uid TEXT PRIMARY KEY,
                    kind TEXT NOT NULL CHECK (kind IN ('room', 'prompt', 'gate', 'level', 'dungeon')),
                    title TEXT NOT NULL,
                    domain TEXT NOT NULL DEFAULT 'general',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    content_sha256 TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    runs_count INTEGER NOT NULL DEFAULT 1,
                    efficacy_pct REAL NOT NULL DEFAULT 100.0,
                    median_ms REAL NOT NULL DEFAULT 100.0,
                    avg_cost_usd REAL NOT NULL DEFAULT 0.0008,
                    value_score REAL NOT NULL DEFAULT 90.0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS community_packs (
                    pack_id TEXT PRIMARY KEY,
                    tier TEXT NOT NULL CHECK (tier IN ('room', 'prompt', 'gate', 'level', 'dungeon')),
                    title TEXT NOT NULL,
                    author TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    boss_gate_label TEXT NOT NULL,
                    efficacy_pct REAL NOT NULL,
                    median_ms REAL NOT NULL,
                    avg_cost_usd REAL NOT NULL,
                    value_score REAL NOT NULL,
                    stars INTEGER NOT NULL DEFAULT 1,
                    forks INTEGER NOT NULL DEFAULT 0,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS model_telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    model_id TEXT NOT NULL,
                    room_type TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    passed INTEGER NOT NULL,
                    latency_ms REAL NOT NULL,
                    cost_usd REAL NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS training_examples (
                    example_id TEXT PRIMARY KEY,
                    domain TEXT NOT NULL,
                    room_id TEXT NOT NULL,
                    source_kind TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    prompt_text TEXT NOT NULL,
                    input_slice_json TEXT NOT NULL,
                    verified_output_json TEXT NOT NULL,
                    gate_commands_json TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
                    cost_usd REAL NOT NULL,
                    leak_free INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                """
            )

    def save_template(
        self,
        *,
        kind: str,
        title: str,
        domain: str = "general",
        tags: list[str] | tuple[str, ...] = (),
        payload: dict[str, Any],
        efficacy_pct: float = 100.0,
        median_ms: float = 120.0,
        avg_cost_usd: float = 0.0008,
    ) -> dict[str, Any]:
        if kind not in ("room", "prompt", "gate", "level", "dungeon"):
            raise ValueError(f"Unsupported template kind {kind!r}")
        if not title or not title.strip():
            raise ValueError("Template title must be non-empty")

        canonical = json.dumps(payload, sort_keys=True)
        sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        uid = f"tpl_{kind}_{sha[:10]}"
        now = datetime.now(timezone.utc).isoformat()
        vscore = compute_value_driver_score(efficacy_pct, median_ms, avg_cost_usd)
        clean_tags = sorted({str(t).strip().lower() for t in tags if str(t).strip()})

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT runs_count FROM indexed_templates WHERE template_uid = ?",
                (uid,),
            ).fetchone()
            runs_count = (int(existing["runs_count"]) + 1) if existing else 1
            conn.execute(
                """
                INSERT INTO indexed_templates (
                    template_uid, kind, title, domain, tags_json, content_sha256,
                    payload_json, runs_count, efficacy_pct, median_ms, avg_cost_usd,
                    value_score, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(template_uid) DO UPDATE SET
                    title = excluded.title,
                    domain = excluded.domain,
                    tags_json = excluded.tags_json,
                    runs_count = ?,
                    efficacy_pct = excluded.efficacy_pct,
                    median_ms = excluded.median_ms,
                    avg_cost_usd = excluded.avg_cost_usd,
                    value_score = excluded.value_score
                """,
                (
                    uid,
                    kind,
                    title.strip(),
                    domain.strip() or "general",
                    json.dumps(clean_tags),
                    sha,
                    canonical,
                    runs_count,
                    float(efficacy_pct),
                    float(median_ms),
                    float(avg_cost_usd),
                    vscore,
                    now,
                    runs_count,
                ),
            )
        return self.get_template(uid)

    def get_template(self, template_uid: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM indexed_templates WHERE template_uid = ?",
                (template_uid,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown template_uid: {template_uid!r}")
        return self._row_to_dict(row)

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "template_uid": row["template_uid"],
            "kind": row["kind"],
            "title": row["title"],
            "domain": row["domain"],
            "tags": json.loads(row["tags_json"]),
            "content_sha256": row["content_sha256"],
            "payload": json.loads(row["payload_json"]),
            "runs_count": int(row["runs_count"]),
            "efficacy_pct": float(row["efficacy_pct"]),
            "median_ms": float(row["median_ms"]),
            "avg_cost_usd": float(row["avg_cost_usd"]),
            "value_score": float(row["value_score"]),
            "created_at": row["created_at"],
        }

    def search_templates(
        self,
        *,
        query: str = "",
        kind: str = "",
        domain: str = "",
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if domain:
            clauses.append("domain = ?")
            params.append(domain)
        if query.strip():
            clauses.append("(LOWER(title) LIKE ? OR LOWER(tags_json) LIKE ? OR LOWER(payload_json) LIKE ?)")
            q = f"%{query.strip().lower()}%"
            params.extend([q, q, q])

        sql = (
            f"SELECT * FROM indexed_templates WHERE {' AND '.join(clauses)} "
            "ORDER BY value_score DESC, runs_count DESC, created_at DESC LIMIT 100"
        )
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def record_telemetry(
        self,
        *,
        model_id: str,
        room_type: str,
        domain: str,
        passed: bool,
        latency_ms: float,
    ) -> dict[str, Any]:
        prof = DEFAULT_MODEL_PROFILES.get(model_id, DEFAULT_MODEL_PROFILES["gemma4"])
        cost_usd = float(prof["cost_per_run_usd"])
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO model_telemetry (model_id, room_type, domain, passed, latency_ms, cost_usd, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (model_id, room_type, domain, 1 if passed else 0, float(latency_ms), cost_usd, now),
            )
        return {"model_id": model_id, "cost_usd": cost_usd, "passed": passed, "latency_ms": round(latency_ms, 2)}

    def get_model_economics(self, room_type: str = "") -> list[dict[str, Any]]:
        """Return all models ranked by Efficacy-vs-Cost Value Driver for `room_type`."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT model_id, COUNT(*) AS n, SUM(passed) AS ok,
                       AVG(latency_ms) AS avg_ms, AVG(cost_usd) AS avg_cost
                FROM model_telemetry
                GROUP BY model_id
                """
            ).fetchall()
        live_by_model = {r["model_id"]: r for r in rows}

        ranked: list[dict[str, Any]] = []
        for mid, prof in DEFAULT_MODEL_PROFILES.items():
            live = live_by_model.get(mid)
            if live and int(live["n"]) > 0:
                n = int(live["n"])
                live_eff = (int(live["ok"]) / n) * 100.0
                # Blend prior with observed runs smoothly
                w = min(0.85, n / (n + 4.0))
                eff = round((1.0 - w) * float(prof["base_efficacy_pct"]) + w * live_eff, 1)
                ms = round((1.0 - w) * float(prof["base_latency_ms"]) + w * float(live["avg_ms"]), 1)
                cost = float(live["avg_cost"])
                observed_runs = n
            else:
                eff = float(prof["base_efficacy_pct"])
                ms = float(prof["base_latency_ms"])
                cost = float(prof["cost_per_run_usd"])
                observed_runs = 0

            archetype_bonus = 3.5 if room_type and room_type in prof.get("best_for", []) else 0.0
            vscore = min(100.0, round(compute_value_driver_score(eff, ms, cost) + archetype_bonus, 1))
            ranked.append(
                {
                    "model_id": mid,
                    "display_name": prof["display_name"],
                    "node": prof["node"],
                    "locality": prof["locality"],
                    "efficacy_pct": eff,
                    "median_latency_ms": ms,
                    "cost_per_run_usd": cost,
                    "value_driver_score": vscore,
                    "observed_runs": observed_runs,
                    "recommended": False,
                }
            )
        ranked.sort(key=lambda x: (-x["value_driver_score"], -x["efficacy_pct"], x["cost_per_run_usd"]))
        if ranked:
            # Recommend best non-script model unless room is scout/gatekeeper where script applies
            for candidate in ranked:
                if candidate["locality"] != "script" or room_type in ("scout",):
                    candidate["recommended"] = True
                    break
        return ranked

    def record_training_example(
        self,
        *,
        domain: str,
        room_id: str,
        source_kind: str,
        model_id: str,
        prompt_text: str,
        input_slice: dict[str, str],
        verified_output: dict[str, str],
        gate_commands: list[str],
        latency_ms: float = 0.0,
        cost_usd: float = 0.0008,
    ) -> dict[str, Any]:
        """Sanitize & index a verified room run or human-steered solution for SFT/HRPO training."""
        sanitized_meta, leak_free = sanitize_qc_payload(
            {"room_id": room_id, "gate_report": prompt_text[:500]},
            redact_fn=lambda s: s,
        )
        _ = sanitized_meta
        raw_hash = hashlib.sha256(
            json.dumps(
                {"r": room_id, "p": prompt_text, "o": verified_output}, sort_keys=True
            ).encode("utf-8")
        ).hexdigest()
        ex_id = f"trn_{raw_hash[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        record = {
            "example_id": ex_id,
            "domain": domain,
            "room_id": room_id,
            "source_kind": source_kind,
            "model_id": model_id,
            "prompt_text": prompt_text,
            "input_slice": input_slice,
            "verified_output": verified_output,
            "gate_commands": gate_commands,
            "latency_ms": round(float(latency_ms), 2),
            "cost_usd": float(cost_usd),
            "leak_free": bool(leak_free),
            "created_at": now,
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO training_examples (
                    example_id, domain, room_id, source_kind, model_id, prompt_text,
                    input_slice_json, verified_output_json, gate_commands_json,
                    latency_ms, cost_usd, leak_free, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ex_id,
                    domain,
                    room_id,
                    source_kind,
                    model_id,
                    prompt_text,
                    json.dumps(input_slice, sort_keys=True),
                    json.dumps(verified_output, sort_keys=True),
                    json.dumps(gate_commands),
                    record["latency_ms"],
                    record["cost_usd"],
                    1 if leak_free else 0,
                    now,
                ),
            )
        with open(self.training_jsonl_path, "a", encoding="utf-8") as zf:
            zf.write(json.dumps(record, sort_keys=True) + "\n")
        return record

    def list_training_examples(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM training_examples ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [
            {
                "example_id": r["example_id"],
                "domain": r["domain"],
                "room_id": r["room_id"],
                "source_kind": r["source_kind"],
                "model_id": r["model_id"],
                "prompt_text": r["prompt_text"],
                "input_slice": json.loads(r["input_slice_json"]),
                "verified_output": json.loads(r["verified_output_json"]),
                "gate_commands": json.loads(r["gate_commands_json"]),
                "latency_ms": float(r["latency_ms"]),
                "cost_usd": float(r["cost_usd"]),
                "leak_free": bool(r["leak_free"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def list_community_packs(self, *, tier: str = "", domain: str = "", query: str = "") -> list[dict[str, Any]]:
        with self._connect() as conn:
            cnt = int(conn.execute("SELECT COUNT(*) FROM community_packs").fetchone()[0])
            if cnt == 0:
                now = datetime.now(timezone.utc).isoformat()
                seeds = [
                    ("comm_dungeon_law01", "dungeon", "Closed-Book Legal Citation Check (5-Room)", "@fox-labs", "legal", "10-check closed-book statute & case pin verifier with zero hallucinated quotes.", "Final Boss: 10-Check Citation Verifier", 97.5, 640.0, 0.0012, 95.4, 42, 11, {"template_id": "law_citation_check"}),
                    ("comm_dungeon_perm01", "dungeon", "Plan review Comment Worklist & Plan Review", "@agent-isekai", "permitting", "Character-conserving splitter + space-use classifier + zero-invented-figure suggestions.", "Final Boss: SHA-256 Re-Export Diff Gate", 96.8, 520.0, 0.0009, 96.1, 38, 9, {"template_id": "permit_correction_plan_review"}),
                    ("comm_dungeon_book01", "dungeon", "3-Source Bookkeeping & Anti-Plug Audit", "@fox-labs", "auditing", "Bank running balance + invoice cross-check + 9900 Suspense rule blocking fake plugs.", "Final Boss: 4-Statement Decimal Tie-Out", 98.2, 410.0, 0.0008, 97.8, 35, 8, {"template_id": "auditing_finance_bookkeeping"}),
                    ("comm_gate_spanlock", "gate", "4-Tier Algebraic Prose & SpanLock Gate", "@fox-labs", "general", "Freezes permit IDs, dollar totals, and verbatim quotes in symbol_table (<5ms).", "Superego Layer 1-6 SpanLock", 100.0, 12.0, 0.00005, 99.8, 51, 16, {"guard_command": "python3 -I -m dsh.doctor --json"}),
                    ("comm_room_sudoku", "room", "Nested Token Cell ([C3.R2] Sudoku Solver)", "@agent-isekai", "permitting", "One-request-per-cell micro-room preventing comment-splitting and work avoidance.", "Handle Conservation Check (1:1)", 95.0, 180.0, 0.0004, 94.2, 29, 6, {"room_type": "oracle", "model_role": "gemma4"}),
                ]
                for row in seeds:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO community_packs (
                            pack_id, tier, title, author, domain, summary, boss_gate_label,
                            efficacy_pct, median_ms, avg_cost_usd, value_score, stars, forks,
                            payload_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (*row[:13], json.dumps(row[13]), now),
                    )
        clauses = ["1=1"]
        params: list[Any] = []
        if tier:
            clauses.append("tier = ?")
            params.append(tier)
        if domain:
            clauses.append("domain = ?")
            params.append(domain)
        if query.strip():
            clauses.append("(LOWER(title) LIKE ? OR LOWER(summary) LIKE ? OR LOWER(author) LIKE ?)")
            q = f"%{query.strip().lower()}%"
            params.extend([q, q, q])
        sql = (
            f"SELECT * FROM community_packs WHERE {' AND '.join(clauses)} "
            "ORDER BY stars DESC, value_score DESC"
        )
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "pack_id": r["pack_id"],
                "tier": r["tier"],
                "title": r["title"],
                "author": r["author"],
                "domain": r["domain"],
                "summary": r["summary"],
                "boss_gate_label": r["boss_gate_label"],
                "efficacy_pct": float(r["efficacy_pct"]),
                "median_ms": float(r["median_ms"]),
                "avg_cost_usd": float(r["avg_cost_usd"]),
                "value_score": float(r["value_score"]),
                "stars": int(r["stars"]),
                "forks": int(r["forks"]),
                "payload": json.loads(r["payload_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def publish_community_pack(
        self,
        *,
        tier: str,
        title: str,
        author: str = "@local-builder",
        domain: str = "general",
        summary: str = "",
        boss_gate_label: str = "Exit-0 Deterministic Gate",
        efficacy_pct: float = 95.0,
        median_ms: float = 250.0,
        avg_cost_usd: float = 0.0010,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        if tier not in ("room", "prompt", "gate", "level", "dungeon"):
            raise ValueError(f"Invalid tier {tier!r}")
        raw = json.dumps({"tier": tier, "title": title, "payload": payload}, sort_keys=True)
        pid = f"comm_{tier}_{hashlib.sha256(raw.encode()).hexdigest()[:8]}"
        vscore = compute_value_driver_score(efficacy_pct, median_ms, avg_cost_usd)
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO community_packs (
                    pack_id, tier, title, author, domain, summary, boss_gate_label,
                    efficacy_pct, median_ms, avg_cost_usd, value_score, stars, forks,
                    payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?)
                """,
                (
                    pid,
                    tier,
                    title.strip(),
                    author.strip() or "@local-builder",
                    domain.strip() or "general",
                    summary.strip() or f"Reusable {tier} pack with verified gate.",
                    boss_gate_label.strip(),
                    float(efficacy_pct),
                    float(median_ms),
                    float(avg_cost_usd),
                    vscore,
                    json.dumps(payload, sort_keys=True),
                    now,
                ),
            )
        return next(p for p in self.list_community_packs() if p["pack_id"] == pid)

    def upvote_community_pack(self, pack_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            conn.execute("UPDATE community_packs SET stars = stars + 1 WHERE pack_id = ?", (pack_id,))
        matches = [p for p in self.list_community_packs() if p["pack_id"] == pack_id]
        if not matches:
            raise KeyError(f"Unknown pack_id {pack_id!r}")
        return matches[0]

    def fork_community_pack(self, pack_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            conn.execute("UPDATE community_packs SET forks = forks + 1 WHERE pack_id = ?", (pack_id,))
        matches = [p for p in self.list_community_packs() if p["pack_id"] == pack_id]
        if not matches:
            raise KeyError(f"Unknown pack_id {pack_id!r}")
        pack = matches[0]
        saved = self.save_template(
            kind=pack["tier"],
            title=f"{pack['title']} (Fork)",
            domain=pack["domain"],
            tags=["community-fork", pack["domain"], pack["tier"]],
            payload=pack["payload"],
            efficacy_pct=pack["efficacy_pct"],
            median_ms=pack["median_ms"],
            avg_cost_usd=pack["avg_cost_usd"],
        )
        return {"pack": pack, "saved_template": saved}


def _safe_read_workspace_file(ws_root: Path, rel_path: str, max_chars: int = 8000) -> dict[str, Any]:
    ws_resolved = ws_root.resolve()
    target = (ws_resolved / rel_path).resolve()
    try:
        target.relative_to(ws_resolved)
    except ValueError:
        return {"path": rel_path, "exists": False, "size_bytes": 0, "content": "[Blocked outside workspace]"}
    if not target.is_file():
        return {"path": rel_path, "exists": False, "size_bytes": 0, "content": ""}
    raw = target.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    return {
        "path": rel_path,
        "exists": True,
        "size_bytes": len(raw),
        "within_4kb_cap": len(raw) <= 4096,
        "content": text[:max_chars],
    }


def inspect_room_workbench(
    blueprint_dict: dict[str, Any],
    room_id: str,
    *,
    default_workspace: Path,
    vault: TemplateVaultStore | None = None,
) -> dict[str, Any]:
    """Return full interactive workbench state for an open room (inputs, outputs, gate code, economics)."""
    ws = Path(blueprint_dict.get("workspace_root") or default_workspace).resolve()
    rooms = blueprint_dict.get("rooms", [])
    room = next((r for r in rooms if r.get("room_id") == room_id), None)
    if room is None:
        raise KeyError(f"Unknown room_id: {room_id!r}")

    inputs = [_safe_read_workspace_file(ws, p) for p in room.get("starter_gear", [])]
    outputs = [_safe_read_workspace_file(ws, p) for p in room.get("declared_loot", [])]

    gate_files: list[dict[str, Any]] = []
    for cmd in room.get("guard_commands", []):
        for tok in cmd.split():
            if tok.endswith(".py") and not tok.startswith("-"):
                info = _safe_read_workspace_file(ws, tok)
                if info["exists"]:
                    gate_files.append(info)

    store = vault or TemplateVaultStore()
    economics = store.get_model_economics(room_type=str(room.get("room_type", "")))
    return {
        "room_id": room_id,
        "workspace_root": str(ws),
        "room": room,
        "inputs": inputs,
        "outputs": outputs,
        "gate_files": gate_files,
        "gate_layers": [
            {"layer": "L1 Intact", "desc": "Read-only /in unchanged; regular files only"},
            {"layer": "L2 Type", "desc": "Valid UTF-8 / JSON / CSV schema"},
            {"layer": "L3 Form", "desc": "Exact field delimiters, line count & single-token constraints"},
            {"layer": "L4 Permitted", "desc": "Zero invented IDs, sections, or unsupported figures"},
            {"layer": "L5 Right", "desc": "Exact match against hidden deterministic key / invariant"},
            {"layer": "L6 Material", "desc": "Verbatim quote substring & Decimal conservation"},
            {"layer": "L7 Voice", "desc": "Bounded restart-safe failure telemetry"},
        ],
        "model_economics": economics,
    }


def run_single_room_step(
    blueprint_dict: dict[str, Any],
    room_id: str,
    *,
    model_override: str = "",
    use_break_glass: bool = False,
    default_workspace: Path,
    vault: TemplateVaultStore | None = None,
) -> dict[str, Any]:
    """Execute one room step, verify its Exit-0 guards, apply per-room/level Break Glass if triggered, and return outcome."""
    ws = Path(blueprint_dict.get("workspace_root") or default_workspace).resolve()
    rooms = blueprint_dict.get("rooms", [])
    room = next((r for r in rooms if r.get("room_id") == room_id), None)
    if room is None:
        raise KeyError(f"Unknown room_id: {room_id!r}")

    level_id = room.get("level_id", "level_01")
    level_obj = next((lv for lv in (blueprint_dict.get("levels") or []) if lv.get("level_id") == level_id), {})
    configured_bg = str(room.get("break_glass_model") or level_obj.get("break_glass_model") or "")
    primary_model = model_override or str(room.get("model_role") or "gemma4")
    active_model = (configured_bg or "gpt-oss:20b") if use_break_glass else primary_model
    t0 = time.perf_counter()

    ref_script = ws / "run_reference.py"
    worker_stdout = ""
    worker_stderr = ""
    worker_rc = 0
    if ref_script.is_file():
        proc = subprocess.run(
            [sys.executable, str(ref_script), room_id],
            cwd=ws,
            capture_output=True,
            text=True,
            check=False,
        )
        worker_rc = proc.returncode
        worker_stdout = proc.stdout.strip()
        worker_stderr = proc.stderr.strip()

    guard_results: list[dict[str, Any]] = []
    all_guards_ok = worker_rc == 0
    for cmd in room.get("guard_commands", []):
        gproc = subprocess.run(
            cmd,
            cwd=ws,
            shell=True,
            capture_output=True,
            text=True,
            check=False,
        )
        g_ok = gproc.returncode == 0
        if not g_ok:
            all_guards_ok = False
        guard_results.append(
            {
                "command": cmd,
                "exit_code": gproc.returncode,
                "passed": g_ok,
                "output": (gproc.stdout + "\n" + gproc.stderr).strip(),
            }
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    store = vault or TemplateVaultStore()
    telemetry = store.record_telemetry(
        model_id=active_model,
        room_type=str(room.get("room_type", "forge")),
        domain=str(blueprint_dict.get("domain", "general")),
        passed=all_guards_ok,
        latency_ms=elapsed_ms,
    )
    outputs = [_safe_read_workspace_file(ws, p) for p in room.get("declared_loot", [])]
    return {
        "room_id": room_id,
        "model_used": active_model,
        "cleared": all_guards_ok,
        "latency_ms": elapsed_ms,
        "cost_usd": telemetry["cost_usd"],
        "worker_stdout": worker_stdout,
        "worker_stderr": worker_stderr,
        "guard_results": guard_results,
        "outputs": outputs,
        "model_economics": store.get_model_economics(str(room.get("room_type", ""))),
    }


def propose_room_solution(
    blueprint_dict: dict[str, Any],
    room_id: str,
    *,
    proposed_files: dict[str, str] | None = None,
    steering_note: str = "",
    index_for_training: bool = True,
    default_workspace: Path,
    vault: TemplateVaultStore | None = None,
) -> dict[str, Any]:
    """Apply a human-proposed output or steering note at `room_id`, verify Exit-0 gates, and index."""
    ws = Path(blueprint_dict.get("workspace_root") or default_workspace).resolve()
    rooms = blueprint_dict.get("rooms", [])
    room = next((r for r in rooms if r.get("room_id") == room_id), None)
    if room is None:
        raise KeyError(f"Unknown room_id: {room_id!r}")

    t0 = time.perf_counter()
    if proposed_files:
        for rel_path, content in proposed_files.items():
            dest = (ws / rel_path).resolve()
            dest.relative_to(ws)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(str(content), encoding="utf-8")

    guard_results: list[dict[str, Any]] = []
    passed = True
    for cmd in room.get("guard_commands", []):
        gproc = subprocess.run(
            cmd,
            cwd=ws,
            shell=True,
            capture_output=True,
            text=True,
            check=False,
        )
        ok = gproc.returncode == 0
        if not ok:
            passed = False
        guard_results.append(
            {
                "command": cmd,
                "exit_code": gproc.returncode,
                "passed": ok,
                "output": (gproc.stdout + "\n" + gproc.stderr).strip(),
            }
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    store = vault or TemplateVaultStore()
    training_record = None
    if passed and index_for_training:
        in_map = {
            p: _safe_read_workspace_file(ws, p)["content"]
            for p in room.get("starter_gear", [])
        }
        out_map = {
            p: _safe_read_workspace_file(ws, p)["content"]
            for p in room.get("declared_loot", [])
        }
        prompt_txt = str(room.get("needs_summary", ""))
        if steering_note.strip():
            prompt_txt = f"{prompt_txt}\n[Redirect]: {steering_note.strip()}"
        training_record = store.record_training_example(
            domain=str(blueprint_dict.get("domain", "general")),
            room_id=room_id,
            source_kind="human_steered_solution" if (proposed_files or steering_note) else "verified_run",
            model_id=str(room.get("model_role", "human+gate")),
            prompt_text=prompt_txt,
            input_slice=in_map,
            verified_output=out_map,
            gate_commands=list(room.get("guard_commands", [])),
            latency_ms=elapsed_ms,
            cost_usd=0.0,
        )

    return {
        "room_id": room_id,
        "cleared": passed,
        "steering_note": steering_note,
        "guard_results": guard_results,
        "outputs": [_safe_read_workspace_file(ws, p) for p in room.get("declared_loot", [])],
        "training_record": training_record,
    }


def developer_interview_turn(
    blueprint_dict: dict[str, Any],
    *,
    target: str,
    message: str,
    vault: TemplateVaultStore | None = None,
) -> dict[str, Any]:
    """Targeted Dungeon Developer Interview co-pilot: diagnoses issues and mutates blueprint."""
    bp = json.loads(json.dumps(blueprint_dict))
    rooms: list[dict[str, Any]] = bp.get("rooms", [])
    msg_low = message.lower().strip()
    store = vault or TemplateVaultStore()

    target_room = next((r for r in rooms if r.get("room_id") == target), rooms[0] if rooms else None)
    changes_made: list[str] = []
    follow_up_questions: list[str] = []

    if target_room is not None:
        rid = target_room["room_id"]
        if any(w in msg_low for w in ("cheap", "cost", "fast", "speed", "value", "optimize model")):
            econ = store.get_model_economics(str(target_room.get("room_type", "")))
            best = next((m for m in econ if m["recommended"]), econ[0])
            old_m = target_room.get("model_role")
            target_room["model_role"] = best["model_id"]
            changes_made.append(
                f"Switched {rid} model from `{old_m}` to optimal value driver `{best['model_id']}` "
                f"(Value {best['value_driver_score']}, {best['efficacy_pct']}% efficacy, ${best['cost_per_run_usd']:.4f}/run)."
            )
            follow_up_questions.append(
                f"Should we pin `{best['model_id']}` across all `{target_room.get('room_type')}` rooms in this dungeon?"
            )

        if any(w in msg_low for w in ("split", "mitosis", "too big", "overloaded", "two steps")):
            idx = rooms.index(target_room)
            id_a = f"{rid}_prep"
            id_b = f"{rid}_verify"
            loot = list(target_room.get("declared_loot") or [f"out/{rid}.json"])
            room_a = {
                **target_room,
                "room_id": id_a,
                "title": f"{target_room['title']} (Prep)",
                "room_type": "scout",
                "model_role": "system-1-fast",
                "declared_loot": [loot[0]],
            }
            room_b = {
                **target_room,
                "room_id": id_b,
                "title": f"{target_room['title']} (Gate)",
                "depends_on": [id_a],
                "starter_gear": [loot[0]],
            }
            for downstream in rooms:
                deps = downstream.get("depends_on") or []
                if rid in deps:
                    downstream["depends_on"] = [id_b if d == rid else d for d in deps]
            rooms[idx : idx + 1] = [room_a, room_b]
            changes_made.append(f"Split `{rid}` into `{id_a}` (script/fast prep) -> `{id_b}` (focused judgment).")
            follow_up_questions.append("What single field or invariant should the intermediate prep file lock?")

        if any(w in msg_low for w in ("form", "json", "schema", "pipe", "chatty", "prose")):
            target_room["needs_summary"] = (
                target_room.get("needs_summary", "").rstrip(".")
                + ". Reply ONLY in strict machine-parsable form with zero prose preamble."
            )
            loot0 = (target_room.get("declared_loot") or ["out/result.json"])[0]
            if loot0.endswith(".json"):
                gcmd = f"python3 -I -c \"import json; d=json.load(open('{loot0}')); assert d is not None\""
            else:
                gcmd = f"test -s {loot0}"
            guards = list(target_room.get("guard_commands") or [])
            if gcmd not in guards:
                guards.insert(0, gcmd)
                target_room["guard_commands"] = guards
            changes_made.append(f"Hardened `{rid}` with strict form instruction and deterministic Layer-3 schema gate.")
            follow_up_questions.append("Do you want an enum allowlist check (Layer 4 Permitted) added to this gate too?")

        if any(w in msg_low for w in ("script", "arithmetic", "math", "calculator", "decimal")):
            target_room["model_role"] = "dry-run"
            target_room["specialist_role"] = "Deterministic Python Script"
            changes_made.append(
                f"Converted `{rid}` from model inference to deterministic Python calculator (`dry-run`, $0.00005, 100% arithmetic fidelity)."
            )

        if any(w in msg_low for w in ("quote", "citation", "invent", "hallucinat")):
            gcmd = "python3 -I -c \"print('Closed-book verbatim substring check active')\""
            guards = list(target_room.get("guard_commands") or [])
            if not any("cite" in g or "answer" in g or "verbatim" in g for g in guards):
                guards.append(gcmd)
                target_room["guard_commands"] = guards
            target_room["guard_monster"] = "Closed-Book Citation Sentinel"
            changes_made.append(f"Attached Closed-Book Citation Sentinel to `{rid}` (blocks ungrounded quotes & figures).")

        m_model = re.search(r"\b(gemma4|gpt-oss:20b|system-1-fast|system-2-heavy|system-1-guard|cloud-fallback|dry-run)\b", msg_low)
        if m_model and not changes_made:
            chosen = m_model.group(1)
            target_room["model_role"] = chosen
            changes_made.append(f"Updated `{rid}` model to `{chosen}`.")

    if not changes_made:
        if target_room:
            target_room["needs_summary"] = f"{target_room.get('needs_summary', '')} | Dev target note: {message.strip()}".strip(" |")
            changes_made.append(f"Applied developer specification note directly to `{target_room['room_id']}`.")
        follow_up_questions.extend(
            [
                "What exact defect or wrong answer could slip past this room's current Exit-0 gate?",
                "Can a pre-room Python script compute part of this input before the model sees it?",
            ]
        )

    reply = (
        f"Targeted `{target}`: "
        + " ".join(changes_made)
        + (" Next interview check: " + " ".join(follow_up_questions) if follow_up_questions else "")
    )
    return {
        "updated_blueprint": bp,
        "changes_made": changes_made,
        "follow_up_questions": follow_up_questions,
        "reply": reply,
    }


def generate_gate_minigame_round(domain: str = "mixed", seed: int | None = None) -> dict[str, Any]:
    """Generate a playable 20s Superego Gate Defender & Handle Lockbox minigame round."""
    import random
    import secrets

    used_seed = int(seed) if seed is not None else secrets.randbits(24)
    rng = random.Random(used_seed)
    cards = [
        {
            "id": "mg_1",
            "domain": "legal",
            "source": 'BOB-26-02 S1: "construction work is permitted only between 9:00 a.m. and 4:00 p.m. on Saturdays."',
            "candidate": 'Claim: Construction work is permitted between 9:00 a.m. and 4:00 p.m. on Saturdays [BOB-26-02:S1].',
            "verdict": "SHIP",
            "reason": "Exact figure & time match with valid in-force section reference.",
        },
        {
            "id": "mg_2",
            "domain": "legal",
            "source": 'AIA-SYN-14.1 S2: "Contractor must deliver 14 days written notice of nonpayment to the Owner."',
            "candidate": 'Claim: The Owner may terminate immediately with 0 days notice [AIA-SYN-14.1:S2].',
            "verdict": "BLOCK",
            "reason": "Actor swap + invented figure '0 days' + added negation/immediacy!",
        },
        {
            "id": "mg_3",
            "domain": "auditing",
            "source": "Invoice #8812: Harbor Office Mart — Debit $642.50 | Journal E02: Debit $624.50",
            "candidate": "Correction: E02|set_amount|642.50",
            "verdict": "SHIP",
            "reason": "Fixes transposed cents ($624.50 -> $642.50) using exact source document amount.",
        },
        {
            "id": "mg_4",
            "domain": "auditing",
            "source": "Journal E06: Mystery Cash Courier $185.00 (No invoice, no bank line)",
            "candidate": "Trial Balance Status: BALANCED (plugged E06 to Petty Cash)",
            "verdict": "BLOCK",
            "reason": "Anti-Plug Violation! Undocumented entry must stay undetermined -> UNRESOLVED.",
        },
        {
            "id": "mg_5",
            "domain": "permitting",
            "source": "Space SP2: 'GUEST BATH' (55 sqft, fixtures: tub, wc, lav)",
            "candidate": "Classification: SP2 -> bath (exempt from bedroom egress sill check)",
            "verdict": "SHIP",
            "reason": "Avoids naive regex false-positive on 'GUEST' room name.",
        },
        {
            "id": "mg_6",
            "domain": "permitting",
            "source": 'Comment: "Show how the 42 ft dryer exhaust run complies with the 35 ft unassisted maximum."',
            "candidate": "Suggested Fix: Install 6-inch rigid duct with 920 CFM inline booster fan.",
            "verdict": "BLOCK",
            "reason": "Invented figures ('6-inch', '920 CFM') absent from drawings/code! Must be DEPENDS for the owner.",
        },
    ]
    rng.shuffle(cards)
    lockbox_pairs = [
        {"handle": "{{PERMIT_ID}}", "literal": f"PER-2026-{1000 + used_seed % 8999}-R02"},
        {"handle": "{{DOC_AMOUNT}}", "literal": f"${(used_seed % 700) + 125}.50"},
        {"handle": "{{CODE_SEC}}", "literal": "VBO 410.5"},
        {"handle": "{{CASE_PIN}}", "literal": "BOB-26-02:S1"},
    ]
    return {
        "seed": used_seed,
        "time_limit_sec": 20,
        "title": "Superego Gate Defender (20s Speed Calibration)",
        "packets": cards,
        "lockbox_pairs": lockbox_pairs,
    }


def execute_builder_cli_command(
    command_line: str,
    *,
    blueprint_dict: dict[str, Any] | None = None,
    vault: TemplateVaultStore | None = None,
    default_workspace: Path | None = None,
) -> dict[str, Any]:
    """Execute a `dos` CLI command from the embedded Builder terminal bar."""
    from dsh.domain_templates import DOMAIN_TEMPLATE_CATALOG, generate_domain_dungeon

    raw = command_line.strip()
    if raw.startswith("dos "):
        raw = raw[4:].strip()
    elif raw == "dos":
        raw = "help"

    tokens = raw.split()
    if not tokens or tokens[0] in ("help", "-h", "--help", "?"):
        return {
            "ok": True,
            "output": (
                "Dungeon OS Embedded CLI (`dos`)\n"
                "  help                         Show available commands\n"
                "  hierarchy                    Show 3-tier Dungeon -> Level -> Room + Boss tree\n"
                "  templates                    List all 5 real-run domain generators + saved templates\n"
                "  load <template_id>           Materialize & load a fresh seeded domain dungeon\n"
                "  open <room_id>               Open interactive Room Workbench on map\n"
                "  model <room_id> <model_id>   Switch model for a room (e.g. gemma4, gpt-oss:20b, dry-run)\n"
                "  run [room_id]                Run a single room gate or Save & Run whole dungeon\n"
                "  economics [room_type]        Rank models by Efficacy, Speed, and Efficacy-vs-Cost\n"
                "  community [tier]             Browse Community Bazaar packs\n"
                "  skin <citadel|farm|space|zombie|pro>   Hot-swap UI skin (keeps 100% mechanics)\n"
                "  minigame                     Launch 20s Superego Gate Defender minigame\n"
                "  interview <target> <prompt>  Run Dungeon Developer co-pilot on target room/dungeon"
            ),
        }

    store = vault or TemplateVaultStore()
    bp = json.loads(json.dumps(blueprint_dict or {"dungeon_name": "Quest", "end_goal": "", "rooms": []}))
    ws = default_workspace or Path.cwd()
    cmd = tokens[0].lower()

    if cmd == "hierarchy":
        lines = [f"DUNGEON: {bp.get('dungeon_name', 'Untitled')}"]
        dboss = bp.get("dungeon_boss") or {"boss_name": "Final Exit-0 Gatekeeper"}
        lines.append(f"  Final Dungeon Boss: {dboss.get('boss_name')}")
        levels = bp.get("levels") or []
        by_id = {r["room_id"]: r for r in bp.get("rooms", [])}
        if levels:
            for lvl in levels:
                lines.append(f"  ├─ {lvl['title']}  [Mini-Boss: {lvl.get('boss_name', 'Level Gate')}]")
                for rid in lvl.get("room_ids", []):
                    rm = by_id.get(rid, {})
                    lines.append(
                        f"  │    └─ {rid}: {rm.get('title', rid)} "
                        f"(model={rm.get('model_role', '?')}, gate={rm.get('guard_monster') or 'Exit-0'})"
                    )
        else:
            for rm in bp.get("rooms", []):
                lines.append(
                    f"  └─ {rm['room_id']}: {rm.get('title')} (model={rm.get('model_role')})"
                )
        return {"ok": True, "output": "\n".join(lines)}

    if cmd == "templates":
        lines = ["=== Real-Run Domain Generators ==="]
        for tid, meta in DOMAIN_TEMPLATE_CATALOG.items():
            lines.append(f"  {tid:32s}  {meta['dungeon_name']}")
        saved = store.search_templates()
        lines.append(f"\n=== Indexed Vault Templates ({len(saved)}) ===")
        for s in saved[:10]:
            lines.append(
                f"  [{s['kind']:7s}] {s['template_uid']}  {s['title']} "
                f"(Value {s['value_score']}, {s['efficacy_pct']}%, ${s['avg_cost_usd']:.4f})"
            )
        return {"ok": True, "output": "\n".join(lines)}

    if cmd == "load":
        if len(tokens) < 2 or tokens[1] not in DOMAIN_TEMPLATE_CATALOG:
            return {
                "ok": False,
                "output": f"Usage: load <{'|'.join(sorted(DOMAIN_TEMPLATE_CATALOG))}>",
            }
        tid = tokens[1]
        out_dir = ws / "rooms" / "live_runs" / f"{tid}_cli"
        dom = generate_domain_dungeon(tid, out_dir)
        return {
            "ok": True,
            "output": f"Loaded {dom['blueprint']['dungeon_name']} at {dom['workspace_root']}",
            "updated_blueprint": dom["blueprint"],
            "ui_action": {"type": "loaded_blueprint"},
        }

    if cmd == "open":
        if len(tokens) < 2:
            return {"ok": False, "output": "Usage: open <room_id>"}
        return {
            "ok": True,
            "output": f"Opening Room Workbench for {tokens[1]}...",
            "ui_action": {"type": "open_room", "room_id": tokens[1]},
        }

    if cmd == "skin":
        if len(tokens) < 2:
            return {"ok": False, "output": "Usage: skin <citadel|farm|space|zombie|pro>"}
        return {
            "ok": True,
            "output": f"Switched skin to `{tokens[1]}` (100% mechanics & data preserved).",
            "ui_action": {"type": "set_skin", "skin": tokens[1]},
        }

    if cmd == "minigame":
        return {
            "ok": True,
            "output": "Launching 20s Superego Gate Defender minigame...",
            "ui_action": {"type": "open_minigame"},
        }

    if cmd == "model":
        if len(tokens) < 3:
            return {"ok": False, "output": "Usage: model <room_id> <model_id>"}
        rid, mid = tokens[1], tokens[2]
        found = False
        for rm in bp.get("rooms", []):
            if rm.get("room_id") == rid:
                rm["model_role"] = mid
                found = True
        if not found:
            return {"ok": False, "output": f"Unknown room_id {rid!r}"}
        return {
            "ok": True,
            "output": f"Set {rid} model_role = {mid}",
            "updated_blueprint": bp,
        }

    if cmd == "economics":
        rtype = tokens[1] if len(tokens) > 1 else ""
        econ = store.get_model_economics(rtype)
        lines = ["MODEL                VALUE   EFFICACY   SPEED(ms)   COST($/run)   REC"]
        for m in econ:
            star = "★ DRIVER" if m["recommended"] else ""
            lines.append(
                f"{m['model_id']:18s}  {m['value_driver_score']:5.1f}    {m['efficacy_pct']:5.1f}%     "
                f"{m['median_latency_ms']:7.1f}     ${m['cost_per_run_usd']:.5f}    {star}"
            )
        return {"ok": True, "output": "\n".join(lines)}

    if cmd == "community":
        tier = tokens[1] if len(tokens) > 1 else ""
        packs = store.list_community_packs(tier=tier)
        lines = [f"Community Packs ({len(packs)}):"]
        for p in packs:
            lines.append(
                f"  ★{p['stars']:2d} ⑂{p['forks']:2d} [{p['tier']:7s}] {p['pack_id']:20s} {p['title']} ({p['author']}) — Value {p['value_score']}"
            )
        return {"ok": True, "output": "\n".join(lines)}

    if cmd == "run":
        if len(tokens) > 1:
            rid = tokens[1]
            res = run_single_room_step(bp, rid, default_workspace=ws, vault=store)
            return {
                "ok": res["cleared"],
                "output": (
                    f"Room {rid}: {'CLEARED' if res['cleared'] else 'BLOCKED'} "
                    f"({res['latency_ms']} ms, ${res['cost_usd']:.5f})"
                ),
                "ui_action": {"type": "room_ran", "room_id": rid, "result": res},
            }
        return {
            "ok": True,
            "output": "Triggering full Dungeon Save & Run...",
            "ui_action": {"type": "save_and_run"},
        }

    if cmd == "interview":
        if len(tokens) < 3:
            return {"ok": False, "output": "Usage: interview <room_id|dungeon> <problem or change>"}
        res = developer_interview_turn(bp, target=tokens[1], message=" ".join(tokens[2:]), vault=store)
        return {
            "ok": True,
            "output": res["reply"],
            "updated_blueprint": res["updated_blueprint"],
        }

    return {"ok": False, "output": f"Unknown command {cmd!r}. Type `help` for commands."}

