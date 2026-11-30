"""Pinned Pathfinder locks and testable evidence for Nemesis review."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from decimal import Decimal, localcontext
import hashlib
import json
import re

from dsh.contracts import validate_safe_rel_path

from .declarative_gates import check_files, validate_checks
from .research_lookup import parse_question, terms
from .worker import checked_path

_LIMIT = 1024 * 1024
_EXACT = frozenset({'text_equals', 'numeric_equals', 'json_equals'})
_LOCKS = _EXACT | {'contains_all', 'not_contains', 'json_subset', 'regex_match', 'bytes_equal_input'}
_NUMBER = re.compile(r'-?[0-9]{1,24}(?:\.[0-9]{1,8})?')


def _read(root, path):
    file = checked_path(root, path)
    if not file.is_file() or file.stat().st_size > _LIMIT:
        raise ValueError(f'Evidence is missing or exceeds 1 MiB: {path}')
    return file.read_bytes()


def _path(raw, prefix):
    if not isinstance(raw, str) or not raw.startswith(prefix):
        raise ValueError(f'Expected a declared path under {prefix}')
    validate_safe_rel_path(raw)
    return raw


def _purpose(value):
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > 600:
        raise ValueError('Every lock needs a brief reason tied to the next step or user goal')
    return value.strip()


def _lock(rule, path, inputs):
    if not isinstance(rule, dict) or set(rule) != {'kind', 'expected'} or rule.get('kind') not in _LOCKS:
        raise ValueError('Use a content or input-relative acceptance check for a Nemesis lock')
    checked = {'path': path, **deepcopy(rule)}
    validate_checks([checked], [path], inputs=inputs)
    return checked


def _declared_outputs(rooms):
    outputs = {}
    aliases = set()
    for rid, room in rooms.items():
        for path in room['outputs']:
            if path.casefold() in aliases:
                raise ValueError('Nemesis output has multiple producers: ' + path)
            aliases.add(path.casefold())
            outputs[path] = rid
    return outputs


def _handoff(entry, rooms, outputs):
    if not isinstance(entry, dict) or set(entry) != {'from_room', 'to_room', 'path', 'purpose', 'check'}:
        raise ValueError('Handoff locks need a producer, consumer, artifact, purpose and check')
    src, dst, path = entry['from_room'], entry['to_room'], _path(entry['path'], 'out/')
    if not isinstance(src, str) or not isinstance(dst, str) or outputs.get(path) != src or dst not in rooms:
        raise ValueError('Handoff lock must name a declared producer and consumer')
    sink = rooms[dst]
    deps = sink['source_room'].get('depends_on', [])
    if f'{src}.{path}' not in deps or path not in sink['inputs']:
        raise ValueError(f'Handoff lock is outside the board route: {src} → {dst} ({path})')
    return {**entry, 'purpose': _purpose(entry['purpose']), 'check': _lock(entry['check'], path, rooms[src]['inputs'])}


def _deliverable(entry, rooms, outputs):
    if not isinstance(entry, dict) or set(entry) != {'path', 'purpose', 'check'}:
        raise ValueError('Deliverable locks need an artifact, purpose and check')
    path = _path(entry['path'], 'out/')
    if path not in outputs:
        raise ValueError('Deliverable lock names an undeclared artifact: ' + path)
    rid = outputs[path]
    return {**entry, 'room_id': rid, 'purpose': _purpose(entry['purpose']),
            'check': _lock(entry['check'], path, rooms[rid]['inputs'])}


def _research_rule(entry, rooms):
    if not isinstance(entry, dict) or set(entry) != {'room_id', 'input', 'output', 'facets', 'purpose'}:
        raise ValueError('A research lock needs a room, input, output, required facets and purpose')
    rid, target, output = entry['room_id'], _path(entry['input'], 'in/'), _path(entry['output'], 'out/')
    if not isinstance(rid, str) or rid not in rooms:
        raise ValueError('Research lock names an undeclared room')
    room = rooms[rid]
    question = (room['source_room'].get('input_contracts', {}).get(target) or {}).get('research_question')
    if not question or target not in room['inputs'] or output not in room['outputs']:
        raise ValueError('Bind the research question and resulting artifact to declared room I/O')
    if any(target.casefold() in {path.casefold() for path in cfg['inputs']}
           for other, cfg in rooms.items() if other != rid):
        raise ValueError('Route the research brief only to its declared next room')
    facets = entry['facets']
    if not isinstance(facets, dict) or not 1 <= len(facets) <= 8:
        raise ValueError('Name one to eight facts the Researcher must establish')
    for label, required in facets.items():
        _purpose(label)
        if (not isinstance(required, list) or not 1 <= len(required) <= 8
                or any(not isinstance(item, str) or len(item.encode()) > 80 or not terms(item) for item in required)):
            raise ValueError('Each research facet needs short source terms')
    return {**deepcopy(entry), 'question': parse_question(question)[0], 'purpose': _purpose(entry['purpose'])}


def _plan_entries(spec, name, *, required=False):
    value = spec.get(name, [])
    if not isinstance(value, list) or len(value) > 128 or (required and not value):
        raise ValueError(f'Nemesis needs a bounded {name} list')
    return value


def build_plan(module_spec, goal, rooms):
    if module_spec is not None and not isinstance(module_spec, dict):
        raise ValueError('Invalid Pathfinder module specification')
    spec = (module_spec or {}).get('nemesis')
    if spec is None:
        return None
    if not isinstance(spec, dict) or set(spec) - {'handoffs', 'deliverables', 'research', 'assertion_outputs'}:
        raise ValueError('Invalid Nemesis plan')
    outputs = _declared_outputs(rooms)
    handoffs = [_handoff(row, rooms, outputs) for row in _plan_entries(spec, 'handoffs')]
    deliverables = [_deliverable(row, rooms, outputs) for row in _plan_entries(spec, 'deliverables', required=True)]
    research = [_research_rule(row, rooms) for row in _plan_entries(spec, 'research')]
    asserted = [_path(path, 'out/') for path in _plan_entries(spec, 'assertion_outputs')]
    if len(set(asserted)) != len(asserted) or any(path not in outputs or not path.endswith('.json') for path in asserted):
        raise ValueError('Assertion outputs must be declared JSON artifacts')
    routes = {(row['from_room'], row['to_room'], row['path']) for row in handoffs}
    expected = {(dep.split('.', 1)[0], rid, dep.split('.', 1)[1])
                for rid, cfg in rooms.items() for dep in cfg['source_room'].get('depends_on', []) if '.' in dep}
    if routes != expected or len(routes) != len(handoffs):
        raise ValueError('Pin one next-step lock for every artifact connection')
    if set(outputs) - {row['path'] for row in handoffs + deliverables}:
        raise ValueError('Each room output needs a next step or a goal deliverable lock')
    if len({row['path'] for row in deliverables}) != len(deliverables):
        raise ValueError('Duplicate deliverable locks')
    if len({row['input'] for row in research}) != len(research):
        raise ValueError('Bind each research input to one next room')
    plan = {'goal': goal, 'room_ids': list(rooms), 'handoffs': handoffs, 'deliverables': deliverables,
            'research': research, 'assertion_outputs': asserted}
    plan['room_contracts'] = {rid: hashlib.sha256(json.dumps(
        {key: cfg[key] for key in ('inputs', 'outputs', 'checks', 'station_id')},
        sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        for rid, cfg in rooms.items()}
    plan['digest'] = hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    return plan


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate assertion field: ' + key)
        result[key] = value
    return result


def _source(root, source, inputs):
    if not isinstance(source, dict) or set(source) != {'path', 'line'}:
        raise ValueError('Name an input and exact source line')
    path, line = source['path'], source['line']
    if not isinstance(path, str) or path not in inputs or type(line) is not int or line < 1:
        raise ValueError('Assertion evidence must come from a declared input, not its own output')
    lines = _read(root, path).decode('utf-8').splitlines()
    if line > len(lines):
        raise ValueError('Assertion cites a missing source line')
    text = lines[line - 1].strip()
    if not text or len(text.encode()) > 4096:
        raise ValueError('Assertion source line must contain 1–4096 bytes')
    return {'path': path, 'line': line, 'value': text}


def _check_assertion(root, value, inputs):
    if not isinstance(value, dict) or not isinstance(value.get('id'), str) or not 1 <= len(value['id'].strip()) <= 120:
        raise ValueError('Give every assertion a stable ID')
    if value.get('kind') == 'quote' and set(value) == {'id', 'kind', 'claim', 'source'}:
        source = _source(root, value['source'], inputs)
        if value['claim'] != source['value']:
            raise ValueError('The claim changes or exceeds the cited source line: ' + value['id'])
        return {'id': value['id'], 'kind': 'quote', 'claim': value['claim'], 'sources': [source]}
    if value.get('kind') in ('add', 'subtract') and set(value) == {'id', 'kind', 'result', 'sources'}:
        if not isinstance(value['sources'], list) or len(value['sources']) != 2:
            raise ValueError('Arithmetic claims need two sourced operands')
        sources = [_source(root, source, inputs) for source in value['sources']]
        operands = [source['value'] for source in sources]
        if any(not _NUMBER.fullmatch(number) for number in operands) or not isinstance(value['result'], str) or not _NUMBER.fullmatch(value['result']):
            raise ValueError('Arithmetic operands and result must be bounded decimal numbers')
        left, right = map(Decimal, operands)
        with localcontext() as context:
            context.prec = 64
            result = left + right if value['kind'] == 'add' else left - right
        if result != Decimal(value['result']):
            raise ValueError('Calculation does not follow from the cited operands: ' + value['id'])
        return {'id': value['id'], 'kind': value['kind'], 'result': str(result), 'sources': sources}
    raise ValueError('Assertion requires an auditable quote or a supported calculation')


def _show_work(root, output, cfg, plan):
    raw = _read(root, output)
    if output in plan['assertion_outputs']:
        value = json.loads(raw, object_pairs_hook=_json_object)
        rows = value.get('assertions') if isinstance(value, dict) and set(value) == {'assertions'} else None
        if not isinstance(rows, list) or not 1 <= len(rows) <= 32:
            raise ValueError('The entire assertion output must contain one to 32 auditable assertions')
        checked = [_check_assertion(root, row, cfg['inputs']) for row in rows]
        if len({row['id'] for row in checked}) != len(checked):
            raise ValueError('Duplicate assertion IDs')
        return {'path': output, 'sha256': hashlib.sha256(raw).hexdigest(), 'assertions': checked}
    locks = [row['check'] for row in plan['handoffs'] + plan['deliverables'] if row['path'] == output]
    exact = next((check for check in cfg['checks'] + locks if check['path'] == output and check['kind'] in _EXACT), None)
    if exact:
        check_files([exact], root)
        return {'path': output, 'sha256': hashlib.sha256(raw).hexdigest(), 'exact_check': exact}
    for source in cfg['inputs']:
        if _read(root, source) == raw:
            return {'path': output, 'sha256': hashlib.sha256(raw).hexdigest(), 'unchanged_from': source}
    raise ValueError('Show the source or calculation for each claim in ' + output)


class Nemesis:
    """Review before checkpoint promotion, with a visible test and source receipt."""

    def __init__(self, plan, rooms):
        self.plan, self.rooms = plan, rooms
        self.reviews = []
        self.research_evidence = {}

    def model_context(self, room_id):
        """Show this room what it needs to defend without supplying exact gate answers."""
        room = self.rooms[room_id]
        handoffs = [{key: row[key] for key in ('path', 'to_room', 'purpose')}
                    for row in self.plan['handoffs'] if row['from_room'] == room_id]
        deliverables = [{key: row[key] for key in ('path', 'purpose')}
                        for row in self.plan['deliverables'] if row['room_id'] == room_id]
        context = {'handoffs': handoffs, 'deliverables': deliverables}
        ledgers = [path for path in room['outputs'] if path in self.plan['assertion_outputs']]
        if ledgers:
            context['assertion_outputs'] = ledgers
            context['show_the_work'] = (
                'Each listed file must be a JSON object with only an assertions array. '
                'Use an id and kind for each assertion. For quote, provide claim equal to the complete source line '
                'and source {path, line}. For add or subtract, provide result as a decimal string and sources '
                'as two ordered {path, line} entries. Cite a declared input with one-based line numbers.'
            )
        previous = next((review for review in reversed(self.reviews)
                         if review['stage'] == 'handoff' and review['room_id'] == room_id), None)
        if previous and not previous['ok']:
            context['previous_hold'] = previous['message']
        return context

    def verify_room(self, room_id, root):
        cfg = self.rooms[room_id]
        rows = [row for row in self.plan['handoffs'] if row['from_room'] == room_id]
        review = {'stage': 'handoff', 'room_id': room_id, 'lock_digest': self.plan['digest'], 'ok': False,
                  'locks': deepcopy(rows), 'work': []}
        self.reviews.append(review)
        try:
            for row in rows:
                check_files([row['check']], root)
            for output in cfg['outputs']:
                review['work'].append(_show_work(root, output, cfg, self.plan))
            self._verify_research_use(room_id, root, review['work'])
        except (ValueError, OSError, UnicodeError) as error:
            review['message'] = str(error)[:300]
            raise ValueError(f'NEMESIS_HANDOFF: {error}') from error
        review.update(ok=True, message='Downstream locks and assertion support verified')

    def verify_exit(self, root):
        review = {'stage': 'goal', 'lock_digest': self.plan['digest'], 'ok': False,
                  'locks': deepcopy(self.plan['deliverables'])}
        self.reviews.append(review)
        try:
            for row in self.plan['deliverables']:
                check_files([row['check']], root)
        except (ValueError, OSError) as error:
            review['message'] = str(error)[:300]
            raise ValueError(f'NEMESIS_GOAL: {error}') from error
        review.update(ok=True, message='Goal deliverable locks verified')

    def research_rule(self, path, query):
        question = parse_question(query)[0]
        for row in self.plan['research']:
            if path == row['input'] and question == row['question']:
                return row
        raise ValueError('NEMESIS_RESEARCH: bind the exact question to its declared next room')

    def filter_research(self, rule, findings):
        review = {'stage': 'research', 'room_id': rule['room_id'], 'lock_digest': self.plan['digest'],
                  'question': rule['question'], 'required': sorted(rule['facets']), 'ok': False}
        self.reviews.append(review)
        finalists, covered = [], set()
        values = defaultdict(set)
        facets = {label: set().union(*(terms(word) for word in words)) for label, words in rule['facets'].items()}
        self.research_evidence.pop(rule['input'], None)
        for item in findings:
            approved = []
            for line in item['excerpt'].splitlines():
                if re.search(r'\b(?:unknown|unavailable|not (?:published|announced|established|available)|to be determined)\b',
                             line, flags=re.IGNORECASE):
                    continue
                found = {label for label, need in facets.items() if need <= terms(line)}
                if not found:
                    continue
                key = _NUMBER.sub('#', line.casefold())
                numbers = tuple(_NUMBER.findall(line))
                if numbers:
                    values[key].add(numbers)
                covered.update(found)
                approved.append(line)
            if approved:
                finalists.append({**item, 'excerpt': '\n'.join(approved)})
        review.update(covered=sorted(covered), sources=[item['source'] for item in finalists])
        if any(len(options) > 1 for options in values.values()):
            review['message'] = 'Conflicting values in matching source passages'
            raise ValueError('NEMESIS_RESEARCH: ' + review['message'])
        if set(facets) - covered:
            review['message'] = 'Missing requested evidence for ' + ', '.join(sorted(set(facets) - covered))
            raise ValueError('NEMESIS_RESEARCH: ' + review['message'])
        self.research_evidence[rule['input']] = {line.strip() for item in finalists for line in item['excerpt'].splitlines()}
        review.update(ok=True, message='Evidence covers the requested facets')
        return finalists

    def _verify_research_use(self, room_id, root, work):
        for row in self.plan['research']:
            if row['room_id'] != room_id:
                continue
            proof = next(item for item in work if item['path'] == row['output'])
            scoped = self.research_evidence.get(row['input'])
            citations = [(item['path'], source['value']) for item in work
                         for assertion in item.get('assertions', [])
                         for source in assertion['sources'] if source['path'] == row['input']]
            if scoped is not None and any(quote not in scoped for _, quote in citations):
                raise ValueError('Every citation from the brief must quote an approved research passage')
            source_bytes = _read(root, row['input'])
            if hashlib.sha256(source_bytes).hexdigest() == proof['sha256']:
                continue
            quotes = [quote for path, quote in citations if path == row['output']]
            for required in row['facets'].values():
                wanted = set().union(*(terms(word) for word in required))
                if not any(wanted <= terms(quote) for quote in quotes):
                    raise ValueError('The declared output does not show how it used all required research')
