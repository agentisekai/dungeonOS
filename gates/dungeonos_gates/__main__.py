# SPDX-License-Identifier: MIT OR Apache-2.0
# Copyright (c) 2026 agentIsekai
"""Run the command line: `python -m dungeonos_gates ...`, or without installing: `python path/to/dungeonos_gates ...`."""
import sys

if not __package__:
    # started as a plain folder (python path/to/dungeonos_gates): make the package importable from its parent
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dungeonos_gates.cli import main

if __name__ == '__main__':
    sys.exit(main())
