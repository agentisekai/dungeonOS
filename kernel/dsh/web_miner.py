"""Epistemic web_mine fallback handler and system-1-guard boilerplate scrubber.

Stdlib-only module (with injectable `fetch_fn` and `scrub_fn` for deterministic
offline testing) implementing:
- Strict frozen ontology dataclasses (`WebMineSource`, `ScrubbedWebDocument`)
  with fail-closed `__post_init__` validation.
- `WebMiner`, fetching candidate web/reference content, scrubbing navigation,
  boilerplate, and ad noise via `system-1-guard` (`Kev-4B`), optionally
  ingesting high-signal scrubbed content via `VaultIngestor.ingest()`, and
  exposing `as_route_handler()` for `HeadlessRouter`'s `web_mine` route.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from dsh.router import RouteHandler, RouteHandlerResult
from dsh.system1 import (
    DEFAULT_ALIASES_PATH,
    DEFAULT_TIMEOUT_SEC,
    VALID_QUERY_ROUTES,
    RoleAliasConfig,
    System1Router,
    TransportFn,
    _extract_model_text,
    _parse_json_object,
    _urllib_post_json,
    load_role_aliases,
)
from dsh.vault_ingestor import IngestDocument, IngestResult, VaultIngestor
from dsh.vault_retriever import (
    _validate_non_empty_str,
    _validate_non_negative_float,
    _validate_unit_score,
)

DEFAULT_GUARD_ROLE: str = "system-1-guard"
DEFAULT_MIN_INGEST_RATIO: float = 0.25

FetchFn = Callable[[str], "WebMineSource"]
ScrubFn = Callable[["WebMineSource"], "ScrubbedWebDocument"]

_SCRUB_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "clean_content": {"type": "string"},
        "kept_ratio": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": ["clean_content", "kept_ratio", "reason"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class WebMineSource:
    """Immutable raw web/reference source fetched for boilerplate scrubbing."""

    url: str
    title: str
    raw_content: str
    fetched_at: str = ""

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.url, "url")
        _validate_non_empty_str(self.title, "title")
        _validate_non_empty_str(self.raw_content, "raw_content")
        if not isinstance(self.fetched_at, str):
            raise ValueError(
                f"fetched_at must be a str, got {type(self.fetched_at).__name__}"
            )


@dataclass(frozen=True)
class ScrubbedWebDocument:
    """Immutable boilerplate-scrubbed web document produced by system-1-guard."""

    url: str
    title: str
    clean_content: str
    kept_ratio: float
    reason: str

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.url, "url")
        _validate_non_empty_str(self.title, "title")
        _validate_non_empty_str(self.clean_content, "clean_content")
        _validate_unit_score(self.kept_ratio, "kept_ratio")
        _validate_non_empty_str(self.reason, "reason")


class _SimpleHTMLTextExtractor(HTMLParser):
    """Minimal stdlib HTML-to-text extractor capturing `<title>` and body text."""

    def __init__(self) -> None:
        super().__init__()
        self._in_title = False
        self._skip_depth = 0
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in ("script", "style", "noscript"):
            self._skip_depth += 1
        elif lower == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1
        elif lower == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
        else:
            self.text_parts.append(data)


def _urllib_fetch_source(
    url: str, timeout_sec: float = DEFAULT_TIMEOUT_SEC
) -> WebMineSource:
    """Fetch an HTTP/HTTPS URL via stdlib `urllib.request` into `WebMineSource`."""
    _validate_non_empty_str(url, "url")
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            f"Default fetcher requires an http(s) URL, got {url!r}; "
            "provide `fetch_fn` for query-based web mining"
        )
    req = urllib.request.Request(
        url.strip(),
        headers={"User-Agent": "DungeonOS-WebMiner/1.0"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        raw_bytes = resp.read()
        html_text = raw_bytes.decode("utf-8", errors="replace")

    extractor = _SimpleHTMLTextExtractor()
    extractor.feed(html_text)
    title = " ".join("".join(extractor.title_parts).split()) or parsed.netloc
    body = re.sub(r"\s+", " ", " ".join(extractor.text_parts)).strip()
    if not body:
        raise ValueError(f"Fetched URL {url!r} yielded empty text content")

    return WebMineSource(
        url=url.strip(),
        title=title,
        raw_content=body,
        fetched_at=datetime.now(timezone.utc).isoformat(),
    )


class WebMiner:
    """Web-mine fallback fetcher, `system-1-guard` scrubber, and vault handoff."""

    def __init__(
        self,
        system1: System1Router | None = None,
        aliases_path: Path | str | None = None,
        guard_role: str = DEFAULT_GUARD_ROLE,
        fetch_fn: FetchFn | None = None,
        scrub_fn: ScrubFn | None = None,
        transport_fn: TransportFn | None = None,
        ingestor: VaultIngestor | None = None,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> None:
        self.aliases_path = (
            Path(aliases_path) if aliases_path is not None else DEFAULT_ALIASES_PATH
        )
        self.timeout_sec = _validate_non_negative_float(timeout_sec, "timeout_sec")
        _validate_non_empty_str(guard_role, "guard_role")

        roles = load_role_aliases(self.aliases_path)
        if guard_role not in roles:
            raise ValueError(
                f"Required guard role {guard_role!r} not found in {self.aliases_path}"
            )
        self.guard_role = guard_role
        self.guard_config: RoleAliasConfig = roles[guard_role]

        if fetch_fn is not None and not callable(fetch_fn):
            raise ValueError("fetch_fn must be callable")
        if scrub_fn is not None and not callable(scrub_fn):
            raise ValueError("scrub_fn must be callable")
        if transport_fn is not None and not callable(transport_fn):
            raise ValueError("transport_fn must be callable")
        if ingestor is not None and not hasattr(ingestor, "ingest"):
            raise ValueError("ingestor must provide an ingest method")

        self._fetch_fn = fetch_fn
        self._scrub_fn = scrub_fn
        self.ingestor = ingestor

        if transport_fn is not None:
            self._transport: TransportFn = transport_fn
        elif system1 is not None and hasattr(system1, "_transport"):
            self._transport = system1._transport
        else:
            self._transport = lambda url, payload: _urllib_post_json(
                url, payload, timeout_sec=self.timeout_sec
            )

        self.system1 = system1

    def fetch(self, query_or_url: str) -> WebMineSource:
        """Fetch raw web/reference content via `fetch_fn` or stdlib `urllib.request`."""
        _validate_non_empty_str(query_or_url, "query_or_url")
        if self._fetch_fn is not None:
            source = self._fetch_fn(query_or_url)
        else:
            source = _urllib_fetch_source(query_or_url, timeout_sec=self.timeout_sec)

        if not isinstance(source, WebMineSource):
            raise ValueError(
                f"fetch_fn must return WebMineSource, got {type(source).__name__}"
            )
        return source

    def _invoke_guard_scrub(self, source: WebMineSource) -> ScrubbedWebDocument:
        """Invoke `system-1-guard` (`Kev-4B`) to strip boilerplate/ad noise."""
        system_prompt = (
            "You are a strict web boilerplate scrubber. Remove navigation menus, "
            "cookie banners, ads, footers, and unrelated links from the raw web page, "
            "preserving only factual, high-signal reference content.\n"
            "Respond ONLY with JSON containing:\n"
            '- "clean_content": non-empty scrubbed reference text\n'
            '- "kept_ratio": float between 0.0 and 1.0 representing fraction of useful signal retained\n'
            '- "reason": concise non-empty explanation of what was scrubbed'
        )
        user_prompt = (
            f"URL: {source.url}\n"
            f"Title: {source.title}\n"
            f"Raw Content:\n{source.raw_content}"
        )

        base = self.guard_config.endpoint.rstrip("/")
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        if self.guard_config.provider == "ollama":
            url = f"{base}/api/chat"
            payload: dict[str, Any] = {
                "model": self.guard_config.model,
                "messages": messages,
                "stream": False,
                "format": _SCRUB_JSON_SCHEMA,
                "options": {"temperature": 0.0},
            }
        elif self.guard_config.provider in ("openai_compatible", "openrouter"):
            url = f"{base}/chat/completions"
            payload = {
                "model": self.guard_config.model,
                "messages": messages,
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
            }
        else:
            raise ValueError(
                f"Unsupported provider {self.guard_config.provider!r} "
                f"for role {self.guard_role!r}"
            )

        raw_response = self._transport(url, payload)
        content_text = _extract_model_text(raw_response)
        data = _parse_json_object(content_text)

        missing = [
            k for k in ("clean_content", "kept_ratio", "reason") if k not in data
        ]
        if missing:
            raise ValueError(
                f"system-1-guard scrub response missing required keys: {missing}"
            )

        return ScrubbedWebDocument(
            url=source.url,
            title=source.title,
            clean_content=data["clean_content"],
            kept_ratio=_validate_unit_score(data["kept_ratio"], "kept_ratio"),
            reason=data["reason"],
        )

    def scrub(self, source: WebMineSource) -> ScrubbedWebDocument:
        """Scrub boilerplate from `source`, failing closed on empty/malformed output."""
        if not isinstance(source, WebMineSource):
            raise ValueError(
                f"source must be a WebMineSource, got {type(source).__name__}"
            )
        if self._scrub_fn is not None:
            scrubbed = self._scrub_fn(source)
            if not isinstance(scrubbed, ScrubbedWebDocument):
                raise ValueError(
                    "scrub_fn must return ScrubbedWebDocument, "
                    f"got {type(scrubbed).__name__}"
                )
            return scrubbed

        return self._invoke_guard_scrub(source)

    def mine(
        self,
        query_or_url: str,
        *,
        ingest: bool = False,
        domain: str = "web",
        project_id: str = "web_mine",
        min_ingest_ratio: float = DEFAULT_MIN_INGEST_RATIO,
    ) -> tuple[ScrubbedWebDocument, IngestResult | None]:
        """Fetch, scrub, and optionally ingest high-signal content into the vault."""
        _validate_non_empty_str(domain, "domain")
        _validate_non_empty_str(project_id, "project_id")
        ratio_floor = _validate_unit_score(min_ingest_ratio, "min_ingest_ratio")

        source = self.fetch(query_or_url)
        scrubbed = self.scrub(source)

        ingest_result: IngestResult | None = None
        if ingest:
            if self.ingestor is None:
                raise ValueError(
                    "VaultIngestor must be provided when ingest=True"
                )
            if scrubbed.kept_ratio >= ratio_floor:
                doc = IngestDocument(
                    doc_id=scrubbed.url,
                    content=scrubbed.clean_content,
                    domain=domain,
                    project_id=project_id,
                    doc_type="web_page",
                    metadata={
                        "url": scrubbed.url,
                        "title": scrubbed.title,
                        "kept_ratio": scrubbed.kept_ratio,
                        "scrub_reason": scrubbed.reason,
                    },
                )
                ingest_result = self.ingestor.ingest(doc)

        return scrubbed, ingest_result

    def as_route_handler(
        self,
        route: str = "web_mine",
        ingest: bool = False,
        domain: str = "web",
        project_id: str = "web_mine",
        min_ingest_ratio: float = DEFAULT_MIN_INGEST_RATIO,
    ) -> RouteHandler:
        """Build a `HeadlessRouter`-compatible handler for the `web_mine` route."""
        if not isinstance(route, str) or route not in VALID_QUERY_ROUTES:
            raise ValueError(
                f"Invalid route {route!r}; must be one of {VALID_QUERY_ROUTES}"
            )
        _validate_non_empty_str(domain, "domain")
        _validate_non_empty_str(project_id, "project_id")
        ratio_floor = _validate_unit_score(min_ingest_ratio, "min_ingest_ratio")

        def _handler(query: str) -> RouteHandlerResult:
            scrubbed, ingest_result = self.mine(
                query,
                ingest=ingest,
                domain=domain,
                project_id=project_id,
                min_ingest_ratio=ratio_floor,
            )
            return RouteHandlerResult(
                route=route,
                answer=scrubbed.clean_content,
                chunks=(scrubbed.clean_content,),
                metadata={
                    "url": scrubbed.url,
                    "title": scrubbed.title,
                    "kept_ratio": scrubbed.kept_ratio,
                    "reason": scrubbed.reason,
                    "ingested": bool(ingest_result and ingest_result.embedded),
                    "chunk_count": ingest_result.chunk_count if ingest_result else 0,
                },
            )

        return _handler
