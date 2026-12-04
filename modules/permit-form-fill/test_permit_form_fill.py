"""Offline tests for the Permit Form Fill level and the permit interview. No engine, no model, no network.

Walks the level's rooms in order the way the engine would (each script room reads only its declared files and writes
its one file), stands in for the eight model rooms with fixed answers, and checks every room's own lock.
Run: python3 -m pytest modules/permit-form-fill -q
"""
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[1] / 'engine' / 'dungeon_coordinator'
sys.path.insert(0, str(ENGINE / 'station_scripts'))
sys.path.insert(0, str(ENGINE / 'program_lib'))
import permit_steps as ps  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


interview = _load('permit_interview', ENGINE / 'permit_interview.py')
level = _load('permit_level', HERE / 'level.py')


def lock_ok(check, text):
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
    raise AssertionError('lock kind not modelled here: ' + kind)


def walk(tmp_path, facts, model_says='yes'):
    """Run every room in map order. Returns {path: text} of everything written."""
    root = tmp_path / 'room'
    (root / 'in').mkdir(parents=True)
    (root / 'out').mkdir()
    (root / 'in' / 'permit-facts.json').write_text(json.dumps(facts, indent=1), encoding='utf-8')
    module = level.m.module()
    for room in module['rooms']:
        out = room['outputs'][0]
        if room.get('station_id'):
            # a sealed room sees only its declared reads
            sealed = tmp_path / ('sealed-' + room['id'])
            for path in room['inputs']:
                source = root / path
                if source.exists():
                    (sealed / path).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(source, sealed / path)
            text = ps.run(room['station_id'], sealed)
        else:
            slot = (root / room['inputs'][0]).read_text()
            says = 'empty-slot' if slot.startswith('EMPTY-SLOT') else (model_says(slot) if callable(model_says) else model_says)
            text = json.dumps({'says': says})
        for check in room['checks']:
            assert lock_ok(check, text), f"{room['id']} refused by {check['kind']}: {text[:300]}"
        (root / out).write_text(text, encoding='utf-8')
    return {str(p.relative_to(root)): p.read_text() for p in (root / 'out').iterdir()}


def sample():
    return json.loads((HERE / 'sample-rockville-facts.json').read_text())


def test_level_map_is_sound():
    assert level.m.check() == []
    rooms = level.m.module()['rooms']
    assert sum(1 for r in rooms if 'mission' in r) == ps.SCOPE_SLOTS


def test_sample_runs_and_never_submits_or_pays(tmp_path):
    out = walk(tmp_path, sample())
    receipt = json.loads(out['out/receipt.json'])
    assert receipt['submit'] is False and receipt['pay'] is False
    plan = json.loads(out['out/fill-plan.json'])
    assert plan['steps'][-1]['action'] == 'stop'
    # applicant is not the owner and the sample has no profile: the three agent fields are ASK steps
    asks = {s['field'] for s in plan['steps'] if s['action'] == 'ask'}
    assert asks == {'agent_name', 'agent_email', 'agent_address'}
    assert receipt['ready_for_owner_review'] is False and receipt['missing'] == 3
    sheet = out['out/fill-sheet.md']
    assert 'Homeowner Authorization Letter' in sheet and 'HOA approval' in sheet
    assert '`TBD`' in sheet  # contractor not chosen yet: the City's form says TBD


def test_profile_fills_agent_and_sample_becomes_ready(tmp_path):
    facts = sample()
    profile = json.loads((HERE / 'sample-applicant-profile.json').read_text())['applicant']
    state = interview.new_state(prefill=None, profile=profile)
    state['opening'] = {'_purpose': 'Fill out a new permit application', '_place': 'City of Rockville, MD',
                        '_kind': 'Residential construction (new house, addition, alteration)'}
    state['answers'] = dict(facts['answers'])
    state['confirmed'] = True
    merged = interview.facts(state)
    assert merged['answers']['agent_name'] == 'Sam Sample'
    receipt = json.loads(walk(tmp_path, merged)['out/receipt.json'])
    assert receipt['ready_for_owner_review'] is True
    assert receipt['missing'] == 0 and receipt['suspect'] == 0


def test_model_no_is_only_a_mark(tmp_path):
    out = walk(tmp_path, sample(), model_says=lambda slot: 'no' if 'Basement' in slot else 'yes')
    marks = json.loads(out['out/scope-marks.json'])
    assert marks['count'] == 1 and marks['changes_made'] == 0
    plan = json.loads(out['out/fill-plan.json'])
    assert [s['value'] for s in plan['steps'] if s['field'] == 'work_kinds'] == ['Interior alteration', 'Basement finish']


@pytest.mark.parametrize('bad', [
    {'label': 'Submit application', 'action': 'type', 'value': 'x'},
    {'label': 'Pay fees', 'action': 'select', 'value': 'Card'},
    {'label': 'Credit card number', 'action': 'type', 'value': '4111'},
    {'label': 'I certify the above is true', 'action': 'tick', 'value': 'yes'},
    {'label': 'Signature', 'action': 'type', 'value': 'Pat'},
    {'label': 'Next', 'action': 'click', 'value': None},
])
def test_guard_refuses_owner_only_steps(bad):
    plan = {'steps': [{'n': 1, 'page': 'P', 'verified': True, **bad},
                      {'n': 2, 'page': 'Review', 'label': 'STOP', 'action': 'stop', 'value': 'STOP.', 'verified': True}]}
    assert ps.guard(plan)['ok'] is False


def test_guard_needs_exactly_one_stop_at_the_end():
    step = {'n': 1, 'page': 'P', 'label': 'Address', 'action': 'type', 'value': '1 A St', 'verified': True}
    stop = {'n': 2, 'page': 'Review', 'label': 'STOP', 'action': 'stop', 'value': 'STOP.', 'verified': True}
    assert ps.guard({'steps': [step]})['ok'] is False
    assert ps.guard({'steps': [stop, step]})['ok'] is False
    assert ps.guard({'steps': [step, stop, dict(stop, n=3)]})['ok'] is False
    assert ps.guard({'steps': [step, stop]})['ok'] is True


def test_suspects_are_found(tmp_path):
    facts = sample()
    facts['answers'].update({'owner_phone': '555-0100', 'owner_email': 'not-an-email', 'est_cost': 'about 85k',
                             'description': 'Finish the "basement".', 'inside_city_limits': 'Not sure'})
    ready = json.loads(walk(tmp_path, facts)['out/readiness.json'])
    suspect = {r['id'] for r in ready['rows'] if r['status'] == 'SUSPECT'}
    assert suspect == {'owner_phone', 'owner_email', 'est_cost', 'description', 'inside_city_limits'}


def test_a_value_not_in_the_facts_cannot_be_quoted():
    facts = sample()
    ready = ps.readiness(facts, {})
    ready['rows'][2]['value'] = '999 Invented Road'
    with pytest.raises(ValueError):
        ps.facts_store(json.dumps(facts).encode(), None, ready)


# ---- the interview ---------------------------------------------------------------------------------------------

ROCKVILLE = [('_purpose', 'Fill out a new permit application'), ('_place', 'City of Rockville, MD'),
             ('_kind', 'Residential construction (new house, addition, alteration)')]


def drive(pairs, prefill=None, profile=None):
    state = interview.new_state(prefill, profile)
    asked = []
    for qid, value in pairs:
        q = interview.next_question(state)
        assert q.get('id') == qid, (q, qid)
        asked.append(qid)
        result = interview.answer(state, qid, value, keep=True)
        assert result['accepted'], result
    return state, asked, interview.next_question(state)


def test_interview_opens_with_purpose_then_place():
    state = interview.new_state()
    assert interview.next_question(state)['id'] == '_purpose'
    interview.answer(state, '_purpose', 'Fill out a new permit application')
    assert interview.next_question(state)['id'] == '_place'


def test_interview_full_rockville_path_is_deterministic():
    answers = sample()['answers']
    order = [f['id'] for f in ps.FORMS['rockville-residential']['fields']]
    pairs = list(ROCKVILLE)
    for fid in order:
        if fid in answers:
            pairs.append((fid, answers[fid]))
        elif fid.startswith('agent_'):
            pairs.append((fid, {'agent_name': 'Sam Sample', 'agent_email': 'sam@example.com', 'agent_address': '1 Example Way'}[fid]))
    s1, asked1, last1 = drive(pairs)
    s2, asked2, last2 = drive(pairs)
    assert asked1 == asked2 and last1 == last2
    assert last1['id'] == '_confirm'
    assert 'contractor_name' not in asked1 and 'mhic_number' not in asked1  # contractor not chosen
    assert 'impervious_over_2000' not in asked1  # interior work only
    interview.answer(s1, '_confirm', 'Yes, these are right')
    done = interview.next_question(s1)
    assert done['done'] and done['facts']['form'] == 'rockville-residential'


def test_interview_skips_prefilled_and_profile_fields():
    prefill = {'address': '100 Sample Street', 'tax_account': '04-00000000'}
    profile = {'name': 'Sam Sample', 'email': 'sam@example.com', 'address': '1 Example Way'}
    state = interview.new_state(prefill, profile)
    for qid, value in ROCKVILLE:
        interview.answer(state, qid, value)
    interview.answer(state, 'inside_city_limits', 'Yes, City of Rockville')
    interview.answer(state, 'application', 'Residential Construction Permit Application')
    assert interview.next_question(state)['id'] == 'owner_name'  # address and tax account came from the project file


def test_interview_refuses_off_list_and_warns_once():
    state = interview.new_state()
    assert interview.answer(state, '_purpose', 'Build me a house')['accepted'] is False
    for qid, value in ROCKVILLE:
        interview.answer(state, qid, value)
    interview.answer(state, 'inside_city_limits', 'Yes, City of Rockville')
    interview.answer(state, 'application', 'Residential Construction Permit Application')
    first = interview.answer(state, 'address', 'Sample Street')
    assert first['accepted'] is False and 'street number' in first['why']
    assert interview.next_question(state)['warning']
    assert interview.answer(state, 'address', '100 Sample Street')['accepted'] is True


def test_unbuilt_and_other_requests_become_candidates_without_personal_data():
    state = interview.new_state()
    interview.answer(state, '_purpose', 'Fill out a new permit application')
    interview.answer(state, '_place', 'Washington, DC')
    interview.answer(state, '_kind', 'Alteration and repair')
    q = interview.next_question(state)
    assert q['exit'] == 'module_candidate' and set(q['log']) == {'source', 'purpose', 'place', 'kind', 'why'}
    state = interview.new_state()
    interview.answer(state, '_purpose', 'Something else about a permit')
    interview.answer(state, '_place', 'Somewhere else')
    assert interview.next_question(state)['exit'] == 'module_candidate'


def test_change_one_answer_switches_branches():
    pairs = list(ROCKVILLE) + [(k, v) for k, v in sample()['answers'].items() if k != 'applicant_is_owner']
    state = interview.new_state()
    for qid, value in ROCKVILLE:
        interview.answer(state, qid, value)
    answers = dict(sample()['answers'], applicant_is_owner='Yes')
    for f in ps.FORMS['rockville-residential']['fields']:
        if f['id'] in answers and interview.next_question(state).get('id') == f['id']:
            interview.answer(state, f['id'], answers[f['id']], keep=True)
    assert interview.next_question(state)['id'] == '_confirm'
    interview.change(state, 'contractor_known')
    interview.answer(state, 'contractor_known', 'Yes')
    assert interview.next_question(state)['id'] == 'contractor_name'
    assert pairs  # keeps linters quiet


def test_grill_plan_compiles():
    plan = interview.to_grill_questions('rockville-residential')
    ids = [row['id'] for row in plan]
    assert 'inside_city_limits' in ids and 'certification' not in ids
    assert all(set(row['depends_on']) <= set(ids) for row in plan)


def test_learn_proposes_and_flags_owner_only_labels():
    learn = _load('permit_learn', ENGINE / 'permit_learn.py')
    walk_through = {'pages': [{'page': 'Location', 'labels': ['Address', 'Tax Account #', 'Parcel ID']},
                              {'page': 'Details', 'labels': ['Project Valuation', 'Square Feet', 'Pay Fees Now', 'Submit']}]}
    proposal = learn.propose('rockville-residential', walk_through)
    matched = {row['field']: row['label'] for row in proposal['matched']}
    assert matched == {'address': 'Address', 'tax_account': 'Tax Account #', 'est_cost': 'Project Valuation', 'area_sqft': 'Square Feet'}
    assert {row['label'] for row in proposal['owner_only']} == {'Pay Fees Now', 'Submit'}
    assert [row['label'] for row in proposal['unmatched']] == ['Parcel ID']
    applied = {f['id']: f for f in learn.apply('rockville-residential', proposal['matched'])}
    assert applied['est_cost']['label_verified'] is True and applied['est_cost']['page'] == 'Details'
    assert 'label_verified' not in ps.FORMS['rockville-residential']['fields'][2]  # nothing changed in place
