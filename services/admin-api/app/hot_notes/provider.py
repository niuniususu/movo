"""Xiaohongshu collector backed by the MIT-licensed ReaJason/xhs client."""
from __future__ import annotations

import inspect
import time
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from app.repositories.model_repository import decrypt_secret

from .errors import HotNotesError

REQUIRED_COOKIE_NAMES = ('a1', 'web_session', 'webid')


@dataclass(frozen=True)
class CollectorConfig:
    cookie: str
    sign_url: str
    proxy_url: str = ''
    timeout_seconds: float = 15.0
    delay_seconds: float = 3.0
    max_search_notes: int = 10


def cookie_names(cookie: str) -> set[str]:
    names: set[str] = set()
    for part in str(cookie or '').split(';'):
        if '=' not in part:
            continue
        name = part.split('=', 1)[0].strip().lower()
        if name:
            names.add(name)
    return names


def validate_collector_config(config: CollectorConfig) -> None:
    missing = [name for name in REQUIRED_COOKIE_NAMES if name not in cookie_names(config.cookie)]
    if missing:
        raise HotNotesError(
            'invalid_collector_cookie',
            'Collector cookie is missing required fields: ' + ', '.join(missing) + '.',
            503,
        )
    if not str(config.sign_url or '').lower().startswith(('http://', 'https://')):
        raise HotNotesError('collector_not_configured', 'Collector sign service URL is not configured.', 503)


def collector_config_from_doc(doc: dict[str, Any] | None) -> CollectorConfig:
    data = doc if isinstance(doc, dict) else {}
    encrypted = str(data.get('cookieEncrypted') or '')
    try:
        cookie = decrypt_secret(encrypted) if encrypted else ''
    except Exception as exc:
        raise HotNotesError('collector_cookie_unreadable', 'Stored collector cookie could not be decrypted.', 503) from exc
    config = CollectorConfig(
        cookie=cookie,
        sign_url=str(data.get('signUrl') or '').strip(),
        proxy_url=str(data.get('proxyUrl') or '').strip(),
        timeout_seconds=float(data.get('requestTimeoutSeconds') or 15),
        delay_seconds=float(data.get('requestDelaySeconds') if data.get('requestDelaySeconds') is not None else 3),
        max_search_notes=int(data.get('maxSearchNotes') or 10),
    )
    validate_collector_config(config)
    return config


def _error_for(exc: Exception) -> HotNotesError:
    name = type(exc).__name__
    text = ' '.join(str(exc).split())[:300]
    if name == 'NeedVerifyError':
        return HotNotesError('verification_required', 'Xiaohongshu requires human verification for this account or IP.', 502)
    if name == 'IPBlockError':
        return HotNotesError('ip_blocked', 'Xiaohongshu blocked the current IP; try a different proxy or wait.', 502)
    if name == 'SignError':
        return HotNotesError('sign_failed', 'Xiaohongshu rejected the request signature.', 502)
    if 'timeout' in name.lower():
        return HotNotesError('upstream_timeout', 'The Xiaohongshu request timed out.', 504)
    if name == 'DataFetchError':
        return HotNotesError('upstream_rejected', 'Xiaohongshu rejected the request: ' + text, 502)
    return HotNotesError('collector_error', 'Xiaohongshu collector failed: ' + (text or name), 502)


def _external_sign(config: CollectorConfig) -> Callable[..., dict[str, str]]:
    def sign(uri: str, data: Any = None, a1: str = '', web_session: str = '') -> dict[str, str]:
        payload = {'uri': uri, 'data': data, 'a1': a1, 'web_session': web_session}
        try:
            with httpx.Client(timeout=min(max(config.timeout_seconds, 1), 30)) as client:
                response = client.post(config.sign_url, json=payload)
                if response.status_code >= 400:
                    raise HotNotesError('sign_service_rejected', 'Sign service rejected the request.', 502)
                body = response.json()
        except HotNotesError:
            raise
        except Exception as exc:
            raise HotNotesError('sign_service_unavailable', 'Could not reach the collector sign service.', 502) from exc
        if not isinstance(body, dict) or not body.get('x-s') or not body.get('x-t'):
            raise HotNotesError('sign_service_rejected', 'Sign service returned an unexpected payload.', 502)
        return {'x-s': str(body['x-s']), 'x-t': str(body['x-t'])}
    return sign


class XhsCollector:
    """Thin sync adapter around xhs.XhsClient; service calls it in a worker thread."""

    def __init__(self, *, client: Any, enums: dict[str, Any], config: CollectorConfig) -> None:
        self._client = client
        self._enums = enums
        self._config = config

    def search(self, keyword: str, *, sort: str = 'popular', note_type: str = 'image', page: int = 1, page_size: int = 20) -> list[dict[str, Any]]:
        sort_enum = self._enums['sort'].get(sort) or self._enums['sort']['general']
        type_enum = self._enums['type'].get(note_type) or self._enums['type']['all']
        try:
            result = self._client.get_note_by_keyword(keyword, page=page, page_size=page_size, sort=sort_enum, note_type=type_enum)
        except Exception as exc:
            raise _error_for(exc) from exc
        if not isinstance(result, dict):
            raise HotNotesError('search_invalid_response', 'Xiaohongshu search returned an unexpected response.', 502)
        items = result.get('items')
        return items if isinstance(items, list) else []

    def get_note(self, note_id: str, xsec_token: str = '', xsec_source: str = 'pc_feed') -> dict[str, Any]:
        fn = self._client.get_note_by_id
        try:
            params = inspect.signature(fn).parameters
            if 'xsec_token' in params:
                raw = fn(note_id, xsec_token or '', xsec_source or 'pc_feed')
            else:
                raw = fn(note_id)
        except Exception as exc:
            raw = None
            error = exc
        else:
            error = None
        if raw is None and not xsec_token:
            html_fn = getattr(self._client, 'get_note_by_id_from_html', None)
            if callable(html_fn):
                try:
                    html_params = inspect.signature(html_fn).parameters
                    raw = html_fn(note_id, '', xsec_source or 'pc_feed') if 'xsec_token' in html_params else html_fn(note_id)
                    error = None
                except Exception as exc:
                    error = exc
        if error is not None:
            raise _error_for(error) from error
        if raw is None or not isinstance(raw, dict):
            raise HotNotesError('note_not_found', 'Xiaohongshu returned no note data.', 404)
        return raw


def build_xhs_collector(config: CollectorConfig) -> XhsCollector:
    validate_collector_config(config)
    try:
        from xhs import SearchNoteType, SearchSortType, XhsClient
    except Exception as exc:
        raise HotNotesError('collector_unavailable', 'The xhs collector package is not installed.', 503) from exc
    proxies = {'http': config.proxy_url, 'https': config.proxy_url} if config.proxy_url else None
    client = XhsClient(
        cookie=config.cookie,
        timeout=max(1, min(int(config.timeout_seconds), 120)),
        proxies=proxies,
        sign=_external_sign(config),
    )
    enums = {
        'sort': {'general': SearchSortType.GENERAL, 'popular': SearchSortType.MOST_POPULAR, 'latest': SearchSortType.LATEST},
        'type': {'all': SearchNoteType.ALL, 'video': SearchNoteType.VIDEO, 'image': SearchNoteType.IMAGE},
    }
    return XhsCollector(client=client, enums=enums, config=config)
