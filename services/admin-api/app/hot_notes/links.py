"""Extract and resolve Xiaohongshu note links from user-provided share text."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

import httpx

from .errors import HotNotesError

URL_RE = re.compile(r'https?://[^\s<>"\'\u3000，。；！？、）】]+', re.I)
NOTE_PATH_RE = re.compile(r'/(?:explore|discovery/item|user/profile/[^/]+)/([0-9a-f]{24})(?:/|$)')
SHORT_HOSTS = {'xhslink.com', 'xhslink.cn'}
CONTENT_ROOTS = ('xiaohongshu.com', 'rednote.com')
BROWSER_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
    'Accept-Language': 'zh-CN,zh;q=0.9',
}


@dataclass(frozen=True)
class XhsTarget:
    note_id: str
    xsec_token: str
    xsec_source: str
    canonical_url: str
    original_url: str


def _host_matches(host: str, roots: tuple[str, ...]) -> bool:
    host = host.lower().strip('.')
    return any(host == root or host.endswith('.' + root) for root in roots)


def _is_content_host(host: str) -> bool:
    return _host_matches(host, CONTENT_ROOTS)


def _is_short_host(host: str) -> bool:
    return host.lower() in SHORT_HOSTS


def extract_share_url(text: str) -> str:
    """Return the first URL from share copy such as the Xiaohongshu share card text."""
    match = URL_RE.search(html.unescape(str(text or '')))
    if not match:
        raise HotNotesError('invalid_share_text', 'No URL was found in the shared text.', 422)
    return match.group(0).rstrip('.,;:!?)]}>"\'')


def parse_note_url(url: str, *, original_url: str = '') -> XhsTarget | None:
    parsed = urlsplit(url)
    host = (parsed.hostname or '').lower()
    if not _is_content_host(host):
        return None
    match = NOTE_PATH_RE.search(parsed.path or '')
    if not match:
        return None
    note_id = match.group(1)
    query = parse_qs(parsed.query)
    token = str((query.get('xsec_token') or [''])[0] or '')
    source = str((query.get('xsec_source') or ['pc_feed'])[0] or 'pc_feed')
    canonical_query = urlencode({'xsec_token': token, 'xsec_source': source}) if token else urlencode({'xsec_source': source})
    canonical = urlunsplit(('https', 'www.xiaohongshu.com', f'/explore/{note_id}', canonical_query, ''))
    return XhsTarget(note_id, token, source, canonical, original_url or url)


async def resolve_xhs_target(text: str, client: httpx.AsyncClient) -> XhsTarget:
    """Resolve a full note URL or a short xhslink URL from pasted share text."""
    original_url = extract_share_url(text)
    parsed = urlsplit(original_url)
    host = (parsed.hostname or '').lower()
    if not (_is_content_host(host) or _is_short_host(host)):
        raise HotNotesError('unsupported_link', 'Only Xiaohongshu note links and xhslink short links are supported.', 422)
    if _is_content_host(host):
        target = parse_note_url(original_url)
        if target is None:
            raise HotNotesError('invalid_note_link', 'The link is not a Xiaohongshu note detail link.', 422)
        return target

    current = original_url
    response = None
    for _ in range(5):
        try:
            response = await client.get(current, headers=BROWSER_HEADERS, follow_redirects=False)
        except httpx.HTTPError as exc:
            raise HotNotesError('link_resolution_failed', 'Could not resolve the short link.', 502) from exc
        location = response.headers.get('location') or ''
        if response.is_redirect and location:
            current = urljoin(current, location)
            next_host = (urlsplit(current).hostname or '').lower()
            if not (_is_content_host(next_host) or _is_short_host(next_host)):
                raise HotNotesError('unsupported_link', 'The short link redirected to an unsupported host.', 422)
            target = parse_note_url(current, original_url=original_url)
            if target is not None:
                return target
            if not _is_short_host(next_host):
                raise HotNotesError('invalid_note_link', 'The short link did not point to a Xiaohongshu note.', 422)
            continue
        break
    if response is None or response.status_code >= 400 or response.is_redirect:
        raise HotNotesError('link_resolution_failed', 'Could not resolve the short link.', 502)

    target = parse_note_url(str(response.url), original_url=original_url)
    if target is not None:
        return target
    body = html.unescape(response.text or '')
    for candidate in URL_RE.findall(body):
        candidate = candidate.rstrip('.,;:!?)]}>"\'')
        target = parse_note_url(candidate, original_url=original_url)
        if target is not None:
            return target
    raise HotNotesError('invalid_note_link', 'Could not find a note id in the resolved link.', 422)
