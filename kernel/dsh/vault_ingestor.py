"""System 1-gated vault ingestion and visual plan-sheet handler for Dungeon OS.

Stdlib-only module (with optional `psycopg`/`psycopg2` for live PostgreSQL
upserts and injectable `embed_fn` / `upsert_fn` for deterministic offline
testing) implementing:
- Strict frozen ontology dataclasses (`IngestDocument`, `IngestResult`) with
  fail-closed `__post_init__` validation.
- `VaultIngestor`, gating ingestion through `System1Router.triage_file()`,
  deterministically chunking accepted documents, validating 1024-d embeddings
  via `local-embed`, upserting into `knowledge_chunks`, and exposing a
  `HeadlessRouter`-compatible `visual_sheet` route handler.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dsh.router import RouteHandler, RouteHandlerResult
from dsh.system1 import (
    DEFAULT_ALIASES_PATH,
    DEFAULT_TIMEOUT_SEC,
    FileTriageDecision,
    RoleAliasConfig,
    System1Router,
    load_role_aliases,
)
from dsh.vault_retriever import (
    DEFAULT_EMBED_ROLE,
    DEFAULT_PG_DSN,
    EMBEDDING_DIM,
    EmbedFn,
    SearchFn,
    VaultRetriever,
    VaultSearchRequest,
    _load_embed_dimensions,
    _urllib_post_embeddings,
    _validate_embedding_vector,
    _validate_non_empty_str,
    _validate_non_negative_float,
    _validate_optional_non_empty_str,
    _validate_positive_int,
    _validate_unit_score,
)

DEFAULT_CHUNK_SIZE: int = 1000
DEFAULT_CHUNK_OVERLAP: int = 150
DEFAULT_SIGNAL_THRESHOLD: float = 0.5

UpsertFn = Callable[[list[dict[str, Any]]], int]


def _validate_non_negative_int(value: Any, field_name: str) -> int:
    """Validate that `value` is an integer >= 0 (rejecting bools)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(
            f"{field_name} must be a non-negative integer, got {value!r}"
        )
    return value


def _load_visual_model(aliases_path: Path, role_name: str) -> str:
    """Read and validate the declared `visual_model` from aliases.json."""
    raw_data = json.loads(aliases_path.read_text(encoding="utf-8"))
    roles = raw_data.get("roles", {})
    role_cfg = roles.get(role_name)
    if not isinstance(role_cfg, dict):
        raise ValueError(
            f"Required embed role {role_name!r} not found in {aliases_path}"
        )
    visual_model = role_cfg.get("visual_model")
    if visual_model is None:
        return role_cfg["model"]
    return _validate_non_empty_str(visual_model, f"{role_name}.visual_model")


@dataclass(frozen=True)
class IngestDocument:
    """Immutable candidate document submitted for System 1-gated ingestion."""

    doc_id: str
    content: str
    domain: str
    project_id: str
    doc_type: str = "text"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.doc_id, "doc_id")
        _validate_non_empty_str(self.content, "content")
        _validate_non_empty_str(self.domain, "domain")
        _validate_non_empty_str(self.project_id, "project_id")
        _validate_non_empty_str(self.doc_type, "doc_type")
        if not isinstance(self.metadata, dict):
            raise ValueError(
                f"metadata must be a dict, got {type(self.metadata).__name__}"
            )


@dataclass(frozen=True)
class IngestResult:
    """Immutable outcome of a System 1-gated document ingestion attempt."""

    doc_id: str
    embedded: bool
    triage: FileTriageDecision
    chunk_count: int
    reason: str

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.doc_id, "doc_id")
        if not isinstance(self.embedded, bool):
            raise ValueError(f"embedded must be a bool, got {self.embedded!r}")
        if not isinstance(self.triage, FileTriageDecision):
            raise ValueError(
                f"triage must be a FileTriageDecision, got {type(self.triage).__name__}"
            )
        _validate_non_negative_int(self.chunk_count, "chunk_count")
        _validate_non_empty_str(self.reason, "reason")
        if not self.embedded and self.chunk_count != 0:
            raise ValueError(
                "Inconsistent IngestResult: chunk_count must be 0 when embedded is False"
            )
        if self.embedded and self.chunk_count <= 0:
            raise ValueError(
                "Inconsistent IngestResult: chunk_count must be > 0 when embedded is True"
            )


def chunk_text(
    content: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    """Split `content` deterministically into non-empty overlapping text chunks."""
    _validate_non_empty_str(content, "content")
    _validate_positive_int(chunk_size, "chunk_size")
    _validate_non_negative_int(chunk_overlap, "chunk_overlap")
    if chunk_overlap >= chunk_size:
        raise ValueError(
            f"chunk_overlap ({chunk_overlap}) must be < chunk_size ({chunk_size})"
        )

    text = content.strip()
    if len(text) <= chunk_size:
        return [text]

    chunks: list[str] = []
    start = 0
    step = chunk_size - chunk_overlap
    text_len = len(text)

    while start < text_len:
        end = min(text_len, start + chunk_size)
        if end < text_len:
            # Prefer breaking on whitespace within the trailing quarter-window.
            search_floor = max(start + 1, end - max(1, chunk_size // 4))
            split_idx = max(
                text.rfind("\n", search_floor, end),
                text.rfind(" ", search_floor, end),
            )
            if split_idx > start:
                end = split_idx

        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= text_len:
            break

        next_start = end - chunk_overlap
        if next_start <= start:
            next_start = start + step
        start = next_start

    return chunks


def _pgvector_upsert(dsn: str, records: list[dict[str, Any]]) -> int:
    """Upsert embedded chunk records into `knowledge_chunks` in PostgreSQL."""
    if not records:
        return 0

    try:
        import psycopg  # type: ignore[import-not-found]

        connect_fn = psycopg.connect
    except ImportError:
        try:
            import psycopg2  # type: ignore[import-not-found]

            connect_fn = psycopg2.connect
        except ImportError as exc:
            raise RuntimeError(
                "Neither psycopg nor psycopg2 is installed; provide `upsert_fn` "
                "or install a PostgreSQL driver for live pgvector upserts"
            ) from exc

    delete_sql = "DELETE FROM knowledge_chunks WHERE source_path = %s AND domain = %s AND project_id = %s"
    insert_sql = (
        "INSERT INTO knowledge_chunks "
        "(content, domain, project_id, jurisdiction, doc_type, source_path, embedding, metadata) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s::vector, %s::jsonb)"
    )

    with connect_fn(dsn) as conn:
        with conn.cursor() as cur:
            seen_sources: set[tuple[str, str, str]] = set()
            for rec in records:
                source_key = (rec["doc_id"], rec["domain"], rec["project_id"])
                if source_key not in seen_sources:
                    cur.execute(delete_sql, source_key)
                    seen_sources.add(source_key)

                vector_literal = "[" + ",".join(repr(x) for x in rec["embedding"]) + "]"
                meta_payload = dict(rec["metadata"])
                meta_payload["chunk_key"] = rec["id"]
                meta_json = json.dumps(meta_payload, sort_keys=True)
                cur.execute(
                    insert_sql,
                    (
                        rec["content"],
                        rec["domain"],
                        rec["project_id"],
                        meta_payload.get("jurisdiction"),
                        rec.get("doc_type"),
                        rec["doc_id"],
                        vector_literal,
                        meta_json,
                    ),
                )
    return len(records)


class VaultIngestor:
    """System 1-gated document ingestor and visual plan-sheet route adapter."""

    def __init__(
        self,
        system1: System1Router | None = None,
        aliases_path: Path | str | None = None,
        embed_role: str = DEFAULT_EMBED_ROLE,
        embed_fn: EmbedFn | None = None,
        upsert_fn: UpsertFn | None = None,
        dsn: str = DEFAULT_PG_DSN,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
        expected_dim: int = EMBEDDING_DIM,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
        signal_threshold: float = DEFAULT_SIGNAL_THRESHOLD,
    ) -> None:
        self.aliases_path = (
            Path(aliases_path) if aliases_path is not None else DEFAULT_ALIASES_PATH
        )
        self.timeout_sec = _validate_non_negative_float(timeout_sec, "timeout_sec")
        self.expected_dim = _validate_positive_int(expected_dim, "expected_dim")
        self.chunk_size = _validate_positive_int(chunk_size, "chunk_size")
        self.chunk_overlap = _validate_non_negative_int(chunk_overlap, "chunk_overlap")
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(
                f"chunk_overlap ({self.chunk_overlap}) must be < chunk_size ({self.chunk_size})"
            )
        self.signal_threshold = _validate_unit_score(
            signal_threshold, "signal_threshold"
        )

        if system1 is None:
            self.system1 = System1Router(
                aliases_path=self.aliases_path,
                timeout_sec=self.timeout_sec,
            )
        else:
            if not hasattr(system1, "triage_file"):
                raise ValueError("system1 must provide a triage_file method")
            self.system1 = system1

        roles = load_role_aliases(self.aliases_path)
        if embed_role not in roles:
            raise ValueError(
                f"Required embed role {embed_role!r} not found in {self.aliases_path}"
            )
        self.embed_role = embed_role
        self.embed_config: RoleAliasConfig = roles[embed_role]
        self.visual_model: str = _load_visual_model(self.aliases_path, embed_role)

        declared_dim = _load_embed_dimensions(self.aliases_path, embed_role)
        if declared_dim != self.expected_dim:
            raise ValueError(
                f"Role {embed_role!r} declared dimensions {declared_dim} != "
                f"expected {self.expected_dim}"
            )

        if embed_fn is not None and not callable(embed_fn):
            raise ValueError("embed_fn must be callable")
        if upsert_fn is not None and not callable(upsert_fn):
            raise ValueError("upsert_fn must be callable")
        _validate_non_empty_str(dsn, "dsn")

        self._embed_fn = embed_fn
        self._upsert_fn = upsert_fn
        self.dsn = dsn

    def embed(self, text: str) -> list[float]:
        """Embed `text` via `local-embed` and validate 1024-d finite floats."""
        _validate_non_empty_str(text, "text")
        if self._embed_fn is not None:
            raw_vector = self._embed_fn(text)
        else:
            raw_vector = _urllib_post_embeddings(
                endpoint=self.embed_config.endpoint,
                model=self.embed_config.model,
                text=text,
                timeout_sec=self.timeout_sec,
            )
        return _validate_embedding_vector(raw_vector, expected_dim=self.expected_dim)

    def ingest(
        self,
        doc: IngestDocument,
        signal_threshold: float | None = None,
    ) -> IngestResult:
        """Gate `doc` via System 1 triage, then chunk, embed, and upsert if accepted."""
        if not isinstance(doc, IngestDocument):
            raise ValueError(
                f"doc must be an IngestDocument, got {type(doc).__name__}"
            )
        threshold = (
            self.signal_threshold
            if signal_threshold is None
            else _validate_unit_score(signal_threshold, "signal_threshold")
        )

        triage = self.system1.triage_file(
            rel_path=doc.doc_id,
            content_preview=doc.content,
            signal_threshold=threshold,
        )
        if not isinstance(triage, FileTriageDecision):
            raise ValueError(
                f"triage_file must return FileTriageDecision, got {type(triage).__name__}"
            )

        if not triage.should_embed:
            return IngestResult(
                doc_id=doc.doc_id,
                embedded=False,
                triage=triage,
                chunk_count=0,
                reason=(
                    f"Skipped by System 1 triage: signal_score={triage.signal_score:.2f}, "
                    f"should_embed={triage.should_embed}"
                ),
            )

        chunks = chunk_text(
            doc.content,
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
        )
        records: list[dict[str, Any]] = []
        for idx, piece in enumerate(chunks):
            vector = self.embed(piece)
            chunk_meta = dict(doc.metadata)
            chunk_meta.update(
                {
                    "doc_id": doc.doc_id,
                    "chunk_index": idx,
                    "doc_type": doc.doc_type,
                    "triage_domain": triage.domain,
                    "triage_doc_type": triage.doc_type,
                    "jurisdiction": triage.jurisdiction,
                    "signal_score": triage.signal_score,
                }
            )
            if doc.doc_type == "visual_sheet":
                chunk_meta["visual_model"] = self.visual_model
            records.append(
                {
                    "id": f"{doc.doc_id}::chunk_{idx:04d}",
                    "doc_id": doc.doc_id,
                    "chunk_index": idx,
                    "content": piece,
                    "domain": doc.domain,
                    "project_id": doc.project_id,
                    "doc_type": doc.doc_type,
                    "embedding": vector,
                    "metadata": chunk_meta,
                }
            )

        if self._upsert_fn is not None:
            self._upsert_fn(records)
        else:
            _pgvector_upsert(self.dsn, records)

        return IngestResult(
            doc_id=doc.doc_id,
            embedded=True,
            triage=triage,
            chunk_count=len(records),
            reason=(
                f"Embedded and upserted {len(records)} chunk(s) "
                f"(domain={doc.domain}, doc_type={doc.doc_type})"
            ),
        )

    def visual_sheet_handler(
        self,
        retriever: VaultRetriever | None = None,
        search_fn: SearchFn | None = None,
        domain: str | None = None,
        project_id: str | None = None,
        top_k: int = 5,
        min_score: float = 0.0,
    ) -> RouteHandler:
        """Build a `HeadlessRouter`-compatible handler for the `visual_sheet` route."""
        _validate_optional_non_empty_str(domain, "domain")
        _validate_optional_non_empty_str(project_id, "project_id")
        _validate_positive_int(top_k, "top_k")
        _validate_unit_score(min_score, "min_score")

        if retriever is not None:
            if not hasattr(retriever, "retrieve"):
                raise ValueError("retriever must provide a retrieve method")
            active_retriever = retriever
        else:
            active_retriever = VaultRetriever(
                aliases_path=self.aliases_path,
                embed_role=self.embed_role,
                embed_fn=self._embed_fn,
                search_fn=search_fn,
                dsn=self.dsn,
                timeout_sec=self.timeout_sec,
                expected_dim=self.expected_dim,
            )

        def _handler(query: str) -> RouteHandlerResult:
            request = VaultSearchRequest(
                query=query,
                domain=domain,
                project_id=project_id,
                top_k=top_k,
                min_score=min_score,
            )
            chunks = active_retriever.retrieve(request)
            if chunks:
                answer = "\n\n".join(
                    f"[{c.chunk_id} score={c.score:.4f}] {c.content}" for c in chunks
                )
            else:
                answer = f"No visual plan-sheet chunks matched query: {query}"

            return RouteHandlerResult(
                route="visual_sheet",
                answer=answer,
                chunks=tuple(c.content for c in chunks),
                metadata={
                    "visual_model": self.visual_model,
                    "chunk_ids": [c.chunk_id for c in chunks],
                    "scores": [c.score for c in chunks],
                    "count": len(chunks),
                    "domain": domain,
                    "project_id": project_id,
                },
            )

        return _handler
