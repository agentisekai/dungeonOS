"""Thin Dungeon OS Coordinator package (`dungeon_coordinator`)."""

from .kernel_bootstrap import prepare_default_search_path

prepare_default_search_path()

__all__ = [
    "DUNGEON_BOT_PROFILES",
    "ThinDungeonCoordinator",
    "classify_and_compile_work",
]


def __getattr__(name):
    if name in __all__:
        from . import coordinator
        return getattr(coordinator, name)
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
