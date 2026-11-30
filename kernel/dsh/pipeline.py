"""Unified Dungeon OS query pipeline and headless daemon wiring.

Stdlib-only module (zero third-party runtime dependencies) assembling:
- `PipelineConfig`: strict frozen configuration ontology with fail-closed
  `__post_init__` validation.
- `DungeonPipeline` & `build_pipeline`: wires `System1Router`, `VaultRetriever`
  (`local_code`), `VaultIngestor` (`visual_sheet`), `WebMiner` (`web_mine`), and
  a `direct_answer` handler (`system-2-heavy` / `system-1-fast` or injectable
  `direct_fn`) into a single `HeadlessRouter`.
- `main`: headless CLI entrypoint supporting `--query` and `--json`.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from typing import Any, Union

from dsh.router import (
    HeadlessRouter,
    RouteExecutionTrace,
    RouteHandler,
    RouteHandlerResult,
)
from dsh.system1 import (
    DEFAULT_ALIASES_PATH,
    DEFAULT_TIMEOUT_SEC,
    EPISTEMIC_CONFIDENCE_FLOOR,
    RoleAliasConfig,
    System1Router,
    TransportFn,
    _extract_model_text,
    _urllib_post_json,
)
from dsh.vault_ingestor import UpsertFn, VaultIngestor
from dsh.vault_retriever import (
    DEFAULT_PG_DSN,
    EmbedFn,
    SearchFn,
    VaultRetriever,
    _validate_non_empty_str,
    _validate_non_negative_float,
    _validate_optional_non_empty_str,
    _validate_positive_int,
    _validate_unit_score,
)
from dsh.web_miner import FetchFn, ScrubFn, WebMiner

DirectFn = Callable[[str], Union[str, RouteHandlerResult]]


@dataclass(frozen=True)
class PipelineConfig:
    """Validated configuration for the unified Dungeon OS query pipeline."""

    domain: str | None = None
    project_id: str | None = None
    top_k: int = 5
    min_score: float = 0.0
    min_epistemic_confidence: float = EPISTEMIC_CONFIDENCE_FLOOR
    ingest_web_results: bool = False

    def __post_init__(self) -> None:
        _validate_optional_non_empty_str(self.domain, "domain")
        _validate_optional_non_empty_str(self.project_id, "project_id")
        _validate_positive_int(self.top_k, "top_k")
        _validate_unit_score(self.min_score, "min_score")
        _validate_unit_score(
            self.min_epistemic_confidence, "min_epistemic_confidence"
        )
        if not isinstance(self.ingest_web_results, bool):
            raise ValueError(
                "ingest_web_results must be a bool, "
                f"got {self.ingest_web_results!r}"
            )


def _invoke_direct_model(
    role: RoleAliasConfig,
    query: str,
    transport: TransportFn,
) -> str:
    """Invoke a configured direct-answer model role and return its text reply."""
    base = role.endpoint.rstrip("/")
    messages = [
        {
            "role": "system",
            "content": (
                "You are Dungeon OS. Provide a concise, accurate direct answer "
                "to the user query."
            ),
        },
        {"role": "user", "content": query.strip()},
    ]
    if role.provider == "ollama":
        url = f"{base}/api/chat"
        payload: dict[str, Any] = {
            "model": role.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.0},
        }
    elif role.provider in ("openai_compatible", "openrouter"):
        url = f"{base}/chat/completions"
        payload = {
            "model": role.model,
            "messages": messages,
            "temperature": 0.0,
        }
    else:
        raise ValueError(
            f"Unsupported provider {role.provider!r} for role {role.role!r}"
        )

    raw_response = transport(url, payload)
    text = _extract_model_text(raw_response)
    return _validate_non_empty_str(text, "direct_answer")


class DungeonPipeline:
    """End-to-end Dungeon OS query pipeline wired over `HeadlessRouter`."""

    def __init__(
        self,
        config: PipelineConfig | None = None,
        *,
        aliases_path: Path | str | None = None,
        system1: System1Router | None = None,
        retriever: VaultRetriever | None = None,
        ingestor: VaultIngestor | None = None,
        web_miner: WebMiner | None = None,
        direct_fn: DirectFn | None = None,
        direct_role: str | None = None,
        transport_fn: TransportFn | None = None,
        embed_fn: EmbedFn | None = None,
        search_fn: SearchFn | None = None,
        upsert_fn: UpsertFn | None = None,
        fetch_fn: FetchFn | None = None,
        scrub_fn: ScrubFn | None = None,
        dsn: str = DEFAULT_PG_DSN,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> None:
        if config is None:
            config = PipelineConfig()
        elif not isinstance(config, PipelineConfig):
            raise ValueError(
                f"config must be a PipelineConfig, got {type(config).__name__}"
            )
        self.config = config
        self.aliases_path = (
            Path(aliases_path) if aliases_path is not None else DEFAULT_ALIASES_PATH
        )
        self.timeout_sec = _validate_non_negative_float(timeout_sec, "timeout_sec")

        if direct_fn is not None and not callable(direct_fn):
            raise ValueError("direct_fn must be callable")
        _validate_optional_non_empty_str(direct_role, "direct_role")

        self.system1 = (
            system1
            if system1 is not None
            else System1Router(
                aliases_path=self.aliases_path,
                transport_fn=transport_fn,
                timeout_sec=self.timeout_sec,
            )
        )

        self.retriever = (
            retriever
            if retriever is not None
            else VaultRetriever(
                aliases_path=self.aliases_path,
                embed_fn=embed_fn,
                search_fn=search_fn,
                dsn=dsn,
                timeout_sec=self.timeout_sec,
            )
        )

        self.ingestor = (
            ingestor
            if ingestor is not None
            else VaultIngestor(
                system1=self.system1,
                aliases_path=self.aliases_path,
                embed_fn=embed_fn,
                upsert_fn=upsert_fn,
                dsn=dsn,
                timeout_sec=self.timeout_sec,
            )
        )

        self.web_miner = (
            web_miner
            if web_miner is not None
            else WebMiner(
                system1=self.system1,
                aliases_path=self.aliases_path,
                fetch_fn=fetch_fn,
                scrub_fn=scrub_fn,
                transport_fn=transport_fn,
                ingestor=self.ingestor,
                timeout_sec=self.timeout_sec,
            )
        )

        if self.config.ingest_web_results and self.web_miner.ingestor is None:
            raise ValueError(
                "web_miner.ingestor must be set when config.ingest_web_results=True"
            )

        self._direct_fn = direct_fn
        self._direct_transport: TransportFn = (
            transport_fn
            if transport_fn is not None
            else getattr(
                self.system1,
                "_transport",
                lambda url, payload: _urllib_post_json(
                    url, payload, timeout_sec=self.timeout_sec
                ),
            )
        )
        self.direct_role_config: RoleAliasConfig | None = None
        if self._direct_fn is None:
            resolved_role = direct_role
            if resolved_role is None:
                resolved_role = (
                    "system-2-heavy"
                    if "system-2-heavy" in self.system1.roles
                    else self.system1.fast_config.role
                )
            self.direct_role_config = self.system1.resolve_role(resolved_role)

        local_code_handler = self.retriever.as_route_handler(
            route="local_code",
            domain=self.config.domain,
            project_id=self.config.project_id,
            top_k=self.config.top_k,
            min_score=self.config.min_score,
        )
        visual_sheet_handler = self.ingestor.visual_sheet_handler(
            retriever=self.retriever,
            domain=self.config.domain,
            project_id=self.config.project_id,
            top_k=self.config.top_k,
            min_score=self.config.min_score,
        )
        web_mine_handler = self.web_miner.as_route_handler(
            route="web_mine",
            ingest=self.config.ingest_web_results,
            domain=self.config.domain if self.config.domain is not None else "web",
            project_id=(
                self.config.project_id
                if self.config.project_id is not None
                else "web_mine"
            ),
        )
        direct_handler = self._build_direct_handler()

        self.router = HeadlessRouter(
            system1=self.system1,
            handlers={
                "local_code": local_code_handler,
                "visual_sheet": visual_sheet_handler,
                "web_mine": web_mine_handler,
                "direct_answer": direct_handler,
            },
            fallback_route="web_mine",
            min_epistemic_confidence=self.config.min_epistemic_confidence,
        )

    def _build_direct_handler(self) -> RouteHandler:
        """Create the `direct_answer` RouteHandler."""

        def _handler(query: str) -> RouteHandlerResult:
            _validate_non_empty_str(query, "query")
            if self._direct_fn is not None:
                result = self._direct_fn(query)
                if isinstance(result, RouteHandlerResult):
                    return result
                if isinstance(result, str):
                    return RouteHandlerResult(
                        route="direct_answer",
                        answer=_validate_non_empty_str(result, "direct_answer"),
                        chunks=(),
                        metadata={"mode": "direct_fn"},
                    )
                raise ValueError(
                    "direct_fn must return str or RouteHandlerResult, "
                    f"got {type(result).__name__}"
                )

            assert self.direct_role_config is not None
            answer = _invoke_direct_model(
                role=self.direct_role_config,
                query=query,
                transport=self._direct_transport,
            )
            return RouteHandlerResult(
                route="direct_answer",
                answer=answer,
                chunks=(),
                metadata={
                    "mode": "model",
                    "role": self.direct_role_config.role,
                    "model": self.direct_role_config.model,
                },
            )

        return _handler

    @classmethod
    def from_config(
        cls,
        config: PipelineConfig | None = None,
        **kwargs: Any,
    ) -> DungeonPipeline:
        """Construct a `DungeonPipeline` from a `PipelineConfig` and overrides."""
        return cls(config=config, **kwargs)

    def run(self, query: str) -> RouteExecutionTrace:
        """Classify, execute, epistemically verify, and return the execution trace."""
        return self.router.route_query(query)


def build_pipeline(
    config: PipelineConfig | None = None,
    **kwargs: Any,
) -> DungeonPipeline:
    """Factory function constructing a wired `DungeonPipeline`."""
    return DungeonPipeline.from_config(config=config, **kwargs)


def _build_default_pipeline() -> DungeonPipeline:
    """Construct a default `DungeonPipeline` using `PipelineConfig()`."""
    return build_pipeline()


def main(argv: list[str] | None = None) -> int:
    """Headless CLI entrypoint for the unified Dungeon OS query pipeline."""
    parser = argparse.ArgumentParser(
        prog="dsh.pipeline",
        description="Run the unified Dungeon OS headless query pipeline.",
    )
    parser.add_argument(
        "--query",
        required=True,
        help="User query string to classify, execute, verify, and trace.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print RouteExecutionTrace.to_dict() as JSON to stdout.",
    )

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1

    try:
        pipeline = _build_default_pipeline()
        trace = pipeline.run(args.query)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(trace.to_dict(), indent=2, sort_keys=True))
    else:
        print(trace.answer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
