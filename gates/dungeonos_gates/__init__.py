# SPDX-License-Identifier: MIT OR Apache-2.0
# Copyright (c) 2026 agentIsekai
"""dungeonos-gates: the lock library of DungeonOS as a standalone package.

The locks are in `declarative_gates.py` and the source cutter is in `make_piece_store.py`; both also work as
plain single files. This package adds a command line (`python -m dungeonos_gates`) around them.
"""
from .declarative_gates import (
    check_constraints,
    check_files,
    run_guard,
    strict_json_loads,
    tidy_json_bytes,
    tidy_one_of,
    validate_checks,
    validate_constraints,
)
from .make_piece_store import make_store
from .cli import LOCK_KINDS, run_check, run_quotes

__version__ = '0.1.0'

__all__ = [
    'LOCK_KINDS', 'check_constraints', 'check_files', 'make_store', 'run_check', 'run_guard', 'run_quotes',
    'strict_json_loads', 'tidy_json_bytes', 'tidy_one_of', 'validate_checks', 'validate_constraints',
]
