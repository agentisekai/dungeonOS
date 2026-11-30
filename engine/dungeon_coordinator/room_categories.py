"""Purpose labels are independent of execution technology and acceptance gates."""
from __future__ import annotations

import re

PURPOSE_CATEGORIES = ('Unclassified', 'Intake & Clarification', 'Research & Retrieval', 'Planning',
                      'Build', 'Transform', 'Validation & Testing', 'Review & Audit',
                      'Security & Scope', 'Delivery & Packaging', 'Diagnosis & Repair',
                      'Routing & Orchestration', 'Learning & Retrospective')
_RULES = (
    ('Diagnosis & Repair', ('doctor', 'diagnos', 'troubleshoot', 'repair')),
    ('Security & Scope', ('security', 'scope guard', 'scope audit', 'confinement')),
    ('Routing & Orchestration', ('routing', 'orchestrat', 'pathfind', 'front desk')),
    ('Learning & Retrospective', ('retrospective', 'retro', 'conversion')),
    ('Intake & Clarification', ('intake', 'clarif', 'interview', 'grill', 'narrow question')),
    ('Research & Retrieval', ('research', 'retriev', 'librarian', 'lookup', 'gather evidence')),
    ('Validation & Testing', ('validat', 'verif', 'test', 'tdd', 'citation check')),
    ('Review & Audit', ('review', 'audit', 'check citation')),
    ('Delivery & Packaging', ('deliver', 'packag', 'export', 'publish', 'final report')),
    ('Planning', ('plan', 'design', 'specification', 'spec lock')),
    ('Transform', ('transform', 'extract', 'filter', 'sort', 'normalize', 'convert', 'reformat', 'migrate', 'resize', 'clean')) ,
    ('Build', ('code surgeon', 'build', 'implement', 'creat', 'generat', 'write', 'patch')),
)


def room_purpose(room):
    explicit = room.get('purpose_category')
    if explicit == 'Build & Transform':
        if room.get('purpose_category_origin') != 'suggested':
            return {'purpose_category': 'Unclassified', 'purpose_category_origin': 'needs_recategorization',
                    'purpose_category_legacy': explicit}
        explicit = None
    if explicit:
        return {'purpose_category': validate_purpose(explicit),
                'purpose_category_origin': room.get('purpose_category_origin') or 'operator'}
    text = re.sub(r'[^a-z0-9]+', ' ', ' '.join(str(room.get(k) or '') for k in ('label', 'purpose')).lower())
    category = next((name for name, terms in _RULES if any(term in text for term in terms)), 'Unclassified')
    return {'purpose_category': category, 'purpose_category_origin': 'suggested'}


def validate_purpose(value):
    if value not in PURPOSE_CATEGORIES:
        raise ValueError('Choose a supported room purpose category')
    return value
