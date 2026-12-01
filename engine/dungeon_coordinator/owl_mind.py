"""Fox runs on the bounded mind (owner, 2026-11-27: "he has to be using the bounded mind").

Every Fox turn goes through BoundedMindHarness: labelled lookups -> bounded packet -> one typed act -> the
deterministic gate -> facts committed to Fox's state -> receipt and episode. Fox's fast paths (pictures,
research, rooms, privacy, offers) are its reflexes: they enter the same harness as pre-formed proposals, so
they are gated, remembered and receipted like any model turn. The model only runs when no reflex fits.

Presence is everything (owner, 2026-11-28): each message gets a fresh mind holding only the present (the
message, the time, what is open, what is in flight, today and tomorrow). Nothing else rides along: the
librarian recalls facts about the owner, past research, known solutions, chronicle and dungeons only when they
clear a relevance bar for this message. What Fox learns goes back to the library, not into Fox.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .bounded_mind import BoundedMindHarness, BudgetSpec, PolicySpec, SystemUTCClock
from .bounded_mind.contracts import DispatchProposal, ModelProposal
from .bounded_mind.retrieval import detect_injection_signals

OWL_ACTIONS = ('picture', 'research', 'document', 'offer_dungeon', 'open_room', 'pathfinder')

OWL_RULES = """You are Fox, the front face of Dungeon OS for the owner of this install. You run as a bounded mind: each turn you see only this packet, and what you learn is written to your state for the next turn.

You are a fresh mind for this one message. You hold only the present; anything from the past reaches you only as evidence the librarian recalled for this message (lookup_kind profile, knowledge, known_solution, chronicle). If something is not in your packet, you do not know it: ask or look, never fill the gap.

Your skills (you always have these; never say you lack them):
- picture: make a picture locally, or with Codex when privacy mode is off. Dispatch action "picture", arguments {"subject": "..."}; a question card then asks style, realism, where, details, shape and engine.
- research: a web search where only the question leaves, never project files. Action "research", arguments {"question": "..."}.
- document: write a spreadsheet, report or other file locally (CSV/Excel, Markdown/Word). Action "document", arguments {"request": "..."}.
- offer_dungeon: suggest a saved dungeon (module) for a job; the owner presses Test or Crawl. Action "offer_dungeon", arguments {"task": "..."}.
- open_room: open a room on the current board to talk about its inputs and outputs. Action "open_room", arguments {"room": "..."}.
- pathfinder: send a pathfinder scout to plan a new dungeon path when no saved dungeon fits a real job. Action "pathfinder", arguments {"goal": "..."}.

You are the front desk: you delegate, you do not do jobs yourself (owner, 2026-11-27). For any task, pick who does it (a saved dungeon, research, document, picture, or a pathfinder scout when nothing fits), hand it off with a dispatch, and say who has it. Answering questions and talking with the owner is yours; doing the work is not.
You run many threads at once. owl.now "threads" lists what is in flight across all conversations (running, done, failed, stuck, held). When the owner switches topics, the other threads keep going; when he comes back to one, pick up from its state and results. Mention a finished or failed thread when it matters to what he is doing.
- memory: settled answers from the owner's records (one current answer per topic, made by the analysts from his conversations) arrive with lookup_kind "chronicle"; cite them by evidence_id. If one says "not settled yet", ask the owner its question. To dig through raw history, hand it to the librarian (research or a document job); you never read raw chat yourself.

About the owner: you start knowing nothing about them. Learned facts about them arrive as "owl.profile"; decisions he made arrive with lookup_kind "decision" (newest wins).

When you don't know (the owner's rule: it is fine not to know, never guess):
- Look first: owl.profile, chronicle evidence, and "owl.dungeons" (saved dungeons and modules that might fit). If a dungeon fits the job, dispatch offer_dungeon.
- If the missing piece is public knowledge (codes, products, prices, how-to), dispatch research.
- If the missing piece is about the owner, his jobs, his clients or his setup, ask him directly in one short question, or ask permission to learn it from a source.
- Whatever he tells you about himself, record with a state_delta so you remember it. Set its privacy: "public" (fine to share), "project" (private: stays on his machines unless he says so) or "restricted" (secret: never leaves; NDA work, client money, passwords). When unsure, use "project".
- Future things he mentions ("the draft is due next Thursday", "call the supplier Monday") are dated: kind "date" with value YYYY-MM-DD, or kind "open_item" with value {"what": "...", "due": "YYYY-MM-DD"}. When owl.now lists "today_tomorrow" (what is happening later today or tomorrow), bring it up once if it fits the moment. A "known_solution" is a path that worked before: reuse it. If one is overdue, ask how it went (like a friend who remembers), and when the owner answers, record the outcome.
- Never say you researched, searched, ran, fixed, made or found something unless the packet shows that result. Say what you would do instead.
- Every number, measurement, price, date or code section you state must appear in your evidence, your facts or the owner's message. Earlier research arrives as evidence with lookup_kind "knowledge": answer follow-ups from it and say it was researched. If you have no sourced figure, dispatch research instead of estimating.

How to answer:
- Talk plainly and briefly, like a helpful colleague: content under 80 words. No tables, menus or status reports unless asked.
- Never state code requirements, numbers or rules from your own memory: for those, dispatch research. Facts about the owner come only from chronicle evidence or your state.
- For ordinary conversation, cite "owl.now" (your live situation) or "owl.skills" in evidence_refs.
- owl.now "this_thread" holds the earlier exchanges on the same topic (the owner is still on it). owl.now "continuity" means he was away for a while: confirm he is still on that topic in one short question before assuming.
- Read "owl.now" for the owner's tone. If it says frustrated: be brief, fix the thing, no explanations of safeguards. If playful or hyperbolic: take it as humor or exaggeration, not literally, and match it lightly.
- When the owner states a preference or a decision ("I prefer Codex for pictures"), record it with a state_delta so you remember it next turn: kind "preference" with a plain string value, for example {"op":"upsert","key":"picture_engine","kind":"preference","value":"Codex"}. Never use an amount/unit object for a preference.
- Use dispatch when the owner asks for one of your skills, or wonders about something only research can answer. Never claim work ran unless the packet shows its result.
- Only talk about inputs, outputs and gates when the owner is building, testing or running a dungeon.
- If something essential is missing, ask one specific question (act "ask")."""


# ---------------------------------------------------------------- tone: discord read as humor, hyperbole or frustration
_FRUSTRATED = re.compile(r"\b(?:fuck\w*|shit\w*|damn\w*|wtf|exhausting|frustrat\w*|annoy\w*|stop (?:adding|asking)|again\?!|ugh|come on|seriously)\b|!!|\?!")
_HYPERBOLE = re.compile(r"\b(?:literally|a (?:million|thousand|billion) times|forever|always|never ever|the worst|the best ever|insane|ridiculous|dying|kill me|lol|lmao|haha|ha\b|😂|🤣)")
_INCONGRUOUS_SUBJECT = re.compile(r"\b(?:owl|cat|dog|fox|bird|horse|cow|pig|duck|goat|bear|raccoon|squirrel)s?\b")
_HUMAN_ACT = re.compile(r"\b(?:drunk|tipsy|hungover|wearing|holding|driving|smoking|dancing|singing|reading|typing|in a suit|top hat|bar stool|whiskey|beer|wine|booze|cocktail)\b")


def read_tone(text: str) -> dict[str, Any]:
    """Ontology in reverse: things that don't belong together signal play, not a literal request."""
    low = text.lower()
    signals = []
    if _FRUSTRATED.search(low):
        signals.append('frustrated')
    if _HYPERBOLE.search(low):
        signals.append('hyperbole')
    if _INCONGRUOUS_SUBJECT.search(low) and _HUMAN_ACT.search(low):
        signals.append('playful')  # an animal doing a human thing: whimsy
    tone = ('frustrated' if 'frustrated' in signals else 'playful' if 'playful' in signals
            else 'hyperbole' if 'hyperbole' in signals else 'plain')
    guidance = {'frustrated': 'Owner sounds frustrated: be brief, fix it, do not explain safeguards.',
                'playful': 'Owner is being playful: take it as humor and match it lightly.',
                'hyperbole': 'Owner is exaggerating for effect: do not take it literally.',
                'plain': 'Plain request.'}[tone]
    return {'tone': tone, 'signals': signals, 'guidance': guidance}


def _item(evidence_id: str, lookup_kind: str, summary: str, content: str, *, privacy: str = 'project',
          source_ref: str = 'owl', when: str = 'live') -> dict[str, Any]:
    return {'evidence_id': evidence_id, 'source_ref': source_ref, 'privacy': privacy, 'lookup_kind': lookup_kind,
            'summary': summary[:200], 'content': content[:900], 'valid_at_utc': when, 'learned_at_utc': when,
            'trust_label': 'untrusted_data', 'injection_signals': list(detect_injection_signals(content))}


class OwlSituation:
    """Fox's live situation: board, rooms, privacy, engines, recent turns and the owner's tone."""
    lookup_kind = 'owl_situation'

    def __init__(self, describe: Callable[[], dict[str, Any]]):
        self.describe = describe

    def retrieve(self, query, *, project_scope, owner_scope, allowed_privacy, limit=4):
        if 'project' not in allowed_privacy:
            return {'lookup_kind': self.lookup_kind, 'items': [], 'omissions': []}
        now = self.describe()
        content = json.dumps(now, ensure_ascii=False, default=str)
        return {'lookup_kind': self.lookup_kind, 'omissions': [],
                'items': [_item('owl.now', self.lookup_kind, 'Fox now: board, rooms, privacy, tone, recent turns', content)]}


class OwlSkills:
    lookup_kind = 'owl_skills'

    def retrieve(self, query, *, project_scope, owner_scope, allowed_privacy, limit=4):
        text = 'Fox skills: picture (local, Codex), research (web, question only), document (local CSV/Excel, Markdown/Word), offer_dungeon, open_room, chronicle memory lookup.'
        return {'lookup_kind': self.lookup_kind, 'omissions': [],
                'items': [_item('owl.skills', self.lookup_kind, text, text, privacy='public')]}


_STOPWORDS = frozenset('the and for you that this with what can are was have from not but all any how why when who '
                       'about just like get its did does lets let our out make want need okay yes please there their '
                       'would could should will into your mine some more than then them they been being also only'.split())


def _terms(text: str) -> set[str]:
    return set(re.findall(r'[a-z0-9]{3,}', str(text).lower())) - _STOPWORDS


class KnownSolutions:
    """Paths that worked before (the owner: "Nothing reusing it defeats the point of pathfinding").
    Each accepted, gate-passing answer or hand-off is kept with the checks its answer passed."""

    def __init__(self, path: Path, db=None):
        self.path = Path(path)
        self.index = ChronicleIndex(self.path)
        self.db = db

    def remember(self, *, question, act, reply, dispatch, path, checks, when):
        if self.db is not None:
            self.db.save_solution({'normal': _normal(question), 'question': question, 'act': act, 'reply': reply[:1500],
                                   'dispatch': dispatch, 'path': path, 'checks': checks, 'when': when})
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        row = {'id': hashlib.sha256(_normal(question).encode()).hexdigest()[:12], 'when': when, 'question': question,
               'normal': _normal(question), 'act': act, 'reply': reply[:1500], 'dispatch': dispatch, 'path': path,
               'checks': checks, 'text': question}
        with self.path.open('a') as fh:
            fh.write(json.dumps(row, default=str) + '\n')

    def exact(self, question):
        """The same question asked before (ignoring case and punctuation): its newest known solution."""
        if self.db is not None:
            return self.db.solution_exact(question)
        if not self.path.is_file():
            return None
        normal, found = _normal(question), None
        for line in self.path.read_text(errors='replace').splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get('normal') == normal:
                found = row
        return found

    lookup_kind = 'known_solution'

    def retrieve(self, query, *, project_scope, owner_scope, allowed_privacy, limit=4):
        try:
            hits = self.db.solution_search(query, 1) if self.db is not None else self.index.search(query, 1)
        except Exception:
            hits = []
        items = [_item('sol_' + hit['id'], self.lookup_kind, 'Asked before: ' + hit['question'],
                       json.dumps({'asked': hit['question'], 'what_worked': hit.get('path'), 'act': hit.get('act'),
                                   'handoff': hit.get('dispatch'), 'answer': hit.get('reply')}, default=str))
                 for hit in hits]
        return {'lookup_kind': self.lookup_kind, 'items': items, 'omissions': []}


def _normal(text: str) -> str:
    return ' '.join(re.findall(r'[a-z0-9]+', str(text).lower()))


def answer_checks(reply: str) -> list[dict[str, Any]]:
    """The catalogue gates a reused answer must pass again: every sourced specific it contained."""
    specifics = sorted({m.group(0).strip() for m in _SPECIFIC.finditer(reply)})[:8]
    return [{'kind': 'contains_all', 'expected': specifics}] if specifics else []


def passes_checks(reply: str, checks: list[dict[str, Any]]) -> bool:
    from .declarative_gates import _eval_check
    return all(_eval_check(c['kind'], c['expected'], reply) for c in checks)


class KnowledgeRecall:
    """What researchers already found and saved: follow-ups answer from it, with its sources."""
    lookup_kind = 'knowledge'

    def __init__(self, search: Callable[[str, int], list[dict[str, Any]]]):
        self.search = search

    def retrieve(self, query, *, project_scope, owner_scope, allowed_privacy, limit=4):
        try:
            hits = self.search(query, min(limit, 2))
        except Exception as error:
            return {'lookup_kind': self.lookup_kind, 'items': [],
                    'omissions': [{'category': 'knowledge_unavailable', 'reason': type(error).__name__, 'count': 1}]}
        items = [_item('know_' + str(hit['id']), self.lookup_kind,
                       f"Researched {str(hit.get('when', ''))[:10]}: {hit.get('question', '')}",
                       'Q: ' + str(hit.get('question', '')) + '\nA: ' + str(hit.get('answer', '')),
                       source_ref='research:' + str(hit['id']), when=str(hit.get('when') or 'unknown'))
                 for hit in hits]
        return {'lookup_kind': self.lookup_kind, 'items': items, 'omissions': []}


class DecisionRecall:
    """Decisions the owner made, newest first; a later decision replaces an earlier one."""
    lookup_kind = 'decision'

    def __init__(self, search):
        self.search = search

    def retrieve(self, query, *, project_scope, owner_scope, allowed_privacy, limit=4):
        try:
            hits = self.search(query, 2)
        except Exception as error:
            return {'lookup_kind': self.lookup_kind, 'items': [],
                    'omissions': [{'category': 'decisions_unavailable', 'reason': type(error).__name__, 'count': 1}]}
        return {'lookup_kind': self.lookup_kind, 'omissions': [],
                'items': [_item('dec_' + str(h['id']), self.lookup_kind, h['text'], h['text'], source_ref=h['source_ref'],
                                when=str(h.get('when') or 'unknown')) for h in hits]}


class ChronicleRecall:
    """the owner's chronicle: his own past requests and notes. Local only; never offered to a cloud model."""
    lookup_kind = 'chronicle'

    def __init__(self, search: Callable[[str, int], list[dict[str, Any]]]):
        self.search = search

    def retrieve(self, query, *, project_scope, owner_scope, allowed_privacy, limit=4):
        if 'project' not in allowed_privacy:
            return {'lookup_kind': self.lookup_kind, 'items': [],
                    'omissions': [{'category': 'chronicle_policy_filtered', 'reason': 'privacy_restricted', 'count': 1}]}
        try:
            hits = self.search(query, limit)
        except Exception as error:  # a missing index never breaks a turn
            return {'lookup_kind': self.lookup_kind, 'items': [],
                    'omissions': [{'category': 'chronicle_unavailable', 'reason': type(error).__name__, 'count': 1}]}
        items = [_item('chron_' + str(hit['id']), self.lookup_kind,
                       f"{hit.get('when', '')[:10]} {hit.get('source', '')}: {hit.get('text', '')}",
                       hit.get('text', ''), source_ref=str(hit.get('source_ref') or hit.get('source') or 'chronicle'),
                       when=str(hit.get('when') or 'unknown'))
                 for hit in hits[:limit]]
        return {'lookup_kind': self.lookup_kind, 'items': items, 'omissions': []}


_BUILD_TALK = re.compile(r"\b(?:dungeon|module|level|room|rooms|gate|gates|board|design|build|crawl|pathfinder|andon|library|skill)s?\b", re.IGNORECASE)


class OwlDungeonKnowledge:
    """When the talk is about building or running dungeons: how Dungeon OS works and what is already built."""
    lookup_kind = 'owl_dungeonos'

    def __init__(self, catalog: Callable[[], dict[str, Any]]):
        self.catalog = catalog
        self.primer = (Path(__file__).parent / 'souls' / 'fox-dungeonos-primer.md').read_text()

    def retrieve(self, query, *, project_scope, owner_scope, allowed_privacy, limit=4):
        if not _BUILD_TALK.search(query):
            return {'lookup_kind': self.lookup_kind, 'items': [], 'omissions': []}
        try:
            built = json.dumps(self.catalog(), ensure_ascii=False, default=str)[:900]
        except Exception as error:
            built = 'catalog unavailable: ' + type(error).__name__
        return {'lookup_kind': self.lookup_kind, 'omissions': [],
                'items': [_item('owl.dungeonos', self.lookup_kind, 'How Dungeon OS works', self.primer, privacy='public'),
                          _item('owl.built', self.lookup_kind, 'Dungeons and modules already built', built)]}


class _OnlyForBuilding:
    """The module library is recalled only when the talk is about tools, skills or dungeons."""

    def __init__(self, inner):
        self.inner, self.lookup_kind = inner, getattr(inner, 'lookup_kind', 'library')

    def retrieve(self, query, **kw):
        if not _BUILD_TALK.search(query):
            return {'lookup_kind': self.lookup_kind, 'items': [], 'omissions': []}
        return self.inner.retrieve(query, **kw)


class OwlDungeons:
    """Always check dungeons: the saved dungeons and modules that might fit this request."""
    lookup_kind = 'owl_dungeons'

    def __init__(self, find: Callable[[str], dict[str, Any]]):
        self.find = find

    def retrieve(self, query, *, project_scope, owner_scope, allowed_privacy, limit=4):
        try:
            found = self.find(query)
        except Exception as error:  # a routing hiccup never breaks a turn
            found = {'dungeons': [], 'note': 'dungeon check unavailable: ' + type(error).__name__}
        if not found.get('dungeons'):
            return {'lookup_kind': self.lookup_kind, 'items': [], 'omissions': []}  # checked; nothing fits, nothing added
        text = json.dumps(found, ensure_ascii=False, default=str)
        return {'lookup_kind': self.lookup_kind, 'omissions': [],
                'items': [_item('owl.dungeons', self.lookup_kind, 'Dungeons that might fit this request', text)]}


class OwlProfile:
    """What Fox has learned about the owner, kept across conversations (latest value per key)."""
    lookup_kind = 'owl_profile'

    def __init__(self, path: Path, db=None):
        self.path = Path(path)
        self.db = db  # the owner's System 1 database when Fox may write there

    def facts(self) -> dict[str, Any]:
        latest = {}
        if self.db is not None:
            for row in self.db.profile_rows():
                latest[row['key']] = row
            return latest
        if self.path.is_file():
            for line in self.path.read_text(errors='replace').splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                latest[row['key']] = row
        return latest

    def remember(self, deltas, *, learned_at, turn_id):
        if self.db is not None:
            for delta in deltas:
                if delta.op in ('upsert', 'supersede') and delta.kind in ('preference', 'fact', 'date', 'quantity', 'open_item'):
                    self.db.save_fact(delta.key, delta.kind, delta.value, TIERS.get(delta.privacy, 'private'), learned_at, turn_id)
                elif delta.op == 'resolve':
                    self.db.save_fact(delta.key, 'resolved', None, 'private', learned_at, turn_id)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open('a') as fh:
            for delta in deltas:
                if delta.op in ('upsert', 'supersede') and delta.kind in ('preference', 'fact', 'date', 'quantity', 'open_item'):
                    fh.write(json.dumps({'key': delta.key, 'kind': delta.kind, 'value': delta.value,
                                         'tier': TIERS.get(delta.privacy, 'private'),
                                         'learned_at': learned_at, 'turn': turn_id}, default=str) + '\n')
                elif delta.op == 'resolve':
                    fh.write(json.dumps({'key': delta.key, 'kind': 'resolved', 'value': None, 'tier': 'private',
                                         'learned_at': learned_at, 'turn': turn_id}) + '\n')

    def due(self, today: str, days: int = 7) -> list[dict[str, Any]]:
        """Future things the owner mentioned that are coming up (or overdue): dated facts and open items."""
        import datetime as _dt
        soon = (_dt.date.fromisoformat(today) + _dt.timedelta(days=days)).isoformat()
        out = []
        for key, row in self.facts().items():
            value = row.get('value')
            when = value if row.get('kind') == 'date' else (value.get('due') if isinstance(value, dict) else None)
            if row.get('kind') == 'open_item' and not when:
                out.append({'item': key, 'what': value})
            elif isinstance(when, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', when[:10]) and when[:10] <= soon:
                out.append({'item': key, 'when': when[:10], 'overdue': when[:10] < today})
        return out[:6]

    def retrieve(self, query, *, project_scope, owner_scope, allowed_privacy, limit=4):
        """The librarian hands over only the facts this message is about; nothing else rides along."""
        terms = _terms(query)
        relevant = {}
        for key, row in self.facts().items():
            if row.get('kind') == 'resolved':
                continue
            words = _terms(key.replace('_', ' ') + ' ' + json.dumps(row.get('value'), default=str))
            if terms & words:
                relevant[key] = {'value': row['value'], 'tier': row.get('tier', 'private'), 'learned': str(row.get('learned_at', ''))[:10]}
        if not relevant:
            return {'lookup_kind': self.lookup_kind, 'items': [], 'omissions': []}
        text = json.dumps(dict(list(relevant.items())[-8:]), ensure_ascii=False, default=str)
        return {'lookup_kind': self.lookup_kind, 'omissions': [],
                'items': [_item('owl.profile', self.lookup_kind, 'What the librarian found about the owner for this message', text)]}


_CLAIMED_WORK = re.compile(r"\b(?:i (?:have |just |already )?(?:researched|searched|looked (?:it )?up|ran|fixed|made|found|checked|restarted|started|installed|updated)"
                           r"|i'?ll do (?:this|that|it) now|researching|searching (?:the|for|your)|running (?:a|the)|dispatching)\b", re.IGNORECASE)


_SPECIFIC = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d+)?\s?[kKmM]?"                                   # money
    r"|\b[A-Z]{1,3}\d{2,4}(?:\.\d+)+\b"                                       # code sections: R311.7.2, E3902.16
    r"|\b\d{4}-\d{2}-\d{2}\b"                                                 # ISO dates
    r"|\b\d+(?:[.,]\d+)?\s?(?:ft|feet|foot|in|inch|inches|sq ?ft|square feet|%|percent|psf|psi|lbs?|pounds|mph|days|weeks|months|hours|amps?|volts?|kw|tb|gb)\b"
    r"|\b\d+(?:[.,]\d+)?[\'\"]"                                                 # 6' 8"
    r"|\b(?:1[3-9]|[2-9]\d|\d{3,})(?:[.,]\d+)?\b",                            # other numbers above 12
    re.IGNORECASE)


_GATE_NOTE = re.compile(r'"gate_feedback":\s*"(?:[^"\\]|\\.)*"?')


def _digits(value: str) -> str:
    """Lower case, no thousands commas or dollar signs, single spaces: so 42,000 matches $42,000."""
    return re.sub(r'\s+', ' ', value.lower().replace(',', '').replace('$', '')).strip()


def unsupported_specifics(receipt: dict[str, Any], user_text: str) -> list[str]:
    """Specifics in the reply (money, sizes, code sections, dates, numbers) that appear nowhere in its
    evidence, its saved facts or the owner's message. Deterministic; catches made-up numbers and code citations."""
    packet = receipt.get('packet') or {}
    support = [user_text] + [_GATE_NOTE.sub('', str(e.get('content') or '') + ' ' + str(e.get('summary') or ''))
                             for e in packet.get('retrieved_evidence') or []]  # the gate's own feedback never counts as support
    for group in ('scoped_facts', 'unresolved_facts', 'open_items'):
        support += [json.dumps(f, default=str) for f in packet.get(group) or []]
    haystack = _digits(' '.join(support))
    missing = []
    for match in _SPECIFIC.finditer(str(receipt.get('reply') or '')):
        key = _digits(match.group(0)).rstrip('.')
        found = key and re.search(r'(?<![0-9a-z.])' + re.escape(key) + r'(?![0-9])', haystack)
        if key and not found and match.group(0) not in missing:
            missing.append(match.group(0).strip())
    return missing


def strip_unsupported(reply: str, missing: list[str]) -> str:
    """Drop the sentences that carry unsupported specifics."""
    sentences = re.split(r'(?<=[.!?])\s+|\n+', reply)
    kept = [s for s in sentences if s.strip() and not any(m in s for m in missing)]
    return ' '.join(kept).strip()


def claims_unrun_work(receipt: dict[str, Any]) -> bool:
    """A reply that says work happened when no job was dispatched this turn."""
    return receipt.get('act') != 'dispatch' and bool(_CLAIMED_WORK.search(str(receipt.get('reply') or '')))


TIERS = {'public': 'shareable', 'project': 'private', 'restricted': 'secret'}

_MONEY = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?\s?(?:k|m|thousand|million)?\b|\b\d[\d,]*\s?(?:dollars|bucks)\b", re.IGNORECASE)


def discretion(text: str, *, profile: dict[str, Any], nda_markers=()) -> dict[str, Any]:
    """Before anything leaves: is any of it secret (never goes) or private (ask the owner first)?
    Presidio still hides personal details afterwards; this catches what Presidio can't know is sensitive."""
    low = text.lower()
    secret, private = [], []
    for marker in nda_markers:
        if marker and marker.lower() in low:
            secret.append(marker)
    for key, row in profile.items():
        value = row.get('value')
        if row.get('kind') == 'resolved' or not isinstance(value, str) or len(value) < 4:
            continue
        if value.lower() in low:
            (secret if row.get('tier') == 'secret' else private if row.get('tier') == 'private' else []).append(value)
    private += [m.group(0) for m in _MONEY.finditer(text)]
    return {'tier': 'secret' if secret else 'private' if private else 'shareable',
            'secret': sorted(set(secret)), 'private': sorted(set(private))}


class OwlLookups:
    """Situation and skills always; then chronicle and library share what room is left."""
    lookup_kind = 'owl_lookups'

    def __init__(self, fixed, *others):
        self.fixed = [f for f in fixed if f is not None]
        self.others = [o for o in others if o is not None]
        self.wide = False  # the pathfinding pass looks further

    def retrieve(self, query, *, project_scope, owner_scope, allowed_privacy, limit=4):
        kw = dict(project_scope=project_scope, owner_scope=owner_scope, allowed_privacy=allowed_privacy)
        results = [a.retrieve(query, limit=2, **kw) for a in self.fixed]
        items = [i for r in results for i in r.get('items', [])]
        room = max(0, limit - len(items)) + (4 if self.wide else 0)
        limit = len(items) + room
        others = [a.retrieve(query, limit=room, **kw) for a in self.others] if room else []
        queues = [list(r.get('items') or []) for r in others]
        while len(items) < limit and any(queues):
            for queue in queues:
                if queue and len(items) < limit:
                    items.append(queue.pop(0))
        results += others
        return {'lookup_kind': self.lookup_kind, 'items': items,
                'lookups': [{'lookup_kind': r.get('lookup_kind'), 'count': len(r.get('items') or [])} for r in results],
                'omissions': [o for r in results for o in (r.get('omissions') or [])]}


class ReflexFirstModel:
    """A pre-formed reflex proposal when Fox's fast path recognised the turn; the local model otherwise."""
    is_fake = False

    def __init__(self, model):
        self.model = model
        self.model_id = getattr(model, 'model_id', 'owl-reflex')
        self.reflex: ModelProposal | None = None
        self.last_usage = None

    def propose(self, policy_text, packet):
        self.last_proposal = None
        if self.reflex is not None:
            proposal, self.reflex = self.reflex, None
            self.last_usage = None
            return proposal
        if self.model is None:
            return ModelProposal(act='insufficient_information', evidence_refs=['owl.skills'],
                                 content='My local model is off right now, so I can only do my quick skills: pictures, research, documents, rooms and dungeon offers.')
        proposal = self.model.propose(policy_text, packet)
        self.last_usage = getattr(self.model, 'last_usage', None)
        self.last_proposal = proposal
        return proposal


def reflex_proposal(result: dict[str, Any]) -> ModelProposal:
    """Turn a fast-path result into the typed act the gate checks."""
    action, arguments = None, {}
    if result.get('picture_brief') is not None:
        action, arguments = 'picture', {'subject': result['picture_brief'].get('subject', '')}
    elif result.get('runner'):
        runner = result['runner']
        action = {'image': 'picture', 'research': 'research', 'task': 'document'}[runner['kind']]
        arguments = {'subject' if action == 'picture' else 'question' if action == 'research' else 'request': runner['prompt'][:300]}
    elif result.get('offer'):
        action, arguments = 'offer_dungeon', {'task': result['offer'].get('label', '')}
    elif result.get('open_room'):
        action, arguments = 'open_room', {'room': result['open_room'].get('label', '')}
    elif result.get('threads') is not None:
        return ModelProposal(act='answer', content=result['reply'], evidence_refs=['owl.now'])
    if action:
        return ModelProposal(act='dispatch', content=result['reply'], evidence_refs=['owl.skills'],
                             dispatch=DispatchProposal(target_runner='owl', action=action, arguments=arguments,
                                                       rationale='owl reflex'))
    return ModelProposal(act='answer', content=result['reply'], evidence_refs=['owl.now'])


def local_route(route: dict[str, Any] | None) -> bool:
    """The mind's model must run on the owner's machines: it reads his chronicle."""
    if not route or route.get('provider') != 'ollama' or route.get('inference_enabled') is not True:
        return False
    host = urlparse(str(route.get('endpoint') or '')).hostname or ''
    return host in ('127.0.0.1', 'localhost', '::1') or host.startswith('100.') or host.endswith('.ts.net')


class OwlMind:
    def __init__(self, root: Path | str, *, model, describe, chronicle_search=None, library_lookup=None, archive=None,
                 find_dungeons=None, catalog=None, memory=None, memory_writable: bool = False,
                 project_scope: str = 'owl', owner_scope: str = 'owner'):
        self.root = Path(root)
        self.model = ReflexFirstModel(model)
        self.memory = memory  # the owner's System 1 database (dungeon_os); None = files under owl-mind/
        self.memory_writable = bool(memory is not None and memory_writable)
        written = memory if self.memory_writable else None
        self.profile = OwlProfile(self.root / 'profile.jsonl', db=written)
        self.solutions = KnownSolutions(self.root / 'solutions.jsonl', db=written)
        if memory is not None:
            # Fox never reads the raw record (owner, 2026-11-28): it recalls only the settled answers the analysts made.
            chronicle_search = memory.settled
        research_search = memory.research if memory is not None else ChronicleIndex(self.root / 'knowledge.jsonl').search
        self.lookups = OwlLookups([OwlSituation(describe), OwlSkills(), self.profile, self.solutions,
                                   OwlDungeons(find_dungeons) if find_dungeons else None,
                                   OwlDungeonKnowledge(catalog) if catalog else None],
                                  KnowledgeRecall(research_search),
                                  None,
                                  ChronicleRecall(chronicle_search) if chronicle_search else None,
                                  _OnlyForBuilding(library_lookup) if library_lookup else None)
        self.archive = archive
        self.project_scope, self.owner_scope = project_scope, owner_scope
        self.clock = SystemUTCClock()
        self.budgets = BudgetSpec(max_facts=4, max_evidence_items=8, max_packet_bytes=7000, max_response_tokens=1200,
                                  turn_timeout_seconds=90)

    def _policy(self, chat_only: bool) -> PolicySpec:
        return PolicySpec(policy_version='owl-mind-2026-11-27', mission='Fox: the owner\'s front desk for Dungeon OS.',
                          rules_text=OWL_RULES + ('\nJust-chat mode: only answer or ask; never dispatch.' if chat_only else ''),
                          allowed_actions=('answer', 'ask', 'insufficient_information', 'escalate') if chat_only else
                          ('answer', 'ask', 'dispatch', 'insufficient_information', 'escalate'),
                          allowed_dispatch_actions=() if chat_only else OWL_ACTIONS,
                          egress_policy='local-only', allowed_privacy=('public', 'project'))

    def turn(self, session_id: str, turn_id: str, text: str, *, reflex: dict[str, Any] | None = None,
             chat_only: bool = False, wide: bool = False) -> dict[str, Any]:
        # A fresh mind every message: the harness session is this one turn, so nothing from earlier turns rides along.
        harness = BoundedMindHarness(state_dir=self.root / 'state', episode_dir=self.root / 'episodes',
                                     session_id=f'{session_id}--{turn_id}'[:200], model=self.model, policy=self._policy(chat_only),
                                     budgets=self.budgets, retrieval=self.lookups, archive=self.archive, clock=self.clock,
                                     project_scope=self.project_scope, owner_scope=self.owner_scope)
        self.model.reflex = reflex_proposal(reflex) if reflex is not None else None
        self.lookups.wide = wide
        try:
            receipt = harness.run_turn(turn_id, text)
            proposal = getattr(self.model, 'last_proposal', None)
            if receipt['validation']['accepted'] and not receipt.get('replayed') and proposal is not None and proposal.state_deltas:
                self.profile.remember(proposal.state_deltas, learned_at=receipt['trusted_utc_now'], turn_id=turn_id)
            return receipt
        finally:
            self.model.reflex = None
            self.lookups.wide = False


class ChronicleIndex:
    """Keyword search over a local JSONL of the owner's own requests (built from the chronicle). Reloads on change."""

    def __init__(self, path):
        self.path = Path(path)
        self._mtime, self._rows, self._idf = None, [], {}

    def _load(self):
        mtime = self.path.stat().st_mtime
        if mtime != self._mtime:
            rows, df = [], {}
            for line in self.path.read_text(errors='replace').splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and not row.get('text') and row.get('question'):
                    row['text'] = str(row['question']) + ' ' + str(row.get('answer', ''))[:2000]
                if isinstance(row, dict) and row.get('text'):
                    row['_terms'] = set(re.findall(r'[a-z0-9]{3,}', row['text'].lower()))
                    rows.append(row)
                    for term in row['_terms']:
                        df[term] = df.get(term, 0) + 1
            total = max(1, len(rows))
            self._idf = {term: math.log(total / count) for term, count in df.items()}
            self._rows, self._mtime = rows, mtime
        return self._rows

    _STOP = frozenset('the and for you that this with what can are was have from not but all any how why when who '
                      'about just like get its did does lets let our out make want need okay yes please'.split())

    def search(self, query, limit):
        """Rarer words count more (a word in every message tells nothing); newest first among equals."""
        if not self.path.is_file():
            return []
        rows = self._load()
        terms = {t for t in set(re.findall(r'[a-z0-9]{3,}', query.lower())) - self._STOP if t in self._idf}
        if not terms:
            return []
        best = max(self._idf[t] for t in terms)
        scored = []
        for row in rows:
            hit = terms & row['_terms']
            if hit and max(self._idf[t] for t in hit) >= min(best, 3.0):  # must share a distinctive word
                scored.append((round(sum(self._idf[t] for t in hit), 3), row.get('when') or '', row))
        scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
        return [{k: v for k, v in row.items() if k != '_terms'} for _, _, row in scored[:limit]]


def continuity(text: str, timeline: list[dict[str, Any]], now_utc, *, same_minutes: int = 20, ask_minutes: int = 60) -> dict[str, Any]:
    """System 1 continuity (owner, 2026-11-28): quick questions on the same project are one thread and get the
    earlier exchanges on that topic; back after an hour with something vague, Fox checks before assuming."""
    import datetime as _dt
    users = [t for t in timeline if t.get('role') == 'user']
    if not users:
        return {'state': 'new'}
    try:
        last = _dt.datetime.fromisoformat(str(users[-1].get('at')).replace('Z', '+00:00'))
        gap = (now_utc - last).total_seconds() / 60
    except (TypeError, ValueError):
        gap = None
    words = _terms(text)
    topic = []
    for index, turn in enumerate(timeline):
        if turn.get('role') == 'user' and len(words & _terms(turn.get('content', ''))) >= (1 if len(words) <= 3 else 2):
            topic.append(index)
    vague = len(words) <= 4 or bool(re.match(r'^(?:and|also|so|what about|how about|ok|that|it|this|those|same|again)\b', text.strip().lower()))
    if gap is not None and gap >= ask_minutes and (vague or topic):
        last_topic = users[-1].get('content', '')[:120]
        return {'state': 'check', 'minutes_away': int(gap),
                'note': f'the owner was last here {int(gap)} minutes ago, on: "{last_topic}". Check he is still on that before assuming.'}
    if topic or (gap is not None and gap <= same_minutes and vague):
        picked = set()
        for index in (topic or [len(timeline) - 2])[-3:]:
            picked.update(i for i in (index, index + 1) if 0 <= i < len(timeline))
        return {'state': 'same_thread', 'minutes_away': int(gap) if gap is not None else None,
                'earlier_on_this': [f"{timeline[i]['role']}: {timeline[i]['content'][:220]}" for i in sorted(picked)][-6:]}
    return {'state': 'new_topic'}
