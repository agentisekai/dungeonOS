"""Reject undeclared sandbox outputs before the materializer discards or promotes any files."""
from __future__ import annotations

import json
from pathlib import Path


def enforce_output_set(room_dir: Path):
    manifest = room_dir / 'manifest.json'
    if not manifest.is_file():
        return  # Offline gate cages are not artifact-producing room manifests.
    required = set(json.loads(manifest.read_text())['contract']['required_files'])
    actual = set()
    for path in (room_dir / 'out').rglob('*'):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError('Output contract rejects symlinks and non-regular artifacts')
        if path.is_file():
            actual.add(path.relative_to(room_dir / 'out').as_posix())
    if actual != required:
        raise ValueError('Output contract requires exactly the declared files; unexpected or missing artifacts were rejected')
