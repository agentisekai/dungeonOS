"""Direct loopback HTTP to a local model server (Ollama or Colibri) only: no ambient proxies, DNS aliases or redirects.

This is a transport boundary, not a whole-host airgap or an OS egress policy.
"""
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


_API_PATHS = {'/api/tags': 'GET', '/api/ps': 'GET', '/api/chat': 'POST',  # Ollama
              '/v1/models': 'GET', '/v1/chat/completions': 'POST'}  # Colibri (OpenAI-style)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _parts(value):
    if not isinstance(value, str) or len(value) > 4096 or any(ord(c) <= 32 or ord(c) == 127 for c in value):
        raise ValueError('Local model URL must be bounded explicit loopback HTTP')
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError('Invalid local model URL authority') from None
    if (parts.scheme != 'http' or parts.hostname not in ('127.0.0.1', 'localhost', '::1')
            or parts.username is not None or parts.password is not None or parts.query or parts.fragment
            or '?' in value or '#' in value or port is not None and not 1 <= port <= 65535):
        raise ValueError('Local model URL requires direct credential-free loopback HTTP')
    return parts


def validate_loopback_endpoint(endpoint):
    parts = _parts(endpoint)
    if parts.path:
        raise ValueError('Local model endpoint must not contain a path')
    return endpoint


def _request(value):
    original = value if isinstance(value, Request) else Request(value)
    parts = _parts(original.full_url)
    if parts.path not in _API_PATHS or original.has_proxy():
        raise ValueError('Local model request must use its direct declared API path')
    expected_method = _API_PATHS[parts.path]
    if original.get_method() != expected_method:
        raise ValueError('Local model request method differs from its declared API')
    host = original.get_header('Host')
    if host is not None and host.casefold() != parts.netloc.casefold():
        raise ValueError('Local model Host header differs from its direct endpoint')
    # Numeric targets avoid a mutable localhost resolver mapping to a nonlocal IP.
    target = '[::1]' if parts.hostname == '::1' else '127.0.0.1'
    target += ':' + str(parts.port or 80)
    url = urlunsplit(('http', target, parts.path, '', ''))
    return Request(url, data=original.data, headers=dict(original.header_items()),
                   method=original.get_method())


def urlopen(value, *, timeout):
    """Keep a module-level patchable urlopen seam without using urllib globals."""
    request = _request(value)
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    response = opener.open(request, timeout=timeout)
    try:
        if response.geturl() != request.full_url:
            raise ValueError('Local model response escaped its direct request URL')
    except BaseException:
        response.close()
        raise
    return response
