"""Re-sign object-storage URLs embedded in artifact HTML at read time."""
from __future__ import annotations

import re
from typing import Any

from app.utils.oss_uploader import ObjectStorageClient

_URL_ATTR_RE = re.compile(r"(?P<prefix>\b(?:src|href)=[\"'])(?P<url>[^\"']+)(?P<suffix>[\"'])", re.IGNORECASE)
_MEDIA_KEYS = frozenset({"src", "url", "imageUrl", "poster", "thumbnail"})
_MEDIA_LIST_KEYS = frozenset({"images", "items"})


def _resign_url(url: str, store: Any, resolver: Any) -> str:
    if not url or url.startswith(("data:", "mailto:", "#")):
        return url
    try:
        object_key = str(resolver(url) or "").strip()
        if not object_key:
            return url
        fresh = str(store.sign_url(object_key) or "")
    except Exception:
        return url
    return fresh or url


def refresh_html_urls(html: str, *, storage: Any = None) -> str:
    """Replace URLs that point at our object storage with freshly signed URLs.

    External links and data URIs are left untouched. The stored HTML remains
    canonical (it still contains no credentials); only the read response gets
    fresh signatures, so a roadbook opened months later still shows its images.
    """
    text = str(html or "")
    if not text or "<" not in text:
        return text
    store = storage if storage is not None else ObjectStorageClient()
    resolver = getattr(store, "object_path_from_url", None)
    if not callable(resolver):
        return text

    def replace(match: re.Match[str]) -> str:
        url = match.group("url")
        fresh = _resign_url(url, store, resolver)
        if fresh == url:
            return match.group(0)
        return f"{match.group('prefix')}{fresh}{match.group('suffix')}"

    return _URL_ATTR_RE.sub(replace, text)


def refresh_media_urls(value: Any, *, storage: Any = None) -> Any:
    """Recursively refresh own-storage URLs inside block media payloads.

    Only values under known media keys (and plain strings inside media lists)
    are candidates; ordinary prose is never rewritten. External URLs and data
    URIs pass through unchanged. Failures leave the payload untouched.
    """
    if not isinstance(value, (dict, list)):
        return value
    try:
        store = storage if storage is not None else ObjectStorageClient()
    except Exception:
        return value
    resolver = getattr(store, "object_path_from_url", None)
    if not callable(resolver):
        return value

    def walk(node: Any, candidate: bool) -> Any:
        if isinstance(node, str):
            return _resign_url(node, store, resolver) if candidate else node
        if isinstance(node, list):
            return [walk(item, candidate) for item in node]
        if isinstance(node, dict):
            out: dict[str, Any] = {}
            for key, child in node.items():
                if str(key) in _MEDIA_LIST_KEYS:
                    out[key] = walk(child, True)
                elif str(key) in _MEDIA_KEYS:
                    out[key] = walk(child, True)
                else:
                    out[key] = walk(child, False)
            return out
        return node

    return walk(value, False)
