"""Microsoft Presidio PII scrubber and ephemeral cross-node file sweep.

Uses `presidio_analyzer` + `presidio_anonymizer` when installed (with a strict
stdlib regex PII scrubber fallback for offline/minimal environments) to redact
PII before documents enter `VaultIngestor` or `POST /v1/ingest`.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import sys
import urllib.request
from typing import Any

from dsh.vault_ingestor import IngestDocument, IngestResult, VaultIngestor
from dsh.vault_retriever import (
    _validate_non_empty_str,
    _validate_optional_non_empty_str,
)

ScrubPiiFn = Callable[[str], tuple[str, int]]

SUPPORTED_TEXT_EXTS: tuple[str, ...] = (
    ".txt",
    ".md",
    ".py",
    ".json",
    ".csv",
    ".yaml",
    ".yml",
    ".toml",
    ".sql",
)

_FALLBACK_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("EMAIL_ADDRESS", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("US_SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("PHONE_NUMBER", re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")),
    ("CREDIT_CARD", re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")),
)


@dataclass(frozen=True)
class RedactionResult:
    """Immutable outcome of scrubbing PII from a text payload."""

    clean_text: str
    entities_redacted: int
    engine: str

    def __post_init__(self) -> None:
        if not isinstance(self.clean_text, str):
            raise ValueError("clean_text must be a str")
        if isinstance(self.entities_redacted, bool) or self.entities_redacted < 0:
            raise ValueError("entities_redacted must be >= 0")
        _validate_non_empty_str(self.engine, "engine")


@dataclass(frozen=True)
class SweepReport:
    """Aggregated summary of a Presidio-scrubbed directory sweep."""

    files_scanned: int
    files_ingested: int
    total_entities_redacted: int
    ephemeral_wiped: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "files_scanned": self.files_scanned,
            "files_ingested": self.files_ingested,
            "total_entities_redacted": self.total_entities_redacted,
            "ephemeral_wiped": self.ephemeral_wiped,
        }


class PresidioScrubber:
    """Redacts PII via Microsoft Presidio (or stdlib regex fallback)."""

    def __init__(
        self,
        *,
        require_presidio: bool = False,
        language: str = "en",
        scrub_fn: ScrubPiiFn | None = None,
    ) -> None:
        self.language = _validate_non_empty_str(language, "language")
        self._scrub_fn = scrub_fn
        self._analyzer: Any = None
        self._anonymizer: Any = None

        if scrub_fn is None:
            try:
                from presidio_analyzer import AnalyzerEngine  # type: ignore[import-not-found]
                from presidio_analyzer.nlp_engine import NlpEngineProvider  # type: ignore[import-not-found]
                from presidio_anonymizer import AnonymizerEngine  # type: ignore[import-not-found]

                nlp_cfg = {
                    "nlp_engine_name": "spacy",
                    "models": [{"lang_code": self.language, "model_name": "en_core_web_sm"}],
                }
                try:
                    nlp_engine = NlpEngineProvider(nlp_configuration=nlp_cfg).create_engine()
                    self._analyzer = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=[self.language])
                except (Exception, SystemExit):
                    self._analyzer = AnalyzerEngine()
                self._anonymizer = AnonymizerEngine()
            except (ImportError, Exception, SystemExit) as exc:
                self._analyzer = None
                self._anonymizer = None
                if require_presidio:
                    raise RuntimeError(
                        "Microsoft Presidio is not ready (`presidio-analyzer`, `presidio-anonymizer`, and spaCy model)."
                    ) from exc

    @property
    def engine_name(self) -> str:
        if self._scrub_fn is not None:
            return "custom"
        if self._analyzer is not None and self._anonymizer is not None:
            return "microsoft_presidio"
        return "stdlib_regex_fallback"

    def scrub(self, text: str) -> RedactionResult:
        """Redact PII entities from `text` and return `RedactionResult`."""
        if not isinstance(text, str):
            raise ValueError("text must be a str")
        if not text.strip():
            return RedactionResult(clean_text=text, entities_redacted=0, engine=self.engine_name)

        if self._scrub_fn is not None:
            cleaned, count = self._scrub_fn(text)
            return RedactionResult(clean_text=cleaned, entities_redacted=count, engine="custom")

        if self._analyzer is not None and self._anonymizer is not None:
            results = self._analyzer.analyze(text=text, language=self.language)
            anonymized = self._anonymizer.anonymize(text=text, analyzer_results=results)
            cleaned = anonymized.text
            extra = 0
            for label, pattern in _FALLBACK_PII_PATTERNS:
                cleaned, n = pattern.subn(f"<{label}>", cleaned)
                extra += n
            return RedactionResult(
                clean_text=cleaned,
                entities_redacted=len(results) + extra,
                engine="microsoft_presidio",
            )

        redacted_count = 0
        cleaned = text
        for label, pattern in _FALLBACK_PII_PATTERNS:
            cleaned, n = pattern.subn(f"<{label}>", cleaned)
            redacted_count += n
        return RedactionResult(
            clean_text=cleaned,
            entities_redacted=redacted_count,
            engine="stdlib_regex_fallback",
        )


def sweep_directory(
    directory: Path | str,
    *,
    project_id: str,
    domain: str = "personal",
    scrubber: PresidioScrubber | None = None,
    ingestor: VaultIngestor | None = None,
    remote_daemon_url: str | None = None,
    since: str | None = None,
    until: str | None = None,
    wipe_after_ingest: bool = False,
) -> SweepReport:
    """Scrub PII with Presidio and ingest files (locally or to remote DungeonDaemon)."""
    _validate_non_empty_str(project_id, "project_id")
    _validate_non_empty_str(domain, "domain")
    _validate_optional_non_empty_str(remote_daemon_url, "remote_daemon_url")

    root = Path(directory)
    if not root.is_dir():
        raise FileNotFoundError(f"Sweep directory not found: {root}")

    active_scrubber = scrubber if scrubber is not None else PresidioScrubber()
    active_ingestor = ingestor if (ingestor is not None or remote_daemon_url is not None) else VaultIngestor()

    since_date = date.fromisoformat(since) if since is not None else None
    until_date = date.fromisoformat(until) if until is not None else None

    scanned = 0
    ingested = 0
    redacted_total = 0
    wiped = 0

    for path in sorted(root.rglob("*")):
        if not (path.is_file() and path.suffix.lower() in SUPPORTED_TEXT_EXTS):
            continue
        if since_date is not None or until_date is not None:
            mtime_day = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).date()
            if since_date is not None and mtime_day < since_date:
                continue
            if until_date is not None and mtime_day > until_date:
                continue

        scanned += 1
        raw_text = path.read_text(encoding="utf-8", errors="replace")
        if not raw_text.strip():
            continue

        redaction = active_scrubber.scrub(raw_text)
        redacted_total += redaction.entities_redacted
        if not redaction.clean_text.strip():
            continue

        rel_id = str(path.relative_to(root))
        if remote_daemon_url is not None:
            url = f"{remote_daemon_url.rstrip('/')}/v1/ingest"
            payload = {
                "doc_id": rel_id,
                "content": redaction.clean_text,
                "domain": domain,
                "project_id": project_id,
                "doc_type": path.suffix.lstrip(".") or "text",
                "metadata": {
                    "pii_engine": redaction.engine,
                    "entities_redacted": redaction.entities_redacted,
                },
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                res_data = json.loads(resp.read().decode("utf-8"))
                if res_data.get("embedded"):
                    ingested += 1
        else:
            assert active_ingestor is not None
            res: IngestResult = active_ingestor.ingest(
                IngestDocument(
                    doc_id=rel_id,
                    content=redaction.clean_text,
                    domain=domain,
                    project_id=project_id,
                    doc_type=path.suffix.lstrip(".") or "text",
                    metadata={
                        "pii_engine": redaction.engine,
                        "entities_redacted": redaction.entities_redacted,
                    },
                )
            )
            if res.embedded:
                ingested += 1

        if wipe_after_ingest:
            path.unlink()
            wiped += 1

    return SweepReport(
        files_scanned=scanned,
        files_ingested=ingested,
        total_entities_redacted=redacted_total,
        ephemeral_wiped=wiped,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `dsh.presidio_guard` (`dsh-sweep`)."""
    parser = argparse.ArgumentParser(
        prog="dsh.presidio_guard",
        description="Scrub PII with Microsoft Presidio and sweep files into Dungeon OS.",
    )
    parser.add_argument("directory", help="Directory to sweep.")
    parser.add_argument("--project-id", required=True, help="Project ID.")
    parser.add_argument("--domain", default="personal", help="Domain label.")
    parser.add_argument("--remote-url", default=None, help="Optional DungeonDaemon URL (e.g. http://127.0.0.1:8080).")
    parser.add_argument("--since", default=None, help="Include files modified on/after YYYY-MM-DD.")
    parser.add_argument("--until", default=None, help="Include files modified on/before YYYY-MM-DD.")
    parser.add_argument("--wipe", action="store_true", help="Delete staged files immediately after ingestion.")
    parser.add_argument("--json", action="store_true", help="Print SweepReport as JSON.")

    args = parser.parse_args(argv)
    try:
        report = sweep_directory(
            args.directory,
            project_id=args.project_id,
            domain=args.domain,
            remote_daemon_url=args.remote_url,
            since=args.since,
            until=args.until,
            wipe_after_ingest=args.wipe,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(
            f"Sweep complete: scanned={report.files_scanned}, ingested={report.files_ingested}, "
            f"redacted={report.total_entities_redacted}, wiped={report.ephemeral_wiped}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
