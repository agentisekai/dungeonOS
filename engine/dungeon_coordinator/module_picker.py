"""The module-picking module: which installed module does this message ask for, if any.

Owner, 2026-11-29: "this is the second missing piece a module picking module". Built to the room rules:

    cut      (script)  the message is cut into pieces with ids and fingerprints: the request line, and the
                       material pasted under it with its shape (a table, JSON, a list, code, prose)
    cards    (script)  each installed module's own card: its "what it is for" line, the starter files it
                       needs, the words that call for it. A module with no line is offered only by its name
    score    (script)  for every card: the telling words it shares with the request, and for each starter file
                       whether the message carries a piece of the right shape, or the request speaks of it
    decide   (script)  rules first: a module named in the request, one module clearly ahead whose file is in the
                       message or spoken of, or one module far ahead on its own words. Everything else is ambiguous
    room     (model)   only the ambiguous case. One question, one label: the id of a module from the script's
                       short list, or "small" (too small for a module: just answer), or "none"
    gate     (script)  adversarial: the chosen module exists, every starter file is bound to a piece of the
                       message by id, the piece still has its fingerprint and is the right shape. Unbound is a
                       question to the person, never a run. Whether the module is tested is read when its run
                       is prepared and recorded with the rest
    record   (script)  the pick, who made it (which rule, or the room), the scores, the pieces and the gate's
                       answer go into routes.jsonl with the run

Settings, all default off (the older path stays as it is):
    front_door_picker: "module"      the conversation's front door uses this file to pick
    picker_kept_paths: false         paths Pathfinder kept are not offered as modules (default: offered, marked)
    fox_small_just_answer: true      a job too small for a module is answered in the conversation; and when a writing
                                     module is picked for a request that brought no notes and speaks of none, Fox asks,
                                     waits front_door_choice_wait_sec and then writes it from the request alone
    pathfinder_offer: true           no module fits: say so and offer Pathfinder as a marked, unfinished
                                     experiment; it starts only on a yes (pathfinder_offer_wait_sec > 0: also
                                     when that many seconds pass with no answer)
    picker_room_model: "<route>"     the one room is asked on this model route instead of front_door_model
    front_door_pick_only: true       (or "picker" for the new picker alone) for measuring: the direct door answers with what the older picker and this
                                     one pick for a message, with times, and starts nothing

The first block of this file is plain Python with no engine imports, so its tests run anywhere.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

# ---------------------------------------------------------------------------------------------------------
# Scripts (no model, no engine)

_PLAIN_WORDS = frozenset(
    'about after again also been before being both could does doing done each from have having here into just like made make makes '
    'making more most much need needs only other over please same should some such than that their them then there these they this '
    'those through under very want wants what when where which while will with within without would your yours one two three four five '
    'request requests room rooms script scripts check checks checked level module give tell every anything something using what'.split())
_ENDINGS = ('ing', 'ed', 'es', 's', 'e')


def telling_words(text):
    """The words of a text that say what it is about: lower case, four letters or more, common endings dropped
    so "reconciles" and "reconcile", "notes" and "note" are one word. The front door's own rule, kept the same."""
    words = set()
    for word in re.findall(r'[a-z][a-z-]{3,}', str(text).lower()):
        if word in _PLAIN_WORDS:
            continue
        for ending in _ENDINGS:
            if word.endswith(ending) and len(word) - len(ending) >= 4:
                word = word[:-len(ending)]
                break
        words.add(word)
    return words


def _sha(text):
    return hashlib.sha256(str(text).encode('utf-8')).hexdigest()


_CODE_LINE = re.compile(r'^\s*(?:def |class |import |from \w[\w.]* import |function |#include|public |private |const |let |var |return\b|'
                        r'if \(|for \(|while \(|[{}]\s*$|@\w+)|[;{]\s*$')
_LIST_LINE = re.compile(r'^\s*(?:[-*+]\s|\d+[.)]\s|\[[ xX]\]\s)')


def shape_of(text):
    """What kind of material this is, by script: json, csv, code, list or prose."""
    body = str(text).strip()
    lines = [line for line in body.splitlines() if line.strip()]
    if not lines:
        return 'empty'
    if body[:1] in '{[':
        try:
            json.loads(body)
            return 'json'
        except ValueError:
            pass
    if len(lines) >= 2:
        commas = [line.count(',') for line in lines]
        if commas[0] >= 1 and sum(1 for count in commas if count == commas[0]) >= 0.8 * len(lines):
            return 'csv'
    if sum(1 for line in lines if _CODE_LINE.search(line)) >= 0.3 * len(lines):
        return 'code'
    if sum(1 for line in lines if _LIST_LINE.match(line)) >= 0.5 * len(lines):
        return 'list'
    return 'prose'


def _piece(piece_id, kind, text, **more):
    return {'id': piece_id, 'kind': kind, 'text': text, 'sha256': _sha(text), 'bytes': len(text.encode('utf-8')), **more}


def cut_message(text):
    """The message as pieces with ids. R1 is the request: what comes before the first blank line. M1 is the
    material pasted under it, when that is two lines or more (the front door's own rule for "pasted under the
    request"). W1 is the whole message, for a module whose starter file is the request itself."""
    whole = str(text).replace('\r\n', '\n').strip()
    request, _gap, rest = whole.partition('\n\n')
    pieces = [_piece('R1', 'request', request.strip()), _piece('W1', 'whole', whole + '\n')]
    lines = [line for line in rest.splitlines() if line.strip()]
    body = rest.strip() + '\n'
    if len(lines) >= 2 or (lines and shape_of(body) == 'json'):  # one line of JSON is a file too
        pieces.append(_piece('M1', 'material', body, shape=shape_of(body), lines=len(lines)))
    return pieces


def answer_piece(text):
    """A message that answers "paste the file": the whole of it is the material."""
    body = str(text).replace('\r\n', '\n').strip() + '\n'
    return _piece('A1', 'material', body, shape=shape_of(body), lines=len([line for line in body.splitlines() if line.strip()]))


_SHAPES = {'.csv': ('csv',), '.json': ('json',), '.md': ('list', 'prose', 'code'), '.txt': ('list', 'prose', 'code')}
_NOT_ASKED_FOR = ('in/task.txt', 'in/evidence.md')  # the request text itself; and what Fox looks up, never the owner's to paste
REQUEST_FILE = 'in/request.md'


def _accepts(card, path):
    own = (card.get('reads') or {}).get(path)
    if own:
        return tuple(own)
    return _SHAPES.get('.' + path.rsplit('.', 1)[-1].lower(), ('list', 'prose', 'code', 'csv', 'json'))


def name_of(label, module_id=''):
    """A module's name: its label up to the first bracket. What is in brackets describes it."""
    return str(label or '').split('(')[0].strip() or str(module_id)


def card_of(module_id, doc):
    """One module's card, read off the module itself by script."""
    rooms = [room for room in doc.get('rooms') or [] if isinstance(room, dict)]
    made = {path for room in rooms for path in room.get('outputs') or []}
    needs = []
    for room in rooms:
        for path in room.get('inputs') or []:
            if isinstance(path, str) and path.startswith('in/') and path not in made and path not in _NOT_ASKED_FOR and path not in needs:
                needs.append(path)
    label = str(doc.get('label') or module_id)
    name = name_of(label, module_id)
    what_for = ' '.join(str(doc.get('what_for') or '').split())[:400]
    own = doc.get('card') if isinstance(doc.get('card'), dict) else {}
    kept = (str(module_id).startswith(('path_', 'made_')) or doc.get('made_by') == 'pathfinder'
            or bool(doc.get('crystallized_from_run_id')))
    name_words = telling_words(name.replace('_', ' ')) - ({'path', 'crystalliz'} if kept else set())
    return {'module_id': str(module_id), 'label': label, 'name': name, 'what_for': what_for, 'needs': needs,
            'kind': 'kept path' if kept else 'module', 'rooms': len(rooms), 'offered': bool(what_for),
            'name_words': sorted(name_words),
            # a kept path's line is one fixed sentence around its kind ("Writes one piece of this kind ..."), so
            # only the kind itself, which is its name, says what it is for
            'triggers': sorted(name_words if kept else
                               name_words | telling_words(what_for) | telling_words(' '.join(str(w) for w in own.get('triggers') or []))),
            'input_words': {path: sorted(telling_words(path.rsplit('/', 1)[-1].rsplit('.', 1)[0].replace('-', ' ').replace('_', ' ')))
                            for path in needs},
            'reads': {str(path): [str(shape) for shape in shapes] for path, shapes in (own.get('reads') or {}).items()
                      if isinstance(shapes, list)}}


_POINTS_AT = r'(?:my|our|these|this|those|the attached|attached|the following|following|below|from the|from my|from these|on my|in my)'


def speaks_of(request, card):
    """Does the request speak of the module's starter file as something the person has ("from my notes", "my
    inbox", "the attached ledger")? A script's reading: a word of the file's name, pointed at."""
    low = ' '.join(str(request).lower().split())
    for words in (card.get('input_words') or {}).values():
        for word in words:
            if re.search(_POINTS_AT + r'\s+(?:[a-z-]+\s+){0,2}' + re.escape(word) + r'[a-z]*\b', low):
                return True
    return False


def bind(card, pieces):
    """Each starter file of the module, bound to a piece of the message by id, or to None when the message
    does not carry it. One pasted piece can be one file: a module that needs two is asked for them."""
    by_kind = {piece['kind']: piece for piece in pieces}
    material = by_kind.get('material')
    needs = list(card.get('needs') or [])
    bound = {}
    for path in needs:
        if path == REQUEST_FILE:
            bound[path] = 'W1'
        elif len(needs) == 1 and material is not None and material.get('shape') in _accepts(card, path):
            bound[path] = material['id']
        else:
            bound[path] = None
    return bound


def score(pieces, cards):
    """Every card against the request, by script. Words of a module's own name count twice."""
    request = next(piece for piece in pieces if piece['id'] == 'R1')['text']
    asked = telling_words(request)
    rows = []
    for order, card in enumerate(cards):
        shared = asked & set(card['triggers'])
        named = asked & set(card['name_words'])
        if card['kind'] == 'kept path' and named != set(card['name_words']):
            shared = named = set()  # a kept path is for its own kind only: every word of the kind, or nothing
        bound = bind(card, pieces)
        speaks = speaks_of(request, card)
        # A request to write one of the pieces a writing module's card names (a memo, a report ...), with no size
        # word, no notes in the message and none spoken of. Found 2026-11-29: the room gave such a memo request to
        # the module on one lane and called it "none" on another. It is the module's kind of piece, so a script
        # says so; the gate then asks for the notes and Fox writes it from the request alone if none come.
        its_piece = (card['kind'] == 'module' and 'writ' in card['name_words'] and bool(shared - _NOT_A_PIECE)
                     and bool(_WRITING_ASK.match(' '.join(request.lower().split()))) and not _SIZE_WORD.search(request.lower())
                     and not any(value is not None for value in bound.values()) and not speaks)
        rows.append({'module_id': card['module_id'], 'kind': card['kind'], 'offered': card['offered'],
                     'score': len(shared) + len(named), 'shared': sorted(shared), 'bound': bound,
                     'all_bound': all(value is not None for value in bound.values()),
                     'speaks_of_input': speaks, 'asks_for_its_piece': its_piece, 'order': order})
    return sorted(rows, key=lambda row: (-row['score'], row['order']))


_NOT_A_PIECE = frozenset({'writ', 'note', 'draft', 'edit', 'piec', 'someth'})  # words every writing request shares
_SIZE_WORD = re.compile(r'\b(?:short|quick|brief|tiny|little|(?:one|two|three|four|five|\d+)[- ](?:line|sentence|word|paragraph)s?)\b')


def named_module(text, cards):
    """The module the request names outright: its name, as written, is in the request. The longest name wins."""
    low = ' '.join(str(text).lower().replace('&', ' and ').split())
    found = None
    for card in cards:
        name = ' '.join(card['name'].lower().replace('&', ' and ').split())
        if len(name) >= 6 and re.search(r'(?<![a-z])' + re.escape(name) + r'(?![a-z])', low) and (found is None or len(name) > found[0]):
            found = (len(name), card['module_id'])
    return found[1] if found else None


CLEAR_SCORE, CLEAR_MARGIN, SHORTLIST = 3, 2, 4
STRONG_SCORE, STRONG_MARGIN = 5, 3


def decide(rows, named=None):
    """Rules first. What no rule settles goes to the room with a short list."""
    if named:
        return {'route': 'rule', 'rule': 'named', 'pick': named, 'shortlist': [named]}
    offered = [row for row in rows if row['offered'] and row['score'] > 0]
    if offered:
        top = offered[0]
        ahead = len(offered) == 1 or top['score'] - offered[1]['score'] >= CLEAR_MARGIN
        if top['score'] >= CLEAR_SCORE and ahead and (top['speaks_of_input'] or (top['all_bound'] and top['bound'])):
            return {'route': 'rule', 'rule': 'clear', 'pick': top['module_id'], 'shortlist': [top['module_id']]}
        lead = top['score'] - (offered[1]['score'] if len(offered) > 1 else 0)
        if top['score'] >= STRONG_SCORE and lead >= STRONG_MARGIN:
            # far ahead on its own words: its job, whether or not the file is here yet (the gate asks for the file)
            return {'route': 'rule', 'rule': 'strong', 'pick': top['module_id'], 'shortlist': [top['module_id']]}
        if top.get('asks_for_its_piece') and top['score'] >= CLEAR_SCORE and ahead:
            return {'route': 'rule', 'rule': 'its-piece', 'pick': top['module_id'], 'shortlist': [top['module_id']]}
    close = [row['module_id'] for row in offered if row['score'] >= 2][:SHORTLIST] or [row['module_id'] for row in offered[:2]]
    return {'route': 'room', 'rule': '', 'pick': None, 'shortlist': close}


def gate(module_id, cards, pieces, bindings):
    """Adversarial. 'refuse': not a module, or a binding that does not hold. 'ask': a starter file is not in
    the message; the answer is a question to the person. 'run': every starter file is bound to a piece by id."""
    card = next((card for card in cards if card['module_id'] == module_id), None)
    if card is None:
        return {'verdict': 'refuse', 'reasons': ['no installed module has the id ' + str(module_id)], 'missing': [], 'bound': {}}
    by_id = {piece['id']: piece for piece in pieces}
    reasons, missing, bound = [], [], {}
    stray = sorted(set(bindings or {}) - set(card['needs']))
    if stray:
        return {'verdict': 'refuse', 'reasons': ['bound a file the module does not read: ' + ', '.join(stray)], 'missing': [], 'bound': {}}
    for path in card['needs']:
        piece = by_id.get((bindings or {}).get(path))
        if piece is None:
            missing.append(path)
            reasons.append(path + ' is not in the message')
            continue
        if _sha(piece['text']) != piece['sha256']:
            return {'verdict': 'refuse', 'reasons': [f"piece {piece['id']} is not the text that was cut"], 'missing': [], 'bound': {}}
        if piece['kind'] == 'material' and piece.get('shape') not in _accepts(card, path):
            missing.append(path)
            reasons.append(f"{piece['id']} is {piece.get('shape')}, and {path} is read as {' or '.join(_accepts(card, path))}")
            continue
        bound[path] = {'piece': piece['id'], 'sha256': piece['sha256'], 'bytes': piece['bytes']}
    return {'verdict': 'ask' if missing else 'run', 'reasons': reasons, 'missing': missing, 'bound': bound}


SMALL, NONE = 'small', 'none'
ROOM_MISSION = (
    'in/request.json holds one request, and "pasted" says what was pasted under it. in/choices.json lists modules; '
    'each has an "id", what it "does" and the files it "reads", each marked as in the message or not. '
    'Which one answer fits the request? Answer with a label, not a name. '
    'The "id" of a module, when the job that module does is the job the request asks for, whether or not its file '
    'is in the message yet: a request to reconcile books, sort an inbox or explain code is the job of that module. '
    'One exception: a request for a short piece of writing (a note, a message, a toast, a line or two) that brings '
    'no notes and speaks of none is not the job of a module that writes from notes. '
    '"small", when no listed module is the answer and the request is a greeting, a short piece of writing or a quick '
    'answer that can be written from the request alone: nothing to look up, no file, no figures to work out. '
    '"none", when no listed module is the answer and it is not small: it needs facts looked up, a file or a recording, '
    'something done outside this conversation (booking, renaming or changing files, sending), a picture or design made, '
    'figures worked out, or more than a short reply. '
    'Write out/pick.json as one JSON object with the one key "pick", for example {"pick":"M1"}, {"pick":"small"} '
    'or {"pick":"none"}.')


def room_files(pieces, cards, shortlist):
    """What the one room is handed: the request line, a note of what was pasted (never the material itself),
    and the short list under labels. Returns the starter files and the label of each module."""
    by_id = {card['module_id']: card for card in cards}
    request = next(piece for piece in pieces if piece['id'] == 'R1')
    material = next((piece for piece in pieces if piece['kind'] == 'material'), None)
    pasted = (f"{material['lines']} lines of {material['shape']}" if material else 'nothing')
    choices, labels = [], {}
    for number, module_id in enumerate(shortlist, start=1):
        card = by_id[module_id]
        label = f'M{number}'
        labels[label] = module_id
        bound = bind(card, pieces)
        choices.append({'id': label, 'does': card['what_for'] or card['name'],
                        'reads': [{'file': path.rsplit('/', 1)[-1], 'in_the_message': 'yes' if bound.get(path) else 'no'}
                                  for path in card['needs'] if path != REQUEST_FILE]})
    starter = {'in/request.json': json.dumps({'request': request['text'][:1400], 'pasted': pasted}, ensure_ascii=False),
               'in/choices.json': json.dumps({'choices': choices}, ensure_ascii=False)}
    return starter, labels


def room_answer(wrote, labels):
    """The room's label as an answer: a module id, 'small' or 'none'. Anything else is no answer (None)."""
    pick = wrote.get('pick') if isinstance(wrote, dict) else None
    if pick in (SMALL, NONE):
        return pick
    return labels.get(pick) if isinstance(pick, str) else None


def pick_record(pieces, rows, decision, answer, by, gate_said=None, **more):
    """What is kept of one pick: no text of the message, only ids, sizes, shapes and fingerprints."""
    return {'answer': answer, 'by': by, 'shortlist': decision['shortlist'],
            'scores': [{'module_id': row['module_id'], 'score': row['score'], 'shared': row['shared'][:8]} for row in rows[:5] if row['score']],
            'pieces': [{key: piece[key] for key in ('id', 'kind', 'sha256', 'bytes', 'shape', 'lines') if key in piece} for piece in pieces],
            'gate': gate_said, **more}


# ---------------------------------------------------------------------------------------------------------
# With the engine

_CARDS = {}


def _setting(service, key):
    return (getattr(service, 'config', None) or {}).get(key)


def on(service):
    return _setting(service, 'front_door_picker') == 'module'


_TOOLS = {}


def _tool_names(service):
    """The builder tools' names. Asking the library registers every tool again and took 1.3 to 4.6 s of each pick
    (measured 2026-11-29); the list is the engine's own and only changes with the engine, so it is kept ten minutes."""
    kept = _TOOLS.get('names')
    if kept is None or time.monotonic() - kept[0] > 600:
        kept = (time.monotonic(), {str(tool.get('name')) for tool in service.module_library.register_support_tools()})
        _TOOLS['names'] = kept
    return kept[1]


def cards(service):
    """Every installed module's card. A card is read again only when its file changed."""
    tool_names = _tool_names(service)
    kept_paths = _setting(service, 'picker_kept_paths') is not False
    found = []
    for path in sorted(service.dungeon_map.boards_dir.glob('*.json')):
        try:
            stat = path.stat()
            key = (stat.st_mtime_ns, stat.st_size)
            kept = _CARDS.get(str(path))
            if kept is None or kept[0] != key:
                kept = (key, card_of(path.stem, json.loads(path.read_text(encoding='utf-8'))))
                _CARDS[str(path)] = kept
        except (OSError, ValueError):
            continue
        card = kept[1]
        if path.stem == str(_setting(service, 'one_dungeon_id') or 'one_dungeon'):
            continue  # the standing dungeon holds every module as a level; it is not itself a module to offer
        if card['label'] in tool_names or card['label'].startswith('Script · ') or not card['rooms']:
            continue  # a builder tool works on dungeons, not on the owner's request
        if card['kind'] == 'kept path' and not kept_paths:
            continue
        found.append(card)
    return found


def likely(service, text):
    """Is this message worth the front door's turn at all? By script, in a few milliseconds: a rule settles it, or
    a module shares two words with it. (The older test read every module and asked the library for its tools on
    every message: 1.3 to 4.6 s before the front door was even reached, measured 2026-11-29.)"""
    low = ' '.join(str(text).lower().split())
    if low.startswith(('what ', 'why ', 'how ', 'when ', 'where ', 'who ', 'which ', "what's ", "how's ", 'is ', 'are ', 'does ', 'do ')):
        return False
    said = scripts(service, text)
    return said['decision']['route'] == 'rule' or any(row['offered'] and row['score'] >= 2 for row in said['rows'])


def scripts(service, text):
    """Everything a script can say about one message. No model."""
    began = time.monotonic()
    pieces = cut_message(text)
    found = cards(service)
    rows = score(pieces, found)
    decision = decide(rows, named_module(text, found))
    return {'pieces': pieces, 'cards': found, 'rows': rows, 'decision': decision, 'ms': round((time.monotonic() - began) * 1000)}


def ask_room(service, said):
    """The one room, for the ambiguous case. Returns the answer (a module id, 'small', 'none' or None when the
    room gave none), the run it was and the seconds it took."""
    from pathlib import Path
    began = time.monotonic()
    starter, labels = room_files(said['pieces'], said['cards'], said['decision']['shortlist'])
    alias = (_setting(service, 'picker_room_model') or _setting(service, 'front_door_model') or _setting(service, 'designer_model')
             or _setting(service, 'default_model'))
    board = {'dungeon_id': 'front_door_picker', 'label': 'Front door: which module', 'rooms': [{
        'id': 'pick', 'label': 'Which answer fits', 'skill': 'dungeonos/front-door-picker', 'mission': ROOM_MISSION,
        'inputs': ['in/request.json', 'in/choices.json'], 'outputs': ['out/pick.json'],
        'checks': [{'path': 'out/pick.json', 'kind': 'json_one_of', 'expected': {'key': 'pick', 'allowed': sorted(labels) + [SMALL, NONE]}}],
        'model': alias, 'model_tier': 'system_1_local', 'sandbox': 'ro', 'depends_on': []}]}
    try:
        result = service.pathfinder.run_from_board({
            'board_id': 'active', 'board': board, 'goal': 'Say which one answer fits one request.', 'starter_files': starter,
            'max_steps': 6, 'script': [{'action': 'ENTER_ROOM', 'room_id': 'pick'}, {'action': 'FINISH_DUNGEON'}]})
        wrote = json.loads((Path(str(result.get('checkpoint_dir'))) / 'out/pick.json').read_text(encoding='utf-8'))             if str(result.get('status')) == 'cleared' else None
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        return {'answer': None, 'run_id': None, 'why': str(error)[:300], 'seconds': round(time.monotonic() - began, 2)}
    return {'answer': room_answer(wrote, labels), 'run_id': result.get('run_id'), 'why': '' if wrote else str(result.get('status')),
            'seconds': round(time.monotonic() - began, 2)}


def pick(service, text, said=None):
    """One message, picked: by rule when a rule settles it, by the room when not. Then the gate."""
    said = said or scripts(service, text)
    decision = said['decision']
    if decision['route'] == 'rule':
        answer, by, room = decision['pick'], 'rule:' + decision['rule'], None
    else:
        room = ask_room(service, said)
        answer, by = room['answer'], 'room'
    gate_said = None
    if answer not in (None, SMALL, NONE):
        row = next(row for row in said['rows'] if row['module_id'] == answer)
        gate_said = gate(answer, said['cards'], said['pieces'], row['bound'])
        if gate_said['verdict'] == 'refuse':
            answer = None
    record = pick_record(said['pieces'], said['rows'], decision, answer, by, gate_said, script_ms=said['ms'],
                         **({'room_run_id': room['run_id'], 'room_seconds': room['seconds'], 'room_why': room['why']} if room else {}))
    return record


# ---------------------------------------------------------------------------------------------------------
# In a conversation (called from fox_chat.front_door when the setting is on and Fox has asked nothing)

_YES = frozenset({'yes', 'y', 'ok', 'okay', 'sure', 'go', 'go ahead', 'try it', 'try', 'yes please', 'do it', 'please do'})
_NO = frozenset({'no', 'n', 'nope', 'not now', 'leave it', 'skip', 'cancel', 'stop', 'never mind', 'nevermind', 'forget it', "don't", 'dont'})
_NO_FILE = frozenset({'no notes', 'none', 'no file', 'no files', 'i have none', 'there are none', 'nothing', 'i have no notes', 'i do not have it'})
EXPERIMENT = 'Pathfinder (an unfinished experiment; nothing it makes is tested)'


def _card(said, module_id):
    return next(card for card in said['cards'] if card['module_id'] == module_id)


_ACTIONS = {'STARTING': 'starting_in_background', 'MAKING': 'making_in_background', 'CHECKING': 'checking_in_background',
            'PATHFINDER_STARTED': 'making_in_background'}


def _door(reply, state, began, **more):
    # "action" tells the service this turn really set something going, so it does not append its correction
    return {'reply': reply, 'source': 'owl-front-door', **({'action': _ACTIONS[state]} if state in _ACTIONS else {}),
            'front_door': {'fit': 'picked', 'state': state, 'ms': round((time.monotonic() - began) * 1000), **more}}


def _start(service, conversation_id, text, card, pieces, bound, row):
    """Hand the request and the bound pieces, by id, to the module's entry."""
    from . import fox_chat
    by_id = {piece['id']: piece for piece in pieces}
    files, names = [], {}
    for path, info in bound.items():
        item, name = fox_chat._as_file(path, by_id[info['piece']]['text'])
        files.append(item)
        names[name] = path
    found = {'fit': 'exact', 'module': {'module_id': card['module_id'], 'label': card['label'], 'rooms': card['rooms'], 'score': 0}}
    fox_chat._start_in_background(service, conversation_id, text, found, files or None, names or None, row)


def _module_words(card, gate_said):
    used = ', '.join(path.rsplit('/', 1)[-1] for path in gate_said['bound'] if path != REQUEST_FILE)
    words = f"{card['label']} does that, so I am starting it."
    if used:
        words += f' I used what you pasted under your request as {used}.'
    if card['kind'] == 'kept path':
        words += ' It is a path Pathfinder kept from an earlier request: an experiment, not a tested module.'
    return words


def _ask_words(card, path):
    return (f"{card['label']} does that. It needs {path.rsplit('/', 1)[-1]} to start: paste what goes in it and I will start it. "
            'If you have none, say so; or say skip to drop this.')


def _act(service, conversation_id, text, said, record, row, began, attachments=None):
    """Do what the pick says. Returns (words, state, refs) for the line Fox says now."""
    from . import fox_chat
    answer = record['answer']
    row = {**row, 'fit': 'picked', 'pick': record}
    if answer not in (None, SMALL, NONE):
        card, gate_said = _card(said, answer), record['gate']
        row['module'] = {'module_id': card['module_id'], 'label': card['label']}
        if gate_said['verdict'] == 'run':
            _start(service, conversation_id, text, card, said['pieces'], gate_said['bound'], row)
            return _module_words(card, gate_said), 'STARTING', {'module_id': card['module_id']}
        token = __import__('uuid').uuid4().hex
        fox_chat._pending(service)[conversation_id] = {'pickask': {'module_id': card['module_id'], 'needs': list(gate_said['missing']),
                                                                   'text': text, 'row': row, 'given': dict(gate_said['bound']), 'asked': token}}
        fox_chat._log(service, {**row, 'asked_for': gate_said['missing'][0]})
        words = _ask_words(card, gate_said['missing'][0])
        wait = fox_chat._wait_seconds(service)
        if wait and _obvious_without(service, text, card, gate_said, record):
            # Owner, 2026-11-29: "ask and wait only 5 seconds if there is an obvious next step". The one obvious
            # step here: a request for a piece of writing that brought no notes and speaks of none can be written
            # from the request alone. Fox says so, waits, and does it when nobody answers.
            words += f' With no answer in {wait} seconds I write it from your request alone, as a quick answer without this module.'

            def go():
                waiting = fox_chat._pending(service).get(conversation_id) or {}
                if (waiting.get('pickask') or {}).get('asked') != token:
                    return  # answered, or something newer is open
                written = just_answer(service, text)
                if not written:
                    fox_chat._say(service, conversation_id, f"I could not write it from the request alone, so I am still waiting for "
                                  f"{gate_said['missing'][0].rsplit('/', 1)[-1]}.", state='NEEDS_INPUT', kind='question', module_id=card['module_id'])
                    return
                fox_chat._pending(service).pop(conversation_id, None)
                fox_chat._log(service, {**row, 'answered': True, 'went_ahead_after': wait})
                fox_chat._say(service, conversation_id, f"No answer, so I wrote it from your request alone (a quick answer, not {card['name']}):\n\n"
                              + written, state='SAID', kind='answer')
            fox_chat._later(wait, go, 'owl-front-door-obvious')
        else:
            # nothing obvious to do without it: the file is the owner's, so Fox waits and makes nothing up
            words += ' I will wait for it; nothing is made up in its place.'
        return words, 'NEEDS_INPUT', {'module_id': card['module_id'], 'kind': 'question'}
    return _no_module(service, conversation_id, text, answer, row, attachments)


_WRITING_ASK = re.compile(r"^(?:ok(?:ay)?[, ]+)?(?:please\s+)?(?:can you\s+|could you\s+)?(?:write|draft|compose|give me|i need|i want|"
                          r"i'd like|put together|make me|prepare)\b")
_TEXT_FILE = ('.md', '.txt')


def _obvious_without(service, text, card, gate_said, record):
    """Is there one obvious thing to do if nobody pastes the file? Only this: the request asks for a piece of
    writing, the single missing file is a text file, the request does not speak of having it, and the owner did
    not name the module. A ledger, an inbox or a brief is the owner's: without it there is nothing obvious."""
    if _setting(service, 'fox_small_just_answer') is not True or record.get('by') == 'rule:named':
        return False
    missing = gate_said['missing']
    if len(missing) != 1 or not missing[0].lower().endswith(_TEXT_FILE) or len(card['needs']) != 1:
        return False
    request = cut_message(text)[0]['text']
    return bool(_WRITING_ASK.match(' '.join(request.lower().split()))) and not speaks_of(request, card) and 'writ' in card['triggers']


def _no_module(service, conversation_id, text, answer, row, attachments=None):
    """No module has it. Small: just answer. Otherwise say so plainly and offer Pathfinder as an experiment."""
    from . import fox_chat
    if answer == SMALL and _setting(service, 'fox_small_just_answer') is True:
        words = just_answer(service, text)
        if words:
            fox_chat._log(service, {**row, 'answered': True})
            return words, 'SAID', {'kind': 'answer'}
    if _setting(service, 'pathfinder_offer') is True:
        wait = _offer_wait(service)
        token = __import__('uuid').uuid4().hex
        fox_chat._pending(service)[conversation_id] = {'offer': {'text': text, 'row': row, 'attachments': attachments, 'asked': token}}
        fox_chat._log(service, {**row, 'offered': 'pathfinder'})
        words = ('No tested module does that. I can try it with ' + EXPERIMENT + '. Say yes to try it, or no to leave it.'
                 + (f' With no answer in {wait} seconds I try it.' if wait else ''))
        if wait:
            def go():
                waiting = fox_chat._pending(service).get(conversation_id) or {}
                if (waiting.get('offer') or {}).get('asked') == token:
                    fox_chat._pending(service).pop(conversation_id, None)
                    fox_chat._say(service, conversation_id, 'No answer, so I am trying it with ' + EXPERIMENT + '.', state='MAKING', kind='make')
                    fox_chat._orchestrate_in_background(service, text, attachments, row, conversation_id, skip_pick=True)
            fox_chat._later(wait, go, 'owl-front-door-offer')
        return words, 'NEEDS_ANSWER', {'kind': 'question'}
    # the older behaviour: a Pathfinder is sent at once (its own first step decides whether writing alone can do it)
    fox_chat._orchestrate_in_background(service, text, attachments, row, conversation_id, skip_pick=True)
    return 'No module does that, so a Pathfinder is making a path for it. What it makes shows up here.', 'PATHFINDER_STARTED', {'kind': 'make'}


def _offer_wait(service):
    try:
        return max(0, min(3600, int(_setting(service, 'pathfinder_offer_wait_sec') or 0)))
    except (TypeError, ValueError):
        return 0


ANSWER_RULES = ('You are answering one small request directly. Write the thing asked for, finished, and nothing else: no '
                'preamble, no offer of more, no questions. Keep to the length asked for. Use only names and facts that are '
                'in the request; leave out anything you would have to make up.')


def just_answer(service, text):
    """A job too small for a module: one model call writes it. None when the model gave nothing."""
    from .models import front_desk_model
    try:
        event = service.models.generate(front_desk_model(service.config), 'fox',
                                        json.dumps({'rules': ANSWER_RULES, 'request': str(text)[:2000]}, ensure_ascii=False))
        words = str(event.get('text') or '').strip()
    except Exception:  # noqa: BLE001  no answer is a known outcome: the caller says what happens instead
        return None
    return words[:6000] or None


def in_conversation(service, conversation_id, text, attachments, row, began):
    """The front door's turn for a new message. Returns Fox's reply, or None to let the older path take it."""
    if attachments:
        return None  # attached files go the older way; this picker binds what is in the message
    try:
        said = scripts(service, text)
    except Exception:  # noqa: BLE001  the picker failing must not stop the request: the older path still runs
        return None
    decision = said['decision']
    if decision['route'] == 'rule':
        record = pick(service, text, said)
        words, state, refs = _act(service, conversation_id, text, said, record, row, began)
        return _door(words, state, began, picked_by=record['by'], **{key: value for key, value in refs.items() if key == 'module_id'})

    def work():
        from . import fox_chat
        try:
            record = pick(service, text, said)
            if record['answer'] is None:
                fox_chat._log(service, {**row, 'pick': record, 'fit': 'picker-no-answer'})
                fox_chat._orchestrate_in_background(service, text, attachments, row, conversation_id)  # the older picker
                return
            words, state, refs = _act(service, conversation_id, text, said, record, row, began)
            fox_chat._say(service, conversation_id, words, state=state, picked_by=record['by'], **refs)
        except Exception as error:  # noqa: BLE001  a background pick must never take the service down
            fox_chat._say(service, conversation_id, 'I could not work out which module does that (' + type(error).__name__ + ').',
                          state='HELD', kind='question')
    import threading
    threading.Thread(target=work, name='owl-front-door-picker', daemon=True).start()
    close = len(decision['shortlist'])
    return _door('One moment: ' + (f"{close} module{'s are' if close != 1 else ' is'} close, so I am checking which fits."
                                   if close else 'no module is plainly for that, so I am checking whether it is a quick answer.'),
                 'CHECKING', began, picked_by='room')


def answer_pending(service, conversation_id, waiting, text, row, began):
    """Fox asked something this file owns (a module's file, or the Pathfinder offer) and this message answers it.
    Returns the reply, or None when the message is a new request and should be taken as one."""
    from . import fox_chat
    plain = ' '.join(str(text).lower().split()).strip(' .!')
    if 'offer' in waiting:
        offer = waiting['offer']
        if plain in _YES:
            fox_chat._orchestrate_in_background(service, offer['text'], offer.get('attachments'), offer['row'], conversation_id, skip_pick=True)
            return _door('Trying it with ' + EXPERIMENT + '. What it makes shows up here, marked as an experiment.', 'MAKING', began)
        if plain in _NO:
            fox_chat._log(service, {**row, 'fit': 'dropped', 'offered': 'pathfinder'})
            return _door('Okay, nothing started.', 'DROPPED', began)
        if len(plain.split()) <= 3:
            fox_chat._pending(service)[conversation_id] = waiting
            return _door('Say yes to try it with Pathfinder (an unfinished experiment), or no to leave it.', 'NEEDS_ANSWER', began)
        return None
    ask = waiting['pickask']
    found = cards(service)
    card = next((card for card in found if card['module_id'] == ask['module_id']), None)
    if card is None or plain in _NO:
        fox_chat._log(service, {**row, 'fit': 'dropped'})
        return _door('Dropped. Nothing was started.', 'DROPPED', began)
    if plain in _NO_FILE:
        words, state, refs = _no_module(service, conversation_id, ask['text'], NONE, ask['row'])
        return _door(f"Then {card['name']} cannot do it. " + words, state, began)
    path = ask['needs'][0]
    piece = answer_piece(text)
    request_pieces = cut_message(ask['text'])
    pieces = request_pieces + [piece]
    bindings = {**{p: info['piece'] for p, info in (ask.get('given') or {}).items()}, path: piece['id']}
    gate_said = gate(card['module_id'], found, pieces, {**{p: None for p in card['needs']}, **bindings})
    if path in gate_said['missing']:
        fox_chat._pending(service)[conversation_id] = waiting
        return _door(f"That does not read as {path.rsplit('/', 1)[-1]} ({'; '.join(gate_said['reasons'])[:200]}). "
                     'Paste what goes in it, or say skip.', 'NEEDS_INPUT', began, module_id=card['module_id'])
    if gate_said['verdict'] != 'run':
        fox_chat._pending(service)[conversation_id] = {'pickask': {**ask, 'needs': list(gate_said['missing']), 'given': dict(gate_said['bound'])}}
        return _door(_ask_words(card, gate_said['missing'][0]), 'NEEDS_INPUT', began, module_id=card['module_id'])
    record = {**(ask['row'].get('pick') or {}), 'gate': gate_said,
              'pieces': (ask['row'].get('pick') or {}).get('pieces', []) + [{key: piece[key] for key in ('id', 'kind', 'sha256', 'bytes', 'shape', 'lines')}]}
    _start(service, conversation_id, ask['text'], card, pieces, gate_said['bound'], {**ask['row'], 'pick': record})
    return _door(f"{card['label']} has what it needs, so I am starting it. I used what you pasted as {path.rsplit('/', 1)[-1]}.",
                 'STARTING', began, module_id=card['module_id'])


# ---------------------------------------------------------------------------------------------------------
# Measuring (setting front_door_pick_only): what each picker picks for a message, and how long it takes

def _older_pick(service, text):
    """The picker as it was: the entry test, the name match, then one yes/no room per module."""
    from . import fox_chat
    from . import front_door as door
    began = time.monotonic()
    low = ' '.join(str(text).lower().split())
    out = {'entered': True}
    try:
        likely = door.likely_module(service, text)
        if not likely:
            if text.endswith('?') or service._OWL_QUESTION.match(low):
                return {'answer': 'chat', 'entered': False, 'seconds': round(time.monotonic() - began, 2)}
            named = fox_chat.check(service, text)['fit'] == 'exact'
            examine = bool(service._OWL_EXAMINE.match(low) or service._OWL_WRITE.match(low) or service._FOX_ASKS_FOR.match(low)) and len(low.split()) >= 4
            if not named and not examine:
                return {'answer': 'chat', 'entered': False, 'seconds': round(time.monotonic() - began, 2)}
        found = fox_chat.check(service, text)
        if found['module'] is not None:
            return {**out, 'answer': found['module']['module_id'], 'by': 'name', 'seconds': round(time.monotonic() - began, 2)}
        picked = door.pick_module(service, text)
        if picked.get('state') != 'cleared':
            return {**out, 'answer': None, 'by': 'fit rooms', 'why': str(picked.get('state')), 'seconds': round(time.monotonic() - began, 2)}
        choices = [str(choice.get('module_id')) for choice in (picked.get('plan') or {}).get('module_choices') or [] if isinstance(choice, dict)]
        answer = NONE if not choices else choices[0] if len(choices) == 1 else 'several'
        return {**out, 'answer': answer, 'by': 'fit rooms', 'said_yes': choices, 'seconds': round(time.monotonic() - began, 2)}
    except Exception as error:  # noqa: BLE001
        return {**out, 'answer': None, 'why': type(error).__name__ + ': ' + str(error)[:200], 'seconds': round(time.monotonic() - began, 2)}


def pick_only(service, text, which=('older', 'picker')):
    """Both pickers on one message. Nothing is started and nothing is posted."""
    result = {}
    if 'older' in which:
        result['older'] = _older_pick(service, text)
    if 'picker' in which:
        began = time.monotonic()
        try:
            record = pick(service, text)
            result['picker'] = {'answer': record['answer'], 'by': record['by'], 'gate': (record.get('gate') or {}).get('verdict'),
                                'missing': (record.get('gate') or {}).get('missing'), 'shortlist': record['shortlist'],
                                'room_seconds': record.get('room_seconds'), 'script_ms': record['script_ms'],
                                'scores': record['scores'], 'seconds': round(time.monotonic() - began, 2)}
        except Exception as error:  # noqa: BLE001
            result['picker'] = {'answer': None, 'why': type(error).__name__ + ': ' + str(error)[:200], 'seconds': round(time.monotonic() - began, 2)}
    return {'reply': json.dumps(result, ensure_ascii=False), 'source': 'owl-front-door', 'front_door': {'fit': 'pick_only', 'state': 'PICK_ONLY', **result}}
