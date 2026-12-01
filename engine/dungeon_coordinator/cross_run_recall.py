"""Batch 2 engine helpers: Cross-run GraphRAG recall (4a), deterministic resume cache (4b), and Python run viewer (4c)."""
from __future__ import annotations

import hashlib
import html
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from .emoji_bridge import Block, ERR, OK, encode_wire, render_html
from .graphrag_store import SQLiteGraphRAGAdapter


def _db_path(service) -> Path:
    folder = Path(service.root) / "graphrag"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "cross_run.sqlite"


def ingest_program_run(service, record: dict[str, Any]) -> dict[str, Any]:
    """Auto-ingest cleared calls from a finished program run into cross_run.sqlite as PII-redacted wire blocks."""
    if service.config.get("graphrag_recall") is not True:
        return {"skipped": True}
    run_id = str(record.get("run_id") or "")
    name = str(record.get("name") or "program")
    folder = Path(service.root) / "programs" / run_id
    cache_path = folder / "verified_cache.json"
    cache = {}
    if cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}

    adapter = SQLiteGraphRAGAdapter(_db_path(service))
    ingested = 0
    try:
        for row in record.get("calls") or []:
            if row.get("state") != "CLEARED":
                continue
            room_name = str(row.get("room") or "room")
            out_preview = ""
            for cached in cache.values():
                if cached.get("room") == room_name and cached.get("files"):
                    out_preview = json.dumps(cached["files"], ensure_ascii=False)[:1500]
                    break
            if not out_preview:
                out_preview = json.dumps(row.get("outputs") or {}, ensure_ascii=False)[:1500]
            concepts = [c for c in (name.lower().replace(" ", "_"), room_name.lower().replace(" ", "_"), str(row.get("kind") or "call")) if c]
            blk = Block(
                dungeon=name,
                level=run_id,
                room=room_name,
                route=f"{run_id} -> call_{row.get('n')} -> {room_name}",
                state=f"job={row.get('job_id') or ''} seconds={row.get('seconds') or 0}",
                out=out_preview,
                status=OK,
                status_text="ok",
                refs=(f"prun:{run_id}", f"job:{row.get('job_id') or ''}"),
                concepts=tuple(dict.fromkeys(concepts)),
            )
            raw, _ = encode_wire(blk, redact=False)
            adapter.ingest_wire(raw, redact=True)
            ingested += 1
    finally:
        adapter.close()
    return {"ingested": ingested, "db": str(_db_path(service))}


def query_recall(service, payload: dict[str, Any]) -> dict[str, Any]:
    """POST /api/graphrag/query: FTS5 + recursive CTE query over cross_run.sqlite."""
    if service.config.get("graphrag_recall") is not True:
        raise ValueError("graphrag_recall is not enabled on this engine")
    q = str(payload.get("query") or "").strip()
    if not q:
        raise ValueError("query is required")
    hops = max(1, min(4, int(payload.get("hops") or 2)))
    limit = max(1, min(25, int(payload.get("limit") or 5)))
    t0 = time.perf_counter()
    adapter = SQLiteGraphRAGAdapter(_db_path(service))
    try:
        blocks = adapter.query(q, hops=hops, limit=limit)
    finally:
        adapter.close()
    return {"query": q, "hops": hops, "count": len(blocks), "query_ms": round((time.perf_counter() - t0) * 1000.0, 3), "blocks": blocks}


def recall_status(service) -> dict[str, Any]:
    """GET /api/graphrag/status: row counts for cross_run.sqlite."""
    enabled = service.config.get("graphrag_recall") is True
    db = _db_path(service)
    if not db.is_file():
        return {"enabled": enabled, "blocks": 0, "concepts": 0, "edges": 0}
    conn = sqlite3.connect(str(db))
    try:
        counts = {}
        for tbl in ("research_blocks", "research_concepts", "edges"):
            try:
                counts[tbl] = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            except sqlite3.Error:
                counts[tbl] = 0
    finally:
        conn.close()
    return {
        "enabled": enabled,
        "blocks": counts["research_blocks"],
        "concepts": counts["research_concepts"],
        "edges": counts["edges"],
        "db_bytes": db.stat().st_size,
    }


def filter_ephemeral_boards(service, result: dict[str, Any]) -> dict[str, Any]:
    """Hide prun_* / path_* ephemeral boards from GET /api/dungeon-map/boards when hide_ephemeral_run_levels is true."""
    if service.config.get("hide_ephemeral_run_levels") is not True:
        return result
    boards = result.get("boards")
    if not isinstance(boards, list):
        return result
    kept, ephemeral = [], []
    for b in boards:
        did = str((b or {}).get("dungeon_id") or "")
        if did.startswith("prun_") or did.startswith("path_"):
            ephemeral.append({"dungeon_id": did, "label": (b or {}).get("label")})
        else:
            kept.append(b)
    return {**result, "boards": kept, "ephemeral_boards_hidden": len(ephemeral), "ephemeral_boards": ephemeral}


def render_program_run_view(service, run_id: str) -> str:
    """GET /api/programs/runs/<run_id>/view: themed HTML viewer showing program.py, map.json, and calls."""
    folder = Path(service.root) / "programs" / str(run_id)
    run_file = folder / "run.json"
    if not run_file.is_file():
        raise FileNotFoundError(f"Unknown program run: {run_id}")
    record = json.loads(run_file.read_text(encoding="utf-8"))
    prog_src = (folder / "program.py").read_text(encoding="utf-8") if (folder / "program.py").is_file() else ""
    map_data = json.loads((folder / "map.json").read_text(encoding="utf-8")) if (folder / "map.json").is_file() else {}

    blocks = []
    for row in record.get("calls") or []:
        st = OK if row.get("state") == "CLEARED" else ERR
        blocks.append(
            Block(
                dungeon=str(record.get("name") or "program"),
                level=str(run_id),
                room=str(row.get("room") or "room"),
                route=f"call {row.get('n')} ({row.get('kind')}) | replayed={bool(row.get('replayed'))}",
                state=f"state={row.get('state')} seconds={row.get('seconds')} job={row.get('job_id')}",
                out=json.dumps(row.get("outputs") or {}, indent=2),
                status=st,
                status_text=str(row.get("state") or "ok"),
                refs=(f"prun:{run_id}",),
            )
        )
    base_html = render_html(blocks, theme="midcentury")
    code_section = (
        '<section class="dsh-frame" data-status="ok">'
        f'<h3>program.py ({html.escape(str(run_id))}) — {len(map_data.get("rooms") or [])} mapped rooms</h3>'
        f'<pre class="dsh-cmd">{html.escape(prog_src)}</pre>'
        "</section>\n"
    )
    return (base_html.replace("</body>", code_section + "</body>", 1)).encode("utf-8")


def resume_key(room_name: str, files: dict[str, str]) -> str:
    h = hashlib.sha256()
    h.update(room_name.encode("utf-8"))
    for path in sorted(files):
        h.update(b"\0")
        h.update(path.encode("utf-8"))
        h.update(b"\0")
        h.update(hashlib.sha256(files[path].encode("utf-8")).hexdigest().encode("ascii"))
    return h.hexdigest()


def load_resume_cache(service, resume_from: str) -> dict[str, Any]:
    if not resume_from:
        return {}
    path = Path(service.root) / "programs" / str(resume_from) / "verified_cache.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_verified_call(service, run_id: str, key: str, entry: dict[str, Any]) -> None:
    path = Path(service.root) / "programs" / str(run_id) / "verified_cache.json"
    cur = {}
    if path.is_file():
        try:
            cur = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cur = {}
    cur[key] = entry
    path.write_text(json.dumps(cur, indent=1), encoding="utf-8")
