"""Learning a permit form from a read-only walk-through. No model.

The first time a portal is used, a person (or an agent in the person's own signed-in browser) walks the application
pages WITHOUT typing anything and records each page's name and its field labels, as
    {"pages": [{"page": "Location", "labels": ["Street Number", "Street Name", ...]}, ...]}
This file matches those labels to the form profile's fields and says, for the owner to approve:
  matched     profile field -> the portal's real page and label (sets label_verified once approved)
  unmatched   portal labels no profile field covers (each becomes a new interview question to write)
  unseen      profile fields no portal label matched (wrong guess, or on a page not walked yet)
  owner_only  labels that are the owner's to act on (submit, pay, sign, certify); never filled
Nothing is changed by this file: it writes a proposal. Run: python3 permit_learn.py FORM_ID walkthrough.json
"""
from __future__ import annotations

import difflib
import json
import re
import sys
from pathlib import Path

try:
    from .station_scripts.permit_steps import FORMS, owner_only_label, plain_label
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'station_scripts'))
    from permit_steps import FORMS, owner_only_label, plain_label  # type: ignore

STOP_WORDS = {'the', 'of', 'a', 'an', 'and', 'or', 'number', 'no', 'your', 'please', 'enter', 'select'}


def _words(text):
    return {w for w in re.findall(r'[a-z0-9]+', text.lower()) if w not in STOP_WORDS}


def _score(label, field):
    names = [field.get('label') or '', field.get('ask') or '', field['id'].replace('_', ' ')] + list(field.get('aka', []))
    best = 0.0
    for name in names:
        a, b = _words(label), _words(name)
        overlap = len(a & b) / max(1, len(a | b))
        ratio = difflib.SequenceMatcher(None, label.lower(), name.lower()).ratio()
        best = max(best, 0.6 * overlap + 0.4 * ratio)
    return best


def propose(form_id: str, walkthrough: dict, threshold: float = 0.45) -> dict:
    fields = [f for f in FORMS[form_id]['fields'] if f.get('form') is not False and not f.get('owner_only')]
    labels, owner_only = [], []
    for page in walkthrough.get('pages', []) if isinstance(walkthrough, dict) else []:
        if not isinstance(page, dict):
            continue
        for label in page.get('labels', []) or []:
            if not isinstance(label, str) or not plain_label(label):
                continue
            if owner_only_label(label) or owner_only_label(page.get('page', '')):
                owner_only.append({'page': page.get('page'), 'label': label})
            else:
                labels.append((str(page.get('page')), label))
    # Best pairs first across the whole walk-through, so one early weak match cannot push a later strong one aside.
    pairs = sorted(((_score(plain_label(label), f), n, f['id']) for n, (_page, label) in enumerate(labels) for f in fields),
                   key=lambda row: (-row[0], row[1], row[2]))
    matched, used_labels, used_fields = {}, set(), set()
    for score, n, fid in pairs:
        if score < threshold:
            break
        if n in used_labels or fid in used_fields:
            continue
        used_labels.add(n)
        used_fields.add(fid)
        matched[n] = {'field': fid, 'page': labels[n][0], 'label': labels[n][1], 'score': round(score, 2)}
    return {'form': form_id, 'matched': [matched[n] for n in sorted(matched)],
            'unmatched': [{'page': page, 'label': label} for n, (page, label) in enumerate(labels) if n not in matched],
            'unseen': [f['id'] for f in fields if f['id'] not in used_fields], 'owner_only': owner_only,
            'approve_note': 'Nothing is changed until the owner approves. Approved matches set page, label and label_verified.'}


def apply(form_id: str, approved: list) -> list:
    """The profile's fields with approved matches applied, for a reviewed edit of permit_steps.FORMS."""
    by_id = {row['field']: row for row in approved}
    out = []
    for field in FORMS[form_id]['fields']:
        row = by_id.get(field['id'])
        out.append({**field, 'page': row['page'], 'label': row['label'], 'label_verified': True} if row else dict(field))
    return out


if __name__ == '__main__':
    print(json.dumps(propose(sys.argv[1], json.loads(Path(sys.argv[2]).read_text())), indent=1))
