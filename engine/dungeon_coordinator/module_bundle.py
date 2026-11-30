"""A module as one file: export a saved level with everything it needs, inspect a bundle, install one.

    python -m dungeon_coordinator.module_bundle export  <boards folder> <level id> <out folder> [--notes <folder>]
    python -m dungeon_coordinator.module_bundle inspect <bundle.dungeon.zip>
    python -m dungeon_coordinator.module_bundle install <bundle.dungeon.zip> <boards folder> [--replace] [--run-tests]

Installing never runs code from the bundle (see apply_module_bundle.py for the reasons); its script rooms run
only inside the room sandbox when the level is run. A level that is installed is marked untested.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

FORMAT = 'dungeon-module/1'
_NOTES = ('DESIGN.md', 'COVERAGE.md', 'PLAYTEST.md', 'REVIEW-RESPONSE.md', 'REQUEST.txt', 'test_steps.py')
_SAFE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,199}')
_RUN_FIELDS = ('revision_id', 'updated_at', 'telemetry')


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _lock_kinds(level: dict) -> list[str]:
    kinds = set()
    for room in level.get('rooms') or []:
        for check in room.get('checks') or []:
            kinds.add(str(check.get('kind')))
        for rule in room.get('constraints') or []:
            kinds.add(str((rule.get('check') or {}).get('kind')))
    return sorted(kinds)


def _clean_level(level: dict) -> dict:
    """The level without what belongs to one console's history: revision ids, timestamps, run counters."""
    clean = {key: value for key, value in level.items() if key not in _RUN_FIELDS}
    clean['rooms'] = [{key: value for key, value in room.items() if key not in _RUN_FIELDS} for room in level.get('rooms') or []]
    return clean


def export(boards: Path, level_id: str, out: Path, notes: Path | None = None) -> Path:
    from .stations import STATIONS
    from .module_provenance import MODULE_PROVENANCE
    level = _clean_level(json.loads((Path(boards) / f'{level_id}.json').read_text(encoding='utf-8')))
    files: dict[str, bytes] = {'level.json': (json.dumps(level, ensure_ascii=False, indent=1, sort_keys=True) + '\n').encode('utf-8')}
    stations = []
    for station_id in sorted({room['station_id'] for room in level['rooms'] if room.get('station_id')}):
        meta = STATIONS.get(station_id)
        if meta is None:
            raise ValueError(f'the level uses a script room this engine does not have: {station_id}')
        script = Path(meta['script_file'])
        files.setdefault('scripts/' + script.name, script.read_bytes())
        stations.append({'station_id': station_id, 'label': meta.get('label', ''), 'description': meta.get('description', ''),
                         'script_file': script.name, 'required_inputs': list(meta['required_inputs']), 'default_output': meta['default_output']})
    if notes is not None and Path(notes).is_dir():
        for name in _NOTES:
            if (Path(notes) / name).is_file():
                files['notes/' + name] = (Path(notes) / name).read_bytes()
        for sample in sorted(Path(notes).glob('sample-*')):
            if sample.is_file() and sample.stat().st_size <= 64 * 1024:
                files['notes/' + sample.name] = sample.read_bytes()  # the builder's made-up sample, never a real job's file
    pack = str(level.get('dungeon_id') or level_id)
    credit = next((value for key, value in MODULE_PROVENANCE.items() if key.replace('-', '_') in pack), None)
    manifest = {
        'format': FORMAT, 'level_id': pack, 'label': level.get('label', ''), 'what_for': level.get('what_for', ''),
        'rooms': len(level['rooms']), 'script_rooms': len(stations), 'model_rooms': sum(1 for room in level['rooms'] if not room.get('station_id')),
        'needs_from_owner': sorted({path for room in level['rooms'] for path in room.get('inputs') or []
                                    if str(path).startswith('in/') and path != 'in/task.txt'}),
        'locks_used': _lock_kinds(level), 'stations': stations, 'credit': credit,
        'exported_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'tested': False,
        'files': {name: {'sha256': _sha(data), 'bytes': len(data)} for name, data in sorted(files.items())},
    }
    Path(out).mkdir(parents=True, exist_ok=True)
    target = Path(out) / f'{pack}.dungeon.zip'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=1) + '\n')
        for name, data in sorted(files.items()):
            bundle.writestr(name, data)
    return target


def inspect(bundle_path: Path) -> dict:
    """Read a bundle and check it against its own contents list. Nothing is installed or run."""
    problems = []
    with zipfile.ZipFile(bundle_path) as bundle:
        names = [name for name in bundle.namelist() if not name.endswith('/')]
        if 'manifest.json' not in names:
            raise ValueError('not a module bundle: no manifest.json')
        manifest = json.loads(bundle.read('manifest.json').decode('utf-8'))
        if manifest.get('format') != FORMAT:
            raise ValueError(f"unknown bundle format: {manifest.get('format')!r}")
        listed = manifest.get('files') or {}
        for name in names:
            if name == 'manifest.json':
                continue
            if not _SAFE.fullmatch(name) or '..' in name.split('/'):
                problems.append(f'unsafe file name: {name[:80]}')
            elif name not in listed:
                problems.append(f'file not in the contents list: {name}')
            elif _sha(bundle.read(name)) != listed[name].get('sha256'):
                problems.append(f'file changed since export: {name}')
        problems += [f'listed file is missing: {name}' for name in listed if name not in names]
        level = json.loads(bundle.read('level.json').decode('utf-8')) if 'level.json' in names else {}
    used = {room.get('station_id') for room in level.get('rooms') or [] if room.get('station_id')}
    carried = {row['station_id'] for row in manifest.get('stations') or []}
    return {'manifest': manifest, 'level': level, 'problems': problems, 'script_rooms_not_carried': sorted(used - carried)}


def install(bundle_path: Path, boards: Path, *, replace: bool = False, run_tests: bool = False) -> dict:
    from . import declarative_gates as gates
    from .stations import INSTALLED_DIR, STATIONS, _SCRIPTS_DIR, load_installed
    seen = inspect(bundle_path)
    manifest, level, problems = seen['manifest'], seen['level'], list(seen['problems'])
    missing_locks = [kind for kind in manifest.get('locks_used') or [] if kind not in gates._GATE_KINDS]
    if missing_locks:
        problems.append('this engine lacks locks the level uses: ' + ', '.join(missing_locks))
    with zipfile.ZipFile(bundle_path) as bundle:
        for row in manifest.get('stations') or []:
            code = bundle.read('scripts/' + row['script_file'])
            have = STATIONS.get(row['station_id'])
            if have is not None and Path(have['script_file']).is_file() and _sha(Path(have['script_file']).read_bytes()) != _sha(code):
                if not have.get('installed_from'):
                    # a built-in room of the same id: keep the engine's, unless its inputs differ
                    if tuple(have['required_inputs']) != tuple(row['required_inputs']) or have['default_output'] != row['default_output']:
                        problems.append(f"script room {row['station_id']} is built in here with different files")
                elif not replace:
                    problems.append(f"script room {row['station_id']} is already installed with different code (use --replace)")
        target = Path(boards) / f"{manifest['level_id']}.json"
        if target.exists() and not replace:
            problems.append(f"a level named {manifest['level_id']} is already saved here (use --replace)")
        for room in level.get('rooms') or []:
            try:
                gates.validate_checks(room.get('checks') or [], room.get('outputs') or [], inputs=room.get('inputs') or [])
                if room.get('constraints'):
                    gates.validate_constraints(room['constraints'], room.get('outputs') or [], room.get('inputs') or [])
            except ValueError as error:
                problems.append(f"room {room.get('id')}: its lock settings are refused here: {error}")
        if problems:
            return {'installed': False, 'problems': problems, 'level_id': manifest.get('level_id')}
        INSTALLED_DIR.mkdir(exist_ok=True)
        for row in manifest.get('stations') or []:
            have = STATIONS.get(row['station_id'])
            if have is not None and not have.get('installed_from'):
                continue
            (_SCRIPTS_DIR / row['script_file']).write_bytes(bundle.read('scripts/' + row['script_file']))
            (INSTALLED_DIR / f"{row['station_id']}.json").write_text(json.dumps(row, indent=1) + '\n', encoding='utf-8')
        level = {**level, 'installed_from_bundle': Path(bundle_path).name, 'bundle_sha256': _sha(Path(bundle_path).read_bytes())}
        for room in level.get('rooms') or []:
            room.pop('qualification', None)  # whatever it passed elsewhere, it has not passed here
        target.write_text(json.dumps(level, ensure_ascii=False, indent=2), encoding='utf-8')
        tests = None
        if run_tests and 'notes/test_steps.py' in manifest.get('files', {}):
            import tempfile
            with tempfile.TemporaryDirectory(prefix='bundle-tests-') as folder:
                for name in manifest['files']:
                    if name.startswith(('notes/', 'scripts/')):
                        (Path(folder) / Path(name).name).write_bytes(bundle.read(name))
                ran = subprocess.run([sys.executable, '-I', 'test_steps.py'], cwd=folder, capture_output=True, text=True, timeout=300)
                tests = {'exit_code': ran.returncode, 'last_lines': ran.stdout.strip().splitlines()[-2:]}
    return {'installed': True, 'level_id': manifest['level_id'], 'rooms': manifest.get('rooms'), 'script_rooms_added': load_installed(),
            'tests': tests, 'note': 'saved as untested: its first run here is a Test run. Restart the service so it sees the new script rooms.'}


def main(argv: list[str]) -> int:
    if len(argv) >= 4 and argv[0] == 'export':
        notes = Path(argv[argv.index('--notes') + 1]) if '--notes' in argv else None
        print(export(Path(argv[1]), argv[2], Path(argv[3]), notes))
        return 0
    if len(argv) >= 2 and argv[0] == 'inspect':
        seen = inspect(Path(argv[1]))
        print(json.dumps({key: seen['manifest'].get(key) for key in ('level_id', 'label', 'what_for', 'rooms', 'script_rooms', 'model_rooms',
                                                                   'needs_from_owner', 'locks_used', 'credit', 'exported_at')}, indent=1))
        print('files:', len(seen['manifest'].get('files') or {}), '| problems:', seen['problems'] or 'none',
              '| script rooms not carried:', seen['script_rooms_not_carried'] or 'none')
        return 1 if seen['problems'] else 0
    if len(argv) >= 3 and argv[0] == 'install':
        result = install(Path(argv[1]), Path(argv[2]), replace='--replace' in argv, run_tests='--run-tests' in argv)
        print(json.dumps(result, indent=1))
        return 0 if result['installed'] else 1
    print(__doc__)
    return 2


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
