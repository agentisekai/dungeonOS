#!/usr/bin/env python3
"""Install the shipped modules and Test each one on this machine's model.

    install_modules.py <install home> [--no-test] [--only <pack>] [--again]

One step for all of them: a module's script rooms are already inside the engine of this bundle, so installing is
saving its level; nothing is restarted. Then each level is run once as a Test with its own made-up sample, because a
module may only be used normally after it has passed a Test on this engine and this model. A module whose Test
does not clear stays installed and is reported as not tested; it is not offered for normal use.
Results: <home>/data/modules-report.json. Re-runnable: a module already Tested on this build is skipped unless --again."""
import base64
import json
import sys
import time
import urllib.request
from pathlib import Path


def private_pack_rows(app):
    """Modules of private packs (a private repository checked out at <app>/private-packs, or the folders named in
    DUNGEONOS_PRIVATE_PACKS): <root>/packs/<pack>/module_row.json plus the level in <root>/packs/<pack>/module/."""
    import os
    raw = os.environ.get('DUNGEONOS_PRIVATE_PACKS')
    roots = [Path(item).expanduser() for item in raw.split(os.pathsep) if item] if raw else [app / 'private-packs']
    rows = []
    for root in roots:
        for row_file in sorted(root.glob('packs/*/module_row.json')):
            row = json.loads(row_file.read_text())
            row['folder'] = str(row_file.parent / 'module')
            rows.append(row)
    return rows


def main():
    home = Path(sys.argv[1]).expanduser().resolve()
    app, data = home / 'app', home / 'data'
    settings = json.loads((home / 'settings.json').read_text())
    url = f"http://127.0.0.1:{settings['port']}"
    sys.path[:0] = [str(app / 'engine'), str(app / 'kernel')]
    from dungeon_coordinator.mcp2_server import DungeonOSMCP
    call = DungeonOSMCP(url, audit_dir=str(data / 'audit')).call
    built = json.loads((app / 'BUILD.json').read_text())
    build = built.get('engine_id') or built['build_id']  # Tests stand until the engine, kernel or modules change
    report_path = data / 'modules-report.json'
    report = json.loads(report_path.read_text()) if report_path.is_file() else {}
    if report.get('build_id') != build:
        report = {'build_id': build, 'model': settings['model'], 'modules': {}}
    modules = json.loads((app / 'modules' / 'modules.json').read_text())['modules']
    modules += private_pack_rows(app)
    only = sys.argv[sys.argv.index('--only') + 1] if '--only' in sys.argv else None
    before = (call('board_list', {}) or {}).get('active_dungeon_id')
    for module in sorted(modules, key=lambda m: m['rooms']):
        pack = module['pack']
        if module.get('kind') == 'grill':
            if not only or only == pack:
                try:
                    listed = json.loads(urllib.request.urlopen(urllib.request.Request(url + '/api/grill/modules', headers={'X-Dungeon-Request': '1'}), timeout=20).read())
                    there = pack in json.dumps(listed)
                except Exception:  # noqa: BLE001
                    there = False
                report['modules'][pack] = {'name': module['name'], 'rooms': module['rooms'], 'installed': there, 'tested': there, 'kind': 'grill',
                                           **({} if there else {'why': 'not listed by the engine as a Grill Me module'})}
                report_path.write_text(json.dumps(report, indent=1))
                print(f"  {module['name']}: " + ('listed as a Grill Me module (preview; it has no first-run Test of its own)' if there else 'NOT listed by the engine'), flush=True)
            continue
        if only and pack != only:
            continue
        folder = Path(module['folder']) if module.get('folder') else app / 'modules' / pack
        row = report['modules'].get(pack) or {}
        if row.get('tested') and '--again' not in sys.argv:
            print(f"  {module['name']}: already Tested on this build")
            continue
        level = json.loads((folder / 'level.json').read_text())
        row = {'name': module['name'], 'level_id': level['dungeon_id'], 'rooms': module['rooms'], 'installed': False, 'tested': False}
        report['modules'][pack] = row
        try:
            call('board_save', {'payload': level})
            row['installed'] = True
        except Exception as error:  # noqa: BLE001
            row['why'] = 'could not be saved: ' + str(error)[:400]
            print(f"  {module['name']}: NOT INSTALLED: {row['why']}")
            report_path.write_text(json.dumps(report, indent=1))
            continue
        if '--no-test' in sys.argv:
            print(f"  {module['name']}: installed ({module['rooms']} rooms), not tested")
            report_path.write_text(json.dumps(report, indent=1))
            continue
        try:
            call('board_open', {'board_id': level['dungeon_id']})
            current = call('board_get', {})
            name = module['bind_as'].rsplit('/', 1)[-1]
            prepared = call('dungeon_prepare', {
                'mode': 'test', 'prompt': (folder / 'REQUEST.txt').read_text().strip(), 'board_id': current['dungeon_id'],
                'board_revision_id': current['revision_id'],
                'attachments': [{'name': name, 'base64': base64.b64encode((folder / module['sample']).read_bytes()).decode()}],
                'attachment_bindings': {name: module['bind_as']}})
            if prepared.get('blockers') or prepared.get('state') != 'PREPARED':
                raise RuntimeError('not prepared: ' + str(prepared.get('blockers') or prepared.get('missing_inputs') or prepared.get('state'))[:400])
            began = time.time()
            request = urllib.request.Request(url + '/api/requests/run', data=json.dumps({'request_id': prepared['request_id']}).encode(),
                                             headers={'Content-Type': 'application/json', 'X-Dungeon-Request': '1'}, method='POST')
            try:
                urllib.request.urlopen(request, timeout=1800).read()
            except Exception as error:  # noqa: BLE001  a long admission can outlive the call; the job is looked up below
                row['run_call'] = str(error)[:200]
            job = None
            for _ in range(180):
                asked = call('dungeon_request', {'request_id': prepared['request_id']})
                job = asked.get('job_id') or (asked.get('request') or {}).get('job_id')
                if job:
                    break
                time.sleep(2)
            if not job:
                raise RuntimeError('the Test was not admitted: no job was created')
            row.update(job=job, admit_seconds=round(time.time() - began, 1))
            started, status = time.time(), None
            while time.time() - started < 2400:
                answer = call('dungeon_job', {'job_id': job})
                status = (answer.get('job') or answer).get('status')
                if status in ('CLEARED', 'ANDON', 'FAILED'):
                    break
                time.sleep(3)
            row.update(status=status, run_seconds=round(time.time() - started, 1), tested=status == 'CLEARED')
            if status != 'CLEARED':
                row['why'] = str(((call('dungeon_job', {'job_id': job}).get('job') or {}).get('andon_reason')) or status)[:400]
        except Exception as error:  # noqa: BLE001
            row['why'] = str(error)[:400]
        report_path.write_text(json.dumps(report, indent=1))
        print(f"  {module['name']}: " + (f"Tested, {module['rooms']} rooms cleared in {row.get('run_seconds')} s (wait {row.get('admit_seconds')} s)"
                                          if row['tested'] else f"installed, Test did NOT clear: {row.get('why')}"), flush=True)
    if before:
        try:
            call('board_open', {'board_id': before})
        except Exception:  # noqa: BLE001
            pass
    rows = list(report['modules'].values())
    print(f"modules: {sum(1 for r in rows if r.get('installed'))} installed, {sum(1 for r in rows if r.get('tested'))} Tested, of {len(modules)} shipped")
    sys.exit(0 if '--no-test' in sys.argv or all(r.get('tested') for r in rows) else 3)


if __name__ == '__main__':
    main()
