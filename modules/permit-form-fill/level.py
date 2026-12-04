"""Permit Form Fill: checks a permit interview's answers and writes a fill plan. Nothing is submitted, paid or signed.
Run it to get the map: python3 level.py > module.json"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'engine' / 'dungeon_coordinator' / 'program_lib'))
from dungeon import Module, lock  # noqa: E402

SLOTS = 8
FACTS = 'in/permit-facts.json'
COMMON = dict(model_tier='system_1_local', sandbox='ro', data_classification='local-only', skill='isekai/permit-form-fill')

m = Module('permit_form_fill_v1', label='Permit Form Fill (interview first, fill plan only, never submits or pays)',
           what_for=('Turns the answers of the permit interview into a checked, page-by-page fill plan for a permit application, '
                     'with a readiness table and the documents to have ready. Nothing is submitted, paid, signed or uploaded. '
                     'For a request to fill out, prepare or check a building permit application.'),
           notes=('Built 2026-12-04. Starter file in/permit-facts.json comes from permit_interview.py (deterministic, no model). '
                  'Optional in/applicant-profile.json holds the applicant details on the owner\'s machine; it is never part of '
                  'the module. Forms: rockville-residential (portal labels unverified until a first walk-through). '
                  'The guard refuses any plan step that submits, pays, signs or certifies, and any plan not ending in STOP.'))


def script(room_id, station, reads, writes, gate, label):
    m.script(room_id, station, reads=reads, writes=writes, gate=gate, label=label, description='Deterministic. No model.', **COMMON)


with m.quest('Know the answers'):
    script('A_input', 'pmt-check-input', [FACTS], 'out/input-check.json',
           [lock('json_subset', {'ok': True})], 'Can the answers be read (script)')
    script('A_form', 'pmt-form', [FACTS, 'out/input-check.json'], 'out/form.json',
           [lock('json_type_map', {'id': 'string', 'fields': 'array', 'stop_line': 'string'})], 'The form profile (script)')
    script('A_ready', 'pmt-readiness', [FACTS, 'out/form.json'], 'out/readiness.json',
           [lock('json_type_map', {'rows': 'array', 'counts': 'object', 'documents': 'array'})], 'Readiness per field (script)')
    script('A_store', 'pmt-facts-store', [FACTS, 'out/readiness.json'], 'out/facts-store.json',
           [lock('json_type_map', {'source_sha256': 'string', 'pieces': 'array'})], 'Answers as quotable pieces (script)')

with m.quest('Second look at the scope'):
    for n in range(1, SLOTS + 1):
        script('B_slot_%02d' % n, 'pmt-scope-slot-%02d' % n, [FACTS, 'out/readiness.json'], 'out/scope-slot-%02d.md' % n,
               [lock('regex_match', {'pattern': r'^(EMPTY-SLOT\n|Kind of work: .+\nDescription: .+\n)$',
                                     'sample': 'EMPTY-SLOT\n'})], 'Scope slot %d (script)' % n)
        question = ('Read out/scope-slot-%02d.md. If it is the single line EMPTY-SLOT, write out/scope-%02d.json as '
                    '{"says": "empty-slot"}. Otherwise it names one kind of building work the owner picked and the owner\'s '
                    'description of the work. Answer one question: does the description say or clearly imply that the work '
                    'includes this kind of work? Write out/scope-%02d.json as one JSON object: {"says": "yes"}, {"says": "no"} '
                    'or {"says": "unclear"}. Do not copy any text. Your answer is only a mark for the owner; nothing is changed on it.'
                    % (n, n, n))
        m.decide('B_scope_%02d' % n, question, reads=['out/scope-slot-%02d.md' % n], writes='out/scope-%02d.json' % n,
                 gate=[lock('json_one_of', {'key': 'says', 'allowed': ['yes', 'no', 'unclear', 'empty-slot']})],
                 model='local-main', label='Does the description cover picked work %d?' % n,
                 instructions=question, **COMMON)
    script('B_marks', 'pmt-scope-marks', [FACTS] + ['out/scope-%02d.json' % n for n in range(1, SLOTS + 1)],
           'out/scope-marks.json', [lock('json_subset', {'changes_made': 0})], 'Marks from the second look (script)')

with m.quest('Make the fill plan'):
    script('C_plan', 'pmt-fill-plan', [FACTS, 'out/readiness.json', 'out/scope-marks.json'], 'out/fill-plan.json',
           [lock('json_type_map', {'form': 'string', 'steps': 'array', 'unverified_labels': 'integer'})], 'Fill plan (script)')
    script('C_guard', 'pmt-guard', ['out/fill-plan.json'], 'out/guard.json',
           [lock('json_subset', {'ok': True, 'submits': 0, 'pays': 0})], 'Never submit, never pay (script)')
    script('C_quoted', 'pmt-plan-quoted', [FACTS, 'out/fill-plan.json', 'out/facts-store.json'], 'out/plan-quoted.json',
           [lock('json_subset', {'ok': True})], 'Every value is the owner\'s (script)')

with m.quest('Hand over'):
    script('D_sheet', 'pmt-sheet', [FACTS, 'out/readiness.json', 'out/fill-plan.json', 'out/scope-marks.json', 'out/guard.json'],
           'out/fill-sheet.md', [lock('regex_match', {'pattern': r'(?s)^# Fill sheet: .*STOP\. Do not press Submit',
                                                     'sample': '# Fill sheet: X\n\n**STOP. Do not press Submit and do not pay.**\n'})],
           'Fill sheet (script)')
    script('D_receipt', 'pmt-receipt', ['out/input-check.json', 'out/readiness.json', 'out/fill-plan.json', 'out/guard.json',
                                         'out/plan-quoted.json', 'out/scope-marks.json', 'out/fill-sheet.md'],
           'out/receipt.json', [lock('json_subset', {'submit': False, 'pay': False})], 'Receipt (script)')


if __name__ == '__main__':
    refused = m.check()
    if refused:
        sys.exit('refused: ' + '; '.join(refused))
    print(json.dumps(m.module(), indent=1))
