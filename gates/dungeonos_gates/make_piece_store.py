# SPDX-License-Identifier: MIT OR Apache-2.0
# Copyright (c) 2026 agentIsekai
"""Cut a source into pieces and write the store that the lock `json_pieces_match_store` reads.

A script room calls make_store(source_bytes) and writes the result as JSON beside the source:

    store = make_store(Path('in/source.txt').read_bytes(), mode='lines')
    Path('out/store.json').write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding='utf-8')

Or from the command line:  python make_piece_store.py SOURCE STORE [lines|sentences]

Every piece text is cut out of the source unchanged, so it occurs in the source byte for byte.
Standard library only.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys

_SENTENCE_END = re.compile(r'(?<=[.!?])\s+')


def make_store(source_bytes: bytes, mode: str = 'lines') -> dict:
    """{"source_sha256", "pieces": [{"id": "N1", "text", "sha256"}, ...]}; ids in order, empty lines skipped."""
    if mode not in ('lines', 'sentences'):
        raise ValueError("mode must be 'lines' or 'sentences'")
    text = bytes(source_bytes).decode('utf-8')
    texts = []
    for line in text.split('\n'):
        line = line.strip().strip('﻿').strip()
        if not line:
            continue
        parts = _SENTENCE_END.split(line) if mode == 'sentences' else [line]
        texts.extend(part.strip() for part in parts if part.strip())
    return {
        'source_sha256': hashlib.sha256(bytes(source_bytes)).hexdigest(),
        'pieces': [{'id': f'N{number}', 'text': piece, 'sha256': hashlib.sha256(piece.encode('utf-8')).hexdigest()}
                   for number, piece in enumerate(texts, 1)],
    }


if __name__ == '__main__':
    if len(sys.argv) not in (3, 4):
        sys.exit('usage: python make_piece_store.py SOURCE STORE [lines|sentences]')
    made = make_store(Path(sys.argv[1]).read_bytes(), sys.argv[3] if len(sys.argv) == 4 else 'lines')
    Path(sys.argv[2]).write_bytes(json.dumps(made, ensure_ascii=False, indent=1).encode('utf-8'))
    print(f"{len(made['pieces'])} pieces")
