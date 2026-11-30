"""Offline deterministic steps of the Writing & Editing level. One file, all its script rooms; no model.

Owner, 2026-11-28/29: "script first"; "a room points at stored text, it does not retype it"; "the gates should only be
testing for the premise of the question that part is answering"; "No room should have a checklist. Each item on a
checklist should be a room."; "I don't want to fail work a simple script can fix"; "I thought rooms are small and a
bunch aren't an issue".

  writing-number-notes        cuts the source notes into lines and labels each one (N1, N2, ...); a "# Restricted"
                              section is set aside and never labelled
  writing-notes-gate          quest gate of "Know the notes": the labelled lines are the source's own words, none lost
                              or invented, and the main point is a line of them (the first one pointed at)
  writing-slot-01..14         one candidate line per slot file, with the request; an empty slot starts with EMPTY-SLOT
                              and carries the answer, so no model is asked a question that does not exist
  writing-collect-picks       collects the fourteen yes/no answers into out/points.json; the main line goes first.
                              A line that a planned figure rests on (see writing-basis-kept) is kept by script when
                              its room said no, and named (kept_as_basis)
  writing-basis-kept          2026-11-29, "failures known": which lines say how much was tested or for how long behind
                              a hedged figure the plan uses (found by script, by label: the two lines share a scope
                              word such as pilot and the other one states a count or a length of time), and whether
                              each of them is in the plan. One left out is a fault here, not a line under left_out
  writing-plan-gate           quest gate of "Plan": the plan is lines of the notes, none twice, the main line first;
                              counts the answers and names any line that was not asked about
  writing-kit                 the whole plan in one file: the request, the main point, the lines grouped by paragraph
  writing-para-kit-00..05     the kit of ONE paragraph room: the request and only that paragraph's notes (00 is the
                              opening: the request and the main point). No such paragraph, or one note with nothing to
                              join it to: EMPTY-SLOT and the answer
  writing-para-check-00..05   the check on ONE written paragraph: something was written (not every sentence is a note
                              word for word), no figure its notes do not have, made from its notes
  writing-join-draft          joins the checked paragraphs into out/draft.md, an empty line between them
  writing-draft-gate          quest gate of "Write": the kit is the plan, one paragraph per group, no figure added or
                              negated, something was written; names what the repair step will have to put back
  writing-qualifiers          each use of a hedged figure is still hedged; scope words kept; no certainty word added
  writing-leaks               credential-shaped text and restricted words in the draft; counts and kinds, never the text
  writing-repair              fixes what a script can fix: a sentence that lost a hedge is replaced by its note word
                              for word; a note whose figure or scope word was lost is put back in its paragraph;
                              restricted words and credential-shaped text are replaced by [removed]
  writing-check-gate          quest gate of "Check": the same checks, run again on the repaired piece
  writing-added-kit           the piece one labelled sentence per line (D1, D2, ...), with the notes as context
  writing-sentence-slot-01..18  the kit of ONE second-look room: one sentence of the piece and the notes of its paragraph
  writing-collect-adds-a/-b   collect nine yes/no answers each (a script room reads at most 16 files)
  writing-join-adds           the eighteen answers as one mark: out/spot-added.json
  writing-receipt             reads every quest gate, reports the second look's marks without acting on them; "ready"
                              is computed here and auto_publish is always false

The quote lock (2026-11-29). Owner: "it's the tokenization of a source. If they pick something. It's source should be
put in the lock and their fingerprints should agree"; "we want quotes that are accurate numbers that are right and
failures known". A store is the source cut into pieces, each with an id and a fingerprint. A room that points answers
with ids: {"lines": [{"id": "N3"}]}. Every place a script pastes a line of the notes into a file a later room or the
reader relies on is read back by a script room, quote by quote, and the lock json_pieces_match_store compares each
quote with the stored piece byte for byte and the store with the source.

  writing-notes-store         the store of the notes: one piece per labelled line (ids N1, N2, ...), each cut out of
                              in/source-notes.md byte for byte; a line that is not in the source that way stops here
  writing-notes-quoted        reads out/notes.md back: every labelled line, by its own label
  writing-slots-quoted        reads the fourteen slot files back: the line each one shows
  writing-kit-quoted          reads out/write-kit.md back: the main point and every planned line
  writing-para-kits-quoted    reads the six paragraph kits back: the main point, every note, a note a slot carries
  writing-repair-quoted       the sentences the repair step put into the piece: each must be a note word for word
  writing-piece-store         the store of the piece: one piece per labelled sentence (ids D1, D2, ...), each cut out
                              of out/piece.md byte for byte
  writing-added-kit-quoted    reads the notes shown as context in out/added-kit.md back
  writing-sentences-quoted-a/-b  read nine sentence slots back each: the notes shown (pieces of the notes) and the
                              sentence asked about (a piece of the piece)
  writing-quotes-gate         counts the quotes that were read back; the receipt reads it
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SLOTS = 14          # candidate lines asked about: with the main line, fifteen lines of notes. One collector reads them all.
PARAS = 5           # body paragraphs: fourteen lines, three to a paragraph. Paragraph 0 is the opening.
SENTENCES = 18      # sentences of the piece a second look is asked about: six paragraphs of three
EMPTY_SLOT = 'EMPTY-SLOT'
EMPTY_ANSWER = '{"line_is": "none"}'
# What a line room may answer (2026-11-29, one label from a short list): what the line is to the reader.
KEEP_LABELS = ('reader', 'basis')      # tells the reader something they need / says what the main point rests on
DROP_LABELS = ('crew', 'none')         # only of use to those who do the work / an empty slot
NO_PARAGRAPH = '(no paragraph)'
EMPTY_ADDS = '{"adds": "no"}'

# A word that makes a figure less than exact. "pilot" is not one: it says where a result comes from (SCOPE).
HEDGES = ('about', 'approximately', 'approx', 'around', 'roughly', 'nearly', 'almost', 'up to', 'at least', 'at most',
          'as much as', 'as many as', 'close to', 'just under', 'just over', 'estimated', 'estimate', 'estimates',
          'preliminary', 'projected', 'expected', 'provisional', 'unconfirmed', 'tentative', 'reported', 'may', 'might',
          'could', 'perhaps', 'possibly', 'maybe', 'probably', 'likely')
SCOPE = ('pilot', 'trial', 'sample', 'prototype')
CERTAINTY = ('always', 'never', 'guaranteed', 'guarantee', 'guarantees', 'proven', 'proves', 'certainly', 'definitely',
             'undoubtedly', 'no doubt', 'without doubt')
NEGATIONS = ('not', 'no', 'never', 'without', 'nor', 'neither')
STOCK_PHRASES = ('delve', 'in today\'s fast-paced world', 'it is important to note', 'it\'s important to note', 'in conclusion',
                 'game-changer', 'game changer', 'unlock the', 'tapestry', 'navigate the complexities', 'at the end of the day',
                 'needless to say', 'it goes without saying')
NUMBER_WORDS = {word: str(n) for n, word in enumerate(
    ('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen '
     'eighteen nineteen twenty').split())}
STOP = set(('the a an and or but of to in on at for from with by as is are was were be been it its this that these those '
            'their there than then when once per each every any all into over after before during because which who whom '
            'would should will can have has had not no one').split())
_ABBREVIATIONS = {'dr', 'mr', 'mrs', 'ms', 'prof', 'vs', 'e.g', 'i.e', 'approx', 'inc', 'fig', 'jr', 'sr', 'st'}
_MULTI = sorted({phrase for phrase in HEDGES + CERTAINTY if ' ' in phrase}, key=len, reverse=True)
_TOKEN = re.compile(r"\$?\d[\d,]*(?:\.\d+)?%?|[A-Za-z][A-Za-z'_-]*")
_LABEL = re.compile(r'^(N\d{1,4}):\s*(.*)$')
_RESTRICTED_HEADING = re.compile(r'^#+\s*(restricted|do not publish|internal only)\b', re.I)
_SECRETS = (('private_key_block', re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----')),
            ('aws_access_key', re.compile(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b')),
            ('openai_or_anthropic_key', re.compile(r'\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}')),
            ('github_token', re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,})')),
            ('slack_token', re.compile(r'\bxox[abprs]-[A-Za-z0-9-]{10,}')),
            ('bearer_token', re.compile(r'(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}')),
            ('json_web_token', re.compile(r'\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}')),
            ('password_assignment', re.compile(r'(?i)\b(?:password|passwd|secret|api[_-]?key|token)\s*[:=]\s*\S{6,}')))


# ---- cutting text ------------------------------------------------------------------------------------------

def _split_sentences(text: str) -> list[str]:
    """Sentences of one run of text. "Dr. Smith" and "J. Smith" do not end a sentence."""
    out: list[str] = []
    for piece in re.split(r'(?<=[.!?])\s+(?=[A-Z0-9"\'($\[])', ' '.join(text.split())):
        piece = piece.strip()
        if not piece:
            continue
        last = out[-1].split()[-1] if out else ''
        if out and last.endswith('.') and (last[:-1].lower() in _ABBREVIATIONS or re.fullmatch(r'[A-Z]\.', last)):
            out[-1] += ' ' + piece
        else:
            out.append(piece)
    return out


def _paragraphs(text: str) -> list[list[str]]:
    """The piece as paragraphs (split at an empty line), each a list of sentences."""
    blocks = re.split(r'\n\s*\n', text.replace('\r\n', '\n').strip())
    return [sentences for sentences in (_split_sentences(block) for block in blocks) if sentences]


def _sentences(text: str) -> list[str]:
    return [sentence for paragraph in _paragraphs(text) for sentence in paragraph]


def _split_source(notes: str) -> tuple[list[str], list[str]]:
    """(lines a room may see, lines of the restricted section). The restricted section runs from its heading to the next heading."""
    body, restricted, inside = [], [], False
    for raw in notes.replace('\r\n', '\n').split('\n'):
        line = raw.strip()
        if line.startswith('#'):
            inside = bool(_RESTRICTED_HEADING.match(line))
            if inside:
                continue
        if not line:
            continue
        (restricted if inside else body).append(line)
    return body, restricted


def restricted_words(notes: str) -> list[str]:
    """One restricted word or phrase per line of the "# Restricted" section of the source notes."""
    words: list[str] = []
    for line in _split_source(notes)[1]:
        word = re.sub(r'^(?:[-*+]|\d+[.)])\s+', '', line).strip().strip('.')
        if len(word) >= 3 and word.lower() not in [w.lower() for w in words]:
            words.append(word)
    return words


def number_notes(notes: str) -> str:
    """One labelled line per sentence or bullet. A heading is kept as context, without a label."""
    out, count = [], 0
    for line in _split_source(notes)[0]:
        if line.startswith('#'):
            out.append(line)
            continue
        line = re.sub(r'^(?:[-*+]|\d+[.)])\s+', '', line)
        for piece in _split_sentences(line):
            if re.search(r'[A-Za-z0-9]', piece):
                count += 1
                out.append(f'N{count}: {piece}')
    if not count:
        raise ValueError('source-notes.md has no lines to label')
    if count > 9999:
        raise ValueError('source-notes.md has more than 9999 lines; a label holds four digits')
    return '\n'.join(out) + '\n'


def _lines(notes: str) -> dict[str, str]:
    found = {}
    for raw in notes.split('\n'):
        match = _LABEL.match(raw.strip())
        if match:
            found[match.group(1)] = match.group(2)
    return found


def _pick_ids(value: object) -> list[str] | None:
    """The ids of an answer that points: [{"id": "N3"}], or one such object. None when it is not that shape.
    (The shape the lock json_pieces_match_store reads; a bare list of labels is the old shape and is not read.)"""
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return None
    ids = [pick.get('id') if isinstance(pick, dict) else None for pick in value]
    return ids if all(isinstance(label, str) for label in ids) else None


def _main_label(thesis: object, known: dict[str, str]) -> str | None:
    """The main line: the first label pointed at. The question is "which one line"; an answer that points at two or
    three is not refused for that (how many is not the premise), the first is kept and the rest are reported."""
    picked = _pick_ids(thesis.get('lines')) if isinstance(thesis, dict) else None
    if (picked is not None and 1 <= len(picked) <= 3 and all(label in known for label in picked)
            and len(set(picked)) == len(picked)):
        return picked[0]
    return None


def _also_pointed(thesis: object, known: dict[str, str]) -> list[str]:
    return _pick_ids(thesis['lines'])[1:] if _main_label(thesis, known) is not None else []


def _letters(text: str) -> int:
    return len(re.findall(r'[A-Za-z]', text))


def _word_in(word: str, text: str) -> bool:
    return re.search(r'(?<![A-Za-z])' + re.escape(word).replace(r'\ ', r'\s+') + r's?(?![A-Za-z])', text, re.I) is not None


def notes_gate(source: str, notes: str, thesis: object) -> dict:
    """Quest gate of "Know the notes". Compares the labelled file with the source itself, not with the numbering step."""
    body, restricted = _split_source(source)
    flat = ' '.join(' '.join(body).split())
    known, wrong = _lines(notes), []
    labels = [m.group(1) for m in (_LABEL.match(raw.strip()) for raw in notes.split('\n')) if m]
    if labels != [f'N{n}' for n in range(1, len(labels) + 1)] or not labels:
        wrong.append('the labels are not N1, N2, ... in order, each once')
    invented = [label for label, text in known.items() if ' '.join(text.split()) not in flat]
    if invented:
        wrong.append('lines that are not in the source word for word: ' + ', '.join(invented[:5]))
    unlabelled = ' '.join(raw for raw in notes.split('\n') if raw.strip() and not _LABEL.match(raw.strip()))
    if _letters(' '.join(known.values())) + _letters(unlabelled) != _letters(flat):
        wrong.append('the labelled file does not hold the same words as the source: something was lost or added')
    if any(_word_in(word, notes) for word in restricted_words(source) if not _word_in(word, flat)):
        wrong.append('a restricted word is in the labelled file')
    main = _main_label(thesis, known)
    if main is None:
        wrong.append('the main point is not a label of the notes (one to three labels; the first is used)')
    return {'ok': not wrong, 'wrong': wrong, 'lines': len(known), 'main_line': main,
            'also_pointed_at': _also_pointed(thesis, known), 'restricted_lines_set_aside': len(restricted)}


# ---- the Plan quest: one candidate line per slot ----------------------------------------------------------

def _one_line(text: str) -> str:
    return ' '.join(text.split())


def _candidates(notes: str, thesis: object) -> tuple[str, list[str], dict[str, str]]:
    known = _lines(notes)
    main = _main_label(thesis, known)
    if main is None:
        raise ValueError('thesis.json must name a line of notes.md')
    return main, [label for label in known if label != main], known


def slot(number: int, task: str, notes: str, thesis: object) -> str:
    """The kit of one yes/no room: the request, the main point and ONE other line. An empty slot carries its answer;
    no model is asked. The main point is shown since 2026-11-29: the room is asked whether the line says what a
    result rests on, and in runs q1-q4 it answered no for "The pilot covered 6 row houses ..." every time, having
    never been shown the result (the 18%) that line is the basis of."""
    _main, others, known = _candidates(notes, thesis)
    if not 1 <= number <= SLOTS:
        raise ValueError('no such slot')
    if number > len(others):
        return f'{EMPTY_SLOT}\n{EMPTY_ANSWER}\n'
    return f'Request: {_one_line(task) or "(none given)"}\nMain point: {known[_main]}\nLine: {known[others[number - 1]]}\n'


def _basis_of(known: dict[str, str]) -> dict[str, list[str]]:
    """{label of a line with a hedged figure: labels of the lines that say how much or how long that figure rests on}.
    By script, and narrow on purpose: line B is a basis of line F when both have the same scope word (pilot, trial,
    sample, prototype) and B states a count or a length of time (a figure that is not a percentage or a price).
    A basis that shares no scope word with its figure is not found by this rule."""
    figures = {}
    for label, text in known.items():
        tokens = _tokens(text)
        if any(kind == 'fig' and _hedge_at(tokens, index) for index, (kind, _value) in enumerate(tokens)):
            figures[label] = [word for word in SCOPE if _word_in(word, text)]
    found = {}
    for label, scope in figures.items():
        found[label] = [other for other, text in known.items() if other != label
                        and any(_word_in(word, text) for word in scope)
                        and any(kind == 'fig' and not value.endswith('%') and '$' + value not in text.replace(',', '')
                                for kind, value in _tokens(text))]
    return found


def basis_kept(notes: str, thesis: object, points: object) -> dict:
    """The check "every line a planned figure rests on is in the plan". A basis line left out is a fault with the
    labels of both lines. A basis line the script kept after its room said no is named, so the owner sees the room
    and the script disagreed."""
    known = _lines(notes)
    plan = points.get('lines') if isinstance(points, dict) else None
    plan = [label for label in plan if isinstance(label, str)] if isinstance(plan, list) else []
    basis = _basis_of(known)
    rows = [{'figure_line': label, 'rests_on': lines, 'in_plan': [line in plan for line in lines]}
            for label, lines in basis.items() if label in plan and lines]
    left_out = [{'figure_line': row['figure_line'], 'basis_line': line} for row in rows
                for line, inside in zip(row['rests_on'], row['in_plan']) if not inside]
    kept = points.get('kept_as_basis') if isinstance(points, dict) else None
    said = points.get('said_basis') if isinstance(points, dict) else None
    said = [label for label in said if isinstance(label, str)] if isinstance(said, list) else []
    by_rule = {line for lines in basis.values() for line in lines}
    wrong = []
    if not plan or _main_label(thesis, known) is None:
        wrong.append('the plan was not read')
    if left_out:
        wrong.append('the plan uses a figure and leaves out the line that says how much or how long it rests on: '
                     + ', '.join(f"{e['basis_line']} (for {e['figure_line']})" for e in left_out))
    return {'ok': not wrong, 'wrong': wrong, 'figures_with_a_basis': rows, 'basis_left_out': left_out,
            'kept_as_basis': kept if isinstance(kept, list) else [],
            'room_said_basis': said, 'room_said_basis_and_the_rule_did_not': [label for label in said if label not in by_rule],
            'rule': 'same scope word (' + ', '.join(SCOPE) + ') and a count or a length of time'}


def collect_picks(notes: str, thesis: object, answers: list) -> dict:
    """The answers of the line rooms as one list. The main line goes first; the rest keep the order of the notes.
    "unknown" keeps the line (a line is not dropped until it is judged). Fewer than two lines kept is no signal:
    every asked line is kept and the file says so."""
    main, others, _known = _candidates(notes, thesis)
    asked, not_asked = others[:SLOTS], others[SLOTS:]
    said, labels = [], []
    for index, _label in enumerate(asked):
        answer = answers[index] if index < len(answers) and isinstance(answers[index], dict) else {}
        label = answer.get('line_is')
        if label is None and answer.get('needed') in ('yes', 'no'):   # the shape rooms answered in before 2026-11-29,
            label = 'reader' if answer['needed'] == 'yes' else 'crew'  # still read so the records of those runs replay
        labels.append(label if label in KEEP_LABELS + DROP_LABELS else 'unknown')
        said.append('yes' if label in KEEP_LABELS else 'no' if label in DROP_LABELS else 'unknown')
    kept = [label for label, answer in zip(asked, said) if answer != 'no']
    fallback = len(asked) >= 2 and len(kept) < 2
    if fallback:
        kept = list(asked)
    # A line that a kept figure rests on is kept (a script can fix this, so the work is not failed for it), and named.
    basis, as_basis = _basis_of(_known), []
    for _again in range(len(asked) + 1):
        more = [line for label in [main] + kept for line in basis.get(label, []) if line in asked and line not in kept]
        if not more:
            break
        as_basis += list(dict.fromkeys(more))
        kept = [label for label in asked if label in kept or label in more]
    return {'lines': [main] + kept, 'main_line': main, 'asked': len(asked), 'yes': said.count('yes'), 'no': said.count('no'),
            'unsure': [label for label, answer in zip(asked, said) if answer == 'unknown'],
            'left_out': [label for label in asked if label not in kept], 'not_asked': not_asked,
            'empty_slots': SLOTS - len(asked), 'too_few_yes_all_kept': fallback, 'kept_as_basis': as_basis,
            'said_basis': [label for label, value in zip(asked, labels) if value == 'basis']}


def plan_gate(notes: str, thesis: object, points: object, basis_check: object = None) -> dict:
    """Quest gate of "Plan": the plan holds together. Counts the answers; names any line nobody was asked about."""
    known = _lines(notes)
    main = _main_label(thesis, known)
    picks = points.get('lines') if isinstance(points, dict) else None
    wrong = []
    if main is None:
        wrong.append('the main point is not a label of the notes')
    if (not isinstance(picks, list) or not picks or any(not isinstance(label, str) or label not in known for label in picks)
            or len(set(picks)) != len(picks)):
        wrong.append('the plan is not a list of different lines of the notes')
    elif main is not None and picks[0] != main:
        wrong.append('the main line is not the first line of the plan')
    elif len(picks) > SLOTS + 1:
        wrong.append('the plan holds more lines than were asked about')
    counts = {key: points.get(key) for key in ('asked', 'yes', 'no', 'empty_slots')} if isinstance(points, dict) else {}
    if len(counts) != 4 or any(type(value) is not int for value in counts.values()):
        wrong.append('points.json does not carry its counts')
    elif counts['asked'] + counts['empty_slots'] != SLOTS or counts['asked'] + len(points.get('not_asked') or []) + 1 != len(known):
        wrong.append('the counts do not add up to the lines of the notes')
    basis = basis_kept(notes, thesis, points)   # worked out again here from the notes; the room's own file is read too
    if basis['basis_left_out']:
        wrong.append(basis['wrong'][-1])
    if basis_check is not None and not (isinstance(basis_check, dict) and basis_check.get('ok') is True):
        wrong.append('the basis check did not pass')
    report = {key: (points.get(key) if isinstance(points, dict) else None) for key in
              ('asked', 'yes', 'no', 'unsure', 'left_out', 'not_asked', 'empty_slots', 'too_few_yes_all_kept')}
    report.update(basis_left_out=basis['basis_left_out'], kept_as_basis=basis['kept_as_basis'],
                  figures_with_a_basis=basis['figures_with_a_basis'], room_said_basis=basis['room_said_basis'])
    return {'ok': not wrong, 'wrong': wrong, 'notes': len(known), 'planned': len(picks) if isinstance(picks, list) else 0,
            'main_line': main, 'every_asked_line_said_yes': bool(counts.get('asked')) and counts.get('yes') == counts.get('asked'),
            **report}


# ---- the Write quest ---------------------------------------------------------------------------------------

def brief(task: str) -> dict:
    """The old pack's three intake fields, read from the words of the request, with the old defaults."""
    low = ' ' + task.lower() + ' '
    piece = next((name for name, words in (('technical report', ('report',)), ('article', ('article', 'blog', 'newsletter')),
                                           ('proposal', ('proposal',)), ('client memo', ('memo',)))
                  if any(word in low for word in words)), 'client memo (the request names no kind; this is the default)')
    if any(word in low for word in ('technical', 'engineer', 'specialist', 'peer')):
        tone = 'technical, for a reader who knows the subject'
    elif any(word in low for word in ('public', 'editorial', 'newsletter', 'article', 'blog')):
        tone = 'for the general public'
    else:
        tone = 'plain words, for a reader who decides and is not a specialist'
    style = re.search(r'(?i)\bstyle(?: notes)?\s*:\s*(.+)$', task.strip())
    return {'piece': piece, 'tone': tone, 'style': _one_line(style.group(1)) if style else 'none given'}


def _groups(lines: list) -> list:
    """Paragraphs of two or three lines, in order; never one line alone when there are two or more."""
    if not lines:
        return []
    count = -(-len(lines) // 3)
    size, extra = divmod(len(lines), count)
    out, at = [], 0
    for n in range(count):
        take = size + (1 if n < extra else 0)
        out.append(lines[at:at + take])
        at += take
    return out


def kit(task: str, notes: str, points: object) -> str:
    known = _lines(notes)
    chosen = points.get('lines') if isinstance(points, dict) else None
    if not isinstance(chosen, list) or not chosen or any(label not in known for label in chosen):
        raise ValueError('points.json must list lines of notes.md')
    chosen = list(dict.fromkeys(chosen))
    about = brief(task)
    head = (f'Request: {_one_line(task) or "(none given)"}\nPiece: {about["piece"]}\nTone: {about["tone"]}\n'
            f'Style notes: {about["style"]}\n\nMain point: {known[chosen[0]]}\n')
    body = ''.join(f'\nParagraph {n}:\n' + ''.join(f'- {known[label]}\n' for label in group)
                   for n, group in enumerate(_groups(chosen[1:]), 1))
    return head + body


def _read_kit(kit_text: str) -> tuple[str, list[str]]:
    """(main point, notes) of a writing kit."""
    main = next((line[len('Main point:'):].strip() for line in kit_text.split('\n') if line.startswith('Main point:')), '')
    return main, [line[2:].strip() for line in kit_text.split('\n') if line.startswith('- ')]


def _kit_parts(kit_text: str) -> tuple[dict, str, list]:
    """(the Request / Piece / Tone / Style notes lines, the main point, the notes of each paragraph) of a writing kit."""
    head: dict = {}
    main, groups = '', []
    for raw in kit_text.split('\n'):
        line = raw.strip()
        if re.fullmatch(r'Paragraph \d+:', line):
            groups.append([])
        elif line.startswith('- ') and groups:
            groups[-1].append(line[2:].strip())
        elif line.startswith('Main point:') and not main:
            main = line[len('Main point:'):].strip()
        else:
            field = re.match(r'(Request|Piece|Tone|Style notes):\s*(.*)$', line)
            if field and not main and not groups:
                head.setdefault(field.group(1), field.group(2).strip())
    return head, main, groups


def _whole(note: str) -> str:
    return note if note[-1:] in '.!?' else note + '.'


def para_kit(number: int, kit_text: str) -> str:
    """The kit of ONE paragraph room. 0 is the opening: the request and the main point. 1..PARAS: the request and
    only that paragraph's notes. No such paragraph: EMPTY-SLOT and "(no paragraph)". One note alone has nothing to be
    joined to, so there is no question: EMPTY-SLOT and the note itself, and no model is asked."""
    head, main, groups = _kit_parts(kit_text)
    if not 0 <= number <= PARAS:
        raise ValueError('no such paragraph slot')
    if not main:
        raise ValueError('write-kit.md has no main point')
    if len(groups) > PARAS:
        raise ValueError('write-kit.md has more paragraphs than there are paragraph rooms')
    style = head.get('Style notes', 'none given')
    top = f'Request: {head.get("Request") or "(none given)"}\n'
    tone = f'Tone: {head.get("Tone") or "plain words"}\n' + (f'Style notes: {style}\n' if style != 'none given' else '')
    if number == 0:
        return top + f'Piece: {head.get("Piece") or "client memo"}\n' + tone + f'\nMain point: {main}\n'
    if number > len(groups):
        return f'{EMPTY_SLOT}\n{NO_PARAGRAPH}\n'
    notes = groups[number - 1]
    if len(notes) == 1:
        return f'{EMPTY_SLOT}\n{_whole(notes[0])}\n'
    return top + tone + '\nNotes for this paragraph:\n' + ''.join(f'- {note}\n' for note in notes)


def _one_block(text: str) -> str:
    """A paragraph as one block of text: lines joined, list markers dropped (a script can fix a layout)."""
    lines = [re.sub(r'^(?:[-*+]|\d+[.)])\s+', '', raw.strip()) for raw in text.replace('\r\n', '\n').split('\n')]
    return ' '.join(' '.join(line for line in lines if line).split())


def _share(notes_text: str, written: str) -> float:
    words = _content(notes_text)
    return len(words & _content(written)) / len(words) if words else 1.0


def para_check(kit_text: str, text: str) -> dict:
    """The check on ONE paragraph room, against that room's own kit. It refuses a paragraph that is only the notes
    pasted, a figure the notes (and the request) do not have, a sentence written twice, and text that is not made
    from the notes. A figure that was lost and a note that looks unused are reported: the repair step puts a lost
    figure back, so the work is not failed for it."""
    report = {'asked': True, 'empty': False, 'notes': 0, 'sentences': 0, 'copied_word_for_word': 0,
              'missing_figures': [], 'added_figures': [], 'notes_maybe_not_used': []}
    if kit_text.startswith(EMPTY_SLOT + '\n'):
        carried = _one_line(kit_text[len(EMPTY_SLOT) + 1:])
        same, empty = _one_line(text) == carried, carried == NO_PARAGRAPH
        report.update(asked=False, empty=empty, notes=0 if empty else 1, sentences=0 if empty else len(_split_sentences(carried)))
        return {'ok': same, 'wrong': [] if same else ['the slot carried its answer and this file is not that answer'], **report}
    head, main, _groups_of_a_whole_kit = _kit_parts(kit_text)
    notes = [main] if main else [line[2:].strip() for line in kit_text.split('\n') if line.startswith('- ')]
    block = _one_block(text)
    sentences = _split_sentences(block)
    joined = '\n\n'.join(notes)
    allowed = set(_figures(joined)) | set(_figures(head.get('Request', '')))
    written, spelled = _figures(block), _spelled(block)
    missing = [figure for figure in _figures(joined) if figure not in written and figure not in spelled]
    added = [figure for figure in written if figure not in allowed]
    plain_notes = {_plain(note) for note in notes}
    copied = [sentence for sentence in sentences if _plain(sentence) in plain_notes]
    plain_sentences = [_plain(sentence) for sentence in sentences]
    wrong = []
    if not notes:
        wrong.append('the kit of this paragraph has no notes')
    if not sentences:
        wrong.append('the paragraph is empty')
    elif len(copied) == len(sentences):
        wrong.append('nothing was written: every sentence is a note of the kit, word for word')
    if added:
        wrong.append('figures that are not in the notes of this paragraph: ' + ', '.join(added))
    if len(set(plain_sentences)) != len(plain_sentences):
        wrong.append('a sentence is written twice')
    if sentences and notes and _share(joined, block) < 0.25:
        wrong.append('the paragraph is not made from its notes')
    report.update(notes=len(notes), sentences=len(sentences), copied_word_for_word=len(copied), missing_figures=missing,
                  added_figures=added, notes_maybe_not_used=[note[:160] for note in notes if _share(note, block) < 1 / 3])
    return {'ok': not wrong, 'wrong': wrong, **report}


def join_draft(texts: list) -> str:
    """The paragraphs, in order, an empty line between them. A slot with no paragraph adds nothing."""
    blocks = [_one_block(text) for text in texts]
    kept = [block for block in blocks if block and block != NO_PARAGRAPH]
    if not kept:
        raise ValueError('there is no paragraph to join')
    return '\n\n'.join(kept) + '\n'


def _tokens(sentence: str) -> list:
    """(kind, value) per token; kind is 'fig' (value is the figure's key: digits, with % when it is a percentage) or 'word'."""
    text = sentence.replace('’', "'")
    for phrase in _MULTI:
        text = re.sub(r'(?i)\b' + phrase.replace(' ', r'\s+') + r'\b', phrase.replace(' ', '_'), text)
    raw = _TOKEN.findall(text)
    out = []
    for index, token in enumerate(raw):
        if token[0].isdigit() or token[0] == '$':
            core = token.strip('$').rstrip(',').replace(',', '')
            percent = core.endswith('%') or (index + 1 < len(raw) and raw[index + 1].lower() in ('percent', 'pct'))
            core = core.rstrip('%').rstrip('.')
            if core:
                out.append(('fig', core + ('%' if percent else '')))
        else:
            out.append(('word', token.lower().replace('_', ' ')))
    return out


def _all_tokens(text: str) -> list:
    return [_tokens(sentence) for sentence in _sentences(text)]


def _figures(text: str) -> list[str]:
    return list(dict.fromkeys(value for tokens in _all_tokens(text) for kind, value in tokens if kind == 'fig'))


def _spelled(text: str) -> set:
    return {NUMBER_WORDS[value] for tokens in _all_tokens(text) for kind, value in tokens if kind == 'word' and value in NUMBER_WORDS}


def _hedge_at(tokens: list, index: int) -> str | None:
    """The hedge that belongs to the figure at `index`: before it with no other figure between, or within two words after."""
    for kind, value in reversed(tokens[:index]):
        if kind == 'fig':
            break
        if value in HEDGES:
            return value
    for kind, value in tokens[index + 1:index + 3]:
        if kind == 'fig':
            break
        if value in HEDGES:
            return value
    return None


def _negated_at(tokens: list, index: int) -> bool:
    return any(kind == 'word' and (value in NEGATIONS or value.endswith("n't")) for kind, value in tokens[max(0, index - 3):index])


def _content(text: str) -> set:
    return {value[:4] for tokens in _all_tokens(text) for kind, value in tokens if kind == 'word' and len(value) >= 4 and value not in STOP}


def _plain(text: str) -> str:
    return re.sub(r'[^a-z0-9]+', ' ', text.lower()).strip()


def _figure_compare(kit_text: str, draft: str) -> tuple:
    """(figures of the kit's notes, those missing from the draft, those in the draft that neither notes nor request have)."""
    main, notes = _read_kit(kit_text)
    wanted = _figures('\n\n'.join([main] + notes))
    asked_for = _figures(_kit_parts(kit_text)[0].get('Request', ''))
    written, spelled = _figures(draft), _spelled(draft)
    return (wanted, [f for f in wanted if f not in written and f not in spelled],
            [f for f in written if f not in wanted and f not in asked_for])


def draft_gate(notes: str, points: object, kit_text: str, draft: str) -> dict:
    """Quest gate of "Write": the draft is made from the kit, and the kit from the plan. Says what is wrong.
    A figure missing from the draft and a line that looks unused are named and do not stop the level: the repair step
    of the next quest puts a lost figure back, and its gate requires every figure. A paraphrase is not a fault."""
    known = _lines(notes)
    main, kit_notes = _read_kit(kit_text)
    plan = points.get('lines') if isinstance(points, dict) else None
    planned = [known.get(label) for label in plan] if isinstance(plan, list) else []
    kit_ok = bool(planned) and None not in planned and [main] + kit_notes == planned
    wanted, missing, added = _figure_compare(kit_text, draft)
    paragraphs = _paragraphs(draft)
    sentences = [sentence for paragraph in paragraphs for sentence in paragraph]
    sources = [main] + kit_notes
    source_tokens = [_tokens(note) for note in sources]
    negated = []
    for sentence in sentences:
        tokens = _tokens(sentence)
        for index, (kind, value) in enumerate(tokens):
            if kind != 'fig' or value not in wanted or not _negated_at(tokens, index):
                continue
            if not any(k == 'fig' and v == value and _negated_at(note, i) for note in source_tokens for i, (k, v) in enumerate(note)):
                negated.append({'figure': value, 'draft_sentence': sentence[:200]})
    draft_words, draft_figures = _content(draft), set(_figures(draft)) | _spelled(draft)
    not_used = []
    for note in sources:
        words = _content(note)
        share = len(words & draft_words) / len(words) if words else 1.0
        if share < 1 / 3 or any(figure not in draft_figures for figure in _figures(note)):
            not_used.append(note[:160])
    plain_sources = {_plain(note) for note in sources}
    copied = [sentence for sentence in sentences if _plain(sentence) in plain_sources]
    seen: dict = {}
    for sentence in sentences:
        seen[_plain(sentence)] = seen.get(_plain(sentence), 0) + 1
    stock = [phrase for phrase in STOCK_PHRASES if phrase in draft.lower()]
    wrong = []
    if not kit_ok:
        wrong.append('the writing kit is not the main point and the planned lines, in order')
    if added:
        wrong.append('figures in the draft that are not in the kit: ' + ', '.join(added))
    if negated:
        wrong.append('a figure is negated in the draft and not in the notes')
    groups = _kit_parts(kit_text)[2]
    share = _share('\n\n'.join(sources), draft)
    if sentences and len(paragraphs) != 1 + len(groups):
        wrong.append('the draft is not an opening and one paragraph for each group of the kit')
    if sentences and len(copied) == len(sentences):
        wrong.append('nothing was written: every sentence is a line of the kit, word for word')
    if any(count > 1 for count in seen.values()):
        wrong.append('a sentence is written twice')
    if sentences and share < 0.25:
        wrong.append('the draft is not made from the kit')
    if not sentences:
        wrong.append('the draft is empty')
    return {'ok': not wrong, 'wrong': wrong, 'kit_matches_plan': kit_ok, 'figures_in_kit': len(wanted),
            'groups_in_kit': len(groups), 'share_of_kit_words_in_draft': round(share, 2),
            'missing_from_draft': missing, 'not_in_kit': added, 'negated_figures': negated, 'lines_not_used': not_used,
            'paragraphs': len(paragraphs), 'sentences': len(sentences),
            'one_sentence_paragraphs': sum(1 for paragraph in paragraphs if len(paragraph) == 1),
            'sentences_copied_word_for_word': len(copied), 'repeated_sentences': sum(1 for n in seen.values() if n > 1),
            'stock_phrases': stock}


# ---- the Check quest ---------------------------------------------------------------------------------------

def qualifiers(kit_text: str, draft: str) -> dict:
    """Every use of a figure the notes hedge must be hedged in the draft; a scope word of the notes must stay in the
    piece (and in the opening when the main point has it); no certainty word that the notes do not have."""
    main, notes = _read_kit(kit_text)
    sources = [main] + notes
    hedged: dict = {}
    for note in sources:
        tokens = _tokens(note)
        for index, (kind, value) in enumerate(tokens):
            hedge = _hedge_at(tokens, index) if kind == 'fig' else None
            if hedge and value not in hedged:
                hedged[value] = (hedge, note)
    kept, dropped, seen = [], [], set()
    for number, sentence in enumerate(_sentences(draft)):
        tokens = _tokens(sentence)
        for index, (kind, value) in enumerate(tokens):
            if kind != 'fig' or value not in hedged:
                continue
            seen.add(value)
            hedge = _hedge_at(tokens, index)
            if hedge:
                kept.append({'figure': value, 'hedge': hedge, 'sentence_index': number})
            else:
                dropped.append({'figure': value, 'hedge_in_notes': hedged[value][0], 'note': hedged[value][1],
                                'sentence_index': number, 'draft_sentence': sentence[:200]})
    kit_all = '\n'.join(sources)
    paragraphs = _paragraphs(draft)
    opening = ' '.join(paragraphs[0]) if paragraphs else ''
    scope_dropped = []
    for word in SCOPE:
        if _word_in(word, kit_all) and not _word_in(word, draft):
            scope_dropped.append({'word': word, 'where': 'the piece'})
        elif _word_in(word, main) and not _word_in(word, opening):
            scope_dropped.append({'word': word, 'where': 'the opening'})
    certainty = [{'word': word, 'draft_sentence': next((s[:200] for s in _sentences(draft) if _word_in(word, s)), '')}
                 for word in CERTAINTY if _word_in(word, draft) and not _word_in(word, kit_all)]
    return {'checked': len(kept) + len(dropped), 'kept': kept, 'dropped': dropped,
            'not_used_in_draft': [{'figure': figure, 'note': hedged[figure][1][:160]} for figure in hedged if figure not in seen],
            'scope_words_in_notes': [word for word in SCOPE if _word_in(word, kit_all)], 'scope_dropped': scope_dropped,
            'certainty_added': certainty}


def leaks(draft: str, source: str = '') -> dict:
    """Counts and kinds only: the matched text is never written out. The patterns checked are named, so the limit is plain."""
    kinds = [name for name, pattern in _SECRETS if pattern.search(draft)]
    listed = restricted_words(source)
    restricted = sum(1 for word in listed if _word_in(word, draft))
    return {'leaks': len(kinds) + restricted, 'kinds': kinds, 'restricted_words_found': restricted,
            'patterns_checked': [name for name, _pattern in _SECRETS], 'restricted_words_listed': len(listed)}


def repair(source: str, kit_text: str, draft: str, qualifier_check: object, leak_check: object) -> str:
    """Fix what a script can fix. A sentence that lost a hedge is replaced by the note(s) its figures come from,
    word for word. A note whose figure is not in the draft, or whose scope word (pilot, trial, ...) was lost, is put
    back word for word in its own paragraph. Restricted words and credential-shaped text become [removed].
    Anything else is left alone."""
    main, notes = _read_kit(kit_text)
    sources = list(dict.fromkeys([main] + notes))
    home = {main: 0}
    for place, group in enumerate(_kit_parts(kit_text)[2], 1):
        for note in group:
            home.setdefault(note, place)
    dropped = qualifier_check.get('dropped') if isinstance(qualifier_check, dict) else None
    if not isinstance(dropped, list) or not isinstance(leak_check, dict) or type(leak_check.get('leaks')) is not int:
        raise ValueError('the two checks must be read before the draft is repaired')
    bad = {entry.get('sentence_index') for entry in dropped if isinstance(entry, dict)}
    text, number, changed = [], 0, False
    for paragraph in _paragraphs(draft):
        fixed: list = []
        for sentence in paragraph:
            if number in bad:
                figures = set(_figures(sentence))
                swap = [note for note in sources if figures & set(_figures(note))]
                if swap:
                    sentence, changed = ' '.join(note if note[-1:] in '.!?' else note + '.' for note in swap), True
            number += 1
            if sentence not in fixed:
                fixed.append(sentence)
        text.append(fixed)   # a paragraph: its sentences
    wholes = {_whole(note) for note in sources}

    def now() -> str:
        return '\n\n'.join(' '.join(paragraph) for paragraph in text)

    def put_back(note: str) -> bool:
        """The note, word for word, in its own paragraph: in place of the sentence that shares a figure with it
        (never in place of another note that is there word for word), otherwise at the end of that paragraph."""
        whole, at = _whole(note), home.get(note)
        if any(whole == sentence for paragraph in text for sentence in paragraph):
            return False
        if at is None or at >= len(text):
            text.append([whole])
            return True
        figures = set(_figures(note))
        for index, sentence in enumerate(text[at]):
            if sentence not in wholes and figures & set(_figures(sentence)):
                text[at][index] = whole
                return True
        text[at].append(whole)
        return True

    for _pass in range(len(sources) + 1):
        written = set(_figures(now())) | _spelled(now())
        lost = [note for note in sources if any(figure not in written for figure in _figures(note))]
        if not any([put_back(note) for note in lost]):
            break
        changed = True
    for word in SCOPE:
        holder = next((note for note in sources if _word_in(word, note)), None)
        if holder is not None and not _word_in(word, now()):
            changed = put_back(holder) or changed
        if _word_in(word, main) and text and not _word_in(word, ' '.join(text[0])):
            changed = put_back(main) or changed
    text = [' '.join(paragraph) for paragraph in text]
    piece = '\n\n'.join(text) + '\n' if changed else draft.replace('\r\n', '\n').rstrip('\n') + '\n'
    if leak_check['leaks']:
        for word in restricted_words(source):
            piece = re.sub(r'(?<![A-Za-z])' + re.escape(word).replace(r'\ ', r'\s+') + r's?(?![A-Za-z])', '[removed]', piece, flags=re.I)
        for _name, pattern in _SECRETS:
            piece = pattern.sub('[removed]', piece)
    return piece


def check_gate(source: str, kit_text: str, draft: str, piece: str) -> dict:
    """Quest gate of "Check": the checks, run again on the piece as repaired."""
    marks, found = qualifiers(kit_text, piece), leaks(piece, source)
    _wanted, missing, added = _figure_compare(kit_text, piece)
    before = _sentences(draft)
    replaced = [sentence for sentence in _sentences(piece) if sentence not in before and '[removed]' not in sentence]
    wrong = []
    if marks['dropped']:
        wrong.append('a hedged figure is used without its hedge')
    if marks['scope_dropped']:
        wrong.append('a scope word of the notes is missing: ' + ', '.join(f"{e['word']} ({e['where']})" for e in marks['scope_dropped']))
    if marks['certainty_added']:
        wrong.append('a certainty word that the notes do not have: ' + ', '.join(e['word'] for e in marks['certainty_added']))
    if found['leaks']:
        wrong.append('credential-shaped text or a restricted word is still in the piece')
    if missing or added:
        wrong.append('the figures of the piece are not the figures of the kit')
    if not piece.strip():
        wrong.append('the piece is empty')
    return {'ok': not wrong, 'wrong': wrong, 'hedged_figures_checked': marks['checked'], 'dropped': marks['dropped'],
            'scope_dropped': marks['scope_dropped'], 'certainty_added': marks['certainty_added'], 'leaks': found['leaks'],
            'leak_kinds': found['kinds'], 'patterns_checked': found['patterns_checked'],
            'sentences_replaced_by_their_note': len(replaced),
            'redactions': max(0, piece.count('[removed]') - draft.count('[removed]'))}


# ---- the second look's kit and the level receipt ---------------------------------------------------------

def added_kit(kit_text: str, piece: str) -> str:
    """Context without labels (the notes), then the piece one labelled sentence per line: only those can be pointed at."""
    main, notes = _read_kit(kit_text)
    context = ''.join(f'- {note}\n' for note in dict.fromkeys([main] + notes))
    lines = ''.join(f'D{n}: {sentence}\n' for n, sentence in enumerate(_sentences(piece), 1))
    return f'Notes the piece was written from:\n{context}\nThe piece, one sentence per line:\n{lines}'


def sentence_slot(number: int, kit_text: str, piece: str) -> str:
    """The kit of ONE second-look room: one sentence of the piece and the notes of the paragraph it stands in (the
    opening: the request and the main point). No such sentence: EMPTY-SLOT and the answer."""
    head, main, groups = _kit_parts(kit_text)
    if not 1 <= number <= SENTENCES:
        raise ValueError('no such sentence slot')
    flat = [(at, sentence) for at, paragraph in enumerate(_paragraphs(piece)) for sentence in paragraph]
    if number > len(flat):
        return f'{EMPTY_SLOT}\n{EMPTY_ADDS}\n'
    at, sentence = flat[number - 1]
    if at == 0:
        top, notes = f'Request: {head.get("Request") or "(none given)"}\n', [main]
    elif at <= len(groups):
        top, notes = '', groups[at - 1]
    else:
        top, notes = '', list(dict.fromkeys([main] + [note for group in groups for note in group]))
    return top + 'Notes:\n' + ''.join(f'- {note}\n' for note in notes) + f'\nSentence: {sentence}\n'


def _sentence_labels(added_kit_text: str) -> list[str]:
    return re.findall(r'(?m)^(D\d{1,4}):', added_kit_text)


def collect_adds(first: int, added_kit_text: str, answers: list) -> dict:
    """What the rooms of slots first, first+1, ... said, by the label of the sentence each was asked about."""
    labels = _sentence_labels(added_kit_text)
    said = {}
    for offset, answer in enumerate(answers):
        if first + offset <= len(labels):
            value = answer.get('adds') if isinstance(answer, dict) else None
            said[labels[first + offset - 1]] = value if value in ('yes', 'no') else 'unknown'
    return {'first_slot': first, 'slots': len(answers), 'sentences_in_piece': len(labels), 'said': said}


def join_adds(added_kit_text: str, *parts: object) -> dict:
    """The one mark of the second look "does the piece state anything the notes do not": yes when any room said yes,
    with the labels of those sentences. Sentences nobody was asked about are named."""
    labels = _sentence_labels(added_kit_text)
    said: dict = {}
    for part in parts:
        if isinstance(part, dict) and isinstance(part.get('said'), dict):
            said.update({label: value for label, value in part['said'].items() if label in labels})
    asked = labels[:SENTENCES]
    yes = [label for label in asked if said.get(label) == 'yes']
    return {'added': 'yes' if yes else 'no', 'lines': [{'id': label} for label in yes], 'no': sum(1 for label in asked if said.get(label) == 'no'),
            'unsure': [label for label in asked if said.get(label) not in ('yes', 'no')], 'asked': len(asked),
            'not_asked': labels[SENTENCES:], 'empty_slots': SENTENCES - len(asked)}


_GATE_KEYS = {'notes': ('ok', 'wrong', 'lines', 'main_line'),
              'plan': ('ok', 'wrong', 'planned', 'not_asked', 'yes', 'asked', 'basis_left_out'),
              'write': ('ok', 'wrong', 'kit_matches_plan', 'missing_from_draft', 'not_in_kit', 'sentences'),
              'check': ('ok', 'wrong', 'dropped', 'leaks', 'sentences_replaced_by_their_note', 'redactions'),
              'quotes': ('ok', 'wrong', 'quotes', 'total')}
DONE_REASONS = ('wrong kind', 'something missing', 'wrong reader', 'unknown', 'kind', 'missing', 'reader',
                'a different kind of piece', 'something asked for is missing', 'not written for that reader')


def receipt(piece: str, notes_check: object, plan_check: object, draft_check: object, check: object,
            spot_done: object, added_kit_text: str, spot_added: object, quotes_check: object = None) -> dict:
    """The level gate. Reads every quest gate and the quotes gate; a gate file that is missing a field counts as not
    passed. The second look is reported as marks for the owner and changes nothing. A sentence the second look
    pointed at is pasted with its id (pointed_at), so the lock can hold the quote to the piece."""
    gates = {'notes': notes_check, 'plan': plan_check, 'write': draft_check, 'check': check, 'quotes': quotes_check}
    passed = {name: isinstance(gate, dict) and all(key in gate for key in _GATE_KEYS[name]) and gate.get('ok') is True
              for name, gate in gates.items()}

    def get(gate, key, default=None):
        return gate.get(key, default) if isinstance(gate, dict) else default

    sentences = _sentences(piece)
    lines = dict(re.findall(r'(?m)^(D\d{1,4}):\s*(.*)$', added_kit_text))
    pointed = ([label for label in (_pick_ids(get(spot_added, 'lines')) or []) if label in lines]
               if get(spot_added, 'added') == 'yes' else [])
    marks = []
    if get(spot_done, 'done') == 'no':
        marks.append('second look: the piece does not do what was asked (' + str(get(spot_done, 'reason', 'no reason given')) + ')')
    if get(spot_added, 'added') == 'yes':
        marks.append('second look: the piece states something the notes do not: ' + ' | '.join(lines[label] for label in pointed))
        if pointed and len(pointed) == len(lines):
            marks.append('second look pointed at every sentence of the piece: no signal')
    if get(spot_added, 'unsure'):
        marks.append('second look could not tell about: ' + ' | '.join(lines.get(label, str(label)) for label in get(spot_added, 'unsure')))
    if get(spot_added, 'not_asked'):
        marks.append('sentences of the piece nobody was asked about (more sentences than slots): '
                     + ', '.join(map(str, get(spot_added, 'not_asked'))))
    if get(notes_check, 'also_pointed_at'):
        marks.append('the main-point room pointed at more than one line; the first was used, the others were: '
                     + ', '.join(map(str, get(notes_check, 'also_pointed_at'))))
    if get(draft_check, 'lines_not_used'):
        marks.append('lines of the plan that may not be used in the draft (few of their words are in it): '
                     + ' | '.join(map(str, get(draft_check, 'lines_not_used'))))
    if get(check, 'sentences_replaced_by_their_note'):
        marks.append(f"{get(check, 'sentences_replaced_by_their_note')} sentence(s) of the piece are notes put in word for word by the repair step")
    copied, total = get(draft_check, 'sentences_copied_word_for_word', 0), get(draft_check, 'sentences', 0)
    if type(copied) is int and type(total) is int and total and copied * 2 > total:
        marks.append(f'{copied} of {total} sentences of the draft are lines of the notes, word for word')
    if get(plan_check, 'not_asked'):
        marks.append('lines of the notes nobody was asked about (more lines than slots): ' + ', '.join(map(str, get(plan_check, 'not_asked'))))
    if get(plan_check, 'basis_left_out'):
        marks.append('FAULT: a figure is used and the line that says how much or how long it rests on is left out: '
                     + ', '.join(f"{e.get('basis_line')} (for {e.get('figure_line')})" for e in get(plan_check, 'basis_left_out')))
    if get(plan_check, 'kept_as_basis'):
        marks.append('kept by script after its room said it was not needed, because a figure of the plan rests on it: '
                     + ', '.join(map(str, get(plan_check, 'kept_as_basis'))))
    if get(plan_check, 'too_few_yes_all_kept'):
        marks.append('fewer than two lines were judged needed, so every line was kept')
    if get(plan_check, 'every_asked_line_said_yes'):
        marks.append('every line asked about was judged needed: no selection was made')
    if get(draft_check, 'stock_phrases'):
        marks.append('stock phrases in the draft: ' + ', '.join(map(str, get(draft_check, 'stock_phrases'))))
    return {'summary': (sentences[0] if sentences else '')[:200], 'word_count': len(re.findall(r"[A-Za-z0-9'%$-]+", piece)),
            'notes_in_source': get(notes_check, 'lines', 0), 'notes_used': get(plan_check, 'planned', 0),
            'lines_left_out': get(plan_check, 'left_out', []), 'lines_not_asked': get(plan_check, 'not_asked', []),
            'figures_with_a_basis': get(plan_check, 'figures_with_a_basis', []),
            'basis_left_out': get(plan_check, 'basis_left_out', []), 'kept_as_basis': get(plan_check, 'kept_as_basis', []),
            'room_said_basis': get(plan_check, 'room_said_basis', []),
            'every_line_traced_to_source': (passed['notes'] and passed['plan'] and passed['quotes']
                                            and get(draft_check, 'kit_matches_plan') is True),
            'quotes_read_back_under_the_lock': get(quotes_check, 'total', 0),
            'pointed': 'yes' if pointed else 'no', 'pointed_at': [{'id': label, 'text': lines[label]} for label in pointed],
            'sentences_replaced_by_their_note': get(check, 'sentences_replaced_by_their_note', 0),
            'redactions': get(check, 'redactions', 0), 'gates': passed,
            'second_look': {'does_the_job': get(spot_done, 'done', 'missing'), 'reason': get(spot_done, 'reason', ''),
                            'adds_something': get(spot_added, 'added', 'missing'), 'sentences_pointed_at': pointed},
            'marks_for_the_owner': marks, 'ready': all(passed.values()) and bool(sentences),
            'auto_publish': False, 'owner_approval': 'not given; nothing is published or sent'}


# ---- the quote lock: stores, and quotes read back ---------------------------------------------------------

def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _store(source: bytes, pieces: list, what: str) -> str:
    """The store file the lock json_pieces_match_store reads, one piece per line of the file. Every piece must be
    in the source byte for byte: one that is not stops the room, with its id, so the failure is known here."""
    if not pieces:
        raise ValueError('there is nothing to store')
    if len({label for label, _text in pieces}) != len(pieces):
        raise ValueError('a label is used twice')
    rows = []
    for label, text in pieces:
        if not text or text.encode('utf-8') not in source:
            raise ValueError(f'{label} is not in {what} byte for byte (a changed character or space); it cannot be quoted')
        rows.append('  ' + json.dumps({'id': label, 'text': text, 'sha256': _sha(text)}, ensure_ascii=False))
    return '{"source_sha256": "%s",\n "pieces": [\n%s\n ]}\n' % (hashlib.sha256(source).hexdigest(), ',\n'.join(rows))


def notes_store(source: bytes, notes: str) -> str:
    """The notes as a store: id = the label of out/notes.md, text = the words after it, cut out of the source itself."""
    return _store(source, list(_lines(notes).items()), 'in/source-notes.md')


def piece_store(piece: bytes, added_kit_text: str) -> str:
    """The piece as a store: id = the sentence label of out/added-kit.md (D1, D2, ...), text = that sentence."""
    return _store(piece, re.findall(r'(?m)^(D\d{1,4}): (.*)$', added_kit_text), 'out/piece.md')


def _by_text(store: object) -> dict:
    pieces = store.get('pieces') if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError('the store was not read')
    found: dict = {}
    for piece in pieces:
        if isinstance(piece, dict) and isinstance(piece.get('text'), str) and isinstance(piece.get('id'), str):
            found.setdefault(piece['text'], piece['id'])
    return found


def _quoted(texts: list, store: object, period_may_be_added: bool = False) -> tuple:
    """(picks, how many had a full stop added). Each text as it stands in the file that was read, with the id of the
    stored piece that has exactly that text. A text that is no stored piece gets an id that is in no store, so the
    lock refuses it: this room reports what it read, the lock judges it. The same text read twice is one pick.
    `period_may_be_added`: where a script ends a note with a full stop (a carried note, a note put back by repair),
    the quote is the text without that full stop when only that makes it a stored piece."""
    known = _by_text(store)
    picks, seen, unknown, periods = [], set(), 0, 0
    for text in texts:
        if (period_may_be_added and text not in known and text.endswith('.') and text[:-1] in known
                and text[-2:-1] not in ('.', '!', '?')):
            text, periods = text[:-1], periods + 1
        if text in seen:
            continue
        seen.add(text)
        label = known.get(text)
        if label is None:
            unknown += 1
            label = f'NOT-IN-STORE-{unknown}'
        picks.append({'id': label, 'text': text})
    return picks, periods


def _after(marker: str, text: str) -> list:
    """What stands after `marker` on each line that starts with it, exactly as written (nothing is trimmed)."""
    return [raw[len(marker):] for raw in text.split('\n') if raw.startswith(marker)]


def notes_quoted(notes: str) -> dict:
    """out/notes.md read back: every labelled line with its own label as the id."""
    picks = [{'id': label, 'text': text} for label, text in _lines(notes).items()]
    return {'picks': picks, 'read': 'out/notes.md', 'quotes': len(picks)}


def slots_quoted(slots: list, store: object) -> dict:
    """The slot files read back: the main point and the one line each shows. An empty slot shows none."""
    empty = [slot_text.startswith(EMPTY_SLOT + '\n') for slot_text in slots]
    texts = [line for slot_text, none in zip(slots, empty) if not none
             for line in _after('Main point: ', slot_text)[:1] + _after('Line: ', slot_text)[:1]]
    picks, _periods = _quoted(texts, store)
    return {'picks': picks, 'read': 'out/slot-01.md .. out/slot-%02d.md' % SLOTS, 'quotes': len(picks),
            'empty_slots': sum(empty)}


def kit_quoted(kit_text: str, store: object) -> dict:
    """out/write-kit.md read back: the main point and every planned line."""
    picks, _periods = _quoted(_after('Main point: ', kit_text)[:1] + _after('- ', kit_text), store)
    return {'picks': picks, 'read': 'out/write-kit.md', 'quotes': len(picks)}


def para_kits_quoted(kits: list, store: object) -> dict:
    """The paragraph kits read back: the main point, every note, and a note that a slot carries as its answer
    (that one goes into the piece as it is; the script that carries it may have ended it with a full stop)."""
    shown, carried = [], []
    for kit_text in kits:
        if kit_text.startswith(EMPTY_SLOT + '\n'):
            line = kit_text.split('\n')[1]
            if line != NO_PARAGRAPH:
                carried.append(line)
        else:
            shown += _after('Main point: ', kit_text)[:1] + _after('- ', kit_text)
    picks, _none = _quoted(shown, store)
    more, periods = _quoted(carried, store, period_may_be_added=True)
    have = {pick['text'] for pick in picks}
    picks += [pick for pick in more if pick['text'] not in have]
    return {'picks': picks, 'read': 'out/para-00.md .. out/para-%02d.md' % PARAS, 'quotes': len(picks),
            'carried_by_a_slot': len(carried), 'full_stop_added_by_script': periods}


def repair_quoted(draft: str, piece: str, store: object) -> dict:
    """What the repair step put into the piece: every sentence of the piece that the draft does not have (a
    redaction aside). Each must be a note word for word; the repair step may have ended it with a full stop."""
    before = _sentences(draft)
    new = [sentence for sentence in _sentences(piece) if sentence not in before and '[removed]' not in sentence]
    picks, periods = _quoted(new, store, period_may_be_added=True)
    return {'replaced': 'yes' if picks else 'no', 'picks': picks, 'read': 'out/piece.md against out/draft.md',
            'quotes': len(picks), 'full_stop_added_by_script': periods}


def added_kit_quoted(added_kit_text: str, store: object) -> dict:
    """out/added-kit.md read back: the notes it shows as context (the labelled sentences are the piece's own store)."""
    context = added_kit_text.split('\nThe piece, one sentence per line:\n')[0]
    picks, _periods = _quoted(_after('- ', context), store)
    return {'picks': picks, 'read': 'out/added-kit.md', 'quotes': len(picks)}


def sentences_quoted(first: int, slots: list, store: object, piece_pieces: object) -> dict:
    """Nine sentence slots read back: the notes they show (pieces of the notes) and the sentence each asks about
    (a piece of the piece). Two lists, because they come from two sources."""
    notes, sentences = [], []
    for slot_text in slots:
        if slot_text.startswith(EMPTY_SLOT + '\n'):
            continue
        body, _mark, asked = slot_text.rstrip('\n').rpartition('\nSentence: ')
        notes += _after('- ', body)
        sentences.append(asked)
    note_picks, _n = _quoted(notes, store)
    sentence_picks, _s = _quoted(sentences, piece_pieces)
    return {'notes': note_picks, 'sentences': sentence_picks, 'first_slot': first, 'slots': len(slots),
            'read': 'out/sentence-%02d.md .. out/sentence-%02d.md' % (first, first + len(slots) - 1),
            'quotes': len(note_picks) + len(sentence_picks)}


QUOTED_FILES = ('notes-quoted', 'slots-quoted', 'kit-quoted', 'para-kits-quoted', 'repair-quoted', 'added-kit-quoted',
                'sentences-quoted-a', 'sentences-quoted-b')


def quotes_gate(files: dict) -> dict:
    """Counts the quotes that were read back. Each of those files passed its own fingerprint lock before this room
    could read it; this room adds them up for the receipt and says so when a file is missing or holds a quote that
    is in no store."""
    wrong, counts, periods = [], {}, 0
    for name in QUOTED_FILES:
        report = files.get(name)
        if not isinstance(report, dict):
            wrong.append(f'out/{name}.json was not read')
            continue
        picks = [pick for key in ('picks', 'notes', 'sentences') for pick in (report.get(key) or [])]
        if any(not isinstance(pick, dict) or str(pick.get('id', '')).startswith('NOT-IN-STORE') for pick in picks):
            wrong.append(f'out/{name}.json holds a quote that is in no store')
        counts[name] = len(picks)
        added = report.get('full_stop_added_by_script', 0)
        periods += added if type(added) is int else 0
    return {'ok': not wrong, 'wrong': wrong, 'quotes': counts, 'total': sum(counts.values()),
            'full_stops_added_by_script': periods}


# ---- dispatch ----------------------------------------------------------------------------------------------

def run(station: str, root) -> str:
    """What the room with this station id writes, read from the files under `root` (in/..., out/...)."""
    root = Path(root)

    def text(path: str) -> str:
        return (root / path).read_text(encoding='utf-8')

    def data(path: str) -> object:
        try:
            return json.loads(text(path))
        except ValueError:
            return None

    def raw(path: str) -> bytes:
        return (root / path).read_bytes()

    def dump(value: dict) -> str:
        return json.dumps(value, indent=1) + '\n'

    if station == 'writing-notes-store':
        return notes_store(raw('in/source-notes.md'), text('out/notes.md'))
    if station == 'writing-notes-quoted':
        return dump(notes_quoted(text('out/notes.md')))
    if station == 'writing-slots-quoted':
        return dump(slots_quoted([text(f'out/slot-{n:02d}.md') for n in range(1, SLOTS + 1)], data('out/notes-store.json')))
    if station == 'writing-kit-quoted':
        return dump(kit_quoted(text('out/write-kit.md'), data('out/notes-store.json')))
    if station == 'writing-para-kits-quoted':
        return dump(para_kits_quoted([text(f'out/para-{n:02d}.md') for n in range(PARAS + 1)], data('out/notes-store.json')))
    if station == 'writing-repair-quoted':
        return dump(repair_quoted(text('out/draft.md'), text('out/piece.md'), data('out/notes-store.json')))
    if station == 'writing-piece-store':
        return piece_store(raw('out/piece.md'), text('out/added-kit.md'))
    if station == 'writing-added-kit-quoted':
        return dump(added_kit_quoted(text('out/added-kit.md'), data('out/notes-store.json')))
    if station in ('writing-sentences-quoted-a', 'writing-sentences-quoted-b'):
        half = SENTENCES // 2
        first = 1 if station.endswith('-a') else half + 1
        return dump(sentences_quoted(first, [text(f'out/sentence-{n:02d}.md') for n in range(first, first + half)],
                                     data('out/notes-store.json'), data('out/piece-store.json')))
    if station == 'writing-quotes-gate':
        return dump(quotes_gate({name: data(f'out/{name}.json') for name in QUOTED_FILES}))

    if station == 'writing-number-notes':
        return number_notes(text('in/source-notes.md'))
    if station == 'writing-notes-gate':
        return dump(notes_gate(text('in/source-notes.md'), text('out/notes.md'), data('out/thesis.json')))
    if re.fullmatch(r'writing-slot-\d\d', station or ''):
        return slot(int(station[-2:]), text('in/task.txt'), text('out/notes.md'), data('out/thesis.json'))
    if station == 'writing-collect-picks':
        return dump(collect_picks(text('out/notes.md'), data('out/thesis.json'),
                                  [data(f'out/need-{n:02d}.json') for n in range(1, SLOTS + 1)]))
    if station == 'writing-basis-kept':
        return dump(basis_kept(text('out/notes.md'), data('out/thesis.json'), data('out/points.json')))
    if station == 'writing-plan-gate':
        return dump(plan_gate(text('out/notes.md'), data('out/thesis.json'), data('out/points.json'), data('out/basis-check.json')))
    if station == 'writing-kit':
        return kit(text('in/task.txt'), text('out/notes.md'), data('out/points.json'))
    if re.fullmatch(r'writing-para-kit-\d\d', station or ''):
        return para_kit(int(station[-2:]), text('out/write-kit.md'))
    if re.fullmatch(r'writing-para-check-\d\d', station or ''):
        return dump(para_check(text(f'out/para-{station[-2:]}.md'), text(f'out/para-text-{station[-2:]}.md')))
    if station == 'writing-join-draft':
        return join_draft([text(f'out/para-text-{n:02d}.md') for n in range(PARAS + 1)])
    if re.fullmatch(r'writing-sentence-slot-\d\d', station or ''):
        return sentence_slot(int(station[-2:]), text('out/write-kit.md'), text('out/piece.md'))
    if station in ('writing-collect-adds-a', 'writing-collect-adds-b'):
        half = SENTENCES // 2
        first = 1 if station.endswith('-a') else half + 1
        return dump(collect_adds(first, text('out/added-kit.md'), [data(f'out/adds-{n:02d}.json') for n in range(first, first + half)]))
    if station == 'writing-join-adds':
        return dump(join_adds(text('out/added-kit.md'), data('out/adds-a.json'), data('out/adds-b.json')))
    if station == 'writing-draft-gate':
        return dump(draft_gate(text('out/notes.md'), data('out/points.json'), text('out/write-kit.md'), text('out/draft.md')))
    if station == 'writing-qualifiers':
        return dump(qualifiers(text('out/write-kit.md'), text('out/draft.md')))
    if station == 'writing-leaks':
        return dump(leaks(text('out/draft.md'), text('in/source-notes.md')))
    if station == 'writing-repair':
        return repair(text('in/source-notes.md'), text('out/write-kit.md'), text('out/draft.md'),
                      data('out/qualifier-check.json'), data('out/leak-check.json'))
    if station == 'writing-check-gate':
        return dump(check_gate(text('in/source-notes.md'), text('out/write-kit.md'), text('out/draft.md'), text('out/piece.md')))
    if station == 'writing-added-kit':
        return added_kit(text('out/write-kit.md'), text('out/piece.md'))
    if station == 'writing-receipt':
        return dump(receipt(text('out/piece.md'), data('out/notes-check.json'), data('out/plan-check.json'),
                            data('out/draft-check.json'), data('out/check.json'), data('out/spot-done.json'),
                            text('out/added-kit.md'), data('out/spot-added.json'), data('out/quotes-check.json')))
    raise ValueError('Station contract mismatch')


def main() -> int:
    incoming = Path('/room/in')
    contract = json.loads((incoming / 'station/contract.json').read_bytes().decode('utf-8'))
    outputs = contract.get('outputs') or []
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ValueError('each writing step writes one file')
    wrote = run(contract.get('station_id'), incoming)
    out_file = Path('/room/out') / outputs[0]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(wrote, encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
