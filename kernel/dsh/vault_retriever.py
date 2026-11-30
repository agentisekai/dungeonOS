"""Vault retriever and hybrid pgvector handler for Dungeon OS.

Stdlib-only module (with optional `psycopg`/`psycopg2` for live PostgreSQL
queries and injectable `embed_fn` / `search_fn` for deterministic offline
testing) implementing:
- Strict frozen ontology dataclasses (`VaultChunk`, `VaultSearchRequest`) with
  fail-closed `__post_init__` validation.
- `VaultRetriever`, resolving `local-embed` (`BAAI/bge-m3`, 1024-d) from
  `infra/bifrost/aliases.json`, validating embedding dimensionality, filtering
  and ordering retrieved chunks, and adapting retrieval into a `HeadlessRouter`
  route handler.
"""

from __future__ import annotations

import json
import math
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dsh.router import RouteHandler, RouteHandlerResult
from dsh.system1 import (
    DEFAULT_ALIASES_PATH,
    DEFAULT_TIMEOUT_SEC,
    VALID_QUERY_ROUTES,
    RoleAliasConfig,
    load_role_aliases,
)

EMBEDDING_DIM: int = 1024
DEFAULT_EMBED_ROLE: str = "local-embed"
DEFAULT_PG_DSN: str = "dbname=dungeon_os"

EmbedFn = Callable[[str], list[float]]
SearchFn = Callable[[list[float], "VaultSearchRequest"], list["VaultChunk"]]


def _validate_non_empty_str(value: Any, field_name: str) -> str:
    """Validate that `value` is a non-empty, non-whitespace string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string, got {value!r}")
    return value


def _validate_optional_non_empty_str(
    value: Any, field_name: str
) -> str | None:
    """Validate that `value` is None or a non-empty, non-whitespace string."""
    if value is None:
        return None
    return _validate_non_empty_str(value, field_name)


def _validate_unit_score(value: Any, field_name: str) -> float:
    """Validate that `value` is a finite number in [0.0, 1.0] (rejecting bools)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"{field_name} must be a finite number in [0.0, 1.0], got {value!r}"
        )
    fval = float(value)
    if not math.isfinite(fval) or fval < 0.0 or fval > 1.0:
        raise ValueError(
            f"{field_name} must be within [0.0, 1.0], got {value!r}"
        )
    return fval


def _validate_positive_int(value: Any, field_name: str) -> int:
    """Validate that `value` is a positive integer (rejecting bools)."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(
            f"{field_name} must be a positive integer, got {value!r}"
        )
    return value


def _validate_non_negative_float(value: Any, field_name: str) -> float:
    """Validate that `value` is a finite number >= 0.0 (rejecting bools)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"{field_name} must be a finite non-negative number, got {value!r}"
        )
    fval = float(value)
    if not math.isfinite(fval) or fval < 0.0:
        raise ValueError(f"{field_name} must be >= 0.0, got {value!r}")
    return fval


def _validate_embedding_vector(
    vector: Any, expected_dim: int = EMBEDDING_DIM
) -> list[float]:
    """Validate that `vector` is a sequence of `expected_dim` finite floats."""
    if isinstance(vector, (str, bytes)) or not isinstance(vector, Sequence):
        raise ValueError(
            f"Embedding vector must be a sequence of floats, got {type(vector).__name__}"
        )
    if len(vector) != expected_dim:
        raise ValueError(
            f"Embedding dimension mismatch: expected {expected_dim}, got {len(vector)}"
        )
    validated: list[float] = []
    for idx, elem in enumerate(vector):
        if isinstance(elem, bool) or not isinstance(elem, (int, float)):
            raise ValueError(
                f"Embedding element at index {idx} must be a finite float, got {elem!r}"
            )
        fval = float(elem)
        if not math.isfinite(fval):
            raise ValueError(
                f"Embedding element at index {idx} is non-finite: {elem!r}"
            )
        validated.append(fval)
    return validated


@dataclass(frozen=True)
class VaultChunk:
    """Immutable knowledge chunk retrieved from the pgvector vault."""

    chunk_id: str
    content: str
    domain: str
    project_id: str
    score: float
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.chunk_id, "chunk_id")
        _validate_non_empty_str(self.content, "content")
        _validate_non_empty_str(self.domain, "domain")
        _validate_non_empty_str(self.project_id, "project_id")
        _validate_unit_score(self.score, "score")
        if not isinstance(self.metadata, dict):
            raise ValueError(
                f"metadata must be a dict, got {type(self.metadata).__name__}"
            )


@dataclass(frozen=True)
class VaultSearchRequest:
    """Validated query parameters for vault vector retrieval."""

    query: str
    domain: str | None = None
    project_id: str | None = None
    top_k: int = 5
    min_score: float = 0.0

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.query, "query")
        _validate_optional_non_empty_str(self.domain, "domain")
        _validate_optional_non_empty_str(self.project_id, "project_id")
        _validate_positive_int(self.top_k, "top_k")
        _validate_unit_score(self.min_score, "min_score")


def _load_embed_dimensions(aliases_path: Path, role_name: str) -> int:
    """Read and validate the declared embedding dimensions from aliases.json."""
    raw_data = json.loads(aliases_path.read_text(encoding="utf-8"))
    roles = raw_data.get("roles", {})
    role_cfg = roles.get(role_name)
    if not isinstance(role_cfg, dict):
        raise ValueError(
            f"Required embed role {role_name!r} not found in {aliases_path}"
        )
    dims = role_cfg.get("dimensions")
    return _validate_positive_int(dims, f"{role_name}.dimensions")


def _urllib_post_embeddings(
    endpoint: str,
    model: str,
    text: str,
    timeout_sec: float = DEFAULT_TIMEOUT_SEC,
) -> list[float]:
    """Call an OpenAI-compatible `/embeddings` endpoint via stdlib urllib."""
    url = f"{endpoint.rstrip('/')}/embeddings"
    payload = {"model": model, "input": text}
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read().decode("utf-8")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Non-JSON response from {url}: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValueError(
            f"Expected JSON object from {url}, got {type(parsed).__name__}"
        )
    data = parsed.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise ValueError(
            f"Malformed embeddings response from {url}: missing 'data[0].embedding'"
        )
    return data[0].get("embedding")


def _pgvector_search(
    dsn: str,
    embedding: list[float],
    request: VaultSearchRequest,
) -> list[VaultChunk]:
    """Execute a cosine-similarity search against `knowledge_chunks` in Postgres."""
    try:
        import psycopg  # type: ignore[import-not-found]

        connect_fn = psycopg.connect
    except ImportError:
        try:
            import psycopg2  # type: ignore[import-not-found]

            connect_fn = psycopg2.connect
        except ImportError as exc:
            raise RuntimeError(
                "Neither psycopg nor psycopg2 is installed; provide `search_fn` "
                "or install a PostgreSQL driver for live pgvector queries"
            ) from exc

    vector_literal = "[" + ",".join(repr(x) for x in embedding) + "]"
    clauses: list[str] = []
    params: list[Any] = [vector_literal]

    if request.domain is not None:
        clauses.append("domain = %s")
        params.append(request.domain)
    if request.project_id is not None:
        clauses.append("project_id = %s")
        params.append(request.project_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        "SELECT id::text, content, domain, project_id, "
        "GREATEST(0.0, LEAST(1.0, 1.0 - (embedding <=> %s::vector))) AS score, "
        "COALESCE(metadata, '{}'::jsonb) "
        f"FROM knowledge_chunks {where_sql} "
        "ORDER BY embedding <=> %s::vector ASC "
        "LIMIT %s"
    )
    params.extend([vector_literal, request.top_k])

    chunks: list[VaultChunk] = []
    with connect_fn(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            for row in cur.fetchall():
                chunk_id, content, domain, project_id, score, metadata = row
                meta_dict = (
                    metadata
                    if isinstance(metadata, dict)
                    else json.loads(metadata or "{}")
                )
                chunks.append(
                    VaultChunk(
                        chunk_id=str(chunk_id),
                        content=str(content),
                        domain=str(domain),
                        project_id=str(project_id),
                        score=float(score),
                        metadata=meta_dict,
                    )
                )
    return chunks


class VaultRetriever:
    """Hybrid pgvector retriever and HeadlessRouter route-handler adapter."""

    def __init__(
        self,
        aliases_path: Path | str | None = None,
        embed_role: str = DEFAULT_EMBED_ROLE,
        embed_fn: EmbedFn | None = None,
        search_fn: SearchFn | None = None,
        dsn: str = DEFAULT_PG_DSN,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
        expected_dim: int = EMBEDDING_DIM,
    ) -> None:
        self.aliases_path = (
            Path(aliases_path) if aliases_path is not None else DEFAULT_ALIASES_PATH
        )
        self.timeout_sec = _validate_non_negative_float(timeout_sec, "timeout_sec")
        self.expected_dim = _validate_positive_int(expected_dim, "expected_dim")

        roles = load_role_aliases(self.aliases_path)
        if embed_role not in roles:
            raise ValueError(
                f"Required embed role {embed_role!r} not found in {self.aliases_path}"
            )
        self.embed_config: RoleAliasConfig = roles[embed_role]

        declared_dim = _load_embed_dimensions(self.aliases_path, embed_role)
        if declared_dim != self.expected_dim:
            raise ValueError(
                f"Role {embed_role!r} declared dimensions {declared_dim} != "
                f"expected {self.expected_dim}"
            )

        if embed_fn is not None and not callable(embed_fn):
            raise ValueError("embed_fn must be callable")
        if search_fn is not None and not callable(search_fn):
            raise ValueError("search_fn must be callable")
        _validate_non_empty_str(dsn, "dsn")

        self._embed_fn = embed_fn
        self._search_fn = search_fn
        self.dsn = dsn

    def embed(self, text: str) -> list[float]:
        """Embed `text` and fail closed unless a 1024-d finite float vector returns."""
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

    def retrieve(self, request: VaultSearchRequest) -> list[VaultChunk]:
        """Embed `request.query`, search the vault, filter by `min_score`, and sort."""
        if not isinstance(request, VaultSearchRequest):
            raise ValueError(
                f"request must be a VaultSearchRequest, got {type(request).__name__}"
            )
        vector = self.embed(request.query)
        if self._search_fn is not None:
            raw_chunks = self._search_fn(vector, request)
        else:
            raw_chunks = _pgvector_search(self.dsn, vector, request)

        filtered: list[VaultChunk] = []
        for idx, chunk in enumerate(raw_chunks):
            if not isinstance(chunk, VaultChunk):
                raise ValueError(
                    f"search_fn returned non-VaultChunk item at index {idx}: "
                    f"{type(chunk).__name__}"
                )
            if chunk.score >= request.min_score:
                filtered.append(chunk)

        filtered.sort(key=lambda c: c.score, reverse=True)
        return filtered[: request.top_k]

    def as_route_handler(
        self,
        route: str = "local_code",
        domain: str | None = None,
        project_id: str | None = None,
        top_k: int = 5,
        min_score: float = 0.0,
    ) -> RouteHandler:
        """Adapt `retrieve()` into a `HeadlessRouter`-compatible `RouteHandler`."""
        if not isinstance(route, str) or route not in VALID_QUERY_ROUTES:
            raise ValueError(
                f"Invalid route {route!r}; must be one of {VALID_QUERY_ROUTES}"
            )
        _validate_optional_non_empty_str(domain, "domain")
        _validate_optional_non_empty_str(project_id, "project_id")
        _validate_positive_int(top_k, "top_k")
        _validate_unit_score(min_score, "min_score")

        def _handler(query: str) -> RouteHandlerResult:
            request = VaultSearchRequest(
                query=query,
                domain=domain,
                project_id=project_id,
                top_k=top_k,
                min_score=min_score,
            )
            chunks = self.retrieve(request)
            if chunks:
                answer = "\n\n".join(
                    f"[{c.chunk_id} score={c.score:.4f}] {c.content}" for c in chunks
                )
            else:
                answer = f"No vault chunks matched query: {query}"

            return RouteHandlerResult(
                route=route,
                answer=answer,
                chunks=tuple(c.content for c in chunks),
                metadata={
                    "chunk_ids": [c.chunk_id for c in chunks],
                    "scores": [c.score for c in chunks],
                    "count": len(chunks),
                    "domain": domain,
                    "project_id": project_id,
                },
            )

        return _handler
