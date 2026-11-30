"""Resolve the optional local kernel without substituting a different installation."""
from __future__ import annotations

import importlib
from pathlib import Path
import sys

from .install_defaults import default_kernel_root, required_mount

DEFAULT_KERNEL_ROOT = default_kernel_root()
_selected_root: Path | None = None


def require_fast_mount(paths) -> None:
    """Refuse paths on the install's required volume (DUNGEON_REQUIRED_MOUNT) while it is unmounted."""
    mount = required_mount()
    if mount is None:
        return
    if any(Path(path) == mount or mount in Path(path).parents for path in paths):
        if not mount.is_mount():
            raise ValueError(f'{mount.name} is not mounted; refusing to create a fallback workspace')


def prepare_default_search_path() -> None:
    """Retain direct-module imports on the mini, without importing or requiring dsh."""
    if (_selected_root is None and DEFAULT_KERNEL_ROOT is not None and DEFAULT_KERNEL_ROOT.is_dir()
            and str(DEFAULT_KERNEL_ROOT) not in sys.path):
        sys.path.insert(0, str(DEFAULT_KERNEL_ROOT))


def configure_kernel(root: str | Path | None = None) -> Path:
    """Select one package root; loaded kernel modules must belong to that same root."""
    global _selected_root
    candidate = Path(root) if root is not None else (_selected_root or DEFAULT_KERNEL_ROOT)
    if candidate is None:
        raise ValueError('Set kernel_root in the Dungeon OS config')
    require_fast_mount([candidate])
    candidate = candidate.resolve()
    require_fast_mount([candidate])
    package = candidate / 'dsh'
    if not (package / '__init__.py').is_file():
        raise ValueError(
            f'Dungeon OS kernel missing at {candidate}. Set kernel_root in your '
            '--config JSON to an existing kernel checkout containing dsh/__init__.py; '
            'no alternate installed kernel will be used.'
        )
    for name, module in tuple(sys.modules.items()):
        if name != 'dsh' and not name.startswith('dsh.'):
            continue
        origin = getattr(module, '__file__', None)
        if origin is None or not Path(origin).resolve().is_relative_to(package):
            raise ValueError(
                f'Dungeon OS kernel conflict: {name} is already loaded from {origin}; '
                f'configured kernel is {candidate}. Start a fresh process with --config '
                'before importing Dungeon OS execution modules.'
            )
    # Explicit configuration always outranks the compatibility search path and site packages.
    entry = str(candidate)
    legacy = () if DEFAULT_KERNEL_ROOT is None else (str(DEFAULT_KERNEL_ROOT),)
    sys.path[:] = [item for item in sys.path if item not in (entry, *legacy)]
    sys.path.insert(0, entry)
    importlib.invalidate_caches()
    _selected_root = candidate
    return candidate
