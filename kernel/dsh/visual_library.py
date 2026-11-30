"""Architect's Visual Plan-Sheet Library ingestor for Dungeon OS.

Stdlib-only module (with injectable `vision_fn` for deterministic offline
testing and default Ollama vision client targeting the vision machine's `qwen2.5vl:7b`)
that scans directories of architectural plan sheets (`.png`, `.jpg`, `.jpeg`,
`.webp`, `.pdf`), extracts structured sheet callouts/dimensions/notes, and
ingests them into `dungeon_os` via `VaultIngestor.ingest()` under
`doc_type="visual_sheet"`.
"""

from __future__ import annotations

import argparse
import base64
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from dsh.system1 import (
    DEFAULT_TIMEOUT_SEC,
    TransportFn,
    _extract_model_text,
    _urllib_post_json,
)
from dsh.vault_ingestor import IngestDocument, IngestResult, VaultIngestor
from dsh.vault_retriever import (
    _validate_non_empty_str,
    _validate_optional_non_empty_str,
    _validate_positive_int,
)

SUPPORTED_IMAGE_EXTS: tuple[str, ...] = (".png", ".jpg", ".jpeg", ".webp")
SUPPORTED_SHEET_EXTS: tuple[str, ...] = SUPPORTED_IMAGE_EXTS + (".pdf",)
DEFAULT_VISION_ENDPOINT: str = "http://127.0.0.1:11434"
DEFAULT_VISION_MODEL: str = "qwen2.5vl:7b"

VisionFn = Callable[[Path, int], str]


@dataclass(frozen=True)
class VisualSheetSpec:
    """Validated metadata for a single architectural plan sheet."""

    file_path: str
    sheet_title: str
    project_id: str
    domain: str = "architecture"
    jurisdiction: str | None = None
    page_number: int = 1

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.file_path, "file_path")
        _validate_non_empty_str(self.sheet_title, "sheet_title")
        _validate_non_empty_str(self.project_id, "project_id")
        _validate_non_empty_str(self.domain, "domain")
        _validate_optional_non_empty_str(self.jurisdiction, "jurisdiction")
        _validate_positive_int(self.page_number, "page_number")


@dataclass(frozen=True)
class VisualLibraryReport:
    """Aggregated result of ingesting a directory of visual plan sheets."""

    project_id: str
    sheets_scanned: int
    sheets_ingested: int
    total_chunks: int
    results: tuple[IngestResult, ...]

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.project_id, "project_id")
        for name, val in (
            ("sheets_scanned", self.sheets_scanned),
            ("sheets_ingested", self.sheets_ingested),
            ("total_chunks", self.total_chunks),
        ):
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                raise ValueError(f"{name} must be >= 0, got {val!r}")


def _ollama_vision_extract(
    image_path: Path,
    page_number: int,
    *,
    endpoint: str,
    model: str,
    transport_fn: TransportFn,
) -> str:
    """Extract architectural callouts, scale, dimensions, and notes via Ollama vision."""
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    url = f"{endpoint.rstrip('/')}/api/chat"
    payload = {
        "model": model,
        "stream": False,
        "options": {"temperature": 0.0},
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are an architectural plan-sheet indexer. Extract the sheet "
                    "number/title, scale, room labels, key dimensions, structural/MEP "
                    "notes, and zoning or code callouts verbatim."
                ),
            },
            {
                "role": "user",
                "content": f"Index plan sheet {image_path.name} (page {page_number}).",
                "images": [b64],
            },
        ],
    }
    raw = transport_fn(url, payload)
    text = _extract_model_text(raw)
    return _validate_non_empty_str(text, "vision_extract")


def _render_pdf_pages(pdf_path: Path, out_dir: Path) -> list[Path]:
    """Render PDF pages to PNGs via `pdftoppm` if installed."""
    if not shutil.which("pdftoppm"):
        raise RuntimeError(
            f"Cannot render PDF {pdf_path.name}: `pdftoppm` (poppler) is not installed; "
            "export plan sheets as PNG/JPG or install poppler (`brew install poppler`)."
        )
    prefix = out_dir / pdf_path.stem
    proc = subprocess.run(
        ["pdftoppm", "-png", "-r", "150", str(pdf_path), str(prefix)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"pdftoppm failed on {pdf_path}: {proc.stderr.strip()}")
    return sorted(out_dir.glob(f"{pdf_path.stem}-*.png"))


class VisualLibraryIngestor:
    """Scans architectural plan-sheet libraries and ingests them via `VaultIngestor`."""

    def __init__(
        self,
        ingestor: VaultIngestor | None = None,
        *,
        vision_fn: VisionFn | None = None,
        transport_fn: TransportFn | None = None,
        vision_endpoint: str = DEFAULT_VISION_ENDPOINT,
        vision_model: str = DEFAULT_VISION_MODEL,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> None:
        self.ingestor = ingestor if ingestor is not None else VaultIngestor()
        self.vision_endpoint = _validate_non_empty_str(vision_endpoint, "vision_endpoint")
        self.vision_model = _validate_non_empty_str(vision_model, "vision_model")
        if vision_fn is not None and not callable(vision_fn):
            raise ValueError("vision_fn must be callable")
        self._vision_fn = vision_fn
        self._transport: TransportFn = (
            transport_fn
            if transport_fn is not None
            else lambda url, payload: _urllib_post_json(url, payload, timeout_sec=timeout_sec)
        )

    def _extract_image_text(self, image_path: Path, page_number: int) -> str:
        if self._vision_fn is not None:
            return _validate_non_empty_str(
                self._vision_fn(image_path, page_number), "vision_fn_output"
            )
        return _ollama_vision_extract(
            image_path,
            page_number,
            endpoint=self.vision_endpoint,
            model=self.vision_model,
            transport_fn=self._transport,
        )

    def ingest_sheet(self, spec: VisualSheetSpec) -> list[IngestResult]:
        """Extract text/callouts from one image or PDF plan sheet and ingest."""
        if not isinstance(spec, VisualSheetSpec):
            raise ValueError("spec must be a VisualSheetSpec")
        path = Path(spec.file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Plan sheet not found: {path}")

        ext = path.suffix.lower()
        if ext not in SUPPORTED_SHEET_EXTS:
            raise ValueError(
                f"Unsupported plan sheet extension {ext!r}; expected {SUPPORTED_SHEET_EXTS}"
            )

        results: list[IngestResult] = []
        if ext in SUPPORTED_IMAGE_EXTS:
            extracted = self._extract_image_text(path, spec.page_number)
            doc = IngestDocument(
                doc_id=f"{path.name}#p{spec.page_number}",
                content=extracted,
                domain=spec.domain,
                project_id=spec.project_id,
                doc_type="visual_sheet",
                metadata={
                    "sheet_title": spec.sheet_title,
                    "page_number": spec.page_number,
                    "source_file": str(path),
                    "vision_model": self.vision_model,
                    "jurisdiction": spec.jurisdiction,
                },
            )
            results.append(self.ingestor.ingest(doc))
            return results

        # PDF plan set
        if self._vision_fn is not None:
            extracted = self._extract_image_text(path, spec.page_number)
            doc = IngestDocument(
                doc_id=f"{path.name}#p{spec.page_number}",
                content=extracted,
                domain=spec.domain,
                project_id=spec.project_id,
                doc_type="visual_sheet",
                metadata={
                    "sheet_title": spec.sheet_title,
                    "page_number": spec.page_number,
                    "source_file": str(path),
                    "vision_model": self.vision_model,
                    "jurisdiction": spec.jurisdiction,
                },
            )
            results.append(self.ingestor.ingest(doc))
            return results

        with tempfile.TemporaryDirectory() as tmpdir:
            pages = _render_pdf_pages(path, Path(tmpdir))
            for page_idx, page_png in enumerate(pages, start=1):
                extracted = self._extract_image_text(page_png, page_idx)
                doc = IngestDocument(
                    doc_id=f"{path.name}#p{page_idx}",
                    content=extracted,
                    domain=spec.domain,
                    project_id=spec.project_id,
                    doc_type="visual_sheet",
                    metadata={
                        "sheet_title": f"{spec.sheet_title} (p.{page_idx})",
                        "page_number": page_idx,
                        "source_file": str(path),
                        "vision_model": self.vision_model,
                        "jurisdiction": spec.jurisdiction,
                    },
                )
                results.append(self.ingestor.ingest(doc))
        return results

    def ingest_directory(
        self,
        directory: Path | str,
        *,
        project_id: str,
        domain: str = "architecture",
        jurisdiction: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> VisualLibraryReport:
        """Scan `directory` recursively for plan sheets and ingest all of them."""
        _validate_non_empty_str(project_id, "project_id")
        _validate_non_empty_str(domain, "domain")
        _validate_optional_non_empty_str(jurisdiction, "jurisdiction")
        since_date = date.fromisoformat(since) if since is not None else None
        until_date = date.fromisoformat(until) if until is not None else None
        root = Path(directory)
        if not root.is_dir():
            raise FileNotFoundError(f"Visual library directory not found: {root}")

        files = []
        for p in sorted(root.rglob("*")):
            if not (p.is_file() and p.suffix.lower() in SUPPORTED_SHEET_EXTS):
                continue
            if since_date is not None or until_date is not None:
                mtime_day = datetime.fromtimestamp(
                    p.stat().st_mtime, tz=timezone.utc
                ).date()
                if since_date is not None and mtime_day < since_date:
                    continue
                if until_date is not None and mtime_day > until_date:
                    continue
            files.append(p)
        all_results: list[IngestResult] = []
        for file_path in files:
            spec = VisualSheetSpec(
                file_path=str(file_path),
                sheet_title=file_path.stem,
                project_id=project_id,
                domain=domain,
                jurisdiction=jurisdiction,
            )
            all_results.extend(self.ingest_sheet(spec))

        ingested_count = sum(1 for r in all_results if r.embedded)
        total_chunks = sum(r.chunk_count for r in all_results)
        return VisualLibraryReport(
            project_id=project_id,
            sheets_scanned=len(files),
            sheets_ingested=ingested_count,
            total_chunks=total_chunks,
            results=tuple(all_results),
        )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `dsh.visual_library`."""
    parser = argparse.ArgumentParser(
        prog="dsh.visual_library",
        description="Index an architect's visual plan-sheet library into Dungeon OS.",
    )
    parser.add_argument("directory", help="Directory containing plan sheets (PNG/JPG/PDF).")
    parser.add_argument("--project-id", required=True, help="Project identifier.")
    parser.add_argument("--domain", default="architecture", help="Domain label.")
    parser.add_argument("--jurisdiction", default=None, help="Optional zoning/code jurisdiction.")
    parser.add_argument("--since", default=None, help="Include files modified on/after YYYY-MM-DD.")
    parser.add_argument("--until", default=None, help="Include files modified on/before YYYY-MM-DD.")
    parser.add_argument("--json", action="store_true", help="Print report as JSON.")

    args = parser.parse_args(argv)
    try:
        lib = VisualLibraryIngestor()
        report = lib.ingest_directory(
            args.directory,
            project_id=args.project_id,
            domain=args.domain,
            jurisdiction=args.jurisdiction,
            since=args.since,
            until=args.until,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(
            json.dumps(
                {
                    "project_id": report.project_id,
                    "sheets_scanned": report.sheets_scanned,
                    "sheets_ingested": report.sheets_ingested,
                    "total_chunks": report.total_chunks,
                },
                indent=2,
            )
        )
    else:
        print(
            f"Visual library '{report.project_id}': scanned={report.sheets_scanned}, "
            f"ingested={report.sheets_ingested}, chunks={report.total_chunks}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
