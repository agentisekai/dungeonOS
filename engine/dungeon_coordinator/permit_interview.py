"""The permit interview: a deterministic choose-your-own-adventure that runs before the Permit Form Fill level.

No model. The same answers always give the same questions in the same order. It opens with purpose (what the owner
wants to do), then place, then the form, then the form's own facts one at a time, skipping any whose condition is off
or that were already known, and ends with a read-back the owner confirms. Its output is in/permit-facts.json for the
level. A request it cannot serve ends in a module-candidate row (no personal data in it) instead of a guess.

    state = new_state()
    while True:
        q = next_question(state)          # {'id', 'ask', 'type', 'options', ...} or {'done': ...} or {'exit': ...}
        if 'id' not in q: break
        answer(state, q['id'], value)     # refuses a value outside the options; asks twice before keeping a SUSPECT

Command line:  python3 -m dungeon_coordinator.permit_interview [--answers answers.json] [--out in/permit-facts.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path

try:
    from .station_scripts.permit_steps import FORMS, YES_NO, as_list, condition_on, judge
except ImportError:  # run as a plain file
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'station_scripts'))
    from permit_steps import FORMS, YES_NO, as_list, condition_on, judge  # type: ignore

VERSION = 'permit-interview-1'

PURPOSES = {
    'Fill out a new permit application': 'fill',
    'Check whether I have everything before applying': 'check',
    'Something else about a permit': 'other',
}
# Place -> permit kind -> form id. A kind mapped to None is known but not built yet: it is logged as a candidate.
PLACES = {
    'City of Rockville, MD': {
        'Residential construction (new house, addition, alteration)': 'rockville-residential',
        'Deck, shed or tent': None,
        'Express permit (fence, HVAC or water heater, small accessory structure)': None,
    },
    'Washington, DC': {'Alteration and repair': None},
    "Prince George's County, MD": {'Residential building alteration': None},
    'Somewhere else': {},
}
OPENING = [
    {'id': '_purpose', 'ask': 'What do you want to do?', 'type': 'choice', 'options': list(PURPOSES)},
    {'id': '_place', 'ask': 'Where is the property?', 'type': 'choice', 'options': list(PLACES)},
    {'id': '_kind', 'ask': 'What kind of permit is it?', 'type': 'choice', 'options': None},
]
CONFIRM = ['Yes, these are right', 'Change one answer']


# project_info.csv keys (the Zorro project file, also read by the permit-form-fill PDF skill) -> interview field ids.
# Only keys whose meaning matches one field exactly; anything else is asked.
PROJECT_INFO_KEYS = {
    'site_address': 'address', 'owner_of_record': 'owner_name', 'client_rep_phone': 'owner_phone',
    'gc_firm': 'contractor_name', 'gc_license': 'mhic_number',
}


def prefill_from_project_info(text: str) -> dict:
    """key,value rows of a project_info.csv -> prefill answers. Blank values are skipped."""
    import csv
    import io
    out = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) >= 2 and row[0].strip() in PROJECT_INFO_KEYS and row[1].strip():
            out[PROJECT_INFO_KEYS[row[0].strip()]] = row[1].strip()
    if 'contractor_name' in out:
        out['contractor_known'] = 'Yes'
    return out


def new_state(prefill: dict | None = None, profile: dict | None = None) -> dict:
    """prefill: answers already known (from a project file); profile: applicant details kept on the owner's machine."""
    return {'version': VERSION, 'opening': {}, 'answers': {}, 'prefilled': sorted((prefill or {}).keys()),
            'pending_prefill': deepcopy(prefill or {}), 'profile': deepcopy(profile or {}), 'warned': {},
            'confirmed': False, 'changing': None, 'asked': []}


def _form_id(state):
    place, kind = state['opening'].get('_place'), state['opening'].get('_kind')
    return PLACES.get(place, {}).get(kind) if place and kind else None


def _fields(state):
    form_id = _form_id(state)
    return FORMS[form_id]['fields'] if form_id else []


def _askable(field, state):
    if field.get('owner_only'):
        return False
    if field.get('from_profile') and state['profile'].get(field['from_profile']) not in (None, ''):
        return False
    return condition_on(field.get('when'), state['answers'])


def _candidate(state, why):
    """A row for the module-candidate log. Only the choices made; never an address, a name or any typed answer."""
    return {'exit': 'module_candidate', 'why': why,
            'log': {'source': VERSION, 'purpose': state['opening'].get('_purpose'),
                    'place': state['opening'].get('_place'), 'kind': state['opening'].get('_kind'), 'why': why}}


def next_question(state: dict) -> dict:
    for step in OPENING:
        if step['id'] in state['opening']:
            continue
        question = dict(step)
        if step['id'] == '_kind':
            kinds = list(PLACES[state['opening']['_place']])
            if not kinds:
                return _candidate(state, 'no permit forms are built for this place yet')
            question['options'] = kinds
        return question
    if PURPOSES[state['opening']['_purpose']] == 'other':
        return _candidate(state, 'the purpose is not filling or checking a form')
    form_id = _form_id(state)
    if form_id is None:
        return _candidate(state, 'this permit is known but its form is not built yet')
    fields = _fields(state)
    # Pull in prefilled answers whose field is live now, so they are never asked. A prefilled value goes through the
    # same checks as a typed one; one that fails is dropped and the question is asked instead.
    for field in fields:
        if field['id'] in state['pending_prefill'] and _askable(field, state):
            value = state['pending_prefill'].pop(field['id'])
            if _valid(field, value)[0] and judge(field, value)[0] == 'PASS':
                state['answers'][field['id']] = value
            else:
                state['prefilled'] = [k for k in state['prefilled'] if k != field['id']]
    if state['changing'] and not any(f['id'] == state['changing'] and _askable(f, state) for f in fields):
        state['changing'] = None
    if state['changing']:
        field = next(f for f in fields if f['id'] == state['changing'])
        return _question(field, state, fields)
    for field in fields:
        if _askable(field, state) and field['id'] not in state['answers']:
            return _question(field, state, fields)
    if not state['confirmed']:
        return {'id': '_confirm', 'ask': 'Here is everything I have. Is it right?', 'type': 'choice',
                'options': CONFIRM, 'readback': readback(state)}
    return {'done': True, 'facts': facts(state)}


def _question(field, state, fields):
    live = [f for f in fields if _askable(f, state)]
    question = {'id': field['id'], 'ask': field['ask'], 'type': field['type'],
                'options': field.get('options') or (YES_NO if field['type'] == 'yesno' else None),
                'step': live.index(field) + 1 if field in live else None, 'of': len(live)}
    if field['id'] in state['warned']:
        question['warning'] = state['warned'][field['id']]
    return question


def readback(state):
    rows = []
    for field in _fields(state):
        if field['id'] in state['answers']:
            rows.append({'id': field['id'], 'ask': field['ask'], 'value': state['answers'][field['id']],
                         'from': 'project file' if field['id'] in state['prefilled'] else 'you'})
    return rows


def answer(state: dict, qid: str, value, keep: bool = False) -> dict:
    """Record one answer. Returns {'accepted': bool, 'why': str}."""
    opening = {step['id']: step for step in OPENING}
    if qid in opening:
        current = next_question(state)
        if current.get('id') != qid or value not in current['options']:
            return {'accepted': False, 'why': 'pick one of the options'}
        state['opening'][qid] = value
        return {'accepted': True, 'why': ''}
    if qid == '_confirm':
        if value not in CONFIRM:
            return {'accepted': False, 'why': 'pick one of the options'}
        if value == CONFIRM[0]:
            state['confirmed'] = True
        return {'accepted': True, 'why': '' if value == CONFIRM[0] else 'name the answer to change with change()'}
    field = next((f for f in _fields(state) if f['id'] == qid), None)
    if field is None or next_question(state).get('id') != qid:
        return {'accepted': False, 'why': 'that question is not open'}
    ok, why = _valid(field, value)
    if not ok:
        return {'accepted': False, 'why': why}
    status, why = judge(field, value)
    if status == 'SUSPECT' and not keep and qid not in state['warned']:
        state['warned'][qid] = why
        return {'accepted': False, 'why': why + '. Answer again, or keep it as it is.'}
    if status == 'MISSING' and field.get('required'):
        return {'accepted': False, 'why': 'this one is needed'}
    state['answers'][qid] = value
    state['asked'].append(qid)
    state['warned'].pop(qid, None)
    if state['changing'] == qid:
        state['changing'] = None
    # A changed answer can switch conditions: drop answers whose condition is now off.
    for other in _fields(state):
        if other['id'] in state['answers'] and not condition_on(other.get('when'), state['answers']):
            del state['answers'][other['id']]
    return {'accepted': True, 'why': '' if status == 'PASS' else 'kept, marked ' + status + ': ' + why}


def _valid(field, value):
    """Hard limits an answer must meet before it is even kept: text, and an option when the form has options."""
    options = field.get('options') or (YES_NO if field['type'] == 'yesno' else None)
    if field['type'] == 'multi':
        if not isinstance(value, list) or not value or any(not isinstance(one, str) or one not in options for one in value):
            return False, 'pick from the options'
        if len(set(value)) != len(value):
            return False, 'each option once'
        return True, ''
    if not isinstance(value, str):
        return False, 'answer in words or digits'
    if options and value not in options:
        return False, 'pick one of the options'
    return True, ''


def change(state: dict, qid: str) -> dict:
    if qid not in state['answers']:
        return {'accepted': False, 'why': 'that answer is not on the list'}
    state['changing'], state['confirmed'] = qid, False
    return {'accepted': True, 'why': ''}


def facts(state: dict) -> dict:
    """The level's starter file. Applicant details from the local profile are copied in here, on the owner's machine."""
    answers = deepcopy(state['answers'])
    for field in _fields(state):
        value = state['profile'].get(field.get('from_profile') or '')
        if isinstance(value, str) and value.strip() and field['id'] not in answers and condition_on(field.get('when'), answers):
            answers[field['id']] = value
    return {'interview': VERSION, 'form': _form_id(state), 'mode': PURPOSES[state['opening']['_purpose']],
            'answers': answers, 'prefilled': [k for k in state['prefilled'] if k in state['answers']],
            'confirmed_by_owner': state['confirmed']}


def to_grill_questions(form_id: str) -> list:
    """The form's choice questions as an engine Grill Me plan (owner authority). Grill Me compares a condition by
    equality with a direct prerequisite only, so fields whose condition is 'includes' are left to this interview."""
    plan = []
    for field in FORMS[form_id]['fields']:
        if field['type'] not in ('choice', 'yesno') or field.get('owner_only'):
            continue
        row = {'id': field['id'], 'question': field['ask'][:500], 'authority': 'owner', 'depends_on': [],
               'options': field.get('options') or YES_NO}
        when = field.get('when')
        if when:
            if 'equals' not in when:
                continue
            row['depends_on'] = [when['field']]
            row['when'] = {'question_id': when['field'], 'equals': when['equals']}
        plan.append(row)
    known = {row['id'] for row in plan}
    return [row for row in plan if set(row['depends_on']) <= known]


def _main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Permit interview (deterministic). Never submits or pays anything.')
    parser.add_argument('--answers', help='JSON file: a list of [question id, value] pairs to replay, in order')
    parser.add_argument('--prefill', help='JSON file of answers already known, by field id')
    parser.add_argument('--profile', help='applicant profile JSON on this machine')
    parser.add_argument('--out', default='permit-facts.json')
    args = parser.parse_args(argv)
    prefill = json.loads(Path(args.prefill).read_text()) if args.prefill else None
    profile = json.loads(Path(args.profile).read_text()) if args.profile else None
    state = new_state(prefill, (profile or {}).get('applicant', profile))
    replay = json.loads(Path(args.answers).read_text()) if args.answers else None
    while True:
        question = next_question(state)
        if 'id' not in question:
            break
        if replay is not None:
            if not replay:
                print('replay ran out at', question['id'], file=sys.stderr)
                return 2
            qid, value = replay.pop(0)
            if qid == '_change':
                change(state, value)
                continue
            result = answer(state, qid, value, keep=True)
        else:
            print('\n' + question['ask'] + (f" ({question['warning']})" if question.get('warning') else ''))
            for row in question.get('readback') or []:
                print(f"  - {row['ask']} -> {row['value']}")
            if question.get('options'):
                for number, option in enumerate(question['options'], 1):
                    print(f'  {number}. {option}')
            typed = input('> ').strip()
            if question.get('options') and typed.replace(',', ' ').split() and all(p.isdigit() for p in typed.replace(',', ' ').split()):
                picks = [question['options'][int(p) - 1] for p in typed.replace(',', ' ').split() if 0 < int(p) <= len(question['options'])]
                typed = picks if question['type'] == 'multi' else (picks[0] if picks else typed)
            result = answer(state, question['id'], typed)
            if question['id'] == '_confirm' and typed == CONFIRM[1]:
                change(state, input('Which answer (field id)? ').strip())
        if not result['accepted'] and replay is not None:
            print('refused:', question['id'], result['why'], file=sys.stderr)
            return 2
        if result['why']:
            print('  ' + result['why'])
    if question.get('exit'):
        print(json.dumps(question, indent=1))
        return 3
    Path(args.out).write_text(json.dumps(question['facts'], indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print('wrote', args.out)
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
