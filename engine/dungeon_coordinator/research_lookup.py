"""Find evidence in approved public source indexes without exporting the question."""

from __future__ import annotations

from collections import Counter
from html.parser import HTMLParser
from http.client import HTTPSConnection
from ipaddress import ip_address
import re
import socket
from urllib.parse import urljoin, urlsplit, urlunsplit

from .source_fidelity import CREDENTIAL_PATTERN

_MAX_PAGE_BYTES = 384 * 1024
_MAX_INDEXES = 4
_MAX_CANDIDATES = 6
_SKIP = frozenset({'script', 'style', 'noscript', 'svg', 'nav', 'head', 'footer'})
_PASSAGES = frozenset({'p', 'dd', 'td', 'pre', 'blockquote'})
_COMMON = frozenset('about and are apply applicable can could does find fetch for how information its lead need of on possible '
                    'provide required search should the this what when where which who will with would you'.split())
_HTTP_URL = re.compile(r'https?://[^\s<>"\x27]+', re.IGNORECASE)


def parse_question(request):
    leads = tuple(url.rstrip('.,;!?)]}') for url in _HTTP_URL.findall(request)[:2])
    question = _HTTP_URL.sub('', request)
    question = re.sub(r'\b(?:possible\s+)?(?:source\s+)?lead\s*:\s*[\s.,;!?()[\]]*$', '', question, flags=re.IGNORECASE)
    return ' '.join(question.split()).strip(' ,;:()[]'), leads


def terms(text):
    return {token for token in re.findall(r'[a-z0-9]{2,}', text.casefold()) if token not in _COMMON}


def _safe_source_url(raw, allowed_domains):
    if not isinstance(raw, str) or not raw or len(raw) > 2048 or re.search(r'[\s\\]', raw) or CREDENTIAL_PATTERN.search(raw):
        raise ValueError('Q2_URL_SCHEME_REJECTED: a plain HTTPS source URL is required')
    parsed = urlsplit(raw)
    host = parsed.hostname or ''
    if (parsed.scheme != 'https' or not host or parsed.username or parsed.password
            or parsed.port not in (None, 443) or parsed.query):
        raise ValueError('Q2_URL_SCHEME_REJECTED: use plain HTTPS source URLs without query parameters')
    if not any(host == domain or host.endswith('.' + domain) for domain in allowed_domains):
        raise ValueError(f'Q2_DOMAIN_NOT_ALLOWLISTED: {host} is not an approved research source')
    return urlunsplit(('https', host, parsed.path or '/', '', ''))


def research_source_settings(config):
    domains = config.get('researcher_allowed_domains', [])
    indexes = config.get('researcher_source_indexes', [])
    if (not isinstance(domains, (list, tuple)) or len(domains) > 32
            or any(not isinstance(domain, str) or not re.fullmatch(
                r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?\.[a-z]{2,63}', domain.casefold().rstrip('.'))
                for domain in domains)):
        raise ValueError('Researcher allowed domains must be public DNS names')
    if not isinstance(indexes, (list, tuple)) or len(indexes) > _MAX_INDEXES:
        raise ValueError(f'Researcher supports at most {_MAX_INDEXES} approved source indexes')
    normalized = tuple(dict.fromkeys(domain.casefold().rstrip('.') for domain in domains))
    return normalized, tuple(dict.fromkeys(_safe_source_url(url, normalized) for url in indexes))


def _fetch_text(url):
    # Resolve once and pin that address while retaining the original TLS host.
    # No proxy, redirect, or question text participates in the request.
    parsed = urlsplit(url)
    addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError('Research source does not resolve exclusively to public addresses')
    peer = addresses[0][4][0]
    connector = HTTPSConnection(parsed.hostname, timeout=5)
    connector._create_connection = lambda _address, timeout, source_address=None: socket.create_connection(
        (peer, 443), timeout, source_address)
    try:
        connector.request('GET', parsed.path or '/',
                          headers={'User-Agent': 'DungeonOS-Researcher/1.0', 'Accept': 'text/html,text/plain'})
        with connector.getresponse() as response:
            media = (response.getheader('Content-Type') or '').split(';')[0].strip().lower()
            if response.status != 200 or media not in ('text/plain', 'text/html', 'application/xhtml+xml'):
                raise ValueError('Research source needs a successful text or HTML response')
            return response.read(_MAX_PAGE_BYTES).decode('utf-8', errors='replace')
    finally:
        connector.close()


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.links = []
        self._anchor = None
        self._skip = None
        self._passage_depth = 0
        self._html = False

    def handle_starttag(self, tag, attrs):
        self._html = True
        if self._skip is None and tag in _SKIP:
            self._skip = tag
        if self._skip is not None:
            return
        if tag in _PASSAGES:
            self._passage_depth += 1
        if tag in _PASSAGES or (tag == 'br' and self._passage_depth):
            self.text.append('\n')
        if tag == 'a':
            self._anchor = dict(attrs).get('href'), []

    def handle_data(self, data):
        if self._skip is not None:
            return
        if self._anchor is not None:
            self._anchor[1].append(data)
        if self._passage_depth:
            self.text.append(re.sub(r'\s+', ' ', data))
        elif not self._html:
            self.text.append(data)

    def handle_endtag(self, tag):
        if self._skip is not None:
            if tag == self._skip:
                self._skip = None
            return
        if tag == 'a' and self._anchor is not None:
            href, label = self._anchor
            if href:
                self.links.append((href, ''.join(label)))
            self._anchor = None
        if tag in _PASSAGES:
            self._passage_depth = max(0, self._passage_depth - 1)
            self.text.append('\n')


def _page(text):
    page = _Page()
    page.feed(text)
    page.close()
    return page


def relevant_excerpt(wanted, text, source=''):
    """Choose the passages with the best query overlap, keeping source order."""
    passages = list(dict.fromkeys(' '.join(line.split()) for line in text.splitlines()))
    matching = [(index, value, wanted & terms(value)) for index, value in enumerate(passages)
                if len(value.encode()) >= 20]
    counts = Counter(term for _, _, hits in matching for term in hits)
    from_source = wanted & terms(source)
    candidates = [item for item in matching if item[2] and (len(item[2]) >= 2 or len(from_source) >= 2)]
    chosen = sorted(candidates, key=lambda row: (-sum(1 / counts[t] ** 0.5 for t in sorted(row[2])), row[0]))[:3]
    return '\n'.join(value for _, value, _ in sorted(chosen)).encode()[:1200].decode('utf-8', errors='ignore')


def _read(url, fetch):
    try:
        return _page(fetch(url)[:_MAX_PAGE_BYTES])
    except (OSError, UnicodeError, ValueError):
        return None


def collect_public_evidence(wanted, leads, domains, indexes, fetcher=None, *, direct_leads=True, limit=4):
    """Use leads for ranking and search approved indexes with local term matching."""
    fetch = fetcher or _fetch_text
    approved, notices = [], []
    for lead in leads:
        try:
            approved.append(_safe_source_url(lead, domains))
        except ValueError as error:
            notices.append(str(error))
    candidates, pages = {}, {}
    for index in indexes:
        page = _read(index, fetch)
        if page is None:
            continue
        pages[index] = page
        index_candidates = {}
        for href, label in page.links:
            try:
                url = _safe_source_url(urljoin(index, href), domains)
            except ValueError:
                continue
            score = len(wanted & terms(label + ' ' + urlsplit(url).path))
            if score >= 2:
                index_candidates[url] = max(score, index_candidates.get(url, 0))
        if not index_candidates:
            candidates.setdefault(index, 0)
        for url, score in index_candidates.items():
            candidates[url] = max(score, candidates.get(url, 0))
    for url in approved:
        if direct_leads or url in candidates:
            candidates[url] = candidates.get(url, 0) + 10
    findings = []
    for url in sorted(candidates, key=lambda key: (-candidates[key], key))[:_MAX_CANDIDATES]:
        page = pages.get(url) or _read(url, fetch)
        if page is None:
            continue
        excerpt = relevant_excerpt(wanted, ''.join(page.text), urlsplit(url).path)
        if excerpt:
            findings.append({'source': url, 'excerpt': excerpt})
        if len(findings) >= limit:
            break
    return findings, notices
