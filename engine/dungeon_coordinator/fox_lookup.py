"""Fox's lookup: find public pages about each thing the owner named and keep the lines that state the wanted facts.

Owner, 2026-11-28, asked where the lookup may look: "Search, then read results" - Fox sends only the item name
plus a few plain words to DuckDuckGo, then reads the top result pages; the text goes through the privacy filter
first, and if that finds anything personal Fox stops and asks instead of sending.

What leaves this machine: one search line per item (the name and the names of the facts wanted), and plain page
requests to the result pages, made with the engine's own safe page reader (public addresses only, no redirects,
size cap). Nothing else of the request or the conversation is sent.

Why the lines are picked here and not by the engine's researcher: tried first, 2026-11-28. Its passage picker
ranks paragraphs by words shared with the question and drops anything under 20 bytes, so on a product page it
returned sales sentences and never a specification row (each table cell is its own short passage). Here a page
is read row by row, and a line is kept when it names one of the facts wanted.
"""
from __future__ import annotations

from html.parser import HTMLParser
from http.client import HTTPSConnection
import re
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit

SEARCH_HOST, SEARCH_PATH = 'lite.duckduckgo.com', '/lite/?q='
EVIDENCE = 'in/evidence.md'
NOTHING = 'No public page was found for any of the items.'
# words of a request that say what to make, not what it is about
_NOISE = frozenset('a an and are as at be by can could csv do document each file find for from get give how i in into is it '
                   'list make me my of on or please report sheet should show spreadsheet table that the their them these this '
                   'three two four five six to up using want what which with write you your compare comparing comparison '
                   'create build some'.split())
_SKIP = frozenset({'script', 'style', 'noscript', 'svg', 'nav', 'head', 'footer', 'form', 'button'})
_LINE = frozenset({'tr', 'li', 'p', 'dt', 'dd', 'h1', 'h2', 'h3', 'h4'})


def topic_words(request, limit=5):
    """The few plain words that say what the request is about."""
    words = [word for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]*", str(request or '')) if word.casefold() not in _NOISE]
    return list(dict.fromkeys(words))[:limit]


def clear_to_send(service, text):
    """Only text the privacy filter finds nothing personal in may be sent. No filter means nothing is sent."""
    try:
        found = service.cloud_filter.detector().detect(text)
    except Exception as error:  # noqa: BLE001  not set up, or it could not start: hold, never send unchecked
        return False, 'the privacy filter is not ready (' + type(error).__name__ + ')'
    kinds = sorted({str(span.get('entity_type')) for span in found})
    return (not found), ('it looks like it contains personal details (' + ', '.join(kinds) + ')' if found else '')


class _Results(HTMLParser):
    """The results page as (page address, the summary shown under it)."""
    def __init__(self):
        super().__init__()
        self.results, self._in_summary = [], False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        href = attrs.get('href') or ''
        if tag == 'a' and 'uddg=' in href:
            target = unquote((parse_qs(urlsplit(href).query).get('uddg') or [''])[0])
            host = (urlsplit(target).hostname or '').casefold()
            if target.startswith('https://') and host and not host.endswith('duckduckgo.com') and all(target != r['url'] for r in self.results):
                self.results.append({'url': target, 'summary': ''})
        elif tag == 'td':
            self._in_summary = 'result-snippet' in (attrs.get('class') or '')

    def handle_endtag(self, tag):
        if tag == 'td':
            self._in_summary = False

    def handle_data(self, data):
        if self._in_summary and self.results:
            self.results[-1]['summary'] = ' '.join((self.results[-1]['summary'] + ' ' + data).split())[:400]


def search(query):
    """Results for one search line, from DuckDuckGo's plain page: each page address with the summary shown
    under it. If the search refuses an automated reader, that is the answer: nothing is worked around."""
    connection = HTTPSConnection(SEARCH_HOST, timeout=8)
    try:
        connection.request('GET', SEARCH_PATH + quote_plus(query),
                           headers={'User-Agent': 'DungeonOS-Researcher/1.0', 'Accept': 'text/html'})
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError(f'the search answered {response.status}')
            page = response.read(384 * 1024).decode('utf-8', errors='replace')
    finally:
        connection.close()
    parser = _Results()
    parser.feed(page)
    return parser.results


class _Lines(HTMLParser):
    """A page as lines: one per table row (cells joined), list item, paragraph or heading."""
    def __init__(self):
        super().__init__()
        self.lines, self._parts, self._skip = [], [], 0

    def _flush(self):
        line = ' '.join(' '.join(self._parts).split())
        if 6 <= len(line) <= 220 and line not in self.lines:
            self.lines.append(line)
        self._parts = []

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self._skip += 1
        elif tag in _LINE:
            self._flush()
        elif tag in ('td', 'th') and self._parts:
            self._parts.append('|')

    def handle_endtag(self, tag):
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in _LINE:
            self._flush()

    def handle_data(self, data):
        if not self._skip and data.strip():
            self._parts.append(data.strip())


def page_lines(html):
    parser = _Lines()
    parser.feed(html)
    parser._flush()
    return parser.lines


def _fact_words(fact):
    return [word for word in re.findall(r'[a-z0-9]+', fact.casefold()) if len(word) >= 3 or word in ('os',)]


def lines_for(facts, lines, per_fact=2):
    """The lines that name a wanted fact, at most a few per fact, in page order. A script picks; nothing is rewritten."""
    kept = []
    for fact in facts:
        words = _fact_words(fact)
        hits = [line for line in lines if words and any(re.search(r'\b' + re.escape(word), line.casefold()) for word in words)
                and re.search(r'\d|:|\|', line)]
        for line in sorted(hits, key=len)[:per_fact]:
            if line not in kept:
                kept.append(line)
    return [line for line in lines if line in kept]


def lookup(service, names, request, facts=None, *, searcher=None, fetcher=None, budget=1950):
    """Evidence for each name: {'evidence': text for the room, 'found': {name: [pages]}, 'held': {name: why}}.

    One search and at most two pages per name. The room's input is small, so the budget is shared between the
    names; what does not fit is cut, never summarised."""
    from .research_lookup import _fetch_text, _safe_source_url
    find, fetch = searcher or search, fetcher or _fetch_text
    facts = [str(fact).strip() for fact in facts or [] if str(fact).strip()][:6] or topic_words(request)
    share = max(240, budget // max(1, len(names)))
    sections, found, held = [], {}, {}
    for name in names[:8]:
        line = ' '.join((name + ' ' + ' '.join(facts)).split())[:200]
        clear, why = clear_to_send(service, line)
        if not clear:
            held[name] = 'not searched: ' + why
            continue
        try:
            results = [row for row in find(line) if re.fullmatch(r'https://[^\s\\]+', row['url'])][:6]
        except (OSError, ValueError) as error:
            held[name] = 'the search did not work: ' + str(error)[:120]
            continue
        # a result counts only when its summary or address is about this item, not a neighbour of it
        words = re.findall(r'[a-z0-9]+', name.casefold())
        marks = [word for word in words if len(word) >= 3 and not re.search(r'\d', word)]
        # a model number must be there exactly: SER5 is not SER6 or SER50, 13 is not 130
        numbers = [re.compile(r'(?<![0-9])' + re.escape(word) + r'(?![0-9])') for word in words if re.search(r'\d', word)]
        about = lambda text: (all(number.search(text.casefold()) for number in numbers)
                              and sum(mark in text.casefold() for mark in marks) >= max(1 if marks else 0, len(marks) - 1))
        parts, sources = [], []
        for row in [row for row in results if about(row['summary'] + ' ' + row['url'])][:3]:
            kept = [row['summary']] if len(row['summary']) >= 20 and about(row['summary']) else []
            try:
                # the page is asked for by its plain address; whatever followed a question mark is not sent
                safe = _safe_source_url(row['url'].split('?')[0], [(urlsplit(row['url']).hostname or '').casefold()])
                kept += [item for item in lines_for(facts, page_lines(fetch(safe))) if item not in kept]
            except (OSError, ValueError, UnicodeError):
                pass  # many shops answer an automated reader with nothing; the summary still stands
            if kept:
                sources.append(row['url'].split('?')[0])
                parts.append('Source: ' + row['url'].split('?')[0] + '\n' + '\n'.join('- ' + item for item in kept[:5]))
        if not parts:
            held[name] = 'the search returned nothing about it' if not results else 'the results did not state the facts in a readable way'
            continue
        found[name] = sources
        sections.append(f'## {name}\n' + '\n'.join(parts).encode()[:share].decode('utf-8', errors='ignore'))
    return {'evidence': ('\n\n'.join(sections) if sections else NOTHING) + '\n', 'found': found, 'held': held, 'facts': facts}


def lookup_words(result, names):
    """What the lookup did, in plain words for the chat."""
    got = [name for name in names if name in result['found']]
    lines = [f"Looked up {len(got)} of {len(names)}: " + '; '.join(f"{name} ({', '.join(urlsplit(u).hostname or u for u in result['found'][name])})"
                                                                   for name in got)] if got else ['The lookup found nothing.']
    lines += [f'{name}: {why}' for name, why in result['held'].items()]
    return '\n'.join(lines)


def unknown_note(table):
    """How much of a made table is real: counts the value cells that say unknown."""
    rows = [line.split(',') for line in str(table or '').strip().splitlines()[1:] if ',' in line]
    cells = [cell.strip().casefold() for row in rows for cell in row[1:]]
    if not cells:
        return ''
    missing = sum(cell == 'unknown' for cell in cells)
    return f'{len(cells) - missing} of {len(cells)} values came from the pages; {missing} are unknown.'
