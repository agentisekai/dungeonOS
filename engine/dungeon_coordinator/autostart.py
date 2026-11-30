"""Mac startup using the existing Hermes dashboard's approved launch path."""
from __future__ import annotations
from .install_defaults import launch_label, log_dirname, launch_tmpdir
import json
import os
from pathlib import Path
import shlex
import subprocess


def launch_agent(repo_root, user_home):
    repo_root, user_home = Path(repo_root), Path(user_home)
    command = 'exec ' + shlex.quote(str(repo_root / 'hermes-dungeon')) + ' boot --port 8090'
    bridge = 'ObjC.import("stdlib"); const status=$.system(' + json.dumps(command) + '); const sig=status & 127; $.exit(status === -1 ? 1 : sig === 0 ? (status >> 8) & 255 : 128 + sig);'
    logs = user_home / 'Library/Logs' / log_dirname()
    return {'Label': launch_label(),
            'ProgramArguments': ['/usr/bin/osascript', '-l', 'JavaScript', '-e', bridge],
            'RunAtLoad': True, 'KeepAlive': True, 'ThrottleInterval': 10,
            'ExitTimeOut': 360, 'ProcessType': 'Background',
            'EnvironmentVariables': {'PATH': '/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin',
                'HERMES_HOME': str(repo_root / 'runner-data/home'),
                'TMPDIR': launch_tmpdir(repo_root)},
            'StandardOutPath': str(logs / 'bootstrap.stdout.log'),
            'StandardErrorPath': str(logs / 'bootstrap.stderr.log')}


def ensure_engine(config, *, run=subprocess.run):
    context = config['docker_context']
    probe = ['/opt/homebrew/bin/docker', '--context', context, 'image', 'inspect', config['docker_image']]
    if run(probe, capture_output=True, text=True, timeout=15).returncode == 0:
        return
    # Start only the already-used Colima profile; never change resources or restart a running VM.
    env = {**os.environ, 'COLIMA_HOME': config['colima_home']}
    start = run(['/opt/homebrew/bin/colima', 'start', '--profile', config['colima_profile']],
                env=env, capture_output=True, text=True, timeout=180)
    if start.returncode:
        raise RuntimeError('The configured container engine did not start; startup will retry')
    if run(probe, capture_output=True, text=True, timeout=15).returncode:
        raise RuntimeError('The pinned room image is not available; startup will retry')
