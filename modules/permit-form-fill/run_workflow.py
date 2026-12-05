"""One command for the permit workflow, steps 1 to 4. Nothing is submitted, paid, signed or uploaded.

  1. project file   project_info.csv (key,value rows) prefills the interview
  2. interview      asks only what the file is missing, then reads everything back (or replays --answers)
  3. readiness      the level's script rooms, run offline: readiness, fill plan, guard, quote check, fill sheet, receipt
  4. PDF drafts     optional: hands the answers to the permit-form-fill PDF skill (form_fill.py), one DRAFT per form
  Steps 5 and 6 (portal fill by Portal Pilot, Portal Pilot Check) take the fill plan from step 3; not wired here yet.

Usage:
  python3 run_workflow.py --project project_info.csv --out OUTDIR [--answers replay.json] [--profile applicant.json]
                          [--form-fill SKILL_DIR --pdf MAP_NAME=BLANK.pdf ...]
The model rooms (second look at the scope) need the engine; run here they are skipped and the receipt says so.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[1] / 'engine' / 'dungeon_coordinator'
sys.path.insert(0, str(ENGINE / 'station_scripts'))
import permit_steps as ps  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


interview = _load('permit_interview', ENGINE / 'permit_interview.py')
sys.path.insert(0, str(ENGINE / 'program_lib'))
level = _load('permit_level', HERE / 'level.py')

# Interview field -> project_info.csv key, for handing answers to the PDF skill (inverse of the prefill map).
TO_PROJECT_KEYS = {field: key for key, field in interview.PROJECT_INFO_KEYS.items()}
# Interview answers the project file has no key for, passed to the PDF skill under these names.
EXTRA_KEYS = {'tax_account': 'tax_account', 'owner_email': 'owner_email'}

# Interview field -> Portal Pilot job key (Portal Pilot reads a flat job JSON; tests/test_mocks.py on the Dell).
PILOT_KEYS = {'address': 'street_address', 'tax_account': 'parcel_id', 'description': 'scope_summary',
              'est_cost': 'project_cost', 'mhic_number': 'mhic_license', 'agent_name': 'applicant_name',
              'agent_email': 'applicant_email', 'owner_name': 'owner_name', 'owner_email': 'owner_email',
              'owner_phone': 'owner_phone', 'area_sqft': 'work_area_sf', 'contractor_name': 'contractor_name'}


def pilot_job(facts: dict) -> dict:
    """The job file Portal Pilot fills from. Only values that passed the interview's checks; no guesses."""
    answers = facts['answers']
    job = {PILOT_KEYS[k]: v for k, v in answers.items() if k in PILOT_KEYS and isinstance(v, str) and v}
    job['jurisdiction'] = 'City of Rockville, MD'
    job['work_type'] = ', '.join(answers.get('work_kinds') or [])
    job['project_name'] = (answers.get('address') or 'Permit') + ' - Residential permit'
    return job


def pdf_sets(facts: dict) -> list:
    import re as _re
    sets = []
    for field, key in {**TO_PROJECT_KEYS, **EXTRA_KEYS}.items():
        value = facts['answers'].get(field)
        if isinstance(value, str) and value and value != 'TBD':
            sets += ['--set', f'{key}={value}']
    digits = _re.sub(r'[^0-9]', '', str(facts['answers'].get('owner_phone') or ''))
    if len(digits) == 10:
        sets += ['--set', f'owner_phone_area={digits[:3]}', '--set', f'owner_phone_prefix={digits[3:6]}',
                 '--set', f'owner_phone_line={digits[6:]}']
    return sets


def run_level(facts: dict, work: Path) -> dict:
    """Run every script room in map order, each sealed to its declared reads. Returns {path: text}."""
    root = work / 'room'
    (root / 'in').mkdir(parents=True, exist_ok=True)
    (root / 'out').mkdir(exist_ok=True)
    (root / 'in' / 'permit-facts.json').write_text(json.dumps(facts, indent=1, ensure_ascii=False), encoding='utf-8')
    skipped = []
    for room in level.m.module()['rooms']:
        if not room.get('station_id'):
            skipped.append(room['id'])
            continue
        text = ps.run(room['station_id'], root)
        for check in room.get('checks', []):
            if not _lock_ok(check, text):
                raise SystemExit(f"stopped: room {room['id']} refused by its lock {check['kind']}")
        (root / room['outputs'][0]).write_text(text, encoding='utf-8')
    out = {str(p.relative_to(root)): p.read_text(encoding='utf-8') for p in (root / 'out').iterdir()}
    out['_skipped_model_rooms'] = skipped
    return out


def _lock_ok(check, text):
    import re
    kind, expected = check['kind'], check['expected']
    if kind == 'regex_match':
        return re.search(expected['pattern'], text) is not None
    value = json.loads(text)
    if kind == 'json_subset':
        return all(value.get(k) == v for k, v in expected.items())
    if kind == 'json_type_map':
        types = {'string': str, 'array': list, 'object': dict, 'integer': int}
        return all(isinstance(value.get(k), types[t]) and not isinstance(value.get(k), bool) for k, t in expected.items())
    if kind == 'json_one_of':
        return value.get(expected['key']) in expected['allowed']
    return False


def interview_facts(project_text, answers, profile):
    state = interview.new_state(interview.prefill_from_project_info(project_text) if project_text else None, profile)
    replay = list(answers) if answers is not None else None
    while True:
        q = interview.next_question(state)
        if 'id' not in q:
            return q
        if replay is None:
            print('\n' + q['ask'] + (f" ({q['warning']})" if q.get('warning') else ''))
            for row in q.get('readback') or []:
                print(f"  - {row['ask']} -> {row['value']} ({row['from']})")
            for n, option in enumerate(q.get('options') or [], 1):
                print(f'  {n}. {option}')
            typed = input('> ').strip()
            options = q.get('options') or []
            picks = [options[int(p) - 1] for p in typed.replace(',', ' ').split() if p.isdigit() and 0 < int(p) <= len(options)]
            value = picks if q['type'] == 'multi' else (picks[0] if picks else typed)
            result = interview.answer(state, q['id'], value)
            if q['id'] == '_confirm' and value == interview.CONFIRM[1]:
                interview.change(state, input('Which answer (field id)? ').strip())
            if result['why']:
                print('  ' + result['why'])
            continue
        if not replay:
            raise SystemExit(f"stopped: the replay has no answer for {q['id']}")
        qid, value = replay.pop(0)
        if qid != q['id']:
            raise SystemExit(f"stopped: the replay answers {qid} but the open question is {q['id']}")
        result = interview.answer(state, qid, value, keep=True)
        if not result['accepted']:
            raise SystemExit(f"stopped: {qid}: {result['why']}")


def pdf_drafts(facts, form_fill_dir, pdfs, project, out_dir):
    """Call the PDF skill once per form. Returns rows of {form, ok, output, log}."""
    script = Path(form_fill_dir) / 'scripts' / 'form_fill.py'
    rows = []
    sets = pdf_sets(facts)
    for pair in pdfs:
        name, _, blank = pair.partition('=')
        map_file = Path(form_fill_dir) / 'maps' / f'{name}.json'
        if not map_file.is_file():
            map_file = HERE / 'pdf-maps' / f'{name}.json'
        target = Path(out_dir) / f'{name} DRAFT.pdf'
        if not map_file.is_file() or not Path(blank).is_file():
            rows.append({'form': name, 'ok': False, 'output': None, 'log': 'map or blank form not found'})
            continue
        cmd = [sys.executable, str(script), 'fill', blank, '--map', str(map_file), '--out', str(target)]
        if project:
            cmd += ['--project', str(project)]
        done = subprocess.run(cmd + sets, capture_output=True, text=True, timeout=300)
        rows.append({'form': name, 'ok': done.returncode == 0, 'output': str(target) if done.returncode == 0 else None,
                     'log': (done.stdout + done.stderr)[-2000:]})
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Permit workflow, steps 1-4. Never submits, pays, signs or uploads.')
    parser.add_argument('--project', help='project_info.csv')
    parser.add_argument('--answers', help='JSON list of [question id, value] pairs to replay instead of asking')
    parser.add_argument('--profile', help='applicant profile JSON kept on this machine')
    parser.add_argument('--out', required=True)
    parser.add_argument('--form-fill', help='folder of the permit-form-fill PDF skill')
    parser.add_argument('--pdf', action='append', default=[], help='MAP_NAME=BLANK.pdf, once per form')
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    project_text = Path(args.project).read_text(encoding='utf-8-sig') if args.project else None
    answers = json.loads(Path(args.answers).read_text()) if args.answers else None
    profile = json.loads(Path(args.profile).read_text()) if args.profile else None
    steps = {'project_file': 'read' if project_text else 'none given'}

    ended = interview_facts(project_text, answers, (profile or {}).get('applicant', profile))
    if ended.get('exit'):
        (out / 'module-candidate.json').write_text(json.dumps(ended['log'], indent=1) + '\n')
        print('stopped:', ended['why'], '(logged as a module candidate)')
        return 3
    facts = ended['facts']
    (out / 'permit-facts.json').write_text(json.dumps(facts, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    steps['interview'] = 'confirmed by owner' if facts['confirmed_by_owner'] else 'not confirmed'

    wrote = run_level(facts, out)
    for name in ('out/fill-sheet.md', 'out/fill-plan.json', 'out/receipt.json', 'out/readiness.json'):
        (out / Path(name).name).write_text(wrote[name], encoding='utf-8')
    receipt = json.loads(wrote['out/receipt.json'])
    steps['readiness'] = {'ready_for_owner_review': receipt['ready_for_owner_review'], 'missing': receipt['missing'],
                          'suspect': receipt['suspect'], 'second_look': 'skipped (needs the engine)'}

    if args.form_fill and args.pdf:
        steps['pdf_drafts'] = pdf_drafts(facts, args.form_fill, args.pdf, args.project, out)
    else:
        steps['pdf_drafts'] = 'not asked for'
    job = pilot_job(facts)
    (out / 'portal-job.json').write_text(json.dumps(job, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    steps['portal_fill'] = ('portal-job.json written for Portal Pilot: portal_run with this job on the mgo-rockville map; '
                            'it stops before Submit, then Portal Pilot Check reviews the run')
    workflow = {'submit': False, 'pay': False, 'sign': False, 'upload': False, 'steps': steps,
                'next_for_owner': 'Review fill-sheet.md and any DRAFT PDFs. Sign, upload, submit and pay yourself.'}
    (out / 'workflow-receipt.json').write_text(json.dumps(workflow, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(workflow, indent=1, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
