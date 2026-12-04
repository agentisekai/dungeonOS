"""Script rooms of the Permit Form Fill level (station_scripts/permit_steps.py), for the station list."""
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent / 'station_scripts' / 'permit_steps.py'
_FACTS = 'in/permit-facts.json'


def _one(station_id, label, description, required, output):
    return station_id, {'station_id': station_id, 'label': label, 'description': description, 'script_file': _SCRIPT,
                        'required_inputs': tuple(required), 'default_output': output, 'internal_to': 'permit_form_fill_v1'}


PERMIT_STATIONS = dict([
    _one('pmt-check-input', 'Permit: can the answers be read', 'The interview answers parse and name a form this level knows.', [_FACTS], 'out/input-check.json'),
    _one('pmt-form', 'Permit: form profile', 'The chosen form profile as the rooms use it.', [_FACTS, 'out/input-check.json'], 'out/form.json'),
    _one('pmt-readiness', 'Permit: readiness', 'Every field PASS, MISSING, SUSPECT, not asked or left for the owner, with the reason.', [_FACTS, 'out/form.json'], 'out/readiness.json'),
    _one('pmt-facts-store', 'Permit: answers as pieces', 'Every answer value as a fingerprinted piece, held to the facts byte for byte.', [_FACTS, 'out/readiness.json'], 'out/facts-store.json'),
    *[_one('pmt-scope-slot-%02d' % n, 'Permit: scope slot %d' % n, 'One picked kind of work and the description, or EMPTY-SLOT.', [_FACTS, 'out/readiness.json'], 'out/scope-slot-%02d.md' % n) for n in range(1, 9)],
    _one('pmt-scope-marks', 'Permit: scope marks', 'The yes/no answers as marks for the owner; nothing is changed.', [_FACTS] + ['out/scope-%02d.json' % n for n in range(1, 9)], 'out/scope-marks.json'),
    _one('pmt-fill-plan', 'Permit: fill plan', 'Ordered fill steps by page; missing or doubtful fields are ASK steps; ends in STOP.', [_FACTS, 'out/readiness.json', 'out/scope-marks.json'], 'out/fill-plan.json'),
    _one('pmt-guard', 'Permit: never submit, never pay', 'Refuses any step that submits, pays, signs or certifies, and any plan not ending in one STOP.', ['out/fill-plan.json'], 'out/guard.json'),
    _one('pmt-plan-quoted', 'Permit: values are the owner\'s', 'Every plan value is an answer piece or a form option.', [_FACTS, 'out/fill-plan.json', 'out/facts-store.json'], 'out/plan-quoted.json'),
    _one('pmt-sheet', 'Permit: fill sheet', 'The plan as a page: readiness, documents, values by page, marks, STOP.', [_FACTS, 'out/readiness.json', 'out/fill-plan.json', 'out/scope-marks.json', 'out/guard.json'], 'out/fill-sheet.md'),
    _one('pmt-receipt', 'Permit: receipt', 'Ready is computed from the gates; submit and pay are always false.', ['out/input-check.json', 'out/readiness.json', 'out/fill-plan.json', 'out/guard.json', 'out/plan-quoted.json', 'out/scope-marks.json', 'out/fill-sheet.md'], 'out/receipt.json'),
])
