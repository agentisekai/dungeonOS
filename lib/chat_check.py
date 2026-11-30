#!/usr/bin/env python3
"""Check that chat with Fox works on this install: chat_check.py <install home> [--pathfinder-off-expected]

Starts a conversation the way the console does and sends two messages:
  1. the request of a shipped module, without its file: Fox should name that module and ask for the file;
  2. a job no shipped module does: with Pathfinder on, Fox answers a small job itself or offers Pathfinder, labelled unfinished;
     with Pathfinder off, Fox should say nothing was started and that Pathfinder is switched off.
Nothing is asserted about the quality of an answer; this proves the door answers and routes. Prints what Fox said
and how long the first word took. Exit 0 when both replies arrived and routed as expected. Standard library only."""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path


def main():
    home = Path(sys.argv[1]).expanduser().resolve()
    settings = json.loads((home / 'settings.json').read_text())
    base = f"http://127.0.0.1:{settings['port']}"
    off = str(settings.get('pathfinder', 'on')).lower() in ('off', 'false', 'no', '0')

    def http(path, payload=None, timeout=600):
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(base + path, data=data, headers={'Content-Type': 'application/json', 'X-Dungeon-Request': '1'},
                                         method='GET' if data is None else 'POST')
        try:
            return json.loads(urllib.request.urlopen(request, timeout=timeout).read())
        except urllib.error.HTTPError as error:
            return {'http_error': error.code, 'body': error.read().decode(errors='replace')[:400]}
        except Exception as error:  # noqa: BLE001
            return {'error': str(error)[:300]}

    modules = json.loads((home / 'app' / 'modules' / 'modules.json').read_text())['modules']
    smallest = min(modules, key=lambda m: m['rooms'])
    asks = [('a shipped module should catch this', (home / 'app' / 'modules' / smallest['pack'] / 'REQUEST.txt').read_text().strip()),
            ('no shipped module does this', 'Write a four-line poem about a lighthouse keeper who collects clocks.')]
    conversation = http('/api/conversations/start', {})
    cid = conversation.get('conversation_id')
    if not cid:
        print('chat check: no conversation could be started:', conversation)
        return 1
    good = 0
    for index, (why, message) in enumerate(asks):
        if index:  # a fresh conversation: in the first one Fox is waiting for the module's file and would take this as it
            cid = http('/api/conversations/start', {}).get('conversation_id') or cid
        began = time.time()
        reply = http('/api/conversations/message', {'conversation_id': cid, 'turn_id': 'turn_' + uuid.uuid4().hex, 'message': message, 'mode': 'dungeon'})
        first = round(time.time() - began, 1)
        said = str(reply.get('reply') or reply)
        later = []
        if 'One moment' in said or (index == 1 and not off):  # Fox said it is still looking: wait for what it says next
            seen = len((http('/api/conversations/' + cid).get('messages') or []))
            while time.time() - began < 150:
                time.sleep(5)
                messages = http('/api/conversations/' + cid).get('messages') or []
                if len(messages) > seen:
                    later = [str(m.get('content') or '') for m in messages[seen:]]
                    break
        everything = ' '.join([said] + later)
        if index == 0:
            ok = smallest['name'].split(' (')[0].lower() in everything.lower()
        elif off:
            ok = 'switched off' in everything and smallest['name'].split(' (')[0].lower() not in said.lower().split('saved modules')[0]
        else:
            # either Fox answers a small job itself, or it offers Pathfinder and says it is unfinished; never a module
            offered = 'Pathfinder' in everything and str(settings.get('pathfinder_label') or 'Pathfinder')[:40] in everything
            ok = ' fits' not in everything and (offered or 'Pathfinder' not in everything) and len(said) > 20
        good += ok
        print(f"\n[{why}] first reply after {first} s; routed as expected: {'yes' if ok else 'NO'}")
        print('  you: ' + message[:200])
        print('  Fox: ' + said[:700].replace('\n', '\n       '))
        for text in later:
            print('  Fox, later: ' + text[:700].replace('\n', '\n       '))
    print(f'\nchat check: {good} of {len(asks)} replies arrived and routed as expected')
    return 0 if good == len(asks) else 4


if __name__ == '__main__':
    sys.exit(main())
