#!/usr/bin/env python3
"""Turn the one settings file into what the engine and systemd read.

    apply_settings.py <install home> [--print]

Reads <home>/settings.json and writes:
  <home>/data/config/config.json                the engine's own configuration (generated; edit settings.json instead)
  <home>/data/units/<service>.service           the engine service
  <home>/data/units/<service>-cleanup.{service,timer}
  <home>/data/units/<service>-model-link-<name>.service   one per approved machine that serves a model

Every location is a setting and the default is this machine. The engine itself only ever talks to 127.0.0.1:
a model on another approved machine is reached through a link this file sets up, never by a remote address in
the engine's configuration. The caller (setup.sh or `dungeonos apply`) copies the units into systemd.
Standard library only."""
import getpass
import hashlib
import json
import re
import sys
from pathlib import Path

DEFAULTS = {
    'port': 8090,
    'service': 'dungeonos',
    'database': 'dungeonos',
    'instance_name': 'dungeonos-local',   # the name this install's conversations are archived under
    'postgres_port': 5432,
    'model_server': 'http://127.0.0.1:11434',   # or "machine:<name>" for an approved machine below
    'model': 'gpt-oss:20b',
    'model_think': 'low',
    'model_context_tokens': 8192,
    'model_output_tokens': 4096,
    'model_calls_at_once': 2,
    'rooms_in_motion': 4,
    'standing_rooms': 100,
    'work_folders': [],            # folders Fox may read and write; empty means <home>/data/work
    'pathfinder': 'on',            # "on" or "off". On: offered when no module fits, labelled unfinished, starts on a yes
    'pathfinder_offer': True,      # False: Pathfinder starts by itself when no module fits
    'pathfinder_planner': 'rooms',  # who plans for Pathfinder: "rooms" (small rooms on the local model), a name from pathfinder_planners, or a model name
    'pathfinder_planners': {},     # planners that can be chosen: a command (for example a signed-in agent's command line) or a model route
    'pathfinder_planner_sees': 'request+menu',  # what the planner is shown: "request", "request+menu" or "request+menu+documents"
    'plugin_tools': 'default',     # what the plugin serves: "default" (Pathfinder, modules, status), "all" (adds Fox), or "full" (every engine tool)
    'script_fixable_replies': True,  # a reply a script can put right is put right instead of refused
    'room_model': 'local-main',    # which model answers in rooms: local-main (your Ollama model) or a name from extra_models
    'reask_models': [],            # models a failed step may be re-asked on, in order: names from extra_models
    'extra_models': {},            # more model routes, by name: an Ollama model, or an agent you are signed in to
    'privacy_mode': 'off',         # "on": nothing may leave this machine, whatever a module or route says
    'front_door_picker': 'module', # how Fox picks: "module" is the scripted picker; "" is the older one
    'fox_small_just_answer': True, # a job too small for a module is answered in the conversation
    'picker_kept_paths': False,    # True: paths Pathfinder kept are offered as modules
    'front_door_choice_wait_sec': 5,  # how long Fox waits for your choice before it takes the obvious next step
    'harness_identity': 'stations_code_only',  # installing a module does not un-test the others
    'unobstructed_rooms': 'all',   # a refused room holds back only what depends on it: "all" runs, "test" runs only, or "" (stop at once)
    'start_at_failed_room': True,  # a run can be continued from the room that failed
    'pathfinder_label': 'Pathfinder is an unfinished alpha: it may fail or build something that is not right. Check what it makes; anything it saves is untested.',
    'web_lookup_domains': [],      # domains the Pathfinder researcher may read; empty keeps it off the web
    'console_hosts': [],           # the tailnet names of this machine the console answers to (behind `tailscale serve`)
    'machines': [],                # approved machines, see settings.example.json
    'cleanup': {'probe_days': 1, 'finished_job_days': 0},
    'docker_context': 'default',
}
NAME = re.compile(r'^[a-z0-9][a-z0-9-]{0,30}$')


def load(home):
    path = home / 'settings.json'
    given = json.loads(path.read_text()) if path.is_file() else {}
    settings = {**DEFAULTS, **given}
    settings['cleanup'] = {**DEFAULTS['cleanup'], **(given.get('cleanup') or {})}
    return settings


def model_endpoint(settings):
    """Where the engine reaches the model: always a 127.0.0.1 address."""
    server = str(settings['model_server']).strip()
    if server.startswith('machine:'):
        name = server.split(':', 1)[1]
        machine = next((m for m in settings['machines'] if m.get('name') == name and 'model' in (m.get('roles') or [])), None)
        if machine is None:
            raise SystemExit(f'settings: model_server names machine "{name}", which is not an approved machine with the role "model"')
        return f"http://127.0.0.1:{int(machine['local_port'])}"
    if not re.fullmatch(r'http://(127\.0\.0\.1|localhost|\[::1\]):\d{2,5}', server):
        raise SystemExit('settings: model_server must be http://127.0.0.1:<port> on this machine, or "machine:<name>" for an approved '
                         'machine. A model on another machine is reached through a link, never directly.')
    return server


def link_units(settings, home, user):
    units = {}
    for machine in settings['machines']:
        name = str(machine.get('name') or '')
        if not NAME.fullmatch(name):
            raise SystemExit(f'settings: machine name {name!r} must be lower-case letters, digits and dashes')
        if 'model' not in (machine.get('roles') or []):
            continue
        address, local, remote = str(machine['address']), int(machine['local_port']), int(machine.get('model_port', 11434))
        if machine.get('via', 'ssh') == 'ssh':
            target = (str(machine['ssh_user']) + '@' if machine.get('ssh_user') else '') + address
            run = (f'/usr/bin/ssh -N -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 '
                   f'-L 127.0.0.1:{local}:127.0.0.1:{remote} {target}')
        else:  # "tcp": a plain forward, only for a private network that already authenticates machines (a tailnet)
            run = f'{home}/python/bin/python3 {home}/app/lib/model_link.py --listen 127.0.0.1:{local} --to {address}:{remote}'
        units[f"{settings['service']}-model-link-{name}.service"] = f'''[Unit]
Description=DungeonOS model link to the approved machine "{name}"
After=network-online.target
Wants=network-online.target
[Service]
User={user}
ExecStart={run}
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
'''
    return units


def build(home, settings, user):
    version = (home / 'app' / 'VERSION').read_text().strip()
    data = home / 'data'
    work = [str(Path(p).expanduser()) for p in settings['work_folders']] or [str(data / 'work')]
    site = next((home / 'venv' / 'lib').glob('python3.*/site-packages/en_core_web_sm/en_core_web_sm-*'), None)
    extra = settings.get('extra_models') or {}
    known = {'local-main', *extra}
    room = str(settings.get('room_model') or 'local-main')
    planner = str(settings.get('pathfinder_planner_model') or '')  # the earlier name of this setting, still read
    reask = [str(name) for name in settings.get('reask_models') or []]
    for name in [room, *( [planner] if planner else [] ), *reask]:
        if name not in known:
            raise SystemExit(f'settings: model "{name}" is not local-main and is not defined in extra_models')
    config = {
        'kernel_root': str(home / 'app' / 'kernel'),
        'runtime_root': str(data / 'runtime'),
        'database': settings['database'],
        'schema': settings['database'],
        'docker_image': f'dungeonos-room:{version}',
        'docker_context': settings['docker_context'],
        'max_input_bytes': 4096,
        'station_max_input_bytes': 65536,
        'models': {'local-main': {
            'provider': 'ollama', 'model': settings['model'], 'endpoint': model_endpoint(settings), 'inference_enabled': True,
            'timeout_seconds': 300, 'think': settings['model_think'],
            'options': {'num_ctx': int(settings['model_context_tokens']), 'num_predict': int(settings['model_output_tokens'])}}},
        'default_model': room, 'designer_model': room, 'front_door_model': 'local-main',
        'fox_model': 'local-main', 'owl_model': 'local-main', 'jarvis_model': 'local-main',
        'front_door_picker': str(settings['front_door_picker']), 'fox_small_just_answer': settings['fox_small_just_answer'] is True,
        'pathfinder_offer': settings['pathfinder_offer'] is True, 'picker_kept_paths': settings['picker_kept_paths'] is True,
        'front_door_choice_wait_sec': int(settings['front_door_choice_wait_sec']), 'harness_identity': str(settings['harness_identity']),
        'phase_catalog_roots': [],
        'tailscale_hosts': list(settings['console_hosts']),
        'researcher_allowed_domains': list(settings['web_lookup_domains']),
        # chat needs its archive: conversations are saved in the install's own database (config/conversation_archive.sql)
        'chronicler': {'backend': 'provenance', 'enabled': True, 'database': settings['database'], 'instance_id': settings['instance_name']},
        'approved_work_roots': work,
        'room_escalation': {room: reask} if reask else {},
        # the settings the shipped modules were tested with
        'wave_workers': int(settings['rooms_in_motion']), 'fast_gates': True, 'runtime_identity_ttl_seconds': 60,
        'hot_rooms': int(settings['standing_rooms']), 'model_calls_at_once': int(settings['model_calls_at_once']),
        'level_store': 'shadow', 'shared_lock_library': True, 'fox_chat_fixes': True,
        # Pathfinder: one plain switch, and the label shown wherever it acts
        'pathfinder': 'off' if str(settings['pathfinder']).lower() in ('off', 'false', 'no', '0') else 'on',
        'pathfinder_label': str(settings['pathfinder_label']),
        'front_door_no_module': 'path',
    }
    if settings.get('unobstructed_rooms'):
        config['unobstructed_rooms'] = str(settings['unobstructed_rooms'])
    if settings.get('start_at_failed_room') is True:
        config['start_at_failed_room'] = True
    config['models'].update({str(name): dict(route) for name, route in extra.items()})
    if planner:
        config['path_planner_model'] = planner
    # the door the plugin and the command line use, and Pathfinder built to pick from the installed modules
    config.update(chat_door=True, pathfinder_design='scout_run', pathfinder_planner=str(settings.get('pathfinder_planner') or 'rooms'),
                  pathfinder_planner_sees=str(settings.get('pathfinder_planner_sees') or 'request+menu'))
    if settings.get('pathfinder_planners'):
        config['pathfinder_planners'] = dict(settings['pathfinder_planners'])
    if settings.get('script_fixable_replies') is True:
        config['script_fixable_replies'] = True
    if str(settings.get('privacy_mode', 'off')).lower() in ('on', 'true', 'yes', '1'):
        config['private_all'] = True
    if site is not None:
        digest = hashlib.sha256()
        for path in sorted(p for p in site.rglob('*') if p.is_file()):
            digest.update(path.relative_to(site).as_posix().encode() + b'\0' + path.read_bytes())
        config['privacy'] = {'vault_root': str(data / 'privacy-vault'),
                             'detector': {'model_path': str(site), 'model_sha256': digest.hexdigest(), 'score_threshold': 0.35}}
    service = settings['service']
    units = {f'{service}.service': f'''[Unit]
Description=DungeonOS engine and console (port {settings['port']})
After=network.target postgresql.service docker.service
StartLimitIntervalSec=120
StartLimitBurst=5
[Service]
User={user}
WorkingDirectory={home}/app/engine
Environment=PYTHONPATH={home}/app/engine:{home}/app/kernel
Environment=PATH={home}/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
Environment=PGPORT={int(settings['postgres_port'])}
ExecStart={home}/venv/bin/python -m dungeon_coordinator --config {data}/config/config.json serve --port {int(settings['port'])}
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
''', f'{service}-cleanup.service': f'''[Unit]
Description=DungeonOS clean-up of old probe folders
[Service]
Type=oneshot
User={user}
ExecStart={home}/python/bin/python3 {home}/app/lib/cleanup.py {home}
''', f'{service}-cleanup.timer': f'''[Unit]
Description=DungeonOS daily clean-up
[Timer]
OnCalendar=daily
Persistent=true
[Install]
WantedBy=timers.target
'''}
    units.update(link_units(settings, home, user))
    return config, units, work


def main():
    home = Path(sys.argv[1]).expanduser().resolve()
    settings = load(home)
    config, units, work = build(home, settings, getpass.getuser())
    if '--print' in sys.argv:
        print(json.dumps({'config': config, 'units': sorted(units)}, indent=1))
        return
    for folder in [home / 'data' / 'config', home / 'data' / 'runtime', home / 'data' / 'privacy-vault', home / 'data' / 'units',
                   *[Path(p) for p in work]]:
        folder.mkdir(parents=True, exist_ok=True)
    (home / 'data' / 'config' / 'config.json').write_text(json.dumps(config, indent=1) + '\n')
    for old in (home / 'data' / 'units').iterdir():
        old.unlink()
    for name, text in units.items():
        (home / 'data' / 'units' / name).write_text(text)
    (home / 'settings.json').write_text(json.dumps(settings, indent=1) + '\n')  # written back with every default visible
    print('settings applied:', len(units), 'units;', 'model at', config['models']['local-main']['endpoint'], '; console port', settings['port'])


if __name__ == '__main__':
    main()
