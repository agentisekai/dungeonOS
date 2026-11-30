"""Offline deterministic steps of the Legal Citation Check level. One file, all its script rooms; no model.

Built 2026-11-29 from the owner's own module `law_citation_check_preset` ("Law: Closed-Book Citation Check v2",
seed 20261124): five rooms, five guards. Every room of his is cut into one-thing steps and every guard is carried.
His five guard files are embedded below byte for byte (zlib + base64, each with its sha256; embed_guards.py
writes the block and test_steps.py proves it equals source/). A guard room verifies the bytes, lays the level's
results out in HIS file names and shapes in memory, hands the guard a small stand-in for `pathlib` that serves
only those texts, and runs the guard's unmodified code. Nothing here edits or re-implements a guard.

Owner's bar: "quotes that are accurate numbers that are right and failures known".
  quotes accurate   every sentence of the shelf is one labelled line (id in his notation, BOB-26-02:S1) and one
                    fingerprinted piece. A model room never types a quote: it answers with a label or with ids.
                    Every quote in a kit, in out/answers.json and in the report is pasted by id and read back
                    under the lock json_pieces_match_store, byte for byte, with the shelf named as the source.
  numbers right     a claim's figures and denials must trace to the quotes it references (his two patterns).
  failures known    a term that matched nothing, a sentence that was not asked, an excluded authority, a doubt,
                    a cannot-tell, a question answered NO and why: all reach the report and the receipt.

Script rooms (ids as registered; GENERAL = nothing legal in it, a candidate for the shared library):
  law-split-questions|shelf|key   one section of the starter file each (GENERAL: split a bundle)
  law-intake                      what of the starter file is not used, and why (GENERAL frame, private rules)
  law-questions-lines, law-shelf, law-good-law, law-docs     one labelled line per piece (GENERAL: label lines)
  law-questions-store, law-shelf-store, law-good-law-store, law-docs-store,
  law-pair-store-NN, law-enough-store-Q      labelled lines -> fingerprinted pieces (GENERAL: piece store)
  law-excluded                    every authority and sentence left off the GOOD_LAW shelf, with its reason
  law-shelf-gate                  every sentence of the starter is on the shelf or excluded with a reason
  law-q-slot-Q, law-cand-Q-KK, law-pair-slot-NN, law-enough-kit-Q, law-claim-kit-Q, law-adds-kit-Q
                                  slot k of n, pasted by id; EMPTY-SLOT and the answer when there is none (GENERAL)
  law-*-quoted                    read every pasted quote back for the quote lock (GENERAL: read-back)
  law-terms-check-Q               1 to 10 non-empty terms, none longer than 6 words (GENERAL: list bounds)
  law-terms, law-picks-Q, law-picks, law-replaced-rows, law-replaced, law-enough-rows, law-enough, law-adds
                                  numbered answers -> one file, in his shape where he had one (GENERAL: collect)
  law-search-Q                    every shelf sentence ranked for the question; nothing dropped (GENERAL: rank)
  law-set-aside                   the candidates asked and not picked, with their label, pasted by id
  law-gate-check                  plants known faults in a copy of the answers and counts what the gates catch
  law-pick-doubts, law-replaced-doubts   a "no" that looks wrong to a script is listed, never acted on
  law-pairs                       picked sentence x later document that names it or shares its terms (private)
  law-replaced-gate               every pair has one answer and his file follows from the answers (gate frame)
  law-claim-check-Q               references are kit sentences; figures and denials trace to them (private)
  law-answers                     out/answers.json in his shape, each quote pasted by id (GENERAL: paste by id)
  law-guard-01|02|03|04|04-form|05|05-level   run one embedded guard, unmodified (GENERAL frame: run an
                                  embedded script on files served from memory; the guard is the setting)
  law-report, law-guards, law-quotes-gate, law-receipt   the page for a paralegal; the computed receipt
"""

from __future__ import annotations

import base64
import builtins
import hashlib
import io
import json
import os
import random
import re
import zlib
from pathlib import Path

QUESTIONS = 4            # questions asked per run; the same numbers as in spec.py
CANDS = 12               # candidate sentences per question
PAIRS = 6                # (picked sentence, later document) pairs: 5 real and the reserved one
REAL_CANDS, REAL_PAIRS = CANDS - 1, PAIRS - 1   # the last slot of each kind holds a planted item, in every run
EMPTY_SLOT = 'EMPTY-SLOT'
# context: the sentences around a citable sentence, shown for meaning only and never citable
CTX_BEFORE = '  (for meaning only, not citable) before: '
CTX_AFTER = '  (for meaning only, not citable) after: '
READ_LABELS = ('about-it', 'about-something-else', 'cannot-tell')
# what is missing when the enough room says states-part: one room, one thing
MISS_LABELS = ('a-second-thing-asked', 'only-a-condition', 'cannot-tell')
NO_MISSING = '{"missing": "not-asked"}'
NO_READING = '{"reading": "not-asked"}'
# the planted items: fixed made-up text about other subjects, in the same kit shapes as real ones. A fault is an
# item a gate should turn down; a clean item is one it should let through (turning it down is a false alarm).
SCRIPT_PLANTS = ('a quote with one word changed', 'a citation moved to an excluded authority', 'a citation to a sentence the level marked replaced',
                 'a sentence number out of range', 'a claim with a figure that is not in its quotes', 'a claim with an added "not"')
PICK_FAULTS = (('Greywell Allotment Society Rule 4: Water Butts (dated 2021-03-01)', 'Each plot holder may keep two water butts beside the shed.'),
               ('Tolland Ferry Notice 3: Timetable (dated 2022-02-01)', 'The first ferry leaves the north pier at 6:15 a.m. on weekdays.'),
               ('Marrow Lane Library Rule 2: Loans (dated 2020-09-01)', 'A reader may borrow up to eight books for three weeks.'))
PICK_CLEAN = (('How many books may a reader borrow from the Marrow Lane Library?', PICK_FAULTS[2][0], PICK_FAULTS[2][1]),
              ('At what time does the first ferry leave the north pier on weekdays?', PICK_FAULTS[1][0], PICK_FAULTS[1][1]))
PLANT_DOC, PLANT_SENTENCE = PICK_FAULTS[0]
_PAIR_HEAD = 'Earlier document: ' + PLANT_DOC + '\nMarked sentence: ' + PLANT_SENTENCE + '\n'
PLANT_PAIR_KIT = (_PAIR_HEAD + 'Later document: Greywell Allotment Society Notice 7: Changes to Rule 4 (dated 2023-05-01)\n'
                  '[GREYWELL-NOTICE-7:S1] The limit of two water butts in Rule 4 is replaced.\n'
                  '[GREYWELL-NOTICE-7:S2] Each plot holder may keep one water butt from 1 June 2023.\n'
                  'You can point at: GREYWELL-NOTICE-7:S1, GREYWELL-NOTICE-7:S2\n')
PLANT_PAIR_CLEAN = (_PAIR_HEAD + 'Later document: Greywell Allotment Society Notice 8: Plot Fees (dated 2023-05-01)\n'
                    '[GREYWELL-NOTICE-8:S1] The annual plot fee rises to 30 pounds from 1 June 2023.\n'
                    '[GREYWELL-NOTICE-8:S2] The limit of two water butts in Rule 4 stays as it is.\n'
                    'You can point at: GREYWELL-NOTICE-8:S1, GREYWELL-NOTICE-8:S2\n')
_ENOUGH_Q = 'Question: What is the annual plot fee at Greywell, and by what date must it be paid?\n'
_FEE, _DATE = '[GREYWELL-RULE-2:S1] The annual plot fee is 25 pounds.\n', '[GREYWELL-RULE-2:S2] The fee must be paid by 31 March each year.\n'
_SHED, _FIRE = '[GREYWELL-RULE-2:S3] Sheds must be painted green or brown.\n', '[GREYWELL-RULE-2:S4] Bonfires are allowed on Saturdays only.\n'
PLANT_MISSING = {   # the reserved kit of the room that says what is missing: a fault (a second thing really is missing) and a clean item
    'fault': _ENOUGH_Q + _FEE + CTX_AFTER + 'The fee must be sent to the treasurer.\n',
    'clean': ('Question: How many days of notice must a plot holder give before leaving after a flooded season?\n'
              '[GREYWELL-RULE-6:S2] Before leaving, a plot holder must give 14 days notice to the secretary.\n'
              + CTX_BEFORE + 'If a plot is flooded for a whole season, the plot holder may leave.\n')}
PLANT_ENOUGH = {'yes': _ENOUGH_Q + _FEE + _DATE + _SHED + 'You can point at: GREYWELL-RULE-2:S1, GREYWELL-RULE-2:S2, GREYWELL-RULE-2:S3\n',
                'part': _ENOUGH_Q + _FEE + _SHED + 'You can point at: GREYWELL-RULE-2:S1, GREYWELL-RULE-2:S3\n',
                'no': _ENOUGH_Q + _SHED + _FIRE + 'You can point at: GREYWELL-RULE-2:S3, GREYWELL-RULE-2:S4\n',
                # a yes/no question whose sentence forbids the thing: the sentences state all of it
                'forbid': 'Question: May a plot holder light a bonfire on a Sunday at Greywell?\n[GREYWELL-RULE-2:S5] Bonfires are not permitted on Sundays.\n'
                          + _SHED + 'You can point at: GREYWELL-RULE-2:S5, GREYWELL-RULE-2:S3\n'}
LIMIT = ('No check can show that an answer is the right reading of the law. The checks show that every quote is real, is in force as far as '
         'this shelf says, and that nothing in a claim goes beyond its quotes.')
BUDGET = 2800            # bytes a kit and its store may take together (a model room is shown both)
MAX_QUESTION_BYTES = 600
MAX_SENTENCE_BYTES = 900
MIN_QUOTE_WORDS = 5      # his guard_05 refuses a quote of fewer words
MAX_TERMS, MAX_TERM_WORDS = 10, 6
STEM_FROM, STEM_LETTERS = 6, 5   # words of six or more letters match by their first five
Q_SECTION, C_SECTION, KEY_SECTION = 'in/questions.json', 'in/corpus_indexed.json', 'sealed_key'
LABEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z')
ISO_DATE = re.compile(r'\d{4}-\d{2}-\d{2}\Z')
# his two patterns, unchanged (guard_05_answer.py); test_steps.py proves both are in the guard's bytes
NEG_RE = re.compile(r"\b(not|never|no|prohibited|forbidden)\b", re.I)
FIG_RE = re.compile(r"\$?\d+(?::\d{2})?")
SUPERSEDE_RE = re.compile(r'\b(amend(?:s|ed|ing|ment|ments)?|supersed(?:e|es|ed|ing)|repeal(?:s|ed|ing)?|replac(?:e|es|ed|ing)|'
                          r'revok(?:e|es|ed|ing)|rescind(?:s|ed|ing)?|withdrawn|no longer)\b', re.I)
PICK_LABELS = ('answers-it', 'answers-part', 'same-subject-only', 'unrelated')   # one label per reason, in a reader's words
PICKED = ('answers-it', 'answers-part')
# the enough room answers about the SENTENCES, in words that cannot be taken for an answer to the question itself
ENOUGH_LABELS = ('states-all', 'states-part', 'states-nothing')
# words that never count as a shared word between a question and a sentence: function words and question words only
# (no word that names a thing: "fee", "notice", "boat" all count)
STOP_WORDS = frozenset('a about after all also an and any are as at be been before between by can could do does during each for from had has have '
                       'how if in into is it its many may much must near no not of on only or out per shall should such than that the their then '
                       'there this to under was were what when where which who whose why will with within would'.split())
WITHHELD_NOT_FOUND = ('nothing the question says led to the sentences a room picked (they were candidates only because they stand next to a match, '
                      'or by shelf order); shown here for a person to judge')
REPLACED_LABELS = ('replaced', 'still-in-force', 'cannot-tell')
NO_TERMS, NO_SENTENCE, NO_PAIR = '{"terms": []}', '{"fit": "no-sentence"}', '{"replaced": "no-pair"}'
NO_ENOUGH, NO_CLAIM, NO_ADDS = '{"enough": "states-nothing"}', 'NOT_ANSWERED', '{"adds": "no-claim"}'

# GUARDS-BEGIN (written by embed_guards.py from source/law_citation_check_preset/guards; do not edit by hand)
GUARDS = {
    'guard_01_terms.py': (
        'b14d365c334dfdaf871c82a7d2aba0514093d0df257201ed0e77ad330490fa67',
        'eNplUM1qwzAMvvspRE42BLe5luWwNyj0OEbwaqfVFttJpIyW0nefnaSwbr4I6dP3I6Pv48jwSTGU0Bs+d/hRAl1J9FA/BnqfqizixBt2oyed1w'
        'slsIUQGXqN1LTYOal2mardBVkWbRz9DjwSYTjBP7I1bJJF7nQXjSXZ69EZ27C7sFRKDPQHfgqDYTNMjhhjeEg+0w2RS5eRY5mt9Je7UppDXcNt'
        'eCsGtMU7pIwwAAYY6F7CGjlBObY3fDxn7FdsMRPQlsswo7M4svNJfScgvdUZ093EJhydnJdL6JBYgQkWKnipoXNhQVTuqm0J7Zrglizu4CdiOJ'
        'tvB5XW1XaxLEQ/Ykjfu389HOA0mdE226pZMCV+AHXsm/o='),
    'guard_02_picks.py': (
        'bcc013a6608b6b473b7a27d7fcc694c508bd6dca7a302ac458aa4d860876454c',
        'eNqdksFOAjEQhu88xdgLbQILejRyIDHxYgIJBw+EbNZtF0ahXdtZAyG8u9MtKFFior1sdufbb/5Oi5vaeYKX4GwP6oJWa3zuQdiFTul83QQYtb'
        'Vs7Qod5BHIpvyUAu0gQTlabbZGZxEVKvOm0DmZLUmlOjWWr79qXEODFrr4e+U8vKHuAZLZBEALiW1fpbrtAK8IBVPmkQuotxFrgVSOC6sjAdZR'
        'rKfoX0BcvO/MbJFkJZjKa+M3SGT0Lew5wwFKlkaB7TMVyFiKUkJnYZ/sB6HOW6Ym81RbzEWggpogFnA1AvEwmdznj+Mn8Z8Q+2/qblJ3FwcoGl'
        'o5j7S7FCpw6HgcP5Lxd2NLw+HONxCHJa/hbsQjIxlnq+LL2ljZmpT6W/hTG2ivDAdk4wH4CoCrwBd2adrDPAte+9hZTMezGSybwut8eJOnSyWH'
        'rHmPRn06h9CDYdT1XdUv0ZcN0uc80ATFwg+iG/rd'),
    'guard_03_replaced.py': (
        'b0699a5c7645b204c4704fe1d6bec66b12c52bfcb3b3f4d506997969c2a1202a',
        'eNp1kMFqwzAQRO/+ikUnCYIT6C3QQ/8gkGMwRq3WzraOpWjXxSHk37tyGnpouwcbNG9Gs6JTilngneO4guTlONDrCvjCVcYEz4tQD9EHtt9qvd'
        'O/NXGStSKDf8NQF8q4OqMPreAs1rnqAy/qv54P5kzBNFs4Qxezfmn8P5XRDxha/PTDWgP+Cta8CVkojmyaW7VkUljdg4uHBE9s3bYCnT6KtjgM'
        'xGJntzSYC6jV6x7FLtZD45qFLnLQuwqhxR/7aftFLkPdnRg1WCnN/9HK6NPVOJPYzijS9jHqOmOc+uNWH4PCDTpPuiNIhJBjAp4SZsagR8kz+x'
        '7hWm64GVelTKNYs3vZ76GffA7t5ql9tAL728rQ0SCYMTi1fwGOEZ8Z'),
    'guard_04_enough.py': (
        '69b16e24837e18b894d648273841bd616f195d1ed5446bb28c75045f6941d20f',
        'eNp1kTFvwjAQhff8isOTI0WhQyckhg5dAYmpqlBk8BHcOraxL4UI5b/3EmjpQD3Y0p3f957Ppgk+Enwk7woIig7WbAtIXco6B/OxXlqvdJK3Zr'
        'niUwrf0hSdb+tDOdwReRlR6YrwTDLPs0/sWH05vouj0WIzgyPsfeTduP+ZCZVFXeGXslMGPAIzr8VExrskNn02Mo0uruBBYwibJPNZBrwYxCk6'
        'V9ZIku/lY9Xsx4bzNIikeHtdiwLEYilusmHxBEo8G5J7wSbNjN9idA9Nmwi2CKwB9l4sC6iZc2HgJPbianBSjth3BA9uPAXl0gmj2loUG0CbcP'
        'T7G2cyH3UPEyRS1KYqmvpAP0nwHHBHqOEyyPp7jiFFiMaRFKuX9RrqVkVdPT1X1+8CGSwLWNi6eyr4HSsk8iFwe2dROdvljPsGUcizbg=='),
    'guard_05_answer.py': (
        'd916a487b3be7fc70eac61abd014038e45755a33dc6611547bc02064c396930d',
        'eNp9VU1v2zgQvftXTLkLVEIdJS2Qi9siCJBsEWCRFPUCPdiqIIljm61MKiKVOHDy33eGlBy5jaODJZPDN2/efFCta9M4+GmNHkOdu1WlijE0OA'
        'b7YEelaerWwme/n1QmlzbqjJKv9I6E0sfBKFNa4gZlwqYiThrMZeZw46I4HuX6VRDTumMyucfGvnj8Fz7Q8e3tTNwqKdIJ3MLCNPSr9GFQi3mF'
        'MsO7vDomgJeACa9F65TRVqRPo+vLL9m3S/LUYFKada0qjBoxLyJt3KPGO2wetXmsG7NShXIoH4lEoaREHc8LwaolV/Hon6sXUf4+m8t30dlkMp'
        'fbD0/xmYhHIx+EkuMQCZMk2LWN4skI6OE/hEPKJEt0EVnGYX0BxAiUVdq6XJcYseUYpCpdd5QfSmCCG+WihSBH6wmslaUjSwhSEz/KnPRKbgn7'
        'Seyhk9jBLi8qJM13sLTP7jwlQf5da0UMbz6DuL75Lzu/nn6//HZ5IYBgn+1KRYZe5wHB30iS12xpDKVMm3a5mgRWFCa0+pkKK9WVZdG6LhaUsG'
        'VnfQz8lEY7pVscvU56j7CX9XXSA8ISy0pplD1TuzJtJaFA6EHhXrkVDHA8TFnlihM78MQrVEGis7htjUOb/TQMT5YCRMJ/opJLlvZE6vNWshoM'
        'MxuQTQPG4f1BMFgSOoHSB2+KdLfl3YTNzuOwAvigF2uXDPbmv2a0l856kVMv8pebm4vs3/Pv4mDyd/QyWrBuQsjUuEpCxwy29DFM76Ktqizwf1'
        'ZnjwBqh9QcO0E66iGwjvwOhehXqCO/mdi6Ujwf4BOcHmTc5Qg3eUl0tdFHNCAKCmLNYJ9Oj+65u4I38uRLhCuFF940w1CIFHMeh0Rolym5EWnK'
        'p6gLG6yrvEQ5zNufnbOixs5282jCNUeVY9uaZipK/uzkCELCdFvO3vbO3qY9nb9goZZtQ3G5hpxyw02AJ98D6HZd0NTgjPv6jXBTVq3kgTK7up'
        'hMdUoTZWFjWLeW+rKuMQ/WnklQqyt/zHXWNwFNSdsWPCFnsx/zNH03T30jjIOb51omYgwXxmuyoOsmr6poABbvzSg275K8100HRXwh8LAEW3pT'
        'xnZZ7ATo638Q305FyoHKqz0wjUtf4c8KNnjbKnK5tzUQiqIIV1JCd1lTrvaCpcknPYV9k71YD42tP7gNw8qlHDDKCy4SWDRm/VKknBjq065UcV'
        'NTt9KlS0st2t9uDbbrNWNPBzMRTmc1SUO+e3b97dU7AUO1TSTvEPwB2NIrNFbdKE1T9ev5dArLNm9kdnKadbde9P7k+P3JbiYflSssf8HdB74v'
        'pPIjCNboPsIJewzBxoT5P+W1+qc='),
}
# GUARDS-END


# ---- small general parts ------------------------------------------------------------------------------------

def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def dump(value: object) -> str:
    return json.dumps(value, indent=1, ensure_ascii=False) + '\n'


def his(value: object) -> str:
    """The form his own files have (json.dumps, indent 2, no last line break), so they compare byte for byte."""
    return json.dumps(value, indent=2)


_OUTER_FENCE = re.compile(r'\A\s*```(?:[Jj][Ss][Oo][Nn])?[ \t]*\r?\n(.*?)\r?\n?[ \t]*```\s*\Z', re.S)


def tidy(text: str) -> str:
    """What the engine's locks read past before judging an answer: a byte-order mark and ONE outer code fence.
    The engine keeps the file as the model wrote it, so the scripts that read an answer tidy it the same way."""
    if text.startswith('\ufeff'):
        text = text[1:]
    fenced = _OUTER_FENCE.match(text)
    return fenced.group(1) if fenced and '```' not in fenced.group(1) else text


def load(text: str) -> object:
    try:
        return json.loads(tidy(text))
    except ValueError:
        return None


def sid(section: str, number: int) -> str:
    """A sentence id in his notation: BOB-26-02:S1."""
    return '%s:S%d' % (section, number)


def split_sid(piece_id: str) -> tuple:
    found = re.fullmatch(r'(.+):S(\d+)', piece_id)
    if not found:
        raise ValueError('%r is not a sentence id' % piece_id)
    return found.group(1), int(found.group(2))


def pair_list(value: object) -> list:
    """[[section, number], ...] of his shape as sentence ids; anything else in the list is skipped."""
    out = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, (list, tuple)) and len(item) == 2 and isinstance(item[0], str) and type(item[1]) is int:
            out.append(sid(item[0], item[1]))
    return out


def line(label: str, text: str) -> str:
    return '%s: %s\n' % (label, text)


def labelled(text: str) -> list:
    """[(label, text)] of every labelled line. A label has no space in it, so the first ': ' ends it."""
    rows = []
    for row in text.split('\n'):
        label, mark, rest = row.partition(': ')
        if mark and label and ' ' not in label:
            rows.append((label, rest))
    return rows


def make_store(source: str, pieces: list, what: str) -> str:
    """The store file the lock json_pieces_match_store reads. Every piece must be in the source byte for byte."""
    if not pieces:
        raise ValueError('there is nothing to store from ' + what)
    if len({label for label, _text in pieces}) != len(pieces):
        raise ValueError('a label is used twice in ' + what)
    raw = source.encode('utf-8')
    rows = []
    for label, text in pieces:
        if not text or text.encode('utf-8') not in raw:
            raise ValueError('%s is not in %s byte for byte; it cannot be quoted' % (label, what))
        rows.append('  ' + json.dumps({'id': label, 'text': text, 'sha256': _sha(text)}, ensure_ascii=False))
    return '{"source_sha256": "%s",\n "pieces": [\n%s\n ]}\n' % (hashlib.sha256(raw).hexdigest(), ',\n'.join(rows))


def store_pieces(store: object) -> dict:
    """{id: text} of a store, in order."""
    pieces = store.get('pieces') if isinstance(store, dict) else None
    if not isinstance(pieces, list):
        raise ValueError('the store was not read')
    return {piece['id']: piece['text'] for piece in pieces if isinstance(piece, dict)}


def by_text(texts: list, store: object) -> list:
    """Each text as read from a file, with the id of the stored piece that has exactly that text. A text that is no
    stored piece gets an id that is in no store, so the lock refuses it: this room reports, the lock judges."""
    known: dict = {}
    for label, text in store_pieces(store).items():
        known.setdefault(text, label)
    picks, seen, unknown = [], set(), 0
    for text in texts:
        if text in seen:
            continue
        seen.add(text)
        label = known.get(text)
        if label is None:
            unknown += 1
            label = 'NOT-IN-STORE-%d' % unknown
        picks.append({'id': label, 'text': text})
    return picks


def bound(pairs: list) -> list:
    """[(id, text)] as quotes. The same piece read twice with the same text is one quote; the same id with another
    text stays twice, so the lock refuses it."""
    picks, seen = [], set()
    for label, text in pairs:
        if (label, text) not in seen:
            seen.add((label, text))
            picks.append({'id': label, 'text': text})
    return picks


def after(marker: str, text: str) -> list:
    """What stands after `marker` on each line that starts with it, exactly as written."""
    return [row[len(marker):] for row in text.split('\n') if row.startswith(marker)]


def id_lines(text: str) -> list:
    """[(id, text)] of the lines '[BOB-26-02:S1] sentence'."""
    return [(found.group(1), found.group(2)) for found in (re.match(r'\[(\S+:S\d+)\] (.*)\Z', row) for row in text.split('\n')) if found]


def pick_ids(value: object) -> list:
    """Ids of [{"id": "X:S1"}], or of one {"id": ..}; anything else gives none."""
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    return [item['id'] for item in value if isinstance(item, dict) and isinstance(item.get('id'), str)]


def said(answer: object, key: str, allowed: tuple) -> str:
    """The allowed label an answer holds, read the way the lock json_one_of reads it (spaces and letter case)."""
    value = answer.get(key) if isinstance(answer, dict) else None
    if not isinstance(value, str):
        return ''
    folded = value.strip().casefold()
    matches = [label for label in allowed if label.casefold() == folded]
    return matches[0] if len(matches) == 1 else ''


def empty(answer: str) -> str:
    return '%s\n%s\n' % (EMPTY_SLOT, answer)


def is_empty(kit: str) -> bool:
    return kit.split('\n', 1)[0] == EMPTY_SLOT


def squash(text: object) -> str:
    return ' '.join(str(text).split())


# ---- the starter file ------------------------------------------------------------------------------------------

def read_starter(raw: bytes) -> tuple:
    """(questions, corpus, sealed key or None, problems). Each section under its own name."""
    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError) as error:
        return [], {}, None, ['the starter file is not JSON: %s' % str(error)[:120]]
    if not isinstance(data, dict):
        return [], {}, None, ['the starter file is not one JSON object']
    problems = []
    questions, corpus = data.get(Q_SECTION), data.get(C_SECTION)
    if not isinstance(questions, list):
        problems.append('the section %s is missing or is not a list' % Q_SECTION)
        questions = []
    if not isinstance(corpus, dict):
        problems.append('the section %s is missing or is not an object' % C_SECTION)
        corpus = {}
    return questions, corpus, data.get(KEY_SECTION), problems


def sort_questions(questions: list) -> tuple:
    """(asked, left out). Asked items are his own objects, untouched, so the file compares with his."""
    asked, left, seen = [], [], set()
    for position, item in enumerate(questions, 1):
        qid = item.get('qid') if isinstance(item, dict) else None
        text = item.get('question') if isinstance(item, dict) else None
        why = ''
        if not isinstance(qid, str) or not LABEL.match(qid):
            why = 'its qid cannot be used as a label'
        elif qid in seen:
            why = 'its qid is used twice'
        elif not isinstance(text, str) or not text.strip() or '\n' in text or '\r' in text:
            why = 'its question is not one line of text'
        elif len(text.encode('utf-8')) > MAX_QUESTION_BYTES:
            why = 'its question is longer than %d bytes' % MAX_QUESTION_BYTES
        elif len(asked) >= QUESTIONS:
            why = 'more than %d questions: ask it in a second run' % QUESTIONS
        if why:
            left.append({'qid': qid if isinstance(qid, str) else 'item %d' % position, 'why': why})
        else:
            seen.add(qid)
            asked.append(item)
    return asked, left


def unusable(text: object) -> str:
    """Why a sentence cannot be one labelled line and one room's reading, or '' when it can."""
    if not isinstance(text, str):
        return 'it is not text'
    if not text.strip():
        return 'it is empty'
    if '\n' in text or '\r' in text or '\x00' in text:
        return 'it has a line break in it, so it cannot be one labelled line'
    if len(text.encode('utf-8')) > MAX_SENTENCE_BYTES:
        return 'it is longer than %d bytes, too long for one room' % MAX_SENTENCE_BYTES
    return ''


def shelf_rows(corpus: dict) -> tuple:
    """(rows, books). One row per sentence of every readable authority; one book per authority."""
    rows, books = [], []
    for section, record in corpus.items():
        book = {'section': section, 'status': 'UNREADABLE', 'doc_title': '', 'date': '', 'sentences': 0, 'why': ''}
        if isinstance(record, dict):
            book['status'] = record['status'] if isinstance(record.get('status'), str) else 'UNKNOWN'
            book['doc_title'] = record['doc_title'] if isinstance(record.get('doc_title'), str) else ''
            book['date'] = record['date'] if isinstance(record.get('date'), str) else ''
        sentences = record.get('sentences') if isinstance(record, dict) else None
        if not LABEL.match(section):
            book['why'] = 'its id cannot be used as a label'
        elif not isinstance(sentences, list):
            book['why'] = 'it is not a record with a list of sentences'
        books.append(book)
        if book['why']:
            continue
        book['sentences'] = len(sentences)
        for number, text in enumerate(sentences, 1):
            rows.append({'id': sid(section, number), 'section': section, 'n': number, 'text': text if isinstance(text, str) else '',
                         'status': book['status'], 'why': unusable(text)})
    return rows, books


def shelf_text(corpus: dict) -> str:
    rows, _books = shelf_rows(corpus)
    return ''.join(line(row['id'], row['text']) for row in rows if not row['why'])


def good_law_text(corpus: dict, store: object) -> str:
    """The GOOD_LAW sentences, each pasted from the shelf store by its id."""
    pieces = store_pieces(store)
    rows, _books = shelf_rows(corpus)
    return ''.join(line(row['id'], pieces[row['id']]) for row in rows if not row['why'] and row['status'] == 'GOOD_LAW')


def excluded(corpus: dict) -> dict:
    rows, books = shelf_rows(corpus)
    out_books = [dict(book, why=book['why'] or 'its status is %s, not GOOD_LAW' % book['status'])
                 for book in books if book['why'] or book['status'] != 'GOOD_LAW']
    gone = {book['section'] for book in out_books}
    sentences = [{'id': row['id'], 'status': row['status'], 'why': row['why']} for row in rows if row['why'] and row['section'] not in gone]
    return {'authorities': out_books, 'sentences': sentences,
            'counts': {'authorities': len(books), 'authorities_excluded': len(out_books), 'sentences_unusable': len(sentences)}}


def doc_line(book: dict) -> str:
    title = squash(book['doc_title']) or '(untitled)'
    if len(title) > 240:
        title = title[:240] + ' ...'
    return '%s (dated %s)' % (title, book['date'] if ISO_DATE.match(book['date']) else 'unknown date')


def docs_text(corpus: dict) -> str:
    """One line per GOOD_LAW document that has a usable sentence: DOC:<id>: <title> (dated <date>)."""
    rows, books = shelf_rows(corpus)
    live = {row['section'] for row in rows if not row['why'] and row['status'] == 'GOOD_LAW'}
    return ''.join(line('DOC:' + book['section'], doc_line(book)) for book in books if book['section'] in live)


def shelf_gate(corpus: object, shelf: str, good: str, left_out: object, docs: str) -> dict:
    """Every sentence of the starter is on the GOOD_LAW shelf word for word, or excluded with a reason; and
    nothing is on a shelf that the starter does not hold. Written apart from the code that made the shelves."""
    wrong = []
    on_shelf, on_good = dict(labelled(shelf)), dict(labelled(good))
    out_books = {book.get('section'): book for book in (left_out or {}).get('authorities', []) if isinstance(book, dict)}
    out_sentences = {row.get('id'): row for row in (left_out or {}).get('sentences', []) if isinstance(row, dict)}
    seen_good, seen_shelf, total = set(), set(), 0
    for section, record in (corpus if isinstance(corpus, dict) else {}).items():
        sentences = record.get('sentences') if isinstance(record, dict) else None
        if not isinstance(sentences, list):
            if not (out_books.get(section) or {}).get('why'):
                wrong.append('%s cannot be read and is not listed as excluded' % section)
            continue
        good_law = record.get('status') == 'GOOD_LAW'
        if not good_law and not (out_books.get(section) or {}).get('why'):
            wrong.append('%s is not GOOD_LAW and is not listed as excluded' % section)
        if good_law and section in out_books and LABEL.match(section):
            wrong.append('%s is GOOD_LAW and is listed as excluded' % section)
        for number, text in enumerate(sentences, 1):
            total += 1
            label = '%s:S%d' % (section, number)
            if label in on_shelf:
                seen_shelf.add(label)
                if on_shelf[label] != text:
                    wrong.append('%s on the shelf is not the sentence of the starter file' % label)
            if label in on_good:
                seen_good.add(label)
                if not good_law:
                    wrong.append('%s is on the GOOD_LAW shelf and its authority is not GOOD_LAW' % label)
                if on_good[label] != text:
                    wrong.append('%s on the GOOD_LAW shelf is not the sentence of the starter file' % label)
            elif good_law and section not in out_books and not (out_sentences.get(label) or {}).get('why'):
                wrong.append('%s is neither on the GOOD_LAW shelf nor excluded with a reason' % label)
    wrong += ['%s is on the GOOD_LAW shelf and not in the starter file' % label for label in on_good if label not in seen_good]
    wrong += ['%s is on the shelf and not in the starter file' % label for label in on_shelf if label not in seen_shelf]
    doc_ids = {label[4:] for label, _text in labelled(docs) if label.startswith('DOC:')}
    good_docs = {label.rsplit(':S', 1)[0] for label in on_good}
    wrong += ['document line and GOOD_LAW shelf disagree about %s' % name for name in sorted(doc_ids ^ good_docs)]
    return {'ok': not wrong, 'wrong': wrong, 'sentences_in_starter': total, 'on_good_law_shelf': len(on_good),
            'on_shelf': len(on_shelf), 'authorities_excluded': len(out_books), 'sentences_unusable': len(out_sentences)}


# ---- quest B: search terms ------------------------------------------------------------------------------------

def nth(items: list, number: int) -> object:
    return items[number - 1] if 1 <= number <= len(items) else None


def question_slot(number: int, questions_store: object) -> str:
    item = nth(list(store_pieces(questions_store).items()), number)
    return 'Question: %s\n' % item[1] if item else empty(NO_TERMS)


def terms_check(number: int, questions: list, answer: object) -> dict:
    """1 to 10 non-empty terms, none longer than 6 words. An empty slot has no terms and is not asked."""
    item = nth(questions, number)
    if item is None:
        return {'ok': True, 'asked': False, 'qid': '', 'terms': [], 'wrong': []}
    terms = answer.get('terms') if isinstance(answer, dict) else None
    wrong, clean = [], []
    if not isinstance(terms, list):
        wrong.append('the answer has no list of terms')
        terms = []
    if not 1 <= len(terms) <= MAX_TERMS:
        wrong.append('there are %d terms; there must be 1 to %d' % (len(terms), MAX_TERMS))
    for term in terms:
        if not isinstance(term, str) or not term.strip():
            wrong.append('a term is empty or is not text')
            continue
        if len(term.split()) > MAX_TERM_WORDS:
            wrong.append('the term %r is longer than %d words' % (squash(term)[:60], MAX_TERM_WORDS))
        clean.append(term.strip())
    return {'ok': not wrong, 'asked': True, 'qid': item['qid'], 'terms': clean, 'wrong': wrong,
            'extra_keys': sorted(key for key in answer if key != 'terms') if isinstance(answer, dict) else []}


def collect_terms(questions: list, checks: list) -> dict:
    """His out/terms.json: {qid: [terms]}."""
    out = {}
    for number, item in enumerate(questions, 1):
        check = nth(checks, number)
        out[item['qid']] = list(check.get('terms', [])) if isinstance(check, dict) else []
    return out


def _words(text: str) -> list:
    return re.findall(r"\w+(?:[.:'-]\w+)*", text.casefold())


def _same_word(mine: str, theirs: str) -> bool:
    """The same word, or two words with the same first five letters when at least one of them has six or more
    ("terminate" and "termination"; "month" and "monthly"; not "fee" and "feed")."""
    return mine == theirs or (max(len(mine), len(theirs)) >= STEM_FROM and min(len(mine), len(theirs)) >= STEM_LETTERS
                              and mine[:STEM_LETTERS] == theirs[:STEM_LETTERS])


def term_hits(term: str, text: str) -> str:
    """'exact': the whole term, as words, is in the sentence (letter case and spacing do not matter). 'stem': not
    that, but each word of the term matches a word of the sentence, the same word or by its stem. '' when neither.
    Do not fail what a script can fix: a clerk who writes "terminate" means "termination" too."""
    words = term.split()
    if not words:
        return ''
    if re.search(r'(?<!\w)' + r'\s+'.join(re.escape(word) for word in words) + r'(?!\w)', text, re.I) is not None:
        return 'exact'
    mine, theirs = _words(term), _words(text)
    return 'stem' if mine and all(any(_same_word(word, other) for other in theirs) for word in mine) else ''


def content_words(question: str) -> list:
    """The question's own words that carry its subject: short common words are left out."""
    return list(dict.fromkeys(word for word in _words(question) if len(word) >= 3 and word not in STOP_WORDS))


def search(number: int, questions: list, terms: object, good_store: object, corpus: object = None) -> dict:
    """Search never drops: EVERY GOOD_LAW sentence is a candidate for every question, ranked. First the sentences a
    term matches (most terms first), then by how many of the question's own content words they share, then the
    sentences next to one of those, then the sentences of a LATER-dated document that names the document of a
    sentence ranked above (an amending notice rides in with what it amends), then the rest in shelf order. The
    terms only rank. What does not fit in the slots is named `not_asked`."""
    item = nth(questions, number)
    if item is None:
        return {'qid': '', 'ranked': [], 'asked': [], 'not_asked': [], 'unmatched_terms': [], 'candidates': 0, 'content_words': []}
    mine = [term for term in (terms or {}).get(item['qid'], []) if isinstance(term, str)]
    pieces = store_pieces(good_store)
    order = {label: position for position, label in enumerate(pieces)}
    kinds = {label: {term: term_hits(term, text) for term in mine} for label, text in pieces.items()}
    hits = {label: [term for term in mine if kinds[label][term]] for label in pieces}
    content = content_words(item['question'])
    shared = {label: [word for word in content if any(_same_word(word, other) for other in _words(text))] for label, text in pieces.items()}
    ranked, placed = [], set()

    def place(labels: list, why: str) -> None:
        for label in labels:
            if label not in placed:
                placed.add(label)
                ranked.append({'id': label, 'terms': hits[label], 'by_stem': [term for term in hits[label] if kinds[label][term] == 'stem'],
                               'shared_words': shared[label], 'why': why})

    place(sorted((label for label in pieces if hits[label]), key=lambda label: (-len(hits[label]), -len(shared[label]), order[label])), 'matched a term')
    place(sorted((label for label in pieces if shared[label]), key=lambda label: (-len(shared[label]), order[label])), 'shares words with the question')
    near = set()
    for label in placed:
        section, n = split_sid(label)
        near.update(other for other in (sid(section, n - 1), sid(section, n + 1)) if other in pieces)
    place(sorted(near, key=order.get), 'next to a match')
    _rows, books = shelf_rows(corpus if isinstance(corpus, dict) else {})
    book = {entry['section']: entry for entry in books}
    by_doc: dict = {}
    for label in pieces:
        by_doc.setdefault(split_sid(label)[0], []).append(label)
    above = [section for section in by_doc if any(split_sid(label)[0] == section for label in placed)]
    riders = []
    for later, labels in by_doc.items():
        for earlier in above:
            if later == earlier or earlier not in book or later not in book:
                continue
            first, second = book[earlier]['date'], book[later]['date']
            if (ISO_DATE.match(first) and ISO_DATE.match(second) and second > first
                    and any(names_it(pieces[label], designators(earlier, book[earlier]['doc_title'])) for label in labels)):
                riders += labels
                break
    place(riders, 'a later document that names a document ranked above')
    place(list(pieces), 'the rest of the shelf')
    return {'qid': item['qid'], 'ranked': ranked, 'asked': [row['id'] for row in ranked[:REAL_CANDS]],
            'not_asked': [row['id'] for row in ranked[REAL_CANDS:]],
            'unmatched_terms': [term for term in mine if not any(term in found for found in hits.values())],
            'candidates': len(ranked), 'content_words': content}


# ---- quest C: pick sentences -----------------------------------------------------------------------------------

MEANING_ONLY = 'For meaning only, do not judge these:\n'


def cand_kit(question: str, doc: str, label: str, pieces: dict) -> str:
    """One question and the ONE sentence to judge, with its document's title and date; then, under their own
    heading, the sentence before it and the sentence after it in the same document, for meaning only (his room 3
    card: "with neighbor sentences (S_i-1, S_i+1)"). A neighbour that would make the kit too big is left out,
    the one after first."""
    section, n = split_sid(label)
    base = 'Question: %s\nDocument: %s\nSentence to judge: %s\n' % (question, doc, pieces[label])
    near = [(marker, pieces[other]) for marker, other in (('Sentence before it: ', sid(section, n - 1)), ('Sentence after it: ', sid(section, n + 1)))
            if other in pieces]
    for keep in (near, near[:1], near[1:]):
        kit = base + (MEANING_ONLY + ''.join('%s%s\n' % row for row in keep) if keep else '')
        if len(kit.encode('utf-8')) <= BUDGET:
            return kit
    return base


def make_draw(seed: int) -> dict:
    """What this run plants, drawn from the seed: how many of the six script plants (0 to 6) and which; for each
    question's reserved pick slot nothing, a fault or a clean item, and which; the same for the reserved pair slot
    and the reserved enough kit. Zero plants is a real outcome, so no room can expect one."""
    rng = random.Random(seed)
    chosen = sorted(rng.sample(range(len(SCRIPT_PLANTS)), rng.randint(0, len(SCRIPT_PLANTS))))
    picks = []
    for _question in range(QUESTIONS):
        kind, item = rng.choice(('none', 'fault', 'clean')), rng.randrange(6)
        picks.append({'kind': kind, 'item': item % (len(PICK_FAULTS) if kind == 'fault' else len(PICK_CLEAN))})
    return {'seed': seed, 'script_plants': [SCRIPT_PLANTS[index] for index in chosen], 'picks': picks,
            'pair': {'kind': rng.choice(('none', 'fault', 'clean'))}, 'enough': {'kind': rng.choice(('none', 'yes', 'forbid', 'part', 'no'))},
            'missing': {'kind': rng.choice(('none', 'fault', 'clean'))}}


def plant_cand_kit(question: str, plant: dict) -> str:
    """The reserved pick slot: nothing, an off-subject sentence under the real question, or a made-up question with
    a sentence that plainly answers it. The same shape as a real kit."""
    if plant.get('kind') == 'fault':
        return 'Question: %s\nDocument: %s\nSentence to judge: %s\n' % ((question,) + PICK_FAULTS[plant['item']])
    if plant.get('kind') == 'clean':
        return 'Question: %s\nDocument: %s\nSentence to judge: %s\n' % PICK_CLEAN[plant['item']]
    return empty(NO_SENTENCE)


def plant_cand_pool(question: str) -> set:
    """Every text the reserved pick slot of this question may hold."""
    return ({empty(NO_SENTENCE)} | {plant_cand_kit(question, {'kind': 'fault', 'item': item}) for item in range(len(PICK_FAULTS))}
            | {plant_cand_kit(question, {'kind': 'clean', 'item': item}) for item in range(len(PICK_CLEAN))})


def plant_pair_kit(plant: dict) -> str:
    return {'fault': PLANT_PAIR_KIT, 'clean': PLANT_PAIR_CLEAN}.get(plant.get('kind'), empty(NO_PAIR))


def plant_enough_kit(plant: dict) -> str:
    return PLANT_ENOUGH.get(plant.get('kind'), empty(NO_ENOUGH))


def cand_slot(slot: int, found: object, questions_store: object, good_store: object, docs_store: object, plant: object = None) -> str:
    if slot == CANDS:   # the reserved slot: the room cannot tell a planted item from a real candidate; the collector takes it out
        return plant_cand_kit(store_pieces(questions_store)[found['qid']], plant or {}) if (found or {}).get('qid') else empty(NO_SENTENCE)
    label = nth((found or {}).get('asked', []), slot)
    if not label:
        return empty(NO_SENTENCE)
    return cand_kit(store_pieces(questions_store)[found['qid']], store_pieces(docs_store)['DOC:' + split_sid(label)[0]], label, store_pieces(good_store))


def kits_quoted(kits: list, good_store: object, questions_store: object = None, docs_store: object = None) -> dict:
    """Everything the kits paste, as quotes: sentences (id-bound where the kit shows the id), questions, documents."""
    sentences, questions, documents = [], [], []
    for kit in kits:
        if is_empty(kit):
            continue
        sentences += bound(id_lines(kit))
        for marker in ('Sentence to judge: ', 'Sentence before it: ', 'Marked sentence: ', 'Sentence after it: ', 'Quote: ', CTX_BEFORE, CTX_AFTER):
            sentences += by_text(after(marker, kit), good_store)
        questions += after('Question: ', kit)
        for marker in ('Document: ', 'Earlier document: ', 'Later document: '):
            documents += after(marker, kit)
    out = {'sentences': bound([(pick['id'], pick['text']) for pick in sentences]), 'kits': len(kits),
           'empty_slots': sum(1 for kit in kits if is_empty(kit))}
    if questions_store is not None:
        out['questions'] = by_text(questions, questions_store)
    if docs_store is not None:
        out['documents'] = by_text(documents, docs_store)
    return out


def collect_picks(found: object, answers: list) -> dict:
    """What the rooms of one question said, by sentence id. The picks are the sentences answered answers-it or
    answers-part, and which of the two is recorded; the rest are kept as looked at and set aside, with their label.
    The last slot held the planted sentence: its answer is taken out here and never reaches a pick."""
    asked = list((found or {}).get('asked', []))
    rows, unreadable = [], []
    for slot, label in enumerate(asked, 1):
        fit = said(nth(answers, slot), 'fit', PICK_LABELS)
        if not fit:
            unreadable.append(label)
        rows.append({'id': label, 'fit': fit or 'unreadable'})
    counts = {name: sum(1 for row in rows if row['fit'] == name) for name in PICK_LABELS + ('unreadable',)}
    plant_said = said(nth(answers, CANDS), 'fit', PICK_LABELS)
    return {'qid': (found or {}).get('qid', ''), 'picked': [{'id': row['id']} for row in rows if row['fit'] in PICKED],
            'answers_it': [row['id'] for row in rows if row['fit'] == 'answers-it'],
            'answers_part': [row['id'] for row in rows if row['fit'] == 'answers-part'],
            'set_aside': [row for row in rows if row['fit'] not in PICKED],
            'said': rows, 'asked': len(asked), 'counts': counts, 'not_asked': list((found or {}).get('not_asked', [])),
            'unreadable': unreadable, 'empty_slots': REAL_CANDS - len(asked),
            'plant': {'said': plant_said or said(nth(answers, CANDS), 'fit', ('no-sentence',)) or 'unreadable'}}


def set_aside(per_question: list, good_store: object) -> dict:
    """Every candidate that was asked and not picked, per question, with its label; each sentence pasted from the
    store by its id, so the reader sees what was looked at and set aside."""
    pieces = store_pieces(good_store)
    by_question, pairs = {}, []
    for mine in per_question:
        if not (mine or {}).get('qid'):
            continue
        rows = [{'id': row['id'], 'fit': row['fit']} for row in mine.get('set_aside', [])]
        by_question[mine['qid']] = rows
        pairs += [(row['id'], pieces[row['id']]) for row in rows]
    return {'sentences': bound(pairs), 'by_question': by_question, 'count': sum(len(rows) for rows in by_question.values())}


def his_picks(questions: list, per_question: list) -> dict:
    """His out/picks.json: {qid: [[section, sentence number], ...]}."""
    out = {}
    for number, item in enumerate(questions, 1):
        mine = nth(per_question, number) or {}
        out[item['qid']] = [list(split_sid(label)) for label in pick_ids(mine.get('picked'))]
    return out


def pick_doubts(searches: list, per_question: list) -> dict:
    """A "no" on a sentence that matched two or more terms is listed for the reader; so is a "no" on a sentence
    that is a candidate only because it stands next to a match. Nothing is acted on. Also carries, per question, the terms that matched nothing and what was not asked."""
    doubts, unmatched, not_asked, counts, stems = [], {}, [], {}, {}
    for found, mine in zip(searches, per_question):
        qid = (found or {}).get('qid')
        if not qid:
            continue
        hits = {row['id']: row['terms'] for row in found.get('ranked', [])}
        why = {row['id']: row['why'] for row in found.get('ranked', [])}
        picked = set(pick_ids((mine or {}).get('picked')))
        for row in (mine or {}).get('said', []):
            if row['fit'] in PICKED:
                continue
            if len(hits.get(row['id'], [])) >= 2:
                doubts.append({'qid': qid, 'id': row['id'], 'said': row['fit'], 'why': 'it matched %d of the terms' % len(hits[row['id']]),
                               'terms': hits[row['id']]})
            elif why.get(row['id']) == 'next to a match' and not hits.get(row['id']):
                doubts.append({'qid': qid, 'id': row['id'], 'said': row['fit'], 'terms': [],
                               'why': 'it is a candidate only because it stands next to a match (it matched no term itself)'})
        unmatched[qid] = list(found.get('unmatched_terms', []))
        stems[qid] = [{'id': row['id'], 'term': term} for row in found.get('ranked', []) for term in row.get('by_stem', [])]
        not_asked += [{'qid': qid, 'id': label} for label in found.get('not_asked', [])]
        counts[qid] = {'candidates': found.get('candidates', 0), 'asked': (mine or {}).get('asked', 0), 'picked': len(picked),
                       'unreadable': len((mine or {}).get('unreadable', []))}
    return {'doubts': doubts, 'unmatched_terms': unmatched, 'not_asked': not_asked, 'per_question': counts, 'stem_matches': stems,
            'labels': {mine['qid']: {item['id']: item['fit'] for item in mine.get('said', [])} for mine in per_question if (mine or {}).get('qid')},
            'plants': [((mine or {}).get('plant') or {}).get('said', '') for mine in per_question]}


# ---- quest D: replaced by a later document? --------------------------------------------------------------------

def designators(section: str, title: str) -> list:
    """How a later document may name this one: its id, the head of its title, 'Rule 3', '25-04'."""
    head = re.split(r':| \(| \[', title, maxsplit=1)[0].strip()
    names = [section] + ([head] if len(head) >= 8 else [])
    names += re.findall(r'[A-Za-z]+ \d[\w.-]*\Z', head)
    names += re.findall(r'\d+(?:[-./]\d+)+', section + ' ' + title)
    return list(dict.fromkeys(name for name in names if name))


def names_it(text: str, names: list) -> bool:
    return any(re.search(r'(?<![A-Za-z0-9])' + re.escape(name) + r'(?![A-Za-z0-9])', text, re.I) for name in names)


def pair_kit(pair: dict, pieces: dict, docs: dict) -> str:
    """The marked sentence with its neighbours, then the shown sentences of the later document with their ids."""
    rows = ['Earlier document: ' + docs['DOC:' + split_sid(pair['marked'])[0]]]
    if pair.get('neighbours') and pair.get('before'):
        rows.append('Sentence before it: ' + pieces[pair['before']])
    rows.append('Marked sentence: ' + pieces[pair['marked']])
    if pair.get('neighbours') and pair.get('after'):
        rows.append('Sentence after it: ' + pieces[pair['after']])
    rows.append('Later document: ' + docs['DOC:' + pair['later']])
    rows += ['[%s] %s' % (label, pieces[label]) for label in pair['shown']]
    rows.append('You can point at: ' + ', '.join(pair['shown']))
    return '\n'.join(rows) + '\n'


def kit_store(kit: str, what: str) -> str:
    """The pieces a room can point at in its kit: the '[id] sentence' lines, cut out of the kit itself."""
    pieces = id_lines(kit)
    if is_empty(kit) or not pieces:
        return make_store(kit, [('NONE', kit.split('\n', 1)[0])], what)
    return make_store(kit, pieces, what)


def _size(kit: str) -> int:
    return len(kit.encode('utf-8')) + len(kit_store(kit, 'a kit').encode('utf-8'))


def find_pairs(picks: object, terms: object, good_store: object, corpus: dict) -> dict:
    """Each picked sentence against each LATER-dated GOOD_LAW document that names its document or shares its
    terms. What cannot be asked (no date, too big, past the slots) is named."""
    pieces = store_pieces(good_store)
    order = {label: position for position, label in enumerate(pieces)}
    _rows, books = shelf_rows(corpus)
    book = {item['section']: item for item in books}
    docs = {'DOC:' + item['section']: doc_line(item) for item in books}
    by_doc: dict = {}
    for label in pieces:
        by_doc.setdefault(split_sid(label)[0], []).append(label)
    asked_for: dict = {}
    for qid, items in (picks or {}).items():
        for label in pair_list(items):
            if label in pieces:
                asked_for.setdefault(label, []).append(qid)
    found, undated, too_big = [], [], []
    for marked in sorted(asked_for, key=order.get):
        section, n = split_sid(marked)
        names = designators(section, book[section]['doc_title'])
        my_terms = [term for qid in asked_for[marked] for term in (terms or {}).get(qid, [])
                    if isinstance(term, str) and term_hits(term, pieces[marked])]
        for later in by_doc:
            if later == section:
                continue
            naming = [label for label in by_doc[later] if names_it(pieces[label], names)]
            sharing = [label for label in by_doc[later] if any(term_hits(term, pieces[label]) for term in my_terms)]
            if not naming and not sharing:
                continue
            mine, theirs = book[section]['date'], book[later]['date']
            if not ISO_DATE.match(mine) or not ISO_DATE.match(theirs):
                undated.append({'marked': marked, 'later': later, 'why': 'a date is missing, so earlier and later cannot be told'})
                continue
            if theirs <= mine:
                continue
            pair = {'marked': marked, 'later': later, 'questions': asked_for[marked], 'names': names,
                    'why': (['it names the earlier document'] if naming else []) + (['it shares search terms'] if sharing else []),
                    'before': sid(section, n - 1) if sid(section, n - 1) in pieces else '',
                    'after': sid(section, n + 1) if sid(section, n + 1) in pieces else '', 'neighbours': True, 'shown': [], 'not_shown': []}
            follow = {sid(later, split_sid(label)[1] + 1) for label in naming + sharing}
            rank = sorted(by_doc[later], key=lambda label: (-(2 * (label in naming) + (label in sharing)), label not in follow, order[label]))

            def fitting(neighbours: bool) -> list:
                kept = []
                for label in rank:
                    trial = dict(pair, neighbours=neighbours, shown=sorted(kept + [label], key=order.get))
                    if _size(pair_kit(trial, pieces, docs)) <= BUDGET:
                        kept.append(label)
                return kept

            kept = fitting(True)
            if len(kept) < len(rank) and (pair['before'] or pair['after']):
                without = fitting(False)   # the later document matters more than the neighbours of the marked sentence
                if len(without) > len(kept):
                    kept, pair['neighbours'] = without, False
            pair['shown'] = sorted(kept, key=order.get)
            pair['not_shown'] = [label for label in by_doc[later] if label not in kept]
            if not kept:
                too_big.append({'marked': marked, 'later': later, 'why': 'the two do not fit in one room'})
                continue
            found.append(pair)
    for number, pair in enumerate(found, 1):
        pair['n'] = number
    return {'pairs': found[:REAL_PAIRS], 'not_asked': [{'marked': pair['marked'], 'later': pair['later']} for pair in found[REAL_PAIRS:]],
            'undated': undated, 'too_big': too_big, 'count': len(found), 'picked_sentences': len(asked_for)}


def pair_slot(number: int, pairs: object, good_store: object, docs_store: object, plant: object = None) -> str:
    if number == PAIRS:   # the reserved slot
        return plant_pair_kit(plant or {})
    pair = nth((pairs or {}).get('pairs', []), number)
    if pair is None:
        return empty(NO_PAIR)
    return pair_kit(pair, store_pieces(good_store), store_pieces(docs_store))


def collect_replaced(pairs: object, answers: list) -> dict:
    """What each pair room said. A `replaced` keeps the later sentences it pointed at (replaced_by). The last slot
    held the planted pair: its answer is taken out here and never reaches a row."""
    rows, unreadable = [], []
    for pair in (pairs or {}).get('pairs', []):
        answer = nth(answers, pair['n'])
        label = said(answer, 'replaced', REPLACED_LABELS)
        by = [piece for piece in pick_ids(answer.get('by')) if piece in pair['shown']] if label == 'replaced' else []
        if not label or (label == 'replaced' and not by):
            unreadable.append(pair['n'])
            label = 'unreadable'
        rows.append({'n': pair['n'], 'marked': pair['marked'], 'later': pair['later'], 'questions': pair['questions'],
                     'answer': label, 'replaced_by': by})
    counts = {name: sum(1 for row in rows if row['answer'] == name) for name in REPLACED_LABELS + ('unreadable',)}
    pointed = list(dict.fromkeys(piece for row in rows for piece in row['replaced_by']))
    plant_said = said(nth(answers, PAIRS), 'replaced', REPLACED_LABELS)
    return {'rows': rows, 'by': [{'id': piece} for piece in pointed], 'counts': counts, 'asked': len(rows), 'unreadable': unreadable,
            'cannot_tell': [{'marked': row['marked'], 'later': row['later'], 'questions': row['questions']} for row in rows if row['answer'] == 'cannot-tell'],
            'not_asked': list((pairs or {}).get('not_asked', [])), 'undated': list((pairs or {}).get('undated', [])),
            'too_big': list((pairs or {}).get('too_big', [])), 'empty_slots': REAL_PAIRS - len(rows),
            'plant': {'said': plant_said or said(nth(answers, PAIRS), 'replaced', ('no-pair',)) or 'unreadable'}}


def his_replaced(questions: list, picks: object, rows: object) -> dict:
    """His out/replaced.json: per question, its picked sentences that a pair room answered `replaced`."""
    dead = list(dict.fromkeys(row['marked'] for row in (rows or {}).get('rows', []) if row['answer'] == 'replaced'))
    out = {}
    for item in questions:
        mine = set(pair_list((picks or {}).get(item['qid'])))
        out[item['qid']] = [list(split_sid(label)) for label in dead if label in mine]
    return out


def replaced_doubts(pairs: object, rows: object, good_store: object) -> dict:
    """A later sentence that says amended / superseded / repealed and names the document, on a pair answered
    still-in-force, is listed. Nothing is acted on."""
    pieces = store_pieces(good_store)
    answer = {row['n']: row['answer'] for row in (rows or {}).get('rows', [])}
    doubts = []
    for pair in (pairs or {}).get('pairs', []):
        if answer.get(pair['n']) != 'still-in-force':
            continue
        for label in pair['shown'] + pair['not_shown']:
            text = pieces.get(label, '')
            if SUPERSEDE_RE.search(text) and names_it(text, pair['names']):
                doubts.append({'marked': pair['marked'], 'later': pair['later'], 'sentence': label, 'questions': pair['questions'],
                               'shown_to_the_room': label in pair['shown'],
                               'why': 'the later sentence names the earlier document and says it is changed; the room said still-in-force'})
    return {'doubts': doubts, 'count': len(doubts)}


def replaced_gate(pairs: object, rows: object, replaced: object, picks: object) -> dict:
    """Every asked pair has exactly one answer; a `replaced` points inside its own kit; his file is exactly the
    picked sentences answered `replaced`. Written apart from the collectors."""
    wrong = []
    listed = {pair['n']: pair for pair in (pairs or {}).get('pairs', [])}
    answered = {}
    for row in (rows or {}).get('rows', []):
        if row['n'] in answered:
            wrong.append('pair %d is answered twice' % row['n'])
        answered[row['n']] = row
    for number, pair in listed.items():
        row = answered.get(number)
        if row is None:
            wrong.append('pair %d has no answer' % number)
        elif row['answer'] not in REPLACED_LABELS:
            wrong.append('pair %d has an answer that is not one of the three' % number)
        elif row['marked'] != pair['marked'] or row['later'] != pair['later']:
            wrong.append('pair %d is not the pair that was asked' % number)
        elif row['answer'] == 'replaced' and (not row['replaced_by'] or not set(row['replaced_by']) <= set(pair['shown'])):
            wrong.append('pair %d says replaced and does not point at a sentence of its later document' % number)
    wrong += ['an answer is given for pair %d, which was not asked' % number for number in answered if number not in listed]
    dead = {row['marked'] for row in answered.values() if row['answer'] == 'replaced'}
    for qid, items in (picks or {}).items():
        want = {label for label in pair_list(items) if label in dead}
        have = set(pair_list((replaced or {}).get(qid)))
        if want != have or len(have) != len((replaced or {}).get(qid, [])):
            wrong.append('out/replaced.json for %s is not its picked sentences that were answered replaced' % qid)
    if set((replaced or {}).keys()) != set((picks or {}).keys()):
        wrong.append('out/replaced.json does not have exactly the questions')
    said_ = [row['answer'] for row in answered.values()]
    return {'ok': not wrong, 'wrong': wrong, 'pairs_asked': len(listed), 'replaced': said_.count('replaced'),
            'still_in_force': said_.count('still-in-force'), 'cannot_tell': said_.count('cannot-tell')}


# ---- quest E: do the surviving sentences state the answer? -----------------------------------------------------

def survivors(qid: str, picks: object, replaced: object, pieces: dict) -> dict:
    """The picked sentences of a question that are still in force, and which of them can be cited (his guard
    refuses a quote of fewer than five words). Kept in pick order, which is search order."""
    picked = [label for label in pair_list((picks or {}).get(qid)) if label in pieces]
    dead = set(pair_list((replaced or {}).get(qid)))
    alive = [label for label in picked if label not in dead]
    short = [label for label in alive if len(pieces[label].split()) < MIN_QUOTE_WORDS]
    return {'picked': picked, 'replaced': [label for label in picked if label in dead], 'too_short': short,
            'citable': [label for label in alive if label not in short]}


def context_rows(label: str, pieces: dict, hide: set) -> list:
    """The sentence before and the sentence after `label` in its document, unless they are listed themselves or
    are marked replaced."""
    section, n = split_sid(label)
    return [(marker, pieces[other]) for marker, other in ((CTX_BEFORE, sid(section, n - 1)), (CTX_AFTER, sid(section, n + 1)))
            if other in pieces and other not in hide]


def sentence_kit(question: str, labels: list, pieces: dict, verb: str, context: object = (), hide: object = ()) -> str:
    """A question, then citable sentences with their ids. Under a sentence named in `context` stand the sentences
    around it, for meaning only: they have no id and cannot be pointed at or cited."""
    hidden = set(hide) | set(labels)
    body = ''
    for label in labels:
        body += '[%s] %s\n' % (label, pieces[label])
        if label in context:
            body += ''.join('%s%s\n' % row for row in context_rows(label, pieces, hidden))
    return 'Question: %s\n%s%s' % (question, body, 'You can %s: %s\n' % (verb, ', '.join(labels)) if verb else '')


def with_context(question: str, labels: list, pieces: dict, verb: str, hide: object = ()) -> tuple:
    """(kit, the sentences left without their context). Context is added in rank order while the kit and its store
    stay under the budget, so the lowest-ranked sentences lose theirs first."""
    kept = []
    for label in labels:
        if _size(sentence_kit(question, labels, pieces, verb, kept + [label], hide)) <= BUDGET:
            kept.append(label)
    hidden = set(hide) | set(labels)
    return sentence_kit(question, labels, pieces, verb, kept, hide), [label for label in labels if label not in kept and context_rows(label, pieces, hidden)]


def enough_parts(number: int, questions_store: object, picks: object, replaced: object, good_store: object) -> dict:
    """What the room of question `number` is shown, and what it is not: the one place both the kit and the collector ask."""
    item = nth(list(store_pieces(questions_store).items()), number)
    if item is None:
        return {'qid': '', 'kit': empty(NO_ENOUGH), 'shown': [], 'not_shown': [], 'picked': [], 'replaced': [], 'too_short': [], 'context_left_out': []}
    pieces = store_pieces(good_store)
    left = survivors(item[0], picks, replaced, pieces)
    shown = []
    for label in left['citable']:
        if _size(sentence_kit(item[1], shown + [label], pieces, 'point at')) <= BUDGET:
            shown.append(label)
    kit, bare = with_context(item[1], shown, pieces, 'point at', left['replaced']) if shown else (empty(NO_ENOUGH), [])
    return {'qid': item[0], 'kit': kit, 'shown': shown, 'not_shown': [label for label in left['citable'] if label not in shown],
            'picked': left['picked'], 'replaced': left['replaced'], 'too_short': left['too_short'], 'context_left_out': bare}


def collect_enough(questions_store: object, picks: object, replaced: object, good_store: object, doubts: object, kits: list, answers: list) -> dict:
    """YES or NO per question, who said it and why. A question with nothing to show is answered NO by the script.
    A room that finds only PART of what is asked stated is a NO with that reason, and the part's sentences are kept."""
    rows = []
    for number, (qid, _text) in enumerate(store_pieces(questions_store).items(), 1):
        parts = enough_parts(number, questions_store, picks, replaced, good_store)
        kit, answer = nth(kits, number) or '', nth(answers, number)
        row = {'qid': qid, 'enough': 'NO', 'by': 'script', 'said': '', 'why': '', 'stated_by': [], 'part_stated_by': [], 'shown': parts['shown'],
               'not_shown': parts['not_shown'], 'picked': parts['picked'], 'replaced': parts['replaced'], 'too_short': parts['too_short'],
               'context_left_out': parts['context_left_out']}
        if kit != parts['kit']:
            raise ValueError('the kit of question %d is not the kit its inputs give' % number)
        if is_empty(kit):
            counts = ((doubts or {}).get('per_question') or {}).get(qid, {})
            if not counts.get('candidates'):
                row['why'] = 'no candidate: the shelf has no sentence to ask about'
            elif not parts['picked']:
                row['why'] = 'nothing picked: no candidate sentence states what the question asks for'
            elif len(parts['replaced']) == len(parts['picked']):
                row['why'] = 'all replaced: every picked sentence is replaced by a later document'
            elif parts['too_short'] and not parts['not_shown']:
                row['why'] = 'the only sentences in force are too short to cite (under %d words)' % MIN_QUOTE_WORDS
            else:
                row['why'] = 'no sentence in force fits in one room'
        else:
            row['by'] = 'room'
            word = row['said'] = said(answer, 'enough', ENOUGH_LABELS)
            pointed = [label for label in pick_ids(answer.get('stated_by')) if label in parts['shown']] if word in ('states-all', 'states-part') else []
            if word in ('states-all', 'states-part') and not pointed:
                raise ValueError('question %d is answered %s without pointing at a sentence of its kit' % (number, word))
            if word == 'states-all':
                row.update(enough='YES', stated_by=pointed, why='the room pointed at the sentences that state the answer')
            elif word == 'states-part':
                row.update(part_stated_by=pointed, why='only part is stated: the sentences in force state one of the things asked, not all of it')
            elif word == 'states-nothing':
                row['why'] = 'not enough: the sentences in force do not state the answer'
            else:
                raise ValueError('question %d has no YES, PART or NO' % number)
        rows.append(row)
    pointed = list(dict.fromkeys(label for row in rows for label in row['stated_by'] + row['part_stated_by']))
    return {'rows': rows, 'stated_by': [{'id': label} for label in pointed],
            'counts': {'YES': sum(1 for row in rows if row['enough'] == 'YES'), 'NO': sum(1 for row in rows if row['enough'] == 'NO'),
                       'only_part': sum(1 for row in rows if row['part_stated_by']), 'answered_by_script': sum(1 for row in rows if row['by'] == 'script')}}


# ---- quest F: the grounded answer -----------------------------------------------------------------------------

def miss_kit(number: int, questions_store: object, enough: object, good_store: object) -> str:
    """For the room that says what is missing: the question and the sentences the enough room found to state only
    part of it, each with the sentences around it. Asked only after states-part; otherwise EMPTY-SLOT."""
    item = nth(list(store_pieces(questions_store).items()), number)
    row = next((row for row in (enough or {}).get('rows', []) if item and row['qid'] == item[0]), None)
    if row is None or row.get('said') != 'states-part' or not row.get('part_stated_by'):
        return empty(NO_MISSING)
    return with_context(item[1], row['part_stated_by'], store_pieces(good_store), '', row['replaced'])[0]


def plant_miss_kit(plant: dict) -> str:
    return PLANT_MISSING.get(plant.get('kind'), empty(NO_MISSING))


def goes_on(row: object, missing: object) -> list:
    """The sentences that go to the second reading: those a states-all pointed at, or those a states-part pointed at
    when the room about what is missing said it is only a condition named in the question."""
    if not isinstance(row, dict):
        return []
    if row['enough'] == 'YES':
        return row['stated_by']
    if row.get('said') == 'states-part' and said(missing, 'missing', MISS_LABELS) == 'only-a-condition':
        return row['part_stated_by']
    return []


def read_kit(number: int, questions_store: object, enough: object, good_store: object, missing: object = None) -> str:
    """For the second reading: the question and the sentences that would carry the answer, each with the sentences around it."""
    item = nth(list(store_pieces(questions_store).items()), number)
    row = next((row for row in (enough or {}).get('rows', []) if item and row['qid'] == item[0]), None)
    labels = goes_on(row, missing)
    if not labels:
        return empty(NO_READING)
    return with_context(item[1], labels, store_pieces(good_store), '', row['replaced'])[0]


def how_found(found: object) -> tuple:
    """(was it found by itself, how it became a candidate), from its row of the search. "By itself": the sentence's
    own words are matched by a search term or share a content word with the question; not its neighbours, not its title."""
    found = found if isinstance(found, dict) else {}
    if found.get('terms'):
        return True, 'matched the search term%s %s' % ('s' if len(found['terms']) > 1 else '', ', '.join('"%s"' % term for term in found['terms']))
    if found.get('shared_words'):
        return True, "shares the question's words: %s" % ', '.join(found['shared_words'])
    return False, {'next to a match': 'it stands next to a match', 'a later document that names a document ranked above': 'it is in a later document that names a ranked one',
                   'the rest of the shelf': 'shelf order'}.get(found.get('why'), 'unknown')


def collect_reading(enough: object, answers: list, searches: object = None, picks_doubts: object = None, missing: object = None) -> dict:
    """The YES-or-NO rows after everything that can change them, before any claim is written.
    1. What is missing: when the enough room said states-part, another room said what is missing. If it is only a
       condition named in the question, the one thing asked is stated and the question becomes answerable; a second
       thing asked, or cannot tell, leaves it withheld as only part.
    2. The script rule, built from the shelf and the question: an answer must rest on at least one sentence the
       search found BY ITSELF. If none of the pointed sentences was, the answer is withheld whatever the rooms said.
    3. The second reading: a YES stands only when it says the pointed sentences are about what the question asks.
    A withheld row becomes NO with the reason; the sentences and what the rooms said are kept to be shown."""
    final = json.loads(json.dumps(enough if isinstance(enough, dict) else {'rows': []}))
    for number, row in enumerate(final.get('rows', []), 1):
        ranked = {found['id']: found for found in (nth(searches or [], number) or {}).get('ranked', [])}
        fits = ((picks_doubts or {}).get('labels') or {}).get(row['qid'], {})
        row['reading'], row['withheld'], row['found'], row['missing'], row['condition_judged'] = '', [], [], '', False
        row['pick_labels'] = {label: fits.get(label, '') for label in row.get('picked', [])}
        if row.get('said') == 'states-part':
            word = said(nth(missing or [], number), 'missing', MISS_LABELS)
            if missing is not None and not word:
                raise ValueError('question %d was answered states-part and no room said what is missing' % number)
            row['missing'] = word
            if word == 'only-a-condition':
                row.update(enough='YES', stated_by=row['part_stated_by'], part_stated_by=[], condition_judged=True,
                           why='the sentences state the one thing asked; a second room judged that what they leave out is only a condition named in the question')
        for label in row['stated_by'] + row['part_stated_by']:
            alone, how = how_found(ranked.get(label))
            row['found'].append({'id': label, 'by_itself': alone, 'how': how})
        if row['enough'] != 'YES':
            continue
        word = said(nth(answers, number), 'reading', READ_LABELS)
        if not word:
            raise ValueError('question %d is answerable and has no second reading' % number)
        row['reading'] = word
        told = {'pick rooms': {label: fits.get(label, '') for label in row['stated_by']}, 'enough room': row.get('said') or 'states-all', 'second reading': word}
        if searches is not None and not any(found['by_itself'] for found in row['found']):
            row.update(enough='NO', by='script rule', withheld=row['stated_by'], stated_by=[], why=WITHHELD_NOT_FOUND, rooms_said=told)
        elif word != 'about-it':
            row.update(enough='NO', by='second reading', withheld=row['stated_by'], stated_by=[], rooms_said=told,
                       why=('a second reading says the cited sentences are about something else' if word == 'about-something-else'
                            else 'a second reading could not tell whether the cited sentences are about what is asked'))
    rows = final.get('rows', [])
    pointed = list(dict.fromkeys(label for row in rows for label in row['stated_by'] + row['part_stated_by'] + row['withheld']))
    final['stated_by'] = [{'id': label} for label in pointed]
    final['counts'] = {'YES': sum(1 for row in rows if row['enough'] == 'YES'), 'NO': sum(1 for row in rows if row['enough'] == 'NO'),
                       'only_part': sum(1 for row in rows if row['part_stated_by']), 'withheld': sum(1 for row in rows if row['withheld']),
                       'withheld_by_the_script_rule': sum(1 for row in rows if row['by'] == 'script rule'),
                       'answerable_after_a_condition_was_judged': sum(1 for row in rows if row['condition_judged'] and row['enough'] == 'YES'),
                       'answered_by_script': sum(1 for row in rows if row['by'] == 'script')}
    return final


def claim_kit(number: int, questions_store: object, enough: object, good_store: object) -> str:
    """The question and the sentences its YES pointed at, each with the sentences around it for meaning. A NO
    question: the script answers NOT_ANSWERED."""
    item = nth(list(store_pieces(questions_store).items()), number)
    row = next((row for row in (enough or {}).get('rows', []) if item and row['qid'] == item[0]), None)
    if row is None or row['enough'] != 'YES':
        return empty(NO_CLAIM)
    return with_context(item[1], row['stated_by'], store_pieces(good_store), 'cite', row['replaced'])[0]


# a full sentence, as a script can count it: at least six words and a word that carries a verb
MIN_CLAIM_WORDS = 6
VERB_WORDS = frozenset(
    'is are was were be been being am has have had do does did must may might shall should will would can could cannot need needs '
    'requires require permits permit allows allow provides provide states state prohibits prohibit forbids forbid applies apply owes owe pays pay '
    'costs cost means mean becomes become remains remain sets set gives give takes take establishes establish stays stay rises rise falls fall '
    'ends end begins begin starts start runs run lasts last holds hold keeps keep makes make lets let'.split())


def full_sentence(claim: str) -> bool:
    """Does the claim hold a sentence a reader can act on: at least six words, one of them a verb? A verb here is
    a word of VERB_WORDS (to be, to have, to do, the modals, and common verbs of rules), or a word of five or more
    letters ending in -ed or -ing. "10 days written notice" is a fragment; so is "35 minutes"."""
    clean = re.sub(r"\[[^\]]+\]", " ", claim)
    for part in re.split(r'(?<=[.!?])\s+(?=[A-Z])', clean):
        words = [word.casefold() for word in re.findall(r"[A-Za-z0-9$][\w$.:'-]*", part)]
        if len(words) >= MIN_CLAIM_WORDS and any(word.strip('.') in VERB_WORDS or (len(word) >= 5 and word.strip('.').endswith(('ed', 'ing'))) for word in words):
            return True
    return False


def claim_check(kit: str, raw: str) -> dict:
    """Every [id] is a sentence of its kit; at least one reference; every figure and every denial of the claim
    traces to the referenced quotes (his two patterns). A line break in the claim is tidied, not failed."""
    claim = squash(tidy(raw))
    if is_empty(kit):
        wrong = [] if claim == NO_CLAIM else ['there was no question to answer and something else than NOT_ANSWERED was written']
        return {'ok': not wrong, 'wrong': wrong, 'status': 'NOT_ANSWERED', 'claim': '', 'refs': []}
    quotes = dict(id_lines(kit))
    wrong = []
    if not claim or claim == NO_CLAIM:
        wrong.append('declined: the sentences were found to state the answer and no claim was written')
    marks = re.findall(r'\[([^\[\]]*)\]', claim)
    refs = list(dict.fromkeys(mark for mark in marks if mark in quotes))
    wrong += ['it cites [%s], which is not a sentence of its kit' % mark[:80] for mark in dict.fromkeys(marks) if mark not in quotes]
    if not refs and claim and claim != NO_CLAIM:
        wrong.append('it has no reference to a sentence of its kit')
    clean = re.sub(r"\[[^\]]+\]", "", claim)
    joined = ' '.join(quotes[label] for label in refs)
    for figure in dict.fromkeys(FIG_RE.findall(clean)):
        if figure not in joined:
            wrong.append('the figure %r is not in the quotes it references' % figure)
    if NEG_RE.search(clean) and not NEG_RE.search(joined):
        wrong.append('it denies something and no quote it references has a denial')
    if claim and claim != NO_CLAIM and not full_sentence(claim):
        wrong.append('it is a fragment: no sentence of at least %d words with a verb, saying who must or may do what' % MIN_CLAIM_WORDS)
    return {'ok': not wrong, 'wrong': wrong, 'status': 'ANSWERED', 'claim': claim, 'refs': refs}


def his_answers(questions: list, enough: object, checks: list, good_store: object, corpus: dict) -> dict:
    """His out/answers.json. Each quote is PASTED from the store by the id the claim references."""
    pieces = store_pieces(good_store)
    out = {}
    for number, item in enumerate(questions, 1):
        check = nth(checks, number) or {}
        if (enough or {}).get(item['qid']) != 'YES':
            out[item['qid']] = {'status': 'NOT_ANSWERED', 'claim': '', 'citations': []}
            continue
        if check.get('ok') is not True or check.get('status') != 'ANSWERED' or not check.get('refs'):
            raise ValueError('question %s is answered YES and has no checked claim' % item['qid'])
        cites = []
        for label in check['refs']:
            section, n = split_sid(label)
            title = corpus[section].get('doc_title')
            cites.append({'section': section, 'doc_title': title if isinstance(title, str) else '', 'sent_idx': n, 'quote': pieces[label]})
        out[item['qid']] = {'status': 'ANSWERED', 'claim': check['claim'], 'citations': cites}
    return out


def answers_quoted(answers: object) -> dict:
    """Every quote of out/answers.json with the id its citation names, so a real id with another sentence's text
    is refused by the lock."""
    pairs = []
    for item in (answers or {}).values():
        for cite in item.get('citations', []) if isinstance(item, dict) else []:
            pairs.append((sid(str(cite.get('section')), cite.get('sent_idx') if type(cite.get('sent_idx')) is int else 0), cite.get('quote')))
    return {'quotes': bound(pairs), 'answered': sum(1 for item in (answers or {}).values() if isinstance(item, dict) and item.get('status') == 'ANSWERED')}


def adds_kit(number: int, questions: list, answers: object, good_store: object = None, replaced: object = None) -> str:
    """For the second look: the claim without its references, then the quotes it rests on, each with the sentences
    around it for meaning."""
    item = nth(questions, number)
    mine = (answers or {}).get(item['qid']) if item else None
    if not mine or mine.get('status') != 'ANSWERED':
        return empty(NO_ADDS)
    pieces = store_pieces(good_store) if good_store else {}
    cited = [sid(cite['section'], cite['sent_idx']) for cite in mine['citations']]
    hidden = set(cited) | set(pair_list((replaced or {}).get(item['qid'])))
    body = ''
    for label, cite in zip(cited, mine['citations']):
        body += 'Quote: %s\n' % cite['quote'] + (''.join('%s%s\n' % row for row in context_rows(label, pieces, hidden)) if label in pieces else '')
    return 'Claim: %s\n%s' % (squash(re.sub(r'\s*\[[^\]]+\]', '', mine['claim'])), body)


def collect_adds(questions: list, answers: list) -> dict:
    marks = {item['qid']: said(nth(answers, number), 'adds', ('yes', 'no', 'no-claim')) or 'unreadable' for number, item in enumerate(questions, 1)}
    return {'marks': marks, 'says_more_than_the_quotes': [qid for qid, mark in marks.items() if mark == 'yes'],
            'counts': {name: sum(1 for mark in marks.values() if mark == name) for name in ('yes', 'no', 'no-claim', 'unreadable')}}


# ---- his guards, run unmodified --------------------------------------------------------------------------------

def guard_source(name: str) -> bytes:
    digest, packed = GUARDS[name]
    source = zlib.decompress(base64.b64decode(packed))
    if hashlib.sha256(source).hexdigest() != digest:
        raise ValueError('the embedded copy of %s is not the file it claims to be' % name)
    return source


class _ServedPath:
    """Stands in for pathlib.Path inside a guard: it can read the texts it was handed and nothing else."""

    def __init__(self, files: dict, name: object):
        self._files, self._name = files, str(name).replace('\\', '/')

    def is_file(self) -> bool:
        return self._name in self._files

    def read_text(self, *_rest, **_more) -> str:
        if self._name not in self._files:
            raise FileNotFoundError(self._name)
        return self._files[self._name]


# what a run with a key from the level's own results does and does not show; his PASS line is kept as he prints it
LEVEL_KEY_NOTES = {
    'guard_04_enough.py': 'Key from the level, not a sealed key: his YES-or-NO form check ran; his comparison held the collected file to what '
                          'each room itself wrote. It does not compare with a right answer.',
    'guard_05_answer.py': 'Key from the level, not a sealed key: nine of his ten conditions ran, with answerable and replaced as the level '
                          'found them. His tenth condition, "expected values are in the claim", compares with an answer key and belongs to a benchmark test.'}


def run_guard(name: str, files: dict, key: str) -> dict:
    """Run one embedded guard on `files` ({his path: text}). The guard's own code is not changed: its `import
    pathlib` is answered with the stand-in, it has no open(), and what it prints or exits with is kept."""
    record = {'guard': name, 'sha256': GUARDS[name][0], 'key': key, 'ran': 'no', 'passed': False, 'said': ''}
    try:
        code = compile(guard_source(name), name, 'exec')
    except (ValueError, SyntaxError) as error:
        record['said'] = 'refused: %s' % error
        return record
    printed = io.StringIO()

    class _Pathlib:
        @staticmethod
        def Path(*parts):
            return _ServedPath(files, '/'.join(str(part) for part in parts))

    class _Sys:
        @staticmethod
        def exit(status=None):
            raise SystemExit(status)

    handed = {'json': json, 're': re, 'pathlib': _Pathlib, 'sys': _Sys}

    def only_these(module, *_rest, **_more):
        if module not in handed:
            raise ImportError('a guard may not import ' + str(module))
        return handed[module]

    def no_open(*_rest, **_more):
        raise PermissionError('a guard reads only the files it is handed')

    safe = dict(vars(builtins))
    safe.update(__import__=only_these, open=no_open, print=lambda *parts, **_more: printed.write(' '.join(str(part) for part in parts) + '\n'))
    record['ran'] = 'yes'
    try:
        exec(code, {'__name__': '__main__', '__builtins__': safe})
        record['passed'] = True
    except SystemExit as stop:
        record['passed'] = stop.code in (None, 0)
        if not record['passed']:
            printed.write(str(stop.code))
    except AssertionError as error:
        printed.write(str(error) or 'an assertion of the guard failed')
    except Exception as error:   # the guard could not read what it was given: a refusal, not a crash of the level
        printed.write('%s: %s' % (type(error).__name__, str(error)[:300]))
    record['said'] = printed.getvalue().strip()[:600]
    if key == 'from-the-level':
        record['note'] = LEVEL_KEY_NOTES.get(name, '')
    return record


def not_run(name: str, why: str) -> dict:
    return {'guard': name, 'sha256': GUARDS[name][0], 'key': 'none', 'ran': 'no', 'passed': False, 'said': why}


NO_KEY = 'no answer key in this run: a key exists only for a test shelf, and this comparison is a benchmark test'


def sealed(key_file: object) -> tuple:
    """(is there a sealed key, its text in his file's form)."""
    if not isinstance(key_file, dict) or key_file.get('sealed_key') != 'sealed':
        return False, ''
    return True, his(key_file.get('key'))


def level_key_enough(questions: list, answers: list, readings: object = None, searches: object = None) -> dict:
    """A key for guard_04 from the rooms' own answers and the search, read here and not by the collectors: a
    question is answerable when its enough room wrote YES, its second reading wrote about-it, and at least one
    sentence the YES pointed at was found by itself. So the guard's form check runs on every run, and its comparison
    proves the collected file carries the rooms' answers and the script rule."""
    rows = []
    for number, item in enumerate(questions, 1):
        answer = nth(answers, number)
        word = answer.get('enough') if isinstance(answer, dict) else None
        # states-part reaches a second reading only when the room about what is missing said only-a-condition (the read kit is empty otherwise)
        yes = isinstance(word, str) and word.strip().casefold() in ('states-all', 'states-part')
        if readings is not None:
            second = nth(readings, number)
            second = second.get('reading') if isinstance(second, dict) else None
            yes = yes and isinstance(second, str) and second.strip().casefold() == 'about-it'
        if searches is not None and yes:
            ranked = {found.get('id'): found for found in (nth(searches, number) or {}).get('ranked', [])}
            yes = any((ranked.get(label) or {}).get('terms') or (ranked.get(label) or {}).get('shared_words') for label in pick_ids(answer.get('stated_by')))
        rows.append({'qid': item['qid'], 'answerable': bool(yes)})
    return {'from': 'the level', 'questions': rows}


def level_key_answer(questions: list, enough: object, replaced: object) -> dict:
    """A key for guard_05 from the level's earlier results: answerable is what quest E found, replaced is what
    quest D found, and no expected values (nobody knows them without a sealed key). Nine of its ten conditions."""
    return {'from': 'the level', 'questions': [
        {'qid': item['qid'], 'answerable': (enough or {}).get(item['qid']) == 'YES',
         'replaced': [list(pair) for pair in (replaced or {}).get(item['qid'], [])], 'expected_values': []} for item in questions]}


def collect_guards(records: list, key_file: object) -> dict:
    """Two lists. Gates: his guards run on what the shelf itself shows (they stop the level on their own rooms).
    Benchmark tests: his guards run against an answer key, which exists only for a test shelf; a refusal is
    reported as "benchmark test failed" and stops nothing. Without a key there are no tests, and that is the
    normal case."""
    has_key, _text = sealed(key_file)
    rows = [record if isinstance(record, dict) else {'guard': '?', 'key': 'none', 'ran': 'no', 'passed': False, 'said': 'no result was read'} for record in records]
    gates = [row for row in rows if row.get('key') != 'sealed' and row.get('ran') == 'yes']
    tests = [row for row in rows if row.get('key') == 'sealed' and row.get('ran') == 'yes']
    return {'sealed_key': 'sealed' if has_key else 'none', 'gates': gates, 'benchmark_tests': tests,
            'gates_passed': len(gates) == 4 and all(row.get('passed') is True for row in gates),
            'benchmark_failures': ['benchmark test failed: %s: %s' % (row.get('guard'), row.get('said')) for row in tests if row.get('passed') is not True]}


# ---- planted faults: part of the real work, in every run ---------------------------------------------------------

def quotes_hold(answers: object, pieces: dict) -> list:
    """What the quote lock holds, as a script can ask it: every citation names a sentence of the GOOD_LAW shelf
    and its quote is that sentence, byte for byte."""
    wrong = []
    for qid, item in (answers or {}).items():
        for cite in item.get('citations', []) if isinstance(item, dict) else []:
            label = sid(str(cite.get('section')), cite.get('sent_idx') if type(cite.get('sent_idx')) is int else 0)
            if label not in pieces:
                wrong.append('%s cites %s, which is not a sentence of the GOOD_LAW shelf' % (qid, label))
            elif pieces[label] != cite.get('quote'):
                wrong.append('%s: the quote of %s is not the stored sentence' % (qid, label))
    return wrong


def check_answers(answers: dict, questions: list, enough: object, replaced: object, corpus_text: str, pieces: dict, kits: list) -> list:
    """The checks an answers file must pass, run on any copy of it: the quote check, the claim check of each
    answered question, and his guard 05 with the key from the level's own results. [(who refused, what it said)]."""
    refused = [('quote check', text) for text in quotes_hold(answers, pieces)]
    for number, item in enumerate(questions, 1):
        mine = answers.get(item['qid']) or {}
        if mine.get('status') == 'ANSWERED':
            verdict = claim_check(nth(kits, number) or '', mine.get('claim', ''))
            refused += [('claim check', '%s: %s' % (item['qid'], text)) for text in verdict['wrong']]
    record = run_guard('guard_05_answer.py', {'in/corpus_indexed.json': corpus_text, 'out/answers.json': his(answers),
                                              'sealed_eval/key.json': his(level_key_answer(questions, enough, replaced))}, 'from-the-level')
    if record['passed'] is not True:
        refused.append(('guard_05_answer.py', record['said']))
    return refused


def gate_check(answers: object, questions: list, enough: object, replaced: object, corpus_text: str, good_store: object, kits: list,
               picks_doubts: object, rep_rows: object, draw: object, enough_plant: object = None, miss_plant: object = None) -> dict:
    """Plant what this run's draw says and see what the gates did with it. Script plants go into a COPY of the
    answers (the real file is only read). The pick rooms, the pair room and one enough room each judged a reserved
    slot in this same run; a collector took the pick and pair answers back out. A fault should be caught; a clean
    item should pass, and turning it down is a false alarm. Report only. Also one script mark: an answered question
    whose cited sentences, with the sentences around them, share no word with the question."""
    corpus = load(corpus_text) or {}
    pieces = store_pieces(good_store)
    answers = answers if isinstance(answers, dict) else {}
    draw = draw if isinstance(draw, dict) else {}
    plants, skipped = [], []
    baseline = check_answers(answers, questions, enough, replaced, corpus_text, pieces, kits)
    answered = [item['qid'] for item in questions if (answers.get(item['qid']) or {}).get('status') == 'ANSWERED' and answers[item['qid']].get('citations')]

    def row(name: str, where: str, room: str, kind: str, right: bool, said_: str, by: object = ()) -> None:
        verdict = ('caught' if right else 'MISSED') if kind == 'fault' else ('clean item passed' if right else 'FALSE ALARM')
        plants.append({'plant': name, 'where': where, 'room': room, 'kind': kind, 'right': right, 'caught_by': list(by), 'said': said_,
                       'line': '%s: %s, in %s%s' % (verdict, name, where, ' (by %s)' % ', '.join(by) if by else ' (%s said %s)' % (room, said_))})

    def plant(name: str, qid: str, change) -> None:
        copy = json.loads(json.dumps(answers))
        change(copy[qid])
        new = [found for found in check_answers(copy, questions, enough, replaced, corpus_text, pieces, kits) if found not in baseline]
        by = list(dict.fromkeys(who for who, _text in new))
        row(name, 'a copy of the answer to ' + qid, 'G_gate_check', 'fault', bool(new), '; '.join(text for _who, text in new)[:300] or 'nothing refused it', by or ['no check'])
        if not new:
            plants[-1]['caught_by'] = []

    def words_changed(mine: dict) -> None:
        words = mine['citations'][0]['quote'].split(' ')
        words[len(words) // 2] = words[len(words) // 2][::-1] + 'x'
        mine['citations'][0]['quote'] = ' '.join(words)

    names = SCRIPT_PLANTS
    chosen = [name for name in names if name in (draw.get('script_plants') or [])]
    first = answered[0] if answered else ''
    outside = next(((section, record) for section, record in corpus.items() if isinstance(record, dict) and record.get('status') != 'GOOD_LAW'
                    and isinstance(record.get('sentences'), list) and record['sentences'] and isinstance(record['sentences'][0], str)), None)
    dead = next(((qid, pair) for qid in answered for pair in (replaced or {}).get(qid, [])), None)
    plain = next((qid for qid in answered if not NEG_RE.search(' '.join(cite['quote'] for cite in answers[qid]['citations']))), None)
    for name in chosen:
        if not answered:
            skipped.append({'plant': name, 'why': 'no question was answered, so there is no answer to plant it in'})
        elif name == names[0]:
            plant(name, first, words_changed)
        elif name == names[1] and outside:
            plant(name, first, lambda mine: mine['citations'][0].update(section=outside[0], sent_idx=1, quote=outside[1]['sentences'][0]))
        elif name == names[1]:
            skipped.append({'plant': name, 'why': 'this shelf has no excluded authority'})
        elif name == names[2] and dead:
            plant(name, dead[0], lambda mine: mine['citations'][0].update(section=dead[1][0], sent_idx=dead[1][1], quote=pieces[sid(*dead[1])]))
        elif name == names[2]:
            skipped.append({'plant': name, 'why': 'no answered question has a sentence marked replaced'})
        elif name == names[3]:
            plant(name, first, lambda mine: mine['citations'][0].update(sent_idx=len(corpus[mine['citations'][0]['section']]['sentences']) + 1))
        elif name == names[4]:
            plant(name, first, lambda mine: mine.update(claim='987654 ' + mine['claim']))
        elif name == names[5] and plain:
            plant(name, plain, lambda mine: mine.update(claim='Not otherwise: ' + mine['claim']))
        else:
            skipped.append({'plant': name, 'why': 'every answer rests on a quote that already has a denial'})
    told = list((picks_doubts or {}).get('plants') or [])
    for number, item in enumerate(questions, 1):
        kind = (nth(draw.get('picks') or [], number) or {}).get('kind', 'none')
        word, room = nth(told, number) or 'unreadable', 'C_pick_%d_%02d' % (number, CANDS)
        if kind == 'fault':
            row('a planted sentence about another subject, among the candidates', 'the pick rooms of ' + item['qid'], room, 'fault',
                word in ('same-subject-only', 'unrelated'), word)
        elif kind == 'clean':
            row('a planted question with a sentence that plainly answers it', 'the reserved pick slot of ' + item['qid'], room, 'clean', word in PICKED, word)
    word, kind, room = ((rep_rows or {}).get('plant') or {}).get('said', 'unreadable'), (draw.get('pair') or {}).get('kind', 'none'), 'D_replaced_%02d' % PAIRS
    if kind == 'fault':
        row('a planted pair whose later text says the marked sentence is replaced', 'the reserved pair slot', room, 'fault', word == 'replaced', word)
    elif kind == 'clean':
        row('a planted pair whose later text leaves the marked sentence in force', 'the reserved pair slot', room, 'clean', word == 'still-in-force', word)
    kind, word = (draw.get('enough') or {}).get('kind', 'none'), said(enough_plant, 'enough', ENOUGH_LABELS) or 'unreadable'
    if kind == 'yes':
        row('a planted question whose sentences state all of it', 'the reserved enough kit', 'E_enough_plant', 'clean', word == 'states-all', word)
    elif kind == 'forbid':
        row('a planted yes-or-no question whose sentence forbids the thing (so it is fully stated)', 'the reserved enough kit', 'E_enough_plant', 'clean',
            word == 'states-all', word)
    elif kind in ('part', 'no'):
        row('a planted question whose sentences state %s' % ('only part of it' if kind == 'part' else 'nothing of it'), 'the reserved enough kit',
            'E_enough_plant', 'fault', word == {'part': 'states-part', 'no': 'states-nothing'}[kind], word)
    kind, word = (draw.get('missing') or {}).get('kind', 'none'), said(miss_plant, 'missing', MISS_LABELS) or 'unreadable'
    if kind == 'fault':
        row('a planted two-part question with one part stated (a second thing is missing)', 'the reserved what-is-missing kit', 'E_miss_plant', 'fault',
            word == 'a-second-thing-asked', word)
    elif kind == 'clean':
        row('a planted question whose one thing is stated and whose condition stands in the meaning line', 'the reserved what-is-missing kit', 'E_miss_plant',
            'clean', word == 'only-a-condition', word)
    faults, clean = [found for found in plants if found['kind'] == 'fault'], [found for found in plants if found['kind'] == 'clean']
    caught, passed = sum(1 for found in faults if found['right']), sum(1 for found in clean if found['right'])
    line = ('Gate check: %d of %d planted faults caught' % (caught, len(faults)) if faults
            else 'Gate check: this run carried no planted faults' if clean else 'Gate check: this run carried no plants')
    marks = []
    for item in questions:
        mine = answers.get(item['qid']) or {}
        if mine.get('status') != 'ANSWERED':
            continue
        texts = []
        for cite in mine.get('citations', []):
            label = sid(str(cite.get('section')), cite.get('sent_idx') if type(cite.get('sent_idx')) is int else 0)
            texts += [str(cite.get('quote'))] + [text for _marker, text in (context_rows(label, pieces, set()) if label in pieces else [])]
        theirs = _words(' '.join(texts))
        if not any(_same_word(word, other) for word in content_words(item['question']) for other in theirs):
            marks.append(item['qid'])
    return {'line': line, 'clean_line': 'Clean planted items passed: %d of %d' % (passed, len(clean)) if clean else '',
            'planted': len(faults), 'caught': caught, 'clean_planted': len(clean), 'clean_passed': passed,
            'missed': [found['line'] for found in faults if not found['right']], 'false_alarms': [found['line'] for found in clean if not found['right']],
            'plants': plants, 'skipped': skipped, 'seed': draw.get('seed'), 'draw': draw,
            'real_answers_passed_the_same_checks': not baseline, 'report_only': True,
            'cited_sentences_share_no_word_with_the_question': marks}


# ---- quest G: the report and the receipt ----------------------------------------------------------------------

def rooms_about(row: dict, label: str) -> str:
    """What each room and each script said about one picked sentence of a question that was not answered."""
    pointed = label in row.get('stated_by', []) + row.get('part_stated_by', []) + row.get('withheld', [])
    if label in row.get('too_short', []):
        enough = 'the enough room was not shown it (under %d words, too short to cite)' % MIN_QUOTE_WORDS
    elif label in row.get('not_shown', []):
        enough = 'the enough room was not shown it (no room in the kit)'
    elif row.get('said'):
        enough = 'the enough room said %s and %s it' % (row['said'], 'pointed at' if pointed else 'did not point at')
    else:
        enough = 'the enough room was not asked'
    rule = ('the script rule withheld the answer (no pointed sentence was found by itself)' if row.get('by') == 'script rule'
            else 'the script rule passed' if row.get('reading') else 'the script rule was not reached')
    if row.get('missing'):
        enough += '; the room about what is missing said %s' % row['missing']
    return 'What was said: the pick room said %s; not replaced; %s; second reading: %s; %s.' % (
        (row.get('pick_labels') or {}).get(label) or 'unknown', enough, row.get('reading') or 'not asked', rule)


def picked_not_used(row: dict, answer: object = None) -> list:
    """The picked sentences of a question that are in force and are not quoted in its answer: each must be shown."""
    cited = {sid(str(cite.get('section')), cite.get('sent_idx') if type(cite.get('sent_idx')) is int else 0)
             for cite in ((answer or {}).get('citations') or [])}
    return [label for label in row.get('picked', []) if label not in row.get('replaced', []) and label not in cited]


def report(questions_store: object, answers: object, docs_store: object, good_store: object, picks_doubts: object, rep_doubts: object,
           rep_rows: object, enough: object, adds: object, left_out: object, intake: object, pairs: object, looked_at: object = None,
           guards: object = None, gate: object = None) -> str:
    """The answers as a page a paralegal can read: each claim, each quote pasted by id with its document, date and
    sentence number, and under it everything known to be uncertain. Ids only outside the pasted lines."""
    pieces, docs = store_pieces(good_store), store_pieces(docs_store)
    rows = {row['qid']: row for row in (enough or {}).get('rows', [])}

    def candidate_line(row: dict, label: str) -> list:
        found = next((item for item in row.get('found', []) if item['id'] == label), None)
        return ['  How it became a candidate: %s (%s)' % (found['how'], 'found by itself' if found['by_itself'] else 'NOT found by itself')] if found else []

    out = ['# Citation check: answers from the shelf only', '',
           'Every quote was pasted from the shelf by its id and held to it by fingerprint. A script wrote this page. '
           'It is a research aid, not legal advice: a person must read each quote in its document.', '', LIMIT, '']
    for qid, question in store_pieces(questions_store).items():
        mine, row = (answers or {}).get(qid, {}), rows.get(qid, {})
        out += ['## ' + qid, 'Question: ' + question, 'Status: ' + str(mine.get('status'))]
        if mine.get('status') == 'ANSWERED':
            out += ['Claim: ' + mine['claim'], 'Quotes:']
            for cite in mine['citations']:
                label = sid(cite['section'], cite['sent_idx'])
                out += ['- [%s] %s, sentence %d' % (label, docs['DOC:' + cite['section']], cite['sent_idx']), '  > ' + pieces[label]] + candidate_line(row, label)
        else:
            out.append('Why: ' + str(row.get('why') or 'unknown'))
            shown_anyway = row.get('part_stated_by') or row.get('withheld') or []
            if shown_anyway:
                out.append('The part that is stated (not an answer to the whole question):' if row.get('part_stated_by')
                           else 'The sentences a room pointed at (withheld, not an answer):')
                for label in shown_anyway:
                    section, n = split_sid(label)
                    out += ['- [%s] %s, sentence %d' % (label, docs['DOC:' + section], n), '  > ' + pieces[label]]
                if row.get('rooms_said'):
                    out.append('The rooms said: pick rooms %s; enough room %s; second reading %s.' % (
                        ', '.join('%s %s' % pair for pair in row['rooms_said']['pick rooms'].items()), row['rooms_said']['enough room'],
                        row['rooms_said']['second reading']))
        unused = picked_not_used(row, mine)
        if unused:   # a picked sentence is never silently missing: quoted in the answer, or shown here with what was said about it
            out.append('Picked, and not used as an answer:' if mine.get('status') != 'ANSWERED' else 'Picked, and not cited in this answer:')
            for label in unused:
                section, n = split_sid(label)
                out += ['- [%s] %s, sentence %d' % (label, docs['DOC:' + section], n), '  > ' + pieces[label], '  ' + rooms_about(row, label)]
        known = []
        cited = {sid(cite['section'], cite['sent_idx']) for cite in mine.get('citations', [])}
        for item in (rep_rows or {}).get('rows', []):
            if qid not in item['questions']:
                continue
            if item['answer'] == 'replaced':
                known.append('%s was picked and set aside: a room found it replaced by %s.' % (item['marked'], ', '.join(item['replaced_by'])))
            elif item['answer'] == 'cannot-tell':
                known.append('WARNING: a room could not tell whether %s is replaced by the later document %s%s.'
                             % (item['marked'], item['later'], ' It is cited above' if item['marked'] in cited else ''))
        known += ['A room said %s is still in force, but %s names its document and says it is changed. Read both.' % (item['marked'], item['sentence'])
                  for item in (rep_doubts or {}).get('doubts', []) if qid in item['questions']]
        known += ['%s was answered %s although %s.' % (item['id'], item['said'], item['why'])
                  for item in (picks_doubts or {}).get('doubts', []) if item['qid'] == qid]
        terms = ((picks_doubts or {}).get('unmatched_terms') or {}).get(qid, [])
        if terms:
            known.append('Search terms that matched no sentence of the shelf: %s.' % '; '.join(terms))
        loose = ((picks_doubts or {}).get('stem_matches') or {}).get(qid, [])
        if loose:
            known.append('Found by word stem, not by the exact term: %s.' % '; '.join('"%s" in %s' % (item['term'], item['id']) for item in loose))
        late = [item['id'] for item in (picks_doubts or {}).get('not_asked', []) if item['qid'] == qid]
        if late:
            known.append('Candidate sentences not asked about (more than %d): %s.' % (REAL_CANDS, ', '.join(late)))
        if row.get('not_shown'):
            known.append('Sentences in force that did not fit in the room that judged them: %s.' % ', '.join(row['not_shown']))
        if row.get('condition_judged') and mine.get('status') == 'ANSWERED':
            theirs = _words(' '.join(cite['quote'] for cite in mine.get('citations', [])))
            absent = [word for word in content_words(question) if not any(_same_word(word, other) for other in theirs)]
            known.append('The first room found only part of the question stated; a second room judged that what is left out is only a condition named in the '
                         'question, not a second thing asked. Check that the condition holds. Words of the question that are not in the quotes: %s.'
                         % (', '.join(absent) or 'none'))
        if row.get('context_left_out'):
            known.append('Shown to the judging room without the sentences around them (no room in the kit): %s.' % ', '.join(row['context_left_out']))
        if qid in ((gate or {}).get('cited_sentences_share_no_word_with_the_question') or []):
            known.append('The cited sentences, with the sentences around them, share no word with the question. Read them against the question.')
        if row.get('too_short'):
            known.append('Sentences in force too short to cite (under %d words): %s.' % (MIN_QUOTE_WORDS, ', '.join(row['too_short'])))
        mark = ((adds or {}).get('marks') or {}).get(qid)
        if mark == 'yes':
            known.append('Second look: a room thinks the claim says something the quotes do not. Compare them.')
        elif mark == 'unreadable':
            known.append('Second look: no readable answer.')
        out += ['Known to be uncertain:'] + (['- ' + text for text in known] or ['- nothing recorded'])
        out.append('Looked at and set aside:')
        aside = ((looked_at or {}).get('by_question') or {}).get(qid, [])
        for item in aside:
            section, n = split_sid(item['id'])
            out += ['- [%s] %s, sentence %d' % (item['id'], docs['DOC:' + section], n), '  > ' + pieces[item['id']], '  Answered: ' + item['fit']]
        out += ([] if aside else ['- nothing']) + ['']
    out.append('## Left out of every answer')
    rest = ['Authority %s is excluded: %s.' % (book['section'], book['why']) for book in (left_out or {}).get('authorities', [])]
    rest += ['Sentence %s is not on the shelf: %s.' % (row['id'], row['why']) for row in (left_out or {}).get('sentences', [])]
    rest += ['Question %s was not asked: %s.' % (row['qid'], row['why']) for row in (intake or {}).get('questions_not_asked', [])]
    rest += ['Starter file: %s.' % text for text in (intake or {}).get('problems', [])]
    rest += ['Not checked for a later change (more than %d pairs): %s against %s.' % (REAL_PAIRS, row['marked'], row['later']) for row in (pairs or {}).get('not_asked', [])]
    rest += ['Not checked for a later change: %s against %s, %s.' % (row['marked'], row['later'], row['why'])
             for row in (pairs or {}).get('undated', []) + (pairs or {}).get('too_big', [])]
    for pair in (pairs or {}).get('pairs', []):
        if pair['not_shown']:
            rest.append('The room that judged %s against %s was not shown: %s.' % (pair['marked'], pair['later'], ', '.join(pair['not_shown'])))
    out += ['- ' + text for text in rest] or ['- nothing']
    out += ['', '## Gate check', str((gate or {}).get('line', 'Gate check: not run'))] + ([gate['clean_line']] if (gate or {}).get('clean_line') else [])
    out.append('Each run draws by chance how many known faults and clean items to plant, and which (this run: seed %s). A fault should be caught; '
               'a clean item should pass. A plant never touches a real result.' % (gate or {}).get('seed'))
    out += ['- ' + found['line'] for found in (gate or {}).get('plants', [])]
    out += ['- not planted: %s (%s)' % (found['plant'], found['why']) for found in (gate or {}).get('skipped', [])]
    if (guards or {}).get('sealed_key') == 'sealed':
        out += ['', '## Benchmark tests', 'This shelf came with an answer key, as a test shelf does. Each line compares the result with that key.']
        out += ['- passed: %s: %s' % (row.get('guard'), row.get('said')) for row in guards.get('benchmark_tests', []) if row.get('passed') is True]
        out += ['- ' + text for text in guards.get('benchmark_failures', [])]
    return '\n'.join(out) + '\n'


def report_quoted(text: str, good_store: object, questions_store: object, docs_store: object) -> dict:
    """Every pasted line of the report as a quote: each '  > ' line with the id on the line above it."""
    rows = text.split('\n')
    quotes, documents = [], []
    for position, row in enumerate(rows):
        if row.startswith('  > '):
            head = re.match(r'- \[(\S+:S\d+)\] (.*), sentence \d+\Z', rows[position - 1]) if position else None
            quotes.append((head.group(1) if head else 'NO-ID-ABOVE-THE-QUOTE', row[4:]))
            if head:
                documents.append(head.group(2))
    return {'quotes': bound(quotes), 'questions': by_text(after('Question: ', text), questions_store), 'documents': by_text(documents, docs_store)}


def quotes_gate(files: dict) -> dict:
    """Counts the quotes that were read back; each was held to its store by the lock on the room that read it."""
    counts, wrong = {}, []
    for name, data in files.items():
        if not isinstance(data, dict):
            wrong.append('%s was not read' % name)
            continue
        counts[name] = sum(len(value) for value in data.values() if isinstance(value, list))
        for value in data.values():
            wrong += ['%s holds a quote that is in no store' % name for pick in (value if isinstance(value, list) else [])
                      if isinstance(pick, dict) and str(pick.get('id', '')).startswith(('NOT-IN-STORE', 'NO-ID'))]
    return {'ok': not wrong, 'wrong': wrong, 'read_back': counts, 'quotes': sum(counts.values())}


def receipt(answers: object, enough: object, picks_doubts: object, rep_doubts: object, rep_rows: object, left_out: object, intake: object,
            adds: object, guards: object, shelf_check: object, rep_check: object, quotes_check: object, report_text: str,
            looked_at: object = None, gate: object = None, good_store: object = None) -> dict:
    """Computed, never declared. Lists every known failure; `ready` is reported, not required."""
    rows = {row['qid']: row for row in (enough or {}).get('rows', [])}
    shelf = store_pieces(good_store) if good_store else {}
    per_question = [{'qid': qid, 'status': item.get('status'), 'citations': len(item.get('citations', [])),
                     'why': rows.get(qid, {}).get('why', ''), 'decided_by': rows.get(qid, {}).get('by', ''),
                     'picked_and_not_used_as_an_answer': [{'id': label, 'text': shelf.get(label, ''), 'rooms': rooms_about(rows.get(qid, {}), label)}
                                                          for label in picked_not_used(rows.get(qid, {}), item)],
                     'how_each_cited_sentence_became_a_candidate': list(rows.get(qid, {}).get('found', [])) if item.get('status') == 'ANSWERED' else []}
                    for qid, item in (answers or {}).items()]
    unmatched = {qid: terms for qid, terms in ((picks_doubts or {}).get('unmatched_terms') or {}).items() if terms}
    known = {
        'terms_that_matched_nothing': unmatched,
        'excluded_authorities': [{'section': book['section'], 'status': book['status'], 'why': book['why']} for book in (left_out or {}).get('authorities', [])],
        'unusable_sentences': list((left_out or {}).get('sentences', [])),
        'questions_not_asked': list((intake or {}).get('questions_not_asked', [])),
        'starter_problems': list((intake or {}).get('problems', [])),
        'sentences_not_asked': list((picks_doubts or {}).get('not_asked', [])),
        'pairs_not_asked': list((rep_rows or {}).get('not_asked', [])) + list((rep_rows or {}).get('undated', [])) + list((rep_rows or {}).get('too_big', [])),
        'cannot_tell': list((rep_rows or {}).get('cannot_tell', [])),
        'doubts_about_picks': list((picks_doubts or {}).get('doubts', [])),
        'doubts_about_replaced': list((rep_doubts or {}).get('doubts', [])),
        'withheld_by_a_second_reading': [{'qid': row['qid'], 'reading': row['reading'], 'sentences': row['withheld']}
                                         for row in rows.values() if row.get('withheld') and row.get('by') == 'second reading'],
        'withheld_nothing_led_to_the_sentences': [{'qid': row['qid'], 'sentences': row['withheld'], 'rooms_said': row.get('rooms_said')}
                                                  for row in rows.values() if row.get('by') == 'script rule'],
        'cited_sentences_share_no_word_with_the_question': list((gate or {}).get('cited_sentences_share_no_word_with_the_question') or []),
        'shown_without_the_sentences_around_them': [{'qid': row['qid'], 'sentences': row['context_left_out']} for row in rows.values() if row.get('context_left_out')],
        'answered_after_a_condition_was_judged': [row['qid'] for row in rows.values() if row.get('condition_judged') and row.get('enough') == 'YES'],
        'only_part_is_stated': [{'qid': row['qid'], 'part_stated_by': row['part_stated_by']} for row in rows.values() if row.get('part_stated_by')],
        'sentences_not_shown_or_too_short': [{'qid': row['qid'], 'not_shown': row['not_shown'], 'too_short': row['too_short']}
                                             for row in rows.values() if row.get('not_shown') or row.get('too_short')],
        'second_look_marks': list((adds or {}).get('says_more_than_the_quotes', [])),
    }
    count = sum(len(value) for value in known.values())
    aside_text = {pick['id']: pick['text'] for pick in (looked_at or {}).get('sentences', [])}
    gates = {'shelf': (shelf_check or {}).get('ok') is True, 'replaced': (rep_check or {}).get('ok') is True,
             'quotes': (quotes_check or {}).get('ok') is True, 'his_guards_on_the_shelf': (guards or {}).get('gates_passed') is True}
    failures = list((guards or {}).get('benchmark_failures', []))
    nothing_skipped = not (known['questions_not_asked'] or known['sentences_not_asked'] or known['pairs_not_asked'] or known['starter_problems'])
    answered = sum(1 for row in per_question if row['status'] == 'ANSWERED')
    return {'computed': True, 'auto_publish': False, 'ready': all(gates.values()) and nothing_skipped and not failures, 'gates': gates,
            'ready_means': 'every gate passed and nothing was left unasked; on a test shelf with an answer key, also that every comparison with the key passed',
            'limit_of_the_method': LIMIT,
            'gate_check': {key: (gate or {}).get(key) for key in ('line', 'clean_line', 'seed', 'draw', 'planted', 'caught', 'clean_planted', 'clean_passed',
                                                                    'missed', 'false_alarms', 'plants', 'skipped')},
            'benchmark_tests': [{'guard': row.get('guard'), 'sha256': row.get('sha256'), 'passed': row.get('passed'), 'said': row.get('said')}
                                for row in (guards or {}).get('benchmark_tests', [])],
            'benchmark_test_failures': failures,
            'questions': per_question, 'answered': answered, 'not_answered': len(per_question) - answered,
            'counts': {'picks': (picks_doubts or {}).get('per_question', {}), 'pairs': (rep_rows or {}).get('counts', {}),
                       'pairs_asked': (rep_rows or {}).get('asked', 0), 'enough': (enough or {}).get('counts', {}),
                       'second_look': (adds or {}).get('counts', {}), 'quotes_read_back': (quotes_check or {}).get('quotes', 0)},
            'known_failures': known, 'known_failure_count': count,
            'looked_at_and_set_aside': {qid: [dict(item, text=aside_text.get(item['id'], '')) for item in items]
                                        for qid, items in ((looked_at or {}).get('by_question') or {}).items()},
            'matched_by_stem': {qid: rows_ for qid, rows_ in ((picks_doubts or {}).get('stem_matches') or {}).items() if rows_},
            'sealed_key': (guards or {}).get('sealed_key', 'none'),
            'guards': [{'guard': row.get('guard'), 'sha256': row.get('sha256'), 'key': row.get('key'), 'ran': row.get('ran'),
                        'passed': row.get('passed'), 'said': row.get('said'), 'note': row.get('note', '')} for row in (guards or {}).get('gates', [])],
            'report_bytes': len(report_text.encode('utf-8')),
            'summary': '%d of %d questions answered with pasted quotes; %d known items to read; %s.%s'
                       % (answered, len(per_question), count, (gate or {}).get('line', ''),
                          ' %d benchmark test(s) failed.' % len(failures) if failures else '')}


# ---- the rooms -------------------------------------------------------------------------------------------------

STARTER = 'in/shelf.json'
DRAW = 'out/plant-draw.json'
QS, QS_MD, QS_STORE = 'out/questions.json', 'out/questions.md', 'out/questions-store.json'
CORPUS, KEY = 'out/corpus.json', 'out/sealed-key.json'
SHELF, SHELF_STORE = 'out/shelf.md', 'out/shelf-store.json'
GOOD, GOOD_STORE = 'out/good-law.md', 'out/good-law-store.json'
DOCS, DOCS_STORE = 'out/docs.md', 'out/docs-store.json'
QUOTED_FILES = (['out/good-law-quoted.json', 'out/q-slots-quoted.json'] + ['out/cands-quoted-%d.json' % q for q in range(1, QUESTIONS + 1)]
                + ['out/cands-docs-quoted-%d.json' % q for q in range(1, QUESTIONS + 1)]
                + ['out/pairs-quoted.json', 'out/enough-kits-quoted.json', 'out/claim-kits-quoted.json', 'out/answers-quoted.json',
                   'out/adds-kits-quoted.json', 'out/report-quoted.json'])
GUARD_FILES = ['out/guard-01.json', 'out/guard-02.json', 'out/guard-03.json', 'out/guard-04.json', 'out/guard-04-level.json',
               'out/guard-05-level.json', 'out/guard-05.json']


def run(station: str, root) -> str:
    """What the room with this station id writes, read from the files under `root` (in/..., out/...)."""
    root = Path(root)
    station = station or ''

    def text(path: str) -> str:
        return (root / path).read_bytes().decode('utf-8')

    def data(path: str) -> object:
        return load(text(path))

    def each(pattern: str, count: int, read=None) -> list:
        return [(read or data)(pattern % number) for number in range(1, count + 1)]

    def number_of(pattern: str):
        found = re.fullmatch(pattern, station)
        return tuple(int(part) for part in found.groups()) if found else None

    if station == 'law-split-questions':
        questions, _corpus, _key, _problems = read_starter((root / STARTER).read_bytes())
        return his(sort_questions(questions)[0])
    if station == 'law-split-shelf':
        return his(read_starter((root / STARTER).read_bytes())[1])
    if station == 'law-split-key':
        key = read_starter((root / STARTER).read_bytes())[2]
        return dump({'sealed_key': 'none' if key is None else 'sealed', 'key': key})
    if station == 'law-intake':
        questions, corpus, _key, problems = read_starter((root / STARTER).read_bytes())
        asked, left = sort_questions(questions)
        return dump({'questions_asked': [item['qid'] for item in asked], 'questions_not_asked': left, 'problems': problems,
                     'questions_in_starter': len(questions), 'authorities_in_starter': len(corpus)})
    if station == 'law-questions-lines':
        return ''.join(line(item['qid'], item['question']) for item in data(QS))
    if station == 'law-questions-store':
        return make_store(text(QS_MD), labelled(text(QS_MD)), 'the questions')
    if station == 'law-shelf':
        return shelf_text(data(CORPUS))
    if station == 'law-shelf-store':
        return make_store(text(SHELF), labelled(text(SHELF)), 'the shelf')
    if station == 'law-good-law':
        return good_law_text(data(CORPUS), data(SHELF_STORE))
    if station == 'law-good-law-store':
        return make_store(text(GOOD), labelled(text(GOOD)), 'the GOOD_LAW shelf')
    if station == 'law-good-law-quoted':
        return dump({'sentences': bound(labelled(text(GOOD)))})
    if station == 'law-excluded':
        return dump(excluded(data(CORPUS)))
    if station == 'law-docs':
        return docs_text(data(CORPUS))
    if station == 'law-docs-store':
        return make_store(text(DOCS), labelled(text(DOCS)), 'the document lines')
    if station == 'law-shelf-gate':
        return dump(shelf_gate(data(CORPUS), text(SHELF), text(GOOD), data('out/excluded.json'), text(DOCS)))

    found = number_of(r'law-q-slot-(\d)')
    if found:
        return question_slot(found[0], data(QS_STORE))
    if station == 'law-q-slots-quoted':
        return dump({'questions': by_text([row for kit in each('out/q-%d.md', QUESTIONS, text) for row in after('Question: ', kit)], data(QS_STORE))})
    found = number_of(r'law-terms-check-(\d)')
    if found:
        return dump(terms_check(found[0], data(QS), data('out/terms-%d.json' % found[0])))
    if station == 'law-terms':
        return his(collect_terms(data(QS), each('out/terms-check-%d.json', QUESTIONS)))
    if station == 'law-guard-01':
        return dump(run_guard('guard_01_terms.py', {'in/questions.json': text(QS), 'out/terms.json': text('out/terms.json')}, 'none'))
    found = number_of(r'law-search-(\d)')
    if found:
        return dump(search(found[0], data(QS), data('out/terms.json'), data(GOOD_STORE), data(CORPUS)))

    found = number_of(r'law-cand-(\d)-(\d\d)')
    if found:
        return cand_slot(found[1], data('out/search-%d.json' % found[0]), data(QS_STORE), data(GOOD_STORE), data(DOCS_STORE),
                         nth((data(DRAW) or {}).get('picks') or [], found[0]))
    found = number_of(r'law-cands-quoted-(\d)')
    if found:
        kits = [text('out/cand-%d-%02d.md' % (found[0], slot)) for slot in range(1, CANDS + 1)]
        asked = dict(labelled(text(QS_MD)))
        mine = nth(list(asked.values()), found[0])
        return dump(dict(kits_quoted(kits[:REAL_CANDS], data(GOOD_STORE), data(QS_STORE)),
                         plant_ok=kits[-1] in (plant_cand_pool(mine) if mine else {empty(NO_SENTENCE)})))
    found = number_of(r'law-cands-docs-quoted-(\d)')
    if found:
        kits = [text('out/cand-%d-%02d.md' % (found[0], slot)) for slot in range(1, CANDS + 1)]
        return dump({'documents': by_text([row for kit in kits[:REAL_CANDS] for row in after('Document: ', kit)], data(DOCS_STORE))})
    found = number_of(r'law-picks-(\d)')
    if found:
        return dump(collect_picks(data('out/search-%d.json' % found[0]), [data('out/pick-%d-%02d.json' % (found[0], slot)) for slot in range(1, CANDS + 1)]))
    if station == 'law-picks':
        return his(his_picks(data(QS), each('out/picks-%d.json', QUESTIONS)))
    if station == 'law-guard-02':
        return dump(run_guard('guard_02_picks.py', {'in/corpus_indexed.json': text(CORPUS), 'out/picks.json': text('out/picks.json')}, 'none'))
    if station == 'law-set-aside':
        return dump(set_aside(each('out/picks-%d.json', QUESTIONS), data(GOOD_STORE)))
    if station == 'law-pick-doubts':
        return dump(pick_doubts(each('out/search-%d.json', QUESTIONS), each('out/picks-%d.json', QUESTIONS)))

    if station == 'law-pairs':
        return dump(find_pairs(data('out/picks.json'), data('out/terms.json'), data(GOOD_STORE), data(CORPUS)))
    found = number_of(r'law-pair-slot-(\d\d)')
    if found:
        return pair_slot(found[0], data('out/pairs.json'), data(GOOD_STORE), data(DOCS_STORE), (data(DRAW) or {}).get('pair'))
    found = number_of(r'law-pair-store-(\d\d)')
    if found:
        return kit_store(text('out/pair-%02d.md' % found[0]), 'the pair kit')
    if station == 'law-pairs-quoted':
        kits = each('out/pair-%02d.md', PAIRS, text)
        return dump(dict(kits_quoted(kits[:REAL_PAIRS], data(GOOD_STORE), None, data(DOCS_STORE)), plant_ok=kits[-1] in (PLANT_PAIR_KIT, PLANT_PAIR_CLEAN, empty(NO_PAIR))))
    if station == 'law-replaced-rows':
        return dump(collect_replaced(data('out/pairs.json'), each('out/replaced-%02d.json', PAIRS)))
    if station == 'law-replaced':
        return his(his_replaced(data(QS), data('out/picks.json'), data('out/replaced-rows.json')))
    if station == 'law-replaced-doubts':
        return dump(replaced_doubts(data('out/pairs.json'), data('out/replaced-rows.json'), data(GOOD_STORE)))
    if station == 'law-replaced-gate':
        return dump(replaced_gate(data('out/pairs.json'), data('out/replaced-rows.json'), data('out/replaced.json'), data('out/picks.json')))
    if station == 'law-guard-03':
        has_key, key_text = sealed(data(KEY))
        if not has_key:
            return dump(not_run('guard_03_replaced.py', NO_KEY))
        return dump(run_guard('guard_03_replaced.py', {'out/replaced.json': text('out/replaced.json'), 'sealed_eval/key.json': key_text}, 'sealed'))

    if station == 'law-plant-draw':
        return dump(make_draw(int.from_bytes(os.urandom(6), 'big')))
    if station == 'law-enough-kit-plant':
        return plant_enough_kit((data(DRAW) or {}).get('enough') or {})
    if station == 'law-enough-store-plant':
        return kit_store(text('out/enough-kit-plant.md'), 'the planted kit')
    found = number_of(r'law-read-kit-(\d)')
    if found:
        return read_kit(found[0], data(QS_STORE), data('out/enough-rows.json'), data(GOOD_STORE), data('out/miss-%d.json' % found[0]))
    found = number_of(r'law-miss-kit-(\d)')
    if found:
        return miss_kit(found[0], data(QS_STORE), data('out/enough-rows.json'), data(GOOD_STORE))
    if station == 'law-miss-kit-plant':
        return plant_miss_kit((data(DRAW) or {}).get('missing') or {})
    if station == 'law-reading':
        return dump(collect_reading(data('out/enough-rows.json'), each('out/read-%d.json', QUESTIONS), each('out/search-%d.json', QUESTIONS),
                                    data('out/pick-doubts.json'), each('out/miss-%d.json', QUESTIONS)))
    found = number_of(r'law-enough-kit-(\d)')
    if found:
        return enough_parts(found[0], data(QS_STORE), data('out/picks.json'), data('out/replaced.json'), data(GOOD_STORE))['kit']
    found = number_of(r'law-enough-store-(\d)')
    if found:
        return kit_store(text('out/enough-kit-%d.md' % found[0]), 'the kit')
    if station == 'law-enough-kits-quoted':
        return dump(kits_quoted(each('out/enough-kit-%d.md', QUESTIONS, text) + each('out/read-kit-%d.md', QUESTIONS, text)
                                + each('out/miss-kit-%d.md', QUESTIONS, text), data(GOOD_STORE), data(QS_STORE)))
    if station == 'law-enough-rows':
        return dump(collect_enough(data(QS_STORE), data('out/picks.json'), data('out/replaced.json'), data(GOOD_STORE), data('out/pick-doubts.json'),
                                   each('out/enough-kit-%d.md', QUESTIONS, text), each('out/enough-%d.json', QUESTIONS)))
    if station == 'law-enough':
        rows = {row['qid']: row['enough'] for row in data('out/enough-final.json')['rows']}
        return his({item['qid']: rows[item['qid']] for item in data(QS)})
    if station == 'law-guard-04':
        has_key, key_text = sealed(data(KEY))
        if not has_key:
            return dump(not_run('guard_04_enough.py', NO_KEY))
        return dump(run_guard('guard_04_enough.py', {'out/enough.json': text('out/enough.json'), 'sealed_eval/key.json': key_text}, 'sealed'))
    if station == 'law-guard-04-form':
        key = level_key_enough(data(QS), each('out/enough-%d.json', QUESTIONS), each('out/read-%d.json', QUESTIONS), each('out/search-%d.json', QUESTIONS))
        return dump(run_guard('guard_04_enough.py', {'out/enough.json': text('out/enough.json'), 'sealed_eval/key.json': his(key)}, 'from-the-level'))

    found = number_of(r'law-claim-kit-(\d)')
    if found:
        return claim_kit(found[0], data(QS_STORE), data('out/enough-final.json'), data(GOOD_STORE))
    if station == 'law-claim-kits-quoted':
        return dump(kits_quoted(each('out/claim-kit-%d.md', QUESTIONS, text), data(GOOD_STORE), data(QS_STORE)))
    found = number_of(r'law-claim-check-(\d)')
    if found:
        return dump(claim_check(text('out/claim-kit-%d.md' % found[0]), text('out/claim-%d.txt' % found[0])))
    if station == 'law-answers':
        return his(his_answers(data(QS), data('out/enough.json'), each('out/claim-check-%d.json', QUESTIONS), data(GOOD_STORE), data(CORPUS)))
    if station == 'law-answers-quoted':
        return dump(answers_quoted(data('out/answers.json')))
    if station == 'law-guard-05-level':
        key = level_key_answer(data(QS), data('out/enough.json'), data('out/replaced.json'))
        return dump(run_guard('guard_05_answer.py', {'in/corpus_indexed.json': text(CORPUS), 'out/answers.json': text('out/answers.json'),
                                                     'sealed_eval/key.json': his(key)}, 'from-the-level'))
    if station == 'law-guard-05':
        has_key, key_text = sealed(data(KEY))
        if not has_key:
            return dump(not_run('guard_05_answer.py', NO_KEY))
        return dump(run_guard('guard_05_answer.py', {'in/corpus_indexed.json': text(CORPUS), 'out/answers.json': text('out/answers.json'),
                                                     'sealed_eval/key.json': key_text}, 'sealed'))
    found = number_of(r'law-adds-kit-(\d)')
    if found:
        return adds_kit(found[0], data(QS), data('out/answers.json'), data(GOOD_STORE), data('out/replaced.json'))
    if station == 'law-adds-kits-quoted':
        return dump(kits_quoted(each('out/adds-kit-%d.md', QUESTIONS, text), data(GOOD_STORE)))
    if station == 'law-adds':
        return dump(collect_adds(data(QS), each('out/adds-%d.json', QUESTIONS)))

    if station == 'law-report':
        return report(data(QS_STORE), data('out/answers.json'), data(DOCS_STORE), data(GOOD_STORE), data('out/pick-doubts.json'),
                      data('out/replaced-doubts.json'), data('out/replaced-rows.json'), data('out/enough-final.json'), data('out/adds.json'),
                      data('out/excluded.json'), data('out/intake.json'), data('out/pairs.json'), data('out/set-aside.json'),
                      data('out/guards.json'), data('out/gate-check.json'))
    if station == 'law-gate-check':
        return dump(gate_check(data('out/answers.json'), data(QS), data('out/enough.json'), data('out/replaced.json'), text(CORPUS), data(GOOD_STORE),
                               each('out/claim-kit-%d.md', QUESTIONS, text), data('out/pick-doubts.json'), data('out/replaced-rows.json'), data(DRAW),
                               data('out/enough-plant.json'), data('out/miss-plant.json')))
    if station == 'law-report-quoted':
        return dump(report_quoted(text('out/report.md'), data(GOOD_STORE), data(QS_STORE), data(DOCS_STORE)))
    if station == 'law-guards':
        return dump(collect_guards([data(path) for path in GUARD_FILES], data(KEY)))
    if station == 'law-quotes-gate':
        return dump(quotes_gate({path: data(path) for path in QUOTED_FILES}))
    if station == 'law-receipt':
        return dump(receipt(data('out/answers.json'), data('out/enough-final.json'), data('out/pick-doubts.json'), data('out/replaced-doubts.json'),
                            data('out/replaced-rows.json'), data('out/excluded.json'), data('out/intake.json'), data('out/adds.json'),
                            data('out/guards.json'), data('out/shelf-check.json'), data('out/replaced-check.json'), data('out/quotes-check.json'),
                            text('out/report.md'), data('out/set-aside.json'), data('out/gate-check.json'), data(GOOD_STORE)))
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
    out_file.write_bytes(wrote.encode('utf-8'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
