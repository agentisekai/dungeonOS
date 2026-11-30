#!/usr/bin/env python3
"""Check that an installed dungeonOS runs the engine in this repository.

    python3 tools/verify_install.py                 # fingerprint of this repository's engine, kernel and modules
    python3 tools/verify_install.py ~/dungeonos     # ... and compare it, file by file, with an install

The installers carry the folders engine/, kernel/ and modules/ of this repository unchanged. Every file's SHA-256 is
in SOURCE-MANIFEST.sha256; the engine fingerprint (`engine_id` in BUILD.json, also printed by `dungeonos version`
as part of the build) is the SHA-256 of that list. Standard library only."""
import hashlib
import json
import sys
from pathlib import Path

PARTS = ('engine', 'kernel', 'modules')


def listing(root):
    rows = []
    for path in sorted(root.rglob('*')):
        rel = path.relative_to(root)
        if path.is_file() and rel.parts[0] in PARTS and '__pycache__' not in rel.parts:
            rows.append((hashlib.sha256(path.read_bytes()).hexdigest(), rel.as_posix()))
    return rows


def fingerprint(rows):
    return hashlib.sha256('\n'.join(f'{digest}  {rel}' for digest, rel in rows).encode()).hexdigest()[:12]


def main():
    repo = Path(__file__).resolve().parent.parent
    mine = listing(repo)
    declared = json.loads((repo / 'BUILD.json').read_text())['engine_id']
    print(f'this repository: {len(mine)} files, engine fingerprint {fingerprint(mine)} (BUILD.json says {declared})')
    ok = fingerprint(mine) == declared
    if len(sys.argv) > 1:
        app = Path(sys.argv[1]).expanduser() / 'app'
        theirs = dict((rel, digest) for digest, rel in listing(app))
        ours = dict((rel, digest) for digest, rel in mine)
        differ = sorted(rel for rel in set(ours) | set(theirs) if ours.get(rel) != theirs.get(rel))
        installed = json.loads((app / 'BUILD.json').read_text()).get('engine_id')
        print(f'install at {app}: {len(theirs)} files, engine fingerprint {installed}; files that differ: {len(differ)}')
        for rel in differ[:40]:
            print('   ', rel, '(only here)' if rel not in theirs else '(only in the install)' if rel not in ours else '(changed)')
        ok = ok and not differ
    print('SAME ENGINE' if ok else 'NOT THE SAME')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
