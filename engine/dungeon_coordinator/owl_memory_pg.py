"""Fox's memory in the owner's System 1 database (dungeon_os on the Mac), the owner 2026-11-28: one database, not loose files.

Same shapes as the file stores in owl_mind.py, so the librarian does not care where memory lives.
Talks to Postgres through psql (as the queue store does); every value is dollar-quoted with a random tag."""
from __future__ import annotations

import json
import re
import secrets
import shutil
import subprocess
from typing import Any

from .owl_mind import _STOPWORDS, _normal


def _q(value: Any) -> str:
    """A safe SQL literal: dollar-quoted with a tag that cannot occur in the value."""
    if value is None:
        return 'NULL'
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    while True:
        tag = 'q' + secrets.token_hex(4)
        if f'${tag}$' not in text:
            return f'${tag}${text}${tag}$'


def _or_query(text: str) -> str | None:
    words = [w for w in re.findall(r'[a-z0-9]{3,}', str(text).lower()) if w not in _STOPWORDS][:12]
    return ' | '.join(sorted(set(words))) if words else None


class PgMemory:
    def __init__(self, dbname: str, *, psql: str | None = None, timeout: float = 10.0):
        self.dbname = dbname
        self.psql = psql or shutil.which('psql') or '/opt/homebrew/bin/psql'
        self.timeout = timeout

    def rows(self, sql: str) -> list[dict[str, Any]]:
        out = subprocess.run([self.psql, '-d', self.dbname, '-X', '-At', '-v', 'ON_ERROR_STOP=1', '-c',
                              f"SELECT COALESCE(json_agg(t), '[]') FROM ({sql}) t"],
                             capture_output=True, text=True, timeout=self.timeout)
        if out.returncode != 0:
            raise RuntimeError('memory database: ' + out.stderr.strip()[:300])
        return json.loads(out.stdout.strip() or '[]')

    def run(self, sql: str) -> None:
        out = subprocess.run([self.psql, '-d', self.dbname, '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-c', sql],
                             capture_output=True, text=True, timeout=self.timeout)
        if out.returncode != 0:
            raise RuntimeError('memory database: ' + out.stderr.strip()[:300])

    _df_cache: dict[str, int] = {}

    def _weights(self, terms: list[str]) -> dict[str, float]:
        """Rare words count most: inverse document frequency from the turns table (cached per process)."""
        import math
        missing = [t for t in terms if t not in self._df_cache]
        if missing:
            parts = ', '.join(f"count(*) FILTER (WHERE to_tsvector('english', text) @@ plainto_tsquery('english', {_q(t)})) AS {_q('t' + str(i))[0:0]}c{i}"
                              for i, t in enumerate(missing))
            row = self.rows(f"SELECT count(*) AS total, {parts} FROM chat_turns")[0]
            self._df_cache['__total__'] = row['total']
            for i, t in enumerate(missing):
                self._df_cache[t] = row[f'c{i}']
        total = max(1, self._df_cache.get('__total__', 1))
        return {t: math.log((total + 1) / (self._df_cache[t] + 1)) for t in terms}

    # ---------------- chronicle: full conversations, a hit comes back with the exchange around it
    def chronicle(self, query: str, limit: int) -> list[dict[str, Any]]:
        import math
        terms = sorted({w for w in re.findall(r'[a-z0-9]{3,}', str(query).lower()) if w not in _STOPWORDS})[:8]
        if not terms:
            return []
        weights = self._weights(terms)
        useful = [t for t in terms if weights[t] > 1.0 and self._df_cache.get(t)]  # never-seen or stop words can't match; common words tell nothing
        if not useful:
            return []
        best = max(useful, key=weights.get)
        tsq = ' | '.join(useful)
        hits = self.rows(f"""SELECT turn_key, conv_id, ordinal, source, at, role, text FROM chat_turns
                             WHERE role = 'user' AND length(text) < 2000  -- anchor on what the owner said
                               AND to_tsvector('english', text) @@ plainto_tsquery('english', {_q(best)})
                               AND to_tsvector('english', text) @@ to_tsquery('english', {_q(tsq)})
                             ORDER BY ts_rank_cd(to_tsvector('english', text), to_tsquery('english', {_q(tsq)}), 2) DESC
                             LIMIT 80""")

        def score(hit):
            words = set(re.findall(r'[a-z0-9]{3,}', hit['text'].lower()))
            covered = sum(weights[t] for t in useful if t in words or any(w.startswith(t[:5]) for w in words))
            length = len(hit['text'])
            return covered / (1 + math.log1p(length / 400)) + (0.5 if hit['role'] == 'user' else 0)

        hits.sort(key=score, reverse=True)
        out, seen = [], set()
        for hit in hits:
            if hit['conv_id'] in seen or len(out) >= limit:
                continue
            seen.add(hit['conv_id'])
            around = self.rows(f"""SELECT role, text FROM chat_turns WHERE conv_id = {_q(hit['conv_id'])}
                                   AND ordinal BETWEEN {int(hit['ordinal']) - 1} AND {int(hit['ordinal']) + 2} ORDER BY ordinal""")
            exchange = '\n'.join(f"{r['role']}: {r['text'][:350]}" for r in around)
            out.append({'id': hit['turn_key'][-24:], 'when': hit['at'] or '', 'source': hit['source'],
                        'source_ref': hit['turn_key'], 'text': exchange})
        return out

    # ---------------- settled answers: one current answer per topic, made by the analysts (Fox's only view of the past)
    def settled(self, query: str, limit: int) -> list[dict[str, Any]]:
        tsq = _or_query(query)
        if not tsq:
            return []
        rows = self.rows(f"""SELECT topic_id, topic, answer, status, question_for_lex, settled_at FROM settled_answers
                              WHERE status IN ('settled', 'needs_lex') AND to_tsvector('english', topic || ' ' || answer)
                              @@ to_tsquery('english', {_q(tsq)})
                              ORDER BY ts_rank_cd(to_tsvector('english', topic || ' ' || answer), to_tsquery('english', {_q(tsq)}), 2) DESC
                              LIMIT {int(limit)}""")
        return [{'id': r['topic_id'], 'when': r['settled_at'] or '', 'source': 'settled', 'source_ref': 'settled:' + r['topic_id'],
                 'text': (f"{r['topic']}: {r['answer']}" if r['status'] == 'settled' else
                          f"{r['topic']}: not settled yet. Ask the owner: {r['question_for_lex'] or r['answer']}")} for r in rows]

    # ---------------- decisions the owner made (only reviewed ones reach Fox)
    def decisions(self, query: str, limit: int) -> list[dict[str, Any]]:
        tsq = _or_query(query)
        if not tsq:
            return []
        rows = self.rows(f"""SELECT decision_id, at, decision, lex_quote FROM lex_decisions
                              WHERE status = 'accepted' AND to_tsvector('english', decision || ' ' || coalesce(lex_quote, ''))
                              @@ to_tsquery('english', {_q(tsq)}) ORDER BY at DESC LIMIT {int(limit)}""")
        return [{'id': r['decision_id'], 'when': r['at'] or '', 'source': 'decision', 'source_ref': r['decision_id'],
                 'text': f"the owner decided ({str(r['at'])[:10]}): {r['lex_quote'] or r['decision']}"} for r in rows]

    # ---------------- research: Fox's own findings and reviewed ones
    def research(self, query: str, limit: int) -> list[dict[str, Any]]:
        tsq = _or_query(query)
        if not tsq:
            return []
        return [{'id': r['finding_id'], 'when': r['at'] or '', 'question': r['question'], 'answer': r['answer']}
                for r in self.rows(f"""SELECT finding_id, at, question, answer FROM research_findings
                                       WHERE status = 'accepted' AND to_tsvector('english', question || ' ' || answer)
                                       @@ to_tsquery('english', {_q(tsq)})
                                       ORDER BY ts_rank_cd(to_tsvector('english', question || ' ' || answer),
                                                           to_tsquery('english', {_q(tsq)})) DESC, at DESC LIMIT {int(limit)}""")]

    def save_research(self, row: dict[str, Any]) -> None:
        self.run(f"""INSERT INTO research_findings (finding_id, at, source, conv_id, question, answer, sources, topic, status)
                     VALUES ({_q(row['id'])}, {_q(row['when'])}, 'owl-runner', {_q(row.get('conversation_id'))},
                             {_q(row['question'])}, {_q(row['answer'])}, {_q(json.dumps(row.get('sources') or []))}::jsonb,
                             {_q(row.get('topic'))}, 'accepted')
                     ON CONFLICT (finding_id) DO NOTHING""")

    # ---------------- profile
    def profile_rows(self) -> list[dict[str, Any]]:
        return self.rows("SELECT key, kind, value, tier, learned_at, turn FROM owl_profile_facts ORDER BY learned_at, id")

    def save_fact(self, key, kind, value, tier, learned_at, turn) -> None:
        self.run(f"""INSERT INTO owl_profile_facts (key, kind, value, tier, learned_at, turn)
                     VALUES ({_q(key)}, {_q(kind)}, {_q(json.dumps(value, default=str))}::jsonb, {_q(tier)},
                             {_q(learned_at)}, {_q(turn)})""")

    # ---------------- known solutions
    def solution_exact(self, question: str) -> dict[str, Any] | None:
        found = self.rows(f"""SELECT question, act, reply, dispatch, path, checks FROM owl_known_solutions
                              WHERE normal = {_q(_normal(question))} ORDER BY at DESC LIMIT 1""")
        return found[0] if found else None

    def solution_search(self, query: str, limit: int) -> list[dict[str, Any]]:
        tsq = _or_query(query)
        if not tsq:
            return []
        return [{**r, 'id': str(r['id'])} for r in self.rows(
            f"""SELECT id, question, act, reply, dispatch, path FROM owl_known_solutions
                WHERE to_tsvector('english', question) @@ to_tsquery('english', {_q(tsq)})
                ORDER BY ts_rank_cd(to_tsvector('english', question), to_tsquery('english', {_q(tsq)})) DESC, at DESC
                LIMIT {int(limit)}""")]

    def save_solution(self, row: dict[str, Any]) -> None:
        self.run(f"""INSERT INTO owl_known_solutions (normal, question, act, reply, dispatch, path, checks, at)
                     VALUES ({_q(row['normal'])}, {_q(row['question'])}, {_q(row['act'])}, {_q(row['reply'])},
                             {_q(json.dumps(row.get('dispatch'), default=str))}::jsonb, {_q(json.dumps(row.get('path')))}::jsonb,
                             {_q(json.dumps(row.get('checks') or []))}::jsonb, {_q(row['when'])})""")

    # ---------------- outbox
    def save_outbox(self, row: dict[str, Any]) -> None:
        self.run(f"""INSERT INTO owl_outbox (at, conv_id, turn, kind, engine, prompt, tier, decision)
                     VALUES ({_q(row['at'])}, {_q(row.get('conversation'))}, {_q(row.get('turn'))}, {_q(row.get('kind'))},
                             {_q(row.get('engine'))}, {_q(row.get('prompt'))}, {_q(row.get('tier'))}, {_q(row['decision'])})""")
