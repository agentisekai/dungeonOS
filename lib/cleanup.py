#!/usr/bin/env python3
"""Clean-up rule for the runtime folder: cleanup.py <install home> [--dry-run] [--finished-job-days N]

What grows: every gate proof leaves a probe folder under runtime/designer/gate-probes (on the test machine 30 GB
in two days), and every job keeps its folder under runtime/jobs. Probe folders are scratch: nothing reads one
after its proof is done, so those older than cleanup.probe_days (default 1) are removed. Job folders are the
record of past levels and are never removed unless cleanup.finished_job_days is set above 0, and then only
jobs with nothing written for that many days. Run daily by the <service>-cleanup timer. Standard library only."""
import json
import shutil
import sys
import time
from pathlib import Path


def size(path):
    return sum(f.stat().st_size for f in path.rglob('*') if f.is_file() and not f.is_symlink())


def newest(path):
    stamp = path.stat().st_mtime
    for item in path.rglob('*'):
        try:
            stamp = max(stamp, item.lstat().st_mtime)
        except OSError:
            pass
    return stamp


def main():
    home = Path(sys.argv[1]).expanduser().resolve()
    dry = '--dry-run' in sys.argv
    settings = json.loads((home / 'settings.json').read_text()) if (home / 'settings.json').is_file() else {}
    rule = {'probe_days': 1, 'finished_job_days': 0, **(settings.get('cleanup') or {})}
    if '--finished-job-days' in sys.argv:
        rule['finished_job_days'] = float(sys.argv[sys.argv.index('--finished-job-days') + 1])
    runtime, now, freed, removed = home / 'data' / 'runtime', time.time(), 0, {'probes': 0, 'jobs': 0}
    for kind, folder, days in (('probes', runtime / 'designer' / 'gate-probes', float(rule['probe_days'])),
                               ('jobs', runtime / 'jobs', float(rule['finished_job_days']))):
        if not folder.is_dir() or (kind == 'jobs' and days <= 0):
            continue
        for item in sorted(folder.iterdir()):
            if not item.is_dir() or item.is_symlink() or now - newest(item) < days * 86400:
                continue
            freed += size(item)
            removed[kind] += 1
            if not dry:
                for part in [item, *item.rglob('*')]:  # sealed read-only by the engine; ours to remove
                    try:
                        if part.is_dir() and not part.is_symlink():
                            part.chmod(0o700)
                    except OSError:
                        pass
                shutil.rmtree(item, ignore_errors=True)
    print(f"clean-up{' (dry run)' if dry else ''}: {removed['probes']} probe folders, {removed['jobs']} job folders, {freed / 1e6:.0f} MB")


if __name__ == '__main__':
    main()
