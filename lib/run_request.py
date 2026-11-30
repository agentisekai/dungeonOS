#!/usr/bin/env python3
"""Send one request from the command line and bring the result back.

    run_request.py <install home> "<request>" [--file PATH ...] [--plan-only] [--module ID] [--no-wait]
    run_request.py <install home> --read <id>
    run_request.py <install home> --list

The request goes through the same door the plugin uses. Pathfinder reads it, picks the route through the installed
modules, a local model answers in the sealed rooms, every gate decides, and the result comes back here. With
--module the named module is run directly. Files given with --file are sent as the material under the request.
A run that does not clear is reported as not cleared, with the room and the check that stopped it; it is never
shown as done. Standard library only."""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def main():
    args = sys.argv[1:]
    home = Path(args.pop(0)).expanduser().resolve()
    settings = json.loads((home / 'settings.json').read_text())
    base = f"http://127.0.0.1:{settings['port']}"

    def http(method, path, payload=None, timeout=120):
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(base + path, data=data, method=method,
                                         headers={'Content-Type': 'application/json', 'X-Dungeon-Request': '1'})
        try:
            return json.loads(urllib.request.urlopen(request, timeout=timeout).read())
        except urllib.error.HTTPError as error:
            body = error.read().decode(errors='replace')
            try:
                said = json.loads(body).get('error') or body
            except ValueError:
                said = body
            raise SystemExit(f'the engine refused ({error.code}): {str(said)[:600]}')
        except OSError as error:
            raise SystemExit(f'the engine does not answer on {base} ({error}). Start it with: dungeonos start')

    def take(flag, has_value=True):
        found = []
        while flag in args:
            at = args.index(flag)
            args.pop(at)
            found.append(args.pop(at) if has_value else True)
        return found

    if take('--list', False):
        listed = http('GET', '/api/chat-door/modules')
        for module in listed.get('modules') or []:
            needs = ', '.join(module.get('needs') or []) or 'nothing'
            mark = ' [made by Pathfinder, untested]' if module.get('made_by_pathfinder') else ''
            print(f"  {module.get('module_id')}: {module.get('name')}{mark}")
            print(f"      {module.get('rooms', '?')} rooms; starts from: {needs}")
            if module.get('what_for'):
                print(f"      {module['what_for']}")
        print(f"{listed.get('count', len(listed.get('modules') or []))} modules")
        return 0

    read = take('--read')
    files, plan_only, module, no_wait = take('--file'), bool(take('--plan-only', False)), take('--module'), bool(take('--no-wait', False))
    if read:
        run_id = read[0]
    else:
        if len(args) != 1 or not args[0].strip():
            raise SystemExit('usage: dungeonos run "<request>" [--file PATH ...] [--plan-only] [--module ID] [--no-wait] | dungeonos run --read <id>')
        blocks = []
        for name in files:
            path = Path(name).expanduser()
            if not path.is_file():
                raise SystemExit(f'no such file: {name}')
            blocks.append(path.read_text(encoding='utf-8', errors='replace').strip())
        if module:
            started = http('POST', '/api/chat-door/run', {'module_id': module[0], 'request': args[0].strip(),
                                                          **({'material': '\n\n'.join(blocks)} if blocks else {})})
            run_id = started.get('request_id')
            print(f"started {module[0]}: run {run_id}" + ('' if started.get('tested', True) else ' (a Test run: this module has not passed its tests yet)'))
        else:
            text = args[0].strip() + ('\n\n' + '\n-----\n'.join(blocks) if blocks else '')
            started = http('POST', '/api/pathfinder/path', {'request': text, 'plan_only': plan_only})
            run_id = started.get('path_id')
            print(f'Pathfinder has it: path {run_id}')
        if not run_id:
            raise SystemExit('the engine gave no id back: ' + json.dumps(started)[:400])
        if no_wait:
            print(f'read it later with: dungeonos run --read {run_id}')
            return 0

    is_path = str(run_id).startswith('path_')
    seen, began, answer, last_state = -1.0, time.time(), {}, ''
    while True:
        answer = http('GET', ('/api/pathfinder/paths/' if is_path else '/api/chat-door/runs/') + urllib.parse.quote(str(run_id), safe=''))
        for line in answer.get('log') or []:  # the engine sends the last lines of the log; show each once, by its time
            if isinstance(line, dict) and float(line.get('t') or 0) > seen:
                seen = float(line.get('t') or 0)
                detail = ', '.join(f'{k}={str(v)[:70]}' for k, v in line.items() if k not in ('at', 't', 'event') and v not in (None, '', [], {}))
                print(f"  [{line.get('t', '')}s] {line.get('event', '')}" + (f': {detail[:200]}' if detail else ''), flush=True)
        state = str(answer.get('state') or answer.get('status') or '')
        if not is_path and state != last_state:
            done = answer.get('rooms_cleared')
            print(f'  {state}' + (f', {done} rooms cleared' if done not in (None, '') else ''), flush=True)
            last_state = state
        ended = ('result' in answer) if is_path else state.upper() in ('CLEARED', 'STOPPED', 'ANDON', 'FAILED', 'HELD', 'NEEDS_INPUT', 'NOT_STARTED')
        if ended or read:
            break
        if time.time() - began > 3600:
            print('still running after an hour; read it later with: dungeonos run --read ' + str(run_id))
            return 0
        time.sleep(4)

    state = str(answer.get('state') or answer.get('status') or 'unknown')
    if is_path and 'result' not in answer:
        print(f'\nstill running ({state}); read it again with: dungeonos run --read {run_id}')
        return 0
    cleared = state.upper() == 'CLEARED'
    print()
    print(('CLEARED' if cleared else 'NOT CLEARED') + f': {state}')
    if is_path:
        made = answer.get('result') or {}
        if answer.get('words'):
            print('\n' + str(answer['words'])[:6000])
        for key in ('finish_line', 'kept', 'module_made', 'stop_report', 'why', 'needs', 'untested', 'drafted', 'job_id', 'run_id'):
            value = made.get(key)
            if value not in (None, '', [], {}):
                print(f"  {key}: {(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str))[:900]}")
        print(f"\nrecord: {home / 'data' / 'runtime' / 'pathfinder' / 'paths' / str(run_id)}")
        print(f'(read it again: dungeonos run --read {run_id})')
        return 0 if cleared else 5
    for key in ('route', 'modules', 'finish_line', 'plan', 'rooms_cleared', 'rooms', 'kept', 'untested', 'marks', 'why', 'stop_report', 'stopped_at',
                'held', 'another_route', 'job_id', 'run_id', 'request_id', 'files', 'result_files'):
        value = answer.get(key)
        if value not in (None, '', [], {}):
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
            print(f'  {key}: {text[:900]}')
    piece = answer.get('piece') or answer.get('result') or answer.get('pieces')
    if piece not in (None, '', [], {}):
        print('\n' + (piece if isinstance(piece, str) else json.dumps(piece, indent=1, ensure_ascii=False, default=str))[:6000])
    job = answer.get('job_id')
    if job:
        print(f"\noutputs: {home / 'data' / 'runtime' / 'jobs' / str(job)}")
    print(f'(the whole record: dungeonos run --read {run_id})')
    return 0 if cleared else 5


if __name__ == '__main__':
    sys.exit(main())
