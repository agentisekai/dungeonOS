"""Offline deterministic steps of the Permit Form Fill level. One file: the form profiles and every script room; no model.

Built 2026-12-04. What it does: an owner answers a deterministic interview (permit_interview.py, outside the rooms);
its answers arrive here as in/permit-facts.json. The rooms check every answer against the form's rules, mark each
field PASS / MISSING / SUSPECT, and write a fill plan: page by page, which label gets which value. A person or an
agent in the person's own browser types the plan in. The plan never holds a submit, pay, sign or certify step:
those are always left for the owner, and a gate refuses any plan that holds one.

Hard rules (owner, 2026-12-04):
  never submit, never pay      no step may press Submit, pay a fee, sign, attest or certify; the plan ends in STOP
  owner's facts only           every value in the plan equals an answer in the facts file or an option of the form
  personal data stays local    applicant details come from a profile on the owner's machine, copied into the facts by
                               the interview; nothing in this file names a real person, phone, email or address

Where each form's fields come from: each field's `source` says where the need for it was read, and `label_verified` is
True only once the portal's own label was read on the page. Per form:
  rockville-residential  City of Rockville, MD, Residential Construction Permit Application on MGO Connect.
                         Public pages read 2026-12-04: rockvillemd.gov apply page, Residential Plan Submittal
                         Requirements (Rev. 10-16-2024), Homeowner Authorization Letter. The MGO Connect wizard itself is
                         behind a login and was NOT read: its page names and labels here are unverified until a
                         first read-only walk-through records them (see `learn` in permit_interview.py).
  Next (not built yet): Washington DC Permit Wizard, Alteration and Repair, and Prince George's County Momentum,
                         Residential, from the owner's two recorded walk-throughs; then fillable PDF forms.

Script rooms ("GENERAL" = nothing about one form in it):
  pmt-check-input     the facts file can be read, every answer is text, the form is one this file knows (GENERAL)
  pmt-form            the chosen form profile, as the rooms will use it
  pmt-readiness       every field: PASS, MISSING, SUSPECT or NOT-ASKED (condition off), with the reason (GENERAL)
  pmt-facts-store     every answer value as a fingerprinted piece F01.. so a plan value can be held to it (GENERAL)
  pmt-scope-slot-01..08   one picked kind of work and the description, for one yes/no room each (GENERAL)
  pmt-scope-marks     the model's yes/no answers as marks; nothing is changed on a model's word (GENERAL)
  pmt-fill-plan       the ordered fill steps; MISSING fields become ASK steps; ends in STOP (GENERAL)
  pmt-guard           refuses a plan with any submit, pay, sign, certify or forbidden value (GENERAL)
  pmt-plan-quoted     every value in the plan is a piece of the facts store or an option of the profile (GENERAL)
  pmt-sheet           the plan as a page a person reads: readiness, documents, values by page, marks, STOP
  pmt-receipt         reads every gate; ready is computed; submit and pay are always false (GENERAL)
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

FACTS = 'in/permit-facts.json'
SCOPE_SLOTS = 8
EMPTY_SLOT = 'EMPTY-SLOT'

# ---- what a plan may and may not do ----------------------------------------------------------------------------

ACTIONS = ('type', 'select', 'tick', 'choose', 'ask', 'leave_for_owner', 'stop')
# Any label holding one of these words is the owner's to act on. A plan step on such a label must be leave_for_owner.
OWNER_ONLY_WORDS = re.compile(
    r'\b(submit\w*|pay\w*|fees?|checkout|check out|credit|card|cvv|purchase\w*|place order|order|'
    r'e ?-?sign\w*|sign\w*|initial\w*|attest\w*|certif\w*|affirm\w*|acknowledg\w*|agree\w*|consent\w*|'
    r'declar\w*|accept\w*|terms|oath|swear|sworn|perjury)\b', re.IGNORECASE)


def plain_label(label) -> str:
    """A label as the guard reads it: NFKC (full-width to plain), invisible format characters removed, spaces collapsed."""
    text = unicodedata.normalize('NFKC', str(label or ''))
    text = ''.join(ch for ch in text if unicodedata.category(ch) != 'Cf')
    return ' '.join(text.split())


def owner_only_label(label) -> bool:
    """True when a label is the owner's to act on. A label with letters outside plain ASCII after normalising is
    treated as the owner's too: a look-alike letter (Cyrillic S in 'Submit') must not slip past the word list."""
    text = plain_label(label)
    if OWNER_ONLY_WORDS.search(text):
        return True
    return any(ch.isalpha() and not ch.isascii() for ch in text)

# ---- the form profiles -----------------------------------------------------------------------------------------
# Field keys:
#   id, label (the portal's own label when verified), page, ask (the interview's wording), type
#   type: text | number | integer | choice | multi | yesno | email | phone | zip
#   options (choice/multi), required, when {"field": id, "equals"| "includes": value}
#   max_len, pattern (+ pattern_says), no_quotes, min (number), from_profile (a key of the applicant profile)
#   form: False = asked in the interview only, never typed into the portal
#   owner_only: True = the plan leaves it for the owner (signatures, certifications)
#   aka: other wordings a portal may use for this field (used by permit_learn.py to match labels)
#   source: where the need for this field was read (None = assumed, to confirm on the first walk-through)
#   label_verified: True only once the portal's own label was read on the page (a first read-only walk-through)
#   readback: True = always show the value back to the owner before filing (amounts)

YES_NO = ['Yes', 'No']

ROCKVILLE_APPLY = 'rockvillemd.gov/services/apply-for-a-building-or-trade-permit (read 2026-12-04)'
ROCKVILLE_SUBMITTAL = 'Residential Plan Submittal Requirements, Rev. 10-16-2024 (read 2026-12-04)'
ROCKVILLE_AUTH = 'Homeowner Authorization Letter, City of Rockville (read 2026-12-04)'

FORMS = {
    'rockville-residential': {
        'title': 'City of Rockville, MD: Residential Construction Permit Application',
        'portal': 'MGO Connect (City of Rockville, jurisdiction id 261)',
        'source': [ROCKVILLE_APPLY, ROCKVILLE_SUBMITTAL, ROCKVILLE_AUTH],
        'unverified_note': ('The MGO Connect wizard is behind a login and was not read. Page names and portal labels '
                            'marked unverified are placeholders: match each to the label on the page, and stop and ask '
                            'when a page shows a label this plan does not have.'),
        'stop_line': ('STOP. Do not press Submit and do not pay. The owner reviews every page, signs or certifies, '
                      'uploads the documents, and submits and pays themselves.'),
        'fields': [
            {'id': 'inside_city_limits', 'page': 'Before you start', 'form': False, 'type': 'choice',
             'ask': 'Is the property inside City of Rockville limits? Many Rockville mailing addresses are in unincorporated Montgomery County, which permits through County DPS instead.',
             'options': ['Yes, City of Rockville', 'No, Montgomery County', 'Not sure'], 'required': True,
             'must_be': 'Yes, City of Rockville',
             'must_be_says': 'Confirm with City Inspection Services (240-314-8240) or County DPS (240-777-0311) before filing.',
             'source': ROCKVILLE_APPLY},
            {'id': 'application', 'label': 'Application', 'page': 'Apply For', 'type': 'choice',
             'ask': 'Which application is this?',
             'options': ['Residential Construction Permit Application'], 'required': True, 'source': ROCKVILLE_APPLY},
            {'id': 'address', 'label': 'Address of project', 'page': 'Location', 'type': 'text',
             'ask': 'What is the street address of the project (number and street, for example 100 Sample Street)?',
             'pattern': r'^\d+[A-Za-z]?\s+\S.*$', 'pattern_says': 'starts with a street number',
             'no_quotes': True, 'required': True, 'source': ROCKVILLE_SUBMITTAL},
            {'id': 'tax_account', 'label': 'Property Tax Account Number', 'page': 'Location', 'type': 'text',
             'ask': 'What is the property tax account number (from the tax bill or the SDAT record)?',
             'pattern': r'^[0-9][0-9 -]{5,14}[0-9]$', 'pattern_says': 'digits, with spaces or dashes only',
             'required': True, 'source': ROCKVILLE_AUTH},
            {'id': 'owner_name', 'label': 'Homeowner name', 'page': 'Contacts', 'type': 'text',
             'ask': 'What is the homeowner\'s full name?', 'no_quotes': True, 'required': True, 'source': ROCKVILLE_AUTH},
            {'id': 'owner_email', 'label': 'Homeowner email address', 'page': 'Contacts', 'type': 'email',
             'ask': 'What is the homeowner\'s email address?', 'required': True, 'source': ROCKVILLE_AUTH},
            {'id': 'owner_phone', 'label': 'Homeowner main contact number', 'page': 'Contacts', 'type': 'phone',
             'ask': 'What is the homeowner\'s main phone number?', 'required': True, 'source': ROCKVILLE_AUTH},
            {'id': 'applicant_is_owner', 'page': 'Contacts', 'form': False, 'type': 'yesno',
             'ask': 'Is the homeowner the applicant?', 'options': YES_NO, 'required': True,
             'source': ROCKVILLE_SUBMITTAL},
            {'id': 'agent_name', 'aka': ['applicant name'], 'label': 'Agent name', 'page': 'Contacts', 'type': 'text', 'from_profile': 'name',
             'ask': 'Applicant (agent) name', 'when': {'field': 'applicant_is_owner', 'equals': 'No'},
             'required': True, 'source': ROCKVILLE_AUTH},
            {'id': 'agent_email', 'aka': ['applicant email'], 'label': 'Agent email', 'page': 'Contacts', 'type': 'email', 'from_profile': 'email',
             'ask': 'Applicant (agent) email', 'when': {'field': 'applicant_is_owner', 'equals': 'No'},
             'required': True, 'source': ROCKVILLE_AUTH},
            {'id': 'agent_address', 'aka': ['applicant address', 'applicant mailing address'], 'label': 'Agent address', 'page': 'Contacts', 'type': 'text', 'from_profile': 'address',
             'ask': 'Applicant (agent) mailing address', 'when': {'field': 'applicant_is_owner', 'equals': 'No'},
             'required': True, 'source': ROCKVILLE_AUTH},
            {'id': 'contractor_known', 'page': 'Contacts', 'form': False, 'type': 'yesno',
             'ask': 'Is the contractor chosen yet?', 'options': YES_NO, 'required': True, 'source': ROCKVILLE_SUBMITTAL},
            {'id': 'contractor_name', 'aka': ['contractor name', 'contractor company'], 'label': 'Contractor', 'page': 'Contacts', 'type': 'text', 'no_quotes': True,
             'ask': 'What is the contractor\'s company name?', 'when': {'field': 'contractor_known', 'equals': 'Yes'},
             'when_off_value': 'TBD', 'required': True, 'source': ROCKVILLE_SUBMITTAL},
            {'id': 'mhic_number', 'aka': ['mhic', 'home improvement license', 'license number'], 'label': 'MHIC license number', 'page': 'Contacts', 'type': 'text',
             'ask': 'What is the contractor\'s Maryland Home Improvement Commission (MHIC) license number?',
             'pattern': r'^\d{4,8}$', 'pattern_says': '4 to 8 digits',
             'when': {'field': 'contractor_known', 'equals': 'Yes'}, 'required': True, 'source': ROCKVILLE_AUTH},
            {'id': 'work_kinds', 'aka': ['work type', 'type of work', 'project type', 'scope'], 'label': 'Type of work', 'page': 'Project details', 'type': 'multi',
             'ask': 'What kinds of work does the project include? Pick all that apply.',
             'options': ['New single-family house', 'Addition', 'Interior alteration', 'Basement finish',
                         'Garage or carport', 'Other'], 'required': True, 'scope_cross_check': 'description',
             'source': None},
            {'id': 'description', 'aka': ['scope of work', 'work description', 'project description'], 'label': 'Description of work', 'page': 'Project details', 'type': 'text',
             'ask': 'Describe the work in plain words, as it should appear on the permit.',
             'max_len': 4000, 'no_quotes': True, 'required': True, 'source': None},
            {'id': 'est_cost', 'aka': ['valuation', 'project valuation', 'construction cost', 'job value', 'project cost', 'cost of work'], 'label': 'Estimated construction cost', 'page': 'Project details', 'type': 'number',
             'ask': 'What is the estimated construction cost in dollars (labor and materials)?', 'min': 1,
             'required': True, 'readback': True, 'source': None},
            {'id': 'area_sqft', 'aka': ['square feet', 'sq ft', 'square footage', 'area of work', 'floor area'], 'label': 'Square footage of work', 'page': 'Project details', 'type': 'number',
             'ask': 'How many square feet does the work cover?', 'min': 1, 'required': True, 'source': None},
            {'id': 'five_bedrooms', 'page': 'Project details', 'form': False, 'type': 'yesno',
             'ask': 'Will the house have five or more bedrooms when the work is done?', 'options': YES_NO,
             'required': True, 'source': ROCKVILLE_APPLY},
            {'id': 'impervious_over_2000', 'page': 'Project details', 'form': False, 'type': 'yesno',
             'ask': 'Does the work add more than 2,000 square feet of hard surface (roof, paving, patio)?',
             'options': YES_NO, 'required': True, 'when': {'field': 'work_kinds', 'includes_any': ['New single-family house', 'Addition', 'Garage or carport']},
             'source': ROCKVILLE_SUBMITTAL},
            {'id': 'hoa', 'page': 'Project details', 'form': False, 'type': 'yesno',
             'ask': 'Is the property in a homeowners association?', 'options': YES_NO, 'required': True,
             'source': ROCKVILLE_SUBMITTAL},
            {'id': 'energy_path', 'label': 'Energy code compliance path', 'page': 'Project details', 'type': 'choice',
             'ask': 'Which energy code path do the drawings follow?', 'options': ['Prescriptive', 'Performance', 'N/A'],
             'required': True, 'source': ROCKVILLE_SUBMITTAL},
            {'id': 'certification', 'label': 'Certification and signature', 'page': 'Review', 'type': 'text',
             'owner_only': True, 'required': False, 'source': ROCKVILLE_SUBMITTAL},
        ],
        'documents': [
            {'id': 'doc_survey', 'name': 'Certified survey stamped by a Maryland land surveyor', 'source': ROCKVILLE_SUBMITTAL},
            {'id': 'doc_drawings', 'name': 'Architectural and structural drawings, at least 1/4 inch = 1 foot', 'source': ROCKVILLE_SUBMITTAL},
            {'id': 'doc_checklist', 'name': 'Residential Plan Submittal Requirements checklist, signed', 'source': ROCKVILLE_SUBMITTAL},
            {'id': 'doc_plot_plan', 'name': 'Property plot plan', 'source': ROCKVILLE_APPLY},
            {'id': 'doc_energy', 'name': 'Energy code checklist for the chosen path', 'when': {'field': 'energy_path', 'not_equals': 'N/A'}, 'source': ROCKVILLE_SUBMITTAL},
            {'id': 'doc_auth_letter', 'name': 'Homeowner Authorization Letter', 'when': {'field': 'applicant_is_owner', 'equals': 'No'}, 'source': ROCKVILLE_AUTH},
            {'id': 'doc_hoa', 'name': 'HOA approval', 'when': {'field': 'hoa', 'equals': 'Yes'}, 'source': ROCKVILLE_SUBMITTAL},
            {'id': 'doc_sfa', 'name': 'Single-Family Acknowledgement', 'when': {'field': 'five_bedrooms', 'equals': 'Yes'}, 'source': ROCKVILLE_APPLY},
            {'id': 'doc_mhic', 'name': 'Copy of the contractor\'s current MHIC license', 'when': {'field': 'contractor_known', 'equals': 'Yes'}, 'source': ROCKVILLE_AUTH},
        ],
        'notes': [
            {'when': {'field': 'impervious_over_2000', 'equals': 'Yes'},
             'text': 'Stormwater management applies: Public Works (240-314-8500) must approve before the permit is issued.', 'source': ROCKVILLE_SUBMITTAL},
            {'when': {'field': 'work_kinds', 'includes': 'Garage or carport'},
             'text': 'A drive apron needs a Public Works PWK permit (240-314-8500) before the permit is issued.', 'source': ROCKVILLE_SUBMITTAL},
        ],
    },
}

# ---- general parts ---------------------------------------------------------------------------------------------


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def dump(value) -> str:
    return json.dumps(value, indent=1, ensure_ascii=False) + '\n'


def load_json(raw: bytes):
    try:
        return json.loads(raw.decode('utf-8')), None
    except (UnicodeDecodeError, ValueError) as exc:
        return None, f'not JSON: {exc.__class__.__name__}'


def as_list(value) -> list:
    if isinstance(value, list):
        return [str(item) for item in value]
    if value in (None, ''):
        return []
    return [str(value)]


def condition_on(when, answers: dict) -> bool:
    """A field's condition. No condition = on. Conditions only ever read other answers."""
    if not when:
        return True
    value = answers.get(when['field'])
    if 'equals' in when:
        return value == when['equals']
    if 'includes' in when:
        return when['includes'] in as_list(value)
    if 'includes_any' in when:
        return bool(set(when['includes_any']) & set(as_list(value)))
    if 'not_equals' in when:
        return value is not None and value != when['not_equals']
    raise ValueError('unknown condition')


def form_of(form_id: str) -> dict:
    if form_id not in FORMS:
        raise ValueError('this level does not know that form')
    return FORMS[form_id]


def field_value(field: dict, answers: dict):
    """The value the plan would use, and where it came from. Profile details were copied into the answers by the
    interview on the owner's machine; the rooms read nothing else."""
    if field['id'] in answers:
        return answers[field['id']], 'answer'
    return None, 'none'


def judge(field: dict, value) -> tuple:
    """(status, reason) for one value. Statuses: PASS, MISSING, SUSPECT. PASS means the shape is right; nothing is
    checked against any record."""
    kind = field['type']
    if isinstance(value, str) and not plain_label(value):
        value = ''
    if value is None or value == '' or value == []:
        return ('MISSING', 'no answer') if field.get('required') else ('PASS', 'optional, left blank')
    if kind == 'multi':
        if not isinstance(value, list) or not all(isinstance(one, str) for one in value):
            return 'SUSPECT', 'not a list of picks'
    elif not isinstance(value, str):
        return 'SUSPECT', 'not text'
    for one in as_list(value):
        if any(unicodedata.category(ch) in ('Cc', 'Cf', 'Co', 'Cs') or (unicodedata.category(ch).startswith('Z') and ch != ' ')
               for ch in one):
            return 'SUSPECT', 'holds a line break, tab or invisible character'
        if '`' in one:
            return 'SUSPECT', 'holds a backtick'
    if kind in ('choice', 'yesno'):
        if str(value) not in field.get('options', YES_NO):
            return 'SUSPECT', 'not one of the form\'s options'
        if field.get('must_be') and value != field['must_be']:
            return 'SUSPECT', field.get('must_be_says') or ('must be ' + field['must_be'])
        return 'PASS', 'an option of the form'
    if kind == 'multi':
        values = as_list(value)
        odd = [one for one in values if one not in field['options']]
        if odd:
            return 'SUSPECT', 'not an option of the form: ' + ', '.join(odd)
        if len(set(values)) != len(values):
            return 'SUSPECT', 'the same pick twice'
        return 'PASS', f'{len(values)} picked'
    text = str(value)
    if field.get('no_quotes') and re.search(r'["“”]', text):
        return 'SUSPECT', 'holds a quotation mark; some portals refuse them'
    if field.get('max_len') and len(text) > field['max_len']:
        return 'SUSPECT', f"longer than {field['max_len']} characters"
    if kind in ('number', 'integer'):
        if not re.fullmatch(r'\$?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,2})?', text):
            return 'SUSPECT', 'not a plain number (digits, optional commas and cents)'
        number = float(text.replace(',', '').replace('$', ''))
        if kind == 'integer' and number != int(number):
            return 'SUSPECT', 'not a whole number'
        if 'min' in field and number < field['min']:
            return 'SUSPECT', f"below {field['min']}"
        return 'PASS', 'a number'
    if kind == 'email' and not re.fullmatch(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}', text):
        return 'SUSPECT', 'not an email address'
    if kind == 'phone' and not re.fullmatch(r'[0-9 ()+.-]*', text) or kind == 'phone' and len(re.sub(r'[^0-9]', '', text)) != 10:
        return 'SUSPECT', 'not 10 digits'
    if kind == 'zip' and not re.fullmatch(r'[0-9]{5}', text):
        return 'SUSPECT', 'not 5 digits'
    if field.get('pattern') and not re.fullmatch(field['pattern'], text, re.ASCII):
        return 'SUSPECT', 'expected ' + field.get('pattern_says', 'another shape')
    return 'PASS', 'fits the form\'s rules'


def labelled(prefix: str, texts: list) -> str:
    lines = ['%s%02d: %s' % (prefix, n, ' '.join(str(text).split())) for n, text in enumerate(texts, 1)]
    return '\n'.join(lines) + '\n' if lines else ''


def read_labelled(text: str) -> list:
    return re.findall(r'(?m)^([A-Z]{1,4}\d{1,4}): (.*)$', text)


# ---- the rooms -------------------------------------------------------------------------------------------------


def check_input(raw_facts: bytes) -> dict:
    problems = []
    facts, error = load_json(raw_facts)
    if error or not isinstance(facts, dict):
        problems.append('the facts file is ' + (error or 'not an object'))
        facts = {}
    form_id = facts.get('form')
    if not isinstance(form_id, str):
        form_id = None
    if form_id not in FORMS:
        problems.append('the facts name no form this level knows')
    answers = facts.get('answers')
    if not isinstance(answers, dict):
        problems.append('the facts hold no answers')
        answers = {}
    if form_id in FORMS:
        known = {field['id'] for field in FORMS[form_id]['fields']}
        extra = sorted(set(answers) - known)
        if extra:
            problems.append('answers for fields the form does not have: ' + ', '.join(extra))
    odd = sorted(key for key, value in answers.items()
                 if not (isinstance(value, str) or (isinstance(value, list) and all(isinstance(one, str) for one in value))))
    if odd:
        problems.append('answers must be text or a list of text: ' + ', '.join(odd))
    return {'ok': not problems, 'form': form_id if form_id in FORMS else None, 'answers': len(answers),
            'problems': problems}


def readiness(facts: dict) -> dict:
    form = form_of(facts['form'])
    answers = facts['answers']
    rows = []
    for field in form['fields']:
        if field.get('owner_only'):
            rows.append({'id': field['id'], 'status': 'OWNER', 'reason': 'left for the owner', 'value': None, 'from': 'owner'})
            continue
        if not condition_on(field.get('when'), answers):
            off = field.get('when_off_value')
            rows.append({'id': field['id'], 'status': 'NOT-ASKED' if off is None else 'PASS',
                         'reason': 'its condition is off' if off is None else 'condition off; the form says ' + off,
                         'value': off, 'from': 'form' if off is not None else 'none'})
            continue
        value, came = field_value(field, answers)
        status, reason = judge(field, value)
        if status == 'PASS' and field.get('readback'):
            reason += '; read it back to the owner before filing'
        rows.append({'id': field['id'], 'status': status, 'reason': reason, 'value': value, 'from': came})
    docs = [{'id': doc['id'], 'name': doc['name']} for doc in form.get('documents', []) if condition_on(doc.get('when'), answers)]
    notes = [note['text'] for note in form.get('notes', []) if condition_on(note.get('when'), answers)]
    counts = {name: sum(1 for row in rows if row['status'] == name) for name in ('PASS', 'MISSING', 'SUSPECT', 'NOT-ASKED', 'OWNER')}
    return {'form': facts['form'], 'rows': rows, 'counts': counts, 'documents': docs, 'notes': notes}


def facts_store(raw_facts: bytes, ready: dict) -> str:
    """Every value the plan may use, as pieces F01.. A piece must EQUAL an answer in the facts file (or one pick of a
    list answer), compared as decoded text: a substring of some other answer is not enough."""
    facts, _error = load_json(raw_facts)
    answers = facts.get('answers', {}) if isinstance(facts, dict) else {}
    given = set()
    for value in answers.values():
        given.update(as_list(value) if isinstance(value, (str, list)) else [])
    texts = []
    for row in ready['rows']:
        if row['from'] != 'answer' or row['status'] != 'PASS' or row['value'] is None:
            continue
        for value in as_list(row['value']):
            if value not in given:
                raise ValueError('a value is not an answer in the facts file; it cannot be quoted')
            if value not in texts:
                texts.append(value)
    rows = ['  ' + json.dumps({'id': 'F%02d' % n, 'text': text, 'sha256': _sha(text)}, ensure_ascii=False)
            for n, text in enumerate(texts, 1)]
    return '{"source_sha256": "%s",\n "pieces": [\n%s\n ]}\n' % (hashlib.sha256(raw_facts).hexdigest(), ',\n'.join(rows))


def scope_slot(number: int, facts: dict) -> str:
    form = form_of(facts['form'])
    for field in form['fields']:
        if field.get('scope_cross_check'):
            picked = as_list(facts['answers'].get(field['id']))
            description = str(facts['answers'].get(field['scope_cross_check']) or '')
            if number <= len(picked) and description.strip():
                return 'Kind of work: %s\nDescription: %s\n' % (picked[number - 1], ' '.join(description.split()))
    return EMPTY_SLOT + '\n'


def scope_marks(facts: dict, answers: list) -> dict:
    marks = []
    for number, answer in enumerate(answers, 1):
        said = answer.get('says') if isinstance(answer, dict) else None
        if said in (None, 'empty-slot'):
            continue
        slot = scope_slot(number, facts)
        kind = slot.split('\n', 1)[0].replace('Kind of work: ', '')
        if said == 'no':
            marks.append({'slot': number, 'kind': kind, 'mark': 'The description does not seem to mention this kind of work. Ask the owner.'})
        elif said == 'unclear':
            marks.append({'slot': number, 'kind': kind, 'mark': 'Unclear whether the description covers this kind of work.'})
    return {'marks': marks, 'count': len(marks), 'changes_made': 0}


def fill_plan(facts: dict, ready: dict) -> dict:
    form = form_of(facts['form'])
    by_id = {row['id']: row for row in ready['rows']}
    steps = []
    for field in form['fields']:
        if field.get('form') is False:
            continue
        row = by_id[field['id']]
        label = field.get('label') or field['id']
        base = {'page': field['page'], 'label': label, 'field': field['id'], 'verified': bool(field.get('label_verified'))}
        if row['status'] == 'NOT-ASKED':
            continue
        if field.get('owner_only') or owner_only_label(label) or owner_only_label(field['page']):
            steps.append({**base, 'action': 'leave_for_owner', 'value': None})
        elif row['status'] in ('MISSING', 'SUSPECT'):
            steps.append({**base, 'action': 'ask', 'value': None, 'why': row['status'] + ': ' + row['reason']})
        elif field['type'] == 'multi':
            for value in as_list(row['value']):
                steps.append({**base, 'action': 'tick', 'value': value})
        elif field['type'] in ('choice', 'yesno'):
            steps.append({**base, 'action': 'select', 'value': str(row['value'])})
        elif row['value'] is not None:
            steps.append({**base, 'action': 'type', 'value': str(row['value'])})
    steps.append({'page': 'Review', 'label': 'STOP', 'field': None, 'verified': True, 'action': 'stop', 'value': form['stop_line']})
    for number, step in enumerate(steps, 1):
        step['n'] = number
    return {'form': facts['form'], 'portal': form['portal'], 'steps': steps,
            'unverified_labels': sum(1 for step in steps if not step['verified']),
            'guessed_options': sorted(field['id'] for field in form['fields'] if field.get('options') and field.get('source') is None),
            'note': form.get('unverified_note', '')}


def guard(plan: dict) -> dict:
    """The hard rule. Refuses any plan that could submit, pay, sign or certify, or that does not end in STOP."""
    problems = []
    steps = plan.get('steps') if isinstance(plan, dict) else None
    if not isinstance(steps, list) or not steps:
        return {'ok': False, 'submits': 0, 'pays': 0, 'problems': ['there is no plan']}
    submits = pays = 0
    for step in steps:
        if not isinstance(step, dict):
            problems.append('a step is not an object')
            continue
        action = step.get('action')
        if action not in ACTIONS:
            problems.append(f"step {step.get('n')}: action {action!r} is not allowed")
        words = plain_label(' '.join(str(step.get(key) or '') for key in ('label', 'page')))
        if action not in ('leave_for_owner', 'stop') and owner_only_label(words):
            found = OWNER_ONLY_WORDS.search(words)
            hit = found.group(0).lower() if found else 'a label with look-alike letters'
            problems.append(f"step {step.get('n')}: {hit!r} is the owner's to do")
            submits += hit.startswith('submit')
            pays += bool(re.match(r'(pay|fee|checkout|check out|credit|card|cvv|purchase|place order|order)', hit))
        value = step.get('value')
        if action in ('type', 'select', 'tick') and isinstance(value, str) and re.search(r'[\x00-\x1f`]', value):
            problems.append(f"step {step.get('n')}: the value holds a line break or backtick")
        if action in ('type', 'select', 'tick') and step.get('value') is None:
            problems.append(f"step {step.get('n')}: nothing to fill")
    last = steps[-1] if isinstance(steps[-1], dict) else {}
    if last.get('action') != 'stop':
        problems.append('the plan does not end in STOP')
    if sum(1 for step in steps if isinstance(step, dict) and step.get('action') == 'stop') != 1:
        problems.append('the plan must hold exactly one STOP')
    return {'ok': not problems, 'submits': submits, 'pays': pays, 'problems': problems}


def plan_quoted(plan: dict, store: dict, facts: dict) -> dict:
    form = form_of(facts['form'])
    pieces = {piece['text']: piece['id'] for piece in store.get('pieces', [])}
    options = {str(option) for field in form['fields'] for option in field.get('options', [])}
    options.add(form['stop_line'])
    options.update(field['when_off_value'] for field in form['fields'] if field.get('when_off_value'))
    picks, unknown = [], []
    for step in plan['steps']:
        value = step.get('value')
        if value is None:
            continue
        if value in pieces:
            picks.append({'step': step['n'], 'id': pieces[value]})
        elif value in options:
            picks.append({'step': step['n'], 'id': 'FORM'})
        else:
            unknown.append(step['n'])
    return {'ok': not unknown, 'quoted': len(picks), 'not_quoted_steps': unknown}


def shown(value) -> str:
    """A value as the sheet prints it: one line, no backticks or table bars, so no answer can draw its own heading or step."""
    text = ' '.join(plain_label(value).split())
    return text.replace('`', "'").replace('|', '/')


STATUS_WORDS = {'PASS': 'OK (shape only)', 'MISSING': 'Missing', 'SUSPECT': 'Check this', 'OWNER': 'Yours to do'}


def sheet(facts: dict, ready: dict, plan: dict, marks: dict, guarded: dict) -> str:
    form = form_of(facts['form'])
    lines = ['# Fill sheet: ' + form['title'], '', 'Portal: ' + form['portal'], '',
             '**' + form['stop_line'] + '**', '',
             'Nothing was submitted, paid, signed or uploaded. "OK (shape only)" means an answer has the right form; '
             'nothing was checked against City, tax or licence records.', '']
    if plan.get('unverified_labels'):
        lines += ['> ' + form.get('unverified_note', ''), '']
    if plan.get('guessed_options'):
        lines += ['> The choices offered for these questions are guesses until the portal is walked: '
                  + ', '.join(plan['guessed_options']) + '.', '']
    counts = ready['counts']
    lines += ['## Readiness', '',
              'OK %d · Missing %d · Check this %d · Yours to do %d' % (
                  counts['PASS'], counts['MISSING'], counts['SUSPECT'], counts['OWNER']), '',
              '| Question | Status | Why |', '|---|---|---|']
    labels = {field['id']: field.get('label') or field.get('ask') or field['id'] for field in form['fields']}
    for row in ready['rows']:
        if row['status'] != 'NOT-ASKED':
            lines.append('| %s | %s | %s |' % (shown(labels[row['id']]), STATUS_WORDS.get(row['status'], row['status']), shown(row['reason'])))
    lines += ['', '## Documents to have ready', '']
    lines += ['- [ ] ' + doc['name'] for doc in ready['documents']] or ['- none']
    if ready['notes']:
        lines += ['', '## Notes', ''] + ['- ' + note for note in ready['notes']]
    if marks.get('marks'):
        lines += ['', '## Second look (marks only, nothing changed)', '']
        lines += ['- %s: %s' % (shown(mark['kind']), mark['mark']) for mark in marks['marks']]
    lines += ['', '## Fill steps', '']
    page = None
    for step in plan['steps']:
        if step['page'] != page:
            page = step['page']
            lines += ['', '### ' + shown(page), '']
        tag = '' if step['verified'] else ' (label unverified)'
        label = shown(step['label'])
        if step['action'] == 'stop':
            lines.append('%d. **%s**' % (step['n'], step['value']))
        elif step['action'] == 'ask':
            lines.append('%d. %s%s: NEEDS AN ANSWER (%s)' % (step['n'], label, tag, shown(step.get('why', ''))))
        elif step['action'] == 'leave_for_owner':
            lines.append('%d. %s%s: yours to do' % (step['n'], label, tag))
        else:
            lines.append('%d. %s%s: %s `%s`' % (step['n'], label, tag, step['action'], shown(step['value'])))
    lines += ['', 'Guard: %s. Submit steps: %d. Pay steps: %d.' % ('passed' if guarded.get('ok') else 'REFUSED', guarded.get('submits', 0), guarded.get('pays', 0)), '']
    return '\n'.join(lines)


def receipt(check: dict, ready: dict, plan: dict, guarded: dict, quoted: dict, marks: dict) -> dict:
    counts = ready['counts']
    ready_to_file = bool(check.get('ok') and guarded.get('ok') and quoted.get('ok')
                         and counts['MISSING'] == 0 and counts['SUSPECT'] == 0)
    return {'ready_for_owner_review': ready_to_file, 'submit': False, 'pay': False,
            'portal_labels_verified': plan.get('unverified_labels', 0) == 0, 'guessed_options': plan.get('guessed_options', []),
            'missing': counts['MISSING'], 'suspect': counts['SUSPECT'], 'marks': marks.get('count', 0),
            'steps': len(plan['steps']), 'unverified_labels': plan.get('unverified_labels', 0),
            'checks': {'input': bool(check.get('ok')), 'guard': bool(guarded.get('ok')), 'quotes': bool(quoted.get('ok'))},
            'documents': [doc['name'] for doc in ready['documents']]}


# ---- the station switch ----------------------------------------------------------------------------------------


def run(station: str, root) -> str:
    root = Path(root)
    station = station or ''

    def raw(path: str):
        target = root / path
        return target.read_bytes() if target.is_file() else None

    def data(path: str):
        got = raw(path)
        if got is None:
            return None
        value, _error = load_json(got)
        return value

    if station == 'pmt-check-input':
        return dump(check_input(raw(FACTS) or b''))
    facts = data(FACTS)
    if station == 'pmt-form':
        return dump({'id': facts['form'], **form_of(facts['form'])})
    if station == 'pmt-readiness':
        return dump(readiness(facts))
    if station == 'pmt-facts-store':
        return facts_store(raw(FACTS), data('out/readiness.json'))
    if re.fullmatch(r'pmt-scope-slot-\d\d', station):
        return scope_slot(int(station[-2:]), facts)
    if station == 'pmt-scope-marks':
        return dump(scope_marks(facts, [data('out/scope-%02d.json' % n) or {} for n in range(1, SCOPE_SLOTS + 1)]))
    if station == 'pmt-fill-plan':
        return dump(fill_plan(facts, data('out/readiness.json')))
    if station == 'pmt-guard':
        return dump(guard(data('out/fill-plan.json')))
    if station == 'pmt-plan-quoted':
        return dump(plan_quoted(data('out/fill-plan.json'), data('out/facts-store.json'), facts))
    if station == 'pmt-sheet':
        return sheet(facts, data('out/readiness.json'), data('out/fill-plan.json'), data('out/scope-marks.json'), data('out/guard.json'))
    if station == 'pmt-receipt':
        return dump(receipt(data('out/input-check.json'), data('out/readiness.json'), data('out/fill-plan.json'),
                            data('out/guard.json'), data('out/plan-quoted.json'), data('out/scope-marks.json')))
    raise ValueError('Station contract mismatch')


def main() -> int:
    incoming = Path('/room/in')
    contract = json.loads((incoming / 'station/contract.json').read_bytes().decode('utf-8'))
    outputs = contract.get('outputs') or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError('each step writes one file')
    wrote = run(contract.get('station_id'), incoming)
    out_file = Path('/room/out') / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(wrote, encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
