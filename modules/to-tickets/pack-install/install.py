"""Install the To Tickets level (Grill Me's downstream module): python3 install.py <repo root> <config.json> [worker] [planner]

Re-runnable; registering again replaces what was there. Restart the engine afterwards (stations and config are read
at start). It does, and nothing else:
  1. copies tt_steps.py into <repo>/dungeon_coordinator/station_scripts/ and registers its script rooms in stations.py
  2. copies source/SKILL.md (Matt Pocock's to-tickets, MIT, pinned) and LICENSE into <runtime_root>/module-sources/to-tickets/
  3. adds that file to the library catalogue <runtime_root>/triage/catalog.json (kind skill, name to-tickets)
  4. writes the binding "to-tickets" under pathfinder_original_skills in the config; the first time, the config as it
     was is kept beside it as config.before-to-tickets.json
Worker and planner default to the config's default_model and designer_model."""
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
import spec  # noqa: E402


def register(text):
    anchor = "    'artifact-copy': {"
    assert text.count(anchor) == 1, 'stations.py anchor not found'
    text = re.sub(r"    'tt-[a-z0-9-]+': \{\n.*?\n    \},\n", '', text, flags=re.S)
    block = ''
    for sid, label, desc, inputs, out in spec.SCRIPTS:
        block += ("    '%s': {\n        'station_id': '%s',\n        'label': %r,\n        'description': %r,\n"
                  "        'script_file': _SCRIPTS_DIR / '%s',\n        'required_inputs': %r,\n        'default_output': '%s',\n    },\n"
                  ) % (sid, sid, 'To Tickets: ' + label, 'Deterministic offline step: ' + desc + ' No model.',
                       spec.SCRIPT, tuple(inputs), out)
    return text.replace(anchor, block + anchor, 1)


def main():
    repo, cfg_path = Path(sys.argv[1]) / 'dungeon_coordinator', Path(sys.argv[2]).resolve()
    cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
    worker = sys.argv[3] if len(sys.argv) > 3 else cfg['default_model']
    planner = sys.argv[4] if len(sys.argv) > 4 else cfg.get('designer_model', worker)
    for alias in (worker, planner):
        if alias not in cfg.get('models', {}):
            raise SystemExit('no model route named %r in %s' % (alias, cfg_path))
    raw = (here / 'source' / 'SKILL.md').read_bytes()
    if hashlib.sha256(raw).hexdigest() != spec.PIN:
        raise SystemExit('source/SKILL.md is not the pinned to-tickets source')
    shutil.copy(here / spec.SCRIPT, repo / 'station_scripts' / spec.SCRIPT)
    stations = repo / 'stations.py'
    stations.write_text(register(stations.read_text(encoding='utf-8')), encoding='utf-8')
    root = Path(cfg['runtime_root'])
    dest = root / 'module-sources' / 'to-tickets'
    dest.mkdir(parents=True, exist_ok=True)
    (dest / 'SKILL.md').write_bytes(raw)
    shutil.copyfile(here / 'source' / 'LICENSE', dest / 'LICENSE')
    cat_path = root / 'triage' / 'catalog.json'
    cat_path.parent.mkdir(parents=True, exist_ok=True)
    cat = json.loads(cat_path.read_text(encoding='utf-8')) if cat_path.is_file() else {'items': []}
    cat['items'] = [i for i in cat.get('items', []) if i.get('id') != spec.PIN[:16]]
    cat['items'].append({'id': spec.PIN[:16], 'kind': 'skill', 'name': 'to-tickets', 'source': str(dest / 'SKILL.md'),
                         'sha256': spec.PIN, 'bytes': len(raw)})
    cat_path.write_text(json.dumps(cat), encoding='utf-8')
    keep = cfg_path.with_name('config.before-to-tickets.json')
    if not keep.exists():
        keep.write_text(cfg_path.read_text(encoding='utf-8'), encoding='utf-8')
    cfg.setdefault('pathfinder_original_skills', {})['to-tickets'] = spec.binding(worker, planner)
    cfg_path.write_text(json.dumps(cfg, indent=1), encoding='utf-8')
    print('to-tickets installed | %d rooms (%d scripts) | worker %s | planner %s | restart the engine'
          % (len(spec.STEPS), len(spec.SCRIPTS), worker, planner))


if __name__ == '__main__':
    main()
