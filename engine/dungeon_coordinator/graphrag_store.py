"""Modular GraphRAG retrieval adapters for Single-Codepoint Emoji Wire blocks."""
from __future__ import annotations

import hashlib
import sqlite3
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from .emoji_bridge import Block, decode_wire, encode_wire, redact_pii


class GraphRAGAdapter(ABC):
    """Unified interface for swappable GraphRAG backends (SQLite baseline vs. Rust sidecar)."""

    @abstractmethod
    def ingest_wire(self, raw_wire: str, *, redact: bool = True) -> List[str]:
        """Ingest one or more 📦 ... 📭 wire blocks. Returns ingested block_ids."""

    @abstractmethod
    def query(self, query_text: str, *, hops: int = 2, limit: int = 10) -> List[str]:
        """Retrieve top-ranked subgraph context re-packed as 📦 ... 📭 wire blocks."""


_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

CREATE TABLE IF NOT EXISTS research_blocks (
    block_id   TEXT PRIMARY KEY,
    dungeon    TEXT NOT NULL,
    level      TEXT NOT NULL,
    room       TEXT NOT NULL,
    created_at REAL NOT NULL,
    raw_wire   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_concepts (
    concept    TEXT NOT NULL,
    block_id   TEXT NOT NULL REFERENCES research_blocks(block_id) ON DELETE CASCADE,
    source_ref TEXT NOT NULL,
    status     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_concepts_concept ON research_concepts(concept);
CREATE INDEX IF NOT EXISTS idx_concepts_block ON research_concepts(block_id);

CREATE TABLE IF NOT EXISTS edges (
    from_concept TEXT NOT NULL,
    to_concept   TEXT NOT NULL,
    relation     TEXT NOT NULL,
    block_id     TEXT NOT NULL REFERENCES research_blocks(block_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_edges_from ON edges(from_concept);
CREATE INDEX IF NOT EXISTS idx_edges_to ON edges(to_concept);

CREATE VIRTUAL TABLE IF NOT EXISTS research_fts USING fts5(
    block_id UNINDEXED,
    raw_wire,
    content='research_blocks',
    content_rowid='rowid'
);

CREATE TRIGGER IF NOT EXISTS trg_blocks_ai AFTER INSERT ON research_blocks BEGIN
    INSERT INTO research_fts(rowid, block_id, raw_wire)
    VALUES (new.rowid, new.block_id, new.raw_wire);
END;

CREATE TRIGGER IF NOT EXISTS trg_blocks_ad AFTER DELETE ON research_blocks BEGIN
    INSERT INTO research_fts(research_fts, rowid, block_id, raw_wire)
    VALUES ('delete', old.rowid, old.block_id, old.raw_wire);
END;
"""


class SQLiteGraphRAGAdapter(GraphRAGAdapter):
    """Adapter A: Zero-dependency SQLite FTS5 + recursive CTE multi-hop GraphRAG."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def ingest_wire(self, raw_wire: str, *, redact: bool = True) -> List[str]:
        blocks = decode_wire(raw_wire)
        ingested: List[str] = []
        now = time.time()
        with self.conn:
            for b in blocks:
                if redact:
                    b = Block(
                        dungeon=b.dungeon,
                        level=b.level,
                        room=b.room,
                        route=redact_pii(b.route)[0],
                        state=redact_pii(b.state)[0],
                        cmd=redact_pii(b.cmd)[0],
                        out=redact_pii(b.out)[0],
                        status=b.status,
                        status_text=redact_pii(b.status_text)[0],
                        notes=tuple(redact_pii(n)[0] for n in b.notes),
                        refs=tuple(redact_pii(r)[0] for r in b.refs),
                        concepts=tuple(redact_pii(c)[0] for c in b.concepts),
                    )
                clean_wire, _ = encode_wire(b, redact=False)
                block_id = hashlib.sha256(f"{b.dungeon}:{b.level}:{b.room}:{clean_wire}".encode("utf-8")).hexdigest()[:16]
                self.conn.execute(
                    "INSERT OR REPLACE INTO research_blocks(block_id, dungeon, level, room, created_at, raw_wire) VALUES (?, ?, ?, ?, ?, ?)",
                    (block_id, b.dungeon, b.level, b.room, now, clean_wire),
                )
                src = b.refs[0] if b.refs else ""
                for c in b.concepts:
                    self.conn.execute(
                        "INSERT INTO research_concepts(concept, block_id, source_ref, status) VALUES (?, ?, ?, ?)",
                        (c, block_id, src, b.status),
                    )
                # Connect consecutive concepts in the block as co-occurring graph edges
                for c_from, c_to in zip(b.concepts, b.concepts[1:]):
                    self.conn.execute(
                        "INSERT INTO edges(from_concept, to_concept, relation, block_id) VALUES (?, ?, ?, ?)",
                        (c_from, c_to, "leads_to", block_id),
                    )
                    self.conn.execute(
                        "INSERT INTO edges(from_concept, to_concept, relation, block_id) VALUES (?, ?, ?, ?)",
                        (c_to, c_from, "related_to", block_id),
                    )
                ingested.append(block_id)
        return ingested

    def query(self, query_text: str, *, hops: int = 2, limit: int = 10) -> List[str]:
        tokens = [t.strip() for t in query_text.replace('"', " ").split() if t.strip()]
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens)

        # 1. FTS5 BM25 seed blocks
        seed_rows = self.conn.execute(
            "SELECT block_id, bm25(research_fts) AS rank FROM research_fts WHERE research_fts MATCH ? ORDER BY rank LIMIT ?",
            (fts_query, max(3, limit // 2)),
        ).fetchall()
        if not seed_rows:
            return []
        seed_ids = [r[0] for r in seed_rows]
        placeholders = ",".join("?" for _ in seed_ids)

        # 2. Seed concepts from those blocks, then recursive CTE up to `hops`
        sql = f"""
        WITH RECURSIVE
        seed_concepts(concept, depth) AS (
            SELECT DISTINCT concept, 0
            FROM research_concepts
            WHERE block_id IN ({placeholders})
        ),
        walk(concept, depth) AS (
            SELECT concept, depth FROM seed_concepts
            UNION
            SELECT e.to_concept, w.depth + 1
            FROM walk w
            JOIN edges e ON e.from_concept = w.concept
            WHERE w.depth < ?
        ),
        reached_blocks(block_id, min_depth) AS (
            SELECT rc.block_id, MIN(w.depth) AS min_depth
            FROM walk w
            JOIN research_concepts rc ON rc.concept = w.concept
            GROUP BY rc.block_id
        )
        SELECT rb.raw_wire
        FROM reached_blocks r
        JOIN research_blocks rb ON rb.block_id = r.block_id
        ORDER BY r.min_depth ASC, rb.created_at DESC
        LIMIT ?
        """
        rows = self.conn.execute(sql, (*seed_ids, hops, limit)).fetchall()
        return [r[0] for r in rows]


class RustGraphRAGStubAdapter(GraphRAGAdapter):
    """Adapter B contract: wraps an embedded Rust GraphRAG binary/PyO3 binding (graphrag-rs / EdgeQuake / OverGraph)."""

    def __init__(self, binary_path: str | Path = "graphrag-rs-cli"):
        self.binary_path = str(binary_path)

    def ingest_wire(self, raw_wire: str, *, redact: bool = True) -> List[str]:
        raise NotImplementedError(
            f"Rust adapter ({self.binary_path}) not installed; swap in when Rust binary/PyO3 wheel is built."
        )

    def query(self, query_text: str, *, hops: int = 2, limit: int = 10) -> List[str]:
        raise NotImplementedError(
            f"Rust adapter ({self.binary_path}) not installed; swap in when Rust binary/PyO3 wheel is built."
        )
