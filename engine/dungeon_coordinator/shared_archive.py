"""One shared archive for every copy of DungeonOS on a machine.

Each runtime keeps writing Pathfinder runs and saved dungeons under its own
runtime root. QA, proof and preview copies each have their own root, so their
runs and dungeons used to be visible only inside that copy. Every save now
also drops a copy here, so there is one place to look.

Location, first match wins:
  1. environment DUNGEONOS_SHARED_ARCHIVE (a folder, or "off")
  2. config key shared_archive_root, passed in by the service (a folder, or "off")
  3. ~/.dungeonos/archive

Layout (the same folder names a runtime uses, so the same tools read both):
  pathfinder/runs/pf_<id>.json            latest state of each run
  boards/<dungeon_id>__<sha12>.json       one file per distinct saved version
  ledger.jsonl                            one line per copy: when, what, from where

Mirroring is best effort. A failure here is logged and never fails the save.
Unit tests are skipped unless the environment variable is set explicitly.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import re
import threading
import time

log = logging.getLogger(__name__)
ENV = 'DUNGEONOS_SHARED_ARCHIVE'
_OFF = {'off', '0', 'false', 'none', 'disabled'}
_SAFE = re.compile(r'[^A-Za-z0-9._-]+')
_lock = threading.Lock()
_configured: str | None = None


def configure(value) -> None:
    """Record the config-file choice (shared_archive_root). The environment still wins."""
    global _configured
    _configured = str(value) if value else None


def archive_root() -> Path | None:
    raw = os.environ.get(ENV)
    if raw is None:
        if 'PYTEST_CURRENT_TEST' in os.environ:
            return None
        raw = _configured
    if raw is None:
        return Path.home() / '.dungeonos' / 'archive'
    raw = raw.strip()
    if not raw or raw.lower() in _OFF:
        return None
    return Path(raw).expanduser()


def _write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + f'.{os.getpid()}.{threading.get_ident()}.new')
    temporary.write_bytes(data)
    temporary.replace(target)


def _mirror(kind: str, relative: Path, data: bytes, source: Path, item_id: str, *, keep_existing: bool) -> Path | None:
    root = archive_root()
    if root is None:
        return None
    try:
        root = root.resolve()
        source = Path(source).resolve()
        if source == root or root in source.parents:
            return None  # the archive itself is being read as a runtime; never copy it into itself
        target = root / relative
        digest = hashlib.sha256(data).hexdigest()
        with _lock:
            if keep_existing and target.exists():
                return target
            if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
                return target
            _write(target, data)
            line = json.dumps({'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'kind': kind, 'id': item_id,
                               'sha256': digest, 'file': str(relative), 'from': str(source), 'pid': os.getpid()})
            with (root / 'ledger.jsonl').open('a', encoding='utf-8') as stream:
                stream.write(line + '\n')
        return target
    except OSError as error:
        log.warning('shared archive: could not copy %s %s to %s: %s', kind, item_id, root, error)
        return None


def mirror_run(path, record) -> Path | None:
    """Copy a Pathfinder run receipt. path is <runtime_root>/pathfinder/runs/pf_<id>.json."""
    path = Path(path)
    if path.parent.name != 'runs' or path.parent.parent.name != 'pathfinder':
        return None
    data = json.dumps(record, indent=2).encode('utf-8')
    return _mirror('pathfinder-run', Path('pathfinder') / 'runs' / path.name, data, path, path.stem, keep_existing=False)


def mirror_board(board_file, payload: bytes) -> Path | None:
    """Copy a saved dungeon. Each distinct version is kept once, whichever copy saved it."""
    board_file = Path(board_file)
    digest = hashlib.sha256(payload).hexdigest()
    name = _SAFE.sub('_', board_file.stem)[:120] or 'dungeon'
    return _mirror('dungeon', Path('boards') / f'{name}__{digest[:12]}.json', payload, board_file, board_file.stem,
                   keep_existing=True)
