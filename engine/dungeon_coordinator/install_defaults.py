"""Install-wide names and locations.

A shipped install uses the neutral defaults below. An existing install keeps its own names by
setting these variables in the environment that starts it (its launcher). Values are read when
called, so a test or a launcher can change them without code changes.
"""
from __future__ import annotations

import os
from pathlib import Path


def db_name() -> str:
    return os.environ.get("DSH_DB_NAME", "dungeon_os")


def archive_schema() -> str:
    return os.environ.get("DUNGEON_ARCHIVE_SCHEMA", "visible-record-v1")


def launch_label() -> str:
    return os.environ.get("DUNGEON_LAUNCH_LABEL", "app.agentisekai.dungeon-runner")


def log_dirname() -> str:
    return os.environ.get("DUNGEON_LOG_DIRNAME", "AgentIsekaiDungeonRunner")


def model_endpoint() -> str:
    return os.environ.get("DUNGEON_MODEL_ENDPOINT", "http://127.0.0.1:11434")


def shared_skills_root() -> str:
    """Skills under this folder rank first. Empty (the shipped default) means no preference."""
    return os.environ.get("DUNGEON_SHARED_SKILLS_ROOT", "")


def is_shared_skill(source: str) -> bool:
    root = shared_skills_root()
    return bool(root) and str(source).startswith(root)


def skill_roots() -> list[Path]:
    """Folders scanned for SKILL.md files. Empty by default: a shipped install loads no skills."""
    return [Path(p) for p in os.environ.get("DUNGEON_SKILL_ROOTS", "").split(os.pathsep) if p]


def plugin_roots() -> list[Path]:
    """Folders scanned for plugins. Empty by default."""
    return [Path(p) for p in os.environ.get("DUNGEON_PLUGIN_ROOTS", "").split(os.pathsep) if p]


def _csv(name: str) -> list[str]:
    return [part.strip().lower() for part in os.environ.get(name, '').split(',') if part.strip()]


def block_local_models() -> bool:
    """True when this install must not run model inference on its own host."""
    return os.environ.get('DUNGEON_BLOCK_LOCAL_MODELS', '').strip() == '1'


def local_host_addresses() -> list[str]:
    """Extra names/addresses that mean "this host" (for example a LAN or tailnet address)."""
    return _csv('DUNGEON_LOCAL_HOST_ADDRESSES')


def held_model_hosts() -> list[str]:
    """Model hosts that need an explicit opt-in before any call."""
    return _csv('DUNGEON_HELD_MODEL_HOSTS')


def allow_held_model_hosts() -> bool:
    return os.environ.get('DUNGEON_ALLOW_HELD_MODEL_HOSTS', '').strip() == '1'


def _paths(name: str) -> tuple[Path, ...]:
    return tuple(Path(part) for part in os.environ.get(name, '').split(os.pathsep) if part.strip())


def default_kernel_root() -> Path | None:
    """Kernel folder used when the config names none (unset for shipped installs)."""
    value = os.environ.get('DUNGEON_KERNEL_ROOT', '').strip()
    return Path(value) if value else None


def required_mount() -> Path | None:
    """A volume that must be mounted before any path on it is used (unset for shipped installs)."""
    value = os.environ.get('DUNGEON_REQUIRED_MOUNT', '').strip()
    return Path(value) if value else None


def approved_roots() -> tuple[Path, ...]:
    """Default extra work and catalog roots when the config lists none."""
    return _paths('DUNGEON_APPROVED_ROOTS')


def phase_catalog_roots() -> tuple[Path, ...]:
    """Default phase catalog folders in addition to the runtime's own."""
    return _paths('DUNGEON_PHASE_CATALOG_ROOTS')


def launch_tmpdir(repo_root: Path) -> str:
    """TMPDIR for the generated launch agent."""
    return os.environ.get('DUNGEON_TMPDIR', '').strip() or str(Path(repo_root) / 'runner-data/tmp')
